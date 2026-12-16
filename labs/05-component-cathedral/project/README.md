# Component Cathedral — canonical lab project

Welcome aboard, Unprompted AI. This project inherits its local catalog from
Literate AI 1.5.1 (ADR 0071 `litai/` derived-project containment).
All selected authority is included here; no earlier lab or sibling repository is
needed to resolve it. Use the installed 1.5.1 wheel and browser extra from the setup guide, and run `litai project lifecycle rebind-standard` to pin your installed wheel.

## Build and run

From this directory:

```sh
litai doctor
litai status
litai build --update-receipt
litai run litai/components/frontend-application/component-cathedral -- --litai-serve 8877
```

Open `http://127.0.0.1:8877/`; Ctrl+C stops the server. The first build can invoke
your configured assistant. For exact already-admitted source, use
`litai build --from-accepted-source`; it refuses missing/stale membership instead
of generating replacement code. The explicit server arguments are passed to the
lab executable by the harness.

## Inspect and change authority

Read [the Component](litai/components/frontend-application/component-cathedral/component.md),
[its lock](litai/components/frontend-application/component-cathedral/component.lock.json), and
[the project manifest](litai/literate.project.json). The initial selection is JavaScript,
GNU Make and macOS. The local catalog also contains Linux and Windows Flavors.
On another host, replace the OS selector in `default_flavor_selectors` in the
project manifest with `+flavor://literate-ai/os-linux` or
`+flavor://literate-ai/os-windows`, then run:

```sh
litai lock litai/components/frontend-application/component-cathedral
litai plan litai/components/frontend-application/component-cathedral
litai build --update-receipt
```

Review the changed lock and plan. Changing a Flavor changes authority and requires
a new native build and acceptance; the old host receipt does not qualify the new
host. WSL uses the Linux Flavor. Changing a spec similarly requires relocking,
planning, rebuilding and checking the resulting receipt.

## Initial authored source

`retained-input/` contains the explicitly authored initial implementation, current
source SBOM and test declarations. These are **untrusted inputs**, not a fabricated
generator run. To qualify this exact seed on its matching locked host without a
model call, inspect the public plan:

```sh
litai rebuild litai/components/frontend-application/component-cathedral --retained-source retained-input --retained-source-plan
```

Review its identities and execution scope. Substitute its actual
`authorization_identity` below after review:

```sh
litai rebuild litai/components/frontend-application/component-cathedral --retained-source retained-input --authorize-retained-source sha256:REPLACE_WITH_REVIEWED_IDENTITY --allow-host-execution --update-receipt
litai build --from-accepted-source
litai run litai/components/frontend-application/component-cathedral -- --litai-serve 8877
```

This executes generated/authored host code. The acknowledgement is explicit;
writing a source manifest, test declaration or SBOM alone grants no acceptance.
After a spec or Flavor change, the old retained seed metadata is stale. Use the
normal assistant-backed `litai build`, or re-author and review the seed rather
than copying an old receipt. Only the harness writes `litai/verification/current.json`.
The independent browser contract is verifier-owned under `litai/verification/acceptance/`.

This capstone project resolves five locked Components (`unprompted/component-cathedral` ->
`unprompted/particle-swarm`, `unprompted/rose-projection`, `unprompted/choir-score`,
`unprompted/capture-bottle`, eight `generation`/`build` dependency edges) with five selected
Flavors (`javascript`, `python`, `macos`, `make`, `zip`), four pinned skills, the `production`
workflow, and strict no-fallback `staging` routing. No stale single-Component receipt is
carried forward; run `litai build --update-receipt` to qualify the current graph.

<!-- literate-ai:parent-repositories -->
- Parent repository: [github.com/jordanhubbard/literate-ai](<https://github.com/jordanhubbard/literate-ai>)
<!-- /literate-ai:parent-repositories -->
