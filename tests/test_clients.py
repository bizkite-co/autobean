from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.invoice.clients import (
    AddedWorkItem,
    Agreement,
    AgreementDirectory,
    BillingCadence,
    ClientCompany,
    ClientContact,
    ClientDirectory,
    IncludedService,
    InvoiceRoute,
    RegularWorkItem,
    WorkDisposition,
    draft_retainer_invoice,
    mail_recipients,
)

REGULAR = (
    "Weekly end-to-end tests suite execution.",
    "Automate Daily DB backups.",
    "Automate UAT EC2 Promotion as a deployment.",
    "Automate detailed daily tests.",
    "Linux OS upgrade from sunsetted version to LTS.",
    "Regular system maintenance.",
    "Uptime monitoring.",
    "System anomaly detection monitoring.",
)
USER_SUPPORT = "User maintenance support."
CAMPAIGN_PREP = "Prep site readiness plan for upcoming marketing campaign."


def higginbotham() -> tuple[ClientCompany, Agreement, list[AddedWorkItem]]:
    company = ClientCompany(
        id="higginbotham",
        name="Higginbotham",
        cocli_domain="higginbotham.net",
        contacts=[
            ClientContact(
                id="vendor-payables",
                name="Vendor Payables",
                email="vendorpayables@higginbotham.net",
                role="Accounts Payable",
                invoice_route=InvoiceRoute.to,
            ),
            ClientContact(
                id="agerber",
                email="agerber@higginbotham.net",
                invoice_route=InvoiceRoute.cc,
            ),
        ],
    )
    agreement = Agreement(
        id="higginbotham-retainer",
        company_id="higginbotham",
        cadence=BillingCadence.monthly,
        fee=Decimal("2000"),
        included_hours=Decimal("10"),
        additional_hourly_rate=Decimal("150"),
        included_services=[IncludedService(id="regular-maintenance", title="Regular maintenance")],
        regular_work=[
            RegularWorkItem(id=f"regular-{index}", title=title, service_id="regular-maintenance")
            for index, title in enumerate(REGULAR, start=1)
        ],
    )
    added = [
        AddedWorkItem(id="user-support", title=USER_SUPPORT),
        AddedWorkItem(id="campaign-prep", title=CAMPAIGN_PREP),
    ]
    return company, agreement, added


def test_higginbotham_agreement_and_recipients() -> None:
    company, agreement, added = higginbotham()
    recipients = mail_recipients(company)

    assert agreement.cadence == BillingCadence.monthly
    assert agreement.fee == Decimal("2000")
    assert agreement.included_hours == Decimal("10")
    assert agreement.additional_hourly_rate == Decimal("150")
    assert agreement.included_services[0].title == "Regular maintenance"
    assert [item.title for item in agreement.regular_work] == list(REGULAR)
    assert [item.title for item in added] == [USER_SUPPORT, CAMPAIGN_PREP]
    assert recipients.to == ["vendorpayables@higginbotham.net"]
    assert recipients.cc == ["agerber@higginbotham.net"]
    assert company.cocli_domain == "higginbotham.net"


def test_unclassified_added_work_is_not_billed() -> None:
    company, agreement, added = higginbotham()
    with pytest.raises(ValueError, match="classify added work"):
        draft_retainer_invoice(
            company,
            agreement,
            added,
            invoice_id="1062",
            issue_date=date(2026, 10, 31),
            due_date=date(2026, 11, 30),
        )


def test_retainer_absorbs_one_add_and_bills_the_other() -> None:
    company, agreement, added = higginbotham()
    added[0].disposition = WorkDisposition.retainer
    added[1].disposition = WorkDisposition.additional
    added[1].hours = Decimal("2")

    invoice = draft_retainer_invoice(
        company,
        agreement,
        added,
        invoice_id="1062",
        issue_date=date(2026, 10, 31),
        due_date=date(2026, 11, 30),
    )

    assert invoice.client_email == "vendorpayables@higginbotham.net"
    assert invoice.line_items[0].unit_price == Decimal("2000")
    assert invoice.line_items[0].product == "Retainer"
    assert USER_SUPPORT in invoice.line_items[0].description
    assert "Weekly end-to-end tests suite execution." in invoice.line_items[0].description
    assert CAMPAIGN_PREP not in invoice.line_items[0].description
    assert invoice.line_items[1].quantity == Decimal("2")
    assert invoice.line_items[1].unit_price == Decimal("150")
    assert invoice.line_items[1].total == Decimal("300")
    assert invoice.subtotal == Decimal("2300")


def test_additional_work_needs_hours() -> None:
    company, agreement, added = higginbotham()
    added[0].disposition = WorkDisposition.retainer
    added[1].disposition = WorkDisposition.additional
    with pytest.raises(ValueError, match="needs hours"):
        draft_retainer_invoice(
            company,
            agreement,
            added,
            invoice_id="1062",
            issue_date=date(2026, 10, 31),
            due_date=date(2026, 11, 30),
        )


def test_regular_work_must_belong_to_an_included_service() -> None:
    with pytest.raises(ValidationError, match="included service"):
        Agreement(
            id="loose",
            company_id="higginbotham",
            cadence=BillingCadence.monthly,
            fee=Decimal("2000"),
            included_hours=Decimal("10"),
            additional_hourly_rate=Decimal("150"),
            included_services=[IncludedService(id="regular-maintenance", title="Regular maintenance")],
            regular_work=[RegularWorkItem(id="other", title="Something else", service_id="not-in-contract")],
        )


def test_directories_are_protocols() -> None:
    company, agreement, _added = higginbotham()

    class Directory:
        def get_company(self, company_id: str) -> ClientCompany:
            assert company_id == "higginbotham"
            return company

        def get_agreement(self, company_id: str) -> Agreement:
            assert company_id == "higginbotham"
            return agreement

    directory = Directory()
    assert isinstance(directory, ClientDirectory)
    assert isinstance(directory, AgreementDirectory)
    assert directory.get_company("higginbotham").name == "Higginbotham"
