# DynamoDB Constraints and Optimization Strategies

## Overview
DynamoDB is a NoSQL database service from AWS that provides fast, scalable storage with a serverless model. However, it has several constraints that can impact cost, performance, and scalability for high-volume email processing pipelines. This document outlines key constraints and strategies to minimize reliance on DynamoDB, including free/slower alternatives where applicable.

## Key Constraints

### 1. Throughput Limits
- **Read Capacity Units (RCU)**: 1 RCU = 1 strongly consistent read/sec or 2 eventually consistent reads/sec of up to 4KB.
- **Write Capacity Units (WCU)**: 1 WCU = 1 write/sec of up to 1KB.
- **On-Demand Mode**: No predefined limits, but costs scale with usage (more expensive for bursty workloads).
- **Provisioned Mode**: Fixed RCU/WCU limits; throttling occurs if exceeded.
- **Impact**: For 50k emails/day (~2k/hour), frequent reads/writes can hit limits or incur high costs.

### 2. Item Size Limits
- Maximum item size: 400KB.
- Attributes: Up to 32KB per attribute (e.g., email body or metadata).
- **Impact**: Large email metadata or attachments could exceed limits; requires careful schema design.

### 3. Partition Key Constraints
- Partition key determines data distribution across partitions.
- Hot partitions: Uneven access patterns can cause throttling.
- **Impact**: Using email as PK might create hotspots if emails are processed in batches.

### 4. Query and Indexing Limits
- Global Secondary Indexes (GSI): Up to 20 per table; add cost and complexity.
- Local Secondary Indexes (LSI): Up to 5 per table.
- Scan operations: Expensive and slow for large tables.
- **Impact**: Complex queries (e.g., filtering by category/city) require GSIs, increasing costs.

### 5. Cost Structure
- On-Demand: $1.25 per million RCU; $1.25 per million WCU.
- Provisioned: $0.00013 per RCU/hour; $0.00065 per WCU/hour.
- Storage: $0.25/GB/month.
- Free Tier: 25GB storage, 200 million requests/month (limited for high volume).
- **Impact**: At 50k emails/day, costs could reach $5-10/month just for DynamoDB if not optimized.

### 6. Scalability and Latency
- Global Tables: Multi-region replication adds complexity and cost.
- Eventual Consistency: Default; strong consistency doubles RCU cost.
- **Impact**: High latency for cross-region access; not ideal for real-time processing.

### 7. Other Limits
- Tables per account: 256 (default; can increase).
- Concurrent operations: Limited by Lambda concurrency.
- Backup/Restore: Point-in-time recovery available but adds cost.

## Strategies to Minimize Reliance on DynamoDB

### 1. Optimize Schema and Access Patterns
- Use composite keys (PK + SK) to avoid hot partitions (e.g., PK: category_city, SK: email).
- Batch writes: Group 25 items per batch to reduce WCU usage.
- Use TTL (Time-to-Live) for temporary data (e.g., delete old emails after 30 days).
- Precompute aggregates: Store summary stats in separate items to reduce queries.

### 2. Reduce Read/Write Frequency
- Cache frequently accessed data in Lambda (e.g., using in-memory dict for deduplication).
- Use SQS/SNS for buffering: Process emails in batches without immediate DB writes.
- Asynchronous updates: Queue reputation updates instead of real-time writes.

### 3. Offload to Cheaper Storage
- **Amazon S3**: Store raw scraped data or large attributes in S3 buckets (free tier: 5GB, $0.023/GB after).
  - Use S3 for archival; DynamoDB for active processing.
  - Cost: Much cheaper for bulk storage.
- **Amazon S3 Select**: Query CSV/JSON in S3 without full scans.

### 4. Free or Low-Cost Alternatives
- **AWS Free Tier**: Leverage for development/testing (25GB storage, 200M requests).
- **Amazon RDS (Free Tier)**: MySQL/PostgreSQL with 750 hours/month free.
  - Slower (relational queries), but free for small workloads.
  - Use for metadata if DynamoDB costs escalate.
- **ElastiCache (Redis)**: In-memory caching; free tier available.
  - Use for fast deduplication checks before DynamoDB writes.
- **Local Storage in Lambda**: For temporary processing (e.g., /tmp directory, up to 512MB).
- **Open-Source Alternatives**: If not AWS-bound, consider MongoDB Atlas (free tier) or self-hosted databases, but increases complexity.

### 5. Hybrid Approach for Email Pipeline
- **Scraping Phase**: Store raw emails in S3; use DynamoDB only for deduplicated, validated emails.
- **Sending Phase**: Use DynamoDB for active sends; archive to S3 after.
- **Reputation Tracking**: Batch updates to DynamoDB; use SQS for queuing.
- **Monitoring**: Use CloudWatch instead of DB queries for KPIs.

### 6. Cost Optimization Tips
- Switch to On-Demand for variable loads.
- Monitor with CloudWatch: Set alarms for throttling.
- Use DynamoDB Streams: Trigger Lambdas for updates instead of polling.
- Compress data: Reduce item sizes with gzip.

## Recommended Alternatives by Use Case

| Use Case | DynamoDB Fit | Alternative | Rationale |
|----------|--------------|-------------|-----------|
| Deduplication | Good | ElastiCache (Redis) | Faster lookups, free tier; reduce DB writes. |
| Email Storage | Moderate | S3 + DynamoDB | S3 for bulk/raw data; DB for indexed access. |
| Reputation Updates | Good | SQS Buffering | Batch updates to minimize writes. |
| Analytics/Queries | Poor | RDS or Redshift | Relational queries cheaper for complex filters. |
| Temporary Data | Good | Lambda /tmp | No cost for ephemeral storage. |

## Conclusion
DynamoDB is suitable for this pipeline due to its scalability, but constraints like costs and throughput limits necessitate optimization. By offloading to S3, using caching, and batching operations, we can reduce reliance and costs. For free/slower options, leverage AWS free tiers or RDS for non-critical paths. Monitor usage closely to avoid throttling.

## References
- AWS DynamoDB Limits: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Limits.html
- Cost Calculator: https://calculator.aws/
- Free Tier Details: https://aws.amazon.com/free/</content>
