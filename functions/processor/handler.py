import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlparse
import boto3
import pymysql

DATABASE_URL = os.environ["DATABASE_URL"]
DYNAMODB_TABLE_NAME = os.environ.get("DYNAMODB_TABLE_NAME", "")

_db_conn = None
_table_initialized = False
_dynamo_table = (
    boto3.resource("dynamodb").Table(DYNAMODB_TABLE_NAME)
    if DYNAMODB_TABLE_NAME
    else None
)


def _get_connection():
    global _db_conn, _table_initialized
    if _db_conn is None or not _db_conn.open:
        cleaned = DATABASE_URL.replace("mysql+pymysql://", "mysql://")
        parsed = urlparse(cleaned)
        _db_conn = pymysql.connect(
            host=parsed.hostname,
            port=parsed.port or 3306,
            user=parsed.username,
            password=parsed.password,
            database=parsed.path.lstrip("/"),
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=5,
            cursorclass=pymysql.cursors.DictCursor,
        )

    if not _table_initialized:
        with _db_conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS iot_measurements (
                    message_id VARCHAR(64) PRIMARY KEY,
                    sensor_id VARCHAR(64) NOT NULL,
                    sensor_type VARCHAR(32) NOT NULL,
                    raw_value DOUBLE NOT NULL,
                    processed_value DOUBLE NOT NULL,
                    unit VARCHAR(16) NOT NULL,
                    latitude DOUBLE NOT NULL,
                    longitude DOUBLE NOT NULL,
                    is_anomaly TINYINT(1) NOT NULL DEFAULT 0,
                    processing_note VARCHAR(255) NOT NULL,
                    image_key VARCHAR(255) NULL,
                    measured_at DATETIME(3) NOT NULL,
                    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_sensor_measured (sensor_id, measured_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                """
            )
        _table_initialized = True

    return _db_conn


def _process_temperature(conn, payload: dict) -> dict:
    value_c = float(payload["value"])
    if not (-40.0 <= value_c <= 85.0):
        raise ValueError(f"Temperature out of physical sensor range: {value_c} C")

    value_f = round(value_c * 9.0 / 5.0 + 32.0, 2)
    is_anomaly = 1 if (value_c < 10.0 or value_c > 35.0) else 0
    status = "anomaly" if is_anomaly else "normal"
    return {
        "processed_value": value_f,
        "unit": "F",
        "is_anomaly": is_anomaly,
        "note": f"Converted {value_c} C -> {value_f} F ({status})",
        "image_key": None,
    }


def _process_humidity(conn, payload: dict) -> dict:
    value = float(payload["value"])
    if not (0.0 <= value <= 100.0):
        raise ValueError(f"Humidity out of valid percentage range: {value}%")

    sensor_id = payload["sensor_id"]
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT raw_value FROM iot_measurements
            WHERE sensor_id = %s
            ORDER BY measured_at DESC
            LIMIT 1
            """,
            (sensor_id,),
        )
        prev = cur.fetchone()

    delta = round(value - float(prev["raw_value"]), 2) if prev else 0.0
    is_anomaly = 1 if (abs(delta) > 15.0 or value < 20.0 or value > 85.0) else 0
    return {
        "processed_value": value,
        "unit": payload["unit"],
        "is_anomaly": is_anomaly,
        "note": f"Delta from previous={delta:+.2f}%",
        "image_key": None,
    }


def _process_illuminance(conn, payload: dict) -> dict:
    value = float(payload["value"])
    if not (0.0 <= value <= 100000.0):
        raise ValueError(f"Illuminance out of valid range: {value} lux")

    if value < 50.0:
        level = "dark"
    elif value <= 1000.0:
        level = "indoor"
    else:
        level = "bright"

    is_anomaly = 1 if value > 850.0 else 0
    return {
        "processed_value": value,
        "unit": payload["unit"],
        "is_anomaly": is_anomaly,
        "note": f"Lighting zone={level}",
        "image_key": None,
    }


def _process_camera(conn, payload: dict) -> dict:
    size_kb = float(payload["value"])
    if not (0.0 < size_kb <= 1024.0):
        raise ValueError(f"Snapshot size out of allowed limit (1024 KB): {size_kb} KB")

    image_key = str(payload.get("image_key") or "").strip()
    if not image_key.startswith("snapshots/"):
        raise ValueError("Missing or invalid 'image_key' for camera sensor")

    is_anomaly = 1 if size_kb > 800.0 else 0
    return {
        "processed_value": size_kb,
        "unit": payload["unit"],
        "is_anomaly": is_anomaly,
        "note": f"Snapshot key={image_key} ({size_kb} KB)",
        "image_key": image_key,
    }


PROCESSORS = {
    "temperature": _process_temperature,
    "humidity": _process_humidity,
    "illuminance": _process_illuminance,
    "camera": _process_camera,
}


def _parse_utc_timestamp(raw_ts: str) -> str:
    dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _save_raw_to_dynamodb(message_id: str, raw_payload: dict) -> None:
    if _dynamo_table is None:
        return

    item = dict(raw_payload)
    item["message_id"] = message_id
    item["stored_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    _dynamo_table.put_item(Item=item)


def lambda_handler(event: dict, context: object) -> dict:
    conn = _get_connection()
    batch_item_failures = []
    processed_count = 0

    for record in event.get("Records", []):
        message_id = record["messageId"]
        try:
            payload = json.loads(record["body"], parse_float=Decimal)
            sensor_type = payload["sensor_type"]
            handler_fn = PROCESSORS.get(sensor_type)
            if handler_fn is None:
                raise ValueError(f"Unsupported sensor_type: {sensor_type}")

            result = handler_fn(conn, payload)
            measured_at_sql = _parse_utc_timestamp(payload["measured_at"])

            with conn.cursor() as cur:
                affected = cur.execute(
                    """
                    INSERT IGNORE INTO iot_measurements (
                        message_id, sensor_id, sensor_type,
                        raw_value, processed_value, unit,
                        latitude, longitude, is_anomaly,
                        processing_note, image_key, measured_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        message_id,
                        payload["sensor_id"],
                        sensor_type,
                        float(payload["value"]),
                        result["processed_value"],
                        result["unit"],
                        float(payload["location"]["lat"]),
                        float(payload["location"]["lon"]),
                        result["is_anomaly"],
                        result["note"],
                        result["image_key"],
                        measured_at_sql,
                    ),
                )

            _save_raw_to_dynamodb(message_id, payload)

            processed_count += 1
            print(
                f"[OK] msg={message_id} sensor={payload['sensor_id']} "
                f"inserted={affected} note='{result['note']}'"
            )
        except Exception as exc:
            print(f"[ERROR] msg={message_id} reason={exc}")
            batch_item_failures.append({"itemIdentifier": message_id})

    print(
        f"Batch summary: total={len(event.get('Records', []))}, "
        f"ok={processed_count}, failed={len(batch_item_failures)}"
    )
    return {"batchItemFailures": batch_item_failures}
