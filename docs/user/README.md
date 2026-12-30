# Literate AI user guide

Literate AI is a release-engineering and SDLC harness: it adopts existing
repositories in place under `litai/`, templates new repositories, supports
optional conversion, and runs an evidence-gated `dev` workflow through verify,
rebuild, and versioned release. Readable Component specifications remain
authority in generation profiles; generated source is disposable. This guide
separates what an operator does from the lower-level framework contracts a
product integrates.

“Literate” keeps Don Knuth's human-first idea without imposing a notebook or tangled
source format: readable intent leads, while exact machine identities make the
explanation executable and auditable. The diagrams in this guide are reading maps for
that relationship, not extra framework layers.

## Architecture at a glance

```mermaid
flowchart LR
    subgraph P[Project authority]
        C[Component behavior]
        F[Selected Flavors]
        S[Pinned skills]
        W[Workflow + routing]
        D[Content-pinned lifecycle driver]
        N[Linked reviewed documentation]
    end
    subgraph K[Framework core]
        R[Resolve exact identities]
        L[Orchestrate guarded lifecycle]
    end
    subgraph A[Injected adapters]
        M[Coding CLI]
        H[Host toolchains]
        P1[Cache + publication]
        B[Strict CycloneDX validation]
    end
    C --> R
    F --> R
    S --> R
    W --> R
    D --> R
    N --> R
    R --> L
    L --> M
    L --> H
    L --> P1
    L --> B
    L --> T[Generated checks + passing receipt]
```

The project artifacts decide intent and policy inputs. The provider-neutral core
resolves and enforces them; adapters are the only layer that talks to coding agents,
host compilers and runtimes, filesystems, or publication destinations.

## Choose a path

Start with [Getting started](getting-started.md) for a runnable tour, then use
[the framework flow](framework-flow.md) for the one-page golden path and the
[canonical project layout](project-layout.md) for the repository taxonomy. The sections
below are task-specific follow-ons.

Use [current features and release posture](current-features.md) when you need the
version-aware answer: `main` is the 1.7.0 development line, and the active stable
release line is 1.6.x (see the
[release page](https://github.com/jordanhubbard/literate-ai/releases/latest) for
the latest published release). The
[visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs) provide the shortest playful route from one Component to a
multimedia Component DAG.

For a presentation-ready view of a project's effective repositories, Components,
Flavors, skills and exact source bindings, generate the built-in
[HTML repository explorer](html-repository-explorer.md). It is a provenance-bound
authority-graph view, not a general source-code browser.

### I have an existing source tree

1. [Install Literate AI](installation.md).
2. Run `litai doctor`, then inspect `litai onboard adopt PATH`. Default native
   adoption writes only under `litai/`, shows every external integration file
   before acknowledgement (none unless `--provider-delegate cursor` is selected),
   and preserves native source, build tools, tests, and CI in place. Re-run with
   `--apply --acknowledge --expect-plan PLAN_ID`, then inspect `litai status`
   and `litai project validate`. Use `litai onboard remove PATH` to plan or
   stage removal of an unchanged committed native profile. See
   [Getting started](getting-started.md).
3. Select explicit conversion only when you want the generation and
   retained-harness profile: inspect `litai onboard adopt PATH --profile convert`
   (which quarantines existing root entries and relocates retained source under
   `components/legacy-project-wrapper/implementation/`), apply with
   `--apply --acknowledge`, and follow `skills/agent/convert-project/SKILL.md`.
4. Inverse [source to specification](source-to-specification.md) remains a later
   authority-transfer tool for promoting original source to spec-led release
   authority; it is not the adoption path.

### I am designing a Component

1. Start with [Getting started](getting-started.md) and the
   [framework flow](framework-flow.md), then read
   [core concepts and layered Components](concepts.md).
2. Write [readable, factored specifications](specifications.md), then define
   [identity and exact versioning](components-and-versioning.md).
3. Keep OS, GPU, language, and toolchain differences in
   [Flavors and target profiles](flavors-and-targets.md).
4. Select [model groups, selectors, and generation workflow](models-and-generation.md).
5. Keep generated checks, verifier acceptance, and the current receipt separate by
   following [the framework test flow](framework-flow.md#three-test-artifacts-three-jobs).
6. Decide how [caches, packages, and publication](caches-packages-publication.md) work.
7. Preserve the complete [CycloneDX SBOM and dependency graph](../architecture/sbom-and-dependency-graph.md).
8. Apply [source trust and build security](security.md) before any build.
9. Release the exact repository authority through the
   [project release protocol](../architecture/project-releases.md).

### I am maintaining a release line

1. Read the [Release Policy](../architecture/project-releases.md#release-policy).
2. Keep ordinary work on writable `main`; classify every pull request with exactly one
   `Literate-AI-Release: major.minor` or `Literate-AI-Release: none` line.
3. Use LitAI release commands for state transitions, RC tags, backports, checks, and
   publication. Treat forge branch protection as a separate setting that should mirror
   the policy, not as something LitAI silently configures.
4. Inspect worktrees and pull requests before using the marker-based, dry-run-first
   peer-work garbage collector.

### I am integrating the framework

1. Read the [CLI and configuration reference](configuration-and-cli.md) to understand
   the current supported operator surface.
2. Run the [conformance samples](samples.md).
3. Read [product integration, migration, and rollback](ova-and-migration.md) for the
   application-specific adapter and compatibility-reader boundary.

## Skills by task

Browse the [complete skill catalog](skills.md) for development, generation, source
analysis, documents, presentations, video, host preparation and release operations.

## Reference

- [Current features and release posture](current-features.md)
- [Progressive visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs)
- [HTML repository explorer](html-repository-explorer.md)
- [Troubleshooting](troubleshooting.md)
- [Glossary](glossary.md)
- [Repository documentation index](../README.md)
- [JSON Schemas](../../schemas/v1/)

## Current boundary

The installed `litai` catalog is an SDLC: onboard (`doctor`, `onboard create`,
`onboard adopt`, `onboard remove`, `status`), lower-level project mutation
(`init`, `init --convert`, `update`, `reparent`), project lifecycle and layout
operations (`project validate`, `project layout`, `project native-child`,
`project qualify`, `project lifecycle`, `project worktree`), the `dev` workflow
(`verify`, `lock`, `plan`, `rebuild`, `build`/`test`/`run`, `package`), and
versioned `release`. Authority, operator,
and inverse `spec *` commands stay available but are not the product front
door. `--target` selects a
generation/Flavor profile, while `--worker` selects local or command execution through a
typed dispatch contract. `litai rebuild`
runs a content-pinned project lifecycle driver; project-specific native builders remain
adapters rather than hidden policy in the neutral CLI. Product-specific UIs, domain
policy, native adapters, and operator workflows are not framework commands.

Today, `litai rebuild` selects the lifecycle binding declared by the project. A
Standard-bound project runs the provider-neutral per-Component application service with
source-only candidates, typed artifact assembly, accepted-source cache custody, and an
aggregate receipt. This repository declares a content-pinned external driver whose
samples still use the host lifecycle facade. Complete sample and qualification
migration, link/package actions, and root-integration acceptance remain delivery work.
See [the framework flow](framework-flow.md) for the explicit boundary map.

The [constraint classification decision](../decisions/0003-constraint-classification.md)
separates framework invariants from current repository policy and future delivery
claims. In particular, the high-level lifecycle is not a claim that every stage has an
independent mutable CLI command or that the included runners form a hardened OS sandbox.
