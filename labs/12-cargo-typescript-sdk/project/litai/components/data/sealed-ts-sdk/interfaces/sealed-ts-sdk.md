# Sealed TypeScript npm SDK Interface

Expose the sealed TypeScript npm SDK package contract (ADR 0073):

- Sealed surface: exports typed `.d.ts` declarations, ESM entrypoint, and exact lockfile-pinned `package.json` integrity seal without leaking transitive Component internals.
- Cross-language binding: wraps the `unprompted/cargo-crate-core` stdio MCP IPC `@3` channel for Node.js 20+ and browser-compatible consumers.
