---
namespace: unprompted
version: 1.0.0
display_name: Sealed TypeScript npm SDK Package
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.sealed-ts-sdk
    version: 1.0.0
    interface: interfaces/sealed-ts-sdk.md
  - name: sample.portable-app
    version: 1.0.0
    interface: null
requires: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/typescript-portable-application/SKILL.md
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
    capability_contract: unprompted.sealed-ts-sdk
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: unprompted.sealed-ts-sdk
entrypoints:
  - name: export-contract
    kind: portable-application
    path: export-contract
acceptance_contracts: []
source_dependencies: []
---
# Sealed TypeScript npm SDK Package

Compose sealed Component libraries into a lockfile-pinned TypeScript npm SDK package
under ADR 0073 (`lang-typescript-lab`), enforcing typed `.d.ts` boundaries and integrity seals.
