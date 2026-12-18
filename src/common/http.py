"""HTTP API helpers: JSON responses and role enforcement from the verified Cognito token.

API Gateway has already verified the JWT signature, issuer, audience and expiry before
the Lambda runs. Here we only read the claims it hands us, so the role cannot be forged
by the browser: `cognito:groups` is written by Cognito, and only an administrator can
put a user in a group.
"""
import functools
import json
import logging
import re
from decimal import Decimal

logger = logging.getLogger()
logger.setLevel(logging.INFO)

ROLE_CUSTOMER = "customer"
ROLE_RIDER = "rider"


class HttpError(Exception):
    status = 500

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class BadRequest(HttpError):
    status = 400


class Forbidden(HttpError):
    status = 403


class NotFound(HttpError):
    status = 404


class Conflict(HttpError):
    status = 409


def _default(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"Not JSON serialisable: {type(value).__name__}")


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_default),
    }


def claims_of(event):
    try:
        return event["requestContext"]["authorizer"]["jwt"]["claims"]
    except (KeyError, TypeError):
        return {}


def groups_of(claims):
    """HTTP APIs pass array claims as a string such as "[riders]" or "[a b]"."""
    raw = claims.get("cognito:groups", "")
    if isinstance(raw, list):
        return [str(g) for g in raw]
    return [g for g in re.split(r"[\s,]+", str(raw).strip("[]")) if g]


def role_of(claims):
    """A user has exactly one role. Rider wins, so a rider can never act as a customer."""
    groups = groups_of(claims)
    if "riders" in groups:
        return ROLE_RIDER
    if "customers" in groups:
        return ROLE_CUSTOMER
    return None


def parse_body(event):
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64

        body = base64.b64decode(body).decode("utf-8")
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise BadRequest("Body must be valid JSON") from exc
    if not isinstance(data, dict):
        raise BadRequest("Body must be a JSON object")
    return data


def api_handler(required_role):
    """Wrap a handler(event, claims) so it only runs for callers with `required_role`."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(event, context):
            claims = claims_of(event)
            try:
                if not claims.get("sub"):
                    raise Forbidden("Not signed in")
                if role_of(claims) != required_role:
                    logger.warning(
                        "Refused: role %s called a %s endpoint", role_of(claims), required_role
                    )
                    raise Forbidden(f"Only {required_role}s may do this")
                status, body = fn(event, claims)
                return response(status, body)
            except HttpError as err:
                return response(err.status, {"message": err.message})
            except Exception:
                logger.exception("Unhandled error")
                return response(500, {"message": "Internal error"})

        return wrapper

    return decorator
