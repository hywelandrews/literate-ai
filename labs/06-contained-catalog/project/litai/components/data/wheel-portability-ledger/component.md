---
namespace: unprompted
version: 1.0.0
display_name: Python 3.11-3.15 Wheel Portability Ledger
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.wheel-portability-ledger
    version: 1.0.0
    interface: interfaces/wheel-portability-ledger.md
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
  uri: workflows/production/staging/dev/workflow.md
routing_policy:
  uri: routing/production/staging/dev/routing.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: unprompted.wheel-portability-ledger
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: packages
    axis: packaging
    cardinality: zero-or-one
    capability_contract: unprompted.wheel-portability-ledger
entrypoints:
  - name: export-contract
    kind: portable-application
    path: export-contract
acceptance_contracts: []
source_dependencies: []
---
# Python 3.11-3.15 Wheel Portability Ledger

Own the Python 3.11–3.15 wheel portability matrix (`PyYAML==6.0.4`), ADR 0071
`litai/` manifest-path truth (`litai/literate.project.json`), and tracker inspection
contract as an independently locked Python + `package-pip-lab` Component.
