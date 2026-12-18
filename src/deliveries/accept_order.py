"""Consumes OrderPlaced (via SQS) and records an open delivery in the deliveries store.

The delivery side keeps its own copy of what it needs. customerId is kept only to route
the OrderDelivered event; it is not projected into the riders' index and never returned
by the API. The conditional write makes repeated messages harmless.
"""
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from common.messaging import Unprocessable, process_sqs_batch, require

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])


def to_delivery(detail):
    require(detail, "orderId", "customerId", "address", "items", "createdAt")
    if not isinstance(detail["items"], list):
        raise Unprocessable("items must be a list")
    delivery = {
        "orderId": detail["orderId"],
        "customerId": detail["customerId"],
        "items": detail["items"],
        "address": detail["address"],
        "createdAt": detail["createdAt"],
        "status": "OPEN",
        "openFlag": "OPEN",  # sparse index key: removed when delivered
        "acceptedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if detail.get("note"):
        delivery["note"] = detail["note"]
    return delivery


def handle(detail, envelope):
    try:
        table.put_item(Item=to_delivery(detail), ConditionExpression="attribute_not_exists(orderId)")
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        # Already recorded: a duplicate message. Nothing to do.


def handler(event, context):
    return process_sqs_batch(event, handle)
