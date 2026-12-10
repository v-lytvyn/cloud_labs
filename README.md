# AWS Cloud Labs (1–3)

Репозиторій містить виконання трьох лабораторних робіт із розгортання та масштабування хмарних застосунків в AWS із використанням Infrastructure as Code (Terraform).

## Public Endpoints

- **Lab 1–2 (REST API через ALB):** `lab-alb-329320074.eu-north-1.elb.amazonaws.com`
- **Lab 3 (Serverless IoT API Gateway):** `https://bih61lulvf.execute-api.eu-north-1.amazonaws.com`
  - Приймання телеметрії: `POST /telemetry` (заголовок `x-api-key`)
  - Генерація S3 Presigned URL: `POST /snapshots/upload-url`
  - Історія вимірювань: `GET /sensors/{sensor_id}/history?source=sql|nosql&from=...&to=...&limit=...`

## Архітектура конвеєра (Лабораторна робота 3)

Serverless-конвеєр обробки подій від IoT-датчиків без постійно запущених контейнерів у хмарі:
1. **IoT-емулятор (`emulator/`)** генерує показники температури, вологості, освітленості (інтервали 20–100 мс) та знімки камери (10–30 с).
2. **Amazon API Gateway + Lambda (`iot-ingest-receiver`)** перевіряє `x-api-key`, валідує JSON і публікує подію в чергу SQS (`202 Accepted`).
3. **Amazon SQS (`iot-telemetry-queue` + `iot-telemetry-dlq`)** буферизує потік повідомлень і переміщує пошкоджені пакети в DLQ після 3 невдалих спроб.
4. **Lambda-обробник (`iot-telemetry-processor`)** виконує перевірку діапазонів, конвертацію одиниць і виявлення аномалій, записує оброблені дані в **RDS MySQL** (`iot_measurements`) та сирі пакети в **Amazon DynamoDB** (`iot-raw-measurements`).
5. **Amazon S3 + Lambda (`iot-presign-generator`)** забезпечує пряме завантаження та читання знімків камери через одноразові підписані URL.
6. **Lambda читання історії (`iot-history-reader`)** повертає історію вимірювань із MySQL або DynamoDB у зворотному хронологічному порядку.

## Project Structure

```text
.
├── .github/
│   └── workflows/
│       └── deploy.yml              # CI/CD пайплайн
├── config/
│   └── app.yml                     # Конфігураційні файли застосунку
├── docs/
│   ├── ALERTS.md                   # Сповіщення CloudWatch/SNS
│   ├── ARCHITECTURE.md             # Загальна архітектура IoT-конвеєра
│   ├── AUTOSCALING.md              # Політика автомасштабування ECS
│   ├── BLOB.md                     # Зберігання знімків у S3 та Presigned URL
│   ├── CACHE.md                    # Кешування Redis
│   ├── DATA.md                     # Схема RDS MySQL та читання історії
│   ├── DLQ.md                      # Черга недоставлених повідомлень
│   ├── INGEST.md                   # Схема прийому даних у чергу SQS
│   ├── LOADTEST.md                 # Навантажувальне тестування k6
│   ├── NOSQL.md                    # Порівняння DynamoDB та RDS MySQL
│   ├── PROCESSING.md               # Логіка обробки та ідемпотентність
│   └── *.png                       # Скріншоти дашбордів, звітів та сповіщень
├── emulator/
│   ├── .env.example                # Приклад конфігурації змінних середовища
│   ├── Dockerfile                  # Збірка образу емулятора датчиків
│   ├── emulator.py                 # Асинхронний емулятор 4 типів датчиків
│   ├── README.md                   # Інструкція із запуску емулятора
│   └── requirements.txt            # Залежності Python (httpx)
├── functions/
│   ├── history/
│   │   ├── handler.py              # Lambda читання історії (SQL / NoSQL + S3 URL)
│   │   └── requirements.txt        # Залежності (pymysql)
│   ├── ingest/
│   │   └── handler.py              # Lambda приймання та валідації телеметрії
│   ├── presign/
│   │   └── handler.py              # Lambda генерації S3 Presigned PUT URL
│   └── processor/
│       ├── handler.py              # Lambda обробки пакета з SQS у MySQL та DynamoDB
│       └── requirements.txt        # Залежності (pymysql)
├── loadtest/
│   ├── README.md                   # Інструкція запуску навантажувального тесту
│   └── script.js                   # Сценарій тестування k6
├── my_project/
│   └── auth/
│       ├── controller/             # Контролери
│       ├── dao/                    # Data Access Objects
│       ├── domain/                 # SQLAlchemy моделі таблиць
│       ├── route/                  # Flask Blueprints
│       └── service/                # Бізнес-логіка
├── terraform/
│   ├── alb.tf                      # Application Load Balancer та Target Group
│   ├── autoscaling.tf              # Політика автомасштабування ECS
│   ├── database.tf                 # AWS RDS MySQL
│   ├── dynamodb.tf                 # Таблиця DynamoDB та VPC Endpoint
│   ├── ecr.tf                      # Elastic Container Registry
│   ├── ecs.tf                      # AWS ECS Fargate кластер, task та сервіс
│   ├── github.tf                   # OIDC та IAM Ролі
│   ├── history.tf                  # Lambda читання історії та маршрут GET
│   ├── ingest.tf                   # API Gateway HTTP API та Lambda-приймач
│   ├── monitoring.tf               # CloudWatch метрики, дашборди та SNS алерти
│   ├── network.tf                  # VPC, Subnets, Internet Gateway
│   ├── outputs.tf                  # Вихідні змінні інфраструктури
│   ├── processor.tf                # Lambda-обробник та SQS тригер
│   ├── provider.tf                 # Налаштування AWS та Archive провайдерів
│   ├── queue.tf                    # Черги SQS та DLQ
│   ├── security.tf                 # Security Groups
│   ├── storage.tf                  # Приватний S3-бакет та Lambda Presign
│   └── variables.tf                # Вхідні змінні середовища
├── .dockerignore
├── .gitignore
├── app.py                          # Точка входу Flask API
├── compose.yaml                    # Локальний запуск API та БД
├── Dockerfile                      # Збірка образу Flask API
├── extensions.py
├── README.md
├── requirements.txt
└── worker.py
```
