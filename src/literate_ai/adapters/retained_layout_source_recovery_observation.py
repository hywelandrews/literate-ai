"""Complete no-follow observations of one journaled source recovery direction.

Only prefixes of this journal's steps justify new physical frame changes. The
result is passive data: it restores neither leases nor execution authority.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes

from .retained_layout_recovery import read_layout_recovery_intent
from .retained_layout_source_observation import (
    _close_namespace_frames,
    _exists,
    _scan_exact,
)
from .retained_layout_source_recovery_graph import recovery_frontiers, recovery_graph
from .retained_layout_source_recovery_journal import (
    StoredSourceRecoveryJournal,
    read_source_recovery_journal,
)
from .retained_layout_source_reservation import (
    _git,
    read_source_placement_reservation,
)
from .retained_project_inputs import _directory_access, _root


@dataclass(frozen=True, slots=True)
class SourceRecoveryObservation:
    identity: str
    canonical_bytes: bytes

    def to_dict(self):
        return json.loads(self.canonical_bytes)


def _progress(root, reservation, plan, moves, forest):
    with _directory_access(root) as access:
        states = []
        for row in moves:
            old, new = (
                _exists(access, root, row["source"]),
                _exists(access, root, row["target"]),
            )
            if old == new:
                raise ValueError("Source recovery has ambiguous move coordinates")
            states.append(new)
        count = sum(states)
        if states != [True] * count + [False] * (len(states) - count):
            raise ValueError("Source recovery is outside its original move frontier")
        published = forest is not None and _exists(access, root, forest["target"])
        access.require_current()
    if forest is not None:
        with _directory_access(reservation.path) as access:
            if _exists(access, reservation.path, "forest") == published or (
                count and not published
            ):
                raise ValueError("Source recovery has ambiguous forest coordinates")
            access.require_current()
    frontiers = recovery_frontiers(plan)
    if (count, bool(published)) not in frontiers:
        raise ValueError("Source recovery moved against its reviewed direction")
    return frontiers.index((count, bool(published))), count, bool(published)


def observe_source_recovery(
    project_root: Path, journal: StoredSourceRecoveryJournal
) -> SourceRecoveryObservation:
    """Observe exact causal progress; never infer a new recovery direction."""
    if type(journal) is not StoredSourceRecoveryJournal:
        raise TypeError("Typed source recovery journal required")
    require_source_recovery_tip = load_symbol(
        "literate_ai.adapters.retained_layout_source_recovery_history",
        "require_source_recovery_tip",
    )

    require_source_recovery_tip(journal)
    root = _root(Path(project_root))
    document = journal.to_dict()

    def reopen():
        return read_source_recovery_journal(
            journal.path,
            project_root=root,
            reservation_path=Path(document["reservation_path"]),
            expected_reservation_identity=document["reservation_identity"],
            expected_identity=journal.identity,
        )

    if reopen() != journal:
        raise ValueError("Source recovery journal changed")
    reservation = read_source_placement_reservation(
        root,
        Path(document["reservation_path"]),
        expected_identity=document["reservation_identity"],
    )
    source = reservation.plan.to_dict()
    record = reservation.to_dict()
    intent = read_layout_recovery_intent(
        Path(source["intent_path"]),
        project_root=root,
        expected_identity=source["intent_identity"],
    )
    moves, forest = source["geometry"]["moves"], record["forest"]
    plan = document["reviewed_plan"]
    progress, count, published = _progress(root, reservation, plan, moves, forest)
    expected, digests, rules, staged, staged_rules, _, _ = recovery_graph(
        reservation, intent.to_dict(), document, progress
    )
    git = record["git_administration"]
    if canonical_json_bytes(_git(root)) != canonical_json_bytes(git):
        raise ValueError("Source recovery Git administration differs")
    observed = _scan_exact(root, expected, digests, rules, git=git)
    staged_observed = {}
    if staged:
        staged_observed = _scan_exact(
            reservation.path / "forest", staged, {}, staged_rules
        )
    if (
        canonical_json_bytes(_git(root)) != canonical_json_bytes(git)
        or reopen() != journal
    ):
        raise ValueError("Source recovery inputs changed during observation")
    if _progress(root, reservation, plan, moves, forest) != (
        progress,
        count,
        published,
    ):
        raise ValueError("Source recovery frontier changed during observation")
    _close_namespace_frames(root, observed, digests=digests, git=git)
    if staged_observed:
        _close_namespace_frames(reservation.path / "forest", staged_observed)
    require_source_recovery_tip(journal)
    result = {
        "schema": "literate-ai/initial-source-recovery-observation@1",
        "project_root": str(root),
        "journal_identity": journal.identity,
        "direction": plan["direction"],
        "progress": progress,
        "complete": progress == len(plan["steps"]),
        "moved_count": count,
        "forest_published": published,
        "nodes": [
            {"path": name, "physical": node} for name, node in sorted(observed.items())
        ],
        "staged_forest_nodes": [
            {"path": name, "physical": node}
            for name, node in sorted(staged_observed.items())
        ],
        "live_custody_checked": False,
        "qualified": False,
    }
    return SourceRecoveryObservation(
        canonical_identity(result).uri, canonical_json_bytes(result)
    )
