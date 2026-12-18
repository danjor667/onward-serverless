import json

from common.messaging import Unprocessable, process_sqs_batch, require


def record(message_id, body):
    return {"messageId": message_id, "body": body, "attributes": {"ApproximateReceiveCount": "1"}}


def test_poison_message_does_not_block_good_ones():
    handled = []

    def handle(detail, envelope):
        require(detail, "orderId")
        handled.append(detail["orderId"])

    event = {
        "Records": [
            record("good-1", json.dumps({"detail": {"orderId": "a"}})),
            record("not-json", "this is not json"),
            record("no-detail", json.dumps({"hello": "world"})),
            record("missing-field", json.dumps({"detail": {}})),
            record("good-2", json.dumps({"detail": {"orderId": "b"}})),
        ]
    }
    result = process_sqs_batch(event, handle)
    assert handled == ["a", "b"]
    assert [f["itemIdentifier"] for f in result["batchItemFailures"]] == [
        "not-json",
        "no-detail",
        "missing-field",
    ]


def test_downstream_failure_is_retried():
    def handle(detail, envelope):
        raise RuntimeError("SES is down")

    result = process_sqs_batch({"Records": [record("m1", json.dumps({"detail": {"x": 1}}))]}, handle)
    assert result == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


def test_require_lists_missing_fields():
    try:
        require({"a": 1, "b": ""}, "a", "b", "c")
    except Unprocessable as exc:
        assert "b, c" in str(exc)
    else:
        raise AssertionError("expected Unprocessable")
