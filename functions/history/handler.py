import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import unquote, urlparse
import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
import pymysql

DATABASE_URL = os.environ["DATABASE_URL"]
DYNAMODB_TABLE_NAME = os.environ.get("DYNAMODB_TABLE_NAME", "")
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "")
READ_URL_EXPIRES_IN = 600
DEFAULT_LIMIT = 50
MAX_LIMIT = 1000

_db_conn = None
_dynamo_table = (
    boto3.resource("dynamodb").Table(DYNAMODB_TABLE_NAME)
    if DYNAMODB_TABLE_NAME
    else None
)
_s3_client = (
    boto3.client(
        "s3",
        region_name=os.environ.get("AWS_REGION", "eu-north-1"),
        config=Config(signature_version="s3v4"),
    )
    if S3_BUCKET_NAME
    else None
)


def _decimal_to_native(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    if isinstance(obj, dict):
        return {k: _decimal_to_native(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decimal_to_native(v) for v in obj]
    return obj


def _response(status_code: int, body: object) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(_decimal_to_native(body)),
    }


def _generate_read_url(image_key: str) -> str | None:
    if not image_key or _s3_client is None or not S3_BUCKET_NAME:
        return None
    return _s3_client.generate_presigned_url(
        ClientMethod="get_object",
        Params={"Bucket": S3_BUCKET_NAME, "Key": image_key},
        ExpiresIn=READ_URL_EXPIRES_IN,
    )


def _get_connection():
    global _db_conn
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
    return _db_conn


def _parse_iso_dt(raw_value: str, param_name: str) -> datetime:
    try:
        normalized = raw_value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError as exc:
        raise ValueError(
            f"Parameter '{param_name}' must be a valid ISO 8601 timestamp"
        ) from exc


def _format_measured_at(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return str(value)


def _query_sql(sensor_id: str, from_dt, to_dt, limit: int) -> list[dict]:
    sql_parts = [
        """
        SELECT
            message_id,
            sensor_id,
            sensor_type,
            raw_value,
            processed_value,
            unit,
            latitude,
            longitude,
            is_anomaly,
            processing_note,
            image_key,
            measured_at
        FROM iot_measurements
        WHERE sensor_id = %s
        """
    ]
    params: list[object] = [sensor_id]

    if from_dt is not None:
        sql_parts.append("AND measured_at >= %s")
        params.append(from_dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3])

    if to_dt is not None:
        sql_parts.append("AND measured_at <= %s")
        params.append(to_dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3])

    sql_parts.append("ORDER BY measured_at DESC LIMIT %s")
    params.append(limit)

    try:
        conn = _get_connection()
        with conn.cursor() as cur:
            cur.execute("\n".join(sql_parts), params)
            rows = cur.fetchall()
    except pymysql.err.ProgrammingError as exc:
        if exc.args and exc.args[0] == 1146:
            return []
        raise

    items = []
    for row in rows:
        item = {
            "message_id": row["message_id"],
            "sensor_id": row["sensor_id"],
            "sensor_type": row["sensor_type"],
            "raw_value": row["raw_value"],
            "processed_value": row["processed_value"],
            "unit": row["unit"],
            "location": {
                "lat": row["latitude"],
                "lon": row["longitude"],
            },
            "is_anomaly": bool(row["is_anomaly"]),
            "processing_note": row["processing_note"],
            "measured_at": _format_measured_at(row["measured_at"]),
        }
        if row.get("image_key"):
            item["image_key"] = row["image_key"]
            item["image_url"] = _generate_read_url(row["image_key"])
        items.append(item)

    return items


def _query_nosql(sensor_id: str, from_dt, to_dt, limit: int) -> list[dict]:
    if _dynamo_table is None:
        raise RuntimeError("DynamoDB table is not configured")

    key_condition = Key("sensor_id").eq(sensor_id)
    from_iso = from_dt.isoformat().replace("+00:00", "Z") if from_dt else None
    to_iso = to_dt.isoformat().replace("+00:00", "Z") if to_dt else None

    if from_iso and to_iso:
        key_condition = key_condition & Key("measured_at").between(from_iso, to_iso)
    elif from_iso:
        key_condition = key_condition & Key("measured_at").gte(from_iso)
    elif to_iso:
        key_condition = key_condition & Key("measured_at").lte(to_iso)

    resp = _dynamo_table.query(
        KeyConditionExpression=key_condition,
        ScanIndexForward=False,
        Limit=limit,
    )
    items = resp.get("Items", [])
    for item in items:
        if item.get("image_key"):
            item["image_url"] = _generate_read_url(item["image_key"])
    return items


def lambda_handler(event: dict, context: object) -> dict:
    path_params = event.get("pathParameters") or {}
    raw_sensor_id = path_params.get("sensor_id")
    if not raw_sensor_id or not raw_sensor_id.strip():
        return _response(400, {"error": "Path parameter 'sensor_id' is required"})

    sensor_id = unquote(raw_sensor_id).strip()
    query_params = event.get("queryStringParameters") or {}

    try:
        source = (query_params.get("source") or "sql").strip().lower()
        if source not in {"sql", "nosql", "dynamodb"}:
            raise ValueError("Parameter 'source' must be 'sql' or 'nosql'")

        from_dt = (
            _parse_iso_dt(query_params["from"], "from")
            if query_params.get("from")
            else None
        )
        to_dt = (
            _parse_iso_dt(query_params["to"], "to")
            if query_params.get("to")
            else None
        )

        if from_dt and to_dt and from_dt > to_dt:
            raise ValueError("Parameter 'from' must be earlier than or equal to 'to'")

        raw_limit = query_params.get("limit")
        if raw_limit is not None:
            limit = int(raw_limit)
            if limit < 1 or limit > MAX_LIMIT:
                raise ValueError(f"Parameter 'limit' must be between 1 and {MAX_LIMIT}")
        else:
            limit = DEFAULT_LIMIT
    except ValueError as exc:
        return _response(400, {"error": "Invalid query parameters", "details": str(exc)})

    if source in {"nosql", "dynamodb"}:
        items = _query_nosql(sensor_id, from_dt, to_dt, limit)
    else:
        items = _query_sql(sensor_id, from_dt, to_dt, limit)

    return _response(200, items)
