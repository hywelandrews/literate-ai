# Deck specification

## Audience and promise

Conference attendees who understand software delivery but may not know Literate AI.
In fourteen slides, establish the problem, the authority/evidence inversion, the
Component model, its evolution through `v1.5.0` and the `1.5.1` patch refresh,
the `litai/` containment and onboarding lifecycle, the 14-lab Track I + Track II
curriculum, the honest release posture (`v1.5.0` published across Linux, macOS, and
Windows; `1.5.1` patch refresh; `1.6.0` on `main`), and a memorable artistic
demonstration. Never imply that unchecked roadmap work is shipped.

## Visual direction

Use the maintained manager deck's charcoal, cream, orange, blue, and NVIDIA-green
language. Prefer one diagram or visual field per slide, generous negative space, short
headlines, and browser-native HTML/CSS composition. Lab screenshots may appear once
each in the narrative (the cathedral also returns as the full argument on slide 12).
Every slide carries speaker notes and a small source pointer. The primary artifact is
one offline HTML file with keyboard, touch, URL, fullscreen, notes, reduced-motion,
accessibility, and print behavior; PowerPoint is a compatibility export.

## Slide map

1. Cover: readable intent to executable evidence (`v1.5.0` / `v1.5.1` edition).
2. Problem: generated code is abundant; confidence is scarce.
3. Thesis: intent is durable, implementation renewable, evidence admissible.
4. Component DAG: authority stays factored under `litai/` and composable.
5. Lifecycle: onboard (`create`/`adopt`/`remove`), `project layout`, resolve,
   generate, build, verify, receipt, release.
6. Evolution I: foundations through 1.0.
7. Evolution II: 1.1 through `v1.5.0` (`litai/` containment, onboarding, native-child,
   authored-qualify, Rust/Cargo + sealed TypeScript SDK, workers/tasks, Tier 3
   Linux/macOS/Windows), `1.5.1` (Python 3.11–3.15 wheels, 3-way `litai update`
   merge, 14-lab curriculum), and `1.6.0` development.
8. Evidence chain and exact identities (`litai/`, native-child, authored-qualify,
   workers, SBOM).
9. Failure custody, bounded 3-attempt repair, quarantined oracles, and explicit
   ownership.
10. HTML observability surface, hierarchical receipt trees, worker telemetry, and
    task queues — and their deliberate non-IDE boundary.
11. Fourteen labs as a progressive curriculum: Track I (`00`–`05`) media composition
    and Track II (`06`–`13`) full `1.5.0`/`1.5.1` feature mastery.
12. Component cathedral: artistic composition across media, with the explicit reminder
    that yes, it has a pipe organ and no, finance did not ask for it.
13. Honest release posture (`v1.5.0` published 28/28 Linux/macOS/Windows green,
    `1.5.1` patch refresh, `1.6.0` development on `main`, and open boundaries).
14. Close: readable systems can be rigorous, renewable, and fun; start with the 14
    visual labs (`00`–`13`), and yes, the grumpy counter still has opinions.
