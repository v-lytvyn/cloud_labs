data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "iot_snapshots" {
  bucket        = "iot-telemetry-snapshots-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "iot_snapshots" {
  bucket = aws_s3_bucket.iot_snapshots.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "iot_snapshots" {
  bucket = aws_s3_bucket.iot_snapshots.id

  rule {
    id     = "expire-old-snapshots"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }
  }
}

data "archive_file" "iot_presign_zip" {
  type        = "zip"
  source_file = "${path.module}/../functions/presign/handler.py"
  output_path = "${path.module}/.build/iot_presign.zip"
}

resource "aws_cloudwatch_log_group" "iot_presign_logs" {
  name              = "/aws/lambda/iot-presign-generator"
  retention_in_days = 7
}

resource "aws_iam_role" "iot_presign_lambda_role" {
  name = "iot-presign-lambda-role"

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

resource "aws_iam_role_policy_attachment" "iot_presign_basic_logs" {
  role       = aws_iam_role.iot_presign_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "iot_presign_s3_put" {
  name = "iot-presign-s3-put"
  role = aws_iam_role.iot_presign_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject"]
      Resource = "${aws_s3_bucket.iot_snapshots.arn}/*"
    }]
  })
}

resource "aws_lambda_function" "iot_presign" {
  function_name    = "iot-presign-generator"
  role             = aws_iam_role.iot_presign_lambda_role.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.iot_presign_zip.output_path
  source_code_hash = data.archive_file.iot_presign_zip.output_base64sha256
  memory_size      = 128
  timeout          = 10

  environment {
    variables = {
      S3_BUCKET_NAME = aws_s3_bucket.iot_snapshots.id
      API_KEY        = var.api_key
    }
  }

  depends_on = [aws_cloudwatch_log_group.iot_presign_logs]
}

resource "aws_apigatewayv2_integration" "iot_presign_integration" {
  api_id                 = aws_apigatewayv2_api.iot_http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.iot_presign.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "iot_post_presign" {
  api_id    = aws_apigatewayv2_api.iot_http_api.id
  route_key = "POST /snapshots/upload-url"
  target    = "integrations/${aws_apigatewayv2_integration.iot_presign_integration.id}"
}

resource "aws_lambda_permission" "iot_apigw_presign" {
  statement_id  = "AllowExecutionFromAPIGatewayPresign"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.iot_presign.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.iot_http_api.execution_arn}/*/*"
}

resource "aws_iam_role_policy" "iot_history_s3_read" {
  name = "iot-history-s3-read"
  role = aws_iam_role.iot_history_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = "${aws_s3_bucket.iot_snapshots.arn}/*"
    }]
  })
}

output "iot_snapshots_bucket_name" {
  description = "Private S3 bucket for camera snapshots"
  value       = aws_s3_bucket.iot_snapshots.id
}

output "iot_presign_endpoint_url" {
  description = "Endpoint for requesting presigned S3 upload URLs"
  value       = "${aws_apigatewayv2_api.iot_http_api.api_endpoint}/snapshots/upload-url"
}