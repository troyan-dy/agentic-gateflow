"""Configuration loading, DDD zone classification, and git change discovery."""

from __future__ import annotations

import re
import shutil
import subprocess
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from gateflow.gates.models import (
    AntigravityModelConfig,
    CodexModelConfig,
    GateflowConfig,
    Zone,
    ZoneThresholds,
)

_ZONE_PRIORITY: tuple[Zone, ...] = ("core", "supporting", "generic")
_ALL_ZONES: tuple[Zone, ...] = ("core", "supporting", "generic")


def _as_table(obj: object, section: str) -> Mapping[str, object]:
    if not isinstance(obj, Mapping):
        raise ValueError(f"Expected table for section [{section}] in gateflow.toml")
    return obj


def _as_str(table: Mapping[str, object], key: str, section: str) -> str:
    val = table.get(key)
    if not isinstance(val, str):
        raise ValueError(f"Expected string for {section}.{key} in gateflow.toml")
    return val


def _as_bool(table: Mapping[str, object], key: str, section: str) -> bool:
    val = table.get(key)
    if not isinstance(val, bool):
        raise ValueError(f"Expected boolean for {section}.{key} in gateflow.toml")
    return val


def _as_int(table: Mapping[str, object], key: str, section: str) -> int:
    val = table.get(key)
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Expected integer for {section}.{key} in gateflow.toml")
    return val


def _as_float(table: Mapping[str, object], key: str, section: str) -> float:
    val = table.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Expected float for {section}.{key} in gateflow.toml")
    return float(val)


def _as_str_tuple(table: Mapping[str, object], key: str, section: str) -> tuple[str, ...]:
    val = table.get(key)
    if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
        raise ValueError(f"Expected string list for {section}.{key} in gateflow.toml")
    return tuple(val)


def load_config(repo_root: Path) -> GateflowConfig:
    """Load and validate gateflow.toml from ``repo_root``."""
    config_path = repo_root / "gateflow.toml"
    with config_path.open("rb") as fh:
        raw: object = tomllib.load(fh)

    root = _as_table(raw, "root")
    project = _as_table(root.get("project"), "project")
    orchestrator = _as_table(root.get("orchestrator"), "orchestrator")
    architecture = _as_table(root.get("architecture"), "architecture")
    zones_tbl = _as_table(root.get("zones"), "zones")
    thresholds_tbl = _as_table(root.get("thresholds"), "thresholds")

    zones: dict[Zone, tuple[str, ...]] = {}
    thresholds: dict[Zone, ZoneThresholds] = {}

    for zone in _ALL_ZONES:
        zones[zone] = _as_str_tuple(zones_tbl, zone, "zones")
        z_section = f"thresholds.{zone}"
        z_tbl = _as_table(thresholds_tbl.get(zone), z_section)
        thresholds[zone] = ZoneThresholds(
            min_coverage=_as_float(z_tbl, "min_coverage", z_section),
            max_crap=_as_float(z_tbl, "max_crap", z_section),
            max_cognitive_complexity=_as_int(z_tbl, "max_cognitive_complexity", z_section),
            min_mutation_score=_as_float(z_tbl, "min_mutation_score", z_section),
            require_human_pr_review=_as_bool(z_tbl, "require_human_pr_review", z_section),
        )

    models_raw = root.get("models")
    antigravity_model = AntigravityModelConfig()
    codex_model = CodexModelConfig()
    if models_raw is not None:
        models_tbl = _as_table(models_raw, "models")
        if "antigravity" in models_tbl:
            agy_tbl = _as_table(models_tbl.get("antigravity"), "models.antigravity")
            antigravity_model = AntigravityModelConfig(
                executable=_as_str(agy_tbl, "executable", "models.antigravity")
                if "executable" in agy_tbl
                else "agy",
                model=_as_str(agy_tbl, "model", "models.antigravity")
                if "model" in agy_tbl
                else "gemini-4-neon-high",
                effort=_as_str(agy_tbl, "effort", "models.antigravity")
                if "effort" in agy_tbl
                else "high",
                mode=_as_str(agy_tbl, "mode", "models.antigravity")
                if "mode" in agy_tbl
                else "auto",
                sandbox=_as_bool(agy_tbl, "sandbox", "models.antigravity")
                if "sandbox" in agy_tbl
                else True,
            )
        if "codex" in models_tbl:
            cdx_tbl = _as_table(models_tbl.get("codex"), "models.codex")
            codex_model = CodexModelConfig(
                executable=_as_str(cdx_tbl, "executable", "models.codex")
                if "executable" in cdx_tbl
                else "codex",
                model=_as_str(cdx_tbl, "model", "models.codex")
                if "model" in cdx_tbl
                else "gpt-6.2-sol",
                reasoning_effort=_as_str(cdx_tbl, "reasoning_effort", "models.codex")
                if "reasoning_effort" in cdx_tbl
                else "high",
                ephemeral=_as_bool(cdx_tbl, "ephemeral", "models.codex")
                if "ephemeral" in cdx_tbl
                else True,
            )

    return GateflowConfig(
        project_name=_as_str(project, "name", "project"),
        default_branch=_as_str(project, "default_branch", "project"),
        work_dir=_as_str(project, "work_dir", "project"),
        state_dir=_as_str(project, "state_dir", "project"),
        worktree_dir=_as_str(project, "worktree_dir", "project"),
        default_author=_as_str(orchestrator, "default_author", "orchestrator"),
        default_judge=_as_str(orchestrator, "default_judge", "orchestrator"),
        require_cross_vendor=_as_bool(orchestrator, "require_cross_vendor", "orchestrator"),
        max_gate_retries=_as_int(orchestrator, "max_gate_retries", "orchestrator"),
        max_review_rounds=_as_int(orchestrator, "max_review_rounds", "orchestrator"),
        human_in_the_loop_phases=_as_str_tuple(
            orchestrator, "human_in_the_loop_phases", "orchestrator"
        ),
        judge_phases=_as_str_tuple(orchestrator, "judge_phases", "orchestrator"),
        core_paths=_as_str_tuple(architecture, "core_paths", "architecture"),
        forbidden_core_imports=_as_str_tuple(
            architecture, "forbidden_core_imports", "architecture"
        ),
        zones=zones,
        thresholds=thresholds,
        antigravity_model=antigravity_model,
        codex_model=codex_model,
    )


def _normalize_posix(path: str) -> str:
    norm = path.replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    norm_pat = _normalize_posix(pattern)
    parts: list[str] = ["^"]
    idx = 0
    length = len(norm_pat)
    while idx < length:
        if norm_pat.startswith("**/", idx):
            parts.append("(?:.*/)?")
            idx += 3
        elif norm_pat.startswith("**", idx):
            parts.append(".*")
            idx += 2
        elif norm_pat[idx] == "*":
            parts.append("[^/]*")
            idx += 1
        elif norm_pat[idx] == "?":
            parts.append("[^/]")
            idx += 1
        else:
            parts.append(re.escape(norm_pat[idx]))
            idx += 1
    parts.append("$")
    return re.compile("".join(parts))


def _matches_any(path: str, patterns: Sequence[str]) -> bool:
    norm_path = _normalize_posix(path)
    for pattern in patterns:
        norm_pat = _normalize_posix(pattern)
        if norm_pat.endswith("/**") and norm_path == norm_pat[:-3]:
            return True
        if _glob_to_regex(norm_pat).match(norm_path) is not None:
            return True
    return False


def classify_paths(paths: Sequence[str], config: GateflowConfig) -> Zone:
    """Classify a sequence of repository-relative paths into the highest-risk DDD zone."""
    if not paths:
        return "generic"

    matched_zones: set[Zone] = set()
    for raw_path in paths:
        norm_path = _normalize_posix(raw_path)
        if not norm_path:
            continue
        for zone in _ZONE_PRIORITY:
            if _matches_any(norm_path, config.zones.get(zone, ())):
                matched_zones.add(zone)
                break

    for zone in _ZONE_PRIORITY:
        if zone in matched_zones:
            return zone
    return "generic"


def _run_git(repo_root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    git_exe = shutil.which("git") or "git"
    return subprocess.run(
        [git_exe, "-c", "core.quotepath=false", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _git_lines(repo_root: Path, args: Sequence[str]) -> list[str]:
    proc = _run_git(repo_root, args)
    if proc.returncode != 0:
        return []
    return [_normalize_posix(line) for line in proc.stdout.splitlines() if line.strip()]


def changed_files(repo_root: Path, base: str = "main") -> list[str]:
    """Return sorted repo-relative POSIX paths changed vs ``base`` or working tree."""
    has_head = _run_git(repo_root, ["rev-parse", "--verify", "HEAD"]).returncode == 0
    if not has_head:
        tracked = _git_lines(repo_root, ["ls-files"])
        untracked = _git_lines(repo_root, ["ls-files", "--others", "--exclude-standard"])
        return sorted({path for path in [*tracked, *untracked] if path})

    files: set[str] = set()
    has_base = _run_git(repo_root, ["rev-parse", "--verify", base]).returncode == 0
    if has_base:
        files.update(_git_lines(repo_root, ["diff", "--name-only", f"{base}...HEAD"]))
    files.update(_git_lines(repo_root, ["diff", "--name-only", "HEAD"]))
    files.update(_git_lines(repo_root, ["ls-files", "--others", "--exclude-standard"]))
    return sorted(path for path in files if path)
