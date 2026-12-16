"""Shared types, registries, bindings, and helpers for local Standard lifecycle."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from literate_ai._filesystem import path_is_link_or_reparse
from literate_ai._lazy import load_symbol
from literate_ai.adapters._processes import run_with_tree_kill
from literate_ai.adapters.builders import run_bounded_process
from literate_ai.adapters.dependencies import HostDependencyObservation
from literate_ai.adapters.lifecycle.standard_npm import StandardNpmTarget
from literate_ai.adapters.lifecycle.standard_python import (
    StandardPythonDependencyObserver,
)
from literate_ai.adapters.source_evidence_validation import (
    SourceEvidenceValidationInputs,
)
from literate_ai.application.standard_project_lifecycle import (
    StandardComponentBuildPlan,
)
from literate_ai.contracts import (
    CYCLONEDX_SOURCE_SBOM_PATH,
    CycloneDxBomBinding,
    CycloneDxManagedGraph,
    generated_source_tree_identity,
)
from literate_ai.contracts.component_locking import ComponentLock
from literate_ai.contracts.executable_components import (
    ComponentCommandContract,
    ComponentCommandPhase,
    GeneratedSourceCandidate,
    PackagePlan,
    PackageResult,
    SourceGenerationRunOutput,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_identity
from literate_ai.contracts.product_json import product_json_bytes, product_json_identity
from literate_ai.diagnostics import inherited_verbose_environment
from literate_ai.generated_tests import (
    GENERATED_TEST_SUITE_PATH,
    ValidatedGeneratedTestSuite,
)
from literate_ai.security import BuildAuthorization

if TYPE_CHECKING:
    from literate_ai.adapters.native_sdk_package import NativeSdkPackageResources
    from literate_ai.adapters.native_sdk_package_scope import (
        NativeSdkPackageExecutionScope,
    )


class LocalStandardLifecycleError(RuntimeError):
    pass


class GeneratedCandidateCommandError(LocalStandardLifecycleError):
    """A generated build or generated-test command rejected candidate bytes."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class PersistentServiceAcceptanceError(LocalStandardLifecycleError):
    """Independent persistent-service acceptance failed with child diagnostics."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        phase: str,
        returncode: int | None,
        stdout: str,
        stderr: str,
        contract_identity: str | None = None,
    ) -> bytes:
        self.code = code
        self.message = message
        self.phase = phase
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.contract_identity = contract_identity
        self.message_limit = 8192
        super().__init__(message)


_CHILD_DIAGNOSTIC_BYTES = 4096
_PRIVATE_CHILD_PATH = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:[A-Za-z]:\\[^\r\n\t\"']+|/(?:[^/\s\"']+/)+[^/\s\"']*)"
)


_GENERATED_TEST_PROTOCOL_FAILURE_PREFIXES = (
    "generated-test runner did not emit",
    "generated-test runner emitted",
)
_HOST_PROCESS_ENVIRONMENT_KEYS = (
    "COMSPEC",
    "HOME",
    "HOMEDRIVE",
    "HOMEPATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LOGNAME",
    "PATHEXT",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USER",
    "USERPROFILE",
    "WINDIR",
    "__CF_USER_TEXT_ENCODING",
)


_WINDOWS_HOST_PROCESS_ENVIRONMENT_KEYS = (
    "ALLUSERSPROFILE",
    "APPDATA",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "INCLUDE",
    "LIB",
    "LIBPATH",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "SYSTEMDRIVE",
    "UCRTVERSION",
    "UNIVERSALCRTSDKDIR",
    "VCINSTALLDIR",
    "VCTOOLSINSTALLDIR",
    "VSINSTALLDIR",
    "WINDOWSSDKDIR",
    "WINDOWSSDKVERSION",
)


def _host_process_environment() -> dict[str, str]:
    """Host keys a child interpreter needs when the packaged environment is empty."""

    environment = {"PATH": os.environ.get("PATH") or os.defpath}
    keys = (
        (*_HOST_PROCESS_ENVIRONMENT_KEYS, *_WINDOWS_HOST_PROCESS_ENVIRONMENT_KEYS)
        if os.name == "nt"
        else _HOST_PROCESS_ENVIRONMENT_KEYS
    )
    for name in keys:
        value = os.environ.get(name)
        if value:
            environment[name] = value
    if os.name != "nt" and sys.platform != "darwin":
        environment.setdefault("LANG", "C.UTF-8")
        environment.setdefault("LC_ALL", "C.UTF-8")
    return environment


def _child_process_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """Overlay one packaged environment onto host process essentials."""

    completed = _host_process_environment()
    completed.update(environment)
    return inherited_verbose_environment(completed)


class _RecordedHostDependencyObserver:
    """Replay the exact toolchain closure observed before lifecycle execution."""

    def __init__(self, observation: HostDependencyObservation) -> None:
        self.observation = observation

    def observe(
        self, _build: Mapping[str, object], *, root_ref: str
    ) -> HostDependencyObservation:
        if not isinstance(root_ref, str) or not root_ref:
            raise LocalStandardLifecycleError(
                "resolved dependency observation requires one Component root"
            )
        component_refs = {
            str(component["bom-ref"])
            for component in self.observation.components
            if isinstance(component.get("bom-ref"), str)
        }
        observed_roots = {
            source
            for source, _target in self.observation.edges
            if source not in component_refs
        }
        if len(observed_roots) > 1:
            raise LocalStandardLifecycleError(
                "toolchain dependency observation has competing root references"
            )
        original_root = next(iter(observed_roots), None)
        edges = tuple(
            sorted(
                {
                    (root_ref if source == original_root else source, target)
                    for source, target in self.observation.edges
                }
            )
        )
        return HostDependencyObservation(self.observation.components, edges)


@dataclass(frozen=True, slots=True)
class LocalResolvedExecutionCommand:
    """Exact shell-free command needed to rerun one accepted local export."""

    argv: tuple[str, ...]
    cwd: Path
    environment: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "argv": list(self.argv),
            "cwd": str(self.cwd),
            "environment": {key: value for key, value in self.environment},
        }


_ARTIFACT_MANIFEST = "artifact-manifest.json"
_ARTIFACT_CHECKPOINT_SCHEMA = "literate-ai/local-standard-artifact-checkpoint@1"
_ARTIFACT_CHECKPOINT_ROOT = ".literate"
_ARTIFACT_CHECKPOINT_DIRNAME = "artifact-checkpoints"
_RESOLVED_SBOM = ".literate/resolved-sbom.cdx.json"
_NPM_EVIDENCE_MANIFEST = ".literate/npm/evidence-manifest.json"
_MAX_NPM_PROCESS_OUTPUT_BYTES = 16 * 1024 * 1024
_MAX_NPM_INSTALLED_ENTRIES = 200_000
_MAX_NPM_INSTALLED_FILE_BYTES = 128 * 1024 * 1024
_MAX_NPM_INSTALLED_TREE_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class LocalProjectPackageCustody:
    package_plan: PackagePlan
    package_result: PackageResult
    root: Path
    artifact_paths: Mapping[str, Path]
    root_plan: StandardComponentBuildPlan
    generated_test_suite: ValidatedGeneratedTestSuite
    tree_identity: ContentIdentity
    native_sdk_resources: NativeSdkPackageResources | None = None
    native_sdk_execution_scope: NativeSdkPackageExecutionScope | None = None
    python_dependency_observer: StandardPythonDependencyObserver | None = None
    python_artifact_tree_identity: ContentIdentity | None = None


def _directory_export_bytes(root: Path) -> bytes:
    """Encode one directory export as deterministic immutable ZIP bytes."""

    from literate_ai.adapters.directory_artifacts import directory_export_bytes

    try:
        return directory_export_bytes(root)
    except ValueError as exc:
        raise LocalStandardLifecycleError(str(exc)) from exc


def _require_generated_export(path: Path) -> None:
    """Reject generated build output defects with a stable repairable code."""

    try:
        valid = not path.is_symlink() and path.exists()
        if valid and path.is_dir():
            _directory_export_bytes(path)
        elif valid:
            valid = path.is_file()
    except (OSError, LocalStandardLifecycleError):
        valid = False
    if not valid:
        raise GeneratedCandidateCommandError(
            "builder.generated-source-rejected",
            "generated build did not produce the exact declared export",
        )


def _local_tree_identity(
    root: Path, *, excluded: frozenset[str] = frozenset()
) -> ContentIdentity:
    return canonical_identity(_local_tree_document(root, excluded=excluded))


def _local_tree_document(
    root: Path, *, excluded: frozenset[str] = frozenset()
) -> dict[str, object]:
    """Tree custody with case-sensitive component ordering on every host."""

    root = root.resolve(strict=True)
    entries: list[dict[str, str]] = []
    for path in sorted(root.rglob("*"), key=lambda path: path.relative_to(root).parts):
        if _call_path_is_link_or_reparse(path):
            raise LocalStandardLifecycleError("generated trees cannot contain links")
        if not path.is_file() and not path.is_dir():
            raise LocalStandardLifecycleError("artifact trees require regular files")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            if relative in excluded:
                continue
            entries.append(
                {
                    "path": relative,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
    if not entries:
        raise LocalStandardLifecycleError("generated tree is empty")
    return {"schema": "literate-ai/local-source-tree@1", "files": entries}


def local_tree_identity(root: Path) -> ContentIdentity:
    """Identity of every regular file in one local lifecycle tree."""

    return _local_tree_identity(root)


def local_generated_source_tree_identity(root: Path) -> ContentIdentity:
    """Public canonical generated-source identity for one local regular tree."""

    resolved = root.resolve(strict=True)
    files: dict[str, bytes] = {}
    for path in sorted(resolved.rglob("*")):
        relative = path.relative_to(resolved)
        if ".codegraph" in relative.parts:
            continue
        if path.is_symlink():
            raise LocalStandardLifecycleError("generated trees cannot contain links")
        if path.is_dir():
            continue
        if not path.is_file():
            raise LocalStandardLifecycleError(
                "generated trees must contain only regular files"
            )
        files[relative.as_posix()] = path.read_bytes()
    try:
        return ContentIdentity.parse_uri(generated_source_tree_identity(files))
    except (TypeError, ValueError) as exc:
        raise LocalStandardLifecycleError(
            "generated tree does not form a canonical portable source tree"
        ) from exc


class LocalSourceTreeRegistry:
    """Process-local custody mapping from immutable tree identity to its directory."""

    def __init__(self) -> None:
        self._paths: dict[str, Path] = {}
        self._evidence: dict[str, LocalGeneratedSourceCustody] = {}
        self._validation_inputs: dict[str, SourceEvidenceValidationInputs] = {}

    def register(
        self,
        candidate: GeneratedSourceCandidate,
        root: Path,
        *,
        source_generation_identity: ContentIdentity | None = None,
        recipe: object | None = None,
        validation_inputs: SourceEvidenceValidationInputs | None = None,
    ) -> None:
        if recipe is not None and validation_inputs is not None:
            raise LocalStandardLifecycleError(
                "source validation authority is ambiguous"
            )
        if validation_inputs is not None and not isinstance(
            validation_inputs, SourceEvidenceValidationInputs
        ):
            raise TypeError("source validation inputs must be typed")
        path = root.resolve(strict=True)
        if _call_local_generated_source_tree_identity(path) != candidate.tree_identity:
            raise LocalStandardLifecycleError(
                "candidate identity does not match generated files"
            )
        existing = self._paths.get(candidate.tree_identity.uri)
        if existing is not None and existing != path:
            raise LocalStandardLifecycleError(
                "source identity has competing custody paths"
            )
        custody = None
        if recipe is not None:
            if not isinstance(
                getattr(recipe, "managed_sbom_graph", None), CycloneDxManagedGraph
            ):
                raise LocalStandardLifecycleError(
                    "generated source custody requires its managed SBOM graph"
                )
            validation_inputs = SourceEvidenceValidationInputs.from_recipe(recipe)
        if validation_inputs is not None:
            managed_graph = validation_inputs.managed_graph
            source_bom_path = path.joinpath(*Path(CYCLONEDX_SOURCE_SBOM_PATH).parts)
            suite_path = path.joinpath(*Path(GENERATED_TEST_SUITE_PATH).parts)
            if (
                source_bom_path.is_symlink()
                or not source_bom_path.is_file()
                or suite_path.is_symlink()
                or not suite_path.is_file()
            ):
                raise LocalStandardLifecycleError(
                    "generated source custody requires its source SBOM and test suite"
                )
            source_bom_content = source_bom_path.read_bytes()
            suite_content = suite_path.read_bytes()
            source_bom, suite = validation_inputs.validate(
                source_bom_content, suite_content
            )
            suite_identity = ContentIdentity.parse_uri(suite.content_identity)
            if (
                source_bom.bom_identity != candidate.source_bom_identity
                or suite_identity != candidate.generated_test_suite_identity
            ):
                raise LocalStandardLifecycleError(
                    "generated source evidence differs from its candidate identities"
                )
            generation_identity = source_generation_identity or candidate.identity
            custody = LocalGeneratedSourceCustody(
                candidate=candidate,
                source_generation_identity=generation_identity,
                managed_graph=managed_graph,
                source_bom=source_bom,
                source_bom_content=source_bom_content,
                generated_test_suite=suite,
                generated_test_suite_content=suite_content,
            )
            existing_inputs = self._validation_inputs.get(candidate.tree_identity.uri)
            if existing_inputs is not None and existing_inputs != validation_inputs:
                raise LocalStandardLifecycleError(
                    "source identity has competing validation authority"
                )
            existing_evidence = self._evidence.get(candidate.tree_identity.uri)
            if existing_evidence is not None and existing_evidence != custody:
                raise LocalStandardLifecycleError(
                    "source identity has competing evidence custody"
                )
        self._paths[candidate.tree_identity.uri] = path
        if custody is not None:
            self._evidence[candidate.tree_identity.uri] = custody
            self._validation_inputs[candidate.tree_identity.uri] = validation_inputs

    def validation_inputs(
        self, identity: ContentIdentity
    ) -> SourceEvidenceValidationInputs:
        """Export captured authority while registered source remains current."""
        self.resolve(identity)
        try:
            return self._validation_inputs[identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "generated source has no validation authority"
            ) from exc

    def registered_root(self, identity: ContentIdentity) -> Path:
        """Return registration metadata; callers must verify current source bytes."""
        try:
            return self._paths[identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "generated source tree is not registered"
            ) from exc

    def resolve(self, identity: ContentIdentity) -> Path:
        path = self.registered_root(identity)
        if _call_local_generated_source_tree_identity(path) != identity:
            raise LocalStandardLifecycleError("registered generated source changed")
        return path

    def evidence(self, identity: ContentIdentity) -> LocalGeneratedSourceCustody:
        self.resolve(identity)
        return self.registered_evidence(identity)

    def registered_evidence(
        self, identity: ContentIdentity
    ) -> LocalGeneratedSourceCustody:
        """Read registration evidence; verify current bytes separately."""
        try:
            return self._evidence[identity.uri]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "generated source tree has no strict evidence custody"
            ) from exc


@dataclass(frozen=True, slots=True)
class LocalGeneratedSourceCustody:
    """Host-path-free custody of exact generated source evidence."""

    candidate: GeneratedSourceCandidate
    source_generation_identity: ContentIdentity
    managed_graph: CycloneDxManagedGraph
    source_bom: CycloneDxBomBinding
    source_bom_content: bytes = field(repr=False)
    generated_test_suite: ValidatedGeneratedTestSuite
    generated_test_suite_content: bytes = field(repr=False)

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(self.identity_document())

    def identity_document(self) -> dict[str, object]:
        """The exact existing custody payload, without filesystem locations."""

        return {
            "schema": "literate-ai/local-generated-source-custody@1",
            "candidate_identity": self.candidate.identity.uri,
            "source_generation_identity": self.source_generation_identity.uri,
            "source_tree_identity": self.candidate.tree_identity.uri,
            "source_bom_identity": self.source_bom.bom_identity.uri,
            "managed_graph_identity": self.managed_graph.identity.uri,
            "generated_test_suite_identity": (
                self.generated_test_suite.content_identity
            ),
        }


@dataclass(frozen=True, slots=True)
class LocalIndependentAcceptanceCase:
    """One verifier-owned packaged-application input and exact known result."""

    case_id: str
    arguments_document: bytes = field(repr=False)
    expected_result_document: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if not self.case_id or "\x00" in self.case_id:
            raise ValueError("independent acceptance case ID must be nonempty")
        try:
            arguments = json.loads(self.arguments_document)
            expected = json.loads(self.expected_result_document)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
            raise ValueError("independent acceptance case must contain JSON") from exc
        if not isinstance(arguments, list):
            raise ValueError("independent acceptance arguments must be an array")
        if (
            product_json_bytes(arguments) != self.arguments_document
            or product_json_bytes(expected) != self.expected_result_document
        ):
            raise ValueError("independent acceptance values must be canonical JSON")

    @classmethod
    def create(
        cls, case_id: str, arguments: list[object], expected_result: object
    ) -> LocalIndependentAcceptanceCase:
        return cls(
            case_id,
            product_json_bytes(arguments),
            product_json_bytes(expected_result),
        )

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": "literate-ai/local-independent-acceptance-case@1",
                "case_id": self.case_id,
                "arguments_identity": product_json_identity(
                    json.loads(self.arguments_document)
                ).uri,
                "expected_result_identity": product_json_identity(
                    json.loads(self.expected_result_document)
                ).uri,
            }
        )


def _parse_sse_events(text: str) -> tuple[dict[str, str], ...]:
    events: list[dict[str, str]] = []
    current: dict[str, str] = {}
    data: list[str] = []
    for line in (*text.splitlines(), ""):
        if not line:
            if data:
                current["data"] = "\n".join(data)
            if current:
                events.append(current)
            current = {}
            data = []
            continue
        if line.startswith(":"):
            continue
        field, separator, value = line.partition(":")
        if not separator:
            value = ""
        elif value.startswith(" "):
            value = value[1:]
        if field == "data":
            data.append(value)
        elif field in {"event", "id", "retry"}:
            current[field] = value
    return tuple(events)


class LocalIndependentAcceptanceOracle(Protocol):
    """Verifier boundary withheld from specifications, prompts, and generated source."""

    @property
    def identity(self) -> ContentIdentity: ...

    def cases(
        self, component_lock: ComponentLock
    ) -> tuple[LocalIndependentAcceptanceCase, ...]: ...


class RegisteredSourceGenerationRunner:
    """Decorate a source-only runner with exact local tree custody."""

    def __init__(
        self,
        delegate: Callable[[object], SourceGenerationRunOutput],
        registry: LocalSourceTreeRegistry,
    ) -> None:
        self.delegate = delegate
        self.registry = registry

    def __call__(self, prepared: object) -> SourceGenerationRunOutput:
        return self._register(prepared, self.delegate(prepared))

    def _register(self, prepared, output):
        if not isinstance(output, SourceGenerationRunOutput):
            raise LocalStandardLifecycleError(
                "source runner returned an invalid output"
            )
        workspace = Path(prepared.workspace.locator)
        self.registry.register(
            output.candidate,
            workspace,
            source_generation_identity=output.identity,
            recipe=prepared.recipe,
        )
        return output

    def planned_cache_key(self, prepared: object):
        return self.delegate.planned_cache_key(prepared)

    def record_restored_cache_key(self, candidate: object, cache_key: object) -> None:
        self.delegate.record_restored_cache_key(candidate, cache_key)


@dataclass(frozen=True, slots=True)
class LocalComponentToolBinding:
    """Explicit host command bound to one exact observed toolchain identity."""

    executable: str
    arguments: tuple[str, ...] = ()
    authority_identity: ContentIdentity | None = None
    environment: tuple[tuple[str, str], ...] = ()
    _authority_guard: Callable[[], None] | None = field(
        default=None, repr=False, compare=False
    )
    _initial_identity: ContentIdentity = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.executable, str)
            or not self.executable
            or "\x00" in self.executable
        ):
            raise ValueError(
                "local tool binding executable must be a nonempty argv token"
            )
        path = Path(self.executable)
        if not path.is_absolute():
            raise ValueError("local tool binding must use an absolute executable path")
        resolved = path.resolve(strict=True)
        if not resolved.is_file():
            raise ValueError("local tool binding executable must be a regular file")
        if not isinstance(self.arguments, tuple) or any(
            not isinstance(item, str) or not item or "\x00" in item
            for item in self.arguments
        ):
            raise ValueError("local tool binding arguments must be safe argv tokens")
        if self.authority_identity is not None and not isinstance(
            self.authority_identity, ContentIdentity
        ):
            raise TypeError("local tool binding authority must be a ContentIdentity")
        if (
            not isinstance(self.environment, tuple)
            or any(
                not isinstance(name, str)
                or not name
                or not isinstance(value, str)
                or "\x00" in name + value
                or "=" in name
                for name, value in self.environment
            )
            or len({name.casefold() for name, _value in self.environment})
            != len(self.environment)
        ):
            raise ValueError(
                "local tool binding environment must be unique string pairs"
            )
        if self._authority_guard is not None and not callable(self._authority_guard):
            raise TypeError("local tool binding guard must be callable")
        selected_executable = (
            str(path) if self.authority_identity is not None else str(resolved)
        )
        object.__setattr__(self, "executable", selected_executable)
        object.__setattr__(self, "_initial_identity", self._current_identity())

    @classmethod
    def from_observed_toolchain(
        cls,
        toolchain: object,
        *,
        guard: Callable[[], None] | None = None,
    ) -> LocalComponentToolBinding:
        """Adapt an existing exact host-toolchain observation without weakening it."""

        command = getattr(toolchain, "command", None)
        raw_identity = getattr(toolchain, "identity", None)
        selected_guard = guard or getattr(toolchain, "require_unchanged", None)
        if (
            not isinstance(command, tuple)
            or not command
            or not isinstance(raw_identity, str)
            or not callable(selected_guard)
        ):
            raise TypeError(
                "observed toolchain must expose command, identity, and drift guard"
            )
        return cls(
            command[0],
            command[1:],
            ContentIdentity.parse_uri(raw_identity),
            tuple(getattr(toolchain, "environment", ())),
            selected_guard,
        )

    def _current_identity(self) -> ContentIdentity:
        path = Path(self.executable)
        data = path.read_bytes()
        return canonical_identity(
            {
                "schema": "literate-ai/local-tool-command@1",
                "arguments": list(self.arguments),
                "environment": dict(self.environment),
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
            }
        )

    @property
    def toolchain_identity(self) -> ContentIdentity:
        """Content-derived launcher identity suitable for a locked contract."""

        self.require_unchanged()
        return self.authority_identity or self._initial_identity

    @property
    def command(self) -> tuple[str, ...]:
        return (self.executable, *self.arguments)

    def require_command_unchanged(self) -> None:
        """Check bound command custody without invoking a native observer.

        This does not establish native toolchain currentness. Bounded callers
        must also use the original native owner with the actual child environment
        and remaining deadline; ordinary require_unchanged retains that guard.
        """
        if self._current_identity() != self._initial_identity:
            raise LocalStandardLifecycleError(
                "locked local tool executable changed after binding"
            )

    def require_unchanged(self) -> None:
        self.require_command_unchanged()
        if self._authority_guard is not None:
            try:
                self._authority_guard()
            except Exception as exc:
                raise LocalStandardLifecycleError(
                    "observed local toolchain changed after binding"
                ) from exc


def required_command_toolchains(
    contracts: tuple[ComponentCommandContract, ...],
    command_phases: tuple[ComponentCommandPhase, ...],
    npm_targets: tuple[StandardNpmTarget, ...] = (),
) -> frozenset[str]:
    """Exact host command identities for one canonical execution scope."""
    if (
        not isinstance(command_phases, tuple)
        or any(not isinstance(phase, ComponentCommandPhase) for phase in command_phases)
        or command_phases
        != tuple(phase for phase in ComponentCommandPhase if phase in command_phases)
    ):
        raise ValueError("command phases must be a canonical phase tuple")
    if any(not isinstance(item, ComponentCommandContract) for item in contracts):
        raise TypeError("local commands must use ComponentCommandContract")
    required_toolchains = {
        item.tool_binding(phase).toolchain_identity.uri
        for item in contracts
        for phase in command_phases
    }
    for item in contracts:
        for entrypoint in item.entrypoint_contracts or ():
            required_toolchains.update(
                binding.toolchain_identity.uri
                for binding in entrypoint.tool_bindings
                if binding.phase in command_phases
            )
        if command_phases == tuple(ComponentCommandPhase):
            acceptance = item.library_acceptance_toolchain_identity
            if acceptance is not None:
                required_toolchains.add(acceptance.uri)
    if any(not isinstance(item, StandardNpmTarget) for item in npm_targets):
        raise TypeError("npm_targets must contain StandardNpmTarget values")
    if ComponentCommandPhase.BUILD in command_phases:
        _STANDARD_JAVASCRIPT_BUILD_DRIVER = load_symbol(
            "literate_ai.adapters.standard_project", "_STANDARD_JAVASCRIPT_BUILD_DRIVER"
        )

        required_toolchains.update(
            item.language_compiler_identity.uri
            for item in contracts
            if len(item.command(ComponentCommandPhase.BUILD).argv) >= 4
            and item.command(ComponentCommandPhase.BUILD).argv[2:4]
            == (_STANDARD_JAVASCRIPT_BUILD_DRIVER, "javascript-tree")
        )
        required_toolchains.update(
            target.node_toolchain_identity.uri for target in npm_targets
        )
    return frozenset(required_toolchains)


_FACADE_MODULE = "literate_ai.adapters.lifecycle.standard_local"


def _facade_attr(name: str, default: Any) -> Any:
    facade = sys.modules.get(_FACADE_MODULE)
    if facade is not None:
        return getattr(facade, name, default)
    return default


def _call_build_authorization(*args: Any, **kwargs: Any) -> Any:
    return _facade_attr("BuildAuthorization", BuildAuthorization)(*args, **kwargs)


def _call_run_with_tree_kill(*args: Any, **kwargs: Any) -> Any:
    return _facade_attr("run_with_tree_kill", run_with_tree_kill)(*args, **kwargs)


def _call_run_bounded_process() -> Any:
    return _facade_attr("run_bounded_process", run_bounded_process)


def _call_path_is_link_or_reparse(path: Path) -> bool:
    return bool(_facade_attr("path_is_link_or_reparse", path_is_link_or_reparse)(path))


def _call_local_tree_identity(root: Path) -> ContentIdentity:
    return _facade_attr("local_tree_identity", local_tree_identity)(root)


def _call_local_generated_source_tree_identity(root: Path) -> ContentIdentity:
    return _facade_attr(
        "local_generated_source_tree_identity",
        local_generated_source_tree_identity,
    )(root)


def _max_npm_installed_entries() -> int:
    return int(_facade_attr("_MAX_NPM_INSTALLED_ENTRIES", _MAX_NPM_INSTALLED_ENTRIES))
