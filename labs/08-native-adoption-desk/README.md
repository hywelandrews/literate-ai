# Lab 08: Native Adoption & Removal Desk

Compare `litai onboard adopt` (default native-first `native-project-bootstrap@1` with
`locks.state = "not-applicable"`), `litai onboard remove`, and explicit
`litai onboard adopt --profile convert` (ADR 0057 / ADR 0074).

Open [the offline preview](index.html), or inspect the project:

```sh
cd project
litai status
litai project validate .
```

Read [the root specification](project/litai/components/frontend-application/native-adoption-desk/component.md),
[the classifier dependency](project/litai/components/data/adoption-profile-classifier/component.md),
and [the actual lock](project/litai/components/frontend-application/native-adoption-desk/component.lock.json).
