# 0003. Miller-column station for the Autobean TUI

Date: 2026-12-08
Status: Accepted

## Context & Problem Statement

`ab tui` started as four tabs: Ledger, Invoices, Clients, and Overview. The invoice files already live in a directory tree (`clients/<company>/invoices/pending|sent|paid/`). A second navigation model, the tab bar, hid that tree and made the preview something you opened and closed.

Yazi already solves file browsing for this user: parent, current, and preview, with `j`/`k` on the cursor and `J`/`K` on the preview. Replacing the TUI with Yazi would drop the ledger table, invoice actions, and Plaid commands. Copying the company-cli Miller widget would couple Autobean to a deeper queue browser than this tree needs.

verkit owns `g` and `G` for top and bottom. Those keys cannot become "go to clients" and "go to the bottom of the preview."

The preview must show the invoice the way it will read, and it must show the TOML the user edits. A Rich `Syntax` renderable kept its own dark background and gray ANSI colors, so the TOML looked uncolored inside the Textual pane.

## Decision Drivers

- One path is the namespace. The header is that path. The next `ab tui` reopens it.
- The preview stays open and follows the cursor. It renders on the UI thread.
- The ledger is a query. `ledger/` is not a walk of `*.beancount` files.
- Invoice actions stay thin calls on `InvoiceManager`. The TUI does not classify work or build an invoice form.
- Vim keys, the shared theme, no borders, and no buttons.

## Decision Outcome

The TUI is a three-column Miller station: parent, current directory, preview.

```text
clients/<company>/invoices/pending/<file>.toml
clients/<company>/invoices/sent/<year>/<id>.toml
clients/<company>/invoices/paid/<year>/<id>.toml
```

A directory row is blue and ends with `/`, the same cue Yazi uses for a directory. A file row is the name alone.

`h` moves up. `l` or Enter descends. `j` and `k` move the cursor. `J` and `K` scroll the preview five lines, the same seek Yazi uses. `e` suspends the TUI and opens the selected file in Neovim.

Jumps use a space leader, because `g` and `G` stay top and bottom:

| Keys | Path |
|---|---|
| `space c` | `clients/` |
| `space l` | `ledger/` |
| `space v` | `vendors/` |
| `space i` | the current client's `invoices/` |
| `y` | copy the selected Focus row. A mouse selection wins when one is active |

`y` and Ctrl+C write the system clipboard. A mouse selection is included when one is active. The Windows clipboard is written with `clip.exe` because OSC 52 often stays off that clipboard.

The station root is the book home, not the git checkout and not the directory where `ab` was started. `clients/`, `ledger/`, and `vendors/` are the three account directories.

Under `ledger/`, the middle column is the date-sorted transaction table and the preview is the postings for the highlighted row. `s`, `p`, and `t` still mark sent, mark paid, and send a test for the focused invoice.

The last path is stored in `.autobean/current` inside the book home.

An invoice file shows its TOML first, highlighted, then the plain-text bill. A billable file still includes that bill. An unclassified file still includes the "Not sendable yet" text. Other text files are highlighted from the filename: TOML, JSON, YAML, Markdown, and the rest of the Pygments map. CSV colors quoted fields. USV shows `␟` `␞` `␝` `␜`. The highlight is Textual `Content` using the app theme (`$text-accent`, `$text-success`, and the rest), not a Rich `Syntax` widget.

This shell does not import the company-cli widget and does not embed Yazi.

## Consequences

### Positive

- The directory the user edits is the screen they are on.
- Preview colors follow the Textual theme and stay readable on the station background.
- `g` and `G` keep the verkit meaning.

### Negative

- The original task text said `g c`, `g l`, and `g i`. Those keys are `space c`, `space l`, and `space i`.
- The highlighted source sits above the bill, so the first screen of an invoice file is the TOML.
- A write-off disposition for hours that will not be billed is not part of this decision.

### Follow-up

- `ab hours log` remains a separate pending task. It records dated work. It does not change this station.
