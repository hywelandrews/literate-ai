"""Current read-only physical observations of recorded interrupted HTML output.

Saved records select expected evidence, never a writer or source exclusion. A
new descriptor context compares all original file bindings and the complete
deterministic generation. Publication and source revalidation remain separate.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

from literate_ai._lazy import load_symbol
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.html_trees import HtmlTreeRenderRequest
from literate_ai.contracts.identity import ContentIdentity, canonical_json_bytes
from literate_ai.storage import FileSystemCAS

from .html_tree_file_custody import (
    CUSTODY_MEMORY_RESERVATION,
    _decode,
    visit_html_tree_file_custody,
)
from .html_tree_journal import JOURNAL_STORAGE_RESERVATION
from .html_tree_journal_observation import _nonfinite, _unique_fields
from .html_tree_output_initialization import _initial_index, _node, _read_at, _signature
from .html_tree_published_generation import observe_published_html_tree_generation
from .repository_refresh import _local_identity_wire
from .retained_project_inputs import _root

_ISSUER = object()
_CONTROL_MEMORY = 16 * 3 * 4096 + 65536


class RecordedHtmlTreeOutput:
    """One original read-only restart observation; never an output owner."""

    __slots__ = ("_values",)

    def __init__(self, values, *, _issuer):
        if _issuer is not _ISSUER:
            raise TypeError("html.tree.original-restart-observation-required")
        object.__setattr__(self, "_values", values)

    def __setattr__(self, name, value):
        raise TypeError("restart observations are immutable")

    def require_current(self, *, reserved_memory_bytes=0):
        self._values[0](reserved_memory_bytes=reserved_memory_bytes)

    @property
    def tree(self):
        """Historical source commitments; this is not a source observation."""
        self._values[1]()
        return self._values[2]

    @property
    def staged(self):
        self._values[1]()
        return self._values[3]

    @property
    def generation_path(self):
        self._values[1]()
        return self._values[4]

    @property
    def generation_state(self):
        self._values[1]()
        return self._values[6]

    @property
    def retained_memory_bytes(self):
        self._values[1]()
        return self._values[5]

    def to_dict(self):
        self.require_current()
        return {
            "kind": "tree-html-restart-observation",
            "generation_state": self._values[6],
            "generation_manifest": self.staged.manifest.to_dict(),
            "source_identity": self.tree.identity.uri,
            "original_file_bindings_verified": True,
            "deterministic_generation_verified": True,
            "current_source_verified": False,
            "current_publication_verified": False,
            "grants_output_ownership": False,
            "grants_source_exclusion": False,
        }

    def __copy__(self):
        raise TypeError("restart observations cannot be copied")

    def __deepcopy__(self, memo):
        raise TypeError("restart observations cannot be copied")

    def __reduce__(self):
        raise TypeError("restart observations cannot be restored")


def _checkpoint(content, expected):
    if type(content) is not bytes or not 0 < len(content) <= 4096:
        raise ValueError("html.tree.bounded-restart-checkpoint-required")
    if "sha256:" + hashlib.sha256(content).hexdigest() != expected.uri:
        raise ValueError("html.tree.restart-checkpoint-identity-differs")
    try:
        value = json.loads(
            content, object_pairs_hook=_unique_fields, parse_constant=_nonfinite
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("html.tree.restart-checkpoint-incomplete") from None
    if (
        type(value) is not dict
        or set(value)
        != {
            "schema",
            "project_node",
            "source_node",
            "output_node",
            "namespace_node",
            "namespace_owner",
            "stage",
            "grants_output_ownership",
            "descendant_file_custody_verified_after_restart",
        }
        or value["schema"] != "literate-ai/tree-html-output-checkpoint@1"
        or value["grants_output_ownership"] is not False
        or value["descendant_file_custody_verified_after_restart"] is not False
        or type(value["stage"]) is not dict
        or set(value["stage"])
        != {"name", "node", "owner", "payload_node", "metadata_node"}
        or type(value["stage"]["name"]) is not str
        or re.fullmatch(r"\.staging-[0-9a-f]{32}", value["stage"]["name"]) is None
        or canonical_json_bytes(value) != content
    ):
        raise ValueError("html.tree.restart-checkpoint-invalid")
    return value


def _members(descriptor, expected):
    remaining = set(expected)
    with os.scandir(descriptor) as entries:
        for entry in entries:
            if entry.name not in remaining:
                raise ValueError("html.tree.foreign-restart-output-member")
            remaining.remove(entry.name)
    if remaining:
        raise ValueError("html.tree.restart-output-member-missing")


@contextmanager
def observe_recorded_html_tree_output(
    project_root,
    request,
    *,
    checkpoint_bytes,
    expected_checkpoint_identity,
    custody_reference,
    generation_manifest,
    store,
    require_evidence_current,
    reserved_external_memory_bytes=0,
    _reserved_external_storage_bytes=0,
    _index_observation=None,
):
    """Reopen a complete original stage or moved generation, with no index yet.

    The caller independently binds the expected checkpoint and original journal.
    An existing index belongs to a separate publication observation. Every read
    is bounded; no lock, directory, output file or CAS object is created here.
    A private live canonical-writer handle can separately join its actual index
    during an acknowledged recovery; serialized snapshots cannot select it.
    """
    if os.name != "posix":
        raise ValueError("html.tree.native-restart-observation-unsupported")
    if (
        not isinstance(request, HtmlTreeRenderRequest)
        or not isinstance(expected_checkpoint_identity, ContentIdentity)
        or not isinstance(custody_reference, BlobRef)
        or not isinstance(generation_manifest, BlobRef)
        or not isinstance(store, FileSystemCAS)
        or not callable(require_evidence_current)
    ):
        raise TypeError("html.tree.typed-restart-observation-required")
    limits = request.limits
    if (
        type(_reserved_external_storage_bytes) is not int
        or not 0
        <= _reserved_external_storage_bytes
        <= limits.max_retained_generation_bytes
    ):
        raise ValueError("html.tree.restart-observation-storage-policy-exceeded")
    if (
        type(reserved_external_memory_bytes) is not int
        or reserved_external_memory_bytes < 0
    ):
        raise ValueError("html.tree.restart-observation-memory-policy-exceeded")
    base_memory = (
        reserved_external_memory_bytes + _CONTROL_MEMORY + CUSTODY_MEMORY_RESERVATION
    )
    if base_memory > limits.max_metadata_memory_bytes:
        raise ValueError("html.tree.restart-observation-memory-policy-exceeded")
    require_evidence_current()
    checkpoint = _checkpoint(checkpoint_bytes, expected_checkpoint_identity)
    custody_root = _decode(store, custody_reference)
    count, record_bytes = (
        custody_root.get("record_count"),
        custody_root.get("record_bytes"),
    )
    if (
        type(count) is not int
        or count <= 0
        or type(record_bytes) is not int
        or record_bytes <= 0
        or record_bytes + custody_reference.size + _reserved_external_storage_bytes
        > limits.max_retained_generation_bytes
    ):
        raise ValueError("html.tree.restart-custody-budget-invalid")
    custody_memory = CUSTODY_MEMORY_RESERVATION + 2048 * count
    reserved = reserved_external_memory_bytes + _CONTROL_MEMORY + custody_memory
    if reserved > limits.max_metadata_memory_bytes:
        raise ValueError("html.tree.restart-observation-memory-policy-exceeded")
    project = _root(Path(project_root))
    output = _root(project / request.output_root)
    source = _root(project / request.source_root)
    namespace = project / request.namespace_path
    index = project / request.index_path
    if (
        not output.is_relative_to(project)
        or not source.is_relative_to(project)
        or namespace.parent != output
    ):
        raise ValueError("html.tree.restart-selection-outside-project")
    store_path = _root(store.root)
    if (
        store_path.is_relative_to(source)
        or source.is_relative_to(store_path)
        or store_path.is_relative_to(output)
        or output.is_relative_to(store_path)
    ):
        raise ValueError("html.tree.restart-store-overlaps-source-or-output")
    wrapper = namespace / checkpoint["stage"]["name"]
    owned_index_path, committed_index, additional_namespace_entries = (
        None,
        False,
        frozenset(),
    )
    index_includes_evidence = False
    if _index_observation is not None:
        from .html_tree_recorded_recovery_index import RecordedRecoveryIndexObservation

        _require_recovery_index_selection = load_symbol(
            "literate_ai.adapters.html_tree_recovery_index",
            "_require_recovery_index_selection",
        )

        index_includes_evidence = (
            type(_index_observation) is RecordedRecoveryIndexObservation
        )
        owned_index_path, committed_index, additional_namespace_entries = (
            _require_recovery_index_selection(_index_observation, project, request)
        )
    generation_name = "g-" + generation_manifest.digest
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    active, process = True, os.getpid()

    def expected_node(path, expected):
        if _local_identity_wire(_node(_root(path).lstat())) != expected:
            raise ValueError("html.tree.original-restart-directory-differs")

    with ExitStack() as stack:

        def open_directory(name, parent, expected):
            descriptor = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, descriptor)
            node = os.fstat(descriptor)
            if (
                _local_identity_wire(_node(node)) != expected
                or node.st_uid != os.geteuid()
            ):
                raise ValueError("html.tree.original-restart-directory-differs")
            return descriptor

        expected_node(project, checkpoint["project_node"])
        expected_node(output, checkpoint["output_node"])
        store_node = _node(store_path.lstat())
        output_fd = open_directory(output, None, checkpoint["output_node"])
        namespace_fd = open_directory(
            namespace.name, output_fd, checkpoint["namespace_node"]
        )
        wrapper_fd = open_directory(
            wrapper.name, namespace_fd, checkpoint["stage"]["node"]
        )
        try:
            os.stat(generation_name, dir_fd=namespace_fd, follow_symlinks=False)
        except FileNotFoundError:
            state = "staged"
            generation_path, generation_parent, generation_leaf = (
                wrapper / "payload",
                wrapper_fd,
                "payload",
            )
        else:
            state = "generation-visible"
            generation_path, generation_parent, generation_leaf = (
                namespace / generation_name,
                namespace_fd,
                generation_name,
            )
        generation_fd = open_directory(
            generation_leaf, generation_parent, checkpoint["stage"]["payload_node"]
        )
        metadata_fd = open_directory(
            "metadata", generation_fd, checkpoint["stage"]["metadata_node"]
        )
        held = (
            (namespace_fd, output_fd, namespace.name),
            (wrapper_fd, namespace_fd, wrapper.name),
            (generation_fd, generation_parent, generation_leaf),
            (metadata_fd, generation_fd, "metadata"),
        )
        signatures = tuple(
            _signature(os.fstat(descriptor)) for descriptor, _parent, _name in held
        )

        def paths_current():
            if not active or os.getpid() != process:
                raise ValueError("html.tree.restart-observation-ended")
            if not index_includes_evidence:
                require_evidence_current()
            expected_node(project, checkpoint["project_node"])
            expected_node(output, checkpoint["output_node"])
            if (
                _local_identity_wire(_node(os.fstat(output_fd)))
                != checkpoint["output_node"]
                or _node(_root(store_path).lstat()) != store_node
            ):
                raise ValueError("html.tree.restart-parent-custody-changed")
            for (descriptor, parent, name), expected in zip(
                held, signatures, strict=True
            ):
                if (
                    _signature(os.fstat(descriptor)) != expected
                    or _signature(os.stat(name, dir_fd=parent, follow_symlinks=False))
                    != expected
                ):
                    raise ValueError("html.tree.restart-directory-custody-changed")
            if _index_observation is not None:
                _index_observation.require_current()
            if os.path.lexists(index) and not committed_index:
                raise ValueError("html.tree.restart-observation-index-present")

        def control_current(descriptor, description):
            if type(description) is not dict or set(description) != {
                "signature",
                "identity",
            }:
                raise ValueError("html.tree.restart-control-binding-invalid")
            signature, content = _read_at(descriptor, "owner.json", 4096)
            if (
                _local_identity_wire(signature) != description["signature"]
                or "sha256:" + hashlib.sha256(content).hexdigest()
                != description["identity"]
            ):
                raise ValueError("html.tree.original-restart-control-differs")
            return len(content)

        def controls_current():
            paths_current()
            size = control_current(namespace_fd, checkpoint["namespace_owner"])
            size += control_current(wrapper_fd, checkpoint["stage"]["owner"])
            _members(
                namespace_fd,
                {"owner.json", wrapper.name}
                | ({generation_name} if state == "generation-visible" else set())
                | additional_namespace_entries,
            )
            _members(
                wrapper_fd,
                {"owner.json"} | ({"payload"} if state == "staged" else set()),
            )
            paths_current()
            return size

        def original_files_current():
            names = {
                "control": {"payload"} if state == "staged" else set(),
                "payload": {"metadata"},
                "metadata": set(),
            }
            page_count, page_bytes, metadata_bytes = 0, 0, 0

            def visit(value):
                nonlocal page_count, page_bytes, metadata_bytes
                paths_current()
                group, name, size = value["group"], value["name"], value["size"]
                maximum = (
                    4096
                    if group == "control"
                    else limits.max_page_bytes
                    if group == "payload" and name != "manifest.json"
                    else max(limits.max_index_bytes, limits.max_descriptor_bytes)
                )
                if size > maximum:
                    raise ValueError("html.tree.restart-file-byte-policy-exceeded")
                if group == "payload" and name != "manifest.json":
                    page_count += 1
                    page_bytes += size
                elif group != "control":
                    metadata_bytes += size
                if (
                    page_count > limits.max_pages
                    or page_bytes > limits.max_total_generated_bytes
                    or metadata_bytes > limits.max_descriptor_total_bytes
                    or 2 * (page_bytes + metadata_bytes)
                    + control_bytes
                    + record_bytes
                    + custody_reference.size
                    + JOURNAL_STORAGE_RESERVATION
                    + _reserved_external_storage_bytes
                    + min(65536, limits.max_page_bytes)
                    > limits.max_retained_generation_bytes
                ):
                    raise ValueError("html.tree.restart-output-storage-policy-exceeded")
                parent = {
                    "control": wrapper_fd,
                    "payload": generation_fd,
                    "metadata": metadata_fd,
                }[group]
                descriptor = os.open(
                    name,
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                    dir_fd=parent,
                )
                try:
                    before = os.fstat(descriptor)
                    if (
                        _local_identity_wire(_signature(before)) != value["signature"]
                        or not stat.S_ISREG(before.st_mode)
                        or before.st_nlink != 1
                        or before.st_size != size
                    ):
                        raise ValueError("html.tree.original-restart-file-differs")
                    digest, read = hashlib.sha256(), 0
                    while read <= size:
                        block = os.read(descriptor, min(65536, size - read + 1))
                        if not block:
                            break
                        read += len(block)
                        digest.update(block)
                    if (
                        read != size
                        or "sha256:" + digest.hexdigest() != value["identity"]
                        or _signature(os.fstat(descriptor)) != _signature(before)
                        or _signature(
                            os.stat(name, dir_fd=parent, follow_symlinks=False)
                        )
                        != _signature(before)
                    ):
                        raise ValueError("html.tree.original-restart-file-differs")
                finally:
                    os.close(descriptor)
                names[group].add(name)
                paths_current()

            visited = visit_html_tree_file_custody(
                store,
                custody_reference,
                request_identity=request.identity,
                generation_manifest=generation_manifest,
                checkpoint_identity=expected_checkpoint_identity,
                maximum_records=count,
                max_memory_bytes=custody_memory,
                visit=visit,
            )
            if visited != count:
                raise ValueError("html.tree.restart-file-count-differs")
            for group, descriptor in (
                ("control", wrapper_fd),
                ("payload", generation_fd),
                ("metadata", metadata_fd),
            ):
                _members(descriptor, names[group])
            paths_current()

        try:
            control_bytes = controls_current()
            original_files_current()
            tree, staged, files = stack.enter_context(
                observe_published_html_tree_generation(
                    generation_path,
                    generation_manifest,
                    request,
                    revalidate_parent_paths=paths_current,
                    reserved_memory_bytes=reserved,
                )
            )
            if (
                _index_observation is not None
                and _index_observation.content != _initial_index(request, staged)
            ):
                raise ValueError("html.tree.recovery-index-content-differs")
            reader_memory = (
                8192
                * (
                    3 * tree.index.member_count
                    + 3 * len(tree.index.shards)
                    + 2 * staged.page_count
                    + 32
                )
                + 32 * limits.max_index_bytes
            )
            retained = (
                reserved
                + tree.index.metadata_memory_bound
                + reader_memory
                + files.retained_memory_bytes
            )
            if (
                2 * (staged.page_bytes + staged.metadata_bytes)
                + record_bytes
                + custody_reference.size
                + control_bytes
                + JOURNAL_STORAGE_RESERVATION
                + _reserved_external_storage_bytes
                + min(65536, limits.max_page_bytes)
                > limits.max_retained_generation_bytes
            ):
                raise ValueError("html.tree.restart-output-storage-policy-exceeded")

            def require_current(*, reserved_memory_bytes=0):
                if (
                    type(reserved_memory_bytes) is not int
                    or reserved_memory_bytes < 0
                    or retained + reserved_memory_bytes
                    > limits.max_metadata_memory_bytes
                ):
                    raise ValueError(
                        "html.tree.restart-observation-memory-policy-exceeded"
                    )
                controls_current()
                original_files_current()
                files.require_current(reserved_memory_bytes=reserved_memory_bytes)
                controls_current()

            require_current()
            yield RecordedHtmlTreeOutput(
                (
                    require_current,
                    paths_current,
                    tree,
                    staged,
                    generation_path,
                    retained,
                    state,
                    (project, request, source, namespace, checkpoint["source_node"]),
                    owned_index_path if committed_index else None,
                    _index_observation,
                ),
                _issuer=_ISSUER,
            )
            require_current()
        finally:
            try:
                stack.__exit__(*sys.exc_info())
            finally:
                active = False
