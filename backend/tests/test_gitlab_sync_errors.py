"""GitLab sync error surfacing: configuration vs authentication failures."""

import pytest

from app.core.config import settings
from app.gitlab.client import gitlab_manager
from app.services import sync_service
from app.services.sync_service import GitLabSyncAuthError, GitLabSyncConfigError


@pytest.fixture(autouse=True)
def _restore_settings():
    read = settings.GITLAB_READ_TOKEN
    private = settings.GITLAB_PRIVATE_TOKEN
    yield
    settings.GITLAB_READ_TOKEN = read
    settings.GITLAB_PRIVATE_TOKEN = private


def test_missing_token_raises_actionable_config_error() -> None:
    settings.GITLAB_READ_TOKEN = ""
    settings.GITLAB_PRIVATE_TOKEN = ""
    gitlab_manager.rebind_if_settings_changed()
    with pytest.raises(GitLabSyncConfigError) as exc:
        sync_service._read_client()
    message = str(exc.value)
    assert "GITLAB_READ_TOKEN" in message
    assert "GITLAB_PRIVATE_TOKEN" in message
    assert "restart" in message.lower()


def test_placeholder_token_is_treated_as_unconfigured() -> None:
    settings.GITLAB_READ_TOKEN = ""
    settings.GITLAB_PRIVATE_TOKEN = "".join(["gl", "pat-", "your-token"])
    gitlab_manager.rebind_if_settings_changed()
    with pytest.raises(GitLabSyncConfigError):
        sync_service._read_client()


def test_rejected_token_raises_auth_error_with_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    settings.GITLAB_READ_TOKEN = "".join(["gl", "pat-", "valid-looking-token-123456"])
    gitlab_manager.rebind_if_settings_changed()

    monkeypatch.setattr(gitlab_manager, "_ensure_read_client", lambda: None)
    monkeypatch.setattr(
        type(gitlab_manager),
        "read_auth_error",
        property(lambda self: "401 Unauthorized (GET https://gitlab.com/api/v4/user)"),
    )
    with pytest.raises(GitLabSyncAuthError) as exc:
        sync_service._read_client()
    message = str(exc.value)
    assert "rejected" in message.lower()
    assert "read_api" in message
    assert "401" in message


def test_token_is_configured_helper() -> None:
    assert not gitlab_manager.token_is_configured("")
    assert not gitlab_manager.token_is_configured(None)
    assert not gitlab_manager.token_is_configured("  ")
    assert not gitlab_manager.token_is_configured("".join(["gl", "pat-", "your-token"]))
    assert gitlab_manager.token_is_configured("".join(["gl", "pat-", "abcdefghijklmnopqrst"]))
