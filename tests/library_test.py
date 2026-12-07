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
from memory import Memory, MemoryError, _run_capture  # noqa: E402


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
            omp / "-alpha" / "2026-12-05T10-00-00-000Z_dated.jsonl",
            '{"type":"session"}\n'
            '{"text":"alpha dated-session-needle"}\n',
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
            "log-needle-nested local log\n",
        )

        kimi = home / ".kimi-code" / "sessions"
        write(
            kimi / "wd_alpha_hash" / "ses_a" / "wire.jsonl",
            '{"text":"kimi-needle alpha"}\n',
        )
        write(
            kimi / "wd_beta_hash" / "ses_b" / "wire.jsonl",
            '{"text":"kimi-needle beta"}\n',
        )
        write(
            home / ".kimi-code" / "workspaces.json",
            json.dumps(
                {
                    "workspaces": {
                        "wd_alpha_hash": {"root": str(home / "alpha")},
                        "wd_beta_hash": {"root": str(home / "beta")},
                    }
                }
            ),
        )
        write(
            kimi / "wd_alpha_unmapped" / "ses_u" / "wire.jsonl",
            '{"text":"unmapped-kimi-needle"}\n',
        )

        jcode = home / ".jcode" / "sessions"
        jcode_checkpoint = jcode / "session_fox_1796241264676_hash.json"
        write(
            jcode_checkpoint,
            json.dumps(
                {
                    "working_dir": str(home / "alpha"),
                    "text": "jcode-checkpoint-needle",
                }
            )
            + "\n",
        )
        write(
            jcode / "session_fox_1796241264676_hash.journal.jsonl",
            '{"text":"journal-other"}\n',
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
        index_rc = mem.index()
        assert index_rc == 0

        # A concrete cwd mismatch must not fall back to the bucket basename.
        bad = mem.sessions("unique-needle", working_dirs=[home / "alpha"])
        assert [hit.path for hit in bad] == [str(omp / "-alpha" / "session_good.jsonl")]
        beta = mem.sessions("unique-needle", working_dirs=[home / "beta"])
        assert [hit.path for hit in beta] == [str(omp / "-beta" / "session_beta.jsonl")]
        assert mem.sessions("unique-needle", working_dirs=[home / "gamma"]) == []

        # Scoped roots narrow omp/kimi buckets; unknown scopes fall back to full roots.
        alpha_roots = mem._scoped_session_dirs([home / "alpha"])
        assert omp / "-alpha" in alpha_roots
        assert omp / "-beta" not in alpha_roots
        assert kimi / "wd_alpha_hash" in alpha_roots
        assert kimi / "wd_beta_hash" not in alpha_roots
        unknown_roots = mem._scoped_session_dirs([home / "gamma"])
        assert omp not in unknown_roots and kimi not in unknown_roots, unknown_roots
        kimi_alpha = mem.sessions("kimi-needle", working_dirs=[home / "alpha"])
        assert str(kimi / "wd_alpha_hash" / "ses_a" / "wire.jsonl") in {
            hit.path for hit in kimi_alpha
        }
        assert mem.sessions("kimi-needle", working_dirs=[home / "beta"])[0].path.endswith(
            "wd_beta_hash/ses_b/wire.jsonl"
        )
        unmapped = mem.sessions("unmapped-kimi-needle", working_dirs=[home / "alpha"])
        assert [hit.path for hit in unmapped] == [
            str(kimi / "wd_alpha_unmapped" / "ses_u" / "wire.jsonl")
        ], unmapped
        jcode_hit = mem.sessions("jcode-checkpoint-needle", working_dirs=[home / "alpha"])
        assert [hit.path for hit in jcode_hit] == [str(jcode_checkpoint)], jcode_hit

        # Metadata-only matches must not leak raw JSON; prose and thinking are extracted.
        write(
            omp / "-alpha" / "session_meta.jsonl",
            f'{{"type":"session","cwd":"{home / "alpha"}"}}\n'
            '{"type":"model_usage","note":"meta-needle"}\n',
        )
        write(
            omp / "-alpha" / "session_prose.jsonl",
            f'{{"type":"session","cwd":"{home / "alpha"}"}}\n'
            '{"type":"message","message":{"role":"assistant","content":'
            '[{"type":"text","text":"prose-needle is readable"}]}}\n',
        )
        write(
            omp / "-alpha" / "session_think.jsonl",
            f'{{"type":"session","cwd":"{home / "alpha"}"}}\n'
            '{"type":"message","message":{"role":"assistant","content":'
            '[{"type":"thinking","thinking":"thinking-needle is readable"}]}}\n',
        )
        header = f'{{"type":"session","cwd":"{home / "alpha"}"}}\n'
        write(
            omp / "-alpha" / "noise_meta_a.jsonl",
            header + '{"type":"model_usage","note":"noise-meta-only"}\n' * 3,
        )
        write(
            omp / "-alpha" / "noise_meta_b.jsonl",
            header + '{"type":"model_usage","note":"noise-meta-only"}\n' * 2,
        )
        write(
            omp / "-alpha" / "noise_meta_c.jsonl",
            header + '{"type":"model_usage","note":"noise-broad"}\n' * 5,
        )
        prose_line = (
            '{"type":"message","message":{"role":"assistant","content":'
            '[{"type":"text","text":"noise-broad prose duplicate"}]}}\n'
        )
        write(omp / "-alpha" / "noise_prose_a.jsonl", header + prose_line)
        write(omp / "-alpha" / "noise_prose_b.jsonl", header + prose_line)
        write(
            omp / "-alpha" / "session_pretty.json",
            '{\n  "type": "state",\n  "note": "pretty-json-needle"\n}\n',
        )
        write(
            omp / "-alpha" / "session_same.jsonl",
            header + '{"text":"same-basename-needle alpha"}\n',
        )
        write(
            omp / "-beta" / "session_same.jsonl",
            f'{{"type":"session","cwd":"{home / "beta"}"}}\n'
            '{"text":"same-basename-needle beta"}\n',
        )
        write(
            omp / "-alpha" / "session_good" / "changes.jsonl",
            '{"text":"changes-needle ignored"}\n',
        )
        meta = mem.sessions("meta-needle", working_dirs=[home / "alpha"])
        assert meta and meta[0].snippet == "[jsonl] type=model_usage", meta
        prose = mem.sessions("prose-needle", working_dirs=[home / "alpha"])
        assert prose and prose[0].snippet == "prose-needle is readable", prose
        assert prose[0].line >= 1, prose
        # find fills remaining snippet slots with session hits; --paths does not.
        saved_find_paths = mem._find_paths
        try:
            mem._find_paths = lambda limit, query: []
            merged = mem.find("prose-needle", limit=2)
            docs_only = mem.find("prose-needle", limit=2, paths=True)
        finally:
            mem._find_paths = saved_find_paths
        assert merged == [f"{prose[0].path}:{prose[0].line}:{prose[0].snippet}"], merged
        assert docs_only == [], docs_only
        think = mem.sessions("thinking-needle", working_dirs=[home / "alpha"])
        assert think and think[0].snippet == "thinking-needle is readable", think
        assert mem.sessions("changes-needle", working_dirs=[home / "alpha"]) == []
        noise_meta = mem.sessions("noise-meta-only", limit=5, working_dirs=[home / "alpha"])
        assert len(noise_meta) == 1, noise_meta
        assert noise_meta[0].snippet == "[jsonl] type=model_usage", noise_meta
        noise = mem.sessions("noise-broad", limit=5, working_dirs=[home / "alpha"])
        assert noise, noise
        assert all(not hit.snippet.startswith("[jsonl]") for hit in noise), noise
        assert len(noise) == 1, noise
        assert noise[0].snippet == "noise-broad prose duplicate", noise
        pretty = mem.sessions("pretty-json-needle", working_dirs=[home / "alpha"])
        assert pretty and pretty[0].snippet.startswith("[jsonl]"), pretty
        same = mem.sessions("same-basename-needle", limit=5)
        assert {hit.path for hit in same} == {
            str(omp / "-alpha" / "session_same.jsonl"),
            str(omp / "-beta" / "session_same.jsonl"),
        }, same

        # .log content is cleaned by content, not by extension.
        logdir = omp / "-alpha" / "session_good" / "local"
        write(
            logdir / "1.log",
            '{"type":"model_usage","note":"log-object-type-needle"}\n',
        )
        write(
            logdir / "2.log",
            '{"host":"workstation","now":1796562947,'
            '"sessions":["log-object-untyped-needle"]}\n',
        )
        write(logdir / "3.log", '[{"note":"log-array-needle"}]\n')
        write(logdir / "4.log", "log-prose-needle is readable prose\n")
        write(
            logdir / "5.log",
            '{"type":"big","note":"log-oversized-needle","pad":"'
            + "x" * 100_001
            + '"}\n',
        )
        typed = mem.sessions("log-object-type-needle", working_dirs=[home / "alpha"])
        assert typed and typed[0].snippet == "[jsonl] type=model_usage", typed
        untyped = mem.sessions("log-object-untyped-needle", working_dirs=[home / "alpha"])
        assert untyped and untyped[0].snippet == "[jsonl]", untyped
        array = mem.sessions("log-array-needle", working_dirs=[home / "alpha"])
        assert array and array[0].snippet == "[jsonl]", array
        prose = mem.sessions("log-prose-needle", working_dirs=[home / "alpha"])
        assert prose and prose[0].snippet == "log-prose-needle is readable prose", prose
        oversized = mem.sessions("log-oversized-needle", working_dirs=[home / "alpha"])
        assert oversized and oversized[0].snippet.startswith('{"type":"big"'), oversized
        for hit in (typed, untyped, array):
            assert not hit[0].snippet.startswith("{"), hit
            assert hit[0].snippet.startswith("[jsonl]"), hit

        # omp tool logs must inherit the parent session cwd, not bucket basename.
        assert mem.sessions("log-needle-bad", working_dirs=[home / "alpha"]) == []
        good_log = mem.sessions("log-needle-good", working_dirs=[home / "alpha"])
        assert [hit.path for hit in good_log] == [
            str(omp / "-alpha" / "session_good" / "local" / "0.log")
        ]
        nested = mem.sessions(
            "log-needle-nested local",
            working_dirs=[Path("/tmp/elsewhere/alpha/sub")],
        )
        assert str(omp / "-alpha-sub" / "session_nested" / "local" / "0.log") in {
            hit.path for hit in nested
        }

        # Binary files must not produce a snippet; text files fall back to prose.
        pdf = base / "sample.pdf"
        pdf.write_bytes(b"%PDF-1.7\n\x00\x01binarybody")
        assert mem._snippet_lines([str(pdf)], "missing-query") == []
        text = base / "stemmed-only.md"
        write(text, "\nstemmed prose line\n")
        assert mem._snippet_lines([str(text)], "missing-query") == [
            f"{text}:2:stemmed prose line"
        ]
        assert Memory._clean_snippet("line one\nline two") == "line one line two"

        # Paragraph selection: skip front matter and heading-only paragraphs.
        selection = base / "selection.md"
        write(
            selection,
            "---\ntitle: metaneedle page\n---\n# metaneedle page\n\n"
            "body metaneedle context\n\n# metaneedle heading\n\n"
            "second body metaneedle\n",
        )
        picked = mem._snippet_lines([str(selection)], "metaneedle")
        assert picked and "metaneedle" in picked[0], picked
        assert "body metaneedle" in picked[0] or "second body" in picked[0], picked

        # Token matching: "api" must not match inside "capital".
        token_doc = base / "token-match.md"
        write(token_doc, "capital capital capital\n\napi appears once\n")
        picked = mem._snippet_lines([str(token_doc)], "api")
        assert picked and "api appears once" in picked[0], picked

        # A short paragraph is still quotable.
        short = base / "short.md"
        write(short, "intro text\n\n63 °C\n")
        picked = mem._snippet_lines([str(short)], "63")
        assert picked and "63 °C" in picked[0], picked

        # Above the paragraph cap, line selection still returns evidence.
        big = base / "big.md"
        big.write_text("x" * 1_000_001 + "\nneedle\n", encoding="utf-8")
        assert Memory._paragraphs(str(big)) is None
        picked = mem._snippet_lines([str(big)], "needle")
        assert picked and "needle" in picked[0], picked

        # Subprocess calls must be bounded.
        try:
            _run_capture(
                [sys.executable, "-c", "import time; time.sleep(1)"],
                "timeout",
                timeout=0.05,
            )
        except MemoryError as exc:
            assert exc.code == 4
        else:
            raise AssertionError("_run_capture did not enforce timeout")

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
        assert "wd_alpha_hash" in sessions and "wd_beta_hash" not in sessions
        assert "session_bad" not in sessions and "session_beta" not in sessions
        dated_path = str(omp / "-alpha" / "2026-12-05T10-00-00-000Z_dated.jsonl")
        assert f"2026-12-05 {dated_path}" in sessions, sessions

        # No global docs fallback when the scoped set is empty.
        empty = mem.brief("alpha", working_dirs=[home / "empty"])
        assert "## Docs" not in empty, empty
        assert "(none)" not in empty, empty
        no_memory = mem.brief("gamma", working_dirs=[home / "empty"])
        assert no_memory == "# Brief: gamma", no_memory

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
        doctor = subprocess.run(
            [str(ROOT / "bin" / "memory"), "doctor", "extra"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert doctor.returncode == 2, doctor
        dash = subprocess.run(
            [str(ROOT / "bin" / "memory"), "find", "--", "-x"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert dash.returncode == 0, dash

    print("library scope tests: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
