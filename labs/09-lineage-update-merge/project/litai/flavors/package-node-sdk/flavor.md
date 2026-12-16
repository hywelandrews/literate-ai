---
schema: "literate-ai/flavor-markdown@1"
namespace: "literate-ai"
name: "package-node-sdk"
version: "1.0.0"
display_name: "TypeScript Node SDK packaging"
primary_axis: "packaging"
target: "node-sdk"
secondary_constraints:
  - axis: "implementation.language-ecosystem"
    value: "typescript"
    optional: false
applicable_capabilities: []
provides:
  - name: "package.format.node-sdk"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "agent-skill"
    uri: "../../skills/agent/package-artifacts/SKILL.md"
  - kind: "specification-to-source-skill"
    uri: "../../skills/specification-to-source/typescript-portable-application/SKILL.md"
contributions:
  - contribution_id: "npm-toolchain-constraint"
    kind: "toolchain"
    merge_operator: "exact-singleton"
    slot: "npm"
    content:
      kind: "toolchain-constraint"
      uri: "toolchain.json"
  - contribution_id: "typescript-toolchain-constraint"
    kind: "toolchain"
    merge_operator: "exact-singleton"
    slot: "typescript"
    content:
      kind: "toolchain-constraint"
      uri: "typescript-toolchain.json"
  - contribution_id: "node-sdk-standard-command-profile"
    kind: "builder"
    merge_operator: "exact-singleton"
    slot: "standard-package-command"
    content:
      kind: "standard-command-profile"
      uri: "standard-command-profile.json"
  - contribution_id: "node-sdk-package-provider"
    kind: "packaging"
    merge_operator: "keyed-union"
    slot: "native-package-provider"
    content:
      kind: "packaging-policy"
      uri: "openspec/spec.md"
conflicts:
  - "flavor://literate-ai/package-npm"
co_requisites:
  - "flavor://literate-ai/lang-typescript"
order_before: []
order_after: []
---
# TypeScript Node SDK packaging

Select this Flavor on a `kind: library` TypeScript Component to compose direct,
dependency-free sealed CommonJS JavaScript library Components with explicit
declaration surfaces into a dual-format (CJS/ESM) npm-consumable SDK tarball
under accepted ADR 0073. This Flavor occupies the `packaging` axis, requires
`lang-typescript`, and conflicts with `package-npm` so the existing JavaScript
application npm profile stays unchanged.
