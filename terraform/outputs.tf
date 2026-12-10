output "alb_dns_name" {
  value = aws_lb.main.dns_name
}

output "ecr_repository_url" {
  value = aws_ecr_repository.api_repo.repository_url
}

output "iot_api_base_url" {
  description = "Base URL of the IoT HTTP API Gateway"
  value       = aws_apigatewayv2_api.iot_http_api.api_endpoint
}

output "iot_telemetry_endpoint_url" {
  description = "Public HTTP endpoint for IoT telemetry ingestion"
  value       = "${aws_apigatewayv2_api.iot_http_api.api_endpoint}/telemetry"
}

output "iot_sqs_queue_url" {
  description = "URL of the IoT SQS telemetry queue"
  value       = aws_sqs_queue.iot_telemetry_queue.url
}

output "iot_sqs_dlq_url" {
  description = "URL of the IoT SQS dead-letter queue"
  value       = aws_sqs_queue.iot_telemetry_dlq.url
}