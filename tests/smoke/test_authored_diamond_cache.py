"""Unit tests for the authored-diamond E2E fixture cache helper."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from literate_ai.contracts.authored_qualification_reference import (
    AuthoredQualificationReference,
)
from literate_ai.contracts.blobs import BlobRef
from literate_ai.contracts.identity import canonical_identity
from literate_ai.contracts.qualification_origins import AuthoredQualificationOrigin
from tests.support.authored_diamond_cache import (
    CACHE_DISABLE_ENV,
    authored_diamond_cache_root,
    get_or_build_authored_diamond_archive,
    stable_model_free_path,
)


def _sample_reference_and_bytes(
    plan_identity_str: str, payload: bytes = b"PK\x05\x06" + b"\x00" * 18
) -> tuple[AuthoredQualificationReference, bytes]:
    archive_blob = BlobRef(
        hashlib.sha256(payload).hexdigest(),
        len(payload),
        media_type="application/zip",
    )
    reference = AuthoredQualificationReference(
        origin=AuthoredQualificationOrigin(
            project_configuration_identity=canonical_identity(
                {"cfg": plan_identity_str}
            ),
            locked_generation_authority_identity=canonical_identity(
                {"auth": plan_identity_str}
            ),
            component_lock_identity=canonical_identity({"lock": plan_identity_str}),
            authored_input_closure_identity=canonical_identity(
                {"closure": plan_identity_str}
            ),
        ),
        plan_identity=canonical_identity({"plan": plan_identity_str}),
        qualification_identity=canonical_identity({"qual": plan_identity_str}),
        products_identity=canonical_identity({"products": plan_identity_str}),
        intent_identity=canonical_identity({"intent": plan_identity_str}),
        stage_identity=canonical_identity({"stage": plan_identity_str}),
        archive=archive_blob,
        attempt="a" * 32,
    )
    return reference, payload


class AuthoredDiamondCacheTests(unittest.TestCase):
    def test_cold_build_miss_then_warm_hit_reuses_verified_archive(self) -> None:
        cache_root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ref, payload = _sample_reference_and_bytes("diamond-v1")
        plan_uri = ref.plan_identity.uri
        components = {"beta": {"source/src/lib.rs": "pub fn f() -> i32 { 1 }"}}
        calls = 0

        def builder() -> tuple[AuthoredQualificationReference, bytes]:
            nonlocal calls
            calls += 1
            return ref, payload

        cold = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files=components,
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "1" * 64,
        )
        self.assertFalse(cold.cache_hit)
        self.assertEqual(calls, 1)
        self.assertEqual(cold.reference, ref)
        self.assertEqual(cold.archive_bytes, payload)

        warm = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files=components,
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "1" * 64,
        )
        self.assertTrue(warm.cache_hit)
        self.assertEqual(calls, 1)
        self.assertEqual(warm.reference, ref)
        self.assertEqual(warm.archive_bytes, payload)
        self.assertEqual(warm.cache_key, cold.cache_key)

    def test_corrupted_cached_archive_fails_closed_and_rebuilds(self) -> None:
        cache_root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ref, payload = _sample_reference_and_bytes("diamond-corrupt")
        plan_uri = ref.plan_identity.uri
        components = {"beta": {"source/src/lib.rs": "pub fn f() -> i32 { 2 }"}}
        calls = 0

        def builder() -> tuple[AuthoredQualificationReference, bytes]:
            nonlocal calls
            calls += 1
            return ref, payload

        first = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files=components,
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "2" * 64,
        )
        self.assertFalse(first.cache_hit)
        self.assertEqual(calls, 1)

        # Tamper the cached zip archive bytes on disk.
        zip_path = cache_root / first.cache_key[:2] / f"{first.cache_key}.zip"
        self.assertTrue(zip_path.is_file())
        zip_path.write_bytes(payload[:-1] + bytes([payload[-1] ^ 0xFF]))

        rebuilt = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files=components,
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "2" * 64,
        )
        self.assertFalse(rebuilt.cache_hit)
        self.assertEqual(calls, 2)
        self.assertEqual(rebuilt.archive_bytes, payload)

    def test_runtime_digest_or_component_change_invalidates_cache(self) -> None:
        cache_root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ref, payload = _sample_reference_and_bytes("diamond-invalidate")
        plan_uri = ref.plan_identity.uri
        calls = 0

        def builder() -> tuple[AuthoredQualificationReference, bytes]:
            nonlocal calls
            calls += 1
            return ref, payload

        first = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files={"beta": {"a.rs": "v1"}},
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "a" * 64,
        )
        second = get_or_build_authored_diamond_archive(
            plan_identity=plan_uri,
            component_files={"beta": {"a.rs": "v1"}},
            builder=builder,
            cache_root=cache_root,
            runtime_digest="sha256:" + "b" * 64,
        )
        self.assertFalse(first.cache_hit)
        self.assertFalse(second.cache_hit)
        self.assertNotEqual(first.cache_key, second.cache_key)
        self.assertEqual(calls, 2)

    def test_env_disable_bypasses_cache(self) -> None:
        self.assertIsNone(authored_diamond_cache_root({CACHE_DISABLE_ENV: "0"}))
        self.assertIsNone(authored_diamond_cache_root({CACHE_DISABLE_ENV: "off"}))

    def test_stable_model_free_path_is_identical_across_fallback_bases(self) -> None:
        cache_root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base1 = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base2 = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        calls = 0

        def fake_projector(host_path: str, base: Path) -> str:
            nonlocal calls
            calls += 1
            filtered = base / "bin0"
            filtered.mkdir()
            return f"{filtered}:{host_path}"

        p1 = stable_model_free_path(
            "/usr/bin",
            fallback_base=base1,
            projector=fake_projector,
            cache_root=cache_root,
        )
        p2 = stable_model_free_path(
            "/usr/bin",
            fallback_base=base2,
            projector=fake_projector,
            cache_root=cache_root,
        )
        self.assertEqual(p1, p2)
        self.assertEqual(calls, 1)
        self.assertTrue(p1.startswith(str(cache_root / "model-free-path")))


if __name__ == "__main__":
    unittest.main()
