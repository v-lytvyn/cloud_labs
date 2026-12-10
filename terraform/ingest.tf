data "archive_file" "iot_ingest_zip" {
  type        = "zip"
  source_file = "${path.module}/../functions/ingest/handler.py"
  output_path = "${path.module}/.build/iot_ingest.zip"
}

resource "aws_cloudwatch_log_group" "iot_ingest_logs" {
  name              = "/aws/lambda/iot-ingest-receiver"
  retention_in_days = 7
}

resource "aws_iam_role" "iot_ingest_lambda_role" {
  name = "iot-ingest-lambda-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "lambda.amazonaws.com"
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "iot_ingest_basic_logs" {
  role       = aws_iam_role.iot_ingest_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "iot_ingest_sqs_send" {
  name = "iot-ingest-sqs-send"
  role = aws_iam_role.iot_ingest_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["sqs:SendMessage"]
      Resource = aws_sqs_queue.iot_telemetry_queue.arn
    }]
  })
}

resource "aws_lambda_function" "iot_ingest" {
  function_name    = "iot-ingest-receiver"
  role             = aws_iam_role.iot_ingest_lambda_role.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.iot_ingest_zip.output_path
  source_code_hash = data.archive_file.iot_ingest_zip.output_base64sha256
  memory_size      = 128
  timeout          = 10

  environment {
    variables = {
      SQS_QUEUE_URL = aws_sqs_queue.iot_telemetry_queue.url
      API_KEY       = var.api_key
    }
  }

  depends_on = [aws_cloudwatch_log_group.iot_ingest_logs]
}

resource "aws_apigatewayv2_api" "iot_http_api" {
  name          = "iot-telemetry-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "iot_ingest_integration" {
  api_id                 = aws_apigatewayv2_api.iot_http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.iot_ingest.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "iot_post_telemetry" {
  api_id    = aws_apigatewayv2_api.iot_http_api.id
  route_key = "POST /telemetry"
  target    = "integrations/${aws_apigatewayv2_integration.iot_ingest_integration.id}"
}

resource "aws_apigatewayv2_stage" "iot_default" {
  api_id      = aws_apigatewayv2_api.iot_http_api.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 100
    throttling_rate_limit  = 200
  }
}

resource "aws_lambda_permission" "iot_apigw_ingest" {
  statement_id  = "AllowExecutionFromAPIGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.iot_ingest.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.iot_http_api.execution_arn}/*/*"
}