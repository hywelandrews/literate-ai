# ADR 0092: `@ref` Traceability from Source to Specification Sections

- Status: Proposed
- Date: 2026-12-27
- Decision owners: literate-ai maintainers
- Roadmap: n/a until accepted (ADR 0006)
- Tracking issue: [#776](https://github.com/jordanhubbard/literate-ai/issues/776)
- Source of the convention: [LLP 0000](https://github.com/ccheever/llp/blob/651badc0f53dd15514d5f12076fee10f2696b9d6/llp/0000-linked-literate-programming.explainer.md)
  §2–§6 and `ref-check`, by Charlie Cheever (MIT License)

The key words MUST, MUST NOT, SHOULD and MAY are normative.

## 1. Decision (proposed)

Adopt LLP's `@ref` comment as the way source code points at a specification
section. A reference names a heading rather than a line:

```python
# @ref components/money-calculation/component.md#requirement-exact-integer-discount-calculation [implements] — Half-up in integers
def calculate_discount(subtotal_cents: int, discount_basis_points: int) -> int:
    ...
```

Literate AI adopts the grammar, not the LLP document system: no `llp/`
directory, numbering, statuses or overlays are required.

`@ref` supersedes `litai:spec`. No `litai:ref` marker is introduced, and the
default policy is `check`.

## 2. Context

Literate AI already places `litai:spec PATH:LINE [kind]` anchors, but:

- A line number goes stale when text is inserted above the requirement.
- Anchors are requested only under `--debug`.
- A missing map never fails the lifecycle, and nothing in `spec_map.py`
  checks that `PATH:LINE` exists.
- The scanned suffixes omit Swift, Elixir and Zig.

`@ref path#anchor` survives reordering, can be validated deterministically, and
is readable by people and tools that know nothing about `litai`.

### 2.1 Expected benefit and cost

The benefit is durable links: inserting or moving specification text does not
require editing references. This ADR does not claim smaller specification diffs
or lower token cost.

A replay of specification edits that landed on the mainline compared both anchor
styles, assuming one reference per heading (method in
[Appendix A](#appendix-a-anchor-replay)):

| Outcome across 16 observations | `PATH:LINE` | `path#anchor` |
| --- | --- | --- |
| Still correct with no source change | 7 (44%) | 16 (100%) |
| Needs a source change | 9 | 0 |

Including side-branch commits instead gives 19 observations: 6 (32%) line and 17
(89%) heading anchors still correct. The sample is small: 16 observations from two
merges, 12 of them from one pull request. It supports the direction, not a rate.
No renamed or removed heading reached the mainline, so history does not exercise
that case.

- **Specifications** do not change. `@ref` lives in source.
- **Source diffs** grow by one line per reference.
- **Fewer edits and less review** apply to retained and hand-written code.
  Generated code is regenerated after a specification change either way.
- **Tokens** go up: roughly 40 output tokens per reference (estimate). Two
  references for each of the 97 requirements is about 8,000 tokens per full
  generation of the portfolio. Retries caused by broken refs are unmeasured.
  Agents might save input tokens by reading only referenced sections, but this
  ADR does not implement or measure that.

## 3. Reference syntax

```text
@ref <target>[#anchor] [relation] — optional gloss
```

This is LLP's grammar. The profile below narrows it.

### 3.1 Targets

| LLP target form | Example | In Literate AI |
| --- | --- | --- |
| Repo path + anchor | `docs/x.md#token-validation` | The normal form. MAY satisfy coverage |
| Repo path | `docs/diagram.svg` | Allowed; informational only |
| LLP number | `LLP 0012#batching` | Allowed where the project has `llp/`; informational only |
| URL | `https://…#section-4.1` | Shape-checked, never fetched; informational only |
| Shorthand | `SPEC#header` | Not interpreted; does not count |

- Paths MUST be relative to the project root, use `/`, contain no spaces and
  stay inside the root. This replaces the Component-relative wording of the
  current debug instructions.
- A reference satisfies coverage only if its target is in the Component's
  locked specification set, including its pinned interfaces.

### 3.2 Anchors

- Anchors are GitHub-style heading slugs, computed by the existing
  `documentation.markdown_anchors`. YAML front matter MUST be removed first,
  so a YAML comment cannot become an anchor.
- A referenced heading MUST be unique within its document. `markdown_anchors`
  accepts suffixes such as `#scenario-rounding-1`; LLP's `ref-check` does not.
  Suffixes also move when a duplicate is inserted.
- LLP's numbered form (`#3.1`) SHOULD NOT be used.

### 3.3 Relations

| Relation | Meaning | Counts toward |
| --- | --- | --- |
| `implements` | Code realizes the section | implementation coverage |
| `tests` | Code tests the section's behavior | test coverage |
| `constrained-by` | Code is shaped by a constraint there | nothing |
| `explains` | Code is what the section explains | nothing |
| omitted | General association | nothing |

An unknown relation is an error. This is stricter than LLP, whose checker
discards any lowercase bracketed word.

### 3.4 Gloss

Optional, at most 80 characters, after `—`. It summarizes the target and MUST
NOT restate or override the requirement. The specification stays authoritative.

## 4. Placement and attachment

LLP's attachment rules apply:

1. Contiguous `@ref` lines attach to the next syntactic node.
2. Refs in a file or module doc comment attach to the file or module.
3. Otherwise they attach to the next non-comment line.

A blank line between a reference and its target breaks attachment and is
reported. LLP states this rule but its `ref-check` does not enforce it.

Literate AI recognizes a reference only in a comment on its own line. Matches
in string literals, trailing comments and Python docstrings are ignored. A
Python module-level reference uses a `#` comment before the first statement.

Doxygen also defines `@ref` (`@ref MyClass "text"`). Literate AI MUST ignore an
`@ref` whose target is not an `LLP` number, a URL, or a path containing `/` or
ending in `.md`. A mistyped target of that shape is therefore invisible to the
syntax check; coverage still catches the missing link.

## 5. What gets referenced

Following LLP, accuracy beats density. References SHOULD mark public
entrypoints, specified behavior, error paths, and code that looks safe to
"simplify" but is not. They SHOULD NOT be added to every function or field.

Under `require` (§6), for each `### Requirement:` heading in the Component's
specification set:

- at least one `[implements]` reference MUST resolve to the requirement or one
  of its scenarios;
- at least one `[tests]` reference SHOULD do so (reported as a warning).

## 6. Validation and policy

Each run uses one policy, selected with `--ref-policy`:

| Policy | Generator asked for refs | Broken ref | Missing coverage |
| --- | --- | --- | --- |
| `off` | No | Not checked | Not checked |
| `check` (default) | Yes | Fails the candidate | Reported |
| `require` | Yes | Fails the candidate | `implements` fails; `tests` warns |

The first release has no per-Component setting: the Component front matter
parser rejects unknown keys, and `literate-markdown@2` (ADR 0011) is not
implemented.

Errors: missing file or anchor, path escaping the root, duplicate target
heading, unknown relation, malformed `LLP` target or URL.
Warnings: detached reference, gloss over 80 characters.

The check is deterministic and makes no model call. Generated trees live apart
from specifications, so the checker MUST take the source root and the
specification root separately.

The policy and the generation skill are part of generation identity. Because
`check` is the default, upgrading invalidates each cached generation once, and a
generator that emits a broken ref now fails a build that previously passed.
Under `check` and `require` the sidecar is always written; the Python runtime
helper remains `--debug` only.

**References are not acceptance evidence.** A generator writes its own refs, so
a resolving `[implements]` proves that a link exists, not that the code is
correct. Independent acceptance is unchanged.

## 7. Drift

LLP checks that links resolve and deliberately leaves drift to judgment.
Literate AI can go one step further without a model call.

The sidecar becomes `literate-ai/spec-source-map@2` (`@1` is not edited). Each
entry records:

```json
{
  "spec": {"path": "components/x/component.md", "anchor": "requirement-y",
           "line": 112, "section_digest": "sha256:…"},
  "generated": {"path": "src/x.py", "line": 14},
  "relation": "implements"
}
```

`section_digest` covers the heading through the line before the next heading of
the same or higher level, so a change to a scenario changes its requirement.

For retained or hand-written source, a digest that differs from the last
accepted map marks the link **suspect**. A reviewer confirms or fixes the code,
then records a new baseline. Suspect links warn; they do not fail. Digests are
kept out of source comments.

## 8. Interoperability with `ref-check`

Path-form references pass LLP's `ref-check` when it runs at a root containing
both specifications and source. Tested limits at LLP commit `651badc`:

| Case | `ref-check` result |
| --- | --- |
| Generated tree checked alone with `--root` | Every spec path reported missing |
| Duplicate-heading suffix (`-1`) | Broken anchor |
| Doxygen `@ref MyClass` | Broken path |
| Source under a directory named `build` or `dist` | Silently skipped |
| Unknown relation | Accepted |

So `litai` implements its own check. `ref-check` is an optional extra, not the
gate, and `litai` does not vendor it.

### 8.1 What is portable

Path-form references are portable; specifications are not converted into a
shared format.

| Artifact | `litai` | LLP `ref-check` |
| --- | --- | --- |
| `@ref path#anchor` in source | Checked, may count toward coverage | Checked, within the limits above |
| `@ref LLP NNNN#anchor` in source | Informational, not counted | Checked |
| `component.md` | A Component specification | Only a markdown target for anchors |
| `llp/` document | Only a markdown target for anchors | A corpus document with metadata and status |

LLP does not read Component front matter, coverage or locks, and `litai` does
not read LLP status or overlays. A project can use both tools on one codebase,
but a specification written for one is not a specification for the other.

## 9. Migration

1. Add the parser and checker; add Swift, Elixir and Zig to the scanned
   suffixes.
2. A new version of the `debug-spec-map` skill emits `@ref` and applies without
   `--debug`. Make `check` the default. Write `@2` maps and keep reading
   `litai:spec` for one minor release. The runtime helper reads the resolved
   `line`.
3. Trial `require` on `money-calculation`.
4. Remove `litai:spec`.

The `@2` map has no `kind` field. The runtime helper already picks the nearest
mapped line; only its fallback by `entrypoint` or `error` kind is removed.

### 9.1 Estimated size

Measured against commit `89e3942`. Line changes are estimates.

| Area | Today | Estimated lines added or changed |
| --- | --- | --- |
| `src/literate_ai/spec_map.py` | 454 lines | 150–180 |
| Call sites: `cli/generation.py`, `adapters/generation_preparation.py`, `adapters/models/coding_cli.py` | debug-gated | 40–60 |
| `debug-spec-map` skill, two copies | 29 lines each | 60 |
| User docs and the `spec_map_hello` fixture | | 40–60 |
| New checker and coverage rules | none | 200–300 |
| New `--ref-policy` plumbing and identity binding | none | 60–100 |
| New tests | no test of `spec_map` found | 150–250 |
| **Total** | | **about 700–1,000** |

The 14 copies of the skill under `labs/` are project snapshots and are not
counted. The change also requires the driver re-pin and documentation review
described in `CONTRIBUTING.md`.

### 9.2 Effect on existing content

- The only source annotation today is `litai:spec`. Its scanner requires that
  literal text, so `@ref` lines do not disturb it.
- Before this ADR, no `@ref` occurred in `src`, `skills`, `tools`, `docs`, `tests`, `samples`,
  `components` or `flavors`.
- `components/` and `samples/` hold 51 specification files with 97
  `Requirement:` headings and no duplicate headings.
- Two of 40 `component.md` files have no `Requirement:` heading, so their own
  text imposes no coverage under `require`.

## 10. Acceptance criteria

- Moving a requirement within a document leaves its references valid.
- Renaming or deleting a referenced heading fails `check`.
- Removing the only `[implements]` reference fails `require`.
- A Doxygen `@ref` produces no finding.
- With `--ref-policy off`, generation identities are unchanged.
- With no flag, the policy is `check`.
- Path references emitted for `money-calculation` pass both checkers.

### 10.1 Success metric

**Anchor survival:** the share of existing references that still resolve to the
same requirement after a specification edit, with no source change.

- Target: at least 90% over one minor release. The small historical baseline is
  89–100% for heading anchors and 32–44% for line anchors (§2.1).
- Measured deterministically by comparing two revisions, with no model call.
- A surviving link can still be stale in meaning. Report the suspect-link count
  (§7) beside the metric.

Generation retry rate and tokens per run are cost guardrails to record before
and after enabling `check`.

## 11. Alternatives

- **Keep `litai:spec PATH:LINE`.** No work, but links stay fragile and unchecked.
- **Adopt all of LLP.** Its numbering and statuses would duplicate Component
  identity, locks and ADRs.
- **Add `litai:ref`, replacing or alongside `@ref`.** It would avoid the Doxygen
  clash, but loses LLP compatibility, and two markers would express one link.
  The target-shape rule in §4 handles Doxygen.
- **Require only one reference per Component under `require`.** Simpler to
  satisfy, but one link would pass a Component with many untraced requirements.
  Coverage is therefore per requirement (§5).
- **Treat relations as unchecked notes.** Coverage depends on `implements` and
  `tests`, so a misspelled relation must not pass silently (§3.3).
- **Sidecar only, no comments.** Cleaner source, but readers lose the link at
  the point of use.

## 12. Consequences

- Links survive moved text, and a broken link is detected without a model call.
- `litai` owns a parser and checker for a convention defined outside this project.
  Later LLP changes are not adopted automatically.
- Upgrading costs one regeneration of each cached generation.
- Generators that emit broken references introduce a new failure mode.

## 13. Open questions

1. Should renaming a heading offer an automatic rewrite in retained source?
2. Should `--ref-policy` become a per-Component key in `literate-markdown@2`?
3. Should source-to-specification propose refs for imported code?
4. What do refs cost in generation tokens and retry rate? Measure in step 3.

## Appendix A: Anchor replay

Run from a checkout with full history:
`python3 replay.py 89e394276531556b98a521a02661072258240d6a`

- Only first-parent commits under `components/` and `samples/` are compared, each
  with its first parent, so merges count and states undone before merging do not.
- `component.md` files contribute their `### Requirement:` headings; interface
  files contribute headings of level 2 or deeper. Added, deleted and renamed
  files are excluded.
- A heading anchor survives if its slug matches exactly one heading after the
  edit. A line anchor survives if that heading is still on the same line.
- The slug rule is an ASCII approximation of `documentation.markdown_anchors`.

```python
import re,subprocess,sys
REV=sys.argv[1]  # revision to replay
def git(*a): return subprocess.run(['git','-c','core.quotePath=false',*a],capture_output=True,text=True,check=True).stdout
def slug(t):
    t=re.sub(r'#+\s*$','',t.strip().lower())
    return re.sub(r'[^\w\- ]','',t).strip().replace(' ','-')
def heads(text,interface):
    """Heading slug -> line numbers, skipping fenced code."""
    out={};fence=None
    for n,line in enumerate(text.splitlines(),1):
        s=line.strip()
        if fence:
            if s and s[0]==fence[0] and len(s)>=len(fence) and set(s)=={fence[0]}: fence=None
            continue
        m=re.match(r'(`{3,}|~{3,})',s)
        if m: fence=m.group(1); continue
        m=re.match(r' {0,3}(#{1,6})\s+(.*?)\s*$',line)
        if not m: continue
        level,title=m.groups()
        if not interface:
            if not title.startswith('Requirement:'): continue
            title=title.split(':',1)[1]
        elif level=='#': continue
        out.setdefault(slug(title),[]).append(n)
    return out
log=git('log','--first-parent','--diff-merges=first-parent','--no-renames','--diff-filter=M','--format=C %H','--name-status',REV,'--','components','samples')
tot=hit=line=edits=0; c=None
for row in log.splitlines():
    if row.startswith('C '): c=row[2:]; continue
    if not row.startswith('M\t'): continue
    p=row.split('\t')[1]
    iface='/interfaces/' in p and p.endswith('.md')
    if not (p.endswith('component.md') or iface): continue
    a=heads(git('show',f'{c}^1:{p}'),iface)
    if not a: continue
    b=heads(git('show',f'{c}:{p}'),iface)
    n=h=l=0
    for s,lines in a.items():
        if len(lines)>1: continue
        n+=1; h+=len(b.get(s,[]))==1; l+=lines[0] in b.get(s,[])
    edits+=bool(n); tot+=n; hit+=h; line+=l
    print(c[:12],p,n,h,l)
print(f'file_edits={edits} observations={tot} heading_hits={hit} line_hits={line}')
```

For the side-branch comparison, replace
`'--first-parent','--diff-merges=first-parent',` with `'--no-merges',` and
`{c}^1:` with `{c}^:`.
