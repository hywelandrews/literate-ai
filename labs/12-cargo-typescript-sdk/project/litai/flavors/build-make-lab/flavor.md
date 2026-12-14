---
schema: "literate-ai/flavor-markdown@1"
namespace: "unprompted"
name: "build-make-lab"
version: "1.2.1"
display_name: "GNU Make build system (web/TS lab)"
primary_axis: "build.system"
target: "make"
secondary_constraints: []
applicable_capabilities:
  - "application.web-frontend"
  - "unprompted.sealed-ts-sdk"
provides:
  - name: "build.policy.make"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/make-build-system/SKILL.md"
contributions:
  - contribution_id: "make-standard-command-profile"
    kind: "builder"
    merge_operator: "exact-singleton"
    slot: "standard-build-system-command"
    content:
      kind: "standard-command-profile"
      uri: "standard-command-profile.json"
conflicts: []
co_requisites: []
order_before: []
order_after: []
---
# GNU Make build system (web/TS lab)

Capability-scoped Make Flavor for `application.web-frontend` and `unprompted.sealed-ts-sdk`
so Rust/Cargo Components resolve `build-cargo-lab` cleanly in the same lock.
