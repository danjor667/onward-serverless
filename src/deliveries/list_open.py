"""GET /deliveries (riders only): open orders, oldest first.

Reads the sparse `open-orders` index, which only projects what a rider needs. The
customer's id is not even in the index, so it cannot leak through this endpoint.
"""
import os

import boto3
from boto3.dynamodb.conditions import Key

from common.http import ROLE_RIDER, api_handler

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])

RIDER_FIELDS = ("orderId", "items", "address", "note", "createdAt")


@api_handler(ROLE_RIDER)
def handler(event, claims):
    page = table.query(
        IndexName="open-orders",
        KeyConditionExpression=Key("openFlag").eq("OPEN"),
        ScanIndexForward=True,
        Limit=100,
    )
    orders = [{k: item[k] for k in RIDER_FIELDS if k in item} for item in page["Items"]]
    return 200, {"orders": orders}
