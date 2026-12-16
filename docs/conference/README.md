# Literate AI 1.5.x conference hub

Welcome to the Literate AI conference hub, refreshed for published
[v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0)
(with full Linux, macOS, and Windows Tier 3 native qualification — 28/28 jobs green)
and the **1.5.1** patch and curriculum refresh (Python 3.11–3.15 wheel support,
3-way `litai update` merge, large-repo `litai project layout` migration, and all
**14 standalone visual labs** under ADR 0071 `litai/` containment). Development on
`main` targets `1.6.0`; start at the repository's root `README.md` and
[getting-started guide](../user/getting-started.md) for daily operator commands.

Readable specifications are the starting point. Reviewable plans, selected targets,
independent acceptance, and retained evidence make the work accountable without
treating unfinished `1.6.0` roadmap items as shipped.

## Slides and downloads

- **[Open the refreshed conference slides](../presentations/literate-ai-evolution-conference/index.html)** (`v1.5.0` / `1.5.1` edition) in your browser. Arrow keys navigate, **N** opens speaker notes, and your browser's Print command creates a handout.
- **[Download the offline conference kit](https://jordanhubbard.github.io/literate-ai/downloads/literate-ai-conference-kit.zip)** with the refreshed standalone HTML5 slides, PowerPoint compatibility export, onboarding film, captions, and all **14 interactive labs (`00`–`13`)**. Unzip it and read `START-HERE.txt`.
- [Download the editable PowerPoint](../presentations/literate-ai-evolution-conference/literate-ai-evolution-conference.pptx).
- [Presenter guide and two-hour running order](presenter-guide.md).
- [Slide sources and factual ledger](../presentations/literate-ai-evolution-conference/README.md).

## The ideas behind the framework

1. **[Components, Flavors, and `litai/` containment](../user/concepts.md):** observable intent belongs in readable authority; derived-project catalogs stay contained under `litai/` (ADR 0071), while `litai onboard adopt` preserves native repositories in place.
2. **[The framework flow](../user/framework-flow.md):** `litai onboard create`/`adopt`/`remove`, `litai project layout`, locks, plans, `litai project native-child`, `litai project qualify`, builds, and independent acceptance have distinct jobs.
3. **[Evidence and project receipts](../user/configuration-and-cli.md#project-test-receipts):** a result applies to its recorded inputs, environment, and scope — backed by action-DAG caching, live worker telemetry, and `litai task queue`.
4. **[The HTML repository explorer](../user/html-repository-explorer.md):** inspect documented metadata, Components, relationships, hierarchical receipt trees, and source excerpts in one portable offline file.
5. **[Current features and release boundaries](../user/current-features.md):** distinguish the published `v1.5.0` distribution, the `1.5.1` patch refresh, and `1.6.0` development work.

## Watch the onboarding film

**Eight Hours to Make Coffee** follows Sam and LitAI through the engineering and the
excuses. The approved 12:04 animated film (originally produced for 1.3.1) uses recorded
dialogue and animation. English captions are available in the player and as downloads.

<!-- CONFERENCE_VIDEO -->

[Download the MP4](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.mp4) ·
[WebVTT captions](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.vtt) ·
[SRT captions](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.srt) ·
[Read the dialogue and annotations](../courses/full-onboarding/NARRATIVE.md)

The eight-hour anecdote is fictional, not a performance benchmark. Project examples
retain their stated native-platform and qualification limits.

## Explore the 14 progressive labs

The [14 standalone visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs/README.md)
use ADR 0071 `litai/` derived-project containment (`project/litai/literate.project.json`)
and cover 100% of Literate AI `1.5.0` and `1.5.1` user-facing features. Each opens
independently offline, derives its authority graph directly from its locked
`component.lock.json`, and exposes its specifications and exact retained sources.
Use `litai status`, `litai project validate .`, `litai build`, and `litai run` from
each lab's `project/` directory.

### Track I (`00`–`05`) — Core authority, composition & media

Progresses from 1 to 5 locked Components (`0` to `8` dependency edges across
JavaScript and Python Flavors):

- [00 — Grumpy Counter](https://github.com/jordanhubbard/literate-ai/blob/main/labs/00-grumpy-counter/index.html) (`litai status`, `litai graph`, CycloneDX SBOM · math, canvas)
- [01 — Orbital Teapot](https://github.com/jordanhubbard/literate-ai/blob/main/labs/01-orbital-teapot/index.html) (2-Component composition · physics, canvas)
- [02 — Unlicensed Birdsong](https://github.com/jordanhubbard/literate-ai/blob/main/labs/02-unlicensed-birdsong/index.html) (composable `package-zip` · music, Web Audio)
- [03 — Impossible Furniture](https://github.com/jordanhubbard/literate-ai/blob/main/labs/03-impossible-furniture/index.html) (3-Component JS + Python chain · 3D projection)
- [04 — Glitch Opera](https://github.com/jordanhubbard/literate-ai/blob/main/labs/04-glitch-opera/index.html) (3-Component fan-out · video, audio)
- [05 — Component Cathedral](https://github.com/jordanhubbard/literate-ai/blob/main/labs/05-component-cathedral/index.html) (5-Component `production` capstone · math, physics, 3D, music, video)

### Track II (`06`–`13`) — Literate AI 1.5.0 & 1.5.1 feature mastery

Progresses from 2 to 4 locked Components (up to 7 Flavors including Rust/Cargo and
sealed TypeScript npm SDKs):

- [06 — Contained Catalog & Status](https://github.com/jordanhubbard/literate-ai/blob/main/labs/06-contained-catalog/index.html) (`litai onboard create`, `litai/` containment, tracker/entrypoints, Python 3.11–3.15 wheels)
- [07 — Layout Migration Sandbox](https://github.com/jordanhubbard/literate-ai/blob/main/labs/07-layout-migration-sandbox/index.html) (`litai project layout plan/apply/recover`, O(1) large-repo streaming, Cargo hardlink skipping)
- [08 — Native Adoption Desk](https://github.com/jordanhubbard/literate-ai/blob/main/labs/08-native-adoption-desk/index.html) (`litai onboard adopt`, `litai onboard remove`, `--profile convert`)
- [09 — Lineage, Update & 3-Way Merge](https://github.com/jordanhubbard/literate-ai/blob/main/labs/09-lineage-update-merge/index.html) (3-way `litai update` merge, partial-clone lineage cache, `litai reparent`, `rebind-standard`)
- [10 — Native-Child Transaction Ledger](https://github.com/jordanhubbard/literate-ai/blob/main/labs/10-native-child-ledger/index.html) (atomic `litai project native-child` journals and filesystem custody)
- [11 — Authored Graph Qualification & Receipts](https://github.com/jordanhubbard/literate-ai/blob/main/labs/11-authored-qualify-graph/index.html) (`litai project qualify`, 3-attempt bounded repair, quarantined oracles, HTML receipt tree)
- [12 — Cargo & Sealed TypeScript SDK Foundry](https://github.com/jordanhubbard/literate-ai/blob/main/labs/12-cargo-typescript-sdk/index.html) (Rust/Cargo `shared-siblings` v3, offline verifier deps, stdio MCP `@3`, sealed TypeScript npm SDK)
- [13 — Workers, Tasks, DAG Cache & Release Train](https://github.com/jordanhubbard/literate-ai/blob/main/labs/13-workers-tasks-release/index.html) (`litai worker align --all`, live telemetry, `litai task queue`, LAN/HTTP DAG cache, tiered CI, release trains)

## Try Literate AI after the session

[Installation](../user/installation.md) and [Getting started](../user/getting-started.md)
provide the runnable entry points. Use the [user guide](../user/README.md) for the
task map and the [documentation index](../README.md) for deeper architecture.

**Welcome, attendees!** Start with the
[from-zero setup guide](attendee-setup.md): machines and tools (Python 3.11–3.15),
wheel installation, assistant choices, and your first lab.

**Current release posture:**
[v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0) is the
latest published release with full **Linux, macOS, and Windows Tier 3 native
qualification restored (28/28 jobs green)** and fresh-download verified wheel,
Claude plugin, and Codex plugin artifacts. The **1.5.1** patch refresh adds Python
3.11–3.15 binary-wheel compatibility (`PyYAML==6.0.4`), 3-way `litai update` merge,
large-repository `litai project layout` streaming, and this refreshed 14-lab
curriculum and conference kit. Development on `main` targets **1.6.0**.
(For archival provenance of the historical 1.3.1 snapshot, see the
[verified 1.3.1 publication record](../../verification/1.3.1-release-publication.json).)

All 14 browser previews and their complete `litai/` project inputs are included in
the offline kit under `LAB-AUTHORITY-001` and `LAB-REFRESH-151`.

[Source repository and questions](https://github.com/jordanhubbard/literate-ai)

The website is built from repository sources by the [site builder](../../scripts/build_conference_site.mjs)
and the [dedicated publication workflow](../../.github/workflows/conference-pages.yml).
Its deployment runs independently of product CI. The [publication check](../../scripts/verify_conference_site.py)
checks local navigation, required attendee artifacts, and offline archive integrity.
The [browser check](../../scripts/verify_conference_browser.mjs) exercises attendee
navigation, search, media metadata, lab interaction, and desktop/mobile layout using
the existing documentation browser toolchain.
The [publication record](publication.json) records the verified deployment, asset
hashes, and the scope of the checks.
