from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from enum import Enum
from typing import Any


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    raise TypeError(f"Unsupported canonical value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        default=_json_default,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )


def stable_id(kind: str, *parts: Any, length: int = 20) -> str:
    material = canonical_json(parts).encode("utf-8")
    digest = hashlib.sha256(material).hexdigest()[:length]
    return f"{kind}_{digest}"


def content_ref(value: Any) -> str:
    return stable_id("ref", value, length=24)

