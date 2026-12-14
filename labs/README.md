# Literate AI labs

> **1.5.x refresh notice (`LAB-REFRESH-151`):** These six standalone lab projects
> are currently pinned to the historical `1.3.1` Standard distribution identity
> and legacy root layout while `LAB-REFRESH-151` (targeted for `1.5.1`) migrates
> them to `1.5.x` Standard pins and `litai/` derived-project containment. They
> remain valid under both the published `1.3.1` wheel and current `main`; for
> current `v1.5.0` onboarding and commands, see the
> [getting-started guide](../docs/user/getting-started.md).

Welcome, Unprompted AI attendees—welcome aboard! These labs accompany Jordan Hubbard’s session. Literate AI connects readable specifications, Components and Flavors with actual builds, tests and receipts. Start with a browser preview, then use the documented project lifecycle for the canonical exercises.

From zero, have a Mac, Linux computer or Windows 11/WSL 2 machine; a current browser and terminal; Python 3.11+, Git/Git LFS, Node.js 20+ and GNU Make; Literate AI 1.3.1; and the OpenRouter key in your session email. Choose OpenCode or Claude Code for the documented emailed-key path. Codex CLI and Cursor Agent are also framework adapters with separate authentication/configuration requirements. Follow the [attendee setup guide](../docs/conference/attendee-setup.md) for exact installation and assistant steps.

These labs teach Literate AI by making increasingly unreasonable little machines.
Each numbered directory contains a self-contained canonical `project` whose local
catalog inherits from the historical Literate AI 1.3.1 conference snapshot
(`87506c804210c46835723e11d1ca1c6cae0f496c`) and validates under both the published
1.3.1 wheel and current `main`. Across the six labs, the resolved authority graph
grows progressively from 1 to 5 locked Components, 0 to 8 `generation`/`build`
dependency edges, 3 to 5 selected Flavors (`javascript`, `python`, `macos`, `make`,
`zip`), 2 to 4 pinned skills, and `sample-host` through `dev`, `staging`, and
`production` workflows. Each lab’s complete UI specification lives under its
`components/frontend-application` directory, alongside its dependency Component
specifications and public interfaces under `components/data`.

The offline `index.html` is the authored initial preview. Its authority graph is
derived directly from the actual `component.lock.json`, verifies locked SHA-256
digests for every root and dependency Component, public interface, skill, workflow,
and routing policy, and separates Components, dependency edges, selected Flavors,
and pinned authoring inputs. The initial source is explicitly retained authoring
input; only an actual Standard rebuild can issue lifecycle acceptance and a receipt.
The historical [1.3.1 qualification record](../verification/unprompted-ai-labs-1.3.1.json)
records the original single-Component 1.3.1 rebuilds, accepted-source builds, and
HTTP runs; the updated projects omit stale receipts so admission is never fabricated.

| Lab | Resolved graph | Flavors | Workflow / routing | Media |
| --- | --- | --- | --- | --- |
| [00 — Grumpy counter](00-grumpy-counter/README.md) | 1 Component, 0 edges | `javascript`, `macos`, `make` | `sample-host` / `sample-host` | Math, canvas |
| [01 — Orbital teapot](01-orbital-teapot/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make` | `dev` / `dev` | Physics, canvas |
| [02 — Unlicensed birdsong](02-unlicensed-birdsong/README.md) | 2 Components, 2 edges | `javascript`, `macos`, `make`, `zip` | `dev` / `dev` | Music, Web Audio |
| [03 — Impossible furniture](03-impossible-furniture/README.md) | 3 Components (chain), 4 edges | `javascript`, `python`, `macos`, `make`, `zip` | `staging` / `staging` | 3D projection |
| [04 — Glitch opera](04-glitch-opera/README.md) | 3 Components (fan-out), 4 edges | `javascript`, `python`, `macos`, `make`, `zip` | `staging` / `staging` | Video, audio |
| [05 — Cathedral of tiny disasters](05-component-cathedral/README.md) | 5 Components (capstone), 8 edges | `javascript`, `python`, `macos`, `make`, `zip` | `production` / `staging` | Math, physics, 3D, music, video |

Build and run through Literate AI (starting at the repository root):

```bash
cd labs/00-grumpy-counter/project
litai doctor
litai status
litai build --update-receipt
litai run components/frontend-application/grumpy-counter -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/` in your browser. Keep the terminal running while
using the lab; press Ctrl+C when finished. `litai build` runs the Standard
lifecycle: it resolves the locked inputs, builds, tests and independently accepts
the application before exporting what `litai run` executes. A fresh build can
invoke your configured coding assistant and consume model credits. If a current
accepted source entry is already available, use `litai build --from-accepted-source`
to require its revalidation and prevent a model call. Missing or stale evidence is
an error, rather than permission to bypass the harness.

The verified initial-source exercise uses a fresh build/cache directory. Version
1.3.1 has known limitations when discovering optional committed caches or multiple
historical retained-source provider bindings. Keep the default cache target and
follow the project's reviewed retained-source instructions; the qualification
record links those limitations. Normal assistant-backed regeneration is a
separate exercise and was not used to manufacture the initial lab receipts.

The `--litai-serve` arguments belong to the lab application; `litai run` passes
them to the accepted executable. They are not a separate Python web server.
Each numbered lab has its own `project` directory: change into that directory to
use its default Component. The checked-in host selection is macOS; the project
README describes selecting another host Flavor and rebuilding.

For a quick preview, open a lab’s `index.html` directly. The source inspector
shows complete authored and selected authority bytes with SHA-256, including
dependency Component specifications and public interfaces. These hashes identify
content; the separate project receipt records what the lifecycle tested.

All six labs now resolve as standalone canonical projects with progressive
multi-Component composition (1 -> 2 -> 2 -> 3 -> 3 -> 5 locked Components),
verified lock-derived graphs, and desktop/mobile browser evidence under
LAB-AUTHORITY-001. Internal drawing/audio roles are never mislabeled as Components.

The shared authoring inputs are [the visual system](shared/lab.css) and
[the shared lab runtime](shared/lab-runtime.js). The
[builder](scripts/build_labs.py) creates the independent artifacts, and the
[verifier](scripts/verify_labs.py) checks their structure, media coverage, and
offline boundary.


Maintainer-only preview assembly and regression checks are described in
[the authoring guide](scripts/README.md). Attendees should use `litai build` and
`litai run` above.

Validation sources: [source-integrity regressions](scripts/test_lab_sources.py) and
[real-browser interaction checks](scripts/test_labs_browser.cjs).
