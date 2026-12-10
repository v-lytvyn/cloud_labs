# Приймання даних у чергу

## Архітектура приймання

Публічний вхід конвеєра побудовано на базі **Amazon API Gateway (HTTP API)** та функції-приймача **AWS Lambda** (`functions/ingest/handler.py`), яка передає провалідовані повідомлення в чергу **Amazon SQS** (`iot-telemetry-queue`):

1. Клієнт (IoT-емулятор) надсилає `POST /telemetry` із заголовком `x-api-key` та JSON-пакетом вимірювання
2. Приймач перевіряє ключ доступу (`401 Unauthorized` у разі невідповідності) та валідує структуру й типи всіх обов'язкових полів (`400 Bad Request` з переліком помилок у разі невалідних даних).
3. Коректне повідомлення без змін відправляється в чергу `iot-telemetry-queue` (`sqs:SendMessage`), після чого клієнт отримує відповідь **`202 Accepted`** з унікальним `message_id`.

## Схема повідомлення

| Поле | Тип | Обов'язкове | Опис та обмеження |
|---|---|---|---|
| `sensor_id` | `string` | Так | Унікальний ідентифікатор датчика (наприклад, `"sensor-temp-01"`) |
| `sensor_type` | `string` | Так | Тип датчика: `"temperature"`, `"humidity"` або `"illuminance"` |
| `value` | `number` | Так | Числове значення вимірювання |
| `unit` | `string` | Так | Одиниця виміру (`"C"`, `"%"`, `"lux"`) |
| `location` | `object` | Так | Географічні координати датчика |
| `location.lat` | `number` | Так | Широта в діапазоні `[-90, 90]` |
| `location.lon` | `number` | Так | Довгота в діапазоні `[-180, 180]` |
| `measured_at` | `string` | Так | Час вимірювання у форматі ISO 8601 в UTC (наприклад, `"2026-12-08T15:30:00Z"`) |

## Приклади запитів `curl`

### Успішне надсилання (`202 Accepted`)

```bash
curl -i -X POST "https://<API_ID>[.execute-api.eu-north-1.amazonaws.com/telemetry](https://.execute-api.eu-north-1.amazonaws.com/telemetry)" \
  -H "Content-Type: application/json" \
  -H "x-api-key: <YOUR_API_KEY>" \
  -d '{
    "sensor_id": "sensor-temp-01",
    "sensor_type": "temperature",
    "value": 23.4,
    "unit": "C",
    "location": {
      "lat": 49.8397,
      "lon": 24.0297
    },
    "measured_at": "2026-12-08T15:30:00Z"
  }'