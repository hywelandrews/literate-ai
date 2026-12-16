---
namespace: unprompted
version: 1.0.0
display_name: Pentatonic Permit Score
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.pentatonic-score
    version: 1.0.0
    interface: interfaces/pentatonic-score.md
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
  uri: workflows/production/staging/dev/workflow.md
routing_policy:
  uri: routing/production/staging/dev/routing.json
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
  - name: score
    kind: portable-application
    path: score
acceptance_contracts: []
source_dependencies: []
---
# Pentatonic Permit Score

Own the deterministic pentatonic pitch table, note indexing formula, cadence
constants, and feather placement coordinates consumed by the Bureau of Unlicensed
Birdsong browser application.

Keep score calculation independent of Web Audio devices, DOM timers, and network
access. The browser application owns user-gesture audio resumption, oscillator
envelopes, and single-timer start/stop/restart lifecycle control.
