import json
import os
import boto3

# Environment variables
DYNAMODB_TABLE = os.environ['DYNAMODB_TABLE']

# AWS clients
dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(DYNAMODB_TABLE)

def lambda_handler(event, context):
    """
    Bounce Handler Lambda: Processes SNS notifications from SES for bounces/complaints,
    updates DynamoDB to maintain reputation.
    """
    try:
        # SNS event
        message = json.loads(event['Records'][0]['Sns']['Message'])
        notification_type = message.get('notificationType')

        if notification_type in ['Bounce', 'Complaint']:
            # Extract affected emails
            if notification_type == 'Bounce':
                bounced_recipients = message.get('bounce', {}).get('bouncedRecipients', [])
                for recipient in bounced_recipients:
                    email = recipient.get('emailAddress')
                    update_bounce(email)
            elif notification_type == 'Complaint':
                complained_recipients = message.get('complaint', {}).get('complainedRecipients', [])
                for recipient in complained_recipients:
                    email = recipient.get('emailAddress')
                    update_complaint(email)

        return {
            'statusCode': 200,
            'body': json.dumps({'message': 'Processed notification'})
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }

def update_bounce(email):
    """Increment bounce count and update reputation."""
    try:
        table.update_item(
            Key={'email': email},
            UpdateExpression='SET bounce_count = bounce_count + :inc, reputation_score = reputation_score - :dec',
            ExpressionAttributeValues={
                ':inc': 1,
                ':dec': 0.1  # Decrease reputation
            }
        )
    except Exception as e:
        print(f"Failed to update bounce for {email}: {str(e)}")

def update_complaint(email):
    """Set complaint flag and update reputation."""
    try:
        table.update_item(
            Key={'email': email},
            UpdateExpression='SET complaint_flag = :flag, reputation_score = reputation_score - :dec',
            ExpressionAttributeValues={
                ':flag': True,
                ':dec': 0.5  # Larger decrease for complaints
            }
        )
    except Exception as e:
        print(f"Failed to update complaint for {email}: {str(e)}")

# Note: SES automatically adds bounced emails to suppression list if configured
