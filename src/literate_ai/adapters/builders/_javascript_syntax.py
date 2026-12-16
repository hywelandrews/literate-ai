"""Explicit, nonexecuting JavaScript parser admission on an owned carrier."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal

from ._errors import BuildError
from ._process import BoundedProcessResult, run_bounded_process

JAVASCRIPT_SOURCE_SUFFIXES = frozenset({".cjs", ".js", ".mjs"})
JavaScriptGrammar = Literal["commonjs", "module"]
_CONTROLS: dict[JavaScriptGrammar, tuple[bytes, bytes]] = {
    "commonjs": (b"throw new Error('must not execute'); return;\n", b"export {};\n"),
    "module": (b"export {}; throw new Error('must not execute');\n", b"return;\n"),
}
_MAX_INPUT_BYTES = 64 * 1024 * 1024


def javascript_grammar(
    source: Path, *, source_root: Path
) -> tuple[JavaScriptGrammar, Path | None, bytes | None]:
    """Resolve explicit extension or nearest owned package type, never detection.

    Returned manifest bytes are the exact grammar authority and must accompany
    the artifact; callers must not re-read a different post-check version.
    An absent or untyped nearest package does not establish authored intent for
    ambiguous .js. In particular, an ambient parent package is never authority.
    """
    try:
        if (
            not source.is_absolute()
            or not source_root.is_absolute()
            or source.resolve(strict=True) != source
            or source_root.resolve(strict=True) != source_root
        ):
            raise ValueError("package context needs canonical, link-free paths")
        source.relative_to(source_root)
    except (OSError, ValueError) as exc:
        raise BuildError(
            "builder.javascript_grammar_unavailable", "Script is outside owned source"
        ) from exc
    if source.suffix == ".cjs":
        return "commonjs", None, None
    if source.suffix == ".mjs":
        return "module", None, None
    if source.suffix == ".js":
        directory = source.parent
        while True:
            manifest = directory / "package.json"
            if manifest.exists() or manifest.is_symlink():
                try:
                    if manifest.is_symlink() or not manifest.is_file():
                        raise ValueError("package context is not an owned regular file")
                    with manifest.open("rb") as stream:
                        raw = stream.read(1024 * 1024 + 1)
                    if len(raw) > 1024 * 1024:
                        raise ValueError("package context exceeds its byte bound")
                    document = json.loads(raw)
                    if isinstance(document, dict):
                        grammar = document.get("type")
                        if grammar in ("commonjs", "module"):
                            return grammar, manifest, raw
                except (OSError, ValueError, UnicodeError) as exc:
                    raise BuildError(
                        "builder.javascript_grammar_unavailable",
                        "Explicit package context could not be admitted",
                    ) from exc
                break
            if directory == source_root:
                break
            directory = directory.parent
    raise BuildError(
        "builder.javascript_grammar_unavailable",
        "Script needs an explicit .cjs/.mjs extension or owned package type",
    )


class JavaScriptSyntaxAdmission:
    """Share a finite deadline and parser controls across one build operation.

    Callers own grammar/package authority and source custody. Passing bytes here
    does not select their runtime grammar or replace those checks. The same
    command, runner, environment and explicit grammar carry controls and source.
    """

    def __init__(
        self,
        command: Sequence[str],
        *,
        cwd: Path,
        environment: Mapping[str, str],
        timeout_seconds: float,
        stdout_limit_bytes: int,
        stderr_limit_bytes: int,
        require_current: Callable[[], None],
        process_runner: Callable[..., BoundedProcessResult] = run_bounded_process,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("JavaScript syntax budget must be finite and positive")
        if not command or stdout_limit_bytes <= 0 or stderr_limit_bytes <= 0:
            raise ValueError("JavaScript syntax carrier and output bounds required")
        self.command = tuple(command)
        self.cwd = cwd
        self.environment = dict(environment)
        self.stdout_limit_bytes = stdout_limit_bytes
        self.stderr_limit_bytes = stderr_limit_bytes
        self.require_current = require_current
        self.process_runner = process_runner
        self.clock = clock
        self.deadline = clock() + timeout_seconds
        self._qualified: set[JavaScriptGrammar] = set()

    def _remaining(self) -> float:
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise BuildError(
                "builder.javascript_check_timeout",
                "JavaScript syntax operation exhausted its shared time budget",
            )
        return remaining

    def _parse(self, source: bytes, grammar: JavaScriptGrammar) -> BoundedProcessResult:
        self.require_current()
        try:
            result = self.process_runner(
                [*self.command, "--check", "--input-type=" + grammar],
                cwd=self.cwd,
                environment=self.environment,
                timeout_seconds=self._remaining(),
                stdout_limit_bytes=self.stdout_limit_bytes,
                stderr_limit_bytes=self.stderr_limit_bytes,
                error_prefix="builder.javascript_check",
                input_bytes=source,
                input_limit_bytes=_MAX_INPUT_BYTES,
            )
        finally:
            self.require_current()
        self._remaining()
        return result

    def check(
        self, source: bytes, *, grammar: JavaScriptGrammar
    ) -> BoundedProcessResult:
        if grammar not in _CONTROLS:
            raise BuildError(
                "builder.javascript_grammar_unavailable",
                "An authoritative CommonJS or ESM grammar is required",
            )
        if not isinstance(source, bytes) or len(source) > _MAX_INPUT_BYTES:
            raise BuildError(
                "builder.javascript_check_input_invalid",
                "JavaScript syntax input must be bound bytes within 64 MiB",
            )
        if grammar not in self._qualified:
            valid, invalid = _CONTROLS[grammar]
            positive = self._parse(valid, grammar)
            if positive.returncode != 0 or positive.stdout or positive.stderr:
                raise BuildError(
                    "builder.javascript_check_carrier_unqualified",
                    "Syntax carrier did not accept its nonexecuting grammar control",
                )
            negative = self._parse(invalid, grammar)
            if (
                not 0 < negative.returncode <= 255
                or negative.stdout
                or b"SyntaxError" not in negative.stderr
            ):
                raise BuildError(
                    "builder.javascript_check_carrier_unqualified",
                    "Syntax carrier did not reject its opposite-grammar control",
                )
            self._qualified.add(grammar)
        completed = self._parse(source, grammar)
        if completed.returncode != 0 or completed.stdout or completed.stderr:
            detail = (completed.stdout + completed.stderr)[-4000:].decode(
                "utf-8", errors="replace"
            )
            raise BuildError(
                "builder.javascript_check_failed",
                "JavaScript syntax check failed: " + detail,
            )
        return completed
