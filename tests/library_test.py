#!/usr/bin/env python3
"""Regression tests for library scoping; run directly, not part of acceptance."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from memory import Memory  # noqa: E402


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def section(text: str, name: str) -> str:
    marker = f"## {name}\n"
    start = text.index(marker) + len(marker)
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start:end]


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        home = base / "home"
        root = home / "memory"
        os.environ["HOME"] = str(home)
        os.environ["MEMORY_ROOT"] = str(root)

        # Two omp sessions share the bucket basename "alpha"; only the cwd matters.
        omp = home / ".omp" / "agent" / "sessions"
        write(
            omp / "-alpha" / "session_bad.jsonl",
            '{"type":"session","cwd":"/tmp/elsewhere/alpha"}\n'
            '{"text":"alpha unique-needle bad workspace"}\n',
        )
        write(
            omp / "-alpha" / "session_good.jsonl",
            f'{{"type":"session","cwd":"{home / "alpha"}"}}\n'
            '{"text":"alpha unique-needle good workspace"}\n',
        )
        write(
            omp / "-beta" / "session_beta.jsonl",
            f'{{"type":"session","cwd":"{home / "beta"}"}}\n'
            '{"text":"alpha unique-needle beta workspace"}\n',
        )
        # omp tool logs live under a session directory; their parent .jsonl carries cwd.
        write(omp / "-alpha" / "session_bad" / "local" / "0.log", "log-needle-bad\n")
        write(omp / "-alpha" / "session_good" / "local" / "0.log", "log-needle-good\n")
        write(
            omp / "-alpha-sub" / "session_nested.jsonl",
            '{"type":"session","cwd":"/tmp/elsewhere/alpha/sub"}\n'
            '{"text":"log-needle-nested"}\n',
        )
        write(
            omp / "-alpha-sub" / "session_nested" / "local" / "0.log",
            "log-needle-nested\n",
        )

        write(home / "alpha" / "alpha.md", "alpha needle project document\n")
        write(home / "beta" / "beta.md", "beta only project document\n")
        write(
            root / "etc" / "recoll" / "recoll.conf",
            f"topdirs = {home}\n"
            f"dbdir = {root / 'index' / 'recoll'}\n"
            "skippedNames+ = .omp .kimi-code .jcode .git\n",
        )
        write(
            root / "log.md",
            "- 2026-12-06: alpha kickoff decision\n"
            "- 2026-12-06: beta kickoff decision\n"
            "- 2026-12-06: unrelated work\n",
        )

        mem = Memory(root=root)
        assert mem.index() == 0

        # A concrete cwd mismatch must not fall back to the bucket basename.
        bad = mem.sessions("unique-needle", working_dirs=[home / "alpha"])
        assert [hit.path for hit in bad] == [str(omp / "-alpha" / "session_good.jsonl")]
        beta = mem.sessions("unique-needle", working_dirs=[home / "beta"])
        assert [hit.path for hit in beta] == [str(omp / "-beta" / "session_beta.jsonl")]
        assert mem.sessions("unique-needle", working_dirs=[home / "gamma"]) == []

        # omp tool logs must inherit the parent session cwd, not bucket basename.
        assert mem.sessions("log-needle-bad", working_dirs=[home / "alpha"]) == []
        good_log = mem.sessions("log-needle-good", working_dirs=[home / "alpha"])
        assert [hit.path for hit in good_log] == [
            str(omp / "-alpha" / "session_good" / "local" / "0.log")
        ]
        nested = mem.sessions(
            "log-needle-nested",
            working_dirs=[Path("/tmp/elsewhere/alpha/sub")],
        )
        assert str(omp / "-alpha-sub" / "session_nested" / "local" / "0.log") in {
            hit.path for hit in nested
        }

        # Importing the library must not mutate the caller's locale.
        locale_env = dict(os.environ, LC_ALL="C", PYTHONPATH=str(ROOT))
        locale = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os, memory; print(os.environ.get('LC_ALL'))",
            ],
            capture_output=True,
            text=True,
            env=locale_env,
            check=False,
        )
        assert locale.stdout.strip() == "C", locale.stdout

        # Scoped brief: only alpha docs, alpha log lines, alpha sessions.
        scoped = mem.brief("alpha", working_dirs=[home / "alpha"])
        docs = section(scoped, "Docs")
        recent = section(scoped, "Recent")
        sessions = section(scoped, "Sessions")
        assert "alpha.md" in docs and "beta.md" not in docs
        assert "alpha kickoff" in recent and "beta kickoff" not in recent
        assert "unrelated" not in recent
        assert "session_good" in sessions and "session_bad" not in sessions
        assert "session_beta" not in sessions

        # No global docs fallback when the scoped set is empty.
        empty = mem.brief("alpha", working_dirs=[home / "empty"])
        assert section(empty, "Docs") == "(none)"

        # None must stay byte-compatible with the CLI.
        env = dict(os.environ, HOME=str(home), MEMORY_ROOT=str(root))
        cli = subprocess.run(
            [str(ROOT / "bin" / "memory"), "brief", "alpha"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert cli.returncode == 0, cli.stderr
        assert cli.stdout == mem.brief("alpha") + "\n"

    print("library scope tests: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
