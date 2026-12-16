---
namespace: unprompted
version: 1.0.0
display_name: Bounded Repair & Oracle Quarantine Controller
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.bounded-repair-controller
    version: 1.0.0
    interface: interfaces/bounded-repair-controller.md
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
  uri: workflows/production/staging/workflow.md
routing_policy:
  uri: routing/production/staging/routing.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: unprompted.bounded-repair-controller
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
# Bounded Repair & Oracle Quarantine Controller

Enforce bounded 3-attempt repair budgets, private oracle isolation, and terminal
custody-drift refusal for authored native graph qualification as a Python Component.
