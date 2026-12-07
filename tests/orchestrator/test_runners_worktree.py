"""Unit tests for agent runners, judge verdict parser, and git worktree helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from gateflow.orchestrator.runners import (
    AntigravityCliRunner,
    CodexCliRunner,
    MockRunner,
    RunnerRequest,
    parse_judge_verdict,
)
from gateflow.orchestrator.state import JudgeDecision, Phase
from gateflow.orchestrator.worktree import (
    WorktreeError,
    WorktreeInfo,
    build_create_worktree_command,
    build_list_worktrees_command,
    build_remove_worktree_command,
    create_worktree,
    list_worktrees,
    parse_worktree_list_porcelain,
    remove_worktree,
)


def test_antigravity_and_codex_command_formatting(tmp_path: Path) -> None:
    req_rw = RunnerRequest(
        phase=Phase.CODE,
        prompt="implement feature",
        work_dir=tmp_path / "work",
        repo_root=tmp_path,
        read_only=False,
        role="author",
    )
    req_ro = RunnerRequest(
        phase=Phase.CODE,
        prompt="review feature",
        work_dir=tmp_path / "work",
        repo_root=tmp_path,
        read_only=True,
        role="judge",
    )

    agy = AntigravityCliRunner(model="gemini-4-neon-high", effort="high")
    assert agy.vendor == "antigravity"
    assert agy.build_command(req_rw) == [
        "agy",
        "-p",
        "implement feature",
        "--output-format",
        "text",
        "--model",
        "gemini-4-neon-high",
        "--effort",
        "high",
        "--mode",
        "auto",
        "--sandbox",
    ]
    assert agy.build_command(req_ro) == [
        "agy",
        "-p",
        "review feature",
        "--output-format",
        "text",
        "--model",
        "gemini-4-neon-high",
        "--effort",
        "high",
        "--mode",
        "plan",
    ]

    codex = CodexCliRunner(model="gpt-6.2-sol", reasoning_effort="high")
    assert codex.vendor == "codex"
    assert codex.build_command(req_rw) == [
        "codex",
        "exec",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "-C",
        str(tmp_path),
        "-m",
        "gpt-6.2-sol",
        "-c",
        'model_reasoning_effort="high"',
        "implement feature",
    ]
    assert codex.build_command(req_ro) == [
        "codex",
        "exec",
        "--ephemeral",
        "--sandbox",
        "read-only",
        "-C",
        str(tmp_path),
        "-m",
        "gpt-6.2-sol",
        "-c",
        'model_reasoning_effort="high"',
        "review feature",
    ]


def test_cli_runner_handles_missing_executable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def _raise_fnf(*_args: object, **_kwargs: object) -> object:
        raise FileNotFoundError("no such binary")

    monkeypatch.setattr(subprocess, "run", _raise_fnf)
    runner = AntigravityCliRunner(executable="missing-agy")
    res = runner.run(
        RunnerRequest(
            phase=Phase.ENRICH,
            prompt="hello",
            work_dir=tmp_path,
            repo_root=tmp_path,
        )
    )
    assert res.success is False
    assert res.exit_code == 127
    assert "not found" in res.output


def test_parse_judge_verdict_variants() -> None:
    d1, f1 = parse_judge_verdict('{"decision": "PASS", "findings": []}')
    assert d1 == JudgeDecision.PASS
    assert f1 == []

    fenced = (
        'Here is my review:\n```json\n{"decision": "FIX_REQUIRED", "findings": ["add test"]}\n```'
    )
    d2, f2 = parse_judge_verdict(fenced)
    assert d2 == JudgeDecision.FIX_REQUIRED
    assert f2 == ["add test"]

    embedded = (
        'Preamble text {"decision": "ARCHITECTURE_ESCALATION", '
        '"findings": ["fastapi imported in core"]} trailing text'
    )
    d3, f3 = parse_judge_verdict(embedded)
    assert d3 == JudgeDecision.ARCHITECTURE_ESCALATION
    assert f3 == ["fastapi imported in core"]

    with pytest.raises(ValueError):
        parse_judge_verdict("not json at all")
    with pytest.raises(ValueError):
        parse_judge_verdict('{"decision": "UNKNOWN", "findings": []}')


def test_mock_runner_records_requests_and_scripted_steps(tmp_path: Path) -> None:
    runner = MockRunner(
        scripted_outputs={
            (Phase.DESIGN, "judge"): [
                '{"decision": "FIX_REQUIRED", "findings": ["clarify error"]}',
                '{"decision": "PASS", "findings": []}',
            ]
        }
    )
    req = RunnerRequest(
        phase=Phase.DESIGN,
        prompt="review design",
        work_dir=tmp_path,
        repo_root=tmp_path,
        read_only=True,
        role="judge",
    )
    r1 = runner.run(req)
    r2 = runner.run(req)
    assert parse_judge_verdict(r1.output)[0] == JudgeDecision.FIX_REQUIRED
    assert parse_judge_verdict(r2.output)[0] == JudgeDecision.PASS
    assert len(runner.requests) == 2


def test_worktree_command_formatting_and_porcelain_parsing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    wt_path = tmp_path / ".gateflow" / "worktrees" / "feat-x"
    assert build_create_worktree_command(wt_path, "gateflow/feat-x", "main") == [
        "git",
        "worktree",
        "add",
        "-b",
        "gateflow/feat-x",
        str(wt_path),
        "main",
    ]
    assert build_remove_worktree_command(wt_path, force=True) == [
        "git",
        "worktree",
        "remove",
        "--force",
        str(wt_path),
    ]
    assert build_list_worktrees_command() == ["git", "worktree", "list", "--porcelain"]

    porcelain = (
        f"worktree {tmp_path}\n"
        "HEAD 1111111111111111111111111111111111111111\n"
        "branch refs/heads/main\n\n"
        f"worktree {wt_path}\n"
        "HEAD 2222222222222222222222222222222222222222\n"
        "detached\n"
    )
    parsed = parse_worktree_list_porcelain(porcelain)
    assert parsed == [
        WorktreeInfo(
            path=tmp_path,
            head="1111111111111111111111111111111111111111",
            branch="main",
        ),
        WorktreeInfo(
            path=wt_path,
            head="2222222222222222222222222222222222222222",
            branch=None,
        ),
    ]

    mock_run = MagicMock(
        side_effect=[
            subprocess.CompletedProcess(["git"], 0, stdout="", stderr=""),
            subprocess.CompletedProcess(["git"], 0, stdout=porcelain, stderr=""),
            subprocess.CompletedProcess(["git"], 0, stdout="", stderr=""),
            subprocess.CompletedProcess(["git"], 128, stdout="", stderr="cannot remove"),
        ]
    )
    monkeypatch.setattr(subprocess, "run", mock_run)

    created = create_worktree(tmp_path, Path(".gateflow/worktrees"), "feat-x", base_branch="main")
    assert created == wt_path
    listed = list_worktrees(tmp_path)
    assert len(listed) == 2
    remove_worktree(tmp_path, wt_path)
    with pytest.raises(WorktreeError):
        remove_worktree(tmp_path, wt_path)
