"""Pre-adoption green-tree qualification guard for ``litai onboard adopt``.

Empirical invariant (ADOPT-GREEN-GUARD-001): adopting a "red" repository almost
always fails. ``litai`` does not require an adopted project to have a complete
SDLC — or any SDLC at all — but whatever build, test, and user-facing product
generation steps (packages, wheels, containers, etc.) ARE in scope for the
project must succeed before adoption mutates or converts the tree.

Every check runs inside an isolated disposable copy of the target tree so:
- A failing ("red") tree exits early with a complete structured breakdown of
  every failing check while leaving the target repository 100% unmodified.
- A passing ("green") tree leaves the target repository's Git working tree
  clean for subsequent native bootstrap or conversion.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from literate_ai.adapters._processes import (
    create_process_tree_ownership,
    terminate_process_tree,
)
from literate_ai.adapters.builders.make import discover_make_toolchain
from literate_ai.adapters.harness_inventory import (
    HARNESS_COMMAND_TIMEOUT_MAX_SECONDS,
    HARNESS_COMMAND_TIMEOUT_MIN_SECONDS,
    inspect_harness,
)
from literate_ai.diagnostics import redact_secrets

GREEN_GUARD_SCHEMA = "literate-ai/adopt-green-guard@1"
DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS = 300
_MAX_EXCERPT_CHARS = 2048
_CONTAINER_PROBE_TIMEOUT_SECONDS = 5

_ALL_CATEGORIES: tuple[str, ...] = ("build", "test", "product")

_SKIP_COPY_DIRS = frozenset(
    {
        "_build",
        "_legacy",
        ".venv",
        ".litai-venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".litai-locks",
        ".litai-cache-locks",
    }
)

_MAKEFILES = ("Makefile", "GNUmakefile", "GNUMakefile", "makefile")
_MAKEFILE_TARGET_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:(?![=])")
# Only safe local packaging/product targets; never release/publish/push/deploy.
_MAKE_PRODUCT_TARGETS = ("package", "dist", "wheel", "container", "docker", "image")
_MAKE_BUILD_TARGETS = ("build", "compile")
_MAKE_TEST_TARGETS = ("test", "check")

_ERROR_LINE_RE = re.compile(
    r"(?:error|fail(?:ed|ure)?|exception|traceback|assertionerror|panic|fatal)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GreenGuardCheck:
    """One detected in-scope build, test, or user-facing product check."""

    category: str  # "build" | "test" | "product"
    name: str
    command: str
    argv: tuple[str, ...] | None
    evidence: str
    skip_reason: str | None = None
    container_engine: str | None = None
    containerfile: str | None = None


class AdoptionGreenGuardError(RuntimeError):
    """Raised when one or more in-scope pre-adoption checks fail."""

    def __init__(
        self,
        message: str,
        report: dict[str, Any],
        *,
        code: str = "operator.adopt_tree_not_green",
    ) -> None:
        self.code = code
        self.message = message
        self.report = report
        super().__init__(message)


def _category_for_stage(stage_name: str) -> str:
    lowered = stage_name.strip().lower()
    if lowered in {"build", "compile"}:
        return "build"
    if lowered in {"test", "check", "lint"}:
        return "test"
    return "product"


def _parse_makefile_targets(root: Path) -> tuple[str | None, tuple[str, ...]]:
    for filename in _MAKEFILES:
        candidate = root / filename
        if not candidate.is_file() or candidate.is_symlink():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        targets: list[str] = []
        seen: set[str] = set()
        for line in text.splitlines():
            match = _MAKEFILE_TARGET_RE.match(line)
            if not match:
                continue
            target = match.group(1)
            if target.startswith(".") or target in seen:
                continue
            seen.add(target)
            targets.append(target)
        return filename, tuple(targets)
    return None, ()


def _make_binary() -> str | None:
    try:
        resolved = discover_make_toolchain()
        if resolved is not None:
            launcher = getattr(resolved, "launcher_executable", None)
            if isinstance(launcher, str) and launcher:
                return launcher
            command = getattr(resolved, "command", None)
            if isinstance(command, Sequence) and command:
                return str(command[0])
    except Exception:
        pass
    return shutil.which("make") or shutil.which("gmake")


def _has_python_tests(root: Path) -> bool:
    tests_dir = root / "tests"
    if tests_dir.is_dir():
        for entry in tests_dir.rglob("test_*.py"):
            if entry.is_file():
                return True
    for entry in root.glob("test_*.py"):
        if entry.is_file():
            return True
    return False


def _python_test_fallback_check(root: Path) -> GreenGuardCheck | None:
    if not _has_python_tests(root):
        return None
    if (root / "tests").is_dir():
        argv = (sys.executable, "-m", "unittest", "discover", "-s", "tests")
        evidence = "tests"
    else:
        argv = (sys.executable, "-m", "unittest", "discover", "-s", ".")
        evidence = "."
    return GreenGuardCheck(
        category="test",
        name="python-unittest",
        command=" ".join(shlex.quote(part) for part in argv),
        argv=argv,
        evidence=evidence,
    )


def _rewrite_command_argv(command: str) -> tuple[str, ...] | None:
    try:
        tokens = shlex.split(command, posix=(os.name != "nt"))
    except ValueError:
        return None
    if not tokens:
        return None
    head = tokens[0]
    if head in {"python", "python3"} or Path(head).name in {"python", "python3"}:
        tokens[0] = sys.executable
    return tuple(tokens)


def _detect_container_engine() -> str | None:
    for engine in ("docker", "podman"):
        binary = shutil.which(engine)
        if not binary:
            continue
        try:
            probe = subprocess.run(
                [binary, "info"],
                capture_output=True,
                timeout=_CONTAINER_PROBE_TIMEOUT_SECONDS,
                check=False,
            )
            if probe.returncode == 0:
                return binary
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def _pyproject_declares_package_build(root: Path) -> bool:
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file() or pyproject.is_symlink():
        return False
    try:
        text = pyproject.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "[build-system]" in text


def _detect_python_package_check(root: Path) -> GreenGuardCheck | None:
    if not _pyproject_declares_package_build(root):
        return None
    if importlib.util.find_spec("build") is not None:
        argv = (sys.executable, "-m", "build", "--no-isolation")
        return GreenGuardCheck(
            category="product",
            name="python-package",
            command=f"{sys.executable} -m build --no-isolation",
            argv=argv,
            evidence="pyproject.toml",
        )
    if importlib.util.find_spec("pip") is not None:
        argv = (
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            ".",
        )
        return GreenGuardCheck(
            category="product",
            name="python-wheel",
            command=" ".join(argv),
            argv=argv,
            evidence="pyproject.toml",
        )
    return GreenGuardCheck(
        category="product",
        name="python-package",
        command=f"{sys.executable} -m build --no-isolation",
        argv=None,
        evidence="pyproject.toml",
        skip_reason=(
            "python packaging frontend (build/pip) unavailable in host interpreter"
        ),
    )


def _detect_node_package_check(root: Path) -> GreenGuardCheck | None:
    pkg = root / "package.json"
    if not pkg.is_file() or pkg.is_symlink():
        return None
    try:
        data = json.loads(pkg.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, Mapping):
        return None
    scripts = data.get("scripts")
    if not isinstance(scripts, Mapping):
        return None
    npm = shutil.which("npm")
    for script_name in ("package", "dist", "pack"):
        if isinstance(scripts.get(script_name), str) and scripts[script_name].strip():
            if not npm:
                return GreenGuardCheck(
                    category="product",
                    name=f"npm-{script_name}",
                    command=f"npm run {script_name}",
                    argv=None,
                    evidence="package.json",
                    skip_reason="npm unavailable on host",
                )
            return GreenGuardCheck(
                category="product",
                name=f"npm-{script_name}",
                command=f"npm run {script_name}",
                argv=(npm, "run", script_name),
                evidence="package.json",
            )
    return None


def _detect_container_product_check(root: Path) -> GreenGuardCheck | None:
    for filename in ("Containerfile", "Dockerfile"):
        candidate = root / filename
        if not candidate.is_file() or candidate.is_symlink():
            continue
        engine = _detect_container_engine()
        if engine is None:
            return GreenGuardCheck(
                category="product",
                name=f"container:{filename}",
                command=f"docker build -f {filename} .",
                argv=None,
                evidence=filename,
                skip_reason="container runtime (docker/podman) unavailable on host",
                containerfile=filename,
            )
        return GreenGuardCheck(
            category="product",
            name=f"container:{filename}",
            command=f"{Path(engine).name} build -f {filename} .",
            argv=(engine, "build", "-f", filename, "."),
            evidence=filename,
            container_engine=engine,
            containerfile=filename,
        )
    return None


def discover_green_guard_checks(
    root: Path,
    *,
    explicit_build_command: str | None = None,
    categories: Iterable[str] | None = None,
) -> list[GreenGuardCheck]:
    """Detect all in-scope build, test, and user-facing product checks for ``root``.

    Never invents or demands SDLC steps the repository does not declare.
    """

    resolved = Path(root).resolve(strict=True)
    allowed_categories = (
        frozenset(categories) if categories is not None else frozenset(_ALL_CATEGORIES)
    )
    checks: list[GreenGuardCheck] = []
    seen_keys: set[tuple[str, str]] = set()
    covered_categories: set[str] = set()

    make_bin = _make_binary()
    makefile_name, make_targets = _parse_makefile_targets(resolved)

    try:
        inventory = inspect_harness(
            resolved, explicit_build_command=explicit_build_command
        )
        stages = inventory.get("stages")
    except Exception:
        stages = []

    if isinstance(stages, list):
        for stage in stages:
            if not isinstance(stage, Mapping):
                continue
            stage_name = str(stage.get("name", "")).strip()
            command = str(stage.get("command", "")).strip()
            evidence = str(stage.get("evidence", ".")).strip() or "."
            if not stage_name or not command:
                continue
            category = _category_for_stage(stage_name)
            if category not in allowed_categories:
                continue

            argv = _rewrite_command_argv(command)
            skip_reason: str | None = None
            if argv is not None and Path(argv[0]).name in {"make", "gmake"}:
                if make_bin is None:
                    # On Windows hosts without `make`, fall back cleanly to Python
                    # unittest when the repo has Python tests so we still verify green.
                    if category == "test":
                        fallback = _python_test_fallback_check(resolved)
                        if fallback is not None:
                            key = (fallback.category, fallback.command)
                            if key not in seen_keys:
                                seen_keys.add(key)
                                covered_categories.add(fallback.category)
                                checks.append(fallback)
                            continue
                    skip_reason = "make toolchain unavailable on host"
                    argv = None
                else:
                    argv = (make_bin, *argv[1:])
            elif argv is not None and not Path(argv[0]).is_absolute():
                resolved_bin = shutil.which(argv[0])
                if resolved_bin is not None:
                    argv = (resolved_bin, *argv[1:])

            key = (category, command)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            covered_categories.add(category)
            checks.append(
                GreenGuardCheck(
                    category=category,
                    name=stage_name,
                    command=command,
                    argv=argv,
                    evidence=evidence,
                    skip_reason=skip_reason,
                )
            )

    # Supplement with explicit Makefile targets when inspect_harness did not capture
    # them (for example `make check` or `make package`/`dist`/`wheel`/`container`).
    if makefile_name is not None and make_targets:
        target_groups: tuple[tuple[str, tuple[str, ...]], ...] = (
            ("build", _MAKE_BUILD_TARGETS),
            ("test", _MAKE_TEST_TARGETS),
            ("product", _MAKE_PRODUCT_TARGETS),
        )
        for category, candidates in target_groups:
            if category not in allowed_categories or category in covered_categories:
                continue
            for target in candidates:
                if target not in make_targets:
                    continue
                command = f"make {target}"
                if make_bin is None:
                    if category == "test":
                        fallback = _python_test_fallback_check(resolved)
                        if fallback is not None:
                            key = (fallback.category, fallback.command)
                            if key not in seen_keys:
                                seen_keys.add(key)
                                covered_categories.add(category)
                                checks.append(fallback)
                            break
                    checks.append(
                        GreenGuardCheck(
                            category=category,
                            name=f"make-{target}",
                            command=command,
                            argv=None,
                            evidence=makefile_name,
                            skip_reason="make toolchain unavailable on host",
                        )
                    )
                    covered_categories.add(category)
                    break
                key = (category, command)
                if key not in seen_keys:
                    seen_keys.add(key)
                    covered_categories.add(category)
                    checks.append(
                        GreenGuardCheck(
                            category=category,
                            name=f"make-{target}",
                            command=command,
                            argv=(make_bin, target),
                            evidence=makefile_name,
                        )
                    )
                break

    # Supplement user-facing product checks (Python package, Node package, container).
    if "product" in allowed_categories:
        if "product" not in covered_categories:
            py_pkg = _detect_python_package_check(resolved)
            if py_pkg is not None:
                checks.append(py_pkg)
                covered_categories.add("product")
            else:
                node_pkg = _detect_node_package_check(resolved)
                if node_pkg is not None:
                    checks.append(node_pkg)
                    covered_categories.add("product")

        # Always include Dockerfile/Containerfile if present and not already checked
        # by a container/docker Make target!
        has_container_check = any(
            c.category == "product"
            and any(k in c.name.lower() for k in ("container", "docker", "image"))
            for c in checks
        )
        if not has_container_check:
            container_check = _detect_container_product_check(resolved)
            if container_check is not None:
                checks.append(container_check)
                covered_categories.add("product")

    # Deterministic order: build -> test -> product.
    order = {"build": 0, "test": 1, "product": 2}
    checks.sort(key=lambda item: (order.get(item.category, 9), item.name))
    return checks


def _copy_isolated_tree(source: Path, destination: Path) -> None:
    """Copy ``source`` into ``destination`` without mutating ``source``."""

    source_resolved = source.resolve(strict=True)
    destination.mkdir(parents=True, exist_ok=True)
    for current, dirnames, filenames in os.walk(source_resolved, followlinks=False):
        current_path = Path(current)
        rel = current_path.relative_to(source_resolved)
        # Prune heavy/ephemeral build & venv directories; keep `.git` intact.
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in _SKIP_COPY_DIRS and not (current_path / name).is_symlink()
        )
        target_dir = destination / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in sorted(filenames):
            src_file = current_path / filename
            dst_file = target_dir / filename
            try:
                st = src_file.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                # Preserve relative symlinks that stay inside the repository tree.
                try:
                    link_target = os.readlink(src_file)
                    if not Path(link_target).is_absolute():
                        os.symlink(link_target, dst_file)
                except OSError:
                    continue
            elif stat.S_ISREG(st.st_mode):
                try:
                    shutil.copy2(src_file, dst_file)
                except OSError:
                    continue


def _prepare_execution_env(shim_dir: Path) -> dict[str, str]:
    """Build a clean execution environment with a reliable ``python3`` shim."""

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Ensure Makefiles invoking `python3` find the active Python interpreter even
    # inside minimal CI images or virtualenvs.
    if os.name != "nt":
        shim = shim_dir / "python3"
        try:
            shim.symlink_to(sys.executable)
            env["PATH"] = f"{shim_dir}{os.pathsep}{env.get('PATH', '')}"
        except OSError:
            pass
    return env


def _build_error_excerpt(
    stdout_text: str,
    stderr_text: str,
    *,
    environment: Mapping[str, str] | None = None,
) -> str:
    combined_parts: list[str] = []
    if stderr_text.strip():
        combined_parts.append(stderr_text.strip())
    if stdout_text.strip():
        combined_parts.append(stdout_text.strip())
    combined = "\n".join(combined_parts).strip()
    if not combined:
        return "(no stdout/stderr output)"

    lines = combined.splitlines()
    highlighted = [line for line in lines if _ERROR_LINE_RE.search(line)]
    tail = lines[-20:]
    chosen = highlighted[-10:] if highlighted and len(lines) > 25 else tail
    excerpt = "\n".join(chosen)
    if len(excerpt) > _MAX_EXCERPT_CHARS:
        excerpt = excerpt[-_MAX_EXCERPT_CHARS:]
    return redact_secrets(excerpt, environment=environment)


def _run_one_check(
    check: GreenGuardCheck,
    *,
    workspace: Path,
    temp_root: Path,
    env: Mapping[str, str],
    timeout_seconds: int,
) -> dict[str, Any]:
    base_record: dict[str, Any] = {
        "category": check.category,
        "name": check.name,
        "command": check.command,
        "evidence": check.evidence,
    }
    if check.skip_reason is not None or check.argv is None:
        return {
            **base_record,
            "status": "skipped",
            "exit_code": None,
            "duration_ms": 0,
            "skip_reason": check.skip_reason or "command unavailable on host",
            "error_excerpt": None,
        }

    argv = list(check.argv)
    ephemeral_image_tag: str | None = None
    if check.name == "python-package" and "-m" in argv and "build" in argv:
        dist_dir = temp_root / "py-dist"
        dist_dir.mkdir(parents=True, exist_ok=True)
        argv = [*argv, "--outdir", str(dist_dir)]
    elif check.name == "python-wheel" and "wheel" in argv:
        wheel_dir = temp_root / "py-wheel"
        wheel_dir.mkdir(parents=True, exist_ok=True)
        argv = [*argv[:-1], "--wheel-dir", str(wheel_dir), argv[-1]]
    elif check.container_engine and check.containerfile:
        ephemeral_image_tag = f"litai-adopt-guard:{os.getpid()}-{int(time.time())}"
        argv = [
            check.container_engine,
            "build",
            "-f",
            check.containerfile,
            "-t",
            ephemeral_image_tag,
            ".",
        ]

    started = time.monotonic()
    process: subprocess.Popen[bytes] | None = None
    ownership = create_process_tree_ownership()
    try:
        popen_kwargs: dict[str, Any] = {
            "cwd": str(workspace),
            "env": dict(env),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            **ownership.popen_options,
        }
        process = subprocess.Popen(argv, **popen_kwargs)
        ownership.bind(process.pid)
        try:
            stdout_bytes, stderr_bytes = process.communicate(timeout=timeout_seconds)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            stdout_text = stdout_bytes.decode("utf-8", errors="replace")
            stderr_text = stderr_bytes.decode("utf-8", errors="replace")
            if process.returncode == 0:
                return {
                    **base_record,
                    "status": "passed",
                    "exit_code": 0,
                    "duration_ms": elapsed_ms,
                    "skip_reason": None,
                    "error_excerpt": None,
                }
            return {
                **base_record,
                "status": "failed",
                "exit_code": int(process.returncode),
                "duration_ms": elapsed_ms,
                "skip_reason": None,
                "error_excerpt": _build_error_excerpt(
                    stdout_text, stderr_text, environment=env
                ),
            }
        except subprocess.TimeoutExpired as exc:
            terminate_process_tree(process, ownership=ownership)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            out = (
                exc.stdout.decode("utf-8", errors="replace")
                if isinstance(exc.stdout, bytes)
                else (exc.stdout or "")
            )
            err = (
                exc.stderr.decode("utf-8", errors="replace")
                if isinstance(exc.stderr, bytes)
                else (exc.stderr or "")
            )
            return {
                **base_record,
                "status": "timed_out",
                "exit_code": None,
                "duration_ms": elapsed_ms,
                "skip_reason": None,
                "error_excerpt": (
                    f"timed out after {timeout_seconds}s\n"
                    + _build_error_excerpt(out, err, environment=env)
                ).strip(),
            }
    except OSError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {
            **base_record,
            "status": "failed",
            "exit_code": None,
            "duration_ms": elapsed_ms,
            "skip_reason": None,
            "error_excerpt": redact_secrets(
                f"failed to invoke command: {exc}", environment=env
            ),
        }
    finally:
        if process is not None and process.poll() is None:
            try:
                terminate_process_tree(process, ownership=ownership)
            except Exception:
                pass
        if ownership is not None:
            try:
                ownership.close()
            except Exception:
                pass
        if ephemeral_image_tag and check.container_engine:
            try:
                subprocess.run(
                    [check.container_engine, "rmi", "-f", ephemeral_image_tag],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass


def format_green_guard_failure_message(report: Mapping[str, Any]) -> str:
    """Format a clear, complete failure breakdown for both humans and agents."""

    summary = report.get("summary") or {}
    failed_checks = report.get("failed_checks") or []
    passed_count = int(summary.get("passed", 0))
    skipped_count = int(summary.get("skipped", 0))
    total_count = int(summary.get("total", 0))
    red_count = len(failed_checks)

    lines = [
        "Pre-adoption green-tree guard failed: cannot adopt a red repository.",
        (
            f"Summary: {red_count} failed/timed out, {passed_count} passed, "
            f"{skipped_count} skipped (of {total_count} in-scope check(s)). "
            "No files in the target repository were modified."
        ),
        "",
        "Failing checks:",
    ]
    for idx, item in enumerate(failed_checks, start=1):
        cat = item.get("category", "unknown")
        name = item.get("name", "unknown")
        cmd = item.get("command", "")
        evidence = item.get("evidence", "")
        status = item.get("status", "failed")
        exit_code = item.get("exit_code")
        code_text = f"exit {exit_code}" if exit_code is not None else status
        lines.append(f"  {idx}. [{cat}] {name} ({code_text}; evidence: {evidence})")
        lines.append(f"     command: {cmd}")
        excerpt = str(item.get("error_excerpt") or "").strip()
        if excerpt:
            for excerpt_line in excerpt.splitlines()[:12]:
                lines.append(f"     | {excerpt_line}")
    lines.append("")
    lines.append(
        "Next step: fix every failing check above until the repository is green, "
        "then re-run `litai onboard adopt`."
    )
    return "\n".join(lines)


def evaluate_adoption_green_guard(
    root: Path,
    *,
    explicit_build_command: str | None = None,
    timeout_seconds: int = DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS,
    categories: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Run all detected in-scope build, test, and product checks in isolation."""

    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or not (
            HARNESS_COMMAND_TIMEOUT_MIN_SECONDS
            <= timeout_seconds
            <= HARNESS_COMMAND_TIMEOUT_MAX_SECONDS
        )
    ):
        raise ValueError(
            "green-guard timeout must be an integer between "
            f"{HARNESS_COMMAND_TIMEOUT_MIN_SECONDS} and "
            f"{HARNESS_COMMAND_TIMEOUT_MAX_SECONDS} seconds"
        )

    resolved = Path(root).resolve(strict=True)
    checks = discover_green_guard_checks(
        resolved,
        explicit_build_command=explicit_build_command,
        categories=categories,
    )
    in_scope_cats = [
        cat for cat in _ALL_CATEGORIES if any(c.category == cat for c in checks)
    ]
    not_in_scope_cats = [cat for cat in _ALL_CATEGORIES if cat not in in_scope_cats]

    results: list[dict[str, Any]] = []
    if checks:
        runnable = any(c.skip_reason is None and c.argv is not None for c in checks)
        if runnable:
            with tempfile.TemporaryDirectory(
                prefix="litai-green-guard-",
                ignore_cleanup_errors=True,
            ) as tmp:
                tmp_root = Path(tmp)
                workspace = tmp_root / "repo"
                shim_dir = tmp_root / "bin"
                shim_dir.mkdir(parents=True, exist_ok=True)
                _copy_isolated_tree(resolved, workspace)
                env = _prepare_execution_env(shim_dir)
                try:
                    for check in checks:
                        results.append(
                            _run_one_check(
                                check,
                                workspace=workspace,
                                temp_root=tmp_root,
                                env=env,
                                timeout_seconds=timeout_seconds,
                            )
                        )
                finally:
                    # Windows Defender / recently-exited child processes can hold
                    # transient directory handles for a few milliseconds.
                    for attempt in range(5):
                        try:
                            shutil.rmtree(workspace)
                            break
                        except FileNotFoundError:
                            break
                        except OSError:
                            if attempt < 4:
                                time.sleep(0.05 * (attempt + 1))
        else:
            for check in checks:
                results.append(
                    {
                        "category": check.category,
                        "name": check.name,
                        "command": check.command,
                        "evidence": check.evidence,
                        "status": "skipped",
                        "exit_code": None,
                        "duration_ms": 0,
                        "skip_reason": check.skip_reason
                        or "command unavailable on host",
                        "error_excerpt": None,
                    }
                )

    failed_checks = [r for r in results if r["status"] in {"failed", "timed_out"}]
    passed_count = sum(1 for r in results if r["status"] == "passed")
    failed_count = sum(1 for r in results if r["status"] == "failed")
    timed_out_count = sum(1 for r in results if r["status"] == "timed_out")
    skipped_count = sum(1 for r in results if r["status"] == "skipped")
    status = "red" if failed_checks else "green"

    report: dict[str, Any] = {
        "schema": GREEN_GUARD_SCHEMA,
        "status": status,
        "in_scope_categories": in_scope_cats,
        "not_in_scope_categories": not_in_scope_cats,
        "summary": {
            "total": len(results),
            "passed": passed_count,
            "failed": failed_count,
            "timed_out": timed_out_count,
            "skipped": skipped_count,
        },
        "checks": results,
        "failed_checks": failed_checks,
        "remediation": (
            "Fix every failing check listed in `failed_checks` until the repository "
            "builds, passes tests, and generates in-scope user-facing products "
            "cleanly, then retry `litai onboard adopt`."
            if failed_checks
            else "All detected in-scope checks are green."
        ),
    }
    return report


def enforce_adoption_green_guard(
    root: Path,
    *,
    explicit_build_command: str | None = None,
    timeout_seconds: int = DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS,
    categories: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Run the pre-adoption green-tree guard and raise on any red check."""

    report = evaluate_adoption_green_guard(
        root,
        explicit_build_command=explicit_build_command,
        timeout_seconds=timeout_seconds,
        categories=categories,
    )
    if report["status"] != "green":
        raise AdoptionGreenGuardError(
            format_green_guard_failure_message(report),
            report,
        )
    return report


def green_guard_preview(
    root: Path,
    *,
    explicit_build_command: str | None = None,
) -> dict[str, Any]:
    """Read-only preview of in-scope checks for ``litai onboard adopt`` plan mode."""

    checks = discover_green_guard_checks(
        root, explicit_build_command=explicit_build_command
    )
    in_scope_cats = [
        cat for cat in _ALL_CATEGORIES if any(c.category == cat for c in checks)
    ]
    return {
        "in_scope_categories": in_scope_cats,
        "not_in_scope_categories": [
            cat for cat in _ALL_CATEGORIES if cat not in in_scope_cats
        ],
        "checks": [
            {
                "category": c.category,
                "name": c.name,
                "command": c.command,
                "evidence": c.evidence,
                "runnable": c.skip_reason is None and c.argv is not None,
                "skip_reason": c.skip_reason,
            }
            for c in checks
        ],
    }


__all__ = [
    "DEFAULT_GREEN_GUARD_TIMEOUT_SECONDS",
    "GREEN_GUARD_SCHEMA",
    "AdoptionGreenGuardError",
    "GreenGuardCheck",
    "discover_green_guard_checks",
    "enforce_adoption_green_guard",
    "evaluate_adoption_green_guard",
    "format_green_guard_failure_message",
    "green_guard_preview",
]
