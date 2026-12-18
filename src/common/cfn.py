"""Minimal CloudFormation custom resource responder (no third-party dependency)."""
import json
import logging
import urllib.request

logger = logging.getLogger()

SUCCESS = "SUCCESS"
FAILED = "FAILED"


def send(event, context, status, data=None, reason=None, physical_id=None):
    body = json.dumps(
        {
            "Status": status,
            "Reason": reason or f"See CloudWatch log stream {context.log_stream_name}",
            "PhysicalResourceId": physical_id
            or event.get("PhysicalResourceId")
            or context.log_stream_name,
            "StackId": event["StackId"],
            "RequestId": event["RequestId"],
            "LogicalResourceId": event["LogicalResourceId"],
            "NoEcho": False,
            "Data": data or {},
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        event["ResponseURL"],
        data=body,
        method="PUT",
        headers={"Content-Type": "", "Content-Length": str(len(body))},
    )
    with urllib.request.urlopen(request, timeout=10) as resp:  # noqa: S310 - CloudFormation URL
        logger.info("CloudFormation response status %s", resp.status)
