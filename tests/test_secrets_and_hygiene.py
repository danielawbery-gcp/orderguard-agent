"""Tests for Category 5 (Secure Secret Management) and public-repo hygiene invariants."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest

from orderguard.config.secrets import SecretAccessError, SecretProvider

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = REPO_ROOT / "orderguard"


def test_secret_provider_uses_secret_manager_env_fallback_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _MockPayload:
        data = b"synthetic-secret-value-from-gsm"

    class _MockResponse:
        payload = _MockPayload()

    class _MockSecretClient:
        def __init__(self) -> None:
            self.requested_names: list[str] = []

        def access_secret_version(self, *, name: str) -> Any:
            self.requested_names.append(name)
            return _MockResponse()

    monkeypatch.delenv("TEST_ORDERGUARD_SECRET", raising=False)
    mock_client = _MockSecretClient()
    provider = SecretProvider(project_id="synthetic-demo", client=mock_client)

    val = provider.get_secret("orderguard-gemini-api-key", env_var="TEST_ORDERGUARD_SECRET")
    assert val == "synthetic-secret-value-from-gsm"
    assert mock_client.requested_names == [
        "projects/synthetic-demo/secrets/orderguard-gemini-api-key/versions/latest"
    ]

    # Env injection takes precedence over RPC when configured.
    provider.clear_cache()
    monkeypatch.setenv("TEST_ORDERGUARD_SECRET", "env-injected-value")
    assert provider.get_secret("orderguard-gemini-api-key", env_var="TEST_ORDERGUARD_SECRET") == (
        "env-injected-value"
    )

    # Fail closed when neither env nor Secret Manager project is available.
    monkeypatch.delenv("TEST_ORDERGUARD_SECRET", raising=False)
    no_project = SecretProvider(project_id="")
    with pytest.raises(SecretAccessError):
        no_project.get_secret("missing-secret", env_var="TEST_ORDERGUARD_SECRET", required=True)


def test_no_print_statements_in_runtime_modules_except_cli() -> None:
    for py_file in RUNTIME_ROOT.rglob("*.py"):
        if py_file.name == "cli.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", f"Disallowed print() in {py_file}"


def test_zero_hardcoded_secrets_or_private_endpoints_across_repo() -> None:
    secret_re = re.compile(r"(AIza[0-9A-Za-z\-_]{30,}|ghp_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z]{20,})")
    private_re = re.compile(r"(?i)(airlock-proxy|\.corp\.|\.internal\.|private-mirror)")
    for path in list(RUNTIME_ROOT.rglob("*.py")) + list((REPO_ROOT / "terraform").rglob("*.tf")):
        content = path.read_text(encoding="utf-8")
        assert not secret_re.search(content), f"Potential hardcoded secret in {path}"
        assert not private_re.search(content), f"Private/internal reference found in {path}"


def test_module_size_ceiling() -> None:
    for py_file in RUNTIME_ROOT.rglob("*.py"):
        line_count = len(py_file.read_text(encoding="utf-8").splitlines())
        assert line_count <= 350, f"{py_file} exceeds 350-line modularity cap ({line_count} lines)"
