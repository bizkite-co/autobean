# Working with cocli

Autobean bills a company. [cocli](https://github.com/InTEGr8or/company-cli) keeps the company, the people, the departments, and the campaigns. The two programs share a slug and a few published terms. Neither imports the other's store.

cocli already decided the vocabulary in [ADR-014](file:///home/mstouffer/repos/company-cli/docs/adr/014-org-branch-person-relationships.md) and [ADR-016](file:///home/mstouffer/repos/company-cli/docs/adr/016-w3c-org-person-corp-ontology.md). The machine schema is `docs/_schema/ontology/org-person-corp.schema.json` in that repo. Those documents adopt the intersection of [W3C ORG](https://www.w3.org/TR/vocab-org/), [schema.org](https://schema.org/), and [vCard](https://www.rfc-editor.org/rfc/rfc6350). This file says which slice Autobean uses.

## Shared key

`clients/<slug>/` is the same company as cocli `companies/<slug>/`. Acme is `acme` in both places.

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

`role` collides with cocli. In cocli, `Person.role` is schema.org `jobTitle` (`Operations lead`). A department such as IT is `Person.department`, not a role. The Acme descriptor currently sets `role = "Accounts Payable"` on `billing@example.com`. That string is neither a job title nor the mailbox. The mailbox is the group address `billing@example.com`. "Accounts Payable" was only a label for it.

Handle the collision by giving each word one meaning:

| Field | Meaning | When it is set |
|---|---|---|
| `contact_type` | schema.org `ContactPoint.contactType` | `billing` for a payables mailbox. Add another value only when an invoice needs it. |
| `role` | Job title, the same string as cocli `Person.role` | Only on a row that has `cocli_person_slug`. Empty means the title is unknown. |
| `cocli_person_slug` | Join to `people/<slug>/` | Only when the row is a person cocli already has. |
| `name` | Display name | The mailbox name, or the person's name. |
| `email` | The address to send | One address per row. |
| `invoice_route` | Where it goes on the email | Every row. |

A group mailbox has `contact_type = "billing"`, a display name, and an email. It has no job title and no person slug. The Acme payables row should become:

```toml
[[company.contacts]]
id = "vendor-payables"
email = "billing@example.com"
name = "Vendor Payables"
contact_type = "billing"
invoice_route = "to"
```

The current file still has `role = "Accounts Payable"`. Clear that when `contact_type` exists. Leave the live file alone until that schema change.

Acme addresses use either `.net` or `.com`. Record a second address only after that exact mailbox has been seen. `billing@example.com` is not confirmed, so it is not an alias yet. cocli stores a seen alias on the person as `alternate_emails`. A mailbox alias, once seen, is a second contact row with `invoice_route = "none"`, not a second To line.

## People who answer a group mailbox

A colleague (`person@example.com`) often answers `billing@example.com`. She is a person. The group address is not her address, and she is not the recipient list. The other members of that group are unknown.

When cocli has her as a person, a later contact row can point at that slug with `invoice_route = "none"`. That records who answers without putting her on the invoice. Her job title, if known, goes in `role` and matches cocli. Do not invent the slug or the title here. She is not in the cocli tree under that address yet.

Do not attach her email to the payables row. One row is one address, either a mailbox or a person.
