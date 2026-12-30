"""Smoke tests for the standalone real-time `_build/index.html` site (ADR 0091)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.html_site import (
    LIVE_SITE_ENV,
    notify_live_site_event,
    render_site,
)
from literate_ai.adapters.html_site_data import _compute_test_blast_counts
from literate_ai.adapters.html_staleness import _OPTIONAL_METADATA_FILES
from literate_ai.adapters.project_initialization import initialize_project
from literate_ai.cli.dispatch import main as cli_main
from literate_ai.contracts import RepositoryParentSelection
from literate_ai.evidence_ledger import open_run
from literate_ai.perf import PerformanceRecorder
from literate_ai.test_impact import TestPinCache as _TestPinCache


def _parse_jsonp(path: Path) -> tuple[str, dict]:
    raw = path.read_text(encoding="utf-8").strip()
    prefix = "window.__LITAI_SITE_PUSH__("
    assert raw.startswith(prefix), f"unexpected JSONP header in {path}"
    assert raw.endswith(");"), f"unexpected JSONP trailer in {path}"
    inner = raw[len(prefix) : -2]
    comma = inner.index(",")
    channel = json.loads(inner[:comma])
    payload = json.loads(inner[comma + 1 :])
    return channel, payload


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "LitAI Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "LitAI Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(
        [
            "git",
            *(("-c", "core.longpaths=true") if os.name == "nt" else ()),
            *args,
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _run_cli(argv: list[str], *, obj_dir: Path) -> tuple[int, dict]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    old_obj = os.environ.get("OBJ_DIR")
    os.environ["OBJ_DIR"] = str(obj_dir)
    try:
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = cli_main(["--json", *argv], stdout=stdout, stderr=stderr)
    finally:
        if old_obj is None:
            os.environ.pop("OBJ_DIR", None)
        else:
            os.environ["OBJ_DIR"] = old_obj
    raw = stdout.getvalue().strip() or stderr.getvalue().strip()
    for line in reversed(raw.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            payload = json.loads(stripped)
            if payload.get("ok") is True and "result" in payload:
                return code, payload["result"]
            return code, payload
    return code, {"raw": raw}


class HtmlSiteSmokeTests(unittest.TestCase):
    def test_blast_radius_counts_distinct_tests_through_import_cycles(self) -> None:
        imports = {
            "test_a": {"left", "right"},
            "test_b": {"right"},
            "left": {"right", "shared"},
            "right": {"left", "shared"},
            "unreachable": {"shared"},
        }
        self.assertEqual(
            _compute_test_blast_counts(imports, {"test_a", "test_b"}),
            {
                "test_a": 1,
                "test_b": 1,
                "left": 2,
                "right": 2,
                "shared": 2,
            },
        )

    def test_html_staleness_tracks_skill_mixins_manifest(self) -> None:
        self.assertIn(".literate/skill-mixins.json", _OPTIONAL_METADATA_FILES)

    def test_render_site_all_planes_mixins_modules_cache_runs_perf_and_live_updates(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        project = tmp_path / "demo-site-app"
        obj_dir = tmp_path / "obj"
        env_patch = {**os.environ, "OBJ_DIR": str(obj_dir)}
        env_patch.pop(LIVE_SITE_ENV, None)
        self.enterContext(patch.dict(os.environ, env_patch, clear=True))

        initialize_project(
            project,
            project_id="demo-site-app",
            parent_selection=RepositoryParentSelection.root(),
            bootstrap_tools=False,
        )

        # Create sample code modules + tests so blast-radius & module graph populate.
        (project / "src" / "demo").mkdir(parents=True)
        (project / "src" / "demo" / "__init__.py").write_text(
            "from demo.core import compute\n__all__ = ['compute']\n", encoding="utf-8"
        )
        (project / "src" / "demo" / "core.py").write_text(
            "def compute(x: int) -> int:\n    return x + 1\n", encoding="utf-8"
        )
        (project / "tests").mkdir(parents=True)
        for idx in range(4):
            (project / "tests" / f"test_case_{idx}.py").write_text(
                "from demo import compute\n\n"
                "def test_ok():\n    assert compute(1) == 2\n",
                encoding="utf-8",
            )

        # Attach a tracked external skill mixin (ADR 0090 / 1.5.3) with an override!
        skill_repo = tmp_path / "company-skills"
        (skill_repo / "skills" / "release-check").mkdir(parents=True)
        (skill_repo / "skills" / "release-check" / "SKILL.md").write_text(
            "---\nname: release-check\n"
            "description: Org release check.\n---\n\n# Release Check\n",
            encoding="utf-8",
        )
        _git(skill_repo, "init", "-b", "main")
        _git(skill_repo, "add", "-A")
        _git(skill_repo, "commit", "-m", "init mixin")

        code, add_res = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{skill_repo.as_uri()}#main",
                "--project",
                str(project),
                "--id",
                "org-skills",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, add_res)

        # Seed TestPinCache, an evidence-ledger run, and a PerformanceSpan.
        pin_cache = _TestPinCache(obj_dir / "cache" / "test-pins.json")
        pin_cache.record_pass(
            "tests/test_case_0.py", "sha256:" + "a" * 64, duration_s=0.42
        )
        pin_cache.save()

        ev_run = open_run(project, operation="release.check")
        self.assertIsNotNone(ev_run)
        assert ev_run is not None
        with ev_run.node("gate/tests", operation="pytest") as node:
            node.finish(0)
        ev_run.close("passed")

        recorder = PerformanceRecorder(build_root=obj_dir)
        with recorder.span("cli.test", target_kind="command", target_id="demo"):
            pass

        # Render standalone site via CLI `litai render site`.
        code, res = _run_cli(
            ["render", "site", "--project", str(project)],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, res)
        self.assertEqual(res["status"], "rendered")
        index_path = obj_dir / "index.html"
        self.assertTrue(index_path.is_file())
        self.assertTrue((obj_dir / "site" / "app.css").is_file())
        self.assertTrue((obj_dir / "site" / "app.js").is_file())
        # Zero external CDN links in index.html (100% standalone file:// app).
        html_text = index_path.read_text(encoding="utf-8")
        self.assertNotIn("https://cdn.", html_text)
        self.assertIn('src="site/data/state.js"', html_text)

        # Verify all 7 JSONP shards parse cleanly and include every object plane!
        data_dir = obj_dir / "site" / "data"
        ch_state, state = _parse_jsonp(data_dir / "state.js")
        self.assertEqual(ch_state, "state")
        self.assertEqual(state["project_id"], "demo-site-app")
        seq_initial = state["seq"]

        ch_auth, auth = _parse_jsonp(data_dir / "authority.js")
        self.assertEqual(ch_auth, "authority")
        self.assertEqual(auth["summary"]["mixin_count"], 1)
        self.assertTrue(auth["excerpts"])
        self.assertTrue(any(n["id"] == "mixin:org-skills" for n in auth["nodes"]))
        self.assertTrue(any(e["kind"] == "mixin-provides" for e in auth["edges"]))

        ch_mods, mods = _parse_jsonp(data_dir / "modules.js")
        self.assertEqual(ch_mods, "modules")
        self.assertEqual(mods["summary"]["indexed_test_modules"], 4)
        self.assertTrue(
            any(
                h["path"] == "src/demo/core.py" and h["test_blast_count"] == 4
                for h in mods["hotspots"]
            )
        )

        ch_cache, cache = _parse_jsonp(data_dir / "cache.js")
        self.assertEqual(ch_cache, "cache")
        self.assertEqual(cache["test_pin_cache"]["cached_count"], 1)
        self.assertEqual(
            cache["test_pin_cache"]["entries"][0]["test_module"],
            "tests/test_case_0.py",
        )

        ch_runs, runs = _parse_jsonp(data_dir / "runs.js")
        self.assertEqual(ch_runs, "runs")
        self.assertGreaterEqual(runs["summary"]["total_runs"], 1)
        self.assertTrue(any(r["operation"] == "release.check" for r in runs["runs"]))

        ch_perf, perf = _parse_jsonp(data_dir / "perf.js")
        self.assertEqual(ch_perf, "perf")
        self.assertGreaterEqual(perf["summary"]["span_count"], 1)
        # High blast-radius hotspot (`src/demo/core.py` -> 100%) surfaces as bottleneck.
        self.assertTrue(
            any(
                b["category"] == "test-impact-fanout" and "core.py" in b["title"]
                for b in perf["bottlenecks"]
            )
        )

        # Verify REAL-TIME mutation hooks update shards atomically!
        # 1. PerformanceRecorder span write triggers live perf + events + state bump.
        with recorder.span("build.wheel", target_kind="artifact", target_id="demo"):
            pass
        _, state_after_perf = _parse_jsonp(data_dir / "state.js")
        self.assertGreater(state_after_perf["seq"], seq_initial)
        _, perf_after = _parse_jsonp(data_dir / "perf.js")
        self.assertTrue(
            any(s["stage"] == "build.wheel" for s in perf_after["stage_stats"])
        )
        self.assertTrue(
            any(
                b["category"] == "test-impact-fanout" for b in perf_after["bottlenecks"]
            )
        )

        # 2. TestPinCache.save() triggers live cache + state bump.
        seq_before_cache = state_after_perf["seq"]
        pin_cache.record_pass(
            "tests/test_case_1.py", "sha256:" + "b" * 64, duration_s=0.11
        )
        pin_cache.save()
        _, state_after_cache = _parse_jsonp(data_dir / "state.js")
        self.assertGreater(state_after_cache["seq"], seq_before_cache)
        _, cache_after = _parse_jsonp(data_dir / "cache.js")
        self.assertEqual(cache_after["test_pin_cache"]["cached_count"], 2)
        self.assertEqual(cache_after["verification"], cache["verification"])

        with ev_run.node("gate/extra", operation="pytest"):
            _, live_runs = _parse_jsonp(data_dir / "runs.js")
            self.assertTrue(
                any(
                    node["path"] == "gate/extra" and node["state"] == "running"
                    for run in live_runs["runs"]
                    for node in run["nodes"]
                )
            )

        # 3. Normal CLI command emits live cli.start + cli.finish mutation events!
        seq_before_cli = state_after_cache["seq"]
        code, _ = _run_cli(
            ["skills", "mixin", "list", "--project", str(project)],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0)
        _, state_after_cli = _parse_jsonp(data_dir / "state.js")
        self.assertGreater(state_after_cli["seq"], seq_before_cli)
        _, ev_after = _parse_jsonp(data_dir / "events.js")
        self.assertTrue(any(e["kind"] == "cli.finish" for e in ev_after["events"]))
        _, auth_after = _parse_jsonp(data_dir / "authority.js")
        self.assertEqual(auth_after["excerpts"], auth["excerpts"])

        # 4. LITAI_LIVE_SITE=0 disables live mutation cleanly.
        os.environ[LIVE_SITE_ENV] = "0"
        self.assertFalse(
            notify_live_site_event(obj_dir, kind="test", summary="suppressed")
        )

    def test_render_site_refuses_symlink_output_root(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        project = tmp_path / "proj"
        initialize_project(
            project,
            project_id="proj",
            parent_selection=RepositoryParentSelection.root(),
            bootstrap_tools=False,
        )
        real_dir = tmp_path / "real"
        real_dir.mkdir()
        link_dir = tmp_path / "link-out"
        try:
            link_dir.symlink_to(real_dir, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "symlink"):
            render_site(project, output_dir=link_dir)


if __name__ == "__main__":
    unittest.main()
