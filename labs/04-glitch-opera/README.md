# Lab 04: Glitch Opera for One Nervous Rectangle

A video synthesizer rehearses evidence capture while the rectangle requests a union representative.

Open [the offline preview](index.html), or build and run the real Component
through Literate AI:

```sh
cd project
litai doctor
litai build --update-receipt
litai run litai/components/frontend-application/glitch-opera -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. A fresh build may invoke
your configured coding assistant. [Project instructions](project/README.md) cover
exact accepted-source reuse, explicit retained-source admission and host Flavor
selection.

Read [the complete specification](project/litai/components/frontend-application/glitch-opera/component.md),
[the rehearsal stage dependency](project/litai/components/data/rehearsal-stage/component.md),
[the Python capture envelope dependency](project/litai/components/data/capture-envelope/component.md),
and [the actual lock](project/litai/components/frontend-application/glitch-opera/component.lock.json).
The graph resolves a 3-Component fan-out (`glitch-opera` -> `rehearsal-stage`,
`capture-envelope`, 4 `generation`/`build` dependency edges), 5 selected Flavors
(`javascript`, `python`, `macos`, `make`, `zip`), 4 pinned skills, and the `staging`
workflow and routing policy.

Try one behavior change in any specification, relock and inspect the plan before
rebuilding. Compare the resulting page, tests and independent browser evidence.
The initial authored source is retained input; it does not claim a model generation
that did not occur.
