"""CLI tests covering all gateflow subcommands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateflow import cli
from gateflow.gates.models import CheckResult, GateReport, Zone


def _write_cli_repo(tmp_path: Path) -> Path:
    (tmp_path / "gateflow.toml").write_text(
        """[project]
name = "cli-test"
default_branch = "main"
work_dir = "docs/work"
state_dir = ".gateflow/runs"
worktree_dir = ".gateflow/worktrees"

[orchestrator]
default_author = "antigravity"
default_judge = "codex"
require_cross_vendor = true
max_gate_retries = 2
max_review_rounds = 2
human_in_the_loop_phases = ["enrich", "design"]
judge_phases = ["design", "qa_plan", "code", "qa_check"]

[architecture]
core_paths = ["src/app/core"]
forbidden_core_imports = ["fastapi"]

[zones]
core = ["src/app/core/**"]
supporting = ["src/app/supporting/**"]
generic = ["src/app/generic/**", "README.md"]

[thresholds.core]
min_coverage = 95.0
max_crap = 15.0
max_cognitive_complexity = 12
min_mutation_score = 85.0
require_human_pr_review = true

[thresholds.supporting]
min_coverage = 85.0
max_crap = 25.0
max_cognitive_complexity = 18
min_mutation_score = 70.0
require_human_pr_review = false

[thresholds.generic]
min_coverage = 70.0
max_crap = 35.0
max_cognitive_complexity = 25
min_mutation_score = 0.0
require_human_pr_review = false
""",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests" / "test_demo.py").write_text(
        "def test_demo() -> None:\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "app" / "core").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "app" / "core" / "mod.py").write_text(
        "def inc(x: int) -> int:\n    return x + 1\n",
        encoding="utf-8",
    )
    return tmp_path


def test_cli_init_status_run_approve_and_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_cli_repo(tmp_path)

    # init
    rc = cli.main(
        [
            "init",
            "feat-1",
            "--track",
            "feature",
            "--zone",
            "core",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    init_data = json.loads(capsys.readouterr().out)
    assert init_data["slug"] == "feat-1"
    assert init_data["current_phase"] == "enrich"

    # status
    rc = cli.main(["status", "feat-1", "--repo-root", str(repo), "--json"])
    assert rc == 0
    status_data = json.loads(capsys.readouterr().out)
    assert status_data["status"] == "in_progress"

    # run --step with mock runner pauses at enrich
    rc = cli.main(
        [
            "run",
            "feat-1",
            "--runner",
            "mock",
            "--judge",
            "mock",
            "--step",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    run_data = json.loads(capsys.readouterr().out)
    assert run_data["status"] == "waiting_human"
    assert run_data["current_phase"] == "enrich"

    # approve enrich
    rc = cli.main(
        [
            "approve",
            "feat-1",
            "--phase",
            "enrich",
            "--by",
            "reviewer",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    approve_data = json.loads(capsys.readouterr().out)
    assert approve_data["current_phase"] == "research"
    assert len(approve_data["approval"]["artifact_sha256"]) == 64

    # Cross-vendor violation via CLI returns exit code 1
    rc = cli.main(
        [
            "run",
            "feat-2",
            "--runner",
            "antigravity",
            "--judge",
            "agy",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 1
    err_data = json.loads(capsys.readouterr().out)
    assert "Cross-vendor policy violation" in err_data["error"]


def test_cli_zone_gate_and_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _write_cli_repo(tmp_path)

    # zone with explicit paths
    rc = cli.main(
        [
            "zone",
            "src/app/supporting/api.py",
            "src/app/core/models.py",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    zone_data = json.loads(capsys.readouterr().out)
    assert zone_data["zone"] == "core"

    # gate enrich on real artifact file
    work_dir = repo / "docs" / "work" / "s1"
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "01-enrich.md").write_text(
        "## Goal\nG\n## Constraints\nC\n## Edge Cases\nE\n## DDD Zone\ncore\n## Non-Goals\nN\n",
        encoding="utf-8",
    )
    rc = cli.main(["gate", "enrich", "--slug", "s1", "--repo-root", str(repo), "--json"])
    assert rc == 0
    gate_data = json.loads(capsys.readouterr().out)
    assert gate_data["passed"] is True

    # Stub run_code_gate inside cli module for fast metrics & gate code tests
    captured_calls: list[dict[str, object]] = []

    def _fake_code_gate(
        repo_root: Path,
        targets: list[Path],
        zone: Zone,
        config: object,
        run_mutation: bool = False,
        run_linters: bool = True,
        coverage_json: Path | None = None,
    ) -> GateReport:
        captured_calls.append(
            {
                "zone": zone,
                "run_mutation": run_mutation,
                "run_linters": run_linters,
                "targets": [str(t) for t in targets],
            }
        )
        return GateReport(
            phase="code",
            zone=zone,
            passed=True,
            checks=(CheckResult("stub_metrics", True, "ok"),),
        )

    monkeypatch.setattr(cli, "run_code_gate", _fake_code_gate)

    # metrics --no-mutate (used by Stop hook)
    rc = cli.main(
        [
            "metrics",
            "--targets",
            "src/app/core/mod.py",
            "--no-mutate",
            "--no-lint",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    metrics_data = json.loads(capsys.readouterr().out)
    assert metrics_data["passed"] is True
    assert captured_calls[-1]["run_mutation"] is False
    assert captured_calls[-1]["run_linters"] is False
    assert captured_calls[-1]["zone"] == "core"

    # gate code --mutate
    rc = cli.main(
        [
            "gate",
            "code",
            "--targets",
            "src/app/core/mod.py",
            "--mutate",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    _ = capsys.readouterr()
    assert captured_calls[-1]["run_mutation"] is True

    # judge with mock runner
    rc = cli.main(
        [
            "judge",
            "design",
            "--slug",
            "s1",
            "--judge",
            "mock",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    judge_data = json.loads(capsys.readouterr().out)
    assert judge_data["decision"] == "PASS"
    assert judge_data["judge"] == "mock"

    # ask-codex with stubbed runner
    from gateflow.orchestrator.runners import RunnerRequest, RunnerResult

    captured_reqs: list[RunnerRequest] = []

    class _StubCodex:
        vendor = "codex"

        def run(self, request: RunnerRequest) -> RunnerResult:
            captured_reqs.append(request)
            return RunnerResult(
                vendor="codex",
                output='{"decision": "PASS", "findings": []}',
                command=("codex", "exec"),
            )

    monkeypatch.setattr(cli, "build_runner", lambda *_a, **_kw: _StubCodex())
    (repo / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    (repo / "CONTEXT.md").write_text("# Glossary\n", encoding="utf-8")
    rc = cli.main(
        [
            "ask-codex",
            "Check architecture",
            "--role",
            "architecture",
            "--repo-root",
            str(repo),
            "--json",
        ]
    )
    assert rc == 0
    codex_data = json.loads(capsys.readouterr().out)
    assert codex_data["vendor"] == "codex"
    assert captured_reqs[-1].read_only is True
    assert "Check architecture" in captured_reqs[-1].prompt
