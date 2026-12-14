# ADR 0089: Longitudinal SDLC Performance Telemetry and Scope-Normalized Attribution

- Status: Accepted
- Date: 2026-12-13
- Accepted: 2026-12-13 (explicit directing-user acceptance by Jordan Hubbard for 1.6.0)
- Decision owners: directing user (Jordan Hubbard) and literate-ai maintainers
- Release target: 1.6.0
- Roadmap: [PERF-TELEMETRY-001](../roadmap/active-work.md#perf-telemetry-001-longitudinal-sdlc-performance-telemetry-and-scope-normalized-attribution) in `docs/roadmap/active-work.md`
- Governance: [ADR 0006](0006-significant-feature-request-governance.md)

## Context

Long-lived Literate AI projects accumulate months and years of builds, validations,
qualifications, and releases. Over a project's lifetime, two distinct forces push SDLC
wall time upward:

1. **Legitimate project-scope growth:** more lines of code across more languages,
   more Components and authority documents, larger action DAGs, additional Flavors
   and target platform matrix cells, and expanding test suites.
2. **True performance regressions:** added Literate AI control-plane overhead
   (startup, discovery, validation, input-custody walks, lock/plan resolution,
   receipt/HTML rendering), slower application or toolchain execution (compilers,
   linkers, test runners, model/coding-CLI invocations), or degraded infrastructure
   and transport (worker queueing/leases, SSH/command staging, shared-cache network
   latency, hosted CI setup).

Today the framework already has strong point-in-time diagnostic primitives, but they
do not compose into a durable, scope-normalized longitudinal history:

- `src/literate_ai/perf.py` (`PerformanceRecorder`, `PerformanceSpan`,
  `urn:literate-ai:schema:v1:performance-span`) writes per-run JSONL spans under
  `<LITAI_STATE_DIR>/performance/<sha256(OBJ_DIR)>`, keying history to the resolved
  object-directory path rather than canonical `project_id`. Rotating worktrees or
  relocating `OBJ_DIR` fragments the series, and raw spans carry no project-scope
  vector or mutually exclusive attribution bucket.
- `src/literate_ai/evidence_ledger.py` (`literate-ai/evidence-ledger@1`) and
  `src/literate_ai/evidence_timing.py` (`summarize_timing`, `summarize_module_timing`,
  `compare_timing_summaries`) provide fail-soft interval recording, exact interval
  unions, explicit critical-path accounting, and fail-closed defect refusal, but
  live under disposable `OBJ_DIR/evidence/` and compare raw elapsed time without
  normalizing for scope growth or persisting across releases.
- `src/literate_ai/adapters/production_action_dag.py` (`ActionNodeReceiptBoundary`)
  records per-node `cache_source`, `started_at_ns`, and `finished_at_ns`, while
  [ADR 0059](0059-authenticated-read-only-worker-telemetry.md) (`worker_telemetry`)
  provides bounded authenticated worker observations with honest measurement scopes;
  neither is folded into a longitudinal run record.
- `src/literate_ai/adapters/html_surfaces.py` and `html_emitter.py` expose the
  `performance-history` surface (`urn:literate-ai:schema:v2:html-performance-history`),
  which currently lists bounded raw spans from the current `OBJ_DIR` with plain text
  bars rather than a scope-normalized longitudinal scorecard.

Without durable project-keyed history, scope normalization, and mutually exclusive
attribution, operators cannot reliably answer three recurring engineering questions
between builds or across releases:

1. *Did our SDLC actually get slower per unit of work, or did the codebase simply grow?*
2. *If normalized performance regressed, is the regression inside Literate AI's
   control plane, the project's native application/toolchain execution, or worker/CI
   infrastructure?*
3. *Which exact stages and releases introduced the regression, and are the two runs
   even comparable (same operation class, platform cell, and cache warmth regime)?*

## Decision

Introduce longitudinal SDLC performance telemetry for `1.6.0` by extending the
existing diagnostic primitives rather than creating a parallel telemetry stack.
All telemetry remains strictly diagnostic and fail-soft: it never modifies build
outputs, content identities, or release-admission verdicts.

### 1. Reuse and extend existing framework primitives

Do not introduce a second span collector, parallel ledger daemon, or separate HTML
rendering pipeline. Build directly on current owners:

| Existing owner | Longitudinal telemetry role |
| --- | --- |
| `src/literate_ai/perf.py` (`PerformanceRecorder`) | Carry optional attribution bucket and cache/phase metadata on spans; feed run-close aggregation into the project-keyed local ledger while preserving legacy span reads. |
| `src/literate_ai/evidence_ledger.py` & `evidence_timing.py` | Supply fail-soft run intervals, union wall-time accounting (avoiding parallel double-counting), explicit `depends_on` critical paths, gap measurement, and fail-closed defect checks (`issues`). |
| `src/literate_ai/adapters/production_action_dag.py` | Project read-only timing and `cache_source` summaries from completed DAG executions without mutating `ActionNodeReceiptBoundary` fields or digests. |
| ADR 0059 `worker_telemetry` (`contracts/worker_telemetry*.py`, `adapters/worker_telemetry_transport.py`) | Supply optional, honestly scoped worker CPU/memory/disk/network observations for remote actions; absent or unsupported counters remain `null` with typed reason rather than fabricated zeros. |
| `src/literate_ai/adapters/html_surfaces.py` & `html_emitter.py` | Extend `performance-history` (or add a versioned longitudinal scorecard view on the same `litai render html` pipeline) with self-contained inline-SVG trend and attribution visuals under existing provenance and closed-vocabulary HTML inspection. |

### 2. Two-tier durable storage architecture

Separate high-frequency local build history from portable release baselines so
longitudinal history survives `OBJ_DIR` cleanup and worktree churn without polluting
working trees or leaking host-private data:

1. **Tier 1 — Append-only local operator-state ledger:**
   - Stored at `<LITAI_STATE_DIR>/projects/<project_id>/perf-ledger.ndjson`,
     resolved through `UserPaths` in `src/literate_ai/adapters/user_paths.py` using
     the existing `_project_directory(project_id)` safe-path enforcement.
   - Keyed by canonical `project_id` (not `OBJ_DIR` path hash), so history remains
     continuous across `make clean`, `make really-clean`, temporary `OBJ_DIR`
     overrides, and `git worktree` creation/removal.
   - Preserves `perf.py`'s filesystem custody guarantees: rejects symlink/reparse
     ancestors or leaf redirection, refuses any state path overlapping the project
     root or `OBJ_DIR`, opens with `O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW |
     O_NONBLOCK` at mode `0o600`, verifies regular-file inode identity and
     `st_nlink == 1`, and fails soft on read-only/unavailable state without failing
     the observed command.
   - Bounded growth: enforces a per-record byte ceiling and deterministic optional
     rotation/archival boundary under `<LITAI_STATE_DIR>/projects/<project_id>/`
     while keeping reads bounded and resilient to truncated/corrupt trailing lines.

2. **Tier 2 — Sanitized portable per-release snapshots:**
   - Explicit operator/release artifact (`sdlc-release-performance-snapshot@1`)
     summarizing a release cut (or milestone baseline) from verified Tier 1 records
     and/or CI-exported records so teams can compare `v1.5.0` vs. `v1.6.0` vs.
     `v2.0.0` across machines and contributors.
   - **Zero-leakage sanitization contract:** Tier 2 snapshots (and schema validation
     on write/read) strictly forbid hostnames, IP addresses, usernames, absolute
     filesystem paths, environment variables, credentials/secret-shaped tokens,
     raw argv strings, and raw stdout/stderr excerpts. Only canonical `project_id`,
     release/revision identifiers, closed-vocabulary platform tuples (e.g.,
     `linux/x86_64`, `darwin/arm64`, `windows/x86_64`), scope counts, and
     aggregated timings/ratios are admitted.

### 3. Versioned v2 schema catalog contracts

Add `schemas/v2/sdlc-performance-ledger.schema.json` (registered in
`schemas/v2/index.json` and `schemas/v2/compatibility.json`) defining four
strict `additionalProperties: false` contracts:

1. **`literate-ai/project-scope-snapshot@1`** (`project-scope-snapshot@1`):
   - Captures the deterministic scope vector of the project at the observed run:
     - `loc_by_language`: sorted mapping of normalized language ID to `{files, lines}`
       plus `total_source_files` and `total_loc` (computed over project authority and
       tracked source roots, excluding ignored `OBJ_DIR`/`BUILD_DIR` outputs).
     - `component_count`, `authority_doc_count`, `authority_doc_bytes`.
     - `action_dag_nodes`, `action_dag_edges` (nullable when the operation does not
       materialize a DAG, e.g., `litai project validate`).
     - `selected_flavors` (sorted canonical Flavor IDs) and `flavor_count`.
     - `target_platform_matrix` (sorted canonical `os/arch` cell identifiers) and
       `target_matrix_cells`.
     - `test_modules_declared`, `test_modules_executed`, `test_cases_executed`
       (nullable when the operation does not execute tests).
     - `cache_regime`: closed vocabulary (`cold`, `warm`, `mixed`, `unknown`) plus
       `cache_hits`, `cache_misses`, and `cache_hit_ratio` (where observable).
     - `scope_digest`: canonical SHA-256 of the scope vector for rapid change detection.

2. **`literate-ai/sdlc-performance-record@1`** (`sdlc-performance-record@1`):
   - One append-only NDJSON line in `perf-ledger.ndjson`:
     - Identity & context: `project_id`, `run_id`, `recorded_at` (UTC ISO-8601),
       `litai_version`, `git_commit` (optional 40-hex SHA), `git_dirty` (bool),
       `release_version` (optional), `operation_class` (closed vocabulary:
       `validate`, `verify`, `lock`, `plan`, `generate`, `build`, `test`,
       `rebuild`, `release-check`, `custom`), `platform_cell` (`os/arch`),
       `execution_topology` (`local`, `remote-worker`, `ci-hosted`, `mixed`),
       `terminal_state` (`passed`, `failed`, `cancelled`, `incomplete`).
     - Embedded `scope`: `project-scope-snapshot@1`.
     - Timing & attribution: `elapsed_ms`, `critical_path_ms` (nullable),
       `runner_envelope_ms` (nullable), `attribution_ms` (mutually exclusive
       breakdown across the four buckets below), `unattributed_ratio`,
       `coverage_warning` (bool, true whenever `unattributed_ratio > 0.10`),
       `timing_issues` (list of typed defect codes inherited from `evidence_timing.py`),
       and bounded `stages[]` breakdown (stage ID, attribution bucket, `wall_ms`,
       `envelope_ms`, `count`, `cache_hits`, `cache_misses`).
     - Optional `worker_summary`: bounded sanitized rollup of ADR 0059 worker
       telemetry observations with explicit `scope` and `status` fields.

3. **`literate-ai/sdlc-release-performance-snapshot@1`** (`sdlc-release-performance-snapshot@1`):
   - Portable release-level summary built from a declared set of comparable
     `sdlc-performance-record@1` runs grouped by `(operation_class, platform_cell,
     cache_regime)`:
     - `project_id`, `release_version`, `git_commit`, `litai_version`,
       `generated_at`, `sample_count`, embedded `scope` (`project-scope-snapshot@1`),
       per-cell aggregate statistics (`median_ms`, `p90_ms`, `min_ms`, `max_ms`)
       for total elapsed time, each attribution bucket, and top stages, plus
       precomputed scope-normalized unit metrics (`ms_per_kloc`,
       `ms_per_component`, `ms_per_dag_node`, `ms_per_test_case`,
       `ms_per_matrix_cell`, nullable when denominator is 0/absent).
     - Explicit `sanitization_verified: true` invariant enforced structurally by
       schema patterns and runtime path/host/secret rejection.

4. **`literate-ai/sdlc-performance-diff@1`** (`sdlc-performance-diff@1`):
   - Deterministic output of comparing baseline vs. candidate (run-to-run,
     branch-to-branch, or release-to-release):
     - `comparable` (bool) and `refusal_reasons` (non-empty list of typed codes
       whenever `comparable` is `false`).
     - `raw_deltas` (elapsed and per-bucket absolute & percentage deltas).
     - `scope_deltas` (LOC, Components, DAG nodes, Flavors, matrix cells, tests,
       and composite scope-scaling factor).
     - `normalized_deltas` (per-unit deltas and residual unexplained delta after
       subtracting scope-proportional scaling).
     - `verdict`: closed vocabulary (`improved`, `stable`, `scope_proportional`,
       `regressed_litai_control_plane`, `regressed_application_execution`,
       `regressed_infrastructure_transport`, `regressed_mixed`,
       `regressed_unattributed`, `not_comparable`).
     - `top_contributors[]`: ordered stage-level drivers with bucket and delta.
     - `limitations[]`: explicit diagnostic disclaimers.

### 4. Mutually exclusive attribution taxonomy and content-identity isolation

Every timed interval contributing to a run's wall-time accounting belongs to
**exactly one** of four mutually exclusive attribution buckets:

1. **`litai_control_plane`**: Literate AI CLI startup/import, project discovery,
   schema/authority validation, lock/plan/DAG scheduling, retained-input census
   and hashing walks, receipt verification, HTML observability emission, and
   telemetry/ledger serialization.
2. **`application_execution`**: Project-owned and language-toolchain work —
   compilers, linkers, native build systems (Cargo, Bazel, CMake, Mix, npm, pip,
   Zig, Go), project test suites, linters, and coding-CLI/model generation calls.
3. **`infrastructure_transport`**: Worker provisioning and lease handshake,
   SSH/command-addressed dispatch framing, artifact upload/download and remote
   workspace staging, shared HTTP/CAS network transfers, and measured CI runner
   setup/queue spans. Never inferred from unexplained gaps.
4. **`unattributed`**: Residual wall time outside completed attributed spans or
   spans whose producer omitted a valid bucket classification.
   - **Coverage warning rule:** Whenever `unattributed_ms / elapsed_ms > 0.10`
     (`> 10%`), the record sets `coverage_warning: true`, surfaces an explicit
     warning in CLI and HTML outputs, and never guesses which bucket owns the gap
     (preserving `evidence_timing.py`'s no-guessing invariant).

**Strict content-identity and admission isolation:**

- `ActionNodeReceiptBoundary` (`src/literate_ai/adapters/production_action_dag.py`)
  and its `.identity` digest remain **byte-for-byte unchanged**.
- Component locks (`component.lock.json`), source/artifact CAS digests, test
  receipts, qualification manifests, and release-policy admission gates must never
  hash, read, or depend on `perf-ledger.ndjson` or `sdlc-performance-record@1`.
- Telemetry failure (disk full, read-only `LITAI_STATE_DIR`, symlink refusal,
  corrupt prior line) is swallowed with a bounded diagnostic note and never
  changes exit status or execution outputs.
- Telemetry verdicts never waive, weaken, or grant release admission.

### 5. Deterministic comparison engine, CLI surface, and inline-SVG HTML scorecard

1. **Deterministic comparison & attribution engine (`src/literate_ai/perf_analysis.py`):**
   - Pure, side-effect-free analysis over validated `sdlc-performance-record@1`
     and `sdlc-release-performance-snapshot@1` inputs.
   - **Fail-closed comparability gates:** Refuses regression verdicts
     (`comparable: false`) if:
     - `operation_class` differs between baseline and candidate;
     - `platform_cell` or `execution_topology` differs without an explicit
       matching-cell pairing;
     - `cache_regime` differs (e.g., `cold` vs. `warm`) unless the operator
       explicitly passes `--allow-mixed-cache` (in which case the diff still flags
       `mixed_cache_regime` in `limitations`);
     - either input has non-empty `timing_issues`, non-positive `elapsed_ms`,
       `terminal_state != "passed"` (unless `--include-failed` is requested for
       diagnostic triage), or `unattributed_ratio` exceeding the fail-closed
       comparability ceiling (default `0.25`, with advisory warning above `0.10`);
     - scope normalization is requested while required scope denominators are
       missing or invalid.
   - **Scope-normalized attribution:** Computes deterministic per-unit ratios
     (`ms/KLOC`, `ms/component`, `ms/dag_node`, `ms/test_case`, `ms/matrix_cell`)
     and evaluates whether wall-time growth stays within the configured
     scope-proportional tolerance band. When elapsed time grows without matching
     scope growth, attributes the excess residual to the bucket(s) whose own
     normalized delta exceeded the noise floor (`regressed_litai_control_plane`,
     `regressed_application_execution`, `regressed_infrastructure_transport`, or
     `regressed_mixed` / `regressed_unattributed`).

2. **CLI surface (`litai perf`):**
   - `litai perf diff --baseline REF --candidate REF [--operation CLASS] [--platform CELL] [--cache-regime REGIME] [--json]`:
     compare two runs, git revisions, or release snapshots and emit
     `sdlc-performance-diff@1`.
   - `litai perf trend [--operation CLASS] [--platform CELL] [--window N] [--by-release] [--json]`:
     emit ordered build-to-build or release-to-release raw and scope-normalized
     series from Tier 1 ledger and/or Tier 2 release snapshots.
   - `litai perf explain --baseline REF --candidate REF [--json]`:
     produce an actionable operator diagnosis ranking the top stage-level
     contributors within the regressed attribution bucket(s) and naming the exact
     scope factors ruled out.
   - `litai perf snapshot --release VERSION [--output PATH] [--json]`:
     aggregate comparable verified runs into a sanitized
     `sdlc-release-performance-snapshot@1`, failing closed if any sanitization
     invariant fails or no comparable passed runs exist.

3. **Inline-SVG HTML longitudinal scorecard:**
   - Extend the existing `performance-history` surface (or register a versioned
     `longitudinal` view under `adapters/html_surfaces.py` and
     `adapters/html_emitter.py`) rendered via `litai render html`.
   - Render longitudinal wall-time trends, scope-normalized curves, stacked
     four-bucket attribution bars, and release boundary markers using **pure
     self-contained inline SVG** (zero external charting JS/CDN dependencies,
     compatible with offline single-file HTML, deterministic output bytes for
     identical inputs, closed element/attribute inspection, and `litai-provenance`
     staleness checks per [HTML observability](../architecture/html-observability.md)).

### 6. Explicit non-goals and deferred boundaries

- **No persistent daemon or external observability backend:** Literate AI remains
  daemon-free (`SKILL.md`); no Prometheus/OpenTelemetry collector, local HTTP
  dashboard server, or cloud telemetry push is introduced.
- **No release-gate blocking by default:** Longitudinal telemetry is diagnostic
  and advisory in `1.6.0`; hard performance SLA gates remain a future opt-in
  policy decision if teams later choose to enforce them.
- **No kernel/eBPF profiling or gap fabrication:** Attribution relies strictly on
  explicit framework spans, `evidence_timing.py` intervals, DAG receipts, and
  ADR 0059 bounded worker telemetry; unmeasured time stays `unattributed`.
- **No cross-project fleet warehouse:** Storage and analysis are strictly scoped
  per `project_id`; multi-repo portfolio aggregation is deferred beyond `1.6.0`.
- **No sensitive payload capture:** Command arguments, environment variables,
  hostnames, absolute paths, credentials, and raw logs are never stored in
  Tier 1 attribution fields or Tier 2 snapshots.

### 7. Governance and cutover boundary (ADR 0006)

This ADR was explicitly **`Accepted`** on `2026-12-13` by directing user
Jordan Hubbard for `1.6.0` under
[ADR 0006](0006-significant-feature-request-governance.md), authorizing
subsequent `schemas/v2/` and `src/` implementation for `PERF-TELEMETRY-001`.

## Consequences

- **Positive:** Projects gain continuous, worktree-safe, `OBJ_DIR`-independent
  build-to-build and release-to-release performance memory that survives years of
  evolution and cleanly separates healthy codebase growth from Literate AI
  control-plane regressions, native toolchain slowdowns, and infrastructure
  bottlenecks.
- **Positive:** Reusing `PerformanceRecorder`, `evidence_timing.py`,
  `production_action_dag.py`, ADR 0059 `worker_telemetry`, and `html_surfaces.py`
  avoids telemetry sprawl and preserves every existing custody, privacy, and
  offline-HTML invariant.
- **Trade-off / risk:** Computing `project-scope-snapshot@1` (especially LOC by
  language) adds work on each recorded run if implemented naively. Implementation
  must bound scope-census cost (reusing already-indexed project/source file walks
  and caching per immutable git tree/content digest where safe, without relaxing
  custody checks) so telemetry overhead itself remains negligible and is honestly
  accounted inside `litai_control_plane`.
- **Trade-off / risk:** Linear per-unit scope normalization is an approximation
  (some build costs scale super-linearly with DAG depth or link fan-in). Exposing
  raw deltas, multi-axis scope vectors, and explicit `limitations[]` alongside
  normalized verdicts avoids over-claiming precision.
- **Verification obligations after acceptance:** Before closing `PERF-TELEMETRY-001`,
  implementation must pass both positive and negative controls across source and
  non-editable installed-wheel execution:
  1. *Scope-proportional negative control:* growing a fixture project's LOC,
     Components, and tests proportionally with matching wall-time increase classifies
     as `scope_proportional`, not a framework regression.
  2. *Injected `litai_control_plane` regression control:* injecting deterministic
     control-plane delay at constant scope classifies as
     `regressed_litai_control_plane` and ranks the injected stage first in
     `litai perf explain`.
  3. *Injected `infrastructure_transport` regression control:* injecting transport/worker
     delay classifies as `regressed_infrastructure_transport` without blaming
     `litai_control_plane` or `application_execution`.
  4. *Cache-regime comparability control:* comparing `cold` vs. `warm` runs fails
     closed (`comparable: false`) by default and flags `mixed_cache_regime` when
     explicitly overridden.
  5. *Coverage & timing-defect control:* `> 10%` unattributed time triggers
     `coverage_warning: true`; malformed/unfinished timing records fail closed.
  6. *Custody, privacy, and identity isolation controls:* `ActionNodeReceiptBoundary.identity`,
     lock/artifact digests, and release admission are bit-for-bit identical with
     telemetry enabled vs. disabled/read-only; symlinked/overlapping state paths
     refuse safely without failing the command; Tier 2 snapshot sanitization rejects
     injected hostnames, absolute paths, usernames, and secret-shaped tokens.
  7. *Worktree & `OBJ_DIR` survival control:* deleting `OBJ_DIR` and switching
     worktrees preserves continuous `project_id` history in `<LITAI_STATE_DIR>`.
  8. *Installed-wheel & inline-SVG HTML controls:* non-editable installed wheel
     runs `litai perf diff|trend|explain|snapshot` and `litai render html`
     producing deterministic, self-contained inline-SVG HTML passing closed-vocabulary
     and provenance staleness checks with zero external network assets.
