from pathlib import Path

import pytest
from click.testing import CliRunner

from src.cli.main import cli
from src.invoice.mail_audit import audit_mail, build_audit_script


def test_audit_script_traces_recipient_and_access() -> None:
    script = build_audit_script(
        sender="mark@bizkite.net",
        recipient="test@bizkite.net",
        organization="BizKite.onmicrosoft.com",
        token_file=r"C:\Temp\token.txt",
        days=3,
        subject="Invoice TEST",
    )
    assert "Get-Recipient -Identity 'test@bizkite.net'" in script
    assert "Get-MessageTraceV2 -SenderAddress 'mark@bizkite.net'" in script
    assert "-RecipientAddress 'test@bizkite.net'" in script
    assert "-Subject 'Invoice TEST'" in script
    assert "Get-MailboxPermission -Identity 'test@bizkite.net'" in script
    assert "AddDays(-3)" in script
    assert "secret-value" not in script


def test_audit_script_escapes_quotes() -> None:
    script = build_audit_script(
        sender="o'reilly@bizkite.net",
        recipient="test@bizkite.net",
        organization="BizKite.onmicrosoft.com",
        token_file=r"C:\Temp\token.txt",
        days=1,
        subject=None,
    )
    assert "'o''reilly@bizkite.net'" in script
    assert "-Subject" not in script


def test_audit_mail_removes_the_token_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token_file = tmp_path / "token.txt"
    monkeypatch.setattr("src.invoice.mail_audit._initial_domain", lambda: "BizKite.onmicrosoft.com")
    monkeypatch.setattr("src.invoice.mail_audit._access_token", lambda: "super-secret-token")
    monkeypatch.setattr(
        "src.invoice.mail_audit._token_paths",
        lambda: (r"C:\Temp\token.txt", token_file),
    )
    seen: dict[str, str] = {}

    def run(script: str) -> str:
        seen["script"] = script
        assert token_file.read_text(encoding="utf-8") == "super-secret-token"
        return "Status           : Delivered\n"

    monkeypatch.setattr("src.invoice.mail_audit._run_powershell", run)
    report = audit_mail(sender="mark@bizkite.net", recipient="test@bizkite.net")
    assert "Delivered" in report
    assert "super-secret-token" not in seen["script"]
    assert not token_file.exists()


def test_mail_audit_command_uses_the_invoice_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_audit(**kwargs: object) -> str:
        captured.update(kwargs)
        return "Status           : Delivered\n"

    monkeypatch.setattr("src.invoice.mail_audit.audit_mail", fake_audit)
    result = CliRunner().invoke(cli, ["mail-audit", "--days", "2", "--subject", "Invoice TEST"])
    assert result.exit_code == 0
    assert "Delivered" in result.output
    assert captured == {
        "sender": "mark@bizkite.net",
        "recipient": "test@bizkite.net",
        "days": 2,
        "subject": "Invoice TEST",
    }
