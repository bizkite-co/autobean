"""Upload the current book. The CLI and the TUI both call this.

The backup is the book home, ``~/.local/share/abean`` for production and
``~/.local/share/abean-uat`` for sandbox. Every directory there is account
data. Vendor accounts and later collections are sibling directories of the
ledger. ``.gwt`` holds other git worktrees and stays hidden. The checkouts
and ``sources/`` stay on this machine. Cursor and dedup files are stored
under the Plaid item id because their local names are the bank access token.
"""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING

from src.activity import record
from src.archive.books import ACCOUNT_FILE, SKIP_NAMES, SKIP_SUFFIXES, SyncReport, sync_books
from src.books import (
    AWS_ACCOUNTS,
    AWS_PROFILES,
    autobean_context,
    autobean_home,
    book_bucket_name,
    book_environment,
    ensure_book_environment,
)

_ITEM_ID = re.compile(r"[A-Za-z0-9]{8,64}")
# Source downloads can hold credentials, so that directory is not a backup.
_SKIPPED_BOOK_DIRECTORIES = frozenset({"sources"})

if TYPE_CHECKING:
    from pathlib import Path

    from src.archive.books import ObjectStore


def sync_summary(report: SyncReport) -> str:
    verb = "would upload" if report.dry_run else "uploaded"
    return (
        f"{len(report.uploaded)} {verb}, "
        f"{len(report.unchanged)} unchanged, "
        f"{len(report.removed)} removed → s3://{report.bucket}/"
    )


def sync_current_books(
    *,
    bucket: str | None = None,
    dry_run: bool = False,
    delete: bool = False,
    store: ObjectStore | None = None,
) -> SyncReport:
    """Upload the account data in the book home.

    A new directory in the book home is included on the next sync. The
    manifest is stored in the book home and is not uploaded. Git checkouts,
    including ``.gwt``, are not uploaded.
    """
    home = ensure_book_environment()
    name = (bucket or os.environ.get("AUTOBEAN_S3_BUCKET", "")).strip() or book_bucket_name()
    sources = book_data_sources(home)
    if store is None and not dry_run:
        require_book_aws_login()
        import boto3

        from src.archive.s3 import S3ObjectStore

        store = S3ObjectStore(name, boto3.client("s3"))
    report = sync_books(
        home,
        name,
        store,
        dry_run=dry_run,
        delete=delete,
        sources=sources,
        files=(*bank_state_files(home), *book_root_files(home)),
    )
    record(
        sync_summary(report),
        event="books.sync",
        bucket=report.bucket,
        uploaded=len(report.uploaded),
        unchanged=len(report.unchanged),
        removed=len(report.removed),
        dry_run=report.dry_run,
        home=str(autobean_home()),
    )
    return report


def require_book_aws_login() -> None:
    """Refuse to upload when the AWS login is the other account.

    The production book and ``bizkite-abean-books-prod`` belong to account
    ``227046208770``. The sandbox login cannot write that bucket.
    """
    context = autobean_context() or book_environment()
    expected = AWS_ACCOUNTS.get(context)
    if expected is None:
        raise RuntimeError(f"No AWS account is defined for {context}.")
    import boto3

    account = boto3.client("sts").get_caller_identity()["Account"]
    if account == expected:
        return
    profile = AWS_PROFILES.get(context, "")
    label = "production" if context == "production" else "sandbox"
    hint = f" Set AWS_PROFILE={profile} and sync again." if profile else ""
    raise RuntimeError(
        f"The {label} book goes to {book_bucket_name()} in AWS account {expected}. "
        f"This login is account {account}.{hint}"
    )


def book_data_sources(home: Path) -> tuple[tuple[str, Path], ...]:
    """Account-data directories in the book home, including ones added later.

    ``vendors/`` is the directory for vendor accounts. Another account
    collection is another directory beside ``ledger/``. ``sources/`` and
    hidden directories, including ``.gwt``, are left on this machine.
    """
    if not home.is_dir():
        return ()
    found: list[tuple[str, Path]] = []
    for path in sorted(home.iterdir()):
        if path.is_symlink() or not path.is_dir():
            continue
        if path.name.startswith(".") or path.name in _SKIPPED_BOOK_DIRECTORIES:
            continue
        found.append((path.name, path))
    return tuple(found)


def book_root_files(home: Path) -> tuple[tuple[str, Path], ...]:
    """Files stored directly in the book home, such as the environment marker."""
    if not home.is_dir():
        return ()
    found: list[tuple[str, Path]] = []
    for path in sorted(home.iterdir()):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name.startswith(".") or path.name in SKIP_NAMES or path.name == ACCOUNT_FILE:
            continue
        if path.suffix in SKIP_SUFFIXES:
            continue
        found.append((path.name, path))
    return tuple(found)


def bank_state_files(home: Path) -> tuple[tuple[str, Path], ...]:
    """Cursor and dedup files keyed by Plaid item id.

    A file whose name is not one of this book's access tokens stays local.
    """
    accounts = _account_items(home / "config" / "accounts.json")
    if not accounts:
        return ()
    found: list[tuple[str, Path]] = []
    for kind in ("cursors", "dedup"):
        directory = home / ".autobean" / kind
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            item_id = accounts.get(path.name)
            if item_id is None or not path.is_file() or path.is_symlink():
                continue
            found.append((f"state/{kind}/{item_id}.json", path))
    return tuple(found)


def _account_items(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    items: dict[str, str] = {}
    for account in payload.get("accounts", []):
        if not isinstance(account, dict):
            continue
        token = str(account.get("access_token", "")).replace("/", "_").replace("\\", "_")
        item_id = str(account.get("item_id", ""))
        if token and _ITEM_ID.fullmatch(item_id):
            items[token] = item_id
    return items
