# Authored Graph Qualification & Receipts — canonical lab project

Drive litai project qualify plan/apply, bounded 3-attempt repair loops, retained receipt promotion, and hierarchical HTML receipt tree exploration.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai project qualify plan --help
litai project qualify apply --help
litai render html --project . --surface authority-graph --view dag --output /tmp/lab11-receipts.html
litai project validate .
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/authored-qualify-graph/component.md](litai/components/frontend-application/authored-qualify-graph/component.md)
- Lock: [litai/components/frontend-application/authored-qualify-graph/component.lock.json](litai/components/frontend-application/authored-qualify-graph/component.lock.json)
