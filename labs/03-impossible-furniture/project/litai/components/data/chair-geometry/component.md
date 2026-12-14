---
namespace: unprompted
version: 1.0.0
display_name: Impossible Chair Geometry
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.chair-geometry
    version: 1.0.0
    interface: interfaces/chair-geometry.md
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
    capability_contract: unprompted.chair-geometry
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: export-mesh
    kind: portable-application
    path: export-mesh
acceptance_contracts: []
source_dependencies: []
---
# Impossible Chair Geometry

Own the canonical ten-vertex, fifteen-edge chair mesh table as a pure Python
Component selected through capability-contract Flavor matching (`lang-python-lab`).

Export identical vertex and edge coordinates on repeated invocations without DOM,
WebGL, or external library dependencies. Demonstrates replaceable language
realization beneath a JavaScript browser frontend.
