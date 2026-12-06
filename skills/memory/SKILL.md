---
name: memory
description: >
  Use the local file-first memory CLI to retrieve project documents and prior
  agent-session evidence. Pull-only: query when the task may depend on prior
  work; do not preload or summarize it every session.
---
# Memory

`memory` is a local recoll/Xapian search tool over configured project files and
read-only agent-session logs. It has no network, model, or fact-extraction step.
Use it as retrieval, not as an authority; read the cited source before relying on it.

## When to use

Use it when the task may depend on prior work or project knowledge:

- a decision, requirement, or bug may already be documented;
- the user refers to an earlier session, note, or analysis;
- you need the canonical file before editing or creating a note.

Skip it for self-contained code changes, exact string work, or tasks with no
project-history dependency. Do not paste a brief or note into context by default.

## Commands

```sh
memory find "<2-6 distinctive terms>"          # ranked path:line:text
memory find --paths "<query>"                  # paths only, for scripts
memory sessions "<query>"                      # prior session transcripts
memory brief <project>                         # optional session-start pointer
memory log "<one-line outcome>"                # optional durable writeback
memory index [--rebuild]                       # refresh/rebuild the index
memory doctor                                  # deps/config/index check
```

`find` returns ranked `path:line:text`. Open the cited file and read the surrounding
section; the line is a pointer, not the answer. `sessions` snippets are bounded and
heuristic; open the transcript if the evidence matters.

## Query practice

- Use the domain nouns from the task, not the whole sentence.
- Try a second query with a synonym, identifier, or filename stem if the first misses.
- Use `--paths` when you need a machine-readable list; use default snippets when reading.
- If `memory` exits 3, run `memory index`. If it exits 4 or retrieval fails, continue
  without blocking the task.

## Writeback

- Before creating an analysis or report, search for an existing file that covers it.
- Update that source in place instead of creating a near-duplicate.
- `memory log` is optional and one line; do not append a session report.
- The index is derived; source files remain the source of truth.

## Boundaries

- Session stores and source files are read-only to `memory`.
- The index is local and may contain private text; do not upload or paste it.
- `brief` is optional. The default policy is pull-only: no mandatory preload.
- The acceptance suite covers CLI behavior, not semantic truth.
