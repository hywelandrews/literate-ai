"""Leaf build error type shared across builder and dependency adapters."""

from __future__ import annotations


class BuildError(RuntimeError):
    """Error raised when a guarded build or toolchain inspection fails."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


__all__ = ["BuildError"]
