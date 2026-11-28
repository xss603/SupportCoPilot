"""Read-only runbook validator + profile routing tests (RHEL / base-OS diagnostics)."""

from app.rag.runbook_generator import DiagnosticGenerator, validate_read_only_command


def test_rhel_readonly_commands_are_accepted() -> None:
    for command in (
        "uname -r",
        "uname -a",
        "cat /proc/cmdline",
        "cat /etc/os-release",
        "dnf history list",
        "dnf repolist",
        "systemctl list-units --state=failed",
        "journalctl -b -p err --no-pager",
        "subscription-manager status",
        "rpm -qa --last",
    ):
        assert validate_read_only_command(command), command


def test_rhel_mutating_or_unsafe_commands_are_rejected() -> None:
    for command in (
        "cat /etc/passwd",
        "cat /proc/cmdline; rm -rf /",
        "dnf install httpd",
        "dnf -y upgrade",
        "systemctl restart sshd",
        "rpm -e kernel",
        "subscription-manager register --username u --password p",
        "journalctl --vacuum-time=1d",
        "journalctl --rotate",
        "echo hi > /etc/motd",
    ):
        assert not validate_read_only_command(command), command


class _FakeIssue:
    iid = 42
    title = "RHEL 10.3 upgrade fails after kernel parameter removal"
    description = "Unknown kernel parameter reported at boot after the dnf upgrade."


def test_rhel_issue_routes_to_rhel_profile() -> None:
    runbook = DiagnosticGenerator().generate(_FakeIssue())
    assert runbook is not None
    assert runbook["read_only_verified"] is True
    commands = [item["command"] for item in runbook["commands"]]
    assert any(cmd.startswith("uname") for cmd in commands)
    assert "cat /proc/cmdline" in commands
    assert not any("kubectl" in cmd for cmd in commands)
    for command in commands:
        assert validate_read_only_command(command), command
