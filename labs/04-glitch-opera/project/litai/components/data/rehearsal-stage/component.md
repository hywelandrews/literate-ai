---
namespace: unprompted
version: 1.0.0
display_name: Nervous Rectangle Rehearsal Stage
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.rehearsal-stage
    version: 1.0.0
    interface: interfaces/rehearsal-stage.md
  - name: sample.portable-app
    version: 1.0.0
    interface: null
requires: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-application-implementation/SKILL.md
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
    capability_contract: sample.portable-app
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: stage
    kind: portable-application
    path: stage
acceptance_contracts: []
source_dependencies: []
---
# Nervous Rectangle Rehearsal Stage

Own the eighteen-rectangle choreography, dark HSL backdrop progression, and
single-oscillator 55-Hz sawtooth drone parameters consumed by the Glitch Opera
browser application.
