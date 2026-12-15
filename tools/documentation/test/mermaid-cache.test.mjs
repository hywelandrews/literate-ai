import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";

import {
  CACHE_SCHEMA_VERSION,
  RENDER_OPTIONS,
  cacheEntryPath,
  checkMermaid,
  computeCacheKey,
  parseArgs,
} from "../scripts/check-mermaid.mjs";

function fakeSvg(definition) {
  return Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg"><desc>${definition.length}</desc></svg>`,
    "utf8"
  );
}

function createFakeRenderer({ failOn = null, delayMs = 0 } = {}) {
  let launches = 0;
  let closes = 0;
  let active = 0;
  let maxActive = 0;
  const renderedDefinitions = [];

  return {
    get launches() {
      return launches;
    },
    get closes() {
      return closes;
    },
    get maxActive() {
      return maxActive;
    },
    renderedDefinitions,
    async launchBrowserFn() {
      launches += 1;
      return {
        async close() {
          closes += 1;
        },
      };
    },
    async renderMermaidFn(_browser, definition) {
      active += 1;
      if (active > maxActive) {
        maxActive = active;
      }
      try {
        if (delayMs > 0) {
          await new Promise((resolve) => setTimeout(resolve, delayMs));
        }
        renderedDefinitions.push(definition);
        if (failOn && definition.includes(failOn)) {
          throw new Error("Parse error on line 2: invalid token");
        }
        return { data: fakeSvg(definition) };
      } finally {
        active -= 1;
      }
    },
  };
}

function gitEnv() {
  return {
    ...process.env,
    GIT_AUTHOR_NAME: "Test Author",
    GIT_AUTHOR_EMAIL: "test@example.invalid",
    GIT_COMMITTER_NAME: "Test Committer",
    GIT_COMMITTER_EMAIL: "test@example.invalid",
  };
}

test("cache hit skips Puppeteer browser launch completely and invalidates on edits or tool version change", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-mermaid-cache-"));
  const cacheDir = path.join(root, "_build", "cache", "mermaid");
  try {
    await writeFile(
      path.join(root, "a.md"),
      "# A\n\n```mermaid\nflowchart LR\n  A --> B\n```\n"
    );
    await writeFile(
      path.join(root, "b.md"),
      "# B\n\n```mermaid\nsequenceDiagram\n  Alice->>Bob: Hi\n```\n"
    );

    // 1. Cold run: launches browser once, renders both diagrams, writes cache entries.
    const cold = createFakeRenderer();
    const coldResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v1",
      launchBrowserFn: cold.launchBrowserFn,
      renderMermaidFn: cold.renderMermaidFn,
    });
    assert.equal(cold.launches, 1);
    assert.equal(cold.closes, 1);
    assert.equal(coldResult.browserLaunched, true);
    assert.equal(coldResult.filesScanned, 2);
    assert.equal(coldResult.diagramsTotal, 2);
    assert.equal(coldResult.cacheHits, 0);
    assert.equal(coldResult.renderedCount, 2);
    assert.match(
      coldResult.summaryLine,
      /Rendered 2 Mermaid diagram\(s\) from 2 Markdown file\(s\) \(0 cached, 2 rendered, \d+ ms\)\./u
    );

    // 2. Warm run: 100% cache hits -> ZERO Chromium/Puppeteer launch!
    const warm = createFakeRenderer();
    const warmResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v1",
      launchBrowserFn: warm.launchBrowserFn,
      renderMermaidFn: warm.renderMermaidFn,
    });
    assert.equal(warm.launches, 0);
    assert.equal(warm.renderedDefinitions.length, 0);
    assert.equal(warmResult.browserLaunched, false);
    assert.equal(warmResult.cacheHits, 2);
    assert.equal(warmResult.renderedCount, 0);
    assert.match(
      warmResult.summaryLine,
      /\(2 cached, 0 rendered, \d+ ms\)/u
    );

    // 3. Diagram edit invalidates ONLY the modified diagram.
    await writeFile(
      path.join(root, "a.md"),
      "# A\n\n```mermaid\nflowchart LR\n  A --> C\n```\n"
    );
    const edited = createFakeRenderer();
    const editedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v1",
      launchBrowserFn: edited.launchBrowserFn,
      renderMermaidFn: edited.renderMermaidFn,
    });
    assert.equal(edited.launches, 1);
    assert.equal(editedResult.cacheHits, 1);
    assert.equal(editedResult.renderedCount, 1);
    assert.deepEqual(edited.renderedDefinitions, ["flowchart LR\n  A --> C"]);

    // 4. Tool version / lockfile fingerprint change invalidates every entry.
    const upgraded = createFakeRenderer();
    const upgradedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v2",
      launchBrowserFn: upgraded.launchBrowserFn,
      renderMermaidFn: upgraded.renderMermaidFn,
    });
    assert.equal(upgraded.launches, 1);
    assert.equal(upgradedResult.cacheHits, 0);
    assert.equal(upgradedResult.renderedCount, 2);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("cache key incorporates schema, tool fingerprint, render options, and normalized source", () => {
  const base = computeCacheKey({
    definition: "flowchart LR\r\n  A --> B",
    toolFingerprint: "lock:abc",
    renderOptions: RENDER_OPTIONS,
  });
  const lf = computeCacheKey({
    definition: "flowchart LR\n  A --> B",
    toolFingerprint: "lock:abc",
    renderOptions: RENDER_OPTIONS,
  });
  assert.equal(base.cacheKey, lf.cacheKey);
  assert.equal(base.definitionSha256, lf.definitionSha256);

  const differentTool = computeCacheKey({
    definition: "flowchart LR\n  A --> B",
    toolFingerprint: "lock:def",
    renderOptions: RENDER_OPTIONS,
  });
  assert.notEqual(base.cacheKey, differentTool.cacheKey);

  const differentSecurity = computeCacheKey({
    definition: "flowchart LR\n  A --> B",
    toolFingerprint: "lock:abc",
    renderOptions: { ...RENDER_OPTIONS, securityLevel: "loose" },
  });
  assert.notEqual(base.cacheKey, differentSecurity.cacheKey);
});

test("--no-cache bypasses reads and writes, and corrupt cache entries fail closed and recover", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-mermaid-nocache-"));
  const cacheDir = path.join(root, "_build", "cache", "mermaid");
  try {
    const diagram = "flowchart TD\n  Start --> End";
    await writeFile(
      path.join(root, "doc.md"),
      `# Doc\n\n\`\`\`mermaid\n${diagram}\n\`\`\`\n`
    );

    // --no-cache does not write to cacheDir
    const uncached = createFakeRenderer();
    const uncachedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      noCache: true,
      toolFingerprint: "lock:v1",
      launchBrowserFn: uncached.launchBrowserFn,
      renderMermaidFn: uncached.renderMermaidFn,
    });
    assert.equal(uncached.launches, 1);
    assert.equal(uncachedResult.cacheHits, 0);
    assert.equal(uncachedResult.renderedCount, 1);

    // Populate cache normally
    const seed = createFakeRenderer();
    await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v1",
      launchBrowserFn: seed.launchBrowserFn,
      renderMermaidFn: seed.renderMermaidFn,
    });
    assert.equal(seed.launches, 1);

    // --no-cache ignores populated cache
    const bypassed = createFakeRenderer();
    const bypassedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      noCache: true,
      toolFingerprint: "lock:v1",
      launchBrowserFn: bypassed.launchBrowserFn,
      renderMermaidFn: bypassed.renderMermaidFn,
    });
    assert.equal(bypassed.launches, 1);
    assert.equal(bypassedResult.cacheHits, 0);
    assert.equal(bypassedResult.renderedCount, 1);

    // Corrupt cache entry is treated as a miss and atomically healed
    const { cacheKey } = computeCacheKey({
      definition: diagram,
      toolFingerprint: "lock:v1",
    });
    const entryPath = cacheEntryPath(cacheDir, cacheKey);
    await writeFile(entryPath, "{not valid json", "utf8");
    const healed = createFakeRenderer();
    const healedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      toolFingerprint: "lock:v1",
      launchBrowserFn: healed.launchBrowserFn,
      renderMermaidFn: healed.renderMermaidFn,
    });
    assert.equal(healed.launches, 1);
    assert.equal(healedResult.cacheHits, 0);
    assert.equal(healedResult.renderedCount, 1);
    const parsed = JSON.parse(await readFile(entryPath, "utf8"));
    assert.equal(parsed.schema, CACHE_SCHEMA_VERSION);
    assert.equal(parsed.status, "ok");
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("bounded concurrency caps active pages, deduplicates identical misses, and never caches failures", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-mermaid-pool-"));
  const cacheDir = path.join(root, "_build", "cache", "mermaid");
  try {
    const blocks = [
      "flowchart LR\n  A1 --> B1",
      "flowchart LR\n  A2 --> B2",
      "flowchart LR\n  A3 --> B3",
      "flowchart LR\n  A4 --> B4",
      "flowchart LR\n  A5 --> B5",
      "flowchart LR\n  A1 --> B1", // duplicate
    ];
    await writeFile(
      path.join(root, "many.md"),
      blocks.map((b) => `\`\`\`mermaid\n${b}\n\`\`\``).join("\n\n") + "\n"
    );

    const pooled = createFakeRenderer({ delayMs: 15 });
    const result = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      concurrency: 2,
      toolFingerprint: "lock:v1",
      launchBrowserFn: pooled.launchBrowserFn,
      renderMermaidFn: pooled.renderMermaidFn,
    });
    assert.equal(pooled.launches, 1);
    assert.equal(result.diagramsTotal, 6);
    assert.equal(result.renderedCount, 5);
    assert.equal(result.deduplicatedCount, 1);
    assert.ok(
      pooled.maxActive <= 2,
      `expected max concurrency <= 2, saw ${pooled.maxActive}`
    );

    // Failing diagram must not be cached and must report source line
    await writeFile(
      path.join(root, "bad.md"),
      "# Bad\n\n```mermaid\nflowchart LR\n  BROKEN\n```\n"
    );
    const failing = createFakeRenderer({ failOn: "BROKEN" });
    await assert.rejects(
      () =>
        checkMermaid({
          repositoryRoot: root,
          cacheDir,
          toolFingerprint: "lock:v1",
          launchBrowserFn: failing.launchBrowserFn,
          renderMermaidFn: failing.renderMermaidFn,
        }),
      /bad\.md:5: error: Mermaid render failed:/u
    );
    // Re-running still fails (was never cached)
    const failingAgain = createFakeRenderer({ failOn: "BROKEN" });
    await assert.rejects(
      () =>
        checkMermaid({
          repositoryRoot: root,
          cacheDir,
          toolFingerprint: "lock:v1",
          launchBrowserFn: failingAgain.launchBrowserFn,
          renderMermaidFn: failingAgain.renderMermaidFn,
        }),
      /bad\.md:5:/u
    );
    assert.equal(failingAgain.launches, 1);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("scoping supports --exclude-prefix, --exclude-prefix-if-unchanged, --changed, and --all", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-mermaid-scope-"));
  const cacheDir = path.join(root, "_build", "cache", "mermaid");
  try {
    const git = (...args) =>
      execFileSync("git", ["-C", root, ...args], { env: gitEnv() });
    git("init", "--quiet", "-b", "main");
    await mkdir(path.join(root, "docs"), { recursive: true });
    await mkdir(path.join(root, "labs"), { recursive: true });
    await writeFile(
      path.join(root, "docs", "core.md"),
      "```mermaid\nflowchart LR\n  Core --> Ready\n```\n"
    );
    await writeFile(
      path.join(root, "labs", "lab00.md"),
      "```mermaid\nflowchart LR\n  Lab --> Ready\n```\n"
    );
    git("add", ".");
    git("commit", "--quiet", "-m", "initial");

    // --exclude-prefix labs/ skips labs/
    const excluded = createFakeRenderer();
    const excludedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      excludePrefixes: ["labs"],
      toolFingerprint: "lock:v1",
      launchBrowserFn: excluded.launchBrowserFn,
      renderMermaidFn: excluded.renderMermaidFn,
    });
    assert.equal(excludedResult.filesScanned, 1);
    assert.equal(excludedResult.diagramsTotal, 1);
    assert.deepEqual(excludedResult.excludedPrefixes, ["labs"]);

    // --exclude-prefix-if-unchanged skips untouched labs/
    const unchangedLabs = createFakeRenderer();
    const unchangedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      excludePrefixesIfUnchanged: ["labs"],
      environment: {},
      toolFingerprint: "lock:v1",
      launchBrowserFn: unchangedLabs.launchBrowserFn,
      renderMermaidFn: unchangedLabs.renderMermaidFn,
    });
    assert.equal(unchangedResult.filesScanned, 1);
    assert.equal(unchangedLabs.launches, 0); // already cached from previous call!

    // Editing labs/ causes --exclude-prefix-if-unchanged to include labs/
    await writeFile(
      path.join(root, "labs", "lab00.md"),
      "```mermaid\nflowchart LR\n  Lab --> Updated\n```\n"
    );
    const modifiedLabs = createFakeRenderer();
    const modifiedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      excludePrefixesIfUnchanged: ["labs"],
      environment: {},
      toolFingerprint: "lock:v1",
      launchBrowserFn: modifiedLabs.launchBrowserFn,
      renderMermaidFn: modifiedLabs.renderMermaidFn,
    });
    assert.equal(modifiedResult.filesScanned, 2);
    assert.equal(modifiedResult.diagramsTotal, 2);
    assert.equal(modifiedResult.cacheHits, 1);
    assert.equal(modifiedResult.renderedCount, 1);

    // --changed inspects only the edited file
    const changedRun = createFakeRenderer();
    const changedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      changed: true,
      toolFingerprint: "lock:v1",
      launchBrowserFn: changedRun.launchBrowserFn,
      renderMermaidFn: changedRun.renderMermaidFn,
    });
    assert.equal(changedResult.filesScanned, 1);
    assert.equal(changedResult.diagramsTotal, 1);
    assert.equal(changedResult.cacheHits, 1);
    assert.equal(changedRun.launches, 0);

    // --changed with zero changed Markdown files succeeds without launching browser
    git("checkout", "--quiet", "--", "labs/lab00.md");
    const cleanChanged = createFakeRenderer();
    const cleanChangedResult = await checkMermaid({
      repositoryRoot: root,
      cacheDir,
      changed: true,
      toolFingerprint: "lock:v1",
      launchBrowserFn: cleanChanged.launchBrowserFn,
      renderMermaidFn: cleanChanged.renderMermaidFn,
    });
    assert.equal(cleanChangedResult.filesScanned, 0);
    assert.equal(cleanChangedResult.diagramsTotal, 0);
    assert.equal(cleanChanged.launches, 0);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("explicit files bypass Git discovery, reuse cache, and cannot narrow --all", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "litai-mermaid-files-"));
  try {
    await writeFile(
      path.join(root, "impacted.md"),
      "```mermaid\nflowchart LR\n  Impacted --> Ready\n```\n"
    );
    await writeFile(path.join(root, "without fences.md"), "# Notes\n");
    await writeFile(
      path.join(root, "unrelated.md"),
      "```mermaid\nflowchart LR\n  BROKEN\n```\n"
    );
    const argv = [
      "--changed", root, "--file", "impacted.md", "--file=without fences.md",
      "--file=./impacted.md",
    ];
    const options = parseArgs(argv, { environment: {} });
    assert.equal(options.repositoryRoot, root);
    assert.equal(options.baseRef, null);
    const renderer = createFakeRenderer({ failOn: "BROKEN" });
    const renderOptions = {
      toolFingerprint: "lock:v1",
      launchBrowserFn: renderer.launchBrowserFn,
      renderMermaidFn: renderer.renderMermaidFn,
    };
    const cold = await checkMermaid({ ...options, ...renderOptions });
    assert.equal(cold.filesScanned, 2);
    assert.equal(cold.diagramsTotal, 1);
    assert.equal(cold.renderedCount, 1);

    const warm = await checkMermaid({ ...options, ...renderOptions });
    assert.equal(warm.cacheHits, 1);
    assert.equal(warm.browserLaunched, false);

    const noFences = await checkMermaid({
      ...parseArgs([root, "--file=without fences.md"], { environment: {} }),
      ...renderOptions,
    });
    assert.equal(noFences.filesScanned, 1);
    assert.equal(noFences.diagramsTotal, 0);
    assert.equal(noFences.browserLaunched, false);

    await assert.rejects(
      checkMermaid({
        ...parseArgs([...argv, "--all"], { environment: {} }),
        ...renderOptions,
      }),
      /unrelated\.md:3: error: Mermaid render failed:/u
    );
    await assert.rejects(
      checkMermaid({ ...options, explicitFiles: ["../outside.md"], ...renderOptions }),
      /must name a Markdown file within the repository/u
    );
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("parseArgs supports CLI flags, environment overrides, and rejects unknown options", () => {
  const parsed = parseArgs(
    [
      "/tmp/repo",
      "--cache-dir",
      "custom-cache",
      "--concurrency",
      "3",
      "--exclude-prefix",
      "labs/",
      "--changed",
      "origin/main",
    ],
    { environment: {} }
  );
  assert.equal(parsed.repositoryRoot, path.resolve("/tmp/repo"));
  assert.equal(parsed.cacheDir, path.resolve("/tmp/repo", "custom-cache"));
  assert.equal(parsed.concurrency, 3);
  assert.deepEqual(parsed.excludePrefixes, ["labs"]);
  assert.equal(parsed.changed, true);
  assert.equal(parsed.baseRef, "origin/main");
  assert.equal(parsed.noCache, false);

  const envControlled = parseArgs(
    ["/tmp/repo", "--exclude-prefix", "labs/", "--changed", "--file=one.md"],
    {
      environment: {
        LITAI_MERMAID_NO_CACHE: "1",
        LITAI_MERMAID_CACHE_DIR: "/tmp/shared-cache",
        LITAI_DOCS_CHECK_ALL: "1",
      },
    }
  );
  assert.equal(envControlled.noCache, true);
  assert.equal(envControlled.cacheDir, path.resolve("/tmp/shared-cache"));
  assert.equal(envControlled.forceAll, true);
  assert.deepEqual(envControlled.excludePrefixes, []);
  assert.equal(envControlled.changed, false);
  assert.equal(envControlled.explicitFiles, null);

  assert.throws(() => parseArgs(["--file", "--all"], { environment: {} }), /--file requires/u);
  assert.throws(() => parseArgs(["--unknown-flag"], { environment: {} }), /unknown option/u);
  assert.throws(
    () => parseArgs(["--concurrency", "0"], { environment: {} }),
    /positive integer/u
  );
});
