---
schema: "literate-ai/flavor-markdown@1"
namespace: "unprompted"
name: "build-cargo-lab"
version: "1.1.0"
display_name: "Cargo build system (lab)"
primary_axis: "build.system"
target: "cargo"
secondary_constraints: []
applicable_capabilities:
  - "unprompted.cargo-crate-core"
provides:
  - name: "build.policy.cargo"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/cargo-build-system/SKILL.md"
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/rust-ecosystem/SKILL.md"
contributions:
  - contribution_id: "cargo-standard-command-profile"
    kind: "builder"
    merge_operator: "exact-singleton"
    slot: "standard-build-system-command"
    content:
      kind: "standard-command-profile"
      uri: "standard-command-profile.json"
conflicts: []
co_requisites:
  - "flavor://unprompted/lang-rust-lab"
order_before: []
order_after: []
---
# Cargo build system (lab)

Select this Flavor for `unprompted.cargo-crate-core` to resolve Cargo shared-siblings layout,
offline Rust library verifier dependencies, and retained Cargo stdio MCP IPC `@3`.
