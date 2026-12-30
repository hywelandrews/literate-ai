"""Actual Cargo adoption keeps retained execution on its delegation Flavor."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.project_initialization import host_platform_selector
from tests.support.fixtures_test_project_cli import invoke
from tests.support.fixtures_test_project_update_adapter import _origin
from tests.support.root_parent_adapter import RootParentProjectInitializationAdapter


class CargoWrapperAdoptionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cargo"), "Cargo required for native adoption")
    def test_native_cargo_baseline_and_wrapper_lock_bind_retained_shim(self):
        with tempfile.TemporaryDirectory() as directory:
            # `proj` and `adoption` stay short. Cargo's test executable is
            # linked at `target/debug/build/<package>/<hash>/out/<package>-<hash>.exe`,
            # and link.exe cannot open a path longer than 259 characters.
            root = Path(directory) / "proj"
            (root / "src").mkdir(parents=True)
            (root / "Cargo.toml").write_text(
                '[package]\nname="adoption"\nversion="0.1.0"\nedition="2021"\n',
                encoding="utf-8",
            )
            original = (
                "fn main() {}\n"
                "#[cfg(test)] mod tests { #[test] fn native_case() { "
                "assert_eq!(2+2,4); } }\n"
            )
            (root / "src/main.rs").write_text(original, encoding="utf-8")
            result = RootParentProjectInitializationAdapter(
                standard_binding_provider=lambda: None,
                initialization_origin_provider=lambda: _origin("a", "1.4.0"),
            ).initialize(root, convert=True, source_intelligence_provider="none")
            manifest = json.loads(
                (root / "litai" / "literate.project.json").read_text(encoding="utf-8")
            )
            self.assertIn(
                "+flavor://literate-ai/lang-rust", manifest["default_flavor_selectors"]
            )
            self.assertIn(
                "+flavor://literate-ai/build-cargo",
                manifest["default_flavor_selectors"],
            )
            self.assertEqual(
                manifest["component_flavor_selectors"],
                {
                    "litai/components/legacy-project-wrapper": [
                        "+flavor://legacy-adoption/build-legacy-shim"
                    ]
                },
            )
            wrapper = root / "litai" / "components/legacy-project-wrapper"
            self.assertEqual(
                (wrapper / "implementation/src/main.rs").read_text(encoding="utf-8"),
                original,
            )
            status, response = invoke("lock", str(wrapper))
            self.assertEqual(status, 0, response)
            lock = json.loads(
                (wrapper / "component.lock.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(lock["nodes"]), 1)
            self.assertEqual(
                {
                    slot["slot"]["axis"]: [item["value"] for item in slot["selected"]]
                    for slot in lock["nodes"][0]["target_flavor_selection"]["slots"]
                },
                {
                    "build.system": ["legacy-shim"],
                    "platform.os": [
                        host_platform_selector().removeprefix(
                            "+flavor://literate-ai/os-"
                        )
                    ],
                },
            )
            self.assertEqual(result["harness_baseline"]["state"], "passed")
            self.assertEqual(result["harness_parity"]["state"], "passed")
