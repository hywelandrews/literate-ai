# Changelog

## Unreleased

- Backport the Darwin retained-root device re-observation and its regression tests ([#764](https://github.com/jordanhubbard/literate-ai/issues/764)).

## 1.5.4 - 2026-12-20

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.5.4/README.md)

### Performance, CI Velocity & Packaging Reliability (`PERF-GAPS-154`)

- **Zero-mutation distribution provenance embedding (`#746`):** Replace in-place checkout writes of `src/literate_ai/_distribution_origin.json` with out-of-tree archive injection in `tools/build_backend/literate_ai_build_backend.py` and staged sdist generation in `tools/build_backend/staged_sdist.py` (`pyproject.toml`, `tests/smoke/test_wheel_smoke.py`). Parallel `pip wheel` / `pip install --no-build-isolation` builds can no longer race or leave untracked provenance files in the working tree while continuing to embed exact commit/version provenance inside built wheels and sdists.
- **macOS Python 3.14 smoke gate hygiene (`#746`):** Configure `gates: "tests"` on the `macos-latest / Python 3.14 (smoke)` cell and gate `macos-qualification` on `preflight` in `.github/workflows/ci.yml` (`tests/critical/test_ci_action_pins.py`) so the macOS smoke cell skips redundant `validate-preflight` / `public-export-check` / `tools-install` work already proven by `preflight`.
- **Lazy CLI & contract barrels — 7.2x faster CLI startup and restored targeted test selection (`#747`):** Convert `src/literate_ai/cli/__init__.py`, `src/literate_ai/contracts/__init__.py`, `src/literate_ai/contracts/executable_components/__init__.py`, and `src/literate_ai/source_to_specification/__init__.py` to PEP 562 lazy `__getattr__` exports; extract zero-adapter argparse builders into `src/literate_ai/cli/_parsers.py`; and defer heavy adapter/exception imports in `src/literate_ai/cli/dispatch.py` and CLI subcommand handlers (`cli/{flavor,design,release,docs_impact,tasks,worker_provisioning,worker_registry}.py`). Reduces `litai --help` cold startup from ~719 ms to ~100 ms and restores `plan_test_impact` leaf-module skip rates from 0% to >75% (cutting the `src/literate_ai/cli/dispatch.py` static import closure from 183 to 71 modules; `tests/critical/test_v154_perf_and_release_gaps.py`).
- **Tier-3 slow-shard expansion (`.github/ci-matrix.json`, `.github/workflows/ci.yml`, `#747`):** Expand `ubuntu-latest / Python 3.14` from 2 to 4 LPT shards (`1/4..4/4`, `budget_minutes: 25`, `gates: "tests"` on shards 2–4) and `Windows / Python 3.12 / tests` from 3 to 6 shards (`--splits 6`, native receiver isolated on shard 6) to eliminate the primary Tier-3 critical-path bottlenecks.
- **Content-addressed qualified release artifact reuse (`scripts/qualify_release_files.py`, `#747`):** Atomically persist `_build/qualified-release/<HEAD>/manifest.json` + `.host-stamp.json` so repeated `litai release check` runs at the exact same clean `HEAD` and Python/platform stamp reuse verified wheel and plugin archive bytes after full SHA-256 verification, failing closed on any mismatch or tampering (bypass via `--force` or `LITAI_FORCE_RELEASE_ARTIFACTS=1`).

## 1.5.3 - 2026-12-19

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.5.3/README.md)

- **Filesystem-portable NFS locking (`LOCK-NFS-001`):** Add `src/literate_ai/_portable_lock.py` implementing a three-tier POSIX locking strategy (`fcntl.flock` -> `fcntl.lockf` -> atomic `O_CREAT | O_EXCL` `<lock>.nfs-lease` sidecar with JSON owner metadata, race-free dead-PID/TTL stale-lease recovery, and `LITAI_LOCK_STRATEGY` / `LITAI_NFS_LOCK_STALE_SECONDS` configuration) across all five locking sites (`_cache_lock.py`, `projects.py`, `adapters/authority.py`, `adapters/host_self_update.py`, `adapters/project_tasks.py`) while preserving Windows `msvcrt.locking` and local POSIX fast paths (`tests/critical/test_portable_nfs_lock.py`).
- **Pre-adoption green-tree guard for `litai onboard adopt` (`ADOPT-GREEN-GUARD-001`):** Add `src/literate_ai/adapters/adoption_green_guard.py` and wire upfront isolated verification of all detected in-scope build, test, and user-facing product generation steps (packages, wheels, containers) into `litai onboard adopt --apply` (without demanding absent SDLC elements). Red repositories exit early (`operator.adopt_tree_not_green`) with a complete secret-redacted per-check failure breakdown in both human and JSON (`error.details.green_guard`) output while leaving the target repository unmodified (`--skip-green-guard`, `--green-guard-timeout-seconds`; `tests/e2e/test_adoption_green_guard.py`).
- **Tracked external skill mixins and moving catalog references (`SKILL-MIXIN-001`, ADR 0090):** Add horizontal per-project skill composition without changing repository lineage (`schemas/v2/skill-mixins.schema.json`, `src/literate_ai/contracts/skill_mixins.py`, `src/literate_ai/adapters/skill_mixins.py`). Ship `litai skills mixin add|list|remove` for standalone non-Literate-AI agent-skill repositories (non-executing bare-Git discovery, agent-skill layer confinement rejecting `skill.json`, symlink/submodule rejection, fail-closed collision handling with explicit `--override TARGET[=SOURCE]`, and native-adopted `--profile native` support) plus `--track` on `litai catalog copy`; integrate moving-ref three-way merges (`UpdateBases` `"mixin"` scope) and override-path protection into `litai update`; and project tracked mixins horizontally as `mixin:<id>` nodes (`mixin-provides` / `shadowed-by`, never `repository-parent`) in `litai graph`.

## 1.5.2 - 2026-12-16

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.5.2/README.md)

### Lifecycle-Driver TCB Narrowing, Test Setup Subtraction & Structural Mistake Enforcers (`1.5.2`)

- **Narrowed lifecycle-driver TCB (`literate.project.json`, `tests/critical/test_project_lifecycle_driver_adapter.py`):** Replace broad `src/literate_ai` directory hashing in `lifecycle_driver.implementation_paths` with the exact bounded runtime execution closure (`scripts/run_samples.py`, selected `adapters/*`, `application`, `artifacts`, `bootstrap`, `composition`, `contracts`, `models`, `ports`, `publication`, `registry`, `security`, `sources`, `storage`, `validation`, `workflows`, `workspace`, and core identity/receipt modules) so CLI-only, version-string, release-tooling, and impact-analysis changes (`#736`) no longer churn `lifecycle_driver.implementation_identity`.
- **Top-10 slow test fixture subtraction & dead-helper removal (`tests/`, `#736`):** Share expensive scratch/Cargo/model-free/native-child baseline setup safely across read-only test cases without cross-test state leakage and delete 15 unreferenced legacy `tests/support/*` fixture helper modules (~1,717 lines removed).
- **Structural recurring-mistake mining and enforcers (`src/literate_ai/recurring_mistake_correction.py`, `tests/smoke/test_recurring_mistake_correction.py`, `#736`):** Ship `litai skills mine-mistakes` and `litai skills check-enforcers` with historical pre-fix vs. HEAD proof and structural enforcers covering unregistered `schemas/v2` `$id` definitions (`schema-public-id-unregistered`), canonical `skills/agent/` vs. `project_template` drift (`agent-skill-template-drift`), canonical roadmap goal headings/anchors (`roadmap-goal-heading-and-anchor-drift`), runtime source test imports, `_TEMPLATE_FILES` wheel `package-data` coverage, CLI verb documentation parity, and `.github/workflows/*` CI policy mapping.

### CI preflight, partial-failure pins, and Tier 2 reuse (`1.5.2`)

- **`preflight` gate job (60-second warm target) & PR fail-fast (`.github/workflows/ci.yml`, `src/literate_ai/test_impact.py`, `tests/smoke/test_schema_catalog.py`, `tests/smoke/test_wheel_smoke.py`):** Add a fast `preflight` job (`ubuntu-latest`, `needs: [profile]`) ahead of `jobs.checks` and `freebsd-posix-acl` running `make lint`, `repository-layout-check`, `openspec-dependencies`, `openspec-check`, cached `documentation-check`, `driver-review`, `runner-review`, and `BASELINE_CONTRACT_MODULES` (expanded with `tests.smoke.test_cli_help` and an anchored-glob `_TEMPLATE_FILES` ↔ `pyproject.toml` `[tool.setuptools.package-data]` static contract check in `tests.smoke.test_schema_catalog` and `tests.smoke.test_wheel_smoke`); avoid redundant `validate-preflight`/`tools-install` re-execution on non-Tier-3 conformance shards while preserving full `make validate` on Tier 3; and enable `fail-fast: ${{ github.event_name == 'pull_request' && needs.profile.outputs.full_qualification != 'true' }}` on `jobs.checks.strategy` so PR failures cancel sibling VMs immediately while `push`, `release/*`, schedule, and Tier 3 retain full evidence collection.
- **Zero unmapped benign files & archive-PR runner protection (`scripts/select_ci_profile.py`, `.github/workflows/ci.yml`):** Map `.github/workflows/conference-pages.yml` and `media/` to documentation scope, map all benign root dotfiles/dotdirs, `tools/`, `skills/source-to-specification/`, `flavors/package-node-sdk/`, `.github/dependabot.yml`, and `ci-coverage-pilot` cleanly so zero benign paths trigger fail-closed 21-job Tier-2 nuclear fanout; exclude `preserve/**` on `pull_request` (`branches-ignore`) and `push` (`!preserve/**`) and short-circuit `preserve/**` and `docs/history/**`-only PRs to minimal docs-only validation.
- **Partial-failure test pin persistence (`src/literate_ai/test_checkpointing.py`, `.github/workflows/ci.yml`, `src/literate_ai/application/receipt_evidence_inventory.py`):** Record only modules whose entire selection passed fresh into `pins.json` even when a shard fails partway through; keep PR caches scoped to the PR, with a separate upstream seed, split CI conformance pin caching into commit-pinned `actions/cache/restore` + `actions/cache/save` (`if: ... && (always())`), and classify `actions/cache/restore` and `actions/cache/save` as `SUPPORT` in `receipt_evidence_inventory.py`.
- **Tier-2 toolchain caches & `git patch-id` verdict reuse (`.github/workflows/ci.yml`, `scripts/select_ci_profile.py`, `tests/critical/test_ci_action_pins.py`, `tests/critical/test_ci_impact_run.py`, `tests/critical/test_receipt_evidence_inventory.py`):** Add commit-pinned Cargo registry/build caching on `rust-native`, `cache: pip` + Mix/Hex/Bazelisk caching on `elixir-native`, and `cache-save: ${{ github.event_name == 'push' }}` on `cpp-native`; compute per-pack keys via `literate_ai.release_patch_reuse` for `cpp`, `rust`, `elixir`, and `freebsd_acl` on PRs, binding patch ID, modes, base dependency closure, and exact merge-tree inputs; persist expiring runner-image-specific passing verdicts in `_build/cache/ci-pack-verdicts/` so clean rebases and unrelated doc/test follow-up commits skip unchanged Tier-2 packs while `push`, `release/*`, tags, schedule, and Tier 3 always run fresh.

### SCC Isolation, Upstream Dependency-Closure Test Pin Caching & Plane-Gated CI (`1.5.2`)

- **Collapse the 511-module import SCC and isolate architectural planes (`src/literate_ai/_lazy.py`, `src/literate_ai/_retained_coordinates.py`, `src/literate_ai/adapters/_flavor_registry.py`, `src/literate_ai/adapters/builders/_errors.py`, `src/literate_ai/adapters/builders/_native_types.py`, lazy PEP 562 package barrels, `tests/critical/test_dependency_chain_isolation.py`):** Convert eager package barrels (`application`, `adapters/builders`, `adapters/cache`, `adapters/dependencies`, `adapters/intelligence`, `adapters/lifecycle`, `adapters/models`, `storage`) to PEP 562 lazy `__getattr__` exports while preserving 100% of `__all__` symbols, move language-specific ecosystem builder/lifecycle resolution behind lazy registries, and enforce structural AST guards (`max_scc <= 10` — reduced from 508 to 5 across all imports and 6 to 1 acyclic at top level — zero cross-flavor static import edges, bounded reverse blast radius, and zero eager ecosystem imports on `standard_project` import).
- **Per-test upstream dependency-closure pin caching and impact planning (`src/literate_ai/test_impact.py`, `src/literate_ai/cli/test_impact.py`, `src/literate_ai/cli/dispatch.py`, `src/literate_ai/test_checkpointing.py`, `src/literate_ai/parallel_unittest_worker.py`, `scripts/fast_check.py`, `tests/smoke/test_test_impact.py`):** Compute per-test SHA-256 `literate-ai/test-module-pin@2` digests over each test module's Python version, transitive upstream import closure (with lazy-barrel symbol resolution), and declared non-Python asset roots (`schemas/`, `skills/agent/`, `workflows/`, `.github/workflows/`, etc.); expose `litai test impact` and `litai test fast-check` (preserving `litai test [COMPONENT]`); add fail-closed `--pin-cache-path`, `--pin-cache-write-only`, and `--no-pin-cache` (`LITAI_TEST_NO_CACHE=1`) flags to checkpointed unittest runs; and wire pin-cached impact execution into `make fast-check`.
- **Plane-gated CI `sample-composition` and PR pin-cache reuse (`.github/workflows/ci.yml`, `scripts/select_ci_profile.py`, `tests/critical/test_ci_action_pins.py`, `src/literate_ai/application/receipt_evidence_inventory.py`, `src/literate_ai/test_receipts.py`):** Plane-gate `sample-composition` on ordinary PRs to codegen-kernel, flavor, sample, bootstrap, and build-config changes while keeping 100% fresh execution on `push` to `main` and Tier 3 / release runs; restore/save `_build/cache/test-pins/pins.json` in Tier-1/2 PR conformance shards (`pull_request` restores but never publishes, successful main pushes publish freshly passed modules with `--pin-cache-write-only`, and Tier 3 / full qualification never uses the pin cache).

### CI Velocity, Tier Hygiene, LPT Sharding & Parallel Wheel Smoke (`1.5.2`)

- **Duration-balanced LPT sharding and explicit module selection (`parallel_unittests.py`, `test_checkpointing.py`, `scripts/run_checkpointed_unittests.py`):** Add `--modules-file`, `--exclude-modules-file`, repeatable `--exclude-pattern`/`--exclude-prefix`, `--shard <index>/<total>`, and `--durations-path` (reading `module-timing.ndjson`, baseline JSON maps, or pytest `.test_durations`) with deterministic longest-processing-time-first (LPT) bin-packing across shards and longest-first worker scheduling within each shard while preserving full backward compatibility when omitted.
- **Stop Tier-2 ecosystem test leaks into Tier-1 PR CI (`.github/ci-matrix.json`, `.github/ci-module-durations.json`, `scripts/select_ci_profile.py`, `.github/workflows/ci.yml`):** Centralize authoritative Tier-2 ecosystem test classification (`cpp`, `elixir`, `rust`, including `test_authored_diamond_qualification_e2e` and `test_native_candidate_repair`) in `scripts/select_ci_profile.py`, exclude inactive Tier-2 ecosystem modules from Tier-1 PR conformance (removing 83 ecosystem modules / roughly 69 estimated module-minutes from core PR runs while preserving 100% test execution on matching Tier-2 PRs, `push` to `main`, `release/*`, tags, scheduled runs, and `make release-check`), replace unbalanced alphabetical globs with 4 duration-balanced LPT shards (`budget_minutes: 20` with live GitHub Actions `::warning::` budget-exceeded annotations), and scope `installed-e2e` in Tier-1 PR conformance to installer/packaging PRs, `main`, and Tier 3.
- **Decouple and parallelize `scripts/wheel_smoke.py` (`Makefile`, `.github/workflows/ci.yml`):** Promote `wheel-smoke` to its own parallel Tier 1 / Tier 3 CI job (skipping only safe docs-only and non-wheel tests-only PRs) and add `--profile {full,pr-core}` (default `full`; `make wheel-check-pr` for `pr-core`) plus `--include-ecosystem` and `--max-workers` so PR wheel smoke builds the wheel once, gates `installed_rust_harness_journey.py` to `full` or `--include-ecosystem rust`, and executes disjoint installed-wheel journey groups concurrently via `ThreadPoolExecutor(max_workers=4)`.

### Bug Fixes

- **Contained `litai/` project identity-migration validation:** Resolve `project-identity-migrations/` history, manifest, and `conversion-authority.json` coordinates through `ProjectConfigurationStore.context` in `src/literate_ai/adapters/project_identity_migration.py` (and report the layout-relative conversion-authority path in `litai project convert-stage`), preserving strict fail-closed validation and root-layout compatibility so `litai status`, `litai verify`, and conversion-authority reads succeed after ADR 0071 `litai/` layout migration.

### Performance & CI Hygiene (`1.5.2`)

- **Content-addressed Mermaid render cache, bounded concurrency & scoped preflight:** Add deterministic SHA-256 content-addressed caching (keyed on cache schema version, `tools/documentation/package-lock.json` fingerprint, Puppeteer render options, and normalized diagram source) with atomic cache writes, bounded concurrent page rendering (`--concurrency`), and zero-Chromium launch on 100% cache hit in `tools/documentation/scripts/check-mermaid.mjs`; add `--exclude-prefix`, `--exclude-prefix-if-unchanged`, `--changed [base_ref]`, and `--all` / `LITAI_DOCS_CHECK_ALL=1` scoping across `markdown-files.mjs`, `check-mermaid.mjs`, and `Makefile` so `validate-preflight` skips untouched `labs/` while `documentation-check`, `release-check`, and Tier 3 CI continue verifying 100% of Markdown files; persist `_build/cache/mermaid` via pinned `actions/cache` in `.github/workflows/ci.yml`.
- **Conference website PR trigger hygiene:** Narrow `pull_request.paths` in `.github/workflows/conference-pages.yml` to conference and attendee-facing documentation, labs, media, and site tooling so internal engineering updates (`docs/architecture/design-traceability.md`, `docs/roadmap/**`, `CHANGELOG.md`) no longer trigger redundant conference site builds on unrelated PRs while `push` to `main` preserves full site publication.

### Performance, Caching & Adopting-Project Rollout (`1.5.2`)

- **Multi-component incremental cache reuse & lock-diff invalidation** (ADR 0005):
  1. Introduce lock-independent `GenerationRecipe.node_recipe_identity` and key `SourceDerivationCacheKey.accepted_source_lookup` on `node_recipe_identity` + `ComponentGenerationKey.identity` (preserving `GenerationRecipe.component_lock_identity` intact for audit/provenance custody).
  2. Allow cross-lock accepted-source cache reuse (`require_exact_lock=False`) validated by `rebind_standard_source_cache_generation`, while preserving strict `source-cache.component-lock-mismatch` enforcement for `StandardSourceAdmissionCacheEntry` and explicit `--source-cache-entry` verification.
  3. Classify lock changes into generation, build, and test sets. `litai generate` may reuse unchanged source-only candidates; Standard qualification requires current build/test evidence inside the selected lock closure. Explicit single-Component rebuilds do not discover toolchains from independently locked sibling roots.
  4. Scope `lock.provider_resolutions` per node inside `plan_component_execution` so unrelated sibling provider choices never perturb unchanged `ComponentGenerationKey` identities.
  5. Bind single-component Standard rebuilds (`specification_scope == "component"`) to component-scoped authority (`component_scoped_project_authority_identity`) while retaining full `ProjectAuthorityInventory` hashing for project-wide receipts.
- **Code/feature→documentation impact map & adopting-project rollout:** Add optional backward-compatible `documentation_impact` and `test_impact` fields to `ProjectDefinition` / `schemas/v2/projects-skills.schema.json`, register `urn:literate-ai:schema:v2:documentation-impact-map`, ship `litai docs impact` and `litai docs check [--changed | --all]`, author `docs/impact-map.json` for `literate-ai`, add starter `docs/impact-map.json` to `project_template`, expose `docs-impact`/`docs-check`/`fast-check` phony targets in `render_harness_wrapper`, and update `litai project ci-plan` and `skills/agent/ci-test-plan/` for scoped docs checks and per-test upstream dependency-closure pinning.

## 1.5.1 - 2026-12-14

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.5.1/README.md)

### Bug Fixes (v1.5.1 Adoption, Update, Migration, and Python 3.15 Compatibility)

- **Python 3.15 binary-wheel support:** Upgrade pinned `PyYAML` from `6.0.3` to `6.0.4` in `pyproject.toml` and `uv.lock` (and update `docs/user/installation.md`), providing published CPython 3.15 binary wheels out of the box.
- **Large-repository layout planning & disposable/Cargo hardlink skipping:** Stream O(1)-memory SHA-256 digests for non-metadata files and nested historical `.literate/` archives (e.g. `.literate/retained-scope-refresh/`) instead of tripping the 64 MiB `project.layout.byte_limit` cap (while preserving fail-closed byte limits on `literate.project.json` and direct top-level `.literate/` metadata records), lift the 1,500-file planning ceiling, route derived projects with `conversion-authority.json` through `--migration`, and skip disposable build/venv trees as well as untracked gitignored build outputs and Cargo `target/` hardlinked `rustc` incremental `.o` artifacts in both unscoped and curated-scope layout planning while preserving fail-closed checks on symlinks, FIFOs, tracked hardlinks, and protected framework paths.
- **CLI path ergonomics & native-bootstrap status/tracker accuracy:** Accept an optional positional `[path]` argument on `litai project layout plan|apply|recover` (rejecting conflicting positional and `--project` values with `cli.usage`), report `locks.state = "not-applicable"` instead of `invalid` (`component_lock.component_missing`) in `litai status` for `native-project-bootstrap@1` repositories, and report the actual project-relative manifest path (`litai/literate.project.json` vs. `literate.project.json`) in `litai project tracker inspect`.
- **Hunk-level 3-way text merge & minimal conflict diffs:** Upgrade `update_merge.py` and `project_update_conflicts.py` to auto-merge non-overlapping local/upstream text edits (such as `.gitignore` and `AGENTS.md`) and emit minimal `diff3` conflict hunks rather than whole-file conflicts.
- **Persistent, canonicalized, partial-clone lineage fetches:** Store bare upstream lineage caches under `~/.cache/literate-ai/repository-lineage/`, canonicalize network Git URLs (HTTP/HTTPS/SSH/Git and SCP-style SSH URLs, stripping trailing `/` and `.git` and lowercasing scheme/host) so `.git` and non-`.git` remotes share one cache, and fetch shallow trees with `--filter=blob:none` plus single-batch missing-OID fetches (`-c fetch.negotiationAlgorithm=noop`, no promisor state, automatic unfiltered fallback) so `litai update` skips large unrelated binary/media blobs while remaining offline-replayable.
- **Pre-flighted & atomically rolled-back `litai/` layout migration during `litai update --apply`:** Pre-flight upstream Git fetch, lineage resolution, and inherited catalog planning before mutating repository layout, retain the derived layout migration journal across the entire `litai update --apply` transaction, commit only on full success, and roll back the layout migration atomically on any post-migration failure.
- **Catalog baseline, predecessor-origin, and legacy initialization-baseline recovery:** Remap `update-bases.json` top-level `framework`, `catalog`, and `sources` keys during `litai/` layout migration (skipping `.literate/` metadata paths and overlaying `update-bases.json["framework"]` onto `initialization-baseline.json`), apply ADR 0049 `repository_origin_continues` in `_source_belongs_to_lineage` so predecessor origins and SSH/HTTPS aliases match and heal `imports.json` provenance, seed missing 1.0/1.1-era inherited catalog baselines from `.literate/initialization-baseline.json` for prospective parent catalog paths, protect `unchanged`/`already-current` inherited catalog paths across pre- and post-apply planning, and enforce pre-write `require_selected_skill_closure` with actionable conflict diagnostics.
- **Compatibility guards for unreachable docs and unreferenced assets:** Classify `UPSTREAM_ADDED` Markdown docs that would be unreachable from conflicted `SKILL.md`/`docs/README.md` (`documentation-unreachable`) and unreferenced `UPSTREAM_ADDED` non-Markdown documentation assets under declared `documentation_roots` (such as `litai/docs/roadmap/release-goals.json`, plus any `literate.release.json` referencing a held-back roadmap manifest, under `project.documentation_asset_unreferenced` / `documentation-asset-unreferenced`), holding them back with actionable hints instead of failing `validate_project` mid-apply.
- **Contained `litai/` legacy-shim authority, generation inputs, and Flavor selector preservation:** Resolve contained `litai/` coordinates in `_retained_legacy_shim_authority_paths` and `_project_owned_generation_input_paths` so unmodified converted legacy wrappers and project-owned Component skills/workflows/routing files under `litai/` survive `litai update --apply` without false removals or `generate.skill_not_cataloged` / `graph.flavor_selection_unresolved` errors, and rewrite `component_flavor_selectors` keys and moved `repository_policy.default_component` paths during `derived_layout_migration` (guarding `test_receipt is None`).
- **Instructional video concat duration drift fix & v1.5.1 course refresh (`COURSE-REFRESH-151`):** Add `_concat_clip_span` in `src/literate_ai/video_courses.py` (with regression test `test_concat_clip_span_accounts_for_bounded_audio_overhang`) so `litai video build` accounts for bounded FFmpeg `concat` AAC frame-overhang container duration instead of drifting past `_CLIP_TOLERANCE` and shifting late captions on multi-clip courses; refresh `docs/courses/01-greenfield-first-project` and `docs/courses/03-adopt-an-existing-project` manifests, MP4/SRT/VTT media, and receipts for `v1.5.1` (`litai/` containment, native-first `litai onboard adopt`, explicit `--profile convert`, `litai project layout` migration, and Python 3.11–3.15 wheels).
- **Task queue project discovery & inline-code roadmap anchors (`#677`):** Fix `ProjectTaskService.for_project` to consume the discovered `LoadedProject` snapshot directly (supporting root-layout, `litai/`-contained, and uninitialized directories cleanly) and blank inline-code spans before slugifying roadmap headings in `parse_roadmap_items` so anchor resolution matches `documentation.markdown_anchors`.

### Collateral, Labs & Conference Refresh (`1.5.1`)

- **Manager and Engineering Overview document pair (`COLLATERAL-151`, `#678`):** Refresh the 26-slide presentation and 73-heading companion narrative under `docs/presentations/literate-ai-manager-overview/` for `v1.5.0`/`v1.5.1`, opt `"1.5.1"` into `literate.release.json`, pass 11/11 document-pair acceptance and rendered visual QA, publish in place to the stable Google Workspace resources (Slides v48, Docs v57), and export-back verify.
- **14-lab progressive offline curriculum (`LAB-REFRESH-151`, `#679`):** Migrate Track I labs (`00`–`05`) to ADR 0071 `litai/` containment and `1.5.x` Standard pins, and add Track II labs (`06`–`13`) covering contained catalog layout, layout migration, native adoption, lineage update/merge, native-child transactions, authored graph qualification, Rust/Cargo + sealed TypeScript SDKs, and workers/tasks/release orchestration with full offline browser and source verification.
- **Conference evolution deck, hub, and 14-lab offline kit (`CONF-SITE-151`, `#680`):** Refresh `docs/presentations/literate-ai-evolution-conference/` (HTML5 deck and PowerPoint export), `docs/conference/` docs and `publication.json`, and `scripts/{build_conference_site.mjs,verify_conference_site.py,verify_conference_browser.mjs}` for `v1.5.0`/`v1.5.1` downloads, restored Linux/macOS/Windows Tier 3 qualification, and all 14 offline labs.

## 1.5.0 - 2026-12-13

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.5.0/README.md)

<!-- litai-1.5.0-highlights:begin -->
### Release Highlights (1.5.0)

Literate AI **1.5.0** consolidates the 1.4/1.5 framework evolution into a faster, contained, and evidence-bound release train across derived-project layout, retained-project adoption, native child composition, cross-provider collaboration, and release engineering velocity.

#### Release Velocity, Tiered Qualification & Hygiene (`VELOCITY-001`)
- **Tiered on-demand CI qualification (`TIER-QUAL-001`, ADR 0084):** Moves non-core language and OS packs (C++/Bazel/Conan, Elixir/Mix, Rust/Cargo, FreeBSD, non-host OS shards) onto path-triggered and on-demand profiles with balanced core vs. integration shards while preserving full cross-platform qualification on release lines.
- **Bounded release trains & patch-ID reuse (`RELEASE-SCOPE-001`, ADR 0085):** Adds `release_train` scope-freeze/WIP-cap policies (15-goal cap starting at `1.6.0`), parallel release-line isolation, `litai release plan --dry-run`, base-vs-candidate check triage (`--classify-base-checks`), cryptographic `git patch-id --stable` qualification lane reuse, and opt-in minor collateral policy.
- **Early upstream pruning, blinded self-eval & subtraction hygiene (`EARLY-PRUNE-001`, `SELF-EVAL-001`, `SUBTRACT-HYGIENE-001`):** Adds fast preflight pruning, blinded ablation self-eval scorecards, compacted `docs/roadmap/active-work.md` (`< 250 KB`) and `PROJECT.md` (`< 250 lines`), modularized `sample_runner`, `standard_local`, and observation subsystems, and simplified single-walk retained-tree custody checks.

#### Derived-Project Containment, Adoption & Retained Projects
- **Derived-project `litai/` containment & automatic migration (`PROJECT-LAYOUT-001`, ADR 0071):** Contains derived-project framework files under `litai/`, adds read-only `litai project layout plan` / acknowledged `apply` / `recover` migrations with automatic `litai update` migration support, preserves 1.3.1 converter provenance and wide native IDs (`#499`, `#507`), and binds resident release-policy and imported catalog references (`#501`, `#503`, `#509`).
- **Retained layout relocation & existing-repository delivery (`ADOPT-RELOCATE-001`, ADR 0057; ADR 0074):** Centralizes retained implementation layout resolution with transactional plan/apply relocation, rollback, and default contained native adoption under `litai/` (`ADOPT-CLI-001`).
- **Retained Cargo, Python & Rust library ecosystems (`CARGO-COMPAT-001`, `CARGO-LEXICAL-PERF-001`, `RUST-HARNESS-DEPS-001`, `RETAINED-PYTHON-BRIDGE-001`; ADRs 0054, 0056, 0061):** Adds reviewed retained Cargo compatibility and bounded lexical path-parsing reuse (`#432`), offline Rust library verifier harness dependencies (`#217`), and accepted retained Python library child consumption (`#307`).
- **Retained receipt promotion, tree explorer & observation bounds (`RETAINED-RECEIPT-PROMOTE-001`, `RETAINED-TREE-EXPLORER-001`, `SDK-OBSERVATION-COST-001`, `RETAINED-OBSERVATION-PERF-001`, `HTML-VERIFY-COST-001`; ADRs 0058, 0060):** Completes retained-project receipt promotion (`#295`), hierarchical retained-tree HTML rerender apply/recovery (`#279`), and operation-scoped observation consolidation (`project_observation_pass()`, `#117`, `#129`).
- **Per-unit retained packaging & declared host provenance (`HOST-PROBE-ALIAS-001`; ADRs 0052, 0053):** Lands Linux-verifiable ADR 0052 per-unit retained-unit schemas/suites (`#235`), FreeBSD ARM64 host-install declarations (`#67`), VS 2026 ARM64 MSVC root discovery (`#43`), and explicit rustup host-install provenance (`#214`).

#### Native Child Transactions, Authored Graphs & SDK Composition
- **Atomic qualified native-child addition & revision (`QUALIFIED-CHILD-ADD-001`, `QUALIFIED-CHILD-REVISION-001`; ADRs 0062, 0066):** Adds reviewed `litai project native-child` (`plan-add`, `plan-revise`, `apply`, `status`, `recover`) journaled membership transactions (`#315`, `#350`).
- **Authored native graphs, bounded repair & promotion authoring (`AUTHORED-GRAPH-QUALIFICATION-001`; ADRs 0069, 0070, 0072, 0086, 0087):** Adds `litai project qualify plan`/`apply`, independent promotion authoring (`#379`), reviewed retained command renewal, reviewed immutable source assets (`#363`, `#368`), and typed bounded repair after native root acceptance rejection.
- **Sealed TypeScript npm SDK packages (ADR 0073):** Composes sealed Component libraries into TypeScript npm SDK packages (`#452`).

#### Workers, Collaboration, Caching & Curriculum
- **Continuous shadow qualification, worktrees & accepted-source cache (`SHADOW-001`, `WORKTREE-002`, `ACCEPTED-CACHE-DISCOVERY-001`, `HTTP-CACHE-REFERENCE-001`; ADR 0063):** Lands continuous upstream shadow qualification, canonical worktree lifecycle management, accepted-source discovery/selection fixes, and reference HTTP shared cache verification.
- **Worker telemetry, command-worker evidence & lease hygiene (`WORKER-TELEMETRY-001`; ADRs 0055, 0059):** Adds authenticated read-only live worker telemetry, hardened nonzero remote RUN evidence/replay (`#278`), bounded command-worker lease reconciliation/expiry, and directory-before-file UFS fsync ordering (`#461`).
- **Cross-provider collaboration & roadmap-backed task management (ADRs 0064, 0065, 0083):** Adds GitHub assignee work ownership (`#323`), cross-provider shared work with per-run receipts (`#321`), and first-class roadmap-backed project task management.
- **Samples & progressive multi-Component labs (`LAB-AUTHORITY-001`):** Converts all six conference labs (`00`–`05`) to progressively composed canonical multi-Component graphs and strengthens spec-driven sample harness coverage across core features.
- **Additional 1.5.0 Pull-In Completions (`#651`–`#667`):** Completes three-way `litai update` conflict diffs and reviewed resolutions (`#2`), production action DAG + verified LAN shared caches (`#4`), remote Debian `.deb` worker packaging (`#5`), hardened unmocked C++ `native-cli-application` acceptance (`#6`), wrapped mixed-asset retained lifecycle E2E qualification (`#22`), chained Standard rebind recertification + parent-registry refresh (`#48`), FreeBSD `cxx` host-install + `O(N)` `litai lock --check` scaling (`#67`, `#234`), selective retained Component catalog closure (`#74`), Windows gate wheel-timing tests (`#123`), opt-in v2 Mix/Rebar3/OTP dependency custody (`#137`, `#138`), explicit `--on-demand` source-intelligence indexing (`#146`), retained Cargo binary replacement + stdio MCP IPC `@3` acceptance (`#216`), FreeBSD native unit cache keying (`#236`), post-qualified retained-scope refresh + multi-boundary staging (`#443`, `#468`, `#505`), public BUILD/TEST command-receiver config (`#446`), Windows cleanup clock continuity + cross-API mode facts (`#508`), `SDLC-001` deployment recovery / evidence-tier boundaries, `WORKER-001` cleanup-cause & provisioning regressions, and full Tier 3 macOS/Windows CI portability (`M1`–`M2`, `W1`–`W28`).
<!-- litai-1.5.0-highlights:end -->

### Detailed Change Log

- Add reviewed `litai project native-child` (`plan-add`, `plan-revise`, `apply`,
  `status`, `recover`) membership transactions with recoverable journaled
  publication, complete accepted-specification intent comparison, wide native
  filesystem identity custody, and explicit retained-parent refusal boundaries
  (#315, #350; ADRs 0062 and 0066).

- Generated project agent instructions lead to a standard-library bootstrap check
  before requiring LitAI, preserving the pinned runtime and custom instructions (#332).

- Add truthful versioned authored qualification origin, profile, acceptance,
  plan, request, run, comparison, product, and reference contracts under
  accepted ADR 0072, together with read-only `litai project qualify plan`,
  exact-plan-acknowledged `litai project qualify apply`, shared Standard
  regeneration/reopening hooks, bounded authored archive capture, and
  original-identity POSIX/Darwin/Windows scratch retirement (#393).

- Convert all six standalone conference labs to progressively composed canonical
  multi-Component graphs (`1 -> 2 -> 2 -> 3 -> 3 -> 5` locked Components, `0 -> 8`
  `generation`/`build` dependency edges, JavaScript + Python + macOS + Make + Zip
  Flavors, 2 to 4 pinned skills, and `sample-host` through `production` workflows),
  with lock-derived tiered authority graphs, locked SHA-256 verification across
  root/dependency specs and interfaces, 10 tamper/refusal regressions, and desktop/mobile
  offline browser verification (`LAB-AUTHORITY-001`, #159).

- Reviewed offline Rust library verifier dependencies (`RUST-HARNESS-DEPS-001`,
  #217): enforce owned-command guard budgets without ambient tool re-probes,
  pair native tool observers across callbacks, isolate inventory/capability
  mismatches from candidate repair, retain original verifier completion-file
  sessions, and verify real offline `serde_json`, v1/v2 positive and refusal,
  and isolated-home rustup-shim behavior through fresh installed-wheel smoke.

- Bind declared runtime capability variables to the consumer's locked provider
  artifacts during node and packaged execution, refusing missing or ambiguous
  providers, escaped package paths and ambient capability overrides (#422).

- Identify the published 1.3.1 lab curriculum as historical at its front door and
  route current readers to current setup guidance while retaining the open 1.4
  multi-Component curriculum requirements.

- Scope contained roadmap lifecycle and dependency validation to the declared
  framework namespace (`litai/docs/roadmap`) while keeping separately declared
  application-root roadmaps independent (#492).

- Add read-only `litai project layout plan` and acknowledged
  `litai project layout plan --migration` / `apply` / `recover` commands for
  legacy derived-project placement under `litai/`, including forward-skill and
  imported-catalog provenance, contained release-policy binding, and explicit
  rollback/recovery (PROJECT-LAYOUT-001).

- Centralize retained implementation layout resolution (`retained_layout.py`) with
  canonical declaration ancestry/completeness custody, read-only selected-placement
  planning (`--implementation-directory` and `--wrapper-component` under
  `--profile convert`), and shared scoped atomic metadata publication
  (`_atomic_publication.py`) (#265).

- Complete retained-project receipt promotion (`RETAINED-RECEIPT-PROMOTE-001`, #295):
  capture per-action live command/dependency contexts under the original runtime owner,
  verify native export members and complete historical admission without live-owner
  rehydration, register the `retained-project-promotion-evidence@1`,
  `retained-project-historical-admission@1`, and `retained-project-test-runner@2` v2
  wire schemas, enforce strict read-only authority observation for retained planning
  and promotion, expose the read-only runner diagnostic on `--retained-project-plan`,
  and bound full authority re-checks to historical phase edges.

- Isolate OpenCode state before its first child, including V1. Project only the
  selected provider/model API configuration and credentials; exclude ambient
  instructions, MCP, plugins and unrelated models. Refuse unsupported refreshing
  logins and SDKs before prompting while preserving original user state. Set a
  fixed V1 session title to avoid a separate title-generation model request.

- Bounded coding CLI invocations retire descendant helpers before removing private
  state, retaining the launcher exit code and captured streams (#365).

- JavaScript generation guidance now requires an explicit grammar/package-context
  decision and nonexecuting valid/invalid carrier controls before syntax admission.
  Guarded builders, the Standard npm lifecycle and standalone generated drivers
  adopt these controls and preserve owned package context. Full qualification and
  delivery remain open under #536.

- Enable an operation-local bounded lexical path-parsing cache in
  `verify_retained_project_inputs` (capped at the smaller of 32 MiB or
  `max_entries * 4096`) while preserving fresh filesystem, namespace, mode, and
  payload checks (refs #117).

- Preflight active authority checks (`driver-review` and `runner-review`) before
  scheduling expensive `make validate` gates, including under parallel Make,
  forwarding `LITAI_SESSION_KEY` to reuse the managed Python environment while
  retaining the complete gate list and later drift checks (#535).

- Make parallel checkpoint repair test fixtures wait for module B's actual
  persisted checkpoint in `state.json` and add delayed-startup coverage (#533).

- Reuse bounded lexical path parsing during retained Cargo input capture while
  keeping all filesystem observations, byte reads and currentness guards fresh (#432).

- Accepted-source export qualification uses the actual admitted Python compiler
  for independent expected bytecode when the test interpreter differs (#424).

- Avoid redundant initial Cargo census metadata and semantic JSON work during
  fresh input-currentness checks, retaining every payload hash and closing
  namespace, physical-node and lineage check (#432).
- Reuse bounded project/Flavor parsing within one native currentness check while
  retaining every member guard, fresh graph and byte check, and closing Flavor
  membership validation; each independent call gets a fresh observation (#432).

- SDK repository dependencies can explicitly select closed POSIX source links
  through authored policy. Native inspection scans file aliases under their
  observable names and rechecks link custody during authorization and builds;
  default dependency identities and regular-only project pinning stay compatible.
  Full SDK/catalog and installed qualification remain open (#74).

- Source snapshots offer explicit POSIX internal-link custody, preserving raw
  target identity and immutable quarantine aliases through reopen and aggregate
  verification. Default v1 selection and identities remain compatible. Link-aware
  SDK lock/build policy and source-intelligence integration remain open (#74).

- Failed native qualification now retains bounded original plan, run, case, and
  process diagnostics in a separate diagnostic-only archive without polluting
  qualified library products (#389).

- Multi-Component qualification now canonicalizes shared content-addressed raw
  generated-test case identities across Components while preserving per-suite
  uniqueness, node completeness, and exact execution counts (#392).

- Release evidence now retains bounded per-module timing envelopes beneath the
  uploaded evidence node with relative pointers readable by
  `litai release evidence timing`.

- Source inventory no longer infers CUDA from NVIDIA copyright/vendor
  attribution; explicit CUDA source, compiler, headers and runtime/driver API
  signals remain detectable (#396).

- Automated Codex invocations avoid optional remote catalog downloads that can
  exceed a caller's finite file-size limit (#412).

- Coding CLI tasks and source generation keep Codex SQLite and diagnostic logs
  in private invocation state, preserving authentication, selected models and
  finite file limits (#365).

- Fresh single-node Rust libraries can replace a candidate after an exact native
  public-result rejection within the existing three-candidate budget. Private
  oracle content stays out of feedback, custody drift remains terminal, and final
  packaged acceptance still runs (#405).

- Documentation tooling: patch the two high-severity advisories detected during
  gate qualification with cross-spawn 7.1.1 and DOMPurify 3.5.0, preserving the
  dependency-audit gate and existing platform metadata.

- Release policy: inventory framework gates and remove mandatory narrative-marker,
  formatter and external skill-evaluator blockers plus a duplicate driver check.
  Retain structural/source identities, lint, security, installed and native acceptance.

- Separate website artifact construction from deployment so failed deployments
  can be retried without uploading duplicate Pages artifacts.

- Windows process cleanup preserves the caller's kernel completion wait after
  successful Job Object termination, while retaining failed-job fallbacks.

- Release policy accepts an omitted optional contribution roadmap manifest,
  including its serialized default, while retaining milestone and path checks.
  The static delivery review links to the canonical current program on both
  GitHub and the published documentation site.

- Update documentation tooling to patched `cross-spawn` and `ws` releases while
  retaining the dependency audit and existing Node.js version requirement.

- Cargo workspace admission rejects nonregular key files without waiting for a
  FIFO writer. The Windows gate closes an already-opened parent log stream if
  opening its companion stream fails, while preserving owned-process cleanup.

- Base-sample harnesses keep the local-id and landmark contracts beside the
  original HTTP, MCP, and JavaScript-lock requirements. Request-path isolation
  stays open until a generated service runs. A non-JavaScript front-end selection
  is rejected by the Component lock planner.

- Spec-driven samples assert the product feature each one covers. Feature samples
  no longer pass by replaying only the hello lifecycle, and the back-end, front-end,
  and WebMCP bases now have harnessed contracts. Samples stay feature proofs;
  labs remain the teaching collection.

- Retained Cargo native tests follow validated compiler-reported artifact paths
  across Cargo's intermediate layout changes, preserving runtime byte and
  namespace custody, original target accounting and existing limits.
  The native incremental-cache fixture likewise locates its actual library
  while preserving byte and timestamp reuse/invalidation assertions.

- Expose complete retained-project ZIP packaging through the public CLI using
  the existing Standard admission and selected ZIP provider. Preserve original
  authority, exact retained provenance and independent archive verification;
  read-only intent and parsed receipts grant no package or release authority.
  Public read-only plans avoid implicit host configuration and telemetry;
  invalid current locks retain bounded typed CLI errors.
  Installed native-project qualification remains open under issue #22.

- Existing repositories default to a contained native adoption profile under
  `litai/`, preserving source, build tools, CI and custom instructions. Explicit
  `--profile convert` retains conversion. Native policy updates use three-way
  merging; committed removal preserves custom files and staging, binds exact Git
  before-images and exposes recovery without automatic index restoration.
  Catalog imports, reparenting and framework release execution remain unavailable
  in this minimal profile; bootstrap does not establish execution qualification.
- Reject incompatible installed live-model selection before creating a runtime
  or installing a candidate; offline installation remains model-independent.

- Managed SSH jobs require a fresh lease covering their execution deadline and
  configured cleanup waits. Release drains the recorded active attempt; explicit
  cancellation binds its exact attempt ID. Lost controllers retain outstanding
  work, and cancelled or expired attempts cannot supply accepted results.

- Rerun checks when the project dependency authority cannot be resolved; a suite
  name or unchanged test module alone no longer authorizes checkpoint reuse.

- Prevent recursive Make dry-run, query and touch modes from recording unexecuted
  release gates as successful or clearing retained repair progress.

- Share one exact qualified wheel across release installation checks, with immutable
  candidate selection, source/version/origin checks and staged byte verification.
  Preserve independent source installation and all installed behavior checks.

- `release-check` verifies current driver and runner identities before expensive
  qualification. Legacy narrative markers are advisory; clean release rerun
  requirements remain enforced.
- Recorded dynamic workers support explicit lease lookup and acknowledged,
  idempotent release through an optional private management command. Lost replies
  retain recovery intent; changed registrations and static workers are preserved.

- Optional contribution roadmap manifests now round-trip without weakening required
  milestone, unknown-field or path validation (upstream PR 442, issue 441).
- Export checks preserve their denied-reference coverage while avoiding repeated
  scanning of long suffix-free inputs (upstream PR 428, issue 427).
- Windows process cleanup avoids redundant `taskkill` after confirmed Job Object
  termination; uncertain ownership still uses fallback cleanup (upstream PR 428,
  issue 426).

- Release evidence now times artifact qualification and final receipt validation.
  `litai release evidence timing` reads the latest ledger records and reports
  elapsed intervals, overlapping child coverage and gaps without double-counting
  nested jobs or inventing durations for interrupted runs. Timing is diagnostic;
  source, artifact and receipt qualification requirements remain in force.
- Materialize generic JavaScript direct-library imports from exact sealed provider
  artifacts, with native Node export maps, truthful generic source-BOM declarations
  and rejection of built-in or consumer-scope collisions (#447).
  Expected directory keys remain portable on Windows while retaining exact
  namespace, mode, byte and link/reparse verification.

- Exercise adopted-project identity migration through the installed console in the
  whole-wheel gate, using two successive renames and real retained build, unit-test
  and package phases with preserved historical evidence.

- Wheel qualification accepts a complete reviewed dependency wheel directory for
  offline binary-only installs and both worker bootstrap paths, preserving pinned
  dependencies on targets without published binary wheels (#418).

- Capability deadline qualification observes actual original child cleanup, including
  expiry before a receiver writes its PID file, without extending caller budgets (#420).

- Standalone source promotion can explicitly select root repository lineage with
  `spec accept --project-target ... --root-project`; default inheritance and
  retained-host integration remain unchanged (#402).

- Remote evidence transfer preserves stricter inherited POSIX soft and hard
  file-size ceilings, including zero limits (#372).

- Preserve independent library-acceptance error codes in `spec qualify`, including
  retained-evidence runs, while keeping archive I/O failures distinct (#404).

- Installed continuation qualification binds native builds to its installed Python,
  preserving exact bytecode checks when PATH contains a different supported runtime.

- Installed-wheel qualification exercises lazy project startup and strict MAC BOM
  rejection, verifying installed module origins and exact candidate bytes (#121).

- Complete current-main native qualification of retained Windows system context,
  base/private interpreter DLL capture, and the five-minute C++ discovery bound;
  preserve command drift, missing-sidecar and guarded native build refusals (#102, #103).

- Record the included Codex runtime-state and remote file-ceiling work as explicit
  1.4 roadmap and release-manifest gates; both remain incomplete pending
  review and native qualification.
- Retain standalone Windows MSVC setup and C++ discovery timings in native qualification while preserving the five-minute default and caller-selected bounds.
- Renew retained Windows command, source/context drift and missing native sidecar checks through the noneditable wheel on base and private interpreters (#102, #103).

- Add reviewed identity migration for original-source converted projects, preserving immutable rename lineage and requiring fresh qualification under the new project ID.

- Qualify native Windows CPU pressure with all eight native controls and the noneditable local/standalone-receiver acceptance case; preserve required-pressure refusal and explicit unsupported processor groups (#348).
- Initial tree HTML publication retains bounded private transaction records before output mutation and through index commit, preserving interrupted attempts and foreign journal changes (#279). Recovery and rerender remain unfinished.
- Cross-platform worker wheelhouse export considers compatible older glibc-2 floors for an explicit PEP 600 target, preserving architecture, target identity and offline closure verification (#356).

- Go applications compile their native behavior tests from `source/tests/litai_runtime.go`; the guarded builder binds the actual offline compiler-consumed source graph (#324).
- Inert conversion recognizes JavaScript/TypeScript module and JSX suffixes while preserving sensitive, binary, generated, large, minified and test precedence (#328).
- Large library import commands retain every declared mapping and bind the complete typed surface identity within the finite argument limit (#330).
- Repository checkout checks Git LFS JSON-inventory support before configuring a remote. FreeBSD SDK staging propagates exact source-only Git trust to the clone child through a disposable config (#305).

- Measure native Windows CPU pressure with bounded timing counters while preserving required-metric refusal for unavailable or uncovered systems.

- Source promotion exposes explicit `authorized-policy` reviews and a separate
  operator acceptance opt-in while preserving human-only defaults and signed
  source/graph/authority binding. These choices grant intent review, not host
  execution or regenerative qualification. Complete source/wheel, installed policy-only
  console and exact review/resulting-main CI now qualify this CLI boundary (#358).


- Generated projects receive the same release-project collateral checklist as the
  framework: current READMEs, release notes, introductions, videos, captions,
  slides and linked assets must be refreshed and reviewed with the release source
  before publication (#340).

- Retained execution guards derive receiver and source-plan checks from the same
  fresh canonical preparation. Each guard still measures a new nonce and keeps
  all direct byte, dependency, SDK, tool, revocation and deadline checks. Custom
  callbacks retain independent replanning; plan values grant no execution.

- Host bootstrap requires Git 2.43 or newer and Git LFS 3.2 or newer for
  scoped ownership checks and complete JSON LFS inventories. Worker alignment
  reports incompatible selected Git/LFS tools and rechecks declared repairs.

- Python library qualification retains standard-library imports while preserving isolated startup and exact artifact-origin checks (#306).

- Command workers preserve normal failed RUN diagnostics with the original input artifact reference, while retaining pre-execution failures and rejecting failed build/test artifact exports.
- Worker-alignment and retained-receiver test fixtures use portable declared remote workspaces while preserving native local paths.

- Windows coding-agent test compilers retain configured temporary/system variables while applying MSVC overrides.

- Composed retained-tree packages apply canonical directory permissions under permissive and restrictive worker umasks. Independent verification still rejects later permission changes.

- Worktree audit inputs retain bounded Git operation metadata and reject changed
  descendant bytes or directory membership; complete audit and retirement
  authority remain separate requirements.

- Add installed-wheel adoption coverage for retained third-party Component-shaped
  files, using real unittest, build, package and parity controls. Exercise public
  status with an explicitly selected local shim and preserve native/Python
  requirements and adopted-project inputs. Installed macOS and Linux adoption
  journeys preserve retained dependency files named like framework authority (#212).

- Native x64 MSVC setup preserves the selected toolset's complete version option
  across CMD argument parsing, while retaining required compiler variables.

- Retained receiver construction prepares its execution request once and reuses
  the same typed worker selection and plan. Capability publication, reservation
  and execution still reopen current authority; no preparation is cached.

- Add real-CAS contract controls for retained SDK metadata batching, overflow fallback, canonical bytes and strict currentness/custody refusal.

- Batch retained SDK command metadata under the original live owner while preserving full boundary currentness and exact evidence identities.

- Remote retained SDK producer and consumer grants honor the original action's
  deadline, capped at three hours, so long source verification does not outlive
  an unrelated ten-minute grant. Expiry, revocation and current-custody checks
  remain enforced; local and other build-grant defaults are unchanged.

- Worker alignment uses the discovered coding CLI executable for its help and
  model checks, including declared Windows tool locations outside `PATH`.

- `litai project test-receipt promote-retained` re-verifies an admitted
  retained-project run against the current project and its receipt policy and writes
  the finalized candidate that `project test-receipt update` accepts (issue #295; ADR
  0060 accepted). Promotion performs no build, test, acceptance, SDK, model or
  worker execution; trusted bounded read-only metadata helpers remain permitted.
  The exact project policy still applies.

- Windows compiler preflight finds native Visual Studio toolsets outside `PATH`
  before acquisition, preserving explicit compiler selections. C++ developer
  setup follows the selected compiler's compilation target instead of always
  selecting x64 libraries, and forwards complete CMD option/value pairs.

- Worker capability and hardware probes allow up to five minutes within the caller
  deadline. Retained receiver startup avoids a redundant full preview while
  preserving registration custody and full publication and execution checks.

- POSIX and Windows worker probes preserve observed NVIDIA devices with unknown
  memory when the device reports permission text. Requirements needing a known
  memory capacity still refuse; no capacity is inferred.

- Published retained-tree HTML can be checked without writable caches or restored
  publication ownership. Projects can opt into a bounded tree-declaration registry
  and an additive freshness gate while legacy verification reports stay unchanged.
- Add owned POSIX fault controls for retained-tree HTML source recapture, index substitution, generation custody and unpublished budget failures.

- Add bounded retained-tree HTML plans and acknowledged initial offline publication. Recovery, per-unit joins and native/browser qualification remain open.

- Bare Component runs resolve their declared demonstration inputs from the
  Component name even when selected through a project-relative path. Remote
  processes that exit nonzero retain bounded, redacted failure evidence rather
  than failing a secondary evidence-manifest validation.

- Retained Cargo v2 development reserves fresh internal scratch roots through
  live wrapper/source custody and exclusive publication of known private inodes.
  Complete input capture accepts only those live exclusions and still captures
  the entire declared Cargo home. Existing-output reopening, materialization and
  public execution/admission integration remain pending.

- Adoption: select and recheck a compatible GNU Make executable for the
  framework-owned wrapper, preserving original harness commands and the external
  workspace-link guard when the host's default Make is BSD Make.

- FreeBSD attempt supervisors reap completed orphaned children during long runs,
  preserving the primary child's actual exit status and final cleanup checks.

- Native dependency hashes stream fresh file bytes with bounded memory while
  preserving path, descriptor and mutation checks for large SDK images.

- Retained receivers can preview original-byte verification intent before live
  source transport exists. Actual execution still reopens original metadata
  under current custody before starting a fresh lifecycle.

- FreeBSD dependency rechecks reuse bounded native ABI and filter facts for exact
  image and inspector bytes. Loader configuration and complete closure stay fresh.

- Retained original-byte verification can bind the original receipt, run, LINK
  and package projection to a distinct fresh admission through explicit evidence.
  Original archive identities remain fixed; native qualification is pending.

- Retained return-blob transport binds current private registration, worker
  catalog and CAS custody without rerunning project execution planning per object.
  Full result admission remains an independent controller operation.

- Retained SDK evidence copying polls live receiver custody during bounded CAS
  traversal, with full authority validation before copying and before success.

- Adopted-project status resolves selected project-local Flavors by canonical
  identity. Toolchain-free shims add no requirements; custom local observation
  probes refuse explicitly, and copied framework Flavors retain their host tools.
  Installed macOS, Linux and Windows status journeys preserve actual host-readiness
  results (#268).

- C++ toolchain discovery, including MSVC environment initialization, now defaults
  to a finite five-minute budget instead of one minute.

- Retained receivers compose host observation and fresh planning checks without
  repeating the complete receiver preview at each nested platform check.
  Custom callbacks retain conservative validation and configured deadlines.
- Original-byte retained package verification accepts explicit custody leases up
  to three hours, while preserving its one-hour default and finite expiry checks.

- Retained harness receipts reject implementation paths with symlinked or
  redirected ancestors, including aliases that point back inside the project.

- Workers: add opt-in v2 descriptors with literal execution, upload and download
  commands for operator-provided jump, scheduler and connector routes. Share
  bounded process and transfer custody while preserving existing v1 registrations.
  Installed/native qualification, including Windows connectors, remains required.

- Worker hardware probes preserve unavailable NVIDIA memory as unknown instead
  of emitting malformed JSON when a successful query returns permission text.

- Windows ARM64 compiler acquisition uses Microsoft's shared Visual Studio
  installer with the ARM64 toolset selected. Native compiler image checks still
  determine readiness, including after an installer reports success.

- Retained unit packages qualify locked declarations through their registered
  Component paths, preserving exact captured-source ownership for nested catalogs.
  Invalid declarations refuse during preflight before SDK execution.

- Windows ARM64 baseline runtime detection checks the two required native DLLs,
  allowing an unrelated x64 runtime companion without weakening selected-image checks.

- Retained SDK packages distinguish completed-command evidence from execution
  grants. Commands still require unexpired authorization through teardown; later
  retention checks live owners and fresh revocations without extending grants.

- Worker failure diagnostics now include bounded nested cause locations while
  omitting exception messages, local values and host paths.

- Windows ARM64: add a distinct host-install realization and bounded executable/
  runtime-image observations. Preserve existing tools, refuse unverified image
  chains and report unsupported capabilities explicitly; native qualification
  remains required.

- Adoption: include Node manifests and JavaScript sources in mixed-language plans,
  including Rust/pnpm workspaces, while preserving primary Cargo/CMake selection.

- Retained PACKAGE diagnostics: preserve authenticated worker failure frames and
  completed native guardian responses before reservation release. Bounded failure
  locations omit exception arguments and host paths; recovery records remain
  diagnostics rather than execution or admission grants.

- Retained unit verification: add distinct `verify-plan` and `verify` operations
  for existing archives under fresh lifecycle admission. Bind the original result
  and selected custody, stream bounded incoming artifacts, refuse a different
  projection, and rehash the selected source before final admission. Native SSH
  and scale qualification remain required for release.

- Retained PACKAGE capability refresh: bind canonical measurement to the exact
  private action and perform fresh full intent validation once per refresh.
  Registration and native ownership checks bracket measurement; custom callbacks
  and lookalike probe subclasses retain the original full validation path.

- Retained PACKAGE supervision: check the attempt and private registration during
  frequent parent polls; retain full intent validation before native launch and
  final admission, plus the child's live authority checks. Prelaunch refusals
  release only proven never-started reservations, separately from native cleanup.

- Tests: keep SSH workspace descriptors portable while using native temporary
  storage for retained receiver scope checks on Windows.

- Source scanning: identical finding-bearing content at multiple paths no longer
  crashes reports; distinct source content, rules and occurrences retain their
  findings and blocking severity.

- Diagnostics: store new timing spans in operator state, keyed by the selected
  object root, so first-command telemetry cannot poison custom caches. Reports
  retain existing cache-local logs and honor explicit object-root selection.

- Retained PACKAGE receivers: reuse parsed Component/Flavor catalogs and project
  definitions within one request, with isolated returned definitions, fresh file
  reads, project-context checks and complete catalog/selected-input validation.

- Tests: isolate original-adoption CLI diagnostics while preserving complete
  project snapshots and recorded refusal telemetry.

- Native SDK source admission: allow up to 1,000,000 files, 1 GiB per file and
  16 GiB total while preserving source identity, security and custody checks.

- Retained packaging foundation: add bounded canonical tree shards and explicit
  unit ownership with typed dependencies. Preserve composed link topology and
  shared structural directories without copying another unit's payload. Public
  per-unit packaging and native worker qualification remain in progress.

- Whole-project continuation: distribute exact accepted-source selectors to their
  current Component roots, reject foreign selections before execution, and retain
  aggregate publication IDs while preserving cache history.

- Accepted-source continuation: scope provider discovery to the requested Component
  lock and honor existing exact cache-entry selectors before ambiguity rejection.
  Authenticate the choice through dispatch, fresh acceptance and artifact/run
  replay while preserving historical memberships.

- Accepted-source transport: include declared readable project-relative caches in
  the authenticated source archive even when Git ignores them. Preserve cache
  roots, read policy and fresh acceptance without invoking a coding agent.

- Worktrees: add internal read-only audit-input capture and private immutable
  observation journals with interrupted-publication recovery. Preserve source and
  peer index metadata; full audit and retirement remain pending.

- Worktrees: add bounded read-only ownership discovery for registered checkouts
  and legacy peers. Distinguish independent repositories and unresolved custody,
  preserve operator data, and refuse changes observed during discovery. Full
  migration audit and retirement remain separate requirements.

- Worker bootstrap: recognize FreeBSD and use its declared native package and
  coding-agent requirements. Observation-only detection skips clock queries and
  adjustment; explicit installation retains best-effort native synchronization.

- Accepted-source builds: discover verified retained source in project-declared
  readable cache targets without creating stores during lookup; preserve membership,
  uniqueness and write-only policy checks.

- Adoption: show recovery outcomes before verbose failures and retain bounded, redacted private failure reports outside project rollback, without deleting older evidence.

- Adoption: preserve bounded baseline failure diagnostics through onboarding and document explicit external JavaScript dependency bindings for source-only sandboxes.

- Restore original source and Git custody after failed lift-shift parity. Require
  complete quarantine before deleting scaffold, retain unexpected recovery
  contents, and report incomplete recovery explicitly.

- Preserve ignored tracked files and untracked siblings when adoption quarantines
  partly tracked directories. Keep indexed aliases and staged changes through
  rollback, recognize dangling relative aliases, and refuse failed Git recovery
  without silently losing index custody or deleting untouched source.

- Keep onboarding plans free of performance-log writes so planning from the
  target directory preserves its reviewed identity. Retain apply diagnostics,
  real plan-drift refusal and custody of pre-existing build content.

- Keep retained `implementation/` dependencies and outputs outside Component
  validation and authority/lock discovery. Reuse the bounded catalog boundary,
  preserve nested authored Components and reject actual legacy-only authoring.

- Preserve multicall invocation names in host tool probes so `rustc` and `cargo`
  aliases execute their selected tools rather than the resolved rustup manager.
  Keep declared package provenance and version checks; rustup-only provider
  readiness remains a separate proposed design.

- Provide an explicitly started loopback reference HTTP artifact cache with
  separate reader/writer credentials, conditional immutable publication, bounded
  pending uploads and connection deadlines, and the existing committed-cache
  quota/retention owner. Document private TLS-proxy deployment and native
  qualification requirements; cache bytes remain untrusted.

- Keep native child promotion on its reviewed build-system choice or an exact,
  unambiguous parent preference instead of adding template Bazel alongside it.
  Preserve conflicting-axis and no-op refusals; clarify that qualification uses
  accepted defaults without replaying already-folded selectors.

- Add explicit project-specific catalog and pinned-input scale ceilings for large
  retained trees, preserving ordinary defaults and independent per-file bounds.
  Bind limits to project authority through loading, lock planning and validation;
  keep pinned byte accounting linear in admitted files.

- Add opt-in mechanical verification of the remote default-branch README against
  published GitHub release titles, tags, asset URLs, sizes and SHA-256 digests.
  Preserve stable release entries during prerelease verification and reject stale
  or contradictory release claims with expected and observed values.

- Isolate plain Python library acceptance from ambient interpreter/site startup
  and disable bytecode writes; retain separately admitted wheel and SDK drivers.

- Add an explicitly pinned zero-argument public-signature contract and versioned
  exhaustive generated-test coverage, binding the mode through recipes and source
  evidence while preserving default v1 diversity and private acceptance answers.
  Refuse incompatible aggregate project case minima before generation.

- Detect root Cargo workspaces as Rust despite incidental Python/C++ helpers,
  preserve mixed-language observations and propose Cargo packaging.
- Keep retained conversion locks on the existing pipeline-delegation Flavor,
  preserving original Cargo commands instead of imposing generated-code requirements.
- Distinguish failing retained commands from capped recorded-output excerpts;
  oversized successful output remains accepted and its full stream digest retained.

- Verify Rust library symbols shared by multiple capabilities without emitting
  duplicate imports; retain every declared capability and missing-symbol refusal.
- Clarify release README update ordering and derive asset digests from published
  provider metadata or downloaded published bytes before final verification.

- Keep project lifecycle lock and owner files out of Git after initialization
  and framework updates, while preserving local ignore overlays.

- Document all 88 canonical skills in a task-oriented catalog, including document,
  presentation, host and deployment boundaries; compare Google skills discovery
  and composition with revision-pinned reuse recommendations.

- Reuse compatible Cargo target directories across Standard builds, preserving
  unchanged source timestamps and verifying retained workspace integrity. Keep
  toolchain/target isolation, fresh dependency evidence and failed-build cleanup.


- Support both OpenCode v1 and v2 coding CLIs. Preserve v1 pure-mode generation;
  detect v2 capabilities and use a private server with native deny-by-default
  permissions, owned configuration verification, and captured server diagnostics.
  V2 uses fresh provider state and process environment credentials; saved logins
  remain supported by the v1 path.
  Worker model checks also select v2 standalone mode. Existing host-install v1
  pins remain valid; v2 rejects ambient configuration it cannot isolate.
- Retry one bounded retained remote cleanup against the same exact
  controller-owned attempt paths when the first cleanup returns nonzero. Admit
  the already-returned lifecycle result only after cleanup succeeds, and remain
  fail-closed after the bounded retry.

- Preserve the direct baseline's exact admitted authored-source paths through
  retained wrapper parity, including tracked source beneath conventionally
  generated directory names, while continuing to exclude new build output.

- Retry one verifier-owned retained wrapper-parity source capture when the
  pre-dispatch local archive fails transiently. Preserve the successful direct
  baseline in memory, bound the retry to the same source and process, and keep
  changed source, invalid scope, transport, and post-dispatch failures closed.

- Admit Repo Tools' authoritative current-run test count from either a
  configured build tree or the default root `_testoutput` directory, while
  preserving bounded paths, freshness checks, and symlink refusal.

- Keep long SSH and SCP lifecycle channels alive with bounded OpenSSH
  server-alive probes, so otherwise-silent retained build/test/package runs can
  return their exact result instead of losing the controller connection.

- Retained remote execution: clean exact controller-owned attempt workspaces even
  when native build tools create read-only output directories, without following
  symlinks or broadening cleanup scope.

- Add independent 1.3.1 lab projects with real Component/Flavor locks, authored
  retained inputs and verifier-owned browser contracts. Make `litai build` and
  `litai run` the attendee path; keep preview assembly in a maintainer guide.
  Include project inputs in the offline kit and scope lab CI to source/browser
  checks. Progressive multi-Component curriculum work remains open.
- Welcome Unprompted AI attendees with a from-zero setup guide, emailed OpenRouter key instructions and accurate assistant choices. Record the published 1.3.1 downloads and the temporary resource-driven Windows matrix suspension, with restoration required next release.
- Scope conference website scripts and the two 1.3.1 publication records to documentation feedback; preserve broader qualification for product source, lab implementations and unknown records.

- Record the release owner’s explicit 1.3.1-only Windows qualification exception.
  Linux and macOS, current lifecycle evidence, artifact custody and publication
  verification remain required; Windows qualification is not claimed.

- Overlap independent installed-wheel HTML and project/package fixtures with
  separate mutable parent repositories and synchronized timing writes. Require
  both branches before retaining qualified artifacts; preserve every check and
  the existing native release deadline.

- Distinguish detected installed-payload replacement from ordinary open failures on systems without `O_NOFOLLOW`, preserving fail-closed payload admission.

- Keep standard Python bytecode caches out of documentation asset authority and isolate native qualification caches per run; explicit cache links remain invalid.

- Give the isolated native Windows live test its own fixed pytest temporary
  directory, preserving its JUnit report without relying on pytest-current symlinks.

- Reuse byte-revalidated Flavor graph metadata within a single read-only verify,
  while rebuilding each authority graph and checking current skills independently.
- Run native Windows wheel checks and the remaining test suite concurrently after
  the isolated live dependency control. Preserve every check, existing deadlines,
  separate durable streams, owned-process cleanup and both JUnit reports.

- Preserve verified Python import aliases in generated third-party SBOMs, including
  CUDA distributions that import under a different name; retain installed payload
  verification and refusal of invented framework authority.

- Accept FreeBSD readelf's exact ELF64 x86-64 machine spelling during native SDK
  admission, alongside GNU's spelling. Preserve the raw observation and all
  target/byte checks; architecture refusals now report expected and observed values.

- Reject cyclic roadmap completion prerequisites before supported work/template
  imports and during documentation, project and release validation. Report cycle
  paths through work items and release phases without removing release goals.

- Match the native Windows gate to hosted CI's dependency-observation isolation:
  run the live admitted-receiver case serially, then run the remaining suite once
  with normal parallelism. Retain separate JUnit reports and unchanged live deadlines.

- Add explicit non-POSIX ACL-brand refusal and handle-cleanup regression coverage;
  retain source-bound native, parallel-package and installed-wheel proof for the
  completed ACL-preflight and changed-ancestor diagnostics goals.

- Apply documentation-only CI selection to exact default-branch pushes as well as
  pull requests. Keep full qualification for product changes, unknown diffs, manual
  runs, release branches and tags; documentation publication remains independent.

- Publish a browsable conference documentation website with the HTML deck, approved
  onboarding film and captions, truthful interactive lab material, a two-hour presenter
  guide, search and a downloadable offline attendee kit. Deploy the website independently
  of product CI so conference documentation can reach attendees promptly.

- Correct the visual labs' illustrative-role diagrams and authored-source provenance;
  expand Grumpy Counter's UI/animation/acceptance specification, label its modulus
  control and neutral integer 1, and expose complete bundled sources plus a separate
  color-keyed surrounding-harness panel. Canonical progressive lab conversion remains
  in progress; these documentation checks are not lifecycle admission.

- Restore proportional PR feedback for Elixir/Mix: ordinary changes retain one
  Ubuntu native smoke cell, Elixir-scoped changes run all six OS/version cells, and
  main and release qualification remain exhaustive. Treat `PROJECT.md` and
  `CONTRIBUTING.md` as documentation-only inputs so prose changes do not rebuild the
  product matrix.
- Add a version-aware current-feature map, synchronize the main documentation entry
  points with the 1.4.0 development line and separate 1.3.1 patch program, and add a
  reproducible conference evolution deck. Its primary artifact is now a self-contained,
  offline HTML5 presentation with keyboard, touch, notes, fullscreen, deep-link, reduced
  motion, and print support; PowerPoint remains an editable compatibility export.
- Add six progressive, cheeky, free-standing visual labs that expose their Component
  specifications and interactive DAGs while spanning math, physics, audio, music, 3D,
  and video.
- Preflight the selected FreeBSD POSIX ACL backend inside the authorized retained
  workspace before input capture. Apply, read back and exactly restore a real
  named-user access/default ACL probe, remove its private directory, and report an
  actionable POSIX.1e mount-option diagnostic when the filesystem refuses ACLs.
- Preserve fail-closed retained-root verification while reporting the exact
  missing, redirected or identity-replaced ancestor, lineage depth and
  expected/current filesystem identities. Add deterministic concurrent ancestor
  replacement coverage so a byte-identical replacement remains a refusal with
  actionable evidence.

- Always load an existing release policy during contribution sweeps, including
  when callers supply both version and current milestone explicitly, so those
  convenience arguments cannot bypass the policy-bound roadmap goal manifest.
  Explicit-version standalone sweeps remain available only when the policy file
  is genuinely absent; malformed policy still fails closed.

- Qualify the real Windows admitted-receiver dependency closure in a dedicated
  non-xdist CI step so hosted-runner contention cannot consume its unchanged
  per-observation production deadline; retain the same live profile and native
  dependency checks and fail the Windows job if the isolated proof fails.

- Publish the user-approved 1.3.1 animated onboarding film, *Eight Hours to Make
  Coffee*, with 86 recorded NVIDIA Magpie voice turns, complete SRT/WebVTT captions,
  poster, rebuildable authoring sources, exact review provenance and independently
  verified media hashes. Retain the previous film and its historical evidence.

- Add explicit current-request semantic payload re-admission and separately
  policy-controlled prior signed release binary input adoption. Both retain
  immutable prior evidence and require fresh signed native qualification and
  single-use authorization; neither adapter activates native dispatch or asserts
  source-build equivalence for binaries with unknown original compiler facts.

- Bound optional action-DAG reservations across CPU, memory, disk and network,
  serialize named mutable authorities within one coordinator, and coalesce
  immutable payload production while separately admitting each current request.
  Opt-in command BUILD integration reopens exact verified payload custody, keeps
  original build and fresh admission evidence separate, and retains failed command
  diagnostics. Declared safe BUILD/TEST actions support bounded identity-bound
  retries with retained attempts; mutable package/signing actions cannot retry.

- Add an optional animated onboarding authoring pilot with articulated SVG
  characters, recorded NVIDIA Magpie voice auditions, an offline Motion companion
  and deterministic frame/media checks. Voices are user-validated; a directed
  replacement cut now implements phrase-cued poses, listener reactions, props
  and purposeful holds, now visually accepted by the user. Add a full annotated
  pre-CI narrative with sharper Sam/LitAI banter and commit-pinned research into
  five real project integrations, with recorded-result and native-scope limits.
  Add a paced, restart-safe full-episode speech and rendering pipeline; the resulting
  12:04.896 local candidate passes deterministic chapter QA and independent media
  verification. The user subsequently approved the complete film, which is now
  published with 1.3.1; the pilot-stage pending status is superseded by the
  approved-film publication entry above.
  Video and presentation skills require explicit visual direction and separate
  motion-quality review before publication.

- Command action adapters (generation, test, acceptance, link, package,
  authorization, execution, build intent, plan finalization, build and
  finalize) now hold a worker as unknown ownership after any receiver
  `failure_code` response or post-actuation transport failure. The hold covers
  all of that worker's slots for the life of the indexer's slots, and the next
  acquisition fails with `action_slots.ownership_unknown` when no other eligible
  worker remains. Only trusted owner evidence passed to
  `CommandActionSlots.resolve_ownership` (owned-terminal exit or an admitted
  fenced lease) releases it. The one built-in self-resolution is a pre-staging
  FINALIZE `grant_unavailable` on a held grant-wait reservation; a grant lost
  later is reported as `action_finalize.grant_lost`. Known follow-ups: opt-in
  coalesced BUILD production has no production caller of `resolve_production`,
  so an unknown producer failure keeps that input key blocked for the builder's
  life. The unactivated semantic/binary adapters still spend their single-use
  grant before the final policy/plan re-check.

- Require every release goal to be explicit in the roadmap and complete before
  publication. Preserve deferred goals in a machine-checked release ledger and allow
  a move only with recorded user approval and a named future release.
- Fail document-pair publication preflight when a stable Google Workspace resource
  has an anonymous or foreign-domain reader grant, preserving the declared
  organization-restricted audience.

- Refresh documentation browser tooling to Puppeteer 25.16.0 and locked Zod
  4.6.7, eliminating both affected Zod paths while retaining strict audit gates.

- Reuse parsed catalogs within read-only lock checks and diffs while retaining
  fresh input, requested-root and authority validation.
- Diagnose incompatible scaffold skill dependencies before update writes, preserve
  selected parent authority and apply the compatible subset without changing pins.
- Allow safe custom onboarding paths in v2 projects and audit project-owned
  coding-agent entry points without modifying instructions. Original-source
  adoption reports missing or stale delegates before onboarding is complete.

- HTML verification reconstructs retained views from their complete observed
  inputs while preserving independent final source, framework and output checks.
  Complete catalog resolution shares bounded exact-JSON schema checks within the
  operation while rebuilding reference registries and retaining fresh file checks.
  Native performance qualification remains in progress.

- Preserve both retained executable declarations when the native Windows identity
  fixture refreshes its manifest, keeping command and late-drift qualification active.

- Keep private source-install and worker runtimes usable when POSIX Python is
  launched through an alias outside its distribution, while retaining copied
  executables and their native runtime dependencies.

- Load MAC contract schema validation only when its project command is selected,
  avoiding optional URI parser initialization in ordinary project command startup.

- Patch documentation math rendering to KaTeX 0.18.2, preserving explicit trust
  options while refusing inherited trust and clearing all dependency audit findings.

- Update the documentation tool lock to patched DOMPurify 3.4.17 while keeping
  critical/high dependency audit gates enforced.

- Preserve reviewed executable intent when capturing and verifying retained inputs
  on Windows. Carry verifier-owned output executable intent into sealed manifests
  and packaging, while POSIX continues to require native execute permission.

- Read installed wheel RECORD inventories directly while verifying every selected
  member from current bytes. Avoid redundant metadata existence scans and refuse
  missing recorded payloads; preserve canonical distribution identities. Read
  payloads through stable regular-file descriptors and refuse a symlink swap at
  the open boundary, including a link to the original inode.

- Bind reviewed captured runtime directories to retained native SDK commands,
  preserving complete native dependency observations and SDK-owned placements.
  Reject ambient injection, shadowing, drift and revocation; retain captured
  context in versioned command evidence. Installed native qualification remains
  required before release acceptance.

- Connect public local retained execution to fresh source-built SDK producers
  under an explicit recipe/snapshot selection policy. Preserve the earlier
  run-bound policy, authorization, complete custody and revocation checks.
  Full installed/native qualification remains in progress.

- Integrate native original-source admission with reviewed receipt-preserving
  first binding. Keep the native completely-unbound route and the receipt-only
  route distinct. The exact combined candidate passes controller regression,
  installed wheel qualification, and isolated FreeBSD/controller binding and
  metadata-only original-adoption probes. Retained execution, compiler SDK and
  release admission remain separate gates.

- Plan and explicitly apply a retained project's first Standard lifecycle binding
  without discarding its existing receipt policy or historical evidence. Preserve
  ordinary rebind plans and reject policy weakening, authority drift and custom
  executable-driver replacement. Native execution still requires qualification.

- Admit native FreeBSD x86-64/aarch64 targets in pinned repository child lifecycle
  declarations. Preserve read-only planning, exact host-target execution matching
  and refusal of unsupported targets. Native and installed renewal is in progress.
- Bind native source and selected package plans exactly, preserving environment
  and device obligations and rejecting cross-plan results. Capture Windows
  retained fixture executable names and adjacent native Python DLL inputs in the
  shared fixture; keep production executable and dependency guards unchanged.

- Add strict native tree package projection/result codecs and published schemas.
  Preserve complete tree provenance and provider identities; reject mixed formats,
  altered policy and oversized raw inventories before nested decoding. Decoding
  does not grant producer or package execution admission.

- Make the concurrent inspector-mutation fixture deterministic: inspect its tool
  before mutation, then require the exact inspector-change refusal and cache
  invalidation. Native Windows repetitions, full controller regression and
  focused installed FreeBSD package/execution checks pass.

- Select installed `gmake` before base `make` in the POSIX receiver custody
  fixture, retaining actual GNU Make discovery and tool-substitution refusals.

- Bind retained Windows command system context to the native OS directory and
  live directory identities, refusing caller injection and later drift. Inspect
  independent PE dependencies concurrently with deterministic graph assembly,
  unchanged deadlines and cache invalidation on inspection failure. Installed
  qualification and full compiler SDK integration remain pending.

- Add an explicit native FreeBSD tree pkg provider and live SDK resource-owner
  dispatch. Preserve hard links, symbolic targets, empty directories and native
  metadata; verify bounded archives independently and refuse altered topology,
  hooks, checksums and trailers. Retain environment/device obligations without
  inventing package coordinates. Match native shared-library summaries for private
  library names while retaining complete imports in SDK dependency evidence.
  Full compiler SDK and default lifecycle qualification remain open.
  Preserve native Unicode PAX charset and directory-path forms while rejecting
  changed names/targets; native tests include case-distinct links and long NFC names.

- Integrate the reviewed Windows retained/interpreter fixture repairs from PR #89
  and bind an executable Windows placeholder for the retained output-PATH case.
  Keep production custody, discovery and receiver deadlines unchanged.

- Add a distinct tree package plan/result and deterministic PAX TAR provider.
  Preserve file modes, empty directories, symbolic targets and hard-link groups;
  independently reject rehashed topology/byte/mode changes and unbound trailers.
  Bound extended metadata before allocation. A live SDK resource owner binds the
  exact completed producer and rejects ownership loss during packaging. A real
  compiled-library API works after producer retirement, extraction and relocation
  on macOS and FreeBSD. Native pkg/runtime/qualification integration remains open.
  The exact clean-commit wheel passes qualification; its offline FreeBSD install
  passes all 14 focused tree/TAR/API checks without skips, using installed modules.

- Define explicit artifact/resource package tree inputs carrying complete directory,
  alias, naming and provenance authority. Reject overlapping package namespaces;
  reuse existing bounded tree custody for byte relocation and verification.
  Package plan, provider, runtime and qualification integration remains open.

- Add explicit retained input topology policy, preserving canonical hard-link
  groups and case-sensitive target names through capture and verification.
  Keep legacy manifest and role identities unchanged. Reuse physical file reads
  without sharing CAS inodes, reject external links and identical-byte link
  replacement, and clean up failed placement. Join retained SDK files, aliases
  and directories to the completed live source-build owner.

- Carry completed tree SDK products through live consumers and source/resolved
  CycloneDX evidence, retaining alias and logical/physical library relationships.
  Refuse forged runtime bindings and identical-byte topology drift. Tree packaging
  explicitly refuses until link-aware package input custody is implemented.

- Select explicit tree SDK recipes through locked Flavor authority and retain
  completed source-built tree products. Verify alias topology around native
  inspection, retain logical/physical library bindings, and preserve the generic
  observer's symlink refusal. A relocated source-built C API fixture passes on
  macOS and FreeBSD; retained and package integration remain open.

- Bind tree-aware SDK snapshots and layouts to exact input/import/license claims,
  capture limits and naming semantics. Verify selected output-license bytes and
  complete snapshot identity during byte capture/relocation. Legacy decoders and
  legacy recipes refuse mixed formats; complete consumer admission remains open.

- Add a versioned SDK tree contract preserving symbolic alias text, canonical
  hard-link ownership and resolved targets. Bind explicit case-sensitive target
  names while preserving portable collision refusals. Refuse escapes, dangling
  targets, cycles, ambiguous ancestors and excessive resolution work. Legacy SDK
  snapshot identities and alias refusals remain unchanged. Source-level capture
  and relocation reuse no-follow input custody, preserve closed hard-link groups,
  verify destination case sensitivity and clean up failed placement. Canonical
  retained-input, consumer and package integration remain pending.

- Scope named-user search through private FreeBSD retained allocation directories
  to eligible test actions. Protect unrelated siblings, refuse inaccessible
  outside ancestors, verify effective access after dropping identity, and restore
  exact permissions before accepting cleanup. The installed FreeBSD retained run
  passes all 24 original tests and 11 independent checks, restores private access
  and admits its local-runtime receipt. Canonical SDK, pkg and release
  qualification remain separate.

- Reuse bounded, current-name-checked directory handles during retained input
  discovery, snapshot copying and private CAS validation. Preserve hashing,
  complete inventories, alias closure and cleanup; refuse a replaced parent
  before publishing even when the copied file bytes remain identical.

- Retain the shared library required by copied standalone macOS Python executables
  when creating the private source-install runtime, allowing Python and pip to
  start while preserving self-update executable custody. Windows keeps its native
  creation mode. Share this standard-library-only environment owner across source
  installation, offline worker bootstrap, wheelhouse export and wheel verification.

- Register both retained allocation-inspection resources in the v2 schema index,
  restoring complete catalog validation. The frozen v1 catalog is unchanged.

- Add development retained secondary-account identity checks and FreeBSD POSIX
  descriptor ACL custody, preserving masked permissions for other principals and
  restoring exact original access/default ACLs after failures or drift.
- Bind optional secondary test views and fresh fixtures into retained profile
  identities. Add a separate private provisioning inspector with fresh challenges
  and permanent revocation on allocation or configuration drift. These are
  development contracts; installed allocation and lifecycle integration remain
  unqualified.
- Add a development FreeBSD read-only view owner with effective kernel flag and
  vnode identity checks, scoped test activation, source/path currentness and
  private-root restoration before unmounting. Busy mounts and incomplete fixture
  cleanup cannot support acceptance. Installed execution remains unqualified.

- Integrate typed allocation custody and named secondary view/fixture arguments
  into the retained command workspace. Reserve views before build, seal export
  bindings after build and grant access only around eligible test commands.
  Exceptions revoke access; constructor failures retain private backing trees.
  Bind successful cleanup and allocation observations into retained completed-run
  identities. The local CLI resolves operator-private inspection authority and
  places selected runs under its allocated prefix. Installed qualification,
  actual provisioner validation and complete original-suite coverage remain open.

- Declare FreeBSD Python SQLite support through the existing Flavor host-bootstrap
  contracts and native `py312-sqlite3` realization. Require package registration
  and an in-memory query through the current interpreter before reporting it ready.
  Model the native Python version explicitly in controller fixtures so Python
  3.11 CI can verify the FreeBSD 3.12 contract, including rejection of an older
  interpreter despite a successful package/module probe.

- Reuse bounded POSIX directory handles within retained input verification,
  preserving current-name and ancestor checks, complete inventories, bytes and
  modes. Fresh verifications share no cached trust; low-descriptor environments
  and Windows retain the preceding traversal path.

- Bound strict CycloneDX object uniqueness validation with structural JSON keys,
  preserving the official schema, reference registry, complete provenance and
  canonical BOM identities for large retained inventories.

- Expose original-source retained planning and full lifecycle execution on
  `build` and `test` through the existing retained owner. Preserve explicit
  plan/host authorization, locked configuration and distinct receipt/custody;
  read-only plans no longer render as failed builds or generated run exports.
- Acquire exact Git catalog commit snapshots with shallow ancestry and matching
  selected catalog submodule revisions. Fetch selected catalog directories without
  unrelated file contents when the Git server supports filtering. Preserve
  canonical provenance and destination state on failed acquisition.

- Let adopted projects establish their first Standard lifecycle binding through
  the reviewed installed-wheel plan/apply command, preserving the complete policy
  and rejecting missing receipt paths, partial configuration or stale authority.

- Bind development local retained runs to fresh actual worker observations and
  selected OS/architecture policies, rejecting mismatches before commands.
  Retain plan-bound worker context through live receipt custody without changing
  existing receipt wire identities when that context is omitted.

- Connect development local retained execution to the existing live workspace
  and receipt owners, with fresh authority checks and retained command streams.
  Original authority is preserved; canonical installed CLI, native and public
  package/release qualification remain open.

- Native Swift compiler discovery preserves compiler mode after resolving executable
  aliases, and Swift builds replay the pinned SDK environment.

- Repository maintenance consolidates superseded reviews and inactive worktrees
  while preserving unique commits, ignored qualification evidence and open gates.

- Swift generation uses one top-level entrypoint and validates every Swift source file together, preventing auxiliary tools from breaking the native build after generation.

- Source installation retains the standalone macOS Python shared library before bootstrapping pip in copied private runtimes, preserving self-update custody.
- Retained Windows commands bind native system-directory context and revalidate its directory identities without inheriting caller injection.
- Shared Windows retained fixtures capture executable suffixes and actual Python runtime DLLs before rebuilding their input bindings.
- Windows Python-discovery aliases retain their base runtime; loader-role fixtures use a supported platform while preserving explicit Windows refusal.

- Python libraries: reject single-file build profiles before generation and identify supported directory or wheel profiles, avoiding futile rebuild retries.

- Rebuild CLI: accept a Component's `component.md` path for Standard rebuild and report invalid locked authority without an uncaught exception. Reject symlink entry points before resolving them.

- Registered native children support reviewed Standard rebinds that coordinate the
  parent registry. Signed promotion replacements retain the previous unqualified
  child as recovery evidence and refuse stale inputs or qualified destinations.

- Bind generated GitHub and GitLab issue, review and CI commands to the selected repository and host, including forks and nested GitLab groups, so ambient CLI defaults cannot redirect them.

- Build and export verifier-admitted retained source without a coding agent. A live
  reviewed qualification records source admission alongside complete acceptance;
  accepted-only builds still require fresh tests and independent acceptance.
- Preserve explicit cache retirement records so verified lookup and portable cache
  transfer retain immutable history while refusing unexplained missing memberships.

- Give the complete native packaging proof fixture enough dispatch and build-grant headroom to reach its format checks on slower workers; production execution limits and authorization defaults stay unchanged.

- JavaScript generation distinguishes executable bundle registries from inert bundle-writer text, preserving rejection of missing executable modules.

- Windows dependency observation discards partial inspector facts after a failed capture, so subsequent captures cannot reuse an incomplete DLL closure. Legacy PE cache entries are re-inspected after upgrade.

- Let development retained profiles explicitly select build-output command
  directories before captured tools, so original tests can invoke newly built
  products by name. Preserve default identities and refuse undeclared or
  redirected selections; public execution qualification remains pending.

- Add development original-source adoption with a reviewed Git/project-bound
  plan and metadata-only apply. Preserve the existing source hierarchy and
  original release authority; reject legacy conversion transitions. Execution
  and native qualification gates remain unchanged.

- Verify committed Component locks against their declared target while retaining
  current project Flavor-policy and resolution-audit checks. Valid non-host locks
  no longer become stale merely because project verification assumed `host`.



- Inspect independent Windows PE images concurrently within the existing
  receiver dependency-observation deadline. Preserve exact image/inspector
  bindings, loader resolution and fail-closed revalidation; qualification is
  in progress.

- Fix Windows retained dependency and BOM contract fixtures so their simulated
  tools retain executable-mode validation before exercising custody assertions.
  Use real Windows venv launchers for isolated interpreter discovery, exercise
  POSIX loader-path guards explicitly so native conformance checks exercise their
  intended contracts.

- Admit native FreeBSD x86-64/aarch64 targets in pinned repository child lifecycle
  declarations. Preserve read-only planning, exact host-target execution matching
  and refusal of unsupported targets. Native and installed renewal is in progress.

- Invoke explicitly configured FreeBSD SSH action receivers through the native
  command shell, preserving literal arguments without requiring interactive Bash.
  Native capability/index receiver renewal remains in progress.

- Add development retained-profile runtime library paths rooted in captured
  SDK/toolchain/dependency inputs. Bind POSIX tool execution and native dependency
  inspection to the same reviewed search order while preserving credential-free
  defaults and legacy identities. Native/installed qualification remains open.

- Add development retained filesystem acceptance cases with private fixtures,
  actual size/content/mode observations and unchanged legacy case identities.
  Reject zero-exit wrong products, fixture substitution, unsafe nodes, extra
  output and exceeded budgets; retain actual facts in receipts and preserve
  separate run/case dependency bindings. Native/installed qualification is open.

- Connect development retained-run package custody to the existing native
  FreeBSD pkg builder and inspector. Require live admission and the selected
  pkg Flavor lock; retain both BOMs, receipt/run evidence, native projection
  and tool metadata. Preserve ZIP wire identities. Native construction,
  installed/public lifecycle and per-unit source/ports qualification remain open.

- Independently inspect accepted FreeBSD ELF payloads when checking native pkg
  required/provided library metadata. Reject substituted, missing or duplicate
  names and malformed ELF tables; exclude internal libraries from external
  requirements. Native and installed qualification remain in progress.

- Match development FreeBSD pkg inspection to native manifest timestamps and
  reproducible numeric owner encoding, requiring explicit root/wheel names.
  Native shared-library metadata integration and qualification remain open.

- Reject unplanned ACLs, file flags and extended attributes in development
  FreeBSD pkg archives, even when payload bytes and the outer digest match.
  Standard PAX fields must preserve the exact declared member metadata.

- Route the development package-pkg Flavor through public plan/build/verify.
  Preflight native tooling before rebuilding; bind both BOMs and native projection
  evidence through the accepted lifecycle. Initial construction requires a local
  FreeBSD host target; native and installed qualification remain in progress.

- Add development FreeBSD pkg projection and native construction/inspection
  primitives, binding ABI, dependencies, ownership, modes, both BOMs and static
  native tooling. Reject substituted plans/results, unsafe members, hooks,
  checksum drift and trailing archive data. Native qualification and public
  provider integration remain in progress.

- Package locally admitted retained runs through the existing ZIP provider using
  distinct retained-origin plans/results. Bind the selected packaging Flavor,
  exact accepted payload, authored specifications, both BOMs and receipt evidence;
  retain and independently verify archive bytes. Read-only planning and current
  source checks preserve original authority. Native pkg, installed/public lifecycle
  and whole-system scale qualification remain open.

- Mint distinct local retained-origin receipts from complete current runs. Stream
  original source/link bytes and sealed exports into the existing CAS, retain both
  BOMs and command/test/verifier evidence, and reconstruct exact package inputs
  after scratch retirement or CAS relocation. Reject stale source/policy/plan,
  corruption and destination replacement. Receipt JSON alone grants no admission.
- Observe explicitly admitted source symlinks through the verified manifest
  selection of regular native files, preserving default tree-symlink refusal.

- Bind retained SDK files to exact selected producer products and selected locks.
  Reuse live SDK materialization, native inspection and revocable per-command
  authorization for both declared commands and independent verifier cases; carry
  repository source proofs into the resolved BOM and recheck grants at completion.
  SDK-bound runs reject missing producers, substituted files and incomplete
  closures. Retained receipt, package and public execution qualification remain open.

- Join complete retained command, test, independent acceptance and source/resolved
  BOM observations with sealed final exports. Refuse partial or mixed runs, missing
  package members and changed source/export/native dependency custody. The joined
  record preserves original authority; SDK, receipt and package admission remain open.

- Bind retained command execution to exact source and resolved CycloneDX
  observations before tests. Preserve original source identity, full input/build
  export manifests, declared SDK/dependency files and frozen native graphs;
  reject drift, graph conflicts and managed-origin substitution. SDK admission,
  final package evidence, retained receipts and public execution remain open.

- Add opt-in independent retained-export acceptance. Bind withheld verifier bytes
  and selected Component locks; run bounded executable cases with exact binary
  stdin, exit, stdout and stderr checks. Revalidate source/export custody and
  native dependencies, reject stale or incomplete policies, and preserve legacy
  profile identities. Public execution, retained receipts and package/release
  qualification remain separate open gates.
- Checkpointed Python tests support isolated module processes, configurable CPU-based
  concurrency and serial barriers. The controller preserves ordered outcomes and
  repair markers, including skipped cases and duplicate instances, and stops owned
  worker trees on failure. The Windows gate exposes pytest worker configuration;
  wheel smoke can retain operation timings and exercises the installed parallel runner.

- Project verification refreshes the current receipt through the complete
  host-eligible sample lifecycle, with reviewed driver and runner bindings.

- Generation guidance gives implementation-test cases distinct names from
  independent acceptance cases. Windows GPU probe tests allow bounded time for
  cold PowerShell startup on busy runners.
- Sample generation retries a rejected JavaScript bundle with a missing local
  module within the existing three-candidate limit, retaining rejection evidence.

- Add explicit internal POSIX source-symlink custody. Retain relative target
  text and its identity without traversing directory aliases; reject missing,
  escaping, cyclic or redirected inputs and preserve links in immutable snapshots.
  Default discovery refusal, legacy identities and public execution refusal
  remain unchanged. Native Windows link materialization remains unsupported.

- Retained manifests can bind every file and directory to exact canonical
  Component authoring through explicit ownership prefixes. Planning rejects
  uncovered inputs and unknown/stale catalog owners while preserving original
  source authority, selected locks and the unqualified execution refusal. Legacy
  manifest identities stay unchanged. Indexed directory validation removes the
  file-by-directory cross product for large native input trees.

- Retained command execution observes captured native dependencies using its
  sanitized environment, freezes the graph and rejects dependency or command
  context drift before and after each process. Command observations bind that
  graph identity. This adds runtime custody; SDK/BOM admission and retained-origin
  acceptance, receipt, package and release qualification remain required.

- Snapshot replication's core platform check accepts native FreeBSD while still
  refusing foreign Flavors and unsupported hosts.

- FreeBSD exclusive directory publication uses the native no-replace rename,
  preserving concurrently created destinations. Missing OS/filesystem support
  remains an error with no replacing fallback.

- Snapshot-replication conformance shares native Flavor selection across its
  proof and failure tests, including versioned FreeBSD hosts. Unsupported hosts
  continue to refuse rather than inheriting another OS's authority.

- Retained-harness SSH routing admits explicit FreeBSD workers and checks the
  receiver OS and configured CPU architecture before commands run. Optional
  Ninja/uv archives bind their native platform; unavailable providers refuse
  before transfer, and receivers reject foreign binaries. Source-only harnesses
  do not require an optional tool provider. Full retained-project lifecycle and
  native installed-connector qualification remain separate gates.

- Read-only retained planning exposes its managed SBOM graph from the same verified
  current Component locks as the reviewed plan. Identity-only lock readers retain
  their API and stale-input checks. A stale loaded project or mismatched graph
  refuses; planning still grants no execution or lifecycle receipt.

- FreeBSD filter/auxiliary observations bind loader contexts rather than changing
  shared native file records. SDK projection preserves every program/image/target
  fact, rebinds portable paths and context hashes, and keeps actual file conflicts
  fatal. This corrects the native SDK/consumer observation conflict; native
  qualification remains required.

- Managed CycloneDX graphs distinguish original retained projects from Component
  revisions. A retained root binds the reviewed plan and complete Component-lock
  inventory, preserves shared dependency authority and rejects origin substitution
  and forged managed claims. Runtime dependency and release qualification remain
  separate gates.

- Retained-project planning binds the actual configured release policy and
  repository branch. Alternate policy files, duplicate JSON keys, stale bytes
  and substituted release authority refuse before execution. Retained metadata
  shares bounded streaming custody; publication remains separately gated.

- Native SDK layouts, acquisition and dependency evidence support explicit
  FreeBSD targets and versioned FreeBSD host names. Runtime inspection uses the
  native ELF observer while retaining OS and architecture refusal; independent
  consumer acceptance remains required.

- The sample ladder recognizes native FreeBSD hosts and selects the FreeBSD OS
  Flavor in recipe planning and explicit receiver checks, preserving foreign-OS
  sample filtering. Native execution qualification remains separate.

- Retained-project planning binds the original case inventory and skip permissions
  to the configured project receipt policy. The command workspace reopens sealed
  test reports and refuses missing, extra, duplicate or failed cases, unauthorized
  skips and too few actual passes before acceptance. Command exits and baseline
  exceptions cannot stand in for tests. Full retained-project receipt, SBOM and
  release qualification remain pending.

- Python toolchain discovery supports versioned commands such as FreeBSD's
  `python3.12` without requiring an unversioned compatibility alias. Explicit
  pins, PATH directory preference and actual runtime identity checks remain
  authoritative. Builder admission failures return typed CLI JSON instead of an
  uncaught traceback.

- Exact retained-source rebuilds use a distinct non-executable input selection
  without discovering or invoking a coding agent. The fixed no-model scope and
  source binding preserve retained provenance, current recipe/test/SBOM checks,
  native execution and independent acceptance. Model overrides and generation
  calls refuse; original-source full-project qualification remains separate.

- Add a native FreeBSD x86-64 `pkg` host-install realization and honor its
  `gmake` probe. OS tuples require the complete selected non-alternative tool
  closure and at least one declared coding agent; unsupported explicit agents
  fail before probing or installation. Package-manager success still requires
  current package provenance and behavioral/version verification.

- FreeBSD native dependency inspection binds ELF imports (including potential
  filter/auxiliary targets), interpreter, hints,
  global library maps and explicit loader paths without running target images.
  Changed loader inputs, unresolved imports and unqualified controls refuse.
  Worker/cache-tool and retained native guards carry FreeBSD loader context.
  Native inspector processes enforce stream budgets and terminate owned process
  trees on timeout or overflow.

- Add an internal retained-project command workspace with exact plan authorization,
  captured tools, isolated scratch/home, bounded process trees and revalidated
  input/export custody. Profiles reject overlapping output owners and payloads
  without declared producers. Public retained execution and release qualification
  remain unavailable pending SBOM, independent acceptance and receipt integration.

- Contributor dependency builds isolate parent Make flags from pip subprocesses,
  allowing native Rust builds to establish their own jobserver while preserving
  explicit compiler limits and package-source settings.

- Worker source uploads, evidence downloads, release checkout synchronization and
  alignment file copies carry the configured SSH program through SCP. Default
  OpenSSH arguments remain unchanged; invalid transport names still refuse.

- Add offline worker wheelhouse export from reviewed native-built wheels. It
  snapshots and verifies local candidates, resolves without a package index,
  rejects direct URLs and redirected files, and retains closure/installed-file
  verification. FreeBSD platform tags now supply FreeBSD dependency markers and
  must match the receiver's native tag; unknown targets cannot become Linux.
- FreeBSD Make bootstrap discovers versioned Python packages when the optional
  unversioned meta port is absent, preserving existing PATH/alias preference.

- Add explicit FreeBSD identity to worker registration, execution requirements,
  capacity records and hardware observations. The bounded hardware probe uses
  named FreeBSD sysctls and reports GPU probing as unqualified. Native lifecycle,
  toolchain realization and release qualification remain in progress (#67).
- Add a FreeBSD OS Flavor, native project defaults and private user paths; permit
  FreeBSD worker/matrix/release selection without substituting another OS. Native
  alignment avoids interactive Bash startup and can use FreeBSD `sha256`. Storage
  and pressure receivers accept the native OS identity, measure CPU ticks,
  conservative memory and swap counters, and retain unsupported quota evidence.

- Python packaging: explicit target-bound source projection preserves cross-platform
  requirements and original source while building only reviewed backend files;
  active imports still require source-BOM and real installed-payload evidence.


- Refresh revalidation re-reads exact retained custody without rediscovering an
  unchanged Git graph; the reported real-Git journey stays below 500 launches.

- Project agent workflows reconcile root README links to their actual direct
  parents through a reusable read-only-plan/authorized-apply helper.

- Source inventory distinguishes credential-free Python assignment expressions
  from credential literals without executing the source. Entirely excluded static
  inventories return an actionable classification error.
- Empty coding-CLI output reports bounded, redacted refusal text from stdout and
  stderr together with the selected isolation profile.

- Explicit Python wheel profiles now support importable library Components through
  offline build, generated tests, isolated import execution and independent
  acceptance from relocated packages with retained dependency and SBOM custody.
- Version-health HTML stays current after committing its render; authority graphs
  stretch to fill taller inspector panels on desktop.
- Worker GPU observations preserve unavailable NVIDIA memory as unknown on POSIX
  and Windows instead of converting it to zero or rejecting the observation.
- Documentation checks inspect tracked Markdown in Git checkouts. OpenSpec 1.14.3
  removes the vulnerable braces dependency chain and its temporary audit exception;
  strict specification validation remains required.

- Windows offline Python wheel installation preserves architecture discovery
  variables so CPython 3.11's isolated target probe matches the selected runtime.

## 1.2.0 - 2026-10-12

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.2.0/README.md)

- Instructional film: publish the 1.2 onboarding film, *Settle the Argument. Before
  CI.* (11:52), in `media/courses/sam-meets-literate-ai/`. LitAI opens with the big
  picture of agentic development, Sam dismisses it as the usual AI slop pitch, and
  seven of his beliefs are settled with terminal sessions recorded against the 1.2
  build: reviewable promises, independent acceptance, the full release gate before
  CI, `litai render html` views, adoption without a rewrite, learning as reviewed
  changes, and a locally built release wheel; remote workers and the learning loop
  are labelled walkthroughs. Local neural voices only; the integrity receipt verifies.
  The 1.1 feedback edition (13:38) remains at the `v1.1.0` tag.

- `litai video build` and `litai video verify` now measure media from its decodable
  samples instead of trusting container headers and receipt hashes. Build refuses a
  scene clip with no video or audio samples (`video.media_empty`) or whose measured
  video length differs from its narration (`video.media_duration`), and reports the
  final film's measured video duration. Verify re-measures the film and refuses empty
  streams, video that stops before its audio, receipt durations that differ from the
  media, and narrated captions that outlast the picture, even when every artifact
  digest matches. Other video failures keep `video.invalid`; the receipt schema is
  unchanged.

- Deferred to 1.3 by maintainer decision: clean three-way update merging and reviewed
  resolution application (issue #2; in 1.2 conflict review is plan-only and `litai update --apply` preserves
  conflicts), and production
  action DAG dispatch with multi-worker shared LAN-cache qualification (issue #4; 1.2
  ships the scheduler and cache foundation).

- `litai rebuild` now runs bounded candidate repair. Attaching durable checkpoints or
  the source cache rebuilt the lifecycle service without its repair port, so a retryable
  build or generated-test rejection failed the run after one candidate instead of
  requesting up to two fresh replacements. The rejected attempt's checkpoint is closed as
  failed and each replacement opens its own durable attempt, chained to the rejected one,
  because it restarts at source generation. The rebuild result's `repair` field now
  reports the replacements that ran instead of always `not-needed`.

- Toolchain observation now accepts the npm `@bazel/bazelisk` launcher that the
  installation guide recommends. Only the prebuilt binary bazelisk.js runs for the host,
  selected by the Node runtime's own architecture, is observed as the native toolchain.
  The package's other platform binaries are hashed as inert payload, and native files
  anywhere else still refuse.
- `litai project validate` and Flavor catalog loading discover the project skill catalog
  once per operation instead of once per Component and Flavor (117 times for this
  repository). This removes most of the filesystem metadata calls that made Windows
  gates slow.

- The worker template can declare Windows Defender process exclusions
  (`defender_process_exclusions`): `{python}`, the real base interpreter behind the
  template Python, or an absolute `.exe` path. `litai worker align` reports a missing
  one and `--apply` adds it, naming the resolved executable. Shells and script hosts
  are refused, and `{python}` must resolve to an existing non-Store `.exe`. The
  repository template now excludes `{python}`. That covers every process of that
  interpreter on the worker, not only gate work, so Defender no longer scans its pip,
  stdlib or site-packages reads outside the excluded workspace.

- The conformance sample runner now records a bounded, redacted `diagnostic_excerpt`
  for rejected generated candidates (compiler or Bazel output for build rejections;
  generated expected and observed values for generated-test mismatches) in retained
  evidence and in the next attempt's repair feedback. Previously only a diagnostic hash
  was kept, so neither showed the error. `litai rebuild` repair prompts still carry only
  a short sanitized failure message.

- Release qualification is local-first: `litai release check` defaults to the `tiered`
  target when the release policy declares qualification (this host, then workers, then
  CI), and `litai release qualify` runs that tiered qualification directly. The host gate and
  the worker gates run concurrently rather than host-first, so a three-platform release
  check takes one gate's wall-clock time instead of two.

- Forge issues and PRs/MRs are the documented default tracker and agent coordination
  channel (ADR 0050); other trackers or review systems are overrides. Landing now passes
  the policy target branch (`gh pr create --base`, `glab mr create --target-branch`).
  `litai prompt translate` recognizes `--external-envelope` / `LITAI_EXTERNAL_TASK_ID`
  (error `prompt_routing.external_envelope_bypass`, envelope `prompt-task@2`); the MAC
  spellings remain deprecated aliases. `litai init` no longer installs the opt-in
  `write-mac-project-contract` skill; `litai update` keeps an existing copy unless the
  parent does not ship it and it is unedited. Projects whose forge default branch is not
  `main` must declare `repository_policy.default_branch`, which landing now targets.

- Remote live gates no longer require `OPENAI_API_KEY` in the worker login
  environment. They still require `opencode`, which resolves credentials for the
  pinned model's provider from its own configuration (ADR 0017 amendment). A
  missing provider key reported by OpenCode is now
  `coding_cli.authentication_required`.

- `make release-check` now runs `public-export-check`, so an organization-internal
  reference in tracked files fails the release gate instead of surfacing only at
  export (#55).

- Retained Cargo receipts report unselected ignored cases as explicit exclusions,
  preserving strict selected-test failures and empty-suite rejection.

- Cross-host workers: when BUILD, TEST, EXECUTE and FINALIZE all run on admitted
  workers, `litai rebuild` derives locked toolchain identities, commands and
  native dependencies from the worker instead of the controller host, which then
  needs none of the project's tools. Workers serving PACKAGE or FINALIZE are no
  longer refused for tool observation, and worker dependency observation is
  several times faster.

- Add `python -m literate_ai.standard_receiver`, a reference action receiver for
  portable Standard projects configured by one private operator document. It
  runs BUILD, TEST, EXECUTE, ACCEPT, PACKAGE and FINALIZE for single-Component
  Make/Python projects and refuses any contract that names a tool, driver or
  layout other than the packaged profiles for the worker's own tools.

- `litai rebuild` with admitted action workers: install the bounded evidence
  recorder remote phases need (every such rebuild previously failed at BUILD),
  report project-level PACKAGE/FINALIZE refusals as typed CLI errors instead of
  tracebacks, and run the full worker health and capability probe once per
  action boundary instead of on every guarded read.

- FINALIZE grants: when a worker has no grant, the controller writes the exact
  request to an operator-owned path and waits a bounded time for the operator to
  grant it with `--issue-finalize-grant`, then continues in the same run.

- FINALIZE receivers check private grants in the parent as well as the child.
  Before staging, the grant must be current and scoped to the exact input,
  revision and privilege; after staging, the parent measures the child's portable
  runtime and applies the full guard on every poll. The command-controller chain
  now runs with real file grants instead of synthetic permission callbacks.

- A describe-only FINALIZE dispatch reports the exact grant request a receiver
  measured, without executing, so an operator can authorize precisely that
  runtime. The controller refuses descriptions for any other input, revision,
  privilege set or builder.

- Reconcile HTML observability scope: distinguish delivered graph/health views
  from remaining run-history, dashboard controls and later-view qualification.

- Require the versioned release line even for historical policies without a
  default branch; refuse arbitrary-branch plans and legacy-plan preparation.

- Require explicit SemVer policy for release operations, including legacy policies;
  retain historical policy inspection and migrate the framework policy to SemVer.

- Release publication and published verification independently validate
  policy-bound tag names and declared release-line requirements. Altered prepared
  records are rejected before tagging or pushing, even when substituted refs
  select the same prepared commit.

- Provide a portable FINALIZE child startup adapter with private contracts/tools,
  measured runtime grants, owned output cleanup and stage authority checks.
  Operator provisioning and full CLI qualification remain pending.

- Add private file-backed FINALIZE grant lookup with live revocation checks for
  parent supervision and child stages. Grant issuance and deployment provisioning
  remain separate requirements.

- Add a pinned private FINALIZE policy for Standard rebuild with controller-owned
  portable package/test/oracle verification. Production worker grant provisioning
  and complete CLI rebuild qualification remain pending.

- Update: recover digest-verified historical bases recorded with GitHub's SCP
  spelling (`git@github.com:owner/repository`) over the same SSH transport, while
  preserving the original repository, revision and provenance. Recorded URLs keep
  their transport, and an unusable historical locator leaves the conflict
  unresolved instead of aborting the update (#36).

- Release: classify SemVer numbered drafts with SemVer precedence and match GitHub
  prerelease publication/verification to the prepared version without relaxing gates (#38).

- Windows installation: report inaccessible declared native-tool search directories
  as actionable host-install errors instead of uncaught tracebacks. Document the
  PowerShell source-install entry point and activation-free wheel commands.

- Testing: keep the POSIX worker termination fixture alive for a bounded child
  signal-handler acknowledgement before removing its temporary directory.

- Documentation: 1.0.x prefix installs cannot self-update across the repository move,
  because the archived `NVIDIA-dev/literate-ai` is internal and 1.0.x downloads wheels
  from a URL that refuses non-public repositories. The migration guide and ADR 0049 now
  give the one-time `make install` reinstall from the public repository (#18).

- Elixir: add the `build-mix` Flavor and `mix-build-system` generation skill for
  native Mix applications and libraries. Mix projects lock checksum-pinned Hex
  dependencies, build through an authorized native Mix driver, and expose compiled
  library exports that Standard consumers bind to sealed producer identities and
  current consumer grants; transitive library graphs, packaging after source
  retirement, retained-evidence reopening and tamper/revocation refusal are qualified
  natively. CI runs all six native Elixir cells (Ubuntu, macOS and Windows; minimum
  Elixir 1.18.0 / OTP 27.0 and newer Elixir 1.20.4 / OTP 29.1.1) on every pull
  request. Mix acquisition is locked: the source BOM must pin each Hex package's
  exact version, outer and inner checksums and requirements (ranges are refused),
  `mix deps.get` runs against a framework-rendered `mix.lock`, and the native lock
  must equal those pins before anything compiles. Each extracted dependency is
  replaced by bytes from its verified archive (links, traversal and changed or
  extra files are refused). Mix builds are local-only in 1.2; worker-built Mix
  intents are refused. Mix plan finalization requires the builder/toolchain
  binding to equal the contract's locked authority and build-system driver.
  Byte-exact (CRLF-preserving) source reads apply only to Mix Components; other
  ecosystems keep universal-newline admission text. Contributed in #45.

- Artifact graphs: explicitly bind mixed build-driver compositions while retaining
  each Component's measured driver and existing single-driver identities.

- Generation: state the existing signed 64-bit bounds for numeric framework
  metadata, avoiding oversized generated test-manifest values while preserving
  specification-defined application arithmetic and strict validation.

## 1.1.0 - 2026-10-04

[README.md](https://github.com/jordanhubbard/literate-ai/blob/v1.1.0/README.md)

- Initialization: seed the starter acceptance oracle from the `hello-component`
  contract the project actually received. Projects derived with `init --from` the
  framework repository inherit its greeting-card sample (`name` plus `messages`) and
  previously got name-only expectations, so every live rebuild failed acceptance.

- Documentation: point getting started, installation, worker registration and
  adoption guidance at the onboarding film and instructional courses, and link the
  course index to repository files instead of a feature branch.

- Continue existing installations across the repository move: projects initialized
  from `NVIDIA-dev/literate-ai` plan `litai update` against public-repository builds,
  and self-update follows the declared successor. Other repository origins are still
  refused. See the
  [migration guide](docs/user/repository-migration.md).

- macOS dependency observation reuses `dyld_info` facts within a process only for
  identical inspector bytes, arguments and image identity: content and symlink chain
  for on-disk images, the boot session for shared-cache images. Retained Cargo native
  test guards no longer re-inspect ~700 unchanged system images per check (#13).

- Elixir: add `lang-elixir` with portable script-tree generation, syntax validation,
  Standard runtime/test dispatch, exact Elixir/OTP toolchain identities, and
  `init`/`flavor add` assets. Requires Elixir 1.18+ and Erlang/OTP 27+; native
  macOS smoke verification passes with Elixir 1.20.4/OTP 29. Add host prerequisite
  SBOMs, Standard sample and roundtrip selection, inert inverse inventory/skills,
  and opt-in native parser/custody/Make/Bazel qualification with a pinned three-OS
  CI matrix. Extend those cells with digest-pinned Hex staging, sequential Mix
  qualification and a gate rejecting skipped or incomplete native fixture evidence.
  Linux and Windows minimum-version checks pass on Elixir 1.18.0/OTP
  27.0; live provider generation, independent acceptance and replay pass on macOS.
  Bind native dependency observation to BEAM and the launcher interpreter. Use
  native Erlang transport on Windows to preserve multiline code and inert JSON.
  Adoption plans recognize `.ex`, `.exs` and Mix manifest markers without
  evaluating them; monorepo plans expose Mix roots as candidates.
  Add exact Elixir library import namespaces and native exports, retained-package
  import verification, and `.exs` independent library acceptance. Native tests
  cover library source retirement and consuming applications using packaged roots.
  Qualify libraries on minimum-version Linux/Windows and through live generation
  of a library and consuming application. Add installation-bound Mix discovery
  with complete shipped application byte guards and inert project discovery.
  Add typed Mix source/dependency evidence and source-to-resolved BOM verification
  using freshly rechecked acquired archives and compiled payloads. Add explicit
  opt-in native Mix/Hex graph, relocation, tamper and runtime-retirement checks.
  Add Standard Mix ports with exact plan/grant checks, sealed cache reuse and
  retained runtime code paths. Add strict Mix command profiles, locked tree-export
  projection, explicit Hex constraints and Standard runtime assembly, composing
  with Cargo targets. Native macOS and minimum-version Linux/Windows locked-profile
  fixtures pass. Preserve CRLF source identities and inspect the Windows BEAM
  DLL as an exact PE payload, with executable discovery retained for commands.
  Add typed compiled-provider inputs bound to acknowledged Mix build requests,
  retained BEAM custody and native namespace/public-interface checks. Restore
  exact provider paths through a framework compiler after Mix code-path pruning.
  Qualify compiled-provider source retirement, request binding, missing exports,
  namespace escape and retained-byte tampering on macOS and minimum-version
  Linux/Windows.
  Bind published default Elixir libraries to Standard Mix consumers, compile
  their retained package source under the consumer grant, and preserve compiled
  imports and compilation evidence with the sealed consumer artifact.
  Canonical catalog selection and portable
  package/capture integration remain open.
  Mix/Hex/Phoenix are outside this dependency-free profile.

- Native dependency custody: recheck streamed content on Linux as well as Windows
  so a same-size rewrite cannot evade capture through unchanged timestamps.

- Documentation tooling: update DOMPurify to 3.4.16. Gate the dependency audit
  through reviewed, expiring per-advisory exceptions. The only exception covers the
  unpatched braces advisory GHSA-vfj7-8cjw-p6xm in OpenSpec's glob dependencies (#24).

- CLI self-update: refresh bytecode in the caller-selected cache and optimization
  mode so a successful wheel upgrade cannot immediately execute stale code from
  an equal-size, equal-timestamp previous version. Keep import-path overrides
  excluded from the installer environment.

- Retained adoption: add explicit read-only Standard planning with bounded binary input
  custody and complete action inventories. Execution and release qualification remain
  unavailable until the retained-origin receipt path is complete (ADR 0048).

- CLI: keep pip installation and command re-execution on the same configured
  bytecode cache during self-update, preventing stale code after equal-size,
  equal-timestamp upgrades while preserving unrelated caches.

- CI: run one full Linux suite plus cross-platform native/install smoke on ordinary
  PRs, consolidate documentation jobs, cache dependency downloads, and preserve
  independent failure diagnostics. Full multi-platform release qualification remains
  required. Publication subprocess timeouts now stay within their reviewed limit
  even when floating-point deadline arithmetic rounds upward.

- CI: separate focused macOS PR smoke checks from full main/release qualification,
  bound conformance steps, and retain verbose test names and self-update failure
  diagnostics. Full release gates remain unchanged.

- Onboarding: feature the continuous narrated video in the README, with a clickable
  preview, chapters, subtitles, and a public-feedback link.

- Move the canonical repository to
  [jordanhubbard/literate-ai](https://github.com/jordanhubbard/literate-ai): release
  publication, the Homebrew formula, install documentation, and initialized project
  READMEs now reference it. Earlier issue and CI links refer to the archived
  `NVIDIA-dev/literate-ai` repository.

- CLI: identify Git/source builds and their exact revision in version output,
  without treating package metadata as published-release evidence. Explicit
  `litai update` now checks for and applies a newer stable release in an enrolled
  prefix before continuing project reconciliation; opt-outs remain effective.

- Bind TEST dispatch to the exact worker, deadline, planned predecessors and
  BUILD/result handoff before child execution, then re-admit returned evidence.
  Configured receiver and scheduling integration remain pending.

- Add a supervised TEST child with current grant/deadline checks, cancellation,
  bounded streams and descendant cleanup, sharing BUILD's process supervision.
  Configured receiver dispatch and production TEST scheduling remain pending.

- Import worker TEST results through explicit verified return transport, retaining
  evidence before registration and refusing corrupted records or changed worker
  authority. Production TEST dispatch remains pending.

- Add a worker TEST operation over verified transferred source and BUILD artifacts,
  returning bounded evidence tied to the exact handoff. Supervised command/SSH
  dispatch and production queue integration remain pending.

- Add controller admission for transferred generated-test evidence, checking exact
  suite, build and entrypoint authority before registration. Worker TEST execution
  and production dispatch remain pending.

- Remote tool discovery verifies authored command names against a worker's private
  search environment and rechecks them before reuse. Changed resolution, including
  a newly shadowing executable, is refused without running the supplied command.

- Make locked-command BUILD export and provider checks reusable from portable
  records, preserving local refusal before command execution. Remote BUILD
  execution and artifact transfer remain pending.

- Standard rebuild dispatches AUTHORIZE through the shared admitted worker pool,
  captures controller time after reserving capacity, and rechecks returned grants
  against current SDK custody and expiry without local retry or grant renewal.

- Add bounded command-worker AUTHORIZE execution using the controller-selected
  issuance time and fixed constrained policy. Changed index custody, future/expired
  grants and payload substitutions are refused; production queue wiring is pending.

- Report hardware probe error codes when no candidate can be observed, preserving
  healthy-worker admission and excluding raw exception messages from the refusal.

- Construct Standard authorization from explicit intent, index and controller time,
  preserving the existing grant policy while retaining local SDK admission and
  evidence recording. AUTHORIZE transport remains pending.

- Retain remote PLAN result evidence before registering local plan or SDK authority;
  an evidence-store failure leaves registration unchanged and frees worker capacity.

- Command workers can construct build intent from an exact indexed-source handoff
  and typed provider acceptance records, checking the canonical DAG and bounded
  predecessor custody. Standard rebuild now dispatches BUILD_INTENT through the
  shared INDEX/PLAN worker slots, retaining results before local admission and
  refusing missing provider acceptance evidence without local retry.

- Build-intent admission rechecks current inputs and registers provider bindings
  only after library validation and required evidence recording succeed. Rejected
  intents no longer leave partially registered provider state.

- Standard rebuild can finalize plans through admitted command/SSH workers, sharing
  capacity with source indexing and independently verifying returned plans before
  local registration. Native Linux and Windows PLAN receiver and SSH checks pass;
  remaining lifecycle phases and release qualification stay open.

- Construct build intent from exact portable source, command, dependency and SDK
  inputs, rejecting mismatched candidate and generation-plan bindings. Local source
  admission, live SDK checks and library-import custody remain enforced.

- Test qualification: preserve the long coordinator-path regression on native
  Windows by creating its fixture through the existing native filesystem boundary.
  Real SSH PLAN checks now confirm exact results and authorization refusals on
  Linux and Windows without executing a build.

- Add opt-in local worker provisioning through an organization-owned command, with
  credential bindings, help discovery, bounded request/response validation, durable
  duplicate-allocation protection, and registration recovery. Static worker CRUD
  and SSH tests remain independent of provisioning.

- Windows action dispatch preserves case-insensitive runtime environment names.
  Capability probes allow up to 60 seconds for native identity checks and startup,
  while retaining any shorter action deadline and the existing environment allowlist.

- Framework core: local builds no longer wait for packaging-only providers or bind
  their artifacts into compilation. Final packages still require accepted providers;
  provider failure prevents publication.

- Framework core: artifact graphs retain explicit runtime and packaging dependencies
  with locked-edge and provider-acceptance evidence, preserving compiled artifact
  identities while validating exact package closure.

- Framework core: execution evidence records exact provider artifacts; lifecycle
  admission and independent evidence reopening reject omitted or substituted inputs.

- Framework core: toolchain dependencies now bind accepted provider exports into
  consumer build intent, build actions, worker imports, process bindings, and
  resulting artifact provenance.

- Framework core: consumers of locked public interfaces can build while providers
  are still running. Artifact consumers retain acceptance barriers, and any failed
  component still prevents project acceptance and publication.

- Framework core: private action workers can configure an SSH receiver for capability
  probes and source indexing, using bounded stdin and exact worker/receiver checks.

- Framework core: action plans now bind accepted build/toolchain inputs before build
  intent and authorization, while preserving runtime and packaging phase overlap.

- Select admitted command indexing from private action-execution configuration,
  with real health checks, pinned policy custody, and refusal of stale observations
  or changed configuration. Command-worker hardware probing remains under qualification.

- Bound command-index source reads before publication and after worker execution;
  reject source growth before retaining qualification evidence.

- Allow the Standard rebuild factory to index through an admitted command-worker
  pool using verified source evidence custody and an explicit publication CAS;
  preserve that port through source-cache and checkpoint composition.

- Compose live command-worker phase admission into Standard indexing, checking
  hardware freshness, source handoff, health evidence, and unchanged runtime
  capabilities before dispatch and result acceptance. Automatic CLI routing remains
  under qualification.

- Add opt-in command-worker phase capability probes with exact worker/runtime
  binding, replay refusal, and unchanged legacy worker identities.

- Add a command-backed Standard generation indexer that publishes verified source,
  respects admitted worker slots, and retains exact qualification evidence.
  Automatic CLI routing remains under qualification.

- Let command-worker source indexing fetch missing source blobs from a privately
  configured HTTP(S) CAS, verifying exact bytes before local publication.

- Execute preplanned source-index actions in a command worker using verified CAS files and
  disposable source custody. Automatic routing and the remaining worker phases
  remain under qualification.

- Add a data-only command-worker action protocol with verified records, deadlines,
  and cancellation. Production phase routing remains under qualification.

- Enforce local shared-artifact expiry and aggregate storage quotas while preserving
  deduplicated payloads, read-only access, and verified remote fallback.

- Index local consumer source while providers build, then wait for accepted provider
  exports before creating build intent; preserve completed indexing on cancellation.

- Dispatch local Component build phases separately and recheck authorization when
  each queued host phase starts, refusing expired grants before execution.

- Repository refresh: validate existing files against their captured physical
  permissions so group-writable checkouts remain valid while later permission
  changes still fail custody checks.

- Worker operations: add private catalog list/show/add/update/remove commands with
  validated atomic writes and stale-identity protection, plus bounded SSH tests
  that report each selected worker independently. Failed capability probes retain
  successful peer results and remove stale observations for failed workers.

- Overlap local consumer source generation with provider build work while preserving
  accepted artifact imports and one shared concurrency limit.

- Make action-DAG plans wait for provider acceptance before consuming build,
  toolchain, or runtime artifacts, while keeping interface-only generation independent.

- Include the compiler-cache tool's recursive native dependencies in build evidence
  and cache identity, refusing dependency changes before and after compilation.

- Cache native C++ translation units through sccache while linking each declared
  executable normally, including Components with multiple entrypoints.

- Run configured Cargo compiler caching through an identity-bound sccache tool
  and an owned private server, retaining cache counters with build observations.

- Bind private shared-cache configuration into Standard Bazel builds, with
  temporary credential custody and disposable read-only disk-cache views.

- Preserve bounded, redacted SSH probe diagnostics with the failing worker, exit
  status, and actionable cause; retain worker identity on invalid observations.

- Start ready Component lifecycles as soon as their own dependencies finish,
  without waiting for unrelated work in a previous dependency layer.

- Add bounded HTTP shared-artifact transport with immutable publication checks,
  verified local fallback, and read-only access to writer entries. Production
  lifecycle integration remains part of the 1.2 qualification program.

- Project updates now merge non-overlapping local and upstream text edits using
  verified base content, preserve overlays across consecutive updates, and apply
  explicitly reviewed conflict resolutions with `--apply --resolutions FILE`.
  Update baselines and files roll back together on validation failure.

- Instructional narrative: add an Opus-reviewed ten-minute skeptical-adopter
  script and a new local expressive-voice audition with separate acronym
  pronunciation text. The existing public film remains unchanged pending human
  listening review and full replacement production.

- Instructional media: replace the short-course viewing path with one continuous,
  two-voice feedback-edition video play, character introductions, fresh recorded
  greenfield/TinyXML2 execution, visible captions, and an updates/lineage closing.
  Keep the discovered inherited-starter oracle defect and demo-local correction
  explicit; this does not claim a framework release or an upstream defect repair.

- Separate inheritable video-production craft from project-owned narrative:
  neutral course initialization, project-selected presenters and voices, visual
  shots, and a quality-review skill that calls for an audition before full production.
- Add rebuildable instructional courses through `litai video init`, `plan`,
  `build`, and `verify`: two-speaker narration, recordings, captions, and
  source-bound media receipts, with a packaged video-authoring skill.
- Repair two defects exposed by live course demos: starter independent acceptance
  now matches its greeting specification, and retained test receipts recognize
  CTest's newer exact all-passed summary without accepting zero or unknown counts.


- CI: run one full Linux suite plus cross-platform native/install smoke on ordinary
  PRs, consolidate documentation jobs, cache dependency downloads, and preserve
  independent failure diagnostics. Full multi-platform release qualification remains
  required. Publication subprocess timeouts now stay within their reviewed limit
  even when floating-point deadline arithmetic rounds upward.

- CI: separate focused macOS PR smoke checks from full main/release qualification,
  bound conformance steps, and retain verbose test names and self-update failure
  diagnostics. Full release gates remain unchanged.

- Onboarding: feature the continuous narrated video in the README, with a clickable
  preview, chapters, subtitles, and a public-feedback link.

- CLI: identify Git/source builds and their exact revision in version output,
  without treating package metadata as published-release evidence. Explicit
  `litai update` now checks for and applies a newer stable release in an enrolled
  prefix before continuing project reconciliation; opt-outs remain effective.

- Preserve an adopted project's repository parent selection when signed source
  promotion creates its nested native project. This keeps promotion usable from
  clean public checkouts without relying on unrelated local release tags.

- Recognize absorbed submodule primary worktrees during attached orchestration
  refresh, while refusing shared-branch changes affecting external checkouts (#503).

- Document capability-first NVIDIA library discovery, language integration, and
  admission criteria, with CUDA Python as the first planned realization. Library
  execution qualification remains tracked separately.

- Compare installed-wheel initialization origins in the same canonical repository
  form embedded by the build backend, so equivalent GitHub SSH and HTTPS URLs do
  not invalidate exact-origin qualification.

- Make public export explicit and repeatable: private downstream and organization
  infrastructure references are replaced with synthetic examples,
  `make public-export-check` scans tracked text and embedded Office content, and
  host self-update derives its GitHub Releases source from the installed wheel's
  immutable origin instead of a hard-coded owner. First-time `make bootstrap` now
  installs the pinned, isolated public SkillEvaluator before running validation.
- Let local source generation raise its finite stderr progress allowance with
  `LITERATE_AI_CODING_CLI_GENERATION_STDERR_LIMIT_BYTES`, capped at 256 MiB. The
  default remains 16 MiB, and stdout, JSON-task, generated-tree, timeout, overflow,
  and process-tree termination contracts remain unchanged (#495).

- Add the first accepted 1.2 action-throughput slice: project exact lifecycle action
  DAGs, admit fresh capability-matched worker slots, dispatch newly ready work without
  waiting for unrelated components, isolate descendant failure, and bind local or
  credential-free shared-cache policy to Bazel, sccache, and verified immutable
  package artifacts.

- Add verifier-owned native CLI application acceptance with exact argv, stdin, exit,
  stdout, stderr, and filesystem assertions over package-custodied executables. Native
  CLI Components no longer need to masquerade as portable JSON applications.

- Add the first real Debian-package slice: exact architecture, install-path, mode,
  documentation, SBOM, and explicit runtime-dependency projection; digest-bound
  `dpkg-deb` construction; and independent ar/control/data archive inspection. Local
  construction refuses non-Linux hosts while production remote package dispatch
  remains gated. Debian architecture projection also normalizes the `AMD64` spelling
  reported by Windows controllers when validating the public package path.

- Derive one canonical repository-owned `.worktrees/` root from Git common-directory
  and registration custody, expose it through `litai project worktree location`, and
  provide collision-safe atomic reservations shared with generated agent guidance.

- Add verifier-owned native gRPC IPC acceptance under accepted ADR 0029: load
  bounded `@2` descriptor closures and all four RPC cardinalities, compare complete
  reflection output, enforce one remaining lifecycle deadline, retain raw evidence,
  shut services down on success or refusal, and fail closed when the optional pinned
  gRPC runtime is unavailable. Equivalent implicit and explicit protobuf default JSON
  names normalize together while custom-name drift still refuses.

- Recognize the retained repo_man Standard command profile already shipped by the
  `build-repo-man` Flavor. Its repository-relative driver remains recorded authority
  while disposable generated wrappers build with the selected language toolchain;
  exact target, driver, path, schema, and public-catalog validation now fail closed.

- Bind implicit macOS developer-directory and SDK selections into C++ toolchain
  identity, and declare the selected SDK consistently to Bazel repository probes,
  compile actions, and independent consumer checks.

- Preserve exact refresh custody and planning identities when Windows exposes
  unsigned 64-bit filesystem node identifiers outside canonical JSON's signed
  range.

- Give the generated Bazel C++ library stager an explicit macOS 10.15
  deployment floor so C++17 filesystem APIs remain available under new SDKs.

- Restore explicit retained-harness stage selection during readmission. Reviewed
  test/package commands remain in the identity-bound plan when fresh inspection
  cannot rediscover them; apply rejects a changed or omitted selection (#488).

- Keep direct CLI help contract tests stable when developer shells force ANSI
  color, including CI-plan, parent-checkout, and tracker-inspect assertions,
  without disabling colored CLI output for users.

- Keep the packaged worktree survey skill synchronized with its authored repository-placement and evidence-preservation rules.

- Keep agent worktrees inside the owning repository under `.worktrees/`; extend
  the existing peer-work survey with evidence-preserving checkout cleanup.

- Permit directory-shaped package results to retain their complete bounded logical
  file closure above 256 entries while preserving the stricter outer-package limit
  for archives, installers, and container images (#480).

- Retry a generated JavaScript single-file bundle in a fresh bounded workspace when
  handoff validation proves that it omitted a reachable module, while preserving the
  existing fail-closed retry limit.

- Resolve GitLab release dispositions in creation order across all notes pages, so newer scope decisions supersede older records; reject invalid or repeated note identities (#471).

- Add exact target-specific Python wheel locks, offline hash-verified acquisition,
  retained runtime closure and isolated Standard lifecycle execution. Bind source,
  dependency graph, interpreter, installer, artifact and SBOM evidence before use;
  reject ambient packages and changed payloads. Packaged-runtime custody remains
  under repair for #473 before this feature is release-ready.

- Add an internal live repository-refresh transaction over reviewed publication
  custody. It journals before mutation, installs verified object packs additively,
  applies exact staged child/source/Git metadata with the root manifest last, and
  cleans staging only after validated commit or conservative rollback. Foreign
  concurrent edits are preserved with recovery staging retained. Add the reviewed
  `onboard orchestrate refresh plan|check|apply` front door over canonical requests,
  exact local/publication custody, shared bounded fetch deadlines, stale-plan checks
  and explicit acknowledgement. Results distinguish commit from exact no-op without
  claiming child acceptance or crash replay. Harden live replacement against
  concurrent pathname winners, prove complete worktree membership and unchanged
  members before/after the manifest boundary, preserve directory modes, verify
  terminal objects with bounded no-follow reads under keep ownership, and report
  Windows symlink selections as non-applicable. Opaque initialized nested Gitlinks
  now retain their independently revalidated custody, admitted hydrated LFS
  payloads retain exact node/hash proof, and required same-filesystem hardlinks
  are proven before mutation. Descriptor-held originals are revalidated before
  discard. Hydrated LFS custody now compares the descriptor's final metadata to
  that same descriptor's opening observation, avoiding Windows pathname/handle
  `ctime` differences without weakening pathname, identity, or digest checks.
  A committed journal is never rolled back; ambiguous failures after its
  publication retain the terminal staging evidence. Terminal stage deletion is now
  deferred until stage-marker and outer refresh reservations release; release or
  final-cleanup failure returns committed-with-cleanup-retained evidence without
  replay authority, while bounded custody-revalidating retries absorb Windows'
  transient delete-pending marker retirement. Windows plans and apply guards also refuse directory
  add/remove/type transitions while retaining ordinary file-only support. Hydrated
  LFS admission now requires an actual typed observation after identity proof.
  Canonical Git LFS clean/process configuration is admitted without executing
  `git-lfs`: status uses empty command-local clean/process values and disables the
  required bit so Git compares raw bytes, while exact indexed pointer size/hash
  custody remains mandatory and every other external clean/process filter still
  refuses. LFS subsection spelling is case-sensitive even though Git section and
  terminal variable names are not. Publication verification, tree capture and
  object-pack capture now share a three-attempt transient retry boundary over fresh
  disposable proof storage. Git/transport/deadline failures may retry without sleep
  under the one original total deadline; semantic publication failures never retry,
  and returned evidence remains bound to the reviewed deadline policy. Disposable
  proof-storage cleanup can no longer mask a primary publication refusal: the
  primary typed failure controls retry classification and any simultaneous sanitized
  cleanup failure remains its explicit cause. Cleanup failure after an otherwise
  successful proof still refuses that attempt as a transport failure.
  Publication proof now selects a deterministic exact branch-tip witness when the
  requested commit is directly advertised by `refs/heads/*`; that path fetches only
  the fully qualified branch into an exact private destination with depth one and no
  tags. Tags, pseudo-refs and other namespaces retain the full advertised-history
  proof, as do ancestor targets. Exact-tip tree capture remains shallow, while pack
  capture unshallows only that exact branch and still requires an empty-store
  self-contained connectivity check. If a transport rejects the depth-one fetch,
  publication discards that proof store and falls back once to the pre-existing full
  ancestry strategy within the same attempt cap and original absolute deadline;
  timeout/no-progress failures remain typed retries and semantic failures after a
  successful shallow fetch never select fallback. Witness selection is independent
  of that transport choice: both shallow and full fallback retain the first
  canonical exact branch-tip witness ahead of any earlier-sorting generally
  reachable ref.
  Add a publication-bound `root-pin-only` mode when a changed Gitlink's clean
  independent child is already at the exact reviewed target commit. This mode skips
  all local/remote full-tree and object-pack capture, stages no child bytes, installs
  no child objects, and changes only root index/lock/manifest authority. Mixed
  selections retain the existing `source-transition` path per child. Modes, physical
  custody and aggregate source-write reporting are identity-bound and revalidated
  with exact child/root Git, Gitlink URL/branch and fresh publication custody before
  terminal root commit. Committed terminal validation now repeats exact application
  input custody immediately before journal publication; rollback terminal proof
  remains based on restored transaction targets and does not demand prospective
  Gitlink/publication inputs. Root-pin-only custody now includes every observed
  initialized nested descendant selected by component-aware path ancestry, without
  accidentally including similarly prefixed sibling paths.
  Cleanup conversion is limited to the recognized reservation-cleanup error;
  unexpected base exceptions propagate after evidence retention. Results separate
  authority changes from persistent filesystem writes and distinguish retained
  stage-marker artifacts from outer refresh reservation artifacts, including
  truthful retained no-op rendering. Simultaneous body and release failures now
  propagate together in stable body-then-release exception-group order.
  Focused Makefile-driven application, CLI surface/planning, staging, publication
  ownership and reservation tests pass, as do format and lint; installed/native
  cross-platform, hosted and fresh full-suite qualification remain open.
- Add explicit retained-source qualification under an existing Standard
  Component, with exact review authorization and separate provenance/cache custody.
  Preserve source bytes, specifications, and all existing classification,
  dependency, build, and independent-acceptance gates (#463).

- Accept Git-valid underscore-prefixed branch names when recording exact-head
  peer-work lifecycle markers, while retaining unsafe-ref and option-like-name
  refusal (#465).

- Complete the read-only HTML observability fan-out with bounded performance/run
  history and exact workflow/routing catalog views. Add an offline multi-project
  dashboard shell over declared, verified generated artifacts, binding every pane's
  digest and preserving foreign output. Generalize derived-output recognition so
  the existing health surfaces can be safely replaced as well as the DAG view.

- Use the existing finite 30-minute Bazel command budget during Standard dependency
  analysis and native builds, avoiding premature 60-second failures while preserving
  ordinary lifecycle command limits and process-tree termination.

- Package accepted C++ static/shared libraries as native Conan products with exact
  include, link and runtime metadata derived from lifecycle authority. Verify one
  exact restored recipe/binary revision and every declared payload byte, then support
  fresh-cache BazelDeps consumers without producer source. Library archives no longer
  require a fictitious executable entrypoint, and native C++ wheels fail closed until
  real Python bindings and platform ABI tags are declared. Qualify real Bazel clean,
  no-op, unrelated-edit, public-header-edit, implementation-edit and restored-clean
  builds for both product kinds, requiring correct invalidation and byte-identical
  incrementally restored and clean-restored products.
  Fresh-cache native consumers also reject valid but different target architecture,
  build type, compiler version and C++ ABI profiles instead of substituting the
  available Conan binary. Verify the complete dependency reference selected by the
  consumer graph and reject a newer ambient same-coordinate recipe before Bazel
  metadata or execution can qualify it. Canonicalize COFF archive member timestamps
  during Windows product staging so clean-restored static libraries retain exact byte
  identity instead of inheriting wall-clock metadata from the MSVC archiver.

- Canonicalize recognized GitHub SSH/HTTPS origin aliases when building wheels,
  so clone transport spelling does not change the installed framework identity.
  Installed payload verification and existing exact pins remain unchanged.

- Add `cargo-lock-package` release mirrors for uniquely named workspace packages
  and lowercase quoted version keys for Cargo authorities. Atomic preparation
  preserves unrelated dependency bytes and rejects ambiguous, sourced, or drifted
  package entries before changing the release files. Refuse malformed dependency
  lists and versions Cargo cannot accept, including PEP 440-only prereleases.

- Monorepo adoption: allow an explicitly reviewed multi-root plan to apply only with
  retained baseline execution. Publish independently receipted, source-free Component
  custody after transactional lift-shift; include it in project validation and refresh
  only stale boundaries with separate execution consent while reusing current receipts.

- Rebuild every committed Component lock when `litai rebuild .` uses the Standard
  driver, instead of failing closed for a missing single Component entry point.
  Keep `litai rebuild components/NAME` unchanged, skip unlocked catalog entries,
  fail before publication if any Component fails or authority changes, and bind
  every Component lock and accepted result into the combined candidate, receipt,
  DAG and test count.

- Preserve full bounded retained-run failure diagnostics through the CLI. Prioritize
  reported disk/quota exhaustion and both stream tails, keep secrets redacted, and
  distinguish direct OS storage exhaustion from unverified child output.

- Run `generate --admit` source tests in a disposable copy so successful build
  output and bytecode do not cause source-cache tree mismatches. Preserve exact
  candidate publication and reject changed source in either tree.

- Add explicit bounded worker alert history with deduplicated incidents, escalation
  and recovery events. Missing measurements remain unknown, reporting state never
  changes admission, and storage inspection stays read-only without `--alert-state`.

- Add read-only `litai worker health` storage inspection with private role/footprint
  configuration, current worker binding, redacted failures, actionable deficit
  alerts and explicit proceed/hold/recheck results. Pressure and dispatch integration
  remain under development.

- Retain native dependency custody with bounded streaming hashes instead of
  in-memory image copies. Support images up to 512 MiB within a 2 GiB aggregate
  budget while preserving file, directory and loader-alias mutation refusal.
  Close the streaming descriptor before the final named-path comparison so
  Windows cannot defer a same-size writer's timestamp past the custody check.

- Preserve overlapping worker quota domains and independent inode limits. Add
  read-only Linux ext user/group quota queries, conservative soft-limit headroom,
  and explicit unsupported filesystem/project-quota states. Earlier unreleased
  private observations require fresh collection.

- Add explicit command-worker storage receivers with bounded stdin, minimal
  credential mappings, exact worker/policy/job request identities and request-level
  deadlines. Missing health capability or required credentials cannot admit work.

- Extend private worker-storage probing to configured SSH workers, with bounded
  stdin and worker-side deadlines. Request-bound timeout results survive Windows
  SSH exit-code translation; native Linux, macOS and Windows probes pass.

- Add bounded local worker-storage probes with private path bindings, caller-visible
  capacity, explicit unsupported measurements, deadline/output refusal and no target
  creation. Late failed observations remain recordable and cannot admit work.

- Add the worker-capacity policy and observation foundation: account for shared
  volumes and quotas, preserve allocation reserves, refuse stale or mismatched
  observations, and keep missing measurements explicit. Worker collection and
  dispatch integration remain under development in accepted ADR 0043.

- Inspect macOS dependency UUIDs, links and loader paths in one dyld_info call per
  image, preserving the complete dependency graph and mutation checks while reducing
  inspector subprocess launches.

- Bind service, frontend-readiness and IPC acceptance HTTP probes directly to the
  selected loopback service; bypass ambient proxies and global openers, preserve
  same-origin redirects and refuse redirects to another origin.

- Prevent repository-lineage fetches from launching automatic Git maintenance that
  can outlive the cache lock and race later shallow fetches.

- Run all fifteen required CI checks in one fail-fast matrix, retaining check names,
  platform coverage, pinned tools and evidence uploads while cancelling unfinished
  checks after a sibling failure.

- Move the model-routing sample to the nested development workflow and routing
  catalog, with live public lock/plan/generate proof, current harness metadata,
  complete host-recipe composition and stale-workflow rejection.

- Bootstrap pinned contributor tools before the Python gate, including Conan for
  native package acceptance in a fresh session environment.
- Reconcile all current review and issue ownership, including native npm packaging,
  and preserve explicit acceptance gates for the full 1.1 review process.

- Construct deterministic native npm `.tgz` packages for `package-npm` Components,
  binding the exact accepted product closure, authored specification, source and
  resolved CycloneDX documents, package metadata, executable modes and archive
  digest. Independent verification rejects stale plans, changed bytes and
  undeclared tar entries without installing or publishing (#411).

- Show bounded, redacted coding-provider failure details in Standard sample errors.
- Reconcile quota fallback proof for source generation and JSON tasks, including
  explicit provider pins and resolved model-scope restrictions.
- Verify multi-output skill authoring through initialized-project CLI validation,
  including refusal of output paths outside the generated source boundary.

- Retry persistent-service readiness with bounded one-second connection attempts,
  so one TCP timeout before the service begins listening cannot consume the whole
  startup deadline. Ordinary acceptance requests retain their declared timeout.

- Component Markdown preserves colon-bearing scalar list values when rendering and reparsing authored documents, including namespaced symbols, digests and URLs (#432).

- Route one canonical Component lifecycle DAG across exact workers. Assignments bind
  the plan, lock, private catalog and locked Flavor selections; command and SSH
  handlers execute scheduler-owned nodes only after verified predecessor custody.
  Result correlation, failed-predecessor blocking, cancellation, and exact-current
  recovery fail closed without changing the existing local lifecycle path.

- Preserve retained Cargo rollback when a concurrent process creates a package
  destination during publication, and report that race through the retained
  materialization boundary without relabeling unrelated lifecycle failures.

- Preserve retained Cargo input custody when older Cargo rewrites cache-tag
  timestamps. Keep exact marker bytes and physical file identity checked, and
  retain strict timestamp checks for all package source files.

- Stop and reap owned release-gate process trees on interruption as well as
  timeout, including captured-output gates. Finalize unfinished descendant
  evidence after termination while preserving completed child results.
  Preserve Unicode characters split across pipe reads in returned and retained
  output for both captured and streamed gates.
  Keep the command deadline active while draining output after the root exits.

- Include the shipped Go authoring skill in initialization and framework updates,
  so adopting the Go Flavor preserves its required inputs and passes validation.
  Real Git upgrade tests cover old projects, local conflicts and exact rollback.

- Plan explicit parent-follow updates against the prospective catalog without
  changing the child. Match apply's inherited classifications and parent selectors,
  preserve local conflicts, and reject stale parent or project authority.

- Compare finite application numbers by exact value across integer and floating
  JSON representations, including persistent-service HTTP responses, while retaining
  original invocation and result bytes.
  Reopened library evidence validates the actual recorded result; booleans, signed
  zero changes, rounding differences and non-finite values remain distinct or invalid.

- Preserve verified Windows external delay-import absence as conditional runtime
  evidence. SDK-owned missing imports, missing load-time dependencies, inconsistent
  delay metadata and unverified external image bytes still refuse. Unavailable
  API-set hosts require matching delay-only external importers.
- Expose exact native SDK snapshot and target identities through a read-only
  Python runtime binding after SDK custody verification. Generated consumers and
  independent acceptance can compare these identities without transcribing opaque
  hashes. Admit the framework-supplied Python import only through the verified SDK
  dependency path, retaining ordinary import and package-declaration checks.
  Preserve bounded diagnostics when public rebuild wraps acceptance errors.

- Compile Standard SDK consumers with verified SDK custody and current build grants.
  SDK dependency identities separate build caches; independent readers distinguish
  retained compilation evidence from native runtime execution. Missing or revoked
  grants and changed SDK bytes refuse before new artifact publication. Full live
  generated-application qualification remains open.

- Carry native SDK imports across linked Component runtime execution using exact
  artifact, plan and command scope, with live producer revocation checks and
  independently readable scope records. Declared library providers may expose
  directory exports during unpackaged execution. Direct generation SDK ownership
  remains unchanged; full generated-application qualification remains open.

- Acquire locked native SDK dependencies during acknowledged Standard rebuild
  preparation and carry verified inputs through generation and runtime assembly.
  Missing tools, incompatible targets and unavailable source-intelligence policy
  refuse before compilation. Python generation guidance permits declared SDK
  imports and reserves runtime test claims for authorized lifecycle evidence.
  Full generated consumer and linked-provider execution qualification remains open.

- Add explicit SDK import manifests to Standard's command path. The isolated Python
  driver verifies SDK files before application import, while fresh command grants
  bind the observed runtime and check current revocations around each launch.
  SDK-aware qualification verification and public generated/package execution
  remain under development.

- Retain verified native SDK files, executable modes and portable input manifests in
  Standard directory packages. Relocated packages verify their exact SDK file table
  without producer storage. SDK files are supplied by the package; native loader
  environments still require fresh host validation before execution.

- Record verified SDK products and their complete native dependency graphs in the
  Standard resolved CycloneDX BOM. Bind each SDK to its source admission and consumer,
  preserve shared/transitive repository evidence, and use relative SDK image paths
  across relocations. Generated SDK imports, tests and packaged execution remain open.

- Bind exact completed SDK inputs into Standard build requests, intents and composite
  materialization authority. Changed custody, altered input lists and foreign grants
  refuse before backend dispatch; plans without SDK inputs preserve their wire form.
  SDK imports, generated tests and packaged consumer execution remain pending.

- Bind completed native SDK source builds to exact consumer dependencies and targets,
  retain their input manifests, and materialize fresh verified SDK directories with
  relocation-time runtime observation and cleanup. Consumer input preparation grants
  no execution permission; Standard import and packaging integration remains open.

- Recheck captured generation authority using its admitted exact repository locks
  without fetching source again. Local file, lock and audit drift still refuse;
  explicit new lock/read operations continue to resolve repository selectors.

- Compose native SDK source builds with actual captured-file inspection, policy
  authorization, live revocation checks and quarantine cache admission. The retained
  native product is available to subsequent lifecycle integration; generated
  Standard consumer imports and ABI/API acceptance remain under development.

- Select native SDK build recipes from pinned Flavor builder contributions. Recipe
  validation binds public integration contracts, targets, licenses, commands and
  named tools; deterministic planning retains the selected authority before build.
  Standard consumer SDK admission remains under development.

- Resolve Component repository source selectors to exact Git source locks through
  `litai lock`, including public integration-contract bytes. Locking runs no build;
  admission reacquires the locked commit and rejects changed source identities.
  Standard generation still requires the pending SDK admission integration.

- Standard portable and library acceptance now preserve finite fractional JSON
  arguments and results through invocation, exact comparison and evidence identity.
  Integer-only acceptance identities remain unchanged; canonical contract JSON v1
  still rejects floats, and non-finite product values fail before acceptance.

- Keep neutral CUDA recipe-composition tests independent of live GPU tooling,
  while checking both CUDA sample recipes and their bound execution documents.
  Live CUDA execution still requires its measured hardware and installed stack.

- Capture compiler runtime file aliases and resolved target bytes under bounded
  custody, supporting distro Rust library symlinks. Recheck links, files and parents
  around retained tests; generated runtime directories still reject symlinks.
  The native fixture uses build-script syntax compatible with Cargo 1.75.

- Declare the native Cargo regression fixture's library target name explicitly,
  so Cargo 1.75 metadata and newer toolchains match the same reviewed target.
  Production target-name drift checks remain exact.

- Bind each retained-Cargo test's composed Linux environment to native dependency
  guards, including measured Rust library directories and package overlays.
  Six native Linux C cases verify the underlying loader precedence, inheritance
  and absolute-import behavior; complete Linux Cargo admission remains open.

- Pass each retained-Cargo test target's composed macOS environment into native
  observation, including compiler/runtime paths and package overlays. Unsupported
  loader controls fail before the test process rather than being ignored.

- Connect per-target native graph and file guards to internal retained-Cargo test
  discovery and execution. Bind observed native authority to process observations;
  complete caller loader-environment coverage and durable admission remain open.

- Observe explicit Linux `LD_LIBRARY_PATH` after inherited `RPATH` and before
  direct `RUNPATH`, preserving sanitized inspector context. Freeze the bounded
  absolute-path selection for retained native re-observation; reject unmodeled
  loader controls and context-dependent paths.

- Preserve inherited ELF `RPATH` directories in each executable's dependency
  traversal, with `$ORIGIN` tied to the declaring image. Keep `RUNPATH` direct-only
  and separate application, inspector and interpreter traversal contexts.

- Honor ELF `RUNPATH` over `RPATH`, including an empty `RUNPATH` tag. Refuse
  nonempty loader paths with empty directory entries instead of silently removing
  their dependence on the process working directory.

- Resolve ELF imports containing a slash as direct paths, including `$ORIGIN`
  expansion, without loader-cache or library-root fallback. Refuse imports needing
  an unmodeled working directory or dynamic token. Complete Linux search-path and
  execution-environment qualification remains open.

- Observe explicit macOS library/framework override and fallback paths in application
  dependency graphs while preserving inspector-tool context. Freeze path selection
  during native re-observation and reject unmodeled loader controls. Complete dyld
  policy and retained-consumer admission remain under development.

- Apply the same explicit-library-root bounds to direct Linux and Windows native
  observers as to the portable and macOS observers. Reject relative paths, parent
  traversal and more than 128 supplied roots before invoking inspectors.

- Qualify an installed 1.0.1-to-1.1 candidate upgrade on the macOS Python starter.
  After installing the candidate wheel, use `litai update --follow-ref REVISION
  --apply --adopt-added`, review and apply `project lifecycle rebind-standard`,
  refresh the Component lock and documentation review, then rebuild and verify the
  new receipt. The prior receipt correctly becomes stale. Live baseline and
  candidate rebuilds each passed three tests at candidate `a98277dd`; final release
  qualification remains required. The published 0.9.0 CLI still cannot complete the
  separate historical 0.8.4 upgrade because its origin comparison rejects equivalent
  HTTPS/SSH URLs and it lacks a Standard rebind command; no pins were hand-edited.

- Compose native dependency observation with file custody and fresh graph checks.
  Detect changed system-image records and dependency edges at execution boundaries,
  even when materialized file bytes are unchanged.

- Add materialized native-file custody tied to observed dependency hashes, physical
  paths and Mach-O loader links. Reject file, parent and link drift while keeping
  unmaterialized system-image components explicit for separate host qualification.

- Allow native dependency observation to select exact artifact files at their
  original paths. Reject unsafe or non-native selections and preserve whole-tree
  discovery for existing callers.

- Capture recursive Cargo build-script output trees before retained test execution.
  Bind generated runtime data to executable authority and reject file, directory
  or parent replacement around test processes, with shared entry and byte limits.

- Supply package-specific Cargo build-script environment values to retained test
  binaries and bind them to executable authority. Reject malformed, oversized or
  ambiguous projections and package-directory overrides.

- Resolve Windows native dependencies using an explicitly supplied runtime
  environment, with no ambient repair of missing settings. Reject ambiguous keys
  and unsafe paths while preserving existing callers that use the host environment.

- Allow portable native dependency observation to use explicit library search roots,
  including dynamically linked Rust libraries without embedded Mach-O search paths.
  Preserve rejection of ambiguous library resolution.

- Let retained-Cargo gate policies declare external input directories through
  execution environment variables. Capture their files before consumer gates and
  reject missing inputs, drift and tool overrides without changing provider
  qualification for ordinary external-source edits.

- Conan packaging verifies the exact restored binary revision and payload membership,
  file hashes, sizes and executable modes. It rejects ambiguous catalogs and native
  metadata collisions instead of accepting a matching package name alone.

- Preserve replaced lifecycle lock markers, refuse further child commands after
  ownership changes, and release owned reservations when receipt setup fails.

- Refresh staging can arm recovery before logical application and retain all
  before-state after normal exit or failure, including a partial journal write.
  Complete live application now validates terminal commit or conservative rollback
  before owned staging cleanup.
- Add explicit retained-child lifecycle planning and sequential execution for
  independent Gitlink roots. Bind commands to current pins and a native target,
  retain logs and product hashes, propagate failures, terminate handled cancelled
  process trees, and verify outputs before resuming. Hydrated Git LFS inputs are
  compared with their indexed content hashes. Multi-worker dispatch, coherent
  refresh and independent product acceptance remain separate work.
  Share filter-free LFS verification with refresh preflight, including file
  identity, mode and hash checks; retain refusal of real edits and staged work.
  Record cumulative child command time, including failed or interrupted commands,
  rather than reporting only the last command's duration.
- Add a reviewed `project retained-harness readmit` transaction for conversions whose
  original source still owns release authority, including retained projects whose
  detected commands or final inventory metadata were wrong. Require
  fresh direct and generated-wrapper qualification before atomically rebinding the
  inventory, shim authority, Component lock, receipt policy, and evidence while
  preserving conversion history. Bind remote worker selection into the reviewed plan,
  refuse unsupported remote workspace links, treat a standalone `BUILD` or
  `BUILD.bazel` file as a package file rather than a Bazel workspace, and derive
  allow-unready policies from the final admitted inventory.

- Make non-local `project test-receipt run-retained --worker-id` selections execute
  on the exact configured POSIX SSH worker. Add `--worker-config`, a bounded internal
  retained receiver, source/request/worker identity checks, sanitized remote phases,
  actual remote platform evidence, and attempt cleanup while preserving `local`.
  Bridge installed-worker version skew by staging a bounded deterministic copy of
  the coordinator's `literate_ai` package, binding and rechecking its exact archive,
  and running the configured launcher with only that archive on `PYTHONPATH` without
  updating the worker installation. Preserve canonical sanitized receiver errors at
  the controller boundary so failed remote attempts retain their actionable code, and
  report non-portable retained source projections as typed failures before transport.
  Admit identity-bound retained inventories up to 32 MiB independently of the 1 MiB
  control-result bound, and keep runtime-bridge Python controls out of retained child
  processes. Carry pinned, digest-verified Linux `uv` and Ninja binaries in the same
  runtime archive when admitted stages or their evidence scripts require them, expose
  them only to retained child gates, and bind those exact requirements into readmission
  plans. Preserve up to 32 KiB of redacted receiver diagnostics so dependency setup
  cannot hide a failing test tail. Allow mandatory cleanup up to five minutes for
  large generated trees. Full remote evidence-bundle custody and remote external
  workspace links remain open.

- Capture compiler and generated runtime-library search directories for retained
  Cargo test execution. Support dynamically linked Rust test harnesses and refuse
  runtime-file drift before accepting their observations.

- Execute reviewed retained-Cargo test inventories after the original consumer gates,
  using fresh compilation and binary custody around every per-target list/run.
  Retain failed observations and refuse binary or inventory drift. Public consumer
  admission and durable receipts remain under development.

- Add reviewed retained-Cargo test inventories bound to the importer, workspace
  plan and gate policy. Require complete target coverage and positive expected
  cases, independently of test-binary discovery, before guarded test admission.

- Add internal Cargo test-artifact matching and strict per-binary named-result
  checks. Preserve explicit all-target coverage even for `test = false` targets,
  and refuse missing, duplicated, ignored or filtered results. Consumer receipt
  finalization remains separate integration work.

- Require captured consumer inputs for internal retained-Cargo execution, including
  provisioned registry/Git sources and external Cargo configuration. Refuse metadata
  paths outside that capture and later source, configuration or environment drift.
  Support Cargo's internal Git pack hard links only when all aliases remain captured.

- Allow retained-Cargo checks and provisioning to read exact qualification archives
  from an explicitly selected HTTPS evidence store, with optional environment-based
  bearer authentication and offline refusal. Remote bytes use the same qualification
  checks as local archives; failed delivery never falls back to another source.

- Bind retained-Cargo gate policy to its importing project and reviewed commands
  and tools, separately from mutable consumer source. Reject foreign-project
  policies and repository-dependency plans at this boundary.

- Observe retained package and consumer file identity with fresh no-follow stat
  calls on Windows, preserving hard-link and replacement detection.

- Add explicit retained-Cargo `check` and `materialize` CLI operations for reviewed
  local archives and current provider authority. Read-only checks leave project
  files unchanged; provisioning preserves exact existing packages and foreign work.
  Consumer execution, admission receipts and source retirement remain separate.

- Add bounded local retained-Cargo consumer file custody, including local Cargo
  configuration and detection of additions, removals and physical replacements.

- Require observer custody for every measured tool used by retained-Cargo execution;
  an asserted tool identity alone no longer reaches the process runner.

- Add bounded retained-Cargo execution under package/input custody, with reviewed
  metadata checks around the ordered gates, measured tools and preserved failed
  process observations. Positive test acceptance and source transfer remain separate.

- Add read-only retained-Cargo importer authority composition from explicitly
  reviewed build-plan files and current provider/tool measurements, preserving
  full gate order and refusing later file or tool drift.

- Add internal retained-Cargo package provisioning with verified archive bytes, exact
  existing-package reuse, exclusive publication and rollback that preserves foreign
  changes. The returned custody guard still requires native consumer qualification;
  this does not complete importer admission or source retirement.

- Reopen retained library command authority without requesting an executable
  entrypoint. Verify every library command record and preserve executable
  entrypoint verification for executable contracts.

- Add an internal directory-publication primitive that refuses concurrent destination
  creation without replacing existing files or directories. Retained-package
  materializer composition and cross-platform qualification remain open.

- Verify retained Cargo authority in a fresh checkout before package provisioning.
  Check authored manifest/lock bytes and absent artifact destinations without writes;
  preserve existing or concurrently created files and directories.

- Distinguish retained Cargo package roots and package names from artifact destinations
  and Rust import names. Require exact reviewed package manifests when reopening
  qualified Cargo archives; filesystem composition and native consumer execution
  remain unfinished.

- Retain native Cargo build and dependency evidence for library qualification,
  and verify it after generated workspaces have been removed.

- Retain the selected generated-source index evidence during library qualification
  and validate its exact component and source bindings when reopening retained products.

- Standardize the Make Flavor profile filename as `standard-command-profile.json`
  in the shipped catalog and newly initialized projects, preserving its commands.

- Preserve native library import declarations through source-derived graph review
  and promotion. Signed reviews bind the names; graph combination rejects conflicts,
  while graphs without declarations retain their existing identities.

- Support reviewed native library import declarations in Component authoring, so
  generation and execution can agree on package, module and symbol names that differ
  from Component naming conventions. Components without these declarations keep
  their existing identities.

- Capture importable-library build evidence without requesting an executable
  entrypoint contract, allowing retained library qualification to pass build intent.

- Resolve retained providers’ native commands and independent library oracles from
  current locked authority. Preserve bounded oracle/harness custody and reject
  changed toolchains, import surfaces, cases or files before archive admission.

- Repair retained-library schema references so installed catalog validation and
  HTML authority-graph rendering can resolve the new contracts.

- Add `spec qualify --model` to bind an explicit pipeline model in both public
  planning and every clean Standard runtime. Existing authored model scopes still
  apply; omitting the flag preserves the configured CLI default.

- Compose retained-provider admission from current project, locked generation,
  parity profile, persisted promotion and measured installed Standard authority.
  Refuse changed project or installed payload bytes throughout revalidation.
  Native tool/oracle resolution and transactional consumer execution remain open.

- Derive retained-provider generation closure from current locked references and
  verified audit files. Require audited entries for every selected Flavor and
  recheck input custody before returning the closure; full admission remains open.

- Reopen current qualified provider heads and persisted promotion evidence with a
  repeatable filesystem guard. Reject invalidation, changed inputs and concurrent
  head changes without appending authority or altering evidence. Full importer
  composition and native consumer execution remain required.

- Resolve current qualification verifier authority from bounded, guarded profile
  files. Share the existing verifier and case-map derivation across execution and
  archive reopening, so current expectations need no original source tree or model
  execution. Full provider admission remains unfinished.

- Reopen current retained-library provider recipes from filesystem lock authority
  without invoking a model or creating generation output. Preserve each node's
  current model binding and refuse input drift before returning the recipe map.
  Provider promotion/lifecycle, tool/gate resolution and consumption remain open.

- Verify the retained-product and observability integration at `495ab34b`: all
  4,811 tests pass with 30 skips, with terminal evidence and output hashes checked.
  Publication and importer follow-ups require separate full qualification.

- Add read-only filesystem custody for retained-Cargo binding, plan and manifest
  inputs. Verify exact before/after bytes and required absences; refuse links and
  concurrent additions while preserving foreign files. Provider/tool/gate resolution
  and transactional consumption remain required.

- Compose retained-Cargo importer preflight with bounded archive and product
  verification. Recheck input custody and current authority before returning
  package bytes; reject changed inputs, substituted archives and missing evidence.
  The filesystem resolver and transactional consumer path remain unfinished.

- Revalidate existing qualified provider projections without creating another
  qualification event. Retained-Cargo input preflight now checks independently
  reviewed importer authority, current provider qualification, tools and exact gate
  commands. Archive verification and filesystem custody remain required.

- Add a pinned retained-Cargo workspace plan for manifest and lockfile changes,
  native graph expectations, tool identities, target/features and consumer commands.
  Reopening rejects substituted plan bytes, mismatched library destinations and
  overlapping Cargo output. Current qualification and execution remain required.

- Add a retained-library importer binding contract that pins qualification evidence,
  reviewed policy and workspace-plan references, and destinations for every native
  export. Reject missing exports, overlapping paths and ambient store URLs. This
  records intent; current-evidence admission and materialization remain required.

- Preserve requested lifecycle parallelism through remote worker dispatch, with
  bounded request validation and unchanged retained-artifact replay authority.

- Allow installed HTML qualification up to five minutes per render command so
  Windows can complete both required currentness reads, retaining timeout diagnostics.

- Avoid a discarded preliminary source collection during HTML rendering. Build
  the artifact from its first source read and retain currentness checks before
  publication and at the final write boundary. Source-stage diagnostics now cover
  each actual emission read.

- Read Git index location and object format in one fresh metadata command during
  repository inspection. Keep independent inventory rechecks and index validation
  while reducing process launches.

- Wrap long verifier diagnostics inside expanded HTML detail panels so content
  identities and diagnostic codes remain readable on narrow screens.

- Allow Standard library qualification to retain captured packages and evidence in
  an explicitly selected local immutable store. Stored bytes are verified before
  scratch cleanup; publication failure prevents admission. Successful output names
  exact archive and run/export identities. Importer trust and source retirement
  remain separate requirements.

- Retain the last installed HTML child diagnostics when wheel qualification times
  out, and add opt-in render-stage timing for source, emission, wheel/catalog
  observation and publication. The command deadline and verification checks remain
  unchanged; this improves diagnosis without claiming the Windows timeout is fixed.

- Add an offline verification-health dashboard with per-gate diagnostics and
  separate pass, fail and skipped counts. It shares the CLI verifier and explicitly
  excludes the HTML-artifact gate to avoid recursive freshness checks; full
  verification continues to check retained HTML artifacts.

- Fix reopening of qualified source-promotion evidence: compare typed lifecycle
  identities consistently so correctly pinned qualification is accepted.

- Include exact captured package bytes in retained qualification evidence output
  so producer output can be archived without separately reconstructing its contents.

- Add internal canonical archive transport for retained qualification records and
  package bytes, with pinned archive identity, bounded reads and record checks.

- Refuse retained qualification capture when provider authority, Standard binding
  or the independent oracle changes during package reads.

- Reject ambiguous qualification parity results: duplicate JSON keys, non-finite
  numbers and boolean/number substitutions no longer count as matching output.
  Matching finite decimals and large integers remain valid; whitespace and
  object-key order remain immaterial.
  Retained-product reopening now recomputes parity from bounded raw observations
  against the current profile, exact commands and complete clean-run case map.
  It also requires the original baseline inventory retained under its pinned
  snapshot identity.
  Every retained run must match the caller's current Standard driver, lifecycle
  policy and framework distribution before product bytes are returned.

- Add internal bounded retention and reopening of qualification records and exact
  library package bytes after scratch cleanup, including npm process/build and
  dependency records, both artifact tree manifests, and exact build metadata
  bytes. Reopening checks the exact artifact-tree transition, resolved SBOM
  identity and metadata references before exposing package bytes. Each run also
  binds its retained source custody and candidate to the accepted generation
  result. Producer capture also preserves the existing CAS source bundle,
  generation manifest, file bytes and final model-stage record before cleanup.
  The existing invocation, execution plan, stage request and selected route
  records are also preserved for generation-authority verification.
  Reopening binds the final stage, selected route and invocation to accepted
  provenance and source identities before exposing retained package bytes.
  It also binds source-index, build-request, intent and historical grant records
  to each realized plan, without authorizing new execution from old grants.
  Product reopening now requires current command contracts for all locked
  Components and verifies retained commands, tool and export bindings against them.
  Every clean run must also reopen packaged-library test and smoke records, with
  complete passing case results and observable execution output.
  Every retained-product run reopens that source closure without CAS access,
  checking file sizes and the declared BOM/test-suite paths before package reads.
  Complete lifecycle membership for
  every clean run, command/npm build, generated-test and execution process/output
  records, current independent library
  acceptance, source custody,
  root/package and receipt binding checks support
  the unfinished retained-library bridge. Explicit local publication is available;
  importer admission remains unfinished.

- Recheck installed Standard authority and verifier-owned acceptance before
  exposing retained products. Final regenerative qualification admission repeats
  those checks and reopens promotion evidence, refusing drift during a run.
  Producer capture also validates retained generated-suite bytes and exact case
  membership against recipes projected from current locked authority. Retained
  product reopening requires those current recipes for every Component and clean
  run, including matching source-candidate and provenance recipe identities.
  It revalidates raw source/resolved CycloneDX documents and their transition
  against current locked dependency graphs before exposing package bytes.

- Fix retained-bundle file delivery on Windows Python 3.12 when file creation
  and metadata-change times differ. Compare matching timestamp meanings across
  pathname and descriptor queries while retaining both mutation checks.

- Stop claiming that Rust names found by static inventory are proven public APIs.
  Preserve them as candidates requiring review of public reachability.

- Add durable single-use build-grant admission for trusted launcher composition.
  Replay, missing storage, and revocation or expiry during admission refuse before
  launch; this prerequisite does not enable a production containment backend.
  Production build requests can bind the exact isolation policy and runtime inputs;
  substituting them requires a new authorization.
  A Linux cgroup preflight rejects missing or unlimited provisioned budgets without
  creating a hierarchy, changing limits or launching work.

- Add an internal retained-Cargo graph check for exact local packages, dependency
  edges, features, workspace membership and preserved build/test targets. It prepares
  importer validation without enabling source retirement or qualifying artifacts.

- Add an offline lock-health HTML view with per-Component lock and resolution-audit
  reports. Verification and HTML share currentness checks, provider diagnostics and
  refusals; stale inputs and edited output invalidate retained views. Installed
  qualification retains current, not-current, error and empty fixture artifacts
  with their exact reports for browser inspection.

- Checking missing matrix-scoped Component locks and resolution audits no longer
  creates storage directories. Explicit updates still create their owned storage,
  and reads reject unsafe storage ancestors. Shared lock operations retain the same
  input and artifact revalidation for CLI and observability consumers. Verification
  retains detailed internal lock reports without changing its public gate results.

- Add a single-file version-check HTML health view over the canonical version
  report. Expandable results and diagnostics work offline without JavaScript;
  exact report and renderer bindings detect stale or edited output.

- Add bounded retained-bundle delivery from explicit files or configured HTTPS CAS
  endpoints. Offline mode refuses network delivery; exact archive validation preserves
  bytes and modes without extraction or qualification admission.

- Add a retained-library export-set contract that binds the existing artifact graph,
  selected library link plan and complete import metadata. It preserves native
  dependency closure and remains separate from qualification and Cargo consumption.

- Add compact signed-evidence map preparation and verified immutable bundle storage.
  Signed matrices must bind canonical finalized receipts that pass existing project
  and suite checks. Explicit publication retains the full bundle and atomically
  replaces the current map after fresh verification; authenticated current-receipt
  gates and optional release-policy binding recheck that evidence on use.

- Add `litai project test-receipt verify-evidence` to authenticate complete retained
  evidence against an independent project-bound plan and signer policy. It rechecks
  revocations and authority after retrieval and leaves the current receipt unchanged.

- Dependency observation now records Python import aliases from verified installed
  payloads, allowing distributions such as PyJWT to declare their `jwt` module
  without weakening source-BOM reconciliation.

- CI identity: add a bounded GitHub OIDC live verifier with exact issuer, audience,
  repository/workflow/job scope and fresh key/token checks. Token headers cannot
  discover keys. Fresh key loading verifies fixed GitHub HTTPS endpoints and rejects
  stale, malformed or redirected responses. Live evidence checks now require the
  exact envelope signature and expected run details as well as the CI token.
  Persistent receipt integration remains open.

- Retained evidence verification now authenticates store claims before retrieval and
  rechecks their deadlines and signers afterward. Detached proofs and run evidence
  share resource limits, and missing proof or unavailable bytes refuse verification.

- Signed run-graph verification now checks exact planned matrix/platform/derivation
  links and named artifacts, bounds signature work across the whole graph, and
  rechecks trusted time and revocations after storage reads.

- Evidence resolution now supports one cumulative object/byte budget across graph
  reads, retains exact verified bytes for shared objects, and refuses further reads
  after a failed batch.

- Evidence policy: add explicit pinned-key signer/issuer scope, revocations, validity
  and retention checks against independently required run context and matrix coverage.
  Correct signatures cannot admit substituted subjects, stale runs or prior invocations.
  Receipt promotion remains a separate requirement.

- Tests: verify inactivity-heartbeat resets with deterministic clocked observations
  on both output streams, keeping production deadlines and real-process cleanup tests.

- Evidence storage: add immutable filesystem, monorepo and HTTPS stores, with explicit
  routing, bounded reads, conditional remote publication and resolver-side integrity
  checks. Conflicting locators, wrong media, redirects and corrupted mirrors fail closed.

- Evidence: define closed derivation, platform, matrix and locator predicates in the
  public schema catalog, with in-toto subject binding and exact-byte DSSE verification.
  Matrix records reject missing or duplicated declared cells. Signature-authenticated
  assertions still require independent trust-policy and evidence-closure admission.

- Workers: support locked dependency wheels containing canonical empty ZIP directory
  entries, with explicit rejection of colliding paths and disguised directory payloads.

- Evidence: add bounded DSSE envelopes and local Ed25519 signing/verification over
  explicitly trusted public keys. Signature verification returns the exact payload
  bytes and cannot be upgraded through key hints or duplicate signatures.

- Storage: reject oversized or growing content-addressed files with bounded reads
  before returning evidence bytes, while retaining digest verification.

- Security: expose the isolation policy, request, observation and decision contracts
  through the public security API and current schema catalog. Local reports remain
  explicitly unauthenticated and cannot authorize execution.

- JavaScript library acceptance: retain the exact Node verifier binding alongside
  command-driver bindings, reject missing or extra launchers, and revalidate the
  selected launcher before and after independent function evaluation.

- Release engineering: recognize retained, already-merged topic worktrees from
  any checkout using exact local revisions and remote-default ancestry. Preserve
  dirty/prunable worktree blockers and reject branch or reference drift.

- Repository lineage: qualify per-entry cache serialization, independent fetches,
  concurrent snapshot reads and abrupt-owner recovery on Linux, macOS and Windows;
  reconcile the remaining #324 roadmap evidence with the landed hosted matrix.

- Orchestration: add internal, exact commit-only authority-delta preparation for
  reviewed refresh. Publication checks, transactional apply and public refresh
  commands remain separate unfinished stages.
- Orchestration: prepare read-only root/child refresh observations with exact
  manifest, index, lock and HEAD custody; reject dirty/missing children, hidden
  index flags, external filters, ongoing Git operations and changed inputs.
  Detect split indexes before Git can refresh shared-index timestamps; support
  for nonmutating inspection of this index mode remains unfinished.
- Orchestration: add an internal bounded Git publication verifier over fresh
  disposable storage. Require advertised-history reachability, not local object
  availability; detect remote-reference drift without writing child checkouts.
  Bind internal refresh proofs to root-owned URL resolution and exact requested
  pins, revalidating custody and remote observations. Protect root/child metadata
  from scratch-storage placement. Acknowledged apply and the public command remain open.
- Orchestration: add internal acknowledged Git/repository-lock write reservations
  bound to exact refresh custody, including resolved symbolic references. Acquire
  deduplicated markers in fixed order, revalidate live ownership, and remove only
  matching owned markers and new empty directories. Retain foreign or crash-left
  markers. Preserve exact target spelling before deduplication so Windows path
  equality cannot hide portable case aliases or conflicting anchor spelling.
  Integrate root/child manifest and lifecycle advisory locks without
  rewriting retained lock files or hiding foreign metadata-directory contents.
  Renew reviewed publication proofs under the complete reservation set with
  acknowledgement bound to exact local and remote evidence; reject stale handles
  and input drift. Transactional apply and rollback remain unfinished.
- Orchestration: capture bounded raw published trees in disposable storage and
  verify commit, tree and blob hashes before deriving immutable path deltas.
  Preserve executable modes, symlink payloads, Gitlinks and empty directory records
  without checkout, filters or child execution. Bind complete multi-child capture
  to live root ownership and reviewed proofs with aggregate resource limits.
  Physical-file staging and apply/rollback remain open.
- Orchestration: add internal physical before-file custody and collision preflight
  under live refresh ownership. Retain exact disk bytes rather than normalized Git
  blobs; preserve ignored data, inspect links without following them and reject
  unsafe nodes, path aliases and transaction-metadata overlaps. Bound old-object
  and physical capture across children and refuse stale plans. Observe directory
  members freshly without following links, preserving Windows file identities
  instead of relying on cached enumeration metadata. This does not yet
  apply or roll back refreshes, expose a public refresh command or qualify releases.
- Orchestration: stage exact rollback inputs, inert prospective file/link bytes and
  root/child indexes under exclusive live ownership. Validate index checksums and
  formats, preserve unrelated entries and recovery data, and refuse unsupported
  extensions. Bound staging bytes, retain crash-left or altered staging and clean
  only owned files. Live source/ref/pin application and rollback remain unfinished.
- Orchestration: export bounded, self-contained history packs for proven commits
  and validate their object connectivity in an independent empty Git store. Bind
  complete multi-child exports to reviewed proofs and physical custody, then add
  content-addressed pack/index files without replacing existing data or advancing
  refs, indexes or pins. Owned keep markers protect installation; immutable object
  cache additions may remain after failure or rollback. Public refresh stays pending.
- Orchestration: bind complete symbolic-ref chains and loose/packed backing bytes
  to refresh custody, reserving intermediate refs and the packed-ref writer too.
  Stage inert ref/manifest transitions and explicit repository-lock invalidation;
  preserve exact no-op bytes and reject conflicting shared-ref changes across
  observed worktrees. Live application, recovery and public refresh remain open.
- Orchestration: bind registered-worktree listings, directory identities and
  HEAD/registration bytes to refresh custody. Refuse prospective shared-ref updates
  affecting unobserved checkouts, active foreign operations or unavailable
  registrations; preserve unrelated idle worktrees without inspecting their source
  or repairing registrations. Changed registry state invalidates reviewed custody.
- Orchestration: bind metadata-parent identities and stage bounded, append-only
  reflog transitions under the current Git logging policy. Preserve original logs,
  disabled/missing logs and exact no-ops; deduplicate shared-log updates using one
  root committer identity and timestamp. Reserve applicable log writers and normalize
  only proved owner-created directories. Refuse parent substitution during live use
  and retain changed directories during cleanup. Live apply and rollback remain open.

- Conversion harness: apply one explicit disposable Git environment to identity
  setup and phase commands, excluding inherited Git controls while preserving
  non-Git toolchain settings and the invoking process's environment. Qualify the
  exact candidate on the complete Linux/macOS/Windows matrix; native nested
  linbuild acceptance remains a separate open obligation.

- Roadmap: reconcile shipped cache/origin, acceptance-before-publication,
  retry-key, workspace-link and inherited release-skill fixes with historical
  validation, including duplicate queue items. Record merged quality-gate evidence
  for single-writer cache composition and public deliberate cache promotion.
  Expose unfinished mitigation phases as explicit checklists; current 1.1 live
  qualification and other unresolved obligations remain open.

- Git qualification fixtures: write LF source bytes explicitly before committing,
  and exercise Windows text defaults even on non-Windows test hosts. Git's
  no-conversion byte-preservation assertions remain unchanged. Disable automatic
  post-receive maintenance in disposable publication receivers so background Git
  lock cleanup cannot race complete no-write snapshots.
- Lock qualification fixtures: inspect complete bytes outside held Windows
  byte-range locks, retain live exclusion checks and distinguish existing-marker
  handoff from typed cleanup refusal for a new marker with an open waiter handle.
  Production reservation and conservative retention behavior are unchanged.

- Parent updates: preserve import timestamps for identical source/file provenance
  and avoid rewriting an unchanged imports file. Changed provenance still receives
  a fresh timestamp, and final validation remains mandatory.

- Health-probe tests: stop and join the owned server thread before closing its
  socket, including cleanup after a failed test body; a failed thread start still
  closes the socket without waiting for a server that never ran.

- Portable qualification fixtures: preserve exact Git checkout bytes despite a host
  CRLF default, and mutate rendered HTML as explicit UTF-8 instead of the host code
  page. Runtime byte-custody and staleness checks remain unchanged.

- Orchestration tests: disable automatic Git maintenance only in fixture commands
  so setup-time background writers cannot race strict metadata-preservation checks.
  Keep the full Git metadata snapshots; do not exclude transient files from evidence.

- Orchestration CLI: compose root repository and root-owned Component locks through
  `lock`, require current locks for `plan`, and check the repository lock during
  `verify --gate locks`. Preserve independent child catalogs, expose exact pins and
  suppress implicit host side effects. Component check/diff no longer acquires a
  writing mutex. These commands do not refresh pins or qualify child releases.

- Onboarding: retain an empty declared `components/` catalog across Git clone,
  avoiding a layout-validation failure when the example lives under `samples/`.

- Orchestration lock custody: add bounded canonical root lock storage with no-write
  reads/checks, no-op preservation, fail-fast writer exclusion, no-clobber creation
  and atomic stale-lock replacement. Detect input and destination drift, preserve
  concurrent edits and report retained staging or unqualified post-write state.

- Orchestration groundwork: define a portable repository-lock contract and read-only
  candidate preparation. Bind reviewed root authority, its graph and exact declared
  child pins; keep checkout observations separate, refuse manifest/index drift and
  reobserve inputs without refreshing authority. This is not child execution or
  release evidence.

- Orchestration graphs: expose exact declared child pins and independent repository
  boundaries in every authority-graph export. Relationship nodes preserve explicit
  consumer/provider roles, including cyclic declarations, without inventing a build
  order. Graph and HTML source inspection do not read child catalogs or verify live
  checkout/publication state. Reviewed refresh remains open.

- Portable input custody: apply independent pathname/descriptor clock checks to
  monorepo input and read-only reference-index readers as well as HTML publication.
  Preserve bounded reads, exact bytes, replacement refusal and no-write lookup behavior.

- HTML publication: compare pathname and descriptor observations using shared
  identity fields while checking each clock independently for drift. This handles
  Windows Python's differing ctime meanings without dropping either change check.
  Local regression and publication tests pass; hosted confirmation remains open.

- HTML publication: verify the created file and exact bytes after closing its
  writer, accommodating close-time timestamp finalization without relaxing
  no-clobber or concurrent-change checks. Make the installed-wheel parent-update
  fixture use explicit LF checkout bytes regardless of ambient Git CRLF settings.
  Local regressions pass; hosted Windows confirmation remains required.

- Orchestration reads: keep pathname and descriptor change clocks independently
  stable while binding their common file identity, size, mode and write time. Preserve
  exact configuration bytes across platforms and continue refusing either clock's drift.

- Skill admission: automatically render and evaluate both orchestration onboarding
  views when their templates or renderer change. Use the exact selected checkout
  assets and all six non-model checks; deleted templates and evaluator refusals fail
  the gate. CI discovery includes these generated views rather than relying on the
  generic template catalog's result.

- Orchestration initialization: add an explicitly reviewed, acknowledged root-only
  transaction. Bind exact planned files and project identity, preserve child Gitlinks
  and existing root files, validate before manifest-last publication, and remove only
  unchanged owned additions on failure. Concurrent replacements are preserved and
  incomplete rollback is reported. Root lock/plan integration, reviewed refresh and full
  release qualification remain open.

- Orchestration groundwork: prepare an exact, canonical root file set from an
  explicit project ID/version and typed child pins. Installed template resources
  supply root onboarding and isolated skill/documentation catalogs; no child
  catalogs, execution driver or test receipt are fabricated. The real validator
  accepts the planned files; the root-only transaction now consumes this file set.

- Orchestration: add a typed optional modern-project binding for exact child pins
  and explicit dependencies. Plan/check reports that persistent authority separately
  from local checkout observations; root catalogs and declared outputs cannot overlap
  child paths. Existing manifests keep their identities when the field is absent.
  Root lock/plan integration and reviewed refresh remain unfinished.

- Orchestration planning: expose read-only `litai onboard orchestrate plan|check`
  with explicit dependency declarations and exact inventory/declaration identities.
  Recompute reviewed plans and refuse drift without host configuration, telemetry,
  fetches, child execution or conversion mutations. Reviewed refresh remains
  unfinished; a current plan check is not build or publication qualification.

- Orchestration groundwork: add an internal read-only inventory of exact Gitlink
  pins, configured URLs/branches and child checkout revisions. Refuse inconsistent
  index/configuration and indirect inputs without fetching or changing repositories.
  Reviewed refresh remains unfinished; ordinary adoption behavior is unchanged.

- Release qualification: add a real local-parent update to the installed-wheel
  HTML probe. Require changed inherited authority, current/stale/current verdicts,
  and regenerated provenance bound to the new graph; retain the post-update HTML
  separately. The clean `23898155` wheel passes this journey, and its retained
  post-update artifact passes desktop/mobile interaction, offline and no-script
  inspection from an otherwise empty directory. Hosted qualification remains open.

- HTML observability: `litai verify` now checks declared artifacts against current
  source and the actual installed renderer. Missing, unreadable, unpinned, stale,
  or concurrently changed evidence fails; projects without declarations skip.
  Current verdicts require matching completed bytes, not borrowed provenance.
  Verification does not publish HTML, refresh timestamps, write cache telemetry,
  self-update the host, or initialize operator configuration. Admit exactly the ten
  HTML contracts now written by the CLI and project serializer.
- Agent guidance: add a compact HTML rendering/verification wrapper to both the
  framework catalog and initialized projects; generated HTML never becomes authority.

- HTML observability groundwork: add immutable staleness reports and optional
  project-declared render requests with bounded, case-insensitively unique output
  paths. Empty declarations preserve existing project identities; the read-only
  verification gate consumes these declarations.

- Release qualification: require the installed-wheel HTML CLI to bind the canonical
  graph and actual distribution, preserve cached bytes and observation time, and
  return nonzero typed refusals. Keep graph telemetry separate from no-write render
  cache tests. Preserve verified HTML and its typed artifact record outside the
  disposable workspace before retaining the qualified wheel manifest; this probe
  does not claim post-update browser acceptance.

- Release planning: make the complete submodule-orchestration acceptance scope
  explicit for 1.1, including root lock/plan/graph integration, reviewed child re-pins,
  Git-layout preservation and clean-clone qualification. The capability remains open.

- CI skill admission: install the framework before changed-skill discovery and
  propagate discovery failures instead of silently treating them as no changes.
- CI: consolidate immutable checkout, Python, Node and uv Action updates; exercise
  the pinned uv bootstrap even when no skills change, with cross-run caching off.
  SkillEvaluator admission remains conditional on changed skills.
- Adoption: bind monorepo selection, source and retained-evidence reads to unchanged
  regular-file descriptors; reject replacement and special-file races, and bound
  source hashing against continuous growth. Multi-root apply remains gated on the
  unfinished conversion transaction and first-change qualification.

- Release planning: keep independent section checklists out of the preceding
  roadmap item's acceptance, preserve nested checks, and ignore example headings
  in fenced code or comments when finding item boundaries.
- HTML observability: add `litai render html` with exact imported-wheel/catalog
  binding, verified timestamp-preserving cache hits, non-writing cache lookups and
  atomic file publication. Preserve foreign/edited output and refuse changed inputs
  before publication. Installed-wheel CLI/cache qualification passes locally;
  hosted and post-update browser qualification remain pending.
- HTML observability: render an interactive single-file DAG with one SRI-pinned
  graph library, local catalog filters, keyboard navigation, focus/zoom/pan and
  identity-checked source previews. Unsafe or changed source files refuse before
  emission; native disclosures remain readable when the library or JavaScript is
  unavailable. Exact inline code, presentation profile and asset/source bindings
  are inspected. CLI publication/caching pass installed-wheel qualification locally;
  post-update browser qualification remains pending.
- HTML observability: add a read-only authority-graph surface and schema for its
  unchanged JSON. Preserve the existing graph identity, reject unsupported views
  and unavailable authority, and retain immutable snapshots.
- HTML observability groundwork: add immutable render request/result, provenance
  and artifact records using the accepted contracts. Bind ordered inputs and
  renderer identities, reject tampered provenance, and keep completed HTML-byte
  hashes outside the embedded provenance. These records do not publish artifacts.
- HTML observability contracts: retain a per-requirement Phase 0 review and
  repeatable mutation checks for single-file declarations, pinned assets,
  provenance and conditional result/staleness rules. Prospective surface probes
  do not register a renderer or change canonical JSON outputs (#295, #296).
- Documentation tooling: update Puppeteer to remove the audited archive/YAML
  dependency chains and fail documentation checks on high-severity audit findings.
  The integrated fix passes the full hosted platform matrix with its reviewed
  dependency lock unchanged.
  The contributor documentation tools now require
  Node 22.12 or newer; generated-application runtime requirements are unchanged.
- Rust libraries: run Cargo's native test targets before the Standard case-result
  driver, rejecting invalid integration-test imports and retaining command/case
  diagnostics. Clarify crate-name imports and binary-private helper placement in
  Cargo generation guidance (#379).
- Adoption groundwork: verify every staged monorepo Component receipt against the
  reviewed bundle and current whole-source membership. Missing or stale receipts,
  altered projections and concurrent source changes refuse. This read-only internal
  check does not enable multi-root conversion or publish a project release receipt.
- Library artifacts: local and remote `build`/`test` retain typed package/import
  metadata without fabricating a command; both operator and worker `run` refuse
  libraries. Failed publication preserves the previous export. SSH evidence carries
  the exact sealed package ZIP, checks its correspondence with transported files,
  and recovers metadata from the verified manifest. Worker locators bind package
  metadata and observed toolchains; existing executable wire bytes stay unchanged.
  Full combined release qualification remains a separate gate.
- Release engineering: retain the exact smoke-tested wheel with a portable
  revision/version/SHA-256 manifest and upload it from each wheel CI job.
  CI custody remains distinct from release publication approval.
- Lifecycle upgrades: preserve custom receipt suites, evidence requirements and
  test floors during Standard rebind; update only Standard-derived runner pins
  and reject plans that would replace project-owned receipt authority (#376).
- Maintenance: preserve LF bytes in skill-update plan test fixtures on Windows;
  normative Markdown validation remains strict.
- Repository lineage: strengthen shared-cache regression coverage with separate
  processes, concurrent immutable snapshot reads, credential-safe lock failures,
  and abrupt-owner recovery tests that also run on Windows. Native platform
  qualification of this follow-up remains pending.
- Release integration: reconcile the reviewed HTTP 204 health-check runner identity
  and make unfinished installed-wheel fanout and trusted CI/promotion explicit 1.1
  obligations. Correct the repair roadmap to reflect implemented Standard support;
  current receipts and release qualification are not implied by these updates.
- Release planning: expose previously unprojected score-improvement milestones in
  the 1.1 queue and add an optional full-integration scope check to its summary.
- Release engineering: keep unfinished GitHub checks pending and malformed check
  results unknown in peer-work surveys; completed jobs no longer hide incomplete CI.
- Release engineering: distinguish branch integration into the current checkout
  from landing on the default branch, without relaxing branch cleanup gates.
- Adoption groundwork: stage source-free monorepo Component projections and earn
  separate retained-harness receipts with scoped shared-input invalidation. This
  internal adapter does not initialize projects or enable multi-root apply yet.
- Onboarding: expose monorepo build-root candidates and validate explicit source
  ownership, shared consumers and per-root commands with `--root-plan`. Selection
  binds exact source bytes; refined apply refuses pending independent receipts.
- Adoption: add acknowledged retained-source scope refresh with exact plan identities,
  path deltas, receipt-policy rebinding, historical conversion evidence preservation,
  and serialized receipt execution/publication. Refreshed scope requires a new receipt.
- Adoption: reject symlinked native-project registry ancestors, serialize child
  registration, and coordinate integrated acceptance with conversion-stage mutation.
  Failed promotion preserves a child created by another caller.
- Onboarding: keep suggested create/adopt commands bound to the selected project,
  including paths with spaces; clarify that host readiness differs from authority.
- MCP: validate tool inputs and project paths, require explicit mutation
  acknowledgement, and correctly report failed verification gates.
- Release engineering: add retained artifact manifests and downloaded-byte
  verification; generate reproducible Codex/Claude plugin packages from canonical
  skills. Full 1.1 release and provider-session qualification remains in progress.
- Maintenance: add skill update plan/check modes and explicit template mirroring;
  pin CI Actions to immutable commits and provide paired research-trial summaries.
- Fixed regenerative qualification for importable library Components by selecting the
  verifier-owned library oracle and rejecting profile/oracle case drift before clean
  generation. Case binding preserves nested JSON types; boolean/integer drift is
  rejected through the public CLI before lifecycle execution or authority admission.

- Return a successful typed `litai rebuild` result after an importable library passes
  generation, build, tests, packaging, and independent acceptance. Library results
  expose the exact artifact export and import surface instead of trying to construct a
  nonexistent executable entrypoint command after committing the receipt (#373).
- Admit `kind: library` as a first-class importable Standard artifact with no product
  entrypoint. Python package trees, dependency-free CommonJS packages with exact export
  maps, and Cargo library packages now retain a typed capability-to-symbol surface,
  attributable generated tests, verifier-owned harness acceptance against sealed
  package custody, and exact consumer bindings that reject ambient or substituted
  dependencies (#280).
- Allow deterministic-static inverse bundles to become source-free projects through an
  explicit `spec review --component-graph FILE` gate. The signed review binds one
  complete source/evidence-closed Component boundary; acceptance revalidates it,
  renders its public capability contracts, and creates retained-source authority
  projections without pretending inert inventory or model custody supplied semantics.
  `spec accept --integrate-project` can install the source-free authority as an exact
  registered child of a retained adopted root, whose conversion gate rejects registry
  drift and Component-coordinate collisions before advancing to drafted (#367).
- Publish the Phase 0 wire contract for single-file HTML5 visual observability artifacts
  as `urn:literate-ai:schema:v1:html-observability-contracts` (eleven public contracts:
  view, source binding, external asset, renderer binding, provenance, artifact, staleness
  report, plus the rendering entrypoint's surface registration, render request, typed
  render refusal, and render result).
  Every artifact names the exact JSON surfaces and content identities
  it derives from, plus the framework distribution that rendered it, so mixed-version
  panes are detectable rather than silently inconsistent. JSON stays canonical; HTML is a
  derived, regenerable view. The single-file constraint and Subresource-Integrity pinning
  of CDN libraries are fail-closed in the schema. The embedded provenance block excludes
  the rendered file's own digest, which cannot exist while the file is being written; that
  digest lives in the enclosing artifact record and the verify gate compares
  `render_inputs_identity` instead. No renderer, CLI verb, or daemon is added, and the
  contract is intentionally not yet in `compatibility.json` `write_contracts` because
  nothing writes it. One registered surface plus one named view renders one `.html`;
  a render that cannot be pinned refuses with a typed, closed-set code instead of
  emitting a partial artifact (#295, #296).

## 1.0.1 - 2026-09-10

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v1.0.1/README.md)

- Allow `litai onboard adopt` to convert repositories containing nested Git
  submodules, relocating Gitlink-containing trees with `git mv` so initialized
  submodule worktrees and their metadata remain valid (#366).
- Reuse verified sealed build artifacts across fresh lifecycle authorizations,
  rebinding current evidence instead of colliding on repeat `build`/`test`
  invocations (#362).
- Keep the installed-project release smoke test on its resolved live model for
  `rebuild`, `build`, and `test` proofs.
- Register isolated generated Python modules before executing them so standard
  runtime features such as `@dataclass` work through the authorized host runner.
- Allow compiler version discovery up to 60 seconds so parallel macOS CI does
  not reject a healthy Xcode toolchain during sample validation.

## 1.0.0 - 2026-09-08

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v1.0.0/README.md)

- Add a portable, project-scoped lifecycle mutation lock covering `litai rebuild`
  (including `--update-receipt`) so a second concurrent mutation against the same
  project fails closed with a typed `lifecycle.project_locked` diagnostic naming the
  active holder (operation, pid, host) before either side pays for an expensive
  model stage, instead of both racing shared checkpoint/finalized-receipt
  publication and one later failing an unrelated-looking predecessor-contract error.
  Read-only commands are unaffected. Failure-safe: the advisory OS-level lock
  releases automatically if the holder crashes (#318).
## 0.11.0 - 2026-09-07

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.11.0/README.md)

- Treat generated `GET /health` HTTP 204 as ready for the durable split-service
  cross-process flow. Snapshot and page fetches still require HTTP 200. Live
  JavaScript servers commonly answer health with empty No Content.
- Bind LocalStandard cache hits to an external artifact checkpoint outside the
  candidate object so a coordinated rewrite of artifact bytes and the self-declared
  tree manifest cannot authenticate itself. Missing checkpoints rebuild in disposable
  custody; same-run and restarted hits remain observable when the sealed tree matches
  (#327).
- Make Standard npm discovery consume the selected `package-npm` Flavor toolchain
  constraint as the only version authority, matching the host SBOM `>=9,<13` range
  and binding that constraint identity into the npm toolchain. Missing or incomplete
  bounds fail closed instead of using a duplicated Python constant (#328).
- Reject a generated JavaScript single-file bundle at source handoff when local
  CommonJS specifiers omit their file extension, the `__litaiModules` map misses a
  reachable module, a wrapped module body embeds a shebang, or registry load never
  dispatches the exported CLI. Direct `node source/main.js --litai-test` is no longer
  treated as proof that the selected artifact works (#332).
- Map an independent persistent-service process that exits before readiness to
  `literate-ai/cli-error@1` with code `lifecycle.persistent-service.exited`, the
  acceptance phase, child status, contract identity, and bounded sanitized stderr
  instead of an unstructured traceback (#333).
- Prefix-installed `litai` (from `make install`) stages newer GitHub Release wheels in
  the background and, on the next invocation of that same prefix, installs the staged
  wheel and re-execs the original arguments (ADR 0037). Opt out with
  `LITAI_NO_SELF_UPDATE=1`. `litai update` remains project-file reconciliation.
## 0.10.1 - 2026-09-05

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.10.1/README.md)

- Fail closed before launching an external project lifecycle driver when
  `--from-accepted-source` is requested. Accepted-source-only continuation is a
  Standard lifecycle contract; the shared rebuild parser previously accepted the flag
  for external drivers without carrying its no-coding-CLI invariant into their request
  authority, allowing normal model generation to proceed (#331).
- Make `package-npm` an executable, selection-bound Standard lifecycle contract.
  JavaScript generation remains dependency-free unless that Flavor is selected;
  selected projects may replay an exact `package-lock.json` through the detected npm
  CLI into disposable object storage, package the installed runtime closure, and
  never authorize global installation or registry publication. Standard npm v3
  package paths, exact optional runtime nodes, satisfied required peers, and explicitly
  absent optional peers are projected without requiring nonstandard redundant fields
  (#326, #329, #330).
- Reject zero-entrypoint Standard command projection explicitly until an attributable
  importable-library test and acceptance harness exists. The former Python unittest
  and Node test-discovery commands emitted runner-native output that the Standard
  evidence contract could never accept, so they promised a lifecycle that always
  failed later instead of implementing the library artifact requested by #280.
- Treat a recorded root repo-man build as the automatic baseline, parity, and retained
  receipt authority for nested `build.*` stages. Internal nested drivers remain visible
  and manually callable through `litai.harness.mk`, but conversion no longer repeats
  them after the canonical root orchestration; unrelated dotted stages and repo-man
  inventories without a root build remain independently executable (#325).
- Keep release contribution closure valid when the selected patch line lives in a
  linked worktree: the clean attached default-branch checkout is release authority,
  not an undisposed peer contribution. Use a platform-native synthetic executable in
  the Codex authentication regression so Windows reaches the no-model-request contract
  instead of rejecting a POSIX-only test path.
- Keep the release skill's mandatory guidance self-contained in initialized projects.
  Significant mid-release features still require an ADR, explicit human acceptance,
  and durable work recording, without routing derived projects to a framework-only
  documentation path (#322).
- Delay accepted-source cache visibility until root packaging, packaged execution, and
  independent project acceptance all succeed. A project-level rejection can no longer
  leave a reusable but verifier-rejected coding-agent result that deterministic retries
  replay forever; publication evidence is now recorded only after the cache write.
- Keep an outer-planned derivation key stable when a bounded generated-candidate retry
  adds rejection feedback to the accepted attempt's coding-agent prompt. The final
  prompt remains exact provenance, while receipt membership continues to close over
  the immutable pre-generation manifest.
- Read a canonical format-only committed source-cache target as an empty, non-mutating
  miss. Git cannot preserve the writable layout's empty directories; nonempty targets
  still require their entry, key, and CAS namespaces, while absent optional
  source-intelligence namespaces remain empty and partial layouts fail closed with the
  exact rejected path.
- Require a first stable initial, major, or minor release candidate to contain the live
  remote default branch throughout plan, prepare, check, and publish. A release line
  can no longer silently omit approved pre-release trunk work, while patch releases
  remain selective (ADR 0034). Make the checked-in Homebrew formula a declared version
  mirror derived from one Ruby constant, restoring 0.11.0 synchronization after the
  concurrent stable-line publication and allowing release preparation to update it
  atomically. Bind repair checkpoints to the exact global gate-plan prefix so a newly
  inserted prerequisite cannot inherit an out-of-order prior pass, and require a clean
  from-gate-one rerun after repaired completion before accepting release evidence.
- Treat the canonical GitHub HTTPS, SCP-style SSH, and `ssh://` spellings of the same
  owner/repository as one initialization origin during `litai update`, while preserving
  exact distinctions for other hosts, repositories, credentials, ports, and local
  origins (#316).
- Make operator adoption the 0.10 front door: project-independent `doctor`,
  composed `status`, acknowledged plan-then-apply `onboard create|adopt`, explicit
  evidence-bound brownfield stages, and release-candidate-wheel create/adopt golden
  paths. Original source remains release authority until current regenerative
  qualification, and deterministic host/filesystem work stays in Python adapters
  rather than model prompts (ADR 0035).
- Distinguish inherited Component catalogs from the active persisted Component-lock
  set. Retained brownfield receipts now validate every selected lock and require their
  own current legacy-wrapper lock without demanding target-local locks for unrelated
  reusable Components inherited from the framework.
- Regenerate the terminal manager/engineering document pair as the 0.11.0 edition
  so the last minor before 1.0 binds prefix CLI self-update, JavaScript bundle
  self-check, npm Flavor version authority, LocalStandard cache identity, and
  structured persistent-service errors, with authenticated preflight and export-back
  evidence (ADR 0034).

## 0.10.0 - 2026-09-05

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.10.0/README.md)

- Regenerate the terminal manager/engineering document pair as the 0.10.0 edition
  so publication can bind authenticated preflight and export-back evidence (ADR 0034).
- Close completed CI tracker residue (#83–#86) and delete superseded closed-PR
  remotes; keep release lines and remaining open product issues on the queue.
- Make release closure executable and continuous: plans bind release-class collateral
  and a live contribution sweep; publication requires explicit Google account/resource
  preflight and export-back evidence; tracker dispositions and branch lifecycle survive
  into the next release cycle (ADR 0034).
- Add an explicit plan/apply Standard lifecycle rebind for intentional wheel upgrades.
  Application policy depends on an injected installed-distribution protocol while the
  CLI owns the concrete host adapter, preserving hexagonal dependency direction (#309).
- Require reusable ancestor defects to be searched and filed or linked in the owning
  upstream tracker before implementation, with sanitized fail-closed proposals and
  explicit external-write authorization (#308).
- Teach exact quoted Make language-tool expansion in the common portable-application
  authority and every applicable language specialization, with validator-to-skill and
  initialized-template parity checks (#310).
- Preserve project-owned Component workflow, routing, and skill inputs during
  framework-template retirement. Converted projects can now update without losing
  their local generation closure, while genuinely missing inputs still fail atomically
  and the downstream `telemetry-dashboard` reproduction succeeds (#306).
- Separate conversion source membership from post-build artifact observation. Files
  created by a legacy build remain visible as artifacts without becoming authored
  source authority, while modifications and removals of pre-existing source remain
  detectable (#305).
- Render conversion-aware starter documentation through one initialization/update
  helper so framework updates retain the lift-and-shift ADR link, preserve local edit
  conflicts, validate documentation reachability, and become idempotent (#283).
- Preserve complete stdout/stderr identities and bounded diagnostics without failing a
  successful host-heavy baseline solely because its output exceeds the retained excerpt
  limit (#311).
- Keep direct pytest profiling runs and their xdist workers from writing interpreter
  bytecode into the authored checkout. CI now preserves the same source-tree custody
  invariant as Makefile-driven tests without weakening documentation validation (#312).
- Keep the installed release-state-machine proof offline after canonical initialized
  projects gained continuous contribution closure. The fixture now omits only that
  external tracker policy while real project policies remain fail-closed (#314).
- Require published GitHub releases to be stable, carry non-empty notes, and expose a
  non-empty version-matching wheel. Release contribution sweeps now consume durable
  exact-head Git branch-lifecycle markers, so an obsolete branch remains dispositioned
  after its tracker issue closes.
- Archive completed program documents under `docs/history/roadmap/` and map remaining
  open GitHub issues into the work queue.

## 0.9.0 - 2026-09-04

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.9.0/README.md)

- Bound source-generation progress independently from small JSON model tasks: stdout
  and JSON-task stderr remain capped at 1 MiB, while source-generation stderr now uses
  the existing 16 MiB generated-tree budget. Normal Codex progress can no longer kill
  an otherwise materialized generation, and every stream remains finite (#304).
- Provision and use the managed runtime for `make release-check-reset`, so a clean
  host can discard stale release and Python checkpoints without requiring project
  dependencies in the bootstrap interpreter.
- Discover a C++ compiler only inside a selected C++ sample execution instead of
  treating it as a universal sample-runner prerequisite. Non-C++ worker portfolios no
  longer require the `lang-cpp` toolchain to be present by accident (#303).
- Install Codex from the official per-platform package assets rather than standalone
  executable archives, preserving its code-mode host and other runtime companions.
  Managed-artifact SBOMs now declare and verify their required runtime closure while
  placing the primary executable in the package's declared `PATH` directory (#302).
- Add explicit, bounded `--harness-workspace-link DESTINATION=SOURCE` projections for
  source-linked sibling directories. One cross-platform host adapter applies the same
  portable topology to conversion baseline, both parity passes, and retained receipts;
  committed evidence omits host paths while runtime requests bind their opaque locator
  identity (#299).
- Retry a POSIX manifest lock when ordinary idle cleanup removes the just-opened inode
  before acquisition. Concurrent exact-snapshot writers again produce one update and
  one stale-snapshot result without weakening symlink or inode-replacement rejection
  (#300).
- Preserve complete stdout/stderr identities and bounded head, first-error-context,
  and physical-tail diagnostics for conversion baselines. Mixed-stream failures no
  longer let a generic stderr wrapper hide an actionable stdout compiler error; the
  finite diagnostic budget is recorded, accepts `--baseline-diagnostic-chars`, and
  can default from `LITAI_CONVERT_DIAGNOSTIC_CHARS` in CI. That validated budget now
  survives the final CLI error-envelope boundary while unrelated errors retain their
  512-character cap (#298).
- Exclude unprotected repo_man `_repo` runtime state from retained authored-source
  parity while continuing to hash every initially tracked path beneath that directory.
  Timestamped `repo.log` churn can no longer reject two successful equivalent builds,
  and unrelated generated source remains fail-closed (#297).
- Prefer a runnable platform-native `build.sh` or `build.bat` at each detected
  repo_man root, preserving repository-owned dependency and schema preparation before
  the lower-level driver runs. Direct baseline, generated Make delegation, and parity
  now consume the same recorded wrapper command and evidence, with the repo driver
  retained as the fallback (#294).
- Complete conversion parent, lineage, inherited-catalog, lifecycle-binding, and
  template preflight before quarantining operator-owned source. An unavailable
  framework parent now leaves an existing repository and its Git status untouched
  instead of stranding the tree under `_legacy/` (#293).
- Run detected repo_man baselines with one explicit release configuration and keep
  their disposable direct/parity workspaces beneath the shared project root, projecting
  `CI_PROJECT_DIR` to the exact observed copy so nested Docker builders can reach it
  (#288, #290).
- Add `litai init --convert --baseline-timeout-seconds` for explicitly bounded
  host-heavy conversion. The validated bound applies identically to direct baseline
  and wrapper parity, appears in their canonical evidence and per-phase results, and
  retains 1,800 seconds as the default (#292).
- Make `os-base` the single logical SBOM authority for the universal host
  toolchain: Python/venv, Git/Git LFS, and the supported coding-agent capability
  group. Node, compilers, and build tools belong to their language, package, and
  build-system Flavor mix-ins. OS Flavors own OS-only requirements plus
  tuple-specific native-package and managed-artifact realizations. Both `make
  install` and worker bootstrap consume the same composition, which removes
  identical duplicate dependencies with a diagnostic and rejects conflicting
  declarations (#285).
- Preserve each fan-out worker's configured SSH transport and send encoded PowerShell
  directly to a Windows OpenSSH worker's native shell. Windows release qualification
  no longer imposes the POSIX-only `bash -lic` boundary that hardware probing already
  avoided (#284).
- Make the cache provider the sole owner of the durable split-service SQLite schema,
  specify its complete public column and key contract, and verify those deterministic
  mechanics in Python before independently generated peers execute. The expired-lease
  verifier now injects the contract's active `running` state rather than an undeclared
  state that strict cache constraints correctly reject (#282).
- Bind debug spec-map instrumentation into the generated candidate before file
  collection, optional source indexing, and tree identity calculation. Standard
  lifecycle custody now sees the same sidecar and Python helper bytes that the
  generator records instead of rejecting debug-enabled source as mutated (#281).
- Bind the installed-E2E success sentinel to the exact exported `HEAD` surface that
  was installed and exercised. A dirty checkout may still prove its clean committed
  predecessor, but can no longer mark uncommitted CLI bytes as tested and then skip
  the exact proof after those bytes are committed; pre-fix sentinel schema v1 is
  rejected so prior false-positive evidence cannot survive the repair (#277).
- Keep mocked SSH timeout tests out of real Windows Job Object APIs, use native `.cmd`
  launchers for PATH-level coding-CLI doubles, and resolve the user profile only through
  the centralized host-path policy (`HOME` on POSIX; `USERPROFILE` or the Profile Known
  Folder on Windows). Exact Windows validation can now exercise the intended process,
  quota, cache-safety, and 0.8.x migration contracts instead of crashing or failing in
  platform-incompatible fixtures (#273, #274, #275).
- Isolate the nested-Make evidence regression from inherited `MAKEFLAGS` and
  `MAKEOVERRIDES`, so an explicit outer `OBJ_DIR` cannot silently replace the
  fixture-owned evidence custody while the test is proving step attachment (#276).
- Resolve the exact live coding CLI/model before both derivation planning and execution
  while keeping planning non-executing, so model-scoped Standard recipes bind the same
  source-cache keys during final candidate projection (#270).
- Treat the durable split-service envelope as two Standard lifecycle roots across
  metrics, five-node derivation planning, Component-lock accounting, receipt projection,
  and source-cache lifecycle validation instead of falling back to one legacy run
  (#271).
- Include the dynamically imported durable portfolio authority in the explicitly
  reviewed lifecycle-driver and sample test-runner source closures, so any change to
  its planning, execution, verification, or receipt behavior invalidates both pins
  (#272).
- Keep dependency import/BOM admission fail-closed while routing its exact generated
  build-topology mismatch through the bounded, fresh-workspace repair paths for both
  Standard nodes and retained host samples. Replacement requests bind their complete
  predecessor-attempt chain, while retained samples carry a fixed non-secret failure
  summary, so persistent mismatches exhaust without cache or publication (#269).
- Preserve canonical user configuration when the production sample lifecycle driver
  imports its test-hosted conformance implementation; test-only MCP/config isolation
  no longer masks the project-scoped live CLI/model selection during rebuild (#268).
- Detect Gitlink entries before legacy conversion and return a typed blocked plan even
  when the nested submodule is initialized; conversion cannot yet transactionally
  remap `.gitmodules`, Gitlinks, and relative Git-directory pointers (#266).
- Prefer the current branch's configured upstream over remote HEAD when deriving a
  conversion repository policy, including absorbed submodule worktrees whose `.git`
  boundary is a pointer file (#267).
- Discover retained test authority from repository-owned tasks and aggregate scripts,
  preserve their working directories, require statically provable pytest collection,
  and reject successful zero-test baselines instead of inventing root pytest commands
  (#262).
- Define retained parity over one captured authored-source scope, excluding and
  accounting for caches, dependencies, virtual environments, and build outputs without
  repeatedly copying or hashing them (#263).
- Add a framework-owned retained-harness receipt runner that executes only the admitted
  commands in a disposable source copy, binds exact project/lock/worker/runner/command/
  result evidence, folds current retained-source bytes into project authority, and emits
  an outer-finalized candidate consumable by the existing receipt promotion boundary;
  source-mutating, skipped, failed, expected-failure, uncounted, and empty suites remain
  ineligible (#264).
- Lexically project JavaScript before dependency admission so import-shaped text in
  comments, regular expressions, strings, and templates cannot become artificial
  source-BOM dependencies, while executable static, dynamic, and CommonJS literal
  imports remain fail-closed (#265).
- Move the DMN and SCXML samples' normative portable call/result contracts out of
  descriptive `component.md` prose and into exact local public-interface authority,
  ensuring each contract reaches bounded source generation exactly once (#261).
- Admit exact locked authored-asset bytes into the same candidate CAS used by Standard
  planning and source materialization, including the production sample path; missing or
  corrupt custody now produces a stable source-generation diagnostic instead of an
  untyped runner failure, and the coding-provider envelope explicitly forbids recreating
  post-generation immutable-overlay paths (#260).
- Accept Git LFS 3.8's `{"files": null}` as an empty current-tree manifest while
  retaining fail-closed rejection of other malformed manifest shapes (#257).
- Preserve Codex's captured workspace-write bootstrap diagnosis when a zero-exit
  preflight writes no response, instead of misreporting the runner isolation failure
  as a missing task response or unavailable model (#258).
- Keep POSIX remote Python discovery inside one current-shell command group so an
  earlier fetch, revision, or workspace failure cannot resume after an internal
  semicolon and mask the cause by executing with unset path variables (#256).
- Bind provisional remote sample checkpoints to each worker's exact source identity
  and commit plus the admitted coding CLI/model selection, and invalidate the prior
  under-specified checkpoint format (#254).
- Preserve an explicit remote fan-out coding-CLI/model override through the nested
  worker boundary so authenticated Codex and Cursor Agent (`--yolo`) qualifications
  do not lose CLI-flag provenance and fail the opencode-default guard (#255).
- Bind GitHub CI-status guidance to the checkout's exact immutable commit instead of
  the literal token `HEAD`, which the GitHub CLI can interpret as no matching runs
  (#250).
- Correct the durable split-service verifier at three integration boundaries: accept
  an ordinary strict product JSON object without imposing metadata-only canonical key
  order, encode finite floating-point metrics as tagged decimals before evidence
  identity, and aggregate both nested Standard root reports (#252).
- Run the changed-skill evaluator through the managed Literate AI runtime that
  `skills-check` prepares, rather than an unmanaged bootstrap Python that may not have
  the framework installed (#253).
- Add a reusable durable split-service portfolio: independently generated frontend,
  read-only API, single-writer collector, and SQLite snapshot cache Components compose
  through public interfaces while a verifier-owned flow proves restart persistence,
  atomic publication, bounded retry, and lease recovery (#216).
- Make persistent-service acceptance own and monitor the packaged Python,
  JavaScript, or native server process directly instead of a runtime wrapper whose
  liveness could outlast a missing server child (#247).
- Let release checking for legacy policies admit the sole documentation-authority
  marker document identified by project validation, resolving the impossible
  prepare/review scope sequence without admitting unrelated files (#249).
- Exclude uv's `uv_build.json` installer record from the exact framework payload
  identity, restoring pip/uv and macOS/Linux reconstruction parity without excluding
  framework-owned distribution metadata (#248).
- Apply parent-selector, inherited-catalog, and framework-template migrations as one
  rollback-safe project update with one final validation. Untouched retired authority
  beneath declared catalog roots can now be removed, while conflicts and explicitly
  protected local parent paths remain untouched (#244).
- Replay Component-scoped Flavor selectors only against their named lock nodes, so
  planner-supported heterogeneous locks retain the same authority through generation
  preparation (#243).
- Keep public-interface edges in dependency ordering and generation context without
  injecting their provider executables into Standard build/runtime environments; only
  artifact-export edges receive that binding (#245).
- Preserve strict rejection of non-UTF-8 and workspace-root coding-CLI output, but give
  those empirically nondeterministic generation shapes the existing bounded,
  fresh-workspace retry before failing closed (#246).
- Keep Windows host-install tests native to the platform and make shared Job Object
  termination single-owner across concurrent output readers, preventing double-close
  races from surfacing as unhandled builder-thread failures (#241, #242).
- Make the browser-readiness lifecycle fixture deterministic under hosted-runner load:
  it now simulates delayed readiness directly and proves bounded-timeout cleanup
  without relying on child-process scheduling latency (#237).
- Isolate the host installer's private Python closure from ambient `PYTHON*` startup
  policy. In particular, repository-scoped `PYTHONPYCACHEPREFIX` no longer makes
  `make install` record bytecode outside the installed runtime.
- Scope accepted-source reuse to effective per-target authority while retaining the
  complete reviewed project identity in coding-transaction provenance. Receipt-policy,
  narrative-document, and unrelated sibling-catalog changes no longer force another
  model invocation; Component/lock/plan/Flavor/skill/context/prompt/tool/model and
  repository-lineage drift still fail closed.

- Prefer the verified native worker-bootstrap launcher over legacy or ambient
  `litai` commands for both SSH execution and acknowledgement. An executable stale
  user launcher can no longer intercept an exact bootstrapped worker lifecycle.
- Preserve accepted-source-only build authority in durable artifact exports so a
  freshly accepted local or remote multi-entrypoint build remains runnable; `run`
  still re-derives the current provider binding and rejects genuine authority drift.
- Add exact operator-authored known-failure annotations to the existing repair
  checkpoint ledger, with strict Python and external-runner accounting, explicit
  inspect/revalidate/clear operations, fail-closed invalidation, and release runs that
  always execute the complete suite (#230).
- Keep the shipped v2 compatibility matrix self-consistent with its exact
  framework-writer allowlist, align packaged-service argv test doubles with the
  current three-argument port contract, refresh the frozen component-schema guard
  after the intentional deployment-unit addition, and re-pin the reviewed lifecycle
  driver after the latest multi-entrypoint changes (#231, #232, #233). Keep simulated
  POSIX user-path policy portable on Windows and make installer/uninstaller path
  fixtures compare semantic paths rather than host-specific serialization (#235).
- Preserve packaging-only provider provenance in a separately typed intent, build
  manifest, artifact-graph, and package-closure channel: package inputs no longer
  require a process binding, but they can no longer disappear from package and
  acceptance authority either (#110).
- Use Cursor Agent's documented `--yolo` unattended flag. Live qualification still
  fails closed when the Cursor Agent CLI has no authenticated session, even when the
  desktop application is signed in.
- Require Git LFS alongside Git on every supported worker OS and add a reusable
  shallow exact-revision checkout skill that hydrates recursive submodules and LFS
  content before build or test work.
- Make host reinstall and removal truthful under real pre-release upgrades: force pip
  to replace same-version console scripts, and remove only manifest-named launcher and
  runtime paths while preserving sibling tools, caches, configuration, and state.
- Route worker capability probes through the shared transport policy, including each
  worker's configured SSH-compatible executable and native Windows command boundary.
- Preserve the entrypoint-aware packaged-service call contract in its focused test
  doubles so service assertions cannot be bypassed by an obsolete mock signature.
- Canonically order multiple source-admission verifier results and reject duplicate
  verifier commands before execution.
- Encode finite lifecycle timing telemetry as tagged canonical decimals in remote
  evidence, and fail closed on non-finite values instead of rejecting an otherwise
  successful worker lifecycle during evidence construction. Canonically order
  directory-artifact members by their portable logical paths so multi-entrypoint
  evidence verifies identically on the worker and coordinator.
- Drive `make install` from strict OS/architecture/accelerator CycloneDX prerequisite
  SBOMs with native package provenance, version probes, interactive or explicit
  noninteractive consent, declarative APT/Homebrew/WinGet installation, host-native
  default prefixes, and actionable unsupported-tuple porting guidance.
- Centralize Linux, macOS, and Windows operator paths behind an injectable `HostPaths`
  policy, move durable private worker/test/MCP assets into per-user configuration,
  separate mutable observations/events into state, and provide a dry-run-first,
  conflict-preserving `litai config migrate` path from 0.8.x.
- Make the skill directory hierarchy executable through one `AgentSkillCatalog` used
  by validation, initialization, authority graphs, authoring, and changed-skill
  evaluation; nested sentinels now own disjoint resources and inherit explicit parent
  context instead of being copied recursively.
- Add reviewed sample-runner re-pinning; typed work-record, operator-MCP,
  channel-admission, NVIDIA compatibility, and document-verification CLI/MCP
  connectors; and MCP resource list/read for inherited skills, project documentation,
  owned resources, and packaged static assets.

## 0.8.3 - 2026-09-01

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.8.3/README.md)

- **Validate the live-qualification model before trusting it, and surface the
  real coding-CLI error.** A wrong or mis-qualified model id in
  `literate.test.json` (or `--model` / `LITAI_LIVE_MODEL`) was accepted
  unvalidated and only failed deep inside a generation run, masked as a generic
  "Unexpected server error". Two fixes: the opencode invocation now runs with
  `--print-logs --log-level ERROR`, so the real cause (e.g.
  `ProviderModelNotFoundError`) reaches the captured output; and a new preflight
  runs one minimal bounded task through the selected coding CLI + model before any
  generation, failing closed with `coding_cli.model_unavailable` (naming the model
  and the underlying cause) in seconds instead of minutes into a run. A new `litai
  worker verify-model` command lets an operator validate a `literate.test.json`
  before trusting it; the `configure-test-workers` skill directs operators to run
  it. Skippable via `LITAI_SKIP_MODEL_PREFLIGHT` for a deliberate dry run.

## 0.8.2 - 2026-09-01

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.8.2/README.md)

- **Fix the checkpointed unittest runner crash for Standard-bound projects
  (#215).** `lifecycle_driver_implementation_identity` iterated a nonexistent
  `implementation_paths` list for a `StandardProjectLifecycleDriver`, raising an
  `AttributeError` before test discovery in any Standard-bound derived project.
  A Standard driver's implementation identity is now its framework distribution
  identity.
- **Fix persistent-service acceptance so it can pass (#214).** The
  persistent-service oracle launched the artifact in one-shot `--litai-smoke`
  mode, so it ran a single case and exited before readiness
  (`persistent-service exited before acceptance completed`). Add a
  `--litai-serve` launch mode: the acceptance now launches the artifact as a
  listening server, and the Node/native runtime drivers stream inherited stdio
  so a served process stays attached and pollable. The service generation skills
  mandate that a persistent-service artifact honor `--litai-serve` (bind
  host/port, serve, expose `GET /health`, stay alive). Fails closed if a service
  does not bind/serve.

## 0.8.1 - 2026-09-01

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.8.1/README.md)

- **Windows support restored (0.8.0 known issue fixed).** The 0.8.0 "manifest
  lock failed" failure on Windows was not the lock: `_replace` called
  `os.fsync` on a directory handle, which Windows rejects (`FlushFileBuffers`
  is invalid on a directory), and it surfaced through the lock's error handler.
  Guard the directory fsync to POSIX; converge the manifest lock acquire on the
  proven cache-lock primitive (write the placeholder byte before locking, no
  fsync/`O_CLOEXEC` before `LockFile`); and retry the Windows delete-pending
  `EACCES` on concurrent lock-file open. `litai init` and repository updates now
  work on Windows (full Windows CI green).
- Fix `litai project validate` DOC-IDENTITY advisory paths to use forward
  slashes on Windows.
- Make the release wheel-asset upload idempotent (`gh release upload --clobber`)
  so a retried or resumed publish does not report a false
  `release.wheel_upload_failed` after the wheel is already attached.

## 0.8.0 - 2026-08-31

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.8.0/README.md)

- **Known issue (Windows):** the manifest/append write-lock introduced during
  0.8.0-RC preparation does not yet work on Windows (`msvcrt.locking` /
  file-identity on empty lock files); `litai init` and repository updates can
  fail with `manifest lock failed` on Windows. 0.8.0 is verified on Linux and
  macOS; the Windows fix lands in 0.8.1 (WINDOWS-LOCK-001).
- Run a persistent-service Component's acceptance oracle instead of silently
  taking the exempt path: the package plan now carries the Component's real
  declared entrypoint kind, so a service's readiness/auth acceptance actually
  runs rather than passing without evaluation (#213).
- Add `litai flavor add --no-default` so a polyglot project can install a second
  language Flavor's files for per-Component `flavor_slots` selection without
  making it a project-wide default (#208).
- Preserve declared-but-empty project roots (`samples/`, `mcps/`,
  `verification/`) across `git clone` with a `.gitkeep` sentinel so a converted
  project validates in a fresh checkout (#207).
- Keep the global `--debug` flag from injecting unplanned generation authority:
  the debug spec-map skill is framework instrumentation and no longer aborts
  generation with `generation_context.authority_unselected` (#212).
- Publish a pip wheel as a GitHub Release asset on every release so downstream
  users can `pip install` the distribution instead of building from source
  (RELEASE-018).
- Prefer a clean upgrade path between consecutive minor releases while allowing the
  human release owner to defer that proof explicitly, without claiming compatibility,
  and retain a migration or compatibility-patch follow-up (RELEASE-017).
- Lead a project's own documentation with its identity — what it is, how to
  install and use it — before framework mechanics; `litai project validate`
  flags docs still carrying the template placeholder (DOC-IDENTITY-001).
- Make generated frontends browser-instrumentable and add an operator-side desktop/mobile
  verification skill that checks rendered structure, runtime failures, responsive
  overflow, invalid numeric output, request behavior, and specified interactions.
- Apply persisted `component_flavor_selectors` consistently across lock, plan,
  generate, rebuild, worker dispatch, build/test, and verify so mixed-language
  projects no longer need to repeat per-Component selectors on every command.
- Keep isolated OpenCode generation provider-neutral while forwarding only the
  credentials selected for the operator's configured provider.
- Admit Zig and zig-cc through Standard host toolchain discovery so missing Zig
  fails closed with an install URL instead of an unknown-toolchain reject.
- Accept lockfile-pinned npm as isolated Flavor axis `js-npm` (requires
  JavaScript; detect-before-install from `package-lock.json`). React dashboard
  locks under `ui-react` and fails closed without JavaScript.
- Wire fail-closed pytest-testmon so unchanged tests skip only with a trusted
  impact map; missing, stale, or durations-based maps run the full suite.
  `make python-check` and release gates stay full-suite.
- Scan coverage gaps on workers and fail closed on path-keyed `None` handlers
  and product `NotImplementedError`; TODO/FIXME and pass-bodied abstracts stay
  advisory.
- Replace name-only gate skip and test-file fingerprints with pin-hash dispatch
  keyed off existing authority-graph identities and the project receipt.
- `litai catalog copy` clones git URLs at an optional revision, records
  `git:<url>@<commit>` provenance, and refuses embedded credentials.
- `litai package build` / `verify` take `--worker`, reject OS/provider
  mismatches, dispatch remote BUILD without artifact export, and independently
  verify apt/brew/winget/chocolatey metadata ZIPs.
- Command-line `--coding-cli` / `--model` overrides the ignored live-test pin for
  one invocation without rewriting `literate.test.json`; POSIX `--target local`
  still fails closed until worker login environments provide `OPENAI_API_KEY`.
- Prefer the pinned `OBJ_DIR` python-pptx toolchain when regenerating the overview
  document pair so a vanilla worker needs no Codex presentations plugin; plugin
  discovery stays fallback until three-OS visual parity closes.
- Bind a lint-plus-render-snapshot acceptance oracle for hand-authored library
  Components so render drift fails closed instead of depending on visual
  inspection (`component_acceptance.render_drift`).
- Pin `publication-import` to JavaScript on the default sample gate so the
  portfolio's live coverage is not Python-only, with re-pinned harness
  identities from a passing `cursor-agent` / `gpt-5.6-sol-high` run.
- Bind generation-plan cache lookup to the portable coding-CLI tool identity so
  copied filesystem-v2 accepted-source membership is found on continuation
  instead of missing as `source_cache.runtime_absent` (`execution_plan_identity`).
- Canonicalize generated source-SBOM composition authority during coding-CLI
  reconciliation, preventing a model-authored non-Bazel composition from surviving
  until the build phase while retaining the exact deferred-Bzlmod form.
- Name the Cluster Health Service sample-host JSON probe (seeded pagination,
  `next_cursor` of the last first-page `cluster_id`, typed 404) so live
  generation cannot treat HTTP-only behavior as the verifier surface, and
  re-pin its harness identities.
- Bind locked authored assets when `StandardProjectApplicationService.plan`
  omits the `assets` argument, so samples such as `loan-risk-gate` no longer
  fail closed on `component_preparation.generation_key_mismatch` for `assets`.
- Default `litai init` parent is the highest published `vX.Y.Z` tag at or below the
  installed CLI version, never floating `HEAD`. Invalid parent project JSON now names
  the contract error instead of a generic authority failure.
- Keep the root onboarding `SKILL.md` a routing index that wraps `litai` and nested
  agent skills instead of restating CLI protocol (SkillEvaluator quality cap).
  `litai --help` stays cp1252-encodable. Wheel-smoke `init --from` uses a local
  remotes-stripped parent so CI does not fetch GitHub over HTTPS.
- Close the critical RelEng gaps around a cut: nested `release-project`
  skills wrap backport, evidence, default-branch advance, hosted CI
  status, published-identity verify, and descendant notify.
  `litai release verify-published` proves the remote tag, release line,
  and optional GitHub release match one prepared identity without
  retagging. Tracker inspect names `ci_status`, `land_create`, and
  `land_merge` argv. Landing on the trunk is a nested `dev/land` skill.
  `litai project peer-work` surveys green open PRs and issues at cycle start
  and leftover worktrees or unmerged branches at cycle end.
- Position Literate AI as a release-engineering SDLC harness: `litai init` and
  `litai init --convert` plus the evidence-gated `dev` workflow and versioned
  `release` are the operator front door. Spec-to-binary generation remains
  authority and arrives in waves.
- Group `litai help` into SDLC catalog bands without merging or deleting verbs.
  The configuration-and-cli inventory matches the installed parser, including
  `design`, and no longer documents `worker capability`.
- Global `--debug` / `--debug=FILE` traces harness SDLC stages, redacted child
  argv, and spec↔source maps on stderr or a truncated NDJSON file. It is not a
  `--verbose` superset (verbose still dumps child stdout/stderr) and never
  contaminates the stdout command envelope. Inherit via `LITAI_DEBUG`.
- `debug-spec-map` is an identity-bearing generation skill when `--debug` is on
  (no generation-key schema bump). A framework scanner writes
  `source/.literate/spec-map.json`; a Python helper prints maps on stderr.
- Re-pin `python-service-example` and `react-dashboard-example` harness
  identities after nested app-stack skill URIs, and close Flavor skill parents
  against the admitted catalog when composing sample recipes.
- Isolate operator MCP catalog during tests, bind stdio MCP child processes
  to process-tree ownership, and add runtime-oracle probes for
  `python-service-example` and `react-dashboard-example` so `make python-check`
  does not spawn `~/.config/literate-ai` servers or reject the new harness catalog.
- Wheel-smoke subprocesses drop `PYTHONPATH` / `PYTHONHOME` / `VIRTUAL_ENV` so
  `make wheel-check` does not fail `standard_binding.distribution_ambiguous`
  when the developer session has an editable checkout on `PYTHONPATH`.
- Omit the PLUGIN-001 `litai-mcp` console launcher from the installed-wheel
  payload identity the same way `litai` already is, and admit five-level nested
  RelEng `SKILL.md` files in wheel package-data, so `make wheel-check` does not
  fail `standard_binding.distribution_payload_invalid`.
- Installed-wheel smoke looks for FLAVOR-005 axis-qualified directories
  (`flavors/lang-python`, `flavors/os-macos`) after an explicit `python`/`macos`
  alias init.
- Convert a synthetic Python+Make tree, `project validate` it, and parse a
  spec derived from observed behavior without implementation paths (INIT-003).
- `litai release verify-published` is a read-only remote identity check for a
  prepared cut (RELEASE-015). Nested RelEng skills wrap the existing CLI.

- Associate the 0.8.0 line with an institutional Jira issue. Mutagenic fan-out maps
  an organization MCP service's `jira_update_issue` onto a comment-add, and omitted optional
  catalog fields such as `mcp_roots` no longer fail cache-root binding.
- `litai` is the operator-catalog MCP client (ADR 0025): after a mutagenic
  journal write it fan-outs through `$HOME/.config/literate-ai/mcps.json` when
  `institutional_channels` names the destination. Global `--discover-mcps` is
  off by default and never writes tokens. The official Python module is `mcp`
  (optional extra `literate-ai[mcp]`); the CLI uses bounded stdio JSON-RPC so
  the wheel stays small. Session skills wrap `litai` and do not re-post.
  Embedded application MCP generation names official liberal-license SDKs only
  for selected language Flavors (C++ uses MIT `hkr04/cpp-mcp` or Apache-2.0
  `gopher-mcp`; no GPL).
- Documentation-authority review no longer hashes `docs/roadmap/**`, so queue checkbox
  churn is not marker drift. Graph validation still admits those files. Record the
  marker with `litai project documentation-review --record` /
  `make documentation-review-record` instead of transcribing a digest.
- `litai init` with a document-service Flavor now installs the sample-host workflow and
  routing files document-pair locking requires.
- Cache directory binding treats omitted optional catalog roots such as `mcp_roots` as
  absent instead of invalid, matching manifests that do not declare an MCP catalog.
- `litai init --type` persists optional project shape (default `application`) without
  making `--flavor` or `--type` required. Smart Flavor defaults remain Python, GNU Make,
  pip, and the host OS.
- Initialization continues to report `tool_bootstrap.state: disabled` when no
  source-intelligence provider is configured.
- The manager-overview authoring toolchain is pinned under `tools/doc-toolchain/` and
  bootstraps into ignored `OBJ_DIR` via `make doc-toolchain-bootstrap`.
  `regenerate_python.sh` detects those imports and does not pip-install on its own.
- The root README lifecycle diagram names OpenCode and local/SSH/command workers. The
  CLI reference lists every public verb exactly once and no longer documents the
  won't-fix `worker capability` command.
- Rename remaining Flavor catalog directories to axis-qualified names
  (`lang-cpp`, `os-linux`, `build-make`, `toolchain-swift-apple`, …). Bare
  selectors such as `+cpp` still select the same Flavor as `+lang-cpp`. Dotted
  selectors such as `+package.pip` fail closed; `+pip` remains valid.
- WebMCP is an in-page MCP delta of the MCP parent skill, not a second protocol
  and not operator `~/.config/literate-ai`. A reusable JavaScript front-end parent
  hosts React and WebMCP deltas; `ui-react` occupies `implementation.ui-framework`
  and requires `lang-javascript`. A back-end parent indexes Python and Rust
  service chapters off selected Flavors and records a named skip when
  `lang-elixir` is absent. Peer samples `backend-base`, `frontend-base`, and
  `webmcp-page` share SAMPLE-MATRIX-002 defaults; live sample generation still
  needs model-egress acknowledgement.
- `cli-application` is an explicit Component subclass, not the implicit base.
  Omitted `kind` infers from entrypoints so existing authoring identities stay
  stable. Accepted kinds are `component`, `cli-application`, `library`,
  `persistent-service`, `packaged-module`, `ui`, and `schema-only`. Declined:
  `wrapped-source`, `batch`, and `event`. Default init Flavors are unchanged.
- Generation recipes close exact transitive specification-to-source skill
  dependencies from the admitted catalog, unify duplicates, and fail closed on
  cycles, identity mismatch, and stage incompatibility before a prompt is
  assembled. Changing a closed skill changes recipe identity.
- `litai prompt translate` wraps prompt-master as a deterministic, no-model
  command. MAC task envelopes fail closed so Literate AI does not apply a second
  translation layer.
- Inherited-session generation fails closed with
  `inherited_session.current_session_unavailable` when no Cursor stop-hook is
  present. Live inject into an already-running conversation remains a vendor gap.
- Specification-to-source skills may declare optional `output_trees` under
  `source/` for multi-language generation from one shared schema. Omitted keeps
  existing skill identities.
- Claude and Codex can load Literate AI as a plugin: `.claude-plugin/plugin.json`
  plus `make plugin-bundle` copies root `SKILL.md` and `skills/agent/` into
  `$(OBJ_DIR)/plugins/literate-ai` without checking in a second skill tree.
  `litai-mcp` is a stdio JSON-RPC adapter over in-process `litai` (`verify`,
  `lock`, `plan`, `rebuild`, `project validate`, `catalog copy`).
- Homebrew can install literate-ai itself from `packaging/homebrew/literate-ai.rb`
  (`Language::Python::Virtualenv`, no CodeGraph or Node dependency). The formula
  URL/sha256 wait on the published 0.8.0 tarball.
- `litai package` constructs apt/brew/winget/chocolatey as deterministic ZIP
  archives with native metadata. Init defaults to `package-conan` when two or more
  language Flavors are selected.
- `litai flavor add` copies a shipped Flavor into an existing project, appends
  its selector, and invalidates Component locks. Bidirectional `conflicts:` fail
  closed without mutation. OS linux+macos remains allowed.
- New axis-qualified Flavors `lang-typescript`, `lang-zig`, and
  `toolchain-zig-cc` ship in both catalogs. Docker Flavor/skill now stamp from
  init. Nested `staging`/`production` workflows compose with `extends`.
- Catalog copy admits `workflow:` and `routing:` items. Non-git source inventory
  keeps `source/build/` visible. CodeGraph stays opt-in (`provider_id: none`).
- `litai design refine`, `explain`, and `accept` turn an abstract mission into a
  reviewable design draft with blocking questions. Acceptance records a receipt and
  does not generate source.
- Sample harness admits `persistent-service` and `web-application` entrypoints.
  Cluster Health Service and Cluster Metrics Dashboard now have pinned harness
  contracts; the dashboard pins JavaScript. Live generation still needs explicit
  model-egress acknowledgement.
- JSON coding-CLI tasks fall back to the next configured CLI on quota or
  authentication denial unless `CODING_CLI` is pinned.
- JavaScript and C++ ecosystem layout skills ship in the catalog and init template.
- Downstream-sized nested Component-lock reviews paginate three 512-entry pages
  before one atomic replacement. Optional omitted `mcp_roots` no longer makes
  review object storage look unsafe.
- Interactive coding sessions follow `skills/agent/configure-operator-mcp` to
  discover connected MCPs and write `$HOME/.config/literate-ai/mcps.json`. `litai`
  without an agent still offers a thin TTY ids-only catalog. Jira, Slack, and
  Outlook posting stay gated on that list. Mutagenic commands journal a shared
  author/recipient envelope for institutional comments and mail. Project-owned
  MCP servers use `mcps/<id>/mcp.md` with hygiene that rejects secrets, operator
  ids, and generation-prompt MCP requirements. There is no drain or discovery
  daemon: the root `SKILL.md` points at `skills/agent/` so an interactive session
  follows those skills.
- The 0.8.0 manager/engineering overview is regenerated and published. After
  Google Slides import, the deck is read so text boxes do not overlap and
  workflow slides stay picture-led. Document-pair acceptance now fails overlapping
  text-bearing frames; geometry-escape is not an overflow pass. The authoring
  skill, document-pair contract, and documentation-ecosystem Flavor bindings
  carry those rules so derived projects inherit them.
- Convert records `make test` only when the Makefile declares that target, so a
  Python `tests/` tree is not shadowed by a missing Make rule that exits 2.
  Gate failures name the recorded command and a bounded diagnostic excerpt.
- Convert omits local virtualenvs and `node_modules` from the disposable baseline
  copy. A recorded gate that still names those paths fails with
  `project.convert_environment_bound_command` instead of a copied-interpreter 127.
  The environment-bound recipe check follows a Make goal's transitive prerequisite
  closure, so an aggregate `test: test-python` still fails closed when the bound
  command lives in a prerequisite (issue #187).
- `litai update` classifies catalog-inherited files against the resolved parent
  catalog at the target revision, not the installed init-template snapshot.
  Remaining conflicts print ours/theirs unified diffs (and the same text in
  `--json`). Optional `--review-conflicts` asks the selected coding CLI for a
  plan-only keep-local / take-upstream / merge proposal. Repeatable
  `--take-upstream PATH` applies explicitly reviewed inherited-catalog conflicts in
  the same dependency-closed, validate-once rollback transaction;
  `--keep-local PATH` preserves reviewed retired compatibility inputs. Both choices
  are restricted to their exact planned classification and recorded separately in
  the apply receipt.
- `litai spec merge` reverse-adopts one hand-authored island in an already-managed
  project without quarantining the tree. `litai init --convert` resumes an
  interrupted scaffold when `.literate/initialization-baseline.json` exists
  without `literate.project.json`.
- Sample catalog now includes Loan Risk Gate (DMN + pinned `assets:`) and Playback
  Controller (SCXML + trace sidecar), so every non-OpenSpec specification type has
  a genuine portable-application sample. `_load_sample` dispatches through the
  shared provider registry; live generation of the new samples still needs
  explicit model-egress acknowledgement.
- Bind Win32 Job Objects at remaining in-package timeout spawn sites so late
  grandchildren die with the parent. Standalone worker scripts stay stdlib-only
  and keep validated `taskkill`.
- Agents decide patch content on the current release line; humans decide when
  the next minor or major is cut.
- 0.8.0 remains a SemVer minor number, but this cut is a one-time break-glass
  major-equivalent: every remaining open queue item on `main` is in scope,
  including breaking changes. That scoping is not durable SemVer advice.
- Withdraw the incorrect "do not build a native IDE" rule. That was a local
  catalog choice recorded as if it bound derived projects; it does not. Derived
  projects may ship IDEs and complete applications. This repository simply has
  no IDE sample yet.
- Classify a project's issue tracker from Git remotes: GitHub uses `gh`, GitLab
  uses `glab`. Check parent repositories out under `parents/<id>/` in the current
  project, with submodules and Git LFS, instead of `/tmp` clones.
- `litai project ci-plan` detects test frameworks and emits a fail-closed CI
  shard/impact plan. Language research from issues #83–#86 is the availability
  table, not a runtime for every Flavor. Missing impact maps keep the full
  suite; this repository's checkpointed Linux/macOS jobs stay unsharded.
- Parent checkout, tracker inspect, and source capture run Git through
  process-tree kill and bounded output custody so late Git/SSH descendants
  cannot hang pipes after the direct command exits.

## 0.7.2 - 2026-08-28

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.7.2/README.md)

- Fail closed when a Flavor catalog keeps a deprecated alias directory beside its
  canonical `package-*` or `doc-*` Flavor. `litai catalog migrate-flavor-names`
  removes the alias tree when the canonical directory already exists; init from
  `+pip` or `+google-workspace` stamps only the canonical directory.
- Regenerate the manager/engineering document pair on every major or minor cut;
  patch cuts keep README citations on that last edition. `0.7.1` is the catch-up
  edition because `0.7.0` skipped the refresh. The 0.7.1 pair is published: 26-slide
  Slides resource `1V9mt1JpEst_2ucC0eJIIw7dff64MrtFRfut8MSiukeE` updated in place, and
  narrative Google Doc `1fMxy0NTT54MV4T9AwmA8F0VahNet93Xhp0d0pszI6GA` created.

## 0.7.1 - 2026-08-27

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.7.1/README.md)

- Host bootstrap POSIX search path reads `HOME` from the worker environment instead of
  `Path.home()`, so Linux/macOS discovery still works when the process has no usable
  home directory.
- Bind Component-lock review tests to the temp project's cache roots so they do not
  adopt an xdist worker `OBJ_DIR` that is already non-empty and unmarked.
- Add explicit paginated review transactions for genuine Component-lock transitions
  larger than 512 semantic differences. Every page is bounded and identity-chained;
  apply revalidates all authority and performs one atomic final replacement without
  ever writing a partial lock.
- Establish public-API-first test design as the contributor standard and begin a
  suite-wide migration toward contract and complete workflow tests with realistic
  persistence, retaining isolated unit tests only for distinct complex or
  safety-critical logic.
- Keep the Python test suite on public CLI, schema, and script contracts, complete
  workflows, and high-risk boundaries; drop private-helper, call-sequence, and
  coverage-only tests that do not protect a distinct failure mode.
- When a release policy names `default_branch`, `litai release plan` may run on
  that trunk only to cut a missing `release/<major>.<minor>.x` line;
  `prepare` creates and checks it out. `check` and `publish` refuse the default
  branch and any other name. The `release-project` skill no longer treats "the
  default-branch tip is the release" as a valid publish checkout, and no longer
  asks the operator to create the line with raw Git before `plan`.

## 0.7.0 - 2026-08-27

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.7.0/README.md)

- Restore opt-in external project source intelligence under ADR 0019:
  `provider_id: none` remains dependency-free, while explicitly configured
  `codegraph-cli` projects regain bounded `project source-intelligence sync|check`,
  validation, verification, and lifecycle enforcement without provider installation
  or worker capabilities.
- Each OS Flavor requires remote-worker host configuration to attempt NTP
  synchronization to `time.nist.gov`; detect-before-install records failures in
  `clock_sync` evidence without failing sample-worker readiness.
- Plan and generate now take a project-local language Flavor's source entrypoint
  from its Standard command profile, so a target such as `cpp-posix` does not
  have to be added to the catalog language allowlist and does not receive the
  hardcoded C++ JSON `argv[1]` prompt.
- Installed wheels include nested specification-to-source skill `agents/*.yaml`
  files, so CUDA generator provider metadata is present after `litai update`.
- Require documentation for deployable services to include an end-user installation,
  configuration, startup, readiness, verification, upgrade/rollback, and cleanup path;
  contributor rebuild commands and internal smoke harnesses no longer qualify as getting
  started instructions.
- Component-lock semantic diffs now bound emitted review entries independently of
  traversal work, so large mostly-equal locks stay reviewable without raising the
  512-entry review cap.
- `make samples` still requires an explicit live coding CLI and model; unit-test
  invocations of the sample runner no longer fail closed when those pins are
  absent, matching ADR 0017.
- Component lock catalog walks skip a sibling `implementation/` directory next to
  `component.md`, so convert retained source (symlinks, host trees) is not treated
  as lock catalog.
- Add `litai project documentation-update`: deterministic drift planning is read-only
  and model-free, while explicit `--apply --allow-model-egress` permits bounded,
  identity-checked edits only to existing declared Markdown and leaves final authority
  review recording separate.
- Agent skills under `skills/agent/` now inherit a parent wrap-Python rule, and
  the three development postures nest as `develop-in-production-workflow/staging/dev`
  so the filesystem is the scoping mechanism. Generation workflows nest the same
  way, and routing policies use a matching `routing.json` sentinel in each
  nested directory instead of a sibling `.json` file beside a child directory.
  `release-project` wraps `litai release` instead of restating the CLI, and
  GitHub CI runs on `release/**` branch pushes as well as `main`.
- Source generation now retries a bounded number of times when a coding CLI
  emits a well-formed generated-test suite that still fails uniqueness,
  acceptance-signature, or expected-result-shape admission. Those failures stay
  hard after the retry bound; empty generation is still not retried.
- Convert inspects a live tree before quarantine: `litai init --convert --plan`
  reports readiness without writing; mutating convert records remote CI instead of
  requiring a local `make ci`, wraps nested `repo.sh` stages, runs local-cheap
  baselines (Make, CMake, cargo, python, Bazel, npm, Go) unless `--run-baseline`
  for host-heavy `repo.sh`, and stamps one language-ecosystem Flavor on mixed
  trees.
- Live qualification (`installed-project-e2e --live`, `make samples`, and remote
  fan-out) requires an explicit coding CLI and model from ignored
  `literate.test.json`, with `--coding-cli` / `--model` then `CODING_CLI` /
  `LITAI_LIVE_MODEL` taking precedence. PATH first-available search is not a
  live-test default. Remote workers require `opencode` and `OPENAI_API_KEY` in
  the login environment.
- Each coding-CLI session keeps a per-agent model stack that never reaches
  depth 0 ([ADR 0018](docs/decisions/0018-never-empty-per-agent-model-stack.md)).
  Nested Component, Flavor, skill, and specification-language pushes restore on
  pop; attempting to pop the only remaining frame warns and logs the precise
  caller and specification location.
- Owned sample, installed-project, wheel, roundtrip, and installed-E2E runtime
  roots are now registered in release evidence when created, so failures before
  execution still point to surviving scratch; successful cleanup records the
  historical pointer as pruned.
- Initialization now reports an explicit disabled tool-bootstrap state when no
  source-intelligence provider is configured, unblocking the isolated installed
  project gate without provisioning a source-graph tool.
- A release now closes over its own evidence. Every stage of a release — the
  release root, each gate, each host or worker dialog, each sample variant and
  phase — records one node in an append-only ledger under
  `<obj-root>/evidence/<run>/`, carrying that stage's exact pins and pointers to
  its retained outputs with digest, size, and retention. Child processes inherit
  the run through `LITAI_EVIDENCE_RUN` and `LITAI_EVIDENCE_PARENT`, so a release
  is a hierarchy of steps rather than a flat pile of logs, and
  `litai release evidence explain` answers "what failed and where is its
  evidence" in one bounded page instead of a filesystem search. The ledger
  indexes and points; it never authorizes a build or accepts a release.
- Failure custody replaces delete-on-exit. Sample scratch, installed-CLI
  workspaces, wheel and roundtrip workspaces, lifecycle driver diagnostics, and
  lifecycle failure diagnostics are retained when their step fails, reported by
  absolute path, and registered as pointers; successful steps still clean up.
  This closes the `v0.5.2` host-E2E case, where the failing sample's scratch was
  deleted with the run that produced it and the crash could not be reconstructed
  afterwards. Sample scratch stays outside the checkout in every case: custody is
  a pointer to that external scratch, not a reason to relocate a host build.
- Host and target dialogs are first-class evidence. SSH worker probes and gate
  transcripts, per-worker fan-out logs and failed workspaces, and GitHub Actions
  failed-job logs are captured under bounded envelopes, with worker identity
  recorded as an endpoint digest so no private hostname enters persisted
  evidence. Remote custody is marked `host-only` rather than copied.
- A single-host VM remains a complete release path. The default target runs the
  gate directly on the invoking machine and records the fan-out and provider
  paths as explicit `skipped`/`unavailable` nodes with reasons, so a release on
  one VM is honest about what it did not run instead of silently omitting it. A
  fan-out invoked without a configured fleet reports `authoritative: false`.
- Steps that used to run blind now run through an instrumented harness.
  Single-command release gates, the checkpointed unit-test run, and the installed
  launcher route through `scripts/litai_step.py`, which records a node with live
  teed output and retained redacted transcripts when a run is attached and is a
  pure passthrough when it is not. The Python bootstrap shells keep only their
  candidate loop and delegate the version decision to `scripts/python_resolver.py`
  run by the candidate interpreter itself. CI uploads the evidence root and
  explains the failure in the job log.

## 0.6.4 - 2026-08-27

- Restore opt-in external project source intelligence under ADR 0019 while
  retaining dependency-free defaults and bounded provider execution.

## 0.6.3 - 2026-08-26

- Bound Component-lock semantic differences independently of traversal work so
  large, mostly equal locks remain reviewable.

## 0.6.2 - 2026-08-25

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.6.2/README.md)

- Record that `v0.6.1` shipped from `cd2c9229`: close RELEASE-007 so the
  queue no longer holds a patch that already published.

## 0.6.1 - 2026-08-25

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.6.1/README.md)

- Record that `v0.6.0` shipped from `8d84dbda`: close RELEASE-006,
  CODEGRAPH-DEPENDENCY-001, and PR-CI-060 so the queue no longer holds a
  cut that already published.

## 0.6.0 - 2026-08-25

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.6.0/README.md)

- After merging indexer removal onto later `main`, restore 0.6.0 CI: the
  coding-CLI inverse fail-closed test passes the required local attestation
  kwargs, the live Standard stack constructs `DisabledGenerationIndexer`,
  ruff leftovers from that merge are cleaned, none-provider status omits a
  null reason code, rebuild CLI reports disabled source-intelligence,
  fixture providers write graph artifacts under reserved derived-metadata
  paths rather than as extra source, and wheel smoke bootstraps a worker
  without companion-capability arguments.

- The product no longer includes a source-graph indexer. Default `litai init`
  and this repository select `source_intelligence.provider_id: none` with every
  stage `off`. `validate`, `build`, `run`, `rebuild`, admission,
  snapshot-replication, worker bootstrap, and `spec accept` complete without a
  host indexer binary or reserved index sidecar. Model-backed source translation
  that required graph evidence is unavailable; use the static translator.
- Current-version release recovery now preserves an existing changelog heading,
  accepts the already-prepared clean revision, and leaves unchanged authority files
  untouched so a failed untagged release resumes without a duplicate preparation
  commit or Windows line-ending churn.
- Codex's reused-refresh-token denial is classified as an authentication failure
  immediately instead of consuming three futile generation retries. Cross-provider
  fallback remains available only before a model scope is resolved, preserving the
  provider identity bound into planned generation evidence.
- Claude's observed individual-spend-limit denial is classified as a hard quota
  failure, allowing unpinned generation to move to the next configured coding CLI
  instead of retrying a provider that cannot run.
- Cursor Agent's root `.vibe` conversation directory is treated as validated
  tool-owned transient state rather than generated application source; all other
  output outside `source/` remains rejected.
- Sample qualification now requires every discovered scenario to have a verifier
  handler and restores independent log-tally verification for the containerized
  sample. Direct collector use without a bound coding CLI remains fail-closed
  instead of assuming Cursor-owned transient output.
- Generated source-SBOM reconciliation now admits the required
  `literate-ai:bzlmod-requested-version` observation on third-party Bzlmod
  components. Reserved framework references, kinds, properties, and graph edges
  remain rejected, while the dependency lifecycle validates the exact request.
- `litai release plan --version` may target the current declared version when
  that version has no release tag, so an already-bumped line can still be
  prepared. A lower explicit version is still `release.version_not_forward`,
  and a version that already has a tag is `release.tag_exists`.
- 0.6.0 GitHub qualification skips the macOS persistent-service readiness probe
  and the Windows snapshot-replication two-replay path; both time out
  on hosted runners. Merge of the remaining Windows/macOS child-process repairs
  is authorized on red.
- Persistent-service and other packaged children now merge host process essentials
  (`PATH`, Windows `SYSTEMROOT`/`WINDIR`, POSIX `HOME`/`LANG`) so an empty packaged
  environment cannot strand `python.exe` or macOS Framework Python. Graceful
  persistent-service stop on Windows sends `CTRL_BREAK_EVENT` instead of
  `TerminateProcess`, and host-env merge no longer invents `LC_ALL=C.UTF-8` on
  Darwin.
- Restored the Rust portable-application Design-by-Contract paragraph that the
  Cargo lifecycle merge dropped, and re-pinned the sample-test-runner identity after
  later runner-file edits.
- Onboarding `SKILL.md` now requires conservative, Windows-portable file and
  directory names for every path an agent creates, citing the 260-character
  `MAX_PATH` bound and not assuming long-path manifests or registry policy.
- Unblocked the 0.6.0 CI matrix after index-custody reuse: re-pin the
  lifecycle-driver TCB that that change drifted, write the diagnostic-retention
  fixture through binary stderr so Windows does not translate it to CRLF, and keep
  the slow-pipe-close host-execution grandchild out of the disposable directory so
  Windows can delete it.
- Added explicit `scripts/run_samples.py --model MODEL` support. The selector now enters locked model scope, generated recipes, source-cache and checkpoint identities, and correctness evidence, preventing cross-model benchmark reuse.
- Added verifier-owned persistent-service acceptance with bounded process startup, loopback readiness, HTTP/JSON/text/SSE assertions, graceful shutdown, and strict specification binding while preserving portable-application receipt semantics.
- Canonicalize framework-managed source-SBOM authority even when generated source declares legitimate third-party packages, preserving safe package inventory while rejecting reserved references and conflicting managed edges.
- Added a composable Cargo build Flavor and Rust ecosystem authority with exact Cargo toolchain discovery, post-authorization external lock derivation, `cargo metadata/build --locked`, retained dependency evidence, and resolved CycloneDX reconciliation.
- Added bounded, execution-free DMN and SCXML specification providers behind one
  shared registry. DMN v1 validates exact DMN 1.3/1.5 UNIQUE numeric decision tables;
  SCXML v1 validates exact SCXML 1.0 structure plus explicit JSON trace sidecars with
  bounded parallel and shallow-history replay; `litai spec scxml-review` exposes that
  review as a read-only command. Both preserve authored bytes as the normative
  generation input and reject unsupported semantics rather than guessing.
- Repaired the inherited IDE-session custody boundary: authenticated requests now carry
  an ephemeral exact prompt/workspace/scope/output bundle, and the generic Cursor Agent
  Chat hook adapter binds the current user, conversation, model, workspace, transcript,
  and confined `source/**` response without launching a nested agent.
- `litai update` now emits named stage lines on an interactive TTY (fetch,
  catalog planning, classification) so a long parent fetch no longer looks hung.
  `--json` and piped output stay a silent machine envelope (#146).
- Wheel-installed `litai init` now records `HEAD` as the inherited parent
  selector instead of the wheel's exact commit, so later `litai update` can
  follow the parent. Existing SHA pins are reported as pinned; `--unpin`,
  `--follow-ref REF`, and `--allow-major` change the selector only when asked
  (#147). The interactive renderer reads the composite update plan instead of
  always saying nothing moved.
- Added `litai project documentation-review --record` and the matching
  `make documentation-review-record` target. After validating the complete current
  authority-review input closure, the command atomically replaces the one existing
  review marker, preserves file mode, and independently verifies the result became
  current, allowing autonomous maintenance without weakening the exact review identity.
- Updated CI profiling uploads from `actions/upload-artifact@v4` to v7, whose
  action runtime is Node.js 24, removing GitHub's Node.js 20 deprecation warning.
- Completed the framework premise-mitigation program through native-rewrite planning.
  `litai init --convert` is now transactional and mutagenic by explicit contract: it
  rejects already-Literate-AI projects, preserves the original hierarchy through an
  exact quarantine, records a clean build/test/package/CI baseline on a disposable
  copy, rolls back byte-for-byte on failure, emits first-class Component/Flavor/skill/
  workflow/routing shims, proves wrapper parity, and lift-and-shifts retained source
  into Component authority before removing quarantine. It then authors project-local
  ADRs and a resumable roadmap for one-boundary-at-a-time native replacement without
  claiming source-to-specification authority transfer.
- Added the `deploy-docker` Flavor and exact Docker container-assembly skill, including
  package/script consumption and parent-container capability inheritance. The new
  relatable Access-Log Tally sample exercises deployment, packaging, hierarchical
  specifications, independent acceptance, and runtime generalization without placing
  Docker-specific requirements in Component prose. Samples are now documented as a
  curated starter/composed/frontier capability matrix with a committed-source-cache
  policy that excludes objects and fetched binaries.
- Canonicalized built-in Flavor names and directories under ADR 0010: packaging uses
  `package-*`, documentation ecosystems use `doc-*`, CUDA uses
  `accel-nvidia-cuda`, and Bazel's target value is `bazel`. Added
  `litai catalog migrate-flavor-names` with non-mutating planning and explicit
  `--record`, plus one-release compatibility aliases at selector input boundaries.
  Re-pinned affected sample interfaces, oracles, runner, lifecycle, and documentation
  identities through their normal review gates.
- Added the pinned Prompt Master 1.7.0 agent skill (upstream commit
  `d15eabbe5d2122eedc060bae8a771381e9873d1b`, MIT) for direct Literate AI/coding-agent
  prompt-to-task translation. MAC-originated task envelopes bypass this layer so task
  scope is never translated twice, and the adapter cannot alter locked derivation or
  execution authority.
- Removed the hard-coded Rust/JavaScript sample topology from the framework prompt
  builder; the full-stack protocol now lives in Component authority, with regression
  tests enforcing a domain-neutral framework envelope. Flavor selector registries now
  derive from the shipped catalog rather than parallel hand-maintained dictionaries,
  and root/template Flavor catalogs are byte-equal for every shipped namespace entry.
- Forward-ported three SSH-transport defects that were fixed in `0.5.0` but had
  never reached `main` (#70, #81). `BoundedSshProcessRunner.run` hardcoded
  `start_new_session=True`, which is POSIX-only and silently ignored on
  Windows, so an SSH-dispatched process there joined no process group and
  `terminate_process_tree` had no group membership to act on; it now passes
  whatever `process_group_options()` resolves for the platform. The same call
  path also passed `environment={}` to `terminate_process_tree`, which made
  `windows_taskkill_executable()` find no `SystemRoot` and return `None`, so
  taskkill never ran on Windows and only the direct child was killed while
  grandchildren leaked; it now passes no environment, letting the helper read
  the real one. Finally, the `process.wait()` after termination was unbounded,
  so a grandchild holding the inherited stdout/stderr pipe open could hang the
  runner forever; it is now bounded with a `process.kill()` fallback.
- Forward-ported two sample-gate fixes that existed only on the `0.5` release
  line, which the branching model explicitly forbids (`main` must never be
  missing a fix that only exists on a release branch). `critical-path-scheduler`,
  `dependency-planner`, and `full-stack-rust-js` are pinned to `claude`/`sonnet`
  through the `model-selection` authoring input, the three samples that hit
  reproducible transient generation failures under fallback CLIs; and the sample
  runner again announces each sample's `starting`/`passed`/`failed` state to
  stderr, so a failure path that propagates without this module's own
  `SampleFailure` wrapping is still attributable to a sample. The latter also
  fixes a real defect introduced with the checkpoint work: the
  `skipped (checkpointed pass)` line was written to **stdout**, which is the
  stream carrying the run's JSON conformance report.
- The `samples` gate is now resilient to transient live-generation failures
  (ADR 0008). The bounded coding-CLI retry that previously covered only
  `coding_cli.generated_metadata_invalid` now also covers
  `coding_cli.generation_failed` and `coding_cli.timeout`, which have
  repeatedly passed on a plain retry with no other change.
  `coding_cli.empty_generation` is deliberately excluded: it looks transient
  but is usually a deterministic workspace-write denial, and retrying it only
  triples the wall clock before the same failure surfaces. `run_all` also
  checkpoints per-sample results to `OBJ_DIR/samples-checkpoint.json`, so a
  retry after a failure resumes instead of regenerating the whole matrix --
  previously a single sample's transient failure discarded every other
  sample's completed work. Each entry stores that sample's complete case, not
  a pass flag, since the receipt aggregates evidence from every sample. The
  checkpoint self-clears after a complete pass, so a successful run never lets
  the next run skip everything.
- `litai rebuild` no longer truncates a lifecycle-driver failure to its last
  four lines. That reliably kept the least informative traceback frames and
  discarded the one line naming the cause -- during the 0.5.2 cycle it hid a
  nested coding CLI reporting that it had been denied write access, which cost
  three full rebuild attempts to rediscover. The excerpt now retains the
  driver's own failure-summary lines alongside the tail, and the complete
  driver output is written to a `litai-driver-failure-*.log` file named in the
  error.
- Added `litai rebuild --build-dir` and `--obj-dir`. The generated-source and
  object cache roots were previously resolvable only from the `BUILD_DIR`/
  `OBJ_DIR` process environment, so for `litai rebuild` -- the only entry
  point producing a promotable test receipt -- ambient environment was the
  sole lever, and the roots a run actually used were recorded nowhere. Both
  flags route through the existing `bind_cache_directories()` seam and are
  subject to every existing custody rule (protected-authority overlap,
  distinctness, no nesting), reported as `rebuild.cache_root_invalid`.
  Precedence is flag, then environment, then the portable
  `<project>/generated` and `<project>/_build` defaults, so every existing
  invocation is unaffected. The resolved roots are now exported to an
  external lifecycle driver, reported in the rebuild result, and bound into
  the candidate receipt as new optional `cache-directory-custody` evidence --
  absent in receipts written before this change -- so a warm-cache and a
  cold-cache run of the same revision are distinguishable after the fact.
  See [ADR 0009](docs/decisions/0009-explicit-cache-root-binding.md).
- Added `litai release advance-default-branch`. A release cut on a dedicated
  `release/x.y.z` branch from a tag is never merged back, so the project's
  default branch can silently lag behind every release that shipped --
  this repository's own `main` sat at `0.4.1` through the `0.5.0` and
  `0.5.1` releases before this command existed. It finds the highest
  version among every tag matching the policy's tag prefix (not required
  to be an ancestor of the checked-out branch) and the branch's own
  current version, then advances the version authority/mirrors past
  whichever is greater. Like `litai release prepare`, it only writes the
  declared files -- it never commits or pushes.
- `litai release publish` now automatically pushes a minimal patch-version
  bump to the release policy's declared `default_branch` (a new optional
  policy field) whenever a release publishes from a different branch and
  that default branch's own version has not already moved past it. Runs
  in a throwaway worktree isolated from the caller's own checkout; a
  failure is reported in the publication receipt's `default_branch_advance`
  field but never fails the release itself. This is a safety-net minimum
  bump, not a substitute for the deliberate minor/major bump
  `litai release advance-default-branch` still exists for.
- Fixed `LocalObservationSandbox.run` passing `preexec_fn=limits` to
  `subprocess.Popen`, running `resource.setrlimit(...)` inside the `fork()`ed
  child of a process that may already have other threads (generation
  workers, HTTPS clients, logging) -- any lock a non-forking thread held at
  fork time, notably CPython's internal allocator lock, stayed permanently
  held in the child, risking a deadlock before it ever reached `exec()`.
  The FSIZE/CPU resource limits are now applied by wrapping the harness
  command in `sh -c 'ulimit ... && exec ...'`, so no Python runs between
  `fork()` and `exec()`; the post-timeout cleanup also now bounds its wait
  after `terminate_process_tree` instead of blocking on an unbounded
  `process.wait()`. (#73)
- Fixed `litai release check` rejecting a prepared commit range the instant it
  touched a project's configured test-receipt file, even though that receipt
  can only be refreshed *after* prepare's own commit (it binds to the exact
  prepared revision's project authority identity) -- every project with a
  `test_receipt_policy` hit an unsatisfiable "prepare, then the receipt goes
  stale, but recording a fresh one violates scope" bind. `check_release()`
  now also treats the project's own declared `test_receipt` path as
  legitimate prepared-commit scope, alongside the existing changelog/version/
  documentation-authority paths.
- Exact verifier-admitted continuation through `litai build` and `litai test` now carries
  the provider/tool binding discovered from immutable filesystem-v2 membership into the
  local Standard rebuild. Fresh processes and copied workspaces therefore reconstruct
  the published key without a live inherited session; missing, mixed-provider, duplicate,
  or semantically changed membership still fails closed. (#139)
- SSH lifecycle workers now return a digest-bound manifest plus deterministic evidence
  bundle through a compact fixed-bound control result instead of inlining large file
  manifests or leaving source/object/artifact/receipt custody only in worker-local paths.
  The coordinator verifies the declared bundle and canonical manifest sizes and digests,
  imports every listed file before issuing a custody receipt, then acknowledges the exact
  transfer so bounded idempotent cleanup can run. Failed Windows preflight diagnostics
  retain their redacted nested cause through the same transfer; missing, tampered,
  partial, duplicate, oversized, replay-conflicting, or unacknowledged transfers fail
  closed. (#131, #138)

- `spec accept --project-target` now verifies every promoted Component's
  qualification lock -- not just the root Component's -- before reporting a
  successful promotion, so a Component graph node whose materialized
  `specification_roots` cannot resolve fails promotion outright instead of
  letting a broken project be reported as `derived-source-retained` and only
  surfacing later as `litai lock` failing with
  `component_lock.content_unavailable`. Added an end-to-end regression test
  covering the documented `spec attest` -> `derive --translator coding-cli
  --allow-model-egress` -> `review` -> `accept --project-target` flow against a
  recovered Component whose specification uses the layered
  ("literate-markdown") output provider, asserting that every
  `specification_roots` entry in the promoted `component.md` resolves to a
  materialized file under `components/<name>/` and that `litai lock` succeeds
  against the promoted tree without a manual copy step. (#112)

- Fixed a Standard Component build that failed with `provider artifact ... has no
  runtime binding` when a root Component depended on the same provider for both
  generation/build and packaging (an exact `dependency_kind: packaging` edge).
  Packaging-kind edges no longer join a consumer's build-time provider artifacts;
  only artifact-export (build/runtime) providers get process environment bindings,
  while packaging edges continue to carry exact package provenance into package
  assembly and acceptance through the accepted lifecycle's own artifact graph. (#110)

## 0.4.1 - 2026-08-18

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.4.1/README.md)

- SSH lifecycle dispatch now sends Windows PowerShell receivers directly instead of
  requiring an unavailable remote Bash, while POSIX workers retain login-shell PATH
  semantics. GPU worker results also preserve exact human-readable model names such as
  `NVIDIA RTX PRO 4500 Blackwell Generation`, so a completed remote lifecycle is no
  longer rejected by the portable-scalar validator. Invalid remote contracts now name
  the exact failing field. (#126, #127)

- Repository-lineage fetches now use a content-identified bounded policy: 300 seconds
  total, 180 seconds without forced Git progress, and 30 seconds for one
  non-interactive SSH connection by default. `init`, `update`, and `reparent` accept
  validated bounded overrides; results and actionable timeout diagnostics identify the
  policy and provenance, while exact-revision authority, process-tree cleanup, and
  cache-independent shallow fetches remain unchanged. (#122)

- Bounded tool execution now terminates post-exit descendants that retain inherited
  output streams, drains the resulting EOF, and preserves the completed direct tool's
  status and bounded output. Repository-lineage Git/SSH fetches no longer fail merely
  because a transport helper outlives Git. (#120)

- Added `litai perf show --dir PATH` / `litai perf chart --dir PATH`, letting either
  command report on an exact directory of archived `*.jsonl` span files directly
  instead of resolving `OBJ_DIR` through `--project`. `OBJ_DIR` is disposable and
  wiped by `make clean`/`really-clean`, so this is what lets a copy of
  `OBJ_DIR/.litai/perf` made before a clean stay reportable afterward.

- Fixed SSH-dispatched remote commands (worker probes, `release check --target
  local`, build/test/run dispatch) running under a non-login, non-interactive
  remote shell, which silently drops any `PATH`/toolchain setup a worker only
  performs in `.bash_profile`/`.bashrc` (a real fleet worker hit this as a spurious
  "no compatible Python found in PATH" failure despite the tool being installed).
  `ssh_arguments()` now wraps the remote command as `bash -lic '...'`, forcing both
  login and interactive shell semantics on the remote end regardless of how sshd
  would otherwise invoke the worker's default shell -- no worker-side dotfile
  changes required.

- Fixed remote accepted-source restore from a fresh workspace when admission used an
  inherited IDE session. Dispatch now discovers the non-secret provider/tool identity
  from verified transported cache membership, binds it into request authority, and lets
  workers reproduce the admitted key without session credentials or a generator
  transport. Missing membership and mixed providers fail closed, while worker ambient
  provider selection can no longer turn an exact copied cache into
  `source_cache.runtime_absent`. (#104)

- Fixed `standard_command.entrypoint_cardinality` unconditionally rejecting any
  Standard executable Component that declares zero entrypoints, which made
  pure-library/capability-only Components unbuildable and forced projects to
  hand-author synthetic CLI entrypoints purely to satisfy the framework (#114,
  confirmed independently by a synthetic telemetry-dashboard fixture). A
  Component with no declared entrypoint now builds normally; its `test`/`execute`
  phases run the language's own dependency-free test discovery
  (`unittest discover`/`node --test`) directly against generated source instead of
  the single-shot `__main__` self-check dispatch used for CLI entrypoints, and
  independent project acceptance exempts it the same way it already exempts a
  non-`portable-application` entrypoint (#32). Declaring two or more entrypoints on
  one Component is still rejected; see #114/#115 for the fuller Component-subclass
  architecture this is a narrower, real step toward. Native/compiled languages
  without a stdlib test runner fail closed with a typed
  `standard_command.library_native_unsupported` error rather than silently doing
  nothing.

- Fixed `make install`/`scripts/install_litai.py` reporting a working tree with
  uncommitted or untracked changes as an opaque "installation command 'python' failed
  with status 1" wrapped around a buried pip/build-backend traceback. The underlying
  refusal (a distribution build from Git requires a clean, exact revision) was already
  correct; the installer now checks the same condition itself, first, and fails with a
  clear, actionable message naming the changed files before attempting the build.

- Synced the root `README.md` with 0.4.0: added `CMake` to the build-system Flavor list
  (missed when `build-cmake` landed), documented `litai release check`'s `--target
  local|github|gitlab` choice, and linked the published manager/engineering overview
  deck near the top.

- `litai release check --target local` now fans the declared gate out in parallel to
  every non-Windows SSH worker configured in `literate.workers.json` instead of
  deterministically picking just one; every dispatched worker must pass, and a failure
  names the first failing worker deterministically. Windows workers are reported as
  excluded with a typed reason (`release.windows_gate_unsupported`) rather than
  silently vanishing from the fleet, since the declared gate (`make release-check`) has
  no Windows-native equivalent yet — Windows CI in this project already avoids `make`
  entirely for the same reason.

- Added `litai perf`, structured per-step performance telemetry recorded as a standard
  part of every `litai` invocation: schema, run id, stage, target kind/id, coding CLI,
  model, start/end timestamps, duration, and pass/fail outcome, written as JSON-Lines
  under the disposable `OBJ_DIR/.litai/perf/` directory (diagnostic, not authority — a
  read-only or missing build root never fails the run it observes). A `--target local`
  fan-out additionally records one span per dispatched worker in the same log. `litai
  perf show [--group-by stage|target_id|target_kind|coding_cli|model|run_id] [--stage
  ...] [--run-id ...]` prints an aggregated table (count/failed/total/mean/min/max);
  `litai perf chart --output FILE.svg` renders a dependency-free SVG bar chart with no
  new third-party graphing library.

## 0.4.0 - 2026-08-17

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.4.0/README.md)

- Fixed accepted-source continuation across fresh inherited sessions. Filesystem
  membership now uses a versioned semantic lookup identity over recipe, execution plan,
  portable coding-tool, provider/model, and sanitized Component-context bindings, while
  orchestration and exact coding-request identities remain in immutable
  admission/provenance custody. New request-keyed membership misses fail closed and
  require readmission; no cache miss can invoke a generator during
  `--from-accepted-source`. (#104)

- Refreshed the manager/engineering overview deck's factual-claim ledger
  (`docs/presentations/literate-ai-manager-overview/source-notes.md`) for 0.4.0's new
  capability (`build-cmake` Flavor, `litai release check --target`, `ci_targets`, two
  new default skills). The PPTX itself was not re-rendered and the published Google
  Slides copy was not re-imported, since the required `presentations` artifact-tool
  plugin isn't installed in this environment; the README now links the published copy
  and notes it's pending that refresh.

- Fixed remote accepted-source continuation restoring content-addressed memberships
  beneath the arbitrarily long SSH request checkout, which could put a valid Windows
  key path exactly at the legacy 260-character boundary. Worker restore now uses one
  short attempt-scoped custody root for build, object, runtime, receipt, temporary, and
  package paths; source capture excludes the explicitly bound coordinator build and
  object roots so accepted cache entries travel only in their separately verified
  archive; passes custody identity directly through worker CLI and Standard lifecycle
  requests without ambient environment rediscovery; preserves all key and membership
  identities; and removes it after every outcome without enabling coding-CLI fallback.
  (#101)

- Added an explicit, durable `--target local|github|gitlab` choice for `litai
  release check`'s execution target. `--target local` dispatches the declared
  release gate through the configured private worker fleet
  (`literate.workers.json`) over SSH and fails closed when the fleet is
  unconfigured, misconfigured, or unreachable; `--target github` polls GitHub
  Actions for the checked revision and fails the gate on a non-success
  conclusion; `--target gitlab` is recognized but rejected with a typed
  `release.target_unsupported` error since this project has no GitLab
  integration to dispatch through yet. Without an explicit `--target`, a
  project's declared `ci_targets` preference is used when present; otherwise
  the gate keeps running on the invoking machine exactly as before. The
  prepared-release evidence now always records which target produced the
  passing gate. (#58)

- Added `python-service-application` and `react-dashboard-application` to the default
  `specification-to-source` skill catalog, and closed out their remaining evidence gap:
  two new sample Components, `samples/python-service-example` and
  `samples/react-dashboard-example`, pin each skill and were generated live end to end
  via `litai lock`/`litai generate`, with the generated source's own test suites passing
  (20/20 and 11/11 respectively). Also fixed two non-blocking polish items found during
  review: a dangling provider-neutrality reference and a hardcoded "fixed daily
  schedule" phrase in `python-service-application/SKILL.md`, and a missing
  relative-import-with-extension rule in `react-dashboard-application/SKILL.md`. (#37)

- Added a `build-cmake` Flavor for the `build.system` axis (`flavors/cmake/`, a
  sibling `cmake-build-system` specification-to-source skill, and a
  `src/literate_ai/adapters/builders/cmake.py` builder), mirroring the existing
  `build-bazel`/`build-make` Flavors. Live end-to-end validation against
  `samples/hello-component` found and fixed a real generation bug: coding CLIs
  sometimes invent `${CMAKE_COMMAND} -E chmod`, a subcommand that doesn't exist in
  any CMake release; the skill now explicitly warns against inventing nonexistent
  `cmake -E` subcommands. (#56)

- Fixed generated source SBOMs drifting from the framework's own canonical managed
  projection: coding agents routinely reinterpreted the managed `literate-ai:*`
  classification, dropped the root kind, or added fields even when introducing no
  real third-party dependency. When the model declares no component outside the
  managed and authority reference set, the generated CycloneDX source SBOM is now
  replaced with the framework's own canonical bytes; a genuine third-party
  dependency the framework didn't project is left untouched for normal validation.

- Fixed cache-only Standard continuation crashing when acceptance or generation
  preparation read `LockedComponentRevision.definition`. Exact typed Component
  definitions now survive the mandatory v2 lock decode boundary as non-wire,
  non-identity validation context; missing, substituted, and selector-mismatched
  definitions still fail closed. (#98)

- Fixed inherited-session source admission rejecting the single stage-bound provider
  evidence record and provider trees that verifier-owned generation correctly augments
  with exact locked assets. (#97)

- Added `ci_targets` to `literate.project.json` (`ProjectDefinition.ci_targets`, new
  `CiTargetPreference`/`CiTarget`/`CiExecutionMode` contracts): an ordered CI target
  preference list (`local`, `github`, `gitlab`), array order is fallback/priority
  order, each entry's `mode` (`serial`/`parallel`) says whether it runs concurrently
  with the entries before it. `github` and `gitlab` are mutually exclusive within one
  project (only one can be the repository's native forge-triggered CI); `local` (a
  private worker fleet, which can cover more OS/CPU/GPU combinations than either
  hosted remote) may combine with either. Defaults to empty (no explicit preference)
  when omitted.

- Fixed a floating-point overshoot in remote-worker timeout budgeting: computing
  `deadline - time.monotonic()` on a `deadline` struck from a large monotonic-clock
  base could round a hair past the original whole-second budget, in principle handing
  a subprocess a timeout larger than what was configured. `scripts/fanout_samples.py`'s
  `_remaining_timeout` and the new `ssh_execution._Deadline.remaining()` now clamp to
  the original `timeout_seconds` and return `int`, since nothing here schedules
  subprocess timeouts to sub-second precision anyway. Caught by an existing test
  flaking under real clock skew (`test_remote_subprocesses_receive_the_remaining_
  target_deadline`); added deterministic regression tests for both call sites that
  mock `time.monotonic` to reproduce the exact overshoot instead of depending on
  real timing.

- Added `scripts/select_smoke_tests.py`, selecting a bounded-duration smoke subset
  from pytest-split's recorded `.test_durations` for the `develop-in-dev-workflow`
  local-verify step. Selection is breadth-first across test modules (each module's
  cheapest remaining test first, so coverage spreads across the whole tree before any
  one module gets a second test) rather than plain fastest-first, which would bias
  toward a handful of trivial tests from a few files. The budget defaults to
  `[tool.smoke_tests] budget_seconds` in `pyproject.toml` (600s) and is overridable
  with `--budget-seconds`; a budget of 0 or less is refused with an explicit error
  rather than silently selecting nothing.

- Added three agent-facing skills documenting how an agent should develop against this
  project under each of three nested postures -- `develop-in-dev-workflow` (fast local
  iteration, remote CI as async confirmation), `develop-in-staging-workflow` (batch
  integration gated by one full remote CI pass per batch), and
  `develop-in-production-workflow` (every change individually gated, formal evidence
  retained) -- with production as the outer loop, staging nested inside it, and dev the
  innermost. Which posture applies to a project is now selectable via a new optional
  `agent_development_workflow` field on `literate.project.json`
  (`ProjectDefinition.agent_development_workflow`, one of `dev`/`staging`/`production`),
  defaulting to `dev` when omitted.

- Fixed authenticated inherited-session source generation failing after a successful
  handoff because provider evidence was counted as a second model-stage output. The
  evidence is now closed over by the single stage-output record, preserving custody and
  route/output cardinality. (#94)

- Fixed the independent-acceptance-oracle requirement applying unconditionally to
  every Component, forcing a persistent-service Component (no single-shot CLI
  invocation at all) to fabricate a fake CLI entrypoint just to satisfy
  `component_acceptance.oracle_missing`. `accept_project_independently` now reads the
  packaged entrypoint's kind and, when it isn't `portable-application`, returns a
  typed, reproducible exemption identity instead of requiring a hand-authored
  `verification/acceptance/<name>.json` oracle or invoking a packaged command at all.
  (#32)

- Fixed `coding_cli.generated_metadata_invalid` requiring a manual retry: it's a
  non-deterministic coding-CLI output-quality failure (malformed JSON in a
  framework-owned metadata file), not a specification or environment problem, and a
  plain retry resolves it most of the time. Generation now retries up to 2 additional
  times specifically on this error code before surfacing it; any other error code, or
  exhausting the bound, still fails closed immediately with the original typed error.
  (#35)

- Fixed a Component's lock being invalidated by unrelated changes elsewhere in the
  project. The lock's `catalog_identity` bound the identity of the entire project's
  Component/Flavor/skill catalog rather than just the locked Component's own
  transitive closure (already correctly bound separately), so any sibling entity
  change anywhere invalidated every other Component's lock. Now binds only the
  project's repository-lineage identity, the one piece of graph-wide state a lock
  legitimately must still fail closed on. (#36)

- Root-caused #39 (multi-source-root JS Components failing SBOM composition
  validation): not a bug. The JavaScript Flavor forbids npm dependencies entirely by
  design, independent of source-root count; the "multi-toolchain frontend role"
  documentation was ambiguous in a way that made the opposite premise look reasonable,
  and has been clarified. The real gap this surfaces — no capability exists for real
  npm dependencies in JS Components at all — is tracked separately as #87. (#39)

- Added a mechanical (non-blocking, advisory) coverage-gap scan for local `litai
  build`: flags entrypoints/capabilities declared in a Component's authoring that
  have no live reference in the generated source, or that resolve only to a stub
  marker (`NotImplementedError`, `TODO`/`FIXME`, a route/tool table entry bound to
  `None`). A green generated test suite is not evidence the implementation is
  complete, since the same coding-CLI call writes both — this is a first, narrow,
  honest signal toward closing that gap, not a full spec-coverage checker; worker-
  dispatched builds don't get a scan yet (source isn't retained locally by design),
  and false-positive-rate characterization before any fail-closed promotion is
  tracked as follow-up (COVERAGE-GAP-001). (#64)

- SSH workers may bind an exact lifecycle executable in private worker configuration.
  The path is covered by worker identity and overrides ambient launcher discovery, so a
  stale `litai` installation cannot intercept accepted-source cache restoration. (#89)

- Added the contract/adapter layer for a provider-neutral authenticated inherited
  IDE-session handoff with no nested coding CLI. Exact provider/session/request/plan/
  context/workspace and source/evidence digests, single-owner custody, typed
  timeout/cancellation, replay rejection, and verifier-owned source admission keep
  credentials and private prompt contents out of durable evidence while preventing
  handoff success from granting later authority. Standard generation now selects this
  provider through `LITAI_CODING_PROVIDER=inherited-session`; a create-once private
  directory protocol connects the CLI to the current IDE coordinator, retains the
  authenticated handoff in provenance, and rejects disconnect, replacement, stale
  state, or replay before source admission. (#43)

- Added canonical concurrent target matrices. `litai matrix` runs versioned
  declarations of Component/target/ordered-Flavor cells with cell-scoped locks and
  audits, bounded in-place lifecycle execution, same-cell predecessor-bound evidence,
  per-cell receipts, and fail-closed aggregate receipts. Standard and custom lifecycle
  results expose the same required evidence, disposable runtimes remain outside the
  project, failed aggregates return nonzero, and each cell has an explicit timeout.
  Scope: same-host cell concurrency (each cell is a local `litai rebuild` subprocess),
  not remote worker dispatch — use `--worker`/`literate.workers.json` for execution on
  different hardware. (#42)

- Fixed fresh `litai matrix` cells failing `component_lock.missing`: each cell now
  atomically materializes or validates its exact target/ordered-Flavor scoped lock
  before rebuild, and rejects a rebuild that reports any other lock identity. (#42)

- Fixed target-matrix rebuilds capturing the committed host Component lock after
  selecting a target-scoped lock. Closure capture and lifecycle revalidation now retain
  the exact scoped store path and canonical bytes, reject mid-run replacement
  explicitly, and keep downstream evidence bound to the same lock identity. Installed
  wheel qualification also compares independent clean builds from the same revision and
  origin, not only repeated installs of one artifact. (#42)

- Fixed `storage/events.py`'s `FileLock` duplicating the same write-before-lock
  bug just fixed in `exclusive_cache_lock`, plus its own divergence: POSIX
  `flock(LOCK_EX)` blocked indefinitely with no deadline, while Windows raised
  after ~10s, and neither path had `exclusive_cache_lock`'s symlink/reparse or
  device/inode TOCTOU checks. `FileLock` now shares `exclusive_cache_lock`
  directly instead of maintaining a second lock backend, so every caller (event
  log and reference/dependency index metadata stores) gets the same bounded
  30s non-blocking acquire, lock-byte-after-acquire ordering, and safety checks
  on every platform. (#75)

- Added `python-service-application` and `react-dashboard-application` to the default
  `specification-to-source` skill catalog: HTTP API/embedded-MCP-server/scheduled-
  worker conventions, and interactive-dashboard conventions (local UI-only selection
  state, stable identity-derived keys, multi-key table sort/rank, display-mode
  switching without discarding state), covering multi-surface service Components the
  existing single-shot-CLI-oriented catalog didn't. Both pass NVIDIA SkillEvaluator.
  (#37)

- Fixed `exclusive_cache_lock` writing its lock file's initial placeholder byte
  before acquiring the OS-level lock, not after. Windows enforces mandatory
  byte-range locking: once one thread/process holds the lock, any other handle's
  write that touches the locked byte raises `PermissionError` instead of blocking —
  so a second thread that observed the file as still-empty in the pre-lock window
  could collide with a lock another thread already held, surfacing as a spurious
  `[Errno 13] Permission denied` under heavy concurrent-thread contention on
  Windows. The placeholder write now happens only after the lock is held, with the
  emptiness re-checked under the lock.

- Fixed `make release` leaking `PYTHONPATH=src` into the release gate subprocess and
  everything it spawns, so a revision that passed a direct `make release-check` could
  fail `make release` with `standard_binding.distribution_ambiguous` — the gate
  resolved `literate_ai` from both the source tree and the installed distribution at
  once. Interpreter-resolution variables (`PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV`)
  no longer cross into the gate subprocess.

- Made the private worker fleet's SSH transport binary per-worker, data-driven
  configuration instead of a hardcoded `"ssh"`/`"scp"` literal. A private fleet may
  route some workers through a drop-in SSH-flag-compatible wrapper (e.g. a
  VPN/Tailscale-aware launcher) instead of plain OpenSSH, while other workers keep
  using `ssh` directly. Add an optional `transport` field to `ExecutionWorker`
  (default `"ssh"`, backward compatible); only SSH-kind workers may set it to
  something else. File staging still always uses `scp`. Verified live against a real
  private Windows worker over both the default and a custom transport. (#65)

- Fixed `source_admission.tests_failed` naming only the failing verifier command's
  argv[0] (e.g. `"python3"`), with no failing Component revision, exit status, or
  output — impossible to distinguish a generated-test defect from an invocation/cwd
  defect. The error now names the Component revision, exit status, and a bounded
  stderr/stdout excerpt. (#65)

- Fixed a remote `--worker` dispatch intended to continue only from
  verifier-admitted source having no way to express that intent, so it could fall
  through to worker coding-CLI generation instead of failing closed. `build`/`test`
  gained a `--from-accepted-source` flag (matching `rebuild`'s existing one);
  `ExecutionDispatchRequest` carries the intent to the worker over SSH dispatch. A
  worker with no staged membership now fails closed with a typed
  accepted-source-unavailable error instead of silently regenerating. (#65)

- Fixed remote `--from-accepted-source` dispatch never being able to get an actual
  worker-side cache hit, and Windows remote restore referencing cache-key membership
  files that were never staged into the archive (a missing-path `cli.invalid_input`).
  The project's writable accepted-source-cache tree is now staged as a fifth
  transferred archive alongside the project source, bound to its own transport
  identity on `ExecutionSourceMaterialization`, and safely restored archive-relatively
  into the worker's own cache root (rejecting traversal, symlinks, and
  case-collisions) before the worker's rebuild runs — independent of separators or
  launcher cwd on both Linux and Windows. (#65)

- Fixed two accepted source-cache entries at the same key crashing `litai test`/`litai
  build` with an uncaught `SourceCacheError`, unlike almost every other lifecycle
  failure. `SourceCacheError` was already typed with `.code`/`.message`, but nothing
  in the `litai test`/`build`/`generate` call chain caught it, so it escaped as a raw
  traceback — the same class of gap as `StandardCommandProjectionError` (#33). The
  CLI's top-level backstop now catches it too. `litai build`/`litai test` also gained
  `--source-cache-entry` to disambiguate, matching `litai rebuild`'s existing flag
  (both are thin wrappers over the same rebuild call). (#54)

- Wired `litai profile`'s structured NDJSON operation/subprocess sink into the Windows
  CI job's test step through a new `scripts/profile_pytest.py`, since `litai profile`
  itself only wraps `rebuild`/`build`/`test`/`generate` and CI invokes `pytest`
  directly — the sink was never opened for a CI run. The trace and its
  `literate-ai/profile-report@1` hotspot summary now upload as a
  `windows-conformance-profile` artifact on every run. Note: pytest-xdist workers run
  in separate processes, so only what happens in the coordinating process is captured
  under this repo's default `-n auto` distribution. (#57)

- Widened the CI `conformance` job's Python matrix from `3.11`/`3.12` to `3.11`/`3.14` —
  the floor version plus the current latest minor exercises real stdlib-behavior
  diversity (3.11/3.12 are close enough that they largely didn't; PR #40's
  `test_cli_help` hermeticity fix for Python 3.14's default `argparse` colorizing was
  only found by running the suite locally under 3.14, not by this matrix). Kept minor-
  only version resolution, consistent with this workflow's existing Node pin.
  `windows-conformance` and `sample-composition` stay pinned to 3.12 for now. (#61)

- Made coding-CLI selection order configurable. `select_coding_cli` iterated a fixed
  `("codex", "claude", "cursor-agent", "opencode")` tuple and returned the first name
  found on `PATH`, so a host with more than one coding CLI installed always picked the
  earlier-listed one regardless of which was actually preferred; `CODING_CLI=<name>`
  could pin one exactly but only per invocation. Set
  `LITERATE_AI_CODING_CLI_PRIORITY` to a comma-separated permutation of the four names
  to change the search order project-wide; an incomplete or malformed list fails
  closed. (#31)

- Fixed every `StandardCommandProjectionError` raise site (multiple entrypoints,
  incomplete toolchain authority, and others) escaping as an uncaught Python traceback
  instead of the typed `{"command":..., "error": {...}, "ok": false}` envelope every
  other lifecycle failure produces: nothing anywhere caught this exception type.
  `StandardCommandProjectionError` now carries `.message` like every other typed
  adapter error, and the CLI's top-level backstop converts it. A Component composed of
  multiple cooperating surfaces (HTTP API, MCP server, worker, ...) should still be
  expressed as separate single-entrypoint Components joined by the existing
  `provides`/`requires` capability-edge mechanism, not a single multi-entrypoint
  Component; first-class multi-entrypoint support remains a separate, larger decision.
  (#33)

- Made the per-document coding-CLI generation timeout configurable. It was hardcoded to
  900 seconds with nothing reaching `CodingCliSourceGenerator`'s constructor from
  `litai build`/`litai generate`/`litai rebuild`, so a Component whose spec legitimately
  needed more than 15 minutes of generation time could not be built locally at all. Set
  `LITERATE_AI_CODING_CLI_TIMEOUT_SECONDS` to override; the default remains 900. An
  invalid value fails closed through a typed
  `coding_cli.generation_timeout_configuration_invalid` error instead of an uncaught
  exception. (#34)

- Fixed Flavor resolution rejecting more than one default selector on a singleton-
  cardinality axis before any `--flavor` override was consulted, so no override could
  ever disambiguate it. `apply_flavor_selectors` now validates mutual exclusion once,
  after every selector has been applied, instead of unconditionally on the initial
  preference set. An unresolved conflict still fails closed. (#46)

- Fixed `litai cache publish` crashing with an uncaught `AttributeError` for every real
  accepted entry: `SourceCachePublicationService.publish` read
  `entry.source_tree_identity` directly, but only `StandardSourceAdmissionCacheEntry`
  exposed that as a top-level accessor — `AcceptedSourceCacheEntry` only carried it
  nested at `entry.derivation.source_tree_identity`. `AcceptedSourceCacheEntry` now
  exposes the same uniform `source_tree_identity` accessor its sibling type already
  had. (#63)

- Fixed a deadlock between `litai release check`'s declared-scope enforcement and the
  mandatory documentation-authority-review precondition: bumping the release version
  legitimately changes `literate.project.json` (in scope), which staled the separate
  documentation-authority marker (out of scope), so the release gate's own `litai test`/
  `litai build` invocation could never pass against a validly-scoped prepared commit.
  `ReleasePolicy` now accepts an optional `documentation_authority` path list;
  `litai release prepare` refreshes a declared, stale marker in the same pass as the
  version bump, and `litai release check`'s scope enforcement permits those paths.
  (#55)

- Added the contract/identity layer for canonical provider-neutral capability-based
  provider resolution: a deterministic resolver selects a sufficient preferred
  provider, validates exact Flavor overrides, falls back only after preferred
  insufficiency, and fails closed when no provider satisfies every requirement.
  Components now author named catalogs and policies in `component.md`; selected Flavors
  author exact overrides in `flavor.md`. `litai lock` resolves and reports the complete
  result and override provenance, while `litai plan` projects it from the admitted lock.
  Catalog/policy/selection provenance identity-binds into `ComponentLock` and every
  `ComponentGenerationKey`, so capability drift returns deterministically to a newly
  sufficient preferred provider. (#41)

- Fixed a source-cache candidate restored from an earlier, separate `litai test`
  process's accepted cache entry having no derivation cache key captured in the new
  process, which made the ordinary publish/revalidation step raise
  `source_generation.cache_key_unavailable` and turned every cross-process cache hit
  into a hard failure — defeating the source cache's point for sequential `litai test`
  invocations such as a release-gate script running one call per Component.
  `FilesystemStandardSourceRestorer.restore_prepared` now hands the exact key it used
  to look the entry up back to the runner via a new `record_restored_cache_key` method,
  so a later publish call in the same process can find it. (#106)

- Widened `component://literate-ai/literate-ai-overview` to declare both members of
  `literate-ai.document-pair`: the existing `presentation` (Google Slides deck) and a
  new `narrative` (comprehensive multi-page Google Doc), with both required to be
  realized whenever a publication is authorized. Documented the document-pair
  convention — both members, one shared factual ledger, README links near the top —
  in the general authoring skill for future Google Workspace/Microsoft 365 publishing.
  Actual generation of the narrative's real content is blocked on an organizational
  Codex spend-cap limit encountered while probing the `documents` plugin; that is
  recorded honestly in the authoring package rather than faked, and remains open.

- Fixed `scripts/wheel_smoke.py`'s installed-CLI assertions breaking whenever the
  invoking shell had `FORCE_COLOR` (or a similar variable) set: Python 3.13+'s
  argparse colorizes help output in that case even when stdout is not a tty, which
  broke every exact `"usage: litai "` prefix check. Subprocess calls into the
  installed CLI now default to a sanitized environment (color-forcing variables
  stripped, `NO_COLOR=1`) unless the caller passes one explicitly.

## 0.3.0 - 2026-08-15

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.3.0/README.md)

- Structured operation logging remains project/CLI configuration and no longer mutates
  the immutable published v1 workflow contract. Workflow normalization and runtime
  definitions again match the content-identity-protected schema.

- CodeGraph source indexing no longer treats `build`, `dist`, `out`, `target`, `obj`,
  `coverage`, and `.build` as ignored directory names when snapshotting a non-Git
  (generated) source tree. Those names are ambiguous build-artifact conventions that a
  generation skill can legitimately use for real generated source — the JavaScript
  sample's `source/build/bundle.js` and `source/build/clean.js` were previously omitted
  from the indexed snapshot while the caller's exact file manifest still declared them,
  so indexing failed closed with `source-index.codegraph-failed` and the `samples`
  release gate could never pass. Unambiguous dependency/tool caches (`node_modules`,
  `.venv`, `Pods`, `.cache`, ...) remain ignored.

- Standard worker bootstrap now installs the real wheel into a native isolated
  environment, preserving wheel data-file placement so installed Standard lifecycle
  resolution can attest package, policy, and schema authority. Linux and Windows
  workers also consume a separate digest-pinned CodeGraph 1.1.1 companion manifest,
  reject platform or runtime drift, and report capability plus executable identities;
  installed-wheel qualification executes the lifecycle through that worker-equivalent
  distribution and source-intelligence path.

- Locked-Component (`litai rebuild`) source generation now preserves an adapter's
  stable `.code` on an unexpected runner exception, matching the independently
  generatable (`litai generate`) path. Previously every unexpected exception in
  `component_generation_scheduling.py` collapsed to the opaque `runner-failed` code
  even when the raised exception already carried a specific, safe diagnostic code
  (for example a coding-CLI adapter's `coding_cli.unexpected_output`), discarding
  information a caller could otherwise use to tell failure classes apart.

- Standard SSH source revalidation now carries the accepted archive manifest through
  execution, so Windows no longer reports `execution.remote_source_mismatch` merely
  because it cannot reproduce POSIX executable mode bits. POSIX still reapplies and
  verifies canonical executable intent, while every host rehashes paths and content.
  Standard bootstrap now exports a target-specific binary wheelhouse and canonical
  manifest for the framework's complete runtime dependency closure. Workers verify every
  wheel digest, install only from that offline closure, verify installed RECORD content,
  and retain separate framework-distribution and dependency-closure identities through
  atomic activation. The legacy single-wheel path fails closed when dependencies exist.
  Built wheels now admit the complete nested project-template resource tree and retain
  the installed remote source guard used by Windows and POSIX worker launchers. Windows
  C++ discovery now initializes the vendor environment for the selected compiler's
  toolset version, preventing mismatched compiler and Standard Library headers.

- `_build` and `BUILD_DIR`/`generated/` are now the advisory default prefixes for
  fungible generated application source, not a mandatory cage for load-bearing project
  authority. Generated Component application source still belongs in the cache/`source/`
  tree; a coding CLI root Makefile as generated output remains rejected, while a
  self-modifying project's Makefile remains allowed project authority. Catalog and
  initialized-project template copies of `make-build-system` are byte-identical again.

- Authority graph: repository initialization, update, and reparent lineage resolution
  now use the canonical graph solver for deterministic ordering and shortest-cycle
  diagnostics before inherited authority is materialized. Inherited-catalog composition
  and provenance use the same graph closure instead of a parallel ancestry walk. Locked
  Component planning and Standard lifecycle scheduling also use canonical dependency
  layers with exact cycle paths.

- Added an inheritable MAC project-contract skill and `litai project mac-contract`
  command that deterministically projects `.mac/project.yaml` from one exact resolved
  CycloneDX BOM, with a compact identity sidecar and no parallel dependency scanner.

- Added global `litai -v` and `litai --verbose` diagnostics, with inherited,
  secret-redacted subprocess commands and bounded output on stderr while preserving
  stable command and JSON output on stdout.

- Standard generated-source admission now binds the component-orchestration request
  separately from each node's exact planned coding-CLI request. Deterministic source
  cache membership remains keyed by the planned request, while candidate provenance
  and worker continuation verify both identities. Multi-node generation no longer
  fails with `source_admission.cache_key_mismatch`, and swapped node evidence,
  orchestration drift, and transcript tampering still fail closed. Installed-wheel
  qualification now runs 12 generated nodes and 36 verifier tests through source-only
  admission, durable publication, and target-independent Linux/Windows restore, while
  proving a final receipt cannot claim downstream success before all node results exist.

- Added structured, secret-redacted operation and subprocess timing logs plus
  `litai profile` reports for build, test, generate, and rebuild workflows. Claude
  skill edits now invoke SkillSpector through a fail-closed hook: missing tooling
  and scanner failures are surfaced instead of silently bypassing admission.

- CI now actually exercises `pytest-xdist`/`pytest-randomly` parallel test execution:
  the Windows job's test step ran plain sequential `python -m unittest discover`,
  bypassing the new parallel-test configuration entirely and making it the workflow's
  long pole. It now runs `pytest` over the same `tests/unit`, `tests/conformance`, and
  `tests/test_package.py` closure so it benefits from `-n auto`. Also added a
  workflow-level `concurrency` group with `cancel-in-progress: true` so pushing new
  commits to a PR cancels its superseded in-flight run instead of leaving it to
  consume a runner slot to completion.

- Standard generated source can now be independently admitted before any target build.
  `litai generate --admit` executes verifier-owned source test commands, records the
  exact generation/cache/Flavor/skill/coding-CLI/framework identities, and publishes a
  source-only immutable cache member. `litai rebuild --from-accepted-source` requires
  one exact admitted member for every planned Component, starts at indexing/object
  construction, records source-admission identity in downstream lifecycle results, and
  fails with `source_cache.runtime_absent` instead of invoking a worker coding CLI.

- The README now provides a concise end-to-end setup path from installing `litai` and
  initializing a project through local hello build/test/run, private worker setup,
  explicit CPU/GPU requirements, capability probing, and optional cross-OS fan-out.

- OpenCode generation now probes the exact pinned executable's bounded
  `--pure run --help` surface before model egress and reports
  `coding_cli.incompatible` with upgrade guidance when required isolation or
  noninteractive options are unavailable, instead of misclassifying old command
  surfaces as a generic generation failure.

- README onboarding now gives one direct install/init/build/test/run path for the
  inherited hello application and a private worker configuration example for optional
  OS/CPU/GPU fan-out without implying that LitAI is a fleet scheduler.

- Locked generation now reproduces the current Component resolution plan from its one
  captured catalog, requires the exact persisted lock/audit pair to bind the effective
  pre-lock authority graph, and rechecks both plan and audit throughout generation
  preparation. Unselected catalog changes require a model-free re-lock without changing
  the selected derivation identity.

- Canonical repository graph identities no longer contain checkout paths, so exact
  graph-bound locks survive atomic staging, publication, and ordinary project moves.
  Initialization publishes lineage and inherited-template baseline evidence before it
  creates graph-bound starter locks.

- Project initialization now persists its already-resolved repository lineage before
  creating initial Component locks, and records its origin plus provisional framework
  baseline before that first graph-bound plan. Lock planning therefore observes the same
  root, inherited catalogs, and ownership selected by initialization; the finalized
  baseline is enriched only after derived qualification and documentation evidence is
  created.

- Repository catalog inheritance now excludes a Component's generated
  `component.lock.json` and target/host-specific resolution-audit files. Every descendant
  resolves and owns its own qualification evidence instead of importing an ancestor's
  machine and target decisions as authoring authority.

- Coding-CLI invocation unit coverage now isolates mocked coding processes from the
  real Linux Codex/AppArmor prerequisite check at the fixture boundary; dedicated
  selection tests continue to exercise the production host-policy guard.

- Standard filesystem rebuilds now preserve and emit the finalized receipt envelope,
  including the exact planned Component-lock set and lifecycle/cache identities, instead
  of discarding that authority when committing or writing a candidate.

- Bounded sample candidate replacement now treats the typed Swift generated-source
  rejection as attributable model output, matching the existing C++ repair path without
  admitting generic compiler or build failures.

- Standard native command projection now carries an observed compiler's exact
  environment into the isolated Python build driver. This preserves MSVC's captured
  `INCLUDE`, `LIB`, `LIBPATH`, and `PATH` authority instead of locating `cl.exe` and then
  silently dropping the SDK/linker closure at compile time. The exact environment is
  compressed into a bounded shell-free command token, avoiding Windows' per-argument
  limit without weakening command identity. Windows-only conformance fixtures now mock
  POSIX identity calls portably, report complete native/PowerShell failure diagnostics,
  and give the two-generation self-host replay an outer deadline longer than CodeGraph's
  own bounded command on slower hosted Windows filesystems.

- Remote Windows sample fan-out now uses the already-selected first compatible Python
  from `PATH` for source and guard hashing instead of depending on a PowerShell
  `Get-FileHash` command that is not present in every supported worker shell. SSH runner
  tests likewise invoke the active Python interpreter rather than assuming a
  `python3` command name.

- `litai init` now emits an explicit versioned prerequisite report for its active Python
  runtime, mandatory PATH-first or managed CodeGraph dependency, and conditional coding
  CLI. The root and inherited onboarding skills document CodeGraph's pinned, user-local
  installation path and keep optional Flavor toolchains out of eager bootstrap.

- Component/sample taxonomy now makes the portable hello demo's sole inheritance
  exception explicit in both framework and initialized-project authority; every other
  demo remains private while reusable building blocks remain under `components/`.
  Repository inheritance now excludes parent-local Component locks and resolution
  audits from inherited authority, allowing each descendant to resolve fresh evidence
  against its own complete repository graph while preserving specifications and
  acceptance assets.

- Repository catalog updates now recognize exact stale parent imports after a
  same-repository revision reparent, so the supported `reparent --apply` followed by
  `update --apply` sequence advances inherited bytes and provenance without treating
  them as local coordinate conflicts. Repository URL and project ID must both match;
  unrelated imports remain fail-closed. When a parent stops exporting an imported
  catalog item, update now removes it only if every surviving local file still equals
  the exact recorded provenance; one local divergence preserves the complete surviving
  item as local authority, and validation failure restores removed files, provenance,
  and lineage atomically.

- Contributor Node tooling now keeps Puppeteer's disposable browser cache beneath
  `OBJ_DIR` instead of reading or mutating host-global cache state.
- Installed-wheel qualification now verifies the complete Python, Make, pip-wheel, and
  host-OS starter Flavor authority selected by `litai init`.

- The inherited work-recording skill now routes strictly parent-owned improvements to a
  reviewable upstream contribution when Git access exists, retains them locally when it
  does not, and keeps downstream product recovery out of generic framework gates.

- Detailed roadmap documents now declare an enforced lifecycle state, a live owning
  queue item or program, and terminal evidence before completion or archival. The
  initialized work-recording skill and starter queue carry the same governance contract,
  preventing `docs/roadmap/` from becoming an ambiguous plan archive.

- Refreshed the exact self-hosting test-runner identity after expanding the sample and
  packaging authority closure, restoring version-authority agreement.

- Starter-project conformance now asserts the intentional default pip-wheel packaging
  Flavor alongside the selected language, OS, and build-system Flavors.

- Added non-publishing `litai package build` and `litai package verify` execution over
  accepted Standard lifecycle custody. The first executable providers create and
  independently verify deterministic pip wheels and portable Conan cache archives
  beneath `OBJ_DIR`; both retain the exact root Component specification, accepted
  artifact/SBOM tree, native package plan, and result evidence.

- Added opt-in `make samples-packages` conformance. It reuses each selected sample's
  accepted Standard lifecycle custody to construct and independently verify native pip
  wheels or Conan cache archives beneath `OBJ_DIR`, while ordinary sample execution
  remains package-construction free. User documentation, Mermaid flows, the checked-in
  PowerPoint, and the in-place native Google Slides deck now describe that live boundary.

- Added an exact deterministic wheel provider seam that validates materialized package
  inputs against `PackagePlan`, emits standards-valid wheel metadata and `RECORD`
  hashes, supports independent byte verification, and rejects changed or undeclared
  files before native package admission.

- Sample conformance no longer treats the historical acceptance-identity locks as a
  closed sample inventory, so new platform-pinned Components can define meaningful
  case names without weakening the original migration evidence.

- Parallel sample-runner conformance now constructs the required explicit host target
  contract, keeping platform pinning fail-closed without making synthetic fixtures
  depend on missing files.

- Added first-class multi-value packaging Flavors for pip wheels, Conan, apt,
  Homebrew, WinGet, and Chocolatey. Package Flavors carry exact host compatibility,
  use keyed composition so compatible formats can be selected together, and ship with
  initialized projects through a shared package-artifact skill. New Python projects
  default to `package.pip`; explicit compatible selections such as pip plus Conan lock
  independently, while apt/macOS and equivalent invalid target pairs fail before
  generation. `litai package plan` now emits a content-identified, read-only
  multi-provider declaration over the exact lock and specification/input closure.

- Preserve ordered subtractive Flavor selectors across local, POSIX SSH, and PowerShell
  sample fan-out by transporting each selector as one `--flavor=<selector>` argument.
  A leading `-` can no longer be misparsed as a new remote CLI option. Subtractive
  language selectors also narrow an explicitly authorized sample matrix without
  expanding its authority; removing every pinned language fails before generation.

- Framework coding-CLI generation and inverse model tasks now support OpenCode as an
  explicit or PATH-discovered provider, with exact model forwarding, provider-scoped
  authentication, a pure deny-by-default tool policy, detached generation workspaces,
  and honest non-sandbox isolation evidence.

- Multi-repository sample conformance now verifies every exact selected language
  variant instead of requiring the retired implicit Python/C++ default fanout.

- Full-stack sample conformance now resolves its pinned Rust and JavaScript roles from
  canonical Flavor coordinates instead of comparing them with retired short aliases.

- Standard sample and composed service-stack conformance now resolve lexical model
  identities through a bound model-selection adapter, restoring live sample execution
  after model selection became instance-configurable.

- Repository-DAG inheritance now carries declared workflow and routing catalogs in
  addition to Components, Flavors, and skills. Each workflow or routing document keeps
  exact per-file provenance and normal ancestor precedence, so inherited Components
  retain resolvable global generation authority during initialization and updates.

- Bind Windows native C++ compilation to the same platform-native MSVC family required
  by vanilla-worker bootstrap. Unless `CXX` explicitly overrides the choice, Windows no
  longer selects a MinGW `c++` launcher merely because that command name is present.
  The builder initializes the vendor x64 developer environment through `vcvars64.bat`,
  binds `INCLUDE`, `LIB`, `LIBPATH`, and `PATH` into the exact toolchain identity, and
  uses that environment for both real compilation and compiler-health canaries. This
  prevents content-addressed executables from silently acquiring unshipped
  `libgcc_s_seh-1.dll` and `libstdc++-6.dll` runtime dependencies. The hosted Windows
  gate now discovers and preflights Visual Studio's x64 `cl.exe` instead of installing
  MinGW and bypassing the platform default through `CXX=g++`. MSVC compilation also
  selects `/utf-8`, so UTF-8 generated source produces UTF-8 JSON at the host-execution
  boundary instead of locale-dependent Windows code-page bytes.
  Authorized Windows C++ execution also transports the exact JSON argument in its
  ASCII-escaped JSON form, avoiding the host active-code-page conversion imposed by a
  portable narrow `main(int, char**)` while preserving the authorized Unicode value.
  MSVC environment initialization redirects both vendor-setup streams away from the
  bounded wrapper pipes and gives all output readers one shared five-second EOF grace
  after the parent exits. Short-lived Visual Studio helpers may close inherited handles;
  persistent descendants still trigger process-tree termination and a closed failure.

- Reject unsupported `hdrs` attributes and workspace-root `includes = ["."]` exposure
  on generated rules_cc `cc_binary` and `cc_test` targets before source indexing, cache
  admission, dependency resolution, or Bazel analysis. Candidate replacement receives
  the exact stable diagnostic and message, while the Bazel skill and Flavor contract
  explicitly require package-relative private headers in `srcs` or shared headers owned
  by a `cc_library` dependency.

- Reject generated C++ Bazel graphs whose `genrule` output collides with the native
  `cc_binary` output before indexing, dependency resolution, or Bazel analysis. The
  Standard lifecycle consumes the native `//:run` output and generation receives the
  exact bounded replacement diagnostic. C++ parser lifetime findings are also eligible
  for the same bounded candidate replacement instead of terminating a recoverable
  generation attempt.

- Corrected vanilla Windows C++ bootstrap semantics for Bazel: MinGW no longer satisfies
  the compiler capability, MSVC is discovered through `PATH`, `vswhere`, or standard
  Visual Studio roots, and the official VCTools workload is selected when absent. Bazel
  temporary-tree teardown now uses the Win32 extended-length namespace so derived
  runfiles leaves beyond the classic path limit can be removed without weakening retry
  or lock failures. The MSVC `dumpbin /?` status `1100` is admitted only for its bounded
  version-binding probe; real image inspection remains strict-success-only.

- Added a bounded migration path for canonical projects created before repository-DAG
  evidence existed. An explicit `litai reparent` now plans their missing evidence as a
  typed legacy-root state, compare-and-swaps only while both lineage documents remain
  absent, and restores absence if validation fails. Partial, malformed, or concurrent
  evidence still fails closed, and `reparent none` materializes explicit root authority.

- Made ordinary `make clean` concurrency-safe for managed Python environments. It now
  removes transient object and artifact state while preserving
  `OBJ_DIR/python-envs/<session>`, so one agent cannot delete another agent's interpreter;
  `really-clean` remains the explicit exclusive reset.

- Closed Windows portability gaps found by the full gate: release transactions now
  restore exact original bytes and do not require POSIX `fchmod`; local repository
  parents recognize drive-letter paths; Bazel output admission no longer opens a fresh
  executable or zipapp merely to canonicalize its already-validated leaf; and portable
  tests compare native paths and line endings without weakening their contracts.
  Bazel output custody also retries only Windows sharing violations for a bounded
  6.35-second window when copying a freshly emitted regular file; persistent locks and
  every other copy failure still fail closed.

- Made installed-project qualification independent of private-network credentials by
  supplying the exact local checkout revision as its explicit repository parent. The
  product default still inherits the upstream encoded in the installed distribution.
  The upstream language and OS Flavor contracts now also admit the portable starter
  capability, so inherited catalogs can resolve the initial lock without falling back to
  bundled catalog definitions. Installed-project qualification scopes its lock check to
  the starter Component; upstream catalog entries remain available without being
  incorrectly re-qualified under the child's target.
  The starter now selects the same layered portable planning and implementation skills
  as live samples, with byte-identical bundled fallbacks for parentless/offline projects.
  Starter validation tests now assert unique required contracts and dependency order
  instead of hard-coding the complete evolving Component, Flavor, or skill inventory.
  The installed-distribution qualification gate passes with the complete inherited
  repository DAG and starter skill closure.
  Wheel qualification now supplies that same exact local checkout revision explicitly,
  so hosted runners do not require private-repository credentials after checkout
  authentication is deliberately removed, and scopes lock qualification to its starter
  Component rather than re-qualifying every inherited upstream sample.

- Added immutable lexical model scopes across `litai plan`, `build`, `test`,
  `generate`, and `rebuild`. A command-line `--model` is now an enclosing default;
  Component, selected-Flavor-role, and selected-skill declarations may override it for
  one bounded DAG task without leaking into siblings. Generation plans, cache keys,
  prompts, lifecycle evidence, and remote dispatch bind the exact resolution trace.
  Model-backed inverse translation applies the same immutable pipeline and
  Skill-invocation scopes independently to each language partition, rejects disagreeing
  selected skills before egress, and retains the binding in its journaled request.

- Added a project-owned `literate.release.json`, provider-neutral `release-project`
  skill, and `litai release plan|prepare|check|publish` phases to this framework and
  initialized projects. Policies declare canonical SemVer or PEP 440 authority,
  exact mirrors and gates, annotated/signing rules, Git remotes, and optional provider
  publication. Preparation validates before mutation and rolls back failed replacement;
  publication is explicitly authorized, non-forced, and safely retryable only when
  branch, tag, revision, policy, and provider state remain exact.

- Added executable command-worker routing for `litai build`, `litai test`, and
  `litai run`, including bounded application arguments/output, exact observed
  toolchain identities, and durable content-addressed artifact references whose
  authority is revalidated before execution. Artifact records retain the authoritative
  Component specification path separately from their short filesystem lookup key, so a
  later `run` reconstructs the same generation authority used by `build`. Installed-CLI
  CI qualification now exercises this deterministic command-worker lane without coding-
  agent credentials; the separate authenticated installed-project target retains live
  specification-to-source generation.

- Added complete repository-DAG inheritance. `litai init --from URL[#REVISION]`
  resolves every ancestor without executing repository code, composes Components,
  Flavors, and skills ancestor-first, and records exact revisions plus per-file
  provenance. `litai update --apply` now reconciles that lineage transactionally while
  preserving local conflicts and requiring `--adopt-added` for new authority. The new
  `litai reparent URL[#REVISION]|none` command plans and compare-and-swaps explicit
  parent changes; an explicit root makes update a typed no-op. Public schemas,
  installed-project smoke coverage, CLI help, onboarding skills, and architecture
  diagrams carry the same contract. Installed distributions use their embedded exact
  Git revision for default-parent resolution rather than drifting to the remote HEAD.

- Separate operational execution workers from generation targets: the new dispatch
  contracts use worker IDs and worker identities, while every worker binds one exact
  `target_profile` and declared OS/CPU/memory/GPU requirements. External dispatchers
  receive those requirements but retain all fleet matching and provisioning policy.
  The stable GPU qualifier carries explicit nullable minimum-count, minimum-memory,
  and capability fields, so omitted accelerator requirements remain unambiguous.
  Cross-platform fan-out now keeps those private worker definitions in
  `literate.workers.json`; `literate.test.json` references exact worker IDs and contains
  only sample, platform-Flavor, and source-transport selections.
  Lifecycle CLI parsing now keeps `--target` for generation profiles and uses
  `--worker` plus bounded `--worker-param NAME=VALUE` values for execution. The new
  standalone `litai test` follows the same current build-and-test lifecycle as `build`.
  Local and SSH lifecycle lanes now share typed exact-worker adapter seams with the
  command dispatcher, and durable artifact exports bind both worker identity and target
  profile before `run` may consume them. The built-in SSH lane now captures a
  deterministic identity-bound authored-source archive, invokes the installed worker
  receiver, drives the existing lifecycle in an isolated remote runtime, persists only
  accepted artifacts and exact execution commands in a worker-local CAS, and makes
  `run` consume that same digest. Bounded typed receiver failures retain their stable
  code and message without exposing arbitrary remote diagnostics. An installed derived
  project has passed live `build`, `test`, and known-output `run` over SSH on Ubuntu
  26.04; Ubuntu 24.04 correctly fails closed when host AppArmor policy prevents the
  coding CLI's workspace-write sandbox.
- Admit identity-bound local asset metadata into bounded Component generation context;
  raw asset bytes remain excluded while the existing forbidden-authority boundary stays
  fail closed.
- Carry one exact CAS-admitted authored-asset set through Standard rebuild planning and
  source execution, materialize those exact bytes into the registered source workspace,
  and retain stable trusted-runner error codes instead of obscuring custody failures as
  generic `runner-failed` results.
- Canonicalized built-in language, build-system, operating-system, and Swift
  realization Flavor coordinates as `lang-*`, `build-*`, `os-*`, and
  `toolchain-*`. New projects default to
  `flavor://literate-ai/lang-python`, `flavor://literate-ai/build-make`, and the
  current host OS. Unpinned samples now run only that bounded tuple; explicit
  full-coordinate wildcards opt into the language/build/OS Cartesian fleet
  matrix while preserving exact tuple-bound checkpoints and reusable caches.
- Added portable Swift generation with distinct Apple, Linux, and Windows toolchain
  realization Flavors, pre-generation host probes, and platform-specific mitigation.
  Added exactly-one alternative Flavor co-requisites plus short, axis-prefixed,
  axis-qualified, and canonical-coordinate selector forms. `litai init --flavor
  flavor://literate-ai/lang-swift` now selects the matching host realization and
  incompatible combinations fail during lock planning.
- Refreshed and republished the maintained 22-slide overview from current repository
  evidence: the live language/build/OS matrix, real end-to-end samples, arbitrary
  Component DAGs, the `litai` lifecycle surface, and checkpointed cross-platform fan-out.
  Removed elapsed-development-time and retired predecessor-product claims.
- Made document authoring connector-independent by default. Local editable artifacts,
  reproducible packages, and acceptance evidence require no proprietary MCP; Google and
  Microsoft documentation Flavors now own their optional tool discovery, authorized
  installation guidance, login diagnosis, service publication, and read-back checks.
- Resolve `FlavorDefinition.requires` as selected-only Component composition authority.
  Exact locked Flavor/requirement bindings now extend the Component DAG recursively,
  emit ordinary phase-specific edges, reject missing or ambiguous providers and ID
  collisions, and leave existing lock bytes unchanged when no selected Flavor declares
  a requirement.
- Require a healthy current project-level CodeGraph before `litai build`, `litai run`,
  or `litai rebuild` can invoke a coding agent, compiler, or executable. Canonical init
  no longer exposes a no-index provider, the lifecycle invariant remains independent of
  softer validation-stage preferences, and exact project-index evidence is carried in
  lifecycle results separately from generated-source evidence.
- Make `litai version check --project` understand installed Standard lifecycle bindings
  through their exact distribution and policy resolver instead of assuming every project
  declares an external driver implementation closure.
- Reuse one managed `PYTHON_ENV` across recursive release-gate Make invocations, so a
  single release session does not create and reinstall a fresh virtual environment for
  every gate while parallel sessions remain isolated beneath `_build/python-envs`.
- Direct Python bytecode produced by repository checks into `_build/pycache` so test
  compilation cannot pollute authored package trees, lifecycle identities, or CodeGraph.
- Preserve Windows `SystemDrive` across the scrubbed coding-CLI subprocess boundary, so
  tools cannot mistake the unresolved `%SystemDrive%` token for a relative output path.
- Keep Bazel's temporary projection name short enough for deeply nested rules-python
  runfiles to remain below the classic Windows path limit during fail-closed cleanup,
  and clear Bazel's read-only output bit without suppressing active locks or other
  removal failures. Genuine Windows directory-entry latency receives a separately
  bounded approximately 25-second retry budget before the cleanup still fails hard.
  Bazel analysis and build now use its platform-native runfiles policy instead of
  forcing full runfiles trees that the self-contained artifact contract cannot consume.
- Compact the build-result cache to `t/<full-target-digest>/{a,r,s}` while retaining the
  complete readable platform namespace in evidence, preventing redundant path labels
  from crossing classic Windows limits without truncating any identity.
- Shorten CodeGraph's disposable frozen-database filename while retaining the canonical
  `.codegraph/codegraph.db` path and exact snapshot digest.
- Made POSIX remote workers prefer a valid Python 3.11+ from noninteractive `PATH`, then
  probe bounded Homebrew and `/usr/local` locations before reporting it missing, so a
  system Python 3.9 cannot conceal an installed supported interpreter on macOS.
- Preserve package-manager launcher paths in host-bootstrap evidence, so symlinked Codex
  and CodeGraph commands remain callable after their discovered directories are added to
  a remote worker's `PATH`.
- Detect the Microsoft VC++ 14 runtime as a distinct vanilla-Windows prerequisite and
  install `vcredist140` only when Bazel's required runtime DLL set is incomplete.

- Preserve outer-finalized test-receipt envelopes when promoting rebuild evidence, so
  currentness checks bind the exact dynamically planned Component-lock set instead of
  requiring ephemeral locks to be checked into the authored project tree.

- Revised COMPOSE-001 to a provenance DAG architecture: every `litai catalog copy`
  records the full transitive ancestor chain back to the literate-ai root, and DAG
  cycle detection is a hard gate before any copy. `.literate/initialization-origin.json`
  (written by every `litai init`) is the root edge; `.literate/imports.json` accumulates
  additional edges. A new `litai catalog graph` command renders the DAG. Schema bumped
  to `literate-ai/catalog-imports@2`.

- Regenerated and republished the maintained Literate-AI overview in place as a verified
  22-slide native Google presentation. Presentation skills now acquire a fresh Google API
  bearer token with `gcloud auth print-access-token` for an explicitly authorized Docs or
  Slides URL and forbid persisting that credential.

- Made OpenSpec, Mermaid documentation, and CodeGraph synchronization gates stage the
  repository-pinned Node tool closure before execution, including clean release runs
  with an empty `_build` directory.

- Reject generated Bazel Rust targets before source indexing or cache admission when
  their declared inputs do not provably contain every source reachable through Rust
  `mod` and `#[path]` edges.

- Added `flavor://literate-ai/build-make` (`flavors/make/`, `make-build-system` skill) and
  established smart init defaults: `litai init` with no `--flavor` flags now produces
  the canonical Python, Make, and host-OS coordinates instead of an error. Explicit
  `--flavor` values override the relevant axis
  (`--flavor flavor://literate-ai/lang-javascript` drops the Python default;
  `--flavor flavor://literate-ai/build-bazel` drops the Make default). The host OS is
  always auto-detected from
  `sys.platform`. Unknown explicit flavors still fail with a known-selector diagnostic.
  Changed literate-ai's own `default_flavor_selectors` from
  `+flavor://literate-ai/build-bazel` to `+flavor://literate-ai/build-make`
  because the framework builds with Make; the qualification samples continue to
  explicitly select `+flavor://literate-ai/build-bazel` per Component as needed, and
  the conformance harness now carries that exact build selection instead of inheriting
  the project default.
- Recorded COMPOSE-001: selective Flavor/skill/Component extraction between literate-ai
  projects (`litai catalog copy`, `litai init --from`, `litai update --import`), with
  `.literate/imports.json` provenance and pre-copy source validation.

- Made source-to-spec project promotion honor explicit initialization shape: it now
  bootstraps the selected standard Flavors, host OS, and removable Bazel preference in
  empty-project mode instead of relying on hidden init defaults or retaining unrelated
  tutorial/document-service Components.

- Corrected Python repair checkpoints to record skips and expected failures, reconcile
  schema-v1 checkpoints that omitted skips, and bind schema-v2 successes to per-test-file
  identities. Adding or repairing one test now preserves unrelated provisional
  successes while still requiring a final from-zero release run.

- Made build-cache cleanup race tests hermetic under release-level `BUILD_DIR` and
  `OBJ_DIR` overrides, so they exercise their marked temporary cache roots without ever
  targeting the repository's shared object directory.

- Added compact, Git-ignored fail-fast checkpoints to repository and initialized-project
  test runners. Repaired runs resume exact provisional successes, then reset and require
  one authoritative from-zero pass before their results can qualify a release.

- Recorded INIT-002 and INIT-003: `litai init` must require explicit Flavor/project-type
  declarations before scaffolding (no silent defaults), and `litai init --convert` must
  perform a git-aware, scan-driven in-place adoption of existing repositories. Both
  requirements surfaced from a domain-specific evaluation (AI-to-OpenSCAD-to-STL) that
  exposed silent wrong defaults, template noise, and blocked recovery from partial inits.

- Made scoped `litai init help` name the complete `litai init --convert` invocation so
  the adoption workflow is discoverable from either supported help-verb position.

- Exposed deliberate runtime-to-project source-cache publication as a typed application
  service and filesystem project adapter shared by `litai cache publish` and product
  UIs, preserving exact entry identities, detached intelligence, idempotent replay, and
  the rule that committed generated source remains acceptance-untrusted.
- Preserved schema-v2 source-cache write authority in Standard rebuilds: only the
  configured `write_target_id` is opened writable, while every ordered read target
  remains read-only and an absent read-only target is not created.
- Aligned this repository with its own generic and Python layout skills: moved the
  in-tree PEP 517 backend under `tools/build_backend`, colocated the maintained slide
  deck with its authoring package, staged Node tooling beneath disposable `_build`, and
  added a gate against generated dependency/build state in current or historical Git.
- Isolated framework-managed Python environments beneath
  `_build/python-envs/<session>` so parallel agents cannot replace a shared root
  `.venv`; cache cleanup now runs from the system interpreter and can safely remove the
  complete object tree, including its managed environment.
- Consolidated disposable objects, executables, package staging, and matrix reports
  beneath the root `_build/` boundary; Git, CodeGraph, source custody, remote archives,
  and initialized projects exclude it, while `clean` removes it without touching the
  separate accepted-source cache in `generated/`.
- Packaged complete Python, JavaScript, Rust, and C++ language Flavor closures in every
  initialized project, including exact generation skills, specifications, toolchain
  constraints where applicable, and typed Standard command profiles, so promoted
  projects can regenerate in their reviewed implementation language.
- Derived Standard host-tool authority from the exact selected build, compiler,
  runtime, and phase-command closure, avoiding discovery or admission of an unused
  Python lifecycle driver for Bazel-built JavaScript applications.
- Completed an installed-wheel JavaScript source-to-specification round trip with
  semantic equivalence across all required surfaces, including Unicode code-point
  ordering, followed by two independent clean regenerations, Bazel builds, generated
  tests, runtime probes, and verifier-owned acceptance cases.
- Bound every promoted qualification case to a verifier-owned expected result and
  supplied that contract only to Standard independent acceptance, so a regenerated
  application can no longer fail for lack of an oracle or appoint its generated tests
  as the oracle. Standard parity now runs from the profile's safe native generated root
  rather than its outer custody workspace. Unreleased legacy profiles without expected
  outcomes now fail closed.
- Kept generated and repository test exports as inverse-translation evidence without
  misclassifying their classes, functions, or methods as required product surfaces, and
  strengthened the Python inverse skill to recover missing-required-field failures from
  direct mapping access.
- Preserved canonical language/platform command profiles and toolchain constraints when
  inverse Flavor proposals are promoted, rebound selected operational Flavors to the
  recovered graph before locking, and made composed live generation create its exact
  lock in a disposable project before model egress. Composed inverse qualification now
  selects the exact root source tree from per-Component custody instead of assuming a
  flattened output directory.
- Made user-directed planning an intrinsic Agent Skill and durable Markdown queue in
  the framework and every initialized project; `litai init` also preserves harmless Git
  bootstrap state and introduces ignored, user-owned cross-platform test-matrix routing.
- Added a cross-platform `detect-before-install` Agent Skill and worker bootstrap report
  for vanilla macOS, Linux, and Windows hosts; workers install only missing sample
  prerequisites through the native package manager.
- Made Windows Bazel discovery export Git-for-Windows `bash.exe` as `BAZEL_SH` and use
  batch mode so analysis and cleanup do not depend on a persistent locked server JVM.
- Made `samples/` a specification-and-metadata-only catalog, moved framework runners to
  `scripts/` and conformance support/fixtures to `tests/`, and added a gate that rejects
  implementation source or bytecode beneath the sample catalog.
- Added an explicit Windows-VM Codex mode that combines
  `--sandbox danger-full-access` with mandatory `--ask-for-approval never`; ordinary
  hosts retain the workspace-write sandbox and non-Windows full access fails closed.
- Added one validated `LITERATE_AI_SCHEMA_CATALOG_ROOT` contract for embedded catalogs
  and source/editable catalog discovery, so persisted source-to-specification bundles
  review against the same complete schema snapshot without wheel-layout assumptions.
- Made all 14 forward samples complete specification-generated applications with
  portable Python, C++, Rust, JavaScript, and full-stack Rust/JavaScript implementations,
  Linux/macOS/Windows Flavors, guarded native build and execution, and exact known-output
  checks across 25 host recipes.
- Added coding-CLI generation through Codex, Claude, or Cursor Agent with deterministic
  `CODING_CLI`/`PATH` selection and provider-correct model arguments.
- Added exact specification-to-source skill manifests, dependency identity pins,
  content-pinned workflow and routing compilation, and explicit host-execution
  authorization at the process boundary.
- Added the canonical project taxonomy, provider-neutral root `SKILL.md`, thin agent
  shims, public project/skill schemas, and `litai init`, `litai project validate`,
  and `litai plan` commands.
- Added `litai rebuild` as the full-SDLC front door, including current-test regeneration,
  source-cache selection/publication, CodeGraph sidecars, pre-build dependency admission,
  authorized native builds, independent acceptance, and compact Git test receipts.
- Required canonical CycloneDX 1.7 source and resolved SBOMs containing the complete
  Literate-AI-managed Component/repository graph plus exact package, toolchain, runtime,
  and binary dependency evidence; resolved graphs must preserve and bind their source
  graph before tests may run.
- Kept generated application source and build artifacts outside the repository; sample
  validation now rejects retained generated Component source.
- Added explicit-egress, CodeGraph-and-coding-agent source-to-specification translators
  for Python, C++, Rust, and JavaScript/TypeScript, complete versioned model-call
  journals, and an operational three-provider clean-regeneration/parity qualification
  service with fresh host build/run conformance for all four language toolchains;
  exact skills now fail before model egress and clean-run minima apply per target.

## 0.1.1 - 2026-08-02

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.1.1/README.md)

- Added provider-neutral typed contracts and a fail-closed application bridge for
  independently migrating all nine Component lifecycle seams.
- Bound lifecycle requests and results to the exact framework release, canonical
  semantic payload identity, and original wire-byte digest.
- Added read-only shadow enforcement, immutable downstream comparison evidence, and
  reversible framework-authority conformance coverage.
- Added downstream OVA evidence for exact Flavor policy, clean-cache signed and
  classified self-hosting, stable two-generation identities, rollback, and a real
  sandboxed macOS Granian launch against the local framework checkout.
- Added strict SemVer 2.0 domain versions (separate from the PEP 440 distribution),
  exact `ComponentRevisionRef` and `VersionedContentRef` contracts, multi-revision
  Component/model/skill resolution, and exact profile/Flavor/model routing locks.
- Upgraded bundle and publication manifests to bind coordinate, semantic version, and
  immutable revision; imports now require the expected Component revision and reject
  mismatches before transfer.
- Added deterministic compatibility readers that reject future schemas and fail closed
  when legacy documents lack enough information for an unambiguous exact migration.
- Added an evidence-bound final-cutover manifest that proves framework write ownership,
  downstream duplicate removal, retained compatibility reads, and rollback rehearsal
  independently for every lifecycle seam.
- Recorded the repository owner's explicit Phase 2 cutover direction as a visible risk
  acceptance, not as evidence that an elapsed production observation window occurred.

This stable release makes Literate AI the canonical owner of provider-neutral Component
versioning and lifecycle contracts. Downstream products retain their product policy and
read-only compatibility adapters. The production observation window was not completed;
the final report preserves that fact and the repository owner's explicit direction to
complete the cutover without it.

## 0.1.0a1 - 2026-08-02

[README.md](https://github.com/NVIDIA-dev/literate-ai/blob/v0.1.0a1/README.md)

- Added the software-neutral Component, Flavor, source, intelligence, workflow, model,
  security, artifact, publication, settings, and source-to-specification contracts.
- Added deterministic composition, Flavor resolution, content-addressed storage,
  append-only events, atomic workspace acceptance, and filesystem publication.
- Added exact Git/local-source, CodeGraph, OpenSpec, OpenAI-compatible Responses API,
  multi-model portfolio, guarded Python build, and local lifecycle adapters.
- Added read-only OVA compatibility readers and semantic shadow comparison.
- Added six packaged source-to-specification skills and an executable sample/conformance
  ladder, including target Flavor and security-policy cases.
- Added executed two-generation literate-ai self-hosting through the real generation,
  validation, classification, authorization, build, workspace, and event lifecycle.
- Isolated the pinned Node.js OpenSpec contributor tool from the zero-runtime-dependency
  Python distribution.

This alpha proves bounded offline self-hosting with an exact-snapshot structured model
provider. It does not claim a universally hardened build sandbox, general semantic
rewriting by an arbitrary remote model, or completion of OVA's two-release migration
observation period. Separately authorized dynamic observation has concrete fail-closed
`sandbox-exec` and `bwrap` adapters; the Python build adapter remains authorization-gated
but is not a universally hardened operating-system sandbox.

- [2026-12-19T04:34:23Z] Preserve layout migration compatibility with tracked skill mixins and verify symlink rejection on Windows. (task:01a28c8a, by:Software Engineer/software_engineer)
- [2026-12-19T05:00:38Z] Preserve inherited-project update compatibility when planning tracked skill mixins. (task:01a28c8a, by:Software Engineer/software_engineer)
- [2026-12-20T13:25:00Z] Embed exact distribution provenance without checkout mutations and gate the macOS Python 3.14 smoke cell on preflight. (task:01a291a5, by:Software Engineer/software_engineer)
- [2026-12-20T17:30:02Z] Defer CLI imports, restore targeted test selection, expand Tier-3 shards, and reuse verified release artifacts. (task:01a2947c, by:Software Engineer/software_engineer)
- [2026-12-21T06:24:35Z] Separate macOS CI gates, refresh Windows test deadlines, and balance the two authored diamond E2E tests. (task:01a29739, by:Software Engineer/software_engineer)
- [2026-12-26T17:11:23Z] Record the v1.5.5 maintenance goal for the Darwin retained-root repair (task:01a2b352, by:Software Engineer/software_engineer)
- [2026-12-26T18:43:44Z] Apply the audited documentation lock to the 1.5.5 maintenance scope (task:01a2b352, by:Software Engineer/software_engineer)
- [2026-12-30T01:54:37Z] Retry transient Windows release-manifest replacement failures during concurrent qualification. (task:01a2b352, by:Software Engineer/software_engineer)
- **De-flake pure-flake suites and close top 10 TCB/CORE runtime coverage gaps (`TEST-EFFICACY-006`):** Stabilize deterministic timestamps, ambient environment isolation, resolved temporary roots, nested worker counts, and timeout budgets across `tests/smoke/test_remote_standard_toolchains.py`, `tests/critical/test_retained_receiver_planning.py`, `tests/critical/test_retained_project_execution.py`, `tests/smoke/test_cli_retained_cargo_v2.py`, and `tests/smoke/test_test_impact.py`; add fast deterministic contract suite `tests/critical/test_tcb_core_runtime_contracts.py` (15 tests in <1s) covering `cli/retained_unit_execution.py`, `adapters/lifecycle/local.py`, `cli/execution_workers.py`, `adapters/dependencies/python_install.py`, `cli/retained_unit_verification.py`, `application/receipt_evidence_matrix.py`, `application/receipt_evidence_pipeline.py`, `adapters/lifecycle/standard_mix.py`, `adapters/lifecycle/standard_local_service_acceptance.py`, and `adapters/lifecycle/standard_python.py`.
- **Tier heavyweight zero-bug-signal test modules behind `litai test-impact` and nightly full matrix (`TEST-EFFICACY-005`):** Add `.github/ci-test-tiers.json` classifying 58 heavyweight (>=5 min 3P) test modules behind fail-closed `litai test-impact` on routine PRs (`src/literate_ai/test_impact.py`, `scripts/select_ci_profile.py`, `.github/workflows/ci.yml`, `Makefile` `PYTHON_TEST_TIER=full|impact` with `LITAI_RELEASE_GATE=1` forced `full`), upgrade scheduled CI full-matrix qualification to nightly (`0 7 * * *`), document override flags in `docs/user/troubleshooting.md`, and enforce policy via `tests/critical/test_test_tier_manifest.py`.
- **Consolidate redundant `action_link` and `project_layout` test modules (`TEST-EFFICACY-004`):** Merge 14 redundant critical test modules (all 6 `test_action_link*.py` suites and 9 overlapping `test_project_layout*.py` suites) into 7 shared-fixture sibling suites while retaining all distinct assertions/error codes and pruning removed entries from `.github/ci-{,macos-}module-durations.json`.
- **Enforce 100% `litai/` containment for adopted and derived projects (`PROJECT-LAYOUT-002`):** Enforce complete `litai/` containment with provenance-gated root ownership, contained retained-python bridge path resolution, and skipping root `.literate/` cleanup on native-profile layouts.
- **Reuse `QUALIFIED_WHEEL_MANIFEST` across wheel-building E2E modules (`TEST-EFFICACY-003`):** Add `tests/support/qualified_wheel_fixture.py` (`tests/smoke/test_qualified_wheel_fixture.py`) honoring `QUALIFIED_WHEEL_MANIFEST` via fail-closed `staged_qualified_wheel` verification with a content-addressed, cross-process-locked session wheel cache fallback; migrate `test_project_layout_wheel_qualification.py`, `test_perf_telemetry_wheel.py`, `test_worker_lease_reconciliation_wheel.py`, and `test_retained_relocation_installed.py`; and order `wheel-check` before `python-check` in `Makefile` `RELEASE_GATES` while forwarding `QUALIFIED_WHEEL_MANIFEST` into `python-check`.
- **Native macOS Xcode selection qualification (`RETAINED-DARWIN-SELECTION-001`, `#770`):** Add unmocked native macOS test `test_native_darwin_xcode_selection_ignores_conflicting_caller_developer_dir` in `tests/critical/test_retained_project_dependencies.py` qualifying retained Darwin Mach-O dependency inspection against live `/Applications/Xcode.app/Contents/Developer` and `/Library/Developer/CommandLineTools` installations under conflicting caller `DEVELOPER_DIR` and `DYLD_INSERT_LIBRARIES`, including invalid retained-selection fail-closed refusal and native script refusal.
- **Share and cache authored diamond qualification fixture (`TEST-EFFICACY-002`):** Add a content-addressed, cross-process-locked session cache (`tests/support/authored_diamond_cache.py`, `tests/smoke/test_authored_diamond_cache.py`) with fail-closed SHA-256/`plan_identity` verification and deterministic `stable_model_free_path` projection so `tests/critical/test_authored_diamond_qualification_e2e.py` and `tests/critical/test_authored_diamond_retained_admit_e2e.py` reuse the verified qualified diamond archive across runs while preserving independent per-test scratch copies and all custody/refusal assertions.
- **Eliminate POSIX `unittest` discovery blind spot (`TEST-EFFICACY-001`):** Convert all 7 pytest-only top-level function test modules (`tests/critical/test_node_sdk_composition.py`, `tests/smoke/test_skill_mixins.py`, `tests/e2e/test_cli_generate_sibling_reuse.py`, `tests/e2e/test_node_sdk_composition_e2e.py`, `tests/smoke/test_html_site.py`, `tests/smoke/test_documentation_changed_files.py`, `tests/smoke/test_node_sdk_composition_contracts.py`) to `unittest.TestCase` so `make python-check` discovers and executes them on POSIX as well as Windows, and add an AST structural enforcer (`tests/critical/test_unittest_discovery_hygiene.py`) that rejects top-level `test_*` functions or modules without a `unittest.TestCase` subclass / `load_tests` hook.
- **Pi Coding Agent support (`#766`):** Add Pi Coding Agent (`pi`) for local generation and structured tasks, trying `pi` last in default discovery while excluding unlisted harnesses from explicit CLI priority lists, and document interactive `/login` guidance.
- **Incremental retained-project manifest authoring (`#768`):** Add reviewed incremental retained-project authoring (`src/literate_ai/adapters/retained_project_authoring.py`) backed by Linux fs-verity measurements so narrow edits reuse immutable unchanged files without restreaming the full tree.
- **Bound installed Darwin toolchain & Xcode selection (`#770`, `#771`):** Bind reviewed Darwin Xcode tools, effective SDK inputs, and sealed in-build Make bootstrap executables in retained command and lifecycle receipts (`src/literate_ai/contracts/retained_darwin_toolchain.py`, `src/literate_ai/adapters/retained_darwin_toolchain.py`), and align retained Darwin dependency inspection with the action Xcode selection.
- When Darwin reports a different device for `/`, retained input verification rechecks the exact identity of the first named ancestor through the current path ([#764](https://github.com/jordanhubbard/literate-ai/issues/764)).
- **Longitudinal SDLC performance telemetry and scope-normalized attribution (`PERF-TELEMETRY-001`, ADR 0089):** Register strict Draft 2020-12 contracts in `schemas/v2/sdlc-performance-ledger.schema.json` (`project-scope-snapshot@1`, `sdlc-performance-record@1`, `sdlc-release-performance-snapshot@1`, `sdlc-performance-diff@1`, `urn:literate-ai:schema:v2:html-performance-longitudinal`); implement Tier 1 project-keyed append-only custody (`<LITAI_STATE_DIR>/projects/<project_id>/perf-ledger.ndjson` via `UserPaths`, surviving `OBJ_DIR` cleans and worktree switches with fail-soft symlink/overlap refusal and bounded deterministic scope census in `src/literate_ai/perf_ledger.py`); extend `PerformanceRecorder` with optional attribution buckets, cache counters, and read-only `ActionNodeReceiptBoundary` / `evidence_timing` / ADR 0059 `worker_telemetry` projections; add pure deterministic scope-normalized four-bucket attribution & fail-closed comparability analysis (`src/literate_ai/perf_analysis.py`), `litai perf diff|trend|explain|snapshot` CLI commands with strict Tier 2 zero-leakage sanitization, and an offline inline-SVG HTML longitudinal scorecard (`performance-longitudinal/longitudinal`; `tests/critical/test_perf_telemetry_001.py`, `tests/e2e/test_perf_telemetry_wheel.py`).
- **Standalone real-time `_build/index.html` observability web application (`OBSERVE-SITE-001`, ADR 0091):** Add `litai render site` (`make site`) and `src/literate_ai/adapters/html_site{,_data,_app}.py` publishing a zero-CDN, zero-server standalone SPA at `<OBJ_DIR>/index.html` with atomic JSONP shards under `<OBJ_DIR>/site/data/*.js` (`state`, `authority`, `modules`, `cache`, `runs`, `perf`, `events`) that work directly over `file://`. Visualize every project object across 7 views (`Overview`, custom Canvas 2D `Graph`, `Modules & Tree` with O(E) bitset transitive test blast-radius hotspots, `Build & Test Cache` with `TestPinCache`/locks/verification/artifacts, `Performance & Bottlenecks` with ADR 0089 attribution & continuous release-build bottleneck assessment, `Live Activity`, and sortable/exportable `Catalog Table`), composable URL-hash filters, persistent object inspector drawer, and fail-soft real-time mutation hooks on CLI commands, `PerformanceRecorder`, and `TestPinCache` (`LITAI_LIVE_SITE=0` opt-out). Upgrade `skills/agent/render-html-observability/SKILL.md` (and `project_template` mirror) into the super HTML observability skill and include `.literate/skill-mixins.json` in `html_staleness`.
- **Native Windows 11 ARM64 host qualification (`HOST-WINARM-001`, `#43`):** Pin `cryptography==51.0.1` (`win_arm64` wheels), mask transient Windows demand-paged hydration attributes (`FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`) during PE custody checks in `src/literate_ai/bootstrap/windows_images.py` (strictly preserving `FILE_ATTRIBUTE_REPARSE_POINT` and all structural attribute/inode checks), route non-captured package-manager install `stdout` to `stderr` in `skills/agent/detect-before-install/scripts/bootstrap.py` so `host-bootstrap-report@2` emits pure JSON, bootstrap WinGet on `windows-11-arm`, and verify full non-editable `--only-binary=:all:` `1.6.0` wheel host qualification and signed native ARM64 MSVC C++ compilation/execution (`verification/host-winarm-001-live-1.6.0.json`, GitHub Actions run `51855213055`).
- **Live FreeBSD 15.1 hardware qualification for retained unit packaging, scale limits, and disposable SSH workers (`RETAINED-UNIT-PACKAGE-001`, `RETAINED-SCALE-LIMITS-001`, `WORKER-001`):** Fix FreeBSD `NativeTarToolBinding.discover()` and FreeBSD/fork test portability (`387bbe401`), and verify non-editable `1.6.0` wheel execution on FreeBSD 15.1-RELEASE-p8 amd64 covering live SSH `pkg-static 2.9.4` multi-unit PACKAGE transport with native reopen and corrupted-archive refusal, 1,101-file default-1024 and exact-bound scale refusals, and disposable FreeBSD SSH worker provisioning, idempotent replay, and workspace cleanup (`verification/retained-unit-package-freebsd-1.6.0.json`, `verification/retained-scale-freebsd-1.6.0.json`, `verification/worker-001-live-disposable-freebsd-1.6.0.json`, GitHub Actions run `51748024050`).
- **Release-creation performance & macOS smoke portability:** Reuse a single built wheel across `RELEASE_GATES` and `scripts/wheel_smoke.py` (eliminating duplicate ~833s wheel-smoke rebuilds), reuse the managed Python environment via `LITAI_SESSION_ID`, restore LPT `.test_durations`, and resolve macOS `/var` symlinked temporary runtime directories in `scripts/installed_project_smoke.py`.
- **Installed wheel and CI scope (#732):** Ship the documentation impact map in the wheel so installed project initialization succeeds, and retain FreeBSD ACL qualification when the compared workflow revisions are identical.
- [2026-12-19T16:26:38Z] Enable Windows Git long paths for lineage fetches and allow 60 seconds for orchestration fixture Git commands. (task:01a28f1d, by:Software Engineer/software_engineer)
- [2026-12-19T17:29:08Z] Land ADR 0091 standalone observability and preserve previews, verification, and bottleneck inputs across live updates. (task:01a28f56, by:Software Engineer/software_engineer)
- [2026-12-20T04:12:52Z] Reconcile ADR 0091 observability with main's portable locking and adoption guard. (task:01a28f56, by:Software Engineer/software_engineer)
- [2026-12-20T22:36:32Z] Resolve the public Rust harness fixture and verification receipts against the project framework root. (task:01a29595, by:Software Engineer/software_engineer)
- [2026-12-21T01:38:55Z] Balance Windows and macOS Python 3.11 CI shards using v1.5.4 timing seeds, including 6,167 Windows tests and 971 macOS modules verified against release artifacts. (task:01a2963d, by:Software Engineer/software_engineer)
- [2026-12-21T19:49:42Z] Record release-check performance from completed evidence, correct telemetry projections, serialize ledger rotation, and isolate installed-wheel qualification (task:01a299fe, by:Software Engineer/software_engineer)
- [2026-12-24T12:07:11Z] Run worker alignment and retained Cargo tests on FreeBSD, and refresh the documentation dependency blocking CI. (task:01a2a79a, by:Software Engineer/software_engineer)
- [2026-12-24T13:21:34Z] Match the FreeBSD Rust runtime test probe to default custody accounting for symlink aliases. (task:01a2a79a, by:Software Engineer/software_engineer)
- [2026-12-25T06:01:48Z] Reconcile the vteam work branch with main and refresh the merged documentation authority. (task:01a2abc6, by:Software Engineer/software_engineer)
- [2026-12-25T06:13:09Z] Reuse the qualified release wheel across installed checks and artifact staging, restore release test scheduling, and add Windows ARM64 and FreeBSD qualification. (task:01a2abc7, by:Software Engineer/software_engineer)
- [2026-12-25T07:49:10Z] Fix isolated Windows ARM64 bootstrap discovery and bind the native FreeBSD bsdtar executable in 1.6.0 qualification. (task:01a2ac2a, by:Software Engineer/software_engineer)
- [2026-12-25T08:07:57Z] Resolve the installed-project smoke runtime directory before preparing release output on macOS. (task:01a2ac3a, by:Software Engineer/software_engineer)
- [2026-12-25T17:22:27Z] Fix native-child lifecycle tests on FreeBSD and legacy update tests in fork checkouts. (task:01a2ae37, by:Software Engineer/software_engineer)
- [2026-12-26T16:08:59Z] Add Pi Coding Agent for local generation and structured tasks, and fix live sample provenance and workflow output checks (task:01a2b31a, by:Software Engineer/software_engineer)
- [2026-12-26T16:20:13Z] Document Pi's interactive /login and preserve empty-field handling in coding CLI priority lists. (task:01a2b31a, by:Software Engineer/software_engineer)
- [2026-12-26T18:59:54Z] Record the open v1.5.5 maintenance goal and verification for the Darwin retained-root repair. (task:01a2b38c, by:Software Engineer/software_engineer)
- [2026-12-26T20:22:35Z] Validate the exact contained native release-policy input during retained planning while preserving native release authority (task:01a2b400, by:Software Engineer/software_engineer)
- [2026-12-27T01:36:02Z] Run retained ACL and cross-device custody tests on FreeBSD UFS mounts. (task:01a2b38c, by:Software Engineer/software_engineer)
- [2026-12-27T01:40:54Z] Run all four cross-device custody cases on the FreeBSD 15.1 UFS CI job. (task:01a2b38c, by:Software Engineer/software_engineer)
- [2026-12-27T20:46:33Z] Propose ADR 0093 for portable Java and deferred Maven with reproducible JAR and JSON transport requirements. (task:01a2b939, by:Software Engineer/software_engineer)
- [2026-12-27T17:32:56Z] Propose ADR 0092 for heading references in generated source. (task:01a2b88d, by:Software Engineer/software_engineer)
- [2026-12-27T17:41:18Z] Add a pinned specification-edit replay to proposed ADR 0092 for independent review. (task:01a2b88d, by:Software Engineer/software_engineer)
- [2026-12-27T21:58:11Z] Reconcile the proposed ADR 0092 index and changelog with the 1.7.0 integration branch. (task:01a2b88d, by:Software Engineer/software_engineer)
- [2026-12-29T17:10:19Z] Select the retained build shim for converted wrappers and propose host Flavor applicability rules. (task:01a2c2c5, by:Software Engineer/software_engineer)
- [2026-12-29T17:14:14Z] Resolve the legacy shim and host OS Flavors for generated conversion wrappers. (task:01a2c2c5, by:Software Engineer/software_engineer)
- [2026-12-29T17:30:30Z] Resolve native-child platform Flavors independently of build defaults and verify wrapper readmission across selector layouts. (task:01a2c2c5, by:Software Engineer/software_engineer)
- [2026-12-29T17:44:19Z] Preserve parent build preferences during specification promotion from converted projects. (task:01a2c2c5, by:Software Engineer/software_engineer)
- [2026-12-29T17:59:27Z] Reconcile converted wrapper Flavor resolution and regression coverage with the integration branch. (task:01a2c2c5, by:Software Engineer/software_engineer)
- [2026-12-30T01:57:23Z] Reconcile converted wrapper Flavor resolution with main and refresh the independently reviewed lifecycle-driver pin. (task:01a2c2c5, by:Software Engineer/software_engineer)
