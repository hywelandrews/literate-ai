---
namespace: unprompted
version: 1.0.0
display_name: Cathedral Capture Bottle
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.capture-bottle
    version: 1.0.0
    interface: interfaces/capture-bottle.md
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
    capability_contract: unprompted.capture-bottle
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: bottle
    kind: portable-application
    path: bottle
acceptance_contracts: []
source_dependencies: []
---
# Cathedral Capture Bottle

Own the five-second canvas capture bounds, concurrency guard, object-URL
cleanup, and explicit unsupported-recorder refusal contract as a Python Component
(`lang-python-lab`).
