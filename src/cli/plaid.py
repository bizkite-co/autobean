"""CLI commands for Plaid bank syncing, Link connection, and account mappings."""

from __future__ import annotations

import rich_click as click
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.activity import record
from src.bank.link_server import run_plaid_link_server
from src.bank.service import BankAccountInfo, DefaultBankConnectionService
from src.bank.sync_service import SyncReport, sync_configured_accounts
from src.books import ensure_book_environment
from src.cli.console import console


def _print_sync_report(report: SyncReport) -> None:
    if report.status == "missing_credentials":
        console.print(
            "Set [warning]PLAID_CLIENT_ID[/] and [warning]PLAID_SECRET[/] environment variables.",
            style="error",
        )
        return
    if report.status == "client_error":
        console.print(f"Error initializing Plaid client: [error]{report.detail}[/]")
        return
    if report.status == "unconfigured":
        console.print(
            "No accounts configured. Run [bold cyan]ab plaid connect[/] to link a bank account.",
            style="warning",
        )
        return
    for item in report.outcomes:
        console.print(f"Syncing [info]{item.token_hint}[/]...")
        if item.login_required:
            console.print(
                "  [error]Login required for item.[/] Credentials or MFA have changed.\n"
                f"  Run [bold cyan]ab plaid reconnect {item.access_token}[/] to re-authenticate via Plaid Link.",
                style="warning",
            )
        elif item.error:
            console.print(f"  [error]Sync error:[/] {item.error}")
        elif item.new_count:
            console.print(
                f"  [success]+{item.new_count} new[/], "
                f"{item.modified_count} modified → [dim]{item.path}[/]"
            )
        elif item.modified_count:
            console.print(f"  {item.modified_count} modified → [dim]{item.path}[/]")
        else:
            console.print("  No new transactions.", style="dim")


def run_plaid_sync() -> None:
    """Print the result of syncing every configured Plaid item."""
    _print_sync_report(sync_configured_accounts())


@click.group(name="plaid", invoke_without_command=True)
@click.pass_context
def plaid_group(ctx: click.Context) -> None:
    """Manage Plaid bank connections and transaction syncing."""
    if ctx.invoked_subcommand is None:
        run_plaid_sync()


@plaid_group.command("sync")
def plaid_sync() -> None:
    """Sync transactions from all configured Plaid bank accounts."""
    run_plaid_sync()


@plaid_group.command("status")
def plaid_status() -> None:
    """Check whether the sandbox and production keys are accepted."""
    from src.bank.status import ENVIRONMENTS, probe_environment

    for environment in ENVIRONMENTS:
        try:
            probe = probe_environment(environment)
        except Exception as exc:
            console.print(f"[error]{environment}:[/] {exc}")
            continue
        verdict = "[success]accepted[/]" if probe.accepted else "[error]rejected[/]"
        console.print(f"{probe.environment} {verdict}  {probe.host}")
        console.print(f"  client id: {probe.client_id_shape}")
        console.print(f"  secret: {probe.secret_shape}")
        if probe.error_code or probe.error_message:
            console.print(f"  {probe.http_status} {probe.error_code}: {probe.error_message}")
        link = "[success]link token accepted[/]" if probe.link_accepted else "[error]link token rejected[/]"
        console.print(f"  {link}")
        if probe.link_error_code or probe.link_error_message:
            console.print(f"  {probe.link_http_status} {probe.link_error_code}: {probe.link_error_message}")


def connect_plaid_account(sandbox: bool = False, port: int = 4321, replace: bool = False) -> None:
    """Connect a bank account. The TUI calls this directly. The Click command wraps it."""
    try:
        ensure_book_environment()
        service = DefaultBankConnectionService()
    except Exception as exc:
        console.print(f"[error]Error initializing bank service:[/] {exc}")
        return

    if sandbox:
        console.print("Creating sandbox bank item with test accounts...", style="info")
        record("Creating sandbox bank item", event="plaid.connect", sandbox=True)
        try:
            access_token, item_id, accounts = service.create_sandbox_item()
            mappings = service.register_connected_account(
                access_token=access_token,
                item_id=item_id,
                accounts=accounts,
                institution="First Platypus Bank (Sandbox)",
                replace_all=replace,
            )
            console.print("[success]✓ Connected Sandbox Bank successfully![/]")
            record(
                "Connected sandbox bank",
                event="plaid.connect",
                institution="First Platypus Bank (Sandbox)",
                accounts=len(accounts),
                sandbox=True,
            )
            _display_connected_accounts("First Platypus Bank (Sandbox)", access_token, item_id, accounts)
            console.print("Run [bold cyan]ab plaid[/] to sync transactions immediately.")
        except Exception as exc:
            record("Sandbox bank connection failed", level="error", event="plaid.connect", error=str(exc), sandbox=True)
            console.print(f"[error]Failed to create sandbox account:[/] {exc}")
        return

    # Interactive Plaid Link browser flow
    console.print("Generating Plaid Link token...", style="info")
    record("Generating Plaid Link token", event="plaid.connect")
    try:
        link_token = service.create_link_token()
    except Exception as exc:
        record("Plaid Link token failed", level="error", event="plaid.connect", error=str(exc))
        console.print(f"[error]Failed to generate Link token:[/] {exc}")
        return

    console.print(f"Opening browser at [info]http://127.0.0.1:{port}[/] to authenticate...", style="info")
    console.print("Please complete the bank authentication in your browser window.")

    result = run_plaid_link_server(link_token=link_token, port=port)
    if not result:
        record("Plaid Link cancelled", event="plaid.connect", result="cancelled")
        console.print("Connection cancelled or timed out.", style="warning")
        return

    public_token, metadata = result
    institution_name = metadata.get("institution", {}).get("name", "Connected Bank") if isinstance(metadata, dict) else "Connected Bank"
    console.print(f"Exchanging token for [info]{institution_name}[/]...", style="info")

    try:
        access_token, item_id = service.exchange_public_token(public_token)
        accounts = service.get_item_accounts(access_token, institution_name=institution_name)
        service.register_connected_account(
            access_token=access_token,
            item_id=item_id,
            accounts=accounts,
            institution=institution_name,
            replace_all=replace,
        )
        console.print(f"[success]✓ Successfully connected {institution_name}![/]")
        record(
            f"Connected {institution_name}",
            event="plaid.connect",
            institution=institution_name,
            accounts=len(accounts),
        )
        _display_connected_accounts(institution_name, access_token, item_id, accounts)
        console.print("Run [bold cyan]ab plaid[/] to download transactions.")
    except Exception as exc:
        record("Plaid connection failed", level="error", event="plaid.connect", error=str(exc))
        console.print(f"[error]Failed to exchange token or register accounts:[/] {exc}")


@plaid_group.command("connect")
@click.option("--sandbox", is_flag=True, help="Instantly connect fresh sandbox test accounts without a browser.")
@click.option("--port", default=4321, show_default=True, type=int, help="Port for local Plaid Link callback server.")
@click.option("--replace", is_flag=True, help="Replace existing accounts instead of appending.")
def plaid_connect(sandbox: bool, port: int, replace: bool) -> None:
    """Connect a new bank account via Plaid Link (browser or sandbox)."""
    connect_plaid_account(sandbox=sandbox, port=port, replace=replace)


def reconnect_plaid_account(token: str | None = None, port: int = 4321) -> None:
    """Re-authenticate a connected item. The TUI calls this directly."""
    try:
        service = DefaultBankConnectionService()
    except Exception as exc:
        console.print(f"[error]Error initializing bank service:[/] {exc}")
        return

    accounts = service.list_accounts()
    if not accounts:
        record("No configured accounts found to reconnect", event="plaid.reconnect")
        console.print("No configured accounts found to reconnect.", style="warning")
        return

    target_token = token
    if not target_token:
        # Default to the first account
        target_token = accounts[0]["access_token"]

    console.print(f"Launching update mode for account [info]{target_token[:15]}...[/]...", style="info")
    try:
        link_token = service.create_link_token(update_access_token=target_token)
    except Exception as exc:
        console.print(f"[error]Failed to generate update Link token:[/] {exc}")
        return

    console.print(f"Opening browser at [info]http://127.0.0.1:{port}[/] to re-authenticate...", style="info")
    result = run_plaid_link_server(link_token=link_token, port=port)
    if not result:
        record("Plaid reconnect cancelled", event="plaid.reconnect", result="cancelled")
        console.print("Re-authentication cancelled or timed out.", style="warning")
        return

    record("Plaid reconnect finished", event="plaid.reconnect", result="connected")
    console.print("[success]✓ Re-authentication complete! You can now run [bold cyan]ab plaid[/] to sync.[/]")


@plaid_group.command("reconnect")
@click.argument("token", required=False)
@click.option("--port", default=4321, show_default=True, type=int, help="Port for local Plaid Link callback server.")
def plaid_reconnect(token: str | None, port: int) -> None:
    """Reconnect or resolve ITEM_LOGIN_REQUIRED for a bank item in update mode."""
    reconnect_plaid_account(token=token, port=port)


@plaid_group.command("accounts")
def plaid_accounts() -> None:
    """List all configured Plaid items and account mappings."""
    try:
        service = DefaultBankConnectionService()
        accounts = service.list_accounts()
    except Exception as exc:
        console.print(f"[error]Error loading accounts:[/] {exc}")
        return

    if not accounts:
        console.print("No bank accounts connected yet. Run [bold cyan]ab plaid connect[/] to link an account.", style="warning")
        return

    table = Table(
        title=f"Connected Bank Accounts ({len(accounts)} items)",
        box=None,
        pad_edge=False,
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Institution", style="bold")
    table.add_column("Access Token", style="dim")
    table.add_column("Accounts & Mappings")

    for acc in accounts:
        token = acc.get("access_token", "")
        masked = f"{token[:12]}...{token[-4:]}" if len(token) > 16 else token
        institution = acc.get("institution_name", "Bank Feed")
        mappings = acc.get("account_ids", {})

        mapping_lines = []
        details = {d.get("account_id"): d for d in acc.get("account_details", [])}
        for aid, b_acct in mappings.items():
            d = details.get(aid, {})
            name = d.get("name") or aid[:8]
            mask = f" (x{d.get('mask')})" if d.get("mask") else ""
            mapping_lines.append(f"{name}{mask} -> {b_acct}")

        table.add_row(
            institution,
            masked,
            Text("\n".join(mapping_lines) if mapping_lines else "None configured"),
        )

    console.print(table)


def _display_connected_accounts(
    institution: str,
    access_token: str,
    item_id: str,
    accounts: list[BankAccountInfo],
) -> None:
    table = Table(
        title=f"{institution} Mappings",
        box=None,
        pad_edge=False,
        show_header=True,
        header_style="bold cyan",
    )
    table.add_column("Plaid Account", style="bold")
    table.add_column("Type", style="dim")
    table.add_column("Mask", style="dim")
    table.add_column("Beancount Account", style="green")

    for acc in accounts:
        table.add_row(
            acc.name,
            f"{acc.type}/{acc.subtype or 'standard'}",
            f"x{acc.mask}" if acc.mask else "—",
            Text(acc.suggested_beancount_account, style="green"),
        )

    console.print(table)
