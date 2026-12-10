"""One directory per invoice, so the PDF, TOML, and supplements move together."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

from src.invoice.registry import get_client_invoices_dir, update_invoice_entry

_INVOICE_FILE = re.compile(r'(?m)^invoice_file = "[^"]*"')


def invoice_id_of(path: Path) -> str | None:
    """Return the ``[invoice].id`` of a descriptor, or None for any other file."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    invoice = data.get("invoice")
    if not isinstance(invoice, dict) or invoice.get("id") is None:
        return None
    return str(invoice["id"])


def year_of(toml_path: Path) -> str:
    """The four-digit year directory above an invoice file.

    An invoice id can also be four digits, so the invoice folder itself is not the year.
    """
    if toml_path.parent.name == toml_path.stem:
        year = toml_path.parent.parent.name
        if len(year) == 4 and year.isdigit():
            return year
    parent = toml_path.parent.name
    if len(parent) == 4 and parent.isdigit() and parent != toml_path.stem:
        return parent
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        invoice = data.get("invoice")
        if isinstance(invoice, dict) and invoice.get("date"):
            return str(invoice["date"])[:4]
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return "0000"


def companions_for(pending_dir: Path, invoice_id: str, invoice_filename: str | None) -> list[Path]:
    """Supplemental files in ``pending/`` that belong to this invoice."""
    if not pending_dir.is_dir():
        return []
    found: list[Path] = []
    prefixes: list[str] = []
    for sibling in sorted(pending_dir.glob("*.toml")):
        if sibling.name == invoice_filename:
            continue
        try:
            data = tomllib.loads(sibling.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        linked = str(data.get("invoice_id", "")) == invoice_id or (
            invoice_filename is not None and data.get("invoice_file") == invoice_filename
        )
        if not linked:
            continue
        found.append(sibling)
        name = sibling.name
        if name.endswith("-supplement.toml"):
            prefixes.append(name[: -len("-supplement.toml")])
        else:
            prefixes.append(sibling.stem)
    for prefix in prefixes:
        for extra in sorted(pending_dir.glob(f"{prefix}*")):
            if not extra.is_file() or extra in found or extra.name == invoice_filename:
                continue
            other = invoice_id_of(extra) if extra.suffix == ".toml" else None
            if other not in {None, invoice_id}:
                continue
            found.append(extra)
    return found


def settle_invoice_folder(folder: Path, invoice_id: str, clients_root: Path) -> Path:
    """Name the descriptor ``{id}.toml`` and point schema and supplement links at this folder."""
    descriptor: Path | None = None
    for path in sorted(folder.glob("*.toml")):
        if invoice_id_of(path) == invoice_id:
            descriptor = path
            break
    if descriptor is None:
        raise FileNotFoundError(f"No invoice {invoice_id} in {folder}")
    target = folder / f"{invoice_id}.toml"
    if descriptor != target:
        if target.exists():
            raise FileExistsError(target)
        descriptor.rename(target)
    supplements: list[str] = []
    for path in sorted(folder.glob("*.toml")):
        if path == target:
            continue
        text = path.read_text(encoding="utf-8")
        if f'invoice_id = "{invoice_id}"' not in text and "invoice_file" not in text:
            continue
        rewritten = _INVOICE_FILE.sub(f'invoice_file = "{target.name}"', text, count=1)
        if rewritten != text:
            path.write_text(rewritten, encoding="utf-8")
        rewrite_schema_line(path, clients_root)
        supplements.append(path.name)
    rewrite_schema_line(target, clients_root)
    if len(supplements) == 1:
        _ensure_supplement_file(target, supplements[0])
    return target


def rewrite_schema_line(path: Path, clients_root: Path) -> None:
    """Point a ``#:schema`` directive at the schema file beside ``clients/``."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or not lines[0].startswith("#:schema "):
        return
    schema_name = Path(lines[0].split()[1]).name
    relative = Path(os.path.relpath(clients_root / schema_name, path.parent)).as_posix()
    lines[0] = f"#:schema {relative}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pack_client_invoices(company_id: str, clients_root: Path) -> list[str]:
    """Move sent and paid invoices into ``<status>/<year>/<id>/`` and update the registry."""
    invoices_dir = get_client_invoices_dir(company_id, clients_root)
    pending = invoices_dir / "pending"
    moved: list[str] = []
    for status in ("sent", "paid"):
        base = invoices_dir / status
        if not base.is_dir():
            continue
        for toml_path in sorted(base.glob("**/*.toml")):
            invoice_id = invoice_id_of(toml_path)
            if invoice_id is None:
                continue
            year = year_of(toml_path)
            dest = base / year / invoice_id
            if toml_path.parent != dest:
                dest.mkdir(parents=True, exist_ok=True)
                pdf = toml_path.with_suffix(".pdf")
                toml_path.rename(dest / toml_path.name)
                if pdf.is_file():
                    pdf.rename(dest / f"{invoice_id}.pdf")
                for extra in companions_for(pending, invoice_id, None):
                    extra.rename(dest / extra.name)
            settle_invoice_folder(dest, invoice_id, clients_root)
            relative = f"{status}/{year}/{invoice_id}/{invoice_id}.toml"
            update_invoice_entry(company_id, invoice_id, file_path=relative, clients_root=clients_root)
            moved.append(relative)
    return moved


def _ensure_supplement_file(invoice_toml: Path, supplement_name: str) -> None:
    text = invoice_toml.read_text(encoding="utf-8")
    if "supplement_file" in text:
        return
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("id = "):
            lines.insert(index + 1, f'supplement_file = "{supplement_name}"')
            invoice_toml.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
