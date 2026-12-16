# Cargo Crate Core Interface

Expose the Rust/Cargo shared-siblings and stdio MCP IPC `@3` contract (ADRs 0054, 0056, 0061):

- Cargo `shared-siblings` v3 layout: preserves relative Cargo sibling crate dependencies without rewriting manifests.
- Offline Rust library verifier dependencies (`RUST-HARNESS-DEPS-001`): executes offline `serde_json` verifier suites with zero ambient network re-probes.
- Retained Cargo binary replacement + stdio MCP IPC `@3`: strict newline-delimited JSON-RPC framing over stdio.
