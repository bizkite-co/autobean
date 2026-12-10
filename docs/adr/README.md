# Architecture Decision Records (ADRs)

This directory documents the significant architectural and design decisions for **Autobean**.

## Format
Our ADRs follow the [Michael Nygard](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions) / MADR format:
- **Context**: The background, drivers, and constraints that led to the decision.
- **Decision**: The architectural approach, interfaces, and patterns adopted.
- **Consequences**: The resulting benefits, trade-offs, and operational expectations.

## Index of Decisions

| ADR | Title | Date | Status |
|---|---|:---:|:---:|
| [0001](0001-plaid-bank-connection.md) | Bank Account Connection via Plaid Link & Ephemeral Local Server | 2026-11-05 | **Accepted** |
| [0002](0002-primary-ledger-display.md) | Primary General Ledger Display & Core LedgerService Separation | 2026-11-04 | **Accepted** |
| [0003](0003-miller-column-station.md) | Miller-column station for the Autobean TUI | 2026-12-08 | **Accepted** |
| [0004](0004-invoice-payment-reconciliation.md) | Reconcile a Plaid deposit to an open invoice | 2026-12-09 | **Accepted** |
| [0005](0005-books-per-environment.md) | Production books are global, and the dev checkout uses UAT data | 2026-12-09 | **Accepted** |
