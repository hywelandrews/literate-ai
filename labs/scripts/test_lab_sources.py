#!/usr/bin/env python3
"""Refuse misleading or stale source inspection, beyond a successful rebuild."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from build_labs import ROOT, _project_file, build_page
from verify_labs import verify_lab


def _replace_config(page: str, mutator) -> str:
    start = page.index('<script id="lab-config" type="application/json">')
    content = page.index(">", start) + 1
    end = page.index("</script>", content)
    config = json.loads(page[content:end])
    mutator(config)
    replacement = json.dumps(config, separators=(",", ":")).replace("<", "\\u003c")
    return page[:content] + replacement + page[end:]


class SourceIntegrity(unittest.TestCase):
    def setUp(self):
        self.lab = ROOT / "00-grumpy-counter"
        self.page = (self.lab / "index.html").read_text()
        self.capstone = ROOT / "05-component-cathedral"
        self.capstone_page = (self.capstone / "index.html").read_text()
        self.sdk_lab = ROOT / "12-cargo-typescript-sdk"
        self.sdk_page = (self.sdk_lab / "index.html").read_text()
        self.track2_capstone = ROOT / "13-workers-tasks-release"
        self.track2_capstone_page = (self.track2_capstone / "index.html").read_text()

    def test_current_bundles(self):
        labs = sorted(ROOT.glob("[0-9][0-9]-*"))
        self.assertEqual(len(labs), 14)
        for lab in labs:
            with self.subTest(lab=lab.name):
                verify_lab(lab)

    def test_abridged_markdown_refused(self):
        page = self.page.replace(
            "## Canonical authority and interface", "## Omitted interface", 1
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.lab, page)

    def test_executable_drift_refused(self):
        page = self.page.replace("let modulus = 37;", "let modulus = 38;", 1)
        with self.assertRaises(AssertionError):
            verify_lab(self.lab, page)

    def test_source_omission_refused(self):
        page = _replace_config(self.page, lambda cfg: cfg["sources"].pop())
        with self.assertRaises(AssertionError):
            verify_lab(self.lab, page)

    def test_false_graph_claim_refused(self):
        page = self.page.replace(
            "Resolved authority graph", "Invented Component graph", 1
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.lab, page)

    def test_false_component_count_refused(self):
        page = _replace_config(
            self.page,
            lambda cfg: cfg["harness"].__setitem__("component_count", 4),
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.lab, page)

    def test_stale_framework_version_refused(self):
        page = _replace_config(
            self.lab_page_for_version(),
            lambda cfg: cfg["harness"].__setitem__("framework_version", "1.3.1"),
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.track2_capstone, page)

    def lab_page_for_version(self) -> str:
        return self.track2_capstone_page

    def test_missing_dependency_edge_refused(self):
        page = _replace_config(
            self.capstone_page,
            lambda cfg: cfg["dependency_edges"].pop(),
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.capstone, page)

    def test_track2_cross_language_edge_tamper_refused(self):
        page = _replace_config(
            self.sdk_page,
            lambda cfg: cfg["dependency_edges"].pop(),
        )
        with self.assertRaises(AssertionError):
            verify_lab(self.sdk_lab, page)

    def test_locked_inputs_cannot_claim_current_source_under_old_graph(self):
        with tempfile.TemporaryDirectory() as directory:
            lab_root = Path(directory) / "labs"
            lab = lab_root / self.lab.name
            shutil.copytree(self.lab, lab)
            shutil.copytree(ROOT / "shared", lab_root / "shared")
            (lab_root / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts/build_labs.py", lab_root / "scripts")
            with patch("build_labs.ROOT", lab_root):
                page = build_page(lab)
                verify_lab(lab, page)
                for path in (
                    lab
                    / "project/litai/skills/specification-to-source/frontend-application/SKILL.md",
                    lab / "project/litai/workflows/sample-host.md",
                    lab / "project/litai/routing/sample-host.json",
                    lab
                    / "project/litai/components/frontend-application/grumpy-counter/component.md",
                ):
                    with self.subTest(path=path.name):
                        relative = path.relative_to(lab_root.parent).as_posix()
                        original = path.read_bytes()
                        altered = original + b"\n "
                        path.write_bytes(altered)
                        try:

                            def forge(cfg, rel=relative, raw=altered, name=path.name):
                                source = next(
                                    row for row in cfg["sources"] if row["path"] == rel
                                )
                                source["sha256"] = hashlib.sha256(raw).hexdigest()
                                source["content"] = raw.decode()
                                if name == "component.md":
                                    cfg["spec"] = source["content"]

                            forged = _replace_config(page, forge)
                            with self.assertRaisesRegex(
                                ValueError, "locked content drift"
                            ):
                                build_page(lab)
                            with self.assertRaisesRegex(
                                ValueError, "locked content drift"
                            ):
                                verify_lab(lab, forged)
                        finally:
                            path.write_bytes(original)
                self.assertEqual(build_page(lab), page)
                verify_lab(lab, page)

    def test_dependency_component_and_interface_drift_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            lab_root = Path(directory) / "labs"
            lab = lab_root / self.capstone.name
            shutil.copytree(self.capstone, lab)
            shutil.copytree(ROOT / "shared", lab_root / "shared")
            (lab_root / "scripts").mkdir()
            shutil.copy2(ROOT / "scripts/build_labs.py", lab_root / "scripts")
            with patch("build_labs.ROOT", lab_root):
                page = build_page(lab)
                verify_lab(lab, page)
                for path in (
                    lab / "project/litai/components/data/choir-score/component.md",
                    lab
                    / "project/litai/components/data/choir-score/interfaces/choir-score.md",
                ):
                    with self.subTest(path=path.name):
                        original = path.read_bytes()
                        path.write_bytes(original + b"\n ")
                        try:
                            with self.assertRaisesRegex(
                                ValueError, "locked content drift"
                            ):
                                build_page(lab)
                            with self.assertRaisesRegex(
                                ValueError, "locked content drift"
                            ):
                                verify_lab(lab, page)
                        finally:
                            path.write_bytes(original)
                self.assertEqual(build_page(lab), page)
                verify_lab(lab, page)

    def test_path_escape_refused(self):
        with self.assertRaises(ValueError):
            _project_file(self.lab / "project", "../lab.json")


if __name__ == "__main__":
    unittest.main()
