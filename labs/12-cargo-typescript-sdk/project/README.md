# Cargo & Sealed TypeScript SDK Foundry — canonical lab project

Compose Rust/Cargo shared-siblings crates and sealed TypeScript npm SDK packages across one verified Component graph.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai lock litai/components/frontend-application/cargo-typescript-sdk
litai plan litai/components/frontend-application/cargo-typescript-sdk
litai project validate .
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/cargo-typescript-sdk/component.md](litai/components/frontend-application/cargo-typescript-sdk/component.md)
- Lock: [litai/components/frontend-application/cargo-typescript-sdk/component.lock.json](litai/components/frontend-application/cargo-typescript-sdk/component.lock.json)
