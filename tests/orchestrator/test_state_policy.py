"""Unit tests for orchestrator state persistence and policy rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateflow.gates.models import GateflowConfig, Zone, ZoneThresholds
from gateflow.orchestrator.policy import (
    BUGFIX_PHASES,
    FEATURE_PHASES,
    CrossVendorPolicyError,
    is_human_gate,
    next_phase,
    phases_for_track,
    requires_judge,
    validate_cross_vendor,
)
from gateflow.orchestrator.state import (
    ApprovalRecord,
    JudgeDecision,
    Phase,
    PhaseAttempt,
    RunState,
    RunStatus,
    Track,
    validate_slug,
)


def _sample_config(
    *,
    require_cross_vendor: bool = True,
    human_phases: tuple[str, ...] = ("enrich", "design"),
    judge_phases: tuple[str, ...] = ("design", "qa_plan", "code", "qa_check"),
) -> GateflowConfig:
    thresholds = {
        zone: ZoneThresholds(95.0, 15.0, 12, 85.0, True)
        for zone in ("core", "supporting", "generic")
    }
    zones: dict[Zone, tuple[str, ...]] = {
        "core": ("src/app/core/**",),
        "supporting": ("src/app/supporting/**",),
        "generic": ("src/app/generic/**",),
    }
    return GateflowConfig(
        project_name="test-proj",
        default_branch="main",
        work_dir="docs/work",
        state_dir=".gateflow/runs",
        worktree_dir=".gateflow/worktrees",
        default_author="antigravity",
        default_judge="codex",
        require_cross_vendor=require_cross_vendor,
        max_gate_retries=3,
        max_review_rounds=2,
        human_in_the_loop_phases=human_phases,
        judge_phases=judge_phases,
        core_paths=("src/app/core",),
        forbidden_core_imports=("fastapi",),
        zones=zones,
        thresholds=thresholds,  # type: ignore[arg-type]
    )


def test_validate_slug_rejects_traversal() -> None:
    assert validate_slug("refund-policy") == "refund-policy"
    for bad in ("", "  ", ".", "..", "../escape", "a/b", r"a\b"):
        with pytest.raises(ValueError):
            validate_slug(bad)


def test_run_state_atomic_save_and_load_roundtrip(tmp_path: Path) -> None:
    state_dir = tmp_path / ".gateflow" / "runs"
    state = RunState(
        slug="order-refund",
        track=Track.FEATURE,
        zone="core",
        current_phase=Phase.DESIGN,
        status=RunStatus.WAITING_HUMAN,
        approvals={
            "enrich": ApprovalRecord(
                phase=Phase.ENRICH,
                artifact_path="docs/work/order-refund/01-enrich.md",
                artifact_sha256="abc123",
                approved_by="alice",
            )
        },
        history=[
            PhaseAttempt(
                phase=Phase.ENRICH,
                attempt=1,
                gate_passed=True,
                gate_summary="ok",
                judge_decision=JudgeDecision.PASS,
                findings=[],
                author_vendor="antigravity",
                judge_vendor="codex",
            )
        ],
    )
    saved_path = state.save(state_dir)
    assert saved_path == state_dir / "order-refund.json"
    assert saved_path.is_file()
    # Ensure no leftover .tmp files remain after atomic rename
    assert [p.name for p in state_dir.iterdir()] == ["order-refund.json"]

    loaded = RunState.load(state_dir, "order-refund")
    assert loaded.slug == "order-refund"
    assert loaded.track == Track.FEATURE
    assert loaded.zone == "core"
    assert loaded.current_phase == Phase.DESIGN
    assert loaded.status == RunStatus.WAITING_HUMAN
    assert loaded.approvals["enrich"].approved_by == "alice"
    assert loaded.history[0].judge_decision == JudgeDecision.PASS

    raw_json = json.loads(saved_path.read_text(encoding="utf-8"))
    assert raw_json["slug"] == "order-refund"


def test_run_state_load_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        RunState.load(tmp_path, "does-not-exist")


def test_cross_vendor_policy_enforcement() -> None:
    validate_cross_vendor("antigravity", "codex", require_cross_vendor=True)
    validate_cross_vendor("mock", "mock", require_cross_vendor=True)
    validate_cross_vendor("antigravity", "antigravity", require_cross_vendor=False)

    with pytest.raises(CrossVendorPolicyError):
        validate_cross_vendor("antigravity", "antigravity", require_cross_vendor=True)
    with pytest.raises(CrossVendorPolicyError):
        validate_cross_vendor("Codex", "codex", require_cross_vendor=True)
    with pytest.raises(CrossVendorPolicyError):
        validate_cross_vendor("", "codex", require_cross_vendor=True)


def test_track_phases_and_gate_predicates() -> None:
    assert phases_for_track(Track.FEATURE) == FEATURE_PHASES
    assert phases_for_track(Track.BUGFIX) == BUGFIX_PHASES
    assert next_phase(Track.FEATURE, Phase.ENRICH) == Phase.RESEARCH
    assert next_phase(Track.BUGFIX, Phase.ENRICH) == Phase.CODE
    assert next_phase(Track.FEATURE, Phase.DONE) == Phase.DONE

    with pytest.raises(ValueError):
        next_phase(Track.BUGFIX, Phase.DESIGN)

    cfg = _sample_config()
    assert is_human_gate(Phase.ENRICH, cfg) is True
    assert is_human_gate(Phase.DESIGN, cfg) is True
    assert is_human_gate(Phase.CODE, cfg) is False
    assert requires_judge(Phase.DESIGN, cfg) is True
    assert requires_judge(Phase.CODE, cfg) is True
    assert requires_judge(Phase.ENRICH, cfg) is False
