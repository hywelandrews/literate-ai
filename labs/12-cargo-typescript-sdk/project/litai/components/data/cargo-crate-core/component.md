---
namespace: unprompted
version: 1.0.0
display_name: Rust/Cargo Shared-Siblings Core Crate
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.cargo-crate-core
    version: 1.0.0
    interface: interfaces/cargo-crate-core.md
  - name: sample.portable-app
    version: 1.0.0
    interface: null
requires: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/rust-portable-json-application/SKILL.md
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
    capability_contract: unprompted.cargo-crate-core
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: exactly-one
    capability_contract: unprompted.cargo-crate-core
entrypoints:
  - name: export-contract
    kind: portable-application
    path: export-contract
acceptance_contracts: []
source_dependencies: []
---
# Rust/Cargo Shared-Siblings Core Crate

Own the Rust/Cargo shared-siblings crate forest, bounded lexical path-parsing cache
(`CARGO-LEXICAL-PERF-001`), offline verifier harness, and stdio MCP IPC `@3` server.
