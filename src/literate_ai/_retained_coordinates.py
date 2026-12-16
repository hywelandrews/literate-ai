"""Leaf coordinate and conversion-authority path primitives shared across planes."""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path

from literate_ai._filesystem import path_is_link_or_reparse
from literate_ai.contracts.paths import canonical_relative_posix_path

CONVERSION_AUTHORITY_FILE = ".literate/conversion-authority.json"


class RetainedLayoutError(ValueError):
    """Raised when retained layout metadata or coordinates are unsafe or invalid."""


def original_source_occupies_coordinate(project_root: Path, coordinate: str) -> bool:
    """Find an original-source collision, including a portable spelling alias."""

    relative = canonical_relative_posix_path(
        coordinate, label="framework authority reservation"
    )
    current = Path(project_root)
    try:
        for index, part in enumerate(relative.parts):
            alias = unicodedata.normalize("NFC", part.casefold())
            with os.scandir(current) as entries:
                matches = [
                    entry.name
                    for entry in entries
                    if unicodedata.normalize("NFC", entry.name.casefold()) == alias
                ]
            if not matches:
                return False
            if len(matches) != 1 or matches[0] != part:
                return True
            current /= part
            if index == len(relative.parts) - 1:
                return True
            if path_is_link_or_reparse(current) or not current.is_dir():
                return True
    except OSError as exc:
        raise RetainedLayoutError(
            "original source collision cannot be inspected"
        ) from exc
    return False


__all__ = [
    "CONVERSION_AUTHORITY_FILE",
    "RetainedLayoutError",
    "original_source_occupies_coordinate",
]
