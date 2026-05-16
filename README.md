# autobean

Automated accounting using Beancount, Plaid bank feeds, and AWS infrastructure.

## Stacks

- **DataPipeline** — Hourly Plaid sync → CSV → Beancount journal, stored in S3
- **Invoicing** — Manual or scheduled invoice generation (Jinja2 → PDF) sent via SES

## Quickstart

```bash
uv venv
source .venv/bin/activate
uv sync --group dev
cdk synth
```

## Structure

| Path | Purpose |
|---|---|
| `cdk/` | AWS infrastructure (CDK stacks + constructs) |
| `src/fetcher/` | Plaid → CSV → Beancount pipeline |
| `src/invoice/` | Invoice generation and delivery |
| `src/importers/` | Bank-specific CSV importers |
| `ledger/` | Beancount journal files |
| `templates/` | Invoice HTML/CSS templates |

See [PLAN.md](PLAN.md) for full roadmap.
