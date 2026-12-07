"""Orchestrator policy rules: track phase sequences, gates, and cross-vendor enforcement."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from gateflow.orchestrator.state import Phase, Track


class CrossVendorPolicyError(RuntimeError):
    """Raised when author and judge vendors violate the cross-vendor policy."""


class PolicyConfig(Protocol):
    """Subset of configuration fields needed by orchestrator policy helpers."""

    @property
    def human_in_the_loop_phases(self) -> Sequence[str]: ...

    @property
    def judge_phases(self) -> Sequence[str]: ...


FEATURE_PHASES: tuple[Phase, ...] = (
    Phase.ENRICH,
    Phase.RESEARCH,
    Phase.DESIGN,
    Phase.QA_PLAN,
    Phase.PLAN,
    Phase.CODE,
    Phase.QA_CHECK,
    Phase.VERIFY,
    Phase.PR_REVIEW,
    Phase.DONE,
)

BUGFIX_PHASES: tuple[Phase, ...] = (
    Phase.ENRICH,
    Phase.CODE,
    Phase.QA_CHECK,
    Phase.VERIFY,
    Phase.PR_REVIEW,
    Phase.DONE,
)


def validate_cross_vendor(
    author_vendor: str,
    judge_vendor: str,
    require_cross_vendor: bool,
) -> None:
    """Enforce that author and judge come from distinct vendors when required.

    The ``"mock"`` vendor is explicitly exempted so deterministic tests and dry runs
    can run with ``MockRunner`` on both sides.
    """
    author = author_vendor.strip().lower()
    judge = judge_vendor.strip().lower()
    if not author or not judge:
        raise CrossVendorPolicyError(
            "Both author_vendor and judge_vendor must be non-empty strings."
        )
    if require_cross_vendor and author == judge and author != "mock":
        raise CrossVendorPolicyError(
            f"Cross-vendor policy violation: author and judge cannot both use '{author}' "
            "when require_cross_vendor=True."
        )


def phases_for_track(track: Track) -> tuple[Phase, ...]:
    """Return the ordered tuple of phases for the given workflow track."""
    if track == Track.FEATURE:
        return FEATURE_PHASES
    if track == Track.BUGFIX:
        return BUGFIX_PHASES
    raise ValueError(f"Unsupported track: {track!r}")


def next_phase(track: Track, current: Phase) -> Phase:
    """Return the next phase in ``track`` after ``current`` (``DONE`` stays at ``DONE``)."""
    sequence = phases_for_track(track)
    if current not in sequence:
        raise ValueError(f"Phase {current.value!r} is not part of track {track.value!r}")
    idx = sequence.index(current)
    if idx + 1 >= len(sequence):
        return Phase.DONE
    return sequence[idx + 1]


def is_human_gate(phase: Phase, config: PolicyConfig) -> bool:
    """Return True when ``phase`` requires human approval before advancing."""
    configured = {item.strip().lower() for item in config.human_in_the_loop_phases}
    return phase.value in configured


def requires_judge(phase: Phase, config: PolicyConfig) -> bool:
    """Return True when ``phase`` requires a cross-vendor read-only judge review."""
    configured = {item.strip().lower() for item in config.judge_phases}
    return phase.value in configured
