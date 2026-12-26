"""Specification compiler model, derivation planning, and generation provenance."""

from __future__ import annotations

from collections.abc import (
    Mapping,
    Sequence,
)
from pathlib import Path

from literate_ai.adapters.models import (
    CodingCliGeneration,
    CodingCliSourceGenerator,
    GenerationRecipe,
)
from literate_ai.adapters.models.coding_cli import _coding_cli_argv0
from literate_ai.application import ComponentSourceEvidenceReadiness
from literate_ai.application.locked_generation_authority import (
    LockedGenerationAuthority,
)
from literate_ai.contracts import (
    ContentIdentity,
    SourceCacheModelBinding,
    SourceDerivationCacheKey,
    SpecificationSet,
    canonical_identity,
    source_cache_model_selector,
)
from literate_ai.generated_tests import MAJOR_REBUILD_GENERATION_MODE
from tests.conformance.support.sample_runner_diagnostics import (
    _SAMPLE_PLANNER_ENDPOINT_ID,
    SampleFailure,
)


class _ExactSampleReadiness:
    def __init__(
        self,
        specification_id: str,
        flavor_specification_ids: Sequence[str],
        skill_ids: Sequence[str],
        execution_contract_id: str,
    ) -> None:
        self.specification_id = specification_id
        self.flavor_specification_ids = tuple(flavor_specification_ids)
        self.skill_ids = tuple(skill_ids)
        self.execution_contract_id = execution_contract_id

    def inspect(
        self,
        authority: LockedGenerationAuthority,
        component_revision: ContentIdentity,
    ) -> ComponentSourceEvidenceReadiness:
        if not any(
            item.revision.identity == component_revision
            for item in authority.lock.nodes
        ):
            raise SampleFailure("readiness target is absent from locked authority")
        return ComponentSourceEvidenceReadiness(
            component_revision=component_revision,
            source_snapshot_ids=(),
            evidence_ids=(
                self.specification_id,
                *self.flavor_specification_ids,
                *self.skill_ids,
                self.execution_contract_id,
            ),
            source_ready=True,
            evidence_ready=True,
        )


class _DerivationPlanned(RuntimeError):
    def __init__(
        self,
        cache_key: SourceDerivationCacheKey,
        component_lock_identity: ContentIdentity,
    ) -> None:
        self.cache_key = cache_key
        self.component_lock_identity = component_lock_identity
        super().__init__(cache_key.identity.uri)


class _DerivationPlanningSourceGenerator:
    """Compute the exact generation request without invoking a coding agent."""

    def __init__(self, generator: CodingCliSourceGenerator) -> None:
        self.generator = generator
        self.selection = generator.selection

    def generate(
        self,
        recipe: GenerationRecipe,
        *,
        output_root: Path,
        execution_plan,
        stage_request: Mapping[str, object] | None = None,
    ) -> CodingCliGeneration:
        del output_root
        if stage_request is None:
            raise SampleFailure("derivation planning requires the exact model stage")
        request_identity = self.generator.planned_request_identity(
            recipe,
            execution_plan=execution_plan,
            stage_request=stage_request,
        )
        raise _DerivationPlanned(
            SourceDerivationCacheKey(
                recipe_identity=ContentIdentity.parse_uri(recipe.identity),
                execution_plan_identity=execution_plan.identity,
                coding_cli_tool_binding_identity=ContentIdentity.parse_uri(
                    self.selection.tool_binding_identity
                ),
                model_binding=SourceCacheModelBinding(
                    self.selection.name,
                    source_cache_model_selector(
                        recipe.model_for(self.selection.name),
                        path="sample.derivation_plan.model",
                    ),
                ),
                request_identity=request_identity,
            ),
            recipe.component_lock_identity,
        )


def _planned_derivation(error: BaseException) -> _DerivationPlanned | None:
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        if isinstance(current, _DerivationPlanned):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


class _SpecificationCompilerModel:
    """Generation-model port backed by one selected coding CLI or test fixture."""

    def __init__(
        self,
        *,
        recipe: GenerationRecipe,
        source_generator,
        generation_root: Path,
        specification: SpecificationSet,
        flavor_specification_ids: Sequence[str],
        skill_ids: Sequence[str],
        execution_contract_id: str,
        requirement_id: str,
        scenario_id: str,
        execution_plan,
        candidate_feedback: Sequence[Mapping[str, object]] = (),
    ) -> None:
        self.recipe = recipe
        self.source_generator = source_generator
        self.generation_root = generation_root
        self.specification = specification
        self.flavor_specification_ids = tuple(flavor_specification_ids)
        self.skill_ids = tuple(skill_ids)
        self.execution_contract_id = execution_contract_id
        self.requirement_id = requirement_id
        self.scenario_id = scenario_id
        self.execution_plan = execution_plan
        self.candidate_feedback = tuple(dict(item) for item in candidate_feedback)
        self.calls: list[str] = []
        self.generated_files: dict[str, str] | None = None
        self.generation: CodingCliGeneration | None = None
        selection = getattr(source_generator, "selection", None)
        name = getattr(selection, "name", "external-adapter")
        self.provider_id = f"model-provider:coding-cli/{name}@1"

    def complete_structured(
        self, request: Mapping[str, object]
    ) -> Mapping[str, object]:
        expected_evidence = [
            self.specification.identity.uri,
            *self.flavor_specification_ids,
            *self.skill_ids,
            self.execution_contract_id,
        ]
        if request.get("source_snapshot_ids") != []:
            raise SampleFailure("greenfield sample generation received cached source")
        if request.get("evidence_ids") != expected_evidence:
            raise SampleFailure(
                "sample model received the wrong specification evidence"
            )
        instructions = request.get("instructions")
        if (
            not isinstance(instructions, str)
            or self.recipe.identity not in instructions
        ):
            raise SampleFailure("coding CLI request is not bound to the Flavor recipe")
        stage = request.get("stage_id")
        route = request.get("route_decision")
        expected_route = next(
            (
                decision
                for model_stage, decision in zip(
                    self.execution_plan.model_stages,
                    self.execution_plan.route_decisions,
                    strict=True,
                )
                if model_stage.stage_id == stage
            ),
            None,
        )
        if (
            expected_route is None
            or not isinstance(route, Mapping)
            or route.get("selected_endpoint_id") != expected_route.selected_endpoint_id
        ):
            raise SampleFailure(
                "sample model dispatcher received the wrong exact route"
            )
        if stage == "plan":
            if expected_route.selected_endpoint_id != _SAMPLE_PLANNER_ENDPOINT_ID:
                raise SampleFailure(
                    "sample planning was not routed to the local planner"
                )
            self.calls.append("plan")
            result = {
                "specification_id": self.specification.identity.uri,
                "recipe_identity": self.recipe.identity,
                "flavor_specification_ids": list(self.flavor_specification_ids),
                "generation_skill_ids": list(self.skill_ids),
                "requirement_id": self.requirement_id,
                "scenario_id": self.scenario_id,
                "required_entrypoints": list(self.recipe.all_required_entrypoints),
            }
            if self.candidate_feedback:
                result["previous_candidate_rejections"] = list(self.candidate_feedback)
            return result
        if stage == "generate":
            if expected_route.selected_endpoint_id == _SAMPLE_PLANNER_ENDPOINT_ID:
                raise SampleFailure("sample generation was routed to the local planner")
            prior = request.get("prior_stage_outputs")
            plan = prior.get("plan") if isinstance(prior, Mapping) else None
            if (
                not isinstance(plan, Mapping)
                or plan.get("specification_id") != self.specification.identity.uri
                or plan.get("recipe_identity") != self.recipe.identity
                or plan.get("flavor_specification_ids")
                != list(self.flavor_specification_ids)
                or plan.get("generation_skill_ids") != list(self.skill_ids)
                or plan.get("requirement_id") != self.requirement_id
                or plan.get("scenario_id") != self.scenario_id
                or plan.get("required_entrypoints")
                != list(self.recipe.all_required_entrypoints)
                or plan.get("previous_candidate_rejections", [])
                != list(self.candidate_feedback)
            ):
                raise SampleFailure(
                    "sample generation is not bound to its OpenSpec plan"
                )
            self.calls.append("generate")
            self.generation = self.source_generator.generate(
                self.recipe,
                output_root=self.generation_root,
                execution_plan=self.execution_plan,
                stage_request=request,
            )
            expected_route = next(
                route.digest
                for model_stage, route in zip(
                    self.execution_plan.model_stages,
                    self.execution_plan.route_decisions,
                    strict=True,
                )
                if model_stage.stage_id == "generate"
            )
            if (
                self.generation.execution_plan_identity
                != self.execution_plan.identity.uri
                or self.generation.requested_model_stages != ("generate",)
                or self.generation.requested_route_decision_digests != (expected_route,)
            ):
                raise SampleFailure(
                    "coding CLI request was not bound to the orchestrated "
                    "generation stage"
                )
            self.generated_files = dict(self.generation.files)
            source_intelligence_status = self.generation.source_intelligence_status
            if source_intelligence_status == "current":
                if self.generation.source_intelligence is None:
                    raise SampleFailure(
                        "coding CLI reported source-intelligence status "
                        "'current', but the required artifact was absent"
                    )
            elif source_intelligence_status in {"off", "unavailable"}:
                if self.generation.source_intelligence is not None:
                    raise SampleFailure(
                        "coding CLI reported source-intelligence status "
                        f"'{source_intelligence_status}', but the artifact was present"
                    )
                if (
                    source_intelligence_status == "unavailable"
                    and not self.generation.source_intelligence_reason_code
                ):
                    raise SampleFailure(
                        "coding CLI reported source-intelligence status "
                        "'unavailable', but the required reason code was absent"
                    )
            else:
                raise SampleFailure(
                    "coding CLI observed source-intelligence status "
                    f"{source_intelligence_status!r}; required 'current', 'off', "
                    "or 'unavailable'"
                )
            if self.generation.source_sbom is None:
                raise SampleFailure("coding CLI omitted mandatory source SBOM evidence")
            return {
                "files": self.generated_files,
                "source_intelligence": (
                    self.generation.source_intelligence.to_dict()
                    if self.generation.source_intelligence is not None
                    else None
                ),
                "source_intelligence_status": source_intelligence_status,
                "source_intelligence_reason_code": (
                    self.generation.source_intelligence_reason_code
                ),
                "source_sbom": self.generation.source_sbom.to_dict(),
                "specification_id": self.specification.identity.uri,
                "recipe_identity": self.recipe.identity,
                "flavor_specification_ids": list(self.flavor_specification_ids),
                "generation_skill_ids": list(self.skill_ids),
                "execution_contract_id": self.execution_contract_id,
            }
        raise SampleFailure(f"unknown sample model stage: {stage!r}")


def _coding_cli_generation_provenance(
    model: _SpecificationCompilerModel,
) -> dict[str, object]:
    """Return exact, validated evidence for the coding CLI invocation."""

    generation = model.generation
    selection = getattr(model.source_generator, "selection", None)
    if generation is None or selection is None:
        raise SampleFailure("sample omitted coding CLI generation provenance")
    source_intelligence_status = generation.source_intelligence_status
    if source_intelligence_status == "current":
        if generation.source_intelligence is None:
            raise SampleFailure(
                "sample reported source-intelligence status 'current', but the "
                "required artifact was absent"
            )
    elif source_intelligence_status in {"off", "unavailable"}:
        if generation.source_intelligence is not None:
            raise SampleFailure(
                "sample reported source-intelligence status "
                f"'{source_intelligence_status}', but the artifact was present"
            )
        if (
            source_intelligence_status == "unavailable"
            and not generation.source_intelligence_reason_code
        ):
            raise SampleFailure(
                "sample reported source-intelligence status 'unavailable', but "
                "the required reason code was absent"
            )
    else:
        raise SampleFailure(
            "sample observed source-intelligence status "
            f"{source_intelligence_status!r}; required 'current', 'off', or "
            "'unavailable'"
        )
    if generation.source_sbom is None:
        raise SampleFailure("sample omitted source-SBOM provenance")
    try:
        ContentIdentity.parse_uri(generation.request_identity or "")
        ContentIdentity.parse_uri(generation.command_identity or "")
        ContentIdentity.parse_uri(generation.executable_identity or "")
        ContentIdentity.parse_uri(generation.coding_cli_selection_identity or "")
        ContentIdentity.parse_uri(generation.coding_cli_tool_binding_identity or "")
        ContentIdentity.parse_uri(generation.generated_test_suite_identity or "")
        if source_intelligence_status == "current":
            assert generation.source_intelligence is not None
            ContentIdentity.parse_uri(
                generation.source_intelligence.source_tree_identity
            )
            ContentIdentity.parse_uri(
                generation.source_intelligence.source_snapshot_identity
            )
            ContentIdentity.parse_uri(generation.source_intelligence.artifact_binding)
            ContentIdentity.parse_uri(
                generation.source_intelligence.intelligence_identity
            )
    except (TypeError, ValueError) as exc:
        raise SampleFailure(
            "sample coding CLI provenance contains an invalid content identity"
        ) from exc
    isolation = selection.isolation
    expected_command_identity = canonical_identity(tuple(generation.command)).uri
    if (
        generation.coding_cli != selection.name
        or generation.recipe_identity != model.recipe.identity
        or not generation.command
        # argv[0] follows the launch route; `executable` is checked separately.
        or generation.command[0] != _coding_cli_argv0(selection)
        or generation.executable != selection.executable
        or generation.executable_identity != selection.executable_identity
        or generation.command_identity != expected_command_identity
        or generation.coding_cli_selection_identity != selection.identity
        or generation.coding_cli_tool_binding_identity
        != selection.tool_binding_identity
        or generation.isolation_profile != isolation.profile
        or generation.hermetic != isolation.hermetic
        or generation.generation_mode != MAJOR_REBUILD_GENERATION_MODE
    ):
        raise SampleFailure(
            "sample coding CLI provenance does not match the exact selected invocation"
        )
    selection.require_unchanged()
    isolation_evidence = {
        **isolation.to_dict(),
        "environment_keys": list(generation.environment_keys),
    }
    return {
        "coding_cli": generation.coding_cli,
        "coding_model": source_cache_model_selector(
            generation.model,
            path="sample.generation_provenance.model",
        ),
        "coding_cli_executable": generation.executable,
        "coding_cli_executable_identity": generation.executable_identity,
        "coding_cli_selection_identity": generation.coding_cli_selection_identity,
        "coding_cli_tool_binding_identity": (
            generation.coding_cli_tool_binding_identity
        ),
        "coding_cli_isolation": {
            "identity": canonical_identity(isolation_evidence).uri,
            **isolation_evidence,
        },
        "request_identity": generation.request_identity,
        "command_identity": generation.command_identity,
        "execution_plan_identity": generation.execution_plan_identity,
        "requested_model_stages": list(generation.requested_model_stages),
        "requested_route_decision_digests": list(
            generation.requested_route_decision_digests
        ),
        "generation_mode": generation.generation_mode,
        "generated_test_suite_identity": generation.generated_test_suite_identity,
        "generated_source_intelligence": (
            generation.source_intelligence.to_dict()
            if generation.source_intelligence is not None
            else None
        ),
        "source_intelligence_status": source_intelligence_status,
        "source_intelligence_reason_code": generation.source_intelligence_reason_code,
        "source_sbom": generation.source_sbom.to_dict(),
    }
