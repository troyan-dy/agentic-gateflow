"""Tests for architecture import checks, CRAP/coverage, cognitive complexity, and mutations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateflow.gates.metrics import (
    check_architecture_imports,
    check_cognitive_complexity,
    check_crap_and_coverage,
    check_mutations,
    compute_crap,
    parse_complexipy_json,
    parse_gremlins_console,
    parse_gremlins_json,
    run_code_gate,
)
from gateflow.gates.models import GateflowConfig, ZoneThresholds


def _make_config(
    *,
    min_coverage: float = 90.0,
    max_crap: float = 15.0,
    max_cognitive: int = 12,
    min_mutation: float = 70.0,
) -> GateflowConfig:
    thresholds = ZoneThresholds(
        min_coverage=min_coverage,
        max_crap=max_crap,
        max_cognitive_complexity=max_cognitive,
        min_mutation_score=min_mutation,
        require_human_pr_review=True,
    )
    return GateflowConfig(
        project_name="test-proj",
        default_branch="main",
        work_dir="docs/work",
        state_dir=".gateflow/runs",
        worktree_dir=".gateflow/worktrees",
        default_author="antigravity",
        default_judge="codex",
        require_cross_vendor=True,
        max_gate_retries=3,
        max_review_rounds=2,
        human_in_the_loop_phases=("enrich", "design"),
        judge_phases=("design", "qa_plan", "code", "qa_check"),
        core_paths=("src/app/core",),
        forbidden_core_imports=("fastapi", "pydantic", "app.supporting"),
        zones={"core": ("src/app/core/**",), "supporting": (), "generic": ()},
        thresholds={"core": thresholds, "supporting": thresholds, "generic": thresholds},
    )


def test_compute_crap_formula() -> None:
    assert compute_crap(1, 1.0) == pytest.approx(1.0)
    assert compute_crap(2, 0.0) == pytest.approx(6.0)
    assert compute_crap(10, 0.5) == pytest.approx(22.5)
    assert compute_crap(5, 1.5) == pytest.approx(5.0)


def test_check_architecture_imports_detects_forbidden_and_allows_pure(tmp_path: Path) -> None:
    core_dir = tmp_path / "src" / "app" / "core"
    core_dir.mkdir(parents=True)
    clean_file = core_dir / "models.py"
    clean_file.write_text("from dataclasses import dataclass\n", encoding="utf-8")

    cfg = _make_config()
    res_ok = check_architecture_imports(tmp_path, cfg)
    assert res_ok.passed is True

    bad_file = core_dir / "service.py"
    bad_file.write_text(
        "import fastapi\n"
        "from pydantic import BaseModel\n"
        "from app import supporting\n"
        "from ..supporting import api\n",
        encoding="utf-8",
    )
    res_fail = check_architecture_imports(tmp_path, cfg)
    assert res_fail.passed is False
    assert len(res_fail.details) == 4


def test_check_crap_and_coverage_with_synthetic_json(tmp_path: Path) -> None:
    core_dir = tmp_path / "src" / "app" / "core"
    core_dir.mkdir(parents=True)
    mod = core_dir / "calc.py"
    mod.write_text(
        "def branchy(a: int, b: int) -> int:\n"
        "    if a > 0:\n"
        "        if b > 0:\n"
        "            return a + b\n"
        "        return a\n"
        "    if b < 0:\n"
        "        return -b\n"
        "    return 0\n",
        encoding="utf-8",
    )

    cov_json = tmp_path / "cov.json"
    cov_json.write_text(
        json.dumps(
            {
                "files": {
                    "src\\app\\core\\calc.py": {
                        "summary": {
                            "covered_lines": 8,
                            "num_statements": 8,
                            "covered_branches": 6,
                            "num_branches": 6,
                            "percent_covered": 100.0,
                        },
                        "functions": {
                            "branchy": {
                                "start_line": 1,
                                "summary": {"percent_covered": 100.0},
                            }
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    cfg = _make_config(min_coverage=95.0, max_crap=15.0)
    res_ok = check_crap_and_coverage(tmp_path, [core_dir], "core", cfg, coverage_json=cov_json)
    assert res_ok.passed is True

    # Drop coverage so both min_coverage and CRAP fail (CC=4, cov=0.0 -> CRAP=20.0 > 15.0)
    cov_json.write_text(
        json.dumps(
            {
                "files": {
                    "src/app/core/calc.py": {
                        "executed_lines": [],
                        "missing_lines": [1, 2, 3, 4, 5, 6, 7, 8],
                        "summary": {
                            "covered_lines": 0,
                            "num_statements": 8,
                            "covered_branches": 0,
                            "num_branches": 6,
                            "percent_covered": 0.0,
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    res_fail = check_crap_and_coverage(tmp_path, [core_dir], "core", cfg, coverage_json=cov_json)
    assert res_fail.passed is False
    assert any("Coverage" in d for d in res_fail.details)
    assert any("CRAP=" in d for d in res_fail.details)


def test_parse_complexipy_json_pass_and_fail() -> None:
    sample = json.dumps(
        [
            {
                "complexity": 4,
                "file_name": "models.py",
                "function_name": "Order::refund",
                "line_start": 10,
                "path": "src\\app\\core\\models.py",
            }
        ]
    )
    assert parse_complexipy_json(sample, max_allowed=12).passed is True
    failed = parse_complexipy_json(sample, max_allowed=3)
    assert failed.passed is False
    assert "Order::refund" in failed.details[0]


def test_parse_gremlins_json_and_console() -> None:
    good = json.dumps(
        {
            "summary": {
                "total": 10,
                "zapped": 9,
                "survived": 1,
                "pardoned": 0,
                "percentage": 90.0,
            },
            "results": [
                {
                    "file_path": "src\\app\\core\\models.py",
                    "line_number": 12,
                    "status": "survived",
                    "description": "> to >=",
                }
            ],
        }
    )
    assert parse_gremlins_json(good, min_score=85.0).passed is True

    pardoned = json.dumps(
        {
            "summary": {
                "total": 10,
                "zapped": 9,
                "survived": 0,
                "pardoned": 1,
                "percentage": 90.0,
            },
            "results": [],
        }
    )
    assert parse_gremlins_json(pardoned, min_score=85.0).passed is False

    console_text = "Zapped: 8 gremlins (80%)\nSurvived: 2 gremlins\n"
    assert parse_gremlins_console(console_text, min_score=75.0).passed is True
    assert parse_gremlins_console(console_text, min_score=85.0).passed is False


def test_integration_real_complexipy_coverage_and_gremlins(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = ['tests']\npythonpath = ['src']\n"
        "[tool.coverage.run]\nbranch = true\n",
        encoding="utf-8",
    )
    core_dir = tmp_path / "src" / "app" / "core"
    core_dir.mkdir(parents=True)
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "__init__.py").write_text("", encoding="utf-8")
    target = core_dir / "logic.py"
    target.write_text(
        "def compute_score(a: int, b: int) -> int:\n"
        "    if a > 5:\n"
        "        return a + b\n"
        "    return a - b\n",
        encoding="utf-8",
    )
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_logic.py").write_text(
        "from app.core.logic import compute_score\n\n"
        "def test_compute_score() -> None:\n"
        "    assert compute_score(4, 2) == 2\n"
        "    assert compute_score(5, 2) == 3\n"
        "    assert compute_score(6, 2) == 8\n",
        encoding="utf-8",
    )

    cfg = _make_config(min_coverage=95.0, max_crap=15.0, max_cognitive=12, min_mutation=75.0)
    cx_res = check_cognitive_complexity(tmp_path, [target], "core", cfg)
    assert cx_res.passed is True

    cov_res = check_crap_and_coverage(tmp_path, [core_dir], "core", cfg, coverage_json=None)
    assert cov_res.passed is True

    mut_res = check_mutations(tmp_path, [target], "core", cfg)
    assert mut_res.passed is True

    report = run_code_gate(
        tmp_path,
        [core_dir],
        "core",
        cfg,
        run_mutation=False,
        run_linters=False,
    )
    assert report.passed is True
    assert report.phase == "code"
