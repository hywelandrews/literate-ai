# Wheel Portability Ledger Interface

Expose deterministic readiness facts for `unprompted/contained-catalog`:

- Supported CPython matrix: `3.11`, `3.12`, `3.13`, `3.14`, `3.15`
- Pinned YAML dependency: `PyYAML==6.0.4` (binary wheels across CPython 3.11–3.15)
- Manifest path resolution: reports `litai/literate.project.json` under ADR 0071 containment (distinct from legacy root `literate.project.json`)
- Status envelope: validates `litai status`, `litai project tracker inspect`, and `litai project agent-entrypoints`.
