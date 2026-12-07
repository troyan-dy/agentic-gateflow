"""Agent runner abstractions, CLI adapters (Antigravity/Codex), mock runner, and verdict parser."""

from __future__ import annotations

import ast
import json
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from gateflow.orchestrator.state import JudgeDecision, Phase, ZoneName

RunnerRole = Literal["author", "judge"]
ScriptedStep = str | Callable[["RunnerRequest"], str]


@dataclass(frozen=True)
class RunnerRequest:
    """Fresh, isolated context passed to an author or judge agent for one invocation."""

    phase: Phase
    prompt: str
    work_dir: Path
    repo_root: Path
    read_only: bool = False
    role: RunnerRole = "author"
    slug: str = ""
    zone: ZoneName = "core"
    attempt: int = 1
    extra_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RunnerResult:
    """Outcome of a single agent runner invocation."""

    vendor: str
    output: str
    exit_code: int = 0
    success: bool = True
    command: tuple[str, ...] = ()


class AgentRunner(Protocol):
    """Protocol implemented by CLI and mock agent runners."""

    @property
    def vendor(self) -> str: ...

    def run(self, request: RunnerRequest) -> RunnerResult: ...


def _run_subprocess(
    command: list[str],
    cwd: Path,
    vendor: str,
    timeout_seconds: float,
) -> RunnerResult:
    """Execute a CLI runner command safely and capture UTF-8 output."""
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        return RunnerResult(
            vendor=vendor,
            output=f"Runner executable not found: {exc}",
            exit_code=127,
            success=False,
            command=tuple(command),
        )
    except subprocess.TimeoutExpired as exc:
        return RunnerResult(
            vendor=vendor,
            output=f"Runner timed out after {timeout_seconds}s: {exc}",
            exit_code=124,
            success=False,
            command=tuple(command),
        )

    combined = completed.stdout
    if completed.stderr:
        combined = f"{combined}\n{completed.stderr}".strip() if combined else completed.stderr
    return RunnerResult(
        vendor=vendor,
        output=combined,
        exit_code=completed.returncode,
        success=completed.returncode == 0,
        command=tuple(command),
    )


class AntigravityCliRunner:
    """Runs Google Antigravity CLI (``agy``) in non-interactive ``-p`` mode."""

    def __init__(
        self,
        executable: str = "agy",
        model: str | None = None,
        effort: str | None = None,
        mode: str = "auto",
        sandbox: bool = True,
        timeout_seconds: float = 300.0,
    ) -> None:
        self._executable = executable
        self._model = model
        self._effort = effort
        self._mode = mode
        self._sandbox = sandbox
        self._timeout_seconds = timeout_seconds

    @property
    def vendor(self) -> str:
        """Return the vendor identifier ``"antigravity"``."""
        return "antigravity"

    def build_command(self, request: RunnerRequest) -> list[str]:
        """Construct the ``agy`` CLI command with ``plan`` mode when read-only."""
        cmd = [self._executable, "-p", request.prompt, "--output-format", "text"]
        if self._model:
            cmd.extend(["--model", self._model])
        if self._effort:
            cmd.extend(["--effort", self._effort])
        if request.read_only:
            cmd.extend(["--mode", "plan"])
        else:
            cmd.extend(["--mode", self._mode])
            if self._sandbox:
                cmd.append("--sandbox")
        return cmd

    def run(self, request: RunnerRequest) -> RunnerResult:
        """Invoke the Antigravity CLI with a fresh prompt in ``request.repo_root``."""
        cmd = self.build_command(request)
        return _run_subprocess(cmd, request.repo_root, self.vendor, self._timeout_seconds)


class CodexCliRunner:
    """Runs OpenAI Codex CLI in ``exec`` mode with explicit sandbox and model policy."""

    def __init__(
        self,
        executable: str = "codex",
        model: str | None = None,
        reasoning_effort: str | None = None,
        ephemeral: bool = True,
        timeout_seconds: float = 300.0,
    ) -> None:
        self._executable = executable
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._ephemeral = ephemeral
        self._timeout_seconds = timeout_seconds

    @property
    def vendor(self) -> str:
        """Return the vendor identifier ``"codex"``."""
        return "codex"

    def build_command(self, request: RunnerRequest) -> list[str]:
        """Construct the ``codex exec`` CLI command with read-only or workspace-write sandbox."""
        cmd = [self._executable, "exec"]
        if self._ephemeral:
            cmd.append("--ephemeral")
        sandbox = "read-only" if request.read_only else "workspace-write"
        cmd.extend(["--sandbox", sandbox, "-C", str(request.repo_root)])
        if self._model:
            cmd.extend(["-m", self._model])
        if self._reasoning_effort:
            cmd.extend(["-c", f'model_reasoning_effort="{self._reasoning_effort}"'])
        cmd.append(request.prompt)
        return cmd

    def run(self, request: RunnerRequest) -> RunnerResult:
        """Invoke the Codex CLI with a fresh prompt in ``request.repo_root``."""
        cmd = self.build_command(request)
        return _run_subprocess(cmd, request.repo_root, self.vendor, self._timeout_seconds)


def _discover_first_test_node(repo_root: Path) -> str:
    """Find a real ``tests/...::test_...`` node ID in ``repo_root`` for dry-run QA mappings."""
    tests_dir = repo_root / "tests"
    if tests_dir.is_dir():
        for py_file in sorted(tests_dir.rglob("test_*.py")):
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if node.name.startswith("test_"):
                        rel = py_file.relative_to(repo_root).as_posix()
                        return f"{rel}::{node.name}"
    return "tests/app/test_refund_policy.py::test_full_refund_within_window_succeeds"


def _discover_real_repo_file(repo_root: Path) -> str:
    """Return an existing repository-relative file path for mock research artifacts."""
    for candidate in ("gateflow.toml", "pyproject.toml", "README.md"):
        if (repo_root / candidate).is_file():
            return candidate
    return "gateflow.toml"


def _write_default_mock_artifact(request: RunnerRequest) -> str:
    """Write deterministic, gate-compliant phase artifacts for dry runs and tests."""
    request.work_dir.mkdir(parents=True, exist_ok=True)
    phase = request.phase
    slug = request.slug or request.work_dir.name

    if phase == Phase.ENRICH:
        content = (
            f"# Enrich: {slug}\n\n"
            "## Goal\n"
            f"Implement `{slug}` cleanly within the `{request.zone}` DDD boundary.\n\n"
            "## Constraints\n"
            "- Keep core domain logic pure without framework imports.\n\n"
            "## Edge Cases\n"
            "- Invalid inputs raise explicit domain errors.\n\n"
            "## DDD Zone\n"
            f"{request.zone}\n\n"
            "## Non-Goals\n"
            "- Unrelated refactoring outside task scope.\n"
        )
        (request.work_dir / "01-enrich.md").write_text(content, encoding="utf-8")
        return "Wrote 01-enrich.md"

    if phase == Phase.RESEARCH:
        real_file = _discover_real_repo_file(request.repo_root)
        content = (
            f"# Research: {slug}\n\n"
            "## Relevant Files\n"
            f"- `{real_file}`: repository configuration and project metadata.\n\n"
            "## ADR & Domain Terms\n"
            "- Pure core domain logic and deterministic gates.\n\n"
            "## Findings\n"
            "- Existing structure supports isolated implementation.\n"
        )
        (request.work_dir / "02-research.md").write_text(content, encoding="utf-8")
        return "Wrote 02-research.md"

    if phase == Phase.DESIGN:
        content = (
            f"# Design: {slug}\n\n"
            "## Public API / Contract\n"
            f"Typed module boundary for `{slug}`.\n\n"
            "## Diagrams\n"
            "```mermaid\n"
            "sequenceDiagram\n"
            "    Caller->>Service: execute()\n"
            "    Service-->>Caller: Result\n"
            "```\n\n"
            "## ADR Alignment\n"
            "- Respects pure core boundaries and deterministic gate hashing.\n\n"
            "## Non-Goals\n"
            "- No extra runtime dependencies.\n"
        )
        (request.work_dir / "03-design.md").write_text(content, encoding="utf-8")
        return "Wrote 03-design.md"

    if phase == Phase.QA_PLAN:
        content = (
            f"# QA Plan: {slug}\n\n"
            "- **QA-01** (`happy-path`): Primary success flow completes.\n"
            "- **QA-02** (`error`): Invalid state or payload is rejected.\n"
            "- **QA-03** (`edge-case`): Boundary condition behaves deterministically.\n"
        )
        (request.work_dir / "04-qa-plan.md").write_text(content, encoding="utf-8")
        return "Wrote 04-qa-plan.md"

    if phase == Phase.PLAN:
        content = (
            f"# Implementation Plan: {slug}\n\n"
            "### Task 1: Core model and contract\n"
            "- [x] Implement domain logic covering QA-01 and QA-02.\n\n"
            "### Task 2: Boundary verification\n"
            "- [x] Verify boundary behavior for QA-03.\n"
        )
        (request.work_dir / "05-plan.md").write_text(content, encoding="utf-8")
        return "Wrote 05-plan.md"

    if phase == Phase.QA_CHECK:
        node_id = _discover_first_test_node(request.repo_root)
        content = (
            f"# QA Check: {slug}\n\n"
            "| Scenario | Test |\n"
            "| --- | --- |\n"
            f"| QA-01 | `{node_id}` |\n"
            f"| QA-02 | `{node_id}` |\n"
            f"| QA-03 | `{node_id}` |\n"
        )
        (request.work_dir / "06-qa-check.md").write_text(content, encoding="utf-8")
        return "Wrote 06-qa-check.md"

    return f"Mock author completed phase {phase.value}"


class MockRunner:
    """Configurable deterministic runner for unit tests, integration tests, and dry runs."""

    def __init__(
        self,
        vendor: str = "mock",
        *,
        handler: Callable[[RunnerRequest], RunnerResult | str] | None = None,
        scripted_outputs: Mapping[tuple[Phase, RunnerRole], list[ScriptedStep]] | None = None,
        default_judge_decision: JudgeDecision = JudgeDecision.PASS,
        write_default_artifacts: bool = True,
    ) -> None:
        self._vendor = vendor
        self._handler = handler
        self._scripted_outputs: dict[tuple[Phase, RunnerRole], list[ScriptedStep]] = {
            key: list(steps) for key, steps in (scripted_outputs or {}).items()
        }
        self._default_judge_decision = default_judge_decision
        self._write_default_artifacts = write_default_artifacts
        self._cursors: dict[tuple[Phase, RunnerRole], int] = {}
        self.requests: list[RunnerRequest] = []

    @property
    def vendor(self) -> str:
        """Return this mock runner's configured vendor name."""
        return self._vendor

    def run(self, request: RunnerRequest) -> RunnerResult:
        """Record ``request`` and return a deterministic scripted or default response."""
        self.requests.append(request)

        if self._handler is not None:
            outcome = self._handler(request)
            if isinstance(outcome, RunnerResult):
                return outcome
            return RunnerResult(vendor=self._vendor, output=outcome, exit_code=0, success=True)

        key = (request.phase, request.role)
        steps = self._scripted_outputs.get(key)
        if steps:
            idx = self._cursors.get(key, 0)
            clamped = min(idx, len(steps) - 1)
            self._cursors[key] = idx + 1
            step = steps[clamped]
            output = step(request) if callable(step) else step
            return RunnerResult(vendor=self._vendor, output=output, exit_code=0, success=True)

        if request.role == "judge":
            payload = json.dumps({"decision": self._default_judge_decision.value, "findings": []})
            return RunnerResult(vendor=self._vendor, output=payload, exit_code=0, success=True)

        if self._write_default_artifacts:
            msg = _write_default_mock_artifact(request)
            return RunnerResult(vendor=self._vendor, output=msg, exit_code=0, success=True)

        return RunnerResult(
            vendor=self._vendor,
            output=f"Mock {request.role} completed {request.phase.value}",
            exit_code=0,
            success=True,
        )


_FENCED_BLOCK_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)


def _extract_verdict_dict(raw_output: str) -> dict[str, Any]:
    """Locate and parse a JSON object containing ``decision`` from judge text output."""
    text = raw_output.strip()
    if not text:
        raise ValueError("Judge output is empty; expected JSON verdict.")

    candidates: list[str] = [text]
    for match in _FENCED_BLOCK_RE.finditer(text):
        candidates.append(match.group(1).strip())

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and "decision" in parsed:
            return parsed

    decoder = json.JSONDecoder()
    for index, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and "decision" in parsed:
            return parsed

    raise ValueError(f"Could not extract JSON verdict from judge output: {raw_output[:200]!r}")


def parse_judge_verdict(raw_output: str) -> tuple[JudgeDecision, list[str]]:
    """Parse ``{"decision": ..., "findings": [...]}`` from raw judge output."""
    data = _extract_verdict_dict(raw_output)
    raw_decision = data.get("decision")
    if not isinstance(raw_decision, str):
        raise ValueError(f"Judge verdict 'decision' must be a string, got {raw_decision!r}")
    try:
        decision = JudgeDecision(raw_decision.strip().upper())
    except ValueError as exc:
        raise ValueError(f"Invalid judge decision {raw_decision!r}") from exc

    raw_findings = data.get("findings", [])
    if raw_findings is None:
        findings: list[str] = []
    elif isinstance(raw_findings, list):
        findings = [str(item) for item in raw_findings]
    else:
        raise ValueError("Judge verdict 'findings' must be a list of strings.")

    return decision, findings
