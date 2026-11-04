"""Textual terminal UI for Autobean.

Modularized on top of the InvoiceManager Protocol.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Iterator

from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import CommandPalette, Hit, Hits, Provider
from textual.containers import Container, Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.widgets import Button, DataTable, Footer, Header, Label, Static, TabPane, TabbedContent

from src.invoice.client_store import TomlClientDirectory
from src.invoice.reports import generate_invoice_summary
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


class AutobeanCommandProvider(Provider):
    """Command palette provider for Autobean actions."""

    async def search(self, query: str) -> Hits:
        app = self.app
        if not isinstance(app, AutobeanApp):
            return
        matcher = self.matcher(query)

        commands: list[tuple[str, Callable[[], Any], str]] = [
            ("Refresh Invoices & Clients", app.action_refresh_all, "Reload invoices, client records, and summaries"),
            ("Mark Selected Invoice as Paid", app.action_mark_paid, "Transition selected invoice to paid/ and record payment"),
            ("Mark Selected Invoice as Sent", app.action_mark_sent, "Transition selected invoice to sent/ and archive PDF"),
            ("Process Due Invoices", app.action_process_due, "Send all pending invoices whose issue date is due"),
            ("Send Test Invoice", app.action_send_test, "Dispatch test email for selected invoice to test recipient"),
            ("Switch to Invoices Tab", lambda: app.action_switch_tab("tab-invoices"), "Switch view to the Invoices table"),
            ("Switch to Clients Tab", lambda: app.action_switch_tab("tab-clients"), "Switch view to the Clients table"),
            ("Switch to Overview & Config Tab", lambda: app.action_switch_tab("tab-overview"), "Switch view to Overview and CLI reference"),
            ("Quit Autobean", app.action_quit, "Exit the terminal UI"),
        ]

        for name, callback, help_text in commands:
            score = matcher.match(name)
            if score > 0:
                yield Hit(score, matcher.highlight(name), callback, help=help_text)


class AutobeanApp(App[None]):
    """Interactive Textual UI for Autobean."""

    TITLE = "autobean"
    COMMANDS = App.COMMANDS | {AutobeanCommandProvider}
    BINDINGS = [
        Binding("ctrl+p", "command_palette", "Command Palette", show=True),
        Binding("q", "quit", "Quit", show=True),
        Binding("r", "refresh_all", "Refresh", show=True),
        Binding("p", "mark_paid", "Mark Paid", show=True),
        Binding("s", "mark_sent", "Mark Sent", show=True),
        Binding("d", "process_due", "Process Due", show=True),
        Binding("t", "send_test", "Send Test", show=True),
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
    #summary-banner {
        padding: 0 1;
        margin-bottom: 1;
        text-style: bold;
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
                    yield Static("", id="summary-banner")
                    with Horizontal(classes="action-bar"):
                        yield Button("Mark Paid (p)", id="btn-paid", variant="success", classes="action-btn")
                        yield Button("Mark Sent (s)", id="btn-sent", variant="primary", classes="action-btn")
                        yield Button("Process Due (d)", id="btn-due", variant="warning", classes="action-btn")
                        yield Button("Send Test (t)", id="btn-test", variant="default", classes="action-btn")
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

        summary = generate_invoice_summary()
        banner_text = Text.assemble(
            ("Pending: ", "dim"),
            (f"${summary.total_pending:,.2f}", "bold yellow"),
            (f" ({summary.pending_count})", "dim"),
        )
        if summary.overdue_send_count > 0:
            banner_text.append(f" | 🚨 {summary.overdue_send_count} Due", style="bold red")

        banner_text.append("    ")
        banner_text.append_text(
            Text.assemble(
                ("Outstanding AR: ", "dim"),
                (f"${summary.total_outstanding:,.2f}", "bold cyan"),
                (f" ({summary.outstanding_count})", "dim"),
            )
        )
        if summary.overdue_payment_count > 0:
            banner_text.append(f" | ⚠️ {summary.overdue_payment_count} Past Due", style="bold red")

        banner_text.append("    ")
        banner_text.append_text(
            Text.assemble(
                ("Paid YTD: ", "dim"),
                (f"${summary.total_paid_ytd:,.2f}", "bold green"),
                (f" ({summary.paid_count})", "dim"),
            )
        )
        self.query_one("#summary-banner", Static).update(banner_text)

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

    def action_switch_tab(self, tab_id: str) -> None:
        tabs = self.query_one(TabbedContent)
        tabs.active = tab_id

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

    def action_process_due(self) -> None:
        status = self.query_one("#status-label", Label)
        try:
            results = self.invoice_manager.process_due_invoices()
            self.refresh_invoices()
            if results:
                status.update(f"Dispatched {len(results)} due invoice(s).")
            else:
                status.update("No pending invoices due.")
        except Exception as exc:
            status.update(f"Error processing due: {exc}")

    def action_send_test(self) -> None:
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
            from src.invoice.generator import generate_invoice_pdf
            from src.invoice.mail import client_test_invoice, send_invoice_email
            from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_TEST_TO_EMAIL

            invoice = client_test_invoice(company_id, invoice_id=inv_id, to_email=INVOICE_TEST_TO_EMAIL)
            msg_id = send_invoice_email(invoice, to_email=INVOICE_TEST_TO_EMAIL, from_email=INVOICE_FROM_EMAIL)
            status.update(f"Sent test invoice #{inv_id} to {INVOICE_TEST_TO_EMAIL} ({msg_id})")
        except Exception as exc:
            status.update(f"Error sending test: {exc}")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-paid":
            self.action_mark_paid()
        elif event.button.id == "btn-sent":
            self.action_mark_sent()
        elif event.button.id == "btn-due":
            self.action_process_due()
        elif event.button.id == "btn-test":
            self.action_send_test()
        elif event.button.id == "btn-refresh":
            self.action_refresh_all()
