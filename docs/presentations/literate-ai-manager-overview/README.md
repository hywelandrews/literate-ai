# Manager and engineering overview

This is the reproducible authoring package for the **1.5.1** manager and
engineering document pair: a `presentation` member (Google Slides deck) and a
`narrative` member (Google Doc), per
`component://literate-ai/literate-ai-overview`'s declared realization.

**1.5.1 edition published and export-back verified.** This package carries the
refreshed **1.5.1** edition covering the shipped `v1.5.0` architecture and `1.5.1`
refresh train: derived-project `litai/` containment (ADR 0071) and
`litai project layout plan/apply/recover`, native-first
`litai onboard adopt`/`create`/`remove`, atomic `litai project native-child`,
`litai project qualify` and retained receipt promotion, Rust/Cargo and sealed
TypeScript npm SDK packages (`package-node-sdk`, ADR 0073), persistent
canonicalized partial-clone lineage fetches and hunk-level 3-way merge,
`litai worker align` with production action DAG and verified LAN shared caches,
tiered CI (ADR 0084) with 28/28 Linux/macOS/Windows Tier 3 qualification green,
Python 3.11–3.15 wheel support (`PyYAML==6.0.4`), and the expanded progressive lab
curriculum (`00`–`13`). Both stable Google Workspace resources below were updated
in place and export-back verified for `1.5.1` (receipt
`sha256:3b11a5e1b9657611bfdf3be249668bf1b72f6bad63d036eaaade172524e14c72`).

Published presentation (stable resource, v48): [Literate-AI — Application Foundry Vision](https://docs.google.com/presentation/d/1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE/edit?usp=drivesdk)

Published narrative (stable resource, v57): [Literate-AI — Application Foundry Narrative (1.5.1 edition)](https://docs.google.com/document/d/1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA/edit?usp=drivesdk)

Start with the [1.5.1 deliverables](current-deliverables.md), then read
the [deck specification](deck-specification.md),
[narrative specification](narrative-specification.md), [source notes](source-notes.md),
and [QA ledger](qa-ledger.md). The local [regeneration skill](SKILL.md) describes the
update workflow. Its model-facing inputs are the
[deck-authoring prompt](prompts/deck-authoring-prompt.md) and
[image prompts](prompts/image-prompts.md).

The [deck builder](build_deck.py), [narrative builder](build_narrative.py),
[slide rasterizer](render_slides.py), [Google Workspace publisher](publish_google_workspace.py),
and [regeneration launcher](regenerate.sh) derive the PowerPoint and Word outputs
from this reviewed package using `python-pptx` and `python-docx`. Image assets are
retained because they are authored presentation inputs, not generated application source.
`regenerate.sh` prefers the pinned OBJ_DIR toolchain from `make doc-toolchain-bootstrap`
so a vanilla worker with no Codex plugin can rebuild. The prior
[`build_deck.mjs`](build_deck.mjs) path remains a discovered fallback only (see
[source notes](source-notes.md)'s "Codex-independent rebuild" entry). That backend choice
was always project-local, never a dependency of the generic Literate-AI authoring skill,
and was never copied into initialized projects.

## Release Policy source status

The source package and both regenerated members now document writable Free/Pre-release
`main`, exact-main RC tags, release-line lockdown and README Release Engineer authority,
per-project strict/loose patch authority, mandatory `Literate-AI-Release` pull-request
classification, safe marker-based branch collection, continuous contribution
disposition, bounded release trains (ADR 0085), document-pair preflight, and the
implemented 0.9–1.4 foundations plus the shipped `v1.5.0` and `1.5.1` refresh
capabilities: derived-project `litai/` containment (ADR 0071), `litai project layout
plan/apply/recover`, native-first `litai onboard adopt`/`create`/`remove`, atomic
`litai project native-child`, `litai project qualify` and retained receipt promotion,
Rust/Cargo and sealed TypeScript npm SDK packages (`package-node-sdk`), persistent
canonicalized partial-clone lineage fetches and hunk-level 3-way merge,
`litai worker align` with production action DAG and verified LAN shared caches,
tiered CI (ADR 0084) with 28/28 Linux/macOS/Windows Tier 3 green, Python 3.11–3.15
wheel support (`PyYAML==6.0.4`), and the expanded progressive lab curriculum (`00`–`13`).
Local acceptance and the completed `1.5.1` preflight, in-place publication, and
export-back verification receipts are recorded in [the QA ledger](qa-ledger.md).

Visual inputs: [cover](assets/cover-hero.png),
[manager section](assets/manager-section.png),
[engineering section](assets/engineering-section.png),
[one specification to many implementations](assets/one-many.png),
[legacy transformation](assets/legacy-transform.png),
[lifecycle gates](assets/lifecycle-gates.png),
[generation key](assets/generation-key.png),
[gate failure](assets/gate-failure.png),
[isolation containment](assets/isolation-containment.png), and
[evidence artifact](assets/evidence-artifact.png). The application-scale sequence uses the
[application foundry](assets/application-foundry.png),
[living portfolio](assets/living-portfolio.png) visual.
