"""Zero-adapter argparse builders for heavy CLI command groups.

Keeping parser registration separate from adapter-heavy command handlers ensures
``litai --help``, ``litai --version``, and fast subcommands never eagerly import
packaging, cryptography, or shadow-isolation adapters just to construct the CLI
argument parser.
"""

from __future__ import annotations

import argparse
from typing import Any

from .errors import JsonArgumentParser

_SHADOW_DEFAULT_TIMEOUT_SECONDS = 30.0
_REVIEW_AUTHORITIES = ("human", "authorized-policy")


def add_execution_worker_arguments(parser: Any) -> None:
    """Install the provider-neutral worker grammar on one lifecycle verb."""

    parser.add_argument(
        "--worker",
        help=(
            "exact execution-worker ID; omission executes locally without loading a "
            "private worker catalog"
        ),
    )
    parser.add_argument(
        "--worker-param",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help=(
            "schema-declared parameter for the selected worker (repeatable; unknown "
            "names and values are rejected)"
        ),
    )
    parser.add_argument(
        "--worker-config",
        help=(
            "private execution-worker catalog (default: LITAI_WORKER_CONFIG or "
            "the resolved user configuration root)"
        ),
    )
    parser.add_argument(
        "--worker-timeout-seconds",
        type=int,
        default=3600,
        help="bounded lifecycle-dispatch timeout (default: 3600 seconds)",
    )
    parser.add_argument(
        "--worker-health-config",
        help=(
            "private health policy used to admit the selected worker before "
            "substantial lifecycle execution"
        ),
    )
    parser.add_argument(
        "--worker-health-poll-seconds",
        type=int,
        default=30,
        choices=range(1, 3601),
        help="active-job health polling interval when a health policy is selected",
    )


def _add_package_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("component", nargs="?", default=None)
    parser.add_argument("--project", default=".")
    parser.add_argument("--target", default="host")
    parser.add_argument("--flavor", action="append", default=[])
    parser.add_argument(
        "--model",
        help=(
            "pipeline model inherited by source generation; narrower Component, "
            "Flavor, or skill scopes may override it"
        ),
    )


def add_retained_unit_package_parser(commands) -> None:
    root = commands.add_parser(
        "retained-units", help="opt-in retained unit plans and archive inspection"
    )
    actions = root.add_subparsers(
        dest="retained_unit_command", required=True, parser_class=type(root)
    )
    actions.add_parser(
        "observe-tools", help="probe installed native FreeBSD pkg and libarchive tools"
    )
    for operation in (
        "plan",
        "inspect",
        "execution-plan",
        "execute",
        "verify-plan",
        "verify",
    ):
        parser = actions.add_parser(
            operation,
            help=(
                {
                    "plan": "read-only exact planning from historical assertions",
                    "inspect": "inspect archive bytes; grants no admission",
                    "execution-plan": "review current lifecycle and package intent",
                    "execute": "run authorized lifecycle and native unit packaging",
                    "verify-plan": "review original archive verification intent",
                    "verify": "verify original archives under fresh admission",
                }[operation]
            ),
        )
        parser.add_argument("--project", default=".")
        parser.add_argument("--target", default="host")
        parser.add_argument("--retained-project", required=True)
        parser.add_argument("--retained-project-profile", required=True)
        if operation in {"plan", "inspect"}:
            parser.add_argument("--custody-root", required=True)
            parser.add_argument(
                "--receipt", required=True, help="retained receipt identity"
            )
            parser.add_argument(
                "--planning-evidence",
                required=True,
                help="opt-in live-captured BOM observation joins for this receipt",
            )
        parser.add_argument(
            "--policy", required=True, help="explicit package policy JSON"
        )
        parser.add_argument(
            "--tools", required=True, help="native tool observations JSON"
        )
        if operation in {"plan", "inspect"}:
            parser.add_argument("--unit", help="include one selected unit's exact plan")
        if operation == "inspect":
            parser.add_argument(
                "--result", required=True, help="set-result index identity"
            )
            parser.add_argument(
                "--obj-dir", help="owned temporary inspection staging root"
            )
        if operation in {"verify-plan", "verify"}:
            parser.add_argument(
                "--original-evidence",
                help="explicit original receipt, run, LINK and package root assertions",
            )
            parser.add_argument("--custody-root", required=True)
            parser.add_argument(
                "--result", required=True, help="original set-result index identity"
            )
            parser.add_argument(
                "--verification-timeout-seconds",
                type=int,
                default=3600,
                help="original-byte custody lease, 1-10800 seconds (default: 3600)",
            )
        if operation == "execute":
            parser.add_argument(
                "--verification-evidence-output",
                help="write original verification assertions after admission",
            )
        if operation in {"execute", "verify"}:
            parser.add_argument("--authorize-retained-project", required=True)
            parser.add_argument("--authorize-unit-packages", required=True)
            parser.add_argument("--allow-host-execution", action="store_true")
            parser.add_argument("--build-dir")
            parser.add_argument("--obj-dir")
        add_execution_worker_arguments(parser)
        parser.set_defaults(
            specification=".",
            force_regeneration=False,
            retained_project_plan=True,
            authorize_retained_project=None,
            obj_dir=None,
        )


def add_retained_project_package_parser(commands) -> None:
    parser = commands.add_parser(
        "retained-project",
        help="run the complete retained lifecycle and verify its selected ZIP",
    )
    parser.add_argument("--project", default=".")
    parser.add_argument("--target", default="host")
    parser.add_argument("--retained-project", required=True)
    parser.add_argument("--retained-project-profile", required=True)
    parser.add_argument(
        "--provider-lock", required=True, help="current ZIP Component lock identity"
    )
    parser.add_argument("--retained-project-plan", action="store_true")
    parser.add_argument("--authorize-retained-project")
    parser.add_argument("--allow-host-execution", action="store_true")
    parser.add_argument("--build-dir")
    parser.add_argument("--obj-dir")
    add_execution_worker_arguments(parser)
    parser.set_defaults(specification=".", force_regeneration=False)


def add_package_parser(commands: argparse._SubParsersAction) -> None:
    package = commands.add_parser(
        "package",
        help="plan, build, and verify exact native packages for tagged Components",
        description=(
            "Plan one or more Flavor-selected native packages, construct them only "
            "after the full accepted lifecycle, or independently verify retained "
            "package bytes. No package command publishes to a registry."
        ),
    )
    package_commands = package.add_subparsers(
        dest="package_command", required=True, parser_class=type(package)
    )
    add_retained_unit_package_parser(package_commands)
    add_retained_project_package_parser(package_commands)
    plan = package_commands.add_parser(
        "plan", help="create a read-only multi-provider package declaration"
    )
    _add_package_common_arguments(plan)
    build = package_commands.add_parser(
        "build", help="run the accepted lifecycle and construct selected packages"
    )
    _add_package_common_arguments(build)
    build.add_argument("--jobs", type=int, default=1)
    build.add_argument("--force-regeneration", action="store_true")
    build.add_argument("--allow-host-execution", action="store_true")
    add_execution_worker_arguments(build)
    verify = package_commands.add_parser(
        "verify", help="independently verify the current retained package batch"
    )
    _add_package_common_arguments(verify)
    add_execution_worker_arguments(verify)


def add_shadow_lifecycle_parsers(actions: argparse._SubParsersAction) -> None:
    qualify = actions.add_parser(
        "qualify",
        help="plan or execute mapped upstream operations in isolated attempts",
    )
    qualify_actions = qualify.add_subparsers(dest="qualify_command", required=True)
    for name in ("plan", "apply"):
        sub = qualify_actions.add_parser(name)
        sub.add_argument("--shadow", required=True)
        target = sub.add_mutually_exclusive_group(required=True)
        target.add_argument("--branch", help="tracked shadow branch name")
        target.add_argument(
            "--pr-plan", metavar="SHA256", help="captured PR plan identity"
        )
        sub.add_argument(
            "--base-branch",
            help="optional tracked base branch for head-vs-base attribution",
        )
        sub.add_argument("--manifest", required=True)
        sub.add_argument("--replays", type=int, default=2)
        sub.add_argument(
            "--timeout-seconds", type=float, default=_SHADOW_DEFAULT_TIMEOUT_SECONDS
        )
        sub.add_argument(
            "--require-isolation",
            choices=("process-limited", "os-sandboxed"),
            default="process-limited",
        )
        if name == "apply":
            sub.add_argument("--expect-plan", required=True, metavar="SHA256")
            sub.add_argument("--acknowledge", action="store_true")

    repair = actions.add_parser(
        "repair",
        help="plan, test in shadow lanes, and export/rebase targeted upstream repairs",
    )
    repair_actions = repair.add_subparsers(dest="repair_command", required=True)
    for name in ("plan", "apply"):
        sub = repair_actions.add_parser(name)
        sub.add_argument("--shadow", required=True)
        sub.add_argument("--finding", required=True, metavar="SHA256")
        sub.add_argument("--patch", required=True)
        sub.add_argument("--manifest", required=True)
        sub.add_argument("--allow-after-rejection", action="store_true")
        sub.add_argument(
            "--require-isolation",
            choices=("process-limited", "os-sandboxed"),
            default="process-limited",
        )
        if name == "apply":
            sub.add_argument("--replays", type=int, default=2)
            sub.add_argument("--expect-plan", required=True, metavar="SHA256")
            sub.add_argument("--acknowledge", action="store_true")

    for name in ("export-plan", "export"):
        sub = repair_actions.add_parser(name)
        sub.add_argument("--shadow", required=True)
        sub.add_argument("--repair", required=True, metavar="SHA256")
        sub.add_argument("--target-branch", required=True)
        sub.add_argument("--manifest", required=True)
        sub.add_argument(
            "--require-isolation",
            choices=("process-limited", "os-sandboxed"),
            default="process-limited",
        )
        if name == "export":
            sub.add_argument("--replays", type=int, default=1)
            sub.add_argument("--destination")
            sub.add_argument("--expect-plan", required=True, metavar="SHA256")
            sub.add_argument("--acknowledge", action="store_true")

    reconcile = actions.add_parser(
        "reconcile",
        help="reconcile accepted upstream merges or retain rejected outcomes",
    )
    rec_actions = reconcile.add_subparsers(dest="reconcile_command", required=True)
    rec_accept = rec_actions.add_parser("accept")
    rec_accept.add_argument("--shadow", required=True)
    rec_accept.add_argument("--repair", required=True, metavar="SHA256")
    rec_accept.add_argument("--branch", required=True)
    rec_accept.add_argument("--manifest", required=True)
    rec_accept.add_argument("--replays", type=int, default=1)
    rec_accept.add_argument("--upstream-link")
    rec_accept.add_argument(
        "--require-isolation",
        choices=("process-limited", "os-sandboxed"),
        default="process-limited",
    )
    rec_accept.add_argument("--acknowledge", action="store_true")

    rec_reject = rec_actions.add_parser("reject")
    rec_reject.add_argument("--shadow", required=True)
    rec_reject.add_argument("--finding", required=True, metavar="SHA256")
    rec_reject.add_argument("--repair", metavar="SHA256")
    rec_reject.add_argument("--rationale", required=True)
    rec_reject.add_argument("--upstream-ref")
    rec_reject.add_argument("--upstream-link")
    rec_reject.add_argument("--branch")
    rec_reject.add_argument("--upstream-claims-green", action="store_true")
    rec_reject.add_argument("--manifest")
    rec_reject.add_argument("--upstream-test-manifest")
    rec_reject.add_argument("--retain-shadow-divergence", action="store_true")
    rec_reject.add_argument(
        "--require-isolation",
        choices=("process-limited", "os-sandboxed"),
        default="process-limited",
    )
    rec_reject.add_argument("--acknowledge", action="store_true")


def add_shadow_parser(commands: argparse._SubParsersAction) -> None:
    shadow = commands.add_parser(
        "shadow", help="plan a separate upstream shadow repository"
    )
    actions = shadow.add_subparsers(dest="shadow_command", required=True)
    plan = actions.add_parser(
        "plan", help="inspect exact local Git refs without fetching or writing"
    )
    plan.add_argument(
        "--upstream", required=True, help="local upstream Git repository root"
    )
    plan.add_argument("--shadow", required=True, help="new separate shadow destination")
    plan.add_argument(
        "--branch", action="append", help="selected upstream branch; defaults to main"
    )
    create = actions.add_parser(
        "create", help="create a separate Git shadow with exact initial source custody"
    )
    create.add_argument("--upstream", required=True)
    create.add_argument("--shadow", required=True)
    create.add_argument("--branch", action="append")
    create.add_argument("--expect-plan", required=True, metavar="SHA256")
    create.add_argument("--acknowledge", action="store_true")
    status = actions.add_parser(
        "status",
        help="reverify shadow custody and current upstream refs without writing",
    )
    status.add_argument("--shadow", required=True)
    sync = actions.add_parser(
        "sync", help="plan exact selected-branch changes without fetching or writing"
    )
    sync_actions = sync.add_subparsers(dest="sync_command", required=True)
    sync_plan = sync_actions.add_parser("plan")
    sync_plan.add_argument("--shadow", required=True)
    sync_plan.add_argument("--add-branch", action="append")
    sync_plan.add_argument("--remote", action="store_true")
    sync_apply = sync_actions.add_parser("apply")
    sync_apply.add_argument("--shadow", required=True)
    sync_apply.add_argument("--add-branch", action="append")
    sync_apply.add_argument("--remote", action="store_true")
    sync_apply.add_argument("--expect-plan", required=True, metavar="SHA256")
    sync_apply.add_argument("--acknowledge", action="store_true")
    sync_apply.add_argument("--resume", action="store_true")
    pr = actions.add_parser(
        "pr-plan", help="bind a GitHub PR base and head without fetching or writing"
    )
    pr_location = pr.add_mutually_exclusive_group(required=True)
    pr_location.add_argument("--upstream", help="local upstream Git repository root")
    pr_location.add_argument("--shadow", help="created shadow Git repository root")
    pr.add_argument(
        "--number", required=True, type=int, help="positive pull request number"
    )
    pr_capture = actions.add_parser(
        "pr-capture", help="custody an exact PR base and head in an isolated bare lane"
    )
    pr_capture.add_argument("--shadow", required=True)
    pr_capture.add_argument("--number", required=True, type=int)
    pr_capture.add_argument("--expect-plan", required=True, metavar="SHA256")
    pr_capture.add_argument("--acknowledge", action="store_true")
    pr_status = actions.add_parser(
        "pr-status", help="reverify captured PR source custody without writing"
    )
    pr_status.add_argument("--shadow", required=True)
    pr_status.add_argument("--plan-identity", required=True, metavar="SHA256")
    pr_operations = actions.add_parser(
        "pr-operations", help="bind declared PR operations and report execution gaps"
    )
    pr_operations.add_argument("--shadow", required=True)
    pr_operations.add_argument("--plan-identity", required=True, metavar="SHA256")
    pr_operations.add_argument("--manifest", required=True)
    pr_operations.add_argument(
        "--source-stage",
        help="reverify staged PR-head blobs and bind their exact inventory",
    )
    pr_operations.add_argument(
        "--check-forge",
        action="store_true",
        help="recheck the live PR and remote target branch during planning",
    )
    pr_source_plan = actions.add_parser(
        "pr-source-plan", help="plan exact PR blob staging without executing source"
    )
    pr_source_plan.add_argument("--shadow", required=True)
    pr_source_plan.add_argument("--plan-identity", required=True, metavar="SHA256")
    pr_source_plan.add_argument("--destination", required=True)
    pr_source_stage = actions.add_parser(
        "pr-source-stage", help="stage exact PR blobs in a separate directory"
    )
    pr_source_stage.add_argument("--shadow", required=True)
    pr_source_stage.add_argument("--plan-identity", required=True, metavar="SHA256")
    pr_source_stage.add_argument("--destination", required=True)
    pr_source_stage.add_argument("--expect-plan", required=True, metavar="SHA256")
    pr_source_stage.add_argument("--acknowledge", action="store_true")
    pr_source_status = actions.add_parser(
        "pr-source-status", help="reverify staged PR source against captured Git"
    )
    pr_source_status.add_argument("--shadow", required=True)
    pr_source_status.add_argument("--plan-identity", required=True, metavar="SHA256")
    pr_source_status.add_argument("--destination", required=True)
    add_shadow_lifecycle_parsers(actions)


def add_spec_parser(commands: argparse._SubParsersAction) -> None:
    spec = commands.add_parser(
        "spec", help="derive, review, accept, refresh, and compare specifications"
    )
    spec_commands = spec.add_subparsers(
        dest="spec_command", required=True, parser_class=JsonArgumentParser
    )

    corpus_format = spec_commands.add_parser(
        "format", help="preview or write canonical literate Markdown frontmatter"
    )
    corpus_format.add_argument("corpus", help="corpus directory or root spec.md")
    corpus_format.add_argument("--id-prefix", required=True)
    format_mode = corpus_format.add_mutually_exclusive_group()
    format_mode.add_argument(
        "--check", action="store_true", help="fail when formatting would change files"
    )
    format_mode.add_argument(
        "--write", action="store_true", help="atomically replace changed documents"
    )

    corpus_validate = spec_commands.add_parser(
        "validate", help="validate a layered corpus without changing it"
    )
    corpus_validate.add_argument("corpus", help="corpus directory or root spec.md")
    corpus_validate.add_argument("--id-prefix", required=True)

    corpus_explain = spec_commands.add_parser(
        "explain", help="show derived IDs, parents, references, and effective context"
    )
    corpus_explain.add_argument("corpus", help="corpus directory or root spec.md")
    corpus_explain.add_argument("--id-prefix", required=True)
    corpus_explain.add_argument("--node", help="explain one derived node ID")

    scxml_review = spec_commands.add_parser(
        "scxml-review",
        help="validate one exact SCXML chart and its explicit trace sidecars",
    )
    scxml_review.add_argument("chart", help="SCXML 1.0 chart to review")
    scxml_review.add_argument(
        "--trace",
        action="append",
        default=[],
        help="explicit .trace.json sidecar; repeat for every trace document",
    )

    attest = spec_commands.add_parser("attest")
    attest.add_argument("source")
    attest.add_argument("--signer", required=True)
    attest.add_argument("--machine", required=True)
    attest.add_argument("--key", required=True)

    intake = spec_commands.add_parser(
        "intake", help="review exact source for local static analysis"
    )
    intake_commands = intake.add_subparsers(dest="intake_command", required=True)
    intake_plan = intake_commands.add_parser(
        "plan", help="inspect a read-only source-bound review plan"
    )
    intake_plan.add_argument("source")
    intake_plan.add_argument("--file", dest="files", action="append", required=True)
    intake_plan.add_argument("--attestation", required=True)
    intake_plan.add_argument("--trust-key", required=True)
    intake_approve = intake_commands.add_parser(
        "approve", help="sign one freshly rechecked local static-intake plan"
    )
    intake_approve.add_argument("plan")
    intake_approve.add_argument("--source", required=True)
    intake_approve.add_argument("--attestation", required=True)
    intake_approve.add_argument("--actor", required=True)
    intake_approve.add_argument(
        "--authority", choices=("human", "authorized-policy"), default="human"
    )
    intake_approve.add_argument("--reason", required=True)
    intake_approve.add_argument("--key", required=True)
    intake_approve.add_argument("--acknowledge", action="store_true")
    intake_approve.add_argument("--expect-plan", required=True)
    intake_approve.add_argument("--output", required=True)

    skills = spec_commands.add_parser("skills")
    skills.add_argument("--skills", "--skills-root", dest="skills")

    status = spec_commands.add_parser("status")
    status.add_argument("project", nargs="?", default=".")
    status.add_argument("--component")
    status.add_argument("--json", action="store_true")

    merge = spec_commands.add_parser(
        "merge",
        help=(
            "reverse-adopt one hand-authored island in an already-managed project "
            "without quarantining the tree"
        ),
    )
    merge.add_argument("source", help="project-relative source island to adopt")
    merge.add_argument(
        "--project",
        default=".",
        help="already-managed literate-ai project root (default: current directory)",
    )
    merge.add_argument(
        "--component",
        required=True,
        help="new Component directory name under components/",
    )
    merge.add_argument(
        "--apply",
        action="store_true",
        help="write the proposed component.md; planning is the default",
    )

    derive = spec_commands.add_parser("derive")
    derive.add_argument("case")
    derive.add_argument("--skills", "--skills-root", dest="skills")
    derive.add_argument("--attestation")
    derive.add_argument("--trust-key")
    derive.add_argument(
        "--intake-review", help="exact signed permission for local static intake"
    )
    derive.add_argument(
        "--allow-authorized-policy-intake",
        action="store_true",
        help="separate caller opt-in to an authorized-policy intake review",
    )
    derive.add_argument(
        "--translator",
        choices=("static", "coding-cli"),
        default="static",
        help="use inert inventory or the coding-CLI translator (unavailable)",
    )
    derive.add_argument(
        "--allow-model-egress",
        action="store_true",
        help="authorize bounded classified source evidence to reach the selected model",
    )
    derive.add_argument("--model", help="explicit coding-CLI model selector")
    derive.add_argument(
        "--model-evidence-byte-budget",
        type=int,
        default=262_144,
        help="maximum UTF-8 source-evidence bytes admitted to one coding-agent call",
    )

    audit = spec_commands.add_parser("audit")
    audit.add_argument("case")
    audit.add_argument("--baseline", required=True)
    audit.add_argument("--skills", "--skills-root", dest="skills")
    audit.add_argument("--attestation")
    audit.add_argument("--trust-key")
    audit.add_argument(
        "--translator", choices=("static", "coding-cli"), default="static"
    )
    audit.add_argument("--allow-model-egress", action="store_true")
    audit.add_argument("--model")
    audit.add_argument("--model-evidence-byte-budget", type=int, default=262_144)

    review = spec_commands.add_parser("review")
    review.add_argument("bundle")
    review.add_argument(
        "--actor", help="review actor; required for authorized-policy review"
    )
    review.add_argument(
        "--authority",
        choices=_REVIEW_AUTHORITIES,
        default="human",
        help="truthful review authority; does not grant acceptance permission",
    )
    review.add_argument("--reason", default="reviewed exact source-backed draft")
    review.add_argument("--resolve", action="append", default=[])
    review.add_argument("--key")
    review.add_argument(
        "--component-graph",
        help=(
            "review and sign an explicit source-bound Component graph for static "
            "project promotion"
        ),
    )

    accept = spec_commands.add_parser("accept")
    accept.add_argument("case")
    accept.add_argument("bundle")
    accept.add_argument("--review", required=True)
    accept.add_argument("--target", required=True)
    accept.add_argument("--trust-key")
    accept.add_argument(
        "--allow-authorized-policy-intake",
        action="store_true",
        help="separate caller opt-in to signed policy intake review",
    )
    accept.add_argument(
        "--allow-authorized-policy-review",
        action="store_true",
        help=(
            "explicit operator opt-in to accept authorized-policy reviews; "
            "default accepts human reviews only"
        ),
    )
    project_destination = accept.add_mutually_exclusive_group()
    project_destination.add_argument(
        "--project-target",
        help=(
            "atomically create a canonical spec-only project with a complete "
            "Component and proposed language Flavors"
        ),
    )
    project_destination.add_argument(
        "--integrate-project",
        help=(
            "atomically create and register a source-free native child project "
            "inside an existing retained adopted project"
        ),
    )
    accept.add_argument(
        "--root-project",
        action="store_true",
        help=(
            "with --project-target, explicitly create a root project without "
            "inheriting a repository parent; default inheritance is unchanged"
        ),
    )
    accept.add_argument(
        "--authoring-source",
        help=(
            "select forward-generation authoring source for the new promoted "
            "project: 'inherited' (default) or 'framework-template' (ADR 0069)"
        ),
    )
    authoring_plan_mode = accept.add_mutually_exclusive_group()
    authoring_plan_mode.add_argument(
        "--plan-promotion-authoring",
        action="store_true",
        help=(
            "emit a read-only plan binding supplier, authoring closure, lineage, "
            "intent, and qualification profile without creating targets"
        ),
    )
    authoring_plan_mode.add_argument(
        "--acknowledge-promotion-authoring-plan",
        metavar="PLAN",
        help=(
            "acknowledge a reviewed promotion authoring plan JSON file or exact "
            "sha256 plan identity; required when applying --authoring-source "
            "framework-template"
        ),
    )
    replacement_mode = accept.add_mutually_exclusive_group()
    replacement_mode.add_argument(
        "--plan-native-child-replacement",
        action="store_true",
        help="plan replacement of an exact unqualified registered child",
    )
    replacement_mode.add_argument(
        "--replace-native-child",
        metavar="PLAN",
        help="apply a reviewed child replacement plan and retain recovery evidence",
    )
    accept.add_argument("--project-id")
    accept.add_argument(
        "--qualification-target",
        default="host",
        help="target name recorded in the promoted Component lock",
    )
    accept.add_argument(
        "--flavor",
        action="append",
        default=[],
        help=(
            "ordered +flavor/-flavor selector for the promoted qualification lock; "
            "repeatable"
        ),
    )
    accept.add_argument(
        "--qualification-profile",
        help=(
            "reviewed local execution profile to pin as the promoted Component's "
            "independent acceptance contract"
        ),
    )

    qualify = spec_commands.add_parser(
        "qualify",
        help="run measured clean generation, build, test, parity, and attestation",
    )
    qualify.add_argument("component")
    qualify.add_argument("--source", required=True)
    qualify.add_argument("--profile", required=True)
    qualify.add_argument("--output", required=True)
    qualify.add_argument("--key", help=argparse.SUPPRESS)
    qualify.add_argument(
        "--intake-trust-key",
        help="existing private trust key for the exact reviewed static-intake route",
    )
    qualify.add_argument(
        "--allow-authorized-policy-intake",
        action="store_true",
        help="separate caller opt-in to policy intake review during qualification",
    )
    qualify.add_argument("--signer", help=argparse.SUPPRESS)
    qualify.add_argument("--target", default="host")
    qualify.add_argument(
        "--model", help="explicit coding-model selector for each clean generation run"
    )
    qualify.add_argument("--flavor", action="append", default=[])
    qualify.add_argument("--scratch-root")
    qualify.add_argument(
        "--retained-evidence-store",
        help=(
            "explicit local immutable evidence store for captured library packages "
            "and qualification records, plus separate failed-run diagnostics; "
            "does not authorize importer admission"
        ),
    )
    qualify.add_argument(
        "--recertify-current-qualified",
        action="store_true",
        help=(
            "rerun and retain evidence for a qualified Component, atomically "
            "appending invalidation and fresh qualification history"
        ),
    )
    qualify.add_argument(
        "--prior-project-configuration",
        help=(
            "exact pre-rebind literate.project.json whose bytes match the historical "
            "promotion audit; accepted only for current-qualified recertification"
        ),
    )
    qualify.add_argument("--allow-host-execution", action="store_true")

    refresh = spec_commands.add_parser("refresh")
    refresh.add_argument("case")
    refresh.add_argument("--previous", required=True)
    refresh.add_argument("--changed-path", action="append", default=[])
    refresh.add_argument("--skills", "--skills-root", dest="skills")

    conformance = spec_commands.add_parser("conformance")
    conformance.add_argument("case")
    conformance.add_argument("--skills", "--skills-root", dest="skills")

    coverage = spec_commands.add_parser("coverage")
    coverage.add_argument("bundle")

    difference = spec_commands.add_parser("diff")
    difference.add_argument("left")
    difference.add_argument("right")


__all__ = [
    "add_execution_worker_arguments",
    "add_package_parser",
    "add_retained_project_package_parser",
    "add_retained_unit_package_parser",
    "add_shadow_lifecycle_parsers",
    "add_shadow_parser",
    "add_spec_parser",
]
