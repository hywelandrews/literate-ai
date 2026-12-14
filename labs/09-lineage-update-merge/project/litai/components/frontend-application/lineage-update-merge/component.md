---
namespace: unprompted
version: 1.0.0
display_name: Lineage Update, Merge & Rebind Lab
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
  - requirement_id: hunk-merge-engine-interface
    capability: unprompted.hunk-merge-engine
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: hunk-merge-engine
    capability: unprompted.hunk-merge-engine
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
  - requirement_id: lineage-cache-resolver-interface
    capability: unprompted.lineage-cache-resolver
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: lineage-cache-resolver
    capability: unprompted.lineage-cache-resolver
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
# Lineage Update, Merge & Rebind Lab

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It composes a 3-Component fan-out (`unprompted/lineage-update-merge` ->
`unprompted/hunk-merge-engine` [Python] + `unprompted/lineage-cache-resolver` [JS])
over 4 dependency edges under the reviewed `staging` workflow and routing policy.

It covers:
- `litai update` hunk-level 3-way text merge & minimal `diff3` conflict markers.
- `documentation-unreachable` & `documentation-asset-unreferenced` holdback guards.
- Persistent `~/.cache/literate-ai/repository-lineage/` canonicalized partial-clone cache.
- `litai reparent` & ADR 0049 predecessor-origin continuity.
- `litai project lifecycle rebind-standard` & single-file HTML tree explorer.

## Interactive visualization and acceptance

Render a multi-lane pipeline showing parent lineage -> partial-clone blob filter ->
3-way hunk lanes (auto-merged, minimal `diff3` conflict, held-back asset) -> HTML tree
node preview. Provide a `Local edit overlap %` slider (0–100, initial 35) and buttons for
`Toggle ADR 0049 reparent`, `Toggle asset guard`, and `Plan rebind-standard`.
