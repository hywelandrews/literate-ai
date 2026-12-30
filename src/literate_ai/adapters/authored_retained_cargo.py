"""Authored retained-Cargo receiving, materialization, guarded execution & admission.

Composes model-free authored qualification reopening
(`authored_qualification_receiving`) with the native Cargo v2 workspace, patch,
test, and custody primitives without touching source-derived v1/v2 admission or
granting unreviewed execution rights.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import tempfile
import time
import unicodedata
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from literate_ai._filesystem import require_safe_directory
from literate_ai.adapters._write_reservations import (
    WriteReservationTarget,
    acquire_write_reservations,
)
from literate_ai.adapters.authored_qualification_capture import _acceptances
from literate_ai.adapters.authored_qualification_projection import (
    open_current_authored_qualification_projection,
    reopen_projected_authored_qualification,
)
from literate_ai.adapters.authored_qualification_receiving import (
    CurrentAuthoredQualificationReceivingPlan,
    open_authored_qualification_receiving_plan,
)
from literate_ai.adapters.authored_qualification_reopening import (
    ReopenedAuthoredQualification,
)
from literate_ai.adapters.builders import run_bounded_process
from literate_ai.adapters.builders.cargo import CargoToolchain
from literate_ai.adapters.builders.rust import RustToolchain
from literate_ai.adapters.cargo_workspace_patches_v2 import (
    verify_cargo_workspace_patches_v2,
)
from literate_ai.adapters.component_lock_application import (
    current_project_component_lock_bindings,
    current_project_component_lock_identities,
)
from literate_ai.adapters.component_locks import ComponentLockStore
from literate_ai.adapters.conversion_authority import (
    CONVERSION_AUTHORITY_FILE,
    FilesystemConversionAuthorityStore,
)
from literate_ai.adapters.directory_artifacts import read_directory_export
from literate_ai.adapters.exclusive_directory import (
    directory_node,
    publish_directory_between_owned_parents_exclusive,
    publish_directory_exclusive,
)
from literate_ai.adapters.lifecycle.standard_local import LocalComponentToolBinding
from literate_ai.adapters.lifecycle_lock import project_lifecycle_lock
from literate_ai.adapters.locked_generation_authority import (
    read_only_component_catalog_observations,
)
from literate_ai.adapters.project_validation import validated_project_authority_identity
from literate_ai.adapters.qualification_archive import reopen_qualification_archive
from literate_ai.adapters.qualification_capture import (
    capture_qualification_product_blobs,
)
from literate_ai.adapters.retained_cargo_execution import (
    RetainedCargoCommandObservation,
    RetainedCargoExecutionError,
)
from literate_ai.adapters.retained_cargo_execution_inputs import _state
from literate_ai.adapters.retained_cargo_files import _require_absent, _unique_object
from literate_ai.adapters.retained_cargo_input_owners_v2 import (
    RetainedCargoInputOwnersV2,
    RetainedCargoInputRootV2,
    capture_retained_cargo_input_owners_v2,
)
from literate_ai.adapters.retained_cargo_plan import (
    _verify_retained_cargo_package_values,
    bound_cargo_packages,
)
from literate_ai.adapters.retained_cargo_test_execution_v2 import (
    observe_retained_cargo_tests_v2,
)
from literate_ai.adapters.retained_cargo_tree_v2 import capture_retained_cargo_tree_v2
from literate_ai.adapters.retained_harness_receipts import (
    _implementation_root,
    _load_retained_documents,
    _require_qualified_parity,
    _retained_project_authority_observation,
)
from literate_ai.adapters.retained_package_tree import (
    RetainedPackageTree,
    write_staged_package,
)
from literate_ai.application.generation_preparation import GenerationPreparationRequest
from literate_ai.contracts.authored_qualification_runs import AuthoredQualificationRun
from literate_ai.contracts.authored_retained_cargo import (
    AuthoredRetainedCargoAdmissionReceipt,
    AuthoredRetainedCargoBinding,
)
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.identity import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.paths import (
    canonical_relative_posix_path,
    canonical_relative_posix_paths,
)
from literate_ai.contracts.retained_cargo_admission import (
    RetainedCargoSourceRetirement,
)
from literate_ai.contracts.retained_cargo_policy import RetainedLibraryGatePolicyV2
from literate_ai.contracts.retained_cargo_test_protocol import (
    RetainedCargoCustomProtocol,
    RetainedCargoExcludedProtocol,
)
from literate_ai.contracts.retained_cargo_tests_v2 import RetainedCargoTestInventoryV2
from literate_ai.contracts.retained_cargo_workspace_v2 import (
    RetainedCargoWorkspacePlanV2,
)
from literate_ai.contracts.retained_libraries import RetainedLibraryExportSet
from literate_ai.projects import (
    PROJECT_FILENAME,
    LoadedProject,
    PinnedInputClosure,
    ProjectConfigurationStore,
    read_only_project_configuration_parses,
)

_CREATION_KEY = object()
_DOCUMENTS = (
    ("inventory", ".literate/harness-inventory.json"),
    ("baseline", ".literate/legacy-harness-baseline.json"),
    ("parity", ".literate/legacy-wrapper-parity.json"),
    ("lift_shift", ".literate/legacy-lift-shift.json"),
)


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoReviewedFiles:
    """Pinned reviewed documents for an authored retained-Cargo consumer."""

    project: LoadedProject
    binding: AuthoredRetainedCargoBinding
    plan: RetainedCargoWorkspacePlanV2
    policy: RetainedLibraryGatePolicyV2
    inventory: RetainedCargoTestInventoryV2
    document_paths: tuple[str, ...]
    _inputs: PinnedInputClosure = field(repr=False, compare=False)

    def require_unchanged(self) -> None:
        require_safe_directory(self.project.root)
        self._inputs.require_unchanged()

    @property
    def identity(self) -> ContentIdentity:
        self.require_unchanged()
        return canonical_identity(
            {
                "schema": "literate-ai/authored-retained-cargo-reviewed-files@1",
                "project_id": self.project.definition.project_id,
                "binding": self.binding.identity.uri,
                "plan": self.plan.identity.uri,
                "policy": self.policy.identity.uri,
                "inventory": self.inventory.identity.uri,
                "document_paths": list(self.document_paths),
                "files": self._inputs.identity,
            }
        )


def read_authored_retained_cargo_review(
    project_root: Path,
    *,
    binding_path: str,
    reviewed_binding: BlobRef,
    plan_path: str,
    gate_policy_path: str,
    test_inventory_path: str,
    maximum_file_bytes: int = 256 * 1024 * 1024,
    maximum_total_bytes: int = 1024 * 1024 * 1024,
) -> AuthoredRetainedCargoReviewedFiles:
    """Reopen exact reviewed authored retained-Cargo documents under byte custody."""
    if (
        type(maximum_file_bytes) is not int
        or type(maximum_total_bytes) is not int
        or not 0 < maximum_file_bytes <= 256 * 1024 * 1024
        or not maximum_file_bytes <= maximum_total_bytes <= 1024 * 1024 * 1024
    ):
        raise ValueError("retained.cargo.authored-review-limits-invalid")
    paths = (
        PROJECT_FILENAME,
        binding_path,
        plan_path,
        gate_policy_path,
        test_inventory_path,
    )
    canonical_relative_posix_paths(paths, label="reviewed authored Cargo documents")
    if any(len(path) > 128 for path in paths):
        raise ValueError("retained.cargo.authored-review-path-too-long")
    root = Path(project_root).absolute()
    if ".." in root.parts:
        raise ValueError("retained.cargo.project-path-unsafe")
    require_safe_directory(root)
    inputs = PinnedInputClosure(
        maximum_files=5,
        maximum_file_bytes=maximum_file_bytes,
        maximum_total_bytes=maximum_total_bytes,
    )
    configuration = ProjectConfigurationStore(
        root, maximum_bytes=maximum_file_bytes
    ).read()
    inputs.pin(
        ProjectConfigurationStore.manifest_path(root),
        boundary=root,
        label=PROJECT_FILENAME,
        expected_content=configuration.content,
    )

    def read(relative: str, reference: BlobRef, parser, *, canonical: bool = False):
        if (
            type(reference) is not BlobRef
            or reference.media_type != "application/json"
            or not 0 < reference.size <= maximum_file_bytes
        ):
            raise ValueError("retained.cargo.authored-review-reference-invalid")
        content = inputs.pin(
            root / relative,
            boundary=root,
            label=relative,
            expected_identity=reference.identity,
        )
        if len(content) != reference.size:
            raise ValueError("retained.cargo.authored-review-size-mismatch")
        try:
            document = json.loads(content, object_pairs_hook=_unique_object)
            if canonical and canonical_json_bytes(document) != content:
                raise ValueError("noncanonical")
            return parser(document)
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError(
                "retained.cargo.authored-review-document-invalid"
            ) from None

    binding = read(
        binding_path, reviewed_binding, AuthoredRetainedCargoBinding.from_dict
    )
    if binding.importer_project_id != configuration.definition.project_id:
        raise ValueError("retained.cargo.importer-project-mismatch")
    plan = read(
        plan_path,
        binding.workspace_plan,
        RetainedCargoWorkspacePlanV2.from_dict,
        canonical=True,
    )
    policy = read(
        gate_policy_path, binding.gate_policy, RetainedLibraryGatePolicyV2.from_dict
    )
    inventory = read(
        test_inventory_path,
        binding.test_inventory,
        RetainedCargoTestInventoryV2.from_dict,
    )
    binding.require_declarations(plan, policy, inventory)
    bound_cargo_packages(plan.common, binding)
    output = str(
        PurePosixPath(plan.common.workspace_root) / plan.graph.common.output_directory
    )
    canonical_relative_posix_paths(
        (*[path for _, path in binding.destinations], output),
        label="disjoint authored Cargo packages and output",
    )
    result = AuthoredRetainedCargoReviewedFiles(
        LoadedProject(root, configuration.definition),
        binding,
        plan,
        policy,
        inventory,
        paths,
        inputs,
    )
    result.require_unchanged()
    return result


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoFileSnapshot:
    reviewed: AuthoredRetainedCargoReviewedFiles
    manifest_state: str
    package_state: str
    absent_paths: tuple[str, ...]
    _inputs: PinnedInputClosure = field(repr=False, compare=False)

    @property
    def identity(self) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": "literate-ai/authored-retained-cargo-file-snapshot@1",
                "reviewed": self.reviewed.identity.uri,
                "manifest_state": self.manifest_state,
                "package_state": self.package_state,
                "present_files": self._inputs.identity,
                "absent_paths": list(self.absent_paths),
            }
        )

    def require_authored_unchanged(self) -> None:
        self.reviewed.require_unchanged()
        self._inputs.require_unchanged()
        destinations = {path for _, path in self.reviewed.binding.destinations}
        for path in self.absent_paths:
            if path not in destinations:
                _require_absent(self.reviewed.project.root, path)
        self._inputs.require_unchanged()

    def require_unchanged(self) -> None:
        self.require_authored_unchanged()
        destinations = {path for _, path in self.reviewed.binding.destinations}
        for path in self.absent_paths:
            if path in destinations:
                _require_absent(self.reviewed.project.root, path)
        self.reviewed.require_unchanged()
        self._inputs.require_unchanged()


def read_authored_retained_cargo_files(
    reviewed: AuthoredRetainedCargoReviewedFiles,
    *,
    manifest_state: str,
    package_state: str = "present",
    maximum_file_bytes: int = 16 * 1024**2,
    maximum_total_bytes: int = 64 * 1024**2,
) -> AuthoredRetainedCargoFileSnapshot:
    """Reopen exact before/after workspace manifests under byte custody."""
    if type(reviewed) is not AuthoredRetainedCargoReviewedFiles:
        raise ValueError("retained.cargo.authored-reviewed-files-required")
    if manifest_state not in {"before", "after"}:
        raise ValueError("retained.cargo.manifest-state-invalid")
    if package_state not in {"present", "absent", "provision"} or (
        package_state != "present" and manifest_state != "after"
    ):
        raise ValueError("retained.cargo.package-state-invalid")
    if (
        type(maximum_file_bytes) is not int
        or type(maximum_total_bytes) is not int
        or not 0 < maximum_file_bytes <= 256 * 1024**2
        or not maximum_file_bytes <= maximum_total_bytes <= 1024**3
    ):
        raise ValueError("retained.cargo.authored-manifest-limits-invalid")
    reviewed.require_unchanged()
    plan = reviewed.plan.common
    root = reviewed.project.root
    manifests = tuple(
        (str(PurePosixPath(plan.workspace_root) / item.path), item)
        for item in plan.manifests
    )
    canonical_relative_posix_paths(
        (*reviewed.document_paths, *(path for path, _ in manifests)),
        label="disjoint reviewed authored Cargo inputs",
    )
    destinations = tuple(
        PurePosixPath(path) for _, path in reviewed.binding.destinations
    )
    absent: set[str] = set()
    absent_destinations: set[PurePosixPath] = set()
    if package_state in {"absent", "provision"}:
        for destination in destinations:
            if package_state == "provision":
                try:
                    (root / destination).lstat()
                except FileNotFoundError:
                    pass
                else:
                    require_safe_directory(root / destination)
                    continue
            _require_absent(root, str(destination))
            absent.add(str(destination))
            absent_destinations.add(destination)
    inputs = PinnedInputClosure(
        maximum_files=4096,
        maximum_file_bytes=maximum_file_bytes,
        maximum_total_bytes=maximum_total_bytes,
    )
    for relative, item in manifests:
        if any(
            PurePosixPath(relative).is_relative_to(path) for path in absent_destinations
        ):
            continue
        reference = getattr(item, manifest_state)
        if reference is None:
            _require_absent(root, relative)
            absent.add(relative)
        else:
            if not 0 < reference.size <= maximum_file_bytes:
                raise ValueError("retained.cargo.authored-manifest-size-invalid")
            content = inputs.pin(
                root / relative,
                boundary=root,
                label=relative,
                expected_identity=reference.identity,
            )
            if len(content) != reference.size:
                raise ValueError("retained.cargo.authored-manifest-size-mismatch")
    result = AuthoredRetainedCargoFileSnapshot(
        reviewed, manifest_state, package_state, tuple(sorted(absent)), inputs
    )
    result.require_unchanged()
    return result


@dataclass(slots=True)
class _WrapperLifetime:
    active: bool = True


@dataclass(init=False, eq=False, frozen=True)
class AuthoredRetainedCargoWrapperContext:
    """Live wrapper context minted only while holding the project mutation lock."""

    def __init__(
        self, *, _key, reviewed, revision, conversion, documents, bindings, lifetime
    ):
        if _key is not _CREATION_KEY:
            raise TypeError("retained.cargo.authored-live-wrapper-context-required")
        for name, value in (
            ("reviewed", reviewed),
            ("revision", revision),
            ("conversion", conversion),
            ("bindings", bindings),
            ("_lifetime", lifetime),
            ("implementation", _implementation_root(reviewed.project, documents)),
            ("workspace", reviewed.project.root / reviewed.plan.common.workspace_root),
        ):
            object.__setattr__(self, name, value)
        if not self.workspace.is_relative_to(self.implementation):
            raise ValueError("retained.cargo.authored-workspace-outside-wrapper")
        object.__setattr__(
            self, "_implementation_node", directory_node(self.implementation)
        )
        object.__setattr__(self, "_workspace_node", directory_node(self.workspace))
        object.__setattr__(
            self,
            "_inputs",
            PinnedInputClosure(
                maximum_files=7,
                maximum_file_bytes=16 * 1024**2,
                maximum_total_bytes=112 * 1024**2,
            ),
        )
        root = reviewed.project.root
        self._inputs.pin(
            ProjectConfigurationStore.manifest_path(root),
            boundary=root,
            label=PROJECT_FILENAME,
        )
        fw_ctx = reviewed.project.context
        for name, relative in _DOCUMENTS:
            content = self._inputs.pin(
                fw_ctx.framework_path(relative), boundary=root, label=relative
            )
            if content not in {
                documents[name]["bytes"],
                documents[name]["bytes"] + b"\n",
            }:
                raise ValueError("retained.cargo.authored-wrapper-documents-changed")
        self._inputs.pin(
            fw_ctx.framework_path("litai.harness.mk"),
            boundary=root,
            label="retained harness wrapper",
            expected_content=documents["wrapper"]["bytes"],
        )
        conversion_bytes = self._inputs.pin(
            fw_ctx.framework_path(CONVERSION_AUTHORITY_FILE),
            boundary=root,
            label="retained conversion authority",
        )
        if canonical_json_bytes(json.loads(conversion_bytes)) != canonical_json_bytes(
            conversion.to_dict()
        ):
            raise ValueError("retained.cargo.authored-wrapper-conversion-changed")
        object.__setattr__(
            self,
            "_closures",
            tuple(
                catalog.locked_input_closure(
                    lock,
                    lock_path=ComponentLockStore(catalog.root).path,
                    lock_boundary=ComponentLockStore(catalog.root).storage_root,
                )
                for lock, catalog in bindings
            ),
        )
        source_authority, _ = _retained_project_authority_observation(
            reviewed.project,
            revision,
            documents=documents,
            implementation=self.implementation,
        )
        object.__setattr__(self, "source_authority", source_authority)

    def __copy__(self):
        raise TypeError("retained.cargo.authored-wrapper-context-not-copyable")

    def __deepcopy__(self, memo):
        raise TypeError("retained.cargo.authored-wrapper-context-not-copyable")

    def __reduce_ex__(self, protocol):
        raise TypeError("retained.cargo.authored-wrapper-context-not-serializable")

    def __getstate__(self):
        raise TypeError("retained.cargo.authored-wrapper-context-not-serializable")

    def _canonical_identity(self) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": "literate-ai/authored-retained-cargo-wrapper-context@1",
                "reviewed": self.reviewed.identity.uri,
                "revision": self.revision.uri,
                "conversion": self.conversion.identity.uri,
                "source_authority": self.source_authority.uri,
                "implementation": self.implementation.relative_to(
                    self.reviewed.project.root
                ).as_posix(),
                "locks": [lock.identity.uri for lock, _ in self.bindings],
            }
        )

    @property
    def identity(self) -> ContentIdentity:
        self.require_unchanged()
        return self._canonical_identity()

    def require_unchanged(self) -> None:
        if not self._lifetime.active:
            raise ValueError("retained.cargo.authored-wrapper-operation-ended")
        reviewed = self.reviewed
        reviewed.require_unchanged()
        self._inputs.require_unchanged()
        if (
            directory_node(self.implementation) != self._implementation_node
            or directory_node(self.workspace) != self._workspace_node
            or ProjectConfigurationStore(reviewed.project.root).read().definition
            != reviewed.project.definition
            or FilesystemConversionAuthorityStore(reviewed.project.root).load_optional()
            != self.conversion
            or validated_project_authority_identity(
                reviewed.project.root, synchronize_source_intelligence=False
            )
            != self.revision
        ):
            raise ValueError("retained.cargo.authored-wrapper-authority-changed")
        for (lock, catalog), closure in zip(self.bindings, self._closures, strict=True):
            catalog.require_unchanged()
            ComponentLockStore(catalog.root).require_current(lock)
            closure.require_unchanged()
        documents = _load_retained_documents(reviewed.project)
        _require_qualified_parity(documents)
        current, _ = _retained_project_authority_observation(
            reviewed.project,
            self.revision,
            documents=documents,
            implementation=self.implementation,
        )
        if current != self.source_authority:
            raise ValueError("retained.cargo.authored-wrapper-source-changed")
        self._inputs.require_unchanged()
        reviewed.require_unchanged()
        if (
            directory_node(self.implementation) != self._implementation_node
            or directory_node(self.workspace) != self._workspace_node
            or current_project_component_lock_identities(reviewed.project)
            != tuple(lock.identity for lock, _ in self.bindings)
        ):
            raise ValueError(
                "retained.cargo.authored-wrapper-ancestry-or-lock-set-changed"
            )


@contextmanager
def authored_retained_cargo_wrapper_context(
    reviewed: AuthoredRetainedCargoReviewedFiles,
):
    """Join current consumer wrapper authorities under the lifecycle lock."""
    if type(reviewed) is not AuthoredRetainedCargoReviewedFiles:
        raise TypeError("retained.cargo.authored-reviewed-files-required")
    project = reviewed.project
    with project_lifecycle_lock(project.root, operation="retained-cargo.authored"):
        reviewed.require_unchanged()
        if (
            ProjectConfigurationStore(project.root).read().definition
            != project.definition
        ):
            raise ValueError("retained.cargo.authored-wrapper-project-changed")
        revision = validated_project_authority_identity(
            project.root, synchronize_source_intelligence=False
        )
        conversion = FilesystemConversionAuthorityStore(project.root).load_optional()
        if (
            conversion is None
            or conversion.project_id != project.definition.project_id
            or conversion.release_authority != "original-source"
        ):
            raise ValueError("retained.cargo.authored-original-authority-required")
        documents = _load_retained_documents(project)
        _require_qualified_parity(documents)
        bindings = current_project_component_lock_bindings(project)
        wrapper = project.context.framework_path("components/legacy-project-wrapper")
        selected = tuple((lock, c) for lock, c in bindings if c.root == wrapper)
        if len(selected) != 1:
            raise ValueError("retained.cargo.authored-current-wrapper-lock-required")
        lock, catalog = selected[0]
        root_revision = next(
            node.revision
            for node in lock.nodes
            if node.revision.identity == lock.root_revision
        )
        if (
            catalog.project is None
            or catalog.project.root != project.root
            or catalog.root_authoring != root_revision.definition
        ):
            raise ValueError("retained.cargo.authored-wrapper-owner-mismatch")
        lifetime = _WrapperLifetime()
        context = AuthoredRetainedCargoWrapperContext(
            _key=_CREATION_KEY,
            reviewed=reviewed,
            revision=revision,
            conversion=conversion,
            documents=documents,
            bindings=bindings,
            lifetime=lifetime,
        )
        try:
            context.require_unchanged()
            yield context
            context.require_unchanged()
        finally:
            lifetime.active = False


def _ignored(context, paths) -> None:
    executable = shutil.which("git")
    if executable is None:
        raise ValueError("retained.cargo.authored-scratch-git-required")
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    root = context.reviewed.project.root

    def run(arguments, content=None):
        return run_bounded_process(
            (executable, "-c", "core.excludesFile=" + os.devnull, *arguments),
            cwd=root,
            environment=environment,
            timeout_seconds=30,
            stdout_limit_bytes=65536,
            stderr_limit_bytes=4096,
            input_bytes=content,
            error_prefix="retained.cargo.authored-scratch-git",
        )

    repository = run(("rev-parse", "--show-toplevel"))
    reported = Path(os.fsdecode(repository.stdout).rstrip("\r\n"))
    if (
        repository.returncode
        or reported != root
        or directory_node(reported) != directory_node(root)
    ):
        raise ValueError("retained.cargo.authored-scratch-project-git-required")
    names = tuple(path.relative_to(root).as_posix() + "/" for path in paths)
    content = b"".join(os.fsencode(name) + b"\0" for name in names)
    result = run(("check-ignore", "--no-index", "-z", "--stdin"), content)
    if result.returncode or result.stdout != content:
        raise ValueError("retained.cargo.authored-scratch-ignore-required")


def _require_scratch_absent(path: Path, *, maximum_entries: int) -> None:
    require_safe_directory(path.parent)
    alias = unicodedata.normalize("NFC", path.name.casefold())
    for index, entry in enumerate(path.parent.iterdir()):
        if index >= maximum_entries:
            raise ValueError("retained.cargo.authored-scratch-parent-limit")
        if unicodedata.normalize("NFC", entry.name.casefold()) == alias:
            raise ValueError("retained.cargo.authored-scratch-existing-root")
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise ValueError("retained.cargo.authored-scratch-existing-root")


@dataclass(slots=True)
class _ScratchLifetime:
    active: bool = True


@dataclass(init=False, frozen=True, eq=False)
class AuthoredRetainedCargoScratchScope:
    """Live scratch reservations and complete workspace source custody."""

    def __init__(self, *, key, context, reservations, nodes, source, lifetime):
        if key is not _CREATION_KEY:
            raise TypeError("retained.cargo.authored-live-scratch-required")
        for name, value in (
            ("context", context),
            ("_reservations", reservations),
            ("_nodes", nodes),
            ("source", source),
            ("_lifetime", lifetime),
        ):
            object.__setattr__(self, name, value)

    def __copy__(self):
        raise TypeError("retained.cargo.authored-scratch-not-copyable")

    def __deepcopy__(self, memo):
        raise TypeError("retained.cargo.authored-scratch-not-copyable")

    def __reduce_ex__(self, protocol):
        raise TypeError("retained.cargo.authored-scratch-not-serializable")

    def __getstate__(self):
        raise TypeError("retained.cargo.authored-scratch-not-serializable")

    @property
    def workspace_exclusions(self) -> tuple[str, ...]:
        self.require_unchanged()
        return tuple(root.path for root in self.context.reviewed.plan.scratch_roots)

    def require_unchanged(self) -> None:
        if not self._lifetime.active:
            raise ValueError("retained.cargo.authored-scratch-operation-ended")
        self.context.require_unchanged()
        self._reservations.verify_all()
        if any(directory_node(path) != node for path, node in self._nodes):
            raise ValueError("retained.cargo.authored-scratch-root-changed")
        _ignored(self.context, tuple(path for path, _ in self._nodes))
        self.source.require_unchanged()
        if any(directory_node(path) != node for path, node in self._nodes):
            raise ValueError("retained.cargo.authored-scratch-root-changed")
        self._reservations.verify_all()


@contextmanager
def reserve_authored_retained_cargo_scratch(
    context: AuthoredRetainedCargoWrapperContext,
    *,
    maximum_metadata_bytes: int = 1024 * 1024 * 1024,
):
    """Reserve absent, Git-ignored scratch roots inside the live wrapper."""
    if type(context) is not AuthoredRetainedCargoWrapperContext:
        raise TypeError("retained.cargo.authored-live-wrapper-required")
    context.require_unchanged()
    reviewed = context.reviewed
    declarations = reviewed.plan.scratch_roots
    if not declarations:
        raise ValueError("retained.cargo.authored-scratch-declaration-required")
    roots = tuple(context.workspace / item.path for item in declarations)
    budget = next(
        item.budget
        for item in reviewed.plan.input_custody.owners
        if item.scope == "workspace"
    )
    for path in roots:
        _require_scratch_absent(
            path, maximum_entries=budget.maximum_entries + len(roots)
        )
    _ignored(context, roots)
    before = capture_retained_cargo_tree_v2(
        context.workspace,
        budget=budget,
        maximum_metadata_bytes=maximum_metadata_bytes,
    )
    context.require_unchanged()
    root = reviewed.project.root
    anchor = directory_node(root)
    targets = tuple(
        WriteReservationTarget(
            root
            / ".litai-locks"
            / (
                "authored-cargo-scratch-"
                + hashlib.sha256(
                    path.relative_to(root).as_posix().casefold().encode()
                ).hexdigest()[:32]
                + ".lock"
            ),
            root,
            anchor,
        )
        for path in roots
    )
    stage_parent = (
        root
        / ".litai-locks"
        / ("authored-cargo-scratch-stage-" + secrets.token_hex(12))
    )
    targets += (WriteReservationTarget(stage_parent / "owner.lock", root, anchor),)
    nodes = []
    lifetime = _ScratchLifetime()
    with acquire_write_reservations(targets) as reservations:
        try:
            before.require_unchanged()
            context.require_unchanged()
            if not reservations.owns_directory(stage_parent):
                raise ValueError(
                    "retained.cargo.authored-scratch-private-parent-required"
                )
            private_parent_node = directory_node(stage_parent)
            for index, path in enumerate(roots):
                reservations.verify_all()
                _require_scratch_absent(
                    path, maximum_entries=budget.maximum_entries + len(roots)
                )
                stage = stage_parent / ("s" + str(index))
                stage.mkdir(mode=0o700)
                stage_node = directory_node(stage)
                if any(stage.iterdir()):
                    raise ValueError("retained.cargo.authored-scratch-stage-not-empty")
                publish_directory_between_owned_parents_exclusive(
                    stage,
                    path,
                    expected_source=stage_node,
                    expected_source_parent=private_parent_node,
                    expected_destination_parent=directory_node(path.parent),
                )
                if directory_node(path) != stage_node or any(path.iterdir()):
                    raise ValueError(
                        "retained.cargo.authored-scratch-publication-changed"
                    )
                nodes.append((path, stage_node))
            source = capture_retained_cargo_tree_v2(
                context.workspace,
                budget=budget,
                exclusions=tuple(item.path for item in declarations),
                maximum_metadata_bytes=maximum_metadata_bytes,
            )
            if any(
                getattr(before, name) != getattr(source, name)
                for name in ("directories", "files", "aliases", "_physical")
            ):
                raise ValueError("retained.cargo.authored-scratch-source-changed")
            scope = AuthoredRetainedCargoScratchScope(
                key=_CREATION_KEY,
                context=context,
                reservations=reservations,
                nodes=tuple(nodes),
                source=source,
                lifetime=lifetime,
            )
            scope.require_unchanged()
            yield scope
            scope.require_unchanged()
        finally:
            lifetime.active = False
            reservations.transfer_committed_directories((stage_parent,))


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoCapture:
    """Verified authored qualification archive reopen + selected run blobs."""

    receiving: CurrentAuthoredQualificationReceivingPlan
    reopened: ReopenedAuthoredQualification
    selected_run: AuthoredQualificationRun
    exports: RetainedLibraryExportSet
    blobs: tuple[tuple[BlobRef, bytes], ...]


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoCurrentInputs:
    """Live consumer review plus independently selected provider coordinates."""

    reviewed: AuthoredRetainedCargoReviewedFiles
    reviewed_binding_identity: ContentIdentity
    configured_store_id: str
    provider_root: Path
    provider_selection: GenerationPreparationRequest
    provider_id: str
    provider_profile: str
    pipeline_model: str | None = None
    consumer_cargo: CargoToolchain | None = None
    consumer_rustc: RustToolchain | None = None

    def __post_init__(self) -> None:
        if (
            type(self.reviewed) is not AuthoredRetainedCargoReviewedFiles
            or not isinstance(self.reviewed_binding_identity, ContentIdentity)
            or not isinstance(self.provider_selection, GenerationPreparationRequest)
        ):
            raise TypeError("retained.cargo.authored-current-inputs-required")
        if (
            not isinstance(self.configured_store_id, str)
            or re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", self.configured_store_id
            )
            is None
        ):
            raise ValueError("retained.cargo.authored-store-id-invalid")
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("retained.cargo.authored-provider-id-invalid")
        separate = self.consumer_cargo is not None or self.consumer_rustc is not None
        if separate and (
            type(self.consumer_cargo) is not CargoToolchain
            or type(self.consumer_rustc) is not RustToolchain
        ):
            raise TypeError("retained.cargo.authored-consumer-tool-pair-required")

    def require_unchanged(self) -> None:
        self.reviewed.require_unchanged()
        if self.consumer_cargo is not None:
            self.consumer_cargo.require_unchanged()
            self.consumer_rustc.require_unchanged()
        self.reviewed.require_unchanged()

    def preflight(self, *, max_plan_bytes: int) -> RetainedCargoWorkspacePlanV2:
        self.require_unchanged()
        binding = self.reviewed.binding
        if (
            type(max_plan_bytes) is not int
            or max_plan_bytes < 1
            or binding.workspace_plan.size > max_plan_bytes
        ):
            raise ValueError("retained.cargo.authored-plan-limit-invalid")
        if (
            binding.identity != self.reviewed_binding_identity
            or binding.importer_project_id
            != self.reviewed.project.definition.project_id
            or binding.source_store_id != self.configured_store_id
        ):
            raise ValueError("retained.cargo.importer-authority-mismatch")
        binding.require_declarations(
            self.reviewed.plan, self.reviewed.policy, self.reviewed.inventory
        )
        if self.reviewed.plan.common.gates != self.reviewed.policy.commands:
            raise ValueError("retained.cargo.gate-authority-mismatch")
        self.require_unchanged()
        return self.reviewed.plan


def verify_authored_retained_cargo_archive(
    *,
    read_current: Callable[[], AuthoredRetainedCargoCurrentInputs],
    read_archive: Callable[[str, BlobRef, int], bytes],
    max_plan_bytes: int,
    max_archive_bytes: int,
    max_records: int,
    max_package_bytes: int,
) -> tuple[RetainedCargoWorkspacePlanV2, AuthoredRetainedCargoCapture]:
    """Model-free current-authority authored archive verification.

    Independently reopens current authored provider authority, private all-node
    oracles, expected Standard recipes and native Cargo command contracts without
    probing or running any coding CLI, verifies every clean run in the archive,
    binds the selected run's exports and manifests to the reviewed consumer plan,
    and re-checks all current inputs before returning.
    """
    if any(
        type(n) is not int or n <= 0
        for n in (max_plan_bytes, max_archive_bytes, max_records, max_package_bytes)
    ):
        raise ValueError("retained.cargo.import-limit-invalid")
    if not callable(read_current) or not callable(read_archive):
        raise TypeError(
            "retained import requires explicit authority and transport readers"
        )
    current = read_current()
    if type(current) is not AuthoredRetainedCargoCurrentInputs:
        raise TypeError("retained.cargo.authored-current-inputs-required")
    plan = current.preflight(max_plan_bytes=max_plan_bytes)
    binding = current.reviewed.binding
    reference = binding.provider_reference
    if reference.archive.size > max_archive_bytes:
        raise ValueError("retained.cargo.archive-limit-exceeded")
    content = read_archive(
        current.configured_store_id, reference.archive, max_archive_bytes
    )
    reader = reopen_qualification_archive(
        content,
        reference.archive,
        max_bytes=max_archive_bytes,
        max_records=max_records,
    )
    receiving = open_authored_qualification_receiving_plan(
        current.provider_root,
        current.provider_selection,
        provider_id=current.provider_id,
        reference=reference,
        reader=reader,
        profile_path=current.provider_profile,
        pipeline_model=current.pipeline_model,
    )
    with open_current_authored_qualification_projection(receiving) as projection:
        lock = receiving.oracles.authority.locked.authority.lock
        targets = tuple(
            target
            for target in projection.toolchain.cargo_targets
            if target.component_revision == lock.root_revision
        )
        if len(targets) != 1 or not targets[0].library:
            raise ValueError("retained.cargo.authored-cargo-library-required")
        target = targets[0]
        cargo_identity = (
            ContentIdentity.parse_uri(current.consumer_cargo.identity)
            if current.consumer_cargo is not None
            else target.build_system_toolchain_identity
        )
        rustc_identity = (
            ContentIdentity.parse_uri(current.consumer_rustc.identity)
            if current.consumer_rustc is not None
            else target.language_compiler_identity
        )
        if (
            plan.common.cargo_identity != cargo_identity
            or plan.common.rustc_identity != rustc_identity
            or not {cargo_identity, rustc_identity}
            <= set(current.reviewed.policy.toolchains)
        ):
            raise ValueError("retained.cargo.tool-authority-mismatch")
        reopened = reopen_projected_authored_qualification(
            projection,
            reader,
            reference.products_identity,
            max_package_bytes=max_package_bytes,
        )
        if (
            reopened.membership.result.identity != reference.qualification_identity
            or reopened.membership.products.identity != reference.products_identity
            or reopened.membership.result.plan != receiving.plan
            or reopened.membership.products.origin != receiving.plan.origin
        ):
            raise ValueError("retained.cargo.authored-reference-mismatch")
        runs_by_id = {
            run.request.run_identity: run for run in reopened.membership.result.runs
        }
        exports_by_id = dict(reopened.membership.exports)
        if (
            binding.selected_run_identity not in runs_by_id
            or binding.selected_run_identity not in exports_by_id
        ):
            raise ValueError("retained.cargo.authored-selected-run-missing")
        selected_run = runs_by_id[binding.selected_run_identity]
        selected_exports = exports_by_id[binding.selected_run_identity]
        if selected_exports != binding.exports:
            raise ValueError("retained.cargo.package-capture-mismatch")
        roots = set(binding.exports.link_plan.resolved_root_artifact_identities)
        if any(
            product.artifact_export.component_revision != lock.root_revision
            for product in binding.exports.libraries
            if product.artifact_export.identity in roots
        ):
            raise ValueError("retained.cargo.provider-revision-mismatch")
        blobs = capture_qualification_product_blobs(
            selected_exports,
            _acceptances(selected_run, selected_exports, lock.target_profile_identity),
            target_profile_identity=lock.target_profile_identity,
            read_blob=lambda ref: reader.read_bytes(
                ContentIdentity.parse_uri(ref.identity)
            ),
            max_bytes=max_package_bytes,
        )
        capture = AuthoredRetainedCargoCapture(
            receiving=receiving,
            reopened=reopened,
            selected_run=selected_run,
            exports=selected_exports,
            blobs=blobs,
        )
        _verify_retained_cargo_package_values(
            plan.common,
            binding,
            capture,
            max_package_bytes=max_package_bytes,
            max_entries=max_records,
        )
        projection.require_unchanged()
    receiving.require_unchanged()
    current.require_unchanged()
    latest = read_current()
    if type(latest) is not AuthoredRetainedCargoCurrentInputs:
        raise TypeError("retained.cargo.authored-current-inputs-required")
    latest.preflight(max_plan_bytes=max_plan_bytes)
    if latest != current:
        raise ValueError("retained.cargo.current-inputs-changed")
    current.require_unchanged()
    receiving.require_unchanged()
    return plan, capture


@dataclass(init=False, frozen=True, eq=False)
class AuthoredRetainedCargoMaterialization:
    """Live original-source, reviewed-input, provider-custody, and package owner."""

    plan: RetainedCargoWorkspacePlanV2
    capture: AuthoredRetainedCargoCapture
    packages: tuple[RetainedPackageTree, ...]
    files: AuthoredRetainedCargoFileSnapshot = field(repr=False)
    scratch: AuthoredRetainedCargoScratchScope = field(repr=False)
    current: AuthoredRetainedCargoCurrentInputs = field(repr=False)
    _read_current: Callable = field(repr=False)

    def __init__(
        self, *, key, files, scratch, current, read_current, capture, packages
    ):
        if key is not _CREATION_KEY:
            raise TypeError("retained.materialize.authored-live-transaction-required")
        for name, value in (
            ("plan", files.reviewed.plan),
            ("capture", capture),
            ("packages", packages),
            ("files", files),
            ("scratch", scratch),
            ("current", current),
            ("_read_current", read_current),
        ):
            object.__setattr__(self, name, value)

    def __copy__(self):
        raise TypeError("retained.materialize.authored-not-copyable")

    def __deepcopy__(self, memo):
        raise TypeError("retained.materialize.authored-not-copyable")

    def __reduce_ex__(self, protocol):
        raise TypeError("retained.materialize.authored-not-serializable")

    def require_unchanged(self) -> None:
        self.scratch.require_unchanged()
        self.files.require_authored_unchanged()
        self.current.require_unchanged()
        self.capture.receiving.require_unchanged()
        for package in self.packages:
            package.require_unchanged()
        latest = self._read_current()
        if (
            type(latest) is not AuthoredRetainedCargoCurrentInputs
            or latest != self.current
        ):
            raise ValueError("retained.materialize.authored-current-inputs-changed")
        latest.require_unchanged()
        self.files.require_authored_unchanged()


def materialize_authored_retained_cargo_archive(
    files: AuthoredRetainedCargoFileSnapshot,
    *,
    scratch: AuthoredRetainedCargoScratchScope,
    read_current: Callable[[], AuthoredRetainedCargoCurrentInputs],
    read_archive: Callable[[str, BlobRef, int], bytes],
    max_plan_bytes: int,
    max_archive_bytes: int,
    max_records: int,
    max_package_bytes: int,
) -> AuthoredRetainedCargoMaterialization:
    """Verify the authored archive, then exclusively publish exact native exports."""
    if (
        type(files) is not AuthoredRetainedCargoFileSnapshot
        or files.manifest_state != "after"
        or files.package_state not in {"absent", "provision"}
        or type(scratch) is not AuthoredRetainedCargoScratchScope
        or scratch.context.reviewed is not files.reviewed
    ):
        raise ValueError("retained.materialize.authored-current-scratch-files-required")
    if not callable(read_current) or not callable(read_archive):
        raise TypeError("retained.materialize.authored-readers-required")
    files.require_unchanged()
    scratch.require_unchanged()
    observed = []

    def current():
        value = read_current()
        if type(value) is not AuthoredRetainedCargoCurrentInputs:
            raise TypeError("retained.cargo.authored-current-inputs-required")
        if value.reviewed.identity != files.reviewed.identity:
            raise ValueError("retained.materialize.authored-review-mismatch")
        observed[:] = [value]
        return value

    plan, capture = verify_authored_retained_cargo_archive(
        read_current=current,
        read_archive=read_archive,
        max_plan_bytes=max_plan_bytes,
        max_archive_bytes=max_archive_bytes,
        max_records=max_records,
        max_package_bytes=max_package_bytes,
    )
    if plan != files.reviewed.plan:
        raise ValueError("retained.materialize.authored-plan-changed")
    baseline = observed[-1]
    root = files.reviewed.project.root
    parents = {
        scratch.context.workspace / declaration.path
        for declaration in plan.scratch_roots
        if declaration.kind == "member-packages"
    }
    destinations = dict(files.reviewed.binding.destinations)
    blobs = dict(capture.blobs)
    packages = []
    remaining_bytes, remaining_entries = max_package_bytes, max_records
    for manifest in files.reviewed.binding.exports.graph.manifests:
        for export in manifest.exports:
            destination = root / destinations[export.identity]
            if destination.parent not in parents:
                raise ValueError("retained.materialize.authored-owned-parent-required")
            content = read_directory_export(
                blobs[export.blob],
                export.blob,
                max_bytes=remaining_bytes,
                max_entries=remaining_entries,
            )
            remaining_bytes -= sum(len(item.content) for item in content)
            remaining_entries -= len(content)
            packages.append((destination, content))
    packages.sort(key=lambda item: str(item[0]))
    staged, published = [], []

    def guard():
        scratch.require_unchanged()
        files.require_authored_unchanged()
        baseline.require_unchanged()
        capture.receiving.require_unchanged()
        latest = current()
        if latest != baseline:
            raise ValueError("retained.materialize.authored-current-inputs-changed")
        latest.require_unchanged()

    try:
        for destination, content in packages:
            guard()
            if destination.exists() or destination.is_symlink():
                raise ValueError("retained.materialize.authored-destination-present")
            require_safe_directory(destination.parent)
            stage = Path(tempfile.mkdtemp(prefix=".rp-", dir=destination.parent))
            staged.append((destination, write_staged_package(stage, content)))
        files.require_unchanged()
        guard()
        for destination, tree in staged:
            guard()
            tree.require_unchanged()
            publish_directory_exclusive(
                tree.root,
                destination,
                expected_source=directory_node(tree.root),
                expected_parent=directory_node(destination.parent),
            )
            published.append((destination, tree))
            tree.relocated(destination).require_unchanged()
            guard()
        result = AuthoredRetainedCargoMaterialization(
            key=_CREATION_KEY,
            files=files,
            scratch=scratch,
            current=baseline,
            read_current=read_current,
            capture=capture,
            packages=tuple(tree.relocated(path) for path, tree in published),
        )
        result.require_unchanged()
        return result
    except BaseException:
        for destination, tree in reversed(published):
            try:
                scratch.require_unchanged()
                tree.relocated(destination).require_unchanged()
                publish_directory_exclusive(
                    destination,
                    tree.root,
                    expected_source=directory_node(destination),
                    expected_parent=directory_node(destination.parent),
                )
            except (OSError, ValueError, RuntimeError):
                pass
        raise


def _environment_identity(environment) -> ContentIdentity:
    if not isinstance(environment, Mapping) or any(
        not isinstance(name, str)
        or not isinstance(value, str)
        or not name
        or "=" in name
        or "\x00" in name + value
        for name, value in environment.items()
    ):
        raise ValueError("retained.cargo.authored-input-environment-invalid")
    return canonical_identity(dict(environment))


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoInputScope:
    policy: RetainedLibraryGatePolicyV2
    environment_identity: ContentIdentity
    owners: RetainedCargoInputOwnersV2
    roots: tuple[tuple[str, Path], ...]
    _scratch: AuthoredRetainedCargoScratchScope = field(repr=False, compare=False)

    def _canonical_identity(
        self, *, scratch_context_identity: ContentIdentity
    ) -> ContentIdentity:
        return canonical_identity(
            {
                "schema": "literate-ai/authored-retained-cargo-input-scope@1",
                "policy": self.policy.identity.uri,
                "environment": self.environment_identity.uri,
                "owners": self.owners.identity.uri,
                "roots": [
                    {"scope": scope, "path": str(root)} for scope, root in self.roots
                ],
                "scratch_context": scratch_context_identity.uri,
            }
        )

    @property
    def identity(self) -> ContentIdentity:
        return self._canonical_identity(
            scratch_context_identity=self._scratch.context.identity
        )

    def require_unchanged(
        self, *, environment: Mapping[str, str], _check_scratch: bool = True
    ) -> None:
        if _check_scratch:
            self._scratch.require_unchanged()
        if _environment_identity(environment) != self.environment_identity:
            raise ValueError("retained.cargo.authored-input-environment-changed")
        self.owners.require_unchanged()
        if _environment_identity(environment) != self.environment_identity:
            raise ValueError("retained.cargo.authored-input-environment-changed")


@dataclass(init=False, frozen=True, slots=True)
class AuthoredRetainedCargoExecutionInputs:
    materialized: AuthoredRetainedCargoMaterialization
    scope: AuthoredRetainedCargoInputScope
    _states: tuple = field(repr=False)
    _configuration: PinnedInputClosure = field(repr=False)

    def __init__(self, *, key, materialized, scope, states, configuration):
        if key is not _CREATION_KEY:
            raise TypeError("retained.inputs.authored-live-capture-required")
        for name, value in (
            ("materialized", materialized),
            ("scope", scope),
            ("_states", states),
            ("_configuration", configuration),
        ):
            object.__setattr__(self, name, value)

    def current_identity(self, *, environment: Mapping[str, str]) -> ContentIdentity:
        with (
            read_only_project_configuration_parses(isolated=True),
            read_only_component_catalog_observations(isolated=True),
        ):
            self.materialized.require_unchanged()
            self.scope.require_unchanged(environment=environment, _check_scratch=False)
            for path, before in self._states:
                if _state(path) != before:
                    raise ValueError(
                        "retained.inputs.authored-ancestor-configuration-changed"
                    )
            self._configuration.require_unchanged()
            scope_identity = self.scope._canonical_identity(
                scratch_context_identity=self.scope._scratch.context._canonical_identity()
            )
            return canonical_identity(
                {
                    "schema": "literate-ai/authored-retained-cargo-execution-inputs@1",
                    "binding": self.materialized.files.reviewed.binding.identity.uri,
                    "scope": scope_identity.uri,
                    "configuration": self._configuration.identity,
                    "present": [str(path) for path, state in self._states if state[2]],
                    "absent": [
                        str(path) for path, state in self._states if state[2] is None
                    ],
                }
            )

    def require_metadata_paths(
        self, metadata, *, environment: Mapping[str, str]
    ) -> None:
        self.current_identity(environment=environment)
        files = {
            (tree.root / relative).resolve(strict=True)
            for _, tree in self.scope.owners.trees
            for relative, _, _ in tree.files
        }
        for package in self.materialized.packages:
            files.update((package.root / item.path) for item in package.files)
        if not isinstance(metadata, dict) or not isinstance(
            metadata.get("packages"), list
        ):
            raise ValueError("retained.inputs.authored-metadata-invalid")
        for package in metadata["packages"]:
            if not isinstance(package, dict) or not isinstance(
                package.get("targets"), list
            ):
                raise ValueError("retained.inputs.authored-metadata-invalid")
            paths = [package.get("manifest_path")]
            for target in package["targets"]:
                if not isinstance(target, dict):
                    raise ValueError("retained.inputs.authored-metadata-invalid")
                paths.append(target.get("src_path"))
            for value in paths:
                if not isinstance(value, str):
                    raise ValueError("retained.inputs.authored-metadata-invalid")
                path = Path(value)
                if (
                    not path.is_absolute()
                    or ".." in path.parts
                    or path.resolve(strict=True) not in files
                ):
                    raise ValueError("retained.inputs.authored-uncaptured-package-path")
        self.current_identity(environment=environment)


def read_authored_retained_cargo_execution_inputs(
    materialized: AuthoredRetainedCargoMaterialization,
    *,
    environment: Mapping[str, str],
    maximum_metadata_bytes: int = 1024 * 1024 * 1024,
) -> AuthoredRetainedCargoExecutionInputs:
    """Capture workspace, CARGO_HOME, external variables, and ancestor Cargo config."""
    if type(materialized) is not AuthoredRetainedCargoMaterialization:
        raise TypeError("retained.inputs.authored-live-materialization-required")
    materialized.require_unchanged()
    reviewed = materialized.files.reviewed
    workspace = materialized.scratch.context.workspace
    policy = reviewed.policy
    live_environment = environment
    env_copy = dict(environment) if isinstance(environment, Mapping) else environment
    environment_identity = _environment_identity(env_copy)
    exclusions = materialized.scratch.workspace_exclusions
    roots = {"workspace": workspace}
    for scope_name, variable in (
        ("cargo-home", "CARGO_HOME"),
        *(("external:" + name, name) for name in policy.external_input_variables),
    ):
        value = env_copy.get(variable)
        if not value or not Path(value).is_absolute() or ".." in Path(value).parts:
            raise ValueError("retained.cargo.authored-input-explicit-root-required")
        roots[scope_name] = Path(value)
        if any(
            roots[scope_name].is_relative_to(workspace / excluded)
            or (workspace / excluded).is_relative_to(roots[scope_name])
            for excluded in exclusions
        ):
            raise ValueError("retained.cargo.authored-input-scratch-overlap")
    owners = capture_retained_cargo_input_owners_v2(
        tuple(
            RetainedCargoInputRootV2(
                owner.scope,
                roots[owner.scope],
                exclusions if owner.scope == "workspace" else (),
            )
            for owner in policy.input_custody.owners
        ),
        policy=policy.input_custody,
        maximum_metadata_bytes=maximum_metadata_bytes,
    )
    scope = AuthoredRetainedCargoInputScope(
        policy,
        environment_identity,
        owners,
        tuple((scope_name, tree.root) for scope_name, tree in owners.trees),
        materialized.scratch,
    )
    scope.require_unchanged(environment=live_environment)
    budget = policy.input_custody.aggregate
    counts = scope.owners.counts
    remaining = budget.maximum_total_bytes - counts["bytes"]
    entries = budget.maximum_entries - counts["entries"]
    files_budget = budget.maximum_files - counts["files"]
    if min(remaining, entries, files_budget) < 1:
        raise ValueError("retained.inputs.authored-configuration-budget-exhausted")
    closure = PinnedInputClosure(
        maximum_files=min(files_budget, entries),
        maximum_file_bytes=min(budget.maximum_file_bytes, remaining),
        maximum_total_bytes=remaining,
    )
    states = []
    for index, parent in enumerate(workspace.parents):
        directory = parent / ".cargo"
        states.append((directory, _state(directory)))
        for name in ("config", "config.toml"):
            path = directory / name
            before = _state(path)
            states.append((path, before))
            if before[2] is not None:
                closure.pin(path, boundary=directory, label=f"ancestor-{index}/{name}")
        if len(states) > entries:
            raise ValueError("retained.inputs.authored-configuration-entry-limit")
    result = AuthoredRetainedCargoExecutionInputs(
        key=_CREATION_KEY,
        materialized=materialized,
        scope=scope,
        states=tuple(states),
        configuration=closure,
    )
    result.current_identity(environment=live_environment)
    return result


@dataclass(frozen=True, slots=True)
class AuthoredRetainedCargoExecution:
    observations: tuple[RetainedCargoCommandObservation, ...]
    target_outcomes: tuple
    consumer_inputs_identity: ContentIdentity


def _require_distinct_extra_guard(tool, extra_guard) -> None:
    if not (
        type(tool) is LocalComponentToolBinding and extra_guard is tool._authority_guard
    ):
        extra_guard()


def execute_authored_retained_cargo_consumer(
    materialized: AuthoredRetainedCargoMaterialization,
    *,
    cargo: LocalComponentToolBinding,
    rustc: LocalComponentToolBinding,
    gate_tools: Mapping[str, LocalComponentToolBinding],
    environment: Mapping[str, str],
    consumer_inputs: AuthoredRetainedCargoExecutionInputs,
    allow_host_execution: bool,
    read_exclusion_permission=None,
    registry_sources: Mapping[str, str] | None = None,
    offline: bool = True,
    timeout_seconds: float = 900,
    max_output_bytes: int = 4 * 1024 * 1024,
    max_total_output_bytes: int = 64 * 1024 * 1024,
) -> AuthoredRetainedCargoExecution:
    """Execute reviewed gates and typed Cargo target protocols under full custody."""
    if allow_host_execution is not True:
        raise ValueError("retained.execution.authored-authorization-required")
    if (
        type(materialized) is not AuthoredRetainedCargoMaterialization
        or type(consumer_inputs) is not AuthoredRetainedCargoExecutionInputs
        or consumer_inputs.materialized is not materialized
    ):
        raise TypeError("retained.execution.authored-live-inputs-required")
    if (
        type(offline) is not bool
        or type(timeout_seconds) not in (int, float)
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
        or any(
            type(x) is not int or x < 2
            for x in (max_output_bytes, max_total_output_bytes)
        )
    ):
        raise ValueError("retained.execution.authored-bounds-invalid")
    materialized.require_unchanged()
    reviewed = materialized.files.reviewed
    plan, policy = reviewed.plan, reviewed.policy
    plan.require_gate_policy(policy)
    root, workspace = reviewed.project.root, materialized.scratch.context.workspace
    output = workspace / plan.graph.common.output_directory
    if not any(
        x.kind == "cargo-output" and workspace / x.path == output
        for x in plan.scratch_roots
    ):
        raise ValueError("retained.execution.authored-owned-output-required")
    if (
        consumer_inputs.scope.policy != policy
        or consumer_inputs.scope._scratch is not materialized.scratch
    ):
        raise ValueError("retained.execution.authored-input-policy-mismatch")
    base_environment = dict(environment)
    baseline = consumer_inputs.current_identity(environment=base_environment)
    registry = {} if registry_sources is None else dict(registry_sources)
    registry_identity = canonical_identity(registry)

    def measured(tool):
        if (
            not isinstance(tool, LocalComponentToolBinding)
            or tool.authority_identity is None
            or not callable(tool._authority_guard)
        ):
            raise ValueError("retained.execution.authored-measured-tool-required")
        tool.require_unchanged()

    measured(cargo)
    measured(rustc)
    if (
        cargo.toolchain_identity != plan.common.cargo_identity
        or rustc.toolchain_identity != plan.common.rustc_identity
        or rustc.arguments
    ):
        raise ValueError("retained.execution.authored-native-tool-mismatch")
    tools = dict(gate_tools)
    needed = {command.argv[0] for command in plan.common.gates}
    needed.update(
        target.protocol.command.argv[0]
        for target in reviewed.inventory.targets
        if isinstance(target.protocol, RetainedCargoCustomProtocol)
        and target.protocol.command.argv[0] != "{target_executable}"
    )
    if set(tools) != needed:
        raise ValueError("retained.execution.authored-gate-tools-incomplete")
    for tool in tools.values():
        measured(tool)
        if tool.toolchain_identity not in policy.toolchains:
            raise ValueError("retained.execution.authored-gate-tool-unreviewed")
    if offline and any(command.network for command in plan.common.gates):
        raise ValueError("retained.execution.authored-network-gate-refused")
    roots = dict(consumer_inputs.scope.roots)

    def reserved(values, cwd):
        if values.get("CARGO_HOME") != str(roots["cargo-home"]):
            raise ValueError("retained.execution.authored-cargo-home-override")
        for name in policy.external_input_variables:
            if values.get(name) != str(roots["external:" + name]):
                raise ValueError("retained.execution.authored-external-input-override")
        selected = values.get("CARGO_TARGET_DIR", str(output))
        path = Path(selected)
        if (path if path.is_absolute() else cwd / path) != output:
            raise ValueError("retained.execution.authored-output-override")
        if values.get("RUSTC", rustc.executable) != rustc.executable:
            raise ValueError("retained.execution.authored-compiler-override")

    reserved(base_environment, workspace)
    deadline = time.monotonic() + timeout_seconds
    observations: list[RetainedCargoCommandObservation] = []
    remaining = max_total_output_bytes
    exclusion_permissions = tuple(
        target.protocol.permission_identity
        for target in reviewed.inventory.targets
        if isinstance(target.protocol, RetainedCargoExcludedProtocol)
    )

    def permissions():
        if exclusion_permissions and not callable(read_exclusion_permission):
            raise ValueError("retained.execution.authored-exclusion-authority-required")
        for identity in exclusion_permissions:
            if read_exclusion_permission(identity) != identity:
                raise ValueError(
                    "retained.execution.authored-exclusion-authority-changed"
                )

    def guard():
        for tool in (cargo, rustc, *tools.values()):
            tool.require_unchanged()
        if consumer_inputs.current_identity(environment=base_environment) != baseline:
            raise ValueError("retained.execution.authored-consumer-inputs-changed")
        if (
            registry_sources is not None
            and canonical_identity(dict(registry_sources)) != registry_identity
        ):
            raise ValueError("retained.execution.authored-registry-selection-changed")
        permissions()
        if time.monotonic() >= deadline:
            raise ValueError("retained.execution.authored-deadline")

    output_limit = max_output_bytes

    def run(
        command,
        tool,
        *,
        extra_guard=lambda: None,
        timeout_seconds=None,
        max_output_bytes=None,
    ):
        nonlocal remaining
        guard()
        _require_distinct_extra_guard(tool, extra_guard)
        measured(tool)
        cwd = root / command.working_directory
        require_safe_directory(cwd)
        values = {
            **base_environment,
            **dict(tool.environment),
            **{entry.name: entry.value for entry in command.environment},
        }
        reserved(values, cwd)
        require_safe_directory(output)
        values.update(CARGO_TARGET_DIR=str(output), RUSTC=rustc.executable)
        cap = min(output_limit, remaining // 2)
        if max_output_bytes is not None:
            cap = min(cap, max_output_bytes)
        duration = deadline - time.monotonic()
        if timeout_seconds is not None:
            duration = min(duration, timeout_seconds)
        if cap < 1 or duration <= 0:
            raise ValueError("retained.execution.authored-budget-exhausted")
        argv = (*tool.command, *command.argv[1:])
        try:
            result = run_bounded_process(
                argv,
                cwd=cwd,
                environment=values,
                timeout_seconds=duration,
                stdout_limit_bytes=cap,
                stderr_limit_bytes=cap,
                error_prefix="retained.execution.authored",
            )
            observations.append(
                RetainedCargoCommandObservation(
                    command,
                    argv,
                    canonical_identity(values),
                    result,
                    tool.authority_identity,
                )
            )
            remaining -= len(result.stdout) + len(result.stderr)
            if (
                max_output_bytes is not None
                and len(result.stdout) + len(result.stderr) > max_output_bytes
            ):
                raise ValueError("retained.execution.authored-custom-output-exhausted")
        finally:
            guard()
            _require_distinct_extra_guard(tool, extra_guard)
            tool.require_unchanged()
            require_safe_directory(output)
        if result.returncode != 0:
            raise ValueError("retained.execution.authored-command-failed")
        return result

    def metadata():
        result = run(plan.metadata_command(offline=offline), cargo)
        document = json.loads(result.stdout, object_pairs_hook=_unique_object)
        verify_cargo_workspace_patches_v2(
            document,
            workspace_root=workspace,
            plan=plan,
            workspace_manifest=(workspace / "Cargo.toml").read_bytes(),
            lockfile=(workspace / "Cargo.lock").read_bytes(),
            registry_sources=registry,
        )
        consumer_inputs.require_metadata_paths(document, environment=base_environment)
        guard()
        return document

    try:
        guard()
        before = metadata()
        for command in plan.common.gates:
            run(command, tools[command.argv[0]])
        outcomes = observe_retained_cargo_tests_v2(
            materialized,
            before,
            cargo,
            rustc=rustc,
            environment=base_environment,
            offline=offline,
            run=run,
            observation_identity=lambda: observations[-1].identity,
            source_guard=guard,
            gate_tools=tools,
            read_exclusion_permission=read_exclusion_permission,
            registry_sources=registry,
        )
        metadata()
        guard()
    except Exception as error:
        raise RetainedCargoExecutionError(
            "retained.execution.authored-failed", observations
        ) from error
    return AuthoredRetainedCargoExecution(tuple(observations), outcomes, baseline)


@dataclass(init=False, frozen=True, slots=True)
class AuthoredRetainedCargoRetirementAuthority:
    materialized: AuthoredRetainedCargoMaterialization
    retirement: RetainedCargoSourceRetirement
    _inputs: PinnedInputClosure = field(repr=False)

    def __init__(self, *, key, materialized, retirement, inputs):
        if key is not _CREATION_KEY:
            raise TypeError("retained.admission.authored-live-retirement-required")
        for name, value in (
            ("materialized", materialized),
            ("retirement", retirement),
            ("_inputs", inputs),
        ):
            object.__setattr__(self, name, value)

    def require_unchanged(self) -> None:
        self.materialized.require_unchanged()
        self._inputs.require_unchanged()
        root = self.materialized.files.reviewed.project.root
        for relative in self.retirement.retired_roots:
            _require_absent(root, relative)
        self._inputs.require_unchanged()
        self.materialized.require_unchanged()


def read_authored_retained_cargo_retirement_authority(
    materialized: AuthoredRetainedCargoMaterialization,
    *,
    retirement_path: str,
    reviewed_retirement: BlobRef,
    maximum_bytes: int = 4 * 1024 * 1024,
) -> AuthoredRetainedCargoRetirementAuthority:
    """Reopen reviewed source-retirement proof; never delete any source path."""
    if type(materialized) is not AuthoredRetainedCargoMaterialization:
        raise TypeError("retained.admission.authored-materialization-required")
    if (
        type(reviewed_retirement) is not BlobRef
        or type(maximum_bytes) is not int
        or not 0 < reviewed_retirement.size <= maximum_bytes
        or reviewed_retirement.media_type != "application/json"
    ):
        raise ValueError("retained.admission.authored-retirement-review-required")
    canonical_relative_posix_path(
        retirement_path, label="authored retained Cargo retirement authority"
    )
    if len(retirement_path) > 128:
        raise ValueError("retained.admission.authored-retirement-path-too-long")
    materialized.require_unchanged()
    reviewed = materialized.files.reviewed
    root = reviewed.project.root
    inputs = PinnedInputClosure(
        maximum_files=1,
        maximum_file_bytes=maximum_bytes,
        maximum_total_bytes=maximum_bytes,
    )
    content = inputs.pin(
        root / retirement_path,
        boundary=root,
        label=retirement_path,
        expected_identity=reviewed_retirement.identity,
    )
    if len(content) != reviewed_retirement.size:
        raise ValueError("retained.admission.authored-retirement-size-mismatch")
    retirement = RetainedCargoSourceRetirement.from_dict(
        json.loads(content, object_pairs_hook=_unique_object)
    )
    if (
        retirement.importer_project_id != reviewed.project.definition.project_id
        or retirement.binding_identity != reviewed.binding.identity
    ):
        raise ValueError("retained.admission.authored-retirement-authority-mismatch")
    protected = [PurePosixPath(path) for _, path in reviewed.binding.destinations]
    protected.extend(
        PurePosixPath(reviewed.plan.common.workspace_root) / item.path
        for item in reviewed.plan.common.manifests
        if item.after is not None
    )
    protected.extend(
        PurePosixPath(path) for path in (*reviewed.document_paths, retirement_path)
    )
    protected.extend(
        PurePosixPath(reviewed.plan.common.workspace_root) / item.path
        for item in reviewed.plan.scratch_roots
    )
    for relative in retirement.retired_roots:
        path = PurePosixPath(relative)
        if any(
            path.is_relative_to(other) or other.is_relative_to(path)
            for other in protected
        ):
            raise ValueError("retained.admission.authored-retirement-overlap")
    result = AuthoredRetainedCargoRetirementAuthority(
        key=_CREATION_KEY,
        materialized=materialized,
        retirement=retirement,
        inputs=inputs,
    )
    result.require_unchanged()
    return result


def admit_authored_retained_cargo_consumer(
    materialized: AuthoredRetainedCargoMaterialization,
    *,
    retirement_authority: AuthoredRetainedCargoRetirementAuthority,
    acknowledge_source_retirement: bool,
    consumer_inputs: AuthoredRetainedCargoExecutionInputs,
    **execution,
) -> AuthoredRetainedCargoAdmissionReceipt:
    """Execute guarded consumer gates/tests and issue an authored admission receipt."""
    if acknowledge_source_retirement is not True:
        raise ValueError(
            "retained.admission.authored-retirement-acknowledgement-required"
        )
    if (
        type(retirement_authority) is not AuthoredRetainedCargoRetirementAuthority
        or retirement_authority.materialized is not materialized
    ):
        raise TypeError("retained.admission.authored-retirement-authority-required")
    retirement_authority.require_unchanged()
    before = consumer_inputs.current_identity(environment=execution["environment"])
    result = execute_authored_retained_cargo_consumer(
        materialized, consumer_inputs=consumer_inputs, **execution
    )
    retirement_authority.require_unchanged()
    if (
        before != result.consumer_inputs_identity
        or consumer_inputs.current_identity(environment=execution["environment"])
        != before
    ):
        raise ValueError("retained.admission.authored-consumer-inputs-changed")
    reviewed = materialized.files.reviewed
    binding = reviewed.binding
    reference = binding.provider_reference
    receipt = AuthoredRetainedCargoAdmissionReceipt(
        binding_identity=binding.identity,
        provider_reference_identity=reference.identity,
        provider_origin_identity=reference.origin.identity,
        qualification_identity=reference.qualification_identity,
        products_identity=reference.products_identity,
        selected_run_identity=binding.selected_run_identity,
        workspace_plan_identity=reviewed.plan.identity,
        gate_policy_identity=reviewed.policy.identity,
        test_inventory_identity=reviewed.inventory.identity,
        source_retirement_identity=retirement_authority.retirement.identity,
        consumer_inputs_identity=before,
        input_custody_policy_identity=reviewed.policy.input_custody.identity,
        command_observation_identities=tuple(x.identity for x in result.observations),
        target_outcomes=result.target_outcomes,
    )
    receipt.require_declarations(
        binding, reviewed.plan, reviewed.policy, reviewed.inventory
    )
    retirement_authority.require_unchanged()
    return receipt
