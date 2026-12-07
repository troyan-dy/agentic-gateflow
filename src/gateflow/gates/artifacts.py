"""Deterministic Layer-1 validation for SDLC phase markdown artifacts."""

from __future__ import annotations

import ast
import hashlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path

from gateflow.gates.models import CheckResult, GateReport, Zone

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_QA_ID_RE = re.compile(r"\bQA-\d+\b")
_TASK_HEADING_RE = re.compile(r"^###\s+Task\s+\d+:", re.MULTILINE)
_CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[[ xX]\]", re.MULTILINE)
_ARROW_MAP_RE = re.compile(r"\b(QA-\d+)\b\s*(?:->|→|=>)\s*`?([^\s`]+::[^\s`]+)`?")
_NODE_ID_RE = re.compile(r"`?([A-Za-z0-9_./\\-]+\.py::[A-Za-z0-9_.:[\]-]+)`?")
_ZONE_TOKEN_RE = re.compile(r"\b(core|supporting|generic)\b", re.IGNORECASE)

_PHASE_FILES: dict[str, str] = {
    "enrich": "01-enrich.md",
    "research": "02-research.md",
    "design": "03-design.md",
    "qa_plan": "04-qa-plan.md",
    "plan": "05-plan.md",
    "qa_check": "06-qa-check.md",
}


def artifact_sha256(path: Path) -> str:
    """Compute hex SHA-256 of ``path`` after normalizing CRLF line endings to LF."""
    normalized = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(normalized).hexdigest()


def _is_closing_fence(stripped: str, fence_char: str, fence_len: int) -> bool:
    return (
        len(stripped) >= fence_len
        and stripped.startswith(fence_char * fence_len)
        and stripped == fence_char * len(stripped)
    )


def _extract_sections(text: str) -> list[tuple[int, str, str]]:
    """Return ``(level, title, body)`` for markdown headings outside fenced code blocks."""
    lines = text.splitlines()
    sections: list[tuple[int, str, list[str]]] = []
    fence_char: str | None = None
    fence_len = 0

    for line in lines:
        stripped = line.strip()
        if fence_char is not None:
            if _is_closing_fence(stripped, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            if sections:
                sections[-1][2].append(line)
            continue

        fence_match = _FENCE_OPEN_RE.match(stripped)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            if sections:
                sections[-1][2].append(line)
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip().rstrip("#").strip()
            sections.append((level, title, []))
        elif sections:
            sections[-1][2].append(line)

    return [(lvl, title, "\n".join(body)) for lvl, title, body in sections]


def _extract_fenced_blocks(text: str) -> list[tuple[str, list[str]]]:
    """Return ``(language, body_lines)`` for each fenced code block in ``text``."""
    blocks: list[tuple[str, list[str]]] = []
    fence_char: str | None = None
    fence_len = 0
    current_lang = ""
    current_lines: list[str] = []

    for line in text.splitlines():
        stripped = line.strip()
        if fence_char is not None:
            if _is_closing_fence(stripped, fence_char, fence_len):
                blocks.append((current_lang, current_lines))
                fence_char = None
                fence_len = 0
                current_lang = ""
                current_lines = []
            else:
                current_lines.append(line)
            continue

        fence_match = _FENCE_OPEN_RE.match(stripped)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            info = fence_match.group(2).strip()
            current_lang = info.split()[0] if info else ""
            current_lines = []

    return blocks


def _find_section_body(sections: Sequence[tuple[int, str, str]], heading: str) -> str | None:
    target = heading.lower()
    for _lvl, title, body in sections:
        if title.lower() == target:
            return body
    return None


def _missing_headings(
    sections: Sequence[tuple[int, str, str]], required: Sequence[str]
) -> list[str]:
    present = {title.lower() for _, title, _ in sections}
    return [req for req in required if req.lower() not in present]


def _extract_qa_ids(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for match in _QA_ID_RE.finditer(text):
        seen.setdefault(match.group(0), None)
    return list(seen.keys())


def _normalize_rel_path(raw: str) -> str:
    norm = raw.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _check_enrich(work_dir: Path) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["enrich"]
    if not path.is_file():
        return [CheckResult("enrich_exists", False, f"Missing artifact: {path.name}")]

    text = path.read_text(encoding="utf-8")
    sections = _extract_sections(text)
    required = ("Goal", "Constraints", "Edge Cases", "DDD Zone", "Non-Goals")
    missing = _missing_headings(sections, required)
    results = [
        CheckResult(
            name="enrich_headings",
            passed=not missing,
            summary="All required enrich headings present"
            if not missing
            else f"Missing enrich headings: {', '.join(missing)}",
            details=tuple(f"Missing heading: {m}" for m in missing),
        )
    ]

    zone_body = _find_section_body(sections, "DDD Zone") or ""
    zone_match = _ZONE_TOKEN_RE.search(zone_body)
    detected = zone_match.group(1).lower() if zone_match else ""
    results.append(
        CheckResult(
            name="enrich_ddd_zone",
            passed=bool(zone_match),
            summary=f"Valid DDD Zone declared: {detected}"
            if zone_match
            else "Missing valid DDD Zone token (core|supporting|generic) under 'DDD Zone'",
            metrics={"detected_zone": detected} if detected else {},
        )
    )
    return results


def _check_research(work_dir: Path, repo_root: Path) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["research"]
    if not path.is_file():
        return [CheckResult("research_exists", False, f"Missing artifact: {path.name}")]

    text = path.read_text(encoding="utf-8")
    line_count = len(text.splitlines())
    sections = _extract_sections(text)
    required = ("Relevant Files", "ADR & Domain Terms", "Findings")
    missing = _missing_headings(sections, required)

    results: list[CheckResult] = [
        CheckResult(
            name="research_headings",
            passed=not missing,
            summary="All required research headings present"
            if not missing
            else f"Missing research headings: {', '.join(missing)}",
            details=tuple(f"Missing heading: {m}" for m in missing),
        ),
        CheckResult(
            name="research_line_limit",
            passed=line_count <= 250,
            summary=f"Research line count {line_count}/250",
            metrics={"lines": line_count, "max_lines": 250},
        ),
    ]

    rel_body = _find_section_body(sections, "Relevant Files") or ""
    cited = [_normalize_rel_path(m.group(1)) for m in _BACKTICK_RE.finditer(rel_body)]
    missing_files = [item for item in cited if not (repo_root / item).exists()]
    results.append(
        CheckResult(
            name="research_relevant_files",
            passed=not missing_files,
            summary=f"Verified {len(cited)} cited path(s) exist"
            if not missing_files
            else f"Missing {len(missing_files)} cited path(s) on disk",
            details=tuple(f"Path not found: {item}" for item in missing_files),
            metrics={"cited_count": len(cited), "missing_count": len(missing_files)},
        )
    )
    return results


def _check_design(work_dir: Path, approval_hash: str | None) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["design"]
    if not path.is_file():
        return [CheckResult("design_exists", False, f"Missing artifact: {path.name}")]

    text = path.read_text(encoding="utf-8")
    line_count = len(text.splitlines())
    sections = _extract_sections(text)
    blocks = _extract_fenced_blocks(text)
    required = ("Public API / Contract", "Diagrams", "ADR Alignment", "Non-Goals")
    missing = _missing_headings(sections, required)
    has_mermaid = any(lang.lower() == "mermaid" and len(body) > 0 for lang, body in blocks)

    results: list[CheckResult] = [
        CheckResult(
            name="design_headings",
            passed=not missing,
            summary="All required design headings present"
            if not missing
            else f"Missing design headings: {', '.join(missing)}",
            details=tuple(f"Missing heading: {m}" for m in missing),
        ),
        CheckResult(
            name="design_mermaid",
            passed=has_mermaid,
            summary="Mermaid diagram block found"
            if has_mermaid
            else "Missing non-empty ```mermaid diagram block",
        ),
        CheckResult(
            name="design_line_limit",
            passed=line_count <= 300,
            summary=f"Design line count {line_count}/300",
            metrics={"lines": line_count, "max_lines": 300},
        ),
    ]

    if approval_hash is not None:
        actual_hash = artifact_sha256(path)
        matches = actual_hash == approval_hash
        results.append(
            CheckResult(
                name="design_approval_hash",
                passed=matches,
                summary="Design SHA-256 matches approved hash"
                if matches
                else "Design SHA-256 mismatch (artifact modified after approval)",
                details=() if matches else (f"expected={approval_hash}", f"actual={actual_hash}"),
                metrics={"actual_sha256": actual_hash},
            )
        )
    return results


def _check_qa_plan(work_dir: Path) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["qa_plan"]
    if not path.is_file():
        return [CheckResult("qa_plan_exists", False, f"Missing artifact: {path.name}")]

    text = path.read_text(encoding="utf-8")
    qa_ids = _extract_qa_ids(text)
    blocks = _extract_fenced_blocks(text)
    has_python = any(lang.lower() in {"python", "py"} for lang, _ in blocks)

    required_tags = ("happy-path", "error", "edge-case")
    missing_tags = [
        tag
        for tag in required_tags
        if re.search(rf"\b{re.escape(tag)}\b", text, re.IGNORECASE) is None
    ]

    return [
        CheckResult(
            name="qa_plan_scenarios",
            passed=len(qa_ids) >= 3,
            summary=f"Found {len(qa_ids)} QA scenarios (minimum 3)",
            metrics={"scenario_count": len(qa_ids)},
        ),
        CheckResult(
            name="qa_plan_tags",
            passed=not missing_tags,
            summary="All required scenario tags present (happy-path, error, edge-case)"
            if not missing_tags
            else f"Missing QA tags: {', '.join(missing_tags)}",
            details=tuple(f"Missing tag: {tag}" for tag in missing_tags),
        ),
        CheckResult(
            name="qa_plan_no_python",
            passed=not has_python,
            summary="No ```python code blocks in QA plan"
            if not has_python
            else "Forbidden ```python fenced block found in 04-qa-plan.md",
        ),
    ]


def _check_plan(work_dir: Path) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["plan"]
    if not path.is_file():
        return [CheckResult("plan_exists", False, f"Missing artifact: {path.name}")]

    text = path.read_text(encoding="utf-8")
    sections = _extract_sections(text)
    task_sections = [
        (title, body)
        for _lvl, title, body in sections
        if _TASK_HEADING_RE.match(f"### {title}") is not None
    ]
    tasks_without_checkbox = [
        title for title, body in task_sections if _CHECKBOX_RE.search(body) is None
    ]
    has_valid_tasks = len(task_sections) >= 1 and not tasks_without_checkbox

    results: list[CheckResult] = [
        CheckResult(
            name="plan_tasks",
            passed=has_valid_tasks,
            summary=f"Found {len(task_sections)} task section(s) with checkboxes"
            if has_valid_tasks
            else "Missing '### Task N:' sections or task checkboxes (- [ ] / - [x])",
            details=tuple(f"Task missing checkbox: {title}" for title in tasks_without_checkbox),
            metrics={"task_count": len(task_sections)},
        )
    ]

    qa_plan_path = work_dir / _PHASE_FILES["qa_plan"]
    if not qa_plan_path.is_file():
        results.append(
            CheckResult(
                name="plan_qa_references",
                passed=False,
                summary="Cannot verify QA-XX references: 04-qa-plan.md is missing",
            )
        )
    else:
        qa_plan_ids = set(_extract_qa_ids(qa_plan_path.read_text(encoding="utf-8")))
        plan_qa_ids = set(_extract_qa_ids(text))
        matched = sorted(qa_plan_ids & plan_qa_ids)
        results.append(
            CheckResult(
                name="plan_qa_references",
                passed=len(matched) >= 1,
                summary=f"Referenced {len(matched)} QA ID(s) from 04-qa-plan.md"
                if matched
                else "Plan does not reference any QA-XX ID from 04-qa-plan.md",
                metrics={"referenced_qa_count": len(matched)},
            )
        )

    blocks = _extract_fenced_blocks(text)
    oversized = [
        f"Code block #{idx + 1} has {len(body)} lines (max 20)"
        for idx, (_lang, body) in enumerate(blocks)
        if len(body) > 20
    ]
    results.append(
        CheckResult(
            name="plan_code_block_limit",
            passed=not oversized,
            summary="All code blocks <= 20 lines"
            if not oversized
            else f"{len(oversized)} code block(s) exceed 20 lines",
            details=tuple(oversized),
        )
    )
    return results


def _parse_qa_mappings(text: str) -> dict[str, list[str]]:
    """Parse QA-XX -> tests/...::test_... mappings from markdown tables or arrow lines."""
    mappings: dict[str, list[str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        arrow_match = _ARROW_MAP_RE.search(line)
        if arrow_match:
            qa_id = arrow_match.group(1)
            node_id = _normalize_rel_path(arrow_match.group(2))
            mappings.setdefault(qa_id, [])
            if node_id not in mappings[qa_id]:
                mappings[qa_id].append(node_id)
            continue

        if line.startswith("|"):
            qa_match = _QA_ID_RE.search(line)
            node_match = _NODE_ID_RE.search(line)
            if qa_match and node_match:
                qa_id = qa_match.group(0)
                node_id = _normalize_rel_path(node_match.group(1))
                mappings.setdefault(qa_id, [])
                if node_id not in mappings[qa_id]:
                    mappings[qa_id].append(node_id)

    return mappings


def _verify_test_node_exists(repo_root: Path, node_id: str) -> str | None:
    """Return error description if ``node_id`` does not resolve to an AST test function."""
    parts = node_id.split("::")
    if len(parts) not in (2, 3):
        return f"Invalid pytest node ID format: {node_id}"

    file_rel = _normalize_rel_path(parts[0])
    test_file = repo_root / file_rel
    if not test_file.is_file():
        return f"Mapped test file missing: {file_rel}"

    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
    except SyntaxError as exc:
        return f"Syntax error parsing {file_rel}: {exc}"

    raw_func = parts[-1]
    func_name = raw_func.split("[", 1)[0]

    if len(parts) == 2:
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == func_name:
                return None
        return f"Test function '{func_name}' not found in {file_rel}"

    class_name = parts[1]
    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef) and stmt.name == class_name:
            for item in stmt.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == func_name
                ):
                    return None
            return f"Test method '{class_name}.{func_name}' not found in {file_rel}"
    return f"Test class '{class_name}' not found in {file_rel}"


def _verify_junit_results(junit_xml: Path, node_ids: Sequence[str]) -> tuple[bool, list[str]]:
    """Verify every mapped pytest node ID is present and PASSED in JUnit XML."""
    if not junit_xml.is_file():
        return False, [f"JUnit XML file not found: {junit_xml}"]

    try:
        tree = ET.parse(junit_xml)  # noqa: S314
    except ET.ParseError as exc:
        return False, [f"Invalid JUnit XML ({junit_xml}): {exc}"]

    root = tree.getroot()
    cases: dict[tuple[str, str], list[str]] = {}
    for tc in root.iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        status = "passed"
        if tc.find("failure") is not None:
            status = "failed"
        elif tc.find("error") is not None:
            status = "error"
        elif tc.find("skipped") is not None:
            status = "skipped"
        cases.setdefault((classname, name), []).append(status)

    failures: list[str] = []
    for node_id in node_ids:
        parts = node_id.split("::")
        if len(parts) not in (2, 3):
            failures.append(f"Invalid node ID for JUnit lookup: {node_id}")
            continue
        file_rel = _normalize_rel_path(parts[0])
        mod_dotted = file_rel.removesuffix(".py").replace("/", ".")
        expected_class = f"{mod_dotted}.{parts[1]}" if len(parts) == 3 else mod_dotted
        func_name = parts[-1].split("[", 1)[0]

        # Match exact classname, or leaf module name when test directory lacks __init__.py
        leaf_class = f"{Path(file_rel).stem}.{parts[1]}" if len(parts) == 3 else Path(file_rel).stem
        matched_statuses: list[str] = []
        for (cls_name, tc_name), statuses in cases.items():
            cls_matches = cls_name == expected_class or cls_name == leaf_class
            name_matches = tc_name == func_name or tc_name.startswith(f"{func_name}[")
            if cls_matches and name_matches:
                matched_statuses.extend(statuses)

        if not matched_statuses:
            failures.append(f"Test not found in JUnit XML: {node_id}")
        elif any(st != "passed" for st in matched_statuses):
            bad = ", ".join(st for st in matched_statuses if st != "passed")
            failures.append(f"Test did not pass in JUnit XML ({bad}): {node_id}")

    return len(failures) == 0, failures


def _check_qa_check(work_dir: Path, repo_root: Path, junit_xml: Path | None) -> list[CheckResult]:
    path = work_dir / _PHASE_FILES["qa_check"]
    if not path.is_file():
        return [CheckResult("qa_check_exists", False, f"Missing artifact: {path.name}")]

    qa_plan_path = work_dir / _PHASE_FILES["qa_plan"]
    if not qa_plan_path.is_file():
        return [
            CheckResult(
                name="qa_check_plan_exists",
                passed=False,
                summary="Cannot verify QA coverage: 04-qa-plan.md is missing",
            )
        ]

    expected_qa_ids = _extract_qa_ids(qa_plan_path.read_text(encoding="utf-8"))
    mappings = _parse_qa_mappings(path.read_text(encoding="utf-8"))

    unmapped = [qa_id for qa_id in expected_qa_ids if qa_id not in mappings]
    results: list[CheckResult] = [
        CheckResult(
            name="qa_check_completeness",
            passed=bool(expected_qa_ids) and not unmapped,
            summary=f"All {len(expected_qa_ids)} QA scenarios mapped"
            if expected_qa_ids and not unmapped
            else f"Unmapped QA scenarios: {', '.join(unmapped) or 'none found in 04-qa-plan.md'}",
            details=tuple(f"Missing mapping for {qa_id}" for qa_id in unmapped),
            metrics={"expected_qa_count": len(expected_qa_ids), "mapped_count": len(mappings)},
        )
    ]

    all_nodes: list[str] = []
    for node_list in mappings.values():
        for node in node_list:
            if node not in all_nodes:
                all_nodes.append(node)

    disk_errors = [
        err for node in all_nodes if (err := _verify_test_node_exists(repo_root, node)) is not None
    ]
    empty_detail = () if all_nodes else ("No mappings found",)
    results.append(
        CheckResult(
            name="qa_check_tests_exist",
            passed=bool(all_nodes) and not disk_errors,
            summary=f"Verified {len(all_nodes)} mapped test node(s) on disk"
            if all_nodes and not disk_errors
            else "Mapped test verification failed",
            details=tuple(disk_errors) if disk_errors else empty_detail,
            metrics={"mapped_test_count": len(all_nodes)},
        )
    )

    if junit_xml is not None:
        junit_ok, junit_errors = _verify_junit_results(junit_xml, all_nodes)
        results.append(
            CheckResult(
                name="qa_check_junit_xml",
                passed=junit_ok,
                summary=f"All {len(all_nodes)} mapped test(s) passed in JUnit XML"
                if junit_ok
                else "JUnit XML test verification failed",
                details=tuple(junit_errors),
            )
        )

    return results


def _run_single_phase(
    phase: str,
    work_dir: Path,
    repo_root: Path,
    approval_hash: str | None,
    junit_xml: Path | None,
) -> list[CheckResult]:
    if phase == "enrich":
        return _check_enrich(work_dir)
    if phase == "research":
        return _check_research(work_dir, repo_root)
    if phase == "design":
        return _check_design(work_dir, approval_hash)
    if phase == "qa_plan":
        return _check_qa_plan(work_dir)
    if phase == "plan":
        return _check_plan(work_dir)
    if phase == "qa_check":
        return _check_qa_check(work_dir, repo_root, junit_xml)
    return [
        CheckResult(
            name="unknown_phase",
            passed=False,
            summary=f"Unsupported artifact gate phase: {phase}",
        )
    ]


def run_phase_artifact_gate(
    phase: str,
    work_dir: Path,
    repo_root: Path,
    zone: Zone = "core",
    approval_hash: str | None = None,
    junit_xml: Path | None = None,
) -> GateReport:
    """Validate SDLC markdown artifacts for ``phase`` (or ``'all'``) in ``work_dir``."""
    checks: list[CheckResult] = []
    if phase == "all":
        for sub_phase in ("enrich", "research", "design", "qa_plan", "plan", "qa_check"):
            checks.extend(
                _run_single_phase(
                    sub_phase,
                    work_dir=work_dir,
                    repo_root=repo_root,
                    approval_hash=approval_hash if sub_phase == "design" else None,
                    junit_xml=junit_xml if sub_phase == "qa_check" else None,
                )
            )
    else:
        checks.extend(
            _run_single_phase(
                phase,
                work_dir=work_dir,
                repo_root=repo_root,
                approval_hash=approval_hash,
                junit_xml=junit_xml,
            )
        )

    passed = bool(checks) and all(check.passed for check in checks)
    return GateReport(
        phase=phase,
        zone=zone,
        passed=passed,
        checks=tuple(checks),
    )
