# Sources

Raw downloads live here. The ledger is the set of books.

`sources/intuit/` is gitignored. It holds the Intuit data download, including
bank transactions, QuickBooks categories, TurboTax returns, and a credentials
file. Do not commit it, log it, or attach the credentials file to anything.

The 2026-10-21 download is `sources/intuit/2026-10-21/`. The transactions to
import are the `SharedData/FinancialData/transactions_realms_*.txt` shards.
Account names and masks are in `accounts_realms_*.txt`. Leave the TurboTax
PDFs and the credentials file in this folder.

Import rules for that download:

- Bring in every transaction, including ones QuickBooks marked Uncategorized.
- A categorized row posts to the mapped expense or income account.
- An uncategorized row posts to `Expenses:Uncategorized` or
  `Income:Uncategorized` and is flagged `!` so it can be classified here.
- Keep the QuickBooks category and Schedule C line as transaction metadata.
  That is the tax record from the bookkeeping side.
- Credit-card payments and transfers post between asset accounts.
- Dedupe on the Intuit transaction id.
- The filed returns stay as source documents. A tax-year report reads the
  ledger. Copying return totals into the books would count the same income twice.

Import the download with:

```bash
ab import intuit sources/intuit/2026-10-21/dg2_ad991d94-cbd1-4444-ac5a-66dc318ec5b4.zip
```

The command writes `ledger/intuit/qbse.beancount`. Running it again adds only
rows whose Intuit id is not already in the ledger. A bank transaction id or
server id also skips a row when that id is unique in the download and unique
in the ledger. A matching date, amount, account mask, and description from
another source (a later Plaid import that stores `dedup-fingerprint`) is
skipped once.

`inbox/` stays the drop folder for a new bank CSV. Those files are removed
after import. `sources/` is the permanent archive.
