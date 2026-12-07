"""Antigravity PreToolUse and Stop hooks for agentic-gateflow enforcement."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

NO_VERIFY_PATTERN = re.compile(r"(?:^|\s)--no-verify(?:\s|=|$)")
EDIT_TOOLS = frozenset(
    {
        "edit_file",
        "write_file",
        "replace_file_content",
        "multi_replace_file_content",
        "Edit",
        "Write",
        "MultiEdit",
    }
)
TERMINAL_STATUSES = frozenset({"completed", "failed"})


def _normalize_rel_path(raw_path: str, repo_root: Path) -> str:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(repo_root.resolve())
            return rel.as_posix()
        except ValueError:
            return candidate.as_posix()
    return raw_path.replace("\\", "/").lstrip("./")


def _is_core_path(raw_path: str, repo_root: Path) -> bool:
    rel = _normalize_rel_path(raw_path, repo_root)
    return rel == "src/app/core" or rel.startswith("src/app/core/") or "/src/app/core/" in rel


def _extract_target_paths(tool_args: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for key in ("Path", "TargetFile", "file_path", "path"):
        val = tool_args.get(key)
        if isinstance(val, str) and val:
            paths.append(val)
    edits = tool_args.get("edits")
    if isinstance(edits, list):
        for entry in edits:
            if isinstance(entry, dict):
                val = entry.get("file_path") or entry.get("path") or entry.get("Path")
                if isinstance(val, str) and val:
                    paths.append(val)
    return paths


def _find_unapproved_active_feature_runs(repo_root: Path) -> list[str]:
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


def resolve_repo_root(payload: dict[str, Any]) -> Path:
    """Resolve repository root from Antigravity hook payload or fallback to cwd."""
    cwd_val = payload.get("cwd")
    if isinstance(cwd_val, str) and cwd_val:
        candidate = Path(cwd_val).resolve()
        if (candidate / "gateflow.toml").is_file():
            return candidate
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list):
        for raw in ws_paths:
            if isinstance(raw, str) and raw:
                candidate = Path(raw).resolve()
                if (candidate / "gateflow.toml").is_file():
                    return candidate
    cwd = Path.cwd().resolve()
    if cwd.name == ".agents" and (cwd.parent / "gateflow.toml").is_file():
        return cwd.parent
    return cwd


def handle_pre_tool_use(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    """Evaluate PreToolUse hook payload and return Antigravity JSON decision."""
    tool_call_raw = payload.get("toolCall")
    tool_call: dict[str, Any] = tool_call_raw if isinstance(tool_call_raw, dict) else {}
    tool_name = str(tool_call.get("name") or payload.get("tool_name") or "")
    raw_args = tool_call.get("args") or payload.get("tool_input")
    tool_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}

    command = tool_args.get("CommandLine") or tool_args.get("command")
    if isinstance(command, str) and NO_VERIFY_PATTERN.search(command):
        return {
            "decision": "deny",
            "reason": "Blocked by gateflow hook: '--no-verify' is forbidden (AGENTS.md).",
        }

    has_path_arg = any(k in tool_args for k in ("Path", "TargetFile", "file_path", "path", "edits"))
    if tool_name in EDIT_TOOLS or has_path_arg:
        targets = _extract_target_paths(tool_args)
        if any(_is_core_path(path, repo_root) for path in targets):
            unapproved = _find_unapproved_active_feature_runs(repo_root)
            if unapproved:
                slugs = ", ".join(unapproved)
                return {
                    "decision": "deny",
                    "reason": (
                        "Blocked by gateflow hook: cannot edit src/app/core/ while active "
                        f"feature run(s) [{slugs}] lack an approved design record."
                    ),
                }

    return {"decision": "allow"}


def _changed_python_files(repo_root: Path) -> list[str]:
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


def handle_stop(payload: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    """Evaluate Stop hook payload and return Antigravity continuation JSON if metrics fail."""
    if payload.get("continuationActive") is True:
        return {}
    term_reason = payload.get("terminationReason")
    if isinstance(term_reason, str) and term_reason and term_reason != "NO_TOOL_CALL":
        return {}

    changed_py = _changed_python_files(repo_root)
    if not changed_py:
        return {}

    uv_exe = shutil.which("uv")
    if uv_exe is None:
        return {}

    cmd = [uv_exe, "run", "gateflow", "metrics", "--no-mutate", "--targets", *changed_py]
    proc = subprocess.run(  # noqa: S603
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        snippet = combined[-800:] if len(combined) > 800 else combined
        return {
            "decision": "continue",
            "reason": (
                "Gateflow metrics gate failed on changed Python files. "
                f"Fix the issues before completing:\n{snippet}"
            ),
        }
    return {}


def _read_stdin_payload() -> dict[str, Any]:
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
    """Entry point for Antigravity hooks.json PreToolUse and Stop handlers."""
    args = list(sys.argv[1:] if argv is None else argv)
    payload = _read_stdin_payload()
    repo_root = resolve_repo_root(payload)

    mode = args[0].lower() if args else str(payload.get("hookEventName", "")).lower()
    if mode in ("pre-tool-use", "pretooluse"):
        response = handle_pre_tool_use(payload, repo_root)
    elif mode == "stop":
        response = handle_stop(payload, repo_root)
    else:
        response = {}

    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
