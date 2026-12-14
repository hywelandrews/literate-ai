---
namespace: unprompted
version: 1.0.0
display_name: Native Adoption & Removal Desk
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
  - requirement_id: adoption-profile-classifier-interface
    capability: unprompted.adoption-profile-classifier
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: adoption-profile-classifier
    capability: unprompted.adoption-profile-classifier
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
# Native Adoption & Removal Desk

## Canonical authority and interface

This lab is a self-contained Literate AI 1.5.1 project using ADR 0071 `litai/`
containment. It composes `unprompted/native-adoption-desk` with
`unprompted/adoption-profile-classifier` under the `dev` workflow.

It contrasts:
1. Default native-first `litai onboard adopt` (`native-project-bootstrap@1`), where
   `litai status` reports `locks.state = "not-applicable"` and native build/CI remain authority.
2. Clean `litai onboard remove` of an unchanged native bootstrap profile.
3. Explicit `litai onboard adopt --profile convert` with transactional retained-layout
   relocation (`ADOPT-RELOCATE-001`).

## Interactive visualization and acceptance

Render a split authority desk showing native repository roots beside `litai/`
containment and active ownership arrows. Provide `Native adopt`, `Explicit --profile convert`,
and `Stage onboard remove` buttons plus a `Relocation depth` slider (1–5, initial 2).
