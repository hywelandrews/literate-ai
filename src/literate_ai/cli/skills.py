"""`litai skills`: behavioral skill routing, blinded ablation, and /correct checks.

Wraps:
- `src/literate_ai/skill_routing_evaluation.py` (`litai skills evaluate`),
- `src/literate_ai/skill_ablation_evaluation.py` (`litai skills ablate`), and
- `src/literate_ai/recurring_mistake_correction.py` (`litai skills mine-mistakes`,
  `litai skills check-enforcers`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from literate_ai.projects import ProjectError, discover_project
from literate_ai.recurring_mistake_correction import (
    ENFORCER_REPORT_SCHEMA,
    HISTORICAL_PROOF_SCHEMA,
    MISTAKE_CLUSTERS_SCHEMA,
    RecurringMistakeError,
    mine_recurring_mistake_clusters,
    run_structural_enforcers,
    verify_enforcers_against_history,
)
from literate_ai.skill_ablation_evaluation import (
    SKILL_ABLATION_SCORECARD_SCHEMA,
    SkillAblationEvaluationError,
    run_repository_prose_ablation_audit,
)
from literate_ai.skill_routing_evaluation import (
    DEFAULT_FIRE_THRESHOLD,
    DEFAULT_FRAGILE_THRESHOLD,
    SkillRoutingEvaluationError,
    evaluate_skill_routing,
)

from .errors import CliFailure

SKILL_ROUTING_EVALUATION_SCHEMA = "literate-ai/skill-routing-evaluation@1"


def _discover_required_project(path_value: str):
    try:
        project = discover_project(Path(path_value))
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    if project is None:
        raise CliFailure(
            "project.not_found", "no literate.project.json found from this path"
        )
    return project


def skills_evaluate_from_args(args) -> dict[str, Any]:
    """Run a synthetic prompt corpus against the project's real skill catalog."""

    project = _discover_required_project(getattr(args, "project", "."))
    fire_threshold = getattr(args, "fire_threshold", None)
    fragile_threshold = getattr(args, "fragile_threshold", None)
    try:
        report = evaluate_skill_routing(
            project,
            Path(args.corpus),
            fire_threshold=(
                DEFAULT_FIRE_THRESHOLD if fire_threshold is None else fire_threshold
            ),
            fragile_threshold=(
                DEFAULT_FRAGILE_THRESHOLD
                if fragile_threshold is None
                else fragile_threshold
            ),
        )
    except SkillRoutingEvaluationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    return {"schema": SKILL_ROUTING_EVALUATION_SCHEMA, **report.to_dict()}


def skills_ablate_from_args(args) -> dict[str, Any]:
    """Run the blinded 3-arm skill prose ablation audit over the project."""

    project = _discover_required_project(getattr(args, "project", "."))
    replicates = getattr(args, "replicates", 3)
    seed = getattr(args, "seed", "self-eval-001")
    output_path = getattr(args, "output", None)
    baseline_ref = getattr(args, "baseline_ref", None)
    try:
        scorecard = run_repository_prose_ablation_audit(
            project,
            replicates=replicates,
            seed=seed,
            baseline_ref=baseline_ref,
        )
    except SkillAblationEvaluationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    payload = scorecard.to_dict()
    if output_path:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return payload


def skills_mine_mistakes_from_args(args) -> dict[str, Any]:
    """Mine recurring git-history mistake clusters (>=2 occurrences)."""

    project = _discover_required_project(getattr(args, "project", "."))
    revision = getattr(args, "revision", "HEAD")
    max_commits = getattr(args, "max_commits", 1200)
    min_occurrences = getattr(args, "min_occurrences", 2)
    try:
        return mine_recurring_mistake_clusters(
            project.root,
            revision=revision,
            max_commits=max_commits,
            min_occurrences=min_occurrences,
        )
    except RecurringMistakeError as exc:
        raise CliFailure(exc.code, exc.message) from exc


def skills_check_enforcers_from_args(args) -> tuple[dict[str, Any], int]:
    """Execute recurring-mistake structural checks (and optional historical proof)."""

    project = _discover_required_project(getattr(args, "project", "."))
    prove_history = bool(getattr(args, "prove_history", False))
    enforcers = getattr(args, "enforcer", None)
    output_path = getattr(args, "output", None)
    try:
        if prove_history:
            result = verify_enforcers_against_history(project.root)
            exit_code = 0 if result["all_proven"] else 1
        else:
            result = run_structural_enforcers(
                project.root,
                enforcer_ids=tuple(enforcers) if enforcers else None,
            )
            exit_code = 0 if result["passed"] else 1
    except RecurringMistakeError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    if output_path:
        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return result, exit_code


def skills_mixin_from_args(args) -> dict[str, Any]:
    """Manage tracked external skill mixins (``litai skills mixin add|list|remove``)."""

    from literate_ai.adapters.project_validation import (
        FilesystemProjectValidationAdapter,
        ProjectValidationError,
    )
    from literate_ai.adapters.skill_mixins import (
        SkillMixinError,
        add_skill_mixin,
        list_skill_mixins,
        remove_skill_mixin,
    )
    from literate_ai.contracts import parse_override_spec
    from literate_ai.contracts._validation import ContractValidationError

    from .repository_fetch_deadlines import repository_fetch_deadlines_from_args

    project = _discover_required_project(getattr(args, "project", "."))
    subcommand = getattr(args, "skills_mixin_command", None)
    try:
        if subcommand == "list":
            return list_skill_mixins(project.root)
        if subcommand == "remove":
            return remove_skill_mixin(
                project.root,
                args.mixin_id,
                keep_local=bool(getattr(args, "keep_local", False)),
            )
        if subcommand == "add":
            deadlines = repository_fetch_deadlines_from_args(args)
            overrides = tuple(
                parse_override_spec(raw)
                for raw in (getattr(args, "override", None) or ())
            )
            return add_skill_mixin(
                project.root,
                args.source,
                mixin_id=getattr(args, "mixin_id", None),
                source_path=getattr(args, "source_path", None),
                include=tuple(getattr(args, "include", None) or ()),
                exclude=tuple(getattr(args, "exclude", None) or ()),
                overrides=overrides,
                deadline_policy=deadlines.policy,
                validator=lambda root: FilesystemProjectValidationAdapter().validate(
                    root,
                    require_authority_review=False,
                    include_test_receipt=False,
                ),
            )
    except SkillMixinError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except ContractValidationError as exc:
        raise CliFailure("skill_mixin.invalid", str(exc)) from exc
    except ProjectValidationError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    except ProjectError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    raise CliFailure("cli.usage", f"unknown skills mixin command: {subcommand!r}")


__all__ = [
    "ENFORCER_REPORT_SCHEMA",
    "HISTORICAL_PROOF_SCHEMA",
    "MISTAKE_CLUSTERS_SCHEMA",
    "SKILL_ABLATION_SCORECARD_SCHEMA",
    "SKILL_ROUTING_EVALUATION_SCHEMA",
    "skills_ablate_from_args",
    "skills_check_enforcers_from_args",
    "skills_evaluate_from_args",
    "skills_mine_mistakes_from_args",
    "skills_mixin_from_args",
]
