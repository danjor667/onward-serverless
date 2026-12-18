"""Consumes OrderPlaced (via SQS) and emails every rider once through the SNS topic.

Each confirmed rider subscription receives the message, so a new rider only has to
confirm their email. The idempotency record keyed on the order id makes sure a repeated
OrderPlaced never produces a second alert.
"""
import os

import boto3

from common import idempotency
from common.messaging import process_sqs_batch, require

TOPIC_ARN = os.environ["RIDER_TOPIC_ARN"]
sns = boto3.client("sns")
table = boto3.resource("dynamodb").Table(os.environ["NOTIFICATIONS_TABLE"])


def message_for(detail):
    lines = [f"A new order is waiting: {detail['orderId']}", "", "Deliver to:", detail["address"], "", "Items:"]
    lines += [f"  - {i.get('quantity', 1)} x {i.get('name')}" for i in detail.get("items", [])]
    if detail.get("note"):
        lines += ["", f"Note: {detail['note']}"]
    lines += ["", "Open the Onward app to see all open orders."]
    return "\n".join(lines)


def handle(detail, envelope):
    require(detail, "orderId", "address")
    idempotency.once(
        table,
        f"rider-alert#{detail['orderId']}",
        lambda: sns.publish(
            TopicArn=TOPIC_ARN,
            Subject="New Onward order waiting",
            Message=message_for(detail),
        ),
    )


def handler(event, context):
    return process_sqs_batch(event, handle)
