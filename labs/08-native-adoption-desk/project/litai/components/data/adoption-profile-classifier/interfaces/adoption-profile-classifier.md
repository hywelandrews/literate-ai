# Adoption Profile Classifier Interface

Expose the exact authority split across the three onboarding profiles for `unprompted/native-adoption-desk`:

- `native` (`litai onboard adopt`): installs `native-project-bootstrap@1` under `litai/`, keeps native source/build/tests/CI as authority, reports `locks.state = "not-applicable"` in `litai status`.
- `remove` (`litai onboard remove`): plans or stages clean removal of an unchanged native bootstrap profile without touching native repository files.
- `convert` (`litai onboard adopt --profile convert`): explicit opt-in retained-source relocation (`ADOPT-RELOCATE-001`, `--implementation-directory` / `--wrapper-component`) entering the conversion workflow.
