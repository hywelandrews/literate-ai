# Lab 10: Native-Child Transaction Ledger

Explore atomic `litai project native-child` (`plan-add`, `plan-revise`, `apply`, `status`,
`recover`) scaffolding and transaction recovery ledgers under ADRs 0062 and 0066.

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai project native-child status .
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/native-child-ledger/component.md),
[the transaction journal](project/litai/components/data/child-transaction-journal/component.md),
[the custody verifier](project/litai/components/data/custody-identity-verifier/component.md),
and [the actual lock](project/litai/components/frontend-application/native-child-ledger/component.lock.json).
