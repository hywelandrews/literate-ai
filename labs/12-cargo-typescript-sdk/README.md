# Lab 12: Cargo & Sealed TypeScript SDK Foundry

Cross-language lab combining Rust/Cargo (`build-cargo` shared-siblings layout, offline
Rust library verifier dependencies, retained Cargo stdio MCP IPC `@3`) with sealed
TypeScript npm SDK packages (ADR 0073) in one verified Component lock resolving 7 Flavors.

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai graph --format text
litai plan litai/components/frontend-application/cargo-typescript-sdk
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/cargo-typescript-sdk/component.md),
[the Rust/Cargo crate provider](project/litai/components/data/cargo-crate-core/component.md),
[the sealed TypeScript SDK provider](project/litai/components/data/sealed-ts-sdk/component.md),
and [the actual lock](project/litai/components/frontend-application/cargo-typescript-sdk/component.lock.json).
