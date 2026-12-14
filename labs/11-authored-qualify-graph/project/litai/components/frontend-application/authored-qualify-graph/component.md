---
namespace: unprompted
version: 1.0.0
display_name: Authored Graph Qualification & Receipts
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
  - requirement_id: bounded-repair-controller-interface
    capability: unprompted.bounded-repair-controller
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: bounded-repair-controller
    capability: unprompted.bounded-repair-controller
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
  - requirement_id: receipt-tree-projector-interface
    capability: unprompted.receipt-tree-projector
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: receipt-tree-projector
    capability: unprompted.receipt-tree-projector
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
# Authored Graph Qualification & Receipts

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It resolves a 3-Component fan-out (`unprompted/authored-qualify-graph` ->
`unprompted/bounded-repair-controller` [Python] + `unprompted/receipt-tree-projector` [JS])
over 4 dependency edges with 5 Flavors (`javascript`, `python`, `macos`, `make`, `zip`)
under the `staging` workflow and routing policy.

It covers `litai project qualify plan/apply` (ADR 0072), typed bounded repair loops
(ADRs 0069/0087), independent promotion authoring (ADR 0070), retained receipt promotion
(`retained-project-promotion-evidence@1`, ADR 0058), and the hierarchical HTML receipt
tree explorer (ADR 0060).

## Interactive visualization and acceptance

Render a split qualification loop and hierarchical receipt tree explorer on the canvas.
Provide a `Repair budget` slider (1–3, initial 3) and buttons for `Run qualify plan/apply`,
`Inject repairable fault`, and `Promote retained receipt`.
