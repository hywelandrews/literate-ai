"""Real subprocess coverage for checkpointed module scheduling and repair."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.project_lifecycle_driver import (
    lifecycle_driver_implementation_identity,
)
from literate_ai.evidence_ledger import open_run
from literate_ai.evidence_timing import summarize_module_timing
from literate_ai.parallel_unittest_timing import FILENAME, read_module_timing
from literate_ai.parallel_unittests import available_workers
from literate_ai.projects import LoadedProject, ProjectConfigurationStore

SOURCE = Path(__file__).resolve().parents[2] / "src"


class ParallelUnittestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.environment = dict(os.environ, PYTHONPATH=str(SOURCE))
        self.state = self.root / "state.json"
        self.report = self.root / "report.json"

    def module(self, name: str, source: str) -> None:
        (self.root / f"test_{name}.py").write_text(
            textwrap.dedent(source), encoding="utf-8"
        )

    def run_suite(
        self,
        workers: int = 2,
        timeout: float = 20,
        extra: tuple[str, ...] = (),
        timing_write_failure: bool = False,
        scratch_cleanup: str | None = None,
        before_runner: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        entry = ["-m", "literate_ai.test_checkpointing"]
        if timing_write_failure:
            entry = [
                "-c",
                "import runpy; from unittest.mock import patch; "
                "patch('literate_ai.parallel_unittest_timing.MAX_RECORD_BYTES', "
                "1).start(); "
                "runpy.run_module('literate_ai.test_checkpointing', "
                "run_name='__main__')",
            ]
        if scratch_cleanup is not None:
            entry = [
                "-c",
                "import runpy, time\n"
                "from pathlib import Path\n"
                "import literate_ai.parallel_unittests as runner\n"
                "original = runner.shutil.rmtree\n"
                "def cleanup(path, *args, **kwargs):\n"
                "    if Path(path).name.startswith('litai-pt-'):\n"
                + (
                    "        raise OSError('controlled scratch cleanup failure')\n"
                    if scratch_cleanup == "failure"
                    else "        time.sleep(0.35)\n"
                )
                + "    return original(path, *args, **kwargs)\n"
                "runner.shutil.rmtree = cleanup\n"
                "runpy.run_module('literate_ai.test_checkpointing', "
                "run_name='__main__')",
            ]
        if before_runner is not None:
            entry = [
                "-c",
                "import runpy\n"
                + textwrap.dedent(before_runner)
                + "\nrunpy.run_module('literate_ai.test_checkpointing', "
                "run_name='__main__')",
            ]
        return subprocess.run(
            [
                sys.executable,
                *entry,
                "python",
                "--state",
                str(self.state),
                "--start-directory",
                ".",
                "--report",
                str(self.report),
                "--workers",
                str(workers),
                "--worker-timeout",
                str(timeout),
                *extra,
            ],
            cwd=self.root,
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_timing_observes_barriers_crash_and_cancellation_without_owning_results(
        self,
    ):
        for name, other in (("a", "b"), ("b", "a")):
            self.module(
                name,
                f'''
                import time, unittest
                from pathlib import Path
                class Tests(unittest.TestCase):
                    def test_overlap(self):
                        Path("{name}.ready").touch()
                        deadline = time.monotonic() + 20
                        while not Path("{other}.ready").exists():
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(.01)
                    @classmethod
                    def tearDownClass(cls):
                        Path("{name}.finished").touch()
            ''',
            )
        self.module(
            "c",
            """
            import unittest
            from pathlib import Path
            LITAI_TEST_SERIAL = True
            class Tests(unittest.TestCase):
                def test_barrier(self):
                    self.assertTrue(Path("a.finished").exists())
                    self.assertTrue(Path("b.finished").exists())
                    self.assertFalse(Path("e.ready").exists())
        """,
        )
        self.module(
            "d",
            """
            import os, time, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_crash(self):
                    deadline = time.monotonic() + 20
                    while not Path("e.ready").exists():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                    os._exit(23)
        """,
        )
        self.module(
            "e",
            """
            import time, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_cancelled(self):
                    Path("e.ready").touch()
                    time.sleep(30)
        """,
        )
        self.module(
            "f",
            """
            import unittest
            from pathlib import Path
            LITAI_TEST_SERIAL = True
            class Tests(unittest.TestCase):
                def test_never_started(self):
                    Path("f.started").touch()
        """,
        )
        completed = self.run_suite()
        self.assertEqual(completed.returncode, 1, completed.stderr)
        report = json.loads(self.report.read_text())
        artifacts = list(self.root.rglob(FILENAME))
        self.assertEqual(len(artifacts), 1)
        path = artifacts[0]
        records, issues, size = read_module_timing(
            path.parent.resolve(), path.parent.name
        )
        self.assertEqual(issues, [])
        summary = summarize_module_timing(records, invocation=path.parent.name)
        self.assertEqual(summary["issues"], [])
        self.assertEqual(summary["coverage"], "complete")
        self.assertEqual(summary["selected_modules"], 6)
        self.assertEqual(summary["observed_peak_module_overlap"], 2)
        rows = {row["module"]: row for row in summary["modules"]}
        offsets = {name: row["offsets_seconds"] for name, row in rows.items()}
        for name in ("test_a", "test_b"):
            self.assertLessEqual(
                offsets[name]["cleanup_complete"], offsets["test_c"]["setup_begin"]
            )
        for name in ("test_d", "test_e"):
            self.assertLessEqual(
                offsets["test_c"]["cleanup_complete"], offsets[name]["setup_begin"]
            )
        self.assertEqual(rows["test_d"]["disposition"], "worker-error")
        self.assertEqual(rows["test_e"]["disposition"], "peer-cancelled")
        self.assertEqual(rows["test_f"]["disposition"], "not-started-after-failure")
        self.assertIsNone(rows["test_f"]["elapsed_seconds"])
        self.assertFalse((self.root / "f.started").exists())
        self.assertLess(len(records), 64)
        self.assertLess(size, 64 * 8192)
        for name in ("a.ready", "b.ready", "a.finished", "b.finished", "e.ready"):
            (self.root / name).unlink()
        self.state.unlink()
        self.report.unlink()
        failed_diagnostics = self.run_suite(timing_write_failure=True)
        self.assertEqual(failed_diagnostics.returncode, completed.returncode)
        self.assertEqual(failed_diagnostics.stderr.count("module timing incomplete"), 1)
        repeated_report = json.loads(self.report.read_text())
        self.assertEqual(repeated_report["summary"], report["summary"])
        self.assertEqual(repeated_report["outcomes"], report["outcomes"])

    def test_worker_count_validation(self) -> None:
        for invalid in (0, -1, True, "2.5", "01", "invalid"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                available_workers(invalid)
        self.assertEqual(available_workers("3"), 3)
        self.assertGreaterEqual(available_workers("auto"), 1)

    def test_spawn_return_timing_is_sampled_before_bind_and_written_after_it(self):
        self.module(
            "one",
            """
            import unittest
            class Tests(unittest.TestCase):
                def test_pass(self):
                    self.assertTrue(True)
        """,
        )
        completed = self.run_suite(
            before_runner="""
            import json, time
            from pathlib import Path
            from literate_ai.adapters._processes import ProcessTreeOwnership
            from literate_ai.parallel_unittest_timing import ModuleTiming
            original_bind = ProcessTreeOwnership.bind
            original_emit = ModuleTiming.emit
            observations = {}
            def bind(owner, pid):
                observations["bind_started_ns"] = time.monotonic_ns()
                original_bind(owner, pid)
                observations["bind_finished_ns"] = time.monotonic_ns()
            def emit(writer, kind, **values):
                if kind == "spawn_returned":
                    offset = values.get("offset_ns")
                    Path("bind-observation.json").write_text(json.dumps({
                        "bound_before_diagnostic": "bind_finished_ns" in observations,
                        "sample_precedes_bind": (isinstance(offset, int)
                            and offset + writer.origin
                                <= observations["bind_started_ns"]),
                    }))
                original_emit(writer, kind, **values)
            ProcessTreeOwnership.bind = bind
            ModuleTiming.emit = emit
        """
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            json.loads((self.root / "bind-observation.json").read_text()),
            {"bound_before_diagnostic": True, "sample_precedes_bind": True},
        )

    def test_timing_includes_scratch_cleanup_and_keeps_failed_deletion_open(self):
        self.module(
            "one",
            """
            import unittest
            class Tests(unittest.TestCase):
                def test_pass(self):
                    self.assertTrue(True)
        """,
        )
        for mode in ("delay", "failure"):
            with self.subTest(mode=mode):
                before = set(self.root.rglob(FILENAME))
                self.state.unlink(missing_ok=True)
                completed = self.run_suite(scratch_cleanup=mode)
                paths = set(self.root.rglob(FILENAME)) - before
                self.assertEqual(len(paths), 1)
                path = paths.pop()
                request = json.loads((path.parent / "0/request.json").read_text())
                self.addCleanup(shutil.rmtree, request["scratch"], ignore_errors=True)
                records, issues, _ = read_module_timing(
                    path.parent.resolve(), path.parent.name
                )
                self.assertEqual(issues, [])
                result = summarize_module_timing(records, invocation=path.parent.name)
                row = result["modules"][0]
                if mode == "delay":
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertEqual(result["coverage"], "complete")
                    self.assertGreaterEqual(row["scratch_cleanup_seconds"], 0.3)
                    self.assertGreaterEqual(row["cleanup_seconds"], 0.3)
                    self.assertEqual(row["scratch_disposition"], "removed")
                    self.assertEqual(
                        row["elapsed_seconds"],
                        row["offsets_seconds"]["scratch_removed"]
                        - row["offsets_seconds"]["setup_begin"],
                    )
                else:
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn("unclosed_invocation", result["issues"])
                    self.assertIsNone(row["elapsed_seconds"])
                    self.assertIsNone(row["cleanup_seconds"])
                    self.assertEqual(row["scratch_disposition"], "unknown")

    def test_timing_registers_once_with_the_owning_evidence_run(self):
        from literate_ai.parallel_unittest_timing import ROLE, registered_module_timings

        self.module(
            "one",
            """
            import unittest
            class Tests(unittest.TestCase):
                def test_pass(self):
                    self.assertTrue(True)
        """,
        )
        with patch.dict(os.environ, {"OBJ_DIR": str(self.root / "objects")}):
            evidence = open_run(self.root, operation="timing-control")
            self.assertIsNotNone(evidence)
            self.environment["OBJ_DIR"] = str(self.root / "objects")
            self.environment["LITAI_EVIDENCE_RUN"] = str(evidence.root)
            completed = self.run_suite()
            self.assertEqual(completed.returncode, 0, completed.stderr)
            index = evidence.reduced()
            pointers = [
                output
                for node in index["nodes"]
                for output in node["outputs"]
                if output["role"] == ROLE
            ]
            self.assertEqual(len(pointers), 1)
            result = registered_module_timings(index, evidence.root)
            self.assertEqual(result["issues"], [])
            self.assertEqual(len(result["invocations"]), 1)
            self.assertEqual(result["invocations"][0]["coverage"], "complete")
            self.assertEqual(result["invocations"][0]["selected_modules"], 1)
            # CI uploads only the evidence directory. Reopen that exact archive
            # after removing the original evidence and private worker spool.
            archive = shutil.make_archive(
                str(self.root / "evidence-export"),
                "zip",
                root_dir=evidence.root.parent,
            )
            shutil.rmtree(evidence.root.parent)
            shutil.rmtree(self.root / "workers")
            downloaded = (self.root / "downloaded").resolve()
            shutil.unpack_archive(archive, downloaded)
            relocated = downloaded / evidence.root.name
            exported_index = json.loads((relocated / "index.json").read_bytes())
            exported = registered_module_timings(exported_index, relocated)
            self.assertEqual(exported, result)
            self.assertFalse(Path(pointers[0]["path"]).is_absolute())

    def test_modules_overlap_with_private_directories(self) -> None:
        for name, other in (("a", "b"), ("b", "a")):
            self.module(
                name,
                f'''
                import os, tempfile, time, unittest
                from pathlib import Path
                class Tests(unittest.TestCase):
                    def test_overlap(self):
                        Path("{name}.ready").write_text("ready")
                        deadline = time.monotonic() + 20
                        while not Path("{other}.ready").exists():
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(.01)
                        temporary = Path(tempfile.gettempdir())
                        self.assertEqual(temporary, Path(os.environ["TMPDIR"]))
                        self.assertNotEqual(temporary, Path(os.environ["OBJ_DIR"]))
                        self.assertFalse(temporary.is_relative_to(Path.cwd()))
                        self.assertTrue(Path(os.environ["LITAI_CONFIG_DIR"]).is_dir())
                        paths = str(temporary) + "\\n" + os.environ["OBJ_DIR"]
                        Path("{name}.paths").write_text(paths)
            ''',
            )
        result = self.run_suite()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(
            (self.root / "a.paths").read_text(), (self.root / "b.paths").read_text()
        )
        report = json.loads(self.report.read_text())
        self.assertEqual(report["summary"]["passed"], 2)

    def test_serial_module_is_an_exclusive_barrier(self) -> None:
        for name in ("a", "b", "c"):
            self.module(
                name,
                f'''
                import time, unittest
                from pathlib import Path
                LITAI_TEST_SERIAL = {name == "b"}
                class Tests(unittest.TestCase):
                    def test_exclusive(self):
                        if "{name}" == "b":
                            self.assertTrue(Path("a.finished").exists())
                            self.assertFalse(Path("c.started").exists())
                        Path("{name}.started").touch()
                        time.sleep(.05)
                        Path("{name}.finished").touch()
            ''',
            )
        result = self.run_suite()
        self.assertEqual(result.returncode, 0, result.stderr)

    def _declare_checkpoint_authority(self) -> None:
        source = ProjectConfigurationStore(SOURCE.parent).read().definition
        (self.root / "driver.py").write_text("# Immutable fixture driver authority.\n")
        (self.root / "SKILL.md").write_text(
            "---\nname: checkpoint-fixture\n"
            "description: Exercise parallel checkpoints.\n---\n"
        )
        (self.root / "docs").mkdir()
        driver = replace(source.lifecycle_driver, implementation_paths=("driver.py",))
        definition = replace(
            source,
            project_id="checkpoint-fixture",
            agent_skill="SKILL.md",
            component_roots=(),
            flavor_roots=(),
            skill_roots=(),
            workflow_roots=(),
            routing_roots=(),
            mcp_roots=(),
            documentation_roots=("docs",),
            test_receipt=None,
            test_receipt_policy=None,
            default_flavor_selectors=(),
            component_flavor_selectors={},
            lifecycle_driver=driver,
        )
        identity = lifecycle_driver_implementation_identity(
            LoadedProject(self.root.resolve(), definition), driver
        )
        ProjectConfigurationStore(self.root).create(
            replace(
                definition,
                lifecycle_driver=replace(driver, implementation_identity=identity),
            )
        )

    def test_fail_fast_and_repair_out_of_order(self) -> None:
        base = self.root
        for declared in (True, False):
            with self.subTest(declared_authority=declared):
                self.root = base / ("declared" if declared else "unmanaged")
                self.root.mkdir()
                self.state, self.report = (
                    self.root / "state.json",
                    self.root / "report.json",
                )
                if declared:
                    self._declare_checkpoint_authority()
                self._repair_out_of_order(declared)

    def test_delayed_worker_startup_keeps_repair_counts(self) -> None:
        self._repair_out_of_order(False, startup_delay=1.0)

    def _repair_out_of_order(
        self, declared: bool, *, startup_delay: float = 0.0
    ) -> None:
        self.module(
            "a",
            """
            import time, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_a_pass(self):
                    with Path("a.executions").open("a") as log:
                        log.write("a\\n")
                def test_repair(self):
                    import json
                    deadline = time.monotonic() + 10
                    expected = {"test_b.Tests.test_fast", "test_b.Tests.test_skip"}
                    while True:
                        try:
                            completed = json.loads(Path("state.json").read_text())
                        except (
                            FileNotFoundError,
                            PermissionError,
                            json.JSONDecodeError,
                        ):
                            completed = {}
                        if expected.issubset(completed.get("completion_order", ())):
                            break
                        self.assertLess(
                            time.monotonic(),
                            deadline,
                            "module B was not checkpointed before failure",
                        )
                        time.sleep(.01)
                    self.assertTrue(Path("fixed").exists())
        """,
        )
        self.module(
            "b",
            """
            import unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_fast(self):
                    with Path("executions").open("a") as log:
                        log.write("b\\n")
                @unittest.skip("intentional repair skip")
                def test_skip(self): pass
        """,
        )
        if startup_delay:
            module = self.root / "test_b.py"
            module.write_text(
                f"import time\ntime.sleep({startup_delay})\n" + module.read_text(),
                encoding="utf-8",
            )
        first = self.run_suite()
        self.assertEqual(first.returncode, 1, first.stderr)
        (self.root / "fixed").touch()
        repair = self.run_suite()
        self.assertEqual(repair.returncode, 2 if declared else 0, repair.stderr)
        executions = 1 if declared else 2
        self.assertEqual((self.root / "a.executions").read_text(), "a\n" * executions)
        self.assertEqual(json.loads(self.report.read_text())["summary"]["skipped"], 1)
        self.assertEqual((self.root / "executions").read_text(), "b\n" * executions)
        fresh = self.run_suite()
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertEqual(
            (self.root / "executions").read_text(), "b\n" * (executions + 1)
        )

    def test_worker_crash_is_nonpassing_and_does_not_reuse_partial_module(self) -> None:
        self.module(
            "a",
            """
            import os, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_a_pass(self):
                    with Path("executions").open("a") as log:
                        log.write("a\\n")
                def test_b_crash(self):
                    if Path("fail-before-crash").exists():
                        self.addCleanup(lambda: os._exit(7))
                        self.fail("body failed before cleanup crashed")
                    if not Path("fixed").exists():
                        os._exit(7)
        """,
        )
        result = self.run_suite()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("without a complete report", result.stderr)
        failed = json.loads(self.report.read_text())["outcomes"]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0]["test_key"].endswith("test_b_crash"))
        (self.root / "fixed").touch()
        result = self.run_suite()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "executions").read_text(), "a\na\n")
        (self.root / "fail-before-crash").touch()
        result = self.run_suite()
        self.assertEqual(result.returncode, 1, result.stderr)
        failed = json.loads(self.report.read_text())["outcomes"]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0]["test_key"].endswith("test_b_crash"))

    def test_deadline_is_nonpassing(self) -> None:
        self.module(
            "a",
            """
            import time, unittest
            class Tests(unittest.TestCase):
                def test_hang(self):
                    time.sleep(30)
        """,
        )
        result = self.run_suite(timeout=0.3)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("finite deadline", result.stderr)

    def test_subtest_failure_is_in_checkpoint_report(self) -> None:
        self.module(
            "a",
            """
            import unittest
            class Tests(unittest.TestCase):
                def test_subtest(self):
                    with self.subTest(value=1):
                        self.fail("subtest failure")
        """,
        )
        result = self.run_suite()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("(value=1)", result.stderr)
        self.assertEqual(json.loads(self.report.read_text())["summary"]["failed"], 1)

    def test_fail_fast_stops_owned_descendants_and_pending_dispatch(self) -> None:
        self.module(
            "a",
            """
            import time, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_fail(self):
                    deadline = time.monotonic() + 20
                    while not Path("heartbeat").exists():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                    self.fail("stop all workers")
        """,
        )
        self.module(
            "b",
            """
            import subprocess, sys, time, unittest
            class Tests(unittest.TestCase):
                def test_child(self):
                    code = ("import time; from pathlib import Path; "
                            "p=Path('heartbeat'); "
                            "exec('while True: "
                            "p.write_text(str(time.time_ns())); time.sleep(.02)')")
                    subprocess.Popen([sys.executable, "-c", code])
                    time.sleep(30)
        """,
        )
        self.module(
            "c",
            """
            import unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_pending(self): Path("unexpected-dispatch").touch()
        """,
        )
        result = self.run_suite()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse((self.root / "unexpected-dispatch").exists())
        heartbeat = self.root / "heartbeat"
        self.assertTrue(heartbeat.exists(), result.stderr)
        before = heartbeat.read_text()
        time.sleep(0.15)
        self.assertEqual(heartbeat.read_text(), before)

    def test_malformed_worker_events_fail_closed(self) -> None:
        self.module(
            "a",
            """
            import os, sys, unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_corrupt(self):
                    events = Path(sys.argv[1]).parent / "events.jsonl"
                    with events.open("a") as stream:
                        stream.write('{"schema":"wrong"}\\n')
                    os._exit(0)
        """,
        )
        result = self.run_suite()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("invalid worker event schema", result.stderr)
        self.assertEqual(json.loads(self.report.read_text())["summary"]["failed"], 1)

    def test_duplicate_instance_occurrences_are_counted_in_both_modes(self) -> None:
        self.module(
            "duplicates",
            """
            import unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_case(self):
                    with Path("executions").open("a") as stream:
                        stream.write("once\\n")
        """,
        )
        observed = []
        for workers in (1, 2):
            self.state.unlink(missing_ok=True)
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"""
import io, unittest
from pathlib import Path
from literate_ai.test_checkpointing import run_unittest_suite
from test_duplicates import Tests
test = Tests('test_case')
raise SystemExit(run_unittest_suite(unittest.TestSuite([test, test]),
    state_path=Path('state.json'), stream=io.StringIO(),
    report_path=Path('report.json'), workers={workers}))
""",
                ],
                cwd=self.root,
                env=self.environment,
                text=True,
                capture_output=True,
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(self.report.read_text())
            observed.append((report["summary"], report["outcomes"]))
        self.assertEqual(observed[0], observed[1])
        self.assertEqual(observed[0][0]["passed"], 2)
        self.assertEqual(
            (self.root / "executions").read_text(), "once\nonce\nonce\nonce\n"
        )

    def test_known_failures_context_and_release_evidence_keep_their_semantics(
        self,
    ) -> None:
        base = self.root
        for declared in (True, False):
            with self.subTest(declared_authority=declared):
                self.root = base / ("declared" if declared else "unmanaged")
                self.root.mkdir()
                self.state, self.report = (
                    self.root / "state.json",
                    self.root / "report.json",
                )
                if declared:
                    self._declare_checkpoint_authority()
                self._known_failure_semantics(declared)

    def _known_failure_semantics(self, declared: bool) -> None:
        from literate_ai.contracts.identity import ContentIdentity, canonical_identity
        from literate_ai.contracts.known_test_failures import (
            KnownTestFailureAnnotation,
            KnownTestFailureCause,
            KnownTestFailurePolicy,
        )
        from literate_ai.known_failure_checkpoints import annotate_known_failure

        self.module(
            "a",
            """
            import unittest
            from pathlib import Path
            class Tests(unittest.TestCase):
                def test_case(self):
                    with Path("executions").open("a") as stream:
                        stream.write("once\\n")
                    self.assertTrue(Path("fixed").exists())
        """,
        )
        context = canonical_identity({"worker": "a"})
        arguments = ("--context-identity", context.uri)
        result = self.run_suite(extra=arguments)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(self.report.read_text())
        annotate_known_failure(
            self.state,
            "python-unittest",
            KnownTestFailureAnnotation(
                pin_identity=ContentIdentity.from_dict(report["pin_identity"]),
                test_key=report["outcomes"][0]["test_key"],
                cause=KnownTestFailureCause.AUTHENTICATION_REQUIRED,
                context_identity=context,
                universal_authority=None,
                failure_identity=ContentIdentity.from_dict(
                    report["outcomes"][0]["failure_identity"]
                ),
                evidence_run_identity=canonical_identity({"evidence": "observed"}),
                evidence_node_id="n1",
                reason="Fixture requires an external acknowledgement",
                policy=KnownTestFailurePolicy.MANUAL_REVALIDATION,
            ),
        )
        result = self.run_suite(extra=arguments)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(
            json.loads(self.report.read_text())["summary"]["known_failed"],
            1 if declared else 0,
        )
        self.assertEqual(
            (self.root / "executions").read_text(), "once\n" * (1 if declared else 2)
        )
        result = self.run_suite(
            extra=("--context-identity", canonical_identity({"worker": "b"}).uri)
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(
            json.loads(self.report.read_text())["summary"]["known_failed"], 0
        )
        (self.root / "fixed").touch()
        result = self.run_suite(extra=(*arguments, "--release-evidence"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.report.read_text())["summary"]["passed"], 1)
        self.assertEqual(
            (self.root / "executions").read_text(), "once\n" * (3 if declared else 4)
        )

    def test_windows_gate_exposes_parallel_fail_fast_and_serial_debugging(self) -> None:
        from scripts import windows_release_gate as gate

        for workers, expected in (("auto", "auto"), ("3", "3"), ("1", "0")):
            with (
                self.subTest(workers=workers),
                patch.object(gate, "_windows", return_value=False),
                patch.object(gate, "_template_commands", return_value=[]),
                patch.object(
                    gate, "_environment_python", return_value=Path(sys.executable)
                ),
                patch.object(gate, "_run") as execute,
            ):
                self.assertEqual(
                    gate.main(["--only", "tests", "--test-workers", workers]), 0
                )
                argv = execute.call_args.args[0]
                self.assertEqual(argv[argv.index("-n") + 1], expected)
                self.assertIn("--dist=loadfile", argv)
                self.assertIn("--maxfail=1", argv)
                self.assertTrue(any(item.startswith("--junitxml=") for item in argv))
        with patch.object(gate, "_run") as execute, self.assertRaises(SystemExit):
            gate.main(["--only", "tests", "--test-workers", "0"])
        execute.assert_not_called()

    def test_busy_result_stream_does_not_starve_a_reported_failure(self) -> None:
        from literate_ai.parallel_unittests import ParallelSuite

        names = ["fair_a_" + uuid.uuid4().hex[:8], "fair_b_" + uuid.uuid4().hex[:8]]
        self.module(
            names[0],
            """
            import unittest
            from pathlib import Path
            class Cases(unittest.TestCase):
                @classmethod
                def tearDownClass(cls): Path("all-passes-reported").touch()
            def succeed(self): pass
            for index in range(100):
                setattr(Cases, f"test_{index:03d}", succeed)
        """,
        )
        self.module(
            names[1],
            """
            import time, unittest
            from pathlib import Path
            class Cases(unittest.TestCase):
                def test_failure(self):
                    deadline = time.monotonic() + 20
                    while not Path("recording-started").exists():
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.001)
                    self.fail("fail fast")
                def tearDown(self):
                    # addFailure has flushed the worker event before teardown.
                    Path("failure-reported").touch()
        """,
        )
        tests = []
        for name in names:
            module_name = "test_" + name
            specification = importlib.util.spec_from_file_location(
                module_name, self.root / (module_name + ".py")
            )
            module = importlib.util.module_from_spec(specification)
            sys.modules[module_name] = module
            self.addCleanup(sys.modules.pop, module_name, None)
            specification.loader.exec_module(module)
            tests.extend(unittest.defaultTestLoader.loadTestsFromTestCase(module.Cases))
        passed = []
        observed_at_failure = []

        def record(index, event):
            if index == 0:
                (self.root / "recording-started").touch()
                deadline = time.monotonic() + 20
                while not all(
                    (self.root / name).exists()
                    for name in ("failure-reported", "all-passes-reported")
                ):
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.001)
            if event["status"] == "passed":
                passed.append(index)
            else:
                observed_at_failure.append(len(passed))

        suite = ParallelSuite(
            tests,
            root=self.root,
            directory=self.root / "logs",
            workers=2,
            stream=io.StringIO(),
            verbosity=0,
            outcome=record,
            invalidate=lambda _indices: None,
        )
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        self.assertEqual(len(result.failures), 1)
        self.assertIn("AssertionError: fail fast", result.failures[0][1])
        self.assertEqual(result.errors, [])
        self.assertEqual(len(observed_at_failure), 1)
        self.assertLessEqual(observed_at_failure[0], 8)
        self.assertEqual(passed, list(range(100)))

    def test_serial_parallel_outcome_parity(self) -> None:
        fixtures = {
            "success": """
                class Tests(unittest.TestCase):
                    def test_pass(self): pass
                    @unittest.skip("intentional")
                    def test_skip(self): pass
                    @unittest.expectedFailure
                    def test_xfail(self): self.fail("expected")
                    def test_subskip(self):
                        with self.subTest(part=1): self.skipTest("part")
            """,
            "setup_skip": """
                class Tests(unittest.TestCase):
                    @classmethod
                    def setUpClass(cls): raise unittest.SkipTest("class skip")
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "module_skip": """
                def setUpModule(): raise unittest.SkipTest("module skip")
                class Tests(unittest.TestCase):
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "setup_error": """
                class Tests(unittest.TestCase):
                    @classmethod
                    def setUpClass(cls): raise RuntimeError("setup")
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "class_teardown_skip": """
                class Tests(unittest.TestCase):
                    @classmethod
                    def tearDownClass(cls): raise unittest.SkipTest("teardown skip")
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "module_teardown_skip": """
                def tearDownModule(): raise unittest.SkipTest("module teardown skip")
                class Tests(unittest.TestCase):
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "failure_and_class_teardown_skip": """
                class Tests(unittest.TestCase):
                    @classmethod
                    def tearDownClass(cls): raise unittest.SkipTest("teardown skip")
                    def test_a(self): self.fail("body")
                    def test_b(self): pass
            """,
            "teardown_error": """
                class Tests(unittest.TestCase):
                    @classmethod
                    def tearDownClass(cls): raise RuntimeError("teardown")
                    def test_a(self): pass
                    def test_b(self): pass
            """,
            "subtest_failure": """
                class Tests(unittest.TestCase):
                    def test_a(self):
                        with self.subTest(part=1): self.fail("subtest")
            """,
            "failure_and_teardown_error": """
                class Tests(unittest.TestCase):
                    def tearDown(self): raise RuntimeError("teardown")
                    def test_a(self): self.fail("body")
            """,
            "failure_and_teardown_skip": """
                class Tests(unittest.TestCase):
                    def tearDown(self): self.skipTest("teardown skip")
                    def test_a(self): self.fail("body")
            """,
            "multiple_cleanup_errors": """
                class Tests(unittest.TestCase):
                    def test_a(self):
                        self.addCleanup(lambda: self.fail("cleanup one"))
                        self.addCleanup(lambda: self.fail("cleanup two"))
            """,
            "unexpected_success": """
                class Tests(unittest.TestCase):
                    @unittest.expectedFailure
                    def test_a(self): pass
            """,
        }
        for name, source in fixtures.items():
            with self.subTest(fixture=name):
                self.module("parity", "import unittest\n" + textwrap.dedent(source))
                observed = []
                for workers in (1, 2):
                    self.state.unlink(missing_ok=True)
                    result = self.run_suite(workers=workers)
                    report = json.loads(self.report.read_text())
                    observed.append(
                        (
                            result.returncode,
                            report["summary"],
                            report["outcomes"],
                            result.stderr.strip().splitlines()[-1],
                        )
                    )
                self.assertEqual(observed[0], observed[1])

    def test_atomic_write_json_retries_windows_permission_error(self) -> None:
        from unittest import mock

        from literate_ai import test_checkpointing

        source = self.root / ".state.json.tmp"
        source.write_text('{"ok":true}\n', encoding="utf-8")
        target = self.root / "state.json"
        attempts = 0
        real_replace = test_checkpointing.os.replace

        def flaky_replace(src, dst):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise PermissionError(13, "Access is denied")
            return real_replace(src, dst)

        with (
            mock.patch.object(
                test_checkpointing.os, "replace", side_effect=flaky_replace
            ),
            mock.patch.object(test_checkpointing.time, "sleep"),
        ):
            test_checkpointing._replace_with_windows_retry(
                source, target, platform_name="nt"
            )

        self.assertEqual(attempts, 3)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})


class LptShardingAndModuleSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        tests_dir = self.root / "tests"
        tests_dir.mkdir()
        (tests_dir / "__init__.py").write_text("", encoding="utf-8")
        for name in ("alpha", "beta", "gamma", "delta", "epsilon", "rust_only"):
            (tests_dir / f"test_{name}.py").write_text(
                "import unittest\n"
                "class Tests(unittest.TestCase):\n"
                f"    def test_{name}(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )

    def _run_cli(self, *extra: str) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONPATH": str(SOURCE)}
        return subprocess.run(
            [
                sys.executable,
                str(SOURCE.parent / "scripts/run_checkpointed_unittests.py"),
                "--state",
                str(self.root / "state.json"),
                "--report",
                str(self.root / "report.json"),
                "--start-directory",
                "tests",
                "--workers",
                "2",
                *extra,
            ],
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_lpt_bin_packing_assigns_every_module_once_and_balances_durations(
        self,
    ) -> None:
        from literate_ai.parallel_unittests import (
            ModuleGroup,
            load_module_durations,
            order_groups_longest_first,
            parse_shard_spec,
            partition_modules_lpt,
        )

        self.assertEqual(parse_shard_spec("2/4"), (2, 4))
        for bad in ("0/4", "5/4", "1/0", "bad", "1/2/3"):
            with self.assertRaises(ValueError):
                parse_shard_spec(bad)

        modules = [f"tests.smoke.test_m{i}" for i in range(12)]
        durations = {
            "tests.smoke.test_m0": 100.0,
            "tests.smoke.test_m1": 80.0,
            "tests.smoke.test_m2": 60.0,
            "tests.smoke.test_m3": 60.0,
            "tests.smoke.test_m4": 40.0,
            "tests.smoke.test_m5": 40.0,
            "tests.smoke.test_m6": 20.0,
            "tests.smoke.test_m7": 20.0,
            "tests.smoke.test_m8": 20.0,
            "tests.smoke.test_m9": 20.0,
            "tests.smoke.test_m10": 10.0,
            "tests.smoke.test_m11": 10.0,
        }
        shards = partition_modules_lpt(modules, 4, durations=durations)
        self.assertEqual(len(shards), 4)
        flattened = [m for shard in shards for m in shard]
        self.assertEqual(len(flattened), len(modules))
        self.assertEqual(set(flattened), set(modules))
        loads = [sum(durations[m] for m in shard) for shard in shards]
        self.assertEqual(loads, [120.0, 120.0, 120.0, 120.0])

        # Also test flat NDJSON, ModuleTiming event NDJSON, and pytest .test_durations.
        ndjson_path = self.root / "module-timing.ndjson"
        ndjson_path.write_text(
            '{"module": "tests.smoke.test_m0", "duration_s": 55.5}\n',
            encoding="utf-8",
        )
        self.assertEqual(
            load_module_durations(ndjson_path), {"tests.smoke.test_m0": 55.5}
        )
        ndjson_path.write_text(
            json.dumps({"module": "tests.smoke.test_m0", "duration_s": 55.5})
            + "\n"
            + json.dumps({"module": "tests.smoke.test_m1", "elapsed_s": 12.25})
            + "\n",
            encoding="utf-8",
        )
        self.assertEqual(
            load_module_durations(ndjson_path),
            {"tests.smoke.test_m0": 55.5, "tests.smoke.test_m1": 12.25},
        )
        events_path = self.root / "module-events.ndjson"
        events_path.write_text(
            "\n".join(
                json.dumps(rec)
                for rec in (
                    {"kind": "invocation", "pid": 1},
                    {
                        "kind": "selected",
                        "module_id": 0,
                        "module": "tests.smoke.test_m0",
                    },
                    {"kind": "setup_begin", "module_id": 0, "offset_ns": 1_000_000_000},
                    {
                        "kind": "exit_observed",
                        "module_id": 0,
                        "offset_ns": 6_500_000_000,
                    },
                )
            )
            + "\n",
            encoding="utf-8",
        )
        self.assertEqual(
            load_module_durations(events_path), {"tests.smoke.test_m0": 5.5}
        )
        pytest_path = self.root / ".test_durations"
        pytest_path.write_text(
            json.dumps(
                {
                    "tests/smoke/test_m0.py::C::test_a": 3.5,
                    "tests/smoke/test_m0.py::C::test_b": 4.5,
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(
            load_module_durations(pytest_path), {"tests.smoke.test_m0": 8.0}
        )

        # Longest-first worker scheduling preserves serial barriers.
        groups = [
            ModuleGroup("tests.smoke.test_fast", (0,), False),
            ModuleGroup("tests.smoke.test_slow", (1,), False),
            ModuleGroup("tests.smoke.test_barrier", (2,), True),
            ModuleGroup("tests.smoke.test_after_fast", (3,), False),
            ModuleGroup("tests.smoke.test_after_slow", (4,), False),
        ]
        ordered = order_groups_longest_first(
            groups,
            {
                "tests.smoke.test_fast": 1.0,
                "tests.smoke.test_slow": 50.0,
                "tests.smoke.test_after_fast": 2.0,
                "tests.smoke.test_after_slow": 40.0,
            },
        )
        self.assertEqual(
            [item.module for item in ordered],
            [
                "tests.smoke.test_slow",
                "tests.smoke.test_fast",
                "tests.smoke.test_barrier",
                "tests.smoke.test_after_slow",
                "tests.smoke.test_after_fast",
            ],
        )

    def test_shard_distinguishes_empty_discovery_from_empty_bin(self) -> None:
        for args in (("--pattern", "missing.py"), ("--start-directory", "missing")):
            with self.subTest(args=args):
                result = self._run_cli("--shard", "1/4", *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("matched no test modules", result.stderr)
        empty_bin = self._run_cli("--shard", "2/4", "--pattern", "test_alpha.py")
        self.assertEqual(empty_bin.returncode, 0, empty_bin.stderr)
        self.assertIn("0 assigned test module", empty_bin.stderr)

    def test_shard_selection_matches_independent_receipt_discovery(self) -> None:
        import sys

        durations = self.root / "durations.json"
        durations.write_text('{"tests.test_alpha": 60}', encoding="utf-8")
        result = self._run_cli("--shard", "1/4", "--durations-path", str(durations))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.root / "report.json").read_text())
        # The actual receipt discovery job imports from a fresh interpreter.
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                """
import json
from pathlib import Path
from literate_ai.test_checkpointing import unittest_selection
selected = unittest_selection(
    Path.cwd(), shard='1/4', durations_path=Path('durations.json')
)
print(json.dumps(selected))
""",
            ],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(SOURCE)},
            capture_output=True,
            text=True,
            check=True,
        )
        selection = json.loads(proc.stdout)
        self.assertEqual(
            selection["keys"], [item["test_key"] for item in report["outcomes"]]
        )
        self.assertEqual(selection["pin"], "sha256:" + report["pin_identity"]["digest"])

    def test_filtered_suite_refuses_other_checkout_and_keeps_deferred_imports(
        self,
    ) -> None:
        from literate_ai.test_checkpointing import (
            _load_modules_suite,
            discover_and_run_unittests,
        )

        name = f"test_{uuid.uuid4().hex}"
        helper = name + "_helper"
        self.addCleanup(sys.modules.pop, helper, None)
        self.addCleanup(sys.modules.pop, name, None)
        for checkout in (self.root / "first", self.root / "second"):
            checkout.mkdir()
            (checkout / f"{name}.py").write_text(
                f"import unittest\nclass Case(unittest.TestCase):\n"
                f"    def test_import(self):\n        import {helper}\n"
                f"        self.assertEqual({helper}.value, 42)\n",
                encoding="utf-8",
            )
            (checkout / f"{helper}.py").write_text("value = 42\n", encoding="utf-8")
        modules = self.root / "modules.txt"
        modules.write_text(name + "\n", encoding="utf-8")
        stream = io.StringIO()
        status = discover_and_run_unittests(
            state_path=self.root / "state.json",
            top_level_directory=self.root / "first",
            stream=stream,
            modules_file=modules,
        )
        self.assertEqual(status, 0, stream.getvalue())
        with self.assertRaisesRegex(ImportError, "not imported from"):
            _load_modules_suite(self.root / "second", [name])

    def test_cli_modules_file_exclude_and_lpt_shards_execute_exact_partition(
        self,
    ) -> None:
        modules_file = self.root / "modules.txt"
        modules_file.write_text(
            "# explicit subset\ntests.test_alpha\ntests.test_gamma\n",
            encoding="utf-8",
        )
        res = self._run_cli("--modules-file", str(modules_file))
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads((self.root / "report.json").read_text())
        self.assertEqual(
            {item["test_key"] for item in report["outcomes"]},
            {
                "tests.test_alpha.Tests.test_alpha",
                "tests.test_gamma.Tests.test_gamma",
            },
        )

        # Exclude via file + shard 1/3..3/3 across remaining 5 modules with durations.
        exclude_file = self.root / "exclude.txt"
        exclude_file.write_text("tests.test_rust_only\n", encoding="utf-8")
        durations_file = self.root / "durations.json"
        durations_file.write_text(
            json.dumps(
                {
                    "modules": {
                        "tests.test_alpha": 30.0,
                        "tests.test_beta": 20.0,
                        "tests.test_gamma": 15.0,
                        "tests.test_delta": 10.0,
                        "tests.test_epsilon": 5.0,
                    }
                }
            ),
            encoding="utf-8",
        )
        executed: list[str] = []
        for idx in (1, 2, 3):
            (self.root / "state.json").unlink(missing_ok=True)
            (self.root / "report.json").unlink(missing_ok=True)
            res = self._run_cli(
                "--exclude-modules-file",
                str(exclude_file),
                "--shard",
                f"{idx}/3",
                "--durations-path",
                str(durations_file),
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            report = json.loads((self.root / "report.json").read_text())
            executed.extend(item["test_key"] for item in report["outcomes"])

        expected = {
            f"tests.test_{name}.Tests.test_{name}"
            for name in ("alpha", "beta", "gamma", "delta", "epsilon")
        }
        self.assertEqual(len(executed), len(expected))
        self.assertEqual(set(executed), expected)


if __name__ == "__main__":
    unittest.main()
