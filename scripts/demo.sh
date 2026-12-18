#!/usr/bin/env bash
# Live-review helper. Uses only the AWS CLI and the stack's outputs.
#
#   STACK=onward-test REGION=eu-west-1 scripts/demo.sh <command> [part]
#
# Parts: orders | rider-alerts | delivery-intake | delivery-complete | order-status | customer-alerts
#
# Commands:
#   status              queue depth, in-flight and dead-letter counts for every part
#   break <part>        stop one part (consumer paused, or the order API throttled to zero)
#   repair <part>       start it again; the queued work drains on its own
#   poison <part>       send a malformed message to that part's queue
#   dlq <part>          show what is in that part's dead-letter queue, and why
#   redrive <part>      move dead-lettered messages back to the source queue
#   wrong-role <token> <path>   call the API with another role's ID token (expect 403)
#   photo-direct <key>  request a stored photo without signing (expect 403)
set -euo pipefail

STACK="${STACK:-onward-test}"
REGION="${REGION:-$(aws configure get region 2>/dev/null || echo eu-west-1)}"
PROJECT="${PROJECT:-onward}"
STAGE="${STAGE:-${STACK##*-}}"
AWS=(aws --region "$REGION")

output() {
  "${AWS[@]}" cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

queue_key() {
  case "$1" in
    rider-alerts) echo RiderAlerts ;;
    delivery-intake) echo DeliveryIntake ;;
    delivery-complete) echo PhotoUploaded ;;
    order-status) echo OrderStatus ;;
    customer-alerts) echo CustomerAlerts ;;
    *) echo "No queue for part '$1'" >&2; exit 1 ;;
  esac
}

function_of() {
  case "$1" in
    orders) echo "$PROJECT-$STAGE-orders-place" ;;
    rider-alerts) echo "$PROJECT-$STAGE-notify-riders" ;;
    delivery-intake) echo "$PROJECT-$STAGE-deliveries-accept-order" ;;
    delivery-complete) echo "$PROJECT-$STAGE-deliveries-complete" ;;
    order-status) echo "$PROJECT-$STAGE-orders-mark-delivered" ;;
    customer-alerts) echo "$PROJECT-$STAGE-notify-customer" ;;
    *) echo "Unknown part '$1'" >&2; exit 1 ;;
  esac
}

queue_arn() {
  "${AWS[@]}" sqs get-queue-attributes --queue-url "$1" --attribute-names QueueArn \
    --query Attributes.QueueArn --output text
}

mapping_of() {
  "${AWS[@]}" lambda list-event-source-mappings --function-name "$(function_of "$1")" \
    --query 'EventSourceMappings[0].UUID' --output text
}

cmd="${1:-status}"; part="${2:-}"
case "$cmd" in
  status)
    printf "%-18s %8s %9s %6s\n" PART WAITING IN-FLIGHT DLQ
    for p in rider-alerts delivery-intake delivery-complete order-status customer-alerts; do
      k="$(queue_key "$p")"
      read -r waiting inflight < <("${AWS[@]}" sqs get-queue-attributes --queue-url "$(output "${k}QueueUrl")" \
        --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible \
        --query 'Attributes.[ApproximateNumberOfMessages,ApproximateNumberOfMessagesNotVisible]' --output text)
      dlq="$("${AWS[@]}" sqs get-queue-attributes --queue-url "$(output "${k}DLQUrl")" \
        --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text)"
      printf "%-18s %8s %9s %6s\n" "$p" "$waiting" "$inflight" "$dlq"
    done
    ;;
  break)
    if [[ "$part" == orders ]]; then
      "${AWS[@]}" lambda put-function-concurrency --function-name "$(function_of orders)" \
        --reserved-concurrent-executions 0 >/dev/null
      echo "Order API stopped (throttled to zero). Riders and deliveries keep working."
    else
      "${AWS[@]}" lambda update-event-source-mapping --uuid "$(mapping_of "$part")" --no-enabled >/dev/null
      echo "$part stopped. Its messages wait in its queue; every other part keeps working."
    fi
    ;;
  repair)
    if [[ "$part" == orders ]]; then
      "${AWS[@]}" lambda delete-function-concurrency --function-name "$(function_of orders)"
    else
      "${AWS[@]}" lambda update-event-source-mapping --uuid "$(mapping_of "$part")" --enabled >/dev/null
    fi
    echo "$part repaired. Watch it catch up with: scripts/demo.sh status"
    ;;
  poison)
    url="$(output "$(queue_key "$part")QueueUrl")"
    "${AWS[@]}" sqs send-message --queue-url "$url" --message-body '{"this is": "not a valid event"' >/dev/null
    "${AWS[@]}" sqs send-message --queue-url "$url" --message-body '{"detail-type":"OrderPlaced","detail":{"unexpected":true}}' >/dev/null
    echo "Sent 2 malformed messages to $part. After the retries they appear in: scripts/demo.sh dlq $part"
    ;;
  dlq)
    url="$(output "$(queue_key "$part")DLQUrl")"
    # Peek without deleting: each message is hidden for 30 s so it is listed once.
    # SQS may return only some messages per call, so keep asking until none come back.
    while :; do
      page="$("${AWS[@]}" sqs receive-message --queue-url "$url" --max-number-of-messages 10 \
        --visibility-timeout 30 --wait-time-seconds 2 --attribute-names All \
        --query 'Messages[].[MessageId,Attributes.ApproximateReceiveCount,Body]' --output text)"
      [[ -z "$page" || "$page" == None ]] && break
      printf '%s\n' "$page"
    done
    echo "Columns: message id, times received, body. They return to the DLQ after 30 s."
    echo "Why each failed: CloudWatch Logs for $(function_of "$part") (search for the message id)."
    ;;
  redrive)
    dlq_arn="$(queue_arn "$(output "$(queue_key "$part")DLQUrl")")"
    "${AWS[@]}" sqs start-message-move-task --source-arn "$dlq_arn"
    echo "Moving $part dead letters back to its queue. Repeats are harmless (idempotent consumers)."
    ;;
  wrong-role)
    token="${2:?ID token}"; path="${3:-/deliveries}"
    curl -s -w '\nHTTP %{http_code}\n' -H "Authorization: $token" "$(output ApiUrl)$path"
    ;;
  photo-direct)
    key="${2:?object key, e.g. deliveries/<orderId>/<rider>/<id>}"
    curl -s -o /dev/null -w "HTTP %{http_code}\n" "https://$(output PhotoBucketName).s3.$REGION.amazonaws.com/$key"
    ;;
  *)
    sed -n '2,22p' "$0"; exit 1 ;;
esac
