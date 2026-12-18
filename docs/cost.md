# What it costs (for the Finance Lead)

**Live estimate:** [AWS Pricing Calculator, eu-west-1, 10,000 orders a month](https://calculator.aws/#/estimate?id=550ba88c7dd403950ba1c3b2ce7b7d8624df880a)
(public link, valid until December 2027). It uses list prices for Europe (Ireland), with no
free tier, and each line's description says what was counted.

| | Monthly |
|---|---|
| **The whole system at 10,000 orders a month** | **$4.31** |
| Part that bills even with no orders (idle) | ≈ $1.70 |
| Part that grows with orders | ≈ $2.33, so **≈ $0.23 per 1,000 orders** |

## When nobody is using it

There is no server to keep running. Lambda, API Gateway, EventBridge, Pipes, SNS, SES and
on-demand DynamoDB charge per request, so zero requests cost zero. Three things still bill:

| Item that bills when idle | Monthly (list) |
|---|---|
| Secrets Manager: the GitHub token Amplify builds with (1 secret) | $0.40 |
| SQS: Lambda keeps long-polling each of the 5 consumer queues (about 5 pollers per queue, one call every 20 s each, about 3.2 million calls a month) | ≈ $1.30 (≈ $0.90 after the 1 million free SQS calls) |
| DynamoDB storage (1 GB estimated; the first 25 GB are free) | ≈ $0.28 (≈ $0 with the free tier) |
| S3 photo storage, which grows with use (about 2 MB per order) | $0.023 per GB |
| **Total idle** | **≈ $1.70 at list price, ≈ $1.30 with free tiers** |

For comparison, the smallest always-on server design (two small EC2 instances for
availability, a load balancer and a small database) costs roughly **$50 to $60 a month
even at night with no orders**.

## Per 1,000 orders

Assumptions: 2 riders; each customer checks their orders 3 times; riders refresh the
list 3 times per order; a photo is about 2 MB.

| Service | What is counted per order | Per 1,000 orders |
|---|---|---|
| API Gateway (HTTP API) | 8 requests | $0.009 |
| Lambda (arm64, 256 MB, ~150 ms) | ~15 invocations | $0.010 |
| DynamoDB on-demand | ~8 writes, ~10 reads | $0.007 |
| EventBridge custom events, archive and Pipes | 2 events | $0.003 |
| SQS (message traffic only) | 5 messages × ~3 calls | $0.006 |
| SNS email to riders | 1 publish, 2 emails | $0.038 |
| SES email to the customer | 1 email | $0.100 |
| S3 upload, read and the photo's storage (first month) | 1 PUT, 1 GET, 2 MB | $0.051 |
| CloudWatch Logs ingestion | ~15 KB | $0.009 |
| **Total** | | **≈ $0.23** |

About 60% of the per-order cost is email. The compute is a few cents per thousand orders,
and it scales down to nothing by itself.

## Why this design

- **Almost no idle bill:** about $1.70 a month when quiet, against $50 or more for servers.
- **Scaling with no work:** Lambda, SQS and DynamoDB on-demand absorb a sales-day peak
  with no capacity planning. API throttling (25 requests/second, burst of 50) caps runaway cost.
- **No servers to run:** no patching, no on-call for instances, no capacity reviews.
- **Costs are isolated:** each part's spend shows up separately under the `Project` and
  `Environment` tags.
- **Where to save next:** the idle SQS polling is the largest fixed line. If it mattered,
  the alert queues could be merged, but each part would lose its own buffer and retry.
