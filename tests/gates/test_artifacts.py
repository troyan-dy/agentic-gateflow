"""Tests for deterministic SDLC phase artifact gates and tamper detection."""

from __future__ import annotations

from pathlib import Path

from gateflow.gates.artifacts import artifact_sha256, run_phase_artifact_gate


def _write_valid_work_dir(repo_root: Path, work_dir: Path) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    (repo_root / "src" / "app" / "core").mkdir(parents=True, exist_ok=True)
    (repo_root / "src" / "app" / "core" / "models.py").write_text(
        "class Order:\n    pass\n", encoding="utf-8"
    )
    (repo_root / "tests" / "app").mkdir(parents=True, exist_ok=True)
    (repo_root / "tests" / "app" / "test_refund.py").write_text(
        "def test_happy():\n    assert True\n\n"
        "def test_err():\n    assert True\n\n"
        "class TestEdge:\n"
        "    def test_edge_case(self):\n        assert True\n",
        encoding="utf-8",
    )

    (work_dir / "01-enrich.md").write_text(
        "## Goal\nRefund policy\n\n"
        "## Constraints\nPure Python\n\n"
        "## Edge Cases\nExpired window\n\n"
        "## DDD Zone\ncore\n\n"
        "## Non-Goals\nUI\n",
        encoding="utf-8",
    )
    (work_dir / "02-research.md").write_text(
        "## Relevant Files\n- `src\\app\\core\\models.py`\n\n"
        "## ADR & Domain Terms\nOrder, Money\n\n"
        "## Findings\nClean domain.\n",
        encoding="utf-8",
    )
    (work_dir / "03-design.md").write_text(
        "## Public API / Contract\n`refund()`\n\n"
        "## Diagrams\n```mermaid\nsequenceDiagram\n  A->>B: refund\n```\n\n"
        "## ADR Alignment\nADR-0001\n\n"
        "## Non-Goals\nBatch refunds\n",
        encoding="utf-8",
    )
    (work_dir / "04-qa-plan.md").write_text(
        "- QA-01 [happy-path]: full refund\n"
        "- QA-02 [error]: over limit\n"
        "- QA-03 [edge-case]: boundary day 30\n",
        encoding="utf-8",
    )
    (work_dir / "05-plan.md").write_text(
        "### Task 1: Implement refund\n- [x] Validate QA-01 and QA-02\n```text\nshort block\n```\n",
        encoding="utf-8",
    )
    (work_dir / "06-qa-check.md").write_text(
        "| QA ID | Test |\n"
        "| --- | --- |\n"
        "| QA-01 | `tests/app/test_refund.py::test_happy` |\n"
        "| QA-02 | `tests/app/test_refund.py::test_err` |\n"
        "QA-03 -> tests/app/test_refund.py::TestEdge::test_edge_case\n",
        encoding="utf-8",
    )


def test_artifact_sha256_normalizes_crlf_and_lf(tmp_path: Path) -> None:
    lf_file = tmp_path / "lf.md"
    crlf_file = tmp_path / "crlf.md"
    lf_file.write_bytes(b"# Title\nLine 1\nLine 2\n")
    crlf_file.write_bytes(b"# Title\r\nLine 1\r\nLine 2\r\n")
    assert artifact_sha256(lf_file) == artifact_sha256(crlf_file)


def test_run_phase_artifact_gate_all_passes(tmp_path: Path) -> None:
    work_dir = tmp_path / "docs" / "work" / "feat"
    _write_valid_work_dir(tmp_path, work_dir)
    approval_hash = artifact_sha256(work_dir / "03-design.md")

    junit_xml = tmp_path / "junit.xml"
    junit_xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuites><testsuite>"
        '<testcase classname="tests.app.test_refund" name="test_happy" />'
        '<testcase classname="tests.app.test_refund" name="test_err" />'
        '<testcase classname="tests.app.test_refund.TestEdge" name="test_edge_case" />'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    report = run_phase_artifact_gate(
        phase="all",
        work_dir=work_dir,
        repo_root=tmp_path,
        zone="core",
        approval_hash=approval_hash,
        junit_xml=junit_xml,
    )
    assert report.passed is True
    assert report.phase == "all"
    serialized = report.to_dict()
    assert serialized["passed"] is True
    assert isinstance(serialized["checks"], list)


def test_enrich_fails_on_invalid_zone_and_missing_heading(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "01-enrich.md").write_text(
        "## Goal\nX\n## DDD Zone\ninvalid_zone\n",
        encoding="utf-8",
    )
    report = run_phase_artifact_gate("enrich", work_dir, tmp_path)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "enrich_headings" in failed_names
    assert "enrich_ddd_zone" in failed_names


def test_research_fails_on_missing_cited_file_and_line_limit(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    filler = "\n".join(f"line {i}" for i in range(260))
    (work_dir / "02-research.md").write_text(
        "## Relevant Files\n- `src/does_not_exist.py`\n"
        "## ADR & Domain Terms\nTerm\n"
        f"## Findings\n{filler}\n",
        encoding="utf-8",
    )
    report = run_phase_artifact_gate("research", work_dir, tmp_path)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "research_relevant_files" in failed_names
    assert "research_line_limit" in failed_names


def test_design_tamper_detection_and_missing_mermaid(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    _write_valid_work_dir(tmp_path, work_dir)
    approved_hash = artifact_sha256(work_dir / "03-design.md")

    # Tamper with approved design document
    design_path = work_dir / "03-design.md"
    design_path.write_text(
        design_path.read_text(encoding="utf-8").replace("```mermaid", "```text"),
        encoding="utf-8",
    )
    report = run_phase_artifact_gate("design", work_dir, tmp_path, approval_hash=approved_hash)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "design_approval_hash" in failed_names
    assert "design_mermaid" in failed_names


def test_qa_plan_forbids_python_blocks_and_requires_tags(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "04-qa-plan.md").write_text(
        "- QA-01 [happy-path]\n- QA-02 [happy-path]\n```python\nassert 1\n```\n",
        encoding="utf-8",
    )
    report = run_phase_artifact_gate("qa_plan", work_dir, tmp_path)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "qa_plan_scenarios" in failed_names
    assert "qa_plan_tags" in failed_names
    assert "qa_plan_no_python" in failed_names


def test_plan_rejects_oversized_code_block_and_unreferenced_qa(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    _write_valid_work_dir(tmp_path, work_dir)
    big_block = "\n".join(f"x = {i}" for i in range(25))
    (work_dir / "05-plan.md").write_text(
        f"### Task 1: Build\nNo checkboxes or QA ref\n```text\n{big_block}\n```\n",
        encoding="utf-8",
    )
    report = run_phase_artifact_gate("plan", work_dir, tmp_path)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "plan_tasks" in failed_names
    assert "plan_qa_references" in failed_names
    assert "plan_code_block_limit" in failed_names


def test_qa_check_detects_dropped_qa_missing_func_and_failed_junit(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    _write_valid_work_dir(tmp_path, work_dir)
    # Drop QA-03 and point QA-02 at a non-existent test function
    (work_dir / "06-qa-check.md").write_text(
        "QA-01 -> tests/app/test_refund.py::test_happy\n"
        "QA-02 -> tests/app/test_refund.py::test_missing_fn\n",
        encoding="utf-8",
    )
    junit_xml = tmp_path / "junit.xml"
    junit_xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuites><testsuite>"
        '<testcase classname="tests.app.test_refund" name="test_happy">'
        '<failure message="boom">assert False</failure>'
        "</testcase>"
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    report = run_phase_artifact_gate("qa_check", work_dir, tmp_path, junit_xml=junit_xml)
    assert report.passed is False
    failed_names = {c.name for c in report.checks if not c.passed}
    assert "qa_check_completeness" in failed_names
    assert "qa_check_tests_exist" in failed_names
    assert "qa_check_junit_xml" in failed_names
