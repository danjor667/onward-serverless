"""POST /orders (customers only).

The handler only saves the order. It does not publish anything: the table's stream feeds
an EventBridge Pipe that announces OrderPlaced. Saving and announcing therefore cannot
drift apart (transactional outbox via change data capture), and this endpoint keeps
working when every downstream part is broken.
"""
import os
import uuid
from datetime import datetime, timezone

import boto3

from common.http import ROLE_CUSTOMER, api_handler, parse_body
from orders.validation import validate_order

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


@api_handler(ROLE_CUSTOMER)
def handler(event, claims):
    order = validate_order(parse_body(event))
    order.update(
        {
            "customerId": claims["sub"],
            "orderId": str(uuid.uuid4()),
            "status": "PENDING",
            "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    )
    table.put_item(Item=order, ConditionExpression="attribute_not_exists(orderId)")
    return 201, order
