---
namespace: unprompted
version: 1.0.0
display_name: Adoption Profile Authority Classifier
profiles:
  - application
  - portable
sample: false
inheritable: false
provides:
  - name: unprompted.adoption-profile-classifier
    version: 1.0.0
    interface: interfaces/adoption-profile-classifier.md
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
  uri: workflows/production/staging/dev/workflow.md
routing_policy:
  uri: routing/production/staging/dev/routing.json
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
# Adoption Profile Authority Classifier

Classify the three onboarding profiles (`native-project-bootstrap@1`, `onboard remove`,
and explicit `--profile convert`) and assert that native adoption never moves source
or falsely marks `locks.state` as `invalid`.
