"""Persistent state models and atomic JSON storage for the SDLC orchestrator."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

ZoneName = Literal["core", "supporting", "generic"]


class Phase(StrEnum):
    """Ordered SDLC phases supported by the orchestrator."""

    ENRICH = "enrich"
    RESEARCH = "research"
    DESIGN = "design"
    QA_PLAN = "qa_plan"
    PLAN = "plan"
    CODE = "code"
    QA_CHECK = "qa_check"
    VERIFY = "verify"
    PR_REVIEW = "pr_review"
    DONE = "done"


class Track(StrEnum):
    """Workflow track determining which phases are executed."""

    FEATURE = "feature"
    BUGFIX = "bugfix"


class RunStatus(StrEnum):
    """Lifecycle status of an orchestrator run."""

    IN_PROGRESS = "in_progress"
    WAITING_HUMAN = "waiting_human"
    ESCALATED = "escalated"
    COMPLETED = "completed"
    FAILED = "failed"


class JudgeDecision(StrEnum):
    """Verdicts produced by a cross-vendor read-only judge."""

    PASS = "PASS"  # noqa: S105
    FIX_REQUIRED = "FIX_REQUIRED"
    ARCHITECTURE_ESCALATION = "ARCHITECTURE_ESCALATION"


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


def validate_slug(slug: str) -> str:
    """Validate that a run slug is safe for use as a filename and branch suffix."""
    cleaned = slug.strip()
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"Invalid run slug: {slug!r}")
    if any(sep in cleaned for sep in ("/", "\\", "\x00")) or ".." in cleaned:
        raise ValueError(f"Run slug contains disallowed path characters: {slug!r}")
    return cleaned


@dataclass(frozen=True)
class ApprovalRecord:
    """Recorded human approval binding a phase artifact to its SHA-256 hash."""

    phase: Phase
    artifact_path: str
    artifact_sha256: str
    approved_by: str
    approved_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this approval record into a JSON-compatible dictionary."""
        return {
            "phase": self.phase.value,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ApprovalRecord:
        """Deserialize an approval record from a JSON dictionary."""
        return cls(
            phase=Phase(str(data["phase"])),
            artifact_path=str(data["artifact_path"]),
            artifact_sha256=str(data["artifact_sha256"]),
            approved_by=str(data["approved_by"]),
            approved_at=str(data["approved_at"]),
        )


@dataclass(frozen=True)
class PhaseAttempt:
    """Audit record for one execution attempt within a phase."""

    phase: Phase
    attempt: int
    gate_passed: bool
    gate_summary: str
    judge_decision: JudgeDecision | None = None
    findings: list[str] = field(default_factory=list)
    author_vendor: str = ""
    judge_vendor: str | None = None
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this phase attempt into a JSON-compatible dictionary."""
        return {
            "phase": self.phase.value,
            "attempt": self.attempt,
            "gate_passed": self.gate_passed,
            "gate_summary": self.gate_summary,
            "judge_decision": self.judge_decision.value if self.judge_decision else None,
            "findings": list(self.findings),
            "author_vendor": self.author_vendor,
            "judge_vendor": self.judge_vendor,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PhaseAttempt:
        """Deserialize a phase attempt from a JSON dictionary."""
        raw_decision = data.get("judge_decision")
        decision = JudgeDecision(str(raw_decision)) if raw_decision is not None else None
        raw_findings = data.get("findings", [])
        findings = [str(item) for item in raw_findings] if isinstance(raw_findings, list) else []
        raw_judge_vendor = data.get("judge_vendor")
        return cls(
            phase=Phase(str(data["phase"])),
            attempt=int(data["attempt"]),
            gate_passed=bool(data["gate_passed"]),
            gate_summary=str(data["gate_summary"]),
            judge_decision=decision,
            findings=findings,
            author_vendor=str(data.get("author_vendor", "")),
            judge_vendor=str(raw_judge_vendor) if raw_judge_vendor is not None else None,
            timestamp=str(data.get("timestamp", utc_now_iso())),
        )


@dataclass
class RunState:
    """Mutable state of an orchestrator run persisted at ``<state_dir>/<slug>.json``."""

    slug: str
    track: Track
    zone: ZoneName
    current_phase: Phase
    status: RunStatus
    author_vendor: str = "antigravity"
    judge_vendor: str = "codex"
    worktree_path: str | None = None
    branch: str | None = None
    approvals: dict[str, ApprovalRecord] = field(default_factory=dict)
    history: list[PhaseAttempt] = field(default_factory=list)
    escalation_reason: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def __post_init__(self) -> None:
        self.slug = validate_slug(self.slug)

    def touch(self) -> None:
        """Refresh the ``updated_at`` timestamp."""
        self.updated_at = utc_now_iso()

    def state_path(self, state_dir: Path) -> Path:
        """Return the JSON file path for this run inside ``state_dir``."""
        return state_dir / f"{self.slug}.json"

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full run state into a JSON-compatible dictionary."""
        return {
            "slug": self.slug,
            "track": self.track.value,
            "zone": self.zone,
            "current_phase": self.current_phase.value,
            "status": self.status.value,
            "author_vendor": self.author_vendor,
            "judge_vendor": self.judge_vendor,
            "worktree_path": self.worktree_path,
            "branch": self.branch,
            "approvals": {k: v.to_dict() for k, v in self.approvals.items()},
            "history": [item.to_dict() for item in self.history],
            "escalation_reason": self.escalation_reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunState:
        """Deserialize a ``RunState`` from a parsed JSON dictionary."""
        raw_zone = str(data["zone"])
        if raw_zone not in ("core", "supporting", "generic"):
            raise ValueError(f"Unsupported DDD zone in run state: {raw_zone!r}")
        zone: ZoneName = raw_zone  # type: ignore[assignment]

        raw_approvals = data.get("approvals", {})
        approvals: dict[str, ApprovalRecord] = {}
        if isinstance(raw_approvals, dict):
            for key, value in raw_approvals.items():
                if isinstance(value, dict):
                    approvals[str(key)] = ApprovalRecord.from_dict(value)

        raw_history = data.get("history", [])
        history: list[PhaseAttempt] = []
        if isinstance(raw_history, list):
            for item in raw_history:
                if isinstance(item, dict):
                    history.append(PhaseAttempt.from_dict(item))

        worktree_raw = data.get("worktree_path")
        branch_raw = data.get("branch")
        escalation_raw = data.get("escalation_reason")

        return cls(
            slug=str(data["slug"]),
            track=Track(str(data["track"])),
            zone=zone,
            current_phase=Phase(str(data["current_phase"])),
            status=RunStatus(str(data["status"])),
            author_vendor=str(data.get("author_vendor", "antigravity")),
            judge_vendor=str(data.get("judge_vendor", "codex")),
            worktree_path=str(worktree_raw) if worktree_raw is not None else None,
            branch=str(branch_raw) if branch_raw is not None else None,
            approvals=approvals,
            history=history,
            escalation_reason=str(escalation_raw) if escalation_raw is not None else None,
            created_at=str(data.get("created_at", utc_now_iso())),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )

    def save(self, state_dir: Path) -> Path:
        """Atomically persist the run state as UTF-8 JSON in ``<state_dir>/<slug>.json``."""
        self.touch()
        state_dir.mkdir(parents=True, exist_ok=True)
        target = self.state_path(state_dir)
        payload = json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=state_dir,
                prefix=f".{self.slug}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
        return target

    @classmethod
    def load(cls, state_dir: Path, slug: str) -> RunState:
        """Load a persisted ``RunState`` from ``<state_dir>/<slug>.json``."""
        cleaned = validate_slug(slug)
        target = state_dir / f"{cleaned}.json"
        if not target.exists():
            raise FileNotFoundError(f"Run state not found for slug {cleaned!r}: {target}")
        raw = target.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"Invalid run state JSON object in {target}")
        return cls.from_dict(data)
