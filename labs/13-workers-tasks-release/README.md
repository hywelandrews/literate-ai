# Lab 13: Workers, Tasks, DAG Cache & Release Train

Track II capstone combining `litai worker align` & live worker telemetry (ADR 0059),
linked git worktrees (`WORKTREE-002`), `litai task queue` & cross-provider collaboration
(ADRs 0064, 0065, 0083), production action-DAG scheduling + verified LAN/HTTP shared cache
+ continuous shadow qualification (`SHADOW-001`, ADR 0063), tiered on-demand CI (ADR 0084),
and bounded release trains (`litai release plan --dry-run`, `git patch-id --stable` reuse,
ADR 0085).

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai task queue --help
litai worker align --help
litai release plan --dry-run --bump patch
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/workers-tasks-release/component.md),
its three `litai/components/data` dependencies (`worker-telemetry-bus`,
`task-queue-coordinator`, `action-dag-release-train`),
and [the actual lock](project/litai/components/frontend-application/workers-tasks-release/component.lock.json).
