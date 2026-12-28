# ADR 0092: Link Generated Source to Specification Headings with `@ref`

- Status: Proposed
- Date: 2026-12-27
- Decision owners: literate-ai maintainers
- Roadmap: pending maintainer acceptance and planning
- Governance: [ADR 0006](0006-significant-feature-request-governance.md)
- Issue: [#776](https://github.com/jordanhubbard/literate-ai/issues/776)

## Context

Generated source can link to specifications through `litai:spec PATH:LINE [kind]`
comments. Inserting text before a requirement can leave its old line number
pointing at unrelated content. The generation prompt asks for anchors only under
`--debug`. The scanner records the path and line without checking that they exist,
and an absent or empty map never fails the lifecycle. Its source suffix list also
omits Swift, Elixir, and Zig.

Issue #776 reports 17 of 19 surviving heading references and 6 of 19 surviving line
anchors. Its original sample and scoring procedure are unavailable. The
[pinned replay below](#replay-of-specification-edits) independently found 20 of 21
surviving heading references and 6 of 21 surviving line anchors. Both counts concern
anchor stability. The pinned replay did not measure token usage, and emitting
references adds output tokens.

## Proposed decision

Supersede `litai:spec` with the repository-path form of the
[Linked Literate Programming](https://github.com/ccheever/llp) comment grammar.
Literate AI would continue to use its existing specification providers, authority
rules, and lifecycle. Only the comment grammar comes from LLP.

```text
@ref path#heading [relation] — gloss
```

Place each reference in a native source comment next to the public entry point,
behavior, or test it describes. `path` is a repository-relative POSIX path in the
selected specification corpus, and `heading` is the Markdown heading slug. The
bracketed relation and the em dash with a short gloss are optional. For example,
a Go implementation could use this reference.

```go
// @ref components/money-calculation/component.md#requirement-exact-integer-discount-calculation [implements] — Calculate discounts with integer arithmetic
```

Resolve each target against the same specification snapshot supplied to generation.
Accept a reference only when its path identifies an artifact in that snapshot and
its slug identifies one heading in the artifact. Report malformed references,
out-of-scope paths, missing headings, and ambiguous headings at the generated
source location. Include `.swift`, `.ex`, `.exs`, and `.zig` alongside the existing
source suffixes.

Apply `--ref-policy` during generated-source admission, including cached source
reused by the lifecycle. The policy is independent of `--debug`.

| Policy | Generation and admission |
| --- | --- |
| `off` | Omit the reference prompt and skip reference validation. |
| `check` (default) | Request references and fail on malformed or unresolved references. Allow a generated Component to have zero references. |
| `require` | Apply `check` and require at least one valid reference per generated Component in scope. |

A resolved reference shows that the link exists. The relation and gloss are author
annotations. Behavior still requires the existing build, test, and independent
acceptance evidence.

## Consequences

Headings survive edits above a requirement that would shift its line number. Renamed
or removed headings still require link updates, and an unchanged heading can cover
changed behavior. The default permits existing generated trees to pass with zero
references. Legacy `litai:spec` comments would not satisfy `require`.

If maintainers accept the proposal, the planning cycle should settle heading slug
normalization, migration for consumers of `spec-map.json` and the debug helper, and
the qualification fixtures for policy modes and supported comment syntaxes. ADR
0006 calls for that planning cycle and roadmap entry before implementation.

## Replay of specification edits

This purposive sample covers a batch of sample contract edits (A), a binding
clause inserted into a Component interface (B), and an added condition inside a
scenario (C). Each comparison is from the named commit's first parent to that
commit. The results describe these edits.

| Edit | Commit |
| --- | --- |
| A | [85f19d2c7aaa653fa02cfb471d321b79be5b921c](https://github.com/jordanhubbard/literate-ai/commit/85f19d2c7aaa653fa02cfb471d321b79be5b921c) |
| B | [274bee09be1c49ba1743bca72bfb300314fd3b84](https://github.com/jordanhubbard/literate-ai/commit/274bee09be1c49ba1743bca72bfb300314fd3b84) |
| C | [7536b7d1d16924fc4e3dd248f969d7ebbde4ac68](https://github.com/jordanhubbard/literate-ai/commit/7536b7d1d16924fc4e3dd248f969d7ebbde4ac68) |

For A and C, take every `### Requirement:` heading in the parent version of
each modified `samples/*/component.md`. For B, take every `##` section in
the parent version of the modified `components/document-pair/interfaces/document-pair.md`.
The loan-risk-gate and playback-controller Component files in A count as edits
but contribute zero qualifying headings. This gives 12 file edits and 21
observations.

For each row, start both anchors on the requirement or section heading. Keep
the path, the 1-based line number, and the heading slug fixed through the edit.
Count a heading hit when its original slug uniquely identifies the intended
section in the edited file. For these sampled titles, slugging lowercases the
heading, drops the colon and replaces each space with a hyphen. Count a line hit
when the original line is still the heading line of the intended section.
A replacement section fails both checks. Body edits within a surviving
section do not affect its identity for this replay. The replay therefore
measures navigation to sections without scoring semantic equivalence or
behavioral coverage.

Sample names in the table expand to `samples/<name>/component.md`. The
document-pair rows use the interface path above. Titles in A and C omit the
shared `Requirement: ` prefix for display. A dash marks a removed requirement.

| Edit | Sample or interface | Parent heading | Parent line | Edited line |
| --- | --- | --- | ---: | ---: |
| A | backend-base | Local store answers requests | 75 | 75 |
| A | frontend-base | JavaScript Flavor is required | 81 | — |
| A | generated-library | Exact generated reuse | 90 | 89 |
| A | generated-library | Executable host outcome | 99 | 98 |
| A | hello-component | Deterministic hello lifecycle | 107 | 107 |
| A | hello-component | Executable host outcome | 117 | 117 |
| A | macos-launch-agent | Catalog a macOS LaunchAgent | 76 | 76 |
| A | multi-repository-component | Aggregate identity | 76 | 75 |
| A | multi-repository-component | Executable host outcome | 86 | 85 |
| A | security-policies | Explicit maximum-privilege acknowledgement | 86 | 85 |
| A | security-policies | Executable host outcome | 96 | 95 |
| A | webmcp-page | Tools update visible page state | 77 | 78 |
| B | document-pair | Public surface | 18 | 18 |
| B | document-pair | Access requirements | 34 | 38 |
| B | document-pair | General formatting requirements | 51 | 55 |
| B | document-pair | Authoring package | 66 | 70 |
| B | document-pair | Terminal consumers | 74 | 78 |
| C | react-dashboard-example | Series selection independent of fetched data | 77 | 77 |
| C | react-dashboard-example | Graph view overlays selected series | 90 | 91 |
| C | react-dashboard-example | Table view supports multi-key sort | 101 | 102 |
| C | react-dashboard-example | View switching preserves state | 115 | 116 |

For example, inspect the interface edit and verify both sets of line numbers
from a checkout with the pinned history.

```sh
rev=274bee09be1c49ba1743bca72bfb300314fd3b84
path=components/document-pair/interfaces/document-pair.md
git diff "${rev}^1" "$rev" -- "$path"
git show "${rev}^1:$path" | grep -n '^## '
git show "$rev:$path" | grep -n '^## '
```

Repeat with the other commit and file pairs using `^### Requirement: ` for the
sample heading filter. The frontend-base edit replaces the language
requirement with `Render landmarks without React`. The edited line column gives
20 heading hits (numeric entries) and 6 line hits (equal line numbers).
