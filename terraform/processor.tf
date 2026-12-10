resource "null_resource" "iot_processor_deps" {
  triggers = {
    requirements = filemd5("${path.module}/../functions/processor/requirements.txt")
    handler      = filemd5("${path.module}/../functions/processor/handler.py")
  }

  provisioner "local-exec" {
    command = "python -m pip install -r ../functions/processor/requirements.txt -t .build/processor_pkg --upgrade && copy /Y ..\\functions\\processor\\handler.py .build\\processor_pkg\\handler.py"
  }
}

data "archive_file" "iot_processor_zip" {
  type        = "zip"
  source_dir  = "${path.module}/.build/processor_pkg"
  output_path = "${path.module}/.build/iot_processor.zip"

  depends_on = [null_resource.iot_processor_deps]
}

resource "aws_cloudwatch_log_group" "iot_processor_logs" {
  name              = "/aws/lambda/iot-telemetry-processor"
  retention_in_days = 7
}

resource "aws_iam_role" "iot_processor_lambda_role" {
  name = "iot-processor-lambda-role"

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

resource "aws_iam_role_policy_attachment" "iot_processor_basic_logs" {
  role       = aws_iam_role.iot_processor_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "iot_processor_vpc_access" {
  role       = aws_iam_role.iot_processor_lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "iot_processor_sqs_policy" {
  name = "iot-processor-sqs-read"
  role = aws_iam_role.iot_processor_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes"
      ]
      Resource = aws_sqs_queue.iot_telemetry_queue.arn
    }]
  })
}

resource "aws_lambda_function" "iot_processor" {
  function_name    = "iot-telemetry-processor"
  role             = aws_iam_role.iot_processor_lambda_role.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  filename         = data.archive_file.iot_processor_zip.output_path
  source_code_hash = data.archive_file.iot_processor_zip.output_base64sha256
  memory_size      = 256
  timeout          = 30

  vpc_config {
    subnet_ids         = [aws_subnet.public_1.id, aws_subnet.public_2.id]
    security_group_ids = [aws_security_group.app_sg.id]
  }

   environment {
    variables = {
      DATABASE_URL        = "mysql+pymysql://${var.db_username}:${var.db_password}@${aws_db_instance.mysql.endpoint}/${aws_db_instance.mysql.db_name}"
      DYNAMODB_TABLE_NAME = aws_dynamodb_table.iot_raw_measurements.name
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.iot_processor_logs,
    aws_iam_role_policy_attachment.iot_processor_vpc_access
  ]
}

resource "aws_lambda_event_source_mapping" "iot_sqs_trigger" {
  event_source_arn                   = aws_sqs_queue.iot_telemetry_queue.arn
  function_name                      = aws_lambda_function.iot_processor.arn
  batch_size                         = 25
  maximum_batching_window_in_seconds = 3
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2
  }
}