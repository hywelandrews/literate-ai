# Configuration and CLI reference

Large retained-tree projects may explicitly declare versioned
[`scale_limits`](../architecture/large-retained-catalogs.md) in the current project
manifest. Ordinary projects retain the default catalog and pinned-input limits.

## Current CLI scope

The installed command is `litai`. There is no `literate` compatibility executable.
Literate AI is a release-engineering and SDLC harness: `doctor`, `onboard`, and
`status` are the operator front door; `init` / `init --convert` remain the
lower-level mutators; the `dev` workflow verifies and rebuilds a project; and
`release` cuts a versioned line. Specification-to-source generation remains
available and improves in waves; it is not the front door.

The inventory below is grouped by that flow. It names every public command the
parser currently accepts. It is not a promise that every verb is equally
important, and it is not an invariant against later combinable aliases.

```text
# Adopt / template
litai doctor
litai onboard create
litai onboard adopt
litai onboard remove
litai onboard orchestrate plan
litai onboard orchestrate check
litai onboard orchestrate initialize
litai onboard orchestrate refresh plan
litai onboard orchestrate refresh check
litai onboard orchestrate refresh apply
litai status
# Flags on init: --convert [--plan], PATH --from URL[#REVISION]
litai init
litai update
litai reparent
litai catalog copy
litai flavor add

# Dev workflow
litai verify
litai lock
litai plan
litai generate
litai rebuild
litai build
litai test
litai test impact
litai test fast-check
litai run
litai package plan
litai package build
litai package verify
litai package retained-project
litai package retained-units observe-tools
litai package retained-units plan
litai package retained-units inspect
litai package retained-units execution-plan
litai package retained-units execute
litai package retained-units verify-plan
litai package retained-units verify
litai orchestrate plan
litai orchestrate run
litai clean
litai really-clean

# Release
litai release contributions sweep
litai release contributions disposition
litai release plan
litai release prepare
litai release check
litai release qualify
litai release publish
litai release verify-published
litai release backport
litai release backport-status
litai release advance-default-branch
litai release rc
litai release state
litai release state set
litai release evidence explain
litai release evidence timing --run RUN_ID
litai release evidence index
litai release evidence show
litai release evidence prune
litai release merge-pr

# Authority / catalog
litai catalog graph
litai catalog migrate-flavor-names
litai graph
litai graph rebalance
litai render html
litai render dashboard
litai render site
litai render tree
litai project validate
litai project qualify plan
litai project qualify apply
litai project layout plan
litai project layout apply
litai project layout recover
litai project layout finalize
litai project layout renew
litai project lifecycle rebind-standard
litai project lifecycle refresh-native-registry
litai project documentation-update
litai project documentation-review
litai project agent-entrypoints
litai project parent-readme
litai project tracker inspect
litai project peer-work
litai project worktree location
litai project worktree discover
litai project worktree create
litai project worktree enforce-placement
litai project worktree audit
litai project worktree migrate
litai project worktree dispose
litai project worktree authorize
litai project worktree retire
litai project worktree report
litai project parent checkout
litai project ci-plan
litai project ci verify
litai project guidance
litai project mac-contract
litai project adopt-original
litai project convert-stage show
litai project convert-stage advance
litai project source-intelligence sync
litai project source-intelligence check
litai project identity migrate
litai project native-child plan-add
litai project native-child plan-revise
litai project native-child apply
litai project native-child status
litai project native-child recover
litai project retained-scope refresh
litai project retained-inputs
litai project retained-harness readmit
litai project relocate-implementation
litai project retained-cargo check
litai project retained-cargo materialize
litai project retained-cargo admit
litai project retained-python check
litai project retained-python materialize
litai project retained-python admit
litai project retained-python retire
litai project test-receipt run-retained
litai project test-receipt promote-retained
litai project test-receipt update
litai project test-receipt check
litai project test-receipt require-current
litai project test-receipt verify-evidence
litai project test-receipt publish-evidence
litai project test-receipt require-current-evidence
litai project test-checkpoint inspect
litai project test-checkpoint annotate
litai project test-checkpoint revalidate
litai project test-checkpoint clear
litai project test-checkpoint import
litai docs impact
litai docs check
litai component migrate
litai learn
litai design refine
litai design explain
litai design accept

# Operator
litai config paths
litai config migrate
litai config mcp show
litai config mcp write
litai config channel-parse
litai work record
litai work close
litai task queue
litai task backlog
litai task in-progress
litai task stale
litai task show
litai task validate
litai task milestone show
litai task milestone set
litai task intake
litai task promote
litai task claim
litai task verify-claim
litai task checkpoint
litai task release
litai task reclaim
litai task complete
litai document verify
litai video init
litai video plan
litai video build
litai video verify
litai worker verify-model
litai worker align
litai worker resolve-nvidia
litai worker list
litai worker show
litai worker add
litai worker update
litai worker remove
litai worker test
litai worker probe
litai worker probe-debian-tool
litai worker package-debian
litai worker health
litai worker provision
litai worker provisioner command-help
litai worker provisioner configure
litai worker provisioner disable
litai worker provisioner enable
litai worker provisioner observe
litai worker provisioner reconcile
litai worker provisioner recover
litai worker provisioner release
litai worker provisioner remove
litai worker provisioner show
litai worker provisioner status
litai worker cleanup plan
litai worker cleanup apply
litai worker wheelhouse
litai worker wheelhouse export
litai worker bootstrap
litai worker execute
litai worker execute-retained
litai worker acknowledge
litai matrix
litai perf show
litai perf chart
litai perf diff
litai perf trend
litai perf explain
litai perf snapshot
litai profile
litai cache publish
litai skills evaluate
litai skills ablate
litai skills mine-mistakes
litai skills check-enforcers
litai skills mixin add
litai skills mixin list
litai skills mixin remove
litai prompt translate
litai version check
litai help

# Inverse / aspirational
litai spec format
litai spec validate
litai spec explain
litai spec scxml-review
litai spec attest
litai spec intake plan
litai spec intake approve
litai spec skills
litai spec status
litai spec merge
litai spec derive
litai spec audit
litai spec review
litai spec accept
litai spec qualify
litai spec refresh
litai spec conformance
litai spec coverage
litai spec diff

# Continuous upstream shadow qualification (ADR 0063)
litai shadow plan
litai shadow create
litai shadow status
litai shadow sync plan
litai shadow sync apply
litai shadow pr-plan
litai shadow pr-capture
litai shadow pr-status
litai shadow pr-operations
litai shadow pr-source-plan
litai shadow pr-source-stage
litai shadow pr-source-status
litai shadow qualify plan
litai shadow qualify apply
litai shadow repair plan
litai shadow repair apply
litai shadow repair export-plan
litai shadow repair export
litai shadow reconcile accept
litai shadow reconcile reject
```

`litai run COMPONENT --entrypoint NAME` selects one surface of a previously built
multi-entrypoint Component. Without `--entrypoint`, the first declared entrypoint is
the stable default. Single-entrypoint Components keep the original `litai run
COMPONENT` form and reject a named selector.

Recommended later combinable verbs (not implemented; do not treat as aliases
today): `catalog graph` with `graph`; `project validate` with
`verify --gate=authority`; `really-clean` with `clean --all`;
`release backport-status` with `release backport --status`; dropping the extra
noun on `version check`, `cache publish`, and `worker wheelhouse export`.
`perf` reads recorded spans; `profile` runs a command under timing — related,
not duplicates. `spec skills` and `skills evaluate` collide in naming only.
Do not split `--convert` off `init`. Do not add staging/production CLI verbs;
those remain project workflow catalogs.

`literate.release.json` must select canonical `semver` version syntax for release
operations. Historical `pep440` policies remain readable but must be explicitly
migrated before releasing. The policy declares every mirrored version field and
separates read-only planning, local
preparation, exact gate evidence, and explicitly authorized publication. See
[Project release protocol](../architecture/project-releases.md).

## Repository policy configuration

Per-project repository behavior is centralized under `repository_policy` in
`literate.project.json` and read or atomically changed through the project configuration
store. This is distinct from operator-local MCP/worker files and from
`literate.release.json`, which owns artifact-version and publication mechanics.

| Field | Meaning | Implemented default when omitted |
| --- | --- | --- |
| `default_branch` | Writable trunk and release-cut source | `main` |
| `main_state` | `free` or `pre-release` | `free` |
| `pre_release_version` | Canonical `major.minor` target; required only in Pre-release | `null` |
| `default_component` | Optional default Component path or coordinate | `null` |
| `sample_component_roots` | Project-relative sample catalogs | `samples` |
| `work_queue` | Durable project work queue | `docs/roadmap/active-work.md` |
| `remote` | Git remote used by repository operations | `origin` |
| `merge_method` | Forge merge strategy | `merge` |
| `pull_request_labels` | Labels applied or inspected by tracker workflows | empty |
| `release_engineer_source` | README path and section containing release identities | `README.md#release-engineers` |
| `patch_authority` | `strict` or `loose` release-line patch authority | `strict` |
| `writers` | Logins eligible for loose-mode break-glass patches | empty |
| `branch_gc_minimum_age_days` | Minimum terminal-branch retention policy | `7` |

Repository-varying defaults belong in this policy where implementation supports them,
not hard-coded in agent instructions or duplicated across commands. Pre-release requires
a `pre_release_version`; Free requires it to be null. `main` remains writable for
ordinary work in either state.

The README source must contain an exact `## Release Engineers` heading followed by one or
more exact ``- `github-login` `` bullets. Only those identities can mutate release state,
create RC tags, merge release-line pull requests, and create/publish major or minor
releases. Under `patch_authority: strict`, they also exclusively own patches. Under
`loose`, a listed `writers` login may use patch break-glass only with
`--break-glass-reason` and only after the commit has landed on the trunk; this does not
grant major/minor or RC authority.

Every pull request body carries exactly one `Literate-AI-Release: major.minor` or
`Literate-AI-Release: none` line. The tracker inspection surface classifies an exact
current target separately from `none`, another line, and unknown/malformed declarations.
This classification supports review; it does not silently configure the forge.

This inventory names the public command tree without treating its current size as an
invariant. Run `litai help`, or append `help` after any command path, for the installed
version's exact arguments and nested operations.

Help is a verb at every command depth. Follow the scope you want to understand with
`help`: use `litai help` for the whole CLI, `litai init help` for one command,
`litai project help` for a command group, and `litai project validate help` for one
nested operation. The prefix form (`litai help project validate`) and conventional
`litai project validate --help` form are also accepted. `litai --json project validate
help` returns the same text in a stable `literate-ai/cli-help@1` result envelope.

Commands write structured JSON
when redirected or called through the API. Interactive `litai rebuild` instead shows a
compact topological DAG, per-Component source disposition, build-cache and repair status,
test totals, artifact, and receipt state. Executable Components also show their exact
execution command; importable libraries return typed `library_artifact` export and
import-surface authority without inventing an executable entrypoint. Use
`litai --json rebuild ...` to force the complete stable JSON envelope on a terminal.
The existing `literate-ai/library-rebuild-artifact@1` envelope is validated by
`LibraryArtifactProduct`: only a library-role export and typed import surface are
admitted, and rebuild requires the export to belong to the built Component revision.
Its content identity binds the projection; it does not itself prove acceptance,
authorize importing code, or complete build/test artifact retention.
Local `litai build` and `litai test` now copy an accepted library package before
removing its runtime. They retain the library envelope and package identity instead
of suggesting an executable command. Loading the copy rechecks its bytes against
the accepted directory blob; failed copy/publication leaves the prior export intact.
`litai run` refuses this product with `run.library_not_executable`. Remote build/test
also retain typed library products without suggesting `run`; the SSH worker refuses
library execution independently. Its CAS locator binds package metadata and observed
toolchains. SSH evidence transports the exact sealed package ZIP (including original
file permissions), verifies it against the separately transported artifact files,
and reconstructs the library metadata from the verified evidence manifest. This
preserves package custody; it does not authorize importing code or authenticate a
worker beyond the configured dispatch trust boundary. Combined release qualification
remains a separate gate.
For Cargo-backed libraries, Standard first runs `cargo test --locked --all-targets`
against the exported package with a disposable external target directory, then runs
the attributable `--litai-test` binary. Native target output goes to diagnostic
stderr, leaving the case-result JSON on stdout. Invalid integration-test imports or
failing native tests stop qualification before that binary; native success does not
replace selected-case evidence or independent library acceptance.
Non-interactive usage and workflow failures retain stable JSON envelopes and nonzero exit
status; interactive failures show the same stable code with a concise message.

Use global `-v` or `--verbose` before or after a command verb to observe each
framework-owned child process. Literate AI writes safely quoted argv, cwd, exit status,
and bounded child stdout/stderr to stderr, leaving human or canonical JSON results on
stdout unchanged. The flag follows nested `litai` calls and typed command-worker
requests; it does not change generation, cache, or lifecycle authority. Known secret
flags and values sourced from credential-like environment variables are redacted. Output
is still subject to the normal size limits and appears no later than child completion;
the start record is emitted immediately.

Use global `--debug` or `--debug=FILE` to trace harness SDLC stages (init, convert,
verify, plan, generate, rebuild, release) and redacted child-process argv. Default
destination is stderr; a named
file is truncated for this invocation and written as NDJSON. `--json` (or a
non-TTY stream) uses `literate-ai/debug-event@1` NDJSON; an interactive TTY
without `--json` uses `[litai:stage]` / `[litai:command]` / `[litai:map]` lines. Debug never
contaminates the stdout command result. It is not a `--verbose` superset:
verbose dumps child stdout/stderr, debug traces stages, child argv, and spec↔source maps.
`--debug` on `generate` / `rebuild` also asks generation to place `litai:spec
PATH:LINE` anchors; a framework scanner writes the sidecar and a Python helper
prints maps on stderr when `LITAI_DEBUG` is set (exceptions plus once per
public entrypoint). A tree without anchors still prints stages and one
`spec-map.unavailable` event.

Global `--discover-mcps` is off by default. When on, `litai` probes operator-catalog
`command` hints for reachability and writes a stderr summary. It does not write
tokens, replace `mcps.json`, or run on every command.

## Durable user configuration and state

Linux and macOS resolve durable configuration to absolute `LITAI_CONFIG_DIR`, then
`XDG_CONFIG_HOME/literate-ai`, then `$HOME/.config/literate-ai`. Windows resolves it to
absolute `LITAI_CONFIG_DIR` or the user's Roaming AppData Known Folder plus
`literate-ai`. The root holds reusable `workers.json`, `mcps.json`, and project-scoped
`projects/<project-id>/test.json`. Mutable worker observations and channel events use a
separate platform-resolved state root (`LITAI_STATE_DIR` is its absolute override).
Run `litai config paths` in a canonical project to report every resolved destination
without creating it.

Run `litai config migrate` to inspect recognized 0.8.x project/private assets without
writing. Run `litai config migrate --apply` to validate and move them. Migration rejects
symlinks and differing destinations, never prints file contents, and removes a legacy
source only after the private destination is durable.

### Shared Bazel cache

Standard Bazel rebuilds read optional private `shared-cache.json`, reported by
`litai config paths`. Set `LITAI_SHARED_CACHE_CONFIG` to an absolute path to select
another file. Its [shared-cache contract](../../schemas/v2/shared-cache.schema.json)
selects scope, namespace, access mode, local placement, size/retention policy, and an
optional HTTPS endpoint. Keep endpoint settings and credentials outside project
authority. Credential references use `env:NAME`; the environment variable contains
the bearer token. Missing or invalid explicitly selected configuration is refused.

Read-only builds reuse a bounded disposable copy of local entries and disable remote
uploads, so Bazel cannot modify the shared directory. Expired entries are omitted;
an unavailable or over-budget local copy falls back to an ordinary build. The copy
cost depends on cache size. Shared writer-retention qualification remains tracked
by RELEASE-INTEGRATION-003.

### Native compiler cache

A `compiler` policy in the same private configuration enables sccache for Cargo
and the Standard native C++ command drivers. Install sccache 0.18.0 or newer on
`PATH`, or select its absolute executable
with `LITAI_SCCACHE`. The executable and recursive native dependency identities are
frozen before rebuild and included in build dependency evidence. Dependency resolution
is repeated before and after each cached build, using its loader environment; drift
or unsupported loader controls refuse the build. Each build owns a private server
and ignores ambient sccache settings.
Cargo incremental compilation is disabled for this mode. Link steps remain normal
compiler work; supported library compilations can reuse cached objects.

Cargo builds retain a locked workspace and `CARGO_TARGET_DIR` beneath `OBJ_DIR`,
including when sccache is disabled. Compatible builds preserve unchanged source
timestamps, allowing Cargo to reuse dependencies, incremental state and finished
targets. Source edits share this workspace; toolchain, target/ABI, provider or
compiler-cache configuration changes select separate workspaces. When Cargo runs,
the lifecycle derives its current lock and captures fresh dependency evidence.
Workspace bytes, file modes
and freshness timestamps are rehashed before reuse; drift or unsafe nodes are refused,
and failed builds discard their workspace. This verification adds I/O proportional to
the retained workspace. Removing the object cache also removes these intermediates.
The stable working directory also preserves sccache's Rust keys. Read-only
compiler caching uses a disposable local copy to preserve shared-file timestamps.
Native C++ drivers compile each translation unit separately through the cache tool,
then link each executable with the selected compiler. Multiple entrypoints use the
same compilation boundary; linking does not go through sccache.
Cache counters are retained as diagnostics with captured build evidence and never
replace tests or independent acceptance. Native dependency inspection adds per-build
cost; throughput, LAN, and cross-platform qualification remain tracked under
RELEASE-INTEGRATION-003.

### Generated-application settings

This is Literate AI's own configuration. Applications that Literate AI generates or
derives are separate: their runtime settings are user custody, not repository
authority, and never share the `literate-ai/` namespace above. Generated applications
that need their own per-user runtime configuration (named deployment/host profiles,
endpoint settings, credential references) reuse the same resolution/precedence/update
contract through `literate_ai.adapters.application_settings`, resolving to
`$XDG_CONFIG_HOME/<application>/settings.json` (falling back to
`$HOME/.config/<application>/settings.json` on Linux/macOS) or the user's Roaming
AppData Known Folder plus `<application>/settings.json` on Windows. An
application-specific environment variable (`<APPLICATION>_SETTINGS_FILE` by default) or
an explicit CLI value overrides that resolution; precedence is CLI, then environment,
then the settings file, then the specification default.

The versioned `literate-ai/app-settings@1` schema carries named profiles, each with
non-secret `settings` and a separate `credentials` namespace where every entry is
either a `ref` (an OS keychain or external secret-provider reference, preferred) or a
literal `value`. A file containing any literal credential value must have owner-only
permissions; diagnostics never surface a literal value, only a fixed redaction
placeholder (a `ref` pointer is not itself secret and remains visible). Loading an
unversioned legacy settings file upgrades it in place, preserving every existing key
under the default profile, so introducing or evolving this convention never discards a
user's existing settings. This capability does not yet ship a `litai config
app-settings` CLI surface or an OS-keychain writer; those remain future work tracked
against issue #307 and are deliberately out of scope for the initial contract.

Use `litai config mcp show` to read the typed operator catalog and
`litai config mcp write --server ID[:USE]` to replace it atomically after session
discovery. `litai config channel-parse MESSAGE --project PATH` validates an inbound
recipient trailer and project binding without executing or recording its body.

The per-user MCP list (`mcps.json`) is not project authority. An interactive
coding session follows `skills/agent/configure-operator-mcp/SKILL.md` to discover
already-connected session MCPs and write that file. Interactive `litai` without
an agent offers a thin ids-only create when that file is absent; `--json` and
non-TTY sessions skip the offer and do not write `$HOME`. Declining writes an
empty catalog. Mutagenic commands append author envelopes under the state `events/` only
after that catalog file exists, then `litai` fan-outs through listed Jira,
Slack, and Outlook servers when `institutional_channels` names the destination
(ADR 0025). Outage or a missing notify tool is fail-open with a stderr skip.
Optional extra `literate-ai[mcp]` installs the official Python SDK (`mcp`); the
CLI client itself is bounded stdio JSON-RPC and does not require that extra.
There is no drain or discovery daemon: an interactive coding session follows
`skills/agent/configure-operator-mcp/SKILL.md` to author the catalog,
`skills/agent/associate-release-jira/SKILL.md` to associate a ticket (not to
re-post envelopes), and `skills/agent/ingest-channel-work/SKILL.md` for inbound
recipient mail. See
[ADR 0021](../decisions/0021-operator-local-mcp-catalog.md),
[ADR 0022](../decisions/0022-channel-author-recipient-vocabulary.md),
[ADR 0023](../decisions/0023-mutagenic-cli-channel-fan-out.md),
[ADR 0024](../decisions/0024-project-mcp-catalog-hygiene.md), and
[ADR 0025](../decisions/0025-cli-operator-mcp-client.md).

Optional `institutional_channels` on `literate.project.json` may name a Slack
channel, Outlook mailboxes, and a Jira issue id. Tokens stay in the operator
catalog, not git.

The command surface and the newest application core are at different adoption stages.
For a locked Component graph, `litai plan` now selects the configured or first available
coding CLI without invoking it, resolves every node's effective model binding, and
delegates the exact per-Component execution plan to
`StandardProjectApplicationService`. Locked `litai generate` now uses the same plan and
preparation boundary, generates every Component independently into a fresh child
workspace, and returns a versioned custody envelope for those source trees without
building them. Unlocked legacy generation retains its version-9 single-tree report.
`litai rebuild` resolves the manifest-declared lifecycle driver. A Standard-bound
project runs the public in-process filesystem rebuild adapter, while an explicitly
content-pinned external driver remains available as an advanced integration.
`litai rebuild .` with Standard rebuilds every Component that currently has a
committed lock, in catalog path order, under one project lifecycle lock. Unlocked
catalog entries stay skipped. One failed Component fails the command closed and
does not commit `--update-receipt`. `litai rebuild components/NAME` remains the
one-Component entry point. The per-Component `StandardProjectLifecycleService` is
implemented and tested as an application API,
including source-only scheduling and typed artifact assembly. It also consumes
accepted-source memberships, re-indexes and re-authorizes hits, and publishes only newly
generated nodes after acceptance. Its application result proves exact
plan/cache-decision/lifecycle-result set equality, and its typed aggregate receipt can
exist only after project admission over that same membership. The initialized portable
starter uses this complete Standard path. The repository's remaining legacy sample
orchestration has not all migrated to it.

Components are inherited by descendants by default. Set `inheritable: false` in an
individual `component.md` when that Component is local teaching, qualification, or
private composition authority. It remains available to the current project and can be
copied explicitly, but `init` and `update` do not pass it downstream automatically.
This is Component policy, independent of which declared `component_roots` contains it.

The public filesystem composition root requires one provider-neutral
`ComponentCommandContract` per planned Component plus an exact local tool binding. Its
build, test, and execute commands are shell-free argument vectors whose typed path roles
are substituted only after the tool identity and locked build authority are checked.
The framework also exposes strict post-source evidence contracts for build outputs,
selected generated-test cases, execution, and Component acceptance. A public filesystem
composition now joins these contracts to production indexing, CAS-backed
accepted-source publication, and cross-process restoration with current reacceptance.
An optional filesystem Standard checkpoint store also records typed stage and retry
lineage and restores pre-acceptance source across process restart. It deliberately
replays all post-source trust gates; checkpoint evidence is diagnostic custody, not an
authorization or acceptance token.
The ordinary CLI and receipt finalization use this runtime when the project selects the
Standard binding. Automatic project-root lock discovery, link/package actions, and
root-integration acceptance still remain.

| Command | Purpose |
| --- | --- |
| `help [COMMAND ...]` | Show top-level or successively narrower installed CLI help. |
| `version check` | Require package, project, protocol, and release-tag version authority to agree. |
| `doctor` | Inspect platform-resolved user paths, native host dependencies, and coding-CLI authentication without requiring a project or invoking a model. |
| `status [--project PATH]` | Compose project authority, adopted conversion stage, Component locks, the current receipt, tracker state, host preflight, and the next operator verb in one versioned snapshot. |
| `onboard create PATH [--from URL[#REVISION]] [--refine REQUEST] [--apply --acknowledge] [--expect-plan SHA256]` | Plan creation without writes, then revalidate and call the existing init mutator only after explicit acknowledgement. |
| `onboard adopt PATH [--profile native\|convert] [--default-branch BRANCH] [--provider-delegate cursor] [--apply --acknowledge] [--expect-plan SHA256]` | Default native adoption creates a contained `litai/` profile, shows every external integration file before acknowledgement (none unless `--provider-delegate cursor` is chosen), preserves native source/build/CI in place, and establishes no build qualification. Explicit `--profile convert` quarantines existing root entries, installs root framework catalogs, and relocates retained source under `components/legacy-project-wrapper/implementation/` at `wrapped`; conversion-only options include `--from`, `--root-plan` and `--run-baseline`. |
| `onboard remove PATH [--source COMMIT --only PATH ...] [--apply --acknowledge] [--expect-plan SHA256]` | Plan or stage removal of unchanged owned files from a committed minimal native profile without committing; preserves customized files, untracked files, unrelated staging and runtime caches, and lists any selected external delegate before acknowledgement. |
| `project ci verify [PATH] --pr NUMBER` | Read the accepted base policy's configured native GitHub Actions jobs for an open same-repository PR. Refuse missing, skipped, failed, ambiguous or stale results; start no jobs and grant no merge or release authority. See [native adoption](getting-started.md). |
| `init [PATH] [--from URL[#REVISION]] [--repository-fetch-total-seconds N] [--repository-fetch-no-progress-seconds N] [--repository-fetch-connect-seconds N]` | Create a canonical project, optionally inheriting a complete repository ancestor DAG under an explicit bounded fetch policy. |
| `graph [--format text\|json\|mermaid\|dot\|svg] [--output PATH] [--kind KIND] [--provenance PROJECT] [--ownership local\|inherited] [--inheritance inheritable\|private] [--edge-kind KIND]` | Solve effective repository/catalog authority, reject cycles, filter a closed view, and export the provenance DAG. Repeat kind, provenance, and edge-kind filters for unions. |
| `update [PATH] [--apply] [--adopt-added] [--take-upstream PATH] [--keep-local PATH] [--repository-fetch-*-seconds N]` | Plan or safely apply inherited-catalog and framework-scaffold changes while preserving local authority and reporting the selected bounded fetch policy. Repeat resolution flags only for explicitly reviewed inherited-catalog paths. |
| `reparent URL[#REVISION]\|none [--apply] [--repository-fetch-*-seconds N]` | Plan or compare-and-swap an explicit repository-parent change under the selected bounded fetch policy. |
| `cache publish [--project PATH] [--target ID]` | Verify and copy immutable runtime source-cache entries into the configured committable target. |
| `config mcp show` | Read the typed operator-local MCP catalog. |
| `config mcp write --server ID[:USE]` | Atomically replace the operator-local MCP catalog with explicit server selections. |
| `config channel-parse MESSAGE [--project PATH]` | Validate an inbound recipient trailer and project binding without executing it. |
| `work record ID --title TEXT --priority P --owner TEXT --direction TEXT --conclusion TEXT --implementation TEXT --evidence TEXT [--project PATH]` | Append one validated, resumable work item to the active roadmap. Repeat checklist and dependency options as needed. |
| `work close ID [--project PATH]` | Close one work item only after every implementation and evidence checkbox is complete. |
| `task queue\|backlog\|in-progress\|stale\|show\|validate [--project PATH]` | Read-only roadmap-backed project task views and fail-closed roadmap anchor/acyclicity/state validation (ADR 0083). |
| `task milestone show\|set MILESTONE [--rollover WORK_ID=demote\|repromote\|complete] [--project PATH]` | Inspect or explicitly configure the current project milestone; changing milestones requires explicit disposition for every active task. |
| `task intake\|promote\|claim\|verify-claim\|checkpoint\|release\|reclaim\|complete ...` | Import external issues into roadmap backlog without activation, promote into the current milestone as unclaimed, claim via deterministic read-back, record durable checkpoints, explicitly reclaim >=72h inactive claims, and complete with verified roadmap checklists and evidence. |
| `worker resolve-nvidia --compatibility FILE --worker-id ID --python-abi ABI [--observations FILE] [--toolkit VERSION] [--package NAME==VERSION]` | Select the oldest compatible exact stack from retained primary-source authority and a typed worker observation; never fetch or infer compatibility. |
| `document verify --manifest FILE --component FILE` | Run the packaged independent document-pair structural, access, credential, geometry, notes, and placeholder acceptance oracle. |
| `video init MANIFEST` | Create a narrative-neutral editable course manifest without overwriting an existing file. |
| `video plan MANIFEST` | Validate scenes and bind referenced local media and evidence without running demo commands. |
| `video build MANIFEST --output DIR --font FILE [--narration recorded\|say\|espeak]` | Render a new MP4, embedded subtitles, SRT, VTT, and integrity receipt; see [instructional videos](instructional-videos.md). |
| `video verify RECEIPT [--manifest MANIFEST]` | Verify media integrity, caption timing, and optionally current source identity. |
| `skills evaluate CORPUS [--project PATH] [--fire-threshold N] [--fragile-threshold N]` | Run a synthetic prompt corpus against the real skill catalog and classify each outcome as correct/misroute/over_greedy/fragile_pass -- a behavioral check that a skill's own description would distinguish it, distinct from validate's structural checks. |
| `skills mixin add SOURCE [--project PATH] [--id ID] [--source-path PATH] [--include SPEC ...] [--exclude SPEC ...] [--override TARGET[=SOURCE] ...]` | Attach a standalone external agent-skill Git repository as a horizontal per-project mixin (ADR 0090) without changing repository lineage. Materializes local copies under `<primary-skill-root>/agent/mixins/<id>/` (enabling `litai/skills` on native-adopted projects), fails closed on skill name/path collisions unless explicitly overridden, and three-way merges moving `#revision` updates during `litai update`. |
| `skills mixin list [--project PATH]` | List tracked external skill mixins and moving catalog references recorded in `.literate/skill-mixins.json`. |
| `skills mixin remove ID [--project PATH] [--keep-local]` | Remove a tracked skill mixin, deleting only locally unmodified files by default (or keeping all local files on disk with `--keep-local`). |
| `catalog graph [--project PATH]` | Inspect the repository provenance DAG rooted at Literate AI. For a declared contained layout, discovery from an application subdirectory resolves the catalog provenance under `litai/.literate`. |
| `catalog copy SOURCE ITEM [ITEM ...] [--project PATH] [--overwrite] [--track [--id ID] [--override TARGET[=SOURCE] ...]]` | Copy selected Flavor, Skill, or Component catalog items from another Literate AI project. With `--track`, also persist the moving `#revision` selector in `.literate/skill-mixins.json` and seed `.literate/update-bases.json` (`mixin` scope) so `litai update` pulls and three-way merges future changes without changing repository lineage (ADR 0090). Exact Git commit pins fetch shallow ancestry and selected catalog directories, requesting blob filtering from the server; initialize only relevant submodules at the selected snapshot. Servers without filtering may transfer extra bytes. Provenance retains the resolved commit. A declared contained source uses `litai/.literate` for its provenance and the existing catalog paths relative to the application. Copy validates contained ancestry and checks any selected import against its recorded file identities using portable paths. The destination uses the legacy root layout. |
| `clean [--project PATH]` | Remove only the marked host-specific `OBJ_DIR`. |
| `really-clean [--project PATH]` | Ensure marked `OBJ_DIR` and generated-source `BUILD_DIR` are absent. This also removes deliberately tracked or uncommitted entries beneath `BUILD_DIR`. |
| `component migrate COMPONENT\|PROJECT [--check\|--diff]` | Non-destructively project legacy `component.json` into readable `component.md`; project mode is one preflighted transaction, preserves every legacy file, and never overwrites authored prose. |
| `lock [COMPONENT\|PROJECT] --target NAME [--flavor=+NAME ...] [--check\|--diff]` | Resolve or verify Component locks and catalog audits; an explicitly bound orchestration root also checks its repository lock, without invoking a model. |
| `lock COMPONENT --large-review start\|status\|acknowledge\|apply\|cleanup [--transaction-id ID] [--page-identity ID]` | Review a genuine lock transition larger than 512 semantic differences in bounded identity-chained pages, then perform one final revalidated atomic replacement. |
| `project validate [PATH]` | Non-mutating validation of the discovered project, catalogs, pins, skills, and generation inputs. |
| `project qualify plan COMPONENT [--project PATH] [--target NAME] [--flavor SELECTOR] [--profile FILE] [--output-root PATH] [--model MODEL]` | Plan qualification of a genuinely authored root and its complete locked graph. Bind current project reviews, model selection, Standard framework policy and sealed independent oracles without allocating output, generating source or publishing qualification (ADR 0072). |
| `project qualify apply COMPONENT --acknowledge-plan sha256:… --allow-host-execution [planning options] [--scratch-parent PATH] [--max-parallelism N] [--max-bytes N] [--recover-attempt KEY]` | Reopen and acknowledge the exact current authored plan before executing two or more clean all-node runs. Capture and replay bounded evidence, retire transaction-owned temporary runs, and atomically publish an authored reference. Private attempts and archives remain below the planned output root and are ignored by Git. Recovery verifies staged bytes under fresh current authority; it never deletes a directory from a saved path and refuses until earlier run resources are retired. A committed provider reference grants no importer permission. Ordinary retained Cargo receiving and genuine three-library diamond qualification remain tracked under #393. |
| `project tracker inspect [PATH]` | Read Git remotes and name `gh` or `glab` plus issue/review/CI/land argv. Unknown hosts skip tracker work fail closed. |
| `project lifecycle rebind-standard [PLAN] [--project PATH] [--registered-parent PATH] [--output FILE] [--apply --authorize-rebind]` | Plan an exact installed-wheel Standard first binding or update without mutation, or compare-and-swap an explicitly reviewed plan while preserving project-owned receipt authority and coordinating a registered parent. |
| `project lifecycle refresh-native-registry [PLAN] --project PATH --registered-parent PATH [--output FILE] [--apply --authorize-refresh]` | Plan or atomically apply an explicitly reviewed update to one registered child's `project_definition_identity` in the adopted parent's `.literate/native-projects.json` after a legitimate child manifest update, verifying all other registered children remain clean and retaining immutable rollback/recovery history. |
| `project layout plan [--project PATH] [--migration] [--place-forward-skills \| --place-imported-catalogs] [--place-release-policy] [--rewrite-reference PATH]` | Inventory legacy and contained project placement. Use `--migration` in a retained legacy Git project to inspect the supported manifest and producer-record moves, held paths, and unresolved references. Review each proposed reference edit by repository-relative Markdown path. |
| `project layout apply --project PATH --plan-identity SHA256 --acknowledge [--place-forward-skills \| --place-imported-catalogs] [--place-release-policy] [--rewrite-reference PATH]` | Apply the exact reviewed migration plan. Repeat the same reference approvals. The operation retains rollback data in the project's Git administration directory. |
| `project layout recover --project APPLICATION_ROOT --plan-identity SHA256 --acknowledge` | Roll back a placement using exact original bytes, modes, and file identities. Recovery requires the application Git root and refuses changed or foreign files. |
| `project native-child plan-add CHILD --selection FILE [--project PATH] [--output FILE]` | Inspect existing parent qualification and complete current child evidence, then plan an addition without building or registering the candidate. A saved plan must be outside the bound trees. |
| `project native-child plan-revise ACTIVE_CHILD CHILD --selection FILE [--project PATH] [--output FILE]` | Plan switching active membership to a distinct qualified physical revision with the same logical Component identity and changed accepted intent. Preserve the original child tree. |
| `project native-child apply PLAN --acknowledge PLAN_IDENTITY [--project PATH]` | Reopen the complete reviewed inputs and publish the registry and qualified conversion membership together. Missing or stale acknowledgement refuses. Policies requiring further execution refuse publication; no build, test receipt or consumer acceptance is manufactured. |
| `project native-child status [PUBLICATION] [--plan-identity PLAN_IDENTITY] [--attempt HANDLE] [--project PATH]` | Inspect a retained operation and its current metadata without mutation. Discovery is bounded and requires unambiguous owned records. |
| `project native-child recover PUBLICATION --acknowledge PLAN_IDENTITY --action finish\|rollback [--attempt HANDLE] [--project PATH]` | Resume an owned metadata transaction under fresh parent and child checks, or restore the original files. Foreign or mixed state remains unavailable to canonical readers until recovery succeeds. |
| `project adopt-original [--project PATH] [--apply --acknowledge --expected-plan-identity SHA256]` | Review a validated canonical project's clean Git commit/tree and explicitly select original source authority with metadata-only writes. Preserve source layout; refuse stale plans, dirty or unsafe roots, existing evidence/authority and legacy conversion transitions. This grants no execution or release admission. |
| `project convert-stage show [--project PATH]` | Read the canonical evidence-bound conversion authority state for an adopted project. |
| `project convert-stage advance --to retained\|drafted\|qualified [--project PATH]` | Advance exactly one adjacent stage after independently verifying the current receipt or Component-promotion evidence. No command silently promotes a tree. |
| `project retained-scope refresh [--project PATH] [--apply --acknowledge --expected-plan-identity SHA256]` | Review exact added/removed retained-source paths and input identities, then revalidate and rebind scope and receipt policy without changing source or historical conversion evidence. |
| `project identity migrate --from-project-id OLD [--project PATH] [--apply --acknowledge --expected-plan-identity SHA256]` | Reconcile an explicitly authored new project ID with original-source conversion authority, preserving hash-linked rename history and requiring fresh qualification. |
| `project retained-inputs SOURCE --root PATH ROLE ... --max-entries N --max-file-bytes N --max-total-bytes N --output NEW_CHECKPOINT [--prior CHECKPOINT --expected-prior-identity SHA256] [--allow-internal-symlinks] [--tree-policy faithful\|case-sensitive] [--executable PATH ...]` | Author a retained-project input manifest and save a reviewable checkpoint. Include every declared source, documentation, policy and build root. See [retained-project manifest authoring](#retained-project-manifest-authoring). |
| `project retained-harness readmit [--project PATH] [--retain-stage STAGE_ID ...] [--command-selection FILE \| --renew-command PHASE=COMMAND ...] [--apply --acknowledge --expected-plan-identity SHA256 [--allow-host-execution]] [--worker-id ID] [--worker-config PATH] [--timeout-seconds N]` | Re-inspect a retained implementation while original source still owns release authority, including at the `retained` conversion stage. A repeated `--retain-stage` carries the exact named stage from the current admitted inventory when inspection cannot rediscover it; the stage IDs and complete records are part of the reviewed plan and must be repeated unchanged on apply. Without a command selection, existing v1 readmission behavior and identities (`literate-ai/retained-harness-readmission-plan@1`) remain unchanged. Passing `--command-selection FILE` (versioned `literate-ai/retained-command-renewal-selection@1`) or repeatable `--renew-command PHASE=COMMAND` (`build`, `test`, `run`, `package`, `ci`) enters the ADR 0070 reviewed v2 command-renewal flow (`literate-ai/retained-harness-readmission-plan@2`): planning performs no target invocation or mutation, binds exact old/proposed commands, detected origins, supporting build files, source bytes, layout/ownership, locks, policies, worker bounds, and prior receipts that will cease to be current, retains every unselected admitted phase, and refuses phase removal, help-only defaults, provisioning targets, indirect paths, and foreign evidence. Applying a v2 command renewal additionally requires `--allow-host-execution`; changed command identities invalidate prior receipts for current admission while preserving their original bytes verbatim. The command qualifies the corrected direct commands and generated wrapper locally or on one exact POSIX SSH worker before atomically updating inventory, baseline, parity, generated delegation wrapper, Component lock, and receipt policy. Existing authored shim authority is preserved byte-for-byte except for one recognized generated baseline-summary paragraph; the reviewed plan exposes that paragraph's before/after facts and all shim identities. Missing or ambiguous ownership, including a summary present only in a quoted example, refuses before qualification. The plan also pins referenced authored inputs; drift after review or during qualification/publication refuses without adopting or overwriting the changed inputs. Rollback restores only still-owned exact bytes/nodes and reports unresolved recovery precisely if concurrent edits or foreign nodes are encountered. Prior lift-and-shift and conversion evidence and the current conversion stage remain immutable. Specification-authoritative projects fail closed. |
| `project relocate-implementation [NEW_DIR] [--implementation-directory DIR] [--wrapper-component COMPONENT_DIR] [--project PATH] [--apply --acknowledge --expected-plan-identity SHA256] [--recover]` | Review, apply, or explicitly recover a transactional relocation of an adopted project's retained implementation directory (including subdirectory-to-root, root-to-subdirectory, and wrapper-only moves under ADR 0057). Planning is read-only and binds exact source bytes, move geometry, occupancy checks, and framework ownership partitions. Applying requires exact `--expected-plan-identity` acknowledgement, preserves file modes, symlinks, hardlinks, and `.git`, invalidates prior qualification evidence until fresh readmission passes, and rolls back or retains explicit `--recover` custody on interruption without discarding foreign changes. |
| `project retained-cargo check --binding PATH --plan PATH --gates PATH ...` | Verify reviewed Cargo bindings, current provider authority, an explicit local or HTTPS archive, and any present packages. Report missing packages without provisioning them. See [retained Cargo provisioning](retained-cargo.md) for required review and delivery inputs. |
| `project retained-cargo materialize --binding PATH --plan PATH --gates PATH ...` | Verify the same authority and exclusively publish or reuse exact retained packages under the reviewed disposable paths. This command does not execute consumer gates or admit a receipt. |
| `project retained-cargo admit --binding PATH --plan PATH --gates PATH --test-inventory PATH --retirement PATH --reviewer-review ID --reviewed-at TIMESTAMP --acknowledge-source-retirement --allow-host-execution ...` | Reverify and materialize the reviewed package set, run the exact consumer gates and tests, require an already-absent retired source tree, and return a canonical admission receipt without deleting source. |
| `project peer-work survey --when start\|end [PATH]` | Survey green open PRs/MRs and issue ownership (surfacing assigned open issues as recommended work and keeping issues assigned only to others out of selectable work) at cycle start, or leftover worktrees and unmerged branches at cycle end. Does not delete Git state. |
| `project peer-work issue-work [PATH] --issue N [--action check\|verify\|start\|invite\|accept\|handoff\|relinquish] [--collaborator LOGIN] [--to LOGIN] [--authorize-external-write]` | Enforce GitHub assignees as durable issue work ownership (ADR 0064). Resolves identity strictly from the authenticated GitHub account (rejects `--actor`), refuses closed/unavailable issues and non-GitHub forges without local simulation, requires `--authorize-external-write` for mutations, verifies fresh readback, requires attributed invite/accept comments for multi-assignee collaboration, and preserves unrelated assignees on handoff/relinquishment. |
| `project peer-work mark --state merged\|dead --branch NAME --actor LOGIN [--reason TEXT] [--push]` | Record an exact-head lifecycle marker; `merged` proves ancestry in the default branch and `dead` requires a reason. |
| `make runner-review` / `make runner-review-record` | Report the exact sample test-runner source-closure drift, then explicitly record its reviewed identity. |
| `project peer-work gc [--apply --authorize-delete]` | Plan safe local branch/worktree collection by default; apply only after exact-marker, PR, ancestry, protected-branch, and cleanliness checks pass. |
| `project worktree location [PATH]` | Resolve the canonical repository-owned `.worktrees/` root from exact Git common-directory and registered-checkout custody. |
| `project worktree discover [PATH] [--maximum-peer-entries N]` | Read-only classification of registered checkouts and immediate canonical-checkout peers using actual Git common-directory ownership. Defaults to 256 peer entries, with a hard ceiling of 4096 and one bounded observation deadline. Distinguishes independent repositories, external registrations, missing checkouts, and contradictory or unverifiable custody. Refuses observation drift; does not audit source/history/processes, authorize retirement, create directories, move checkouts, prune registration, or delete data. |
| `project worktree create [PATH] --purpose NAME --ref REF [--branch NEW_BRANCH] [--detach]` | Atomically reserve and create a linked Git worktree strictly beneath the canonical `.worktrees/` root, ensuring `/.worktrees/` is excluded via `.git/info/exclude` without using temporary or peer directories. |
| `project worktree enforce-placement [PATH] [--maximum-peer-entries N]` | Fail closed when legacy or unregistered peer-directory worktrees exist outside the canonical `.worktrees/` placement policy. |
| `project worktree audit [PATH] --checkout DIR [--target-branch BRANCH] [--journal-root DIR]` | Perform a bounded, filter-free, double-observed semantic audit of one registered worktree (commits, ancestry/patch equivalence, staged/modified/untracked/ignored files, submodules, nested repos, locks, and active process/session custody). Grants no retirement authority. |
| `project worktree migrate [PATH] --journal-root DIR [--target-branch BRANCH] [--maximum-peer-entries N] [--include-project-worktrees]` | Discover and audit legacy worktrees into a private, immutable, resumable journal strictly outside captured source trees and Git metadata without removing any directory. |
| `project worktree dispose [PATH] --checkout DIR --journal-root DIR --decision retire\|defer\|keep --reviewer NAME --rationale TEXT [--dispositions-file FILE] [--retention-root DIR] [--target-branch BRANCH]` | Record a reviewed, digest-bound terminal disposition for one audited worktree. Verifies landed commits/files, copies retained items with SHA-256 verification outside the retiring worktree, and rejects trivial age/name-only rationales. Never retires independent clones or blocked worktrees. |
| `project worktree authorize [PATH] --checkout DIR --journal-root DIR --actor NAME --reason TEXT --audit-identity SHA256 --disposition-identity SHA256` | Bind explicit operator removal authorization to exact audited and dispositioned identities. |
| `project worktree retire [PATH] --checkout DIR --journal-root DIR` | Freshly revalidate the authorized worktree (refusing any concurrent drift, new lock, active process, or missing retained custody), perform non-force `git worktree remove`, verify post-removal absence and retained custody, and record the terminal outcome. Idempotent on resume. |
| `project worktree report [PATH] --journal-root DIR [--no-redact] [--output FILE]` | Export a redacted (by default) per-worktree migration report summarizing removed, kept, deferred, pending, refused, failed, and report-only candidates and proving every removed worktree was revalidated with all useful state accounted for. |
| `project parent checkout URL[#REVISION] [--project PATH] [--repository-fetch-*-seconds N]` | Clone or update a parent under `parents/<id>/` with submodules and Git LFS under the shared progress-aware Git deadline policy. Not lineage resolution. |
| `project ci-plan [PATH] [--mode shard\|impact\|compose]` | Detect test frameworks and emit a fail-closed shard and impact-selection plan. Unavailable mechanisms are named; missing impact maps select the full suite. |
| `project source-intelligence sync [PATH] [--binary COMMAND] [--on-demand]` | Synchronize and verify the bounded project-local artifact for an explicitly configured external provider, or (with `--on-demand` on a `provider_id: none` project) build and atomically import only `.codegraph/codegraph.db` from a private source projection without changing project policy. |
| `project source-intelligence check [PATH] [--binary COMMAND] [--on-demand]` | Verify the external provider, current source binding, and project-local artifact without changing the project (`--on-demand` allows explicit read-only checking when `provider_id` is `none`). |
| `project documentation-update [PATH] [--apply --allow-model-egress] [--model MODEL]` | Produce a deterministic, read-only documentation-drift plan by default; with both explicit authorizations, request bounded documentation-only replacements from the selected coding CLI. |
| `project documentation-review [PATH] [--record] [--require-current]` | Calculate the exact marker for the current reviewed authority and documentation graph; `--record` atomically replaces the one existing marker and verifies it became current. `--require-current` is an opt-in legacy diagnostic that refuses a stale or missing marker; ordinary validation and release do not require it. |
| `docs impact [PATH] [--base REF] [--changed-file PATH ...]` | Compute affected documentation, matched [impact-map](../impact-map.json) rules, 1-hop link neighbors, and unmapped public surfaces for a diff or explicit changed-file list. |
| `docs check [PATH] [--changed \| --all] [--base REF] [--changed-file PATH ...]` | Validate the project documentation graph, links, anchors, and optional cached Mermaid diagrams (`--all` by default; `--changed` scopes reporting to impacted docs). |
| `project agent-entrypoints [PATH]` | Audit owned coding-agent delegates against the declared onboarding skill without writes; exit 1 reports missing, stale or unsafe entries requiring reviewed authored repair. |
| `project parent-readme [PATH] [--apply] [--browser-url REPOSITORY=URL]` | Plan or reconcile root README links to validated direct parents using the installed framework runtime; preserve authored content and require explicit browser identity for local-only parents. |
| `spec scxml-review CHART [--trace SIDECAR ...]` | Read-only bounded structural validation and supported-subset trace replay for one exact SCXML 1.0 chart and its explicit JSON sidecars. |
| `project test-receipt promote-retained CANDIDATE --retained-project MANIFEST --retained-project-profile PROFILE --custody-root DIR --retained-receipt IDENTITY --promotion-evidence IDENTITY [--plan IDENTITY] [--target ID] [--worker ID] [--dry-run] [--project PATH]` | Reopen one completed original-source retained-project run through the canonical readers and verify its live-captured promotion evidence, exact commands, observations, runner, current inputs, policies and SBOM. Execute nothing; write only an exclusively created finalized candidate after currentness checks. `--dry-run` creates no candidate, locks, caches or temporary files. Refuse missing facts, stale or changed authority, skipped tests, runner/suite mismatches, insufficient evidence/counts and required operational-cache evidence that the run cannot supply. Keep `project test-receipt update` as the separate admission step. |
| `project test-receipt run-retained CANDIDATE [--project PATH] [--evidence PATH] [--worker-id ID] [--worker-config PATH] [--timeout-seconds N] [--known-failure-report PATH] [--harness-workspace-link DESTINATION=SOURCE ...]` | Execute a qualified converted project's exact admitted harness in a disposable authored-source copy and emit one outer-finalized candidate plus external run evidence. `local` remains controller-local; every other ID must select an exact configured POSIX SSH worker. Explicit Linux, macOS and FreeBSD SSH workers preserve their native OS identity; the receiver checks that OS and any configured CPU architecture before executing commands. Admitted `uv` stages and Ninja declarations in their evidence scripts require a native optional tool provider. The current provider requires Linux with an explicit `x86_64` or `amd64` CPU architecture and supplies pinned, digest-verified binaries without changing the worker installation. Unsupported OS/architecture combinations refuse before transfer, and receivers independently reject foreign tool archives. Source-only harnesses require no optional provider. External sibling projections remain local-only in this first remote slice. |
| `project test-receipt update CANDIDATE [--project PATH]` | Atomically replace the configured receipt with an exact passing candidate. |
| `project test-receipt check CANDIDATE [--project PATH]` | Require the configured receipt to equal an exact tested candidate. |
| `project test-receipt require-current [--project PATH]` | Require a canonical committed receipt bound to the complete current authority revision. |
| `project test-receipt verify-evidence PLAN --policy POLICY --revocations REVOCATIONS ...` | Authenticate a complete retained graph against independent authority and explicit signed-store mappings, without writing a receipt. |
| `project test-receipt publish-evidence PLAN --policy POLICY --revocations REVOCATIONS --bundle-store PATH --retention ENVELOPE ...` | Retain a complete verified bundle and atomically publish its freshly reverified current map. |
| `project test-receipt require-current-evidence PLAN --policy POLICY --revocations REVOCATIONS --bundle-store PATH ...` | Authenticate the configured current receipt with no unsigned fallback or alternate-map override. |
| `project test-checkpoint inspect --state PATH [--suite ID] [--project PATH]` | List the typed retained-failure annotations in one repair checkpoint. |
| `project test-checkpoint annotate --state PATH --pin ID --test-key KEY ...` | Add or replace one operator-authored exact failure annotation with context, evidence, cause, and revalidation policy. |
| `project test-checkpoint revalidate --state PATH --pin ID --test-key KEY` | Force the next exact repair run to execute an annotated test; a successful result clears that annotation. |
| `project test-checkpoint clear --state PATH --pin ID --test-key KEY` | Explicitly remove one exact retained-failure annotation. |
| `project test-checkpoint import REPORT --state PATH [--release-evidence]` | Reconcile strict external-runner per-test events, persist typed totals, and return nonzero for ordinary or known failures. |
| `plan COMPONENT [--target NAME] [--flavor=+NAME ...] [--model MODEL]` | Validate the current lock and inspect every generation input and lexical model binding without invoking a coding CLI. |
| `generate COMPONENT --output DIR [--target NAME] [--flavor=+NAME ...] [--model MODEL]` | Generate a complete source tree from the current Component lock and asserted Flavor/model selection. |
| `build [COMPONENT] [--target NAME] [--model MODEL] [--worker ID] [--worker-param NAME=VALUE ...] [--worker-timeout-seconds N] [--worker-health-config PATH]` | Run the current specification-led lifecycle and retain a runnable artifact bound to the exact generation target, model-scope set, and execution worker. An explicit health policy performs bounded admission before substantial work and rechecks failures. |
| `test [COMPONENT] [--target NAME] [--model MODEL] [--worker ID] [--worker-param NAME=VALUE ...] [--worker-timeout-seconds N] [--worker-health-config PATH]` | Require the current generated tests and independent acceptance gates through the same build lifecycle and model-scope set, including optional bounded worker-health admission. |
| `test impact [--repository PATH] [--base-ref REF] [--paths PATH ...]` | Plan source-based unittest selection and optional pin reuse. A broad or invalid input escalates to a fresh full run. |
| `test fast-check [--repository PATH] [--base-ref REF] [--paths PATH ...] [--no-pin-cache]` | Run the local feedback gate: lint, contract, and impact-selected tests, with optional reuse of freshly passed modules. Use `test -- impact` or `test -- fast-check` if a legacy Component has one of those names. |
| `build`, `test` or `rebuild --project PATH --retained-project MANIFEST --retained-project-profile PROFILE [--retained-project-plan] [--authorize-retained-project SHA256 --allow-host-execution] [--retain-promotion-evidence] [--build-dir DIR] [--obj-dir DIR]` | Use the existing complete original-source retained lifecycle. Planning is read-only; execution preserves retained receipt/custody and does not create a generated runnable export. With `--retain-promotion-evidence`, an actual authorized run also returns the `promotion_evidence` BlobRef. Pass its digest as `sha256:DIGEST` to `promote-retained --promotion-evidence`, together with that run's `custody_root` and `retained_receipt_identity`; the evidence flag does not authorize execution. Profile overrides and partial Component scope refuse. |
| `run [COMPONENT] [--entrypoint NAME] [--target NAME] [--worker ID] [--flavor SELECTOR ...] [ARGUMENT ...]` | Execute the selected retained entrypoint only when its target profile, worker, and immutable generation authority match the request; omission selects the first declared entrypoint. |
| `worker health --worker-id ID --health-config PATH [--worker-config PATH] [--job-identity SHA256] [--alert-state PATH]` | Bounded storage and optional sustained CPU/memory/paging/GPU inspection with explicit unknowns, deficit alerts and proceed/hold/recheck decisions. Disk incidents automatically run the configured read-only cleanup investigation. An alert-state file only deduplicates reporting; it authorizes neither dispatch nor cleanup. |
| `worker cleanup plan --worker-id ID --health-config PATH [--worker-config PATH]` | Re-run the bounded configured candidate scan and emit only exact proved-inactive target identities, measurements, ownership evidence and recovery cost. Planning is read-only and explicitly reports that deletion is unauthorized. |
| `worker cleanup apply --worker-id ID --health-config PATH --authorization PATH [--worker-config PATH]` | On the exact local worker, require a current authorization bound to worker, policy, proposal, target IDs, supported operation and expiry; revalidate candidates, invoke only the configured exact-target tool, then report measured capacity recovery. Remote apply remains unsupported rather than acting on controller paths. |
| `worker list [--worker-config PATH]` | List validated entries in the private worker catalog. |
| `worker show WORKER_ID [--worker-config PATH]` | Inspect one configured worker. |
| `worker add WORKER_ID [--file FILE] [--worker-config PATH]` | Add a validated worker using an atomic private-catalog write. |
| `worker update WORKER_ID [--file FILE] [--worker-config PATH]` | Update supplied fields or replace a complete definition, with optional identity protection. |
| `worker remove WORKER_ID [--worker-config PATH]` | Remove a private worker entry with optional identity protection. |
| `worker test (--worker-id ID ... \| --all) [--worker-config PATH]` | Test selected SSH connections and report each result independently. |
| `worker probe (--worker-id ID ... \| --all) [--worker-config PATH] [--output PATH] [--dry-run]` | Probe private workers concurrently for bounded OS, CPU, memory, and GPU observations without changing their authored routing requirements. |
| `verify [PATH]` | Check declared project authority without writing, building, or invoking a model. |
| `learn RUN` | Produce a read-only proposal for placing one evidence-backed lesson in Component, Flavor, Skill, workflow, routing, test, or framework authority. |
| `package plan [COMPONENT] [--target NAME] [--flavor SELECTOR ...] [--model MODEL]` | Project every selected `package.*` Flavor, specification identity, Component lock, and input closure into a content-identified multi-provider declaration. It invokes no model or package tool and authorizes neither construction nor publication. |
| `package build [COMPONENT] ... --allow-host-execution` | Run the complete Standard generation/build/test/execution/independent-acceptance lifecycle, then construct every selected implemented native format from the exact accepted closure beneath `OBJ_DIR`. Pip wheels and Conan cache archives are implemented; no registry write or installation is authorized. |
| `package verify [COMPONENT] ...` | Reopen the retained batch, exact plans, materialized inputs, and native bytes. Wheel metadata and hashes are checked directly; Conan archives are restored into a fresh isolated cache and the exact package reference is required. |
| `release contributions sweep [--project PATH] [--version VERSION] [--current-milestone NAME] [--remote NAME] [--default-branch NAME] [--require-ready]` | Refresh and inventory current tracker items, reviews, unmerged branches, durable exact-head lifecycle markers, and attached worktrees; optionally fail unless all work is dispositioned and included items are closed. |
| `release contributions disposition --kind issue\|review --number N --version VERSION --decision include\|defer --milestone NAME --reason TEXT [--branch NAME ...] --authorize-external-write` | Set one tracker milestone and append the matching machine-readable release disposition; this is the explicitly authorized mutating half of the continuous sweep. |
| `release plan (--bump patch\|minor\|major \| --version VERSION)` | Read the project policy and emit a content-identified release plan without mutation. When the policy names `default_branch`, a plan from that trunk records `release_line.create: true` only if `release/<major>.<minor>.x` for the planned version is absent. |
| `release prepare PLAN` | Update only the plan's declared version and changelog authority; never commit, tag, push, or publish. When `release_line.create` is true, create that branch from the plan revision, check it out, then write. |
| `release check PLAN [--output FILE] [--target local\|github\|tiered]` | Require one exact clean prepared commit, constrain its diff, and run the declared gate into a compact prepared-release record. When the release policy declares `qualification`, every platform x action cell is covered by this host first, then `workers.json` workers, then CI only when needed or mandatory; the host and worker gates run concurrently. |
| `release qualify [--output FILE]` | Cover the release policy's platform x action matrix at exact clean `HEAD`, preferring this host, then workers, then CI, and write a revision-bound qualification record. |
| `release publish PREPARED --authorize-external-write` | Revalidate the prepared commit, create and push its tag without force, then invoke the optional provider adapter. GitHub publication and verification require prerelease status to match the prepared version; unpublished drafts remain invalid. |
| `release verify-published PREPARED` | Read-only: require the remote annotated tag, release-line branch, and optional GitHub release to match the prepared identity. Never retags. |
| `release backport COMMIT... --to BRANCH [--from REF]` | Cherry-pick already-landed commit(s) onto a release branch in an isolated worktree, creating the branch from `--from` first if it doesn't exist yet. Never pushes. |
| `release backport-status BRANCH [--against REF]` | List commits on `--against` (default `HEAD`) not yet cherry-picked onto `BRANCH`, using patch-id equivalence so already-backported fixes drop off the list even though cherry-pick gives them a new SHA. |
| `release rc --version VERSION [--qualification FILE] --authorize-external-write` | Create and push an annotated release-candidate tag only from exact `main` HEAD for the configured Pre-release target, after green CI or a qualification record that covers every platform and action without CI. |
| `release state [--project PATH]` | Read Free/Pre-release state, target, branch, writability, release-line lockdown, and patch authorization mode. |
| `release state set --mode free\|pre-release [--pre-release-version MAJOR.MINOR]` | Atomically set the release state as a README Release Engineer; Pre-release requires the target and Free forbids it. |
| `rebuild SPECIFICATION --project PATH --runtime-root DIR --candidate-receipt FILE --allow-host-execution [--build-dir DIR] [--obj-dir DIR] [--flavor=+NAME ...] [--model MODEL]` | Run the project-authorized complete SDLC under one enclosing model default and validate its external passing-receipt candidate. |
| `attest SOURCE --signer ID --machine ID --key FILE` | Sign the exact local source inventory. |
| `skills [--skills-root DIR]` | List an explicit inverse-skill catalog, or packaged reviewed skills by default. |
| `format CORPUS --id-prefix ID [--check\|--write]` | Preview canonical layered-spec formatting by default, check without mutation, or explicitly write canonical Markdown frontmatter and line endings. Supporting JSON remains byte-exact. |


Before the authorized retained-project run, request `--retained-project-plan`
to inspect the validated runner identity and schema when a test policy is present.
For promotion, explicitly add `--retain-promotion-evidence` to the authorized live
run and retain its returned `promotion_evidence` identity. Historical runs without
those genuine captured facts cannot acquire them through promotion. No grant,
reservation or live admission is reconstructed from saved records.

Promotion capture and historical reads accept optional tighter
`--promotion-maximum-metadata-bytes`, `--promotion-maximum-memory-bytes`,
`--promotion-maximum-document-bytes`, `--promotion-maximum-payload-bytes`,
`--promotion-max-closure-steps` and `--promotion-timeout-seconds` limits. The
canonical ceilings remain 128 MiB metadata, 2 GiB accounted memory, 64 MiB per
document, 8 GiB aggregate streamed payload, one million closure steps and 300
seconds. Source/output manifests and auxiliary custody keep their existing,
possibly tighter limits. These options grant no execution or new scope.

Retained-project planning and promotion use strict read-only authority observation.
A required source-intelligence provider without a supported pure-read path refuses
before provider execution; an advisory provider remains unavailable and an off
provider remains off. Ordinary provider synchronization keeps its existing behavior.


For source-built SDK inputs, the explicit
`literate-ai/retained-project-sdk-selection-policy@1` policy binds each
`component_lock_identity`, `selection_identity`, `snapshot_identity` and `prefix`.
These are exact expected contents and placement, not producer admission. Planning
is read-only. Execution first requires the exact plan and host acknowledgment,
then builds the selected SDKs through the existing source/policy owners and checks
the complete snapshot closure. It retains fresh SDK command grants, currentness,
revocation and independent acceptance evidence. The preceding run-bound SDK policy
keeps its exact identity and refusal semantics; a public invocation requires the
selection policy to obtain fresh producers.

SDK command grants must remain valid through the command's actual teardown and
postcheck. Successful evidence retention creates an in-process completed scope,
which cannot authorize another command or be reconstructed from records. Later
PACKAGE checks still revalidate live producer, runtime, tool and context owners
and current revocations, even if the completed command's grant has since expired.
Version 2 final-check evidence records the current observation time separately
from the exact successful command postcheck time; its independent inspector
validates both. Version 1 evidence retains its original expiry semantics.


| `validate CORPUS --id-prefix ID` | Non-mutating validation of derived IDs, parents, references, and effective context. |
| `explain CORPUS --id-prefix ID [--node ID]` | Explain the full derived corpus graph or one node's effective context without mutation. |
| `derive CASE_OR_SOURCE [--translator static]` | Produce a reviewable draft bundle with the static translator. `--translator coding-cli` is refused. |
| `audit CASE_OR_SOURCE --baseline FILE [--translator static]` | Compare derived behavior with a baseline. `--translator coding-cli` is refused. |
| `review BUNDLE [--component-graph FILE]` | Record resolutions and optionally sign the review. A standalone static project promotion requires one explicit source-bound Component graph whose identity is covered by the review signature. |
| `accept CASE_OR_SOURCE BUNDLE --review FILE --target DIR [--project-target DIR\|--integrate-project ADOPTED_ROOT] [--root-project] [--plan-native-child-replacement\|--replace-native-child PLAN] [--qualification-target NAME] [--flavor=+NAME ...]` | Verify and promote reviewed artifacts to intent authority; optionally create a standalone source-free Component project or register one beneath an existing retained adopted root, explicitly plan/apply replacement of an unqualified child, pin a qualification profile, and resolve the exact target/Flavor Component lock without generating source. |
| `qualify COMPONENT --source DIR --profile FILE --output FILE --key FILE --signer ID --target NAME [--flavor=+NAME ...] --allow-host-execution` | Require the current exact Component lock, then run the historical clean generation/build/test/parity path. Version-1 evidence remains non-authorizing; only complete typed evidence from a trusted lifecycle adapter can enter locked v2 admission. |
| `refresh CASE_OR_SOURCE --previous FILE` | Incrementally rederive, optionally naming changed paths. |
| `conformance CASE` | Run one deterministic descriptor-based conformance case. |
| `coverage BUNDLE` | Summarize coverage and blocking uncertainty. |
| `diff LEFT RIGHT` | Compare two result bundles. |

Ordinary `lock`, `lock --check`, and `lock --diff` retain the 512-difference limit and
write nothing when it is exceeded. For an existing stale lock with a larger genuine
transition, use `--large-review start` with the exact target and ordered Flavor
selectors. A start result returns a transaction identity and the first page. Pass that
page's exact identity to `--large-review acknowledge`; each successful acknowledgement
returns the next page until `ready` is true. `status` resumes the same immutable
transaction, `apply` re-resolves all authority and atomically publishes the complete
lock/audit pair, and `cleanup` explicitly removes abandoned derived state. Status,
acknowledge, apply, and cleanup require `--transaction-id`; acknowledge additionally
requires `--page-identity`. Authority or policy drift, skipped/reordered/replayed pages,
tampering, and incomplete review fail closed. Transaction state lives beneath the
ignored `OBJ_DIR` and no intermediate operation writes a partial lock.

Packaging is deliberately multi-value. Repeat `--flavor` to select every compatible
format needed by the repository's user communities, for example
`--flavor=+package-pip --flavor=+package-conan`. These providers produce independent
package plans; selecting one does not subtract another. Target constraints still fail
before generation: apt is Linux-only, Homebrew is macOS-only, and WinGet and Chocolatey
are Windows-only. Pip wheels, Conan and `+package-zip` are portable selections.
ZIP does not require a language ecosystem and includes both source and resolved
CycloneDX SBOMs with the accepted payload and specification.

Planning is intentionally cheap and read-only. Building is intentionally not: it first
requires the same accepted artifact, generated-test, application-execution, independent
acceptance, and resolved-CycloneDX evidence as an ordinary Standard lifecycle.
The package batch embeds the human-authored Component specification and resolved SBOM
beside the accepted products and is content-addressed under
`OBJ_DIR/packages/<batch-digest>`. `package verify` performs no publication and does not
trust the build process's in-memory adapter state.

`--target` always names the generation/Flavor profile; it never chooses a machine.
`--worker` resolves one exact ID from private user `workers.json` (or an absolute
`LITAI_WORKER_CONFIG`/`--worker-config`), and each `--worker-param` must be declared by
that worker. Omitting `--worker` creates the exact implicit local worker. Local and
`command` workers execute through the same typed lifecycle boundary. A command receives
one canonical `execution-dispatch-request` over standard input, or through its one
whole-argument `{request_file}` placeholder, and must return one canonical result on
standard output. It owns scheduling and provisioning; LitAI owns validation and the
bounded timeout. A bounded SSH worker receives the same request plus a verified source
archive. Its fixed one-MiB stdout control result contains only status, request/worker/
artifact/evidence identities, observed facts, canonical manifest and bundle digests and
sizes, the fixed `staged:remote-evidence.tar.gz` transfer handle, and a bounded redacted
summary. It never embeds the file manifest, logs, stage payloads, or opaque compressed
JSON. The coordinator downloads the bundle, verifies the declared bundle and manifest
sizes and digests, independently verifies every listed file, and imports it into
`OBJ_DIR/remote-evidence-cas` before accepting a custody receipt. Worker-local CAS paths
are never coordinator evidence.

Fine-grained command and SSH action routing is under 1.2 qualification. A private worker can
opt into its capability probe with
`"action_protocol": "literate-ai/lifecycle-action-wire@1"`; omitting this field retains
the existing worker document and identity. SSH workers additionally declare
`action_command`, a literal argv array naming their worker-owned action receiver.
Explicit FreeBSD action workers invoke that argv through the native SSH command
shell without interactive Bash. Use executable paths available in that native
environment; absolute paths avoid reliance on login-dotfile tool discovery.
This is separate from `lifecycle_executable`; legacy SSH workers remain ineligible.
The receiver's private environment owns its identity and credentials. SSH requests
travel over stdin, and controller environment bindings are not forwarded to that
receiver. Configured SSH agent authentication remains available to the local transport.
The one-shot action receiver supports `--describe`, `--describe-hardware`,
`--describe-tools`, `--describe-tool-dependencies`, `--verify-tool-selectors`,
`--describe-finalize-grant`, `--observe-telemetry`, and stdin or `--request-file`
input, with private worker identity, CAS, and workspace bindings. To configure
private `BUILD`, `TEST`, `EXECUTE`, `ACCEPT`, `PACKAGE`, and `FINALIZE` tool workers
without writing framework-internal custody code, pass `--config /private/receiver.json`
to either `python -I -m literate_ai.standard_receiver` or
`python -I -m literate_ai.action_worker`. The receiver configuration uses the
`literate-ai/standard-receiver@1` schema:

| Field | Value |
| --- | --- |
| `schema` | `literate-ai/standard-receiver@1` |
| `cas` | Absolute private worker CAS directory |
| `workspace` | Absolute private worker workspace directory |
| `phases` | Non-empty unique subset of `BUILD`, `TEST`, `EXECUTE`, `ACCEPT`, `PACKAGE`, `FINALIZE` |
| `tools` | Exact `python` and `make` absolute argv arrays measured at startup and rechecked at every action boundary |
| `extra_tools` | Optional map of additional non-core tool names to absolute argv arrays, observed and rechecked identically to `tools` |
| `child_environment` | Private environment map for supervised phase child processes |
| `contract_policy` | Accepted contract policy (`portable-starter@1`) |
| `source` | Optional HTTP source CAS (`url`, optional `token_env`, optional `allow_http`) |
| `finalize` | Required iff `FINALIZE` is in `phases`: `grant_path` and `oracle` (`component`, `path`) outside `cas` and `workspace` |
| `dependency_cache` | Optional persistent dependency-fact cache path outside `cas` and `workspace` |

Run `python -I -m literate_ai.standard_receiver --config /private/receiver.json --print-profiles`
to inspect the exact `sha256:` profile and toolchain identities to pin in controller
configuration. When `--config` is passed to `action_worker` or `standard_receiver`,
storage and identity CLI flags (`--cas`, `--workspace`, `--source-cas-url`,
`--source-token-env`, `--allow-http`, `--worker-identity-env`) are refused so requests
and wrapper arguments cannot override private operator custody. When a `kind: command`
worker declares `"action_protocol": "literate-ai/lifecycle-action-wire@1"`, `litai build --worker <id>`
and `litai test --worker <id>` route through the configured action-wire receiver
using `action-execution.json` and fail closed with `action_build.not_configured` or
`action_test.not_configured` if the receiver does not advertise the required phases.
Capability observations bind the challenge, worker, Python receiver code and runtime
identities, supported phases, toolchains, and configured source handoff.

Standard rebuild selects configured action-wire workers automatically when the optional private
`action-execution.json` exists under the user configuration root. Override that path
with `LITAI_ACTION_EXECUTION_CONFIG`. Fields are required unless marked optional:

| Field | Value |
| --- | --- |
| `schema` | `literate-ai/private-action-execution@1` |
| `source_cas_root` | Absolute controller publication directory outside project authority |
| `source_handoff` | `filesystem-cas` for shared custody, or `http-cas` for the worker's configured source service |
| `duration_seconds` | Whole action-pool lifetime, from 1 through 86400 seconds |
| `maximum_hardware_age_seconds` | Maximum hardware-observation age, from 1 through 86400 seconds |
| `health_configurations` | Map of worker IDs to absolute private health-policy file paths |
| `result_sources` | Optional map of worker IDs to explicit result transports; required for every selected remote phase that returns artifacts or evidence |
| `finalize` | Optional pinned `profile_identity` and named `verifier` policy for remote project finalization |

A result transport is `{"kind":"shared-cas"}` when worker artifacts are available
in `source_cas_root`, or `{"kind":"http-cas","endpoint":"https://cache.example/cas"}`
for a separate worker result CAS. HTTP entries may name `token_env` for a bearer-token
environment binding and set `allow_http: true` for an explicitly selected plaintext
LAN service. The default requires HTTPS. These services must already exist; Literate
AI does not create them or infer result endpoints from source upload configuration.
Configured BUILD is selected automatically, shares INDEX worker capacity, and verifies
result bytes before artifact admission. A worker advertising BUILD without explicit
result transport is refused. Full remote provider/SDK runtime qualification remains
unfinished in the current development line.

Remote FINALIZE policy has exactly two fields: `profile_identity` is the reviewed
configured worker profile's `sha256:` identity, and `verifier` is
`portable-application@1`. This selects the controller's built-in verifier for a
single portable application, using the independent acceptance oracle supplied by
the normal Standard rebuild path. The controller reopens the exact package and
root generated-test source before checking returned evidence. Other runtime kinds
require additional verifiers and currently refuse this policy. The profile must
be pinned from trusted worker configuration; a capability advertisement alone does
not establish trust. A selected policy without an admitted FINALIZE worker refuses
instead of switching to local finalization. Command LINK and explicit result
transport are also required. Changed private configuration invalidates verification.
This policy does not configure worker startup or issue execution grants; production
grant wiring and full CLI rebuild qualification remain under development.

The existing worker-catalog path override still applies. Automatic admission collects
live hardware from matching, explicitly opted-in command or SSH workers with a configured
health policy. It does not require a persisted hardware-observation file. Only
eligible action workers with fresh observations, matching
capabilities, and passing health admission receive indexing work. The source service
must expose the configured controller CAS; this configuration does not start a service.
Configuration and health-policy changes refuse the current admission. Missing default
configuration preserves local indexing; explicitly missing or invalid configuration
refuses instead of falling back. Refresh opted-in command-worker hardware through
`litai worker probe`: the receiver collects its own platform facts and the controller
verifies the exact request, worker, and receiver code before writing observations.
The stored timestamp is the controller probe start, conservatively including transit
and collection time. Legacy commands remain unsupported for hardware probes.
Automatic indexing caches its live observations only within the configured freshness
window and refreshes them after expiry. Unavailable workers are excluded; changed
hardware facts invalidate existing admission even when the new observation is fresh.
The public probe output remains an operator report at the configured observation path.
Other lifecycle phases keep their current routes.

A successful command-worker build or test must publish an `artifact-export`
`ContentReference`: a credential-free, query-free durable URI plus exact content
identity. LitAI records that reference under `_build/artifacts/`, and `run` returns it in
the next request together with the application arguments. Build/test/run share an
authority identity over Component, project/source/specification/Flavor/toolchain
requirements, worker, and parameters. If any of those inputs changes, `run`
fails with `artifact_export.authority_stale` and requires a rebuild. Successful results
also report exact observed toolchain identities and bounded stdout/stderr. Secrets may
enter only through worker environment bindings and never enter requests or exports.

SSH lifecycle failure diagnostics follow the same custody path as successful evidence.
The worker records the public error and nested cause under the explicit
`literate-ai-secret-private-paths-v1` redaction policy before returning only its compact
summary; the complete redacted diagnostic remains referenced inside the bundle. Attempt
workspaces remain intact until `worker acknowledge` proves the exact manifest and bundle
identities were imported. Cleanup and acknowledgement are idempotent and bounded; a
failed or disconnected transfer or acknowledgement fails the cell closed and retains
worker custody for an exact retry.

Refresh changing host capacity with `litai worker probe --all`. The command uses
platform-native, non-interactive probes over the declared local or SSH transport and
writes `worker-observations.json` atomically beneath the resolved user state root. Use
`--dry-run` to inspect the complete typed result without writing.
Observed CPU architecture, physical/logical cores, memory, and GPU devices are inventory,
not requested minimums. On Linux and Windows an absent `nvidia-smi` records no
discoverable NVIDIA GPU, while an installed command whose device query fails records a
degraded state and cannot satisfy CUDA eligibility. macOS reports NVIDIA probing as not
applicable and may retain its native Apple GPU inventory. Command dispatchers require a
future explicit observation protocol and fail closed today; Literate AI does not infer
fleet ranking or provisioning policy from these facts.

Before a live qualification run, use `litai worker verify-model` to resolve the
configured coding CLI and model and execute one bounded, non-source-writing preflight.
It fails before generation when the model identifier is unavailable. This command is
explicitly live; ordinary `make python-check` verification does not invoke it.

`litai worker align [--all | --worker-id ID ...] [--apply] [--skip-model]` checks each
configured worker against two declared sources of expectations. The repository's
`literate.worker-template.json` declares commands per OS family, a minimum Python and
free disk, and Windows tool locations off `PATH`. Your private `worker-alignment.json`
(reported by `litai config paths`) declares files every worker must hold, from source
paths you choose, with `secret: true` for credentials, and the argv that installs each
missing command per OS family. It also checks the coding CLI and model from your
project-scoped test configuration with one live call per worker. Both the coding
CLI help probe and model request use the executable found by inventory, including
declared Windows locations outside `PATH`;
ordinary `PATH` discovery retains priority. Alignment does not change `PATH` or
reinstall a tool merely to run that check. Inspection is
read-only; findings carry remediations and the exit status is nonzero until every
worker is aligned. When a platform declares Git or Git LFS, including `git.exe` or
`git-lfs.exe`, alignment checks both tools against the packaged os-base requirements:
Git >=2.43,<3 and Git LFS >=3.2,<4. It probes each selected executable with a five-minute
budget; failed or unreadable versions remain incompatible. Templates that declare
only a coding CLI do not add repository tools. `--apply` runs only your declared
installs for missing commands or incompatible repository tools and replaces only
files whose bytes differ, after backing up the previous copy. It
then inspects again. Secret contents never appear in reports; only hash prefixes do.
Align never deletes worker data; low disk points to `litai worker health` and
`litai worker cleanup`.

Local alignment files must be regular files of at most 64 MiB. Each capture has
its own ten-second read deadline, including opening the source. A stalled source
is reported as `source-timeout`; it never establishes alignment. Synchronization
captures the source before preparing or backing up the worker destination and
copies only that private capture. File contents are omitted from diagnostics.


`BUILD_DIR` defaults to `generated/` beneath the project. `OBJ_DIR` defaults to
`_build/` beneath the project. Export either to place its cache elsewhere; relative values remain
project-relative. Explicit values travel through the lifecycle driver's allowlisted
environment and enter the outer rebuild request binding. They choose storage location,
not derivation validity.

Every timed `litai` command records a JSON-Lines performance span under the
operator state root, at `performance/<object-root-key>/<run-id>.jsonl`. The key
is the SHA-256 of the normalized absolute selected `OBJ_DIR`; explicit
`--obj-dir` wins over the environment. Spans include schema, run id, stage,
target kind/id, coding CLI,
model, ISO 8601 start/end, duration in milliseconds, pass/fail, and a typed error code
when it failed. A `litai release check --target local` fan-out additionally records one
span per dispatched worker (`release.check.worker`, target kind `worker`), so a full
fleet run's per-machine timing lands in the same log as every other command's. This
telemetry is diagnostic, not authority — a read-only or missing `OBJ_DIR` never fails the
run it observes, and unreadable log lines are skipped rather than raised. Inspect it with:

```bash
litai perf show                          # a table aggregated by stage (default)
litai perf show --group-by target_id     # per-Component/per-worker breakdown
litai perf show --group-by coding_cli --stage cli.build
litai perf show --run-id <run-id>        # one recorded run only
litai perf chart --output _build/perf.svg --group-by stage
```

`litai perf chart` renders a dependency-free SVG bar chart (no new third-party graphing
library); each bar shows the group's total duration and span count.

New spans survive `make clean`/`really-clean` and never initialize or write into
project or object-cache roots. `LITAI_STATE_DIR` selects the operator-state
namespace; different values isolate diagnostics. An unsafe or unavailable state
sink cannot fail the observed command. A state sink inside the selected object
root or an explicitly supplied project root is refused to preserve that boundary.

Reports combine new spans with any existing `OBJ_DIR/.litai/perf` logs.
`litai --json perf show` lists both locations in `log_directories`. To archive
logs, copy the desired literal directory from that list, then report on it with:

```bash
litai perf show --dir ~/litai-perf-archive/run --group-by target_id
```

`--dir` names the exact directory holding the `*.jsonl` span files (the archived
copy itself, not a project root) and bypasses `--project`/`OBJ_DIR` resolution
entirely.

Longitudinal SDLC performance telemetry (ADR 0089) persists project-keyed run records in
`<LITAI_STATE_DIR>/projects/<project_id>/perf-ledger.ndjson` (surviving `make clean`,
`OBJ_DIR` resets, and worktree creation) alongside sanitized portable per-release
snapshots (`sdlc-release-performance-snapshot@1`). `litai release check` records
its completed evidence in the project ledger. Time without a measured
attribution remains in the `unattributed` bucket.

```bash
litai perf diff --baseline <ref> --candidate <ref> [--operation CLASS] [--platform CELL] [--cache-regime REGIME] [--allow-mixed-cache]
litai perf trend [--operation CLASS] [--platform CELL] [--window N] [--by-release]
litai perf explain --baseline <ref> --candidate <ref>
litai perf snapshot --release <version> [--output PATH]
litai render html --surface performance-longitudinal --view longitudinal --external-asset-policy inline-only --output _build/perf-longitudinal.html
```

`litai perf diff` fails closed on mismatched operation class, platform cell, execution
topology, cache regime (unless `--allow-mixed-cache` is explicitly passed), timing
defects, or `>25%` unattributed wall time, and classifies changes into mutually
exclusive attribution buckets (`litai_control_plane`, `application_execution`,
`infrastructure_transport`, `unattributed`) versus `scope_proportional`.

`derive` and `audit` accept `--attestation` and `--trust-key`. `review` accepts repeated
`--resolve` values and an optional signing `--key`. `refresh` accepts repeated
`--changed-path` values. Derivation, refresh, conformance, and skill listing accept
`--skills-root` where shown by help; `--skills` remains a compatibility alias.

`derive` and `audit` default to the local deterministic `static` translator.
`--translator coding-cli` fails closed with
`model_translation.source_intelligence_disabled`. `CODING_CLI`, `--model`, and
`--model-evidence-byte-budget` do not select a model for inverse translation.
Case descriptors stay deterministic and reject model options.

Wire identities are immutable once published. The source-intelligence separation
therefore writes v2 project, lifecycle-driver, source-cache, and rebuild-cache records;
their frozen v1 shapes remain in the catalog with explicit readers that migrate into
the current in-memory contracts. A field or semantic change never silently reuses a
v1 schema URI. `schemas/v2/compatibility.json` is the fail-closed inventory of every
current writer and admitted legacy read path.

Regenerative qualification has typed policy, execution-profile, evidence, decision,
operational-attestation, and local-signature schemas. Current local writers emit v2 wire
records, but `run_regenerative_qualification` still implements the historical v1
measurement model and keeps effective authority at `source-baseline` with the
`qualification-v2-required` blocker. `litai spec qualify` first validates the exact
current Component lock, then wires the concrete local host regenerator,
provider-distinct parity verifier, and HMAC attestor. It accepts a project-contained
execution plan and measures every local result itself; it has no command-line ingress for
precomputed qualification evidence. A parsed decision exposes `claimed_authority` for
audit while its wire-level `effective_authority` remains `source-baseline`. An integrated
trusted lifecycle adapter may provide complete typed version-2 evidence in-process; the
locked admission service rejects missing, partial, stale, or drifted facts before
creating the distinct qualified Component authority projection. Integrators that require
stronger isolation or PKI should configure providers and signing roots they trust.

### Three verbs, three levels of intrusiveness

`verify`, `rebuild`, and `update` are deliberately distinct. Reaching for the wrong one
is the mistake this separation exists to prevent.

| Verb | What it does | Writes | Builds | Reaches a model |
| --- | --- | --- | --- | --- |
| `litai verify` | checks declared project authority | no | no | no |
| `litai rebuild` | runs the project's own gates through its chosen build harness | yes | yes | when generation is needed |
| `litai update` | applies framework-owned files from upstream | yes, opt-in | no | no |

`litai verify [PATH]` answers "is this project's declared state sound?" and changes
nothing. It runs five gates in declared order — `authority` (project validation and the
documentation authority review), `locks` (existing committed Component locks and any
required orchestration repository lock checked, never written),
`source-intelligence` (index currency), `html-observability` (declared HTML currency),
and `receipt` (the committed test receipt) — and
reports each separately so one failure does not hide the others. `--gate NAME` runs a
subset. A failing gate is a verdict, not a CLI error: the result is reported normally and
carried in the exit status, as with `lock --check`.

The HTML gate checks only the optional `html_render_requests` array in
`literate.project.json`; it skips when the array is absent or empty. Declare an
artifact before rendering it, using your project's scope identifier:

The `authority-graph/dag` surface is the built-in
[HTML repository explorer](html-repository-explorer.md): an interactive view of the
effective repository and catalog authority graph with filtering, keyboard navigation,
pan/zoom, node focus, provenance, and identity-checked Markdown/JSON excerpts. It is not
a general filesystem or source-code browser, and the separate debug spec-to-source map
is not embedded in this HTML view.

```json
{
  "html_render_requests": [
    {
      "schema": "urn:literate-ai:schema:v1:html-observability-render-request",
      "surface_id": "authority-graph",
      "view": {
        "schema": "urn:literate-ai:schema:v1:html-observability-view",
        "view_id": "dag",
        "view_version": "1.0.0",
        "scope_kind": "project",
        "scope_identifier": "my-project"
      },
      "output_path": "graph.html",
      "cache_mode": "read-write",
      "external_asset_policy": "pinned-cdn"
    }
  ]
}
```

Up to 128 declarations are accepted; output paths must be unique ignoring case.
Verification ignores `cache_mode`, never renders to disk, and never repairs a file.
It requires the actual non-editable framework wheel, checks embedded provenance
against current inputs, and reproduces purportedly-current bytes in memory at the
retained timestamp. Stale reports name changed `authority-graph`, `renderer`, or
`view` inputs. Missing, unreadable, and unpinned files fail the gate; unavailable
current inputs also fail without inventing an expected identity. Unrelated HTML
files are not classified as framework artifacts. Regenerate stale output with
`litai render html`; investigate unpinned/edited files before replacing them.

Render `performance-history/history` to inspect retained command, build and test
timings, or `workflow-routing/catalog` to inspect exact workflow dependencies and
routing policies. Both are project-scoped version `1.0.0` views and support
`--external-asset-policy inline-only`.

After each project has declared and rendered its own artifacts, compose an offline
multi-project shell beneath a common directory:

```console
litai render dashboard --root /work \
  --project /work/service-a --project /work/service-b \
  --output observability.html
```

The command refuses missing or edited declared artifacts and projects outside
`--root`. The output contains exact artifact identities and relative iframe paths;
it does not run verification, rebuild projects, or start a server.

Build a standalone, zero-CDN, real-time `file://` observability web application at
`<OBJ_DIR>/index.html` (default `_build/index.html`) covering every object plane
(authority graph, tracked skill mixins, code modules & test-impact blast radius,
`TestPinCache`, verification gates, `evidence_ledger` runs, performance spans, and
continuous release-build bottlenecks) with controllable filters and 7 interactive views:

```console
litai render site --project .
```

Pass `--open` to launch the generated `file://.../_build/index.html` directly in a
browser, or `--output DIR` to write to another directory. Once `_build/index.html` is
initialized, subsequent `litai` operations atomically update `<OBJ_DIR>/site/data/*.js`
in real time while open browser tabs watch for changes (disable with `LITAI_LIVE_SITE=0`).

`litai render tree --root /physical/tree --declaration tree-view.json` plans a
bounded directory metadata view without writing source, output or operator state.
Initial publication requires `--apply --ack-plan SHA256_URI`, using the exact
`plan_identity` from a fresh plan. The declaration selects explicit finite limits
and the nominal renderer `renderer://literate-ai/information-cards/1.0.0`; the
installed framework supplies its measured renderer identity. Existing indices or
generation namespaces refuse without replacement or implicit recovery. This is
the initial publication slice of [ADR 0058](../decisions/0058-hierarchical-retained-tree-information-cards.md):
rerender, recovery, per-unit joins, and native/browser qualification remain required
work. The existing single-file HTML verification gate is unchanged.

A successful initial publication retains its final native index signature in
both the result and the original journal, alongside the content identity. That
signature comes from an index snapshot checked against the live publisher; the
retained JSON grants no ownership or permission for a later write.

Use the same declaration with `--check` to reobserve an existing complete tree
generation and its current source without writing source, output, cache or
operator state. A current result returns exit zero; stale or unverifiable data
returns a named refusal and nonzero exit. Checking reads the published metadata
and page bytes directly, so it does not require the original operator cache.
Source hashing preserves complete namespace and link checks without creating
temporary payload files. A successful check grants no permission to rerender,
recover, collect or replace an existing index. `--check` cannot accompany
`--apply` or `--ack-plan`.

Use `--publication-status` with the same root and declaration to verify a
completed normal initial publication against its original private operator
state. It requires the complete original intent and journal, unchanged final
index signature, every original generation file and current source. The result
contains read-only facts and grants no ownership or permission to write.
Missing or replaced original evidence, source drift, extra index links and
restored-byte metadata changes refuse while preserving retained state. This
action accepts neither `--ack-plan` nor `--attempt`.

After changing source, use `--rerender-plan` to inspect a proposed new generation
against a completed publication. It reopens publication evidence and
independently captures the changed source, returning distinct old and current
source identities plus a fresh plan identity. Planning changes no source, output
or operator state, grants no write or collection permission, and accepts neither
acknowledgement nor recovery-attempt flags. An unchanged source refuses.

Apply an acknowledged rerender plan with `--rerender --ack-plan SHA256_URI`,
supplying the exact `plan_identity` returned by a fresh `--rerender-plan`.
Rerender locks the physical target, revalidates the plan under the lock, retains
a private rerender intent and 4-record journal under the operator state root,
stages and verifies the new immutable generation beside preserved prior
generation(s), and atomically replaces the separately owned top-level
`index.html` last. Stale, tampered, missing, mismatched, or unacknowledged plans
refuse without writing. Foreign files in the output directory remain preserved,
and zero JavaScript is emitted. `--apply` continues to accept only initial
publication plans.

If a rerender is interrupted mid-flight (before or after staging the new
generation, before or after swapping `index.html`, or with a leftover temporary
index file), `--recovery-plan` inspects the interrupted rerender attempt and
plans exact cold recovery (`cleanup-aborted-rerender-stage`,
`finish-rerender-publication`, `continue-rerender-index`, or
`replay-rerender-cleanup`). Finish it with `--recover --ack-plan SHA256_URI`
and inspect any retained rerender or rerender-recovery attempt with
`--recovery-status ATTEMPT`.

To prune superseded generations within bounded retention limits, run the
read-only `--collect-plan [--retain-generations N]` (`1 <= N <= 16`, default
`1`), then apply its exact plan identity with
`--collect --ack-plan SHA256_URI [--retain-generations N]`. Collection audits
every candidate superseded generation before unlinking, never deletes the active
generation or foreign sibling files, refuses symlinks, hardlinks, path escapes,
or tampered members, and unlinks verified files bottom-up via `dir_fd` with
`O_NOFOLLOW`. `--retain-generations` is accepted only with `--collect-plan` or
`--collect`.

For an interrupted initial publication, use the same root and declaration with
`--recovery-plan`. This read-only command requires the original private operator
state, complete initial intent and journal, unchanged original output files and
current source. It supports a fully staged generation or one moved before its
index commit. The returned plan identity binds those observations and authorizes
no write. Missing or partial evidence, foreign changes and an existing index
refuse without cleanup. Finish a fresh recovery plan with `--recover --ack-plan SHA256_URI`. Recovery
locks the original physical target, verifies the entire plan again, retains a
new private recovery journal, and publishes the index exclusively after checking
current source and original output. The original intent and journal stay intact.
An attempt's index inode is journaled before commit. Foreign or concurrent files
refuse without replacement. The finite retained-storage budget includes recovery
evidence; at most 16 preserved attempts can exist for one initial target.
If recovery stops before creating an index temporary, request and acknowledge a
fresh recovery plan to retry; the previous attempt remains retained.

Inspect a retained recovery attempt with `--recovery-status ATTEMPT`, using its
32-character attempt identifier and the original root, declaration and operator
state. Status reopens the complete original generation and current source, then
joins the actual index inode and bytes to the retained recovery journal. It
distinguishes an absent index, a pending temporary, an interrupted two-name link,
a committed index without its final journal record, and a fully recorded commit.
An incomplete final record is reported as incomplete; it cannot establish a
completed commit. Completed publication also requires the recorded final index
signature, so later metadata drift refuses even if bytes are restored. Foreign
files and incomplete custody evidence refuse and remain preserved. Status writes
nothing and cannot restore the former publisher's authorization.

`--apply` still applies only a fresh initial publication plan. `--recover`,
`--recovery-plan`, `--recovery-status`, `--apply` and `--check` are separate
operations; only the two mutation operations accept `--ack-plan`.

For an interrupted recovery that retains its index inode, inspect a separate
continuation plan with `--recovery-plan --attempt ATTEMPT`. Its identity binds
the current index signature and link count, retained temporary name, original
generation/source evidence and every selected recovery journal record, including
an incomplete final record. A pending index plans an exclusive link; a two-name
link plans removal of its exact temporary name; an unrecorded commit plans
verification and a completion record. Completed or absent indices refuse this
plan. For an absent index after temporary cleanup, use the ordinary fresh
recovery plan instead. This continuation plan is read-only and cannot serve as
the earlier recovery acknowledgement. Finish it with
`--recover --attempt ATTEMPT --ack-plan SHA256_URI`, using that fresh
continuation plan's exact identity. The operation locks the original physical
target, rechecks the complete plan and retains a new private intent and journal
before changing output. It links a pending original index exclusively and moves
its exact temporary into a private cleanup directory before verifying and
removing that link. An existing committed index is preserved. The original and
previous journals remain intact; retained intents and journals count against the
finite storage budget and 16-attempt limit.

Check the returned new attempt with `--recovery-status NEW_ATTEMPT`. This joins
its original intent signature, complete journal and actual final index signature
to fresh source/generation evidence. When cleanup stops after its directory identity was durably recorded, status
also reports that directory's current signature and exact empty or single-file
membership. It joins a quarantined index link to the original inode and accounts
for both live names before checking the complete generation and current source.
Reading this state performs no cleanup. Request a new replay plan with
`--recovery-plan --attempt CONTINUATION_ATTEMPT`. Its distinct identity binds
that continuation's actual retained intent and journal, the bootstrap recovery
references, and the cleanup directory's current signature and membership. Its
steps distinguish moving the original temporary, removing an already quarantined
link, removing only an empty directory, and recording an already clean state.
This plan authorizes no write and the earlier continuation mutator refuses it.
Submit its exact identity with `--recover --attempt CONTINUATION_ATTEMPT
--ack-plan REPLAY_PLAN_IDENTITY` to request a fresh cleanup operation. It takes
the target lock, revalidates the plan and retains a new intent/journal before
moving the original temporary or removing the exact recorded link/directory.
An already absent directory requires only closing verification and a completion
record; the index keeps its original inode and bytes. Original and predecessor
evidence remains intact, with the same finite storage and 16-attempt limit.
An unrecorded directory, copied directory, foreign member or substituted file
refuses without authorizing deletion. Read the returned cleanup-replay attempt
with `--recovery-status NEW_REPLAY_ATTEMPT`. Completed records bind the actual
final index signature, complete generation and current source. An interrupted
attempt reports only its complete prepared/reserved/staged prefix and any
incomplete final record. Plan it with `--recovery-plan --attempt
NEW_REPLAY_ATTEMPT`, then separately acknowledge that fresh identity with
`--recover --attempt NEW_REPLAY_ATTEMPT --ack-plan NEW_PLAN_IDENTITY`.
The selected intent and all predecessor journal references participate in the
plan identity; changing partial evidence invalidates an earlier acknowledgement.
The reader rejects cycles and charges each ancestor before reading it, within
the same finite history, memory and retained-storage limits. Neither a status
record nor a copied intent restores a publisher. Per-unit Component-card joins
and native browser scale qualification remain separate follow-on work.
`--attempt`
accompanies `--recovery-plan` or `--recover`; only the latter accepts
`--ack-plan`.

To include tree artifacts in project verification, add `literate.tree-html.json`
at the project root. Its declarations are the same versioned files used by
`render tree`:

```json
{
  "schema": "literate-ai/project-tree-html@1",
  "declarations": ["docs/tree-view.json"]
}
```

The registry accepts at most 128 canonical project-relative paths, with a 64 KiB
limit on each registry/declaration file and the project's pinned-input limits
still enforced. Duplicate, aliased or escaping paths, edited declarations and
colliding output indices refuse. `litai verify PROJECT` automatically includes
`tree-html-observability` when this registry exists; the gate can also be selected
with `--gate tree-html-observability`. A dangling or invalid registry fails rather
than silently disabling the gate. Every declared view must reopen its complete
published output and pass fresh source observations. Verification creates no
artifact, cache, temporary payload, publication owner or model request.

Reports containing the new gate use `literate-ai/project-verify@2`, including its
producer-owned tree freshness facts. Without the registry, the existing default
gates and `project-verify@1` report are preserved. Selecting the new gate explicitly
without a registry returns a skipped gate in the version 2 report. Existing
single-file HTML declarations and their gate keep their meaning.

Verify never builds. A project's build harness, toolchain, and language are the project's
own choices, and `rebuild` is where those run; verify does not invoke, wrap, or
approximate it. `--gate rebuild` is rejected rather than quietly accepted.

Use `verify` in the inner loop and in CI, `rebuild` when the artifact must actually be
produced and proven, and `update` only when pulling framework changes from upstream.

### Admit generated source before target builds

For coordinator generation followed by target worker fanout, combine generation and
verifier admission:

```console
litai generate component.md --target portable \
  --output "$BUILD_DIR/coordinator-source" \
  --admit --source-portability target-independent \
  --source-test-command '["make","test-generated"]'
```

Each `--source-test-command` is a JSON argv array executed directly by the verifier in
a disposable copy of the generated source root. Relative paths keep the generated
layout; commands such as `make -C source test` can create build output and bytecode
without adding them to accepted source. Commands in one admission share that copy.
The original candidate and every copied source file must remain unchanged, including
source permissions. Absolute paths in argv are not rewritten. At least one command
is required. A nonzero exit, timeout, oversized output, changed source manifest,
missing generated test suite, or identity
drift refuses admission. Successful machine-readable output includes
`source_admissions` with the exact membership, evidence, Component, and source-tree
identities. Admission publishes only source bytes and verifier evidence; it claims no
object, binary, package, acceptance, or final receipt.

Workers continue through the ordinary Standard lifecycle with:

```console
litai build component.md --target macos --from-accepted-source
litai test component.md --target macos --from-accepted-source
litai rebuild component.md --target linux --from-accepted-source
litai rebuild component.md --target windows --from-accepted-source
```

This mode requires one exact verifier-admitted cache member for every planned
Component. Build and test carry the verified cache's exact provider/tool binding into
the local Standard rebuild even after the admitting process and session are gone. The
lifecycle restores and revalidates the member, begins at source indexing and object
construction, and never invokes a coding CLI. Missing or incompatible membership is
`source_cache.runtime_absent`; it is not a regeneration fallback. A final receipt is
possible only after the worker's build, generated tests, execution, independent
acceptance, project assembly, package, and aggregate admission all succeed.

### Full project rebuild

`litai rebuild` is the normal SDLC front door. The project manifest must declare a
`lifecycle_driver` and test-receipt policy. The driver pins a stable ID/version, sorted
project-relative implementation files and their aggregate identity, a shell-free
argument template, allowed environment keys, timeout, specification scope, and the
complete ordered phase list. Its required phases are:

Version 2 also admits a discriminated `binding: standard` authority record containing
the exact installed framework-distribution and policy identities. `litai rebuild` uses
the in-process Standard composition when a project declares that binding. Existing
external driver documents retain their original canonical wire shape; an explicit
`binding: external` is accepted and normalized to that shape.
`--from-accepted-source` is a Standard-only continuation contract; an external driver
request is rejected before driver binding because its current versioned interface has
no accepted-source-only authority field.

Local accepted-only builds discover verified membership in the project's declared
readable cache targets, including project-relative committed caches. Inspection
never creates a missing store or enables a write-only target for reads. Invalid
membership, unavailable operator bindings and ambiguous provider bindings remain
refusals; a copied directory or receipt is not admission authority. The existing
Standard runtime cache remains the default when using its legacy configuration.

```text
compose-and-plan
resolve-source-cache
generate-source-and-tests-or-use-cache
derive-source-intelligence
validate-classify-and-authorize
resolve-and-prepare-dependencies
native-build
verify-resolved-sbom
run-generated-tests
execute-application
independent-acceptance
admit-workspace
write-candidate-receipt
```

This is the **outer rebuild contract**, not a direct invocation of the Standard
per-node service. The outer CLI freezes authority and cache controls, launches the
declared driver, validates its provisional assertion and lifecycle membership, performs
configured publication, and only then emits the finalized receipt candidate. A future
default Standard driver can sit behind the same outer contract without changing the
public command. For Standard, `.` is that outer contract over the committed lock set:
each locked Component still runs the existing one-Component adapter. After every
member is accepted, the CLI rechecks project authority, the complete lock set and
all captured inputs. One finalized candidate and committed receipt bind all member
proofs, all lock identities and the combined test count. A failed member or changed
input prevents publication. The `components` result array preserves each member's
artifact and execution metadata; a multi-Component result has no single top-level
artifact. A one-Component rebuild retains its existing receipt identity.

`package-artifacts`, `publish-source-cache`, `publish-artifacts`, and `deploy` are
optional ordered extensions immediately before receipt production. Declaring a phase
does not implement it: the content-pinned driver must perform it and return the evidence
required by project receipt policy.

When `publish-source-cache` is present, the manifest must also configure a write-enabled
source cache. The driver offers immutable entries only after current acceptance and
workspace admission. `litai` validates that offer against the cache decision and
candidate-receipt identities, then performs publication after the driver exits. The
receipt must bind that operation as `source-cache-publication-result`; a separate
`publish-artifacts` extension binds `artifact-publication-result`, so one result cannot
silently satisfy both phases. A driver cannot publish merely by writing cache files
itself or by declaring the extension.

For a project-scoped driver such as this repository's:

```console
litai rebuild . \
  --project . \
  --runtime-root /tmp/literate-ai-runtime \
  --candidate-receipt /tmp/literate-ai-candidate.json \
  --allow-host-execution
```

Cache custody is an explicit parameter of the run. `--build-dir` selects the
generated-source cache root and `--obj-dir` the object/tool cache root; each overrides
the corresponding `BUILD_DIR`/`OBJ_DIR` environment variable, which in turn overrides
the portable `<project>/generated` and `<project>/_build` defaults. The roots that a
lifecycle actually used are recorded in its result and bound into the candidate
receipt's `cache-directory-custody` evidence, so a warm-cache run and a cold-cache run
of the same revision are distinguishable after the fact:

```console
litai rebuild . \
  --project . \
  --runtime-root /tmp/literate-ai-runtime \
  --candidate-receipt /tmp/literate-ai-candidate.json \
  --build-dir /tmp/literate-ai-generated \
  --obj-dir /tmp/literate-ai-objects \
  --allow-host-execution
```

An explicitly selected root is still subject to every existing custody rule: it may not
resolve inside a protected authority directory, the two roots must differ, and the
generated-source root may not nest beneath the object root. A violation is reported as
`rebuild.cache_root_invalid`. Cache roots are deliberately not workflow authority —
binding host paths into a workflow would make the same workflow non-portable.

For a Component-scoped driver, replace the first `.` with its Component directory and
repeat `--flavor` for ordered `+flavor`, `-flavor`, or `+slot-id:flavor` selections.
The driver must opt into the `{flavor_args}` placeholder before the CLI accepts explicit
selectors.

Flavor names also accept axis-prefixed aliases (`lang-python`, `os-windows`,
`build-make`), an axis/value pair (`implementation.language-ecosystem=python`), or the
canonical coordinate (`flavor://literate-ai/lang-python`). The canonical form resolves flat
alias collisions deterministically. A canonical coordinate begins with `flavor://` and
is never parsed as a Component slot separator.

Cache-related rebuild flags are part of the lifecycle-request identity:

- `--force-regeneration` bypasses lookup without deleting entries;
- repeated `--source-cache-entry sha256:...` selects among several exact candidates and
  is mutually exclusive with forced regeneration; and
- repeated `--source-cache-root BINDING=/absolute/path` supplies every and only
  operator-bound root declared by project configuration.

An external driver supports both overrides. A Standard driver supports
`--source-cache-entry` together with `--from-accepted-source`; other Standard
entry overrides and all Standard `--source-cache-root` overrides refuse with
`rebuild.standard_cache_override_unsupported`. Standard continues to resolve only
its declared readable targets and the existing default runtime cache.

Standard provider discovery first scopes verified membership to the requested
Component lock. If successive admitted revisions remain applicable, choose the
intended immutable entry explicitly rather than deleting history:

```console
litai build samples/hello-component --from-accepted-source --source-cache-entry sha256:ENTRY_DIGEST
```

Replace `sha256:ENTRY_DIGEST` with an identity returned in a successful Standard
rebuild's `source_cache_published_entry_identities`. Up to 64 unique selectors may
be repeated. Every selected entry must belong to a current requested Component lock and
match a current planned derivation; missing, foreign, conflicting or unused
selectors refuse. Unselected applicable ambiguity still refuses. Selectors bind
local and remote dispatch, lifecycle/cache-control identities and artifact exports;
`litai run` reconstructs the saved choice without another command-line selector.
Every restored source still needs fresh build, tests, execution and independent
acceptance. Prior receipt contents and timestamps never choose a revision.

For `litai rebuild . --from-accepted-source`, selectors are partitioned across the
complete current project lock set before any root executes. IDs outside that set
refuse. Selecting one root does not force its entries onto other roots: their unique
applicable members remain available. Whole-project results retain the union of
actual `source_cache_published_entry_identities`; cache hits do not count as new
publications.

`litai rebuild` uses one command with a mandatory two-pass driver handshake. First it
invokes the content-pinned driver in `plan-derivations` mode, without host-execution
authority. That pass must not generate source, compile, test, run, publish, or mutate
project authority; it writes only one bounded canonical typed manifest containing every
exact derivation key. The manifest binds the outer planning request, current project
revision, lifecycle driver, and a lifecycle-plan identity. A driver without this
planning protocol fails closed before normal execution.

The outer CLI freezes that manifest into the rebuild request and writes a canonical
cache-control document beneath the external runtime root. The normal driver pass may
resolve only those planned keys and must write exactly one decision item for every key:
neither omissions nor additions are accepted. After it returns, `litai` verifies that
decision and
requires the receipt's `source-cache-decision` evidence to bind it. The driver also
writes `LITAI_SOURCE_CACHE_LIFECYCLE`: exact sorted derivation-key membership joining
the decision and lifecycle plan to the current tree/index, build, test, acceptance,
workspace, provenance, source-SBOM, and resolved-SBOM identities. Receipt aggregates
must be derived from that complete member set and `source-cache-lifecycle` must identify
the exact binding. A hit explicitly
records `current_acceptance_trusted: false` and `generation_skipped: true`; all later
current lifecycle phases still run, and a hit is omitted from a publication offer.

Both output paths must be new external paths, not project authority or a symlink. The
driver writes a typed provisional assertion beneath the runtime root. That assertion
binds the outer request, expanded command, cache control, and exact nested receipt, but
is structurally rejected by `project test-receipt update`. The requested candidate path
remains absent until `litai` has validated the assertion, current lifecycle membership,
and every configured outer publication; it then emits the distinct finalized candidate
envelope as one atomic final step and removes the assertion. A failed outer side effect therefore leaves unpromotable
diagnostics in the runtime root but no candidate at the requested promotion path. The
CLI also verifies
the project revision, driver executable, driver implementation, expanded command, and
runtime root before and after the child process. It passes only a declared,
framework-approved environment subset and requires explicit host-execution
acknowledgement. The result binds the lifecycle request and expanded command identities
and reports `receipt_committed: false`; use the separate receipt update command after
reviewing the run.

This boundary is deliberately modest. The driver is explicit project TCB, not a claim
that every native builder is implemented inside the neutral CLI. The compact receipt
proves that the configured driver returned the policy-required identity bindings; it
does not contain a prompt journal, authenticate an external evidence store, or replace
a stronger enterprise agent ledger.

The outer finalizer pins the runtime and protocol directory device/inode identities,
uses descriptor-relative, no-follow protocol I/O where the host supports it, bounds
documents and publication work, and fails closed on replacement or recursive input.
On Windows, Python does not expose the equivalent directory-handle-relative primitive;
the fallback pins and rechecks names but cannot exclude a same-user replace-and-restore
race. Treat the external runtime/protocol directory as same-user TCB there, or provide a
native handle-backed adapter or stronger filesystem isolation.
The rebuild request binds every non-secret environment value visible to the driver and
the presence of credential-bearing keys; credential values are never placed in request
identity material.

### Source generation

`litai generate` requires a Component directory with a current canonical
`component.lock.json`. Run `litai lock` for the same `--target` and Flavor selectors
first. The generation command reads only exact lock-selected specifications, skills,
public dependency interfaces, workflow, and routing authority. Repeat `--flavor-root` to provide
explicit Flavor catalogs; if omitted, the command uses the `flavor_roots` declared by
the discovered `literate.project.json`. Legacy projects without a manifest retain the
neighboring-catalog fallback. Repeat `--flavor` to apply ordered `+name` and `-name`
operations. When a Component declares multiple slots on the same axis, qualify each
positive selection as `+slot-id:name`; use `-slot-id:name` to remove one role or
unqualified `-name` to remove every binding of that exact Flavor:

```console
litai lock samples/hello-component \
  --target linux-host \
  --flavor=+flavor://literate-ai/lang-cpp \
  --flavor=+flavor://literate-ai/os-linux
litai generate samples/hello-component \
  --output /tmp/literate-ai-hello \
  --target linux-host \
  --flavor=+flavor://literate-ai/lang-cpp \
  --flavor=+flavor://literate-ai/os-linux
```

The output directory is a custody root, not one flattened source tree. Each locked
Component receives a distinct freshly allocated child workspace. The command's
`literate-ai/coding-cli-generation@11` result contains
`standard_source_generation`, whose canonical Component records bind the exact plan,
generation key, workspace identity and locator, node result, source candidate, and
provenance. Consumers must locate a tree through that envelope rather than guessing an
output path. Without `--admit`, this phase performs no indexing, build, test, execution,
acceptance, or publication to the accepted-source cache. It can restore unchanged,
locally validated source candidates into fresh workspaces without another model call.
These candidates are not accepted-source evidence. `--force-regeneration` bypasses
source reuse. With `--admit`, the command runs verifier-owned source tests and
publishes exact admitted source; object and later claims remain absent.

```console
litai lock samples/full-stack-rust-js \
  --target macos-host \
  --flavor=+flavor://literate-ai/os-macos \
  --flavor=+backend-language:rust \
  --flavor=+frontend-language:javascript
litai plan samples/full-stack-rust-js \
  --target macos-host \
  --flavor=+flavor://literate-ai/os-macos \
  --flavor=+backend-language:rust \
  --flavor=+frontend-language:javascript
```

Singleton Flavor slots make two selections on their axis mutually exclusive. Slots
declared `one-or-more`, or `bounded` with a maximum above one, retain multiple explicit
selections; those selections must describe one target value for that axis. Explicit
Flavor conflict declarations are honored even across axes. Replacing a singleton
therefore requires subtraction before addition instead of choosing silently. Output
must be a new or empty directory outside the entire project root.

An unqualified positive selector remains valid when its axis has one Component slot. If
an axis has multiple slots, every positive selector on that axis must name its slot;
selector order is never used to infer roles. An unqualified negative selector is safe:
it removes every binding of that exact Flavor, while a slot-qualified negative removes
only that role. Unknown slots, slot/Flavor axis mismatches, one Flavor bound to an
incompatible axis, two values bound to an exclusive slot, mixed qualified and
unqualified positive selection on one axis, and missing required slot bindings all fail
before generation. One exact Flavor revision may intentionally fill several compatible
role slots; its specification documents and skills are loaded once while each role
binding is proved independently. The exact slot-to-Flavor mapping enters the
target-profile and recipe identities, the plan and generation reports, and the
coding-agent prompt. When the generation-safe acceptance interface declares exact slot
targets, an inverted or otherwise different role binding is rejected during planning.

For a composed graph, prefix an ordinary selector with the exact authored Component
coordinate and `::` to override only that node. Global and coordinate-qualified
selectors may be mixed, and every explicit selector must have an observable effect:

```console
litai lock components/invoice-cli --target host \
  --flavor=+flavor://literate-ai/os-linux \
  --flavor=component://example/pricing::+language:python \
  --flavor=component://example/reporting::+language:javascript
```

An invalid or unreachable coordinate fails before generation. A dependency never
inherits the root Component's language merely because it belongs to the same target.

The optional `default_flavor_selectors` array in `literate.project.json` is applied
first as ordered project preference data. Defaults are considered only for axes the
Component declares and Flavors available in the selected catalog; they do not create a
slot or requirement. Explicit `--flavor` operations then add, subtract, or replace the
result. Projects created by `litai init` use
`["+flavor://literate-ai/build-make"]`, and smart initialization also selects Python
and the host operating-system Flavor for the starter. A Component with a `build.system`
slot therefore inherits Make unless an explicit build-system Flavor replaces it.
Selecting `+flavor://literate-ai/build-bazel` adds Bazel's content-pinned generation
skill; `--flavor=-build-bazel` removes that selection before prompt assembly. For a
Component with several exclusive build-system roles, a slot-qualified selector replaces
only that role, while an unqualified negative removes every binding of that Flavor.
Component specifications and selected Flavor requirements remain authoritative over
skill preferences. Catalog discovery has its own audit identity, while recipe,
effective-set, and generation input-closure identities include only selected Flavor
revisions and skills. A removed or rejected Bazel revision can therefore change the
catalog audit without changing the semantic derivation.

Generation plans use `literate-ai/generation-plan@6`. Their `model_scopes` array records
one exact immutable binding per Component revision, including provider, selected model,
parent-binding identity, owner, decision, and complete resolution trace. Locked Standard
generation reports
use `literate-ai/coding-cli-generation@11`; version 10 is the pre-admission Standard
shape, while the version-9 reader remains relevant only to unlocked legacy single-tree
generation. In both legacy plan/report surfaces,
`selected_flavors` contains each exact
Flavor once (with any `slot_ids`) and `flavor_bindings` records each slot-to-revision
edge separately. A generation report also records `generation_mode` as `major-rebuild`,
the exact `generated_test_suite_identity` for `source/tests/manifest.json`, and the
validated CycloneDX source-SBOM binding for
`source/.literate/sbom.cdx.json`.

`litai plan` accepts the same Component, target, Flavor-root, Flavor-selector, and
recipe-ID arguments but performs no generation. It validates and projects the exact
current Component lock without rerunning composition or Flavor resolution. Use its JSON
result as the preflight view of that lock plus specifications, public dependency
interfaces, Flavors, skills, routing, resolved lexical model scopes, role-qualified
entrypoints, and guarded lifecycle. For canonical locked input,
`standard_component_execution` is the complete typed Standard execution plan rather
than a CLI-owned projection. `coding_cli_selection.selected` records the launcher and
portable tool-binding identities used to resolve its per-node model identities; the
launcher is inspected and guarded but not executed.

### Project initialization and validation

`litai init PATH` creates the canonical catalog directories, a linked illustrated
documentation spine, `literate.project.json`, the provider-neutral root `SKILL.md`, and
thin generic, Codex, Claude, and Cursor agent entrypoints. Omit `--flavor` to keep the
smart defaults (Python, GNU Make, host OS, pip). Optional `--type` persists `project_type`
(default `application`, which installs the portable hello starter; `library` and the
other non-starter types keep taxonomy without that starter). `--type` is not required.
Bazel remains available as an explicit replaceable build-system Flavor. Default init selects `source_intelligence.provider_id: none`, which never discovers,
installs, or invokes a source-intelligence command during ordinary lifecycle stages
(init, validate, verify, plan, build, rebuild, test). To generate or verify a local
derived index on a `provider_id: none` project without changing automatic project
policy, pass `--on-demand` to `litai project source-intelligence sync --on-demand`
or `check --on-demand` (optionally with `--binary COMMAND`). `sync --on-demand`
runs the supported external `codegraph` adapter (minimum version `1.1.1`) against a
bounded private source projection, revalidates the extracted database independently,
and atomically publishes only `.codegraph/codegraph.db` while leaving
`literate.project.json`, stage modes, receipts, `.gitignore`, agent entrypoints, and
Git staging untouched; derived `.codegraph/` files stay outside framework source
authority and are never automatically staged or committed. An existing `.codegraph/`
directory never enables automatic indexing. A project may instead select
`--source-intelligence-provider codegraph-cli`; that opt-in records the external
`codegraph` command, minimum version `1.1.1`, and
`.codegraph/codegraph.db` artifact policy (and `--on-demand` cannot weaken those
configured constraints). Literate AI does not install or
bootstrap the provider. The operator provisions it, then uses `litai project
source-intelligence sync` or `check`. Required lifecycle stages fail closed on a
missing, stale, malformed, unsafe, or version-incompatible provider observation;
off stages invoke nothing, and preferred stages report bounded unavailability.
The initialized project-only policy keeps repository-source admission off because
the project database is not evidence about an independently quarantined source
tree; Literate AI does not manufacture a per-tree artifact from project-level
status.
The target may be absent, empty, or contain only a regular
`.git` directory and a regular root `README.md`; those repository-bootstrap entries are
preserved byte-for-byte and are not claimed by the initialization baseline. Any other
existing content fails before mutation unless you adopt in place with
`litai onboard adopt PATH` or explicitly opt into relocating conversion with
`litai init --convert` (inspect first with `--convert --plan`, or use
`litai onboard adopt PATH --profile convert`). Convert quarantines the live tree,
installs root framework catalogs, and relocates the retained implementation under
`components/legacy-project-wrapper/implementation/` to wrap recorded operations; it
is the explicit conversion path, not a silent merge. Inverse
`spec derive` remains a later authority-transfer tool. It creates no Component
source or receipt file. Each direct-baseline and wrapper-parity command uses the same
finite deadline; override the 1,800-second default with
`--baseline-timeout-seconds SECONDS`. Failure evidence hashes each complete file-backed
stdout/stderr stream while retaining bounded reported storage-failure hints,
physical tails, first error contexts and heads. `--baseline-diagnostic-chars CHARS` selects a 512–65,536-character
combined diagnostic budget (default 8,192); CI may supply
`LITAI_CONVERT_DIAGNOSTIC_CHARS`, while an explicit CLI value takes precedence. The
effective timeout and diagnostic budget are recorded in both baseline and parity
evidence. A source file that resolves a required directory outside the repository can
declare that disposable sibling explicitly with repeated
`--harness-workspace-link DESTINATION=SOURCE`. `DESTINATION` is one safe directory name
created beside each disposable `legacy` root; `SOURCE` is an existing disjoint
operator-local directory. Conversion planning validates the binding without writing.
Baseline and both wrapper-parity phases use the same exact destination set, and project
evidence records only those portable names, never the host paths or linked contents.
Disposable Git identity setup and each harness command use the same framework Git
environment: inherited `GIT_*` controls are removed, global/system Git configuration
is disabled, and the disposable author/committer identity is explicit. Both
`CI_PROJECT_DIR` and `OMNI_REPO_ROOT` identify the observed phase root. Non-Git
toolchain environment remains available and the invoking process is unchanged.
This is Git-context isolation, not a sandbox or full credential-environment isolation;
native nested-container behavior still requires its own qualification.
Initialization creates synthetic
`literate.workers.example.json` and `literate.test.example.json` files, reports their
platform-resolved user configuration destinations in its result, and links the
derived-project matrix guide; it never invents or commits SSH
worker identities. The manifest configures
`test_receipt` as `verification/current.json` but deliberately omits a receipt policy.
That `policy-unconfigured` state is valid while onboarding, but no candidate can be
accepted or current until the project declares who may issue one and what it must prove.

For a Node/polyglot example, see [retained JavaScript dependencies](getting-started.md#retained-javascript-dependencies).

Failed adoption baseline/parity checks report the rollback outcome before command
excerpts. When private retention is available, the diagnostic identifies a report
under the user state root's `adoption-failures` directory (`litai config paths`
shows that root). Reports retain bounded, redacted excerpts and stream digests,
not full output or an acceptance receipt. Each report is capped at 512 KiB, with
at most eight phases and 4,096 characters per stream excerpt. The store accepts
at most 128 reports / 16 MiB; it refuses new retention when full and never removes
older evidence automatically. An unavailable, unsafe or project-overlapping state
path leaves the original conversion failure authoritative and reports retention
as unavailable. Private reports survive project rollback; they are not portable
release evidence.


Conversion derives repository policy from an explicit `--default-branch` first, then
the current branch's configured upstream, then remote HEAD and bounded local fallbacks.
That ordering also applies to linked and absorbed worktrees whose `.git` boundary is a
pointer file. A Git index containing any mode-`160000` Gitlink returns
`blocked-nested-submodules`: 0.9.0 does not transactionally remap `.gitmodules`, Gitlink
paths, and relative nested-worktree pointers, and `--allow-unready` cannot bypass this
repository-integrity boundary.

`litai init [PATH] --from URL[#REVISION]` initializes from any Literate-AI repository
and its complete declared ancestor DAG. Git resolution is non-interactive and
non-executing, uses isolated `OBJ_DIR` storage, rejects credential-bearing URLs and
unsafe tracked entries, and records the requested parent plus every exact resolved
commit. Components, Flavors, skills, workflows, and routing policies compose
ancestor-first; descendants may override ancestors, while conflicting coordinates from
incomparable parents fail closed. With no `--from`, the installed framework remains the
default parent at its highest published `vX.Y.Z` tag at or below this CLI version, never
`HEAD`. Workflow and routing documents are separate provenance-bound items, so an
inherited Component keeps the global generation authority named by its specification.
Git fetches default to a 3,600-second total deadline, 600 seconds without forced Git
progress, and a 30-second SSH connection attempt. The three
`--repository-fetch-*-seconds` options override those values for `init`, `update`, or
`reparent`, and `project parent checkout` within fixed 30–14,400, 15–1,800,
and 5–120 second bounds. Parent clone, submodule, and LFS transfers force Git progress;
activity resets the no-progress deadline while the total deadline remains a hard safety
ceiling. Connect may not exceed no-progress, and no-progress may not exceed total.
Results identify the canonical policy plus per-field `framework-default`,
`project-policy`, or `cli` provenance; this operational evidence does not change the
exact repository-lineage identity.

The lineage provider reuses a locally available full commit object from
`OBJ_DIR/repository-lineage` for an exact pinned revision. Mutable branches and
tags still refresh, and a missing commit uses the bounded fetch policy above.
Project and catalog identity checks still run; missing authority or catalog
content refuses. A different object directory selects a different cache.
Local object reads disable replacement and implicit transport. Reuse requires
a direct object store without redirected backing files, borrowed objects,
partial-clone configuration or delegated configuration. Its no-follow object
metadata inventory is bounded to 131,072 entries; packed object contents are not
expanded for that count. Unsafe or unsupported inputs report
`repository_lineage.cache_unsafe`. Selecting a fresh object directory permits
ordinary bounded reconstruction without changing project authority.

`litai update [PATH]` is an initialized-project migration planner. Planning is always
read-only; writing requires an explicit flag. It reads the canonical initialization
origin and baseline, re-resolves the complete recorded repository lineage, composes its
prospective inherited catalogs, and compares those plus the static framework scaffold
with current local bytes. The composite result carries separate, versioned framework
and repository-lineage plans with exact content identities and three-way
classifications. It rejects framework repository substitution and incomplete parent
chains.

Projects created by a pre-lineage Literate AI release must first run an explicit
`litai reparent URL[#REVISION]` (or `litai reparent none`) and review its plan before
applying it. Only the simultaneous absence of both lineage documents is admitted as the
legacy-root starting state. Partial or malformed evidence still fails closed, and
ordinary `update` never infers or manufactures a parent. Applying `reparent none`
materializes explicit root evidence even though the semantic lineage is empty.

Before updating a pre-canonical 0.8.x tree whose Flavor directories still use names
such as `python`, `macos`, or `make`, first inspect
`litai catalog migrate-flavor-names --project PATH`, then run it again with `--record`.
That explicit taxonomy migration preserves local Flavor content while moving it to the
canonical `lang-*`, `os-*`, and `build-*` directories; running update first would
correctly fail duplicate-Flavor validation when it adds the canonical parent paths.

Before applying, the plan checks the selected inherited and scaffold skill
catalogs together. A scaffold file with an incompatible dependency carries a
`compatibility` diagnostic containing its original code and message. Apply keeps
those files unchanged and reports them under `dependency-incompatible`, while
applying the compatible subset. Review an explicit parent update when a new skill
requires a newer pinned dependency; the updater does not change parent selectors
to satisfy it. Selected parent catalog bytes take precedence over same-path
installed scaffolds. The selected dependency closure is rechecked before applying
inherited or framework changes. Complete-project validation retains atomic rollback.

`litai update --apply` writes upstream-only changes and clean three-way text merges
in both plans. `upstream-only` files still equal the recorded baseline locally,
so upstream is the sole author. `conflict`,
`local-only`, and `preserved-dynamic` are preserved and reported as refused by default.
`--adopt-added` additionally writes `upstream-added` files; that stays opt-in because
adopting a capability a project never had is a decision, and a new declared document
can leave the documentation graph unreachable.

Files with non-overlapping local and upstream edits are `mergeable`. Their plan binds
verified base text and the merged result; apply rechecks the inputs before writing.
`.literate/update-bases.json` retains content-addressed upstream bases and unresolved
catalog source references. Keep this metadata with the project. Legacy identity-only
bases are recovered from exact recorded Git revisions and accepted only after hash
verification. Unavailable bases, binary content, and overlapping edits remain conflicts.

For semantic conflicts, run `litai update --review-conflicts` and save the JSON output.
Review each `conflict_reviews` entry, its rationale, and any `merged_text`, then run:

```console
litai update --apply --resolutions reviewed-update.json
```

The file can contain the complete JSON envelope or a selected list of its review
entries. Each decision binds the exact file-plan identity. Stale, duplicate, unknown,
or malformed choices fail before writes. Accepted `merge`, `keep-local`, and
`take-upstream` decisions apply to either framework or catalog files. The receipt
records the resolutions and merged paths. Unselected conflicts stay unchanged.
Successful updates retain upstream bytes as the next base while preserving local
overlays; failed validation rolls back the baseline with the files.

After reviewing a true inherited-catalog conflict, repeat
`--take-upstream PROJECT-RELATIVE-PATH` with `--apply` to replace exactly those paths
inside the same transaction. A path that is not a conflict in that exact plan is an
error, and the apply receipt lists accepted choices under `taken_upstream`. This is the
execution half of a reviewed decision; `--review-conflicts` itself remains plan-only.
Framework conflicts require `--resolutions`; every unselected conflict remains untouched.
If validation shows that local authority still depends on an inherited path which the
new parent retired, repeat `--keep-local PROJECT-RELATIVE-PATH` to preserve only that
planned removal as local authority. Its import provenance is removed and the receipt
records it under `kept_local`; the flag cannot retain additions, updates, or arbitrary
paths.

The plan is a snapshot, so every write re-reads both sides first and fails closed if
either moved since planning. Framework writes are atomic per file. Inherited catalog
application additionally treats catalog files, `.literate/imports.json`, and
`.literate/repository-lineage.json` as one rollback unit and validates before commit.
Applying makes the documentation authority review stale by design, and each result
reports `authority_review_required`.

An intentional framework wheel upgrade is separate from inherited-file update. A
Standard-bound project pins the exact installed wheel payload and immutable Standard
policy, so `litai update` never silently changes that executable authority. Use this
review sequence after installing the new non-editable wheel:

```console
litai update PROJECT --apply
litai project lifecycle rebind-standard --project PROJECT --output rebind.json
# Review configured_binding, proposed_binding, embedded origin, versions, and identity.
litai project lifecycle rebind-standard rebind.json --project PROJECT \
  --apply --authorize-rebind
litai rebuild . --project PROJECT --from-accepted-source
```

Planning is read-only. It accepts exactly one discoverable non-editable `literate-ai`
distribution, validates the wheel's embedded repository/revision evidence, and binds
the current project bytes, old/new lifecycle binding, old/new receipt policy, installed
payload identity, and Standard policy identity. Apply requires the reviewed plan and
uses compare-and-swap. It atomically updates only `lifecycle_driver` and the derived
`test_receipt_policy`, re-observes the installed authority, and rolls the project back
if that authority moves during the write. Editable, ambiguous, origin-less, tampered,
or changed installs fail closed.

An adopted project with neither a lifecycle driver nor a test receipt policy can use
the same plan/apply operation to establish its first Standard binding. The reviewed
plan records both configured fields as `null`, then derives both new fields from the
observed installed distribution and its complete Standard policy. This retains the
native adoption route's original versioned plan. The project must already declare a `test_receipt` output path;
planning refuses a missing path before it offers a plan that cannot be applied.
First binding preserves existing source, conversion and release authority and
produces no build or test receipt.

For a registered native child, add `--registered-parent ADOPTED_ROOT` to both the
planning and apply commands. The plan binds the parent manifest, exact registry and
child definition. Apply coordinates both files under the registry lock, retains exact
before/after metadata as history, and rolls back both if validation or retention fails.
An uncoordinated registered-child rebind refuses. Concurrent metadata changes are never
silently registered or overwritten during rollback.

When a registered child's manifest legitimately changes outside `rebind-standard`
(for example after an adoption reparent) so the parent's `.literate/native-projects.json`
records a stale `project_definition_identity`, `rebind-standard --registered-parent`
refuses fail-closed until the parent's registry entry is explicitly refreshed:

```console
litai project lifecycle refresh-native-registry \
  --project CHILD --registered-parent ADOPTED_ROOT --output refresh.json
# Review recorded_project_definition_identity, observed_project_definition_identity, and identity.
litai project lifecycle refresh-native-registry refresh.json \
  --project CHILD --registered-parent ADOPTED_ROOT --apply --authorize-refresh
```

Planning is read-only and verifies that the selected child remains registered with the
same `project_id` and that every other registered child in the parent's registry still
matches its recorded definition identity. Apply requires the exact reviewed plan and
`--authorize-refresh`, acquires the registry lock, re-verifies every bound identity,
atomically updates `.literate/native-projects.json`, retains an immutable recovery record
under `.literate/native-updates/`, and rolls back if validation or retention fails.

Repeated Standard rebinds across successive installed wheels (`A -> B -> C`) chain
immutable `QualificationStandardRebindMigration` records under
`provenance/qualification-rebind/` via `previous_migration_identity`. Each recertification
preserves every earlier migration record without overwriting history, verifies every
Standard-only hop in order from the original promotion audit to the current manifest,
and refuses skipped, substituted, branched, or duplicate evidence.

#### Qualified child addition and revision

`project native-child` implements the accepted designs in
[ADR 0062](../decisions/0062-qualified-native-child-addition.md) and
[ADR 0066](../decisions/0066-qualified-native-child-revision.md) for adding or
revising independently qualified native children under an already-qualified
retained parent.

The retained parent must already be qualified with a current retained-harness
receipt and canonical wrapper lock. Original-source-authoritative `retained`
parents remain explicitly unsupported; the CLI refuses them with
`native_child.parent_unqualified` without escalating parent authority or
editing the registry directly. Every active child and the candidate must have
current independently qualified Component evidence. Select each Component's
actual current provider, target, qualification profile, model and Flavors
explicitly:

```json
{
  "schema": "literate-ai/native-child-qualification-selection@1",
  "components": [
    {
      "project": ".literate/native-projects/a",
      "component": "components/library",
      "target": "host",
      "provider": "codex",
      "profile": "qualification.json",
      "model": null,
      "flavors": []
    },
    {
      "project": ".literate/native-projects/b",
      "component": "components/library",
      "target": "host",
      "provider": "codex",
      "profile": "qualification.json",
      "model": null,
      "flavors": []
    }
  ],
  "limits": {}
}
```

Profile and Component paths are relative to their child. Repeat entries for every
qualified Component; selection must cover exactly the full active membership and
candidate. Capture includes ignored and untracked child files under finite budgets;
exceeding a budget refuses the plan rather than omitting files. Plans bind these
physical trees as well as their reopened locks, verifier, policy and evidence.

```console
litai project native-child plan-add .literate/native-projects/b \
  --project PARENT --selection selection.json --output /outside/parent/add.json
# Review the complete plan, including renewal.required_work and identity.
litai project native-child apply /outside/parent/add.json \
  --project PARENT --acknowledge PLAN_ID
litai project native-child status PUBLICATION_ID --project PARENT --attempt ATTEMPT
litai project native-child status --project PARENT --plan-identity PLAN_ID
```

Revision uses `plan-revise ACTIVE_CHILD CANDIDATE` with the same options. Its
selection also includes the old active tree. The candidate must preserve logical
project identity and Component coordinates at a distinct direct physical path,
with changed accepted intent (including reviewed public contract changes) and
independent new qualification runs. Both trees remain intact. Store the
publication identity and attempt handle from the result. If apply stops before
returning its handle, `status --project PARENT` discovers the owned pending
operation. After completion, `--plan-identity PLAN_ID` finds its retained record
through a bounded scan of at most 4,096 attempts. Repeating apply with the same
reviewed plan finishes its owned pending publication or verifies its completed
result without replaying writes. A rolled-back operation requires a fresh plan
before another apply.

```console
litai project native-child recover PUBLICATION_ID --project PARENT \
  --attempt ATTEMPT --acknowledge PLAN_ID --action finish
# Choose --action rollback instead to restore an incomplete attempt's old state.
```

Apply reopens the complete plan under the parent lock before activation. Recovery
reopens the retained full plan and current evidence before each move, then verifies
the complete parent through normal readers. Incomplete publication blocks ordinary
registry, conversion and receipt readers. Recovery preserves foreign changes and
refuses ambiguous custody; a completed transition cannot be reversed by recovery.
A repeated recovery of the same completed outcome verifies the current state
without replaying writes. Inspection refuses if a later transition replaced its
bound metadata, and rechecks journal custody after reopening qualification.
Corrupt, ambiguous and incomplete unactivated attempts require operator review;
discovery preserves them and does not turn staging into an active publication.
The journal alone never establishes current qualification.

Only the built-in retained-harness policy currently supports receipt-preserving
membership composition. Other policies report required renewed execution in the
plan and refuse apply before publication. Parent-local promoted Components are
currently unsupported. Publication preserves the actual retained receipt; consumer
behavior, fresh application acceptance and release authorization remain separate.

For a custom (non-Standard) receipt suite, rebind preserves its suite ID/version,
required evidence kinds, and minimum test count. An independent harness runner stays
unchanged; a runner exactly bound to the old Standard driver advances to the new
driver identity. Only the Standard suite adopts the installed Standard receipt policy.
The plan lists only fields that actually change. Re-plan an older proposal that would
replace custom receipt authority; apply rejects it even if its identity is consistent.

A retained project with an existing receipt policy and no lifecycle driver can use
the same reviewed command for its first Standard binding. Its distinct
`literate-ai/standard-lifecycle-first-bind-plan@1` plan shows
`configured_binding: null` and preserves the entire receipt policy, including
the independent runner identity. With no old Standard driver, the planner cannot
infer a derived runner or replace even a Standard-named suite. Planning remains
read-only; apply requires `--authorize-rebind`, rechecks project and installed
authority, and retains rollback on post-write drift. A custom executable driver
is refused, as is a configured Standard driver without its receipt policy. The
receipt-only plan cannot substitute for the separate completely-unbound route.
Already-bound projects retain the original versioned rebind plan and semantics.
First binding does not qualify the existing harness, its native target, or its
historical receipts; those require separate lifecycle integration and acceptance.

The operation does not build, execute generated code, delete a prior receipt, or rewrite
accepted source. Changing the binding makes those earlier identities stale by contract;
the final rebuild is what produces current accepted evidence. A
`rebuild.standard_distribution_mismatch` after an intentional upgrade is therefore a
request for this reviewed rebind, not permission to hand-edit a digest or weaken the
resolver.

Destructive upstream removal inference, initialization baseline compaction, and
post-apply lifecycle gates remain separate reviewed work.

`litai update --record-work-items` additionally appends advisory entries to the
project's queue (`docs/roadmap/active-work.md` by default, overridable with
`--queue`). Only classifications that represent real upstream movement produce
entries: each `conflict` becomes its own item because it needs individual judgment,
while `upstream-added` and `upstream-only` are grouped into one item each. Entry ids
are content-addressed, so re-running adds nothing and never reintroduces an item you
checked off. The queue is appended to, never rewritten, and must already exist and be
reachable from the documentation spine; recording makes the documentation authority
review stale by design, because a declared document changed. A source checkout obtains this origin
from Git; a wheel carries the URL and exact build commit as generated distribution
metadata, so installing the wheel does not erase an operator fork. Distribution builds
outside a Git checkout must set `LITAI_BUILD_REPOSITORY_URL` and
`LITAI_BUILD_GIT_REVISION` together; missing, partial, credential-bearing, or non-exact
provenance fails the build. `apply_supported` is false in this
milestone: no file, lock, authority marker, or initialization checkpoint is changed.
Dynamic initialized outputs are explicitly preserved for later reviewed migration.

`litai learn RUN` reads one canonical learning-plan input JSON document and emits
exactly one deterministic, content-identified authority proposal. It classifies the
evidence as Component behavior/interface, Flavor variance, reusable Skill technique,
workflow handoff, routing eligibility, framework defect, or candidate-specific
no-change; it binds the narrow authority owner, affected test suites, and rebuild scope.
The command is read-only: it neither invokes a coding CLI nor edits specifications,
Flavors, Skills, workflows, routing, tests, or framework policy.

`litai project validate [PATH]` searches upward for the project manifest. It is
non-mutating: it checks catalog containment and canonical source-intelligence configuration.
When source intelligence is `none` or a stage is `off`, validation reports that
state and continues. Explicit `litai project source-intelligence sync [PATH]`
and `check` remain fail-closed only for an opted-in provider. Validation then checks onboarding files,
every Component and Flavor, pinned workflow and routing bytes, both skill graphs, and
the rule that forward-generated Component source is not retained in the project. It
enumerates Markdown beneath required
`documentation_roots` with content identities and requires `SKILL.md` links to stay
inside that declared set. It also requires exactly one current documentation-authority
review marker. Its result reports the configured test receipt as `unconfigured`,
`policy-unconfigured`, `missing`, `current`, `stale`, or `policy-mismatch`. Any change
to the bound authority graph makes a previous receipt visibly stale without making the
project unreadable.

`litai project tracker inspect [PATH]` reads Git remotes (the same authority as
`.git/config`, including worktrees) and classifies the issue tracker. GitHub remotes
name `gh` for issues, pull requests, hosted CI, and land; GitLab remotes, including self-hosted hosts
whose DNS labels include `gitlab`, name `glab` for issues, merge requests, CI, and land. The
result includes `issue_list`, `review_list`, `ci_status`, `land_create`,
`land_merge`, `review_status`, and `issue_status` argv. Agents wrap this command and then
invoke `gh` or `glab`; they do not re-parse remotes. Conflicting GitHub and GitLab
remotes without `origin` fail closed as `project.tracker_host_ambiguous`. Tokens in
remote URLs never appear in inspect evidence. This is not GitLab release-gate
dispatch: `litai release check --target gitlab` stays unsupported until RELEASE-005.

`litai project peer-work --when start|end [PATH]` surveys other developers' work
around one cycle. Start lists open issues plus open PRs/MRs, classifies
GitHub review CI (only non-draft reviews whose checks are all success are
`green_reviews`), and on GitHub classifies open issues against the authenticated
GitHub account into `recommended_issues` (assigned to the current member),
`selectable_issues` (unassigned), and `occupied_issues` (assigned only to
others). End lists leftover Git worktrees and local branches that are
not the current checkout, not the default branch, and not already ancestors of
HEAD. The command never removes a worktree or deletes a branch.

`litai project peer-work issue-work [PATH] --issue N [--action check|verify|start|invite|accept|handoff|relinquish]`
manages durable GitHub issue work ownership (ADR 0064). Acting identity comes
exclusively from the authenticated GitHub account (`--actor` is rejected).
`check` inspects observed assignees without mutation; `verify` fails closed if
ownership was lost or conflicts; `start` resumes sole or verified collaborating
ownership without rewriting, or claims an unassigned open issue with
`--authorize-external-write` followed by fresh readback; `invite` and `accept`
record and verify attributed GitHub comment agreement for multi-assignee work;
`handoff --to LOGIN` and `relinquish` update only the relevant assignees without
removing unrelated assignees and verify readback. Non-GitHub forges report this
mode as unsupported rather than simulating GitHub assignment locally.

`litai project parent checkout URL[#REVISION] [--project PATH]
[--repository-fetch-*-seconds N]` clones or updates a
parent working tree under `parents/<id>/` in the *current* project, initializes
submodules, and pulls Git LFS when pointers are present. Use it to search a parent,
edit it, or file issues and review requests against it. Lineage resolution
(`init --from`, `update`, `reparent`) stays non-executing plumbing in
`OBJ_DIR/repository-lineage`. Do not clone parents into `/tmp` or extra Git worktrees.
`parents/` is excluded from the child's index via `.git/info/exclude` and is not catalog
authority. URLs with embedded credentials fail closed.

`litai project ci-plan [PATH] [--mode shard|impact|compose]` detects the project's test
frameworks and emits a fail-closed shard and impact-selection plan. It records which
maintained mechanism exists for pytest, Jest, Go, cargo-nextest, GoogleTest/CTest, and
Swift, or says the mechanism is unavailable. Missing or untrusted impact maps select
the full suite. Compose is impact then shard. This repository's checkpointed
Linux/macOS unittest jobs stay unsharded.

An optional `test_impact` policy can require stricter selection. `full` and `off`
never omit tests. For `auto` and `impact`, shared-core changes force the full
suite. A coverage database by itself does not prove the per-test Component lock,
public interfaces, and selected Flavor/toolchain closure, or the configured
`max_impact_ratio`; missing proof also selects the full suite. Inspect
`upstream_dependency_closure.selection_refusal` in the CI plan for the reason.

For a pull request, pass the CI-provided base commit explicitly:

```bash
litai docs impact . --base "$CI_BASE_SHA"
litai docs check . --changed --base "$CI_BASE_SHA"
```

`docs impact` combines [authored rules](../impact-map.json) with Markdown reverse
references and the immediate link neighbors of edited Markdown. Adopting projects
can supply `documentation_impact` as a project-relative JSON path or inline map;
without it, the CLI looks for `docs/impact-map.json` in the scaffold. Use repeatable
`--changed-file PATH` flags to inspect an explicit change set. `docs check --changed`
validates the graph and scopes the optional cached Mermaid renderer to impacted
Markdown; `docs check --all` keeps full documentation coverage.

`litai project mac-contract RESOLVED_BOM --platform HOST_FAMILY [...]` is the
interoperability bridge for MAC runners and their OpenShell sandboxes. It accepts one
exact canonical CycloneDX 1.7 post-build BOM and writes `.mac/project.yaml` plus
`.mac/project.contract.json`. The YAML uses MAC's `mac.repository_contract.v1` schema;
the compact JSON sidecar binds those bytes to the source BOM, resolved BOM, and resolved
graph identities. Prerequisite commands are projected only from executable paths in
build, test, packaging, deployment, or toolchain-scoped BOM components, plus the
intrinsic `litai` and `git` commands. The command never inspects source,
manifests, PATH, Components, Flavors, or skills as a fallback. If the selected Flavor or
skill closure is absent, repair the existing CycloneDX creation stage and regenerate the
BOM. MAC remains optional and owns contract validation, runner routing, and OpenShell
policy composition.

### Project source intelligence

`source_intelligence` is a required project-level policy record, not a generated
database hash. It selects a provider independently at each lifecycle stage:

```json
{
  "source_intelligence": {
    "schema": "urn:literate-ai:schema:v1:project-source-intelligence-policy",
    "provider_id": "none",
    "command": null,
    "minimum_version": null,
    "artifact_path": null,
    "stages": {
      "project-maintenance": "off",
      "source-generation": "off",
      "cache-consumption": "off",
      "source-to-specification": "off",
      "repository-source-admission": "off",
      "structural-review": "off"
    },
    "artifact_publication": "metadata-only"
  }
}
```

Each stage is `required`, `preferred`, or `off`. Product
`validate`/`build`/`run`/`rebuild` treat source intelligence as off when the
provider is `none`. `preferred` records an unavailable
reason without turning derived intelligence into authority; `off` performs no
provider work. Provider `none` requires every stage off.
Workspace and repository-cache records carry the stage, mode, state, provider ID, and
stable unavailable reason when applicable. A source-generation stage that is `off`
commits and resolves the exact source tree without creating a provider sidecar;
`required` cannot silently instantiate a default provider.

`sync` creates the index when absent and otherwise performs an incremental refresh;
`check` never writes it. Both reject a symlink/non-file database, another project root,
pending changes, worktree drift, malformed status, or an older runtime. `--binary` is a
deliberate invocation override for repository-pinned tooling and CI; it does not rewrite
the manifest command or weaken the provider/version/path contract. Process stderr stays
in local diagnostics and never enters the stable JSON error envelope.

The SQLite bytes are local derived state and remain ignored by Git. Generated-source
identity covers only the canonical `source/` tree. Generation provenance and the
project's passing receipt instead binds stable `source-intelligence` evidence for that
exact tree. This preserves reproducibility without turning a mutable binary cache
into application or specification authority.

### Documentation authority review

Literate documentation is first-class project state, not an optional explanatory
layer. The sole marker has this exact shape and lives in one declared Markdown file:

```text
<!-- literate-ai:authority-reviewed sha256:... -->
```

Its identity binds the current project definition, root `SKILL.md`, Component and
Flavor revisions, exact forward and inverse skills, workflow and routing catalogs, and
normalized declared documentation plus exact declared assets. The marker text itself is
removed before the document identity is calculated, avoiding a self-reference.

After changing any bound authority or documentation, `project validate` reports the
marker as `missing`, `duplicate`, or `stale`. Start with a deterministic reconciliation
plan; this reads declared Markdown and current validated authority without writing or
invoking a model:

```console
litai project documentation-update .
```

The plan reports bounded drift candidates such as obsolete installed commands and
retired source-intelligence claims. For semantic reconciliation, explicitly authorize
both model egress and documentation writes:

```console
litai project documentation-update . --apply --allow-model-egress
```

The coding CLI runs in an isolated JSON-task workspace and returns complete replacement
content. Literate AI accepts only existing UTF-8 Markdown beneath declared
`documentation_roots`, binds each replacement to the original SHA-256 identity, rejects
review-marker changes and secret-like content, and applies validated replacements
atomically per file with rollback. It cannot edit Component/Flavor/skill authority,
locks, receipts, generated source, assets, or ambient files. Apply never records the
review marker.

Review the resulting diff against the new authority graph, then ask the non-writing
review command for the exact replacement:

```console
litai project documentation-review .
```

Its JSON result includes `state`, `authority_identity`, `expected_marker`, and the
current marker document when exactly one exists. After review, `--record` atomically
replaces the sole marker and verifies that it became current:

```console
litai project documentation-review . --record
```

The marker is advisory. Ordinary `litai project validate .` and release preflight
do not require recording it. Review and commit the actual documentation diff;
neither a hash nor planning/applying documentation updates proves human review.

### Coding-agent entry points

After initialization or adoption, run `litai project agent-entrypoints PATH`.
The audit reports each owned delegate, the declared onboarding skill, and a
`ready` flag. A missing, stale or unsafe entry returns exit 1 with the normal JSON
result. It does not modify files, initialize operator configuration, invoke a
coding provider, write telemetry or discover MCP servers. Debug-file output and
MCP discovery flags are refused for this command.
The onboarding frontmatter and provider YAML are limited to 1 MiB, 4,096
composed nodes and 32 nesting levels. Scalar aliases remain supported; shared
mapping or sequence aliases are reported as unsafe or invalid to bound expansion.

Before treating onboarding as complete, review an authored change that creates
missing delegates or points stale ones to the declared `agent_skill`, preserving
existing custom instructions. Rerun the audit until ready. Provider metadata must
retain its actual `$literate-ai` prompt; fenced examples and comments do not
satisfy Markdown delegation. The current v2 project definition also permits a
portable relative `agent_skill` path such as `docs/onboarding.md`; it must retain
the Literate AI onboarding frontmatter. Delegates must reference that declared
file, and a custom-path provider prompt must name it alongside `$literate-ai`.
Legacy v1 definitions retain their published root `SKILL.md` requirement. The audit checks only the selected canonical root,
uses the nearest project for a nested path, and leaves independently owned child
metadata alone. It never recursively repairs pinned parents or retained evidence.

`litai project adopt-original` includes the same `agent_entrypoints` observation
in its plan and apply results. A successful metadata-only authority binding can
still have `agent_entrypoints.ready: false`. It does not create compatibility
files or claim agent-discovery, native lifecycle, package or release admission.

### Parent README links

After successful initialization, adoption, update or reparenting, use
`litai project parent-readme PATH` to plan descriptive root README links to the
project's declared direct parents. Add `--apply` with file-write authorization,
then repeat the plan to verify idempotency. Authored prose remains outside the
helper's managed attribution block; root projects receive no invented parent.
For a local-only parent or a forge with a different browser address, supply
`--browser-url REPOSITORY=URL` for that declared parent using its verified browser
URL. The installed launcher supplies the framework runtime, including isolated
installations.

### Project test receipts

`litai project test-receipt verify-evidence` authenticates a complete retained evidence
graph against an independently prepared plan and explicit pinned-key trust policy:

```bash
litai project test-receipt verify-evidence plan.json --project . \
  --policy trusted-policy.json --revocations current-revocations.json \
  --store local=/absolute/physical/path/to/store \
  --retention subject-retention.dsse.json --retention run-retention.dsse.json
```

Repeat `--retention` for every detached signed locator needed to cover every graph
object. Use `--monorepo-store ID=REPOSITORY` for the repository's
`verification/evidence` CAS or `--https-store ID=HTTPS_URL` for a read-only HTTPS
store. Store IDs must be unique across all three options. Filesystem store paths
must have no symbolic-link components. HTTPS uses verified TLS with no ambient
credentials, proxy routing or redirect following.

For a retained compact current map, replace the detached `--retention` arguments
with `--current-map current-map.json --bundle-store /absolute/physical/path/to/bundle`.
Both options are required together. The canonical map is bounded to 256 KiB and
references the stored plan and detached proofs. Continue to supply the independent
plan, policy, revocations and signed graph store mappings. The bundle cannot replace
availability checks against those graph stores. Verification repeats finalized
receipt validation and rejects a map that changes during reads. Its result includes
`current_map_identity`; it does not install the map as the project's current receipt.
If a map has been installed at the configured receipt path, ordinary receipt inspection
reports `authentication-required` and `authenticated: false`. `require-current`
refuses it until the caller uses fresh evidence verification with independent inputs;
an earlier successful verification does not change that read-only inspection state.

To retain the complete verified bundle and replace the configured receipt with its
compact map, use the explicit publication command:

```bash
litai project test-receipt publish-evidence plan.json --project . \
  --policy trusted-policy.json --revocations current-revocations.json \
  --store local=/absolute/physical/path/to/source-store \
  --bundle-store /absolute/physical/path/to/retained-bundle \
  --retention subject-retention.dsse.json --retention run-retention.dsse.json
```

Provide all detached roots, as for verification. The full matrix must bind a canonical
finalized receipt that satisfies the project's current suite and runner policy.
Publication verifies the graph before retaining bytes, reads each retained object back,
then verifies again under the project lifecycle lock before atomic pointer replacement.
It reloads the independent plan, policy, revocations and project authority during this
flow. Failure preserves the prior receipt, though unreferenced immutable bundle objects
may remain. Success reports the map and verification identities and whether the pointer
changed. Subsequent use still requires fresh verification against the original signed
store mappings. This command grants no execution authority and does not configure
release admission policy.

For a gate that requires the project's configured current receipt to be authenticated,
use `litai project test-receipt require-current-evidence plan.json --project .` with
the same `--policy`, `--revocations`, `--bundle-store` and signed store mappings.
This read-only command selects the receipt path from the project definition; it has
no `--current-map` override and accepts no unsigned fallback. It reloads the configured
path and project authority after full retained-graph verification and reports
`current_receipt_path` on success. Use this operation in an authenticated release gate;
`require-current` retains its local consistency meaning. Local unsigned receipt
inspection explicitly reports `authenticated: false`, even when its state is `current`.

The v2 `evidence-verification.schema.json` defines the plan and compact result.
The plan binds current project authority, the root envelope and the full independently
expected run graph. Requirements are ordered by envelope content identity; each
includes an exact run expectation, child edges and named artifacts. Prepare the plan,
policy and current revocations from trusted execution authority, independently of
producer assertions. Policy and revocation records use `evidence-trust.schema.json`.
The command bounds each JSON input to 4 MiB and each detached DSSE root to 16 MiB;
all evidence shares the graph's 1,024-object and 256 MiB total bounds. It checks the
current clock and reloads revocations after retrieval, then rechecks project authority,
plan and policy. Missing bytes, partial coverage, substitutions and invalid signatures
fail even when the remaining evidence is valid.

Success reports authentication and retention observed during this check, plus content
identities and counts. It does not update `verification/current.json`, promote a
receipt, authorize execution or promise future storage availability. The command
suppresses host updates, MCP setup and event journaling; MCP discovery and debug-file
output are refused. CI identity admission and durable receipt promotion remain
separate from this pinned-key verification operation.


Known failures are repair-checkpoint state, not passing receipts. Manage them through
the explicit `litai project test-checkpoint inspect|annotate|revalidate|clear`
operations. `annotate` requires an exact pin, test key, context or universal-authority
identity, failure fingerprint, evidence run/node, cause, and credential-free reason;
`--expires-at` selects an expiry policy, otherwise revalidation is manual. External
runners submit strict per-test `start`, `passed`, `failed`, `skipped`, or
`known-failure` events through `test-checkpoint import`. Unmatched starts become
failures, and a known-failure event is admitted only when its annotation and original
failure identities match exactly. The ledger's typed `last_report` keeps
passed/failed/known-failed/skipped/executed totals visible while its nonzero result
prevents a passing receipt. `--release-evidence` rejects retained known-failure events.
The built-in Python adapter folds the discovered test-source bytes into its default
suite pin; an external runner is responsible for supplying an equivalently exact pin.

`test_receipt` is an optional, normalized project-relative path. When present, it must
not overlap `literate.project.json`, `SKILL.md`, or any declared catalog root. Canonical
projects use one replaceable file and an explicit admission policy:

```json
{
  "test_receipt": "verification/current.json",
  "test_receipt_policy": {
    "schema": "urn:literate-ai:schema:v1:project-test-receipt-policy",
    "suite_id": "sample-host-e2e",
    "suite_version": "0.1.1",
    "runner_identity": {
      "schema": "urn:literate-ai:schema:v1:content-identity",
      "algorithm": "sha256",
      "digest": "...64 lowercase hex digits..."
    },
    "required_evidence_kinds": [
      "acceptance-result",
      "build-result",
      "generation-provenance",
      "lifecycle-command",
      "lifecycle-plan",
      "lifecycle-request",
      "observation-result",
      "resolved-sbom",
      "security-scan-report",
      "source-cache-decision",
      "source-cache-lifecycle",
      "source-sbom",
      "test-report",
      "test-runner",
      "workspace-admission"
    ],
    "minimum_test_count": 100
  }
}
```

The policy is project authority. It admits exactly one suite ID and semantic version,
requires at least the configured number of passing tests and named evidence roles, and
requires `test-runner` evidence to equal the configured runner content identity. A path
without a policy is storage configuration, not release authority: `update`, `check`,
and `require-current` all fail closed. This is a local, unauthenticated Git assertion
whose allowlist binds claimed identities; it is not by itself cryptographic or remote
attestation that the external artifacts exist. Systems needing that guarantee must
authenticate and retain the content-addressed evidence behind those identities.

`litai rebuild` independently requires the complete base lifecycle role set shown above,
even if a weaker policy is accidentally configured. A driver with package, publication,
or deployment extensions must also return the corresponding extension evidence.

The framework does not infer a passing run from console output. A lifecycle driver
writes a provisional assertion after testing one exact subject. Only `litai rebuild`
may cross the **supported API/TCB boundary** after validating current lifecycle and
outer publication effects. It emits a finalized candidate envelope containing the
provisional, request, command, cache control/decision/lifecycle, and raw-receipt
identities plus the nested receipt. Public `update` and `check` reject both provisional
assertions and extracted raw receipts. This API convention is not a cryptographic trust
anchor against a same-authority filesystem writer; use an authenticated operator ledger
or signature when that threat is in scope.

On successful promotion, Git stores the canonical finalized envelope. The envelope
retains the exact Component-lock set and outer lifecycle/cache identities needed to
reconstruct the qualified project authority. Its nested receipt remains deliberately
compact: `schema`, `project`, `project_revision`, `subject`, `suite` (`id`, `version`,
and `revision`), a positive `tests` count, `result`, and an `evidence` object mapping
each allowed evidence kind to one SHA-256 identity. `project_revision`, `subject`, the
suite `revision`, `result`, and every evidence value are content-identity URIs. Passing
is implicit and structurally enforced: there are no outcome, passed, failed, or skipped
fields to contradict it. Canonical storage is minified JSON and carries no timestamps,
paths, logs, payloads, or other run ephemera.

`source-sbom` identifies the validated pre-build CycloneDX document generated at
`source/.literate/sbom.cdx.json`; `resolved-sbom` identifies the separately verified
post-build document with exact resolved versions. Requiring both roles binds dependency
evidence into the compact receipt without putting either full graph in Git.

`project_revision` is the identity of the same complete authority-review input graph
reported by `project documentation-review`: the project definition, onboarding skill,
Components and their specifications, Flavors, exact skill graphs, workflow and routing
catalogs, and normalized declared documentation and assets. A change to any of those
inputs makes the committed receipt `stale`, even when `literate.project.json` itself is
unchanged.

```console
litai project test-receipt update /tmp/test-candidate.json --project .
litai project test-receipt check /tmp/test-candidate.json --project .
litai project test-receipt require-current --project .
git add verification/current.json
git commit -m 'Record current passing test receipt'
```

`update` bounds and validates the finalized candidate, verifies its nested receipt's
project and policy binding, writes the canonical finalized envelope, and performs an
idempotent atomic replacement. It rejects raw/provisional inputs, symlinks,
invalid existing receipts, concurrent replacement, another project or authority
revision, an unauthorized suite or runner, missing required evidence, too few tests,
and any failed or skipped result. `check` requires both current policy admission and
exact canonical candidate equality. Neither command runs a test suite or invokes Git.
`require-current` needs no candidate: it fails when policy is absent, or when the
configured receipt is absent, invalid, stale, or no longer satisfies policy.
On success it reports both the receipt's and current authority revision identities. It
also does not rerun tests. Failed and skipped runs therefore leave the last passing
receipt untouched; ordinary Git history, rather than an append-only receipt log,
records earlier committed states.

The general generation CLI does not select a project's generated-suite executor;
`update` and `check` consume an outer-finalized candidate. The sample host runner is the
reference adapter: it validates and executes every model-generated case against the
exact built artifact, runs its separate hidden-oracle and entropy cases for acceptance,
and writes only its provisional assertion to the driver-side `--test-receipt PATH`.
`litai rebuild` validates and finalizes it. Other projects must provide the same
manifest → exact run → provisional assertion → outer-finalized candidate seam for their
own build and test systems.

A project created by `litai init --convert` instead receives the exact retained-only
policy derived from its admitted harness inventory. Run it with:

```console
litai project test-receipt run-retained /tmp/retained-candidate.json --project .
litai project test-receipt update /tmp/retained-candidate.json --project .
litai project convert-stage advance --to retained --project .
litai status --project .
```

The retained receipt producer reads its inventory, baseline, parity, and
lift-and-shift records from the selected framework directory's `.literate/`
directory. In a partially placed legacy project that declares `litai/`, it
still resolves the existing wrapper, retained implementation, and configured
receipt path from the application root. An old root copy cannot supply a missing
record. A declared retained layout still requires its own transition and
requalification before legacy receipt production can proceed.

A framework-directory change updates project authority. Renew the reviewed
documentation and use the retained receipt producer to earn current evidence
from the unchanged native commands. The prior receipt stays stale until the
normal publication step. Component lock renewal, catalog provenance and update
bases, scope refresh and readmission, shared host references, cache coordinates,
and a recoverable migration transaction have separate owners. There is no
public writer for canonical relocation.

Failures preserve the harness's 8,192-character combined diagnostic budget through
the CLI, plus a bounded headline allowance. Reported ENOSPC, disk-full and quota
errors are prioritized ahead of ordinary output; both stream tails remain visible.
A report from command output is an investigation hint, not a capacity measurement.
Check free space, quota and inode headroom on the execution worker, including its
workspace, temp and cache volumes. A directly observed local OS ENOSPC/EDQUOT error
uses `project.host_storage_exhausted`; generic exit status 2 does not. Failure never
publishes a passing candidate or authorizes cleanup.

`--worker-id local` keeps this execution on the controller and does not load a worker
catalog, even when `--worker-config` is present. Any other worker ID loads the private
catalog selected by `--worker-config`, `LITAI_WORKER_CONFIG`, or the platform-resolved
user configuration path and requires an exact SSH entry whose declared OS is Linux or
macOS. Unknown IDs, command workers, Windows workers, and workers without an explicit
POSIX OS fail before transport.

The remote path sends only the admitted retained source-scope archive, canonical
harness inventory, selected worker declaration, and identity-bound request. The
Git-visible scope recursively includes tracked and nonignored untracked files from
each initialized Git submodule, including nested initialized submodules. Uninitialized
gitlinks remain absent, ignored child roots remain excluded and accounted for, and
Git administrative state is never flattened into the source archive. All included
child bytes participate in the ordinary scope, tree, and archive identities.
The
controller also sends a deterministic ZIP of its current `literate_ai` package so an
older configured worker launcher can expose the current internal
`worker execute-retained` receiver without changing the worker installation. The
request binds the runtime ZIP's SHA-256 identity and size; the receiver independently
rechecks both. The configured launcher runs with only that exact ZIP on `PYTHONPATH`,
with user-site loading, bytecode writes, and launcher self-update disabled for the
receiver. Receiver-only Python controls are removed before retained commands run, so
they cannot alter a project's interpreter search path or user-site behavior. The
receiver safely extracts and executes the retained projection, returns bounded canonical
sanitized phases plus its actual platform, and removes attempt directories. Cleanup is
mandatory and receives a separate bounded five-minute allowance for large generated
trees.
The controller validates the request, source, inventory, runtime, and worker bindings
before finalizing the candidate. This initial slice does not import or claim the
separate full remote evidence-bundle custody protocol. Qualified external sibling
projections are not yet transported remotely.
Both the admitted source content and compressed source archive are limited to 2 GiB
and 100,000 source entries. This matches the existing finite host-install archive
ceiling, remains below the 8 GiB remote-evidence ceiling, and avoids the earlier
256 MiB cutoff for large retained repositories. Archive capture and digest validation
stream through bounded files; safe extraction validates all members before exposing
the attempt workspace. The separately identity-bound canonical inventory may be at
most 32 MiB; remote control results remain limited to 1 MiB.
The coordinator runtime ZIP admits only portable regular files beneath `literate_ai`,
rejects links and special files, omits `__pycache__`, `.pyc`, and `.pyo` content, and
uses canonical stored ZIP members with fixed modes and timestamps. Its limits are
20,000 files, 32 MiB per file, 192 MiB total package content, and a 256 MiB archive.

The first command copies only the captured authored-source scope to a disposable
directory, executes every admitted build/test/package/CI stage with its recorded working
directory, and writes a new external evidence document plus outer-finalized candidate.
If conversion qualified external sibling destinations, repeat each one with
`--harness-workspace-link DESTINATION=SOURCE`; missing or extra destinations fail before
execution, while the source locator may differ on another host. The portable topology
must match conversion evidence, and the exact operator-local locator set is represented
only by an opaque identity in the runtime request and evidence.
It binds the current authority and Component-lock identities, worker/platform, runner,
commands, source scope, phases, artifacts, logs by digest, and an exact positive test
count. Current retained-source bytes are part of project authority, so an implementation
edit makes the committed receipt stale; a command that mutates authored source in its
disposable copy cannot earn a candidate. The receipt never claims native Component
generation or independent acceptance. Any failed, skipped, expected-failure,
known-failure, empty, or uncounted test phase is ineligible, and neither output may be
inside project authority or overwrite an existing file. The ordinary `update`, `check`,
and `require-current` boundary remains unchanged.

### Inspecting Git-submodule orchestration

`litai onboard orchestrate plan PATH --declaration FILE` is a separate read-only
profile for exact Gitlink inventory and explicit child dependency relationships.
`check` takes the same arguments plus a required `--expected-plan-identity` and
recomputes current inputs. See the [declaration format and boundaries](getting-started.md#plan-a-git-submodule-orchestration-project).
Neither command initializes, flattens or fetches children; a current check is not
proof of child acceptance or publication. Ordinary adoption policy is unchanged.

Add both `--project-id ID` and `--project-version VERSION` to `plan` and `check`
to review an initialization plan, including its exact root-owned file set.
`initialize` requires those same arguments, the initialization plan's
`--expected-plan-identity` and `--acknowledge`. It adds only root orchestration
authority, validates staged files, publishes the manifest last and preserves child
repositories. Existing targets refuse; this is not an overwrite or refresh command.
The [initialization walkthrough](getting-started.md#plan-a-git-submodule-orchestration-project)
describes rollback and unqualified child/release boundaries.

`litai onboard orchestrate refresh plan PATH --request FILE` reads an exact canonical
`literate-ai/orchestration-refresh-request@1`, verifies every requested commit
against the root-declared remote, and reports current/prospective authority plus local
custody and publication identities. `check` recomputes that plan with
`--expected-plan-identity`; both operations are read-only. `apply` adds
`--acknowledge`, recomputes the same plan, and commits the live transaction with the
root manifest last. All operations accept the shared bounded
`--repository-fetch-*-seconds` options. The result reports changed versus no-op
honestly, preserves independent child authority, and does not qualify child
acceptance or crash replay. A changed apply reports that the root documentation
authority requires review; record its new marker before planning another refresh.
See [repository lifecycle](repository-lifecycle.md#review-and-apply-exact-child-pin-refreshes).

For an exact initialized root with `repository_orchestration`, `lock PATH` composes
`.literate/repository.lock.json` with root-owned Component locks. `lock --check` and
`--diff` are read-only, including Component inspection; `plan PATH` refuses missing
or stale repository/Component locks. `verify PATH --gate locks` requires the root
repository lock and checks existing committed root Component locks. Root results
distinguish declared child pins from local checkout observations; neither result
authorizes child execution, publication or re-pinning. These commands do not traverse
child catalogs. An ordinary Component invocation keeps its existing behavior.

Repository-root invocations reject model/recipe/large-review options, ambient
`LITAI_MATRIX_CELL_ROOT`, explicit MCP discovery and debug-file output. Flavor/target
selectors require root-owned Components. Root inspection has no implicit updater,
telemetry or journal side effects. See the [root lock walkthrough](getting-started.md#plan-a-git-submodule-orchestration-project)
for identity and partial-update boundaries.

### Reviewing multiple build roots before adoption

Video walkthrough:
[Adopt an existing project](../courses/03-adopt-an-existing-project/03-adopt-an-existing-project.mp4)
([captions](../courses/03-adopt-an-existing-project/03-adopt-an-existing-project.vtt)).

`litai onboard adopt PATH --profile convert` reports `conversion.build_root_candidates`. A marker
such as `kit/repo.toml` is a candidate, not a selected Component or a proven
independent build. The default continues to use one retained wrapper.

For explicit refinement, provide a selection file outside the source tree, for
example a two-root repository with a shared directory:

```json
{
  "schema": "literate-ai/monorepo-adoption-selection@1",
  "components": [
    {
      "name": "kit", "root": "kit",
      "commands": [
        {"id": "build", "command": "make", "cwd": "kit", "evidence": "kit/Makefile"},
        {"id": "test", "command": "make test", "cwd": "kit", "evidence": "kit/Makefile"}
      ]
    },
    {
      "name": "runtime", "root": "runtime",
      "commands": [
        {"id": "build", "command": "make", "cwd": "runtime", "evidence": "runtime/Makefile"},
        {"id": "test", "command": "make test", "cwd": "runtime", "evidence": "runtime/Makefile"}
      ]
    }
  ],
  "shared_sources": [
    {"path": "shared", "owner": "kit", "consumers": ["runtime"]},
    {"path": "README.md", "owner": "kit", "consumers": []}
  ]
}
```

```console
litai onboard adopt PATH --profile convert --root-plan SELECTION.json
```

Adapt the example to the real files and commands. Every captured source file outside
selected roots needs an explicit owner, including root-level drivers, configuration
and documentation. Shared consumers are declared usage, not inferred dependency
proof. The plan binds exact bytes and executable bits, and rejects overlaps,
missing ownership, unavailable command evidence and indirect source paths. Inspection
executes no declared command. See [the custody contract](../architecture/monorepo-adoption.md).

Planning remains read-only. To authorize real execution of every selected root's
declared harness, add `--run-baseline`; without it the plan reports
`apply_supported=false`. Then apply with `--apply --acknowledge --expect-plan` and
the exact reviewed onboarding plan identity. The conversion publishes distinct
source-free Components, retained receipts and per-Component `retained-source`
boundary-transfer state while keeping the original source beneath the legacy wrapper.
Source changes invalidate the reviewed identity. To use the existing single-wrapper
conversion instead, omit `--root-plan` and review that separate plan.

For a single Cargo workspace, select one root at `.` to override a baseline
command without editing `Cargo.toml` or splitting the workspace:

```json
{
  "schema": "literate-ai/monorepo-adoption-selection@1",
  "components": [{
    "name": "workspace", "root": ".",
    "commands": [{
      "id": "test",
      "command": "cargo test --locked --offline -p healthy",
      "cwd": ".", "evidence": "Cargo.toml"
    }]
  }],
  "shared_sources": []
}
```

Use the same read-only plan and acknowledged apply sequence above. A one-root
selection also supplies the quarantined baseline and wrapper-parity commands;
the converter does not silently run the old broad test command afterwards.
Detected phases without an override remain required. The plan and inventory
record the selected command and its detector predecessor. A scoped test command
qualifies that scope only; other upstream tests remain unqualified.

### Renaming an adopted project

After deliberately changing the authored `project_id`, an original-source
converted project needs an explicit identity migration. The initial mismatch is
a refusal, not permission for ordinary operations to adopt the new name:

```console
litai project identity migrate --project PATH --from-project-id OLD
litai project identity migrate --project PATH --from-project-id OLD --apply --acknowledge --expected-plan-identity sha256:REVIEWED_DIGEST
```

Review the new ID, exact source/authority bindings, prior conversion state and
two-file write set. Apply rechecks those inputs under the lifecycle lock, retains
immutable hash-linked rename history, and atomically changes conversion identity
without advancing its stage. Existing history and receipts are never relabelled.
Readers refuse missing or altered rename history. A history-only interruption
can be retried against a fresh reviewed plan; it grants no new authority.

The command supports wrapped, retained and drafted converted projects. It refuses
original-unconverted and specification-qualified authority. After migration,
refresh retained membership below and run/adopt a fresh retained receipt under
the new project identity. The rename itself never proves qualification.

### Place retained legacy project metadata

Run the read-only migration plan from the application root or a subdirectory.
The supported migration places the canonical manifest and recognized retained
producer records under `litai/`. Native commands still resolve from the
application root. Review the plan's `held` and `remaining` entries for catalog
and documentation references, evidence renewal, and paths that need an
ownership decision. The result reports whether placement is complete.

An ordinary inline Markdown link to a moved file requires explicit approval
before the migration may rewrite it. Use the same repository-relative
`--rewrite-reference` values to plan and apply. Shared root integrations and
native implementation remain under their existing owners.

```sh
litai project layout plan --migration --project PATH
litai project layout plan --migration --project PATH --rewrite-reference docs/user/project-layout.md
litai project layout apply --project PATH --plan-identity sha256:REVIEWED_DIGEST --acknowledge --rewrite-reference docs/user/project-layout.md
```

Use `--place-forward-skills` with the migration plan and apply to also place
specification-to-source Skill files owned by the recorded upstream imports.
Review the exact destinations in `forward_skill_placements`. The migration keeps
imported contents and source identities while updating their physical catalog
and update coordinates. Existing typed Skill references select their recorded
contained files. A competing old-root copy or mixed import owner blocks
selection. Local-only Skills and host-managed files remain where they are.

Use `--place-imported-catalogs` to include imported Agent Skills,
source-to-specification Skills, Flavors, Components, samples, workflows, and
routing files in the same transaction. Review
`catalog_placements` for the exact destinations and `catalog_placement_blockers`
for files with known literal commands or host references. Use
`--rewrite-reference` to approve exact catalog-path edits in root onboarding
and project documentation. Select the same paths for plan and apply. Imported
authoring retains its original logical references and bytes.

Use `--place-release-policy` to move an explicitly selected converted project's
`literate.release.json` into `litai/`. The policy keeps its bytes and identity.
Release planning binds the effective manifest and sample Component coordinates
and requires a new plan after placement. Host changelog and release engineer
files retain their application paths. Native bootstrap projects keep release
execution with native tooling.

After an interruption, use `project layout recover` from the application Git
root with the same reviewed digest. If recovery reports a conflict, inspect the
named changed file and retained Git journal before retrying. The placement writer
requires an exclusive same-filesystem rename on a supported POSIX host.

Refresh retained scope and earn a new native test receipt after placement.
Verification reports the current authority and receipt gates. During partial
placement, update reports root template additions and dependent Markdown changes
that need a contained destination under `layout-pending`.

### Refreshing retained source membership

When upstream adds or removes files in the retained implementation, inspect:

```console
litai project retained-scope refresh --project PATH
```

Review `added`, `removed`, `source_members`, the old/new inventory, and the authority
review. Apply that exact plan identity explicitly:

```console
litai project retained-scope refresh --project PATH --apply --acknowledge --expected-plan-identity sha256:REVIEWED_DIGEST
```

For a refined monorepo whose Component custody is stale, also pass
`--run-component-baselines`. The apply then revalidates the stored ownership plan,
executes only Components whose exact retained revision is stale, reuses unaffected
receipts, and republishes the complete source-free custody set transactionally.
Without that explicit execution flag the refresh refuses.

This operation reuses Git-visible source capture (including nonignored untracked
files), or the existing pruned-filesystem policy when Git is unavailable. It does
not redetect or replace admitted harness commands, edit source, or advance conversion
stages. The default single-wrapper path executes no harness; refined Component
execution occurs only with `--run-component-baselines`. Indirect source/metadata
paths refuse. When an adopted project is already at `qualified`, refresh succeeds if
and only if its qualification rests on independently registered, disjoint qualified
native children outside the retained implementation and the parent itself holds no
promoted Component authority projection; the plan binds the current native child
registry and verified qualified projection identities, preserves `qualified`
authority, and makes the old retained receipt stale until `project test-receipt
run-retained` and `project test-receipt update` earn a current receipt covering the
revised scope. Projects whose own source is promoted into the parent's Component
authority projection remain refused because specification authority owns changes to
promoted source. Inspect a new plan after any input drift; an unchanged plan applies
as a no-op.

The original baseline, wrapper parity, lift-shift evidence and receipt remain on
disk. Reviewed refresh plans are retained beneath `.literate/retained-scope-refresh/`
as history, not execution evidence. The refreshed inventory and receipt policy make
the old receipt stale. Earn a new external candidate with `project test-receipt
run-retained`, publish it with `project test-receipt update`, and verify with
`project test-receipt require-current`. Recorded conversion stages are historical;
later advancement requires the new receipt, not the pre-refresh one.

Refresh, retained execution and receipt publication share the project lifecycle
lock. Ordinary partial-write failures restore owned metadata without reverting source
edits. If a process exits abruptly between metadata writes, mismatched policy or
review blocks qualification; inspect and acknowledge a fresh refresh plan to reconcile
that state. Review or restore any unrelated concurrent edits before retrying.

### Coding CLI selection and generation boundary

Set `CODING_CLI` to exactly `codex`, `claude`, `cursor-agent`, `opencode`, or `pi`. If it is
unset, the command selects the first executable on `PATH` in that order, or in the order
given by `LITERATE_AI_CODING_CLI_PRIORITY` (a comma-separated list of distinct names that
restricts discovery and fallback to the names listed). An explicit unavailable
selection is an error; there is no fallback. The command invokes the agent
non-interactively and reports the coding CLI, selected model, recipe identity, and
Flavors. Before route compilation it resolves and hashes the executable. The result
records that exact executable and selection, the command and request identities, the
execution plan, requested stage/route metadata, and the resolved
Component/composition/target/Flavor/effective-revision identities. Requested stages are
request evidence, not a claim that the opaque CLI independently acknowledged them.

For OpenCode, a bounded, prompt-free `opencode run --help` probe checks the exact
pinned executable before model egress. Both CLI majors are supported: v1 must
advertise `--pure`, `--dir`, `--agent`, and `--format`; v2 must advertise
`--standalone`, `--agent`, `--format`, `--model`, `--print-logs`, and `--log-level`.
V1 keeps `--pure run --dir WORKSPACE`; v2 uses `run --standalone` from the detached
workspace, with native ordered permissions. The v2 private server receives the
invocation's credentials and emits its logs into the captured stderr stream.
Before supplying a v2 prompt, a second bounded `debug config --standalone` probe
must confirm only the temporary configuration directory and the exact owned
configuration document. Ambient integration documents, system/MDM configuration,
failed probes, and missing capabilities fail as `coding_cli.incompatible`, with
no fallback to another provider. Before any v2 server starts, LitAI also assigns private XDG config/data/state/cache
roots, a fresh database, a private temporary directory, and a home discovery
override that suppresses ambient `~/.agents` skills. V2 uses provider credentials
supplied through the process environment; it does not import saved OpenCode
logins, sessions, or integration/plugin state. V1 keeps its existing saved-login
behavior. The default host-install manifests remain pinned to v1;
using v2 does not require upgrading an existing v1 installation.

The subprocess receives only explicit system launch, proxy/certificate, and
provider-auth environment keys; inherited `PWD` is replaced with the output workspace.
Persisted login is scoped to the current machine and user profile. Check it with
`codex login status`, `claude auth status`, `cursor-agent status`, or
`opencode auth list`, or supply the
selected provider's supported environment credential (`OPENAI_API_KEY` through
`codex login --with-api-key` or `CODEX_ACCESS_TOKEN` through
`codex login --with-access-token`; `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, or
`ANTHROPIC_AUTH_TOKEN`; `CURSOR_API_KEY`; or an OpenCode-provider credential such as
`OPENCODE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or
`OPENROUTER_API_KEY`). OpenCode v1 can use a stored provider login configured with
`opencode auth login`. Isolated v2 requires process environment credentials
(such as `OPENROUTER_API_KEY`); an interactive v2 login is not imported. Literate AI forwards allowed values to the selected process but
never writes them. `CODEX_API_KEY` remains a forwarded
compatibility input for custom Codex provider configurations, but it is not the
documented credential name for the standard Codex login flow.
Every provider is reported as non-hermetic with its actual clean/sandbox profile and
limitations. Generated output is bounded to 4,096 filesystem entries, 1,024 files,
16 MiB total, paths of at most 512 UTF-8 bytes, and 32 path components. Stdout and
JSON-task stderr are independently capped at 1 MiB while the process runs;
source-generation stderr uses the 16 MiB generated-tree budget because supported coding
agents stream file-operation progress there. Exceeding any applicable bound terminates
or rejects the operation instead of returning a partial tree.

Every coding CLI invocation is a clean major rebuild in a new empty output directory.
It must generate the implementation and `source/tests/manifest.json` from the exact
current recipe. The manifest contains 3–256 unique cases, includes example, boundary,
and invariant coverage, cites only current non-acceptance specification documents, and
cannot reuse acceptance-interface argument vectors. A prior generated source or test
tree is never an input and must not be copied into the project.

The Standard node adapter additionally requires that directory to exist already, be
absolute, empty, non-redirected, and bound to the node's exact workspace-allocation
identity. Its successful return is source-only evidence. It deliberately performs no
source indexing, build authorization, compilation, test execution, acceptance,
admission, or cache publication; those belong to later lifecycle ports.

An application specification may include an optional provider map:

```json
{
  "models": {
    "codex": "MODEL_FOR_CODEX",
    "claude": "MODEL_FOR_CLAUDE",
    "cursor-agent": "MODEL_FOR_CURSOR",
    "opencode": "provider/MODEL_FOR_OPENCODE"
  }
}
```

A Flavor may instead include one content-pinned `authoring_inputs` reference with kind
`model-selection`. Its JSON document uses schema
`literate-ai/coding-model-selection@1` and the same `models` map. A selected Flavor's
entry for the active CLI overrides the application entry; conflicting selected Flavor
entries fail closed. A specification-to-source skill may declare the same provider map
as `models` in its typed manifest. Because one forward generation request invokes the
selected skill set as one bounded coding-agent call, explicit selected-skill values must
agree. The resolved value is passed through the active command's model option.

For `plan`, `build`, `test`, `generate`, and `rebuild`, `--model MODEL` establishes the
pipeline scope. Resolution then enters the current Component, each selected Flavor role,
and the selected skill invocation in that order. An omitted inner value inherits its
parent; an explicit inner value overrides it; equally specific conflicting values fail
before model egress. Every binding is immutable and parent-linked, so completing a nested
Component or skill task automatically restores the enclosing model for the next sibling.
Omitting all values retains the coding CLI's configured default and sends no model flag.
`run` accepts no `--model` because it executes an already-retained artifact.

Each coding-CLI session also keeps an explicit model stack in `contextvars`, so every
thread and agent has its own stack. Frame 0 is the session model. Nested Component,
Flavor, skill, and in-spec sectional changes push when the model changes and pop when
leaving that scope; generation uses the top. Push, pop, and depth are part of the
specification language. A Component may author:

```markdown
<!-- literate-ai:model-stack op="push" model="openai/o3" section="algorithm" -->
...
<!-- literate-ai:model-stack op="pop" section="algorithm" -->
```

The spec-to-code converter uses the pushed model until the matching pop. Querying depth
from that language reads the current stack. The stack never reaches depth 0: popping the
only remaining frame is refused, a warning is emitted, and the log records the precise
caller (file, line, function) plus the specification location of the pop. See
[ADR 0018](../decisions/0018-never-empty-per-agent-model-stack.md).

Command-worker requests carry both the caller's pipeline selector and the exact content
identity of the complete resolved model-scope set. That binding participates in dispatch
authority; a remote worker may not silently reinterpret or replace it.

The invocation flags follow the official [Codex CLI reference](https://developers.openai.com/codex/cli/reference/),
[Claude Code CLI reference](https://docs.anthropic.com/en/docs/claude-code/cli-usage),
[Cursor Agent parameters](https://docs.cursor.com/en/cli/reference/parameters), and
[OpenCode v1 CLI reference](https://opencode.ai/docs/cli/) and
[v2 CLI reference](https://opencode.ai/v2/docs/cli/commands/).

Codex tasks, source generation and authentication diagnostics use private SQLite
and log directories outside generated outputs. Each directory remains owned through
bounded child completion and is removed afterward. Optional remote-plugin catalog
loading is disabled per invocation; automated generation uses its bound recipe
authority. HOME, authentication, selected models, sandboxing and finite resource
limits are preserved. These overrides use the official
[configuration settings](https://learn.chatgpt.com/docs/config-file/config-reference).

OpenCode runs in a
detached temporary workspace with the detected major's isolated invocation.
V1 uses pure-plugin mode and its legacy permission map; v2 uses a private server,
native ordered permissions, and policies denying external plugins, skills, and MCP.
Both use an owned config directory, suppress project/Claude discovery, disable
updates, and allow only read/edit/list/glob/grep through deny-by-default rules. That provider
policy is not an operating-system sandbox, so LitAI admits and materializes only the
validated `source/` byte map into the candidate root.

Source-cache resolution is a manifest-configured framework service consumed by a
project lifecycle driver; it is not a separate mutable-cache CLI. Publication,
settings, and security-policy operations likewise remain typed integration services
unless a project's content-pinned driver exposes them as explicit rebuild extensions.

## Settings contracts

The settings registry supports typed sections, schema versions, migrations, validation,
and layered scopes. Integrators may merge defaults, repository, workspace, user,
machine, and run settings while preserving per-value provenance. Secrets should be
references to an external secret provider, never plaintext values smuggled into a
Component definition.

Settings are operational state and do not perturb semantic Component identity. A product
such as OVA renders the same typed registry in its own UI and should keep separate
sections for models, cache, targets/Flavors, security, and publication.

## Environment and paths

The framework core does not prescribe one user cache directory or credential layout.
Products select platform-appropriate locations through settings and adapters. Do not put
machine-local cache paths, tokens, or mutable aliases in `component.md` or its generated
lock.

`LITERATE_AI_SCHEMA_CATALOG_ROOT` is the explicit runtime location for an embedded
schema catalog. It names one absolute, non-symlink directory containing the complete
`v1/` and `v2/` catalog directories and their regular `index.json` files. When set, it
is authoritative: an absent, incomplete, symlinked, malformed, or internally
inconsistent catalog fails closed instead of falling back to another checkout or wheel.
Keep the variable unset for an ordinary source checkout or wheel installation; Literate
AI then resolves the complete repository catalog beside an editable import before the
wheel data directory. Embedding products should copy the versioned catalog as one exact
snapshot and set this variable before invoking the API or `litai` CLI. The path is
operational configuration and does not become Component authority.

## Contributor commands

```console
make help
make validate
make release-check
```

See [Installation](installation.md) for Python and contributor-tool requirements.

### Native dependency wheel sources

`litai worker wheelhouse export --wheel-directory /absolute/native-wheels` resolves
an offline closure from reviewed wheels built for the selected worker. The source
must be a non-redirected directory containing only wheel files. Export snapshots
and validates their content, refuses direct-URL dependencies and uses pip with
`--no-index`; it does not compile sources or weaken bootstrap verification.
Use explicit `--platform`, `--python-version`, `--implementation` and `--abi`
for a foreign target, then transfer the resulting manifest and exact wheels for
normal identity-bound worker bootstrap. Building those native wheels is a separate
reviewed build action; a controller's Linux/macOS binary cannot satisfy a FreeBSD
wheel requirement. FreeBSD receiver compatibility requires its exact native
platform tag, such as `freebsd_16_0_current_amd64`. Foreign FreeBSD dependencies
that condition on kernel release/version require native target observations;
export refuses to infer those values from the wheel tag or the controller.

### Worker file-transfer routing

A worker's `transport` selects its private SSH-compatible program for commands
and for SCP source/evidence transfers. SCP remains the transfer executable; for
a nondefault program, the framework passes it with `scp -S`. This also applies to
release checkout synchronization and alignment file copies. The program must
accept OpenSSH flags and support the endpoint's SCP/SFTP session. Routing data,
SSH configuration and credentials stay private. The default `ssh` selection keeps
normal OpenSSH arguments and verification behavior.

### Private worker registration and connectivity

Video walkthrough:
[Use machines you already have](../courses/02-use-your-existing-machines/02-use-your-existing-machines.mp4)
([captions](../courses/02-use-your-existing-machines/02-use-your-existing-machines.vtt)).

Static workers are a complete supported mode: register machines the user or an
administrator has already provisioned. An empty catalog is also valid. These
operations do not require provisioning rights.

Worker registration accepts `--os freebsd` for a physical FreeBSD machine or a
FreeBSD guest reached over SSH. Its hardware probe uses `freebsd-version -u`,
`uname` and named CPU/memory sysctls; `amd64` is reported as `x86_64`.
The program rejects a non-FreeBSD kernel before collecting hardware. GPU probing
on FreeBSD is currently unqualified and reports `not-applicable` with a diagnostic;
it does not establish GPU availability. Registration and hardware inventory alone
are not native build/test or release qualification. FreeBSD toolchain realization
and lifecycle qualification are tracked in framework issue #67.


Optional dynamic provisioning uses an organization-owned local command. It is disabled
by default and must be explicitly enabled in the user's `worker-provisioner.json`
(`litai config paths` shows its location). Static CRUD, SSH tests, and normal dispatch
never implicitly allocate a machine. The framework contains no cloud or
organization-specific provisioning implementation.

Configure the command with a private JSON file:

```json
{
  "schema": "urn:literate-ai:schema:v1:worker-provisioner",
  "command": ["my-worker-adapter"],
  "enabled": false,
  "environment": [
    {
      "schema": "urn:literate-ai:schema:v1:execution-worker-environment",
      "name": "PROVIDER_TOKEN",
      "source_variable": "MY_PROVIDER_TOKEN",
      "required": true
    }
  ],
  "help_argument": "--help",
  "timeout_seconds": 300
}
```

```sh
litai worker provisioner configure --file /absolute/private/provisioner.json
litai worker provisioner show
litai worker provisioner enable
litai worker provisioner command-help
litai worker provision new-linux --request-id allocation-001 --parameter size=small
litai worker test --worker-id new-linux
litai worker provisioner disable
```

`configure` always disables provisioning, even if its input says `enabled: true`;
`enable` is a separate explicit action. `remove` removes only this local configuration.
Commands are argument arrays executed without a shell. Put credential values in
user-supplied environment variables, never command arguments or parameters. The
child receives basic OS runtime variables and explicit credential bindings, not the
controller's entire environment. Required missing credentials prevent invocation.
`help_argument` accepts `--help` or `help`. `command-help` invokes it with a bounded
deadline and redacts bound values from output. Provisioning also checks that help
succeeds before submitting a request. The organization command must make help
side-effect-free.

The organization may wrap any provisioning CLI. The adapter reads one JSON request
from stdin and writes exactly one JSON response to stdout. See
[the published protocol schema](../../schemas/v2/worker-provisioning.schema.json).
Requests contain `schema` (`urn:literate-ai:schema:v1:worker-provision-request`),
`request_id`, `worker_id`, `target_profile`, versioned `requirements`, and opaque
string `parameters`. `--requirements FILE` selects execution requirements and
`--target-profile PROFILE` defaults to `host`. Provider-specific resource options,
including disk size, belong in `--parameter KEY=VALUE`. Credential acquisition and
translation to provider commands remain the adapter's responsibility.

Responses contain `schema` (`urn:literate-ai:schema:v1:worker-provision-response`),
`request_identity`, `worker` (a complete versioned SSH worker descriptor), and an
opaque nonempty `lease_id` for provider recovery. `request_identity` is `sha256:`
plus the SHA-256 of canonical request JSON (UTF-8, sorted keys, no insignificant
whitespace). The worker ID, target profile and authored requirements must match
exactly. These declarations are not hardware observations: use `worker test` for
SSH connectivity and `worker probe` for independent hardware evidence afterward.
The adapter must implement idempotency using the full request identity and never
return credentials in its response or logs.

Input and each output stream are limited to 64 KiB; allocation deadlines are
1–3600 seconds. A private durable record is written before allocation, serialized
per worker ID. Repeating a successful request returns its saved result; a different
request for that worker, or an uncertain prior result, cannot allocate again.
`litai worker provisioner status WORKER_ID` inspects the record.
`litai worker provisioner recover WORKER_ID` registers a previously validated result
without invoking the provider and works even when provisioning is disabled.
Registration conflicts preserve the existing worker. Timeouts, invalid responses,
and interrupted operations remain uncertain; inspect the provider using the saved
request identity before taking manual recovery action. Removing a registration or
provisioner configuration does not delete allocation records or remote machines.
This hook is explicit on-demand provisioning. Automatic scheduling remains separate
work under `WORKER-001`.

For provider lookup and resource release, configure an optional separate
`management_command` argument array **before allocating**. It receives only the
versioned lease protocol; the framework never calls the allocation command for
lookup or cleanup. The original configuration identity binds the command and
credential bindings. Disabling allocation preserves explicit management access;
changing the provider configuration refuses management of old records until their
ownership is reconciled. Existing configurations without this field keep their
existing serialization and manual provider recovery behavior.

Managed registrations carry a `provisioning_identity` binding the original request,
provider configuration and lease ID. A static registration with identical connection
details lacks that binding and cannot be removed as though it were the allocation.
This is registration ownership, not independent proof of a provider instance.

```sh
litai worker provisioner observe new-linux
litai worker provisioner recover new-linux
litai worker provisioner release new-linux --acknowledge
litai worker provisioner release new-linux --expired-only --acknowledge
litai worker provisioner reconcile
litai worker provisioner reconcile --reap --acknowledge
```

`observe` asks the provider about the exact saved allocation request. A ready reply
must identify the same worker, requirements and lease, and include a UTC expiry.
The response can recover a lost allocation reply without allocating a second
worker; `recover` then explicitly registers it. An observed pending, absent or
expired worker loses only its still-matching registration. An unfinished lookup,
expired observation or release intent cannot authorize recovery. Observation is
read-only at the provider but updates the local journal and may remove an invalid
registration. `status` remains a local read without a provider call.

`release` requires acknowledgement and removes the exact owned registration before
asking the provider to release it. The request is durably saved first. A timeout,
crash or pending provider reply leaves `releasing`; repeat the command to use the
same idempotency key. A completed release retains a tombstone and never allocates
again under that worker ID. Lookup after a failed release preserves that release
intent. `--expired-only` requires an observed expiry in the past before the first
release attempt. A changed registration, unrelated static worker or changed
provider configuration is never deleted by this operation.

`reconcile` scans the managed-lease directory (or `--worker-id` selections) with
finite file, byte and wall-clock bounds (`--max-leases`, `--timeout-seconds`),
refusing symlinks, subdirectories and oversized records fail-closed and serializing
each lease under its per-lease lock. Without `--reap`, it observes leases, enforces
expiry by unregistering expired or orphaned owned registrations and reports
reap-eligible entries without releasing provider allocations. With
`--reap --acknowledge`, it invokes bounded idempotent provider release for expired,
orphaned uncertain, and pending-release leases while protecting active in-flight
leases with valid headroom, retaining draining or unverified-custody dispatches
fail-closed, and leaving static workers untouched.

Managed SSH dispatch observes the lease before each attempt and requires enough
remaining lifetime for the full job deadline plus the actual remote runner's
configured cleanup waits and deadline rounding (18 seconds on POSIX controllers,
48 seconds with the Windows fallback). It rechecks after publishing the attempt
and passes an absolute monotonic deadline into SSH, so execution cannot restart
its full budget after delayed publication. It binds the exact registration and records the attempt before
invoking SSH. One active or uncertain attempt is admitted per managed worker.
Static workers retain their existing dispatch path.

An active job makes ordinary release save its intent, withdraw registration and
return `dispatch_draining` without contacting the provider. The active attempt may
finish collecting its result and artifacts; repeat release afterward. A controller
crash or transport error retains an active or uncertain attempt, preventing silent
reuse. Inspect `worker provisioner status WORKER` to obtain its attempt ID. To
terminate that exact attempt and its lease, use:

```sh
litai worker provisioner release WORKER --cancel-attempt ATTEMPT --acknowledge
```

A different or completed attempt refuses cancellation. An accepted cancellation
survives a lost release reply; later retries keep the same release request.
Results arriving after cancellation cannot satisfy dispatch. This command cancels
the allocation; it does not claim to recover artifacts lost with that worker.

The lease request schema is `urn:literate-ai:schema:v1:worker-lease-request`:
`operation` (`observe` or `release`), fresh observation `nonce`,
`provision_request_identity`, original `request_id`, `worker_id` and known
`lease_id` (otherwise null). Release retries preserve their original nonce and
complete request. Replies use `urn:literate-ai:schema:v1:worker-lease-response`
with the exact management `request_identity`, `status`, `provision_response` and
`expires_at`. A `ready` observation carries a validated original provision response
and an ISO UTC timestamp ending in `Z`. Other states carry null response and
expiry. `pending` and `absent` observations grant no registration or reallocation
authority. A release reply must be `pending` or `released`; `released` means the
provider has terminated the recorded lease or cancelled its pending allocation
intent. The provider must enforce request idempotency and must not create a new
resource while handling either operation. Process and stream limits are the same
as allocation. Provider responses do not establish native hardware qualification.

Background reaping, provider-enforced expiration and a live-provider pilot remain
open. Local expiry uses UTC and a monotonic elapsed-time floor within the attempt,
so a backward clock step cannot extend that attempt's admission. Provider and
controller clocks must still agree on UTC. The cleanup allowance covers configured
waits; it does not bound native system calls, blocking stream closure, scheduling
delay or remote descendant death. Failures retain uncertain attempts. Local
fixtures prove protocol behavior,
not remote hardware execution, provider TTL enforcement or live cleanup.

For retained secondary-identity execution, the development contract also accepts
an optional `inspection_command` argument array. Omit it to preserve existing
configuration serialization. This is a **separate read-only command**: the
framework never sends an inspection request to `command`. Its implementation
must inspect the actual allocated instance and its remaining lifetime; returning
cached state or echoing configured `disposable` claims is insufficient.

The inspection owner requires owner-only configuration and its containing
directory on POSIX. It sends one bounded JSON request on stdin with schema
`urn:literate-ai:schema:v1:retained-allocation-inspection-request`, a fresh `nonce`,
`worker_identity`, `plan_identity`, `policy_identity` and
`minimum_remaining_seconds`. The response schema is
`urn:literate-ai:schema:v1:retained-allocation-inspection-response`, with exactly
`request_identity` (the canonical request hash), `allocation_identity` (the
provider's content identity for this actual instance), `workspace_prefix`
(canonical absolute allocated directory), `remaining_seconds` (positive integer)
and `disposable: true`. Streams are bounded to 64 KiB and inspection to at most
30 seconds. Remaining lifetime must cover the requested duration plus inspection
elapsed time. Instance, prefix, configuration or plan drift permanently revokes
the owner. Observations grant no lifecycle acceptance.

The source-level view owner and local orchestration bridge now enforce the policy
through cleanup-bound admission. Eleven FreeBSD source checks pass without skips,
including a complete fixture lifecycle with a protocol-peer inspector. A separate
allocation-owner probe checks the actual supervised QEMU guest through fresh
process and QMP observations. Installed distribution qualification, a reusable
real provisioning inspector and the complete original-source lifecycle remain
open under `RETAINED-USER-001`. Configuring an inspector alone grants no execution
or compiler SDK admission. See [secondary-account retained tests](retained-secondary-access.md).

`litai worker list` and `show WORKER_ID` inspect the private catalog selected by
`--worker-config`, `LITAI_WORKER_CONFIG`, or `litai config paths`.
`add WORKER_ID --endpoint user@host --os linux --workspace '~/litai'` registers an
SSH worker; `--kind local` registers the controller. `--file` accepts a complete
versioned worker descriptor for advanced command-worker or hardware requirements.
An opt-in `urn:literate-ai:schema:v2:execution-worker` with `kind: "remote"`
uses private reachability commands for jump hosts, schedulers or organization
connectors. It requires platform requirements, workspace, an exact LitAI lifecycle
launcher, slots and all three routes. It has no SSH endpoint or SSH transport field.
Existing v1 local, SSH and structured-command descriptors retain their wire formats
and identities; registering a remote route does not migrate them.

The `reachability` field in a complete v2 descriptor has this shape; the adapter
and target below are synthetic and must be replaced in private configuration:

```json
{
  "schema": "urn:literate-ai:schema:v2:worker-reachability",
  "execute": ["/usr/local/bin/worker-route", "exec", "build-node", "{remote_command}"],
  "upload": ["/usr/local/bin/worker-route", "upload", "build-node", "{local_file}", "{remote_file}"],
  "download": ["/usr/local/bin/worker-route", "download", "build-node", "{remote_file}", "{local_file}"]
}
```

Each route is a literal argument vector with 1–128 arguments of at most 4096
characters each. Placeholders occupy whole arguments exactly once in their
specified operation; partial or unknown placeholders, executable substitution and
NUL/newline arguments refuse. The controller performs no shell or environment
expansion. Declare the remote shell in the adapter when needed. All routes must
resolve before remote readiness; execute-only access does not establish transfer
capability. A private adapter must preserve arbitrary file bytes and the selected
connector scope across execution and both transfers, without guessing a direct
network fallback. Keep routing IDs, credentials and actual commands outside Git.

The shared process owner bounds operation time, descendants, stdout and diagnostic
tails. Upload guards retain and rehash the staged regular file. Downloads use private
staging, a finite size allowance, fresh hashes and collision-safe publication;
receiver evidence is independently imported and checked afterward. The POSIX
controller also imposes a hard per-file limit with a 64 MiB floor; this is not an
aggregate disk sandbox. Command-based downloads currently require a POSIX controller.
Native Windows connector qualification remains open. Failed or uncertain mutations
are not automatically replayed by the new route.

Run `worker align --all`, `worker test --all`, and native storage/capability probes
against the selected private catalog before lifecycle work. Choose explicit scopes
for connector discovery; a miss or destroyed target in one scope does not establish
absence in another. Discovery never starts or provisions instances. A passing nonce
or alignment check alone does not establish an installed receiver or lifecycle proof.

`update WORKER_ID` changes only supplied fields, while `remove WORKER_ID` removes
only the local registration. These commands never allocate, stop, or destroy a VM.
Mutations validate before publication, sort entries, serialize competing CLI writes,
and atomically replace a private catalog. An empty catalog is valid. Duplicate adds,
unknown updates/removals, invalid declarations and unsafe paths fail without replacement.
`--if-identity sha256:...` rejects a stale reviewed catalog. Windows workspace
paths use the supported home-relative representation, such as `~/litai`.

`litai worker test --all` or repeated `--worker-id ID` runs a bounded,
noninteractive nonce handshake through each selected remote route without requiring
Python, GPU tooling, or LitAI
on the worker. Results identify each worker, SSH status, diagnostic and remediation.
DNS, connection refusal, timeout, unknown/changed host keys and authentication failures
remain distinct. One failure never suppresses peer results. A nonzero exit status means
at least one worker failed or was unsupported. Tests do not alter host-key policy,
install credentials, mutate workspaces, or publish hardware observations.

### Shadow qualification (`litai shadow`)

`litai shadow` continuously qualifies an existing upstream Git repository through a
separate Literate AI shadow repository without converting or mutating the upstream
checkout (see [ADR 0063](../decisions/0063-continuous-upstream-shadow-qualification.md)).

- **Custody and synchronization:** `litai shadow plan` and `create` bind a local
  upstream checkout, its forge identity, and explicit branch refs into a versioned
  shadow registry (`.literate-shadow/registry.json`), bounded source bundle, and
  restart-safe sync journal. `litai shadow sync plan` / `apply` advance tracked
  branches (with optional `--add-branch`, `--remote`, and `--resume`).
- **PR lanes and staging:** `litai shadow pr-plan`, `pr-capture`, `pr-status`,
  `pr-operations`, `pr-source-plan`, `pr-source-stage`, and `pr-source-status`
  custody exact GitHub pull-request base and head commits in isolated bare lanes
  and verify staged source inventories without executing untrusted upstream code.
- **Mapped lifecycle qualification:** `litai shadow qualify plan` / `apply` map
  declared upstream operations (`build`, `test`, `execute`, `accept`, `package`,
  `retained-harness`) into isolated credential-stripped attempts, enforce
  containment policy (`--require-isolation process-limited|os-sandboxed`), report
  unsupported stages or unbound requirements as explicit gaps (never claiming
  `admitted_green` on partial runs), refuse incomplete green results (empty test
  inventories, unexplained skips, missing outputs, or failed acceptance oracles),
  and classify failures deterministically (`code_defect`, `test_defect`,
  `environment_failure`, `timeout`, `nondeterminism`, `projection_defect`,
  `incomplete_green`, `unsupported_operation`) with optional `--base-branch`
  head-vs-base regression attribution.
- **Targeted shadow repair and upstream-layout export:** `litai shadow repair plan`
  / `apply` test targeted fixes for repair-eligible findings in isolated shadow
  lanes while refusing test-weakening edits and stale base digests. `litai shadow
  repair export-plan` / `export` inverse-map the repair back to upstream layout,
  three-way rebase onto the live upstream target branch in a fresh isolated Git
  checkout (reporting conflict files on drift), and rerun actual upstream gates
  without modifying the operator's upstream working tree.
- **Outcome reconciliation and unified status:** `litai shadow reconcile accept`
  verifies exact or squashed/adapted upstream merges via synchronized content and
  fresh execution to prevent duplicate repair. `litai shadow reconcile reject`
  retains rejection rationale, links, and optional local divergence, and when
  `--upstream-claims-green` is given contests incomplete or invalid upstream
  green-test claims instead of dismissing findings. `litai shadow status` exposes
  the unified read-only summary across all verified lifecycle buckets without
  restoring live admission from JSON alone.

### Standard lifecycle parallelism

For `build`, `test`, `rebuild`, and `profile`, omitting `--jobs` selects the live
admitted action-worker slot count (at most 256). An explicit `--jobs N` caps that
capacity. Without an admitted action-worker pool, omission uses one local operation;
an explicit local limit remains supported. Per-worker index reservations prevent
waiting indexes from occupying shared lifecycle threads. Complete-node transports
retain their existing integer dispatch default; this does not claim that every
lifecycle phase already executes remotely.

### Retained Cargo test selection

Retained test evidence records Cargo's `ignored` count as `excluded`, separately
from the selected `total`, `passed`, and `failed` counters. Rust excludes
`#[ignore]` cases from the default run; explicitly selecting them executes them
and produces ordinary pass/fail outcomes. An ignored-only suite still has zero
selected tests and cannot qualify. Failed selected tests and runtime-skipped or
known-failure outcomes remain blocking; excluded cases are never claimed as
passed. See [Rust test selection](https://doc.rust-lang.org/book/ch11-02-running-tests.html#ignoring-tests-unless-specifically-requested).


## Retained-project manifest authoring

`litai project retained-inputs` inventories the source roots and writes a new
authoring checkpoint containing a candidate `retained-project-manifest@1`. For
a refresh, supply the checkpoint and the checkpoint identity recorded during
review. After reviewing the new candidate, extract its `manifest` object for
use with retained planning. Planning, verification, and snapshot custody
perform their independent full live checks on that manifest.

Unchanged bytes can be reused on Linux from SHA-256 fs-verity files backed by
ext4, F2FS or Btrfs with fs-verity enabled. Enable fs-verity on stable files
before the baseline using the filesystem's tooling, for example
`fsverity enable FILE`. A sealed file is immutable. To update it, replace the
file, then optionally seal the replacement. Mutable files and files without
a supported measurement are streamed in full. Both paths inventory the
selected roots and recompute modes, roles, and link topology. Keep documentation
roots in the selection, including when the only edit is to a document.

For a source tree at `./tree` with `src` and `docs` directories:

```bash
selection=(--root src source --root docs documentation
  --max-entries 10000 --max-file-bytes 1048576 --max-total-bytes 1073741824)
litai --json project retained-inputs ./tree "${selection[@]}" --output ./first.json
# Review .manifest in first.json and record result.checkpoint_identity.
# Edit tree/docs/guide.md and set reviewed_identity to the recorded sha256 URI.
litai --json project retained-inputs ./tree "${selection[@]}" --output ./next.json \
  --prior ./first.json --expected-prior-identity "$reviewed_identity"
jq '.manifest' ./next.json
```

The response reports `reused_files` and `stream_observations`. One stream
observation of an ordinary file includes a second byte pass to check stability.
Each checkpoint goes to a new path on a filesystem supporting hard links.
A failed refresh or an already occupied output path leaves prior checkpoints
available.
