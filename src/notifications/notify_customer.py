"""Consumes OrderDelivered (via SQS) and emails only the customer who placed the order.

The event carries the customer's opaque id, never their address. The address is looked
up in the user directory at send time, so it is never copied into the order or delivery
stores. SES sends to that one recipient, once per order (idempotency record).
"""
import os

import boto3

from common import idempotency
from common.messaging import Unprocessable, process_sqs_batch, require

USER_POOL_ID = os.environ["USER_POOL_ID"]
SENDER = os.environ["SENDER_EMAIL"]

cognito = boto3.client("cognito-idp")
ses = boto3.client("sesv2")
table = boto3.resource("dynamodb").Table(os.environ["NOTIFICATIONS_TABLE"])


def email_of(customer_id):
    users = cognito.list_users(
        UserPoolId=USER_POOL_ID, Filter=f'sub = "{customer_id}"', Limit=1
    ).get("Users", [])
    if not users:
        raise Unprocessable(f"No customer with id {customer_id}")
    attrs = {a["Name"]: a["Value"] for a in users[0].get("Attributes", [])}
    if not attrs.get("email"):
        raise Unprocessable(f"Customer {customer_id} has no email")
    return attrs["email"]


def send(to, order_id):
    ses.send_email(
        FromEmailAddress=SENDER,
        Destination={"ToAddresses": [to]},
        Content={
            "Simple": {
                "Subject": {"Data": "Your Onward order has been delivered"},
                "Body": {
                    "Text": {
                        "Data": (
                            f"Good news: your order {order_id} has been delivered.\n\n"
                            "Thank you for ordering with Onward Logistics."
                        )
                    }
                },
            }
        },
    )


def handle(detail, envelope):
    require(detail, "orderId", "customerId")
    if not all(c.isalnum() or c == "-" for c in detail["customerId"]):
        raise Unprocessable("customerId has unexpected characters")
    to = email_of(detail["customerId"])
    idempotency.once(table, f"delivered#{detail['orderId']}", lambda: send(to, detail["orderId"]))


def handler(event, context):
    return process_sqs_batch(event, handle)
