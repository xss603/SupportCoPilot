from typing import List, Optional, Dict, Any, Tuple
import gitlab
from app.core.config import settings


class GitLabManager:
    def __init__(self):
        self.url = settings.GITLAB_URL.rstrip("/")
        self.token = settings.effective_gitlab_write_token
        self.read_token = settings.effective_gitlab_read_token
        self.gl: Optional[gitlab.Gitlab] = None
        self._initialized = False
        self.read_gl: Optional[gitlab.Gitlab] = None
        self._read_initialized = False
        self._identity: Optional[Tuple[str, str, str, float]] = None
        self._write_auth_error: Optional[str] = None
        self._read_auth_error: Optional[str] = None
        self.rebind_if_settings_changed()

    # ------------------------------------------------------------------
    # Settings binding (lazy-init must not outlive a settings change)
    # ------------------------------------------------------------------

    def _settings_identity(self) -> Tuple[str, str, str, float]:
        """Cheap identity of everything a cached SDK client is bound to."""
        return (
            settings.GITLAB_URL.rstrip("/"),
            settings.effective_gitlab_write_token,
            settings.effective_gitlab_read_token,
            float(settings.GITLAB_TIMEOUT_SECONDS),
        )

    def rebind_if_settings_changed(self) -> bool:
        """Drop cached SDK clients when settings changed; cheap no-op otherwise.

        ``base_url``/tokens/timeouts are captured when a ``gitlab.Gitlab`` object
        is built.  Test harnesses (and config reloads) restart the GitLab mock
        on a new port, so a cached client would keep talking to the old port and
        the next sync/triage would silently fall back to simulation mode.
        """
        identity = self._settings_identity()
        if identity == self._identity:
            return False
        self._identity = identity
        self.url, self.token, self.read_token, _timeout = identity
        self.gl = None
        self.read_gl = None
        self._initialized = False
        self._read_initialized = False
        self._write_auth_error = None
        self._read_auth_error = None
        return True

    # ------------------------------------------------------------------
    # Diagnostics (used by /issues/sync to return an actionable error)
    # ------------------------------------------------------------------

    @property
    def read_auth_error(self) -> Optional[str]:
        return self._read_auth_error

    @property
    def write_auth_error(self) -> Optional[str]:
        return self._write_auth_error

    @staticmethod
    def token_is_configured(token: Optional[str]) -> bool:
        """True when a real-looking token is present (not empty/placeholder)."""
        if not token or not str(token).strip():
            return False
        return not str(token).strip().lower().startswith("glpat-your-token")

    def _ensure_client(self) -> Optional[gitlab.Gitlab]:
        self.rebind_if_settings_changed()
        # A cached client may have been nulled out without resetting the init
        # flag (the integration harness does exactly that between tests): rebuild
        # instead of permanently treating the manager as unconfigured.
        if self.gl is not None:
            return self.gl
        if self._initialized and self._write_auth_error is not None:
            return None
        self._initialized = True
        try:
            if self.token and not self.token.startswith("glpat-your-token"):
                client = gitlab.Gitlab(
                    self.url,
                    private_token=self.token,
                    timeout=settings.GITLAB_TIMEOUT_SECONDS,
                )
                client.auth()
                self.gl = client
                self._write_auth_error = None
                print(f"✅ Authenticated to GitLab at {self.url} as {self.gl.user.username}")
        except Exception as e:
            self._write_auth_error = str(e)
            print(f"Notice: GitLab authentication skipped ({e}). Operating in simulation/offline mode.")
            self.gl = None
        return self.gl

    def _ensure_read_client(self) -> Optional[gitlab.Gitlab]:
        self.rebind_if_settings_changed()
        if self.read_gl is not None:
            return self.read_gl
        if self._read_initialized and self._read_auth_error is not None:
            return None
        self._read_initialized = True
        token = self.read_token
        try:
            if token and not token.startswith("glpat-your-token"):
                client = gitlab.Gitlab(
                    self.url,
                    private_token=token,
                    timeout=settings.GITLAB_TIMEOUT_SECONDS,
                )
                client.auth()
                self.read_gl = client
                self._read_auth_error = None
                print(f"✅ Authenticated read-only to GitLab at {self.url} as {self.read_gl.user.username}")
        except Exception as e:
            self._read_auth_error = str(e)
            print(f"Notice: GitLab read authentication skipped ({e}). Operating in simulation/offline mode.")
            self.read_gl = None
        return self.read_gl

    def add_comment(self, project_id: int, issue_iid: int, body: str) -> Dict[str, Any]:
        """Post a discussion note on a GitLab issue."""
        gl = self._ensure_client()
        if not gl:
            print(f"[Simulated GitLab API] Comment posted to Project {project_id} Issue #{issue_iid}: {body[:80]}...")
            return {"id": 999999, "body": body, "created_at": "simulated"}

        try:
            project = gl.projects.get(project_id)
            issue = project.issues.get(issue_iid)
            note = issue.notes.create({"body": body})
            return {"id": note.id, "body": note.body, "created_at": note.created_at}
        except Exception as e:
            print(f"GitLab API error adding comment: {e}")
            raise

    def update_labels(self, project_id: int, issue_iid: int, add_labels: List[str]) -> List[str]:
        """Add labels to an issue without overwriting existing labels."""
        gl = self._ensure_client()
        if not gl:
            print(f"[Simulated GitLab API] Labels added to Project {project_id} Issue #{issue_iid}: {add_labels}")
            return add_labels

        try:
            project = gl.projects.get(project_id)
            issue = project.issues.get(issue_iid)
            existing = issue.labels or []
            merged = list(set(existing + add_labels))
            issue.labels = merged
            issue.save()
            return merged
        except Exception as e:
            print(f"GitLab API error updating labels: {e}")
            raise

    def clone_or_escalate_issue(
        self,
        source_project_id: int,
        source_issue_iid: int,
        target_project_id: int,
        title: str,
        description: str,
        labels: List[str],
        cross_link: bool = True,
    ) -> Dict[str, Any]:
        """
        Creates a downstream / escalated ticket in a target repository with an automatic backlink.
        """
        backlink = f"\n\n---\n*Cloned/Escalated from Support Issue #{source_issue_iid} in Project {source_project_id}*"
        full_desc = description + backlink

        gl = self._ensure_client()
        if not gl:
            print(f"[Simulated GitLab API] Cloned issue to Target Project {target_project_id}: '{title}'")
            return {
                "id": 888888,
                "iid": 42,
                "project_id": target_project_id,
                "title": title,
                "web_url": f"{self.url}/project/{target_project_id}/issues/42",
            }

        try:
            target_project = gl.projects.get(target_project_id)
            new_issue = target_project.issues.create({
                "title": title,
                "description": full_desc,
                "labels": labels,
            })

            if cross_link:
                self.add_comment(
                    source_project_id,
                    source_issue_iid,
                    f"🔗 **Downstream Ticket Created:** [{new_issue.title}]({new_issue.web_url}) in `{target_project.name}`",
                )

            return {
                "id": new_issue.id,
                "iid": new_issue.iid,
                "project_id": target_project_id,
                "title": new_issue.title,
                "web_url": new_issue.web_url,
            }
        except Exception as e:
            print(f"GitLab API error cloning issue: {e}")
            raise


gitlab_manager = GitLabManager()
