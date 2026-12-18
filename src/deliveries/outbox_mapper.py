"""EventBridge Pipe enrichment: an OPEN -> DELIVERED change becomes OrderDelivered."""
from common.streams import image


def to_event(record):
    delivery = image(record)
    return {
        "orderId": delivery["orderId"],
        "customerId": delivery["customerId"],
        "deliveredAt": delivery.get("deliveredAt"),
        "riderId": delivery.get("riderId"),
    }


def handler(event, context):
    return [to_event(record) for record in event if record.get("eventName") == "MODIFY"]
