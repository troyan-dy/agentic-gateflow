"""Tests for configuration loading, DDD zone classification, and git change detection."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from gateflow.gates.models import GateflowConfig, Zone, ZoneThresholds
from gateflow.gates.zones import changed_files, classify_paths, load_config


def _sample_config() -> GateflowConfig:
    thresholds = ZoneThresholds(
        min_coverage=95.0,
        max_crap=15.0,
        max_cognitive_complexity=12,
        min_mutation_score=85.0,
        require_human_pr_review=True,
    )
    return GateflowConfig(
        project_name="test-proj",
        default_branch="main",
        work_dir="docs/work",
        state_dir=".gateflow/runs",
        worktree_dir=".gateflow/worktrees",
        default_author="antigravity",
        default_judge="codex",
        require_cross_vendor=True,
        max_gate_retries=3,
        max_review_rounds=2,
        human_in_the_loop_phases=("enrich", "design"),
        judge_phases=("design", "qa_plan", "code", "qa_check"),
        core_paths=("src/app/core",),
        forbidden_core_imports=("fastapi", "pydantic", "app.supporting"),
        zones={
            "core": ("src/app/core/**", "docs/adr/**"),
            "supporting": ("src/app/supporting/**", "src/gateflow/**"),
            "generic": ("src/app/generic/**", "README.md"),
        },
        thresholds={"core": thresholds, "supporting": thresholds, "generic": thresholds},
    )


def _git(repo: Path, *args: str) -> None:
    git_exe = shutil.which("git") or "git"
    subprocess.run(
        [git_exe, *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_load_config_reads_repo_gateflow_toml() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    cfg = load_config(repo_root)
    assert cfg.project_name == "agentic-gateflow"
    assert cfg.default_author == "antigravity"
    assert cfg.default_judge == "codex"
    assert cfg.antigravity_model.executable == "agy"
    assert cfg.codex_model.model == "gpt-6.2-sol"
    assert cfg.default_branch == "main"
    assert cfg.require_cross_vendor is True
    assert "fastapi" in cfg.forbidden_core_imports
    assert cfg.thresholds["core"].min_coverage == 95.0
    assert cfg.thresholds["supporting"].max_cognitive_complexity == 18
    assert cfg.thresholds["generic"].require_human_pr_review is False


def test_load_config_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path)


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        ([], "generic"),
        (["README.md"], "generic"),
        (["unmatched/file.txt"], "generic"),
        (["src/app/generic/health.py", "src/app/supporting/api.py"], "supporting"),
        (["src\\app\\supporting\\api.py", "src\\app\\core\\nested\\models.py"], "core"),
        (["./docs/adr/0001-pure-core.md", "README.md"], "core"),
        (["src/app/core"], "core"),
        (["src/app/supporting"], "supporting"),
    ],
)
def test_classify_paths_priority_and_windows_normalization(
    paths: list[str], expected: Zone
) -> None:
    cfg = _sample_config()
    assert classify_paths(paths, cfg) == expected


def test_changed_files_handles_repo_without_commits(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    (tmp_path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("ignore", encoding="utf-8")
    (tmp_path / "src" / "app" / "core").mkdir(parents=True)
    (tmp_path / "src" / "app" / "core" / "models.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# hi\n", encoding="utf-8")
    _git(tmp_path, "add", "README.md")

    files = changed_files(tmp_path)
    assert "README.md" in files
    assert "src/app/core/models.py" in files
    assert "ignored.txt" not in files


def test_changed_files_against_base_branch_and_working_tree(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    (tmp_path / "README.md").write_text("init\n", encoding="utf-8")
    _git(tmp_path, "add", "README.md")
    _git(tmp_path, "commit", "-m", "initial")

    _git(tmp_path, "checkout", "-b", "feat/refund")
    (tmp_path / "src" / "app" / "core").mkdir(parents=True)
    (tmp_path / "src" / "app" / "core" / "policy.py").write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "src/app/core/policy.py")
    _git(tmp_path, "commit", "-m", "add policy")

    (tmp_path / "notes.txt").write_text("untracked\n", encoding="utf-8")

    files = changed_files(tmp_path, base="main")
    assert files == ["notes.txt", "src/app/core/policy.py"]
