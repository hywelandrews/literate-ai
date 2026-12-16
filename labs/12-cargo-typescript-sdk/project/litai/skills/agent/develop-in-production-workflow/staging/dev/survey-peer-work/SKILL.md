---
name: survey-peer-work
description: At the start of a dev cycle, list green open PRs/MRs you may want to start from; at the end, list leftover worktrees and branches to collect into the current PR. Use before beginning work on a branch and before opening or merging a land PR.
metadata:
  author: Literate AI maintainers <literate-ai-maintainers@users.noreply.github.com>
---

# Survey other developers' work

Inherits `../SKILL.md` (dev). Run `litai project guidance --operation develop`
at cycle start and `--operation gc` before cleanup. Execute its named argv and
report failures/skips; do not invent Git cleanup or merge without the operator.

## Start of cycle

Resolve the owning repository's placement with
`litai project worktree location <checkout>` or allocate directly with
`litai project worktree create <checkout> --purpose NAME --ref REF` before
creating a worktree. Create linked worktrees only below the returned ignored
`.worktrees/` root using a short portable name. Do not create sibling worktrees
or place them in external temporary directories. Parent contribution checkouts
still follow `record-user-directed-work` and belong under `parents/<id>/`.

Prefer semantically relevant existing issues and green reviews over duplicate
work. Inspect open tracker items as well as reviews, unmerged local and remote
branches, and attached worktrees. Ask before switching branches; never interpret
unknown CI as green.

### GitHub issue work ownership (ADR 0064)

On GitHub repositories, the issue's native `assignees` field is the sole shared
work-ownership authority; identity comes exclusively from the authenticated GitHub
account (`--actor`, branches, worktrees, and chat claims are never substitutes).
`litai project peer-work survey --when start` surfaces open issues assigned to
the current authenticated account as `recommended_issues` to start or resume and
keeps issues assigned only to others in `occupied_issues` out of selectable work.

Before beginning implementation on a GitHub issue, run
`litai project peer-work issue-work --action start --issue ISSUE [--authorize-external-write]`:
an already-assigned sole owner or verified collaborator resumes without rewriting
the assignee field, while an unassigned open issue requires explicit
`--authorize-external-write` and a fresh readback confirming sole assignment.
Stop immediately on unavailable GitHub state, closed issues, occupied issues, or
conflicting readbacks. Multiple assignees permit work only after the current
owner invites a named collaborator (`--action invite --collaborator LOGIN --authorize-external-write`)
and that collaborator accepts (`--action accept --authorize-external-write`) in
attributed GitHub comments. Use `--action handoff --to LOGIN --authorize-external-write`
or `--action relinquish --authorize-external-write` for explicit transfers or
releases; pausing or ending a session preserves ownership, and closed issues keep
their historical assignee unless explicitly handed off or relinquished. Before
publishing a branch or PR, reverify ownership with
`litai project peer-work issue-work --action verify --issue ISSUE`. Non-GitHub
forges report this ownership mode as unsupported without local simulation.

During a release cycle, this survey feeds `litai release contributions sweep`.
Every open issue or review receives a current-cycle `include` or `defer`
disposition whose machine-readable comment and milestone agree. An included,
open item blocks the release; a deferred item names a later milestone and a
reason. Repeat after merges and immediately before publication because humans
and agents can contribute while the cycle is in progress.

## End of cycle

Collect relevant leftover commits only with operator acknowledgment. Resolve
conflicts deliberately; retained work and unsupported forges remain named skips.
Do not treat a branch as merged merely because a similarly named change landed;
prove ancestry or patch equivalence, or bind it to a reviewed tracker disposition.
Dirty, prunable, or otherwise abandoned worktrees remain explicit blockers until
their owner resolves them or records a supported disposition.

Before removing an operator-authorized redundant checkout, run the audited
migration workflow (`litai project worktree discover`, `migrate`, `dispose`,
`authorize`, `retire`, and `report`) using a journal outside captured source and
Git metadata. Verify tracked, staged, untracked, ignored, lock, activity,
submodule, and commit ancestry/patch-equivalence state; preserve or land every
useful item before non-force Git-aware removal. A separate clone also needs its
refs, stashes, and local Git history checked through its own reviewed clone
disposition; linked-worktree migration reports it without deleting it.

A local pass is not a substitute for this survey.
