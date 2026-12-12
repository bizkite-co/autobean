"""Where Autobean keeps books. The directory is not the git checkout."""

from __future__ import annotations

import os
from pathlib import Path

PRODUCTION_HOME = Path.home() / ".local" / "share" / "abean"
UAT_HOME = Path.home() / ".local" / "share" / "abean-uat"

_PRODUCTION = {"production", "prod"}
_SANDBOX = {"sandbox", "uat"}

AWS_ACCOUNTS = {
    "production": "227046208770",
    "sandbox": "143544032553",
}
BOOK_BUCKETS = {
    "production": "autobean-prod-books",
    "sandbox": "autobean-uat-books",
}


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


def book_bucket_name(account_id: str | None = None) -> str:
    """S3 bucket for this book. ``AUTOBEAN_S3_BUCKET`` can override it at upload time.

    The name follows the account: ``autobean-prod-books`` or ``autobean-uat-books``.
    """
    if account_id:
        for context, account in AWS_ACCOUNTS.items():
            if account == account_id:
                return BOOK_BUCKETS[context]
        raise RuntimeError(f"No book bucket is defined for account {account_id}.")
    return BOOK_BUCKETS[autobean_context() or book_environment()]


def ensure_book_environment() -> Path:
    """Refuse to write when this process's host does not match the book.

    A book remembers the host in ``environment``. The first write records it.
    """
    home = autobean_home()
    home.mkdir(parents=True, exist_ok=True)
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
