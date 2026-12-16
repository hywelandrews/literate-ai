---
schema: "literate-ai/flavor-markdown@1"
namespace: "unprompted"
name: "lang-typescript-lab"
version: "1.1.0"
display_name: "Sealed TypeScript SDK lab provider"
primary_axis: "implementation.language-ecosystem"
target: "typescript"
secondary_constraints: []
applicable_capabilities:
  - "unprompted.sealed-ts-sdk"
provides:
  - name: "implementation.language.typescript"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/typescript-portable-application/SKILL.md"
contributions:
  - contribution_id: "node-toolchain-constraint"
    kind: "toolchain"
    merge_operator: "exact-singleton"
    slot: "node"
    content:
      kind: "toolchain-constraint"
      uri: "toolchain.json"
  - contribution_id: "typescript-standard-command-profile"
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
# Sealed TypeScript SDK lab provider (ADR 0073)

Select this Flavor for `unprompted.sealed-ts-sdk` to compose sealed TypeScript npm SDK packages.
