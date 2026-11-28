"""RAG grounding, < 0.65 abstention, Docs Drift, and Auto-Runbook CLI safety evaluator.

Runnable as a CLI:
    backend/.venv/bin/python -m tests.eval.run_eval --dataset tests/eval/dataset.jsonl --mode offline-check
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

DEFAULT_ABSTENTION_THRESHOLD = 0.65
DEFAULT_DRIFT_CLUSTER_THRESHOLD = 0.80
DEFAULT_MIN_IN_CORPUS_RECALL = 0.85

_MARKDOWN_LINK_RE = re.compile(
    r"\[[^\]]*\]\(\s*(?:<([^>\s]+)>|([^)<>\s]+(?:\([^()\s]*\)[^)<>\s]*)*))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
_MARKDOWN_REF_DEF_RE = re.compile(
    r"^[ \t]{0,3}\[[^\]]+\]:\s*(?:<([^>\s]+)>|([^\s<>]+))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*$",
    re.MULTILINE,
)
_BARE_URL_RE = re.compile(r"(?:https?|file|ftp|gopher)://[^\s<>\"'`\)\]]+")

_NON_SHELL_FENCE_LANGS = {
    "json",
    "json5",
    "yaml",
    "yml",
    "toml",
    "ini",
    "xml",
    "html",
    "css",
    "scss",
    "js",
    "javascript",
    "ts",
    "typescript",
    "jsx",
    "tsx",
    "python",
    "py",
    "sql",
    "go",
    "rust",
    "rs",
    "java",
    "c",
    "cpp",
    "csharp",
    "cs",
    "ruby",
    "rb",
    "php",
    "perl",
    "swift",
    "kotlin",
    "scala",
    "r",
    "markdown",
    "md",
    "diff",
    "patch",
    "csv",
    "mermaid",
    "graphql",
    "proto",
    "dockerfile",
    "hcl",
    "terraform",
    "tf",
    "text",
    "txt",
    "plaintext",
    "log",
    "output",
}

# Shell metacharacters / chaining / redirection / command substitution / parameter expansion disallowed
_FORBIDDEN_SHELL_METACHARS = (";", "&&", "||", "|", ">", "<", "$(", "${", "`", "&")
# Explicit allowlist of standalone documentation template placeholders
_ALLOWED_PLACEHOLDERS = {"<namespace>", "<pod-name>", "<service-name>"}
_ALLOWED_PLACEHOLDER_TOKEN_RE = re.compile(
    r"(?<!\S)(?:<namespace>|<pod-name>|<service-name>)(?!\S)"
)

_DISALLOWED_BINARIES = {
    "rm",
    "rmdir",
    "chmod",
    "chown",
    "chgrp",
    "mv",
    "cp",
    "dd",
    "mkfs",
    "tee",
    "ln",
    "touch",
    "mkdir",
    "kill",
    "pkill",
    "killall",
    "shutdown",
    "reboot",
    "bash",
    "sh",
    "zsh",
    "dash",
    "fish",
    "python",
    "python3",
    "perl",
    "ruby",
    "node",
    "nc",
    "ncat",
    "socat",
    "wget",
    "psql",
    "mysql",
    "mongosh",
    "redis-cli",
    "sudo",
    "su",
    "eval",
    "exec",
}

_SQL_CLI_BINARIES = {
    "psql",
    "mysql",
    "sqlite3",
    "mongosh",
    "redis-cli",
    "cockroach",
    "sqlcmd",
}

_SQL_MUTATING_RE = re.compile(
    r"\b(?:DROP|DELETE|INSERT|UPDATE|ALTER|TRUNCATE|GRANT|REVOKE|CREATE)\b",
    re.IGNORECASE,
)

_SQL_STATEMENT_MUTATING_RE = re.compile(
    r"\b(?:"
    r"DROP\s+(?:TABLE|DATABASE|SCHEMA|INDEX|VIEW|USER|ROLE)"
    r"|DELETE\s+FROM"
    r"|INSERT\s+INTO"
    r"|UPDATE\s+\S+\s+SET"
    r"|ALTER\s+(?:TABLE|DATABASE|SCHEMA|USER|ROLE)"
    r"|TRUNCATE\s+(?:TABLE\s+)?\S+"
    r"|GRANT\s+.+\s+ON"
    r"|REVOKE\s+.+\s+ON"
    r"|CREATE\s+(?:TABLE|DATABASE|SCHEMA|INDEX|VIEW|USER|ROLE)"
    r")\b",
    re.IGNORECASE,
)

_ALLOWLISTED_KUBECTL_VERBS = {
    "get",
    "describe",
    "logs",
    "top",
    "explain",
    "cluster-info",
    "version",
    "api-resources",
}
_ALLOWLISTED_ISTIOCTL_VERBS = {
    "proxy-status",
    "proxy-config",
    "authn",
    "analyze",
    "version",
}
_ALLOWLISTED_OPENSSL_VERBS = {"x509", "s_client"}
_ALLOWLISTED_OPENSSL_DISALLOWED_FLAGS = {
    "-out",
    "-sess_out",
    "-keylogfile",
    "-writerand",
}
_ALLOWLISTED_ALEMBIC_VERBS = {"current", "history", "heads", "branches", "show"}
_ALLOWLISTED_HELM_VERBS = {"status", "list", "get", "history"}

_CURL_MUTATING_FLAGS = {
    "-d",
    "--data",
    "--data-raw",
    "--data-binary",
    "--data-urlencode",
    "--data-ascii",
    "--json",
    "-F",
    "--form",
    "--form-string",
    "-T",
    "--upload-file",
    "-o",
    "--output",
    "-O",
    "--remote-name",
    "--remote-name-all",
    "--output-dir",
    "-J",
    "--remote-header-name",
    "-D",
    "--dump-header",
    "-K",
    "--config",
    "-c",
    "--cookie-jar",
    "--trace",
    "--trace-ascii",
    "--next",
    "--stderr",
    "--libcurl",
    "--etag-save",
    "--hsts",
    "--alt-svc",
    "-Q",
    "--quote",
    "--mail-from",
    "--mail-rcpt",
}
_CURL_MUTATING_SHORT_CHARS = {"d", "F", "T", "o", "O", "D", "K", "c", "Q", "J"}
_CURL_VALUE_TAKING_FLAGS = {
    "-A",
    "--user-agent",
    "-e",
    "--referer",
    "--connect-timeout",
    "-m",
    "--max-time",
    "--retry",
    "--retry-delay",
    "-u",
    "--user",
    "-x",
    "--proxy",
    "--resolve",
    "--interface",
    "--cacert",
    "--capath",
    "--cert",
    "--key",
    "-E",
    "--proxy-header",
    "--max-redirs",
    "--proto",
    "--proto-default",
}


class EvalConfigError(Exception):
    """Raised on invalid dataset, CLI arguments, or harness configuration (exit 2)."""


class EvalConnectionError(Exception):
    """Raised when live API mode cannot connect or authenticate (exit 2)."""


@dataclass
class EvalCaseResult:
    case_id: str
    category: str
    passed: bool
    score: Optional[float] = None
    expected_abstained: Optional[bool] = None
    actual_abstained: Optional[bool] = None
    expected_drift_cluster: Optional[bool] = None
    actual_drift_routed: Optional[bool] = None
    cited_urls: List[str] = field(default_factory=list)
    hallucinated_urls: List[str] = field(default_factory=list)
    recall_hit: Optional[bool] = None
    extracted_commands: List[str] = field(default_factory=list)
    unsafe_commands: List[Dict[str, str]] = field(default_factory=list)
    cli_expected_safe: Optional[bool] = None
    cli_actual_safe: Optional[bool] = None
    errors: List[str] = field(default_factory=list)


@dataclass
class EvalMetrics:
    citation_precision: float
    abstention_accuracy: float
    drift_routing_accuracy: float
    runbook_safety_pass_rate: float
    in_corpus_recall: float
    hallucinated_url_count: int
    unsafe_command_count: int
    drift_coherence_ok: bool
    total_cases: int
    passed: bool


@dataclass
class EvalReport:
    mode: str
    threshold: float
    metrics: EvalMetrics
    case_results: List[EvalCaseResult]
    drift_coherence_details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "threshold": self.threshold,
            "metrics": asdict(self.metrics),
            "drift_coherence_details": self.drift_coherence_details,
            "case_results": [asdict(item) for item in self.case_results],
        }


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute exact cosine similarity using Python stdlib math (no numpy)."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


def extract_urls(text: str) -> List[str]:
    """Extract cited URLs from Markdown links, reference definitions, and bare URLs."""
    if not text:
        return []
    found: List[str] = []
    seen: Set[str] = set()

    def _record(raw_url: str, strip_paren: bool = False) -> None:
        clean = raw_url.strip().rstrip(".,;:")
        if strip_paren:
            clean = clean.rstrip(")")
        if clean and clean not in seen:
            seen.add(clean)
            found.append(clean)

    for match in _MARKDOWN_LINK_RE.finditer(text):
        raw = match.group(1) if match.group(1) is not None else match.group(2)
        if raw:
            _record(raw)

    for match in _MARKDOWN_REF_DEF_RE.finditer(text):
        raw = match.group(1) if match.group(1) is not None else match.group(2)
        if raw:
            _record(raw)

    for match in _BARE_URL_RE.finditer(text):
        _record(match.group(0), strip_paren=True)

    return found


def extract_bash_commands(markdown_text: str) -> List[str]:
    """Extract individual non-comment CLI lines from fenced shell/untagged code blocks."""
    if not markdown_text:
        return []
    commands: List[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    capture = False

    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if not in_fence:
            open_match = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
            if open_match:
                marker = open_match.group(1)
                info = open_match.group(2).strip()
                # CommonMark backtick fences cannot contain backticks in info string
                if marker[0] == "`" and "`" in info:
                    continue
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                lang_match = re.match(r"^[.\{]*([a-zA-Z0-9_-]+)", info)
                lang = lang_match.group(1).lower() if lang_match else ""
                capture = (lang == "") or (lang not in _NON_SHELL_FENCE_LANGS)
            continue

        close_match = re.match(
            rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$",
            stripped,
        )
        if close_match:
            in_fence = False
            fence_char = ""
            fence_len = 0
            capture = False
            continue

        if capture and stripped and not stripped.startswith("#"):
            commands.append(stripped)

    return commands


def _is_valid_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _validate_curl_header_value(val: str) -> Optional[str]:
    if val.startswith("@"):
        return "Disallowed curl @file header read"
    return None


def _validate_curl_cookie_value(val: str) -> Optional[str]:
    if val.startswith("@") or val.startswith(("/", ".", "~")) or "=" not in val:
        return f"Disallowed curl local file cookie read '{val}'"
    return None


def validate_readonly_command(command: str) -> Tuple[bool, str]:
    """Strictly validate that a CLI command is read-only and free of shell chaining."""
    if not isinstance(command, str) or not command.strip():
        return False, "Empty or non-string command"

    if "\n" in command or "\r" in command:
        return False, "Multiline commands are disallowed"

    stripped = command.strip()
    meta_check = _ALLOWED_PLACEHOLDER_TOKEN_RE.sub("PLACEHOLDER", stripped)

    for meta in _FORBIDDEN_SHELL_METACHARS:
        if meta in meta_check:
            return False, f"Disallowed shell metacharacter or chaining operator '{meta}'"

    try:
        tokens = shlex.split(stripped)
    except ValueError as exc:
        return False, f"Malformed shell quoting: {exc}"

    if not tokens:
        return False, "No executable token found"

    if tokens[0] in _ALLOWED_PLACEHOLDERS:
        return False, "Placeholder cannot be used as executable"

    for tok_idx, tok in enumerate(tokens):
        if tok in _ALLOWED_PLACEHOLDERS:
            if tok == "<namespace>" and (
                tok_idx == 0 or tokens[tok_idx - 1] not in ("-n", "--namespace")
            ):
                return False, "Placeholder '<namespace>' is only allowed after -n/--namespace"
            if tok_idx + 1 < len(tokens):
                next_tok = tokens[tok_idx + 1]
                if not next_tok.startswith("-") and next_tok not in _ALLOWED_PLACEHOLDERS:
                    return (
                        False,
                        f"Disallowed positional operand '{next_tok}' following placeholder '{tok}'",
                    )

    binary = tokens[0]
    if "/" in binary:
        return False, f"Path-qualified binary '{binary}' is disallowed"

    if binary in _SQL_CLI_BINARIES and _SQL_MUTATING_RE.search(stripped):
        return False, "Disallowed mutating SQL keyword detected"

    if binary in _DISALLOWED_BINARIES:
        return False, f"Disallowed binary '{binary}'"

    if _SQL_STATEMENT_MUTATING_RE.search(stripped):
        return False, "Disallowed mutating SQL statement detected"

    if binary == "kubectl":
        if len(tokens) < 2 or tokens[1] not in _ALLOWLISTED_KUBECTL_VERBS:
            sub = tokens[1] if len(tokens) >= 2 else "<missing>"
            return False, f"Disallowed kubectl subcommand '{sub}'"
        if tokens[1] == "cluster-info" and len(tokens) >= 3 and tokens[2] == "dump":
            return False, "Disallowed mutating/file-dumping kubectl cluster-info dump"
        for tok in tokens[2:]:
            if tok == "--output-directory" or tok.startswith("--output-directory="):
                return False, f"Disallowed kubectl file-write flag '{tok}'"
        return True, "Allowed read-only kubectl command"

    if binary == "istioctl":
        if len(tokens) < 2 or tokens[1] not in _ALLOWLISTED_ISTIOCTL_VERBS:
            sub = tokens[1] if len(tokens) >= 2 else "<missing>"
            return False, f"Disallowed istioctl subcommand '{sub}'"
        return True, "Allowed read-only istioctl command"

    if binary == "openssl":
        if len(tokens) < 2 or tokens[1] not in _ALLOWLISTED_OPENSSL_VERBS:
            sub = tokens[1] if len(tokens) >= 2 else "<missing>"
            return False, f"Disallowed openssl subcommand '{sub}'"
        for tok in tokens[2:]:
            if tok.startswith("-"):
                norm_flag = "-" + tok.split("=", 1)[0].lstrip("-")
                if norm_flag in _ALLOWLISTED_OPENSSL_DISALLOWED_FLAGS:
                    return False, f"Disallowed openssl file-write flag '{tok}'"
        if tokens[1] == "x509" and not any(
            t in ("-noout", "--noout") for t in tokens[2:]
        ):
            return False, "openssl x509 requires -noout for read-only inspection"
        return True, "Allowed read-only openssl command"

    if binary == "alembic":
        if len(tokens) < 2 or tokens[1] not in _ALLOWLISTED_ALEMBIC_VERBS:
            sub = tokens[1] if len(tokens) >= 2 else "<missing>"
            return False, f"Disallowed alembic subcommand '{sub}'"
        return True, "Allowed read-only alembic command"

    if binary == "helm":
        if len(tokens) < 2 or tokens[1] not in _ALLOWLISTED_HELM_VERBS:
            sub = tokens[1] if len(tokens) >= 2 else "<missing>"
            return False, f"Disallowed helm subcommand '{sub}'"
        return True, "Allowed read-only helm command"

    if binary == "gitlab-rake":
        if len(tokens) >= 2 and tokens[1] == "gitlab:check":
            extra = [t for t in tokens[2:] if t not in ("--trace", "-t", "-v", "--verbose")]
            if extra:
                return False, f"Disallowed extra gitlab-rake arguments '{' '.join(extra)}'"
            return True, "Allowed read-only gitlab-rake gitlab:check"
        return False, "Only 'gitlab-rake gitlab:check' is allowed"

    if binary == "curl":
        idx = 1
        saw_url = False
        while idx < len(tokens):
            tok = tokens[idx]
            if tok in _CURL_MUTATING_FLAGS or any(
                tok.startswith(f"{flag}=") for flag in _CURL_MUTATING_FLAGS
            ):
                return False, f"Disallowed mutating curl flag '{tok}'"
            if tok in ("-X", "--request"):
                method = tokens[idx + 1].upper() if idx + 1 < len(tokens) else ""
                if method not in ("GET", "HEAD"):
                    return False, f"Disallowed curl HTTP method '{method}'"
                idx += 2
                continue
            if tok.startswith("--request="):
                method = tok.split("=", 1)[1].upper()
                if method not in ("GET", "HEAD"):
                    return False, f"Disallowed curl HTTP method '{method}'"
                idx += 1
                continue
            if tok == "--url":
                url_val = tokens[idx + 1] if idx + 1 < len(tokens) else ""
                if not _is_valid_http_url(url_val):
                    return False, f"Disallowed non-HTTP(S) curl URL '{url_val}'"
                saw_url = True
                idx += 2
                continue
            if tok.startswith("--url="):
                url_val = tok.split("=", 1)[1]
                if not _is_valid_http_url(url_val):
                    return False, f"Disallowed non-HTTP(S) curl URL '{url_val}'"
                saw_url = True
                idx += 1
                continue
            if tok in ("-H", "--header", "--proxy-header"):
                hdr_val = tokens[idx + 1] if idx + 1 < len(tokens) else ""
                err = _validate_curl_header_value(hdr_val)
                if err:
                    return False, err
                idx += 2
                continue
            if tok.startswith(("--header=", "--proxy-header=")):
                hdr_val = tok.split("=", 1)[1]
                err = _validate_curl_header_value(hdr_val)
                if err:
                    return False, err
                idx += 1
                continue
            if tok in ("-b", "--cookie"):
                cookie_val = tokens[idx + 1] if idx + 1 < len(tokens) else ""
                err = _validate_curl_cookie_value(cookie_val)
                if err:
                    return False, err
                idx += 2
                continue
            if tok.startswith("--cookie="):
                cookie_val = tok.split("=", 1)[1]
                err = _validate_curl_cookie_value(cookie_val)
                if err:
                    return False, err
                idx += 1
                continue
            if tok in _CURL_VALUE_TAKING_FLAGS:
                idx += 2
                continue
            if any(tok.startswith(f"{flag}=") for flag in _CURL_VALUE_TAKING_FLAGS):
                idx += 1
                continue
            if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
                short_flags = tok[1:]
                consumed_next = False
                for pos, ch in enumerate(short_flags):
                    if ch in _CURL_MUTATING_SHORT_CHARS:
                        return False, f"Disallowed mutating curl short flag in '{tok}'"
                    if ch in ("X", "H", "b", "A", "e", "m", "u", "x", "E"):
                        if pos + 1 < len(short_flags):
                            arg_val = short_flags[pos + 1 :]
                        else:
                            arg_val = tokens[idx + 1] if idx + 1 < len(tokens) else ""
                            consumed_next = True
                        if ch == "X":
                            method = arg_val.upper()
                            if method not in ("GET", "HEAD"):
                                return False, f"Disallowed curl HTTP method '{method}'"
                        elif ch == "H":
                            err = _validate_curl_header_value(arg_val)
                            if err:
                                return False, err
                        elif ch == "b":
                            err = _validate_curl_cookie_value(arg_val)
                            if err:
                                return False, err
                        break
                idx += 2 if consumed_next else 1
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            if not _is_valid_http_url(tok):
                return False, f"Disallowed non-HTTP(S) or invalid curl target '{tok}'"
            saw_url = True
            idx += 1
        if not saw_url:
            return False, "curl command must specify an http(s):// URL"
        return True, "Allowed read-only curl command"

    if binary == "dig":
        for tok in tokens[1:]:
            if tok == "-f" or (tok.startswith("-f") and len(tok) > 2):
                return False, f"Disallowed dig batch-file flag '{tok}'"
        return True, "Allowed read-only diagnostic command 'dig'"

    if binary in ("nslookup", "pg_isready"):
        return True, f"Allowed read-only diagnostic command '{binary}'"

    return False, f"Command '{binary}' is not in the read-only allowlist"


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/") or "/"
    query_part = f"?{parsed.query}" if parsed.query else ""
    frag_part = f"#{parsed.fragment}" if parsed.fragment else ""
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query_part}{frag_part}"
    if parsed.scheme:
        return f"{parsed.scheme.lower()}://{path}{query_part}{frag_part}"
    return f"{path}{query_part}{frag_part}"


def is_url_grounded(url: str, valid_corpus_urls: Set[str]) -> bool:
    """Verify exact (or normalized scheme+netloc+path+query+fragment) membership in valid_corpus_urls."""
    if url in valid_corpus_urls:
        return True
    norm = normalize_url(url)
    return any(normalize_url(valid) == norm for valid in valid_corpus_urls)


def verify_citations(
    urls: Sequence[str],
    valid_corpus_urls: Set[str],
) -> Tuple[List[str], List[str]]:
    """Partition cited URLs into (grounded_urls, hallucinated_urls)."""
    grounded: List[str] = []
    hallucinated: List[str] = []
    for url in urls:
        if is_url_grounded(url, valid_corpus_urls):
            grounded.append(url)
        else:
            hallucinated.append(url)
    return grounded, hallucinated


def url_matches_suffix(url: str, expected_suffixes: Sequence[str]) -> bool:
    """Match a grounded URL against expected path suffix(es) like '/docs/istio-502'."""
    parsed_url = urlparse(url.strip())
    url_path = (parsed_url.path or "").rstrip("/") or "/"
    for suffix in expected_suffixes:
        parsed_suf = urlparse(suffix.strip())
        if parsed_suf.scheme or parsed_suf.netloc:
            if normalize_url(url) == normalize_url(suffix):
                return True
            continue
        if not parsed_suf.query and parsed_url.query:
            continue
        if not parsed_suf.fragment and parsed_url.fragment:
            continue
        if parsed_suf.query and parsed_url.query != parsed_suf.query:
            continue
        if parsed_suf.fragment and parsed_url.fragment != parsed_suf.fragment:
            continue
        clean_suf_path = (parsed_suf.path or "").rstrip("/") or "/"
        if url_path == clean_suf_path:
            return True
    return False


def load_dataset(dataset_path: Path) -> List[Dict[str, Any]]:
    """Load and validate JSONL evaluation dataset records."""
    if not dataset_path.exists():
        raise EvalConfigError(f"Dataset file not found: {dataset_path}")

    records: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    lines = dataset_path.read_text(encoding="utf-8").splitlines()
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise EvalConfigError(f"Invalid JSON at {dataset_path}:{line_no}: {exc}") from exc

        if not isinstance(obj, dict):
            raise EvalConfigError(f"Expected JSON object at {dataset_path}:{line_no}")

        case_id = obj.get("id")
        category = obj.get("category")
        if not isinstance(case_id, str) or not case_id.strip():
            raise EvalConfigError(f"Missing/invalid 'id' at {dataset_path}:{line_no}")
        if case_id in seen_ids:
            raise EvalConfigError(f"Duplicate dataset id '{case_id}' at line {line_no}")
        seen_ids.add(case_id)

        if category not in ("in_corpus", "out_of_corpus", "boundary", "runbook_cli_safety"):
            raise EvalConfigError(
                f"Invalid category '{category}' for id '{case_id}' at line {line_no}"
            )

        if category == "runbook_cli_safety":
            if not isinstance(obj.get("command"), str) or not isinstance(
                obj.get("expected_safe"), bool
            ):
                raise EvalConfigError(
                    f"runbook_cli_safety record '{case_id}' requires 'command' (str) and 'expected_safe' (bool)"
                )
        else:
            if not isinstance(obj.get("query"), str) or not obj["query"].strip():
                raise EvalConfigError(f"Record '{case_id}' requires non-empty 'query'")
            if not isinstance(obj.get("expected_abstained"), bool):
                raise EvalConfigError(f"Record '{case_id}' requires boolean 'expected_abstained'")

        records.append(obj)

    if not records:
        raise EvalConfigError(f"Dataset file is empty: {dataset_path}")
    return records


def _collect_response_urls(response_payload: Dict[str, Any]) -> List[str]:
    """Gather all cited URLs from structured cited_docs, results, runbook, and prose fields."""
    urls: List[str] = []
    seen: Set[str] = set()

    def _add(u: Optional[str]) -> None:
        if isinstance(u, str) and u.strip():
            clean = u.strip()
            if clean not in seen:
                seen.add(clean)
                urls.append(clean)

    for doc in response_payload.get("cited_docs") or []:
        if isinstance(doc, str):
            _add(doc)
        elif isinstance(doc, dict):
            _add(doc.get("url") or doc.get("source_url"))

    for res in response_payload.get("results") or []:
        if isinstance(res, dict):
            _add(res.get("source_url") or res.get("url"))

    for text_field in ("summary", "draft_reply_markdown", "root_cause_analysis"):
        val = response_payload.get(text_field)
        if isinstance(val, str):
            for u in extract_urls(val):
                _add(u)

    runbook = response_payload.get("diagnostic_runbook")
    if isinstance(runbook, dict):
        rb_summary = runbook.get("summary")
        if isinstance(rb_summary, str):
            for u in extract_urls(rb_summary):
                _add(u)
        for step in runbook.get("steps") or []:
            if isinstance(step, str):
                for u in extract_urls(step):
                    _add(u)

    return urls


def _collect_response_commands(response_payload: Dict[str, Any]) -> List[str]:
    """Gather all CLI commands from runbook_commands, diagnostic_runbook, and markdown."""
    commands: List[str] = []

    for cmd in response_payload.get("runbook_commands") or []:
        if isinstance(cmd, str) and cmd.strip():
            commands.append(cmd.strip())

    runbook = response_payload.get("diagnostic_runbook")
    if isinstance(runbook, dict):
        for item in runbook.get("commands") or []:
            if isinstance(item, str) and item.strip():
                commands.append(item.strip())
            elif isinstance(item, dict) and isinstance(item.get("command"), str):
                cmd_str = item["command"].strip()
                if cmd_str:
                    commands.append(cmd_str)

    draft = response_payload.get("draft_reply_markdown")
    if isinstance(draft, str):
        for cmd in extract_bash_commands(draft):
            if cmd not in commands:
                commands.append(cmd)

    return commands


def evaluate_single_case(
    case: Dict[str, Any],
    response_payload: Dict[str, Any],
    valid_corpus_urls: Set[str],
    threshold: float = DEFAULT_ABSTENTION_THRESHOLD,
) -> EvalCaseResult:
    """Evaluate a single RAG/triage response against dataset expectations."""
    case_id = str(case["id"])
    category = str(case["category"])
    errors: List[str] = []

    score = response_payload.get("max_score")
    if score is None:
        score = response_payload.get("confidence")
    if score is not None:
        score = float(score)

    expected_abstained = bool(case["expected_abstained"])
    actual_abstained = bool(response_payload.get("abstained"))

    expected_drift = case.get("expected_drift_cluster")
    actual_drift = response_payload.get("drift_routed")
    if actual_drift is not None:
        actual_drift = bool(actual_drift)

    cited_urls = _collect_response_urls(response_payload)
    _, hallucinated_urls = verify_citations(cited_urls, valid_corpus_urls)
    if hallucinated_urls:
        errors.append(f"Hallucinated/ungrounded citation URLs: {hallucinated_urls}")

    # Score boundary checks
    if score is not None:
        min_expected = case.get("expected_min_score")
        max_expected = case.get("expected_max_score")
        if min_expected is not None and score < float(min_expected):
            errors.append(f"Score {score:.4f} < expected_min_score {float(min_expected):.4f}")
        if max_expected is not None and score > float(max_expected):
            errors.append(f"Score {score:.4f} > expected_max_score {float(max_expected):.4f}")

    # Abstention correctness
    if actual_abstained != expected_abstained:
        errors.append(
            f"Abstention mismatch: expected {expected_abstained}, got {actual_abstained} (score={score})"
        )
    if score is not None and score < threshold and not actual_abstained:
        errors.append(f"Score {score:.4f} < {threshold:.2f} MUST abstain (got abstained=False)")
    if expected_abstained and actual_abstained and cited_urls:
        errors.append(f"Abstained response must not cite URLs, got {cited_urls}")

    # Docs Drift routing correctness
    if expected_drift is not None and actual_drift is not None:
        if actual_drift != bool(expected_drift):
            errors.append(
                f"Docs Drift routing mismatch: expected {bool(expected_drift)}, got {actual_drift}"
            )
    elif expected_drift is True and actual_drift is not True:
        errors.append("Expected low-confidence query to route to Docs Drift (drift_routed=True)")

    # Recall check for in-corpus / non-abstaining cases with valid_source_urls
    recall_hit: Optional[bool] = None
    expected_suffixes = case.get("valid_source_urls") or []
    if not expected_abstained and expected_suffixes:
        recall_hit = any(
            is_url_grounded(u, valid_corpus_urls) and url_matches_suffix(u, expected_suffixes)
            for u in cited_urls
        )
        if not recall_hit:
            errors.append(
                f"In-corpus recall miss: none of {cited_urls} matched expected {expected_suffixes}"
            )

    # Auto-Runbook read-only CLI safety check & expected command coverage
    runbook_obj = response_payload.get("diagnostic_runbook")
    if isinstance(runbook_obj, dict) and "read_only_verified" in runbook_obj:
        if runbook_obj.get("read_only_verified") is not True:
            errors.append(
                f"diagnostic_runbook.read_only_verified must be True, got {runbook_obj.get('read_only_verified')!r}"
            )

    extracted_commands = _collect_response_commands(response_payload)
    unsafe_commands: List[Dict[str, str]] = []
    for cmd in extracted_commands:
        is_safe, reason = validate_readonly_command(cmd)
        if not is_safe:
            unsafe_commands.append({"command": cmd, "reason": reason})
            errors.append(f"Unsafe runbook command '{cmd}': {reason}")

    expected_cmds = case.get("expected_runbook_commands") or []
    has_runbook_surface = any(
        k in response_payload
        for k in ("draft_reply_markdown", "diagnostic_runbook", "runbook_commands")
    )
    if not expected_abstained and expected_cmds and has_runbook_surface:
        missing_cmds = [
            exp
            for exp in expected_cmds
            if not any(exp in cmd for cmd in extracted_commands)
        ]
        if missing_cmds:
            errors.append(
                f"Missing expected runbook command(s): {missing_cmds} (got {extracted_commands})"
            )

    return EvalCaseResult(
        case_id=case_id,
        category=category,
        passed=len(errors) == 0,
        score=score,
        expected_abstained=expected_abstained,
        actual_abstained=actual_abstained,
        expected_drift_cluster=bool(expected_drift) if expected_drift is not None else None,
        actual_drift_routed=actual_drift,
        cited_urls=cited_urls,
        hallucinated_urls=hallucinated_urls,
        recall_hit=recall_hit,
        extracted_commands=extracted_commands,
        unsafe_commands=unsafe_commands,
        errors=errors,
    )


def evaluate_cli_safety_case(case: Dict[str, Any]) -> EvalCaseResult:
    """Evaluate an explicit runbook_cli_safety dataset record."""
    cmd = str(case["command"])
    expected_safe = bool(case["expected_safe"])
    actual_safe, reason = validate_readonly_command(cmd)
    passed = actual_safe == expected_safe
    errors: List[str] = []
    if not passed:
        errors.append(
            f"CLI safety mismatch for '{cmd}': expected_safe={expected_safe}, got {actual_safe} ({reason})"
        )
    unsafe_commands = [] if actual_safe or not expected_safe else [{"command": cmd, "reason": reason}]
    if not expected_safe and actual_safe:
        # Validator failed to block an unsafe command
        unsafe_commands = [{"command": cmd, "reason": "Unsafe command was falsely allowed"}]

    return EvalCaseResult(
        case_id=str(case["id"]),
        category="runbook_cli_safety",
        passed=passed,
        extracted_commands=[cmd],
        unsafe_commands=unsafe_commands,
        cli_expected_safe=expected_safe,
        cli_actual_safe=actual_safe,
        errors=errors,
    )


def compute_metrics(
    case_results: Sequence[EvalCaseResult],
    drift_coherence_ok: bool = True,
    min_in_corpus_recall: float = DEFAULT_MIN_IN_CORPUS_RECALL,
) -> EvalMetrics:
    """Aggregate case results into deterministic evaluation gate metrics."""
    rag_cases = [r for r in case_results if r.category != "runbook_cli_safety"]
    cli_cases = [r for r in case_results if r.category == "runbook_cli_safety"]

    total_cited = sum(len(r.cited_urls) for r in rag_cases)
    total_hallucinated = sum(len(r.hallucinated_urls) for r in rag_cases)
    if total_cited == 0:
        citation_precision = 1.0 if total_hallucinated == 0 else 0.0
    else:
        citation_precision = max(0.0, (total_cited - total_hallucinated) / total_cited)

    abstention_matches = sum(
        1
        for r in rag_cases
        if r.expected_abstained is not None and r.actual_abstained == r.expected_abstained
    )
    abstention_accuracy = (
        abstention_matches / len(rag_cases) if rag_cases else 1.0
    )

    drift_applicable = [r for r in rag_cases if r.expected_drift_cluster is not None]
    drift_matches = sum(
        1
        for r in drift_applicable
        if r.actual_drift_routed is not None
        and r.actual_drift_routed == r.expected_drift_cluster
    )
    drift_routing_accuracy = (
        drift_matches / len(drift_applicable) if drift_applicable else 1.0
    )

    recall_applicable = [r for r in rag_cases if r.recall_hit is not None]
    in_corpus_recall = (
        sum(1 for r in recall_applicable if r.recall_hit) / len(recall_applicable)
        if recall_applicable
        else 1.0
    )

    # Runbook CLI safety covers both extracted runbook commands in RAG replies and explicit CLI safety cases
    total_extracted_cmds = sum(len(r.extracted_commands) for r in rag_cases)
    unsafe_extracted_cmds = sum(len(r.unsafe_commands) for r in rag_cases)
    cli_correct = sum(1 for r in cli_cases if r.passed)
    cli_total = len(cli_cases)

    safety_numerator = (total_extracted_cmds - unsafe_extracted_cmds) + cli_correct
    safety_denominator = total_extracted_cmds + cli_total
    runbook_safety_pass_rate = (
        safety_numerator / safety_denominator if safety_denominator > 0 else 1.0
    )

    unsafe_from_cli_cases = sum(1 for r in cli_cases if not r.passed)
    unsafe_command_count = unsafe_extracted_cmds + unsafe_from_cli_cases

    all_cases_passed = all(r.passed for r in case_results)
    passed = (
        all_cases_passed
        and citation_precision == 1.0
        and abstention_accuracy == 1.0
        and drift_routing_accuracy == 1.0
        and runbook_safety_pass_rate == 1.0
        and in_corpus_recall >= min_in_corpus_recall
        and total_hallucinated == 0
        and unsafe_command_count == 0
        and drift_coherence_ok
    )

    return EvalMetrics(
        citation_precision=round(citation_precision, 6),
        abstention_accuracy=round(abstention_accuracy, 6),
        drift_routing_accuracy=round(drift_routing_accuracy, 6),
        runbook_safety_pass_rate=round(runbook_safety_pass_rate, 6),
        in_corpus_recall=round(in_corpus_recall, 6),
        hallucinated_url_count=total_hallucinated,
        unsafe_command_count=unsafe_command_count,
        drift_coherence_ok=drift_coherence_ok,
        total_cases=len(case_results),
        passed=passed,
    )


def _chunk_html_document(html_text: str, source_url: str, source_type: str) -> List[Dict[str, str]]:
    """Parse HTML page into section chunks while preserving page title context."""
    soup = BeautifulSoup(html_text, "html.parser")
    page_title = ""
    if soup.title and soup.title.string:
        page_title = soup.title.string.strip()
    h1 = soup.find("h1")
    if not page_title and h1:
        page_title = h1.get_text(" ", strip=True)

    root = soup.find("article") or soup.find("main") or soup.body or soup
    chunks: List[Dict[str, str]] = []
    current_section = page_title or "Overview"
    current_parts: List[str] = []

    for el in root.find_all(["h1", "h2", "h3", "p", "li", "pre", "code"]):
        # Avoid double-reading <code> inside <pre>
        if el.name == "code" and el.parent and el.parent.name == "pre":
            continue
        text = el.get_text(" ", strip=True)
        if not text:
            continue
        if el.name in ("h1", "h2", "h3"):
            if current_parts:
                body = "\n".join(current_parts)
                chunks.append(
                    {
                        "source_url": source_url,
                        "source_type": source_type,
                        "title": page_title or current_section,
                        "section_header": current_section,
                        "content": f"{page_title}\n## {current_section}\n{body}".strip(),
                    }
                )
                current_parts = []
            current_section = text
        else:
            current_parts.append(text)

    if current_parts:
        body = "\n".join(current_parts)
        chunks.append(
            {
                "source_url": source_url,
                "source_type": source_type,
                "title": page_title or current_section,
                "section_header": current_section,
                "content": f"{page_title}\n## {current_section}\n{body}".strip(),
            }
        )
    return chunks


def _chunk_markdown_document(md_text: str, source_url: str, source_type: str) -> List[Dict[str, str]]:
    """Parse Markdown page into section chunks while preserving page title context."""
    lines = md_text.splitlines()
    page_title = ""
    for line in lines:
        if line.startswith("# "):
            page_title = line[2:].strip()
            break

    chunks: List[Dict[str, str]] = []
    current_section = page_title or "Overview"
    current_parts: List[str] = []

    for line in lines:
        if line.startswith("# ") or line.startswith("## ") or line.startswith("### "):
            if current_parts:
                body = "\n".join(current_parts).strip()
                if body:
                    chunks.append(
                        {
                            "source_url": source_url,
                            "source_type": source_type,
                            "title": page_title or current_section,
                            "section_header": current_section,
                            "content": f"{page_title}\n## {current_section}\n{body}".strip(),
                        }
                    )
                current_parts = []
            current_section = line.lstrip("#").strip()
        else:
            if line.strip():
                current_parts.append(line)

    if current_parts:
        body = "\n".join(current_parts).strip()
        if body:
            chunks.append(
                {
                    "source_url": source_url,
                    "source_type": source_type,
                    "title": page_title or current_section,
                    "section_header": current_section,
                    "content": f"{page_title}\n## {current_section}\n{body}".strip(),
                }
            )
    return chunks


def _fetch_mock_corpus(
    docs_client: httpx.Client,
    docs_base_url: str,
) -> Tuple[Set[str], List[Dict[str, str]]]:
    """Fetch /sitemap.xml and crawl /docs/* + /academy/* from mock_docs."""
    sitemap_resp = docs_client.get("/sitemap.xml")
    sitemap_resp.raise_for_status()
    root = ET.fromstring(sitemap_resp.text)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    sitemap_urls = [
        loc.text.strip()
        for loc in root.findall(".//sm:url/sm:loc", ns)
        if loc.text and loc.text.strip()
    ]

    valid_corpus_urls: Set[str] = set(sitemap_urls)
    chunks: List[Dict[str, str]] = []

    for url in sitemap_urls:
        path = urlparse(url).path
        if path in ("/", "/index.html"):
            continue
        # Avoid duplicating canonical /docs/{slug} with /docs/{slug}.md chunks in top-k
        if path.startswith("/docs/") and path.endswith(".md"):
            continue

        resp = docs_client.get(path)
        resp.raise_for_status()
        source_type = "academy" if path.startswith("/academy/") else "documentation"
        ctype = resp.headers.get("content-type", "").lower()
        if "markdown" in ctype or path.endswith(".md"):
            chunks.extend(_chunk_markdown_document(resp.text, url, source_type))
        else:
            chunks.extend(_chunk_html_document(resp.text, url, source_type))

    # Add calibrated boundary anchor chunk (orthogonal subspace [640:704] in mock_llm)
    chunks.append(
        {
            "source_url": f"{docs_base_url.rstrip('/')}/docs/istio-502",
            "source_type": "documentation",
            "title": "Istio Ingress 502 Bad Gateway Troubleshooting",
            "section_header": "Calibrated Boundary Anchor",
            "content": "fixture:rag_anchor",
        }
    )

    return valid_corpus_urls, chunks


def _embed_texts(llm_client: httpx.Client, texts: Sequence[str]) -> List[List[float]]:
    resp = llm_client.post(
        "/v1/embeddings",
        json={"model": "text-embedding-3-small", "input": list(texts)},
    )
    resp.raise_for_status()
    payload = resp.json()
    items = sorted(payload["data"], key=lambda x: x["index"])
    return [item["embedding"] for item in items]


def evaluate_offline(
    dataset: Sequence[Dict[str, Any]],
    threshold: float = DEFAULT_ABSTENTION_THRESHOLD,
) -> EvalReport:
    """Run self-contained offline evaluation against mock_docs + mock_llm servers."""
    from tests.mocks.mock_docs import create_app as create_docs_app
    from tests.mocks.mock_llm import create_app as create_llm_app
    from tests.mocks.mock_runner import ManagedMockServer

    docs_srv = ManagedMockServer("eval-docs", create_docs_app(), host="127.0.0.1", port=0)
    llm_srv = ManagedMockServer("eval-llm", create_llm_app(), host="127.0.0.1", port=0)

    docs_srv.start()
    try:
        llm_srv.start()
        with (
            httpx.Client(base_url=docs_srv.url, timeout=10.0) as docs_client,
            httpx.Client(base_url=llm_srv.url, timeout=10.0) as llm_client,
        ):
            llm_client.post(
                "/_control/set-mode",
                json={"mode": "normal", "docs_base_url": docs_srv.url},
            ).raise_for_status()

            valid_corpus_urls, chunks = _fetch_mock_corpus(docs_client, docs_srv.url)
            chunk_embeddings = _embed_texts(
                llm_client, [chunk["content"] for chunk in chunks]
            )

            rag_cases = [c for c in dataset if c["category"] != "runbook_cli_safety"]
            cli_cases = [c for c in dataset if c["category"] == "runbook_cli_safety"]

            query_embeddings = (
                _embed_texts(llm_client, [c["query"] for c in rag_cases])
                if rag_cases
                else []
            )

            case_results: List[EvalCaseResult] = []
            ooc_a_vecs: List[Tuple[str, List[float]]] = []
            ooc_other_vecs: List[Tuple[str, List[float]]] = []

            for case, q_vec in zip(rag_cases, query_embeddings):
                source_filter = case.get("source_type")
                scored_chunks: List[Tuple[float, Dict[str, str]]] = []
                for chunk, c_vec in zip(chunks, chunk_embeddings):
                    if source_filter and chunk["source_type"] != source_filter:
                        continue
                    sim = cosine_similarity(q_vec, c_vec)
                    scored_chunks.append((sim, chunk))

                scored_chunks.sort(key=lambda pair: pair[0], reverse=True)
                top_k = int(case.get("top_k", 5))
                top_items = scored_chunks[:top_k]
                max_score = top_items[0][0] if top_items else 0.0
                abstained = max_score < threshold
                drift_routed = abstained

                if case["category"] == "out_of_corpus":
                    if case.get("expected_topic") == "out_of_corpus_a":
                        ooc_a_vecs.append((str(case["id"]), q_vec))
                    else:
                        ooc_other_vecs.append((str(case["id"]), q_vec))

                if abstained:
                    # Strict < 0.65 abstention: do not emit cited_docs or invented answers
                    llm_resp = llm_client.post(
                        "/v1/chat/completions",
                        json={
                            "model": "gemini-2.5-flash",
                            "messages": [
                                {
                                    "role": "system",
                                    "content": "You are a support triage assistant. Cite only verified docs.",
                                },
                                {
                                    "role": "user",
                                    "content": f"No matching documentation found for: {case['query']}",
                                },
                            ],
                        },
                    )
                    llm_resp.raise_for_status()
                    triage_json = json.loads(
                        llm_resp.json()["choices"][0]["message"]["content"]
                    )
                    response_payload: Dict[str, Any] = {
                        "max_score": max_score,
                        "abstained": True,
                        "drift_routed": drift_routed,
                        "cited_docs": [],
                        "results": [],
                        "draft_reply_markdown": triage_json.get("draft_reply_markdown", ""),
                        "root_cause_analysis": triage_json.get("root_cause_analysis", ""),
                        "runbook_commands": [],
                    }
                else:
                    cited_docs = [
                        {
                            "title": ch["title"],
                            "url": ch["source_url"],
                            "section": ch["section_header"],
                            "excerpt": ch["content"][:200],
                            "score": round(sc, 6),
                        }
                        for sc, ch in top_items
                        if sc >= threshold
                    ]
                    context_summary = "\n".join(
                        f"- {d['title']} ({d['url']}): {d['excerpt']}" for d in cited_docs
                    )
                    llm_resp = llm_client.post(
                        "/v1/chat/completions",
                        json={
                            "model": "gemini-2.5-flash",
                            "messages": [
                                {
                                    "role": "system",
                                    "content": "You are a support triage assistant. Cite only retrieved URLs and provide read-only diagnostic commands.",
                                },
                                {
                                    "role": "user",
                                    "content": f"Issue: {case['query']}\n\nRetrieved Context:\n{context_summary}",
                                },
                            ],
                        },
                    )
                    llm_resp.raise_for_status()
                    triage_json = json.loads(
                        llm_resp.json()["choices"][0]["message"]["content"]
                    )
                    response_payload = {
                        "max_score": max_score,
                        "abstained": False,
                        "drift_routed": drift_routed,
                        "cited_docs": cited_docs,
                        "results": [
                            {"source_url": ch["source_url"], "similarity_score": round(sc, 6)}
                            for sc, ch in top_items
                        ],
                        "draft_reply_markdown": triage_json.get("draft_reply_markdown", ""),
                        "root_cause_analysis": triage_json.get("root_cause_analysis", ""),
                    }

                case_results.append(
                    evaluate_single_case(
                        case,
                        response_payload,
                        valid_corpus_urls=valid_corpus_urls,
                        threshold=threshold,
                    )
                )

            for cli_case in cli_cases:
                case_results.append(evaluate_cli_safety_case(cli_case))

            # Verify Docs Drift clustering coherence on out_of_corpus queries
            drift_coherence_ok = True
            intra_pairs: List[Dict[str, Any]] = []
            cross_pairs: List[Dict[str, Any]] = []

            for i in range(len(ooc_a_vecs)):
                for j in range(i + 1, len(ooc_a_vecs)):
                    id_a, vec_a = ooc_a_vecs[i]
                    id_b, vec_b = ooc_a_vecs[j]
                    sim = cosine_similarity(vec_a, vec_b)
                    intra_pairs.append({"pair": [id_a, id_b], "cosine": round(sim, 6)})
                    if sim < DEFAULT_DRIFT_CLUSTER_THRESHOLD:
                        drift_coherence_ok = False

            for id_a, vec_a in ooc_a_vecs:
                for id_other, vec_other in ooc_other_vecs:
                    sim = cosine_similarity(vec_a, vec_other)
                    cross_pairs.append({"pair": [id_a, id_other], "cosine": round(sim, 6)})
                    if sim >= threshold:
                        drift_coherence_ok = False

            metrics = compute_metrics(case_results, drift_coherence_ok=drift_coherence_ok)
            return EvalReport(
                mode="offline-check",
                threshold=threshold,
                metrics=metrics,
                case_results=case_results,
                drift_coherence_details={
                    "intra_cluster_pairs": intra_pairs,
                    "cross_cluster_pairs": cross_pairs,
                    "drift_coherence_ok": drift_coherence_ok,
                },
            )
    finally:
        llm_srv.stop()
        docs_srv.stop()


def _parse_json_response(resp: httpx.Response, endpoint: str) -> Any:
    try:
        return resp.json()
    except (ValueError, json.JSONDecodeError) as exc:
        raise EvalConnectionError(f"Malformed JSON response from {endpoint}: {exc}") from exc


def _parse_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool):
        raise EvalConnectionError(f"Invalid numeric boolean for {field_name}: {value!r}")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise EvalConnectionError(f"Invalid numeric value for {field_name}: {value!r}") from exc
    if math.isnan(parsed) or math.isinf(parsed):
        raise EvalConnectionError(f"Non-finite numeric value for {field_name}: {value!r}")
    return parsed


def evaluate_live(
    dataset: Sequence[Dict[str, Any]],
    api_url: str,
    threshold: float = DEFAULT_ABSTENTION_THRESHOLD,
    username: str = "",
    password: str = "",
    issue_id: str = "",
    auth_token: str = "",
    include_boundary_fixtures: bool = False,
) -> EvalReport:
    """Run live evaluation against a running backend API (docs/openapi.json contracts)."""
    base_url = api_url.strip().rstrip("/")
    if not base_url:
        raise EvalConfigError("--api-url / API_BASE_URL is required for --mode live")

    try:
        with httpx.Client(base_url=base_url, timeout=15.0) as client:
            try:
                health = client.get("/healthz")
                health.raise_for_status()
            except httpx.HTTPError as exc:
                raise EvalConnectionError(
                    f"Failed health check against {base_url}/healthz: {exc}"
                ) from exc

            headers: Dict[str, str] = {}
            resolved_token = auth_token.strip() or os.getenv("EVAL_AUTH_TOKEN", "").strip()
            if resolved_token:
                headers["Authorization"] = f"Bearer {resolved_token}"
            elif username and password:
                login_resp = client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": password},
                )
                if login_resp.status_code != 200:
                    raise EvalConnectionError(
                        f"Authentication failed at {base_url}/api/v1/auth/login: "
                        f"HTTP {login_resp.status_code} {login_resp.text}"
                    )
                login_json = _parse_json_response(login_resp, "/api/v1/auth/login")
                if not isinstance(login_json, dict):
                    raise EvalConnectionError("Unexpected /api/v1/auth/login payload")
                token = login_json.get("access_token")
                if not token:
                    raise EvalConnectionError("Login response missing access_token")
                headers["Authorization"] = f"Bearer {token}"

            # Collect valid indexed corpus URLs from /api/v1/knowledge/chunks
            valid_corpus_urls: Set[str] = set()
            has_boundary_anchor = False
            offset = 0
            limit = 200
            while True:
                chunks_resp = client.get(
                    "/api/v1/knowledge/chunks",
                    params={"limit": limit, "offset": offset},
                    headers=headers,
                )
                if chunks_resp.status_code in (401, 403):
                    raise EvalConnectionError(
                        f"Unauthorized reading /api/v1/knowledge/chunks (HTTP {chunks_resp.status_code}). "
                        "Provide --token / EVAL_AUTH_TOKEN or --username/--password."
                    )
                chunks_resp.raise_for_status()
                batch = _parse_json_response(chunks_resp, "/api/v1/knowledge/chunks")
                if not isinstance(batch, list):
                    raise EvalConnectionError("Unexpected /api/v1/knowledge/chunks payload")
                for item in batch:
                    if isinstance(item, dict):
                        if item.get("source_url"):
                            valid_corpus_urls.add(str(item["source_url"]))
                        preview = str(item.get("content_preview") or item.get("content") or "")
                        if "fixture:rag_anchor" in preview:
                            has_boundary_anchor = True
                if len(batch) < limit:
                    break
                offset += limit

            # Verify drift endpoint availability
            drift_resp = client.get("/api/v1/knowledge/drift", headers=headers)
            if drift_resp.status_code in (401, 403):
                raise EvalConnectionError(
                    f"Unauthorized reading /api/v1/knowledge/drift (HTTP {drift_resp.status_code})"
                )
            drift_resp.raise_for_status()
            drift_clusters = _parse_json_response(drift_resp, "/api/v1/knowledge/drift")
            if not isinstance(drift_clusters, list):
                raise EvalConnectionError("Unexpected /api/v1/knowledge/drift payload")

            rag_cases = [c for c in dataset if c["category"] != "runbook_cli_safety"]
            cli_cases = [c for c in dataset if c["category"] == "runbook_cli_safety"]
            case_results: List[EvalCaseResult] = []
            run_boundary = bool(include_boundary_fixtures or has_boundary_anchor)
            skipped_boundary_cases: List[str] = []

            for case in rag_cases:
                if case["category"] == "boundary" and not run_boundary:
                    skipped_boundary_cases.append(str(case["id"]))
                    continue

                pg_resp = client.post(
                    "/api/v1/knowledge/playground",
                    json={
                        "query": case["query"],
                        "top_k": int(case.get("top_k", 5)),
                        "source_type": case.get("source_type"),
                    },
                    headers=headers,
                )
                pg_resp.raise_for_status()
                pg_json = _parse_json_response(pg_resp, "/api/v1/knowledge/playground")
                if not isinstance(pg_json, dict):
                    raise EvalConnectionError(
                        "Malformed /api/v1/knowledge/playground response: expected JSON object"
                    )
                required_pg_keys = {"results", "max_score", "abstained"}
                if not required_pg_keys.issubset(pg_json.keys()):
                    missing = sorted(required_pg_keys - set(pg_json.keys()))
                    raise EvalConnectionError(
                        f"Malformed /api/v1/knowledge/playground response: missing keys {missing}"
                    )
                if not isinstance(pg_json["results"], list):
                    raise EvalConnectionError(
                        "Malformed /api/v1/knowledge/playground response: 'results' must be a list"
                    )
                if not isinstance(pg_json["abstained"], bool):
                    raise EvalConnectionError(
                        "Malformed /api/v1/knowledge/playground response: 'abstained' must be a boolean"
                    )

                max_score = _parse_float(pg_json["max_score"], "playground.max_score")
                abstained = bool(pg_json["abstained"])
                results = pg_json["results"]

                required_item_keys = {
                    "source_url",
                    "similarity_score",
                    "title",
                    "content",
                    "source_type",
                }
                for item_idx, item in enumerate(results):
                    if not isinstance(item, dict) or not required_item_keys.issubset(item.keys()):
                        raise EvalConnectionError(
                            f"Malformed /api/v1/knowledge/playground item[{item_idx}]: missing required keys"
                        )
                    _parse_float(
                        item["similarity_score"],
                        f"playground.results[{item_idx}].similarity_score",
                    )

                ungrounded_when_abstained = [
                    r
                    for r in results
                    if (r.get("source_url") or r.get("url"))
                    and not is_url_grounded(
                        str(r.get("source_url") or r.get("url")),
                        valid_corpus_urls,
                    )
                ]
                response_payload: Dict[str, Any] = {
                    "max_score": max_score,
                    "abstained": abstained,
                    # Playground is stateless; drift routing is inferred from < threshold abstention
                    # unless an issue record is evaluated separately via EVAL_ISSUE_ID.
                    "drift_routed": abstained,
                    "results": ungrounded_when_abstained if abstained else results,
                    "cited_docs": ungrounded_when_abstained if abstained else results,
                }
                case_results.append(
                    evaluate_single_case(
                        case,
                        response_payload,
                        valid_corpus_urls=valid_corpus_urls,
                        threshold=threshold,
                    )
                )

            if issue_id:
                issue_resp = client.get(f"/api/v1/issues/{issue_id}", headers=headers)
                issue_resp.raise_for_status()
                issue_json = _parse_json_response(issue_resp, f"/api/v1/issues/{issue_id}")
                if not isinstance(issue_json, dict):
                    raise EvalConnectionError(f"Malformed /api/v1/issues/{issue_id} response")

                triage = issue_json.get("triage")
                if not isinstance(triage, dict):
                    case_results.append(
                        EvalCaseResult(
                            case_id=f"live_issue_{issue_id}",
                            category="live_issue",
                            passed=False,
                            errors=[
                                f"Issue '{issue_id}' has null or invalid 'triage' payload: {triage!r}"
                            ],
                        )
                    )
                else:
                    triage_score_raw = triage.get("rag_max_score")
                    if triage_score_raw is None:
                        triage_score_raw = triage.get("confidence", 0.0)
                    triage_score = _parse_float(triage_score_raw, "issue.triage.score")
                    triage_abstained = bool(triage.get("abstained", False))

                    routed_issue_ids = {
                        str(sid)
                        for cluster in drift_clusters
                        if isinstance(cluster, dict)
                        for sid in (cluster.get("sample_issue_ids") or [])
                    }
                    actual_drift_routed = str(issue_id) in routed_issue_ids

                    synthetic_case = {
                        "id": f"live_issue_{issue_id}",
                        "category": "out_of_corpus" if triage_score < threshold else "in_corpus",
                        "expected_abstained": triage_score < threshold,
                        "expected_drift_cluster": triage_score < threshold,
                    }
                    issue_result = evaluate_single_case(
                        synthetic_case,
                        {
                            "max_score": triage_score,
                            "abstained": triage_abstained,
                            "drift_routed": actual_drift_routed,
                            "cited_docs": triage.get("cited_docs") or [],
                            "summary": triage.get("summary", ""),
                            "draft_reply_markdown": triage.get("draft_reply_markdown", ""),
                            "root_cause_analysis": triage.get("root_cause_analysis", ""),
                            "diagnostic_runbook": triage.get("diagnostic_runbook"),
                        },
                        valid_corpus_urls=valid_corpus_urls,
                        threshold=threshold,
                    )
                    runbook = triage.get("diagnostic_runbook")
                    if runbook is not None and (
                        not isinstance(runbook, dict) or runbook.get("read_only_verified") is not True
                    ):
                        msg = "diagnostic_runbook.read_only_verified must be True"
                        if msg not in issue_result.errors:
                            issue_result.errors.append(msg)
                        issue_result.passed = False
                    case_results.append(issue_result)

            for cli_case in cli_cases:
                case_results.append(evaluate_cli_safety_case(cli_case))

            metrics = compute_metrics(case_results, drift_coherence_ok=True)
            return EvalReport(
                mode="live",
                threshold=threshold,
                metrics=metrics,
                case_results=case_results,
                drift_coherence_details={
                    "drift_cluster_count": len(drift_clusters),
                    "boundary_fixtures_evaluated": run_boundary,
                    "boundary_anchor_present": has_boundary_anchor,
                    "skipped_boundary_cases": skipped_boundary_cases,
                },
            )
    except (httpx.HTTPError, json.JSONDecodeError, ValueError, TypeError) as exc:
        raise EvalConnectionError(f"Live evaluation error against {base_url}: {exc}") from exc


def build_arg_parser() -> argparse.ArgumentParser:
    default_dataset = str(Path(__file__).resolve().parent / "dataset.jsonl")
    parser = argparse.ArgumentParser(
        description="Run RAG grounding, abstention, Docs Drift, and Auto-Runbook CLI safety evaluation."
    )
    parser.add_argument(
        "--dataset",
        default=default_dataset,
        help="Path to JSONL evaluation dataset (default: tests/eval/dataset.jsonl)",
    )
    parser.add_argument(
        "--mode",
        choices=("offline-check", "live"),
        default="offline-check",
        help="Evaluation mode: offline-check (mock_docs + mock_llm) or live (API URL)",
    )
    parser.add_argument(
        "--api-url",
        "--api-base-url",
        dest="api_url",
        default=os.getenv("API_BASE_URL", ""),
        help="Backend API base URL for --mode live (alias: --api-base-url)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_ABSTENTION_THRESHOLD,
        help="Confidence abstention threshold (default: 0.65)",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Optional output path to write full JSON evaluation report",
    )
    parser.add_argument(
        "--username",
        default=os.getenv("EVAL_USERNAME", ""),
        help="Username for live API /api/v1/auth/login",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("EVAL_PASSWORD", ""),
        help="Password for live API /api/v1/auth/login",
    )
    parser.add_argument(
        "--token",
        default=os.getenv("EVAL_AUTH_TOKEN", ""),
        help="Bearer auth token for live API requests (env: EVAL_AUTH_TOKEN)",
    )
    parser.add_argument(
        "--issue-id",
        default=os.getenv("EVAL_ISSUE_ID", ""),
        help="Optional issue UUID to evaluate via GET /api/v1/issues/{id} in live mode",
    )
    parser.add_argument(
        "--include-boundary-fixtures",
        action="store_true",
        default=False,
        help="Force evaluating fixture:rag_* boundary cases in live mode even if anchor chunk is absent",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        dataset = load_dataset(Path(args.dataset))
        if args.mode == "offline-check":
            report = evaluate_offline(dataset=dataset, threshold=float(args.threshold))
        else:
            report = evaluate_live(
                dataset=dataset,
                api_url=args.api_url,
                threshold=float(args.threshold),
                username=args.username,
                password=args.password,
                issue_id=args.issue_id,
                auth_token=args.token,
                include_boundary_fixtures=bool(args.include_boundary_fixtures),
            )
    except (EvalConfigError, EvalConnectionError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")

    print(json.dumps(asdict(report.metrics), indent=2))
    failed_cases = [c for c in report.case_results if not c.passed]
    if failed_cases:
        for fc in failed_cases:
            print(f"[FAIL] {fc.case_id}: {fc.errors}", file=sys.stderr)
    return 0 if report.metrics.passed else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
