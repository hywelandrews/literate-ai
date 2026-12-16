"""Read-only recovery planning over original intent and fresh native/source views.

Planning creates no lock, cache, temporary file, publication owner or output.
The resulting identity is for separate explicit acknowledgement, never a grant.
"""

from __future__ import annotations

import json
import os
import weakref
from contextlib import contextmanager, nullcontext
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.cache_directories import require_cache_directory_current
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.html_trees import HtmlTreeViewDeclaration
from literate_ai.contracts.identity import canonical_identity, canonical_json_bytes
from literate_ai.storage import FileSystemCAS

from . import html_tree_render as render
from .html_tree_intent import (
    HTML_TREE_INTENT_MEMORY_RESERVATION,
    observe_initial_html_tree_intent,
)
from .html_tree_journal import JOURNAL_MEMORY_RESERVATION
from .html_tree_journal_observation import (
    JOURNAL_OBSERVATION_MEMORY_RESERVATION,
    _private_directory,
    observe_html_tree_journal,
)
from .html_tree_output_initialization import _node
from .html_tree_recovery_index import RECOVERY_OPERATION_MEMORY_RESERVATION
from .html_tree_recovery_source import observe_recovery_html_tree_source
from .html_tree_restart_observation import observe_recorded_html_tree_output
from .html_tree_state_paths import (
    STATE_PATH_MEMORY_RESERVATION,
    observe_html_tree_authority_paths,
    observe_html_tree_state_paths,
)
from .repository_refresh import _local_identity_wire
from .retained_project_inputs import _root


def _original_plan(content, root, declaration, request, framework, renderer):
    # Initial planning records physical nodes, not source payloads. Reconstruct
    # that exact closed historical document from independently selected current
    # authority; do not decode an untrusted document into replacement authority.
    output = {
        "schema": "literate-ai/initial-tree-html-output-plan@1",
        "request_identity": request.identity.uri,
        "project_node": _local_identity_wire(_node(root.lstat())),
        "output_node": _local_identity_wire(
            _node(_root(root / request.output_root).lstat())
        ),
        "namespace": request.namespace_path,
        "index": request.index_path,
        "namespace_absent": True,
        "index_absent": True,
        "generation_published": False,
    }
    expected = {
        "schema": "literate-ai/retained-tree-html-plan@1",
        "action": "initialize",
        "root": str(root),
        "declaration": declaration.to_dict(),
        "resolved_request": request.to_dict(),
        "renderer_identity": renderer.to_dict(),
        "framework_distribution_identity": (
            framework.framework_distribution_identity.to_dict()
        ),
        "schema_catalog_release": framework.schema_catalog_release,
        "source_node": render._source_node(root, request.source_root),
        "output_plan": output,
    }
    if content != canonical_json_bytes(expected):
        raise ValueError("html.tree.original-plan-context-differs")
    return expected


@contextmanager
def _observe_html_tree_recovery_candidate(
    root,
    declaration,
    *,
    state_root,
    require_declaration_current,
    _index_observation=None,
    _index_factory=None,
    _reserved_external_memory_bytes=0,
    _completed_initial_publication=False,
    _observe_changed_source=False,
):
    """Plan finishing an original stage or moved generation with an absent index.

    The private completed-initial mode also requires its exact read-only index
    factory and four complete records; it cannot authorize a new publication.
    The private intent's current original inode signature must agree with its
    independently rederived prepared journal intent. Complete output and current
    source are reopened before and after constructing the plan. Existing indices,
    partial journals and legacy attempts without complete custody evidence refuse.
    """
    if (
        os.name != "posix"
        or not isinstance(declaration, HtmlTreeViewDeclaration)
        or not callable(require_declaration_current)
    ):
        raise TypeError("html.tree.typed-recovery-plan-context-required")
    require_declaration_current()
    if type(_observe_changed_source) is not bool or (
        _observe_changed_source and not _completed_initial_publication
    ):
        raise TypeError("html.tree.changed-source-requires-read-only-publication")
    if _completed_initial_publication:
        _initial_status_index_factory = load_symbol(
            "literate_ai.adapters.html_tree_publication_status",
            "_initial_status_index_factory",
        )

        if _index_factory is not _initial_status_index_factory:
            raise TypeError("html.tree.original-initial-status-factory-required")
    if (
        type(_reserved_external_memory_bytes) is not int
        or _reserved_external_memory_bytes < 0
    ):
        raise ValueError("html.tree.recovery-plan-memory-policy-exceeded")
    root = _root(Path(root))
    framework = render._framework()
    renderer = render._renderer_identity(framework)
    request = declaration.resolve(renderer)
    evidence_memory = (
        HTML_TREE_INTENT_MEMORY_RESERVATION
        + JOURNAL_OBSERVATION_MEMORY_RESERVATION
        + RECOVERY_OPERATION_MEMORY_RESERVATION
        + JOURNAL_MEMORY_RESERVATION
        + _reserved_external_memory_bytes
        + STATE_PATH_MEMORY_RESERVATION
    )
    if evidence_memory >= request.limits.max_metadata_memory_bytes:
        raise ValueError("html.tree.recovery-plan-memory-policy-exceeded")
    source, output = (
        _root(root / request.source_root),
        _root(root / request.output_root),
    )
    source_node = render._source_node(root, request.source_root)
    project_node = _local_identity_wire(_node(root.lstat()))
    state = _root(Path(state_root))
    state_node = _private_directory(state)
    if (
        state.is_relative_to(source)
        or source.is_relative_to(state)
        or state.is_relative_to(output)
        or output.is_relative_to(state)
    ):
        raise ValueError("html.tree.state-overlaps-source-or-output")
    target_identity = canonical_identity(
        {
            "schema": "literate-ai/tree-html-publication-target@1",
            "project_node": project_node,
            "index": str(root / request.index_path),
        }
    )
    managed = state / "tree-html"
    target = managed / target_identity.digest
    cas_root = target / "cas"
    nodes = {}
    for path in (managed, target, cas_root):
        nodes[path] = _private_directory(path)
        require_cache_directory_current(path, kind="object", project_root=state)

    def authority_current():
        require_declaration_current()
        if render._framework() != framework:
            raise ValueError("html.tree.recovery-authority-changed")
        coordinates_current()
        state_current()

    with (
        observe_html_tree_authority_paths(
            root, source, project_node, source_node
        ) as coordinates_current,
        observe_html_tree_state_paths(state, state_node, nodes) as state_current,
        observe_initial_html_tree_intent(
            target / "intent.json", require_current=authority_current
        ) as (intent, intent_current),
    ):
        original = _original_plan(
            intent.content, root, declaration, request, framework, renderer
        )
        prepared = canonical_identity(
            {
                "plan_identity": intent.identity.uri,
                "request_identity": request.identity.uri,
                "target_identity": target_identity.uri,
                "intent_signature": _local_identity_wire(intent.signature),
            }
        )

        def evidence_paths_current():
            intent_current()

        with observe_html_tree_journal(
            target / "journal",
            expected_prepared_identity=prepared,
            max_memory_bytes=request.limits.max_metadata_memory_bytes,
        ) as (journal, journal_current):
            if (
                journal.complete_records != (4 if _completed_initial_publication else 3)
                or journal.recorded_phase
                != (
                    "published"
                    if _completed_initial_publication
                    else "generation-staged"
                )
                or journal.incomplete_or_corrupt_record is not None
            ):
                raise ValueError(
                    "html.tree.completed-initial-publication-journal-required"
                    if _completed_initial_publication
                    else "html.tree.complete-staged-recovery-journal-required"
                )
            data = json.loads(journal.complete_record_contents[2])["data"]
            if (
                set(data)
                != {
                    "source_identity",
                    "generation_manifest",
                    "output_checkpoint",
                    "file_custody",
                }
                or type(data["output_checkpoint"]) is not dict
            ):
                raise ValueError("html.tree.complete-recovery-checkpoint-required")
            checkpoint = data["output_checkpoint"]
            reserved = json.loads(journal.complete_record_contents[1])["data"]
            if (
                reserved != {"namespace_node": checkpoint.get("namespace_node")}
                or checkpoint.get("project_node") != project_node
                or checkpoint.get("output_node")
                != original["output_plan"]["output_node"]
                or checkpoint.get("source_node") != source_node
            ):
                raise ValueError("html.tree.original-recovery-bindings-differ")

            def evidence_current():
                evidence_paths_current()
                journal_current()

            evidence_current()
            store = FileSystemCAS(cas_root, create=False)
            if _index_factory is not None and _index_observation is not None:
                raise ValueError("html.tree.ambiguous-recovery-index-observation")
            index_context = (
                nullcontext((_index_observation, None))
                if _index_factory is None
                else _index_factory(
                    root=root,
                    request=request,
                    target=target,
                    checkpoint=checkpoint,
                    original_plan_identity=intent.identity,
                    initial_data=data,
                    require_evidence_current=evidence_current,
                    available_memory_bytes=request.limits.max_metadata_memory_bytes
                    - evidence_memory,
                    **(
                        {
                            "initial_published": json.loads(
                                journal.complete_record_contents[3]
                            )["data"]
                        }
                        if _completed_initial_publication
                        else {}
                    ),
                )
            )
            with index_context as (selected_index, status_evidence):
                extra_memory = getattr(status_evidence, "additional_memory_bytes", 0)
                extra_storage = getattr(status_evidence, "additional_storage_bytes", 0)
                if (
                    type(extra_memory) is not int
                    or extra_memory < 0
                    or evidence_memory + extra_memory
                    >= request.limits.max_metadata_memory_bytes
                ):
                    raise ValueError("html.tree.recovery-plan-memory-policy-exceeded")
                with observe_recorded_html_tree_output(
                    root,
                    request,
                    checkpoint_bytes=canonical_json_bytes(checkpoint),
                    expected_checkpoint_identity=canonical_identity(checkpoint),
                    custody_reference=BlobRef.from_dict(data["file_custody"]),
                    generation_manifest=BlobRef.from_dict(data["generation_manifest"]),
                    store=store,
                    require_evidence_current=evidence_current,
                    reserved_external_memory_bytes=evidence_memory + extra_memory,
                    _reserved_external_storage_bytes=extra_storage,
                    _index_observation=selected_index,
                ) as recorded:
                    if recorded.tree.identity.uri != data["source_identity"]:
                        raise ValueError("html.tree.original-recovery-source-differs")
                    with observe_recovery_html_tree_source(
                        root,
                        request,
                        recorded_output=recorded,
                        require_authority_current=authority_current,
                        _require_original_source_identity=not _observe_changed_source,
                    ) as current:
                        result = {
                            "schema": "literate-ai/retained-tree-html-recovery-plan@1",
                            "action": "finish-initial-publication",
                            "root": str(root),
                            "declaration": declaration.to_dict(),
                            "original_plan_identity": intent.identity.uri,
                            "request_identity": request.identity.uri,
                            "renderer_identity": renderer.uri,
                            "framework_distribution_identity": (
                                framework.framework_distribution_identity.uri
                            ),
                            "target_identity": target_identity.uri,
                            "journal_record_identities": list(
                                journal.record_identities[:3]
                            ),
                            "checkpoint_identity": canonical_identity(checkpoint).uri,
                            "file_custody": data["file_custody"],
                            "generation_manifest": recorded.staged.manifest.to_dict(),
                            "generation_state": recorded.generation_state,
                            "source_identity": current.tree.identity.uri,
                            "source_member_count": current.tree.index.member_count,
                            "current_source_verified": True,
                            "writes_authorized": False,
                            "requires_acknowledgement": True,
                        }
                        evidence_current()
                        if status_evidence is not None:
                            status_evidence.validate(result, recorded.staged)
                        plan_bytes = canonical_json_bytes(result)
                        if len(plan_bytes) > 65536:
                            raise ValueError(
                                "html.tree.recovery-plan-byte-policy-exceeded"
                            )
                        issued = HtmlTreeRecoveryCandidate(_issuer=_CANDIDATE_ISSUER)
                        _CANDIDATES[issued] = {
                            "plan_bytes": plan_bytes,
                            "status_evidence": status_evidence,
                            "permits_new_publication_authorization": (
                                _index_factory is None
                                and _index_observation is None
                                and not _completed_initial_publication
                            ),
                            "root": root,
                            "request": request,
                            "state": state,
                            "target": target,
                            "checkpoint": checkpoint,
                            "recorded": recorded,
                            "source": current,
                            "intent_bytes": len(intent.content),
                            "prepared_identity": prepared,
                            "original_intent_signature": _local_identity_wire(
                                intent.signature
                            ),
                            "initial_journal_record_identities": tuple(
                                journal.record_identities
                            ),
                            "authority_current": authority_current,
                            "evidence_current": evidence_current,
                        }
                        try:
                            # The enclosing source context closes with its own full
                            # independent capture. Rights are issued only after an
                            # additional explicit candidate.require_current().
                            yield issued
                            if status_evidence is not None:
                                status_evidence.validate(result, recorded.staged)
                        finally:
                            _CANDIDATES.pop(issued, None)
            evidence_current()


_CANDIDATE_ISSUER = object()
_CANDIDATES = weakref.WeakKeyDictionary()


def _candidate_record(candidate):
    if type(candidate) is not HtmlTreeRecoveryCandidate:
        raise TypeError("html.tree.original-recovery-candidate-required")
    record = _CANDIDATES.get(candidate)
    if record is None:
        raise ValueError("html.tree.recovery-candidate-context-ended")
    record["authority_current"]()
    return record


class HtmlTreeRecoveryCandidate:
    """One live fully verified candidate, never restored from its plan data."""

    __slots__ = ("__weakref__",)

    def __init__(self, *, _issuer):
        if _issuer is not _CANDIDATE_ISSUER:
            raise TypeError("html.tree.original-recovery-candidate-required")

    @property
    def plan(self):
        return json.loads(_candidate_record(self)["plan_bytes"])

    def require_current(self):
        record = _candidate_record(self)
        record["source"].require_current()
        record["evidence_current"]()

    def __copy__(self):
        raise TypeError("recovery candidates cannot be copied")

    def __deepcopy__(self, memo):
        raise TypeError("recovery candidates cannot be copied")

    def __reduce__(self):
        raise TypeError("recovery candidates cannot be restored")


def plan_html_tree_recovery(
    root,
    declaration,
    *,
    state_root,
    require_declaration_current,
    recovery_attempt=None,
):
    from .html_tree_rerender_state import _target_has_rerender_history

    if _target_has_rerender_history(root, declaration, state_root):
        plan_html_tree_rerender_recovery = load_symbol(
            "literate_ai.adapters.html_tree_rerender_recovery",
            "plan_html_tree_rerender_recovery",
        )

        return plan_html_tree_rerender_recovery(
            root,
            declaration,
            state_root=state_root,
            require_declaration_current=require_declaration_current,
            attempt=recovery_attempt,
        )
    if recovery_attempt is not None:
        from .html_tree_continuation_plan import plan_html_tree_continuation

        return plan_html_tree_continuation(
            root,
            declaration,
            attempt=recovery_attempt,
            state_root=state_root,
            require_declaration_current=require_declaration_current,
        )
    with _observe_html_tree_recovery_candidate(
        root,
        declaration,
        state_root=state_root,
        require_declaration_current=require_declaration_current,
    ) as candidate:
        result = candidate.plan
    return result
