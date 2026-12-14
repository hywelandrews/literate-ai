---
namespace: unprompted
version: 1.0.0
display_name: Cathedral Choir Score
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.choir-score
    version: 1.0.0
    interface: interfaces/choir-score.md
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
    capability_contract: unprompted.choir-score
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
entrypoints:
  - name: export-score
    kind: portable-application
    path: export-score
acceptance_contracts: []
source_dependencies: []
---
# Cathedral Choir Score

Own the five-note choir score and envelope timing constants as a pure Python
Component (`lang-python-lab`), completely decoupled from Web Audio devices, DOM
state, and network access.
