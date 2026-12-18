"""EventBridge Pipe enrichment: a new Orders row becomes the OrderPlaced event detail.

The event carries what riders need (items, address) and the customer's opaque id so the
delivery side can route the confirmation later. It never carries an email address.
"""
from common.streams import image


def to_event(record):
    order = image(record)
    detail = {
        "orderId": order["orderId"],
        "customerId": order["customerId"],
        "items": order.get("items", []),
        "address": order.get("address"),
        "createdAt": order.get("createdAt"),
    }
    if order.get("note"):
        detail["note"] = order["note"]
    return detail


def handler(event, context):
    return [to_event(record) for record in event if record.get("eventName") == "INSERT"]
