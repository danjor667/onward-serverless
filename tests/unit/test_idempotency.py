import boto3
import pytest
from moto import mock_aws

from common import idempotency


@pytest.fixture
def table():
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="eu-west-1")
        t = ddb.create_table(
            TableName="notifications",
            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield t


def test_same_key_sends_once(table):
    sent = []
    assert idempotency.once(table, "delivered#1", lambda: sent.append(1)) is True
    assert idempotency.once(table, "delivered#1", lambda: sent.append(1)) is False
    assert idempotency.once(table, "delivered#2", lambda: sent.append(2)) is True
    assert sent == [1, 2]


def test_failed_send_can_be_retried(table):
    def boom():
        raise RuntimeError("email provider down")

    with pytest.raises(RuntimeError):
        idempotency.once(table, "delivered#3", boom)

    sent = []
    assert idempotency.once(table, "delivered#3", lambda: sent.append(3)) is True
    assert sent == [3]


def test_concurrent_claim_is_retried_later(table):
    assert idempotency.claim(table, "delivered#4") is True
    with pytest.raises(idempotency.InProgress):
        idempotency.claim(table, "delivered#4")


def test_stale_claim_can_be_taken_over(table):
    assert idempotency.claim(table, "delivered#5", lock_seconds=-1) is True
    assert idempotency.claim(table, "delivered#5") is True
