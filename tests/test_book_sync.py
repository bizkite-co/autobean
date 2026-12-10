"""Books sync uploads ledger and clients, and skips unchanged files."""

import json
from pathlib import Path

from click.testing import CliRunner

from src.archive.books import FileStamp, iter_book_files, load_manifest, sync_books
from src.cli.main import cli


class MemoryStore:
    def __init__(self) -> None:
        self.uploaded: list[str] = []
        self.deleted: list[str] = []

    def upload(self, key: str, path: Path) -> None:
        self.uploaded.append(key)
        assert path.is_file()

    def delete(self, key: str) -> None:
        self.deleted.append(key)


def _tree(root: Path) -> None:
    (root / "ledger").mkdir()
    (root / "ledger" / "main.beancount").write_text("open Assets:Bank\n", encoding="utf-8")
    (root / "clients" / "acme").mkdir(parents=True)
    (root / "clients" / "acme" / "config.toml").write_text("id = 'acme'\n", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "accounts.json").write_text('{"token": "secret"}\n', encoding="utf-8")
    (root / "sources" / "intuit").mkdir(parents=True)
    (root / "sources" / "intuit" / "download.zip").write_bytes(b"zip")
    (root / "ledger" / "accounts.json").write_text("{}\n", encoding="utf-8")
    (root / "ledger" / ".hidden").mkdir()
    (root / "ledger" / ".hidden" / "note.beancount").write_text(";\n", encoding="utf-8")


def test_walk_is_ledger_and_clients_only(tmp_path: Path) -> None:
    _tree(tmp_path)
    keys = {path.relative_to(tmp_path).as_posix() for path in iter_book_files(tmp_path)}
    assert keys == {"ledger/main.beancount", "clients/acme/config.toml"}


def test_second_sync_skips_unchanged_files(tmp_path: Path) -> None:
    _tree(tmp_path)
    store = MemoryStore()
    first = sync_books(tmp_path, "autobean-prod", store)
    assert first.uploaded == ("ledger/main.beancount", "clients/acme/config.toml")
    assert store.uploaded == list(first.uploaded)

    again = MemoryStore()
    second = sync_books(tmp_path, "autobean-prod", again)
    assert second.uploaded == ()
    assert second.unchanged == first.uploaded
    assert again.uploaded == []


def test_changed_file_uploads_again(tmp_path: Path) -> None:
    _tree(tmp_path)
    sync_books(tmp_path, "autobean-prod", MemoryStore())
    target = tmp_path / "ledger" / "main.beancount"
    target.write_text("open Assets:Bank\nopen Expenses:Food\n", encoding="utf-8")
    store = MemoryStore()
    report = sync_books(tmp_path, "autobean-prod", store)
    assert report.uploaded == ("ledger/main.beancount",)
    assert store.uploaded == ["ledger/main.beancount"]


def test_delete_removes_only_manifest_keys(tmp_path: Path) -> None:
    _tree(tmp_path)
    sync_books(tmp_path, "autobean-prod", MemoryStore())
    (tmp_path / "clients" / "acme" / "config.toml").unlink()
    store = MemoryStore()
    kept = sync_books(tmp_path, "autobean-prod", store)
    assert kept.removed == ()
    assert store.deleted == []
    manifest = load_manifest(tmp_path)
    assert "clients/acme/config.toml" in manifest

    store = MemoryStore()
    removed = sync_books(tmp_path, "autobean-prod", store, delete=True)
    assert removed.removed == ("clients/acme/config.toml",)
    assert store.deleted == ["clients/acme/config.toml"]
    assert "clients/acme/config.toml" not in load_manifest(tmp_path)


def test_dry_run_does_not_upload_or_write_the_manifest(tmp_path: Path) -> None:
    _tree(tmp_path)
    store = MemoryStore()
    report = sync_books(tmp_path, "autobean-prod", store, dry_run=True, delete=True)
    assert report.dry_run is True
    assert report.uploaded == ("ledger/main.beancount", "clients/acme/config.toml")
    assert store.uploaded == []
    assert not (tmp_path / ".autobean" / "s3-sync.json").exists()


def test_manifest_round_trip(tmp_path: Path) -> None:
    _tree(tmp_path)
    sync_books(tmp_path, "autobean-prod", MemoryStore())
    raw = json.loads((tmp_path / ".autobean" / "s3-sync.json").read_text(encoding="utf-8"))
    stamp = raw["files"]["ledger/main.beancount"]
    assert FileStamp(size=stamp["size"], mtime_ns=stamp["mtime_ns"]) == load_manifest(tmp_path)[
        "ledger/main.beancount"
    ]


def test_sync_command_dry_run(tmp_path: Path, monkeypatch) -> None:
    _tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["sync", "--bucket", "autobean-prod", "--dry-run"])
    assert result.exit_code == 0
    assert "ledger/main.beancount" in result.output
    assert "would upload" in result.output
    assert "accounts.json" not in result.output
    assert not (tmp_path / ".autobean" / "s3-sync.json").exists()


def test_sync_command_requires_a_bucket(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AUTOBEAN_S3_BUCKET", raising=False)
    result = CliRunner().invoke(cli, ["sync"])
    assert result.exit_code == 1
    assert "AUTOBEAN_S3_BUCKET" in result.output
