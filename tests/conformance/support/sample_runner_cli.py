"""Recipe and derivation planning entrypoints, CLI parser, and main()."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections.abc import (
    Mapping,
    Sequence,
)
from pathlib import Path

from literate_ai.adapters.builders import discover_cpp_toolchain
from literate_ai.adapters.cache import CachedCodingCliSourceGenerator
from literate_ai.adapters.cache.rebuild import (
    SOURCE_CACHE_DERIVATION_MANIFEST_ENVIRONMENT,
    SOURCE_CACHE_PLANNING_MODE,
    SOURCE_CACHE_PLANNING_MODE_ENVIRONMENT,
    SOURCE_CACHE_PLANNING_REQUEST_IDENTITY_ENVIRONMENT,
    RebuildSourceCacheProtocolError,
    read_rebuild_source_cache_control,
    read_rebuild_source_cache_decision,
    write_rebuild_source_cache_derivation_manifest,
)
from literate_ai.adapters.live_test_selection import (
    apply_live_test_selection,
    log_live_session_models,
    resolve_live_test_selection,
    try_resolve_live_test_selection,
    verify_live_model_resolves,
)
from literate_ai.adapters.models import (
    CodingCliError,
    CodingCliSourceGenerator,
)
from literate_ai.contracts import (
    PROJECT_TEST_RECEIPT_TIERS,
    REBUILD_SOURCE_CACHE_DERIVATION_PLAN_SCHEMA,
    ContentIdentity,
    ContractValidationError,
    ProjectTestReceipt,
    ProjectTestReceiptProvisional,
    ProjectTestReceiptScope,
    RebuildSourceCacheDerivationManifest,
    SourceDerivationCacheKey,
    canonical_identity,
    rebuild_project_authority_identity,
)
from literate_ai.evidence_ledger import retained_directory
from literate_ai.projects import (
    discover_project,
    project_boundary,
)
from tests.conformance.support.sample_runner_compiler import (
    _DerivationPlanningSourceGenerator,
    _planned_derivation,
)
from tests.conformance.support.sample_runner_contracts import (
    _execution_contract,
    _execution_variants,
    _load_sample,
    _sample_oracle_reference,
)
from tests.conformance.support.sample_runner_diagnostics import (
    SampleFailure,
    _facade_attr,
    _receipted_project_revision,
    _validated_project_revision,
)
from tests.conformance.support.sample_runner_flavors import (
    _authoring_toolchain_constraints,
    _coding_skills,
    _effective_toolchain_constraints,
    _ordered_selected_flavors,
)
from tests.conformance.support.sample_runner_orchestration import (
    _run_host_e2e,
    run_all,
)
from tests.conformance.support.sample_runner_planning import (
    _generation_recipe,
    _sample_runtime_recipe,
    discover,
)
from tests.conformance.support.sample_runner_receipts import (
    _report_component_lock_identities,
    project_test_receipt,
    write_project_test_receipt_candidate,
)
from tests.conformance.support.sample_runner_standard import (
    _STANDARD_SINGLE_COMPONENT_SAMPLES,
    _plan_standard_sample_derivations,
)
from tests.conformance.support.sample_runner_variants import (
    _OS_FLAVOR_COORDINATES,
    _host_os,
    _require_sample_inputs_unchanged,
    _SampleInputClosures,
)


def plan_recipes(root: Path) -> tuple[dict[str, object], ...]:
    """Compose every host recipe without invoking a coding CLI or generating source."""

    plans: list[dict[str, object]] = []
    for sample_root in discover(root, platform=_host_os()):
        metadata, definition, loaded, input_closures = _load_sample(sample_root)
        execution, execution_document = _execution_contract(
            sample_root, definition, loaded
        )
        variants = _execution_variants(definition, execution)
        for variant in variants:
            (
                _base,
                _target_profile,
                _resolved_targets,
                authority,
                authority_catalog,
                authority_plan,
                selected_flavors,
            ) = _sample_runtime_recipe(
                sample_root,
                definition,
                loaded.specification_set,
                execution,
                variant,
                input_closures.generation,
            )
            ordered_flavors = _ordered_selected_flavors(
                definition,
                selected_flavors,
                variant,
            )
            toolchain_constraints = _effective_toolchain_constraints(
                ordered_flavors,
                _authoring_toolchain_constraints(
                    sample_root,
                    definition,
                    boundary=project_boundary(sample_root, legacy=sample_root.parent),
                ),
            )
            plans.append(
                {
                    "sample_id": metadata["sample_id"],
                    "variant": variant.variant_id,
                    "language": variant.variant_id,
                    "languages": list(variant.languages),
                    "slot_values": variant.slot_values_dict(),
                    "toolchain_constraints": [
                        item.to_dict() for item in toolchain_constraints
                    ],
                    "recipe": _generation_recipe(
                        sample_root=sample_root,
                        definition=definition,
                        loaded=loaded,
                        acceptance_document=execution_document,
                        selected_flavors=ordered_flavors,
                        base_skills=_coding_skills(
                            sample_root,
                            definition,
                            boundary=project_boundary(
                                sample_root, legacy=sample_root.parent
                            ),
                            source=f"Component {definition.coordinate.uri}",
                        ),
                        variant=variant,
                        authority=authority,
                        catalog=authority_catalog,
                        resolved_inputs=(
                            ("component_lock", authority.lock.identity.uri),
                            ("root_revision", authority.lock.root_revision.uri),
                            (
                                "target_profile",
                                authority.lock.target_profile_identity.uri,
                            ),
                            (
                                "selection_policy",
                                authority.lock.selection_policy_identity.uri,
                            ),
                        ),
                    ),
                    "component_lock_identity": authority.lock.identity.uri,
                }
            )
            authority_catalog.require_unchanged(nodes=authority_plan.nodes)
        _require_sample_inputs_unchanged(input_closures.generation, label="generation")
        _require_sample_inputs_unchanged(input_closures.verifier, label="verifier")
    return tuple(plans)


def plan_derivation_manifest(
    root: Path,
    scratch_root: Path,
    *,
    planning_request_identity: ContentIdentity,
    project_revision_identity: ContentIdentity,
    lifecycle_driver_identity: ContentIdentity,
    pipeline_model: str | None = None,
) -> RebuildSourceCacheDerivationManifest:
    """Plan every exact cache key without generating, compiling, or running code."""

    generator = _facade_attr("CodingCliSourceGenerator", CodingCliSourceGenerator)()
    planning_generator = _DerivationPlanningSourceGenerator(generator)
    standard_generator = CachedCodingCliSourceGenerator(
        _facade_attr("CodingCliSourceGenerator", CodingCliSourceGenerator)(
            source_intelligence_mode="off"
        ),
        cache_root=scratch_root / "standard-cache",
        project_root=root.parent,
    )
    cpp_toolchain = discover_cpp_toolchain()
    keys: list[SourceDerivationCacheKey] = []
    lock_identities: set[ContentIdentity] = set()
    for sample_root in discover(root, platform=_host_os()):
        metadata, definition, loaded, input_closures = _load_sample(sample_root)
        sample_id = str(metadata["sample_id"])
        oracle_reference = _sample_oracle_reference(metadata)
        contract, _contract_document = _execution_contract(
            sample_root, definition, loaded
        )
        for variant in _execution_variants(definition, contract):
            if sample_id == "durable-split-service":
                from tests.conformance.support.durable_split_service import (
                    plan_durable_split_service_derivations,
                )

                planned_nodes = plan_durable_split_service_derivations(
                    sample_root=sample_root,
                    source_generator=standard_generator,
                    scratch=scratch_root / sample_root.name / variant.variant_id,
                    pipeline_model=pipeline_model,
                )
                keys.extend(key for key, _lock in planned_nodes)
                lock_identities.update(lock for _key, lock in planned_nodes)
                continue
            if (
                variant.languages == ("elixir",)
                or sample_id in _STANDARD_SINGLE_COMPONENT_SAMPLES
                or (sample_id == "service-stack" and variant.variant_id == "python")
            ):
                planned_nodes = _plan_standard_sample_derivations(
                    sample_root=sample_root,
                    sample_id=sample_id,
                    definition=definition,
                    loaded=loaded,
                    contract=contract,
                    variant=variant,
                    input_closure=input_closures.generation.fork(),
                    generator=standard_generator,
                    scratch=scratch_root / sample_root.name / variant.variant_id,
                    pipeline_model=pipeline_model,
                )
                keys.extend(key for key, _lock in planned_nodes)
                lock_identities.update(lock for _key, lock in planned_nodes)
                continue
            try:
                _facade_attr("_run_host_e2e", _run_host_e2e)(
                    sample_root,
                    scratch_root / sample_root.name,
                    sample_id,
                    oracle_reference,
                    definition,
                    loaded,
                    _SampleInputClosures(
                        input_closures.generation.fork(),
                        input_closures.verifier.fork(),
                    ),
                    variant=variant,
                    source_generator=planning_generator,
                    cpp_toolchain=cpp_toolchain,
                    allow_host_execution=False,
                    planning_only=True,
                    pipeline_model=pipeline_model,
                )
            except BaseException as exc:
                planned = _planned_derivation(exc)
                if planned is None:
                    raise
                keys.append(planned.cache_key)
                lock_identities.add(planned.component_lock_identity)
            else:  # pragma: no cover - the planning generator always stops here
                raise SampleFailure(
                    "derivation planning crossed the coding-agent execution boundary"
                )
    ordered = tuple(sorted(keys, key=lambda key: key.identity.uri))
    lifecycle_plan_identity = canonical_identity(
        {
            "schema": REBUILD_SOURCE_CACHE_DERIVATION_PLAN_SCHEMA,
            "component_lock_identities": [
                identity.uri
                for identity in sorted(lock_identities, key=lambda item: item.uri)
            ],
            "cache_key_identities": [key.identity.uri for key in ordered],
        }
    )
    return RebuildSourceCacheDerivationManifest(
        planning_request_identity=planning_request_identity,
        project_revision_identity=rebuild_project_authority_identity(
            project_revision_identity,
            tuple(sorted(lock_identities, key=lambda item: item.uri)),
        ),
        lifecycle_driver_identity=lifecycle_driver_identity,
        lifecycle_plan_identity=lifecycle_plan_identity,
        component_lock_identities=tuple(
            sorted(lock_identities, key=lambda item: item.uri)
        ),
        cache_keys=ordered,
    )


def _receipted_driver_summary(
    report: Mapping[str, object], receipt: ProjectTestReceipt
) -> dict[str, object]:
    """Keep process diagnostics bounded; the candidate file carries the evidence."""

    summary: dict[str, object] = {
        "schema": "literate-ai/receipted-sample-driver-summary@1",
        "passed": report["passed"],
        "receipt_identity": receipt.identity.uri,
        "recipe_count": report["recipe_count"],
        "test_count": report["test_count"],
    }
    if receipt.receipt_scope is not None:
        summary["receipt_scope"] = receipt.receipt_scope.to_dict()
    return summary


def _resolve_executed_receipt_scope(
    *,
    sample_patterns: Sequence[str],
    flavor_selectors: Sequence[str],
    receipt_tier: str | None,
    receipt_shards: Sequence[str],
    policy_scope: ProjectTestReceiptScope,
) -> ProjectTestReceiptScope | None:
    """Resolve and validate the exact executed scope for a receipted run."""

    canonical_patterns = tuple(sorted(set(sample_patterns)))
    canonical_flavors = tuple(sorted(set(flavor_selectors)))
    canonical_shards = tuple(sorted(set(receipt_shards)))
    is_default_full = (
        receipt_tier is None
        and canonical_patterns == ("*",)
        and not canonical_flavors
        and not canonical_shards
    )
    if is_default_full:
        effective = ProjectTestReceiptScope()
        if not effective.satisfies(policy_scope):
            raise SampleFailure(
                "executed receipt scope does not satisfy project test receipt policy"
            )
        return None
    if receipt_tier is not None:
        tier = receipt_tier
    elif canonical_patterns == ("*",) and not canonical_flavors:
        tier = "tier-3"
    elif policy_scope.tier != "tier-3":
        tier = policy_scope.tier
    else:
        tier = "tier-2"
    try:
        scope = ProjectTestReceiptScope(
            tier=tier,
            sample_patterns=canonical_patterns,
            flavor_selectors=canonical_flavors,
            shards=canonical_shards,
        )
    except ContractValidationError as exc:
        raise SampleFailure(f"invalid receipt scope: {exc}") from exc
    if not scope.satisfies(policy_scope):
        if policy_scope.sample_patterns == ("*",) and canonical_patterns != ("*",):
            raise SampleFailure(
                "project test receipts require the complete '*' sample matrix"
            )
        raise SampleFailure(
            "executed receipt scope does not satisfy project test receipt policy"
        )
    return scope


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runtime-root",
        type=Path,
        help=(
            "retain generated source and compiled artifacts in a new or empty "
            "directory outside the checkout"
        ),
    )
    parser.add_argument("--pretty", action="store_true", help="indent the JSON report")
    parser.add_argument(
        "--coding-cli",
        metavar="CLI",
        help=(
            "override the live-test coding CLI from literate.test.json "
            "(codex, claude, cursor-agent, opencode, or pi)"
        ),
    )
    parser.add_argument(
        "--model",
        metavar="MODEL",
        help="pipeline-default coding-CLI model selector for every generated sample",
    )
    parser.add_argument(
        "--test-receipt",
        type=Path,
        help=(
            "write a provisional passing assertion for outer litai finalization; "
            "this raw driver output is deliberately not publicly promotable"
        ),
    )
    parser.add_argument(
        "--lifecycle-project",
        type=Path,
        help="exact project root supplied by a trusted litai lifecycle binding",
    )
    parser.add_argument(
        "--lifecycle-specification",
        type=Path,
        help="exact specification scope supplied by a trusted litai lifecycle binding",
    )
    parser.add_argument(
        "--lifecycle-project-revision",
        help="exact current project authority identity supplied by litai",
    )
    parser.add_argument(
        "--lifecycle-request-identity",
        help="exact rebuild request identity to bind into candidate evidence",
    )
    parser.add_argument(
        "--allow-host-execution",
        action="store_true",
        help=(
            "explicitly acknowledge that generated source is compiled and the "
            "resulting applications run as authorized host processes rather than "
            "hardened OS sandboxes"
        ),
    )
    parser.add_argument(
        "--sample",
        action="append",
        default=[],
        metavar="GLOB",
        help=(
            "run only sample directory names matching this glob; repeat for a union "
            "and use '*' for the complete matrix"
        ),
    )
    parser.add_argument(
        "--flavor",
        action="append",
        default=[],
        metavar="SELECTOR",
        help=(
            "select an exact canonical Flavor coordinate for unpinned sample axes; "
            "repeat selectors, or use lang.*, build.*, and os.* for explicit matrix "
            "expansion"
        ),
    )
    parser.add_argument(
        "--jobs",
        type=int,
        help=(
            "maximum independent samples to execute concurrently; defaults to four "
            "or the selected sample count, whichever is smaller"
        ),
    )
    parser.add_argument(
        "--expected-platform",
        choices=tuple(_OS_FLAVOR_COORDINATES),
        help="fail unless host Flavor discovery resolves this exact platform",
    )
    parser.add_argument(
        "--native-package",
        action="store_true",
        help=(
            "construct and independently verify selected pip/Conan packages from "
            "accepted Standard sample artifacts beneath OBJ_DIR"
        ),
    )
    parser.add_argument(
        "--receipt-tier",
        choices=tuple(sorted(PROJECT_TEST_RECEIPT_TIERS)),
        help=(
            "declare the executed qualification tier (tier-1, tier-2, or tier-3) "
            "for a scoped project test receipt"
        ),
    )
    parser.add_argument(
        "--receipt-shard",
        action="append",
        default=[],
        metavar="SHARD",
        help="record an executed conformance shard name in a scoped test receipt",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    require_live_selection: bool = False,
) -> int:
    args = _parser().parse_args(argv)
    sample_patterns = tuple(args.sample) or ("*",)
    if args.expected_platform is not None and _host_os() != args.expected_platform:
        raise SampleFailure(
            f"remote target expected {args.expected_platform} but resolved {_host_os()}"
        )
    root = Path(__file__).resolve().parents[3] / "samples"
    receipt_scope: ProjectTestReceiptScope | None = None
    if args.test_receipt is not None:
        preliminary_project = discover_project(root)
        if (
            preliminary_project is not None
            and preliminary_project.definition.test_receipt_policy is not None
        ):
            preliminary_policy = preliminary_project.definition.test_receipt_policy
            policy_scope = preliminary_policy.effective_receipt_scope
        else:
            policy_scope = ProjectTestReceiptScope()
        receipt_scope = _resolve_executed_receipt_scope(
            sample_patterns=sample_patterns,
            flavor_selectors=tuple(args.flavor),
            receipt_tier=args.receipt_tier,
            receipt_shards=tuple(args.receipt_shard),
            policy_scope=policy_scope,
        )
    try:
        resolver = (
            resolve_live_test_selection
            if require_live_selection
            else try_resolve_live_test_selection
        )
        selection = resolver(
            coding_cli=args.coding_cli,
            model=args.model,
            environment=os.environ,
            project_root=Path(__file__).resolve().parents[3],
        )
    except CodingCliError as exc:
        raise SampleFailure(f"{exc.code}: {exc.message}") from exc
    if selection is not None:
        # Planning and execution must construct one model-scoped recipe/key set.
        # This projection is pure configuration; preflight remains execution-only.
        apply_live_test_selection(os.environ, selection)
        args.model = selection.model
    if os.environ.get(SOURCE_CACHE_PLANNING_MODE_ENVIRONMENT) == (
        SOURCE_CACHE_PLANNING_MODE
    ):
        project = discover_project(root)
        if project is None or project.definition.lifecycle_driver is None:
            raise SampleFailure(
                "derivation planning requires the exact project lifecycle driver"
            )
        required = (
            args.runtime_root,
            args.lifecycle_project,
            args.lifecycle_specification,
            args.lifecycle_project_revision,
            os.environ.get(SOURCE_CACHE_DERIVATION_MANIFEST_ENVIRONMENT),
            os.environ.get(SOURCE_CACHE_PLANNING_REQUEST_IDENTITY_ENVIRONMENT),
        )
        if any(value is None for value in required):
            raise SampleFailure(
                "derivation planning requires the complete outer CLI binding"
            )
        assert args.runtime_root is not None
        assert args.lifecycle_project is not None
        assert args.lifecycle_specification is not None
        assert args.lifecycle_project_revision is not None
        if args.allow_host_execution:
            raise SampleFailure(
                "derivation planning must not receive host-execution authority"
            )
        if args.lifecycle_project.resolve(strict=True) != project.root or (
            args.lifecycle_specification.resolve(strict=True) != project.root
        ):
            raise SampleFailure("derivation planning identifies another project scope")
        try:
            project_revision = ContentIdentity.parse_uri(
                args.lifecycle_project_revision
            )
            planning_request = ContentIdentity.parse_uri(
                os.environ[SOURCE_CACHE_PLANNING_REQUEST_IDENTITY_ENVIRONMENT]
            )
        except (KeyError, ValueError) as exc:
            raise SampleFailure("derivation planning identities are invalid") from exc
        if _validated_project_revision(root) != project_revision:
            raise SampleFailure("derivation planning project revision is stale")
        configured_manifest = Path(
            os.environ[SOURCE_CACHE_DERIVATION_MANIFEST_ENVIRONMENT]
        )
        expected_parent = args.runtime_root.resolve(strict=True) / ".litai"
        if (
            configured_manifest.parent.resolve(strict=True) != expected_parent
            or configured_manifest.name != "source-cache-derivations.json"
            or configured_manifest.exists()
            or configured_manifest.is_symlink()
        ):
            raise SampleFailure(
                "derivation manifest path is not the pinned protocol path"
            )
        with _facade_attr("tempfile", tempfile).TemporaryDirectory(
            prefix=".litai-plan-", dir=args.runtime_root
        ) as temporary:
            manifest = plan_derivation_manifest(
                root,
                Path(temporary),
                planning_request_identity=planning_request,
                project_revision_identity=project_revision,
                lifecycle_driver_identity=project.definition.lifecycle_driver.identity,
                pipeline_model=args.model,
            )
        if _validated_project_revision(root) != project_revision:
            raise SampleFailure("project authority changed during derivation planning")
        write_rebuild_source_cache_derivation_manifest(
            configured_manifest,
            manifest,
        )
        print(
            json.dumps(
                {
                    "schema": "literate-ai/rebuild-derivation-planning@1",
                    "manifest_identity": manifest.identity.uri,
                    "derivation_count": len(manifest.cache_keys),
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        return 0
    if selection is not None:
        log_live_session_models(selection)
        # Fail fast (before any expensive generation) if the pinned model does
        # not actually resolve for the selected coding CLI. Without this, a wrong
        # or mis-qualified model id in literate.test.json only surfaces deep in a
        # generation run as an opaque coding_cli error. An operator can skip the
        # preflight with LITAI_SKIP_MODEL_PREFLIGHT for a deliberate dry run.
        if not str(os.environ.get("LITAI_SKIP_MODEL_PREFLIGHT", "")).strip():
            try:
                verify_live_model_resolves(selection, environment=os.environ)
            except CodingCliError as exc:
                raise SampleFailure(f"{exc.code}: {exc.message}") from exc
    receipt_project = None
    receipt_project_revision = None
    source_cache_control = None
    source_cache_decision = None
    source_cache_lifecycle_path = None
    if args.test_receipt is not None:
        receipt_project = discover_project(root)
        if receipt_project is None:
            raise SampleFailure("sample repository is not a Literate AI project")
        receipt_project_revision = _validated_project_revision(root)
        lifecycle_values = (
            args.lifecycle_project,
            args.lifecycle_specification,
            args.lifecycle_project_revision,
            args.lifecycle_request_identity,
            os.environ.get("LITAI_LIFECYCLE_COMMAND_IDENTITY"),
        )
        if any(value is None for value in lifecycle_values):
            raise SampleFailure(
                "receipted conformance requires the complete litai lifecycle binding"
            )
        assert args.lifecycle_project is not None
        assert args.lifecycle_specification is not None
        assert args.lifecycle_project_revision is not None
        assert args.lifecycle_request_identity is not None
        if args.lifecycle_project.resolve(strict=True) != receipt_project.root:
            raise SampleFailure("lifecycle binding identifies another project")
        if args.lifecycle_specification.resolve(strict=True) != receipt_project.root:
            raise SampleFailure(
                "sample conformance lifecycle driver only accepts project scope"
            )
        try:
            supplied_project_revision = ContentIdentity.parse_uri(
                args.lifecycle_project_revision
            )
            lifecycle_request_identity = ContentIdentity.parse_uri(
                args.lifecycle_request_identity
            )
            lifecycle_command_identity = ContentIdentity.parse_uri(
                os.environ["LITAI_LIFECYCLE_COMMAND_IDENTITY"]
            )
        except (KeyError, ValueError) as exc:
            raise SampleFailure("lifecycle binding identities are invalid") from exc
        try:
            source_cache_control = read_rebuild_source_cache_control(
                Path(os.environ["LITAI_SOURCE_CACHE_CONTROL"])
            )
            source_cache_decision = read_rebuild_source_cache_decision(
                Path(os.environ["LITAI_SOURCE_CACHE_DECISION"])
            )
            source_cache_lifecycle_path = Path(
                os.environ["LITAI_SOURCE_CACHE_LIFECYCLE"]
            )
            source_cache_decision.validate_against(source_cache_control)
            if source_cache_control.identity.uri != os.environ[
                "LITAI_SOURCE_CACHE_CONTROL_IDENTITY"
            ] or source_cache_decision.identity.uri != os.environ.get(
                "LITAI_SOURCE_CACHE_DECISION_IDENTITY"
            ):
                raise ValueError
        except (
            KeyError,
            RebuildSourceCacheProtocolError,
            TypeError,
            ValueError,
        ) as exc:
            raise SampleFailure(
                "source-cache protocol does not bind this litai lifecycle"
            ) from exc
        receipt_project_revision = _receipted_project_revision(
            root, source_cache_control.component_lock_identities
        )
        if supplied_project_revision != receipt_project_revision:
            raise SampleFailure("lifecycle binding project revision is stale")
    invocation_succeeded = False

    def emit_report(report: Mapping[str, object]) -> None:
        nonlocal invocation_succeeded
        try:
            if args.test_receipt is not None:
                assert receipt_project is not None
                assert receipt_project_revision is not None
                if source_cache_control is None:
                    authority_is_current = (
                        _validated_project_revision(root) == receipt_project_revision
                    )
                else:
                    authority_is_current = (
                        source_cache_control.project_revision_identity
                        == receipt_project_revision
                    )
                if not authority_is_current:
                    raise SampleFailure(
                        "project authority changed during the receipted conformance run"
                    )
                receipt = project_test_receipt(
                    report,
                    receipt_project.definition,
                    receipt_project_revision,
                    lifecycle_request_identity=lifecycle_request_identity,
                    lifecycle_command_identity=lifecycle_command_identity,
                    source_cache_control=source_cache_control,
                    source_cache_decision=source_cache_decision,
                    source_cache_lifecycle_path=source_cache_lifecycle_path,
                    receipt_scope=receipt_scope,
                )
                assert source_cache_control is not None
                provisional = ProjectTestReceiptProvisional(
                    lifecycle_request_identity=lifecycle_request_identity,
                    lifecycle_command_identity=lifecycle_command_identity,
                    source_cache_control_identity=source_cache_control.identity,
                    component_lock_identities=_report_component_lock_identities(report),
                    receipt_identity=receipt.identity,
                    receipt=receipt,
                )
                write_project_test_receipt_candidate(
                    args.test_receipt,
                    provisional,
                    repository_root=receipt_project.root,
                )
                output: Mapping[str, object] = _receipted_driver_summary(
                    report, receipt
                )
            else:
                output = report
            print(
                json.dumps(
                    output,
                    indent=2 if args.pretty else None,
                    sort_keys=True,
                    separators=None if args.pretty else (",", ":"),
                )
            )
        except BaseException:
            raise
        invocation_succeeded = bool(report["passed"])

    if args.runtime_root is None:
        owned_runtime_root = Path(
            _facade_attr("tempfile", tempfile).mkdtemp(
                prefix="literate-ai-conformance-"
            )
        )
        with retained_directory(
            owned_runtime_root,
            node_path="samples/runtime",
            operation="samples.runtime",
            role="sample-runtime-root",
            success=lambda: invocation_succeeded,
        ):
            report = _facade_attr("run_all", run_all)(
                root,
                owned_runtime_root,
                allow_host_execution=args.allow_host_execution,
                sample_patterns=sample_patterns,
                force_regeneration=(
                    source_cache_control.force_regeneration
                    if source_cache_control is not None
                    else False
                ),
                jobs=args.jobs,
                flavor_selectors=tuple(args.flavor),
                native_packages=args.native_package,
                pipeline_model=args.model,
            )
            emit_report(report)
    else:
        configured = args.runtime_root
        existing = (
            tuple(configured.iterdir())
            if configured.exists() and configured.is_dir()
            else ()
        )
        if configured.is_symlink() or (
            configured.exists()
            and (
                not configured.is_dir()
                or any(path.name != ".litai" for path in existing)
            )
        ):
            raise SampleFailure("runtime root must be a new or empty directory")
        resolved = configured.resolve()
        repository_root = root.parent.resolve(strict=True)
        if resolved == repository_root or resolved.is_relative_to(repository_root):
            raise SampleFailure("runtime root must be outside the repository")
        configured.mkdir(parents=True, exist_ok=True)
        report = _facade_attr("run_all", run_all)(
            root,
            resolved,
            allow_host_execution=args.allow_host_execution,
            sample_patterns=sample_patterns,
            force_regeneration=(
                source_cache_control.force_regeneration
                if source_cache_control is not None
                else False
            ),
            jobs=args.jobs,
            flavor_selectors=tuple(args.flavor),
            native_packages=args.native_package,
            pipeline_model=args.model,
        )
        emit_report(report)
    return 0 if report["passed"] else 1
