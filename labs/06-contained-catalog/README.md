# Lab 06: Contained Catalog & Status Deck

Explore `litai onboard create` under ADR 0071 `litai/` containment, `litai status`,
`litai project tracker inspect`, `litai project agent-entrypoints`, and Python 3.11–3.15
(`PyYAML==6.0.4`) wheel portability.

Open [the offline preview](index.html), or inspect the real contained project:

```sh
cd project
litai doctor
litai status
litai project tracker inspect
litai project agent-entrypoints .
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/contained-catalog/component.md),
[the wheel-portability dependency](project/litai/components/data/wheel-portability-ledger/component.md),
and [the actual lock](project/litai/components/frontend-application/contained-catalog/component.lock.json).
