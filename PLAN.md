# PLAN — autobean Automated Accounting

## Vision

Automated double-entry bookkeeping using Beancount, Plaid for bank feeds,
AWS for infrastructure, and custom invoicing. All data stored as plain text,
version-controlled with git, and archived to S3.

## Architecture

```
                     ┌─────────────────┐
                     │   Plaid API      │
                     └────────┬────────┘
                              │ hourly (EventBridge)
                              ▼
                     ┌─────────────────┐
                     │  fetcher Lambda  │──► S3 (raw CSVs)
                     │  (Plaid → CSV)   │
                     └────────┬────────┘
                              │
                              ▼
                     ┌─────────────────┐
                     │  convert.py      │──► S3 (beancount entries)
                     │  (CSV → journal) │
                     └────────┬────────┘
                              │
                    ┌─────────┴──────────┐
                    ▼                    ▼
            ┌──────────────┐   ┌──────────────────┐
            │ Fava (review) │   │ invoice Lambda    │──► SES → Client
            └──────────────┘   │ (Jinja2 → PDF)    │
                               └──────────────────┘
                                      │ manual or cron
                                      │ (EventBridge)
```

---

## Checklist

### Phase 1 — Foundation

- [ ] Initialize git repo
- [ ] Create `pyproject.toml` with uv config (deps: beancount, boto3,
      plaid-python, jinja2, weasyprint, aws-cdk-lib)
- [ ] Create `requirements-dev.txt` for CDK
- [ ] Create `cdk.json` pointing to `app.py`
- [ ] Create `app.py` with DataPipelineStack and InvoicingStack
- [ ] Create `cdk/stacks/data_pipeline.py` — S3 buckets, IAM roles,
      Lambda function stubs
- [ ] Create `cdk/stacks/invoicing.py` — invoice S3 bucket, SES identity,
      Lambda function stub
- [ ] Create `cdk/constructs/plaid_sync.py` — reusable construct placeholder
- [ ] Create `src/fetcher/handler.py` — stub Lambda handler
- [ ] Create `src/invoice/handler.py` — stub Lambda handler
- [ ] Create `.gitignore` (Python + CDK + .env + `__pycache__`)
- [ ] Create `ledger/main.beancount` — skeleton chart of accounts
- [ ] Run `cdk synth` to verify stacks compile

### Phase 2 — Bank Feed Ingestion

- [ ] Register Plaid developer account, get client_id + secret
- [ ] Store Plaid credentials in Secrets Manager (via CDK)
- [ ] Implement `src/fetcher/handler.py`:
  - Read Plaid secrets from Secrets Manager
  - Call Plaid `/transactions/sync` for each account
  - Write CSVs to raw S3 bucket (partitioned by date/account)
- [ ] Implement `src/fetcher/convert.py`:
  - Read CSV → Beancount journal entries using beancount's API
  - Payee detection, account mapping, deduplication via txn IDs
  - Write processed entries to S3
- [ ] Add EventBridge rule (hourly) → Lambda fetcher
- [ ] Add manual trigger (SQS or direct invoke) for ad-hoc sync
- [ ] Test end-to-end with Plaid sandbox
- [ ] Add CloudWatch alarms for failures

### Phase 3 — Beancount Ledger & Import

- [ ] Expand `main.beancount` with full chart of accounts:
  - Assets (checking, savings, credit cards)
  - Liabilities (loans, mortgages)
  - Income (salary, freelance, interest)
  - Expenses (by category)
  - Equity
- [ ] Create `ledger/config.py` — bean-extract config pointing to importers
- [ ] Implement `src/importers/chase.py` — Chase CSV → Beancount entries
- [ ] Implement `src/importers/amex.py` — Amex CSV → Beancount entries
- [ ] Verify manual workflow: download CSV → `bean-extract` → review → commit
- [ ] Set up Fava locally for visualization and manual review
- [ ] Add `bean-check` validation to CI/CD

### Phase 4 — Invoicing

- [ ] Create `templates/invoice.html` — Jinja2 template
- [ ] Create `templates/invoice.css` — print-friendly styling
- [ ] Implement `src/invoice/models.py` — Invoice dataclass
- [ ] Implement `src/invoice/generator.py` — Invoice → Jinja2 → WeasyPrint PDF
- [ ] Implement `src/invoice/handler.py` — gen PDF → SES send
- [ ] API Gateway endpoint for manual invoice triggers
- [ ] EventBridge rule for scheduled/recurring invoices
- [ ] Add invoice tracking to ledger (AR + Income accounts)

### Phase 5 — Hardening

- [ ] Error handling: DLQ + dead-letter processing
- [ ] Deduplication: track Plaid transaction IDs
- [ ] Secrets: all credentials in Secrets Manager
- [ ] Monitoring: CloudWatch dashboards
- [ ] Unit tests for CSV parser, invoice generator, beancount conversion
- [ ] Integration tests with Plaid sandbox
- [ ] CDK snapshot tests
- [ ] CI/CD pipeline (GitHub Actions)
