"""Deterministic Layer-1 code quality metrics: imports, CRAP, coverage, complexity, mutations."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import radon.complexity as radon_cc

from gateflow.gates.models import CheckResult, GateflowConfig, GateReport, Zone

_GREMLIN_ZAPPED_RE = re.compile(r"Zapped:\s*(\d+)\s+gremlins\s+\((\d+(?:\.\d+)?)%\)")
_GREMLIN_SURVIVED_RE = re.compile(r"Survived:\s*(\d+)\s+gremlins")
_GREMLIN_PARDONED_RE = re.compile(r"Pardoned:\s*(\d+)\s+gremlins")


def compute_crap(cyclomatic_complexity: int, coverage_ratio: float) -> float:
    """Compute CRAP metric: ``cc**2 * (1 - cov)**3 + cc``."""
    cov = max(0.0, min(1.0, float(coverage_ratio)))
    cc = float(cyclomatic_complexity)
    return cc**2 * (1.0 - cov) ** 3 + cc


def _find_tool(name: str) -> str:
    """Resolve an executable in the active Python environment or PATH."""
    scripts_dir = Path(sys.executable).parent
    for suffix in (".exe", ""):
        candidate = scripts_dir / f"{name}{suffix}"
        if candidate.is_file():
            return str(candidate)
    resolved = shutil.which(name)
    return resolved if resolved is not None else name


def _expand_python_targets(repo_root: Path, targets: Sequence[Path]) -> list[Path]:
    """Expand file/directory target paths into sorted unique ``.py`` files."""
    found: dict[Path, Path] = {}
    for target in targets:
        path = target if target.is_absolute() else (repo_root / target)
        if path.is_dir():
            for py_file in sorted(path.rglob("*.py")):
                if "__pycache__" not in py_file.parts:
                    found.setdefault(py_file.resolve(), py_file)
        elif path.is_file() and path.suffix == ".py":
            found.setdefault(path.resolve(), path)
    return [found[key] for key in sorted(found)]


def _rel_posix(repo_root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _module_parts_for_file(rel_posix: str) -> list[str]:
    norm = rel_posix.removeprefix("src/")
    if norm.endswith("/__init__.py"):
        norm = norm[: -len("/__init__.py")]
        return [part for part in norm.split("/") if part]
    if norm == "__init__.py":
        return []
    if norm.endswith(".py"):
        norm = norm[: -len(".py")]
    parts = [part for part in norm.split("/") if part]
    return parts[:-1]


def _matches_forbidden(module_name: str, forbidden: Sequence[str]) -> str | None:
    for prefix in forbidden:
        if module_name == prefix or module_name.startswith(f"{prefix}."):
            return prefix
    return None


def check_architecture_imports(repo_root: Path, config: GateflowConfig) -> CheckResult:
    """AST-walk ``config.core_paths`` and reject imports matching ``forbidden_core_imports``."""
    target_paths = [Path(p) for p in config.core_paths]
    py_files = _expand_python_targets(repo_root, target_paths)
    violations: list[str] = []

    for py_file in py_files:
        rel = _rel_posix(repo_root, py_file)
        pkg_parts = _module_parts_for_file(rel)
        source = py_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            violations.append(f"{rel}:{exc.lineno or 1}: SyntaxError: {exc.msg}")
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    matched = _matches_forbidden(alias.name, config.forbidden_core_imports)
                    if matched is not None:
                        violations.append(
                            f"{rel}:{node.lineno}: import '{alias.name}' (forbidden: {matched})"
                        )
            elif isinstance(node, ast.ImportFrom):
                candidates: list[str] = []
                if node.level == 0:
                    if node.module:
                        candidates.append(node.module)
                        for alias in node.names:
                            candidates.append(f"{node.module}.{alias.name}")
                else:
                    up = node.level - 1
                    base_parts = pkg_parts[: len(pkg_parts) - up] if up <= len(pkg_parts) else []
                    if node.module:
                        base_mod = ".".join([*base_parts, node.module])
                        candidates.append(base_mod)
                        for alias in node.names:
                            candidates.append(f"{base_mod}.{alias.name}")
                    elif base_parts:
                        base_mod = ".".join(base_parts)
                        for alias in node.names:
                            candidates.append(f"{base_mod}.{alias.name}")

                reported: set[str] = set()
                for cand in candidates:
                    matched = _matches_forbidden(cand, config.forbidden_core_imports)
                    if matched is not None and matched not in reported:
                        reported.add(matched)
                        violations.append(
                            f"{rel}:{node.lineno}: from-import '{cand}' (forbidden: {matched})"
                        )

    return CheckResult(
        name="architecture_imports",
        passed=not violations,
        summary=f"Scanned {len(py_files)} core file(s); 0 forbidden imports"
        if not violations
        else f"Found {len(violations)} forbidden core import(s)",
        details=tuple(violations),
        metrics={"files_scanned": len(py_files), "violations": len(violations)},
    )


def _lookup_cov_entry(
    files_map: Mapping[str, object],
    repo_root: Path,
    py_file: Path,
) -> Mapping[str, object] | None:
    resolved_target = py_file.resolve()
    rel_target = _rel_posix(repo_root, py_file)
    for raw_key, raw_entry in files_map.items():
        if not isinstance(raw_entry, Mapping):
            continue
        norm_key = raw_key.replace("\\", "/")
        if norm_key == rel_target:
            return raw_entry
        key_path = Path(raw_key)
        candidate = key_path if key_path.is_absolute() else (repo_root / norm_key)
        if candidate.resolve() == resolved_target:
            return raw_entry
    return None


def _as_float_or_none(val: object) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _as_int_set(val: object) -> set[int]:
    if not isinstance(val, list):
        return set()
    return {item for item in val if isinstance(item, int) and not isinstance(item, bool)}


def _function_coverage_ratio(
    entry: Mapping[str, object] | None,
    fn_name: str,
    classname: str | None,
    lineno: int,
    endline: int,
    file_cov_ratio: float,
) -> float:
    if entry is None:
        return 0.0

    functions = entry.get("functions")
    if isinstance(functions, Mapping):
        qualified = f"{classname}.{fn_name}" if classname else fn_name
        fn_obj = functions.get(qualified) or functions.get(fn_name)
        if not isinstance(fn_obj, Mapping):
            for candidate in functions.values():
                if isinstance(candidate, Mapping) and candidate.get("start_line") == lineno:
                    fn_obj = candidate
                    break
        if isinstance(fn_obj, Mapping):
            summary = fn_obj.get("summary")
            if isinstance(summary, Mapping):
                pct = _as_float_or_none(summary.get("percent_covered"))
                if pct is not None:
                    return max(0.0, min(1.0, pct / 100.0))

    executed = _as_int_set(entry.get("executed_lines"))
    missing = _as_int_set(entry.get("missing_lines"))
    if executed or missing:
        line_range = set(range(lineno, endline + 1))
        exec_cnt = len(executed & line_range)
        miss_cnt = len(missing & line_range)
        if exec_cnt + miss_cnt > 0:
            return exec_cnt / (exec_cnt + miss_cnt)

    return file_cov_ratio


def _run_pytest_coverage(
    repo_root: Path,
    targets: Sequence[Path],
    cov_json_path: Path,
) -> subprocess.CompletedProcess[str]:
    cov_flags: list[str] = []
    for target in targets:
        abs_t = target if target.is_absolute() else (repo_root / target)
        try:
            cov_arg = abs_t.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            cov_arg = str(abs_t)
        cov_flags.append(f"--cov={cov_arg}")
    if not cov_flags:
        cov_flags.append("--cov=src")

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        *cov_flags,
        f"--cov-report=json:{cov_json_path}",
        "-q",
    ]
    return subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def check_crap_and_coverage(
    repo_root: Path,
    targets: Sequence[Path],
    zone: Zone,
    config: GateflowConfig,
    coverage_json: Path | None = None,
) -> CheckResult:
    """Check branch/line coverage and CRAP score across ``targets`` using radon + coverage.json."""
    thresholds = config.thresholds[zone]
    py_files = _expand_python_targets(repo_root, targets)
    if not py_files:
        return CheckResult(
            name="crap_and_coverage",
            passed=True,
            summary="No Python target files to analyze",
            metrics={"files_checked": 0},
        )

    if coverage_json is not None:
        if not coverage_json.is_file():
            return CheckResult(
                name="crap_and_coverage",
                passed=False,
                summary=f"Coverage JSON not found: {coverage_json}",
            )
        cov_data_raw: object = json.loads(coverage_json.read_text(encoding="utf-8"))
    else:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_json = Path(tmp_dir) / "coverage.json"
            proc = _run_pytest_coverage(repo_root, targets, tmp_json)
            if not tmp_json.is_file():
                output = (proc.stdout + "\n" + proc.stderr).strip()
                return CheckResult(
                    name="crap_and_coverage",
                    passed=False,
                    summary="pytest --cov failed to produce coverage JSON",
                    details=(output,) if output else (),
                )
            cov_data_raw = json.loads(tmp_json.read_text(encoding="utf-8"))

    if not isinstance(cov_data_raw, Mapping):
        return CheckResult(
            name="crap_and_coverage",
            passed=False,
            summary="Invalid coverage JSON structure",
        )

    files_map_obj = cov_data_raw.get("files", {})
    files_map: Mapping[str, object] = files_map_obj if isinstance(files_map_obj, Mapping) else {}

    total_numer = 0
    total_denom = 0
    fallback_pcts: list[float] = []
    crap_violations: list[str] = []
    max_crap_seen = 0.0
    fn_count = 0

    for py_file in py_files:
        rel = _rel_posix(repo_root, py_file)
        entry = _lookup_cov_entry(files_map, repo_root, py_file)
        file_cov_pct = 0.0
        if entry is not None:
            summary = entry.get("summary")
            if isinstance(summary, Mapping):
                pct = _as_float_or_none(summary.get("percent_covered"))
                cov_lines = summary.get("covered_lines")
                num_stmts = summary.get("num_statements")
                cov_branches = summary.get("covered_branches", 0)
                num_branches = summary.get("num_branches", 0)
                if (
                    isinstance(cov_lines, int)
                    and isinstance(num_stmts, int)
                    and isinstance(cov_branches, int)
                    and isinstance(num_branches, int)
                    and (num_stmts + num_branches) > 0
                ):
                    total_numer += cov_lines + cov_branches
                    total_denom += num_stmts + num_branches
                if pct is not None:
                    file_cov_pct = pct
                    fallback_pcts.append(pct)
        else:
            fallback_pcts.append(0.0)

        file_cov_ratio = max(0.0, min(1.0, file_cov_pct / 100.0))
        source = py_file.read_text(encoding="utf-8")
        blocks = radon_cc.cc_visit(source)
        for block in blocks:
            # Skip Class blocks; radon returns both Class and its inner Function blocks
            if hasattr(block, "methods"):
                continue
            fn_count += 1
            fn_name = str(getattr(block, "name", "<unknown>"))
            classname_raw = getattr(block, "classname", None)
            classname = str(classname_raw) if isinstance(classname_raw, str) else None
            lineno = int(getattr(block, "lineno", 1))
            endline = int(getattr(block, "endline", lineno))
            cc = int(getattr(block, "complexity", 1))

            fn_cov = _function_coverage_ratio(
                entry=entry,
                fn_name=fn_name,
                classname=classname,
                lineno=lineno,
                endline=endline,
                file_cov_ratio=file_cov_ratio,
            )
            crap = compute_crap(cc, fn_cov)
            max_crap_seen = max(max_crap_seen, crap)
            if crap > thresholds.max_crap:
                qual = f"{classname}.{fn_name}" if classname else fn_name
                crap_violations.append(
                    f"{rel}:{lineno} {qual}: CRAP={crap:.2f} > {thresholds.max_crap:.2f} "
                    f"(CC={cc}, cov={fn_cov * 100:.1f}%)"
                )

    if total_denom > 0:
        total_cov_pct = (total_numer / total_denom) * 100.0
    elif fallback_pcts:
        total_cov_pct = sum(fallback_pcts) / len(fallback_pcts)
    else:
        total_cov_pct = 100.0

    cov_ok = total_cov_pct >= thresholds.min_coverage
    details = list(crap_violations)
    if not cov_ok:
        details.insert(
            0,
            f"Coverage {total_cov_pct:.2f}% < minimum {thresholds.min_coverage:.2f}% "
            f"for zone '{zone}'",
        )

    passed = cov_ok and not crap_violations
    return CheckResult(
        name="crap_and_coverage",
        passed=passed,
        summary=(
            f"Coverage {total_cov_pct:.2f}% (min {thresholds.min_coverage:.2f}%), "
            f"max CRAP {max_crap_seen:.2f} (max {thresholds.max_crap:.2f})"
        ),
        details=tuple(details),
        metrics={
            "coverage_pct": round(total_cov_pct, 2),
            "min_coverage_threshold": thresholds.min_coverage,
            "max_crap": round(max_crap_seen, 2),
            "max_crap_threshold": thresholds.max_crap,
            "functions_checked": fn_count,
        },
    )


def parse_complexipy_json(raw_json: str, max_allowed: int) -> CheckResult:
    """Parse complexipy JSON report and enforce ``max_allowed`` cognitive complexity."""
    data: object = json.loads(raw_json)
    if not isinstance(data, list):
        return CheckResult(
            name="cognitive_complexity",
            passed=False,
            summary="Unexpected complexipy JSON format (expected list)",
        )

    violations: list[str] = []
    max_seen = 0
    fn_count = 0

    for item in data:
        if not isinstance(item, Mapping):
            continue
        fn_count += 1
        comp_raw = item.get("complexity", 0)
        complexity = int(comp_raw) if isinstance(comp_raw, (int, float)) else 0
        max_seen = max(max_seen, complexity)
        if complexity > max_allowed:
            file_path = str(item.get("path") or item.get("file_name") or "<unknown>").replace(
                "\\", "/"
            )
            func_name = str(item.get("function_name", "<unknown>"))
            line_start = item.get("line_start", "?")
            violations.append(
                f"{file_path}:{line_start} {func_name}: cognitive={complexity} > {max_allowed}"
            )

    passed = not violations
    return CheckResult(
        name="cognitive_complexity",
        passed=passed,
        summary=f"Max cognitive complexity {max_seen}/{max_allowed} across {fn_count} function(s)",
        details=tuple(violations),
        metrics={
            "max_cognitive_complexity": max_seen,
            "max_allowed": max_allowed,
            "functions_checked": fn_count,
        },
    )


def check_cognitive_complexity(
    repo_root: Path,
    targets: Sequence[Path],
    zone: Zone,
    config: GateflowConfig,
) -> CheckResult:
    """Run ``complexipy`` JSON analysis and enforce ``max_cognitive_complexity``."""
    max_allowed = config.thresholds[zone].max_cognitive_complexity
    py_files = _expand_python_targets(repo_root, targets)
    if not py_files:
        return CheckResult(
            name="cognitive_complexity",
            passed=True,
            summary="No Python target files to analyze",
            metrics={"functions_checked": 0, "max_allowed": max_allowed},
        )

    complexipy_exe = _find_tool("complexipy")
    with tempfile.TemporaryDirectory() as tmp_dir:
        out_json = Path(tmp_dir) / "complexipy.json"
        cmd = [
            complexipy_exe,
            *[str(p) for p in py_files],
            "--output-format",
            "json",
            "--output",
            str(out_json),
            "--max-complexity-allowed",
            str(max_allowed),
        ]
        proc = subprocess.run(
            cmd,
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if not out_json.is_file():
            output = (proc.stdout + "\n" + proc.stderr).strip()
            return CheckResult(
                name="cognitive_complexity",
                passed=False,
                summary="complexipy failed to produce JSON report",
                details=(output,) if output else (),
            )
        return parse_complexipy_json(out_json.read_text(encoding="utf-8"), max_allowed)


def parse_gremlins_json(raw_json: str, min_score: float) -> CheckResult:
    """Parse ``pytest-gremlins`` JSON report and enforce ``min_score`` and zero pardons."""
    data: object = json.loads(raw_json)
    if not isinstance(data, Mapping):
        return CheckResult(
            name="mutation_score",
            passed=False,
            summary="Unexpected gremlins JSON format",
        )

    summary_obj = data.get("summary")
    if not isinstance(summary_obj, Mapping):
        return CheckResult(
            name="mutation_score",
            passed=False,
            summary="Missing 'summary' in gremlins JSON report",
        )

    total = int(summary_obj.get("total", 0)) if isinstance(summary_obj.get("total"), int) else 0
    zapped = int(summary_obj.get("zapped", 0)) if isinstance(summary_obj.get("zapped"), int) else 0
    survived = (
        int(summary_obj.get("survived", 0)) if isinstance(summary_obj.get("survived"), int) else 0
    )
    pardoned = (
        int(summary_obj.get("pardoned", 0)) if isinstance(summary_obj.get("pardoned"), int) else 0
    )
    pct_raw = _as_float_or_none(summary_obj.get("percentage"))
    score = pct_raw if pct_raw is not None else ((zapped / total) * 100.0 if total > 0 else 100.0)

    survivors: list[str] = []
    if pardoned > 0:
        survivors.append(f"Pardoned gremlins detected: {pardoned} (strict-pardons=0)")
    results_obj = data.get("results")
    if isinstance(results_obj, list):
        for item in results_obj:
            if isinstance(item, Mapping) and item.get("status") == "survived":
                fpath = str(item.get("file_path", "<unknown>")).replace("\\", "/")
                line = item.get("line_number", "?")
                desc = item.get("description", "")
                survivors.append(f"Survived: {fpath}:{line} ({desc})")

    passed = pardoned == 0 and score >= min_score
    return CheckResult(
        name="mutation_score",
        passed=passed,
        summary=(
            f"Mutation score {score:.2f}% (min {min_score:.2f}%, "
            f"zapped={zapped}/{total}, survived={survived}, pardoned={pardoned})"
        ),
        details=tuple(survivors[:20]),
        metrics={
            "mutation_score": round(score, 2),
            "min_mutation_score": min_score,
            "total": total,
            "zapped": zapped,
            "survived": survived,
            "pardoned": pardoned,
        },
    )


def parse_gremlins_console(output: str, min_score: float) -> CheckResult:
    """Fallback parser for ``pytest-gremlins`` console output."""
    zapped_match = _GREMLIN_ZAPPED_RE.search(output)
    if zapped_match is None:
        return CheckResult(
            name="mutation_score",
            passed=False,
            summary="Could not parse pytest-gremlins mutation output",
            details=(output.strip(),) if output.strip() else (),
        )

    zapped = int(zapped_match.group(1))
    score = float(zapped_match.group(2))
    survived_match = _GREMLIN_SURVIVED_RE.search(output)
    survived = int(survived_match.group(1)) if survived_match else 0
    pardoned_match = _GREMLIN_PARDONED_RE.search(output)
    pardoned = int(pardoned_match.group(1)) if pardoned_match else 0
    passed = pardoned == 0 and score >= min_score
    return CheckResult(
        name="mutation_score",
        passed=passed,
        summary=(
            f"Mutation score {score:.2f}% (min {min_score:.2f}%, "
            f"zapped={zapped}, survived={survived}, pardoned={pardoned})"
        ),
        metrics={
            "mutation_score": round(score, 2),
            "min_mutation_score": min_score,
            "zapped": zapped,
            "survived": survived,
            "pardoned": pardoned,
        },
    )


def check_mutations(
    repo_root: Path,
    targets: Sequence[Path],
    zone: Zone,
    config: GateflowConfig,
) -> CheckResult:
    """Run ``pytest --gremlins`` on ``targets`` and enforce ``min_mutation_score``."""
    min_score = config.thresholds[zone].min_mutation_score
    py_files = _expand_python_targets(repo_root, targets)
    if not py_files:
        return CheckResult(
            name="mutation_score",
            passed=True,
            summary="No Python target files for mutation testing",
            metrics={"min_mutation_score": min_score},
        )

    target_args = ",".join(_rel_posix(repo_root, p) for p in py_files)
    gremlins_json = repo_root / "coverage" / "gremlins" / "gremlins.json"
    if gremlins_json.is_file():
        gremlins_json.unlink()

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "--gremlins",
        f"--gremlin-targets={target_args}",
        "--gremlin-report=json,console",
        "--strict-pardons",
        "-q",
    ]
    proc = subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if gremlins_json.is_file():
        return parse_gremlins_json(gremlins_json.read_text(encoding="utf-8"), min_score)

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    return parse_gremlins_console(combined, min_score)


def _run_linter(
    repo_root: Path,
    name: str,
    cmd: list[str],
) -> CheckResult:
    proc = subprocess.run(
        cmd,
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    output = (proc.stdout + "\n" + proc.stderr).strip()
    passed = proc.returncode == 0
    lines = tuple(line for line in output.splitlines() if line.strip())
    return CheckResult(
        name=name,
        passed=passed,
        summary=f"{name} passed" if passed else f"{name} failed (exit {proc.returncode})",
        details=() if passed else lines[:30],
    )


def run_code_gate(
    repo_root: Path,
    targets: Sequence[Path],
    zone: Zone,
    config: GateflowConfig,
    run_mutation: bool = False,
    run_linters: bool = True,
    coverage_json: Path | None = None,
) -> GateReport:
    """Run all Layer-1 code quality checks and aggregate into a ``GateReport``."""
    checks: list[CheckResult] = [
        check_architecture_imports(repo_root, config),
        check_crap_and_coverage(repo_root, targets, zone, config, coverage_json=coverage_json),
        check_cognitive_complexity(repo_root, targets, zone, config),
    ]

    if run_linters:
        lint_targets = [str(t) for t in targets] if targets else ["src", "tests"]
        ruff_exe = _find_tool("ruff")
        mypy_exe = _find_tool("mypy")
        checks.append(_run_linter(repo_root, "ruff", [ruff_exe, "check", *lint_targets]))
        checks.append(_run_linter(repo_root, "mypy", [mypy_exe, *lint_targets]))

    if run_mutation:
        checks.append(check_mutations(repo_root, targets, zone, config))

    passed = all(check.passed for check in checks)
    return GateReport(
        phase="code",
        zone=zone,
        passed=passed,
        checks=tuple(checks),
    )
