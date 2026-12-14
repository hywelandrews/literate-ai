# Literate AI: from readable intent to executable evidence

This browser-native conference deck is the refreshed **`v1.5.0` / `v1.5.1` edition**
telling the product and engineering story of Literate AI: why readable authority
matters, how `litai/` containment and native-first adoption work, how the evidence
model evolved through published [v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0)
(with full Linux, macOS, and Windows Tier 3 qualification, 28/28 jobs green) and the
`1.5.1` patch refresh (Python 3.11–3.15 wheels, 3-way `litai update` merge, large-repo
layout migration, and the 14-lab Track I + Track II curriculum), and which `1.6.0`
boundaries remain deliberately open. See [current features](../../user/current-features.md)
for the live `v1.5.0` / `1.6.0` posture.

- [Open the standalone HTML5 deck](index.html) — the primary conference artifact
- [PowerPoint compatibility export](literate-ai-evolution-conference.pptx)
- [Deck specification](deck-specification.md)
- [Factual source ledger](source-notes.md)
- [Deterministic HTML5 builder](build_html_deck.py)
- [HTML5 structural verifier](verify_html_deck.py)
- [HTML5 validation record](html-validation.json)
- [PowerPoint builder](build_deck.py) / [renderer](render_deck.py) / [verifier](verify_deck.py) / [validation](validation.json)

The primary deck is one self-contained HTML file. Open it directly in any modern
browser: it makes no network requests and needs no Microsoft or Google ecosystem.
Use arrow keys, Page Up/Down, or Space to navigate; `N` toggles speaker notes, `F`
toggles fullscreen, touch gestures work on mobile, and browser printing produces one
16:9 slide per page. The URL hash preserves the current slide.

Rebuild and structurally verify the HTML5 artifact with Python 3:

```bash
python3 docs/presentations/literate-ai-evolution-conference/build_html_deck.py
python3 docs/presentations/literate-ai-evolution-conference/verify_html_deck.py
```

[verify_html_browser.mjs](verify_html_browser.mjs) is the real-browser acceptance
driver. It accepts explicit Puppeteer and Chrome paths so repository verification
does not silently provision a browser or depend on a workstation-global Node
installation.

The optional editable PowerPoint compatibility export uses the document toolchain:

```bash
_build/doc-toolchain/bin/python \
  docs/presentations/literate-ai-evolution-conference/build_deck.py
```

After rendering all slides (e.g., via `render_deck.py` into
`_build/conference-deck/rendered`) and visually inspecting every rendered slide,
record the structural and visual review:

```bash
_build/doc-toolchain/bin/python \
  docs/presentations/literate-ai-evolution-conference/verify_deck.py \
  --render-dir _build/conference-deck/rendered --visual-review pass
```

The checked-in PNGs are browser renders of three Track I labs and are the only raster
assets; the builder embeds them as data URIs. Explanatory diagrams are native HTML
and CSS. This concrete deck is usable now for the `v1.5.0`/`v1.5.1` conference hub
and offline kit; general-purpose Rich HTML5 presentation authoring, routing, and
publication remain a distinct future roadmap feature.

The visual evidence is retained as the [first lab](assets/00-grumpy-counter.png),
[3D lab](assets/03-impossible-furniture.png), and
[component cathedral](assets/05-component-cathedral.png) renders.
