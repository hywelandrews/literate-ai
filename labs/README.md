# Literate AI labs

Welcome to the Literate AI hands-on visual labs! Literate AI connects readable
specifications, Components, and Flavors with actual builds, tests, and receipts.
Start with an offline browser preview (`index.html`), then run the documented
`litai` 1.5.1 lifecycle inside any lab's standalone `project/` directory.

All **14 standalone lab projects** (`00`–`13`) use **ADR 0071 `litai/` derived-project
containment** (`project/litai/literate.project.json`), are refreshed for **Literate AI
1.5.1** (`LAB-REFRESH-151`), and contain zero obsolete or retired lessons. Together,
Track I (`00`–`05`) and Track II (`06`–`13`) cover **100% of Literate AI 1.5.0 and
1.5.1 user-facing features**.

## Prerequisites

From zero, have a Mac (Apple Silicon or Intel), Linux computer, or Windows 11/WSL 2
machine; a current browser and terminal; **Python 3.11–3.15** (`PyYAML==6.0.4`),
Git/Git LFS, **Node.js 20+**, and **GNU Make** (plus Rust/Cargo if rebuilding Lab 12
natively); Literate AI 1.5.1; and a supported coding CLI (`opencode`, `claude`,
`codex`, or `cursor-agent`). Follow the
[getting-started guide](../docs/user/getting-started.md) and
[attendee setup guide](../docs/conference/attendee-setup.md) for installation steps.

## How the 14 labs are structured

Each numbered directory contains a self-contained canonical `project/` whose local
catalog lives under `project/litai/` (`framework_directory: "litai"`), while
top-level agent entrypoints (`AGENT.md`, `AGENTS.md`, `CLAUDE.md`,
`.cursor/rules/literate-ai.mdc`, `agents/openai.yaml`) remain at `project/` root
pointing to `litai/SKILL.md`.

- **Track I (`00`–`05`) — Core authority, composition & media:** progresses monotonically
  from **1 -> 2 -> 2 -> 3 -> 3 -> 5** locked Components (`0` to `8` `generation`/`build`
  dependency edges, `3` to `5` selected Flavors across `javascript`, `python`, `macos`,
  `make`, `zip`, and `sample-host` -> `dev` -> `staging` -> `production` workflows).
- **Track II (`06`–`13`) — 1.5.0 & 1.5.1 feature mastery:** progresses monotonically
  from **2 -> 2 -> 2 -> 3 -> 3 -> 3 -> 3 -> 4** locked Components (`2` to `6`
  dependency edges, up to `7` selected Flavors including `cargo`, `npm`, `pip`, `rust`,
  and `typescript`, through `dev` -> `staging` -> `production` workflows).

Each lab's offline `index.html` derives its authority graph directly from the actual
`project/litai/.../component.lock.json`, verifies locked SHA-256 digests for every
root and dependency Component, public interface, skill, workflow, and routing policy,
and separates Components, dependency edges, selected Flavors, and pinned authoring
inputs. The initial source is explicitly retained authoring input; only an actual
Standard rebuild can issue lifecycle acceptance and a receipt. (The historical
[1.3.1 qualification record](../verification/unprompted-ai-labs-1.3.1.json) remains
for archival reference; the 1.5.1 lab projects omit stale 1.3.1 receipts so admission
is never fabricated.)

## Track I: Core concepts & progressive media (`00`–`05`)

| Lab | Resolved graph | Flavors | Workflow / routing | Focus & media |
| --- | --- | --- | --- | --- |
| [00 — Grumpy counter](00-grumpy-counter/README.md) | 1 Component, 0 edges | `javascript`, `macos`, `make` | `sample-host` / `sample-host` | Single-Component authority, `litai status`, `litai graph`, `litai render html`, CycloneDX SBOM · Math, canvas |
| [01 — Orbital teapot](01-orbital-teapot/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make` | `dev` / `dev` | 2-Component `generation` + `build` composition · Physics, canvas |
| [02 — Unlicensed birdsong](02-unlicensed-birdsong/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make`, `zip` | `dev` / `dev` | Composable packaging (`package-zip`) · Music, Web Audio |
| [03 — Impossible furniture](03-impossible-furniture/README.md) | 3 Components (chain), 4 edges | `javascript`, `python`, `macos`, `make`, `zip` | `staging` / `staging` | Transitive 3-Component chain, mixed JS + Python Flavors · 3D projection |
| [04 — Glitch opera](04-glitch-opera/README.md) | 3 Components (fan-out), 4 edges | `javascript`, `python`, `macos`, `make`, `zip` | `staging` / `staging` | Fan-out graph with two data dependencies · Video, audio |
| [05 — Cathedral of tiny disasters](05-component-cathedral/README.md) | 5 Components (capstone), 8 edges | `javascript`, `python`, `macos`, `make`, `zip` | `production` / `staging` | Full 5-Component `production` capstone · Math, physics, 3D, music, video |

## Track II: Literate AI 1.5.0 & 1.5.1 feature mastery (`06`–`13`)

| Lab | Resolved graph | Flavors | Workflow / routing | 1.5.0 / 1.5.1 features covered |
| --- | --- | --- | --- | --- |
| [06 — Contained Catalog & Status](06-contained-catalog/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make`, `pip`, `python` | `dev` / `dev` | `litai onboard create` under `litai/` containment, `litai status`, `litai project tracker inspect`, `litai project agent-entrypoints`, Python 3.11–3.15 (`PyYAML==6.0.4`) wheel portability |
| [07 — Layout Migration Sandbox](07-layout-migration-sandbox/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make`, `python` | `dev` / `dev` | `litai project layout plan/apply/recover`, optional positional `[path]`, large-repo O(1) SHA-256 streaming (>1,500 files), gitignored & Cargo `target/` hardlink skipping, atomic rollback |
| [08 — Native Adoption Desk](08-native-adoption-desk/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make` | `dev` / `dev` | `litai onboard adopt` (native-first `native-project-bootstrap@1`, `locks.state = "not-applicable"`), `litai onboard remove`, explicit `--profile convert` & retained layout relocation |
| [09 — Lineage, Update & 3-Way Merge](09-lineage-update-merge/README.md) | 3 Components, 4 edges | `javascript`, `macos`, `make`, `python` | `staging` / `staging` | `litai update` hunk-level 3-way merge & minimal `diff3` conflicts, unreachable-doc & unreferenced-asset compatibility guards, `~/.cache/literate-ai/repository-lineage/` canonicalized partial-clone cache, `litai reparent` (ADR 0049), `litai project lifecycle rebind-standard`, HTML tree explorer |
| [10 — Native-Child Transaction Ledger](10-native-child-ledger/README.md) | 3 Components, 4 edges | `javascript`, `macos`, `make`, `python` | `staging` / `staging` | Atomic `litai project native-child` (`plan-add`, `plan-revise`, `apply`, `status`, `recover`), wide native filesystem custody, retained-parent refusal boundaries (ADRs 0062, 0066) |
| [11 — Authored Graph Qualification & Receipts](11-authored-qualify-graph/README.md) | 3 Components, 4 edges | `javascript`, `macos`, `make`, `python`, `zip` | `staging` / `staging` | `litai project qualify plan/apply` (ADR 0072), typed bounded 3-attempt repair loops & quarantined oracles (ADRs 0069, 0087), independent promotion authoring (ADR 0070), `retained-project-promotion-evidence@1` (ADR 0058), hierarchical HTML receipt tree explorer (ADR 0060) |
| [12 — Cargo & Sealed TypeScript SDK Foundry](12-cargo-typescript-sdk/README.md) | 3 Components, 4 edges | `cargo`, `javascript`, `macos`, `make`, `npm`, `rust`, `typescript` | `staging` / `staging` | Rust/Cargo `build-cargo` shared-siblings v3 layout, bounded lexical path cache, offline Rust library verifier deps, retained Cargo stdio MCP IPC `@3`, sealed TypeScript npm SDK packages (ADR 0073) |
| [13 — Workers, Tasks, DAG Cache & Release Train](13-workers-tasks-release/README.md) | 4 Components, 6 edges | `javascript`, `macos`, `make`, `python`, `zip` | `production` / `staging` | `litai worker align --all` & read-only live telemetry (ADR 0059), linked git worktrees (`WORKTREE-002`), `litai task queue` & 72h reclaim (ADRs 0064, 0065, 0083), action-DAG LAN/HTTP shared cache & continuous shadow qualification (ADR 0063), tiered CI (ADR 0084), `litai release plan --dry-run` & `git patch-id --stable` reuse (ADR 0085) |

## 1.5.0 / 1.5.1 Feature-to-Lab Coverage Matrix

Every user-facing 1.5.0 and 1.5.1 feature is mapped to at least one interactive lab:

| Feature / Milestone | Description | Primary lab(s) |
| --- | --- | --- |
| ADR 0071 `litai/` derived-project containment (`PROJECT-LAYOUT-001`) | New projects default to `litai/literate.project.json` with root agent entrypoints pointing to `litai/SKILL.md` | All 14 labs (`00`–`13`), deep dive in `06-contained-catalog` |
| `litai status`, `litai graph`, CycloneDX SBOM & `litai render html` | Single-command health/lock status, authority DAG export, SBOM provenance, and offline HTML explorer | `00-grumpy-counter`, `06-contained-catalog`, `09-lineage-update-merge` |
| `litai project tracker inspect` & `litai project agent-entrypoints` | Contained manifest tracker inspection and multi-provider agent entrypoint verification | `06-contained-catalog` |
| Python 3.11–3.15 wheel portability (`PyYAML==6.0.4`) | Pure-Python wheel compatibility with prebuilt CPython 3.15 binary wheels | `06-contained-catalog` |
| `litai project layout plan/apply/recover` & positional `[path]` | Contained layout migration planning, acknowledgment, atomic rollback, and optional positional path ergonomics | `07-layout-migration-sandbox` |
| Large-repo O(1) streaming & Cargo `target/` hardlink skipping | Stream past 1,500 files / >256 MiB while skipping gitignored trees and Cargo hardlinks | `07-layout-migration-sandbox` |
| Native-first `litai onboard adopt` (`native-project-bootstrap@1`) & `onboard remove` | In-place native adoption (`locks.state = "not-applicable"`), clean removal, and `--profile convert` comparison (`ADOPT-CLI-001`) | `08-native-adoption-desk` |
| `litai update` hunk-level 3-way merge & minimal `diff3` conflicts | Auto-merge non-overlapping upstream/local hunks and emit minimal conflict markers | `09-lineage-update-merge` |
| Unreachable-doc & unreferenced-asset compatibility guards | Hold back incompatible upstream docs/assets while preserving local `component_flavor_selectors` and shims | `09-lineage-update-merge` |
| Persistent `~/.cache/literate-ai/repository-lineage/` partial-clone cache | Canonical URL-keyed `--filter=blob:none` batched OID fetch cache | `09-lineage-update-merge` |
| `litai reparent` (ADR 0049) & `litai project lifecycle rebind-standard` | Predecessor-origin continuity across renames/migrations and Standard wheel rebinding | `09-lineage-update-merge` |
| Atomic `litai project native-child` (`plan-add`, `plan-revise`, `apply`, `status`, `recover`) | Crash-safe native-child membership journals, wide filesystem custody, retained-parent refusal (ADRs 0062, 0066) | `10-native-child-ledger` |
| `litai project qualify plan/apply` & bounded 3-attempt repair loops | Authored native graph qualification, private oracle quarantine, and terminal custody-drift refusal (ADRs 0069, 0070, 0072, 0087) | `11-authored-qualify-graph` |
| Retained receipt promotion (`retained-project-promotion-evidence@1`) & HTML receipt tree | Read-only authority observation, historical admission, and hierarchical HTML receipt tree explorer (ADRs 0058, 0060) | `11-authored-qualify-graph` |
| Rust/Cargo `shared-siblings` v3, offline verifier deps & stdio MCP IPC `@3` | Bounded lexical Cargo path cache, offline `serde_json` verifier harness, retained Cargo MCP stdio IPC (`CARGO-COMPAT-001`) | `12-cargo-typescript-sdk` |
| Sealed TypeScript npm SDK packages (ADR 0073) | Compose sealed `.d.ts` + ESM npm SDK packages alongside Rust/Cargo in a 7-Flavor lock | `12-cargo-typescript-sdk` |
| `litai worker align --all`, live telemetry & linked git worktrees | Pre-CI worker alignment, authenticated read-only live telemetry (ADR 0059), and linked git worktree custody (`WORKTREE-002`) | `13-workers-tasks-release` |
| `litai task queue`, checkpoints & 72-hour reclaim recovery | Roadmap-backed task claiming, read-back verification, cross-provider provenance (ADRs 0064, 0065, 0083) | `13-workers-tasks-release` |
| Production action DAG, verified LAN shared cache & shadow qualification | Content-addressed action DAG reuse, fail-closed LAN/HTTP cache, continuous shadow qualification (ADR 0063) | `13-workers-tasks-release` |
| Tiered on-demand CI & `litai release plan --dry-run` (`patch-id` reuse) | Tier 1/2/3 matrix selection (ADR 0084) and bounded release trains with `git patch-id --stable` lane reuse (ADR 0085) | `13-workers-tasks-release` |

## Build and run through Literate AI

Starting at the repository root (with Literate AI 1.5.1 installed):

```bash
cd labs/00-grumpy-counter/project
litai doctor
litai status
litai project validate .
litai project lifecycle rebind-standard --project . --apply --acknowledge
litai build --update-receipt
litai run litai/components/frontend-application/grumpy-counter -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/` in your browser. Keep the terminal running while
using the lab; press Ctrl+C when finished. `litai build` runs the Standard
lifecycle: it resolves the locked inputs, builds, tests, and independently accepts
the application before exporting what `litai run` executes. A fresh build can
invoke your configured coding assistant and consume model credits. If a current
accepted source entry is already available, use `litai build --from-accepted-source`
to require its revalidation and prevent a model call. Missing or stale evidence is
an error, rather than permission to bypass the harness.

Each numbered lab has its own `project/` directory: change into that directory to
use its default Component. The checked-in host selection is macOS; swap the host
Flavor (`--flavor=-flavor://literate-ai/os-macos --flavor=+flavor://literate-ai/os-linux`
or `os-windows`) to rebuild on Linux or Windows.

For a quick preview, open any lab's `index.html` directly. The source inspector
shows complete authored and selected authority bytes with SHA-256, including
dependency Component specifications and public interfaces. These hashes identify
content; the separate project receipt records what the lifecycle tested.

## Authoring & verification tooling

The shared authoring inputs are [the visual system](shared/lab.css) and
[the shared lab runtime](shared/lab-runtime.js). The
[builder](scripts/build_labs.py) creates all 14 standalone offline previews, and the
[verifier](scripts/verify_labs.py) checks their structure, ADR 0071 `litai/`
containment, 1.5.1 posture, progressive graphs, media coverage, and offline boundary.

Maintainer-only preview assembly and regression checks are described in
[the authoring guide](scripts/README.md). Attendees should use `litai` commands above.

Validation sources: [source-integrity regressions](scripts/test_lab_sources.py),
[real-browser interaction checks across all 14 labs](scripts/test_labs_browser.cjs),
and [media/audio/video capture checks](scripts/test_lab_media.cjs).
