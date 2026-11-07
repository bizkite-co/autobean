# 0001. Bank Account Connection via Plaid Link & Ephemeral Local Server

Date: 2026-11-05
Status: Accepted

## Context & Problem Statement

Autobean provides automated accounting by pulling live bank transactions via Plaid and mapping them into Beancount double-entry journals.

Previously, `config/accounts.json` held a static placeholder sandbox token (`access-sandbox-34598236-e203-4f27-a6fa-44e677ea7152`). Over time, sandbox items and real bank connections encounter `ITEM_LOGIN_REQUIRED`:
```json
{
  "error_code": "ITEM_LOGIN_REQUIRED",
  "error_message": "the login details of this item have changed (credentials, MFA, or required user action)... use Link's update mode to restore the item to a good state"
}
```

Autobean lacked an automated mechanism to:
1. Allow users to securely authenticate with their financial institutions.
2. Exchange Plaid `public_token`s for permanent `access_token`s.
3. Automatically discover accounts (checking, savings, credit cards) and configure their Beancount account mappings.
4. Seamlessly re-authenticate expired items in Plaid Link's *update mode* without losing historical transaction state or mappings.

Furthermore, `AGENTS.md` imposes a strict architectural constraint:
> **Core API Separation**: Neither the CLI (`src/cli/`) nor the TUI (`src/cli/tui.py`) may hold business or domain logic. All workflow orchestration, state transitions, ledger mutations, reports, and sync operations must live in core API services behind Protocols.

---

## Decision Drivers

- **Security & Compliance**: Modern banking institutions enforce OAuth redirection, MFA, and regulatory disclosures. Terminal scraping or collecting user passwords directly in CLI is unacceptable and prohibited by Plaid. Plaid Link running in a trusted browser is mandatory.
- **Seamless Local Developer Experience**: A local desktop/CLI user should be able to run a single command (`ab plaid connect`) and have their browser open directly into the Link modal, complete the bank login, and have credentials securely stored without copying and pasting tokens.
- **Resilience to Expired Sessions**: Session expiration (`ITEM_LOGIN_REQUIRED`) must be recoverable with a simple re-authentication command (`ab plaid reconnect`) that preserves existing account ID mappings.
- **Fast Headless CI / Testing**: Automated tests and rapid development environments must be able to generate and connect fresh sandbox accounts programmatically (`ab plaid connect --sandbox`) without spawning a browser.
- **Strict Protocol Separation**: Token exchange, account discovery, and storage must be contained within core API services (`src/bank/`), keeping Click CLI and Textual TUI strictly as thin presentation layers.

---

## Considered Options

1. **Option 1: Manual Token Exchange via External Web Dashboard / cURL**
   - *Pros*: Zero webserver code in the repository.
   - *Cons*: Poor user experience; error-prone; requires users to manually copy/paste tokens and edit JSON files.
2. **Option 2: Embedded Webview Inside Terminal / TUI**
   - *Pros*: Keeps everything inside the terminal.
   - *Cons*: Heavy native dependencies, fragile across OS environments (Linux/WSL/macOS), lacks official OAuth redirect support required by major banks (Chase, Wells Fargo, BofA).
3. **Option 3: Ephemeral Local HTTP Callback Server + Browser Flow + Headless Sandbox Endpoint (Chosen)**
   - *Pros*: Fully compliant with bank OAuth standards; seamless one-click browser experience; zero external dependencies beyond Python standard library (`http.server`); supports headless testing.
   - *Cons*: Requires an available local port (`127.0.0.1:4321`) and browser access for production banks.

---

## Decision Outcome

We chose **Option 3**. The architecture consists of four distinct components:

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant CLI as Presentation Layer (ab plaid connect / TUI)
    participant Core as BankConnectionService (src/bank/service.py)
    participant Server as Ephemeral HTTP Server (src/bank/link_server.py)
    participant Browser as Web Browser (Plaid Link)
    participant Plaid as Plaid API
    participant Store as AccountsStore (config/accounts.json)

    User->>CLI: ab plaid connect (or TUI Command)
    CLI->>Core: create_link_token()
    Core->>Plaid: POST /link/token/create
    Plaid-->>Core: link_token (link-...)
    Core->>Server: Start local listener on 127.0.0.1:4321
    Core->>Browser: webbrowser.open("http://127.0.0.1:4321")
    Browser->>User: Display Plaid Link Modal
    User->>Browser: Select Bank & Complete Authentication
    Browser->>Server: POST /callback { public_token, metadata }
    Server->>Core: Return public_token
    Core->>Plaid: POST /item/public_token/exchange
    Plaid-->>Core: access_token, item_id
    Core->>Plaid: POST /accounts/get
    Plaid-->>Core: Accounts list (Checking x1234, Savings x5678)
    Core->>Store: Persist item & account mappings
    Server-->>Browser: Show "Successfully connected! Return to terminal"
    Server->>Server: Graceful Shutdown
    Core-->>CLI: Return connection summary
    CLI-->>User: Display formatted mappings table
```

### Key Modules Implemented

1. **Protocol & Core Service** ([`src/bank/service.py`](../../src/bank/service.py)):
   - Defined [`BankConnectionManager`](../../src/bank/service.py) protocol and [`DefaultBankConnectionService`](../../src/bank/service.py).
   - Encapsulates Link token creation, public token exchange, account metadata inspection, and Beancount account inference.
   - Provides programmatic sandbox creation via `create_sandbox_item()` using Plaid's `/sandbox/public_token/create` endpoint.
2. **Ephemeral Callback Server** ([`src/bank/link_server.py`](../../src/bank/link_server.py)):
   - Runs a lightweight `HTTPServer` on `127.0.0.1:4321` (with automatic fallback to consecutive ports `4322-4330` if busy).
   - Serves an HTML page embedding the official Plaid Link JavaScript SDK (`https://cdn.plaid.com/link/v2/stable/link-initialize.js`).
   - Captures `public_token` on `/callback`, sets a completion event, and shuts down cleanly.
3. **Configuration Storage** ([`src/bank/store.py`](../../src/bank/store.py)):
   - [`AccountsStore`](../../src/bank/store.py) manages reading and writing `config/accounts.json`.
   - Merges newly connected items or updates existing items without overwriting other configured feeds.
4. **Presentation Commands** ([`src/cli/plaid.py`](../../src/cli/plaid.py) & [`src/cli/tui.py`](../../src/cli/tui.py)):
   - `ab plaid connect`: Launches interactive browser Link flow.
   - `ab plaid connect --sandbox [--replace]`: Programmatically connects fresh sandbox accounts without a browser.
   - `ab plaid reconnect [TOKEN]`: Launches Link in update mode for resolving `ITEM_LOGIN_REQUIRED`.
   - `ab plaid accounts`: Lists all connected items, masked tokens, and account mappings.
   - `ab plaid sync`: Performs transaction sync with descriptive recovery instructions if an item requires login.
   - Integrated into TUI Command Palette (`ctrl+p`) and Overview Tab (`4`).

---

## Consequences

### Positive
- **Security**: Autobean never handles or stores sensitive bank login credentials or passwords.
- **Full OAuth Compatibility**: Major financial institutions requiring bank-hosted OAuth redirects function out of the box in the user's browser.
- **Zero Token Management Friction**: Users no longer need to copy/paste tokens or manually craft `config/accounts.json`.
- **Clean Error Recovery**: When `ITEM_LOGIN_REQUIRED` occurs, `ab plaid reconnect` immediately restores connectivity without database/journal disruptions.
- **Robust Testing**: CI and unit tests can run end-to-end sandbox account creation and transaction sync programmatically without external browser dependencies.

### Trade-offs & Operational Considerations
- **Local Browser Requirement**: Interactive production linking requires a graphical environment capable of running a web browser. For headless remote cloud instances, connection can be initiated locally and the resulting `config/accounts.json` deployed via AWS Secrets Manager.
- **Port Availability**: The ephemeral server requires binding a local loopback port (`127.0.0.1:4321`), mitigated by scanning up to 10 fallback ports.
