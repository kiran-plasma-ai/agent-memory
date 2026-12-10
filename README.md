# memory

A file-first memory CLI for coding agents. It ranks project files with recoll/Xapian and searches
raw agent-session logs directly. There is no vector database, fact extraction, runtime LLM, or
network call. Files are the source of truth; the index is disposable and rebuildable.

## Requirements

- Linux
- `recoll` with the markdown-filter fixes used here. Tested with Arch `recoll 1.46.2-4`.
  The system `rclmd.py` must index front-matter title/description and handle numeric YAML tags and
  malformed front matter. Older or upstream builds may silently drop markdown bodies.
- `python3` (3.10+), `recollq`, `recollindex`, `rg`, `coreutils`; `bash` for the test scripts.

## Install

```sh
git clone https://github.com/kiran-plasma-ai/agent-memory.git ~/memory
cd ~/memory
mkdir -p etc/recoll
cp etc/recoll/recoll.conf.example etc/recoll/recoll.conf
$EDITOR etc/recoll/recoll.conf      # set topdirs to your document roots
chmod 700 etc/recoll
export PATH="$HOME/memory/bin:$PATH"
memory index
memory doctor
```

`memory` hardcodes `~/memory` as its root. Install it there, or adjust `ROOT` in `bin/memory`.
`memory doctor` must print only `ok:` lines before you rely on retrieval.

## Arch package

The repository includes an `agent-memory` package under `packaging/arch`. It does not auto-enable
the timer or create user data.

```sh
cd packaging/arch
makepkg -f
sudo pacman -U agent-memory-1.0.0-1-any.pkg.tar.zst

mkdir -p ~/memory/etc/recoll
cp /usr/share/agent-memory/recoll.conf.example ~/memory/etc/recoll/recoll.conf
$EDITOR ~/memory/etc/recoll/recoll.conf       # set topdirs
chmod 700 ~/memory/etc/recoll
memory index
memory doctor
systemctl --user enable --now memory-index.timer
```

The package installs `/usr/bin/memory`, the example config, the pull-only AGENTS block, the memory
skill, docs, and `memory-index.service`/`.timer` under `/usr/lib/systemd/user`.

## Agent skill

The reusable skill is in `skills/memory/SKILL.md`; the package installs it under
`/usr/share/agent-memory/skills/memory/SKILL.md`.

```sh
mkdir -p ~/.agents/skills
cp -r /usr/share/agent-memory/skills/memory ~/.agents/skills/
```

From a checkout, copy `skills/memory` instead. The skill documents pull-only retrieval, query
practice, optional writeback, and the boundary between a snippet and its source.

## Commands

```sh
memory index [--rebuild]               # update or rebuild the recoll index
memory find [--limit N] [--paths] <query...>  # ranked snippets; spare slots filled from sessions
memory sessions [--limit N] <query...> # session path plus bounded snippet
memory brief <project> [--max-bytes N] # optional session-start brief
memory log <text...>                   # append one dated line to log.md
memory doctor                          # dependency, config, and index checks
```

The index lives at `~/memory/index/recoll`. Deleting it loses only the index. Source files and
session stores are never modified.

## Implementation

`bin/memory` is a single Python 3.10+ standard-library CLI. It calls `recollindex` and `recollq`;
`memory sessions` also uses `rg` for fast raw-log counting. No `jq` or `iconv` is required.

`find` defaults to `path:line:text`. Matched lines are grouped into blank-line paragraphs; front
matter and heading-only paragraphs are treated as metadata and de-prioritised. Terms match whole
tokens, and a query phrase matches only as a contiguous token sequence. The emitted line is the
best non-heading line in the body paragraph with the most query-token occurrences, then token
coverage and line score; a stemming-only match falls back to the first non-metadata paragraph.
Binary or metadata-only matches have no line to quote and are omitted. When the document arm
returns fewer than `N` paths, `find` fills the remaining slots with `sessions` hits in
`path:line:snippet` form; a binary hit does not trigger a session scan when the document quota is
already full. `--paths` keeps the bare-path form used by benchmarks and is document-only.

Session JSON is parsed natively. Snippet extraction prefers message `text` or `content` over a
session `title`, truncates to 300 UTF-8 bytes, and removes control characters.

The acceptance and benchmark harnesses remain Bash scripts under `tests/`.

## Python API

The package is importable without installation when the repository root is on `sys.path`:

```python
from pathlib import Path
from memory import Memory, SessionHit, MemoryError

mem = Memory()                 # $MEMORY_ROOT or ~/memory
hits = mem.sessions("query", limit=20, working_dirs=[Path("/workspace/project")])
text = mem.brief("project")    # no trailing newline
scoped = mem.brief("project", working_dirs=[Path("/workspace/project")])
```

`Memory.find`, `.index`, `.log`, and `.doctor` are available too. `sessions` filters
omp/Kimi/jcode sessions by workspace when `working_dirs` is set; `None` preserves global search.
Scoped `brief` limits Docs to those directories, Sessions to those workspaces, and Recent to
log lines mentioning the project. `SessionHit` carries `path`, a bounded `snippet`, and the
matching `line`.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | success, including zero hits |
| 1 | `doctor` failures |
| 2 | usage error |
| 3 | `find`: index missing |
| 4 | dependency or configuration error |
| 5 | write failure |

`brief` exits 0 even when retrieval fails, so a broken index does not block a session start.

## Configuration

`etc/recoll/recoll.conf` controls the index:

- `topdirs`: document roots. The example indexes only `~/memory`; add your own roots.
- `dbdir`: index location; keep it under `~/memory/index/recoll`.
- `skippedPaths`: keeps the index, config, tests, and binaries out of the corpus.
- `skippedNames+`: excludes common secret-bearing names. It is name-based, not a content scanner.

`memory index` is incremental. Use `memory index --rebuild` after changing the filter, the recoll
package, or the index configuration. `memory index` captures `recollindex` stdout/stderr: a
successful run prints nothing, and a nonzero exit writes recoll's diagnostics to stderr and returns
its status.

`memory find` builds an any-term query over title and body, drops a small stopword list, and returns
ranked `path:line:text` hits, filling spare slots with session hits; `--paths` returns document
paths only. `memory sessions` searches
`~/.kimi-code/sessions`, `~/.omp/agent/sessions`, and `~/.jcode/sessions` when those stores exist.
`memory brief` composes recent log lines, document paths, and session paths; it is optional.

## Agent policy

`AGENTS-block.txt` is the pull-only policy:

- expose `memory find` and `memory sessions`;
- use them when a task may depend on prior work or project knowledge;
- skip them when it does not;
- `brief` and `log` remain available but are optional.

Copy the block verbatim into a project's `AGENTS.md`. Internal wire-level tests motivated this
policy; the test harness and private corpus are not part of this repository.

## Benchmarks

Internal before/after results. The harness, private corpus, and raw rows are not in this
repository, so treat these as directional rather than reproducible public benchmarks.

Retrieval, 50 private probes. Baseline: 1,393 docs with duplicate mirrors. Final: 1,234 docs after
mirror exclusion and front-matter metadata indexing.

| | r@1 | r@5 | MRR |
|---|---:|---:|---:|
| Baseline | 0.72 | 1.00 | 0.827 |
| Final | **0.80** | **1.00** | **0.884** |

Agent context, wire-level cumulative prompt tokens on two knowledge tasks:

| Harness | No memory | Pull-only | Pull vs no memory | Push-brief vs pull |
|---|---:|---:|---:|---:|
| jcode | 164,381 | 58,739 | −64% | +21% |
| omp | 138,046 | 58,472 | −58% | +34% |
| kimi | 194,012 | 73,114 | −62% | +61% |

Pull-only won 12/12 pull-vs-push comparisons across three reps on jcode and omp. All clean cells
were correct. On a memory-irrelevant coding task, pull cost about 0; mandatory push added 4.4% on
omp and 21.8% on kimi (jcode skipped the brief). Setup: qwen4-35b-a3b, jcode/omp/kimi, two lookup
tasks plus one micro-task. This is a small internal study, not a general benchmark.

Public smoke test: `tests/public-bench.sh` scores r@1 5/5 and r@5 5/5 on the fixture corpus.

## Design

- **Files are the source of truth.** The index is a derived view and can be rebuilt.
- **No additional database of record.** No SQLite, vector store, or normalized session schema.
- **No LLM and no network at runtime.** Retrieval is deterministic and offline.
- **Read-only sources.** `memory` writes only `log.md` and the disposable index.
- **Pull, not push.** Retrieve on demand; do not inject a fixed summary every session.

The full CLI contract, exit codes, failure behavior, and compatibility notes are in
[`docs/DESIGN.md`](docs/DESIGN.md).

## Optional periodic indexing

The repo ships a user systemd timer that runs `memory index` every 5 minutes:

```sh
mkdir -p ~/.config/systemd/user
ln -sf ~/memory/etc/systemd/user/memory-index.service ~/.config/systemd/user/
ln -sf ~/memory/etc/systemd/user/memory-index.timer   ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now memory-index.timer
systemctl --user list-timers memory-index.timer
```

The unit assumes the repo is installed at `~/memory`. It is an incremental one-shot, not a
real-time monitor. Check `loginctl show-user "$USER" -p Linger`; if `Linger=no` (the default), the
timer runs while your user manager is active. `Persistent=true` catches up on the next login.

## Tests

```sh
bash tests/acceptance.sh    # temp HOME, fixture corpus, no writes to live ~/memory
bash tests/public-bench.sh  # synthetic retrieval smoke over the same fixtures
python3 -m py_compile bin/memory
bash -n tests/acceptance.sh tests/public-bench.sh
```

The acceptance suite covers exit codes, permissions, brief shape and degradation, secret-name
exclusion, malformed front matter, session search, and determinism. It uses a temporary recoll
config and the system markdown filter.

`tests/public-bench.sh` checks ranked retrieval for five public fixtures: body text, front-matter
description, numeric tags, malformed YAML, and a path containing a space. It is a smoke test, not
the private 50-probe quality benchmark.

## Privacy and limitations

- The index contains private data; keep `~/memory/index` mode `0700`.
- `skippedNames+` excludes common secret names, but it cannot find secrets inside ordinary files.
- `memory sessions` reads transcripts read-only and prints bounded snippets; it never copies or
  uploads them.
- `find` returns ranked `path:line:text` snippets and may append session hits when document hits do not fill the limit; `--paths` returns document paths only. `brief` is optional and path-oriented.
- A public synthetic smoke benchmark is included; the private quality benchmark and A/B harness
  are not, because they depend on a local corpus and session store.

## License

MIT. See `LICENSE`.
