# Documentation

**[Browse the documentation website](https://jordanhubbard.github.io/literate-ai/docs/README.html)**
or [get started](user/getting-started.md) with the current development guide.
`main` develops 1.4.0; 1.3.1 is the latest published release. Check
[current features and release posture](user/current-features.md) before using a
development-only command with the published wheel.

- [Coding CLI release plugins](user/coding-cli-plugins.md)
- [1.1 SDLC audit and graded concept assessment](roadmap/1.1-sdlc-audit.md)

Large retained native trees can opt into
[bounded catalog and input-closure scale limits](architecture/large-retained-catalogs.md).

## User documentation

- [Skill catalog: what Literate AI has skills for](user/skills.md)
- [Current features and release posture](user/current-features.md)
- [Progressive visual labs](https://github.com/jordanhubbard/literate-ai/blob/main/labs/README.md)
- [Rebuildable instructional videos](user/instructional-videos.md)
- [Watch the introductory courses](courses/README.md)
- [Native gRPC oracle declarations and qualification boundary](user/native-grpc-oracles.md)
- [Independent child repository lifecycle commands](user/repository-lifecycle.md)

Start with [Getting started](user/getting-started.md) for the shortest runnable path,
then use the [Literate AI user guide](user/README.md) as the task map.

For a presentation-length introduction, use the editable
[Literate AI overview deck](presentations/literate-ai-overview.pptx). It explains the
thesis, lifecycle, evidence model, source-promotion path, cost controls, and enterprise
agent-system boundary for a technically sophisticated new audience.

For the existing 1.2.0 manager and engineering narrative, use the reproducible
[manager and engineering overview package](presentations/literate-ai-manager-overview/README.md).
The 1.4 document pair will be regenerated and reviewed against the final candidate.
Maintained presentations and documents are modeled inside the Component system; read
[documentation artifacts as Components](architecture/documentation-artifacts.md) for the
document-pair capability, its ecosystem Flavors, and the terminal-Component rule.

The [1.3.1 release briefing](presentations/literate-ai-1.3.1-release-briefing/README.md),
[AI Unprompted conference deck](presentations/literate-ai-evolution-conference/README.md),
and [conference attendee kit](conference/README.md) are historical material. The
[presenter guide](conference/presenter-guide.md) records that event's running order.
The 1.4 release introduction and slides will be linked after they pass the
[release collateral review](roadmap/1.4-release-collateral.md).

For the complete test story, read [the three test boundaries](user/framework-flow.md#three-test-artifacts-three-jobs),
[clean major rebuilds](user/models-and-generation.md#clean-major-rebuilds), and
[project test receipts](user/configuration-and-cli.md#project-test-receipts) together.

For the literate-documentation contract, start with
[the reviewed project graph](user/project-layout.md#documentation-is-a-reviewed-project-graph)
and [documentation authority review](user/configuration-and-cli.md#documentation-authority-review).

For dependency and environment reconstruction, read the
[CycloneDX SBOM and dependency graph](architecture/sbom-and-dependency-graph.md) together
with [cache/publication boundaries](user/caches-packages-publication.md) and
[retained Cargo package provisioning](user/retained-cargo.md) and
[secondary-account retained tests](user/retained-secondary-access.md).

For the current per-Component implementation boundary, read
[Per-Component execution plans](architecture/component-execution-plans.md). It separates
the implemented Standard-bound CLI, source scheduler, cache publication, and
admission/receipt core from deferred link/package and root-integration coverage plus the
remaining sample and qualification migration. Current
writers use the [`schemas/v2`](../schemas/v2/) catalog; [`schemas/v1`](../schemas/v1/) is
the frozen compatibility catalog.

For work that must survive an agent session, start with the
[active work queue](roadmap/active-work.md) and its
[user-directed work loop](architecture/user-directed-work-loop.md). This is the durable
bridge from user direction to implementation, evidence, changelog, and reusable project
learning.

For repository governance, release-line lockdown, patch authority, pull-request
classification, and safe branch collection, read the
[Release Policy](architecture/project-releases.md#release-policy). The
[configuration reference](user/configuration-and-cli.md#repository-policy-configuration)
lists the per-project fields and their defaults.

- [Installation and first run](user/installation.md)
- [Public repository export](user/public-export.md)
- [Test-suite audit (October 2026)](testing/test-suite-audit.md)
- [Moving from NVIDIA-dev/literate-ai](user/repository-migration.md)
- [Getting started](user/getting-started.md)
- [The framework flow](user/framework-flow.md)
- [Canonical project layout](user/project-layout.md)
- [Core concepts and layered Components](user/concepts.md)
- [Writing readable specifications](user/specifications.md)
- [Components, identities, and exact versioning](user/components-and-versioning.md)
- [Flavors and target profiles](user/flavors-and-targets.md)
- [Concurrent target matrices](user/target-matrices.md)
- [Private cross-platform test matrix](user/test-matrix.md)
- [Native FreeBSD installed SDK qualification](user/native-sdk-qualification.md)
- [Source to specification](user/source-to-specification.md)
- [Model groups, selectors, and generation](user/models-and-generation.md)
- [Caches, packages, and publication](user/caches-packages-publication.md)
- [Operate the bounded reference HTTP cache](user/reference-http-cache.md)
- [Source trust and build security](user/security.md)
- [Configuration and CLI reference](user/configuration-and-cli.md)
- [HTML repository explorer](user/html-repository-explorer.md)
- [Samples and tutorials](user/samples.md)
- [OVA, migration, and rollback](user/ova-and-migration.md)
- [Troubleshooting](user/troubleshooting.md)
- [Glossary](user/glossary.md)

## Architecture and policy

- [NVIDIA library discovery and integration](architecture/nvidia-library-discovery.md)

- [Repository layout](architecture/repository-layout.md)
- [Repository inheritance and update DAG](architecture/repository-inheritance.md)
- [Neutral domain model](architecture/domain-model.md)
- [Exact versioned Components](architecture/exact-versioned-components.md)
- [Component authoring and lock boundary](architecture/component-authoring-lock-boundary.md)
- [Capability-based provider resolution](architecture/provider-resolution.md)
- [Per-Component execution plans](architecture/component-execution-plans.md)
- [Composable Component Flavors](architecture/component-flavors.md)
- [Repository source dependencies](architecture/repository-source-dependencies.md)
- [CycloneDX SBOM and dependency graph](architecture/sbom-and-dependency-graph.md)
- [Source promotion and regenerative qualification](architecture/source-promotion.md)
- [Literate AI and agent-ledger boundary](architecture/agent-ledger-boundary.md)
- [Authority learning loop](architecture/authority-learning-loop.md)
- [HTML repository explorer boundary and observability contracts](architecture/html-observability.md)
- [Accepted 1.1 capability boundaries](decisions/0039-1.1-capability-boundaries.md)
- [Proposed retained Cargo library bridge](decisions/0040-retained-cargo-library-bridge.md)
- [Accepted action-DAG scheduling and shared verified caches](decisions/0044-action-dag-and-shared-cache.md)
- [Accepted Debian package construction on compatible workers](decisions/0045-debian-package-worker-custody.md)
- [Accepted project-scoped worktree lifecycle](decisions/0046-project-scoped-worktree-lifecycle.md)
- [Accepted native CLI Component acceptance](decisions/0047-native-cli-component-acceptance.md)
- [Accepted retained-project Standard lifecycle](decisions/0048-retained-project-standard-lifecycle.md)
- [Accepted repository succession](decisions/0049-repository-succession.md)
- [Accepted forge issues and reviews as the default tracker](decisions/0050-forge-issues-and-reviews-are-the-default-tracker.md)
- [Accepted first-class roadmap-backed task management](decisions/0083-roadmap-backed-project-tasks.md)
- [Proposed per-unit retained tree packages and verified worker transport](decisions/0052-per-unit-retained-tree-packages.md)
- [Accepted declared rustup host-tool provenance](decisions/0053-declared-rustup-host-provenance.md)
- [User-directed work loop](architecture/user-directed-work-loop.md)
- [Project release protocol](architecture/project-releases.md)
- [Skill architecture](architecture/skills.md)
- [pstack vs. Literate AI comparison and release-cycle assessment](architecture/pstack-comparison-assessment.md)
- [Superpowers skills assessment](architecture/superpowers-skills-assessment.md)
- [Authoring and machine-record formats](architecture/authoring-and-record-formats.md)
- [Mission specifications, hierarchy, and readable authoring](architecture/mission-specification-composition.md)
- [Optional BEAM/ERTS live-coding layer investigation](architecture/beam-live-coding-layer-investigation.md)
- [Sample portfolio review](architecture/sample-portfolio-review.md)
- [Design traceability](architecture/design-traceability.md)
- [Framework premise and implementation assessment](architecture/framework-premise-assessment.md)
- [OVA model evaluation](architecture/ova-model-evaluation.md)
- [Framework boundary decision](decisions/0001-framework-boundary.md)
- [Reference ecosystem decision](decisions/0002-reference-implementation-ecosystem.md)
- [Invariant, policy, and delivery-claim classification](decisions/0003-constraint-classification.md)
- [Executable application-port boundaries](decisions/0004-executable-port-boundaries.md)
- [Executable Component semantics](decisions/0005-executable-component-semantics.md)
- [Significant feature request governance](decisions/0006-significant-feature-request-governance.md)
- [Update classification and semantic merge](decisions/0007-update-classification-and-semantic-merge.md)
- [Samples gate live-generation resilience](decisions/0008-samples-gate-live-generation-resilience.md)
- [Explicit lifecycle cache-root binding](decisions/0009-explicit-cache-root-binding.md)
- [Canonical Flavor naming migration](decisions/0010-canonical-flavor-naming-migration.md)
- [Typed Component domain structure](decisions/0011-component-domain-structure-literate-markdown-v2.md)
- [Sample portfolio matrix and committed source cache](decisions/0012-sample-portfolio-matrix-and-committed-source-cache.md)
- [Intent refinement and specification sufficiency](decisions/0013-intent-refinement-and-specification-sufficiency.md)
- [Zig language and C/C++ cross-compilation](decisions/0014-zig-language-and-c-cpp-cross-compilation.md)
- [Bounded CodeGraph evidence and exact-custody reuse](decisions/0015-bounded-codegraph-evidence-and-reuse.md)
- [CodeGraph is not a product dependency](decisions/0016-codegraph-not-a-product-dependency.md)
- [Live qualification pins one coding CLI and model](decisions/0017-explicit-live-test-coding-cli.md)
- [Never-empty per-agent model stack](decisions/0018-never-empty-per-agent-model-stack.md)
- [Opt-in external source intelligence](decisions/0019-opt-in-external-source-intelligence.md)
- [Explicit on-demand derived source intelligence](decisions/0088-explicit-on-demand-source-intelligence.md)
- [Paginated large Component-lock review](decisions/0020-paginated-component-lock-review.md)
- [Operator-local MCP catalog](decisions/0021-operator-local-mcp-catalog.md)
- [Shared author and recipient vocabulary](decisions/0022-channel-author-recipient-vocabulary.md)
- [Mutagenic CLI channel fan-out](decisions/0023-mutagenic-cli-channel-fan-out.md)
- [Project MCP catalog hygiene](decisions/0024-project-mcp-catalog-hygiene.md)
- [Operator-catalog MCP client](decisions/0025-cli-operator-mcp-client.md)
- [Multi-entrypoint deployment units](decisions/0026-multi-entrypoint-deployment-units.md)
- [Durable split-service pattern](decisions/0027-durable-split-service-pattern.md)
- [Browser interaction acceptance](decisions/0028-browser-interaction-acceptance.md)
- [Unified IPC-surface contract](decisions/0029-ipc-surface-contract.md)
- [Executable cross-layer authority](decisions/0030-executable-cross-layer-authority.md)
- [Durable user configuration home](decisions/0031-durable-user-configuration-home.md)
- [Tuple-specific native-install SBOMs](decisions/0032-tuple-specific-native-install-sboms.md)
- [Universal `os-base` toolchain](decisions/0033-os-base-universal-toolchain.md)
- [Continuous evidence-bound release closure](decisions/0034-continuous-evidence-bound-release-closure.md)
- [Explicit evidence-bound operator adoption](decisions/0035-explicit-operator-adoption-state.md)
- [Selection-bound npm dependency lifecycle](decisions/0036-selection-bound-npm-dependency-lifecycle.md)
- [Prefix-installed CLI self-update](decisions/0037-prefix-installed-cli-self-update.md)
- [Continuous upstream shadow qualification](decisions/0063-continuous-upstream-shadow-qualification.md)
- [GitHub assignees for issue work ownership](decisions/0064-github-assignees-for-issue-work-ownership.md)
- [Cross-provider shared work and per-run receipts](decisions/0065-cross-provider-shared-work-and-run-receipts.md)
- [Qualified native child revision](decisions/0066-qualified-native-child-revision.md)
- [Reviewed local static source intake](decisions/0068-reviewed-static-source-intake.md)
- [Independent promotion authoring selection](decisions/0069-independent-promotion-authoring-selection.md)
- [Reviewed retained command renewal](decisions/0070-reviewed-retained-command-renewal.md)
- [Accepted sealed Node SDK composition](decisions/0073-sealed-node-sdk-composition.md)
- [Proposed tiered on-demand language and OS qualification](decisions/0084-tiered-on-demand-qualification.md)
- [Bounded release trains and patch-id reuse](decisions/0085-bounded-release-trains-and-patch-id-reuse.md)
- [Accepted reviewed immutable source assets through promotion](decisions/0086-reviewed-source-assets.md)
- [Accepted longitudinal SDLC performance telemetry and scope-normalized attribution](decisions/0089-longitudinal-sdlc-performance-telemetry.md)
- [Accepted tracked external skill mixins and moving catalog references](decisions/0090-tracked-skill-mixins.md)
- [Accepted standalone real-time HTML observability web application in `_build/index.html`](decisions/0091-standalone-realtime-html-observability-site.md)
- [Proposed heading references for generated source](decisions/0092-heading-references-for-generated-source.md)
- [Proposed Java language Flavor, phased from dependency-free JDK to declarative Maven](decisions/0093-java-language-flavor.md)
- [Proposed host Flavor applicability rules](decisions/0094-host-flavor-applicability.md)
- [Source trust and build-security plan](security/source-trust-and-build-policy.md)

## Migration and roadmap

- [Active work resumption queue](roadmap/active-work.md)
- [Autonomous milestone backlog](roadmap/autonomous-milestones.md)
- [1.5.0 release-velocity, upstream pruning, and subtraction program](roadmap/1.5-velocity-and-pruning.md)
- [Prefix-installed CLI self-update](roadmap/prefix-cli-self-update.md)
- [Operator adoption program](roadmap/operator-adoption.md)
- [0.9.0 executable-authority program](roadmap/0.9.0-executable-authority.md)
- [Framework score-improvement program](roadmap/framework-score-improvement-program.md)
- [OVA two-phase rebase](migration/ova-two-phase-rebase.md)
- [Phase 1 release and rollback](migration/phase-1-release-and-rollback.md)
- [Phase 2 lifecycle bridge](migration/phase-2-lifecycle-bridge.md)
- [Phase 2 compatibility prerelease and rollback](migration/phase-2-compatibility-prerelease-and-rollback.md)
- [Phase 2 final cutover](migration/phase-2-final-cutover.md)
- [Phase 8 source-to-specification roadmap](roadmap/phase-8-source-to-specification.md)
- [Component authoring and lock separation roadmap](roadmap/component-authoring-and-locks.md)
- [Original-source native SDK consumption](roadmap/native-sdk-admission.md)

Completed programs live under `docs/history/roadmap/` with `historical`
lifecycle headers. Their owning queue items remain in
[active work](roadmap/active-work.md).

- [Release branching model](history/roadmap/release-branching-model.md)
- [Coverage-gap detection](history/roadmap/coverage-gap-detection.md)
- [0.7.0 release evidence closure](history/roadmap/0.7.0-release-evidence-closure.md)
- [SCXML specification provider design](history/roadmap/0.6.0-scxml-provider-design.md)
- [DMN specification provider design](history/roadmap/0.6.0-dmn-provider-design.md)
- [LOW-layer Design-by-Contract examples](history/roadmap/0.5.0-design-by-contract-examples/NOTES.md)
- [SCXML declared-trace spike results](history/roadmap/spikes/scxml-trace-prototype/RESULTS.md)
- [Completed roadmap evidence before the SDLC review](history/roadmap/completed-before-sdlc-review.md)
- [Completed 1.3.1, 1.4.0, and 1.5.0 manifest roadmap evidence](history/roadmap/completed-1.3-1.4-manifest-evidence.md)
- [Chronological progress checkpoints for open 1.4.0 and 1.5.0 goals](history/roadmap/1.4-1.5-progress-archive.md)
- [Completed historical roadmap items (pre-1.4)](history/roadmap/completed-historical-pre-1.4.md)
- [Reconciled pre-1.4 roadmap backlog](history/roadmap/reconciled-pre-1.4-backlog.md)
- [Historical PROJECT.md status and CI-run log (through 1.4.0 convergence)](history/project-status-log-1.4.md)
- [PR #682 S4d consumer-hint history archive](history/pr-682-s4d-consumer-hint.md)
- [PR #683 d60 staged and working-tree history archive](history/pr-683-d60.md)
- [PR #684 node-launch contract history archive](history/pr-684-node-launch-contract.md)
- [PR #685 `design/retained-command-renewal` history archive](history/pr-685-retained-command-renewal.md)
- [PR #686 `recovery/sparky-20261129/ar14` history archive](history/pr-686-ar14.md)
- [PR #687 shutdown snapshot history archive](history/pr-687-shutdown-20261209.md)
- [PR #688 `design/adr-0065-collaboration` history archive](history/pr-688-adr-0065-collaboration.md)
- [PR #689 `recovery/sparky-20261129/qbatch14` history archive](history/pr-689-qbatch14.md)
- [PR #690 `work/trk-s4c2` history archive](history/pr-690-trk-s4c2.md)
- [PR #691 `recovery/sparky-20261129/qhtml14` history archive](history/pr-691-qhtml14.md)
- [PR #692 `recovery/sparky-20261129/rl265` history archive](history/pr-692-rl265.md)
- [PR #693 `design/adr-0064-github-issue-ownership` history archive](history/pr-693-adr-0064-github-issue-ownership.md)
- [PR #694 `recovery/sparky-20261129/qrec14` history archive](history/pr-694-qrec14.md)
- [PR #695 `design/native-root-repair` history archive](history/pr-695-native-root-repair.md)
- [PR #696 `design/task-management-0083` history archive](history/pr-696-task-management-0083.md)
- [PR #697 `recovery/sparky-20261129/mfollow` history archive](history/pr-697-mfollow.md)
- [PR #698 lab entrypoint history archive](history/pr-698-lab-entrypoint-history.md)
- [PR #699 `recovery/sparky-20261129/pidfix14` history archive](history/pr-699-pidfix14.md)
- [PR #700 `work/trk-deck4` history archive](history/pr-700-trk-deck4.md)
- [PR #701 `integrate/authored-native-14` history archive](history/pr-701-authored-native-14.md)
- [PR #702 `feat/1.4-shadow-core` history archive](history/pr-702-shadow-core.md)
- [PR #703 `work/agent-context-audit` history archive](history/pr-703-agent-context-audit.md)
- [PR #704 `fix/cuda-source-signals` history archive](history/pr-704-cuda-source-signals.md)
- [PR #705 `recovery/sparky-20261129/rh14s` history archive](history/pr-705-rh14s.md)
- [PR #706 `work/s4d3a` history archive](history/pr-706-s4d3a.md)
- [PR #707 worktree-agent history archive](history/pr-707-worktree-agent-a8b2c144fd52651b8.md)
- [PR #708 fcap14 history archive](history/pr-708-fcap14.md)
- [PR #709 lapply14 history archive](history/pr-709-lapply14.md)
- [PR #710 S4d consumer-hint 2 history archive](history/pr-710-s4d-consumer-hint-2.md)
- [PR #711 worktree-agent history archive](history/pr-711-worktree-agent-a6059b4583d8aa795.md)
- [PR #712 independent promotion authoring history archive](history/pr-712-independent-promotion-authoring.md)
- [PR #713 S4d consumer-hint 3 history archive](history/pr-713-s4d-consumer-hint-3.md)
- [PR #714 reviewed cells history archive](history/pr-714-reviewed-cells.md)
- [PR #715 project layout history archive](history/pr-715-project-layout-001-meta-perf.md)
- [PR #716 worktree-agent history archive](history/pr-716-worktree-agent-ac948e31aa6abdcc2.md)
- [PR #717 retained-scale limits history archive](history/pr-717-retained-scale-limits.md)
- [PR #718 S4d consumer-hint history archive](history/pr-718-s4d-consumer-hint-4.md)
- [PR #719 d60i history archive](history/pr-719-d60i.md)
- [PR #720 qhtmlp14 history archive](history/pr-720-qhtmlp14.md)
- [PR #721 SDK admission limits history archive](history/pr-721-sdk-admission-limits.md)
- [PR #722 forward-promotion history archive](history/pr-722-forward-promotion.md)
- [PR #723 HTTP cache reference history archive](history/pr-723-http-cache-reference.md)
- [PR #724 recovered release working-state archive](history/pr-724-release-working-state.md)
- [PR #725 detached JavaScript syntax admission archive](history/pr-725-detached-javascript-admission.md)
- [PR #726 saved working-state archive and recovery checks](history/pr-726-stash-archive.md)
- [PR #731 madmax managed-workspace archive and recovery checks](history/pr-731-madmax-managed-workspaces.md)
- [PR #734 puck managed-workspace archive and recovery checks](history/pr-734-puck-managed-workspaces.md)

[Release gate inventory and historical findings](development/release-gates.md)
records current framework admission boundaries and retired duplicate checks.
