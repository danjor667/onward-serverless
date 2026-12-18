"""SQS consumer helper.

Each record is processed on its own. A record that fails (bad JSON, missing fields, a
downstream outage) is reported back to Lambda as a batch item failure, so only that
record returns to the queue. Good records in the same batch are deleted. After the
queue's maxReceiveCount the failing record moves to the dead-letter queue, where it can
be inspected and redriven.
"""
import json
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)


class Unprocessable(Exception):
    """The message can never succeed as it is (malformed or refers to nothing)."""


def process_sqs_batch(event, handle_detail):
    """Call handle_detail(detail, envelope) for each EventBridge event delivered via SQS."""
    failures = []
    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            envelope = json.loads(record["body"])
            if not isinstance(envelope, dict) or not isinstance(envelope.get("detail"), dict):
                raise Unprocessable("Message is not an event with a detail object")
            handle_detail(envelope["detail"], envelope)
        except Exception as exc:
            logger.error(
                "Message %s failed on receive %s (%s: %s); it will be retried, then dead-lettered",
                message_id,
                record.get("attributes", {}).get("ApproximateReceiveCount"),
                type(exc).__name__,
                exc,
            )
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}


def require(detail, *fields):
    missing = [f for f in fields if detail.get(f) in (None, "")]
    if missing:
        raise Unprocessable(f"Missing fields: {', '.join(missing)}")
