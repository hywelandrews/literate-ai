# Custody Identity Verifier Interface

Expose wide filesystem custody and retained-parent refusal boundaries for `unprompted/child-transaction-journal`:

- Wide native filesystem identity custody: validates canonical POSIX paths, file modes, symlink bounds, and SHA-256 payload digests before journal commit.
- Retained-parent refusal boundary: refuses child transactions attempting to mutate or overwrite a retained parent authority root (ADRs 0062, 0066).
- Intent comparison: compares complete accepted specification intent on `plan-revise` so silent semantic drift is refused.
