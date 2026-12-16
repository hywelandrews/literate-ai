# TypeScript Node SDK package provider

### Requirement: Node SDK packaging requires TypeScript

When `packaging=node-sdk` is selected, the Component SHALL also select
`implementation.language-ecosystem=typescript` and retain `kind: library` with
an empty entrypoint set. Selecting `package-node-sdk` without TypeScript, or
alongside `package-npm`, SHALL fail closed.

#### Scenario: Node SDK packaging without TypeScript is rejected

- **WHEN** a Component selects `package-node-sdk` and does not select TypeScript
  on the language axis
- **THEN** Flavor resolution fails closed with an unsatisfied target constraint

### Requirement: Sealed dependency-free CommonJS providers with declarations

Version 1 of `package-node-sdk` SHALL accept only dependency-free sealed
CommonJS JavaScript library providers that declare an exact opt-in
`NodeSdkProviderSurface` binding runtime files and `.d.ts`/`.d.cts` declaration
files inside sealed provider bytes. Providers with dependency artifacts,
registry dependencies, nested `node_modules`, or ESM modules SHALL fail closed.

#### Scenario: Provider lacking explicit declaration surface is rejected

- **WHEN** a TypeScript SDK consumer binds a sealed JavaScript library provider
  without a current opt-in CommonJS declaration surface
- **THEN** composition fails closed before compilation or tarball packing

### Requirement: Dual-format compilation, offline packing, and exact readback

The shared Node SDK materializer SHALL compile consumer TypeScript source into
separate CommonJS (`dist/cjs` with `{"type":"commonjs"}`) and ESM (`dist/esm`
with `{"type":"module"}`) outputs with paired `.d.ts` declarations and explicit
`exports` entries, preserve sealed providers unmodified inside private
artifact-relative directories with CommonJS boundaries, pack offline with
lifecycle scripts disabled, and verify complete tarball inventory and
declaration closure before sealing.

#### Scenario: Relocated SDK satisfies CJS, ESM, and TypeScript consumers

- **WHEN** the packed tarball is relocated away from the producer checkout and
  ambient resolution environment
- **THEN** root and subpath CommonJS imports, ESM imports, per-format error
  identity, and `Node16`/`NodeNext` TypeScript checks pass while invalid-type
  consumer fixtures fail compilation
