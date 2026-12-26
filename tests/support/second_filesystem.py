"""A second writable native filesystem for cross-device refusal tests.

Linux usually offers ``/dev/shm``. Other hosts have no conventional one, so
``LITAI_TEST_SECOND_FILESYSTEM`` names a directory on a separate filesystem.
An explicit selection that is unusable fails instead of skipping.
"""

import os
import unittest
from pathlib import Path

ENVIRONMENT = "LITAI_TEST_SECOND_FILESYSTEM"


def second_filesystem(reference: Path) -> Path:
    """Return a writable directory whose device differs from ``reference``."""

    selected = os.environ.get(ENVIRONMENT)
    candidate = Path(selected or "/dev/shm")
    if (
        candidate.is_dir()
        and candidate.stat().st_dev != reference.stat().st_dev
        and os.access(candidate, os.W_OK | os.X_OK)
    ):
        return candidate.resolve()
    if selected:
        raise AssertionError(f"{ENVIRONMENT} is not a second writable filesystem")
    raise unittest.SkipTest("No second writable native filesystem")
