"""Station path listing and the remembered current path."""

from pathlib import Path

from src.browse.station import (
    company_invoices_dir,
    list_entries,
    load_current,
    parent_dir,
    read_preview_text,
    save_current,
)


def test_root_lists_the_account_directories(tmp_path: Path) -> None:
    clients = tmp_path / "clients"
    (clients / "acme").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "ledger").mkdir()
    names = [entry.name for entry in list_entries(tmp_path, repo=tmp_path, clients_root=clients)]
    assert names == ["clients", "inbox", "ledger", "vendors"]


def test_ledger_directory_is_not_listed_as_files(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "foo.beancount").write_text(";\n", encoding="utf-8")
    assert list_entries(ledger, repo=tmp_path, clients_root=tmp_path / "clients") == []


def test_invoice_toml_is_an_invoice_entry(tmp_path: Path) -> None:
    invoice = tmp_path / "clients" / "acme" / "invoices" / "pending" / "2026-12.toml"
    invoice.parent.mkdir(parents=True)
    invoice.write_text("[invoice]\n", encoding="utf-8")
    entries = list_entries(invoice.parent, repo=tmp_path, clients_root=tmp_path / "clients")
    assert [(entry.name, entry.kind) for entry in entries] == [("2026-12.toml", "invoice")]


def test_parent_stops_at_the_repo(tmp_path: Path) -> None:
    assert parent_dir(tmp_path, tmp_path) == tmp_path.resolve()
    child = tmp_path / "clients"
    child.mkdir()
    assert parent_dir(child, tmp_path) == tmp_path.resolve()


def test_current_path_round_trip(tmp_path: Path) -> None:
    company = tmp_path / "clients" / "acme"
    company.mkdir(parents=True)
    save_current(tmp_path, company)
    assert (tmp_path / ".autobean" / "current").read_text(encoding="utf-8").strip() == "clients/acme"
    assert load_current(tmp_path) == company.resolve()


def test_one_company_invoice_jump(tmp_path: Path) -> None:
    invoices = tmp_path / "acme" / "invoices"
    invoices.mkdir(parents=True)
    (tmp_path / "acme" / "config.toml").write_text("[company]\n", encoding="utf-8")
    assert company_invoices_dir(tmp_path, tmp_path) == invoices.resolve()


def test_pdf_and_binary_previews_do_not_decode_as_text(tmp_path: Path) -> None:
    pdf = tmp_path / "1061.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%\xd3\xeb\xe9\xe1\n")
    binary = tmp_path / "scan.png"
    binary.write_bytes(b"\x89PNG\r\n\x1a\n\xff")
    assert read_preview_text(pdf) == "PDF, 15 bytes"
    assert read_preview_text(binary) == "Binary file, 9 bytes"


def test_two_companies_need_a_current_company(tmp_path: Path) -> None:
    for slug in ("acme", "other"):
        folder = tmp_path / slug
        (folder / "invoices").mkdir(parents=True)
        (folder / "config.toml").write_text("[company]\n", encoding="utf-8")
    assert company_invoices_dir(tmp_path, tmp_path) is None
    assert company_invoices_dir(tmp_path / "acme", tmp_path) == (tmp_path / "acme" / "invoices").resolve()
