#!/usr/bin/env node

import { createHash, randomBytes } from "node:crypto";
import { existsSync, statSync } from "node:fs";
import {
  mkdir,
  mkdtemp,
  readFile,
  realpath,
  rename,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import os, { tmpdir } from "node:os";
import path from "node:path";
import process from "node:process";
import { TextDecoder } from "node:util";
import { pathToFileURL } from "node:url";

import { renderMermaid } from "@mermaid-js/mermaid-cli";
import puppeteer from "puppeteer";
import {
  hasChangedFilesUnderPrefix,
  isMarkdownPath,
  markdownFiles,
  matchesAnyPrefix,
  normalizePrefix,
} from "./markdown-files.mjs";
import {
  conciseMermaidError,
  extractMermaidFences,
  sourceLineForMermaidError,
} from "./mermaid-fences.mjs";

const UTF8 = new TextDecoder("utf-8", { fatal: true });

export const CACHE_SCHEMA_VERSION = "literate-ai/mermaid-render-cache@1";

export const RENDER_OPTIONS = Object.freeze({
  outputFormat: "svg",
  backgroundColor: "white",
  deterministicIds: true,
  securityLevel: "strict",
  startOnLoad: false,
});

function sha256Hex(content) {
  return createHash("sha256").update(content).digest("hex");
}

function isTruthyEnv(value) {
  if (typeof value !== "string") {
    return false;
  }
  return ["1", "true", "yes"].includes(value.trim().toLowerCase());
}

export function defaultConcurrency() {
  const cpus =
    typeof os.availableParallelism === "function"
      ? os.availableParallelism()
      : os.cpus().length;
  return Math.max(1, Math.min(4, cpus || 1));
}

function parsePositiveInteger(rawValue, flagName) {
  const parsed = Number.parseInt(String(rawValue), 10);
  if (
    !Number.isSafeInteger(parsed) ||
    parsed < 1 ||
    String(parsed) !== String(rawValue).trim()
  ) {
    throw new Error(`${flagName} must be a positive integer, got: ${rawValue}`);
  }
  return parsed;
}

function isExistingDirectory(candidate) {
  try {
    return existsSync(candidate) && statSync(candidate).isDirectory();
  } catch {
    return false;
  }
}

export function parseArgs(
  argv,
  {
    defaultRoot = path.join(import.meta.dirname, "../../.."),
    environment = process.env,
  } = {}
) {
  let configuredRoot = null;
  let cacheDir = environment.LITAI_MERMAID_CACHE_DIR ?? null;
  let noCache = isTruthyEnv(environment.LITAI_MERMAID_NO_CACHE);
  let concurrency = environment.LITAI_MERMAID_CONCURRENCY
    ? parsePositiveInteger(
        environment.LITAI_MERMAID_CONCURRENCY,
        "LITAI_MERMAID_CONCURRENCY"
      )
    : defaultConcurrency();
  const excludePrefixes = [];
  const excludePrefixesIfUnchanged = [];
  const explicitFiles = [];
  let forceAll = isTruthyEnv(environment.LITAI_DOCS_CHECK_ALL);
  let changed = false;
  let baseRef = null;

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--") {
      continue;
    }
    if (arg === "--no-cache") {
      noCache = true;
      continue;
    }
    if (arg === "--all") {
      forceAll = true;
      continue;
    }
    if (arg === "--cache-dir") {
      const next = argv[index + 1];
      if (!next || next.startsWith("-")) {
        throw new Error("--cache-dir requires a directory argument");
      }
      cacheDir = next;
      index += 1;
      continue;
    }
    if (arg.startsWith("--cache-dir=")) {
      const value = arg.slice("--cache-dir=".length);
      if (!value) {
        throw new Error("--cache-dir requires a non-empty directory");
      }
      cacheDir = value;
      continue;
    }
    if (arg === "--concurrency") {
      const next = argv[index + 1];
      if (!next) {
        throw new Error("--concurrency requires a positive integer");
      }
      concurrency = parsePositiveInteger(next, "--concurrency");
      index += 1;
      continue;
    }
    if (arg.startsWith("--concurrency=")) {
      concurrency = parsePositiveInteger(
        arg.slice("--concurrency=".length),
        "--concurrency"
      );
      continue;
    }
    if (arg === "--exclude-prefix") {
      const next = argv[index + 1];
      if (!next || next.startsWith("-")) {
        throw new Error("--exclude-prefix requires a path prefix");
      }
      excludePrefixes.push(normalizePrefix(next));
      index += 1;
      continue;
    }
    if (arg.startsWith("--exclude-prefix=")) {
      excludePrefixes.push(normalizePrefix(arg.slice("--exclude-prefix=".length)));
      continue;
    }
    if (arg === "--exclude-prefix-if-unchanged") {
      const next = argv[index + 1];
      if (!next || next.startsWith("-")) {
        throw new Error("--exclude-prefix-if-unchanged requires a path prefix");
      }
      excludePrefixesIfUnchanged.push(normalizePrefix(next));
      index += 1;
      continue;
    }
    if (arg.startsWith("--exclude-prefix-if-unchanged=")) {
      excludePrefixesIfUnchanged.push(
        normalizePrefix(arg.slice("--exclude-prefix-if-unchanged=".length))
      );
      continue;
    }
    if (arg === "--file" || arg.startsWith("--file=")) {
      const filename =
        arg === "--file" ? argv[index + 1] : arg.slice("--file=".length);
      if (!filename || (arg === "--file" && filename.startsWith("-"))) {
        throw new Error("--file requires a Markdown path relative to the repository root");
      }
      explicitFiles.push(filename);
      if (arg === "--file") {
        index += 1;
      }
      continue;
    }
    if (arg === "--changed") {
      changed = true;
      const next = argv[index + 1];
      if (next && !next.startsWith("-")) {
        const remainingPositionals = argv
          .slice(index + 2)
          .filter((token, offset, remaining) =>
            !token.startsWith("-") && remaining[offset - 1] !== "--file"
          );
        if (
          configuredRoot !== null ||
          remainingPositionals.length > 0 ||
          !isExistingDirectory(next)
        ) {
          baseRef = next;
          index += 1;
        }
      }
      continue;
    }
    if (arg.startsWith("--changed=")) {
      changed = true;
      baseRef = arg.slice("--changed=".length) || null;
      continue;
    }
    if (arg.startsWith("-")) {
      throw new Error(`unknown option: ${arg}`);
    }
    if (configuredRoot !== null) {
      throw new Error(`unexpected positional argument: ${arg}`);
    }
    configuredRoot = arg;
  }

  const repositoryRoot = path.resolve(configuredRoot ?? defaultRoot);
  const resolvedCacheDir = cacheDir
    ? path.resolve(repositoryRoot, cacheDir)
    : path.join(repositoryRoot, "_build", "cache", "mermaid");

  return {
    repositoryRoot,
    cacheDir: resolvedCacheDir,
    noCache,
    concurrency,
    excludePrefixes: forceAll ? [] : excludePrefixes,
    excludePrefixesIfUnchanged: forceAll ? [] : excludePrefixesIfUnchanged,
    forceAll,
    changed: forceAll ? false : changed,
    baseRef: forceAll ? null : baseRef,
    explicitFiles: forceAll || explicitFiles.length === 0 ? null : explicitFiles,
  };
}

export async function computeToolFingerprint(
  toolDir = path.join(import.meta.dirname, "..")
) {
  const lockfilePath = path.join(toolDir, "package-lock.json");
  try {
    const lockBytes = await readFile(lockfilePath);
    return `lock:${sha256Hex(lockBytes)}`;
  } catch (error) {
    if (error.code !== "ENOENT") {
      throw error;
    }
  }
  const packageJsonPath = path.join(toolDir, "package.json");
  const packageBytes = await readFile(packageJsonPath);
  return `pkg:${sha256Hex(packageBytes)}`;
}

export function normalizeDiagramDefinition(definition) {
  return String(definition).replace(/\r\n|\r/g, "\n");
}

export function computeCacheKey({
  definition,
  toolFingerprint,
  renderOptions = RENDER_OPTIONS,
}) {
  const normalized = normalizeDiagramDefinition(definition);
  const definitionSha256 = sha256Hex(normalized);
  const payload = JSON.stringify({
    schema: CACHE_SCHEMA_VERSION,
    toolFingerprint,
    renderOptions,
    definitionSha256,
  });
  return {
    definitionSha256,
    cacheKey: sha256Hex(payload),
  };
}

export function cacheEntryPath(cacheDir, cacheKey) {
  return path.join(cacheDir, cacheKey.slice(0, 2), `${cacheKey}.json`);
}

export async function readCacheEntry(
  cacheDir,
  { cacheKey, toolFingerprint, definitionSha256 }
) {
  const entryPath = cacheEntryPath(cacheDir, cacheKey);
  try {
    const raw = await readFile(entryPath, "utf8");
    const entry = JSON.parse(raw);
    return (
      entry !== null &&
      typeof entry === "object" &&
      entry.schema === CACHE_SCHEMA_VERSION &&
      entry.key === cacheKey &&
      entry.status === "ok" &&
      entry.toolFingerprint === toolFingerprint &&
      entry.definitionSha256 === definitionSha256 &&
      typeof entry.svgSha256 === "string" &&
      /^[0-9a-f]{64}$/u.test(entry.svgSha256) &&
      Number.isInteger(entry.svgBytes) &&
      entry.svgBytes > 0
    );
  } catch {
    return false;
  }
}

export async function writeCacheEntry(
  cacheDir,
  { cacheKey, toolFingerprint, definitionSha256, svg }
) {
  const entryPath = cacheEntryPath(cacheDir, cacheKey);
  const entryDir = path.dirname(entryPath);
  await mkdir(entryDir, { recursive: true });
  const payload = `${JSON.stringify(
    {
      schema: CACHE_SCHEMA_VERSION,
      key: cacheKey,
      status: "ok",
      toolFingerprint,
      definitionSha256,
      svgSha256: sha256Hex(svg),
      svgBytes: svg.length,
    },
    null,
    2
  )}\n`;
  const tempPath = path.join(
    entryDir,
    `.${cacheKey}.${process.pid}.${randomBytes(6).toString("hex")}.tmp`
  );
  try {
    await writeFile(tempPath, payload, "utf8");
    await rename(tempPath, entryPath);
  } catch (error) {
    await rm(tempPath, { force: true }).catch(() => {});
    throw error;
  }
}

function sourceLabel(root, filename) {
  return path.relative(root, filename).split(path.sep).join("/");
}

async function selectExplicitMarkdownFiles(root, requestedFiles, excludePrefixes) {
  const canonicalRoot = await realpath(root);
  const files = new Set();
  for (const requested of requestedFiles) {
    const filename = path.resolve(root, requested);
    const relative = sourceLabel(root, filename);
    if (
      path.isAbsolute(requested) ||
      path.isAbsolute(relative) ||
      relative.startsWith("../") ||
      !isMarkdownPath(relative)
    ) {
      throw new Error(`--file must name a Markdown file within the repository: ${requested}`);
    }
    if (matchesAnyPrefix(relative, excludePrefixes)) {
      continue;
    }
    const canonicalFile = path.resolve(canonicalRoot, relative);
    if (await realpath(filename) !== canonicalFile || !(await stat(filename)).isFile()) {
      throw new Error(`--file must name a regular, non-symlink Markdown file: ${requested}`);
    }
    files.add(filename);
  }
  return [...files].sort((left, right) => left.localeCompare(right, "en"));
}

function isSvg(content) {
  const text = content.toString("utf-8");
  return /<svg(?:\s|>)/u.test(text) && /<\/svg>\s*$/u.test(text);
}

export function hostedUbuntuSandboxUnavailable(
  errors,
  { platform = process.platform, environment = process.env } = {}
) {
  return (
    platform === "linux" &&
    environment.GITHUB_ACTIONS === "true" &&
    environment.RUNNER_ENVIRONMENT === "github-hosted" &&
    errors.some((error) =>
      conciseMermaidError(error).includes("No usable sandbox")
    )
  );
}

async function launchBrowser() {
  try {
    return await puppeteer.launch({ headless: true });
  } catch (defaultError) {
    // A system Chrome is a portable fallback when Puppeteer's downloaded browser is
    // unavailable or has been evicted. `channel` performs Puppeteer's OS-specific
    // discovery and retains the same sandbox defaults.
    try {
      return await puppeteer.launch({ channel: "chrome", headless: true });
    } catch (channelError) {
      // GitHub's hosted Ubuntu image may disable unprivileged user namespaces and
      // provide no setuid Chromium sandbox. Retry without that unavailable layer
      // only in the explicitly identified ephemeral hosted runner; local and
      // self-hosted environments retain Puppeteer's sandbox defaults.
      const hostedUbuntuWithoutSandbox = hostedUbuntuSandboxUnavailable([
        defaultError,
        channelError,
      ]);
      if (hostedUbuntuWithoutSandbox) {
        return await puppeteer.launch({
          headless: true,
          args: ["--no-sandbox", "--disable-setuid-sandbox"],
        });
      }
      throw new Error(
        "Puppeteer could not launch its managed browser or the system Chrome channel: " +
          `${conciseMermaidError(defaultError)}; ` +
          conciseMermaidError(channelError),
        { cause: channelError }
      );
    }
  }
}

async function runWithBoundedConcurrency(items, concurrency, worker) {
  if (items.length === 0) {
    return;
  }
  const poolSize = Math.max(1, Math.min(concurrency, items.length));
  let cursor = 0;
  async function runWorker() {
    while (cursor < items.length) {
      const currentIndex = cursor;
      cursor += 1;
      await worker(items[currentIndex], currentIndex);
    }
  }
  await Promise.all(Array.from({ length: poolSize }, () => runWorker()));
}

export async function checkMermaid({
  repositoryRoot,
  cacheDir = path.join(repositoryRoot, "_build", "cache", "mermaid"),
  noCache = false,
  concurrency = defaultConcurrency(),
  excludePrefixes = [],
  excludePrefixesIfUnchanged = [],
  changed = false,
  baseRef = null,
  explicitFiles = null,
  environment = process.env,
  toolFingerprint = null,
  launchBrowserFn = launchBrowser,
  renderMermaidFn = renderMermaid,
  markdownFilesFn = markdownFiles,
  hasChangedFilesUnderPrefixFn = hasChangedFilesUnderPrefix,
  nowFn = () => performance.now(),
}) {
  const startedAt = nowFn();
  const rootMetadata = await stat(repositoryRoot);
  if (!rootMetadata.isDirectory()) {
    throw new Error(`documentation root is not a directory: ${repositoryRoot}`);
  }

  const effectiveExcludes = [...excludePrefixes];
  for (const prefix of excludePrefixesIfUnchanged) {
    if (effectiveExcludes.includes(prefix)) {
      continue;
    }
    const prefixChanged = await hasChangedFilesUnderPrefixFn(
      repositoryRoot,
      prefix,
      { baseRef, environment }
    );
    if (!prefixChanged) {
      effectiveExcludes.push(prefix);
    }
  }

  const scoped = changed || explicitFiles !== null;
  const files = explicitFiles !== null
    ? await selectExplicitMarkdownFiles(
        repositoryRoot,
        explicitFiles,
        effectiveExcludes.map(normalizePrefix)
      )
    : await markdownFilesFn(repositoryRoot, {
        excludePrefixes: effectiveExcludes,
        changed,
        baseRef,
      });

  const diagrams = [];
  for (const filename of files) {
    const label = sourceLabel(repositoryRoot, filename);
    let markdown;
    try {
      markdown = UTF8.decode(await readFile(filename));
    } catch (error) {
      throw new Error(`${label}:1: Markdown is not valid UTF-8`, { cause: error });
    }
    diagrams.push(...extractMermaidFences(markdown, label));
  }

  if (diagrams.length === 0 && !scoped) {
    throw new Error("documentation contains no Mermaid fenced diagrams");
  }

  const resolvedFingerprint =
    toolFingerprint ?? (await computeToolFingerprint());

  let cacheHits = 0;
  let deduplicatedCount = 0;
  let renderedCount = 0;
  let browserLaunched = false;

  // Build render work queue:
  // - When cache is enabled: check disk cache first, then deduplicate misses by cacheKey.
  // - When --no-cache: render every diagram occurrence freshly without touching disk cache.
  const workItems = [];
  if (noCache) {
    for (const [index, diagram] of diagrams.entries()) {
      const { definitionSha256, cacheKey } = computeCacheKey({
        definition: diagram.definition,
        toolFingerprint: resolvedFingerprint,
      });
      workItems.push({
        id: index + 1,
        cacheKey,
        definitionSha256,
        definition: diagram.definition,
        occurrences: [diagram],
      });
    }
  } else {
    const missesByKey = new Map();
    const checkedKeys = new Map();
    for (const diagram of diagrams) {
      const { definitionSha256, cacheKey } = computeCacheKey({
        definition: diagram.definition,
        toolFingerprint: resolvedFingerprint,
      });
      let isHit = checkedKeys.get(cacheKey);
      if (isHit === undefined) {
        isHit = await readCacheEntry(cacheDir, {
          cacheKey,
          toolFingerprint: resolvedFingerprint,
          definitionSha256,
        });
        checkedKeys.set(cacheKey, isHit);
      }
      if (isHit) {
        cacheHits += 1;
        continue;
      }
      const existing = missesByKey.get(cacheKey);
      if (existing) {
        existing.occurrences.push(diagram);
        deduplicatedCount += 1;
      } else {
        const item = {
          id: workItems.length + 1,
          cacheKey,
          definitionSha256,
          definition: diagram.definition,
          occurrences: [diagram],
        };
        missesByKey.set(cacheKey, item);
        workItems.push(item);
      }
    }
  }

  const failures = [];
  if (workItems.length > 0) {
    const temporaryRoot = await mkdtemp(
      path.join(tmpdir(), "literate-ai-mermaid-")
    );
    let browser;
    try {
      // Intentionally keep Puppeteer's sandbox defaults. One browser is shared
      // across bounded concurrent isolated pages; mermaid-cli opens and closes
      // a page per diagram.
      browser = await launchBrowserFn();
      browserLaunched = true;

      await runWithBoundedConcurrency(workItems, concurrency, async (item) => {
        const idSuffix = item.cacheKey.slice(0, 16);
        try {
          const rendered = await renderMermaidFn(
            browser,
            item.definition,
            RENDER_OPTIONS.outputFormat,
            {
              backgroundColor: RENDER_OPTIONS.backgroundColor,
              mermaidConfig: {
                deterministicIds: RENDER_OPTIONS.deterministicIds,
                deterministicIDSeed: `literate-ai-${idSuffix}`,
                securityLevel: RENDER_OPTIONS.securityLevel,
                startOnLoad: RENDER_OPTIONS.startOnLoad,
              },
              svgId: `literate-ai-diagram-${idSuffix}`,
            }
          );
          const svg = Buffer.from(rendered.data);
          const output = path.join(temporaryRoot, `diagram-${item.id}.svg`);
          await writeFile(output, svg);
          const persisted = await readFile(output);
          if (persisted.length === 0 || !isSvg(persisted)) {
            throw new Error("renderer did not produce a complete SVG document");
          }
          renderedCount += 1;
          if (!noCache) {
            await writeCacheEntry(cacheDir, {
              cacheKey: item.cacheKey,
              toolFingerprint: resolvedFingerprint,
              definitionSha256: item.definitionSha256,
              svg: persisted,
            });
          }
        } catch (error) {
          for (const diagram of item.occurrences) {
            failures.push(
              `${diagram.sourcePath}:${sourceLineForMermaidError(diagram, error)}: ` +
                `error: Mermaid render failed: ${conciseMermaidError(error)}`
            );
          }
        }
      });
    } finally {
      try {
        await browser?.close();
      } finally {
        await rm(temporaryRoot, { force: true, recursive: true });
      }
    }
  }

  if (failures.length > 0) {
    throw new Error(failures.join("\n"));
  }

  const elapsedMs = Math.max(0, Math.round(nowFn() - startedAt));
  const dedupNote =
    deduplicatedCount > 0 ? `, ${deduplicatedCount} deduplicated` : "";
  const scopeNote =
    effectiveExcludes.length > 0
      ? ` [excluded: ${effectiveExcludes.join(", ")}]`
      : scoped
        ? " [changed]"
        : "";
  const summaryLine =
    `Rendered ${diagrams.length} Mermaid diagram(s) from ${files.length} Markdown file(s) ` +
    `(${cacheHits} cached, ${renderedCount} rendered${dedupNote}, ${elapsedMs} ms)${scopeNote}.`;

  return {
    filesScanned: files.length,
    diagramsTotal: diagrams.length,
    cacheHits,
    renderedCount,
    deduplicatedCount,
    elapsedMs,
    browserLaunched,
    excludedPrefixes: effectiveExcludes,
    summaryLine,
  };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const result = await checkMermaid(options);
  console.log(result.summaryLine);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await main();
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    process.exitCode = 1;
  }
}
