"""Active PII scrubbing for logging, tool outputs, and persistent memory pipelines.

Supports Google Cloud Sensitive Data Protection (Cloud DLP) when enabled via
`ENABLE_CLOUD_DLP=true` and `GCP_PROJECT_ID`, paired with an always-on
deterministic regex scrubber so zero sensitive data leaks locally or offline.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Mapping
from typing import Any, Protocol

# Ordered from most specific to most general to prevent partial token collisions.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "[REDACTED_SECRET]",
        re.compile(
            r"(?i)(?:bearer\s+[a-z0-9._\-]{16,}|(?:sk|ai|ghp|ya29)_[a-z0-9_\-]{12,}|AIza[0-9A-Za-z\-_]{20,})"
        ),
    ),
    (
        "[REDACTED_EMAIL]",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "[REDACTED_SSN]",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "[REDACTED_CREDIT_CARD]",
        re.compile(r"\b(?:\d[ \-]?){13,19}\b"),
    ),
    (
        "[REDACTED_PHONE]",
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-])\d{3}[\s.\-]\d{4}\b"),
    ),
    (
        "[REDACTED_IP]",
        re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    ),
)

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "secret",
    "api_key",
    "token",
    "ssn",
    "credit_card",
    "card_number",
    "cvv",
)


class _DlpClientProtocol(Protocol):
    """Minimal protocol matching `google.cloud.dlp_v2.DlpServiceClient`."""

    def deidentify_content(self, *, request: dict[str, Any]) -> Any: ...


class PIIRedactor:
    """Two-tier PII redactor (optional Cloud DLP + mandatory deterministic scrubber)."""

    def __init__(
        self,
        *,
        gcp_project_id: str = "",
        enable_cloud_dlp: bool = False,
        dlp_client: _DlpClientProtocol | None = None,
    ) -> None:
        self._gcp_project_id = gcp_project_id.strip()
        self._enable_cloud_dlp = enable_cloud_dlp and bool(self._gcp_project_id)
        self._dlp_client = dlp_client

    def _get_dlp_client(self) -> _DlpClientProtocol:
        if self._dlp_client is not None:
            return self._dlp_client
        from google.cloud import dlp_v2  # lazy import keeps local startup fast

        self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _scrub_with_cloud_dlp(self, text: str) -> str:
        """Invoke Google Cloud DLP `deidentify_content` when configured."""
        parent = f"projects/{self._gcp_project_id}/locations/global"
        request: dict[str, Any] = {
            "parent": parent,
            "deidentify_config": {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {},
                            }
                        }
                    ]
                }
            },
            "inspect_config": {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                    {"name": "IP_ADDRESS"},
                ]
            },
            "item": {"value": text},
        }
        response = self._get_dlp_client().deidentify_content(request=request)
        return str(response.item.value)

    def redact_text(self, text: str) -> str:
        """Scrub PII and secret tokens from free-form text."""
        if not text:
            return text

        sanitized = text
        if self._enable_cloud_dlp:
            with contextlib.suppress(Exception):
                sanitized = self._scrub_with_cloud_dlp(sanitized)

        for replacement, pattern in _PII_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized

    def redact_value(self, value: Any, *, key_name: str = "") -> Any:
        """Recursively scrub PII from strings, mappings, and sequences."""
        lowered_key = key_name.lower()
        if any(token in lowered_key for token in _SENSITIVE_KEY_TOKENS):
            return "[REDACTED_FIELD]"

        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return {
                str(k): self.redact_value(v, key_name=str(k)) for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.redact_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_value(item) for item in value)
        return value


_DEFAULT_REDACTOR = PIIRedactor()


def get_pii_redactor(
    *,
    gcp_project_id: str = "",
    enable_cloud_dlp: bool = False,
) -> PIIRedactor:
    """Return a configured `PIIRedactor` (or the shared default local scrubber)."""
    if gcp_project_id and enable_cloud_dlp:
        return PIIRedactor(gcp_project_id=gcp_project_id, enable_cloud_dlp=True)
    return _DEFAULT_REDACTOR
