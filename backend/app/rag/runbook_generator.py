"""Read-only diagnostic runbook generator + strict CLI validator.

The generator only emits commands from an internal, audited library — it never
copies command text out of LLM output or issue descriptions.  Every candidate
command is validated against a read-only allowlist and rejected when it contains
shell chaining/redirection operators or mutating verbs.  A runbook is only
marked ``read_only_verified`` when *all* of its commands pass validation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from app.models.entities import Issue

# Shell metacharacters that would allow chaining, substitution, or redirection.
FORBIDDEN_SHELL_TOKENS: Sequence[str] = (";", "&&", "||", "|", ">", "<", "$(", "`")

# Mutating verbs (word-boundary matched) that must never appear in a diagnostic.
FORBIDDEN_MUTATING_RE = re.compile(
    r"\b(delete|apply|patch|edit|replace|exec|rm|chmod|chown|kill|drop|truncate|"
    r"create|insert|update|grant|revoke|restart|rollout|scale|drain|cordon)\b",
    re.IGNORECASE,
)

# Read-only tool allowlist: first token of a command must be one of these.
ALLOWED_FIRST_TOKENS = frozenset(
    {
        "kubectl",
        "openssl",
        "curl",
        "dig",
        "nslookup",
        "pg_isready",
        "psql",
        "istioctl",
        "helm",
        "vault",
        "gitlab-rake",
        "systemctl",
        "journalctl",
        "ss",
        "netstat",
        "df",
        "du",
        "free",
        "uptime",
        # RHEL / base-OS diagnostics
        "uname",
        "cat",
        "dnf",
        "rpm",
        "subscription-manager",
    }
)

# Read-only kubectl sub-commands; anything else (apply/delete/exec/...) is rejected.
_KUBECTL_READONLY_VERBS = frozenset(
    {
        "get",
        "describe",
        "logs",
        "top",
        "explain",
        "version",
        "api-resources",
        "api-versions",
        "cluster-info",
        "events",
        "config",
        "auth",
        "rollout",  # only combined with "status" below
    }
)

_MUTATING_CURL_FLAGS = re.compile(r"(-X\s*(?:POST|PUT|PATCH|DELETE))|(--request\s+(?:POST|PUT|PATCH|DELETE))", re.IGNORECASE)


def validate_read_only_command(command: str) -> bool:
    """Return True only when ``command`` is a safe, read-only diagnostic."""
    if not isinstance(command, str) or not command.strip():
        return False
    if any(token in command for token in FORBIDDEN_SHELL_TOKENS):
        return False
    if FORBIDDEN_MUTATING_RE.search(command):
        return False

    tokens = command.strip().split()
    if not tokens:
        return False
    first = tokens[0].lower()
    if first not in ALLOWED_FIRST_TOKENS:
        return False

    if first == "kubectl":
        if len(tokens) < 2:
            return False
        verb = tokens[1].lower()
        if verb not in _KUBECTL_READONLY_VERBS:
            return False
        if verb == "rollout" and (len(tokens) < 3 or tokens[2].lower() != "status"):
            return False
        if verb == "config" and (len(tokens) < 3 or tokens[2].lower() not in {"view", "get-contexts", "current-context"}):
            return False
        if verb == "auth" and (len(tokens) < 3 or tokens[2].lower() != "can-i"):
            return False

    if first == "psql":
        # psql must never receive -c / --command (arbitrary SQL including DROP).
        if "-c" in tokens or any(tok.startswith("--command") for tok in tokens):
            return False

    if first == "curl":
        if _MUTATING_CURL_FLAGS.search(command):
            return False
        # curl is only accepted in head/GET forms (read-only metadata probe).
        if not any(flag in tokens for flag in ("-I", "--head", "-sI", "-s", "--silent")):
            return False

    if first == "cat":
        # Only well-known read-only system files (no globbing into arbitrary paths).
        allowed_cat_targets = {
            "/proc/cmdline",
            "/etc/os-release",
            "/etc/redhat-release",
            "/etc/dnf/dnf.conf",
        }
        if len(tokens) != 2 or tokens[1] not in allowed_cat_targets:
            return False

    if first == "uname":
        if len(tokens) < 2 or tokens[1].lower() not in {
            "-r", "-a", "-s", "-m", "-v", "-sr", "-sm",
        }:
            return False

    if first == "dnf":
        if len(tokens) < 2 or tokens[1].lower() not in {
            "history", "repolist", "list", "info", "check", "version",
        }:
            return False

    if first == "rpm":
        if len(tokens) < 2 or not any(tok.startswith(("-q", "--query")) for tok in tokens[1:]):
            return False

    if first == "subscription-manager":
        if len(tokens) != 2 or tokens[1].lower() not in {"status", "identity", "list", "version"}:
            return False

    if first == "systemctl":
        if len(tokens) < 2 or tokens[1].lower() not in {
            "status", "list-units", "list-unit-files", "show", "is-active",
            "is-enabled", "is-failed", "cat", "get-default",
        }:
            return False

    if first == "journalctl":
        # Journal-maintenance flags mutate on-disk state.
        if any(
            tok.startswith(("--vacuum-time=", "--vacuum-size=", "--rotate", "--flush"))
            for tok in tokens
        ):
            return False

    if first == "openssl":
        if len(tokens) < 2 or tokens[1].lower() not in {"x509", "s_client", "verify", "version"}:
            return False

    if first == "vault":
        if len(tokens) < 2 or tokens[1].lower() not in {"status", "read", "list", "token", "version"}:
            return False

    if first == "systemctl":
        if len(tokens) < 3 or tokens[1].lower() not in {"status", "is-active", "list-units"}:
            return False

    if first == "journalctl":
        # Journal-maintenance flags mutate on-disk state.
        if any(
            tok.startswith(("--vacuum-time=", "--vacuum-size=", "--rotate", "--flush"))
            for tok in tokens
        ):
            return False

    return True


@dataclass
class ValidatedCommand:
    label: str
    command: str
    language: str = "bash"
    description: Optional[str] = None


@dataclass
class GeneratedRunbook:
    title: str
    summary: Optional[str] = None
    steps: List[str] = field(default_factory=list)
    commands: List[ValidatedCommand] = field(default_factory=list)
    read_only_verified: bool = True


_FENCED_CODE_RE = re.compile(r"```(?:bash|sh|shell)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


class DiagnosticGenerator:
    """Pure-rule diagnostic runbook synthesis (no LLM command generation)."""

    def generate_diagnostic_runbook(
        self,
        query: str,
        doc_chunks: Sequence[Dict[str, Any]],
    ) -> Optional[GeneratedRunbook]:
        """Build a runbook from indexed documentation code blocks, re-validating every line.

        Commands are *never* trusted because they came from documentation — each
        candidate line is re-checked against the read-only allowlist and dropped
        when it mutates state or contains shell chaining.
        """
        candidates: List[str] = []
        for chunk in doc_chunks or []:
            if not isinstance(chunk, dict):
                continue
            content = str(chunk.get("content") or "")
            for block in _FENCED_CODE_RE.findall(content):
                for raw_line in block.splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or line.startswith("//"):
                        continue
                    candidates.append(line)

        verified: List[ValidatedCommand] = []
        seen = set()
        for line in candidates:
            if line in seen:
                continue
            seen.add(line)
            if not validate_read_only_command(line):
                continue
            verified.append(
                ValidatedCommand(
                    label=f"Read-only diagnostic {len(verified) + 1}",
                    command=line,
                    description="Extracted from indexed documentation and re-validated as read-only.",
                )
            )

        if not verified:
            return None

        return GeneratedRunbook(
            title=f"Read-only diagnostic runbook — {str(query)[:100]}",
            summary=(
                "Every command below was re-validated against the strict read-only "
                "allowlist; mutating verbs and shell chaining were rejected."
            ),
            steps=[
                "Reproduce the reported failure with read-only diagnostics.",
                "Capture command output and compare it with the documented expected state.",
                "Escalate if a configuration change is required.",
            ],
            commands=verified,
            read_only_verified=all(
                validate_read_only_command(command.command) for command in verified
            ),
        )

    _COMMAND_LIBRARY: Dict[str, List[Dict[str, str]]] = {
        "istio": [
            {
                "label": "Inspect PeerAuthentication policies",
                "command": "kubectl get peerauthentication --all-namespaces -o wide",
                "description": "Read-only mTLS policy listing across namespaces.",
            },
            {
                "label": "Inspect DestinationRule TLS mode",
                "command": "kubectl get destinationrule --all-namespaces -o wide",
                "description": "Verify ISTIO_MUTUAL traffic policies.",
            },
            {
                "label": "Check mesh proxy sync status",
                "command": "istioctl proxy-status",
                "description": "Read-only Envoy configuration sync status.",
            },
            {
                "label": "Inspect ingress gateway pods",
                "command": "kubectl get pods --all-namespaces -o wide",
                "description": "Confirm gateway/backend readiness and restart counts.",
            },
        ],
        "vault": [
            {
                "label": "Inspect serving certificate expiry",
                "command": "openssl x509 -in /etc/ssl/certs/tls.crt -noout -enddate",
                "description": "Read-only x509 validity window check.",
            },
            {
                "label": "Inspect Vault PKI health",
                "command": "vault status",
                "description": "Read-only Vault seal/health status.",
            },
            {
                "label": "Inspect vault-agent init container logs",
                "command": "kubectl logs -n vault -l app=vault-agent -c vault-agent-init --tail=100",
                "description": "Read-only certificate renewal logs.",
            },
            {
                "label": "List certificate-related events",
                "command": "kubectl get events --all-namespaces --sort-by=.lastTimestamp",
                "description": "Read-only recent cluster events.",
            },
        ],
        "k8s": [
            {
                "label": "List pod status",
                "command": "kubectl get pods --all-namespaces -o wide",
                "description": "Read-only pod readiness and restart counts.",
            },
            {
                "label": "Inspect pod resource usage",
                "command": "kubectl top pods --all-namespaces",
                "description": "Read-only CPU/memory usage to spot OOM pressure.",
            },
            {
                "label": "List recent events",
                "command": "kubectl get events --all-namespaces --sort-by=.lastTimestamp",
                "description": "Read-only event stream for OOMKilled/CrashLoopBackOff.",
            },
            {
                "label": "Describe pods in the default namespace",
                "command": "kubectl describe pods -n default",
                "description": "Read-only describe output for the failing workload.",
            },
        ],
        "postgres": [
            {
                "label": "Check database readiness",
                "command": "pg_isready -h localhost -p 5432",
                "description": "Read-only PostgreSQL availability probe.",
            },
            {
                "label": "Inspect migration jobs",
                "command": "kubectl get jobs --all-namespaces -l component=db-migration",
                "description": "Read-only migration job status.",
            },
            {
                "label": "Inspect database pods",
                "command": "kubectl get pods --all-namespaces -l app=postgres",
                "description": "Read-only PostgreSQL pod status.",
            },
        ],
        "ci": [
            {
                "label": "List runner pods",
                "command": "kubectl get pods -n gitlab-runner -l app=gitlab-runner",
                "description": "Read-only runner availability check.",
            },
            {
                "label": "Inspect runner logs",
                "command": "kubectl logs -n gitlab-runner -l app=gitlab-runner --tail=100",
                "description": "Read-only Docker-in-Docker runner logs.",
            },
            {
                "label": "Check runner configuration",
                "command": "kubectl get configmaps -n gitlab-runner",
                "description": "Read-only runner configuration listing.",
            },
        ],
        "rhel": [
            {
                "label": "Inspect running kernel version",
                "command": "uname -r",
                "description": "Read-only kernel release currently booted.",
            },
            {
                "label": "Inspect the boot kernel command line",
                "command": "cat /proc/cmdline",
                "description": "Read-only view of the parameters passed to the kernel at boot.",
            },
            {
                "label": "Inspect the OS release",
                "command": "cat /etc/os-release",
                "description": "Read-only RHEL version/VERSION_ID confirmation.",
            },
            {
                "label": "List recent package transactions",
                "command": "dnf history list",
                "description": "Read-only DNF transaction history (identify a bad upgrade).",
            },
            {
                "label": "List enabled repositories",
                "command": "dnf repolist",
                "description": "Read-only enabled repository/application-stream overview.",
            },
            {
                "label": "List failed system units",
                "command": "systemctl list-units --state=failed",
                "description": "Read-only list of failed systemd units.",
            },
            {
                "label": "Inspect boot-time error messages",
                "command": "journalctl -b -p err --no-pager",
                "description": "Read-only errors from the current boot.",
            },
            {
                "label": "Inspect subscription registration state",
                "command": "subscription-manager status",
                "description": "Read-only subscription/entitlement status.",
            },
        ],
        "generic": [
            {
                "label": "List workload status",
                "command": "kubectl get pods --all-namespaces -o wide",
                "description": "Read-only cluster workload status.",
            },
            {
                "label": "List recent events",
                "command": "kubectl get events --all-namespaces --sort-by=.lastTimestamp",
                "description": "Read-only recent cluster events.",
            },
            {
                "label": "Check node health",
                "command": "kubectl get nodes -o wide",
                "description": "Read-only node readiness and capacity.",
            },
        ],
    }

    def _pick_profile(self, text: str) -> str:
        lowered = text.lower()
        checks = (
            ("istio", ("istio", "mtls", "peer authentication", "peerauthentication", "destinationrule", "envoy", "502")),
            ("vault", ("vault", "pki", "x509", "certificate", "cert", "tls", "san ")),
            ("rhel", ("rhel", "red hat enterprise linux", "kernel parameter", "kernel cmdline", "dnf", "rpm", "subscription-manager", "systemd", "grub", "boot loader", "ostree")),
            ("k8s", ("kubernetes", "k8s", "kubectl", "crashloopbackoff", "oomkilled", "pod", "readiness", "liveness")),
            ("postgres", ("postgres", "postgresql", "database", "migration", "alembic", "grant", "ddl")),
            ("ci", ("runner", "pipeline", "ci/cd", "docker-in-docker", "dind", "executor")),
        )
        for profile, keywords in checks:
            if any(keyword in lowered for keyword in keywords):
                return profile
        return "generic"

    def generate(
        self,
        issue: Issue,
        component: Optional[str] = None,
        category: Optional[str] = None,
        *,
        abstained: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Build a validated read-only DiagnosticRunbook, or None for abstained issues."""
        if abstained:
            return None

        haystack = " ".join(
            part
            for part in (
                issue.title or "",
                issue.description or "",
                component or "",
                category or "",
            )
            if part
        )
        profile = self._pick_profile(haystack)
        commands = list(self._COMMAND_LIBRARY.get(profile) or self._COMMAND_LIBRARY["generic"])

        verified_commands: List[Dict[str, str]] = []
        for command in commands:
            if validate_read_only_command(command["command"]):
                verified_commands.append(
                    {
                        "label": command["label"],
                        "command": command["command"],
                        "language": "bash",
                        "description": command["description"],
                    }
                )

        if not verified_commands:
            return None

        display_component = (component or "Platform").strip() or "Platform"
        return {
            "title": f"Read-only diagnostic runbook — {display_component}",
            "summary": (
                f"Non-destructive diagnostics generated for issue #{issue.iid}. "
                "Every command passed the read-only validator; no mutating verbs or shell "
                "chaining operators are present."
            ),
            "steps": [
                "Confirm the failing component and the exact error message reported by the user.",
                "Run the read-only diagnostic commands below and capture their output.",
                "Compare the observed state against the indexed documentation before proposing a remediation.",
                "Escalate to the owning team if a configuration change is required.",
            ],
            "commands": verified_commands,
            "read_only_verified": all(
                validate_read_only_command(command["command"]) for command in verified_commands
            ),
        }


runbook_generator = DiagnosticGenerator()
