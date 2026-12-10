# Черга недоставлених повідомлень (Dead-Letter Queue)

## Налаштування

Для захисту конвеєра від втрати даних і нескінченного циклу повторної обробки пошкоджених пакетів у `terraform/queue.tf` та `terraform/processor.tf` налаштовано двоступеневий механізм обробки збоїв:

1. **Окрема черга відмов (`iot-telemetry-dlq`):** стандартна черга Amazon SQS із часом зберігання повідомлень `14 днів` (`message_retention_seconds = 1209600`).
2. **Політика перенаправлення (`redrive_policy`):** у параметрах основної черги `iot-telemetry-queue` задано `deadLetterTargetArn = aws_sqs_queue.iot_telemetry_dlq.arn` та `maxReceiveCount = 3`. Якщо повідомлення не вдалося успішно видалити з основної черги після 3 спроб обробки, SQS автоматично переміщує його в `iot-telemetry-dlq`.
3. **Часткове звітування про помилки пакета (`ReportBatchItemFailures`):** функція `iot-telemetry-processor` отримує до 10 повідомлень за один виклик (`batch_size = 10`). Якщо одне повідомлення викликає виняток, наприклад, вихід значення за фізичні межі датчика або невідомий `sensor_type`, функція додає його `messageId` до списку `batchItemFailures`:
   - валідні повідомлення з цього ж пакета успішно записуються в MySQL і видаляються з основної черги;
   - у чергу після завершення `visibility_timeout_seconds` (`60 с`) повертається лише проблемне повідомлення.

## Демонстрація роботи

Для перевірки на публічний приймач `POST /telemetry` надсилається повідомлення з коректною JSON-схемою, але фізично неможливим значенням температури, а слідом за ним — звичайне валідне повідомлення:

```powershell
$ENDPOINT = terraform -chdir=terraform output -raw iot_telemetry_endpoint_url
$DLQ_URL  = terraform -chdir=terraform output -raw iot_sqs_dlq_url$API_KEY  = "my-api-key"

'{"sensor_id":"sensor-temp-01","sensor_type":"temperature","value":999.0,"unit":"C","location":{"lat":49.8397,"lon":24.0297},"measured_at":"2026-12-08T18:00:00Z"}' | curl.exe -s -X POST $ENDPOINT -H "Content-Type: application/json" -H "x-api-key: $API_KEY" --data-binary "@-"

'{"sensor_id":"sensor-temp-01","sensor_type":"temperature","value":22.5,"unit":"C","location":{"lat":49.8397,"lon":24.0297},"measured_at":"2026-12-08T18:00:01Z"}' | curl.exe -s -X POST $ENDPOINT -H "Content-Type: application/json" -H "x-api-key: $API_KEY" --data-binary "@-"
