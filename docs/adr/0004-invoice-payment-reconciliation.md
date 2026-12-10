# 0004. Reconcile a Plaid deposit to an open invoice

Date: 2026-12-09
Status: Accepted

## Context & Problem Statement

Sending an invoice records income and a receivable. The Plaid sync records the bank deposit as its own transaction. Invoice 1063 is both:

- `ledger/invoices.beancount`, 2026-11-10, `Assets:AccountsReceivable:Higginbotham` 5,300.00 USD and the matching income.
- `ledger/2026/12/10/plaid.beancount`, 2026-12-04, `Assets:Bank:Checking` 5,300.00 USD, payee `HIGGINBOTHAM INS VENDOR PMT V-08481`. That transaction has one posting.

The bank line is the cash. The invoice line is the income. Completing the bank line against the receivable clears the invoice. A second payment transaction would count the cash twice. `format_invoice_paid_beancount` writes `Assets:Bank:Checking` and the receivable, so it must not run when the cash already came from Plaid.

The ACH description does not contain the invoice number. Amount, client, and date are the evidence.

## Decision Drivers

- A Plaid transaction is identified by `plaid_id` and is not rewritten into a new transaction.
- Income is recognized when the invoice is issued.
- An automatic match has one answer. Every other case waits for a person.
- Running the sync again does not apply the same link twice.

## Decision Outcome

A reconciler completes the existing Plaid transaction and marks the invoice paid. It does not append a second bank posting.

For the 1063 deposit the completed posting is:

```beancount
Assets:AccountsReceivable:Higginbotham  -5,300.00 USD
```

The transaction metadata gains `invoice_id: "1063"`. The invoice is marked paid on the bank date, 2026-12-04.

An automatic match requires all of the following:

- The Plaid transaction is cleared. `plaid_pending` is `False`.
- The bank posting is a deposit.
- The amount equals the open balance of exactly one sent invoice, to the cent.
- The payee or narration contains an alias stored on that client. Higginbotham's alias is `HIGGINBOTHAM`.
- The deposit date is on or after the invoice date.
- That `plaid_id` is not already linked to an invoice.

Zero matches or two matches stay unmatched. One deposit that pays two invoices stays unmatched. A near amount stays unmatched. The person then sets the invoice id.

The link is stored on the Plaid transaction. A later sync sees `invoice_id` on that `plaid_id` and leaves the posting in place.

`mark_paid` still moves the invoice file from `sent/` to `paid/`. When the cash came from Plaid, it does not call `format_invoice_paid_beancount`.

## Consequences

- The code does not do this yet. `ab plaid` still writes a one-sided bank posting, and `ab invoice mark-paid` still writes a separate bank posting.
- The $5,300 pair stays as it is until that code runs. No second payment entry should be added by hand through the current paid-invoice journal.
- Client config gains the bank alias used by the matcher.
