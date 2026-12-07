"""Integration and unit tests for the phase-based SDLC Orchestrator engine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateflow.gates.models import CheckResult, GateflowConfig, GateReport, Zone, ZoneThresholds
from gateflow.orchestrator.engine import Orchestrator
from gateflow.orchestrator.policy import CrossVendorPolicyError
from gateflow.orchestrator.runners import MockRunner, RunnerRequest
from gateflow.orchestrator.state import Phase, RunState, RunStatus, Track


def _write_gateflow_toml(repo_root: Path) -> None:
    toml_content = """[project]
name = "test-repo"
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
generic = ["src/app/generic/**"]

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
"""
    (repo_root / "gateflow.toml").write_text(toml_content, encoding="utf-8")


def _setup_repo(tmp_path: Path) -> Path:
    _write_gateflow_toml(tmp_path)
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests" / "test_sample.py").write_text(
        "def test_ok() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "app" / "core").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "app" / "core" / "sample.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    return tmp_path


def _passing_code_gate(
    repo_root: Path,
    targets: object,
    zone: Zone,
    config: GateflowConfig,
    run_mutation: bool,
    run_linters: bool,
    coverage_json: Path | None,
) -> GateReport:
    return GateReport(
        phase="code",
        zone=zone,
        passed=True,
        checks=(CheckResult("code_ok", True, "All code metrics passed"),),
    )


def test_feature_lifecycle_pause_approve_and_clean_context(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    author = MockRunner(vendor="mock")
    judge = MockRunner(vendor="mock")
    orch = Orchestrator(
        repo,
        author_runner=author,
        judge_runner=judge,
        code_gate_fn=_passing_code_gate,
    )

    state = orch.init_run("refund-flow", track=Track.FEATURE, zone="core")
    assert state.current_phase == Phase.ENRICH
    assert state.status == RunStatus.IN_PROGRESS

    # Runs ENRICH and pauses at human gate
    paused_enrich = orch.run_until_pause("refund-flow")
    assert paused_enrich.status == RunStatus.WAITING_HUMAN
    assert paused_enrich.current_phase == Phase.ENRICH

    approval1 = orch.approve_phase("refund-flow", Phase.ENRICH, approved_by="dmitry")
    assert len(approval1.artifact_sha256) == 64

    # Runs RESEARCH -> DESIGN and pauses at DESIGN human gate
    paused_design = orch.run_until_pause("refund-flow")
    assert paused_design.status == RunStatus.WAITING_HUMAN
    assert paused_design.current_phase == Phase.DESIGN

    approval2 = orch.approve_phase("refund-flow", Phase.DESIGN, approved_by="dmitry")
    assert len(approval2.artifact_sha256) == 64

    # Runs QA_PLAN -> PLAN -> CODE -> QA_CHECK -> VERIFY -> PR_REVIEW -> DONE
    final_state = orch.run_until_pause("refund-flow")
    assert final_state.status == RunStatus.COMPLETED
    assert final_state.current_phase == Phase.DONE

    # Clean context & read-only judge verification
    assert all(req.read_only is False and req.role == "author" for req in author.requests)
    assert all(req.read_only is True and req.role == "judge" for req in judge.requests)
    assert [req.phase for req in judge.requests] == [
        Phase.DESIGN,
        Phase.QA_PLAN,
        Phase.CODE,
        Phase.QA_CHECK,
    ]
    # Ensure a later phase prompt does not carry earlier phase output blobs
    code_reqs = [req for req in author.requests if req.phase == Phase.CODE]
    assert len(code_reqs) == 1
    assert "Gateflow Phase: code" in code_reqs[0].prompt
    assert "Gateflow Phase: research" not in code_reqs[0].prompt


def test_design_tamper_detected_and_escalated(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    orch = Orchestrator(
        repo,
        author_runner=MockRunner(),
        judge_runner=MockRunner(),
        code_gate_fn=_passing_code_gate,
    )
    orch.init_run("tamper-case", track=Track.FEATURE, zone="core")
    orch.run_until_pause("tamper-case")  # pauses at ENRICH
    orch.approve_phase("tamper-case", Phase.ENRICH, "alice")
    orch.run_until_pause("tamper-case")  # pauses at DESIGN
    orch.approve_phase("tamper-case", Phase.DESIGN, "alice")

    # Tamper with 03-design.md before QA_PLAN runs
    design_file = repo / "docs" / "work" / "tamper-case" / "03-design.md"
    original = design_file.read_text(encoding="utf-8")
    design_file.write_text(original + "\n<!-- tampered -->\n", encoding="utf-8")

    halted = orch.step("tamper-case")
    assert halted.status == RunStatus.ESCALATED
    assert halted.current_phase == Phase.QA_PLAN
    assert halted.escalation_reason is not None
    assert "SHA-256 mismatch" in halted.escalation_reason


def test_deterministic_gate_retry_recovers_on_fix(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)

    def _bad_enrich(req: RunnerRequest) -> str:
        req.work_dir.mkdir(parents=True, exist_ok=True)
        (req.work_dir / "01-enrich.md").write_text("# Broken\nmissing headings\n", encoding="utf-8")
        return "wrote bad enrich"

    def _good_enrich(req: RunnerRequest) -> str:
        (req.work_dir / "01-enrich.md").write_text(
            "## Goal\nFix\n## Constraints\nNone\n## Edge Cases\nAll\n"
            "## DDD Zone\ncore\n## Non-Goals\nNone\n",
            encoding="utf-8",
        )
        return "wrote good enrich"

    author = MockRunner(
        scripted_outputs={
            (Phase.ENRICH, "author"): [_bad_enrich, _good_enrich],
        }
    )
    orch = Orchestrator(repo, author_runner=author, judge_runner=MockRunner())
    orch.init_run("retry-ok", track=Track.FEATURE, zone="core")

    state = orch.step("retry-ok")
    assert state.status == RunStatus.WAITING_HUMAN
    assert state.current_phase == Phase.ENRICH
    assert len(author.requests) == 2
    assert "Fix Feedback" in author.requests[1].prompt
    assert state.history[0].gate_passed is False
    assert state.history[1].gate_passed is True


def test_deterministic_gate_exhaustion_fails_run(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)

    def _always_bad(req: RunnerRequest) -> str:
        req.work_dir.mkdir(parents=True, exist_ok=True)
        (req.work_dir / "01-enrich.md").write_text("# Broken\n", encoding="utf-8")
        return "still broken"

    author = MockRunner(scripted_outputs={(Phase.ENRICH, "author"): [_always_bad]})
    orch = Orchestrator(repo, author_runner=author, judge_runner=MockRunner())
    orch.init_run("retry-fail", track=Track.FEATURE, zone="core")

    state = orch.step("retry-fail")
    assert state.status == RunStatus.FAILED
    assert state.escalation_reason is not None
    # max_gate_retries = 2 -> 1 initial + 2 retries = 3 attempts
    assert len(author.requests) == 3


def test_cross_vendor_policy_enforced_by_orchestrator(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    same_agy_author = MockRunner(vendor="antigravity")
    same_agy_judge = MockRunner(vendor="antigravity")

    with pytest.raises(CrossVendorPolicyError):
        Orchestrator(repo, author_runner=same_agy_author, judge_runner=same_agy_judge)


def test_judge_fix_required_loop_succeeds_and_exhausts(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    judge_pass_after_fix = MockRunner(
        scripted_outputs={
            (Phase.DESIGN, "judge"): [
                json.dumps(
                    {
                        "decision": "FIX_REQUIRED",
                        "findings": ["Document refund window edge case"],
                    }
                ),
                json.dumps({"decision": "PASS", "findings": []}),
            ]
        }
    )
    author = MockRunner()
    orch = Orchestrator(
        repo,
        author_runner=author,
        judge_runner=judge_pass_after_fix,
        code_gate_fn=_passing_code_gate,
    )
    orch.init_run("judge-loop", track=Track.FEATURE, zone="core")
    orch.run_until_pause("judge-loop")
    orch.approve_phase("judge-loop", Phase.ENRICH, "alice")
    orch.step("judge-loop")  # RESEARCH
    state = orch.step("judge-loop")  # DESIGN with FIX_REQUIRED -> fix -> PASS -> WAITING_HUMAN

    assert state.status == RunStatus.WAITING_HUMAN
    assert state.current_phase == Phase.DESIGN
    design_authors = [r for r in author.requests if r.phase == Phase.DESIGN]
    assert len(design_authors) == 2
    assert "Document refund window edge case" in design_authors[1].prompt

    # Exhausting max_review_rounds (2) escalates
    always_fix = MockRunner(
        scripted_outputs={
            (Phase.DESIGN, "judge"): [
                json.dumps({"decision": "FIX_REQUIRED", "findings": ["still incomplete"]}),
            ]
        }
    )
    orch2 = Orchestrator(repo, author_runner=MockRunner(), judge_runner=always_fix)
    orch2.init_run("judge-exhaust", track=Track.FEATURE, zone="core")
    orch2.run_until_pause("judge-exhaust")
    orch2.approve_phase("judge-exhaust", Phase.ENRICH, "alice")
    orch2.step("judge-exhaust")  # RESEARCH
    escalated = orch2.step("judge-exhaust")
    assert escalated.status == RunStatus.ESCALATED
    assert escalated.escalation_reason is not None
    assert "2 review rounds" in escalated.escalation_reason


def test_architecture_escalation_halts_immediately(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    judge = MockRunner(
        scripted_outputs={
            (Phase.DESIGN, "judge"): [
                json.dumps(
                    {
                        "decision": "ARCHITECTURE_ESCALATION",
                        "findings": ["Proposes importing FastAPI inside src/app/core"],
                    }
                )
            ]
        }
    )
    author = MockRunner()
    orch = Orchestrator(repo, author_runner=author, judge_runner=judge)
    orch.init_run("arch-halt", track=Track.FEATURE, zone="core")
    orch.run_until_pause("arch-halt")
    orch.approve_phase("arch-halt", Phase.ENRICH, "alice")
    orch.step("arch-halt")  # RESEARCH
    halted = orch.step("arch-halt")  # DESIGN -> immediate ARCHITECTURE_ESCALATION

    assert halted.status == RunStatus.ESCALATED
    assert halted.escalation_reason is not None
    assert "FastAPI inside src/app/core" in halted.escalation_reason
    # Must NOT retry author after ARCHITECTURE_ESCALATION
    assert len([r for r in author.requests if r.phase == Phase.DESIGN]) == 1


def test_bugfix_track_skips_design_and_completes(tmp_path: Path) -> None:
    repo = _setup_repo(tmp_path)
    author = MockRunner()
    judge = MockRunner()
    orch = Orchestrator(
        repo,
        author_runner=author,
        judge_runner=judge,
        code_gate_fn=_passing_code_gate,
    )
    orch.init_run("hotfix-1", track=Track.BUGFIX, zone="supporting")

    paused = orch.run_until_pause("hotfix-1")
    assert paused.status == RunStatus.WAITING_HUMAN
    assert paused.current_phase == Phase.ENRICH

    orch.approve_phase("hotfix-1", Phase.ENRICH, "bob")
    done = orch.run_until_pause("hotfix-1")
    assert done.status == RunStatus.COMPLETED
    assert done.current_phase == Phase.DONE
    assert [req.phase for req in author.requests] == [
        Phase.ENRICH,
        Phase.CODE,
        Phase.QA_CHECK,
        Phase.VERIFY,
        Phase.PR_REVIEW,
    ]
    assert isinstance(RunState.load(orch.state_dir, "hotfix-1"), RunState)
    assert isinstance(ZoneThresholds(85.0, 25.0, 18, 70.0, False), ZoneThresholds)
