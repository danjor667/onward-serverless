"""Exactly-once side effects (emails) on top of at-least-once delivery.

Before sending, a worker claims the key with a conditional write. If the key is already
COMPLETED, the send is skipped: that is how a repeated message does no harm. If another
worker holds a fresh IN_PROGRESS claim, we raise so the message is retried later. A
stale claim (the worker crashed) can be taken over after `lock_seconds`.
"""
import time

from botocore.exceptions import ClientError

COMPLETED = "COMPLETED"
IN_PROGRESS = "IN_PROGRESS"
RECORD_TTL_SECONDS = 30 * 24 * 3600  # longer than queue + dead-letter retention


class InProgress(Exception):
    """Another worker is handling this key right now; retry later."""


def _conditional_failed(err):
    return err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def claim(table, key, lock_seconds=30):
    # lock_seconds > function timeout (10 s), < queue visibility timeout (60 s): a crashed
    # worker's claim has expired by the time SQS redelivers the message.
    """Return True if we now own the key, False if it was already completed."""
    now = int(time.time())
    try:
        table.put_item(
            Item={
                "id": key,
                "status": IN_PROGRESS,
                "lockedUntil": now + lock_seconds,
                "expiresAt": now + RECORD_TTL_SECONDS,
            },
            ConditionExpression="attribute_not_exists(id) OR (#s = :progress AND lockedUntil < :now)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":progress": IN_PROGRESS, ":now": now},
        )
        return True
    except ClientError as err:
        if not _conditional_failed(err):
            raise
    existing = table.get_item(Key={"id": key}, ConsistentRead=True).get("Item")
    if existing and existing.get("status") == COMPLETED:
        return False
    raise InProgress(f"{key} is being processed by another worker")


def complete(table, key):
    table.update_item(
        Key={"id": key},
        UpdateExpression="SET #s = :done, completedAt = :now",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":done": COMPLETED, ":now": int(time.time())},
    )


def release(table, key):
    """Give the key back after a failed send so the retry can claim it at once."""
    table.delete_item(
        Key={"id": key},
        ConditionExpression="#s = :progress",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":progress": IN_PROGRESS},
    )


def once(table, key, action):
    """Run action() at most once per key. Return True if it ran now."""
    if not claim(table, key):
        return False
    try:
        action()
    except Exception:
        try:
            release(table, key)
        except ClientError:
            pass
        raise
    complete(table, key)
    return True
