# AGENTS.md

`memory` is a file-first retrieval CLI over recoll/Xapian. Read `README.md` before changing
behaviour.

## Rules

- Files are the source of truth; the index under `index/` is disposable. Never commit `index/`,
  `briefs/`, `backups/`, `log.md`, or a live `etc/recoll/recoll.conf`.
- Source documents and session stores are read-only. `memory` writes only `log.md` and its index.
- No network, vector store, LLM, or new database of record at runtime.
- Keep the CLI deterministic and offline.

## Memory policy

`AGENTS-block.txt` is the default: expose `memory find` and `memory sessions`, use them when a
task may depend on prior work, skip them when it does not, and keep `brief`/`log` optional. Do not
reintroduce a mandatory brief or per-session log. On lookup tasks the mandatory brief measured
21–61% more cumulative prompt tokens than pull-only, with no correctness gain.

When changing retrieval, run `bash tests/acceptance.sh` and `bash tests/public-bench.sh`. Do not
change a published benchmark number without rerunning the internal harness.

## Checks

```sh
bash tests/acceptance.sh
bash tests/public-bench.sh
python3 -m py_compile bin/memory
bash -n tests/acceptance.sh tests/public-bench.sh
```

Run them after changing the CLI or acceptance contract.
