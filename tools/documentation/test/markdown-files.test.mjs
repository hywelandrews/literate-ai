import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import {
  hasChangedFilesUnderPrefix,
  markdownFiles,
  normalizePrefix,
} from "../scripts/markdown-files.mjs";

function gitEnv() {
  return {
    ...process.env,
    GIT_AUTHOR_NAME: "Test Author",
    GIT_AUTHOR_EMAIL: "test@example.invalid",
    GIT_COMMITTER_NAME: "Test Committer",
    GIT_COMMITTER_EMAIL: "test@example.invalid",
  };
}

test("Git documentation ignores build output, untracked Markdown and nested worktrees", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-markdown-"));
  try {
    const git = (...args) => execFileSync("git", ["-C", root, ...args]);
    git("init", "--quiet");
    await writeFile(path.join(root, "tracked file.md"), "```mermaid\ngraph LR; A-->B\n```\n");
    await writeFile(path.join(root, "UPPER.MD"), "# Upper\n");
    await writeFile(path.join(root, ".gitignore"), "generated/\n.worktrees/\n");
    git("add", ".");
    const expected = ["tracked file.md", "UPPER.MD"].map(name => path.join(root, name)).sort((a,b) => a.localeCompare(b,"en"));
    assert.deepEqual(await markdownFiles(root), expected);
    for (const name of ["generated", ".worktrees"]) {
      await mkdir(path.join(root, name));
      await writeFile(path.join(root, name, "unreviewed.md"), "```mermaid\ninvalid ignored diagram\n```\n");
    }
    await writeFile(path.join(root, "untracked.md"), "# Untracked\n");
    assert.deepEqual(await markdownFiles(root), expected);
    // Tracked local edits are still inspected, and deleted files are absent.
    await writeFile(expected[0], "# Changed\n");
    await rm(expected[1]);
    assert.deepEqual(await markdownFiles(root), [expected[0]]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("exported trees retain the directory-walk fallback", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-export-docs-"));
  try {
    await writeFile(path.join(root, "README.markdown"), "# Export\n");
    await mkdir(path.join(root, "_build"));
    await writeFile(path.join(root, "_build", "ignored.md"), "# Build\n");
    assert.deepEqual(await markdownFiles(root), [path.join(root, "README.markdown")]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("excludePrefixes skips matching directories on exact boundary in Git and walk modes", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-exclude-docs-"));
  try {
    await mkdir(path.join(root, "labs", "00-one"), { recursive: true });
    await mkdir(path.join(root, "labs-extra"), { recursive: true });
    await mkdir(path.join(root, "docs"), { recursive: true });
    await writeFile(path.join(root, "labs", "README.md"), "# Labs\n");
    await writeFile(path.join(root, "labs", "00-one", "guide.md"), "# Lab 00\n");
    await writeFile(path.join(root, "labs-extra", "keep.md"), "# Keep\n");
    await writeFile(path.join(root, "docs", "guide.md"), "# Guide\n");

    const expectedKept = [
      path.join(root, "docs", "guide.md"),
      path.join(root, "labs-extra", "keep.md"),
    ].sort((a, b) => a.localeCompare(b, "en"));

    // Exported directory-walk fallback
    assert.deepEqual(
      await markdownFiles(root, { excludePrefixes: ["labs/"] }),
      expectedKept
    );

    // Git-tracked mode
    const git = (...args) => execFileSync("git", ["-C", root, ...args]);
    git("init", "--quiet");
    git("add", ".");
    assert.deepEqual(
      await markdownFiles(root, { excludePrefixes: ["./labs/"] }),
      expectedKept
    );

    assert.throws(() => normalizePrefix(""), /invalid exclude prefix/u);
    assert.throws(() => normalizePrefix("../escape"), /invalid exclude prefix/u);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("changed mode returns modified and untracked Markdown files and supports baseRef", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-changed-docs-"));
  try {
    const git = (...args) =>
      execFileSync("git", ["-C", root, ...args], { env: gitEnv() });
    git("init", "--quiet", "-b", "main");
    await mkdir(path.join(root, "docs"), { recursive: true });
    await mkdir(path.join(root, "labs"), { recursive: true });
    await writeFile(path.join(root, "README.md"), "# Root\n");
    await writeFile(path.join(root, "docs", "a.md"), "# A\n");
    await writeFile(path.join(root, "labs", "lab.md"), "# Lab\n");
    git("add", ".");
    git("commit", "--quiet", "-m", "initial");

    // Clean tree: no changed files
    assert.deepEqual(await markdownFiles(root, { changed: true }), []);

    // Edit one tracked Markdown file and create one untracked Markdown file + non-md file
    await writeFile(path.join(root, "docs", "a.md"), "# A updated\n");
    await writeFile(path.join(root, "docs", "new.md"), "# New\n");
    await writeFile(path.join(root, "docs", "code.txt"), "not markdown\n");
    assert.deepEqual(
      await markdownFiles(root, { changed: true }),
      [
        path.join(root, "docs", "a.md"),
        path.join(root, "docs", "new.md"),
      ].sort((a, b) => a.localeCompare(b, "en"))
    );

    // Branch commit diff against baseRef ("main")
    git("checkout", "--quiet", "-b", "feature");
    git("add", "docs/a.md", "docs/new.md");
    git("commit", "--quiet", "-m", "docs edit");
    assert.deepEqual(await markdownFiles(root, { changed: true }), []);
    assert.deepEqual(
      await markdownFiles(root, { changed: true, baseRef: "main" }),
      [
        path.join(root, "docs", "a.md"),
        path.join(root, "docs", "new.md"),
      ].sort((a, b) => a.localeCompare(b, "en"))
    );
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("hasChangedFilesUnderPrefix detects untouched vs modified prefixes and fails closed outside Git", async () => {
  const nonGit = await mkdtemp(path.join(tmpdir(), "litai-nongit-prefix-"));
  try {
    assert.equal(await hasChangedFilesUnderPrefix(nonGit, "labs/"), true);
  } finally {
    await rm(nonGit, { recursive: true, force: true });
  }

  const root = await mkdtemp(path.join(tmpdir(), "litai-prefix-change-"));
  try {
    const git = (...args) =>
      execFileSync("git", ["-C", root, ...args], { env: gitEnv() });
    git("init", "--quiet", "-b", "main");
    await mkdir(path.join(root, "docs"), { recursive: true });
    await mkdir(path.join(root, "labs"), { recursive: true });
    await writeFile(path.join(root, "docs", "guide.md"), "# Guide\n");
    await writeFile(path.join(root, "labs", "lab.md"), "# Lab\n");
    git("add", ".");
    git("commit", "--quiet", "-m", "initial");

    git("checkout", "--quiet", "-b", "feature");
    await writeFile(path.join(root, "docs", "guide.md"), "# Guide v2\n");
    git("add", "docs/guide.md");
    git("commit", "--quiet", "-m", "edit docs only");

    assert.equal(await hasChangedFilesUnderPrefix(root, "labs/", { environment: {} }), false);
    assert.equal(await hasChangedFilesUnderPrefix(root, "docs/", { environment: {} }), true);

    // Unstaged edit under labs/ immediately marks labs/ changed
    await writeFile(path.join(root, "labs", "lab.md"), "# Lab v2\n");
    assert.equal(await hasChangedFilesUnderPrefix(root, "labs/", { environment: {} }), true);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
