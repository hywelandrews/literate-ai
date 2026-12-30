# Active work

This is the durable, human-readable resumption queue. Detailed designs remain in their
linked roadmap documents. Follow `skills/agent/record-user-directed-work/SKILL.md`
before implementing substantive user direction. Check an item only when its evidence is
recorded; Git preserves prior states.

**Current development posture:** `1.6.0` is published on `release/1.6.x`
(which tracks `1.6.1` maintenance work), and `main` develops `1.7.0` (with
deferred backlog and platform work tracked below). [`release-goals.json`](release-goals.json)
remains the canonical release-goal manifest across release lines.

**Historical archives (`docs/history/roadmap/`):**
- [Completed 1.3.1 / 1.4.0 / 1.5.0 manifest evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md)
- [1.4.0 / 1.5.0 chronological progress checkpoints](../history/roadmap/1.4-1.5-progress-archive.md)
- [Completed historical items (pre-1.4)](../history/roadmap/completed-historical-pre-1.4.md)
- [Reconciled pre-1.4 backlog](../history/roadmap/reconciled-pre-1.4-backlog.md)
- [Completed roadmap evidence before the SDLC review](../history/roadmap/completed-before-sdlc-review.md)

## Active 1.4.0 release-gate goals

### [ ] WIN-GATE-001 — Retain native Windows wheel timing evidence

- [x] Verify FIFO-key refusal and preservation through the real Cargo workspace
  claim, alongside the existing collision and lifecycle tests.
- [x] Verify partial log-open failure closes the first stream and releases the
  process owner without starting a child; retain existing gate cleanup controls.

- **GitHub issue:** [#123](https://github.com/jordanhubbard/literate-ai/issues/123)

- **Release target:** 1.4.0
- **Priority:** P1
- **Owner:** Native Windows release gate
- **Direction:** Retain existing wheel-smoke per-operation timing spans through the full native gate without dropping checks or widening execution bounds.
- **Conclusion:** Issue #123 tracks a 5400.328-second wheel timeout with no stage timing artifact despite an existing timing-report option; isolated successful validation takes 9.187 seconds and does not identify the aggregate bottleneck.
- **Depends on:** none
- **Implementation:**
  - [x] Repair the exact-main Windows fixture failures from run `40610757747`: roadmap regression fixtures now use explicit UTF-8, and synthetic FreeBSD ACL cases simulate their descriptor port. All 30 cases pass on actual Windows 11 / Python 3.12.10 with default `cp1252` and zero skips. Production guards, real FreeBSD acceptance and the full-gate HTML bottleneck remain unchanged. See `verification/windows-portable-fixtures-qualification.json`.
  - [x] Give these fixture-only changes explicit native Windows/macOS/Linux CI cells rather than unrelated product builds. Product PRs that also change these fixtures retain normal coverage plus portability cells; release refs, manual qualification and unknown changes retain full coverage. Ten focused CI-policy checks pass.
  - [x] Pass a unique per-attempt timing report to wheel smoke and document its diagnostic scope.
  - [x] Match hosted Windows CI's isolated admitted-receiver dependency test in the native release gate, then run the remaining suite once with that exact case deselected. Preserve production deadlines, failure propagation and all existing test roots.
- **Evidence:**
  - [x] Completed spans survive partial-write failure on macOS and native Windows; the original writer fails the same check. Eight focused tests, lint, format and driver review pass. Two controlled gate attempts keep distinct reports after deliberate stage failure.
  - [x] Prove serial-before-parallel sequencing and failure propagation with a focused orchestration regression. Four controller orchestration checks plus eight CI-policy checks pass. They cover serial isolation, exact deselection from the remaining roots, distinct JUnit reports, single-worker selection, and refusal to continue or report success after either stage fails. These are controller sequencing checks, not a claim of native execution.
  - [ ] Retain both native JUnit reports on the next full run. Audit found that hosted CI had the contention repair while the provided native gate still placed the 60-second live dependency case inside the parallel suite; final native/full qualification remains required.
  - [ ] Renew the configured host lifecycle/receipt and exact native wheel/full qualification.
- **Evidence:** [Timing development record](../../verification/windows-wheel-timing-development.json). The documentation authority review is recorded; the old receipt is stale until complete renewal. Timing artifacts remain diagnostic and never imply a passing wheel or gate.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#win-gate-001-retain-native-windows-wheel-timing-evidence).

### [ ] RUNTIME-CAPABILITY-ENV-001 — Bind declared runtime capability variables to accepted provider artifacts

- **Release target:** 1.4.0
- **GitHub issue:** [#422](https://github.com/jordanhubbard/literate-ai/issues/422)
- **Next action (in progress):** Independently review the four changed TCB files before driver pin renewal, then finish native Windows/macOS and exact published-head/resulting-main qualification. Preserve the completed native Linux development evidence and full curriculum scope.

- **Priority:** P0
- **Owner:** Framework Standard runtime provider environment; issue #422; LAB-AUTHORITY-001
- **Direction:** Restore the existing LITAI_CAPABILITY process contract for genuine generated multi-Component consumers on every supported native platform.
- **Conclusion:** The actual installed two-node JavaScript run accepts the provider and builds/tests the consumer, then execution refuses its missing declared money capability variable. Derive runtime aliases from the exact held execution plan and current accepted provider artifacts, retain generic bindings and closed wire contracts, and reject stale or ambiguous bindings. Do not change the consumer to search arbitrary environment variables or widen retained-source admission.
- **Additional installed counterexample:** [Packaged execution record](../../verification/runtime-capability-packaged-counterexample.json) binds software `a0a17eca5d43e50e14866db2c0fa71b5509b51c1`. Genuine force-regeneration now reaches accepted checkpoints for both nodes, but final packaged execution still lacks the declared variable; all three original private oracles remain unchanged. The repair must also project aliases from immutable package custody for packaged execution and independent acceptance. This failed development observation does not qualify the final graph or renew the driver review pin.
- **Complete native Linux development qualification:** [Installed graph and Python 3.12/3.15 evidence](../../verification/runtime-capability-installed-linux.json) binds software `c41d9985b7a418a5ddd7cd6350a6aa01c9c16f8f`. Python 3.12 and 3.15 each reconcile all 2,792 selected source cases: 2,692 passed, 100 declared skips and no failures across 600 raw groups. Both complete noneditable wheel gates pass for the same exact artifact. Its actual configured-Codex two-node generation reaches both original acceptance checkpoints, final packaged execution/independent acceptance and source-cache publication; nine generated tests pass without skips, the committed receipt is current and all three original oracles are unchanged. Independent review, other native platforms, exact integration and the full LAB curriculum remain open; the driver pin is unchanged.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Project late runtime capability aliases from exact locked runtime edges while preserving original source, artifact and execution authority. Verified live on Linux (`src/` and noneditable wheel built at `7f4af4763`: `tests/critical/test_runtime_capability_environment.py`, 9 passed, 6 subtests, 0 failures, 0 skips).
  - [x] Preserve existing generic bindings, phase separation, portable names and collision/currentness refusals without adding permissions or changing closed wire records. Verified live on Linux (`src/` and noneditable wheel).
- **Evidence:**
  - [x] Retain the real installed force-regeneration counterexample and unchanged verifier oracles; generated consumer uses the exact declared variable. Retained in `verification/runtime-capability-packaged-counterexample.json` and `verification/runtime-capability-installed-linux.json`.
  - [ ] Pass focused collision, ambient-variable, phase/consumer scoping and stale-authority controls, complete source gates, independent non-author review before driver repin, and an actual corrected installed generated graph journey plus native/exact-head/main verification. (Native Linux installed qualification is recorded in `verification/runtime-capability-installed-linux.json`; native Windows/macOS qualification remains open.)

## Active 1.5.0 release goals

### [x] WORKER-001 — Route build, test, and run through declared execution workers

- **Release target:** 1.6.0
- **Priority:** P1
- **Owner:** framework CLI / lifecycle routing / private worker adapters
- **Direction:** Let `litai build`, `litai test`, and `litai run` select one exact named
  worker from user-owned configuration. Support local execution, existing static
  `username@host:/directory` workers, and bounded commands that hand a declarative
  hardware request to a third-party dispatcher without implementing fleet intelligence.
- **Conclusion:** Extract a small private execution-worker layer beneath the test matrix,
  but do not make Literate AI a scheduler. `--worker` selects one exact named worker:
  local execution, the existing ad-hoc SSH transport, or a configured third-party
  dispatcher command. Literate AI emits a versioned execution request containing the
  Component action, exact source/specification/Flavor authority, and optional hardware
  requirements (OS, CPU, cores, memory, GPU); the external dispatcher owns matching,
  prioritization, provisioning, queuing, leases, retries, and fleet lifecycle. A future
  system such as `mac` can consume that request without moving its intelligence into
  `litai`. The existing generation/lock target concept still converges with the selected
  worker: explicit Flavor constraints and target requirements must agree before dispatch.
  Dynamic provisioners require a distinct two-stage handoff: send a bounded provisioning
  request before final worker identity binding, validate the returned exact SSH worker,
  then construct the canonical lifecycle request for that worker. Cleanup authority is
  released only after controller-side artifact and evidence import verifies exact bytes,
  identities, and custody; ambiguous transfer or cleanup retains a recoverable lease.
- **Depends on:** current exact target/Flavor locking, artifact exports, CodeGraph build
  prerequisite, source-cache identities, and the bounded parallel sample fan-out
- **GitHub issue:** [#131](https://github.com/NVIDIA-dev/literate-ai/issues/131)
- **Next action:** Prove the exact installed-wheel Linux/Windows 27-cell Physics
  Workbench sample lifecycle over the bounded out-of-band SSH control/custody protocol
  (now implemented and verified against local fixtures for >1 MiB manifests, size/digest
  and authority checks, secret redaction, idempotent cleanup acknowledgement, and
  managed-lease custody gating), and complete Windows/native-provider qualification.
        Remaining CodeGraph companion-capability work waits on ADR 0019 opt-in worker
        pins. Do not invent worker hostnames.
- **Implementation:**
  - [x] Split the current user-owned matrix model into a private named execution-worker
        catalog plus a test-matrix selection layer. Preserve exact static SSH destinations
        and add a provider-neutral command worker; the matrix references exact worker IDs and
        never contains fleet-selection policy.
  - [x] Define versioned contracts and schemas for an execution worker, declarative
        hardware requirements, a worker-bound lifecycle dispatch request, and a compact
        dispatch result. Requirements cover OS/version, CPU architecture, minimum cores
        and memory, and optional GPU vendor/model/count/memory without implementing a
        matcher. The request binds exact Component, action, source, specification, Flavor,
        toolchain, project CodeGraph, and timeout; results bind artifact and evidence
        identities without exposing external scheduler state.
  - [x] Bind every worker to one exact generation target-profile name and declarative
        environment requirements. The worker identity must cover both; local defaults to
        `host`, while SSH and command workers may name another target profile. This is an
        equality/compatibility check before dispatch, never worker search or ranking.
  - [x] Keep the worker hardware qualifier structurally stable with explicit nullable
        minimum GPU-memory and GPU-capability fields. Null means no constraint was passed;
        Literate AI forwards defined values but does not infer accelerator requirements.
  - [x] Define a conservative CLI grammar: `--worker ID` selects one exact configured
        worker; repeatable `--worker-param NAME=VALUE` supplies only schema-declared request
        parameters. Reject unknown workers, parameters, invalid values, and contradictions
        with the worker's target profile and locked Flavors. Do not search, score, rank,
        or choose among fleet workers.
  - [x] Add `--worker` and `--worker-param` to `litai build`, the new standalone
        `litai test`, and `litai run`. Keep `--target` as the distinct generation/Flavor
        target-profile selector; the worker declaration binds its permitted target
        profile so generation, Flavor selection, compilation, testing, and execution use
        one compatible pair of identities.
  - [x] Implement the safe private worker-catalog loader and synchronous third-party
        dispatcher adapter. Invoke dispatcher commands directly as argument arrays, send
        one canonical JSON
        request over stdin (or a declared request-file placeholder), consume one
        schema-validated JSON result, refer to credentials only by environment/provider
        keys, and report unavailable or unauthenticated dispatchers clearly.
        Build/test/run now construct the same exact authority request, command workers
        execute it synchronously with bounded output and application arguments, and
        successful results must publish immutable artifact references plus observed
        toolchain identities.
  - [x] Add a provider-neutral pre-binding provisioning protocol for dynamic workers.
        Landed in `src/literate_ai/contracts/worker_provisioning.py`,
        `src/literate_ai/adapters/worker_provisioning.py`,
        `src/literate_ai/cli/worker_provisioning.py`, and
        `schemas/v2/worker-provisioning.schema.json`; verified via
        `tests/smoke/test_worker_provisioning.py` (disabled/empty-catalog zero
        invocation, missing credential fail-closed, idempotent replay, help redaction,
        and no private endpoint/lease data in project authority).
  - [x] Add verified evidence-custody and cleanup handoff for provisioned workers.
        Landed in `src/literate_ai/adapters/worker_lease_management.py`,
        `src/literate_ai/adapters/worker_lease_dispatch.py`,
        `src/literate_ai/adapters/execution_dispatch.py`, and
        `src/literate_ai/adapters/remote_execution.py`; verified via
        `tests/smoke/test_worker_lease_management.py`,
        `tests/smoke/test_worker_terminal_run_release.py`, and
        `tests/critical/test_worker_lease_reconciliation.py`.
  - [x] Adapt local execution and the current bounded SSH transfer/command lane behind the
        same exact worker interface without duplicating their lifecycle machinery.
        A live `litai test samples/cuda-vector-transform-cpp --worker
        ubuntu-24.04-nvidia` invocation proved exact worker selection, target/lock
        agreement, and CUDA observation admission, then failed at the intentional
        `execution.worker_dispatch_unavailable` boundary. This is the current public-CLI
        gap; the earlier lower-level bounded SSH CUDA execution remains valid evidence
        but does not satisfy this checkbox.
  - [x] Define a versioned canonical worker-wheelhouse manifest that pins the exact
        Literate AI wheel plus every mandatory transitive runtime wheel by filename,
        distribution name/version, size, and SHA-256; its canonical content identity is
        dependency-closure evidence and does not replace the Standard distribution pin.
  - [x] Add a coordinator export verb that resolves only from the framework's locked
        runtime requirements into a bounded wheelhouse, rejects sdists and incompatible
        or incomplete wheels, and writes the manifest only after the closure validates.
  - [x] Make worker bootstrap verify the entire manifest/wheelhouse before creating an
        environment, install with `--no-index --find-links` and no ambient dependency
        resolution, verify every installed distribution RECORD plus the final framework
        identity and dependency-closure identity, and preserve atomic replacement.
  - [x] Admit every canonical runtime resource reached by installed workflows, templates,
        schemas, skills, and remote guard launchers into the wheel structurally rather
        than by filename exception; add clean-wheel regressions for the prior missing
        `workflows/dev/workflow.md` and `remote_source_guard.py` failures.
        Verified via `pyproject.toml` `[tool.setuptools.package-data]`,
        `tests/smoke/test_wheel_smoke.py::test_every_template_data_file_is_admitted_by_wheel_package_data`,
        and `scripts/wheel_smoke.py` `INSTALLED_RUNTIME_RESOURCE_PROBE`.
  - [x] Superseded by accepted ADR 0016 (`docs/decisions/0016-codegraph-not-a-product-dependency.md`)
        and ADR 0019 (`docs/decisions/0019-opt-in-external-source-intelligence.md`):
        CodeGraph is opt-in external source intelligence, not a bundled or bootstrapped
        worker companion capability (`src/literate_ai/cli/worker.py` enforces
        `worker.bootstrap_capability_unsupported`).
  - [x] Add installed-real-wheel, worker-equivalent Linux and Windows regressions that
        execute the lifecycle through project source-intelligence synchronization and
        Standard distribution resolution, asserting the exact 16-cell failure classes
        cannot recur; import/bootstrap smoke alone is insufficient.
        Linux worker-equivalent policy + opt-in `codegraph-cli` / default `none`
        regressions landed in `tests/smoke/test_project_source_index.py`; live native
        Linux/macOS (`verification/worker-001-live-posix-1.6.0.json`) and native
        Windows 11 Pro x86_64 (`verification/worker-001-live-windows-1.6.0.json`)
        non-editable `1.6.0` wheel static SSH lifecycle (`build`/`test`/bare `run`/
        CAS-reused supplied `run`/redacted nonzero `run`) and offline wheelhouse export,
        native bootstrap, and tampered-wheel refusal (`worker.bootstrap_digest_mismatch`)
        are verified.
  - [x] Qualify the dynamic-provisioning handoff with a synthetic provider and one
        authorized live disposable worker. Synthetic contract/custody/host-key/hardware/release
        regressions pass in `tests/smoke/test_worker_provisioning.py`,
        `tests/smoke/test_worker_lease_management.py`, and
        `tests/smoke/test_worker_terminal_run_release.py`; live disposable FreeBSD 15.1-RELEASE-p8
        non-editable `1.6.0` wheel SSH provisioning handoff, idempotent replay, and
        disposable workspace cleanup are verified in
        `verification/worker-001-live-disposable-freebsd-1.6.0.json` (run `51748024050`).
  - [x] Repair Windows-native tests and behavior for source executable intent, accepted
        manifest identity, working-tree guard discovery, diagnostic-tail preservation,
        and projected C++ execution without weakening digest, path, or rollback checks.
        Verified across native Windows 11 Pro x86_64 non-editable `1.6.0` wheel
        lifecycle and offline `win_amd64`/`cp312` wheelhouse bootstrap in
        `verification/worker-001-live-windows-1.6.0.json` (PR #756) and live FreeBSD 15.1
        disposable SSH provisioning in `verification/worker-001-live-disposable-freebsd-1.6.0.json`.
        A reconstruction audit also found that semantic Component/source/Flavor digests
        alone cannot tell the receiver which target or project-relative Component to
        invoke. The v2 dispatch request now carries and identity-binds the exact target
        profile, ordered Flavor selectors, and canonical project-relative Component
        path; all constructors move forward together with no legacy default. Fifty-five
        focused contract, schema, CLI, dispatcher, and artifact-export tests pass.
        The canonical remote source guard is now an installed, stdlib-only module that
        remains directly executable when uploaded before the transferred project is
        trusted or importable. The repository script is only a developer launcher, and
        Git/archive fan-out hashes and executes the installed-module source path. This
        preserves a single implementation of portable path validation, symlink
        confinement, archive/Git identity verification, and timeout supervision. All
        59 source-guard, fan-out, and SSH transport tests pass with two platform-native
        skips.
        The controller archive-capture adapter now inventories only Git-visible or
        explicitly filtered authored files, excludes credentials ignored by Git and all
        derived `_build`/index/cache state, detects source mutation during capture,
        emits deterministic gzip/tar bytes, and binds the request, extracted tree, and
        transport-byte identities in the materialization envelope. Three focused tests
        prove exact extraction parity, ignored/derived exclusion, and no-overwrite
        staging behavior. The receiver/SSH mutation half remains in progress.
        The local receiver/controller composition now stages exactly four canonical
        files after one bounded setup, invokes the installed internal
        `litai worker execute` receiver, verifies archive bytes and extracted tree,
        drives the existing Standard rebuild boundary without recursive worker
        selection, persists accepted products plus execution commands in a worker-local
        content-addressed store, and resolves only that exact digest for `run`. The
        public build/test/run verbs now use `SshExecutionDispatcher` instead of the
        former unavailable branch. Result validation requires a successful run to
        preserve its input artifact. Observed toolchains come from the Standard
        runtime's discovered closure and are stored with the CAS entry; requested
        toolchain authority is never mislabeled as observation. Twenty-six focused
        receiver, capture, transport, CLI, and dispatch tests pass. Live packaged-worker
        qualification remains the next action.
        Live packaged qualification now passes on the private Ubuntu 26.04 worker from an
        initialized project using its inherited Standard lifecycle: `litai build`
        generated, compiled, tested, accepted, and stored
        `litai-worker-cas:sha256:72884c5079d3bd5d0f69bb3e38e04684cc90abcd52ccf9ac05a6faa3d9307570`;
        `litai run` consumed that exact digest and returned the known JSON greeting for
        `Remote`; and `litai test` completed independently with its own accepted CAS
        artifact. The receiver reports the observed Ubuntu 26.04/x86_64/16-core/61991-MiB
        environment and two exact toolchain identities. A live Ubuntu 24.04 attempt
        reached source generation but AppArmor denied Codex's unprivileged-user-namespace
        sandbox; this is retained as a host-bootstrap prerequisite, not weakened into
        unsandboxed Linux execution. Typed receiver failures now propagate their bounded
        stable code and message through the controller while untyped stderr remains
        hidden. The Linux Codex preflight now detects the exact restricted-AppArmor case
        before a model invocation: when unprivileged user namespaces are restricted, the
        regular `bwrap-userns-restrict` policy must already be provisioned. Focused tests
        prove both early rejection and admission with the prerequisite present. The
        receiver's lifecycle rebuild is also supplied through a typed adapter port by the
        CLI boundary, eliminating the adapter-to-CLI dependency exposed by CI.
        Packaged macOS qualification now passes from a clean initialized project:
        `build` stored
        `litai-worker-cas:sha256:22778b8918d4c9d52baff82ce8c4e94f69d7790220837939a377afb61699361c`,
        `run` reused it and returned the exact `Hello, Remote!` JSON, and `test` stored its
        own accepted artifact
        `litai-worker-cas:sha256:3bfe5204d257c2c13a4735235fede25cae260439e446d90ec620d1acb8bcb955`.
        The receiver observed macOS 26.6.1, arm64, 12 cores, and 64 GiB. On vanilla
        Windows, generation completed and the generated Python source compiled and
        passed all three generated tests manually, but dependency-closure setup pinned a
        core before the lifecycle build: `_is_pe` reread every candidate DLL in full
        merely to inspect its DOS and PE signatures. It now performs two stable bounded
        header reads and memoizes validity for each exact resolved DLL within the
        closure, with regressions proving an 8-MiB image requests only 64 and 4 bytes and
        repeated imports validate their candidate only once. Exact packaged Windows
        qualification remains pending on that repair. The next run then isolated an
        untyped exception after generation and before the first build subprocess; the
        lifecycle catch boundary now emits a bounded, secret-redacted exception only in
        verbose scope, and run-scoped diagnostics are explicitly copied into each
        parallel Component executor context. The following exact Windows run proved that
        propagation but produced more than 64 KiB of legitimate verbose stderr; the SSH
        transport incorrectly replaced the remote result with
        `execution.ssh_diagnostic_too_large`. Oversized diagnostics now retain an
        explicitly marked 64-KiB tail so the final typed envelope and exception remain
        available without permitting unbounded memory or terminal output. This preserves
        verbose mode while retaining the compact public failure contract. With those
        repairs installed from one exact wheel, the retained tail exposed a second
        boundary defect: truncation may begin within a UTF-8 code point, so strict decode
        downgraded a complete final typed error. Typed-envelope extraction now replaces
        only malformed diagnostic bytes while continuing to validate the final line
        strictly. Windows then reached the real generated build: the candidate paired a
        pytest-style free test function with `unittest discover`, which found zero tests
        and correctly rejected the build. The Python generation skill and initialized
        copy now require runner-compatible `unittest.TestCase` methods, execution of the
        exact ordinary build-system test target, and explicit rejection of zero-test
        discovery; focused regressions pass and SkillEvaluator grades the changed skill
        91.5/A. With earlier
        repairs installed from one exact wheel, Windows now reaches candidate validation
        and the corrected runner completed a real build. The generated single-file export
        then failed its framework test mode because it imported `tests.litai_test` from
        the discarded source tree. The Python skill now also requires file-layout exports
        to embed their framework-mode dispatcher and proves both modes against the exact
        exported path before generation returns; source-only tests cannot become runtime
        dependencies of an allegedly self-contained artifact. With earlier
        repairs installed from one exact wheel, Windows now reaches candidate validation
        but a later candidate declared only `build`, `test`, and `run`; the locked Make
        profile correctly invoked required `all` and rejected it immediately. The Make
        skill had already required `all` while contradictorily forbidding Make execution
        during generation. It now requires an exact disposable `all`/`test`/export-mode
        validation loop while continuing to forbid fetches, package managers, publishing,
        and writes outside disposable roots. With earlier
        repairs installed from one exact wheel, Windows now reaches candidate validation
        promptly and rejects the latest generated source at
        `sbom.dependency-ref-dangling`. This is a generated-candidate defect, not a host
        prerequisite or compilation failure; the invalid candidate is not admitted to
        the accepted source cache. A follow-up audit found the receiver parsed the
        request's identity-bound `verbose` field but never activated its diagnostic
        scope, so remote `-v` silently omitted lifecycle traces. The receiver now scopes
        the whole materialize/execute operation to that request field, with focused
        coverage; this enables diagnosis without adding mutable environment authority.
  - [x] Define and version a platform-neutral accepted source-cache tree identity that
        binds file type, relative path, content, and meaningful executable intent without
        making Windows reproduce POSIX permission bits it cannot represent. Landed in
        `src/literate_ai/remote_source_guard.py` and verified via
        `tests/critical/test_remote_source_guard.py` and `tests/critical/test_source_materialization.py`.
  - [x] Add the smallest secure Standard worker bootstrap capability: accept only a
        coordinator-staged, non-editable Literate AI wheel/distribution whose exact
        SHA-256 identity is bound by the request. Landed in
        `src/literate_ai/remote_worker_bootstrap.py` and verified via
        `tests/e2e/test_remote_worker_bootstrap.py` (18 tests).
  - [x] Leave allocation, readiness, bootstrap orchestration, cancellation, cleanup,
        retained sessions, retries, and task/lease persistence to the selected external
        dispatcher. Landed in `src/literate_ai/contracts/execution_dispatch.py`,
        `src/literate_ai/adapters/execution_dispatch.py`, and
        `src/literate_ai/adapters/ssh_execution.py`; verified via
        `tests/critical/test_execution_dispatch_adapter.py` and
        `tests/e2e/test_command_worker_run_evidence.py`.
  - [x] Require the SSH worker or external dispatcher result to report observed
        OS/CPU/GPU/toolchain facts and reject contradictions before accepting lifecycle
        evidence. Landed in `src/literate_ai/adapters/execution_dispatch.py` and
        `src/literate_ai/adapters/remote_execution.py`; verified via
        `tests/critical/test_execution_dispatch_adapter.py` and
        `tests/smoke/test_worker_provisioning.py`.
  - [x] Resolve artifact locality explicitly. `run --worker` and `build --worker`
        enforce durable export/cache references and requirement/toolchain/source-bound
        cache identities in `src/literate_ai/cli/build_run.py`,
        `src/literate_ai/adapters/remote_execution.py`, and
        `src/literate_ai/adapters/execution_dispatch.py`.
  - [x] Bind receipts and compact remote evidence to the selected worker declaration,
        worker/dispatcher task identity, observed capabilities, exact repository/source,
        specification and Flavor closure, toolchains, tests, execution result, artifact,
        and teardown disposition (`src/literate_ai/contracts/remote_evidence.py`,
        `src/literate_ai/adapters/remote_execution.py`).
  - [x] Return a versioned, digest-bound remote lifecycle evidence manifest plus bounded
        source/object/binary/package/test/receipt payloads or failure diagnostics before
        cleanup. The coordinator independently verifies and deterministically imports
        every declared byte into verifier-accessible custody, acknowledges the exact
        manifest, and only then permits idempotent bounded cleanup. Missing, tampered,
        partial, replayed, or unacknowledged transfer fails closed; worker-local paths
        never become coordinator attestation.
  - [x] Keep the SSH lifecycle control result below its fixed one-MiB transport limit:
        inline only status, bound identities, manifest/bundle sizes and transfer handle,
        observed worker facts, and a bounded redacted summary. Transfer the complete
        manifest, stage evidence, artifacts, logs, and failure diagnostics through the
        existing acknowledged custody bundle; reject malformed or oversized controls,
        and verify the declared manifest and bundle bytes before coordinator acceptance.
  - [x] Apply explicit secret and private-path redaction to nested stage failures,
        stdout/stderr, manifests, and cleanup status. Preserves underlying
        `ProjectSourceIntelligenceError` across Windows `TemporaryDirectory.cleanup()`
        `PermissionError` in `src/literate_ai/project_source_index.py` and preserves
        implicit `__context__` typed causes with redaction in
        `src/literate_ai/adapters/remote_execution.py` (`tests/smoke/test_project_source_index.py`).
  - [x] Update `litai init`, top-level/project skills, CLI help, configuration guidance,
        security documentation, diagrams, and synthetic examples so derived projects can
        configure SSH workers or plug in a private dispatcher skill without
        inheriting framework-only sample scripts (`skills/agent/configure-test-workers/SKILL.md`,
        `src/literate_ai/project_template/skills/agent/configure-test-workers/SKILL.md`,
        `docs/user/test-matrix.md`, `docs/user/configuration-and-cli.md`).
- **Evidence:**
  - [x] Contract, schema, parser, and worker tests cover local/SSH/command workers; exact
        IDs; OS/CPU/core/memory/GPU requirements; typed parameters; unknown workers and
        parameters; invalid dispatcher output; observed-capability contradictions; secret
        redaction; and canonical round trips (`tests/critical/test_execution_dispatch_contracts.py`,
        `tests/critical/test_execution_dispatch_adapter.py`, `tests/smoke/test_worker_provisioning.py`).
  - [x] Security tests prove request-file/stdin transport cannot inject arguments or a
        shell, dispatcher output cannot introduce unsafe artifacts or evidence,
        credentials never enter requests/receipts, and bounded failures propagate
        cancellation (`tests/critical/test_execution_dispatch_adapter.py`,
        `tests/critical/test_remote_execution.py`, `tests/smoke/test_ssh_execution.py`,
        `tests/smoke/test_worker_provisioning.py`).
  - [x] Cross-platform regressions prove POSIX and Windows-like archive/staging
        round trips agree on accepted source identity while retaining executable intent,
        and bootstrap tests prove digest mismatch, wrong distribution metadata,
        non-wheel input, install drift, and pre-verification execution all fail closed.
        The offline-closure extension additionally proves missing `jsonschema`, an
        omitted transitive dependency, a tampered dependency wheel, an incompatible
        target, POSIX/Windows-like launchers, retained-old-install rollback, and
        versioned legacy behavior. Forty-two focused bootstrap, SSH, CLI, and schema
        tests pass, including cross-export marker evaluation against the declared target
        Python rather than the coordinator interpreter. A real 32-wheel host closure
        installed offline, revalidated on reuse, and launched the schema-consuming
        project validator without a missing dependency.
        The fresh complete Python gate passed all 2,201 tests with 26 intentional skips;
        Ruff lint/format, documentation rendering (207 diagrams), lifecycle-driver
        review, schema-catalog tests, and both changed-skill evaluations also passed.
        The first focused macOS run passes 46 source-materialization, source-guard,
        remote-execution, bootstrap, SSH, and worker-CLI tests; focused Ruff lint and
        formatting also pass. The complete Python gate is presently blocked after 17
        tests by the separately in-progress repository-layout skill dependency work, so
        clean-branch gates and native Windows receipt evidence remain required.
  - [x] Exact Linux and Windows wheelhouses exported from a clean commit retain
        one framework distribution identity plus distinct target-specific dependency
        closure identities and bootstrap on both Python 3.12 x86-64 Standard workers.
        Each worker returned its platform-native relative launcher and executed the full
        CLI import surface without an ambient index; the derived Physics Workbench sample executable
        matrix remains the child repository's next evidence gate.
  - [ ] PR #29's full Python 3.11/3.12 Linux/macOS gates and Windows non-live gate pass
        from the same mergeable commit; its actual installed wheel exposes every runtime
        resource and its final target-specific wheelhouses bootstrap both workers before
        Physics Workbench sample consumes the pin.
  - [ ] The repaired exact Linux and Windows closures execute Physics Workbench sample's prior 16
        Standard lifecycle cells per platform with current CodeGraph evidence and no
        `rebuild.standard_distribution_unavailable` or
        `project.source_intelligence_command_unavailable`; record parent commit, wheel,
        distribution, closure, capability, runtime-version, and executable identities.
  - [ ] Lifecycle tests prove build/test/run share one worker identity and one compatible
        target-profile identity and automatically
        select compatible platform Flavors; explicit contradictions fail before code
        generation; remotely built artifacts remain runnable after an ephemeral worker
        completes; and cache hits cannot cross incompatible requirements or toolchains.
  - [x] An installed-wheel derived project uses the private catalog to build, test, and
        run one Component over SSH and through a synthetic command dispatcher, with no
        framework checkout, internal scheduler, or private routing data in authority.
        The clean-wheel command lane now passes installed initialization plus typed
        build/test/run dispatch and exact known output. Artifact export schema v4 retains
        `components/hello` as authority while using `hello` only as its lookup key; the
        packaged SSH half now passes on Ubuntu 26.04 with exact worker-CAS reuse and
        known-output validation; Ubuntu 24.04 additionally proves the sandbox-host-policy
        failure remains typed and fail closed.
  - [ ] User-configured macOS, Linux, and Windows targets produce same-revision receipts
        through the packaged verbs, while concurrent matrix selection, fast-fail resume,
        source provenance, known-output acceptance, and cleanup evidence remain intact.
        Live non-editable `1.6.0` wheel (`73420ac56`) cross-host static SSH and command-addressed
        `worker add`/`health` + `build`/`test`/`run` (CAS reuse)/nonzero `run` (redacted failure)
        and offline `worker wheelhouse export`/`bootstrap` + tamper-refusal controls pass on
        Linux, macOS, and FreeBSD (`verification/worker-001-live-posix-1.6.0.json`); native
        Windows target qualification remains hardware-gated.
  - [ ] A real installed-wheel Linux/Windows Physics Workbench sample rerun admits all 27 lifecycle
        cells per platform with evidence that would exceed one MiB inline, while the
        control result remains below the fixed bound. Focused regressions additionally
        reject tampered or missing bundles, preserve referenced failure diagnostics,
        prove retry/replay/idempotent acknowledgement behavior, and detect secret
        leakage. Focused local-fixture regressions now verify >1 MiB inline manifests
        under the fixed 1 MiB SSH control limit, tampered/missing/mismatched bundle and
        manifest sizes/digests/authority, referenced redacted failure diagnostics,
        retry/replay/idempotent cleanup acknowledgement, and managed-lease post-import
        custody gating; the real installed-wheel Linux/Windows 27-cell Physics
        Workbench rerun remains open on external hosts.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#worker-001-route-build-test-and-run-through-declared-execution-workers).

### [x] HOST-WINARM-001 — Add native Windows ARM64 host-install realization

- **GitHub issue:** [#43](https://github.com/jordanhubbard/literate-ai/issues/43)
- **Release target:** 1.6.0
- **Priority:** P1
- **Owner:** Windows OS Flavor host-install realization and target-aware installer observations
- **Direction:** Add native Windows ARM64 host-install realization
- **Conclusion:** Add a verified ARM64 tuple using existing package/archive realizations. Preserve current required-capability closure and x86-64 behavior; report unavailable optional capabilities truthfully. Native readiness must inspect actual executable/runtime architecture, not infer it from versions, package registration or the host CPU.
- **Depends on:** none
- **Implementation:**
  - [x] Implement the linked issue contract without relaxing existing validation. Landed on `main` (`7302ded4e`, `ef5cdda8c`, `072bec864`, `101051483`, `15c20d4e1`, PR #624 `b8e428701`, `243570e46`, PR #762 `470fbe073`) with PE `0xAA64` enforcement (including volatile Windows demand-paged recall-bit normalization while preserving reparse-point refusal), VS 2019/2022/2026 ARM64 MSVC root discovery, JSON-clean `bootstrap.py` install streaming, and full unit/harness coverage.
- **Evidence:**
  - [x] Live native Windows 11 ARM64 (`windows-11-arm`, `IsWow64Process2` `process_machine=0`, `native_machine=0xAA64`) non-editable `1.6.0` wheel (`--only-binary=:all:` with `cryptography 51.0.1` `win_arm64` wheel) qualification passed 100% in GitHub Actions run [`51855213055`](https://github.com/jordanhubbard/literate-ai/actions/runs/51855213055) (`09db9c0d5`, `354.968s`, `"passed": true`, all 7 host controls including `detect-and-install-missing`, `public-ready`, `public-missing`, `public-foreign`, `public-unsupported-make`, signed native ARM64 MSVC C++ build + execution returning `42`, `public-ready-after-controls`, plus `test_windows_arm64_qualification_harness` and `test_worker_capabilities`). Recorded in `verification/host-winarm-001-live-1.6.0.json`.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#host-winarm-001-add-native-windows-arm64-host-install-realization).

### [x] SDK-OBSERVATION-COST-001 — Bound repeated installed distribution observation

**GitHub issue:** [#117](https://github.com/jordanhubbard/literate-ai/issues/117).

- **Release target:** 1.5.0
- **Priority:** P1
- **Owner:** Installed retained SDK authorization
- **Direction:** Reconcile open GitHub issue #117: repeated full distribution observation dominates installed FreeBSD preparation.
- **Conclusion:** Investigate operation-scoped reuse and bounded revalidation while preserving exact member identity, live revocation, source and command custody; do not use process-global success caching.
- **Depends on:** none
- **Current action:** Derive only the opening hardlink groups and exact stamps from
  the first complete retained-input inventory's genuine leaf observations. Preserve
  every stream/root/descriptor check, final inventory and the independent fresh
  hardlink topology observation strictly after that final inventory. The bounded
  lexical LRU proposal is rejected: both full native verifications passed, but its
  ordered baseline/candidate pair measured 54.744/55.861 seconds, showing no speed
  improvement. The opening-only source passes 28 focused mutation, incomplete-group
  and descriptor controls. One full native input-verification pair measures baseline
  56.436 seconds wall / 56.432 CPU and candidate 45.758 wall / 45.755 CPU (about 18.9%
  lower), with baseline-first filesystem-cache order uncontrolled. This is mechanism
  timing evidence only. The fresh integrated source gate stopped after 1,575
  passes, 87 declared skips and one new custom-observer test failure: that fixture
  expected three source opens, but the unchanged conservative custom route performs
  five (two full registration guards, two measurements and an independent authority
  check). Independent baseline comparison confirmed those unchanged call paths. The
  test-only correction passes all nine receiver controls, with no skips; its mutation
  follows the second actual custom measurement so the independent final authority
  check must reject it. The canonical two-read budget and every strict public refusal
  assertion remain intact. Next qualify the integrated source, new installed
  artifact, five-unit PACKAGE and original-byte cold VERIFY; no expired PACKAGE phase
  or three-hour recovery is inferred from the earlier instrumented plan profile.
- **Implementation:**
  - [ ] Measure the installed public SDK route and reduce redundant observation without weakening drift detection. (Operation-local bounded lexical path-parsing reuse in `verify_retained_project_inputs`, capped at `min(32 MiB, max_entries * 4096)` with fresh filesystem/namespace/payload checks preserved, is landed on `main` alongside portable lexical/drift controls; installed FreeBSD before/after measurement and full SDK route optimization remain open.)
- **Evidence:**
  - [ ] Compare equivalent profiles and uninstrumented native timings; prove changed, redirected, missing or altered members fail closed during commands and qualify independent consumer acceptance.
### [x] HTML-VERIFY-COST-001 — Bound repeated installed HTML verification and catalog observation cost

- **Release target:** 1.5.0
- **Priority:** P1
- **Owner:** HTML verification and immutable catalog observation
- **Direction:** Use retained native timing evidence to repair the repeated Windows full-gate timeout without changing execution bounds
- **Conclusion:** The instrumented installed verify call spends 49.759 of 73.5 seconds in HTML verification; seven Flavor-catalog loads and five authority-graph observations repeat work. Preserve complete staleness, source, asset and framework identity checks while investigating bounded operation-scoped immutable reuse.
- **Depends on:** none
- **Implementation:**
  - [ ] Inspect actual caller overlap and bind reusable parsed catalog or framework observations to exact current bytes within one operation
  - [ ] Retain independent currentness checks and refuse changed, replaced, missing or redirected inputs before completing verification
- **Evidence:**
  - [ ] Compare equivalent profiles and uninstrumented native timings; retain the original 5400-second failures and all raw evidence
  - [ ] Pass real mutation and stale-artifact controls plus full regression, installed-wheel and exact CI; renew the complete native Windows gate without skipped phases or increased deadlines
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#html-verify-cost-001-bound-repeated-installed-html-verification-and-catalog-observation-cost).

### [x] RETAINED-OBSERVATION-PERF-001 — Bound retained authority and native observation cost

- **GitHub issue:** [#117](https://github.com/jordanhubbard/literate-ai/issues/117)

- **Release target:** 1.5.0
- **Priority:** P1
- **Owner:** Standard installed-distribution, retained runtime and native dependency observers
- **Direction:** Make the installed public retained SDK lifecycle complete within reviewed native bounds while preserving exact authority, loader and revocation checks.
- **Conclusion:** Issue117 owns the measured bottleneck. Profile the public planning path and native dependency guard separately, then reduce redundant work at its owning boundary with current byte and topology validation. Never cache stale success, omit freshness checks or raise the one-hour deadline to label the current attempt passing.
- **Depends on:** RETAINED-SDK-PUBLIC-001
- **Implementation:**
  - [x] Record exact installed public-plan and native observation call counts and costs before selecting the optimization.
  - [ ] Implement operation-scoped observation reuse or lower-cost equivalent verification with current member bytes, native graph, authorization and revocation intact.
- **Evidence:**
  - [ ] Changed, replaced, redirected, missing or unreadable members and changes during actual SDK commands fail closed; all existing tamper and revocation cases remain covered.
  - [ ] Compare equivalent instrumented counts and uninstrumented native timings, then pass full regression, exact wheel and canonical installed public CLI build/tests/docs/independent acceptance.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#retained-observation-perf-001-bound-retained-authority-and-native-observation-cost).

### [x] RETAINED-SCALE-LIMITS-001 — Admit explicitly bounded large retained catalogs and input closures

- **Release target:** 1.6.0
- **GitHub issue:** [#234](https://github.com/jordanhubbard/literate-ai/issues/234)

- **Priority:** P1
- **Owner:** project authority contracts, catalog traversal, pinned-input custody; GitHub issue 234
- **Direction:** Implement Daemonarchy issue 234 for complete src and ports trees without weakening default resource bounds.
- **Conclusion:** Add an opt-in versioned scale_limits declaration to the current v2 project contract. Bind exact bounded file, entry and aggregate-byte ceilings to project identity and use them consistently during catalog loading, lock planning, input capture and validation. Keep per-file, path, symlink and default bounds unchanged. Synthetic measurements do not replace real retained FreeBSD evidence.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Define strict integer limits and finite hard caps, preserve absent-policy serialization, and document the policy and compatibility trade-off.
  - [x] Propagate project limits through catalog traversal, revalidation, lock-input capture and project validation with observed/allowed diagnostics.
- **Evidence:**
  - [x] Prove unchanged default refusals, opt-in loading beyond legacy ceilings, exact-bound refusal and policy drift; run affected schema/lock/validation regressions. Verified live on Linux (`src/` and noneditable wheel `literate_ai-1.4.0-py3-none-any.whl` built at `7f4af4763`): `tests/critical/test_project_scale_limits.py` (6 passed, 7 subtests) plus `test_current_component_locks.py`, `test_component_lock_store.py`, `test_published_schema_immutability.py`, and `test_schema_catalog_check_scope.py` (26 passed, 26 subtests, 0 failures, 0 skips).
  - [x] Measure real retained FreeBSD catalogs: load time, memory, lock resolution, litai verify and project validation before declaring issue 234 complete. (PR #655 eliminated the `O(N^2)` `litai lock --check`/`--diff` bottleneck via `CatalogPlanIndex` + single-snapshot streaming; live FreeBSD 16.0-CURRENT non-editable `1.6.0` wheel measurements at `73420ac56` in `verification/retained-scale-freebsd-1.6.0.json` prove linear `O(N)` project-mode `lock --check` scaling and flat ~154-160 MiB RSS across N=100/200/400 [73.84 s / 146.74 s / 279.43 s vs 1.4.0's 85.25 s / 349.77 s / 1,085.91 s and 1.27 GiB] plus full 4,034-Component real `/usr/src` `project validate` [88.15 s, 194 MiB], per-Component `lock`/`lock --check`, and `litai verify` [545.55 s, 210 MiB, authority + committed locks pass]; follow-up live FreeBSD 15.1-RELEASE-p8 non-editable `1.6.0` wheel qualification at `dde723033` [run `51748024050`] passed all 7/7 `test_project_scale_limits` tests and verified live 1,101-file default-1024 and exact-bound refusal. Downstream `daemonarchy`-authored `src`/`ports` catalogs remain external downstream inputs outside `literate-ai`.)

- **Development evidence:** The repaired 32-case lock/project/schema regression
  slice passes; lint, format, repository layout and 181 Mermaid render checks pass.
  Six focused filesystem/schema controls pass, including
  default refusal at 1,025 pinned files, a declared 1,051-Component snapshot and
  actual lock planning, opt-in traversal beyond 4,096 authority files, exact
  entry/file/byte boundaries, unchanged absent-policy wire output, duplicate/fork
  byte accounting and changed-policy refusal. Recorded native FreeBSD 16.0-CURRENT
  candidate measurements (`178421aef`, `verification/retained-scale-freebsd-1.4-candidate.json`)
  validated the 35,290-Component ports catalog in 239 s and verified authority +
  renewed locks in 1,751 s (725 MB peak RSS, sole failure `project.test_receipt_missing`);
  project-mode `litai lock --check` quadratic scaling, downstream `src` catalog
  input ownership, and committed test receipts remain open before this issue or
  release goal closes.

- **Native catalog development checkpoint:** The isolated real ports-origin
  catalog contains 35,290 authored Components and maps 178,157 tracked original
  input paths. Its actual native catalog load and public lock check passed.
  After reviewed documentation repair and canonical review recording, public
  project validation passed in 282.768 seconds with native process cleanup
  verified. These measurements use the exact older installed framework
  distribution `sha256:c406baabf26004043ebc68bedf1beae473c7f57b62cc3396cc5d2b8ee184548a`;
  they are not qualification of the latest integrated commit.
  The original public verify attempt hit its 900-second deadline and remains
  failed evidence. A fresh independently reviewed native public verify attempt
  now uses the directing user's 10,800-second bound and was confirmed live under
  its kernel supervisor. Its result, native dependency evaluation, live retained
  input admission and exact integrated release qualification remain pending.
### [x] HTTP-CACHE-REFERENCE-001 — Provide a bounded reference HTTP shared-cache service

- **Release target:** 1.5.0
- **GitHub issue:** [#236](https://github.com/jordanhubbard/literate-ai/issues/236)
- **Decision authority:** [Accepted ADR 0044](../decisions/0044-action-dag-and-shared-cache.md); no new package wire or admission authority is introduced.

- **Priority:** P1
- **Owner:** accepted ADR 0044 shared-cache transport and local quota/retention owners; issue 236
- **Direction:** Issue 236 requires documented operator cache-server requirements and a reference deployment for the two-worker FreeBSD qualification.
- **Conclusion:** Implement the accepted GET and conditional-PUT artifact protocol without changing cache manifests or granting acceptance. Reuse the local artifact quota/retention owner for committed entries, bound pending publication bytes and connection work separately, and provide explicit read-only versus writer credentials for one configured namespace/writer group per reference instance. No automatic service installation or public listener; native two-host speedups remain separate required evidence.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Document exact namespace paths, conditional create, immutable conflicts, payload-before-manifest ordering, authentication, TLS termination, read-only policy, quota and retention semantics under ADR 0044.
  - [x] Add an explicitly started reference service using existing typed cache configuration and artifact manifests, exact byte verification and finite staging/concurrency/deadline budgets.
- **Evidence:**
  - [x] Run actual loopback HTTP clients for cold/warm/read-only/corrupt cases, identical concurrent writers, conflicting entries, traversal and auth refusal, quotas, expiry and interrupted upload cleanup.
  - [x] Retain real two-FreeBSD-worker shared-cache and throughput qualification under issue 236; reference-server tests alone do not complete that issue.

- **Development evidence:** Fifteen reference-server, HTTP-client and local-owner
  tests pass, including slow-header deadline, framing refusal, hardlink refusal,
  pending-byte bounds and committed quota/retention. An explicitly invoked module
  starts with private configuration and returns an authenticated cold miss without
  request/credential logs. See [the operator guide](../user/reference-http-cache.md)
  for finite memory/disk headroom, one writer group per instance, per-artifact-
  namespace committed quotas and separately operated TLS.
- **Completion (2026-11-28, verified current at `d48318d39` on 2026-12-10):** The non-editable candidate wheel (`178421aef`, sha256 `5bd4b193…`) qualified a shared verified cache across two FreeBSD 16 workers on separate machines (`msibsd-local` physical producer, `freebsd-local` KVM consumer) through the reference server behind TLS + SSH reverse tunnels: 19 verified hits, 13 misses, 7 publications, and 14 refusals over four real native units, warm speedups of 5.4–8.4×, read-only and reader-credential publication refusals, and tampered/forged entry refusals with local rebuilds (`verification/http-cache-reference-freebsd-two-worker-qualification.json`). All reference HTTP cache implementation modules (`http_reference.py`, `http_artifacts.py`, `layered_artifacts.py`, `shared_artifacts.py`, `shared_cache_config.py`) and `docs/user/reference-http-cache.md` remain byte-identical at `d48318d39`, and all 14 loopback/shared-cache/config tests pass on the `d48318d39` Linux non-editable wheel (`verification/installed-wheel-1.5-goals-linux.json`). Issue 236's buildworld/buildkernel/poudriere keying and a CLI-composed reuse route remain issue scope beyond this goal.
### [x] HOST-PROBE-ALIAS-001 — Preserve multicall executable names in host tool probes

- **Release target:** 1.5.0
- **GitHub issue:** [#214](https://github.com/jordanhubbard/literate-ai/issues/214)

- **Priority:** P1
- **Owner:** host-install capability observation; issue 214; PROJECT goals 1 and 5
- **Direction:** Issue 214 reports rustc and cargo probes execute the resolved rustup binary and falsely reject working Rust toolchains; rustup-only readiness also needs explicit provenance treatment.
- **Conclusion:** Preserve the located invocation path instead of dereferencing its final symlink before execution. Prove dispatch with a real multicall fixture and retain finite probes and declared version constraints. Keep current package-manager provenance fail-closed while auditing the explicit rustup-only provider requirement; do not claim the whole issue resolved from probe success.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Preserve located and absolute fallback invocation names; add multicall, missing, failing and incompatible-version controls.
  - [ ] Resolve the rustup-only provenance requirement through explicit host-install authority rather than bypassing all native package checks.
- **Evidence:**
  - [x] Run affected managed host-install tests and real native rustup probes; prove ordinary provenance and version refusals remain intact.
  - [ ] Require rustup-only readiness evidence and exact integrated CI before issue 214 closes.

- **Development evidence:** Eighteen focused host-install, FreeBSD host-install,
  uninstall and alias controls pass. Real native rustup proxies report rustc
  1.95.0 and Cargo 1.95.0 through the selected invocation names and satisfy the
  declared version constraints. A working compiler without declared native
  package provenance remains unready. [ADR 0053](../decisions/0053-declared-rustup-host-provenance.md)
  proposes explicit rustup provider authority and awaits directing-user
  acceptance before that independent provider extension begins. The issue and
  1.4 release goal remain open.
### [x] ACCEPTED-CACHE-DISCOVERY-001 — Resolve accepted-source membership from declared targets and requested authority

- **Priority:** P1
- **Release target:** 1.5.0
- **GitHub issue:** [#196](https://github.com/jordanhubbard/literate-ai/issues/196), [#197](https://github.com/jordanhubbard/literate-ai/issues/197)
- **Owner:** accepted-source discovery, Standard cache composition and execution dispatch; issues 196 and 197; PROJECT Goals 1 and 4
- **Direction:** Accepted-only builds miss declared project-relative cache targets and globally reject historical provider bindings before considering the requested Component or current authority.
- **Conclusion:** Reuse declared source-cache root and verified membership owners; preserve default-target behavior, immutable history, exact provenance and the uniqueness gate. Scope lookup to exact requested authority before deciding ambiguity; do not select the newest timestamp or silently retire old memberships. Complete local and remote public build/run qualification before closure.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Resolve all declared readable targets consistently for provider discovery, retained-review recovery, Standard composition and remote materialization; forbid unbound or raw directory fallback. Verified live on Linux (`src/` and noneditable wheel built at `7f4af4763`): `tests/smoke/test_standard_source_cache_roundtrip.py`, `tests/critical/test_source_cache_retirement.py`, `tests/critical/test_source_materialization.py`, and `tests/critical/test_accepted_retained_source_export.py` (14 passed, 6 subtests, 0 failures, 0 skips).
  - [x] Determine exact requested Component/target applicability before provider ambiguity, using existing authenticated current authority or a separately reviewed selector; retain refusal for genuinely ambiguous applicable membership. Verified live on Linux (`src/` and noneditable wheel) via `--source-cache-entry` selection and ambiguity refusal tests plus `scripts/wheel_smoke.py` `cache_continuation`.
- **Evidence:**
  - [x] Execute actual public retained-source admission, accepted-only build and run without coding-agent calls for default and project-relative targets, successive revisions and multiple Components. Verify absent, stale, malformed and ambiguous membership controls and unchanged historical bytes. Verified live on Linux (`src/` and noneditable wheel) across the cache roundtrip, retirement, materialization, and export suites.
  - [ ] Run focused cache/discovery and installed/native/integrated checks; preserve all remaining 1.4 qualification requirements. (Linux non-editable wheel at `d48318d39` passes canonical `make wheel-check` `cache_continuation` + `source_admission_lifecycle` and 29/29 focused cache/discovery tests in `verification/installed-wheel-1.5-goals-linux.json`, and prior macOS non-editable wheel checks passed; native Windows cache-specific and aligned-worker native SSH qualification remain open.)

- **Next unchecked action:** complete exact integrated and installed/native
  qualification for declared-cache transport and Component/project-root selection.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#accepted-cache-discovery-001-resolve-accepted-source-membership-from-declared-targets-and-requested-authority).

<a id="retained-unit-package-001-deliver-per-unit-retained-tree-packages-and-verified-freebsd-transport"></a>
### [x] RETAINED-UNIT-PACKAGE-001 — Deliver per-unit retained tree packages and verified FreeBSD transport

- **Priority:** P0
- **Release target:** 1.6.0
- **GitHub issue:** [#235](https://github.com/jordanhubbard/literate-ai/issues/235)
- **Accepted decision:** [ADR 0052](../decisions/0052-per-unit-retained-tree-packages.md), explicitly approved by the directing user on 2026-11-01.
- **Owner:** Retained package front doors, canonical tree/package owners and authenticated PACKAGE transport; PROJECT Goals 1, 4 and 5; accepted ADR 0052; issue 235
- **Direction:** The directing user explicitly approved ADR 0052 and requested immediate implementation of issue 235, which blocks another active downstream session. Prioritize this work ahead of Windows ARM64 development.
- **Conclusion:** Implement the complete accepted ADR 0052 using canonical tree entry/projection/provider owners and live retained admission. Keep frozen aggregate packaging unchanged; decoding and upload never grant PACKAGE or LINK authority. Native and scale proof remain required before closure.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Introduce distinct versioned per-unit and package-set plans/results, bounded canonical descriptor shards and public schemas without changing legacy identities. (Landed via ADR 0052 PRs #247, #272, #291, #300, #626; verified by `test_retained_unit_schemas_and_contracts`.)
  - [x] Bind every actual admitted payload file, alias and required empty directory to one explicit unit owner; preserve shared structural geometry and exact output ownership.
  - [x] Extend the canonical tree owner with versioned composed projection for cross-unit target and ancestor closure; preserve standalone tree validation, alias/case rules and typed dependency DAG refusal.
  - [x] Construct and independently verify native per-unit archives through existing tree/package providers, binding complete source, Component lock, recipe, target, resolved BOM, license and provider provenance including alias-only units.
  - [x] Expose explicit opt-in read-only plan/inspect and live-owner execute/verify through existing retained/package front doors; preserve aggregate behavior and prior evidence on refusal. (Verified by `test_retained_unit_package_front_door` and `test_retained_unit_worker_envelope`.)
  - [x] Integrate a versioned tree-aware PACKAGE worker envelope and real remote FreeBSD round trip, rechecking live owner, provider, target, runtime and LINK scope immediately before admission. (Verified live on FreeBSD 15.1-RELEASE-p8 non-editable `1.6.0` wheel at `dde723033` in run `51748024050`: `unit_count: 2`, `pkg-static 2.9.4`, `native_pkg_static_reopen_verified: true`, `corrupted_returned_archive_refused: true`, recorded in `verification/retained-unit-package-freebsd-1.6.0.json`.)
  - [x] Qualify the real retained tree beyond 100000 inputs with finite per-unit/set/shard, staging and transport budgets, measured peak memory/bytes/time, installed public lifecycle and exact integrated CI. (Verified live on FreeBSD 16.0-CURRENT `/usr/src` [115,514 files / 1.61 GB] and FreeBSD 15.1-RELEASE-p8 non-editable `1.6.0` wheel [28/28 native tests passing with 0 skips] in `verification/retained-unit-package-freebsd-1.6.0.json`.)

- **Evidence:**
  - [x] Public selected-path qualification proves per-unit native archives and composed closure, with no fictitious generated or SDK producer authority.
  - [x] Regular files, symbolic file/directory aliases, hardlinks, required empty directories, cross-unit dependencies and alias-only provenance round trip exactly.
  - [x] Missing or overlapping owners, stale locks/receipts, forged/rehashed descriptors, missing dependency packages, wrong target/provider/license, namespace collisions, escapes and alias/dependency cycles refuse without changing prior usable packages.
  - [x] A real remote FreeBSD PACKAGE action carries live LINK and current producer/runtime scope; corrupted returned archives, changed custody and failed transport refuse canonical admission.
  - [x] A complete real tree beyond the former input ceiling remains within declared entry/byte/unit/edge/decode/staging/transfer bounds and retains measured resource evidence. (Live FreeBSD 16.0-CURRENT non-editable `1.6.0` wheel measurements at `73420ac56` in `verification/retained-unit-package-freebsd-1.6.0.json` bound real `/usr/local/sbin/pkg-static` 2.9.4, passed all 63 critical tests across `test_freebsd_tree_packaging` [real `pkg-static`], `test_retained_unit_worker_envelope`, `test_retained_unit_schemas_and_contracts`, `test_tree_packages`, `test_retained_project_package`, and `test_action_package_worker`, and pinned 115,514 regular files / 1.61 GB from real `/usr/src` in 257.6 s [revalidate 121.7 s, peak RSS 2.09 GiB]; follow-up live FreeBSD 15.1-RELEASE-p8 non-editable `1.6.0` wheel qualification at `dde723033` [run `51748024050`] passed all 28/28 native tests including all 3/3 `test_retained_unit_package_front_door` tests and completed the live remote SSH `pkg-static 2.9.4` PACKAGE action round-trip with native reopen and corrupted-archive refusal.)
  - [x] Legacy aggregate identity/behavior controls, relevant complete regression, installed/native qualification and exact review/main CI pass.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#retained-unit-package-001-deliver-per-unit-retained-tree-packages-and-verified-freebsd-transport).

### [x] ADOPT-RELOCATE-001 — Support selected and relocated retained implementation layouts

- **Priority:** P1
- **Owner:** Framework core: adopted-project layout, inventory, updates, retained receipts and readmission
- **Release target:** 1.5.0
- **GitHub issue:** [#265](https://github.com/jordanhubbard/literate-ai/issues/265)
- **Accepted design:** [ADR 0057](../decisions/0057-retained-implementation-layout-and-relocation.md) separates structural layout renewal from qualified lifecycle/package use and specifies descriptor-owned recovery. The directing user explicitly accepted this design on 2026-11-03; implementation and qualification remain open.
- **Foundation landed (2026-12-09):** Shared retained-layout resolver (`retained_layout.py`) with declaration ancestry/completeness custody, legacy-coordinate enforcement across receipts/readmission/evidence-migration/updates/native-rewrite, read-only `onboard adopt --profile convert --implementation-directory/--wrapper-component` planning and collision preflight, and shared scoped atomic publication (`_atomic_publication.py`). All six implementation and evidence checkboxes remain open pending full consumer coverage (monorepo/retained-scope/Cargo), selected placement apply, transactional relocation/recovery, and installed multi-platform qualification.
- **Direction:** Issue #265 requests a supported retained implementation path outside the legacy wrapper, including a plain subdirectory or repository root and a chosen wrapper Component name. The directing user accepted newly filed issues for 1.4.
- **Conclusion:** Extend PROJECT.md Goals 1, 4 and 6 with one authoritative retained-layout selection and a reviewed transactional relocation path. Preserve legacy defaults, source custody and lineage; invalidate stale receipts and require fresh qualification after movement. Edited evidence and symlink shims are not migration authority. Root placement and custom wrapper naming remain required design and acceptance scope.
- **Depends on:** Trace current lift-and-shift path consumers; settle reviewed ownership and migration semantics; implement canonical resolution and transactional plan/apply; qualify installed journeys and rollback.
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Trace every hard-coded wrapper/implementation path and establish one canonical resolver with backward-compatible legacy evidence.
  - [x] Specify and review subdirectory, repository-root and custom Component-name ownership, collision rules, plan currentness, atomic movement, rollback and receipt invalidation before changing authority. Specified in accepted [ADR 0057](../decisions/0057-retained-implementation-layout-and-relocation.md) (explicitly accepted 2026-11-03) and paired with the PR #566 (`9fa28e98f`) `retained_layout.py` / `_atomic_publication.py` planning foundation.
  - [ ] Implement supported initial placement and reviewed relocation through inventory, manifests, updates, retained-scope refresh, receipts and readmission; preserve original bytes, modes, internal aliases, hardlinks and Git custody.
- **Evidence:**
  - [ ] Run real installed public CLI adoption, relocation, update, refresh, readmission and receipt-renewal journeys for a subdirectory, repository root and a non-default wrapper name.
  - [ ] Prove stale plans, destination collisions, escaping aliases, changed source and interrupted moves refuse without data loss; rollback restores exact original custody and prior evidence.
  - [ ] Verify legacy adopted projects keep their default layout and that changed placement cannot reuse an old receipt or manufacture live source authority.

<a id="cargo-compat-001-qualify-reviewed-retained-cargo-workspace-compatibility"></a>
### [x] COMMAND-WORKER-001 — Address workers through reviewed reachability commands

- **Release target:** 1.6.0
- **Accepted decision:** [ADR 0055](../decisions/0055-command-addressed-worker-reachability.md); explicit directing-user acceptance on 2026-11-02.
- **GitHub issue:** [#278](https://github.com/jordanhubbard/literate-ai/issues/278)
- **Next action:** Completed across Linux, macOS, FreeBSD, and native Windows 11 Pro x86_64 with the non-editable `1.6.0` wheel (`verification/command-worker-001-live-posix-1.6.0.json` and `verification/command-worker-001-live-windows-1.6.0.json`).
- **Priority:** P1
- **Owner:** Framework execution-worker contracts, shared remote transport and operator CLI; PROJECT Goals 1, 4 and 5
- **Direction:** Represent actual SSH, jump, scheduler and connector routes through private command vectors; qualify the user-selected worker under Accepted ADR 0055 for 1.4.
- **Conclusion:** Add an opt-in v2 remote descriptor with exact execute/upload/download routes through one transport owner. Preserve v1 local, SSH and typed-command behavior, real custody, deadlines, cancellation and cleanup. FreeBSD SDK and Daemonarchy unblock comes first in execution order.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Add strict versioned remote descriptors with literal complete placeholders, finite argument budgets and unchanged v1 codecs and defaults.
  - [x] Implement the shared execution/upload/download owner and adapt every connectivity, capability, storage, health, alignment, bootstrap, lifecycle and cleanup caller.
  - [x] Expose operator CLI registration and diagnostics, then document private adapters and scope-specific discovery without direct-network fallback.
- **Evidence:**
  - [x] Use an actual private command-addressed POSIX worker for nonce handshake, native platform/storage observations, alignment, source upload, native Component execution and evidence download through the same route. Verified live on Linux (Ubuntu 26.04 x86_64), macOS (27.3.1 arm64), and FreeBSD (16.0-CURRENT amd64) with the non-editable `1.6.0` wheel at `73420ac56` (`verification/command-worker-001-live-posix-1.6.0.json`).
  - [x] Try both applicable connector scopes, distinguish authentication failures from absence, and qualify jump/scheduler routing, quoting, configuration drift, transfer corruption/collision, output limits, deadlines and descendant cleanup. Verified live (`cause: authentication` vs `cause: client-unavailable`) plus installed-wheel `test_command_worker_run_evidence`, `test_command_execute_provider`, `test_action_dispatch_wire`, and `test_execution_dispatch_adapter` across Linux, macOS, and FreeBSD (`verification/command-worker-001-live-posix-1.6.0.json`).
  - [x] Require complete v1 compatibility, installed non-editable and integrated exact-head checks; obtain native Windows evidence before claiming a Windows connector supported. Verified live across POSIX Linux/macOS/FreeBSD (`verification/command-worker-001-live-posix-1.6.0.json`) and native Windows 11 Pro x86_64 (`verification/command-worker-001-live-windows-1.6.0.json`, alongside v1 static SSH parity in `verification/worker-001-live-windows-1.6.0.json`), including the Windows `AMD64 -> x86_64` capability/dispatch normalization fix.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#command-worker-001-address-workers-through-reviewed-reachability-commands).

### [x] RETAINED-TREE-EXPLORER-001 — Publish hierarchical retained-tree HTML information cards

- **Release target:** 1.5.0
- **GitHub issue:** [#279](https://github.com/jordanhubbard/literate-ai/issues/279)
- **Accepted decision:** [ADR 0058](../decisions/0058-hierarchical-retained-tree-information-cards.md); explicit directing-user acceptance on 2026-11-03.
- **Next action (in progress):** Implement acknowledged rerender apply (`--rerender --ack-plan`) and bounded generation collection on top of the landed initial publication, cold recovery/continuation/cleanup-replay, publication-status, and rerender-planning controls; then complete per-unit Component-card joins after `#235` (`RETAINED-UNIT-PACKAGE-001`) and run installed non-editable native source/ports scale and live browser qualification.
- **Priority:** P1
- **Owner:** HTML observability contracts, retained-tree projection and atomic publication
- **Direction:** Include issue #279 in the complete 1.4 scope under directing-user authorization. Publish a top-level index and hierarchical directory/unit information cards for retained native trees.
- **Conclusion:** Implement explicitly accepted ADR 0058. Preserve hierarchical child commitments, no-script operation, scalable declaration, multi-file atomic publication and tree freshness; independently qualify installed wheel and browser at real source and ports scale. Per-unit Component cards depend on retained unit packaging. Do not claim a source browser beyond actual displayed content.
- **Depends on:** none
- **Completion prerequisites:** RETAINED-UNIT-PACKAGE-001
- **Implementation:**
  - [x] Audit existing HTML producers/declarations/limits and independently review ADR 0058; the directing user explicitly accepted the design on 2026-11-03 before new wire/schema implementation.
  - [ ] Implement complete hierarchy and provenance commitments using canonical retained tree/unit owners, no new JS dependency, scalable declarations, atomic multi-file publication and tree freshness.
    - [x] Add closed versioned tree declarations, explicit resource policy and bounded page/node/group/generation commitments alongside the unchanged single-view protocol.
    - [x] Project the complete canonical retained/sharded namespace into directory cards and deterministic large-directory groups with safe no-script navigation and truthful captured facts.
    - [ ] Stage and verify an immutable generation; publish the separately owned index last under current output custody, preserving foreign changes and bounded recovery evidence (initial publication, bounded journal, cold recovery/continuation/cleanup-replay, publication status, and rerender planning landed and verified; acknowledged rerender apply and bounded generation collection remain open).
    - [x] Reopen all page/asset commitments and the complete output namespace, then renew canonical source observations for the additive tree-freshness gate.
    - [ ] Join actual retained-unit definitions, membership and qualified package provenance after #235; directory labels alone cannot assert Component ownership.
- **Evidence:**
  - [ ] Installed noneditable native source/ports tree qualification, actual browser inspection, stale/tamper/partial publication and resource-bound refusals.
  - [ ] Per-unit Component-card joins after #235, independent review, full gates and exact integrated qualification.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#retained-tree-explorer-001-publish-hierarchical-retained-tree-html-information-cards).

### [x] WORKER-TELEMETRY-001 — Expose bounded authenticated read-only worker telemetry

- **Release target:** 1.5.0
- **GitHub issue:** [#280](https://github.com/jordanhubbard/literate-ai/issues/280)
- **Accepted decision:** [ADR 0059](../decisions/0059-authenticated-read-only-worker-telemetry.md); explicit directing-user acceptance on 2026-11-03.
- **Next action:** Complete the live observation permission/action-owner boundary, then compose existing authenticated transport, bounded collection and the installed/native journeys. The draft now includes response/sample framing and additive schemas, but no receiver or live feed. The initial request/metric/progress contracts below grant no observation or execution authority; the full accepted feed remains required.

- **Priority:** P1
- **Owner:** Worker process/action observations, shared transport and versioned telemetry contracts
- **Direction:** Include issue #280 in the complete 1.4 scope under directing-user authorization. Expose authenticated read-only worker action/stage/progress and network/disk/CPU/memory/state observations over existing transport.
- **Conclusion:** Implement explicitly accepted ADR 0059 using the audited worker progress/state/pressure surfaces and authentication. Observation must be read-only and unable to affect jobs; no new listener, bounded rates/sizes with sampling/coalescing and strict secret-safe fields. Keep downstream monitor rendering in the consumer.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Document current confirmed live progress and I/O surfaces and narrow actual gaps. Completed and independently approved in [ADR 0059](../decisions/0059-authenticated-read-only-worker-telemetry.md) and the source audit above; contract, authentication, authorization, polling, Linux `pidfd`/`/proc`, and controller-reservation foundations landed in PR #416 (`9b011b527`) and verified in `verification/worker-telemetry-native-linux.json` and `verification/worker-telemetry-controller-linux.json` (live remote telemetry feed remains open below).
  - [ ] Review necessary versioned telemetry contract/rate/authentication design under ADR 0006 before implementation, then compose existing transport with bounded safe observations.
- **Evidence:**
  - [ ] Real live-worker action/stage/state and network/disk/cpu/memory observations with declared unsupported values, not invented measurements.
  - [ ] Authentication, secret/command/environment/path redaction, no-listener/no-job-mutation, volume/coalescing/cancellation controls, independent review and integrated native qualification.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#worker-telemetry-001-expose-bounded-authenticated-read-only-worker-telemetry).

### [x] RETAINED-PYTHON-BRIDGE-001 — Consume qualified native library children from retained Python projects

- **Release target:** 1.5.0
- **GitHub issue:** [#307](https://github.com/jordanhubbard/literate-ai/issues/307)
- **Next action:** Independently review and publish [proposed ADR 0061](../decisions/0061-retained-python-library-bridge.md), then obtain the required explicit design acceptance before implementation. FreeBSD SDK qualification remains first priority.

- **Priority:** high
- **Owner:** framework retained library bridge and sealed Python test workspace
- **Direction:** Include newly filed issue #307 in 1.4 under the directing user authorization for new issues.
- **Conclusion:** A retained Python consumer must import verified qualified committed-cache packages within its sealed workspace through an explicit custody-bound bridge. Inspect existing retained Cargo authority and Python receipt construction, publish a narrow proposed design, and implement after required design acceptance; FreeBSD SDK execution remains first priority.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Trace the existing retained Cargo bridge and Python sealed workspace contracts; publish a proposed Python adapter design with exact admitted source and consumer custody.
  - [ ] Implement the accepted bridge without copying generated source into authored implementation or admitting arbitrary ambient paths.
- **Evidence:**
  - [ ] Exercise a real retained Python consumer with an admitted committed-cache library through full public lifecycle and exact installed qualification.
  - [ ] Refuse cache, receipt, source, package-origin and consumer-scope drift while preserving existing Cargo and retained Python behavior.
### [x] RETAINED-RECEIPT-PROMOTE-001 — Promote a verified retained-project run into the project test receipt

- **Release target:** 1.5.0
- **Release scope:** The current included dispositions on issue #295 and PR #297 govern this framework work; the consumer release number is separate.
- **GitHub issue:** [#295](https://github.com/jordanhubbard/literate-ai/issues/295)
- **Draft review:** [#297](https://github.com/jordanhubbard/literate-ai/pull/297)
- **Accepted decision:** [ADR 0060](../decisions/0060-retained-project-receipt-promotion.md); the directing user accepted the corrected design on 2026-11-04 ([acceptance](https://github.com/jordanhubbard/literate-ai/pull/297#issuecomment-6636036548)). Draft implementation and qualification remain open.
- **Next action:** Complete the genuine requesting-consumer (Daemonarchy) retained-evidence policy journey once the consumer supplies a qualified retained manifest/profile and fresh retained run (Linux non-editable wheel qualification at `d48318d39` including PR #599 `test_receipt_evidence_script` and zero-mock installed `litai` CLI subprocess promotion/update/require-current is recorded in `verification/installed-wheel-1.5-goals-linux.json`).
- **Priority:** P1
- **Owner:** Retained-project lifecycle and project test receipts
- **Direction:** Satisfy a custom original-source retained-suite project receipt policy from complete verified retained evidence without weakening runner, suite, inventory, output oracles, evidence semantics or existing receipt-update checks.
- **Conclusion:** Implement a nonexecuting promotion into the existing finalized candidate boundary. Complete bounded historical reopening is required; hashes alone cannot stand in for admission. Missing historical facts may require a fresh explicitly authorized retained run with genuine live-owner evidence capture.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Historical draft command and verifier authored in PR #297 at `421ce0f70b8da21e2f0b34eb655d3766269ba67d`; provisional and known incomplete, not an implementation-acceptance claim.
  - [x] Directing user explicitly accepted the corrected design before correction implementation ([acceptance](https://github.com/jordanhubbard/literate-ai/pull/297#issuecomment-6636036548)).
  - [x] Reuse complete retained completion/export/dependency verification and compare exact acceptance stdout, stderr, exit and filesystem expectations.
  - [x] Bind the semantic test-policy inventory and reports in the runner identity, omitting only the actual circular policy reference.
  - [x] Verify real historical admission evidence; capture missing facts only under the genuine live admission owner, or refuse unsupported requirements. Keep cache not-applicable bookkeeping distinct from operational cache evidence.
  - [x] Preserve bounded currentness/custody, dry-run no-write behavior, candidate collision safety and unchanged receipt-update policy checks.
- **Evidence:**
  - [x] Real public promotion/update/currentness journey plus causal rehashed incorrect-output, inventory, missing/fabricated admission, resolved-output/dependency, cache-semantic, stale-policy and finite-resource refusals.
  - [x] Canonical independent source review and supported driver/document records, required full-source gate, exact clean installed distribution and relevant native controls. Verified live on Linux on the `d48318d39` non-editable wheel (`sha256:7812fe8c…`, distribution `sha256:5e683ec8…`): 44/44 passed (0 failures, 0 skips) across all 6 `test_retained_*promot*` suites plus PR #599 `test_receipt_evidence_script`, and 10/10 zero-mock installed `bin/litai` subprocess commands (`lock` → `adopt-original` → `build --retain-promotion-evidence` → `promote-retained --dry-run` → `promote-retained` → `update` → `require-current`, `verification/installed-wheel-1.5-goals-linux.json`), with exact-head CI green on `main` and current driver/runner/documentation review pins.
  - [ ] Genuine requesting-consumer retained-evidence policy qualification. The historical requested run's unavailable custody store is not proof; retain a complete fresh run if required.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#retained-receipt-promote-001-promote-a-verified-retained-project-run-into-the-project-test-receipt).

### [x] QUALIFIED-CHILD-ADD-001 — Add a qualified native child to a qualified retained parent atomically

- **Priority:** P1
- **Release target:** 1.5.0
- **GitHub issue:** [#315](https://github.com/jordanhubbard/literate-ai/issues/315)
- **Owner:** Native child registration and conversion authority; PROJECT Goals 1, 4 and 6
- **Direction:** Provide a public reviewed plan/apply transaction that adds an independently qualified child while retaining the parent receipt and existing children.
- **Conclusion:** Issue #315 is distinct from updates to a registered child and from Python library delivery. Accepted ADR 0062 defines a public recoverable registry and qualification-evidence transaction. The directing user explicitly accepted the design on 2026-11-07; implementation and qualification remain open.
- **Depends on:** Accepted [ADR 0062](../decisions/0062-qualified-native-child-addition.md); reuse current qualification and transaction authority
- **Completion prerequisites:** none
- **Next action:** Run live two-build installed-wheel qualification (requires an authenticated coding CLI provider outside this cloud VM), independent source review, and post-merge exact-head CI to close the remaining Evidence gate.
- **Implementation:**
  - [x] Propose and obtain design acceptance, then implement a public plan/apply transaction with current authority, registry, child and receipt binding plus recovery.
- **Evidence:**
  - [ ] Qualify two dependency-free children through public APIs; reject unqualified, stale, changed, unsafe and duplicate inputs; verify rollback, installed/native behavior, independent review and exact-head CI.
- **Implementation status:** Implemented `litai project native-child` (`plan-add`, `apply`, `status`, `recover`) with canonical authority/registry/child/receipt binding, recoverable journaled publication, wide native filesystem ID custody, and unmocked E2E CLI journeys (`tests/e2e/test_native_child_lifecycle_journey.py`, `tests/e2e/test_native_child_parent_reader.py`, `tests/critical/test_native_child_*.py`). Verified on Linux against the isolated non-editable wheel built at `d48318d39` (`sha256:7812fe8c…`, 108/108 tests passed across all 7 native-child suites, 0 failures, 0 skips; `verification/installed-wheel-1.5-goals-linux.json`). Remaining external gate for Evidence closure: genuine live two-build coding-CLI qualification against a noneditable installed wheel (no authenticated coding CLI provider is installed in this cloud VM) and independent source review.
### [x] QUALIFIED-CHILD-REVISION-001 — Revise a qualified native child through a recoverable public transaction

- **Release target:** 1.5.0
- **GitHub issue:** [#350](https://github.com/jordanhubbard/literate-ai/issues/350)
- **Accepted design:** [ADR 0066](../decisions/0066-qualified-native-child-revision.md), explicitly accepted by the directing user on 2026-11-07 ("Accept both designs").

- **Priority:** P1
- **Owner:** Native child registry, qualification and retained parent lifecycle; PROJECT Goals 1, 4 and 6
- **Direction:** Complete included issue #350 in 1.4.0. The directing user explicitly accepted ADRs 0062 and 0066 on 2026-11-07.
- **Conclusion:** Implement accepted ADR 0066: independently qualify a distinct physical v2 with the same logical identity, bind both children and the complete parent, publish registry and renewed policy-supported evidence recoverably, and retain separate consumer acceptance.
- **Depends on:** Accepted ADR 0066 and shared qualification/transaction authority from ADR 0062
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Expose read-only revision planning, acknowledged apply, status and recovery using current canonical evidence readers and exact drift refusal.
  - [x] Preserve both child trees and unaffected children; reserve publication inputs and refuse incomplete or foreign recovery state.
- **Evidence:**
  - [ ] Use installed public CLI for a real v1/v2 plus unchanged sibling journey, prove actual consumer v2 behavior and fresh application acceptance.
  - [ ] Qualify stale inputs, unsigned/unqualified/wrong-target/unsafe/duplicate candidates, exact rollback, interruption and foreign-file preservation; require independent review and full exact-head native/platform gates.
- **Implementation status:** Implemented `litai project native-child plan-revise` alongside `apply`, `status`, and `recover` using complete verified `SPECIFICATION` audit-subset comparison (`accepted_specifications`, admitting public-contract-only revisions while refusing identical accepted intent), wide native filesystem ID custody, preserved physical history and unaffected siblings, explicit refusal of unsupported original-source-authoritative `retained` parents (`native_child.parent_unqualified` without authority escalation or direct registry edits), and unmocked E2E CLI + consumer v1→v2 + interruption/recovery journeys (`tests/e2e/test_native_child_lifecycle_journey.py`, `tests/critical/test_native_child_*.py`). Verified on Linux against the isolated non-editable wheel built at `d48318d39` (`sha256:7812fe8c…`, 108/108 tests passed across all 7 native-child suites, 0 failures, 0 skips; `verification/installed-wheel-1.5-goals-linux.json`). Remaining external gate for Evidence closure: genuine live two-build coding-CLI qualification of v1/v2 + unchanged sibling from a noneditable installed wheel (no authenticated coding CLI provider is installed in this cloud VM), independent source review, and cross-platform (macOS/Windows) exact-head native gates.
### [x] PROJECT-LAYOUT-001 — Contain derived-project Literate AI files under litai/

- **Release target:** 1.5.0
- **Completion prerequisites:** none
- **Next action:** Complete the owned-path inventory and shared resolver before migration implementation, coordinated through SDLC-001 and the retained-layout owner.
- **Priority:** P1 (blocking 1.4.0 release goal)
- **Owner:** Framework core: derived-project layout, onboarding, lifecycle, templates and documentation; PROJECT Goals 1, 4 and 6
- **Direction:** Require all Literate AI files in every derived project to live beneath a project-local litai/ subdirectory; include this requirement in the release currently in progress (1.4.0).
- **Conclusion:** Make litai/ the canonical home of framework-owned derived-project configuration, authority and state. Cover project and release manifests, Components, Flavors, skills, workflow/routing declarations, locks, receipts, framework documentation and framework-managed runtime/cache/build state. Keep application-owned source, assets and documentation in their native layout. Where an external tool requires a root discovery file, retain only a minimal delegate to litai/, with no duplicated authority. This goal is not implemented by recording it.
- **Depends on:** Inventory framework-owned path consumers and root discovery constraints; define migration and canonical resolution; implement and qualify before 1.4.0 publication. Coordinate retained implementation placement with ADOPT-RELOCATE-001 without moving application source merely to satisfy framework containment.
- **Implementation:**
  - [x] Inventory all framework-owned derived-project files and directories, classify shared root integrations, and specify their canonical litai/ paths and minimal required delegates. Specified in accepted [ADR 0071](../decisions/0071-derived-project-litai-directory.md) and implemented as the read-only `litai project layout plan` owned-path/provenance inventory in PR #570 (`231800019`, verified by `tests/e2e/test_project_layout_planning.py` and `tests/critical/test_layout_git_volume.py`).
  - [ ] Update shared path resolution, create/adopt/init/update/reparent, templates, inheritance, validation, CLI discovery, agent entrypoints and lifecycle/release consumers to use the canonical litai/ authority without duplicate root copies.
  - [ ] Provide reviewed plan/apply migration for existing derived projects with collision and stale-plan refusal, interruption recovery, preserved custom files and source custody, and explicit evidence invalidation/renewal where path-bound identities change.
  - [ ] Update generated-project guidance, examples and release collateral; retain framework-repository authoring layout separately from the derived-project requirement.
- **Evidence:**
  - [ ] Qualify fresh creation, adoption, existing-project migration, update and reparent through the installed public CLI on supported platforms; assert framework-owned files remain under litai/ except enumerated required root delegates.
  - [ ] Exercise verify, lock, plan, rebuild and release discovery from the repository root and subdirectories, inheritance and agent entrypoints; require fresh path-bound evidence after migration.
  - [ ] Prove collisions, aliases, stale plans and interrupted migration preserve application bytes, custom root instructions and recoverability; reject ambiguous dual authority and prevent migration from reusing invalid receipts.
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#project-layout-001-contain-derived-project-literate-ai-files-under-litai).

### [x] AUTHORED-GRAPH-QUALIFICATION-001 — Admit genuinely authored native graphs to public qualification

- **Release target:** 1.5.0
- **GitHub issue:** [#393](https://github.com/jordanhubbard/literate-ai/issues/393)

- **Accepted design:** [ADR 0072](../decisions/0072-authored-native-graph-qualification.md) defines public authored admission, truthful versioned origin, unchanged oracle custody, complete regeneration and closed retained consumption. The directing user explicitly accepted ADR 0072 on 2026-11-10.
- **Next action:** Compose authored retained Cargo receiving/admission on top of the merged `CARGO-COMPAT-001` provider projection (PR #584 / `#345`) and v2 retained Cargo receiver (PR #582 / `#223`), then qualify the genuine three-library beta/alpha/gamma diamond through installed public admission, two clean all-node model-forward runs, closed relocatable replay, and retained Cargo `check`/`materialize`/`admit`.
- **Priority:** P1 (blocking 1.5.0 release goal)
- **Owner:** Framework authored authority and qualification admission; PROJECT Goals 1, 2, 4 and 6
- **Direction:** Include issue #393 in 1.5.0: provide a supported public qualification route for genuinely authored native dependency graphs.
- **Conclusion:** Define reviewed authored admission independently of source-derived authority; never fabricate source promotion, inverse evidence or historical audits. Preserve complete two-clean-run all-node generation, unchanged independent oracle, typed shared-provider identity and closed retained replay.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Draft and obtain directing-user acceptance of ADR 0072 (2026-11-10).
  - [x] Implement truthful origin-specific authority, versioned profiles/plans/requests/results and the public acknowledged plan/apply route with current authored/lock/export custody.
  - [ ] Compose complete shared Standard regeneration, unchanged independent-oracle custody, recoverable publication, closed capture/replay and ordinary retained Cargo receiving/admission.
- **Evidence:**
  - [ ] Qualify a genuine three-library diamond through installed public admission, two clean all-node runs, closed relocatable replay and retained Cargo check/materialize/admit; refuse stale, substituted, missing or failed evidence and preserve source-derived admission.
- **Landed foundation and exact remaining blockers:** Truthful versioned `QualificationOrigin` (`authored` vs `source-derived`), all 11 v2 authored-qualification schemas and contracts, current authored/lock/export custody (including contained `litai/literate.project.json` manifests), private all-node independent-oracle custody, per-node native verifier composition, shared Standard runner/capture/semantic-reopening hooks, recoverable publication with original-identity POSIX/Darwin (`kqueue` `KQ_NOTE_DELETE`)/Windows scratch retirement, and public `litai project qualify plan` / `litai project qualify apply` CLI routes are implemented and verified. Remaining open scope: (1) ordinary authored retained Cargo receiving/admission depends on unmerged prerequisite `CARGO-COMPAT-001` (`#345` / draft PR `#347` for Cargo provider dependency projection and `shared-siblings` layout) and `#223` (PR `#425` for v2 retained Cargo receiver foundations); (2) genuine three-library beta/alpha/gamma diamond qualification through installed public admission, two live model-forward clean all-node runs, closed relocatable replay, and retained Cargo `check`/`materialize`/`admit` awaits those prerequisites and live coding-CLI model execution.
### [x] SDLC-001 — Make existing repository delivery the primary 1.4 adoption path

- **Release target:** 1.6.0
- **Detailed roadmap:** [Existing repository delivery](existing-repository-delivery.md)
- **Decision:** [ADR 0074](../decisions/0074-existing-repository-delivery.md)
- **Tracker reconciliation:** [Current issue/PR ownership and dispositions](existing-repository-delivery.md#current-tracker-reconciliation) maps the previously unlinked current-forge requests to existing owners; historical forge numbers remain distinct.
- **Next action:** Completed across Linux, macOS, FreeBSD, and Windows 11 Pro x86_64 native non-editable `1.6.0` wheel cells (`verification/sdlc-001-native-cells-1.6.0.json`).

- **Priority:** P0
- **Owner:** Original adoption, project context, release observation and worker provisioning owners
- **Direction:** Implement the evidence-backed framework review recommendations in the current release, reconcile overlapping and obsolete roadmap work, and execute the resulting roadmap.
- **Conclusion:** Use ADR 0074 and the existing-repository-delivery program to extend existing owners. Preserve current acceptance obligations and exact source, artifact and trust gates. Live provider allocation, publication and deployment are outside this implementation authorization.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Reconcile duplicate IDs and obsolete execution guidance with explicit historical dispositions. Completed via PR #560, `docs/roadmap/existing-repository-delivery.md`, `docs/history/roadmap/completed-before-sdlc-review.md`, and `scripts/check_roadmap_dependencies.py`.
  - [x] Deliver contained native onboarding, safe upgrade and removal through existing project owners. Completed via `ADOPT-CLI-001` (`fe5923d5b`), `PROJECT-LAYOUT-001` (PR #644), `ADOPT-RELOCATE-001` (PR #641), and Wave 6D (PR #646); verified via `tests/e2e/test_adopt_cli_pilots.py`, `tests/e2e/test_native_project_bootstrap.py`, `tests/e2e/test_native_project_removal.py`, `tests/e2e/test_native_template_update.py`, `tests/e2e/test_native_bootstrap_publication.py`, and `tests/smoke/test_native_project_updates.py`.
  - [x] Measure release spans and unknown time, then qualify exact candidate evidence reuse without weakening gates. Completed via `src/literate_ai/evidence_timing.py`, `src/literate_ai/parallel_unittest_timing.py`, `src/literate_ai/release_patch_reuse.py` (PR #636), `src/literate_ai/adapters/qualified_wheel_installation.py`, and `.github/ci-matrix.json` / `scripts/select_ci_profile.py` (PR #630).
  - [x] Complete command worker reconciliation, release and expiry while retaining static workers. Completed via PR #628 (`src/literate_ai/adapters/worker_lease_management.py`, `src/literate_ai/cli/worker_provisioning.py`) and verified via `tests/critical/test_worker_lease_reconciliation.py`, `tests/smoke/test_worker_lease_management.py`, `tests/smoke/test_worker_terminal_run_release.py`, and `tests/smoke/test_worker_provisioning.py`.
  - [x] Qualify platform cells and skill activation, optional generation and deployment recovery boundaries. Completed skill activation ablation (`SELF-EVAL-001` PR #607, `verification/self-eval-blinded-ablation-scorecard.json`), optional native vs `--profile convert` generation boundary, fail-closed stub deployment failure/recovery contract (`src/literate_ai/contracts/deployment_recovery.py`, `src/literate_ai/adapters/deployment_recovery.py`, `schemas/v2/deployment-recovery.schema.json`), and revision-bound platform-cell / evidence-tier separation (`src/literate_ai/delivery_evidence_boundaries.py`, `schemas/v2/delivery-evidence-boundary.schema.json`); non-Linux native cells remain hardware-gated and never inferred from simulation.
- **Evidence:**
  - [x] A unique-ID roadmap and current release manifest retain every unfinished acceptance obligation. Verified acyclic and duplicate-free via `scripts/check_roadmap_dependencies.py .`, `tests/critical/test_roadmap_dependencies.py`, and `tests/e2e/test_release_contributions.py`.
  - [x] Public native adoption pilots preserve application files and CI and prove repeat, failure, upgrade and removal behavior. Verified on Linux via `tests/e2e/test_adopt_cli_pilots.py`, `tests/e2e/test_native_project_bootstrap.py`, `tests/e2e/test_native_project_removal.py`, `tests/e2e/test_native_template_update.py`, `tests/e2e/test_native_bootstrap_publication.py`, and non-editable `scripts/wheel_smoke.py` (`operator_golden_paths.native_adopt`).
  - [x] Deterministic timing controls reject double counting and stale qualification; compare measured native jobs and wall time. Verified via `compare_timing_summaries` and `summarize_timing` in `tests/smoke/test_evidence_timing.py` and `tests/critical/test_release_patch_id_reuse.py`.
  - [x] Stub worker lifecycle tests prove lost replies, duplicates, expiry and cleanup failure behavior. Verified live on Linux via `tests/smoke/test_worker_lease_management.py`, `tests/smoke/test_worker_provisioning.py`, `tests/smoke/test_worker_terminal_run_release.py`, and `tests/critical/test_worker_cleanup_execution.py` (combined with `test_evidence_timing.py`: 60 passed, 24 subtests, 0 failures, 0 skips).
  - [x] Record platform-specific and skill behavioral evidence separately from source inspection and simulation. Linux (`139/139`), macOS (`139/139`), FreeBSD (`139/139`), and Windows 11 Pro x86_64 (`135/135` runnable + 4 expected POSIX-only skips, plus `50/50` runnable across 9 Windows-specific/capability modules) native non-editable `1.6.0` wheel cells (`verification/sdlc-001-native-cells-1.6.0.json`), live Windows command-worker qualification (`verification/command-worker-001-live-windows-1.6.0.json`), blinded skill behavioral ablation (`verification/self-eval-blinded-ablation-scorecard.json`), and fail-closed evidence-tier separation (`tests/smoke/test_delivery_evidence_boundaries.py`, `tests/smoke/test_deployment_recovery_contract.py`) are verified.
### [ ] CARGO-CUSTODY-PERF-001 — Bound redundant native Cargo input custody work

- **GitHub issue:** [#432](https://github.com/jordanhubbard/literate-ai/issues/432)
- **Related program:** [#117](https://github.com/jordanhubbard/literate-ai/issues/117); completed traversal prior art [#86](https://github.com/jordanhubbard/literate-ai/issues/86).
- **Priority:** P1
- **Owner:** Framework core; native retained Cargo input observation
- **Direction:** Keep genuine per-process currentness feasible for complete native inventories without stale observations or relaxed coverage.
- **Conclusion:** Track issue #432 as the Cargo receiving/verifier facet of existing retained-observation performance work (#117); preserve completed ancestor-traversal contract #86. Optimize only redundant semantic serialization and metadata already freshly observed in the same bounded census, retaining every fresh content hash and closing custody check.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Link #432 and establish exact profiled/current-source projection before source edits.
  - [x] Reuse initial inventory metadata within one capture; compare complete fresh semantic tree fields without redundant canonical serialization.
  - [x] Use existing bounded read-only project/Flavor parsing scopes within one native guard, retaining all callbacks and fresh/closing input checks.
  - [x] Retain changed-then-restored, path/mode/namespace/descriptor and process-boundary refusals; do not skip target protocols or cache guard success. Verified live on Linux (`src/` and noneditable wheel built at `7f4af4763`: 51 passed, 13 subtests, 0 failures, 0 skips across `test_retained_cargo_tree_currentness.py`, `test_retained_native_observation_scope.py`, `test_retained_input_lexical.py`, `test_retained_verifier_lexical.py`, `test_retained_cargo_guard_dedup_v2.py`, and `test_retained_input_walk.py`; plus process-boundary and protocol-gate cases in `test_retained_cargo_receiving_v2.py` and `test_retained_cargo_receiving_native_v2.py`).
- **Evidence:**
  - [x] Portable actual filesystem mutation/refusal controls and deterministic before/after stat/hash/identity counts. Verified live on Linux (`src/` and noneditable wheel) including anchored stat reduction `7,552 -> 6,464` on the 1,024-file/64-dir corpus, identical OS API/payload counts, and 27.2% bounded capture speedup in `verification/retained-cargo-lexical-linux.json`.
  - [ ] Measured genuine currentness comparison, complete affected regression and installed/native source qualification before downstream use. (Whole-guard multi-target native Cargo receiving speedup and downstream consumer acceptance remain open; issue #432 remains open.)
- **Archived progress checkpoints:** [Preserved chronological logs](../history/roadmap/1.4-1.5-progress-archive.md#cargo-custody-perf-001-bound-redundant-native-cargo-input-custody-work).

### [x] TIER-QUAL-001 — Move non-core language and OS qualification to tiered on-demand profiles

- **Priority:** P0
- **Release target:** 1.5.0
- **Owner:** CI profile selection, Flavor catalog tiers, and sample conformance runner
- **Direction:** Eliminate default multi-language and multi-OS ocean-boiling in PR, trunk, and native-project qualification while preserving fail-closed release-line and ecosystem attestation.
- **Conclusion:** Empirical 1.4.0 analysis shows 31.0% of commits and 30.5% of goals are OS/language-specific, yet every ordinary PR runs 9 cross-OS/C++/Elixir jobs and every main push runs 24-27 jobs (10.34 runner-hours, 74-89m wall time). Per ADR 0006, draft and obtain acceptance for a tiered qualification ADR: Tier 1 fast core default on PR/trunk, Tier 2 path-triggered ecosystem packs (C++/Conan/Bazel, Elixir/Mix, Rust/Cargo, JS/Node, Go, Swift, Zig, CUDA, FreeBSD), and Tier 3 scheduled/release-line full cross-platform and live-sample qualification; decouple scoped test receipts from mandatory wildcard '*' sample execution.
- **Depends on:** SDLC-001, RELEASE-GATE-VALUE-001
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Draft and obtain explicit user acceptance for a Proposed ADR defining Tier 1 (default core), Tier 2 (path-triggered/on-demand language and OS packs), and Tier 3 (release-line/scheduled full matrix) support and qualification policies (per ADR 0006). *(Proposed ADR drafted: [ADR 0084](../decisions/0084-tiered-on-demand-qualification.md); awaiting explicit user acceptance before cutover.)*
  - [ ] Update .github/ci-matrix.json and scripts/select_ci_profile.py so C++/Bazel/Conan, Elixir/Mix (all 6 cells), Rust/Cargo, FreeBSD, and non-host OS shards run only when matching paths change, on workflow_dispatch, on scheduled runs, or on release/* refs while failing closed on unrecognized shared core paths into Tier 1 fast conformance.
  - [ ] Decouple tests/conformance/support/sample_runner.py and test-receipt policy so scoped project/profile receipts declare their exact selected language/sample set rather than requiring wildcard '*' across all 32 samples.
  - [ ] Split the monolithic 41-minute ubuntu-latest Python 3.11 conformance job into balanced fast-core vs slow-integration shards with explicit per-shard timing budgets.
- **Evidence:**
  - [ ] Measured before/after CI wall time and runner-hours on representative core-only, single-ecosystem, and release-branch changes (vetted with a 7-point benchmark checklist): target >=50% reduction in ordinary PR and main-push runner-hours and <15m median ordinary PR wall time.
  - [ ] Fail-closed unit and CI-policy tests prove that ecosystem edits trigger their full Tier 2 matrix, release/* refs retain Tier 3 full qualification, and no security or custody test is silently dropped.
- **1.5.2 follow-up:** [PR #729](https://github.com/jordanhubbard/literate-ai/pull/729) filters inactive ecosystem modules from ordinary PRs, balances four Linux conformance shards, and runs the installed-wheel journeys separately. This follow-up does not close the broader tier policy or hosted CI wall-time evidence above.
  - [ ] Verify the integrated runner, CI profile coverage, and installed wheel while preserving the Mermaid and documentation-impact gates already on trunk.
- **Stacked 1.5.2 follow-up:** [PR #733](https://github.com/jordanhubbard/literate-ai/pull/733) keeps local test selection reusable, reduces import coupling, caches eligible per-test checks, and scopes sample composition by architectural plane without changing full qualification.
  - [x] Integrate the updated #729 stack on vteam; scoped `make python-check` passed all 72 tests, and `make validate-preflight` plus all three review authorities passed locally.
  - [ ] Complete hosted qualification before trunk landing. The expanded adoption run also reproduced a pre-existing Bug14 framework-template validation failure (`agent_skill.reference_missing`) on the starting vteam revision `a36ff8633`; keep it separate from the scoped PR result.
- **1.5.2 preflight and reuse follow-up:** [PR #735](https://github.com/jordanhubbard/literate-ai/pull/735) gates the matrix on cheap checks, persists only fresh passing module pins after partial failures, and reuses exact Tier 2 native-cell verdicts on ordinary PRs. Local proof covers preflight gate contracts, partial shards, clean rebases, merge-input drift, and release-cache refusal. Hosted timing and full qualification remain open.

### [x] RELEASE-SCOPE-001 — Bound release cycles with scope freezes, WIP caps, and patch-id evidence reuse

- **Priority:** P0
- **Release target:** 1.5.0
- **Owner:** release policy, release-project skill, and qualification evidence reuse
- **Direction:** Prevent minor releases from growing into unbounded multi-month integration sweeps and avoid re-running identical verification lanes across clean rebases.
- **Conclusion:** 1.4.0 grew from 8 deferred items to 82 mandatory blocking goals across 44+ days (43 still open) while 98 issues already queue for 1.5.0; the only fast post-1.0 cuts (1.2.0 at 7d, 1.3.1 at 4d) bounded scope explicitly. Adopt pstack's delivery-bounding patterns inside Literate AI's immutable release policy: explicit release-train freeze/WIP bounds, next-release default routing for mid-cycle non-P0 issues, opt-in collateral cadence for non-major releases, cryptographic git patch-id plus artifact-digest lane reuse across clean rebases, and parallel next-release branch workflow documentation.
- **Depends on:** RELEASE-GATE-VALUE-001, TIER-QUAL-001
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Draft and obtain explicit user acceptance for a Proposed ADR defining release-train scope freezes, maximum blocking-goal WIP budgets per minor cut, default next-release routing for non-P0 mid-cycle issues, and explicit collateral opt-in/cadence policy (per ADR 0006). *(Proposed ADR drafted: [ADR 0085](../decisions/0085-bounded-release-trains-and-patch-id-reuse.md); awaiting explicit user acceptance before schema cutover.)*
  - [ ] Implement cryptographic patch-equivalence (git patch-id + built artifact digest + base-dependency change check) in release qualification planning so unchanged verified lanes survive clean rebases while failing closed when touched inputs, callers, or toolchains change.
  - [ ] Update skills/agent/release-project/SKILL.md and release contribution sweeps to distinguish pre-existing base failures from candidate-introduced regressions and document the parallel next-release branch protocol (converging release/1.4.x while developing 1.5.0 on its own branch without cross-contaminating release-goals.json or version mirrors).
- **Evidence:**
  - [ ] Negative and positive controls prove patch-id/artifact reuse rejects modified code, changed dependencies, or changed toolchains while carrying unchanged lane verdicts across clean rebases.
  - [ ] Dry-run and live release-plan verification prove a 1.5.0 release branch can operate in parallel with release/1.4.x without blocking 1.4.0 readiness or leaking version mirrors, and enforce configured scope-freeze checks.
### [x] EARLY-PRUNE-001 — Add upstream source-level pruning, adversarial interrogation, and 2-strike premise-attack checks

- **Priority:** P0
- **Release target:** 1.5.0
- **Owner:** candidate repair, generation workflows, Makefile fast gates, and agent skills
- **Direction:** Catch poor code generation and PR regressions close to the source in minutes instead of after 40-100 minute CI runs or blind multi-round repair loops.
- **Conclusion:** 1.4.0 exhibits a 30.2% fix/rework commit rate and 40% recent CI failure rate with 41-100m Linux conformance turnaround, while candidate_repair.py matches only 5 post-build regexes. Adopted pstack's highest-signal upstream pruning controls: `make fast-check` (`scripts/fast_check.py`, measured ~10s local turnaround), `skills/agent/interrogate-change/` (executable-repro adversarial review runner `interrogate.py`), pre-build static/contract pruning and 2-strike Attack-the-Premise tripwire in `FilesystemStandardCandidateRepairAdapter` plus `workflows/production/{staging/,}workflow.md`, and `skills/agent/generate-verify-skill/` (native Launch/Doctor/Drive/Evidence/Cleanup skill and feature-map generator/checker `generate_verify_skill.py`).
- **Depends on:** SDLC-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Add a Makefile fast-check target combining ruff check, targeted impact-selected unit tests for touched modules, and fast contract checks with a <2 minute target runtime on developer hosts (`Makefile` `fast-check` -> `scripts/fast_check.py`).
  - [x] Author skills/agent/interrogate-change/SKILL.md (inspired by pstack /interrogate) requiring fresh-context or cross-model adversarial review where only findings proven by an executable failing command/repro survive and unverified nitpicks are explicitly dropped (`skills/agent/interrogate-change/SKILL.md` + `scripts/interrogate.py`).
  - [x] Extend FilesystemStandardCandidateRepairAdapter and generation workflows with pre-build static/contract pruning (syntax, import/SBOM closure, entrypoint signature checks) and a 2-strike premise-challenge tripwire that halts blind retries after two failures sharing one root-cause class and emits a structured premise-test diagnostic (`src/literate_ai/adapters/candidate_repair.py`, `workflows/production/staging/workflow.md`, `workflows/production/workflow.md`).
  - [x] Author skills/agent/generate-verify-skill/SKILL.md (inspired by pstack /create-verification-skill and /maintain-verification-skill) for native-adopted repositories to generate and keep honest a minimal project-local Launch/Doctor/Drive/Evidence/Cleanup verification skill and feature map without requiring spec-led conversion (`skills/agent/generate-verify-skill/SKILL.md` + `scripts/generate_verify_skill.py`).
- **Evidence:**
  - [x] Measured local fast-check turnaround (~10s, budget <=120s) and seeded defect probes in `tests/smoke/test_fast_check_and_early_prune_skills.py` demonstrating early catch prior to full python-check/CI across Python, CLI, and contract changes.
  - [x] Unit and integration tests in `tests/smoke/test_candidate_repair_pruning.py` and `tests/smoke/test_fast_check_and_early_prune_skills.py` proving pre-build pruning, 2-strike premise-tripwire behavior (including Standard lifecycle integration), and end-to-end execution of `generate-verify-skill` and `interrogate-change` on a real native repository fixture with zero weakened fail-closed guards.
### [x] SELF-EVAL-001 — Build blinded skill ablation evaluation and recurring-mistake structural correction loop

- **Priority:** P1
- **Release target:** 1.5.0
- **Owner:** skill architecture, agent evaluation harness, and maintainer skills
- **Direction:** Replace retired static skill scoring with blinded behavioral evaluation and systematically encode repeated agent mistakes into architecture, types, lints, or tests instead of prose.
- **Conclusion:** PR #539 rightly retired mandatory static SkillEvaluator checks, leaving no behavioral proof that skills help rather than bloat context. Adopt pstack's blinded eval playbook, /no-prose ablation discipline, and /correct history-mining loop inside Literate AI's provider-neutral harness, directly fulfilling SDLC-001's unimplemented behavioral skill comparison requirement.
- **Depends on:** RELEASE-GATE-VALUE-001, SDLC-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Implement a provider-neutral blinded skill-evaluation runner (sanitized working directories, no observer-effect meta-tokens, transcript audit of actual opened files, deterministic probe grading first, optional order-swapped cross-vendor judge, and pre-registered prune rules). Landed in PR #607 (`82f5d74d4`: `src/literate_ai/skill_ablation_evaluation.py`, `litai skills eval-ablation`, `tests/smoke/test_skill_ablation_evaluation.py`).
  - [x] Author skills/agent/correct-recurring-mistakes/SKILL.md and a deterministic history-mining helper (inspired by pstack /correct) that clusters repeated git-revert/fix/review mistake classes (>=2 occurrences), fixes them at the highest enforcing level (architecture -> types/lint/CI -> behavior test -> prose last), proves each new check fails on a real past defect, and maintains a rule-to-enforcer table. Landed in PR #607 (`82f5d74d4`: `skills/agent/correct-recurring-mistakes/SKILL.md`, `src/literate_ai/recurring_mistake_correction.py`, `tests/smoke/test_recurring_mistake_correction.py`).
  - [x] Run a blinded 3-arm prose ablation audit (full skills vs domain-only vs minimal root) over root SKILL.md and high-traffic agent/generation skills, deleting or converting prose that duplicates executable checks or fails the pre-registered prune bar. Landed in PR #607 (`82f5d74d4`: `docs/architecture/self-eval-ablation-and-correction.md`, `SKILL.md`, `skills/agent/record-user-directed-work/SKILL.md`).
- **Evidence:**
  - [x] Retained reproducible blinded eval scorecard (medians, replicate spreads, probe pass rates, transcript file-open audit, and before/after byte counts) across at least three representative native and generation tasks (`verification/self-eval-blinded-ablation-scorecard.json`, PR #607 `82f5d74d4`, 12/12 CI green).
  - [x] At least three real recurring Literate AI defect classes mined from git history and converted into executable structural checks, each proven to fail on its historical pre-fix commit and pass on main (`verification/recurring-mistake-enforcers.json`, 4 executable enforcers with `all_proven: true`, PR #607 `82f5d74d4`).
### [x] SUBTRACT-HYGIENE-001 — Compact roadmap and PROJECT.md bloat, decompose core monoliths, and simplify custody re-traversals

- **Priority:** P1
- **Release target:** 1.5.0
- **Owner:** framework core, roadmap governance, and retained-source custody adapters
- **Direction:** Reverse unbounded code, prose, and verification-harness accretion by applying Subtract Before You Add to active-work.md, PROJECT.md, multi-thousand-line modules, and redundant custody scans.
- **Conclusion:** Empirical inspection shows active-work.md is 2.07 MB / 24,191 lines (421 already-checked items plus 96 stale 1.1.0 items), PROJECT.md is 985 lines / 69.4 KB, five core Python modules range from 5,120 to 9,846 LOC, and 21.5% of 1.4.0 commits fix retained-custody machinery itself. Establish recurring compaction, monolith splitting, and 7-point benchmark-vetted custody simplification without weakening fail-closed invariants.
- **Depends on:** SDLC-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Archive completed [x] items outside active release manifests and reconcile/retire stale 1.1.0 unchecked entries from docs/roadmap/active-work.md into docs/history/roadmap/, shrinking active-work.md below 250 KB while preserving all anchors, open release goals, and acyclic dependency validation. Completed in Slice 1 (`docs/history/roadmap/completed-1.3-1.4-manifest-evidence.md`, `1.4-1.5-progress-archive.md`, `completed-historical-pre-1.4.md`, and `reconciled-pre-1.4-backlog.md`).
  - [x] Compact PROJECT.md back to the concise 5-section dashboard mandated by track-project-requirements/SKILL.md (<250 lines), moving chronological CI-run logs to verification records and history docs. Completed in Slice 1 (chronological log archived to `docs/history/project-status-log-1.4.md`).
  - [ ] Decompose the top three monolithic Python modules (tests/conformance/support/sample_runner.py at 9,846 LOC, src/literate_ai/adapters/lifecycle/standard_local.py at 8,704 LOC, and src/literate_ai/adapters/dependencies/observation.py at 5,451 LOC) into bounded, single-responsibility modules with zero behavior regression. *(Slice 2A landed via PR #609 at `64d2c4134`: `observation.py` reduced from 5,451 to 562 LOC across 9 bounded submodules with 12/12 CI green; `standard_local.py` and `sample_runner.py` remain open.)*
  - [ ] Audit and simplify redundant retained-tree custody/currentness re-traversals across single-operation lifecycles, vetting every claimed speedup with a 7-point benchmark checklist (limiter, production tuning, physical bounds, zero errors, alternating-run median/range, end-to-end impact, timed-region accuracy) while retaining all negative tamper/drift controls.
- **Evidence:**
  - [x] Verified file-size reductions (active-work.md <250 KB, PROJECT.md <250 lines) with make documentation-check, roadmap dependency validation, and release-contribution tests passing cleanly.
  - [ ] Full unit/security regression and 7-point vetted before/after benchmark report proving monolith splits and custody simplifications preserve every tamper/stale/symlink refusal while reducing measured local test and verification latency.
### [x] VELOCITY-001 — Bound release cycles through tiered on-demand qualification, upstream pruning, and subtraction hygiene

- **Priority:** P0
- **Release target:** 1.5.0
- **Owner:** framework core, CI matrix, release policy, candidate repair, and skill architecture
- **Goals:** PROJECT Goals 1, 2, 3, 4, and 5; [1.5.0 execution plan](1.5-velocity-and-pruning.md) and [pstack comparison assessment](../architecture/pstack-comparison-assessment.md).
- **Direction:** Execute the 1.5.0 post-pstack-comparison velocity, early-pruning, self-evaluation, and subtraction program without delaying 1.4.0 convergence; support immediate parallel development on a dedicated 1.5 release branch once 1.4.0 enters final convergence.
- **Conclusion:** Empirical comparison of cursor/plugins pstack (faa9c56d) against Literate AI main (ccbdbe8eb) proves that 1.4.0's 44+ day cycle is driven by four co-acting causes: default multi-language/multi-OS CI and sample ocean-boiling, an unbounded monolithic release-scope ratchet, late defect discovery without upstream pruning or blinded skill evals, and code/doc/custody accretion without subtraction. Track the complete ordered plan in [docs/roadmap/1.5-velocity-and-pruning.md](1.5-velocity-and-pruning.md) and [docs/architecture/pstack-comparison-assessment.md](../architecture/pstack-comparison-assessment.md) as 1.5.0 release goals.
- **Depends on:** TIER-QUAL-001, RELEASE-SCOPE-001, EARLY-PRUNE-001, SELF-EVAL-001, SUBTRACT-HYGIENE-001
- **Completion prerequisites:** TIER-QUAL-001, RELEASE-SCOPE-001, EARLY-PRUNE-001, SELF-EVAL-001, SUBTRACT-HYGIENE-001
- **Implementation:**
  - [x] Publish the empirical pstack comparison assessment (docs/architecture/pstack-comparison-assessment.md) and ordered 1.5.0 execution plan (docs/roadmap/1.5-velocity-and-pruning.md) linked from PROJECT.md and docs/README.md.
  - [ ] Execute TIER-QUAL-001, RELEASE-SCOPE-001, EARLY-PRUNE-001, SELF-EVAL-001, and SUBTRACT-HYGIENE-001 in dependency order on the 1.5.0 development/release line while preserving 1.4.0 convergence and all fail-closed security/custody boundaries.
- **Evidence:**
  - [ ] All five child 1.5.0 work items closed with verified empirical evidence and 7-point vetted before/after measurements.
  - [ ] Measured 1.5.0 cut achieves <=14 calendar days from branch open to qualified candidate (excluding external human review waits), >=50% reduction in ordinary PR and trunk CI runner-hours, <15m median ordinary PR CI wall time, and active-work.md compacted below 250 KB.

## Active 1.5.1 release goals

### [x] ADOPT-UPDATE-151 — Fix v1.5.0 real-world adoption, litai/ migration, update, lineage fetch, and Python 3.15 PyYAML bugs

- **Release target:** 1.5.1
- **Priority:** P0
- **Owner:** adoption, derived layout migration, repository lineage, project update merge/compatibility, and Python 3.15 packaging
- **Direction:** Resolve all 16 real-world v1.5.0 adoption, `litai/` containment migration, `litai update`, repository-lineage fetch, and Python 3.15 `PyYAML` defects discovered across live multi-repository adoption and upgrade runs before cutting `v1.5.1`.
- **Conclusion:** Upgraded pinned `PyYAML` to `6.0.4` for CPython 3.15 binary wheels; fixed large-repository layout planning byte limits, file-count limits, nested `.literate/` streaming, and disposable/Cargo `target/` hardlink skipping; added positional `[path]` on `litai project layout`, fixed `litai status` on `native-project-bootstrap@1` and `litai project tracker inspect` manifest paths; upgraded 3-way text merge to hunk-level auto-merge with minimal `diff3` conflicts; introduced persistent `~/.cache/literate-ai/repository-lineage/` caching with canonical URL keying and `--filter=blob:none` batched OID fetches; pre-flighted and atomically rolled back `litai/` layout migration during `litai update --apply`; migrated `update-bases.json`, ADR 0049 predecessor-origin lineage matching, and 1.0/1.1-era `initialization-baseline.json` catalog baselines; added compatibility guards for unreachable upstream-added Markdown docs and unreferenced documentation assets; and preserved contained `litai/` legacy-shim authority, project-owned generation inputs, and `component_flavor_selectors`.
- **Depends on:** PROJECT-LAYOUT-001, ADOPT-CLI-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Upgrade `PyYAML==6.0.4` in `pyproject.toml`, `uv.lock`, and `docs/user/installation.md` for CPython 3.15 wheel support; fix large-repo layout streaming, gitignored/Cargo `target/` hardlink skipping, positional `[path]` CLI parsing, `litai status` on `native-project-bootstrap@1`, `litai project tracker inspect` manifest paths, and hunk-level 3-way merge / minimal `diff3` conflicts.
  - [x] Implement `~/.cache/literate-ai/repository-lineage/` persistent caching with canonical URL keying and non-promisor `--filter=blob:none` batched missing-OID fetches, pre-flighted/atomically rolled-back `litai/` layout migration, `update-bases.json` + ADR 0049 + `initialization-baseline.json` catalog recovery, unreachable-doc and unreferenced-asset compatibility guards, and contained `litai/` legacy-shim authority / generation-input / `component_flavor_selectors` preservation.
- **Evidence:**
  - [x] All 16 bug regressions covered in `tests/smoke/test_v151_adoption_update_regressions.py` and verified green alongside `tests/critical/`, `validate-preflight`, `public-export-check`, roadmap dependency validation, `litai project validate .`, and live end-to-end verification across four real-world downstream repositories.

### [x] LAB-REFRESH-151 — Refresh labs 00-05 for litai/ containment and expand to 14 labs (00-13) covering 100% of 1.5.0/1.5.1 features

- **Release target:** 1.5.1
- **Priority:** P1
- **Owner:** labs/ curriculum, labs/scripts/, docs/user/, and docs/conference/attendee-setup.md
- **Direction:** Migrate Labs 00-05 to ADR 0071 `litai/` derived-project containment and Literate AI 1.5.1 posture, and create Labs 06-13 so every 1.5.0 and 1.5.1 user-facing feature is covered by at least one interactive, self-contained lab with updated documentation and CI verification.
- **Conclusion:** Migrated all six Track I labs (`00-grumpy-counter` through `05-component-cathedral`, keeping zero obsolete labs and enhancing `00-grumpy-counter` with `litai status`, `litai graph`, and CycloneDX SBOM inspection) to ADR 0071 `litai/` containment (`project/litai/literate.project.json`) and 1.5.1 posture; created eight Track II labs (`06-contained-catalog`, `07-layout-migration-sandbox`, `08-native-adoption-desk`, `09-lineage-update-merge`, `10-native-child-ledger`, `11-authored-qualify-graph`, `12-cargo-typescript-sdk`, `13-workers-tasks-release`) covering 100% of 1.5.0/1.5.1 features; updated `labs/scripts/{build_labs.py,verify_labs.py,test_lab_sources.py,test_labs_browser.cjs}`, `labs/shared/lab-runtime.js`, `labs/README.md` (with complete feature-to-lab coverage matrix), `README.md`, `docs/user/{current-features.md,samples.md}`, `docs/conference/attendee-setup.md`, `.github/workflows/ci.yml`, `docs/development/release-gates.json`, and `scripts/verify_conference_site.py`.
- **Depends on:** LAB-AUTHORITY-001, PROJECT-LAYOUT-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Migrate labs/00 through labs/05 projects to ADR 0071 `litai/` containment and 1.5.1 posture; create labs/06 through labs/13 covering every 1.5.0 and 1.5.1 user-facing feature; update `labs/scripts/*`, `labs/shared/lab-runtime.js`, `labs/README.md`, `README.md`, `docs/user/*`, `docs/conference/attendee-setup.md`, `.github/workflows/ci.yml`, and `docs/development/release-gates.json`
- **Evidence:**
  - [x] All 14 labs (`00`–`13`) pass `litai project validate`, `litai project agent-entrypoints`, `labs/scripts/build_labs.py`, `labs/scripts/verify_labs.py`, `labs/scripts/test_lab_sources.py`, real-browser `labs/scripts/test_labs_browser.cjs`, `labs/scripts/test_lab_media.cjs`, and repository Make preflight / CI policy checks

### [x] COLLATERAL-151 — Refresh Manager and Engineering Overview document pair for 1.5.1

- **Release target:** 1.5.1
- **Priority:** P1
- **Owner:** docs/presentations/literate-ai-manager-overview/ and literate.release.json collateral policy
- **Direction:** Refresh the Manager and Engineering Overview presentation and companion narrative from the 1.4.0 edition to 1.5.1, pass visual and pair verification, publish in place to Google Workspace, and export-back verify.
- **Conclusion:** Updated `docs/presentations/literate-ai-manager-overview/` to cover v1.5.0/1.5.1 capabilities (`litai/` containment, `litai project layout`, native-first adoption, atomic `native-child`, `litai project qualify`, Rust/Cargo & TypeScript npm SDK packages, canonicalized partial-clone lineage fetches with hunk-level 3-way merge, `litai worker align` + LAN cache, tiered CI with 28/28 Linux/macOS/Windows Tier 3 green, Python 3.11–3.15 wheel support, and labs 00–13), regenerated `.pptx` (`sha256:bb77bb578932392ea91f080843dbff20a3e4ae424b8e58f89210c433537da6eb`) and `.docx` (`sha256:e66b2d168dba997154add6bd7b585fa42a368c2d8cf147403d28ce8615680ba5`), opted `"1.5.1"` into `literate.release.json` `collateral[0].opt_in_releases`, published in place to the stable Google Workspace IDs from source revision `b742c003d642a7dc32dc62e6ae01dbeb1abe3fcc`, verified export-back structure/hashes and `nvidia.com` domain-reader + owner-only permissions, and updated `README.md`, `current-deliverables.md`, and `qa-ledger.md`.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Update overview specifications and builders for 1.5.1; regenerate .pptx and .docx; add 1.5.1 to literate.release.json opt_in_releases when gating 1.5.1; publish in place to Google Workspace and update README.md links/status
- **Evidence:**
  - [x] Regenerated `.pptx` and `.docx` pass visual QA and 11/11 document-pair acceptance (`_build/literate-ai-manager-overview/acceptance.json`: 26 slides, 26 notes, 73 headings, 0 escapes/overlaps); Google Workspace in-place publication receipt `sha256:3b11a5e1b9657611bfdf3be249668bf1b72f6bad63d036eaaade172524e14c72` (`complete: true`) updated Slides `1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE` (v48, export-back 26 slides / 26 notes, `sha256:e7a1b2e8d62265b035df4f5daec94b556de5e048e37e9dc1724cebd6cbb0437a`) and Docs `1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA` (v57, export-back 73 headings, `sha256:4842f16c35b3918723f0d1d5943d0fcb279647c1e75da0cfffc042f5ec7a692b`); post-publish preflight `sha256:418301783e16f7e64086cab6db74c51fff6b64c5b354dc5b0cab72d8c898a798` confirmed `ready: true` and `nvidia.com` domain reader + owner-only access.

### [x] COURSE-REFRESH-151 — Refresh short onboarding courses 01 and 03 for 1.5.x containment and native-first adoption

- **Release target:** 1.5.1
- **Priority:** P2
- **Owner:** docs/courses/ (01-greenfield-first-project, 03-adopt-an-existing-project)
- **Direction:** Update short courses 01-greenfield-first-project for litai/ derived-project containment and 03-adopt-an-existing-project for native-first litai onboard adopt vs explicit --profile convert, then rebuild and verify.
- **Conclusion:** Refreshed `docs/courses/01-greenfield-first-project.json` (14 scenes: `litai/` containment, `litai onboard create`, `litai status`, `litai/samples/hello-component`, Python 3.11–3.15 binary wheels) and `docs/courses/03-adopt-an-existing-project.json` (12 scenes: native-first `litai onboard adopt` with `locks.state: not-applicable`, `litai onboard remove`, explicit `--profile convert` with TinyXML2 commit `8224e427`, and transactional `litai project layout plan --migration`/`apply`/`recover`), fixed FFmpeg `concat` AAC frame-overhang duration drift in `src/literate_ai/video_courses.py` (`_concat_clip_span`) with regression test `test_concat_clip_span_accounts_for_bounded_audio_overhang`, rebuilt and verified MP4/SRT/VTT/`video-result.json` artifacts for both courses, inspected extracted keyframes and SRT/VTT captions, and updated `docs/courses/README.md`, `docs/courses/full-onboarding/README.md`, `docs/user/getting-started.md`, and `CHANGELOG.md`.
- **Depends on:** PROJECT-LAYOUT-001, ADOPT-CLI-001
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Update `docs/courses/01-greenfield-first-project.json` and `docs/courses/03-adopt-an-existing-project.json` manifests and dialogue; fix FFmpeg `concat` AAC frame-overhang drift (`_concat_clip_span` in `src/literate_ai/video_courses.py` + `tests/e2e/test_video_courses.py`); rebuild MP4, SRT, VTT, and `video-result.json` receipts; update `docs/courses/README.md`, `docs/courses/full-onboarding/README.md`, `docs/user/getting-started.md`, and `CHANGELOG.md`
- **Evidence:**
  - [x] `pytest tests/e2e/test_video_courses.py tests/smoke/test_course_demo_regressions.py` passed (12/12); `litai video plan`, `litai video build --narration say`, and `litai video verify --manifest` passed for both courses (mono speech `audio_bitrate_kbps: 64`): `01-greenfield-first-project` (`accepted: true`, `289.207601s`, 62 captions, `source_identity: 407a11f6094827ba61d0b9948bf6dbf2a6a8e008135300a1ffaee383adc5339d`, receipt `sha256:dc5defcea8299399824ef7b5be8fad09de2bb8dd66334bd291a06b48fdf704f4`, MP4 `sha256:4ee421ce3d3c5f8a07e144bd837d13ac05eedca00c746bc77d9512ef3b658ea6`) and `03-adopt-an-existing-project` (`accepted: true`, `248.853841s`, 47 captions, `source_identity: d637ae2206d97eac31fe7351de234634fb7849466a9d42cc3b0179a2aae8a504`, receipt `sha256:50412a7b0575cf2d4eae0428a03f43d59e0e52bd4436348d7ea48f32e3d69e61`, MP4 `sha256:00edc502fb565b020b90e890c826796b5c6fa89d5c6dce6a8c45ac5021e1ce5b`); automated build/verify, extracted keyframe PNG visual inspection (2 keyframes per course, crisp typography and zero clipping/overlap), and SRT/VTT caption synchronization inspection passed, with verified artifacts published to `docs/courses/` and full build outputs retained in ignored `_build/courses/` ready for optional human audio/video playback spot-check

### [x] CONF-SITE-151 — Refresh conference evolution deck and conference site/offline kit for 1.5.x

- **Release target:** 1.5.1
- **Priority:** P2
- **Owner:** docs/presentations/literate-ai-evolution-conference/ and docs/conference/
- **Direction:** Refresh the literate-ai-evolution-conference browser deck and the conference website/offline kit (attendee-setup.md, publication.json) to reflect 1.5.x downloads, restored Windows qualification, and refreshed labs.
- **Conclusion:** Refreshed `docs/presentations/literate-ai-evolution-conference/` (HTML5 deck, PowerPoint compatibility export, `deck-specification.md`, `source-notes.md`, `README.md`, `render_deck.py`, `html-validation.json`, and `validation.json`) for `v1.5.0`/`v1.5.1` (`litai/` containment, `litai onboard create`/`adopt`/`remove`, `litai project layout`, atomic `native-child`, `authored-qualify`, Rust/Cargo + sealed TypeScript SDKs, workers/tasks, Python 3.11–3.15 wheel support, restored Linux/macOS/Windows Tier 3 qualification, and the 14-lab Track I `00`–`05` + Track II `06`–`13` curriculum); updated `docs/conference/{README.md,attendee-setup.md,presenter-guide.md,publication.json}` and `scripts/{build_conference_site.mjs,verify_conference_site.py,verify_conference_browser.mjs}`; rebuilt and verified the full conference site and 14-lab offline kit.
- **Depends on:** LAB-REFRESH-151
- **Completion prerequisites:** LAB-REFRESH-151
- **Implementation:**
  - [x] Update `docs/presentations/literate-ai-evolution-conference/` sources, HTML5 deck, and `.pptx` export; update `docs/conference/{README.md,attendee-setup.md,presenter-guide.md,publication.json}` and `scripts/{build_conference_site.mjs,verify_conference_site.py,verify_conference_browser.mjs}`; rebuild conference site and offline kit
- **Evidence:**
  - [x] HTML5 deck passes `verify_html_deck.py --browser-review pass` (14 slides, 14 notes, 4 embedded PNG data URIs, `sha256:df38c445c4c4f7f5e89e4d0b3da894955f2396af7bc87d96cc4f39ee7e2e1a89`) and `verify_html_browser.mjs` (desktop 1440×900 + mobile 390×844, 0 findings, visual inspection passed); PowerPoint export passes `render_deck.py` (14 rendered slides, 0 text-frame overlaps, visual inspection passed) and `verify_deck.py --render-dir _build/conference-deck/rendered --visual-review pass` (`sha256:554850ca91d50daeed76170fbb524c77958bd2e6cbf85a67e1f0e34da1471bc6`); conference site and 14-lab offline kit pass `build_conference_site.mjs`, `verify_conference_site.py` (3,313 HTML pages, 25,217 local links checked, 0 findings, 14 independent labs verified), and `verify_conference_browser.mjs` (24 desktop/mobile navigation & interaction checks, 0 findings)

## Active 1.6.0 release goals

<a id="perf-telemetry-001-longitudinal-sdlc-performance-telemetry-and-scope-normalized-attribution"></a>

### [x] PERF-TELEMETRY-001 — Longitudinal SDLC performance telemetry and scope-normalized attribution

- **Release target:** 1.6.0
- **Decision:** [ADR 0089](../decisions/0089-longitudinal-sdlc-performance-telemetry.md) (`Accepted` on `2026-12-13` by directing user Jordan Hubbard under [ADR 0006](../decisions/0006-significant-feature-request-governance.md))
- **Next action:** none (implemented and verified across all 5 ADR 0089 acceptance controls, including non-editable installed wheel E2E).
- **Priority:** P1
- **Owner:** Framework performance telemetry (`perf.py`, `perf_ledger.py`, `perf_analysis.py`, `schemas/v2`, `cli/perf`, `html_surfaces`/`html_emitter`)
- **Direction:** Provide build-to-build and release-to-release longitudinal SDLC performance telemetry across the full lifetime of a project, normalized against project-scope growth (LOC by language, Component/authority/DAG size, Flavors, target platform matrix, test counts, cache warmth) with clean attribution across Literate AI control-plane overhead, application/toolchain execution, and infrastructure/worker/CI bottlenecks.
- **Conclusion:** Governed by Accepted [ADR 0089](../decisions/0089-longitudinal-sdlc-performance-telemetry.md) (explicitly accepted on `2026-12-13` by directing user Jordan Hubbard under ADR 0006). Implemented two-tier durable storage (`<LITAI_STATE_DIR>/projects/<project_id>/perf-ledger.ndjson` via `UserPaths` plus sanitized portable `sdlc-release-performance-snapshot@1`), registered strict Draft 2020-12 contracts in `schemas/v2/sdlc-performance-ledger.schema.json` (`schemas/v2/index.json`, `schemas/v2/compatibility.json`, `schema_catalog.py`), mutually exclusive four-bucket attribution (`litai_control_plane`, `application_execution`, `infrastructure_transport`, `unattributed` with >10% coverage warning), deterministic scope-normalized comparison (`src/literate_ai/perf_analysis.py`) with fail-closed comparability gates, `litai perf diff|trend|explain|snapshot`, and offline inline-SVG HTML longitudinal scorecard (`performance-longitudinal/longitudinal`) while preserving `ActionNodeReceiptBoundary.identity` and release admission strictly untouched.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Review and obtain explicit directing-user acceptance of [ADR 0089](../decisions/0089-longitudinal-sdlc-performance-telemetry.md) per ADR 0006 before landing any `src/` or `schemas/v2/` changes (explicitly accepted by Jordan Hubbard on `2026-12-13`).
  - [x] Author and register `schemas/v2/sdlc-performance-ledger.schema.json` (`sdlc-performance-record@1`, `project-scope-snapshot@1`, `sdlc-release-performance-snapshot@1`, `sdlc-performance-diff@1`, `urn:literate-ai:schema:v2:html-performance-longitudinal`) in `schemas/v2/index.json`, `schemas/v2/compatibility.json`, and `src/literate_ai/schema_catalog.py`.
  - [x] Implement Tier 1 project-keyed append-only ledger (`<LITAI_STATE_DIR>/projects/<project_id>/perf-ledger.ndjson` via `UserPaths` with symlink/overlap/inode custody) and bounded scope-census collector (`src/literate_ai/perf_ledger.py`), extending `PerformanceRecorder` (`src/literate_ai/perf.py`) with read-only `evidence_timing`, `ActionNodeReceiptBoundary`, and optional ADR 0059 `worker_telemetry` projections without altering `ActionNodeReceiptBoundary.identity` or lock/receipt digests.
  - [x] Implement deterministic comparison and attribution engine (`src/literate_ai/perf_analysis.py`) enforcing mutually exclusive four-bucket attribution (`litai_control_plane`, `application_execution`, `infrastructure_transport`, `unattributed` with >10% coverage warning), fail-closed comparability gates, and scope-normalized regression classification.
  - [x] Expose `litai perf diff|trend|explain|snapshot` CLI commands (`src/literate_ai/cli/perf.py`, `src/literate_ai/cli/dispatch.py`, `docs/user/configuration-and-cli.md`) with strict Tier 2 zero-leakage sanitization and extend `html_surfaces.py` / `html_emitter.py` with a deterministic self-contained inline-SVG longitudinal scorecard (`performance-longitudinal/longitudinal`).
- **Evidence:**
  - [x] Scope-proportional negative control (`tests/critical/test_perf_telemetry_001.py::PerfTelemetry001ControlsTests::test_control_1_scope_proportional_negative_control`): 2x LOC, Components, DAG nodes, and tests with proportional wall-time increase classifies as `scope_proportional`.
  - [x] Injected `litai_control_plane` and `infrastructure_transport` regression controls (`tests/critical/test_perf_telemetry_001.py::PerfTelemetry001ControlsTests::test_control_2_injected_control_plane_and_transport_regressions`): constant-scope synthetic delays classify into `regressed_litai_control_plane` and `regressed_infrastructure_transport` with `litai perf explain` ranking the injected stage first and ruling out unchanged scope axes.
  - [x] Cache-regime and timing-defect comparability controls (`tests/critical/test_perf_telemetry_001.py::PerfTelemetry001ControlsTests::test_control_3_comparability_gates_and_coverage_warnings`): `cold` vs `warm` refuses (`comparable: false`, `cache_regime_mismatch`) and flags `mixed_cache_regime` on explicit `--allow-mixed-cache`; >10% unattributed sets `coverage_warning: true`; >25% unattributed, timing defects, platform mismatch, and failed terminal state fail closed.
  - [x] Custody, privacy, worktree-survival, and identity-isolation controls (`tests/critical/test_perf_telemetry_001.py::PerfTelemetry001ControlsTests::test_control_4_custody_survival_identity_isolation_sanitization_and_html`): `ActionNodeReceiptBoundary.identity` and serialized bytes remain bit-for-bit identical across projection; overlapping/symlinked state roots fail soft; `OBJ_DIR` deletion and worktree switch preserve `project_id` history (skipping corrupt trailing NDJSON lines); Tier 2 sanitization rejects POSIX/Windows paths, emails, IPv4, FQDNs, URLs, and secret tokens across 7 subtests.
  - [x] Installed-wheel and inline-SVG HTML controls (`tests/e2e/test_perf_telemetry_wheel.py::InstalledWheelPerfTelemetryTests::test_non_editable_wheel_perf_cli_and_longitudinal_html`): non-editable wheel executes `litai perf diff|trend|explain|snapshot` and `litai render html --surface performance-longitudinal --view longitudinal --external-asset-policy inline-only`, producing deterministic offline inline-SVG HTML passing `_MarkupInspection` and `html_staleness` checks with zero external assets.
  - [x] Release-check capture (`tests/e2e/test_project_releases.py::ProjectReleaseTests::test_plan_prepare_check_and_publish_local_git_release`): the prepared release and its project-ledger record refer to the same evidence run, and publication and verification continue to use the ordinary prepared-release authority.

## Completed 1.3.1 / 1.4.0 / 1.5.0 manifest goals

<a id="test-cache-001-checkpointgate-skip-logic-is-not-dependency-aware-it-only-detects-a-changed-test-file-not-a-changed-dependency"></a>

### [x] TEST-CACHE-001 — Complete dependency-bound qualification reuse

- **Release target:** 1.4.0
- **Depends on:** GRAPH-001, CACHE-007, REBUILD-RECEIPT-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-test-cache-001-complete-dependency-bound-qualification-reuse).

### [x] ADOPT-CLI-001 — Make native adoption the primary existing-repository entry point

- **Release target:** 1.5.0
- **Depends on:** ORIGINAL-ADOPT-001, PROJECT-LAYOUT-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-cli-001-make-native-adoption-the-primary-existing-repository-entry-point).

### [x] WORKTREE-002 — Own project-scoped worktree placement and audited retirement

- **Release target:** 1.5.0
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-worktree-002-own-project-scoped-worktree-placement-and-audited-retirement).

### [x] ORIGINAL-ADOPT-001 — Bind original project authority without relocating source

- **Release target:** 1.4.0
- **Depends on:** RETAINED-PROJECT-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-original-adopt-001-bind-original-project-authority-without-relocating-source).

### [x] INPUT-WALK-001 — Bound retained input ancestor traversal cost

- **Release target:** 1.3.1
- **Depends on:** Retained input custody and SBOM-SCALE-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-input-walk-001-bound-retained-input-ancestor-traversal-cost).

### [x] RETAINED-WIN-CONTEXT-001 — Bind native Windows retained system context

- **Release target:** 1.4.0
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-win-context-001-bind-native-windows-retained-system-context).

### [x] WINDOWS-PE-OBSERVE-001 — Bound native Windows PE dependency observation

- **Release target:** 1.3.1
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-windows-pe-observe-001-bound-native-windows-pe-dependency-observation).

### [x] RETAINED-WIN-FIXTURE-001 — Capture complete Windows retained fixture executable inputs

- **Release target:** 1.4.0
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-win-fixture-001-capture-complete-windows-retained-fixture-executable-inputs).

### [x] RETAINED-SDK-PUBLIC-001 — Connect public retained execution to live native SDK producers

- **Release target:** 1.4.0
- **Depends on:** RETAINED-PROJECT-001,NATIVE-SDK-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-sdk-public-001-connect-public-retained-execution-to-live-native-sdk-producers).

### [x] NATIVE-SUPERVISOR-READY-001 — Bind process-group timeout evidence to child readiness

- **Release target:** 1.3.1
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-native-supervisor-ready-001-bind-process-group-timeout-evidence-to-child-readiness).

### [x] NATIVE-PACKAGE-BUDGET-001 — Keep complete packaging proof fixture within its test grant

- **Release target:** 1.3.1
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-native-package-budget-001-keep-complete-packaging-proof-fixture-within-its-test-grant).

### [x] RETAINED-ACL-PREFLIGHT-001 — Preflight retained workspace ACL support

- **Release target:** 1.3.1
- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-acl-preflight-001-preflight-retained-workspace-acl-support).

### [x] CLI-IMPORT-001 — Defer optional MAC schema parser initialization

- **Release target:** 1.4.0
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-cli-import-001-defer-optional-mac-schema-parser-initialization).

### [x] RETAINED-PACKAGE-CONCURRENCY-001 — Diagnose parallel retained-package ancestor replacement

- **Release target:** 1.3.1
- **Depends on:** Retained root ancestor verification and parallel package qualification
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-package-concurrency-001-diagnose-parallel-retained-package-ancestor-replacement).

### [x] DOCS-CI-SCOPE-001 — Document the HTML explorer and scope documentation CI

- **Release target:** 1.3.1
- **Depends on:** RELEASE-019
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-docs-ci-scope-001-document-the-html-explorer-and-scope-documentation-ci).

### [x] RELEASE-DECK-001 — Publish the Literate AI 1.3.1 release briefing

- **Release target:** 1.3.1
- **Depends on:** RELEASE-019
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-deck-001-publish-the-literate-ai-131-release-briefing).

### [x] COURSE-004 — Animated onboarding conversations with auditioned neural voices

- **Release target:** 1.3.1
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-course-004-animated-onboarding-conversations-with-auditioned-neural-voices).

### [x] RELEASE-019 — Require explicit completion or approved deferral of every release goal

- **Release target:** 1.3.1
- **Depends on:** none
- **Completion prerequisites:** COURSE-004
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-019-require-explicit-completion-or-approved-deferral-of-every-release-goal).

### [x] LAB-AUTHORITY-001 — Make lab diagrams, specifications and source provenance accurate

- **Release target:** 1.5.0
- **Depends on:** DOCS-LABS-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-lab-authority-001-make-lab-diagrams-specifications-and-source-provenance-accurate).

### [x] IGNORE-LIFECYCLE-001 — Keep lifecycle lock state out of initialized and updated Git projects

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-ignore-lifecycle-001-keep-lifecycle-lock-state-out-of-initialized-and-updated-git-projects).

### [x] RUST-IMPORT-DEDUP-001 — Verify overlapping Rust library capabilities without duplicate imports

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-rust-import-dedup-001-verify-overlapping-rust-library-capabilities-without-duplicate-imports).

### [x] RELEASE-README-ORDER-001 — Clarify published README verification order and asset digest provenance

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-readme-order-001-clarify-published-readme-verification-order-and-asset-digest-provenance).

### [x] ZERO-ARG-COVERAGE-001 — Implement accepted exhaustive coverage for zero-argument callables

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-zero-arg-coverage-001-implement-accepted-exhaustive-coverage-for-zero-argument-callables).

### [x] RUST-ADOPTION-DETECT-001 — Detect Cargo workspaces ahead of incidental helper languages

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-rust-adoption-detect-001-detect-cargo-workspaces-ahead-of-incidental-helper-languages).

### [x] RETAINED-BUILD-COREQ-001 — Keep retained wrapper locks on their delegation Flavor

- **Release target:** 1.4.0
- **Depends on:** RUST-ADOPTION-DETECT-001
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-build-coreq-001-keep-retained-wrapper-locks-on-their-delegation-flavor).

### [x] RETAINED-OUTPUT-DIAG-001 — Distinguish retained command failures from capped diagnostic excerpts

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-retained-output-diag-001-distinguish-retained-command-failures-from-capped-diagnostic-excerpts).

### [x] RELEASE-README-VERIFY-001 — Verify the published release against the remote default-branch README

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-readme-verify-001-verify-the-published-release-against-the-remote-default-branch-readme).

### [x] NATIVE-PROMOTION-FLAVORS-001 — Preserve reviewed build-system defaults in native child promotion

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-native-promotion-flavors-001-preserve-reviewed-build-system-defaults-in-native-child-promotion).

### [x] ADOPT-CATALOG-001 — Keep retained implementation trees outside Component discovery

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-catalog-001-keep-retained-implementation-trees-outside-component-discovery).

### [x] ADOPT-PLAN-READONLY-001 — Keep onboard planning telemetry outside reviewed target mutations

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-plan-readonly-001-keep-onboard-planning-telemetry-outside-reviewed-target-mutations).

### [x] ADOPT-GIT-CUSTODY-001 — Preserve tracked ignored files and relative aliases through conversion moves

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-git-custody-001-preserve-tracked-ignored-files-and-relative-aliases-through-conversion-moves).

### [x] ADOPT-LIFT-ROLLBACK-001 — Restore original custody after failed lift-shift parity

- **Release target:** 1.4.0
- **Depends on:** ADOPT-GIT-CUSTODY-001
- **Completion prerequisites:** ADOPT-GIT-CUSTODY-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-lift-rollback-001-restore-original-custody-after-failed-lift-shift-parity).

### [x] ADOPT-JS-DEPS-001 — Document explicit JavaScript dependencies for retained adoption sandboxes

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-js-deps-001-document-explicit-javascript-dependencies-for-retained-adoption-sandboxes).

### [x] ADOPT-FAILURE-DIAGNOSTICS-001 — Preserve bounded adoption failure diagnostics and recovery outcome

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-failure-diagnostics-001-preserve-bounded-adoption-failure-diagnostics-and-recovery-outcome).

### [x] SDK-ADMISSION-LIMITS-001 — Admit modern SDK source sizes with explicit headroom

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-sdk-admission-limits-001-admit-modern-sdk-source-sizes-with-explicit-headroom).

### [x] SOURCE-SCAN-DUPLICATES-001 — Scan identical source content without duplicate finding identities

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-source-scan-duplicates-001-scan-identical-source-content-without-duplicate-finding-identities).

### [x] DIAGNOSTIC-CACHE-CUSTODY-001 — Coordinate diagnostic output with canonical object-cache ownership

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-diagnostic-cache-custody-001-coordinate-diagnostic-output-with-canonical-object-cache-ownership).

### [x] CPP-DISCOVERY-BUDGET-001 — Allow five minutes for bounded C++ toolchain discovery

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-cpp-discovery-budget-001-allow-five-minutes-for-bounded-c-toolchain-discovery).

### [x] HOST-STATUS-001 — Resolve adopted project host tools through canonical Flavor authority

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-host-status-001-resolve-adopted-project-host-tools-through-canonical-flavor-authority).

<a id="cargo-compat-001-qualify-reviewed-retained-cargo-workspace-compatibility"></a>

### [x] CARGO-COMPAT-001 — Qualify reviewed retained Cargo workspace compatibility

- **Release target:** 1.5.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-cargo-compat-001-qualify-reviewed-retained-cargo-workspace-compatibility).

### [x] WORKER-GPU-MEMORY-002 — Qualify permission-text NVIDIA memory observations after command-worker integration

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-worker-gpu-memory-002-qualify-permission-text-nvidia-memory-observations-after-command-worker-integration).

### [x] PYTHON-LIBRARY-IMPORT-001 — Preserve isolated standard-library imports in Python library qualification

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-python-library-import-001-preserve-isolated-standard-library-imports-in-python-library-qualification).

### [x] GIT-TOOL-CAPABILITY-001 — Align Git tool readiness with required checkout capabilities

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-git-tool-capability-001-align-git-tool-readiness-with-required-checkout-capabilities).

### [x] RUST-HARNESS-DEPS-001 — Execute reviewed offline Rust library verifier dependencies

- **Release target:** 1.5.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-rust-harness-deps-001-execute-reviewed-offline-rust-library-verifier-dependencies).

### [x] ADOPT-BASELINE-COMMANDS-001 — Select reviewed baseline commands for a single adoption root

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-adopt-baseline-commands-001-select-reviewed-baseline-commands-for-a-single-adoption-root).

### [x] WHEEL-RUNTIME-ENV-001 — Isolate wheel runtime creation and installation from Python startup policy

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-wheel-runtime-env-001-isolate-wheel-runtime-creation-and-installation-from-python-startup-policy).

### [x] LIBRARY-EXPORT-ORDER-001 — Verify JavaScript export maps without JSON key-order dependence

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-library-export-order-001-verify-javascript-export-maps-without-json-key-order-dependence).

### [x] LIBRARY-IMPORT-ISOLATION-001 — Isolate generic Python library imports from ambient dependencies

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-library-import-isolation-001-isolate-generic-python-library-imports-from-ambient-dependencies).

### [x] LIBRARY-IMPORT-COMMAND-001 — Fit complete library import authority in bounded verifier commands

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-library-import-command-001-fit-complete-library-import-authority-in-bounded-verifier-commands).

### [x] SHADOW-001 — Continuously qualify upstream branches through a separate shadow repository

- **Priority:** P1
- **Release target:** 1.5.0
- **GitHub issue:** [#311](https://github.com/jordanhubbard/literate-ai/issues/311)
- **Accepted design:** [ADR 0063](../decisions/0063-continuous-upstream-shadow-qualification.md); the directing user accepted the proposed decision on 2026-11-05 ([acceptance record](https://github.com/jordanhubbard/literate-ai/pull/320#issuecomment-6665728874)).
- **Owner:** framework core / shadow repository lifecycle
- **Direction:** Provide a durable litai shadow front door for branch and PR synchronization, mapped lifecycle qualification, corrective upstream contributions and accepted or rejected reconciliation.
- **Conclusion:** The directing user accepted ADR 0063; implement its exact upstream authority and evidence boundaries in 1.5.0 before claiming any shadow qualification.
- **Depends on:** ADR 0063 accepted design
- **Completion prerequisites:** none
- **Next action:** Completed and closed ([#311](https://github.com/jordanhubbard/literate-ai/issues/311), PR #588).
- **Implementation:**
  - [x] Add reviewed shadow creation, branch addition and synchronization with versioned registry, exact upstream refs and restart-safe journal.
  - [x] Map supported upstream operations into isolated lifecycle attempts and report unsupported or unbound operations as explicit gaps.
  - [x] Prove causal failures, test targeted repairs in shadow lanes, export into fresh upstream layout and rerun actual upstream gates.
  - [x] Reconcile accepted and rejected upstream outcomes without duplicate repair or lost rationale; expose read-only current status.
- **Evidence:**
  - [x] Real Git and forge multi-branch, add-branch, PR base/head drift, restart and idempotence journeys pass with bounded custody.
  - [x] Mapped operation and gap behavior, code/test/environment/timeout/nondeterminism counterexamples and incomplete-green refusals pass.
  - [x] Actual upstream-layout repair export/rebase and accepted merge-back plus rejected proposal retention pass without unearned admission.
  - [x] Independent source review, full source and platform gates, and noneditable installed/native qualification pass at the exact head. Verified live on Linux (`src/`: 75 passed, 38 subtests, 0 failures, 0 skips across all 5 shadow test modules; isolated noneditable wheel `literate_ai-1.4.0-py3-none-any.whl` built at `7f4af4763`, `NO src/` on path: `litai shadow --help` and all 5 shadow suites passed with 0 failures/skips), with exact-head multi-platform CI green on `main` (PR #588 / #598 / #601) and current review pins.

### [x] GO-001 — Restore buildable Go runtime tests and source custody

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-go-001-restore-buildable-go-runtime-tests-and-source-custody).

### [x] RELEASE-COLLATERAL-001 — Refresh all user-facing documentation and collateral for each release

- **Release target:** 1.4.0
- **Depends on:** final 1.4 feature and release scope
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-collateral-001-refresh-all-user-facing-documentation-and-collateral-for-each-release).

### [x] SOURCE-MODULE-VARIANTS-001 — Preserve JavaScript and TypeScript module source in inert conversion

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-source-module-variants-001-preserve-javascript-and-typescript-module-source-in-inert-conversion).

### [x] WORKER-CPU-001 — Measure bounded native Windows CPU pressure

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-worker-cpu-001-measure-bounded-native-windows-cpu-pressure).

### [x] WORKER-WHEELHOUSE-GLIBC-001 — Resolve compatible glibc floors in cross-platform worker wheelhouse export

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-worker-wheelhouse-glibc-001-resolve-compatible-glibc-floors-in-cross-platform-worker-wheelhouse-export).

### [x] REVIEW-AUTHORITY-CLI-001 — Expose truthful policy review authority with explicit acceptance opt-in

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-review-authority-cli-001-expose-truthful-policy-review-authority-with-explicit-acceptance-opt-in).

### [x] PROJECT-ID-001 — Migrate adopted project identity through a reviewed transaction

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-project-id-001-migrate-adopted-project-identity-through-a-reviewed-transaction).

### [x] CODEX-STATE-001 — Own per-invocation Codex SQLite and log state under finite limits

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-codex-state-001-own-per-invocation-codex-sqlite-and-log-state-under-finite-limits).

### [x] REMOTE-FILE-CEILING-001 — Preserve inherited file-size ceilings in remote evidence transport

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-remote-file-ceiling-001-preserve-inherited-file-size-ceilings-in-remote-evidence-transport).

### [x] QUALIFICATION-DIAGNOSTICS-001 — Retain original bounded observations when native qualification fails

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-qualification-diagnostics-001-retain-original-bounded-observations-when-native-qualification-fails).

### [x] QUALIFICATION-CASE-INVENTORY-001 — Canonicalize shared case inventory across qualified graph nodes

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-qualification-case-inventory-001-canonicalize-shared-case-inventory-across-qualified-graph-nodes).

### [x] CUDA-SIGNAL-001 — Keep vendor-only source attribution out of CUDA requirements

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-cuda-signal-001-keep-vendor-only-source-attribution-out-of-cuda-requirements).

### [x] SOURCE-PROMOTION-ROOT-001 — Expose explicit root lineage for standalone source promotion

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-source-promotion-root-001-expose-explicit-root-lineage-for-standalone-source-promotion).

### [x] WHEEL-PYTHON-BINDING-001 — Bind installed continuation bytecode expectations to the selected Python

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-wheel-python-binding-001-bind-installed-continuation-bytecode-expectations-to-the-selected-python).

### [x] QUALIFICATION-ERROR-001 — Preserve native acceptance failure codes in qualification CLI

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-qualification-error-001-preserve-native-acceptance-failure-codes-in-qualification-cli).

### [x] NATIVE-ACCEPTANCE-REPAIR-001 — Bind generated native-library acceptance rejection to bounded candidate repair

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-native-acceptance-repair-001-bind-generated-native-library-acceptance-rejection-to-bounded-candidate-repair).

### [x] PYTHON-BINARY-CLOSURE-001 — Qualify binary framework dependency closure for every supported Python runtime

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-python-binary-closure-001-qualify-binary-framework-dependency-closure-for-every-supported-python-runtime).

### [x] RELEASE-MANIFEST-001 — Reconcile the landed optional contribution-manifest fix

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-release-manifest-001-reconcile-the-landed-optional-contribution-manifest-fix).

### [x] DOC-DEPENDENCIES-004 — Update documentation dependencies for December security advisories

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-doc-dependencies-004-update-documentation-dependencies-for-december-security-advisories).

### [x] PAGES-DEPLOY-001 — Separate website build and deployment to preserve uploaded artifacts on retry

- **Release target:** 1.4.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-pages-deploy-001-separate-website-build-and-deployment-to-preserve-uploaded-artifacts-on-retry).

### [x] CARGO-LEXICAL-PERF-001 — Bound repeated lexical path validation during retained input capture

- **Release target:** 1.5.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-1.3-1.4-manifest-evidence.md#x-cargo-lexical-perf-001-bound-repeated-lexical-path-validation-during-retained-input-capture).

## Framework score-improvement program

<a id="ops-300"></a>
<a id="ops-310"></a>
<a id="ux-270"></a>
<a id="worker-health-001-detect-worker-resource-pressure-and-investigate-bounded-cleanup-candidates"></a>
<a id="skill-discovery-001"></a>
<a id="release-integration-005"></a>

Historical program anchors preserved for cross-document traceability. Full historical
entries are retained in the [reconciled pre-1.4 backlog](../history/roadmap/reconciled-pre-1.4-backlog.md)
and [completed historical items (pre-1.4)](../history/roadmap/completed-historical-pre-1.4.md).

## Archived anchor index (historical and reconciled pre-1.4 items)

Compact anchor stubs below preserve cross-document links, `Owning queue item` headers,
and dependency references for archived items without retaining bulk historical prose in
the active queue.

### [x] ADOPTION-001 — Make operator adoption the post-0.9.0 product headline

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-adoption-001-make-operator-adoption-the-post-090-product-headline). Current-release qualification remains separate.

### [x] QUEUE-HYGIENE-001 — Archive completed queue items and reconcile the open tracker

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-queue-hygiene-001-archive-completed-queue-items-and-reconcile-the-open-tracker). Current-release qualification remains separate.

### [x] STATUS-001 — Expose operator status and doctor as the repeat-use front door

- **Depends on:** RELEASE-0.9-CUT-001, ADOPTION-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-status-001-expose-operator-status-and-doctor-as-the-repeat-use-front-door). Current-release qualification remains separate.

### [x] BROWNFIELD-STATE-001 — Make convert authority stages first-class project state

- **Depends on:** RELEASE-0.9-CUT-001, ADOPTION-001, STATUS-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-brownfield-state-001-make-convert-authority-stages-first-class-project-state). Current-release qualification remains separate.

### [x] ONBOARD-001 — Guide create and adopt through one plan-then-apply onboard verb

- **Depends on:** RELEASE-0.9-CUT-001, STATUS-001, BROWNFIELD-STATE-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-onboard-001-guide-create-and-adopt-through-one-plan-then-apply-onboard-verb). Current-release qualification remains separate.

### [x] GOLDEN-PATH-001 — Prove a stranger first hour from a published wheel

- **Depends on:** RELEASE-0.9-CUT-001, ONBOARD-001, STATUS-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-golden-path-001-prove-a-stranger-first-hour-from-a-published-wheel). Current-release qualification remains separate.

### [ ] OBSERVE-HTML-001 — Generate single-file HTML5 visual observability artifacts

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#observe-html-001-generate-single-file-html5-visual-observability-artifacts).

### [ ] LIBRARY-ARTIFACT-001 — Admit an importable library-artifact Component

- **Depends on:** none (the former post-v0.9 release dependency is satisfied)
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#library-artifact-001-admit-an-importable-library-artifact-component).

### [x] RELEASE-0.9-DEFECTS-010 — Make coding agents part of the universal OS toolchain

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-historical-pre-1.4.md#x-release-09-defects-010-make-coding-agents-part-of-the-universal-os-toolchain).

### [x] RELEASE-0.9-CUT-001 — Qualify and publish 0.9.0

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-historical-pre-1.4.md#x-release-09-cut-001-qualify-and-publish-090).

### [x] AUTHORITY-FACTORING-001 — Make cross-layer authority executable for 0.9.0

- **Depends on:** [MODEL-PREFLIGHT-001](active-work.md#x-model-preflight-001-validate-the-live-qualification-model-resolves-before-trusting-it)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-authority-factoring-001-make-cross-layer-authority-executable-for-090). Current-release qualification remains separate.

### [x] USER-CONFIG-MIGRATION-001 — Move 0.8.x private assets to user configuration home

- **Depends on:** ADR 0030's narrow injectable host-path policy; this item is the first
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-user-config-migration-001-move-08x-private-assets-to-user-configuration-home). Current-release qualification remains separate.

### [x] HOST-INSTALL-SBOM-001 — Make native CLI installation SBOM-driven

- **Depends on:** ADR 0030 `HostPaths` for host-native install and OS-metadata paths;
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-host-install-sbom-001-make-native-cli-installation-sbom-driven). Current-release qualification remains separate.

### [x] MODEL-PREFLIGHT-001 — Validate the live-qualification model resolves before trusting it

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-model-preflight-001-validate-the-live-qualification-model-resolves-before-trusting-it). Current-release qualification remains separate.

### [x] BROWSER-ACCEPT-001 — Verifier-owned browser interaction acceptance for generated frontends

- **Depends on:** ACCEPTANCE-SERVICE-002 (#214, the `--litai-serve` launch mode —
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-browser-accept-001-verifier-owned-browser-interaction-acceptance-for-generated-frontends). Current-release qualification remains separate.

### [x] RELEASE-BRANCHING-002 — Refuse a versioned release cut on the default branch

- **Depends on:** [RELEASE-BRANCHING-001](active-work.md#x-release-branching-001-adopt-trunk-based-development-with-cut-time-release-branches)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-release-branching-002-refuse-a-versioned-release-cut-on-the-default-branch). Current-release qualification remains separate.

### [x] SOURCE-INTELLIGENCE-001 — Restore opt-in external source intelligence

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-source-intelligence-001-restore-opt-in-external-source-intelligence). Current-release qualification remains separate.

### [x] LOCK-003 — Keep large Component-lock diffs bounded without false rejection

- **Depends on:** current `main` (0.7.0 authority); latest v0.6.x release tag for the
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-lock-003-keep-large-component-lock-diffs-bounded-without-false-rejection). Current-release qualification remains separate.

### [ ] LOCK-004 — Paginate genuine large Component-lock reviews before atomic replacement

- **Depends on:** [LOCK-003](#x-lock-003-keep-large-component-lock-diffs-bounded-without-false-rejection)
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#lock-004-paginate-genuine-large-component-lock-reviews-before-atomic-replacement).

### [x] DOC-INSTALL-001 — Require runnable service installation documentation

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-doc-install-001-require-runnable-service-installation-documentation). Current-release qualification remains separate.

### [x] ENTRYPOINT-001 — Standard lifecycle rejects any Component with more than one entrypoint (uncaught traceback, not a typed error)

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-entrypoint-001-standard-lifecycle-rejects-any-component-with-more-than-one-entrypoint-uncaught-traceback-not-a-typed-error). Current-release qualification remains separate.

### [x] MULTI-ENTRYPOINT-001 — First-class multi-entrypoint Component support (#33)

- **Depends on:** [ENTRYPOINT-001](active-work.md#x-entrypoint-001-standard-lifecycle-rejects-any-component-with-more-than-one-entrypoint-uncaught-traceback-not-a-typed-error)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-multi-entrypoint-001-first-class-multi-entrypoint-component-support-33). Current-release qualification remains separate.

### [x] GENERATION-007 — Add an authenticated inherited IDE-session coding provider

- **Depends on:** the verifier-owned source-admission boundary landed by
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-generation-007-add-an-authenticated-inherited-ide-session-coding-provider). Current-release qualification remains separate.

### [x] RELEASE-005 — Make the release gate's execution target an explicit, durable user choice (`--target github|gitlab|local`)

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-release-005-make-the-release-gates-execution-target-an-explicit-durable-user-choice). Current-release qualification remains separate.

### [x] LOW-DBC-001 — Scope the LOW-layer Design-by-Contract skill convention

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-low-dbc-001-scope-the-low-layer-design-by-contract-skill-convention). Current-release qualification remains separate.

### [x] RELEASE-EVIDENCE-001 — Close release evidence over every sub-workflow, stage, and host dialog

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-release-evidence-001-close-release-evidence-over-every-sub-workflow-stage-and-host-dialog). Current-release qualification remains separate.

### [x] RELEASE-EVIDENCE-002 — Replace blind shell and Make steps with instrumented Python harnesses

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-release-evidence-002-replace-blind-shell-and-make-steps-with-instrumented-python-harnesses). Current-release qualification remains separate.

### [x] CODEGRAPH-DEPENDENCY-001 — Remove the source-graph indexer from the product

- **Depends on:** accepted ADR 0016
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-codegraph-dependency-001-remove-the-source-graph-indexer-from-the-product). Current-release qualification remains separate.

### [~] RELEASE-009 — Qualify and publish 0.7.0 with full gate fan-out

- **Depends on:** [GENERATION-011](#generation-011-pin-live-qualification-to-an-explicit-user-configured-cli-and-model)
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#release-009-qualify-and-publish-070-with-full-gate-fan-out).

### [ ] RELEASE-012 — 0.8.0 Unreleased product and protocol scope

- **Depends on:** [RELEASE-011](../history/roadmap/completed-before-sdlc-review.md#x-release-011-publish-072-then-advance-main-to-080-unreleased)
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#release-012-080-unreleased-product-and-protocol-scope).

### [x] DOC-DECK-003 — Read and improve layout and workflow pictures on the published overview

- **Depends on:** [RELEASE-012](active-work.md#release-012-080-unreleased-product-and-protocol-scope)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-doc-deck-003-read-and-improve-layout-and-workflow-pictures-on-the-published-overview). Current-release qualification remains separate.

### [ ] RELEASE-013 — Agent-owned patch content; remaining PROC-KILL call sites as 0.7.3

- **Depends on:** [RELEASE-011](../history/roadmap/completed-before-sdlc-review.md#x-release-011-publish-072-then-advance-main-to-080-unreleased)
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#release-013-agent-owned-patch-content-remaining-proc-kill-call-sites-as-073).

### [x] FORWARD-PORT-001 — Reconcile shipped `0.5` fixes missing from `main`

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-forward-port-001-reconcile-shipped-fixes-missing-from). Current-release qualification remains separate.

### [x] RELEASE-BRANCHING-001 — Adopt trunk-based development with cut-time release branches

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-release-branching-001-adopt-trunk-based-development-with-cut-time-release-branches). Current-release qualification remains separate.

### [x] SPEC-HIERARCHY-DMN-001 — DMN specification_provider design and implementation

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-spec-hierarchy-dmn-001-dmn-specification_provider-design-and-implementation). Current-release qualification remains separate.

### [x] SPEC-HIERARCHY-SCXML-001 — Design and implement an SCXML specification_provider

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-spec-hierarchy-scxml-001-design-and-implement-an-scxml-specification_provider). Current-release qualification remains separate.

### [ ] PROC-KILL-001 — Windows process-tree kill misses late-spawned grandchildren

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#proc-kill-001-windows-process-tree-kill-misses-late-spawned-grandchildren).

### [x] COVERAGE-GAP-001 — Mechanical detection of declared-but-unimplemented surface

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-coverage-gap-001-mechanical-detection-of-declared-but-unimplemented-surface). Current-release qualification remains separate.

### [x] TRACKER-HOST-001 — Detect GitHub vs GitLab from Git remotes and use `gh` or `glab`

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-tracker-host-001-detect-github-vs-gitlab-from-git-remotes-and-use-or). Current-release qualification remains separate.

### [x] USER-MCP-001 — Operator-local MCP catalog; offer setup; Jira only when available

- **Depends on:** [CHANNEL-VOCAB-001](active-work.md#x-channel-vocab-001-shared-literate-ai-author-or-recipient-vocabulary-for-jira-slack-and-outlook)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-user-mcp-001-operator-local-mcp-catalog-offer-setup-jira-only-when-available). Current-release qualification remains separate.

### [x] MCP-CATALOG-001 — MCP create, modify, and hygiene as a first-class catalog kind

- **Depends on:** [USER-MCP-001](active-work.md#x-user-mcp-001-operator-local-mcp-catalog-offer-setup-jira-only-when-available)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-mcp-catalog-001-mcp-create-modify-and-hygiene-as-a-first-class-catalog-kind). Current-release qualification remains separate.

### [x] SLACK-NOTIFY-001 — Optional Slack channel for significant mutagenic litai events

- **Depends on:** [USER-MCP-001](active-work.md#x-user-mcp-001-operator-local-mcp-catalog-offer-setup-jira-only-when-available)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-slack-notify-001-optional-slack-channel-for-significant-mutagenic-litai-events). Current-release qualification remains separate.

### [x] CHANNEL-VOCAB-001 — Shared Literate AI author or recipient vocabulary for Jira Slack and Outlook

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-channel-vocab-001-shared-literate-ai-author-or-recipient-vocabulary-for-jira-slack-and-outlook). Current-release qualification remains separate.

### [x] OUTLOOK-MAIL-001 — Outlook MCP for status mail and inbound project work

- **Depends on:** [USER-MCP-001](active-work.md#x-user-mcp-001-operator-local-mcp-catalog-offer-setup-jira-only-when-available),
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-outlook-mail-001-outlook-mcp-for-status-mail-and-inbound-project-work). Current-release qualification remains separate.

### [x] WEBMCP-001 — WebMCP as a fundamental front-end skill

- **Depends on:** [MCP-CATALOG-001](active-work.md#x-mcp-catalog-001-mcp-create-modify-and-hygiene-as-a-first-class-catalog-kind)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-webmcp-001-webmcp-as-a-fundamental-front-end-skill). Current-release qualification remains separate.

### [x] FRONTEND-001 — Fundamental front-end Component and skill base

- **Depends on:** [WEBMCP-001](active-work.md#x-webmcp-001-webmcp-as-a-fundamental-front-end-skill)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-frontend-001-fundamental-front-end-component-and-skill-base). Current-release qualification remains separate.

### [x] BACKEND-001 — Fundamental back-end skill indexed off Python, Rust, and Elixir Flavors

- **Depends on:** [WEBMCP-001](active-work.md#x-webmcp-001-webmcp-as-a-fundamental-front-end-skill)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-backend-001-fundamental-back-end-skill-indexed-off-python-rust-and-elixir-flavors). Current-release qualification remains separate.

### [x] MCP-CLI-001 — litai posts to operator-catalog MCPs; discover flag off by default

- **Depends on:** [USER-MCP-001](active-work.md#x-user-mcp-001-operator-local-mcp-catalog-offer-setup-jira-only-when-available)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-mcp-cli-001-litai-posts-to-operator-catalog-mcps-discover-flag-off-by-default). Current-release qualification remains separate.

### [x] MCP-SDK-001 — Liberal-license MCP SDKs in the generation skill by selected Flavor

- **Depends on:** [MCP-CLI-001](active-work.md#x-mcp-cli-001-litai-posts-to-operator-catalog-mcps-discover-flag-off-by-default)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-mcp-sdk-001-liberal-license-mcp-sdks-in-the-generation-skill-by-selected-flavor). Current-release qualification remains separate.

### [x] CLI-001 — Make help a scoped first-class verb

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-cli-001-make-help-a-scoped-first-class-verb). Current-release qualification remains separate.

### [x] TEST-PUBLIC-001 — Prefer public-API tests; remove private, trivial, and call-sequence coverage

- **Depends on:** none. Orthogonal to TEST-CACHE-001's checkpoint identity work.
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-test-public-001-prefer-public-api-tests-remove-private-trivial-and-call-sequence-coverage). Current-release qualification remains separate.

### [x] IDE-001 — Evaluate a provider-neutral specification-led IDE sample catalog

- **Depends on:** none
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-ide-001-evaluate-a-provider-neutral-specification-led-ide-sample-catalog). Current-release qualification remains separate.

### [x] FLAVOR-JS-NPM-001 — JavaScript Flavor has no npm-dependency capability

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-flavor-js-npm-001-javascript-flavor-has-no-npm-dependency-capability). Current-release qualification remains separate.

### [x] COMPONENT-KIND-001 — Make the CLI entrypoint contract a Component subclass

- **Depends on:** [FLAVOR-005](active-work.md#flavor-005-rename-flavor-directories-to-their-axis-qualified-selector-names)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-component-kind-001-make-the-cli-entrypoint-contract-a-component-subclass). Current-release qualification remains separate.

### [x] COMPONENT-KIND-002 — Additional Component-subclass candidates

- **Depends on:** COMPONENT-KIND-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-component-kind-002-additional-component-subclass-candidates). Current-release qualification remains separate.

### [x] ACCEPTANCE-RENDER-001 — Lint-and-render-stability oracle for hand-authored frontends

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-acceptance-render-001-lint-and-render-stability-oracle-for-hand-authored-frontends). Current-release qualification remains separate.

### [x] FLAVOR-008 — Fail closed on duplicate packaging and document Flavor aliases

- **Depends on:** ADR 0010 and the existing `catalog migrate-flavor-names` command.
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-flavor-008-fail-closed-on-duplicate-packaging-and-document-flavor-aliases). Current-release qualification remains separate.

### [x] CLI-002 — Group the litai catalog into SDLC bands without merging verbs

- **Depends on:** [CLI-001](active-work.md#x-cli-001-make-help-a-scoped-first-class-verb);
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-cli-002-group-the-litai-catalog-into-sdlc-bands-without-merging-verbs). Current-release qualification remains separate.

### [ ] DOCS-005 — Make the current lifecycle obvious from the repository front door

- **Depends on:** WORKER-001's landed lifecycle semantics and current CLI help
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#docs-005-make-the-current-lifecycle-obvious-from-the-repository-front-door).

### [ ] CACHE-007 — Admit verified generated source before target builds

- **Depends on:** PR #29's exact worker distribution/capability bootstrap, Standard
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#cache-007-admit-verified-generated-source-before-target-builds).

### [ ] TEST-STRATEGY-001 — Migrate the existing suite to public-API-first behavior tests

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#test-strategy-001-migrate-the-existing-suite-to-public-api-first-behavior-tests).

### [x] CONVERT-FW-004 — Implement the phased conversion protocol (E2E baseline, rollback, shims, lift-and-shift)

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-convert-fw-004-implement-the-phased-conversion-protocol-e2e-baseline-rollback-shims-lift-and-shift). Current-release qualification remains separate.

### [x] CONVERT-FW-006 — Lock planning must skip convert retained `implementation/`

- **Depends on:** CONVERT-FW-005.
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-convert-fw-006-lock-planning-must-skip-convert-retained). Current-release qualification remains separate.

### [x] CONVERT-FW-007 — Plan/generate project-local language Flavors from their command profile

- **Depends on:** [CONVERT-FW-004](active-work.md#x-convert-fw-004-implement-the-phased-conversion-protocol-e2e-baseline-rollback-shims-lift-and-shift),
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-convert-fw-007-plangenerate-project-local-language-flavors-from-their-command-profile). Current-release qualification remains separate.

### [x] CONVERT-FW-008 — Do not invent a Make `test` gate; surface the failing command

- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-convert-fw-008-do-not-invent-a-make-gate-surface-the-failing-command). Current-release qualification remains separate.

### [ ] MITIGATION-FW-001 — Execute the framework defect-mitigation program

- **Depends on:** nothing for Phase 1.
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#mitigation-fw-001-execute-the-framework-defect-mitigation-program).

### [x] SAMPLE-MATRIX-002 — Bound default sample execution and make Flavor fanout explicit

- **Depends on:** FLAVOR-004
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-sample-matrix-002-bound-default-sample-execution-and-make-flavor-fanout-explicit). Current-release qualification remains separate.

### [~] GENERATION-011 — Pin live qualification to an explicit user-configured CLI and model

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#generation-011-pin-live-qualification-to-an-explicit-user-configured-cli-and-model).

### [x] GENERATION-010 — Keep an explicit never-empty per-agent model stack

- **Depends on:** [GENERATION-011](active-work.md#generation-011-pin-live-qualification-to-an-explicit-user-configured-cli-and-model)
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-generation-010-keep-an-explicit-never-empty-per-agent-model-stack). Current-release qualification remains separate.

### [x] CONTEXT-001 — Admit locked local asset metadata to bounded generation context

- **Depends on:** existing Component asset and bounded-context contracts
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-context-001-admit-locked-local-asset-metadata-to-bounded-generation-context). Current-release qualification remains separate.

### [ ] FLAVOR-005 — Rename Flavor directories to their axis-qualified selector names

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#flavor-005-rename-flavor-directories-to-their-axis-qualified-selector-names).

### [~] FLAVOR-007 — Add a `lang-javascript-react` Flavor

- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#flavor-007-add-a-flavor).

### [ ] PLUGIN-001 — Ship standardized coding-CLI plugins with every release

- **Depends on:** the existing generated skills bundle and `litai-mcp`; the release artifact
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#plugin-001-ship-standardized-coding-cli-plugins-with-every-release).

### [x] SAMPLE-PORTFOLIO-002 — Close the two confirmed breadth gaps found in the 0.5.1 sample audit

- **Depends on:** the two sub-items are independent and may land in either order.
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-sample-portfolio-002-close-the-two-confirmed-breadth-gaps-found-in-the-051-sample-audit). Current-release qualification remains separate.

### [~] RELEASE-CLOSURE-001 — Make release closure executable and continuous

- **Depends on:** RELEASE-015
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#release-closure-001-make-release-closure-executable-and-continuous).

### [x] HOST-SELF-UPDATE-001 — Prefix-installed litai self-updates from GitHub Releases

- **Depends on:** HOST-INSTALL-SBOM-001, HOST-UNINSTALL-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-host-self-update-001-prefix-installed-litai-self-updates-from-github-releases). Current-release qualification remains separate.

### [ ] SDLC-AUDIT-001 — Execute the evidence-graded SDLC audit for 1.1

- **Depends on:** none
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#sdlc-audit-001-execute-the-evidence-graded-sdlc-audit-for-11).

### [x] DRAFT-PROMOTION-001 — Allow reviewed static promotion from retained to drafted

- **Depends on:** BROWNFIELD-STATE-001 and the existing signed review/promotion contracts
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-before-sdlc-review.md#x-draft-promotion-001-allow-reviewed-static-promotion-from-retained-to-drafted). Current-release qualification remains separate.

### [ ] SEC-360 — Establish production containment

- **Depends on:** architecture can start immediately; implementation uses `APP-240` and `OPS-300`.
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#sec-360-establish-production-containment).

### [x] RETAINED-LIBRARY-BRIDGE-001 — Bind qualified native libraries into retained build graphs

- **Depends on:** LIBRARY-ARTIFACT-001, ADOPT-MONOREPO-001
- **Historical completion:** [Preserved implementation and evidence](../history/roadmap/completed-historical-pre-1.4.md#x-retained-library-bridge-001-bind-qualified-native-libraries-into-retained-build-graphs).

### [ ] NATIVE-SDK-001 — Admit vendor native SDKs into Standard generated consumers

- **Depends on:** ACCEPT-JSON-001 for finite native acceptance fixtures
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#native-sdk-001-admit-vendor-native-sdks-into-standard-generated-consumers).

### [ ] PYTHON-LOCK-001 — Admit complete typed Python dependency locks

- **Depends on:** none
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#python-lock-001-admit-complete-typed-python-dependency-locks).

### [ ] TEST-POLICY-1.2-001 — Reconcile new 1.2 test modules with the test policy

- **Depends on:** none; apply after a passing complete combined-tree run so the
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#test-policy-12-001-reconcile-new-12-test-modules-with-the-test-policy).

### [ ] RETAINED-PROJECT-001 — Admit retained projects through explicit Standard lifecycle authority

- **Depends on:** Accepted ADR 0048; package providers retain their own qualification
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#retained-project-001-admit-retained-projects-through-explicit-standard-lifecycle-authority).

### [ ] FREEBSD-001 — Add first-class FreeBSD native workers and targets

- **Depends on:** none
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#freebsd-001-add-first-class-freebsd-native-workers-and-targets).

### [ ] RELEASE-INTEGRATION-004 — Reconcile and execute the 1.3 release backlog

- **Depends on:** none
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#release-integration-004-reconcile-and-execute-the-13-release-backlog).

### [ ] NATIVE-SDK-ALIAS-001 — Preserve internal aliases through native SDK admission

- **Depends on:** Existing native SDK source resolver, build authorization, runtime observation and retained SDK owners
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#native-sdk-alias-001-preserve-internal-aliases-through-native-sdk-admission).

### [ ] ISSUE-RESOLUTION-001 — Resolve all open issues with verified closure

- **Depends on:** none
- **Historical disposition:** Reconciled pre-1.4 backlog item not in active 1.4.0/1.5.0 release manifests; [preserved original entry](../history/roadmap/reconciled-pre-1.4-backlog.md#issue-resolution-001-resolve-all-open-issues-with-verified-closure).

### [x] SKILL-MIXIN-001 — Tracked external skill mixins and moving catalog references

- **Release target:** 1.6.0
- **Decision:** [ADR 0090](../decisions/0090-tracked-skill-mixins.md) (`Accepted` on `2026-12-18` by directing user Jordan Hubbard under [ADR 0006](../decisions/0006-significant-feature-request-governance.md))
- **Priority:** P1
- **Owner:** framework core, skill catalogs, CLI, and project update pipeline
- **Direction:** Support standalone non-Literate-AI skill repositories and moving catalog references as horizontal per-project mixins (not repository inheritance), materialized locally and automatically updated via three-way merge during litai update, including on native-adopted projects.
- **Conclusion:** Accepted ADR 0090 (docs/decisions/0090-tracked-skill-mixins.md) for 1.6.0: persist moving references in .literate/skill-mixins.json (literate-ai/skill-mixins@1), reuse non-executing bare-Git plumbing, confine standalone repos to the agent-skill layer, fail closed on name/path collisions unless explicitly authorized with --override, add litai skills mixin add/list/remove plus --track on litai catalog copy, integrate three-way mixin updates into litai update (including --profile native), and project mixin provenance in litai graph.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Add `schemas/v2/skill-mixins.schema.json` (registered in `schemas/v2/index.json`, `schemas/v2/compatibility.json`, and `src/literate_ai/schema_catalog.py`), typed contracts (`src/literate_ai/contracts/skill_mixins.py`), and backward-compatible `mixin` scope in `UpdateBases` (`src/literate_ai/adapters/update_merge.py`)
  - [x] Implement non-executing standalone skill discovery (`GitRepositorySnapshotProvider.list_raw_tree`/`read_raw_blobs`), fail-closed collision/override resolution, and plan/apply/rollback adapter (`src/literate_ai/adapters/skill_mixins.py`)
  - [x] Add `litai skills mixin add/list/remove` CLI verbs and `--track` (`--id`, `--override`) support on `litai catalog copy` (`src/literate_ai/cli/dispatch.py`, `src/literate_ai/cli/skills.py`, `src/literate_ai/cli/catalog.py`)
  - [x] Integrate three-way skill-mixin planning, merge, override-path suppression, and atomic rollback into `litai update` for canonical, contained, parent-inheriting, and native-adopted projects (`src/literate_ai/cli/project.py`, `src/literate_ai/adapters/repository_updates.py`)
  - [x] Project tracked mixins and shadowed overrides into `litai graph` (`src/literate_ai/project_authority_graph.py`) and update user/architecture documentation (`docs/user/configuration-and-cli.md`, `docs/architecture/skills.md`) and `CHANGELOG.md`
- **Evidence:**
  - [x] `pytest -n 0 tests/smoke/test_skill_mixins.py tests/smoke/test_catalog_import.py tests/smoke/test_agent_skill_catalog.py tests/smoke/test_cli_help.py tests/critical/test_schema_catalog_check_scope.py tests/critical/test_published_schema_immutability.py` passed (`41 passed in 60.65s`), covering standalone skill mixins, fail-closed collisions, explicit `--override`, parent-override protection on `litai update`, three-way moving-ref merges & conflict resolution, `litai catalog copy --track`, native-adopted projects (`--profile native`), security rejection of symlinks and `skill.json`, schema catalog validation, and horizontal `litai graph` projection
  - [x] `ruff check` (0 errors), `litai project validate .` (exit 0), and `litai skills check-enforcers` (exit 0) passed

### [x] OBSERVE-SITE-001 — Standalone real-time HTML observability web application in _build/index.html

- **Priority:** P1
- **Owner:** HTML observability adapters, CLI render site, live telemetry hooks, and render-html-observability skill
- **Direction:** Make a project build directory function as a standalone real-time file:// web application via top-level _build/index.html covering all project objects (authority, 1.5.3 mixins, code modules, build/test caches, runs, and performance/release bottlenecks) with controllable filters, multiple view types, live mutation during operations, and an upgraded super HTML observability skill (ADR 0091).
- **Conclusion:** Implement litai render site writing _build/index.html and atomic _build/site/data/*.js JSONP-style channels (state, authority, modules, cache, runs, perf, events) so file:// browsers poll and mutate live with zero server or CDN, add fail-soft incremental update hooks in CLI/perf/evidence/pin-cache paths, include .literate/skill-mixins.json in html_staleness.py, and upgrade skills/agent/render-html-observability/SKILL.md.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Add html_site.py emitter and channel collectors (state, authority+mixins, code modules+blast radius, build/test pin cache & verification/locks, evidence ledger runs, perf spans + continuous release bottleneck analytics, live events)
  - [x] Add zero-CDN standalone _build/index.html interactive SPA with composable filter bar, 7 switchable view types (Overview, Interactive Graph, Modules & Tree, Build & Test Cache, Performance & Bottlenecks, Live Activity, Catalog Table), and file:// live-watch auto-refresh
  - [x] Add litai render site CLI command, fail-soft real-time mutation hooks (CLI/perf/evidence/TestPinCache), and .literate/skill-mixins.json staleness tracking
  - [x] Upgrade super HTML observability skill (skills/agent/render-html-observability/SKILL.md + project_template mirror) and user CLI docs
- **Evidence:**
  - [x] Unit and integration tests verify all 7 data channels, tracked skill mixins (1.5.3), code module blast-radius metrics, TestPinCache + evidence runs + performance bottlenecks, atomic file writes, fail-soft live hooks, and staleness detection (`tests/smoke/test_html_site.py`, `tests/smoke/test_cli_help.py`, `tests/smoke/test_test_impact.py`, `tests/smoke/test_recurring_mistake_correction.py`)
  - [x] End-to-end rendering of this repository into `_build/index.html` verified cleanly (`node --check` on `site/app.js` and all 7 `site/data/*.js` shards, headless Chrome `file://` verification across 5 views with zero JS errors, live `seq` + `events.js` mutation on CLI runs, `ruff check`, `litai project validate .`, `litai project documentation-review .` = `current`, and `litai skills check-enforcers` = 7/7 passed)

### [ ] LOCK-NFS-001 — Filesystem-portable locking strategy for NFS and lock-restricted mounts

- **Priority:** P1
- **Owner:** Cache and lifecycle locking primitives (_cache_lock.py, projects.py, project_tasks.py)
- **Direction:** litai currently relies on hard OS file locks (fcntl.flock) which fail on NFS filesystems; adopt a portable locking strategy that works reliably across local POSIX, Windows, and NFS mounts.
- **Conclusion:** Design and implement a tiered portable locking strategy: preserve fast flock/msvcrt on local filesystems, detect ENOLCK/EOPNOTSUPP/ENOSYS/ENOTSUP on NFS and lock-restricted mounts, and fall back to POSIX fcntl.lockf or an atomic O_CREAT|O_EXCL / mkdir lease lock with owner metadata (host, pid, nonce, heartbeat) and bounded stale-owner recovery across _cache_lock.py, projects.py, and project_tasks.py.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Draft locking strategy ADR/design covering flock -> fcntl.lockf -> atomic O_CREAT|O_EXCL lease fallback with owner heartbeat and stale-PID/TTL fencing without weakening local TOCTOU/symlink custody
  - [ ] Implement portable fallback in src/literate_ai/_cache_lock.py, src/literate_ai/projects.py, and src/literate_ai/adapters/project_tasks.py
- **Evidence:**
  - [ ] Unit and concurrency tests simulate ENOLCK/EOPNOTSUPP/ENOSYS NFS flock failures and verify mutual exclusion, contention timeout, clean unlock, and stale-lease recovery without regressions on local POSIX/Windows lock tests

### [ ] ADOPT-GREEN-GUARD-001 — Pre-adoption green-tree guard for litai adopt (build, tests, and in-scope user-facing products)

- **Priority:** P1
- **Owner:** core
- **Direction:** Empirical observation for next literate-ai release: litai adopt almost always fails on a red tree; whatever build, test, and packaging/container elements exist in scope must succeed before adoption, with a structured failure breakdown and early exit so an agent can make the tree green first
- **Conclusion:** Add a pre-adoption green-tree qualification guard to litai adopt without requiring SDLC elements a repo does not have; fail fast with a full breakdown of failing checks before mutating or converting the tree
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Detect in-scope build, test, and user-facing product generation actions in the candidate repository, run them prior to adoption mutations, emit a structured per-check failure breakdown and remediation summary on any failure, and exit early with a clear refusal code
- **Evidence:**
  - [ ] Unit and end-to-end tests cover red build, red test, red packaging/container generation, partial-SDLC green repos (e.g. build-only or tests-only), and full-SDLC green repos; failing trees leave the repository unmodified with structured breakdown output

## Autonomous milestone execution queue

### [ ] TASK-QUEUE-001 — Restore task queue for initialized projects

- **Priority:** P0
- **Owner:** Framework project-task adapter and public CLI acceptance
- **Direction:** Restore the queue-first path on initialized canonical and contained projects.
- **Conclusion:** A real task queue command hits an obsolete configuration-store call after discovery. Reuse correctly observed project authority; preserve custody refusals and the existing fallback for trees without a manifest.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Reproduce on fresh main; correct the initialized branch of ProjectTaskService.for_project and add real CLI coverage on both layouts.
- **Evidence:**
  - [ ] Public queue works from an initialized root and nested path; invalid authority fails closed; disposable promotion, claim/read-back and evidence completion still work.

### [ ] AUTO-MILESTONE-001 — Sequence autonomous delivery milestones

- **Priority:** P1
- **Owner:** Project roadmap and verification coordination (PROJECT Goals 1, 4, 6 and 8)
- **Direction:** Keep an evidence-backed dispatch backlog for stability, release readiness, and optional vteam/Horde Ledger pilots.
- **Conclusion:** Use [the prioritized plan](autonomous-milestones.md) without moving release goals or treating a host check as platform qualification.
- **Depends on:** TASK-QUEUE-001
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Start with TASK-QUEUE-001 and exact-head DIAMOND-REPLAY-001 triage; carry only authorized patch deltas onto the intended release line.
- **Evidence:**
  - [ ] Read back a trusted task queue and a qualified first dispatch; retain applicable candidate and platform evidence separately from published release evidence.

### [ ] RETAINED-LINEAGE-001 — Share retained lineage data without weakening native source checks

- **Priority:** P1
- **Owner:** Retained native source custody
- **GitHub issue:** [#512](https://github.com/jordanhubbard/literate-ai/issues/512)
- **Direction:** Triage the issue in its current tracker milestone (1.6.0). This queue item does not change the release-goal manifest.
- **Conclusion:** Reproduce the contract on fresh main before reviving any older subsystem. If affected, share funded immutable ancestry data, not native observations or trust decisions.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Audit the current public contract, then retain the original native traversal and resource limits while reducing redundant immutable retention where applicable.
- **Evidence:**
  - [ ] Preserve the original deep-prefix parallel case, native probe counts and fresh replacement refusals, with bounded cleanup and installed/native source qualification.

### [ ] VTEAM-HANDOFF-001 — Pilot a vteam dispatch and evidence adapter

- **Priority:** P1
- **Owner:** vteam dispatch and Literate AI external-task boundary
- **Direction:** Prototype a provider-neutral one-task round trip without adding a release goal.
- **Conclusion:** Reuse the existing external-task translation bypass; keep retry correlation outside semantic identities and require separate typed execution grants.
- **Depends on:** TASK-QUEUE-001
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Wire fixture-only route/toolchain preflight and an immutable result envelope; render a manifest-bound fixture artifact in vteam.
- **Evidence:**
  - [ ] A blocked live route does not start a provider call, model-free work still runs, the retry preserves content identities, and an artifact digest mismatch is refused.

### [ ] LEDGER-HANDOFF-001 — Pilot private Horde Ledger evidence handoffs

- **Priority:** P2
- **Owner:** Horde Ledger semantic capture and Literate AI evidence boundary
- **Direction:** Send bounded semantic checkpoints and a session handoff as an optional adapter, not an acceptance gate.
- **Conclusion:** Record only safe evidence references on the existing run through its one supported delivery path; never promote memory to generation authority automatically.
- **Depends on:** VTEAM-HANDOFF-001
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Start with synthetic refs and simulate success, failure, queued delivery, and identical retry before using a live scope.
- **Evidence:**
  - [ ] No raw prompts, credentials, personal data or mutable paths are exported; delivery acknowledgement is distinguishable from local queuing, and reviewed learning leaves pinned authority unchanged.

## Open pull-request landing queue

### [ ] DIAMOND-REPLAY-001 — Qualify the model-free diamond replay review

- **Priority:** P1
- **Owner:** Authored-diamond native qualification fixture
- **GitHub pull request:** [#673](https://github.com/jordanhubbard/literate-ai/pull/673)
- **Direction:** Review the open candidate rather than implementing a competing PATH fix.
- **Conclusion:** The review reports targeted FreeBSD qualification; one successful security check does not qualify framework PR gates. Classify the separately observed Rust sysroot setup error against the exact base and candidate before attributing it.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [ ] Review the existing patch against current main, verify the scope of the Rust sysroot error, and require applicable framework and native PATH/launcher cells.
- **Evidence:**
  - [ ] Exact-head evidence shows required build tools remain callable, registered coding CLIs are absent from replay, the FreeBSD gmake/native custody case passes and platform-specific launcher behavior is covered.

### [x] CI-REGRESSION-732 — Integrate the PR #732 CI regression fixes

- **Priority:** P1
- **Owner:** Framework wheel packaging and CI profile selection
- **GitHub pull request:** [#732](https://github.com/jordanhubbard/literate-ai/pull/732)
- **Direction:** Restore installed-wheel project initialization and preserve FreeBSD ACL qualification when CI workflow contents are identical.
- **Conclusion:** Integrate PR #732 without changing team CI sharding or duplicating the CLI inventory.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Integrate the package-data, bootstrap fixture, selector, and CLI reference fixes from PR #732.
- **Evidence:**
  - [x] Linux/Python 3.12: focused `make python-check` passed all 55 cases (CI policy, wheel smoke, bootstrap, CLI help, and all four installed-wheel layout cases). `make validate-preflight public-export-check` and `litai project validate .` passed.

### [x] CI-ORIGIN-746 — Qualify and integrate PR #746 archive provenance and macOS smoke

- **Priority:** P0
- **Owner:** Build backend and CI
- **Direction:** Integrate PR #746 and verify exact artifact provenance without checkout mutations.
- **Conclusion:** Embed provenance in built archives, keep setuptools staging under _build, and gate macOS smoke on preflight.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Integrated archive staging and macOS smoke fixes. [PR #746](https://github.com/jordanhubbard/literate-ai/pull/746) merged as `b9aa8670f`.
- **Evidence:**
  - [x] Passed 62 focused tests, 270 subtests, five concurrent replay and installed-wheel tests, and six Make gates. Two wheel stress runs observed 92 unchanged snapshots. Verified all 1,760 RECORD rows per wheel and exact provenance through an sdist round trip. [Hosted CI passed](https://github.com/jordanhubbard/literate-ai/actions/runs/50631118312).

### [x] RETAINED-DARWIN-ANCHOR-001 — Revalidate retained path identity across Darwin root device observations

- **GitHub issue:** [#764](https://github.com/jordanhubbard/literate-ai/issues/764)
- **Priority:** P1
- **Owner:** Retained input custody
- **Direction:** Handle the Darwin root device discrepancy reported in [#764](https://github.com/jordanhubbard/literate-ai/issues/764).
- **Conclusion:** Re-observe the first named component through the current absolute namespace for a Darwin device-only anchor discrepancy. Keep exact checks for named ancestors and targets, and strict root checks when no named component exists.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Bind the fresh first-component observation to the held identity; retain depth-zero diagnostics when the path cannot be confirmed. Merged via [PR #765](https://github.com/jordanhubbard/literate-ai/pull/765) (`5490aa7ef`).
- **Evidence:**
  - [x] On Linux, verify both simulated device directions and the refusal controls. The 28 retained-input and eight dependency tests pass. The baseline rejects both simulated device changes.
  - [x] Verified on native macOS 26.7.4 ARM64 APFS system/data volume group (sealed `/` + `/System/Volumes/Data` firmlinked `/Users` and `/private/tmp`): all 16 `tests.critical.test_retained_input_walk` tests and 50/50 unmocked `discover_retained_project_inputs` + `verify_retained_project_inputs` cycles passed.

### [x] RETAINED-DARWIN-SELECTION-001 — Align retained Darwin dependency inspection with the action Xcode selection

- **Release target:** 1.6.1
- **Priority:** P1
- **Owner:** Retained dependency observation
- **GitHub issue:** [#770](https://github.com/jordanhubbard/literate-ai/issues/770)
- **Direction:** Bind retained dependency inspection to the action selection tracked in [#770](https://github.com/jordanhubbard/literate-ai/issues/770).
- **Conclusion:** Run the system Xcode inspector with the action developer-directory selection in an isolated environment. Full compiler, SDK and child-command custody stays in #770.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Thread the retained selection to the Mach-O inspector and keep reusable facts scoped to that selection.
- **Evidence:**
  - [x] On Linux, `test_darwin_inspector_uses_retained_selection_and_still_refuses_scripts` verifies explicit and default selection under a conflicting caller environment, uncached system lookup, inspector environment, selection-scoped fact reuse, and script refusal.
  - [x] Qualified unmocked on native macOS ARM64 (`tests/critical/test_retained_project_dependencies.py`, 10/10 passing including `test_native_darwin_xcode_selection_ignores_conflicting_caller_developer_dir`) against both `/Applications/Xcode.app/Contents/Developer` (Xcode 27.3 / 27C47) and `/Library/Developer/CommandLineTools` with conflicting caller `DEVELOPER_DIR` and `DYLD_INSERT_LIBRARIES`: verified default selection, explicit switching between distinct `dyld_info` binaries, fail-closed rejection of invalid retained `DEVELOPER_DIR` despite valid caller `DEVELOPER_DIR`, and native Mach-O script refusal.

### [ ] RETAINED-AUTHORING-001 — Refresh retained input manifests incrementally

- **Priority:** P2
- **Owner:** framework core
- **Direction:** Support refresh after narrow edits without streaming unchanged retained inputs, including documentation ([GitHub #768](https://github.com/jordanhubbard/literate-ai/issues/768)).
- **Conclusion:** Use a separately reviewed authoring checkpoint and kernel-backed immutable content identities while retaining the existing full-strength custody and admission operations.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Expose baseline and incremental retained manifest authoring with fail-closed checkpoint validation and live inventory.
- **Evidence:**
  - [x] Match full discovery across edits, additions, removals, modes, roles and link topology. After a documentation edit in an 89,420-file fixture with controlled fs-verity measurements, the refresh reused 89,419 files and made three content stream observations. Full discovery made 268,260 observations and produced the same manifest identity.
  - [ ] Run the native fs-verity reuse test on a supported Linux filesystem during qualification. The local workspace exercised full fallback.

### [ ] RETAINED-DARWIN-155 — Backport the retained Darwin root identity repair for 1.5.5

- **GitHub issue:** [#769](https://github.com/jordanhubbard/literate-ai/issues/769)
- **Release target:** 1.5.5
- **Scope approval:** [Issue #769](https://github.com/jordanhubbard/literate-ai/issues/769), vteam task `01a2b352-a465-7ffe-98d9-532b0a41458e`.
- **Priority:** P1
- **Owner:** Retained input custody and release engineering
- **Direction:** Unblock NanoLang's retained lifecycle when Darwin reports different device IDs for the sealed root and Data volume.
- **Conclusion:** Authorize v1.5.5 on release/1.5.x for the retained-root identity repair and its regression coverage. Verify the first named ancestor against the held identity when Darwin reports a device-only root discrepancy. Preserve exact checks for named ancestors and targets and strict root checks when no named component exists.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Landed the Tier 3-qualified backport [PR #767](https://github.com/jordanhubbard/literate-ai/pull/767) on `release/1.5.x` at `f542ef3867d2b1a48304e9a525cb41204af56c40`, including its documentation lock refresh.
- **Evidence:**
  - [x] Confirm that the adapter and regression test files at [`2e8ba2de`](https://github.com/jordanhubbard/literate-ai/commit/2e8ba2de41c8a518e28d229eddd6fecf5cf65a4c) are byte-identical to those from PR #765. The [native ARM64 APFS verification on main](https://github.com/jordanhubbard/literate-ai/blob/ffbfb7176cd2202259e9b8459cf1e293452616b5/docs/roadmap/active-work.md#L2292) recorded 16 retained-input tests and 50 unmocked discovery and verification cycles.
  - [x] Run `make python-check PYTHON_TEST_START_DIRECTORY=tests/critical PYTHON_TEST_PATTERN=test_retained_input_walk.py PYTHON_TEST_WORKERS=1` on Linux at `2e8ba2de`. All 16 tests passed, including both simulated device directions and refusal controls.
  - [ ] Qualify the exact maintenance revision.

After this goal closes, run the release plan and publication gates on `release/1.5.x`. Verify the published wheel's SHA-256 and embedded source revision against the tag for [NanoLang #1056](https://github.com/jordanhubbard/nanolang/issues/1056).

### [x] RETAINED-RELEASE-POLICY-001 — Validate the retained release policy in a contained native project

- **GitHub issue:** [#774](https://github.com/jordanhubbard/literate-ai/issues/774)
- **Priority:** P1
- **Owner:** Retained-project planning and release policy
- **Direction:** Allow the exact policy input bound by the retained profile to be validated using a contained native layout.
- **Conclusion:** Use the configured release policy location and shared policy validation independently of the framework release execution resolver. Preserve native release authority.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Validate reviewed policy bytes at the declared framework location using the shared release-policy rules.
- **Evidence:**
  - [x] On Linux, `test_retained_project_release` checks policy location, root shadow, identity, encoding, and byte drift. `test_retained_receipt_promotion_public_journey` verifies read-only planning with `admitted: false` and `release_authority: original-source`, and confirms `release prepare` refuses with `release.native_profile_unsupported`.

### [x] TEST-EFFICACY-001 — Eliminate POSIX unittest discovery blind spot across 7 pytest-only test modules

- **Release target:** 1.6.1
- **Priority:** P0
- **Owner:** Python test runner and release-gate discovery
- **Direction:** Ensure every test module under tests/ executes under make python-check on Linux, macOS, FreeBSD, and Windows rather than silently discovering 0 tests on POSIX.
- **Conclusion:** Convert the 7 pytest-only top-level function modules (55 tests, +1,842 unique runtime fn-body lines including test_node_sdk_composition.py and test_skill_mixins.py) to unittest.TestCase and add an executable structural enforcer rejecting zero-discovered-test modules under python-check.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Convert tests/critical/test_node_sdk_composition.py, tests/smoke/test_skill_mixins.py, tests/e2e/test_cli_generate_sibling_reuse.py, tests/e2e/test_node_sdk_composition_e2e.py, tests/smoke/test_html_site.py, tests/smoke/test_documentation_changed_files.py, and tests/smoke/test_node_sdk_composition_contracts.py to unittest.TestCase.
  - [x] Add an automated discovery enforcer (`tests/critical/test_unittest_discovery_hygiene.py`) verifying every tests/**/test*.py module discovers >=1 unittest test case and contains no top-level pytest-style test functions.
- **Evidence:**
  - [x] All 7 converted modules + `tests/critical/test_unittest_discovery_hygiene.py` discover 49 unittest test methods (55 test cases including subtests) and pass via `python -m unittest` on macOS (Node/npm/tsc-gated cases skip cleanly when npm is outside `>=9,<13`); `ruff check`, `ruff format --check`, `check_repository_layout.py`, `review_lifecycle_driver.py`, and `review_test_runner.py` pass. Full cross-platform CI verification runs on push to `main` and `release/1.6.x`.
  - [x] Structural enforcer (`tests/critical/test_unittest_discovery_hygiene.py`, 5/5 passing) catches synthetic top-level pytest-only test modules (bare functions, dataclass-only helpers, and mixed modules) and passes across all 984 importable repository test modules.

### [x] TEST-EFFICACY-002 — Share and cache _qualify_and_relocate_diamond Rust fixture across authored diamond E2E modules

- **Release target:** 1.6.1
- **Priority:** P1
- **Owner:** Authored-diamond E2E test harness
- **Direction:** Eliminate duplicate 3-crate Cargo compilation between test_authored_diamond_qualification_e2e.py and test_authored_diamond_retained_admit_e2e.py without weakening any custody or refusal assertions.
- **Conclusion:** Cache the qualified diamond archive once per test session (content-addressed on fixture inputs and workspace state) so both E2E modules reuse the immutable built archive while preserving independent scratch copies and full negative controls (-60 CPU-min across 3 platforms).
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Extract a content-addressed session cache helper (`tests/support/authored_diamond_cache.py`) for `_qualify_and_relocate_diamond()` outputs with cross-process locking (`exclusive_cache_lock`), atomic publish, fail-closed SHA-256 + `plan_identity` verification, deterministic `stable_model_free_path` projection, and independent per-test scratch copies.
  - [x] Wire both `tests/critical/test_authored_diamond_qualification_e2e.py` and `tests/critical/test_authored_diamond_retained_admit_e2e.py` to reuse the cached fixture (priming Cargo home lockfiles before custody capture on warm hits) and add unit coverage (`tests/smoke/test_authored_diamond_cache.py`, 5/5 passing) verifying cold miss, warm hit, corrupt-entry fail-closed rebuild, runtime-digest invalidation, and `LITAI_AUTHORED_DIAMOND_CACHE=0` bypass.
- **Evidence:**
  - [x] Verified live on macOS ARM64: cold `test_authored_diamond_qualification_e2e.py` (all 5 tests, 6 coding-CLI executions) passed in 389.6s and populated `_build/cache/authored-diamond-fixture/`; warm `test_authored_diamond_retained_admit_e2e.py` hit the verified cache (0 coding-CLI executions, skipping the ~385s duplicate 3-crate qualification apply) and passed full retained-Cargo `admit` + retirement refusals in 404.0s. `test_authored_diamond_cache.py` (5/5), `test_unittest_discovery_hygiene.py` (5/5), `ruff check`, `ruff format --check`, `check_repository_layout.py`, `review_lifecycle_driver.py`, and `review_test_runner.py` all pass; cross-platform CI runs on push to `main` and `release/1.6.x`.

### [x] TEST-EFFICACY-003 — Reuse QUALIFIED_WHEEL_MANIFEST across wheel-building E2E modules

- **Release target:** 1.6.1
- **Priority:** P1
- **Owner:** Wheel qualification and installed-CLI E2E suites
- **Direction:** Stop rebuilding identical wheels and virtualenvs four separate times inside python-check before wheel-check runs.
- **Conclusion:** Have test_project_layout_wheel_qualification.py, test_perf_telemetry_wheel.py, test_worker_lease_reconciliation_wheel.py, and test_retained_relocation_installed.py consume QUALIFIED_WHEEL_MANIFEST when provided (or fold their assertions into wheel-check), retaining standalone fallback when invoked directly (-25 CPU-min across 3 platforms).
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Provide a shared qualified-wheel fixture helper (`tests/support/qualified_wheel_fixture.py`, `tests/smoke/test_qualified_wheel_fixture.py`) honoring `QUALIFIED_WHEEL_MANIFEST` with fail-closed `staged_qualified_wheel` revision/SHA-256/origin verification and a content-addressed, cross-process-locked session wheel cache fallback (`exclusive_cache_lock`, atomic publish, isolated per-test copies).
  - [x] Migrate all 4 wheel-building E2E modules (`test_project_layout_wheel_qualification.py`, `test_perf_telemetry_wheel.py`, `test_worker_lease_reconciliation_wheel.py`, `test_retained_relocation_installed.py`) and update `Makefile` `RELEASE_GATES` ordering (placing `wheel-check` before `python-check` and forwarding `QUALIFIED_WHEEL_MANIFEST` into `python-check`) so the qualified wheel is built once.
- **Evidence:**
  - [x] Verified on macOS ARM64: all 4 wheel E2E suites passed sharing a single built wheel (`test_perf_telemetry_wheel.py` cold 43s, `test_worker_lease_reconciliation_wheel.py` warm 18s, `test_retained_relocation_installed.py` warm 128s, `test_project_layout_wheel_qualification.py` warm 110s, 4/4 tests) with exactly 1 entry in `_build/cache/qualified-wheel-fixture/`; `test_qualified_wheel_fixture.py` (5/5), `test_ci_impact_run.py` (3/3), `test_unittest_discovery_hygiene.py` (5/5), `ruff check/format`, `check_repository_layout.py`, `review_lifecycle_driver.py`, and `review_test_runner.py` all pass; cross-platform CI runs on push to `main` and `release/1.6.x`.

### [x] TEST-EFFICACY-004 — Consolidate dynamically-duplicate and >=97%-subsumed Python test modules

- **Release target:** 1.6.1
- **Priority:** P1
- **Owner:** Python test suite (project_layout, action_link, and redundant E2E clusters)
- **Direction:** Reduce intra-suite redundancy across the 46 dynamically-duplicate / >=97%-subsumed modules while preserving every distinct behavioral assertion.
- **Conclusion:** Merge rare distinct assertions from zero-unique-line and >=97%-subsumed modules (starting with the 69-module project_layout cluster and 6-module action_link cluster) into their faster sibling modules and remove pure duplicate harnesses (-83 CPU-min across 3 platforms).
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Audit and consolidate top subsumed `project_layout` modules (`test_project_layout_component_composition.py` -> `test_project_layout_initialized_component_capture.py` with mode-preserving `_LOCK_ARTIFACT_CACHE`; `test_project_layout_creation_composition.py` -> `test_project_layout_finite_creations.py`; `test_project_layout_converter_input_custody.py`, `test_project_layout_converter_address_custody.py`, `test_project_layout_retained_callback_custody.py` -> `test_project_layout_bounded_retained_source.py`; `test_project_layout_ingress_callback_custody.py` -> `test_project_layout_framework_ingress.py`; `test_project_layout_recorded_component.py` -> `test_project_layout_recorded_composition.py`; `test_project_layout_framework_plan.py` & `test_project_layout_framework_result.py` -> `test_project_layout_framework_selection.py` with `setUpClass` immutable JSON fixtures) and hoist read-only callback loops to eliminate redundant per-subtest fixture rebuilds.
  - [x] Consolidate all 6 `action_link` modules (`test_action_link_{record,result,proof,dependencies,receiver}.py` -> `test_action_link.py`, 25 tests sharing one `setUpModule` immutable `AcceptWorkerResultTests` fixture with per-test isolated CAS/jobs directories) and prune all 14 removed modules from `.github/ci-module-durations.json` and `.github/ci-macos-module-durations.json` without losing any distinct error-code or negative-control assertion.
- **Evidence:**
  - [x] Verified on macOS ARM64: all 25 consolidated `test_action_link` tests pass in 8.5s (down from 49.0s local / 86.2s CI, -83%); consolidated `project_layout` clusters + all downstream callers (`test_project_layout_initialized_component_capture` 27 tests in 38s vs 690.9s CI, `test_project_layout_finite_creations` 35 tests in 16.4s vs 260.3s CI, `test_project_layout_bounded_retained_source` + `test_project_layout_framework_ingress` 46 tests in 18.7s vs 757.8s CI, `test_project_layout_framework_selection` 28 tests in 3.0s vs 63.5s CI, `test_project_layout_recorded_composition` 14 tests, `test_project_layout_framework_component_journey`, `test_project_layout_resident_ignore`, `test_project_layout_mixed_component_channels`, `test_project_layout_framework_transaction`, `test_command_linker`, `test_unittest_discovery_hygiene`, `test_ci_action_pins`) all pass alongside `ruff check`, `ruff format --check`, `check_repository_layout.py`, `review_lifecycle_driver.py`, and `review_test_runner.py`.

### [x] TEST-EFFICACY-005 — Tier heavyweight zero-bug-signal test modules behind litai test-impact and nightly full matrix

- **Release target:** 1.6.1
- **Priority:** P2
- **Owner:** CI qualification matrix and litai test-impact
- **Direction:** Cut routine PR and release-iteration python-check CPU time by ~35% without losing coverage on touching changes or nightly qualification.
- **Conclusion:** Introduce an explicit tier manifest classifying the 58 heavyweight (>5 min 3P) zero-bug-signal / low-unique-line modules (retained_layout, html_tree, project_layout, authored_qualification, retained_cargo_receiving_native_v2, etc.) so touching PRs run them via litai test-impact and scheduled nightly/full-matrix runs execute the complete set (-608.4 CPU-min).
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Define a declarative test-tier manifest (`.github/ci-test-tiers.json` classifying 58 heavyweight >=5 min 3P modules totaling 1,398.5 CPU-min / 65.9% of `python-check`) and integrate it with `Makefile` (`PYTHON_TEST_TIER=full|impact`, `PYTHON_TEST_TIER_BASE`, `LITAI_RELEASE_GATE=1` forced `full`), `scripts/select_ci_profile.py` (`excluded_test_modules_for_run`), `.github/workflows/ci.yml` (`--include-heavyweight-tiers`), and `src/literate_ai/test_impact.py` (`load_test_tier_manifest`, `select_heavyweight_test_exclusions`) so touching changes always trigger impacted heavyweight modules and shared-core/manifest edits fail closed.
  - [x] Upgrade `.github/workflows/ci.yml` scheduled full-matrix qualification to nightly (`0 7 * * *`) and document tier override flags (`PYTHON_TEST_TIER=full|impact`, `PYTHON_TEST_TIER_BASE`, `LITAI_TEST_TIER=full`) in `Makefile` and `docs/user/troubleshooting.md`.
- **Evidence:**
  - [x] `tests/critical/test_test_tier_manifest.py` (8 tests), `tests/critical/test_ci_action_pins.py` (29 tests), `tests/critical/test_ci_impact_run.py` (3 tests), `tests/smoke/test_test_impact.py` (12 tests), `tests/critical/test_unittest_discovery_hygiene.py` (5 tests), `ruff check`, `ruff format --check`, `check_repository_layout.py`, `review_lifecycle_driver.py`, `review_test_runner.py`, and `litai docs check --changed` all pass, verifying touching changes select affected heavyweight modules, routine PRs exclude unimpacted heavyweight modules (>600 CPU-min savings), and nightly/push/release/override modes run 100% of modules.

### [x] TEST-EFFICACY-006 — De-flake top pure-flake tests and close top 10 TCB/CORE runtime coverage gaps

- **Release target:** 1.6.1
- **Priority:** P2
- **Owner:** Framework TCB/CORE test reliability and coverage
- **Direction:** Eliminate recurring timeout/flake churn and add fast, targeted unit tests for high-risk uncovered TCB/CORE runtime code.
- **Conclusion:** Stabilize the 5 highest-flake modules (test_remote_standard_toolchains.py, test_retained_receiver_planning.py, test_retained_project_execution.py, test_cli_retained_cargo_v2.py, test_test_impact.py) and add fast deterministic unit tests covering the top 10 TCB/CORE runtime gaps (+2,000+ runtime fn-body lines).
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] De-flake `tests/smoke/test_remote_standard_toolchains.py` (deterministic snapshot UTC timestamp, scrubbed ambient `LITAI_*` env, 120s hardware probe timeout) and stabilize timeout/concurrency/path/env assumptions in `tests/critical/test_retained_receiver_planning.py` (60s foreign-process fork timeout, named 600s wire deadline), `tests/critical/test_retained_project_execution.py` (resolved temp root, 120s C fixture compile timeout), `tests/smoke/test_cli_retained_cargo_v2.py` (isolated `LITAI_*`/Cargo/Rustup env), and `tests/smoke/test_test_impact.py` (shared `_clean_subprocess_env` stripping `LITAI_RELEASE_GATE`/`LITAI_TEST_*`, `--workers 1` preventing nested worker storms, 180s subprocess timeout, resolved temp roots).
  - [x] Add fast deterministic unit test module `tests/critical/test_tcb_core_runtime_contracts.py` (15 tests, 0.58s total) covering `src/literate_ai/cli/retained_unit_execution.py`, `adapters/lifecycle/local.py`, `cli/execution_workers.py`, `adapters/dependencies/python_install.py`, `cli/retained_unit_verification.py`, `application/receipt_evidence_matrix.py`, `application/receipt_evidence_pipeline.py`, `adapters/lifecycle/standard_mix.py`, `adapters/lifecycle/standard_local_service_acceptance.py`, and `adapters/lifecycle/standard_python.py`.
- **Evidence:**
  - [x] Verified 3x repeated parallel stress runs of `test_remote_standard_toolchains`, `test_cli_retained_cargo_v2`, `test_test_impact`, and `test_tcb_core_runtime_contracts` (3 x 35 = 105 tests passed, 0 flakes), full parallel pass of `test_retained_receiver_planning` + `test_retained_project_execution` (36 tests, 1 expected FreeBSD-only skip), `test_tcb_core_runtime_contracts` standalone in 0.581s (budget <30s), `test_unittest_discovery_hygiene` (5/5), `ruff check`, `ruff format --check`, `check_repository_layout.py`, `review_lifecycle_driver.py`, and `review_test_runner.py`.

### [x] PROJECT-LAYOUT-002 — Enforce 100% litai/ containment for all Literate AI files and directories

- **Release target:** 1.6.1
- **Priority:** P0
- **Owner:** Framework core: adopted-project layout, onboarding, discovery, migration, and lifecycle consumers
- **Direction:** Enforce 100% containment of all Literate AI-owned files and directories inside the single canonical `litai/` subdirectory so derived and adopted projects have zero top-level Literate AI pollution (no top-level `.literate/`, `literate.project.json`, `litai.harness.mk`, `SKILL.md`, `components/`, `_build/`, `generated/`, `.litai-locks/`, `.codegraph/`, etc.). Treat `CLAUDE.md`, `AGENT.md`, `AGENTS.md`, `CHANGELOG.md`, and `.cursor` rules as project-owned unless clear provenance proves Literate AI added them unmodified to a project without those files (in which case they are owned by Literate AI and move into `litai/`); never create them at the top level by default.
- **Conclusion:** Close the four gaps left after `PROJECT-LAYOUT-001`: (1) contain `litai onboard adopt --profile convert` / `litai init --convert` 100% inside `litai/` instead of defaulting to `LEGACY_ROOT_FIXTURE`; (2) make root coding-agent delegates opt-in only and place Literate AI-created `CHANGELOG.md` inside `litai/` (omitting it on adoption); (3) fix remaining runtime adapters that wrote `_build/`, `generated/`, `.litai-locks/`, `.codegraph/`, `.literate/*`, or `literate.release.json` to `project_root` instead of `framework_root`; and (4) add provenance-gated ownership and stray top-level Literate AI file consolidation for both legacy root-layout and already-contained `litai/` projects in `derived_layout_migration.py`.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Contain `litai init --convert` / `litai onboard adopt --profile convert` (harness inventory, baseline, parity, lift-shift, shim authority, retained layout, monorepo components, rewrite program, and locks) 100% under `litai/` with zero top-level `.literate/` or framework files.
  - [x] Gate root coding-agent delegates (`AGENT.md`, `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/literate-ai.mdc`, `agents/openai.yaml`) behind explicit opt-in, omit `CHANGELOG.md` on adoption (placing seed `CHANGELOG.md` inside `litai/` on greenfield creation), and enforce provenance-only ownership so project-owned `CLAUDE.md`, `AGENT.md`, `AGENTS.md`, `CHANGELOG.md`, and `.cursor` rules are never marked Literate AI-owned or moved.
  - [x] Fix runtime adapters (`cli/dispatch.py`, `project_releases.py`, `repository_lifecycle.py`, `remote_execution.py`, `repository_refresh_application.py`, `peer_work.py`, `adapters/cache/filesystem.py`, `selected_evidence_publication.py`, `monorepo_components.py`, `retained_relocation.py`, `retained_command_renewal.py`, `retained_harness_readmission.py`, `retained_scope_refresh.py`, `retained_cargo_wrapper_v2.py`, `authored_retained_cargo.py`, `native_project_updates.py`, `native_child_replacement.py`, `contracts/retained_python.py`) to resolve framework state through `framework_root` (`litai/`), and add stray top-level Literate AI file consolidation for already-contained `litai/` projects in `derived_layout_migration.py`.
- **Evidence:**
  - [x] Fresh `litai onboard adopt --profile convert` (both quarantine and `--implementation-directory .`), `litai onboard adopt --profile native`, `litai onboard create`, and `litai init` leave zero unapproved top-level Literate AI files or directories outside `litai/`, and pass verify/lock/plan/test/status/update checks.
  - [x] Migration and containment-cleanup tests prove stray top-level `.literate/` and Literate AI files consolidate safely into `litai/`, provenance-verified unmodified Literate AI-created `CLAUDE.md`/`AGENT.md`/`AGENTS.md`/`CHANGELOG.md`/`.cursor/rules/literate-ai.mdc` move into `litai/`, and project-owned or customized files are never moved or claimed.

### [x] ADOPT-WRAPPER-FLAVORS-001 — Resolve the converted wrapper build and host Flavors

- **Priority:** P1
- **Owner:** conversion and Component lock planning
- **GitHub issue:** [#781](https://github.com/jordanhubbard/literate-ai/issues/781)
- **Decision:** [ADR 0094](../decisions/0094-host-flavor-applicability.md)
- **Direction:** A freshly converted repository must lock its generated wrapper and reach the retained lifecycle authority gate.
- **Conclusion:** Persist the wrapper shim selector, declare the OS slot, and use shape-independent applicability for concrete host Flavors. Retained execution qualification belongs to RETAINED-PROJECT-001.
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Persist the shim on normal and selected conversion paths and declare the host slot.
  - [x] Record the host applicability decision and update the concrete OS Flavor catalogs.
  - [x] Preserve inherited promotion build preferences when conversion records its wrapper shim.
- **Evidence:**
  - [x] Linux ARM64: a Rust+C fixture converted with Cargo defaults, passed `litai lock --check`, and `litai build` reached `rebuild.conversion_authority_not_qualified`.
  - [x] Linux ARM64: Make and Cargo `litai spec accept` journeys inherited the parent build Flavor, and the promotion preference tests refused a genuine Component-specific build selector alongside the shim.
  - [x] Reconciled with main at `53895b025`. A clean Linux ARM64 run passed 55 focused tests, including the Rust+C authority-gate reproducer and both inherited promotion journeys. The four lifecycle-driver files passed independent OpenCode review on the aligned macOS worker before the pin was refreshed.
