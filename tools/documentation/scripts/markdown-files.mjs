import { execFile } from "node:child_process";
import { lstat, readdir } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

const execute = promisify(execFile);
const skipped = new Set([
  ".codegraph", ".git", ".mypy_cache", ".nox", ".pytest_cache",
  ".ruff_cache", ".tox", ".venv", ".worktrees", "__pycache__",
  "_build", "dist", "node_modules", "venv",
]);

function gitOptions(root) {
  return {
    cwd: root,
    encoding: "utf8",
    timeout: 10000,
    maxBuffer: 16 * 1024 * 1024,
  };
}

export function normalizePrefix(prefix) {
  if (typeof prefix !== "string") {
    throw new TypeError("exclude prefix must be a string");
  }
  let normalized = prefix.trim().replaceAll("\\", "/");
  while (normalized.startsWith("./")) {
    normalized = normalized.slice(2);
  }
  normalized = normalized.replace(/^\/+/u, "").replace(/\/+$/u, "");
  if (!normalized || normalized === "." || normalized.split("/").includes("..")) {
    throw new Error(`invalid exclude prefix: ${prefix}`);
  }
  return normalized;
}

export function matchesAnyPrefix(relativePosixPath, normalizedPrefixes) {
  if (normalizedPrefixes.length === 0) {
    return false;
  }
  return normalizedPrefixes.some(
    (prefix) =>
      relativePosixPath === prefix ||
      relativePosixPath.startsWith(`${prefix}/`)
  );
}

export function isMarkdownPath(relativePosixPath) {
  return [".md", ".markdown"].includes(
    path.extname(relativePosixPath).toLowerCase()
  );
}

function hasSkippedSegment(relativePosixPath) {
  return relativePosixPath
    .split("/")
    .some((segment) => skipped.has(segment));
}

async function resolveSafeFile(root, relativePosixPath) {
  const segments = relativePosixPath.split("/").filter(Boolean);
  if (segments.length === 0 || segments.includes("..")) {
    return null;
  }
  let current = root;
  let metadata;
  for (const segment of segments) {
    current = path.join(current, segment);
    try {
      metadata = await lstat(current);
    } catch (error) {
      if (error.code !== "ENOENT") {
        throw error;
      }
      metadata = undefined;
    }
    if (!metadata || metadata.isSymbolicLink()) {
      metadata = undefined;
      break;
    }
  }
  return metadata?.isFile() ? current : null;
}

async function isGitRepository(root) {
  try {
    await execute("git", ["rev-parse", "--show-toplevel"], gitOptions(root));
    return true;
  } catch (error) {
    if (
      error.code !== "ENOENT" &&
      !String(error.stderr).includes("not a git repository")
    ) {
      throw error;
    }
    return false;
  }
}

async function gitDiffAgainstRef(root, baseRef) {
  const options = gitOptions(root);
  let diffTarget = baseRef;
  try {
    const { stdout } = await execute(
      "git",
      ["merge-base", baseRef, "HEAD"],
      options
    );
    const mergeBase = stdout.trim();
    if (mergeBase) {
      diffTarget = mergeBase;
    }
  } catch {
    // Fall back to diffing directly against baseRef (e.g., commit SHA or tag).
  }
  try {
    const { stdout } = await execute(
      "git",
      ["diff", "--name-only", "--relative", "-z", diffTarget],
      options
    );
    return stdout.split("\0").filter(Boolean);
  } catch (error) {
    throw new Error(
      `unable to list changed files against base ref "${baseRef}": ${
        String(error.stderr || error.message).trim()
      }`,
      { cause: error }
    );
  }
}

async function changedMarkdownRelativePaths(root, baseRef) {
  const options = gitOptions(root);
  const candidates = new Set();

  if (baseRef) {
    for (const rel of await gitDiffAgainstRef(root, baseRef)) {
      candidates.add(rel);
    }
  } else {
    let hasHead = false;
    try {
      await execute("git", ["rev-parse", "--verify", "HEAD"], options);
      hasHead = true;
    } catch {
      hasHead = false;
    }
    const diffArgs = hasHead
      ? ["diff", "--name-only", "--relative", "-z", "HEAD"]
      : ["diff", "--name-only", "--relative", "--cached", "-z"];
    const { stdout } = await execute("git", diffArgs, options);
    for (const rel of stdout.split("\0").filter(Boolean)) {
      candidates.add(rel);
    }
  }

  const { stdout: untracked } = await execute(
    "git",
    [
      "ls-files",
      "--others",
      "--exclude-standard",
      "-z",
      "--",
      ":(icase)*.md",
      ":(icase)*.markdown",
    ],
    options
  );
  for (const rel of untracked.split("\0").filter(Boolean)) {
    candidates.add(rel);
  }

  return [...candidates];
}

/**
 * Return true when any file under `prefix` is modified locally or relative to
 * the branch base. Fails closed (returns true) when Git history or a base ref
 * cannot be verified so callers never skip checks on uncertain state.
 */
export async function hasChangedFilesUnderPrefix(
  root,
  prefix,
  { baseRef = null, environment = process.env } = {}
) {
  const normalized = normalizePrefix(prefix);
  const tracked = await isGitRepository(root);
  if (!tracked) {
    return true;
  }
  const options = gitOptions(root);

  try {
    const { stdout: statusOut } = await execute(
      "git",
      ["status", "--porcelain=v1", "-z", "--", normalized],
      options
    );
    if (statusOut.length > 0) {
      return true;
    }
  } catch {
    return true;
  }

  const ciBase = (environment.CI_BASE_SHA ?? "").trim();
  const ciHead = (environment.CI_HEAD_SHA ?? "").trim();
  if (!baseRef && ciBase && ciHead) {
    try {
      const { stdout } = await execute(
        "git",
        [
          "diff",
          "--name-only",
          "--relative",
          "-z",
          `${ciBase}...${ciHead}`,
          "--",
          normalized,
        ],
        options
      );
      return stdout.length > 0;
    } catch {
      return true;
    }
  }

  const candidateRefs = [];
  if (baseRef) {
    candidateRefs.push(baseRef);
  } else {
    const ghBase = (environment.GITHUB_BASE_REF ?? "").trim();
    if (ghBase) {
      candidateRefs.push(`origin/${ghBase}`);
    }
    candidateRefs.push("origin/main", "main");
  }

  for (const ref of candidateRefs) {
    try {
      const { stdout: mergeBaseOut } = await execute(
        "git",
        ["merge-base", "HEAD", ref],
        options
      );
      const mergeBase = mergeBaseOut.trim();
      if (!mergeBase) {
        continue;
      }
      const { stdout: diffOut } = await execute(
        "git",
        [
          "diff",
          "--name-only",
          "--relative",
          "-z",
          mergeBase,
          "HEAD",
          "--",
          normalized,
        ],
        options
      );
      return diffOut.length > 0;
    } catch {
      // Try next candidate ref.
    }
  }

  // Could not establish a trusted base ref: fail closed.
  return true;
}

export async function markdownFiles(
  root,
  { excludePrefixes = [], changed = false, baseRef = null } = {}
) {
  const normalizedExcludes = excludePrefixes.map(normalizePrefix);
  const tracked = await isGitRepository(root);

  if (changed) {
    if (!tracked) {
      throw new Error("--changed requires a Git repository");
    }
    const candidates = await changedMarkdownRelativePaths(root, baseRef);
    const files = [];
    for (const relative of candidates) {
      if (
        !isMarkdownPath(relative) ||
        hasSkippedSegment(relative) ||
        matchesAnyPrefix(relative, normalizedExcludes)
      ) {
        continue;
      }
      const resolved = await resolveSafeFile(root, relative);
      if (resolved !== null) {
        files.push(resolved);
      }
    }
    return files.sort((left, right) => left.localeCompare(right, "en"));
  }

  const files = [];
  if (tracked) {
    const { stdout } = await execute(
      "git",
      [
        "ls-files",
        "--cached",
        "-z",
        "--",
        ":(icase)*.md",
        ":(icase)*.markdown",
      ],
      gitOptions(root)
    );
    for (const relative of new Set(stdout.split("\0").filter(Boolean))) {
      if (matchesAnyPrefix(relative, normalizedExcludes)) {
        continue;
      }
      const resolved = await resolveSafeFile(root, relative);
      if (resolved !== null) {
        files.push(resolved);
      }
    }
  } else {
    async function visit(directory, relativeDirectory) {
      for (const entry of await readdir(directory, { withFileTypes: true })) {
        const relative = relativeDirectory
          ? `${relativeDirectory}/${entry.name}`
          : entry.name;
        const candidate = path.join(directory, entry.name);
        if (entry.isDirectory()) {
          if (
            !skipped.has(entry.name) &&
            !matchesAnyPrefix(relative, normalizedExcludes)
          ) {
            await visit(candidate, relative);
          }
        } else if (
          entry.isFile() &&
          isMarkdownPath(entry.name) &&
          !matchesAnyPrefix(relative, normalizedExcludes)
        ) {
          files.push(candidate);
        }
      }
    }
    await visit(root, "");
  }
  return files.sort((left, right) => left.localeCompare(right, "en"));
}
