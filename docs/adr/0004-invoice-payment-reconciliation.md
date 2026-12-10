# 0004. Reconcile a Plaid deposit to an open invoice

Date: 2026-12-09
Status: Accepted

## Context & Problem Statement

Sending an invoice is an email with a PDF. No funds move that day, and nothing is available in the bank account. Invoice 1063 was emailed on 2026-11-30. The Chase deposit arrived on 2026-12-04: `Assets:Bank:Checking` 5,300.00 USD, payee `ACME VENDOR PMT`.

Accrual accounting would record a receivable and income on the invoice date, then clear the receivable against the bank on the deposit date. Those two receivable lines are equal and opposite. A ledger view that shows the receivable instead of the bank makes the invoice and the payment look like they sum to zero. The cash is still in the bank, and the income is still recognized. That presentation is the wrong one for these books.

The ACH description does not contain the invoice number. Amount, client, and date are the evidence.

## Decision Drivers

- A Plaid transaction is identified by `plaid_id` and is not rewritten into a new transaction.
- Income is recognized when the deposit clears, not when the email is sent.
- An automatic match has one answer. Every other case waits for a person.
- Running the sync again does not apply the same link twice.
- A receivable must not be the amount shown for a transaction that also has a bank posting.

## Decision Outcome

These books are cash basis. `mark_sent` moves the invoice file and does not append a ledger entry.

A reconciler completes the existing Plaid transaction and marks the invoice paid. It does not append a second bank posting. The completed deposit debits the bank for the amount that arrived and credits the invoice's income lines (and a reimbursement line when the invoice has one).

For the 1063 deposit the completed postings are:

```beancount
Income:Consulting:Acme  -2,000.00 USD
Income:Consulting:Acme  -1,050.00 USD
Income:Consulting:Acme  -2,250.00 USD
Assets:Bank:Checking  5,300.00 USD
```

The transaction metadata gains `invoice_id: "1063"` and `basis: "cash"`. The invoice is marked paid on the bank date, 2026-12-04. The ledger shows +5,300.00 on that date and nothing on the email date.

An automatic match requires all of the following:

- The Plaid transaction is cleared. `plaid_pending` is `False`.
- The bank posting is a deposit.
- The amount equals the open balance of exactly one sent invoice, to the cent.
- The payee or narration contains an alias stored on that client. Acme's alias is `ACME`.
- The deposit date is no more than 5 days before the invoice date. A later deposit still matches.
- That `plaid_id` is not already linked to an invoice.

Zero matches or two matches stay unmatched. One deposit that pays two invoices stays unmatched. A near amount stays unmatched. The person then sets the invoice id.

The link is stored on the Plaid transaction. A later sync sees `invoice_id` on that `plaid_id` and leaves the posting in place.

Each decision is one JSON file under the book's `reconciliations/YYYY/MM/` directory. The name is `link-<plaid_id>.json` or `review-<plaid_id>.json`. The file is written once and is not edited. A later link is a second file. The record holds the rule, the amount, both dates, the alias, the ledger file, and the hash of the transaction before and after the edit.

`mark_paid` moves the invoice directory from `sent/<year>/<id>/` to `paid/<year>/<id>/`. When the cash came from Plaid, it does not call `format_invoice_paid_beancount`, because that would post the bank a second time. A payment recorded without a Plaid line uses that formatter: bank debit, income credits, no receivable.

Each invoice lives in its own directory, so the PDF, the TOML, and the supplemental documents move as one folder.

An earlier link posted the 1063 deposit against accounts receivable and left the email-date receivable in the ledger. That link file stays as it was written. The cash-basis correction is a new reconciliation file. It does not edit the original.

## Consequences

- `ab plaid` still writes a one-sided bank posting. The reconciler fills in the income credits when a sent invoice matches.
- `ab invoice mark-paid` writes one bank posting and the income credits. It is the path for a payment that did not come through Plaid.
- Client config gains the bank alias used by the matcher.
- Unpaid invoices, including 1064, do not appear in the ledger.
