# Two-hour symposium running order

This guide pairs with the refreshed **`v1.5.0` / `v1.5.1` conference deck** and
**14-lab curriculum**. Use the [current feature guide](../user/current-features.md)
for live availability between published `v1.5.0`, the `1.5.1` patch refresh, and
`1.6.0` development on `main`.

Use the [browser deck](../presentations/literate-ai-evolution-conference/index.html)
as the main narrative. Keep the [attendee hub](README.md) open in a second tab and
download the offline kit before presenting. The deck and all 14 labs open from disk,
so a lost network connection need not interrupt the session.

| Minutes | Segment | Material and aim |
| --- | --- | --- |
| 0–15 | Motivation and onboarding | Establish the problem, then show the 12:04 film (`Eight Hours to Make Coffee`, originally produced for 1.3.1). Frame its waiting anecdote as fiction rather than a measured benchmark. |
| 15–35 | Core concepts & `litai/` containment | Components, Flavors, ADR 0071 `litai/` containment, `litai onboard create`/`adopt`/`remove`, `litai project layout`, locks, and the distinction between generated tests and independent acceptance. |
| 35–55 | Lessons across releases (`0.x` → `1.5.x`) | Explain how readable intent grew into production custody: published `v1.5.0` (Linux, macOS, and Windows Tier 3 28/28 green, native-child journals, authored-qualify, Rust/Cargo + sealed TypeScript SDKs, workers & tasks), `1.5.1` (Python 3.11–3.15 wheels, 3-way `litai update` merge, large-repo layout, 14 labs), and `1.6.0` development. |
| 55–80 | Interactive Track I & Track II labs | Start with Lab 00 (Grumpy Counter) and Lab 05 (Component Cathedral), then walk through two Track II labs (such as Lab 08 Native Adoption Desk and Lab 12 Cargo & Sealed TypeScript SDK Foundry). Explain how every `index.html` derives its graph from `project/litai/.../component.lock.json`. |
| 80–105 | Adoption, observability & evidence | Walk through the HTML repository explorer, hierarchical receipt trees, `litai worker align --all`, live telemetry, `litai task queue`, and the limits of reusing earlier receipts. |
| 105–120 | Questions and next steps | Return to the attendee hub and [attendee setup guide](attendee-setup.md). Point to installation, getting started, the user guide, source, and issue tracker. |

## Presenter controls

- Deck: arrow keys, Page Up/Down, or Space advance; **N** toggles notes, **F** toggles fullscreen. The URL hash preserves the current slide.
- Film: enable English captions through the player controls. The MP4 and both subtitle formats are in the download kit.
- Labs: open any of the 14 `labs/*/index.html` files directly. Audio examples require an explicit click to start sound. The source inspector and harness panel explain what each lab locks and what still requires a Standard rebuild.
- Handout: print the HTML deck from the browser with background graphics enabled. The compatibility PowerPoint is available for editing.

## Claims to keep precise

- Distinguish published **[v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0)** (Linux, macOS, and Windows Tier 3 28/28 green), the **1.5.1** patch refresh, and **1.6.0** development on `main`. Never present unchecked `1.6.0` roadmap work (such as FreeBSD first-class qualification, Windows ARM64, retained scale limits, or performance telemetry) as shipped.
- Each lab's bundled source is retained authoring input; only an actual Standard rebuild issues lifecycle acceptance and a receipt.
- If an optional live command or network service fails, use the retained source and documented boundary. Explain the observed failure instead of substituting an illustration for a successful live run.
