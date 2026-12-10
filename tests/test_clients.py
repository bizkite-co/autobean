from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.invoice.client_store import TomlClientDirectory
from src.invoice.clients import (
    AddedWorkItem,
    Agreement,
    AgreementDirectory,
    BillingCadence,
    ClientCompany,
    ClientDirectory,
    ClientRecord,
    IncludedService,
    RegularWorkItem,
    Reimbursement,
    WorkDisposition,
    draft_client_invoice,
    draft_retainer_invoice,
    mail_recipients,
    mark_reimbursements_billed,
)
from src.invoice.models import Invoice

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


def acme() -> tuple[ClientCompany, Agreement, list[AddedWorkItem]]:
    record = TomlClientDirectory().load("acme")
    return record.company, record.agreement, record.added


def test_client_email_opening_is_copied_onto_the_invoice() -> None:
    company, agreement, added = acme()
    assert company.email_opening.startswith("Please confirm that you received this invoice.")
    invoice = draft_retainer_invoice(
        company,
        agreement,
        [],
        invoice_id="1064",
        issue_date=date(2026, 12, 15),
        due_date=date(2027, 1, 1),
    )
    assert invoice.opening == company.email_opening


def test_acme_agreement_and_recipients() -> None:
    company, agreement, added = acme()
    recipients = mail_recipients(company)

    assert agreement.cadence == BillingCadence.monthly
    assert agreement.fee == Decimal("2000")
    assert agreement.included_hours == Decimal("10")
    assert agreement.additional_hourly_rate == Decimal("150")
    assert agreement.included_services[0].title == "Regular maintenance"
    assert [item.title for item in agreement.regular_work] == list(REGULAR)
    assert recipients.to == ["billing@example.com"]
    assert recipients.cc == ["ap@example.com"]
    assert company.cocli_domain == "example.com"

    # Verify added work items if present in archived invoice (paid/ or sent/)
    archive_path = TomlClientDirectory().root / "acme" / "invoices" / "paid" / "2026" / "1062.toml"
    if not archive_path.is_file():
        archive_path = TomlClientDirectory().root / "acme" / "invoices" / "sent" / "2026" / "1062.toml"
    if archive_path.is_file():
        import tomllib

        archived_data = tomllib.loads(archive_path.read_text(encoding="utf-8"))
        archived_titles = [item["title"] for item in archived_data.get("added", [])]
        assert USER_SUPPORT in archived_titles
        assert CAMPAIGN_PREP in archived_titles
    assert isinstance(added, list)


def test_unclassified_added_work_is_not_billed() -> None:
    company, agreement, _ = acme()
    unclassified = [AddedWorkItem(id="work-1", title="Some unclassified work", disposition=None)]
    with pytest.raises(ValueError, match="classify added work"):
        draft_retainer_invoice(
            company,
            agreement,
            unclassified,
            invoice_id="1062",
            issue_date=date(2026, 10, 31),
            due_date=date(2026, 11, 30),
        )


def test_retainer_absorbs_one_add_and_bills_the_other() -> None:
    company, agreement, _ = acme()
    added = [
        AddedWorkItem(id="user-support", title=USER_SUPPORT, disposition=WorkDisposition.retainer),
        AddedWorkItem(id="campaign-prep", title=CAMPAIGN_PREP, disposition=WorkDisposition.additional, hours=Decimal("2")),
    ]

    invoice = draft_retainer_invoice(
        company,
        agreement,
        added,
        invoice_id="1062",
        issue_date=date(2026, 10, 31),
        due_date=date(2026, 11, 30),
    )

    assert invoice.client_email == "billing@example.com"
    assert invoice.line_items[0].unit_price == Decimal("2000")
    assert invoice.line_items[0].product == "Retainer"
    assert USER_SUPPORT in invoice.line_items[0].description
    assert "Weekly end-to-end tests suite execution." in invoice.line_items[0].description
    assert CAMPAIGN_PREP not in invoice.line_items[0].description
    assert invoice.line_items[1].quantity == Decimal("2")
    assert invoice.line_items[1].unit_price == Decimal("150")
    assert invoice.line_items[1].total == Decimal("300")
    assert invoice.line_items[1].description == CAMPAIGN_PREP
    assert invoice.subtotal == Decimal("2300")


def test_retainer_hours_are_listed_against_the_included_hours() -> None:
    company, agreement, _ = acme()
    added = [
        AddedWorkItem(
            id="certs",
            title="Certificate automation",
            disposition=WorkDisposition.retainer,
            hours=Decimal("5"),
        ),
        AddedWorkItem(
            id="overhead",
            title="Monthly overhead",
            disposition=WorkDisposition.retainer,
            hours=Decimal("1"),
        ),
        AddedWorkItem(
            id="extra",
            title="Hardening",
            disposition=WorkDisposition.additional,
            hours=Decimal("7"),
        ),
    ]
    invoice = draft_retainer_invoice(
        company,
        agreement,
        added,
        invoice_id="1063",
        issue_date=date(2026, 11, 15),
        due_date=date(2026, 12, 1),
        service_period="February 2027",
    )
    description = invoice.line_items[0].description
    assert "Included hours used: 6 hours of 10 hours." in description
    assert "* Certificate automation — 5 hours" in description
    assert "* Monthly overhead — 1 hour" in description
    assert invoice.line_items[0].total == Decimal("2000")
    assert invoice.line_items[1].quantity == Decimal("7")
    assert invoice.subtotal == Decimal("3050")


def test_additional_description_is_the_invoice_detail() -> None:
    company, agreement, _ = acme()
    detail = "This outage is why the later hardening is on this invoice."
    added = [
        AddedWorkItem(
            id="incident",
            title="Incident response",
            description=detail,
            disposition=WorkDisposition.additional,
            hours=Decimal("3"),
        )
    ]
    invoice = draft_retainer_invoice(
        company,
        agreement,
        added,
        invoice_id="1063",
        issue_date=date(2026, 11, 15),
        due_date=date(2026, 12, 1),
    )
    assert invoice.line_items[1].product == "Incident response"
    assert invoice.line_items[1].description == detail
    assert invoice.line_items[1].total == Decimal("450")


def test_discount_bills_recorded_hours_at_half_the_additional_rate() -> None:
    company, agreement, _ = acme()
    added = [
        AddedWorkItem(
            id="cutover",
            title="Production cutover",
            description="Twenty hours of host rollout.",
            disposition=WorkDisposition.discount,
            hours=Decimal("20"),
        )
    ]
    invoice = draft_retainer_invoice(
        company,
        agreement,
        added,
        invoice_id="1064",
        issue_date=date(2026, 12, 15),
        due_date=date(2027, 1, 1),
    )
    line = invoice.line_items[1]
    assert line.quantity == Decimal("20")
    assert line.unit_price == agreement.additional_hourly_rate * Decimal("0.5")
    assert line.total == Decimal("1500")
    assert "Billed at 50% of the standard rate." in line.description
    assert "Twenty hours of host rollout." in line.description
    assert invoice.subtotal == Decimal("3500")


def test_discount_work_needs_hours() -> None:
    company, agreement, _ = acme()
    added = [
        AddedWorkItem(id="cutover", title="Production cutover", disposition=WorkDisposition.discount),
    ]
    with pytest.raises(ValueError, match="needs hours"):
        draft_retainer_invoice(
            company,
            agreement,
            added,
            invoice_id="1064",
            issue_date=date(2026, 12, 15),
            due_date=date(2027, 1, 1),
        )


def test_additional_work_needs_hours() -> None:
    company, agreement, _ = acme()
    added = [
        AddedWorkItem(id="user-support", title=USER_SUPPORT, disposition=WorkDisposition.retainer),
        AddedWorkItem(id="campaign-prep", title=CAMPAIGN_PREP, disposition=WorkDisposition.additional),
    ]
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
            company_id="acme",
            cadence=BillingCadence.monthly,
            fee=Decimal("2000"),
            included_hours=Decimal("10"),
            additional_hourly_rate=Decimal("150"),
            included_services=[IncludedService(id="regular-maintenance", title="Regular maintenance")],
            regular_work=[RegularWorkItem(id="other", title="Something else", service_id="not-in-contract")],
        )


def test_directories_are_protocols() -> None:
    company, agreement, _added = acme()

    class Directory:
        def get_company(self, company_id: str) -> ClientCompany:
            assert company_id == "acme"
            return company

        def get_agreement(self, company_id: str) -> Agreement:
            assert company_id == "acme"
            return agreement

    directory = Directory()
    assert isinstance(directory, ClientDirectory)
    assert isinstance(directory, AgreementDirectory)
    assert directory.get_company("acme").name == "Acme"


def test_ups_stays_off_the_invoice_until_tax_is_known() -> None:
    record = TomlClientDirectory().load("acme")
    record = record.model_copy(update={"added": []})
    if not record.reimbursements:
        record = record.model_copy(
            update={
                "reimbursements": [
                    Reimbursement(
                        id="cyberpower-cp1500pfclcd",
                        title="CyberPower CP1500PFCLCD PFC Sinewave UPS",
                        description="Power reliability for Acme Raspberry PI 5 scraper-worker and loaned NUC13 scraper-worker and scheduler.",
                        amount=Decimal("239.95"),
                        tax=Decimal("18.60"),
                        tax_estimated=True,
                        shipping=Decimal("0.00"),
                        vendor="Amazon",
                        url="https://www.amazon.com/dp/B00429N19W",
                    )
                ]
            }
        )

    def draft(source: ClientRecord) -> Invoice:
        return draft_client_invoice(
            source,
            invoice_id="1062",
            issue_date=date(2026, 10, 31),
            due_date=date(2026, 11, 30),
        )

    invoice = draft(record)
    ups = invoice.line_items[-1]
    assert ups.product == "CyberPower CP1500PFCLCD PFC Sinewave UPS"
    assert ups.total == Decimal("258.55")
    assert "estimated tax $18.60" in ups.description
    assert "Shipping $0.00" in ups.description
    assert "https://www.amazon.com/dp/B00429N19W" in ups.description

    without_tax = record.model_copy(
        update={"reimbursements": [record.reimbursements[0].model_copy(update={"tax": None})]}
    )
    with pytest.raises(ValueError, match="needs tax"):
        draft(without_tax)

    sent = mark_reimbursements_billed(record, {"cyberpower-cp1500pfclcd"})
    again = draft(sent)
    assert [item.product for item in again.line_items] == ["Retainer"]
