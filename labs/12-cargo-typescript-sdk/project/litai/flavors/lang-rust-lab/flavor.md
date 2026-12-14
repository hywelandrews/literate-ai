---
schema: "literate-ai/flavor-markdown@1"
namespace: "unprompted"
name: "lang-rust-lab"
version: "1.0.0"
display_name: "Rust 2021 lab capability provider"
primary_axis: "implementation.language-ecosystem"
target: "rust"
secondary_constraints: []
applicable_capabilities:
  - "unprompted.cargo-crate-core"
provides:
  - name: "implementation.language.rust"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/rust-portable-json-application/SKILL.md"
contributions:
  - contribution_id: "rust-standard-command-profile"
    kind: "builder"
    merge_operator: "exact-singleton"
    slot: "standard-language-command"
    content:
      kind: "standard-command-profile"
      uri: "standard-command-profile.json"
conflicts: []
co_requisites: []
order_before: []
order_after: []
---
# Portable Rust 2021 lab provider

Select this Flavor for Rust/Cargo lab Components (`unprompted.cargo-crate-core`).
