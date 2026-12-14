---
namespace: unprompted
version: 1.0.0
display_name: Canvas Evidence Capture Envelope
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.capture-envelope
    version: 1.0.0
    interface: interfaces/capture-envelope.md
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
    capability_contract: unprompted.capture-envelope
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: envelope
    kind: portable-application
    path: envelope
acceptance_contracts: []
source_dependencies: []
---
# Canvas Evidence Capture Envelope

Own the four-second canvas recording bounds, single-flight concurrency guard,
object-URL cleanup, and explicit unsupported-recorder refusal contract as a Python
specification Component (`lang-python-lab`).
