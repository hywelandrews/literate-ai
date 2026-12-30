"""Smoke and integration tests for tracked external skill mixins (ADR 0090)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from literate_ai.adapters.project_initialization import initialize_project
from literate_ai.adapters.project_validation import FilesystemProjectValidationAdapter
from literate_ai.adapters.repository_lineage import GitRepositorySnapshotProvider
from literate_ai.adapters.skill_mixins import (
    SkillMixinError,
    discover_standalone_skills,
)
from literate_ai.adapters.update_merge import UpdateBases
from literate_ai.cli.dispatch import main as cli_main
from literate_ai.contracts import (
    RepositoryParentReference,
    RepositoryParentSelection,
    SkillMixinFile,
    SkillMixinOverride,
    SkillMixinRecord,
    SkillMixinsFile,
    parse_override_spec,
)
from literate_ai.project_authority_graph import project_authority_graph
from literate_ai.projects import discover_project


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "LitAI Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "LitAI Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(
        [
            "git",
            *(("-c", "core.longpaths=true") if os.name == "nt" else ()),
            *args,
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(repo: Path, files: dict[str, str], *, branch: str = "main") -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", branch)
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "initial commit")
    return _git(repo, "rev-parse", "HEAD")


def _commit_files(repo: Path, updates: dict[str, str | None], message: str) -> str:
    for rel, content in updates.items():
        path = repo / rel
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _run_cli(argv: list[str], *, obj_dir: Path) -> tuple[int, dict]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    old_obj = os.environ.get("OBJ_DIR")
    os.environ["OBJ_DIR"] = str(obj_dir)
    try:
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = cli_main(["--json", *argv], stdout=stdout, stderr=stderr)
    finally:
        if old_obj is None:
            os.environ.pop("OBJ_DIR", None)
        else:
            os.environ["OBJ_DIR"] = old_obj
    raw = stdout.getvalue().strip() or stderr.getvalue().strip()
    payload: dict = {"raw": raw}
    for line in reversed(raw.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            payload = json.loads(stripped)
            break
    else:
        if raw.startswith("{"):
            payload = json.loads(raw)
    if isinstance(payload, dict) and payload.get("ok") is True and "result" in payload:
        return code, payload["result"]
    return code, payload


def _skill_md(name: str, description: str, body: str = "Initial guidance.\n") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n\n{body}"


def _create_canonical_project(root: Path, project_id: str = "demo-app") -> Path:
    initialize_project(
        root,
        project_id=project_id,
        parent_selection=RepositoryParentSelection.root(),
        bootstrap_tools=False,
    )
    return root


class SkillMixinsSmokeTests(unittest.TestCase):
    def test_skill_mixin_contracts_and_update_bases_compatibility(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ov = parse_override_spec("verify-work=company-verify")
        self.assertEqual(ov.target, "verify-work")
        self.assertEqual(ov.source, "company-verify")
        self.assertEqual(
            parse_override_spec("verify-work"),
            SkillMixinOverride(target="verify-work", source="verify-work"),
        )

        record = SkillMixinRecord(
            mixin_id="company-skills",
            kind="standalone-skills",
            source_url="https://example.com/company/skills.git",
            revision="main",
            commit="a" * 40,
            source_path="skills",
            destination_root="skills/agent/mixins/company-skills",
            include=(),
            exclude=(),
            overrides=(
                SkillMixinOverride(
                    target="verify-work",
                    source="verify-work",
                    target_path="skills/agent/verify-work",
                ),
            ),
            source_project_id=None,
            files=(
                SkillMixinFile(
                    path="skills/agent/verify-work/SKILL.md",
                    source_path="skills/verify-work/SKILL.md",
                    identity="sha256:" + "0" * 64,
                ),
            ),
        )
        manifest = SkillMixinsFile((record,))
        roundtrip = SkillMixinsFile.from_dict(manifest.to_dict())
        self.assertEqual(roundtrip, manifest)

        # Verify UpdateBases omits "mixin" when empty and preserves it when populated.
        project = _create_canonical_project(tmp_path / "proj")
        bases = UpdateBases(project)
        self.assertEqual(set(bases.scopes), {"framework", "catalog"})
        self.assertEqual(bases.identities("mixin"), {})
        empty_payload = json.loads(bases.serialized().decode("utf-8"))
        self.assertNotIn("mixin", empty_payload)

        mixin_path = "skills/agent/mixins/demo/foo/SKILL.md"
        bases.advance("mixin", mixin_path, b"hello\n")
        bases.write()
        reloaded = UpdateBases(project)
        self.assertIn(mixin_path, reloaded.identities("mixin"))
        populated_payload = json.loads(reloaded.serialized().decode("utf-8"))
        self.assertIn("mixin", populated_payload)
        reloaded.advance("mixin", mixin_path, None)
        self.assertEqual(set(reloaded.scopes), {"framework", "catalog"})
        self.assertNotIn("mixin", json.loads(reloaded.serialized()))

    def test_standalone_skill_mixin_add_list_update_merge_and_remove(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"
        project = _create_canonical_project(tmp_path / "app")
        ctx = discover_project(project)
        self.assertIsNotNone(ctx)
        assert ctx is not None
        fw_root = ctx.framework_root
        skill_root = ctx.definition.skill_roots[0]
        parent_before = (fw_root / ".literate/repository-parent.json").read_bytes()
        lineage_before = (fw_root / ".literate/repository-lineage.json").read_bytes()

        skill_repo = tmp_path / "external-skills"
        v1_body = "Line 1: check tests.\nLine 2: check lint.\nLine 3: check docs.\n"
        commit1 = _init_git_repo(
            skill_repo,
            {
                "README.md": "# External company skills\n",
                "skills/code-review/SKILL.md": _skill_md(
                    "code-review", "Company code review checklist.", v1_body
                ),
                "skills/code-review/references/checklist.md": "# Checklist\n- Item A\n",
                "skills/skip-me/SKILL.md": _skill_md(
                    "skip-me", "Skill that will be excluded."
                ),
            },
        )

        code, payload = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{skill_repo.as_uri()}#main",
                "--project",
                str(project),
                "--id",
                "company-skills",
                "--exclude",
                "skip-me",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["mixin"]["mixin_id"], "company-skills")
        self.assertEqual(payload["mixin"]["commit"], commit1)
        self.assertEqual(payload["mixin"]["kind"], "standalone-skills")

        # Repository hierarchy files must stay untouched (mixin, not parent!).
        self.assertEqual(
            (fw_root / ".literate/repository-parent.json").read_bytes(), parent_before
        )
        self.assertEqual(
            (fw_root / ".literate/repository-lineage.json").read_bytes(),
            lineage_before,
        )

        mixin_dir = f"{skill_root}/agent/mixins/company-skills/code-review"
        skill_rel = f"{mixin_dir}/SKILL.md"
        ref_rel = f"{mixin_dir}/references/checklist.md"
        new_guide_rel = f"{mixin_dir}/references/new-guide.md"
        skill_file = project / skill_rel
        ref_file = project / ref_rel
        self.assertTrue(skill_file.is_file())
        self.assertTrue(ref_file.is_file())
        self.assertFalse(
            (project / f"{skill_root}/agent/mixins/company-skills/skip-me").exists()
        )

        # Validate project passes cleanly with the materialized mixin.
        FilesystemProjectValidationAdapter().validate(
            project, require_authority_review=False, include_test_receipt=False
        )

        # `litai skills mixin list` reports the mixin.
        code, listed = _run_cli(
            ["skills", "mixin", "list", "--project", str(project)],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0)
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["mixins"][0]["mixin_id"], "company-skills")

        # Authority graph projects mixin horizontally (never repository-parent).
        graph = project_authority_graph(project)
        mixin_nodes = [
            node for node in graph.nodes if node.node_id == "mixin:company-skills"
        ]
        self.assertEqual(len(mixin_nodes), 1)
        self.assertEqual(mixin_nodes[0].kind, "mixin")
        self.assertTrue(
            any(
                edge.source == "mixin:company-skills" and edge.kind == "mixin-provides"
                for edge in graph.edges
            )
        )
        self.assertFalse(
            any(
                edge.source == "mixin:company-skills"
                and edge.kind == "repository-parent"
                for edge in graph.edges
            )
        )

        # Disjoint local customization + upstream edit -> clean 3-way merge on update!
        local_text = (
            skill_file.read_text(encoding="utf-8")
            + "\nLocal team note: run smoke suite.\n"
        )
        skill_file.write_text(local_text, encoding="utf-8", newline="\n")

        v2_body = (
            "Line 1: check tests and types.\nLine 2: check lint.\nLine 3: check docs.\n"
        )
        commit2 = _commit_files(
            skill_repo,
            {
                "skills/code-review/SKILL.md": _skill_md(
                    "code-review", "Company code review checklist.", v2_body
                ),
                "skills/code-review/references/new-guide.md": (
                    "# New Guide\nAdded upstream.\n"
                ),
            },
            "upstream update",
        )

        # Dry-run plan shows MERGEABLE + UPSTREAM_ADDED without mutating disk.
        code, plan_payload = _run_cli(["update", str(project)], obj_dir=obj_dir)
        self.assertEqual(code, 0, plan_payload)
        self.assertEqual(plan_payload["mode"], "read-only-plan")
        self.assertIs(plan_payload["skill_mixins"]["source_moved"], True)
        statuses = {
            item["path"]: item["classification"]
            for item in plan_payload["skill_mixins"]["files"]
        }
        self.assertEqual(statuses[skill_rel], "mergeable")
        self.assertEqual(statuses[new_guide_rel], "upstream-added")

        # Apply with --adopt-added performs 3-way merge and adopts new files.
        code, apply_payload = _run_cli(
            ["update", str(project), "--apply", "--adopt-added"],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, apply_payload)
        self.assertEqual(apply_payload["mode"], "applied")
        merged_content = skill_file.read_text(encoding="utf-8")
        self.assertIn("Line 1: check tests and types.", merged_content)
        self.assertIn("Local team note: run smoke suite.", merged_content)
        new_guide = project / new_guide_rel
        self.assertTrue(new_guide.is_file())
        self.assertEqual(
            SkillMixinsFile.load(fw_root).get("company-skills").commit, commit2
        )

        # Conflicting edit fails closed until resolved with --take-upstream.
        skill_file.write_text(
            merged_content.replace("Line 2: check lint.", "Line 2: LOCAL CONFLICT."),
            encoding="utf-8",
            newline="\n",
        )
        _commit_files(
            skill_repo,
            {
                "skills/code-review/SKILL.md": _skill_md(
                    "code-review",
                    "Company code review checklist.",
                    (
                        "Line 1: check tests and types.\n"
                        "Line 2: UPSTREAM CONFLICT.\n"
                        "Line 3: check docs.\n"
                    ),
                ),
            },
            "conflicting upstream edit",
        )
        code, conflict_payload = _run_cli(
            ["update", str(project), "--apply"], obj_dir=obj_dir
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(conflict_payload["error"]["code"], "skill_mixin.conflict")

        code, resolved_payload = _run_cli(
            [
                "update",
                str(project),
                "--apply",
                "--take-upstream",
                skill_rel,
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, resolved_payload)
        self.assertIn(
            "Line 2: UPSTREAM CONFLICT.", skill_file.read_text(encoding="utf-8")
        )

        # Local edit before remove -> unmodified deleted, modified preserved!
        ref_file.write_text("# Locally modified checklist\n", encoding="utf-8")
        code, remove_payload = _run_cli(
            ["skills", "mixin", "remove", "company-skills", "--project", str(project)],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, remove_payload)
        self.assertFalse(skill_file.exists())
        self.assertTrue(ref_file.is_file())
        self.assertIn(ref_rel, remove_payload["preserved_modified_files"])

    def test_collision_fails_closed_and_explicit_override_replaces_and_protects(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"
        project = _create_canonical_project(tmp_path / "app")
        ctx = discover_project(project)
        self.assertIsNotNone(ctx)
        assert ctx is not None
        skill_root = ctx.definition.skill_roots[0]

        # Create a local skill to collide with.
        existing_skill = project / f"{skill_root}/agent/local-check/SKILL.md"
        existing_skill.parent.mkdir(parents=True, exist_ok=True)
        existing_skill.write_text(
            _skill_md(
                "local-check", "Original project check skill.", "Original body.\n"
            ),
            encoding="utf-8",
            newline="\n",
        )

        override_repo = tmp_path / "override-skills"
        _init_git_repo(
            override_repo,
            {
                "skills/local-check/SKILL.md": _skill_md(
                    "local-check",
                    "Mixin replacement check skill.",
                    "Mixin override body.\n",
                ),
            },
        )

        # Without --override: MUST fail closed with skill_mixin.collision.
        code, err = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{override_repo.as_uri()}#main",
                "--project",
                str(project),
                "--id",
                "org-overrides",
            ],
            obj_dir=obj_dir,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(err["error"]["code"], "skill_mixin.collision")
        self.assertIn("Original body.", existing_skill.read_text(encoding="utf-8"))

        # Explicit --override local-check succeeds in place and projects shadowed-by!
        code, ok = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{override_repo.as_uri()}#main",
                "--project",
                str(project),
                "--id",
                "org-overrides",
                "--override",
                "local-check",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, ok)
        self.assertIn(
            "Mixin override body.", existing_skill.read_text(encoding="utf-8")
        )
        FilesystemProjectValidationAdapter().validate(
            project, require_authority_review=False, include_test_receipt=False
        )

        graph = project_authority_graph(project)
        self.assertTrue(
            any(
                edge.kind == "shadowed-by" and "mixin:org-overrides" in edge.label
                for edge in graph.edges
            )
        )

        # A second mixin attempting to override the same target fails closed!
        other_repo = tmp_path / "other-override"
        _init_git_repo(
            other_repo,
            {
                "skills/local-check/SKILL.md": _skill_md(
                    "local-check", "Competing override."
                ),
            },
        )
        code, conflict_err = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{other_repo.as_uri()}#main",
                "--project",
                str(project),
                "--id",
                "competing-overrides",
                "--override",
                "local-check",
            ],
            obj_dir=obj_dir,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(conflict_err["error"]["code"], "skill_mixin.override_conflict")

    def test_standalone_security_and_layer_confinement(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"
        project = _create_canonical_project(tmp_path / "app")

        # Reject specification-to-source skill.json inside standalone repo.
        spec_repo = tmp_path / "spec-skill-repo"
        _init_git_repo(
            spec_repo,
            {
                "skills/bad-recipe/SKILL.md": _skill_md("bad-recipe", "A recipe."),
                "skills/bad-recipe/skill.json": '{"schema": "test"}\n',
            },
        )
        code, payload = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{spec_repo.as_uri()}#main",
                "--project",
                str(project),
            ],
            obj_dir=obj_dir,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(
            payload["error"]["code"], "skill_mixin.spec_to_source_rejected"
        )

        # Reject symlink inside standalone skill tree.
        symlink_repo = tmp_path / "symlink-skill-repo"
        symlink_repo.mkdir()
        _git(symlink_repo, "init", "-b", "main")
        (symlink_repo / "skills/evil").mkdir(parents=True)
        (symlink_repo / "skills/evil/SKILL.md").write_text(
            _skill_md("evil", "Symlink test."), encoding="utf-8"
        )
        _git(symlink_repo, "add", "-A")
        # Stage a symlink directly so this test also works without symlink privileges.
        link_path = "skills/evil/leak.txt"
        (symlink_repo / link_path).write_bytes(b"../../outside.txt")
        link_blob = _git(symlink_repo, "hash-object", "-w", "--", link_path)
        _git(
            symlink_repo,
            "update-index",
            "--add",
            "--cacheinfo",
            f"120000,{link_blob},{link_path}",
        )
        _git(symlink_repo, "commit", "-m", "add symlink")
        code, sym_err = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{symlink_repo.as_uri()}#main",
                "--project",
                str(project),
            ],
            obj_dir=obj_dir,
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(sym_err["error"]["code"], "skill_mixin.unsafe_entry")

    def test_standalone_rejects_nonportable_tree_paths(self) -> None:
        for unsafe_name in ("NUL.txt", "skill.md"):
            with self.subTest(unsafe_name=unsafe_name):
                tmp_path = Path(
                    self.enterContext(tempfile.TemporaryDirectory())
                ).resolve()
                provider = GitRepositorySnapshotProvider(tmp_path)
                entries = (
                    ("skills/example/SKILL.md", b"100644", "a" * 40),
                    (f"skills/example/{unsafe_name}", b"100644", "b" * 40),
                )
                with patch.object(
                    provider,
                    "list_raw_tree",
                    lambda *args, _entries=entries, **kwargs: ("c" * 40, _entries),
                ):
                    with self.assertRaises(SkillMixinError) as error:
                        discover_standalone_skills(
                            RepositoryParentReference(tmp_path.as_uri(), "main"),
                            provider=provider,
                        )
                self.assertEqual(error.exception.code, "skill_mixin.unsafe_entry")

    def test_catalog_copy_track_updates_on_litai_update(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"
        source_repo = _create_canonical_project(
            tmp_path / "sibling-litai", "sibling-litai"
        )
        src_ctx = discover_project(source_repo)
        self.assertIsNotNone(src_ctx)
        assert src_ctx is not None
        src_skill_root = src_ctx.definition.skill_roots[0]
        sibling_skill = source_repo / f"{src_skill_root}/agent/shared-audit/SKILL.md"
        sibling_skill.parent.mkdir(parents=True, exist_ok=True)
        sibling_skill.write_text(
            _skill_md("shared-audit", "Sibling shared audit skill.", "Audit v1.\n"),
            encoding="utf-8",
            newline="\n",
        )
        _git(source_repo, "init", "-b", "main")
        _git(source_repo, "add", "-A")
        _git(source_repo, "commit", "-m", "initial sibling")

        dest_project = _create_canonical_project(
            tmp_path / "consumer-app", "consumer-app"
        )
        dest_ctx = discover_project(dest_project)
        self.assertIsNotNone(dest_ctx)
        assert dest_ctx is not None
        dest_skill_root = dest_ctx.definition.skill_roots[0]
        code, copy_payload = _run_cli(
            [
                "catalog",
                "copy",
                f"git:{source_repo.as_uri()}#main",
                "skill:agent/shared-audit",
                "--project",
                str(dest_project),
                "--track",
                "--id",
                "sibling-audit",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, copy_payload)
        self.assertIs(copy_payload["tracked"], True)
        self.assertEqual(copy_payload["mixin"]["kind"], "litai-catalog")
        dest_skill = dest_project / f"{dest_skill_root}/agent/shared-audit/SKILL.md"
        self.assertIn("Audit v1.", dest_skill.read_text(encoding="utf-8"))

        # Upstream sibling advances on main -> `litai update --apply` pulls & merges!
        _commit_files(
            source_repo,
            {
                f"{src_skill_root}/agent/shared-audit/SKILL.md": _skill_md(
                    "shared-audit", "Sibling shared audit skill.", "Audit v2.\n"
                ),
            },
            "advance sibling skill",
        )
        code, update_payload = _run_cli(
            ["update", str(dest_project), "--apply"], obj_dir=obj_dir
        )
        self.assertEqual(code, 0, update_payload)
        self.assertEqual(update_payload["mode"], "applied")
        self.assertIn("Audit v2.", dest_skill.read_text(encoding="utf-8"))

    def test_native_adopted_project_supports_skill_mixins_and_update(self) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"
        native_repo = tmp_path / "native-app"
        _init_git_repo(native_repo, {"README.md": "# Existing native repo\n"})
        code, adopt_payload = _run_cli(
            [
                "onboard",
                "adopt",
                str(native_repo),
                "--project-id",
                "native-app",
                "--apply",
                "--acknowledge",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, adopt_payload)

        skill_repo = tmp_path / "native-skills"
        _init_git_repo(
            skill_repo,
            {
                "skills/release-check/SKILL.md": _skill_md(
                    "release-check", "Native repo release check.", "Release v1.\n"
                ),
            },
        )

        code, add_payload = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{skill_repo.as_uri()}#main",
                "--project",
                str(native_repo),
                "--id",
                "release-skills",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, add_payload)
        self.assertEqual(add_payload["skill_root_added"], "litai/skills")
        materialized = (
            native_repo
            / "litai/skills/agent/mixins/release-skills/release-check/SKILL.md"
        )
        self.assertTrue(materialized.is_file())

        # Upstream advances -> `litai update --apply` updates adopted project!
        _commit_files(
            skill_repo,
            {
                "skills/release-check/SKILL.md": _skill_md(
                    "release-check", "Native repo release check.", "Release v2.\n"
                ),
            },
            "advance native skill",
        )
        code, update_payload = _run_cli(
            ["update", str(native_repo), "--apply"], obj_dir=obj_dir
        )
        self.assertEqual(code, 0, update_payload)
        self.assertEqual(update_payload["mode"], "applied")
        self.assertIs(update_payload["source_moved"], True)
        self.assertIn("Release v2.", materialized.read_text(encoding="utf-8"))

    def test_parent_inheriting_project_protects_mixin_override_during_update(
        self,
    ) -> None:
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        obj_dir = tmp_path / "obj"

        # Parent Literate AI repo with two agent skills.
        parent_repo = _create_canonical_project(
            tmp_path / "parent-litai", "parent-litai"
        )
        parent_ctx = discover_project(parent_repo)
        self.assertIsNotNone(parent_ctx)
        assert parent_ctx is not None
        p_skill_root = parent_ctx.definition.skill_roots[0]
        (parent_repo / f"{p_skill_root}/agent/shared-base/SKILL.md").parent.mkdir(
            parents=True, exist_ok=True
        )
        (parent_repo / f"{p_skill_root}/agent/shared-base/SKILL.md").write_text(
            _skill_md("shared-base", "Parent base skill.", "Parent base v1.\n"),
            encoding="utf-8",
            newline="\n",
        )
        (parent_repo / f"{p_skill_root}/agent/shared-overridden/SKILL.md").parent.mkdir(
            parents=True, exist_ok=True
        )
        (parent_repo / f"{p_skill_root}/agent/shared-overridden/SKILL.md").write_text(
            _skill_md(
                "shared-overridden",
                "Parent overridden skill.",
                "Parent overridden v1.\n",
            ),
            encoding="utf-8",
            newline="\n",
        )
        _git(parent_repo, "init", "-b", "main")
        _git(parent_repo, "add", "-A")
        _git(parent_repo, "commit", "-m", "parent v1")

        # Child project inherits from parent.
        child_repo = tmp_path / "child-app"
        old_obj = os.environ.get("OBJ_DIR")
        os.environ["OBJ_DIR"] = str(obj_dir)
        try:
            initialize_project(
                child_repo,
                project_id="child-app",
                parent_selection=RepositoryParentSelection.inherit(
                    (RepositoryParentReference(parent_repo.as_uri(), "main"),)
                ),
                bootstrap_tools=False,
            )
        finally:
            if old_obj is None:
                os.environ.pop("OBJ_DIR", None)
            else:
                os.environ["OBJ_DIR"] = old_obj
        child_ctx = discover_project(child_repo)
        self.assertIsNotNone(child_ctx)
        assert child_ctx is not None
        c_skill_root = child_ctx.definition.skill_roots[0]
        base_skill = child_repo / f"{c_skill_root}/agent/shared-base/SKILL.md"
        overridden_skill = (
            child_repo / f"{c_skill_root}/agent/shared-overridden/SKILL.md"
        )
        self.assertIn("Parent base v1.", base_skill.read_text(encoding="utf-8"))
        self.assertIn(
            "Parent overridden v1.", overridden_skill.read_text(encoding="utf-8")
        )

        # Attach standalone skill mixin overriding `shared-overridden`.
        mixin_repo = tmp_path / "org-mixin"
        _init_git_repo(
            mixin_repo,
            {
                "skills/shared-overridden/SKILL.md": _skill_md(
                    "shared-overridden",
                    "Org mixin override.",
                    "Mixin v1 body.\n",
                ),
            },
        )
        code, add_payload = _run_cli(
            [
                "skills",
                "mixin",
                "add",
                f"{mixin_repo.as_uri()}#main",
                "--project",
                str(child_repo),
                "--id",
                "org-mixin",
                "--override",
                "shared-overridden",
            ],
            obj_dir=obj_dir,
        )
        self.assertEqual(code, 0, add_payload)
        self.assertIn("Mixin v1 body.", overridden_skill.read_text(encoding="utf-8"))

        # BOTH parent and mixin advance on main!
        _commit_files(
            parent_repo,
            {
                f"{p_skill_root}/agent/shared-base/SKILL.md": _skill_md(
                    "shared-base", "Parent base skill.", "Parent base v2.\n"
                ),
                f"{p_skill_root}/agent/shared-overridden/SKILL.md": _skill_md(
                    "shared-overridden",
                    "Parent overridden skill.",
                    "Parent overridden v2 (MUST NOT WIN).\n",
                ),
            },
            "parent v2",
        )
        _commit_files(
            mixin_repo,
            {
                "skills/shared-overridden/SKILL.md": _skill_md(
                    "shared-overridden",
                    "Org mixin override.",
                    "Mixin v2 body.\n",
                ),
            },
            "mixin v2",
        )

        code, update_payload = _run_cli(
            ["update", str(child_repo), "--apply"], obj_dir=obj_dir
        )
        self.assertEqual(code, 0, update_payload)
        self.assertEqual(update_payload["mode"], "applied")
        # Non-overridden parent skill updated cleanly from parent!
        self.assertIn("Parent base v2.", base_skill.read_text(encoding="utf-8"))
        # Overridden skill updated from mixin and NOT overwritten by parent!
        self.assertIn("Mixin v2 body.", overridden_skill.read_text(encoding="utf-8"))
        self.assertNotIn("MUST NOT WIN", overridden_skill.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
