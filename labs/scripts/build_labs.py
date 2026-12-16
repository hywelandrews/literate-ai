#!/usr/bin/env python3
"""Bundle authored lab sources, with exact offline source inspection."""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">
<title>{title}</title><style>{css}</style></head><body>
<div class="shell"><aside class="lesson"><div class="eyebrow" data-level></div>
<h1 data-title></h1><p data-subtitle></p><p class="learning" data-learning></p>
<h2 class="flow-title">Lesson flow (illustrative)</h2><p class="inventory" data-inventory></p>
<div data-graph></div><div class="authority" data-authority>Select a role to inspect its responsibility.</div>
<details data-spec-details><summary>Readable lab specification — component.md</summary><pre class="spec" data-spec></pre></details>
<p class="footer">Authored JavaScript and CSS bundled into one offline file. This diagram is not a resolved Component DAG; this artifact has no lifecycle acceptance receipt.</p>
</aside><main class="stage"><header class="stage-head"><h2>{stage}</h2><span class="badge">offline artifact</span></header>
<section class="viewport"><canvas aria-label="Lab visual output"></canvas><div class="flash"></div></section>
<div class="controls" data-controls></div><div class="readout" data-readout>ready</div>
<section class="harness-panel" aria-label="Surrounding inputs and harness"><h2>Surrounding inputs &amp; harness</h2>
<p>The lesson flow above describes lab responsibilities. These are the external authoring inputs and the harness boundaries for this actual bundle.</p>
<div class="harness-grid" data-harness></div></section></main></div>
<section class="source-inspector"><h2>Exact bundled source</h2>
<p>Complete authored inputs, including shared support, the HTML builder and project/catalog context. The specification is not the entire implementation. SHA-256 identifies bytes; it does not certify generation or acceptance.</p>
<div data-sources></div></section>
<script>{runtime}</script><script>{main}</script>
<script id="lab-config" type="application/json">{config}</script>
<script>LitLab.mount(JSON.parse(document.getElementById('lab-config').textContent),window.startLab);</script>
</body></html>
"""


class CanonicalLab(NamedTuple):
    project: Path
    authority_root: Path
    manifest_path: Path
    component: Path
    manifest_bytes: bytes
    lock_bytes: bytes
    manifest: dict
    lock: dict


def _project_file(root: Path, uri: str) -> Path:
    relative = Path(uri)
    path = root / relative
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or "\\" in uri
        or path.is_symlink()
        or not path.resolve(strict=True).is_relative_to(root.resolve(strict=True))
        or not path.is_file()
    ):
        raise ValueError(
            f"project input must be a regular file inside its owner: {uri}"
        )
    return path


def _manifest_uri(lab: Path) -> str | None:
    for candidate in ("project/litai/literate.project.json", "project/literate.project.json"):
        if (lab / candidate).exists():
            return candidate
    return None


def _canonical_lab(lab: Path) -> CanonicalLab:
    manifest_uri = _manifest_uri(lab)
    if manifest_uri is None:
        raise ValueError(f"canonical project manifest missing under {lab}")
    manifest_path = _project_file(lab, manifest_uri)
    project = lab / "project"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    framework_dir = manifest.get("framework_directory")
    authority_root = project / framework_dir if framework_dir else project
    declared = manifest["repository_policy"]["default_component"]
    lock_path = _project_file(project, f"{declared}/component.lock.json")
    lock_bytes = lock_path.read_bytes()
    return CanonicalLab(
        project,
        authority_root,
        manifest_path,
        lock_path.parent,
        manifest_bytes,
        lock_bytes,
        manifest,
        json.loads(lock_bytes),
    )


def _component_directories(
    project: Path, manifest: dict
) -> dict[tuple[str, str], Path]:
    found: dict[tuple[str, str], Path] = {}
    project_resolved = project.resolve(strict=True)
    for root_rel in manifest.get("component_roots", []):
        root_dir = project / root_rel
        if root_dir.is_symlink() or not root_dir.resolve(strict=True).is_relative_to(
            project_resolved
        ):
            raise ValueError(f"component root escapes project: {root_rel}")
        for comp_md in sorted(root_dir.rglob("component.md")):
            if comp_md.is_symlink() or not comp_md.is_file():
                continue
            text = comp_md.read_text(encoding="utf-8")
            match = re.search(r"(?m)^namespace:\s*[\"']?([^\"'\s]+)", text)
            if not match:
                continue
            coord = (match.group(1), comp_md.parent.name)
            if coord in found and found[coord] != comp_md.parent:
                raise ValueError(f"ambiguous component coordinate: {coord}")
            found[coord] = comp_md.parent
    return found


def _authoring_references(revision: dict) -> list[dict]:
    return revision["authoring_inputs"] + [
        revision["workflow_definition"],
        revision["routing_policy"],
    ]


def _matching_receipt_present(
    project: Path, manifest: dict, lock_bytes: bytes
) -> bool:
    receipt_rel = manifest.get("test_receipt") or "verification/current.json"
    receipt_path = project / receipt_rel
    if not receipt_path.is_file() or receipt_path.is_symlink():
        return False
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    lock_identity = "sha256:" + hashlib.sha256(lock_bytes).hexdigest()
    identities = receipt.get("component_lock_identities", [])
    return isinstance(identities, list) and lock_identity in identities


def source_records(lab: Path, authority: CanonicalLab | None = None) -> list[dict]:
    if authority is None and _manifest_uri(lab) is not None:
        authority = _canonical_lab(lab)
    common = [
        lab / "lab.json",
        lab / "main.js",
        ROOT / "shared/lab.css",
        ROOT / "shared/lab-runtime.js",
        ROOT / "scripts/build_labs.py",
    ]
    if authority is None:
        paths = [
            lab / "component.md",
            *common,
            ROOT.parent / "literate.project.json",
            ROOT.parent / "flavors/lang-javascript/flavor.md",
        ]
        bound: dict[Path, str] = {}
        observed: dict[Path, bytes] = {}
    else:
        project = authority.project
        authority_root = authority.authority_root
        component = authority.component
        manifest_path = authority.manifest_path
        lock_path = component / "component.lock.json"
        comp_dirs = _component_directories(project, authority.manifest)
        paths = [
            _project_file(component, "component.md"),
            *common,
            manifest_path,
            lock_path,
        ]
        observed = {
            manifest_path: authority.manifest_bytes,
            lock_path: authority.lock_bytes,
        }
        bound = {}
        for node in authority.lock["nodes"]:
            revision = node["revision"]
            coord = (
                revision["coordinate"]["namespace"],
                revision["coordinate"]["name"],
            )
            node_dir = comp_dirs.get(coord)
            if node_dir is None:
                raise ValueError(
                    f"locked component directory missing: {coord[0]}/{coord[1]}"
                )
            references: list[tuple[Path, dict]] = [
                (node_dir, ref) for ref in revision["specifications"]
            ]
            references.extend(
                (node_dir, ref) for ref in revision.get("public_interfaces", [])
            )
            references.extend(
                (authority_root, ref) for ref in _authoring_references(revision)
            )
            for base, ref in references:
                path = _project_file(base, ref["uri"])
                identity = ref["identity"]
                digest = identity["digest"]
                if (
                    identity["algorithm"] != "sha256"
                    or bound.get(path, digest) != digest
                ):
                    raise ValueError(f"invalid locked content reference: {ref['uri']}")
                bound[path] = digest
                paths.append(path)
        # Flavor revisions identify resolved definitions, not raw Markdown bytes.
        # Display the explicitly selected Flavor documents as source context.
        for selector in authority.manifest["default_flavor_selectors"]:
            paths.append(
                _project_file(
                    authority_root, f"flavors/{selector.rsplit('/', 1)[-1]}/flavor.md"
                )
            )

    records = []
    for path in dict.fromkeys(paths):
        relative = path.relative_to(ROOT.parent).as_posix()
        raw = observed[path] if path in observed else path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if path in bound and bound[path] != digest:
            raise ValueError(f"locked content drift: {relative}")
        records.append(
            {"path": relative, "sha256": digest, "content": raw.decode("utf-8")}
        )
    return records


def source_paths(lab: Path) -> list[Path]:
    return [ROOT.parent / record["path"] for record in source_records(lab)]


def build_page(lab: Path) -> str:
    config = json.loads((lab / "lab.json").read_text())
    canonical = _manifest_uri(lab) is not None
    if canonical:
        return build_canonical_page(lab, config)
    config["spec"] = (lab / "component.md").read_bytes().decode("utf-8")
    project = json.loads((ROOT.parent / "literate.project.json").read_text())
    lab_path = lab.relative_to(ROOT.parent).as_posix()

    def registered(roots: list[str]) -> bool:
        return any(
            lab_path == root or lab_path.startswith(root.rstrip("/") + "/")
            for root in roots
        )

    config["harness"] = {
        "project": project["project_id"],
        "version": project["version"],
        "documentation_root": registered(project["documentation_roots"]),
        "component_root": registered(project["component_roots"]),
        "selected_flavors": [],
        "language_selection": "Authored JavaScript; chosen manually, not resolved from a Flavor.",
        "available_flavor": "flavors/lang-javascript/flavor.md",
    }
    config["sources"] = source_records(lab)
    # JSON is data, never executable code; escape script end tags in source text.
    serialized = json.dumps(config, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.format(
        title=html.escape(config["title"]),
        stage=html.escape(config["stage"]),
        css=(ROOT / "shared/lab.css").read_text(),
        runtime=(ROOT / "shared/lab-runtime.js").read_text(),
        main=(lab / "main.js").read_text(),
        config=serialized,
    )


def build_canonical_page(lab: Path, config: dict) -> str:
    authority = _canonical_lab(lab)
    manifest, lock = authority.manifest, authority.lock
    sources = source_records(lab, authority)
    config["sources"] = sources
    config["spec"] = sources[0]["content"]
    config["canonical"] = True
    nodes: list[dict] = []
    edges: list[list[str]] = []
    dependency_edges: list[dict] = []
    known: set[str] = set()
    seen_edges: set[tuple[str, str]] = set()
    root_digest = lock["root_revision"]["digest"]

    def add(
        identity: str,
        label: str,
        detail: str,
        *,
        kind: str,
        is_root: bool = False,
    ) -> None:
        if identity not in known:
            entry: dict[str, object] = {
                "id": identity,
                "label": label,
                "detail": detail,
                "kind": kind,
            }
            if is_root:
                entry["root"] = True
            nodes.append(entry)
            known.add(identity)

    def add_edge(source: str, target: str) -> None:
        pair = (source, target)
        if pair not in seen_edges:
            edges.append([source, target])
            seen_edges.add(pair)

    def key(identity: dict) -> str:
        return identity["digest"]

    for node in lock["nodes"]:
        revision = node["revision"]
        identity = key(node["target_flavor_selection"]["component_revision"])
        coordinate = revision["coordinate"]
        is_root = identity == root_digest
        role_note = "root application" if is_root else "dependency provider"
        add(
            identity,
            coordinate["name"],
            "Component "
            + coordinate["namespace"]
            + "/"
            + coordinate["name"]
            + f" ({role_note}); specification set "
            + revision["specification_set_identity"]["digest"],
            kind="component",
            is_root=is_root,
        )
        for slot in node["target_flavor_selection"]["slots"]:
            for selection in slot["selected"]:
                selected = key(selection["flavor_revision"])
                add(
                    selected,
                    "Flavor: " + selection["value"],
                    "Selected Flavor for "
                    + slot["slot"]["axis"]
                    + "; revision "
                    + selected,
                    kind="flavor",
                )
                add_edge(selected, identity)
        for ref in _authoring_references(revision):
            ref_id = key(ref["identity"])
            if ref["uri"].endswith("SKILL.md"):
                label = ref["uri"].split("/")[-2]
            elif ref["kind"] in {"workflow", "routing-policy"}:
                parts = Path(ref["uri"]).parts
                stem = Path(ref["uri"]).stem
                label = (
                    f"{parts[-2]} ({stem})"
                    if stem in {"workflow", "routing"} and len(parts) >= 2
                    else stem
                )
            else:
                label = Path(ref["uri"]).stem
            add(
                ref_id,
                label,
                ref["kind"] + ": " + ref["uri"] + "; content SHA-256 " + ref_id,
                kind="input",
            )
            add_edge(ref_id, identity)
    for edge in lock["edges"]:
        provider = key(edge["provider_revision"])
        consumer = key(edge["consumer_revision"])
        add_edge(provider, consumer)
        dependency_edges.append(
            {
                "provider": provider,
                "consumer": consumer,
                "requirement_id": edge["requirement_id"],
                "capability": edge["capability"],
                "kind": edge["kind"],
                "public_interface_identity": (
                    None
                    if edge.get("public_interface_identity") is None
                    else key(edge["public_interface_identity"])
                ),
            }
        )
    config["nodes"] = nodes
    config["edges"] = edges
    config["dependency_edges"] = dependency_edges
    selected = sorted(
        {
            selection["value"]
            for node in lock["nodes"]
            for slot in node["target_flavor_selection"]["slots"]
            for selection in slot["selected"]
        }
    )
    workflows = sorted(
        {node["revision"]["workflow_definition"]["uri"] for node in lock["nodes"]}
    )
    routing_policies = sorted(
        {node["revision"]["routing_policy"]["uri"] for node in lock["nodes"]}
    )
    skills = sorted(
        {
            ref["uri"]
            for node in lock["nodes"]
            for ref in node["revision"]["authoring_inputs"]
        }
    )
    framework_dir = manifest.get("framework_directory")
    manifest_rel = authority.manifest_path.relative_to(lab).as_posix()
    receipt_rel = (
        f"project/{manifest.get('test_receipt') or 'verification/current.json'}"
    )
    inputs_root = f"project/{framework_dir}" if framework_dir else "project"
    config["harness"] = {
        "project": manifest["project_id"],
        "version": manifest["version"],
        "component_count": len(lock["nodes"]),
        "dependency_edge_count": len(lock["edges"]),
        "selected_flavors": selected,
        "workflows": workflows,
        "routing_policies": routing_policies,
        "skills": skills,
        "component_root": True,
        "documentation_root": True,
        "framework_version": "1.5.1",
        "layout": "litai-contained" if framework_dir == "litai" else "legacy-root",
        "manifest_path": manifest_rel,
        "receipt_path": receipt_rel,
        "inputs_root": inputs_root,
        "lock_sha256": hashlib.sha256(authority.lock_bytes).hexdigest(),
        "receipt_present": _matching_receipt_present(
            authority.project, manifest, authority.lock_bytes
        ),
    }
    serialized = json.dumps(config, separators=(",", ":")).replace("<", "\\u003c")
    template = (
        TEMPLATE.replace("Lesson flow (illustrative)", "Resolved authority graph")
        .replace(
            "Select a role to inspect its responsibility.",
            "Select a resolved input to inspect its authority.",
        )
        .replace(
            "Authored JavaScript and CSS bundled into one offline file. This diagram is not a resolved Component DAG; this artifact has no lifecycle acceptance receipt.",
            "Canonical Literate AI project. This preview is authored retained input; inspect the separate project receipt for actual lifecycle qualification.",
        )
        .replace(
            "The lesson flow above describes lab responsibilities. These are the external authoring inputs and the harness boundaries for this actual bundle.",
            "The graph comes directly from the Component lock. Components, dependency edges, selected Flavors and pinned authoring inputs have distinct responsibilities.",
        )
    )
    return template.format(
        title=html.escape(config["title"]),
        stage=html.escape(config["stage"]),
        css=(ROOT / "shared/lab.css").read_text(),
        runtime=(ROOT / "shared/lab-runtime.js").read_text(),
        main=(lab / "main.js").read_text(),
        config=serialized,
    )


def main() -> None:
    labs = sorted(ROOT.glob("[0-9][0-9]-*/lab.json"))
    pages = [
        (manifest.parent / "index.html", build_page(manifest.parent))
        for manifest in labs
    ]
    for destination, page in pages:
        destination.write_text(page, encoding="utf-8")
    print(f"built {len(labs)} standalone labs with exact source inspection")


if __name__ == "__main__":
    main()
