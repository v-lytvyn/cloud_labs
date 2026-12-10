import base64
import hmac
import json
import os
from datetime import datetime
import boto3

SQS_QUEUE_URL = os.environ["SQS_QUEUE_URL"]
EXPECTED_API_KEY = os.environ["API_KEY"]
ALLOWED_SENSOR_TYPES = {"temperature", "humidity", "illuminance", "camera"}

sqs = boto3.client("sqs")


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _validate_payload(payload: object) -> list[str]:
    if not isinstance(payload, dict):
        return ["Request body must be a JSON object"]

    errors: list[str] = []
    required_fields = ["sensor_id", "sensor_type", "value", "unit", "location", "measured_at"]
    for field in required_fields:
        if field not in payload or payload[field] is None:
            errors.append(f"Missing required field: '{field}'")

    if errors:
        return errors

    if not isinstance(payload["sensor_id"], str) or not payload["sensor_id"].strip():
        errors.append("'sensor_id' must be a non-empty string")

    if payload["sensor_type"] not in ALLOWED_SENSOR_TYPES:
        errors.append(
            f"'sensor_type' must be one of: {', '.join(sorted(ALLOWED_SENSOR_TYPES))}"
        )

    if payload["sensor_type"] == "camera":
        image_key = payload.get("image_key")
        if not isinstance(image_key, str) or not image_key.startswith("snapshots/"):
            errors.append("'image_key' must be a valid S3 object key starting with 'snapshots/'")

    value = payload["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append("'value' must be a number")

    if not isinstance(payload["unit"], str) or not payload["unit"].strip():
        errors.append("'unit' must be a non-empty string")

    location = payload["location"]
    if not isinstance(location, dict):
        errors.append("'location' must be an object with 'lat' and 'lon'")
    else:
        lat = location.get("lat")
        lon = location.get("lon")
        if isinstance(lat, bool) or not isinstance(lat, (int, float)) or not (-90 <= lat <= 90):
            errors.append("'location.lat' must be a number between -90 and 90")
        if isinstance(lon, bool) or not isinstance(lon, (int, float)) or not (-180 <= lon <= 180):
            errors.append("'location.lon' must be a number between -180 and 180")

    measured_at = payload["measured_at"]
    if not isinstance(measured_at, str):
        errors.append("'measured_at' must be an ISO 8601 UTC string")
    else:
        try:
            normalized = measured_at.replace("Z", "+00:00")
            parsed_dt = datetime.fromisoformat(normalized)
            if parsed_dt.tzinfo is None:
                errors.append("'measured_at' must include UTC timezone offset ('Z' or '+00:00')")
        except ValueError:
            errors.append("'measured_at' must be a valid ISO 8601 timestamp")

    return errors


def lambda_handler(event: dict, context: object) -> dict:
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    provided_key = headers.get("x-api-key", "")

    if not provided_key or not hmac.compare_digest(provided_key, EXPECTED_API_KEY):
        return _response(401, {"error": "Unauthorized", "message": "Invalid or missing x-api-key"})

    raw_body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw_body = base64.b64decode(raw_body).decode("utf-8")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return _response(400, {"error": "Bad Request", "details": ["Invalid JSON format"]})

    validation_errors = _validate_payload(payload)
    if validation_errors:
        return _response(400, {"error": "Validation failed", "details": validation_errors})

    sqs_result = sqs.send_message(
        QueueUrl=SQS_QUEUE_URL,
        MessageBody=json.dumps(payload),
    )

    return _response(
        202,
        {
            "status": "accepted",
            "message_id": sqs_result["MessageId"],
        },
    )
