"""Secure secret resolution via Google Cloud Secret Manager with env fallback.

Zero API keys or credentials are hardcoded anywhere in the codebase. In cloud
deployments (Cloud Run / Vertex AI Agent Engine), secrets are resolved through
Workload Identity + Secret Manager or injected as read-only environment
variables backed by Secret Manager secret versions.
"""

from __future__ import annotations

import os
from typing import Protocol


class SecretAccessError(RuntimeError):
    """Raised when a required secret cannot be resolved safely."""


class _SecretManagerClientProtocol(Protocol):
    """Minimal structural protocol matching `SecretManagerServiceClient`."""

    def access_secret_version(self, *, name: str) -> object: ...


class SecretProvider:
    """Fail-closed secret loader supporting Google Cloud Secret Manager and env injection."""

    def __init__(
        self,
        *,
        project_id: str = "",
        client: _SecretManagerClientProtocol | None = None,
    ) -> None:
        self._project_id = project_id.strip()
        self._client = client
        self._cache: dict[str, str] = {}

    def _get_client(self) -> _SecretManagerClientProtocol:
        if self._client is not None:
            return self._client
        from google.cloud import secretmanager  # lazy import keeps local startup lightweight

        self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_name: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = True,
    ) -> str | None:
        """Resolve a secret from cache, environment injection, or Secret Manager.

        Resolution order:
        1. In-process cache (avoids repeated RPCs per turn).
        2. Environment variable (used by Cloud Run Secret Manager mounts & local `.env`).
        3. Google Cloud Secret Manager API (`projects/{project}/secrets/{name}/versions/{ver}`).

        Args:
            secret_name: Logical Secret Manager secret ID.
            env_var: Optional environment variable name populated by runtime secret mount.
            version: Secret Manager version alias or numeric string (default: `"latest"`).
            required: If `True`, raise `SecretAccessError` when the secret cannot be found.

        Returns:
            The resolved secret string, or `None` when `required=False` and absent.

        Raises:
            SecretAccessError: When `required=True` and resolution fails.
        """
        cache_key = f"{secret_name}:{version}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if env_var:
            env_value = os.environ.get(env_var, "").strip()
            if env_value and not env_value.startswith("replace-with-"):
                self._cache[cache_key] = env_value
                return env_value

        if self._project_id:
            resource_name = (
                f"projects/{self._project_id}/secrets/{secret_name}/versions/{version}"
            )
            try:
                client = self._get_client()
                response = client.access_secret_version(name=resource_name)
                payload = getattr(response, "payload", None)
                data = getattr(payload, "data", b"")
                decoded = data.decode("utf-8").strip() if isinstance(data, bytes) else str(data)
                if decoded:
                    self._cache[cache_key] = decoded
                    return decoded
            except Exception as exc:  # noqa: BLE001 — fail closed with explicit context
                if required:
                    raise SecretAccessError(
                        f"Failed to access secret '{secret_name}' from Secret Manager "
                        f"project '{self._project_id}': {type(exc).__name__}"
                    ) from exc
                return None

        if required:
            hint = f"or set environment variable '{env_var}'" if env_var else ""
            raise SecretAccessError(
                f"Secret '{secret_name}' is unavailable. Configure GCP_PROJECT_ID for "
                f"Secret Manager {hint}.".strip()
            )
        return None

    def clear_cache(self) -> None:
        """Clear cached secret values (e.g., on secret rotation or tests)."""
        self._cache.clear()
