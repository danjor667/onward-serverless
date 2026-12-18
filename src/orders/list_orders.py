"""GET /orders (customers only): the caller's own orders, newest first."""
import os

import boto3
from boto3.dynamodb.conditions import Key

from common.http import ROLE_CUSTOMER, api_handler

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


@api_handler(ROLE_CUSTOMER)
def handler(event, claims):
    items, kwargs = [], {"KeyConditionExpression": Key("customerId").eq(claims["sub"])}
    while True:
        page = table.query(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    items.sort(key=lambda o: o.get("createdAt", ""), reverse=True)
    return 200, {"orders": items}
