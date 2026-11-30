# AGENTS.md

ThinkShelf: a local, project-based LLM workspace for academic research material. Course project for CSE55401.
The repo currently has **no code, build, tests, lint, or dependencies** — only docs. Do not invent commands.

## Read first

- `docs/functional-requirements.md` — the product spec (FR-1…FR-26). It is the contract: implement to it, do not re-scope it.
- `docs/assignment.md` — instructor-provided grading and submission rules. Do not edit.
- `README.md` — a stub. It must end up covering purpose, features, install, usage (graded), and is where real run commands belong once code exists.

## Constraints that shape the code

- Local-first: source files, extracted text, embeddings, indexes, and chat history stay on disk. No project content leaves the machine unless a remote provider is explicitly enabled (FR-23) and visibly labelled (FR-24).
- Imported files are read-only; store summaries, tags, and reports separately (FR-25).
- Every substantive answer and report item cites file + page/slide (FR-12, FR-16). Insufficient evidence must be stated, never fabricated (FR-13).
- Validate model-produced structured records; retry, flag, or drop invalid ones (FR-22). Record which model produced each output (FR-21).
- One OpenAI-compatible local endpoint, configured separately for embedding / small / large models (FR-19). Do not hardcode a vendor SDK or a single model.

## Housekeeping

- Never commit API keys, `.env`, or real research material (assignment §7). `.gitignore` is empty; fill it as soon as secrets, model configs, or an index/data directory appear.
- The technical report and repo docs are in English (assignment requirement).
