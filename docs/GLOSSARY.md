# Glossary

Words for these books. The two directions use different words so a bill we pay is never called the same thing as an invoice we send.

## Which document is this?

| | Customer invoice | Vendor bill |
|---|---|---|
| Who writes it | We do | The vendor does |
| Who pays | The customer pays us | We pay the vendor |
| Bank movement | A deposit into our account | A charge out of our account |
| What the books call the money | Income, on the deposit date | An expense, on the payment date |
| Where it lives | `clients/<customer>/invoices/` | `vendors/<vendor>/`, and a review copy under `inbox/mail/` |
| Mail direction | A message we sent | A message we received |

A renewal notice, a receipt, and a statement from a vendor are all on the vendor-bill side. They are evidence of a bill. They are not customer invoices.

## Accounting terms

**Cash basis.** Income is recorded when the deposit clears. An expense is recorded when the bank payment clears. Sending a document does not write a ledger entry. These books are cash basis.

**Accrual basis.** Income is recorded when it is earned, and an expense when it is incurred, before the cash moves. These books do not use accrual basis.

**Customer invoice.** A document we send that asks a customer to pay us. Also called an outbound invoice.

**Vendor bill.** A document a vendor sends that asks us to pay them. Also called an incoming bill. People often say "invoice" for this too. In this project, say vendor bill.

**Receipt.** Proof that a payment already happened. A vendor receipt is a vendor-bill document. A customer receipt is evidence that our customer paid.

**Statement.** A vendor's list of charges over a period. It is a vendor-bill document. It is not one payment and not a customer invoice.

**Renewal notice.** A vendor's warning that a charge is coming. It can name the item and the price. The bank charge comes later. It is still a vendor-bill document.

**Deposit.** Money arriving in our bank account. On the customer-invoice side, the deposit is the payment of a customer invoice.

**Charge.** Money leaving our bank account. On the vendor-bill side, the charge is the payment of a vendor bill. Also called a withdrawal or a payment.

**Payee.** The name on a bank line. For a charge, the payee is who we paid. For a deposit, the payee is who paid us.

**Accounts receivable.** Money customers owe us. An accrual book records this when the customer invoice is sent. These books do not. The open customer invoice is tracked in the invoice registry until the deposit.

**Accounts payable.** Money we owe vendors. An accrual book records this when the vendor bill arrives. These books do not. The vendor bill stays a document until the bank charge.

**Debit and credit.** In the ledger, a debit increases an asset such as the bank, and a credit increases income. A bank "credit memo" is the bank's word for money arriving. A bank "debit memo" is the bank's word for money leaving. Those bank words are not the ledger words.

**Expense.** The category of a vendor payment. The historical category is stored on the vendor. A Beancount expense account is chosen only when one has been set.

**Income.** The category of a customer deposit. It is credited on the deposit date.

## Application words

**Issued.** A customer invoice has been prepared and is in `invoices/issued/`. No email has been sent, and no ledger entry has been written.

**Sent.** A customer invoice has been emailed. The customer still owes it. No ledger entry has been written.

**Paid.** A customer invoice has a covering bank deposit. The registry status is paid. Paid YTD counts customer invoices with this status whose issue date is in the current year.

**Review copy.** A saved incoming message under `inbox/mail/`. Its status stays `review`. It is not a vendor bill posting and not a customer invoice.

**Vendor.** A party we pay. The record is `vendors/<id>/config.toml`. It holds the name, the historical category, the bank text to match, and credential references.

**Customer.** A party who pays us. The record is under `clients/`. The invoice files live there.

**Bank alias.** Text that appears on the bank line for a vendor or a customer. Matching uses that text. It is not the legal name and not the account number.

**Account number.** The bank's number for one of our accounts, shown as the last four digits when that is all the bank provides. An alias for that number can be added later. The number stays visible.

**Bill lines.** The items a payment paid for: description, amount, and a resource id when the vendor has one. A vendor reader fills these. The ledger row is the same shape for every vendor. A saved vendor bill can be linked onto the bank charge that paid it. The link records the bill. It does not add a posting.
