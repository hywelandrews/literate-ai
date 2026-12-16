# Contained Catalog & Status Deck — canonical lab project

Inspect ADR 0071 litai/ containment, litai status, tracker manifest paths, and Python 3.11-3.15 wheel portability.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai doctor
litai status
litai project tracker inspect
litai project agent-entrypoints .
litai project validate .
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/contained-catalog/component.md](litai/components/frontend-application/contained-catalog/component.md)
- Lock: [litai/components/frontend-application/contained-catalog/component.lock.json](litai/components/frontend-application/contained-catalog/component.lock.json)

<!-- literate-ai:parent-repositories -->
- Parent repository: [github.com/jordanhubbard/literate-ai](<https://github.com/jordanhubbard/literate-ai>)
<!-- /literate-ai:parent-repositories -->
