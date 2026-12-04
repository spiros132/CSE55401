# ThinkShelf: Functional Requirements

## 1. Product Overview

ThinkShelf is a local, project-based LLM workspace for organizing academic research materials. A user creates a project, adds mixed materials such as papers, slides, personal notes, conference notes, and experiment logs, and asks questions about that project's contents.

The system turns source files into structured, searchable records and produces answers grounded in the user's material. It helps the user recover evidence, connect related ideas, identify unresolved questions, and prepare useful next steps.

## 2. Scope

The minimum viable product (MVP) supports one user on one local computer. It focuses on text-first academic material and project-specific question answering. It is not a general web search engine, collaborative notes application, or autonomous research agent.

### 2.1 In scope

- Local projects containing PDFs, PowerPoint slides, Markdown/text notes, and optionally DOCX files.
- Project-level organization and source-aware semantic retrieval.
- LLM-assisted transformation of material into an LLM-ready representation.
- Cited answers, project summaries, and an open-questions/next-steps report.
- Local model inference and local storage.

### 2.2 Out of scope for the MVP

- Real-time multi-user collaboration.
- Automatic web research or unsupervised use of external sources.
- Editing the original uploaded files.
- Guaranteed factual correctness beyond the supplied sources.
- Full OCR or vision support for every diagram, table, handwriting style, or equation format.

## 3. Users and Core Workflow

The primary user is a computer-science researcher who has project material distributed across multiple file types and folders.

The core workflow is:

1. Create a project.
2. Add source files to the project.
3. Let the system extract, transform, and index the material.
4. Ask a question within the project's scope.
5. Read a cited answer and open the supporting source locations.
6. Generate a project thinking report when preparing for a meeting or deciding what to do next.

## 4. Project and Material Management

### FR-1: Create and manage projects

The system shall allow the user to create, rename, view, and delete a project. Each project shall have a name, optional description, creation time, and its own isolated index.

### FR-2: Add and classify materials

The system shall allow the user to add files or folders to a selected project. The user shall be able to classify a source as one of: paper, slide deck, personal note, meeting note, conference note, experiment log, assignment/course material, or other.

### FR-3: Preserve source metadata

For every imported file, the system shall preserve the original file path, file name, project, source type, import time, and a stable identifier. For slide decks and PDFs, it shall preserve slide or page numbers wherever available.

### FR-4: Separate project contexts

The system shall search only the current project by default. It shall not use files from another project unless the user explicitly selects a cross-project search option.

## 5. Material Transformation and Indexing

### FR-5: Extract source content

The system shall extract readable text and structural metadata from supported file types. For slide decks, it shall extract slide number, title when available, body text, and speaker notes when available.

### FR-6: Create LLM-ready source records

The system shall create one or more structured records for each source section. A record shall contain, at minimum:

- Project and source identifiers.
- File name and source type.
- Page or slide number, when applicable.
- Extracted text.
- A concise summary (plain code over the extracted text; no model is involved).
- Keywords or concepts.
- A source location that can be shown to the user.

### FR-7: Support visual-content placeholders

When a slide or page has little extractable text, the system shall retain a reference to the original page/slide image or file. If local OCR or a local vision model is enabled, it may add a generated visual description; generated descriptions must be labelled as such.

### FR-8: Build a local retrieval index

The system shall generate local embeddings for source records and store them in a project-specific retrieval index. Re-importing an unchanged source should not unnecessarily rebuild its records or embeddings.

### FR-9: Show ingestion status

The system shall show whether each file is pending, processing, indexed, partially processed, or failed. For a failed import, it shall show a human-readable error and allow retrying.

## 6. Search and Grounded Question Answering

### FR-10: Search project materials

The system shall support natural-language search within the active project. Search results shall include relevant source excerpts, file names, and slide/page locations.

### FR-11: Answer using retrieved evidence

The system shall retrieve relevant project records before generating an answer. The answer prompt shall instruct the LLM to use the retrieved evidence and avoid presenting unsupported claims as facts.

### FR-12: Cite answers

Every substantive answer shall include citations to the supporting project material. A citation shall identify the file and page/slide number or section. The user shall be able to open or preview the original source from a citation.

### FR-13: Handle insufficient evidence

If retrieval does not provide sufficient support, the system shall say that the project material does not provide enough evidence and suggest a narrower question or additional material. It shall not invent a citation.

### FR-14: Filter searches

The user shall be able to filter search and question-answering by source type and optionally by selected files.

## 7. Research Thinking Tools

### FR-15: Generate a project summary

The system shall generate a project summary based on selected project material. The summary shall distinguish between source-backed observations and user-authored notes where that distinction is available.

### FR-16: Generate a thinking report

The system shall generate a structured report containing:

- Key ideas and approaches.
- Claims and supporting sources.
- Limitations or contradictory observations found in the material.
- Open questions.
- Suggested next actions or meeting topics.

Each evidence-based item in the report shall include at least one source citation.

### FR-17: Find related material

For a selected note, slide, or source record, the system shall show related records from the same project and explain the relationship using a short, source-grounded description.

### FR-18: Prepare a meeting brief

The system shall generate a concise meeting brief from selected project materials. The brief shall include current status, unresolved decisions, questions to discuss, and cited evidence.

## 8. Local Models and Optional Role Separation

### FR-19: Use local LLM services

The system shall support a locally hosted, OpenAI-compatible model endpoint. It shall support separate configuration for an embedding model and a chat model.

Each role shall be selectable from the models already installed in a provider running on the local machine (LM Studio, Ollama), discovered over the loopback interface. Discovery shall only list models and shall not load, unload, or download one. Manual endpoint and model entry shall remain available for any other OpenAI-compatible server.

### FR-20: Use a small model for routine transformations (removed)

Removed: routine transformations (record building, keyword/concept extraction) run as plain
local code with no model, so ingestion never needs an LLM. Model use is limited to chat
(FR-11) and, if later re-enabled, explicitly user-invoked synthesis tasks.

### FR-21: Record model provenance

The system shall record which model produced each generated output. (Escalation to a
separate larger model was removed with FR-20: one chat model serves all synthesis needs.)

### FR-22: Validate structured outputs

The system shall validate model-produced structured records against a defined schema. Invalid records shall be retried, flagged, or excluded from the index rather than silently stored as valid data.

## 9. Privacy, Safety, and Reliability

### FR-23: Keep project data local by default

The system shall store original files, extracted content, embeddings, indexes, and chat history locally by default. It shall not transmit project content to an external service unless the user explicitly enables a remote provider.

### FR-24: Make model/provider use visible

The interface shall show whether local or remote inference is enabled and identify the model used for each generated output.

### FR-25: Protect source integrity

The system shall treat imported source material as read-only. Generated summaries, tags, and reports shall be stored separately from the original files.

### FR-26: Communicate limitations

The interface shall state that generated summaries and connections may be incomplete or inaccurate, especially for image-heavy slides and materials with extraction errors.

## 10. MVP Interface Requirements

The MVP shall provide the following screens or views:

1. **Project list:** create, select, rename, and delete projects.
2. **Project library:** add materials, view ingestion status, filter sources, and open original files.
3. **Ask view:** submit a question, view a cited answer, inspect retrieved sources, and open a source location.
4. **Thinking report view:** generate and view the project summary, open questions, evidence, and next steps.
5. **Settings view:** configure local model endpoints and choose the embedding and chat models.

