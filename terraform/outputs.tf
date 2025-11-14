output "ses_domain_identity_arn" {
  description = "ARN of the SES domain identity"
  value       = aws_ses_domain_identity.main.arn
}

output "dynamodb_table_name" {
  description = "Name of the DynamoDB table"
  value       = aws_dynamodb_table.emails.name
}

output "sqs_queue_url" {
  description = "URL of the SQS queue"
  value       = aws_sqs_queue.email_batches.url
}

output "sns_topic_arn" {
  description = "ARN of the SNS topic"
  value       = aws_sns_topic.bounce_complaint.arn
}

output "s3_bucket_name" {
  description = "Name of the S3 bucket for raw emails"
  value       = aws_s3_bucket.raw_emails.bucket
}

output "lambda_scraper_arn" {
  description = "ARN of the scraper Lambda function"
  value       = aws_lambda_function.scraper.arn
}

output "lambda_deduplicator_arn" {
  description = "ARN of the deduplicator Lambda function"
  value       = aws_lambda_function.deduplicator.arn
}

output "lambda_sender_arn" {
  description = "ARN of the sender Lambda function"
  value       = aws_lambda_function.sender.arn
}

output "lambda_bounce_handler_arn" {
  description = "ARN of the bounce handler Lambda function"
  value       = aws_lambda_function.bounce_handler.arn
}
