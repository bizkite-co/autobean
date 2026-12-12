# Working with cocli

Autobean bills a company. [cocli](https://github.com/InTEGr8or/company-cli) keeps the company, the people, the departments, and the campaigns. The two programs share a slug and a few published terms. Neither imports the other's store.

cocli already decided the vocabulary in [ADR-014](file:///home/mstouffer/repos/company-cli/docs/adr/014-org-branch-person-relationships.md) and [ADR-016](file:///home/mstouffer/repos/company-cli/docs/adr/016-w3c-org-person-corp-ontology.md). The machine schema is `docs/_schema/ontology/org-person-corp.schema.json` in that repo. Those documents adopt the intersection of [W3C ORG](https://www.w3.org/TR/vocab-org/), [schema.org](https://schema.org/), and [vCard](https://www.rfc-editor.org/rfc/rfc6350). This file says which slice Autobean uses.

## Shared key

`clients/<slug>/` is the same company as cocli `companies/<slug>/`. A company slug is the same string in both places.

`company.cocli_domain` is the domain cocli uses for that company, such as `example.com`. It is a pointer, not a second identifier. The slug is the identifier.

A lead, a prospect, and a client are the same cocli company. cocli `Company.type` holds that commercial status. Autobean does not copy it. A client, here, is a slug that has an agreement and invoice stations.

Campaigns stay on the cocli company. A campaign funded by a client names that company slug. Autobean invoices the slug and does not store a campaign.

## What stays on which side

| Fact | Owner | Autobean keeps |
|---|---|---|
| Legal entity, branches, departments, sites | cocli | The slug and the billing name and address copied onto the descriptor |
| People, job titles, `worksFor`, `membership` | cocli | A person slug on a contact row, when the row is a person |
| Group mailbox used for billing | The invoice descriptor | The address itself, so a sent invoice does not read cocli |
| Agreement, hours, stations, journal entries | Autobean | The whole billing record |

Autobean does not copy `wal/relationships/`, people, organizational units, or campaigns.

## Contacts

An invoice contact is a schema.org [ContactPoint](https://schema.org/ContactPoint): an address we put on the email, plus who that address is.

`invoice_route` is Autobean's own field. `to`, `cc`, `bcc`, and `none` say where the address goes on the invoice email. cocli has no equivalent. Keep it.

`role` collides with cocli. In cocli, `Person.role` is schema.org `jobTitle` (`Operations lead`). A department such as IT is `Person.department`, not a role. A billing descriptor must not set `role = "Accounts Payable"` on a group mailbox. That string is neither a job title nor the mailbox. The mailbox is the group address, such as `billing@example.com`. "Accounts Payable" is only a label for it.

Handle the collision by giving each word one meaning:

| Field | Meaning | When it is set |
|---|---|---|
| `contact_type` | schema.org `ContactPoint.contactType` | `billing` for a payables mailbox. Add another value only when an invoice needs it. |
| `role` | Job title, the same string as cocli `Person.role` | Only on a row that has `cocli_person_slug`. Empty means the title is unknown. |
| `cocli_person_slug` | Join to `people/<slug>/` | Only when the row is a person cocli already has. |
| `name` | Display name | The mailbox name, or the person's name. |
| `email` | The address to send | One address per row. |
| `invoice_route` | Where it goes on the email | Every row. |

A group mailbox has `contact_type = "billing"`, a display name, and an email. It has no job title and no person slug:

```toml
[[company.contacts]]
id = "billing"
email = "billing@example.com"
name = "Billing"
contact_type = "billing"
invoice_route = "to"
```

Clear `role` when `contact_type` exists. Record a second address only after that exact mailbox has been seen. cocli stores a seen alias on the person as `alternate_emails`. A mailbox alias, once seen, is a second contact row with `invoice_route = "none"`, not a second To line.

## People who answer a group mailbox

A person who answers a group mailbox is a separate contact. The group address is not that person's address, and that person is not the recipient list.

When cocli has that person, a later contact row can point at that slug with `invoice_route = "none"`. That records who answers without putting them on the invoice. A job title, when cocli already has one, goes in `role`. Do not invent the slug or the title.

Do not attach a person's email to the payables row. One row is one address, either a mailbox or a person.
