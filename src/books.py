"""Where Autobean keeps books. The directory is not the git checkout."""

from __future__ import annotations

import os
import re
from pathlib import Path

PRODUCTION_HOME = Path.home() / ".local" / "share" / "abean"
UAT_HOME = Path.home() / ".local" / "share" / "abean-uat"

_PRODUCTION = {"production", "prod"}
_SANDBOX = {"sandbox", "uat"}

AWS_ACCOUNTS = {
    "production": "227046208770",
    "sandbox": "143544032553",
}
AWS_PROFILES = {
    "production": "autobean-prod-agent",
    "sandbox": "autobean-uat-agent",
}
_BUCKET_STAGE = {"production": "prod", "sandbox": "uat"}


def autobean_context() -> str:
    """``production`` or ``sandbox`` when ``AUTOBEAN_CONTEXT`` is set.

    An empty result means the home and the Plaid host are chosen separately.
    ``prod`` and ``uat`` are accepted spellings.
    """
    raw = os.environ.get("AUTOBEAN_CONTEXT", "").strip().lower()
    if not raw:
        return ""
    if raw in _PRODUCTION:
        return "production"
    if raw in _SANDBOX:
        return "sandbox"
    raise RuntimeError(f"AUTOBEAN_CONTEXT must be production or sandbox, not {raw!r}.")


def autobean_home() -> Path:
    """The book for this process.

    ``AUTOBEAN_CONTEXT`` wins, so a sandbox shell cannot point this process at
    the production directory by setting ``AUTOBEAN_HOME`` alone. With no
    context, ``AUTOBEAN_HOME`` selects the directory and an unset home is
    production.
    """
    context = autobean_context()
    if context == "production":
        return PRODUCTION_HOME
    if context == "sandbox":
        return UAT_HOME
    raw = os.environ.get("AUTOBEAN_HOME", "").strip()
    if raw:
        return Path(raw).expanduser()
    return PRODUCTION_HOME


def ledger_dir() -> Path:
    return autobean_home() / "ledger"


def clients_dir() -> Path:
    """Company invoice files. This is account data, not the installed program."""
    return autobean_home() / "clients"


def vendors_dir() -> Path:
    """Vendor party records. This is account data, beside ``clients/`` and ``ledger/``."""
    return autobean_home() / "vendors"


def inbox_dir() -> Path:
    """Incoming mail held for review. This is account data, not a ledger posting."""
    return autobean_home() / "inbox"


def accounts_path() -> Path:
    return autobean_home() / "config" / "accounts.json"


def state_dir() -> Path:
    return autobean_home() / ".autobean"


def book_environment() -> str:
    """Plaid host this process is using.

    ``AUTOBEAN_CONTEXT`` wins over ``PLAID_ENVIRONMENT``. An unset context and
    an unset host are production.
    """
    context = autobean_context()
    if context:
        return context
    return os.environ.get("PLAID_ENVIRONMENT", "production").strip() or "production"


def book_label() -> str:
    """``PRODUCTION`` or ``SANDBOX``, for the shell and the TUI."""
    return "PRODUCTION" if book_environment() == "production" else "SANDBOX"


def account_slug() -> str:
    """Owner prefix for the book bucket, from ``AUTOBEAN_ACCOUNT``."""
    raw = os.environ.get("AUTOBEAN_ACCOUNT", "").strip().lower()
    if not raw:
        raise ValueError("Set AUTOBEAN_ACCOUNT to your account name, for example bizkite.")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", raw):
        raise ValueError("AUTOBEAN_ACCOUNT must be lowercase letters, numbers, and hyphens.")
    return raw


def book_bucket_name(account_id: str | None = None) -> str:
    """S3 bucket for this book. ``AUTOBEAN_S3_BUCKET`` can override it at upload time.

    The template is ``{AUTOBEAN_ACCOUNT}-abean-books-prod`` or
    ``{AUTOBEAN_ACCOUNT}-abean-books-uat``.
    """
    if account_id:
        context = next((name for name, account in AWS_ACCOUNTS.items() if account == account_id), "")
        if not context:
            raise RuntimeError(f"No book bucket is defined for account {account_id}.")
    else:
        context = autobean_context() or book_environment()
    stage = _BUCKET_STAGE.get(context)
    if not stage:
        raise RuntimeError(f"No book bucket stage for {context}.")
    return f"{account_slug()}-abean-books-{stage}"


def prepare_account_dirs() -> Path:
    """Create the account-data directories and refresh the editor schemas.

    ``clients/``, ``ledger/``, ``vendors/``, and ``inbox/`` live in the book
    home. The schema files are part of the program. Opening the book copies
    them in so a client file can keep a relative ``#:schema`` path.
    """
    home = autobean_home()
    for name in ("clients", "ledger", "vendors", "inbox"):
        (home / name).mkdir(parents=True, exist_ok=True)
    from src.invoice.client_store import install_client_schemas
    from src.vendors.store import install_vendor_schema

    install_client_schemas(home / "clients")
    install_vendor_schema(home / "vendors")
    return home


def ensure_book_environment() -> Path:
    """Refuse to write when this process's host does not match the book.

    A book remembers the host in ``environment``. The first write records it.
    """
    home = prepare_account_dirs()
    marker = home / "environment"
    current = book_environment()
    if marker.exists():
        recorded = marker.read_text(encoding="utf-8").strip()
        if recorded != current:
            raise RuntimeError(
                f"{home} is the {recorded} book. This command is using {current}."
            )
    else:
        marker.write_text(current + "\n", encoding="utf-8")
    return home
