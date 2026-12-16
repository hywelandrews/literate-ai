#!/usr/bin/env python3
"""Fast (<2m) local pre-push gate: ruff, fast contracts, and pin-cached impact tests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_REPO = Path(__file__).resolve().parents[1]
_SCRIPT_SRC = _SCRIPT_REPO / "src"
if _SCRIPT_SRC.is_dir() and str(_SCRIPT_SRC) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_SRC))

from literate_ai.cli.test_impact import (  # noqa: E402
    TARGET_BUDGET_SECONDS,
    StepResult,
    run_fast_check,
)
from literate_ai.test_impact import (  # noqa: E402
    BASELINE_CONTRACT_MODULES,
    DependencyChainImpactAnalyzer,
    discover_changed_paths,
)

_BASELINE_CONTRACT_MODULES = BASELINE_CONTRACT_MODULES
_TARGET_BUDGET_SECONDS = TARGET_BUDGET_SECONDS


def discover_touched_paths(
    repository: Path, *, base_ref: str = "origin/main"
) -> tuple[str, ...]:
    """Return repository-relative POSIX paths touched in the working tree or branch."""

    return discover_changed_paths(repository, base_ref=base_ref)


def select_impact_test_modules(
    repository: Path,
    touched_paths: tuple[str, ...],
    *,
    max_modules: int | None = None,
) -> tuple[str, ...]:
    """Select exact dependency-closure impacted test modules for *touched_paths*."""

    analyzer = DependencyChainImpactAnalyzer(repository)
    plan = analyzer.plan_test_impact(
        touched_paths,
        use_pin_cache=False,
    )
    selected = plan.impacted_modules
    if max_modules is not None:
        return selected[:max_modules]
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--ruff", default=None)
    parser.add_argument("--base-ref", default="origin/main")
    parser.add_argument("--paths", nargs="*", default=None)
    parser.add_argument("--max-impact-tests", type=int, default=None)
    parser.add_argument("--pin-cache-path", type=Path, default=None)
    parser.add_argument("--no-pin-cache", action="store_true")
    parser.add_argument("--workers", default="auto")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--json", action="store_true", dest="emit_json")
    args = parser.parse_args(argv)

    report = run_fast_check(
        args.repository,
        ruff_binary=args.ruff,
        base_ref=args.base_ref,
        explicit_paths=tuple(args.paths) if args.paths is not None else None,
        max_impact_tests=args.max_impact_tests,
        pin_cache_path=args.pin_cache_path,
        no_pin_cache=args.no_pin_cache,
        workers=args.workers,
    )
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.emit_json:
        print(json.dumps(report, indent=2))
    else:
        for step in report["steps"]:
            status = "PASS" if step["passed"] else "FAIL"
            print(f"[{status}] {step['name']} ({step['duration_seconds']:.2f}s)")
            if not step["passed"] and step["detail"]:
                print(step["detail"], file=sys.stderr)
        print(
            f"fast-check: {'PASSED' if report['passed'] else 'FAILED'} in "
            f"{report['total_duration_seconds']:.2f}s "
            f"(budget <= {report['budget_seconds']:.0f}s; "
            f"{len(report['impact_test_modules'])} impact, "
            f"{report['cache_hit_count']} cache hit(s), "
            f"{len(report['modules_to_run'])} executed)"
        )
    return 0 if report["passed"] else 1


__all__ = [
    "StepResult",
    "discover_touched_paths",
    "main",
    "run_fast_check",
    "select_impact_test_modules",
]

if __name__ == "__main__":
    raise SystemExit(main())
