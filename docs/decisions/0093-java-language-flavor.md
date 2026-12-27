# ADR 0093: Java as a First-Class Language Flavor, Phased from Dependency-Free JDK to Declarative Maven

- Status: Proposed
- Date: 2026-12-27
- Decision owners: literate-ai maintainers
- Roadmap: n/a until accepted (ADR 0006)
- Tracking issue: [#778](https://github.com/jordanhubbard/literate-ai/issues/778)
- Governance: [ADR 0006](0006-significant-feature-request-governance.md),
  [ADR 0084](0084-tiered-on-demand-qualification.md)

The key words MUST, MUST NOT, SHOULD and MAY are normative.

## 1. Decision (proposed)

Add `flavor://literate-ai/lang-java` on the `implementation.language-ecosystem`
axis, delivered in two phases:

1. **Portable Java (this ADR authorizes).** A dependency-free application built
   with only the selected JDK's `javac` and `jar`, run with that JDK's `java`.
2. **Maven ecosystem (this ADR scopes; a later reviewed change implements).** A
   separate `build-maven` Flavor with the same custody model as `build-mix`.

Gradle, Kotlin, other JVM languages, GraalVM `native-image`, `jlink` runtime
images and frameworks (Spring, Quarkus, Micronaut) are out of scope.

## 2. Context

The language axis has nine Flavors: C++, Elixir, Go, JavaScript, Python, Rust,
Swift, TypeScript and Zig. Java is a common enterprise back-end language, and
`source_to_specification/inventory.py` already classifies `.java` sources, but
nothing can generate, build or qualify them.

Elixir shows how this usually goes. `ELIXIR-001` shipped a dependency-free
profile as a roadmap item without an ADR (27 files). Mix, Hex and dependency
custody followed. Elixir now touches 57 files under `src/` and 43 test modules.
Java has the same split and more open choices, so this ADR settles them first.

Choices with more than one defensible answer:

| Question | Options |
| --- | --- |
| JSON | The JDK has no JSON API; the portable profile needs JSON in and out |
| Build | `javac`/`jar` only; Maven; Gradle |
| JDK | Minimum release; which distribution; how the binary is pinned |
| Artifact | Class tree; executable jar; `jlink` image; native image |
| Scope | Java only, or the JVM family (Kotlin, Scala, Groovy) |

## 3. Phase 1: portable Java

### 3.1 Flavor shape

| Field | Decision |
| --- | --- |
| Canonical name | `lang-java` |
| Display name | `Portable Java on the JDK` |
| Primary axis | `implementation.language-ecosystem` |
| Target value | `java` |
| Provided capability | `implementation.language.java` |
| Applicable capabilities | `application.portable-json`, `sample.portable-app` |
| Conflicts | every other `lang-*` Flavor; each of those also adds `lang-java` |
| Toolchain constraint | `toolchain.json`: `java`, minimum 17.0.3 (§3.3) |
| Generation skill | `skills/specification-to-source/java-portable-application/SKILL.md` |
| Inverse skill | `skills/source-to-specification/language-java/SKILL.md` |

### 3.2 Normative behavior

The application:

- MUST provide `source/Main.java`. Helpers MAY live in packages beneath
  `source/`. Code MUST use only `java.*` modules shipped in the JDK;
- MUST read one complete UTF-8 JSON arguments array from `String[] args` and
  print one deterministic JSON result followed by a newline;
- MUST parse and emit JSON with a small generated codec beneath `source/`. That
  codec MUST reject duplicate keys, invalid UTF-16 surrogates and non-finite
  numbers, and MUST emit keys in a stable order. It MUST NOT use
  reflection-based serialization or an undeclared library;
- MUST implement `--litai-test` and `--litai-smoke` before product argument
  parsing, with native tests beneath `source/tests/`, and MUST NOT read the
  generated test manifest;
- MUST NOT read system properties, environment variables or the locale for
  behavior. It MUST set `Locale.ROOT` and UTF-8 explicitly where formatting or
  I/O depends on them.

The Standard command profile mirrors Elixir's shape:

| Field | Value |
| --- | --- |
| `source_entrypoint` | `source/Main.java` |
| `generated_test_entrypoint` | `source/tests/LitaiTest.java` |
| `build_strategy` | `java-jar`: `javac --release <N> -encoding UTF-8 -Werror -Xlint:all`, then `jar --create --main-class` |
| `artifact_layout` | single file |
| `artifact_entrypoint` | `app.jar`, run as `java -jar app.jar` |
| `runtime_strategy` | `java` |
| `media_type` | `application/java-archive` |

Build and run requirements:

- **Reproducible jars.** The build MUST pass a fixed `--date` to `jar`, so the
  same JDK and source give identical bytes.
- **Fail closed.** Any compile error or warning refuses publication.
- **No ambient JDK.** Make and Bazel actions MUST call the selected JDK's
  `javac`, `jar` and `java` through `LITAI_LANGUAGE_TOOL` (or a sibling
  binding), never the first `java` on `PATH` or `JAVA_HOME`.
- **Pinned identity.** Host-toolchain observation MUST bind the JDK's bytes,
  vendor, `java.version` and `java.vendor.version` together. A vendor change is
  a toolchain change.
- **Inert runtime.** The runtime MUST be launched as `java -jar` with
  `JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS` and `CLASSPATH`
  removed from its environment. Product arguments pass as argv, never through
  a shell, on every host OS.

### 3.3 Minimum JDK: the lowest LTS that meets these requirements

The minimum is the JDK 17 LTS, at the first update with `jar --date`. Generated
source and `javac --release` target 17. Newer JDKs may build and run it.

- `jar --date` arrived in JDK 19 (JDK-8276766), and Adoptium reports a backport
  to the 17u line. Third-party sources put it at 17.0.3; implementation MUST
  confirm the exact update before pinning it.
- JDK 11 lacks `jar --date`, and JDK 8 also lacks `javac --release`. Neither
  can produce reproducible jars without a custom normalizer.
- Raising the minimum to 21 or 25 later is a reviewed Flavor change, not an
  ADR change.

### 3.4 JDK vendor: OpenJDK

Host prerequisite plans and remediation text MUST recommend an OpenJDK 17 build
from the host's package manager, for example Debian `openjdk-17-jdk`, Homebrew
`openjdk@17` or FreeBSD `openjdk17`. Pinning still records the actual
`java.vendor`, so a project can explicitly pin another OpenJDK-based
distribution. The framework MUST NOT silently accept a different vendor.

Library Components (an importable public package plus a locked import surface)
follow the Elixir library requirement shape, but this ADR defers them. Phase 1
covers executable applications only.

## 4. Phase 2: declarative Maven (scoped, not authorized)

A later change MAY add `build-maven` on the `build.system` axis. The reasons for
choosing Maven, and the boundaries any proposal must keep, are recorded now:

- **Maven over Gradle.** `pom.xml` is declarative XML. The framework can read
  and check it as bounded data without running project code. This is the stance
  ADR 0014 and `build-mix` take: reject executable manifests. Gradle build
  scripts are Groovy or Kotlin programs, so Gradle needs its own ADR.
- **Data-only POMs.** Generated POMs MUST NOT declare plugins outside a reviewed
  allowlist, `<repositories>` other than the pinned mirror, or profiles that run
  on host properties. Every resolved artifact MUST be checked against its
  source-BOM entry and checksum before compilation.
- **Same custody as Mix.** Authorization, revocation and retained-runtime
  custody MUST match the `build-mix` requirements. A shaded or "fat" jar MUST
  keep an SBOM of every embedded artifact.

## 5. Qualification and acceptance

Under ADR 0084, `lang-java` is a Tier 2 ecosystem pack, triggered by its Flavor,
skills, builder and tests. Phase 1 is accepted when:

1. Catalog, `litai flavor add`, `litai init --flavor` and installed-wheel tests
   ship the Flavor, both skills and the project-template copies.
2. A generated portable sample passes build, generated tests and independent
   acceptance from the retained jar after the generation workspace is removed, on
   Linux, macOS and Windows.
3. Two builds of the same source with the same JDK give an identical jar digest.
4. A wrong-vendor or older JDK, a compile warning, an ambient `JAVA_TOOL_OPTIONS`
   and a shell-sensitive JSON argument each fail closed or stay inert, with a
   test for each.
5. The two new skills pass the pinned SkillEvaluator gate, and existing language
   behavior is unchanged.

## 6. Open questions for review

- **Q1. Generated codec or vendored library?** Should a vendored, pinned,
  reviewed JSON library be allowed as a source asset (ADR 0086) instead of a
  per-Component generated codec?

## 7. Alternatives considered

- **Kotlin or "JVM languages" as one Flavor.** Rejected. Kotlin has its own
  compiler, standard library and conventions. It can be a separate `lang-kotlin`
  Flavor later.
- **Maven from day one.** Rejected for Phase 1. Dependency custody is most of
  the cost, as `build-mix` showed. A portable profile delivers value and proves
  the JDK pinning first.
- **Gradle first.** Rejected. Executable build scripts conflict with inert
  manifest admission (§4).
- **Run source directly (`java Main.java`, JEP 330/458).** Rejected as the
  artifact. It recompiles on every run and changes runtime identity. It also
  needs JDK 22 or later for multi-file programs. Building a jar keeps
  build-time verification.
- **A minimum of JDK 8 or 11.** Rejected. Neither has `jar --date`, so
  reproducible jars would need a custom normalizer (§3.3).
- **A minimum of JDK 21 or 25.** Rejected for now. Both narrow host support
  without a Phase 1 need; 25's compact source files are convenient but not
  required.
- **GraalVM `native-image` or `jlink`.** Deferred. Both are toolchain or
  packaging choices to model on those axes, as ADR 0014 did for `zig cc`. They
  do not belong in the language Flavor.

## 8. Consequences

Java becomes the tenth language ecosystem. Every existing `lang-*` Flavor and
its project-template copy gains one conflict entry, and Tier 2 CI gains a JDK
pack. Pinning by vendor and version is stricter than common Java practice, and
some users will have to install a specific JDK. That is intentional. The JSON
codec in Phase 1 adds generated code to every Java Component until Q1 or Phase 2
supplies a reviewed dependency. Accepting this ADR does not authorize Maven,
Gradle, Kotlin or library Components.
