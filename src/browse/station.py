"""Parent / current / preview paths for the Autobean station tree.

The current path is a real directory inside the book home. ``ledger/`` is a
query, not a walk of the journal files. The root lists the account data:
``clients/``, ``inbox/``, ``ledger/``, and ``vendors/``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

CURRENT_FILE = Path(".autobean") / "current"


@dataclass(frozen=True)
class BrowseEntry:
    """One row in a Miller column."""

    name: str
    path: Path
    kind: str  # dir, ledger, invoice, config, file


def repo_root_for(clients_root: Path) -> Path:
    """Book home that contains ``clients/``. A test root is its own book."""
    root = clients_root.resolve()
    if root.name == "clients":
        return root.parent
    return root


def ledger_root_for(repo: Path) -> Path:
    return repo / "ledger"


def load_current(repo: Path) -> Path:
    """Last directory the TUI opened, or the repo root when that file is absent."""
    file = repo / CURRENT_FILE
    if not file.is_file():
        return repo
    raw = file.read_text(encoding="utf-8").strip()
    if raw in {"", "."}:
        return repo
    candidate = (repo / raw).resolve()
    try:
        candidate.relative_to(repo.resolve())
    except ValueError:
        return repo
    if raw == "ledger" or candidate == ledger_root_for(repo).resolve() or candidate.is_dir():
        return candidate
    if candidate.is_file():
        return candidate.parent
    return repo


def save_current(repo: Path, path: Path) -> None:
    """Remember ``path`` so the next session and Yazi can open it."""
    repo = repo.resolve()
    target = path.resolve()
    try:
        relative = target.relative_to(repo)
    except ValueError:
        return
    dest = repo / CURRENT_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = "." if relative == Path(".") else relative.as_posix()
    dest.write_text(text + "\n", encoding="utf-8")


def parent_dir(path: Path, repo: Path) -> Path:
    """Directory above ``path``, never above the repo root."""
    path = path.resolve()
    repo = repo.resolve()
    if path == repo:
        return repo
    parent = path.parent
    try:
        parent.relative_to(repo)
    except ValueError:
        return repo
    return parent


def company_id_for(path: Path, clients_root: Path) -> str | None:
    """Company slug that owns ``path``, when the path is inside a client."""
    try:
        relative = path.resolve().relative_to(clients_root.resolve())
    except ValueError:
        return None
    if not relative.parts:
        return None
    slug = relative.parts[0]
    if (clients_root / slug / "config.toml").is_file():
        return slug
    return None


def company_invoices_dir(path: Path, clients_root: Path) -> Path | None:
    """Invoices directory for the company in ``path``, or the only company."""
    clients_root = clients_root.resolve()
    slug = company_id_for(path, clients_root)
    if slug is None and clients_root.is_dir():
        companies = sorted(
            child.name
            for child in clients_root.iterdir()
            if (child / "config.toml").is_file()
        )
        if len(companies) == 1:
            slug = companies[0]
    if slug is None:
        return None
    invoices = clients_root / slug / "invoices"
    return invoices if invoices.is_dir() else None


def list_entries(path: Path, *, repo: Path, clients_root: Path) -> list[BrowseEntry]:
    """Children of ``path``. The book root is clients, inbox, ledger, and vendors."""
    path = path.resolve()
    repo = repo.resolve()
    clients_root = clients_root.resolve()
    ledger = ledger_root_for(repo)
    if path == ledger.resolve() or path == ledger:
        return []
    if path == repo and clients_root == (repo / "clients").resolve():
        return [
            BrowseEntry("clients", clients_root, "dir"),
            BrowseEntry("inbox", repo / "inbox", "dir"),
            BrowseEntry("ledger", ledger, "ledger"),
            BrowseEntry("vendors", repo / "vendors", "dir"),
        ]
    if not path.is_dir():
        return []
    entries = []
    children = sorted(path.iterdir(), key=lambda child: (not child.is_dir(), child.name.lower()))
    for child in children:
        if child.name.startswith("."):
            continue
        entries.append(_entry_for(child, clients_root=clients_root, ledger=ledger))
    if path == repo and not any(entry.kind == "ledger" for entry in entries):
        entries.append(BrowseEntry("ledger", ledger, "ledger"))
    return entries


def _entry_for(child: Path, *, clients_root: Path, ledger: Path) -> BrowseEntry:
    if child.is_dir():
        kind = "ledger" if child.resolve() == ledger.resolve() else "dir"
        return BrowseEntry(child.name, child, kind)
    if child.name == "config.toml":
        return BrowseEntry(child.name, child, "config")
    if _is_invoice(child, clients_root):
        return BrowseEntry(child.name, child, "invoice")
    return BrowseEntry(child.name, child, "file")


def read_preview_text(path: Path) -> str:
    """Text preview of a file. PDFs and other binary files stay one line."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return str(exc)
    if path.suffix.lower() == ".pdf" or data.startswith(b"%PDF"):
        return f"PDF, {len(data):,} bytes"
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return f"Binary file, {len(data):,} bytes"


def _is_invoice(path: Path, clients_root: Path) -> bool:
    if path.suffix != ".toml":
        return False
    try:
        relative = path.resolve().relative_to(clients_root.resolve())
    except ValueError:
        return False
    return "invoices" in relative.parts
