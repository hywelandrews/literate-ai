---
namespace: unprompted
version: 1.0.0
display_name: Native-Child Transaction Ledger
profiles:
  - application
  - frontend
sample: false
inheritable: false
provides:
  - name: literate-ai.frontend-application
    version: 1.0.0
    interface: null
  - name: application.web-frontend
    version: 1.0.0
    interface: null
requires:
  - requirement_id: child-transaction-journal-interface
    capability: unprompted.child-transaction-journal
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: child-transaction-journal
    capability: unprompted.child-transaction-journal
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/frontend-application/SKILL.md
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-specification-planning/SKILL.md
workflow_definition:
  uri: workflows/production/staging/workflow.md
routing_policy:
  uri: routing/production/staging/routing.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: application.web-frontend
  - slot_id: ui
    axis: implementation.ui-framework
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: packages
    axis: packaging
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: zero-or-one
    capability_contract: sample.portable-app
  - slot_id: toolchain
    axis: toolchain
    cardinality: zero-or-one
    capability_contract: sample.portable-app
entrypoints:
  - name: page
    kind: web-application
    path: page
acceptance_contracts: []
source_dependencies: []
---
# Native-Child Transaction Ledger

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It resolves a 3-Component transitive chain (`unprompted/native-child-ledger` ->
`unprompted/child-transaction-journal` -> `unprompted/custody-identity-verifier` [Python])
over 4 dependency edges under the `staging` workflow and routing policy.

It demonstrates ADR 0062 & ADR 0066 atomic `litai project native-child` scaffolding and
transaction recovery ledgers (`plan-add`, `plan-revise`, `apply`, `status`, `recover`).

## Interactive visualization and acceptance

Render an interactive journal pipeline (`plan-add` / `plan-revise` -> `custody-check` ->
`journal-commit` / `recover`) with animated child slots and a retained-parent refusal guard.
Provide a `Native children` slider (1–8, initial 4) and `Plan add`, `Plan revise`,
`Apply journal`, and `Crash & recover` buttons.
