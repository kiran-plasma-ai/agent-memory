# AGENTS.md

`memory` is a file-first retrieval CLI over recoll/Xapian. Read `README.md` before changing
behaviour.

## Rules

- Files are the source of truth; the index under `index/` is disposable. Never commit `index/`,
  `briefs/`, `backups/`, `log.md`, or a live `etc/recoll/recoll.conf`.
- Source documents and session stores are read-only. `memory` writes only `log.md` and its index.
- No network, vector store, LLM, or new database of record at runtime.
- Keep the CLI deterministic and offline.
- Use the pull-only policy in `AGENTS-block.txt`; do not reintroduce a mandatory `brief`/`log`.

## Checks

```sh
bash tests/acceptance.sh
bash tests/public-bench.sh
bash -n bin/memory tests/acceptance.sh tests/public-bench.sh
```

Run them after changing the CLI or acceptance contract.
