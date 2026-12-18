from common.http import BadRequest

MAX_ITEMS = 20


def _text(value, field, min_len, max_len, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not (min_len <= len(value.strip()) <= max_len):
        raise BadRequest(f"{field} must be text of {min_len}-{max_len} characters")
    return value.strip()


def validate_order(data):
    items = data.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise BadRequest(f"items must be a list of 1-{MAX_ITEMS} entries")
    clean_items = []
    for item in items:
        if not isinstance(item, dict):
            raise BadRequest("each item must be an object")
        quantity = item.get("quantity", 1)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= 99:
            raise BadRequest("quantity must be a whole number from 1 to 99")
        clean_items.append({"name": _text(item.get("name"), "item name", 1, 100), "quantity": quantity})
    order = {
        "items": clean_items,
        "address": _text(data.get("address"), "address", 5, 300),
    }
    note = _text(data.get("note") or None, "note", 1, 300, required=False)
    if note:
        order["note"] = note
    return order
