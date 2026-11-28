import logging
from datetime import datetime, timezone

from flask import request

log = logging.getLogger("iron_anchor.api")


def valid_key():
    key = request.headers.get("Idempotency-Key", "").strip()
    return bool(key and len(key) <= 128)


def touch(values):
    values = dict(values)
    values["updated_at"] = datetime.now(timezone.utc).isoformat()
    return values
