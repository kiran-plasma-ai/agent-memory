# Design

This document describes the public contract and invariants behind `memory`. `README.md` covers
installation and everyday use.

## Goal

Give a coding agent deterministic, offline access to two things:

- project documents indexed by recoll/Xapian;
- raw agent-session logs, searched read-only.

Retrieval happens on demand. There is no fact extraction, summary store, vector database, or
runtime LLM.

## Invariants

1. Files are the source of truth. The index must be deletable and rebuildable without data loss.
2. No new database of record. No SQLite, vector store, or normalized session schema.
3. No LLM and no network at runtime.
4. Tags and provenance live in files, not only in the index.
5. Source files and session stores are read-only. `memory` writes only `log.md` and the index.
6. A retrieval failure must not block a session. `brief` still exits 0.

## Architecture

```
project files ──► recollindex ──► ~/memory/index/recoll
                                      ▲
agent ──► memory find ────────────────┘

agent ──► memory sessions ──► ~/.kimi-code, ~/.omp/agent, ~/.jcode (read-only)
```

`memory index` runs `recollindex` with `~/memory/etc/recoll`. `memory find` runs `recollq` with a
constructed query and emits scored snippets. `memory sessions` uses fixed-string search over raw
transcript files. `brief` composes optional log, document, and session pointers.

The runtime is a single Python 3.10+ standard-library executable. `recollindex` and `recollq` are
the index/search boundary; `rg` is used only for session counting. Session JSON is parsed in
Python, preferring message text/content over titles. No runtime LLM, network call, `jq`, or
`iconv` is involved.

## CLI contract

### `memory index [--rebuild]`

Incremental `recollindex -c ~/memory/etc/recoll`; `--rebuild` uses `-z`. Creates the index with mode
`0700` if absent. Does not write to configured topdirs. Recoll diagnostics are captured: success is
silent; a nonzero exit writes them to stderr and returns recoll's status.

### `memory find [--limit N] [--paths] <query...>`

`N` defaults to 10; valid range 1–100. The query is reduced to alphanumeric tokens of length at
least two, stopwords are dropped, and recoll receives
`(title:t1 OR ...) OR (t1 OR ...)`. The result is ranked and deduplicated, at most `N`.

Default output is `absolute-path:line:text`. Matched lines are grouped into blank-line paragraphs;
front matter and heading-only paragraphs are de-prioritised. Terms match whole tokens, and a query
phrase matches only as a contiguous token sequence. The emitted line is the best non-heading line
in the body paragraph with the most query-token occurrences, then token coverage and line score; a
stemming-only match falls back to the first non-metadata paragraph. Hits with no quotable line
(binary or metadata-only) are omitted. Snippet mode fills slots left by document hits with
`memory sessions` hits, formatted `absolute-path:line:snippet`, only when the document arm returned
fewer than `N` paths; when it returned `N` paths, unquotable hits are omitted without a session
backfill, and a failing session store leaves document output intact. `--paths` returns document
paths only; `--snippets` is an alias for the default. Zero hits exit 0. A missing index exits 3.

### `memory sessions [--limit N] <query...>`

`N` defaults to 5; valid range 1–20. Searches `~/.kimi-code/sessions`, `~/.omp/agent/sessions`, and
`~/.jcode/sessions` with fixed-string matching. Only `.json`, `.jsonl`, and `.log` are read. JSON
snippets prefer message `text` or `content` over a session `title`. The output is
`path<TAB>snippet`, at most 300 bytes, with control characters removed. The library's
`SessionHit` also exposes the matching `line`. Ranking is match count, then path. Transcripts are
never modified.

### `memory brief <project> [--max-bytes N]`

Optional. Emits `Recent`, `Docs`, and `Sessions` pointers. It truncates at a line boundary and
never splits UTF-8. If retrieval fails, the missing sections are omitted and the command exits 0.
The library form accepts `working_dirs=...`: Docs are restricted to those directories with no
global fallback, Sessions use the same workspace filter, and Recent keeps only project-matching
lines. With no `working_dirs`, bytes match the CLI.

### `memory log <text...>`

Appends one dated line to `~/memory/log.md`; collapses newlines; preserves prior bytes.

### `memory doctor`

Checks dependencies, config, index, topdirs, and permissions. Exits 1 on any failure.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | success, including zero hits |
| 1 | `doctor` failure |
| 2 | usage error |
| 3 | `find`: index missing |
| 4 | dependency or configuration error |
| 5 | write failure |

## Configuration

`~/memory/etc/recoll/recoll.conf`:

- `topdirs`: document roots to index.
- `dbdir`: index path, normally `~/memory/index/recoll`.
- `skippedPaths`: keep the index, config, tests, and binaries out of the corpus.
- `skippedNames+`: name-based exclusions for build trees, VCS directories, and secret-bearing
  filenames.

The index and config directories are mode `0700`; `log.md` is `0600`.

## Failure handling

- Missing index: `find` exits 3; `brief` still exits 0 with missing sections omitted.
- Missing dependency: exit 4; `brief` omits the affected section.
- Unwritable log: `log` exits 5.
- Malformed front matter must not drop a document body. The markdown filter indexes raw text when
  YAML parsing fails.

## Compatibility

Tested with Arch `recoll 1.46.2-4`. The system `rclmd.py` must index front-matter title/description
and handle numeric YAML tags and malformed front matter. Older or upstream builds may silently drop
markdown bodies; verify with a malformed-YAML file and a numeric-tag file before relying on the
index. No local `mimeconf` or vendored filter is used.

## Tests

- `tests/acceptance.sh`: contract tests against a temporary HOME and fixture corpus.
- `tests/public-bench.sh`: synthetic retrieval smoke test over the fixture corpus. It is not the
  private quality benchmark and makes no scale claims.

## Non-goals

- Embeddings, vector search, reranking, or hybrid retrieval.
- LLM summarization, extraction, judging, or consolidation.
- SQLite, FTS5, or a normalized session database.
- A daemon, web UI, scheduler, or multi-user service.
- Cross-machine sync.
