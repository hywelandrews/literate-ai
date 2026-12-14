# Hunk Merge Engine Interface

Expose the deterministic 3-way merge and compatibility guard contract for `unprompted/lineage-update-merge`:

- Hunk-level 3-way merge: non-overlapping local/upstream edits auto-merge cleanly; overlapping hunks emit minimal `diff3` conflict markers instead of whole-file conflicts.
- Compatibility guards: hold back `UPSTREAM_ADDED` Markdown docs unreachable from conflicted `SKILL.md`/`docs/README.md` (`documentation-unreachable`) and unreferenced non-Markdown documentation assets (`documentation-asset-unreferenced`).
- Baseline continuity: remap `update-bases.json` keys on `litai/` migration and seed 1.0/1.1-era catalog baselines from `.literate/initialization-baseline.json`.
