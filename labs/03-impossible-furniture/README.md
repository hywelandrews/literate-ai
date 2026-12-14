# Lab 03: Council of Impossible Furniture

A 3D standards committee where every chair fails upward.

Open [the offline preview](index.html), or build and run the real Component
through Literate AI:

```sh
cd project
litai doctor
litai build --update-receipt
litai run litai/components/frontend-application/impossible-furniture -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. A fresh build may invoke
your configured coding assistant. [Project instructions](project/README.md) cover
exact accepted-source reuse, explicit retained-source admission and host Flavor
selection.

Read [the complete specification](project/litai/components/frontend-application/impossible-furniture/component.md),
[the wireframe projection dependency](project/litai/components/data/wireframe-projection/component.md),
[the Python chair geometry dependency](project/litai/components/data/chair-geometry/component.md),
and [the actual lock](project/litai/components/frontend-application/impossible-furniture/component.lock.json).
The graph resolves a 3-Component transitive chain (`impossible-furniture` ->
`wireframe-projection` -> `chair-geometry`, 4 `generation`/`build` dependency edges),
5 selected Flavors (`javascript`, `python`, `macos`, `make`, `zip`), 4 pinned skills,
and the reviewed `staging` workflow and routing policy.

Try one behavior change in any specification, relock and inspect the plan before
rebuilding. Compare the resulting page, tests and independent browser evidence.
The initial authored source is retained input; it does not claim a model generation
that did not occur.
