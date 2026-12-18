"""POST /deliveries/{orderId}/photo (riders only): a short-lived presigned S3 POST.

The browser uploads the photo straight to the private bucket, so the bytes never pass
through this code. The policy pins the exact key, an image content type and a size cap.
The key carries the order and the rider, which the completion step trusts because only
this function could have signed it.
"""
import os
import re
import uuid

import boto3
from botocore.config import Config

from common.http import ROLE_RIDER, BadRequest, Conflict, NotFound, api_handler, parse_body

REGION = os.environ["AWS_REGION"]
BUCKET = os.environ["PHOTO_BUCKET"]
MAX_BYTES = int(os.environ.get("MAX_PHOTO_BYTES", str(10 * 1024 * 1024)))
EXPIRES_SECONDS = 300
ORDER_ID = re.compile(r"^[0-9a-f-]{36}$")
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic"}

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])
s3 = boto3.client(
    "s3",
    region_name=REGION,
    endpoint_url=f"https://s3.{REGION}.amazonaws.com",
    config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
)


@api_handler(ROLE_RIDER)
def handler(event, claims):
    order_id = (event.get("pathParameters") or {}).get("orderId", "")
    if not ORDER_ID.match(order_id):
        raise BadRequest("Unknown order id format")
    content_type = parse_body(event).get("contentType", "image/jpeg")
    if content_type not in ALLOWED_TYPES:
        raise BadRequest(f"contentType must be one of {sorted(ALLOWED_TYPES)}")

    delivery = table.get_item(Key={"orderId": order_id}).get("Item")
    if not delivery:
        raise NotFound("No such delivery")
    if delivery.get("status") != "OPEN":
        raise Conflict("This order has already been delivered")

    key = f"deliveries/{order_id}/{claims['sub']}/{uuid.uuid4()}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, MAX_BYTES],
        ],
        ExpiresIn=EXPIRES_SECONDS,
    )
    return 200, {"url": post["url"], "fields": post["fields"], "maxBytes": MAX_BYTES}
