"""Consumes S3 "Object Created" events (via EventBridge and SQS) and completes the delivery.

Only this table is written. The table's stream feeds a Pipe that announces
OrderDelivered, so marking delivered and announcing it cannot drift apart.
"""
import os
import re

import boto3
from botocore.exceptions import ClientError

from common.messaging import Unprocessable, process_sqs_batch

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])
KEY = re.compile(r"^deliveries/(?P<order>[0-9a-f-]{36})/(?P<rider>[^/]+)/[^/]+$")


def parse_key(detail):
    key = (detail.get("object") or {}).get("key", "")
    match = KEY.match(key)
    if not match:
        raise Unprocessable(f"Object key {key!r} is not a delivery photo")
    return key, match["order"], match["rider"]


def handle(detail, envelope):
    key, order_id, rider_id = parse_key(detail)
    try:
        table.update_item(
            Key={"orderId": order_id},
            UpdateExpression="SET #s = :delivered, deliveredAt = :at, riderId = :rider, photoKey = :key REMOVE openFlag",
            ConditionExpression="#s = :open",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":delivered": "DELIVERED",
                ":open": "OPEN",
                ":at": envelope.get("time"),
                ":rider": rider_id,
                ":key": key,
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key={"orderId": order_id}).get("Item")
        if not existing:
            raise Unprocessable(f"Photo for unknown order {order_id}") from err
        # Already delivered (duplicate event or a second photo): nothing more to do.


def handler(event, context):
    return process_sqs_batch(event, handle)
