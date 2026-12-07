---
name: memory
description: >
  Use the local memory CLI to find project documents and prior agent-session
  evidence. Pull-only: query when prior work may matter; do not preload every session.
---
# Memory

`memory` is local recoll/Xapian search over configured project files and read-only
agent-session logs. Treat hits as pointers, not answers.

## Use when

- a decision, requirement, or bug may already be documented;
- the user refers to earlier work or a prior session;
- you need the canonical file before editing or writing a note.

Skip it for exact-string work or self-contained code changes; use `rg` instead.

## Commands

```sh
memory find "<2-6 distinctive terms>"   # ranked docs; spare slots include sessions
memory find --paths "<query>"           # document paths only, for scripts
memory sessions "<query>"               # prior session transcripts
memory brief <project>                  # optional session-start pointer
memory log "<one-line outcome>"         # optional writeback
memory index [--rebuild]                # refresh or rebuild
memory doctor                           # dependency/config/index check
```

## Reading hits

- Open the cited file around the line; the snippet is not the answer.
- `sessions` snippets are bounded and heuristic; open the transcript for evidence.
- `find` may include session transcripts when document hits do not fill the limit; check the path.
- `--paths` is for scripts; default snippets are for reading.
- Exit 3: run `memory index`. Other failures: continue without blocking the task.

## Writeback

- Search before creating; update the existing source instead of near-duplicates.
- `memory log` is optional and one line; do not append a session report.

## Boundaries

- Sources and session stores are read-only; the index is derived.
- The index may contain private text; do not upload or paste it.
- `brief` is optional; the policy is pull-only.
- Acceptance tests verify CLI behavior, not semantic truth.
