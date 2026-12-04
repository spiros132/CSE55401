# TUI architecture

The front end is a Textual app. It never imports `thinkshelf.core`: every read and write
goes through the daemon over the local socket (`tests/test_boundaries.py` enforces this).

## Layers

| Layer | Files | Owns |
|---|---|---|
| App | `app.py` | lifecycle, daemon connection, health, boot → projects screen |
| Workspace screens | `screens/projects.py`, `screens/project.py`, `screens/results.py`, `screens/chat.py` | one stage each: rows, keys, hints, CSS, daemon calls |
| Modals | `screens/modals/` — `settings.py`, `reader.py`, `dialogs.py`, `file_dialog.py`, `help.py` | model settings and short-lived popups, all centered by `BaseModal` |
| Screen base | `screens/base.py` | shared chrome (topbar crumb + scope, hints line), `BaseScreen` and `BaseModal`, app-wide keys (`q`, `t`, `?`), the help overlay |
| Transport | `client.py` | sync HTTP calls, daemon start |
| Payloads | `wire.py` | the shapes shared with the daemon |

`screens/base.py` is the contract: typed `.app`, `HINTS`, `crumb()`, `topbar()`/`hints_line()`,
and `refresh_chrome()`.

## Screens and navigation

Screens stack; `escape` pops one level.

- `ProjectsScreen` — all projects: list, create, rename, delete, reload. Enter pushes the
  project screen for the selected project.
- `ProjectScreen` — the open project's library: its source rows, add / retry / open /
  delete, ingestion polling, the search prompt, and entries to chat and settings. Escape
  returns to the projects screen.
- `ResultsScreen` — one query's hits (or one related-material view). Enter pushes the
  reader; `g` pushes another results screen for the related material, so escape walks back
  through the stack.
- `ChatScreen` — the project's conversation: history, inline citation markers, a live
  thinking/cancel state. Escape cancels a pending ask, otherwise pops back.
- `SettingsScreen` — a modal over whatever screen opened it: model roles, discovery,
  manual fallback, save/check/rescan. Escape dismisses.

Screens never import each other at module level except through `base.py`; navigation is
`push_screen`/`pop_screen` only. A fresh screen instance is pushed per visit, so polling
timers and chat state live and die with the visit.

## Keys and help

A key lives on the screen that owns the action. `a`, `d`, `R` and `o` belong to the project
screen; `enter` and `g` belong to the results screen. `q`, `t`, `?` and `s` are app-wide on
`BaseScreen`. Search results wrap and use `enter` to open the full extracted record.

`HINTS` is the only keymap documentation. `HelpScreen` is built from the screens' `HINTS`,
so it cannot drift from the bindings.

## Threading

The client is synchronous. Any daemon call runs in `@work(thread=True, exclusive=True)` on
the screen; UI changes come back through `app.call_from_thread`. `exclusive=True` cancels a
screen's own older worker (a stale reload, for example) without touching other screens.
Search results are fetched by the project screen and handed to `ResultsScreen`, which
renders synchronously. Chat answers are the exception: a cancelled ask and its replacement
may overlap, so each ask carries a request id and only the current one may update the
transcript.

`App.set_health` is the single writer for health. The settings modal calls it after a check
or a save, and it refreshes the current screen's scope line (FR-24) without a restart.
Chat requests are project-scoped; the daemon retrieves evidence before model generation
and stores messages in the local app database with their citations and model name. Before
generation it also attaches the evidence records' extracted entities and relationships, so
answers can connect facts across sources without losing record provenance. `esc` during an
answer posts a cancel flag first, so the daemon drops that turn instead of saving it.

## Adding a feature

- **New screen:** subclass `BaseScreen`, implement `compose` (start with
  `self.topbar(self.crumb())`, end with `self.hints_line()`), `HINTS` and CSS. Push it from
  the screen that leads to it; `escape` pops back.
- **New action:** put it in that screen's `BINDINGS`, not in the base. Add the key to
  `HINTS`; help updates itself.
- **New modal:** subclass `BaseModal[ResultT]` in `screens/modals/`, compose through
  `self.dialog(...)`, size the box with the subclass CSS, and push it with a typed
  dismiss callback — `dialogs.py` and `file_dialog.py` are the templates.

## Tests

`tests/test_tui.py` drives the real app with a `FakeClient`. Tests press keys and inspect
widgets, so they cover focus routing as well as rendering.
