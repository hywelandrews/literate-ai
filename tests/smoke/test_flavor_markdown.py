"""Canonical Flavor Markdown authoring and compatibility-exit tests."""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from literate_ai.adapters.flavor_markdown import (
    FLAVOR_MARKDOWN_SCHEMA,
    parse_flavor_markdown,
)
from literate_ai.contracts import FlavorAxis, FlavorCardinality, FlavorDefinition
from literate_ai.contracts.authoring_markdown import (
    parse_authoring_markdown,
)
from literate_ai.contracts.flavors import FlavorSlot

REPOSITORY = Path(__file__).resolve().parents[2]


def resolved(path: Path) -> FlavorDefinition:
    return parse_flavor_markdown(path.read_bytes(), source=path.as_posix()).resolve(
        lambda uri: path.parent.joinpath(*Path(uri).parts).read_bytes()
    )


class FlavorMarkdownTests(unittest.TestCase):
    def test_shape_independent_host_flavor_requires_an_axis_match(self) -> None:
        catalog = REPOSITORY / "flavors"
        slot = FlavorSlot(
            "os",
            FlavorAxis.PLATFORM_OS,
            FlavorCardinality.EXACTLY_ONE,
            "legacy.pipeline",
        )
        build_slot = replace(slot, slot_id="build-system", axis=FlavorAxis.BUILD_SYSTEM)
        for host in ("freebsd", "linux", "macos", "windows"):
            with self.subTest(host=host):
                definition = resolved(catalog / f"os-{host}" / "flavor.md")
                self.assertTrue(definition.matches_slot(slot))
                self.assertFalse(definition.matches_slot(build_slot))
                build = replace(definition, primary_axis=FlavorAxis.BUILD_SYSTEM)
                self.assertFalse(build.matches_slot(build_slot))
        self.assertFalse(resolved(catalog / "os-base" / "flavor.md").matches_slot(slot))

    def test_repository_flavors_are_canonical_resolvable_markdown(self) -> None:
        paths = tuple(sorted((REPOSITORY / "flavors").glob("*/flavor.md")))
        self.assertTrue(paths, "repository must declare at least one Flavor")
        coordinates: set[tuple[str, str]] = set()
        for path in paths:
            with self.subTest(path=path):
                metadata, body = parse_authoring_markdown(
                    path.read_bytes(), source=path.as_posix()
                )
                self.assertEqual(metadata["schema"], FLAVOR_MARKDOWN_SCHEMA)
                self.assertIn("# ", body)
                definition = resolved(path)
                self.assertEqual(definition.supported_targets, (metadata["target"],))
                self.assertTrue(definition.specification_fragments)
                coordinate = (str(metadata["namespace"]), str(metadata["name"]))
                self.assertNotIn(coordinate, coordinates)
                coordinates.add(coordinate)


if __name__ == "__main__":
    unittest.main()
