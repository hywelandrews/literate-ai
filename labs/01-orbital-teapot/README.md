# Lab 01: Orbital Teapot (Teapot Pending)

Deterministic gravity circles an aggressively absent household object.

Open [the offline preview](index.html), or build and run the real Component
through Literate AI:

```sh
cd project
litai doctor
litai build --update-receipt
litai run litai/components/frontend-application/orbital-teapot -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. A fresh build may invoke
your configured coding assistant. [Project instructions](project/README.md) cover
exact accepted-source reuse, explicit retained-source admission and host Flavor
selection.

Read [the complete specification](project/litai/components/frontend-application/orbital-teapot/component.md),
[the integrator dependency](project/litai/components/data/orbital-integrator/component.md),
and [the actual lock](project/litai/components/frontend-application/orbital-teapot/component.lock.json).
The graph resolves 2 locked Components (`orbital-teapot` -> `orbital-integrator`
over 2 `generation`/`build` dependency edges), 3 selected Flavors (`javascript`,
`macos`, `make`), 3 pinned skills, and the `dev` workflow and routing policy.

Try one behavior change in either specification, relock and inspect the plan before
rebuilding. Compare the resulting page, tests and independent browser evidence.
The initial authored source is retained input; it does not claim a model generation
that did not occur.
