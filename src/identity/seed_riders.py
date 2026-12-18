"""Custom resource: create rider accounts and subscribe them to rider alerts.

No password exists anywhere in the repository or template: Cognito generates a temporary
password and emails it to the rider, who must choose a new one on first sign-in. SNS
sends each rider a subscription confirmation; once confirmed, they get every new order.
Re-running is safe: existing users and subscriptions are left as they are.
"""
import logging

import boto3
from botocore.exceptions import ClientError

from common import cfn

logger = logging.getLogger()
logger.setLevel(logging.INFO)

cognito = boto3.client("cognito-idp")
sns = boto3.client("sns")


def _ensure_user(pool_id, email):
    try:
        cognito.admin_create_user(
            UserPoolId=pool_id,
            Username=email,
            UserAttributes=[
                {"Name": "email", "Value": email},
                {"Name": "email_verified", "Value": "true"},
            ],
            DesiredDeliveryMediums=["EMAIL"],
        )
        logger.info("Created rider %s", email)
    except ClientError as err:
        if err.response["Error"]["Code"] != "UsernameExistsException":
            raise
        logger.info("Rider %s already exists", email)


def _ensure_subscription(topic_arn, email):
    existing = set()
    for page in sns.get_paginator("list_subscriptions_by_topic").paginate(TopicArn=topic_arn):
        existing.update(s["Endpoint"].lower() for s in page["Subscriptions"])
    if email.lower() in existing:
        return
    sns.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email)


def handler(event, context):
    props = event.get("ResourceProperties", {})
    try:
        if event["RequestType"] in ("Create", "Update"):
            emails = [e.strip() for e in props.get("RiderEmails", []) if e and e.strip()]
            if len(emails) < 2:
                raise ValueError("Provide at least two rider email addresses")
            for email in emails:
                _ensure_user(props["UserPoolId"], email)
                cognito.admin_add_user_to_group(
                    UserPoolId=props["UserPoolId"], Username=email, GroupName=props["RidersGroup"]
                )
                _ensure_subscription(props["RiderTopicArn"], email)
            cfn.send(event, context, cfn.SUCCESS, {"RiderCount": len(emails)}, physical_id="rider-seed")
        else:
            # Delete: keep the accounts. Deleting the stack removes the pool anyway.
            cfn.send(event, context, cfn.SUCCESS, physical_id="rider-seed")
    except Exception as exc:
        logger.exception("Seeding riders failed")
        cfn.send(event, context, cfn.FAILED, reason=f"{type(exc).__name__}: {exc}"[:500])
