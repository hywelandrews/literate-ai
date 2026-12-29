# ADR 0091: Separate Host Applicability from Application Capability in Flavor Admission

- Status: Proposed
- Date: 2026-12-29
- Decision owners: literate-ai maintainers
- Release target: undecided
- Related: [`RETAINED-PROJECT-001`](../roadmap/active-work.md), ADR 0048, issue "converted project cannot build its generated wrapper Component"
- Governance: [ADR 0006](0006-significant-feature-request-governance.md)

## Context

Flavor slots are admitted by one rule, `adapters/component_lock_planning.py:1971`:

```python
not flavor.definition.applicable_capabilities
or slot.capability_contract in flavor.definition.applicable_capabilities
```

An **empty** `applicable_capabilities` means "this Flavor applies to every capability".
A **non-empty** list is a positive allow-list that must contain the slot's
`capability_contract`.

That rule serves implementation Flavors well. `lang-rust` declares
`applicable_capabilities: ["application.portable-json", "sample.portable-app"]`, which is a
meaningful statement: this Rust Flavor is written for those application shapes.

Applied to **host** Flavors, the same rule stops being meaningful. `platform.os` answers
*"which host is this?"*, not *"which product shapes is this written for?"* — yet every shipped
host Flavor carries a shape allow-list:

| Flavor | Axis | `applicable_capabilities` |
| --- | --- | --- |
| `os-freebsd` | `platform.os` | `["application.portable-json", "sample.portable-app"]` |
| `os-base` | `platform.os` | `["host.toolchain"]` |
| `build-cargo` | `build.system` | `[]` (applies to everything) |

Three consequences follow, all observable today:

1. **Host Flavors cannot serve new Component capabilities.** A Component whose capability is
   not on a host Flavor's list can never select that host, however correct the Flavor is for
   the machine it is running on.
2. **The workaround scales in the wrong direction.** Adding one new capability
   (`legacy.pipeline`, introduced by conversion) to become buildable requires editing
   `os-base`, `os-linux`, `os-macos`, `os-windows`, `os-freebsd`, and any `toolchain-*` that
   may be selected — O(host × shape) edits, silently failing whenever one is missed.
3. **The empty list makes an inapplicable Flavor the silent winner.** `build-cargo` declares
   no constraints, so in a `build.system` slot it is always admissible — including for the
   conversion-generated legacy wrapper Component, which is not a Cargo build target. This is
   not hypothetical: it is the first failure a converted project hits.

The concrete symptom is a converted project that cannot reach `litai build`:

```text
component_lock.flavor_corequisite_missing: Flavor 'build-cargo' requires 'flavor://literate-ai/lang-rust'
```

and, once the wrapper correctly selects its own shim Flavor:

```text
execution.worker_platform_flavor_invalid: the locked lifecycle must select exactly one platform.os Flavor
```

The second line is the decision point: execution requires a host Flavor, and no host Flavor
can be admitted for a Component whose capability is `legacy.pipeline`.

The empty-list rule also has no written authority. It currently means both "no constraint"
and "no applicability declared", which are opposite intents, and the ambiguity is load-bearing
for the behaviour above.

## Decision

Decide how **host** axes (`platform.os`, `toolchain`, `accelerator`, and any future
environment axis) express applicability, given that they are shape-independent. Choose one:

**Option A — explicit wildcard for host Flavors.** Keep `applicable_capabilities` on host
Flavors but add a reservation (for example `"*"`) meaning "applies to every capability", and
stop treating an empty list as permissive for host axes. Host Flavors that are genuinely
universal say so explicitly.

*Trade-off:* smallest diff, keeps one field on every Flavor; introduces a magic value and
requires distinguishing axis families to know which semantics apply.

**Option B — shape-scoped only for implementation Flavors.** Restrict
`applicable_capabilities` to implementation axes (`implementation.*`, `build.system`,
`packaging`). Admit host Flavors by axis plus resolved target alone, and treat any
`applicable_capabilities` declared on a host Flavor as an error rather than a filter.

*Trade-off:* models the distinction correctly and makes the scale problem disappear; requires
a migration pass over shipped host Flavors and a validation change that rejects the field on
host axes (breaking for third-party catalogs that populate it).

**Option C — status quo, fix the data.** Keep the rule and require every Component capability
to be declared in every host Flavor.

*Trade-off:* no code change; rejected on the analysis above — O(host × shape) duplication,
silently wrong defaults, and the empty-list ambiguity remains.

Whichever option is chosen, the ADR should also record the answer to one narrower question:
**should an empty `applicable_capabilities` remain permissive?** Today it silently admits
`build-cargo` into slots it was never written for. The recommendation is that empty means
"no constraints declared for this axis", evaluated only for shape-scoped axes, and that
host-axis admission never consults capability lists at all (i.e. Option B's admission rule
regardless of which storage form is chosen).

## Consequences

**If Option A is chosen:** one release of flavour-catalog edits; host Flavors gain an explicit
wildcard; no admission-code change beyond interpreting the wildcard; third-party Flavors with
empty lists keep working under the existing permissive reading, so the `build-cargo` ambiguity
survives for implementation axes unless separately decided.

**If Option B is chosen:** host Flavors lose shape gating entirely, which removes the
O(host × shape) problem and makes `legacy.pipeline` buildable without touching six catalogs.
Requires a migration for shipped Flavors, validation that rejects the field on host axes, and
a documented compatibility note for external catalogs. Implementation Flavors are unaffected,
so `lang-rust`-style declarations keep their current meaning.

**In both cases:**
- Conversion can then select a host Flavor for the legacy wrapper Component, which is required
  to satisfy execution's "exactly one `platform.os` Flavor" rule. The generated wrapper must
  also declare a `platform.os` slot (`adapters/harness_inventory.py:2333` currently emits only
  `build.system`); that is a separate, mechanical change and should land with this decision.
- `RETAINED-PROJECT-001` remains the gate for actually executing retained source. This ADR
  removes the Flavor-resolution defects that sit *in front of* that gate; it does not
  substitute for it.
- No wire-contract change is implied unless the wildcard or the axis family becomes part of
  the serialized `flavor-markdown` schema. If it does, the schema change needs the usual
  versioned migration and compatibility evidence.
