---
namespace: unprompted
version: 1.0.0
display_name: Hunk-Level 3-Way Merge & Compatibility Engine
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.hunk-merge-engine
    version: 1.0.0
    interface: interfaces/hunk-merge-engine.md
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
    capability_contract: unprompted.hunk-merge-engine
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
# Hunk-Level 3-Way Merge & Compatibility Engine

Own hunk-level 3-way text merge, minimal `diff3` conflict synthesis, and
unreachable-doc/unreferenced-asset holdback classification as a Python Component.
