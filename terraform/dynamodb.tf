resource "aws_dynamodb_table" "iot_raw_measurements" {
  name         = "iot-raw-measurements"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sensor_id"
  range_key    = "measured_at"

  attribute {
    name = "sensor_id"
    type = "S"
  }

  attribute {
    name = "measured_at"
    type = "S"
  }
}

resource "aws_iam_role_policy" "iot_processor_dynamodb_write" {
  name = "iot-processor-dynamodb-write"
  role = aws_iam_role.iot_processor_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:PutItem"]
      Resource = aws_dynamodb_table.iot_raw_measurements.arn
    }]
  })
}

resource "aws_iam_role_policy" "iot_history_dynamodb_read" {
  name = "iot-history-dynamodb-read"
  role = aws_iam_role.iot_history_lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:Query"]
      Resource = aws_dynamodb_table.iot_raw_measurements.arn
    }]
  })
}

output "iot_dynamodb_table_name" {
  description = "DynamoDB table name for raw IoT telemetry"
  value       = aws_dynamodb_table.iot_raw_measurements.name
}

data "aws_subnet" "iot_vpc_ref" {
  id = aws_subnet.public_1.id
}

data "aws_route_tables" "iot_vpc_rts" {
  vpc_id = data.aws_subnet.iot_vpc_ref.vpc_id
}

resource "aws_vpc_endpoint" "dynamodb" {
  vpc_id            = data.aws_subnet.iot_vpc_ref.vpc_id
  service_name      = "com.amazonaws.eu-north-1.dynamodb"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = data.aws_route_tables.iot_vpc_rts.ids
}
