"""Small JSON field readers shared by the API and authenticated webhook payloads."""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

from avatcado._errors import ResponseError


class WireResponse:
    """Expose the complete parsed envelope, including new fields unknown to this release."""

    __slots__ = ("_raw",)
    _raw: Dict[str, Any]

    @property
    def raw(self) -> Mapping[str, Any]:
        """Original JSON object. This can contain sensitive data. Treat it as read-only."""
        return getattr(self, "_raw", {})


def _check(key: str, value: Any, expected: type) -> Any:
    # JSON booleans are not numbers, even though bool is a subclass of int.
    valid = type(value) is expected
    if expected is float:
        valid = type(value) in (float, int) and math.isfinite(value)
    if expected is int and valid:
        valid = value >= 0
    if key == "request_id" and valid:
        valid = bool(value.strip())
    if not valid:
        raise ResponseError(f"Unexpected value for '{key}'", code="parse_error")
    return value


def required(data: Dict[str, Any], key: str, context: str, expected: type = str) -> Any:
    if not isinstance(data, dict) or key not in data:
        raise ResponseError(
            f"Missing required field '{key}' in {context} response", code="parse_error"
        )
    return _check(key, data[key], expected)


def optional(data: Dict[str, Any], key: str, expected: type = str) -> Any:
    value = data.get(key)
    return _check(key, value, expected) if value is not None else None


def nullable_int(data: Dict[str, Any], key: str, context: str) -> Optional[int]:
    if key in data and data[key] is None:
        return None
    result: int = required(data, key, context, int)
    return result
