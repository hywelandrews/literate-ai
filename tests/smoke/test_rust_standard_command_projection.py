"""Live Rust library consumers and import custody under Standard commands."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from literate_ai.adapters.standard_project import (
    _STANDARD_LIBRARY_IMPORT_DRIVER,
    _STANDARD_LIBRARY_TEST_DRIVER,
    _encoded_library_import_surface,
)
from literate_ai.contracts import (
    LibraryCapabilityImport,
    LibraryImportSurface,
    canonical_identity,
)
from tests.smoke.test_standard_command_projection import _run_library_driver


class RustStandardCommandProjectionTests(unittest.TestCase):
    def test_rust_import_ignores_unrelated_caller_cargo_configuration(self) -> None:
        cargo = shutil.which("cargo")
        rustc = shutil.which("rustc")
        if cargo is None or rustc is None:
            self.skipTest("native Cargo/rustc is unavailable")
        surface = LibraryImportSurface(
            "rust",
            "fixture_library",
            (
                LibraryCapabilityImport(
                    "fixture.logic",
                    canonical_identity({"interface": "rust-consumer-cwd"}),
                    "fixture_library::logic",
                    ("value",),
                ),
            ),
        )
        with (
            tempfile.TemporaryDirectory(prefix="litai-caller-") as caller_raw,
            tempfile.TemporaryDirectory(prefix="litai-consumer-") as consumer_raw,
        ):
            caller = Path(caller_raw)
            consumer = Path(consumer_raw)
            work = caller / "work"
            work.mkdir()
            marker = caller / "wrapper-used"
            wrapper = caller / (
                "caller-tripwire.exe" if os.name == "nt" else "caller-tripwire"
            )
            wrapper_source = caller / "tripwire.rs"
            wrapper_source.write_text(
                'fn main() { let path = std::env::var_os("LITAI_TEST_CARGO_TRIPWIRE")'
                '.expect("fixture marker"); std::fs::write(path, b"called")'
                '.expect("fixture write"); std::process::exit(86); }\n',
                encoding="utf-8",
            )
            subprocess.run(
                [
                    rustc,
                    "--crate-name",
                    "caller_tripwire",
                    str(wrapper_source),
                    "-o",
                    str(wrapper),
                ],
                capture_output=True,
                check=True,
                timeout=60,
            )
            config = caller / ".cargo/config.toml"
            config.parent.mkdir()
            config_text = "[build]\nrustc-wrapper = " + json.dumps(str(wrapper)) + "\n"
            config.write_text(config_text, encoding="utf-8")
            export = consumer / "artifact/library"
            package = export / "source"
            (package / "src").mkdir(parents=True)
            manifest = package / "Cargo.toml"
            manifest.write_text(
                '[package]\nname="fixture-library"\nversion="0.0.0"\nedition="2021"\n',
                encoding="utf-8",
            )
            library = package / "src/lib.rs"
            library.write_text(
                "pub mod logic { pub fn value() -> u8 { 7 } }\n", encoding="utf-8"
            )
            admitted_source = {path: path.read_bytes() for path in (manifest, library)}
            cargo_home = consumer / "cargo-home"
            cargo_home.mkdir()
            environment = dict(os.environ)
            environment.update(
                CARGO_HOME=str(cargo_home),
                TMPDIR=str(consumer),
                TMP=str(consumer),
                TEMP=str(consumer),
                LITAI_TEST_CARGO_TRIPWIRE=str(marker),
            )
            # The fixture chooses its hostile wrapper through Cargo configuration.
            # Do not let an operator's wrapper environment mask that tripwire.
            environment.pop("RUSTC_WRAPPER", None)
            environment.pop("RUSTC_WORKSPACE_WRAPPER", None)
            hostile = subprocess.run(
                [cargo, "check", "--offline", "--manifest-path", str(manifest)],
                cwd=work,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(hostile.returncode, 0)
            self.assertEqual(marker.read_bytes(), b"called")
            marker.unlink()
            imported = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    _STANDARD_LIBRARY_IMPORT_DRIVER,
                    "rust",
                    json.dumps([cargo]),
                    _encoded_library_import_surface(surface),
                    str(export),
                    "source/Cargo.toml",
                    str(export.parent),
                ],
                cwd=work,
                env=environment,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(imported.returncode, 0, imported.stderr)
            self.assertEqual(
                json.loads(imported.stdout)["capabilities"], ["fixture.logic"]
            )
            self.assertFalse(marker.exists(), "unrelated caller wrapper was invoked")
            self.assertEqual(config.read_text(encoding="utf-8"), config_text)
            self.assertEqual(
                {path: path.read_bytes() for path in admitted_source}, admitted_source
            )

    def test_rust_library_verifier_compiles_exact_path_consumer(self) -> None:
        cargo = shutil.which("cargo")
        if cargo is None:
            self.skipTest("Cargo is unavailable")
        surface = LibraryImportSurface(
            "rust",
            "fixture_library",
            (
                LibraryCapabilityImport(
                    "fixture.logic",
                    canonical_identity({"interface": "rust-library"}),
                    "fixture_library::logic",
                    ("value",),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as temporary:
            export = Path(temporary) / "artifact" / "library"
            package = export / "source"
            (package / "src/bin").mkdir(parents=True)
            (package / "Cargo.toml").write_text(
                '[package]\nname="fixture-library"\nversion="0.0.0"\n'
                'edition="2021"\n[[bin]]\nname="litai-test"\n'
                'path="src/bin/litai-test.rs"\n',
                encoding="utf-8",
            )
            library = package / "src/lib.rs"
            library.write_text(
                "pub mod logic { pub const value: u8 = 7; }\n", encoding="utf-8"
            )
            (package / "src/bin/litai-test.rs").write_text(
                'fn main(){println!(r#"{{"schema":'
                '"literate-ai/generated-test-results@1","cases":[{{'
                '"case_id":"fixture-example","outcome":"passed"}}]}}"#);}\n',
                encoding="utf-8",
            )
            subprocess.run(
                [
                    cargo,
                    "generate-lockfile",
                    "--manifest-path",
                    str(package / "Cargo.toml"),
                ],
                check=True,
                capture_output=True,
            )
            tested = _run_library_driver(
                _STANDARD_LIBRARY_TEST_DRIVER,
                "rust",
                cargo,
                export,
                surface,
                test=True,
            )
            self.assertEqual(tested.returncode, 0, tested.stderr)
            imported = _run_library_driver(
                _STANDARD_LIBRARY_IMPORT_DRIVER,
                "rust",
                cargo,
                export,
                surface,
                test=False,
            )
            self.assertEqual(imported.returncode, 0, imported.stderr)
            overlapping = LibraryImportSurface(
                "rust",
                surface.package,
                (
                    *surface.capabilities,
                    LibraryCapabilityImport(
                        "fixture.protocol",
                        canonical_identity({"interface": "rust-protocol"}),
                        "fixture_library::logic",
                        ("value",),
                    ),
                ),
            )
            shared = _run_library_driver(
                _STANDARD_LIBRARY_IMPORT_DRIVER,
                "rust",
                cargo,
                export,
                overlapping,
                test=False,
            )
            self.assertEqual(shared.returncode, 0, shared.stderr)
            self.assertEqual(
                json.loads(shared.stdout)["capabilities"],
                ["fixture.logic", "fixture.protocol"],
            )
            library.write_text("pub mod logic { pub const other: u8 = 7; }\n")
            rejected = _run_library_driver(
                _STANDARD_LIBRARY_IMPORT_DRIVER,
                "rust",
                cargo,
                export,
                overlapping,
                test=False,
            )
            self.assertNotEqual(rejected.returncode, 0)
