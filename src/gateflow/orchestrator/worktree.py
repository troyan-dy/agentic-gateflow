"""Git worktree helpers for isolated per-run workspaces."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from gateflow.orchestrator.state import validate_slug


class WorktreeError(RuntimeError):
    """Raised when a git worktree command fails."""


@dataclass(frozen=True)
class WorktreeInfo:
    """Metadata parsed from ``git worktree list --porcelain``."""

    path: Path
    head: str
    branch: str | None = None


def build_create_worktree_command(
    worktree_path: Path,
    branch_name: str,
    base_branch: str,
) -> list[str]:
    """Build the ``git worktree add`` command list."""
    return [
        "git",
        "worktree",
        "add",
        "-b",
        branch_name,
        str(worktree_path),
        base_branch,
    ]


def build_remove_worktree_command(
    worktree_path: Path,
    *,
    force: bool = False,
) -> list[str]:
    """Build the ``git worktree remove`` command list."""
    cmd = ["git", "worktree", "remove"]
    if force:
        cmd.append("--force")
    cmd.append(str(worktree_path))
    return cmd


def build_list_worktrees_command() -> list[str]:
    """Build the ``git worktree list --porcelain`` command list."""
    return ["git", "worktree", "list", "--porcelain"]


def parse_worktree_list_porcelain(output: str) -> list[WorktreeInfo]:
    """Parse ``git worktree list --porcelain`` output into ``WorktreeInfo`` items."""
    entries: list[WorktreeInfo] = []
    current_path: Path | None = None
    current_head = ""
    current_branch: str | None = None

    def _flush() -> None:
        nonlocal current_path, current_head, current_branch
        if current_path is not None:
            entries.append(
                WorktreeInfo(path=current_path, head=current_head, branch=current_branch)
            )
        current_path = None
        current_head = ""
        current_branch = None

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            _flush()
            continue
        if line.startswith("worktree "):
            _flush()
            current_path = Path(line.removeprefix("worktree ").strip())
        elif line.startswith("HEAD "):
            current_head = line.removeprefix("HEAD ").strip()
        elif line.startswith("branch "):
            ref = line.removeprefix("branch ").strip()
            current_branch = ref.removeprefix("refs/heads/")
        elif line == "detached":
            current_branch = None

    _flush()
    return entries


def _run_git(repo_root: Path, command: list[str]) -> str:
    """Execute a git command in ``repo_root`` with UTF-8 output decoding."""
    completed = subprocess.run(
        command,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or "unknown git error"
        cmd_str = " ".join(command)
        raise WorktreeError(f"Command {cmd_str} failed ({completed.returncode}): {detail}")
    return completed.stdout


def create_worktree(
    repo_root: Path,
    worktree_dir: Path,
    slug: str,
    base_branch: str = "main",
    branch_name: str | None = None,
) -> Path:
    """Create an isolated git worktree under ``worktree_dir / slug`` on a new branch."""
    cleaned_slug = validate_slug(slug)
    resolved_dir = worktree_dir if worktree_dir.is_absolute() else repo_root / worktree_dir
    resolved_dir.mkdir(parents=True, exist_ok=True)
    target_path = resolved_dir / cleaned_slug
    target_branch = branch_name or f"gateflow/{cleaned_slug}"

    cmd = build_create_worktree_command(target_path, target_branch, base_branch)
    _run_git(repo_root, cmd)
    return target_path


def remove_worktree(
    repo_root: Path,
    worktree_path: Path,
    *,
    force: bool = False,
) -> None:
    """Remove an existing git worktree."""
    cmd = build_remove_worktree_command(worktree_path, force=force)
    _run_git(repo_root, cmd)


def list_worktrees(repo_root: Path) -> list[WorktreeInfo]:
    """List all git worktrees registered in ``repo_root``."""
    cmd = build_list_worktrees_command()
    stdout = _run_git(repo_root, cmd)
    return parse_worktree_list_porcelain(stdout)
