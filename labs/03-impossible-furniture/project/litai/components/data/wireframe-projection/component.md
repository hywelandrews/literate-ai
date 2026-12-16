---
namespace: unprompted
version: 1.0.0
display_name: Wireframe Perspective Projection
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.wireframe-projection
    version: 1.0.0
    interface: interfaces/wireframe-projection.md
  - name: sample.portable-app
    version: 1.0.0
    interface: null
requires:
  - requirement_id: chair-geometry-interface
    capability: unprompted.chair-geometry
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: chair-geometry
    capability: unprompted.chair-geometry
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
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
  - name: project
    kind: portable-application
    path: project
acceptance_contracts: []
source_dependencies: []
---
# Wireframe Perspective Projection

Consume the chair geometry capability (`unprompted.chair-geometry`) and specify
the deterministic wobble perturbation, Y-axis rotation, and perspective projection
consumed by the Council of Impossible Furniture browser application.

Rotation continues deterministically even when wobble is `0%`. No WebGL or
external rendering library is used.
