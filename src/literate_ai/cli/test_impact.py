"""CLI commands for upstream dependency-closure test impact and fast-check."""

from __future__ import annotations

import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from literate_ai.test_impact import (
    DEFAULT_MAX_IMPACT_RATIO,
    DEFAULT_PIN_CACHE_RELPATH,
    DependencyChainImpactAnalyzer,
    discover_changed_paths,
)

from .errors import CliFailure

TARGET_BUDGET_SECONDS = 120.0


@dataclass(frozen=True, slots=True)
class StepResult:
    """Measured outcome of one fast-check step."""

    name: str
    passed: bool
    duration_seconds: float
    command: tuple[str, ...]
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "passed": self.passed,
            "duration_seconds": round(self.duration_seconds, 3),
            "command": list(self.command),
            "detail": self.detail,
        }


def _resolve_ruff(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    for base in (Path(sys.executable).parent, Path(sys.executable).resolve().parent):
        sibling = base / "ruff"
        if sibling.is_file():
            return str(sibling)
        sibling_exe = sibling.with_suffix(".exe")
        if sibling_exe.is_file():
            return str(sibling_exe)
    return shutil.which("ruff")


def _run_subprocess(
    name: str,
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float = 600,
) -> StepResult:
    started = time.monotonic()
    completed = subprocess.run(
        argv,
        cwd=str(cwd),
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    elapsed = time.monotonic() - started
    output = (completed.stdout + "\n" + completed.stderr).strip()
    detail = output[-2000:] if len(output) > 2000 else output
    return StepResult(
        name=name,
        passed=completed.returncode == 0,
        duration_seconds=elapsed,
        command=argv,
        detail=detail,
    )


def run_fast_check(
    repository: Path,
    *,
    ruff_binary: str | None = None,
    base_ref: str = "origin/main",
    explicit_paths: tuple[str, ...] | None = None,
    max_impact_tests: int | None = None,
    pin_cache_path: Path | None = None,
    no_pin_cache: bool = False,
    workers: str | int = "auto",
) -> dict[str, object]:
    """Execute the fast local pre-push gate with pin-cached parallel impact tests."""

    repo = Path(repository).resolve(strict=True)
    total_start = time.monotonic()
    touched = (
        tuple(sorted(set(explicit_paths)))
        if explicit_paths is not None
        else discover_changed_paths(repo, base_ref=base_ref)
    )
    env = dict(os.environ)
    package_src = Path(__file__).resolve().parents[2]
    python_paths: list[str] = []
    for candidate in (repo / "src", repo, package_src):
        if candidate.is_dir():
            text = str(candidate)
            if text not in python_paths:
                python_paths.append(text)
    env["PYTHONPATH"] = os.pathsep.join(python_paths)

    steps: list[StepResult] = []
    touched_py = tuple(
        rel for rel in touched if rel.endswith(".py") and (repo / rel).is_file()
    )

    # 1. Instant Python syntax compilation on touched files.
    compile_start = time.monotonic()
    compile_errors: list[str] = []
    for rel in touched_py:
        try:
            py_compile.compile(str(repo / rel), doraise=True)
        except py_compile.PyCompileError as exc:
            compile_errors.append(f"{rel}: {exc.msg}")
    steps.append(
        StepResult(
            name="py-compile-touched",
            passed=not compile_errors,
            duration_seconds=time.monotonic() - compile_start,
            command=("py_compile", *touched_py),
            detail="\n".join(compile_errors)
            if compile_errors
            else f"compiled {len(touched_py)} touched Python file(s)",
        )
    )

    # 2. Ruff lint check.
    ruff = _resolve_ruff(ruff_binary)
    lint_targets: list[str] = []
    if explicit_paths is not None:
        lint_targets.extend(touched_py)
    else:
        for default_dir in ("src", "tests", "scripts"):
            if (repo / default_dir).exists():
                lint_targets.append(default_dir)
        for rel in touched_py:
            if not rel.startswith(("src/", "tests/", "scripts/")):
                lint_targets.append(rel)
    if lint_targets:
        if ruff is None:
            steps.append(
                StepResult(
                    name="ruff-check",
                    passed=False,
                    duration_seconds=0.0,
                    command=("ruff", "check", *lint_targets),
                    detail=(
                        "ruff executable not found; run make dev-install or pass --ruff"
                    ),
                )
            )
        else:
            steps.append(
                _run_subprocess(
                    "ruff-check",
                    (ruff, "check", *lint_targets),
                    cwd=repo,
                    env=env,
                )
            )

    # 3. Fast static policy checks when present in repository.
    host_policy = repo / "scripts" / "check_host_path_policy.py"
    if host_policy.is_file():
        steps.append(
            _run_subprocess(
                "host-path-policy",
                (sys.executable, str(host_policy), str(repo)),
                cwd=repo,
                env=env,
            )
        )
    roadmap_check = repo / "scripts" / "check_roadmap_dependencies.py"
    if roadmap_check.is_file() and (repo / "literate.project.json").is_file():
        steps.append(
            _run_subprocess(
                "roadmap-dependencies",
                (sys.executable, str(roadmap_check), str(repo)),
                cwd=repo,
                env=env,
            )
        )

    # 4. Upstream dependency-closure impact selection + pin-cached parallel runner.
    resolved_cache = (
        None
        if no_pin_cache or os.environ.get("LITAI_TEST_NO_CACHE") == "1"
        else (
            Path(pin_cache_path)
            if pin_cache_path is not None
            else repo / DEFAULT_PIN_CACHE_RELPATH
        )
    )
    analyzer = DependencyChainImpactAnalyzer(repo)
    plan = analyzer.plan_test_impact(
        touched,
        base_ref=base_ref,
        pin_cache_path=resolved_cache,
        use_pin_cache=resolved_cache is not None,
    )
    modules_to_run = plan.modules_to_run
    if max_impact_tests is not None and not plan.escalated:
        baseline = set(plan.baseline_modules)
        impact_runs = [mod for mod in modules_to_run if mod not in baseline]
        run_now = baseline.union(impact_runs[:max_impact_tests])
        modules_to_run = tuple(mod for mod in modules_to_run if mod in run_now)

    if plan.selected_modules:
        if not modules_to_run:
            steps.append(
                StepResult(
                    name="contract-and-impact-tests",
                    passed=True,
                    duration_seconds=0.0,
                    command=(),
                    detail=(
                        f"{len(plan.cached_hit_modules)} cached module(s); remaining "
                        "impact modules omitted by the configured cap"
                        if len(plan.cached_hit_modules) < len(plan.selected_modules)
                        else f"pin cache hit for all {len(plan.selected_modules)} "
                        "selected test module(s)"
                    ),
                )
            )
        else:
            with tempfile.TemporaryDirectory(prefix="litai-fast-check-") as raw_tmp:
                tmp_dir = Path(raw_tmp)
                modules_file = tmp_dir / "modules.txt"
                modules_file.write_text(
                    "\n".join(modules_to_run) + "\n", encoding="utf-8"
                )
                state_file = tmp_dir / "state.json"
                durations_path = repo / ".test_durations"
                cmd: list[str] = [
                    sys.executable,
                    "-m",
                    "literate_ai.test_checkpointing",
                    "python",
                    "--start-directory",
                    "tests",
                    "--state",
                    str(state_file),
                    "--workers",
                    str(workers),
                    "--modules-file",
                    str(modules_file),
                ]
                if resolved_cache is None or plan.escalated:
                    cmd.append("--no-pin-cache")
                else:
                    cmd.extend(
                        [
                            "--pin-cache-path",
                            str(resolved_cache),
                            "--pin-cache-write-only",
                        ]
                    )
                if durations_path.is_file():
                    cmd.extend(["--durations-path", str(durations_path)])
                test_step = _run_subprocess(
                    "contract-and-impact-tests",
                    tuple(cmd),
                    cwd=repo,
                    env=env,
                    timeout=1800,
                )
                steps.append(test_step)

    total_seconds = time.monotonic() - total_start
    passed = all(step.passed for step in steps)
    return {
        "schema": "literate-ai/fast-check-report@1",
        "passed": passed,
        "within_budget": total_seconds <= TARGET_BUDGET_SECONDS,
        "budget_seconds": TARGET_BUDGET_SECONDS,
        "total_duration_seconds": round(total_seconds, 3),
        "touched_paths": list(touched),
        "planes": list(plan.planes),
        "escalated": plan.escalated,
        "escalation_reason": plan.escalation_reason,
        "baseline_contract_modules": list(plan.baseline_modules),
        "impact_test_modules": list(plan.impacted_modules),
        "selected_modules": list(plan.selected_modules),
        "cache_hits": list(plan.cached_hit_modules),
        "cache_hit_count": len(plan.cached_hit_modules),
        "pin_cache_hit_rate": round(plan.pin_cache_hit_rate, 4),
        "modules_to_run": list(modules_to_run),
        "pin_cache_path": str(resolved_cache) if resolved_cache is not None else None,
        "steps": [step.to_dict() for step in steps],
    }


def _resolve_repo(raw: str | Path) -> Path:
    candidate = Path(raw)
    if not candidate.is_dir():
        raise CliFailure(
            "test_impact.repository_not_found",
            f"repository directory does not exist: {candidate}",
        )
    return candidate.resolve(strict=True)


def test_impact_from_args(args: Any) -> tuple[dict[str, object], int]:
    """Compute a read-only dependency-closure test impact and pin-cache plan."""

    repo = _resolve_repo(getattr(args, "repository", "."))
    max_ratio = getattr(args, "max_impact_ratio", DEFAULT_MAX_IMPACT_RATIO)
    if not (0.0 < max_ratio <= 1.0):
        raise CliFailure(
            "test_impact.invalid_ratio",
            f"--max-impact-ratio must be in (0, 1], got {max_ratio}",
        )
    no_pin_cache = bool(getattr(args, "no_pin_cache", False))
    raw_cache = getattr(args, "pin_cache_path", None)
    resolved_cache = (
        None
        if no_pin_cache
        else (
            Path(raw_cache)
            if raw_cache is not None
            else repo / DEFAULT_PIN_CACHE_RELPATH
        )
    )
    explicit_paths = getattr(args, "paths", None)
    analyzer = DependencyChainImpactAnalyzer(repo, max_impact_ratio=max_ratio)
    plan = analyzer.plan_test_impact(
        tuple(explicit_paths) if explicit_paths is not None else None,
        base_ref=str(getattr(args, "base_ref", "origin/main")),
        pin_cache_path=resolved_cache,
        use_pin_cache=resolved_cache is not None,
    )
    payload: dict[str, object] = plan.to_dict()
    payload["repository"] = str(repo)
    payload["pin_cache_path"] = (
        str(resolved_cache) if resolved_cache is not None else None
    )
    if getattr(args, "include_pins", False):
        pins = analyzer.compute_pins_for_modules(plan.selected_modules)
        payload["pins"] = {
            mod: {
                "pin_digest": item.pin_digest,
                "input_count": item.input_count,
            }
            for mod, item in sorted(pins.items())
        }
    return payload, 0


def test_fast_check_from_args(args: Any) -> tuple[dict[str, object], int]:
    """Run the pin-cached local fast-check gate through the CLI."""

    repo = _resolve_repo(getattr(args, "repository", "."))
    explicit_paths = getattr(args, "paths", None)
    raw_cache = getattr(args, "pin_cache_path", None)
    report = run_fast_check(
        repo,
        ruff_binary=getattr(args, "ruff", None),
        base_ref=str(getattr(args, "base_ref", "origin/main")),
        explicit_paths=(tuple(explicit_paths) if explicit_paths is not None else None),
        max_impact_tests=getattr(args, "max_impact_tests", None),
        pin_cache_path=Path(raw_cache) if raw_cache is not None else None,
        no_pin_cache=bool(getattr(args, "no_pin_cache", False)),
        workers=getattr(args, "workers", "auto"),
    )
    return report, 0 if report["passed"] else 1


def human_test_impact_text(result: dict[str, Any]) -> str:
    planes = ", ".join(result.get("planes") or ()) or "none"
    selected = result.get("selected_modules") or ()
    hits = result.get("cached_hit_modules") or ()
    to_run = result.get("modules_to_run") or ()
    lines = [
        f"Literate AI test impact: {len(selected)} selected "
        f"({len(hits)} pin-cache hit(s), {len(to_run)} to run) "
        f"out of {result.get('total_test_modules', 0)} test module(s)",
        f"Planes: {planes}",
    ]
    if result.get("escalated"):
        lines.append(f"Escalated: yes ({result.get('escalation_reason')})")
    if to_run:
        lines.append("Modules to run:")
        for module in to_run:
            lines.append(f"  - {module}")
    elif selected:
        lines.append("All selected modules matched verified upstream dependency pins.")
    return "\n".join(lines) + "\n"


def human_test_fast_check_text(result: dict[str, Any]) -> str:
    lines: list[str] = []
    for step in result.get("steps") or ():
        status = "PASS" if step.get("passed") else "FAIL"
        lines.append(
            f"[{status}] {step.get('name')} ({step.get('duration_seconds', 0.0):.2f}s)"
        )
        if not step.get("passed") and step.get("detail"):
            lines.append(str(step["detail"]))
    status_label = "PASSED" if result.get("passed") else "FAILED"
    lines.append(
        f"fast-check: {status_label} in "
        f"{result.get('total_duration_seconds', 0.0):.2f}s "
        f"(budget <= {result.get('budget_seconds', TARGET_BUDGET_SECONDS):.0f}s; "
        f"{len(result.get('impact_test_modules') or ())} impact, "
        f"{result.get('cache_hit_count', 0)} cache hit(s), "
        f"{len(result.get('modules_to_run') or ())} executed)"
    )
    return "\n".join(lines) + "\n"


__all__ = [
    "TARGET_BUDGET_SECONDS",
    "StepResult",
    "human_test_fast_check_text",
    "human_test_impact_text",
    "run_fast_check",
    "test_fast_check_from_args",
    "test_impact_from_args",
]
