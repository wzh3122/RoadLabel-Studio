"""Defensive redaction for screenshot-friendly diagnostic output."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any


_SECRET_NAMES = {
    "authorization",
    "api-key",
    "api_key",
    "apikey",
    "x-api-key",
    "token",
    "access_token",
}
_BEARER = re.compile(r"(?i)bearer\s+[a-z0-9._~+\-/=]{6,}")
_DATA_IMAGE = re.compile(r"data:image/[^;]+;base64,[a-z0-9+/=]+", re.IGNORECASE)


def redact_text(value: str, secret_values: set[str] | None = None) -> str:
    """Remove bearer credentials and inline image data from free-form text."""

    redacted = _DATA_IMAGE.sub("[IMAGE_DATA_REDACTED]", _BEARER.sub("Bearer [REDACTED]", value))
    for secret in sorted(secret_values or set(), key=len, reverse=True):
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def sanitize_diagnostics(
    value: Any,
    sensitive_headers: set[str] | None = None,
    secret_values: set[str] | None = None,
) -> Any:
    """Return a JSON-safe recursively redacted copy of diagnostic data."""

    sensitive = {item.lower().replace("_", "-") for item in (sensitive_headers or set())}
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower().replace("_", "-")
            if normalized in {name.replace("_", "-") for name in _SECRET_NAMES} or normalized in sensitive:
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = sanitize_diagnostics(item, sensitive, secret_values)
        return result
    if isinstance(value, str):
        return redact_text(value, secret_values)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [sanitize_diagnostics(item, sensitive, secret_values) for item in value]
    return value


def diagnostics_json(
    value: Any,
    sensitive_headers: set[str] | None = None,
    secret_values: set[str] | None = None,
) -> str:
    return json.dumps(
        sanitize_diagnostics(value, sensitive_headers, secret_values),
        ensure_ascii=False,
        indent=2,
        default=str,
    )
