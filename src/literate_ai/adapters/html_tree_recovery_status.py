"""Cold, read-only recovery status over original and current native evidence."""

from __future__ import annotations

import json
import os
import re
from contextlib import ExitStack, contextmanager
from functools import partial

from literate_ai._lazy import load_symbol
from literate_ai.contracts.identity import ContentIdentity, canonical_identity

from .html_tree_journal import MAX_JOURNAL_RECORD_BYTES
from .html_tree_journal_observation import (
    _private_directory,
    _record,
    observe_html_tree_journal,
)
from .html_tree_output_initialization import _node
from .html_tree_recorded_recovery_index import _observe_recorded_recovery_index
from .html_tree_recovery_plan import (
    _candidate_record,
    _observe_html_tree_recovery_candidate,
)
from .html_tree_restart_observation import _members
from .repository_refresh import _local_identity_wire


class _StatusEvidence:
    def __init__(
        self, *, attempt, prepared, journal, current, index_state, published, request
    ):
        self.attempt = attempt
        self.prepared = prepared
        self.journal = journal
        self.current = current
        self.index_state = index_state
        self.published = published
        self.request = request

    def validate(self, plan, staged):
        self.current()
        if (
            self.journal.complete_records > 2
            and plan["generation_state"] != "generation-visible"
        ):
            raise ValueError("html.tree.recorded-recovery-generation-not-visible")
        approved = dict(plan, generation_state=self.prepared["generation_state"])
        if canonical_identity(approved).uri != self.prepared["recovery_plan_identity"]:
            raise ValueError("html.tree.recorded-recovery-plan-differs")
        if self.published is not None:
            expected = {
                "schema": "literate-ai/retained-tree-html-recovery-result@1",
                "plan_identity": self.prepared["recovery_plan_identity"],
                "original_plan_identity": plan["original_plan_identity"],
                "request_identity": plan["request_identity"],
                "generation_manifest": plan["generation_manifest"],
                "source_identity": plan["source_identity"],
                "index_path": self.request.index_path,
                "index_identity": self.published.get("index_identity"),
                "index_signature": self.published.get("index_signature"),
                "page_count": staged.page_count,
                "page_bytes": staged.page_bytes,
                "recovery_attempt": self.attempt,
                "published": True,
                "recovered": True,
                "original_journal_preserved": True,
                "current_state_verified": True,
            }
            if canonical_identity(self.published) != canonical_identity(expected):
                raise ValueError("html.tree.recorded-recovery-result-differs")

    def result(self, plan):
        self.current()
        return {
            "schema": "literate-ai/retained-tree-html-recovery-status@1",
            "recovery_attempt": self.attempt,
            "recorded_phase": self.journal.recorded_phase,
            "complete_records": self.journal.complete_records,
            "incomplete_record": self.journal.incomplete_or_corrupt_record,
            "index_state": self.index_state,
            "generation_manifest": plan["generation_manifest"],
            "source_identity": plan["source_identity"],
            "current_source_verified": True,
            "original_generation_files_verified": True,
            "original_index_inode_verified": self.index_state != "absent",
            "completed_record_verified": self.published is not None,
            "writes_authorized": False,
            "grants_output_ownership": False,
        }


@contextmanager
def _status_index_factory(
    *,
    attempt,
    root,
    request,
    target,
    checkpoint,
    original_plan_identity,
    initial_data,
    require_evidence_current,
    available_memory_bytes=None,
    _allow_continuation=True,
    _cleanup_observation=None,
):
    if not isinstance(attempt, str) or re.fullmatch(r"[0-9a-f]{32}", attempt) is None:
        raise ValueError("html.tree.recovery-attempt-invalid")
    if _allow_continuation and os.path.lexists(
        target / "recoveries" / attempt / "intent.json"
    ):
        _continuation_status_index_factory = load_symbol(
            "literate_ai.adapters.html_tree_continuation_status",
            "_continuation_status_index_factory",
        )

        with _continuation_status_index_factory(
            attempt=attempt,
            root=root,
            request=request,
            target=target,
            checkpoint=checkpoint,
            original_plan_identity=original_plan_identity,
            initial_data=initial_data,
            require_evidence_current=require_evidence_current,
            available_memory_bytes=available_memory_bytes,
        ) as result:
            yield result
        return
    parent, selected = target / "recoveries", target / "recoveries" / attempt
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    with ExitStack() as stack:
        paths = {}
        for path in (parent, selected):
            expected = _private_directory(path)
            descriptor = os.open(path, flags)
            stack.callback(os.close, descriptor)
            paths[path] = (descriptor, expected)

        def paths_current():
            require_evidence_current()
            for path, (descriptor, expected) in paths.items():
                if (
                    _private_directory(path) != expected
                    or _node(os.fstat(descriptor)) != expected
                ):
                    raise ValueError("html.tree.recovery-attempt-custody-changed")
            _members(paths[selected][0], {"journal"})

        paths_current()
        journal_path = selected / "journal"
        _private_directory(journal_path)
        journal_fd = os.open("journal", flags, dir_fd=paths[selected][0])
        stack.callback(os.close, journal_fd)
        _signature, content = _record(journal_fd, "0000.json")
        # The fixed small journal bound is enforced by _record before decoding.
        if len(content) > MAX_JOURNAL_RECORD_BYTES:
            raise ValueError("html.tree.recovery-journal-byte-policy-exceeded")
        try:
            first = json.loads(content)["data"]
            approved = ContentIdentity.parse_uri(first["recovery_plan_identity"])
            state = first["generation_state"]
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
            raise ValueError("html.tree.recovery-intent-incomplete") from None
        if state not in ("staged", "generation-visible"):
            raise ValueError("html.tree.recorded-recovery-state-invalid")
        expected = {
            "operation": "recover-initial",
            "recovery_plan_identity": approved.uri,
            "original_plan_identity": original_plan_identity.uri,
            "target_identity": canonical_identity(
                {
                    "schema": "literate-ai/tree-html-publication-target@1",
                    "project_node": _local_identity_wire(_node(root.lstat())),
                    "index": str(root / request.index_path),
                }
            ).uri,
            "checkpoint_identity": canonical_identity(checkpoint).uri,
            "generation_state": state,
        }
        journal, journal_current = stack.enter_context(
            observe_html_tree_journal(
                journal_path,
                expected_prepared_identity=canonical_identity(expected),
                max_memory_bytes=request.limits.max_metadata_memory_bytes,
            )
        )

        def evidence_current():
            paths_current()
            journal_current()

        data = [
            json.loads(content)["data"] for content in journal.complete_record_contents
        ]
        if len(data) > 1 and data[1] != {
            "namespace_node": checkpoint["namespace_node"],
            "generation_state": state,
        }:
            raise ValueError("html.tree.recorded-recovery-reservation-differs")
        published = data[3] if len(data) == 4 else None
        observation, index_state, index_current = None, "absent", evidence_current
        if len(data) > 2:
            staged = data[2]
            if (
                set(staged) != {"generation_manifest", "generation_node", "index"}
                or type(staged["index"]) is not dict
                or staged["generation_manifest"] != initial_data["generation_manifest"]
                or staged["generation_node"] != checkpoint["stage"]["payload_node"]
                or published is not None
                and (
                    published.get("index_identity") != staged["index"].get("identity")
                    or type(published.get("index_signature")) is not list
                    or len(published["index_signature"]) != 6
                )
            ):
                raise ValueError("html.tree.recorded-recovery-generation-differs")
            observation, index_state, index_current = stack.enter_context(
                _observe_recorded_recovery_index(
                    root,
                    request,
                    checkpoint,
                    staged["index"],
                    published=published,
                    require_evidence_current=evidence_current,
                    _cleanup_observation=_cleanup_observation,
                )
            )
        evidence = _StatusEvidence(
            attempt=attempt,
            prepared=expected,
            journal=journal,
            current=index_current,
            index_state=index_state,
            published=published,
            request=request,
        )
        yield observation, evidence
        index_current()


def observe_html_tree_recovery_status(
    root, declaration, *, attempt, state_root, require_declaration_current
):
    """Return current read-only facts, only after both native closing checks."""
    from .html_tree_rerender_state import _target_has_rerender_attempt

    if _target_has_rerender_attempt(root, declaration, state_root, attempt):
        observe_html_tree_rerender_recovery_status = load_symbol(
            "literate_ai.adapters.html_tree_rerender_recovery",
            "observe_html_tree_rerender_recovery_status",
        )

        return observe_html_tree_rerender_recovery_status(
            root,
            declaration,
            attempt=attempt,
            state_root=state_root,
            require_declaration_current=require_declaration_current,
        )
    with _observe_html_tree_recovery_candidate(
        root,
        declaration,
        state_root=state_root,
        require_declaration_current=require_declaration_current,
        _index_factory=partial(_status_index_factory, attempt=attempt),
    ) as candidate:
        candidate.require_current()
        record = _candidate_record(candidate)
        result = record["status_evidence"].result(candidate.plan)
    return result
