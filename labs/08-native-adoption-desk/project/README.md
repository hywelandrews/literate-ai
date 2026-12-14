# Native Adoption & Removal Desk — canonical lab project

Compare native-first litai onboard adopt (native-project-bootstrap@1), litai onboard remove, and explicit --profile convert.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai onboard adopt /path/to/native-repo
litai status --project /path/to/native-repo
litai onboard remove /path/to/native-repo
litai onboard adopt /path/to/repo --profile convert
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/native-adoption-desk/component.md](litai/components/frontend-application/native-adoption-desk/component.md)
- Lock: [litai/components/frontend-application/native-adoption-desk/component.lock.json](litai/components/frontend-application/native-adoption-desk/component.lock.json)
