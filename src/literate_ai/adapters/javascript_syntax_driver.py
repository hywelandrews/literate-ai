"""Ship maintained syntax admission inside stdlib-only generated build commands."""

from __future__ import annotations

import ast
import hashlib
import shutil
import tempfile
from importlib.resources import files
from pathlib import Path

from .builders._javascript_syntax import JavaScriptSyntaxAdmission, javascript_grammar
from .builders.python import BuildError, canonical_tree_digest


def chunked_python_driver(source: str) -> tuple[str, tuple[str, ...]]:
    """Keep each authored argument below the existing 4096-character bound."""
    chunks = tuple(
        source[index : index + 3000] for index in range(0, len(source), 3000)
    )
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    count = len(chunks)
    loader = (
        "import sys,hashlib;"
        f"_litai_body=''.join(sys.argv[-{count}:]);"
        f"del sys.argv[-{count}:];"
        "exec(compile(_litai_body,'<literate-ai-build-envelope>','exec')) "
        f"if hashlib.sha256(_litai_body.encode('utf-8')).hexdigest()=={digest!r} "
        "else sys.exit('build driver payload identity mismatch')"
    )
    return loader, chunks


def check_javascript_tree(compiler, source_root, environment, *, original=None):
    root = Path(source_root).resolve(strict=True)
    roots = {root}
    if original is not None:
        roots.add(Path(original).resolve(strict=True))
    snapshots = {path: canonical_tree_digest(path) for path in roots}
    tools = {
        Path(argument): (
            Path(argument).resolve(strict=True),
            hashlib.sha256(Path(argument).read_bytes()).digest(),
        )
        for argument in compiler
        if Path(argument).is_absolute() and Path(argument).is_file()
    }
    if not tools:
        raise BuildError("builder.toolchain_unavailable", "An owned tool is required")

    def require_current():
        for path, (resolved, digest) in tools.items():
            if (
                path.resolve(strict=True) != resolved
                or hashlib.sha256(path.read_bytes()).digest() != digest
            ):
                raise BuildError("builder.toolchain_changed", "Syntax tool changed")
        for path, digest in snapshots.items():
            if canonical_tree_digest(path) != digest:
                raise BuildError(
                    "builder.source_changed_during_build", "Syntax input changed"
                )

    syntax = JavaScriptSyntaxAdmission(
        compiler,
        cwd=root,
        environment=environment,
        timeout_seconds=60,
        stdout_limit_bytes=1024 * 1024,
        stderr_limit_bytes=1024 * 1024,
        require_current=require_current,
    )
    scripts = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix in {".js", ".cjs", ".mjs"}
    )
    if not scripts:
        raise BuildError(
            "builder.javascript_entrypoint_missing", "No JavaScript source"
        )
    for script in scripts:
        grammar, _manifest, _raw = javascript_grammar(script, source_root=root)
        syntax.check(script.read_bytes(), grammar=grammar)
    require_current()


def build_javascript_trees(compiler, source_root, outputs, object_root, environment):
    """Qualify one private copy, then publish identical declared tree exports."""
    source_root = Path(source_root).resolve(strict=True)
    object_root = Path(object_root)
    object_root.mkdir(parents=True, exist_ok=True)
    source_digest = canonical_tree_digest(source_root)
    published = []
    try:
        with tempfile.TemporaryDirectory(
            prefix="javascript-check-", dir=object_root
        ) as temporary:
            checked = Path(temporary) / "source"
            shutil.copytree(source_root, checked)
            if canonical_tree_digest(checked) != source_digest:
                raise BuildError(
                    "builder.source_changed_during_build", "Source copy changed"
                )
            check_javascript_tree(compiler, checked, environment, original=source_root)
            for output in outputs:
                output = Path(output)
                if output.is_symlink() or output.is_file():
                    output.unlink()
                elif output.exists():
                    shutil.rmtree(output)
                output.parent.mkdir(parents=True, exist_ok=True)
                published.append(output)
                shutil.copytree(checked, output)
                if canonical_tree_digest(output) != source_digest:
                    raise BuildError(
                        "builder.artifact_invalid", "Published syntax bytes changed"
                    )
            if canonical_tree_digest(source_root) != source_digest:
                raise BuildError(
                    "builder.source_changed_during_build", "Source changed"
                )
    except Exception:
        for output in published:
            if output.is_dir() and not output.is_symlink():
                shutil.rmtree(output)
            elif output.exists() or output.is_symlink():
                output.unlink()
        raise


def standalone_syntax_source() -> str:
    """Embed exact maintained process/parser code, isolated from ambient imports.

    All module bodies retain their stdlib imports and process ownership logic.
    Only framework import names are rebased into a private inline package.
    """
    package = files("literate_ai")
    prefix = "_litai_javascript_build"

    class Rebase(ast.NodeTransformer):
        def visit_ImportFrom(self, node):
            if node.module and (
                node.module == "literate_ai" or node.module.startswith("literate_ai.")
            ):
                node.module = prefix + node.module[len("literate_ai") :]
            return node

    def compact(source):
        tree = Rebase().visit(ast.parse(source))
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                if (
                    node.body
                    and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)
                ):
                    node.body.pop(0)
        return ast.unparse(tree)

    python = ast.parse(
        package.joinpath("adapters/builders/python.py").read_text(encoding="utf-8")
    )
    selected = [
        node
        for node in python.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef))
        and node.name in {"BuildError", "canonical_tree_digest"}
    ]
    python_source = (
        "from __future__ import annotations\nimport hashlib,json\n"
        "from pathlib import Path\n"
        "from ._errors import BuildError\n"
        + ast.unparse(ast.Module(body=selected, type_ignores=[]))
    )
    modules = [
        ("diagnostics", package.joinpath("diagnostics.py").read_text(encoding="utf-8")),
        (
            "adapters._processes",
            package.joinpath("adapters/_processes.py").read_text(encoding="utf-8"),
        ),
        (
            "adapters.worker_telemetry_processes",
            "def register_original_process_launch(_process):\n"
            "    return None\n"
            "def retire_original_process_observation(_probe):\n"
            "    return None\n",
        ),
        (
            "adapters.builders._errors",
            package.joinpath("adapters/builders/_errors.py").read_text(
                encoding="utf-8"
            ),
        ),
        ("adapters.builders.python", python_source),
        (
            "adapters.builders._process",
            package.joinpath("adapters/builders/_process.py").read_text(
                encoding="utf-8"
            ),
        ),
        (
            "adapters.builders._javascript_syntax",
            package.joinpath("adapters/builders/_javascript_syntax.py").read_text(
                encoding="utf-8"
            ),
        ),
    ]
    bootstrap = ["import sys as _js_sys, types as _js_types"]
    for suffix in ["", ".adapters", ".adapters.builders"]:
        name = prefix + suffix
        bootstrap.append(
            f"_js_m=_js_types.ModuleType({name!r});_js_m.__path__=[];_js_m.__package__={name!r};_js_sys.modules[{name!r}]=_js_m"
        )
    for suffix, source in modules:
        name = prefix + "." + suffix
        bootstrap.append(
            f"_js_m=_js_types.ModuleType({name!r});"
            f"_js_m.__package__={name.rsplit('.', 1)[0]!r};"
            f"_js_sys.modules[{name!r}]=_js_m;"
            f"exec(compile({compact(source)!r},{('<' + name + '>')!r},'exec'),"
            "_js_m.__dict__)"
        )
    bootstrap.extend(
        [
            "import hashlib,shutil,tempfile\nfrom pathlib import Path",
            f"from {prefix}.adapters.builders._javascript_syntax import "
            "JavaScriptSyntaxAdmission,javascript_grammar",
            f"from {prefix}.adapters.builders.python import "
            "BuildError,canonical_tree_digest",
        ]
    )
    own = ast.parse(
        package.joinpath("adapters/javascript_syntax_driver.py").read_text(
            encoding="utf-8"
        )
    )
    for node in own.body:
        if isinstance(node, ast.FunctionDef) and node.name in {
            "check_javascript_tree",
            "build_javascript_trees",
        }:
            bootstrap.append(ast.unparse(node))
    return "\n".join(bootstrap) + "\n"
