"""Synthetic client used by tests.

Company books, invoice PDFs, and the activity log stay off the public repo.
"""

from decimal import Decimal
from pathlib import Path

from src.invoice.client_store import render_client_toml
from src.invoice.clients import (
    Agreement,
    BillingCadence,
    ClientCompany,
    ClientContact,
    ClientRecord,
    IncludedService,
    InvoiceRoute,
    RegularWorkItem,
)


def example_record() -> ClientRecord:
    """A standing agreement with the same fee shape the billing tests use."""
    company = ClientCompany(
        id="acme",
        name="Acme",
        cocli_domain="example.com",
        email_opening="Please confirm that you received this invoice.",
        bank_aliases=["ACME"],
        contacts=[
            ClientContact(
                id="billing",
                email="billing@example.com",
                name="Billing",
                invoice_route=InvoiceRoute.to,
            ),
            ClientContact(
                id="ap",
                email="ap@example.com",
                name="Accounts",
                invoice_route=InvoiceRoute.cc,
            ),
        ],
    )
    agreement = Agreement(
        id="acme-retainer",
        company_id="acme",
        cadence=BillingCadence.monthly,
        fee=Decimal("2000"),
        included_hours=Decimal("10"),
        additional_hourly_rate=Decimal("150"),
        payment_terms="Due on date specified",
        send_day=15,
        due_day=1,
        included_services=[IncludedService(id="regular-maintenance", title="Regular maintenance")],
        regular_work=[
            RegularWorkItem(id="checks", title="Weekly checks.", service_id="regular-maintenance"),
        ],
    )
    return ClientRecord(company=company, agreement=agreement)


def example_config_text() -> str:
    return render_client_toml(example_record())


def write_example_client(root: Path) -> Path:
    """Write ``root/acme/config.toml`` and return that path."""
    path = root / "acme" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(example_config_text(), encoding="utf-8")
    return path


def patch_clients_root(monkeypatch: object, root: Path) -> None:
    """Point every imported ``default_clients_dir`` at ``root``."""

    def _root() -> Path:
        return root

    for target in (
        "src.invoice.client_store.default_clients_dir",
        "src.invoice.service.default_clients_dir",
        "src.invoice.reports.default_clients_dir",
        "src.invoice.registry.default_clients_dir",
        "src.reconcile.service.default_clients_dir",
    ):
        monkeypatch.setattr(target, _root)  # type: ignore[attr-defined]
