from __future__ import annotations

import re


_SENSITIVE_TEXT_PATTERNS = (
    re.compile(
        r"\b((?:[a-z0-9]+[_-])*(?:authorization|api[_-]?key|access[_-]?token|"
        r"client[_-]?secret|secret[_-]?access[_-]?key|subscription[_-]?key|"
        r"password|secret|token)|api key)"
        r"\s*(?:is|[:=])\s*(?:bearer\s+)?[^\s,;]+",
        re.IGNORECASE,
    ),
    re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE),
)

_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "password",
    "secret",
    "token",
    "access_token",
    "client_secret",
    "secret_access_key",
    "subscription_key",
}


def redact_sensitive_text(value: str | None) -> str | None:
    if value is None:
        return None
    redacted = value
    for pattern in _SENSITIVE_TEXT_PATTERNS:
        redacted = pattern.sub(lambda match: _redacted_label(match.group(0)), redacted)
    return redacted


def redact_sensitive_value(value, key: str = ""):  # noqa: ANN001, ANN201
    normalized_key = key.casefold().replace("-", "_").replace(" ", "_")
    if normalized_key in _SENSITIVE_KEYS or any(
        normalized_key.endswith(f"_{suffix}") for suffix in _SENSITIVE_KEYS
    ):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): redact_sensitive_value(item_value, str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_sensitive_value(item) for item in value]
    if isinstance(value, str):
        return redact_sensitive_text(value)
    return value


def _redacted_label(match: str) -> str:
    lowered = match.lower()
    if lowered.startswith("bearer"):
        return "Bearer [REDACTED]"
    label = re.split(r"\s*(?:is|[:=])\s*", match, maxsplit=1, flags=re.IGNORECASE)[0]
    return f"{label}: [REDACTED]"
