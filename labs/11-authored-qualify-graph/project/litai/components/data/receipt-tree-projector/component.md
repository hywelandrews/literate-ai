---
namespace: unprompted
version: 1.0.0
display_name: Retained Receipt Promotion & HTML Tree Projector
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.receipt-tree-projector
    version: 1.0.0
    interface: interfaces/receipt-tree-projector.md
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
    capability_contract: application.web-frontend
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
# Retained Receipt Promotion & HTML Tree Projector

Project `promote-retained` evidence envelopes (`retained-project-promotion-evidence@1`)
into a hierarchical offline HTML receipt tree explorer.
