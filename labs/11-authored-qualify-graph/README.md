# Lab 11: Authored Graph Qualification & Receipts

Hands-on lab for `litai project qualify plan/apply` (ADR 0072), bounded repair loops
(ADRs 0069, 0087), independent promotion authoring (ADR 0070), retained receipt promotion
(`retained-project-promotion-evidence@1`, ADR 0058), and the hierarchical HTML receipt
tree explorer (ADR 0060).

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai project qualify plan --help
litai render html --project . --surface authority-graph --view dag --output /tmp/lab11-tree.html
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/authored-qualify-graph/component.md),
[the repair controller](project/litai/components/data/bounded-repair-controller/component.md),
[the receipt tree projector](project/litai/components/data/receipt-tree-projector/component.md),
and [the actual lock](project/litai/components/frontend-application/authored-qualify-graph/component.lock.json).
