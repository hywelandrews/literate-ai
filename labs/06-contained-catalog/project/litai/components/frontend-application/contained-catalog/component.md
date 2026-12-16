---
namespace: unprompted
version: 1.0.0
display_name: Contained Catalog & Status Deck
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
  - requirement_id: wheel-portability-ledger-interface
    capability: unprompted.wheel-portability-ledger
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: wheel-portability-ledger
    capability: unprompted.wheel-portability-ledger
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
  uri: workflows/production/staging/dev/workflow.md
routing_policy:
  uri: routing/production/staging/dev/routing.json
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
    capability_contract: sample.portable-app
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
# Contained Catalog & Status Deck

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It composes `unprompted/contained-catalog` with the Python
`unprompted/wheel-portability-ledger` Component over `generation` and `build`
edges, resolving `javascript`, `python`, `macos`, `make`, and `pip` Flavors under
the `dev` workflow.

It teaches four foundational 1.5.x workflows:
1. `litai onboard create` scaffolding framework catalogs inside `litai/` while leaving
   thin root agent entrypoints (`AGENTS.md`, `CLAUDE.md`, `AGENT.md`, `.cursor/rules/literate-ai.mdc`, `agents/openai.yaml`).
2. `litai status` summarizing host posture, contained layout, and lock currency.
3. `litai project tracker inspect` reporting the true contained manifest path
   (`litai/literate.project.json`) instead of a hardcoded legacy root path.
4. CPython 3.11–3.15 wheel portability with pinned `PyYAML==6.0.4`.

## Interactive visualization and acceptance

Render an orbital containment ring separating root entrypoints from `litai/`
authority and a five-column CPython 3.11–3.15 wheel matrix. Provide a labeled
`CPython minor` slider (11–15, initial 15), a `Toggle tracker inspect` button, and a
`Run status probe` button. Update the readout synchronously without network requests.
