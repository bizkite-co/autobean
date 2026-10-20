# Automated Accounting System — Requirements Document

## 1. Core Accounting Engine

**Options evaluated:** [hledger](https://hledger.org) (Haskell) vs [Beancount](https://beancount.github.io) (Python)

| Capability | hledger | Beancount |
|---|---|---|
| Double-entry ledger | Yes | Yes |
| CSV import | Built-in rule system | Community importers + `bean-extract` |
| OFX/QFX import | Via CSV conversion | Native via `beancount-import` |
| API/plugin extensibility | Haskell API | Python (native) |
| Web UI | `hledger-web` (basic) | Fava (feature-rich) |
| ML categorization | No | `smart_importer` plugin |
| Community importer libs | Fewer | Many (Chase, Amex, Stripe, etc.) |
| Active maintenance | Quarterly releases | Regular |

## 2. Automated Bank Feed Fetching

**Neither tool provides native auto-fetch.** Both rely on users downloading CSVs or placing files in a directory.

**Approach:** Use [Plaid API](https://plaid.com) (or bank-specific OFX endpoints) to pull transactions programmatically.

- Plaid supports 12,000+ US financial institutions
- Use Plaid's `/transactions/sync` endpoint for incremental updates
- For banks not on Plaid: fall back to manual CSV download or OFX direct connect
- Run on a cron schedule (e.g., hourly) via AWS Lambda or EC2
- Plaid's free tier allows 100 connected items; paid tiers for production
- Alternative: [Salt Edge](https://www.saltedge.com) or [Yodlee](https://www.yodlee.com) as Plaid alternatives
- Alternative: `ofxclient` Python library for direct OFX connections (works with many US banks without Plaid)

## 3. Invoice Generation & Sending

| Capability | hledger | Beancount |
|---|---|---|
| Track AR/receivables | Yes (manual ledger entries) | Yes (manual ledger entries) |
| Invoice generation | Example bash+pandoc scripts in repo | Pandoc + custom Python |
| Invoice sending | Not built-in | Not built-in |
| Scheduled invoices | Not built-in | Not built-in |
| Email delivery | Not built-in | Not built-in |

**Approach:** Build custom invoice service:

- Invoice data stored as ledger entries (AR tracking)
- Generation: Python script reads ledger data → populates template (Jinja2) → renders PDF (WeasyPrint or ReportLab)
- Sending: AWS SES API for outbound email
- Scheduling: AWS EventBridge → Lambda trigger for recurring invoices
- Manual: Web UI trigger or CLI command
- Invoice templates stored in S3 or local repo

## 4. Data Storage & Sync

- Ledger files are plain text (`.hledger` / `.beancount`)
- Store primary copy on local filesystem or EFS
- Sync to S3 bucket via `aws s3 sync` (cron or EventBridge)
- Git repository for version history (store both on S3 and GitHub/GitLab)
- S3 lifecycle policies for archival
- Document attachments (invoice PDFs, bank statements) also in S3

## 5. AWS Infrastructure

| Component | Service | Purpose |
|---|---|---|
| Compute | Lambda or ECS Fargate | Run Plaid fetcher, import scripts, invoice gen |
| Schedule | EventBridge | Hourly bank fetch, scheduled invoices |
| Email | SES | Outbound invoice delivery |
| Storage | S3 | Ledger archives, invoice PDFs, documents |
| API Gateway | Optional | REST API for manual invoice trigger |
| Secrets | Secrets Manager | Plaid credentials, bank creds, API keys |

## 6. Recommendation

**Beancount** is the better choice for this use case:

1. **Python ecosystem** — Easier to write custom importers, invoice generators, and automation scripts without learning Haskell
2. **Richer import tooling** — `beancount-import` web UI, `smart_importer` ML categorization, broader community importer library
3. **Fava** — Mature web interface for reviewing transactions, running reports, and manual intervention
4. **Python + AWS Lambda** — Native AWS Lambda runtime means your data pipeline can run serverless without container overhead

The hybrid architecture:

```
Plaid API ──► Lambda (fetch + convert) ──► Beancount ledger ──► S3
                                                 │
Manual invoice trigger ──► Lambda (gen PDF) ──► SES ──► Client
EventBridge (cron) ──────► Lambda (gen PDF) ──► SES ──► Client
```

## 7. Open Questions

- Which banks/institutions need to be supported? (Determines Plaid vs OFX fallback)
- Single-entity or multi-entity books?
- Number of monthly invoices?
- Need payment processing (Stripe integration) or just invoice delivery?
- Tax reporting requirements (1099, sales tax, VAT)?
- Multi-currency needs?
