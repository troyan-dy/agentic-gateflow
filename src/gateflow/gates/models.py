"""Data models for deterministic quality gates."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Zone = Literal["core", "supporting", "generic"]


@dataclass(frozen=True)
class ZoneThresholds:
    """Quality thresholds enforced for a single DDD zone."""

    min_coverage: float
    max_crap: float
    max_cognitive_complexity: int
    min_mutation_score: float
    require_human_pr_review: bool


@dataclass(frozen=True)
class AntigravityModelConfig:
    """Default configuration for the primary Antigravity CLI runner."""

    executable: str = "agy"
    model: str = "gemini-4-neon-high"
    effort: str = "high"
    mode: str = "auto"
    sandbox: bool = True


@dataclass(frozen=True)
class CodexModelConfig:
    """Default configuration for the secondary Codex CLI runner/judge."""

    executable: str = "codex"
    model: str = "gpt-6.2-sol"
    reasoning_effort: str = "high"
    ephemeral: bool = True


@dataclass(frozen=True)
class GateflowConfig:
    """Parsed configuration from gateflow.toml."""

    project_name: str
    default_branch: str
    work_dir: str
    state_dir: str
    worktree_dir: str
    default_author: str
    default_judge: str
    require_cross_vendor: bool
    max_gate_retries: int
    max_review_rounds: int
    human_in_the_loop_phases: tuple[str, ...]
    judge_phases: tuple[str, ...]
    core_paths: tuple[str, ...]
    forbidden_core_imports: tuple[str, ...]
    zones: dict[Zone, tuple[str, ...]]
    thresholds: dict[Zone, ZoneThresholds]
    antigravity_model: AntigravityModelConfig = field(default_factory=AntigravityModelConfig)
    codex_model: CodexModelConfig = field(default_factory=CodexModelConfig)


@dataclass(frozen=True)
class CheckResult:
    """Outcome of an individual deterministic gate check."""

    name: str
    passed: bool
    summary: str
    details: tuple[str, ...] = ()
    metrics: dict[str, float | int | str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        """Serialize this check result to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "passed": self.passed,
            "summary": self.summary,
            "details": list(self.details),
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True)
class GateReport:
    """Aggregated report for a gate phase."""

    phase: str
    zone: Zone
    passed: bool
    checks: tuple[CheckResult, ...]

    def to_dict(self) -> dict[str, object]:
        """Serialize this gate report to a JSON-compatible dictionary."""
        return {
            "phase": self.phase,
            "zone": self.zone,
            "passed": self.passed,
            "checks": [check.to_dict() for check in self.checks],
        }
