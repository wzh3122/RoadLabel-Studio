"""Redaction utilities for diagnostics, URLs and model text."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SENSITIVE = re.compile(r"(?i)(authorization|api[-_]?key|token|secret)\s*[:=]\s*([^\s,;&]+)")
DATA_URL = re.compile(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+")
WINDOWS_PATH = re.compile(r"(?<!\w)[A-Za-z]:\\(?:[^\s<>:\"|?*]+\\)*[^\s<>:\"|?*]*")


def redact_text(value: str, known_secrets: tuple[str, ...] = ()) -> str:
    result = DATA_URL.sub("[REDACTED_IMAGE]", value)
    result = SENSITIVE.sub(lambda m: f"{m.group(1)}=[REDACTED]", result)
    for secret in known_secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    return WINDOWS_PATH.sub("[REDACTED_PATH]", result)


def is_sensitive_header(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in ("authorization", "auth", "token", "secret", "api-key", "api_key"))


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a logging-safe header copy."""

    return {name: "[REDACTED]" if is_sensitive_header(name) else value for name, value in headers.items()}


def redact_object(value, known_secrets: tuple[str, ...] = ()):
    if isinstance(value, str):
        return redact_text(value, known_secrets)
    if isinstance(value, dict):
        return {key: "[REDACTED]" if is_sensitive_header(str(key)) else redact_object(item, known_secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_object(item, known_secrets) for item in value]
    return value


def redact_url(url: str) -> str:
    parts = urlsplit(url)
    query = [
        (key, "[REDACTED]" if re.search(r"(?i)(key|token|secret|auth)", key) else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
