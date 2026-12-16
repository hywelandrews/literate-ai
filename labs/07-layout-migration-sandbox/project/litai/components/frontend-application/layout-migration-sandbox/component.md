---
namespace: unprompted
version: 1.0.0
display_name: Layout Migration Sandbox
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
  - requirement_id: layout-transaction-planner-interface
    capability: unprompted.layout-transaction-planner
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: layout-transaction-planner
    capability: unprompted.layout-transaction-planner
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
  uri: workflows/production/staging/dev/workflow.md
routing_policy:
  uri: routing/production/staging/dev/routing.json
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
# Layout Migration Sandbox

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It composes `unprompted/layout-migration-sandbox` with
`unprompted/layout-transaction-planner` under the `dev` workflow.

It demonstrates every 1.5.1 layout migration guarantee:
- Optional positional `[path]` ergonomics (`litai project layout plan PATH --migration`).
- O(1) streaming SHA-256 digests and lifted 1,500-file planning limit for large repos.
- Skipping untracked gitignored build outputs and Cargo `target/` hardlinked `rustc`
  incremental `.o` artifacts while failing closed on symlinks and tracked hardlinks.
- Atomic journal rollback on post-migration failure (`litai project layout recover`).

## Interactive visualization and acceptance

Render a live streaming migration conveyor moving repository entries from legacy root
into `litai/`, routing Cargo `target/` hardlinks into a safe skip lane, and animating
transaction states (`planned`, `applied`, `rolled-back`). Provide a labeled
`Repository files` slider (200–5000, step 100, initial 2400) and `Plan migration`,
`Apply transaction`, and `Inject fault & rollback` buttons.
