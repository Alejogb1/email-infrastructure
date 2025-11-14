# CloudWatch Alarms for KPIs
resource "aws_cloudwatch_metric_alarm" "bounce_rate_alarm" {
  alarm_name          = "${var.project_name}-bounce-rate-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "BounceRate"
  namespace           = "AWS/SES"
  period              = 3600  # 1 hour
  statistic           = "Average"
  threshold           = 5  # 5% bounce rate
  alarm_description   = "Alarm when bounce rate exceeds 5%"
  alarm_actions       = []  # Add SNS topic ARN for notifications

  dimensions = {
    ConfigurationSet = aws_ses_configuration_set.main.name
  }
}

resource "aws_cloudwatch_metric_alarm" "complaint_rate_alarm" {
  alarm_name          = "${var.project_name}-complaint-rate-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ComplaintRate"
  namespace           = "AWS/SES"
  period              = 3600
  statistic           = "Average"
  threshold           = 0.1  # 0.1% complaint rate
  alarm_description   = "Alarm when complaint rate exceeds 0.1%"
  alarm_actions       = []

  dimensions = {
    ConfigurationSet = aws_ses_configuration_set.main.name
  }
}

resource "aws_cloudwatch_metric_alarm" "send_throttle_alarm" {
  alarm_name          = "${var.project_name}-send-throttle-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Send"
  namespace           = "AWS/SES"
  period              = 300  # 5 minutes
  statistic           = "Sum"
  threshold           = 10  # Throttled sends
  alarm_description   = "Alarm when SES sends are throttled"
  alarm_actions       = []

  dimensions = {
    ConfigurationSet = aws_ses_configuration_set.main.name
  }
}

# CloudWatch Dashboard
resource "aws_cloudwatch_dashboard" "email_metrics" {
  dashboard_name = "${var.project_name}-email-dashboard-${var.environment}"

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          metrics = [
            ["AWS/SES", "Send", "ConfigurationSet", aws_ses_configuration_set.main.name]
          ]
          view    = "timeSeries"
          stacked = false
          region  = var.aws_region
          title   = "Email Send Volume"
          period  = 3600
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 0
        width  = 12
        height = 6
        properties = {
          metrics = [
            ["AWS/SES", "BounceRate", "ConfigurationSet", aws_ses_configuration_set.main.name],
            ["AWS/SES", "ComplaintRate", "ConfigurationSet", aws_ses_configuration_set.main.name]
          ]
          view    = "timeSeries"
          stacked = false
          region  = var.aws_region
          title   = "Bounce and Complaint Rates"
          period  = 3600
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 6
        width  = 12
        height = 6
        properties = {
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.scraper.function_name],
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.deduplicator.function_name],
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.sender.function_name]
          ]
          view    = "timeSeries"
          stacked = false
          region  = var.aws_region
          title   = "Lambda Invocations"
          period  = 3600
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 6
        width  = 12
        height = 6
        properties = {
          metrics = [
            ["AWS/SQS", "NumberOfMessagesSent", "QueueName", aws_sqs_queue.email_batches.name],
            ["AWS/SQS", "NumberOfMessagesReceived", "QueueName", aws_sqs_queue.email_batches.name]
          ]
          view    = "timeSeries"
          stacked = false
          region  = var.aws_region
          title   = "SQS Message Flow"
          period  = 3600
        }
      }
    ]
  })
}
