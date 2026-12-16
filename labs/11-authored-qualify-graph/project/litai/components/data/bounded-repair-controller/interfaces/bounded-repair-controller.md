# Bounded Repair Controller Interface

Expose the typed bounded repair and authored qualification rules (ADRs 0069, 0070, 0072, 0086, 0087):

- Qualification plan/apply: `litai project qualify plan` (read-only) followed by exact-plan-acknowledged `litai project qualify apply`.
- Bounded repair budget: at most 3 total candidate attempts; private oracle values stay strictly quarantined out of repair feedback; custody drift is immediately terminal.
- Reviewed immutable source assets & retained command renewal: bind exact asset bytes and command renewals before admission.
