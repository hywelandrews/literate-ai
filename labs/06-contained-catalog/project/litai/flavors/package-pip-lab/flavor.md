---
schema: "literate-ai/flavor-markdown@1"
namespace: "unprompted"
name: "package-pip-lab"
version: "1.0.0"
display_name: "Python 3.11-3.15 wheel packaging (lab)"
primary_axis: "packaging"
target: "pip"
secondary_constraints:
  - axis: "implementation.language-ecosystem"
    value: "python"
    optional: false
applicable_capabilities:
  - "unprompted.wheel-portability-ledger"
provides:
  - name: "package.format.python-wheel"
    version: "1.0.0"
    contract: null
requires: []
specification_roots:
  - "openspec/spec.md"
authoring_inputs:
  - kind: "agent-skill"
    uri: "../../skills/agent/package-artifacts/SKILL.md"
contributions:
  - contribution_id: "pip-package-provider"
    kind: "packaging"
    merge_operator: "keyed-union"
    slot: "native-package-provider"
    content:
      kind: "packaging-policy"
      uri: "openspec/spec.md"
conflicts: []
co_requisites:
  - "flavor://unprompted/lang-python-lab"
order_before: []
order_after: []
---
# Python 3.11–3.15 wheel packaging (lab)

Select this Flavor on a Python lab Component to construct and verify portable wheels
across CPython 3.11–3.15 (including `PyYAML==6.0.4` binary wheel support).
