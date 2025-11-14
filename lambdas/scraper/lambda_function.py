import json
import os
import re
import boto3
import requests
import dns.resolver
import smtplib
import time
import whois
from datetime import datetime
from urllib.parse import urlparse

# Environment variables
S3_BUCKET = os.environ['S3_BUCKET']
DYNAMODB_TABLE = os.environ['DYNAMODB_TABLE']

# AWS clients
s3 = boto3.client('s3')
dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(DYNAMODB_TABLE)

# Email patterns (subset of 35+ patterns)
EMAIL_PATTERNS = [
    '{first}@{domain}',
    '{last}@{domain}',
    '{first}.{last}@{domain}',
    '{first}{last}@{domain}',
    '{first}_{last}@{domain}',
    '{f}{last}@{domain}',
    '{first}{l}@{domain}',
    'info@{domain}',
    'contact@{domain}',
    'admin@{domain}',
    'support@{domain}',
    'sales@{domain}',
    'hello@{domain}',
    'owner@{domain}',
    'founder@{domain}',
    'ceo@{domain}',
    'manager@{domain}',
    'director@{domain}',
    'orders@{domain}',  # E-commerce focus
    'shop@{domain}',
    'store@{domain}',
    'mail@{domain}',
    'email@{domain}',
    'webmaster@{domain}',
    'postmaster@{domain}',
]

def lambda_handler(event, context):
    """
    Scraper Lambda: Handles any search query or website domain.
    For queries: searches via SearxNG, finds websites, generates emails.
    For domains: generates emails directly.
    Stores verified emails in S3 for deduplication.
    """
    try:
        all_verified_emails = []
        delay = 1  # Seconds between checks

        # Handle search queries
        queries = event.get('queries', [])
        for query in queries:
            websites = search_websites(query)
            for website in websites:
                verified_emails = process_website(website, event.get('owner_name', 'John Doe'))
                all_verified_emails.extend(verified_emails)

        # Handle direct websites/domains
        websites = event.get('websites', [])
        for website in websites:
            verified_emails = process_website(website, event.get('owner_name', 'John Doe'))
            all_verified_emails.extend(verified_emails)

        # Default examples if no input
        if not queries and not websites:
            default_websites = ['https://example-dentist.com']
            for website in default_websites:
                verified_emails = process_website(website, 'John Doe')
                all_verified_emails.extend(verified_emails)

        # Store verified emails in S3
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        key = f"verified_emails/{timestamp}.json"
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=key,
            Body=json.dumps(all_verified_emails),
            ContentType='application/json'
        )

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': f'Generated and verified {len(all_verified_emails)} emails',
                's3_key': key
            })
        }

    except Exception as e:
        print(f"Error: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }

def search_websites(query):
    """Search for websites using SearxNG."""
    try:
        # Placeholder for SearxNG API call
        searxng_url = "https://your-searxng-instance/search"  # Replace with actual
        params = {
            'q': query,
            'format': 'json',
            'engines': 'google',
            'limit': 10
        }
        response = requests.get(searxng_url, params=params, timeout=10)
        results = response.json().get('results', [])

        websites = []
        for result in results:
            url = result.get('url', '')
            if url and is_valid_website(url):
                websites.append(url)

        return websites[:5]  # Limit to 5 websites per query

    except Exception as e:
        print(f"SearxNG search failed: {str(e)}")
        return []

def is_valid_website(url):
    """Basic check if URL looks like a valid website."""
    return url.startswith('http') and 'google' not in url and 'facebook' not in url

def process_website(website, owner_name):
    """Process a single website: get real names, generate and verify emails."""
    verified_emails = []
    domain = extract_domain(website)

    if domain:
        # Get real owner names from WHOIS and GitHub
        real_names = get_real_names(domain)

        # If no real names found, use provided or default
        if not real_names:
            real_names = [owner_name or 'John Doe']

        for name in real_names[:3]:  # Limit to 3 names per domain
            first, last = parse_name(name)
            emails = generate_emails(domain, first, last)

            for email in emails:
                status = verify_email(email)
                if status in ['valid', 'catch-all']:
                    verified_emails.append({
                        'website': website,
                        'domain': domain,
                        'owner': name,
                        'email': email,
                        'status': status,
                        'catch_all': status == 'catch-all',
                        'mx_valid': check_mx(domain),
                        'verified_at': datetime.utcnow().isoformat()
                    })
                time.sleep(1)  # Rate limiting

    return verified_emails

def get_real_names(domain):
    """Get real owner names from WHOIS and GitHub."""
    names = []

    # WHOIS lookup
    try:
        w = whois.whois(domain)
        registrant = w.get('registrant_name') or w.get('name')
        if registrant and isinstance(registrant, str):
            names.append(registrant.strip())
    except:
        pass

    # GitHub email search (hacky way)
    try:
        github_names = search_github_for_emails(domain)
        names.extend(github_names)
    except:
        pass

    return list(set(names))  # Deduplicate

def search_github_for_emails(domain):
    """Search GitHub for emails associated with domain."""
    names = []
    try:
        # Search GitHub code for emails from this domain
        query = f'"{domain}" filename:*.md OR filename:*.txt OR filename:*.json'
        url = f'https://api.github.com/search/code?q={query}&per_page=5'
        headers = {'Accept': 'application/vnd.github.v3+json'}
        response = requests.get(url, headers=headers, timeout=10)

        if response.status_code == 200:
            results = response.json().get('items', [])
            for item in results:
                # Get file content to extract emails
                content_url = item['url']
                content_response = requests.get(content_url, headers=headers, timeout=10)

                if content_response.status_code == 200:
                    content = content_response.json().get('content', '')
                    # Decode base64 and extract emails
                    import base64
                    decoded = base64.b64decode(content).decode('utf-8', errors='ignore')
                    emails = re.findall(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', decoded)

                    for email in emails:
                        if domain in email:
                            # Extract name from email (e.g., john.doe@domain.com -> John Doe)
                            local = email.split('@')[0]
                            name = local.replace('.', ' ').replace('_', ' ').title()
                            if name and len(name.split()) >= 2:
                                names.append(name)

        return list(set(names))  # Deduplicate
    except:
        return []

def extract_domain(url):
    """Extract clean domain from URL."""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        domain = domain.replace('www.', '').split('.')[0]  # Basic cleaning
        return domain
    except:
        return None

def parse_name(name):
    """Parse first and last name."""
    parts = name.split()
    first = parts[0].lower() if parts else 'john'
    last = parts[-1].lower() if len(parts) > 1 else 'doe'
    return first, last

def generate_emails(domain, first, last):
    """Generate email addresses using patterns."""
    emails = []
    f = first[0]  # First initial
    l = last[0]   # Last initial

    for pattern in EMAIL_PATTERNS:
        try:
            email = pattern.format(
                first=first, last=last, f=f, l=l, domain=domain
            )
            emails.append(email)
        except:
            continue

    return list(set(emails))  # Deduplicate

def verify_email(email):
    """Multi-layer email verification."""
    if not is_valid_syntax(email):
        return 'invalid'

    domain = email.split('@')[1]

    if not check_mx(domain):
        return 'invalid'

    # SMTP verification (basic)
    try:
        smtp_check = check_smtp(email)
        if smtp_check == 'catch-all':
            return 'catch-all'
        elif smtp_check:
            return 'valid'
    except:
        pass

    return 'unknown'

def is_valid_syntax(email):
    """RFC compliant syntax check."""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def check_mx(domain):
    """Check if domain has valid MX records."""
    try:
        dns.resolver.resolve(domain, 'MX')
        return True
    except:
        return False

def check_smtp(email):
    """Basic SMTP server ping and catch-all detection."""
    try:
        domain = email.split('@')[1]
        mx_records = dns.resolver.resolve(domain, 'MX')
        mx_host = str(mx_records[0].exchange).rstrip('.')

        server = smtplib.SMTP(mx_host, timeout=10)
        server.helo()
        server.mail('test@example.com')
        code, message = server.rcpt(email)
        server.quit()

        if code == 250:
            return True
        elif code == 550:
            return False
        else:
            # Could be catch-all
            return 'catch-all'
    except:
        return False

# For SearxNG/Apify integration (commented out):
# def scrape_searxng(query):
#     # Original SearxNG logic here
