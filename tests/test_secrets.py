import subprocess

import pytest

from src.invoice.secrets import read_op, resolve_secret
from src.invoice.settings import INVOICE_SMTP_OTP, INVOICE_SMTP_PASSWORD


def test_resolve_secret_leaves_literals_alone() -> None:
    assert resolve_secret("mailbox-secret") == "mailbox-secret"


def test_read_op_returns_one_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="s3cret-value\r\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    assert read_op("op://Private/item/password") == ["s3cret-value"]


def test_read_op_reads_two_refs_in_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="pw\notp\n", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    assert read_op(
        "op://Private/item/password",
        "op://Private/item/one-time password",
    ) == ["pw", "otp"]
    assert seen[0][-2:] == [
        "op://Private/item/password",
        "op://Private/item/one-time password",
    ]


def test_read_op_failure_does_not_include_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=[],
            returncode=1,
            stdout="should-not-leak",
            stderr="not signed in",
        )

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="not signed in") as exc:
        read_op("op://Private/item/password")
    assert "should-not-leak" not in str(exc.value)


def test_bizkite_mailbox_refs_are_the_1password_item() -> None:
    assert INVOICE_SMTP_PASSWORD == "op://Private/uztd22iayl55ykmsctxn7dkzyq/password"
    assert INVOICE_SMTP_OTP == "op://Private/uztd22iayl55ykmsctxn7dkzyq/one-time password"
