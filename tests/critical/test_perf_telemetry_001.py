"""ADR 0089 (PERF-TELEMETRY-001) longitudinal SDLC performance telemetry controls.

Covers acceptance controls 1-4 (control 5 runs in test_perf_telemetry_wheel.py):
1. Scope-proportional negative control (2x scope + 2x time -> scope_proportional).
2. Injected control-plane & transport regressions + explain ranking.
3. Cache-regime, >10% coverage warning, >25% ceiling, and timing-defect gates.
4. Custody, privacy, worktree/OBJ_DIR survival, bit-for-bit ActionNodeReceiptBoundary
   isolation, Tier 2 zero-leakage sanitization, and offline inline-SVG HTML scorecard.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from literate_ai.adapters import html_render
from literate_ai.adapters.html_emitter import _MarkupInspection
from literate_ai.adapters.html_framework import HtmlFrameworkObservation
from literate_ai.adapters.html_render import render_html
from literate_ai.adapters.html_staleness import verify_html_artifact
from literate_ai.adapters.production_action_dag import ActionNodeReceiptBoundary
from literate_ai.application.action_dag_scheduler import LifecycleActionKind
from literate_ai.cli.dispatch import main as cli_main
from literate_ai.contracts.html_observability import HtmlRenderRequest, HtmlView
from literate_ai.contracts.identity import canonical_identity
from literate_ai.contracts.worker_telemetry import TelemetryMetricStatus
from literate_ai.perf import PerformanceRecorder
from literate_ai.perf_analysis import (
    build_release_snapshot,
    compare_performance,
    explain_performance_diff,
)
from literate_ai.perf_ledger import (
    PerfLedgerError,
    append_perf_ledger_record,
    build_project_scope_snapshot,
    build_sdlc_performance_record,
    perf_ledger_path,
    project_dag_timing_summary,
    project_evidence_timing_summary,
    project_worker_telemetry_summary,
    read_perf_ledger_records,
    verify_snapshot_sanitization,
)
from tests.support.fixtures_test_html_emitter import DISTRIBUTION, ROOT
from tests.support.fixtures_worker_telemetry import telemetry_observation


def _make_minimal_project(root: Path, project_id: str = "perf-demo") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".literate").mkdir(exist_ok=True)
    definition = json.loads(
        (ROOT / "literate.project.json").read_text(encoding="utf-8")
    )
    definition["project_id"] = project_id
    for field in ("component_roots", "flavor_roots", "workflow_roots", "routing_roots"):
        definition[field] = []
    (root / "literate.project.json").write_text(
        json.dumps(definition, indent=2) + "\n",
        encoding="utf-8",
    )
    for name in ("repository-parent.json", "repository-lineage.json"):
        (root / ".literate" / name).write_bytes(
            (ROOT / ".literate" / name).read_bytes()
        )
    (root / "SKILL.md").write_text(
        "---\nname: perf-demo\ndescription: Test project.\n---\n",
        encoding="utf-8",
    )
    skill = root / "skills" / "agent" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(
        "---\nname: perf-demo-agent\ndescription: Nested test.\n---\n",
        encoding="utf-8",
    )
    src = root / "src"
    src.mkdir(exist_ok=True)
    (src / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    docs = root / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "overview.md").write_text("# Perf Demo\n", encoding="utf-8")
    return root


def _make_record(
    *,
    project_id: str = "perf-demo",
    run_id: str,
    recorded_at: str = "2026-12-21T10:00:00Z",
    operation_class: str = "build",
    platform_cell: str = "linux/x86_64",
    execution_topology: str = "local",
    cache_regime: str = "warm",
    total_loc: int = 1000,
    component_count: int = 4,
    dag_nodes: int = 8,
    test_cases: int = 40,
    elapsed_ms: int = 1000,
    stages: list[dict[str, object]],
    release_version: str | None = None,
    git_commit: str | None = None,
    terminal_state: str = "passed",
    timing_issues: tuple[str, ...] = (),
) -> dict[str, object]:
    scope = build_project_scope_snapshot(
        loc_by_language={"python": {"files": 10, "lines": total_loc}},
        component_count=component_count,
        authority_doc_count=2,
        authority_doc_bytes=2048,
        action_dag_nodes=dag_nodes,
        selected_flavors=("default",),
        target_platform_matrix=(platform_cell,),
        test_cases_executed=test_cases,
        cache_regime=cache_regime,
    )
    return build_sdlc_performance_record(
        project_id=project_id,
        run_id=run_id,
        operation_class=operation_class,
        scope=scope,
        elapsed_ms=elapsed_ms,
        stages=stages,
        recorded_at=recorded_at,
        platform_cell=platform_cell,
        execution_topology=execution_topology,
        release_version=release_version,
        git_commit=git_commit,
        terminal_state=terminal_state,
        timing_issues=timing_issues,
    )


class PerfTelemetry001ControlsTests(unittest.TestCase):
    def test_control_1_scope_proportional_negative_control(self) -> None:
        """2x LOC/components/DAG/tests + 2x proportional time -> scope_proportional."""
        base = _make_record(
            run_id="run-1x",
            total_loc=1000,
            component_count=4,
            dag_nodes=8,
            test_cases=40,
            elapsed_ms=1000,
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 200,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 700,
                },
                {
                    "stage_id": "transport.sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 100,
                },
            ],
        )
        doubled = _make_record(
            run_id="run-2x",
            recorded_at="2026-12-21T10:05:00Z",
            total_loc=2000,
            component_count=8,
            dag_nodes=16,
            test_cases=80,
            elapsed_ms=2020,  # +1% around exact 2x scaling
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 405,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 1410,
                },
                {
                    "stage_id": "transport.sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 205,
                },
            ],
        )

        diff = compare_performance(
            base, doubled, baseline_ref="run-1x", candidate_ref="run-2x"
        )
        self.assertTrue(diff["comparable"])
        self.assertEqual(diff["verdict"], "scope_proportional")
        self.assertAlmostEqual(
            diff["scope_deltas"]["composite_scope_factor"], 2.0, places=4
        )
        self.assertAlmostEqual(diff["normalized_deltas"]["residual_ms"], 20.0, places=2)

    def test_control_2_injected_control_plane_and_transport_regressions(self) -> None:
        """Constant scope + injected bucket regression -> exact verdict & explain #1."""
        base = _make_record(
            run_id="run-base",
            elapsed_ms=1000,
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 150,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 750,
                },
                {
                    "stage_id": "worker.ssh_sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 100,
                },
            ],
        )

        # 2a: injected litai_control_plane regression
        cp_regressed = _make_record(
            run_id="run-cp-reg",
            elapsed_ms=1500,
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 650,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 750,
                },
                {
                    "stage_id": "worker.ssh_sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 100,
                },
            ],
        )
        diff_cp = compare_performance(
            base, cp_regressed, baseline_ref="run-base", candidate_ref="run-cp-reg"
        )
        self.assertTrue(diff_cp["comparable"])
        self.assertEqual(diff_cp["verdict"], "regressed_litai_control_plane")
        exp_cp = explain_performance_diff(diff_cp)
        self.assertEqual(exp_cp["ranked_stages"][0]["stage_id"], "plan.graph")
        self.assertIn("total_loc unchanged", exp_cp["ruled_out_scope_factors"])

        # 2b: injected infrastructure_transport regression
        tx_regressed = _make_record(
            run_id="run-tx-reg",
            elapsed_ms=1600,
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 150,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 750,
                },
                {
                    "stage_id": "worker.ssh_sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 700,
                },
            ],
        )
        diff_tx = compare_performance(
            base, tx_regressed, baseline_ref="run-base", candidate_ref="run-tx-reg"
        )
        self.assertTrue(diff_tx["comparable"])
        self.assertEqual(diff_tx["verdict"], "regressed_infrastructure_transport")
        exp_tx = explain_performance_diff(diff_tx)
        self.assertEqual(exp_tx["ranked_stages"][0]["stage_id"], "worker.ssh_sync")

        # 2c: improvement classification
        improved = _make_record(
            run_id="run-fast",
            elapsed_ms=700,
            stages=[
                {
                    "stage_id": "plan.graph",
                    "bucket": "litai_control_plane",
                    "wall_ms": 50,
                },
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 550,
                },
                {
                    "stage_id": "worker.ssh_sync",
                    "bucket": "infrastructure_transport",
                    "wall_ms": 100,
                },
            ],
        )
        diff_imp = compare_performance(
            base, improved, baseline_ref="run-base", candidate_ref="run-fast"
        )
        self.assertEqual(diff_imp["verdict"], "improved")

    def test_control_3_comparability_gates_and_coverage_warnings(self) -> None:
        """Cold/warm refusal, mixed-cache override, >10% warn, >25% ceiling, defects."""
        stages = [
            {
                "stage_id": "compile.app",
                "bucket": "application_execution",
                "wall_ms": 950,
            }
        ]
        warm = _make_record(
            run_id="warm-1", cache_regime="warm", elapsed_ms=1000, stages=stages
        )
        cold = _make_record(
            run_id="cold-1",
            cache_regime="cold",
            elapsed_ms=1400,
            stages=[
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 1350,
                }
            ],
        )

        # Cold vs warm refuses by default
        refused = compare_performance(
            warm, cold, baseline_ref="warm-1", candidate_ref="cold-1"
        )
        self.assertFalse(refused["comparable"])
        self.assertEqual(refused["verdict"], "not_comparable")
        self.assertIn("cache_regime_mismatch", refused["refusal_reasons"])

        # Explicit allow_mixed_cache overrides and records limitation
        overridden = compare_performance(
            warm,
            cold,
            baseline_ref="warm-1",
            candidate_ref="cold-1",
            allow_mixed_cache=True,
        )
        self.assertTrue(overridden["comparable"])
        self.assertTrue(
            any("mixed_cache_regime" in item for item in overridden["limitations"])
        )

        # >10% unattributed triggers coverage_warning without guessing
        warn_rec = _make_record(
            run_id="warn-1",
            elapsed_ms=1000,
            stages=[
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 850,
                }
            ],
        )
        self.assertTrue(warn_rec["coverage_warning"])
        self.assertEqual(warn_rec["attribution_ms"]["unattributed"], 150)
        self.assertAlmostEqual(warn_rec["unattributed_ratio"], 0.15, places=4)
        self.assertEqual(sum(warn_rec["attribution_ms"].values()), 1000)

        # >25% unattributed refuses comparability
        blind_rec = _make_record(
            run_id="blind-1",
            elapsed_ms=1000,
            stages=[
                {
                    "stage_id": "compile.app",
                    "bucket": "application_execution",
                    "wall_ms": 600,
                }
            ],
        )
        self.assertTrue(blind_rec["coverage_warning"])
        refused_unattr = compare_performance(
            warm, blind_rec, baseline_ref="warm-1", candidate_ref="blind-1"
        )
        self.assertFalse(refused_unattr["comparable"])
        self.assertIn(
            "unattributed_ratio_exceeds_ceiling", refused_unattr["refusal_reasons"]
        )

        # Timing defects refuse comparability
        defective = _make_record(
            run_id="bad-clock",
            elapsed_ms=1000,
            stages=stages,
            timing_issues=("clock_skew_detected",),
        )
        refused_clock = compare_performance(
            warm, defective, baseline_ref="warm-1", candidate_ref="bad-clock"
        )
        self.assertFalse(refused_clock["comparable"])
        self.assertIn("candidate_timing_issues", refused_clock["refusal_reasons"])

        # Mismatched platform cell & non-passed terminal state refuse
        other_os = _make_record(
            run_id="mac-1",
            platform_cell="darwin/arm64",
            elapsed_ms=1000,
            stages=stages,
        )
        failed = _make_record(
            run_id="fail-1",
            terminal_state="failed",
            elapsed_ms=1000,
            stages=stages,
        )
        self.assertIn(
            "platform_cell_mismatch",
            compare_performance(warm, other_os, baseline_ref="w", candidate_ref="m")[
                "refusal_reasons"
            ],
        )
        self.assertIn(
            "candidate_not_passed",
            compare_performance(warm, failed, baseline_ref="w", candidate_ref="f")[
                "refusal_reasons"
            ],
        )

    def test_control_4_custody_survival_identity_isolation_sanitization_and_html(
        self,
    ) -> None:
        """Tier 1 survives OBJ_DIR clean/worktree switch; DAG identity intact;
        custody fails soft; Tier 2 rejects leaks; inline-SVG HTML validates."""
        with tempfile.TemporaryDirectory(prefix="litai-perf-ctrl4-") as tmp:
            tmp_path = Path(tmp).resolve()
            state_dir = tmp_path / "state"
            wt1 = _make_minimal_project(tmp_path / "wt1", project_id="proj-custody")
            wt2 = _make_minimal_project(tmp_path / "wt2", project_id="proj-custody")
            obj1 = wt1 / "_build"
            obj1.mkdir()

            with mock.patch.dict(
                os.environ,
                {
                    "LITAI_STATE_DIR": str(state_dir),
                    "BUILD_DIR": "generated",
                    "OBJ_DIR": "_build",
                },
            ):
                # 4a: Bit-for-bit ActionNodeReceiptBoundary isolation
                boundary = ActionNodeReceiptBoundary(
                    action_id="comp-a:build",
                    action_identity=canonical_identity({"action": "comp-a:build"}),
                    component_revision=canonical_identity({"rev": "v1"}),
                    kind=LifecycleActionKind.BUILD,
                    payload_identity=canonical_identity({"payload": "p1"}),
                    worker_id="local-host",
                    worker_identity=canonical_identity({"worker": "local"}),
                    request_identity=canonical_identity({"req": "r1"}),
                    result_identity=canonical_identity({"res": "out"}),
                    cache_source="shared-cache-hit",
                    started_at_ns=1_000_000_000,
                    finished_at_ns=1_042_000_000,
                )
                before_id = boundary.identity
                before_bytes = json.dumps(boundary.to_dict(), sort_keys=True)
                dag_proj = project_dag_timing_summary([boundary])
                self.assertEqual(boundary.identity, before_id)
                self.assertEqual(
                    json.dumps(boundary.to_dict(), sort_keys=True), before_bytes
                )
                self.assertEqual(dag_proj["action_dag_nodes"], 1)
                self.assertEqual(dag_proj["cache_hits"], 1)
                self.assertEqual(dag_proj["cache_regime"], "warm")
                executed = replace(boundary, cache_source="executed")
                self.assertEqual(
                    project_dag_timing_summary([executed, executed])["stages"],
                    [
                        {
                            "stage_id": "dag.build",
                            "bucket": "application_execution",
                            "wall_ms": 42,
                            "envelope_ms": None,
                            "count": 2,
                            "cache_hits": 0,
                            "cache_misses": 2,
                        }
                    ],
                )

                # Worker telemetry projection preserves absent counters as None
                worker_obs = {
                    "scope": "process-tree",
                    "status": "partial",
                    "cpu_user_ms": 120,
                    "cpu_system_ms": None,
                    "reason": "io_counters_unavailable",
                }
                w_proj = project_worker_telemetry_summary(worker_obs)
                self.assertIsNotNone(w_proj)
                self.assertEqual(w_proj["cpu_user_ms"], 120)
                self.assertIsNone(w_proj["cpu_system_ms"])
                self.assertEqual(w_proj["reason"], "io_counters_unavailable")

                observed = telemetry_observation(boundary.action_identity)
                observed = replace(
                    observed,
                    metrics=tuple(
                        replace(
                            metric, status=TelemetryMetricStatus.MEASURED, value=4096
                        )
                        if metric.name.value in {"disk-read-bytes", "memory-bytes"}
                        else metric
                        for metric in observed.metrics
                    ),
                )
                observed_projection = project_worker_telemetry_summary(observed)
                self.assertIsNotNone(observed_projection)
                self.assertEqual(observed_projection["scope"], "process-tree")
                self.assertEqual(observed_projection["io_read_bytes"], 4096)
                self.assertIsNone(observed_projection["max_rss_bytes"])

                # Evidence timing projection
                ev_proj = project_evidence_timing_summary(
                    {
                        "elapsed_seconds": 0.5,
                        "critical_path_seconds": 0.4,
                        "runner_seconds": 0.06,
                        "issues": [
                            {"node_id": "n0001", "code": "outside_parent_interval"}
                        ],
                    }
                )
                self.assertEqual(ev_proj["elapsed_ms"], 500)
                self.assertEqual(ev_proj["timing_issues"], ["outside_parent_interval"])

                # 4b: Record in wt1, delete OBJ_DIR, read back from wt2
                rec1 = PerformanceRecorder(
                    build_root=obj1,
                    run_id="run-wt1",
                    project_root=wt1,
                    project_id="proj-custody",
                )
                with rec1.span(
                    "plan.graph",
                    target_kind="project",
                    target_id="proj-custody",
                    bucket="litai_control_plane",
                ):
                    pass
                with rec1.span(
                    "compile.app",
                    target_kind="component",
                    target_id="app",
                    bucket="application_execution",
                    cache_hits=1,
                    cache_misses=0,
                ):
                    pass
                saved = rec1.record_to_ledger(
                    operation_class="build",
                    elapsed_ms=250,
                    dag_boundaries=[boundary],
                    platform_cell="linux/x86_64",
                    release_version="1.6.0-rc1",
                )
                self.assertIsNotNone(saved)

                # Wipe OBJ_DIR completely and switch to wt2
                shutil.rmtree(obj1)
                self.assertFalse(obj1.exists())

                # Append a truncated trailing line; reader must skip it cleanly
                ledger = perf_ledger_path("proj-custody")
                with ledger.open("ab") as fh:
                    fh.write(b'{"schema": "truncated-json\n')

                loaded_from_wt2 = read_perf_ledger_records("proj-custody")
                self.assertEqual(len(loaded_from_wt2), 1)
                self.assertEqual(loaded_from_wt2[0]["run_id"], "run-wt1")

                rotated = {**saved, "project_id": "proj-rotation", "run_id": "first"}
                self.assertTrue(append_perf_ledger_record(rotated, project_root=wt2))
                self.assertTrue(
                    append_perf_ledger_record(
                        {**rotated, "run_id": "second"},
                        project_root=wt2,
                        max_file_bytes=1,
                    )
                )
                self.assertEqual(
                    [
                        row["run_id"]
                        for row in read_perf_ledger_records("proj-rotation")
                    ],
                    ["first", "second"],
                )
                self.assertEqual(read_perf_ledger_records("proj-rotation", limit=0), [])

                # 4c: Custody fail-soft controls (overlap with project root, symlink)
                with mock.patch.dict(
                    os.environ, {"LITAI_STATE_DIR": str(wt2 / "nested-state")}
                ):
                    self.assertFalse(
                        append_perf_ledger_record(
                            saved, project_root=wt2, build_root=wt2 / "_build"
                        )
                    )

                symlink_state = tmp_path / "sym-state"
                symlink_state.symlink_to(state_dir)
                with mock.patch.dict(
                    os.environ, {"LITAI_STATE_DIR": str(symlink_state)}
                ):
                    self.assertFalse(append_perf_ledger_record(saved, project_root=wt2))

                # 4d: Tier 2 zero-leakage sanitization rejects forbidden patterns
                clean_snap = build_release_snapshot(
                    loaded_from_wt2,
                    project_id="proj-custody",
                    release_version="1.6.0",
                )
                self.assertTrue(clean_snap["sanitization_verified"])

                leak_cases = [
                    ("posix_path", "/Users/alice/secret/project"),
                    ("win_path", "C:\\Users\\alice\\project"),
                    ("email", "alice@corp.example.com"),
                    ("ipv4", "10.20.30.40"),
                    ("fqdn", "worker01.lab.internal"),
                    ("url", "https://internal.corp/api"),
                    ("secret", "ghp_1234567890abcdef1234567890"),
                ]
                for label, payload in leak_cases:
                    tainted = json.loads(json.dumps(clean_snap))
                    tainted["cells"][0]["top_stages"] = [
                        {
                            "stage_id": payload,
                            "bucket": "litai_control_plane",
                            "median_ms": 10.0,
                            "p90_ms": 10.0,
                            "sample_count": 1,
                        }
                    ]
                    with self.subTest(leak=label):
                        with self.assertRaises(PerfLedgerError):
                            verify_snapshot_sanitization(tainted)

                # 4e: Offline inline-SVG HTML longitudinal scorecard + staleness check
                out_html = wt2 / "_build" / "perf-longitudinal.html"
                req = HtmlRenderRequest(
                    surface_id="performance-longitudinal",
                    view=HtmlView("longitudinal", "1.0.0", "project", "proj-custody"),
                    output_path="_build/perf-longitudinal.html",
                    cache_mode="read-write",
                    external_asset_policy="inline-only",
                )
                fw_obs = HtmlFrameworkObservation(DISTRIBUTION, "1.6.0")
                with (
                    mock.patch.object(
                        html_render, "observe_html_framework", return_value=fw_obs
                    ),
                    mock.patch(
                        "literate_ai.adapters.html_staleness.observe_html_framework",
                        return_value=fw_obs,
                    ),
                ):
                    rendered = render_html(wt2, req)
                    self.assertIsNotNone(
                        rendered.artifact, f"render refused: {rendered}"
                    )
                    html_text = out_html.read_text(encoding="utf-8")
                    self.assertIn("<svg", html_text)
                    self.assertIn("Four-bucket performance attribution", html_text)
                    self.assertNotIn("http://", html_text)
                    self.assertNotIn("https://", html_text)
                    self.assertEqual(rendered.artifact.provenance.external_assets, ())

                    # Re-verify closed-vocabulary markup & staleness currency
                    inspector = _MarkupInspection()
                    inspector.feed(html_text)
                    inspector.close()
                    self.assertEqual(inspector.assets, [])
                    staleness = verify_html_artifact(wt2, req)
                    self.assertEqual(staleness.status, "current", staleness)

                # 4f: CLI commands (snapshot, trend, diff, explain)
                snap_out = tmp_path / "v1.6.0.snapshot.json"
                self.assertEqual(
                    cli_main(
                        [
                            "--json",
                            "perf",
                            "snapshot",
                            "--project",
                            str(wt2),
                            "--release",
                            "1.6.0",
                            "--output",
                            str(snap_out),
                        ]
                    ),
                    0,
                )
                self.assertTrue(snap_out.is_file())
                self.assertEqual(
                    cli_main(
                        [
                            "--json",
                            "perf",
                            "trend",
                            "--project",
                            str(wt2),
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    cli_main(
                        [
                            "--json",
                            "perf",
                            "diff",
                            "--project",
                            str(wt2),
                            "--baseline",
                            "run-wt1",
                            "--candidate",
                            str(snap_out),
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    cli_main(
                        [
                            "--json",
                            "perf",
                            "explain",
                            "--project",
                            str(wt2),
                            "--baseline",
                            "run-wt1",
                            "--candidate",
                            str(snap_out),
                        ]
                    ),
                    0,
                )


if __name__ == "__main__":
    unittest.main()
