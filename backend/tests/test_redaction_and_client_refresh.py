"""Regression tests for T4 redaction depth and per-request client re-binding.

These cover two acceptance-suite failure classes:

* secrets nested in JSON/YAML (including fenced code blocks) and note-hook
  bodies must be masked before persistence/embedding/LLM dispatch;
* ``gitlab_manager`` / ``llm_client`` cache ``base_url`` + SDK objects at first
  use, so they must re-bind when settings change (mock cluster restarted on a
  different port) instead of silently using a stale endpoint.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.gitlab.client import GitLabManager
from app.services.feedback_service import contains_sensitive_data, redact_text
from app.services.llm_client import LLMClient


# ---------------------------------------------------------------------------
# T4: redaction depth
# ---------------------------------------------------------------------------


def test_redact_text_masks_secrets_nested_in_json_fenced_block() -> None:
    pat = "".join(["gl", "pat-", "NestedBlockToken12345678"])
    redis_dsn = "redis://default:SuperRedisPass99@redis.internal:6379/0"
    password = "NestedYamlPass!987654"
    body = (
        "Config dump:\n"
        "```json\n"
        f'{{"gitlab": {{"token": "{pat}"}}, "cache": {{"url": "{redis_dsn}"}}, '
        f'"password": "{password}"}}\n'
        "```\n"
        "Causing Istio 502 error."
    )

    redacted = redact_text(body)

    for raw in (pat, "SuperRedisPass99", password):
        assert raw not in redacted
    assert "[REDACTED:GITLAB_TOKEN]" in redacted
    assert "[REDACTED:DB_DSN]" in redacted
    assert "[REDACTED:SECRET]" in redacted
    assert contains_sensitive_data(body) is True


def test_redact_text_masks_yaml_style_nested_secrets() -> None:
    body = (
        "elasticsearch:\n"
        "  auth:\n"
        "    password: YamlNestedPass!123456\n"
        "    api_key=YamlNestedApiKey123456\n"
    )
    redacted = redact_text(body)
    assert "YamlNestedPass!123456" not in redacted
    assert "YamlNestedApiKey123456" not in redacted


def test_redact_text_does_not_remask_typed_masks() -> None:
    jwt_tok = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    )
    text = f"Header: Bearer super_secret_api_token_abcdef123456 Token: {jwt_tok}"
    redacted = redact_text(text)
    assert "super_secret_api_token_abcdef123456" not in redacted
    assert jwt_tok not in redacted
    assert "Bearer [REDACTED:TOKEN]" in redacted
    assert "[REDACTED:JWT]" in redacted


def test_redact_text_preserves_benign_technical_identifiers() -> None:
    benign = (
        "Pod pod-abc123def456 in namespace istio-system returned 502 Bad Gateway "
        "running release v1.2.3 (partial prefix glpat-short and AKIA123 are not full keys)."
    )
    assert redact_text(benign) == benign
    assert contains_sensitive_data(benign) is False


# ---------------------------------------------------------------------------
# Client re-binding across settings changes
# ---------------------------------------------------------------------------


def _fake_gitlab_module(monkeypatch: pytest.MonkeyPatch) -> list[SimpleNamespace]:
    created: list[SimpleNamespace] = []

    class FakeGitlab:
        def __init__(self, url: str, private_token: str, timeout: float = 15.0) -> None:
            self.url = url
            self.private_token = private_token
            self.timeout = timeout
            self.user = SimpleNamespace(username="mock-bot")
            created.append(SimpleNamespace(**self.__dict__))

        def auth(self) -> None:
            return None

    monkeypatch.setattr("app.gitlab.client.gitlab.Gitlab", FakeGitlab)
    return created


def test_gitlab_manager_rebinds_when_url_or_token_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITLAB_URL", "http://127.0.0.1:9101")
    monkeypatch.setattr(settings, "GITLAB_READ_TOKEN", "".join(["gl", "pat-", "read-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_WRITE_TOKEN", "".join(["gl", "pat-", "write-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_PRIVATE_TOKEN", "")
    created = _fake_gitlab_module(monkeypatch)

    manager = GitLabManager()
    first = manager._ensure_read_client()
    assert first is not None
    assert created[-1].url == "http://127.0.0.1:9101"

    # Same settings: the cached client is reused (no per-request churn).
    assert manager._ensure_read_client() is first
    assert len(created) == 1

    # Mock cluster restarted on a new port: the client must be rebuilt.
    monkeypatch.setattr(settings, "GITLAB_URL", "http://127.0.0.1:9202")
    second = manager._ensure_read_client()
    assert second is not None and second is not first
    assert created[-1].url == "http://127.0.0.1:9202"

    # Write client re-binds too.
    write_client = manager._ensure_client()
    assert write_client is not None
    assert created[-1].url == "http://127.0.0.1:9202"
    assert created[-1].private_token == "".join(["gl", "pat-", "write-token-1234567890"])


def test_gitlab_manager_rebuilds_externally_cleared_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GITLAB_URL", "http://127.0.0.1:9303")
    monkeypatch.setattr(settings, "GITLAB_READ_TOKEN", "".join(["gl", "pat-", "read-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_WRITE_TOKEN", "".join(["gl", "pat-", "write-token-1234567890"]))
    monkeypatch.setattr(settings, "GITLAB_PRIVATE_TOKEN", "")
    _fake_gitlab_module(monkeypatch)

    manager = GitLabManager()
    first = manager._ensure_read_client()
    assert first is not None

    # The integration harness nulls the cached SDK object without resetting the
    # init flag; the next request must rebuild rather than stay unconfigured.
    manager.read_gl = None
    manager.gl = None
    rebuilt = manager._ensure_read_client()
    assert rebuilt is not None and rebuilt is not first
    assert manager._ensure_client() is not None


def test_llm_client_rebinds_base_url_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://127.0.0.1:9404/v1")
    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-first-key")
    client = LLMClient()
    assert client.base_url == "http://127.0.0.1:9404/v1"
    assert client.api_key == "sk-first-key"
    assert client.rebind_if_settings_changed() is False

    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://127.0.0.1:9505/v1")
    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-second-key")
    assert client.rebind_if_settings_changed() is True
    assert client.base_url == "http://127.0.0.1:9505/v1"
    assert client.api_key == "sk-second-key"
