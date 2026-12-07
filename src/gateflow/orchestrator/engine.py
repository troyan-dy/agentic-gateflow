"""Phase-based SDLC orchestrator implementing clean-context execution and 3-layer quality gates."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from gateflow.gates.artifacts import artifact_sha256, run_phase_artifact_gate
from gateflow.gates.metrics import run_code_gate
from gateflow.gates.models import GateflowConfig, GateReport, Zone
from gateflow.gates.zones import changed_files, classify_paths, load_config
from gateflow.orchestrator.policy import (
    is_human_gate,
    next_phase,
    phases_for_track,
    requires_judge,
    validate_cross_vendor,
)
from gateflow.orchestrator.runners import (
    AgentRunner,
    AntigravityCliRunner,
    CodexCliRunner,
    MockRunner,
    RunnerRequest,
    parse_judge_verdict,
)
from gateflow.orchestrator.state import (
    ApprovalRecord,
    JudgeDecision,
    Phase,
    PhaseAttempt,
    RunState,
    RunStatus,
    Track,
    utc_now_iso,
    validate_slug,
)
from gateflow.orchestrator.worktree import create_worktree

ArtifactGateFn = Callable[
    [str, Path, Path, Zone, str | None, Path | None],
    GateReport,
]
CodeGateFn = Callable[
    [Path, Sequence[Path], Zone, GateflowConfig, bool, bool, Path | None],
    GateReport,
]
Sha256Fn = Callable[[Path], str]

PHASE_ARTIFACT_FILES: dict[Phase, str] = {
    Phase.ENRICH: "01-enrich.md",
    Phase.RESEARCH: "02-research.md",
    Phase.DESIGN: "03-design.md",
    Phase.QA_PLAN: "04-qa-plan.md",
    Phase.PLAN: "05-plan.md",
    Phase.QA_CHECK: "06-qa-check.md",
}

APPROVABLE_PHASES: frozenset[Phase] = frozenset({Phase.ENRICH, Phase.DESIGN})
DESIGN_PROTECTED_PHASES: frozenset[Phase] = frozenset({Phase.QA_PLAN, Phase.PLAN, Phase.CODE})
ARTIFACT_GATE_PHASES: frozenset[Phase] = frozenset(PHASE_ARTIFACT_FILES.keys())
CODE_GATE_PHASES: frozenset[Phase] = frozenset({Phase.CODE, Phase.VERIFY})

_JUDGE_PROMPT_BY_PHASE: dict[Phase, str] = {
    Phase.DESIGN: "design_judge.md",
    Phase.QA_PLAN: "qa_judge.md",
    Phase.QA_CHECK: "qa_judge.md",
    Phase.CODE: "architecture_judge.md",
    Phase.VERIFY: "architecture_judge.md",
}


def build_runner(
    vendor: str,
    config: GateflowConfig | None = None,
    *,
    model: str | None = None,
    effort: str | None = None,
) -> AgentRunner:
    """Instantiate a concrete ``AgentRunner`` from a vendor name."""
    normalized = vendor.strip().lower()
    if normalized in ("antigravity", "agy"):
        if config is not None:
            agy_cfg = config.antigravity_model
            return AntigravityCliRunner(
                executable=agy_cfg.executable,
                model=model or agy_cfg.model,
                effort=effort or agy_cfg.effort,
                mode=agy_cfg.mode,
                sandbox=agy_cfg.sandbox,
            )
        return AntigravityCliRunner(model=model, effort=effort)
    if normalized == "codex":
        if config is not None:
            cdx_cfg = config.codex_model
            return CodexCliRunner(
                executable=cdx_cfg.executable,
                model=model or cdx_cfg.model,
                reasoning_effort=effort or cdx_cfg.reasoning_effort,
                ephemeral=cdx_cfg.ephemeral,
            )
        return CodexCliRunner(model=model, reasoning_effort=effort)
    if normalized == "mock":
        return MockRunner()
    raise ValueError(
        f"Unsupported runner vendor: {vendor!r} (expected antigravity, agy, codex, or mock)"
    )


def _default_artifact_gate(
    phase: str,
    work_dir: Path,
    repo_root: Path,
    zone: Zone,
    approval_hash: str | None,
    junit_xml: Path | None,
) -> GateReport:
    return run_phase_artifact_gate(
        phase=phase,
        work_dir=work_dir,
        repo_root=repo_root,
        zone=zone,
        approval_hash=approval_hash,
        junit_xml=junit_xml,
    )


def _default_code_gate(
    repo_root: Path,
    targets: Sequence[Path],
    zone: Zone,
    config: GateflowConfig,
    run_mutation: bool,
    run_linters: bool,
    coverage_json: Path | None,
) -> GateReport:
    return run_code_gate(
        repo_root=repo_root,
        targets=targets,
        zone=zone,
        config=config,
        run_mutation=run_mutation,
        run_linters=run_linters,
        coverage_json=coverage_json,
    )


def _resolve_dir(repo_root: Path, configured: str) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else repo_root / path


def _summarize_report(report: GateReport) -> tuple[str, list[str]]:
    failed = [check for check in report.checks if not check.passed]
    if not failed:
        return f"{report.phase} gate passed ({len(report.checks)} checks)", []
    details: list[str] = []
    for check in failed:
        details.append(f"{check.name}: {check.summary}")
        details.extend(check.details)
    summary = "; ".join(f"{c.name} failed ({c.summary})" for c in failed)
    return summary, details


class Orchestrator:
    """Coordinates phase-by-phase SDLC execution, deterministic gates, judges, and approvals."""

    def __init__(
        self,
        repo_root: Path,
        config: GateflowConfig | None = None,
        author_runner: AgentRunner | None = None,
        judge_runner: AgentRunner | None = None,
        *,
        artifact_gate_fn: ArtifactGateFn | None = None,
        code_gate_fn: CodeGateFn | None = None,
        sha256_fn: Sha256Fn | None = None,
        changed_files_fn: Callable[[Path, str], list[str]] | None = None,
        classify_paths_fn: Callable[[Sequence[str], GateflowConfig], Zone] | None = None,
        use_worktrees: bool = False,
        code_targets: Sequence[Path] | None = None,
        junit_xml: Path | None = None,
        coverage_json: Path | None = None,
        run_mutation_on_verify: bool = False,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.config = config if config is not None else load_config(self.repo_root)
        self.author_runner: AgentRunner = (
            author_runner
            if author_runner is not None
            else build_runner(self.config.default_author, self.config)
        )
        self.judge_runner: AgentRunner = (
            judge_runner
            if judge_runner is not None
            else build_runner(self.config.default_judge, self.config)
        )
        validate_cross_vendor(
            self.author_runner.vendor,
            self.judge_runner.vendor,
            self.config.require_cross_vendor,
        )

        self._has_custom_artifact_gate = artifact_gate_fn is not None
        self._artifact_gate_fn: ArtifactGateFn = artifact_gate_fn or _default_artifact_gate
        self._code_gate_fn: CodeGateFn = code_gate_fn or _default_code_gate
        self._sha256_fn: Sha256Fn = sha256_fn or artifact_sha256
        self._changed_files_fn = changed_files_fn or changed_files
        self._classify_paths_fn = classify_paths_fn or classify_paths
        self._use_worktrees = use_worktrees
        self._code_targets = tuple(code_targets) if code_targets is not None else None
        self._junit_xml = junit_xml
        self._coverage_json = coverage_json
        self._run_mutation_on_verify = run_mutation_on_verify

    @property
    def state_dir(self) -> Path:
        """Directory holding persisted ``<slug>.json`` run states."""
        return _resolve_dir(self.repo_root, self.config.state_dir)

    @property
    def worktree_root(self) -> Path:
        """Directory holding per-run git worktrees."""
        return _resolve_dir(self.repo_root, self.config.worktree_dir)

    def effective_repo_root(self, state: RunState) -> Path:
        """Return the worktree root if active for ``state``, otherwise ``self.repo_root``."""
        if state.worktree_path:
            return Path(state.worktree_path)
        return self.repo_root

    def work_dir_for(self, slug: str, state: RunState | None = None) -> Path:
        """Return ``<work_dir>/<slug>`` inside the active repo/worktree root."""
        cleaned = validate_slug(slug)
        base_root = self.effective_repo_root(state) if state is not None else self.repo_root
        return _resolve_dir(base_root, self.config.work_dir) / cleaned

    def init_run(
        self,
        slug: str,
        track: Track = Track.FEATURE,
        zone: Zone = "core",
        *,
        create_worktree_flag: bool | None = None,
    ) -> RunState:
        """Initialize and persist a new run state for ``slug``."""
        cleaned = validate_slug(slug)
        state_file = self.state_dir / f"{cleaned}.json"
        if state_file.exists():
            raise FileExistsError(f"Run state already exists for slug {cleaned!r}: {state_file}")

        worktree_path_str: str | None = None
        branch_name: str | None = None
        should_create_worktree = (
            self._use_worktrees if create_worktree_flag is None else create_worktree_flag
        )
        if should_create_worktree:
            branch_name = f"gateflow/{cleaned}"
            wt_path = create_worktree(
                self.repo_root,
                self.worktree_root,
                cleaned,
                base_branch=self.config.default_branch,
                branch_name=branch_name,
            )
            worktree_path_str = str(wt_path)

        initial_phase = phases_for_track(track)[0]
        state = RunState(
            slug=cleaned,
            track=track,
            zone=zone,
            current_phase=initial_phase,
            status=RunStatus.IN_PROGRESS,
            author_vendor=self.author_runner.vendor,
            judge_vendor=self.judge_runner.vendor,
            worktree_path=worktree_path_str,
            branch=branch_name,
        )
        self.work_dir_for(cleaned, state).mkdir(parents=True, exist_ok=True)
        state.save(self.state_dir)
        return state

    def approve_phase(
        self,
        slug: str,
        phase: Phase | str,
        approved_by: str,
    ) -> ApprovalRecord:
        """Approve a human-in-the-loop phase, record its SHA-256 hash, and advance the run."""
        phase_enum = phase if isinstance(phase, Phase) else Phase(phase.strip().lower())
        if phase_enum not in APPROVABLE_PHASES:
            raise ValueError(
                f"Phase {phase_enum.value!r} cannot be human-approved (supported: enrich, design)."
            )
        approver = approved_by.strip()
        if not approver:
            raise ValueError("approved_by must be a non-empty identifier.")

        state = RunState.load(self.state_dir, slug)
        if state.status != RunStatus.WAITING_HUMAN:
            raise ValueError(
                f"Run {slug!r} is in status {state.status.value!r}, expected 'waiting_human'."
            )
        if state.current_phase != phase_enum:
            raise ValueError(
                f"Run {slug!r} is paused at phase {state.current_phase.value!r}, "
                f"cannot approve {phase_enum.value!r}."
            )

        artifact_name = PHASE_ARTIFACT_FILES[phase_enum]
        work_dir = self.work_dir_for(slug, state)
        artifact_path = work_dir / artifact_name
        if not artifact_path.is_file():
            raise FileNotFoundError(
                f"Cannot approve {phase_enum.value!r}: artifact missing at {artifact_path}"
            )

        digest = self._sha256_fn(artifact_path)
        record = ApprovalRecord(
            phase=phase_enum,
            artifact_path=str(artifact_path),
            artifact_sha256=digest,
            approved_by=approver,
            approved_at=utc_now_iso(),
        )
        state.approvals[phase_enum.value] = record
        next_p = next_phase(state.track, phase_enum)
        state.current_phase = next_p
        state.status = RunStatus.COMPLETED if next_p == Phase.DONE else RunStatus.IN_PROGRESS
        state.save(self.state_dir)
        return record

    def verify_design_approval_intact(self, state: RunState) -> bool:
        """Verify approved ``03-design.md`` exists and matches its recorded SHA-256 hash.

        If missing or tampered before ``QA_PLAN``, ``PLAN``, or ``CODE``, sets the run
        status to ``ESCALATED``, persists state, and returns ``False``.
        """
        if state.track != Track.FEATURE or state.current_phase not in DESIGN_PROTECTED_PHASES:
            return True

        approval = state.approvals.get(Phase.DESIGN.value)
        if approval is None:
            state.status = RunStatus.ESCALATED
            state.escalation_reason = (
                f"Missing design approval record before phase {state.current_phase.value}."
            )
            state.save(self.state_dir)
            return False

        design_path = self.work_dir_for(state.slug, state) / PHASE_ARTIFACT_FILES[Phase.DESIGN]
        if not design_path.is_file():
            state.status = RunStatus.ESCALATED
            state.escalation_reason = f"Approved design artifact is missing: {design_path}"
            state.save(self.state_dir)
            return False

        actual_hash = self._sha256_fn(design_path)
        if actual_hash != approval.artifact_sha256:
            state.status = RunStatus.ESCALATED
            state.escalation_reason = (
                "Design approval SHA-256 mismatch (tampered after human approval): "
                f"expected {approval.artifact_sha256}, got {actual_hash}."
            )
            state.save(self.state_dir)
            return False

        return True

    def _load_prompt_template(self, relative_dir: str, filename: str) -> str:
        path = self.repo_root / "prompts" / relative_dir / filename
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
        return ""

    def _build_author_prompt(
        self,
        state: RunState,
        phase: Phase,
        work_dir: Path,
        feedback: Sequence[str],
    ) -> str:
        """Assemble a clean-context prompt for a single author execution."""
        sections: list[str] = [
            f"Gateflow Phase: {phase.value}",
            f"Run Slug: {state.slug}",
            f"Track: {state.track.value}",
            f"DDD Zone: {state.zone}",
            f"Work Directory: {work_dir}",
        ]
        template = self._load_prompt_template("phases", f"{phase.value}.md")
        if template:
            sections.append(f"Phase Instructions:\n{template}")
        if feedback:
            joined = "\n".join(f"- {item}" for item in feedback)
            sections.append(f"Fix Feedback from Previous Attempt:\n{joined}")
        return "\n\n".join(sections)

    def _build_judge_prompt(
        self,
        state: RunState,
        phase: Phase,
        work_dir: Path,
        gate_summary: str,
    ) -> str:
        """Assemble a clean-context prompt for a read-only cross-vendor judge."""
        sections: list[str] = [
            f"Gateflow Read-Only Judge Review for Phase: {phase.value}",
            f"Run Slug: {state.slug}",
            f"Track: {state.track.value}",
            f"DDD Zone: {state.zone}",
            f"Work Directory: {work_dir}",
            f"Deterministic Gate Summary: {gate_summary}",
        ]
        template_name = _JUDGE_PROMPT_BY_PHASE.get(phase, "")
        if template_name:
            template = self._load_prompt_template("judges", template_name)
            if template:
                sections.append(f"Judge Rubric:\n{template}")
        sections.append(
            "Respond strictly with JSON matching: "
            '{"decision": "PASS" | "FIX_REQUIRED" | "ARCHITECTURE_ESCALATION", "findings": [...]}'
        )
        return "\n\n".join(sections)

    def _resolve_code_targets(self, active_root: Path) -> list[Path]:
        """Resolve Python target paths for Layer 1 code quality gates."""
        if self._code_targets is not None:
            return [
                path if path.is_absolute() else active_root / path for path in self._code_targets
            ]

        changed = self._changed_files_fn(active_root, self.config.default_branch)
        py_targets = [
            active_root / rel
            for rel in changed
            if rel.endswith(".py") and (active_root / rel).exists()
        ]
        if py_targets:
            return py_targets

        return [active_root / rel for rel in self.config.core_paths if (active_root / rel).exists()]

    def _run_layer1_gate(self, state: RunState, phase: Phase) -> tuple[bool, str, list[str]]:
        """Execute the deterministic Layer 1 gate appropriate for ``phase``."""
        active_root = self.effective_repo_root(state)
        work_dir = self.work_dir_for(state.slug, state)

        if phase in ARTIFACT_GATE_PHASES:
            if (
                phase == Phase.QA_CHECK
                and state.track == Track.BUGFIX
                and not self._has_custom_artifact_gate
                and not (work_dir / PHASE_ARTIFACT_FILES[Phase.QA_PLAN]).is_file()
            ):
                qa_check_path = work_dir / PHASE_ARTIFACT_FILES[Phase.QA_CHECK]
                if qa_check_path.is_file() and qa_check_path.read_text(encoding="utf-8").strip():
                    return True, "qa_check artifact present for bugfix track", []
                return (
                    False,
                    f"Missing artifact: {qa_check_path.name}",
                    [f"Missing artifact: {qa_check_path}"],
                )
            approval = state.approvals.get(Phase.DESIGN.value)
            approval_hash = (
                approval.artifact_sha256 if approval is not None and phase == Phase.DESIGN else None
            )
            report = self._artifact_gate_fn(
                phase.value,
                work_dir,
                active_root,
                state.zone,
                approval_hash,
                self._junit_xml,
            )
            summary, details = _summarize_report(report)
            return report.passed, summary, details

        if phase in CODE_GATE_PHASES:
            targets = self._resolve_code_targets(active_root)
            run_mutation = phase == Phase.VERIFY and self._run_mutation_on_verify
            report = self._code_gate_fn(
                active_root,
                targets,
                state.zone,
                self.config,
                run_mutation,
                True,
                self._coverage_json,
            )
            summary, details = _summarize_report(report)
            return report.passed, summary, details

        return True, f"{phase.value} requires no deterministic gate", []

    def _next_attempt_number(self, state: RunState, phase: Phase) -> int:
        return sum(1 for item in state.history if item.phase == phase) + 1

    def _run_author_and_layer1(
        self,
        state: RunState,
        phase: Phase,
        initial_feedback: list[str],
    ) -> tuple[bool, str]:
        """Run Author and Layer 1 deterministic gate with up to ``max_gate_retries`` retries."""
        active_root = self.effective_repo_root(state)
        work_dir = self.work_dir_for(state.slug, state)
        feedback = list(initial_feedback)
        max_attempts = 1 + max(0, self.config.max_gate_retries)

        for _ in range(max_attempts):
            attempt_no = self._next_attempt_number(state, phase)
            prompt = self._build_author_prompt(state, phase, work_dir, feedback)
            request = RunnerRequest(
                phase=phase,
                prompt=prompt,
                work_dir=work_dir,
                repo_root=active_root,
                read_only=False,
                role="author",
                slug=state.slug,
                zone=state.zone,
                attempt=attempt_no,
            )
            author_result = self.author_runner.run(request)
            if not author_result.success:
                summary = f"Author runner failed (exit {author_result.exit_code})"
                feedback = [author_result.output or summary]
                state.history.append(
                    PhaseAttempt(
                        phase=phase,
                        attempt=attempt_no,
                        gate_passed=False,
                        gate_summary=summary,
                        findings=list(feedback),
                        author_vendor=self.author_runner.vendor,
                    )
                )
                continue

            passed, gate_summary, gate_details = self._run_layer1_gate(state, phase)
            if passed:
                return True, gate_summary

            feedback = gate_details or [gate_summary]
            state.history.append(
                PhaseAttempt(
                    phase=phase,
                    attempt=attempt_no,
                    gate_passed=False,
                    gate_summary=gate_summary,
                    findings=list(feedback),
                    author_vendor=self.author_runner.vendor,
                )
            )

        state.status = RunStatus.FAILED
        state.escalation_reason = (
            f"Layer 1 gate failed after {self.config.max_gate_retries} retries "
            f"in phase {phase.value}: {'; '.join(feedback)}"
        )
        state.save(self.state_dir)
        return False, state.escalation_reason

    def _run_judge_loop(
        self,
        state: RunState,
        phase: Phase,
        initial_gate_summary: str,
    ) -> bool:
        """Execute Layer 2 cross-vendor read-only Judge loop for ``phase``.

        Returns ``True`` if the judge passed, or ``False`` if the run halted
        (``ESCALATED`` or ``FAILED``) and was already saved.
        """
        active_root = self.effective_repo_root(state)
        work_dir = self.work_dir_for(state.slug, state)
        gate_summary = initial_gate_summary
        max_rounds = max(1, self.config.max_review_rounds)

        for review_round in range(1, max_rounds + 1):
            attempt_no = self._next_attempt_number(state, phase)
            judge_prompt = self._build_judge_prompt(state, phase, work_dir, gate_summary)
            judge_req = RunnerRequest(
                phase=phase,
                prompt=judge_prompt,
                work_dir=work_dir,
                repo_root=active_root,
                read_only=True,
                role="judge",
                slug=state.slug,
                zone=state.zone,
                attempt=attempt_no,
            )
            judge_res = self.judge_runner.run(judge_req)
            if not judge_res.success:
                state.history.append(
                    PhaseAttempt(
                        phase=phase,
                        attempt=attempt_no,
                        gate_passed=True,
                        gate_summary=gate_summary,
                        judge_decision=None,
                        findings=[judge_res.output],
                        author_vendor=self.author_runner.vendor,
                        judge_vendor=self.judge_runner.vendor,
                    )
                )
                state.status = RunStatus.FAILED
                state.escalation_reason = (
                    f"Judge runner failed in phase {phase.value}: {judge_res.output}"
                )
                state.save(self.state_dir)
                return False

            try:
                decision, findings = parse_judge_verdict(judge_res.output)
            except ValueError as exc:
                state.history.append(
                    PhaseAttempt(
                        phase=phase,
                        attempt=attempt_no,
                        gate_passed=True,
                        gate_summary=gate_summary,
                        judge_decision=None,
                        findings=[str(exc)],
                        author_vendor=self.author_runner.vendor,
                        judge_vendor=self.judge_runner.vendor,
                    )
                )
                state.status = RunStatus.ESCALATED
                state.escalation_reason = f"Invalid judge output in {phase.value}: {exc}"
                state.save(self.state_dir)
                return False

            state.history.append(
                PhaseAttempt(
                    phase=phase,
                    attempt=attempt_no,
                    gate_passed=True,
                    gate_summary=gate_summary,
                    judge_decision=decision,
                    findings=findings,
                    author_vendor=self.author_runner.vendor,
                    judge_vendor=self.judge_runner.vendor,
                )
            )

            if decision == JudgeDecision.PASS:
                return True

            if decision == JudgeDecision.ARCHITECTURE_ESCALATION:
                detail = "; ".join(findings) if findings else "architecture boundary escalation"
                state.status = RunStatus.ESCALATED
                state.escalation_reason = f"Architecture escalation in {phase.value}: {detail}"
                state.save(self.state_dir)
                return False

            # FIX_REQUIRED
            if review_round >= max_rounds:
                detail = "; ".join(findings) if findings else "unresolved judge findings"
                state.status = RunStatus.ESCALATED
                state.escalation_reason = (
                    f"Judge requested fixes across all {max_rounds} review rounds "
                    f"in {phase.value}: {detail}"
                )
                state.save(self.state_dir)
                return False

            ok, gate_summary = self._run_author_and_layer1(state, phase, findings)
            if not ok:
                return False

        return False

    def step(self, slug: str) -> RunState:
        """Execute ONE phase in a clean context and advance/pause/escalate state."""
        state = RunState.load(self.state_dir, slug)
        validate_cross_vendor(
            self.author_runner.vendor,
            self.judge_runner.vendor,
            self.config.require_cross_vendor,
        )

        if state.status in (
            RunStatus.WAITING_HUMAN,
            RunStatus.ESCALATED,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
        ):
            return state

        phase = state.current_phase
        if phase == Phase.DONE:
            state.status = RunStatus.COMPLETED
            state.save(self.state_dir)
            return state

        if not self.verify_design_approval_intact(state):
            return state

        ok, gate_summary = self._run_author_and_layer1(state, phase, [])
        if not ok:
            return state

        if requires_judge(phase, self.config):
            if not self._run_judge_loop(state, phase, gate_summary):
                return state
        else:
            state.history.append(
                PhaseAttempt(
                    phase=phase,
                    attempt=self._next_attempt_number(state, phase),
                    gate_passed=True,
                    gate_summary=gate_summary,
                    author_vendor=self.author_runner.vendor,
                )
            )

        if is_human_gate(phase, self.config):
            state.status = RunStatus.WAITING_HUMAN
            state.save(self.state_dir)
            return state

        next_p = next_phase(state.track, phase)
        state.current_phase = next_p
        state.status = RunStatus.COMPLETED if next_p == Phase.DONE else RunStatus.IN_PROGRESS
        state.save(self.state_dir)
        return state

    def run_standalone_judge(
        self,
        slug: str,
        phase: Phase | str,
    ) -> tuple[JudgeDecision, list[str], str]:
        """Run the configured judge in read-only mode for ``slug`` and ``phase``."""
        cleaned = validate_slug(slug)
        phase_enum = phase if isinstance(phase, Phase) else Phase(phase.strip().lower())
        if phase_enum not in _JUDGE_PROMPT_BY_PHASE:
            supported = ", ".join(p.value for p in _JUDGE_PROMPT_BY_PHASE)
            raise ValueError(
                f"Phase {phase_enum.value!r} does not have a judge rubric (supported: {supported})."
            )

        state_file = self.state_dir / f"{cleaned}.json"
        if state_file.is_file():
            state = RunState.load(self.state_dir, cleaned)
        else:
            state = RunState(
                slug=cleaned,
                track=Track.FEATURE,
                zone="core",
                current_phase=phase_enum,
                status=RunStatus.IN_PROGRESS,
                author_vendor=self.author_runner.vendor,
                judge_vendor=self.judge_runner.vendor,
            )

        active_root = self.effective_repo_root(state)
        work_dir = self.work_dir_for(cleaned, state)
        judge_prompt = self._build_judge_prompt(
            state, phase_enum, work_dir, "standalone judge check"
        )
        judge_req = RunnerRequest(
            phase=phase_enum,
            prompt=judge_prompt,
            work_dir=work_dir,
            repo_root=active_root,
            read_only=True,
            role="judge",
            slug=cleaned,
            zone=state.zone,
            attempt=1,
        )
        judge_res = self.judge_runner.run(judge_req)
        if not judge_res.success:
            raise RuntimeError(
                f"Judge runner failed in phase {phase_enum.value}: {judge_res.output}"
            )
        decision, findings = parse_judge_verdict(judge_res.output)
        return decision, findings, self.judge_runner.vendor

    def run_until_pause(self, slug: str, *, max_steps: int = 50) -> RunState:
        """Step through phases until the run pauses for human input, completes, or halts."""
        state = RunState.load(self.state_dir, slug)
        for _ in range(max_steps):
            if state.status != RunStatus.IN_PROGRESS:
                return state
            state = self.step(slug)
        return state
