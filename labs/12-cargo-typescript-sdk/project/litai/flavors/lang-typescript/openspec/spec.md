# TypeScript implementation Flavor

### Requirement: Portable TypeScript implementation

When `implementation.language-ecosystem=typescript` is selected, generate a TypeScript
application for Node.js 20+ using only TypeScript and Node built-in modules. A
single-language application SHALL use `source/main.ts` as its entrypoint, accept one
UTF-8 JSON array containing the declared application arguments in `process.argv[2]`,
never read standard input, and write only the JSON result to standard output.

#### Scenario: TypeScript application typechecks and executes

- **WHEN** every generated TypeScript file is typechecked by `tsc --noEmit` using the
  selected Node.js toolchain
- **THEN** the application runs through that same toolchain and implements the selected
  acceptance contract

### Requirement: Deterministic dependency-free output

The generated application SHALL use no npm package, implicit network service,
locale-sensitive ordering, dynamic code loading, or ambient `NODE_OPTIONS` behavior.
Any result collection whose ordering is observable SHALL be sorted by rules stated by
the Component specification before serialization.

#### Scenario: Equivalent hosts execute the same request

- **WHEN** Linux, macOS, or Windows executes the same checked scripts and input through
  a compatible pinned Node.js runtime
- **THEN** the application emits the same JSON value independent of host path separators
  and locale

### Requirement: Opt-in TypeScript library and Node SDK profile

When a `kind: library` Component selects `lang-typescript` together with
`package-node-sdk`, no application entrypoint (`source/main.ts`) or `process.argv[2]`
JSON protocol SHALL be imposed. Only the exact sealed CommonJS Component library
imports admitted by the Node SDK composition plan MAY extend the builtins-only rule;
host-absolute paths, ambient packages, and unpinned registry dependencies SHALL fail
closed. Ordinary TypeScript applications retain their existing contract unchanged.

#### Scenario: TypeScript Node SDK library composes exact sealed providers

- **WHEN** a `kind: library` TypeScript Component selects `package-node-sdk` and
  imports declared artifact-relative paths of sealed CommonJS providers
- **THEN** the shared materializer compiles separate CJS and ESM outputs and paired
  `.d.ts` declarations and verifies the packed tarball closure without mutating
  provider bytes or authored source
