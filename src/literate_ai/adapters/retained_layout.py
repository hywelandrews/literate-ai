"""Physical retained-layout resolution with a distinct qualification boundary.

Legacy projects keep their recorded coordinate. A versioned declaration can be
resolved structurally for evidence renewal, while qualified execution continues to
require the supported transition, current locks and fresh retained evidence.
"""

from __future__ import annotations

import json
import os
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from literate_ai._filesystem import (
    UnsafeFilesystemPathError,
    path_is_link_or_reparse,
    require_safe_directory,
    stat_is_link_or_reparse,
)
from literate_ai._lazy import load_symbol
from literate_ai._retained_coordinates import (
    CONVERSION_AUTHORITY_FILE,
    RetainedLayoutError,
)
from literate_ai._retained_coordinates import (
    original_source_occupies_coordinate as original_source_occupies_coordinate,
)
from literate_ai.contracts import (
    ContentIdentity,
    canonical_identity,
    canonical_json_bytes,
)
from literate_ai.contracts.paths import (
    canonical_relative_posix_path,
    canonical_relative_posix_paths,
)

LEGACY_WRAPPER_COMPONENT = "components/legacy-project-wrapper"
LEGACY_WRAPPER_SHIM_SELECTOR = "+flavor://legacy-adoption/build-legacy-shim"
RETAINED_LAYOUT_SCHEMA = "literate-ai/retained-layout@1"
RETAINED_LAYOUT_PATH = ".literate/retained-layout.json"
_MAX_LAYOUT_BYTES = 16 * 1024 * 1024
_RESERVED_IMPLEMENTATION_ROOTS = frozenset(
    {
        ".git",
        ".literate",
        ".litai-locks",
        "literate.project.json",
        "litai.harness.mk",
    }
)
_CATALOG_ROOT_DIRECTORIES = frozenset(
    {
        "flavors",
        "workflows",
        "routing",
        "skills",
        "mcps",
    }
)
_STRUCTURAL_LIFT_SHIFT_STATES = frozenset(
    {
        "passed",
        "relocated-unqualified",
        "placed-awaiting-evidence-renewal",
    }
)


@dataclass(frozen=True, slots=True)
class RetainedLayoutSelection:
    """Portable initial coordinates before any retained source is moved."""

    wrapper_component: str
    implementation_directory: str

    @classmethod
    def from_values(
        cls, wrapper_component: str, implementation_directory: str
    ) -> RetainedLayoutSelection:
        try:
            wrapper = canonical_relative_posix_path(
                wrapper_component, label="retained wrapper Component"
            )
            if not (
                (len(wrapper.parts) == 2 and wrapper.parts[0] == "components")
                or (
                    len(wrapper.parts) == 3
                    and wrapper.parts[:2] == ("litai", "components")
                )
            ):
                raise ValueError("wrapper must be one Component in a canonical catalog")
            if implementation_directory != ".":
                implementation = canonical_relative_posix_path(
                    implementation_directory, label="retained implementation"
                )
                wrapper_alias = tuple(
                    unicodedata.normalize("NFC", part.casefold())
                    for part in wrapper.parts
                )
                implementation_alias = tuple(
                    unicodedata.normalize("NFC", part.casefold())
                    for part in implementation.parts
                )
                if implementation_alias[0] in _RESERVED_IMPLEMENTATION_ROOTS or (
                    len(implementation_alias) == 1
                    and implementation_alias[0] in _CATALOG_ROOT_DIRECTORIES
                ):
                    raise ValueError("implementation overlaps reserved framework path")
                if wrapper_alias[: len(implementation_alias)] == implementation_alias:
                    raise ValueError("implementation overlaps wrapper authority")
                if (
                    implementation_alias[: len(wrapper_alias)] == wrapper_alias
                    and implementation.parts[: len(wrapper.parts)] != wrapper.parts
                ):
                    raise ValueError("implementation aliases wrapper authority")
        except (TypeError, ValueError) as exc:
            raise RetainedLayoutError("retained layout selection is invalid") from exc
        return cls(wrapper_component, implementation_directory)


@dataclass(frozen=True, slots=True)
class RetainedLayoutDeclaration:
    """Validated layout intent; creation still requires an authorized transition."""

    wrapper_component: str
    implementation_directory: str
    framework_owned_paths: tuple[str, ...]
    previous_layout_identity: str | None

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> RetainedLayoutDeclaration:
        if not isinstance(value, dict) or value.get("schema") != RETAINED_LAYOUT_SCHEMA:
            raise RetainedLayoutError("retained layout schema is invalid")
        if set(value) != {
            "schema",
            "wrapper_component",
            "implementation_directory",
            "framework_owned_paths",
            "lineage",
        }:
            raise RetainedLayoutError(
                "retained layout fields are incomplete or unknown"
            )
        wrapper = value["wrapper_component"]
        implementation = value["implementation_directory"]
        owned = value["framework_owned_paths"]
        lineage = value["lineage"]
        try:
            RetainedLayoutSelection.from_values(wrapper, implementation)
            if not isinstance(owned, list) or not all(
                isinstance(item, str) for item in owned
            ):
                raise TypeError("framework ownership must be a path list")
            canonical_relative_posix_paths(owned, label="framework-owned path")
            if owned != sorted(owned):
                raise ValueError("framework ownership paths must be sorted")
            if implementation == ".":
                prefix = "litai/" if wrapper.startswith("litai/") else ""
                required = {
                    f"{prefix}.literate/initialization-baseline.json",
                    f"{prefix}.literate/retained-layout.json",
                    f"{prefix}literate.project.json",
                    f"{wrapper}/component.md",
                }
                if not required.issubset(owned):
                    raise ValueError("root ownership omits required framework files")
            elif owned:
                raise ValueError("explicit framework partition requires root placement")
            if not isinstance(lineage, dict):
                raise TypeError("layout lineage must be one object")
            if lineage == {"kind": "initial"}:
                previous = None
            elif (
                set(lineage) == {"kind", "previous_layout_identity"}
                and lineage.get("kind") == "relocation"
            ):
                previous = ContentIdentity.parse_uri(
                    lineage["previous_layout_identity"]
                ).uri
            else:
                raise ValueError("layout lineage is invalid")
        except (TypeError, ValueError) as exc:
            raise RetainedLayoutError("retained layout declaration is invalid") from exc
        return cls(wrapper, implementation, tuple(owned), previous)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": RETAINED_LAYOUT_SCHEMA,
            "wrapper_component": self.wrapper_component,
            "implementation_directory": self.implementation_directory,
            "framework_owned_paths": list(self.framework_owned_paths),
            "lineage": (
                {"kind": "initial"}
                if self.previous_layout_identity is None
                else {
                    "kind": "relocation",
                    "previous_layout_identity": self.previous_layout_identity,
                }
            ),
        }

    @property
    def identity(self) -> str:
        return canonical_identity(self.to_dict()).uri


@dataclass(frozen=True, slots=True)
class ResolvedRetainedLayout:
    """Current locations without an assertion of qualified lock or receipt."""

    wrapper_component: str
    wrapper_root: Path
    implementation_directory: str
    implementation_root: Path
    framework_owned_paths: frozenset[str] = frozenset()
    layout_identity: str | None = None
    declaration: RetainedLayoutDeclaration | None = None

    def is_framework_owned_file(self, project_relative_path: str) -> bool:
        """Match an exact declared file, never its ancestors or descendants.

        This is structural partition membership, not execution qualification or
        proof that an arbitrary caller's declaration was an authorized transition.
        """

        if not isinstance(project_relative_path, str):
            raise TypeError("partition membership requires a project-relative string")
        return project_relative_path in self.framework_owned_paths

    @property
    def is_root_placement(self) -> bool:
        return self.implementation_directory == "."

    def effective_excluded_files(self, project=None) -> frozenset[str]:
        """Exact finite root-ownership exclusion set; empty for non-root layouts."""
        if not self.is_root_placement:
            return frozenset()
        excluded = set(self.framework_owned_paths)
        if self.declaration is not None:
            excluded.update(self.declaration.framework_owned_paths)
        excluded.add(f"{self.wrapper_component}/component.lock.json")
        excluded.add(f"{self.wrapper_component}/component.resolution-audit.host.json")
        if self.wrapper_root.is_dir() and not path_is_link_or_reparse(
            self.wrapper_root
        ):
            for entry in os.scandir(self.wrapper_root):
                if (
                    entry.name == "component.lock.json"
                    or (
                        entry.name.startswith("component.resolution-audit.")
                        and entry.name.endswith(".json")
                    )
                    or (
                        entry.name.startswith(".component.")
                        and entry.name.endswith(".write.lock")
                    )
                ):
                    excluded.add(f"{self.wrapper_component}/{entry.name}")
        if project is not None:
            receipt = getattr(
                getattr(project, "definition", None), "test_receipt", None
            )
            if isinstance(receipt, str) and receipt:
                excluded.add(receipt)
        return frozenset(excluded)


def _declaration_directory_ancestry(directory: Path) -> tuple:
    """Observe direct directory identities, including ancestors above the project."""
    require_safe_directory(directory, allow_missing=True)
    nodes = []
    for ancestor in (*reversed(directory.parents), directory):
        metadata = ancestor.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or stat_is_link_or_reparse(metadata):
            raise RetainedLayoutError("retained layout ancestry is unsafe")
        nodes.append((ancestor, metadata.st_dev, metadata.st_ino))
    return tuple(nodes)


def _parse_layout_bytes(content):
    if len(content) > _MAX_LAYOUT_BYTES:
        raise RetainedLayoutError("retained layout exceeds its byte limit")
    declaration = RetainedLayoutDeclaration.from_dict(json.loads(content))
    if content != canonical_json_bytes(declaration.to_dict()) + b"\n":
        raise RetainedLayoutError("retained layout bytes are not canonical")
    return declaration


def read_retained_layout_declaration(
    project_root: Path,
    *,
    _observation=None,
) -> RetainedLayoutDeclaration | None:
    """Read a direct declaration, or report that legacy authority applies."""

    from literate_ai.projects import ProjectConfigurationStore, ProjectError

    root = Path(project_root).absolute()
    if _observation is not None:
        observed_path = RETAINED_LAYOUT_PATH
        content = _observation.read(observed_path, optional=True)
        if content is None:
            contained_path = f"litai/{RETAINED_LAYOUT_PATH}"
            content = _observation.read(contained_path, optional=True)
            if content is not None:
                observed_path = contained_path
        if content is not None:
            _observation.json_value(content, observed_path)
        return None if content is None else _parse_layout_bytes(content)
    try:
        require_safe_directory(root)
        context = ProjectConfigurationStore.context(root)
        path = context.framework_path(RETAINED_LAYOUT_PATH)
        ancestry = _declaration_directory_ancestry(path.parent)
        before = path.lstat()
    except FileNotFoundError:
        return None
    except (OSError, ProjectError, UnsafeFilesystemPathError) as exc:
        raise RetainedLayoutError("retained layout path is unsafe") from exc
    if path_is_link_or_reparse(path) or not stat.S_ISREG(before.st_mode):
        raise RetainedLayoutError("retained layout must be one direct regular file")
    if before.st_size > _MAX_LAYOUT_BYTES:
        raise RetainedLayoutError("retained layout exceeds its byte limit")
    try:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
        if os.name != "nt":
            flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        try:
            content = os.read(descriptor, _MAX_LAYOUT_BYTES + 1)
            opened = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        after = path.lstat()
        if (
            (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
            or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            or path_is_link_or_reparse(path)
        ):
            raise RetainedLayoutError("retained layout changed during inspection")
        if len(content) != opened.st_size:
            raise RetainedLayoutError("retained layout was not read completely")
        declaration = _parse_layout_bytes(content)
        # Parsing and encoding must not expose a declaration through a different
        # directory, even when a hardlink preserves the exact original file.
        if _declaration_directory_ancestry(path.parent) != ancestry:
            raise RetainedLayoutError("retained layout ancestry changed")
        closing = path.lstat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            closing.st_dev,
            closing.st_ino,
            closing.st_size,
            closing.st_mtime_ns,
        ) or path_is_link_or_reparse(path):
            raise RetainedLayoutError("retained layout changed during inspection")
        return declaration
    except (OSError, UnicodeError, ValueError, UnsafeFilesystemPathError) as exc:
        raise RetainedLayoutError("retained layout is invalid or unavailable") from exc


def resolve_legacy_implementation(
    project_root: Path, lift_shift: dict[str, Any], *, _observation=None
) -> tuple[str, Path]:
    """Resolve the legacy coordinate without following a redirected ancestor.

    The returned spelling is the evidence identity; callers must not replace it
    with a path derived from the host's current filesystem spelling.
    """

    if (
        read_retained_layout_declaration(project_root, _observation=_observation)
        is not None
    ):
        raise RetainedLayoutError(
            "declared layout requires a supported transition and requalification"
        )
    raw = lift_shift.get("implementation_directory")
    try:
        coordinate = canonical_relative_posix_path(raw, label="retained implementation")
    except (TypeError, ValueError) as exc:
        raise RetainedLayoutError("retained implementation path is unsafe") from exc
    if raw not in {
        f"{LEGACY_WRAPPER_COMPONENT}/implementation",
        f"litai/{LEGACY_WRAPPER_COMPONENT}/implementation",
    }:
        raise RetainedLayoutError(
            "legacy implementation requires its historical coordinate"
        )
    root = Path(project_root).absolute()
    candidate = root.joinpath(*coordinate.parts)
    try:
        require_safe_directory(root)
        require_safe_directory(candidate)
        resolved = candidate.resolve(strict=True)
        if resolved != candidate or not resolved.is_dir():
            raise RetainedLayoutError("retained implementation is redirected")
        require_safe_directory(candidate)
    except (OSError, ValueError, UnsafeFilesystemPathError) as exc:
        raise RetainedLayoutError(
            "retained implementation is unavailable or redirected"
        ) from exc
    return raw, resolved


def resolve_legacy_layout(
    project_root: Path, lift_shift: dict[str, Any], *, _observation=None
) -> ResolvedRetainedLayout:
    """Join legacy implementation evidence to its fixed wrapper coordinate."""

    implementation_directory, implementation_root = resolve_legacy_implementation(
        project_root, lift_shift, _observation=_observation
    )
    retained_scaffold_coordinate = load_symbol(
        "literate_ai.adapters.retained_scaffold_coordinates",
        "retained_scaffold_coordinate",
    )

    wrapper_component = retained_scaffold_coordinate(
        Path(project_root).absolute(),
        LEGACY_WRAPPER_COMPONENT,
        **({"_observation": _observation} if _observation is not None else {}),
    )
    wrapper_root = Path(project_root).absolute().joinpath(*wrapper_component.split("/"))
    try:
        require_safe_directory(wrapper_root)
    except (OSError, UnsafeFilesystemPathError) as exc:
        raise RetainedLayoutError(
            "retained wrapper is unavailable or redirected"
        ) from exc
    return ResolvedRetainedLayout(
        wrapper_component=wrapper_component,
        wrapper_root=wrapper_root,
        implementation_directory=implementation_directory,
        implementation_root=implementation_root,
    )


def _is_legacy_wrapper_component(component_file: Path, *, project_root: Path) -> bool:
    from literate_ai.adapters.component_markdown import parse_component_markdown

    if path_is_link_or_reparse(component_file) or not component_file.is_file():
        return False
    try:
        authoring = parse_component_markdown(
            component_file,
            component_file.read_text(encoding="utf-8"),
            project_root=project_root,
        )
    except (OSError, TypeError, UnicodeError, ValueError):
        return False
    return (
        authoring.coordinate.namespace == "legacy-adoption"
        and "adoption-shim" in authoring.profiles
        and any(item.name == "legacy.pipeline" for item in authoring.provides)
    )


def _check_project_and_wrapper_unambiguous(
    root: Path,
    expected_wrapper: str,
    *,
    _observation=None,
) -> None:
    """Join wrapper choice with project roots and peer Components."""
    from literate_ai.projects import ProjectConfigurationStore, ProjectError

    wrapper_root = root.joinpath(*expected_wrapper.split("/"))
    catalog_roots: list[Path] = []
    try:
        manifest = ProjectConfigurationStore.manifest_path(root)
    except (OSError, ProjectError):
        manifest = None
    if (
        manifest is not None
        and not path_is_link_or_reparse(manifest)
        and manifest.is_file()
    ):
        raw = (
            manifest.read_bytes()
            if _observation is None
            else _observation.read(manifest.relative_to(root).as_posix(), optional=True)
        )
        if raw is not None:
            try:
                parsed = json.loads(raw)
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise RetainedLayoutError("project manifest is invalid") from exc
            if isinstance(parsed, dict) and isinstance(parsed.get("schema"), str):
                try:
                    snapshot = ProjectConfigurationStore(root).read()
                except ProjectError as exc:
                    raise RetainedLayoutError(
                        "project configuration disagrees with retained layout"
                    ) from exc
                definition = snapshot.definition
                wrapper_parent = Path(expected_wrapper).parent.as_posix()
                if wrapper_parent not in definition.component_roots:
                    raise RetainedLayoutError(
                        "retained wrapper is outside declared component_roots"
                    )
                for configured in definition.component_roots:
                    candidate_root = root.joinpath(*configured.split("/"))
                    if (
                        not path_is_link_or_reparse(candidate_root)
                        and candidate_root.is_dir()
                    ):
                        catalog_roots.append(candidate_root)
    if not catalog_roots:
        parent = wrapper_root.parent
        if not path_is_link_or_reparse(parent) and parent.is_dir():
            catalog_roots.append(parent)
    if _observation is None:
        for catalog_root in catalog_roots:
            try:
                entries = list(os.scandir(catalog_root))
            except OSError as exc:
                raise RetainedLayoutError(
                    "component catalog cannot be inspected for wrapper ambiguity"
                ) from exc
            for entry in entries:
                candidate = Path(entry.path)
                if (
                    candidate == wrapper_root
                    or path_is_link_or_reparse(candidate)
                    or not candidate.is_dir()
                ):
                    continue
                if _is_legacy_wrapper_component(
                    candidate / "component.md", project_root=root
                ):
                    raise RetainedLayoutError(
                        "ambiguous retained wrapper Components exist in project"
                    )


def _layout_coordinates(
    project_root: Path,
    lift_shift: dict[str, Any],
    *,
    _observation=None,
) -> tuple[ResolvedRetainedLayout, RetainedLayoutDeclaration | None]:
    """Read coordinate and wrapper-role facts; grant no root ownership."""

    state = lift_shift.get("state")
    if state is not None and state not in _STRUCTURAL_LIFT_SHIFT_STATES:
        raise RetainedLayoutError("lift-and-shift state cannot resolve structurally")
    declaration = read_retained_layout_declaration(
        project_root, _observation=_observation
    )
    if declaration is None:
        layout = resolve_legacy_layout(
            project_root, lift_shift, _observation=_observation
        )
        _check_project_and_wrapper_unambiguous(
            Path(project_root).absolute(),
            layout.wrapper_component,
            _observation=_observation,
        )
        return layout, None
    if (
        lift_shift.get("implementation_directory")
        != declaration.implementation_directory
        or lift_shift.get("wrapper_component") != declaration.wrapper_component
        or lift_shift.get("layout_identity") != declaration.identity
        or lift_shift.get("previous_layout_identity")
        != declaration.previous_layout_identity
    ):
        raise RetainedLayoutError(
            "lift-and-shift evidence disagrees with the declared layout"
        )
    root = Path(project_root).absolute()
    wrapper_root = root.joinpath(*declaration.wrapper_component.split("/"))
    implementation_root = (
        root
        if declaration.implementation_directory == "."
        else root.joinpath(*declaration.implementation_directory.split("/"))
    )
    try:
        require_safe_directory(root)
        require_safe_directory(wrapper_root)
        require_safe_directory(implementation_root)
        if (
            wrapper_root.resolve(strict=True) != wrapper_root
            or implementation_root.resolve(strict=True) != implementation_root
        ):
            raise ValueError("physical layout is redirected")
        component = wrapper_root / "component.md"
        if path_is_link_or_reparse(component) or not component.is_file():
            raise ValueError("selected wrapper Component is unavailable")
        from literate_ai.adapters.component_markdown import parse_component_markdown

        authoring = parse_component_markdown(
            component,
            component.read_text(encoding="utf-8")
            if _observation is None
            else _observation.read(component.relative_to(root).as_posix()).decode(
                "utf-8"
            ),
            project_root=root,
        )
        if "adoption-shim" not in authoring.profiles or not any(
            item.name == "legacy.pipeline" for item in authoring.provides
        ):
            raise ValueError("selected Component lacks the retained-harness role")
        require_safe_directory(wrapper_root)
        require_safe_directory(implementation_root)
    except (
        OSError,
        TypeError,
        UnicodeError,
        ValueError,
        UnsafeFilesystemPathError,
    ) as exc:
        raise RetainedLayoutError(
            "declared retained layout is unavailable or redirected"
        ) from exc
    _check_project_and_wrapper_unambiguous(
        root,
        declaration.wrapper_component,
        _observation=_observation,
    )
    return (
        ResolvedRetainedLayout(
            wrapper_component=declaration.wrapper_component,
            wrapper_root=wrapper_root,
            implementation_directory=declaration.implementation_directory,
            implementation_root=implementation_root,
            framework_owned_paths=frozenset(declaration.framework_owned_paths),
            layout_identity=declaration.identity,
            declaration=declaration,
        ),
        declaration,
    )


def _require_declared_root_ownership(root, declaration, observation):
    from literate_ai.contracts import ProjectInitializationBaseline

    retained_scaffold_path = load_symbol(
        "literate_ai.adapters.retained_scaffold_coordinates", "retained_scaffold_path"
    )

    baseline_path = retained_scaffold_path(
        root, ".literate/initialization-baseline.json"
    )
    baseline_rel = baseline_path.relative_to(root).as_posix()
    if path_is_link_or_reparse(baseline_path) or not baseline_path.is_file():
        raise ValueError("root ownership lacks initialization baseline")
    baseline_bytes = (
        baseline_path.read_bytes()
        if observation is None
        else observation.read(baseline_rel)
    )
    if len(baseline_bytes) > _MAX_LAYOUT_BYTES:
        raise ValueError("root initialization baseline exceeds byte limit")
    baseline = ProjectInitializationBaseline.from_dict(
        json.loads(baseline_bytes)
        if observation is None
        else observation.json_value(baseline_bytes, baseline_rel)
    )
    owned_paths = set(declaration.framework_owned_paths)
    if not {item.path for item in baseline.files}.issubset(owned_paths):
        raise ValueError("root ownership omits initialized framework files")
    for relative in declaration.framework_owned_paths:
        owned = root.joinpath(*relative.split("/"))
        require_safe_directory(owned.parent)
        if path_is_link_or_reparse(owned) or not owned.is_file():
            raise ValueError("root ownership names a missing or redirected file")


def resolve_structural_layout(
    project_root: Path,
    lift_shift: dict[str, Any],
    *,
    _observation=None,
) -> ResolvedRetainedLayout:
    """Resolve coordinates and their existing declared root ownership contract."""
    layout, declaration = _layout_coordinates(
        project_root,
        lift_shift,
        _observation=_observation,
    )
    if declaration is not None and declaration.implementation_directory == ".":
        try:
            _require_declared_root_ownership(
                Path(project_root).absolute(), declaration, _observation
            )
            require_safe_directory(layout.wrapper_root)
            require_safe_directory(layout.implementation_root)
        except (
            OSError,
            TypeError,
            UnicodeError,
            ValueError,
            UnsafeFilesystemPathError,
        ) as exc:
            raise RetainedLayoutError(
                "declared retained layout is unavailable or redirected"
            ) from exc
    return layout


def resolve_qualified_retained_layout(
    project,
    documents: dict[str, dict[str, Any]],
    *,
    _observation=None,
    expected_conversion_project_id: str | None = None,
) -> ResolvedRetainedLayout:
    """Resolve one layout only when current qualification evidence has passed.

    Distinct from :func:`resolve_structural_layout`: a structurally current
    relocated layout (``relocated-unqualified``) or invalidated baseline/parity
    always refuses here so receipt creation and lifecycle/package admission
    require fresh renewed authority.
    """
    from .harness_inventory import HARNESS_PARITY_SCHEMA
    from .harness_tree import _validated_scope

    baseline = documents.get("baseline", {}).get("value")
    parity = documents.get("parity", {}).get("value")
    lift_shift = documents.get("lift_shift", {}).get("value")
    inventory = documents.get("inventory", {}).get("value")
    if not isinstance(baseline, dict) or baseline.get("state") != "passed":
        raise RetainedLayoutError("retained harness direct baseline has not passed")
    if (
        not isinstance(parity, dict)
        or parity.get("schema") != HARNESS_PARITY_SCHEMA
        or parity.get("state") != "passed"
    ):
        raise RetainedLayoutError("retained wrapper parity has not passed")
    if not isinstance(lift_shift, dict) or lift_shift.get("state") != "passed":
        raise RetainedLayoutError(
            "retained implementation layout requires requalification"
        )
    layout = resolve_structural_layout(
        project.root,
        lift_shift,
        _observation=_observation,
    )
    if _observation is None:
        from literate_ai.contracts import ConversionAuthorityState
        from literate_ai.projects import ProjectConfigurationStore

        context = ProjectConfigurationStore.context(project.root)
        authority_path = context.framework_path(CONVERSION_AUTHORITY_FILE)
        if path_is_link_or_reparse(authority_path):
            raise RetainedLayoutError("conversion authority path is redirected")
        if authority_path.is_file():
            try:
                raw_authority = authority_path.read_bytes()
                if len(raw_authority) > _MAX_LAYOUT_BYTES:
                    raise ValueError("conversion authority exceeds byte limit")
                conversion = ConversionAuthorityState.from_dict(
                    json.loads(raw_authority.decode("utf-8"))
                )
                if raw_authority != canonical_json_bytes(conversion.to_dict()) + b"\n":
                    raise ValueError("conversion authority is not canonical JSON")
            except (
                OSError,
                TypeError,
                UnicodeError,
                json.JSONDecodeError,
                ValueError,
            ) as exc:
                raise RetainedLayoutError(
                    "conversion authority is invalid for retained layout"
                ) from exc
            expected_authority_id = (
                expected_conversion_project_id
                if expected_conversion_project_id is not None
                else project.definition.project_id
            )
            if conversion.project_id != expected_authority_id:
                raise RetainedLayoutError(
                    "conversion authority disagrees with project identity"
                )
    if layout.is_root_placement:
        if not isinstance(inventory, dict):
            raise RetainedLayoutError("retained inventory is unavailable")
        try:
            paths, _excluded = _validated_scope(inventory.get("source_scope"))
        except ValueError as exc:
            raise RetainedLayoutError("retained root source scope is invalid") from exc
        owned = layout.effective_excluded_files(project)
        for path in paths:
            if (
                path in owned
                or path.startswith(".literate/")
                or path.startswith(".git/")
            ):
                raise RetainedLayoutError(
                    "root source scope overlaps declared framework ownership"
                )
    return layout
