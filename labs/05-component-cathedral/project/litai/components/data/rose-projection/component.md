---
namespace: unprompted
version: 1.0.0
display_name: Cathedral Rose Spoke Projection
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.rose-projection
    version: 1.0.0
    interface: interfaces/rose-projection.md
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
  uri: workflows/production/workflow.md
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
  - name: spokes
    kind: portable-application
    path: spokes
acceptance_contracts: []
source_dependencies: []
---
# Cathedral Rose Spoke Projection

Own the ten-spoke 3D perspective geometry and blend-mode reset boundary composed
on top of the Cathedral particle swarm.
