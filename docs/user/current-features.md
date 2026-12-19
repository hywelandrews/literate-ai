# Current features and release posture

This page is the version-aware map of Literate AI's operator-visible features.
The source tree on `main` is the **1.6.0 development line**. The latest published
release prior to `1.5.3` is **1.5.2**. A feature
described as *current development* below may therefore be newer than the latest wheel.
Use the [release page](https://github.com/jordanhubbard/literate-ai/releases/latest)
for published artifacts and the [active queue](../roadmap/active-work.md) for unfinished
qualification.

## Available in the current development tree

| Capability | What it provides | Start here |
| --- | --- | --- |
| Reviewed onboarding | Read-only plans and acknowledged application for existing repositories (`litai onboard adopt` native in-place under `litai/` by default, `litai onboard remove`, or explicit `--profile convert`) and new projects (`litai onboard create`). | [Getting started](getting-started.md) |
| Derived-project `litai/` containment & migration | New derived projects contain framework files beneath `litai/` (`litai/literate.project.json`); legacy root-placed projects migrate via `litai project layout plan/apply/recover` or automatic `litai update` migration (ADR 0071). | [Project layout](project-layout.md#derived-project-containment) |
| Readable authority | Markdown Component specifications, selected Flavors, pinned skills, workflows, routing, and lifecycle drivers form the exact generation recipe. | [Core concepts](concepts.md) |
| Exact Component DAGs | Projects inherit and compose versioned Components, Flavors, skills, assets, and repository sources without flattening their ownership. | [Components and versioning](components-and-versioning.md) |
| Atomic native-child composition | `litai project native-child` (`plan-add`, `plan-revise`, `apply`, `status`, `recover`) executes journaled membership transactions for qualified native children (ADRs 0062, 0066). | [Project layout](project-layout.md) |
| Authored native graph qualification | `litai project qualify plan/apply` qualifies authored native graphs with independent promotion authoring, reviewed command renewal, and typed bounded repair (ADRs 0069, 0070, 0072, 0086, 0087). | [Framework flow](framework-flow.md) |
| Evidence-gated lifecycle | `verify`, `lock`, `plan`, `build`, `test`, `run`, `package`, `rebuild`, and `release` retain independently checkable identities and receipts. | [Framework flow](framework-flow.md) |
| Multi-language targets & sealed SDKs | Cataloged language Flavors cover C++, Elixir, Go, JavaScript, Python, Rust, Swift, TypeScript (including sealed TypeScript npm SDK packages per ADR 0073), and Zig. Make and Bazel are the primary build-system pair; Cargo, CMake, Mix, and repo-man are also cataloged for bounded profiles. | [Flavors and targets](flavors-and-targets.md) |
| Native, remote & cached execution | Local, SSH, and private command workers share typed lifecycle requests, capability checks, live worker telemetry, production action-DAG scheduling, and verified LAN/HTTP shared caches across Linux, macOS, and Windows. | [Test matrix](test-matrix.md) |
| Retained-source adoption | Existing source remains release authority while a reviewed specification is drafted and repeatedly qualified; includes retained receipt promotion (`promote-retained`) and hierarchical tree HTML explorer. | [Source to specification](source-to-specification.md) |
| CycloneDX and package custody | Source and resolved dependency graphs, cache identities, package plans, constructed bytes, and independent package verification remain distinct (including remote `.deb` and per-unit retained packaging foundations). | [Caches, packages, and publication](caches-packages-publication.md) |
| HTML repository explorer | A generated, single-file, provenance-bound view of effective repositories, Components, Flavors, skills, identities, and selected source excerpts. | [HTML repository explorer](html-repository-explorer.md) |
| Tiered CI & bounded release trains | Release publication checks a machine-readable goal ledger, enforces `release_train` scope/WIP caps (`1.6.0+`), supports parallel release lines and patch-ID lane reuse, and tiers non-core CI packs on demand (ADRs 0084, 0085). | [Project releases](../architecture/project-releases.md) |
| Tracked external skill mixins | Horizontal per-project composition of standalone agent-skill Git repositories (`litai skills mixin add/list/remove`) and moving catalog references (`litai catalog copy --track`) with three-way merge updates via `litai update` and horizontal `litai graph` projection (ADR 0090). | [Configuration and CLI](configuration-and-cli.md) |

## Current development emphasis

The `1.5.x` release line builds on the shipped `v1.5.0`/`v1.5.1`/`v1.5.2` releases (which delivered
`litai/` containment, production action-DAG scheduling with verified LAN shared
caches, native-child transactions, authored graph qualification, tiered CI,
restored Linux/macOS/Windows Tier 3 qualification, Python 3.15 wheels,
adoption/update reliability fixes, refreshed 14-lab, short-course,
overview, and conference collateral, contained identity-migration history
validation, content-addressed Mermaid caching, scoped documentation and test
impact analysis, multi-component incremental source-cache isolation, SCC
dissolution, CI velocity/tier hygiene, and structural mistake enforcers) rather
than introducing a second orchestration system. Deferred platform and scale programs
(`RETAINED-SCALE-LIMITS-001`, `RETAINED-UNIT-PACKAGE-001`, `HOST-WINARM-001`,
`COMMAND-WORKER-001`, `WORKER-001`, and `SDLC-001`) continue on `main` for `1.6.0`,
while the `1.5.3` release adds tracked external skill mixins and moving catalog
references (`SKILL-MIXIN-001`, ADR 0090). Unchecked acceptance items on `main` are not release claims.

The 1.5.x release line (and earlier 1.3.1 patch line) has its own published release
record and historical goal manifest. Work on `main` does not retroactively change a
published release's qualification.

## Deliberate boundaries

- Generated source is not trusted merely because a model produced it or its own tests
  pass. Independent acceptance and current receipts remain required.
- The HTML explorer is an authority and provenance browser, not a general source-code
  IDE with symbol navigation.
- FreeBSD support is active work, not a fourth qualified first-class platform yet.
- Source-to-specification translation does not retire original-source authority until
  repeated clean regeneration and parity evidence satisfy the promotion contract.
- Catalog presence is not universal qualification. A Flavor can be available for a
  bounded profile while broader native, installed, worker, or publication evidence
  remains open.

## Learn by making strange things

The [visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs) are 14 progressively composed, free-standing projects using ADR 0071 `litai/` containment:

- **Track I (`00`–`05`)** begins with a single-Component grumpy counter (plus `litai status`,
  `litai graph`, and CycloneDX SBOM inspection) and progresses through two- and
  three-Component graphs to a five-Component cathedral combining math, physics, 3D
  projection, music, audio, and video capture across JavaScript and Python Flavors.
- **Track II (`06`–`13`)** covers every 1.5.0 and 1.5.1 user-facing feature: contained
  catalogs and Python 3.11–3.15 wheels, layout migration and O(1) large-repo streaming,
  native-first `litai onboard adopt`/`remove`, lineage caching and 3-way `litai update`
  merge, atomic `litai project native-child` journals, `litai project qualify` bounded
  repair and HTML receipt trees, Rust/Cargo + sealed TypeScript npm SDK composition,
  and worker alignment, task queues, action-DAG LAN caching, tiered CI, and release trains.

Each lab exposes its readable specifications, lock-derived authority graph, and
exact bundled source beside the running artifact. The surrounding-harness panel
distinguishes retained authoring inputs from actual canonical Components,
selected Flavors, and lifecycle receipts under `LAB-AUTHORITY-001` and `LAB-REFRESH-151`.
