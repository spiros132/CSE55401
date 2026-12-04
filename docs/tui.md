# TUI architecture

The front end is a Textual app. It never imports `thinkshelf.core`: every read and write
goes through the daemon over the local socket (`tests/test_boundaries.py` enforces this).

## Layers

| Layer | Files | Owns |
|---|---|---|
| App | `app.py` | lifecycle, daemon connection, health, boot → shell |
| Shell | `screens/shell.py` | layout, project → pane wiring, search prompt, chrome |
| Panes | `panes/*.py` | one feature each: rows, keys, hints, CSS, daemon calls |
| Reader / modals | `screens/reader.py`, `screens/dialogs.py`, `screens/file_dialog.py`, `screens/help.py` | source reader and short-lived dialogs |
| Transport | `client.py` | sync HTTP calls, daemon start |
| Payloads | `wire.py` | the shapes shared with the daemon |

`panes/base.py` is the contract: typed `.app`, `HINTS`, `focus_first()`.

## Who owns what

- `ProjectsPane` — project list, create, rename, delete, reload. Emits `ProjectSelected`
  and `ProjectsChanged`.
- `SourcesPane` — the open project, its rows, add / retry / open / delete, polling.
- `ResultsPane` — wrapping hit entries and the previous related-results view that `esc` restores.
- `ChatPane` — project-local conversation, inline citation markers with the matching
  citations in the same bubble, a live thinking/cancel state, and `esc` to cancel a
  pending question.
- `SettingsPane` — model roles, manual fallback, remote switch.
- `ReaderScreen` — full extracted section text and its source location.
- `ShellScreen` — layout and things that span panes: search, chrome, theme, help, quit and pane switching.

Panes never import each other and never reach into the shell. The shell passes context in
through a method (`sources_pane.open_project(project)`); panes emit a `Message` only when
something workspace-level changes. Panes may push modals.

## Keys and help

A key lives on the pane that owns the action. That is why `a`, `d`, `R` and `o` do nothing
while settings or results have focus: the source pane is not in the focused widget's
ancestor chain. Search results wrap and use `enter` to open the full extracted record;
`g` opens entity-related results.

`HINTS` is the only keymap documentation. `HelpScreen` is built from the panes' `HINTS`,
so it cannot drift from the bindings. The shell keeps only app-wide keys such as `q`, `/`,
`c` (chat), `s`, `t`, `?`, `esc`, and `g` for graph-related results.

## Threading

The client is synchronous. Any daemon call runs in `@work(thread=True, exclusive=True)` on
the pane; UI changes come back through `app.call_from_thread`. `exclusive=True` cancels a
pane's own older worker (a stale reload, for example) without touching other panes. Chat
answers are the exception: a cancelled ask and its replacement may overlap, so each ask
carries a request id and only the current one may update the transcript.

`App.set_health` is the single writer for health. Panes call it after a check or a save so
the `local` / `REMOTE` badge (FR-24) follows the setting without a restart. Chat requests
are project-scoped; the daemon retrieves evidence before model generation and stores
messages in the local app database with their citations and model name. Before generation it
also attaches the evidence records' extracted entities and relationships, so answers can
connect facts across sources without losing record provenance. `esc` during an answer posts
a cancel flag first, so the daemon drops that turn instead of saving it.

## Adding a feature

- **New pane:** subclass `BasePane`, implement `compose`, `focus_first`, `HINTS` and
  `DEFAULT_CSS`, add it to the shell's `ContentSwitcher` and `_set_pane`. If it needs the
  open project, add a method for the shell to call.
- **New action:** put it in that pane's `BINDINGS`, not in the shell. Add the key to
  `HINTS`; help updates itself.
- **New modal:** `ModalScreen[T]` with a typed dismiss value, pushed by the pane with a
  callback that applies the result.

## Tests

`tests/test_tui.py` drives the real app with a `FakeClient`. Tests press keys and inspect
widgets, so they cover focus routing as well as rendering.
