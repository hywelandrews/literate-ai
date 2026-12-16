---
namespace: unprompted
version: 1.0.0
display_name: Roadmap Task Queue & Cross-Provider Coordinator
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.task-queue-coordinator
    version: 1.0.0
    interface: interfaces/task-queue-coordinator.md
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
  uri: workflows/production/workflow.md
routing_policy:
  uri: routing/production/staging/routing.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: unprompted.task-queue-coordinator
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
# Roadmap Task Queue & Cross-Provider Coordinator

Own the roadmap-backed `litai task queue` claim/checkpoint/72-hour-reclaim state machine and cross-provider collaboration contracts as a Python Component.
