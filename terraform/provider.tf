terraform {
  required_providers {
    archive = {
      source = "hashicorp/archive"
    }
  }
}

provider "aws" {
  region = "eu-north-1"
}