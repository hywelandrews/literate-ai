# Layout Transaction Planner Interface

Define the deterministic large-repository migration policy for `unprompted/layout-migration-sandbox`:

- CLI ergonomics: optional positional `[path]` on `litai project layout plan|apply|recover` (conflicting positional and `--project` raises `cli.usage`).
- Streaming SHA-256: O(1) memory hashing for non-metadata files and nested `.literate/` archives (no 64 MiB cap failure); lifted 1,500-file planning ceiling.
- Hardlink policy: skip untracked gitignored build outputs and Cargo `target/` hardlinked `.o` incremental artifacts; fail closed on symlinks, FIFOs, tracked hardlinks, and protected paths.
- Atomic journal rollback: keep migration journal active across `litai update --apply` and restore pre-migration state on any downstream fault.
