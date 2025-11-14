import json
import os
import boto3
from datetime import datetime

# Environment variables
DYNAMODB_TABLE = os.environ['DYNAMODB_TABLE']
SES_CONFIG_SET = os.environ['SES_CONFIG_SET']

# AWS clients
dynamodb = boto3.resource('dynamodb')
ses = boto3.client('ses')
table = dynamodb.Table(DYNAMODB_TABLE)

def lambda_handler(event, context):
    """
    Sender Lambda: Consumes SQS messages, sends bulk emails via SES SendBulkTemplatedEmail.
    Updates DynamoDB with send stats.
    """
    try:
        # Event from SQS
        records = event.get('Records', [])
        for record in records:
            body = json.loads(record['body'])
            emails = body.get('emails', [])

            if emails:
                # Send bulk email
                response = ses.send_bulk_templated_email(
                    Source='your-verified-email@example.com',  # Replace with verified SES email
                    Template='YourEmailTemplate',  # Create in SES console
                    ConfigurationSetName=SES_CONFIG_SET,
                    DefaultTemplateData=json.dumps({
                        'subject': 'Your Outreach Subject',
                        'body': 'Personalized content here',
                        'opt_out_link': 'https://yourdomain.com/unsubscribe'  # Compliance
                    }),
                    Destinations=[
                        {
                            'Destination': {'ToAddresses': [email]},
                            'ReplacementTemplateData': json.dumps({'email': email})
                        } for email in emails
                    ]
                )

                # Update DynamoDB for each email
                update_send_stats(emails, response)

        return {
            'statusCode': 200,
            'body': json.dumps({'message': f'Sent to {len(emails)} emails'})
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }

def update_send_stats(emails, ses_response):
    """Update send counts in DynamoDB."""
    for email in emails:
        try:
            table.update_item(
                Key={'email': email},
                UpdateExpression='SET sends_count = sends_count + :inc, last_sent_at = :time',
                ExpressionAttributeValues={
                    ':inc': 1,
                    ':time': datetime.utcnow().isoformat()
                }
            )
        except Exception as e:
            print(f"Failed to update {email}: {str(e)}")

# Note: Create SES email template in console or via API
# Example template data: Subject, HtmlPart, TextPart with placeholders
