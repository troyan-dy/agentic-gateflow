"""Unit tests for Antigravity hooks.json handler (scripts/agy_hook.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import agy_hook


def test_pre_tool_use_blocks_no_verify_and_unapproved_core_edits(tmp_path: Path) -> None:
    runs_dir = tmp_path / ".gateflow" / "runs"
    runs_dir.mkdir(parents=True)
    (runs_dir / "feat-a.json").write_text(
        json.dumps(
            {"slug": "feat-a", "track": "feature", "status": "in_progress", "approvals": {}}
        ),
        encoding="utf-8",
    )

    # Blocks --no-verify
    res_cmd = agy_hook.handle_pre_tool_use(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git commit --no-verify -m wip"},
            },
        },
        tmp_path,
    )
    assert res_cmd["decision"] == "deny"

    # Blocks core edit while active feature lacks design approval
    res_edit = agy_hook.handle_pre_tool_use(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {
                "name": "edit_file",
                "args": {"Path": str(tmp_path / "src" / "app" / "core" / "models.py")},
            },
        },
        tmp_path,
    )
    assert res_edit["decision"] == "deny"

    # Allows after design approval is recorded
    (runs_dir / "feat-a.json").write_text(
        json.dumps(
            {
                "slug": "feat-a",
                "track": "feature",
                "status": "in_progress",
                "approvals": {"design": {"artifact_sha256": "abc"}},
            }
        ),
        encoding="utf-8",
    )
    res_ok = agy_hook.handle_pre_tool_use(
        {
            "hookEventName": "PreToolUse",
            "toolCall": {
                "name": "edit_file",
                "args": {"Path": "src/app/core/models.py"},
            },
        },
        tmp_path,
    )
    assert res_ok == {"decision": "allow"}


def test_stop_hook_respects_continuation_and_reports_metrics_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Already continuing from a Stop hook -> must not loop infinitely
    assert agy_hook.handle_stop({"continuationActive": True}, tmp_path) == {}

    # Changed Python files + failing metrics -> returns decision="continue"
    monkeypatch.setattr(agy_hook, "_changed_python_files", lambda _r: ["src/app/core/models.py"])
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            ["uv"], 1, stdout="Metrics (zone=core): FAIL", stderr=""
        ),
    )
    res_fail = agy_hook.handle_stop({"terminationReason": "NO_TOOL_CALL"}, tmp_path)
    assert res_fail["decision"] == "continue"
    assert "Metrics (zone=core): FAIL" in res_fail["reason"]

    # Passing metrics -> returns {}
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(["uv"], 0, stdout="PASS", stderr=""),
    )
    assert agy_hook.handle_stop({"terminationReason": "NO_TOOL_CALL"}, tmp_path) == {}


def test_agy_hook_cli_always_exits_zero_with_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "gateflow.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    payload = json.dumps(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit --no-verify"}},
        }
    )

    class _FakeStdin:
        def isatty(self) -> bool:
            return False

        def read(self) -> str:
            return payload

    monkeypatch.setattr(sys, "stdin", _FakeStdin())
    rc = agy_hook.main(["pre-tool-use"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["decision"] == "deny"
