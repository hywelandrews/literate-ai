---
namespace: unprompted
version: 1.0.0
display_name: Action DAG, LAN Cache, Shadow & Release Train Engine
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.action-dag-release-train
    version: 1.0.0
    interface: interfaces/action-dag-release-train.md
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
    capability_contract: unprompted.action-dag-release-train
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
# Action DAG, LAN Cache, Shadow & Release Train Engine

Coordinate production action-DAG scheduling, verified LAN/HTTP shared cache hits, continuous shadow qualification, tiered CI selection, and `litai release plan --dry-run` as a Python Component.
