# Lab 07: Layout Migration Sandbox

Hands-on lab for `litai project layout plan/apply/recover`, positional `[path]`
ergonomics, O(1) SHA-256 streaming beyond the old 1,500-file ceiling, gitignored &
Cargo `target/` hardlink skipping, and atomic rollback on failure.

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai project layout plan .
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/layout-migration-sandbox/component.md),
[the planner dependency](project/litai/components/data/layout-transaction-planner/component.md),
and [the actual lock](project/litai/components/frontend-application/layout-migration-sandbox/component.lock.json).
