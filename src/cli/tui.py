"""Textual terminal UI for Autobean.

Modularized on top of the LedgerService and InvoiceManager Protocols, following verkit conventions:
- vim-style navigation (verkit.keys.VIM_BINDINGS)
- shared theme (verkit.theme.DEFAULT)
- keyboard-driven keymaps, no buttons
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import Hit, Hits, Provider
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.events import Key
from textual.widgets import DataTable, Footer, Header, Input, Label, Static
from verkit.keys import VIM_BINDINGS
from verkit.theme import DEFAULT as theme

from src.activity import read_activity
from src.archive.service import sync_current_books, sync_summary
from src.bank.service import BankConnectionManager, DefaultBankConnectionService
from src.bank.sync_service import sync_configured_accounts
from src.books import autobean_home, book_environment, book_label, inbox_dir, prepare_account_dirs, vendors_dir
from src.browse.highlight import highlight_preview
from src.browse.station import (
    BrowseEntry,
    company_id_for,
    company_invoices_dir,
    ledger_root_for,
    list_entries,
    load_current,
    parent_dir,
    read_preview_text,
    repo_root_for,
    save_current,
)
from src.cli.clipboard import write_system_clipboard
from src.cli.ledger import (
    _format_transaction_accounts,
    _format_transaction_amount,
    account_masks,
    transaction_preview,
    transaction_preview_text,
)
from src.cli.plaid import connect_plaid_account, reconnect_plaid_account
from src.cli.tui_log import log_tui_error
from src.invoice.client_store import TomlClientDirectory
from src.invoice.reports import generate_invoice_summary
from src.invoice.service import DefaultInvoiceManager, InvoiceManager
from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_MAIL_TRANSPORT, INVOICE_TEST_TO_EMAIL
from src.ledger.service import DefaultLedgerService, LedgerFilter, LedgerService
from src.models.transaction import Transaction
from src.vendors.bills import read_bill_body


def _bill_body(txn: Transaction) -> str:
    """Saved vendor-bill text for this charge. The ledger does not store it."""
    return read_bill_body(txn.metadata.get("bill-mail", ""))


def _with_source(summary: str, path: Path, *, source_first: bool) -> str | Content:
    """The file with syntax highlighting, plus the plain-text invoice summary."""
    source = highlight_preview(path)
    if isinstance(source, str):
        return f"{summary}\n\n{source}" if source else summary
    if source_first:
        return source.append(f"\n\n{summary}")
    return Content(summary).append("\n\n").append(source)


def sandbox_plaid_account_ids() -> set[str]:
    """Plaid account ids that belong to a sandbox item, not a production bank."""
    try:
        from src.bank.store import AccountsStore

        items = AccountsStore().load_accounts()
    except Exception:
        return set()
    ids: set[str] = set()
    for item in items:
        institution = str(item.get("institution_name") or "")
        details = item.get("account_details") or []
        sandbox = "sandbox" in institution.lower() or any(
            str(detail.get("mask") or "") == "0000" and str(detail.get("name") or "").startswith("Plaid ")
            for detail in details
        )
        if not sandbox:
            continue
        ids.update(str(account_id) for account_id in (item.get("account_ids") or {}))
        for detail in details:
            account_id = detail.get("account_id")
            if account_id:
                ids.add(str(account_id))
    return ids


# Yazi's preview seek is five lines. j/k still move the file cursor.
PREVIEW_SEEK_LINES = 5


def nvim_argv(path: Path) -> list[str]:
    """Open ``path`` in Neovim, or in ``$EDITOR`` when nvim is not installed."""
    nvim = shutil.which("nvim")
    if nvim:
        return [nvim, str(path)]
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if editor:
        return editor.split() + [str(path)]
    raise FileNotFoundError("nvim")


COMMANDS = (
    ("ledger", "View transactions and query history"),
    ("ledger balances", "Show account balances across the ledger"),
    ("plaid sync", "Sync transactions from Plaid bank accounts"),
    ("mail fetch", "Save new vendor-bill mail for review"),
    ("sync", "Upload the current book and client files to S3"),
    ("log", "Show today's structured activity log"),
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


def _entry_label(entry: BrowseEntry) -> Text:
    """Directory rows use Yazi's cue: a blue name with a trailing slash.

    Yazi colors a directory through the ``*/`` filetype rule and, when a Nerd
    Font is installed, a folder icon. The slash stays visible when the cursor
    replaces the blue.
    """
    if entry.kind in {"dir", "ledger"}:
        return Text(f"{entry.name}/", style="bold #89b4fa")
    return Text(entry.name)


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
    """DataTable with canonical vim key bindings and scrolling behavior.

    ``h`` and ``l`` move along the station path. They are declared here so the
    focused table handles them before the app's cursor bindings.
    """

    BINDINGS = [
        *DataTable.BINDINGS,
        *[
            (key, action, description)
            for key, action, description in VIM_BINDINGS
            if action not in {"quit", "cursor_left", "cursor_right"}
        ],
        Binding("h", "miller_left", "Up", show=False),
        Binding("l", "miller_right", "In", show=False),
        Binding("J", "preview_down", "Scroll preview", show=False),
        Binding("K", "preview_up", "Scroll preview", show=False),
        Binding("e", "edit_file", "Edit", show=False),
    ]

    def action_miller_left(self) -> None:
        app = self.app
        if isinstance(app, AutobeanApp):
            app.action_ascend()

    def action_miller_right(self) -> None:
        app = self.app
        if isinstance(app, AutobeanApp):
            app.action_descend()

    def action_scroll_end(self) -> None:
        self.action_scroll_bottom()

    def action_scroll_home(self) -> None:
        self.action_scroll_top()

    def action_preview_down(self) -> None:
        app = self.app
        if isinstance(app, AutobeanApp):
            app.action_preview_down()

    def action_preview_up(self) -> None:
        app = self.app
        if isinstance(app, AutobeanApp):
            app.action_preview_up()

    def action_edit_file(self) -> None:
        app = self.app
        if isinstance(app, AutobeanApp):
            app.action_edit_file()


class AutobeanCommandProvider(Provider):
    """Command palette provider for Autobean actions."""

    async def search(self, query: str) -> Hits:
        app = self.app
        if not isinstance(app, AutobeanApp):
            return
        matcher = self.matcher(query)

        commands: list[tuple[str, Callable[[], Any], str]] = [
            ("Open Clients", app.action_jump_clients, "Open the clients directory"),
            ("Open Ledger", app.action_jump_ledger, "Open the transaction table"),
            ("Open Vendors", app.action_jump_vendors, "Open the vendor directory"),
            ("Open Inbox", app.action_jump_inbox, "Open incoming invoices held for review"),
            ("Open Invoices", app.action_jump_invoices, "Open the current client's invoices"),
            ("Copy", app.action_copy, "Copy the selected Focus row"),
            ("Show Help", app.action_help, "Show the command list and invoice config"),
            ("Filter Ledger Transactions", app.action_focus_filter, "Focus the filter input in the ledger"),
            ("Sync Plaid Bank Transactions", app.action_sync_plaid, "Fetch latest transactions from connected bank feeds"),
            ("Fetch Mail", app.action_fetch_mail, "Save new vendor-bill mail into this book"),
            ("Sync Books to S3", app.action_sync_books, "Upload the book home without leaving the TUI"),
            ("Show Activity Log", app.action_show_activity, "Show today's structured activity log"),
            ("Connect Bank Account (Plaid Link)", app.action_connect_bank, "Open browser to connect a bank account via Plaid Link"),
            ("Connect Sandbox Bank (Instant)", app.action_connect_sandbox, "Instantly generate and connect a test sandbox bank"),
            ("Reconnect Bank Account", app.action_reconnect_bank, "Re-authenticate an expired bank account in update mode"),
            ("Refresh All Data", app.action_refresh_all, "Reload ledger transactions and the current directory"),
            ("Process Due Invoices", app.action_process_due, "Send all pending invoices whose issue date is due"),
            ("Send Test Invoice", app.action_send_test, "Dispatch test email for selected invoice to test recipient"),
            ("Edit in Neovim", app.action_edit_file, "Open the selected file in Neovim"),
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
        Binding("space", "leader", "Jump", show=True),
        Binding("question_mark", "help", "Help", show=True),
        Binding("/", "focus_filter", "Filter", show=True),
        Binding("d", "process_due", "Process Due", show=True),
        Binding("t", "send_test", "Send Test", show=True),
        Binding("r", "refresh_all", "Refresh", show=True),
        Binding("J", "preview_down", "Preview down", show=True),
        Binding("K", "preview_up", "Preview up", show=True),
        Binding("e", "edit_file", "Edit", show=True),
        Binding("y", "copy", "Copy", show=True),
        Binding("F", "fetch_mail", "Mail", show=True),
        Binding("ctrl+p", "command_palette", "Commands", show=True),
        Binding("ctrl+shift+p", "command_palette", "Commands", show=False),
    ]

    CSS = """
    Screen, Header, Footer {
        background: #000;
    }
    #path-label {
        padding: 0 1;
        height: 1;
        text-style: bold;
    }
    #miller {
        height: 1fr;
    }
    .column-title {
        height: 1;
        padding: 0 1;
        text-style: bold;
        color: $text-muted;
    }
    #context-column {
        width: 28;
        height: 1fr;
    }
    #parent-table {
        width: 100%;
        height: 1fr;
    }
    #focus-column {
        width: 1.2fr;
        height: 1fr;
        background: #00f 10%;
    }
    #focus-table {
        height: 1fr;
        background: transparent;
    }
    DataTable {
        background: #000;
        & > .datatable--even-row {
            background: transparent;
        }
        & > .datatable--header {
            background: #000;
            color: $text-muted;
        }
        & > .datatable--cursor, & > .datatable--fixed-cursor, & > .datatable--header-cursor {
            background: #ff0 10%;
            color: $text;
        }
        &:focus {
            background-tint: transparent;
            & > .datatable--cursor, & > .datatable--fixed-cursor {
                background: #ff0 10%;
                color: $text;
            }
            & > .datatable--header {
                background-tint: transparent;
            }
        }
    }
    #content-column {
        width: 2fr;
        height: 1fr;
    }
    #preview-pane {
        width: 100%;
        height: 1fr;
        padding: 0 1;
        background: #000;
    }
    #ledger-table {
        height: 1fr;
        display: none;
        background: #000;
        scrollbar-background: #000;
        scrollbar-color: #444;
    }
    #ledger-filter {
        display: none;
        height: 1;
        margin: 0;
        padding: 0 1;
        border: none;
        background: #000;
        &:focus {
            border: none;
        }
    }
    #ledger-status {
        display: none;
        color: $accent;
        padding: 0 1;
        height: 1;
    }
    #focus-column.ledger #focus-table {
        display: none;
    }
    #focus-column.ledger #ledger-table,
    #focus-column.ledger #ledger-filter,
    #focus-column.ledger #ledger-status {
        display: block;
    }
    #summary-banner {
        padding: 0 1;
        margin-bottom: 0;
        text-style: bold;
        height: 1;
    }
    #book-banner {
        padding: 0 1;
        text-style: bold;
        height: 1;
    }
    #book-banner.production {
        color: green;
    }
    #book-banner.sandbox {
        color: yellow;
    }
    #status-label {
        color: $accent;
        padding: 0 1;
        height: 1;
    }
    #help-store {
        display: none;
    }
    """

    def __init__(
        self,
        invoice_manager: InvoiceManager | None = None,
        ledger_service: LedgerService | None = None,
        bank_service: BankConnectionManager | None = None,
    ) -> None:
        super().__init__()
        prepare_account_dirs()
        self.invoice_manager: InvoiceManager = invoice_manager or DefaultInvoiceManager()
        self.ledger_service: LedgerService = ledger_service or DefaultLedgerService()
        self.bank_service: BankConnectionManager | None = bank_service
        self.client_store = getattr(self.invoice_manager, "client_dir", None) or TomlClientDirectory()
        self.clients_root = self.client_store.root
        self.repo = repo_root_for(self.clients_root)
        self.ledger_root = ledger_root_for(self.repo)
        self._path = self.repo
        self._leader = False
        self._rendering = False
        self._copied_to_system = False
        self._ledger_transactions: list[Transaction] = []
        self._account_masks: dict[str, str] = {}
        self._sandbox_account_ids = sandbox_plaid_account_ids()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="book-banner")
        yield Static("", id="path-label")
        yield Static("", id="summary-banner")
        yield Label("", id="status-label")
        with Horizontal(id="miller"):
            with Vertical(id="context-column"):
                yield Static("Context", classes="column-title", id="context-title")
                yield VimDataTable(id="parent-table", show_header=False, show_row_labels=False)
            with Vertical(id="focus-column"):
                yield Static("Focus", classes="column-title", id="focus-title")
                yield Input(
                    placeholder="Type to filter transactions... (/ to focus, Esc or Enter to return)",
                    id="ledger-filter",
                    compact=True,
                )
                yield Label("", id="ledger-status")
                yield VimDataTable(id="focus-table", show_header=False, show_row_labels=False)
                yield VimDataTable(id="ledger-table", show_row_labels=False)
            with Vertical(id="content-column"):
                yield Static("Content", classes="column-title", id="content-title")
                with VerticalScroll(id="preview-pane"):
                    yield Static("", id="preview-text")
        with Container(id="help-store"):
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
        parent = self.query_one("#parent-table", VimDataTable)
        parent.can_focus = False
        parent.cursor_type = "row"
        parent.add_column("Name")

        focus = self.query_one("#focus-table", VimDataTable)
        focus.cursor_type = "row"
        focus.add_column("Name")

        leg_table = self.query_one("#ledger-table", VimDataTable)
        leg_table.cursor_type = "row"
        leg_table.add_column("Date", width=10)
        leg_table.add_column("Amount")
        leg_table.add_column("Payee", width=24)
        leg_table.add_column("Narration", width=32)
        leg_table.add_column("Accounts", width=36)

        self._show_book()
        self.refresh_ledger()
        self.refresh_summary()
        self.refresh_bank_overview()
        self._go(load_current(self.repo), save=False)

    def _show_book(self) -> None:
        banner = self.query_one("#book-banner", Static)
        banner.update(f"{book_label()}   {autobean_home()}")
        banner.set_class(book_environment() == "production", "production")
        banner.set_class(book_environment() != "production", "sandbox")

    async def on_event(self, event: object) -> None:
        if isinstance(event, Key) and self._leader and not isinstance(self.focused, Input) and event.key != "space":
            self._leader = False
            if event.key == "c":
                self.action_jump_clients()
                return
            if event.key == "l":
                self.action_jump_ledger()
                return
            if event.key == "v":
                self.action_jump_vendors()
                return
            if event.key == "m":
                self.action_jump_inbox()
                return
            if event.key == "i":
                self.action_jump_invoices()
                return
        await super().on_event(event)

    def refresh_all(self) -> None:
        self.refresh_ledger()
        self.refresh_summary()
        self.refresh_bank_overview()
        self._show_path()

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
        from src.bank.store import AccountsStore

        self._account_masks = account_masks(AccountsStore().load_accounts())
        loaded = self.ledger_service.get_transactions(filter_spec)
        if book_environment() == "production":
            loaded = [txn for txn in loaded if not self._is_sandbox(txn)]
        self._ledger_transactions = loaded

        for idx, txn in enumerate(self._ledger_transactions):
            leg_table.add_row(
                txn.date.isoformat(),
                _format_transaction_amount(txn),
                txn.payee or "—",
                txn.narration or "—",
                Text(_format_transaction_accounts(txn, self._account_masks), style="dim"),
                key=str(idx),
            )

        status = self.query_one("#ledger-status", Label)
        filter_msg = f" matching '{query}'" if query else ""
        status.update(f"{book_label()}  {len(self._ledger_transactions)} transaction(s){filter_msg}.")

    def _is_sandbox(self, txn: Transaction) -> bool:
        account_id = txn.metadata.get("plaid_account_id", "")
        return bool(account_id and account_id in self._sandbox_account_ids)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "ledger-filter":
            self.refresh_ledger(query=event.value.strip() or None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "ledger-filter":
            self.query_one("#ledger-table", VimDataTable).focus()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "focus-table":
            self.action_descend()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self._rendering:
            return
        if event.data_table.id == "focus-table":
            self._preview_focus()
        elif event.data_table.id == "ledger-table":
            self._preview_postings()

    def on_key(self, event: Key) -> None:
        if event.key == "escape":
            filter_input = self.query_one("#ledger-filter", Input)
            if filter_input.has_focus:
                self.query_one("#ledger-table", VimDataTable).focus()
                event.prevent_default()
                event.stop()

    def refresh_summary(self) -> None:
        summary = generate_invoice_summary(clients_root=self.clients_root)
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

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        if isinstance(self.focused, Input) and action in {
            "leader",
            "preview_down",
            "preview_up",
            "edit_file",
            "copy",
        }:
            return False
        return super().check_action(action, parameters)

    def action_leader(self) -> None:
        if isinstance(self.focused, Input):
            return
        self._leader = True
        self._status("Jump: c clients, l ledger, v vendors, m inbox, i invoices")

    def action_jump_clients(self) -> None:
        self._leader = False
        self._go(self.clients_root)

    def action_jump_ledger(self) -> None:
        self._leader = False
        self._go(self.ledger_root)

    def action_jump_vendors(self) -> None:
        self._leader = False
        self._go(vendors_dir())

    def action_jump_inbox(self) -> None:
        self._leader = False
        self._go(inbox_dir())

    def action_jump_invoices(self) -> None:
        self._leader = False
        invoices = company_invoices_dir(self._path, self.clients_root)
        if invoices is None:
            self._status("Open a company first.")
            return
        self._go(invoices)

    def action_help(self) -> None:
        self.query_one("#preview-text", Static).update(command_table())

    def action_focus_filter(self) -> None:
        self._go(self.ledger_root)
        self.query_one("#ledger-filter", Input).focus()

    def action_ascend(self) -> None:
        if isinstance(self.focused, Input):
            return
        parent = parent_dir(self._path, self.repo)
        if parent != self._path:
            self._go(parent)

    def action_descend(self) -> None:
        if self._path.resolve() == self.ledger_root.resolve():
            return
        entry = self._focused_entry()
        if entry is not None and entry.kind in {"dir", "ledger"}:
            self._go(entry.path)

    def _go(self, path: Path, *, save: bool = True) -> None:
        self._path = path
        if save:
            save_current(self.repo, path)
        self._show_path()

    def _show_path(self) -> None:
        try:
            self.sub_title = str(self._path)
            self.query_one("#path-label", Static).update(str(self._path))
            column = self.query_one("#focus-column", Vertical)
            ledger = self._path.resolve() == self.ledger_root.resolve()
            column.set_class(ledger, "ledger")
            self._fill_parent()
            if ledger:
                self.query_one("#ledger-table", VimDataTable).focus()
                self._preview_postings()
                return
            self._fill_focus()
            self.query_one("#focus-table", VimDataTable).focus()
            self._preview_focus()
        except Exception as exc:
            log_tui_error(self.repo, f"show path {self._path}", exc)
            self._status(f"Error: {exc}. See .logs/tui.log")

    def _fill_parent(self) -> None:
        table = self.query_one("#parent-table", VimDataTable)
        if self._path.resolve() == self.repo.resolve():
            self._fill_rows(table, [BrowseEntry(self.repo.name or "autobean", self.repo, "dir")])
            return
        parent = parent_dir(self._path, self.repo)
        entries = list_entries(parent, repo=self.repo, clients_root=self.clients_root)
        selected = next((i for i, entry in enumerate(entries) if entry.path.resolve() == self._path.resolve()), 0)
        self._fill_rows(table, entries, selected=selected)

    def _fill_focus(self) -> None:
        entries = list_entries(self._path, repo=self.repo, clients_root=self.clients_root)
        self._fill_rows(self.query_one("#focus-table", VimDataTable), entries)

    def _fill_rows(self, table: VimDataTable, entries: list[BrowseEntry], *, selected: int = 0) -> None:
        self._rendering = True
        table.clear()
        for entry in entries:
            table.add_row(_entry_label(entry), key=str(entry.path))
        self._rendering = False
        if entries:
            table.move_cursor(row=min(selected, len(entries) - 1))

    def _focused_entry(self) -> BrowseEntry | None:
        table = self.query_one("#focus-table", VimDataTable)
        if table.row_count == 0 or table.cursor_row is None:
            return None
        entries = list_entries(self._path, repo=self.repo, clients_root=self.clients_root)
        row = table.cursor_row
        if 0 <= row < len(entries):
            return entries[row]
        return None

    def _preview_focus(self) -> None:
        body = self.query_one("#preview-text", Static)
        try:
            entry = self._focused_entry()
            if entry is None:
                body.update("")
                return
            body.update(self._preview_entry(entry))
            self.query_one("#preview-pane", VerticalScroll).scroll_home(animate=False)
        except Exception as exc:
            log_tui_error(self.repo, f"preview {self._path}", exc)
            body.update(f"Preview failed: {exc}\nSee .logs/tui.log")

    def _preview_entry(self, entry: BrowseEntry) -> str:
        if entry.kind == "ledger":
            return "Transactions, newest first."
        if entry.kind == "dir":
            names = [child.name for child in list_entries(entry.path, repo=self.repo, clients_root=self.clients_root)]
            return "\n".join(names) if names else "(empty)"
        if entry.path.suffix.lower() == ".pdf":
            note = read_preview_text(entry.path)
            sibling = entry.path.with_suffix(".toml")
            if sibling.is_file():
                return _with_source(f"{note}\n\n{self._invoice_text(sibling)}", sibling, source_first=False)
            return note
        if entry.kind == "invoice":
            return _with_source(self._invoice_text(entry.path), entry.path, source_first=True)
        return highlight_preview(entry.path)

    def _invoice_text(self, path: Path) -> str:
        company = company_id_for(path, self.clients_root)
        if company is None:
            return read_preview_text(path)
        for entry in self.invoice_manager.list_invoices(company):
            candidate = (self.clients_root / company / "invoices" / entry.file_path).resolve()
            if candidate == path.resolve():
                try:
                    return self.invoice_manager.preview_invoice(company, entry.invoice_id)
                except Exception as exc:
                    log_tui_error(self.repo, f"invoice preview {path}", exc)
                    return str(exc)
        return read_preview_text(path)

    def _preview_postings(self) -> None:
        body = self.query_one("#preview-text", Static)
        leg_table = self.query_one("#ledger-table", VimDataTable)
        if not self._ledger_transactions or leg_table.cursor_row is None:
            body.update("No transactions.")
            return
        idx = leg_table.cursor_row
        if not 0 <= idx < len(self._ledger_transactions):
            body.update("No transactions.")
            return
        txn = self._ledger_transactions[idx]
        parts: list[object] = []
        invoice_text = self._linked_invoice_text(txn)
        if invoice_text:
            parts.extend((Text(invoice_text), Text("")))
        parts.append(transaction_preview(txn, self._account_masks, _bill_body(txn)))
        body.update(Group(*parts) if len(parts) > 1 else parts[0])
        self.query_one("#preview-pane", VerticalScroll).scroll_home(animate=False)

    def _linked_invoice_text(self, txn: Transaction) -> str:
        invoice_id = txn.metadata.get("invoice_id", "").strip()
        if not invoice_id:
            return ""
        try:
            text = self.invoice_manager.preview_invoice_by_id(invoice_id)
        except Exception as exc:
            log_tui_error(self.repo, f"invoice {invoice_id} from ledger", exc)
            return f"Invoice #{invoice_id} could not be shown: {exc}"
        if text:
            return text
        return f"Invoice #{invoice_id} is not in the client files."

    def _selected_invoice(self) -> tuple[str, Any] | None:
        entry = self._focused_entry()
        if entry is None or entry.kind != "invoice":
            return None
        company = company_id_for(entry.path, self.clients_root)
        if company is None:
            return None
        for invoice in self.invoice_manager.list_invoices(company):
            candidate = (self.clients_root / company / "invoices" / invoice.file_path).resolve()
            if candidate == entry.path.resolve():
                return company, invoice
        return None

    def _status(self, message: str) -> None:
        self.query_one("#status-label", Label).update(message)

    def copy_to_clipboard(self, text: str) -> None:
        """Copy ``text`` inside the app and onto the system clipboard."""
        super().copy_to_clipboard(text)
        self._copied_to_system = write_system_clipboard(text)

    def _copy_source(self) -> str:
        """Text for ``y``: a mouse selection, then the selected Focus row."""
        selected = self.screen.get_selected_text()
        if selected:
            return selected
        row = self._focused_row_text()
        if row:
            return row
        status = str(self.query_one("#status-label", Label).render()).strip()
        if status:
            return status
        return str(self.query_one("#preview-text", Static).render()).strip()

    def _focused_row_text(self) -> str:
        """Visible cells of the focused table row. The row key stays out."""
        table = self.focused
        if not isinstance(table, VimDataTable) or table.row_count == 0 or table.cursor_coordinate is None:
            return ""
        try:
            cells = table.get_row(table.coordinate_to_cell_key(table.cursor_coordinate).row_key)
        except Exception:
            return ""
        parts: list[str] = []
        for cell in cells:
            plain = cell.plain if isinstance(cell, Text) else str(cell)
            text = plain.strip()
            if text:
                parts.append(text)
        if table.id == "ledger-table" and table.cursor_row is not None:
            idx = table.cursor_row
            if 0 <= idx < len(self._ledger_transactions):
                txn = self._ledger_transactions[idx]
                return transaction_preview_text(txn, self._account_masks, _bill_body(txn))
        return " ".join(parts)

    def action_copy(self) -> None:
        text = self._copy_source()
        if not text:
            self._status("Nothing to copy.")
            return
        self.copy_to_clipboard(text)
        if self._copied_to_system:
            self._status(f"Copied {len(text)} characters.")
            return
        self._status("Copied inside the app. The system clipboard was not updated.")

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

    def _preview_pane(self) -> VerticalScroll:
        return self.query_one("#preview-pane", VerticalScroll)

    def action_preview_down(self) -> None:
        """Scroll the preview down, the way Yazi's J seeks the preview."""
        self._preview_pane().scroll_relative(y=PREVIEW_SEEK_LINES, animate=False, immediate=True)

    def action_preview_up(self) -> None:
        """Scroll the preview up, the way Yazi's K seeks the preview."""
        self._preview_pane().scroll_relative(y=-PREVIEW_SEEK_LINES, animate=False, immediate=True)

    def _editable_path(self) -> Path | None:
        """File under the cursor. A PDF opens its invoice TOML when one sits beside it."""
        entry = self._focused_entry()
        if entry is None or entry.kind in {"dir", "ledger"}:
            return None
        path = entry.path
        if path.suffix.lower() == ".pdf":
            sibling = path.with_suffix(".toml")
            if sibling.is_file():
                return sibling
        if path.is_file():
            return path
        return None

    def action_edit_file(self) -> None:
        """Suspend the TUI and open the selected file in Neovim."""
        path = self._editable_path()
        if path is None:
            self._status("Select a file, then press e to edit it in Neovim.")
            return
        try:
            argv = nvim_argv(path)
        except FileNotFoundError:
            self._status("nvim is not on PATH.")
            return
        self._status(f"Editing {path.name} in Neovim.")
        try:
            with self.suspend():
                subprocess.run(argv, check=False)
        except Exception as exc:
            log_tui_error(self.repo, f"edit {path}", exc)
            self._status(f"Editor failed: {exc}")
            return
        self._preview_focus()
        self._status(f"Closed {path.name}.")

    def action_refresh_all(self) -> None:
        self.refresh_all()
        status = self.query_one("#status-label", Label)
        status.update("Refreshed all data.")

    def action_process_due(self) -> None:
        try:
            results = self.invoice_manager.process_due_invoices()
            self.refresh_summary()
            self._show_path()
            if results:
                self._status(f"Dispatched {len(results)} due invoice(s).")
            else:
                self._status("No pending invoices due.")
        except Exception as exc:
            self._status(f"Error processing due: {exc}")

    def action_send_test(self) -> None:
        selected = self._selected_invoice()
        if selected is None:
            self._status("No invoice selected.")
            return
        company_id, entry = selected
        inv_id = entry.invoice_id
        try:
            from src.invoice.mail import client_test_invoice, send_invoice_email
            from src.invoice.settings import INVOICE_FROM_EMAIL, INVOICE_TEST_TO_EMAIL

            invoice = client_test_invoice(company_id, invoice_id=inv_id, to_email=INVOICE_TEST_TO_EMAIL)
            msg_id = send_invoice_email(invoice, to_email=INVOICE_TEST_TO_EMAIL, from_email=INVOICE_FROM_EMAIL)
            self._status(f"Sent test invoice #{inv_id} to {INVOICE_TEST_TO_EMAIL} ({msg_id})")
        except Exception as exc:
            self._status(f"Error sending test: {exc}")

    def _run_plaid(self, action) -> None:
        """Pause the TUI so the Plaid command can use the terminal and the browser."""
        try:
            with self.suspend():
                action()
        except Exception as exc:
            log_tui_error(self.repo, "plaid command", exc)
            self._status(f"Plaid error: {exc}. See .logs/tui.log")
            return
        self.refresh_bank_overview()
        self.refresh_ledger()
        if self._path.resolve() == self.ledger_root.resolve():
            self._preview_postings()

    def action_sync_plaid(self) -> None:
        self._status("Pulling transactions from the connected Plaid items.")
        try:
            report = sync_configured_accounts()
        except Exception as exc:
            log_tui_error(self.repo, "plaid sync", exc)
            self._status(f"Plaid error: {exc}. See .logs/tui.log")
            return
        self.refresh_bank_overview()
        self.refresh_ledger()
        if self._path.resolve() == self.ledger_root.resolve():
            self._preview_postings()
        self._status(f"{report.summary} Open the ledger with space l.")

    def action_fetch_mail(self) -> None:
        """Save new vendor-bill mail. The mailbox work lives in the mail API.

        The TUI pauses first. Windows Hello is a console prompt, and it does
        not appear while this app still owns the terminal.
        """
        from src.mail.service import fetch_mailbox

        try:
            with self.suspend():
                print("Signing in. Approve Windows Hello if it appears.", flush=True)
                address, result = fetch_mailbox()
        except Exception as exc:
            log_tui_error(self.repo, "mail fetch", exc)
            self._status(f"Mail fetch failed: {exc}")
            return
        self._show_mail_fetch(address, result)

    def _show_mail_fetch(self, address: str, result: object) -> None:
        from src.mail.review import FetchResult

        if not isinstance(result, FetchResult):
            self._status("Mail fetch finished.")
            return
        inbox = inbox_dir()
        current = self._path.resolve()
        if current == inbox.resolve() or current == (inbox / "mail").resolve():
            self._show_path()
        saved = len(result.saved)
        names = ""
        if result.saved and saved <= 8:
            names = " " + ", ".join(result.saved)
        where = f" Mailbox {address}." if address else ""
        self._status(
            f"{saved} new, {result.already_saved} already saved, {result.skipped} skipped.{where}{names}"
        )

    def action_sync_books(self) -> None:
        profile = os.environ.get("AWS_PROFILE", "").strip() or "the default AWS credentials"
        self._status(f"Uploading this book to S3 with {profile}.")
        try:
            report = sync_current_books()
        except Exception as exc:
            log_tui_error(self.repo, "book sync", exc)
            self._status(f"Book sync failed: {exc}")
            return
        self._status(f"{sync_summary(report)} Profile {profile}.")

    def action_show_activity(self) -> None:
        rows = read_activity()
        body = self.query_one("#preview-text", Static)
        if not rows:
            body.update("No activity recorded today.")
            self._status("No activity recorded today.")
            return
        lines = [f"{row.get('timestamp', '')}  {row.get('message', '')}" for row in rows]
        body.update("\n".join(lines))
        self.query_one("#preview-pane", VerticalScroll).scroll_home(animate=False)
        self._status(f"{len(rows)} activity events today.")

    def action_connect_sandbox(self) -> None:
        try:
            service = self.bank_service or DefaultBankConnectionService()
            access_token, item_id, accounts = service.create_sandbox_item()
            service.register_connected_account(
                access_token=access_token,
                item_id=item_id,
                accounts=accounts,
                institution="First Platypus Bank (Sandbox)",
            )
            self.refresh_bank_overview()
            self._status(f"Connected sandbox bank with {len(accounts)} accounts. That is not your Chase login.")
        except Exception as exc:
            log_tui_error(self.repo, "plaid sandbox connect", exc)
            self._status(f"Failed to connect sandbox bank: {exc}")

    def action_connect_bank(self) -> None:
        environment = os.environ.get("PLAID_ENVIRONMENT", "sandbox").strip() or "sandbox"
        self._status(f"Plaid Link is using the {environment} environment. The TUI pauses until the browser finishes.")
        self._run_plaid(lambda: connect_plaid_account(sandbox=False, port=4321, replace=False))
        self._status(f"Plaid Link finished ({environment}). Sync Plaid Bank Transactions to download.")

    def action_reconnect_bank(self) -> None:
        self._status("Plaid update mode. The TUI pauses until the browser finishes.")
        self._run_plaid(lambda: reconnect_plaid_account(token=None, port=4321))
        self._status("Plaid reconnect finished. Sync Plaid Bank Transactions to download.")
