"""Lock-diff regressions for precise node generation and phase ownership."""

from __future__ import annotations

import unittest
from dataclasses import replace

from literate_ai.application.component_execution_planning import (
    plan_component_execution,
)
from literate_ai.application.component_invalidation import compute_invalidation_decision
from literate_ai.contracts.component_locking import ComponentLock
from literate_ai.contracts.provider_resolution import (
    ProviderCapabilitySet,
    ProviderResolutionDeclaration,
)
from tests.support.fixtures_test_component_execution_planning import _diamond_lock
from tests.support.fixtures_test_component_lock_contracts import identity


def _keys(lock: ComponentLock):
    coordinate_by_revision = {
        node.revision.identity: node.revision.coordinate.name for node in lock.nodes
    }
    plan = plan_component_execution(
        lock,
        model_identities={
            revision.uri: identity("model") for revision in coordinate_by_revision
        },
    )
    return {
        coordinate_by_revision[node.component_revision]: node.generation_key
        for node in plan.generation_plans
    }


class ComponentInvalidationTests(unittest.TestCase):
    def test_does_not_propagate_an_unconsumed_public_interface(self):
        previous = _diamond_lock(unused_money_interface="old")
        current = _diamond_lock(unused_money_interface="new")
        decision = compute_invalidation_decision(previous, current)
        money = next(
            node.revision.identity
            for node in current.nodes
            if node.revision.coordinate.name == "money"
        )
        self.assertEqual(decision.regenerate, (money,))
        self.assertEqual(_keys(previous)["pricing"], _keys(current)["pricing"])

    def test_shared_flavor_does_not_own_a_siblings_provider_resolution(self):
        declaration = ProviderResolutionDeclaration(
            "money-provider",
            "provider-a",
            ("x",),
            (),
            (ProviderCapabilitySet("provider-a", ("x", "y")),),
        )
        previous = _diamond_lock(money_provider=declaration)
        current = _diamond_lock(
            money_provider=replace(declaration, required_capabilities=("x", "y"))
        )
        before, after = _keys(previous), _keys(current)
        self.assertNotEqual(before["money"], after["money"])
        self.assertEqual(before["pricing"], after["pricing"])
        pricing = next(
            node.revision.identity
            for node in current.nodes
            if node.revision.coordinate.name == "pricing"
        )
        decision = compute_invalidation_decision(previous, current)
        self.assertNotIn(pricing, decision.regenerate)
