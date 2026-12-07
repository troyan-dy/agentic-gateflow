"""Command-line interface for agentic-gateflow orchestrator and quality gates."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from gateflow.gates.artifacts import run_phase_artifact_gate
from gateflow.gates.metrics import run_code_gate
from gateflow.gates.models import GateflowConfig, Zone
from gateflow.gates.zones import changed_files, classify_paths, load_config
from gateflow.orchestrator.engine import Orchestrator, build_runner
from gateflow.orchestrator.policy import CrossVendorPolicyError
from gateflow.orchestrator.state import Phase, RunState, RunStatus, Track


def _emit(payload: object, *, as_json: bool, text: str) -> None:
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(text.rstrip() + "\n")


def _resolve_targets(
    repo_root: Path,
    config: GateflowConfig,
    raw_targets: Sequence[str],
) -> list[Path]:
    if raw_targets:
        return [Path(t) if Path(t).is_absolute() else repo_root / t for t in raw_targets]
    changed = changed_files(repo_root, config.default_branch)
    py_files = [
        repo_root / rel for rel in changed if rel.endswith(".py") and (repo_root / rel).exists()
    ]
    if py_files:
        return py_files
    return [repo_root / rel for rel in config.core_paths if (repo_root / rel).exists()]


def _resolve_work_dir(repo_root: Path, config: GateflowConfig, slug: str | None) -> Path:
    work_root = Path(config.work_dir)
    base = work_root if work_root.is_absolute() else repo_root / work_root
    if slug:
        return base / slug
    return base


def _cmd_init(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    orch = Orchestrator(repo_root)
    state = orch.init_run(
        slug=args.slug,
        track=Track(args.track),
        zone=args.zone,
    )
    _emit(
        state.to_dict(),
        as_json=args.json,
        text=(
            f"Initialized run '{state.slug}' "
            f"(track={state.track.value}, zone={state.zone}, phase={state.current_phase.value})"
        ),
    )
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    config = load_config(repo_root)
    state_dir = Path(config.state_dir)
    if not state_dir.is_absolute():
        state_dir = repo_root / state_dir
    state = RunState.load(state_dir, args.slug)
    summary = (
        f"{state.slug}: status={state.status.value} phase={state.current_phase.value} "
        f"track={state.track.value} zone={state.zone}"
    )
    if state.escalation_reason:
        summary += f" reason={state.escalation_reason}"
    _emit(state.to_dict(), as_json=args.json, text=summary)
    return 0


def _cmd_approve(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    orch = Orchestrator(repo_root)
    record = orch.approve_phase(args.slug, args.phase, approved_by=args.by)
    updated = RunState.load(orch.state_dir, args.slug)
    _emit(
        {
            "approval": record.to_dict(),
            "status": updated.status.value,
            "current_phase": updated.current_phase.value,
        },
        as_json=args.json,
        text=(
            f"Approved '{record.phase.value}' for '{args.slug}' by {record.approved_by} "
            f"(sha256={record.artifact_sha256[:12]}...); "
            f"next phase={updated.current_phase.value}"
        ),
    )
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    config = load_config(repo_root)
    state_dir = Path(config.state_dir)
    if not state_dir.is_absolute():
        state_dir = repo_root / state_dir

    run_state: RunState | None = None
    if args.slug:
        state_file = state_dir / f"{args.slug}.json"
        if state_file.is_file():
            run_state = RunState.load(state_dir, args.slug)

    if args.phase == "code":
        targets = _resolve_targets(repo_root, config, args.targets)
        rel_paths: list[str] = []
        for target in targets:
            try:
                rel_paths.append(target.resolve().relative_to(repo_root).as_posix())
            except ValueError:
                rel_paths.append(target.as_posix())
        zone: Zone = run_state.zone if run_state is not None else classify_paths(rel_paths, config)
        coverage_path = Path(args.coverage_json) if args.coverage_json else None
        report = run_code_gate(
            repo_root=repo_root,
            targets=targets,
            zone=zone,
            config=config,
            run_mutation=args.mutate,
            run_linters=not args.no_lint,
            coverage_json=coverage_path,
        )
    else:
        work_dir = _resolve_work_dir(repo_root, config, args.slug)
        zone = run_state.zone if run_state is not None else "core"
        approval_hash: str | None = None
        if run_state is not None and Phase.DESIGN.value in run_state.approvals:
            approval_hash = run_state.approvals[Phase.DESIGN.value].artifact_sha256
        junit_path = Path(args.junit) if args.junit else None
        report = run_phase_artifact_gate(
            phase=args.phase,
            work_dir=work_dir,
            repo_root=repo_root,
            zone=zone,
            approval_hash=approval_hash,
            junit_xml=junit_path,
        )

    lines = [f"Gate '{report.phase}' (zone={report.zone}): {'PASS' if report.passed else 'FAIL'}"]
    for check in report.checks:
        mark = "PASS" if check.passed else "FAIL"
        lines.append(f"  [{mark}] {check.name}: {check.summary}")
    _emit(report.to_dict(), as_json=args.json, text="\n".join(lines))
    return 0 if report.passed else 1


def _cmd_run(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    config = load_config(repo_root)
    author_name = args.runner or config.default_author
    judge_name = args.judge or config.default_judge
    author_runner = build_runner(author_name)
    judge_runner = build_runner(judge_name)

    orch = Orchestrator(
        repo_root=repo_root,
        config=config,
        author_runner=author_runner,
        judge_runner=judge_runner,
    )
    state_file = orch.state_dir / f"{args.slug}.json"
    if not state_file.is_file():
        orch.init_run(
            slug=args.slug,
            track=Track(args.track),
            zone=args.zone,
        )

    state = orch.step(args.slug) if args.step else orch.run_until_pause(args.slug)
    text = f"Run '{state.slug}': status={state.status.value} phase={state.current_phase.value}"
    if state.escalation_reason:
        text += f" ({state.escalation_reason})"
    _emit(state.to_dict(), as_json=args.json, text=text)
    if state.status in (RunStatus.FAILED, RunStatus.ESCALATED):
        return 1
    return 0


def _cmd_zone(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    config = load_config(repo_root)
    paths = list(args.paths) if args.paths else changed_files(repo_root, base=args.base)
    zone = classify_paths(paths, config)
    _emit(
        {"zone": zone, "paths": paths},
        as_json=args.json,
        text=f"{zone} ({len(paths)} paths)",
    )
    return 0


def _cmd_metrics(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    config = load_config(repo_root)
    targets = _resolve_targets(repo_root, config, args.targets)
    rel_paths: list[str] = []
    for target in targets:
        try:
            rel_paths.append(target.resolve().relative_to(repo_root).as_posix())
        except ValueError:
            rel_paths.append(target.as_posix())
    zone: Zone = args.zone if args.zone is not None else classify_paths(rel_paths, config)
    coverage_path = Path(args.coverage_json) if args.coverage_json else None
    report = run_code_gate(
        repo_root=repo_root,
        targets=targets,
        zone=zone,
        config=config,
        run_mutation=args.mutate,
        run_linters=not args.no_lint,
        coverage_json=coverage_path,
    )
    lines = [f"Metrics (zone={report.zone}): {'PASS' if report.passed else 'FAIL'}"]
    for check in report.checks:
        mark = "PASS" if check.passed else "FAIL"
        lines.append(f"  [{mark}] {check.name}: {check.summary}")
    _emit(report.to_dict(), as_json=args.json, text="\n".join(lines))
    return 0 if report.passed else 1


def build_parser() -> argparse.ArgumentParser:
    """Construct the ``gateflow`` CLI argument parser."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo-root",
        default=argparse.SUPPRESS,
        help="Repository root containing gateflow.toml (defaults to cwd).",
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON output.",
    )

    parser = argparse.ArgumentParser(
        prog="gateflow",
        description="Phase-based agentic SDLC orchestrator and 3-layer quality gates.",
        parents=[common],
    )
    parser.set_defaults(repo_root=".", json=False)
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_init = subparsers.add_parser("init", parents=[common], help="Initialize a new run.")
    p_init.add_argument("slug", help="Unique run slug.")
    p_init.add_argument(
        "--track",
        choices=["feature", "bugfix"],
        default="feature",
        help="Workflow track.",
    )
    p_init.add_argument(
        "--zone",
        choices=["core", "supporting", "generic"],
        default="core",
        help="DDD risk zone.",
    )
    p_init.set_defaults(func=_cmd_init)

    p_status = subparsers.add_parser("status", parents=[common], help="Show run status.")
    p_status.add_argument("slug", help="Run slug.")
    p_status.set_defaults(func=_cmd_status)

    p_approve = subparsers.add_parser(
        "approve", parents=[common], help="Approve a human-in-the-loop phase."
    )
    p_approve.add_argument("slug", help="Run slug.")
    p_approve.add_argument(
        "--phase",
        choices=["enrich", "design"],
        required=True,
        help="Human gate phase to approve.",
    )
    p_approve.add_argument("--by", required=True, help="Approver identifier.")
    p_approve.set_defaults(func=_cmd_approve)

    p_gate = subparsers.add_parser(
        "gate", parents=[common], help="Run deterministic artifact or code quality gates."
    )
    p_gate.add_argument(
        "phase",
        choices=["enrich", "research", "design", "qa_plan", "plan", "qa_check", "all", "code"],
        help="Gate phase to evaluate.",
    )
    p_gate.add_argument("--slug", default=None, help="Optional run slug for work_dir & approval.")
    p_gate.add_argument("--targets", nargs="*", default=[], help="Target paths for code gate.")
    p_gate.add_argument("--junit", default=None, help="JUnit XML path for qa_check gate.")
    p_gate.add_argument("--coverage-json", default=None, help="Coverage JSON path.")
    p_gate.add_argument(
        "--mutate",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Enable or disable mutation testing on code gate.",
    )
    p_gate.add_argument("--no-lint", action="store_true", help="Skip ruff/mypy checks.")
    p_gate.set_defaults(func=_cmd_gate)

    p_run = subparsers.add_parser("run", parents=[common], help="Execute orchestrator phases.")
    p_run.add_argument("slug", help="Run slug.")
    p_run.add_argument(
        "--track",
        choices=["feature", "bugfix"],
        default="feature",
        help="Workflow track if initializing.",
    )
    p_run.add_argument(
        "--zone",
        choices=["core", "supporting", "generic"],
        default="core",
        help="DDD risk zone if initializing.",
    )
    p_run.add_argument(
        "--runner",
        choices=["mock", "claude", "codex"],
        default=None,
        help="Author agent runner.",
    )
    p_run.add_argument(
        "--judge",
        choices=["mock", "claude", "codex"],
        default=None,
        help="Judge agent runner.",
    )
    p_run.add_argument("--step", action="store_true", help="Execute only one phase.")
    p_run.set_defaults(func=_cmd_run)

    p_zone = subparsers.add_parser("zone", parents=[common], help="Classify paths into DDD zones.")
    p_zone.add_argument("paths", nargs="*", help="Paths to classify (defaults to git changed).")
    p_zone.add_argument("--base", default="main", help="Git base branch for diff detection.")
    p_zone.set_defaults(func=_cmd_zone)

    p_metrics = subparsers.add_parser(
        "metrics", parents=[common], help="Run Layer 1 code metrics gate."
    )
    p_metrics.add_argument("--targets", nargs="*", default=[], help="Target Python paths.")
    p_metrics.add_argument(
        "--zone",
        choices=["core", "supporting", "generic"],
        default=None,
        help="Override DDD zone instead of auto-classifying targets.",
    )
    p_metrics.add_argument(
        "--mutate",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Enable or disable mutation testing.",
    )
    p_metrics.add_argument("--no-lint", action="store_true", help="Skip ruff/mypy checks.")
    p_metrics.add_argument("--coverage-json", default=None, help="Coverage JSON path.")
    p_metrics.set_defaults(func=_cmd_metrics)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``gateflow`` CLI."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        handler = args.func
        return int(handler(args))
    except (FileNotFoundError, FileExistsError, ValueError, CrossVendorPolicyError) as exc:
        if getattr(args, "json", False):
            sys.stdout.write(json.dumps({"error": str(exc)}, indent=2) + "\n")
        else:
            sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
