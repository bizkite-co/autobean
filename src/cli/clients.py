"""Guided commands for client descriptor files."""

from __future__ import annotations

from typing import TYPE_CHECKING

import rich_click as click
from rich.table import Table

from src.cli.console import console
from src.invoice.client_store import (
    Ask,
    TomlClientDirectory,
    interview_classification,
    interview_client,
    review_client,
)
from src.invoice.clients import CLASSIFY_CHOICES, Reimbursement, add_reimbursement

if TYPE_CHECKING:
    from src.invoice.clients import ClientRecord


class ClickAsk:
    """Prompt adapter for ``interview_client``."""

    def text(self, label: str, default: str = "") -> str:
        if default:
            return str(click.prompt(label, default=default)).strip()
        value = click.prompt(label, default="", show_default=False)
        return str(value).strip()

    def choose(self, label: str, options: tuple[str, ...], default: str) -> str:
        choice = click.prompt(label, type=click.Choice(options, case_sensitive=False), default=default)
        return str(choice)

    def yes(self, label: str, default: bool = False) -> bool:
        return bool(click.confirm(label, default=default))


def _note(message: str) -> None:
    console.print(message, style="warning")


def register(cli: click.Group) -> None:
    """Attach the ``client`` command group."""
    cli.add_command(client)


def _directory() -> TomlClientDirectory:
    return TomlClientDirectory()


def _print_record(record: ClientRecord) -> None:
    company = record.company
    agreement = record.agreement
    console.print(f"[info]{company.name}[/] [dim]{company.id}[/]")
    if company.cocli_domain:
        console.print(f"cocli domain: {company.cocli_domain}")
    contacts = Table(title="Contacts", box=None, pad_edge=False)
    contacts.add_column("Route")
    contacts.add_column("Email")
    contacts.add_column("Name")
    contacts.add_column("Role")
    for contact in company.contacts:
        contacts.add_row(contact.invoice_route.value, contact.email, contact.name, contact.role)
    console.print(contacts)
    console.print(
        f"{agreement.cadence.value} fee {agreement.fee} for {agreement.included_hours} hours, "
        f"then {agreement.additional_hourly_rate}/hr"
    )
    for service in agreement.included_services:
        console.print(f"Included: {service.title}")
    for work in agreement.regular_work:
        console.print(f"  {work.title}")
    for added in record.added:
        state = added.disposition.value if added.disposition else "unclassified"
        hours = f" {added.hours}h" if added.hours is not None else ""
        console.print(f"Added ({state}{hours}): {added.title}")
    for charge in record.reimbursements:
        if charge.billed:
            state = "billed"
        elif charge.total is None:
            state = f"{charge.amount} before tax and shipping"
        elif charge.tax_estimated:
            state = f"{charge.total} estimated"
        else:
            state = f"{charge.total}"
        console.print(f"Reimbursement ({state}): {charge.title}")
    for note in review_client(record):
        console.print(note, style="warning")


@click.group()
def client() -> None:
    """Create, show, and classify client descriptors."""


@client.command("list")
def list_clients() -> None:
    """List client descriptor files."""
    ids = _directory().list_ids()
    if not ids:
        console.print("No client descriptors yet. Run [info]ab client new[/].")
        return
    for company_id in ids:
        console.print(company_id)


@client.command()
@click.argument("company_id")
def show(company_id: str) -> None:
    """Show one client descriptor."""
    try:
        record = _directory().load(company_id)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc
    _print_record(record)


@client.command()
@click.argument("company_id", required=False)
def check(company_id: str | None) -> None:
    """Validate descriptors. Unclassified added work is reported and still valid."""
    directory = _directory()
    ids = [company_id] if company_id else directory.list_ids()
    if not ids:
        console.print("No client descriptors to check.", style="warning")
        raise SystemExit(1)
    failed = False
    for item_id in ids:
        try:
            record = directory.load(item_id)
        except (FileNotFoundError, ValueError) as exc:
            failed = True
            console.print(str(exc), style="error")
            continue
        notes = review_client(record)
        if notes:
            console.print(f"[info]{item_id}[/]")
            for note in notes:
                console.print(f"  {note}", style="warning")
        else:
            console.print(f"[success]{item_id}[/]")
    if failed:
        raise SystemExit(1)


@client.command()
def new() -> None:
    """Create a client descriptor by answering prompts."""
    ask: Ask = ClickAsk()
    record = interview_client(ask, _note)
    path = _directory().save(record)
    console.print(f"Wrote [info]{path}[/]")
    for note in review_client(record):
        console.print(note, style="warning")


@client.command()
@click.argument("company_id")
@click.option("--title", required=True, help="What was bought or paid.")
@click.option("--amount", required=True, help="Price before tax.")
@click.option("--tax", default=None, help="Sales tax. Leave empty until you know it.")
@click.option("--estimated-tax", is_flag=True, help="The tax figure is an estimate, not a receipt.")
@click.option("--shipping", default=None, help="Shipping. Use 0 when shipping is free.")
@click.option("--vendor", default="", help="Who was paid.")
@click.option("--url", default="", help="Product or receipt link.")
@click.option("--id", "item_id", default="", help="Slug. Defaults to a slug of the title.")
def reimburse(
    company_id: str,
    title: str,
    amount: str,
    tax: str | None,
    estimated_tax: bool,
    shipping: str | None,
    vendor: str,
    url: str,
    item_id: str,
) -> None:
    """Queue a pass-through charge on the next invoice."""
    from decimal import Decimal

    from src.invoice.client_store import _slug_or_blank

    directory = _directory()
    try:
        record = directory.load(company_id)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc
    slug = item_id.strip() or _slug_or_blank(title)
    try:
        item = Reimbursement(
            id=slug,
            title=title,
            amount=Decimal(amount),
            tax=None if tax is None else Decimal(tax),
            tax_estimated=estimated_tax,
            shipping=None if shipping is None else Decimal(shipping),
            vendor=vendor,
            url=url,
        )
        updated = add_reimbursement(record, item)
    except (ValueError, ArithmeticError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc
    path = directory.save(updated)
    console.print(f"Queued [info]{item.title}[/] on [dim]{path}[/]")
    for note in review_client(updated):
        console.print(note, style="warning")


@client.command()
@click.argument("company_id")
def classify(company_id: str) -> None:
    """Decide whether each added item is inside the retainer or billed extra."""
    directory = _directory()
    try:
        record = directory.load(company_id)
    except (FileNotFoundError, ValueError) as exc:
        console.print(str(exc), style="error")
        raise SystemExit(1) from exc
    if not record.added:
        console.print(f"{company_id} has no added work.")
        return
    updated = interview_classification(record, ClickAsk(), _note)
    path = directory.save(updated)
    console.print(f"Updated [info]{path}[/]")
    _print_record(updated)


@client.command("add-work")
@click.argument("company_id")
@click.argument("title", required=False)
@click.option("--title", "-t", "opt_title", default=None, help="Description/title of the work performed.")
@click.option(
    "--disposition",
    "-d",
    type=click.Choice(list(CLASSIFY_CHOICES), case_sensitive=False),
    default="retainer",
    show_default=True,
    help="Inside the retainer, billed at the additional rate, billed at half that rate, or unclassified.",
)
@click.option("--hours", default=None, type=str, help="Hours worked. Required for additional and discount.")
@click.option("--id", "item_id", default=None, help="Slug identifier for the work item.")
def client_add_work(
    company_id: str,
    title: str | None,
    opt_title: str | None,
    disposition: str,
    hours: str | None,
    item_id: str | None,
) -> None:
    """Add a work product or extra task to a client's pending invoice."""
    from src.cli.invoices import handle_add_work

    handle_add_work(company_id, title, opt_title, disposition, hours, item_id)


@client.command("workproduct")
@click.argument("company_id")
@click.argument("title", required=False)
@click.option("--title", "-t", "opt_title", default=None, help="Description/title of the work performed.")
@click.option(
    "--disposition",
    "-d",
    type=click.Choice(list(CLASSIFY_CHOICES), case_sensitive=False),
    default="retainer",
    show_default=True,
    help="Inside the retainer, billed at the additional rate, billed at half that rate, or unclassified.",
)
@click.option("--hours", default=None, type=str, help="Hours worked. Required for additional and discount.")
@click.option("--id", "item_id", default=None, help="Slug identifier for the work item.")
def client_workproduct(
    company_id: str,
    title: str | None,
    opt_title: str | None,
    disposition: str,
    hours: str | None,
    item_id: str | None,
) -> None:
    """Alias for add-work: record a work product on a client's pending invoice."""
    from src.cli.invoices import handle_add_work

    handle_add_work(company_id, title, opt_title, disposition, hours, item_id)


from src.cli.invoices import invoice as invoice_group
client.add_command(invoice_group)
