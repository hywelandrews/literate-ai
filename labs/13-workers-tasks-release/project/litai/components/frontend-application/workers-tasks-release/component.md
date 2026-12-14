---
namespace: unprompted
version: 1.0.0
display_name: Workers, Tasks, DAG Cache & Release Train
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
  - requirement_id: worker-telemetry-bus-interface
    capability: unprompted.worker-telemetry-bus
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: worker-telemetry-bus
    capability: unprompted.worker-telemetry-bus
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
  - requirement_id: task-queue-coordinator-interface
    capability: unprompted.task-queue-coordinator
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: task-queue-coordinator
    capability: unprompted.task-queue-coordinator
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
  - requirement_id: action-dag-release-train-interface
    capability: unprompted.action-dag-release-train
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: action-dag-release-train
    capability: unprompted.action-dag-release-train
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
  uri: workflows/production/workflow.md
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
# Workers, Tasks, DAG Cache & Release Train

## Canonical authority and interface

This Track II capstone is a self-contained Literate AI 1.5.1 project using ADR 0071
`litai/` containment. It composes 4 Components (`unprompted/workers-tasks-release` ->
`unprompted/worker-telemetry-bus` [JS], `unprompted/task-queue-coordinator` [Python],
`unprompted/action-dag-release-train` [Python]) over 6 dependency edges and 5 Flavors
(`javascript`, `python`, `macos`, `make`, `zip`) under the strictest `production`
workflow and strict no-fallback `staging` routing policy.

It demonstrates `litai worker align` & live worker telemetry, linked git worktrees,
`litai task queue` & cross-provider collaboration, action-DAG scheduling + verified LAN
shared caches + shadow qualification, tiered on-demand CI, and `litai release plan --dry-run`.

## Interactive visualization and acceptance

Render an interactive fleet & release-train console showing aligned workers with worktrees,
LAN action-DAG cache status, task-queue claims, and tiered CI / release-train dry-run
status. Provide an `Aligned workers` slider (1–6, initial 3) and `Align workers`,
`Toggle LAN cache`, `Claim next task`, and `Dry-run release plan` buttons.
