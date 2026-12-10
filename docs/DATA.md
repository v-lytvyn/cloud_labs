# Збереження і читання історії вимірювань

## Схема таблиці в реляційній базі даних

Усі оброблені показники датчиків зберігаються в реляційній базі **Amazon RDS MySQL** у таблиці `iot_measurements`:

```sql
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
    measured_at DATETIME(3) NOT NULL,
    processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_sensor_measured (sensor_id, measured_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
