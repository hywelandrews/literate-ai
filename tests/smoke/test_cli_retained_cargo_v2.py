"""Public CLI v2 retained-Cargo check, materialize, admit and refusal tests."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from literate_ai.cli import main
from literate_ai.contracts.identity import ContentIdentity, canonical_json_bytes
from literate_ai.contracts.retained_cargo_admission import (
    RetainedCargoAdmissionReceipt,
    RetainedCargoSourceRetirement,
)
from literate_ai.contracts.retained_cargo_admission_v2 import (
    RetainedCargoAdmissionReceiptV2,
)
from literate_ai.contracts.retained_cargo_test_evidence import (
    RetainedCargoTargetEvidenceV2,
)
from literate_ai.contracts.retained_cargo_test_protocol import (
    RetainedCargoExcludedProtocol,
    RetainedCargoLibtestProtocol,
)
from tests.support.fixtures_retained_cargo_scratch import scratch_review_fixture
from tests.support.fixtures_test_retained_cargo_import import blob


def _id(seed: str) -> ContentIdentity:
    return ContentIdentity.parse_uri(
        "sha256:" + hashlib.sha256(seed.encode()).hexdigest()
    )


class RetainedCargoCliV2Tests(unittest.TestCase):
    def _invoke(self, argv: list[str]) -> tuple[int, dict]:
        stdout, stderr = io.StringIO(), io.StringIO()
        code = main(argv, stdout=stdout, stderr=stderr)
        raw = stdout.getvalue() or stderr.getvalue()
        envelope = json.loads(raw)
        if code == 0 and isinstance(envelope, dict) and "result" in envelope:
            return code, envelope["result"]
        return code, envelope

    def _base_v2_setup(self, base: Path, *, with_exclusion: bool = False):
        self.enterContext(patch("literate_ai.cli.dispatch.maybe_host_self_update"))
        isolated_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("LITAI_") and k not in {"CARGO_HOME", "RUSTUP_HOME"}
        }
        self.enterContext(patch.dict(os.environ, isolated_env, clear=True))
        fixture_override = None
        perm = _id("cli-exclusion-permission")
        if with_exclusion:
            from tests.support.fixtures_test_retained_cargo_import import (
                RetainedCargoImportTests,
            )

            fixture_override = RetainedCargoImportTests()
            fixture_override.setUp()
            self.addCleanup(fixture_override.doCleanups)
            fixture_override.protocols = {
                (".", "consumer", ("lib",)): RetainedCargoLibtestProtocol(
                    ("reviewed_case",), ()
                ),
                ("pkgs/alpha", "alpha", ("lib",)): RetainedCargoExcludedProtocol(
                    "excluded by reviewed gate authority", perm
                ),
            }
        reviewed, fixture = self.enterContext(
            scratch_review_fixture(base, with_provider=True, fixture=fixture_override)
        )
        root = reviewed.project.root
        workspace = root / reviewed.plan.common.workspace_root
        (workspace / "Cargo.toml").write_bytes(b"workspace")
        (workspace / "Cargo.lock").write_bytes(b"lock")
        store_id = reviewed.binding.common.source_store_id
        archive = root / "qualified.zip"
        archive.write_bytes(fixture.archive)
        binding_bytes = (root / "review/binding.json").read_bytes()
        policy_bytes = (root / "review/policy.json").read_bytes()
        tests_bytes = (root / "review/tests.json").read_bytes()

        provider_reader = self.enterContext(
            patch(
                "literate_ai.cli.retained_cargo.read_retained_provider_authority",
                return_value=SimpleNamespace(),
            )
        )
        native = SimpleNamespace(require_unchanged=lambda: None)
        self.enterContext(
            patch(
                "literate_ai.cli.retained_cargo.read_retained_provider_native",
                return_value=native,
            )
        )

        def compose(rev, nat, *, reviewed_binding_identity, configured_store_id):
            self.assertEqual(rev.binding.identity, reviewed.binding.identity)
            self.assertEqual(reviewed_binding_identity, reviewed.binding.identity)
            self.assertEqual(configured_store_id, store_id)
            rev.require_unchanged()
            nat.require_unchanged()
            from literate_ai.adapters.retained_cargo_import_v2 import (
                RetainedCargoCurrentInputsV2,
            )

            current_common = replace(
                fixture.inputs,
                importer_project_id=rev.project.definition.project_id,
                reviewed_binding_identity=rev.binding.identity,
                configured_store_id=store_id,
                current_gates=rev.policy.commands,
                require_unchanged=rev.require_unchanged,
            )
            return RetainedCargoCurrentInputsV2(rev, current_common)

        self.enterContext(
            patch(
                "literate_ai.cli.retained_cargo.compose_retained_cargo_current_inputs_v2",
                side_effect=compose,
            )
        )
        common_args = [
            "--project",
            str(root),
            "--binding",
            "review/binding.json",
            "--plan",
            "review/plan.json",
            "--gates",
            "review/policy.json",
            "--tests",
            "review/tests.json",
            "--reviewed-binding",
            blob(binding_bytes).identity,
            "--binding-size",
            str(len(binding_bytes)),
            "--reviewed-gates",
            blob(policy_bytes).identity,
            "--gate-size",
            str(len(policy_bytes)),
            "--provider-project",
            str(root),
            "--provider-component",
            "components/provider",
            "--provider-profile",
            "profile.json",
            "--provider-id",
            "fixture",
            "--archive",
            str(archive),
            "--store-id",
            store_id,
        ]
        return reviewed, fixture, common_args, tests_bytes, provider_reader, perm

    def test_v2_cli_check_and_materialize_and_refusals(self):
        with tempfile.TemporaryDirectory() as directory:
            reviewed, fixture, common_args, tests_bytes, provider_reader, _ = (
                self._base_v2_setup(Path(directory).resolve())
            )
            root = reviewed.project.root

            # 1. Check before materialization reports missing packages cleanly.
            code, payload = self._invoke(
                ["project", "retained-cargo", "check", *common_args]
            )
            self.assertEqual(code, 0, payload)
            self.assertEqual(
                payload["schema"], "literate-ai/retained-cargo-provisioning@2"
            )
            self.assertEqual(payload["operation"], "check")
            self.assertEqual(payload["verified_present_packages"], 0)
            self.assertEqual(
                payload["missing_packages"],
                len(reviewed.binding.common.destinations),
            )
            self.assertFalse(payload["importer_admission"])
            self.assertFalse((root / "pkgs").exists())

            # 2. Materialize provisions packages under live wrapper/scratch custody.
            code, payload = self._invoke(
                ["project", "retained-cargo", "materialize", *common_args]
            )
            self.assertEqual(code, 0, payload)
            self.assertEqual(
                payload["schema"], "literate-ai/retained-cargo-provisioning@2"
            )
            self.assertEqual(payload["operation"], "materialize")
            self.assertEqual(
                payload["verified_present_packages"],
                len(reviewed.binding.common.destinations),
            )
            self.assertEqual(payload["missing_packages"], 0)
            self.assertFalse(payload["consumer_gates_executed"])
            self.assertFalse(payload["importer_admission"])
            for _, rel in reviewed.binding.common.destinations:
                self.assertTrue((root / rel / "source" / "Cargo.toml").is_file())

            # 3. Check after materialization verifies all present packages.
            code, payload = self._invoke(
                [
                    "project",
                    "retained-cargo",
                    "check",
                    *common_args,
                    "--reviewed-tests",
                    blob(tests_bytes).identity,
                    "--tests-size",
                    str(len(tests_bytes)),
                ]
            )
            self.assertEqual(code, 0, payload)
            self.assertEqual(
                payload["verified_present_packages"],
                len(reviewed.binding.common.destinations),
            )
            self.assertEqual(payload["missing_packages"], 0)

            # 4. Omitting --tests for v2 fails closed before provider discovery.
            provider_reader.reset_mock()
            no_tests = [
                arg
                for idx, arg in enumerate(common_args)
                if arg != "--tests" and (idx == 0 or common_args[idx - 1] != "--tests")
            ]
            code, payload = self._invoke(
                ["project", "retained-cargo", "check", *no_tests]
            )
            self.assertNotEqual(code, 0)
            self.assertEqual(payload["error"]["code"], "retained.cargo.refused")
            provider_reader.assert_not_called()

            # 5. Tampered --reviewed-tests fails closed before provider discovery.
            provider_reader.reset_mock()
            code, payload = self._invoke(
                [
                    "project",
                    "retained-cargo",
                    "check",
                    *common_args,
                    "--reviewed-tests",
                    _id("wrong-tests").uri,
                    "--tests-size",
                    str(len(tests_bytes)),
                ]
            )
            self.assertNotEqual(code, 0)
            self.assertEqual(payload["error"]["code"], "retained.cargo.refused")
            provider_reader.assert_not_called()

            # 6. Unknown binding schema fails closed before provider discovery.
            provider_reader.reset_mock()
            bad_binding = canonical_json_bytes({"schema": "literate-ai/unknown@99"})
            (root / "review/bad-binding.json").write_bytes(bad_binding)
            bad_args = list(common_args)
            bad_args[bad_args.index("review/binding.json")] = "review/bad-binding.json"
            bad_args[
                bad_args.index(
                    blob((root / "review/binding.json").read_bytes()).identity
                )
            ] = blob(bad_binding).identity
            bad_args[
                bad_args.index(str(len((root / "review/binding.json").read_bytes())))
            ] = str(len(bad_binding))
            code, payload = self._invoke(
                ["project", "retained-cargo", "check", *bad_args]
            )
            self.assertNotEqual(code, 0)
            self.assertEqual(payload["error"]["code"], "retained.cargo.refused")
            provider_reader.assert_not_called()

    def test_v2_cli_admit_composes_retirement_exclusion_authority_and_registry_sources(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            reviewed, fixture, common_args, tests_bytes, _, perm = self._base_v2_setup(
                Path(directory).resolve(), with_exclusion=True
            )
            root = reviewed.project.root
            retirement = RetainedCargoSourceRetirement(
                importer_project_id=reviewed.project.definition.project_id,
                binding_identity=reviewed.binding.identity,
                retired_roots=("legacy/retired-crate",),
            )
            retirement_bytes = canonical_json_bytes(retirement.to_dict())
            (root / "review/retirement.json").write_bytes(retirement_bytes)
            exclusion_doc = canonical_json_bytes(
                {
                    "schema": "literate-ai/retained-cargo-exclusion-authority@2",
                    "importer_project_id": reviewed.project.definition.project_id,
                    "binding_identity": reviewed.binding.identity.uri,
                    "gate_policy_identity": reviewed.policy.identity.uri,
                    "permissions": [
                        {
                            "permission_identity": perm.uri,
                            "reason": "reviewed hardware exclusion",
                        }
                    ],
                }
            )
            (root / "review/exclusions.json").write_bytes(exclusion_doc)

            captured_kwargs = {}

            def fake_admit(
                materialized,
                *,
                retirement_authority,
                acknowledge_source_retirement,
                consumer_inputs,
                **execution,
            ):
                captured_kwargs["ack"] = acknowledge_source_retirement
                captured_kwargs["registry_sources"] = execution["registry_sources"]
                captured_kwargs["offline"] = execution["offline"]
                reader = execution["read_exclusion_permission"]
                self.assertIsNotNone(reader)
                self.assertEqual(reader(perm), perm)
                with self.assertRaises(ValueError):
                    reader(_id("unauthorized-perm"))
                all_obs = []
                outcomes = []
                for idx, t in enumerate(reviewed.inventory.targets):
                    if isinstance(t.protocol, RetainedCargoExcludedProtocol):
                        outcomes.append(
                            RetainedCargoTargetEvidenceV2(
                                t.package_root,
                                t.target_name,
                                t.target_kinds,
                                "excluded",
                                (),
                                (),
                                (),
                                perm,
                            )
                        )
                    else:
                        pair = (_id(f"obs-{idx}-list"), _id(f"obs-{idx}-run"))
                        all_obs.extend(pair)
                        outcomes.append(
                            RetainedCargoTargetEvidenceV2(
                                t.package_root,
                                t.target_name,
                                t.target_kinds,
                                "libtest",
                                t.protocol.must_run,
                                t.protocol.ignored,
                                pair,
                                None,
                            )
                        )
                return RetainedCargoAdmissionReceiptV2(
                    RetainedCargoAdmissionReceipt(
                        binding_identity=reviewed.binding.identity,
                        workspace_plan_identity=reviewed.plan.identity,
                        gate_policy_identity=reviewed.policy.identity,
                        test_inventory_identity=reviewed.inventory.identity,
                        source_retirement_identity=retirement_authority.retirement.identity,
                        consumer_inputs_identity=_id("consumer-inputs"),
                        qualification_identity=reviewed.binding.common.qualification_identity,
                        command_observation_identities=tuple(all_obs),
                    ),
                    reviewed.policy.input_custody.identity,
                    tuple(outcomes),
                )

            with (
                patch(
                    "literate_ai.cli.retained_cargo._discover_gate_tools",
                    return_value=(object(), object(), {"cargo": object()}),
                ),
                patch(
                    "literate_ai.cli.retained_cargo.read_retained_cargo_execution_inputs_v2",
                    return_value=object(),
                ),
                patch(
                    "literate_ai.cli.retained_cargo.admit_retained_cargo_consumer_v2",
                    side_effect=fake_admit,
                ),
            ):
                admit_args = [
                    "project",
                    "retained-cargo",
                    "admit",
                    *common_args,
                    "--reviewed-tests",
                    blob(tests_bytes).identity,
                    "--tests-size",
                    str(len(tests_bytes)),
                    "--retirement",
                    "review/retirement.json",
                    "--reviewed-retirement",
                    blob(retirement_bytes).identity,
                    "--retirement-size",
                    str(len(retirement_bytes)),
                    "--exclusion-permissions",
                    "review/exclusions.json",
                    "--reviewed-exclusion-permissions",
                    blob(exclusion_doc).identity,
                    "--exclusion-permissions-size",
                    str(len(exclusion_doc)),
                    "--registry-source",
                    "corp=sparse+https://registry.example.invalid/index/",
                    "--offline",
                    "--allow-host-execution",
                    "--acknowledge-source-retirement",
                ]
                code, payload = self._invoke(admit_args)
                self.assertEqual(code, 0, payload)
                self.assertEqual(
                    payload["schema"], "literate-ai/retained-cargo-provisioning@2"
                )
                self.assertTrue(payload["consumer_gates_executed"])
                self.assertTrue(payload["importer_admission"])
                self.assertTrue(payload["source_retirement"])
                self.assertEqual(
                    payload["admission_receipt"]["schema"],
                    "literate-ai/retained-cargo-admission-receipt@2",
                )
                self.assertEqual(
                    captured_kwargs["registry_sources"],
                    {"corp": "sparse+https://registry.example.invalid/index/"},
                )
                self.assertTrue(captured_kwargs["offline"])
                self.assertTrue(captured_kwargs["ack"])


if __name__ == "__main__":
    unittest.main()
