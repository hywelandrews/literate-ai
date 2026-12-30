# ADR 0094 — Separate Host Applicability from Application Capability in Flavor Admission

- Status: Proposed
- Date: 2026-12-29
- Decision owners: Literate AI maintainers
- Related: [Issue #781](https://github.com/jordanhubbard/literate-ai/issues/781),
  [PR #782](https://github.com/jordanhubbard/literate-ai/pull/782),
  [ADR 0048](0048-retained-project-standard-lifecycle.md)
- Governance: [ADR 0006](0006-significant-feature-request-governance.md)

## Context

The converted legacy wrapper delegates to the retained harness and selects
`build-legacy-shim`. Execution also requires exactly one `platform.os` Flavor.
The concrete OS Flavors contribute host command profiles and had capability
lists limited to two portable application shapes. This excluded the wrapper's
`legacy.pipeline` capability even when it selected the correct concrete OS.

The existing interpretation of an empty `applicable_capabilities` list is
unrestricted applicability. A populated list requires an exact capability match.
Adding each new application capability to each concrete OS Flavor duplicates
the same decision across the catalogs.

## Proposed decision

Support `applicable_capabilities: ["*"]` as an explicit opt-in to matching any
slot capability on `platform.os`, `platform.architecture`, `toolchain`, and
`accelerator`. The slot and Flavor must still share an axis. Selectors,
cardinality, target and worker checks, and Flavor relationships still apply.

Use the wildcard for concrete Linux, FreeBSD, macOS, and Windows Flavors in the
framework and scaffold catalogs. Keep `os-base` scoped to `host.toolchain`
because it contributes the host provisioning baseline. Toolchain and accelerator
Flavors can opt in when their contributions serve every capability on their
axis. Existing lists, including empty lists, retain their behavior for backwards
compatibility. Implementation axes continue to interpret entries as exact
capability names.

Removing the capability filter for entire host axes would also admit
capability-scoped contributions such as `os-base` to unrelated slots.
Extending each shipping host Flavor's allow-list for every new capability
would require ongoing catalog edits. The wildcard keeps the choice with
each Flavor author and uses the existing string-list contract.

## Consequences

Conversion persists the shim as a per-Component selection and declares a
`platform.os` slot. The project's host default supplies the OS selection.
The wrapper needs only those two axes because its harness owns the retained
native implementation and packaging commands.

The Flavor definitions have new content identities. Existing consumers
adopt those revisions through their normal reviewed catalog update and
lock refresh. Existing converted wrapper specifications also require the
OS slot before they can select a host. Retained execution qualification
remains governed by [RETAINED-PROJECT-001](../roadmap/active-work.md).
