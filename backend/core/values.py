from datetime import datetime, timezone
import re
from uuid import uuid4

from .http import ApiError


MAX_ACCOUNT_QUOTA = 1000
MAX_TEACHER_LIMIT = 10_000
MAX_STORAGE_BYTES = 1_000_000_000_000_000


def new_id():
    return str(uuid4())


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def invalid_field(field):
    return ApiError(400, "VALIDATION_ERROR", "请求字段无效", {"field": field})


def fields(body, *, required=(), optional=()):
    for key in body:
        if key not in required and key not in optional:
            raise invalid_field(key)
    for key in required:
        if key not in body:
            raise invalid_field(key)


def label(value, field):
    if not isinstance(value, str):
        raise invalid_field(field)
    value = value.strip()
    if not 1 <= len(value) <= 80 or not value.isprintable():
        raise invalid_field(field)
    return value


def login_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,40}", value.strip()):
        raise invalid_field("login")
    return value.strip().lower()


def password(value, field):
    if not isinstance(value, str) or not 8 <= len(value) <= 128:
        raise invalid_field(field)
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise invalid_field(field) from error
    return value


def number(value, field, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise invalid_field(field)
    return value


def flag(value, field):
    if type(value) is not bool:
        raise invalid_field(field)
    return value


def resource_id(value, field):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value
    ):
        raise invalid_field(field)
    return value


def option(value, field, allowed):
    if value is not None and value not in allowed:
        raise invalid_field(field)
    return value


def page_number(value, field, low, high):
    if not re.fullmatch(r"[0-9]{1,16}", value):
        raise invalid_field(field)
    value = int(value)
    if not low <= value <= high:
        raise invalid_field(field)
    return value


def paginate(request, select, params=(), *, order, serialize=dict):
    limit = page_number(request.query.get("limit", "50"), "limit", 1, 100)
    offset = page_number(request.query.get("offset", "0"), "offset", 0, 9_007_199_254_740_991)
    total = request.db.execute(f"SELECT COUNT(*) FROM ({select})", params).fetchone()[0]
    rows = request.db.execute(f"{select} ORDER BY {order} LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"items": [serialize(row) for row in rows], "limit": limit, "offset": offset, "total": total}
