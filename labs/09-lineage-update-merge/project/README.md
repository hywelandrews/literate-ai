# Lineage Update, Merge & Rebind Lab — canonical lab project

Master hunk-level 3-way litai update merges, partial-clone lineage caching, ADR 0049 reparenting, compatibility guards, rebind-standard, and HTML tree exploration.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai update . --plan
litai reparent URL --plan
litai project lifecycle rebind-standard --plan
litai render html --project . --surface authority-graph --view dag --output graph.html
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/lineage-update-merge/component.md](litai/components/frontend-application/lineage-update-merge/component.md)
- Lock: [litai/components/frontend-application/lineage-update-merge/component.lock.json](litai/components/frontend-application/lineage-update-merge/component.lock.json)
