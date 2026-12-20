"""CLI subcommands for documentation impact analysis and scoped docs validation."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from typing import Any

from .errors import CliFailure


def add_docs_parser(commands) -> None:
    """Register ``litai docs impact`` and ``litai docs check``."""

    docs = commands.add_parser(
        "docs",
        help="Analyze code-to-documentation impact and validate documentation graphs",
    )
    subcommands = docs.add_subparsers(dest="docs_command", required=True)

    impact = subcommands.add_parser(
        "impact",
        help=(
            "Compute affected documentation, matched impact-map rules, 1-hop "
            "link neighbors, and unmapped public surfaces for a diff"
        ),
    )
    impact.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project root path (default: current directory)",
    )
    impact.add_argument(
        "--base",
        default=None,
        help="Git base ref to diff against (e.g., origin/main)",
    )
    impact.add_argument(
        "--changed-file",
        action="append",
        default=[],
        help="Explicit changed file path (repeatable; overrides git diff)",
    )

    check = subcommands.add_parser(
        "check",
        help=(
            "Validate documentation graph, links, anchors, and optional "
            "Mermaid diagrams"
        ),
    )
    check.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Project root path (default: current directory)",
    )
    scope = check.add_mutually_exclusive_group()
    scope.add_argument(
        "--changed",
        action="store_true",
        help="Scope check reporting to docs impacted by changed files",
    )
    scope.add_argument(
        "--all",
        action="store_true",
        help="Check all declared project documentation (default)",
    )
    check.add_argument(
        "--base",
        default=None,
        help="Git base ref for --changed diff discovery",
    )
    check.add_argument(
        "--changed-file",
        action="append",
        default=[],
        help="Explicit changed file path when running with --changed",
    )


def docs_from_args(args: Namespace) -> tuple[dict[str, Any], int]:
    """Execute ``litai docs impact`` or ``litai docs check``."""
    from literate_ai.documentation_impact import (
        DocumentationImpactError,
        check_project_documentation,
        compute_documentation_impact,
    )

    target = Path(getattr(args, "path", ".") or ".")
    subcommand = getattr(args, "docs_command", None)
    try:
        if subcommand == "impact":
            report = compute_documentation_impact(
                target,
                base_ref=getattr(args, "base", None),
                changed_files=tuple(getattr(args, "changed_file", ()) or ()),
            )
            return report, 0
        if subcommand == "check":
            changed_only = bool(getattr(args, "changed", False))
            report = check_project_documentation(
                target,
                changed_only=changed_only,
                base_ref=getattr(args, "base", None),
                changed_files=tuple(getattr(args, "changed_file", ()) or ()),
            )
            return report, (0 if report["ok"] else 1)
    except DocumentationImpactError as exc:
        raise CliFailure(exc.code, exc.message) from exc
    raise CliFailure("cli.usage", f"unknown docs subcommand: {subcommand!r}")


__all__ = ["add_docs_parser", "docs_from_args"]
