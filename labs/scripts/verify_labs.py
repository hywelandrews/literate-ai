#!/usr/bin/env python3
"""Verify offline bundles and their exact, unabridged authored-source inventory."""

from __future__ import annotations

import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from build_labs import ROOT, _manifest_uri, build_page, source_records

STALE_131_DISTRIBUTION_SHA256 = (
    "6a6362290948019724089e3c0e068d801bf54f741c78302406c9f6ccbb55133b"
)

EXPECTED_CURRICULUM = {
    # Track I (00-05): Progressive core concepts & media labs (ADR 0071 litai/ contained)
    "00-grumpy-counter": {
        "components": 1,
        "dependency_edges": 0,
        "flavors": ["javascript", "macos", "make"],
        "workflows": ["workflows/sample-host.md"],
        "routing": ["routing/sample-host.json"],
    },
    "01-orbital-teapot": {
        "components": 2,
        "dependency_edges": 2,
        "flavors": ["javascript", "macos", "make"],
        "workflows": ["workflows/production/staging/dev/workflow.md"],
        "routing": ["routing/production/staging/dev/routing.json"],
    },
    "02-unlicensed-birdsong": {
        "components": 2,
        "dependency_edges": 2,
        "flavors": ["javascript", "macos", "make", "zip"],
        "workflows": ["workflows/production/staging/dev/workflow.md"],
        "routing": ["routing/production/staging/dev/routing.json"],
    },
    "03-impossible-furniture": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": ["javascript", "macos", "make", "python", "zip"],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "04-glitch-opera": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": ["javascript", "macos", "make", "python", "zip"],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "05-component-cathedral": {
        "components": 5,
        "dependency_edges": 8,
        "flavors": ["javascript", "macos", "make", "python", "zip"],
        "workflows": ["workflows/production/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    # Track II (06-13): 1.5.0 & 1.5.1 feature mastery labs (ADR 0071 litai/ contained)
    "06-contained-catalog": {
        "components": 2,
        "dependency_edges": 2,
        "flavors": ["javascript", "macos", "make", "pip", "python"],
        "workflows": ["workflows/production/staging/dev/workflow.md"],
        "routing": ["routing/production/staging/dev/routing.json"],
    },
    "07-layout-migration-sandbox": {
        "components": 2,
        "dependency_edges": 2,
        "flavors": ["javascript", "macos", "make", "python"],
        "workflows": ["workflows/production/staging/dev/workflow.md"],
        "routing": ["routing/production/staging/dev/routing.json"],
    },
    "08-native-adoption-desk": {
        "components": 2,
        "dependency_edges": 2,
        "flavors": ["javascript", "macos", "make"],
        "workflows": ["workflows/production/staging/dev/workflow.md"],
        "routing": ["routing/production/staging/dev/routing.json"],
    },
    "09-lineage-update-merge": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": ["javascript", "macos", "make", "python"],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "10-native-child-ledger": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": ["javascript", "macos", "make", "python"],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "11-authored-qualify-graph": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": ["javascript", "macos", "make", "python", "zip"],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "12-cargo-typescript-sdk": {
        "components": 3,
        "dependency_edges": 4,
        "flavors": [
            "cargo",
            "javascript",
            "macos",
            "make",
            "npm",
            "rust",
            "typescript",
        ],
        "workflows": ["workflows/production/staging/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
    "13-workers-tasks-release": {
        "components": 4,
        "dependency_edges": 6,
        "flavors": ["javascript", "macos", "make", "python", "zip"],
        "workflows": ["workflows/production/workflow.md"],
        "routing": ["routing/production/staging/routing.json"],
    },
}


class ConfigParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.collect = False
        self.chunks: list[str] = []
        self.count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "lab-config":
            self.collect = True
            self.count += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.collect = False

    def handle_data(self, data: str) -> None:
        if self.collect:
            self.chunks.append(data)


def verify_lab(lab: Path, page: str | None = None) -> set[str]:
    data = json.loads((lab / "lab.json").read_text())
    page = (lab / "index.html").read_text() if page is None else page
    parser = ConfigParser()
    parser.feed(page)
    assert parser.count == 1, "expected one inert source/config manifest"
    config = json.loads("".join(parser.chunks))
    expected = source_records(lab)
    manifest_uri = _manifest_uri(lab)
    canonical = manifest_uri is not None
    assert config["spec"] == expected[0]["content"]
    assert [source["path"] for source in config["sources"]] == [
        source["path"] for source in expected
    ], "omitted or reordered source"
    for actual, source in zip(config["sources"], expected, strict=True):
        assert actual["content"] == source["content"], (
            f"abridged source: {source['path']}"
        )
        assert actual["sha256"] == source["sha256"], (
            f"source digest drift: {source['path']}"
        )
    if canonical:
        assert manifest_uri is not None
        manifest_text = (lab / manifest_uri).read_text()
        assert STALE_131_DISTRIBUTION_SHA256 not in manifest_text, (
            f"stale 1.3.1 Standard wheel digest left in {manifest_uri}"
        )
        project = json.loads(manifest_text)
        assert project.get("framework_directory") == "litai", (
            f"{lab.name} must use ADR 0071 litai/ containment"
        )
        component = lab / "project" / project["repository_policy"]["default_component"]
        lock_bytes = (component / "component.lock.json").read_bytes()
        lock = json.loads(lock_bytes)
        assert data["diagram_kind"] == "resolved-authority-graph"
        assert "nodes" not in data and "edges" not in data, (
            "do not hand-author a resolved graph"
        )
        assert config["canonical"] is True
        assert config["harness"]["project"] == project["project_id"]
        assert config["harness"]["component_count"] == len(lock["nodes"])
        assert config["harness"]["dependency_edge_count"] == len(lock["edges"])
        selected = sorted(
            {
                s["value"]
                for n in lock["nodes"]
                for slot in n["target_flavor_selection"]["slots"]
                for s in slot["selected"]
            }
        )
        assert config["harness"]["selected_flavors"] == selected
        workflows = sorted(
            {n["revision"]["workflow_definition"]["uri"] for n in lock["nodes"]}
        )
        routing = sorted(
            {n["revision"]["routing_policy"]["uri"] for n in lock["nodes"]}
        )
        assert config["harness"]["workflows"] == workflows
        assert config["harness"]["routing_policies"] == routing
        assert (
            config["harness"]["lock_sha256"] == hashlib.sha256(lock_bytes).hexdigest()
        )
        assert config["harness"]["framework_version"] == "1.5.1"
        assert config["harness"]["layout"] == "litai-contained"
        component_nodes = [n for n in config["nodes"] if n.get("kind") == "component"]
        assert len(component_nodes) == len(lock["nodes"])
        edge_pairs = {(e[0], e[1]) for e in config["edges"]}
        assert len(config["dependency_edges"]) == len(lock["edges"])
        for edge in lock["edges"]:
            pair = (
                edge["provider_revision"]["digest"],
                edge["consumer_revision"]["digest"],
            )
            assert pair in edge_pairs, f"missing resolved dependency edge: {pair}"
        if lab.name in EXPECTED_CURRICULUM:
            expect = EXPECTED_CURRICULUM[lab.name]
            assert config["harness"]["component_count"] == expect["components"]
            assert (
                config["harness"]["dependency_edge_count"] == expect["dependency_edges"]
            )
            assert config["harness"]["selected_flavors"] == expect["flavors"]
            assert config["harness"]["workflows"] == expect["workflows"]
            assert config["harness"]["routing_policies"] == expect["routing"]
        assert "Resolved authority graph" in page
        assert "illustrative roles" not in page.split("<script>")[0]
        resources = page.replace('<link rel="icon" href="data:,">', "")
        assert "<script src=" not in resources and "<link " not in resources
        assert not re.search(
            r"<(?:script|link|img|iframe)[^>]+(?:src|href)=[\"\']https?://", page
        )
        assert "Readable lab specification" in page and "Exact bundled source" in page
        assert "Surrounding inputs &amp; harness" in page
        assert page == build_page(lab), "stale or modified canonical preview"
        return set(data["media"])
    assert data["diagram_kind"] == "illustrative-lesson-flow"
    project = json.loads((ROOT.parent / "literate.project.json").read_text())
    assert config["harness"]["project"] == project["project_id"]
    assert config["harness"]["selected_flavors"] == []
    assert config["harness"]["documentation_root"] is True
    assert config["harness"]["component_root"] is False
    assert "Surrounding inputs &amp; harness" in page
    assert config["nodes"] == data["nodes"] and config["edges"] == data["edges"]
    ids = [n["id"] for n in data["nodes"]]
    assert len(set(ids)) == len(ids)
    assert all(a in ids and b in ids for a, b in data["edges"])
    assert all(
        "Flavor" not in n["label"] and n["label"] != "Component" for n in data["nodes"]
    )
    assert "Lesson flow (illustrative)" in page
    assert "No resolved Component DAG is supplied." in page
    assert "Readable lab specification" in page and "Exact bundled source" in page
    resources = page.replace('<link rel="icon" href="data:,">', "")
    assert "<script src=" not in resources and "<link " not in resources
    assert not re.search(
        r"<(?:script|link|img|iframe)[^>]+(?:src|href)=[\"\']https?://", page
    )
    assert not re.search(
        r"\{(?:title|css|runtime|main|config)\}", page.split("<script>")[0]
    )
    assert page == build_page(lab), "stale or modified bundled executable/style/wrapper"
    return set(data["media"])


def main() -> None:
    labs = sorted(ROOT.glob("[0-9][0-9]-*"))
    assert len(labs) == 14, f"expected 14 labs (00-13), found {len(labs)}"
    media: set[str] = set()
    track1_counts: list[int] = []
    track2_counts: list[int] = []
    for expected, lab in enumerate(labs):
        assert int(json.loads((lab / "lab.json").read_text())["level"]) == expected
        media.update(verify_lab(lab))
        count = EXPECTED_CURRICULUM[lab.name]["components"]
        if expected <= 5:
            track1_counts.append(count)
        else:
            track2_counts.append(count)
    assert track1_counts == sorted(track1_counts) and track1_counts[-1] > 1
    assert track2_counts == sorted(track2_counts) and track2_counts[-1] > 2
    required = {"math", "physics", "audio", "music", "3d", "video", "html"}
    assert required <= media, f"missing media coverage: {sorted(required - media)}"
    print(
        f"verified {len(labs)} offline lab bundles, progressive canonical authority graphs "
        f"(track1={track1_counts}, track2={track2_counts}) and exact source inventories"
    )


if __name__ == "__main__":
    main()
