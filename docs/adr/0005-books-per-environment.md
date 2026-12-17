# 0005. Production books are global, and the dev checkout uses UAT data

Date: 2026-12-09
Status: Accepted

This replaces the earlier idea that `.gwt/main` was the production book. That worktree is an old checkout of `main`. It is not a data directory.

## Context & Problem Statement

`ab plaid` writes `./ledger`, `./config/accounts.json`, and `./.autobean` in the current directory. `PLAID_ENVIRONMENT` only selects the Plaid host. On 2026-12-09 a production Chase login was run in the `uat` checkout because `.gwt/main` could not run `ab`. The command worked, and the sandbox downloads stayed in the same tree as the new Chase download.

The installed package, `abean` 0.1.5, has the same relative paths. It defaults to sandbox and does not read the production 1Password secret. Run from another folder, it creates a new empty `ledger/` and `config/` there. The folder name does not choose UAT or production.

Committed `main` was fast-forwarded through v0.1.5. That release still writes `./ledger` and still defaults to sandbox. `.gwt/main` has no `.venv`. Merging this change into `main` and releasing it is what makes the installed command use the global books.

## Decision Drivers

- The installed command is usable from any directory.
- The development repo runs its own code.
- The default book is production.
- Sandbox activity stays out of the production book.
- The production Chase connection is not opened a second time.

## Decision Outcome

Code and data are different choices.

The development repo runs the checkout's code. Every other directory runs the installed `abean`. After `uat` is merged into `main`, `.gwt/main` is removed. It is not recreated as a second book.

Production data lives in one directory, `~/.local/share/abean`. The installed command uses that directory from any working directory. `PLAID_ENVIRONMENT` defaults to `production`, and an unset secret uses `op://Private/Plaid/PROD/password`.

Inside this repo, `.envrc` selects the book from the branch. `main` sets `AUTOBEAN_HOME` to `~/.local/share/abean` and uses `prod.env`. Any other branch, including `uat`, sets `AUTOBEAN_HOME` to `~/.local/share/abean-uat` and uses `uat.env`. `AUTOBEAN_CONTEXT=production` overrides the branch. It selects the production book, the production Plaid host, and the production secret together, and it drops `PLAID_SECRET` from the shell. A gitignored `.envrc.local` can export that variable for this checkout. The installed command has no branch, so an unset `AUTOBEAN_HOME` and an unset `AUTOBEAN_CONTEXT` are the production book.

`ab` reads and writes the ledger, client files, vendor records, `config/accounts.json`, and Plaid cursors under `AUTOBEAN_HOME`. Those directories are account data. The working directory and the installed package do not hold them. `clients/`, `ledger/`, and `vendors/` are siblings in the book home. Schema files ship inside the program and are copied into `clients/` when the book opens, so a client file can keep a relative `#:schema` path.

The production bank item is already in `config/accounts.json`. That file moves to `~/.local/share/abean`. The bank is not connected again.

These files are sandbox downloads and do not move into the production book:

- `ledger/2026/11/05/plaid.beancount`
- `ledger/2026/11/10/plaid.beancount`
- `ledger/2026/12/06/plaid.beancount`
- `.autobean/cursors/access-sandbox-*`
- `.autobean/dedup/access-sandbox-*`

`ledger/2026/12/10/plaid.beancount` is the production bank download. It moves to the production book, with `ledger/invoices.beancount` and the production cursor `.autobean/cursors/access-production-*`. `ledger/intuit/` stays out of git. Client invoice files stay on the machine, in the book home, and out of the public repo. The same book home holds `vendors/`.

On 2026-12-10 the bank account file, the 2026-12-10 Plaid journal, the production cursor, and `ledger/invoices.beancount` were moved into `~/.local/share/abean`. The three sandbox Plaid journals and the sandbox cursors were moved into `~/.local/share/abean-uat`. Each directory has an `environment` file. `ab plaid` refuses to write when `PLAID_ENVIRONMENT` does not match that file. `ab` reads the ledger and the account file from `AUTOBEAN_HOME`. Client invoice files are not part of the published program.

## Consequences

- The checkout code now uses `AUTOBEAN_HOME`. The published 0.1.5 command still writes the current directory and still defaults to sandbox, until a release from `main` replaces it.
- Open a new shell in this repo so direnv picks up `AUTOBEAN_HOME`. This checkout is `uat`, so that shell uses the sandbox book.
- Connecting Chase from `.gwt/main`, or from a new folder, would create a second production item. The existing token moves with `config/accounts.json` instead.
