"""Install composed Flavor toolchains through tuple-specific OS realizations."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from literate_ai.adapters._processes import (
    create_process_tree_ownership,
    terminate_process_tree,
)
from literate_ai.adapters.user_paths import resolve_host_paths
from literate_ai.bootstrap.host_install_requirements import (
    BASE_TOOLCHAIN_SBOM_RELATIVE_PATH,
    HostInstallRequirementError,
    HostInstallSbom,
    HostInstallTarget,
    HostManagedArtifact,
    HostPackageRequirement,
    UniversalCapabilityRequirement,
    UniversalToolchainSbom,
    compose_toolchain_sboms,
    detect_host_install_target,
    parse_base_toolchain_sbom,
    parse_flavor_toolchain_sbom,
    parse_host_install_sbom,
    parse_os_release,
    supported_targets,
    version_satisfies,
)
from literate_ai.bootstrap.windows_images import observe_pe_architecture
from literate_ai.bootstrap.windows_msvc import (
    WindowsMsvcDiscoveryError,
    discover_native_msvc_compiler,
    selected_msvc_target,
)

INSTALL_DEPENDENCIES_ENVIRONMENT = "LITAI_INSTALL_DEPENDENCIES"
INSTALL_ACCELERATOR_ENVIRONMENT = "LITAI_INSTALL_ACCELERATOR"
CODING_CLI_ENVIRONMENT = "CODING_CLI"

_YES = frozenset({"1", "true", "yes", "y"})
_NO = frozenset({"0", "false", "no", "n", ""})
_ENVIRONMENT_REFERENCE = re.compile(r"%([^%]+)%")
_MAX_ARCHIVE_MEMBERS = 100_000
_MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
_ARTIFACT_MANIFEST = ".literate-ai-artifact.json"
_PROBE_TIMEOUT_SECONDS = 120.0
_PROBE_MAX_OUTPUT_BYTES = 256 * 1024
_RUSTUP_CAPABILITIES = frozenset({"rustc", "cargo"})
_RUSTUP_VERSION_LINE = re.compile(r"^rustup\s+([0-9]+(?:\.[0-9]+){1,3})(?:\s|\(|$)")
_RUSTUP_PROBE_TIMEOUT_SECONDS = 30.0
_RUSTUP_MAX_OUTPUT_BYTES = 16 * 1024
_MAX_EXECUTABLE_DIGEST_BYTES = 512 * 1024 * 1024
_RUSTUP_ENV_WRAPPER_MAX_BYTES = 4096
_RUSTUP_ENV_WRAPPER_SHEBANGS = frozenset({"#!/bin/bash", "#!/bin/sh"})
_RUSTUP_ENV_WRAPPER_ALLOWED_VARS = frozenset(
    {
        "RUSTUP_OVERRIDE_UNIX_FALLBACK_SETTINGS",
        "RUSTUP_HOME",
        "CARGO_HOME",
    }
)
_RUSTUP_ENV_WRAPPER_ASSIGNMENT = re.compile(
    r'^([A-Z_][A-Z0-9_]*)="([^"$`\\;|&<>#\n\r\x00]+)"\s+'
)
_RUSTUP_ENV_WRAPPER_EXEC = re.compile(r'^exec\s+"([^"$`\\;|&<>#\n\r\x00]+)"\s+"\$@"$')


class HostInstallError(RuntimeError):
    """Host dependencies cannot be proven or installed safely."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class HostImageArchitecture:
    role: str
    path: Path | None
    architecture: str | None


@dataclass(frozen=True, slots=True)
class HostAlternativeProviderProvenance:
    """Observed provenance for an explicitly declared alternative provider."""

    provider: str
    manager_executable: Path
    manager_version: str
    invocation_kind: str
    selected_executable: Path

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "manager_executable": str(self.manager_executable),
            "manager_version": self.manager_version,
            "invocation_kind": self.invocation_kind,
            "selected_executable": str(self.selected_executable),
        }


@dataclass(frozen=True, slots=True)
class _FileIdentity:
    resolved_path: Path
    link_target: str | None
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int
    digest: str


@dataclass(frozen=True, slots=True)
class HostCapabilityObservation:
    """Observed provenance and runtime status for one composed capability."""

    requirement: UniversalCapabilityRequirement
    source_kind: str
    manager_package: str | None
    manager_installed: bool | None
    probe_satisfied: bool
    observed_version: str | None
    executable: Path | None
    arm64_images: tuple[HostImageArchitecture, ...] | None = None
    provider: str | None = None
    alternative_provider: HostAlternativeProviderProvenance | None = None

    @property
    def provenance_ready(self) -> bool:
        if self.source_kind == "alternative-provider":
            return (
                self.alternative_provider is not None
                and self.provider == self.alternative_provider.provider
                and self.alternative_provider.provider == "rustup"
            )
        return self.manager_installed is not False

    @property
    def architecture_ready(self) -> bool:
        return self.arm64_images is None or (
            bool(self.arm64_images)
            and all(image.architecture == "arm64" for image in self.arm64_images)
        )

    @property
    def ready(self) -> bool:
        return (
            self.probe_satisfied and self.provenance_ready and self.architecture_ready
        )

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "capability": self.requirement.capability,
            "source_kind": self.source_kind,
            "provider": self.provider,
            "package": self.manager_package,
            "required_version": self.requirement.version_constraint,
            "manager_installed": self.manager_installed,
            "probe_satisfied": self.probe_satisfied,
            "observed_version": self.observed_version,
            "executable": str(self.executable) if self.executable else None,
            "reason": self.requirement.reason,
        }
        if self.alternative_provider is not None:
            result["alternative_provider"] = self.alternative_provider.to_dict()
        if self.arm64_images is not None:
            result["image_architecture"] = {
                "required": "arm64",
                "verified": self.architecture_ready,
                "images": [
                    {
                        "role": image.role,
                        "path": str(image.path) if image.path is not None else None,
                        "architecture": image.architecture,
                    }
                    for image in self.arm64_images
                ],
            }
        return result


# Compatibility name for the pre-0.9 internal adapter surface.
HostPackageObservation = HostCapabilityObservation


@dataclass(frozen=True, slots=True)
class HostInstallReport:
    """Externally meaningful composed host-toolchain preflight result."""

    base_sbom_path: Path
    sbom_path: Path
    sbom: HostInstallSbom
    observations: tuple[HostCapabilityObservation, ...]
    coding_agent: str
    managed_paths: tuple[Path, ...] = ()
    installed: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return all(item.ready for item in self.observations)

    @property
    def missing(self) -> tuple[HostCapabilityObservation, ...]:
        return tuple(item for item in self.observations if not item.ready)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "literate-ai/host-install-report@2",
            "target": {
                "operating_system": self.sbom.target.operating_system,
                "architecture": self.sbom.target.architecture,
                "accelerator": self.sbom.target.accelerator,
            },
            "base_sbom": str(self.base_sbom_path),
            "realization_sbom": str(self.sbom_path),
            "toolchain_sources": list(self.sbom.base.sources),
            "composition_warnings": [
                item.to_dict() for item in self.sbom.base.warnings
            ],
            "package_manager": self.sbom.package_manager.identifier,
            "coding_agent": self.coding_agent,
            "ready": self.ready,
            "installed": list(self.installed),
            "managed_paths": [str(item) for item in self.managed_paths],
            "capabilities": [item.to_dict() for item in self.observations],
        }


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]
CommandLocator = Callable[[str, str | None], str | None]
ArtifactDownloader = Callable[[str, Path], None]


def detect_current_install_target(
    *, environment: Mapping[str, str] | None = None
) -> HostInstallTarget:
    """Detect the current OS, architecture, distribution family, and GPU axis."""

    configured = os.environ if environment is None else environment
    host_paths = resolve_host_paths(environment=configured)
    release: dict[str, str] = {}
    if host_paths.os_release_file is not None:
        release_path = Path(host_paths.os_release_file)
        try:
            release = parse_os_release(release_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            release = {}
        except (OSError, UnicodeError) as exc:
            raise HostInstallError(
                "host-install.os-release-unreadable",
                f"could not read host OS identity from {release_path}: {exc}",
            ) from exc
    return detect_host_install_target(
        system=platform.system(),
        machine=platform.machine(),
        os_release=release,
        accelerator=configured.get(INSTALL_ACCELERATOR_ENVIRONMENT, "none"),
    )


def load_host_install_sbom(
    sbom_root: Path,
    target: HostInstallTarget,
    *,
    flavor_names: Sequence[str] = (),
) -> tuple[Path, HostInstallSbom]:
    """Load os-base, selected mix-ins, and one exact OS realization."""

    try:
        root = sbom_root.resolve(strict=True)
    except OSError as exc:
        raise HostInstallError(
            "host-install.sbom-root-unavailable",
            f"host-install Flavor directory is unavailable: {sbom_root}",
        ) from exc
    supported = _supported_sboms(root)
    path = root.joinpath(*target.relative_sbom_path.parts)
    if path not in supported:
        available = (
            "\n".join(
                f"  - {item.display()}"
                for item in supported_targets(
                    [candidate.relative_to(root) for candidate in supported]
                )
            )
            or "  (none)"
        )
        raise HostInstallError(
            "host-install.target-unsupported",
            f"no host-install realization exists for {target.display()}.\n"
            f"Supported tuples:\n{available}\n"
            f"SBOM directory: {root}\n"
            "Copy the nearest os-<name>/host-install tuple and update its "
            "package-manager and realization declarations to begin a new port.",
        )
    base_path = root.joinpath(*BASE_TOOLCHAIN_SBOM_RELATIVE_PATH.parts[1:])
    try:
        _require_regular_authored_file(root, base_path)
        base = parse_base_toolchain_sbom(_read_json(base_path))
        flavor_toolchains = _load_flavor_toolchains(root)
        unknown = sorted(
            name
            for name in set(flavor_names)
            if not (root / name / "flavor.md").is_file()
        )
        if unknown:
            raise HostInstallError(
                "host-install.flavor-unknown",
                "selected Flavor is unavailable: " + ", ".join(unknown),
            )
        automatic_name = _target_os_flavor(target)
        selected_names = tuple(
            dict.fromkeys(
                (
                    *flavor_names,
                    *((automatic_name,) if automatic_name in flavor_toolchains else ()),
                )
            )
        )
        selected = compose_toolchain_sboms(
            (
                base,
                *(
                    flavor_toolchains[name]
                    for name in selected_names
                    if name in flavor_toolchains
                ),
            )
        )
        catalog = compose_toolchain_sboms((base, *flavor_toolchains.values()))
        sbom = parse_host_install_sbom(
            _read_json(path),
            base=selected,
            catalog=catalog,
            expected_target=target,
        )
    except HostInstallError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HostInstallError(
            "host-install.sbom-unreadable",
            f"could not read host-install SBOM: {exc}",
        ) from exc
    except HostInstallRequirementError as exc:
        raise HostInstallError(exc.code, f"{path}: {exc.message}") from exc
    return path, sbom


def observe_host_install_dependencies(
    *,
    sbom_path: Path,
    sbom: HostInstallSbom,
    environment: Mapping[str, str] | None = None,
    runner: CommandRunner = subprocess.run,
    locator: CommandLocator | None = None,
    managed_tool_root: Path | None = None,
) -> HostInstallReport:
    """Observe native provenance and every selected Flavor capability."""

    configured = dict(os.environ if environment is None else environment)
    locate = locator or _locate_command
    tool_root = managed_tool_root or _managed_tool_root(sbom.target, configured)
    managed_paths = _existing_managed_paths(sbom, tool_root)
    observed_environment = _prepend_paths(configured, managed_paths)
    observed_environment = _prepend_native_paths(observed_environment, sbom.packages)
    coding_agent = _select_coding_agent(
        sbom,
        environment=observed_environment,
        runner=runner,
        locator=locate,
    )
    required = {item.capability for item in sbom.base.capabilities}
    manager = sbom.package_manager
    query_path = locate(manager.query_executable, observed_environment.get("PATH"))
    native = tuple(
        _observe_native_package(
            requirement,
            sbom=sbom,
            query_path=query_path,
            environment=observed_environment,
            runner=runner,
            locator=locate,
        )
        for requirement in sbom.packages
        if requirement.capability in required
        and sbom.base.capability(requirement.capability).group is None
    )
    native_capabilities = {item.requirement.capability for item in native}
    managed = tuple(
        _observe_capability(
            sbom.base.capability(capability),
            source_kind="managed-archive",
            environment=observed_environment,
            runner=runner,
            locator=locate,
        )
        for artifact in sbom.artifacts
        for capability in artifact.capabilities
        if capability in required
        and capability not in native_capabilities
        and sbom.base.capability(capability).group is None
    )
    agent_native = next(
        (item for item in sbom.packages if item.capability == coding_agent), None
    )
    agent = (
        _observe_native_package(
            agent_native,
            sbom=sbom,
            query_path=query_path,
            environment=observed_environment,
            runner=runner,
            locator=locate,
        )
        if agent_native is not None
        else _observe_capability(
            sbom.base.capability(coding_agent),
            source_kind="managed-archive",
            environment=observed_environment,
            runner=runner,
            locator=locate,
        )
    )
    observations = (*native, *managed, agent)
    if (
        sbom.target.operating_system == "windows"
        and sbom.target.architecture == "arm64"
    ):
        observations = tuple(
            _observe_windows_arm64_images(item, sbom, observed_environment)
            for item in observations
        )
    base_path = sbom_path.parents[4] / "os-base" / "toolchain.cdx.json"
    return HostInstallReport(
        base_path,
        sbom_path,
        sbom,
        observations,
        coding_agent,
        managed_paths,
    )


def ensure_host_install_dependencies(
    *,
    sbom_root: Path,
    environment: Mapping[str, str] | None = None,
    target: HostInstallTarget | None = None,
    flavor_names: Sequence[str] = (),
    runner: CommandRunner = subprocess.run,
    locator: CommandLocator | None = None,
    downloader: ArtifactDownloader | None = None,
    input_function: Callable[[str], str] = input,
    interactive: bool | None = None,
    root_user: bool | None = None,
    managed_tool_root: Path | None = None,
) -> HostInstallReport:
    """Prove or explicitly install a composed Flavor toolchain contract."""

    configured = dict(os.environ if environment is None else environment)
    selected = target or detect_current_install_target(environment=configured)
    sbom_path, sbom = load_host_install_sbom(
        sbom_root, selected, flavor_names=flavor_names
    )
    tool_root = managed_tool_root or _managed_tool_root(selected, configured)
    report = observe_host_install_dependencies(
        sbom_path=sbom_path,
        sbom=sbom,
        environment=configured,
        runner=runner,
        locator=locator,
        managed_tool_root=tool_root,
    )
    if report.ready:
        return report
    incompatible = [
        item
        for item in report.missing
        if not item.architecture_ready
        and (
            item.executable is not None
            or any(
                _unverified_existing_image(image) for image in item.arm64_images or ()
            )
        )
    ]
    if incompatible:
        raise HostInstallError(
            "host-install.native-image-unverified",
            "Existing Windows ARM64 tool images or runtime companions are not "
            "proven native: "
            + ", ".join(item.requirement.capability for item in incompatible)
            + ". Inspect the image_architecture observations; no tools were replaced.",
        )
    if (
        sbom.target.operating_system == "windows"
        and configured.get("CXX", "").strip()
        and any(item.requirement.capability == "cxx" for item in report.missing)
    ):
        raise HostInstallError(
            "host-install.compiler-command-unavailable",
            "The explicitly selected CXX command does not satisfy the selected "
            "compiler requirement. Inspect that command; no tools were replaced.",
        )
    consent = _installation_consent(
        configured,
        manager=sbom.package_manager.identifier,
        missing=report.missing,
        input_function=input_function,
        interactive=sys.stdin.isatty() if interactive is None else interactive,
    )
    if not consent:
        raise HostInstallError(
            "host-install.dependencies-declined",
            _requirements_message(report)
            + "\nNo host tools were changed. Rerun after installing them, or set "
            "LITAI_INSTALL_DEPENDENCIES=yes to authorize the declared native and "
            "per-user managed installations.",
        )

    locate = locator or _locate_command
    installed: list[str] = []
    missing_native_capabilities = {
        item.requirement.capability
        for item in report.missing
        if item.source_kind == "native-package"
    }
    native_requirements = tuple(
        {
            item.manager_package: item
            for item in sbom.packages
            if item.capability in missing_native_capabilities
        }.values()
    )
    if native_requirements:
        _require_package_manager(sbom, configured, locate)
        _install_packages(
            sbom,
            native_requirements,
            environment=configured,
            runner=runner,
            locator=locate,
            root_user=_is_root_user() if root_user is None else root_user,
        )
        installed.extend(
            f"native:{item.manager_package}" for item in native_requirements
        )

    missing_capabilities = {item.requirement.capability for item in report.missing}
    for artifact in sbom.artifacts:
        required = set(artifact.capabilities) & missing_capabilities
        if not required:
            continue
        if (
            any(sbom.base.capability(item).group == "coding-agent" for item in required)
            and report.coding_agent not in artifact.capabilities
        ):
            continue
        _install_managed_artifact(
            artifact,
            tool_root=tool_root,
            downloader=downloader or _download_artifact,
        )
        installed.append(f"artifact:{artifact.capabilities[0]}@{artifact.version}")

    verified = observe_host_install_dependencies(
        sbom_path=sbom_path,
        sbom=sbom,
        environment=configured,
        runner=runner,
        locator=locator,
        managed_tool_root=tool_root,
    )
    if not verified.ready:
        raise HostInstallError(
            "host-install.install-incomplete",
            _requirements_message(verified)
            + "\nInstallation commands completed, but the composed Flavor contract "
            "still cannot be proven. Restart the terminal if PATH changed, then "
            "rerun the operation.",
        )
    return HostInstallReport(
        verified.base_sbom_path,
        verified.sbom_path,
        verified.sbom,
        verified.observations,
        verified.coding_agent,
        verified.managed_paths,
        tuple(installed),
    )


def apply_host_install_path(report: HostInstallReport) -> None:
    """Expose verified native and per-user managed tools to child processes."""

    entries = [str(item) for item in report.managed_paths]
    entries.extend(
        str(item.executable.parent)
        for item in report.observations
        if item.executable is not None
    )
    os.environ["PATH"] = os.pathsep.join(
        (*dict.fromkeys(entries), os.environ.get("PATH", ""))
    )


def _load_flavor_toolchains(root: Path) -> dict[str, UniversalToolchainSbom]:
    result: dict[str, UniversalToolchainSbom] = {}
    for path in sorted(root.glob("*/host-toolchain.cdx.json")):
        _require_regular_authored_file(root, path)
        parsed = parse_flavor_toolchain_sbom(_read_json(path))
        name = path.parent.name
        if name in result:
            raise HostInstallError(
                "host-install.flavor-toolchain-duplicate",
                f"duplicate host toolchain authority for Flavor {name!r}",
            )
        result[name] = parsed
    return result


def _target_os_flavor(target: HostInstallTarget) -> str:
    if target.operating_system == "macos":
        return "os-macos"
    if target.operating_system == "windows":
        return "os-windows"
    if target.operating_system.startswith("linux-"):
        return "os-linux"
    return "os-" + target.operating_system


def _supported_sboms(root: Path) -> tuple[Path, ...]:
    result: list[Path] = []
    for path in root.glob("os-*/host-install/*/*/*.cdx.json"):
        if not path.is_file() or _has_symlink_between(root, path):
            continue
        try:
            path.resolve(strict=True).relative_to(root)
        except (OSError, ValueError):
            continue
        result.append(path)
    return tuple(sorted(result))


def _read_json(path: Path) -> object:
    return json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
    )


def _require_regular_authored_file(root: Path, path: Path) -> None:
    if not path.is_file() or _has_symlink_between(root, path):
        raise HostInstallError(
            "host-install.sbom-path-invalid",
            f"host-install SBOM must be a regular authored file below {root}: {path}",
        )
    try:
        path.resolve(strict=True).relative_to(root)
    except (OSError, ValueError) as exc:
        raise HostInstallError(
            "host-install.sbom-path-invalid",
            f"host-install SBOM escapes its Flavor root: {path}",
        ) from exc


def _has_symlink_between(root: Path, path: Path) -> bool:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return True
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _select_coding_agent(
    sbom: HostInstallSbom,
    *,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
) -> str:
    requested = environment.get(CODING_CLI_ENVIRONMENT, "").strip()
    realized = {item.capability for item in sbom.packages} | {
        capability
        for artifact in sbom.artifacts
        for capability in artifact.capabilities
    }
    supported = tuple(
        item.capability
        for item in sbom.base.coding_agents
        if item.capability in realized
    )
    if requested:
        if requested not in supported:
            raise HostInstallError(
                "host-install.coding-agent-unsupported",
                f"{CODING_CLI_ENVIRONMENT} selects {requested!r}; supported coding "
                f"agents are: {', '.join(supported)}",
            )
        return requested
    for requirement in sbom.base.coding_agents:
        if requirement.capability not in supported:
            continue
        observation = _observe_capability(
            requirement,
            source_kind="coding-agent",
            environment=environment,
            runner=runner,
            locator=locator,
        )
        if observation.ready:
            return requirement.capability
    default = sbom.base.default_coding_agent
    if default is None or default not in supported:
        raise HostInstallError(
            "host-install.coding-agent-default-missing",
            "the declared default coding agent has no realization for this tuple; "
            f"select {CODING_CLI_ENVIRONMENT} from: {', '.join(supported)}",
        )
    return default


def _observe_native_package(
    requirement: HostPackageRequirement,
    *,
    sbom: HostInstallSbom,
    query_path: str | None,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
) -> HostCapabilityObservation:
    package_present = False
    if query_path is not None:
        query_arguments = _expand_single(
            sbom.package_manager.query_arguments,
            token="{package}",
            replacement=requirement.manager_package,
        )
        query = runner(
            (query_path, *query_arguments),
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            env=dict(environment),
        )
        package_present = (
            query.returncode == 0
            and requirement.manager_package.casefold()
            in (query.stdout + query.stderr).casefold()
        )
    base = replace(
        sbom.base.capability(requirement.capability),
        probe_candidates=requirement.probe_candidates,
        probe_arguments=requirement.probe_arguments,
    )
    command = None
    if requirement.capability == "cxx" and sbom.target.operating_system == "windows":
        selected = environment.get("CXX", "").strip()
        if selected:
            try:
                parsed = tuple(shlex.split(selected, posix=False))
            except ValueError as exc:
                raise HostInstallError(
                    "host-install.compiler-command-invalid", "CXX is not a command"
                ) from exc
            first = parsed[0]
            if len(first) >= 2 and first[0] == first[-1] and first[0] in {'"', "'"}:
                first = first[1:-1]
            command = (first, *parsed[1:])
        elif (
            _locate_candidate(
                base.probe_candidates, environment=environment, locator=locator
            )
            is None
        ):
            try:
                compiler = discover_native_msvc_compiler(
                    sbom.target.architecture, environment
                )
            except (OSError, WindowsMsvcDiscoveryError) as exc:
                raise HostInstallError(
                    "host-install.native-image-unverified",
                    "Installed Visual Studio toolset cannot be observed safely; "
                    "no tools were replaced.",
                ) from exc
            if compiler is not None:
                command = (str(compiler),)
    pre_probe_identity: _FileIdentity | None = None
    if not package_present and requirement.alternative_provider == "rustup":
        pre_probe_executable = _locate_candidate(
            base.probe_candidates if command is None else (command[0],),
            environment=environment,
            locator=locator,
        )
        if pre_probe_executable is not None:
            pre_probe_identity = _observe_file_identity(pre_probe_executable)
    probe = _probe_capability(
        base,
        environment=environment,
        runner=runner,
        locator=locator,
        command=command,
        target_architecture=(
            sbom.target.architecture
            if requirement.capability == "cxx"
            and sbom.target.operating_system == "windows"
            else None
        ),
    )
    if package_present:
        return HostCapabilityObservation(
            base,
            "native-package",
            requirement.manager_package,
            True,
            probe[0],
            probe[1],
            probe[2],
            provider=sbom.package_manager.identifier,
        )
    if (
        requirement.alternative_provider == "rustup"
        and probe[0]
        and probe[1] is not None
        and probe[2] is not None
    ):
        provenance = _verify_rustup_provenance(
            requirement,
            base=base,
            sbom=sbom,
            executable=probe[2],
            observed_version=probe[1],
            pre_probe_identity=pre_probe_identity,
            environment=environment,
            runner=runner,
            locator=locator,
        )
        if provenance is not None:
            return HostCapabilityObservation(
                base,
                "alternative-provider",
                None,
                False,
                probe[0],
                probe[1],
                probe[2],
                provider=provenance.provider,
                alternative_provider=provenance,
            )
    return HostCapabilityObservation(
        base,
        "native-package",
        requirement.manager_package,
        False,
        probe[0],
        probe[1],
        probe[2],
    )


def _observe_capability(
    requirement: UniversalCapabilityRequirement,
    *,
    source_kind: str,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
) -> HostCapabilityObservation:
    satisfied, version, executable = _probe_capability(
        requirement, environment=environment, runner=runner, locator=locator
    )
    return HostCapabilityObservation(
        requirement,
        source_kind,
        None,
        None,
        satisfied,
        version,
        executable,
        provider=source_kind if satisfied else None,
    )


def _python_runtime_image() -> Path | None:
    """Locate the DLL loaded by this interpreter; do not guess its filename."""
    handle = getattr(sys, "dllhandle", None)
    if os.name != "nt" or not isinstance(handle, int):
        return None
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    locate = kernel.GetModuleFileNameW
    locate.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    locate.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    count = locate(wintypes.HMODULE(handle), buffer, len(buffer))
    return Path(buffer.value) if 0 < count < len(buffer) else None


def _unverified_existing_image(image: HostImageArchitecture) -> bool:
    if image.architecture == "arm64" or image.path is None:
        return False
    try:
        image.path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return False
    except OSError:
        # Unreadable is not permission to replace an independently owned tool.
        return True
    return True


def _observe_windows_arm64_images(
    observation: HostCapabilityObservation,
    sbom: HostInstallSbom,
    environment: Mapping[str, str],
) -> HostCapabilityObservation:
    """Observe actual images; a version string is not native-architecture proof."""
    requirement = observation.requirement
    if requirement.probe_kind == "file-group":
        paths = [
            (
                "runtime-image",
                Path(_expand_environment_candidate(candidate, environment)),
            )
            for candidate in requirement.probe_candidates
        ]
    else:
        paths = [("executable", observation.executable)]
    if observation.alternative_provider is not None:
        paths.append(
            (
                "alternative-provider-manager",
                observation.alternative_provider.manager_executable,
            )
        )
        paths.append(
            (
                "selected-toolchain-executable",
                observation.alternative_provider.selected_executable,
            )
        )
    if requirement.probe_kind in {"current-python", "python-module"}:
        paths.append(("python-runtime", _python_runtime_image()))
    for artifact in sbom.artifacts:
        if requirement.capability not in artifact.capabilities:
            continue
        relative = PurePosixPath(artifact.executable_path)
        executable = observation.executable
        if executable is None:
            continue
        suffix = executable.parts[-len(relative.parts) :]
        if tuple(part.casefold() for part in suffix) != tuple(
            part.casefold() for part in relative.parts
        ):
            if artifact.required_runtime_paths:
                paths.append(("artifact-runtime-layout", None))
            continue
        root = executable.parents[len(relative.parts) - 1]
        paths.extend(
            ("artifact-runtime-image", root.joinpath(*PurePosixPath(name).parts))
            for name in artifact.required_runtime_paths
            if PurePosixPath(name).suffix.casefold() != ".json"
        )
    images = []
    for role, path in paths:
        architecture = None
        if path is not None:
            try:
                architecture = observe_pe_architecture(path)
            except (OSError, ValueError):
                pass
        images.append(HostImageArchitecture(role, path, architecture))
    return replace(observation, arm64_images=tuple(images))


def _probe_capability(
    requirement: UniversalCapabilityRequirement,
    *,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
    command: tuple[str, ...] | None = None,
    target_architecture: str | None = None,
) -> tuple[bool, str | None, Path | None]:
    if requirement.probe_kind == "current-python":
        observed = platform.python_version()
        return (
            version_satisfies(observed, requirement.version_constraint),
            observed,
            Path(sys.executable).resolve(),
        )
    if requirement.probe_kind == "python-module":
        completed = runner(
            (sys.executable, *requirement.probe_arguments),
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
            env=dict(environment),
        )
        observed = platform.python_version()
        return (
            completed.returncode == 0
            and version_satisfies(observed, requirement.version_constraint),
            observed,
            Path(sys.executable).resolve(),
        )
    if requirement.probe_kind == "file-group":
        paths = tuple(
            Path(_expand_environment_candidate(candidate, environment))
            for candidate in requirement.probe_candidates
        )
        if not all(path.is_absolute() and path.is_file() for path in paths):
            return False, None, None
        return True, "complete", paths[0].resolve().parent
    executable = _locate_candidate(
        requirement.probe_candidates if command is None else (command[0],),
        environment=environment,
        locator=locator,
    )
    if executable is None:
        return False, None, None
    completed = _run_bounded_command(
        (
            str(executable),
            *(() if command is None else command[1:]),
            *requirement.probe_arguments,
        ),
        environment=environment,
        runner=runner,
        timeout_seconds=_PROBE_TIMEOUT_SECONDS,
        max_output_bytes=_PROBE_MAX_OUTPUT_BYTES,
        strict_utf8=False,
    )
    if completed is None:
        return False, None, executable
    returncode, stdout, stderr = completed
    output = (stdout + stderr).strip()
    if target_architecture is not None:
        try:
            observed_target = selected_msvc_target(executable, output, environment)
        except WindowsMsvcDiscoveryError as exc:
            raise HostInstallError(
                "host-install.compiler-target-unverified",
                "The selected compiler's compilation target cannot be proven; "
                "no tools were replaced.",
            ) from exc
        if observed_target != target_architecture:
            raise HostInstallError(
                "host-install.compiler-target-mismatch",
                "The selected compiler targets another architecture; "
                "no tools were replaced.",
            )
        # cl /? writes help to stdout and its version banner to stderr. Numeric
        # switches such as /O1 must not become the observed compiler version.
        output = next(
            (
                line.strip()
                for line in output.splitlines()
                if line.strip().startswith(
                    "Microsoft (R) C/C++ Optimizing Compiler Version "
                )
            ),
            output,
        )
    return (
        returncode == 0 and version_satisfies(output, requirement.version_constraint),
        output[:256] or None,
        executable,
    )


def _run_bounded_subprocess(
    argv: tuple[str, ...],
    *,
    environment: Mapping[str, str],
    timeout_seconds: float,
    max_output_bytes: int,
) -> tuple[int, bytes, bytes] | None:
    """Run one subprocess with finite wall-clock, byte-output, and tree bounds."""
    ownership = create_process_tree_ownership()
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(environment),
            **ownership.popen_options,
        )
    except OSError:
        ownership.release()
        return None
    try:
        ownership.bind(process.pid)
        assert process.stdout is not None and process.stderr is not None
        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        overflow = threading.Event()
        read_error = threading.Event()

        def drain(name: str, stream) -> None:
            try:
                while True:
                    chunk = stream.read(16384)
                    if not chunk:
                        break
                    if len(buffers[name]) + len(chunk) > max_output_bytes:
                        overflow.set()
                        return
                    buffers[name].extend(chunk)
            except OSError:
                read_error.set()
            finally:
                with suppress(OSError):
                    stream.close()

        threads = (
            threading.Thread(
                target=drain, args=("stdout", process.stdout), daemon=True
            ),
            threading.Thread(
                target=drain, args=("stderr", process.stderr), daemon=True
            ),
        )
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + timeout_seconds
        while True:
            if overflow.is_set() or read_error.is_set():
                terminate_process_tree(process, ownership=ownership)
                with suppress(OSError):
                    process.stdout.close()
                with suppress(OSError):
                    process.stderr.close()
                for thread in threads:
                    thread.join(timeout=1.0)
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                terminate_process_tree(process, ownership=ownership)
                with suppress(OSError):
                    process.stdout.close()
                with suppress(OSError):
                    process.stderr.close()
                for thread in threads:
                    thread.join(timeout=1.0)
                return None
            try:
                returncode = process.wait(timeout=min(0.05, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        for thread in threads:
            remaining = max(0.05, deadline - time.monotonic())
            thread.join(timeout=remaining)
            if thread.is_alive():
                terminate_process_tree(process, ownership=ownership)
                return None
        if overflow.is_set() or read_error.is_set():
            return None
        return returncode, bytes(buffers["stdout"]), bytes(buffers["stderr"])
    finally:
        if process.poll() is None:
            terminate_process_tree(process, ownership=ownership)
        ownership.release()


def _run_bounded_command(
    argv: tuple[str, ...],
    *,
    environment: Mapping[str, str],
    runner: CommandRunner,
    timeout_seconds: float,
    max_output_bytes: int,
    strict_utf8: bool = True,
) -> tuple[int, str, str] | None:
    if runner is subprocess.run:
        completed = _run_bounded_subprocess(
            argv,
            environment=environment,
            timeout_seconds=timeout_seconds,
            max_output_bytes=max_output_bytes,
        )
        if completed is None:
            return None
        returncode, raw_stdout, raw_stderr = completed
        errors = "strict" if strict_utf8 else "replace"
        try:
            stdout = raw_stdout.decode("utf-8", errors=errors)
            stderr = raw_stderr.decode("utf-8", errors=errors)
        except UnicodeDecodeError:
            return None
        return returncode, stdout, stderr
    try:
        completed = runner(
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=dict(environment),
        )
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    stdout = completed.stdout
    stderr = completed.stderr
    if not isinstance(stdout, str) or not isinstance(stderr, str):
        return None
    if (
        len(stdout.encode("utf-8")) > max_output_bytes
        or len(stderr.encode("utf-8")) > max_output_bytes
    ):
        return None
    return completed.returncode, stdout, stderr


def _matches_rustup_tool_name(
    path: Path, expected: str, *, operating_system: str
) -> bool:
    name = path.name
    if operating_system == "windows":
        return name.casefold() in {expected.casefold(), f"{expected}.exe".casefold()}
    return name == expected


def _observe_file_identity(path: Path) -> _FileIdentity | None:
    if not path.is_absolute():
        return None
    try:
        link_target = os.readlink(path) if path.is_symlink() else None
        resolved = path.resolve(strict=True)
        st = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_EXECUTABLE_DIGEST_BYTES:
        return None
    if os.name != "nt" and not os.access(path, os.X_OK):
        return None
    try:
        with path.open("rb") as stream:
            fst = os.fstat(stream.fileno())
            if not stat.S_ISREG(fst.st_mode) or (
                fst.st_dev,
                fst.st_ino,
                fst.st_size,
                fst.st_mtime_ns,
                fst.st_ctime_ns,
            ) != (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns):
                return None
            hasher = hashlib.sha256()
            read_bytes = 0
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                read_bytes += len(block)
                if read_bytes > _MAX_EXECUTABLE_DIGEST_BYTES:
                    return None
                hasher.update(block)
            if read_bytes != fst.st_size:
                return None
        post = os.stat(path)
    except OSError:
        return None
    if (post.st_dev, post.st_ino, post.st_size, post.st_mtime_ns, post.st_ctime_ns) != (
        fst.st_dev,
        fst.st_ino,
        fst.st_size,
        fst.st_mtime_ns,
        fst.st_ctime_ns,
    ):
        return None
    return _FileIdentity(
        resolved_path=resolved,
        link_target=link_target,
        device=fst.st_dev,
        inode=fst.st_ino,
        size=fst.st_size,
        mtime_ns=fst.st_mtime_ns,
        ctime_ns=fst.st_ctime_ns,
        digest=hasher.hexdigest(),
    )


def _same_file_identity(first: _FileIdentity, second: _FileIdentity) -> bool:
    if first.inode != 0 and second.inode != 0:
        same_node = (first.device, first.inode) == (second.device, second.inode)
    else:
        same_node = first.resolved_path == second.resolved_path
    return (
        same_node
        and first.size == second.size
        and first.mtime_ns == second.mtime_ns
        and first.ctime_ns == second.ctime_ns
        and first.digest == second.digest
    )


def _file_identity_unchanged(
    before: _FileIdentity, after: _FileIdentity | None
) -> bool:
    return after is not None and before == after


def _parse_rustup_env_wrapper(
    path: Path, identity: _FileIdentity
) -> tuple[tuple[tuple[str, str], ...], Path] | None:
    """Parse a strict single-exec POSIX env wrapper such as Homebrew rustup's."""
    if identity.size == 0 or identity.size > _RUSTUP_ENV_WRAPPER_MAX_BYTES:
        return None
    try:
        with path.open("rb") as stream:
            raw = stream.read(_RUSTUP_ENV_WRAPPER_MAX_BYTES + 1)
    except OSError:
        return None
    if len(raw) != identity.size or hashlib.sha256(raw).hexdigest() != identity.digest:
        return None
    if b"\x00" in raw:
        return None
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None
    lines = text.splitlines()
    if len(lines) != 2 or lines[0] not in _RUSTUP_ENV_WRAPPER_SHEBANGS:
        return None
    remainder = lines[1]
    assignments: list[tuple[str, str]] = []
    seen_vars: set[str] = set()
    while len(assignments) <= len(_RUSTUP_ENV_WRAPPER_ALLOWED_VARS):
        match = _RUSTUP_ENV_WRAPPER_ASSIGNMENT.match(remainder)
        if match is None:
            break
        var_name, var_value = match.group(1), match.group(2)
        if var_name not in _RUSTUP_ENV_WRAPPER_ALLOWED_VARS or var_name in seen_vars:
            return None
        seen_vars.add(var_name)
        assignments.append((var_name, var_value))
        remainder = remainder[match.end() :]
    exec_match = _RUSTUP_ENV_WRAPPER_EXEC.match(remainder)
    if exec_match is None:
        return None
    target = Path(exec_match.group(1))
    if not target.is_absolute():
        return None
    return tuple(assignments), target


def _prove_paired_rustup_env_wrappers(
    *,
    executable: Path,
    executable_identity: _FileIdentity,
    manager_executable: Path,
    manager_identity: _FileIdentity,
    capability: str,
    operating_system: str,
) -> tuple[Path, _FileIdentity, Path, _FileIdentity] | None:
    """Prove sibling env-wrapper scripts that delegate to the same rustup binary."""
    if operating_system == "windows":
        return None
    if (
        executable_identity.resolved_path.parent
        != manager_identity.resolved_path.parent
    ):
        return None
    parsed_exec = _parse_rustup_env_wrapper(executable, executable_identity)
    parsed_mgr = _parse_rustup_env_wrapper(manager_executable, manager_identity)
    if parsed_exec is None or parsed_mgr is None:
        return None
    exec_env, exec_target = parsed_exec
    mgr_env, mgr_target = parsed_mgr
    if exec_env != mgr_env:
        return None
    if not (
        _matches_rustup_tool_name(
            exec_target, capability, operating_system=operating_system
        )
        and _matches_rustup_tool_name(
            mgr_target, "rustup", operating_system=operating_system
        )
    ):
        return None
    exec_target_identity = _observe_file_identity(exec_target)
    mgr_target_identity = _observe_file_identity(mgr_target)
    if exec_target_identity is None or mgr_target_identity is None:
        return None
    if not _same_file_identity(exec_target_identity, mgr_target_identity):
        return None
    return exec_target, exec_target_identity, mgr_target, mgr_target_identity


def _verify_rustup_provenance(
    requirement: HostPackageRequirement,
    *,
    base: UniversalCapabilityRequirement,
    sbom: HostInstallSbom,
    executable: Path,
    observed_version: str,
    pre_probe_identity: _FileIdentity | None,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
) -> HostAlternativeProviderProvenance | None:
    operating_system = sbom.target.operating_system
    if (
        requirement.alternative_provider != "rustup"
        or requirement.capability not in _RUSTUP_CAPABILITIES
        or base.probe_kind != "command"
        or not _matches_rustup_tool_name(
            executable, requirement.capability, operating_system=operating_system
        )
    ):
        return None
    executable_identity = _observe_file_identity(executable)
    if executable_identity is None:
        return None
    if pre_probe_identity is not None and not _file_identity_unchanged(
        pre_probe_identity, executable_identity
    ):
        return None
    manager_candidates = (
        ("rustup.exe", "rustup")
        if operating_system == "windows"
        else ("rustup", "rustup.exe")
    )
    manager_executable = _locate_candidate(
        manager_candidates, environment=environment, locator=locator
    )
    if manager_executable is None or not _matches_rustup_tool_name(
        manager_executable, "rustup", operating_system=operating_system
    ):
        return None
    manager_identity = _observe_file_identity(manager_executable)
    if manager_identity is None:
        return None

    version_probe = _run_bounded_command(
        (str(manager_executable), "--version"),
        environment=environment,
        runner=runner,
        timeout_seconds=_RUSTUP_PROBE_TIMEOUT_SECONDS,
        max_output_bytes=_RUSTUP_MAX_OUTPUT_BYTES,
        strict_utf8=True,
    )
    if version_probe is None:
        return None
    version_rc, version_stdout, version_stderr = version_probe
    if version_rc != 0 or "\x00" in version_stdout or "\x00" in version_stderr:
        return None
    version_lines = version_stdout.splitlines()
    if not version_lines:
        return None
    manager_version = version_lines[0].strip()
    if _RUSTUP_VERSION_LINE.match(manager_version) is None:
        return None
    if not _file_identity_unchanged(
        manager_identity, _observe_file_identity(manager_executable)
    ):
        return None

    which_probe = _run_bounded_command(
        (str(manager_executable), "which", requirement.capability),
        environment=environment,
        runner=runner,
        timeout_seconds=_RUSTUP_PROBE_TIMEOUT_SECONDS,
        max_output_bytes=_RUSTUP_MAX_OUTPUT_BYTES,
        strict_utf8=True,
    )
    if which_probe is None:
        return None
    which_rc, which_stdout, which_stderr = which_probe
    if which_rc != 0 or "\x00" in which_stdout or "\x00" in which_stderr:
        return None
    if not _file_identity_unchanged(
        manager_identity, _observe_file_identity(manager_executable)
    ):
        return None
    which_lines = which_stdout.splitlines()
    if len(which_lines) != 1:
        return None
    selected_raw = which_lines[0]
    if not selected_raw or selected_raw != selected_raw.strip():
        return None
    selected_executable = Path(selected_raw)
    if not selected_executable.is_absolute() or not _matches_rustup_tool_name(
        selected_executable,
        requirement.capability,
        operating_system=operating_system,
    ):
        return None
    selected_identity = _observe_file_identity(selected_executable)
    if selected_identity is None or _same_file_identity(
        selected_identity, manager_identity
    ):
        return None

    wrapper_targets: tuple[tuple[Path, _FileIdentity], ...] = ()
    if _same_file_identity(executable_identity, manager_identity):
        invocation_kind = "multicall-proxy"
    else:
        paired = _prove_paired_rustup_env_wrappers(
            executable=executable,
            executable_identity=executable_identity,
            manager_executable=manager_executable,
            manager_identity=manager_identity,
            capability=requirement.capability,
            operating_system=operating_system,
        )
        if paired is not None:
            exec_target, exec_target_identity, mgr_target, mgr_target_identity = paired
            if _same_file_identity(selected_identity, mgr_target_identity):
                return None
            wrapper_targets = (
                (exec_target, exec_target_identity),
                (mgr_target, mgr_target_identity),
            )
            invocation_kind = "multicall-proxy"
        elif (
            executable_identity.resolved_path == selected_identity.resolved_path
            and _same_file_identity(executable_identity, selected_identity)
        ):
            invocation_kind = "direct-toolchain"
        else:
            return None

    if invocation_kind == "multicall-proxy":
        selected_probe = _run_bounded_command(
            (str(selected_executable), *base.probe_arguments),
            environment=environment,
            runner=runner,
            timeout_seconds=_RUSTUP_PROBE_TIMEOUT_SECONDS,
            max_output_bytes=_RUSTUP_MAX_OUTPUT_BYTES,
            strict_utf8=True,
        )
        if selected_probe is None:
            return None
        selected_rc, selected_stdout, selected_stderr = selected_probe
        if selected_rc != 0 or "\x00" in selected_stdout or "\x00" in selected_stderr:
            return None
        selected_output = (selected_stdout + selected_stderr).strip()
        if (
            not version_satisfies(selected_output, base.version_constraint)
            or (selected_output[:256] or None) != observed_version
        ):
            return None

    if not (
        _file_identity_unchanged(
            executable_identity, _observe_file_identity(executable)
        )
        and _file_identity_unchanged(
            manager_identity, _observe_file_identity(manager_executable)
        )
        and _file_identity_unchanged(
            selected_identity, _observe_file_identity(selected_executable)
        )
        and all(
            _file_identity_unchanged(identity, _observe_file_identity(target_path))
            for target_path, identity in wrapper_targets
        )
    ):
        return None

    return HostAlternativeProviderProvenance(
        provider="rustup",
        manager_executable=manager_executable,
        manager_version=manager_version[:256],
        invocation_kind=invocation_kind,
        selected_executable=selected_executable,
    )


def _installation_consent(
    environment: Mapping[str, str],
    *,
    manager: str,
    missing: Sequence[HostCapabilityObservation],
    input_function: Callable[[str], str],
    interactive: bool,
) -> bool:
    configured = environment.get(INSTALL_DEPENDENCIES_ENVIRONMENT)
    if configured is not None:
        normalized = configured.strip().casefold()
        if normalized in _YES:
            return True
        if normalized in _NO:
            return False
        raise HostInstallError(
            "host-install.consent-invalid",
            f"{INSTALL_DEPENDENCIES_ENVIRONMENT} must be yes or no, not {configured!r}",
        )
    if not interactive:
        return False
    capabilities = ", ".join(item.requirement.capability for item in missing)
    answer = input_function(
        f"Install required tools ({capabilities}) using {manager} and per-user "
        "managed archives? [y/N] "
    )
    return answer.strip().casefold() in _YES


def _require_package_manager(
    sbom: HostInstallSbom,
    environment: Mapping[str, str],
    locator: CommandLocator,
) -> None:
    manager = sbom.package_manager
    if (
        locator(manager.executable, environment.get("PATH")) is None
        or locator(manager.query_executable, environment.get("PATH")) is None
    ):
        raise HostInstallError(
            "host-install.manager-missing",
            f"native package manager {manager.identifier!r} requires "
            f"{manager.executable!r} and {manager.query_executable!r} on PATH. "
            "Bootstrap that operating-system package manager, then rerun.",
        )


def _install_packages(
    sbom: HostInstallSbom,
    requirements: tuple[HostPackageRequirement, ...],
    *,
    environment: Mapping[str, str],
    runner: CommandRunner,
    locator: CommandLocator,
    root_user: bool,
) -> None:
    manager = sbom.package_manager
    prefix: tuple[str, ...] = ()
    if manager.elevation_executable is not None and not root_user:
        elevation = locator(manager.elevation_executable, environment.get("PATH"))
        if elevation is None:
            raise HostInstallError(
                "host-install.elevation-missing",
                f"package manager {manager.identifier!r} requires "
                f"{manager.elevation_executable!r} for installation",
            )
        prefix = (elevation,)
    if manager.preinstall_executable is not None:
        executable = locator(manager.preinstall_executable, environment.get("PATH"))
        if executable is None:
            raise HostInstallError(
                "host-install.preinstall-command-missing",
                f"preinstall command {manager.preinstall_executable!r} is absent",
            )
        _run_install_command(
            (*prefix, executable, *manager.preinstall_arguments),
            manager=manager.identifier,
            environment=environment,
            runner=runner,
        )
    install = locator(manager.install_executable, environment.get("PATH"))
    if install is None:
        raise HostInstallError(
            "host-install.install-command-missing",
            f"install command {manager.install_executable!r} is absent",
        )
    overrides = tuple(item for item in requirements if item.install_arguments)
    packages = tuple(
        item.manager_package for item in requirements if not item.install_arguments
    )
    argument_sets = (
        (
            _expand_many(
                manager.install_arguments,
                token="{packages}",
                replacements=packages,
            ),
        )
        if manager.install_mode == "batch" and packages
        else tuple(
            _expand_single(
                manager.install_arguments, token="{package}", replacement=package
            )
            for package in packages
        )
    )
    override_sets = tuple(
        _expand_single(
            item.install_arguments,
            token="{package}",
            replacement=item.manager_package,
        )
        for item in overrides
    )
    for arguments in (*argument_sets, *override_sets):
        _run_install_command(
            (*prefix, install, *arguments),
            manager=manager.identifier,
            environment=environment,
            runner=runner,
        )


def _install_managed_artifact(
    artifact: HostManagedArtifact,
    *,
    tool_root: Path,
    downloader: ArtifactDownloader,
) -> Path:
    destination = _artifact_destination(tool_root, artifact)
    if _artifact_manifest_matches(destination, artifact):
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".literate-ai-download-", dir=destination.parent
    ) as download_directory:
        archive = Path(download_directory) / "artifact"
        downloader(artifact.url, archive)
        observed = _file_digest(archive, artifact.digest_algorithm)
        if observed != artifact.digest:
            raise HostInstallError(
                "host-install.artifact-digest-mismatch",
                f"managed artifact {artifact.name!r} {artifact.digest_algorithm} "
                f"was {observed}, expected {artifact.digest}",
            )
        staging = Path(
            tempfile.mkdtemp(prefix=".literate-ai-extract-", dir=destination.parent)
        )
        try:
            _extract_archive(archive, artifact, staging)
            _normalize_artifact_executable(staging, artifact)
            manifest = {
                "schema": "literate-ai/managed-tool-artifact@1",
                "url": artifact.url,
                "digest_algorithm": artifact.digest_algorithm,
                "digest": artifact.digest,
                "version": artifact.version,
                "capabilities": list(artifact.capabilities),
                "required_runtime_paths": list(artifact.required_runtime_paths),
            }
            (staging / _ARTIFACT_MANIFEST).write_text(
                json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
                encoding="utf-8",
            )
            try:
                staging.replace(destination)
            except FileExistsError:
                if not _artifact_manifest_matches(destination, artifact):
                    raise HostInstallError(
                        "host-install.artifact-destination-conflict",
                        f"managed artifact destination already exists: {destination}",
                    ) from None
            return destination
        finally:
            if staging.exists():
                shutil.rmtree(staging)


def _normalize_artifact_executable(
    destination: Path, artifact: HostManagedArtifact
) -> None:
    source = destination.joinpath(*PurePosixPath(artifact.executable_path).parts)
    target = _artifact_executable_target(destination, artifact)
    if not source.is_file():
        raise HostInstallError(
            "host-install.artifact-executable-missing",
            f"managed artifact lacks declared executable {artifact.executable_path!r}",
        )
    if source != target:
        if target.exists():
            raise HostInstallError(
                "host-install.artifact-executable-conflict",
                "managed artifact executable name conflicts: "
                f"{artifact.executable_name}",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        source.replace(target)
    if os.name != "nt":
        target.chmod(target.stat().st_mode | 0o700)


def _download_artifact(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "literate-ai/0.9"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
            with destination.open("wb") as output:
                shutil.copyfileobj(response, output, length=1024 * 1024)
    except (OSError, urllib.error.URLError) as exc:
        raise HostInstallError(
            "host-install.artifact-download-failed",
            f"could not download managed artifact {url}: {exc}",
        ) from exc


def _extract_archive(
    archive: Path, artifact: HostManagedArtifact, destination: Path
) -> None:
    if artifact.archive_format == "file":
        target = destination.joinpath(*PurePosixPath(artifact.executable_path).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archive, target)
    elif artifact.archive_format == "zip":
        _extract_zip(archive, artifact.strip_prefix, destination)
    else:
        mode = "r:gz" if artifact.archive_format == "tar.gz" else "r:xz"
        _extract_tar(archive, artifact.strip_prefix, destination, mode=mode)


def _extract_zip(archive: Path, strip_prefix: str, destination: Path) -> None:
    count = 0
    total = 0
    try:
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                count += 1
                total += member.file_size
                _check_archive_limits(count, total)
                relative = _stripped_archive_path(member.filename, strip_prefix)
                if relative is None:
                    continue
                file_type = (member.external_attr >> 16) & 0o170000
                if file_type == 0o120000:
                    raise HostInstallError(
                        "host-install.archive-member-invalid",
                        "managed zip archives may not contain symbolic links",
                    )
                target = destination.joinpath(*relative.parts)
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                mode = (member.external_attr >> 16) & 0o777
                if mode:
                    target.chmod(mode)
    except HostInstallError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise HostInstallError(
            "host-install.archive-invalid", f"managed zip archive is invalid: {exc}"
        ) from exc


def _extract_tar(
    archive: Path, strip_prefix: str, destination: Path, *, mode: str
) -> None:
    count = 0
    total = 0
    deferred: list[tuple[bool, PurePosixPath, PurePosixPath]] = []
    try:
        with tarfile.open(archive, mode) as bundle:
            for member in bundle:
                count += 1
                total += member.size
                _check_archive_limits(count, total)
                relative = _stripped_archive_path(member.name, strip_prefix)
                if relative is None:
                    continue
                target = destination.joinpath(*relative.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if member.issym() or member.islnk():
                    link = _tar_link_target(member, relative, strip_prefix)
                    deferred.append((member.issym(), relative, link))
                    continue
                if not member.isfile():
                    raise HostInstallError(
                        "host-install.archive-member-invalid",
                        "managed tar archive contains unsupported member "
                        f"{member.name!r}",
                    )
                source = bundle.extractfile(member)
                if source is None:
                    raise HostInstallError(
                        "host-install.archive-member-invalid",
                        f"managed tar member cannot be read: {member.name!r}",
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                target.chmod(member.mode & 0o777)
        _materialize_archive_links(deferred, destination)
    except HostInstallError:
        raise
    except (OSError, tarfile.TarError) as exc:
        raise HostInstallError(
            "host-install.archive-invalid", f"managed tar archive is invalid: {exc}"
        ) from exc


def _normalize_contained_link(
    base: PurePosixPath, linkname: str, member_name: str
) -> PurePosixPath:
    normalized = linkname.replace("\\", "/")
    if (
        not normalized
        or normalized.startswith("/")
        or (len(normalized) >= 2 and normalized[1] == ":")
    ):
        raise HostInstallError(
            "host-install.archive-link-invalid",
            f"archive link {member_name!r} uses an absolute target {linkname!r}",
        )
    stack = [part for part in base.parts if part not in {"", "."}]
    for part in PurePosixPath(normalized).parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if not stack:
                raise HostInstallError(
                    "host-install.archive-link-invalid",
                    f"archive link {member_name!r} escapes the extraction root",
                )
            stack.pop()
            continue
        stack.append(part)
    if not stack:
        raise HostInstallError(
            "host-install.archive-link-invalid",
            f"archive link {member_name!r} targets the extraction root",
        )
    return PurePosixPath(*stack)


def _tar_link_target(
    member: tarfile.TarInfo, member_relative: PurePosixPath, strip_prefix: str
) -> PurePosixPath:
    if member.issym():
        return _normalize_contained_link(
            member_relative.parent, member.linkname, member.name
        )
    raw = member.linkname.replace("\\", "/")
    if not raw or raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise HostInstallError(
            "host-install.archive-link-invalid",
            f"archive hardlink {member.name!r} uses an absolute target "
            f"{member.linkname!r}",
        )
    try:
        relative = _stripped_archive_path(raw, strip_prefix)
    except HostInstallError as exc:
        raise HostInstallError(
            "host-install.archive-link-invalid",
            f"archive hardlink {member.name!r} escapes the declared strip prefix",
        ) from exc
    if relative is None:
        raise HostInstallError(
            "host-install.archive-link-invalid",
            f"archive hardlink {member.name!r} targets the extraction root",
        )
    return relative


def _materialize_archive_links(
    pending: Sequence[tuple[bool, PurePosixPath, PurePosixPath]], destination: Path
) -> None:
    resolved_destination = destination.resolve(strict=True)
    unresolved = list(pending)
    while unresolved:
        remaining: list[tuple[bool, PurePosixPath, PurePosixPath]] = []
        progressed = False
        for is_symlink, target_relative, source_relative in unresolved:
            target = destination.joinpath(*target_relative.parts)
            source = destination.joinpath(*source_relative.parts)
            try:
                target.relative_to(destination)
                source.relative_to(destination)
            except ValueError as exc:
                raise HostInstallError(
                    "host-install.archive-link-invalid",
                    "archive link escapes the extraction root",
                ) from exc
            if target_relative == source_relative:
                raise HostInstallError(
                    "host-install.archive-link-invalid",
                    f"archive link {str(target_relative)!r} references itself",
                )
            if not source.exists():
                remaining.append((is_symlink, target_relative, source_relative))
                continue
            resolved_source = source.resolve(strict=True)
            try:
                resolved_source.relative_to(resolved_destination)
            except ValueError as exc:
                raise HostInstallError(
                    "host-install.archive-link-invalid",
                    "archive link escapes the extraction root",
                ) from exc
            if target.exists() or target.is_symlink():
                raise HostInstallError(
                    "host-install.archive-link-invalid",
                    f"archive link target already exists: {str(target_relative)!r}",
                )
            current = destination
            for part in target_relative.parent.parts:
                current = current / part
                if current.is_symlink():
                    raise HostInstallError(
                        "host-install.archive-link-invalid",
                        "archive link traverses a symbolic link parent: "
                        f"{str(target_relative)!r}",
                    )
            target.parent.mkdir(parents=True, exist_ok=True)
            if is_symlink:
                relative_link = os.path.relpath(source, start=target.parent)
                if os.name != "nt":
                    target.symlink_to(relative_link)
                else:
                    try:
                        target.symlink_to(
                            relative_link,
                            target_is_directory=resolved_source.is_dir(),
                        )
                    except OSError as exc:
                        if not resolved_source.is_file():
                            raise HostInstallError(
                                "host-install.archive-link-invalid",
                                "archive directory symlink cannot be materialized: "
                                f"{exc}",
                            ) from exc
                        shutil.copy2(resolved_source, target)
            else:
                if not resolved_source.is_file():
                    raise HostInstallError(
                        "host-install.archive-link-invalid",
                        "archive hardlink must reference a regular file",
                    )
                try:
                    os.link(resolved_source, target)
                except OSError:
                    shutil.copy2(resolved_source, target)
            progressed = True
        if not progressed:
            raise HostInstallError(
                "host-install.archive-link-invalid",
                "archive contains an unresolved or cyclic link",
            )
        unresolved = remaining


def _stripped_archive_path(name: str, strip_prefix: str) -> PurePosixPath | None:
    path = PurePosixPath(name.replace("\\", "/"))
    prefix = PurePosixPath(strip_prefix)
    if path.is_absolute() or any(part == ".." for part in path.parts):
        raise HostInstallError(
            "host-install.archive-traversal",
            f"managed archive member escapes extraction root: {name!r}",
        )
    try:
        relative = path if strip_prefix == "." else path.relative_to(prefix)
    except ValueError as exc:
        raise HostInstallError(
            "host-install.archive-prefix-mismatch",
            "managed archive member is outside strip-prefix "
            f"{strip_prefix!r}: {name!r}",
        ) from exc
    if str(relative) in {"", "."}:
        return None
    return relative


def _check_archive_limits(count: int, total: int) -> None:
    if count > _MAX_ARCHIVE_MEMBERS or total > _MAX_ARCHIVE_BYTES:
        raise HostInstallError(
            "host-install.archive-limit-exceeded",
            "managed archive exceeds the member-count or expanded-size limit",
        )


def _artifact_destination(tool_root: Path, artifact: HostManagedArtifact) -> Path:
    return (
        tool_root
        / artifact.capabilities[0]
        / f"{artifact.version}-{artifact.digest[:12]}"
    )


def _artifact_manifest_matches(
    destination: Path, artifact: HostManagedArtifact
) -> bool:
    try:
        manifest = json.loads(
            (destination / _ARTIFACT_MANIFEST).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    return (
        isinstance(manifest, dict)
        and manifest.get("url") == artifact.url
        and manifest.get("digest_algorithm") == artifact.digest_algorithm
        and manifest.get("digest") == artifact.digest
        and manifest.get("version") == artifact.version
        and manifest.get("capabilities") == list(artifact.capabilities)
        and manifest.get("required_runtime_paths", [])
        == list(artifact.required_runtime_paths)
        and _artifact_executable_target(destination, artifact).is_file()
        and all(
            destination.joinpath(*PurePosixPath(item).parts).is_file()
            for item in artifact.required_runtime_paths
        )
    )


def _artifact_executable_target(
    destination: Path, artifact: HostManagedArtifact
) -> Path:
    path_entry = PurePosixPath(artifact.path_entries[0])
    return destination.joinpath(*path_entry.parts) / artifact.executable_name


def _existing_managed_paths(sbom: HostInstallSbom, tool_root: Path) -> tuple[Path, ...]:
    entries: list[Path] = []
    for artifact in sbom.artifacts:
        destination = _artifact_destination(tool_root, artifact)
        if not _artifact_manifest_matches(destination, artifact):
            continue
        entries.extend(
            destination.joinpath(*PurePosixPath(item).parts)
            for item in artifact.path_entries
        )
    return tuple(dict.fromkeys(entries))


def _managed_tool_root(
    target: HostInstallTarget, environment: Mapping[str, str]
) -> Path:
    family = (
        "windows"
        if target.operating_system == "windows"
        else "macos"
        if target.operating_system == "macos"
        else "freebsd"
        if target.operating_system == "freebsd"
        else "linux"
    )
    return Path(
        resolve_host_paths(
            platform_family=family, environment=environment
        ).managed_tool_root
    )


def _run_install_command(
    arguments: tuple[str, ...],
    *,
    manager: str,
    environment: Mapping[str, str],
    runner: CommandRunner,
) -> None:
    completed = runner(arguments, check=False, timeout=1800, env=dict(environment))
    if completed.returncode != 0:
        raise HostInstallError(
            "host-install.package-manager-failed",
            f"native package manager {manager!r} failed with status "
            f"{completed.returncode}",
        )


def _requirements_message(report: HostInstallReport) -> str:
    lines = [
        f"Host requirements for {report.sbom.target.display()} from composed Flavors "
        f"{', '.join(report.sbom.base.sources)} ({report.sbom_path}):"
    ]
    for observation in report.missing:
        requirement = observation.requirement
        realization = (
            f" via {observation.manager_package}"
            if observation.manager_package
            else f" via {requirement.installer_kind or observation.source_kind}"
        )
        lines.append(
            f"  - {requirement.capability} {requirement.version_constraint}"
            f"{realization}: {requirement.reason}"
        )
    return "\n".join(lines)


def _expand_single(
    arguments: Sequence[str], *, token: str, replacement: str
) -> tuple[str, ...]:
    result: list[str] = []
    count = 0
    for argument in arguments:
        if argument == token:
            result.append(replacement)
            count += 1
        else:
            result.append(argument)
    if count != 1:
        raise HostInstallError(
            "host-install.template-invalid",
            f"command template must contain exactly one {token} token",
        )
    return tuple(result)


def _expand_many(
    arguments: Sequence[str], *, token: str, replacements: Sequence[str]
) -> tuple[str, ...]:
    result: list[str] = []
    count = 0
    for argument in arguments:
        if argument == token:
            result.extend(replacements)
            count += 1
        else:
            result.append(argument)
    if count != 1:
        raise HostInstallError(
            "host-install.template-invalid",
            f"command template must contain exactly one {token} token",
        )
    return tuple(result)


def _locate_candidate(
    candidates: Sequence[str],
    *,
    environment: Mapping[str, str],
    locator: CommandLocator,
) -> Path | None:
    for raw_candidate in candidates:
        candidate = _expand_environment_candidate(raw_candidate, environment)
        located = locator(candidate, environment.get("PATH"))
        if located is not None:
            # Multicall launchers (notably rustup) dispatch on the invocation
            # name. Resolving a cargo/rustc alias here runs a different command.
            return Path(located).absolute()
        path = Path(candidate)
        if path.is_absolute() and path.is_file():
            return path
    return None


def _expand_environment_candidate(
    candidate: str, environment: Mapping[str, str]
) -> str:
    casefolded = {key.casefold(): value for key, value in environment.items()}

    def replace(match: re.Match[str]) -> str:
        return casefolded.get(match.group(1).casefold(), match.group(0))

    return _ENVIRONMENT_REFERENCE.sub(replace, candidate)


def _prepend_paths(
    environment: Mapping[str, str], entries: Sequence[Path]
) -> dict[str, str]:
    updated = dict(environment)
    try:
        values = tuple(dict.fromkeys(str(item) for item in entries if item.is_dir()))
    except OSError as exc:
        raise HostInstallError(
            "host-install.path-unreadable",
            "could not inspect a declared native tool search directory; "
            "run installation from an account with access to the host tool paths: "
            f"{exc}",
        ) from exc
    if values:
        updated["PATH"] = os.pathsep.join((*values, updated.get("PATH", "")))
    return updated


def _prepend_native_paths(
    environment: Mapping[str, str],
    requirements: Sequence[HostPackageRequirement],
) -> dict[str, str]:
    """Expose paths installed by native packages to the current process snapshot."""

    entries = tuple(
        Path(_expand_environment_candidate(item, environment))
        for requirement in requirements
        for item in requirement.path_entries
    )
    return _prepend_paths(environment, entries)


def _file_digest(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _locate_command(command: str, path: str | None) -> str | None:
    return shutil.which(command, path=path)


def _is_root_user() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return bool(geteuid is not None and geteuid() == 0)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise HostInstallError(
                "host-install.sbom-duplicate-key",
                f"host-install SBOM repeats JSON key {key!r}",
            )
        result[key] = value
    return result


__all__ = [
    "CODING_CLI_ENVIRONMENT",
    "HostAlternativeProviderProvenance",
    "HostCapabilityObservation",
    "HostInstallError",
    "HostInstallReport",
    "HostPackageObservation",
    "apply_host_install_path",
    "detect_current_install_target",
    "ensure_host_install_dependencies",
    "load_host_install_sbom",
    "observe_host_install_dependencies",
]
