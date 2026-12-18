# Onward Logistics: order to doorstep, serverless

An event-driven ordering and delivery system on AWS, built with AWS SAM. The app and
the infrastructure live in this one repository: `template.yaml` and its nested stacks in `stacks/` define everything,
including the Amplify-hosted frontend.

- **Architecture diagram:** [open in draw.io](https://app.diagrams.net/#Uhttps%3A%2F%2Fraw.githubusercontent.com%2Fdanjor667%2Fonward-serverless%2Fmain%2Fdocs%2Farchitecture.drawio) (source: [docs/architecture.drawio](docs/architecture.drawio))
- **Cost estimate:** [AWS Pricing Calculator](https://calculator.aws/#/estimate?id=550ba88c7dd403950ba1c3b2ce7b7d8624df880a): $4.31 a month at 10,000 orders, about $1.70 idle; details in [docs/cost.md](docs/cost.md)

## How it fits together

```
 Browser (Amplify-hosted, one app for both roles)
   │  sign up / sign in ──────────────► Cognito user pool (groups: customers, riders)
   │  ID token ──► HTTP API (JWT authorizer) ──► Lambda checks the role claim
   │
   │  ORDERS PART                         DELIVERIES PART
   │  POST /orders ─► Orders table        GET /deliveries ◄─ Deliveries table (open-orders index)
   │  GET  /orders ◄─┘   │ stream         POST /deliveries/{id}/photo ─► presigned S3 POST
   │                     ▼                         browser ──photo──► private S3 bucket
   │              Pipe (outbox) ──► EventBridge bus "OrderPlaced"         │ Object Created
   │                                   ├─► SQS ─► notify-riders ─► SNS ─► every rider (email)
   │                                   └─► SQS ─► accept-order ─► Deliveries table
   │                                                     S3 event ─► SQS ─► complete-delivery
   │                                                     Deliveries stream ─► Pipe (outbox)
   │                             EventBridge bus "OrderDelivered" ◄──────────────┘
   │                                   ├─► SQS ─► mark-delivered ─► Orders table
   │                                   └─► SQS ─► notify-customer ─► SES ─► that customer only
```

- **Parts never call each other.** They announce facts (`OrderPlaced`, `OrderDelivered`)
  on a custom EventBridge bus. Each consumer has its own SQS queue and dead-letter queue (DLQ).
- **Each part owns its data:** Orders table, Deliveries table, and one idempotency table
  per notifier. Nobody reads another part's table.
- **Saving and announcing can't drift apart (stretch goal).** Handlers only write their
  own table. The table's DynamoDB stream feeds an EventBridge Pipe that publishes the
  event: a transactional outbox through change data capture. If the order is saved, it
  will be announced. Details are in [Stretch objective](#stretch-objective-no-silent-orders).
- **Reliable messages:** queues keep messages for 14 days. A failing message is retried
  `MaxReceiveCount` times (default 3), then set aside in its DLQ. `ReportBatchItemFailures`
  stops one bad message from blocking the rest of its batch. Consumers are idempotent:
  conditional writes, plus a claim/complete record before each email.
- **Roles are enforced by the backend.** API Gateway verifies the Cognito token. Each
  Lambda checks the `cognito:groups` claim, which only an admin can change. Self sign-up
  always lands in `customers`; riders are created by a custom resource.
- **Photos never touch our code.** The API returns a 5-minute presigned POST locked to
  one key, an image type and 10 MB. The bucket blocks all public access, so a direct
  request is refused.
- **Riders never see customer details.** Events carry an opaque customer id, never an
  email. The riders' index doesn't even project that id. The customer's email is looked
  up in Cognito only at the moment it is sent.

## Repository layout

```
template.yaml              root stack: parameters, the parts wired together, Amplify, outputs
stacks/events.yaml         shared EventBridge bus and archive
stacks/identity.yaml       Cognito user pool, groups, sign-up trigger, rider seeding
stacks/orders.yaml         orders table and functions, OrderPlaced outbox, order-status consumer
stacks/deliveries.yaml     deliveries table, photo bucket, functions, OrderDelivered outbox
stacks/rider-alerts.yaml   SNS topic, queue + DLQ, rider notifier
stacks/customer-alerts.yaml  SES sender, queue + DLQ, customer notifier
stacks/api.yaml            HTTP API: JWT authorizer, routes to the order and delivery functions
samconfig.toml             test (eu-west-1) and prod (eu-central-1) environments
.github/workflows/         SAM pipeline (GitHub Actions + OIDC, no stored AWS keys)
src/common/                shared helpers: role checks, SQS batches, idempotency
src/identity/              post-confirmation trigger, rider seeding custom resource
src/orders/                place/list orders, outbox mapper, mark delivered
src/deliveries/            accept order, list open, photo URL, complete, outbox mapper
src/notifications/         rider alerts (SNS), customer alerts (SES)
frontend/public/           static web app, no build step (waybill UI)
scripts/demo.sh            live-review helper: break, repair, poison, DLQ, redrive
tests/unit/                pytest suite
docs/cost.md               idle cost and cost per 1,000 orders
docs/architecture.drawio   the architecture diagram (open with draw.io)
```

## Prerequisites

- AWS CLI v2 with credentials for the account, SAM CLI, and Python 3.14 (matches the Lambda runtime)
- A GitHub repository for this code (Amplify builds the frontend from it)

## First deployment (test environment)

1. **GitHub token for Amplify.** Create a classic personal access token with the `repo`
   and `admin:repo_hook` scopes (Amplify adds a webhook so pushes trigger builds). Store
   it in Secrets Manager **in each Region you deploy to**, never in a file:
   ```bash
   read -s GH_TOKEN   # paste, press Enter (keeps it out of shell history)
   aws secretsmanager create-secret --region eu-west-1 --name onward/github-token \
     --secret-string "{\"token\":\"$GH_TOKEN\"}"
   unset GH_TOKEN
   ```
2. **Build and deploy** with your real addresses (at least two riders). The script builds,
   takes the GitHub URL from `origin`, and reuses the sender if it is already an SES identity:
   ```bash
   scripts/deploy.sh test rider.one@example.com,rider.two@example.com you@example.com
   ```
   It runs `sam deploy --config-env test` with those parameters. Without the script, pass
   `--parameter-overrides` yourself; `samconfig.toml` only holds placeholder addresses.
3. **Confirm the emails AWS sends you:**
   - Sender: the SES verification link for `SenderEmail`.
   - Each rider: an Onward invitation with a temporary password (Cognito), and an
     "AWS Notification - Subscription Confirmation" (SNS). They must click it to get order alerts.
   - Each new customer: after signing up, an SES verification link. While SES is in
     the sandbox, the delivery email only reaches verified addresses; the brief expects this.
4. **First frontend build.** Amplify builds on every push. To start the first one now:
   ```bash
   aws amplify start-job --region eu-west-1 --branch-name main --job-type RELEASE \
     --app-id "$(aws cloudformation describe-stacks --region eu-west-1 --stack-name onward-test \
       --query "Stacks[0].Outputs[?OutputKey=='AmplifyAppId'].OutputValue" --output text)"
   ```
   The app URL is the `WebAppUrl` stack output.

**Running the frontend locally:** `frontend/scripts/write-config.sh onward-test eu-west-1`,
then `python3 -m http.server 8080 -d frontend/public` and open http://localhost:8080.

**Adding a rider later:** add their email to `RiderEmails` and deploy again. Existing
riders are left as they are.

## The second environment (prod), deployable with no edits

Every name includes `${ProjectName}-${Stage}` (and the bucket also includes account and
Region). IAM roles get generated names. Nothing in the template is tied to a Region.
So the same template deploys to another Region by changing parameters only:

```bash
aws secretsmanager create-secret --region eu-central-1 --name onward/github-token --secret-string ...
sam build && sam deploy --config-env prod --parameter-overrides Stage=prod ...same parameters...
```

### Pipeline (SAM pipeline tooling)

```bash
sam pipeline bootstrap --stage test --region eu-west-1 --permissions-provider oidc \
  --oidc-provider github-actions --github-org <org> --github-repo <repo> --deployment-branch main
sam pipeline bootstrap --stage prod --region eu-central-1 --permissions-provider oidc \
  --oidc-provider github-actions --github-org <org> --github-repo <repo> --deployment-branch main
```

Bootstrap creates the artifact buckets and the pipeline and CloudFormation execution
roles for each stage. Copy their ARNs and names into GitHub **repository variables**
(they are identifiers, not credentials):
`TESTING_REGION`, `TESTING_PIPELINE_EXECUTION_ROLE`, `TESTING_CLOUDFORMATION_EXECUTION_ROLE`,
`TESTING_ARTIFACTS_BUCKET`, the same four `PROD_*` variables, `RIDER_EMAILS` and `SENDER_EMAIL`.

`.github/workflows/pipeline.yaml` then runs the tests and lint, builds once, packages
for both Regions, and deploys **test** on every push to `main`. **Prod** deploys only
when you start the workflow by hand with `deploy_prod`, which this lab doesn't require.
GitHub authenticates through OIDC, so no AWS keys exist anywhere.

## Proving each check in the live review

Set `STACK=onward-test REGION=eu-west-1` for `scripts/demo.sh`.

| Client check | How to show it |
|---|---|
| Customer signs up, confirms and signs in | Use the web app. The post-confirmation trigger puts them in `customers`. |
| There's no way to sign up as a rider | Group membership is admin-only. A self sign-up always becomes a customer (`identity/post_confirmation.py`). |
| Wrong role refused by the backend | Copy a customer's ID token from the browser (sessionStorage `idToken`), then run `scripts/demo.sh wrong-role "$TOKEN" /deliveries`. Expect HTTP 403. |
| Order emails every rider and shows in their list | Place an order; both riders get the SNS email, and it appears under Open orders. |
| Delivery emails only that customer and shows as delivered | Complete the order with a photo; SES sends to the one address found by customer id. |
| Riders can't see customer details | `GET /deliveries` returns only items, address, note and time. The index doesn't hold the customer id. |
| One part broken, the others keep working | `scripts/demo.sh break customer-alerts` (or any part), then keep ordering and delivering. `scripts/demo.sh status` shows that part's work waiting. |
| Repaired, nothing lost, no duplicates | `scripts/demo.sh repair customer-alerts`: the queue drains. If the instructor broke it by making it fail, messages are in its DLQ: `scripts/demo.sh redrive customer-alerts`. The idempotency table stops any second email. |
| Malformed message doesn't block good ones | `scripts/demo.sh poison rider-alerts`, place a real order (riders still get it), then after about 3 minutes `scripts/demo.sh dlq rider-alerts`. CloudWatch Logs give the reason. |
| Direct photo request refused; photo bypassed our code | `scripts/demo.sh photo-direct <key>` returns 403. The upload goes from the browser straight to S3 (visible in DevTools > Network). |
| No credentials in the repo | The GitHub token is resolved from Secrets Manager at deploy time. Riders get Cognito-generated temporary passwords. The pipeline uses OIDC. |
| Second environment from the same template | See above: `--config-env prod`, only parameters change. |

## Stretch objective: no silent orders

**The gap:** if a handler saves an order and then publishes an event, a crash or timeout
between the two leaves the order saved but never announced (the dual-write problem).

| Option | How it closes the gap | Trade-off |
|---|---|---|
| Write, then publish (naive) | It doesn't | Silent loss on a crash between the two steps |
| Outbox table + scheduled poller | The order and an outbox row are written in one transaction; a poller publishes | Extra table and schedule; adds latency; the poller runs when idle |
| Step Functions saga | A workflow retries the publish | More moving parts, cost per transition, and the save itself still needs coordinating |
| **DynamoDB Streams + EventBridge Pipes (chosen)** | The stream records every committed write; the Pipe publishes it with retries | No extra code to run; ordered per item; the stream keeps records for 24 hours |

The chosen design publishes from the database's own change log. A write that committed
is in the stream, and the Pipe retries until it reaches the bus (up to 100 attempts, then
its own DLQ). The handler has no second step that could fail. Pipe DLQ messages point
to stream positions rather than copies of the order, so the 14-day event bus archive is
the second safety net: past events can be replayed.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
sam validate --lint
for f in stacks/*.yaml; do sam validate --lint -t "$f"; done
```

## Before you submit

- Align names and tags with the **Client Profile: Onward Logistics** standards. Names
  follow `${ProjectName}-${Stage}-<part>` and the stack tags are in `samconfig.toml`;
  change them there if the profile asks for different keys.
- Cost figures for the Finance Lead: [docs/cost.md](docs/cost.md).
