# Workers, Tasks, DAG Cache & Release Train — canonical lab project

Orchestrate aligned workers, linked git worktrees, roadmap task queues, action-DAG LAN caches, shadow qualification, tiered CI, and dry-run release trains.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.

## Commands

```sh
litai worker align --help
litai task queue --help
litai release plan --dry-run --bump patch
litai project validate .
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/workers-tasks-release/component.md](litai/components/frontend-application/workers-tasks-release/component.md)
- Lock: [litai/components/frontend-application/workers-tasks-release/component.lock.json](litai/components/frontend-application/workers-tasks-release/component.lock.json)
