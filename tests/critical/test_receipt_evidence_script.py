"""The inactive receipt-evidence script and its workflow wiring."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
GATE = "vars.LITAI_RECEIPT_EVIDENCE == 'enabled'"
SIGN = (
    *("--repository", "o/r", "--run-id", "1", "--run-attempt", "1"),
    *("--head-sha", "a" * 40, "--ref", "refs/tags/v1", "--candidate", "c"),
)


def _script():
    spec = importlib.util.spec_from_file_location(
        "g56_receipt_evidence_script", ROOT / "scripts" / "receipt_evidence.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT = _script()
WORKFLOW = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
)


def _run(argv, environ):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = SCRIPT.main(argv, environ)
    return status, out.getvalue(), err.getvalue()


class InactiveTests(unittest.TestCase):
    def test_every_writing_subcommand_refuses_unless_enabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "out"
            row = '{"task": "conformance"}'
            for argv in (
                ["discover", "--job", "checks", "--row", row, "--out", str(out)],
                [
                    "collect",
                    *("--job", "checks", "--row", row, "--discovery", temporary),
                    *("--obj-dir", temporary, "--out", str(out / "job.zip")),
                ],
                [
                    "collect-release-action",
                    *("--action", "release-gate", "--platform", "linux"),
                    *("--obj-dir", temporary, "--out", str(out / "job.zip")),
                ],
                [
                    "sign",
                    *SIGN,
                    *("--key-file", "k", "--retained-until", "1", "--out", str(out)),
                ],
            ):
                for environ in ({}, {"LITAI_RECEIPT_EVIDENCE": "true"}):
                    with self.subTest(argv=argv[0], environ=environ):
                        status, _, err = _run(argv, environ)
                        self.assertEqual(status, 2)
                        self.assertIn("inactive", err)
            self.assertFalse(out.exists())

    def test_sign_requires_an_explicit_key_file_even_when_enabled(self):
        status, _, err = _run(
            ["sign", *SIGN, *("--retained-until", "1", "--out", "o")],
            {"LITAI_RECEIPT_EVIDENCE": "enabled"},
        )
        self.assertEqual(status, 2)
        self.assertIn("--key-file", err)

    def test_the_evidence_run_flags_go_together_with_publish(self):
        base = ["sign", *SIGN, *("--key-file", "k", "--retained-until", "1")]
        for extra in (
            ["--release-plan", "plan.json", "--publish"],
            ["--check-output", "checked.json", "--publish"],
            ["--release-plan", "plan.json", "--check-output", "checked.json"],
        ):
            with self.subTest(extra=extra):
                status, out, err = _run(
                    [*base, *extra, "--out", "o"],
                    {"LITAI_RECEIPT_EVIDENCE": "enabled"},
                )
                self.assertEqual((status, out), (2, ""))
                self.assertIn("--release-plan and --check-output", err)
        status, out, err = _run(
            [*base, "--publish", "--check-target", "github", "--out", "o"],
            {"LITAI_RECEIPT_EVIDENCE": "enabled"},
        )
        self.assertEqual((status, out), (2, ""))
        self.assertIn("--check-target needs --release-plan", err)


class ProvisionTests(unittest.TestCase):
    def test_provision_writes_only_the_reviewed_trust_files(self):
        import json

        from literate_ai.security.evidence import Ed25519EvidenceSigner
        from literate_ai.security.evidence.trust import EvidenceTrustPolicy

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            key = root / "public.key"
            key.write_bytes(Ed25519EvidenceSigner(bytes(range(32))).public_key)
            argv = [
                "provision",
                *("--project", str(root / "project"), "--public-key-file", str(key)),
                *(
                    "--issuer",
                    "local:test",
                    "--repository",
                    "jordanhubbard/literate-ai",
                ),
                *("--store-url", "https://evidence.example.test/store"),
                *("--valid-from", "1000", "--valid-until", "2000"),
            ]
            status, _, err = _run(argv, {})
            self.assertEqual(status, 2)
            self.assertIn("inactive", err)
            status, out, err = _run(argv, {"LITAI_RECEIPT_EVIDENCE": "enabled"})
            self.assertEqual(status, 0, err)
            written = sorted(
                path.relative_to(root / "project").as_posix()
                for path in (root / "project").rglob("*")
                if path.is_file()
            )
            self.assertEqual(
                written,
                [
                    "release-evidence/policy.json",
                    "release-evidence/revocations.json",
                ],
            )
            policy = EvidenceTrustPolicy.from_dict(
                json.loads((root / "project/release-evidence/policy.json").read_text())
            )
            self.assertEqual(json.loads(out)["policy_identity"], policy.identity.uri)
            self.assertEqual(policy.signers[0].public_key, key.read_bytes())
            key.write_bytes(b"short")
            status, _, err = _run(argv, {"LITAI_RECEIPT_EVIDENCE": "enabled"})
            self.assertEqual(status, 2)


class WorkflowTests(unittest.TestCase):
    def test_discovery_jobs_run_only_when_enabled_and_never_skip_checks(self):
        jobs = WORKFLOW["jobs"]
        for name in ("receipt-evidence-discovery", "receipt-evidence-discovery-macos"):
            self.assertIn(GATE, jobs[name]["if"])
        self.assertEqual(
            jobs["receipt-evidence-discovery"]["strategy"]["matrix"],
            jobs["checks"]["strategy"]["matrix"],
        )
        for name, discovery in (
            ("checks", "receipt-evidence-discovery"),
            ("macos-qualification", "receipt-evidence-discovery-macos"),
        ):
            self.assertIn(discovery, jobs[name]["needs"])
            # The discovery result is not consulted, so a skipped or failed
            # discovery job never skips the executing job.
            self.assertNotIn(discovery, jobs[name]["if"])
            self.assertIn("needs.profile.result == 'success'", jobs[name]["if"])
            gated = [
                step
                for step in jobs[name]["steps"]
                if "receipt" in str(step.get("name", "")).lower()
            ]
            self.assertEqual(len(gated), 5 if name == "checks" else 3)
            for step in gated:
                self.assertIn(GATE, step["if"])
                self.assertIn(
                    "needs.profile.outputs.full_qualification == 'true'", step["if"]
                )

    def test_fresh_release_mode_is_selected_only_when_enabled(self):
        expected = (
            "${{ needs.profile.outputs.full_qualification == 'true' && "
            "vars.LITAI_RECEIPT_EVIDENCE == 'enabled' && '1' || '0' }}"
        )
        for job in ("checks", "macos-qualification"):
            steps = [
                step
                for step in WORKFLOW["jobs"][job]["steps"]
                if "PYTHON_TEST_RELEASE_EVIDENCE" in (step.get("env") or {})
            ]
            # checks: the conformance partitions, C++ native, and Rust native ladders.
            self.assertEqual(len(steps), 3 if job == "checks" else 1)
            for step in steps:
                self.assertEqual(step["env"]["PYTHON_TEST_RELEASE_EVIDENCE"], expected)


if __name__ == "__main__":
    unittest.main()
