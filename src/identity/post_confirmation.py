"""Cognito Post Confirmation trigger: every self sign-up becomes a customer.

Self sign-up can only ever produce a customer. The riders group is filled by the seeding
custom resource with admin APIs, which the browser cannot call.

It also asks SES to verify the customer's address. While the SES account is in the
sandbox, the delivery email can only reach verified addresses (the brief accepts this).
"""
import logging
import os

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

cognito = boto3.client("cognito-idp")
ses = boto3.client("ses")

CUSTOMERS_GROUP = os.environ.get("CUSTOMERS_GROUP", "customers")


def handler(event, context):
    if event.get("triggerSource") != "PostConfirmation_ConfirmSignUp":
        return event  # e.g. forgotten-password confirmation: nothing to do

    cognito.admin_add_user_to_group(
        UserPoolId=event["userPoolId"],
        Username=event["userName"],
        GroupName=CUSTOMERS_GROUP,
    )
    logger.info("Added %s to %s", event["userName"], CUSTOMERS_GROUP)

    email = event.get("request", {}).get("userAttributes", {}).get("email")
    if email:
        try:
            ses.verify_email_identity(EmailAddress=email)
        except Exception:  # never block sign-up because of email verification
            logger.exception("Could not request SES verification")
    return event
