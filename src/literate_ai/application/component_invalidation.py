"""Pure lock-diff invalidation decisions and ADR 0005 invalidation tables."""

from __future__ import annotations

from collections import deque

from literate_ai.contracts.capabilities import DependencyKind
from literate_ai.contracts.component_locking import ComponentLock, ComponentLockNode
from literate_ai.contracts.executable_components.invalidation import (
    ComponentChangeSurface,
    ComponentInvalidationDecision,
    ComponentInvalidationTable,
)

from .component_execution_planning import node_provider_resolution_identities

_BUILD_PROPAGATION_KINDS = frozenset(
    {
        DependencyKind.BUILD,
        DependencyKind.RUNTIME,
        DependencyKind.TOOLCHAIN,
        DependencyKind.PACKAGING,
        DependencyKind.DEPLOYMENT,
    }
)

_SURFACE_PRIORITY = {
    ComponentChangeSurface.PUBLIC_INTERFACE: 0,
    ComponentChangeSurface.TARGET_OR_FLAVOR: 1,
    ComponentChangeSurface.LOCAL_AUTHORITY: 2,
    ComponentChangeSurface.AUTHORED_ASSET: 3,
    ComponentChangeSurface.SOURCE_REPLACEMENT: 4,
}


def _flavor_selection_signature(node: ComponentLockNode) -> tuple[object, ...]:
    selection = node.target_flavor_selection
    return (
        selection.target_name,
        selection.target_profile_identity.uri,
        selection.selection_policy_identity.uri,
        tuple(
            (
                slot.slot.slot_id,
                tuple(selected.flavor_revision.uri for selected in slot.selected),
            )
            for slot in selection.slots
        ),
        tuple(item.uri for item in node.revision.selected_flavor_revisions),
    )


def _local_authority_signature(
    lock: ComponentLock,
    node: ComponentLockNode,
) -> tuple[object, ...]:
    rev = node.revision
    return (
        rev.version,
        rev.specification_set_identity.uri,
        tuple((item.kind, item.uri, item.identity.uri) for item in rev.specifications),
        tuple(
            (item.kind, item.uri, item.identity.uri) for item in rev.authoring_inputs
        ),
        (
            rev.workflow_definition.kind,
            rev.workflow_definition.uri,
            rev.workflow_definition.identity.uri,
        ),
        (
            rev.routing_policy.kind,
            rev.routing_policy.uri,
            rev.routing_policy.identity.uri,
        ),
        tuple(
            (item.kind, item.uri, item.identity.uri)
            for item in rev.acceptance_contracts
        ),
        tuple(item.identity.uri for item in rev.repository_sources),
        tuple(item.identity.uri for item in rev.flavor_requirements),
        node_provider_resolution_identities(lock, node),
    )


def _public_interface_signature(node: ComponentLockNode) -> tuple[str, ...]:
    return tuple(sorted(item.identity.uri for item in node.revision.public_interfaces))


def _asset_signature(node: ComponentLockNode) -> tuple[str, ...]:
    return tuple(sorted(item.identity.uri for item in node.revision.assets))


def _classify_node_changes(
    previous_lock: ComponentLock,
    previous_node: ComponentLockNode,
    current_lock: ComponentLock,
    current_node: ComponentLockNode,
) -> tuple[ComponentChangeSurface, ...]:
    surfaces: list[ComponentChangeSurface] = []
    if _public_interface_signature(previous_node) != _public_interface_signature(
        current_node
    ):
        surfaces.append(ComponentChangeSurface.PUBLIC_INTERFACE)
    if _flavor_selection_signature(previous_node) != _flavor_selection_signature(
        current_node
    ):
        surfaces.append(ComponentChangeSurface.TARGET_OR_FLAVOR)
    if _local_authority_signature(
        previous_lock, previous_node
    ) != _local_authority_signature(current_lock, current_node):
        surfaces.append(ComponentChangeSurface.LOCAL_AUTHORITY)
    if _asset_signature(previous_node) != _asset_signature(current_node):
        surfaces.append(ComponentChangeSurface.AUTHORED_ASSET)
    if not surfaces and previous_node.revision != current_node.revision:
        # Requirement satisfactions carry exact provider revisions. Their
        # custody can change even when a consumer's bound inputs do not.
        # Classified edge diffs, not whole lock-node equality, own that case.
        surfaces.append(ComponentChangeSurface.LOCAL_AUTHORITY)
    return tuple(surfaces)


def _consumer_maps(
    lock: ComponentLock,
) -> tuple[dict[str, set[str]], dict[str, set[str]], dict[str, set[str]]]:
    all_uris = {node.revision.identity.uri for node in lock.nodes}
    generation_consumers: dict[str, set[str]] = {uri: set() for uri in all_uris}
    build_consumers: dict[str, set[str]] = {uri: set() for uri in all_uris}
    validation_consumers: dict[str, set[str]] = {uri: set() for uri in all_uris}
    for edge in lock.edges:
        provider_uri = edge.provider_revision.uri
        consumer_uri = edge.consumer_revision.uri
        if edge.kind is DependencyKind.GENERATION:
            generation_consumers[provider_uri].add(consumer_uri)
        elif edge.kind in _BUILD_PROPAGATION_KINDS:
            build_consumers[provider_uri].add(consumer_uri)
        elif edge.kind is DependencyKind.VALIDATION:
            validation_consumers[provider_uri].add(consumer_uri)
    return generation_consumers, build_consumers, validation_consumers


def _bfs(seeds: set[str], adjacency: dict[str, set[str]]) -> set[str]:
    visited = set(seeds)
    queue = deque(sorted(seeds))
    while queue:
        current = queue.popleft()
        for neighbor in sorted(adjacency.get(current, ())):
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(neighbor)
    return visited


def _propagate_from_surfaces(
    lock: ComponentLock,
    direct_changes: dict[str, tuple[ComponentChangeSurface, ...]],
    *,
    extra_regenerate: set[str] | None = None,
    extra_rebuild: set[str] | None = None,
) -> tuple[set[str], set[str], set[str]]:
    generation_consumers, build_consumers, validation_consumers = _consumer_maps(lock)
    regenerate: set[str] = set(extra_regenerate or ())
    rebuild: set[str] = set(extra_rebuild or ())
    retest: set[str] = set()

    for uri, surfaces in direct_changes.items():
        for surface in surfaces:
            if surface is ComponentChangeSurface.PUBLIC_INTERFACE:
                regenerate.add(uri)
                # A concrete diff already names consumers whose bound
                # interface changed. Only hypothetical table cases lack that
                # precision and conservatively include every direct consumer.
                if extra_regenerate is None:
                    regenerate.update(generation_consumers.get(uri, ()))
                rebuild.add(uri)
                retest.add(uri)
            elif surface in {
                ComponentChangeSurface.LOCAL_AUTHORITY,
                ComponentChangeSurface.TARGET_OR_FLAVOR,
            }:
                regenerate.add(uri)
                rebuild.add(uri)
                retest.add(uri)
            else:
                rebuild.add(uri)
                retest.add(uri)

    rebuild |= regenerate
    rebuild = _bfs(rebuild, build_consumers)
    retest |= rebuild
    retest = _bfs(retest, build_consumers)
    retest = _bfs(retest, validation_consumers)
    return regenerate, rebuild, retest


def compute_invalidation_decision(
    previous_lock: ComponentLock | None,
    current_lock: ComponentLock,
    *,
    force_regeneration: bool = False,
    case_id: str = "lock-diff-invalidation",
) -> ComponentInvalidationDecision:
    """Compute an exact phase-typed invalidation decision from a lock diff.

    Propagates ``regenerate``, ``rebuild``, and ``retest`` strictly along
    phase-typed edges per ADR 0005. Unchanged sibling Components are excluded
    from all three action sets when ``previous_lock`` is provided and
    ``force_regeneration`` is false.
    """

    if not isinstance(current_lock, ComponentLock):
        raise TypeError("current_lock must be a ComponentLock")
    if previous_lock is not None and not isinstance(previous_lock, ComponentLock):
        raise TypeError("previous_lock must be a ComponentLock or None")
    if not isinstance(force_regeneration, bool):
        raise TypeError("force_regeneration must be boolean")

    by_uri = {
        node.revision.identity.uri: node.revision.identity
        for node in current_lock.nodes
    }
    all_revisions = tuple(by_uri[uri] for uri in sorted(by_uri))

    if force_regeneration:
        return ComponentInvalidationDecision(
            case_id,
            current_lock.root_revision,
            ComponentChangeSurface.LOCAL_AUTHORITY,
            all_revisions,
            all_revisions,
            all_revisions,
        )

    if previous_lock is None:
        return ComponentInvalidationDecision(
            case_id,
            current_lock.root_revision,
            ComponentChangeSurface.SOURCE_REPLACEMENT,
            (),
            all_revisions,
            all_revisions,
        )

    prev_by_coordinate = {
        node.revision.coordinate.uri: node for node in previous_lock.nodes
    }
    prev_coord_by_rev = {
        node.revision.identity.uri: node.revision.coordinate.uri
        for node in previous_lock.nodes
    }
    curr_coord_by_rev = {
        node.revision.identity.uri: node.revision.coordinate.uri
        for node in current_lock.nodes
    }

    def _generation_edge_sigs(
        lock: ComponentLock, rev_uri: str
    ) -> frozenset[tuple[str, str, str]]:
        return frozenset(
            (
                edge.requirement_id,
                edge.capability,
                edge.public_interface_identity.uri,
            )
            for edge in lock.edges
            if edge.consumer_revision.uri == rev_uri
            and edge.kind is DependencyKind.GENERATION
            and edge.public_interface_identity is not None
        )

    def _other_edge_sigs(
        lock: ComponentLock,
        rev_uri: str,
        coord_by_rev: dict[str, str],
    ) -> frozenset[tuple[str, str, str, str]]:
        return frozenset(
            (
                edge.kind.value,
                edge.requirement_id,
                edge.capability,
                coord_by_rev[edge.provider_revision.uri],
            )
            for edge in lock.edges
            if edge.consumer_revision.uri == rev_uri
            and edge.kind is not DependencyKind.GENERATION
        )

    direct_changes: dict[str, tuple[ComponentChangeSurface, ...]] = {}
    extra_regenerate: set[str] = set()
    extra_rebuild: set[str] = set()

    for curr_node in sorted(
        current_lock.nodes, key=lambda item: item.revision.identity.uri
    ):
        curr_uri = curr_node.revision.identity.uri
        coord_uri = curr_node.revision.coordinate.uri
        prev_node = prev_by_coordinate.get(coord_uri)
        if prev_node is None:
            direct_changes[curr_uri] = (ComponentChangeSurface.LOCAL_AUTHORITY,)
            continue
        surfaces = _classify_node_changes(
            previous_lock, prev_node, current_lock, curr_node
        )
        if surfaces:
            direct_changes[curr_uri] = surfaces
        prev_uri = prev_node.revision.identity.uri
        if _generation_edge_sigs(previous_lock, prev_uri) != _generation_edge_sigs(
            current_lock, curr_uri
        ):
            extra_regenerate.add(curr_uri)
        if _other_edge_sigs(
            previous_lock, prev_uri, prev_coord_by_rev
        ) != _other_edge_sigs(current_lock, curr_uri, curr_coord_by_rev):
            extra_rebuild.add(curr_uri)

    regenerate_set, rebuild_set, retest_set = _propagate_from_surfaces(
        current_lock,
        direct_changes,
        extra_regenerate=extra_regenerate,
        extra_rebuild=extra_rebuild,
    )

    if not rebuild_set:
        return ComponentInvalidationDecision(
            case_id,
            current_lock.root_revision,
            ComponentChangeSurface.SOURCE_REPLACEMENT,
            (),
            (current_lock.root_revision,),
            (current_lock.root_revision,),
        )

    if regenerate_set:
        primary_uri: str | None = None
        primary_surface = ComponentChangeSurface.LOCAL_AUTHORITY
        best_rank = 99
        for uri in sorted(regenerate_set):
            for surface in direct_changes.get(uri, ()):
                if surface in {
                    ComponentChangeSurface.PUBLIC_INTERFACE,
                    ComponentChangeSurface.TARGET_OR_FLAVOR,
                    ComponentChangeSurface.LOCAL_AUTHORITY,
                }:
                    rank = _SURFACE_PRIORITY[surface]
                    if rank < best_rank:
                        best_rank = rank
                        primary_uri = uri
                        primary_surface = surface
        if primary_uri is None:
            primary_uri = sorted(regenerate_set)[0]
            primary_surface = ComponentChangeSurface.LOCAL_AUTHORITY
    else:
        primary_uri = None
        primary_surface = ComponentChangeSurface.SOURCE_REPLACEMENT
        for uri in sorted(rebuild_set):
            surfaces = direct_changes.get(uri, ())
            if surfaces:
                primary_uri = uri
                primary_surface = surfaces[0]
                break
        if primary_uri is None:
            primary_uri = sorted(rebuild_set)[0]

    return ComponentInvalidationDecision(
        case_id,
        by_uri[primary_uri],
        primary_surface,
        tuple(by_uri[uri] for uri in sorted(regenerate_set)),
        tuple(by_uri[uri] for uri in sorted(rebuild_set)),
        tuple(by_uri[uri] for uri in sorted(retest_set)),
    )


def build_invalidation_table(
    component_lock: ComponentLock,
) -> ComponentInvalidationTable:
    """Build the canonical ADR 0005 invalidation table for one ComponentLock."""

    if not isinstance(component_lock, ComponentLock):
        raise TypeError("component_lock must be a ComponentLock")
    by_uri = {
        node.revision.identity.uri: node.revision.identity
        for node in component_lock.nodes
    }
    ordered_uris = tuple(sorted(by_uri))
    revisions = tuple(by_uri[uri] for uri in ordered_uris)

    decisions: list[ComponentInvalidationDecision] = []
    for index, uri in enumerate(ordered_uris):
        for surface in (
            ComponentChangeSurface.LOCAL_AUTHORITY,
            ComponentChangeSurface.TARGET_OR_FLAVOR,
            ComponentChangeSurface.PUBLIC_INTERFACE,
            ComponentChangeSurface.AUTHORED_ASSET,
        ):
            regenerate_set, rebuild_set, retest_set = _propagate_from_surfaces(
                component_lock, {uri: (surface,)}
            )
            case_id = f"node-{index:03d}-{surface.value}"
            decisions.append(
                ComponentInvalidationDecision(
                    case_id,
                    by_uri[uri],
                    surface,
                    tuple(by_uri[item] for item in sorted(regenerate_set)),
                    tuple(by_uri[item] for item in sorted(rebuild_set)),
                    tuple(by_uri[item] for item in sorted(retest_set)),
                )
            )
    decisions.sort(key=lambda item: item.case_id)
    return ComponentInvalidationTable(
        component_graph_identity=component_lock.identity,
        component_revisions=revisions,
        decisions=tuple(decisions),
    )


__all__ = [
    "build_invalidation_table",
    "compute_invalidation_decision",
]
