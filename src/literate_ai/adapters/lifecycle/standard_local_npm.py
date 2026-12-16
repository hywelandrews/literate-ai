"""npm dependency evidence, source admission, target builds, and JS library imports."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath

from literate_ai._filesystem import name_or_magic_is_native_or_wasm
from literate_ai._lazy import load_symbol
from literate_ai.adapters.builders._errors import BuildError
from literate_ai.adapters.builders._javascript_syntax import (
    JAVASCRIPT_SOURCE_SUFFIXES,
    JavaScriptSyntaxAdmission,
    javascript_grammar,
)
from literate_ai.adapters.dependencies import (
    CycloneDxBomError,
    CycloneDxLifecycleResolver,
    DependencyObservationError,
)
from literate_ai.adapters.lifecycle.standard_npm import (
    StandardNpmDependencyEvidence,
    StandardNpmLifecycleError,
    StandardNpmSourceAuthority,
    StandardNpmTarget,
    load_npm_source_authority,
    normalized_npm_inventory,
    validate_npm_inventory,
)
from literate_ai.application.standard_project_lifecycle import (
    StandardBuildOutput,
    StandardComponentBuildPlan,
)
from literate_ai.contracts.executable_components import (
    ArtifactExport,
    BuildPrivilege,
    BuildSubActionKind,
    ComponentCommandContract,
    ComponentCommandPhase,
)
from literate_ai.contracts.identity import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)

from .standard_local_types import (
    _MAX_NPM_INSTALLED_FILE_BYTES,
    _MAX_NPM_INSTALLED_TREE_BYTES,
    _MAX_NPM_PROCESS_OUTPUT_BYTES,
    _NPM_EVIDENCE_MANIFEST,
    LocalComponentToolBinding,
    LocalStandardLifecycleError,
    _call_local_generated_source_tree_identity,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _call_run_bounded_process,
    _max_npm_installed_entries,
    _RecordedHostDependencyObserver,
)


class _StandardLocalNpmMixin:
    """npm dependency evidence, source admission, builds, and JS library imports."""

    def _npm_process_identity(
        self,
        result: object,
        *,
        phase: str,
        arguments: tuple[str, ...],
        plan: StandardComponentBuildPlan,
    ) -> ContentIdentity:
        stdout = getattr(result, "stdout", None)
        stderr = getattr(result, "stderr", None)
        returncode = getattr(result, "returncode", None)
        if (
            not isinstance(stdout, bytes)
            or not isinstance(stderr, bytes)
            or not isinstance(returncode, int)
        ):
            raise LocalStandardLifecycleError(
                "npm lifecycle command returned invalid bounded process evidence"
            )
        return self._record_evidence(
            {
                "schema": "literate-ai/local-npm-process-observation@1",
                "phase": phase,
                "plan_identity": plan.identity.uri,
                "returncode": returncode,
                "arguments": list(arguments),
            }
        )

    @staticmethod
    def _npm_evidence_file_records(
        root: Path,
    ) -> tuple[tuple[str, ContentIdentity], ...]:
        if _call_path_is_link_or_reparse(root) or not root.is_dir():
            raise LocalStandardLifecycleError(
                "npm dependency evidence directory is unsafe"
            )
        records = []
        for path in sorted(root.iterdir()):
            if path.name == "evidence-manifest.json":
                continue
            if _call_path_is_link_or_reparse(path) or not path.is_file():
                raise LocalStandardLifecycleError(
                    "npm dependency evidence contains a non-regular file"
                )
            content = path.read_bytes()
            if len(content) > _MAX_NPM_PROCESS_OUTPUT_BYTES:
                raise LocalStandardLifecycleError(
                    "npm dependency evidence exceeds its byte limit"
                )
            records.append(
                (
                    f".literate/npm/{path.name}",
                    ContentIdentity.parse_uri(
                        "sha256:" + hashlib.sha256(content).hexdigest()
                    ),
                )
            )
        return tuple(records)

    def _write_npm_dependency_evidence(
        self,
        plan: StandardComponentBuildPlan,
        artifact_root: Path,
        *,
        target: StandardNpmTarget,
        authority: StandardNpmSourceAuthority,
        manifest_bytes: bytes,
        lockfile_bytes: bytes,
        inventory_bytes: bytes,
        install_process_identity: ContentIdentity,
        inventory_process_identity: ContentIdentity,
        installed_tree_identity: ContentIdentity,
    ) -> dict[str, object]:
        evidence_root = artifact_root / ".literate" / "npm"
        if evidence_root.exists() or evidence_root.is_symlink():
            raise LocalStandardLifecycleError(
                "build output occupied the reserved npm evidence path"
            )
        evidence_root.mkdir(parents=True)
        (evidence_root / "package.json").write_bytes(manifest_bytes)
        (evidence_root / "package-lock.json").write_bytes(lockfile_bytes)
        (evidence_root / "inventory.json").write_bytes(inventory_bytes)
        evidence = StandardNpmDependencyEvidence(
            authorization_identity=plan.request.authorization_identity,
            component_revision=plan.component_revision,
            build_plan_identity=plan.identity,
            source_tree_identity=plan.request.source_tree_identity,
            packaging_flavor_revision_identity=(
                target.packaging_flavor_revision_identity
            ),
            packaging_profile_identity=target.packaging_profile_identity,
            npm_target_identity=target.identity,
            npm_toolchain_identity=target.build_system_toolchain_identity,
            node_toolchain_identity=target.node_toolchain_identity,
            source_authority_identity=authority.identity,
            manifest_identity=authority.manifest_identity,
            lockfile_identity=authority.lockfile_identity,
            install_process_identity=install_process_identity,
            inventory_process_identity=inventory_process_identity,
            inventory_identity=ContentIdentity.parse_uri(
                "sha256:" + hashlib.sha256(inventory_bytes).hexdigest()
            ),
            installed_tree_identity=installed_tree_identity,
            files=self._npm_evidence_file_records(evidence_root),
        )
        evidence_bytes = canonical_json_bytes(evidence.to_dict())
        (evidence_root / "evidence-manifest.json").write_bytes(evidence_bytes)
        if self._evidence_recorder is not None:
            self._record_evidence(target.identity_document())
            self._record_evidence(authority.identity_document())
            for payload in (
                manifest_bytes,
                lockfile_bytes,
                inventory_bytes,
                evidence_bytes,
            ):
                self._evidence_recorder.remember_bytes(payload)
        return {
            "authorization_id": plan.request.authorization_identity.uri,
            "builder_id": "literate-ai/standard-npm-lifecycle@1",
            "component_revision": plan.component_revision.uri,
            "build_plan_identity": plan.identity.uri,
            "npm_source_authority_identity": authority.identity.uri,
            "npm_installed_graph_identity": evidence.inventory_identity.uri,
            "npm_installed_tree_identity": installed_tree_identity.uri,
            "standard_npm_evidence_manifest": _NPM_EVIDENCE_MANIFEST,
            "evidence_manifest_digest": "sha256:"
            + hashlib.sha256(evidence_bytes).hexdigest(),
        }

    def _validated_npm_evidence(
        self, plan: StandardComponentBuildPlan, artifact_root: Path
    ) -> dict[str, object]:
        target = self.npm_targets[plan.component_revision.uri]
        manifest_path = artifact_root.joinpath(*Path(_NPM_EVIDENCE_MANIFEST).parts)
        if _call_path_is_link_or_reparse(manifest_path) or not manifest_path.is_file():
            raise LocalStandardLifecycleError(
                "Standard npm dependency evidence manifest is missing"
            )
        manifest_bytes = manifest_path.read_bytes()
        if len(manifest_bytes) > _MAX_NPM_PROCESS_OUTPUT_BYTES:
            raise LocalStandardLifecycleError(
                "Standard npm dependency evidence manifest is oversized"
            )
        actual_digest = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
        pending = self._npm_resolution_builds.get(plan.identity.uri)
        if (
            pending is not None
            and pending.get("evidence_manifest_digest") != actual_digest
        ):
            raise LocalStandardLifecycleError(
                "Standard npm dependency evidence manifest changed"
            )
        try:
            document = json.loads(manifest_bytes)
            if (
                not isinstance(document, dict)
                or canonical_json_bytes(document) != manifest_bytes
            ):
                raise ValueError("noncanonical npm evidence")
            raw_files = document["files"]
            if not isinstance(raw_files, list):
                raise ValueError("invalid npm evidence files")
            evidence = StandardNpmDependencyEvidence(
                authorization_identity=ContentIdentity.parse_uri(
                    document["authorization_identity"]
                ),
                component_revision=ContentIdentity.parse_uri(
                    document["component_revision"]
                ),
                build_plan_identity=ContentIdentity.parse_uri(
                    document["build_plan_identity"]
                ),
                source_tree_identity=ContentIdentity.parse_uri(
                    document["source_tree_identity"]
                ),
                packaging_flavor_revision_identity=ContentIdentity.parse_uri(
                    document["packaging_flavor_revision_identity"]
                ),
                packaging_profile_identity=ContentIdentity.parse_uri(
                    document["packaging_profile_identity"]
                ),
                npm_target_identity=ContentIdentity.parse_uri(
                    document["npm_target_identity"]
                ),
                npm_toolchain_identity=ContentIdentity.parse_uri(
                    document["npm_toolchain_identity"]
                ),
                node_toolchain_identity=ContentIdentity.parse_uri(
                    document["node_toolchain_identity"]
                ),
                source_authority_identity=ContentIdentity.parse_uri(
                    document["source_authority_identity"]
                ),
                manifest_identity=ContentIdentity.parse_uri(
                    document["manifest_identity"]
                ),
                lockfile_identity=ContentIdentity.parse_uri(
                    document["lockfile_identity"]
                ),
                install_process_identity=ContentIdentity.parse_uri(
                    document["install_process_identity"]
                ),
                inventory_process_identity=ContentIdentity.parse_uri(
                    document["inventory_process_identity"]
                ),
                inventory_identity=ContentIdentity.parse_uri(
                    document["inventory_identity"]
                ),
                installed_tree_identity=ContentIdentity.parse_uri(
                    document["installed_tree_identity"]
                ),
                files=tuple(
                    (
                        str(item["path"]),
                        ContentIdentity.parse_uri(item["identity"]),
                    )
                    for item in raw_files
                    if isinstance(item, dict)
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise LocalStandardLifecycleError(
                "Standard npm dependency evidence manifest is invalid"
            ) from exc
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        try:
            authority = load_npm_source_authority(source, target)
        except StandardNpmLifecycleError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc
        expected_authority = (
            plan.request.authorization_identity,
            plan.component_revision,
            plan.identity,
            plan.request.source_tree_identity,
            target.packaging_flavor_revision_identity,
            target.packaging_profile_identity,
            target.identity,
            target.build_system_toolchain_identity,
            target.node_toolchain_identity,
            authority.identity,
            authority.manifest_identity,
            authority.lockfile_identity,
        )
        observed_authority = (
            evidence.authorization_identity,
            evidence.component_revision,
            evidence.build_plan_identity,
            evidence.source_tree_identity,
            evidence.packaging_flavor_revision_identity,
            evidence.packaging_profile_identity,
            evidence.npm_target_identity,
            evidence.npm_toolchain_identity,
            evidence.node_toolchain_identity,
            evidence.source_authority_identity,
            evidence.manifest_identity,
            evidence.lockfile_identity,
        )
        if evidence.to_dict() != document or observed_authority != expected_authority:
            raise LocalStandardLifecycleError(
                "Standard npm dependency evidence names different authority"
            )
        actual_files = self._npm_evidence_file_records(manifest_path.parent)
        if evidence.files != actual_files:
            raise LocalStandardLifecycleError(
                "Standard npm dependency manifest does not cover its exact files"
            )
        retained_manifest = (manifest_path.parent / "package.json").read_bytes()
        retained_lock = (manifest_path.parent / "package-lock.json").read_bytes()
        inventory = (manifest_path.parent / "inventory.json").read_bytes()
        source_manifest = source.joinpath(*PurePosixPath(target.manifest).parts)
        source_lock = source.joinpath(*PurePosixPath(target.lockfile).parts)
        if (
            retained_manifest != source_manifest.read_bytes()
            or retained_lock != source_lock.read_bytes()
            or inventory != normalized_npm_inventory(authority)
            or evidence.inventory_identity
            != ContentIdentity.parse_uri(
                "sha256:" + hashlib.sha256(inventory).hexdigest()
            )
        ):
            raise LocalStandardLifecycleError(
                "retained npm dependency evidence differs from source authority"
            )
        package_parent = PurePosixPath(target.manifest).parent
        export_root = (
            artifact_root
            / self._contract(plan.component_revision).artifact_export.export_id
        )
        installed = export_root.joinpath(*package_parent.parts) / "node_modules"
        if installed.is_symlink() or not installed.is_dir():
            raise LocalStandardLifecycleError(
                "installed npm dependency tree differs from retained evidence"
            )
        self._require_regular_npm_tree(installed)
        if _call_local_tree_identity(installed) != evidence.installed_tree_identity:
            raise LocalStandardLifecycleError(
                "installed npm dependency tree differs from retained evidence"
            )
        return {
            "authorization_id": plan.request.authorization_identity.uri,
            "builder_id": "literate-ai/standard-npm-lifecycle@1",
            "component_revision": plan.component_revision.uri,
            "build_plan_identity": plan.identity.uri,
            "npm_source_authority_identity": authority.identity.uri,
            "npm_installed_graph_identity": evidence.inventory_identity.uri,
            "npm_installed_tree_identity": evidence.installed_tree_identity.uri,
            "standard_npm_evidence_manifest": _NPM_EVIDENCE_MANIFEST,
            "evidence_manifest_digest": actual_digest,
        }

    def _run_npm_lifecycle_command(
        self,
        target: StandardNpmTarget,
        binding: LocalComponentToolBinding,
        arguments: tuple[str, ...],
        *,
        cwd: Path,
        object_workspace: Path,
        providers: tuple[ArtifactExport, ...],
    ):
        if binding.command != target.npm_command:
            raise LocalStandardLifecycleError(
                "npm target command differs from its locked tool binding"
            )
        npm_cache = object_workspace / "npm-cache"
        npm_cache.mkdir(parents=True, exist_ok=True)
        user_config = object_workspace / "npm-userconfig"
        global_config = object_workspace / "npm-globalconfig"
        user_config.write_text("", encoding="utf-8")
        global_config.write_text("", encoding="utf-8")
        ambient_environment = {
            name: value
            for name, value in self._environment(providers).items()
            if not name.casefold().startswith("npm_config_")
            and name.casefold()
            not in {
                "node_auth_token",
                "node_options",
                "node_path",
                "npm_token",
            }
        }
        environment = self._binding_environment(ambient_environment, binding)
        environment.update(
            {
                "NPM_CONFIG_CACHE": str(npm_cache.resolve()),
                "NPM_CONFIG_GLOBALCONFIG": str(global_config.resolve()),
                "NPM_CONFIG_USERCONFIG": str(user_config.resolve()),
                "NPM_CONFIG_UPDATE_NOTIFIER": "false",
            }
        )
        binding.require_unchanged()
        try:
            result = _call_run_bounded_process()(
                (*target.npm_command, *arguments),
                cwd=cwd,
                environment=environment,
                timeout_seconds=900,
                stdout_limit_bytes=_MAX_NPM_PROCESS_OUTPUT_BYTES,
                stderr_limit_bytes=_MAX_NPM_PROCESS_OUTPUT_BYTES,
                error_prefix="builder.npm",
            )
        except BuildError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc
        finally:
            binding.require_unchanged()
        if result.returncode != 0:
            raise LocalStandardLifecycleError(
                f"npm command failed ({result.returncode}): "
                + result.stderr.decode("utf-8", errors="replace").strip()
            )
        return result

    def _admit_npm_source(
        self,
        component_revision: ContentIdentity,
        source_identity: ContentIdentity,
        target: StandardNpmTarget,
    ) -> tuple[Path, StandardNpmSourceAuthority]:
        """Validate exact manifest, lock, imports, and SBOM before authorization."""

        source = self.source_trees.resolve(source_identity)
        npm_configurations = tuple(
            path.relative_to(source).as_posix()
            for path in sorted(source.rglob(".npmrc"))
        )
        if npm_configurations:
            raise LocalStandardLifecycleError(
                "generated npm source contains unauthorized project configuration: "
                + ", ".join(npm_configurations)
            )
        try:
            authority = load_npm_source_authority(source, target)
        except StandardNpmLifecycleError as exc:
            raise LocalStandardLifecycleError(str(exc)) from exc
        source_evidence = self.source_trees.evidence(source_identity)
        source_files = self._source_text_files(source)
        try:
            CycloneDxLifecycleResolver(
                managed_graph=source_evidence.managed_graph,
                observer=_RecordedHostDependencyObserver(self.dependency_observation),
                evidence_path=self.object_root / ".npm-source-validation.cdx.json",
            ).validate_source(
                {
                    "effective_revision_digest": component_revision.uri,
                    "source_bundle_digest": source_identity.uri,
                    "files": source_files,
                }
            )
        except (CycloneDxBomError, DependencyObservationError) as exc:
            raise LocalStandardLifecycleError(
                "npm source dependency authority is inconsistent: " + str(exc)
            ) from exc
        return source, authority

    @staticmethod
    def _require_regular_npm_tree(root: Path) -> None:
        try:
            root_status = os.lstat(root)
        except OSError as exc:
            raise LocalStandardLifecycleError(
                "installed npm dependency tree is unavailable"
            ) from exc
        if _call_path_is_link_or_reparse(root) or not stat.S_ISDIR(root_status.st_mode):
            raise LocalStandardLifecycleError(
                "installed npm dependency tree root is unsafe"
            )
        entry_count = 1
        total_bytes = 0

        def walk_error(exc: OSError) -> None:
            raise LocalStandardLifecycleError(
                "installed npm dependency tree cannot be enumerated"
            ) from exc

        for current, raw_directories, raw_files in os.walk(
            root, topdown=True, onerror=walk_error, followlinks=False
        ):
            current_path = Path(current)
            admitted_directories = []
            for name in sorted(raw_directories):
                path = current_path / name
                entry_count += 1
                if entry_count > _max_npm_installed_entries():
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree exceeds its entry limit"
                    )
                try:
                    status = os.lstat(path)
                except OSError as exc:
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree changed during validation"
                    ) from exc
                if _call_path_is_link_or_reparse(path) or not stat.S_ISDIR(
                    status.st_mode
                ):
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree contains a link, reparse "
                        "point, or special file"
                    )
                admitted_directories.append(name)
            raw_directories[:] = admitted_directories

            for name in sorted(raw_files):
                path = current_path / name
                entry_count += 1
                if entry_count > _max_npm_installed_entries():
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree exceeds its entry limit"
                    )
                try:
                    before = os.lstat(path)
                except OSError as exc:
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree changed during validation"
                    ) from exc
                if _call_path_is_link_or_reparse(path) or not stat.S_ISREG(
                    before.st_mode
                ):
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree contains a link, reparse "
                        "point, or special file"
                    )
                total_bytes += before.st_size
                if (
                    before.st_size > _MAX_NPM_INSTALLED_FILE_BYTES
                    or total_bytes > _MAX_NPM_INSTALLED_TREE_BYTES
                ):
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree exceeds its byte limit"
                    )
                try:
                    with path.open("rb") as stream:
                        opened = os.fstat(stream.fileno())
                        magic = stream.read(8)
                    after = os.lstat(path)
                except OSError as exc:
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree changed during validation"
                    ) from exc
                stable_fields = (
                    "st_dev",
                    "st_ino",
                    "st_mode",
                    "st_size",
                    "st_mtime_ns",
                )
                if not stat.S_ISREG(opened.st_mode) or any(
                    getattr(before, field) != getattr(opened, field)
                    or getattr(before, field) != getattr(after, field)
                    for field in stable_fields
                ):
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree changed during validation"
                    )
                if name_or_magic_is_native_or_wasm(path.name, magic):
                    raise LocalStandardLifecycleError(
                        "installed npm dependency tree contains a native or "
                        "WebAssembly payload"
                    )

    def _build_npm_target(
        self,
        plan: StandardComponentBuildPlan,
        provider_artifacts: tuple[ArtifactExport, ...],
        contract: ComponentCommandContract,
        target: StandardNpmTarget,
    ) -> StandardBuildOutput:
        expected_build_argv = (
            "{tool}",
            "ci",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--no-bin-links",
            "{source_root}",
            "{object_root}",
            "{export_path}",
        )
        if contract.command(ComponentCommandPhase.BUILD).argv != expected_build_argv:
            raise LocalStandardLifecycleError(
                "npm BUILD contract does not authorize the fixed install lifecycle"
            )
        if contract.is_multi_entrypoint:
            raise LocalStandardLifecycleError(
                "package-npm currently supports one Component entrypoint"
            )
        if (
            tuple(item.kind for item in plan.request.sub_actions)
            != (
                BuildSubActionKind.RESOLVE_DEPENDENCIES,
                BuildSubActionKind.COMPILE,
            )
            or BuildPrivilege.NETWORK_ACCESS not in plan.request.requested_privileges
        ):
            raise LocalStandardLifecycleError(
                "npm build plan does not authorize resolve-before-compile "
                "network access"
            )
        declaration = plan.manifest.export_declarations[0]
        shape = contract.artifact_export
        if (
            declaration.export_id,
            declaration.component_revision,
            declaration.role,
            declaration.abi_identity,
            declaration.target_identity,
            declaration.media_type,
            declaration.producer_identity,
            declaration.toolchain_identity,
        ) != (
            shape.export_id,
            contract.component_revision,
            shape.role,
            shape.abi_identity,
            shape.target_identity,
            shape.media_type,
            shape.producer_identity,
            contract.language_compiler_identity,
        ):
            raise LocalStandardLifecycleError(
                "build plan does not realize the exact locked npm export shape"
            )
        if tuple(item.identity for item in provider_artifacts) != (
            plan.provider_artifact_identities
        ):
            raise LocalStandardLifecycleError(
                "npm builder received different provider artifacts"
            )
        source, authority = self._admit_npm_source(
            plan.component_revision,
            plan.request.source_tree_identity,
            target,
        )
        source_identity = _call_local_generated_source_tree_identity(source)
        source_manifest = source.joinpath(*PurePosixPath(target.manifest).parts)
        source_lock = source.joinpath(*PurePosixPath(target.lockfile).parts)
        manifest_bytes = source_manifest.read_bytes()
        lockfile_bytes = source_lock.read_bytes()
        provider_materials = self._provider_materials(
            provider_artifacts, consumer_plan=plan
        )
        cache_identity = canonical_identity(
            {
                "schema": "literate-ai/local-standard-npm-cache-key@1",
                "command_contract_identity": contract.identity.uri,
                "npm_target_identity": target.identity.uri,
                "source_authority_identity": authority.identity.uri,
                "build_plan_identity": plan.identity.uri,
                "source_tree_identity": plan.request.source_tree_identity.uri,
                "provider_materials": provider_materials,
                "syntax_admission_policy": "explicit-grammar-controls@1",
            }
        )
        artifact = self.object_root / cache_identity.digest
        started = time.monotonic()
        if artifact.exists():
            reused = self._reuse_cached_artifact(
                plan,
                provider_artifacts,
                provider_materials,
                cache_identity,
                artifact,
                extra_validate=lambda: self._validated_npm_evidence(plan, artifact),
            )
            if reused is not None:
                self.build_cache_hits += 1
                self.build_cache_hit_seconds += time.monotonic() - started
                return reused

        staging = Path(tempfile.mkdtemp(prefix="standard-npm-", dir=self.object_root))
        projection = staging / "projection"
        object_workspace = staging / "objects"
        artifact_workspace = staging / "artifact"
        try:
            shutil.copytree(source, projection)
            object_workspace.mkdir()
            artifact_workspace.mkdir()
            projected_manifest = projection.joinpath(
                *PurePosixPath(target.manifest).parts
            )
            projected_lock = projection.joinpath(*PurePosixPath(target.lockfile).parts)
            package_root = projected_manifest.parent
            npm_binding = self.tool_bindings[target.build_system_toolchain_identity.uri]
            node_binding = self.tool_bindings[target.node_toolchain_identity.uri]
            install = self._run_npm_lifecycle_command(
                target,
                npm_binding,
                (
                    "ci",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--no-bin-links",
                ),
                cwd=package_root,
                object_workspace=object_workspace,
                providers=provider_artifacts,
            )
            if (
                projected_manifest.read_bytes() != manifest_bytes
                or projected_lock.read_bytes() != lockfile_bytes
                or source_manifest.read_bytes() != manifest_bytes
                or source_lock.read_bytes() != lockfile_bytes
                or _call_local_generated_source_tree_identity(source) != source_identity
            ):
                raise LocalStandardLifecycleError(
                    "npm ci changed admitted manifest or lock authority"
                )
            inventory = self._run_npm_lifecycle_command(
                target,
                npm_binding,
                ("ls", "--all", "--json"),
                cwd=package_root,
                object_workspace=object_workspace,
                providers=provider_artifacts,
            )
            try:
                inventory_bytes = validate_npm_inventory(inventory.stdout, authority)
            except StandardNpmLifecycleError as exc:
                raise LocalStandardLifecycleError(str(exc)) from exc
            if (
                projected_manifest.read_bytes() != manifest_bytes
                or projected_lock.read_bytes() != lockfile_bytes
                or _call_local_generated_source_tree_identity(source) != source_identity
            ):
                raise LocalStandardLifecycleError(
                    "npm inventory changed admitted manifest or lock authority"
                )
            installed = package_root / "node_modules"
            if installed.is_symlink() or not installed.is_dir():
                raise LocalStandardLifecycleError(
                    "npm ci did not produce a local node_modules directory"
                )
            self._require_regular_npm_tree(installed)
            installed_tree_identity = _call_local_tree_identity(installed)
            node_binding.require_unchanged()
            javascript_paths = tuple(
                path.relative_to(source)
                for path in sorted(source.rglob("*"))
                if path.is_file()
                and path.suffix.casefold() in JAVASCRIPT_SOURCE_SUFFIXES
            )
            if not javascript_paths:
                raise LocalStandardLifecycleError(
                    "npm Component contains no JavaScript source files"
                )
            export_path = artifact_workspace / contract.artifact_export.export_id
            shutil.copytree(source, export_path)
            export_path = export_path.resolve(strict=True)
            syntax_tree_identity = _call_local_tree_identity(export_path)

            def require_syntax_current():
                node_binding.require_unchanged()
                if (
                    _call_local_generated_source_tree_identity(source)
                    != source_identity
                    or _call_local_tree_identity(export_path) != syntax_tree_identity
                ):
                    raise LocalStandardLifecycleError(
                        "npm source or artifact changed during syntax admission"
                    )

            syntax = JavaScriptSyntaxAdmission(
                node_binding.command,
                cwd=export_path,
                environment=self._binding_environment(
                    self._environment(provider_artifacts), node_binding
                ),
                timeout_seconds=60,
                stdout_limit_bytes=_MAX_NPM_PROCESS_OUTPUT_BYTES,
                stderr_limit_bytes=_MAX_NPM_PROCESS_OUTPUT_BYTES,
                require_current=require_syntax_current,
                process_runner=_call_run_bounded_process(),
            )
            checks = []
            for relative in javascript_paths:
                try:
                    grammar, _manifest, _manifest_bytes = javascript_grammar(
                        export_path / relative, source_root=export_path
                    )
                    result = syntax.check(
                        (export_path / relative).read_bytes(), grammar=grammar
                    )
                except BuildError as error:
                    raise LocalStandardLifecycleError(str(error)) from error
                checks.append(
                    subprocess.CompletedProcess(
                        (*node_binding.command, "--check", "--input-type=" + grammar),
                        result.returncode,
                        result.stdout.decode("utf-8", errors="replace"),
                        result.stderr.decode("utf-8", errors="replace"),
                    )
                )
            require_syntax_current()
            artifact_package_root = export_path.joinpath(
                *PurePosixPath(target.manifest).parent.parts
            )
            shutil.copytree(installed, artifact_package_root / "node_modules")
            self._require_regular_npm_tree(artifact_package_root / "node_modules")
            if _call_local_generated_source_tree_identity(source) != source_identity:
                raise LocalStandardLifecycleError(
                    "npm build mutated the admitted generated source tree"
                )
            evidence = self._write_npm_dependency_evidence(
                plan,
                artifact_workspace,
                target=target,
                authority=authority,
                manifest_bytes=manifest_bytes,
                lockfile_bytes=lockfile_bytes,
                inventory_bytes=inventory_bytes,
                install_process_identity=self._npm_process_identity(
                    install,
                    phase="npm-ci",
                    arguments=(
                        "ci",
                        "--ignore-scripts",
                        "--no-audit",
                        "--no-fund",
                        "--no-bin-links",
                    ),
                    plan=plan,
                ),
                inventory_process_identity=self._npm_process_identity(
                    inventory,
                    phase="npm-ls",
                    arguments=("ls", "--all", "--json"),
                    plan=plan,
                ),
                installed_tree_identity=installed_tree_identity,
            )
            process_observation = self._record_evidence(
                {
                    "schema": "literate-ai/local-npm-build-observation@1",
                    "npm_target_identity": target.identity.uri,
                    "dependency_evidence_manifest": evidence[
                        "evidence_manifest_digest"
                    ],
                    "syntax_checks": [
                        self._process_observation(
                            check, phase="node-check", plan_identity=plan.identity
                        ).uri
                        for check in checks
                    ],
                }
            )
            self._npm_resolution_builds[plan.identity.uri] = evidence
            try:
                self._write_artifact_manifest(
                    plan, artifact_workspace, provider_materials, process_observation
                )
            finally:
                self._npm_resolution_builds.pop(plan.identity.uri, None)
            sealed_tree_identity: ContentIdentity
            self._install_sealed_artifact(
                cache_identity,
                artifact,
                artifact_workspace,
                conflict="npm-addressed local artifact has conflicting bytes",
            )
            sealed_tree_identity = _call_local_tree_identity(artifact)
            shutil.rmtree(staging)
        except Exception:
            if staging.exists():
                shutil.rmtree(staging)
            raise
        output = self._build_output(plan, artifact)
        if _call_local_tree_identity(artifact) != sealed_tree_identity:
            raise LocalStandardLifecycleError(
                "Standard npm artifact changed before checkpoint publication"
            )
        self._publish_artifact_checkpoint(cache_identity, plan, artifact)
        self.build_cache_misses += 1
        self.build_seconds += time.monotonic() - started
        return output

    def _javascript_library_imports(self, plan, providers, contract):
        from literate_ai.adapters.lifecycle.javascript_libraries import (
            prepare_javascript_library_imports,
            require_javascript_library_source_bom,
        )

        _STANDARD_JAVASCRIPT_BUILD_DRIVER = load_symbol(
            "literate_ai.adapters.standard_project", "_STANDARD_JAVASCRIPT_BUILD_DRIVER"
        )

        command = contract.command(ComponentCommandPhase.BUILD).argv
        if len(command) < 4 or command[2:4] != (
            _STANDARD_JAVASCRIPT_BUILD_DRIVER,
            "javascript-tree",
        ):
            return None
        if not providers or not any(
            self._contract(p.component_revision).is_library for p in providers
        ):
            return None
        try:
            inputs = self._plan_inputs_by_revision[plan.component_revision.uri]
            bindings = self.library_consumer_bindings(inputs.intent)
            if not bindings and not any(
                self._contract(p.component_revision).is_library for p in providers
            ):
                return None
            node = self.tool_bindings[contract.language_compiler_identity.uri]
            node.require_unchanged()
            observed = self._run(
                (
                    *node.command,
                    "-e",
                    "process.stdout.write(JSON.stringify(require('node:module').builtinModules))",
                ),
                cwd=self.object_root,
                providers=(),
                binding=node,
            )
            node.require_unchanged()
            if (
                observed.returncode != 0
                or observed.stderr
                or len(observed.stdout.encode("utf-8")) > 65536
            ):
                raise ValueError("Node builtin namespace exceeds its bound")
            names = json.loads(observed.stdout)
            if (
                not isinstance(names, list)
                or not 1 <= len(names) <= 1024
                or any(not isinstance(n, str) or len(n) > 128 for n in names)
            ):
                raise ValueError("Node builtin namespace unavailable")
            builtins = frozenset(
                n.removeprefix("node:").split("/", 1)[0] for n in names
            )
            imports = prepare_javascript_library_imports(
                contract,
                providers,
                bindings,
                self.contracts,
                self.read_artifact_blob,
                builtin_modules=builtins,
            )
            custody = self.source_trees.evidence(plan.request.source_tree_identity)
            require_javascript_library_source_bom(imports, custody.source_bom_content)
            return imports
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "JavaScript library import authority unavailable"
            ) from exc
