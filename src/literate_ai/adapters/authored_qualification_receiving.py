"""Model-free authored provider reopening for closed replay and retained receiving.

Receiving never probes or invokes a coding CLI binary on PATH. It independently
reopens current authored authority (refusing source-authority projections),
all-node private oracles, project reviews, Standard lifecycle bindings, and
expected Standard execution plans/recipes/native commands using only the
explicitly selected logical provider_id and pipeline_model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from literate_ai._lazy import load_symbols
from literate_ai.adapters.authored_qualification_authority import (
    read_current_authored_qualification_authority,
)
from literate_ai.adapters.authored_qualification_oracles import (
    CurrentAuthoredQualificationOracles,
    read_current_authored_qualification_oracles,
)
from literate_ai.adapters.authored_qualification_planning import (
    _require_output_directory,
    _reviews,
)
from literate_ai.adapters.generation_preparation import (
    LockedComponentModelSelectionAdapter,
)
from literate_ai.adapters.legacy_generation_catalog import (
    read_only_flavor_graph_observations,
)
from literate_ai.adapters.locked_generation_authority import (
    read_only_component_catalog_observations,
)
from literate_ai.adapters.project_validation import validated_project_authority_identity
from literate_ai.adapters.qualification_archive import reopen_qualification_archive
from literate_ai.adapters.qualification_capture import QualificationEvidenceReader
from literate_ai.adapters.standard_lifecycle_binding import (
    ResolvedStandardProjectLifecycleDriver,
    resolve_standard_project_lifecycle_driver,
)
from literate_ai.adapters.standard_project import (
    FilesystemStandardProjectPlanningAdapter,
)
from literate_ai.application.generation_preparation import GenerationPreparationRequest
from literate_ai.contracts import StandardProjectLifecycleDriver
from literate_ai.contracts.authored_qualification_plans import (
    AuthoredQualificationPlan,
)
from literate_ai.contracts.authored_qualification_reference import (
    AuthoredQualificationReference,
)
from literate_ai.projects import (
    read_only_project_configuration_parses,
)


@dataclass(frozen=True, slots=True)
class CurrentAuthoredQualificationReceivingPlan:
    """Model-free read-only provider authority owner for receiving/replay.

    Deliberately distinct from CurrentAuthoredQualificationPlan: it holds no
    live coding-CLI executable binding and cannot be passed to execution or
    publication entrypoints.
    """

    plan: AuthoredQualificationPlan
    oracles: CurrentAuthoredQualificationOracles
    binding: ResolvedStandardProjectLifecycleDriver
    provider_id: str
    _reviewer: object = field(repr=False, compare=False)
    _pipeline_model: str | None = field(default=None, repr=False, compare=False)

    def require_unchanged(self) -> None:
        with (
            read_only_project_configuration_parses(isolated=True),
            read_only_component_catalog_observations(isolated=True),
            read_only_flavor_graph_observations(),
        ):
            self._require_unchanged()

    def _require_unchanged(self) -> None:
        with self.oracles.capture_current():
            self.binding.require_unchanged()
            expected_execution = FilesystemStandardProjectPlanningAdapter(
                model_selector=LockedComponentModelSelectionAdapter(
                    pipeline_model=self._pipeline_model
                ),
            ).plan_for_coding_cli(
                self.oracles.authority.locked,
                coding_cli=self.provider_id,
            )
            if (
                self.oracles.authority._origin != self.plan.origin
                or self.oracles._canonical_identity() != self.plan.oracle_set_identity
                or self.oracles.profile.identity != self.plan.profile_identity
                or self.oracles.profile.minimum_clean_runs
                != self.plan.minimum_clean_runs
                or expected_execution != self.plan.execution_plan
                or self.binding.driver.identity != self.plan.driver_identity
                or self.binding.policy.identity != self.plan.lifecycle_policy_identity
                or self.binding.distribution.identity
                != self.plan.framework_distribution_identity
                or _reviews(self.oracles, self._reviewer, bracket=False)
                != self.plan.project_reviews
            ):
                raise ValueError("qualification.authored.receiving_plan_changed")
            _require_output_directory(
                self.oracles.authority.project.root, self.plan.output_root
            )


def open_authored_qualification_receiving_plan(
    project_root: Path,
    selection: GenerationPreparationRequest,
    *,
    provider_id: str,
    reference: AuthoredQualificationReference,
    reader: QualificationEvidenceReader,
    profile_path: str = "litai/qualification.json",
    pipeline_model: str | None = None,
    reviewer=validated_project_authority_identity,
    binding_resolver=None,
) -> CurrentAuthoredQualificationReceivingPlan:
    """Independently reopen authored provider authority without a coding CLI."""
    if not isinstance(selection, GenerationPreparationRequest):
        raise TypeError("authored receiving requires a generation preparation request")
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise ValueError("qualification.authored.receiving_provider_id_required")
    if type(reference) is not AuthoredQualificationReference:
        raise TypeError("authored receiving requires an AuthoredQualificationReference")
    if not isinstance(reader, QualificationEvidenceReader):
        raise TypeError("authored receiving requires a bounded evidence reader")
    if pipeline_model is not None and (
        not isinstance(pipeline_model, str) or not pipeline_model.strip()
    ):
        raise ValueError("qualification.authored.receiving_model_invalid")
    resolver = (
        resolve_standard_project_lifecycle_driver
        if binding_resolver is None
        else binding_resolver
    )

    authority = read_current_authored_qualification_authority(project_root, selection)
    oracles = read_current_authored_qualification_oracles(authority, profile_path)
    with oracles.capture_current():
        reviews = _reviews(oracles, reviewer)
        driver = authority.project.definition.lifecycle_driver
        if not isinstance(driver, StandardProjectLifecycleDriver):
            raise ValueError("qualification.authored.standard_driver_required")
        binding = resolver(driver)
        if (
            not isinstance(binding, ResolvedStandardProjectLifecycleDriver)
            or binding.driver != driver
        ):
            raise TypeError("original resolved Standard binding required")
        plan = AuthoredQualificationPlan.from_dict(
            reader.read_json(reference.plan_identity)
        )
        expected_execution = FilesystemStandardProjectPlanningAdapter(
            model_selector=LockedComponentModelSelectionAdapter(
                pipeline_model=pipeline_model
            ),
        ).plan_for_coding_cli(authority.locked, coding_cli=provider_id)
        if (
            plan.identity != reference.plan_identity
            or reference.origin != authority.origin
            or plan.origin != authority.origin
            or plan.project_reviews != reviews
            or plan.profile_identity != oracles.profile.identity
            or plan.oracle_set_identity != oracles.identity
            or plan.execution_plan != expected_execution
            or plan.driver_identity != binding.driver.identity
            or plan.lifecycle_policy_identity != binding.policy.identity
            or plan.framework_distribution_identity != binding.distribution.identity
            or plan.minimum_clean_runs != oracles.profile.minimum_clean_runs
        ):
            raise ValueError("qualification.authored.receiving_plan_mismatch")
        current = CurrentAuthoredQualificationReceivingPlan(
            plan=plan,
            oracles=oracles,
            binding=binding,
            provider_id=provider_id,
            _reviewer=reviewer,
            _pipeline_model=pipeline_model,
        )
    current.require_unchanged()
    return current


def reopen_authored_qualification_archive(
    project_root: Path,
    selection: GenerationPreparationRequest,
    *,
    provider_id: str,
    reference: AuthoredQualificationReference,
    archive_bytes: bytes,
    profile_path: str = "litai/qualification.json",
    pipeline_model: str | None = None,
    max_archive_bytes: int = 256 * 1024 * 1024,
    max_records: int = 100_000,
    max_package_bytes: int = 256 * 1024 * 1024,
):
    """Model-free closed relocatable replay of an authored qualification archive.

    Verifies the archive bytes against reference.archive, independently reopens
    current authored provider authority and all-node private oracles without
    probing or invoking any coding CLI, projects current recipes and native
    command contracts, and reopens every clean run in the archive.
    """
    (
        open_current_authored_qualification_projection,
        reopen_projected_authored_qualification,
    ) = load_symbols(
        "literate_ai.adapters.authored_qualification_projection",
        "open_current_authored_qualification_projection",
        "reopen_projected_authored_qualification",
    )

    if type(reference) is not AuthoredQualificationReference:
        raise TypeError("authored replay requires an AuthoredQualificationReference")
    reader = reopen_qualification_archive(
        archive_bytes,
        reference.archive,
        max_bytes=max_archive_bytes,
        max_records=max_records,
    )
    receiving = open_authored_qualification_receiving_plan(
        project_root,
        selection,
        provider_id=provider_id,
        reference=reference,
        reader=reader,
        profile_path=profile_path,
        pipeline_model=pipeline_model,
    )
    with open_current_authored_qualification_projection(receiving) as projection:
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
            raise ValueError("qualification.authored.receiving_result_mismatch")
        projection.require_unchanged()
    receiving.require_unchanged()
    return receiving, reopened, reader
