"""Local immutable generated-source cache for fast iterative rebuilds.

This cache is deliberately non-authoritative.  A hit skips one coding-CLI call, then
the normal lifecycle re-indexes, validates, classifies, builds, tests, executes, and
accepts the materialized tree again.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path

from literate_ai._cache_lock import (
    CacheLockError,
    cache_lock_path,
    exclusive_cache_lock,
)
from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    ensure_safe_directory,
    path_is_link_or_reparse,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai.adapters.dependencies import validate_cyclonedx_bom
from literate_ai.adapters.intelligence import generated_source_tree_identity
from literate_ai.adapters.models.coding_cli import (
    CodingCliGeneration,
    CodingCliSourceGenerator,
    GenerationRecipe,
    _acceptance_argument_vectors,
    _acceptance_result_shape,
    _coding_cli_environment,
    _coding_cli_runtime_state,
    _planned_generation_prompt,
    _requested_route_digests,
    _requested_stage_ids,
    _require_recipe_authority_sbom,
    validate_cpp_bazel_rule_attributes,
    validate_javascript_generation_handoff,
    validate_make_language_tool_quoting,
    validate_rust_bazel_source_closure,
)
from literate_ai.application.models import GenerationExecutionPlan
from literate_ai.cache_directories import (
    CacheDirectoryError,
    ensure_cache_directory,
    require_cache_directory_current,
)
from literate_ai.contracts import (
    CYCLONEDX_SOURCE_SBOM_PATH,
    LEGACY_LITERATE_COMPONENT_COMPOSITION_IDENTITY_PROPERTY,
    LITERATE_RESOLVED_GRAPH_IDENTITY_PROPERTY,
    ContentIdentity,
    CycloneDxLifecycle,
    SourceCacheModelBinding,
    SourceDerivationCacheKey,
    canonical_identity,
    canonical_json_bytes,
    source_cache_model_selector,
)
from literate_ai.contracts.executable_components.context_journal import (
    ComponentContextBenchmarkRecord,
    ForwardGenerationContextCacheReport,
)
from literate_ai.contracts.model_scopes import (
    RETAINED_SOURCE_NO_MODEL_SELECTOR,
    RETAINED_SOURCE_PROVIDER,
)
from literate_ai.contracts.paths import canonical_relative_posix_paths
from literate_ai.generated_tests import (
    GENERATED_TEST_SUITE_PATH,
    validate_generated_test_suite,
)

_SCHEMA = "literate-ai/local-generated-source-cache-entry@1"
_MANIFEST = ".litai-generated-source.json"
_PROMPT = ".litai-generation-prompt.md"
_NON_REUSABLE_STAGE_PLAN_FIELDS = frozenset(
    {
        # Whole-project review authority belongs to the exact coding transaction and
        # its provenance, but is broader than one target's source semantics.  The
        # target's Component revision, generation plan/key, recipe, context, direct
        # interfaces, and bounded prompt below already close over its effective
        # authority, including repository lineage through the Component lock.  Keeping
        # this aggregate here made an unrelated receipt-policy or sibling-catalog edit
        # invalidate accepted source and needlessly invoke the model again.
        "project_authority_identity",
        "source_generation_request_identity",
        "workspace_allocation_identity",
    }
)


_NON_REUSABLE_NODE_STAGE_PLAN_FIELDS = frozenset(
    {
        *_NON_REUSABLE_STAGE_PLAN_FIELDS,
        # ComponentGenerationPlan binds component_graph_identity (whole-graph
        # ComponentLock.identity), ContextManifest segment 0 hashes the envelope
        # carrying whole-lock custody tokens, and recipe_identity hashes
        # component_lock_identity. Per-node accepted-source lookup binds
        # generation_key_identity, node_recipe_identity, and the normalized
        # bounded prompt instead so editing sibling Component A never invalidates
        # unchanged sibling Component B.
        "component_generation_plan_identity",
        "context_manifest_identity",
        "recipe_identity",
    }
)


def _normalize_lock_custody_text(text: str, recipe: GenerationRecipe) -> str:
    """Replace whole-graph lock custody tokens while preserving all node semantics."""

    normalized = text.replace(recipe.identity, recipe.node_recipe_identity)
    lock_uri = recipe.component_lock_identity.uri
    lock_digest = recipe.component_lock_identity.digest
    normalized = normalized.replace(lock_uri, "<component-lock-custody>")
    normalized = normalized.replace(lock_digest, "<component-lock-custody-digest>")
    return normalized


def _normalize_lock_custody_bytes(content: bytes, recipe: GenerationRecipe) -> bytes:
    """Byte-level equivalent of ``_normalize_lock_custody_text``."""

    normalized = content.replace(
        recipe.identity.encode("ascii"),
        recipe.node_recipe_identity.encode("ascii"),
    )
    normalized = normalized.replace(
        recipe.component_lock_identity.uri.encode("ascii"),
        b"<component-lock-custody>",
    )
    normalized = normalized.replace(
        recipe.component_lock_identity.digest.encode("ascii"),
        b"<component-lock-custody-digest>",
    )
    return normalized


def _node_execution_plan_identity(
    execution_plan: GenerationExecutionPlan,
    recipe: GenerationRecipe,
) -> ContentIdentity:
    """Compute a lock-independent execution-plan identity for per-node cache lookup."""

    plan_dict = execution_plan.to_dict()
    stages = plan_dict.get("model_stages")
    if isinstance(stages, list) and len(stages) == len(execution_plan.model_stages):
        normalized_stages = []
        for stage, stage_dict in zip(execution_plan.model_stages, stages, strict=True):
            normalized_instructions = _normalize_lock_custody_text(
                stage.instructions, recipe
            )
            normalized_stages.append(
                {
                    **stage_dict,
                    "instructions_digest": canonical_identity(
                        normalized_instructions
                    ).uri,
                }
            )
        plan_dict["model_stages"] = normalized_stages
    return canonical_identity(plan_dict)


def _is_node_scoped(stage_request: Mapping[str, object]) -> bool:
    prior = stage_request.get("prior_stage_outputs")
    plan = prior.get("plan") if isinstance(prior, Mapping) else None
    return isinstance(plan, Mapping) and "generation_key_identity" in plan


def _accepted_source_semantics_identity(
    stage_request: Mapping[str, object],
    *,
    bounded_prompt: bytes | None,
    recipe: GenerationRecipe | None = None,
) -> ContentIdentity:
    """Identify source-affecting stage input without session transaction custody."""

    semantic_request = json.loads(canonical_json_bytes(dict(stage_request)))
    if not isinstance(semantic_request, dict):
        raise GeneratedSourceCacheError(
            "accepted-source stage request must be a canonical object"
        )
    # This field is the digest of the unsanitized request and therefore carries the
    # transaction identities removed below. The sanitized object is hashed again.
    semantic_request.pop("input_identity", None)
    prior = semantic_request.get("prior_stage_outputs", {})
    if not isinstance(prior, dict):
        raise GeneratedSourceCacheError(
            "accepted-source stage outputs must be a canonical object"
        )
    plan = prior.get("plan")
    is_node_scoped = _is_node_scoped(semantic_request)
    if isinstance(plan, dict):
        stripped = (
            _NON_REUSABLE_NODE_STAGE_PLAN_FIELDS
            if is_node_scoped
            else _NON_REUSABLE_STAGE_PLAN_FIELDS
        )
        filtered = {key: value for key, value in plan.items() if key not in stripped}
        if is_node_scoped and recipe is not None:
            filtered["node_recipe_identity"] = recipe.node_recipe_identity
        prior["plan"] = filtered
    semantic_request["prior_stage_outputs"] = prior
    if bounded_prompt is None:
        prompt_identity = None
    else:
        normalized_prompt = (
            _normalize_lock_custody_bytes(bounded_prompt, recipe)
            if is_node_scoped and recipe is not None
            else bounded_prompt
        )
        prompt_identity = "sha256:" + hashlib.sha256(normalized_prompt).hexdigest()
    return canonical_identity(
        {
            "schema": "literate-ai/accepted-source-request-semantics@2",
            "stage_request": semantic_request,
            "bounded_prompt_identity": prompt_identity,
        }
    )


class GeneratedSourceCacheError(RuntimeError):
    """A local generated-source entry is malformed, stale, or unsafe."""


class CachedCodingCliSourceGenerator:
    """Cache exact coding-CLI results while preserving current lifecycle evidence."""

    def __init__(
        self,
        delegate: CodingCliSourceGenerator,
        *,
        cache_root: Path,
        project_root: Path,
        force_regeneration: bool = False,
        source_only: bool = False,
    ) -> None:
        if not isinstance(delegate, CodingCliSourceGenerator):
            raise TypeError("generated-source cache requires CodingCliSourceGenerator")
        self.delegate = delegate
        self.selection = delegate.selection
        self.project_root = Path(project_root).resolve(strict=True)
        if not isinstance(force_regeneration, bool) or not isinstance(
            source_only, bool
        ):
            raise TypeError("generated-source cache controls must be boolean")
        self.force_regeneration = force_regeneration
        self.source_only = source_only
        exact_entries = Path("sources") / "sha256"
        entries = Path("source-only") / "sha256" if source_only else exact_entries
        self.cache_root = ensure_cache_directory(
            cache_root,
            kind="generated-source",
            project_root=project_root,
            required_subdirectories=(exact_entries, entries, Path("staging")),
        )
        self.entries = self.cache_root / entries
        self.hits = 0
        self.misses = 0
        self.hit_seconds = 0.0
        self.generation_seconds = 0.0
        self._state_lock = threading.Lock()
        self._pending: dict[
            int,
            tuple[
                Path,
                SourceDerivationCacheKey,
                str,
                CodingCliGeneration,
                ContentIdentity,
            ],
        ] = {}

    def restore_source_only(
        self,
        recipe: GenerationRecipe,
        *,
        output_root: Path,
        execution_plan: GenerationExecutionPlan,
        stage_request: Mapping[str, object],
        bounded_prompt: bytes,
    ) -> CodingCliGeneration | None:
        """Restore validated source bytes, not acceptance evidence."""
        if (
            not self.source_only
            or self.force_regeneration
            or not getattr(self.delegate, "cacheable", True)
        ):
            return None
        key, prompt = self._key(
            recipe, execution_plan, stage_request, bounded_prompt=bounded_prompt
        )
        entry = self.entries / key.accepted_source_lookup_identity.digest
        if not entry.exists() and not path_is_link_or_reparse(entry):
            return None
        started = time.monotonic()
        generated = self._load(
            entry,
            key=key,
            prompt=prompt,
            recipe=recipe,
            output_root=output_root,
            execution_plan=execution_plan,
            stage_request=stage_request,
        )
        with self._state_lock:
            self.hits += 1
            self.hit_seconds += time.monotonic() - started
        return generated

    def planned_request_identity(self, *args, **kwargs):
        return self.delegate.planned_request_identity(*args, **kwargs)

    def derivation_cache_key(
        self,
        recipe: GenerationRecipe,
        *,
        execution_plan: GenerationExecutionPlan,
        stage_request: Mapping[str, object],
        bounded_prompt: bytes | None = None,
    ) -> SourceDerivationCacheKey:
        """Return the exact predictable key used by this generator invocation."""

        key, _prompt = self._key(
            recipe, execution_plan, stage_request, bounded_prompt=bounded_prompt
        )
        return key

    def generate(
        self,
        recipe: GenerationRecipe,
        *,
        output_root: Path,
        execution_plan: GenerationExecutionPlan | None = None,
        stage_request: Mapping[str, object] | None = None,
        bounded_prompt: bytes | None = None,
    ) -> CodingCliGeneration:
        if execution_plan is None or stage_request is None:
            if bounded_prompt is not None:
                raise ValueError(
                    "a cached bounded prompt requires an exact execution plan and stage"
                )
            started = time.monotonic()
            generated = self.delegate.generate(
                recipe,
                output_root=output_root,
                execution_plan=execution_plan,
                stage_request=stage_request,
            )
            with self._state_lock:
                self.generation_seconds += time.monotonic() - started
                self.misses += 1
            return generated

        key, prompt = self._key(
            recipe, execution_plan, stage_request, bounded_prompt=bounded_prompt
        )
        entry = self.entries / (
            key.accepted_source_lookup_identity.digest
            if self.source_only
            else key.identity.digest
        )
        started = time.monotonic()
        cacheable = getattr(self.delegate, "cacheable", True)
        # Source-only reuse is admitted separately by the scheduler, which may have
        # explicitly invalidated this node. A runner call always generates afresh.
        if (
            not self.source_only
            and entry.exists()
            and not self.force_regeneration
            and cacheable
        ):
            generated = self._load(
                entry,
                key=key,
                prompt=prompt,
                recipe=recipe,
                output_root=output_root,
                execution_plan=execution_plan,
                stage_request=stage_request,
            )
            with self._state_lock:
                self.hits += 1
                self.hit_seconds += time.monotonic() - started
            return generated

        generated = self.delegate.generate(
            recipe,
            output_root=output_root,
            execution_plan=execution_plan,
            stage_request=stage_request,
            bounded_prompt=bounded_prompt,
        )
        # Forced work bypasses a valid local entry without mutating it.  A fresh
        # result may still seed an empty key after the outer lifecycle accepts it.
        with self._state_lock:
            if cacheable and not entry.exists():
                self._pending[id(generated)] = (
                    entry,
                    key,
                    prompt,
                    generated,
                    recipe.component_lock_identity,
                )
            self.misses += 1
            self.generation_seconds += time.monotonic() - started
        return generated

    def accept(self, generation: CodingCliGeneration) -> None:
        """Publish one fresh result only after the caller completed acceptance."""
        if self.source_only:
            raise GeneratedSourceCacheError(
                "source-only cache cannot publish acceptance"
            )
        self._publish_pending(generation)

    def remember_validated_source(self, generation: CodingCliGeneration) -> None:
        """Store an unaccepted candidate in the isolated source-only namespace."""
        if not self.source_only:
            raise GeneratedSourceCacheError("source-only cache was not configured")
        self._publish_pending(generation)

    def _publish_pending(self, generation: CodingCliGeneration) -> None:
        with self._state_lock:
            pending = self._pending.pop(id(generation), None)
        if pending is None:
            return
        entry, key, prompt, expected, lock_identity = pending
        if generation is not expected:
            raise GeneratedSourceCacheError("cache generation object changed")
        self._publish(
            entry,
            key=key,
            prompt=prompt,
            generation=generation,
            lock_identity=lock_identity,
        )

    def report(
        self,
        *,
        context_report: ForwardGenerationContextCacheReport | None = None,
        context_benchmarks: tuple[ComponentContextBenchmarkRecord, ...] = (),
        context_prompt_journal_identities: tuple[ContentIdentity, ...] = (),
    ) -> dict[str, object]:
        if context_report is None and (
            context_benchmarks or context_prompt_journal_identities
        ):
            raise GeneratedSourceCacheError(
                "context cache report is required with context projections"
            )
        if (
            context_report is not None
            and len(
                {
                    len(context_report.entries),
                    len(context_benchmarks),
                    len(context_prompt_journal_identities),
                }
            )
            != 1
        ):
            raise GeneratedSourceCacheError(
                "context cache projections must cover the same Component set"
            )
        with self._state_lock:
            return {
                "schema": "literate-ai/local-generated-source-cache-report@2",
                "root": str(self.cache_root),
                "hits": self.hits,
                "misses": self.misses,
                "hit_seconds": round(self.hit_seconds, 6),
                "generation_seconds": round(self.generation_seconds, 6),
                "component_context": (
                    None if context_report is None else context_report.to_dict()
                ),
                "context_benchmarks": [item.to_dict() for item in context_benchmarks],
                "context_prompt_journal_identities": [
                    item.to_dict() for item in context_prompt_journal_identities
                ],
            }

    def _key(
        self,
        recipe: GenerationRecipe,
        execution_plan: GenerationExecutionPlan,
        stage_request: Mapping[str, object],
        *,
        bounded_prompt: bytes | None = None,
    ) -> tuple[SourceDerivationCacheKey, str]:
        self.selection.require_unchanged()
        prompt = _planned_generation_prompt(
            recipe,
            execution_plan,
            stage_request,
            self.selection,
            bounded_prompt=bounded_prompt,
        )
        request_identity = canonical_identity(prompt)
        planned = self.delegate.planned_request_identity(
            recipe,
            execution_plan=execution_plan,
            stage_request=stage_request,
            bounded_prompt=bounded_prompt,
        )
        if planned != request_identity:
            raise GeneratedSourceCacheError(
                "coding-CLI planned request changed during cache-key construction"
            )
        node_scoped = _is_node_scoped(stage_request)
        if self.source_only and (not node_scoped or bounded_prompt is None):
            raise GeneratedSourceCacheError("source-only cache requires a bounded node")
        key = SourceDerivationCacheKey(
            recipe_identity=ContentIdentity.parse_uri(recipe.identity),
            execution_plan_identity=execution_plan.identity,
            coding_cli_tool_binding_identity=ContentIdentity.parse_uri(
                self.selection.tool_binding_identity
            ),
            model_binding=SourceCacheModelBinding(
                self.selection.name,
                RETAINED_SOURCE_NO_MODEL_SELECTOR
                if self.selection.name == RETAINED_SOURCE_PROVIDER
                else source_cache_model_selector(recipe.model_for(self.selection.name)),
            ),
            request_identity=request_identity,
            source_semantics_identity=_accepted_source_semantics_identity(
                stage_request,
                bounded_prompt=bounded_prompt,
                recipe=recipe,
            ),
            node_recipe_identity=(
                ContentIdentity.parse_uri(recipe.node_recipe_identity)
                if node_scoped
                else None
            ),
            node_execution_plan_identity=(
                _node_execution_plan_identity(execution_plan, recipe)
                if node_scoped
                else None
            ),
        )
        return key, prompt

    def _publish(
        self,
        destination: Path,
        *,
        key: SourceDerivationCacheKey,
        prompt: str,
        generation: CodingCliGeneration,
        lock_identity: ContentIdentity,
    ) -> None:
        root_lock = cache_lock_path(
            self.project_root, self.cache_root, "lifecycle.lock"
        )
        try:
            with exclusive_cache_lock(root_lock):
                require_cache_directory_current(
                    self.cache_root,
                    kind="generated-source",
                    project_root=self.project_root,
                )
                self._publish_locked(
                    destination,
                    key=key,
                    prompt=prompt,
                    generation=generation,
                    lock_identity=lock_identity,
                )
        except (CacheLockError, CacheDirectoryError) as exc:
            raise GeneratedSourceCacheError(
                "generated-source cache publication lock is unavailable"
            ) from exc

    def _publish_locked(
        self,
        destination: Path,
        *,
        key: SourceDerivationCacheKey,
        prompt: str,
        generation: CodingCliGeneration,
        lock_identity: ContentIdentity,
    ) -> None:
        files = {
            path: content.encode("utf-8") for path, content in generation.files.items()
        }
        source_tree_identity = generated_source_tree_identity(files)
        records = [
            {
                "path": path,
                "size": len(content),
                "identity": "sha256:" + hashlib.sha256(content).hexdigest(),
            }
            for path, content in sorted(files.items())
        ]
        manifest = {
            "schema": _SCHEMA,
            "cache_key": key.to_dict(),
            "source_tree_identity": source_tree_identity,
            "files": records,
            "prompt_identity": canonical_identity(prompt).uri,
            "generation": {
                "generation_mode": generation.generation_mode,
                "generated_test_suite_identity": (
                    generation.generated_test_suite_identity
                ),
                "requested_model_stages": list(generation.requested_model_stages),
                "requested_route_decision_digests": list(
                    generation.requested_route_decision_digests
                ),
                "environment_keys": list(generation.environment_keys),
                "source_intelligence_status": (generation.source_intelligence_status),
                "source_intelligence_reason_code": (
                    generation.source_intelligence_reason_code
                ),
            },
        }
        if self.source_only:
            manifest["component_lock_identity"] = lock_identity.uri
        try:
            ensure_safe_directory(self.cache_root / "staging")
            ensure_safe_directory(destination.parent)
        except UnsafeFilesystemPathError as exc:
            raise GeneratedSourceCacheError(
                "generated-source cache publication path is unsafe"
            ) from exc
        staging = Path(
            tempfile.mkdtemp(prefix="source-", dir=self.cache_root / "staging")
        )
        try:
            for path, content in sorted(files.items()):
                target = staging.joinpath(*path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
            (staging / _PROMPT).write_text(prompt, encoding="utf-8", newline="\n")
            (staging / _MANIFEST).write_bytes(canonical_json_bytes(manifest))
            self._verify_entry(staging, key=key, prompt=prompt)
            lock_path = cache_lock_path(
                self.project_root,
                self.cache_root,
                "generated-source",
                f"{destination.name}.lock",
            )
            try:
                with exclusive_cache_lock(lock_path):
                    if destination.exists() or path_is_link_or_reparse(destination):
                        self._verify_entry(
                            destination,
                            key=key,
                            prompt=prompt,
                            allow_node_match=self.source_only,
                        )
                        shutil.rmtree(staging)
                    else:
                        os.replace(staging, destination)
            except CacheLockError as exc:
                raise GeneratedSourceCacheError(
                    "generated-source cache publication lock is unavailable"
                ) from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    def _load(
        self,
        entry: Path,
        *,
        key: SourceDerivationCacheKey,
        prompt: str,
        recipe: GenerationRecipe,
        output_root: Path,
        execution_plan: GenerationExecutionPlan,
        stage_request: Mapping[str, object],
    ) -> CodingCliGeneration:
        manifest, files = self._verify_entry(
            entry, key=key, prompt=prompt, allow_node_match=self.source_only
        )
        stored_key = SourceDerivationCacheKey.from_dict(manifest["cache_key"])
        generation = manifest.get("generation")
        if not isinstance(generation, dict):
            raise GeneratedSourceCacheError(
                "generated-source cache provenance is missing"
            )
        expected_stages = _requested_stage_ids(execution_plan, stage_request)
        expected_routes = _requested_route_digests(execution_plan, stage_request)
        old_suite = _validate_suite(files, recipe, stored_key.recipe_identity.uri)
        if (
            generation.get("generation_mode") != old_suite.generation_mode
            or generation.get("generated_test_suite_identity")
            != old_suite.content_identity
            or generation.get("requested_model_stages") != list(expected_stages)
            or generation.get("requested_route_decision_digests")
            != list(expected_routes)
        ):
            raise GeneratedSourceCacheError(
                "generated-source cache provenance differs from the current plan"
            )
        suite = old_suite
        if self.source_only:
            old_lock = ContentIdentity.parse_uri(
                str(manifest.get("component_lock_identity"))
            )
            if (
                stored_key.recipe_identity != key.recipe_identity
                or old_lock != recipe.component_lock_identity
            ):
                _rebind_source_metadata(files, recipe, old_lock)
                suite = _validate_suite(files, recipe, recipe.identity)
            _require_recipe_authority_sbom(files[CYCLONEDX_SOURCE_SBOM_PATH], recipe)
        source_sbom = validate_cyclonedx_bom(
            files[CYCLONEDX_SOURCE_SBOM_PATH],
            lifecycle=CycloneDxLifecycle.SOURCE,
            managed_graph=recipe.managed_sbom_graph,
        )
        supplied_root = Path(output_root)
        if path_is_link_or_reparse(supplied_root):
            raise GeneratedSourceCacheError(
                "generated-source cache output root cannot be a link or reparse point"
            )
        root = supplied_root.resolve()
        if self.source_only and root != supplied_root:
            raise GeneratedSourceCacheError(
                "source-only cache output root cannot be redirected"
            )
        if path_is_link_or_reparse(root) or (
            root.exists() and (not root.is_dir() or any(root.iterdir()))
        ):
            raise GeneratedSourceCacheError(
                "generated-source cache output root must be new or empty"
            )
        root.mkdir(parents=True, exist_ok=True)
        require_safe_directory(root)
        for path, content in files.items():
            target = root.joinpath(*path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
        text_files = {path: content.decode("utf-8") for path, content in files.items()}
        if self.source_only:
            if (
                self.delegate._collect(root, recipe.all_required_entrypoints)
                != text_files
            ):
                raise GeneratedSourceCacheError("restored source workspace changed")
            validate_cpp_bazel_rule_attributes(text_files)
            validate_javascript_generation_handoff(text_files)
            validate_make_language_tool_quoting(text_files)
            validate_rust_bazel_source_closure(text_files)
        source_tree_identity = generated_source_tree_identity(files)
        provider = self.delegate.source_intelligence_provider
        source_intelligence = None
        status = self.delegate.source_intelligence_mode
        reason = None
        if provider is not None:
            source_intelligence = provider.index(
                root,
                files,
                source_tree_identity=source_tree_identity,
            )
            source_intelligence = provider.verify(root, files, source_intelligence)
            status = "current"
        elif status == "preferred":
            status = "unavailable"
            reason = "coding_cli.source_intelligence_provider_unsupported"
        elif status == "off":
            status = "off"

        model = recipe.model_for(self.selection.name)
        # Cache hits reconstruct current invocation metadata without launching a
        # child. Own the same private provider state while constructing argv.
        with _coding_cli_runtime_state(self.selection, workspace=root) as runtime:
            command = tuple(self.delegate._command(root, model, runtime_state=runtime))
        process_environment = _coding_cli_environment(
            self.delegate.environment,
            self.selection,
            workspace=root,
        )
        self.selection.require_unchanged()
        return CodingCliGeneration(
            files=text_files,
            coding_cli=self.selection.name,
            executable=self.selection.executable,
            model=model,
            recipe_identity=recipe.identity,
            command=command,
            request_identity=key.request_identity.uri,
            execution_plan_identity=execution_plan.identity.uri,
            requested_model_stages=expected_stages,
            requested_route_decision_digests=expected_routes,
            executable_identity=self.selection.executable_identity,
            command_identity=canonical_identity(command).uri,
            coding_cli_selection_identity=self.selection.identity,
            isolation_profile=self.selection.isolation.profile,
            hermetic=self.selection.isolation.hermetic,
            environment_keys=tuple(sorted(process_environment)),
            generation_mode=suite.generation_mode,
            generated_test_suite_identity=suite.content_identity,
            source_intelligence=source_intelligence,
            coding_cli_tool_binding_identity=self.selection.tool_binding_identity,
            source_sbom=source_sbom,
            source_intelligence_status=status,
            source_intelligence_reason_code=reason,
        )

    def _verify_entry(
        self,
        entry: Path,
        *,
        key: SourceDerivationCacheKey,
        prompt: str,
        allow_node_match: bool = False,
    ) -> tuple[dict[str, object], dict[str, bytes]]:
        try:
            require_safe_directory(entry)
        except UnsafeFilesystemPathError as exc:
            raise GeneratedSourceCacheError(
                "generated-source cache entry is unsafe"
            ) from exc
        if path_is_link_or_reparse(entry) or not entry.is_dir():
            raise GeneratedSourceCacheError("generated-source cache entry is unsafe")
        manifest_path = entry / _MANIFEST
        prompt_path = entry / _PROMPT
        if any(path_is_link_or_reparse(path) for path in (manifest_path, prompt_path)):
            raise GeneratedSourceCacheError("generated-source cache metadata is unsafe")
        try:
            manifest_metadata = manifest_path.lstat()
            prompt_metadata = prompt_path.lstat()
            if not all(
                stat.S_ISREG(metadata.st_mode)
                for metadata in (manifest_metadata, prompt_metadata)
            ):
                raise GeneratedSourceCacheError(
                    "generated-source cache metadata is unsafe"
                )
            manifest_bytes = _read_unchanged_cache_file(
                manifest_path, manifest_metadata
            )
            prompt_bytes = _read_unchanged_cache_file(prompt_path, prompt_metadata)
            prompt_text = prompt_bytes.decode("utf-8")
            manifest = json.loads(manifest_bytes)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GeneratedSourceCacheError(
                "generated-source cache manifest is invalid"
            ) from exc
        if not isinstance(manifest, dict) or manifest.get("schema") != _SCHEMA:
            raise GeneratedSourceCacheError(
                "generated-source cache manifest is invalid"
            )
        stored_key = SourceDerivationCacheKey.from_dict(manifest.get("cache_key"))
        prompt_identity = canonical_identity(prompt_text)
        if (
            manifest.get("prompt_identity") != prompt_identity.uri
            or stored_key.request_identity != prompt_identity
            or (
                stored_key.accepted_source_lookup != key.accepted_source_lookup
                if allow_node_match
                else stored_key != key or prompt_text != prompt
            )
        ):
            raise GeneratedSourceCacheError(
                "generated-source cache entry does not match its derivation"
            )
        raw_records = manifest.get("files")
        if not isinstance(raw_records, list) or not raw_records:
            raise GeneratedSourceCacheError("generated-source cache has no files")
        expected: dict[str, tuple[int, str]] = {}
        for item in raw_records:
            if (
                not isinstance(item, dict)
                or set(item) != {"path", "size", "identity"}
                or not isinstance(item.get("path"), str)
                or not str(item["path"]).startswith("source/")
                or ".." in str(item["path"]).split("/")
                or type(item.get("size")) is not int
                or not isinstance(item.get("identity"), str)
            ):
                raise GeneratedSourceCacheError(
                    "generated-source cache file record is invalid"
                )
            path = str(item["path"])
            if path in expected:
                raise GeneratedSourceCacheError(
                    "generated-source cache repeats a file path"
                )
            expected[path] = (int(item["size"]), str(item["identity"]))
        canonical_relative_posix_paths(
            expected, label="generated-source cache file path"
        )
        files: dict[str, bytes] = {}
        actual_metadata = {_MANIFEST, _PROMPT}
        for path, metadata in _cache_entry_files(entry):
            relative = path.relative_to(entry).as_posix()
            if relative in actual_metadata:
                expected_metadata = (
                    manifest_bytes if relative == _MANIFEST else prompt_bytes
                )
                if _read_unchanged_cache_file(path, metadata) != expected_metadata:
                    raise GeneratedSourceCacheError(
                        "generated-source cache metadata changed"
                    )
                continue
            if relative not in expected:
                raise GeneratedSourceCacheError(
                    "generated-source cache contains an undeclared file"
                )
            content = _read_unchanged_cache_file(path, metadata)
            size, identity = expected[relative]
            if len(content) != size or (
                "sha256:" + hashlib.sha256(content).hexdigest() != identity
            ):
                raise GeneratedSourceCacheError(
                    "generated-source cache file bytes changed"
                )
            files[relative] = content
        if set(files) != set(expected):
            raise GeneratedSourceCacheError("generated-source cache is incomplete")
        if generated_source_tree_identity(files) != manifest.get(
            "source_tree_identity"
        ):
            raise GeneratedSourceCacheError(
                "generated-source cache tree identity changed"
            )
        return manifest, files


def _validate_suite(
    files: Mapping[str, bytes], recipe: GenerationRecipe, identity: str
):
    return validate_generated_test_suite(
        files[GENERATED_TEST_SUITE_PATH],
        recipe_identity=identity,
        specification_references=recipe.non_acceptance_document_paths,
        acceptance_arguments=_acceptance_argument_vectors(recipe),
        result_shape=_acceptance_result_shape(recipe),
        coverage_authority=recipe.generated_test_coverage_authority,
    )


def _rebind_source_metadata(
    files: dict[str, bytes], recipe: GenerationRecipe, old_lock: ContentIdentity
) -> None:
    """Rebind only framework-owned, exact-lock fields of validated artifacts."""
    suite = json.loads(files[GENERATED_TEST_SUITE_PATH])
    suite["recipe_identity"] = recipe.identity
    files[GENERATED_TEST_SUITE_PATH] = canonical_json_bytes(suite)
    graph = recipe.managed_sbom_graph
    if graph is None:
        raise GeneratedSourceCacheError("source-only cache requires a managed graph")
    if old_lock == graph.resolved_graph_identity:
        return
    sbom = files[CYCLONEDX_SOURCE_SBOM_PATH]
    validate_cyclonedx_bom(
        sbom,
        lifecycle=CycloneDxLifecycle.SOURCE,
        managed_graph=replace(graph, resolved_graph_identity=old_lock),
    )
    document = json.loads(sbom)
    for prop in document["metadata"]["properties"]:
        if prop["name"] in {
            LITERATE_RESOLVED_GRAPH_IDENTITY_PROPERTY,
            LEGACY_LITERATE_COMPONENT_COMPOSITION_IDENTITY_PROPERTY,
        }:
            prop["value"] = graph.resolved_graph_identity.uri
    files[CYCLONEDX_SOURCE_SBOM_PATH] = canonical_json_bytes(document)


def _cache_entry_files(entry: Path) -> Iterator[tuple[Path, os.stat_result]]:
    def walk(directory: Path) -> Iterator[tuple[Path, os.stat_result]]:
        before = directory.lstat()
        if stat_is_link_or_reparse(before) or not stat.S_ISDIR(before.st_mode):
            raise GeneratedSourceCacheError(
                "generated-source cache contains a link or reparse point"
            )
        try:
            children = sorted(directory.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise GeneratedSourceCacheError(
                "generated-source cache tree is unavailable"
            ) from exc
        for path in children:
            try:
                metadata = path.lstat()
            except OSError as exc:
                raise GeneratedSourceCacheError(
                    "generated-source cache changed while being inspected"
                ) from exc
            if stat_is_link_or_reparse(metadata):
                raise GeneratedSourceCacheError(
                    "generated-source cache contains a link or reparse point"
                )
            if stat.S_ISDIR(metadata.st_mode):
                yield from walk(path)
            elif stat.S_ISREG(metadata.st_mode):
                yield path, metadata
            else:
                raise GeneratedSourceCacheError(
                    "generated-source cache contains a special node"
                )
        after = directory.lstat()
        if stat_is_link_or_reparse(after) or _node_signature(before) != _node_signature(
            after
        ):
            raise GeneratedSourceCacheError(
                "generated-source cache changed while being inspected"
            )

    return walk(entry)


def _read_unchanged_cache_file(path: Path, before: os.stat_result) -> bytes:
    try:
        content = path.read_bytes()
        after = path.lstat()
    except OSError as exc:
        raise GeneratedSourceCacheError(
            "generated-source cache changed while being inspected"
        ) from exc
    if (
        stat_is_link_or_reparse(after)
        or not stat.S_ISREG(after.st_mode)
        or _node_signature(before) != _node_signature(after)
    ):
        raise GeneratedSourceCacheError(
            "generated-source cache changed while being inspected"
        )
    return content


def _node_signature(metadata: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_size,
        metadata.st_mtime_ns,
    )


__all__ = ["CachedCodingCliSourceGenerator", "GeneratedSourceCacheError"]
