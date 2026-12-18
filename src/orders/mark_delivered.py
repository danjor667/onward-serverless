"""Consumes OrderDelivered (via SQS) and marks the customer's order as delivered.

Repeats are harmless: setting DELIVERED again changes nothing, and deliveredAt keeps its
first value.
"""
import os

import boto3
from botocore.exceptions import ClientError

from common.messaging import Unprocessable, process_sqs_batch, require

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def handle(detail, envelope):
    require(detail, "orderId", "customerId", "deliveredAt")
    try:
        table.update_item(
            Key={"customerId": detail["customerId"], "orderId": detail["orderId"]},
            UpdateExpression="SET #s = :delivered, deliveredAt = if_not_exists(deliveredAt, :at)",
            ConditionExpression="attribute_exists(orderId)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":delivered": "DELIVERED", ":at": detail["deliveredAt"]},
        )
    except ClientError as err:
        if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Unprocessable(f"No order {detail['orderId']} for that customer") from err
        raise


def handler(event, context):
    return process_sqs_batch(event, handle)
