# 0002. Primary General Ledger Display & Core LedgerService Separation

Date: 2026-11-04
Status: Accepted

## Context & Problem Statement

In double-entry accounting tools (such as Beancount, Fava, and hledger), the central and most fundamental view is the **General Ledger / Transaction Journal**. 

Previously, Autobean's terminal UI (`ab tui`) defaulted to Tab 1: Invoices, leaving bank transactions, credit card charges, and expenses scattered across date-stamped Beancount files (`ledger/YYYY/MM/DD/*.beancount` and `ledger/invoices.beancount`) without a unified, interactive landing view in the terminal.

Furthermore, per the **Core API Separation Guardrail** in `AGENTS.md`:
> Neither the CLI (`src/cli/`) nor the TUI (`src/cli/tui.py`) may hold business or domain logic. All workflow orchestration, state transitions, ledger mutations, reports, and sync operations must live in core API services behind Protocols.

---

## Decision Drivers

- **Immediate Visibility**: Upon launching `ab tui`, the user should immediately see the latest cash movements, expenses, and income across all accounts in reverse-chronological order.
- **Fast Live Search & Filter**: In accordance with `verkit` keyboard navigation conventions, pressing `/` must trigger instant client-side filtering across payees, narrations, accounts, and tags.
- **Full Double-Entry Inspection**: Users must be able to view full multi-leg postings (debits and credits, flags, metadata) by pressing `Enter` on any transaction.
- **Protocol-Driven Decoupling**: Loading, parsing, deduplicating, sorting, and aggregating Beancount journal entries must live in a dedicated core service (`src/ledger/service.py`) behind a clean Protocol.

---

## Decision Outcome

We restructured the Autobean TUI and CLI to place the **General Ledger** front and center as the default landing view.

```mermaid
flowchart TD
    subgraph Sources ["Storage (ledger/)"]
        MB["ledger/main.beancount"]
        IB["ledger/invoices.beancount"]
        PB["ledger/YYYY/MM/DD/*.beancount\n(Bank syncs & CSV imports)"]
    end

    subgraph CoreService ["Core API Service (src/ledger/)"]
        LS["LedgerService Protocol"]
        DLS["DefaultLedgerService\n(Multi-file loader, deduplicator, sorter)"]
        BL["beancount_to_transaction()\n(Domain AST transform)"]
    end

    subgraph Presentation ["Presentation Layer"]
        TUI["Textual TUI (src/cli/tui.py)\nTab 1: Ledger (default)\nTab 2: Invoices\nTab 3: Clients\nTab 4: Overview"]
        CLI["Click CLI (src/cli/ledger.py)\nab ledger list / balances"]
    end

    Sources --> DLS
    DLS --> BL
    DLS -. implements .-> LS
    LS --> TUI
    LS --> CLI
```

### Key Modules Implemented

1. **Domain Adapter** ([`src/adapters/beancount_target.py`](../../src/adapters/beancount_target.py)):
   - Added [`beancount_to_transaction()`](../../src/adapters/beancount_target.py) to convert parsed Beancount AST entries into domain [`Transaction`](../../src/models/transaction.py) and [`Posting`](../../src/models/transaction.py) models.
2. **Core Ledger Service** ([`src/ledger/service.py`](../../src/ledger/service.py)):
   - Defined [`LedgerService`](../../src/ledger/service.py) protocol and [`DefaultLedgerService`](../../src/ledger/service.py).
   - Scans and deduplicates entries across `ledger/main.beancount`, `ledger/invoices.beancount`, and all date-stamped journals.
   - Provides reverse-chronological sorting, multi-attribute text filtering, and aggregate balance calculations (`get_account_balances()`).
3. **Terminal UI Overhaul** ([`src/cli/tui.py`](../../src/cli/tui.py)):
   - **Tab 1: Ledger** (`1`): Default view showing recent transactions, payees, narrations, accounts, and colorized amounts.
   - **Live Filter (`/`)**: Focuses search bar; live updates the table; `Esc` or `Enter` returns focus to table navigation.
   - **Inspect Postings (`Enter`)**: Toggles detail drawer showing full multi-leg postings, amounts, and metadata.
   - **Tabs Reordered**: `1` Ledger (default), `2` Invoices, `3` Clients, `4` Overview & Config.
4. **CLI Ledger Commands** ([`src/cli/ledger.py`](../../src/cli/ledger.py)):
   - `ab ledger list` (or `ab ledger`): Tabular transaction list with `--query`, `--account`, `--since`, `--until`, and `--limit`.
   - `ab ledger balances`: Net balance totals per account across the ledger.

---

## Consequences

### Positive
- **Cohesive Accounting UX**: Ledger transactions from Plaid sync, bank CSV imports, invoices, and payment receipts are now unified in a single, responsive view.
- **Architectural Purity**: Presentation components in Textual and Click know nothing about Beancount AST parsing or journal file locations, depending solely on the `LedgerService` protocol and domain models.
- **Strict verkit Compliance**: Keyboard-driven navigation with vim keys (`j`/`k`, `g`/`G`, `ctrl+d`/`ctrl+u`), no buttons, borderless styling, and footer bindings.

### Trade-offs
- In-memory parsing scales effortlessly for thousands of entries, but as ledger files grow into hundreds of thousands of entries over many years, an index/caching layer may eventually be introduced to the service without altering the protocol.
