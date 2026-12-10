import base64
import hmac
import json
import os
import uuid
from datetime import datetime, timezone
import boto3
from botocore.config import Config

S3_BUCKET_NAME = os.environ["S3_BUCKET_NAME"]
EXPECTED_API_KEY = os.environ["API_KEY"]
URL_EXPIRES_IN = 300

s3_client = boto3.client(
    "s3",
    region_name=os.environ.get("AWS_REGION", "eu-north-1"),
    config=Config(signature_version="s3v4"),
)


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def lambda_handler(event: dict, context: object) -> dict:
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    provided_key = headers.get("x-api-key", "")

    if not provided_key or not hmac.compare_digest(provided_key, EXPECTED_API_KEY):
        return _response(401, {"error": "Unauthorized", "message": "Invalid or missing x-api-key"})

    raw_body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw_body = base64.b64decode(raw_body).decode("utf-8")

    try:
        payload = json.loads(raw_body) if raw_body.strip() else {}
    except json.JSONDecodeError:
        return _response(400, {"error": "Bad Request", "details": ["Invalid JSON format"]})

    sensor_id = str(payload.get("sensor_id") or "sensor-cam-01").strip()
    content_type = str(payload.get("content_type") or "image/jpeg").strip()

    if content_type not in {"image/jpeg", "image/png"}:
        return _response(400, {"error": "Unsupported content_type"})

    ext = "png" if content_type == "image/png" else "jpg"
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_key = f"snapshots/{sensor_id}/{ts}_{uuid.uuid4().hex[:8]}.{ext}"

    upload_url = s3_client.generate_presigned_url(
        ClientMethod="put_object",
        Params={
            "Bucket": S3_BUCKET_NAME,
            "Key": object_key,
            "ContentType": content_type,
        },
        ExpiresIn=URL_EXPIRES_IN,
    )

    return _response(
        200,
        {
            "upload_url": upload_url,
            "object_key": object_key,
            "expires_in": URL_EXPIRES_IN,
        },
    )
