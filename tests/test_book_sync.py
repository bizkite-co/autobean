"""Books sync uploads ledger and clients, and skips unchanged files."""

import asyncio
import json
from pathlib import Path

from click.testing import CliRunner

from src.archive.books import FileStamp, SyncReport, iter_book_files, load_manifest, sync_books
from src.cli.main import cli
from src.cli.tui import AutobeanApp
from src.invoice.service import DefaultInvoiceManager
from src.models.transaction import Transaction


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


def test_sync_refuses_the_sandbox_login_for_the_production_book(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "bizkite")
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    (tmp_path / "environment").write_text("production\n", encoding="utf-8")

    class Identity:
        def get_caller_identity(self) -> dict[str, str]:
            return {"Account": "143544032553"}

    monkeypatch.setattr("boto3.client", lambda service: Identity())
    result = CliRunner().invoke(cli, ["sync"])
    assert result.exit_code != 0
    assert "227046208770" in result.output
    assert "143544032553" in result.output
    assert "autobean-prod-agent" in result.output


def test_sync_command_reads_the_book_home(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / ".local" / "share" / "abean"
    (home / "ledger").mkdir(parents=True)
    (home / "ledger" / "main.beancount").write_text("open Assets:Bank\n", encoding="utf-8")
    (home / "ledger" / "accounts.json").write_text("{}\n", encoding="utf-8")
    (home / "reconciliations").mkdir()
    (home / "reconciliations" / "note.json").write_text("{}\n", encoding="utf-8")
    (home / "config").mkdir()
    token = "access-production-secret-token"
    (home / "config" / "accounts.json").write_text(
        json.dumps({"accounts": [{"access_token": token, "item_id": "itemid12345678"}]}),
        encoding="utf-8",
    )
    cursor = home / ".autobean" / "cursors"
    cursor.mkdir(parents=True)
    (cursor / token).write_text('{"cursor": "now"}\n', encoding="utf-8")
    (cursor / "access-production-other").write_text("{}\n", encoding="utf-8")
    (home / "sources" / "intuit").mkdir(parents=True)
    (home / "sources" / "intuit" / "download.zip").write_bytes(b"zip")
    (home / "vendors").mkdir()
    (home / "vendors" / "acme.toml").write_text("name = 'acme'\n", encoding="utf-8")
    (home / "properties").mkdir()
    (home / "properties" / "lot.txt").write_text("lot\n", encoding="utf-8")
    (home / "environment").write_text("production\n", encoding="utf-8")
    (home / "clients" / "acme").mkdir(parents=True)
    (home / "clients" / "acme" / "config.toml").write_text("id = 'acme'\n", encoding="utf-8")
    hidden_clients = tmp_path / ".gwt" / "main" / "clients" / "acme"
    hidden_clients.mkdir(parents=True)
    (hidden_clients / "only-in-worktree.toml").write_text("worktree\n", encoding="utf-8")
    (tmp_path / ".gwt" / "main" / "src").mkdir(parents=True)
    (tmp_path / ".gwt" / "main" / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")
    checkout = tmp_path / "clients" / "acme"
    checkout.mkdir(parents=True)
    (checkout / "only-in-checkout.toml").write_text("checkout\n", encoding="utf-8")
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)
    monkeypatch.setenv("AUTOBEAN_HOME", str(home))
    result = CliRunner().invoke(cli, ["sync", "--bucket", "autobean-prod", "--dry-run"])
    assert result.exit_code == 0
    assert "ledger/main.beancount" in result.output
    assert "reconciliations/note.json" in result.output
    assert "clients/acme/config.toml" in result.output
    assert "config/accounts.json" in result.output
    assert "vendors/acme.toml" in result.output
    assert "properties/lot.txt" in result.output
    assert "environment" in result.output
    assert "state/cursors/itemid12345678.json" in result.output
    assert "would upload" in result.output
    assert "ledger/accounts.json" not in result.output
    assert token not in result.output
    assert "access-production-other" not in result.output
    assert "download.zip" not in result.output
    assert "src/app.py" not in result.output
    assert "only-in-worktree.toml" not in result.output
    assert "only-in-checkout.toml" not in result.output
    assert not (home / ".autobean" / "s3-sync.json").exists()


class _EmptyLedger:
    def get_transactions(self, filter_spec: object | None = None) -> list[Transaction]:
        return []


def test_tui_uploads_the_open_book(tmp_path: Path, monkeypatch) -> None:
    seen: dict[str, bool] = {}

    def _sync() -> SyncReport:
        seen["called"] = True
        return SyncReport("autobean-prod", ("ledger/main.beancount",), (), (), False)

    monkeypatch.setattr("src.cli.tui.sync_current_books", _sync)
    monkeypatch.setenv("AWS_PROFILE", "autobean-prod-agent")
    app = AutobeanApp(
        invoice_manager=DefaultInvoiceManager(tmp_path),
        ledger_service=_EmptyLedger(),
    )

    async def run() -> None:
        async with app.run_test(size=(100, 24)):
            app.action_sync_books()
            status = str(app.query_one("#status-label").render())
            assert "1 uploaded" in status
            assert "autobean-prod-agent" in status

    asyncio.run(run())
    assert seen["called"] is True


def test_sync_command_uses_the_context_bucket(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    monkeypatch.setenv("AUTOBEAN_ACCOUNT", "bizkite")
    monkeypatch.setenv("AUTOBEAN_HOME", str(tmp_path))
    monkeypatch.delenv("AUTOBEAN_S3_BUCKET", raising=False)
    result = CliRunner().invoke(cli, ["sync", "--dry-run"])
    assert result.exit_code == 0
    assert "bizkite-abean-books-prod" in result.output

    monkeypatch.setenv("AUTOBEAN_CONTEXT", "sandbox")
    sandbox = CliRunner().invoke(cli, ["sync", "--dry-run"])
    assert sandbox.exit_code == 0
    assert "bizkite-abean-books-uat" in sandbox.output
