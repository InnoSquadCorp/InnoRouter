# CI, release candidates, dependencies, and public operations

This repository-local policy adapts InnoDI PR #44's immutable head
`356589ef82ef36d1bfd645169cb1762a7a483e56` (merged as
`4ae50bc58fd19bd10ea673244699fcfd30b79f68`) to InnoRouter's existing gates.
It does not change the runtime API, MIT license, security support, or contact promises.
The trusted automatic-merge coordinator is adapted from InnoDI PR #47's reviewed
immutable head `3df084278f16b99ac7acf5ea09d6bfc7227f4c80`. Router's validation
inventory, transition evidence and main DocC artifact behavior remain local.

## Validation contract

`CI` always creates **CI Plan** and **CI Required** on PR opened, synchronize,
reopened, label/unlabel and ready events, main/develop pushes, manual validation,
and merge queue `checks_requested`. There are no workflow-level path filters.
The exact Git merge-base diff uses NUL-delimited name/status output, includes
both rename/copy paths and deleted paths, and fails on missing anchors or malformed
input. Unknown paths, root manifests/locks, shared scripts and empty diffs select
all gates. Main, manual, merge queue, `release-validation`, and API-identified
Dependabot PRs always select every gate. Missing labels do not weaken bot validation.
The one exception is a main merge whose exact tree its pull request already
validated; see [Verified-tree reuse on main](#verified-tree-reuse-on-main).

| Changed path on an ordinary PR | Selected checks (policy always runs) |
| --- | --- |
| README, ordinary Markdown, Docs | Documentation consistency and compiled code blocks |
| DocC catalogs, `.spi.yml`, DocC builder | Documentation contracts and DocC site |
| Dependabot, issue/PR templates, LICENSE, SECURITY | Public operations and policy |
| `.coderabbit.yaml`, `skills/innorouter/references/support.json` | Policy only: no other gate reads the review-bot configuration, and the support record's only reader in CI is the policy job's consumer-output test |
| Sources runtime/SwiftUI/Inspector/macros, Plugins, Tests, Examples, ExamplesSmoke | Every gate, including every original protected platform/UI/restoration/coverage/sanitizer/performance/migration check |
| ConsumerSmoke, NativeSceneSmoke | Principle gates, all platform/Inspector/native scene checks, exact-SHA external consumer |
| Historical MigrationSmoke | Existing 5.2.1/current migration comparison |
| Individual reusable workflow | Its affected gates; principle workflow also selects docs/DocC |
| CI/release orchestration, common scripts, manifest/lock, unknown | Every gate |

The result evaluator declares every dependency exactly once. Selected jobs must
succeed; only explicitly unselected jobs may skip. Missing/unknown results,
failure, cancellation, malformed plans and unexpected skips fail closed.
`always()` preserves the aggregate after failed or skipped dependencies.
Platforms Required and Sanitizers Required require every matrix; matrices retain
`fail-fast: false` with no `continue-on-error`. PR code runs with read-only
contents access and non-persisted checkout credentials. OIDC exists only in the
main-push Codecov upload job, which consumes the validated coverage artifact.
No PR or candidate publishes Pages, a tag/Release, or performance history.

## Minimum-toolchain lane

`swift-floor.yml` builds the package and runs its tests with Swift 6.2.4 (Xcode
26.3), the `swift-tools-version` floor. The gates above build with Swift 6.3.3
or newer and cannot see code that only a newer compiler accepts. The lane fails
if the selected compiler is not the minor version that `Package.swift` declares.

That build and those tests compile for macOS alone. The same job then compiles
`InnoRouterDeveloperToolsSmoke` and `InnoRouterMacroFirstSmoke`, the two
consumer targets that the platforms gate also builds, for the iOS, tvOS, watchOS
and visionOS simulators and for Mac Catalyst. Between them the two depend on all
three library products, so code inside `#if os(iOS)`, `os(tvOS)`, `os(watchOS)`,
`os(visionOS)` or `canImport(UIKit)` meets the floor compiler too. These probes
only compile: `swift build --triple` with a platform's SDK links and runs
nothing, and needs no simulator runtime. Platform tests run with the release
compiler alone, in the platforms gate. A failed macOS test does not skip the
probes, and a failed macOS build does. SwiftPM 6.2 needs extra compiler flags
for visionOS and Mac Catalyst; the workflow explains them where it passes them.

It is not a gate. It is in neither the ruleset nor the validation inventory,
**CI Required** does not read it, and main does not run it. It runs on pull
requests that change `Package.swift`, `Package.resolved`, `Sources`, `Tests`,
`Examples`, `ExamplesSmoke` or the workflow itself, Markdown excepted, and on
manual dispatch, which tests the branch or tag it is dispatched on. The path
filter is safe because no required check depends on it. A schedule would spend
macOS runners on unchanged source and report a break only after its merge.

Because it is not a gate, a person's merge does not wait for it, and neither
does GitHub's auto-merge. The automatic-merge coordinator does wait for it on a
Dependabot PR, as the next paragraph says. A release asks for it by hand: the
[release checklist](../RELEASING.md#release-checklist) wants a green run whose
head SHA is the release candidate's, from a manual dispatch, before the tag. A
run on the release-prep pull request does not stand in for it.

The automatic-merge coordinator requires every additional check on a Dependabot
PR to succeed, so a Dependabot PR that starts this lane also waits for it. The
lane does not wake the coordinator: if it finishes after `CI`, the hourly
schedule picks the PR up. Merged-PR cleanup cancels a run that is still
unfinished after its PR merges.

## Verified-tree reuse on main

A squash merge onto an unchanged base gives main the tree that the pull
request's test merge already had. Main does not run a gate again when the latest
validation of that pull request passed it on that exact tree. Without proof,
every gate runs as before.

Pushes to main and `develop` run their gates through `CI` alone, in both rollout
states. The seven original workflows have no `push` trigger, and `CI` calls the
same reusable implementations, so a gate can be left out before it starts. Pull
requests still run the original workflows until the aggregate is activated.

**CI Plan** looks the proof up with a read-only token
(`scripts/ci_verified_tree.py`) and writes the outcome, or the reason for
running every gate, to the run summary. **CI Required** proves it again from
the API before it accepts any skip. The proof holds only if all of the
following do:

- The event is a push of exactly one commit to main, or the coordinator's
  recovery dispatch naming the merged pull request. A plain manual dispatch and
  the merge queue always run every gate; dispatch `CI` on main to validate the
  current commit in full whatever its pull request proved.
- The commit has one parent and was introduced by exactly one merged pull
  request from this repository, whose recorded base is that parent.
- Every `CI` run of the pull request's head names that pull request and that
  base in its title, and each real validation's test merge has the parents
  `[base, head]` and the tree of the main commit.
- The latest real validation succeeded in its latest attempt. The run's own
  workflow references name that test merge, and its jobs, required steps and
  checks are the complete expected inventory, attributed to GitHub Actions.
- While pull requests still run the original workflows, the latest run of each
  for that head succeeded with its complete job, step and check inventory and
  was created together with a bound validation run. Those runs name no merge
  commit, so one from any other event proves nothing.
- Every job counted as evidence finished at most 24 hours before the lookup,
  the same bound as a metadata recheck.

| Gate on main | Reused when |
| --- | --- |
| Policy | Never |
| Coverage and its Codecov upload | Never |
| Exact-SHA external consumer | Never: its subject is the main commit, which no pull request run could name |
| Documentation contracts | The validation ran it |
| Principle gates, DocC, sanitizers, performance, migration | The original workflow passed, or the validation ran the gate itself |
| Platforms | As the row above. Once the aggregate is active, only for a `release-validation` or Dependabot pull request: product-scoped builds may narrow an ordinary pull request's platform builds, and the API does not record whether they did |

Missing, ambiguous, stale or changed evidence means no reuse. A base that moved
after the validation, a merge commit or rebase merge, a fork, a second pull
request or a manual run on the same head, a failed or unfinished latest run, an
API error and a lookup that runs out of time all leave main with its full
validation. If the evidence changes between the plan and **CI Required**, for
example through a rerun, **CI Required** fails; rerun every job so that the plan
is made again.

Both reads end before the job that runs them reaches its limit, because a job
cancelled at its limit records no plan or no verdict at all. The lookup gets two
of CI Plan's five minutes; past that, every gate runs. **CI Required** gets five
of its ten minutes on main for the repeated proof; past that, it fails as it does
for changed evidence. Each budget covers the whole proof, a response that
arrives slowly or not at all included: the proof runs in a thread of its own,
and the step stops waiting for it when the budget is spent.

A reused gate produces nothing on main. The DocC preview, performance report and
test evidence of that tree are the artifacts of the pull request's runs.

The 7.1.0 release-preparation merge (`27f39be5`) spent 267 macOS runner-minutes
on a tree its pull request had passed two to six hours earlier. With reuse, the
same merge runs policy, coverage and the exact-SHA consumer: about 7 macOS
runner-minutes.

Main's gates are jobs of one `CI` run, so a newer push to main cancels them
together with the superseded run, as the activated aggregate does for every
event. Until now the original workflows kept running for a superseded commit
whose **CI Required** had already been cancelled.

## Protected-check rollout without duplicate builds

The baseline main ruleset `19074564` has strict required checks from GitHub
Actions integration `15368`, no bypass actors, and the following 24 contexts.
Classic branch protection returned 404; that does not replace the ruleset.
No repository settings are changed by this PR.

| Existing required context | New CI equivalent |
| --- | --- |
| lint | CI core / lint |
| changelog-sync | CI core / changelog-sync |
| release-contract | CI core / release-contract |
| gates | CI core / gates |
| docc | CI docc / docc |
| coverage | CI coverage / coverage (portable 85%, comprehensive 83%) |
| migration | CI migration / migration (historical 5.2.1 fixture retained) |
| smoke | CI performance / smoke (macro + canonical runtime) |
| address sanitizer | CI sanitizers / address sanitizer + Sanitizers Required |
| thread sanitizer | CI sanitizers / thread sanitizer + Sanitizers Required |
| test Inspector UI (iPadOS) | CI platforms / test Inspector UI (iPadOS) + Platforms Required |
| build iOS | CI platforms / build iOS + Platforms Required |
| build iPadOS | CI platforms / build iPadOS + Platforms Required |
| build Mac-Catalyst | CI platforms / build Mac-Catalyst + Platforms Required |
| build macOS | CI platforms / build macOS + Platforms Required |
| build tvOS | CI platforms / build tvOS + Platforms Required |
| build watchOS | CI platforms / build watchOS + Platforms Required |
| build visionOS | CI platforms / build visionOS + Platforms Required |
| test iOS | CI platforms / test iOS + Platforms Required |
| test iPadOS | CI platforms / test iPadOS + Platforms Required |
| test Mac-Catalyst | CI platforms / test Mac-Catalyst + Platforms Required |
| test tvOS | CI platforms / test tvOS + Platforms Required |
| test watchOS | CI platforms / test watchOS + Platforms Required |
| test visionOS | CI platforms / test visionOS + Platforms Required |

All 24 are transitively required by **CI Required** for source, plugin, general
test/example changes and every exhaustive event. Only explicitly scoped DocC
catalogs within Sources use the documentation plan. General Tests/Examples have
no narrowed fixture allowlist: their cross-platform effects are not proven to be
isolated. Selective documentation/operations/individual workflow plans save work
without weakening ordinary source PR guarantees. New policy, compiled docs and
exact remote SHA proof add coverage. Six runtime lanes
retain their execution-count checks (10 iOS, 10 iPadOS, 10 Catalyst, 12 tvOS,
6 watchOS, 10 visionOS), zero skips/expected failures, native scene closure on
iPadOS/visionOS and Inspector interaction assertions. Confirm the numbers against
the actual workflow matrix when changing tests; do not lower a floor to pass CI.

Until `INNOROUTER_CI_AGGREGATE=true`, standalone workflows keep their current
names and execution for pull requests. Pushes to main and `develop` already run
the same reusable implementations through `CI`
([Verified-tree reuse on main](#verified-tree-reuse-on-main)). CI Required uses read-only API access to reuse their latest
successful original workflow runs at the exact PR head, verifies PR/base/test-merge
identity before and after, and reads all jobs of the latest run attempt and verifies GitHub Actions app, suite, head/merge and job/check association. It
rejects stale, missing, duplicate, failed, cancelled or unexpectedly skipped
children. This avoids a second set of heavy Swift/platform/sanitizer runs.
New caller jobs use distinct `CI …` names, so transition skips do not shadow
original required contexts. Policy/docs/exact-SHA consumer checks are additional. Ordinary documentation PRs
still pay the legacy full cost in this transition; selection is not fully active.

Owner-approved activation order:

1. Add **CI Required**, integration `15368`, to the existing strict main ruleset
   while preserving all 24 contexts, deletion/non-fast-forward rules and no bypass.
2. Verify the exact full PR head, original 24 checks and new aggregate succeeded;
   review this equivalence table and the negative tests.
3. After the owner merges the reviewed implementation into main, set repository Actions variable `INNOROUTER_CI_AGGREGATE` to `true`. Existing
   standalone jobs become explicit skips while the new CI calls the same reusable
   implementations. The new required aggregate now enforces selected/exhaustive
   gates; GitHub accepts skipped legacy contexts, so it must be required first.
4. Rerun a full validation at the same reviewed head in active mode. Verify actual
   context names/IDs and every platform child, then retire the old 24 required
   contexts, keeping strict **CI Required** and the trusted bot gate. Remove the
   remaining standalone `pull_request` triggers in a follow-up PR after this
   proof; their `push` triggers are already gone.

Repository variables and ruleset writes require separate approval. Never enable
the variable before CI Required protection. Roll back by setting the variable
false; standalone full gates resume. Do not remove strict or app-bound protection.
A prior standalone success alone is not active-mode proof. Neither is a recovery
dispatch, which may take gates from the merged pull request's validation:
`scripts/rollout-ci-aggregate.py` accepts only a plain manual dispatch. Existing open PRs
must incorporate the new base before the new required workflow can be available.

## Release candidates and publication

Dispatch `release.yml` **from main** with `version=<bare SemVer>`,
`commit_sha=<40 lowercase hexadecimal characters>`, `publish=false` (default),
and no `tag`. The commit must be reachable from main and match the runtime,
README installation versions and GA/prerelease changelog phase. The local
`scripts/validate-release-candidate.py --version … --commit-sha …` checks
identity without network access or creating a tag.

Candidate validation runs every existing platform/Inspector, coverage, sanitizer,
performance, migration and principle gate, plus a clean remote exact-SHA macro
consumer. It packages versioned DocC, notes and checksums as Actions artifacts.
Candidate source links use the SHA, `/latest/` stays excluded, and **Candidate
Required** must succeed. No tag, draft Release, public Release or Pages write
is possible with `publish=false`.

A tag is already public to SwiftPM before GitHub Release publication. Obtain owner
approval for the version and exact SHA **before creating/pushing the tag**.
After approval, the existing immutable tag path remains authoritative: tag-push
GA publication and explicitly dispatched `tag=…`, `publish=true` recovery retain
exact-ref/event-SHA/main-ancestry checks, GA exact-tag consumer resolution,
RC/GA channel policy, existing-site preservation, latest/versioned docs and
serialized publication. Pre-release tag pushes remain publication no-ops;
manual pre-release publication also requires `publish=true` and `prerelease=true`.
No candidate code creates a tag. Tag/release/deployment execution is outside the
implementation authorization. Preserve an existing tag during retries; never
move/recreate it to recover publication.

## Dependabot and automatic merge

| Ecosystem | Asia/Seoul schedule | Version PR limit | Prefix | Group |
| --- | --- | --- | --- | --- |
| Actions | Monday 09:00 | 5 | chore(ci) | actions-minor-patch, minor/patch |
| Swift | Monday 09:30 | 3 | chore(deps) | swift-minor-patch, minor/patch |

Swift tracks root and ConsumerSmoke manifests plus the manifest-free
`/NativeSceneSmoke/NativeSceneSmoke.xcodeproj` scope. Official Swift fetching
returns early when `Package.swift` exists; `/NativeSceneSmoke` therefore misses
the nested Xcode lock. The selected project scope discovers `project.xcworkspace`
and its live `Package.resolved`. The inventory guard verifies all three live
locks are fetched, using the official [Swift fetcher](https://github.com/dependabot/dependabot-core/blob/main/swift/lib/dependabot/swift/file_fetcher.rb)
and [updater](https://github.com/dependabot/dependabot-core/blob/main/swift/lib/dependabot/swift/file_updater.rb)
mode contract. Historical
MigrationSmoke/Before and After, generated/scratch packages and negative fixtures
are deliberately excluded. Actions remain full SHA-pinned. The lint tools CI
installs are pinned by exact version and SHA-256 in `scripts/install-lint-tools.py`;
Dependabot does not track them, so they change only in a reviewed PR. SwiftSyntax uses the
normalized `github.com/swiftlang/swift-syntax` pattern and is excluded from the
minor/patch group; every major and SwiftSyntax update remains its own PR but is
eligible for automatic merge after exhaustive verification. The reviewed Swift
config uses no unsupported development prefix, dependency-type or toolchain key.
Root SwiftSyntax constraint and all live locks must agree; a partial toolchain
update fails the public-operations guard. Migration locks retain historical pins.
Dependabot's separate scope proposals do not establish that a toolchain update
will update every companion in one PR. If root/consumer/Xcode proposals are
partial, they stay blocked until a reviewed companion update aligns them in the
same PR. No privileged bot job edits those files or resolves PR dependencies.
Adding the Xcode fetch scope fixes discovery; it is not a claim that a real
cross-scope SwiftSyntax update has already been observed end to end.

Configured labels are `dependencies`, `github-actions`, `swift` and
`release-validation` (Swift). None existed in the read-only baseline. GitHub
ignores missing custom labels; separate label creation is required. Bot exhaustive
validation relies on the API author, not those labels. Version PR limits do not
limit security-update PRs. Existing security alert/settings behavior is preserved.

The automatic-merge coordinator and its activation contract must remain API-only
trusted default-branch code. It must identify `dependabot[bot]`, same-repository
head, main base, open/non-draft status, exact current head and test-merge/base,
latest attempts and all expected checks. Human PRs, fork/wrong-base/draft PRs,
review blocks, unresolved threads, conflict/stale base, partial/pending/failed
checks and uncertain API results cannot merge. Native auto-merge must retain
strict app-bound protection and head-CAS. See the coordinator's implementation
and negative tests for the exact required contexts. At baseline
`allow_auto_merge=false`; activation and trusted gate protection remain owner
settings decisions. No PAT/App credential is created. The implementation PR
itself is never an automatic merge target.

`dependabot-auto-merge.yml` checks out only `refs/heads/main`'s
`scripts` directory with persisted credentials disabled. It executes Python's
standard library and GitHub APIs; it never executes PR code, dependencies,
caches or artifacts. `workflow_run` is a wake-up only. The coordinator verifies
workflow path/ID, PR event/linkage, repository ID, author login/type/immutable ID
`49699333`, latest run/attempt, complete paginated jobs/checks/statuses, app
`15368`, check suite and job URLs, and required validation steps. It distinguishes
PR head checks from the current test-merge SHA and rejects head/base/attempt races.
The Router adapter freezes both the 24 original gates and their active reusable
counterparts. Major/SwiftSyntax updates use the same exhaustive proof.
Every mutating job requires main ref, the exact repository/default workflow ref
and successful inspection, including the post-merge `always()` job. The CLI
rechecks the same trusted context before mutations. Non-main/stale branch
dispatch and failed/skipped inspection are rejected by actual condition tests.

The coordinator has no `pull_request_target` trigger. Since 2026-12-02 GitHub
blocks that event on public repositories unless an Actions policy allows it,
and each blocked run still leaves a check suite that ends `startup_failure`.
GitHub files the API-created Ready check under the head's oldest Actions
suite. PRs whose Ready check sat in such a suite stayed blocked with every
required check green, first seen on PR #86. Wake-ups therefore come only from
trusted default-branch events. `workflow_run` covers CI's `pull_request` runs
(opened, synchronize, reopened, edited, labeled, unlabeled) and the
permissionless notice workflow (reviews, ready for review and convert to
draft). `push` to main, the hourly schedule and manual dispatch
re-read every open PR against main. They cover fork PRs, whose runs list no
PR, and bot merges whose own events the job token suppresses. The Ready check
now usually lands in a native validation workflow's suite, where the
validators already separate it.

The notice workflow has no `pull_request_review_comment` trigger either.
GitHub leaves that event's suites out of the PR's checks. On 2026-12-15, on
the heads of PRs #57 to #106, none of the 23 check runs in such suites was in
the PR's check rollup, while every run in `pull_request` and
`pull_request_review` suites was. On PR #105, CodeRabbit edited its inline
comments seconds after a push, before CI's suites existed. A comment-edit
notice run's suite was the oldest, so it held the Ready check, and the PR
stayed blocked with every required check green. A review notice run can still
come first and hold Ready, but the PR counts its suite. A new inline comment,
a reply included, belongs to a submitted review, so `pull_request_review`
still wakes the coordinator. An edit changes nothing the coordinator reads.
Deleting a comment can only shrink or remove its thread, so it never adds a
block; CI runs, `push` and the hourly schedule pick it up. `targets()` accepts
only the notice's own events, and a script test keeps every workflow off
`pull_request_review_comment` and `pull_request_target`.

The permission boundary is explicit: inspection uses contents/actions/checks/PR
read; the human eligibility check adds checks write only; bot coordination uses
contents/checks/PR write and actions read; a separate post-merge job uses actions
write with contents/PR read. Bot coordination uses native
`enablePullRequestAutoMerge(expectedHeadOid: …)` and never a direct merge API.
**Dependabot Merge Ready** is explicitly confirmed as completed/failure before
each bot proof and remains failed until current full proof succeeds. Reusing a
completed check does not assume that omitting its conclusion reopens it. This
failure barrier also invalidates an earlier success before native enable;
it is required separately from CI inputs to avoid a circular gate. Human PRs
receive an eligibility success without enabling auto-merge, preserving their
existing manual CI/review policy. No additional required review count is added.
For verified Dependabot PRs, optional reviewer and team requests (including
optional CODEOWNERS notifications) do not independently block auto-merge. The
requests and CODEOWNERS file remain unchanged. Actual `CHANGES_REQUESTED` and
`PENDING` reviews, unresolved threads, native required approvals/CODEOWNER
requirements and all CI/provenance checks still block. Manually re-requesting
an optional review is therefore a notification, not an automation pause.
Failed proof or Ready write invalidates readiness and independently cancels any
verified bot's outstanding native request. An unconfirmed initial check creation
never causes a second POST; uncertain updates are read back before acceptance.
When a rerun of the workflow run whose suite holds Ready completes, GitHub
adds a copy with the same external ID to that suite. Copies in one suite are
one logical check: each is verified before any update, and every update
covers all of them. An unconfirmed copy is reported only after every copy
has been attempted once. A duplicate in any other suite still fails closed.
Cancellation failure is surfaced instead of claiming the request was stopped.
The coordinator's own transport jobs, including unexpanded matrix skips, are
not CI evidence. They are separated only after API verification of the active
coordinator workflow ID/path, same-repository PR-target event, PR/head linkage,
run/attempt, Actions app, check suite, job/check URL and exact job name. An
unexpanded matrix must be an empty terminal skip. Other failed, skipped or
pending checks continue to block; display names alone never grant an exception.
Only heads created before the PR-target trigger was removed carry these jobs.
The one other exception is CodeRabbit: GitHub App 347564 posts a check named
"CodeRabbit" on every PR and finishes it skipped on Dependabot PRs ("bot user
not eligible for review"). Only that app with that exact name may finish
skipped, judged by its newest check. A pending, neutral or failed CodeRabbit
check and every other skipped additional check still block.

The API can redact `bypass_actors` for a token without Administration write.
Missing data is not an empty-list audit. Activation requires an owner audit of
the app's no-bypass configuration; runtime rejects visible Actions-app bypass or
token bypass capability. No Administration credential is added. Preserve the
observed no-bypass settings; this runtime limitation does not authorize weakening.

With the existing zero-required-review-count policy, a new review/thread change
after the last API read is not atomically locked by native protection. Supported
review events and hourly thread reconciliation invalidate Ready and
cancel requests after processing. Atomic
review locking would require a separately approved review-policy decision.
Turning off the variable cancels observed bot requests during reconciliation;
it is not a synchronous stop of all outstanding native requests.

Owner-approved automatic-merge activation adds **Dependabot Merge Ready** and
**CI Required** from app `15368` while preserving the existing required checks.
Bootstrap with the flag off must confirm human Ready contexts and no pending-check
cycle. Confirm trusted coordinator execution and native auto-merge/squash support,
then set `DEPENDABOT_AUTO_MERGE_ENABLED=true` last. This variable applies to future
verified Dependabot PRs too; it does not authorize automatic merges of human PRs.
Existing review, conversation, deletion, non-fast-forward and no-bypass policies
remain intact. An unset/false activation variable keeps bot coordination in
standby. This document does not itself apply repository settings.

The owner-approved non-strict choice preserves
`strict_required_status_checks_policy=false`; both explicit native boolean values
are supported, while missing or malformed strictness fails closed. Every proof
still requires current main, matching test-merge parents, a head that is not
behind main, exact current CI provenance/attempts, and the same review checks.
Non-strict native protection does not atomically prevent main advancing after
the final proof and before Ready success/merge. `expectedHeadOid` protects the
head only. Event-driven cancellation and repeated reads narrow this window but
cannot eliminate it; strict native checks would require a separate owner choice.

Read-only workflow tokens may omit the REST auto-merge/squash settings. Only
missing fields fall back to a read-only GraphQL repository query, requiring the
same repository name/database ID and explicit true booleans. Explicit false or
malformed REST values, missing GraphQL data and identity mismatches fail closed;
no broader token permission is needed.

Native auto-merge using `GITHUB_TOKEN` does not establish that a normal push
workflow will run. The separate reconciliation job verifies an actual merged
Dependabot PR whose merge SHA is still current main. Only when no CI push or
matching recovery dispatch exists at that SHA does it dispatch the fixed
`ci.yml` on main with that PR number. CI re-verifies the actual merge before
validation and the main coverage upload. The recovery run reuses the bot PR's own
validation under the same verified-tree rules as a push, and otherwise runs every
gate. An uncertain API mutation is read back
once, never blindly retried. Hourly reconciliation covers token-suppressed
closed events; it does not replay failed main runs. Router's main DocC workflow
produces a preview artifact; public Pages publication remains the explicitly
approved release path. A manual dispatch without this verified recovery input
cannot upload coverage, publish Pages or mutate performance history.

Activation requires a controlled, owner-approved live bot update and an observed
current-main recovery run. Unit fixtures and this human Draft PR cannot prove
the actual native merge/token event behavior. Keep that verification and the
remaining standalone `pull_request` trigger removal tracked as rollout follow-ups.

Official references: [Dependabot options](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference),
[Swift normalization](https://github.com/dependabot/dependabot-core/blob/main/swift/lib/dependabot/swift/url_helpers.rb),
[Dependabot with Actions](https://docs.github.com/en/code-security/tutorials/secure-your-dependencies/automate-dependabot-with-actions),
[GITHUB_TOKEN event constraints](https://docs.github.com/en/actions/concepts/security/github_token).

## Merged-PR cleanup

`merged-pr-cleanup.yml` cancels validation runs still queued or running for a
PR that has already merged into main. It has no `pull_request_target` trigger.
Since 2026-12-02 GitHub blocks that event on public repositories unless an
Actions policy allows it, and every closed-event run from 2026-12-03 to
2026-12-07 ended in `startup_failure` without cancelling anything. The cleanup
now runs on `push` to main, an hourly schedule and manual dispatch. A human
merge pushes to main; the schedule covers bot merges whose push the job token
suppresses. Both jobs and the executor require this repository,
`refs/heads/main` and main's own workflow file.

No event payload is read. Each run lists closed PRs against main through the
API, newest update first, and keeps those merged in the last 24 hours. A merge
sets `updated_at` and later activity only moves it forward, so the listing ends
at the first PR updated before the window. It reads at most ten pages and fails
before any write when the window needs more. Successive runs overlap, so a
merge one run misses is read again by the next. A run that has finished or was
cancelled is no longer a candidate, so rereading a merge never cancels twice.
Runs share one concurrency group per ref without `cancel-in-progress`; a newer
pending run may replace an older pending one because each rereads the window.

For each merged PR the executor re-reads the PR from the API and requires a
merged PR into main in this repository. It lists only the `pull_request` runs
of the workflows in `scripts/ci-cleanup-workflows.json` on the PR's head branch
between the PR's creation and its merge. A candidate is an unfinished run with
exactly one association, to this PR at the run's own head. Previous heads of
the same PR count; a rerun started after the merge does not. Immediately before
each `POST /cancel` the executor re-reads the PR and the run and cancels only an
unchanged candidate. A rejected PR is reported without blocking later merges,
and the job then fails. The CLI is a dry run unless the trusted job passes
`--apply`. An unset, empty or `enabled` `INNO_MERGED_PR_CLEANUP` selects the
`actions: write` cleanup job; any other value selects read-only inspection.
Both jobs check out only the three cleanup files at the immutable workflow SHA
with persisted credentials disabled.

## Unacquired-job rerun

`unacquired-rerun.yml` asks GitHub to rerun the failed jobs of a CI run whose
jobs no hosted runner ever took. When GitHub has no macOS runner to assign, a
job waits queued until GitHub cancels it, and its run fails although none of
its steps ran. On 2026-12-24 the `platforms` run of PR #110 needed five
attempts over nine hours for that reason alone. The workflow replaces those
manual reruns and nothing else: a job that ran a step and did not succeed is
never rerun automatically.

A job counts as unacquired only when all of this holds in the run's latest
attempt. The job is `cancelled` and has no runner and no steps. Its check run
was created by GitHub Actions in the run's own check suite. That check run
carries exactly one failure annotation, GitHub's "The job was not acquired by
Runner of type hosted even after multiple attempts". The annotation is the
deciding evidence: a queued job that was cancelled on purpose has the same job
fields and a different annotation, such as "The run was canceled by @login."
The rule reads no runner label, so it covers every hosted runner.

GitHub's rerun of failed jobs reruns every unsuccessful job of a run together
with the jobs that depend on them, so a run is rerun whole or not at all. A run
is eligible when it completed with `failure` and every job of its latest
attempt succeeded, was skipped, is unacquired, or is a reporting job that
failed in its reporting step and nowhere else: "Require every matrix" in
`Platforms Required` and `Sanitizers Required`, "Require exact planned
dependencies" in `CI Required`. Any other unsuccessful job leaves the whole run
to a person, and so does a run that ended `cancelled`.

For an open pull request the executor works in three stages, and a later stage
waits until the earlier one has passed:

1. It reruns the eligible runs of the seven original workflows and of
   `swift-floor.yml`.
2. Once the newest run of each original workflow has passed, it reruns the
   newest validation run, when that run has unacquired jobs of its own or
   failed only in `CI Required`'s "Reuse original protected checks during
   rollout" step. That bridge step fails as soon as one original workflow has
   failed, so an earlier rerun would only fail again. `swift-floor` is not a
   gate and nothing waits for it.
3. Once the validation has passed, it reruns a newer metadata-only run that
   failed only in "Verify prior validation for metadata".

Every stage requires an open, mergeable pull request into main from this
repository whose base is main's current head and whose number, head, base and
`merge_commit_sha` equal those in the title of the newest validation run.
Otherwise the pull request needs a fresh CI run and nothing of it is rerun.
Only the newest run of a workflow for that head counts, and only when it is
linked to exactly this pull request. A `CI` run is not rerun while another
`CI` run of the same head is unfinished, because they share a cancelling
concurrency group. On main the executor reruns the newest `CI` run of main's
current commit under the same job rule.

No run is rerun once it has five attempts, counting manual ones, or more than
24 hours after it was created. The workflow does not wake on its own
completion.

Dependabot pull requests get the first two stages. The coordinator judges a
run by its newest attempt, so it accepts a rerun that passes, as it already
does after a manual rerun. A failed metadata-only run on a Dependabot pull
request is left alone, because the coordinator rejects a metadata-only run
that failed in any attempt.

The workflow runs when `CI`, an original workflow or `swift-floor` completes,
on an hourly schedule and on manual dispatch. A first attempt that succeeded
starts no job. `workflow_run` is a wake-up only: no event payload reaches a
step, and each run re-reads main's head and every open pull request against
main from the API. Both jobs and the executor require this repository,
`refs/heads/main` and main's own workflow file, and both jobs check out only
the three executor files at the immutable workflow SHA with persisted
credentials disabled. Pull request code, artifacts and logs are never
downloaded. `release.yml` is neither a trigger nor in the executor's workflow
list, so a release candidate or publication run is never rerun. Both jobs share
one job-level concurrency group without `cancel-in-progress`; a newer pending
job may replace an older pending one because each rereads every target.

The executor is a dry run unless the trusted job passes `--apply`. Only
`INNO_UNACQUIRED_RERUN=enabled` selects the `actions: write` job. Unset or any
other value selects the read-only job, whose run summary lists what it would
rerun and why it left other runs alone. The executor's API client permits
`GET` and one write, `POST .../actions/runs/<id>/rerun-failed-jobs`.
Immediately before each request it re-reads main's head, the pull request and
the run, and sends nothing if any of them changed. A request that fails is not
sent again. A rejected target is reported without blocking the others, and the
job then fails.

Three things can only be observed on a real unacquired run, so the variable
stays unset until they are: that the dry-run report names the run and its
unacquired jobs correctly, that GitHub accepts a rerun requested with the job
token, and that the completed rerun attempt wakes this workflow and the
Dependabot coordinator. If it does not wake them, the hourly schedules do.

## Public package operations

InnoRouter already appears in SPI's official
[PackageList](https://github.com/SwiftPackageIndex/PackageList/blob/main/packages.json)
and [listing](https://swiftpackageindex.com/InnoSquadCorp/InnoRouter). Do not submit
another registration. `.spi.yml` uses supported `external_links.documentation`
pointing to the existing [latest DocC portal](https://innosquadcorp.github.io/InnoRouter/latest/).
Native SPI targets would require proof of SPI's build path; the canonical generator
uses the three public products and archive/catalog preparation. No DocC plugin is
added to the consumer package. Validate `.spi.yml` with the official SPIManifest
parser, separately from the repository guard and YAML/schema checks.

On 2026-09-30 the Pages API reported the existing gh-pages source. HTTP 200 and
DocC JSON checks confirmed the actual runtime landing
`/latest/runtime/documentation/innorouter/innorouter/` and migration article.
GitHub's current stable release was 6.1.0. SPI registration does not prove the
current tag/compiler matrix is indexed; after an approved release, check the
indexed version/SHA, builds and hosted documentation separately.

README English/Korean quick starts, CONTRIBUTING, SECURITY, RELEASING and issue/PR
forms share these references. Preserve MIT 2025 InnoSquad, the current security
support line, acknowledgment/patch promises and private advisory reporting.
Repository metadata, visibility, credentials, security settings, registration
and support-policy changes are separate owner decisions.


### 6.1.1 integration

The forward Xcode 27 job from #54 is required by both the transition bridge and
active reusable inventory, in addition to the original 24 contexts. It checks
the committed 604 resolution, newest admitted 604 macros and library-evolution
consumer, and the still-supported 603.0.2 macro floor. Its checkout honors the
exact caller ref and its standalone trigger uses the same rollout guard.

SwiftSyntax's reviewed manifest range is 603.0.2..<605.0.0. All three live
root/consumer/native locks move to 604.0.0 together; partial updates and an
unreviewed upper-bound expansion remain rejected. Codecov uses #49's reviewed
7.1.1 pin in the main-only metadata upload job, preserving the read-only PR lane.
The existing 24 native protection settings remain unchanged by this code update.
