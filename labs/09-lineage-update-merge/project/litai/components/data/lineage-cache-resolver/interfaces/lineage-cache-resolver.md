# Lineage Cache & Rebind Resolver Interface

Expose the upstream lineage fetch, reparent, rebind, and HTML explorer contract:

- Persistent cache root: `~/.cache/literate-ai/repository-lineage/` keyed by canonicalized URL (normalizing scheme/host, stripping trailing `/` and `.git`, unifying SSH/HTTPS aliases).
- Partial-clone fetch: shallow `--filter=blob:none` with single-batch missing-OID fetch (`-c fetch.negotiationAlgorithm=noop`, no promisor state, automatic unfiltered fallback).
- ADR 0049 predecessor-origin continuity: `litai reparent` and `repository_origin_continues` heal `imports.json` provenance across repository moves.
- Standard wheel pin transition: reviewed `litai project lifecycle rebind-standard` plan/apply plus single-file HTML tree explorer (`litai render html`).
