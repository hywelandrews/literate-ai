"""Authoring reuse binds immutable bytes and preserves the live custody boundary."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters import retained_project_authoring as authoring
from literate_ai.adapters import retained_project_inputs as inputs
from literate_ai.adapters.retained_project_authoring import (
    RetainedProjectAuthoringCheckpoint,
)
from literate_ai.cli import main
from literate_ai.contracts.identity import canonical_json_bytes
from literate_ai.contracts.retained_project import (
    RetainedProjectLimits,
    RetainedProjectTreePolicy,
)


class RetainedProjectAuthoringTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.root = self.base / "tree"
        self.roots = {"docs": "documentation", "src": "source"}
        for directory in self.roots:
            (self.root / directory).mkdir(parents=True)
        self.guide = self.root / "docs/guide.md"
        self.unit = self.root / "src/unit.c"
        self.guide.write_bytes(b"old docs")
        self.unit.write_bytes(b"source")
        self.limits = RetainedProjectLimits(10_000, 1000, 1_000_000)
        self.measurements = {}

    def mark_immutable(self, path, contents):
        # Model the output of the kernel measurement for an immutable inode.
        # Tests replace files or explicitly withhold the key for mutable files.
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
        self.measurements[info.st_dev, info.st_ino] = hashlib.sha256(
            b"fsverity-fixture:" + contents
        ).hexdigest()

    def measure(self, descriptor):
        info = os.fstat(descriptor)
        return self.measurements.get((info.st_dev, info.st_ino))

    def author(self, prior=None, **kwargs):
        with patch.object(authoring, "_measure_fsverity", self.measure):
            return authoring.author_retained_project_inputs(
                self.root,
                self.roots,
                self.limits,
                prior=prior,
                expected_prior_identity=prior.identity if prior is not None else None,
                **kwargs,
            )

    def full(self, **kwargs):
        return inputs.discover_retained_project_inputs(
            self.root, self.roots, self.limits, **kwargs
        )

    def assert_full_parity(self, result, **kwargs):
        full = self.full(**kwargs)
        self.assertEqual(result.checkpoint.manifest, full)
        self.assertEqual(result.checkpoint.manifest.identity, full.identity)

    def test_large_refresh_reads_only_the_edited_document(self):
        files = 4096
        self.mark_immutable(self.unit, b"source")
        for index in range(files - 2):
            path = self.root / "src" / f"file-{index:05}.c"
            data = str(index).encode()
            path.write_bytes(data)
            self.mark_immutable(path, data)
        prior = self.author().checkpoint
        self.guide.write_bytes(b"new docs")
        stream = inputs._stream_file_bytes
        with patch.object(inputs, "_stream_file_bytes", wraps=stream) as observed:
            refreshed = self.author(prior)
            self.assertEqual(observed.call_count, 3)
        self.assertEqual(refreshed.stream_observations, 3)
        self.assertEqual(refreshed.reused_files, files - 1)
        with patch.object(inputs, "_stream_file_bytes", wraps=stream) as observed:
            self.assert_full_parity(refreshed)
            self.assertEqual(observed.call_count, 3 * files)
        manifest = refreshed.checkpoint.manifest
        guide = next(
            member for member in manifest.members if member.path == "docs/guide.md"
        )
        self.assertEqual(guide.sha256, hashlib.sha256(b"new docs").hexdigest())

    def test_same_size_and_restored_mtime_cannot_authorize_reuse(self):
        prior = self.author().checkpoint
        before = self.guide.stat()
        self.guide.write_bytes(b"new docs")
        os.utime(self.guide, ns=(before.st_atime_ns, before.st_mtime_ns))
        refreshed = self.author(prior)
        self.assertEqual(refreshed.reused_files, 0)
        self.assertEqual(refreshed.stream_observations, 6)
        self.assertNotEqual(
            prior.manifest.identity, refreshed.checkpoint.manifest.identity
        )
        self.assert_full_parity(refreshed)

    def test_new_immutable_content_is_streamed_before_its_binding_is_saved(self):
        self.mark_immutable(self.unit, b"source")
        self.mark_immutable(self.guide, b"old docs")
        prior = self.author().checkpoint
        replacement = self.base / "replacement"
        replacement.write_bytes(b"new docs")
        self.mark_immutable(replacement, b"new docs")
        replacement.replace(self.guide)
        refreshed = self.author(prior)
        self.assertEqual(refreshed.reused_files, 1)
        self.assertEqual(refreshed.stream_observations, 1)
        self.assertNotEqual(
            dict(prior.fsverity)["docs/guide.md"],
            dict(refreshed.checkpoint.fsverity)["docs/guide.md"],
        )
        self.assert_full_parity(refreshed)

    @unittest.skipIf(os.name == "nt", "faithful topology requires POSIX")
    def test_refresh_recomputes_selection_modes_roles_and_topology(self):
        self.mark_immutable(self.unit, b"source")
        self.guide.with_name("obsolete.md").write_bytes(b"old")
        alias = self.unit.with_name("zz-alias.c")
        os.link(self.unit, alias)
        link = self.unit.with_name("selected.c")
        link.symlink_to("unit.c")
        faithful = RetainedProjectTreePolicy()
        prior = self.author(
            allow_internal_symlinks=True, tree_policy=faithful
        ).checkpoint

        self.guide.write_bytes(b"updated")
        self.guide.with_name("obsolete.md").unlink()
        self.guide.with_name("added.md").write_bytes(b"new")
        self.guide.with_name("empty").mkdir()
        self.unit.chmod(0o755)
        alias.unlink()
        alias = self.unit.with_name("first.c")
        os.link(self.unit, alias)
        link.unlink()
        link.symlink_to("first.c")
        self.roots["src"] = "build-definition"
        self.limits = RetainedProjectLimits(120, 800, 900)
        options = dict(
            allow_internal_symlinks=True,
            tree_policy=RetainedProjectTreePolicy(case_sensitive=True),
            executable_paths=("src/unit.c",),
        )
        refreshed = self.author(prior, **options)
        self.assertEqual(refreshed.reused_files, 1)
        self.assert_full_parity(refreshed, **options)
        members = {
            member.path: member for member in refreshed.checkpoint.manifest.members
        }
        self.assertEqual(members["src/unit.c"].hardlink_target, "src/first.c")
        self.assertEqual(members["src/unit.c"].mode, 0o755)
        self.assertEqual(members["src/unit.c"].role, "build-definition")
        self.assertEqual(members["src/selected.c"].symlink_target, "first.c")
        with self.assertRaisesRegex(ValueError, "redirected"):
            self.author(prior, tree_policy=faithful)
        with self.assertRaisesRegex(ValueError, "inadmissible"):
            self.limits = RetainedProjectLimits(120, 1, 900)
            self.author(prior, **options)

    def test_full_verification_and_snapshot_do_not_use_authoring_measurements(self):
        self.mark_immutable(self.unit, b"source")
        manifest = self.author().checkpoint.manifest
        with patch.object(authoring, "_measure_fsverity", side_effect=AssertionError):
            inputs.verify_retained_project_inputs(self.root, manifest)
            inputs.capture_retained_project_inputs(
                self.root, manifest, self.base / "snapshot"
            )
            self.unit.write_bytes(b"edited")
            with self.assertRaisesRegex(ValueError, "bytes or"):
                inputs.verify_retained_project_inputs(self.root, manifest)
            with self.assertRaisesRegex(ValueError, "bytes or"):
                inputs.capture_retained_project_inputs(
                    self.root, manifest, self.base / "bad"
                )
        self.assertFalse((self.base / "bad").exists())

    def test_changed_measurement_during_authoring_refuses(self):
        self.mark_immutable(self.unit, b"source")
        prior = self.author().checkpoint
        key = dict(prior.fsverity)["src/unit.c"]
        measurements = iter((key, None))

        def measure(descriptor):
            return next(measurements) if self.measure(descriptor) is not None else None

        with (
            patch.object(authoring, "_measure_fsverity", measure),
            self.assertRaisesRegex(ValueError, "identity changed during authoring"),
        ):
            authoring.author_retained_project_inputs(
                self.root,
                self.roots,
                self.limits,
                prior=prior,
                expected_prior_identity=prior.identity,
            )

    def test_cli_refuses_stale_and_invalid_data_and_preserves_previous_checkpoint(self):
        prior_file = self.base / "first.json"
        new_file = self.base / "next.json"
        arguments = [
            "--json",
            "project",
            "retained-inputs",
            str(self.root),
            "--root",
            "docs",
            "documentation",
            "--root",
            "src",
            "source",
            "--max-entries",
            "99",
            "--max-file-bytes",
            "1000",
            "--max-total-bytes",
            "2000",
        ]

        def invoke(output, *extra):
            result, errors = io.StringIO(), io.StringIO()
            status = main(
                [*arguments, "--output", str(output), *extra],
                stdout=result,
                stderr=errors,
            )
            return status, json.loads(result.getvalue() or errors.getvalue())

        with patch.object(authoring, "_measure_fsverity", self.measure):
            status, response = invoke(prior_file)
            self.assertEqual(status, 0, response)
            expected = response["result"]["checkpoint_identity"]
            saved = prior_file.read_bytes()
            prior = RetainedProjectAuthoringCheckpoint.from_dict(json.loads(saved))
            self.assertEqual(prior.identity.uri, expected)
            self.assertEqual(
                prior.manifest.identity.uri, response["result"]["manifest_identity"]
            )
            self.guide.write_bytes(b"new docs")
            self.assertNotEqual(
                invoke(
                    new_file,
                    "--prior",
                    str(prior_file),
                    "--expected-prior-identity",
                    "sha256:" + "0" * 64,
                )[0],
                0,
            )
            corrupt = self.base / "corrupt.json"
            value = prior.to_dict()
            value["fsverity"] = {"src/missing.c": "1" * 64}
            corrupt.write_bytes(canonical_json_bytes(value))
            self.assertNotEqual(
                invoke(
                    new_file,
                    "--prior",
                    str(corrupt),
                    "--expected-prior-identity",
                    expected,
                )[0],
                0,
            )
            self.assertNotEqual(invoke(new_file, "--prior", str(prior_file))[0], 0)
            self.assertNotEqual(invoke(prior_file)[0], 0)
            self.assertFalse(new_file.exists())
            valid = ("--prior", str(prior_file), "--expected-prior-identity", expected)
            self.guide.write_bytes(b"x" * 1001)
            self.assertNotEqual(invoke(new_file, *valid)[0], 0)
            self.assertFalse(new_file.exists())
            self.guide.write_bytes(b"new docs")
            status, response = invoke(new_file, *valid)
            self.assertEqual(status, 0, response)
            self.assertNotEqual(
                response["result"]["manifest_identity"], prior.manifest.identity.uri
            )
            self.assertEqual(prior_file.read_bytes(), saved)

    @unittest.skipUnless(sys.platform == "linux", "Linux fs-verity ioctl")
    def test_fsverity_uses_kernel_filesystem_and_validates_ioctl_result(self):
        import fcntl

        def native_filesystem(_descriptor, metadata):
            metadata[0] = 0xEF53
            return 0

        def userspace_filesystem(_descriptor, metadata):
            metadata[0] = 0x65735546  # FUSE_SUPER_MAGIC
            return 0

        def ioctl(descriptor, request, buffer):
            self.assertEqual((descriptor, request), (42, 0xC0046686))
            self.assertEqual(struct.unpack_from("=HH", buffer), (0, 64))
            struct.pack_into("=HH32s", buffer, 0, 1, 32, b"x" * 32)

        with (
            patch.object(authoring, "_native_fstatfs", return_value=native_filesystem),
            patch.object(fcntl, "ioctl", side_effect=ioctl) as measured,
        ):
            self.assertEqual(authoring._measure_fsverity(42), (b"x" * 32).hex())
            measured.side_effect = OSError(errno.ENODATA, "unsealed")
            self.assertIsNone(authoring._measure_fsverity(42))
            measured.side_effect = AssertionError
            with patch.object(
                authoring, "_native_fstatfs", return_value=userspace_filesystem
            ):
                self.assertIsNone(authoring._measure_fsverity(42))

    @unittest.skipUnless(sys.platform == "linux", "Linux fs-verity ioctl")
    def test_native_fsverity_when_supported(self):
        import fcntl

        with self.unit.open("rb") as stream:
            try:
                # FS_IOC_ENABLE_VERITY with the kernel's SHA-256 defaults.
                fcntl.ioctl(stream, 0x40806685, struct.pack("=II120x", 1, 1))
            except OSError as error:
                if error.errno in (errno.ENOTTY, errno.EOPNOTSUPP, errno.ENOSYS):
                    self.skipTest("temporary filesystem does not support fs-verity")
                raise
        prior = authoring.author_retained_project_inputs(
            self.root, self.roots, self.limits
        )
        self.assertIn("src/unit.c", dict(prior.checkpoint.fsverity))
        self.guide.write_bytes(b"new docs")
        refreshed = authoring.author_retained_project_inputs(
            self.root,
            self.roots,
            self.limits,
            prior=prior.checkpoint,
            expected_prior_identity=prior.checkpoint.identity,
        )
        self.assertEqual(refreshed.reused_files, 1)
        self.assertEqual(refreshed.stream_observations, 3)
        self.assert_full_parity(refreshed)
