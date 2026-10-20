"""Trace an invoice message in Exchange Online.

Requires the Azure CLI signed in to the BizKite tenant, and the
ExchangeOnlineManagement module in Windows PowerShell or pwsh.
The access token is written to a temp file for PowerShell and then removed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_EXO_RESOURCE = "https://outlook.office365.com"


def audit_mail(
    *,
    sender: str,
    recipient: str,
    days: int = 3,
    subject: str | None = None,
    organization: str | None = None,
) -> str:
    """Return the recipient, message trace, and mailbox access report."""
    if days < 1 or days > 10:
        raise ValueError("days must be from 1 to 10")
    org = organization or _initial_domain()
    windows_path, local_path = _token_paths()
    local_path.write_text(_access_token(), encoding="utf-8")
    os.chmod(local_path, 0o600)
    script = build_audit_script(
        sender=sender,
        recipient=recipient,
        organization=org,
        token_file=windows_path,
        days=days,
        subject=subject,
    )
    try:
        return _run_powershell(script)
    finally:
        local_path.unlink(missing_ok=True)


def build_audit_script(
    *,
    sender: str,
    recipient: str,
    organization: str,
    token_file: str,
    days: int,
    subject: str | None,
) -> str:
    """PowerShell that traces one sender and recipient. The token stays in the file."""
    subject_arg = ""
    if subject:
        subject_arg = f" -Subject {_ps_quote(subject)}"
    return f"""
$ErrorActionPreference = 'Stop'
Import-Module ExchangeOnlineManagement
$token = (Get-Content -Raw {_ps_quote(token_file)}).Trim()
Remove-Item {_ps_quote(token_file)} -Force
Connect-ExchangeOnline -AccessToken $token -Organization {_ps_quote(organization)} -ShowBanner:$false
try {{
  Write-Output '---RECIPIENT---'
  Get-Recipient -Identity {_ps_quote(recipient)} |
    Format-List DisplayName,PrimarySmtpAddress,RecipientType,RecipientTypeDetails
  Write-Output '---TRACE---'
  Get-MessageTraceV2 -SenderAddress {_ps_quote(sender)} -RecipientAddress {_ps_quote(recipient)}{subject_arg} `
    -StartDate (Get-Date).AddDays(-{days}) -EndDate (Get-Date).AddHours(2) |
    Format-List Received,SenderAddress,RecipientAddress,Subject,Status,MessageId
  Write-Output '---ACCESS---'
  Get-MailboxPermission -Identity {_ps_quote(recipient)} |
    Where-Object {{ $_.User -notlike 'NT AUTHORITY*' }} |
    Select-Object User,AccessRights |
    Format-Table -AutoSize
}} finally {{
  Disconnect-ExchangeOnline -Confirm:$false
}}
"""


def _ps_quote(value: str) -> str:
    if any(char in value for char in "\r\n"):
        raise ValueError("PowerShell arguments cannot contain line breaks")
    return "'" + value.replace("'", "''") + "'"


def _initial_domain() -> str:
    query = "value[0].verifiedDomains[?isInitial].name | [0]"
    domain = _az(
        "rest",
        "--method",
        "GET",
        "--url",
        "https://graph.microsoft.com/v1.0/organization",
        "--query",
        query,
        "-o",
        "tsv",
    )
    if not domain:
        raise RuntimeError("Azure CLI did not return an initial domain")
    return domain


def _access_token() -> str:
    token = _az(
        "account",
        "get-access-token",
        "--resource",
        _EXO_RESOURCE,
        "--query",
        "accessToken",
        "-o",
        "tsv",
    )
    if not token:
        raise RuntimeError("Azure CLI did not return an Exchange Online token")
    return token


def _az(*args: str) -> str:
    proc = subprocess.run(["az", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"az exited {proc.returncode}"
        raise RuntimeError(detail)
    return proc.stdout.strip()


def _powershell_executable() -> str:
    for name in ("powershell.exe", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("PowerShell with ExchangeOnlineManagement is required")


def _token_paths() -> tuple[str, Path]:
    """Return the path PowerShell reads and the path Python writes."""
    executable = Path(_powershell_executable())
    if executable.name.lower() != "powershell.exe":
        path = Path(tempfile.gettempdir()) / f"autobean-mail-audit-{os.getpid()}.txt"
        return str(path), path
    temp = _az_windows_temp(str(executable))
    name = f"autobean-mail-audit-{os.getpid()}.txt"
    return str(Path(temp) / name), _windows_to_local(Path(temp) / name)


def _az_windows_temp(powershell: str) -> str:
    proc = subprocess.run(
        [powershell, "-NoProfile", "-Command", "[Environment]::GetEnvironmentVariable('TEMP')"],
        capture_output=True,
        text=True,
        check=False,
        cwd=_powershell_cwd(powershell),
    )
    temp = proc.stdout.strip()
    if proc.returncode != 0 or not temp:
        detail = (proc.stderr or proc.stdout).strip() or "could not read Windows TEMP"
        raise RuntimeError(detail)
    return temp


def _windows_to_local(path: Path) -> Path:
    text = str(path)
    if os.name == "nt" or len(text) < 3 or text[1] != ":":
        return path
    drive = text[0].lower()
    rest = text[2:].replace("\\", "/")
    return Path(f"/mnt/{drive}{rest}")


def _run_powershell(script: str) -> str:
    executable = _powershell_executable()
    proc = subprocess.run(
        [executable, "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
        cwd=_powershell_cwd(executable),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"PowerShell exited {proc.returncode}"
        raise RuntimeError(detail)
    return proc.stdout


def _powershell_cwd(executable: str) -> str | None:
    windows = Path("/mnt/c/Windows")
    if Path(executable).name.lower() == "powershell.exe" and windows.is_dir():
        return str(windows)
    return None
