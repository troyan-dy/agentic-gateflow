"""Claude Code PreToolUse and Stop hooks for agentic-gateflow enforcement."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

NO_VERIFY_PATTERN = re.compile(r"(?:^|\s)--no-verify(?:\s|=|$)")
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit"})
TERMINAL_STATUSES = frozenset({"completed", "failed"})
BLOCK_EXIT_CODE = 2


def _normalize_rel_path(raw_path: str, repo_root: Path) -> str:
    """Normalize a file path to POSIX style, relative to repo_root when possible."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(repo_root.resolve())
            return rel.as_posix()
        except ValueError:
            return candidate.as_posix()
    normalized = raw_path.replace("\\", "/").lstrip("./")
    return normalized


def _is_core_path(raw_path: str, repo_root: Path) -> bool:
    """Return True if raw_path points inside src/app/core/."""
    rel = _normalize_rel_path(raw_path, repo_root)
    return rel == "src/app/core" or rel.startswith("src/app/core/") or "/src/app/core/" in rel


def _extract_target_paths(tool_input: dict[str, Any]) -> list[str]:
    """Extract target file paths from Claude Edit/Write/MultiEdit tool_input."""
    paths: list[str] = []
    for key in ("file_path", "path"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            paths.append(val)
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        for entry in edits:
            if isinstance(entry, dict):
                val = entry.get("file_path") or entry.get("path")
                if isinstance(val, str) and val:
                    paths.append(val)
    return paths


def _find_unapproved_active_feature_runs(repo_root: Path) -> list[str]:
    """Return slugs of active feature runs that lack an approved design record."""
    runs_dir = repo_root / ".gateflow" / "runs"
    if not runs_dir.is_dir():
        return []

    unapproved: list[str] = []
    for run_file in sorted(runs_dir.glob("*.json")):
        try:
            data = json.loads(run_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("track") != "feature":
            continue
        if data.get("status") in TERMINAL_STATUSES:
            continue
        approvals = data.get("approvals")
        has_design = isinstance(approvals, dict) and isinstance(approvals.get("design"), dict)
        if not has_design:
            slug = str(data.get("slug") or run_file.stem)
            unapproved.append(slug)
    return unapproved


def handle_pre_tool_use(payload: dict[str, Any], repo_root: Path) -> int:
    """Enforce PreToolUse rules: block --no-verify and unapproved core edits."""
    tool_name = str(payload.get("tool_name", ""))
    raw_input = payload.get("tool_input")
    tool_input: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}

    command = tool_input.get("command")
    if isinstance(command, str) and NO_VERIFY_PATTERN.search(command):
        print(
            "Blocked by gateflow hook: '--no-verify' is forbidden (AGENTS.md).",
            file=sys.stderr,
        )
        return BLOCK_EXIT_CODE

    if tool_name in EDIT_TOOLS or any(k in tool_input for k in ("file_path", "path", "edits")):
        targets = _extract_target_paths(tool_input)
        if any(_is_core_path(path, repo_root) for path in targets):
            unapproved = _find_unapproved_active_feature_runs(repo_root)
            if unapproved:
                slugs = ", ".join(unapproved)
                print(
                    f"Blocked by gateflow hook: cannot edit src/app/core/ while active feature "
                    f"run(s) [{slugs}] lack an approved design record.",
                    file=sys.stderr,
                )
                return BLOCK_EXIT_CODE

    return 0


def _changed_python_files(repo_root: Path) -> list[str]:
    """Return relative POSIX paths of changed or untracked Python files."""
    git_exe = shutil.which("git")
    if git_exe is None:
        return []
    proc = subprocess.run(  # noqa: S603
        [git_exe, "status", "--porcelain"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        return []

    changed: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        raw_path = line[3:].strip()
        if " -> " in raw_path:
            raw_path = raw_path.split(" -> ", 1)[1].strip()
        raw_path = raw_path.strip('"').replace("\\", "/")
        if raw_path.endswith(".py") and (repo_root / raw_path).exists():
            changed.append(raw_path)
    return changed


def handle_stop(repo_root: Path) -> int:
    """Run gateflow metrics --no-mutate on changed Python files if any changed."""
    changed_py = _changed_python_files(repo_root)
    if not changed_py:
        return 0

    uv_exe = shutil.which("uv")
    if uv_exe is None:
        print("gateflow Stop hook: 'uv' executable not found on PATH.", file=sys.stderr)
        return 1

    cmd = [uv_exe, "run", "gateflow", "metrics", "--no-mutate", "--targets", *changed_py]
    proc = subprocess.run(  # noqa: S603
        cmd,
        cwd=repo_root,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return proc.returncode


def _read_stdin_payload() -> dict[str, Any]:
    """Read optional JSON payload from stdin."""
    if sys.stdin.isatty():
        return {}
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def main(argv: list[str] | None = None) -> int:
    """Entry point for Claude Code PreToolUse and Stop hooks."""
    args = list(sys.argv[1:] if argv is None else argv)
    repo_root = Path.cwd()
    payload = _read_stdin_payload()

    mode = args[0] if args else str(payload.get("hook_event_name", "")).lower()
    if mode in ("pre-tool-use", "pretooluse"):
        return handle_pre_tool_use(payload, repo_root)
    if mode == "stop":
        return handle_stop(repo_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
