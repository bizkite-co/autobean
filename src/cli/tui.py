"""Textual terminal UI for Autobean.

Modularized on top of the InvoiceManager Protocol.
"""

from __future__ import annotations

from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.widgets import Button, DataTable, Footer, Header, Label, Static, TabPane, TabbedContent

from src.invoice.client_store import TomlClientDirectory
from src.invoice.service import DefaultInvoiceManager, InvoiceManager
from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_MAIL_TRANSPORT, INVOICE_TEST_TO_EMAIL

COMMANDS = (
    ("plaid", "Sync transactions from Plaid"),
    ("import", "Import a Chase or Amex CSV"),
    ("run", "Sync Plaid and import inbox CSVs"),
    ("check", "Validate the ledger with bean-check"),
    ("invoice new", "Create next sequential pending invoice"),
    ("invoice list", "List registered invoices with statuses"),
    ("invoice mark-sent", "Move invoice to sent/ and archive PDF"),
    ("invoice mark-paid", "Move invoice to paid/ and close AR"),
    ("send-test", "Email invoice to configured test recipient"),
    ("mail-audit", "Trace sent invoice in Exchange Online"),
    ("client", "Create and classify client descriptors"),
    ("tui", "Open this terminal UI"),
)


def command_table() -> Table:
    table = Table(title="CLI Reference", box=None, pad_edge=False)
    table.add_column("Command", style="bold cyan")
    table.add_column("Does")
    for name, summary in COMMANDS:
        table.add_row(f"ab {name}", summary)
    return table


class AutobeanApp(App[None]):
    """Interactive Textual UI for Autobean."""

    TITLE = "autobean"
    BINDINGS = [
        Binding("q", "quit", "Quit", show=True),
        Binding("r", "refresh_all", "Refresh", show=True),
        Binding("p", "mark_paid", "Mark Paid", show=True),
        Binding("s", "mark_sent", "Mark Sent", show=True),
    ]

    CSS = """
    Screen {
        background: $surface;
    }
    #invoices-table, #clients-table {
        height: 1fr;
        margin: 1 0;
    }
    .action-bar {
        height: auto;
        margin-bottom: 1;
    }
    .action-btn {
        margin-right: 1;
    }
    #status-label {
        color: $accent;
        padding: 0 1;
    }
    #overview-pane {
        padding: 1 2;
    }
    """

    def __init__(self, invoice_manager: InvoiceManager | None = None) -> None:
        super().__init__()
        self.invoice_manager: InvoiceManager = invoice_manager or DefaultInvoiceManager()
        self.client_store = TomlClientDirectory()

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="tabs"):
            with TabPane("Invoices", id="tab-invoices"):
                with Vertical():
                    with Horizontal(classes="action-bar"):
                        yield Button("Mark Paid (p)", id="btn-paid", variant="success", classes="action-btn")
                        yield Button("Mark Sent (s)", id="btn-sent", variant="primary", classes="action-btn")
                        yield Button("Refresh (r)", id="btn-refresh", variant="default", classes="action-btn")
                        yield Label("", id="status-label")
                    yield DataTable(id="invoices-table")
            with TabPane("Clients", id="tab-clients"):
                yield DataTable(id="clients-table")
            with TabPane("Overview & Config", id="tab-overview"):
                with Container(id="overview-pane"):
                    yield Static(
                        Panel(
                            Text.assemble(
                                ("Invoices are sent from ", ""),
                                (INVOICE_FROM_EMAIL, "bold"),
                                ("\nTest recipient: ", ""),
                                (INVOICE_TEST_TO_EMAIL, "bold"),
                                ("\nMail transport: ", ""),
                                (INVOICE_MAIL_TRANSPORT, "bold"),
                            ),
                            title="Invoice",
                            border_style="cyan",
                        ),
                        id="invoice",
                    )
                    yield Static(command_table(), id="commands")
        yield Footer()

    def on_mount(self) -> None:
        inv_table = self.query_one("#invoices-table", DataTable)
        inv_table.cursor_type = "row"
        inv_table.add_columns(
            "Invoice #",
            "Period",
            "Issue Date",
            "Due Date",
            "Amount",
            "Status",
            "Path",
        )

        cli_table = self.query_one("#clients-table", DataTable)
        cli_table.cursor_type = "row"
        cli_table.add_columns(
            "Company ID",
            "Name",
            "Cadence",
            "Fee",
            "Billing Email",
        )

        self.refresh_all()

    def refresh_all(self) -> None:
        self.refresh_invoices()
        self.refresh_clients()

    def refresh_invoices(self) -> None:
        inv_table = self.query_one("#invoices-table", DataTable)
        inv_table.clear()
        entries = self.invoice_manager.list_invoices()
        for e in entries:
            style = "bold green" if e.status == "paid" else ("bold cyan" if e.status == "sent" else "bold yellow")
            inv_table.add_row(
                Text(e.invoice_id, style="bold"),
                e.period,
                str(e.issue_date),
                str(e.due_date),
                f"${e.amount:,.2f}",
                Text(e.status, style=style),
                Text(e.file_path, style="dim"),
                key=e.invoice_id,
            )

    def refresh_clients(self) -> None:
        cli_table = self.query_one("#clients-table", DataTable)
        cli_table.clear()
        for cid in self.client_store.list_ids():
            try:
                rec = self.client_store.load(cid)
                billing_email = rec.company.contacts[0].email if rec.company.contacts else ""
                cli_table.add_row(
                    rec.company.id,
                    rec.company.name,
                    rec.agreement.cadence.value,
                    f"${rec.agreement.fee:,.2f}",
                    billing_email,
                )
            except Exception:
                continue

    def _get_selected_invoice_id(self) -> str | None:
        inv_table = self.query_one("#invoices-table", DataTable)
        if inv_table.row_count == 0 or inv_table.cursor_row is None:
            return None
        row_key = inv_table.coordinate_to_cell_key(Coordinate(inv_table.cursor_row, 0)).row_key
        return str(row_key.value) if row_key else None

    def action_refresh_all(self) -> None:
        self.refresh_all()
        status = self.query_one("#status-label", Label)
        status.update("Refreshed invoice and client data.")

    def action_mark_paid(self) -> None:
        inv_id = self._get_selected_invoice_id()
        status = self.query_one("#status-label", Label)
        if not inv_id:
            status.update("No invoice selected.")
            return

        # Find company for invoice
        entries = self.invoice_manager.list_invoices()
        matching = [e for e in entries if e.invoice_id == inv_id]
        if not matching:
            status.update(f"Invoice {inv_id} not found.")
            return

        # Derive company from path or search
        path = matching[0].file_path
        # For our clients, test against registered clients
        company_id = "higginbotham"
        for cid in self.client_store.list_ids():
            client_entries = self.invoice_manager.list_invoices(cid)
            if any(e.invoice_id == inv_id for e in client_entries):
                company_id = cid
                break

        try:
            self.invoice_manager.mark_paid(company_id, inv_id)
            self.refresh_invoices()
            status.update(f"Invoice #{inv_id} marked as paid.")
        except Exception as exc:
            status.update(f"Error marking paid: {exc}")

    def action_mark_sent(self) -> None:
        inv_id = self._get_selected_invoice_id()
        status = self.query_one("#status-label", Label)
        if not inv_id:
            status.update("No invoice selected.")
            return

        company_id = "higginbotham"
        for cid in self.client_store.list_ids():
            client_entries = self.invoice_manager.list_invoices(cid)
            if any(e.invoice_id == inv_id for e in client_entries):
                company_id = cid
                break

        try:
            self.invoice_manager.mark_sent(company_id, inv_id)
            self.refresh_invoices()
            status.update(f"Invoice #{inv_id} marked as sent.")
        except Exception as exc:
            status.update(f"Error marking sent: {exc}")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-paid":
            self.action_mark_paid()
        elif event.button.id == "btn-sent":
            self.action_mark_sent()
        elif event.button.id == "btn-refresh":
            self.action_refresh_all()
