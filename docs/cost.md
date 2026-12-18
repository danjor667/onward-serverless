# What it costs (for the Finance Lead)

Estimates for **eu-west-1** at public on-demand prices, before free tiers. Check them
with the AWS Pricing Calculator before presenting, since prices change.

## When nobody is using it

No compute runs while the system is idle. Lambda, API Gateway, SQS, EventBridge, Pipes,
SNS, SES and on-demand DynamoDB charge per request, so zero requests cost zero.

| Item that still bills when idle | Monthly |
|---|---|
| Secrets Manager: the GitHub token for Amplify (1 secret) | $0.40 |
| S3 storage for delivery photos (grows with use: about 2 MB per order) | $0.023 per GB |
| DynamoDB storage and point-in-time recovery (first 25 GB of storage is free) | ≈ $0.00 |
| Amplify hosting storage for a few static files | ≈ $0.00 |
| CloudWatch Logs storage | ≈ $0.00 |
| **Total idle** | **≈ $0.40 to $0.50** |

For comparison, the smallest always-on server design (two small EC2 instances for
availability, a load balancer and a small database) costs roughly **$50 to $60 a month
even at night with no orders**.

## Per 1,000 orders

Assumptions: 2 riders; each customer checks their orders 3 times; riders refresh the
list 3 times per order; a photo is about 2 MB.

| Service | What is counted per order | Per 1,000 orders |
|---|---|---|
| API Gateway (HTTP API, $1.00 per million) | 8 requests | $0.008 |
| Lambda (arm64, 256 MB, ~150 ms) | ~15 invocations | $0.011 |
| DynamoDB on-demand | ~8 writes, ~10 reads | $0.007 |
| EventBridge Pipes + custom events | 2 events | $0.003 |
| SQS | 5 messages × ~3 calls | $0.006 |
| SNS email to riders ($2 per 100,000) | 2 emails | $0.040 |
| SES email to customers ($0.10 per 1,000) | 1 email | $0.100 |
| S3 uploads and storage (first month) | 1 upload, 2 MB | $0.051 |
| CloudWatch Logs ingestion | ~15 KB | $0.009 |
| **Total** | | **≈ $0.24** |

About 60% of the cost is email. The compute is a few cents per thousand orders, and
it scales down to nothing by itself.

## Why this design

- **No idle bill:** every component bills per request, so a quiet night costs nothing.
- **Scaling with no work:** Lambda, SQS and DynamoDB on-demand absorb a sales-day peak
  with no capacity planning. API throttling (25 requests/second, burst of 50) caps runaway cost.
- **No servers to run:** no patching, no on-call for instances, no capacity reviews.
- **Costs are isolated:** each part's spend shows up separately under the `Project` and
  `Environment` tags.
