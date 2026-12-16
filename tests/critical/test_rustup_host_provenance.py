"""Declared rustup alternative-provider authority and fail-closed provenance tests."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

from literate_ai.adapters import host_install
from literate_ai.adapters.host_install import HostAlternativeProviderProvenance
from literate_ai.adapters.operator_status import inspect_host_preflight
from literate_ai.bootstrap.host_install_requirements import (
    HostInstallRequirementError,
    HostInstallTarget,
    compose_toolchain_sboms,
    parse_host_install_sbom,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CANONICAL_TARGETS = (
    HostInstallTarget("freebsd", "x86_64"),
    HostInstallTarget("linux-debian", "arm64"),
    HostInstallTarget("linux-debian", "x86_64"),
    HostInstallTarget("macos", "arm64"),
    HostInstallTarget("macos", "x86_64"),
    HostInstallTarget("windows", "arm64"),
    HostInstallTarget("windows", "x86_64"),
)


# Homebrew writes `#!/bin/bash` wrappers. Hosts without /bin/bash (for example
# FreeBSD) cannot execute that interpreter, so the synthetic wrapper uses
# `#!/bin/sh` there. Litai accepts both, and the wrapper body is plain POSIX.
_ENV_WRAPPER_SHEBANG = "#!/bin/bash" if os.path.exists("/bin/bash") else "#!/bin/sh"


def _write_executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o755)
    return path


def _write_pe_image(path: Path, machine: int) -> Path:
    content = bytearray(88)
    content[:2] = b"MZ"
    content[60:64] = (64).to_bytes(4, "little")
    content[64:68] = b"PE\0\0"
    content[68:70] = machine.to_bytes(2, "little")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if os.name != "nt":
        path.chmod(0o755)
    return path


def _venv_python(env_root: Path) -> Path:
    return (
        env_root / "Scripts" / "python.exe"
        if os.name == "nt"
        else env_root / "bin" / "python"
    )


def _build_rustup_fixture(
    root: Path,
    *,
    rustc_version: str = "rustc 1.97.1 (fixture)",
    cargo_version: str = "cargo 1.97.1 (fixture)",
    rustup_version: str = "rustup 1.29.3 (fixture)",
    proxy_mode: str = "symlink",
    windows_names: bool = False,
    rustc_override_version: str | None = None,
    which_override: str | None = None,
    extra_toolchains: dict[str, tuple[str, str]] | None = None,
) -> dict[str, Path]:
    """Create a self-contained rustup manager, proxies, and toolchain binaries."""
    cargo_bin = root / "cargo-bin"
    cargo_bin.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if windows_names else ""

    toolchains: dict[str, dict[str, Path]] = {}
    all_specs = {"default": (rustc_version, cargo_version)}
    if extra_toolchains:
        all_specs.update(extra_toolchains)

    for toolchain_name, (r_ver, c_ver) in all_specs.items():
        tc_bin = root / "rustup-home" / "toolchains" / toolchain_name / "bin"
        rustc_bin = _write_executable(
            tc_bin / f"rustc{suffix}",
            f"import sys\nprint({r_ver!r})\n",
        )
        cargo_bin_tool = _write_executable(
            tc_bin / f"cargo{suffix}",
            f"import sys\nprint({c_ver!r})\n",
        )
        toolchains[toolchain_name] = {
            "bin": tc_bin,
            "rustc": rustc_bin,
            "cargo": cargo_bin_tool,
        }

    toolchain_map = {
        name: {tool: str(path) for tool, path in items.items() if tool != "bin"}
        for name, items in toolchains.items()
    }
    manager_body = (
        "import json, os, subprocess, sys\n"
        f"TOOLCHAINS = {json.dumps(toolchain_map)}\n"
        f"RUSTUP_VERSION = {rustup_version!r}\n"
        f"WHICH_OVERRIDE = {which_override!r}\n"
        f"RUSTC_OVERRIDE_VERSION = {rustc_override_version!r}\n"
        "def active_toolchain():\n"
        "    override = os.environ.get('RUSTUP_TOOLCHAIN', '').strip()\n"
        "    if override:\n"
        "        return override\n"
        "    marker = os.path.join(os.getcwd(), 'rust-toolchain.toml')\n"
        "    if os.path.isfile(marker):\n"
        "        for line in open(marker, encoding='utf-8'):\n"
        "            if 'channel' in line and '=' in line:\n"
        "                return line.split('=', 1)[1].strip().strip('\"\\' ')\n"
        "    return 'default'\n"
        "invoked = os.path.basename(sys.argv[0]).lower()\n"
        "if invoked.endswith('.exe'):\n"
        "    invoked = invoked[:-4]\n"
        "if invoked in ('rustc', 'cargo'):\n"
        "    tc = active_toolchain()\n"
        "    if tc not in TOOLCHAINS:\n"
        "        sys.stderr.write(f'error: toolchain {tc!r} is not installed\\n')\n"
        "        sys.exit(1)\n"
        "    if invoked == 'rustc' and RUSTC_OVERRIDE_VERSION is not None:\n"
        "        print(RUSTC_OVERRIDE_VERSION)\n"
        "        sys.exit(0)\n"
        "    target = TOOLCHAINS[tc][invoked]\n"
        "    raise SystemExit(subprocess.run([target, *sys.argv[1:]]).returncode)\n"
        "if invoked == 'rustup':\n"
        "    if sys.argv[1:] == ['--version']:\n"
        "        print(RUSTUP_VERSION)\n"
        "        sys.stderr.write(\n"
        "            'info: This is the version for the rustup toolchain manager.\\n'\n"
        "        )\n"
        "        sys.exit(0)\n"
        "    if len(sys.argv) == 3 and sys.argv[1] == 'which':\n"
        "        if WHICH_OVERRIDE is not None:\n"
        "            sys.stdout.write(WHICH_OVERRIDE)\n"
        "            sys.exit(0)\n"
        "        tc = active_toolchain()\n"
        "        tool = sys.argv[2]\n"
        "        if tc not in TOOLCHAINS or tool not in TOOLCHAINS[tc]:\n"
        "            sys.stderr.write(f'error: toolchain {tc!r} has no {tool}\\n')\n"
        "            sys.exit(1)\n"
        "        print(TOOLCHAINS[tc][tool])\n"
        "        sys.exit(0)\n"
        "sys.exit(2)\n"
    )
    rustup_path = _write_executable(cargo_bin / f"rustup{suffix}", manager_body)
    rustc_proxy = cargo_bin / f"rustc{suffix}"
    cargo_proxy = cargo_bin / f"cargo{suffix}"
    if proxy_mode == "symlink":
        rustc_proxy.symlink_to(rustup_path.name)
        cargo_proxy.symlink_to(rustup_path.name)
    elif proxy_mode == "hardlink":
        os.link(rustup_path, rustc_proxy)
        os.link(rustup_path, cargo_proxy)
    elif proxy_mode != "none":
        raise ValueError(proxy_mode)

    return {
        "cargo_bin": cargo_bin,
        "rustup": rustup_path,
        "rustc_proxy": rustc_proxy,
        "cargo_proxy": cargo_proxy,
        "default_bin": toolchains["default"]["bin"],
        "default_rustc": toolchains["default"]["rustc"],
        "default_cargo": toolchains["default"]["cargo"],
    }


class RustupAlternativeProviderSbomTests(unittest.TestCase):
    def setUp(self):
        self.path, self.sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("linux-debian", "x86_64"),
            flavor_names=("lang-rust", "build-cargo"),
        )
        self.catalog = compose_toolchain_sboms(
            (
                self.sbom.base,
                *host_install._load_flavor_toolchains(_REPO_ROOT / "flavors").values(),
            )
        )

    def _raw_document(self) -> dict[str, object]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _find_component(
        self, document: dict[str, object], bom_ref: str
    ) -> dict[str, object]:
        return next(c for c in document["components"] if c["bom-ref"] == bom_ref)

    def test_all_canonical_realizations_opt_in_to_rustup_and_match_template(self):
        for target in _CANONICAL_TARGETS:
            with self.subTest(target=target.display()):
                path, sbom = host_install.load_host_install_sbom(
                    _REPO_ROOT / "flavors",
                    target,
                    flavor_names=("lang-rust", "build-cargo"),
                )
                template_path = (
                    _REPO_ROOT
                    / "src"
                    / "literate_ai"
                    / "project_template"
                    / path.relative_to(_REPO_ROOT)
                )
                self.assertEqual(path.read_bytes(), template_path.read_bytes())
                by_capability = {item.capability: item for item in sbom.packages}
                self.assertEqual(by_capability["rustc"].alternative_provider, "rustup")
                self.assertEqual(by_capability["cargo"].alternative_provider, "rustup")
                self.assertTrue(by_capability["rustc"].manager_package)
                self.assertIsNone(by_capability["git"].alternative_provider)

    def test_absence_of_alternative_provider_preserves_native_only_contract(self):
        document = self._raw_document()
        rust_component = self._find_component(document, "pkg:generic/apt-cargo")
        rust_component["properties"] = [
            item
            for item in rust_component["properties"]
            if item["name"] != "literate-ai:host-install:alternative-provider"
        ]
        parsed = parse_host_install_sbom(
            document, base=self.sbom.base, catalog=self.catalog
        )
        for cap in ("rustc", "cargo"):
            req = next(item for item in parsed.packages if item.capability == cap)
            self.assertIsNone(req.alternative_provider)

    def test_unknown_alternative_provider_values_are_rejected(self):
        for bad_value in ("homebrew", "Rustup", "cargo-binstall", "nix", "rustup "):
            with self.subTest(value=bad_value):
                document = self._raw_document()
                rust_component = self._find_component(document, "pkg:generic/apt-cargo")
                for prop in rust_component["properties"]:
                    if prop["name"] == "literate-ai:host-install:alternative-provider":
                        prop["value"] = bad_value
                with self.assertRaises(HostInstallRequirementError) as raised:
                    parse_host_install_sbom(
                        document, base=self.sbom.base, catalog=self.catalog
                    )
                self.assertEqual(
                    raised.exception.code, "host-install.alternative-provider-invalid"
                )

    def test_managed_archive_cannot_declare_alternative_provider(self):
        document = self._raw_document()
        artifact = next(
            c
            for c in document["components"]
            if any(
                p["name"] == "literate-ai:host-install:realization-kind"
                and p["value"] == "managed-archive"
                for p in c["properties"]
            )
        )
        artifact["properties"].append(
            {
                "name": "literate-ai:host-install:alternative-provider",
                "value": "rustup",
            }
        )
        with self.assertRaises(HostInstallRequirementError) as raised:
            parse_host_install_sbom(document, base=self.sbom.base, catalog=self.catalog)
        self.assertEqual(
            raised.exception.code, "host-install.alternative-provider-invalid"
        )

    def test_non_rust_or_mixed_capabilities_reject_rustup_provider(self):
        document = self._raw_document()
        git_component = next(
            c
            for c in document["components"]
            if any(
                p["name"] == "literate-ai:host-install:base-capabilities"
                and '"git"' in p["value"]
                for p in c["properties"]
            )
        )
        git_component["properties"].append(
            {
                "name": "literate-ai:host-install:alternative-provider",
                "value": "rustup",
            }
        )
        with self.assertRaises(HostInstallRequirementError) as raised:
            parse_host_install_sbom(document, base=self.sbom.base, catalog=self.catalog)
        self.assertEqual(
            raised.exception.code, "host-install.alternative-provider-unsupported"
        )

    def test_non_command_probed_rustc_rejects_rustup_provider(self):
        document = self._raw_document()
        non_command_caps = tuple(
            copy.deepcopy(item)
            if item.capability != "rustc"
            else type(item)(
                item.bom_ref,
                item.capability,
                item.name,
                item.version_constraint,
                "file-group",
                item.probe_candidates,
                (),
                item.reason,
                item.group,
                item.installer_kind,
                item.installer_package,
            )
            for item in self.catalog.capabilities
        )
        modified_catalog = type(self.catalog)(
            self.catalog.sources,
            self.catalog.default_coding_agent,
            non_command_caps,
            self.catalog.warnings,
        )
        with self.assertRaises(HostInstallRequirementError) as raised:
            parse_host_install_sbom(
                document, base=self.sbom.base, catalog=modified_catalog
            )
        self.assertEqual(
            raised.exception.code, "host-install.alternative-provider-unsupported"
        )


@unittest.skipIf(os.name == "nt", "POSIX executable/symlink/hardlink fixture suite")
class RustupHostProvenanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path, self.sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("linux-debian", "x86_64"),
            flavor_names=("lang-rust", "build-cargo"),
        )

    def _requirement(self, capability: str, sbom=None):
        target_sbom = sbom or self.sbom
        return next(
            item for item in target_sbom.packages if item.capability == capability
        )

    def _observe(
        self,
        capability: str,
        *,
        environment: dict[str, str],
        package_present: bool = False,
        sbom=None,
        runner=None,
        locator=None,
    ):
        target_sbom = sbom or self.sbom
        requirement = self._requirement(capability, sbom=target_sbom)

        def default_runner(argv, **kwargs):
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(
                    argv,
                    0 if package_present else 1,
                    requirement.manager_package if package_present else "",
                    "",
                )
            return subprocess.run(argv, **kwargs)

        return host_install._observe_native_package(
            requirement,
            sbom=target_sbom,
            query_path="/fixture/dpkg-query",
            environment=environment,
            runner=runner or default_runner,
            locator=locator or (lambda cmd, path: shutil.which(cmd, path=path)),
        )

    def test_symlink_multicall_proxy_proves_rustup_distinctly(self):
        fixture = _build_rustup_fixture(self.root / "symlink", proxy_mode="symlink")
        env = {**os.environ, "PATH": str(fixture["cargo_bin"])}
        for capability, expected_selected in (
            ("rustc", fixture["default_rustc"]),
            ("cargo", fixture["default_cargo"]),
        ):
            with self.subTest(capability=capability):
                obs = self._observe(capability, environment=env, package_present=False)
                self.assertTrue(obs.ready)
                self.assertTrue(obs.probe_satisfied)
                self.assertFalse(obs.manager_installed)
                self.assertIsNone(obs.manager_package)
                self.assertEqual(obs.source_kind, "alternative-provider")
                self.assertEqual(obs.provider, "rustup")
                self.assertEqual(obs.executable, fixture[f"{capability}_proxy"])
                self.assertIsInstance(
                    obs.alternative_provider, HostAlternativeProviderProvenance
                )
                assert obs.alternative_provider is not None
                self.assertEqual(obs.alternative_provider.provider, "rustup")
                self.assertEqual(
                    obs.alternative_provider.invocation_kind, "multicall-proxy"
                )
                self.assertEqual(
                    obs.alternative_provider.manager_executable, fixture["rustup"]
                )
                self.assertEqual(
                    obs.alternative_provider.selected_executable, expected_selected
                )
                wire = obs.to_dict()
                self.assertEqual(wire["source_kind"], "alternative-provider")
                self.assertEqual(wire["provider"], "rustup")
                self.assertIsNone(wire["package"])
                self.assertFalse(wire["manager_installed"])
                self.assertEqual(
                    wire["alternative_provider"]["selected_executable"],
                    str(expected_selected),
                )

    def test_hardlink_multicall_proxy_posix_and_simulated_windows_exe(self):
        for target_os, windows_names in (("linux-debian", False), ("windows", True)):
            with self.subTest(target_os=target_os):
                fixture = _build_rustup_fixture(
                    self.root / f"hardlink-{target_os}",
                    proxy_mode="hardlink",
                    windows_names=windows_names,
                )
                _, sbom = host_install.load_host_install_sbom(
                    _REPO_ROOT / "flavors",
                    HostInstallTarget(target_os, "x86_64"),
                    flavor_names=("lang-rust", "build-cargo"),
                )
                env = {**os.environ, "PATH": str(fixture["cargo_bin"])}
                for capability in ("rustc", "cargo"):
                    obs = self._observe(
                        capability,
                        environment=env,
                        package_present=False,
                        sbom=sbom,
                    )
                    self.assertTrue(obs.ready, obs.to_dict())
                    self.assertEqual(obs.source_kind, "alternative-provider")
                    self.assertEqual(obs.provider, "rustup")
                    self.assertFalse(obs.manager_installed)
                    assert obs.alternative_provider is not None
                    self.assertEqual(
                        obs.alternative_provider.invocation_kind, "multicall-proxy"
                    )

    def test_direct_selected_toolchain_executable_proves_rustup(self):
        fixture = _build_rustup_fixture(self.root / "direct", proxy_mode="symlink")
        env = {
            **os.environ,
            "PATH": os.pathsep.join(
                (str(fixture["default_bin"]), str(fixture["cargo_bin"]))
            ),
        }
        for capability, expected_selected in (
            ("rustc", fixture["default_rustc"]),
            ("cargo", fixture["default_cargo"]),
        ):
            with self.subTest(capability=capability):
                obs = self._observe(capability, environment=env, package_present=False)
                self.assertTrue(obs.ready)
                self.assertEqual(obs.source_kind, "alternative-provider")
                self.assertEqual(obs.provider, "rustup")
                self.assertFalse(obs.manager_installed)
                self.assertEqual(obs.executable, expected_selected)
                assert obs.alternative_provider is not None
                self.assertEqual(
                    obs.alternative_provider.invocation_kind, "direct-toolchain"
                )
                self.assertEqual(
                    obs.alternative_provider.selected_executable, expected_selected
                )

    def test_homebrew_paired_env_wrappers_prove_rustup_on_macos(self):
        fixture = _build_rustup_fixture(
            self.root / "homebrew-rustup-inner", proxy_mode="symlink"
        )
        prefix = self.root / "homebrew-prefix"
        cellar = prefix / "Cellar" / "rustup" / "1.29.3"
        libexec_bin = cellar / "libexec" / "bin"
        cellar_bin = cellar / "bin"
        opt_dir = prefix / "opt"
        prefix_bin = prefix / "bin"
        etc_dir = prefix / "etc" / "rustup"
        for directory in (libexec_bin, cellar_bin, opt_dir, prefix_bin, etc_dir):
            directory.mkdir(parents=True, exist_ok=True)
        settings = etc_dir / "settings.toml"
        settings.write_text('default_toolchain = "stable"\n', encoding="utf-8")

        real_rustup = libexec_bin / "rustup"
        real_rustup.write_bytes(fixture["rustup"].read_bytes())
        real_rustup.chmod(0o755)
        for tool in ("rustc", "cargo"):
            os.symlink("rustup", libexec_bin / tool)

        for name in ("rustup", "rustc", "cargo"):
            wrapper = cellar_bin / name
            wrapper.write_text(
                f"{_ENV_WRAPPER_SHEBANG}\n"
                f'RUSTUP_OVERRIDE_UNIX_FALLBACK_SETTINGS="{settings}" '
                f'exec "{libexec_bin / name}"  "$@"\n',
                encoding="utf-8",
            )
            wrapper.chmod(0o555)

        os.symlink(os.path.relpath(cellar, opt_dir), opt_dir / "rustup")
        os.symlink(
            os.path.relpath(cellar_bin / "rustup", prefix_bin), prefix_bin / "rustup"
        )

        _, macos_sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("macos", "arm64"),
            flavor_names=("lang-rust", "build-cargo"),
        )
        opt_bin = opt_dir / "rustup" / "bin"
        for label, path_value in (
            ("opt-rustup-bin", str(opt_bin)),
            ("prefix-bin-ahead", os.pathsep.join((str(prefix_bin), str(opt_bin)))),
        ):
            env = {**os.environ, "PATH": path_value}
            for capability, expected_selected in (
                ("rustc", fixture["default_rustc"]),
                ("cargo", fixture["default_cargo"]),
            ):
                with self.subTest(layout=label, capability=capability):
                    obs = self._observe(
                        capability,
                        environment=env,
                        package_present=False,
                        sbom=macos_sbom,
                    )
                    self.assertTrue(obs.ready, obs.to_dict())
                    self.assertEqual(obs.source_kind, "alternative-provider")
                    self.assertEqual(obs.provider, "rustup")
                    self.assertIsNone(obs.manager_package)
                    self.assertFalse(obs.manager_installed)
                    assert obs.alternative_provider is not None
                    self.assertEqual(
                        obs.alternative_provider.invocation_kind, "multicall-proxy"
                    )
                    self.assertEqual(
                        obs.alternative_provider.selected_executable,
                        expected_selected,
                    )

        direct_env = {
            **os.environ,
            "PATH": os.pathsep.join((str(fixture["default_bin"]), str(opt_bin))),
        }
        direct_obs = self._observe(
            "rustc", environment=direct_env, package_present=False, sbom=macos_sbom
        )
        self.assertTrue(direct_obs.ready, direct_obs.to_dict())
        assert direct_obs.alternative_provider is not None
        self.assertEqual(
            direct_obs.alternative_provider.invocation_kind, "direct-toolchain"
        )

    def test_paired_env_wrapper_refuses_tampering_mismatches_and_disallowed_env(self):
        fixture = _build_rustup_fixture(
            self.root / "bad-wrapper-inner", proxy_mode="symlink"
        )
        libexec_bin = self.root / "bad-wrapper-libexec" / "bin"
        libexec_bin.mkdir(parents=True)
        real_rustup = libexec_bin / "rustup"
        real_rustup.write_bytes(fixture["rustup"].read_bytes())
        real_rustup.chmod(0o755)
        os.symlink("rustup", libexec_bin / "rustc")
        unrelated_rustc = libexec_bin / "other-dir" / "rustc"
        unrelated_rustc.parent.mkdir()
        unrelated_rustc.write_bytes(fixture["default_rustc"].read_bytes())
        unrelated_rustc.chmod(0o755)

        _, macos_sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("macos", "arm64"),
            flavor_names=("lang-rust", "build-cargo"),
        )
        _, windows_sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("windows", "x86_64"),
            flavor_names=("lang-rust", "build-cargo"),
        )

        settings_a = self.root / "settings-a.toml"
        settings_b = self.root / "settings-b.toml"
        settings_a.write_text('default_toolchain = "stable"\n', encoding="utf-8")
        settings_b.write_text('default_toolchain = "stable"\n', encoding="utf-8")

        def _wrap(env_assign: str, target: Path, extra: str = "") -> str:
            return (
                f'{_ENV_WRAPPER_SHEBANG}\n{env_assign} exec "{target}" {extra} "$@"\n'
            )

        fallback_a = f'RUSTUP_OVERRIDE_UNIX_FALLBACK_SETTINGS="{settings_a}"'
        fallback_b = f'RUSTUP_OVERRIDE_UNIX_FALLBACK_SETTINGS="{settings_b}"'
        cases = (
            (
                "mismatched-env-value",
                _wrap(fallback_a, libexec_bin / "rustup"),
                _wrap(fallback_b, libexec_bin / "rustc"),
                macos_sbom,
            ),
            (
                "disallowed-env-var",
                _wrap(
                    'DYLD_INSERT_LIBRARIES="/tmp/evil.dylib"', libexec_bin / "rustup"
                ),
                _wrap('DYLD_INSERT_LIBRARIES="/tmp/evil.dylib"', libexec_bin / "rustc"),
                macos_sbom,
            ),
            (
                "extra-exec-argument",
                _wrap(fallback_a, libexec_bin / "rustup"),
                _wrap(fallback_a, libexec_bin / "rustc", "--verbose"),
                macos_sbom,
            ),
            (
                "different-underlying-binary",
                _wrap(fallback_a, libexec_bin / "rustup"),
                _wrap(fallback_a, unrelated_rustc),
                macos_sbom,
            ),
            (
                "windows-rejects-bash-wrapper",
                _wrap(fallback_a, libexec_bin / "rustup"),
                _wrap(fallback_a, libexec_bin / "rustc"),
                windows_sbom,
            ),
        )
        for label, rustup_script, rustc_script, sbom in cases:
            with self.subTest(case=label):
                bin_dir = self.root / f"case-{label}"
                bin_dir.mkdir()
                _write_executable(bin_dir / "rustup", rustup_script)
                _write_executable(bin_dir / "rustc", rustc_script)
                env = {**os.environ, "PATH": str(bin_dir)}
                obs = self._observe(
                    "rustc", environment=env, package_present=False, sbom=sbom
                )
                self.assertFalse(obs.ready, obs.to_dict())
                self.assertIsNone(obs.alternative_provider)
                self.assertIsNone(obs.provider)

        # Wrapper in a separate directory from the manager wrapper must refuse.
        dir_mgr = self.root / "split-mgr"
        dir_tool = self.root / "split-tool"
        dir_mgr.mkdir()
        dir_tool.mkdir()
        _write_executable(dir_mgr / "rustup", _wrap(fallback_a, libexec_bin / "rustup"))
        _write_executable(dir_tool / "rustc", _wrap(fallback_a, libexec_bin / "rustc"))
        split_env = {
            **os.environ,
            "PATH": os.pathsep.join((str(dir_tool), str(dir_mgr))),
        }
        split_obs = self._observe(
            "rustc", environment=split_env, package_present=False, sbom=macos_sbom
        )
        self.assertFalse(split_obs.ready, split_obs.to_dict())
        self.assertIsNone(split_obs.alternative_provider)

    def test_native_package_is_preferred_and_does_not_invoke_rustup(self):
        fixture = _build_rustup_fixture(self.root / "native-pref", proxy_mode="symlink")
        env = {**os.environ, "PATH": str(fixture["cargo_bin"])}
        invoked: list[tuple[str, ...]] = []

        def tracking_runner(argv, **kwargs):
            invoked.append(tuple(argv))
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 0, "cargo", "")
            return subprocess.run(argv, **kwargs)

        obs = self._observe(
            "rustc", environment=env, package_present=True, runner=tracking_runner
        )
        self.assertTrue(obs.ready)
        self.assertTrue(obs.manager_installed)
        self.assertEqual(obs.source_kind, "native-package")
        self.assertEqual(obs.provider, "apt")
        self.assertEqual(obs.manager_package, "cargo")
        self.assertIsNone(obs.alternative_provider)
        self.assertFalse(any(Path(cmd[0]).name == "rustup" for cmd in invoked))

    def test_toolchain_environment_and_cwd_overrides_are_preserved(self):
        fixture = _build_rustup_fixture(
            self.root / "overrides",
            rustc_version="rustc 1.83.0 (default)",
            cargo_version="cargo 1.83.0 (default)",
            extra_toolchains={
                "nightly-2026": (
                    "rustc 1.98.0-nightly (override)",
                    "cargo 1.98.0-nightly (override)",
                )
            },
        )
        base_env = {**os.environ, "PATH": str(fixture["cargo_bin"])}

        # Environment override via RUSTUP_TOOLCHAIN
        env_override = {**base_env, "RUSTUP_TOOLCHAIN": "nightly-2026"}
        obs = self._observe("rustc", environment=env_override)
        self.assertTrue(obs.ready)
        self.assertIn("1.98.0-nightly", obs.observed_version or "")
        assert obs.alternative_provider is not None
        self.assertIn("nightly-2026", str(obs.alternative_provider.selected_executable))

        # CWD rust-toolchain.toml override
        workspace = self.root / "cwd-override"
        workspace.mkdir()
        (workspace / "rust-toolchain.toml").write_text(
            '[toolchain]\nchannel = "nightly-2026"\n', encoding="utf-8"
        )
        previous_cwd = os.getcwd()
        try:
            os.chdir(workspace)
            obs_cwd = self._observe("rustc", environment=base_env)
        finally:
            os.chdir(previous_cwd)
        self.assertTrue(obs_cwd.ready)
        self.assertIn("1.98.0-nightly", obs_cwd.observed_version or "")
        assert obs_cwd.alternative_provider is not None
        self.assertIn(
            "nightly-2026", str(obs_cwd.alternative_provider.selected_executable)
        )

    def test_undeclared_alternative_provider_refuses_even_with_valid_rustup(self):
        fixture = _build_rustup_fixture(self.root / "undeclared", proxy_mode="symlink")
        document = json.loads(self.path.read_text(encoding="utf-8"))
        for component in document["components"]:
            component["properties"] = [
                p
                for p in component["properties"]
                if p["name"] != "literate-ai:host-install:alternative-provider"
            ]
        catalog = compose_toolchain_sboms(
            (
                self.sbom.base,
                *host_install._load_flavor_toolchains(_REPO_ROOT / "flavors").values(),
            )
        )
        no_alt_sbom = parse_host_install_sbom(
            document, base=self.sbom.base, catalog=catalog
        )
        invoked: list[tuple[str, ...]] = []

        def tracking_runner(argv, **kwargs):
            invoked.append(tuple(argv))
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 1, "", "")
            return subprocess.run(argv, **kwargs)

        env = {**os.environ, "PATH": str(fixture["cargo_bin"])}
        obs = self._observe(
            "rustc",
            environment=env,
            package_present=False,
            sbom=no_alt_sbom,
            runner=tracking_runner,
        )
        self.assertTrue(obs.probe_satisfied)
        self.assertFalse(obs.manager_installed)
        self.assertFalse(obs.ready)
        self.assertEqual(obs.source_kind, "native-package")
        self.assertIsNone(obs.provider)
        self.assertIsNone(obs.alternative_provider)
        self.assertFalse(any(Path(cmd[0]).name == "rustup" for cmd in invoked))

    def test_unrelated_rustup_and_arbitrary_wrapper_refuse(self):
        fixture_a = _build_rustup_fixture(self.root / "unrelated-a")
        fixture_b = _build_rustup_fixture(self.root / "unrelated-b")

        # 1. Proxy points to rustup A, while PATH resolves rustup to rustup B.
        mixed_bin = self.root / "mixed-bin"
        mixed_bin.mkdir()
        (mixed_bin / "rustc").symlink_to(fixture_a["rustup"])
        (mixed_bin / "rustup").symlink_to(fixture_b["rustup"])
        obs_mixed = self._observe(
            "rustc", environment={**os.environ, "PATH": str(mixed_bin)}
        )
        self.assertTrue(obs_mixed.probe_satisfied)
        self.assertFalse(obs_mixed.ready)
        self.assertIsNone(obs_mixed.alternative_provider)

        # 2. Arbitrary standalone wrapper script alongside valid rustup on PATH.
        wrapper_bin = self.root / "wrapper-bin"
        _write_executable(wrapper_bin / "rustc", "print('rustc 1.97.1 (wrapper)')\n")
        obs_wrapper = self._observe(
            "rustc",
            environment={
                **os.environ,
                "PATH": os.pathsep.join(
                    (str(wrapper_bin), str(fixture_a["cargo_bin"]))
                ),
            },
        )
        self.assertTrue(obs_wrapper.probe_satisfied)
        self.assertFalse(obs_wrapper.ready)
        self.assertIsNone(obs_wrapper.alternative_provider)

        # 3. Wrong proxy alias name refuses even when sharing manager identity.
        wrong_alias_bin = self.root / "wrong-alias-bin"
        wrong_alias_bin.mkdir()
        (wrong_alias_bin / "rustup").symlink_to(fixture_a["rustup"])
        wrong_proxy = wrong_alias_bin / "not-rustc"
        wrong_proxy.symlink_to(fixture_a["rustup"])
        req = self._requirement("rustc")
        bad_candidate_req = type(req)(
            req.bom_ref,
            req.capability,
            req.name,
            req.manager_package,
            req.version_constraint,
            req.probe_kind,
            ("not-rustc",),
            req.probe_arguments,
            req.reason,
            req.install_arguments,
            req.path_entries,
            req.alternative_provider,
        )
        obs_wrong_alias = host_install._observe_native_package(
            bad_candidate_req,
            sbom=self.sbom,
            query_path=None,
            environment={**os.environ, "PATH": str(wrong_alias_bin)},
            runner=lambda argv, **kw: (
                subprocess.CompletedProcess(argv, 0, "rustc 1.97.1 (fixture)\n", "")
                if Path(argv[0]) == wrong_proxy
                else subprocess.run(argv, **kw)
            ),
            locator=lambda cmd, path: shutil.which(cmd, path=path),
        )
        self.assertTrue(obs_wrong_alias.probe_satisfied)
        self.assertFalse(obs_wrong_alias.ready)
        self.assertIsNone(obs_wrong_alias.alternative_provider)

    def test_mismatched_direct_toolchain_selection_refuses(self):
        fixture = _build_rustup_fixture(
            self.root / "mismatch-direct",
            rustc_version="rustc 1.97.1 (default)",
            extra_toolchains={
                "other": ("rustc 1.90.0 (other)", "cargo 1.90.0 (other)")
            },
        )
        other_bin = (
            self.root
            / "mismatch-direct"
            / "rustup-home"
            / "toolchains"
            / "other"
            / "bin"
        )
        env = {
            **os.environ,
            "PATH": os.pathsep.join((str(other_bin), str(fixture["cargo_bin"]))),
        }
        obs = self._observe("rustc", environment=env)
        self.assertTrue(obs.probe_satisfied)
        self.assertFalse(obs.ready)
        self.assertIsNone(obs.alternative_provider)

    def test_forged_manager_and_malformed_which_outputs_refuse(self):
        bad_which_cases = (
            ("empty", ""),
            ("relative-path", "toolchains/default/bin/rustc\n"),
            ("multi-line", "/usr/bin/rustc\n/usr/local/bin/rustc\n"),
            ("whitespace-padded", " /usr/bin/rustc \n"),
            ("nonexistent", str(self.root / "missing" / "rustc") + "\n"),
            ("directory", str(self.root) + "\n"),
            ("nul-byte", str(self.root / "x") + "\x00/rustc\n"),
        )
        for label, which_output in bad_which_cases:
            with self.subTest(case=label):
                fixture = _build_rustup_fixture(
                    self.root / f"bad-which-{label}", which_override=which_output
                )
                obs = self._observe(
                    "rustc",
                    environment={**os.environ, "PATH": str(fixture["cargo_bin"])},
                )
                self.assertTrue(obs.probe_satisfied)
                self.assertFalse(obs.ready)
                self.assertIsNone(obs.alternative_provider)

        # Cyclic rustup which pointing back to rustup itself
        cyclic = _build_rustup_fixture(self.root / "cyclic")
        cyclic_override = _build_rustup_fixture(
            self.root / "cyclic-2", which_override=str(cyclic["rustup"]) + "\n"
        )
        self.assertFalse(
            self._observe(
                "rustc",
                environment={**os.environ, "PATH": str(cyclic_override["cargo_bin"])},
            ).ready
        )

        # Wrong tool name returned by rustup which (cargo instead of rustc)
        wrong_tool_base = _build_rustup_fixture(self.root / "wrong-tool-base")
        wrong_tool = _build_rustup_fixture(
            self.root / "wrong-tool",
            which_override=str(wrong_tool_base["default_cargo"]) + "\n",
        )
        self.assertFalse(
            self._observe(
                "rustc",
                environment={**os.environ, "PATH": str(wrong_tool["cargo_bin"])},
            ).ready
        )

        # Forged rustup --version banner
        forged_version = _build_rustup_fixture(
            self.root / "forged-ver", rustup_version="not-rustup 1.29.3"
        )
        self.assertFalse(
            self._observe(
                "rustc",
                environment={**os.environ, "PATH": str(forged_version["cargo_bin"])},
            ).ready
        )

        # Non-executable selected tool
        non_exec = _build_rustup_fixture(self.root / "non-exec")
        non_exec["default_rustc"].chmod(0o644)
        self.assertFalse(
            self._observe(
                "rustc",
                environment={**os.environ, "PATH": str(non_exec["cargo_bin"])},
            ).ready
        )

    def test_missing_toolchain_and_incompatible_versions_refuse(self):
        # Missing toolchain via RUSTUP_TOOLCHAIN -> rustc fails probe, rustup never runs
        fixture = _build_rustup_fixture(self.root / "missing-tc")
        obs_missing = self._observe(
            "rustc",
            environment={
                **os.environ,
                "PATH": str(fixture["cargo_bin"]),
                "RUSTUP_TOOLCHAIN": "absent-1.0.0",
            },
        )
        self.assertFalse(obs_missing.probe_satisfied)
        self.assertFalse(obs_missing.ready)

        # Incompatible compiler / cargo versions refuse without invoking rustup
        for bad_rustc, bad_cargo in (
            ("rustc 1.74.0", "cargo 1.74.0"),
            ("rustc 2.0.0", "cargo 2.0.0"),
        ):
            with self.subTest(bad_rustc=bad_rustc):
                bad = _build_rustup_fixture(
                    self.root / f"compat-{bad_rustc.split()[1]}",
                    rustc_version=bad_rustc,
                    cargo_version=bad_cargo,
                )
                invoked: list[tuple[str, ...]] = []

                def track(argv, *, invoked=invoked, **kwargs):
                    invoked.append(tuple(argv))
                    if argv[0] == "/fixture/dpkg-query":
                        return subprocess.CompletedProcess(argv, 1, "", "")
                    return subprocess.run(argv, **kwargs)

                obs = self._observe(
                    "rustc",
                    environment={**os.environ, "PATH": str(bad["cargo_bin"])},
                    runner=track,
                )
                self.assertFalse(obs.probe_satisfied)
                self.assertFalse(obs.ready)
                self.assertFalse(any(Path(cmd[0]).name == "rustup" for cmd in invoked))

        # Proxy lies about version while selected toolchain reports incompatible version
        lying_proxy = _build_rustup_fixture(
            self.root / "lying-proxy",
            rustc_version="rustc 1.74.0 (real)",
            rustc_override_version="rustc 1.97.1 (forged)",
        )
        obs_lying = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(lying_proxy["cargo_bin"])},
        )
        self.assertTrue(obs_lying.probe_satisfied)
        self.assertFalse(obs_lying.ready)
        self.assertIsNone(obs_lying.alternative_provider)

    def test_oversized_output_and_timeout_refuse_fail_closed(self):
        # 1. Real subprocess emitting > 16 KiB on rustup which (run_bounded_process)
        oversized = _build_rustup_fixture(
            self.root / "oversized-real",
            which_override="x" * 25000 + "\n",
        )
        obs_real = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(oversized["cargo_bin"])},
            runner=None,
        )
        self.assertFalse(obs_real.ready)
        self.assertIsNone(obs_real.alternative_provider)

        # 2. Direct subprocess.run runner exercises run_bounded_process on rustup
        requirement = self._requirement("rustc")
        obs_bounded = host_install._observe_native_package(
            requirement,
            sbom=self.sbom,
            query_path=None,
            environment={**os.environ, "PATH": str(oversized["cargo_bin"])},
            runner=subprocess.run,
            locator=lambda cmd, path: shutil.which(cmd, path=path),
        )
        self.assertTrue(obs_bounded.probe_satisfied)
        self.assertFalse(obs_bounded.ready)

        # 3. Timeout raised by runner during rustup query
        valid = _build_rustup_fixture(self.root / "timeout-case")

        def timeout_runner(argv, **kwargs):
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 1, "", "")
            if Path(argv[0]).name == "rustup":
                raise subprocess.TimeoutExpired(argv, 30)
            return subprocess.run(argv, **kwargs)

        obs_timeout = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(valid["cargo_bin"])},
            runner=timeout_runner,
        )
        self.assertTrue(obs_timeout.probe_satisfied)
        self.assertFalse(obs_timeout.ready)

    def test_changed_manager_or_selected_tool_mid_observation_refuses(self):
        # 1. Manager modified between rustup --version and rustup which
        fixture_mgr = _build_rustup_fixture(self.root / "mutated-manager")

        def mutate_manager_runner(argv, **kwargs):
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 1, "", "")
            result = subprocess.run(argv, **kwargs)
            if Path(argv[0]).name == "rustup" and argv[1:] == ("--version",):
                with fixture_mgr["rustup"].open("a", encoding="utf-8") as stream:
                    stream.write("# mutated\n")
            return result

        obs_mgr = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(fixture_mgr["cargo_bin"])},
            runner=mutate_manager_runner,
        )
        self.assertTrue(obs_mgr.probe_satisfied)
        self.assertFalse(obs_mgr.ready)
        self.assertIsNone(obs_mgr.alternative_provider)

        # 2. Selected toolchain binary modified during direct verification probe
        fixture_sel = _build_rustup_fixture(self.root / "mutated-selected")

        def mutate_selected_runner(argv, **kwargs):
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 1, "", "")
            result = subprocess.run(argv, **kwargs)
            if Path(argv[0]) == fixture_sel["default_rustc"]:
                with fixture_sel["default_rustc"].open("a", encoding="utf-8") as stream:
                    stream.write("# mutated\n")
            return result

        obs_sel = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(fixture_sel["cargo_bin"])},
            runner=mutate_selected_runner,
        )
        self.assertTrue(obs_sel.probe_satisfied)
        self.assertFalse(obs_sel.ready)
        self.assertIsNone(obs_sel.alternative_provider)

        # 3. Proxy executable mutated during initial rustc --version probe
        fixture_proxy = _build_rustup_fixture(self.root / "mutated-proxy")

        def mutate_proxy_runner(argv, **kwargs):
            if argv[0] == "/fixture/dpkg-query":
                return subprocess.CompletedProcess(argv, 1, "", "")
            result = subprocess.run(argv, **kwargs)
            if Path(argv[0]) == fixture_proxy["rustc_proxy"]:
                with fixture_proxy["rustup"].open("a", encoding="utf-8") as stream:
                    stream.write("# proxy mutated\n")
            return result

        obs_proxy = self._observe(
            "rustc",
            environment={**os.environ, "PATH": str(fixture_proxy["cargo_bin"])},
            runner=mutate_proxy_runner,
        )
        self.assertTrue(obs_proxy.probe_satisfied)
        self.assertFalse(obs_proxy.ready)
        self.assertIsNone(obs_proxy.alternative_provider)

    def test_native_fallback_preserved_and_no_rustup_download_on_missing(self):
        # When rustup and native packages are absent, ensure_host_install_dependencies
        # falls back to installing the native package (never downloading rustup).
        installs: list[tuple[str, ...]] = []
        installed_native = False

        def locator(command, _path):
            if command in {"apt-get", "dpkg-query", "git", "git-lfs", "python3"}:
                return f"/fixture/{command}"
            if installed_native and command in {"rustc", "cargo"}:
                return f"/fixture/{command}"
            if command == "codex":
                return "/fixture/codex"
            return None

        def runner(argv, **kwargs):
            nonlocal installed_native
            if argv[0] == sys.executable:
                return subprocess.CompletedProcess(argv, 0, "", "")
            if argv[0] == "/fixture/dpkg-query":
                package = argv[-1]
                present = package != "cargo" or installed_native
                return subprocess.CompletedProcess(
                    argv, 0 if present else 1, package if present else "", ""
                )
            if argv[0] == "/fixture/apt-get":
                installs.append(tuple(argv))
                if "install" in argv:
                    installed_native = True
                return subprocess.CompletedProcess(argv, 0, "", "")
            versions = {
                "git": "git version 2.45.0",
                "git-lfs": "git-lfs/3.5.0",
                "rustc": "rustc 1.83.0",
                "cargo": "cargo 1.83.0",
                "codex": "codex 0.153.0",
            }
            name = Path(argv[0]).name
            return subprocess.CompletedProcess(argv, 0, versions[name], "")

        report = host_install.ensure_host_install_dependencies(
            sbom_root=_REPO_ROOT / "flavors",
            target=HostInstallTarget("linux-debian", "x86_64"),
            flavor_names=("lang-rust", "build-cargo"),
            environment={
                "LITAI_INSTALL_DEPENDENCIES": "yes",
                "CODING_CLI": "codex",
            },
            runner=runner,
            locator=locator,
            downloader=lambda *a: self.fail("rustup fallback must never download"),
            root_user=True,
            interactive=False,
            managed_tool_root=self.root / "managed",
        )
        self.assertTrue(report.ready)
        self.assertIn("native:cargo", report.installed)
        self.assertTrue(any("cargo" in cmd for cmd in installs))

    def test_windows_arm64_verifies_pe_architecture_of_rustup_selected_tool(self):
        _, sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            HostInstallTarget("windows", "arm64"),
            flavor_names=("lang-rust", "build-cargo"),
        )
        for selected_machine, expect_ready in ((0xAA64, True), (0x8664, False)):
            with self.subTest(selected_machine=hex(selected_machine)):
                case_root = self.root / f"win-arm64-{selected_machine:x}"
                rustup_exe = _write_pe_image(
                    case_root / "cargo-bin" / "rustup.exe", 0xAA64
                )
                rustc_proxy = case_root / "cargo-bin" / "rustc.exe"
                os.link(rustup_exe, rustc_proxy)
                selected_rustc = _write_pe_image(
                    case_root / "toolchains" / "default" / "bin" / "rustc.exe",
                    selected_machine,
                )

                def runner(argv, *, selected=selected_rustc, **kwargs):
                    exe = Path(argv[0])
                    if exe.name.lower() == "rustup.exe":
                        if argv[1:] == ("--version",):
                            return subprocess.CompletedProcess(
                                argv, 0, "rustup 1.29.3 (arm64)\n", ""
                            )
                        if argv[1:] == ("which", "rustc"):
                            return subprocess.CompletedProcess(
                                argv, 0, f"{selected}\n", ""
                            )
                    if exe.name.lower() == "rustc.exe":
                        return subprocess.CompletedProcess(
                            argv, 0, "rustc 1.97.1 (arm64)\n", ""
                        )
                    return subprocess.CompletedProcess(argv, 1, "", "")

                def locator(command, _path, *, r_up=rustup_exe, r_c=rustc_proxy):
                    lowered = command.lower()
                    if lowered in {"rustc", "rustc.exe"}:
                        return str(r_c)
                    if lowered in {"rustup", "rustup.exe"}:
                        return str(r_up)
                    return None

                req = self._requirement("rustc", sbom=sbom)
                obs = host_install._observe_native_package(
                    req,
                    sbom=sbom,
                    query_path=None,
                    environment={},
                    runner=runner,
                    locator=locator,
                )
                self.assertTrue(obs.ready)
                self.assertEqual(obs.provider, "rustup")
                checked = host_install._observe_windows_arm64_images(obs, sbom, {})
                self.assertEqual(checked.architecture_ready, expect_ready)
                self.assertEqual(checked.ready, expect_ready)
                if not expect_ready:
                    wire = checked.to_dict()["image_architecture"]
                    self.assertFalse(wire["verified"])
                    self.assertEqual(
                        next(
                            img["architecture"]
                            for img in wire["images"]
                            if img["role"] == "selected-toolchain-executable"
                        ),
                        "x86_64",
                    )


class RustupHostReadinessAndWheelTests(unittest.TestCase):
    def _has_real_rustup_only_host(self) -> bool:
        if os.name == "nt":
            return False
        rustup = shutil.which("rustup")
        rustc = shutil.which("rustc")
        cargo = shutil.which("cargo")
        if not (rustup and rustc and cargo):
            return False
        which_rustc = subprocess.run(
            [rustup, "which", "rustc"],
            capture_output=True,
            text=True,
            check=False,
        )
        if which_rustc.returncode != 0:
            return False
        target = host_install.detect_current_install_target()
        _, sbom = host_install.load_host_install_sbom(
            _REPO_ROOT / "flavors",
            target,
            flavor_names=("lang-rust", "build-cargo"),
        )
        req = next(item for item in sbom.packages if item.capability == "rustc")
        query_path = shutil.which(sbom.package_manager.query_executable)
        if query_path is None:
            return True
        query = subprocess.run(
            [
                query_path,
                *(
                    req.manager_package if arg == "{package}" else arg
                    for arg in sbom.package_manager.query_arguments
                ),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return query.returncode != 0

    def test_real_rustup_only_host_readiness_proxy_and_direct_paths(self):
        if not self._has_real_rustup_only_host():
            self.skipTest("host does not expose a rustup-only Rust toolchain")
        preflight = inspect_host_preflight(
            flavor_selectors=(
                "+flavor://literate-ai/lang-rust",
                "+flavor://literate-ai/build-cargo",
            )
        )
        caps = {
            item["capability"]: item for item in preflight["host_tools"]["capabilities"]
        }
        for capability in ("rustc", "cargo"):
            entry = caps[capability]
            self.assertEqual(entry["source_kind"], "alternative-provider")
            self.assertEqual(entry["provider"], "rustup")
            self.assertIsNone(entry["package"])
            self.assertFalse(entry["manager_installed"])
            self.assertTrue(entry["probe_satisfied"])
            alt = entry["alternative_provider"]
            self.assertEqual(alt["provider"], "rustup")
            self.assertEqual(alt["invocation_kind"], "multicall-proxy")
            self.assertTrue(Path(alt["selected_executable"]).is_file())

        # Direct selected toolchain directory ahead on PATH proves direct mode.
        selected_dir = str(
            Path(caps["rustc"]["alternative_provider"]["selected_executable"]).parent
        )
        direct_env = {
            **os.environ,
            "PATH": os.pathsep.join((selected_dir, os.environ.get("PATH", ""))),
        }
        direct_preflight = inspect_host_preflight(
            environment=direct_env,
            flavor_selectors=(
                "+flavor://literate-ai/lang-rust",
                "+flavor://literate-ai/build-cargo",
            ),
        )
        direct_caps = {
            item["capability"]: item
            for item in direct_preflight["host_tools"]["capabilities"]
        }
        self.assertEqual(
            direct_caps["rustc"]["alternative_provider"]["invocation_kind"],
            "direct-toolchain",
        )
        self.assertEqual(
            direct_caps["cargo"]["alternative_provider"]["invocation_kind"],
            "direct-toolchain",
        )

    @unittest.skipIf(os.name == "nt", "POSIX isolated wheel rustup fixture")
    def test_isolated_installed_wheel_verifies_rustup_provenance_and_refusals(self):
        with tempfile.TemporaryDirectory() as temporary:
            temp_root = Path(temporary).resolve()
            wheel_dir = temp_root / "wheels"
            wheel_dir.mkdir()
            head_sha = subprocess.run(
                [
                    "git",
                    "-C",
                    str(_REPO_ROOT),
                    "rev-parse",
                    "--verify",
                    "HEAD^{commit}",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            ).stdout.strip()
            build_env = {
                k: v
                for k, v in os.environ.items()
                if k not in {"PYTHONPATH", "PYTHONPYCACHEPREFIX"}
            } | {
                "LITAI_BUILD_REPOSITORY_URL": (
                    "https://github.com/jordanhubbard/literate-ai"
                ),
                "LITAI_BUILD_GIT_REVISION": head_sha,
            }
            build_cmd = [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(wheel_dir),
                str(_REPO_ROOT),
            ]
            built = subprocess.run(
                build_cmd,
                env=build_env,
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
            self.assertEqual(
                built.returncode,
                0,
                f"wheel build failed:\nstdout={built.stdout}\nstderr={built.stderr}",
            )
            wheels = sorted(wheel_dir.glob("literate_ai-*.whl"))
            self.assertEqual(len(wheels), 1)

            env_root = temp_root / "isolated-venv"
            venv.EnvBuilder(with_pip=True, symlinks=True).create(env_root)
            python = _venv_python(env_root)
            install_env = {
                k: v
                for k, v in os.environ.items()
                if k not in {"PYTHONPATH", "PYTHONPYCACHEPREFIX"}
            }
            subprocess.run(
                [
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "--no-deps",
                    "--no-index",
                    "--force-reinstall",
                    str(wheels[0]),
                ],
                env=install_env,
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )

            fixture_good = _build_rustup_fixture(temp_root / "good-rustup")
            fixture_forged = _build_rustup_fixture(
                temp_root / "forged-rustup",
                which_override="not-an-absolute-path\n",
            )
            probe_script = "\n".join(
                (
                    "import json, os, shutil, subprocess",
                    "from importlib.resources import files",
                    "from pathlib import Path",
                    "import literate_ai",
                    "from literate_ai.adapters import host_install",
                    "from literate_ai.bootstrap.host_install_requirements import (",
                    "    HostInstallTarget,",
                    ")",
                    "tpl = files('literate_ai.project_template')",
                    "sbom_root = Path(str(tpl.joinpath('flavors')))",
                    "_, sbom = host_install.load_host_install_sbom(",
                    "    sbom_root,",
                    "    HostInstallTarget('linux-debian', 'x86_64'),",
                    "    flavor_names=('lang-rust', 'build-cargo'),",
                    ")",
                    "req = next(i for i in sbom.packages if i.capability == 'rustc')",
                    "good = host_install._observe_native_package(",
                    "    req, sbom=sbom, query_path=None,",
                    "    environment={**os.environ, 'PATH': os.environ['GOOD_BIN']},",
                    "    runner=subprocess.run,",
                    "    locator=lambda cmd, path: shutil.which(cmd, path=path),",
                    ")",
                    "forged = host_install._observe_native_package(",
                    "    req, sbom=sbom, query_path=None,",
                    "    environment={**os.environ, 'PATH': os.environ['FORGED_BIN']},",
                    "    runner=subprocess.run,",
                    "    locator=lambda cmd, path: shutil.which(cmd, path=path),",
                    ")",
                    "host_target = host_install.detect_current_install_target()",
                    "host_path, host_sbom = host_install.load_host_install_sbom(",
                    "    sbom_root, host_target,",
                    "    flavor_names=('lang-rust', 'build-cargo'),",
                    ")",
                    "host_report = host_install.observe_host_install_dependencies(",
                    "    sbom_path=host_path, sbom=host_sbom",
                    ").to_dict()",
                    "caps = {c['capability']: c for c in host_report['capabilities']}",
                    "alt = good.alternative_provider",
                    "rustc_cap = caps.get('rustc', {})",
                    "cargo_cap = caps.get('cargo', {})",
                    "hi_file = str(Path(host_install.__file__).resolve())",
                    "print(json.dumps({",
                    "    'package_file': str(Path(literate_ai.__file__).resolve()),",
                    "    'host_install_file': hi_file,",
                    "    'sbom_root': str(sbom_root.resolve()),",
                    "    'good_ready': good.ready,",
                    "    'good_provider': good.provider,",
                    "    'good_manager_installed': good.manager_installed,",
                    "    'good_kind': alt.invocation_kind if alt else None,",
                    "    'forged_ready': forged.ready,",
                    "    'forged_provider': forged.provider,",
                    "    'forged_manager_installed': forged.manager_installed,",
                    "    'host_rustc_provider': rustc_cap.get('provider'),",
                    "    'host_cargo_provider': cargo_cap.get('provider'),",
                    "    'host_rustc_manager_installed': rustc_cap.get(",
                    "        'manager_installed'",
                    "    ),",
                    "}))",
                )
            )
            outside_cwd = temp_root / "outside"
            outside_cwd.mkdir()
            clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {
                "GOOD_BIN": str(fixture_good["cargo_bin"]),
                "FORGED_BIN": str(fixture_forged["cargo_bin"]),
            }
            completed = subprocess.run(
                [str(python), "-c", probe_script],
                cwd=outside_cwd,
                env=clean_env,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            self.assertEqual(
                completed.returncode,
                0,
                "isolated wheel probe failed:\n"
                f"stdout={completed.stdout}\nstderr={completed.stderr}",
            )
            payload = json.loads(completed.stdout)
            self.assertTrue(
                Path(payload["package_file"]).is_relative_to(env_root.resolve()),
                payload,
            )
            self.assertTrue(
                Path(payload["host_install_file"]).is_relative_to(env_root.resolve()),
                payload,
            )
            self.assertTrue(
                Path(payload["sbom_root"]).is_relative_to(env_root.resolve()),
                payload,
            )
            self.assertTrue(payload["good_ready"])
            self.assertEqual(payload["good_provider"], "rustup")
            self.assertFalse(payload["good_manager_installed"])
            self.assertEqual(payload["good_kind"], "multicall-proxy")
            self.assertFalse(payload["forged_ready"])
            self.assertIsNone(payload["forged_provider"])
            self.assertFalse(payload["forged_manager_installed"])
            if self._has_real_rustup_only_host():
                self.assertEqual(payload["host_rustc_provider"], "rustup", payload)
                self.assertEqual(payload["host_cargo_provider"], "rustup", payload)
                self.assertFalse(payload["host_rustc_manager_installed"], payload)


if __name__ == "__main__":
    unittest.main()
