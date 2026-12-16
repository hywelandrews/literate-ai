# Layout Migration Sandbox — canonical lab project

Plan, stream, hardlink-filter, apply, and atomically roll back ADR 0071 litai/ migrations on large repositories.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai project layout plan . --migration
litai project layout apply . --plan-identity sha256:REVIEWED --acknowledge
litai project layout recover .
litai project validate .
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/layout-migration-sandbox/component.md](litai/components/frontend-application/layout-migration-sandbox/component.md)
- Lock: [litai/components/frontend-application/layout-migration-sandbox/component.lock.json](litai/components/frontend-application/layout-migration-sandbox/component.lock.json)
