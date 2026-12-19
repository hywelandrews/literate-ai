"""Unit and concurrency tests for filesystem-portable NFS locking (LOCK-NFS-001)."""

from __future__ import annotations

import errno
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from literate_ai import _portable_lock as portable_lock
from literate_ai._cache_lock import CacheLockError, exclusive_cache_lock
from literate_ai.adapters.host_self_update import (
    release_exclusive_lock,
    try_exclusive_lock,
)
from literate_ai.adapters.project_tasks import LocalProjectTaskStore
from literate_ai.projects import ProjectConfigurationStore


@unittest.skipIf(os.name == "nt", "POSIX flock/lockf/NFS fallback tests")
class PortableNfsLockTests(unittest.TestCase):
    def test_flock_unsupported_falls_back_to_lockf(self) -> None:
        import fcntl

        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "test.lock"
            for err_code in (
                errno.ENOLCK,
                errno.EOPNOTSUPP,
                errno.ENOSYS,
                getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
            ):
                with self.subTest(errno=err_code):
                    with mock.patch.object(
                        fcntl,
                        "flock",
                        side_effect=OSError(err_code, "simulated NFS flock failure"),
                    ):
                        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                        try:
                            os.write(fd, b"\0")
                            mech = portable_lock.acquire_descriptor_lock(fd, lock_path)
                            self.assertEqual(mech, "lockf")
                            self.assertEqual(
                                portable_lock.active_lock_mechanism(fd), "lockf"
                            )
                            portable_lock.release_descriptor_lock(fd)
                            self.assertIsNone(portable_lock.active_lock_mechanism(fd))
                        finally:
                            os.close(fd)

    def test_flock_and_lockf_unsupported_falls_back_to_atomic_nfs_lease(self) -> None:
        import fcntl

        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "nfs.lock"
            lease_path = portable_lock.lease_lock_path(lock_path)

            with (
                mock.patch.object(
                    fcntl,
                    "flock",
                    side_effect=OSError(errno.ENOLCK, "NFS no flock"),
                ),
                mock.patch.object(
                    fcntl,
                    "lockf",
                    side_effect=OSError(errno.EOPNOTSUPP, "NFS nolock mount"),
                ),
            ):
                with exclusive_cache_lock(lock_path, timeout_seconds=2.0):
                    self.assertTrue(lease_path.is_file())
                    meta = json.loads(lease_path.read_text(encoding="utf-8"))
                    self.assertEqual(meta["pid"], os.getpid())
                    self.assertEqual(meta["host"], socket.gethostname())
                    self.assertTrue(meta["nonce"])
                    # Contended second acquisition times out cleanly.
                    with self.assertRaises(CacheLockError):
                        with exclusive_cache_lock(lock_path, timeout_seconds=0.05):
                            self.fail("contended NFS lease should not acquire")

                # Clean release removes the sidecar lease file.
                self.assertFalse(lease_path.exists())

    def test_lease_backend_enforces_mutual_exclusion_under_concurrency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "concurrent.lock"
            active = 0
            max_active = 0
            completed = 0
            guard = threading.Lock()
            errors: list[BaseException] = []

            def worker() -> None:
                nonlocal active, max_active, completed
                try:
                    for _ in range(5):
                        with exclusive_cache_lock(lock_path, timeout_seconds=5.0):
                            with guard:
                                active += 1
                                max_active = max(max_active, active)
                            time.sleep(0.005)
                            with guard:
                                active -= 1
                                completed += 1
                except BaseException as exc:  # pragma: no cover - diagnostic capture
                    errors.append(exc)

            with mock.patch.dict(
                os.environ, {portable_lock.LOCK_STRATEGY_ENV: "lease"}
            ):
                threads = [threading.Thread(target=worker) for _ in range(4)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()

            self.assertEqual(errors, [])
            self.assertEqual(max_active, 1)
            self.assertEqual(completed, 20)
            self.assertFalse(portable_lock.lease_lock_path(lock_path).exists())

    def test_stale_lease_with_dead_local_pid_is_reclaimed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "deadpid.lock"
            lease_path = portable_lock.lease_lock_path(lock_path)
            lease_path.write_text(
                json.dumps(
                    {
                        "host": socket.gethostname(),
                        "pid": 999_999_999,
                        "nonce": "dead-owner",
                        "acquired_at": time.time(),
                        "ttl_seconds": 300.0,
                    }
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.dict(os.environ, {portable_lock.LOCK_STRATEGY_ENV: "lease"}),
                mock.patch.object(portable_lock, "_pid_is_alive", return_value=False),
            ):
                with exclusive_cache_lock(lock_path, timeout_seconds=1.0):
                    meta = json.loads(lease_path.read_text(encoding="utf-8"))
                    self.assertEqual(meta["pid"], os.getpid())
                    self.assertNotEqual(meta["nonce"], "dead-owner")
            self.assertFalse(lease_path.exists())

    def test_stale_lease_past_cross_host_ttl_is_reclaimed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "ttl.lock"
            lease_path = portable_lock.lease_lock_path(lock_path)
            old_ts = time.time() - 600.0
            lease_path.write_text(
                json.dumps(
                    {
                        "host": "other-nfs-client.example.invalid",
                        "pid": 4242,
                        "nonce": "remote-expired",
                        "acquired_at": old_ts,
                        "ttl_seconds": 10.0,
                    }
                ),
                encoding="utf-8",
            )
            os.utime(lease_path, (old_ts, old_ts))
            with mock.patch.dict(
                os.environ, {portable_lock.LOCK_STRATEGY_ENV: "lease"}
            ):
                with exclusive_cache_lock(lock_path, timeout_seconds=1.0):
                    meta = json.loads(lease_path.read_text(encoding="utf-8"))
                    self.assertEqual(meta["pid"], os.getpid())
                    self.assertNotEqual(meta["nonce"], "remote-expired")
            self.assertFalse(lease_path.exists())

    def test_symlinked_lease_path_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "sym.lock"
            target = Path(tmp) / "target"
            target.write_text("do-not-touch", encoding="utf-8")
            lease_path = portable_lock.lease_lock_path(lock_path)
            lease_path.symlink_to(target)
            with mock.patch.dict(
                os.environ, {portable_lock.LOCK_STRATEGY_ENV: "lease"}
            ):
                with self.assertRaises(CacheLockError):
                    with exclusive_cache_lock(lock_path, timeout_seconds=0.2):
                        self.fail("symlinked lease path must be refused")
            self.assertEqual(target.read_text(encoding="utf-8"), "do-not-touch")

    def test_all_lock_callers_work_under_simulated_nfs_nolock(self) -> None:
        import fcntl

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with (
                mock.patch.object(
                    fcntl, "flock", side_effect=OSError(errno.ENOLCK, "NFS no flock")
                ),
                mock.patch.object(
                    fcntl, "lockf", side_effect=OSError(errno.ENOLCK, "NFS no lockf")
                ),
            ):
                # 1. host_self_update nonblocking exclusive lock
                update_lock = root / "self-update.lock"
                fd1 = try_exclusive_lock(update_lock)
                self.assertIsNotNone(fd1)
                self.assertIsNone(try_exclusive_lock(update_lock))
                release_exclusive_lock(fd1)  # type: ignore[arg-type]
                self.assertFalse(portable_lock.lease_lock_path(update_lock).exists())

                # 2. LocalProjectTaskStore exclusive lock
                store = LocalProjectTaskStore(
                    root, project_identity="sha256:" + "a" * 64
                )
                with store.exclusive_lock():
                    self.assertTrue(
                        portable_lock.lease_lock_path(store.lock_path).is_file()
                    )
                self.assertFalse(
                    portable_lock.lease_lock_path(store.lock_path).exists()
                )

                # 3. ProjectConfigurationStore lock acquisition & idle cleanup
                cfg_lock = root / ".literate.project.json.write.lock"
                cfg_store = ProjectConfigurationStore(root)
                with cfg_store._lock(
                    root, manifest_path=root / "literate.project.json"
                ):
                    self.assertTrue(portable_lock.lease_lock_path(cfg_lock).is_file())
                self.assertFalse(portable_lock.lease_lock_path(cfg_lock).exists())


if __name__ == "__main__":
    unittest.main()
