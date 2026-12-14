# Lab 09: Lineage Update, Merge & Rebind Lab

Covers `litai update` hunk-level 3-way merge and minimal `diff3` conflicts,
`documentation-unreachable` / `documentation-asset-unreferenced` guards,
persistent `~/.cache/literate-ai/repository-lineage/` canonicalized `--filter=blob:none`
caching, `litai reparent` (ADR 0049 predecessor-origin continuity),
`litai project lifecycle rebind-standard`, and the HTML repository tree explorer.

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai graph --format text
litai render html --project . --surface authority-graph --view dag --output /tmp/lab09-tree.html
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/lineage-update-merge/component.md),
[the hunk-merge engine](project/litai/components/data/hunk-merge-engine/component.md),
[the lineage cache resolver](project/litai/components/data/lineage-cache-resolver/component.md),
and [the actual lock](project/litai/components/frontend-application/lineage-update-merge/component.lock.json).
