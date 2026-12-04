# ThinkShelf: A Local, Project-Based LLM Workspace for Research Material

Technical Report for CSE55401 Assignment 2

Author: Siarapis Spyridon (20267013)

Repository: https://github.com/spiros132/CSE55401

## Abstract

ThinkShelf is a local, project-based workspace for academic research material. It extracts the text of papers, lecture slide decks, and personal notes into structured records, indexes them on disk with full-text and vector search, and answers questions about a project with file- and page-level citations. Ingestion runs without any language model; a local LLM is used only for grounded chat, and an optional vision role classifies and describes images that carry research content. This report describes the motivation, the system design, a demonstration on real course material, and an honest assessment of what the tool does and does not do today.

## Q1. Motivation and research need

Reading for research rarely happens in one file. As a graduate student, my working material for a course like *Advanced Data Mining* is spread across lecture slide decks (PDFs), assigned papers, and my own notes taken in separate Markdown files. When I need to check *how Kleinberg's navigable network model was defined in lecture*, or *which of the course's papers argued X*, the current options are: skim PDFs page by page, or paste chunks of unpublished course and research material into a general-purpose chatbot.

Both options fail in a specific way. Skimming does not scale to dozens of decks with hundreds of slides, and it destroys the connection between an answer and the slide it came from. Cloud chatbots can hold a snippet of context, but they have no persistent memory of a project; they answer without verifiable citations, and everything pasted leaves the machine.

ThinkShelf addresses this with three commitments that came directly from that frustration:

1. Local by default. Original files, extracted text, embeddings, indexes, and chat history stay on disk. Nothing leaves the loopback interface unless the user explicitly configures it (and the interface always says which model produced what).
2. Answers must be checkable. Every substantive answer carries numbered citations with file name and page/slide number, and the reader opens the original source location. When the project material does not support an answer, the system says so instead of inventing a citation.
3. The tool must survive the course. It is built around a recurring need, organizing and questioning course and research material, so I would run it again next semester with new decks.

## Q2. System design and LLM integration

### Architecture

ThinkShelf is a Python package with three layers:

- a Textual terminal UI for projects, sources, search, chat, and a text reader;
- a local daemon (FastAPI over a Unix socket) that owns the job queue and the API;
- a core layer with extraction, indexing, retrieval, and the model clients.

Each project owns an isolated SQLite index. Records live in tables next to two retrieval structures: an FTS5 table for lexical BM25 search and a `sqlite-vec` table for embeddings. When the user asks a question, the daemon retrieves up to six records, fuses lexical and vector rankings with reciprocal-rank fusion, adds records that share a rare entity with the strongest hits, and hands the evidence to the chat model.

```
TUI ──(Unix socket)── daemon ── core ──► per-project SQLite index
                                   │         ├── record_fts (BM25)
                        model roles │         ├── vec_record (embeddings)
                      chat / vision │         ├── entity + relationship graph
                                    └──────►  └── image_description cache
```

### What runs without an LLM (a deliberate decision)

Ingestion is model-free. Each file type has an extractor: PDFs become one Markdown section per page via PyMuPDF4LLM's layout engine (which handles two-column papers and converts bordered tables to Markdown), slide decks keep title, body, tables, and speaker notes per slide, and text files split at headings. Records are built straight from that text with a plain-code summary. The related-material graph is also model-free: entities are headings and capitalized terms, and relationships come from a local spaCy dependency parse, where the verb between two noun chunks becomes a typed assertion ("Sparse Attention reduces memory"). This decision makes ingestion fast, deterministic, and free: adding five lecture decks costs zero model calls for the text.

### Where the LLM is essential

The chat role answers project questions. The prompt supplies the retrieved records (truncated), the entity/relationship graph of that evidence, and recent chat, and demands a JSON answer `{mode, answer, citations, insufficient}`. The system then validates the model's output against that schema: citations outside the retrieved evidence are rejected, inline `[n]` markers must match the citation list, and an `insufficient` answer must not fabricate support. A message that is pure small talk is answered conversationally through the same contract (`mode = "smalltalk"`), so the evidence rules never silently loosen.

The optional vision role closes the biggest gap of text-first extraction: images. It classifies each raster image against the text of its own section; a diagram related to the slide is described, a stock or joke photo unrelated to the slide is skipped. Descriptions are appended to the section text as `[Figure: …]` lines, with the model that produced them recorded. Images are deduplicated by content hash and cached in the index, so re-importing a source re-describes nothing.

### What distinguishes this from asking a chatbot

Asking a general-purpose LLM the same question means re-finding and re-pasting context every time, receiving an answer with no traceable source, and shipping private material to a remote service. ThinkShelf instead maintains a persistent, project-scoped index; retrieval brings the *right* page, not whatever the model remembers; the citation opens the original slide in a reader so the answer can be checked in seconds; and the related-material graph connects records across files the user forgot they had. The LLM does what it is good at, synthesis and explanation over supplied evidence, while indexing, extraction, and provenance stay deterministic local code.

## Q3. Demonstration and usefulness

All examples below were captured from a real project ("CSE55401") containing five lecture decks of the *Advanced Data Mining* course (~309 sections indexed from 5 PDFs). This report quotes only small excerpts.

### Ingestion

Adding the five decks ran extraction and indexing without any model call; each source shows its status live in the sources table (`◐ processing · describing image 12`) during vision work, and settles to `● indexed` with its section count. Re-adding an unchanged deck re-indexes nothing.

### Search

Asked *"How does Kleinberg's navigable network model work?"*, the top hits came from the navigable-networks deck with page numbers, matched by both lexical and vector rankings:

```
f'T04-navigation.pdf  p.1   Navigable Networks: Kleinberg's Model…   matched=both
f'T04-navigation.pdf  p.7   Navigation in Watts-Strogatz             matched=both
f'T04-navigation.pdf  p.12  Navigable Small-World Graph?             matched=both
```

Usefulness check: the returned pages are indeed where the course introduces the model, so the answer to "where was this?" is one `Enter` away instead of a skimming session.

### Cited chat

From my saved history, a real exchange:

> **Q:** Can you describe a bit more the Course Information?
> **A:** The Course Information slide lists the course homepage and notes that a Blackboard
> page is also maintained. It states that course materials and paper-critique guidelines
> will be posted there. The slide also outlines the syllabus, indicating that the course
> covers analyzing relational and network-structured data with a focus on pattern
> discovery, community detection, and recommendation systems. The evaluation criteria
> include a paper critique (10 %), midterm exam (30 %), final exam (30 %) and individual
> projects (30 %).
> **Citations:** `f'T00-OT.pdf, p.4 · "Course Information"` (model: gpt-oss-20b)

Usefulness check: I opened the cited slide and confirmed that the grading split and syllabus match it. This is the "recover a fact with its source" task the tool exists for.

### The guardrail in action

In the same session, a request for a summary of Kleinberg's model was *rejected three times in a row* by the system: the local model kept citing records that were not in the retrieved evidence ("model cited material that was not retrieved; please try again"), and once produced JSON with an unescaped character. No fabricated answer was saved; the failure is visible to the user instead of silently degrading the history. That points at a real weakness of the configured local models (see Q4), but it keeps the corpus trustworthy.

### Vision descriptions

With a vision model configured, figures are described and skipped by relevance. Real captured descriptions include a lecture figure ("…titled 'Advanced Data Mining (CSE 554)', outlines the course syllabus and evaluation criteria…") now searchable as ordinary text. On a slide with a stock photo of a man holding his head, a joke image on the lecturer-information slide, the current prompt classifies it as decorative and *skips* it, so the index does not fill with noise. When an image-bearing page has no extractable text at all, the description becomes the section's text, which is what makes scanned figure pages searchable instead of invisible.

### Related material

Opening a record and pressing `g` lists connected records with a short explanation, e.g. `shares entities: Advanced Data Mining, Junghoon Kim`. That is useful for rediscovering that three different decks discuss the same concept under different names.

### Repository reproduction

The repository ships `samples/sample-paper.pdf`, a generated 4-page sample paper (with a runnable generator script and a test over the committed file), so a fresh user can add one file and try search, cited chat, and, with a vision model, figure description in under a minute, without any private material.

## Q4. Limitations and future use

Several designed features are not implemented. The project summary, the thinking report with open questions and next actions, and the meeting brief exist in the requirements but not in the code; search filtering by source type exists at the API level but has no interface yet. The tool today is *search + cited chat + related material + vision*, not the full research-thinking workbench.

Quality depends on the local models. The demonstration above includes a real failure mode: the configured chat model repeatedly violated the citation contract. The validation layer turns that into a visible error rather than a wrong answer, but a user with weak local models will see more "please try again" than answers. Model choice matters.

No OCR. Scanned pages with no extractable text stay empty unless a vision model describes them; the vision route also cannot read handwriting or complex equations.

Vision imports are slow. Describing dozens of figures through a local 12 B model took ~19 minutes for one 167-slide deck (with deduplication and a persistent per-image cache to make retries cheap). Progress is visible in the UI, but it is still minutes, not seconds.

Single user, single machine. No collaboration, no cross-project search, no mobile or web access. That is a deliberate privacy boundary, but a boundary all the same.

What I would improve next, in order: the missing report views (a meeting brief before each course or group meeting is the feature I would personally use most), a search-filter interface in the TUI, a heavier default chat model with automatic retry on validation failures, and page-image rendering in the reader so visual answers can be checked without leaving the tool.

Would I actually keep using it? Yes, but only after a few more development iterations. Right now it is a prototype: the core loop (index once, ask, get a page-cited answer, open the source) already saves me real time with course material, and the privacy design means I can point it at anything without thinking twice. What stops it from being a daily tool yet is exactly what the demonstration exposed: an unreliable chat model behind a strict contract, and the missing report views that would turn it from "answers questions" into "prepares my meeting". The architecture supports both, the roadmap is concrete, and the features I would use after this course (cited retrieval over lecture decks, the related material graph, vision-described figures) already work.

## Acknowledgments and reproducibility

This project was developed with help from an AI coding assistant (LLMs via OpenCode): design discussion, implementation, test writing, and debugging were all pair-programmed, and every LLM-generated output shown in this report was produced by the configured local models at run time. The validation results and the failure incident above are unedited system behavior. Local models used during development and the demonstration: `google/gemma-4-12b` (vision), `openai/gpt-oss-20b` and `google/gemma-4-e4b` (chat), and `text-embedding-nomic-embed-text-v1.5` (embeddings), served locally by LM Studio. Key libraries: PyMuPDF/PyMuPDF4LLM, python-pptx, python-docx, spaCy (+ `en_core_web_sm`), SQLite FTS5, sqlite-vec, Textual, FastAPI. Installation and run instructions, the feature list, and the roadmap are in the repository's `README.md`.
