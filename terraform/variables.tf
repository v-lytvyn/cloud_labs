variable "db_username" {
  type = string
}

variable "db_password" {
  type      = string
  sensitive = true
}

variable "api_key" {
  description = "Secret API key required in x-api-key header for IoT telemetry"
  type        = string
  sensitive   = true
}