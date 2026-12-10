"""File-first memory search over recoll and read-only agent-session logs."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VERSION = "1.0.0"
LineScore = tuple[int, int, int, int, int]
Match = tuple[LineScore, int, str]
TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _phrase_in_tokens(tokens: list[str], words: list[str]) -> bool:
    """True when the query tokens appear contiguously in the text tokens."""
    if not words or len(tokens) < len(words):
        return False
    width = len(words)
    return any(
        tokens[index:index + width] == words
        for index in range(len(tokens) - width + 1)
    )


STOP = set(
    """a an the and or of to in on for with from that this these those is are was were
    be been being what which who whom whose how why when where does do did can could
    should would may might will about into over under than then there their they it
    its as at by not no if but so we you i milyen melyik melyek mi mit ki kit hol
    mikor miért hogyan van vannak volt voltak kell lehet csak nem is meg de hogy mint
    az egy és ezt azt aki amely amelyek ez ezek""".split()  # noqa: SIM905
)
TEXT_SUFFIXES = frozenset(
    {
        "",
        ".md",
        ".markdown",
        ".txt",
        ".rst",
        ".json",
        ".jsonl",
        ".log",
        ".py",
        ".pyi",
        ".go",
        ".rs",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".htm",
        ".css",
        ".scss",
        ".sh",
        ".bash",
        ".zsh",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".csv",
        ".tsv",
        ".tex",
        ".org",
        ".xml",
        ".sql",
        ".java",
        ".kt",
        ".rb",
        ".php",
        ".pl",
        ".lua",
        ".vim",
        ".el",
    }
)


class MemoryError(Exception):
    """Missing index, dependency, or configuration.

    This name intentionally shadows the builtin ``MemoryError`` for the
    public API; use ``builtins.MemoryError`` explicitly if both are needed.
    """

    def __init__(self, message: str, code: int = 4) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class SessionHit:
    """One matching session transcript, its bounded snippet, and its line."""

    path: str
    snippet: str
    line: int = 1


def _have(command: str) -> bool:
    return shutil.which(command) is not None


def _env() -> dict[str, str]:
    env = dict(os.environ)
    if (env.get("LC_ALL") or env.get("LANG") or "") in ("", "C", "POSIX"):
        env["LC_ALL"] = "C.UTF-8"
    return env


def _run_capture(
    command: list[str], error: str, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            env=_env(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise MemoryError(f"{error} (timeout)", 4) from exc
    except OSError as exc:
        raise MemoryError(error, 4) from exc


class Memory:
    """Search project documents and prior agent sessions.

    ``root`` defaults to ``$MEMORY_ROOT`` or ``~/memory``.
    """

    def __init__(self, root: str | Path | None = None) -> None:
        if root is None:
            root = os.environ.get("MEMORY_ROOT") or str(Path.home() / "memory")
        self.root = Path(root).expanduser()
        self.home = Path.home()
        self.conf = self.root / "etc" / "recoll"
        self.db = self.root / "index" / "recoll"
        self.log_path = self.root / "log.md"
        self.omp_root = self.home / ".omp" / "agent" / "sessions"
        self.kimi_root = self.home / ".kimi-code" / "sessions"
        self.jcode_root = self.home / ".jcode" / "sessions"
        self._kimi_workspaces: dict[str, str] | None = None

    # -- retrieval ---------------------------------------------------------

    @staticmethod
    def _terms(text: str) -> list[str]:
        found: list[str] = []
        seen: set[str] = set()
        for raw in TOKEN_RE.findall(text):
            word = raw.casefold()
            if len(word) < 2 or word in STOP or word in seen:
                continue
            seen.add(word)
            found.append(word)
        return found

    def _find_paths(self, limit: int, query: str) -> list[str]:
        if not _have("recollq"):
            raise MemoryError("find failed", 4)
        if not (self.db / "iamglass").is_file():
            raise MemoryError("index missing; run 'memory index'", 3)
        words = self._terms(query)
        if words:
            title = " OR ".join(f"title:{word}" for word in words)
            body = " OR ".join(words)
            recoll_query = f"({title}) OR ({body})"
        else:
            recoll_query = query
        proc = _run_capture(
            [
                "recollq",
                "-c",
                str(self.conf),
                "--paths-only",
                "-n",
                f"0-{limit}",
                "--",
                recoll_query,
            ],
            "find failed",
            timeout=15,
        )
        if proc.returncode != 0:
            raise MemoryError("find failed", 4)
        paths: list[str] = []
        seen: set[str] = set()
        for raw in proc.stdout.splitlines():
            path = raw.strip().removeprefix("file://")
            if path and path not in seen:
                seen.add(path)
                paths.append(path)
        return paths

    @staticmethod
    def _paragraphs(path: str) -> list[tuple[int, int, str]] | None:
        """Return blank-line-separated paragraphs, or None if too large."""
        try:
            if Path(path).stat().st_size > 1_000_000:
                return None
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        paragraphs: list[tuple[int, int, str]] = []
        start: int | None = None
        end = 0
        buffer: list[str] = []
        frontmatter = False
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if start is None:
                if not stripped:
                    continue
                start = lineno
                end = lineno
                frontmatter = lineno == 1 and stripped == "---"
            if frontmatter:
                buffer.append(line)
                end = lineno
                if len(buffer) > 1 and stripped == "---":
                    paragraphs.append((start, end, "\n".join(buffer)))
                    start = None
                    buffer = []
                    frontmatter = False
                continue
            if stripped:
                buffer.append(line)
                end = lineno
            elif buffer:
                paragraphs.append((start, end, "\n".join(buffer)))
                start = None
                buffer = []
        if buffer and start is not None:
            paragraphs.append((start, end, "\n".join(buffer)))
        return paragraphs

    @staticmethod
    def _is_meta_paragraph(start: int, text: str) -> bool:
        """Frontmatter and heading-only paragraphs are metadata, not evidence."""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return True
        if start == 1 and len(lines) >= 2 and lines[0] == "---" and lines[-1] == "---":
            return True
        return len(lines) == 1 and lines[0].startswith("#")

    @staticmethod
    def _first_text_line(path: str) -> tuple[int, str] | None:
        paragraphs = Memory._paragraphs(path)
        if paragraphs:
            for start, _end, text in paragraphs:
                if Memory._is_meta_paragraph(start, text):
                    continue
                for offset, line in enumerate(text.splitlines()):
                    if line.strip():
                        return start + offset, line.rstrip("\r\n")
        try:
            with Path(path).open(encoding="utf-8", errors="replace") as handle:
                for lineno, line in enumerate(handle, 1):
                    if line.strip():
                        return lineno, line.rstrip("\r\n")
        except OSError:
            return None
        return None

    @staticmethod
    def _scan_matches(
        paths: list[str], query: str, words: list[str]
    ) -> dict[str, list[Match]]:
        """Return matching lines per path from one batched rg call (top 50)."""
        if not paths:
            return {}
        patterns = list(
            dict.fromkeys([re.escape(query), *(re.escape(word) for word in words)])
        )
        command = ["rg", "-n", "-i", "--with-filename", "--null", "--no-messages"]
        for pattern in patterns:
            command.extend(["-e", pattern])
        command.append("--")
        command.extend(paths)
        try:
            proc = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                errors="replace",
                env=_env(),
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if proc.returncode not in (0, 1):
            return {}
        matches: dict[str, list[Match]] = {}
        for row in proc.stdout.splitlines():
            if "\x00" not in row:
                continue
            path, rest = row.split("\x00", 1)
            if ":" not in rest:
                continue
            line_no_text, line = rest.split(":", 1)
            try:
                lineno = int(line_no_text)
            except ValueError:
                continue
            stripped = line.strip()
            if not stripped:
                continue
            lowered = line.casefold()
            line_tokens = TOKEN_RE.findall(lowered)
            counts = Counter(line_tokens)
            exact = int(_phrase_in_tokens(line_tokens, words))
            matched = [word for word in words if counts[word]]
            if not exact and not matched:
                continue
            frequency = sum(counts[word] for word in words)
            heading = int(stripped.startswith("#"))
            score = (exact, len(matched), frequency, heading, -lineno)
            matches.setdefault(path, []).append((score, lineno, line))
        capped: dict[str, list[Match]] = {}
        for path, rows in matches.items():
            rows.sort(key=lambda item: item[0], reverse=True)
            capped[path] = rows[:50]
        return capped

    def _best_paragraph_line(
        self, path: str, rows: list[Match], words: list[str]
    ) -> tuple[int, str] | None:
        paragraphs = self._paragraphs(path)
        if not paragraphs:
            return None
        best: tuple[tuple[int, int, int, int, LineScore], int, list[Match]] | None = None
        for start, end, text in paragraphs:
            inside = [row for row in rows if start <= row[1] <= end]
            if not inside:
                continue
            lowered = text.casefold()
            text_tokens = TOKEN_RE.findall(lowered)
            counts = Counter(text_tokens)
            coverage = sum(1 for word in words if counts[word])
            frequency = sum(counts[word] for word in words)
            exact = int(_phrase_in_tokens(text_tokens, words))
            evidence = int(not self._is_meta_paragraph(start, text))
            line_score = max(row[0] for row in inside)
            score = (evidence, frequency, coverage, line_score)
            if best is None or score > best[0]:
                best = (score, start, inside)
        if best is None:
            return None
        inside = best[2]
        body = [row for row in inside if not row[2].lstrip().startswith("#")]
        chosen = max(body or inside, key=lambda row: row[0])
        return chosen[1], chosen[2]

    def _snippet_lines(self, paths: Iterable[str], query: str) -> list[str]:
        words = self._terms(query)
        ordered = list(paths)
        matches = self._scan_matches(ordered, query, words)
        out: list[str] = []
        for path in ordered:
            found: tuple[int, str] | None = None
            rows = matches.get(path)
            if rows:
                found = self._best_paragraph_line(path, rows, words)
                if found is None:
                    found = (rows[0][1], rows[0][2])
            else:
                # Binary/metadata-only matches have no line to quote; drop them
                # instead of emitting an empty ``path:1:`` snippet.
                if Path(path).suffix.lower() not in TEXT_SUFFIXES:
                    continue
                found = self._first_text_line(path)
            if found is None:
                continue
            out.append(f"{path}:{found[0]}:{found[1]}")
        return out

    def find(self, query: str, limit: int = 10, paths: bool = False) -> list[str]:
        """Return ranked snippets, or bare paths when ``paths`` is true.

        Snippet mode fills any remaining slots with session hits. ``paths``
        stays document-only so benchmark and brief scoping are unchanged.
        """
        if not query.strip():
            raise ValueError("find: missing query")
        if not 1 <= limit <= 100:
            raise ValueError("find: invalid limit")
        found = self._find_paths(limit, query)
        if paths:
            return found
        lines = self._snippet_lines(found, query)
        # Unquotable document hits (binary/metadata-only) are omitted without a
        # session backfill when the document arm already filled its quota; this
        # avoids a full session scan to replace a hit that has no line to quote.
        if len(found) >= limit:
            return lines
        remaining = limit - len(lines)
        if remaining <= 0:
            return lines
        seen = set(found)
        try:
            hits = self.sessions(query, limit=remaining)
        except MemoryError:
            return lines
        for hit in hits:
            if hit.path in seen:
                continue
            seen.add(hit.path)
            lines.append(f"{hit.path}:{hit.line}:{hit.snippet}")
        return lines[:limit]

    # -- sessions ----------------------------------------------------------

    def _session_dirs(self) -> list[Path]:
        candidates = (self.kimi_root, self.omp_root, self.jcode_root)
        return [path for path in candidates if path.is_dir()]

    @staticmethod
    def _same_path(left: Path, right: Path) -> bool:
        if left == right:
            return True
        try:
            return left.resolve() == right.resolve()
        except (OSError, RuntimeError):
            return False

    def _scoped_session_dirs(self, allowed: list[Path] | None) -> list[Path]:
        """Narrow rg roots to the allowed workspaces when the store layout permits.

        Every narrowed result is still checked by ``_workspace_matches``; if a
        store cannot be narrowed safely it falls back to its full root.
        """
        all_dirs = self._session_dirs()
        if allowed is None:
            return all_dirs
        scoped: list[Path] = []

        try:
            omp_buckets = [path for path in self.omp_root.iterdir() if path.is_dir()]
        except OSError:
            omp_buckets = []
        for directory in allowed:
            suffix = f"-{directory.name}"
            for bucket in omp_buckets:
                if bucket.name == suffix or bucket.name.endswith(suffix):
                    scoped.append(bucket)

        kimi_map = self._kimi_map()
        kimi_found = False
        for key, root_text in kimi_map.items():
            bucket = self.kimi_root / key
            if not bucket.is_dir():
                continue
            if any(self._same_path(Path(root_text).expanduser(), directory) for directory in allowed):
                scoped.append(bucket)
                kimi_found = True
        try:
            kimi_buckets = [path for path in self.kimi_root.iterdir() if path.is_dir()]
        except OSError:
            kimi_buckets = []
        for directory in allowed:
            prefix = f"wd_{directory.name}_"
            for bucket in kimi_buckets:
                if bucket.name.startswith(prefix):
                    scoped.append(bucket)
                    kimi_found = True
        # A non-empty workspace map is authoritative: no match means no kimi
        # session for that workspace. Only fall back when the map is absent.
        if self.kimi_root.is_dir() and not kimi_found and not kimi_map:
            scoped.append(self.kimi_root)

        if self.jcode_root.is_dir():
            scoped.append(self.jcode_root)

        unique: list[Path] = []
        seen: set[str] = set()
        for path in scoped:
            key = str(path)
            if key not in seen:
                seen.add(key)
                unique.append(path)
        return unique

    def _session_records(
        self, query: str, allowed: list[Path] | None = None
    ) -> list[tuple[int, str]]:
        if not _have("rg"):
            raise MemoryError("rg not found", 4)
        dirs = self._scoped_session_dirs(allowed)
        if not dirs:
            return []
        proc = _run_capture(
            [
                "rg",
                "-c",
                "-i",
                "-F",
                "--glob",
                "*.json",
                "--glob",
                "*.jsonl",
                "--glob",
                "*.log",
                "--glob",
                "!*.bak",
                "--glob",
                "!changes.jsonl",
                "--glob",
                "!edit-stats/**",
                "--",
                query,
                *[str(path) for path in dirs],
            ],
            "rg not found",
            timeout=15,
        )
        if proc.returncode == 1:
            return []
        if proc.returncode != 0:
            raise MemoryError("rg failed", 4)
        records: list[tuple[int, str]] = []
        for line in proc.stdout.splitlines():
            if ":" not in line:
                continue
            path, count_text = line.rsplit(":", 1)
            try:
                count = int(count_text)
            except ValueError:
                continue
            records.append((count, path))
        matched = {path for _, path in records}
        return [
            (count, path)
            for count, path in records
            if not (
                path.endswith(".json")
                and path[:-5] + ".journal.jsonl" in matched
            )
        ]

    @staticmethod
    def _first_matching_line(path: str, query: str) -> tuple[int, str] | None:
        try:
            proc = subprocess.run(
                ["rg", "-n", "-i", "-m1", "--no-filename", "-F", "--", query, path],
                check=False,
                capture_output=True,
                text=True,
                errors="replace",
                env=_env(),
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode not in (0, 1):
            return None
        lines = proc.stdout.splitlines()
        if not lines or ":" not in lines[0]:
            return None
        line_no_text, line = lines[0].split(":", 1)
        try:
            return int(line_no_text), line
        except ValueError:
            return None

    @staticmethod
    def _first_string(value: Any, keys: tuple[str, ...]) -> str | None:
        if isinstance(value, dict):
            for key in keys:
                item = value.get(key)
                if isinstance(item, str):
                    return item
            children: Iterable[Any] = value.values()
        elif isinstance(value, list):
            children = value
        else:
            return None
        for child in children:
            found = Memory._first_string(child, keys)
            if found is not None:
                return found
        return None

    @classmethod
    def _json_text(cls, value: Any) -> str | None:
        text = cls._first_string(value, ("text", "content", "thinking", "summary", "message"))
        return text if text is not None else cls._first_string(value, ("title",))

    @staticmethod
    def _clean_snippet(line: str) -> str:
        raw = line.encode("utf-8", "replace")[:300].decode("utf-8", "ignore")
        return re.sub(r"[\x00-\x1f\x7f]+", " ", raw)

    def _kimi_map(self) -> dict[str, str]:
        if self._kimi_workspaces is None:
            path = self.home / ".kimi-code" / "workspaces.json"
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._kimi_workspaces = {
                    key: value["root"]
                    for key, value in data.get("workspaces", {}).items()
                    if isinstance(value, dict) and isinstance(value.get("root"), str)
                }
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                self._kimi_workspaces = {}
        return self._kimi_workspaces

    def _omp_cwd(self, path: Path) -> Path | None:
        candidates = [path]
        try:
            relative = path.relative_to(self.omp_root)
        except ValueError:
            relative = None
        if relative is not None and len(relative.parts) > 2:
            candidates.insert(
                0,
                self.omp_root / relative.parts[0] / f"{relative.parts[1]}.jsonl",
            )
        for candidate in candidates:
            try:
                with candidate.open(encoding="utf-8", errors="replace") as handle:
                    for _ in range(20):
                        line = handle.readline()
                        if not line:
                            break
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(event, dict) and event.get("type") == "session":
                            cwd = event.get("cwd")
                            if isinstance(cwd, str):
                                return Path(cwd)
            except OSError:
                continue
        return None

    def _jcode_working_dir(self, path: Path) -> Path | None:
        candidates = [path]
        if path.name.endswith(".journal.jsonl"):
            candidates.insert(
                0,
                path.with_name(path.name.replace(".journal.jsonl", ".json")),
            )
        for candidate in candidates:
            try:
                with candidate.open(encoding="utf-8", errors="replace") as handle:
                    for _ in range(20):
                        line = handle.readline()
                        if not line:
                            break
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(event, dict):
                            for field in ("working_dir", "cwd"):
                                value = event.get(field)
                                if isinstance(value, str):
                                    return Path(value)
            except OSError:
                continue
        return None

    def _workspace_for(self, path_text: str) -> tuple[Path | None, str | None]:
        path = Path(path_text)
        for root, kind in (
            (self.omp_root, "omp"),
            (self.kimi_root, "kimi"),
            (self.jcode_root, "jcode"),
        ):
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            if kind == "omp" and relative.parts:
                bucket = relative.parts[0]
                return self._omp_cwd(path), bucket
            if kind == "kimi" and relative.parts:
                key = relative.parts[0]
                root_text = self._kimi_map().get(key)
                return (Path(root_text).expanduser() if root_text else None), key
            if kind == "jcode":
                return self._jcode_working_dir(path), None
        return None, None

    @staticmethod
    def _allowed_dirs(working_dirs: Iterable[str | Path] | None) -> list[Path] | None:
        if working_dirs is None:
            return None
        return [Path(path).expanduser() for path in working_dirs]

    @staticmethod
    def _workspace_matches(workspace: Path | None, bucket: str | None, allowed: list[Path]) -> bool:
        if workspace is not None:
            for path in allowed:
                if workspace == path:
                    return True
                try:
                    if workspace.resolve() == path.resolve():
                        return True
                except (OSError, RuntimeError):
                    pass
            return False
        if bucket:
            if bucket.startswith("-"):
                for path in allowed:
                    if bucket[1:] == path.name:
                        return True
            elif bucket.startswith("wd_"):
                for path in allowed:
                    if bucket.startswith(f"wd_{path.name}_"):
                        return True
        return False

    def sessions(
        self,
        query: str,
        limit: int = 20,
        working_dirs: Iterable[str | Path] | None = None,
    ) -> list[SessionHit]:
        """Return ranked session hits, optionally restricted to workspaces."""
        if not query.strip():
            raise ValueError("sessions: missing query")
        if not 1 <= limit <= 100:
            raise ValueError("sessions: invalid limit")
        allowed = self._allowed_dirs(working_dirs)
        records = self._session_records(query, allowed)
        prose: list[SessionHit] = []
        metadata: list[SessionHit] = []
        seen: set[str] = set()
        seen_snippets: set[str] = set()
        scanned = 0
        scan_limit = max(limit * 10, 50)
        for _count, path in sorted(records, key=lambda item: (-item[0], item[1])):
            if scanned >= scan_limit:
                break
            name = Path(path).name
            is_jcode = str(path).startswith(str(self.jcode_root) + os.sep)
            key = (
                name.replace(".journal.jsonl", "").replace(".json", "")
                if name.startswith("session_") and is_jcode
                else path
            )
            if key in seen:
                continue
            workspace, bucket = self._workspace_for(path)
            if allowed is not None and not self._workspace_matches(workspace, bucket, allowed):
                continue
            seen.add(key)
            scanned += 1
            match = self._first_matching_line(path, query)
            lineno, line = match if match is not None else (1, "")
            json_candidate = len(line) <= 100_000 and line.lstrip().startswith(("{", "["))
            parsed_ok = False
            parsed: Any = None
            if path.endswith((".json", ".jsonl")) or json_candidate:
                try:
                    parsed = json.loads(line)
                    parsed_ok = True
                except (json.JSONDecodeError, TypeError):
                    if path.endswith(".json"):
                        try:
                            parsed = json.loads(
                                Path(path).read_text(encoding="utf-8", errors="replace")
                            )
                            parsed_ok = True
                        except (OSError, json.JSONDecodeError, TypeError):
                            parsed_ok = False
                if parsed_ok:
                    text = self._json_text(parsed)
                    if text is not None:
                        line = text
                    elif isinstance(parsed, dict) and isinstance(parsed.get("type"), str):
                        line = f"[jsonl] type={parsed['type']}"
                    else:
                        line = "[jsonl]"
                else:
                    line = "[jsonl]"
            snippet = self._clean_snippet(line)
            if snippet in seen_snippets:
                continue
            seen_snippets.add(snippet)
            if self._metadata_snippet(snippet):
                metadata.append(SessionHit(path, snippet, lineno))
            else:
                prose.append(SessionHit(path, snippet, lineno))
            if len(prose) >= limit:
                break
        return (prose or metadata)[:limit]

    @staticmethod
    def _metadata_snippet(snippet: str) -> bool:
        """Metadata markers and raw JSON are lower-signal than prose."""
        stripped = snippet.lstrip()
        return stripped.startswith("[jsonl]") or stripped.startswith(("{", "["))

    # -- brief, index, log, doctor ----------------------------------------

    @staticmethod
    def _truncate_brief(text: str, maximum: int) -> str:
        if len((text + "\n").encode("utf-8")) <= maximum:
            return text
        limit = maximum - 20
        used = 0
        kept: list[str] = []
        for line in text.splitlines():
            size = len((line + "\n").encode("utf-8"))
            if used + size > limit:
                break
            kept.append(line)
            used += size
        kept.append("[truncated]")
        return "\n".join(kept)

    @staticmethod
    def _under(path_text: str, dirs: list[Path]) -> bool:
        path = Path(path_text)
        for directory in dirs:
            try:
                path.relative_to(directory)
                return True
            except ValueError:
                pass
            try:
                path.resolve().relative_to(directory.resolve())
                return True
            except (OSError, RuntimeError, ValueError):
                pass
        return False

    @staticmethod
    def _session_date(path_text: str) -> str:
        path = Path(path_text)
        for part in (path.name, *[parent.name for parent in path.parents]):
            match = re.search(r"(\d{4}-\d{2}-\d{2})", part)
            if match:
                return match.group(1)
        match = re.search(r"session_(?:[A-Za-z]+_)?(\d{13})_", path.name)
        if match:
            try:
                stamp = datetime.datetime.fromtimestamp(
                    int(match.group(1)) / 1000, datetime.timezone.utc
                )
                return stamp.date().isoformat()
            except (OSError, OverflowError, ValueError):
                pass
        return "unknown"

    def brief(
        self,
        project: str,
        max_bytes: int = 6000,
        working_dirs: Iterable[str | Path] | None = None,
    ) -> str:
        """Return the brief text without a trailing newline."""
        if not re.fullmatch(r"[A-Za-z0-9._][A-Za-z0-9._-]*", project) or project in (".", ".."):
            raise ValueError("brief: invalid project")
        if not 1000 <= max_bytes <= 20000:
            raise ValueError("brief: invalid max-bytes")
        scope = self._allowed_dirs(working_dirs)
        try:
            docs_all = self.find(project, limit=50, paths=True)
        except MemoryError:
            docs_all = []
        if scope is None:
            prefix = str(self.home / project) + "/"
            docs = [path for path in docs_all if path.startswith(prefix)][:5]
            if not docs:
                docs = [
                    path
                    for path in docs_all
                    if Path(path).suffix.lower() in TEXT_SUFFIXES
                ][:5]
        else:
            docs = [path for path in docs_all if self._under(path, scope)][:5]
        try:
            sessions = [
                f"{self._session_date(hit.path)} {hit.path}"
                for hit in self.sessions(
                    project,
                    limit=3,
                    working_dirs=scope,
                )
            ]
        except MemoryError:
            sessions = []
        try:
            log_lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            log_lines = []
        recent = [line for line in log_lines if project.casefold() in line.casefold()][-3:]
        if scope is None and not recent:
            recent = log_lines[-3:]
        parts = [f"# Brief: {project}"]
        if recent:
            parts.extend(["## Recent", *recent])
        if docs:
            parts.extend(["## Docs", *docs])
        if sessions:
            parts.extend(["## Sessions", *sessions])
        return self._truncate_brief("\n".join(parts), max_bytes)

    def index(self, rebuild: bool = False) -> int:
        """Run recollindex; return its exit status."""
        if not (self.conf / "recoll.conf").is_file():
            raise MemoryError(f"missing config: {self.conf / 'recoll.conf'}", 4)
        if not _have("recollindex"):
            raise MemoryError("recollindex not found", 4)
        try:
            self.db.mkdir(parents=True, exist_ok=True)
            for path in (self.root, self.root / "index", self.db, self.conf):
                try:
                    os.chmod(path, 0o700)
                except OSError:
                    pass
        except OSError as exc:
            raise MemoryError(f"cannot create {self.db}", 5) from exc
        command = ["recollindex", "-z" if rebuild else "", "-c", str(self.conf)]
        command = [part for part in command if part]
        try:
            proc = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                errors="replace",
                env=_env(),
            )
        except OSError as exc:
            raise MemoryError("recollindex not found", 4) from exc
        if proc.returncode != 0 and proc.stderr.strip():
            print(proc.stderr.rstrip(), file=sys.stderr)
        return proc.returncode

    def log(self, text: str) -> str:
        """Append one dated line and return it."""
        if not text.strip():
            raise ValueError("log: empty text")
        text = text.replace("\r", " ").replace("\n", " ")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            os.chmod(self.root, 0o700)
        except OSError as exc:
            raise MemoryError(f"cannot create {self.root}", 5) from exc
        line = f"- {datetime.date.today().isoformat()}: {text}"
        try:
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            os.chmod(self.log_path, 0o600)
        except OSError as exc:
            raise MemoryError(f"cannot write {self.log_path}", 5) from exc
        return line

    def doctor(self) -> tuple[list[str], int]:
        """Return doctor output lines and exit status."""
        lines: list[str] = []
        failed = False

        def add(label: str, ok: bool) -> None:
            nonlocal failed
            lines.append(f"ok: {label}" if ok else f"fail: {label} — check failed")
            failed = failed or not ok

        for command in ("bash", "recollq", "recollindex", "rg", "jq", "iconv"):
            if _have(command):
                lines.append(f"ok: {command}")
            else:
                lines.append(f"fail: {command} — not found")
                failed = True

        config = self.conf / "recoll.conf"
        add("config", config.is_file())
        dbdir_text = ""
        topdirs_text = ""
        config_text = ""
        if config.is_file():
            try:
                config_text = config.read_text(encoding="utf-8", errors="replace")
            except OSError:
                config_text = ""
        if config_text:
            for line in config_text.splitlines():
                match = re.match(r"^\s*(dbdir|topdirs)\s*=\s*(.*)$", line)
                if not match:
                    continue
                if match.group(1) == "dbdir":
                    dbdir_text = match.group(2).strip()
                else:
                    topdirs_text = match.group(2).strip()
        dbdir = Path(os.path.expanduser(dbdir_text)) if dbdir_text else None
        add("index", bool(dbdir and (dbdir / "iamglass").is_file()))
        topdirs = topdirs_text.split()
        if not topdirs:
            lines.append("fail: topdirs — empty")
            failed = True
        else:
            top_ok = True
            for raw in topdirs:
                path = Path(os.path.expanduser(raw))
                if not path.is_dir():
                    lines.append(f"fail: topdir — {path} missing")
                    failed = True
                    top_ok = False
            if top_ok:
                lines.append("ok: topdirs")
        writable = (self.log_path.exists() and os.access(self.log_path, os.W_OK)) or (
            not self.log_path.exists() and os.access(self.root, os.W_OK)
        )
        add("log", writable)
        if dbdir and dbdir.is_dir():
            try:
                mode = stat.S_IMODE(dbdir.stat().st_mode)
            except OSError:
                mode = 0
            if mode & 0o777 == 0o700:
                lines.append("ok: index-mode")
            else:
                lines.append(f"fail: index-mode — {mode:o}")
                failed = True
        try:
            config_mode = stat.S_IMODE(self.conf.stat().st_mode)
        except OSError:
            config_mode = 0
        if config_mode & 0o777 == 0o700:
            lines.append("ok: config-mode")
        else:
            lines.append(f"fail: config-mode — {config_mode:o}")
            failed = True
        return lines, 1 if failed else 0


__all__ = ["VERSION", "Memory", "MemoryError", "SessionHit"]
