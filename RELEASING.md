# Releasing InnoRouter

Validate the version and exact SHA before approving a public SwiftPM tag.
`release.yml` defaults to `publish=false` for manual candidate validation; see
[automation policy](Docs/automation-policy.md) for gates and activation boundaries.

Dispatch from main with `version`, full lowercase `commit_sha`, no `tag`, and
`publish=false`. Candidate Required validates all existing gates and exact-SHA
consumers, packaging versioned DocC/notes/checksums without creating a tag or
Release or publishing Pages. The commands below retain 7.0.0 as the historical example; use the intended new
version and candidate SHA for a future release. Do not recreate or move the
published 7.0.0 tag. A local identity check is:

```bash
python3 scripts/validate-release-candidate.py --version 7.0.0 --commit-sha <full-sha>
```

For a future release, first merge the release-preparation PR through
the normal protected PR flow. A successful check of a topic-branch commit does
not make that commit an exact-main candidate. Fetch main and pin its full SHA:

```bash
git fetch origin main
candidate_sha="$(git rev-parse origin/main^{commit})"
python3 scripts/validate-release-candidate.py --version 7.0.0 --commit-sha "$candidate_sha"
gh workflow run release.yml --ref main \
  -f version=7.0.0 -f commit_sha="$candidate_sha" -F publish=false
```

Leave `tag` unset. Confirm that no validation for the same version/SHA is already
running before dispatching, then retain its run URL, **Candidate Required** result,
versioned DocC, notes and checksums. This creates unpublished candidate artifacts;
it neither creates a tag nor publishes a Release or Pages. Keep physical-device,
minimum-OS, pilot, scorecard and historical native-issue qualification separate
from the automated result in the [7.0 checklist](Docs/7.0.0-release-checklist.md).

Once the owner approves the same version/SHA, the approved bare SemVer tag is
already public to SwiftPM. The existing tag event publishes the Swift Package,
versioned DocC documentation and GitHub Release. Never create a candidate tag
before approval.

## Release tag contract

Allowed tag format:

- `7.0.0`

Disallowed tag format:

- any tag with a leading `v`
- `release-7.0.0`

The release preflight accepts only numeric identifiers without leading zeroes,
resolves `refs/tags/<version>` exactly, and requires the tagged commit to be
reachable from `origin/main`. All build jobs then checkout that immutable
commit SHA rather than a caller-provided ref name.

### Pre-release tags

Release-candidate and beta channels use the
`<major>.<minor>.<patch>-<channel>.<n>` form:

- `6.0.0-rc.1` (release candidate)
- `6.1.0-beta.2` (beta)

Pre-release tags do **not** match the GA regex above. Publish them
from the same `release.yml` workflow **after owner approval of the version/SHA**
by creating and pushing the tag, then manually dispatching the workflow from main
with `tag=<pre-release-tag>`, `publish=true`, and `prerelease=true`:

```bash
git tag 6.0.0-rc.1
git push origin 6.0.0-rc.1
```

A pre-release tag push starts the lightweight preflight because the tag glob is
broad, but completes as a successful publication no-op after the exact tag and
event SHA are verified. The manual
pre-release path publishes a GitHub Release marked as pre-release and
a DocC subtree under `/InnoRouter/<tag>/`, but does **not** update
`/latest/`. Only a bare-semver GA tag advances `/latest/`.

GA, release-candidate, and beta DocC builds link source locations to their
exact tag. Preview builds link to the CI commit SHA (or the local `HEAD` SHA),
while other non-release labels fall back to `main`.

## SemVer commitment

InnoRouter follows [Semantic Versioning](https://semver.org/) within each major
line, including 7.x. The public commitment lives in
[`README.md`](README.md#oss-release-and-semver-contract); this section documents
the maintainer-side rules.

### What counts as a breaking change

Within an existing major line, treating any of the following as in-scope for
a *minor* release is a release-process bug:

- Removing or renaming a public symbol.
- Changing a public method signature so that an existing call site
  fails to compile (adding a non-defaulted parameter, tightening a
  generic constraint, changing the return type).
- Changing the documented runtime behavior of a public API in a way
  that flips the observable outcome for an existing correct caller.
- Raising the minimum supported Swift toolchain or platform floor.
- Adding a case to an existing public enum. SwiftPM clients compile
  InnoRouter from source without library evolution, so every public enum
  is exhaustive to them whether or not it is marked `@frozen`: a client
  `switch` without `default` stops compiling when a case appears.

Anything in that list requires the next major: the 6.x changes below belong to
`7.0.0`, and later breaking changes to published 7.x belong to 8.0. The
`Baselines/PublicAPI` symbol-graph baseline gate is the
machine-checked half of this contract; reviewer judgment is the
other half (behavior changes that don't show up in the symbol
graph still count).

### What is safe in a minor release

- Adding new defaulted parameters to a public method.
- Adding new public types, methods, or properties, including a new
  public enum. Model a value set that must grow within a major release
  as a struct with static members instead, so a later addition does not
  break exhaustive client switches.
- Tightening internal/private types.
- Behavior changes that fix a bug whose previous behavior was
  documented as incorrect (call this out in CHANGELOG `[Fixed]`).
- Doc-only changes.

Before the PR54 groundwork this list allowed new cases on a non-`@frozen` public enum.
That was wrong for a source package, and 6.1.0 shipped under it: its three
new `RouterSnapshotError` cases (`invalidByteLimit`, `encodedDataTooLarge`,
`payloadTooLarge`) break a client's exhaustive `switch` over that error.
Removing them again would break 6.1.0 clients a second time, so they stay,
and the PR54 carry-forward changelog records the source impact.

7.1.0 makes one deliberate exception for a security fix. Deep-link origins now
match byte for byte after folding ASCII case only, and the `@Router` origin
arguments are validated the same way, so an entry containing the Kelvin sign,
which 7.0 accepted as if it were the letter `k`, is now error
`InnoRouterMacro.E019`. For `@Router` origin declarations no other character
changes the result, and the fix is to write `k`. Runtime matching changed more
widely, as a behavior change rather than a source incompatibility: a non-ASCII
character in an allow-list entry, such as `ä`, no longer matches its other
case, as the `Security` changelog entry states. An exception like this needs
all three: a security reason, input that no correct caller depends on, and a
`Security` changelog entry that names the affected declarations and their
replacement.

### Toolchain pin

`xcode-version` in `.github/workflows/principle-gates.yml`,
`.github/workflows/platforms.yml`, `.github/workflows/release.yml`,
`.github/workflows/docs-ci.yml`, `.github/workflows/coverage.yml`, and
`.github/workflows/performance-smoke.yml`, and `.github/workflows/sanitizers.yml`
is pinned to a specific
Xcode release rather than a floating Xcode channel so CI, release tags, DocC
publishing, and performance smoke validation all exercise the same
toolchain family. The `swift-floor` workflow and the forward `xcode-27` job
described below are the two deliberate exceptions. **When cutting a new
release, audit and optionally bump that pin everywhere** — see the release
checklist below.

`swift-tools-version: 6.2` is the package floor. The `swift-floor` workflow
builds the package and runs its tests with Xcode 26.3 (Swift 6.2.4) on
`macos-15`, and compiles the library products with it for every other supported
platform, on pull requests that change what the package build compiles and on
manual dispatch. It is not a required check; see
[Minimum-toolchain lane](Docs/automation-policy.md#minimum-toolchain-lane).
Every other lane runs 6.3.3 or newer. The macro target admits
`swift-syntax` `"603.0.2"..<"605.0.0"`, the 603 and 604 lines, and every
release workflow runs on `macos-26` with Xcode 26.6, whose host compiler
reports Swift 6.3.3. The committed root and consumer locks use 604.0.0 together. The platform workspace resolves like a new consumer, which takes the
newest admitted line. Raising the Swift floor again belongs in a major release
note.

The `xcode-27` job in `principle-gates.yml` is a forward lane, not a release
pin. It runs on GitHub's preview `xcode-27` image with Xcode 27 / Swift 6.4,
runs the package tests against the committed resolution, checks the 603.0.2 macro floor, and re-resolves the
newest admitted `swift-syntax`, runs both macro suites against it, and builds
the macro-first consumer the way an Xcode app does. Raise the `swift-syntax`
upper bound only after that job passes on the new line.

#### Toolchain pin matrix

| Lever | Current value | Source of truth | Notes |
| --- | --- | --- | --- |
| GitHub Actions runner | **macos-26** | `runs-on` in every workflow under `.github/workflows/` that builds with the pinned Xcode | The runner image must provide the pinned Xcode version. |
| Minimum Xcode for releasing | **26.6** | `xcode-version` in every workflow under `.github/workflows/` except `swift-floor.yml`; the forward `xcode-27` job uses its image's default | Bumping requires updating every workflow file in the same commit. |
| Bundled Swift host compiler | Swift 6.3.3 (with Xcode 26.6) | `swift --version` on the pinned Xcode | Must be at least the package's supported Swift floor. |
| Package supported Swift floor | **Swift 6.2** | `swift-tools-version` line in `Package.swift` | Raising belongs in a major release. |
| Minimum-toolchain lane | `macos-15` runner, Xcode **26.3** (Swift 6.2.4) | `swift-floor.yml` | Builds and tests for macOS, then compiles the library products for the iOS, tvOS, watchOS and visionOS simulators and Mac Catalyst. Fails when its compiler is not the declared floor, so change both in the same commit. Its visionOS probe names the visionOS floor itself, so change that with the platform floor. Not a required check; the release checklist asks for a green run. |
| `swift-syntax` constraint | `"603.0.2"..<"605.0.0"` (603.x and 604.x) | `Package.swift` macro plugin dependency | Raising the upper bound requires both macro suites on the new line; the `xcode-27` job runs them on the newest admitted version. |
| Forward toolchain lane | `xcode-27` runner, Xcode **27.0** | `xcode-27` job in `principle-gates.yml` | Preview image, bumped independently of the release pin. It does not replace the pinned release gates. |
| Apple platform floor | iOS 18 / iPadOS 18 / macOS 15 / tvOS 18 / watchOS 11 / visionOS 2 | `platforms` block in `Package.swift` | Raising belongs in a major release. |
| Macro host availability | macOS only (SwiftSyntax host plugin) | `Tests/InnoRouterMacrosTests`, `Tests/InnoRouterMacrosBehaviorTests` | Macro expansion is exercised by the macOS test jobs. |
| Source lint tools | ripgrep **16.0.0**, SwiftFormat **0.64.8**, SwiftLint **0.65.1** | `TOOLS` in `scripts/install-lint-tools.py` | Exact upstream release assets, each checked against its SHA-256 before use. Every workflow job that runs a gate script installs them through that script, so the runner image's own copies never lint. Dependabot does not track them: bump one in its own PR, digests included. |

To bump the Xcode pin, confirm that the matching runner image provides it,
then change `runs-on` and `xcode-version` in every compiling workflow file
in a single commit, leaving the `swift-floor` and `macos-15-runtime` workflows
and the forward `xcode-27` job on their own images. `macos-15-runtime` installs
the release compiler from swift.org, so set its `SWIFT_RELEASE` to the Swift
version of the new Xcode in the same commit.
Regenerate the public-API baseline with the same toolchain
(`Baselines/PublicAPI` is symbol-graph–sensitive), and rerun
`./scripts/principle-gates.sh` locally before tagging.

## Changelog cut

Every user-visible change lands directly in `CHANGELOG.md` under
`## Unreleased`. Before creating a release tag:

1. Move the current `Unreleased` categories and entries under a new
   `## <version> - <YYYY-MM-DD>` heading.
2. Recreate `## Unreleased` above it for the next development cycle.
3. Review breaking entries for an explicit migration and commit the cut before
   tagging. Historical release sections are immutable after publication except
   for factual corrections.

A prepared dated section is not publication. Keep README/checklist publication
status explicitly pending until an owner-approved tag and publication complete.
Confirm the final release date before that approval; unpublished preparation
notes may still be corrected through the normal PR process. After publication of
a GA release newer than the bundled skill's supported range, move the skill's
support record and fixture pin to the new tag in its own PR, with fresh evidence
from `skills/innorouter/scripts/validate_consumer.py` recorded in
`skills/validation.md`. In the same PR, update the supported line, range and
release in the prose of `skills/README.md`, `skills/innorouter/SKILL.md`,
`skills/innorouter/agents/openai.yaml` and
`skills/innorouter/references/testing-compatibility.md`. No check compares that
prose with `skills/innorouter/references/support.json`. A pre-release moves
none of these: the skill's support excludes pre-releases.

The release preflight reads `CHANGELOG.md` from the tag commit itself. A GA tag
is accepted only when `Unreleased` contains no remaining release entries and
the version being published is the first release section below it. A
pre-release keeps its non-empty notes under `Unreleased`; its final GA section
must not already exist.

## What a release publishes

A release tag triggers:

1. code and documentation gates
2. versioned DocC build
3. `/latest/` DocC refresh
4. GitHub Pages deployment
5. GitHub Release creation

The library release and the documentation release are the same event.

For a publication-control failure after a tag exists, preserve that immutable
tag. Fix workflow-only configuration on `main`, then manually dispatch
`release.yml` from `main` with the existing `tag`, `publish=true`, and `prerelease=false` for GA.
The preflight resolves the tag again; all package builds still use its exact
commit, not the workflow-control commit. Only the lint-tool installer comes from
the workflow-control commit: 7.1.0 and older commits have no
`scripts/install-lint-tools.py`, so the build job checks out
`github.workflow_sha` into `.build/release-control` and runs the installer from
there. `scripts/tests/test_lint_tools.py` rejects a release installer run from
the release checkout. Reusable workflow concurrency groups
must have distinct static prefixes because `github.workflow` is the caller's
name in that context. The source lint gate checks this contract.

## Pages structure

Published documentation lives at:

- `https://innosquadcorp.github.io/InnoRouter/`
- `https://innosquadcorp.github.io/InnoRouter/latest/`
- `https://innosquadcorp.github.io/InnoRouter/<version>/`

Each release version keeps its own documentation subtree. `latest` advances only
to an equal or newer GA version; rebuilding an older GA preserves the existing
alias, and pre-releases never update it.

## Required local checks

Run these before tagging:

```bash
swift test --jobs 2 --no-parallel
./scripts/principle-gates.sh
./scripts/principle-gates.sh --platforms=all
./scripts/build-docc-site.sh --version preview --skip-latest
./NativeSceneSmoke/script/build_and_run.sh
```

If you regenerate `Baselines/PublicAPI`, do it with the same pinned
toolchain used in CI. The symbol-graph baseline gate is intentionally
toolchain-sensitive. The local `--platforms=all` probe is compile-only;
it does not execute platform tests. The platform evidence for the release
commit is its candidate run of `release.yml` (`publish=false`): confirm that
`Apple platform gates / Platforms Required` and **Candidate Required** are
green there. Main's own `CI` run for that commit may show the platforms gate
as skipped, because main does not repeat a gate that the merged pull request
already passed on the identical tree (see
[verified-tree reuse](Docs/automation-policy.md#verified-tree-reuse-on-main)).
The publication run invokes the same reusable gate again before it publishes
anything.

The native scene probe requires a logged-in macOS GUI session. It exercises
real SwiftUI window closure/restoration through allow, reject, and cancellation,
and records separate per-run logs. Its success does not stand in for iPadOS
window, visionOS immersive, accessibility, or physical-device checks.
Run the independent iPadOS and visionOS probes against explicitly selected
booted simulators using `NativeSceneSmoke/script/run_simulator.sh`; see the
[native consumer guide](NativeSceneSmoke/README.md). Retain their separate
allow/reject/cancel evidence before marking the native scene release gate done.
The same project also provides `RouterInspectorProbe` with a simulator UI test
for generated preview, explicit execution/cancellation, redacted export,
independent recording controls, and filtered selection. The reusable `platforms`
workflow runs this on iPadOS with the pinned toolchain, checks that a test really
executed, and preserves screenshot/hierarchy attachments in the result bundle.
The Catalyst runtime job runs the same platform test sources in the dedicated
`RouterCatalystPlatformTests` app host, because mounted window lifetimes require
an application context unavailable in the hostless SwiftPM runner.

## CI and CD responsibilities

### CI

`ci.yml`

- runs on pull requests, pushes to `main` and `develop`, the merge queue and
  manual dispatch, and owns the required `CI Required` verdict
- calls the workflows below for pushes; on `main` it leaves out a gate that the
  merged pull request already passed on the identical tree (see the
  [automation policy](Docs/automation-policy.md#verified-tree-reuse-on-main))

`principle-gates.yml`

- runs on pull requests, and through `ci.yml` on pushes to `main` and `develop`
- validates runtime tests, smoke builds, fail-fast behavior, and documentation gates

`docs-ci.yml`

- runs on pull requests, and through `ci.yml` on pushes to `main` and `develop`
- builds a preview DocC site with `--version preview`
- uploads the generated static site as an artifact

`platforms.yml`

- compiles the three published products: `InnoRouter`,
  `InnoRouterInspector`, and `InnoRouterTesting` across all supported Apple
  platforms
- compiles the one-product macro-first consumer fixture on every platform
- executes tvOS, watchOS, and visionOS Simulator tests
- rejects zero-test and partial-discovery runs with minimum pass counts
- executes the Inspector iPadOS UI regression and retains its xcresult evidence

### CD

`release.yml`

- runs on bare-semver tag pushes for GA releases
- supports manual `workflow_dispatch` with `tag` and `prerelease=true`
  for `rc` / `beta` pre-releases
- verifies the exact tag, triggering event SHA, `main` ancestry, and tagged
  changelog before starting the macOS build jobs
- serializes all release runs in one publishing queue so two tags cannot deploy
  from the same stale `gh-pages` snapshot
- rebuilds and revalidates the package
- invokes the reusable Apple platform gate and blocks publishing until it passes
- builds versioned DocC output
- requires a valid checkout of the existing `gh-pages` site and fails closed if
  it cannot preserve older released documentation
- merges new docs with existing released docs
- updates `/latest/` only when the GA is not older than the highest published GA
- deploys GitHub Pages
- publishes a GitHub Release named `InnoRouter <version>`

## Documentation source of truth

The repository uses `README + DocC` together.

- `README.md`: overview, quick start, release and CI entry points
- umbrella DocC: canonical API documentation and the major migration guide
- `AGENTS.md` / `CLAUDE.md`: maintainer and agent quick reference
- `Docs/v6-functional-strategy.md`: product and architecture decisions
- `Docs/functional-expansion-spec.md`: requirements and acceptance evidence

Patch and minor releases do not require a separate migration guide. Every
major release must publish one task-oriented migration guide, link it from all
localized READMEs, and keep the exhaustive symbol-level record in the
versioned changelog.

## Release checklist

- The release `Run Principle Gates` step receives `RELEASE_VERSION` and
  `RELEASE_CHANNEL`. Its identity check compares the candidate with the runtime
  and both installation READMEs, then applies the GA or prerelease notes policy.
- GA publication resolves the expected InnoSquadCorp/InnoRouter repository at
  the exact release version and checks its resolved commit against preflight
  before publishing documentation or the GitHub Release.
- `CHANGELOG.md` has been cut from `Unreleased` to the release version/date,
  and a new `## Unreleased` section exists above it.
- A major release links one consolidated migration guide from every localized
  README and from its GitHub Release notes.
- The `gh-pages` branch contains a root `index.html`; release publication fails
  closed rather than replacing an unavailable site snapshot.
- Public APIs match current README and DocC examples.
- All `.md` files use bare semver tags, not `v`-prefixed tags.
- `Examples/` still match current human-facing API usage.
- `ExamplesSmoke/` still compile and cover the same surface.
- All `.docc` catalogs build locally.
- The release commit's candidate run of `release.yml` (`publish=false`) has a
  green `Apple platform gates / Platforms Required`. Main's `CI` run for that
  commit may show the platforms gate as skipped by verified-tree reuse. The
  local `./scripts/principle-gates.sh --platforms=all` probe is compile-only.
- The `swift-floor` lane is green on the release candidate itself before the
  tag: the head SHA of its run is the candidate SHA. Neither main's `CI` nor
  `release.yml` runs it, so dispatch it on a ref whose head is the candidate,
  which is `main` right after the release-prep merge:
  `gh workflow run swift-floor.yml --ref main`. The release-prep pull request
  also starts the lane by changing `InnoRouterVersion.swift`, but that run tests
  a topic-branch merge and does not stand in for the candidate's. The lane is
  not a required check: only the Dependabot coordinator waits for it, on
  Dependabot's own pull requests, so nothing in the release flow waits for it or
  fails without it.
- Macro, canonical store, deep-link, testing, and inspector docs reflect current symbols.
- Release notes links point to the current README, RELEASING guide, and DocC portal.
- `xcode-version` in `principle-gates.yml`, `platforms.yml`,
  `release.yml`, `docs-ci.yml`, `coverage.yml`, and `performance-smoke.yml` is
  current, and `sanitizers.yml` uses the same pin — bump to the current release Xcode at release time
  if it has drifted, and re-run `principle-gates.sh` locally with
  the same toolchain.
- Macro tests (`Tests/InnoRouterMacrosTests`,
  `Tests/InnoRouterMacrosBehaviorTests`) execute on macOS (host) only
  — confirm the macOS test jobs execute them. Per-platform compile probes do
  not replace host-side macro expansion tests.

## GitHub Pages note

The workflow publishes the generated site to GitHub Pages and also keeps the rendered output mirrored in the `gh-pages` branch so versioned documentation can be preserved between releases.
