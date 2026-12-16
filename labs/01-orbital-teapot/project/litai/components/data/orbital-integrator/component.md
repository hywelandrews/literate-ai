---
namespace: unprompted
version: 1.0.0
display_name: Orbital Gravity Integrator
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.orbital-integrator
    version: 1.0.0
    interface: interfaces/orbital-integrator.md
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
  - name: step
    kind: portable-application
    path: step
acceptance_contracts: []
source_dependencies: []
---
# Orbital Gravity Integrator

Own the deterministic three-body initial state, pairwise gravitational acceleration,
and reset invariants consumed by the Orbital Teapot browser application.

Process each unordered pair of bodies once per animation frame with minimum
separation `24` CSS pixels, update velocities symmetrically by `dx * f * otherMass`
and `dy * f * otherMass`, and advance positions once by their updated velocities.
Keep all math DOM-free, deterministic, and independent of wall-clock time or network access.
