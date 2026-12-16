"""Promotion from retained native Cargo authority."""

import shutil
import unittest

from tests.e2e.test_adopted_promotion_journey import AdoptedPromotionFixture


class RustAdoptedPromotionJourneyTests(AdoptedPromotionFixture, unittest.TestCase):
    @unittest.skipUnless(shutil.which("cargo"), "native Cargo is unavailable")
    def test_real_cargo_parent_inherits_build_without_bazel_subtraction(self):
        self._journey(
            parent_cargo=True,
            qualification_flavors=("+flavor://literate-ai/lang-rust",),
            expected_build="+flavor://literate-ai/build-cargo",
        )
