# ThinkShelf

ThinkShelf is a local, project-based workspace for searching and discussing academic research material. It extracts source text, indexes it on disk, and answers project questions with file and page/slide citations.

## Features

- Separate projects and source classifications.
- Import PDF, PowerPoint (`.pptx`), Markdown, text, and DOCX files or folders.
- Local full-text and optional vector search, with an entity-relationship graph for related material and chat context.
- A text reader for indexed pages/slides and a project-scoped chat with saved local history.
- Local model configuration for embeddings, chat, and vision. Only local (loopback) providers are accepted.
- Imported files are read-only; the index and chat history are stored under the local ThinkShelf data directory.

## Install

Requires macOS or Linux, Python 3.13 or newer, and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
```

The first `uv sync` also downloads the small spaCy model used for the related-material graph (~200 MB).

ThinkShelf works without any model provider: adding sources, search, and the related-material graph run as local code. Configure a provider (press `s`) for chat, vector search, and image descriptions. Start a local OpenAI-compatible provider (such as Ollama or LM Studio), then run:

```sh
uv run thinkshelf
```

ThinkShelf starts its local daemon automatically. Project files, extracted text, indexes, and chat history stay in the per-user ThinkShelf data directory (`~/.local/share/thinkshelf` on Linux, `~/Library/Application Support/thinkshelf` on macOS). Set `THINKSHELF_DATA_DIR` to use another local directory.

## Use

1. Press `n` to create a project, then `Enter` to open it.
2. Press `a` to add a file or folder. Choose its source type; copying into the project is optional.

   A ready-made example ships with the repository: add `samples/sample-paper.pdf` to a project and try *"What retrieval methods does ThinkShelf combine?"* or *"How are related records explained?"*. With a vision model configured, press `R` on the source to describe its Figure 1. Regenerate the sample with `uv run python samples/generate_sample.py`.
3. Press `/` to search the current project (or `?` anywhere for help). Search results wrap to the available terminal width.
4. Press `Enter` on a result to read its extracted section. Press `o` in the reader to open the original file, or `g` on a result to see related material.
5. Press `c` to chat about the current project. A thinking indicator shows the request is running; `Esc` cancels it and restores the question for editing. Numbered markers such as `[1]` appear inline next to the claim they support, and the matching citations sit under that answer; select one and press `Enter` to read it.
6. Press `s` to configure the embedding, chat, and vision model roles.

Chat searches the active project only. Ingestion needs no LLM for the text: sections are the extracted text (PDFs via `pymupdf4llm`, as markdown), records are built straight from them, and the related-material graph links records that share entities, with typed assertions ("Sparse Attention reduces memory") parsed locally by a small spaCy model — not an LLM — so explanations stay source-grounded. Raster images (slide pictures, embedded PDF figures) are described by the optional `vision` role if you configure one — deduplicated, with logos and icons skipped, and images the vision model judges decorative or unrelated to their section text left out. Vector figures are left as their extracted text, which is what a reading model needs. A source under import shows its progress (`◐ processing · describing image 12`) in the sources table. Without an embedding model, search and chat use lexical retrieval and the graph. Sources indexed before an extractor change (or before a vision model was configured) need a retry (`R`) to rebuild their records. Image-only slides and scanned PDFs without a vision model stay textless; ThinkShelf does not render page images in the reader.

## TODO

- [ ] Have links open up to the browser directly after a user clicks them in the source information page.
- [ ] Create an AI that can organise each section a bit more. Maybe remove character / empty space that isn't needed or organise where each text should go.
- [ ] Add the ability to use remote LLM instead of only local ones.
- [ ] Add the capability of 'skills'. Basically auto-run model prompts that give an output to the user. Examples could include summaries or anything similar that the AI can do.

