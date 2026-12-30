"""Genuine 3-library Rust diamond retained-Cargo admission & retirement E2E.

Split from ``test_authored_diamond_qualification_e2e.py`` so full retained-Cargo
consumer admission (metadata, patches, gates, libtest, and source retirement)
can execute in parallel on a separate CI shard from the replay, materialization,
and negative-refusal journey.
"""

from __future__ import annotations

import shutil
import unittest

from literate_ai.contracts.authored_retained_cargo import (
    AuthoredRetainedCargoAdmissionReceipt,
)
from tests.critical.test_authored_diamond_qualification_e2e import (
    AuthoredDiamondE2ETestBase,
    _create_retained_cargo_consumer,
    _invoke_cli,
)


class AuthoredDiamondRetainedAdmitE2ETests(AuthoredDiamondE2ETestBase):
    def test_genuine_diamond_retained_cargo_admit_and_retirement_refusals(
        self,
    ) -> None:
        reference, archive_bytes, _relocated_dir, relocated_archive = (
            self._qualify_and_relocate_diamond()
        )

        # Admit on a clean consumer: metadata, patches, gates, libtest, retirement.
        consumer_admit = self.base / "consumer-admit"
        consumer_admit.mkdir()
        admit_meta = _create_retained_cargo_consumer(
            consumer_admit,
            reference=reference,
            archive_bytes=archive_bytes,
            cargo_home=self.cargo_home,
            env=self.model_free_env,
        )

        # Refuse admit without --allow-host-execution or retirement ack.
        for drop_flag in ("--allow-host-execution", "--acknowledge-source-retirement"):
            bad_argv = [
                arg
                for arg in self._retained_argv(
                    "admit", consumer_admit, relocated_archive, admit_meta
                )
                if arg != drop_flag
            ]
            bad_code, _ = _invoke_cli(bad_argv, env=self.model_free_env)
            self.assertNotEqual(bad_code, 0)

        # Refuse admit if the retired legacy source root still exists.
        legacy_root = consumer_admit / "retired/old_diamond_crate"
        legacy_root.mkdir(parents=True)
        (legacy_root / "lib.rs").write_text("// still here\n", encoding="utf-8")
        bad_code, _ = _invoke_cli(
            self._retained_argv("admit", consumer_admit, relocated_archive, admit_meta),
            env=self.model_free_env,
        )
        self.assertNotEqual(bad_code, 0)
        shutil.rmtree(consumer_admit / "retired")
        # Reset consumer_admit cleanly (scratch was reserved before refusal).
        shutil.rmtree(consumer_admit)
        consumer_admit.mkdir()
        admit_meta = _create_retained_cargo_consumer(
            consumer_admit,
            reference=reference,
            archive_bytes=archive_bytes,
            cargo_home=self.cargo_home,
            env=self.model_free_env,
        )

        code, admit_res = _invoke_cli(
            self._retained_argv("admit", consumer_admit, relocated_archive, admit_meta),
            env=self.model_free_env,
        )
        self.assertEqual(code, 0, admit_res)
        self.assertEqual(admit_res["origin"], "authored")
        self.assertTrue(admit_res["consumer_gates_executed"])
        self.assertTrue(admit_res["importer_admission"])
        self.assertTrue(admit_res["source_retirement"])
        receipt = AuthoredRetainedCargoAdmissionReceipt.from_dict(
            admit_res["admission_receipt"]
        )
        receipt.require_declarations(
            admit_meta["binding"],
            admit_meta["plan"],
            admit_meta["policy"],
            admit_meta["inventory"],
        )
        self.assertGreaterEqual(receipt.coverage_counts["passed_cases"], 7)
        self.assertEqual(self.cli.executions, self._expected_cli_executions)


if __name__ == "__main__":
    unittest.main()
