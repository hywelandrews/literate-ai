# Factual source ledger

All claims are repository-local and current as of 2026-12-14.

| Slides | Claim | Authority |
| --- | --- | --- |
| 1–5 | Specification-led purpose, `litai/` derived-project containment, `litai onboard create`/`adopt`/`remove`, `litai project layout`, exact Component/Flavor/skill/workflow/routing authority, evidence-gated lifecycle | `PROJECT.md`; `README.md`; `SKILL.md`; `docs/user/framework-flow.md`; `docs/user/project-layout.md` |
| 4 | Repository and Component DAG composition under `litai/` | `docs/architecture/repository-inheritance.md`; `docs/user/components-and-versioning.md` |
| 5, 8–9 | Generated source is a candidate; independent acceptance, `litai project native-child` journals, `litai project qualify` bounded 3-attempt repair with quarantined oracles, and receipts remain separate | `docs/user/models-and-generation.md`; `docs/architecture/design-traceability.md`; `CHANGELOG.md` (ADRs 0062, 0066, 0069, 0070, 0072, 0087) |
| 6–7 | Release evolution from 0.x through published `v1.5.0`, `1.5.1` patch refresh, and `1.6.0` development | Git tags; `CHANGELOG.md`; `docs/roadmap/active-work.md`; `docs/roadmap/release-goals.json`; ADRs 0039, 0044–0050, 0059, 0062–0066, 0071–0073, 0083–0087 |
| 7, 13 | Latest published release is `v1.5.0` with full Linux, macOS, and Windows Tier 3 qualification (28/28 jobs green); `1.5.1` adds Python 3.11–3.15 (`PyYAML==6.0.4`), 3-way `litai update` merge, large-repo layout migration, and refreshed 14-lab/conference materials; `main` develops `1.6.0` | `src/literate_ai/version.py`; `README.md`; `literate.release.json`; `docs/roadmap/release-goals.json`; `docs/user/installation.md`; `CHANGELOG.md` |
| 8, 10 | Single-file provenance-bound HTML repository explorer, hierarchical receipt tree explorer, read-only live worker telemetry (`litai worker`), and roadmap-backed `litai task queue`, plus the deliberate non-IDE boundary | `docs/user/html-repository-explorer.md`; `docs/user/current-features.md`; ADRs 0059, 0060, 0083 |
| 11–12 | Fourteen standalone offline labs (`00`–`13`) under ADR 0071 `litai/` containment: Track I (`00`–`05`) progressive 1→5 Component media composition and Track II (`06`–`13`) full 1.5.0/1.5.1 feature mastery (including Rust/Cargo + sealed TypeScript npm SDKs and workers/tasks/release trains) | `labs/README.md`; `labs/scripts/verify_labs.py`; each lab's `lab.json`, `project/litai/` lock, and generated `index.html` |
| 13 | FreeBSD first-class qualification, Windows ARM64, retained scale limits, command workers, and `1.6.0` performance telemetry remain open development work | `PROJECT.md`; `docs/user/current-features.md`; `docs/roadmap/active-work.md`; `docs/roadmap/release-goals.json` |

Counts used in the deck and documentation are catalog facts, not adoption or
productivity claims: nine language Flavors, six cataloged build-system Flavors,
three currently Tier 3 qualified OS families (`linux`, `macos`, `windows`, with
`freebsd` active work), eleven packaging Flavors (including `package-node-sdk`),
and fourteen standalone visual labs (Track I `00`–`05` and Track II `06`–`13`).
