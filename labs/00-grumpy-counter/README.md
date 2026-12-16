# Lab 00: The Grumpy Counter

A modular arithmetic creature with strong opinions about composite numbers.

Open [the offline preview](index.html), or build and run the real Component
through Literate AI:

```sh
cd project
litai doctor
litai status
litai graph --format text
litai build --update-receipt
litai run litai/components/frontend-application/grumpy-counter -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. A fresh build may invoke
your configured coding assistant. [Project instructions](project/README.md) cover
exact accepted-source reuse, explicit retained-source admission and host Flavor
selection.

Read [the complete specification](project/litai/components/frontend-application/grumpy-counter/component.md)
and [the actual lock](project/litai/components/frontend-application/grumpy-counter/component.lock.json).
The graph resolves 1 locked Component (`unprompted/grumpy-counter`), 3 selected
Flavors (`javascript`, `macos`, `make`), 2 pinned skills, and the `sample-host`
workflow and routing policy. Internal drawing roles are not separate Components.

Try one behavior change in the specification, relock and inspect the plan before
rebuilding. Compare the resulting page, tests and independent browser evidence.
The initial authored source is retained input; it does not claim a model generation
that did not occur.
