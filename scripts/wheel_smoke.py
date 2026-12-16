"""Build and verify the declared wheel from outside the source checkout."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path, PurePosixPath
from threading import RLock

from literate_ai.adapters.builders import run_bounded_process
from literate_ai.adapters.html_publication import html_output_path, read_output
from literate_ai.adapters.qualified_wheel_installation import (
    export_qualified_wheel,
    staged_qualified_wheel,
)
from literate_ai.contracts import canonical_identity
from literate_ai.contracts.html_observability import HtmlArtifact
from literate_ai.evidence_ledger import (
    EvidenceNode,
    attach_run,
    retained_directory,
)
from literate_ai.release_files import (
    SCHEMA as RELEASE_FILES_SCHEMA,
)
from literate_ai.release_files import (
    file_identity,
    release_file_path,
    validate_release_files,
)
from literate_ai.remote_worker_bootstrap import _create_python_environment
from literate_ai.repository_urls import canonical_repository_origin

REQUIRED_SOURCE_TO_SPECIFICATION_SKILLS = {
    "api-surface",
    "architecture",
    "behavior-state",
    "operations",
    "security",
    "tests",
}

STANDARD_BINDING_PROBE = (
    "import json; "
    "from literate_ai.adapters.standard_lifecycle_binding import "
    "observe_installed_framework_distribution; "
    "from literate_ai.contracts import load_current_standard_lifecycle_policy; "
    "d=observe_installed_framework_distribution(); "
    "p=load_current_standard_lifecycle_policy(); "
    "print(json.dumps({'distribution':d.identity.uri,'policy':p.identity.uri,"
    "'members':len(d.members)},sort_keys=True))"
)

INSTALLED_RUNTIME_RESOURCE_PROBE = """
import json
from importlib.resources import files

package = files("literate_ai.project_template")
required = (
    "docs/impact-map.json",
    "workflows/production/staging/dev/workflow.md",
    "routing/production/staging/dev/routing.json",
    "skills/agent/record-user-directed-work/SKILL.md",
    "skills/agent/author-instructional-videos/SKILL.md",
    "flavors/os-windows/standard-command-profile.json",
)
missing = [
    relative for relative in required if not package.joinpath(relative).is_file()
]
guard = files("literate_ai").joinpath("remote_source_guard.py")
if missing or not guard.is_file():
    raise SystemExit(
        "installed wheel lacks runtime resources: "
        + json.dumps({"guard": guard.is_file(), "missing": missing}, sort_keys=True)
    )
print(json.dumps({"guard": True, "project_template": list(required)}, sort_keys=True))
"""

INSTALLED_WORKER_CPU_PROBE = """
import json
import runpy
import sys
import unittest
from pathlib import Path
from literate_ai import worker_pressure_probe
from literate_ai.adapters import worker_pressure

prefix = Path(sys.prefix).resolve(strict=True)
for module in (worker_pressure_probe, worker_pressure):
    if not Path(module.__file__).resolve(strict=True).is_relative_to(prefix):
        raise RuntimeError("worker pressure probe did not load the installed wheel")
case = "test_native_windows_local_and_receiver_cpu_satisfy_required_policy"
loaded = runpy.run_path(sys.argv[1])
suite = unittest.TestSuite([loaded["WindowsCpuTests"](case)])
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.testsRun != 1 or not result.wasSuccessful():
    raise RuntimeError("installed native worker CPU acceptance failed")
print(json.dumps({
    "case": case,
    "platform": sys.platform,
    "status": "skipped" if result.skipped else "passed",
    "skip_reasons": [reason for _test, reason in result.skipped],
    "installed_module_origins_verified": True,
    "receiver_transport": "local-child",
}))
"""

INSTALLED_PROJECT_COMMAND_IMPORT_PROBE = """
import hashlib
import json
import runpy
import sys
import unittest
from pathlib import Path

prefix = Path(sys.prefix).resolve(strict=True)
if not sys.flags.isolated or sys.prefix == sys.base_prefix:
    raise RuntimeError("isolated installed interpreter required")
fixture = Path(sys.argv[1]).resolve(strict=True)
fixture_digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
loaded = runpy.run_path(str(fixture))
case_type = loaded['ProjectCommandImportTests']
inventory = unittest.defaultTestLoader.getTestCaseNames(case_type)
required = {
    'test_project_import_does_not_initialize_optional_schema_parsers',
    'test_mac_command_still_rejects_strict_schema_violation',
}
if set(inventory) != required:
    raise RuntimeError("installed project startup case inventory changed")
suite = unittest.TestSuite(case_type(name) for name in inventory)
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.testsRun != len(required) or not result.wasSuccessful() or result.skipped:
    raise RuntimeError("installed project startup/MAC controls failed or skipped")
modules = {}
for name, module in tuple(sys.modules.items()):
    if name == 'literate_ai' or name.startswith('literate_ai.'):
        path = getattr(module, '__file__', None)
        if path is None or not Path(path).resolve(strict=True).is_relative_to(prefix):
            raise RuntimeError("startup probe imported framework outside installation")
        modules[name] = Path(path).resolve(strict=True)
selected = ('literate_ai.cli.project', 'literate_ai.adapters.mac_project_contract')
if not set(selected) <= modules.keys():
    raise RuntimeError("startup probe did not execute the installed command adapter")
if hashlib.sha256(fixture.read_bytes()).hexdigest() != fixture_digest:
    raise RuntimeError("startup fixture changed during installed execution")
print(json.dumps({
    'status': 'passed',
    'platform': sys.platform,
    'selected': len(inventory),
    'passed': result.testsRun,
    'skipped': 0,
    'cases': inventory,
    'fixture_sha256': fixture_digest,
    'installed_module_origins_verified': True,
    'framework_module_count': len(modules),
    'modules': {name: {
        'relative_path': modules[name].relative_to(prefix).as_posix(),
        'sha256': hashlib.sha256(modules[name].read_bytes()).hexdigest(),
    } for name in selected},
}, sort_keys=True))
"""

INSTALLED_WINDOWS_RETAINED_PROBE = """
import importlib
import json
import sys
import unittest
from pathlib import Path

repository, installation, mode, case_name = sys.argv[1:]
repository = Path(repository).resolve(strict=True)
installation = Path(installation).resolve(strict=True)
if sys.platform != "win32" or mode not in {"base", "installed"}:
    raise RuntimeError("actual Windows base or installed interpreter required")
if not sys.flags.isolated:
    raise RuntimeError("isolated Python startup required")
if mode == "base":
    if not sys.flags.no_site or sys.prefix != sys.base_prefix:
        raise RuntimeError("base interpreter must disable ambient site processing")
    packages = installation / "Lib" / "site-packages"
    if not packages.is_dir():
        raise RuntimeError("canonical installed site-packages unavailable")
    sys.path.insert(0, str(packages))
elif (
    Path(sys.prefix).resolve(strict=True) != installation
    or sys.prefix == sys.base_prefix
):
    raise RuntimeError("canonical installed interpreter required")


def require_installed_origins():
    paths = {}
    for name, module in tuple(sys.modules.items()):
        if name == "literate_ai" or name.startswith("literate_ai."):
            path = getattr(module, "__file__", None)
            if path is None or not Path(path).resolve(strict=True).is_relative_to(
                installation
            ):
                raise RuntimeError(
                    "retained probe imported framework outside installation"
                )
            paths[name] = str(Path(path).resolve(strict=True))
    if not paths:
        raise RuntimeError("retained probe did not import the installed framework")
    return paths


import literate_ai

require_installed_origins()
# Only the maintained test package is selected here. The checkout's src/ is
# never added, and every framework module is checked again after execution.
sys.path.insert(0, str(repository))
module = importlib.import_module("tests.critical.test_retained_project_environment")
case_type = module.RetainedOutputCommandPathTests
inventory = unittest.defaultTestLoader.getTestCaseNames(case_type)
if case_name not in inventory:
    raise RuntimeError("unknown maintained retained-environment case")
suite = unittest.TestSuite([case_type(case_name)])
expected = {case_type(case_name).id()}
required = {
    case_type("test_actual_windows_command_and_late_source_or_context_drift").id(),
    case_type("test_missing_captured_python_dll_refuses_fresh_native_workspace").id(),
}
result = unittest.TextTestRunner(verbosity=2).run(suite)
skipped = {case.id(): reason for case, reason in result.skipped}
if (
    result.testsRun != len(expected)
    or not result.wasSuccessful()
    or required & set(skipped)
):
    raise RuntimeError(
        "installed native retained command/environment acceptance failed"
    )
origins = require_installed_origins()
print(
    json.dumps(
        {
            "platform": sys.platform,
            "mode": mode,
            "status": "passed",
            "interpreter": str(Path(sys.executable).resolve(strict=True)),
            "ambient_site_disabled": bool(sys.flags.no_site),
            "installed_module_origins_verified": True,
            "framework_modules": sorted(origins),
            "inventory": inventory,
            "cases": [
                {
                    "id": name,
                    "status": "skipped" if name in skipped else "passed",
                    "reason": skipped.get(name),
                }
                for name in sorted(expected)
            ],
            "summary": {
                "selected": result.testsRun,
                "passed": result.testsRun - len(skipped),
                "skipped": len(skipped),
                "failed": 0,
            },
        }
    )
)
"""

INSTALLED_EVIDENCE_SIGNATURE_PROBE = """
import json
import tempfile
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from literate_ai.security.evidence.github_oidc import (
    GITHUB_OIDC_ISSUER, EvidenceOidcError, GitHubEvidenceIdentityPolicy,
    GitHubEvidenceIdentityRequest, GitHubIssuerKeySet, verify_github_evidence_identity,
    verify_github_run_evidence,
)
from dataclasses import replace
from pathlib import Path
from literate_ai.adapters.evidence_storage import FileSystemEvidenceStore
from literate_ai.application.evidence_resolution import (
    ConfiguredEvidenceResolver, resolve_statement_evidence,
)
from literate_ai.application.evidence_verification import (
    verify_run_evidence_graph, verify_retained_evidence_graph,
)
from literate_ai.security.evidence.retention import SignedEvidenceRetention
from literate_ai.security.evidence.graph import (
    EvidenceRunRequirement, EvidenceVerificationState,
)
from literate_ai.contracts.identity import canonical_identity
from literate_ai.security.evidence import (
    DerivationRun, EvidenceArtifact, EvidenceLocator, EvidenceNotFoundError,
    EvidenceStorageError,
    EvidenceRunContext, EvidenceStatement, EvidenceSignerRule, EvidenceTrustPolicy,
    EvidenceRevocations, RunEvidenceExpectation, EvidenceTrustError, check_run_evidence,
    DsseEnvelope, DsseError, Ed25519EvidenceSigner, verify_ed25519_envelope,
)

# Deterministic disposable test key; never an operational credential.
signer = Ed25519EvidenceSigner(bytes(range(32)))
media = "application/vnd.in-toto+json"
payload = b"installed wheel signature primitive"
envelope = DsseEnvelope.from_bytes(signer.sign(media, payload).to_bytes())
verified = verify_ed25519_envelope(
    envelope, trusted_public_keys=(signer.public_key,), expected_payload_type=media,
)
assert verified.payload is envelope.payload
assert verified.payload == payload
assert verified.signer_key_identities == (signer.key_identity,)
try:
    verify_ed25519_envelope(
        replace(envelope, payload=b"substituted"),
        trusted_public_keys=(signer.public_key,), expected_payload_type=media,
    )
except DsseError:
    pass
else:
    raise SystemExit("installed signature verifier admitted a substituted payload")
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory).resolve()
    writer = FileSystemEvidenceStore(root, writable=True)
    subject = writer.put_bytes(b"source manifest", media_type="application/json")
    inputs = writer.put_bytes(b"specification", media_type="text/plain")
    journal = writer.put_bytes(b"journal", media_type="application/json")
    context = EvidenceRunContext(
        "wheel-probe", "local-wheel-probe", "0" * 40,
        canonical_identity("workflow"), canonical_identity("target"), 0, 1,
    )
    run = DerivationRun(context, subject,
                        (EvidenceArtifact("spec", inputs),), journal, "passed")
    run_envelope = signer.sign(media, EvidenceStatement(run).to_bytes())
    rule = EvidenceSignerRule(
        signer.public_key, "local:wheel-probe", (context.repository,),
        (context.workflow,), (context.target,), (run.SCHEMA,), (), 0, 100,
    )
    policy = EvidenceTrustPolicy((rule,), 1, 10, 10, 0, 10, 1)
    revocations = EvidenceRevocations(1, 10, (), (), ())
    expectation = RunEvidenceExpectation(
        run.SCHEMA, subject, context.invocation_id, context.repository,
        context.revision, context.workflow, context.target, 0, 2, (),
    )
    checked = check_run_evidence(run_envelope, expectation=expectation,
        policy=policy, revocations=revocations, now=2)
    signed = checked.authenticated
    assert signed.payload is run_envelope.payload
    try:
        check_run_evidence(run_envelope,
            expectation=replace(expectation, revision="f" * 40),
            policy=policy, revocations=revocations, now=2)
    except EvidenceTrustError:
        pass
    else:
        raise SystemExit("installed policy checker admitted the wrong revision")
    resolver = ConfiguredEvidenceResolver({"local": FileSystemEvidenceStore(root)})
    resolved = resolve_statement_evidence(signed.statement, resolver, locators=tuple(
        EvidenceLocator("local", reference, 2)
        for reference in (subject, inputs, journal)
    ))
    assert {item.reference: item.content for item in resolved} == {
        subject: b"source manifest", inputs: b"specification", journal: b"journal",
    }
    envelope_ref = writer.put_bytes(run_envelope.to_bytes(),
        media_type="application/vnd.dsse.envelope.v1+json")
    requirement = EvidenceRunRequirement(envelope_ref, expectation, (), (
        ("input/spec", inputs), ("journal", journal), ("subject", subject),
    ))
    graph_arguments = dict(requirements=(requirement,), resolver=resolver,
        locators=tuple(EvidenceLocator("local", ref, 2)
                       for ref in (envelope_ref, subject, inputs, journal)),
        policy=policy)
    states = iter((EvidenceVerificationState(2, revocations),
                   EvidenceVerificationState(3, revocations)))
    graph = verify_run_evidence_graph(envelope_ref,
        current_state=lambda: next(states), **graph_arguments)
    assert len(graph.runs) == 1 and len(graph.objects) == 4
    assert graph.runs[0][1].checked_at == 3
    assert graph.runs[0][1].authenticated.payload == run_envelope.payload
    states = iter((EvidenceVerificationState(2, revocations),
        EvidenceVerificationState(3, replace(revocations,
            issued_at=3, invocation_ids=(context.invocation_id,)))))
    try:
        verify_run_evidence_graph(envelope_ref,
            current_state=lambda: next(states), **graph_arguments)
    except EvidenceTrustError as error:
        assert error.code == "evidence.trust.invocation-revoked"
    else:
        raise SystemExit("installed graph verifier ignored post-read revocation")
    retention = []
    for ref in (envelope_ref, subject, inputs, journal):
        locator = EvidenceLocator("local", ref, 10)
        retention.append(SignedEvidenceRetention(locator,
            signer.sign(media, EvidenceStatement(locator).to_bytes()).to_bytes()))
    retained_policy = replace(policy, signers=(replace(rule,
        predicate_types=tuple(sorted((run.SCHEMA, EvidenceLocator.SCHEMA))),
        store_ids=("local",)),))
    states = iter((EvidenceVerificationState(2, revocations),
                   EvidenceVerificationState(3, revocations)))
    retained_arguments = dict(requirements=(requirement,), resolver=resolver,
        policy=retained_policy, current_state=lambda: next(states))
    retained = verify_retained_evidence_graph(envelope_ref,
        retention=tuple(retention), **retained_arguments)
    assert len(retained.retention) == 4 and len(retained.graph.objects) == 4
    assert retained.graph.final_state.now == 3
    try:
        verify_retained_evidence_graph(envelope_ref,
            retention=tuple(retention[:-1]), **retained_arguments)
    except EvidenceStorageError as error:
        assert error.code == "evidence.storage.not-found"
    else:
        raise SystemExit("installed graph verifier admitted missing retention proof")
    # Synthetic issuer fixture: packaging qualification, not a live CI attestation.
    issuer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(issuer.public_key(), as_dict=True)
    issuer_jwk.update(kid="fixture", alg="RS256", use="sig")
    keys = GitHubIssuerKeySet(json.dumps({"keys": [issuer_jwk]}).encode(), 1, 10)
    oidc_expectation = replace(expectation,
        repository="https://github.com/example/project")
    oidc_policy = GitHubEvidenceIdentityPolicy(tuple(sorted({
        "sub": "repo:example/project:ref:refs/heads/main",
        "repository": "example/project", "repository_id": "1",
        "repository_owner_id": "2", "workflow_ref": "reviewed-workflow",
        "workflow_sha": "0" * 40, "event_name": "push", "ref": "refs/heads/main",
        "runner_environment": "github-hosted",
    }.items())), context.workflow, (context.target,))
    oidc_run = replace(run, context=replace(context,
        repository=oidc_expectation.repository))
    oidc_envelope = signer.sign(
        media, EvidenceStatement(oidc_run).to_bytes()).to_bytes()
    oidc_ref = writer.put_bytes(oidc_envelope,
        media_type="application/vnd.dsse.envelope.v1+json")
    oidc_request = GitHubEvidenceIdentityRequest(oidc_ref, signer.public_key,
        oidc_expectation, "1", "1", "2", canonical_identity("fixture challenge"))
    oidc_claims = dict(oidc_policy.claims)
    oidc_claims.update(iss=GITHUB_OIDC_ISSUER, aud=oidc_request.audience(oidc_policy),
        sha="0" * 40, run_id="1", run_attempt="1", check_run_id="2",
        jti="fixture-token", iat=1, nbf=1, exp=10)
    token = jwt.encode(oidc_claims, issuer, algorithm="RS256",
        headers={"kid": "fixture"}).encode()
    identity = verify_github_evidence_identity(token, request=oidc_request,
        policy=oidc_policy, key_set=keys, now=2)
    assert identity.request_identity == oidc_request.identity
    live_run = verify_github_run_evidence(token, oidc_envelope,
        request=oidc_request, policy=oidc_policy, key_set=keys, now=2)
    assert live_run.authenticated.statement.predicate == oidc_run
    assert live_run.envelope == oidc_envelope
    try:
        verify_github_evidence_identity(token,
            request=replace(oidc_request, challenge=canonical_identity("different")),
            policy=oidc_policy, key_set=keys, now=2)
    except EvidenceOidcError as error:
        assert error.code == "evidence.oidc.token-invalid"
    else:
        raise SystemExit("installed identity verifier admitted another audience")
    missing = replace(subject, digest="f" * 64)
    try:
        resolver.resolve_many(
            (missing,), locators=(EvidenceLocator("local", missing, 2),),
        )
    except EvidenceNotFoundError:
        pass
    else:
        raise SystemExit("installed evidence resolver admitted a missing blob")
print(json.dumps({"round_trip": True, "tamper_rejected": True,
                  "stored_statement_evidence": True, "missing_blob_refused": True,
                  "policy_checked": True, "wrong_run_refused": True,
                  "graph_verified": True, "mid_read_revocation_refused": True,
                  "retention_checked": True, "missing_retention_refused": True,
                  "oidc_fixture_verified": True, "oidc_audience_refused": True,
                  "oidc_run_possession_verified": True,
                  "signer_key_identity": signer.key_identity}, sort_keys=True))
"""


_TIMING_REPORT: Path | None = None
_TIMINGS: list[dict[str, object]] = []
_TIMING_LOCK = RLock()


@contextmanager
def _timed(label: str):
    started = time.monotonic()
    successful = False
    try:
        yield
        successful = True
    finally:
        if _TIMING_REPORT is not None:
            with _TIMING_LOCK:
                _record_timing(label, started, successful)


def _record_timing(label: str, started: float, successful: bool) -> None:
    if _TIMING_REPORT is not None:
        _TIMINGS.append(
            {
                "stage": label,
                "seconds": round(time.monotonic() - started, 6),
                "successful": successful,
            }
        )
        _TIMING_REPORT.parent.mkdir(parents=True, exist_ok=True)
        temporary = _TIMING_REPORT.with_name(_TIMING_REPORT.name + ".tmp")
        _write_canonical_json(
            temporary,
            {
                "schema": "literate-ai/wheel-smoke-timings@1",
                "spans": _TIMINGS,
            },
        )
        temporary.replace(_TIMING_REPORT)


def _create_environment_command(directory: Path) -> tuple[str, ...]:
    # Preserve the canonical copied-interpreter/libpython builder, but run it
    # under its own clean environment: stdlib venv otherwise forwards ambient
    # Python startup policy to ensurepip's child before our run() wrapper.
    if os.path.lexists(directory):
        raise RuntimeError("preserve the existing wheel runtime")
    source = Path(_create_python_environment.__code__.co_filename).resolve(strict=True)
    with source.open("rb") as stream:
        source_bytes = stream.read(1024 * 1024 + 1)
    if len(source_bytes) > 1024 * 1024:
        raise RuntimeError("canonical environment builder exceeds its source bound")
    loader = """
import hashlib, sys, types
from pathlib import Path
source = Path(sys.argv[1])
with source.open("rb") as stream:
    raw = stream.read(1024 * 1024 + 1)
if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != sys.argv[2]:
    raise RuntimeError("canonical environment builder source changed")
module = types.ModuleType("_wheel_smoke_environment_builder")
module.__file__ = str(source)
sys.modules[module.__name__] = module
exec(compile(raw, str(source), "exec"), module.__dict__)
target = Path(sys.argv[3])
if target.exists() or target.is_symlink():
    raise RuntimeError("preserve the existing wheel runtime")
module._create_python_environment(target)
"""
    return (
        sys.executable,
        "-I",
        "-B",
        "-c",
        loader,
        str(source),
        hashlib.sha256(source_bytes).hexdigest(),
        str(directory),
    )


def _environment_python(directory: Path) -> Path:
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _create_environment(directory: Path) -> dict[str, object]:
    with _timed("venv.create"):
        run(*_create_environment_command(directory))
        return _runtime_record_scope(_environment_python(directory), mode="seed")


def _remotes_stripped_parent(repository: Path, destination: Path, revision: str) -> str:
    """Return a local ``--from`` locator that cannot follow ``origin`` to GitHub."""

    run("git", "clone", "--bare", "--no-local", str(repository), str(destination))
    remotes = run("git", "--git-dir", str(destination), "remote").stdout.split()
    for name in remotes:
        run("git", "--git-dir", str(destination), "remote", "remove", name)
    return f"{destination.resolve().as_uri()}#{revision}"


_COLOR_FORCING_ENVIRONMENT_VARIABLES = (
    "FORCE_COLOR",
    "PYTHON_COLORS",
    "CLICOLOR_FORCE",
)


_INTERPRETER_RESOLUTION_ENVIRONMENT_VARIABLES = (
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONPYCACHEPREFIX",
    "VIRTUAL_ENV",
    "__PYVENV_LAUNCHER__",
)


@contextmanager
def _runtime_directory():
    # Canonicalize our new workspace before passing owned snapshots to path guards.
    root = Path(tempfile.mkdtemp(prefix="literate-wheel-smoke-")).resolve(strict=True)
    with retained_directory(
        root,
        node_path="installed/wheel-smoke/runtime",
        operation="installed.wheel-smoke.runtime",
        role="wheel-smoke-workspace",
    ) as retained:
        yield retained


def _subprocess_environment() -> dict[str, str]:
    """Keep caller Python startup policy outside the isolated wheel runtime.

    An inherited ``PYTHONPATH`` can mix the checkout with the installed wheel;
    a bytecode-cache prefix can make pip RECORD name files outside its owned
    environment. Package-index and proxy policy remain available; build origin
    is supplied separately by the reviewed caller.
    """

    sanitized = {
        key: value
        for key, value in os.environ.items()
        if (name := key.upper() if os.name == "nt" else key)
        not in _COLOR_FORCING_ENVIRONMENT_VARIABLES
        and name not in _INTERPRETER_RESOLUTION_ENVIRONMENT_VARIABLES
        and not name.startswith("PYTHON")
    }
    sanitized["NO_COLOR"] = "1"
    return sanitized


def qualify_installed_project_command_imports(repository, python, cwd):
    fixture = repository / "tests/smoke/test_project_command_imports.py"
    expected_fixture = hashlib.sha256(fixture.read_bytes()).hexdigest()
    observed = json.loads(
        run(
            str(python),
            "-I",
            "-c",
            INSTALLED_PROJECT_COMMAND_IMPORT_PROBE,
            str(fixture),
            cwd=cwd,
        ).stdout
    )
    if (
        observed["status"] != "passed"
        or observed["selected"] != 2
        or observed["passed"] != 2
        or observed["skipped"] != 0
        or observed["fixture_sha256"] != expected_fixture
        or hashlib.sha256(fixture.read_bytes()).hexdigest() != expected_fixture
        or observed["installed_module_origins_verified"] is not True
    ):
        raise RuntimeError("installed startup/MAC evidence mismatch")
    for name, relative in (
        ("literate_ai.cli.project", "src/literate_ai/cli/project.py"),
        (
            "literate_ai.adapters.mac_project_contract",
            "src/literate_ai/adapters/mac_project_contract.py",
        ),
    ):
        expected = hashlib.sha256((repository / relative).read_bytes()).hexdigest()
        if observed["modules"][name]["sha256"] != expected:
            raise RuntimeError("installed startup module differs from candidate source")
    return observed


def qualify_installed_windows_retained_context(repository, installation, python, cwd):
    if sys.platform != "win32":
        return {
            "status": "skipped",
            "reason": "requires actual Windows PE commands and system context",
            "results": [],
        }
    test_path = repository / "tests/critical/test_retained_project_environment.py"
    module = ast.parse(test_path.read_bytes())
    case_type = next(
        node
        for node in module.body
        if isinstance(node, ast.ClassDef)
        and node.name == "RetainedOutputCommandPathTests"
    )
    inventory = sorted(
        node.name
        for node in case_type.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    )
    required = {
        "test_actual_windows_command_and_late_source_or_context_drift",
        "test_missing_captured_python_dll_refuses_fresh_native_workspace",
    }
    if not required <= set(inventory):
        raise RuntimeError("required native retained cases are missing")
    reports = []
    for mode, interpreter, flags in (
        ("base", Path(sys._base_executable).resolve(strict=True), ("-I", "-S")),
        ("installed", python, ("-I",)),
    ):
        cases = []
        modules = set()
        for case in inventory:
            result = run_bounded_process(
                (
                    str(interpreter),
                    *flags,
                    "-c",
                    INSTALLED_WINDOWS_RETAINED_PROBE,
                    str(repository),
                    str(installation),
                    mode,
                    case,
                ),
                cwd=cwd,
                environment=_subprocess_environment(),
                timeout_seconds=300,
                stdout_limit_bytes=1024 * 1024,
                stderr_limit_bytes=1024 * 1024,
                error_prefix="wheel.windows-retained",
                terminate_descendants=True,
            )
            if result.returncode:
                detail = result.stderr.decode(errors="replace")[-4000:]
                raise RuntimeError(f"installed retained {mode}/{case} failed: {detail}")
            observed = json.loads(result.stdout)
            if (
                observed["status"] != "passed"
                or observed["mode"] != mode
                or sorted(observed["inventory"]) != inventory
                or not observed["installed_module_origins_verified"]
                or len(observed["cases"]) != 1
                or not observed["cases"][0]["id"].endswith("." + case)
            ):
                raise RuntimeError("installed retained case identity mismatch")
            cases.append(
                {**observed["cases"][0], "elapsed_seconds": result.elapsed_seconds}
            )
            modules.update(observed["framework_modules"])
        if any(
            case["status"] != "passed"
            for case in cases
            if case["id"].rsplit(".", 1)[1] in required
        ):
            raise RuntimeError("required native retained case did not pass")
        skipped = sum(case["status"] == "skipped" for case in cases)
        reports.append(
            {
                "mode": mode,
                "platform": "win32",
                "status": "passed",
                "installed_module_origins_verified": True,
                "framework_modules": sorted(modules),
                "case_timeout_seconds": 300,
                "fixture_sha256": hashlib.sha256(test_path.read_bytes()).hexdigest(),
                "cases": cases,
                "summary": {
                    "selected": len(cases),
                    "passed": len(cases) - skipped,
                    "skipped": skipped,
                    "failed": 0,
                },
            }
        )
    return {"status": "passed", "results": reports}


def run(
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    # Record stable operation labels, never argv, credentials or workspace paths.
    label = f"subprocess.{sys._getframe(1).f_code.co_name}.{Path(args[0]).name}"
    with _timed(label):
        completed = subprocess.run(
            args,
            cwd=cwd,
            check=False,
            text=True,
            capture_output=True,
            env=env if env is not None else _subprocess_environment(),
        )
        if completed.returncode != 0:
            command = Path(args[0]).name if args else "subprocess"
            # Debug events fill stderr, so the command's own error report is
            # usually on stdout; keep both.
            detail = "\n".join(
                f"{name}: {text.strip()[-4000:]}"
                for name, text in (
                    ("stdout", completed.stdout),
                    ("stderr", completed.stderr),
                )
                if text and text.strip()
            )
            raise RuntimeError(
                f"wheel smoke command {command!r} failed with status "
                f"{completed.returncode}:\n{detail}"
            )
        return completed


_RUNTIME_RECORD_SCOPE = r"""
import csv, json, site, sys, sysconfig
from pathlib import Path

mode, expected, wheel_hash = sys.argv[1:]
if mode not in {"seed", "framework", "unsafe-seed", "unsafe-framework"}:
    raise RuntimeError("closed installed RECORD probe mode required")
prefix = Path(sys.prefix).resolve(strict=True)
packages = Path(sysconfig.get_path("purelib")).resolve(strict=True)
if not packages.is_relative_to(prefix):
    raise RuntimeError("runtime site-packages escaped its prefix")
infos = sorted(packages.glob("*.dist-info"))
if not 1 <= len(infos) <= 256:
    raise RuntimeError("bounded installed distribution inventory required")
outside, distributions = {}, {}
rows_seen = bytes_seen = 0
for info in infos:
    name = (
        info.name.removesuffix(".dist-info").rsplit("-", 1)[0].replace("_", "-").lower()
    )
    with (info / "RECORD").open("rb") as stream:
        raw = stream.read(8 * 1024**2 + 1)
    bytes_seen += len(raw)
    if len(raw) > 8 * 1024**2 or bytes_seen > 64 * 1024**2 or name in distributions:
        raise RuntimeError("installed RECORD inventory exceeds its envelope")
    distributions[name] = info
    for row in csv.reader(raw.decode().splitlines()):
        rows_seen += 1
        if len(row) != 3 or not row[0] or len(row[0]) > 32768 or rows_seen > 100000:
            raise RuntimeError("bounded installed RECORD member required")
        located = packages.joinpath(row[0]).resolve(strict=True)
        if not located.is_relative_to(prefix):
            if located.suffix != ".pyc":
                raise RuntimeError("unexpected non-bytecode escape in fixture")
            outside[name] = outside.get(name, 0) + 1
if "pip" not in distributions:
    raise RuntimeError("actual seeded pip RECORD required")
unsafe = mode.startswith("unsafe-")
if unsafe:
    if outside.get("pip", 0) < 1:
        raise RuntimeError("counterexample did not reproduce escaping seeded pip")
elif outside:
    raise RuntimeError("installed RECORD path escaped the isolated runtime")
if not unsafe and (
    sys.pycache_prefix is not None
    or sys.flags.optimize
    or not __debug__
    or site.ENABLE_USER_SITE
):
    raise RuntimeError("ambient Python startup policy entered isolated runtime")
result = {
    "mode": mode,
    "records_checked": rows_seen,
    "distributions_checked": len(infos),
    "all_record_paths_contained": not outside,
    "seeded_pip_record_checked": True,
    "outside_record_counts": outside,
}
if mode.endswith("framework"):
    import literate_ai
    from literate_ai.remote_worker_bootstrap import (
        WorkerBootstrapError,
        installed_distribution_identity,
    )

    if not Path(literate_ai.__file__).resolve(strict=True).is_relative_to(prefix):
        raise RuntimeError("source framework import refused")
    info = distributions.get("literate-ai")
    if info is None:
        raise RuntimeError("actual candidate framework installation required")
    direct = json.loads((info / "direct_url.json").read_bytes())
    if direct["archive_info"].get("hashes", {}).get("sha256") != wheel_hash:
        raise RuntimeError("candidate wheel input hash differs")
    if unsafe:
        if outside.get("literate-ai", 0) < 1:
            raise RuntimeError(
                "counterexample did not reproduce escaping framework RECORD"
            )
        try:
            installed_distribution_identity(prefix)
        except WorkerBootstrapError as error:
            if (
                error.code != "worker.bootstrap_install_invalid"
                or "installed RECORD path escapes the isolated environment"
                not in str(error)
            ):
                raise
            result["canonical_escape_refused"] = True
        else:
            raise RuntimeError("canonical framework reader admitted escaping RECORD")
    else:
        identity = installed_distribution_identity(prefix)
        if identity != expected:
            raise RuntimeError("exact candidate framework identity changed")
        result["framework_distribution"] = identity
print(json.dumps(result, sort_keys=True))
"""


def _runtime_record_scope(
    python: Path, *, mode: str, expected: str = "", wheel_identity: str = ""
) -> dict[str, object]:
    # Deliberately use the actual ordinary startup path here, not -I masking:
    # the production child environment must itself remove inherited selectors.
    result = json.loads(
        run(
            str(python),
            "-B",
            "-c",
            _RUNTIME_RECORD_SCOPE,
            mode,
            expected,
            wheel_identity.removeprefix("sha256:"),
            cwd=python.parent,
        ).stdout
    )
    if (
        result.get("mode") != mode
        or result.get("seeded_pip_record_checked") is not True
    ):
        raise RuntimeError("actual runtime RECORD evidence required")
    return result


def assert_wheel_runtime_environment(
    root: Path, wheel: Path, python: Path, expected: str
) -> dict[str, object]:
    """Real same-wheel install/reopen bookends; never relax canonical readers."""
    identity = file_identity(wheel)
    positive = _runtime_record_scope(
        python, mode="framework", expected=expected, wheel_identity=identity
    )
    # Reproduce the former boundary only inside this fresh owned counterexample.
    # An explicit child environment avoids mutating os.environ across HTML work.
    counterexample = root / "environment-startup-counterexample"
    unsafe_environment = {
        **_subprocess_environment(),
        "PYTHONPYCACHEPREFIX": str(root / "counterexample-bytecode"),
        "PYTHONOPTIMIZE": "1",
    }
    run(*_create_environment_command(counterexample), env=unsafe_environment)
    unsafe_python = _environment_python(counterexample)
    seed = _runtime_record_scope(unsafe_python, mode="unsafe-seed")
    run(
        str(unsafe_python),
        "-m",
        "pip",
        "install",
        "--no-deps",
        "--compile",
        "--disable-pip-version-check",
        str(wheel),
        cwd=root,
        env=unsafe_environment,
    )
    refused = _runtime_record_scope(
        unsafe_python,
        mode="unsafe-framework",
        expected=expected,
        wheel_identity=identity,
    )
    if file_identity(wheel) != identity:
        raise RuntimeError("candidate wheel changed during install regression")
    return {
        "isolated": positive,
        "counterexample_seed": seed,
        "counterexample": refused,
    }


def _write_canonical_json(path: Path, value: dict[str, object]) -> None:
    path.write_bytes(
        (
            json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            + "\n"
        ).encode()
    )


def _fixture_git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Enable local fixture transport for this Git command only."""

    return run(
        "git",
        "-c",
        "protocol.file.allow=always",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "maintenance.auto=false",
        "-c",
        "gc.auto=0",
        "-c",
        "core.autocrlf=false",
        *args,
        cwd=cwd,
    )


def _installed_cli_result(litai: Path, *args: str, cwd: Path) -> dict[str, object]:
    payload = json.loads(run(str(litai), *args, "--json", cwd=cwd).stdout)
    result = payload.get("result")
    if payload.get("ok") is not True or not isinstance(result, dict):
        raise RuntimeError(f"installed CLI returned an invalid result: {payload!r}")
    return result


@_timed("scenario.installed_parallel_checkpoint")
def assert_installed_parallel_checkpoint(python: Path, root: Path) -> dict[str, object]:
    fixture = root / "parallel-tests"
    fixture.mkdir()
    (fixture / "test_a.py").write_text(
        "import unittest\nclass Cases(unittest.TestCase):\n"
        "    def test_pass(self): pass\n"
        "    @unittest.skip('intentional')\n"
        "    def test_skip(self): pass\n",
        encoding="utf-8",
    )
    (fixture / "test_b.py").write_text(
        "import unittest\nclass Cases(unittest.TestCase):\n"
        "    @unittest.expectedFailure\n"
        "    def test_expected(self): self.fail('expected')\n"
        "    def test_subtest(self):\n"
        "        with self.subTest(part=1): self.assertTrue(True)\n",
        encoding="utf-8",
    )
    report_path = fixture / "report.json"
    run(
        str(python),
        "-m",
        "literate_ai.test_checkpointing",
        "python",
        "--state",
        str(fixture / "state.json"),
        "--start-directory",
        ".",
        "--workers",
        "2",
        "--report",
        str(report_path),
        cwd=fixture,
    )
    summary = json.loads(report_path.read_text(encoding="utf-8"))["summary"]
    if summary != {
        "selected": 4,
        "executed": 2,
        "passed": 2,
        "failed": 0,
        "known_failed": 0,
        "skipped": 2,
    }:
        raise RuntimeError("installed parallel checkpoint runner changed case totals")
    return summary


@_timed("scenario.assert_installed_repository_refresh")
def assert_installed_repository_refresh(litai: Path, root: Path) -> dict[str, object]:
    """Prove reviewed Gitlink refresh and clean-clone reuse via installed surfaces."""

    fixture = root / "repository-refresh"
    fixture.mkdir()
    fixture = fixture.resolve()
    child = fixture / "child"
    child.mkdir()
    _fixture_git("init", "-b", "main", cwd=child)
    _fixture_git("config", "user.name", "Wheel Refresh", cwd=child)
    _fixture_git("config", "user.email", "refresh@example.invalid", cwd=child)
    (child / "source.txt").write_text("first child authority\n", encoding="utf-8")
    _fixture_git("add", "source.txt", cwd=child)
    _fixture_git("commit", "-m", "Publish first child authority", cwd=child)
    first_commit = _fixture_git("rev-parse", "HEAD", cwd=child).stdout.strip()

    child_remote = fixture / "child.git"
    _fixture_git(
        "init", "--bare", "--initial-branch=main", str(child_remote), cwd=fixture
    )
    _fixture_git("remote", "add", "origin", child_remote.resolve().as_uri(), cwd=child)
    _fixture_git("push", "-u", "origin", "main", cwd=child)

    project = fixture / "super"
    project.mkdir()
    _fixture_git("init", "-b", "main", cwd=project)
    _fixture_git("config", "user.name", "Wheel Refresh", cwd=project)
    _fixture_git("config", "user.email", "refresh@example.invalid", cwd=project)
    (project / "README.md").write_text(
        "# Installed refresh fixture\n", encoding="utf-8"
    )
    (project / ".gitmodules").write_text(
        f'[submodule "app"]\n\tpath = app\n\turl = {child_remote.resolve().as_uri()}\n',
        encoding="utf-8",
        newline="\n",
    )
    _fixture_git(
        "clone",
        "--no-local",
        child_remote.resolve().as_uri(),
        str(project / "app"),
        cwd=fixture,
    )
    _fixture_git("config", "user.name", "Wheel Refresh", cwd=project / "app")
    _fixture_git("config", "user.email", "refresh@example.invalid", cwd=project / "app")
    _fixture_git("add", "README.md", ".gitmodules", cwd=project)
    _fixture_git(
        "update-index",
        "--add",
        "--cacheinfo",
        "160000",
        first_commit,
        "app",
        cwd=project,
    )
    _fixture_git("commit", "-m", "Pin first independent child", cwd=project)

    project_remote = fixture / "super.git"
    _fixture_git(
        "init", "--bare", "--initial-branch=main", str(project_remote), cwd=fixture
    )
    _fixture_git(
        "remote", "add", "origin", project_remote.resolve().as_uri(), cwd=project
    )

    declaration = fixture / "orchestration.json"
    _write_canonical_json(
        declaration,
        {
            "schema": "literate-ai/orchestration@1",
            "relationships": [],
        },
    )
    orchestration = (
        "onboard",
        "orchestrate",
    )
    project_options = (
        "--declaration",
        str(declaration),
        "--project-id",
        "super",
        "--project-version",
        "1.0.0",
    )
    initialization_plan = _installed_cli_result(
        litai,
        *orchestration,
        "plan",
        str(project),
        *project_options,
        cwd=fixture,
    )
    plan_identity = initialization_plan.get("plan_identity")
    planned_orchestration = initialization_plan.get("project", {}).get(
        "repository_orchestration", {}
    )
    if (
        initialization_plan.get("writes") is not False
        or planned_orchestration.get("relationships") != []
        or not isinstance(plan_identity, str)
    ):
        raise RuntimeError("installed orchestration plan lost empty root authority")
    initialization_check = _installed_cli_result(
        litai,
        *orchestration,
        "check",
        str(project),
        *project_options,
        "--expected-plan-identity",
        plan_identity,
        cwd=fixture,
    )
    initialized = _installed_cli_result(
        litai,
        *orchestration,
        "initialize",
        str(project),
        *project_options,
        "--expected-plan-identity",
        plan_identity,
        "--acknowledge",
        cwd=fixture,
    )
    if (
        initialization_check.get("state") != "current"
        or initialized.get("state") != "initialized"
    ):
        raise RuntimeError("installed CLI did not initialize reviewed orchestration")
    _fixture_git("add", "-A", cwd=project)
    _fixture_git("commit", "-m", "Initialize root orchestration authority", cwd=project)

    app = project / "app"
    initial_manifest = json.loads(
        (project / "literate.project.json").read_text(encoding="utf-8")
    )
    initial_manifest_pin = next(
        (
            item.get("commit")
            for item in initial_manifest.get("repository_orchestration", {}).get(
                "repositories", []
            )
            if isinstance(item, dict) and item.get("path") == "app"
        ),
        None,
    )
    initial_index_pin = _fixture_git(
        "ls-files", "--stage", "app", cwd=project
    ).stdout.split()[1]
    if (initial_manifest_pin, initial_index_pin) != (first_commit, first_commit):
        raise RuntimeError("installed initialization did not bind the first exact pin")

    (app / "source.txt").write_text("second child authority\n", encoding="utf-8")
    _fixture_git("add", "source.txt", cwd=app)
    _fixture_git("commit", "-m", "Publish second child authority", cwd=app)
    second_commit = _fixture_git("rev-parse", "HEAD", cwd=app).stdout.strip()
    if second_commit == first_commit:
        raise RuntimeError("child refresh fixture did not publish a second commit")
    _fixture_git("push", "origin", "HEAD:main", cwd=app)

    request = fixture / "refresh.json"
    _write_canonical_json(
        request,
        {
            "schema": "literate-ai/orchestration-refresh-request@1",
            "targets": [{"path": "app", "commit": second_commit}],
        },
    )
    refresh = (*orchestration, "refresh")
    refresh_options = (
        "--request",
        str(request),
        "--repository-fetch-total-seconds",
        "120",
        "--repository-fetch-no-progress-seconds",
        "60",
        "--repository-fetch-connect-seconds",
        "10",
    )
    refresh_plan = _installed_cli_result(
        litai,
        *refresh,
        "plan",
        str(project),
        *refresh_options,
        cwd=fixture,
    )
    refresh_plan_identity = refresh_plan.get("plan_identity")
    if (
        not isinstance(refresh_plan_identity, str)
        or refresh_plan.get("changed") is not True
        or refresh_plan.get("writes") is not False
        or refresh_plan.get("source_writes") is not False
        or refresh_plan.get("target_modes")
        != [{"path": "app", "mode": "root-pin-only"}]
        or refresh_plan.get("child_authority") != "independent"
        or refresh_plan.get("child_acceptance") != "not-qualified"
        or refresh_plan.get("crash_replay") != "not-supported"
    ):
        raise RuntimeError("installed refresh plan made an unsupported child claim")
    refresh_check = _installed_cli_result(
        litai,
        *refresh,
        "check",
        str(project),
        *refresh_options,
        "--expected-plan-identity",
        refresh_plan_identity,
        cwd=fixture,
    )
    refreshed = _installed_cli_result(
        litai,
        *refresh,
        "apply",
        str(project),
        *refresh_options,
        "--expected-plan-identity",
        refresh_plan_identity,
        "--acknowledge",
        cwd=fixture,
    )
    if (
        refresh_check.get("state") != "current"
        or refresh_check.get("source_writes") is not False
        or refresh_check.get("target_modes")
        != [{"path": "app", "mode": "root-pin-only"}]
        or refresh_check.get("child_authority") != "independent"
        or refresh_check.get("child_acceptance") != "not-qualified"
        or refreshed.get("state") != "committed"
        or refreshed.get("transaction_state") != "committed"
        or refreshed.get("changed") is not True
        or refreshed.get("source_writes") is not False
        or refreshed.get("target_modes") != [{"path": "app", "mode": "root-pin-only"}]
        or refreshed.get("child_authority") != "independent"
        or refreshed.get("child_acceptance") != "not-qualified"
        or refreshed.get("crash_replay") != "not-supported"
    ):
        raise RuntimeError(
            "installed refresh result made an unsupported authority claim"
        )

    child_head = _fixture_git("rev-parse", "HEAD", cwd=app).stdout.strip()
    index_pin = _fixture_git("ls-files", "--stage", "app", cwd=project).stdout.split()[
        1
    ]
    manifest = json.loads(
        (project / "literate.project.json").read_text(encoding="utf-8")
    )
    repositories = manifest.get("repository_orchestration", {}).get("repositories", [])
    manifest_pin = next(
        (
            item.get("commit")
            for item in repositories
            if isinstance(item, dict) and item.get("path") == "app"
        ),
        None,
    )
    if (child_head, index_pin, manifest_pin) != (
        second_commit,
        second_commit,
        second_commit,
    ):
        raise RuntimeError(
            "installed refresh did not advance all exact pin authorities"
        )

    review = _installed_cli_result(
        litai,
        "project",
        "documentation-review",
        str(project),
        "--record",
        cwd=fixture,
    )
    locked = _installed_cli_result(litai, "lock", str(project), cwd=fixture)
    if (
        review.get("state") != "current"
        or review.get("recorded") is not True
        or locked.get("repository_lock_updated") is not True
    ):
        raise RuntimeError("installed CLI did not review and lock refreshed authority")

    _fixture_git("add", "-A", cwd=project)
    _fixture_git("commit", "-m", "Commit reviewed child refresh", cwd=project)
    root_commit = _fixture_git("rev-parse", "HEAD", cwd=project).stdout.strip()
    _fixture_git("push", "-u", "origin", "main", cwd=project)

    clean = fixture / "clean"
    _fixture_git(
        "clone",
        "--recurse-submodules",
        project_remote.resolve().as_uri(),
        str(clean),
        cwd=fixture,
    )
    clean_child_head = _fixture_git(
        "rev-parse", "HEAD", cwd=clean / "app"
    ).stdout.strip()
    clean_index_pin = _fixture_git(
        "ls-files", "--stage", "app", cwd=clean
    ).stdout.split()[1]
    clean_manifest = json.loads(
        (clean / "literate.project.json").read_text(encoding="utf-8")
    )
    clean_manifest_pin = next(
        (
            item.get("commit")
            for item in clean_manifest.get("repository_orchestration", {}).get(
                "repositories", []
            )
            if isinstance(item, dict) and item.get("path") == "app"
        ),
        None,
    )
    validation = _installed_cli_result(
        litai, "project", "validate", str(clean), cwd=fixture
    )
    lock_check = _installed_cli_result(
        litai, "lock", str(clean), "--check", cwd=fixture
    )
    clean_plan = _installed_cli_result(litai, "plan", str(clean), cwd=fixture)
    if (
        (clean_child_head, clean_index_pin, clean_manifest_pin)
        != (second_commit, second_commit, second_commit)
        or validation.get("profile") != "canonical"
        or lock_check.get("lock", {}).get("state") != "current"
        or clean_plan.get("writes") is not False
    ):
        raise RuntimeError("clean installed project did not retain the refreshed pin")

    return {
        "child_acceptance": refreshed["child_acceptance"],
        "child_authority": refreshed["child_authority"],
        "child_commit": second_commit,
        "clean_clone": {
            "lock_current": True,
            "plan_read_only": True,
            "validated": True,
        },
        "crash_replay": refreshed["crash_replay"],
        "source_writes": refreshed["source_writes"],
        "target_modes": refreshed["target_modes"],
        "root_commit": root_commit,
    }


@_timed("scenario.installed_native_adoption")
def assert_installed_native_adoption(
    litai: Path, python: Path, root: Path
) -> dict[str, object]:
    """Exercise the contained profile without claiming a governed test receipt."""

    # This harness owns the temporary directory. Canonicalize its macOS /var
    # alias without weakening the CLI's refusal of redirected user paths.
    project = root.resolve(strict=True) / "golden-native"
    project.mkdir()
    original = {
        "app.py": b"def value():\n    return 4\n",
        "tests/test_app.py": (
            b"import unittest\nfrom app import value\n"
            b"class App(unittest.TestCase):\n"
            b"    def test_value(self): self.assertEqual(value(), 4)\n"
        ),
        "Makefile": b"check:\n\tpython3 -B -m unittest discover -s tests\n",
        "AGENTS.md": b"Preserve these repository-owned instructions.\n",
        ".github/workflows/native.yml": (
            b"name: native\non: [push]\njobs:\n  test:\n"
            b"    runs-on: ubuntu-latest\n    steps:\n"
            b"      - uses: actions/checkout@v4\n      - run: make check\n"
        ),
    }
    for relative, content in original.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    _fixture_git("init", "-b", "main", cwd=project)
    _fixture_git("config", "user.name", "Native Fixture", cwd=project)
    _fixture_git("config", "user.email", "native@example.invalid", cwd=project)
    _fixture_git("add", ".", cwd=project)
    _fixture_git("commit", "-m", "Native application", cwd=project)

    def preserved() -> None:
        for relative, content in original.items():
            if (project / relative).read_bytes() != content:
                raise RuntimeError(
                    f"native adoption changed application file {relative}"
                )
        outside = {
            path.relative_to(project).as_posix()
            for path in project.rglob("*")
            if path.is_file()
            and path.relative_to(project).parts[0] not in {".git", "litai"}
        }
        if outside != set(original):
            raise RuntimeError("native adoption wrote outside its framework directory")

    arguments = ("onboard", "adopt", str(project), "--default-branch", "main")
    plan = _installed_cli_result(litai, *arguments, cwd=root)
    preserved()
    if (
        plan.get("writes") is not False
        or plan.get("admitted") is not False
        or plan.get("external_files") != []
        or (project / "litai").exists()
    ):
        raise RuntimeError("native adoption plan wrote files or overstated admission")
    applied = _installed_cli_result(
        litai,
        *arguments,
        "--apply",
        "--acknowledge",
        "--expect-plan",
        plan["plan_identity"],
        cwd=root,
    )
    if applied.get("applied") is not True:
        raise RuntimeError("installed native adoption was not applied")
    _installed_cli_result(litai, "project", "validate", str(project), cwd=root)
    status = _installed_cli_result(litai, "status", "--project", str(project), cwd=root)
    if status.get("native_delivery", {}).get("state") != "bootstrap-only":
        raise RuntimeError("installed native status overstated delivery qualification")
    preserved()
    before_update = {
        path.relative_to(project).as_posix(): path.read_bytes()
        for path in (project / "litai").rglob("*")
        if path.is_file() and ".litai-locks" not in path.parts
    }
    _installed_cli_result(litai, "update", str(project), cwd=root)
    _installed_cli_result(litai, "update", str(project), "--apply", cwd=root)
    after_update = {
        path.relative_to(project).as_posix(): path.read_bytes()
        for path in (project / "litai").rglob("*")
        if path.is_file() and ".litai-locks" not in path.parts
    }
    if before_update != after_update:
        raise RuntimeError("unchanged installed native templates caused update churn")
    preserved()
    check = (str(python), "-B", "-m", "unittest", "discover", "-s", "tests")
    run(*check, cwd=project)
    (project / "app.py").write_bytes(b"def value():\n    return 5\n")
    failed = subprocess.run(
        check,
        cwd=project,
        env=_subprocess_environment(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if failed.returncode == 0 or "FAIL: test_value" not in failed.stderr:
        raise RuntimeError("native test did not catch the seeded application defect")
    (project / "app.py").write_bytes(original["app.py"])
    run(*check, cwd=project)
    custom = project / "litai/docs/adoption.md"
    custom_content = custom.read_bytes() + b"\nKeep this repository's review policy.\n"
    custom.write_bytes(custom_content)
    _fixture_git("add", "litai", cwd=project)
    _fixture_git("commit", "-m", "Reviewed native adoption", cwd=project)
    head = _fixture_git("rev-parse", "HEAD", cwd=project).stdout.strip()
    removal = _installed_cli_result(litai, "onboard", "remove", str(project), cwd=root)
    preserved()
    if removal.get("retained", {}).get("litai/docs/adoption.md") != "customized":
        raise RuntimeError("native removal did not retain customized policy")
    removed = _installed_cli_result(
        litai,
        "onboard",
        "remove",
        str(project),
        "--apply",
        "--acknowledge",
        "--expect-plan",
        removal["plan_identity"],
        cwd=root,
    )
    if (
        removed.get("state") != "removed"
        or removed.get("committed") is not False
        or custom.read_bytes() != custom_content
        or _fixture_git("rev-parse", "HEAD", cwd=project).stdout.strip() != head
        or any((project / path).exists() for path in removal["selected"])
        or set(removed["staged_deletions"]) != set(removal["selected"])
    ):
        raise RuntimeError("native removal changed custom content or missed deletions")
    preserved()
    return {
        "profile": "native",
        "state": "bootstrap-only",
        "external_files": [],
        "application_files_preserved": len(original),
        "native_test": "pass-fail-pass",
        "unchanged_update": "no-churn",
        "removal": "staged-owned-deletions-custom-policy-preserved",
    }


@_timed("scenario.assert_installed_operator_golden_paths")
def assert_installed_operator_golden_paths(
    litai: Path,
    root: Path,
    *,
    parent_source: str,
    python: Path,
) -> dict[str, object]:
    """Prove create and adopt through only the release-candidate wheel CLI."""

    created_project = root / "golden-created"
    create_arguments = (
        str(litai),
        "--json",
        "onboard",
        "create",
        str(created_project),
        "--from",
        parent_source,
    )
    create_plan = json.loads(run(*create_arguments, cwd=root).stdout)["result"]
    if create_plan.get("writes") is not False or not isinstance(
        create_plan.get("plan_identity"), str
    ):
        raise RuntimeError("installed onboard create omitted its read-only exact plan")
    create_apply = json.loads(
        run(
            *create_arguments,
            "--apply",
            "--acknowledge",
            "--expect-plan",
            create_plan["plan_identity"],
            cwd=root,
        ).stdout
    )["result"]
    create_status = json.loads(
        run(
            str(litai),
            "--json",
            "status",
            "--project",
            str(created_project),
            cwd=root,
        ).stdout
    )["result"]
    create_validation = json.loads(
        run(
            str(litai),
            "--json",
            "project",
            "validate",
            str(created_project),
            cwd=root,
        ).stdout
    )["result"]
    if (
        create_apply.get("applied") is not True
        or create_status.get("project", {}).get("kind") != "created"
        or create_validation.get("profile") != "canonical"
        or not (
            created_project / "litai/samples/hello-component/component.md"
        ).is_file()
    ):
        raise RuntimeError("installed onboard create did not reach a validated hello")

    adopted_project = root / "golden-adopted"
    adopted_project.mkdir()
    (adopted_project / "app.py").write_text(
        "print('retained application')\n", encoding="utf-8"
    )
    (adopted_project / "Makefile").write_text(
        "all:\n"
        "\tmkdir -p build\n"
        "\tprintf 'artifact\\n' > build/app\n"
        "test:\n"
        "\t@printf 'Ran 1 test\\n'\n"
        "\t@printf 'OK\\n'\n"
        "package:\n"
        "\tmkdir -p dist\n"
        "\tprintf 'package\\n' > dist/app.txt\n",
        encoding="utf-8",
    )
    run("git", "init", "-b", "main", cwd=adopted_project)
    run(
        "git",
        "config",
        "user.email",
        "golden-path@example.invalid",
        cwd=adopted_project,
    )
    run(
        "git",
        "config",
        "user.name",
        "Literate AI Golden Path",
        cwd=adopted_project,
    )
    run("git", "add", ".", cwd=adopted_project)
    run("git", "commit", "-m", "Create brownfield fixture", cwd=adopted_project)
    adopt_arguments = (
        str(litai),
        "--json",
        "onboard",
        "adopt",
        str(adopted_project),
        "--profile",
        "convert",
        "--from",
        parent_source,
        "--default-branch",
        "main",
    )
    adopt_plan = json.loads(run(*adopt_arguments, cwd=root).stdout)["result"]
    conversion = adopt_plan.get("conversion", {})
    if (
        adopt_plan.get("writes") is not False
        or adopt_plan.get("landing_stage") != "wrapped"
        or conversion.get("readiness") != "ready"
        or not conversion.get("retained_runners")
        or not isinstance(adopt_plan.get("plan_identity"), str)
    ):
        raise RuntimeError("installed onboard adopt omitted its conversion facts")
    adopt_apply = json.loads(
        run(
            *adopt_arguments,
            "--apply",
            "--acknowledge",
            "--expect-plan",
            adopt_plan["plan_identity"],
            cwd=root,
        ).stdout
    )["result"]
    candidate = root / "retained-candidate.json"
    run(
        str(litai),
        "--json",
        "project",
        "test-receipt",
        "run-retained",
        str(candidate),
        "--project",
        str(adopted_project),
        "--worker-id",
        "local",
        cwd=root,
    )
    run(
        str(litai),
        "--json",
        "project",
        "test-receipt",
        "update",
        str(candidate),
        "--project",
        str(adopted_project),
        cwd=root,
    )
    retained = json.loads(
        run(
            str(litai),
            "--json",
            "project",
            "convert-stage",
            "advance",
            "--to",
            "retained",
            "--project",
            str(adopted_project),
            cwd=root,
        ).stdout
    )["result"]
    adopt_status = json.loads(
        run(
            str(litai),
            "--json",
            "status",
            "--project",
            str(adopted_project),
            cwd=root,
        ).stdout
    )["result"]
    conversion_status = adopt_status.get("project", {}).get("conversion_authority", {})
    if (
        adopt_apply.get("applied") is not True
        or retained.get("stage") != "retained"
        or retained.get("release_authority") != "original-source"
        or conversion_status.get("stage") != "retained"
        or adopt_status.get("project", {}).get("test_receipt", {}).get("state")
        != "current"
    ):
        raise RuntimeError(
            "installed onboard adopt did not reach an explicit retained receipt"
        )
    # Exercise an older adopted project's default shim selection through the
    # installed status CLI without changing the qualified golden-path receipt.
    manifest_path = adopted_project / "literate.project.json"
    original_manifest = manifest_path.read_bytes()
    adopted_definition = json.loads(original_manifest)
    selectors = adopted_definition.get("default_flavor_selectors")
    shim = "+flavor://legacy-adoption/build-legacy-shim"
    if (
        not isinstance(selectors, list)
        or "+flavor://literate-ai/build-make" not in selectors
        or "flavors" not in adopted_definition.get("flavor_roots", [])
        or not (adopted_project / "flavors/legacy-project-shim/flavor.md").is_file()
    ):
        raise RuntimeError("installed adoption omitted the project-local shim fixture")
    adopted_definition["default_flavor_selectors"] = [
        selector
        for selector in selectors
        if selector != "+flavor://literate-ai/build-make"
    ] + [shim]
    try:
        manifest_path.write_text(
            json.dumps(adopted_definition, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        selected_manifest = manifest_path.read_bytes()
        shim_status = json.loads(
            run(
                str(litai),
                "--json",
                "status",
                "--project",
                str(adopted_project),
                cwd=root,
            ).stdout
        )["result"]
        if manifest_path.read_bytes() != selected_manifest:
            raise RuntimeError("installed status changed the selected project manifest")
    finally:
        manifest_path.write_bytes(original_manifest)
    host_tools = shim_status.get("host", {}).get("host_tools", {})
    capabilities = host_tools.get("capabilities")
    toolchain_sources = host_tools.get("toolchain_sources", [])
    if (
        "error" in host_tools
        or not isinstance(capabilities, list)
        or not capabilities
        or any(not isinstance(item, dict) for item in capabilities)
        or not isinstance(toolchain_sources, list)
        or not {"literate-ai-os-base-toolchain", "lang-python"}.issubset(
            toolchain_sources
        )
        or "legacy-project-shim" in toolchain_sources
        or (
            all(item.get("probe_satisfied") is True for item in capabilities)
            and host_tools.get("ready") is not True
        )
    ):
        raise RuntimeError(
            "installed adopted-project status did not resolve its selected shim "
            f"against the project Flavor catalog: {host_tools!r}"
        )
    return {
        "create": {
            "kind": create_status["project"]["kind"],
            "validated": True,
            "hello": True,
        },
        "adopt": {
            "profile": "convert",
            "stage": retained["stage"],
            "release_authority": retained["release_authority"],
            "receipt": "current",
            "host_toolchain_resolved": True,
            "host_tools_ready": host_tools["ready"],
        },
        "native_adopt": assert_installed_native_adoption(litai, python, root),
        "source": "release-candidate-wheel",
    }


def assert_lifecycle_does_not_require_project_codegraph(
    litai: Path, project: Path
) -> dict[str, object]:
    """Prove installed lifecycle commands do not fail closed on a missing index."""

    index_directory = project / ".codegraph"
    backup = None
    if index_directory.exists():
        backup = project / ".codegraph-wheel-smoke-backup"
        index_directory.rename(backup)
    try:
        missing = subprocess.run(
            (
                str(litai),
                "run",
                "samples/hello-component",
                "--project",
                str(project),
            ),
            cwd=project.parent,
            check=False,
            text=True,
            capture_output=True,
            env=_subprocess_environment(),
        )
        payload = json.loads(missing.stderr or missing.stdout)
        error_code = payload.get("error", {}).get("code")
        if missing.returncode == 0 or str(error_code).startswith(
            "project.source_intelligence_"
        ):
            raise RuntimeError(
                "installed run failed closed on missing optional CodeGraph"
            )
        if error_code != "artifact_export.not_built":
            raise RuntimeError(
                "installed run did not continue to artifact lookup without CodeGraph"
            )
    finally:
        if backup is not None:
            if index_directory.exists():
                if index_directory.is_dir():
                    shutil.rmtree(index_directory)
                else:
                    index_directory.unlink()
            backup.rename(index_directory)
    return {"continued_without_index": "run"}


_SRC_IMPORT_LOCK = RLock()


def _import_remote_worker_bootstrap():
    """Import remote_worker_bootstrap once without concurrent sys.path mutation."""
    with _SRC_IMPORT_LOCK:
        src = str(Path(__file__).resolve().parents[1] / "src")
        inserted = src not in sys.path
        if inserted:
            sys.path.insert(0, src)
        try:
            from literate_ai import remote_worker_bootstrap

            return remote_worker_bootstrap
        finally:
            if inserted and src in sys.path:
                sys.path.remove(src)


@_timed("scenario.bootstrap_real_worker_runtime")
def bootstrap_real_worker_runtime(
    root: Path,
    wheel: Path,
    distribution_identity: str,
    *,
    wheel_directory: Path | None = None,
) -> tuple[Path | None, dict[str, object] | None]:
    """Install the real wheel as a Standard worker does."""

    if sys.platform not in {"linux", "win32"}:
        return None, None
    worker_bootstrap = _import_remote_worker_bootstrap()
    bootstrap_worker_wheelhouse = worker_bootstrap.bootstrap_worker_wheelhouse
    export_worker_wheelhouse = worker_bootstrap.export_worker_wheelhouse
    wheelhouse = root / "worker-wheelhouse"
    manifest, closure_identity = export_worker_wheelhouse(
        wheel,
        wheelhouse,
        framework_distribution_identity=distribution_identity,
        wheel_directory=wheel_directory,
    )
    environment = root / "worker-runtime"
    launcher, installed = bootstrap_worker_wheelhouse(
        wheelhouse,
        manifest,
        expected_closure_identity=closure_identity,
        expected_distribution_identity=distribution_identity,
        install_root=environment,
    )
    scripts = environment / ("Scripts" if sys.platform == "win32" else "bin")
    python = scripts / ("python.exe" if sys.platform == "win32" else "python")
    observed = json.loads(
        run(str(python), "-c", STANDARD_BINDING_PROBE, cwd=root).stdout
    )
    if observed["distribution"] != distribution_identity:
        raise RuntimeError("worker-equivalent install changed Standard distribution")
    return launcher, {
        "capability": None,
        "capability_identity": None,
        "dependency_closure_identity": closure_identity,
        "installed_distributions": installed,
        "standard_binding": observed,
    }


@_timed("scenario.bootstrap_uv_tool_worker_runtime")
def bootstrap_uv_tool_worker_runtime(
    root: Path,
    wheel: Path,
    distribution_identity: str,
    *,
    wheel_directory: Path | None = None,
) -> dict[str, object] | None:
    """Prove a normal uv tool install can export and bootstrap its exact wheel."""

    uv = shutil.which("uv")
    if uv is None:
        return None
    tool_directory = root / "uv-tools"
    binary_directory = root / "uv-bin"
    cache_directory = root / "uv-cache"
    environment = {
        **_subprocess_environment(),
        "UV_TOOL_DIR": str(tool_directory),
        "UV_TOOL_BIN_DIR": str(binary_directory),
        "UV_CACHE_DIR": str(cache_directory),
    }
    run(
        uv,
        "tool",
        "install",
        "--force",
        "--python",
        sys.executable,
        *(
            ("--no-index", "--find-links", str(wheel_directory), "--no-build")
            if wheel_directory is not None
            else ()
        ),
        str(wheel),
        cwd=root,
        env=environment,
    )
    litai = binary_directory / ("litai.exe" if sys.platform == "win32" else "litai")
    candidates = tuple(
        path
        for path in tool_directory.iterdir()
        if path.is_dir() and (path / "pyvenv.cfg").is_file()
    )
    if len(candidates) != 1 or not litai.is_file():
        raise RuntimeError("uv tool install did not create one isolated litai runtime")
    scripts = candidates[0] / ("Scripts" if sys.platform == "win32" else "bin")
    python = scripts / ("python.exe" if sys.platform == "win32" else "python")
    observed = json.loads(
        run(str(python), "-c", STANDARD_BINDING_PROBE, cwd=root, env=environment).stdout
    )
    if observed["distribution"] != distribution_identity:
        raise RuntimeError(
            "uv and pip installations changed the exact framework distribution identity"
        )

    wheelhouse = root / "uv-worker-wheelhouse"
    exported = json.loads(
        run(
            str(litai),
            "worker",
            "wheelhouse",
            "export",
            "--framework-wheel",
            str(wheel),
            "--distribution-identity",
            distribution_identity,
            "--output",
            str(wheelhouse),
            *(("--wheel-directory", str(wheel_directory)) if wheel_directory else ()),
            cwd=root,
            env=environment,
        ).stdout
    )
    result = exported.get("result", {})
    manifest = Path(str(result.get("manifest", "")))
    closure_identity = str(result.get("dependency_closure_identity", ""))
    if not exported.get("ok") or not manifest.is_file():
        raise RuntimeError("uv-installed litai did not export a worker wheelhouse")

    bootstrap_worker_wheelhouse = (
        _import_remote_worker_bootstrap().bootstrap_worker_wheelhouse
    )
    launcher, installed = bootstrap_worker_wheelhouse(
        wheelhouse,
        manifest,
        expected_closure_identity=closure_identity,
        expected_distribution_identity=distribution_identity,
        install_root=root / "uv-worker-runtime",
    )
    return {
        "dependency_closure_identity": closure_identity,
        "installed_distributions": installed,
        "launcher": str(launcher),
        "standard_binding": observed,
    }


@_timed("scenario.assert_installed_agent_bootstrap")
def assert_installed_agent_bootstrap(
    python: Path, litai: Path, project: Path
) -> dict[str, bool]:
    """Exercise the generated bootstrap with the noneditable wheel on this host."""

    script = project / "litai/scripts/bootstrap_litai.py"
    guide = project / "litai/docs/user/bootstrap.md"
    skill = (project / "litai/SKILL.md").read_text(encoding="utf-8")
    entrypoints = [
        (project / name).read_text(encoding="utf-8")
        for name in ("AGENTS.md", "CLAUDE.md")
    ]
    if (
        not script.is_file()
        or not guide.is_file()
        or "docs/user/bootstrap.md" not in skill
        or skill.index("docs/user/bootstrap.md") > skill.index("`litai doctor`")
        or any("litai/SKILL.md" not in entrypoint for entrypoint in entrypoints)
    ):
        raise RuntimeError("installed project omitted its pre-CLI bootstrap route")

    manifest_path = project / "litai/literate.project.json"
    original_manifest = manifest_path.read_bytes()
    original_agents = (project / "AGENTS.md").read_bytes()

    def probe(*, executable: Path | None, missing_path: bool = False) -> dict:
        arguments = [
            str(python),
            "-I",
            str(script),
            "--project",
            str(project),
            "--json",
        ]
        if executable is not None:
            arguments.extend(("--litai", str(executable)))
        environment = _subprocess_environment()
        if missing_path:
            environment["PATH"] = ""
        completed = subprocess.run(
            arguments,
            cwd=project,
            capture_output=True,
            text=True,
            env=environment,
            timeout=120 if os.name == "nt" else 45,
            check=False,
        )
        try:
            report = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "installed bootstrap did not return JSON: " + completed.stderr[-1000:]
            ) from exc
        if not isinstance(report, dict):
            raise RuntimeError("installed bootstrap returned a non-object result")
        report["exit_code"] = completed.returncode
        return report

    ready = probe(executable=litai)
    missing = probe(executable=None, missing_path=True)
    manifest = json.loads(original_manifest)
    driver = manifest["lifecycle_driver"]
    driver["framework_distribution_identity"]["digest"] = "0" * 64
    try:
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        incompatible = probe(executable=litai)
    finally:
        manifest_path.write_bytes(original_manifest)
    if (
        ready.get("state") != "ready"
        or ready.get("ok") is not True
        or ready.get("exit_code") != 0
        or missing.get("state") != "missing"
        or missing.get("ok") is not False
        or missing.get("exit_code") != 1
        or incompatible.get("state") != "incompatible"
        or incompatible.get("ok") is not False
        or incompatible.get("exit_code") != 1
        or manifest_path.read_bytes() != original_manifest
        or (project / "AGENTS.md").read_bytes() != original_agents
    ):
        raise RuntimeError(
            "installed bootstrap did not preserve pin and state gates: "
            f"ready={ready!r}, missing={missing!r}, incompatible={incompatible!r}"
        )
    return {"ready": True, "missing": True, "incompatible": True, "route": True}


def assert_standard_project_version_check(
    litai: Path, project: Path
) -> dict[str, object]:
    """Prove version inspection resolves Standard bindings and rejects forged pins."""

    exact = json.loads(
        run(str(litai), "version", "check", "--project", str(project)).stdout
    )
    exact_project = exact.get("result", {}).get("project", {})
    exact_driver = exact_project.get("lifecycle_driver", {})
    exact_derived = exact_project.get("derived_identities", {})
    if (
        not exact.get("ok")
        or not exact.get("result", {}).get("ok")
        or exact_driver.get("binding") != "standard"
        or exact_derived.get("driver_identity_matches") is not True
        or exact_derived.get("driver_resolution_error") is not None
    ):
        raise RuntimeError(
            "installed version check cannot resolve its initialized Standard project"
        )

    manifest_path = project / "litai/literate.project.json"
    original = manifest_path.read_bytes()
    manifest = json.loads(original)
    lifecycle_driver = manifest.get("lifecycle_driver", {})
    distribution_identity = lifecycle_driver.get("framework_distribution_identity", {})
    if not isinstance(distribution_identity, dict):
        raise RuntimeError("initialized Standard binding has no distribution identity")
    distribution_identity["digest"] = "0" * 64
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    try:
        forged = subprocess.run(
            (str(litai), "version", "check", "--project", str(project)),
            cwd=project.parent,
            check=False,
            text=True,
            capture_output=True,
            env=_subprocess_environment(),
        )
        forged_payload = json.loads(forged.stdout or forged.stderr)
        forged_project = forged_payload.get("result", {}).get("project", {})
        forged_derived = forged_project.get("derived_identities", {})
        forged_error = forged_derived.get("driver_resolution_error", {})
        if (
            forged.returncode != 1
            or not forged_payload.get("ok")
            or forged_payload.get("result", {}).get("ok") is not False
            or forged_derived.get("driver_identity_matches") is not False
            or forged_error.get("code") != "standard_binding.distribution_mismatch"
        ):
            raise RuntimeError(
                "installed version check did not reject a forged Standard binding"
            )
    finally:
        manifest_path.write_bytes(original)

    return {
        "binding": exact_driver["binding"],
        "exact": True,
        "forged_error": forged_error["code"],
    }


@_timed("scenario.assert_installed_graph_exports")
def assert_installed_graph_exports(
    litai: Path,
    project: Path,
    *,
    expected_graph: dict[str, object] | None = None,
) -> dict[str, object]:
    """Prove every portable graph view comes from one installed-wheel graph."""

    expected_markers = {
        "json": '"schema":"literate-ai/authority-graph@2"',
        "text": "project ",
        "mermaid": "flowchart LR",
        "dot": "digraph literate_ai {",
        "svg": '<svg xmlns="http://www.w3.org/2000/svg"',
    }
    canonical_graph: dict[str, object] | None = None
    counts: dict[str, int] | None = None
    for format_name, marker in expected_markers.items():
        payload = json.loads(
            run(
                str(litai),
                "graph",
                "--project",
                str(project),
                "--format",
                format_name,
                cwd=project.parent,
            ).stdout
        )
        result = payload.get("result", {})
        graph = result.get("graph")
        rendered = result.get("rendered")
        if (
            not payload.get("ok")
            or result.get("schema") != "literate-ai/authority-graph@2"
            or not isinstance(graph, dict)
            or not isinstance(rendered, str)
            or marker not in rendered
        ):
            raise RuntimeError(
                f"installed wheel produced an invalid {format_name} graph export"
            )
        if canonical_graph is None:
            canonical_graph = graph
            if expected_graph is not None and graph != expected_graph:
                raise RuntimeError(
                    "installed graph export differs from project validation authority"
                )
            counts = {
                "nodes": len(graph.get("nodes", [])),
                "edges": len(graph.get("edges", [])),
            }
        elif graph != canonical_graph:
            raise RuntimeError(
                f"installed {format_name} graph does not match the canonical graph"
            )
    assert counts is not None
    return {"formats": sorted(expected_markers), **counts}


def project_clean_source(repository: Path, destination: Path) -> None:
    """Project tracked and non-ignored worktree files into a fresh build context."""

    listed = run(
        "git",
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
        cwd=repository,
    ).stdout
    paths = tuple(item for item in listed.split("\0") if item)
    if not paths:
        raise RuntimeError("wheel source projection is empty")
    destination.mkdir()
    for relative in paths:
        logical = PurePosixPath(relative)
        if (
            logical.is_absolute()
            or not logical.parts
            or any(part in {"", ".", ".."} for part in logical.parts)
            or logical.as_posix() != relative
        ):
            raise RuntimeError(
                f"wheel source projection contains an invalid path: {relative}"
            )
        source = repository.joinpath(*logical.parts)
        target = destination.joinpath(*logical.parts)
        if source.is_symlink() or not source.is_file():
            raise RuntimeError(
                f"wheel source projection contains an unsafe file: {relative}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def add_selected_flavor_packaging_provider(project: Path) -> None:
    """Add a portable Component reached only through the selected Python Flavor."""

    contained = (project / "litai" / "literate.project.json").is_file()
    framework_root = project / "litai" if contained else project
    prefix = "litai/" if contained else ""
    provider = framework_root / "components" / "wheel-package-publisher"
    provider.mkdir(parents=True, exist_ok=True)
    (provider / "component.md").write_text(
        f"""---
namespace: example
version: 1.0.0
display_name: Wheel smoke package publisher
profiles: ["portable"]
sample: false
provides:
  - name: packaging.wheel-smoke-publisher
    version: 1.0.0
requires: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: {prefix}skills/specification-to-source/portable-application/SKILL.md
workflow_definition: {prefix}workflows/production/staging/dev/workflow.md
routing_policy: {prefix}routing/production/staging/dev/routing.json
flavor_slots: []
entrypoints:
  - name: publish
    kind: packaging
    path: publish
acceptance_contracts: []
source_dependencies: []
---
# Wheel smoke package publisher

Provide a deterministic packaging-phase publisher for installed-wheel qualification.
""",
        encoding="utf-8",
        newline="\n",
    )

    flavor = framework_root / "flavors" / "lang-python" / "flavor.md"
    current = flavor.read_text(encoding="utf-8")
    required = "requires: []"
    if current.count(required) != 1:
        raise RuntimeError("installed Python Flavor has an unexpected requires field")
    flavor.write_text(
        current.replace(
            required,
            """requires:
  - requirement_id: publish-wheel-smoke-package
    capability: packaging.wheel-smoke-publisher
    version_range: ">=1,<2"
    dependency_kind: packaging
    optional: false
    constraints: []""",
        ),
        encoding="utf-8",
        newline="\n",
    )


def _retain_qualified_html(
    repository: Path, project: Path, artifact_record: dict[str, object]
) -> dict[str, str]:
    """Preserve verified HTML/record bytes before the smoke workspace is pruned.

    These are rendering evidence, not a release manifest or browser acceptance.
    Copy a bounded verified snapshot rather than reopening the source for copying.
    """
    # Canonicalize the harness-owned roots (for example macOS /var -> /private/var).
    # Output/source children still pass the no-indirection checks below.
    repository = repository.resolve(strict=True)
    project = project.resolve(strict=True)
    artifact = HtmlArtifact.from_dict(artifact_record)
    source = read_output(html_output_path(project, artifact.artifact_path))
    if source is None or not artifact.matches_bytes(source.content):
        raise RuntimeError("HTML changed during qualification")
    output = release_file_path(repository, "_build/ci-html")
    output.mkdir(parents=True, exist_ok=True)
    retained = Path(tempfile.mkdtemp(prefix="run-", dir=output))
    destination = release_file_path(retained, artifact.artifact_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        stream.write(source.content)
        stream.flush()
        os.fsync(stream.fileno())
    copied = read_output(destination)
    if copied is None or not artifact.matches_bytes(copied.content):
        raise RuntimeError("HTML changed during retention")
    record = release_file_path(retained, "artifact.json")
    content = (json.dumps(artifact.to_dict(), sort_keys=True) + "\n").encode()
    with record.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    recorded = read_output(record)
    if recorded is None or recorded.content != content:
        raise RuntimeError("HTML artifact record changed during retention")
    return {
        "html": destination.relative_to(repository).as_posix(),
        "record": record.relative_to(repository).as_posix(),
    }


def _retain_qualified_wheel(
    repository: Path,
    wheel: Path,
    *,
    revision: str,
    version: str,
    expected_identity: str,
) -> Path:
    """Keep the tested bytes; write a portable manifest only after validation."""

    if file_identity(wheel) != expected_identity:
        raise RuntimeError("wheel changed during qualification")
    output = release_file_path(repository, "_build/ci-wheels")
    output.mkdir(parents=True, exist_ok=True)
    # Separate runs never replace the custody or evidence of an earlier run.
    retained = Path(tempfile.mkdtemp(prefix="run-", dir=output))
    destination = release_file_path(retained, wheel.name)
    shutil.copy2(wheel, destination)
    value = {
        "schema": RELEASE_FILES_SCHEMA,
        "revision": revision,
        "version": version,
        "files": [
            {
                "role": "wheel",
                "path": destination.name,
                "size": wheel.stat().st_size,
                "identity": expected_identity,
            }
        ],
    }
    value["identity"] = canonical_identity(value).uri
    validate_release_files(
        retained,
        value,
        revision=revision,
        version=version,
        required_roles=("wheel",),
    )
    manifest = release_file_path(retained, "manifest.json")
    temporary = release_file_path(retained, "manifest.tmp")
    temporary.write_bytes((json.dumps(value, indent=2, sort_keys=True) + "\n").encode())
    temporary.replace(manifest)
    return manifest


def _host_flavor(platform_name: str) -> str:
    """Independent wheel-smoke expectation for the native OS Flavor."""
    if platform_name == "win32":
        return "windows"
    if platform_name == "darwin":
        return "macos"
    if platform_name.startswith("freebsd"):
        return "freebsd"
    return "linux"


def cache_continuation_gap(
    *, required: bool, which=shutil.which
) -> dict[str, object] | None:
    """Return the explicit unqualified record when GNU Make is unavailable."""

    if which("make") is not None or which("gmake") is not None:
        return None
    if required:
        raise RuntimeError(
            "installed cache continuation is required but GNU Make is unavailable"
        )
    return {
        "qualified": False,
        "platform": sys.platform,
        "reason": "public retained fixture requires GNU Make on PATH",
    }


WHEEL_SMOKE_PROFILES: tuple[str, ...] = ("full", "pr-core")


def wheel_smoke_plan(
    *,
    profile: str = "full",
    include_ecosystems: tuple[str, ...] | list[str] = (),
    max_workers: int = 4,
) -> dict[str, object]:
    """Resolve the explicit execution plan for ``wheel_smoke.py``."""
    if profile not in WHEEL_SMOKE_PROFILES:
        raise ValueError(
            f"unknown wheel smoke profile {profile!r}; "
            f"expected one of {WHEEL_SMOKE_PROFILES}"
        )
    if max_workers < 1:
        raise ValueError(f"max_workers must be >= 1, got {max_workers}")
    ecosystems = frozenset(
        item.strip().lower() for item in include_ecosystems if item.strip()
    )
    is_full = profile == "full"
    return {
        "profile": profile,
        "max_workers": max_workers,
        "repeated_wheel_build": is_full,
        "second_environment_install": is_full,
        "worker_runtime_bootstrap": is_full,
        "uv_tool_worker_bootstrap": is_full,
        "rust_harness": is_full or ("rust" in ecosystems),
        "include_ecosystems": sorted(ecosystems),
    }


def _build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wheel", type=Path, help="qualify these already-built wheel bytes"
    )
    parser.add_argument(
        "--qualified-wheel-manifest",
        type=Path,
        help="publish exact wheel custody for later checks after qualification passes",
    )
    parser.add_argument(
        "--worker-wheel-directory",
        type=Path,
        help="use reviewed dependency wheels for offline installs and worker export",
    )
    parser.add_argument(
        "--require-cache-continuation",
        action="store_true",
        help="refuse instead of reporting a host without GNU Make for the "
        "installed retained cache continuation",
    )
    parser.add_argument(
        "--timing-report",
        type=Path,
        help="retain bounded operation timing spans without command arguments",
    )
    parser.add_argument(
        "--profile",
        choices=WHEEL_SMOKE_PROFILES,
        default="full",
        help=(
            "qualification profile: 'full' (default, Tier 3 / release / main) runs "
            "reproducibility double-build, worker bootstraps, and Rust harness; "
            "'pr-core' builds the wheel once, parallelizes disjoint journeys, and "
            "gates the Rust harness unless --include-ecosystem rust is passed"
        ),
    )
    parser.add_argument(
        "--include-ecosystem",
        action="append",
        default=[],
        help=(
            "explicitly enable an ecosystem journey under --profile pr-core (e.g. rust)"
        ),
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="maximum concurrent journey workers (default: 4)",
    )
    return parser


def _verify_standard_binding_and_tamper(
    target_python: Path, standard_binding: dict[str, str], *, root: Path
) -> str:
    resolved_binding = run(
        str(target_python),
        "-c",
        (
            "import sys; "
            "from literate_ai.adapters.standard_lifecycle_binding import "
            "resolve_standard_project_lifecycle_driver; "
            "from literate_ai.contracts import (ContentIdentity, "
            "StandardProjectLifecycleDriver); "
            "d=StandardProjectLifecycleDriver(ContentIdentity.parse_uri(sys.argv[1]),"
            "ContentIdentity.parse_uri(sys.argv[2])); "
            "r=resolve_standard_project_lifecycle_driver(d); "
            "r.require_unchanged(); print(r.trust_binding.identity.uri)"
        ),
        standard_binding["distribution"],
        standard_binding["policy"],
        cwd=root,
    ).stdout.strip()
    if not resolved_binding.startswith("sha256:"):
        raise RuntimeError("clean wheel cannot resolve its exact Standard binding")
    tamper_code = run(
        str(target_python),
        "-c",
        (
            "import sys; from pathlib import Path; "
            "from importlib.resources import files; "
            "from literate_ai.adapters.standard_lifecycle_binding import "
            "(StandardLifecycleBindingError,"
            "resolve_standard_project_lifecycle_driver); "
            "from literate_ai.contracts import ("
            "CURRENT_STANDARD_LIFECYCLE_POLICY_RESOURCE,ContentIdentity,"
            "StandardProjectLifecycleDriver); "
            "d=StandardProjectLifecycleDriver(ContentIdentity.parse_uri(sys.argv[1]),"
            "ContentIdentity.parse_uri(sys.argv[2])); "
            "r=resolve_standard_project_lifecycle_driver(d); "
            "p=Path(str(files('literate_ai.standard_policies').joinpath("
            "CURRENT_STANDARD_LIFECYCLE_POLICY_RESOURCE))); b=p.read_bytes(); "
            "p.write_bytes(b+b'\\n'); "
            "\ntry:\n r.require_unchanged()\n"
            "except StandardLifecycleBindingError as e:\n print(e.code)\n"
            "else:\n raise SystemExit('tampered Standard policy was accepted')\n"
            "finally:\n p.write_bytes(b)"
        ),
        standard_binding["distribution"],
        standard_binding["policy"],
        cwd=root,
    ).stdout.strip()
    if tamper_code != "standard_binding.changed":
        raise RuntimeError("Standard binding drift guard did not reject byte tampering")
    return tamper_code


def _main() -> int:
    global _TIMING_REPORT
    parser = _build_argument_parser()
    arguments = parser.parse_args()
    if arguments.profile != "full" and arguments.qualified_wheel_manifest is not None:
        parser.error("--qualified-wheel-manifest requires the full profile")
    plan = wheel_smoke_plan(
        profile=arguments.profile,
        include_ecosystems=arguments.include_ecosystem,
        max_workers=arguments.max_workers,
    )
    _TIMING_REPORT = arguments.timing_report
    _TIMINGS.clear()
    repository = Path(__file__).resolve().parents[1]
    configuration = tomllib.loads(
        (repository / "pyproject.toml").read_text(encoding="utf-8")
    )
    if configuration["project"].get("dynamic") != ["version"] or configuration["tool"][
        "setuptools"
    ]["dynamic"]["version"] != {"attr": "literate_ai.version.DISTRIBUTION_VERSION"}:
        raise RuntimeError("wheel metadata does not use the single version authority")
    sys.path.insert(0, str(repository / "src"))
    try:
        from literate_ai.version import DISTRIBUTION_VERSION
    finally:
        del sys.path[0]
    declared_version = DISTRIBUTION_VERSION
    if run(
        "git",
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
        cwd=repository,
    ).stdout:
        raise RuntimeError(
            "installed-wheel qualification requires a clean exact Git revision"
        )
    repository_url = canonical_repository_origin(
        run("git", "remote", "get-url", "origin", cwd=repository).stdout.strip()
    )
    git_revision = run("git", "rev-parse", "HEAD", cwd=repository).stdout.strip()
    build_environment = {
        **_subprocess_environment(),
        "LITAI_BUILD_REPOSITORY_URL": repository_url,
        "LITAI_BUILD_GIT_REVISION": git_revision,
    }
    if plan["worker_runtime_bootstrap"] or plan["uv_tool_worker_bootstrap"]:
        _import_remote_worker_bootstrap()

    with (
        _runtime_directory() as directory,
        ExitStack() as candidate_inputs,
    ):
        root = Path(directory)
        supplied_wheel = arguments.wheel
        if arguments.qualified_wheel_manifest is not None and (
            arguments.qualified_wheel_manifest.exists()
            or arguments.qualified_wheel_manifest.is_symlink()
        ):
            selected = candidate_inputs.enter_context(
                staged_qualified_wheel(repository, arguments.qualified_wheel_manifest)
            )
            if supplied_wheel is not None and file_identity(
                supplied_wheel
            ) != file_identity(selected):
                raise RuntimeError("supplied wheel differs from the selected candidate")
            supplied_wheel = selected
        worker_wheel_directory = None
        worker_dependency_inputs: dict[str, str] = {}
        dependency_install_arguments: tuple[str, ...] = ()
        if arguments.worker_wheel_directory is not None:
            _stage_local_wheels = _import_remote_worker_bootstrap()._stage_local_wheels

            # Validate and snapshot before any dependency installer executes.
            # Later source changes cannot retarget this owned offline input set.
            worker_wheel_directory = root / "reviewed-worker-wheels"
            dependency_install_arguments = (
                *_stage_local_wheels(
                    arguments.worker_wheel_directory, worker_wheel_directory
                ),
                "--only-binary=:all:",
            )
            worker_dependency_inputs = {
                path.name: file_identity(path)
                for path in sorted(worker_wheel_directory.iterdir())
            }
        # HTML update qualification advances parent.git. Fork an immutable
        # project-parent.git upfront so every concurrent journey group reads
        # an untouched parent while Group A exercises golden + HTML updates.
        html_parent_source = _remotes_stripped_parent(
            repository, root / "parent.git", git_revision
        )
        project_parent_source = _remotes_stripped_parent(
            root / "parent.git", root / "project-parent.git", git_revision
        )
        source = root / "source"
        project_clean_source(repository, source)
        wheels = root / "wheels"
        wheels.mkdir()
        if supplied_wheel is None:
            run(
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(wheels),
                str(source),
                cwd=root,
                env=build_environment,
            )
        else:
            supplied = supplied_wheel.resolve(strict=True)
            if (
                not supplied.name.startswith(f"literate_ai-{declared_version}-")
                or supplied.suffix != ".whl"
            ):
                raise RuntimeError(
                    "supplied wheel does not select the declared release"
                )
            shutil.copy2(supplied, wheels / supplied.name)
        wheel_files = tuple(wheels.glob("literate_ai-*.whl"))
        if len(wheel_files) != 1:
            raise RuntimeError("wheel build did not produce exactly one distribution")
        tested_wheel_identity = file_identity(wheel_files[0])
        environment = root / "environment"
        seeded_runtime = _create_environment(environment)
        scripts = environment / ("Scripts" if sys.platform == "win32" else "bin")
        python = scripts / ("python.exe" if sys.platform == "win32" else "python")
        litai = scripts / ("litai.exe" if sys.platform == "win32" else "litai")
        legacy = scripts / ("literate.exe" if sys.platform == "win32" else "literate")
        run(
            str(python),
            "-m",
            "pip",
            "install",
            *dependency_install_arguments,
            str(wheel_files[0]),
            cwd=root,
        )
        standard_binding = json.loads(
            run(str(python), "-c", STANDARD_BINDING_PROBE, cwd=root).stdout
        )
        if not litai.is_file() or legacy.exists():
            raise RuntimeError("installed wheel must expose only the litai CLI")

        host_flavor = _host_flavor(sys.platform)

        # Disjoint concurrent journey groups (each writes to its own subdir).

        def run_fast_probes() -> dict[str, object]:
            runtime_environment = {
                "seeded": seeded_runtime,
                **assert_wheel_runtime_environment(
                    root, wheel_files[0], python, standard_binding["distribution"]
                ),
            }
            installed_runtime_resources = json.loads(
                run(
                    str(python),
                    "-c",
                    INSTALLED_RUNTIME_RESOURCE_PROBE,
                    cwd=root,
                ).stdout
            )
            installed_evidence_signatures = json.loads(
                run(
                    str(python), "-c", INSTALLED_EVIDENCE_SIGNATURE_PROBE, cwd=root
                ).stdout
            )
            project_command_imports = qualify_installed_project_command_imports(
                repository, python, root
            )
            installed_worker_cpu = json.loads(
                run(
                    str(python),
                    "-I",
                    "-c",
                    INSTALLED_WORKER_CPU_PROBE,
                    str(repository / "tests/e2e/test_worker_pressure_windows_cpu.py"),
                    cwd=root,
                ).stdout
            )
            windows_retained_context = qualify_installed_windows_retained_context(
                repository, environment, python, root
            )
            checkpoint_help = run(
                str(python),
                "-m",
                "literate_ai.test_checkpointing",
                "--help",
                cwd=root,
            ).stdout
            if "python" not in checkpoint_help or "gates" not in checkpoint_help:
                raise RuntimeError(
                    "installed wheel omitted the checkpoint runner contract"
                )
            help_text = run(str(litai), "--help", cwd=root).stdout
            if (
                not help_text.startswith("usage: litai ")
                or "usage: literate " in help_text
            ):
                raise RuntimeError("installed CLI help does not identify litai")
            command_help = run(str(litai), "help", cwd=root).stdout
            init_help = run(str(litai), "init", "help", cwd=root).stdout
            nested_help = run(
                str(litai), "project", "validate", "help", cwd=root
            ).stdout
            if (
                not command_help.startswith("usage: litai ")
                or not init_help.startswith("usage: litai init")
                or not nested_help.startswith("usage: litai project validate")
            ):
                raise RuntimeError("installed CLI does not expose command-path help")
            cli_version = run(str(litai), "--version", cwd=root).stdout.strip()
            expected_cli_version = (
                f"litai {declared_version} (publication unverified; git {git_revision})"
            )
            if cli_version != expected_cli_version:
                raise RuntimeError(
                    "installed CLI build identity differs from its origin"
                )
            version = run(
                str(python),
                "-c",
                "import literate_ai; print(literate_ai.__version__)",
                cwd=root,
            ).stdout.strip()
            if version != declared_version:
                raise RuntimeError(
                    f"installed wheel reported unexpected version {version!r}"
                )
            sbom_profile = run(
                str(python),
                "-c",
                (
                    "from literate_ai.adapters.dependencies import "
                    "build_cyclonedx_bom; "
                    "from literate_ai.contracts import (ContentIdentity, "
                    "CycloneDxLifecycle, CycloneDxManagedComponent, "
                    "CycloneDxManagedGraph, ManagedComponentKind, component_bom_ref); "
                    "i=ContentIdentity.parse_uri('sha256:'+'b'*64); "
                    "r=component_bom_ref(i); "
                    "g=CycloneDxManagedGraph(r,(CycloneDxManagedComponent(r,"
                    "ManagedComponentKind.ROOT,i,'component://wheel/smoke',"
                    "'1.0.0',()),),(),ContentIdentity.parse_uri('sha256:'+'c'*64)); "
                    "b,e=build_cyclonedx_bom(lifecycle=CycloneDxLifecycle.SOURCE,"
                    "managed_graph=g); print(e.lifecycle.value)"
                ),
                cwd=root,
            ).stdout.strip()
            if sbom_profile != "pre-build":
                raise RuntimeError(
                    "installed wheel cannot validate CycloneDX 1.7 SBOMs"
                )
            replication_schema = run(
                str(python),
                "-c",
                (
                    "from literate_ai.self_hosting import "
                    "SNAPSHOT_REPLICATION_REPORT_SCHEMA; "
                    "print(SNAPSHOT_REPLICATION_REPORT_SCHEMA)"
                ),
                cwd=root,
            ).stdout.strip()
            if replication_schema != "literate-ai/snapshot-replication@1":
                raise RuntimeError(
                    "installed wheel lacks the snapshot-replication conformance runtime"
                )
            version_contract = run(
                str(python),
                "-c",
                (
                    "from literate_ai.contracts import (ComponentCoordinate, "
                    "ComponentRevisionRef, ContentIdentity, SemanticVersion); "
                    "ref=ComponentRevisionRef(ComponentCoordinate('wheel','smoke'), "
                    "'1.2.3-rc.1', ContentIdentity.parse_uri('sha256:'+'a'*64)); "
                    "assert ComponentRevisionRef.from_dict(ref.to_dict()) == ref; "
                    "print(SemanticVersion.parse(ref.version))"
                ),
                cwd=root,
            ).stdout.strip()
            if version_contract != "1.2.3-rc.1":
                raise RuntimeError("installed wheel lacks exact version contracts")
            schema_catalog = json.loads(
                run(
                    str(python),
                    "-c",
                    (
                        "import json; "
                        "from literate_ai.schema_catalog import schema_path; "
                        "print(schema_path('index.json').read_text(encoding='utf-8'))"
                    ),
                    cwd=root,
                ).stdout
            )
            if schema_catalog.get("catalog_id") != "urn:literate-ai:schema-catalog:v1":
                raise RuntimeError(
                    "installed wheel lacks the public JSON Schema catalog"
                )
            schema_versions = json.loads(
                run(
                    str(python),
                    "-c",
                    (
                        "import json; "
                        "from literate_ai.schema_catalog import ("
                        "verify_published_schemas, "
                        "verify_schema_catalog); "
                        "print(json.dumps({'v1': verify_schema_catalog('v1'), "
                        "'v2': verify_schema_catalog('v2'), "
                        "'published_v1': verify_published_schemas()}, sort_keys=True))"
                    ),
                    cwd=root,
                ).stdout
            )
            if (
                schema_versions["published_v1"]
                != {
                    "algorithm": "sha256",
                    "file_count": 17,
                    "release": "0.1.1",
                    "source_commit": "465260cb450dc1c386e257f93ff0277a28f8666b",
                    "source_tag": "v0.1.1",
                }
                or schema_versions["v2"].get("release") != declared_version
            ):
                raise RuntimeError(
                    "installed wheel does not preserve both versioned schema catalogs"
                )
            version_check = json.loads(
                run(str(litai), "version", "check", "--no-project", cwd=root).stdout
            )
            if (
                not version_check["ok"]
                or not version_check["result"]["ok"]
                or version_check["result"]["distribution"]["authority_version"]
                != declared_version
            ):
                raise RuntimeError("installed CLI version check failed")
            output = run(str(litai), "spec", "skills", cwd=root).stdout
            payload = json.loads(output)
            installed = {str(item["skill_id"]) for item in payload["result"]["skills"]}
            if not REQUIRED_SOURCE_TO_SPECIFICATION_SKILLS.issubset(installed):
                raise RuntimeError(
                    "installed wheel lacks required source-to-specification skills: "
                    f"required {sorted(REQUIRED_SOURCE_TO_SPECIFICATION_SKILLS)}, "
                    f"got {sorted(installed)}"
                )
            return {
                "runtime_environment": runtime_environment,
                "installed_runtime_resources": installed_runtime_resources,
                "installed_evidence_signatures": installed_evidence_signatures,
                "project_command_imports": project_command_imports,
                "installed_worker_cpu": installed_worker_cpu,
                "windows_retained_context": windows_retained_context,
                "version": version,
                "sbom_profile": sbom_profile,
                "replication_schema": replication_schema,
                "version_contract": version_contract,
                "schema_catalog": schema_catalog,
                "schema_versions": schema_versions,
                "version_check": version_check,
                "installed": installed,
            }

        def run_golden_and_html_group() -> tuple[dict[str, object], dict[str, object]]:
            operator_golden_paths = assert_installed_operator_golden_paths(
                litai, root, parent_source=html_parent_source, python=python
            )
            html_observability = json.loads(
                run(
                    str(python),
                    "-I",
                    str(repository / "scripts" / "installed_html_smoke.py"),
                    str(litai),
                    str(root / "golden-created"),
                    standard_binding["distribution"],
                    "--parent-repository",
                    str(root / "parent.git"),
                    cwd=root,
                ).stdout
            )
            return operator_golden_paths, html_observability

        def run_admission_cache_catalog_group() -> dict[str, object]:
            source_admission_lifecycle = json.loads(
                run(
                    str(python),
                    str(repository / "scripts" / "installed_source_admission_smoke.py"),
                    str(root / "source-admission-lifecycle"),
                    standard_binding["distribution"],
                    cwd=root,
                ).stdout
            )
            # The public retained fixture builds with GNU Make on every host,
            # including native Windows. A host without Make reports the gap
            # explicitly; a required cell (hosted Windows CI) refuses instead.
            cache_continuation = cache_continuation_gap(
                required=arguments.require_cache_continuation
            )
            if cache_continuation is None:
                cache_continuation = json.loads(
                    run(
                        str(python),
                        "-I",
                        str(
                            repository
                            / "scripts"
                            / "installed_cache_continuation_smoke.py"
                        ),
                        str(root / "cache-continuation"),
                        standard_binding["distribution"],
                        cwd=root,
                    ).stdout
                )
                cache_continuation.update(qualified=True, platform=sys.platform)
            retained_catalog_discovery: dict[str, object] = {
                "qualified": False,
                "platform": sys.platform,
                "reason": "public retained catalog fixture requires POSIX Make",
            }
            if os.name == "posix":
                retained_catalog_discovery = json.loads(
                    run(
                        str(python),
                        "-I",
                        str(
                            repository
                            / "scripts"
                            / "installed_retained_catalog_smoke.py"
                        ),
                        str(root / "retained-catalog-discovery"),
                        standard_binding["distribution"],
                        project_parent_source,
                        cwd=root,
                    ).stdout
                )
                if (
                    retained_catalog_discovery.get("qualified") is not True
                    or retained_catalog_discovery.get("distribution")
                    != standard_binding["distribution"]
                ):
                    raise RuntimeError(
                        "installed retained catalog fixture was not qualified"
                    )
                retained_catalog_discovery["platform"] = sys.platform
            return {
                "source_admission_lifecycle": source_admission_lifecycle,
                "cache_continuation": cache_continuation,
                "retained_catalog_discovery": retained_catalog_discovery,
            }

        def run_refresh_tree_migration_parallel_group() -> dict[str, object]:
            parallel_checkpoint = assert_installed_parallel_checkpoint(python, root)
            repository_refresh = assert_installed_repository_refresh(litai, root)
            tree_html = json.loads(
                run(
                    str(python),
                    "-I",
                    "-B",
                    str(repository / "tests/support/installed_tree_html_journey.py"),
                    str(root / "tree-html-journey"),
                    standard_binding["distribution"],
                    project_parent_source,
                    cwd=root,
                ).stdout
            )
            identity_migration = json.loads(
                run(
                    str(python),
                    "-I",
                    "-B",
                    str(
                        repository
                        / "tests/support/installed_identity_migration_journey.py"
                    ),
                    str(root / "identity-migration"),
                    standard_binding["distribution"],
                    project_parent_source,
                    cwd=root,
                ).stdout
            )
            if (
                identity_migration.get("qualified") is not True
                or identity_migration.get("framework_distribution")
                != standard_binding["distribution"]
                or identity_migration.get("renames") != 2
                or identity_migration.get("synthetic_framework_observers") is not False
            ):
                raise RuntimeError(
                    "installed project identity migration did not qualify"
                )
            return {
                "parallel_checkpoint": parallel_checkpoint,
                "repository_refresh": repository_refresh,
                "tree_html": tree_html,
                "identity_migration": identity_migration,
            }

        def run_starter_project_group() -> dict[str, object]:
            project = root / "initialized-project"
            initialized = json.loads(
                run(
                    str(litai),
                    "init",
                    str(project),
                    "--from",
                    project_parent_source,
                    cwd=root,
                ).stdout
            )
            initialization = initialized.get("result", {})
            if (
                not initialized["ok"]
                or initialization.get("schema")
                != "literate-ai/project-initialization@6"
                or initialization.get("standard_binding") != "configured"
                or not isinstance(initialization.get("initial_lock"), dict)
                or not (project / "litai/SKILL.md").is_file()
            ):
                raise RuntimeError("installed wheel cannot initialize agent onboarding")
            initialization_origin = json.loads(
                (project / "litai/.literate/initialization-origin.json").read_text(
                    encoding="utf-8"
                )
            )
            if (
                initialization_origin.get("repository_url") != repository_url
                or initialization_origin.get("git_revision") != git_revision
            ):
                raise RuntimeError("installed wheel lost its exact Git build origin")
            manifest = json.loads(
                (project / "litai/literate.project.json").read_text(encoding="utf-8")
            )
            host_selector = f"+flavor://literate-ai/os-{host_flavor}"
            expected_default_selectors = [
                "+flavor://literate-ai/lang-python",
                "+flavor://literate-ai/build-make",
                "+flavor://literate-ai/package-pip",
                host_selector,
            ]
            selected_directories = (
                "lang-python",
                "build-make",
                "package-pip",
                f"os-{host_flavor}",
            )
            starter_assets = (
                "CHANGELOG.md",
                "litai/literate.release.json",
                "litai/docs/roadmap/active-work.md",
                "litai/docs/user/test-matrix.md",
                "litai/literate.test.example.json",
                "litai/literate.workers.example.json",
                "litai/samples/hello-component/component.md",
                "litai/samples/hello-component/component.lock.json",
                "litai/skills/specification-to-source/portable-application/SKILL.md",
                "litai/skills/specification-to-source/python-portable-application/SKILL.md",
                "litai/skills/specification-to-source/python-repository-layout/SKILL.md",
                "litai/skills/specification-to-source/repository-layout/SKILL.md",
                "litai/skills/specification-to-source/make-build-system/SKILL.md",
                "litai/skills/agent/record-user-directed-work/SKILL.md",
                "litai/skills/agent/release-project/SKILL.md",
                "litai/flavors/build-make/standard-command-profile.json",
                *(f"litai/flavors/{item}/flavor.md" for item in selected_directories),
                *(
                    f"litai/flavors/{item}/openspec/spec.md"
                    for item in selected_directories
                ),
            )
            if manifest.get(
                "default_flavor_selectors"
            ) != expected_default_selectors or not all(
                (project / relative).is_file() for relative in starter_assets
            ):
                raise RuntimeError(
                    "installed wheel lacks its complete portable starter authority"
                )
            scoped = root / "scoped-shape"
            scoped_init = json.loads(
                run(
                    str(litai),
                    "init",
                    str(scoped),
                    "--empty",
                    "--from",
                    project_parent_source,
                    "--flavor",
                    "python",
                    "--flavor",
                    "macos",
                    cwd=root,
                ).stdout
            )
            if not scoped_init.get("ok"):
                raise RuntimeError(
                    "installed wheel cannot initialize an explicit Flavor shape"
                )
            if (
                not (
                    scoped / "litai" / "flavors" / "lang-python" / "flavor.md"
                ).is_file()
                or not (
                    scoped / "litai" / "flavors" / "os-macos" / "flavor.md"
                ).is_file()
            ):
                raise RuntimeError(
                    "explicit python+macos init omitted a declared Flavor directory"
                )
            scoped_manifest = json.loads(
                (scoped / "litai/literate.project.json").read_text(encoding="utf-8")
            )
            if scoped_manifest.get("default_flavor_selectors") != [
                "+flavor://literate-ai/lang-python",
                "+flavor://literate-ai/os-macos",
                "+flavor://literate-ai/build-make",
                "+flavor://literate-ai/package-pip",
            ]:
                raise RuntimeError(
                    "explicit python+macos init selected an unexpected Flavor shape"
                )
            lifecycle_driver = manifest.get("lifecycle_driver")
            receipt_policy = manifest.get("test_receipt_policy")
            if (
                not isinstance(lifecycle_driver, dict)
                or lifecycle_driver.get("binding") != "standard"
                or lifecycle_driver.get("framework_distribution_identity", {}).get(
                    "digest"
                )
                != standard_binding["distribution"].removeprefix("sha256:")
                or lifecycle_driver.get("policy_identity", {}).get("digest")
                != standard_binding["policy"].removeprefix("sha256:")
                or not isinstance(receipt_policy, dict)
            ):
                raise RuntimeError(
                    "initialized project lacks its exact Standard binding"
                )
            standard_project_version_check = assert_standard_project_version_check(
                litai, project
            )
            installed_agent_bootstrap = assert_installed_agent_bootstrap(
                python, litai, project
            )
            source_intelligence = manifest.get("source_intelligence")
            if source_intelligence != {
                "schema": (
                    "urn:literate-ai:schema:v1:project-source-intelligence-policy"
                ),
                "provider_id": "none",
                "command": None,
                "minimum_version": None,
                "artifact_path": None,
                "stages": {
                    "project-maintenance": "off",
                    "source-generation": "off",
                    "cache-consumption": "off",
                    "source-to-specification": "off",
                    "repository-source-admission": "off",
                    "structural-review": "off",
                },
                "artifact_publication": "metadata-only",
            }:
                raise RuntimeError(
                    "installed wheel does not default source intelligence to none"
                )
            validated = json.loads(
                run(str(litai), "project", "validate", str(project), cwd=root).stdout
            )
            if not validated["ok"] or validated["result"]["profile"] != "canonical":
                raise RuntimeError(
                    "installed wheel cannot validate its project template"
                )
            graph_exports = assert_installed_graph_exports(
                litai,
                project,
                expected_graph=validated["result"]["authority_graph"],
            )
            update = json.loads(
                run(str(litai), "update", str(project), cwd=root).stdout
            )
            update_result = update.get("result", {})
            framework_update = update_result.get("framework", {})
            lineage_update = update_result.get("repository_lineage", {})
            upstream_origin = framework_update.get("upstream_origin", {})
            if (
                not update.get("ok")
                or update_result.get("schema")
                != "literate-ai/composite-project-update@1"
                or lineage_update.get("schema")
                != "urn:literate-ai:schema:v1:repository-lineage-update-plan"
                or upstream_origin.get("repository_url") != repository_url
                or upstream_origin.get("git_revision") != git_revision
            ):
                raise RuntimeError(
                    "installed wheel cannot plan against its exact initialization "
                    f"origin: {update_result!r}"
                )
            reparent = json.loads(
                run(
                    str(litai),
                    "reparent",
                    project_parent_source,
                    "--project",
                    str(project),
                    cwd=root,
                ).stdout
            )
            if not reparent.get("ok") or reparent.get("result", {}).get("changed"):
                raise RuntimeError(
                    "installed wheel cannot plan an identical repository parent "
                    "as a no-op"
                )
            after_plans = json.loads(
                run(
                    str(litai),
                    "graph",
                    "--project",
                    str(project),
                    "--format",
                    "json",
                    cwd=root,
                ).stdout
            )
            if (
                after_plans.get("result", {}).get("graph")
                != validated["result"]["authority_graph"]
            ):
                raise RuntimeError(
                    "update or reparent planning changed effective project authority"
                )
            resolved_flavors = {item["id"] for item in validated["result"]["flavors"]}
            resolved_skills = {
                item["skill_id"]
                for item in validated["result"]["specification_to_source_skills"]
            }
            resolved_components = {
                item["coordinate"] for item in validated["result"]["components"]
            }
            selected_flavors = {"lang-python", "build-make", f"os-{host_flavor}"}
            if (
                not selected_flavors.issubset(resolved_flavors)
                or not resolved_skills
                or "component://samples/hello-component" not in resolved_components
            ):
                raise RuntimeError(
                    "installed wheel cannot resolve its starter authority: "
                    f"selected flavors {sorted(selected_flavors)!r}, "
                    f"resolved flavors {sorted(resolved_flavors)!r}, "
                    f"skills {sorted(resolved_skills)!r}, "
                    f"components {sorted(resolved_components)!r}"
                )
            locked = json.loads(
                run(
                    str(litai),
                    "lock",
                    "samples/hello-component",
                    "--check",
                    cwd=project,
                ).stdout
            )
            if not locked["ok"] or not locked["result"]["current"]:
                raise RuntimeError("installed starter lock is not current")

            add_selected_flavor_packaging_provider(project)
            provider_lock = json.loads(
                run(
                    str(litai),
                    "lock",
                    "components/wheel-package-publisher",
                    cwd=project,
                ).stdout
            )
            selected_lock = json.loads(
                run(str(litai), "lock", "samples/hello-component", cwd=project).stdout
            )
            if not provider_lock.get("ok") or not selected_lock.get("ok"):
                raise RuntimeError(
                    "installed wheel cannot lock a selected-Flavor packaging provider"
                )
            run(
                str(python),
                "-c",
                (
                    "import sys; "
                    "from pathlib import Path; "
                    "from literate_ai.adapters.project_initialization import "
                    "record_project_authority_review; "
                    "record_project_authority_review(Path(sys.argv[1]))"
                ),
                str(project),
                cwd=root,
            )
            selected_validation = json.loads(
                run(str(litai), "project", "validate", str(project), cwd=root).stdout
            )
            if (
                not selected_validation.get("ok")
                or selected_validation.get("result", {}).get("profile") != "canonical"
            ):
                raise RuntimeError(
                    "installed wheel cannot validate the selected-Flavor provider "
                    "project"
                )
            starter_lock = json.loads(
                (
                    project
                    / "litai"
                    / "samples"
                    / "hello-component"
                    / "component.lock.json"
                ).read_text(encoding="utf-8")
            )
            root_node = next(
                (
                    node
                    for node in starter_lock["nodes"]
                    if node["revision"]["coordinate"]["name"] == "hello-component"
                ),
                None,
            )
            provider_node = next(
                (
                    node
                    for node in starter_lock["nodes"]
                    if node["revision"]["coordinate"]["name"]
                    == "wheel-package-publisher"
                ),
                None,
            )
            flavor_requirement = (
                None
                if root_node is None
                else next(
                    (
                        item
                        for item in root_node["revision"].get("flavor_requirements", [])
                        if item["requirement"]["requirement_id"]
                        == "publish-wheel-smoke-package"
                    ),
                    None,
                )
            )
            packaging_edge = next(
                (
                    edge
                    for edge in starter_lock["edges"]
                    if edge["requirement_id"] == "publish-wheel-smoke-package"
                ),
                None,
            )
            flavor_name = (
                None
                if flavor_requirement is None
                else flavor_requirement["flavor_revision"]["definition"]["coordinate"][
                    "name"
                ]
            )
            if (
                root_node is None
                or provider_node is None
                or flavor_requirement is None
                or flavor_name != "lang-python"
                or packaging_edge is None
                or packaging_edge["kind"] != "packaging"
                or packaging_edge["consumer_revision"] != starter_lock["root_revision"]
                or packaging_edge["provider_revision"] == starter_lock["root_revision"]
            ):
                raise RuntimeError(
                    "installed wheel did not preserve the exact selected-Flavor "
                    "packaging requirement and edge: "
                    f"root_present={root_node is not None}, "
                    f"provider_present={provider_node is not None}, "
                    f"flavor={flavor_name!r}, edge={packaging_edge!r}, "
                    f"root_revision={starter_lock['root_revision']!r}"
                )
            starter_lock_flavors = [
                selected["value"]
                for slot in root_node["target_flavor_selection"]["slots"]
                for selected in slot["selected"]
            ]
            expected_lock_flavors = [
                "make",
                "python",
                host_flavor,
                "pip",
            ]
            if starter_lock_flavors != expected_lock_flavors:
                raise RuntimeError(
                    "installed starter lock does not select the complete default "
                    "build, language, host, and package Flavors"
                )
            planned = json.loads(
                run(str(litai), "plan", "samples/hello-component", cwd=project).stdout
            )
            if (
                not planned["ok"]
                or not planned["result"]["standard_component_execution"][
                    "generation_plans"
                ]
            ):
                raise RuntimeError("installed starter Component cannot be planned")
            return {
                "project": project,
                "manifest": manifest,
                "validated": validated,
                "graph_exports": graph_exports,
                "upstream_origin": upstream_origin,
                "lifecycle_driver": lifecycle_driver,
                "source_intelligence": source_intelligence,
                "standard_project_version_check": standard_project_version_check,
                "installed_agent_bootstrap": installed_agent_bootstrap,
                "locked": locked,
                "starter_lock_flavors": starter_lock_flavors,
                "packaging_edge": packaging_edge,
                "planned": planned,
            }

        def run_reproducibility_and_second_install() -> str:
            second_environment = root / "environment-two"
            _create_environment(second_environment)
            second_scripts = second_environment / (
                "Scripts" if sys.platform == "win32" else "bin"
            )
            second_python = second_scripts / (
                "python.exe" if sys.platform == "win32" else "python"
            )
            run(
                str(second_python),
                "-m",
                "pip",
                "install",
                *dependency_install_arguments,
                str(wheel_files[0]),
                cwd=root,
            )
            second_standard_binding = json.loads(
                run(str(second_python), "-c", STANDARD_BINDING_PROBE, cwd=root).stdout
            )
            if second_standard_binding != standard_binding:
                raise RuntimeError(
                    "Standard distribution or policy identity changed between "
                    "clean installs"
                )
            repeated_source = root / "source-repeated"
            project_clean_source(repository, repeated_source)
            repeated_wheels = root / "wheels-repeated"
            repeated_wheels.mkdir()
            run(
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(repeated_wheels),
                str(repeated_source),
                cwd=root,
                env=build_environment,
            )
            repeated_wheel_files = tuple(repeated_wheels.glob("literate_ai-*.whl"))
            if len(repeated_wheel_files) != 1:
                raise RuntimeError(
                    "repeated wheel build did not produce exactly one distribution"
                )
            repeated_environment = root / "environment-repeated-build"
            _create_environment(repeated_environment)
            repeated_scripts = repeated_environment / (
                "Scripts" if sys.platform == "win32" else "bin"
            )
            repeated_python = repeated_scripts / (
                "python.exe" if sys.platform == "win32" else "python"
            )
            run(
                str(repeated_python),
                "-m",
                "pip",
                "install",
                *dependency_install_arguments,
                str(repeated_wheel_files[0]),
                cwd=root,
            )
            repeated_standard_binding = json.loads(
                run(str(repeated_python), "-c", STANDARD_BINDING_PROBE, cwd=root).stdout
            )
            if repeated_standard_binding != standard_binding:
                raise RuntimeError(
                    "Standard distribution or policy identity changed between clean "
                    "builds of the same exact revision and origin"
                )
            return _verify_standard_binding_and_tamper(
                second_python, standard_binding, root=root
            )

        def run_rust_harness_group() -> dict[str, object]:
            rust_harness = json.loads(
                run(
                    str(python),
                    "-I",
                    "-B",
                    str(repository / "tests/support/installed_rust_harness_journey.py"),
                    str(root / "rust library journey"),
                    standard_binding["distribution"],
                    cwd=root,
                ).stdout
            )
            if (
                type(rust_harness) is not dict
                or type(rust_harness.get("qualified")) is not bool
            ):
                raise RuntimeError("closed installed Rust qualification cell required")
            if rust_harness["qualified"] and (
                rust_harness.get("framework_distribution")
                != standard_binding["distribution"]
                or rust_harness.get("receipt_committed") is not True
                or rust_harness.get("synthetic_framework_observers") is not False
            ):
                raise RuntimeError(
                    "actual installed Rust framework and receipt required"
                )
            return rust_harness

        with ThreadPoolExecutor(
            max_workers=int(plan["max_workers"]), thread_name_prefix="wheel-smoke"
        ) as pool:
            golden_html_future = pool.submit(run_golden_and_html_group)
            starter_future = pool.submit(run_starter_project_group)
            admission_future = pool.submit(run_admission_cache_catalog_group)
            refresh_tree_future = pool.submit(run_refresh_tree_migration_parallel_group)
            probes_future = pool.submit(run_fast_probes)

            worker_future = (
                pool.submit(
                    bootstrap_real_worker_runtime,
                    root,
                    wheel_files[0],
                    standard_binding["distribution"],
                    wheel_directory=worker_wheel_directory,
                )
                if plan["worker_runtime_bootstrap"]
                else None
            )
            uv_worker_future = (
                pool.submit(
                    bootstrap_uv_tool_worker_runtime,
                    root,
                    wheel_files[0],
                    standard_binding["distribution"],
                    wheel_directory=worker_wheel_directory,
                )
                if plan["uv_tool_worker_bootstrap"]
                else None
            )
            repro_future = (
                pool.submit(run_reproducibility_and_second_install)
                if plan["repeated_wheel_build"]
                else None
            )
            rust_future = (
                pool.submit(run_rust_harness_group) if plan["rust_harness"] else None
            )

            probes = probes_future.result()
            operator_golden_paths, html_observability = golden_html_future.result()
            starter = starter_future.result()
            admission = admission_future.result()
            refresh_tree = refresh_tree_future.result()
            worker_litai, worker_runtime = (
                worker_future.result() if worker_future is not None else (None, None)
            )
            uv_tool_worker_runtime = (
                uv_worker_future.result() if uv_worker_future is not None else None
            )
            tamper_code = repro_future.result() if repro_future is not None else None
            rust_harness = (
                rust_future.result()
                if rust_future is not None
                else {
                    "qualified": False,
                    "skipped_by_profile": plan["profile"],
                    "reason": (
                        "Rust harness gated to --profile full or "
                        "--include-ecosystem rust"
                    ),
                }
            )

        # Runs after concurrent journeys finish so environment policy tamper
        # check never races with another thread in single-environment pr-core.
        lifecycle_codegraph_evidence = (
            assert_lifecycle_does_not_require_project_codegraph(
                worker_litai or litai, starter["project"]
            )
        )
        if tamper_code is None:
            tamper_code = _verify_standard_binding_and_tamper(
                python, standard_binding, root=root
            )

        if worker_wheel_directory is not None and worker_dependency_inputs != {
            path.name: file_identity(path)
            for path in sorted(worker_wheel_directory.iterdir())
        }:
            raise RuntimeError("reviewed worker dependency snapshot changed")
        if (
            run("git", "rev-parse", "HEAD", cwd=repository).stdout.strip()
            != git_revision
            or run(
                "git",
                "status",
                "--porcelain=v1",
                "--untracked-files=all",
                cwd=repository,
            ).stdout
        ):
            raise RuntimeError(
                "repository changed during installed-wheel qualification"
            )
        html_observability["retained"] = _retain_qualified_html(
            repository, root / "golden-created", html_observability["artifact"]
        )
        html_observability["update"]["retained"] = _retain_qualified_html(
            repository,
            root / "golden-created",
            html_observability["update"]["artifact"],
        )
        html_observability["version_health"]["retained"] = _retain_qualified_html(
            repository,
            root / "golden-created",
            html_observability["version_health"]["artifact"],
        )
        html_observability["lock_health"]["retained"] = _retain_qualified_html(
            repository,
            root / "golden-created",
            html_observability["lock_health"]["artifact"],
        )
        for state in html_observability["lock_health"]["states"]:
            state["retained"] = _retain_qualified_html(
                repository, root / "golden-created", state["artifact"]
            )
        for report in (
            html_observability["verification_health"],
            html_observability["verification_health"]["failed"],
        ):
            report["retained"] = _retain_qualified_html(
                repository, root / "golden-created", report["artifact"]
            )
        retained_manifest = None
        if arguments.profile == "full":
            retained_manifest = _retain_qualified_wheel(
                repository,
                wheel_files[0],
                revision=git_revision,
                version=declared_version,
                expected_identity=tested_wheel_identity,
            )
            if arguments.qualified_wheel_manifest is not None:
                export_qualified_wheel(
                    repository,
                    retained_manifest,
                    arguments.qualified_wheel_manifest,
                    revision=git_revision,
                    version=declared_version,
                )
        print(
            json.dumps(
                {
                    "ok": True,
                    "profile": plan["profile"],
                    "plan": plan,
                    "version": probes["version"],
                    "wheel": wheel_files[0].name,
                    "wheel_identity": tested_wheel_identity,
                    "retained_manifest": (
                        retained_manifest.relative_to(repository).as_posix()
                        if retained_manifest is not None
                        else None
                    ),
                    "parallel_checkpoint": refresh_tree["parallel_checkpoint"],
                    "operator_golden_paths": operator_golden_paths,
                    "retained_catalog_discovery": admission[
                        "retained_catalog_discovery"
                    ],
                    "repository_refresh": refresh_tree["repository_refresh"],
                    "html_observability": html_observability,
                    "tree_html": refresh_tree["tree_html"],
                    "rust_library_harness": rust_harness,
                    "project_identity_migration": refresh_tree["identity_migration"],
                    "skills": sorted(probes["installed"]),
                    "snapshot_replication_schema": probes["replication_schema"],
                    "version_contract": probes["version_contract"],
                    "sbom_profile": probes["sbom_profile"],
                    "schema_catalog": probes["schema_catalog"]["catalog_id"],
                    "published_schemas": probes["schema_versions"]["published_v1"],
                    "runtime_resources": probes["installed_runtime_resources"],
                    "runtime_environment": probes["runtime_environment"],
                    "evidence_signature_primitives": probes[
                        "installed_evidence_signatures"
                    ],
                    "project_command_imports": probes["project_command_imports"],
                    "worker_cpu": probes["installed_worker_cpu"],
                    "windows_retained_context": probes["windows_retained_context"],
                    "schema_catalog_versions": sorted(
                        key for key in probes["schema_versions"] if key.startswith("v")
                    ),
                    "version_check": probes["version_check"]["result"]["ok"],
                    "project_profile": starter["validated"]["result"]["profile"],
                    "project_graph_exports": starter["graph_exports"],
                    "project_default_flavors": starter["manifest"][
                        "default_flavor_selectors"
                    ],
                    "project_source_intelligence": starter["source_intelligence"],
                    "project_codegraph_lifecycle": lifecycle_codegraph_evidence,
                    "worker_runtime": worker_runtime,
                    "worker_dependency_inputs": worker_dependency_inputs,
                    "uv_tool_worker_runtime": uv_tool_worker_runtime,
                    "project_update_origin": starter["upstream_origin"],
                    "project_reparent_noop": True,
                    "project_standard_binding": starter["lifecycle_driver"],
                    "project_standard_version_check": starter[
                        "standard_project_version_check"
                    ],
                    "installed_agent_bootstrap": starter["installed_agent_bootstrap"],
                    "starter_lock_current": starter["locked"]["result"]["current"],
                    "starter_lock_flavors": starter["starter_lock_flavors"],
                    "selected_flavor_packaging_provider": {
                        "capability": starter["packaging_edge"]["capability"],
                        "flavor": "python",
                        "provider": "component://example/wheel-package-publisher",
                        "requirement": starter["packaging_edge"]["requirement_id"],
                    },
                    "starter_recipe_identity": starter["planned"]["result"][
                        "recipe_identity"
                    ],
                    "source_admission_lifecycle": admission[
                        "source_admission_lifecycle"
                    ],
                    "cache_continuation": admission["cache_continuation"],
                    "standard_binding": standard_binding,
                    "standard_binding_tamper_code": tamper_code,
                },
                sort_keys=True,
            )
        )
    return 0


def _run_with_budget() -> int:
    budget_minutes = int(os.environ.get("LITAI_WHEEL_SMOKE_BUDGET_MINUTES", "0"))
    started = time.monotonic()
    try:
        return _main()
    finally:
        elapsed = time.monotonic() - started
        if budget_minutes > 0 and elapsed > budget_minutes * 60:
            name = os.environ.get("LITAI_WHEEL_SMOKE_MATRIX_NAME", "Wheel smoke")
            print(
                f"::warning title=Shard duration budget exceeded::{name} took "
                f"{elapsed:.0f}s, exceeding budget_minutes={budget_minutes}m",
                file=sys.stderr,
            )


def main() -> int:
    run = attach_run()
    if run is None:
        return _run_with_budget()
    context = run.node(
        "installed/wheel-smoke",
        operation="installed.wheel-smoke",
        parent=os.environ.get("LITAI_EVIDENCE_PARENT"),
    )
    with context as node:
        status = _run_with_budget()
        if status and isinstance(node, EvidenceNode):
            node.fail(f"wheel smoke exited with status {status}")
        return status


if __name__ == "__main__":
    raise SystemExit(main())
