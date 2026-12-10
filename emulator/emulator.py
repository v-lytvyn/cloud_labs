import asyncio
import os
import random
import signal
import time
from datetime import datetime, timezone
import httpx

TARGET_URL = os.getenv("TARGET_URL", "http://localhost:8000/telemetry").rstrip("/")
BASE_API_URL = TARGET_URL.rsplit("/telemetry", 1)[0]
PRESIGN_URL = os.getenv("PRESIGN_URL", f"{BASE_API_URL}/snapshots/upload-url")
API_KEY = os.getenv("API_KEY", "dev-secret-api-key")
RUN_DURATION_SEC = int(os.getenv("RUN_DURATION_SEC", "0"))

TEMP_INTERVAL_MS = max(20, min(100, int(os.getenv("TEMP_INTERVAL_MS", "30"))))
HUM_INTERVAL_MS = max(20, min(100, int(os.getenv("HUM_INTERVAL_MS", "50"))))
LIGHT_INTERVAL_MS = max(20, min(100, int(os.getenv("LIGHT_INTERVAL_MS", "80"))))

CAMERA_INTERVAL_SEC = max(10, min(30, int(os.getenv("CAMERA_INTERVAL_SEC", "15"))))
ENABLE_CAMERA = os.getenv("ENABLE_CAMERA", "true").lower() in {"1", "true", "yes"}

SENSORS = [
    {
        "sensor_id": "sensor-temp-01",
        "sensor_type": "temperature",
        "unit": "C",
        "location": {"lat": 49.8397, "lon": 24.0297},
        "interval_ms": TEMP_INTERVAL_MS,
        "base": 22.5,
        "spread": 3.5,
    },
    {
        "sensor_id": "sensor-hum-01",
        "sensor_type": "humidity",
        "unit": "%",
        "location": {"lat": 49.8419, "lon": 24.0315},
        "interval_ms": HUM_INTERVAL_MS,
        "base": 55.0,
        "spread": 10.0,
    },
    {
        "sensor_id": "sensor-light-01",
        "sensor_type": "illuminance",
        "unit": "lux",
        "location": {"lat": 49.8380, "lon": 24.0260},
        "interval_ms": LIGHT_INTERVAL_MS,
        "base": 450.0,
        "spread": 120.0,
    },
]

stats = {
    "sent": 0,
    "errors": 0,
    "by_sensor": {
        **{s["sensor_id"]: {"sent": 0, "errors": 0} for s in SENSORS},
        "sensor-cam-01": {"sent": 0, "errors": 0},
    },
}
stop_event = asyncio.Event()


def generate_payload(sensor: dict) -> dict:
    if random.random() < 0.02:
        value = round(sensor["base"] + sensor["spread"] * random.choice([-4.5, 4.5]), 2)
    else:
        value = round(sensor["base"] + random.uniform(-sensor["spread"], sensor["spread"]), 2)

    return {
        "sensor_id": sensor["sensor_id"],
        "sensor_type": sensor["sensor_type"],
        "value": value,
        "unit": sensor["unit"],
        "location": sensor["location"],
        "measured_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def generate_synthetic_jpeg(size_kb: int = 24) -> bytes:
    header = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    footer = b"\xff\xd9"
    body_len = max(1024, size_kb * 1024 - len(header) - len(footer))
    return header + os.urandom(body_len) + footer


async def run_sensor(client: httpx.AsyncClient, sensor: dict) -> None:
    interval_sec = sensor["interval_ms"] / 1000.0
    sid = sensor["sensor_id"]
    headers = {
        "Content-Type": "application/json",
        "x-api-key": API_KEY,
    }

    while not stop_event.is_set():
        started = time.perf_counter()
        payload = generate_payload(sensor)
        try:
            response = await client.post(TARGET_URL, json=payload, headers=headers)
            if 200 <= response.status_code < 300:
                stats["sent"] += 1
                stats["by_sensor"][sid]["sent"] += 1
            else:
                stats["errors"] += 1
                stats["by_sensor"][sid]["errors"] += 1
        except Exception:
            stats["errors"] += 1
            stats["by_sensor"][sid]["errors"] += 1

        elapsed = time.perf_counter() - started
        sleep_time = max(0.0, interval_sec - elapsed)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=sleep_time)
        except asyncio.TimeoutError:
            pass


async def run_camera(client: httpx.AsyncClient) -> None:
    sid = "sensor-cam-01"
    api_headers = {
        "Content-Type": "application/json",
        "x-api-key": API_KEY,
    }

    while not stop_event.is_set():
        started = time.perf_counter()
        try:
            size_kb = random.randint(16, 48)
            image_bytes = generate_synthetic_jpeg(size_kb)

            presign_resp = await client.post(
                PRESIGN_URL,
                json={"sensor_id": sid, "content_type": "image/jpeg"},
                headers=api_headers,
            )
            presign_resp.raise_for_status()
            presign_data = presign_resp.json()

            put_resp = await client.put(
                presign_data["upload_url"],
                content=image_bytes,
                headers={"Content-Type": "image/jpeg"},
            )
            put_resp.raise_for_status()

            telemetry_payload = {
                "sensor_id": sid,
                "sensor_type": "camera",
                "value": round(len(image_bytes) / 1024.0, 2),
                "unit": "KB",
                "image_key": presign_data["object_key"],
                "location": {"lat": 49.8405, "lon": 24.0282},
                "measured_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            }
            tel_resp = await client.post(TARGET_URL, json=telemetry_payload, headers=api_headers)
            if 200 <= tel_resp.status_code < 300:
                stats["sent"] += 1
                stats["by_sensor"][sid]["sent"] += 1
            else:
                stats["errors"] += 1
                stats["by_sensor"][sid]["errors"] += 1
        except Exception:
            stats["errors"] += 1
            stats["by_sensor"][sid]["errors"] += 1

        elapsed = time.perf_counter() - started
        sleep_time = max(0.0, CAMERA_INTERVAL_SEC - elapsed)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=sleep_time)
        except asyncio.TimeoutError:
            pass


async def stats_reporter() -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            now = datetime.now(timezone.utc).strftime("%H:%M:%S")
            details = " | ".join(
                f"{sid}: ok={v['sent']}, err={v['errors']}"
                for sid, v in stats["by_sensor"].items()
            )
            print(
                f"[{now} UTC] Total sent={stats['sent']}, errors={stats['errors']} ({details})",
                flush=True,
            )


async def main() -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    print(f"Starting IoT emulator -> {TARGET_URL}", flush=True)
    for s in SENSORS:
        print(
            f"  - {s['sensor_id']} ({s['sensor_type']}, {s['unit']}): interval={s['interval_ms']} ms",
            flush=True,
        )
    if ENABLE_CAMERA:
        print(
            f"  - sensor-cam-01 (camera, KB): interval={CAMERA_INTERVAL_SEC} s -> presign={PRESIGN_URL}",
            flush=True,
        )

    limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
    async with httpx.AsyncClient(timeout=10.0, limits=limits) as client:
        tasks = [asyncio.create_task(run_sensor(client, s)) for s in SENSORS]
        if ENABLE_CAMERA:
            tasks.append(asyncio.create_task(run_camera(client)))
        reporter_task = asyncio.create_task(stats_reporter())

        if RUN_DURATION_SEC > 0:
            await asyncio.sleep(RUN_DURATION_SEC)
            stop_event.set()
        else:
            await stop_event.wait()

        await asyncio.gather(*tasks, reporter_task, return_exceptions=True)

    print(
        f"\nStopped. Final stats -> sent={stats['sent']}, errors={stats['errors']}",
        flush=True,
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print(
            f"\nInterrupted. Final stats -> sent={stats['sent']}, errors={stats['errors']}",
            flush=True,
        )
