# AGENTS.md — autobean

Automated accounting using Beancount, Plaid bank feeds, and AWS.

## Setup

```bash
uv venv
source .venv/bin/activate
uv sync --extra dev    # installs all deps including dev (CDK, pytest)
```

- **Package manager**: `uv` only — do not use `pip` or `pip-compile`.
- **Python**: >=3.12. No lockfile yet; `uv sync` resolves on the fly.
- **Env**: `.env` is gitignored. Never commit secrets.

## Commands

| Action | Command |
|---|---|
| Run tests | `pytest` (testpaths = `tests/`) |
| CDK synth | `make synth` or `cdk synth` |
| Single test | `pytest tests/test_foo.py::test_bar -v` |
| Validate beancount | `bean-check ledger/main.beancount` |

Type checking: `mypy src/ tests/` after setup.
Lint and formatter not yet configured.

## Project structure

| Path | Purpose |
|---|---|
| `cdk/stacks/` | CDK stack definitions (DataPipeline, Invoicing) |
| `cdk/constructs/` | Reusable CDK constructs (PlaidSync) |
| `src/models/` | Pydantic domain models (Transaction, Posting, Account, Amount) |
| `src/adapters/` | Protocol-based source/target adapter interfaces |
| `src/fetcher/` | Plaid sync Lambda + Beancount journal adapter |
| `src/invoice/` | Invoice PDF generation + SES delivery Lambda |
| `src/importers/` | Bank CSV→Beancount importers (Chase, Amex) — stubs |
| `ledger/` | Beancount journal files (`main.beancount` is tracked; `*.beancount` gitignored) |
| `templates/` | Jinja2 HTML/CSS for invoice PDFs |
| `app.py` | CDK app entrypoint (synths both stacks) |

## State

Early-stage project. Phase 0 (tooling + domain models) is in progress. Many modules are stubs raising `NotImplementedError` or containing `# TODO` placeholders.

**Architecture**: All data flows through Pydantic domain models (`src/models/`). Sources/targets implement Protocol interfaces from `src/adapters/protocols.py`. Transforms between layers are pure functions.

## CDK

- `cdk.json` sets `"app": "python3 app.py"`.
- Lambda code is bundled from `src/` as-is (no build step).
- Lambda handler pattern: `src.<module>.handler.handler`.
- CDK outputs (`cdk.out/`) are gitignored.

## Beancount

- `ledger/config.py` is the `bean-extract` import config (empty; Phase 3).
- `bean-extract config.py <csv>` is the manual import workflow.
- Accounts use Beancount-style `Assets:Bank:Checking`, `Expenses:Food:Dining`, etc.
