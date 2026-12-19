# ADR 0090: Tracked External Skill Mixins and Moving Catalog References

- Status: Accepted
- Date: 2026-12-18
- Accepted: 2026-12-18 (explicit directing-user acceptance by Jordan Hubbard; approved for 1.5.3 on `release/1.5.x`)
- Decision owners: directing user (Jordan Hubbard) and literate-ai maintainers
- Release target: 1.5.3
- Roadmap: `SKILL-MIXIN-001` in [active work](../roadmap/active-work.md)
- Governance: [ADR 0006](0006-significant-feature-request-governance.md)

## Context

Organizations and tool vendors increasingly publish standalone agent-skill collections
as ordinary Git repositories (for example `google/skills` or an internal company skills
repository containing `SKILL.md` directories, supporting references, and helper
scripts). Those repositories are **not** Literate AI projects: they do not carry
`literate.project.json`, `.literate/repository-parent.json`, or Literate AI's
`specification-to-source` / `source-to-specification` catalog layout.

At the same time, Literate AI projects also need to pull selected skills (and other
catalog items) from sibling Literate AI repositories by URL without changing their
repository-parent hierarchy.

Today, both existing URL-based mechanisms fall short of this workflow:

1. **Repository inheritance (`litai init --from`, `litai reparent`) models a strict
   parent hierarchy, not horizontal mixins.** It requires every upstream repository to
   be a full Literate AI project with `literate.project.json` and
   `.literate/repository-parent.json`, inherits the entire catalog graph rather than
   selected skills, and fails closed when two incomparable parents define the same
   coordinate (`repository_catalog.conflicting_origin`).
2. **`litai catalog copy` performs a one-time snapshot copy, not a tracked moving
   reference.** It requires the source repository to contain `literate.project.json`,
   records only the resolved `git:<url>@<commit>` (dropping the requested `#REVISION`
   selector), does not seed `.literate/update-bases.json`, and is ignored by
   `litai update` whenever the source is outside `.literate/repository-lineage.json`.
   Re-running `litai catalog copy --overwrite` blindly wipes and replaces the directory
   rather than performing a three-way merge.
3. **Default native-adopted projects (`litai onboard adopt`, `--profile native`) are
   excluded from both.** They initialize `skill_roots: []` and root lineage, and reject
   `--from`, `litai reparent`, and `litai catalog copy`, even though native-adopted
   repositories are the primary place where teams want to mix in company agent skills.

What operators expect is a **mixin model**: attach one or more external skill
repositories by URL + moving ref (branch, tag, or `HEAD`, or an exact commit pin),
materialize the selected skills locally into the repository so offline tooling and
agents see exact tracked files, explicitly authorize any overrides of built-in skills,
and automatically refresh and three-way merge those references during `litai update`
without altering the repository-parent hierarchy.

## Decision

Introduce **tracked skill mixins and moving catalog references** as a first-class,
horizontal composition layer alongside—never replacing or mutating—repository
inheritance.

### 1. Mixins are horizontal, not a hierarchy change

- Tracked mixins never write to `.literate/repository-parent.json` or
  `.literate/repository-lineage.json`.
- A project may attach multiple independent mixin sources (both standalone non-Literate-AI
  skill repositories and Literate AI repositories) without forming a parent-child
  lineage chain.
- Materialized files remain regular, tracked files inside the project tree; Literate AI
  never fetches remote skills live during `validate`, `plan`, `rebuild`, or agent
  sessions.

### 2. Two tracked source kinds under one durable contract

Store per-project mixin declarations and locks in
`<framework_root>/.literate/skill-mixins.json` (i.e. `.literate/skill-mixins.json` in
root-layout projects and `litai/.literate/skill-mixins.json` in contained projects),
governed by a versioned `schemas/v2/` contract (`literate-ai/skill-mixins@1`, entry
schema `literate-ai/skill-mixin@1`):

| Source kind | Upstream requirement | Allowed target layer | Acquisition path |
| --- | --- | --- | --- |
| `standalone-skills` | Any Git repository URL (or local path) with one or more `SKILL.md` directories; **no** `literate.project.json` required. | **Agent skills only** (`<skill-root>/agent/...`). Never enters `specification-to-source/` or `source-to-specification/`. | `litai skills mixin add URL[#REVISION] ...` |
| `litai-catalog` | A valid Literate AI project (`literate.project.json` or `litai/literate.project.json`), preserving existing DAG cycle checks and `.literate/imports.json` provenance. | Existing `catalog copy` catalog kinds (`skill`, `flavor`, `component`, `mcp`, `workflow`, `routing`). | `litai catalog copy SOURCE ITEM... --track` |

Each `literate-ai/skill-mixin@1` record stores:

- `mixin_id`: stable project-local identifier (unique per project, portable slug).
- `source_kind`: `"standalone-skills"` or `"litai-catalog"`.
- `repository_url`: sanitized locator (`https://`, `http://`, `ssh://`, `git://`, or
  `file://`; credentials, query strings, and URL fragments rejected before persistence).
- `requested_revision`: moving ref selector (`HEAD`, branch, tag) or exact commit SHA.
- `resolved_revision`: exact 40- or 64-character Git commit SHA from the last fetch.
- `source_path`: optional repo-relative subdirectory scanned for `SKILL.md` sentinels in
  `standalone-skills` mode (default: `skills` if present at that revision, otherwise
  repository root `.`).
- `items`: explicit selection (`skill` paths/names for `standalone-skills`, where empty
  means all discovered skills beneath `source_path`; required `kind:name` specs for
  `litai-catalog`).
- `overrides`: sorted list of explicit override authorizations
  (`{"target": "<existing-skill-name-or-coordinate>", "source": "<mixin-skill-name-or-path>"}`),
  empty by default.
- `files`: sorted `{path, identity}` content-addressed file closure of materialized
  files relative to the project root.
- `updated_at`: ISO-8601 timestamp when that exact source revision and file closure were
  established.

### 3. Safe non-executing Git acquisition and validation

- Reuse `GitRepositorySnapshotProvider`'s non-executing bare-Git plumbing
  (`OBJ_DIR/repository-lineage` cache, `ls-tree`, `cat-file --batch`, shared
  `--repository-fetch-*-seconds` deadline policy). Never check out a working tree, run
  Git hooks, follow symlinks, admit Gitlinks/submodules as skill files, or execute
  upstream scripts during `add` or `update`.
- Every discovered standalone `SKILL.md` must pass bounded UTF-8 decoding, regular-file
  custody, path-portability/Windows-safety checks, and standard Agent Skill frontmatter
  validation (`name` and `description`). Supporting files beneath a skill directory
  (such as `references/` or `scripts/`) are copied as passive tracked files owned by
  that `SKILL.md` sentinel; nested `SKILL.md` directories remain separate catalog items.
- Standalone non-Literate-AI repos are strictly confined to the **agent skill** layer.
  `specification-to-source` recipes retain strict Literate AI typed manifests and exact
  SHA-256 content pins; standalone mixins cannot alter Flavors, Components, workflows,
  routing, or authorization gates.

### 4. Fail-closed collision and explicit override policy

- **Default placement (no override):** Non-overriding standalone mixin skills
  materialize under `<primary-skill-root>/agent/mixins/<mixin_id>/<skill-relpath>/` so
  namespaced vendor collections stay visibly separated from framework-owned skills under
  `<primary-skill-root>/agent/`.
- **Fail closed on collision:** Before any file is written on `add` or `update`,
  validate the prospective `AgentSkillCatalog` across all declared `skill_roots` and all
  configured mixins. Any duplicate skill `name` or destination path collision against a
  built-in `litai` skill, an inherited parent skill, a local skill, or another mixin
  **fails closed** (`skill_mixin.collision`) unless explicitly authorized in that mixin's
  `overrides` list.
- **Explicit override (`--override TARGET[=SOURCE]`):**
  - When authorized, the mixin's skill materializes directly at the target skill's
    coordinate (replacing it in place so `AgentSkillCatalog` sees exactly one
    unambiguous manifest for that skill `name`).
  - Two mixins cannot authorize an override of the same target skill
    (`skill_mixin.override_conflict`).
  - While a mixin owns an explicitly overridden path, `litai update` suppresses parent
    lineage and framework-template writes to that path so upstream framework/parent
    updates do not overwrite or conflict against the mixin's ownership, and records the
    parent/framework candidate as `shadowed` in authority-graph views.
  - Removing the mixin (`litai skills mixin remove`) deletes only unmodified mixin-owned
    files and reports any formerly overridden built-in/inherited paths so a subsequent
    `litai update --apply` cleanly restores them if desired.

### 5. CLI surface (plan/apply parity with `reparent` and `update`)

1. **`litai skills mixin add URL[#REVISION]`**
   - Flags: `--id ID`, `--path SUBDIR`, `--select ITEM` (repeatable),
     `--override TARGET[=SOURCE]` (repeatable), `--project PATH`, `--apply`, and the
     shared `--repository-fetch-*-seconds` deadline flags.
   - Read-only plan by default: resolves `URL#REVISION`, reports discovered skills,
     materialization paths, collisions/overrides, and file identities without mutating
     the repository.
   - With `--apply`: writes materialized files, records `skill-mixins.json`, seeds
     `.literate/update-bases.json` (in a dedicated `"mixin"` scope), validates the
     complete project via `validate_project`, and rolls back atomically on failure.
2. **`litai skills mixin list [--project PATH]`**
   - Reports configured mixins, source kind, `URL#REVISION`, pinned commit SHA, file
     counts, and explicit override targets.
3. **`litai skills mixin remove ID [--project PATH] [--apply] [--keep-local]`**
   - Read-only plan by default. With `--apply`, removes the mixin reference and deletes
     only files whose bytes still match the recorded mixin provenance; locally edited
     files are preserved as local authority (and `--keep-local` retains all files as
     local authority while dropping the moving reference).
4. **`litai catalog copy SOURCE ITEM [ITEM ...] [--project PATH] [--overwrite] [--track] [--id ID] [--override TARGET[=SOURCE]]`**
   - Without `--track`: preserves existing one-time snapshot copy behavior unchanged.
   - With `--track`: performs the existing validated copy + `.literate/imports.json`
     write **and** registers a `source_kind: "litai-catalog"` moving reference in
     `skill-mixins.json` (retaining the requested `#REVISION` selector) plus upstream
     base bytes in `.literate/update-bases.json`.

### 6. Integration into `litai update` and native-adopted projects

- **`litai update [PATH]`** gains a third update section (`skill_mixins`) alongside
  `repository_lineage` and `framework`, using the same three-way engine
  (`unchanged`, `already-current`, `upstream-only`, `local-only`, `mergeable`,
  `conflict`, `upstream-added`) and `UpdateBases` checkpoint:
  - Clean non-overlapping UTF-8 local edits to a materialized mixin skill classify as
    `mergeable` and merge automatically via `git merge-file --diff3` on `--apply`,
    advancing the `"mixin"` base to the new upstream bytes while preserving the local
    overlay.
  - Overlapping edits classify as `conflict` and participate in `--review-conflicts`,
    `--resolutions FILE`, and `--take-upstream PATH`.
  - Newly added skills in a whole-directory (`items: []`) tracked standalone mixin
    classify as `upstream-added` and adopt when `--adopt-added` is passed.
  - Retired upstream mixin files are removed only if local bytes still equal the
    recorded mixin base; locally modified retired skills are preserved as local
    authority (and `--keep-local PATH` retains an unmodified retired path explicitly).
  - If validation fails after staging, files, `skill-mixins.json`, `imports.json`,
    lineage, and `update-bases.json` roll back together as one unit.
- **Native-adopted projects (`litai onboard adopt`, `--profile native`):**
  - `litai skills mixin add/list/remove` and `litai update` for tracked mixins are
    supported on default `--profile native` projects.
  - Adding the first mixin to a native-adopted project whose `skill_roots` is empty
    declares `"litai/skills"` in `litai/literate.project.json` as an agent-skill root
    (without enabling forward generation, changing `RepositoryParentSelection.root()`,
    or weakening native source/build/CI authority).
  - `litai catalog copy` remains scoped to Literate AI catalog composition (canonical /
    `--profile convert` projects), while standalone skill mixins work across native,
    canonical, and converted projects alike.
- **Authority graph (`litai graph`):**
  - Renders each tracked mixin as a distinct non-parent provenance node (`mixin:<id>`)
    with `mixin-provides` edges and `shadowed-by` edges for explicit overrides, never
    as a `repository-parent` edge.

### 7. Governance and cutover boundary (ADR 0006)

This ADR was explicitly **`Accepted`** on `2026-12-18` by directing user Jordan
Hubbard for `1.6.0` under
[ADR 0006](0006-significant-feature-request-governance.md), authorizing subsequent
`schemas/v2/`, CLI, and `litai update` implementation under `SKILL-MIXIN-001`.

## Consequences

- **Positive:** Teams can adopt standalone company or vendor skill repositories (e.g.
  `google/skills`, internal org skill repos) as moving per-project mixins without
  converting those repos into Literate AI projects or altering repository inheritance.
- **Positive:** `litai catalog copy --track` closes the UX gap where copied sibling
  catalog items previously froze at copy time instead of refreshing during
  `litai update`.
- **Positive:** Default native-adopted repositories gain first-class governed skill
  mixins with offline availability, content-addressed provenance, and three-way merge
  updates, while preserving the strict boundary between interactive agent skills and
  content-pinned `specification-to-source` generation recipes.
- **Trade-off / risk:** Adding `"mixin"` scope to `.literate/update-bases.json`
  requires backward-compatible reading of existing `update-bases@1` files that lack a
  `"mixin"` key, plus careful precedence coordination in `litai update` so overridden
  paths are owned by exactly one upstream source (mixin vs. parent/framework).
- **Trade-off / risk:** Tracking a moving branch (`#main` / `#HEAD`) introduces
  upstream churn when `litai update` runs; keeping `litai update` read-only by default,
  requiring explicit `--override` for collisions and `--adopt-added` for new skills, and
  preserving exact `resolved_revision` commit locks keeps updates auditable and
  deterministic.
- **Verification obligations after acceptance:**
  1. Positive & negative standalone-mixin tests: adding a non-Literate-AI Git repo with
     multiple `SKILL.md` directories (plus `references/`/`scripts/`), rejecting repos
     with symlinks, unsafe paths, credentialed URLs, or missing frontmatter, and
     rejecting attempts to place standalone files under `specification-to-source/`.
  2. Fail-closed collision & explicit override tests: duplicate skill name fails closed
     without `--override`; explicit `--override` replaces the target cleanly, suppresses
     framework/parent overwrite during `litai update`, rejects conflicting dual-mixin
     overrides, and restores cleanly after `remove` + `litai update --apply`.
  3. Three-way moving-ref `litai update` tests: advancing the upstream mixin branch
     produces `upstream-only`, clean `mergeable` (preserving local edits across
     consecutive updates), overlapping `conflict` (`--resolutions` / `--take-upstream`),
     `upstream-added` (`--adopt-added`), and safe retirement (`--keep-local`), with
     atomic rollback on validation failure.
  4. `litai catalog copy --track` tests: verifying snapshot-only parity without
     `--track` and automatic `litai update` refresh with `--track`.
  5. Native-adopted (`litai onboard adopt`) end-to-end tests: adding, updating,
     overriding, and removing standalone mixins in a contained `--profile native` repo
     while keeping `litai project validate` green and native source untouched.
  6. Schema catalog (`schemas/v2/`), `litai graph` projection, and non-editable
     installed-wheel smoke tests.
