# Beancount tools we should use before building

Beancount is the ledger. Autobean owns the invoice document, the client files, and the bank sync, then writes ordinary transactions into `ledger/`. The tools below already solve the neighboring jobs. Build an Autobean version only when the tool cannot see our files or our stations.

The catalog of the wider ecosystem is [Awesome Beancount](https://awesome-beancount.com/).

## Already solved

| Job | Use this | Why we do not rebuild it |
|---|---|---|
| Parse a journal, check that it balances, and expand includes | [Beancount](https://github.com/beancount/beancount) `bean-check` and `beancount.loader` | `LedgerService` already loads the files through this library. `ab check` already runs `bean-check`. |
| Ask questions of the journal (open receivables, expenses by account, a single `invoice_id`) | [beanquery](https://github.com/beancount/beanquery), command `bean-query` | An open invoice is the `Assets:AccountsReceivable` balance for that `invoice_id`. A SQL-like query answers it. A new report screen would repeat that. |
| Read the journal in a browser, with charts, a query box, and an errors page | [Fava](https://github.com/beancount/fava) | Fava is the maintained UI for the books. Our TUI is for the stations and the invoice draft, which Fava does not know about. |
| Turn bank CSV, OFX, or PDF exports into transactions | [beangulp](https://github.com/beancount/beangulp) | Beancount 3 moved importers here. Chase and Amex CSV importers in `src/importers/` are this kind of tool. A new bank format should be a beangulp importer, not a new screen. |
| Guess the account for an imported posting from past choices | [smart_importer](https://github.com/beancount/smart_importer) | This is the usual next step after an importer. Use it when the Intuit or bank rows still land in `Expenses:Uncategorized`. |
| Attach a PDF to the transaction that names it | Fava `link_documents`, and Beancount's `document` metadata | The sent PDF already lives next to the TOML. Linking that path from the journal entry is a metadata line, not a new store. |
| Fetch prices for stocks and funds | [beanprice](https://github.com/beancount/beanprice) | Nothing in the current books needs a price. Add this when a commodity account appears. |
| Forecast recurring transactions on top of Fava | `fava.plugins.forecast` | The retainer schedule lives in the client agreement and the pending station. Use the plugin only for a ledger-side forecast that the agreement does not already express. |

## What Autobean still owns

These are the gaps the tools above leave open:

- The invoice document: client agreement, hours, retainer, and the pending, sent, and paid stations.
- Rendering that document as plain text, HTML, and PDF, and sending it.
- Plaid Link and the transaction sync. Plaid is not a file drop, so beangulp does not cover it. The sync still ends by writing a Beancount file.
- The idempotent QuickBooks Self-Employed import. It writes a normal Beancount journal under `ledger/intuit/`. Recategorizing those rows later is a smart_importer job, not a second importer.

## How to decide

1. If the input is already a Beancount file, query it with `bean-query` or open it in Fava.
2. If the input is a bank file on disk, import it with beangulp.
3. If the input is a draft invoice or a station move, keep it in Autobean and emit the two journal transactions at send and at payment.
