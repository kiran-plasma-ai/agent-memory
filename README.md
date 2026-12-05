# memory

A file-first, rebuildable-index memory CLI for coding agents. It indexes ordinary project files
and raw agent-session logs with recoll/Xapian, then exposes ranked retrieval to an agent through a
small shell command.

No vector database, no fact-extraction pipeline, no runtime LLM, no network. Files are the source
of truth; the index is disposable and rebuildable.

## Requirements

- Linux
- `recoll` **1.46.2-4 or newer** (system `rclmd.py` must index front-matter title/description and
  handle numeric YAML tags / malformed front matter)
- `bash`, `recollq`, `recollindex`, `rg`, `jq`, `iconv`, `coreutils`

## Install

```sh
git clone <repo-url> ~/memory
cd ~/memory
mkdir -p etc/recoll
cp etc/recoll/recoll.conf.example etc/recoll/recoll.conf
$EDITOR etc/recoll/recoll.conf     # set topdirs to your document roots
chmod 700 etc/recoll
./bin/memory index
./bin/memory doctor
```

`memory` hardcodes `~/memory` as its root. Install it there, or adjust `ROOT` in `bin/memory`.

## Commands

```sh
memory index [--rebuild]              # update or rebuild the recoll index
memory find [--limit N] <query...>    # ranked absolute paths
memory sessions [--limit N] <query...># ranked raw agent-session hits (path + snippet)
memory brief <project> [--max-bytes N]# optional session-start brief
memory log <text...>                  # append one dated line to log.md
memory doctor                         # dependency/config/index checks
```

The index lives at `~/memory/index/recoll`; deleting it loses nothing except the index. Source
files and session stores are never modified.

## Agent policy

`AGENTS-block.txt` is the default pull-only policy:

- expose `memory find` and `memory sessions`;
- use them when a task may depend on prior work or project knowledge;
- skip them when it does not;
- `brief` and `log` remain available but are optional.

Copy the block verbatim into a project's `AGENTS.md`. The block is intentionally small: query-time
search over files and raw logs beat mandatory preloading in wire-level tests across jcode, omp, and
kimi-code.

## Design

- **Files are the source of truth.** The index is a derived view and can be rebuilt.
- **No new database of record.** No SQLite, vector store, or normalized session schema.
- **No LLM and no network at runtime.** Retrieval is deterministic and offline.
- **Read-only sources.** `memory` writes only `log.md` (and the disposable index).
- **Pull, not push.** Retrieve on demand; do not inject a fixed summary every session.

## Optional periodic indexing

The repo ships a user systemd timer that runs `memory index` every 15 minutes:

```sh
mkdir -p ~/.config/systemd/user
ln -sf ~/memory/etc/systemd/user/memory-index.service ~/.config/systemd/user/
ln -sf ~/memory/etc/systemd/user/memory-index.timer   ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now memory-index.timer
systemctl --user list-timers memory-index.timer
```

The unit assumes the repo is installed at `~/memory` (the CLI's root). It is an incremental
one-shot, not a real-time monitor. With `Linger=no`, the timer runs while your user manager is
active; `Persistent=true` catches up on the next login.

## Tests

```sh
bash tests/acceptance.sh    # temp HOME, fixture corpus, no live ~/memory writes
bash -n bin/memory tests/acceptance.sh
```

The acceptance suite covers the CLI contract (exit codes, permissions, brief shape/degradation,
secret exclusion, malformed front matter, session search, determinism). It uses the system recoll
configuration and a temporary index.

## Privacy and limitations

- `skippedNames+` excludes common secret-bearing names, but it is name-based, not a content scanner.
- The index contains private data; keep `~/memory/index` mode `0700`.
- `memory sessions` reads transcripts read-only and prints bounded snippets; it never copies or
  uploads them.
- `find` returns paths only. `brief` is optional and path-oriented.
- The private retrieval benchmark and A/B harness are not included in this repository; they depend
  on a local corpus and session store.

## License

MIT. See `LICENSE`.
