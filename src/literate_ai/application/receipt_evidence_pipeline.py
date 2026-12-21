"""The receipt-evidence pipeline: one plan shared by discover, collect and sign.

Every required step of every required job comes from the head's own workflow, CI
profile rows and release policy, through the same condition evaluator and
classifier as the inventory. Each step is planned as exactly one typed evidence
requirement with a stable portable name, so the discovery job, the executing job's
collector and the signer agree on names without reading each other's claims.

A step that the inventory cannot bind to structured evidence (``unbound``) or that
this plan cannot bind to an owner (for example a command that no ``$(STEP)``
wraps) is refused with ``pipeline.step_unbindable``; nothing is silently omitted.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from .receipt_evidence_inventory import (
    _REQUIRED_CASES,
    E1_GUARD,
    E1_UNITTEST,
    E2_GUARD,
    E2_JUNIT,
    E3_WHEEL,
    E4_RELEASE_GATE,
    E5_COMMAND,
    SUPPORT,
    UNBOUND,
    ReceiptEvidenceInventoryError,
    _classify,
    _context,
    _job_name,
    _platform,
    evaluate_condition,
)

E1_INVOCATION = (
    "make python-check PYTHON=python PYTHON_TEST_PATTERN={pattern} "
    "PYTHON_TEST_RELEASE_EVIDENCE=1"
)
E1_SUITE = "python-unittest"
# A reviewed workflow step whose success is attested by the provenance owner's
# job-step conclusion (the step text itself is pinned by digest in the reviewed
# registry, so any edit unbinds it again).
E6_STEP = "step-conclusion"
REVIEWED_STEPS = ".github/receipt-evidence-steps.json"
REVIEWED_STEPS_SCHEMA = "literate-ai/receipt-evidence-reviewed-steps@1"
_STEP_WRAPPED = re.compile(
    r"python scripts/litai_step\.py --name ([a-z][a-z0-9-]*) -- (.+)\Z"
)
E1_START = "tests"
GATE_SUITE = "release-check"
_MATRIX = re.compile(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}")
_MAKE_LINE = re.compile(r"make ([a-z][a-z0-9-]*)((?: [A-Z_]+=\S+)*)\Z")


class ReceiptEvidencePipelineError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _error(code: str, message: str) -> None:
    raise ReceiptEvidencePipelineError(code, message)


def matrix_text(text: str, row: Mapping[str, object]) -> str:
    """Substitute ``${{ matrix.X }}`` exactly as Actions renders it.

    An undefined matrix property renders as the empty string, as in Actions.
    """

    def value(match: re.Match[str]) -> str:
        return str(row.get(match.group(1), ""))

    return _MATRIX.sub(value, text)


@dataclass(frozen=True, slots=True)
class PlannedStep:
    """One required step instance and how its evidence is located and checked."""

    name: str
    evidence: str
    source: str
    pattern: str = ""
    shard: str = ""
    durations_path: str = ""
    report: str = ""
    junit_file: str = ""
    junit_run: str = ""
    guard_run: str | None = None
    pytest_arguments: tuple[str, ...] = ()
    make_target: str = ""
    make_arguments: tuple[str, ...] = ()
    ledger_step: str = ""
    direct_argv: tuple[str, ...] = ()
    step_name: str = ""
    allow_skipped: bool = False
    proof_step: str = ""
    proof_argv_prefix: tuple[str, ...] = ()
    gate_step: str = ""
    required_passed: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            key: getattr(self, key)
            for key in self.__dataclass_fields__
            if getattr(self, key) not in ("", (), None)
        }


@dataclass(frozen=True, slots=True)
class PlannedJob:
    """One required job instance: its cell, inventory name, target and steps."""

    cell: str
    name: str
    target: str
    row: Mapping[str, object] = field(repr=False)
    steps: tuple[PlannedStep, ...]


def job_instances(
    workflow: Mapping[str, object],
    rows: Sequence[Mapping[str, object]],
    *,
    full_qualification: bool,
) -> list[tuple[str, Mapping[str, object], Mapping[str, object]]]:
    """``(job key, row, job spec)`` exactly as the inventory enumerates them."""

    jobs = workflow.get("jobs")
    if not isinstance(jobs, Mapping) or "checks" not in jobs:
        _error("pipeline.workflow_invalid", "workflow has no checks job")
    instances = [("checks", dict(row), jobs["checks"]) for row in rows]
    if full_qualification and "macos-qualification" in jobs:
        macos = jobs["macos-qualification"]
        runs_on = str(macos.get("runs-on", "macos-latest"))
        for row in macos.get("strategy", {}).get("matrix", {}).get("include") or ():
            instances.append(("macos-qualification", {"os": runs_on, **row}, macos))
    return instances


def _pytest_arguments(run: str) -> tuple[str, ...]:
    """The selection-relevant pytest arguments of one reviewed step."""

    words = shlex.split(run.replace("\\\n", " ").replace("`\n", " "), posix=True)
    if "--" in words:
        words = words[words.index("--") + 1 :]
    elif "pytest" in words:
        words = words[words.index("pytest") + 1 :]
    else:
        _error("pipeline.step_unbindable", "no pytest arguments")
    return tuple(
        word for word in words if not word.startswith(("--junitxml=", "--basetemp="))
    )


def _make_commands(run: str) -> list[tuple[str, tuple[str, ...]]]:
    lines = [
        line.strip()
        for line in run.replace("\\\n", " ").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    found = []
    for line in lines:
        if line in ("set -euo pipefail",):
            continue
        match = _MAKE_LINE.fullmatch(line)
        if match is None:
            return []
        found.append((match.group(1), tuple(match.group(2).split())))
    return found


_VALIDATE_GATES = "make validate (non-unittest gates)"


def step_digest(step: Mapping[str, object]) -> str:
    """The reviewed identity of one workflow step's exact text."""

    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(step, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def reviewed_steps(root) -> dict[tuple[str, str, str], Mapping[str, object]]:
    """The head's reviewed exact-step registry, keyed by (job, name, digest).

    One job may hold several steps with one display name (one per task); each
    exact text is its own reviewed entry.
    """

    import json
    from pathlib import Path

    path = Path(root) / REVIEWED_STEPS
    if not path.is_file():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != REVIEWED_STEPS_SCHEMA:
        _error("pipeline.registry_invalid", "reviewed step registry schema")
    entries = {}
    base = {"job", "name", "sha256", "kind", "reason"}
    for entry in value.get("steps", []):
        # Only setup/provisioning facts may be attested by a step conclusion; a
        # gate must retain its own invocation and result (E1-E5). A conditional
        # step names the retained proof of its condition and, when it runs, the
        # gate ledger it must have produced.
        if entry.get("kind") == "provisioning":
            valid = set(entry) == base
        else:
            # Conditional (skippable) entries are not admitted: a skip cannot be
            # proven condition-false from a self-chosen comparison base, so a
            # signing run makes such steps unconditional instead.
            valid = False
        if not valid:
            _error("pipeline.registry_invalid", "reviewed step entry")
        key = (entry["job"], entry["name"], entry["sha256"])
        if key in entries:
            _error("pipeline.registry_invalid", "reviewed step repeats")
        entries[key] = entry
    return entries


def _step_commands(run: str, shell: str = "") -> list[tuple[str, tuple[str, ...]]]:
    from .receipt_evidence_inventory import _wrapped_commands

    found = []
    for line in _wrapped_commands(run, shell):
        match = _STEP_WRAPPED.fullmatch(line)
        if match is None:
            return []
        found.append((match.group(1), tuple(shlex.split(match.group(2)))))
    names = [name for name, _ in found]
    if len(set(names)) != len(names):
        return []
    return found


def plan_job(
    job_key: str, row: Mapping[str, object], spec: Mapping[str, object], *, root
) -> PlannedJob:
    """Every required step of one job instance, named and typed."""

    platform = _platform(row)
    context = _context(row, platform)
    name = _job_name(job_key, row)
    counters: dict[str, int] = {}
    planned: list[PlannedStep] = []
    registry = reviewed_steps(root)

    def add(evidence: str, source: str, **fields) -> None:
        number = counters.get(evidence, 0)
        counters[evidence] = number + 1
        label = {
            E1_UNITTEST: "e1",
            E2_JUNIT: "e2",
            E3_WHEEL: "e3",
            E4_RELEASE_GATE: "e4",
            E5_COMMAND: "e5",
            E6_STEP: "e6",
        }[evidence]
        planned.append(PlannedStep(f"{label}-{number}", evidence, source, **fields))

    def reviewed(
        step, reason: str, *, conditional: bool = False, gate: bool = False
    ) -> None:
        """Bind a step through the reviewed exact-step registry, or refuse.

        A gate (a step the classifier types as E3/E5) never binds as a bare
        provisioning fact; only a conditional entry that retains the gate's own
        ledger run can bind it.
        """

        entry = registry.get((job_key, str(step.get("name") or ""), step_digest(step)))
        if (
            entry is None
            or (conditional and entry["kind"] != "conditional")
            or (gate and not (entry["kind"] == "conditional" and entry["gate_step"]))
        ):
            _error(
                "pipeline.step_unbindable",
                f"{name}: step {step.get('name')!r} is unreviewed: {reason}",
            )
        conditional_entry = entry["kind"] == "conditional"
        add(
            E6_STEP,
            str(step["name"]),
            step_name=matrix_text(str(step["name"]), row),
            allow_skipped=conditional_entry,
            proof_step=str(entry.get("proof_step") or ""),
            proof_argv_prefix=tuple(entry.get("proof_argv_prefix") or ()),
            gate_step=str(entry.get("gate_step") or ""),
        )

    steps = list(spec.get("steps", []))
    for position, step in enumerate(steps):
        source = str(step.get("name") or step.get("uses") or "step")
        try:
            if not evaluate_condition(step.get("if"), context):
                continue
        except ReceiptEvidenceInventoryError as exc:
            reviewed(step, f"{source}: {exc.message}", conditional=True)
            continue
        run = matrix_text(str(step.get("run") or ""), row)
        for evidence, selector in _classify(step, row):
            if evidence == SUPPORT or evidence == E2_GUARD:
                continue
            if evidence == E1_GUARD:
                # The workflow's exact required passed cases bind to the unittest
                # report the guard reads (the default report of this job).
                import ast

                cases = ast.literal_eval(
                    "(" + _REQUIRED_CASES.search(run).group(1) + ",)"
                )
                targets = [
                    index
                    for index, item in enumerate(planned)
                    if item.evidence == E1_UNITTEST
                    and item.report == "python-test-report.json"
                ]
                if not targets:
                    _error(
                        "pipeline.step_unbindable", f"{name}: {source} guards no report"
                    )
                index = targets[-1]
                planned[index] = replace(planned[index], required_passed=tuple(cases))
                continue
            if evidence == UNBOUND:
                reviewed(step, selector)
                continue
            if evidence == E1_UNITTEST:
                looped = "${patterns[" in run or "TEST_PATTERNS" in run
                shard = (
                    str(row.get("shard") or "") if "PYTHON_TEST_SHARD=" in run else ""
                )
                durations_path = (
                    str(row.get("durations_path") or ".github/ci-module-durations.json")
                    if shard
                    else ""
                )
                index = counters.get(E1_UNITTEST, 0)
                add(
                    E1_UNITTEST,
                    source,
                    pattern=selector,
                    shard=shard,
                    durations_path=durations_path,
                    report=(
                        f"python-test-report-shard-{shard.replace('/', '-of-')}.json"
                        if shard
                        else f"python-test-report-{index}.json"
                        if looped and index
                        else "python-test-report.json"
                    ),
                )
            elif evidence == E2_JUNIT:
                junit = matrix_text(selector, row)
                guard = None
                for later in steps[position + 1 :]:
                    text = matrix_text(str(later.get("run") or ""), row)
                    if junit in text and any(
                        kind == E2_GUARD for kind, _ in _classify(later, row)
                    ):
                        guard = text
                        break
                add(
                    E2_JUNIT,
                    source,
                    junit_file=junit,
                    junit_run=run,
                    guard_run=guard,
                    pytest_arguments=_pytest_arguments(run),
                )
            elif evidence in (E3_WHEEL, E5_COMMAND):
                if selector == _VALIDATE_GATES:
                    # The partition step runs ``make validate`` only when the row's
                    # GATES (``matrix.gates || 'validate'``) is not ``tests``.
                    if str(row.get("gates") or "validate") == "tests":
                        continue
                    commands = [("validate", ("PYTHON=python", "RUFF=ruff"))]
                else:
                    wrapped = _step_commands(run, str(step.get("shell") or ""))
                    if wrapped:
                        for ledger_step, argv in wrapped:
                            add(
                                evidence,
                                source,
                                ledger_step=ledger_step,
                                direct_argv=argv,
                            )
                        continue
                    commands = _make_commands(run)
                if not commands:
                    reviewed(
                        step, f"{source} is not a $(STEP)-wrapped command", gate=True
                    )
                    continue
                from .receipt_evidence_steps import (
                    ReceiptEvidenceStepError,
                    reviewed_step_invocations,
                )

                try:
                    expanded = [
                        (
                            target,
                            arguments,
                            reviewed_step_invocations(root, target, arguments),
                        )
                        for target, arguments in commands
                    ]
                except ReceiptEvidenceStepError as exc:
                    reviewed(step, exc.message, gate=True)
                    continue
                for target, arguments, lines in expanded:
                    for ledger_step, _ in lines:
                        # python-check's own evidence is its E1 report.
                        if ledger_step == "python-check":
                            continue
                        add(
                            evidence,
                            source,
                            make_target=target,
                            make_arguments=arguments,
                            ledger_step=ledger_step,
                        )
            else:
                _error("pipeline.step_unbindable", f"{name}: {source}")
    if not planned:
        _error("pipeline.step_unbindable", f"{name} requires no evidence")
    return PlannedJob(platform, name, f"{job_key}/{platform}", row, tuple(planned))


def reviewed_required_cases(root) -> list[Mapping[str, object]]:
    """Reviewed evidence that must exist: exact passed cases in matching jobs."""

    import json
    from pathlib import Path

    path = Path(root) / REVIEWED_STEPS
    if not path.is_file():
        return []
    entries = json.loads(path.read_text(encoding="utf-8")).get("required_cases", [])
    for entry in entries:
        if (
            set(entry) != {"job", "row", "pattern", "cases", "reason"}
            or not entry["cases"]
        ):
            _error("pipeline.registry_invalid", "required case entry")
    return entries


def _require_reviewed_cases(root, planned) -> None:
    for entry in reviewed_required_cases(root):
        found = [
            step
            for job in planned
            if job.name.split("/", 1)[0] == entry["job"]
            and all(job.row.get(k) == v for k, v in entry["row"].items())
            for step in job.steps
            if step.evidence == E1_UNITTEST and step.pattern == entry["pattern"]
        ]
        if len(found) != 1 or not set(entry["cases"]) <= set(found[0].required_passed):
            _error(
                "pipeline.required_evidence_missing",
                f"reviewed required evidence is missing: {entry['pattern']}",
            )


def plan_run(
    workflow: Mapping[str, object],
    rows: Sequence[Mapping[str, object]],
    *,
    release_platforms: Sequence[str],
    release_actions: Sequence[Mapping[str, object]],
    full_qualification: bool,
    root,
) -> tuple[PlannedJob, ...]:
    """Every required job instance of a release run, refusing unbindable steps.

    Workflow jobs come from the workflow and profile rows; every release action
    (the release gate) is one more required job per release platform, whose E4
    evidence is the gate runner's own run.
    """

    planned = []
    for job_key, row, spec in job_instances(
        workflow, rows, full_qualification=full_qualification
    ):
        if _platform(row) not in release_platforms:
            continue
        planned.append(plan_job(job_key, row, spec, root=root))
    for action in release_actions:
        for platform in release_platforms:
            planned.append(release_action_job(str(action.get("name")), platform))
    names = [job.name for job in planned]
    if len(set(names)) != len(names):
        _error("pipeline.workflow_invalid", "two job instances share a name")
    _require_reviewed_cases(root, planned)
    return tuple(planned)


def _gate_contract(platform: str, root=None) -> tuple[str, tuple[str, ...]]:
    """The reviewed E4 suite and gate sequence for one release platform.

    POSIX runs the raw E4 gate runner (``make release-check``, RELEASE_GATES);
    Windows runs ``scripts/windows_release_gate.py`` with its own reviewed gates.
    """

    from .receipt_evidence_steps import (
        POSIX_GATE_SUITE,
        WINDOWS_GATE_SUITE,
        WINDOWS_RELEASE_GATES,
        reviewed_release_gates,
    )

    if platform == "windows":
        return WINDOWS_GATE_SUITE, tuple(WINDOWS_RELEASE_GATES)
    return POSIX_GATE_SUITE, (reviewed_release_gates(root) if root is not None else ())


def release_action_job(action: str, platform: str) -> PlannedJob:
    """One release action's required job on one platform: the gate runner's E4."""

    return PlannedJob(
        platform,
        f"release-action/{action}/{platform}",
        f"release-action/{platform}",
        {"action": action, "platform": platform},
        (PlannedStep("e4-0", E4_RELEASE_GATE, action),),
    )


def planned_job(
    workflow: Mapping[str, object], job_key: str, row: Mapping[str, object], *, root
) -> PlannedJob:
    """The one job instance an executing or discovery job is running as."""

    jobs = workflow.get("jobs", {})
    if job_key not in jobs:
        _error("pipeline.workflow_invalid", f"workflow has no {job_key} job")
    spec = jobs[job_key]
    if job_key == "macos-qualification":
        row = {"os": str(spec.get("runs-on", "macos-latest")), **row}
    return plan_job(job_key, row, spec, root=root)


def artifact_slug(job_name: str) -> str:
    """A portable artifact-name suffix for one inventory job name."""

    return re.sub(r"[^A-Za-z0-9._-]+", "-", job_name).strip("-")[:200]


def head_selection_authority(root, keys: Sequence[str]):
    """The runner's head-wide unittest authority for a discovered key list."""

    from dataclasses import replace
    from pathlib import Path

    from literate_ai.application.pinned_test_dispatch import suite_fallback_pin
    from literate_ai.test_checkpointing import _try_framework_pins

    framework = _try_framework_pins(Path(root))
    if framework is None:
        return suite_fallback_pin(E1_SUITE, tuple(keys)).identity
    return replace(
        framework[0], pipeline=tuple(keys), declared_inputs=(E1_SUITE,)
    ).identity


# --- the independent discovery job ---------------------------------------------------


def discover_job(planned: PlannedJob, *, root, out, python: str) -> list[str]:
    """Write every E1 selection and E2 collection of one job, executing no test."""

    import subprocess
    from pathlib import Path

    from .receipt_evidence_junit import selection_from_collection

    root, out = Path(root), Path(out)
    written = []
    for step in planned.steps:
        if step.evidence == E1_UNITTEST:
            path = out / DISCOVERY_SELECTIONS / f"{step.name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            # The runner's own discovery, in a fresh interpreter at the checkout,
            # exactly as the partition's runner process imports the tests.
            completed = subprocess.run(
                [
                    python,
                    "-c",
                    "import sys; from pathlib import Path; "
                    "from literate_ai.contracts.identity import canonical_json_bytes; "
                    "from literate_ai.test_checkpointing import unittest_selection; "
                    "sys.stdout.buffer.write(canonical_json_bytes(unittest_selection("
                    "Path.cwd(), start_directory=sys.argv[1], pattern=sys.argv[2], "
                    "shard=sys.argv[3] or None, "
                    "durations_path=Path(sys.argv[4]) "
                    "if sys.argv[3] and sys.argv[4] else None)))",
                    E1_START,
                    step.pattern,
                    step.shard,
                    step.durations_path or ".github/ci-module-durations.json",
                ],
                cwd=root,
                capture_output=True,
                check=False,
            )
            if completed.returncode != 0 or not completed.stdout:
                _error("pipeline.discovery_failed", f"no selection for {step.name}")
            path.write_bytes(completed.stdout)
        elif step.evidence == E2_JUNIT:
            path = out / pytest_collection_member(step.junit_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    python,
                    "-m",
                    "pytest",
                    "--collect-only",
                    "-q",
                    "-p",
                    "literate_ai.adapters.pytest_selection_plugin",
                    f"--receipt-selection-out={path}",
                    *step.pytest_arguments,
                ],
                cwd=root,
                capture_output=True,
                check=False,
            )
            if not path.is_file():
                _error("pipeline.discovery_failed", f"no collection for {step.name}")
            # A failed or partial collection refuses here, not at signing.
            selection_from_collection(path.read_bytes())
        else:
            continue
        written.append(path.relative_to(out).as_posix())
    return written


# --- the executing job's collector -------------------------------------------------

RUN_LISTING_SCHEMA = "literate-ai/receipt-evidence-run-listing@1"
DISCOVERY_SELECTIONS = "selections/"
DISCOVERY_COLLECTIONS = "pytest-collections/"


def pytest_collection_member(junit_file: str) -> str:
    return DISCOVERY_COLLECTIONS + junit_file.replace("/", "__") + ".json"


def evidence_directory(workspace, obj_dir):
    """Where the evidence ledger wrote runs for ``workspace`` with ``OBJ_DIR``."""

    import os

    from literate_ai.evidence_ledger import evidence_root

    previous = os.environ.get("OBJ_DIR")
    os.environ["OBJ_DIR"] = str(obj_dir)
    try:
        return evidence_root(workspace)
    finally:
        if previous is None:
            os.environ.pop("OBJ_DIR", None)
        else:
            os.environ["OBJ_DIR"] = previous


def _ledger_runs(evidence) -> list[tuple[dict, dict[str, bytes]]]:
    import json
    from pathlib import Path

    runs = []
    root = Path(evidence)
    for index in sorted(root.glob("*/index.json")):
        run = index.parent
        if run.is_symlink():
            continue
        members = {"index.json": index.read_bytes()}
        for path in sorted(run.rglob("*")):
            if path.is_file() and path != index and not path.is_symlink():
                members["files/" + path.relative_to(run).as_posix()] = path.read_bytes()
        runs.append((json.loads(members["index.json"]), members))
    return runs


def ledger_members(
    evidence, *, step: str = "", gate_suite: str = ""
) -> dict[str, bytes]:
    """The one retained ledger run for a ``$(STEP)`` target or a gate run."""

    found = []
    for value, members in _ledger_runs(evidence):
        paths = [str(node.get("path")) for node in value.get("nodes", [])]
        if step and paths == [f"steps/{step}"]:
            found.append(members)
        elif gate_suite and any(
            path.startswith(f"release/gate/{gate_suite}/") for path in paths
        ):
            # The gate runner's run also holds its parent node and the steps its
            # gates ran; the E4 validator reads only this suite's gate nodes.
            found.append(members)
    if len(found) != 1:
        _error(
            "pipeline.evidence_missing" if not found else "pipeline.evidence_ambiguous",
            f"exactly one evidence run is required for {step or gate_suite}",
        )
    return found[0]


def collect_job(
    planned: PlannedJob,
    *,
    manifest,
    workspace,
    obj_dir,
    discovery,
) -> bytes:
    """Package one executing job's evidence; selections come only from discovery.

    ``discovery`` is the downloaded discovery artifact (a directory) of the
    independent discovery job; E1 selections are copied from it byte for byte and
    E2 JUnit files are checked against its collection before packaging.
    """

    from pathlib import Path

    from .receipt_evidence_junit import (
        JUnitRequirement,
        junit_counts,
        junit_requirement_from_step,
        selection_from_collection,
    )
    from .receipt_evidence_matrix import receipt_evidence_collector_archive

    workspace, obj_dir, discovery = Path(workspace), Path(obj_dir), Path(discovery)
    evidence = evidence_directory(workspace, obj_dir)
    e1, typed = [], []
    for step in planned.steps:
        if step.evidence == E1_UNITTEST:
            selection_path = discovery / DISCOVERY_SELECTIONS / f"{step.name}.json"
            if not selection_path.is_file():
                _error(
                    "pipeline.discovery_missing",
                    f"no discovered selection for {step.name}",
                )
            report = obj_dir / step.report
            e1.append(
                (
                    step.name,
                    E1_INVOCATION.format(pattern=step.pattern),
                    report.read_bytes(),
                    selection_path.read_bytes(),
                )
            )
        elif step.evidence == E2_JUNIT:
            record = discovery / pytest_collection_member(step.junit_file)
            if not record.is_file():
                _error("pipeline.discovery_missing", f"no collection for {step.name}")
            content = (workspace / step.junit_file).read_bytes()
            reviewed = junit_requirement_from_step(
                step.junit_run, guard_run=step.guard_run, junit_file=step.junit_file
            )
            junit_counts(
                content,
                JUnitRequirement(
                    reviewed.file,
                    reviewed.nodes,
                    reviewed.expected,
                    selection_from_collection(record.read_bytes()),
                ),
            )
            typed.append((step.name, E2_JUNIT, {"junit.xml": content}))
        elif step.evidence in (E3_WHEEL, E5_COMMAND):
            typed.append(
                (
                    step.name,
                    step.evidence,
                    ledger_members(evidence, step=step.ledger_step),
                )
            )
        elif step.evidence == E6_STEP:
            # A provisioning fact is attested by the API step conclusion alone; a
            # conditional step also carries its condition proof and, if it ran,
            # its gate's ledger run.
            members: dict[str, bytes] = {}
            if step.proof_step:
                for name, content in ledger_members(
                    evidence, step=step.proof_step
                ).items():
                    members[f"proof/{name}"] = content
                if step.gate_step:
                    try:
                        gate = ledger_members(evidence, step=step.gate_step)
                    except ReceiptEvidencePipelineError as exc:
                        if exc.code != "pipeline.evidence_missing":
                            raise
                        gate = {}
                    for name, content in gate.items():
                        members[f"gate/{name}"] = content
            typed.append((step.name, E6_STEP, members))
        else:
            typed.append(
                (
                    step.name,
                    E4_RELEASE_GATE,
                    ledger_members(
                        evidence, gate_suite=_gate_contract(planned.cell)[0]
                    ),
                )
            )
    return receipt_evidence_collector_archive(manifest, planned.name, e1, typed)


# --- the signer ----------------------------------------------------------------------


def hosted_workspace(platform: str, repository: str) -> str:
    """GitHub-hosted runners check a repository out at a fixed path per OS."""

    name = repository.rstrip("/").rsplit("/", 1)[-1]
    return {
        "linux": f"/home/runner/work/{name}/{name}",
        "macos": f"/Users/runner/work/{name}/{name}",
        "windows": f"D:\\a\\{name}\\{name}",
    }[platform]


def job_requirement(
    planned: PlannedJob,
    *,
    root,
    workspace: str,
    selections: Mapping[str, bytes],
    wheel_identity: str = "",
):
    """The signer's independent requirement for one planned job.

    E1 authority comes from the head's framework pins over the discovered keys;
    E3/E5 argv from the head's Makefile (checkout path mapped to the job's
    workspace); E4 gates and pins from the head; E2 from the workflow text.
    """

    import json
    from pathlib import Path

    from .receipt_evidence_junit import junit_requirement_from_step
    from .receipt_evidence_matrix import (
        ReceiptEvidenceJobRequirement,
        ReceiptEvidenceStepRequirement,
    )
    from .receipt_evidence_steps import (
        reviewed_gate_pins,
        reviewed_step_invocations,
    )
    from .receipt_evidence_typed import ReceiptEvidenceTypedStep

    head = str(Path(root).resolve())
    e1, typed = [], []
    for step in planned.steps:
        if step.evidence == E1_UNITTEST:
            content = selections.get(step.name)
            if content is None:
                _error("pipeline.discovery_missing", f"no selection for {step.name}")
            keys = json.loads(content)["keys"]
            e1.append(
                ReceiptEvidenceStepRequirement(
                    step.name,
                    E1_INVOCATION.format(pattern=step.pattern),
                    E1_SUITE,
                    E1_START,
                    step.pattern,
                    head_selection_authority(root, keys),
                    required_passed=step.required_passed,
                )
            )
        elif step.evidence == E2_JUNIT:
            typed.append(
                ReceiptEvidenceTypedStep(
                    step.name,
                    E2_JUNIT,
                    junit=junit_requirement_from_step(
                        step.junit_run,
                        guard_run=step.guard_run,
                        junit_file=step.junit_file,
                    ),
                )
            )
        elif step.evidence == E6_STEP:
            typed.append(
                ReceiptEvidenceTypedStep(
                    step.name,
                    E6_STEP,
                    step_name=step.step_name,
                    allow_skipped=step.allow_skipped,
                    proof_step=step.proof_step,
                    proof_argv_prefix=step.proof_argv_prefix,
                    gate_step=step.gate_step,
                    gate_argv=(
                        tuple(
                            item.replace(head, workspace)
                            for item in dict(
                                reviewed_step_invocations(root, step.gate_step)
                            )[step.gate_step]
                        )
                        if step.gate_step
                        else ()
                    ),
                )
            )
            continue
        elif step.evidence in (E3_WHEEL, E5_COMMAND):
            if step.direct_argv:
                argv = step.direct_argv
            else:
                lines = dict(
                    reviewed_step_invocations(
                        root, step.make_target, step.make_arguments
                    )
                )
                argv = tuple(
                    item.replace(head, workspace) for item in lines[step.ledger_step]
                )
            typed.append(
                ReceiptEvidenceTypedStep(
                    step.name,
                    step.evidence,
                    ledger_step=step.ledger_step,
                    argv=argv,
                    wheel_identity=wheel_identity if step.evidence == E3_WHEEL else "",
                )
            )
        else:
            suite, gates = _gate_contract(planned.cell, root)
            pins = reviewed_gate_pins(root, suite, gates)
            typed.append(
                ReceiptEvidenceTypedStep(
                    step.name,
                    E4_RELEASE_GATE,
                    gate_suite=suite,
                    gates=tuple((gate, pins[gate]) for gate in gates),
                )
            )
    return ReceiptEvidenceJobRequirement(
        name=planned.name,
        target=planned.target,
        steps=tuple(sorted(e1, key=lambda item: item.step)),
        typed=tuple(sorted(typed, key=lambda item: item.step)),
    )


ZIP_MAX_MEMBERS = 1024
ZIP_MAX_MEMBER_BYTES = 16 * 1024 * 1024
ZIP_MAX_TOTAL_BYTES = 64 * 1024 * 1024


def bounded_zip_members(
    content: bytes,
    *,
    max_members: int = ZIP_MAX_MEMBERS,
    max_member_bytes: int = ZIP_MAX_MEMBER_BYTES,
    max_total_bytes: int = ZIP_MAX_TOTAL_BYTES,
) -> dict[str, bytes]:
    """Every file member of a downloaded ZIP, within finite resource bounds.

    The member count and every declared uncompressed size are checked before any
    member is read; each read then streams with a cap one byte above the declared
    size (so a member expanding beyond its declaration refuses), and the aggregate
    is bounded. Directory entries are skipped; duplicate names refuse.
    """

    import io
    import zipfile

    try:
        bundle = zipfile.ZipFile(io.BytesIO(content))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ReceiptEvidencePipelineError(
            "pipeline.archive_invalid", "not a ZIP archive"
        ) from exc
    with bundle:
        members = [item for item in bundle.infolist() if not item.is_dir()]
        if len(bundle.infolist()) > max_members:
            _error("pipeline.archive_bounds", "too many archive members")
        if any(item.file_size > max_member_bytes for item in members) or (
            sum(item.file_size for item in members) > max_total_bytes
        ):
            _error("pipeline.archive_bounds", "declared archive sizes exceed bounds")
        result: dict[str, bytes] = {}
        total = 0
        for item in members:
            if item.filename in result:
                _error("pipeline.archive_invalid", "duplicate archive member")
            try:
                with bundle.open(item) as stream:
                    data = stream.read(item.file_size + 1)
            except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
                raise ReceiptEvidencePipelineError(
                    "pipeline.archive_invalid", "archive member is corrupt"
                ) from exc
            if len(data) != item.file_size:
                _error("pipeline.archive_bounds", "member size differs from its header")
            total += len(data)
            if total > max_total_bytes:
                _error("pipeline.archive_bounds", "archive exceeds its aggregate bound")
            result[item.filename] = data
    return result


def _archive_member(archive: bytes, name: str) -> bytes | None:
    return bounded_zip_members(archive).get(name)


@dataclass(frozen=True, slots=True, weakref_slot=True)
class VerifiedRunListing:
    """A run's job and artifact membership read from the authoritative API.

    Every archive was downloaded and matched its API-reported digest before it was
    stored here. Only a provenance owner issues one (through
    :func:`_issue_verified_listing`): the exact issued object is registered by
    identity with a seal over its complete content, so a copy, a ``replace`` or a
    reconstruction is never issued, and the nested metadata is read-only.
    """

    repository: str
    run_id: str
    run_attempt: str
    head_sha: str
    workflow_ref: str
    workflow_sha: str
    started_at: int
    finished_at: int
    jobs: Mapping[str, Mapping[str, object]] = field(repr=False)
    discovery: Mapping[str, Mapping[str, object]] = field(repr=False)
    workspace: Mapping[str, str] = field(repr=False)


_ISSUED_LISTINGS: dict[int, tuple[object, str]] = {}


def _frozen(value):
    from types import MappingProxyType

    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _frozen(v) for k, v in value.items()})
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, (list, tuple)):
        return tuple(_frozen(item) for item in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError("listing metadata must be plain data")


def _seal(listing: VerifiedRunListing) -> str:
    import hashlib

    digest = hashlib.sha256()

    def feed(value) -> None:
        if isinstance(value, Mapping):
            digest.update(b"{")
            for key in sorted(value):
                feed(key)
                feed(value[key])
            digest.update(b"}")
        elif isinstance(value, bytes):
            digest.update(b"b%d:" % len(value) + value)
        elif isinstance(value, tuple):
            digest.update(b"[")
            for item in value:
                feed(item)
            digest.update(b"]")
        else:
            text = repr(value).encode()
            digest.update(b"s%d:" % len(text) + text)

    for name in listing.__dataclass_fields__:
        feed(name)
        feed(getattr(listing, name))
    return digest.hexdigest()


def _issue_verified_listing(**fields) -> VerifiedRunListing:
    """For provenance owners only (``adapters.github_run_provenance``)."""

    import weakref

    frozen = {
        key: _frozen(value) if key in ("jobs", "discovery", "workspace") else value
        for key, value in fields.items()
    }
    listing = VerifiedRunListing(**frozen)
    key = id(listing)
    _ISSUED_LISTINGS[key] = (weakref.ref(listing), _seal(listing))
    weakref.finalize(listing, _ISSUED_LISTINGS.pop, key, None)
    return listing


def _require_issued_listing(listing) -> None:
    entry = _ISSUED_LISTINGS.get(id(listing))
    if (
        type(listing) is not VerifiedRunListing
        or entry is None
        or entry[0]() is not listing
    ):
        raise TypeError("sign_run requires the provenance owner's issued listing")
    if _seal(listing) != entry[1]:
        raise TypeError("the issued listing changed after issuance")


def sign_run(
    *,
    root,
    listing: VerifiedRunListing,
    planned: Sequence[PlannedJob],
    candidate,
    project_authority,
    receipt_policy,
    signer,
    store_id: str,
    retained_until: int,
    binding=None,
    revocation_floor=None,
):
    """Admit every planned job from the verified run listing and sign the matrix.

    ``revocation_floor`` (D53) is the revocations floor the producer observed
    (``release_evidence_publication.producer_revocation_floor``); it is signed
    into the matrix. A floor trust policy refuses a matrix without one.

    ``listing`` comes only from the provenance owner, which read job and artifact
    membership from the API and verified every downloaded archive's digest.
    Nothing from an archive chooses which jobs or steps are required: that is
    ``planned``.
    """

    import hashlib
    from pathlib import Path

    from .receipt_evidence_junit import PytestDiscoverySelection
    from .receipt_evidence_matrix import (
        ReceiptEvidenceJob,
        ReceiptEvidenceManifest,
        ReceiptEvidenceSelection,
        prepare_receipt_evidence_matrix,
    )

    _require_issued_listing(listing)

    def digest(content: bytes) -> str:
        return "sha256:" + hashlib.sha256(content).hexdigest()

    requirements, jobs, selections, collections = {}, [], [], []
    for item in planned:
        entry = listing.jobs.get(item.name)
        if entry is None:
            _error("pipeline.job_missing", f"the run has no job {item.name}")
        discovery = listing.discovery.get(item.name)
        discovered: dict[str, bytes] = {}
        needs = any(step.evidence in (E1_UNITTEST, E2_JUNIT) for step in item.steps)
        if needs and discovery is None:
            _error("pipeline.discovery_missing", f"no discovery for {item.name}")
        if discovery is not None:
            archive = bytes(discovery["archive"])
            prefix = str(discovery.get("prefix") or "")
            common = dict(
                job=item.name,
                discovery_job_id=str(discovery["discovery_job_id"]),
                discovery_job_name=str(discovery["discovery_job_name"]),
                run_id=listing.run_id,
                run_attempt=listing.run_attempt,
                head_sha=listing.head_sha,
                target=str(discovery["target"]),
                artifact_id=str(discovery["artifact_id"]),
                artifact_name=str(discovery["artifact_name"]),
                artifact_digest=digest(archive),
            )
            if prefix:
                archive = _rebase_archive(archive, prefix)
                common["artifact_digest"] = digest(archive)
        for step in item.steps:
            if step.evidence == E1_UNITTEST:
                member = _archive_member(
                    archive, f"{DISCOVERY_SELECTIONS}{step.name}.json"
                )
                if member is None:
                    _error("pipeline.discovery_missing", f"no selection {step.name}")
                discovered[step.name] = member
                selections.append(
                    ReceiptEvidenceSelection(
                        step=step.name,
                        member_digest=digest(member),
                        archive=archive,
                        **common,
                    )
                )
            elif step.evidence == E2_JUNIT:
                member = _archive_member(
                    archive, pytest_collection_member(step.junit_file)
                )
                if member is None:
                    _error("pipeline.discovery_missing", f"no collection {step.name}")
                collections.append(
                    PytestDiscoverySelection(
                        step=step.name,
                        junit_file=step.junit_file,
                        member_digest=digest(member),
                        archive=archive,
                        **common,
                    )
                )
        requirements.setdefault(item.cell, []).append(
            job_requirement(
                item,
                root=root,
                workspace=str(listing.workspace[item.name]),
                selections=discovered,
                wheel_identity=str(entry.get("wheel_identity") or ""),
            )
        )
        job_archive = bytes(entry["archive"])
        jobs.append(
            ReceiptEvidenceJob(
                item.cell,
                item.name,
                str(entry["job_id"]),
                listing.run_id,
                listing.run_attempt,
                listing.head_sha,
                str(entry["conclusion"]),
                str(entry["artifact_id"]),
                str(entry["artifact_name"]),
                digest(job_archive),
                job_archive,
                tuple(tuple(item) for item in entry.get("steps") or ()),
            )
        )
    manifest = ReceiptEvidenceManifest(
        listing.repository,
        listing.run_id,
        listing.run_attempt,
        listing.head_sha,
        listing.workflow_ref,
        listing.workflow_sha,
        tuple(
            (cell, tuple(sorted(items, key=lambda item: item.name)))
            for cell, items in sorted(requirements.items())
        ),
        listing.started_at,
        listing.finished_at,
    )
    return prepare_receipt_evidence_matrix(
        candidate,
        project_authority=project_authority,
        receipt_policy=receipt_policy,
        manifest=manifest,
        jobs=tuple(jobs),
        selections=tuple(selections),
        source_root=Path(root),
        signer=signer,
        store_id=store_id,
        retained_until=retained_until,
        binding=binding,
        pytest_selections=tuple(collections),
        revocation_floor=revocation_floor,
    )


def _rebase_archive(archive: bytes, prefix: str) -> bytes:
    """One macOS row's members of a per-Python discovery archive, unprefixed."""

    import io
    import zipfile

    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as target:
        for name, content in sorted(bounded_zip_members(archive).items()):
            if name.startswith(prefix):
                target.writestr(
                    zipfile.ZipInfo(name.removeprefix(prefix), (1980, 1, 1, 0, 0, 0)),
                    content,
                )
    return stream.getvalue()


__all__ = [
    "RUN_LISTING_SCHEMA",
    "VerifiedRunListing",
    "bounded_zip_members",
    "collect_job",
    "discover_job",
    "hosted_workspace",
    "job_requirement",
    "ledger_members",
    "pytest_collection_member",
    "sign_run",
    "E1_INVOCATION",
    "E6_STEP",
    "REVIEWED_STEPS",
    "reviewed_steps",
    "step_digest",
    "GATE_SUITE",
    "PlannedJob",
    "PlannedStep",
    "ReceiptEvidencePipelineError",
    "artifact_slug",
    "head_selection_authority",
    "job_instances",
    "matrix_text",
    "plan_job",
    "plan_run",
    "planned_job",
    "release_action_job",
]
