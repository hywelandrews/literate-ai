"""Derive the release-required CI cells, jobs and typed steps at one exact head.

The inputs are the head's own workflow, the rows its CI profile selects for a
release ref, and the release policy's qualification. Nothing here is read from a
run's jobs or artifacts. Every step whose condition holds for a row is either given
an evidence type or listed as unbound; an unbound required step makes the inventory
incomplete, never silently dropped.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

E1_UNITTEST = "unittest-report"
E2_JUNIT = "junit-xml"
E3_WHEEL = "wheel-smoke"
E4_RELEASE_GATE = "release-gate"
E5_COMMAND = "command-result"
E2_GUARD = "junit-guard"
E1_GUARD = "unittest-guard"
SUPPORT = "provisioning"
UNBOUND = "unbound"
EVIDENCE_TYPES = frozenset(
    {
        E1_UNITTEST,
        E2_JUNIT,
        E2_GUARD,
        E1_GUARD,
        E3_WHEEL,
        E4_RELEASE_GATE,
        E5_COMMAND,
        SUPPORT,
        UNBOUND,
    }
)
# Reviewed setup actions; any other ``uses:`` is unbound, never omitted.
_SUPPORT_ACTIONS = frozenset(
    {
        "actions/cache",
        "actions/cache/restore",
        "actions/cache/save",
        "actions/checkout",
        "actions/setup-go",
        "actions/setup-node",
        "actions/setup-python",
        "actions/upload-artifact",
        "astral-sh/setup-uv",
        "bazel-contrib/setup-bazel",
        "erlef/setup-beam",
        "ilammy/msvc-dev-cmd",
    }
)
# Reviewed provisioning commands. A step is provisioning only if EVERY command
# line is one of these; its display name never decides. Anything else that is not
# typed evidence is unbound.
_PROVISIONING_LINES = tuple(
    re.compile(pattern)
    for pattern in (
        r"python -m pip install( -e)? [^;&|`$]+",
        r"python -m playwright install --with-deps chromium",
        r"make (tools-install|skill-evaluator-install|documentation-tools-install"
        r"( PYTHON=python)?)",
        r"npm --prefix tools/(openspec|documentation) ci",
        r"if \(\$LASTEXITCODE -ne 0\) \{ exit \$LASTEXITCODE \}",
        r"python -m venv \.native-venv",
        r'echo "[^"]*" >> "\$(GITHUB_PATH|GITHUB_ENV)"',
        r"echo \"USE_BAZEL_VERSION=\$\(tr -d '\[:space:\]' < \.bazelversion\)\" "
        r'>> "\$GITHUB_ENV"',
        r'Add-Content -Path \$env:GITHUB_PATH -Value "[^"]*"',
        r"python scripts/stage_elixir_(qualification_tools|hex)\.py --output \S+"
        r"( \$\{\{ matrix\.hex_args \}\})?",
        # The pinned pip wheel the dependency-evidence controls verify by digest.
        r"python -m pip download --no-deps --only-binary=:all: "
        r'--dest "\$RUNNER_TEMP/pinned-pip" pip==[0-9.]+',
        # The receipt-evidence collector and its discovery download package
        # evidence; they are not evidence.
        r"python scripts/receipt_evidence\.py collect --job "
        r"(checks|macos-qualification) --row \"\$RECEIPT_EVIDENCE_ROW\" "
        r"--discovery \"\$RECEIPT_EVIDENCE_DISCOVERY\" --obj-dir _build "
        r"--out _build/receipt-evidence/job\.zip",
        r'gh run download "\$\{\{ github\.run_id \}\}" '
        r'--repo "\$\{\{ github\.repository \}\}" '
        r'--name "receipt-evidence-discovery-[a-z]+-\$\{\{ '
        r'(strategy\.job-index|matrix\.python) \}\}" '
        r"--dir _build/receipt-evidence-discovery",
    )
)
_UNKNOWN = object()
# The workflow's own exact JUnit count literal, e.g. {"tests": 9, ...}.
_REQUIRED_CASES = re.compile(
    r"required = \((\"[A-Za-z0-9_]+\"(?:, \"[A-Za-z0-9_]+\")*)\)"
)
_GUARD_COUNTS = re.compile(r'\{[^{}]*"tests"\s*:\s*\d+[^{}]*\}')
_PLATFORMS = {"ubuntu": "linux", "macos": "macos", "windows": "windows"}


class ReceiptEvidenceInventoryError(ValueError):
    """The head's workflow cannot be read into an honest required inventory."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _error(code: str, message: str) -> None:
    raise ReceiptEvidenceInventoryError(code, message)


@dataclass(frozen=True, slots=True)
class RequiredStep:
    """One required step instance and the evidence type it must produce."""

    job: str
    step: str
    evidence: str
    selector: str

    def to_dict(self) -> dict[str, str]:
        return {
            "job": self.job,
            "step": self.step,
            "evidence": self.evidence,
            "selector": self.selector,
        }


@dataclass(frozen=True, slots=True)
class ReleaseInventory:
    """Cells to required steps. ``complete`` is false while any step is unbound."""

    cells: tuple[tuple[str, tuple[RequiredStep, ...]], ...]

    @property
    def unbound(self) -> tuple[RequiredStep, ...]:
        return tuple(
            step
            for _, steps in self.cells
            for step in steps
            if step.evidence == UNBOUND
        )

    @property
    def complete(self) -> bool:
        return not self.unbound

    def to_dict(self) -> dict[str, object]:
        return {
            "cells": {cell: [s.to_dict() for s in steps] for cell, steps in self.cells},
            "complete": self.complete,
        }


# --- a minimal evaluator for the exact condition forms the workflow uses ---

_TOKEN = re.compile(
    r"\s*(\(|\)|,|&&|\|\||==|!=|!|'(?:''|[^'])*'|[A-Za-z_][A-Za-z0-9_.-]*|-?\d+)"
)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
_STATUS_FUNCTIONS = {
    "always": True,
    "success": True,
    "failure": False,
    "cancelled": False,
}
_RUNTIME_FUNCTIONS = frozenset({"hashFiles"})


def _tokens(expression: str) -> list[str]:
    tokens = []
    position = 0
    text = expression.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            if text[position:].strip() == "":
                break
            _error("inventory.condition_unsupported", f"cannot read condition: {text}")
        tokens.append(match.group(1))
        position = match.end()
    return tokens


def evaluate_condition(expression: object, context: Mapping[str, object]) -> bool:
    """Evaluate ``==``, ``!=``, ``!``, ``&&``, ``||``, parentheses, literals and names.

    ``always()``/``success()`` are true and ``failure()``/``cancelled()`` are false
    for a successful release run. ``hashFiles(...)`` is a run-time value (three-valued
    unknown). Any other function or a needed unknown value refuses rather than guesses.
    """

    if expression is None:
        return True
    if isinstance(expression, bool):
        return expression
    tokens = _tokens(str(expression))
    if not tokens:
        _error("inventory.condition_unsupported", "empty condition")
    position = 0

    def call(name: str) -> object:
        nonlocal position
        # Consume the opening "(" after the function name.
        position += 1
        args: list[object] = []
        if position < len(tokens) and tokens[position] != ")":
            args.append(disjunction())
            while position < len(tokens) and tokens[position] == ",":
                position += 1
                args.append(disjunction())
        if position >= len(tokens) or tokens[position] != ")":
            _error("inventory.condition_unsupported", "unbalanced condition")
        position += 1
        if name in _STATUS_FUNCTIONS:
            if args:
                _error(
                    "inventory.condition_unsupported",
                    f"function {name} takes no arguments",
                )
            return _STATUS_FUNCTIONS[name]
        if name in _RUNTIME_FUNCTIONS:
            if not args:
                _error(
                    "inventory.condition_unsupported",
                    f"function {name} requires arguments",
                )
            return _UNKNOWN
        _error("inventory.condition_unsupported", f"function {name}")
        return _UNKNOWN

    def primary() -> object:
        nonlocal position
        if position >= len(tokens):
            _error("inventory.condition_unsupported", "unexpected end of condition")
        token = tokens[position]
        position += 1
        if token == "(":
            result = disjunction()
            if position >= len(tokens) or tokens[position] != ")":
                _error("inventory.condition_unsupported", "unbalanced condition")
            position += 1
            return result
        if token.startswith("'"):
            return token[1:-1].replace("''", "'")
        if re.fullmatch(r"-?\d+", token):
            return int(token)
        if token in ("true", "false"):
            if position < len(tokens) and tokens[position] == "(":
                _error("inventory.condition_unsupported", f"function {token}")
            return token == "true"
        if _IDENTIFIER.fullmatch(token):
            if position < len(tokens) and tokens[position] == "(":
                return call(token)
            # Unknown names are three-valued: they decide nothing unless needed.
            return context.get(token, _UNKNOWN)
        _error("inventory.condition_unsupported", f"unexpected token: {token}")
        return _UNKNOWN

    def unary() -> object:
        nonlocal position
        if position < len(tokens) and tokens[position] == "!":
            position += 1
            operand = unary()
            if operand is _UNKNOWN:
                return _UNKNOWN
            return not bool(operand)
        return primary()

    def comparison() -> object:
        nonlocal position
        left = unary()
        if position < len(tokens) and tokens[position] in ("==", "!="):
            operator = tokens[position]
            position += 1
            right = unary()
            if left is _UNKNOWN or right is _UNKNOWN:
                return _UNKNOWN
            if (
                isinstance(left, int)
                and not isinstance(left, bool)
                and isinstance(right, str)
            ):
                right = int(right) if right.lstrip("-").isdigit() else right
            if (
                isinstance(right, int)
                and not isinstance(right, bool)
                and isinstance(left, str)
            ):
                left = int(left) if left.lstrip("-").isdigit() else left
            return (left == right) if operator == "==" else (left != right)
        return left

    def conjunction() -> object:
        nonlocal position
        result = comparison()
        while position < len(tokens) and tokens[position] == "&&":
            position += 1
            right = comparison()
            if result is False or right is False:
                result = False
            elif result is _UNKNOWN or right is _UNKNOWN:
                result = _UNKNOWN
            else:
                result = bool(result) and bool(right)
        return result

    def disjunction() -> object:
        nonlocal position
        result = conjunction()
        while position < len(tokens) and tokens[position] == "||":
            position += 1
            right = conjunction()
            if result is True or right is True:
                result = True
            elif result is _UNKNOWN or right is _UNKNOWN:
                result = _UNKNOWN
            else:
                result = bool(result) or bool(right)
        return result

    result = disjunction()
    if position != len(tokens):
        _error("inventory.condition_unsupported", "trailing condition tokens")
    if result is _UNKNOWN:
        _error(
            "inventory.condition_unsupported",
            f"condition depends on a run-time value: {expression}",
        )
    return bool(result)


def _platform(row: Mapping[str, object]) -> str:
    os_name = str(row.get("os", ""))
    for prefix, platform in _PLATFORMS.items():
        if os_name.startswith(prefix):
            return platform
    _error("inventory.platform_unknown", f"runner {os_name} has no platform")
    return ""


def _context(
    row: Mapping[str, object], platform: str, *, full_qualification: bool = True
) -> dict[str, object]:
    context: dict[str, object] = {
        f"matrix.{key}": value for key, value in row.items() if key != "steps"
    }
    for key in ("gates", "test_patterns", "worker_timeout", "group", "task"):
        context.setdefault(f"matrix.{key}", "")
    context["runner.os"] = {"linux": "Linux", "macos": "macOS", "windows": "Windows"}[
        platform
    ]
    # The inventory describes a signing run, which is the run where receipt
    # evidence is enabled; the variable is unset (and these steps skipped) today.
    context["vars.LITAI_RECEIPT_EVIDENCE"] = "enabled"
    context["needs.profile.outputs.full_qualification"] = (
        "true" if full_qualification else "false"
    )
    context["needs.profile.outputs.wheel_smoke_profile"] = (
        "full" if full_qualification else "pr-core"
    )
    return context


def _job_name(job: str, row: Mapping[str, object]) -> str:
    parts = [
        job,
        str(row.get("task", "")),
        str(row.get("os", "")),
        str(row.get("python", "")),
        str(row.get("otp", "")),
    ]
    if "group" in row:
        parts.append(f"g{row['group']}")
    return "/".join(part for part in parts if part)


def _command_lines(run: str) -> list[str]:
    return [
        line.strip()
        for line in run.replace("\\\n", " ").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


_WRAPPED = re.compile(r"python scripts/litai_step\.py --name [a-z][a-z0-9-]* -- .+")
_PWSH_CHECK = "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"


def _wrapped_commands(run: str, shell: str) -> list[str]:
    """The step-harness commands of a step made only of them, else ``[]``.

    Each command must stop the step on failure: under pwsh every command is
    followed by the exit-code check; under bash several commands need
    ``set -euo pipefail`` first.
    """

    lines = _command_lines(run)
    if shell == "pwsh":
        if len(lines) % 2 or not lines:
            return []
        commands, checks = lines[0::2], lines[1::2]
        if any(line != _PWSH_CHECK for line in checks):
            return []
    else:
        if lines and lines[0] == "set -euo pipefail":
            lines = lines[1:]
        elif len(lines) > 1:
            return []
        commands = lines
    if not commands or any(not _WRAPPED.fullmatch(line) for line in commands):
        return []
    return commands


def _classify(
    step: Mapping[str, object], row: Mapping[str, object]
) -> list[tuple[str, str]]:
    """Evidence type and selector for every requirement one step creates.

    Content decides, in this order: an action identity, typed test evidence,
    the workflow's own JUnit guard, reviewed command results, reviewed
    provisioning commands, and otherwise unbound. The step's name never decides.
    """

    uses = str(step.get("uses") or "")
    run = str(step.get("run") or "")
    name = str(step.get("name") or uses or "step")
    if uses:
        action = uses.split("@", 1)[0]
        if action in _SUPPORT_ACTIONS and not run:
            return [(SUPPORT, action)]
        return [(UNBOUND, f"{name}: unreviewed action {action}")]
    if not run.strip():
        return [(UNBOUND, f"{name}: empty step")]
    if _wrapped_commands(run, str(step.get("shell") or "")):
        # Every command runs through the step harness, which retains its exact
        # invocation and result as its own ledger run.
        return [(E3_WHEEL if "wheel_smoke.py" in run else E5_COMMAND, name)]
    if "make python-check" in run or "make validate" in run:
        patterns = str(row.get("test_patterns") or "")
        if "${patterns[" in run or "TEST_PATTERNS" in run:
            selected = shlex.split(patterns) or ["test*.py"]
        else:
            match = re.search(r"PYTHON_TEST_PATTERN='?\"?([^'\"\s]+)", run)
            selected = [match.group(1)] if match else ["test*.py"]
        result = [(E1_UNITTEST, pattern) for pattern in selected]
        # The partition runs ``make validate`` only when its GATES
        # (``matrix.gates || 'validate'``) is not ``tests``.
        if "make validate" in run and (
            "make python-check" not in run
            or str(row.get("gates") or "validate") != "tests"
        ):
            result.append((E5_COMMAND, "make validate (non-unittest gates)"))
        return result
    if "pytest" in run:
        files = re.findall(r"--junitxml=([^\s'\"]+)", run)
        if not files:
            return [(UNBOUND, f"{name}: pytest without --junitxml")]
        return [(E2_JUNIT, item) for item in files]
    if "python-test-report.json" in run and _REQUIRED_CASES.search(run):
        # The workflow's own exact required-case assertion over a unittest
        # report; it is retained as that report's required passed cases.
        return [(E1_GUARD, name)]
    if "xml.etree.ElementTree" in run and _GUARD_COUNTS.search(run):
        # The workflow's own exact count/no-skip assertion over a JUnit file; it
        # is retained as that file's expectation.
        return [(E2_GUARD, name)]
    if "wheel_smoke.py" in run or "make wheel-check" in run:
        return [(E3_WHEEL, name)]
    if "python -m unittest" in run:
        return [(UNBOUND, f"{name}: plain unittest writes no report")]
    lines = _command_lines(run)
    if lines and all(
        any(pattern.fullmatch(line) for pattern in _PROVISIONING_LINES)
        for line in lines
    ):
        return [(SUPPORT, name)]
    if any(
        marker in run
        for marker in (
            "python -m literate_ai.cli project validate",
            "make repository-layout-check",
            "make install PYTHON=python",
            "make skills-check",
            "python -m compileall",
            "ruff check",
            "openspec:check",
            "documentation:check",
        )
    ):
        return [(E5_COMMAND, name)]
    return [(UNBOUND, f"{name}: no structured evidence")]


def derive_release_inventory(
    workflow: Mapping[str, object],
    selected_rows: Sequence[Mapping[str, object]],
    *,
    release_platforms: Sequence[str],
    release_actions: Sequence[Mapping[str, object]],
    full_qualification: bool,
) -> ReleaseInventory:
    """Required steps per release cell from the head's own workflow and profile.

    ``selected_rows`` are the rows the head's CI profile selects for a release ref
    (``scripts/select_ci_profile.select_matrix``); macOS qualification rows are read
    from the workflow's own include list when full qualification is selected.
    """

    jobs = workflow.get("jobs")
    if not isinstance(jobs, Mapping) or "checks" not in jobs:
        _error("inventory.workflow_invalid", "workflow has no checks job")
    instances: list[tuple[str, Mapping[str, object], Mapping[str, object]]] = [
        ("checks", row, jobs["checks"]) for row in selected_rows
    ]
    if full_qualification and "macos-qualification" in jobs:
        macos = jobs["macos-qualification"]
        include = macos.get("strategy", {}).get("matrix", {}).get("include")
        if not isinstance(include, list) or not include:
            _error("inventory.workflow_invalid", "macOS qualification has no rows")
        runs_on = str(macos.get("runs-on", "macos-latest"))
        for row in include:
            instances.append(("macos-qualification", {"os": runs_on, **row}, macos))
    cells: dict[str, list[RequiredStep]] = {name: [] for name in release_platforms}
    for job, row, spec in instances:
        platform = _platform(row)
        if platform not in cells:
            continue
        context = _context(row, platform, full_qualification=full_qualification)
        job_name = _job_name(job, row)
        for step in spec.get("steps", []):
            try:
                selected = evaluate_condition(step.get("if"), context)
            except ReceiptEvidenceInventoryError as exc:
                if "run-time value" not in exc.message:
                    raise
                # Whether this step runs is decided during the run; it cannot be
                # a silent omission, so it stays an explicit unbound requirement.
                cells[platform].append(
                    RequiredStep(
                        job_name,
                        str(step.get("name") or step.get("uses") or "step"),
                        UNBOUND,
                        f"run-time condition: {step.get('if')}",
                    )
                )
                continue
            if not selected:
                continue
            for evidence, selector in _classify(step, row):
                cells[platform].append(
                    RequiredStep(
                        job_name,
                        str(step.get("name") or step.get("uses") or "step"),
                        evidence,
                        selector,
                    )
                )
    if full_qualification and "macos" in cells and "macos-qualification" not in jobs:
        _error(
            "inventory.required_job_missing",
            "full qualification requires the macOS qualification job",
        )
    for platform, steps in cells.items():
        if not any(step.evidence in (E1_UNITTEST, E2_JUNIT) for step in steps):
            _error(
                "inventory.platform_uncovered",
                f"required platform {platform} has no test evidence",
            )
    for action in release_actions:
        for platform in release_platforms:
            argv = action.get("windows_argv") if platform == "windows" else None
            argv = argv or action.get("argv")
            cells[platform].append(
                RequiredStep(
                    f"release-action/{action.get('name')}/{platform}",
                    str(action.get("name")),
                    E4_RELEASE_GATE,
                    " ".join(str(item) for item in argv or ()),
                )
            )
    return ReleaseInventory(
        tuple((cell, tuple(steps)) for cell, steps in sorted(cells.items()))
    )


__all__ = [
    "E1_UNITTEST",
    "E1_GUARD",
    "E2_GUARD",
    "E2_JUNIT",
    "E3_WHEEL",
    "E4_RELEASE_GATE",
    "E5_COMMAND",
    "EVIDENCE_TYPES",
    "SUPPORT",
    "UNBOUND",
    "ReceiptEvidenceInventoryError",
    "ReleaseInventory",
    "RequiredStep",
    "derive_release_inventory",
    "evaluate_condition",
]
