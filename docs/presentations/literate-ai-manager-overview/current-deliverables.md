# 1.5.1 deliverables

The checked-in members below are the verified local **1.5.1 containment,
native-first adoption, atomic composition, and tiered-scale edition** (covering
shipped `v1.5.0` and the `1.5.1` refresh train). The stable Google Workspace
resources below retain the previously published `1.4.0` edition until explicit
external-write authorization runs the in-place `1.5.1` update and export-back
verification. Their stable IDs and links do not change.

- Native Google Slides (stable resource; `1.5.1` in-place publish pending): [Literate-AI — Application Foundry Vision](https://docs.google.com/presentation/d/1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE/edit?usp=drivesdk)
  — local verified 26 slides / 26 notes pages; export-back verification pending publish.
- Native Google Doc (stable resource; `1.5.1` in-place publish pending): [Literate-AI — Application Foundry Narrative](https://docs.google.com/document/d/1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA/edit?usp=drivesdk)
  — local verified 73 headings; export-back verification pending publish.
- Generated PowerPoint:
  [literate-ai-manager-and-engineering-overview.pptx](literate-ai-manager-and-engineering-overview.pptx)
- Generated Word:
  [literate-ai-manager-and-engineering-overview.docx](literate-ai-manager-and-engineering-overview.docx)
- Related roadmap document: [HGX and Knowledge Framework roadmap](https://docs.google.com/document/d/1iinPBrxuP8YtGYsdGCwZ0vlQRgIzU_fCl-CcqnvGnPE/edit)

The roadmap document’s Executive Summary contains links to both the HGX executive decision
deck and this Literate-AI overview. The Slides file was updated in place, so that link
resolves to the current revision without change.

## Realized document-pair member

`python-pptx`'s ZIP container embeds a per-entry write timestamp, so re-running
`build_deck.py` reproduces byte-identical slide content but not necessarily the same
SHA-256. Trust the acceptance report for the digest of the exact committed artifact.

| Property | Value |
| --- | --- |
| Component | `component://literate-ai/literate-ai-overview` (terminal) |
| Capability | `literate-ai.document-pair` |
| Ecosystem | `google-workspace` |
| Edition | 1.5.1 (local verified & preflight checked; Google Workspace publish pending) |
| Members | `presentation`, `narrative` |
| Local presentation | `docs/presentations/literate-ai-manager-overview/literate-ai-manager-and-engineering-overview.pptx` |
| Local narrative | `docs/presentations/literate-ai-manager-overview/literate-ai-manager-and-engineering-overview.docx` |
| Published presentation | Slides file `1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE` |
| Published narrative | Doc file `1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA` |
| Slides | 26 local; export-back pending publish |
| Notes slides | 26 local; export-back pending publish |
| Narrative headings | Verified by the current acceptance report; export-back must match |
| Local identities | Recorded by the current acceptance report and publication receipt |
| Geometry scan | 0 elements outside 1280 × 720; 0 overlapping text-bearing frames. Geometry-escape is not the overflow gate — `scripts/verify_document_pair.py` now checks both; `render_slides.py` prints an AABB overlap report for inspection. |

## Access record

| Field | Value |
| --- | --- |
| `audience` | `organization` |
| `principals` | none; granted by domain |
| `permission` | `view` |
| `link_sharing` | organization-restricted |

Realized as a Drive permission of `type=domain`, `domain=nvidia.com`, `role=reader`,
`allowFileDiscovery=false`, alongside the existing owner grant, on both members. This
matches the audience declared by the Component. No credential material is recorded here
or anywhere in the repository.
