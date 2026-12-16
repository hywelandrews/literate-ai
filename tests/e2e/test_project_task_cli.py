"""End-to-end CLI tests for ``litai task`` (ADR 0083)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from literate_ai.cli import main
from literate_ai.contracts.identity import canonical_identity
from literate_ai.projects import ProjectConfigurationStore
from tests.support.fixtures_test_project_agent_development_workflow import _definition

_ROADMAP = """# Active work

### [ ] DEMO-001 — End-to-end task item

- **Priority:** P1
- **Owner:** framework
- **Release target:** 1.5.0
- **Depends on:** none
- **Completion prerequisites:** none
- **Implementation:**
  - [x] Build command
- **Evidence:**
  - [x] Verify CLI output
"""


def _run_cli(*argv: str) -> tuple[int, dict[str, object]]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = main(["--json", *argv], stdout=stdout, stderr=stderr)
    raw = stdout.getvalue() if code == 0 else stderr.getvalue() or stdout.getvalue()
    return code, json.loads(raw)


class ProjectTaskCliE2ETests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "cli-proj"
        (self.root / "docs" / "roadmap").mkdir(parents=True)
        (self.root / "docs" / "roadmap" / "active-work.md").write_text(
            _ROADMAP, encoding="utf-8"
        )

    def test_full_cli_lifecycle_and_readonly_isolation(self) -> None:
        # Read-only commands before any ledger exists create no files.
        code, val = _run_cli("task", "validate", "--project", str(self.root))
        self.assertEqual(code, 0, val)
        self.assertEqual(val["result"]["status"], "ok")
        self.assertFalse((self.root / ".literate").exists())

        code, q = _run_cli(
            "task",
            "queue",
            "--project",
            str(self.root),
            "--actor",
            "agent-1",
            "--now",
            "2026-12-10T10:00:00Z",
        )
        self.assertEqual(code, 0, q)
        self.assertEqual(q["result"]["backlog_count"], 1)
        self.assertFalse((self.root / ".literate").exists())

        # Intake from JSON file (unmilestoned).
        intake_file = Path(self.tmp.name) / "issues.json"
        intake_file.write_text(
            json.dumps(
                [
                    {
                        "provider": "github",
                        "repository": "jordanhubbard/literate-ai",
                        "issue_id": "77",
                        "title": "CLI intake issue",
                        "source_milestone": None,
                    }
                ]
            ),
            encoding="utf-8",
        )
        code, intake = _run_cli(
            "task",
            "intake",
            "--project",
            str(self.root),
            "--from-file",
            str(intake_file),
            "--actor",
            "jordan",
            "--actor-kind",
            "human",
            "--now",
            "2026-12-10T10:01:00Z",
        )
        self.assertEqual(code, 0, intake)
        self.assertEqual(intake["result"]["imported_work_ids"], ["ISSUE-077"])

        # Configure milestone explicitly.
        code, ms = _run_cli(
            "task",
            "milestone",
            "set",
            "1.5.0",
            "--project",
            str(self.root),
            "--actor",
            "jordan",
            "--actor-kind",
            "human",
            "--now",
            "2026-12-10T10:02:00Z",
        )
        self.assertEqual(code, 0, ms)
        self.assertEqual(ms["result"]["current_milestone"], "1.5.0")

        # Promote DEMO-001 -> unclaimed.
        code, promoted = _run_cli(
            "task",
            "promote",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "jordan",
            "--actor-kind",
            "human",
            "--now",
            "2026-12-10T10:03:00Z",
        )
        self.assertEqual(code, 0, promoted)
        self.assertEqual(promoted["result"]["state"], "unclaimed")

        # Claim DEMO-001.
        code, claimed = _run_cli(
            "task",
            "claim",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-1",
            "--now",
            "2026-12-10T10:05:00Z",
        )
        self.assertEqual(code, 0, claimed)
        token = claimed["result"]["claim_token"]
        self.assertTrue(token)

        # Verify claim.
        code, verified = _run_cli(
            "task",
            "verify-claim",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-1",
            "--claim-token",
            token,
            "--expected-milestone",
            "1.5.0",
            "--expected-generation",
            "1",
            "--expected-claim-generation",
            "0",
            "--now",
            "2026-12-10T10:06:00Z",
        )
        self.assertEqual(code, 0, verified)
        self.assertTrue(verified["result"]["verified"])

        # Checkpoint with running job and blocker.
        code, chk = _run_cli(
            "task",
            "checkpoint",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-1",
            "--claim-token",
            token,
            "--last-action",
            "ran tests",
            "--result",
            "running remote verification",
            "--next-action",
            "inspect job-1",
            "--running-job",
            "job-1:running:local",
            "--blocker",
            "awaiting worker",
            "--now",
            "2026-12-10T11:00:00Z",
        )
        self.assertEqual(code, 0, chk)
        self.assertEqual(chk["result"]["state"], "in_progress")

        # Stale view at +72h shows reclaim-eligible-72h.
        code, stale = _run_cli(
            "task",
            "stale",
            "--project",
            str(self.root),
            "--now",
            "2026-12-13T11:00:00Z",
        )
        self.assertEqual(code, 0, stale)
        self.assertEqual(stale["result"]["count"], 1)
        self.assertEqual(
            stale["result"]["tasks"][0]["freshness_status"], "reclaim-eligible-72h"
        )

        # Reclaim without --inspected-live-jobs fails closed.
        code, bad_reclaim = _run_cli(
            "task",
            "reclaim",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-2",
            "--observed-generation",
            "1",
            "--observed-claim-generation",
            "0",
            "--now",
            "2026-12-13T11:00:00Z",
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(
            bad_reclaim["error"]["code"], "task.reclaim_live_jobs_uninspected"
        )

        # Reclaim with --inspected-live-jobs succeeds; agent-2 claims and completes.
        code, reclaimed = _run_cli(
            "task",
            "reclaim",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-2",
            "--observed-generation",
            "1",
            "--observed-claim-generation",
            "0",
            "--inspected-live-jobs",
            "--now",
            "2026-12-13T11:05:00Z",
        )
        self.assertEqual(code, 0, reclaimed)
        self.assertEqual(reclaimed["result"]["state"], "unclaimed")
        self.assertEqual(reclaimed["result"]["claim_generation"], 1)

        code, claimed2 = _run_cli(
            "task",
            "claim",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-2",
            "--now",
            "2026-12-13T11:10:00Z",
        )
        self.assertEqual(code, 0, claimed2)
        token2 = claimed2["result"]["claim_token"]

        code, done = _run_cli(
            "task",
            "complete",
            "DEMO-001",
            "--project",
            str(self.root),
            "--actor",
            "agent-2",
            "--claim-token",
            token2,
            "--evidence",
            "tests/e2e/test_project_task_cli.py",
            "--now",
            "2026-12-13T11:20:00Z",
        )
        self.assertEqual(code, 0, done)
        self.assertEqual(done["result"]["state"], "completed")
        self.assertIn(
            "### [x] DEMO-001",
            (self.root / "docs" / "roadmap" / "active-work.md").read_text(
                encoding="utf-8"
            ),
        )

    def test_cli_task_queue_on_root_layout_project(self) -> None:
        proj = Path(self.tmp.name).resolve() / "root-project"
        definition = _definition(project_id="root-project")
        ProjectConfigurationStore(proj).create(definition)
        (proj / "docs" / "roadmap").mkdir(parents=True)
        roadmap = (
            _ROADMAP
            + "\n### [x] CODE-001 — Historical item with `--target local` inline code\n"
            + "\n- **Depends on:** none\n"
        )
        (proj / "docs" / "roadmap" / "active-work.md").write_text(
            roadmap, encoding="utf-8"
        )
        nested = proj / "src" / "sub"
        nested.mkdir(parents=True)

        for target in (proj, nested):
            code, payload = _run_cli(
                "task",
                "queue",
                "--project",
                str(target),
                "--actor",
                "agent-1",
                "--now",
                "2026-12-14T10:00:00Z",
            )
            self.assertEqual(code, 0, payload)
            self.assertTrue(payload["ok"])
            result = payload["result"]
            self.assertEqual(result["project_identity"], definition.identity.uri)
            self.assertEqual(result["roadmap_path"], "docs/roadmap/active-work.md")
            self.assertEqual(result["backlog_count"], 1)
            self.assertEqual(result["completed_count"], 1)

        code, validated = _run_cli("task", "validate", "--project", str(proj))
        self.assertEqual(code, 0, validated)
        self.assertEqual(validated["result"]["task_count"], 2)
        self.assertFalse((proj / ".literate").exists())

    def test_cli_task_queue_on_contained_litai_project(self) -> None:
        proj = Path(self.tmp.name).resolve() / "contained-project"
        definition = _definition(
            project_id="contained-project", framework_directory="litai"
        )
        ProjectConfigurationStore(proj).create(definition)
        (proj / "litai" / "docs" / "roadmap").mkdir(parents=True)
        (proj / "litai" / "docs" / "roadmap" / "active-work.md").write_text(
            _ROADMAP, encoding="utf-8"
        )
        nested = proj / "src"
        nested.mkdir(parents=True)

        for target in (proj, proj / "litai", nested):
            code, payload = _run_cli(
                "task",
                "queue",
                "--project",
                str(target),
                "--actor",
                "agent-1",
                "--now",
                "2026-12-14T10:00:00Z",
            )
            self.assertEqual(code, 0, payload)
            self.assertTrue(payload["ok"])
            result = payload["result"]
            self.assertEqual(result["project_identity"], definition.identity.uri)
            self.assertEqual(
                result["roadmap_path"], "litai/docs/roadmap/active-work.md"
            )
            self.assertEqual(result["backlog_count"], 1)
            self.assertEqual(result["completed_count"], 0)

        code, validated = _run_cli("task", "validate", "--project", str(proj))
        self.assertEqual(code, 0, validated)
        self.assertEqual(validated["result"]["task_count"], 1)
        self.assertFalse((proj / ".literate").exists())
        self.assertFalse((proj / "litai" / ".literate").exists())

    def test_cli_task_queue_on_uninitialized_directory_fallback(self) -> None:
        plain = Path(self.tmp.name).resolve() / "uninit-cli-plain"
        (plain / "docs" / "roadmap").mkdir(parents=True)
        (plain / "docs" / "roadmap" / "active-work.md").write_text(
            _ROADMAP, encoding="utf-8"
        )
        expected_plain = canonical_identity(
            {
                "schema": "literate-ai/uninitialized-project-root@1",
                "name": plain.name,
            }
        ).uri
        code, payload = _run_cli(
            "task",
            "queue",
            "--project",
            str(plain),
            "--now",
            "2026-12-14T10:00:00Z",
        )
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["result"]["project_identity"], expected_plain)
        self.assertEqual(
            payload["result"]["roadmap_path"], "docs/roadmap/active-work.md"
        )
        self.assertEqual(payload["result"]["backlog_count"], 1)

        contained = Path(self.tmp.name).resolve() / "uninit-cli-contained"
        (contained / "litai" / "docs" / "roadmap").mkdir(parents=True)
        (contained / "litai" / "docs" / "roadmap" / "active-work.md").write_text(
            _ROADMAP, encoding="utf-8"
        )
        expected_contained = canonical_identity(
            {
                "schema": "literate-ai/uninitialized-project-root@1",
                "name": contained.name,
            }
        ).uri
        code, payload = _run_cli(
            "task",
            "queue",
            "--project",
            str(contained),
            "--now",
            "2026-12-14T10:00:00Z",
        )
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["result"]["project_identity"], expected_contained)
        self.assertEqual(
            payload["result"]["roadmap_path"], "litai/docs/roadmap/active-work.md"
        )
        self.assertEqual(payload["result"]["backlog_count"], 1)
