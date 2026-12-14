# Child Transaction Journal Interface

Expose the atomic journaled membership state machine for `unprompted/native-child-ledger`:

- Verbs: `plan-add`, `plan-revise`, `apply`, `status`, `recover` (`litai project native-child`).
- Atomic journaled publication: writes durable transaction journal before mutating catalog membership; crashes mid-apply recover deterministically via `recover`.
- Consumes `unprompted.custody-identity-verifier` for wide custody and retained-parent refusal checks.
