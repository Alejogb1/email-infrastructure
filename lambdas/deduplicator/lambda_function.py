import json
import os
import boto3
import dns.resolver
from datetime import datetime, timedelta

# Environment variables
S3_BUCKET = os.environ['S3_BUCKET']
DYNAMODB_TABLE = os.environ['DYNAMODB_TABLE']
SQS_QUEUE_URL = os.environ['SQS_QUEUE_URL']

# AWS clients
s3 = boto3.client('s3')
dynamodb = boto3.resource('dynamodb')
sqs = boto3.client('sqs')
table = dynamodb.Table(DYNAMODB_TABLE)

def lambda_handler(event, context):
    """
    Deduplicator Lambda: Reads verified emails from S3, deduplicates against DynamoDB,
    stores validated emails, batches into SQS for sending. Minimizes DynamoDB writes.
    """
    try:
        # Assume event contains S3 key from scraper
        s3_key = event.get('s3_key', 'verified_emails/latest.json')

        # Read verified emails from S3
        response = s3.get_object(Bucket=S3_BUCKET, Key=s3_key)
        verified_emails = json.loads(response['Body'].read().decode('utf-8'))

        validated_emails = []
        batch = []

        for email_data in verified_emails:
            email = email_data['email']
            if not is_duplicate(email):
                # Store in DynamoDB (batched to reduce writes)
                item = {
                    'email': email,
                    'source': 'BulkEmailFinder',
                    'source_url': email_data.get('website', 'https://example.com'),
                    'city': 'Buenos Aires',  # Could extract from website or add to scraper
                    'category': 'dentist',  # SMB focus
                    'scraped_at': email_data.get('verified_at', datetime.utcnow().isoformat()),
                    'validation_state': email_data.get('status', 'valid'),
                    'mx_check': email_data.get('mx_valid', True),
                    'last_sent_at': None,
                    'sends_count': 0,
                    'bounce_count': 0,
                    'complaint_flag': False,
                    'reputation_score': 1.0,
                    'tags': ['SMB', 'Argentina', 'verified'],
                    'ttl': int((datetime.utcnow() + timedelta(days=30)).timestamp())  # 30-day TTL
                }
                batch.append(item)

                if len(batch) >= 25:  # Batch size for DynamoDB
                    table.batch_write_item(RequestItems={DYNAMODB_TABLE: [{'PutRequest': {'Item': i}} for i in batch]})
                    validated_emails.extend(batch)
                    batch = []

        # Write remaining batch
        if batch:
            table.batch_write_item(RequestItems={DYNAMODB_TABLE: [{'PutRequest': {'Item': i}} for i in batch]})
            validated_emails.extend(batch)

        # Queue batches of 50 to SQS
        queue_batches(validated_emails)

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': f'Processed {len(validated_emails)} unique verified emails'
            })
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }

def validate_email(email):
    """Basic email validation."""
    import re
    return re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email) is not None

def check_mx(email):
    """Check MX record for email domain."""
    try:
        domain = email.split('@')[1]
        dns.resolver.resolve(domain, 'MX')
        return True
    except:
        return False

def is_duplicate(email):
    """Check if email exists in DynamoDB (cached in Lambda for speed)."""
    # In production, use ElastiCache for faster lookups
    try:
        response = table.get_item(Key={'email': email})
        return 'Item' in response
    except:
        return False

def queue_batches(emails):
    """Queue emails in batches of 50 to SQS."""
    for i in range(0, len(emails), 50):
        batch = emails[i:i+50]
        sqs.send_message(
            QueueUrl=SQS_QUEUE_URL,
            MessageBody=json.dumps({'emails': [e['email'] for e in batch]})
        )
