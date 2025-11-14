# SES Configuration
resource "aws_ses_domain_identity" "main" {
  domain = var.ses_domain
}

resource "aws_ses_domain_dkim" "main" {
  domain = aws_ses_domain_identity.main.domain
}

resource "aws_ses_configuration_set" "main" {
  name = "${var.project_name}-config-set"

  reputation_metrics_enabled = true

  sending_enabled = true
}

resource "aws_ses_event_destination" "sns_bounce_complaint" {
  name                   = "${var.project_name}-sns-destination"
  configuration_set_name = aws_ses_configuration_set.main.name
  enabled                = true
  matching_types         = ["bounce", "complaint"]

  sns_destination {
    topic_arn = aws_sns_topic.bounce_complaint.arn
  }
}

# DynamoDB Table for Emails
resource "aws_dynamodb_table" "emails" {
  name         = "${var.project_name}-emails-${var.environment}"
  billing_mode = var.dynamodb_billing_mode
  hash_key     = "email"

  attribute {
    name = "email"
    type = "S"
  }

  attribute {
    name = "category_city"
    type = "S"
  }

  global_secondary_index {
    name            = "CategoryCityIndex"
    hash_key        = "category_city"
    projection_type = "ALL"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  tags = {
    Name        = "${var.project_name}-emails"
    Environment = var.environment
  }
}

# SQS Queue for Email Batches
resource "aws_sqs_queue" "email_batches" {
  name                       = "${var.project_name}-email-batches-${var.environment}"
  visibility_timeout_seconds = 300
  message_retention_seconds  = 1209600  # 14 days
  delay_seconds              = 0
  max_message_size           = 262144   # 256KB

  tags = {
    Name        = "${var.project_name}-sqs"
    Environment = var.environment
  }
}

# SNS Topic for Bounces/Complaints
resource "aws_sns_topic" "bounce_complaint" {
  name = "${var.project_name}-bounce-complaint-${var.environment}"

  tags = {
    Name        = "${var.project_name}-sns"
    Environment = var.environment
  }
}

# S3 Bucket for Raw Scraped Data (to minimize DynamoDB reliance)
resource "aws_s3_bucket" "raw_emails" {
  bucket = "${var.project_name}-raw-emails-${var.environment}"

  tags = {
    Name        = "${var.project_name}-s3"
    Environment = var.environment
  }
}

resource "aws_s3_bucket_versioning" "raw_emails" {
  bucket = aws_s3_bucket.raw_emails.id
  versioning_configuration {
    status = "Enabled"
  }
}

# IAM Roles and Policies
resource "aws_iam_role" "lambda_role" {
  name = "${var.project_name}-lambda-role-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_role_policy" "lambda_policy" {
  name = "${var.project_name}-lambda-policy-${var.environment}"
  role = aws_iam_role.lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:UpdateItem",
          "dynamodb:BatchWriteItem",
          "dynamodb:Query"
        ]
        Resource = aws_dynamodb_table.emails.arn
      },
      {
        Effect = "Allow"
        Action = [
          "sqs:SendMessage",
          "sqs:ReceiveMessage",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes"
        ]
        Resource = aws_sqs_queue.email_batches.arn
      },
      {
        Effect = "Allow"
        Action = [
          "ses:SendBulkTemplatedEmail",
          "ses:GetSendQuota"
        ]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:PutObject",
          "s3:ListBucket"
        ]
        Resource = [
          aws_s3_bucket.raw_emails.arn,
          "${aws_s3_bucket.raw_emails.arn}/*"
        ]
      },
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "arn:aws:logs:*:*:*"
      },
      {
        Effect = "Allow"
        Action = [
          "sns:Publish"
        ]
        Resource = aws_sns_topic.bounce_complaint.arn
      }
    ]
  })
}

# Lambda Functions
resource "aws_lambda_function" "scraper" {
  function_name = "${var.project_name}-scraper-${var.environment}"
  runtime       = var.lambda_runtime
  handler       = "lambda_function.lambda_handler"
  role          = aws_iam_role.lambda_role.arn

  filename         = "../lambdas/scraper/lambda.zip"
  source_code_hash = filebase64sha256("../lambdas/scraper/lambda.zip")

  environment {
    variables = {
      S3_BUCKET = aws_s3_bucket.raw_emails.bucket
      DYNAMODB_TABLE = aws_dynamodb_table.emails.name
    }
  }

  timeout = 300  # 5 minutes

  tags = {
    Name        = "${var.project_name}-scraper"
    Environment = var.environment
  }
}

resource "aws_lambda_function" "deduplicator" {
  function_name = "${var.project_name}-deduplicator-${var.environment}"
  runtime       = var.lambda_runtime
  handler       = "lambda_function.lambda_handler"
  role          = aws_iam_role.lambda_role.arn

  filename         = "../lambdas/deduplicator/lambda.zip"
  source_code_hash = filebase64sha256("../lambdas/deduplicator/lambda.zip")

  environment {
    variables = {
      S3_BUCKET = aws_s3_bucket.raw_emails.bucket
      DYNAMODB_TABLE = aws_dynamodb_table.emails.name
      SQS_QUEUE_URL = aws_sqs_queue.email_batches.url
    }
  }

  timeout = 300

  tags = {
    Name        = "${var.project_name}-deduplicator"
    Environment = var.environment
  }
}

resource "aws_lambda_function" "sender" {
  function_name = "${var.project_name}-sender-${var.environment}"
  runtime       = var.lambda_runtime
  handler       = "lambda_function.lambda_handler"
  role          = aws_iam_role.lambda_role.arn

  filename         = "../lambdas/sender/lambda.zip"
  source_code_hash = filebase64sha256("../lambdas/sender/lambda.zip")

  environment {
    variables = {
      DYNAMODB_TABLE = aws_dynamodb_table.emails.name
      SES_CONFIG_SET = aws_ses_configuration_set.main.name
    }
  }

  timeout = 300

  tags = {
    Name        = "${var.project_name}-sender"
    Environment = var.environment
  }
}

resource "aws_lambda_function" "bounce_handler" {
  function_name = "${var.project_name}-bounce-handler-${var.environment}"
  runtime       = var.lambda_runtime
  handler       = "lambda_function.lambda_handler"
  role          = aws_iam_role.lambda_role.arn

  filename         = "../lambdas/bounce_handler/lambda.zip"
  source_code_hash = filebase64sha256("../lambdas/bounce_handler/lambda.zip")

  environment {
    variables = {
      DYNAMODB_TABLE = aws_dynamodb_table.emails.name
    }
  }

  timeout = 60

  tags = {
    Name        = "${var.project_name}-bounce-handler"
    Environment = var.environment
  }
}

# Event Sources
resource "aws_lambda_event_source_mapping" "sqs_to_sender" {
  event_source_arn = aws_sqs_queue.email_batches.arn
  function_name    = aws_lambda_function.sender.arn
  batch_size       = 1  # One message at a time for batches of 50
}

resource "aws_sns_topic_subscription" "bounce_handler" {
  topic_arn = aws_sns_topic.bounce_complaint.arn
  protocol  = "lambda"
  endpoint  = aws_lambda_function.bounce_handler.arn
}

resource "aws_lambda_permission" "sns_invoke_bounce_handler" {
  statement_id  = "AllowSNSInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.bounce_handler.function_name
  principal     = "sns.amazonaws.com"
  source_arn    = aws_sns_topic.bounce_complaint.arn
}

# EventBridge Scheduler for Scraping
resource "aws_scheduler_schedule" "daily_scraper" {
  name       = "${var.project_name}-daily-scraper-${var.environment}"
  group_name = "default"

  schedule_expression = "cron(0 9 * * ? *)"  # Daily at 9 AM UTC

  target {
    arn      = aws_lambda_function.scraper.arn
    role_arn = aws_iam_role.eventbridge_scheduler.arn
  }
}

resource "aws_iam_role" "eventbridge_scheduler" {
  name = "${var.project_name}-eventbridge-scheduler-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "scheduler.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_role_policy" "eventbridge_scheduler_policy" {
  name = "${var.project_name}-eventbridge-scheduler-policy-${var.environment}"
  role = aws_iam_role.eventbridge_scheduler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "lambda:InvokeFunction"
        Resource = aws_lambda_function.scraper.arn
      }
    ]
  })
}
