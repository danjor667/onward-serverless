import os

import pytest

os.environ.setdefault("DELIVERIES_TABLE", "deliveries")

from common.http import BadRequest  # noqa: E402
from common.messaging import Unprocessable  # noqa: E402
from deliveries import outbox_mapper as deliveries_mapper  # noqa: E402
from deliveries.accept_order import to_delivery  # noqa: E402
from deliveries.complete_delivery import parse_key  # noqa: E402
from orders import outbox_mapper as orders_mapper  # noqa: E402
from orders.validation import validate_order  # noqa: E402

ORDER_ID = "0b8f8c2e-6d3c-4c1e-9a55-3a9d9b1f2c10"


def test_order_placed_event_has_no_email():
    record = {
        "eventName": "INSERT",
        "dynamodb": {
            "NewImage": {
                "orderId": {"S": ORDER_ID},
                "customerId": {"S": "cust-1"},
                "email": {"S": "should-not-leak@example.com"},
                "status": {"S": "PENDING"},
                "address": {"S": "1 High Street"},
                "createdAt": {"S": "2026-12-18T10:00:00+00:00"},
                "items": {"L": [{"M": {"name": {"S": "Box"}, "quantity": {"N": "2"}}}]},
            }
        },
    }
    [detail] = orders_mapper.handler([record], None)
    assert detail["items"] == [{"name": "Box", "quantity": 2}]
    assert "email" not in detail
    assert orders_mapper.handler([{**record, "eventName": "MODIFY"}], None) == []


def test_order_delivered_event():
    record = {
        "eventName": "MODIFY",
        "dynamodb": {
            "NewImage": {
                "orderId": {"S": ORDER_ID},
                "customerId": {"S": "cust-1"},
                "status": {"S": "DELIVERED"},
                "deliveredAt": {"S": "2026-12-18T11:00:00Z"},
                "riderId": {"S": "rider-1"},
            }
        },
    }
    [detail] = deliveries_mapper.handler([record], None)
    assert detail == {
        "orderId": ORDER_ID,
        "customerId": "cust-1",
        "deliveredAt": "2026-12-18T11:00:00Z",
        "riderId": "rider-1",
    }


def test_delivery_record_is_open_and_indexed():
    delivery = to_delivery(
        {
            "orderId": ORDER_ID,
            "customerId": "cust-1",
            "items": [{"name": "Box", "quantity": 1}],
            "address": "1 High Street",
            "createdAt": "2026-12-18T10:00:00+00:00",
        }
    )
    assert delivery["status"] == "OPEN" and delivery["openFlag"] == "OPEN"
    with pytest.raises(Unprocessable):
        to_delivery({"orderId": ORDER_ID})


def test_photo_key_parsing():
    key = f"deliveries/{ORDER_ID}/rider-sub/abc"
    assert parse_key({"object": {"key": key}}) == (key, ORDER_ID, "rider-sub")
    with pytest.raises(Unprocessable):
        parse_key({"object": {"key": "somewhere/else.jpg"}})


def test_order_validation():
    order = validate_order({"items": [{"name": " Box ", "quantity": 2}], "address": "1 High Street"})
    assert order == {"items": [{"name": "Box", "quantity": 2}], "address": "1 High Street"}
    for bad in (
        {},
        {"items": [], "address": "1 High Street"},
        {"items": [{"name": "Box", "quantity": 0}], "address": "1 High Street"},
        {"items": [{"name": "Box", "quantity": True}], "address": "1 High Street"},
        {"items": [{"name": "Box"}], "address": "x"},
    ):
        with pytest.raises(BadRequest):
            validate_order(bad)
