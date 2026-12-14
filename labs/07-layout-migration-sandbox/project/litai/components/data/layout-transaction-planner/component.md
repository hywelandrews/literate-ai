---
namespace: unprompted
version: 1.0.0
display_name: Layout Migration Transaction Planner
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.layout-transaction-planner
    version: 1.0.0
    interface: interfaces/layout-transaction-planner.md
  - name: sample.portable-app
    version: 1.0.0
    interface: null
requires: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/python-portable-application/SKILL.md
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
    capability_contract: unprompted.layout-transaction-planner
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: export-contract
    kind: portable-application
    path: export-contract
acceptance_contracts: []
source_dependencies: []
---
# Layout Migration Transaction Planner

Own the O(1)-memory streaming planner, gitignored/Cargo `target/` hardlink skip
classifier, fail-closed symlink guard, and atomic rollback state machine as a Python
Component.
