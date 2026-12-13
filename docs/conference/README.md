# Literate AI 1.3.1 conference archive

This is the historical event kit prepared for the 1.3.1 release and AI Unprompted
session. For the latest published `v1.5.0` release and `1.6.0` development status,
start at the repository's root `README.md` and
[getting-started guide](../user/getting-started.md).

Readable specifications are the starting point. Reviewable plans, selected targets,
independent acceptance and retained evidence make the work accountable.
These materials cover the core concepts, the lessons from the first releases, and
the current framework without treating unfinished release work as shipped.

## Slides and downloads

- **[Open the conference slides](../presentations/literate-ai-evolution-conference/index.html)** in your browser. Arrow keys navigate, **N** opens speaker notes, and your browser's Print command creates a handout.
- **[Download the offline conference kit](https://jordanhubbard.github.io/literate-ai/downloads/literate-ai-conference-kit.zip)** with the standalone slides, PowerPoint export, onboarding film, captions and six interactive labs. Unzip it and read `START-HERE.txt`.
- [Download the editable PowerPoint](../presentations/literate-ai-evolution-conference/literate-ai-evolution-conference.pptx).
- [Presenter guide and two-hour running order](presenter-guide.md).
- [Slide sources and factual ledger](../presentations/literate-ai-evolution-conference/README.md).

## The ideas behind the framework

1. **[Components and Flavors](../user/concepts.md):** observable intent belongs in readable authority; target choices remain explicit.
2. **[The framework flow](../user/framework-flow.md):** onboarding, locks, plans, generation, build and independent acceptance have distinct jobs.
3. **[Evidence and project receipts](../user/configuration-and-cli.md#project-test-receipts):** a result applies to its recorded inputs, environment and scope.
4. **[The HTML repository explorer](../user/html-repository-explorer.md):** inspect documented metadata, Components, relationships and source navigation.
5. **[Current features and release boundaries](../user/current-features.md):** distinguish the published distribution, the patch program and development work.

## Watch the onboarding film

**Eight Hours to Make Coffee** follows Sam and LitAI through the engineering and the
excuses. The approved 12:04 film uses new recorded dialogue and animation. English
captions are available in the player and as downloads.

<!-- CONFERENCE_VIDEO -->

[Download the MP4](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.mp4) ·
[WebVTT captions](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.vtt) ·
[SRT captions](../../media/courses/eight-hours-to-make-coffee/video/eight-hours-to-make-coffee.srt) ·
[Read the dialogue and annotations](../courses/full-onboarding/NARRATIVE.md)

The eight-hour anecdote is fictional, not a performance benchmark. Project examples
retain their stated native-platform and qualification limits.

## Explore the examples

The [six visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs/README.md) span arithmetic, orbital motion, audio,
3D, music and video. Each opens independently and includes its specification and
exact authored sources. Each includes an independent canonical project resolving
progressively richer Component graphs (1 -> 2 -> 2 -> 3 -> 3 -> 5 locked Components,
3 to 5 selected Flavors, and lock-derived authority graphs). Use `litai build` and
`litai run` from its project directory; internal drawing/audio roles are never
mislabeled as extra Components.

Start with [Grumpy Counter](https://github.com/jordanhubbard/literate-ai/blob/main/labs/00-grumpy-counter/index.html), then explore
[Orbital Teapot](https://github.com/jordanhubbard/literate-ai/blob/main/labs/01-orbital-teapot/index.html),
[Unlicensed Birdsong](https://github.com/jordanhubbard/literate-ai/blob/main/labs/02-unlicensed-birdsong/index.html),
[Impossible Furniture](https://github.com/jordanhubbard/literate-ai/blob/main/labs/03-impossible-furniture/index.html),
[Glitch Opera](https://github.com/jordanhubbard/literate-ai/blob/main/labs/04-glitch-opera/index.html), and
[Component Cathedral](https://github.com/jordanhubbard/literate-ai/blob/main/labs/05-component-cathedral/index.html).

## Try Literate AI after the session

[Installation](../user/installation.md) and [Getting started](../user/getting-started.md)
provide the runnable entry points. Use the [user guide](../user/README.md) for the
task map and the [documentation index](../README.md) for deeper architecture.

**Welcome, Unprompted AI attendees!** Start with the
[from-zero setup guide](attendee-setup.md): machines and tools, your emailed
OpenRouter key, assistant choices, and the first lab.

**Historical 1.3.1 release snapshot:** When this conference kit was published for
[v1.3.1](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.3.1), Linux
and macOS passed their complete native gates while Windows carried a temporary
1.3.1-only resource exception (see the
[verified 1.3.1 publication record](../../verification/1.3.1-release-publication.json)).
**Current release status:** [v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0)
is now the latest published release with full Linux, macOS, and Windows Tier 3
qualification restored (28/28 jobs green), and `main` develops `1.6.0`. Refreshing
the conference kit and slides for `1.5.x` is tracked under `CONF-SITE-151`; see the
[current README](https://github.com/jordanhubbard/literate-ai#readme) for current
downloads and commands.

The six browser previews and their complete project inputs are included in the
offline kit. All six labs resolve progressively composed canonical multi-Component
graphs under [LAB-AUTHORITY-001](../roadmap/active-work.md).

[Source repository and questions](https://github.com/jordanhubbard/literate-ai)

The website is built from repository sources by the [site builder](../../scripts/build_conference_site.mjs)
and the [dedicated publication workflow](../../.github/workflows/conference-pages.yml).
Its deployment runs independently of product CI. The [publication check](../../scripts/verify_conference_site.py)
checks local navigation, required attendee artifacts and offline archive integrity.
The [browser check](../../scripts/verify_conference_browser.mjs) exercises attendee
navigation, search, media metadata and desktop/mobile layout using the existing
documentation browser toolchain.
The [publication record](publication.json) identifies the first verified deployment,
its public asset hashes and the scope of the checks.

