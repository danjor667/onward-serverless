"""Turn DynamoDB stream images into plain JSON-safe dicts."""
from decimal import Decimal

from boto3.dynamodb.types import TypeDeserializer

_deserializer = TypeDeserializer()


def plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, set, tuple)):
        return [plain(v) for v in value]
    return value


def image(record, which="NewImage"):
    raw = (record.get("dynamodb") or {}).get(which) or {}
    return plain({k: _deserializer.deserialize(v) for k, v in raw.items()})
