---
namespace: unprompted
version: 1.0.0
display_name: Council of Impossible Furniture
profiles:
  - application
  - frontend
sample: false
inheritable: false
provides:
  - name: literate-ai.frontend-application
    version: 1.0.0
    interface: null
  - name: application.web-frontend
    version: 1.0.0
    interface: null
requires:
  - requirement_id: wireframe-projection-interface
    capability: unprompted.wireframe-projection
    version_range: ">=1,<2"
    dependency_kind: generation
    optional: false
    constraints: []
  - requirement_id: wireframe-projection
    capability: unprompted.wireframe-projection
    version_range: ">=1,<2"
    dependency_kind: build
    optional: false
    constraints: []
authoring_inputs:
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/frontend-application/SKILL.md
  - kind: specification-to-source-skill
    uri: skills/specification-to-source/portable-specification-planning/SKILL.md
workflow_definition:
  uri: workflows/production/staging/workflow.md
routing_policy:
  uri: routing/production/staging/routing.json
flavor_slots:
  - slot_id: language
    axis: implementation.language-ecosystem
    cardinality: exactly-one
    capability_contract: application.web-frontend
  - slot_id: ui
    axis: implementation.ui-framework
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: packages
    axis: packaging
    cardinality: zero-or-one
    capability_contract: application.web-frontend
  - slot_id: os
    axis: platform.os
    cardinality: exactly-one
    capability_contract: sample.portable-app
  - slot_id: build-system
    axis: build.system
    cardinality: zero-or-one
    capability_contract: sample.portable-app
  - slot_id: toolchain
    axis: toolchain
    cardinality: zero-or-one
    capability_contract: sample.portable-app
entrypoints:
  - name: page
    kind: web-application
    path: page
acceptance_contracts: []
source_dependencies: []
---
# Council of Impossible Furniture

## Canonical authority and interface

This lesson is a self-contained canonical Literate AI project resolving a
three-Component transitive DAG (`unprompted/impossible-furniture` ->
`unprompted/wireframe-projection` -> `unprompted/chair-geometry`) with five
selected Flavors across the graph: JavaScript for the browser and projection nodes,
Python (`lang-python-lab`) for the pure geometry provider, GNU Make, the selected
host OS and `package-zip`. All three nodes pin the reviewed `staging` workflow and
`staging` routing policy.

Use a dark two-column desktop layout with a 280–360 CSS pixel lesson sidebar and
a flexible canvas stage. At widths up to 820 pixels, stack the sidebar and stage
without horizontal page overflow. Show the lab number, title, subtitle, learning
statement, exact readable specification, resolved authority graph and a separate
panel explaining the selected inputs and retained-source boundary. Graph nodes
support pointer, Enter and Space selection with visible focus and descriptions.
The graph distinguishes Components, Flavors and workflow/skill/routing inputs.

Canvas output scales with device pixel ratio without changing its CSS size. The
stage has a descriptive heading, a labeled canvas, controls and a text readout.
The canvas is at least 480 CSS pixels high on desktop and 420 on narrow screens.
Provide full, selectable source inspection with paths and SHA-256 for authored
inputs and all selected authority. Long source text scrolls inside its panel.
No scripts, styles, images, fonts or model calls are fetched by the preview.
Audio begins only after a user gesture. Finished previews work without networking.

The initial implementation is explicitly authored retained input, not a claimed
model-generated implementation. The public Standard rebuild must validate, build,
test, execute and independently accept it before issuing admission or a receipt.
The preview does not embed its own future receipt: read the separately published
project receipt. A byte hash alone is not acceptance. Generation after changing
the specification uses the selected coding assistant and a newly reviewed plan.

## Projection and controls

Draw a ten-vertex, fifteen-edge wireframe chair using the exact authored vertex
and edge tables in the source inspector. The labeled Wobble slider ranges 0–100,
initially 40 and sets w=value/100. At frame t, offset vertex i horizontally by
sin(0.015*t+i)*w*0.3. Rotate around Y by 0.008*t radians, add 5 to depth, and
project using scale 240/depth. Center X in the canvas and place vertical origin
at 58 percent of canvas height. Stroke edges four pixels wide, every third edge
orange and the remainder blue, against a dark background. Advance once per frame.
The readout is “wobble N% · safety rating: theatrical”. No physical safety or
structural engineering capability is implied. Resize reprojects the same state.

## Acceptance

Verify default 40 percent, keyboard endpoints 0 and 100, synchronous input state
and readout after a frame; the geometry continues rotating at zero wobble. Count
ten projected vertices/fifteen drawn edges using an independent canvas observer.
Verify desktop/mobile/offline behavior without WebGL or external libraries.
