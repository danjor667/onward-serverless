import json

from common.http import ROLE_CUSTOMER, ROLE_RIDER, api_handler, groups_of, role_of


def event_with(groups, sub="user-1"):
    claims = {"sub": sub}
    if groups is not None:
        claims["cognito:groups"] = groups
    return {"requestContext": {"authorizer": {"jwt": {"claims": claims}}}}


def test_groups_claim_formats():
    assert groups_of({"cognito:groups": "[riders]"}) == ["riders"]
    assert groups_of({"cognito:groups": "[customers riders]"}) == ["customers", "riders"]
    assert groups_of({"cognito:groups": ["customers"]}) == ["customers"]
    assert groups_of({}) == []


def test_rider_never_counts_as_customer():
    assert role_of({"cognito:groups": "[customers riders]"}) == ROLE_RIDER
    assert role_of({"cognito:groups": "[customers]"}) == ROLE_CUSTOMER
    assert role_of({"cognito:groups": "[admins]"}) is None


@api_handler(ROLE_RIDER)
def rider_only(event, claims):
    return 200, {"ok": True}


@api_handler(ROLE_CUSTOMER)
def customer_only(event, claims):
    return 200, {"ok": True}


def test_wrong_role_is_refused():
    assert rider_only(event_with("[customers]"), None)["statusCode"] == 403
    assert customer_only(event_with("[riders]"), None)["statusCode"] == 403
    assert customer_only(event_with("[customers riders]"), None)["statusCode"] == 403


def test_no_group_or_no_token_is_refused():
    assert rider_only(event_with(None), None)["statusCode"] == 403
    assert rider_only({}, None)["statusCode"] == 403


def test_right_role_is_allowed():
    res = rider_only(event_with("[riders]"), None)
    assert res["statusCode"] == 200
    assert json.loads(res["body"]) == {"ok": True}
