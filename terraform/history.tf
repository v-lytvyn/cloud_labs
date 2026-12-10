resource "null_resource" "iot_history_deps" {
  triggers = {
    requirements = filemd5("${path.module}/../functions/history/requirements.txt")
    handler      = filemd5("${path.module}/../functions/history/handler.py")
  }

  provisioner "local-exec" {
    command = "python -m pip install -r ../functions/history/requirements.txt -t .build/history_pkg --upgrade && copy /Y ..\\functions\\history\\handler.py .build\\history_pkg\\handler.py"
  }
}

data "archive_file" "iot_history_zip" {
  type        = "zip"
  source_dir  = "${path.module}/.build/history_pkg"
  output_path = "${path.module}/.build/iot_history.zip"

  depends_on = [null_resource.iot_history_deps]
}

resource "aws_cloudwatch_log_group" "iot_history_logs" {
  name              = "/aws/lambda/iot-history-reader"
  retention_in_days = 7
}

resource "aws_iam_role" "iot_history_lambda_role" {
  name = "iot-history-lambda-role"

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

resource "aws_iam_role_policy_attachment" "iot_history_basic_logs" {
  role       = aws_iam_role.iot_history_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "iot_history_vpc_access" {
  role       = aws_iam_role.iot_history_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_lambda_function" "iot_history" {
  function_name    = "iot-history-reader"
  role             = aws_iam_role.iot_history_lambda_role.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.iot_history_zip.output_path
  source_code_hash = data.archive_file.iot_history_zip.output_base64sha256
  memory_size      = 256
  timeout          = 15

  vpc_config {
    subnet_ids         = [aws_subnet.public_1.id, aws_subnet.public_2.id]
    security_group_ids = [aws_security_group.app_sg.id]
  }

  environment {
    variables = {
      DATABASE_URL        = "mysql+pymysql://${var.db_username}:${var.db_password}@${aws_db_instance.mysql.endpoint}/${aws_db_instance.mysql.db_name}"
      DYNAMODB_TABLE_NAME = aws_dynamodb_table.iot_raw_measurements.name
      S3_BUCKET_NAME      = aws_s3_bucket.iot_snapshots.id
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.iot_history_logs,
    aws_iam_role_policy_attachment.iot_history_vpc_access
  ]
}

resource "aws_apigatewayv2_integration" "iot_history_integration" {
  api_id                 = aws_apigatewayv2_api.iot_http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.iot_history.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "iot_get_history" {
  api_id    = aws_apigatewayv2_api.iot_http_api.id
  route_key = "GET /sensors/{sensor_id}/history"
  target    = "integrations/${aws_apigatewayv2_integration.iot_history_integration.id}"
}

resource "aws_lambda_permission" "iot_apigw_history" {
  statement_id  = "AllowExecutionFromAPIGatewayHistory"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.iot_history.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.iot_http_api.execution_arn}/*/*"
}