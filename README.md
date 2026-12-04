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

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
```

Start a local OpenAI-compatible model provider (such as Ollama or LM Studio), then run:

```sh
uv run thinkshelf
```

ThinkShelf starts its local daemon automatically. Project files, extracted text, indexes, and chat history stay in `~/.local/share/thinkshelf` by default. Set `THINKSHELF_DATA_DIR` to use another local directory.

## Use

1. Press `n` to create a project, then `Enter` to open it.
2. Press `a` to add a file or folder. Choose its source type; copying into the project is optional.
3. Press `/` to search the current project. Search results wrap to the available terminal width.
4. Press `Enter` on a result to read its extracted section. Press `o` in the reader to open the original file, or `g` on a result to see related material.
5. Press `c` to chat about the current project. A thinking indicator shows the request is running; `Esc` cancels it and restores the question for editing. Numbered markers such as `[1]` appear inline next to the claim they support, and the matching citations sit under that answer; select one and press `Enter` to read it.
6. Press `s` to configure the embedding, chat, and vision model roles.

Chat searches the active project only. Ingestion needs no LLM for the text: sections are the extracted text (PDFs via `pymupdf4llm`, as markdown), records are built straight from them, and the related-material graph links records that share entities, with typed assertions ("Sparse Attention reduces memory") parsed locally by a small spaCy model — not an LLM — so explanations stay source-grounded. Raster images (slide pictures, embedded PDF figures) are described by the optional `vision` role if you configure one — deduplicated, with logos and icons skipped, and images the vision model judges decorative or unrelated to their section text left out. Vector figures are left as their extracted text, which is what a reading model needs. A source under import shows its progress (`◐ processing · describing image 12`) in the sources table. Without an embedding model, search and chat use lexical retrieval and the graph. Sources indexed before an extractor change (or before a vision model was configured) need a retry (`R`) to rebuild their records. Image-only slides and scanned PDFs without a vision model stay textless; ThinkShelf does not render page images in the reader.

## Roadmap

- [ ] 

### Core

- [x] No need to have an extra step where an LLM summarizes the chunks of text. I believe it's better to have the chunks of text like how they are and maybe fix them up a bit. Make them into markdown for example. This way it will take much less time to add any new source.
- [x] Use the `pymupdf4llm` instead of the regular library to split the text into chunks.
- [x] When adding multiple sources at the same time, or when refreshing them at the same time, the embedding model might lag and not complete some of them.
- [x] I don't believe there's a reason for it to be a small and a large model. It might be better to only have one model and then name them specifically for the job they are going to be doing. For example, a model for chat, a model for summaries, etc etc. (Right now the only way where we use an LLM is at the chat, so there's no reason to have multiple names)
- [x] Refactor the chat backend a bit. Right now if the user asks a "hello", rather than the chat answering back "hello, what can I help you with?" it responds with a "The project material does not provide enough evidence to answer". It's good that the bot doesn't answer questions it doesn't know, but that one wasn't a question, but rather a greeting.
- [x] It would be great if we could implement some type of relationship extraction. For example there is something called Multi-Class Relationship Extraction that we could use for both the search and the chat. Or we could use a Rule-Based Relationship Extraction and save it in the database where the search / bot can use it.
- [x] The pdf extractor works well, go through the other extractors and check if they also do the same good work.
- [x] Would it be possible to incorporate some type of vision model to describe an image? That way if a slide / paper has an image, the vision model can describe it rather than having an empty space there.
- [ ]

### Daemon

- [x] Shouldn't the `probe_role` function be in the core? There's no need for it to be in the daemon, except of if we want to move similar functions there as well.
- [ ] 

### TUI

- [x] Change it so that the project screen is seperate from all the projects screen.
- [x] Change the underlying code so that each pane is a screen itself and not just a widget.
- [x] Change the settings so that it is a modal screen instead of a regular one. It should be like the file dialog where it stays in the middle and it is a bit smaller than the other screens.
- [x] Each notification should be the same width, independently of how much width the content has. Worst case the height of the notification gets increased.
- [x] If we search again after we have already searched, the application crashes.
- [x] In the chat, the user boxes should rather have a left border with that color. Right now the left line is the width of a character, it would be better if it was a bit thinner and more modern, and it was only a border width.
- [x] If you press r and refresh in the projects screen, the cursor removes itself from the first project and doesn't go back. This makes it very ambigious if the first project is still selected or not. (This does not happen in the sources screen)
- [x] In the sources screen, it would be nice to see the colors underneath the cursor.
- [x] It is very difficult to understand anything from the help screen. It would be nice to organise it a bit.
