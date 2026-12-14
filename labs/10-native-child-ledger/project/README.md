# Native-Child Transaction Ledger — canonical lab project

Run atomic litai project native-child membership transactions (plan-add, plan-revise, apply, status, recover) with wide custody verification.

This project uses Literate AI 1.5.1 with ADR 0071 `litai/` derived-project containment.
Install the 1.5.1 wheel and run `litai project lifecycle rebind-standard` to pin your installed distribution.

## Commands

```sh
litai project native-child status .
litai project native-child plan-add --help
litai project native-child plan-revise --help
litai project native-child recover --help
```

## Authority

- Manifest: [litai/literate.project.json](litai/literate.project.json)
- Default Component: [litai/components/frontend-application/native-child-ledger/component.md](litai/components/frontend-application/native-child-ledger/component.md)
- Lock: [litai/components/frontend-application/native-child-ledger/component.lock.json](litai/components/frontend-application/native-child-ledger/component.lock.json)
