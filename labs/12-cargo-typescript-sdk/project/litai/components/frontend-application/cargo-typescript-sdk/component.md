---
namespace: unprompted
version: 1.0.0
display_name: Cargo & Sealed TypeScript SDK Foundry
profiles:
  - application
  - frontend
sample: false
inheritable: false
provides:
  - name: literate-ai.frontend-application
    version: 1.0.0
    interface: null
  - name: application.web-frontend
    version: 1.0.0
    interface: null
requires:
  - requirement_id: cargo-crate-core-interface
    capability: unprompted.cargo-crate-core
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: cargo-crate-core
    capability: unprompted.cargo-crate-core
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
  - requirement_id: sealed-ts-sdk-interface
    capability: unprompted.sealed-ts-sdk
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: sealed-ts-sdk
    capability: unprompted.sealed-ts-sdk
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/frontend-application/SKILL.md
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
  - slot_id: ui
    axis: implementation.ui-framework
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: packages
    axis: packaging
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: toolchain
    axis: toolchain
    cardinality: zero-or-one
    capability_contract: sample.portable-app
entrypoints:
  - name: page
    kind: web-application
    path: page
acceptance_contracts: []
source_dependencies: []
---
# Cargo & Sealed TypeScript SDK Foundry

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It resolves a 3-Component cross-language fan-out (`unprompted/cargo-typescript-sdk` ->
`unprompted/cargo-crate-core` [Rust + Cargo] + `unprompted/sealed-ts-sdk` [TypeScript])
over 4 dependency edges and 7 Flavors (`cargo`, `javascript`, `macos`, `make`, `npm`,
`rust`, `typescript`) under the `staging` workflow and routing policy.

It demonstrates Rust/Cargo compatibility (`CARGO-COMPAT-001`, `RUST-HARNESS-DEPS-001`,
stdio MCP IPC `@3`) composed with sealed TypeScript npm SDK packages (ADR 0073).

## Interactive visualization and acceptance

Render the Cargo sibling crate forest, stdio MCP IPC `@3` transport bridge, and sealed
TypeScript npm SDK artifact box on the canvas. Provide a `Sibling crates` slider (2–8,
initial 4) and `Pulse MCP stdio frame`, `Verify npm seal`, and `Toggle offline verifier` buttons.
