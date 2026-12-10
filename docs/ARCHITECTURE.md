# Архітектура конвеєра обробки IoT-телеметрії

## Загальна схема системи

```mermaid
flowchart LR
    subgraph Client["Локально / Docker"]
        EM["IoT Emulator<br/>(temp, hum, light, camera)"]
    end

    subgraph AWS["AWS Cloud (eu-north-1) — Serverless"]
        APIGW["Amazon API Gateway<br/>(HTTP API v2)"]
        PRESIGN["Lambda<br/>iot-presign-generator"]
        S3[("Amazon S3<br/>iot-telemetry-snapshots")]
        INGEST["Lambda<br/>iot-ingest-receiver"]
        SQS[["Amazon SQS<br/>iot-telemetry-queue"]]
        DLQ[["Amazon SQS<br/>iot-telemetry-dlq"]]
        PROC["Lambda<br/>iot-telemetry-processor"]
        RDS[("Amazon RDS MySQL<br/>iot_measurements")]
        DDB[("Amazon DynamoDB<br/>iot-raw-measurements")]
        HIST["Lambda<br/>iot-history-reader"]
    end

    EM -- "1. POST /snapshots/upload-url" --> APIGW --> PRESIGN
    EM -- "2. PUT image/jpeg (Presigned URL)" --> S3
    EM -- "3. POST /telemetry (JSON + x-api-key)" --> APIGW --> INGEST
    INGEST -- "4. SendMessage" --> SQS
    SQS -- "5. Event Source Mapping (batch=10)" --> PROC
    SQS -. "Після 3 невдалих спроб" .-> DLQ
    PROC -- "6a. Оброблені дані (SQL)" --> RDS
    PROC -- "6b. Сирі дані (NoSQL)" --> DDB
    EM -- "7. GET /sensors/{id}/history" --> APIGW --> HIST
    HIST -- "Читання історії" --> RDS
    HIST -- "Читання сирих даних" --> DDB
    HIST -- "Генерація GET Presigned URL" --> S3
```

## Призначення компонентів

1. **IoT-емулятор (`emulator/emulator.py`):** генерує потік вимірювань температури, вологості та освітленості з інтервалами 20–100 мс, а також знімки камери кожні 15 с.
2. **Amazon API Gateway (`iot-telemetry-api`):** єдина публічна точка входу з обмеженням частоти запитів (*throttling*) та маршрутизацією запитів до відповідних Lambda-функцій.
3. **Lambda-приймач (`iot-ingest-receiver`):** перевіряє заголовок `x-api-key`, валідує JSON-схему вхідного пакета, публікує подію в чергу SQS і миттєво повертає `202 Accepted`.
4. **Amazon SQS (`iot-telemetry-queue` та `iot-telemetry-dlq`):** буферизує потік подій, згладжує піки навантаження на базу даних і ізолює пошкоджені повідомлення в чергу недоставлених повідомлень після 3 спроб.
5. **Lambda-обробник (`iot-telemetry-processor`):** пакетно вичитує повідомлення з черги, виконує перевірку фізичних діапазонів, конвертацію одиниць і виявлення аномалій, забезпечує ідемпотентність за `message_id` та записує результати в MySQL і DynamoDB.
6. **Amazon RDS MySQL (`iot_measurements`):** реляційне сховище оброблених вимірювань зі складеним індексом `(sensor_id, measured_at)` для швидких діапазонних запитів.
7. **Amazon DynamoDB (`iot-raw-measurements`):** нереляційне сховище сирих пакетів телеметрії з ключем розділу `sensor_id` і ключем сортування `measured_at`.
8. **Amazon S3 та `iot-presign-generator`:** приватне об'єктне сховище для бінарних знімків камери із прямим завантаженням та читанням через одноразові підписані URL.
9. **Lambda читання історії (`iot-history-reader`):** обслуговує `GET /sensors/{sensor_id}/history` із фільтрацією за часом (`from`, `to`), вибором сховища (`source=sql|nosql`) та генерацією тимчасових посилань `image_url` для знімків камери.
