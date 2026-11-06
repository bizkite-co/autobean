"""Textual terminal UI for Autobean.

Modularized on top of the LedgerService and InvoiceManager Protocols, following verkit conventions:
- vim-style navigation (verkit.keys.VIM_BINDINGS)
- shared theme (verkit.theme.DEFAULT)
- keyboard-driven keymaps, no buttons
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import CommandPalette, Hit, Hits, Provider
from textual.containers import Container, Vertical
from textual.coordinate import Coordinate
from textual.events import Key
from textual.widgets import DataTable, Footer, Header, Input, Label, Static, TabPane, TabbedContent
from verkit.keys import VIM_BINDINGS
from verkit.theme import DEFAULT as theme

from src.bank.service import BankConnectionManager, DefaultBankConnectionService
from src.cli.ledger import _format_transaction_accounts, _format_transaction_amount
from src.cli.plaid import run_plaid_sync
from src.invoice.client_store import TomlClientDirectory
from src.invoice.reports import generate_invoice_summary
from src.invoice.service import DefaultInvoiceManager, InvoiceManager
from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_MAIL_TRANSPORT, INVOICE_TEST_TO_EMAIL
from src.ledger.service import DefaultLedgerService, LedgerFilter, LedgerService
from src.models.transaction import Transaction

COMMANDS = (
    ("ledger", "View transactions and query history"),
    ("ledger balances", "Show account balances across the ledger"),
    ("plaid sync", "Sync transactions from Plaid bank accounts"),
    ("plaid connect", "Connect bank account via Plaid Link"),
    ("plaid reconnect", "Resolve ITEM_LOGIN_REQUIRED in update mode"),
    ("plaid accounts", "List configured bank accounts & mappings"),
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
    table = Table(
        title="CLI Reference",
        box=theme.table_box,
        padding=theme.table_padding,
        pad_edge=False,
    )
    table.add_column("Command", style="bold cyan")
    table.add_column("Does")
    for name, summary in COMMANDS:
        table.add_row(f"ab {name}", summary)
    return table


class VimDataTable(DataTable[Any]):
    """DataTable with canonical vim key bindings and scrolling behavior."""

    BINDINGS = [
        *DataTable.BINDINGS,
        *[(k, a, d) for k, a, d in VIM_BINDINGS if a != "quit"],
    ]

    def action_scroll_end(self) -> None:
        self.action_scroll_bottom()

    def action_scroll_home(self) -> None:
        self.action_scroll_top()


class AutobeanCommandProvider(Provider):
    """Command palette provider for Autobean actions."""

    async def search(self, query: str) -> Hits:
        app = self.app
        if not isinstance(app, AutobeanApp):
            return
        matcher = self.matcher(query)

        commands: list[tuple[str, Callable[[], Any], str]] = [
            ("Switch to Ledger Tab", lambda: app.action_switch_tab("tab-ledger"), "Switch view to General Ledger transactions"),
            ("Filter Ledger Transactions", app.action_focus_filter, "Focus the filter input in the Ledger tab"),
            ("Toggle Transaction Postings", app.action_inspect_transaction, "Show multi-leg double entry postings"),
            ("Sync Plaid Bank Transactions", app.action_sync_plaid, "Fetch latest transactions from connected bank feeds"),
            ("Connect Bank Account (Plaid Link)", app.action_connect_bank, "Open browser to connect a bank account via Plaid Link"),
            ("Connect Sandbox Bank (Instant)", app.action_connect_sandbox, "Instantly generate and connect a test sandbox bank"),
            ("Reconnect Bank Account", app.action_reconnect_bank, "Re-authenticate an expired bank account in update mode"),
            ("Refresh All Data", app.action_refresh_all, "Reload ledger transactions, invoices, and clients"),
            ("Mark Selected Invoice as Paid", app.action_mark_paid, "Transition selected invoice to paid/ and record payment"),
            ("Mark Selected Invoice as Sent", app.action_mark_sent, "Transition selected invoice to sent/ and archive PDF"),
            ("Process Due Invoices", app.action_process_due, "Send all pending invoices whose issue date is due"),
            ("Send Test Invoice", app.action_send_test, "Dispatch test email for selected invoice to test recipient"),
            ("Switch to Invoices Tab", lambda: app.action_switch_tab("tab-invoices"), "Switch view to Invoices table"),
            ("Switch to Clients Tab", lambda: app.action_switch_tab("tab-clients"), "Switch view to Clients table"),
            ("Switch to Overview & Config Tab", lambda: app.action_switch_tab("tab-overview"), "Switch view to Overview and CLI reference"),
            ("Quit Autobean", app.action_quit, "Exit the terminal UI"),
        ]

        for name, callback, help_text in commands:
            score = matcher.match(name)
            if score > 0:
                yield Hit(score, matcher.highlight(name), callback, help=help_text)


class AutobeanApp(App[None]):
    """Interactive Textual UI for Autobean.
    
    Fully text-based and keyboard-driven, incorporating verkit VIM_BINDINGS.
    """

    TITLE = "autobean"
    COMMANDS = App.COMMANDS | {AutobeanCommandProvider}
    BINDINGS = [
        *VIM_BINDINGS,
        Binding("1", "tab_ledger", "Ledger", show=True),
        Binding("2", "tab_invoices", "Invoices", show=True),
        Binding("3", "tab_clients", "Clients", show=True),
        Binding("4", "tab_overview", "Overview", show=True),
        Binding("/", "focus_filter", "Filter", show=True),
        Binding("enter", "inspect_transaction", "Inspect", show=True),
        Binding("p", "mark_paid", "Mark Paid", show=True),
        Binding("s", "mark_sent", "Mark Sent", show=True),
        Binding("d", "process_due", "Process Due", show=True),
        Binding("t", "send_test", "Send Test", show=True),
        Binding("r", "refresh_all", "Refresh", show=True),
        Binding("ctrl+p", "command_palette", "Commands", show=True),
    ]

    CSS = """
    Screen {
        background: $surface;
    }
    #ledger-table, #invoices-table, #clients-table {
        height: 1fr;
        margin: 0 0 1 0;
    }
    #ledger-filter {
        margin: 0 0 1 0;
        border: none;
        background: $surface-lighten-1;
    }
    #ledger-status {
        color: $accent;
        padding: 0 1;
        height: 1;
    }
    #ledger-detail-pane {
        height: auto;
        max-height: 12;
        padding: 0 1;
        margin-bottom: 1;
        display: none;
        background: $surface-darken-1;
    }
    #ledger-detail-pane.visible {
        display: block;
    }
    #summary-banner {
        padding: 0 1;
        margin-bottom: 0;
        text-style: bold;
    }
    #status-label {
        color: $accent;
        padding: 0 1;
        height: 1;
    }
    #overview-pane {
        padding: 1 2;
    }
    """

    def __init__(
        self,
        invoice_manager: InvoiceManager | None = None,
        ledger_service: LedgerService | None = None,
        bank_service: BankConnectionManager | None = None,
    ) -> None:
        super().__init__()
        self.invoice_manager: InvoiceManager = invoice_manager or DefaultInvoiceManager()
        self.ledger_service: LedgerService = ledger_service or DefaultLedgerService()
        self.bank_service: BankConnectionManager | None = bank_service
        self.client_store = TomlClientDirectory()
        self._ledger_transactions: list[Transaction] = []

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="tabs"):
            with TabPane("Ledger [1]", id="tab-ledger"):
                with Vertical():
                    yield Input(placeholder="Type to filter transactions... (/ to focus, Esc or Enter to return)", id="ledger-filter")
                    yield Label("", id="ledger-status")
                    yield VimDataTable(id="ledger-table")
                    yield Static("", id="ledger-detail-pane")
            with TabPane("Invoices [2]", id="tab-invoices"):
                with Vertical():
                    yield Static("", id="summary-banner")
                    yield Label("", id="status-label")
                    yield VimDataTable(id="invoices-table")
            with TabPane("Clients [3]", id="tab-clients"):
                yield VimDataTable(id="clients-table")
            with TabPane("Overview & Config [4]", id="tab-overview"):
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
                            title="Invoice Config",
                            box=theme.panel_box,
                            border_style="cyan",
                        ),
                        id="invoice",
                    )
                    yield Static("", id="bank-connections")
                    yield Static(command_table(), id="commands")
        yield Footer()

    def on_mount(self) -> None:
        leg_table = self.query_one("#ledger-table", VimDataTable)
        leg_table.cursor_type = "row"
        leg_table.add_columns(
            "Date",
            "Payee",
            "Narration",
            "Accounts",
            "Amount",
        )

        inv_table = self.query_one("#invoices-table", VimDataTable)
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

        cli_table = self.query_one("#clients-table", VimDataTable)
        cli_table.cursor_type = "row"
        cli_table.add_columns(
            "Company ID",
            "Name",
            "Cadence",
            "Fee",
            "Billing Email",
        )

        self.refresh_all()
        leg_table.focus()

    def refresh_all(self) -> None:
        self.refresh_ledger()
        self.refresh_invoices()
        self.refresh_clients()
        self.refresh_bank_overview()

    def refresh_bank_overview(self) -> None:
        try:
            from src.bank.store import AccountsStore

            accounts = AccountsStore().load_accounts()
            if not accounts:
                panel_content = Text("No bank accounts connected yet.\nRun 'ab plaid connect' or use Command Palette to connect.", style="dim")
            else:
                lines: list[str] = []
                for acc in accounts:
                    inst = acc.get("institution_name", "Bank Feed")
                    token = acc.get("access_token", "")
                    masked = f"{token[:12]}...{token[-4:]}" if len(token) > 16 else token
                    mappings = acc.get("account_ids", {})
                    mapping_desc = ", ".join(f"{aid[:6]}→{b_acct}" for aid, b_acct in mappings.items()) if mappings else "no mappings"
                    lines.append(f"• {inst} ({masked}): {mapping_desc}")
                panel_content = Text("\n".join(lines))
            self.query_one("#bank-connections", Static).update(
                Panel(panel_content, title="Connected Bank Feeds (Plaid)", box=theme.panel_box, border_style="cyan")
            )
        except Exception:
            pass

    def refresh_ledger(self, query: str | None = None) -> None:
        leg_table = self.query_one("#ledger-table", VimDataTable)
        leg_table.clear()
        filter_spec = LedgerFilter(query=query) if query else None
        self._ledger_transactions = self.ledger_service.get_transactions(filter_spec)

        for idx, txn in enumerate(self._ledger_transactions):
            leg_table.add_row(
                txn.date.isoformat(),
                txn.payee or "—",
                txn.narration or "—",
                Text(_format_transaction_accounts(txn), style="dim"),
                _format_transaction_amount(txn),
                key=str(idx),
            )

        status = self.query_one("#ledger-status", Label)
        filter_msg = f" matching '{query}'" if query else ""
        status.update(f"{len(self._ledger_transactions)} transaction(s){filter_msg}")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "ledger-filter":
            self.refresh_ledger(query=event.value.strip() or None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "ledger-filter":
            self.query_one("#ledger-table", VimDataTable).focus()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "ledger-table":
            self.action_inspect_transaction()

    def on_key(self, event: Key) -> None:
        if event.key == "escape":
            filter_input = self.query_one("#ledger-filter", Input)
            if filter_input.has_focus:
                self.query_one("#ledger-table", VimDataTable).focus()
                event.prevent_default()
                event.stop()

    def refresh_invoices(self) -> None:
        inv_table = self.query_one("#invoices-table", VimDataTable)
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
        cli_table = self.query_one("#clients-table", VimDataTable)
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
        inv_table = self.query_one("#invoices-table", VimDataTable)
        if inv_table.row_count == 0 or inv_table.cursor_row is None:
            return None
        row_key = inv_table.coordinate_to_cell_key(Coordinate(inv_table.cursor_row, 0)).row_key
        return str(row_key.value) if row_key else None

    def action_switch_tab(self, tab_id: str) -> None:
        tabs = self.query_one(TabbedContent)
        tabs.active = tab_id
        if tab_id == "tab-ledger":
            self.query_one("#ledger-table", VimDataTable).focus()
        elif tab_id == "tab-invoices":
            self.query_one("#invoices-table", VimDataTable).focus()
        elif tab_id == "tab-clients":
            self.query_one("#clients-table", VimDataTable).focus()

    def action_tab_ledger(self) -> None:
        self.action_switch_tab("tab-ledger")

    def action_tab_invoices(self) -> None:
        self.action_switch_tab("tab-invoices")

    def action_tab_clients(self) -> None:
        self.action_switch_tab("tab-clients")

    def action_tab_overview(self) -> None:
        self.action_switch_tab("tab-overview")

    def action_focus_filter(self) -> None:
        self.action_switch_tab("tab-ledger")
        self.query_one("#ledger-filter", Input).focus()

    def action_inspect_transaction(self) -> None:
        detail_pane = self.query_one("#ledger-detail-pane", Static)
        leg_table = self.query_one("#ledger-table", VimDataTable)

        # Toggle off if currently visible
        if detail_pane.has_class("visible"):
            detail_pane.remove_class("visible")
            return

        if not self._ledger_transactions or leg_table.cursor_row is None:
            return

        idx = leg_table.cursor_row
        if 0 <= idx < len(self._ledger_transactions):
            txn = self._ledger_transactions[idx]

            table = Table(
                title=f"Postings: {txn.date} {txn.payee} - {txn.narration}",
                box=theme.table_box,
                padding=theme.table_padding,
                pad_edge=False,
            )
            table.add_column("Account", style="bold cyan")
            table.add_column("Amount", justify="right")
            table.add_column("Flag", style="dim")
            table.add_column("Metadata", style="dim")

            for p in txn.postings:
                num = p.units.number
                curr = p.units.currency
                style = "bold green" if num > 0 else "bold red" if num < 0 else "dim"
                meta_str = ", ".join(f"{k}={v}" for k, v in p.metadata.items())
                table.add_row(
                    p.account.to_string(),
                    f"[{style}]{num:,.2f} {curr}[/{style}]",
                    p.flag or "",
                    meta_str,
                )

            detail_pane.update(table)
            detail_pane.add_class("visible")

    # Vim navigation action forwarders
    def action_cursor_down(self) -> None:
        if self.focused and hasattr(self.focused, "action_cursor_down"):
            self.focused.action_cursor_down()

    def action_cursor_up(self) -> None:
        if self.focused and hasattr(self.focused, "action_cursor_up"):
            self.focused.action_cursor_up()

    def action_cursor_left(self) -> None:
        if self.focused and hasattr(self.focused, "action_cursor_left"):
            self.focused.action_cursor_left()

    def action_cursor_right(self) -> None:
        if self.focused and hasattr(self.focused, "action_cursor_right"):
            self.focused.action_cursor_right()

    def action_scroll_home(self) -> None:
        if self.focused and hasattr(self.focused, "action_scroll_home"):
            self.focused.action_scroll_home()

    def action_scroll_end(self) -> None:
        if self.focused and hasattr(self.focused, "action_scroll_end"):
            self.focused.action_scroll_end()

    def action_page_down(self) -> None:
        if self.focused and hasattr(self.focused, "action_page_down"):
            self.focused.action_page_down()

    def action_page_up(self) -> None:
        if self.focused and hasattr(self.focused, "action_page_up"):
            self.focused.action_page_up()

    def action_refresh_all(self) -> None:
        self.refresh_all()
        status = self.query_one("#status-label", Label)
        status.update("Refreshed all data.")

    def action_mark_paid(self) -> None:
        inv_id = self._get_selected_invoice_id()
        status = self.query_one("#status-label", Label)
        if not inv_id:
            status.update("No invoice selected.")
            return

        entries = self.invoice_manager.list_invoices()
        matching = [e for e in entries if e.invoice_id == inv_id]
        if not matching:
            status.update(f"Invoice {inv_id} not found.")
            return

        company_id = "higginbotham"
        for cid in self.client_store.list_ids():
            client_entries = self.invoice_manager.list_invoices(cid)
            if any(e.invoice_id == inv_id for e in client_entries):
                company_id = cid
                break

        try:
            self.invoice_manager.mark_paid(company_id, inv_id)
            self.refresh_invoices()
            self.refresh_ledger()
            status.update(f"Invoice #{inv_id} marked as paid.")
        except Exception as exc:
            status.update(f"Error marking paid: {exc}")

    def action_mark_sent(self) -> None:
        inv_id = self._get_selected_invoice_id()
        status = self.query_one("#status-label", Label)
        if not inv_id:
            status.update("No invoice selected.")
            return

        entries = self.invoice_manager.list_invoices()
        matching = [e for e in entries if e.invoice_id == inv_id]
        if not matching:
            status.update(f"Invoice {inv_id} not found.")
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

    def action_sync_plaid(self) -> None:
        status = self.query_one("#ledger-status", Label)
        try:
            run_plaid_sync()
            self.refresh_all()
            status.update("Plaid sync completed.")
        except Exception as exc:
            status.update(f"Plaid sync error: {exc}")

    def action_connect_sandbox(self) -> None:
        status = self.query_one("#ledger-status", Label)
        try:
            service = self.bank_service or DefaultBankConnectionService()
            access_token, item_id, accounts = service.create_sandbox_item()
            service.register_connected_account(
                access_token=access_token,
                item_id=item_id,
                accounts=accounts,
                institution="First Platypus Bank (Sandbox)",
            )
            self.refresh_all()
            status.update(f"Connected sandbox bank with {len(accounts)} accounts.")
        except Exception as exc:
            status.update(f"Failed to connect sandbox bank: {exc}")

    def action_connect_bank(self) -> None:
        status = self.query_one("#ledger-status", Label)
        status.update("Run 'ab plaid connect' in terminal to open Plaid Link in your browser.")

    def action_reconnect_bank(self) -> None:
        status = self.query_one("#ledger-status", Label)
        status.update("Run 'ab plaid reconnect' in terminal to re-authenticate.")
