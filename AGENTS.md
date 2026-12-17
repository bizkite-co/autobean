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
- **Env**: `.env` and `uat.env`/`prod.env` are gitignored. Never commit secrets.
- **Tooling**: `mise` manages Python/uv versions; `direnv` loads `.envrc` (auto-selects env + AWS profile by branch via `uat.env`/`prod.env`).
- **AWS profiles**: `autobean-uat-agent` for sandbox account `143544032553`. `autobean-prod-agent` for production account `227046208770`.

## Commands

| Action | Command |
|---|---|
| Run tests | `make test` or `pytest` |
| Type-check | `make lint` or `mypy src/ tests/` |
| CDK synth | `make synth` |
| CDK diff or deploy | `make diff`, `make deploy-books`, `make deploy` |
| Single test | `pytest tests/test_foo.py::test_bar -v` |
| Validate beancount | `bean-check ledger/main.beancount` |
| CLI — Plaid sync | `abean plaid` |
| CLI — Import CSV | `abean import chase <file>` or `abean import amex <file>` |
| CLI — Run all | `abean run` (Plaid + inbox CSVs) |

Type checking: `mypy src/ tests/` (37 source files pass).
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
| `src/importers/` | Bank CSV→Beancount importers (Chase, Amex) |
| `ledger/main.beancount` | Tracked skeleton chart. The journal itself is account data in the book home |
| `src/invoice/schemas/` | Client and invoice JSON schemas. The program copies them into the book |
| `clients/`, `ledger/`, `vendors/` | Account data under the book home, not under the checkout or the install |
| `inbox/` | Drop CSV files here for `abean run` to auto-import and remove |
| `templates/` | Jinja2 HTML/CSS for invoice PDFs |
| `app.py` | CDK app entrypoint (synths both stacks) |

## State

Phase 0-3 (tooling, domain models, Plaid sync, CSV import) is complete. Phase 4 (invoice pipeline) is next.

**Architecture**: All data flows through Pydantic domain models (`src/models/`). Sources/targets implement Protocol interfaces from `src/adapters/protocols.py`. Transforms between layers are pure functions.

**Guardrail — Core API Separation**: Neither the CLI (`src/cli/`) nor the TUI (`src/cli/tui.py`) may hold business or domain logic. All workflow orchestration, state transitions, ledger mutations, reports, and sync operations must live in core API services (e.g. `src/invoice/service.py`, `src/orchestrator/`) behind Protocols. Both the Click CLI and Textual TUI are strictly thin presentation layers invoking those shared APIs.

## Checkouts

The root checkout is branch `uat`: sandbox account `143544032553`. `.gwt/main` is branch `main`: production account `227046208770`. Development and tests happen on `uat`. Production commands run in `.gwt/main`.

A file that is only modified in one checkout is not in the other. `git merge` moves commits, not uncommitted edits. Tell the user to run a command in `.gwt/main` only when that command is in the commit `main` is on, and name the commit. Do not add a third AWS account for this split.

## CDK

- `cdk.json` sets `"app": "uv run --extra dev python app.py"`.
- `make diff`, `make deploy-books`, and `make deploy` create the CDK toolkit when this account and region do not have one. `make bootstrap` updates the toolkit even when it already exists.
- Book buckets are `{AUTOBEAN_ACCOUNT}-abean-books-prod` and `{AUTOBEAN_ACCOUNT}-abean-books-uat`. This checkout defaults `AUTOBEAN_ACCOUNT` to `bizkite`. Another owner sets their own name in `.envrc.local`. `AUTOBEAN_S3_BUCKET` overrides the name for one upload.
- `ab sync` backs up the book home only: `~/.local/share/abean` for production and `~/.local/share/abean-uat` for sandbox. `ledger/` is the journal. Vendor accounts and later account collections are sibling directories there, for example `vendors/`. `.gwt` holds other git worktrees and stays hidden. The sync also stores `config/accounts.json` and Plaid cursor and dedup state under the item id. It does not upload a git checkout, `sources/`, or `.autobean` under its local names. The local names of the cursor files are bank access tokens.
- Lambda code is bundled from `src/` as-is (no build step).
- Lambda handler pattern: `src.<module>.handler.handler`.
- CDK outputs (`cdk.out/`) are gitignored.

## Public repo

Git and PyPI publish the program. They do not publish a company's books. Client invoice files, vendor records, the ledger, the invoice activity log, bank questionnaires, and invoice PDFs stay out of git. `src/invoice/schemas/` and `ledger/main.beancount` are templates. The book home (`~/.local/share/abean` or `~/.local/share/abean-uat`) holds `clients/`, `ledger/`, and `vendors/`, and it is the backup source for `ab sync`. `ab` reads that home from any working directory. An unset `AUTOBEAN_HOME` and an unset `AUTOBEAN_CONTEXT` are the production book.

## Beancount

- `ledger/config.py` is the `bean-extract` import config (empty; Phase 3 — primary workflow is via `abean import`).
- `bean-extract config.py <csv>` is the manual import workflow.
- Accounts use Beancount-style `Assets:Bank:Checking`, `Expenses:Food:Dining`, etc.

<!-- verkit:agent-guide -->
## verkit conventions

This project depends on `verkit`. Before touching TUI, theme, style, or
dev-setup code, run `verkit conventions` (or read `verkit/agent_guide.md` in
the installed package). Key rules: vim-style navigation via
`verkit.keys.VIM_BINDINGS`, shared theme via `verkit.theme`, no borders (color
and formatting instead), no buttons (keyboard-driven `BINDINGS` + `Footer`
instead), and local verkit dev override through `mise` only (never in
`pyproject.toml`).
