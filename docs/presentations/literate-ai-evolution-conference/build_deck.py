#!/usr/bin/env python3
"""Build the Literate AI conference evolution deck with editable native shapes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Inches, Pt

HERE = Path(__file__).resolve().parent
OUT = HERE / "literate-ai-evolution-conference.pptx"
VALIDATION = HERE / "validation.json"
ASSETS = HERE / "assets"
W, H, TOTAL = 13.333, 7.5, 14

C = {
    "ink": "101317", "panel": "23282F", "fog": "EEF1F3", "white": "FFFFFF",
    "orange": "FF6B35", "orange2": "FF9B66", "blue": "72B7D6",
    "green": "76B900", "green2": "7BC6A4", "red": "F47C7C",
    "line": "D8DEE3", "steel": "65707C", "muted": "AAB3BC", "night": "07111F",
}
FONT = "Helvetica Neue"
MONO = "Courier New"


def rgb(name: str) -> RGBColor:
    return RGBColor.from_string(C.get(name, name))


def rect(slide, x, y, w, h, fill, radius=False, line=None):
    kind = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid(); shape.fill.fore_color.rgb = rgb(fill)
    if line:
        shape.line.color.rgb = rgb(line); shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    return shape


def txt(slide, value, x, y, w, h, size=20, color="ink", bold=False,
        align="left", font=FONT, fit=False):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame; tf.clear(); tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[align]
    for idx, line_text in enumerate(value.split("\n")):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.text = line_text
        p.alignment = alignment
        for run in p.runs:
            run.font.name = font; run.font.size = Pt(size); run.font.bold = bold
            run.font.color.rgb = rgb(color)
    if fit:
        tf.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    return box


def line(slide, x1, y1, x2, y2, color="line", width=2):
    item = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    item.line.color.rgb = rgb(color); item.line.width = Pt(width)
    return item


def pill(slide, label, x, y, w, fill="orange", color="ink"):
    sp = rect(slide, x, y, w, .34, fill, True)
    tf = sp.text_frame; tf.clear(); tf.margin_left = tf.margin_right = Inches(.08)
    tf.margin_top = tf.margin_bottom = 0; tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]; p.text = label; p.alignment = PP_ALIGN.CENTER
    for run in p.runs:
        run.font.name = FONT; run.font.size = Pt(10); run.font.bold = True; run.font.color.rgb = rgb(color)


def header(slide, n, title, subtitle="", dark=False, tag="v1.5.0 / 1.5.1"):
    fg = "white" if dark else "ink"; muted = "muted" if dark else "steel"
    pill(slide, "LITERATE-AI", .72, .30, 1.35, "white" if dark else "ink", "ink" if dark else "white")
    pill(slide, tag, 2.18, .30, 1.45, "orange", "ink")
    txt(slide, f"{n:02d}", 12.1, .34, .5, .25, 10, fg, True, "right")
    txt(slide, title, .72, .82, 11.8, .92, 26, fg, True, fit=True)
    if subtitle:
        txt(slide, subtitle, .74, 1.84, 11.5, .42, 12, muted, fit=True)
    rect(slide, .72, 2.42, .92, .055, "orange")


def footer(slide, n, dark=False, source="source-notes.md"):
    col = "muted" if dark else "steel"
    txt(slide, source, .72, 7.18, 4.2, .16, 8, col)
    rect(slide, 10.9, 7.23, 1.7, .025, "panel" if dark else "line")
    rect(slide, 10.9, 7.23, 1.7 * n / TOTAL, .025, "orange")


def add_notes(slide, lines):
    slide.notes_slide.notes_text_frame.text = "\n".join(lines)


def card(slide, x, y, w, h, heading, body, fill="white", accent="orange", dark=False):
    rect(slide, x, y, w, h, fill, True, "line" if not dark else "panel")
    rect(slide, x, y, .08, h, accent, True)
    heading_color = "ink" if fill in {"white", "fog", "orange", "green2"} else ("white" if dark else "ink")
    body_color = "ink" if fill in {"orange", "green2"} else ("muted" if dark else "steel")
    txt(slide, heading, x + .24, y + .20, w - .42, .35, 15, heading_color, True, fit=True)
    txt(slide, body, x + .24, y + .64, w - .42, h - .76, 11, body_color, fit=True)


def image_crop(slide, path, x, y, w, h):
    slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))


def build():
    prs = Presentation(); prs.slide_width = Inches(W); prs.slide_height = Inches(H)
    blank = prs.slide_layouts[6]
    def slide(bg="white"):
        s = prs.slides.add_slide(blank); rect(s, 0, 0, W, H, bg); return s

    # 1
    s = slide("ink")
    rect(s, 8.3, 0, 5.03, 7.5, "night")
    for i, (x, y, color) in enumerate([(8.9,1.1,"orange"),(10.7,.8,"blue"),(11.82,2.0,"green"),(9.5,3.2,"orange2"),(11.2,4.0,"blue"),(9.1,5.4,"green2"),(11.8,5.7,"orange")]):
        rect(s, x, y, 1.0 + (i % 3) * .22, .48, color, True)
        if i: line(s, x-.65, y+.24, x, y+.24, "steel", 2)
    pill(s, "LITERATE-AI", .76, .55, 1.4, "white", "ink")
    pill(s, "v1.5.0 / 1.5.1", 2.28, .55, 1.45, "orange", "ink")
    txt(s, "From readable intent\nto executable evidence", .76, 1.5, 7.1, 1.8, 36, "white", True, fit=True)
    txt(s, "How a specification-led harness grew into a contained component system for native & spec-driven delivery.", .80, 3.65, 6.7, 1.05, 17, "fog", fit=True)
    rect(s, .8, 5.25, 1.1, .07, "orange")
    txt(s, "CONFERENCE EDITION · DECEMBER 2026", .8, 5.52, 6.0, .3, 13, "orange2", True)
    txt(s, "Editable compatibility deck · repository-backed claims", .8, 6.64, 5.4, .25, 10, "muted")
    add_notes(s, ["Open with the distinction between generation and confidence.", "Literate AI v1.5.0 and its 1.5.1 refresh make readable intent durable under litai/ containment, preserve native repositories in place, and require generated implementation to earn acceptance.", "Sources: PROJECT.md; README.md; CHANGELOG.md."])

    # 2
    s = slide("fog"); header(s, 2, "Code generation made code abundant. Confidence stayed scarce.", "The bottleneck moved from typing implementation to proving that an exact candidate deserves trust.")
    labels = [("PROMPT", "plausible intent"), ("SOURCE", "plausible implementation"), ("TESTS", "plausible self-assessment")]
    for i,(a,b) in enumerate(labels):
        x=.8+i*3.25; card(s,x,3.05,2.7,1.65,a,b,"white","red")
        if i<2: txt(s,"→",x+2.78,3.55,.4,.4,28,"steel",True,"center")
    rect(s,10.58,2.82,1.85,2.15,"ink",True)
    txt(s,"?",11.13,3.05,.75,.8,45,"orange",True,"center")
    txt(s,"release\nconfidence",10.8,4.12,1.4,.55,13,"white",True,"center")
    txt(s,"A candidate can be coherent, tested, and still be wrong about the authority it was meant to implement.",.82,5.55,11.5,.55,19,"ink",True,"center",fit=True)
    footer(s,2); add_notes(s,["Do not frame models as the problem. The missing piece is an independently checkable custody and acceptance boundary.","Source: docs/user/models-and-generation.md."])

    # 3
    s = slide("ink"); header(s,3,"Invert the product: intent is durable; implementation is renewable.","Three different things must remain different.",True)
    for x,h,b,c in [(1.0,"INTENT","Readable behavior\nand constraints","orange"),(4.65,"IMPLEMENTATION","Replaceable source\nor retained native tree","panel"),(8.3,"EVIDENCE","Independent checks\nand current receipts","green2")]:
        card(s,x,3.05,3.05,2.0,h,b,c,"orange" if h!="EVIDENCE" else "green",True)
    txt(s,"AUTHORITY",1.7,5.35,1.6,.3,12,"orange2",True,"center")
    txt(s,"CANDIDATE",5.35,5.35,1.6,.3,12,"blue",True,"center")
    txt(s,"ADMISSION",9.0,5.35,1.6,.3,12,"green2",True,"center")
    footer(s,3,True); add_notes(s,["This is the core thesis. Native adoption (litai onboard adopt) preserves existing native source as authority; generation profiles keep specifications as authority. In both cases a model cannot grant itself acceptance.","Source: PROJECT.md; SKILL.md."])

    # 4
    s = slide("white"); header(s,4,"A Component DAG keeps authority factored—and still makes art.","Derived-project catalogs live cleanly under litai/ (ADR 0071) without flattening ownership.")
    nodes=[(6.2,2.8,"Component","orange"),(2.0,4.0,"math","blue"),(4.5,4.4,"physics","green2"),(7.0,4.25,"3D","orange2"),(9.5,3.8,"music","blue"),(10.8,5.25,"video","green")]
    root=nodes[0]
    for x,y,l,c in nodes[1:]: line(s,root[0]+.6,root[1]+.34,x+.55,y+.28,"steel",2)
    for x,y,l,c in nodes:
        rect(s,x,y,1.35,.58,c,True); txt(s,l,x+.08,y+.16,1.19,.22,12,"ink",True,"center",fit=True)
    txt(s,"Each node owns a readable boundary under litai/.\nEdges express composition, not copy-and-paste.",.9,5.75,8.2,.75,17,"ink",True,fit=True)
    footer(s,4); add_notes(s,["The DAG is both a technical boundary and a creative palette. Under ADR 0071 litai/ containment, derived-project metadata stays out of application roots while root agent entrypoints route straight to litai/SKILL.md.","Sources: docs/architecture/repository-inheritance.md; labs/05-component-cathedral."])

    # 5
    s=slide("fog"); header(s,5,"The lifecycle is a chain of custody, not a single generate button.","Onboard with create/adopt/remove; migrate via litai project layout. Every transition can refuse.")
    stages=[("ONBOARD","create · adopt · remove"),("RESOLVE","litai/ DAG + lock"),("GENERATE","bounded context"),("BUILD","native tools"),("VERIFY","independent oracle"),("RECEIPT","admitted release")]
    for i,(a,b) in enumerate(stages):
        x=.55+i*2.1; fill="orange" if i==0 else ("green2" if i>=4 else "white")
        rect(s,x,3.15,1.75,1.25,fill,True,"line"); txt(s,a,x+.12,3.40,1.51,.25,12,"ink",True,"center"); txt(s,b,x+.08,3.80,1.59,.30,9.5,"steel" if fill=="white" else "ink",False,"center",fit=True)
        if i<5: txt(s,"→",x+1.78,3.53,.3,.3,19,"steel",True,"center")
    txt(s,"Migrate legacy trees with litai project layout. Every changed input changes what must be proved.",1.0,5.25,11.3,.55,17,"ink",True,"center",fit=True)
    footer(s,5); add_notes(s,["The front door is litai doctor, then litai onboard create for new projects or litai onboard adopt (native in-place under litai/) and litai onboard remove for existing repos. Legacy root-placed projects migrate atomically with litai project layout plan/apply/recover.","Sources: docs/user/framework-flow.md; docs/user/project-layout.md."])

    # 6
    s=slide("white"); header(s,6,"Evolution I · make readable authority executable.","The 0.x line built the grammar, the lifecycle, and the operator front door.")
    eras=[("0.1–0.4","Components\n+ readable specs"),("0.5–0.8","locks, receipts\n+ release protocol"),("0.9","evidence-gated\nframework"),("0.10","create + adopt\noperator journey"),("1.0","stable product\nboundary")]
    line(s,1.0,4.0,12.1,4.0,"line",4)
    for i,(v,b) in enumerate(eras):
        x=1.0+i*2.7; rect(s,x,3.72,.34,.34,"orange" if i<4 else "green",True); txt(s,v,x-.35,2.9,1.1,.3,15,"ink",True,"center"); txt(s,b,x-.66,4.35,1.7,.7,11,"steel",False,"center",fit=True)
    footer(s,6); add_notes(s,["This is a capability narrative, not a claim that every present feature existed at each tag.","Sources: repository tags, CHANGELOG.md, historical roadmap records."])

    # 7
    s=slide("ink"); header(s,7,"Evolution II · make evidence compose at production scale.","The 1.x line ships v1.5.0 across Linux, macOS, and Windows, plus the 1.5.1 refresh and 1.6.0 dev.",True)
    eras=[
        ("1.1–1.2","multi-language +\ndocument pairs","blue"),
        ("1.3–1.3.1","action DAG, HTML\nexplorer + patch","orange2"),
        ("1.5.0","litai/, onboard,\nnative-child, qualify,\nRust/TS SDK","green2"),
        ("1.5.1","Py 3.11–3.15, 3-way\nupdate merge,\n14-lab refresh","orange"),
        ("1.6 dev","scale limits,\nWin ARM64,\nperf telemetry","green"),
    ]
    for i,(v,b,c) in enumerate(eras):
        x=.75+i*2.48; rect(s,x,2.95,2.05,2.35,"panel",True,"steel"); rect(s,x,2.95,2.05,.12,c); txt(s,v,x+.16,3.25,1.73,.35,18,"white",True); txt(s,b,x+.16,3.82,1.73,1.25,11,"muted",False,fit=True)
    txt(s,"Published: v1.5.0 (Linux · macOS · Windows 28/28 green)",.75,5.82,6.8,.3,11,"green2",True); txt(s,"Patch: 1.5.1",8.15,5.82,2.0,.3,11,"orange",True,"center"); txt(s,"Dev: 1.6.0",10.65,5.82,2.0,.3,11,"blue",True,"center")
    footer(s,7,True); add_notes(s,["Be explicit: v1.5.0 is the latest published release with full Linux, macOS, and Windows Tier 3 qualification (28/28 jobs green), consolidating 1.4/1.5 containment, onboarding, native-child journals, authored-qualify, Rust/Cargo + sealed TypeScript SDKs, and workers/tasks. 1.5.1 adds Python 3.11-3.15 wheels (PyYAML 6.0.4), 3-way litai update merge, large-repo layout migration, and the 14-lab refresh. main develops 1.6.0.","Sources: tags; CHANGELOG.md; src/literate_ai/version.py; docs/roadmap/release-goals.json."])

    # 8
    s=slide("fog"); header(s,8,"Exact identities turn explanation into an executable contract.","The recipe is inspectable before model egress and re-checkable after native execution.")
    left=["litai/ Component revision","Flavors (Cargo · TS SDK · Py · JS)","pinned skills + native-child","workflow + workers + tasks","repository sources + SBOM"]
    for i,v in enumerate(left):
        y=2.82+i*.66; rect(s,.8,y,3.1,.46,"white",True,"line"); txt(s,v,.96,y+.12,2.80,.22,10.5,"ink",True,fit=True)
        line(s,3.92,y+.23,5.20,3.98,"steel",1.4)
    rect(s,5.20,3.25,2.30,1.5,"ink",True); txt(s,"EXACT\nRECIPE",5.50,3.62,1.7,.7,20,"white",True,"center")
    line(s,7.5,3.98,8.35,3.98,"orange",3)
    rect(s,8.35,2.95,3.8,2.05,"green2",True); txt(s,"candidate + evidence",8.75,3.35,3.0,.35,18,"ink",True,"center"); txt(s,"source · build · tests\nauthored-qualify · receipt",8.75,4.02,3.0,.60,12,"ink",False,"center")
    footer(s,8); add_notes(s,["The receipt is compact because it binds larger retained evidence by exact identity. In v1.5.0/1.5.1 this covers Rust/Cargo shared-siblings v3, sealed TypeScript npm SDK packages (ADR 0073), atomic native-child journals (ADRs 0062/0066), and authored graph qualification (ADR 0072).","Sources: docs/architecture/design-traceability.md; docs/user/framework-flow.md."])

    # 9
    s=slide("white"); header(s,9,"Failure is evidence, too—if ownership stays explicit.","Bounded repair loops, quarantined private oracles, and journals keep side effects explicit.")
    card(s,.8,3.0,3.55,2.25,"MODEL OUTPUT","Useful proposal\nNo acceptance authority","fog","blue")
    card(s,4.88,3.0,3.55,2.25,"BOUNDED FAILURE","3-attempt qualify repair\nQuarantined private oracles","fog","red")
    card(s,8.96,3.0,3.55,2.25,"TRUSTED RESOLUTION","Owned terminal evidence\nNative-child & task reclaim","fog","green")
    txt(s,"Retry policy must follow side effects—not optimism.",1.1,5.85,11.1,.45,20,"ink",True,"center")
    footer(s,9); add_notes(s,["The action DAG distinguishes immutable production from mutable package/signing actions. litai project qualify bounds repair to 3 typed attempts with quarantined private oracles; litai project native-child uses crash-safe journals; litai task queue uses read-back claims and 72-hour reclaim recovery.","Sources: CHANGELOG.md; ADRs 0044, 0062, 0066, 0069, 0072, 0083, 0087."])

    # 10
    s=slide("ink"); header(s,10,"Observability became a product surface, not a debug afterthought.","HTML authority graphs, hierarchical receipt trees, live worker telemetry, and task queues.",True)
    rect(s,.75,2.78,7.3,3.5,"panel",True,"steel")
    for i,(label,color) in enumerate([("litai/ graph","orange"),("receipts","blue"),("workers","green2"),("task queue","orange2")]):
        x=1.15+i*1.62; rect(s,x,3.24,1.3,.5,color,True); txt(s,label,x+.06,3.39,1.18,.18,10,"ink",True,"center",fit=True)
    for i in range(6):
        x=1.25+(i%3)*2.1; y=4.35+(i//3)*.82; rect(s,x,y,1.5,.42,"night",True,"steel"); line(s,x+1.5,y+.21,7.2,4.95,"steel",1)
    card(s,8.55,2.78,3.85,1.50,"IT IS","Provenance-bound HTML explorer,\nhierarchical receipt trees, live\nworker telemetry & litai status","panel","green2",True)
    card(s,8.55,4.55,3.85,1.35,"IT IS NOT","A general IDE, symbol index,\nor persistent daemon hiding custody","panel","red",True)
    footer(s,10,True); add_notes(s,["The boundary matters: calling it an IDE or daemon would overstate the implementation. v1.5.0 added hierarchical HTML receipt tree exploration (ADR 0060), read-only live worker telemetry (ADR 0059), and roadmap-backed litai task queue (ADR 0083).","Sources: docs/user/html-repository-explorer.md; docs/user/current-features.md."])

    # 11
    s=slide("fog"); header(s,11,"Fourteen labs teach composition and every 1.5.x capability.","Track I (00–05) progressive media · Track II (06–13) 1.5.0 & 1.5.1 feature mastery — all under litai/.")
    image_crop(s,ASSETS/"00-grumpy-counter.png",.72,2.78,3.7,2.22)
    image_crop(s,ASSETS/"03-impossible-furniture.png",4.82,2.78,3.7,2.22)
    image_crop(s,ASSETS/"05-component-cathedral.png",8.92,2.78,3.7,2.22)
    for x,a,b in [(.72,"00","grumpy math + SBOM"),(4.82,"03","impossible 3D (JS+Py)"),(8.92,"05","5-Component cathedral")]:
        pill(s,a,x,5.16,.52,"orange","ink"); txt(s,b,x+.62,5.21,3.0,.24,11.5,"ink",True)
    txt(s,"Track I (00–05): 1→5 Components (math · physics · audio · 3D · video)\nTrack II (06–13): litai/, layout, adopt, 3-way merge, native-child, qualify, Cargo+TS SDK, workers & tasks",.72,5.78,11.9,.85,13,"ink",True,"center",fit=True)
    footer(s,11); add_notes(s,["All 14 standalone offline labs use ADR 0071 litai/ containment and validate with Literate AI 1.5.1. Track I (00-05) scales from 1 to 5 locked Components; Track II (06-13) covers 100% of 1.5.0 and 1.5.1 user-facing features including Python 3.11-3.15 wheels, layout migration, native adoption, 3-way update merge, native-child journals, authored-qualify, Rust/Cargo + sealed TypeScript SDKs, and workers/tasks/release trains.","Source: labs/README.md and labs/scripts/verify_labs.py."])

    # 12
    s=slide("ink"); header(s,12,"The cathedral is the argument: rigor can wear better clothes.","Yes, it has a pipe organ. No, finance did not ask for it.",True)
    image_crop(s,ASSETS/"05-component-cathedral.png",.72,2.72,8.25,3.95)
    card(s,9.38,2.72,3.2,1.18,"READABLE","Select any of 5 locked Components under litai/ and inspect authority.","panel","orange",True)
    card(s,9.38,4.08,3.2,1.18,"REPLACEABLE","Change one capability without rewriting the whole artifact.","panel","blue",True)
    card(s,9.38,5.44,3.2,1.18,"PROVABLE","Capture bounded video; keep audio opt-in and SHA-256 verified.","panel","green2",True)
    footer(s,12,True); add_notes(s,["This is intentionally cheeky. Component boundaries can support expressive multimedia work as cleanly as Rust/Cargo and TypeScript SDK delivery.","Source: labs/05-component-cathedral."])

    # 13
    s=slide("white"); header(s,13,"Release posture is part of the feature—not a footnote.","Literate AI distinguishes published evidence, patch refresh, active development, and open qualification.")
    bands=[
        ("PUBLISHED","v1.5.0 — Linux, macOS & Windows Tier 3 green (28/28)","green2"),
        ("PATCH 1.5.1","Py 3.11–3.15 wheels, 3-way merge, layout scale, 14 labs","orange"),
        ("DEVELOPMENT","1.6.0 on main (bounded train & perf telemetry)","blue"),
        ("OPEN","FreeBSD first-class, Win ARM64, scale & command workers","red"),
    ]
    for i,(a,b,c) in enumerate(bands):
        y=2.75+i*.85; rect(s,.9,y,2.0,.56,c,True); txt(s,a,1.08,y+.17,1.64,.22,10.5,"ink",True,"center"); txt(s,b,3.20,y+.14,9.2,.30,15,"ink",True,fit=True)
    txt(s,"An unchecked roadmap item is not a release claim. A catalog entry is not universal native qualification.",1.0,6.35,11.3,.38,16,"ink",True,"center")
    footer(s,13); add_notes(s,["This is the credibility slide. Windows Tier 3 qualification is fully restored in v1.5.0 (28/28 jobs green alongside Linux and macOS). 1.5.1 closes adoption/update ergonomics, Python 3.15 wheel support, and refreshed collateral. FreeBSD, Windows ARM64, retained scale limits, and 1.6.0 performance telemetry remain explicit open development work.","Sources: docs/user/current-features.md; docs/roadmap/release-goals.json; README.md."])

    # 14
    s=slide("ink")
    pill(s,"LITERATE-AI",.76,.55,1.4,"white","ink")
    pill(s,"v1.5.0 / 1.5.1",2.28,.55,1.45,"orange","ink")
    txt(s,"Readable systems can be\nrigorous, renewable—and fun.",.8,1.55,8.1,1.55,34,"white",True,fit=True)
    txt(s,"Keep intent human-readable.\nKeep implementation replaceable.\nMake evidence earn the release.",.82,3.55,6.4,1.35,21,"fog",fit=True)
    rect(s,.82,5.42,1.1,.07,"orange")
    txt(s,"Start with the 14 visual labs (00–13). The grumpy counter still has opinions.",.82,5.72,8.4,.42,15,"orange2",True,fit=True)
    for i,c in enumerate(["orange","blue","green2","orange2","green"]):
        rect(s,9.5+(i%2)*1.35,1.0+(i*1.08),1.2,.45,c,True)
    txt(s,"github.com/jordanhubbard/literate-ai",.82,6.72,5.2,.25,11,"muted",False,font=MONO)
    add_notes(s,["Close on the three imperatives: readable intent, renewable implementation, earned evidence.","Invite attendees to run litai doctor, try litai onboard create or adopt, and explore all 14 offline labs (00-13)."])

    prs.save(OUT)
    digest=hashlib.sha256(OUT.read_bytes()).hexdigest()
    report={"schema":"literate-ai/conference-deck-validation@1","status":"built","slide_count":len(prs.slides),"expected_slide_count":TOTAL,"slide_size_in":[W,H],"speaker_notes_count":sum(bool(sl.notes_slide.notes_text_frame.text.strip()) for sl in prs.slides),"approved_fonts":[FONT,MONO],"sha256":digest,"byte_count":OUT.stat().st_size,"visual_review":"pending render"}
    VALIDATION.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(f"built {OUT} ({len(prs.slides)} slides, {digest})")


if __name__ == "__main__":
    build()
