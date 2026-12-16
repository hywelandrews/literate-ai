# Lab 05: Cathedral of Tiny Disasters

Math, physics, 3D, music and video collaborate without becoming useful enough to attract procurement.

Open [the offline preview](index.html), or build and run the real Component
through Literate AI:

```sh
cd project
litai doctor
litai build --update-receipt
litai run litai/components/frontend-application/component-cathedral -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. A fresh build may invoke
your configured coding assistant. [Project instructions](project/README.md) cover
exact accepted-source reuse, explicit retained-source admission and host Flavor
selection.

Read [the complete specification](project/litai/components/frontend-application/component-cathedral/component.md),
its four `components/data` dependencies (`particle-swarm`, `rose-projection`, Python
`choir-score`, and Python `capture-bottle`), and
[the actual lock](project/litai/components/frontend-application/component-cathedral/component.lock.json).
The graph resolves 5 locked Components over 8 `generation`/`build` dependency edges,
5 selected Flavors (`javascript`, `python`, `macos`, `make`, `zip`), 4 pinned skills,
the `production` workflow, and strict no-fallback `staging` routing.

Try one behavior change in any specification, relock and inspect the plan before
rebuilding. Compare the resulting page, tests and independent browser evidence.
The initial authored source is retained input; it does not claim a model generation
that did not occur.
