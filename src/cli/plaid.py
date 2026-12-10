"""CLI commands for Plaid bank syncing, Link connection, and account mappings."""

from __future__ import annotations

from datetime import datetime

import rich_click as click
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.adapters.beancount_target import format_transactions
from src.adapters.plaid_source import PlaidClientFactory
from src.bank.credentials import plaid_credentials
from src.bank.link_server import run_plaid_link_server
from src.bank.service import BankAccountInfo, DefaultBankConnectionService
from src.books import ensure_book_environment, ledger_dir, state_dir
from src.cli.console import console
from src.cli.stores import LocalCursorStore, LocalDedupStore
from src.orchestrator.sync import PlaidSyncOrchestrator, SyncResult

def _write_ledger(result: SyncResult) -> str:
    import datetime as dt

    entries = result.new_transactions + result.modified_transactions
    if not entries:
        return ""

    journal = format_transactions(entries)
    date_str = dt.datetime.now(dt.UTC).strftime("%Y/%m/%d")
    key = f"{date_str}/plaid.beancount"
    path = ledger_dir() / key
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        with open(path, "a") as f:
            f.write("\n" + journal)
    else:
        path.write_text(journal)

    return str(path)


def run_plaid_sync() -> None:
    """Core synchronization execution."""
    ensure_book_environment()
    client_id, secret, environment = plaid_credentials()

    if not client_id or not secret:
        console.print(
            "Set [warning]PLAID_CLIENT_ID[/] and [warning]PLAID_SECRET[/] environment variables.",
            style="error",
        )
        return

    try:
        client = PlaidClientFactory.create_client(
            client_id=client_id,
            secret=secret,
            environment=environment,
        )
    except Exception as exc:
        console.print(f"Error initializing Plaid client: [error]{exc}[/]")
        return

    cursor_store = LocalCursorStore(data_dir=str(state_dir()))
    dedup_store = LocalDedupStore(data_dir=str(state_dir()))

    orchestrator = PlaidSyncOrchestrator(
        plaid_client=client,
        cursor_store=cursor_store,
        dedup_store=dedup_store,
    )

    service = DefaultBankConnectionService(client=client)
    accounts = service.list_accounts()
    if not accounts:
        console.print("No accounts configured. Run [bold cyan]ab plaid connect[/] to link a bank account.", style="warning")
        return

    for account in accounts:
        token = account["access_token"]
        masked_token = f"{token[:15]}...{token[-4:]}" if len(token) > 20 else token
        console.print(f"Syncing [info]{masked_token}[/]...")

        account_ids = account.get("account_ids", {})
        try:
            results = orchestrator.sync_all(
                [
                    {
                        "access_token": token,
                        "account_ids": account_ids,
                    }
                ]
            )
            result = results[0]
            if result.new_transactions:
                path = _write_ledger(result)
                console.print(
                    f"  [success]+{len(result.new_transactions)} new[/], "
                    f"{len(result.modified_transactions)} modified → [dim]{path}[/]"
                )
            elif result.modified_transactions:
                path = _write_ledger(result)
                console.print(f"  {len(result.modified_transactions)} modified → [dim]{path}[/]")
            else:
                console.print("  No new transactions.", style="dim")
        except Exception as exc:
            err_msg = str(exc)
            if "ITEM_LOGIN_REQUIRED" in err_msg:
                console.print(
                    f"  [error]🚨 Login required for item.[/] Credentials or MFA have changed.\n"
                    f"  Run [bold cyan]ab plaid reconnect {token}[/] to re-authenticate via Plaid Link.",
                    style="warning",
                )
            else:
                console.print(f"  [error]Sync error:[/] {exc}")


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
            _display_connected_accounts("First Platypus Bank (Sandbox)", access_token, item_id, accounts)
            console.print("Run [bold cyan]ab plaid[/] to sync transactions immediately.")
        except Exception as exc:
            console.print(f"[error]Failed to create sandbox account:[/] {exc}")
        return

    # Interactive Plaid Link browser flow
    console.print("Generating Plaid Link token...", style="info")
    try:
        link_token = service.create_link_token()
    except Exception as exc:
        console.print(f"[error]Failed to generate Link token:[/] {exc}")
        return

    console.print(f"Opening browser at [info]http://127.0.0.1:{port}[/] to authenticate...", style="info")
    console.print("Please complete the bank authentication in your browser window.")

    result = run_plaid_link_server(link_token=link_token, port=port)
    if not result:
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
        _display_connected_accounts(institution_name, access_token, item_id, accounts)
        console.print("Run [bold cyan]ab plaid[/] to download transactions.")
    except Exception as exc:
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
        console.print("Re-authentication cancelled or timed out.", style="warning")
        return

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
