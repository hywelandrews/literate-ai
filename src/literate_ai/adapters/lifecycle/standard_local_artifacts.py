"""Artifact manifests, checkpoints, cache reuse, custody, and transferred builds."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

from literate_ai._filesystem import require_safe_directory
from literate_ai._lazy import load_symbols
from literate_ai.adapters.dependencies import validate_cyclonedx_bom
from literate_ai.application.standard_build_inputs import (
    validate_standard_build_authority,
    validate_standard_build_inputs,
)
from literate_ai.application.standard_plan_finalization import (
    StandardPlanFinalizationInputs,
)
from literate_ai.application.standard_project_lifecycle import (
    StandardBuildOutput,
    StandardComponentBuildPlan,
)
from literate_ai.contracts import (
    LITAI_SMOKE_MODE_FLAG,
    CycloneDxLifecycle,
    StandardBuildEvidence,
)
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.executable_components import (
    ArtifactExport,
    ComponentCommandPhase,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_json_bytes

from .standard_local_types import (
    _ARTIFACT_CHECKPOINT_DIRNAME,
    _ARTIFACT_CHECKPOINT_ROOT,
    _ARTIFACT_CHECKPOINT_SCHEMA,
    _ARTIFACT_MANIFEST,
    _RESOLVED_SBOM,
    LocalResolvedExecutionCommand,
    LocalStandardLifecycleError,
    _call_local_tree_identity,
    _call_path_is_link_or_reparse,
    _directory_export_bytes,
    _local_tree_document,
    _local_tree_identity,
)


class _StandardLocalArtifactsMixin:
    """Artifact manifests, checkpoints, cache reuse, custody, and transferred builds."""

    def _write_artifact_manifest(
        self,
        plan: StandardComponentBuildPlan,
        artifact_root: Path,
        provider_materials: tuple[dict[str, object], ...],
        process_observation: ContentIdentity,
        *,
        managed_component_properties: (
            Mapping[str, Sequence[tuple[str, str]]] | None
        ) = None,
    ) -> None:
        manifest_path = artifact_root / _ARTIFACT_MANIFEST
        if manifest_path.exists() or manifest_path.is_symlink():
            raise LocalStandardLifecycleError(
                "build output occupied the reserved artifact evidence path"
            )
        if managed_component_properties is None:
            resolved_sbom = self._write_resolved_sbom(plan, artifact_root)
        else:
            resolved_sbom = self._write_resolved_sbom(
                plan,
                artifact_root,
                managed_component_properties=managed_component_properties,
            )
        artifact_tree = self._record_evidence(_local_tree_document(artifact_root))
        observation = self._record_evidence(
            {
                "schema": "literate-ai/local-build-observation@1",
                "build_plan_identity": plan.identity.uri,
                "process_observation_identity": process_observation.uri,
                "artifact_tree_identity": artifact_tree.uri,
                "resolved_sbom_identity": resolved_sbom.bom_identity.uri,
            }
        )
        manifest_bytes = json.dumps(
            {
                "tree": artifact_tree.uri,
                "provider_materials": provider_materials,
                "build_observation": observation.uri,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        manifest_path.write_bytes(manifest_bytes)
        if self._evidence_recorder is not None:
            self._evidence_recorder.remember_bytes(manifest_bytes)
        self._build_observations[str(artifact_root.resolve())] = observation

    def _provider_roots(self, providers: tuple[ArtifactExport, ...]) -> tuple[str, ...]:
        return tuple(
            str(self._artifact_paths[item.identity.uri].resolve(strict=True))
            for item in providers
        )

    def _artifact_checkpoint_path(self, cache_identity: ContentIdentity) -> Path:
        return (
            self.object_root
            / _ARTIFACT_CHECKPOINT_ROOT
            / _ARTIFACT_CHECKPOINT_DIRNAME
            / f"{cache_identity.digest}.json"
        )

    def _publish_artifact_checkpoint(
        self,
        cache_identity: ContentIdentity,
        plan: StandardComponentBuildPlan,
        artifact: Path,
    ) -> ContentIdentity:
        tree = _call_local_tree_identity(artifact)
        path = self._artifact_checkpoint_path(cache_identity)
        parent = path.parent
        parent.mkdir(parents=True, exist_ok=True)
        if _call_path_is_link_or_reparse(parent) or not parent.is_dir():
            raise LocalStandardLifecycleError("artifact checkpoint directory is unsafe")
        if path.exists() and (
            _call_path_is_link_or_reparse(path) or not path.is_file()
        ):
            raise LocalStandardLifecycleError("artifact checkpoint path is unsafe")
        payload = canonical_json_bytes(
            {
                "schema": _ARTIFACT_CHECKPOINT_SCHEMA,
                "authorization_identity": plan.request.authorization_identity.uri,
                "artifact_tree_identity": tree.uri,
                "build_plan_identity": plan.identity.uri,
                "cache_identity": cache_identity.uri,
            }
        )
        temporary = parent / f".{cache_identity.digest}.json.tmp"
        temporary.write_bytes(payload)
        os.replace(temporary, path)
        self._artifact_checkpoints[cache_identity.uri] = tree
        return tree

    def _load_artifact_checkpoint(
        self,
        cache_identity: ContentIdentity,
        plan: StandardComponentBuildPlan,
    ) -> ContentIdentity | None:
        path = self._artifact_checkpoint_path(cache_identity)
        if not path.exists():
            return None
        if _call_path_is_link_or_reparse(path) or not path.is_file():
            raise LocalStandardLifecycleError("artifact checkpoint is unsafe")
        try:
            payload = json.loads(path.read_bytes())
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LocalStandardLifecycleError("artifact checkpoint is invalid") from exc
        required = {
            "schema",
            "authorization_identity",
            "artifact_tree_identity",
            "build_plan_identity",
            "cache_identity",
        }
        if not isinstance(payload, dict) or set(payload) != required:
            raise LocalStandardLifecycleError("artifact checkpoint is invalid")
        if (
            payload.get("schema") != _ARTIFACT_CHECKPOINT_SCHEMA
            or payload.get("cache_identity") != cache_identity.uri
        ):
            raise LocalStandardLifecycleError("artifact checkpoint is invalid")
        try:
            tree = ContentIdentity.parse_uri(str(payload["artifact_tree_identity"]))
        except ValueError as exc:
            raise LocalStandardLifecycleError("artifact checkpoint is invalid") from exc
        self._artifact_checkpoints[cache_identity.uri] = tree
        return tree

    def _reuse_cached_artifact(
        self,
        plan: StandardComponentBuildPlan,
        provider_artifacts: tuple[ArtifactExport, ...],
        provider_materials: tuple[dict[str, object], ...],
        cache_identity: ContentIdentity,
        artifact: Path,
        *,
        extra_validate: Callable[[], None] | None = None,
    ) -> StandardBuildOutput | None:
        if _call_path_is_link_or_reparse(artifact) or not artifact.is_dir():
            raise LocalStandardLifecycleError("cached local artifact is unsafe")
        checkpoint = self._load_artifact_checkpoint(cache_identity, plan)
        if checkpoint is None:
            return None
        if _call_local_tree_identity(artifact) != checkpoint:
            raise LocalStandardLifecycleError(
                "cached artifact changed after publication"
            )
        if extra_validate is not None:
            extra_validate()
        output = self._cached_build_output(
            plan, provider_artifacts, provider_materials, artifact
        )
        if _call_local_tree_identity(artifact) != checkpoint:
            raise LocalStandardLifecycleError(
                "cached artifact changed during validation"
            )
        rebound = self._publish_artifact_checkpoint(cache_identity, plan, artifact)
        if rebound != checkpoint:
            raise LocalStandardLifecycleError(
                "cached artifact changed before checkpoint rebinding"
            )
        return output

    def _install_sealed_artifact(
        self,
        cache_identity: ContentIdentity,
        artifact: Path,
        artifact_workspace: Path,
        *,
        conflict: str,
    ) -> None:
        if artifact.exists():
            if _call_path_is_link_or_reparse(artifact) or not artifact.is_dir():
                raise LocalStandardLifecycleError("cached local artifact is unsafe")
            if _call_local_tree_identity(artifact) == _call_local_tree_identity(
                artifact_workspace
            ):
                shutil.rmtree(artifact_workspace)
                return
            checkpoint = self._artifact_checkpoint_path(cache_identity)
            if checkpoint.exists():
                if (
                    _call_path_is_link_or_reparse(checkpoint)
                    or not checkpoint.is_file()
                ):
                    raise LocalStandardLifecycleError("artifact checkpoint is unsafe")
                raise LocalStandardLifecycleError(conflict)
            shutil.rmtree(artifact)
            os.replace(artifact_workspace, artifact)
            return
        os.replace(artifact_workspace, artifact)

    @contextmanager
    def _provider_artifact_custody(self, providers, entries, admission_guard):
        """Scope already verified provider data to a current consumer operation."""
        MAX_BUILD_ARCHIVE_BYTES, MAX_BUILD_ARCHIVE_FILES, _verify_files = load_symbols(
            "literate_ai.adapters.action_build_result",
            "MAX_BUILD_ARCHIVE_BYTES",
            "MAX_BUILD_ARCHIVE_FILES",
            "_verify_files",
        )
        from literate_ai.application.standard_provider_receipts import (
            select_build_provider_receipts,
        )

        receipts = tuple(item[0] for item in entries)
        if select_build_provider_receipts(providers, receipts) != receipts:
            raise LocalStandardLifecycleError("provider receipt closure differs")
        exports = {
            export.identity: export
            for receipt in receipts
            for export in receipt.build.exports
        }
        paths, blob_paths, blob_bytes, evidence, contracts = {}, {}, {}, {}, {}
        for receipt, reader, custody in entries:
            admission_guard()
            custody.require_unchanged()
            root = custody.root.resolve(strict=True)
            if root == self.object_root.resolve(strict=True) or not root.is_relative_to(
                self.object_root.resolve(strict=True)
            ):
                raise LocalStandardLifecycleError(
                    "provider artifact escapes object custody"
                )
            contract = self._contract(receipt.component_revision)
            contracts[receipt.component_revision] = contract
            plan = StandardComponentBuildPlan.from_dict(
                reader.read_json(receipt.build.build_plan_identity)
            )
            validate_standard_build_inputs(
                plan,
                tuple(exports[item] for item in plan.provider_artifact_identities),
                contract,
            )
            if any(
                action.action_id
                not in {
                    "build-" + contract.identity.digest[:24],
                    "resolve-" + contract.identity.digest[:24],
                }
                for action in plan.manifest.actions
            ):
                raise LocalStandardLifecycleError("provider command contract differs")
            _verify_files(custody.files, receipt.build, reader)
            by_path = {item.path: item for item in custody.files}
            for export in receipt.build.exports:
                if export.identity.uri in self._exports_by_identity:
                    raise LocalStandardLifecycleError(
                        "provider artifact is already registered"
                    )
                paths[export.identity.uri] = root
                if export.export_id in by_path:
                    blob_paths[export.blob.identity] = root / export.export_id
                else:
                    from literate_ai.adapters.directory_artifacts import (
                        DirectoryExportFile,
                        encode_directory_export,
                    )

                    prefix = export.export_id + "/"
                    blob_bytes[export.blob.identity] = encode_directory_export(
                        tuple(
                            DirectoryExportFile(
                                item.path[len(prefix) :], item.content, item.mode
                            )
                            for item in custody.files
                            if item.path.startswith(prefix)
                        ),
                        max_bytes=MAX_BUILD_ARCHIVE_BYTES,
                        max_entries=MAX_BUILD_ARCHIVE_FILES,
                    )
            evidence[receipt.build.identity.uri] = receipt.build

        def require_custody():
            admission_guard()
            for revision, contract in contracts.items():
                if self._contract(revision) != contract:
                    raise LocalStandardLifecycleError(
                        "provider contract changed during BUILD"
                    )
            for _receipt, _reader, custody in entries:
                custody.require_unchanged()
            admission_guard()

        require_custody()
        missing = object()
        changes = (
            (self._artifact_paths, paths),
            (self._artifact_blob_paths, blob_paths),
            (self._artifact_blob_bytes, blob_bytes),
            (
                self._exports_by_identity,
                {key.uri: value for key, value in exports.items()},
            ),
            (self._build_evidence, evidence),
        )
        previous = [
            (mapping, {key: mapping.get(key, missing) for key in values})
            for mapping, values in changes
        ]
        try:
            for mapping, values in changes:
                mapping.update(values)
            yield
            require_custody()
        finally:
            # A consumer can produce the same immutable bytes as a provider.
            # Its newly registered blob custody must survive provider removal.
            imported = {item.uri for item in exports}
            retained_blobs = {
                item.blob.identity
                for key, item in self._exports_by_identity.items()
                if key not in imported
            }
            for mapping, values in previous:
                for key, value in values.items():
                    if key in retained_blobs and (
                        (
                            mapping is self._artifact_blob_paths
                            and mapping.get(key) != blob_paths[key]
                        )
                        or (mapping is self._artifact_blob_bytes and value is missing)
                    ):
                        continue
                    if value is missing:
                        mapping.pop(key, None)
                    else:
                        mapping[key] = value

    def admit_transferred_build(
        self,
        *,
        plan: StandardComponentBuildPlan,
        inputs: StandardPlanFinalizationInputs,
        evidence: StandardBuildEvidence,
        evidence_reader,
        artifact: Path,
        admission_guard: Callable[[], None] | None = None,
    ) -> StandardBuildOutput:
        """Reopen transferred bytes before publishing local artifact custody."""
        from literate_ai.adapters.qualification_capture import (
            QualificationEvidenceReader,
            verify_qualification_build,
        )

        def require_authority():
            if admission_guard is not None:
                admission_guard()
            validate_standard_build_authority(plan, inputs, now=self.clock())
            if (
                self._plans_by_revision.get(plan.component_revision.uri) != plan
                or self.plan_finalization_inputs(inputs.intent, inputs.authorization)
                != inputs
            ):
                raise LocalStandardLifecycleError(
                    "transferred build differs from retained local authority"
                )

        require_authority()
        if not isinstance(evidence, StandardBuildEvidence):
            raise TypeError("transferred build requires exact Standard evidence")
        if not isinstance(evidence_reader, QualificationEvidenceReader):
            raise TypeError("transferred build requires bounded evidence custody")
        if evidence_reader.read_bytes(evidence.identity) != canonical_json_bytes(
            evidence.to_dict()
        ):
            raise LocalStandardLifecycleError(
                "transferred build evidence record differs"
            )
        verify_qualification_build(evidence_reader, plan=plan, build=evidence)
        if not isinstance(artifact, Path) or not artifact.is_absolute():
            raise LocalStandardLifecycleError(
                "transferred artifact root must be absolute"
            )
        require_safe_directory(artifact)
        root = artifact.resolve(strict=True)
        if not root.is_relative_to(self.object_root.resolve(strict=True)):
            raise LocalStandardLifecycleError(
                "transferred artifact is outside object custody"
            )
        tree = _call_local_tree_identity(root)
        materials = self._provider_materials(inputs.providers, consumer_plan=plan)

        def before_register():
            require_authority()
            if (
                self.source_trees.evidence(plan.request.source_tree_identity).identity
                != evidence.source_custody_identity
                or self._provider_materials(inputs.providers, consumer_plan=plan)
                != materials
            ):
                raise LocalStandardLifecycleError(
                    "transferred build inputs changed during admission"
                )
            if _call_local_tree_identity(root) != tree:
                raise LocalStandardLifecycleError(
                    "transferred artifact changed during admission"
                )
            require_authority()

        return self._cached_build_output(
            plan,
            inputs.providers,
            materials,
            root,
            expected_evidence=evidence,
            before_register=before_register,
        )

    def _cached_build_output(
        self,
        plan: StandardComponentBuildPlan,
        provider_artifacts: tuple[ArtifactExport, ...],
        provider_materials: tuple[dict[str, object], ...],
        artifact: Path,
        *,
        expected_evidence: StandardBuildEvidence | None = None,
        before_register: Callable[[], None] | None = None,
    ) -> StandardBuildOutput:
        if artifact.is_symlink() or not artifact.is_dir():
            raise LocalStandardLifecycleError("cached local artifact is unsafe")
        manifest_path = artifact / _ARTIFACT_MANIFEST
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise LocalStandardLifecycleError("cached local artifact has no manifest")
        manifest_bytes = manifest_path.read_bytes()
        try:
            manifest = json.loads(manifest_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LocalStandardLifecycleError(
                "cached local artifact manifest is invalid"
            ) from exc
        if tuple(item.identity for item in provider_artifacts) != (
            plan.provider_artifact_identities
        ):
            raise LocalStandardLifecycleError(
                "cached build received different provider artifacts"
            )
        if (
            not isinstance(manifest, dict)
            or set(manifest) != {"tree", "provider_materials", "build_observation"}
            or manifest.get("provider_materials") != list(provider_materials)
            or manifest.get("tree")
            != _local_tree_identity(
                artifact, excluded=frozenset({_ARTIFACT_MANIFEST})
            ).uri
        ):
            raise LocalStandardLifecycleError(
                "cached local artifact differs from its exact manifest"
            )
        observation = manifest.get("build_observation")
        if not isinstance(observation, str):
            raise LocalStandardLifecycleError(
                "cached local artifact has no build observation"
            )
        ContentIdentity.parse_uri(observation)
        return self._build_output(
            plan,
            artifact,
            expected_evidence=expected_evidence,
            before_register=before_register,
        )

    def _build_output(
        self,
        plan: StandardComponentBuildPlan,
        artifact: Path,
        *,
        expected_evidence: StandardBuildEvidence | None = None,
        before_register: Callable[[], None] | None = None,
    ) -> StandardBuildOutput:
        artifact_root = artifact.resolve(strict=True)
        exports: list[ArtifactExport] = []
        paths: dict[str, Path] = {}
        blob_paths: dict[str, Path] = {}
        blob_bytes: dict[str, bytes] = {}
        for declaration in plan.manifest.export_declarations:
            export_path = artifact / declaration.export_id
            if export_path.is_symlink() or not export_path.exists():
                raise LocalStandardLifecycleError(
                    "built artifact does not contain its exact declared export file"
                )
            resolved_export = export_path.resolve(strict=True)
            if resolved_export.parent != artifact_root:
                raise LocalStandardLifecycleError(
                    "built artifact does not contain its exact declared export file"
                )
            if export_path.is_file():
                export_bytes = export_path.read_bytes()
            elif export_path.is_dir():
                export_bytes = _directory_export_bytes(export_path)
            else:
                raise LocalStandardLifecycleError(
                    "built artifact export is not a regular file or directory"
                )
            export = ArtifactExport(
                **{
                    name: getattr(declaration, name)
                    for name in (
                        "export_id",
                        "component_revision",
                        "role",
                        "abi_identity",
                        "target_identity",
                        "media_type",
                        "producer_identity",
                        "source_tree_identity",
                        "toolchain_identity",
                        "authorization_identity",
                        "dependency_artifact_identities",
                    )
                },
                blob=BlobRef(
                    hashlib.sha256(export_bytes).hexdigest(),
                    len(export_bytes),
                    media_type=declaration.media_type,
                ),
            )
            paths[export.identity.uri] = artifact
            if export_path.is_file():
                blob_paths[export.blob.identity] = export_path
            else:
                blob_bytes[export.blob.identity] = export_bytes
            exports.append(export)
        export_tuple = tuple(exports)
        planned_export = next(
            item
            for item in export_tuple
            if item.export_id
            == self._contract(plan.component_revision).artifact_export.export_id
        )
        source_custody = self.source_trees.evidence(plan.request.source_tree_identity)
        resolved_path = artifact.joinpath(*Path(_RESOLVED_SBOM).parts)
        if resolved_path.is_symlink() or not resolved_path.is_file():
            raise LocalStandardLifecycleError(
                "built artifact has no resolved CycloneDX SBOM"
            )
        resolved_content = resolved_path.read_bytes()
        resolved_sbom = validate_cyclonedx_bom(
            resolved_content,
            lifecycle=CycloneDxLifecycle.RESOLVED,
            managed_graph=source_custody.managed_graph,
            source_content=source_custody.source_bom_content,
            source_managed_graph=source_custody.managed_graph,
        )
        manifest = json.loads((artifact / _ARTIFACT_MANIFEST).read_bytes())
        build_observation = ContentIdentity.parse_uri(manifest["build_observation"])
        artifact_tree = self._record_evidence(_local_tree_document(artifact))
        artifact_custody = self._record_evidence(
            {
                "schema": "literate-ai/local-artifact-custody@1",
                "build_plan_identity": plan.identity.uri,
                "artifact_tree_identity": artifact_tree.uri,
                "export_identities": [item.identity.uri for item in export_tuple],
            }
        )
        evidence = StandardBuildEvidence(
            component_revision=plan.component_revision,
            build_plan_identity=plan.identity,
            source_tree_identity=plan.request.source_tree_identity,
            source_custody_identity=source_custody.identity,
            source_sbom=source_custody.source_bom,
            resolved_sbom=resolved_sbom,
            exports=export_tuple,
            resolved_sbom_export_identities=tuple(
                item.identity for item in export_tuple
            ),
            build_observation_identity=build_observation,
            artifact_custody_identity=artifact_custody,
        )
        if expected_evidence is not None and evidence != expected_evidence:
            raise LocalStandardLifecycleError(
                "transferred build differs from exact expected evidence"
            )
        if self._evidence_recorder is not None:
            # Preserve validated raw payloads under their existing byte identities.
            # JSON reserialization would change SBOM or generated-suite identity.
            for payload, expected in (
                (
                    source_custody.source_bom_content,
                    source_custody.source_bom.bom_identity,
                ),
                (resolved_content, resolved_sbom.bom_identity),
                (
                    source_custody.generated_test_suite_content,
                    ContentIdentity.parse_uri(
                        source_custody.generated_test_suite.content_identity
                    ),
                ),
            ):
                if self._evidence_recorder.remember_bytes(payload) != expected:
                    raise LocalStandardLifecycleError(
                        "retained source evidence differs from its custody identity"
                    )
            for document in (
                source_custody.identity_document(),
                source_custody.candidate.to_dict(),
                source_custody.managed_graph.to_dict(),
                plan.to_dict(),
                evidence.to_dict(),
            ):
                self._record_evidence(document)
        output = StandardBuildOutput(export_tuple, evidence.identity, evidence)
        if before_register is not None:
            before_register()
        self._artifact_paths.update(paths)
        self._artifact_blob_paths.update(blob_paths)
        self._artifact_blob_bytes.update(blob_bytes)
        self._exports_by_identity.update({item.identity.uri: item for item in exports})
        self._planned_exports[plan.component_revision.uri] = planned_export
        self._build_observations[str(artifact_root)] = build_observation
        self._build_evidence[evidence.identity.uri] = evidence
        return output

    def read_artifact_blob(self, reference: BlobRef) -> bytes:
        """Read one immutable compiled export under its verified BlobRef custody."""

        if not isinstance(reference, BlobRef):
            raise TypeError("reference must be a BlobRef")
        content = self._artifact_blob_bytes.get(reference.identity)
        if content is not None:
            if (
                len(content) != reference.size
                or hashlib.sha256(content).hexdigest() != reference.digest
            ):
                raise LocalStandardLifecycleError(
                    "artifact blob changed after admission"
                )
            return content
        try:
            path = self._artifact_blob_paths[reference.identity]
        except KeyError as exc:
            raise LocalStandardLifecycleError(
                "artifact blob is not in local custody"
            ) from exc
        if path.is_symlink() or not path.is_file():
            raise LocalStandardLifecycleError("artifact blob custody path is unsafe")
        content = path.read_bytes()
        if (
            len(content) != reference.size
            or hashlib.sha256(content).hexdigest() != reference.digest
        ):
            raise LocalStandardLifecycleError("artifact blob changed after admission")
        return content

    def resolved_sbom_content(self, evidence: StandardBuildEvidence) -> bytes:
        """Return revalidated resolved CycloneDX bytes for exact build evidence."""

        if not isinstance(evidence, StandardBuildEvidence):
            raise TypeError("evidence must be StandardBuildEvidence")
        if self._build_evidence.get(evidence.identity.uri) != evidence:
            raise LocalStandardLifecycleError(
                "resolved SBOM has no exact local build-evidence custody"
            )
        try:
            roots = {
                self._artifact_paths[item.uri].resolve(strict=True)
                for item in evidence.export_identities
            }
        except (KeyError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "resolved SBOM artifact custody is unavailable"
            ) from exc
        if len(roots) != 1:
            raise LocalStandardLifecycleError(
                "resolved SBOM exports do not share one artifact custody root"
            )
        root = roots.pop()
        path = root.joinpath(*Path(_RESOLVED_SBOM).parts)
        if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path:
            raise LocalStandardLifecycleError("resolved SBOM is missing or redirected")
        content = path.read_bytes()
        source_custody = self.source_trees.evidence(evidence.source_tree_identity)
        binding = validate_cyclonedx_bom(
            content,
            lifecycle=CycloneDxLifecycle.RESOLVED,
            managed_graph=source_custody.managed_graph,
            source_content=source_custody.source_bom_content,
            source_managed_graph=source_custody.managed_graph,
        )
        if binding != evidence.resolved_sbom:
            raise LocalStandardLifecycleError(
                "resolved SBOM bytes differ from exact build evidence"
            )
        return content

    def source_sbom_content(self, evidence: StandardBuildEvidence) -> bytes:
        """Return revalidated source CycloneDX bytes for exact build evidence."""

        if not isinstance(evidence, StandardBuildEvidence):
            raise TypeError("evidence must be StandardBuildEvidence")
        if self._build_evidence.get(evidence.identity.uri) != evidence:
            raise LocalStandardLifecycleError(
                "source SBOM has no exact local build-evidence custody"
            )
        source_custody = self.source_trees.evidence(evidence.source_tree_identity)
        if source_custody.source_bom != evidence.source_sbom:
            raise LocalStandardLifecycleError(
                "source SBOM bytes differ from exact build evidence"
            )
        return source_custody.source_bom_content

    def build_cache_report(self) -> dict[str, object]:
        return {
            "schema": "literate-ai/local-standard-build-cache-report@1",
            "root": str(self.object_root),
            "hits": self.build_cache_hits,
            "misses": self.build_cache_misses,
            "hit_seconds": round(self.build_cache_hit_seconds, 6),
            "build_seconds": round(self.build_seconds, 6),
        }

    def artifact_path(self, export: ArtifactExport) -> Path:
        """Resolve one exact built export without exposing mutable adapter maps."""

        if not isinstance(export, ArtifactExport):
            raise TypeError("export must be an ArtifactExport")
        try:
            root = self._artifact_paths[export.identity.uri].resolve(strict=True)
        except (KeyError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "built export artifact is unavailable"
            ) from exc
        target = (root / export.export_id).resolve(strict=True)
        if root != target and root not in target.parents:
            raise LocalStandardLifecycleError("built export path escaped custody")
        return target

    def execution_command(
        self,
        plan: StandardComponentBuildPlan,
        exports: tuple[ArtifactExport, ...],
        *,
        entrypoint_identity: ContentIdentity | None = None,
    ) -> LocalResolvedExecutionCommand:
        """Resolve the accepted export's ordinary product invocation prefix."""
        self._require_command_phase(ComponentCommandPhase.EXECUTE)

        if not isinstance(plan, StandardComponentBuildPlan):
            raise TypeError("plan must be a StandardComponentBuildPlan")
        if not exports:
            raise LocalStandardLifecycleError(
                "execution command requires at least one built export"
            )
        contract = self._contract(plan.component_revision)
        entrypoint_contract = contract.entrypoint_command_contract(entrypoint_identity)
        expected_export_ids = {
            item.artifact_export.export_id
            for item in contract.entrypoint_command_contracts()
        }
        exports_by_id = {item.export_id: item for item in exports}
        if set(exports_by_id) != expected_export_ids:
            raise LocalStandardLifecycleError(
                "execution command requires every and only declared export"
            )
        providers = self._intent_artifacts_for_plan(plan)
        try:
            selected_export = exports_by_id[
                entrypoint_contract.artifact_export.export_id
            ]
            artifact_root = self._artifact_paths[selected_export.identity.uri].resolve(
                strict=True
            )
        except (KeyError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "execution command artifact custody is unavailable"
            ) from exc
        source = self.source_trees.resolve(plan.request.source_tree_identity)
        argv = self._locked_argv(
            contract,
            ComponentCommandPhase.EXECUTE,
            source_root=source,
            object_root=artifact_root,
            artifact_root=artifact_root,
            export_path=(artifact_root / entrypoint_contract.artifact_export.export_id),
            providers=providers,
            entrypoint_contract=(
                entrypoint_contract if contract.is_multi_entrypoint else None
            ),
        )
        if argv and argv[-1] == LITAI_SMOKE_MODE_FLAG:
            argv = argv[:-1]
        return LocalResolvedExecutionCommand(
            argv,
            artifact_root,
            tuple(sorted(self._provider_environment_values(providers).items())),
        )
