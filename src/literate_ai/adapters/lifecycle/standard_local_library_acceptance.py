"""Library independent acceptance harnesses and terminal publish/admit/issue hooks."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import tomllib
from collections import deque
from contextlib import ExitStack
from pathlib import Path, PurePosixPath

from literate_ai.adapters._flavor_registry import load_flavor_symbol
from literate_ai.application.root_acceptance_repair import (
    LiveNativeRootAcceptanceRejection,
    construct_live_root_acceptance_rejection,
)
from literate_ai.contracts.component_locking import ComponentLock
from literate_ai.contracts.executable_components import (
    NATIVE_ROOT_VALUE_MISMATCH_CODE,
    NATIVE_ROOT_VALUE_MISMATCH_FEEDBACK,
    RUST_HARNESS_RESULT_MISMATCH_CODE,
    ComponentCommandPhase,
    NativeRootAcceptanceRejectionClass,
    PackagePlan,
    PackageResult,
)
from literate_ai.contracts.identity import ContentIdentity, canonical_json_bytes
from literate_ai.contracts.product_json import (
    product_json_bytes,
    product_json_values_equal,
)

from .standard_local_types import (
    LocalComponentToolBinding,
    LocalProjectPackageCustody,
    LocalStandardLifecycleError,
    _call_local_tree_identity,
    _call_run_with_tree_kill,
    _child_process_environment,
)


class LocalNativeRootAcceptanceRejectedError(LocalStandardLifecycleError):
    """Typed packaged library value-only rejection carrying a live verifier token."""

    def __init__(
        self,
        message: str,
        *,
        live_rejection: LiveNativeRootAcceptanceRejection,
    ) -> None:
        self.live_rejection = live_rejection
        super().__init__(message)


class _StandardLocalLibraryAcceptanceMixin:
    """Library independent acceptance harnesses and publish/admit/issue hooks."""

    def _accept_library(
        self,
        component_lock,
        custody,
        package_plan,
        package_result,
        oracle,
        root_integration_test_identity,
        packaged_execution_identity,
        *,
        component_revision=None,
    ):
        # The original v2 capture remains live through the actual case decision
        # and evidence publication; neither an archive nor a returned DTO owns it.
        with ExitStack() as contexts:
            return self._accept_library_observed(
                component_lock,
                custody,
                package_plan,
                package_result,
                oracle,
                root_integration_test_identity,
                packaged_execution_identity,
                contexts,
                component_revision=component_revision,
            )

    def _accept_library_observed(
        self,
        component_lock: ComponentLock,
        custody: LocalProjectPackageCustody,
        package_plan: PackagePlan,
        package_result: PackageResult,
        oracle: object,
        root_integration_test_identity: ContentIdentity,
        packaged_execution_identity: ContentIdentity,
        verifier_contexts: ExitStack,
        *,
        component_revision: ContentIdentity | None = None,
    ) -> ContentIdentity:
        """Run one verifier-owned in-language harness against the sealed package."""

        from literate_ai.adapters.component_acceptance import LibraryAcceptance

        if not isinstance(oracle, LibraryAcceptance):
            raise TypeError("oracle must be a LibraryAcceptance")
        # Revalidate mutable product values before staging or invoking the harness.
        oracle_identity = oracle.identity
        if self._evidence_recorder is not None:
            recorded_harness = self._evidence_recorder.remember_bytes(
                oracle.harness_content
            )
            if recorded_harness != oracle.harness_identity:
                raise LocalStandardLifecycleError(
                    "library acceptance harness differs from its bound identity"
                )
            self._record_product_evidence(oracle.identity_document())
        selected_revision = component_revision or component_lock.root_revision
        root_node = next(
            (
                item
                for item in component_lock.nodes
                if item.revision.identity == selected_revision
            ),
            None,
        )
        if root_node is None:
            raise LocalStandardLifecycleError(
                "independent library acceptance requires a selected graph node"
            )
        contract = self._contract(selected_revision)
        surface = contract.library_import_surface
        assert surface is not None
        if self._evidence_recorder is not None:
            self._record_evidence(surface.to_dict())
        expected_interfaces = tuple(
            sorted(
                (item.identity for item in root_node.revision.public_interfaces),
                key=lambda item: item.uri,
            )
        )
        if (
            oracle.component != root_node.revision.coordinate.name
            or oracle.specification_set_identity
            != root_node.revision.specification_set_identity
            or oracle.public_interface_identities != expected_interfaces
            or oracle.import_surface_identity != surface.identity
            or oracle.language != surface.language
        ):
            raise LocalStandardLifecycleError(
                "library acceptance oracle differs from exact locked authority"
            )
        capabilities = {item.capability for item in surface.capabilities}
        if any(item.capability not in capabilities for item in oracle.cases):
            raise LocalStandardLifecycleError(
                "library acceptance oracle names an undeclared capability"
            )
        root_export = self._planned_exports[selected_revision.uri]
        try:
            export = custody.artifact_paths[root_export.identity.uri].resolve(
                strict=True
            )
        except (KeyError, OSError) as exc:
            raise LocalStandardLifecycleError(
                "library acceptance package custody is unavailable"
            ) from exc
        if not export.is_dir():
            raise LocalStandardLifecycleError(
                "library acceptance requires a directory package export"
            )
        cases_document = product_json_bytes(
            [
                {
                    "case_id": item.case_id,
                    "capability": item.capability,
                    "arguments": item.arguments,
                }
                for item in oracle.cases
            ]
        ).decode("utf-8")
        surface_document = canonical_json_bytes(surface.to_dict()).decode("utf-8")
        suffix = {
            "python": ".py",
            "javascript": ".js",
            "rust": ".rs",
            "cpp": ".cpp",
            "elixir": ".exs",
        }[oracle.language]
        from literate_ai.adapters.rust_library_acceptance import RustLibraryAcceptance

        rust_v2 = type(oracle) is RustLibraryAcceptance
        rust_target = None
        original_rust_compiler = None
        if rust_v2:
            rust_target = getattr(self, "cargo_targets", {}).get(selected_revision.uri)
            original_compilers = getattr(self, "_rust_harness_compilers", None)
            if (
                rust_target is None
                or not rust_target.library
                or original_compilers is None
            ):
                raise LocalStandardLifecycleError(
                    "original measured Rust compiler observation required"
                )
            # Refuse a copied/forked/missing measurement before native version
            # probes or temporary verifier output. The selected original owner
            # is checked again under the executor's actual child environment.
            original_rust_compiler = original_compilers.require_compiler(rust_target)
        acceptance_toolchain = contract.library_acceptance_toolchain_identity
        assert acceptance_toolchain is not None
        binding = self.tool_bindings[acceptance_toolchain.uri]
        if rust_v2:
            binding.require_command_unchanged()
        else:
            binding.require_unchanged()
        environment = _child_process_environment({})
        environment.pop("PYTHONPATH", None)
        environment.pop("NODE_PATH", None)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        runner_temp = os.environ.get("RUNNER_TEMP") if os.name == "nt" else None
        temp_parent = (
            runner_temp if runner_temp and Path(runner_temp).is_dir() else None
        )
        temporary = Path(
            tempfile.mkdtemp(
                prefix="la-" if os.name == "nt" else "litai-library-acceptance-",
                # Native metadata must name the same physical coordinates as
                # the held v2 input observers (macOS commonly aliases /var).
                # Resolve the parent BEFORE exclusively creating our new child;
                # never resolve/adopt a possibly replaced temporary child.
                dir=Path(temp_parent or tempfile.gettempdir()).resolve(strict=True)
                if rust_v2
                else temp_parent,
            )
        )
        rust_observation = None
        if rust_v2:
            verifier_contexts.callback(shutil.rmtree, temporary, ignore_errors=True)
        try:
            harness = temporary / f"harness{suffix}"
            harness.write_bytes(oracle.harness_content)
            if oracle.language == "cpp":
                from .cpp_acceptance import CppAcceptanceError, compile_cpp_verifier

                environment = self._binding_environment(environment, binding)
                executable = temporary / (
                    "verifier.exe" if os.name == "nt" else "verifier"
                )
                try:
                    environment = compile_cpp_verifier(
                        compiler=binding.command,
                        environment=environment,
                        export=export,
                        layout=contract.native_layout,
                        harness=harness,
                        executable=executable,
                    )
                except CppAcceptanceError as exc:
                    raise LocalStandardLifecycleError(str(exc)) from exc
                binding.require_unchanged()
                command = (
                    str(executable),
                    str(export),
                    surface_document,
                    cases_document,
                )
            elif oracle.language == "python":
                # Plain package-tree verifiers have only their sealed export and
                # the standard library. Wheel, sealed Python library imports, and
                # SDK profiles add their separately admitted dependency roots
                # through owned drivers.
                from literate_ai.adapters.lifecycle.python_libraries import (
                    verify_materialized_python_library_imports,
                )

                try:
                    has_python_library_imports = (
                        verify_materialized_python_library_imports(export)
                    )
                except (TypeError, ValueError, OSError) as exc:
                    raise LocalStandardLifecycleError(
                        "sealed Python library imports failed verification"
                    ) from exc
                if has_python_library_imports:
                    from .standard_runtime import (
                        STANDARD_PYTHON_LIBRARY_HARNESS_DRIVER,
                    )

                    command = (
                        *binding.command,
                        "-I",
                        "-S",
                        "-B",
                        "-c",
                        STANDARD_PYTHON_LIBRARY_HARNESS_DRIVER,
                        str(export),
                        str(harness),
                        str(export),
                        surface_document,
                        cases_document,
                    )
                else:
                    command = (
                        *binding.command,
                        "-I",
                        "-S",
                        "-B",
                        str(harness),
                        str(export),
                        surface_document,
                        cases_document,
                    )
            elif oracle.language == "rust":
                if rust_v2:
                    from literate_ai.adapters.component_acceptance import (
                        ComponentAcceptanceError,
                    )
                    from literate_ai.adapters.rust_library_acceptance import (
                        capture_loaded_rust_library_verifier_inputs,
                    )

                    execute_rust_library_harness = load_flavor_symbol(
                        "execute_rust_library_harness"
                    )
                    _result_values_differ = load_flavor_symbol("_result_values_differ")

                    class _RustRootAcceptanceRejectedError(ComponentAcceptanceError):
                        def __init__(
                            self,
                            code: str,
                            message: str,
                            *,
                            live_rejection: LiveNativeRootAcceptanceRejection,
                        ) -> None:
                            self.live_rejection = live_rejection
                            super().__init__(code, message)

                    target = rust_target
                    assert target is not None and original_rust_compiler is not None
                    compiler = LocalComponentToolBinding.from_observed_toolchain(
                        original_rust_compiler
                    )
                    if target.rustc_command != compiler.command:
                        raise LocalStandardLifecycleError(
                            "exact Rust compiler required"
                        )
                    resources = getattr(custody, "native_sdk_resources", None)
                    if resources is not None and resources.inputs:
                        raise LocalStandardLifecycleError(
                            "Rust v2 requires its exact verifier-owned input scopes"
                        )

                    def require_library_current():
                        binding.require_command_unchanged()
                        if (
                            _call_local_tree_identity(custody.root)
                            != custody.tree_identity
                        ):
                            raise LocalStandardLifecycleError(
                                "Rust verifier immutable package custody changed"
                            )
                        if oracle.identity != oracle_identity:
                            raise LocalStandardLifecycleError(
                                "Rust verifier oracle changed"
                            )

                    last_streams: deque[tuple[ContentIdentity, bytes]] = deque(maxlen=2)
                    stream_limit = max(
                        oracle.rust_harness.stdout_limit_bytes,
                        oracle.rust_harness.stderr_limit_bytes,
                    )

                    def record_rust_bytes(content):
                        if self._evidence_recorder is not None:
                            recorded = self._evidence_recorder.remember_bytes(content)
                        else:
                            recorded = ContentIdentity.parse_uri(
                                "sha256:" + hashlib.sha256(content).hexdigest()
                            )
                        if len(content) <= stream_limit:
                            last_streams.append((recorded, content))
                        return recorded

                    try:
                        completed, rust_observation = verifier_contexts.enter_context(
                            execute_rust_library_harness(
                                oracle,
                                stage=temporary,
                                export=export,
                                library_manifest=export.joinpath(
                                    *PurePosixPath(target.manifest).parts
                                ),
                                library_alias=surface.package,
                                cargo=binding,
                                rustc=compiler,
                                cases_document=cases_document,
                                surface_document=surface_document,
                                environment=environment,
                                require_library_current=require_library_current,
                                record_bytes=record_rust_bytes,
                                evidence_root=self.object_root
                                / "rust-library-acceptance-evidence",
                                allow_host_execution=True,
                            )
                        )
                    except ComponentAcceptanceError as error:
                        if (
                            error.code != RUST_HARNESS_RESULT_MISMATCH_CODE
                            or component_revision is not None
                        ):
                            raise

                        def revalidate_rust_current() -> None:
                            require_library_current()
                            with capture_loaded_rust_library_verifier_inputs(
                                oracle
                            ) as current_inputs:
                                current_inputs.require_current()

                        revalidate_rust_current()
                        if len(last_streams) != 2:
                            raise
                        result_stream_identity, raw_stdout = last_streams[0]
                        try:
                            values_differ = _result_values_differ(raw_stdout, oracle)
                        except ComponentAcceptanceError:
                            raise error from None
                        if not values_differ:
                            raise error from None
                        target_identity = getattr(package_plan, "target_identity", None)
                        authority_identity = getattr(component_lock, "identity", None)
                        if not isinstance(
                            target_identity, ContentIdentity
                        ) or not isinstance(authority_identity, ContentIdentity):
                            raise error from None
                        failure_evidence = self._record_evidence(
                            {
                                "schema": (
                                    "literate-ai/native-root-acceptance-failure@1"
                                ),
                                "component_revision": selected_revision.uri,
                                "package_plan_identity": package_plan.identity.uri,
                                "package_result_identity": package_result.identity.uri,
                                "package_custody_identity": custody.tree_identity.uri,
                                "oracle_identity": oracle_identity.uri,
                                "import_surface_identity": surface.identity.uri,
                                "result_identity": result_stream_identity.uri,
                                "code": error.code,
                            }
                        )
                        live_rejection = construct_live_root_acceptance_rejection(
                            component_revision=selected_revision,
                            package_plan_identity=package_plan.identity,
                            package_result_identity=package_result.identity,
                            package_custody_identity=custody.tree_identity,
                            target_identity=target_identity,
                            verifier_identity=oracle_identity,
                            profile_identity=surface.identity,
                            approved_authority_identity=authority_identity,
                            rejection_class=(
                                NativeRootAcceptanceRejectionClass.VALUE_MISMATCH
                            ),
                            code=error.code,
                            failure_evidence_identity=failure_evidence,
                            sanitized_feedback=NATIVE_ROOT_VALUE_MISMATCH_FEEDBACK,
                            revalidate_current=revalidate_rust_current,
                        )
                        raise _RustRootAcceptanceRejectedError(
                            error.code,
                            error.message,
                            live_rejection=live_rejection,
                        ) from error
                else:
                    targets = getattr(self, "cargo_targets", {})
                    target = targets.get(selected_revision.uri)
                    if target is None or not target.library:
                        raise LocalStandardLifecycleError(
                            "Rust library acceptance requires exact Cargo authority"
                        )
                    manifest = export.joinpath(*PurePosixPath(target.manifest).parts)
                    try:
                        package_name = tomllib.loads(
                            manifest.read_text(encoding="utf-8")
                        )["package"]["name"]
                    except (
                        OSError,
                        KeyError,
                        TypeError,
                        tomllib.TOMLDecodeError,
                    ) as exc:
                        raise LocalStandardLifecycleError(
                            "Rust library package manifest is invalid"
                        ) from exc
                    (temporary / "src").mkdir()
                    harness.replace(temporary / "src/main.rs")
                    (temporary / "Cargo.toml").write_text(
                        '[package]\nname="litai-library-acceptance"\nversion="0.0.0"\n'
                        'edition="2021"\n[dependencies]\n'
                        + surface.package
                        + "={package="
                        + json.dumps(package_name)
                        + ",path="
                        + json.dumps(str(manifest.parent))
                        + "}\n",
                        encoding="utf-8",
                    )
                    command = (
                        *binding.command,
                        "run",
                        "--quiet",
                        "--offline",
                        "--manifest-path",
                        str(temporary / "Cargo.toml"),
                        "--target-dir",
                        str(temporary / "target"),
                        "--",
                        str(export),
                        surface_document,
                        cases_document,
                    )
            else:
                command = (
                    *binding.command,
                    str(harness),
                    str(export),
                    surface_document,
                    cases_document,
                )
            if contract.component_revision.uri in self.python_targets:
                from .standard_runtime import STANDARD_PYTHON_WHEEL_HARNESS_DRIVER

                # Reopen retained payload custody at its current package location.
                # The normal command projection revalidates the complete artifact,
                # dependency manifest, installed files, source and selected target.
                self._packaged_argv(custody, ComponentCommandPhase.EXECUTE)
                command = (
                    *binding.command,
                    "-I",
                    "-S",
                    "-B",
                    "-c",
                    STANDARD_PYTHON_WHEEL_HARNESS_DRIVER,
                    str(export.parent),
                    str(harness),
                    str(export),
                    surface_document,
                    cases_document,
                )
            resources = getattr(custody, "native_sdk_resources", None)
            if rust_observation is not None:
                pass
            elif resources is not None and resources.inputs:
                with self._packaged_sdk_command(
                    custody,
                    ComponentCommandPhase.EXECUTE,
                    library_oracle=oracle,
                    harness=harness,
                    extra_arguments=(str(export), surface_document, cases_document),
                ) as scope:
                    completed = _call_run_with_tree_kill(
                        scope.argv,
                        cwd=temporary,
                        env=dict(scope.environment),
                        text=True,
                        timeout=60,
                    )
                completed.native_sdk_execution_identity = scope.evidence_identity
            else:
                environment = self._packaged_runtime_environment(
                    environment, custody, ComponentCommandPhase.EXECUTE
                )
                completed = _call_run_with_tree_kill(
                    command,
                    cwd=temporary,
                    env=environment,
                    text=True,
                    timeout=60,
                )
        finally:
            if not rust_v2:
                shutil.rmtree(temporary, ignore_errors=True)
        if rust_v2:
            binding.require_command_unchanged()
        else:
            binding.require_unchanged()
        if completed.returncode != 0:
            raise LocalStandardLifecycleError(
                "independent library acceptance harness failed: "
                + completed.stderr.strip()
            )
        if _call_local_tree_identity(custody.root) != custody.tree_identity:
            raise LocalStandardLifecycleError(
                "independent library acceptance mutated immutable package custody"
            )
        try:
            result = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            raise LocalStandardLifecycleError(
                "independent library acceptance emitted invalid JSON"
            ) from exc
        raw_cases = result.get("cases") if isinstance(result, dict) else None
        if (
            not isinstance(result, dict)
            or set(result) != {"schema", "cases"}
            or result.get("schema") != "literate-ai/library-acceptance-results@1"
            or not isinstance(raw_cases, list)
        ):
            raise LocalStandardLifecycleError(
                "independent library acceptance emitted an invalid protocol"
            )
        observed = {}
        for item in raw_cases:
            if (
                not isinstance(item, dict)
                or set(item) != {"case_id", "capability", "result"}
                or not isinstance(item.get("case_id"), str)
                or item["case_id"] in observed
            ):
                raise LocalStandardLifecycleError(
                    "independent library acceptance emitted a malformed case"
                )
            observed[item["case_id"]] = item
        expected = {item.case_id: item for item in oracle.cases}
        if set(observed) != set(expected):
            raise LocalStandardLifecycleError(
                "independent library acceptance did not run every exact case"
            )
        if oracle.identity != oracle_identity:
            raise LocalStandardLifecycleError("library acceptance oracle changed")
        for case_id, case in expected.items():
            if observed[case_id]["capability"] != case.capability:
                raise LocalStandardLifecycleError(
                    f"independent library acceptance result differs for {case_id!r}"
                )
        first_value_mismatch = next(
            (
                case_id
                for case_id, case in expected.items()
                if not product_json_values_equal(
                    observed[case_id]["result"], case.expected_result
                )
            ),
            None,
        )
        if first_value_mismatch is not None:
            if component_revision is not None:
                raise LocalStandardLifecycleError(
                    "independent library acceptance result differs for "
                    f"{first_value_mismatch!r}"
                )

            def revalidate_library_current() -> None:
                if rust_v2:
                    binding.require_command_unchanged()
                else:
                    binding.require_unchanged()
                if _call_local_tree_identity(custody.root) != custody.tree_identity:
                    raise LocalStandardLifecycleError(
                        "independent library acceptance mutated immutable package "
                        "custody"
                    )
                if oracle.identity != oracle_identity:
                    raise LocalStandardLifecycleError(
                        "library acceptance oracle changed"
                    )

            revalidate_library_current()
            target_identity = getattr(package_plan, "target_identity", None)
            authority_identity = getattr(component_lock, "identity", None)
            if not isinstance(target_identity, ContentIdentity) or not isinstance(
                authority_identity, ContentIdentity
            ):
                raise LocalStandardLifecycleError(
                    "independent library acceptance result differs for "
                    f"{first_value_mismatch!r}"
                )
            result_identity = self._record_product_evidence(result)
            failure_evidence = self._record_evidence(
                {
                    "schema": "literate-ai/native-root-acceptance-failure@1",
                    "component_revision": selected_revision.uri,
                    "package_plan_identity": package_plan.identity.uri,
                    "package_result_identity": package_result.identity.uri,
                    "package_custody_identity": custody.tree_identity.uri,
                    "oracle_identity": oracle_identity.uri,
                    "import_surface_identity": surface.identity.uri,
                    "result_identity": result_identity.uri,
                    "code": NATIVE_ROOT_VALUE_MISMATCH_CODE,
                }
            )
            live_rejection = construct_live_root_acceptance_rejection(
                component_revision=selected_revision,
                package_plan_identity=package_plan.identity,
                package_result_identity=package_result.identity,
                package_custody_identity=custody.tree_identity,
                target_identity=target_identity,
                verifier_identity=oracle_identity,
                profile_identity=surface.identity,
                approved_authority_identity=authority_identity,
                rejection_class=NativeRootAcceptanceRejectionClass.VALUE_MISMATCH,
                code=NATIVE_ROOT_VALUE_MISMATCH_CODE,
                failure_evidence_identity=failure_evidence,
                sanitized_feedback=NATIVE_ROOT_VALUE_MISMATCH_FEEDBACK,
                revalidate_current=revalidate_library_current,
            )
            raise LocalNativeRootAcceptanceRejectedError(
                "independent library acceptance result differs for "
                f"{first_value_mismatch!r}",
                live_rejection=live_rejection,
            )
        observations = []
        for case_id, case in expected.items():
            item = observed[case_id]
            observations.append(
                {
                    "case_id": case_id,
                    "capability": case.capability,
                    "case_identity": self._record_product_evidence(
                        {
                            "arguments": case.arguments,
                            "expected_result": case.expected_result,
                        }
                    ).uri,
                    "result_identity": self._record_product_evidence(
                        item["result"]
                    ).uri,
                }
            )
        sdk_execution = getattr(completed, "native_sdk_execution_identity", None)
        sdk_fields = (
            {}
            if sdk_execution is None
            else {"native_sdk_execution_identity": sdk_execution.uri}
        )
        return self._record_evidence(
            {
                "schema": "literate-ai/local-independent-library-acceptance@3"
                if rust_observation is not None
                else "literate-ai/local-independent-library-acceptance@1"
                if sdk_execution is None
                else "literate-ai/local-independent-library-acceptance@2",
                **(
                    {
                        "rust_harness_execution_identity": self._record_evidence(
                            rust_observation
                        ).uri
                    }
                    if rust_observation is not None
                    else {}
                ),
                **sdk_fields,
                "package_plan_identity": package_plan.identity.uri,
                "package_result_identity": package_result.identity.uri,
                "root_integration_test_identity": root_integration_test_identity.uri,
                "packaged_execution_identity": packaged_execution_identity.uri,
                "oracle_identity": oracle_identity.uri,
                "harness_identity": oracle.harness_identity.uri,
                "artifact_identity": root_export.identity.uri,
                "import_surface_identity": surface.identity.uri,
                "observations": observations,
            }
        )

    def publish(self, membership: object) -> ContentIdentity:
        identity = getattr(membership, "identity", None)
        if not isinstance(identity, ContentIdentity):
            raise LocalStandardLifecycleError("source-cache membership is not typed")
        return identity

    def admit(self, results: tuple[object, ...]) -> ContentIdentity:
        return self._record_evidence({"admit": [item.identity.uri for item in results]})

    def issue(self, receipt: object) -> ContentIdentity:
        identity = getattr(receipt, "identity", None)
        if not isinstance(identity, ContentIdentity):
            raise LocalStandardLifecycleError("aggregate receipt is not typed")
        return identity
