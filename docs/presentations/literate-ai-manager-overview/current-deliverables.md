# 1.5.1 deliverables

The checked-in members below are the verified and published **1.5.1 containment,
native-first adoption, atomic composition, and tiered-scale edition** (covering
shipped `v1.5.0` and the `1.5.1` refresh train). Both stable Google Workspace
resources below were updated in place from source revision
`b742c003d642a7dc32dc62e6ae01dbeb1abe3fcc` and verified by export-back. Their
stable IDs and links did not change.

- Native Google Slides (in-place updated for `1.5.1`, remote version `48`): [Literate-AI — Application Foundry Vision](https://docs.google.com/presentation/d/1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE/edit?usp=drivesdk)
  — 26 slides / 26 notes pages confirmed on export-back (`sha256:e7a1b2e8d62265b035df4f5daec94b556de5e048e37e9dc1724cebd6cbb0437a`).
- Native Google Doc (in-place updated for `1.5.1`, remote version `57`): [Literate-AI — Application Foundry Narrative (1.5.1 edition)](https://docs.google.com/document/d/1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA/edit?usp=drivesdk)
  — 73 headings confirmed on export-back (`sha256:4842f16c35b3918723f0d1d5943d0fcb279647c1e75da0cfffc042f5ec7a692b`).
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
| Edition | 1.5.1 (published in place & export-back verified) |
| Members | `presentation`, `narrative` |
| Local presentation | `docs/presentations/literate-ai-manager-overview/literate-ai-manager-and-engineering-overview.pptx` (`sha256:bb77bb578932392ea91f080843dbff20a3e4ae424b8e58f89210c433537da6eb`) |
| Local narrative | `docs/presentations/literate-ai-manager-overview/literate-ai-manager-and-engineering-overview.docx` (`sha256:e66b2d168dba997154add6bd7b585fa42a368c2d8cf147403d28ce8615680ba5`) |
| Published presentation | Slides file `1zGugAIHdxXNSDKJia9jak55_0J0LnpSq2dFt2F5OZpE` (remote version `48`) |
| Published narrative | Doc file `1C6jtFrm9oAj6dg4CuLimylzu5HdaP6CovP2KY8U1HRA` (remote version `57`, titled `Literate-AI — Application Foundry Narrative (1.5.1 edition)`) |
| Slides | 26 local; 26 confirmed on export-back |
| Notes slides | 26 local; 26 confirmed on export-back |
| Narrative headings | 73 local; 73 confirmed on export-back (zero skipped levels) |
| Publication receipt | `sha256:3b11a5e1b9657611bfdf3be249668bf1b72f6bad63d036eaaade172524e14c72` (source revision `b742c003d642a7dc32dc62e6ae01dbeb1abe3fcc`) |
| Post-publish preflight | `sha256:418301783e16f7e64086cab6db74c51fff6b64c5b354dc5b0cab72d8c898a798` (`ready: true`) |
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
