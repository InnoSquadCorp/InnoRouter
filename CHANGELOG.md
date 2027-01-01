# Changelog

All notable changes to InnoRouter are documented here. This project
follows [Semantic Versioning](https://semver.org/) — release tags
are bare semver (no leading `v`).

## Unreleased

### Changed

- **The package builds with Swift 6.2 (Xcode 26.3) and later; 7.1.0 required
  Swift 6.3.** `swift-tools-version` is now 6.2. `@Router` writes
  `@_Concurrency.MainActor` instead of `@Swift.MainActor` in its expansion,
  because Swift 6.2 does not find `MainActor` through the `Swift` module. Both
  names mean the same actor, so call sites and generated API are unchanged.
- The bundled Codex and Claude Code skill supports stable 7.1.x
  (`>=7.1.0 <7.2.0`) instead of 7.0.x. Its consumer fixture pins the published
  7.1.0 tag and passed 12 tests, and its guidance covers the 7.1.0 host-store
  factories, the nonthrowing `RouterTabHost(AppRoute.self)`, dispatch timing,
  and initial restore precedence. Validation is recorded in
  [skills/validation.md](skills/validation.md).

### Maintenance

- A `swift-floor` workflow builds the package and runs its tests with Swift
  6.2.4 (Xcode 26.3) on macOS 15 for pull requests that change what the package
  build compiles. It is not a required check.
- The `swift-floor` workflow also compiles the library products with Swift
  6.2.4 for the iOS, tvOS, watchOS and visionOS simulators and for Mac Catalyst,
  which no lane had built with the floor compiler. The release checklist asks
  for a green run on the release candidate's own SHA.
- Two more native-host tests wait for the scene driver's window event instead of
  assuming that it arrives within one main-queue turn.
- An `unacquired-rerun` workflow reports CI runs whose jobs GitHub never
  assigned to a runner, and reruns their failed jobs once the repository
  variable `INNO_UNACQUIRED_RERUN` is `enabled`.

## 7.1.0 - 2026-12-13

Every change below is additive or a fix. No public symbol was removed; six
existing initializers gained a defaulted parameter, which keeps every call
compiling (a reference that spells out an initializer's full argument labels
must add the new label). The one source incompatibility is a security
exception: an origin entry containing the Kelvin sign is now an error (see
Security). Behavior changes are marked in bold.

### Security

- **Deep-link origins match byte for byte after folding ASCII case only.**
  Generated resolvers and catalog explanations compared origins with
  Foundation's case-insensitive comparison, which treats `ß` as `ss`; pipelines
  used Unicode lowercasing, which maps the Kelvin sign to `k`. A
  percent-encoded host such as `stra%C3%9Fe.example` or
  `ban%E2%84%AA.example` was therefore admitted for the allow-list entries
  `strasse.example` and `bank.example`. Non-ASCII characters in an allow-list
  entry are now compared without Unicode case mapping or normalization, while
  ASCII letters still fold. `DeepLinkOrigin` and the `@Router` origin
  arguments accept ASCII only. 7.0.1 lowercased them with Unicode rules before
  checking, so a scheme or host containing the Kelvin sign (U+212A), the only
  character those rules turn into ASCII, was accepted as if it were `k`. Such
  a `deepLinkSchemes:` or `deepLinkHosts:` entry is now error
  `InnoRouterMacro.E019`, whose message names the character's code point
  because it looks like `K`, and `DeepLinkOrigin(scheme:host:)` returns `nil`
  for it; write the letter `k` instead.
- **A user or password component that does not percent-decode, such as
  `https://%FF@host/`, is rejected like any other credential.** `URL.user`
  reports it as absent, so it passed the credential check.
- **A port delimiter with no port, and square brackets around a host that is
  not an IPv6 address, are rejected.** `https://bank.example:/pay` and
  `https://[bank.example]/pay` were admitted for the entry `bank.example`:
  `URL.port` reports no port for the first, and `URL.host` removes the
  brackets of the second. Every admission path now reads the authority as it
  is written. An IPv6 address keeps its brackets and is still admitted.
- **Percent-encoding that is not valid UTF-8 is never accepted as a value.**
  `/pay/%FF` reached the route as the literal parameter `"%FF"`, and `?q=%FF`
  reached a `String` parameter as an empty string. A path segment that a
  pattern compares or captures now makes the URL unmatched, and a generated
  route that reads such a query value no longer resolves; a typed parameter
  was already rejected. A query item the route does not read, or a segment a
  trailing wildcard swallows, does not affect the match. In hand-written
  mappings, typed `firstValue(forName:as:)` and `values(forName:as:)` reject or
  skip such a value, also as `String`; the untyped accessors and
  `valuesByName` still report the empty string.
- **Path literals and query names match by Unicode scalars.** A literal was
  compared with `String` equality, which is canonical equivalence, so
  `/%E2%84%AAiosk`, written with the Kelvin sign, matched the pattern literal
  `/Kiosk`, and a query name spelled with the Kelvin sign was read as `K`. A
  literal now matches only a segment with the same scalars, and a query name
  outside canonical composition (NFC) is filed like a name that does not
  decode, so a route never reads it under the name it resembles. Pattern
  diagnostics compare literals the same way. `DeepLinkURLBuilder` writes query
  names in NFC, so a URL it builds, including one a generated router renders,
  still reads back when a name was declared in another form.

### Added

- `RouterDispatchTiming` and `RouterStoreConfiguration.dispatchTiming`, also a
  parameter of both configuration initializers. With `.immediateWhenIdle`, a
  fire-and-forget request made through `RouterActions` (`go`, `back`, `sheet`,
  `apply`, `transaction`, ...) commits before the call returns when the Store
  has no prepare policy and no authorization, no other request is in flight or
  still on its way from an earlier fire-and-forget call, the call is not made
  from inside a `RouterEvent` or request observer callback, and the calling
  task is not cancelled. A surrounding `withAnimation` or `withTransaction`
  then applies to the navigation change, and the commit's events, `onEvent`
  included, are delivered before the call returns. Every other request takes
  the asynchronous path, so call order and policy guarantees are unchanged.
  These are the conditions in this release; a later release may commit more
  requests immediately. The setting covers `RouterActions` only:
  `RouterStore.dispatch`, `RouterScope.dispatch`, the hosts' native bindings,
  feature projections, and `dismiss()` or `setPresentationDetent(_:)` from
  inside presented content always commit on a later turn. A request that
  application code starts in its own `Task`, or that a host's deep-link
  handling or scene lifecycle starts, is invisible to the Store until it
  arrives, so an immediate request made later in the same turn commits before
  it. The default, `.deferred`, is the 7.0 behavior. The animation path is
  verified end to end on macOS only.
- `RouterRestorationPrecedence` and the `initialRestorePrecedence:` parameter
  of every `RouterRestorationDriver` initializer, readable afterwards as
  `initialRestorePrecedence`. The default, `.navigation`, is the 7.0 behavior:
  a navigation committed while the initial snapshot loads wins, and the
  snapshot is rejected as stale. With `.snapshot`, when no earlier request is
  still pending as activation starts (running, queued, or a fire-and-forget
  call through `RouterActions`, `dispatch`, or `dispatchRoot` whose task has
  not started), the driver holds the Store's execution lane until its restore
  request runs, through loading, decoding, and validation; otherwise that
  activation behaves as `.navigation`. Requests made during the hold wait
  under `.serialize` and are rejected as busy under `.rejectWhileBusy`. Once
  the snapshot is restored, a waiting request from a view, including a host's
  deep-link handling and native binding writes, was made for a scope the
  restore replaced and is rejected as an expired scope, so it cannot erase the
  previous session; a waiting request sent to the Store itself runs after the
  restore and can change or replace it. An activation that ends before its
  restore request runs releases the hold, and the waiting requests then run
  on the current state: a missing snapshot, `stop()`, the last detach, or a
  failure such as a load or decoding error without a fallback from
  `recovery`, a snapshot that cannot be reconciled with the tab topology, or
  a partial-restoration validator that fails or exceeds its timeout. A
  fallback state from `recovery` is applied like the snapshot. A restoration
  transition that is deferred or rejected, by a policy or authorization or by
  the Store when it cannot apply the restored state, ends the hold, and the
  waiting requests then run on the state before the snapshot.
- `RouterRestorationDriver.settledActivation()`, which waits for the
  activation in progress and returns its result, or throws its error. While
  one activation loads its snapshot, `activate()` still returns
  `.alreadyActive` at once to every other caller, as in 7.0, and the
  restoration modifier discards the result of the activation it starts; a
  caller that needs that result awaits this method. With no activation in
  progress it returns `lastActivation` at once. It never starts an activation
  and holds no claim on the driver, so the wait ends with `CancellationError`
  when the driver stops or its last attachment detaches. Do not await it from
  a policy, an authorization check, or a partial-restoration validator, which
  the activation itself waits for.
- `RouterTabHost(_:linkHandling:)`, a nonthrowing initializer for the
  macro-first path that starts on the first declared tab, and
  `RouterTabHost.validationFailure`. An invalid hand-written `routerTabs`
  renders recovery UI, is reported through that property, and is logged once;
  the throwing initializers still return the error.
- `makeRouterHostStore()`, `makeRouterHostStore(configuration:)`, and
  `makeRouterTabHostStore(initial:badges:orphanPolicy:configuration:)` on
  route types. They create Stores already declared for `RouterHost(store:)` and
  `RouterTabHost(store:)`, for when something besides the host needs the
  Store, such as a restoration driver.
- `makeRouterSplitHostStore(initialSidebarPath:initialPath:layout:sidebarDeclarationID:detailDeclarationID:configuration:)`
  and
  `makeRouterThreeColumnSplitHostStore(initialSidebarPath:initialContentPath:initialDetailPath:layout:sidebarDeclarationID:contentDeclarationID:detailDeclarationID:configuration:)`
  on route types, and `validationFailure` on `RouterSplitHost` and
  `RouterThreeColumnSplitHost`. Each factory creates the Store that the split
  host's own initializer creates from the same arguments, already declared
  for the host's `init(store:...)`; like the tab factory, it throws. Every
  split host initializer still throws for a Store it cannot render, so
  `validationFailure` reports a declaration the Store's owner replaced after
  construction, which the host renders as recovery UI. Like the split hosts,
  the factories are unavailable on watchOS.
- `DeepLinkFeatureRuntime.admitsOrigin(of:schemes:hosts:)`, the origin check
  that generated resolvers call.
- Macro warning `InnoRouterMacro.W013` with a fix-it flags an unqualified
  `Tab(...)` call with a content closure inside an `@Router` enum that has
  `@TabItem` cases, which normally resolves to the generated nested `Tab`, not
  SwiftUI's. Write `SwiftUI.Tab`. Calls without a content closure are not
  diagnosed, nor is code inside a type, function, or closure that declares its
  own `Tab`, including as a generic parameter or an enum case. The check
  matches the call's spelling, so a call to a `Tab` bound by a parameter or a
  pattern, or inherited by a nested type, is flagged too. A call that
  deliberately uses an initializer added to the generated `Tab` is diagnosed
  as well; write it as `Self.Tab(...)`.

### Changed

- A Store commit does less repeated work, and its cost grows much less with
  the size of the whole router tree. A commit that keeps the shape of the
  graph (the same scopes and presentations, no window or immersive-space
  change) no longer rebuilds the runtime lifetime tables, and only the scopes
  whose own subtree changed are re-derived, so a push in one tab no longer
  touches every mounted scope. Observation semantics are unchanged.

### Fixed

- **A request's `RouterTransitionContext.animation` animates what the hosts
  render.** The Store assigned its new state inside the request's animation,
  but updated the values its hosts render, the `RouterScope` projections and
  presentation handles, outside it: the navigation path, presentations, tab
  selection, and split columns. A host therefore rendered the commit without
  the request's animation, in whatever transaction surrounded the commit, so
  `RouterAnimation.none` did not turn off a surrounding `withAnimation` under
  `.immediateWhenIdle`. A commit now publishes all of them inside the
  request's animation, with either dispatch timing. A request that ends
  unchanged, deferred, or rejected commits nothing and still does not use its
  animation. This dates from 7.0 and is verified end to end on macOS.
- **A host without `linkHandling` derives its link plan from the state the
  Store holds when the request executes.** The plan was built at URL arrival
  and applied turns later, so a commit landing in between was silently
  reverted. `RouterHost` still replaces its whole stack, so from it only what
  lies outside the stack, such as open windows, survives. A link that a
  policy deferred and that is resumed with `.rebaseOnCurrentState` derives
  its plan again from the state at resumption. 7.0 reapplied the plan built
  at arrival, which also reverted anything committed since, such as a sign-in
  sheet presented over a tab. A tab or split host now rejects a link resumed
  while a presentation still covers the stack it pushes onto, so dismiss the
  presentation before resolving the deferral; `RouterHost` still replaces its
  whole stack, presentations included. Request observers such as the
  Inspector see the action derived when the request is submitted to the
  Store; a link that cannot apply then shows as an exact plan of the current
  state, followed by its rejection.
- **A link no host can apply when it arrives (for example a push while a
  sheet covers the stack) is decided when its request executes.** It ends as
  a rejected Store request, unless a commit before then made it applicable,
  in which case it applies. `RouterEvent` observers such as `onEvent` see the
  rejection with the `.deepLink` source, and the host logs it. It previously
  disappeared without a state change or an event. A host that cannot apply a
  link when it arrives still yields to another host that can, as it did in
  7.0. The host is chosen at arrival: one that becomes unable to apply the
  link before its request runs rejects it, where 7.0 applied its stale plan.
- **`RouterActions.transaction` applies its steps to the state the Store holds
  when the request executes.** The plan was built when the call was made and
  applied turns later, so it reverted any commit that landed in between,
  including a fire-and-forget request made just before it. An invalid
  transaction still throws at the call; one that becomes invalid before it
  runs is rejected; and the request's observation no longer carries an
  expected revision. Use `apply(RouterPlan(state:))` for an exact target. A
  transaction made through a feature projection applies its steps to that
  feature's subtree the same way and keeps the feature's scopes alive; 7.0
  replaced the subtree with the value it had when the call was made, which
  also expired every request queued after it through the same scope.
  `RouterStore.transaction` still applies an exact plan. A deferred
  transaction resumed with `.rebaseOnCurrentState` likewise applies its steps
  to the state at resumption.
- **A transaction made while the router cannot read its state is rejected
  through the Store.** Through a feature projection whose route does not
  match, or a scope a restore or replacement has expired, `transaction(_:)`
  returned a `.missingAuthority` outcome that no `RouterEvent` observer saw.
  The request is now submitted without validation at the call and decided
  when it runs, so it ends as a route-mismatch or expired-scope rejection,
  like the other `RouterActions` requests, unless it can apply by then.
- **A link that reaches a host whose scope a restore or replacement has
  expired is rejected through the Store.** Between that commit and the host's
  next render, the link was dropped with only a debug log. It now ends as an
  expired-scope rejection that `RouterEvent` observers see, unless another
  host can apply it.
- **A snapshot removal accepted before the initial restore commits discards
  the snapshot that restore loaded.** `RouterRestorationDriver.removeSnapshot()`
  did not stop an initial restore in progress. When the load had read the
  snapshot before the removal reached storage, the restore still applied it
  after the removal was accepted, and with automatic saving the restore's
  commit wrote the removed snapshot back. An app that removed the snapshot at
  launch, for example on sign-out, could get the removed navigation back in
  memory and on disk. Router state now stays unchanged, and nothing writes the
  snapshot back. An activation still in progress finishes as `.noSnapshot`,
  also when the removal was accepted earlier but had not reached storage when
  the load ran, and a restore request that is already running is rejected as
  `.cancelled`. When a policy deferred the restore before the removal,
  `activate()` already returned `.restored` with a `.deferred` transition, and
  `lastActivation` keeps that result; the deferred request is rejected as
  `.cancelled` when it resumes, as `RouterEvent` observers and the result of
  `resolveDeferred(_:with:resumeStrategy:)` show. A failure to decode,
  reconcile, or validate the discarded snapshot no longer fails the
  activation; a failed load still does. A removal accepted after the restore
  committed still leaves the restored navigation in place. This dates from
  6.0.
- `RouterPlan`'s builder no longer traps when a `.windows` step repeats an ID
  and a later `.action` step removes one of the duplicates. An action after
  such a step now fails the way the other actions already did, usually with
  `RouterMutationError.invalidTargetState(.duplicateWindow)`.
- `RouterTabHost` and `RouterHostViewDescriptor.tabs` now re-render when the
  Store rejects a native tab selection, for example through a policy or a busy
  rejection under `.rejectWhileBusy`. A rejection changes only the scope's
  `reconciliationRevision`, which neither tab surface read, so `TabView` could
  keep showing the tapped tab. Both surfaces now read it, as the stack surface
  and `RouterSplitHost` already did, and `TabView` re-reads the Store's
  selection.
- `RouterHostViewDescriptor.splitTwo` and `.splitThree` now re-render when the
  Store rejects a native column change, the visibility or the preferred
  compact column, for the same reason: they did not read the
  `reconciliationRevision`, so `NavigationSplitView` could keep the rejected
  columns. `RouterSplitHost` and `RouterThreeColumnSplitHost` already read it.
- `RouterRestorationDriver.status` no longer reads `.saving` while nothing is
  writing. When a newer commit superseded an automatic save that was waiting
  for an earlier save or removal to finish, the superseded save returned
  without publishing a status. `.saving` then remained until the newer
  commit's own save started after its debounce. If the initial activation
  failed in the meantime, which stops observation and cancels that save, it
  remained until the next activation, save, removal, or stop. The superseded
  save now publishes `.active`, or `.inactive` once observation has stopped,
  as a save superseded before it queued already did. A removal accepted after
  the save still owns the status. This dates from 6.1.

### Maintenance

- `InnoRouterPerformanceSmoke --profile-store-commit` reports how the cost of
  one Store commit grows with the size of the whole router tree. It is an
  attribution mode, not a merge gate. The Store also caches its observation
  key path and uses closures on the commit path, because a key path written
  inside generic code is instantiated by the runtime on every evaluation.
- Two native-host tests no longer depend on how many main-queue turns AppKit
  needs: the same-ID window replacement test waits for its event, and the
  mounted restoration test lays out its off-screen window while waiting.
- `scripts/performance-smoke.sh` also runs under an open-source toolchain
  selected through `TOOLCHAINS`, which ships Swift Testing inside the
  toolchain.
- A manually dispatched `macos-15-runtime` workflow runs the package tests on
  macOS 15, the oldest supported macOS, with the swift.org 6.3 toolchain. It
  is not a required check.

## 7.0.1 - 2026-10-15

### Changed

- Snapshot preflight and legacy route admission decode ordinary, unescaped ASCII
  JSON keys directly, avoiding repeated Foundation decoder setup. Escaped,
  non-ASCII, and malformed keys retain the Foundation path; validation rules,
  resource limits, and the public API remain unchanged.
- Refresh all seven README quick starts and the English/Korean navigation
  guides with the current 7.0 contract and shared, checked Swift examples.

### Fixed

- The library skill consumer validator keeps SwiftPM diagnostics separate from
  dependency JSON so warnings do not reject a valid resolved dependency graph.
  Its SwiftSyntax requirement now accurately records the package's existing
  minimum of 603.0.2. The skill continues to support the complete stable 7.0.x line.
- Native visionOS regression probes wait for a complete activation after scene
  restoration, and verify the intended failing control plus injected and normal
  allow/reject/cancel cases. This is a test-harness correction, not a new claim
  about physical-device or historical OS behavior.

### Maintenance

- Harden exact-head CI reuse, required-check aggregation, and forward-toolchain
  validation without weakening the release gates.

## 7.0.0 - 2026-10-08

Published as [7.0.0](https://github.com/InnoSquadCorp/InnoRouter/releases/tag/7.0.0)
at `33b0da7639105cfa8e6f5acffa3badb91b5e0254`. Notes were prepared on October 7;
publication occurred on October 8. PR54 work was carried forward without a
separate 6.1.1 release. See the [7.0 migration guide](https://github.com/InnoSquadCorp/InnoRouter/blob/main/Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Migrating-To-InnoRouter-7.md)
and [release checklist](https://github.com/InnoSquadCorp/InnoRouter/blob/main/Docs/7.0.0-release-checklist.md).
Current native scene probes passed at the SHA recorded in the
[Xcode 27 report](https://github.com/InnoSquadCorp/InnoRouter/blob/main/Docs/7.0.0-xcode27-validation.ko.md); this does not establish
every historical environment cause of the vision-cancel K1 failure.

### Added

- Library-owned Codex and Claude Code skill for stable 7.0.x. Initial consumer
  validation used the release candidate; later exact-release validation is
  recorded separately in [skills/validation.md](skills/validation.md).

### Breaking

- RouterState is externally read-only; construct validated values with RouterStateDraft.
- Restoring or replacing owned topology expires prior scope execution lifetimes.
- Authorization generation and catalog contracts are explicit; inspect the 7.0 guides.
- Input-bearing Store factories and tab/split host construction throw on invalid
  state, resource settings, or renderer declarations. Configure an independent
  host descriptor before mounting; it freezes root shape and root meaning.
  Handle setup errors explicitly. Existing stack `RouterHost(store:)` and
  UIKit/AppKit bridge factories remain nonthrowing.
- Preserve retired tab branches explicitly with `.preserveDormant` and apply
  `RouterTabRestorationTopology` before admission when the catalog changes.
  A preserved branch cannot become a selected renderer. Replace topology and
  its declaration atomically through the owning Store's `replaceHost` operation.

### Fixed

- visionOS bound immersive declarations carry activation identity through native
  appearance. Recovery adopts only a matching, still-valid activation after an
  open failure; stale, foreign, cancelled, and replaced activations have no
  recovery authority. Bound scene and Store identities must remain stable.
  Regression probes validate attributed recovery, but do not reproduce a real
  OS open error followed by a late physical appearance or establish its cause.
- A queued immersive restoration failure revalidates its restoration ticket
  before repairing canonical state. A matching appearance or a newer attempt
  invalidates the old repair; a genuine open failure still removes the scene.
- The performance smoke explicitly admits its existing 500-route snapshot
  workload with a finite budget. Default limits, workload size, iteration counts,
  and timing thresholds remain unchanged; admission self-tests reject overflow.
- Native stack and recursive child hosts now render typed alerts and
  confirmation dialogs through UIKit, AppKit, and WatchKit adapters. Captured
  lifetime handles fence stale callbacks; rejection/deferral re-presents a fresh
  attempt, explicit cancel returns its declared value, and iPad outside dismissal
  remains distinct. See the Xcode 27 validation report for executed coverage.
- Generated scenario tests call throwing Store factories correctly. The new
  pending-link flag is named `isRevalidationRequired`; its existing transport key
  remains `requiresRevalidation`.
- Deferred visionOS immersive-space closure restores through the surviving
  scene driver, avoiding open requests from the disappearing scene's invalid
  SwiftUI context. Driver replacement and stale-open compensation preserve
  the existing canonical lifetime protections.

### PR54 groundwork originally planned for 6.1.1 (not separately released)

### Fixed

- `@TabItem` no longer changes a backticked tab's persisted scope when a
  sibling tab declares `id:`. Without any `id:`, `routerScopeID` is
  `RouterScopeID(rawValue)`, which Swift spells without backticks. A sibling
  `id:` switches every case to a string literal, and that literal kept the
  author's backticks, so ``case `default` `` persisted as `` `default` ``
  beside an explicit ID and as `default` without one. Duplicate detection
  (E009) compared the backticked spelling too and missed a sibling
  `id: "default"`. The default ID is now the unescaped case name in both
  paths. Routers without a backticked tab case expand unchanged. A 6.1.0
  snapshot that stored the backticked spelling restores that branch as an
  orphan; keep the old identity with an explicit `id:` that spells it.
- Tab link planning no longer reports an applied push into an invisible,
  retired branch. In the final 7.0 contract, explicit restoration topology
  resolves retired selections before admission and the frozen host declaration
  rejects an incompatible renderer. Default links use the admitted selection.
- `RouterTabHost(store:)`, `RouterSplitHost(store:)`, and
  `RouterThreeColumnSplitHost(store:)` no longer abort the process when the
  Store's declaration or root is incompatible with the renderer. The final 7.0
  constructors throw a typed validation error instead of adopting a fallback
  catalog, root, or empty scope. Ordinary restoration retains the configured
  host contract; an intentional topology/root-meaning change uses atomic
  `replaceHost`. Hosts never register or rewrite the Store's declaration.
- `RouterRestorationDriver` applies its `RouterSnapshotRecoveryPolicy` to a
  typed storage rejection. `RouterFileSnapshotStorage(maximumByteCount:)`
  rejects an oversized file before the codec reads it, and activation failed
  on every launch even with `.use`, although the codec's own limit error
  reached the policy. `.use` now receives the storage's
  `RouterSnapshotError` and submits the fallback as the restore request
  through normal policies, so inspect `transition` as for any restore;
  `.fail` still fails activation and preserves the file. An untyped storage error still fails
  activation, and the partial-validation driver still applies no recovery.
- The macro plugin no longer uses an exhaustive `switch` over a swift-syntax
  enum. Built with library evolution — a Release build with
  `BUILD_LIBRARY_FOR_DISTRIBUTION`, as in the platform gates — swift-syntax
  604's accessor enum is resilient, and the plugin failed to compile. An
  accessor shape a later swift-syntax adds is rejected as not get-only.

### Changed

- `Package.swift` admits `swift-syntax` `"603.0.2"..<"605.0.0"`, adding the
  604 line that Xcode 27 / Swift 6.4 pairs with, so an application whose
  other macro packages require 604 resolves InnoRouter. The committed
  resolution is 604.0.0 (`050f1a346fbbac0ca2cfb15a95274f7bd1cf0ccf`).
  603.0.2 is the supported dependency floor, not the current lock pin.
- A new `xcode-27` CI job runs the package tests with Xcode 27, re-resolves
  the newest admitted swift-syntax, runs both macro suites against it, and
  builds the macro-first consumer with library evolution. It is a forward
  lane on GitHub's preview image, not a release pin.
- Simulator jobs boot through `scripts/boot-simulator.py`, which shuts down,
  erases, and retries a device whose boot never completes, up to three
  attempts. A stuck boot failed the 6.1.0 release run's visionOS job.
- Failed simulator test jobs print every assertion their result bundle
  recorded; `-quiet` output named the failing test only. The native scene
  evidence upload runs only when its probe ran, so a missing log no longer
  buries an earlier failure.
- The Inspector UI localization test is split into three scenarios that each
  launch a fresh probe, and one-time reads became predicate waits with the
  same timeouts. No retry was added and no Inspector assertion was removed.
- `RELEASING.md` classifies adding a case to an existing public enum as
  breaking. SwiftPM clients compile InnoRouter without library evolution, so
  every public enum is exhaustive to them, whether or not it is `@frozen`.

### Known issues

- 6.1.0 added `RouterSnapshotError.invalidByteLimit`, `.encodedDataTooLarge`,
  and `.payloadTooLarge` under the previous release policy. A client `switch`
  over `RouterSnapshotError` without `default` stops compiling when it moves
  from 6.0 to 6.1. The cases remain, because removing them would break 6.1.0
  clients again; handle them or add a `default` branch.

## 6.1.0 - 2026-09-22

### Changed

- Release publication checks the runtime identity and both installation
  READMEs against the candidate version, with separate GA and prerelease
  changelog rules. GA publication also verifies the remote package's exact
  resolved version and commit before publishing the release.
- Inspector UI preparation uses explicit, acknowledged Hold/Resume commands
  instead of a nested native switch. A dedicated regression verifies held,
  cancelled, and resumed execution; localization and interaction checks remain.
- Platform CI runs the native iPadOS and visionOS scene policy probes and
  preserves their logs. Independent visionOS policy cases run in fresh
  processes; the combined rapid-reopen stress mode remains available separately.
- Repository CI now tracks exact SwiftPM resolutions. The integration workflow
  delegates its duplicate DocC site build and source lint pass to the existing
  required sibling jobs; standalone and release principle gates still run the
  complete contract.
- `DeepLinkMatcher.diagnostics` is computed on demand instead of stored.
  Reading it is unchanged — the same diagnostics are reported, including on a
  matcher configured with `.disabled`, which continues to suppress emission
  rather than availability. No migration is required. Computing the value
  compares every pattern pair, and `@Router` builds a matcher inside each
  generated `resolveDeepLink` call, so storing it charged that quadratic pass
  to every deep-link resolution and then discarded the result. Resolution is
  now linear in catalog size: on a 60-case catalog, 627µs before and 50µs
  after. The property is recomputed per access, so bind it to a local when
  inspecting it repeatedly.

### Fixed

- Revoking automatic restoration saves now reaches the storage actor. An old
  save queued behind a slow load can no longer run after stop, last detach,
  superseding navigation, or removal and overwrite a replacement driver's
  file. Explicit saves retain their accepted durability contract.
- Scene lifecycle persistence no longer replaces an unreadable, oversized, or
  otherwise failed initial snapshot with the Store's pre-restore state. It
  waits for an accepted restore or an independent navigation commit; explicit
  `save()` and `removeSnapshot()` calls keep their existing app-controlled
  behavior.
- Snapshot migrations once again wrap every application transform failure in
  `migrationFailed`, including a transform that throws `RouterSnapshotError`.
  This preserves the 6.0 recovery contract while codec-generated migration
  payload limit failures remain distinct typed errors.
- Explicit tab restoration captures its starting revision before decoding,
  preventing a late snapshot from overwriting newer navigation. Reconciliation
  validates mutable state before indexing branches and rejects non-stack nodes
  used by current tabs. The orphan-tolerant host rejects an orphan selection
  and invalid current stack shapes before rendering.
- `RouterTabHost(store:)` no longer aborts the process when the store's tab
  branches do not match the router's catalog. That initializer is a SwiftUI
  `View` initializer, re-run on every parent body pass, and the branches are
  not always what the application chose: restoration applies a decoded snapshot
  through `.apply`, which replaces the root wholesale, and partial restoration
  preserves branch identifiers as written. A snapshot taken before a tab was
  renamed or removed therefore reached a host whose catalog no longer matched,
  and the assertion fired on the next render. The host now renders its catalog
  and leaves an orphaned branch unused, and a restored selection naming a tab
  that no longer exists falls back to the first tab. Bumping
  `RouterSnapshotCodec.currentVersion` remains the way to reject or migrate an
  old snapshot deliberately.
- `@Routable` and `@CasePathable` no longer crash the compiler on a case whose
  argument label is a keyword, such as `case detail(in: Int)`. The label was
  reused as the extract binding, which emitted `let in` and failed to parse
  inside the expansion. Labels keep their own spelling and bindings are escaped
  independently. `@Router` was never affected.
- Generated argument labels no longer carry an author's backticks, which made
  `case foo(`default`: Int)` emit an "does not need to be escaped" warning
  inside the expansion that the author could not silence.
- `DeepLinkMatcher`'s documentation no longer shows a `FlowPlan` sample, a 5.x
  type that no longer exists, and now states that a bare matcher compares path
  and query only and never checks the URL origin. `@DeepLink` and
  `RouterLinkPipeline` remain fail closed and are the surfaces to prefer.
- The documentation metadata gate parses explicit implementation and
  publication states, version, commit, and date fields. Negated and future
  publication prose cannot satisfy a publication claim; duplicate fields and
  contradictory metadata fail, while unpublished work remains representable.
- The documentation consistency gate reads the release identity from
  `InnoRouterVersion.swift` instead of requiring the literal `6.0.0`, so a
  later version no longer fails the gate for being accurate. It validates that
  the runtime version is SemVer and that both READMEs install it. A
  publication run can pass `RELEASE_VERSION` to require that the candidate,
  the runtime, and a dated changelog section all agree.
- The sanitizer smoke filters now run `RouterTabHostTests`,
  `RouterDeepLinkHostTests`, and `NativeHostRuntimeTests`, which cover the
  SwiftUI host boundary that restoration commits through, and
  `RouterDeepLinkBehaviorTests` now runs under the address sanitizer as well as
  the thread sanitizer.

### Added

- Applications can opt into finite snapshot envelope, payload, migration, and
  file-I/O byte limits. Existing snapshot codec and file-storage initializers
  retain their unbounded 6.0 behavior.
- Automatic restoration can opt into route-level partial validation with an
  optional current tab topology. It exposes the initial report separately from
  the transition and persists only accepted normalized state.
- `@TabItem` accepts an optional literal `id:` so a tab's persisted scope can
  remain stable across route case renames. Duplicate effective IDs fail during
  macro expansion; existing annotations keep their case-name identity.
- A complete macro-first tab restoration example demonstrates file persistence,
  catalog changes, restore outcomes, and reopening a saved session. The public
  DocC catalog links a focused restoration guide and distinguishes the existing
  6.0 surface from APIs added in 6.1.0.
- Partial restoration reports include payload-free `topologyChanges` for
  inserted scopes, scope order, and selection changes. Older encoded reports
  decode with an empty change list; the transition outcome still determines
  whether the reported candidate was applied.
- `RouterTabRestorationTopology` restores a snapshot into the tab catalog an
  application renders now. Restoration stays exact by default, so a snapshot
  written before a tab existed leaves that tab unreachable. Passing a topology
  to `RouterStore.restore`, `RouterStore.restorePartially`,
  `RouterRestorationDriver.init`, or `RouterTestStore` adds the missing scopes.
  Build it with `init(of:)` from a `@Router` enum or `init(catalog:)` from a
  manual catalog. The value carries ordered scope identity only — no routes,
  presentations, badges, store, or view — so reconciliation creates empty
  scopes and cannot move payload into a restored state. A scope the snapshot
  carries is kept exactly; a branch the topology does not name is preserved
  after the current scopes for a later catalog; a selection it no longer names
  falls back to its first scope. Partial restoration reconciles before
  validating, so the application validates the candidate that will be applied.
  A state returned by `RouterSnapshotRecoveryPolicy.use` is never reconciled.
  Render a store restored this way with
  `RouterTabHost(store:catalog:allowingOrphanedBranches:)`; the existing
  `init(store:catalog:)` keeps its exact set match.
- Fix-its for redundant `Route` / `DestinationRoute` conformances and for
  duplicate `@TabItem`, `@Scene`, `@DeepLink`, `@FeatureRoute` and
  `@PresentationResult` markers.


## 6.0.0 - 2026-09-16

- Inspector provides 66 interface strings in English and 15 translated
  languages, with semantic context for translators. Mounted views follow
  SwiftUI locale changes, including existing failure/status messages and
  timestamps; unsupported languages fall back to English. Stable diagnostic
  values and app-owned content are not translated.
- Inspector also reads the unchanged string catalog on SwiftPM toolchains
  that copy rather than compile it, preserving localization for Swift 6.3
  command-line consumers without a generated translation copy.
- Inspector refreshes its native form and split-view boundaries when layout
  direction changes, preventing stale mirrored content and hit regions while
  retaining parent tab identity, captured data, selection, filters, scenario
  state, URL input, and ownership of in-flight execution.
- Inspector recording controls remain individually operable in narrow sidebars.
  Timeline filtering clears hidden selections, shows explicit empty results,
  and never restores a stale detail when a filter is removed.
- Immersive hosts keep a stable native lifetime boundary while their canonical
  content changes. Disappearance callbacks retain the token from appearance, so
  a closing old space cannot dismiss a newly accepted space with the same ID.
- Generated deep-link traversal consumes a one-shot child-entry permit instead
  of nesting an extra TaskLocal scope at every level. This reduces stack use
  while preserving the depth-64/work-1,024 limits, cycle detection, and isolation
  of roots started by application conversions or their child tasks.
- A restored regular window now closes from its own mounted scene context if
  its canonical route disappeared before native reopening finished. This
  prevents a blank native window surviving an approved deferred close even
  when the driver's value-based dismissal ran before reattachment completed.
- Restoration activation, snapshot writes, removals, and stop now share one
  status-publication owner. Late completions cannot hide a newer loading state
  or persistence failure. Initial-restore lifetime, durable command ordering,
  and each operation's caller result remain independent of displayed status;
  automatic saves acquire status ownership only after their debounce ends.
- Independent deep-link lookups inside custom parameter conversions no longer
  inherit a feature's traversal admission, including lookups made by tasks
  created during conversion. Feature cycles and per-traversal limits remain
  enforced. Late snapshot removals no longer overwrite a newer save's progress
  or failure status, while still completing their durable work and reporting
  storage errors to their original caller.
- Durable commands now run in the order the driver accepted them, so a removal
  accepted after a save can no longer be overtaken by that save and leave the
  deleted snapshot or pending link back on disk. A command that never reaches
  storage, such as one whose encode failed, no longer blocks the commands
  behind it, and ordering is per driver: unrelated drivers still write
  concurrently. Retrying an unfinished initial restore no longer depends on the
  displayed status, so a concurrent save — successful or failed — cannot
  consume the restore attempt that never ran. Recursive `@FeatureRoute` graphs
  now terminate in every generated deep-link entry point instead of recursing
  until the stack overflows; a cyclic edge contributes no catalog entries and
  resolves to nothing, while independent branches and a child shared by two
  parents keep working. Generated feature traversal now includes the root and
  enforces per-call depth and work budgets, so endlessly growing generic
  specializations fail closed instead of crashing. Incomplete catalogs expose
  no partial entries and report a traversal-limit explanation. An explicitly
  stopped initial restore also remains observation-only across later
  detach/attach cycles instead of replaying an old snapshot over newer state.
  A generic router declared inside another type now keeps
  its generic arguments in the generated `Presentation` and `Scene` helpers.
  `@Router` no longer reports E016 or E048 for a same-named instance property
  or for a declaration inside inactive conditional compilation; real
  collisions with the generated static catalogs and nested types are still
  rejected.
- Restoration activation now establishes observation and its starting revision
  when the shared lifetime is reserved, rejects stopped workers and late manual
  claims, and preserves newer navigation across restore completion. Deferred
  expiration tasks are bound to one registration lifetime, so a cancelled
  timer cannot expire a newer request that reuses the same deferral ID.
  `@FeatureRoute` now preserves enclosing-route `Self` payloads in direct,
  nested, and generic routers and permits an associated-value case named
  `routerFeatureCatalog` while retaining E067 for a parameterless conflict.
- History-owned checkpoint moves now finalize from their own terminal event,
  preserve newer navigation, wake record-count waiters, and transfer queued
  deferral ownership before an immediate resume or cancellation can complete.
  Shared restoration activation now follows all mounted or manual owners, so
  cancelling one host cannot stop another live host's automatic saves. Removed
  scene drivers no longer execute immersive effects that were still waiting in
  the shared queue. Presentation factories allocate collision-free local
  bindings and resolve recursive `Self` in the route context. Feature metadata
  moves from `Route.Feature.catalog` to `Route.routerFeatureCatalog`, leaving
  natural feature cases such as `catalog` and same-named instance properties
  available while diagnosing direct generated-member conflicts precisely.
- Restoration cancellation now removes its complete deferred request family;
  immersive restoration serializes native effects and compensates obsolete
  successful opens; partial scene reconciliation preserves each window's
  completed Store ownership. Multiple `RouterHistory` observers now follow
  one another's successful navigation without duplicating their own moves.
  Case-path generation avoids associated-value binding collisions, resolves
  recursive `Self` payloads in the enclosing enum, and preserves conditional
  availability. Scenario source generation rejects the discard identifier
  anywhere a Swift declaration or qualified factory name is required.
- Macro-first hosts and scene/restoration drivers now follow replacement
  application-owned stores and driver leases without retaining stale SwiftUI
  state. History and restoration stop/reset operations cancel their complete
  request families; `RouterHistoryFailure.cancelled` distinguishes a superseded
  move from a permanently stopped history. Restoration cleanup correlates the
  exact initial transition or resumed deferral, so an unrelated restoration
  event cannot release another driver's cancellation ownership.
- Generated deep links now return a URL only when it resolves to the original
  route, including static-path collisions and composed Feature ambiguity, and
  required path values reject empty segments. Conditional `@Routable` and
  `@CasePathable` cases preserve compiler branches, conditional presentation
  diagnostics inspect syntax instead of source text, and scenario source
  factories share strict Swift identifier validation.
- Feature, window, and immersive scopes now carry Store-owned logical lifetime
  tokens through queueing, policy suspension, and deferral rebasing. Stale
  scopes cannot mutate a same-ID replacement Scene or complete another
  Feature's presentation.
- Native Scene failure repair now uses a bounded, lifetime-deduplicated Store
  lane that is not dropped by the application request queue limit and does not
  evict, interrupt, or bypass serialization for ordinary requests.
- Scenario fixture format v7 preserves ownership for ordinary Feature actions,
  presentations, completions, and plans. Older formats fail closed instead of
  replaying a Feature request as an unscoped root action.
- Feature plans containing window or immersive inventory are rejected before
  root extraction, policy admission, or partial mutation.
- `@PresentationResult` factories preserve conditionally compiled availability
  clauses, including nested compiler conditions, and downstream consumers now
  verify both guarded success and unguarded availability diagnostics.
- Feature plans now revalidate their complete nested macro feature ownership at
  executor and resumed-commit boundaries. Scenario fixture format v6 records
  that mapping path; replay and generated tests require resolvers built from
  the same typed mappings and fail closed on missing or duplicate resolvers.
- Pending-link cancellation now follows one logical Store request through
  queueing and arbitrarily repeated policy deferrals, including a resumed
  non-cooperative policy. Cancelling the slot returns the serialized lane
  without allowing a late commit.
- Immersive restoration now distinguishes opened, user-cancelled, failed, and
  stale native results. Failed opens repair only the current canonical
  lifetime, release reservations, and bypass application admission policies.
- `@Router` diagnoses conditional `@FeatureRoute` declarations consistently,
  including conditional attributes and nested qualified spellings.
  `@PresentationResult` factories preserve all case availability attributes.
- Changelog phase checks now share one Bash-only implementation that can run
  in the Ubuntu release-contract job without Swift or ripgrep.
- Feature plans now retain scoped intent through queueing, policy deferral,
  scenario capture, and replay. Rebased plans replace only their owned subtree
  and preserve current sibling navigation and application scene inventory.
- Cancelling a pending-link slot now cancels its owned Store request and blocks
  late commits. Deferred native scene closes restore the authoritative scene,
  dead scope cache entries are weak and bounded, and programmatic requests no
  longer force unrelated native binding reconciliation.

- Pending-link persistence now gives every restore/save/submit/cancel/resume
  operation explicit generation ownership. Caller or driver cancellation
  prevents a late storage load from resurrecting a gated link or overwriting a
  newer operation's status.
- Scenario fixture format v5 records each request's revision precondition and
  cancellation origin. Replay translates revisions relative to its own
  baseline, reproduces queued stale-history outcomes, and distinguishes an
  explicit request cancellation from a deferral `.cancel` decision or an
  unrepresented history lifetime.
- Scenario recording now observes actual active and queued request cancellation
  at the store boundary instead of inferring controls from cancelled terminal
  events. Generated external fixtures cover stale history plus action and
  history deferral-resume cancellation.
- Restoration stop and caller cancellation now cancel the exact owned restore
  request, release its serialized execution lane, and prevent a late policy
  result from committing without cancelling unrelated or newer work.
- Scenario history validation now distinguishes the navigation-only intent from
  its merged exact action. Existing scenes can precede history submission,
  while tampered resumed actions and unrepresented stopped-history lifetimes
  fail preflight before any production request executes.
- Bound caller-driven presentation cancellation and native immersive-space
  disappearance to the exact presentation UUID or scene lifetime that
  originated the request. Deferred/resumed presentation work now cancels its
  active policy race, releases the serialized lane, and rechecks ownership
  before a late non-cooperative policy can commit or defer again.
- Native sheet, cover, and popover dismissal callbacks retain the UUID that
  created their binding, so a delayed system callback cannot remove a newer
  replacement presentation. Presentation detent callbacks use the same guard.
- History rebase now reconstructs its navigation-only plan at executor entry,
  preserving current windows, immersive spaces, badges, and non-conflicting
  presentations even when the resumed request waited in the queue. Conflicting
  presentations and incompatible topology return structured rejections.
- Scenario replay and generated tests now validate the complete request and
  deferral control graph before production execution, rejecting duplicate
  logical submissions, invalid event indices, missing terminals, and invalid
  deferral ownership.
- Scenario replay now registers every actual deferred outcome before
  validation or cancellation can fail, so failure cleanup cannot leave
  replay-owned work able to commit later.
- Macro-generated deep-link catalog witnesses qualify `Swift.String`, allowing
  application route enums to own a payload type named `String` without
  changing its conversion semantics.
- Closed third-review races by propagating cancellation into queue-promoted
  executor tasks, binding typed presentation completion to the exact UUID and
  completion owner, and draining scenario-replay-owned work before failure or
  cancellation returns.
- Scenario replay now rejects a mismatched complete initial state before the
  first request. Inspector scenario failures expose localized payload-free
  categories instead of arbitrary error descriptions or stale raw exports.
- Macro catalog purity now uses runtime type identity, so shadowed standard
  names cannot invoke application converters during read-only analysis.
  Feature URL rendering preserves each parent or child declaration's own
  origin allowlist and round-trips through composed routers.
- Closed the 6.0 review races around feature-scope execution, partial restoration
  cancellation/fallback, synchronous history checkpoints and deferred cursors,
  and test waiter shutdown.
- Scenario fixture format v3 adds route/environment/dependency preflight,
  logical-to-live deferral identity mapping, request-owned terminal validation,
  rejection categories, and separate Swift/JSON generated artifacts.
- Macro catalogs now compose child-feature declarations and matchers under
  stable feature namespaces, reject ambiguous feature instances, and keep the
  default Inspector explanation path free of application conversion code.
- The Inspector deep-link workbench now shares only payload-free structural
  summaries by default and offers an opt-in scenario recording, progress,
  stop/cancel, raw export, and native raw-import workflow.

### Breaking

- InnoRouter is now macro-first: `@Router` unlocks one `RouterStore`, one
  recursive `RouterState`, and one `RouterAction` vocabulary.
- The selectable library products are now only `InnoRouter`,
  `InnoRouterTesting`, and `InnoRouterInspector`. The former granular runtime,
  macro, effects, scene, and spatial libraries are removed from the external
  dependency contract.
- The independent `NavigationStore`, `ModalStore`, `FlowStore`, `AppShellStore`,
  `AdaptiveSplitStore`, and `SceneStore` authorities and their intent/plan
  families are removed from the public API. See the 6.0 migration guide.
- Coordinator callback lifecycles are replaced by exact, result-bearing
  presentations on `RouterStore` and `EnvironmentRouter`.
- Deep-link authentication is now actor-safe: `isAuthenticated` is async and
  `RouterLinkPipeline.decide(for:)` must be awaited.
- Snapshot encoding is now off the main actor, so
  `RouterStore.snapshot(using:)` must be awaited. Terminal `RouterEvent` cases
  also carry their `RouterTransitionContext` directly.
- `RouterTestStore.finish()` is async so it can diagnose and then await
  cancellation of store-owned requests, timers, waiters, and deferrals.
- Native scene actions are available only when the route conforms to
  `RouterSceneRoute`; unsupported scene styles and mismatched immersive IDs
  are rejected instead of entering canonical state.
- The retired 5.x implementation and regression tree is no longer shipped in
  the checkout. Migration evidence remains available in Git history only.
- Custom split-column identifiers and initial native split state now use the
  throwing `RouterTwoColumnSplitLayout` and `RouterThreeColumnSplitLayout`
  contracts instead of raw host parameters.
- Deep-link hosts and explicit store handling now share
  `RouterLinkExecution`; the duplicate `RouterLinkEvent` vocabulary is removed.

### Added

- Macro-first feature composition now uses `@FeatureRoute`,
  `RouterFeatureMapping`, and `RouterFeatureHost` to project independent route
  modules through one parent store without child authorities.
- `RouterTestRuntime`, virtual time, correlated request handles, and strict
  pending-work diagnostics make timeout, queue, cancellation, and deferral
  tests deterministic.
- App-validated partial restoration keeps valid sibling state, reports every
  removal or replacement, and rejects stale validation commits.
- `inspectorCatalog: true` generates a payload-free deep-link catalog and
  explanation path consumed by the Inspector URL workbench.
- Explicit scenario capture separates observations from developer-authored
  expectations and emits real `RouterTestStore` Swift Testing source only for
  complete, bounded fixtures.
- `RouterHistory` adds bounded navigation-only back/forward and named
  checkpoints while preserving modal, badge, and scene lifetime state.

- Public API extraction now includes every module re-exported by the umbrella,
  including Apple system integrations, and a separate per-product symbol
  budget prevents baseline regeneration from silently expanding the surface.
- Fixed-seed state-machine, malformed-input, event-stream, and object-lifetime
  suites now back the canonical invariants. Release publication also requires
  independent Thread Sanitizer and Address Sanitizer jobs.
- The performance workflow now records seven release-mode samples: reducer,
  snapshot, deep-link, Inspector, scenario capture off/on, history-capacity,
  and catalog-size throughput, in a validated JSON trend artifact.
- Coverage keeps the portable 85% gate and now also uploads a comprehensive
  all-library LCOV report plus per-component JSON visibility for native hosts,
  macro bootstrap code, and every previously floor-excluded source.
- A real downstream migration gate now builds the exact published 5.2.1
  `NavigationStore` scenario and its macro-first 6.0 `RouterStore` replacement,
  then fails if their expected final navigation behavior differs.
- `RouterObservability.signposts` exposes payload-free transition intervals to
  Instruments, and `InnoRouterVersion.current` supplies one release identity
  for application and support diagnostics.
- `RouterSnapshotMigration.codable` turns adjacent snapshot upgrades into
  compiler-checked old-payload-to-new-payload transforms.
- Inspector can export a deterministic `RouterInspectorDiagnosticBundle` with
  platform and framework identity around its redacted timeline; bookmark order
  is stable across runs.
- `RouterActionSequence` adds versioned, deterministic action fixtures that
  replay through the production reducer, policy, and event pipeline in
  `RouterTestStore`.
- `RouterActionStep` preserves per-action provenance, animation, request keys,
  and deferral context during serialization and policy-aware sequential replay.
- Inspector reopens diagnostic bundles in the Recorder and native view,
  rejects unsupported formats and duplicate envelope keys, enforces import
  limits before entry decoding, and clears stale timing on session replacement.
- Snapshot validation rejects nonpositive schema versions and out-of-range
  migration definitions without integer overflow. Signpost intervals close
  exactly once on all terminal outcomes, replacement, and adapter teardown.

- `RouterState` models stacks, presentations, nested tab/split branches,
  selections, badges, regular windows, and immersive state in one validated
  value. `RouterScope` provides stable read-only subtree projections.
- `RouterStore` runs a pure reduce → async policy prepare → atomic commit
  pipeline with typed busy, rejection, cancellation, and stale outcomes.
- `RouterPlan` is the shared exact-state value for transactions, deep links,
  and restoration.
- `RouterSnapshotCodec` adds deterministic versioned snapshots, adjacent
  migrations, typed failures, and explicit fallback provenance.
- Result-bearing presentation distinguishes returned values, interactive
  dismissal, caller cancellation, and policy rejection.
- `RouterLinkPipeline` maps admitted URLs directly to complete plans and can
  retain an authentication-gated plan without partial navigation.
- `RouterTabHost` keeps independent tab histories inside the same store.
  `@Router` supports mixed `@TabItem` roots and ordinary destinations and
  generates stable case-name scope identifiers.
- `RouterTestStore` asserts the production transition lifecycle host-lessly.
- `InnoRouterInspector` records a bounded correlated timeline with structural
  before/after summaries and route-payload redaction by default.
- The pre-release candidate includes the planned 6.1 capability set: FIFO
  request scheduling, atomic `RouterPlanBuilder` transactions, semantic
  transition source/animation metadata, popovers and presentation options,
  macro-generated typed presentation requests, and system-binding
  reconciliation after rejected transitions.
- `@Scene` now forms a partial window/immersive catalog on the same `@Router`
  enum, and `RouterSceneDriver` reconciles committed scene state with native
  SwiftUI scene actions. Regular windows preserve their exact UUID through
  value-based `WindowGroup` open and dismissal actions; scene lifecycle
  modifiers feed interactive closure back into the store and reopen a scene
  whose system-originated dismissal is rejected by policy.
- App Intent URL generation and universal-link-only Handoff continuation share
  the canonical deep-link plan pipeline. UIKit and AppKit hosting bridges reuse
  the application-owned `RouterStore`.
- The optional Inspector adds search, payload-redacted state trees, structural
  diffs, JSON export, and non-mutating pure-reducer replay previews.
- The pre-release 6.2 capability set adds `@EnvironmentRouterState` and its
  narrow read-only projection, explicit pending-link replacement/cancellation/
  continuation, and an opt-in `RouterRestorationDriver` with atomic file
  storage and scene-phase flushing.
- Inspector sessions can now be imported, stepped, and compared without a live
  store. `RouterTestStore` accepts transition context and exact plans and adds
  snapshot, restoration, unchanged-event, and complete-state assertions.
- The best-effort 6.3 capability set adds payload-safe `RouterObservability`
  adapters for unified logging or app-owned metrics and a typed
  `RouterShortcutCatalog` shared by concrete application App Intents.
- Regular windows and immersive spaces now retain their own recursive
  navigation nodes in canonical state. `@Scene` generates typed `Route.Scene`
  requests, while `RouterWindowHost` and `RouterImmersiveSpaceHost` render the
  exact scene-local stack and presentation lifetime.
- `RouterSplitState` and `RouterThreeColumnSplitHost` add validated two- and
  three-column topology, independent column histories, visibility, and compact
  column preference.
- Atomic `pushIfNeeded`, `backOrPush`, and `replaceTop` actions avoid common
  read-then-write races. Semantic request keys add keep-first and
  replace-pending coalescing without disturbing unrelated FIFO requests.
- Policies can defer any transition, release the execution lane, and resume,
  reject, or cancel explicitly. Resume is revision-safe by default, with an
  opt-in rebase strategy, and awaited presentation results survive deferral.
- Presentation state now includes selected detent, background/content
  interaction, and corner radius. `@TabItem` adds selected images and native
  search-tab roles.
- `RouterPendingLinkPersistenceDriver` adds versioned, atomic persistence for
  the exact pending authentication continuation at an app-selected location.
- Inspector sessions now preserve bookmarks and correlated timing, compare
  arbitrary captured states, pause on terminal rejection, and import JSON
  snapshots through the native file importer.
- `RouterPlatformCapabilities` declares the exact native feature contract for
  every supported Apple platform. Presentation and tab fallbacks emit
  deduplicated `platformAdapted` events that observability and Inspector expose
  without route payloads.
- Platform runtime tests now execute the same capability and adaptation
  contract on iPhone, iPad, Mac Catalyst, tvOS, watchOS, and visionOS.
- Request admission is now explicitly bounded: callers can choose queue
  overflow behavior, set a policy timeout, and bound or expire unresolved
  deferrals with typed eviction, capacity, and expiry outcomes.
- `RouterTabCatalog` and `RouterSceneCatalog` add throwing structural
  validation for advanced manual conformances while keeping `@Router` as the
  default catalog producer.
- Inspector JSON import now preflights encoded bytes and top-level entry count
  before full decoding. Platform CI emits and verifies library-evolution
  interfaces for all three public products on every floor, including Mac
  Catalyst.

### Fixed

- Slow restoration loads cannot overwrite a newer committed revision, failed
  activation can be retried, stale debounce tasks cannot discard newer saves,
  and snapshot encoding no longer blocks the main actor.
- Regular-window UUIDs cannot be reused for a different route. Scene dispatch
  rechecks revision ownership around native async operations and rolls back a
  failed open through a non-rejectable, revision-checked system repair instead
  of leaving an unrepresented canonical scene.
- `@EnvironmentRouterState` tracks its narrow path, presentation, selection,
  badge, window, and immersive projections instead of invalidating every
  reader for every router mutation.
- Default Inspector exports redact scope identifiers, native window UUIDs, and
  immersive identifiers while using collision-free structural node IDs.
- Cancellation no longer retains arbitrary unknown request identifiers, and
  observability adapters report the real source of terminal transitions.
- Slow pending-link loads cannot overwrite a newer in-memory submission, and
  concurrent saves converge on the latest slot generation.
- A typed presentation deferred by policy now keeps its original result waiter
  alive through approval and completes it on deferred rejection or cancellation.
- Split hosts no longer force-unwrap custom three-column topology, and platform
  adaptation deduplication keeps a bounded recent-event history.
- Policy deferral diagnostics are informational instead of being classified as
  rejections. Scope refresh invalidates only the exact system-reconciled
  subtree, and AppKit-only hosting code no longer leaks into Mac Catalyst.
- Caller cancellation now terminates timed policy preparation immediately even
  when the policy itself does not cooperatively observe cancellation.

## 5.2.1 - 2026-07-21

### Fixed

- `InnoRouterSpatial` now compiles for visionOS Release builds with Swift 6.3.
  `SceneStore` no longer declares a redundant actor-isolated no-op deinitializer
  that could crash the optimizer, and both local and hosted platform gates now
  exercise the optimized Spatial configuration.

## 5.2.0 - 2026-07-21

### Changed

- Large store implementations are now split by responsibility: navigation
  path reconciliation, modal flow journals, and flow observation/commit logic
  live in focused internal extensions. The public API and runtime behavior are
  unchanged.

### Added

- `RouterModalHost` now handles generated `@DeepLink` routes automatically,
  presenting them as `.sheet` by default. A source-compatible
  `deepLinkStyle:` initializer selects one host-wide sheet or cover policy
  without requiring an app-owned `onOpenURL` bridge.
- Hand-rolled push, flow, and effect-handler deep-link pipelines now offer an
  explicit `DeepLinkOriginPolicy`. Use `.allowlisted(schemes:hosts:)` for
  external entry points and `.trustedInProcess` only for URLs constructed by
  the current process. Existing optional-allowlist initializers remain source
  compatible while examples and DocC use the explicit policy path.

### Fixed

- `StateRestorationAdapter` now emits a privacy-preserving OSLog warning when
  restoration fails and no custom `onRestorationFailure` callback is supplied.
  The existing callback remains the override point for app-specific recovery.
- Allowlisted deep-link entry points now reject URLs containing user-info or an
  explicit port before route matching. Generated `@DeepLink` pipelines and
  hand-built pipelines therefore apply the same canonical-origin policy;
  `.trustedInProcess` remains the explicit opt-out for app-created URLs.
- Flow navigation previews now reject commands when any navigation step fails,
  discard the partial preview, and report the refusal through the existing
  `FlowRejectionReason.middlewareRejected(debugName:)` surface instead of
  committing a partially applied flow state.
- Navigation and flow state restoration now validate the complete decoded
  snapshot before replacing live state. Middleware rewrites, invalid paths,
  and partial execution failures leave the previous state unchanged.
- Macro-first modal hosts now emit package diagnostics when generated
  deep-link presentation is cancelled, while preserving a caller-provided
  modal event handler and leaving externally owned modal hosts untouched.
- The source-compatible `FlowStore(initial:)` fallback now emits a typed-reason
  OSLog warning before coercing an invalid initial path to empty. External
  inputs should continue to use the throwing `FlowStore(validating:)` path.
- `StateRestorationAdapter` now reapplies the destination
  `NavigationStore`'s one-shot `RouteStackValidator` before adopting a decoded
  stack, preserving the previous state and reporting a restoration failure for
  invalid rooted or duplicate snapshots.
- `DeepLinkMatcherConfiguration.default` now supplies the package OSLog logger,
  so its `.debugWarnings` mode emits structural matcher diagnostics instead of
  silently requiring callers to inspect the diagnostics array.

## 5.1.0 - 2026-07-19

### Added

- `ModalStore.replaceCurrent(_:style:)`, `dismissCurrent()`, and
  `dismissAll()` now return the effective `ModalExecutionResult` as a
  `@discardableResult`, matching the outcome reporting `present(_:style:)`
  already offered. Callers can observe middleware cancellations or no-ops
  without subscribing to the event stream; existing call sites compile
  unchanged. `ModalTestStore` forwards the same results (and `present`
  now forwards `ModalPresentResult`), and gains a `replaceCurrent`
  forwarder so the test surface mirrors the production store.

### Fixed

- Off visionOS, invoking `SceneRouterActions` (`open`, `dismissWindow`,
  `dismissImmersive`) now always logs and degrades to a no-op instead of
  applying `EnvironmentMissingPolicy`. A scene authority can never be
  published on those platforms, so the previous default (`.crash`) trapped
  shared multiplatform view code for a wiring error that does not exist.
  On visionOS the policy behavior is unchanged.
- Tab-badge diagnostics now log under the package-wide
  `io.innosquad.innorouter` subsystem instead of a stray
  `com.innosquad.InnoRouter`, so one `log stream` predicate captures all
  InnoRouter diagnostics.

## 5.0.0 - 2026-07-17

### Breaking

- The minimum supported Swift version is now 6.3
  (`swift-tools-version: 6.3`), aligned with `swift-syntax` 603.x and the
  Xcode 26.6 / Swift 6.3 release gates. Consumers building with Swift 6.2 must
  upgrade their toolchain before adopting InnoRouter 5.0.
- `RouterTab.title` is now `LocalizedStringResource` instead of `String`, and
  `@TabItem` title literals generate that resource directly. Manual
  `RouterTab` conformances should return localizable literals (or explicit
  resources) so native tab labels participate in the app's string catalog.
- `NavigationStoreConfiguration.pathReconciler`, the
  `NavigationPathReconciling` protocol, and the public
  `NavigationPathReconciler` implementation are removed. SwiftUI path
  reconciliation is now one framework invariant; customize non-prefix repair
  through `NavigationPathMismatchPolicy.custom` instead of replacing the
  prefix-reduction algorithm.
- The default `InnoRouter` umbrella now includes and re-exports
  `InnoRouterMacros`. A standard app target therefore resolves the compiler
  plugin and uses `import InnoRouter` for both runtime APIs and macros. Targets
  that deliberately need a macro-free dependency surface should depend on a
  granular product such as `InnoRouterCore`, `InnoRouterSwiftUI`, or
  `InnoRouterDeepLink` instead.
- visionOS scene routing and ornaments now ship in the opt-in
  `InnoRouterSpatial` product. Add that product dependency and
  `import InnoRouterSpatial` at spatial call sites. `ScenePresentation`,
  `ImmersiveStyle`, `VolumetricSize`, and `OrnamentAnchor` moved out of
  `InnoRouterCore`; `SceneStore`, its contracts, and the scene/ornament view
  modifiers moved out of `InnoRouterSwiftUI`. The `InnoRouter` umbrella does
  not re-export Spatial, keeping non-spatial apps free of that surface.
- `SceneDeclaration` is now factory-only and `SceneRegistry` is opaque after
  construction. Build declarations with `.window`, `.volumetric`, or
  `.immersive`, then pass the registry to `innoRouterSceneHost` and
  `innoRouterSceneAnchor`. Raw declaration fields, `Kind`, the raw initializer,
  registry storage, and lookup methods are no longer public. Reuse stable scene
  identifier constants in the registry and matching SwiftUI scene declarations.
- The visionOS spatial surface now exposes only app-facing authority.
  `SceneHost` and `SceneAnchor` are implementation details behind
  `View.innoRouterSceneHost` and `View.innoRouterSceneAnchor`;
  `SceneStore.pendingIntent`, `completeOpen`, `completeDismissal`, and
  `completeRejection` were host-dispatch plumbing and have been removed.
  The unattached `innoRouterSceneHost(_:scenes:)` overload is also removed;
  every host now identifies its containing route, and window/volume hosts pass
  the value-based `WindowGroup` instance ID so lifecycle inventory stays exact.
  Apps should issue requests through `SceneStore`, observe `events`, and attach
  the public view modifiers instead of driving dispatch completion directly.
- Middleware handles are now issued only by store registration operations.
  `NavigationMiddlewareHandle()` and `ModalMiddlewareHandle()` are no longer
  public, and the redundant `middlewareHandles` snapshots are removed from
  both stores. Keep the handle returned by `addMiddleware` / `insertMiddleware`,
  or read handles and debug labels together through `middlewareMetadata`.
- `NavigationStoreConfiguration.engine` and its initializer argument are
  removed. `NavigationEngine` is stateless and had no interchangeable
  implementation, so every `NavigationStore` now creates the same engine
  internally. Direct `NavigationEngine` use remains public for command-model
  validation and standalone state transitions. For the same reason,
  `NavigationCommand.validate(on:using:)` and `canExecute(on:using:)` remove
  their redundant `using:` argument; call `validate(on:)` or `canExecute(on:)`,
  or invoke `NavigationEngine.apply(_:to:)` directly when applying a sequence
  against one mutable preview stack.
- `DebouncingNavigator.inner` is now private. Keep the wrapped navigator at
  the composition site when immediate execution or state inspection is also
  required, instead of reaching through the debounce wrapper.
- `.whenCancelled(primary, fallback:)` now evaluates each attempted leg behind
  a separate savepoint. If the fallback also fails or is cancelled, its partial
  state is discarded, the original snapshot remains authoritative, and no
  `.changed` event is emitted. Transaction results now retain effective engine
  attempts from both primary and fallback, including discarded attempts when
  the fallback commits. Transaction leg selection still uses preview results so
  `didExecute` remains commit-only; a post-commit result fold changes reporting
  but cannot undo the commit or reopen fallback selection.
- `executeTransaction([])` now returns `isCommitted == false`, matching the
  existing empty `.sequence([])` and empty batch failure semantics. Its
  `failureIndex` remains `nil` because no command ran. Concrete commands with
  empty payloads keep their established meanings: `.pushAll([])` is a
  successful no-op and `.replace([])` successfully clears the stack.
- The duplicate Umbrella `DeepLinkCoordinating` protocol and
  `DeepLinkCoordinationOutcome` enum are removed. Coordinator-based apps now
  add the opt-in `InnoRouterEffects` product and own one
  `DeepLinkEffectHandler`, created with `init(pipeline:navigator:)`.
  Migrate `handleDeepLink(_:)` to `handle(_:)`,
  `resumePendingDeepLinkIfPossible()` to `resumePendingDeepLink()`, and the
  old outcome type to `DeepLinkEffectHandler.Result`. Pending state is
  read-only through the handler; use `restore(pending:)` or
  `clearPendingDeepLink()` for explicit writes. The handler snapshots its
  pipeline at initialization, so keep live authentication or policy state in
  the pipeline's closures and mirror returned results into coordinator state
  when Observation integration is required.
- `FlowPlanApplyResult.rejected` and
  `FlowDeepLinkEffectHandler.Result.applicationRejected` now carry the exact
  `FlowRejectionReason`. Custom `FlowPlanApplier` conformers must return a
  reason for every rejection, and exhaustive result patterns must accept the
  new payload. Reentrant `FlowStore.apply(_:)` calls now report the new
  `.reentrantApply` reason instead of an unclassified rejection.
- Push-only deep-link outcomes add
  `.executionFailed(plan:batch:)`. `DeepLinkEffectHandler` now reserves
  `.executed` for batches whose commands all succeed; middleware cancellation
  or a runtime command failure returns the new case with any partial state and
  per-command results. Update exhaustive switches to handle
  `.executionFailed`. Preflight failures remain `.applicationRejected` and do
  not execute the batch.
- `NavigationEffectHandler` now exposes only result-bearing command, batch,
  transaction, and guarded execution methods. The result-discarding `push`,
  `pop`, `popToRoot`, and `replace(with:)` wrappers are removed; call
  `execute(_:)` with the corresponding `NavigationCommand` and inspect its
  result. The two batch overloads are folded into
  `execute(_:stopOnFailure:)`, whose default remains `false`, so existing
  batch call syntax is unchanged. The unused `canExecuteSequentially(_:)`
  helper and public `state` mirror are also removed. Retain the injected
  navigator when its state must be read independently, and use
  `NavigationPlan.validationFailure(on:)` when preflighting a deep-link plan.
- Both deep-link effect handlers replace duplicate throwing and nonthrowing
  `resumePendingDeepLinkIfAllowed(_:)` overloads with one `async rethrows`
  method. Existing throwing and nonthrowing call sites keep the same syntax.
- The source-compatibility `InnoRouterNavigationEffects` and
  `InnoRouterDeepLinkEffects` products and modules are removed as planned for
  the 5.0 boundary. Their handlers, effect protocols, and DocC articles now
  live directly in the single `InnoRouterEffects` product. Replace either
  legacy import and any explicit package product dependency with
  `InnoRouterEffects`; the public type names and runtime behavior are
  otherwise unchanged.
- Store observation configuration is consolidated into one callback per
  authority. `NavigationStoreConfiguration` removes `onChange`,
  `onBatchExecuted`, `onTransactionExecuted`, `onMiddlewareMutation`, and
  `onPathMismatch`; `ModalStoreConfiguration` removes `onPresented`,
  `onDismissed`, `onReplaced`, `onQueueChanged`, `onCommandIntercepted`, and
  `onMiddlewareMutation`; and `FlowStoreConfiguration` removes
  `onPathChanged` and `onIntentRejected`. Migrate each group to its
  configuration's `onEvent` callback and switch over `NavigationEvent`,
  `ModalEvent`, or `FlowEvent`. The existing `events` `AsyncStream` remains
  the asynchronous observation surface. `FlowStoreConfiguration.onEvent`
  also receives inner-store activity as `.navigation(...)` and `.modal(...)`,
  so one callback can observe the complete flow without separately wiring
  the nested configurations. This is a 5.0 source-breaking change; no
  compatibility callback shims are provided.
- The duplicate public telemetry sink hierarchy is removed. This includes
  `NavigationTelemetrySink`, `ModalTelemetrySink`, `FlowTelemetrySink`, their
  `Any*TelemetrySink` erasers, the public `OSLog*TelemetrySink` adapters, and
  each store configuration's `telemetrySink` property and initializer
  argument. Use `onEvent` for synchronous analytics and diagnostics, consume
  `events` for asynchronous observation, and supply `logger` on navigation or
  modal configuration when the framework's private OSLog summaries are
  sufficient. These paths now observe one canonical event delivery instead of
  receiving duplicate callback and sink fan-out.
- The type-specific SwiftUI environment wrappers and mutable storage tables are
  removed. Replace `@EnvironmentNavigationIntent`, `@EnvironmentModalIntent`,
  and `@EnvironmentFlowIntent` with one `@EnvironmentRouter`. Use its named
  `go`, `back`, `sheet`, `cover`, and dismissal actions for ordinary routing;
  use `send(_:)` for explicit navigation or modal intents and `send(flow:)` for
  flow-only intents such as `reset`. `NavigationStore.intentDispatcher`,
  `ModalStore.intentDispatcher`, and `FlowStore.intentDispatcher` are now
  framework implementation details; advanced owners call each store's public
  `send(_:)` API directly. The nearest host for a route type replaces that
  route's complete authority, so a unified stack-plus-modal route belongs in
  `RouterHost` or `FlowHost`; independently owned surfaces should use distinct
  route enums. Environment resolution is now lazy: the configured
  `EnvironmentMissingPolicy` reports a missing host, mismatched route, or
  unsupported capability when a router action is invoked, not merely when the
  property wrapper is read.
- `FlowCoordinator` and `FlowCoordinatorView` are now
  `StepCoordinator` and `StepCoordinatorView`, clarifying that this
  helper owns checklist progress rather than navigation/modal state.
  The separate `FlowStep.index` contract is removed; step order now
  follows `Step.allCases`, including a manually supplied non-empty,
  unique order. The unused `Result`, `onComplete`, and
  `complete(with:)` protocol requirements are also removed so
  completion remains app-owned.
- `DeepLinkParser`, `DeepLinkPattern`, and their nested result types
  are now implementation details behind `DeepLinkMatcher` and
  `DeepLinkMapping`. The unused `DeepLinkable` protocol is removed.
- `DeepLinkMatcher`, `DeepLinkMapping`, and `DeepLinkMappingBuilder` now
  describe their `Sendable` output directly. Single-route matchers continue
  to use `DeepLinkMatcher<AppRoute>`; composite matchers now use
  `DeepLinkMatcher<FlowPlan<AppRoute>>`. The duplicate
  `FlowDeepLinkMatcher`, `FlowDeepLinkMapping`, and
  `FlowDeepLinkMappingBuilder` types, including their array-only
  initializers, are removed. Dynamic mappings remain supported through
  array expressions or `for` statements in the shared result builder; no
  compatibility aliases are provided.
- Deep-link pipelines and effect handlers now expose outcomes instead of
  their injected implementation state. The configuration stored by
  `DeepLinkPipeline` and `FlowDeepLinkPipeline`,
  `DeepLinkEffectHandler.navigationHandler`, and
  `FlowDeepLinkEffectHandler.pipeline` are no longer public. Pass all
  configuration through the existing initializers; retain any matcher,
  pipeline, navigator, or store separately when it must be reused; and inspect
  `decide`, `handle`, or `resumePendingDeepLink` results for execution
  outcomes.
- Output-only deep-link values no longer expose public construction or
  duplicate convenience state. `DeepLinkParameters` and
  `NavigationPlanValidationFailure` are created by the matcher and plan
  validator, respectively; `DeepLinkParameters.firstValuesByName` is removed
  in favor of `firstValue(forName:)` for named access or
  `valuesByName.compactMapValues { $0.first }` for the full projection; and
  both effect handlers remove
  `hasPendingDeepLink` in favor of `pendingDeepLink != nil`. The unused
  `RouterEffect` marker is removed; effects that support both operations can
  conform directly to `NavigationEffect` and `DeepLinkEffect`.
- Output-only SwiftUI diagnostics no longer expose public memberwise
  construction. Middleware metadata and mutation events, path-mismatch events,
  and state-restoration failures remain public readable values emitted by their
  owning stores and adapters, but their initializers are now framework-only.
- The unused `NavigationExecutionResult` protocol is removed. No framework API
  accepted the abstraction, so generic conformance added public surface without
  reducing call-site work. Use `NavigationBatchResult` or
  `NavigationTransactionResult` directly; both concrete results retain
  `isSuccess`, and transaction code can continue to use `isCommitted` when the
  commit-specific spelling is clearer.
- The unused `FlowStateReading` protocol is removed. Read flow state directly
  from `FlowStore`; its `path`, `navigationPath`, `currentModalRoute`,
  `currentModalPresentation`, and `hasModalTail` projections remain public with
  the same behavior.
- `StoreObserver`, `StoreObserverSubscription`, and the three `observe(_:)`
  adapters are removed. Capture `NavigationStore.events`, `ModalStore.events`,
  or `FlowStore.events` before starting a lifecycle-owned task so the subscriber
  is registered synchronously; cancelling that task ends the subscription.
  `FlowStore.events` continues to wrap its inner navigation and modal events.
- Child result handoff moves from `Coordinator.push(child:)` to the structured
  `ChildCoordinator.waitForResult() async -> Result?` operation. Replace
  `let task = parent.push(child: child)` plus `await task.value` with
  `await child.waitForResult()`. The result-only helper no longer requires the
  owning feature to conform to `Coordinator`, and its name no longer implies
  that it presents a view. Cancellation follows the calling task, keeps the
  child alive through the handoff, invokes `parentDidCancel()` exactly once
  when cancellation wins, and removes installed completion callbacks before
  returning. If the handoff needs an independently cancellable lifetime,
  create and retain an app-owned `Task` around the `await`; keep the child
  itself in the app state that presents its view.
- `LifecycleAware` and `LifecycleSignals` are removed. No framework host ever
  fired the advertised teardown callback, and the parent-cancellation callback
  duplicated `ChildCoordinator.parentDidCancel()`. `ChildCoordinator` no longer
  requires a `lifecycleSignals` stored property. Move
  `lifecycleSignals.onParentCancel` cleanup into `parentDidCancel()`; app-owned
  feature or scene lifetime remains responsible for any broader teardown.
- `ChildCoordinatorTaskTracker` is removed. Child coordinators should retain
  their app-owned `Task` handles directly and cancel them from
  `parentDidCancel()`; `waitForResult()` invokes that hook when caller
  cancellation wins. `activeCount` and automatic deinit cancellation
  bookkeeping are no longer framework-provided.
- `AnyNavigator` and `AnyBatchNavigator` are removed. Pass a concrete
  `NavigationStore` directly to the generic effect and deep-link handlers, or
  make app boundaries generic over `Navigator`, adding
  `NavigationBatchExecutor` and `NavigationTransactionExecutor` only where
  batch or transaction execution is required. Replace the erased convenience
  methods with `execute(.push(...))`, `execute(.pop)`,
  `execute(.popToRoot)`, or `execute(.replace(...))`.
- The unused `FlowNavigating` forwarding protocol is removed. Flow owners
  should keep a `FlowStore` directly and dispatch with `send(_:)` or
  `apply(_:)`; `FlowHost` publishes the store's capabilities through the
  unified environment router.
- `DeepLinkPipeline` now accepts a `DeepLinkMatcher` through its canonical
  `matcher:` initializer. The old `resolve:` initializer and nested `Resolver`
  type alias are removed. Migrate `resolve: { matcher.match($0) }` to
  `matcher: matcher`; use the explicitly named `customResolver:` initializer
  only for arbitrary URL-to-route closures. No compatibility overload is
  provided.
- `InnoRouterTesting` removes the legacy `NavigationTestEvent`,
  `ModalTestEvent`, and `FlowTestEvent` aliases. Test stores now expose the
  canonical `NavigationEvent`, `ModalEvent`, and `FlowEvent` types directly;
  replace explicit alias annotations with those production event names.
- `InnoRouterTesting` replaces the terminal-sounding
  `expectNoMoreEvents()` checkpoint with `assertNoPendingEvents()`.
  The renamed method reports and consumes only the current queue
  snapshot. `finish()` is now the sole terminal operation: it drains
  the final snapshot, is idempotent, and reports the first event emitted
  after completion even when exhaustivity is `.off`. Migrate end-of-test
  calls to `finish()`; use `assertNoPendingEvents()` only for checkpoints
  between test phases.

### Added

- A task-oriented 4.x-to-5.0 migration guide consolidates dependency, host,
  environment, observation, Effects, deep-link, Spatial, coordinator, and test
  migrations. Every localized README now links to the same canonical guide.
- `@Router` is the macro-first SwiftUI entry point. Developers declare an enum
  and one `var destination: some View` switch; the macro supplies `Route` and
  `DestinationRoute` conformance, `@MainActor`, `@ViewBuilder`, and the host
  witness. Invalid attachment, missing or malformed destinations, conflicting
  manual witnesses, empty routers, and redundant conformance now produce
  stable compiler errors or warnings at the declaration site.
- `RouterHost` owns one local `FlowStore` for stack and modal routing, while
  `@EnvironmentRouter` exposes short typed actions such as `go`, `back`,
  `sheet`, and `dismiss` to descendants. Applications that need external store
  access, restoration, middleware mutation, or deep-link orchestration use
  `FlowHost(store:)`; stack-only external ownership remains available through
  `NavigationHost(store:)`.
- `RouterModalHost` provides a modal-only local authority, and
  `RouterSplitHost` owns detail-stack plus modal authority for supported split
  layouts. Both keep the route enum and `@EnvironmentRouter` action model used
  by `RouterHost`; `RouterSplitHost` is explicitly unavailable on watchOS,
  where SwiftUI has no `NavigationSplitView`.
- `@TabItem` adds literal title and system-image metadata to every case of an
  `@Router` enum, generating `RouterTab` and `CaseIterable` conformance.
  `RouterTabHost` then owns native tab selection and badge state locally while
  descendants select tabs and update badges through `@EnvironmentRouter`.
- `@DeepLink` gives `@Router` enums a typed, fail-closed `DeepLinkRoute`
  resolver from literal scheme, host, and path declarations. Generated
  matching uses deterministic specificity precedence—literal paths, typed
  parameters, then terminal wildcards—and emits compiler diagnostics for
  invalid origins, payload mismatches, conditional mappings, and overlapping
  normalized patterns. A mapping fully covered by an earlier generated
  conversion is an error; mappings with distinct, potentially reachable typed
  conversion rules are ordered fallbacks and emit a warning.
- Macro-first hosts now consume those generated resolvers automatically:
  `RouterHost` and `RouterSplitHost` push one resolved route, while
  `RouterTabHost` selects one resolved tab. Nested hosts arbitrate one incoming
  URL in favor of the shallowest matching authority inside the selected scene;
  multi-window scene selection, modal style, authentication, pending replay,
  and multi-step plans remain explicit.
- `@EnvironmentSceneRouter` exposes one route-aware spatial action facade from
  both `innoRouterSceneHost` and `innoRouterSceneAnchor`. `open(_:)` selects the
  declared window, volumetric, or immersive behavior automatically and returns
  an optional request handle; `dismissWindow(_:)` preserves multi-window
  identity, while `dismissImmersive()` follows SwiftUI's active-space model.
  `SceneStore.openImmersive` now returns the same request handle as the other
  open methods.
- `@SceneRouter` and case-level `@Scene` add macro-first spatial scene
  declarations in the opt-in `InnoRouterSpatial` product. Every parameterless
  case declares `.window`, `.volumetric(...)`, or `.immersive(...)` metadata
  with an optional stable `id`, while one `var destination: some View` supplies
  generated `DestinationRoute` conformance and the complete `AppScene.scenes`
  tree. The first case remains launch-preferred, while every live generated
  scene participates in host election so a survivor can reopen any declaration
  after the launch scene closes. Immersive-first launch contracts require an
  explicit acknowledgement. Invalid scene inventories and generated-member
  conflicts fail at compile time with stable diagnostics.

### Changed

- GitHub Release notes are now rendered from the exact tagged changelog
  section, include versioned DocC and major-migration links, and retain GitHub's
  generated commit notes below that curated release contract.
- Every external GitHub Action reference is pinned to an immutable commit SHA;
  Dependabot continues to surface reviewed version updates without allowing a
  mutable major tag to change release behavior between runs.
- Repository rulesets now prevent `main` history rewrites and tag mutation or
  deletion while preserving normal direct fast-forward development. Immutable
  Releases, Dependabot security updates, secret scanning, and push protection
  are enabled for the public repository.
- The compiler plugin no longer depends on the full Core and DeepLink runtime
  graph. Runtime matching and compile-time macro validation now share a small
  package-only pattern grammar target, retaining diagnostic parity while
  reducing clean plugin compile actions and CPU work.
- Modal state transitions, deep-link matching concerns, and router deep-link
  macro analysis/rendering now live in focused implementation files. This is
  an internal responsibility split with no public API or routing behavior
  change.
- A new human-facing `Examples/MacrosExample.swift` mirrors the one-product
  macro smoke with copyable stack, modal-only, split-detail, native-tab, and
  one-route deep-link compositions using `@EnvironmentRouter`.
- Macro-first flow rejection logs now identify the owning `RouterHost` or
  `RouterSplitHost` surface. Missing spatial authority diagnostics lead with
  the generated `<Route>.scenes` wiring and keep manual scene hosts and anchors
  as the advanced recovery path.
- The one-product macro-first consumer smoke now compiles `RouterHost`,
  `RouterModalHost`, `RouterSplitHost`, `RouterTabHost`, `@EnvironmentRouter`,
  generated tab metadata, and generated deep-link resolution across the
  supported platform matrix. The parity gate keeps that coverage from
  regressing to a single stack host. The visionOS consumer smoke likewise
  compiles generated scenes plus environment open and dismissal actions.
- Macro, SwiftUI, and Spatial DocC now lead with the macro-first surface for
  stack, modal, split, tab, deep-link, and scene routing. A stable diagnostic
  catalog maps all `E001`-`E049` and `W001`-`W012` codes to concrete recovery,
  while manual Store and host composition is documented as the advanced path.
- All seven localized entry guides now share copyable product installation,
  the same macro-first quick start and surface-selection contract for stack,
  modal, split, tab, deep-link, and Spatial routing, and an accurate split
  between macro-first and advanced examples. Documentation consistency checks
  preserve that structure and macro-first Spatial tutorial discovery, reject
  stale pre-implementation and Spatial product claims, and enforce exact
  one-to-one parity between macro diagnostic definitions in source and
  structured DocC recovery rows.
- Consumer contract gates now resolve SwiftPM dependencies to keep the core
  macro smoke on `InnoRouter` alone, the Spatial smoke on
  `InnoRouterSpatial` alone, and Effects/Spatial outside the default umbrella.
  They also lock each resolved fixture target to its one intended source and
  parse the shared Xcode schemes to require one exact buildable, preventing a
  platform job from compiling the wrong or an empty fixture. Source lint also
  locks `RouterSplitHost` as an explicitly unavailable API on watchOS with
  compiler recovery guidance instead of a callable empty fallback.
- Release publication now resolves strict GA/`rc`/`beta` metadata through one
  SemVer policy, reads release policy from `main`, verifies the exact tag and
  triggering SHA against `main` ancestry, and builds only the resulting
  immutable commit. Pre-release tag pushes complete as validated publication
  no-ops; manual `prerelease=true` dispatch remains the publishing path.
- Release preflight now validates `CHANGELOG.md` from the tag commit. GA cuts
  must empty `Unreleased` and place the tagged version immediately below it;
  pre-releases keep non-empty notes under a leading `Unreleased` section until
  the GA cut; placing it below an existing release is rejected.
- Apple-platform CI now compiles all eight public library products explicitly,
  guards the Swift/Xcode pin matrix, and runs `actionlint` on every pull request
  and branch push. Pull-request concurrency uses the repository-unique PR number
  so identically named branches from different forks cannot cancel one another.
- The documentation snippet gate now depends on every public product and
  compile-checks an `InnoRouterEffects` import/use example, closing the only
  opt-in product coverage gap in the consumer fixture.
- Changelog contributions now edit `CHANGELOG.md` under `## Unreleased`
  directly. The unused `.changes` fragment convention is removed; release cut
  moves those entries under the version/date heading and reopens `Unreleased`.
- The repository's active compatibility policy now describes the 5.x release
  line and reserves new source- or behavior-breaking changes for 6.0. Release,
  contribution, security, workflow, and localized README guidance use the same
  contract while retaining the 4.x migration history as historical context.
- Deep-link matching now parses accepted-size URLs at most once per
  matcher, push-pipeline, or flow-pipeline decision, while preserving the raw
  URL length rejection at each entry point before that entry point parses.
  `DeepLinkMatcher.match`, `DeepLinkPipeline.decide`, and
  `FlowDeepLinkPipeline.decide` previously
  re-parsed the same URL up
  to four times (input-limit checks and pattern walks each parsed
  independently); they now thread a single parsed value through
  content-limit validation and pattern matching. URLs rejected by the
  entry point's raw-length gate are not parsed.
- Package-only execution tracing and middleware cleanup hooks now use
  Swift's `package` access level instead of public SPI declarations.

### Fixed

- Downstream SwiftPM consumers can now build the default macro-enabled
  `InnoRouter` product. The route-pattern grammar is compiled separately for
  the macro host and runtime target, avoiding a build plan that emitted only
  the host module and then failed `InnoRouterDeepLink` with
  `no such module 'InnoRouterPatternSupport'`. A standalone consumer package
  now gates the default macro-first product and the opt-in Spatial product.
- Platform runtime CI no longer links the host-only
  `InnoRouterMacrosPlugin.o` into tvOS or watchOS simulator test bundles.
  Those root-package tests now stay on the macro-free Core/SwiftUI boundary,
  while visionOS links and runs the macro-first Spatial product through the
  independent `ConsumerSmoke` package. This both avoids Xcode's root-package
  dependency flattening and validates the actual downstream product boundary
  without reducing the existing visionOS regression suite.
- The human-facing deep-link example now uses the generated `@DeepLink`
  resolver and automatic `RouterHost` handling. Its previous authentication
  sketch discarded the pending destination and never replayed it after login;
  authenticated, pending, and multi-step policies are now left to the complete
  pipeline and Effects documentation instead of demonstrating a broken partial
  flow.
- `@DeepLink` no longer rejects a reachable typed fallback as an unreachable
  duplicate. Two structurally identical patterns such as `UUID` followed by
  `String` now retain declaration-order matching and emit
  `InnoRouterMacro.W012`; the later mapping runs when the earlier conversion
  returns `nil`. Mappings whose generated parsing conditions are already
  covered by an earlier mapping remain the `InnoRouterMacro.E028` build error.
- Deep-link reachability now treats qualified and unqualified standard parser
  types consistently. An earlier `String` mapping is recognized as accepting
  every captured value just like `Swift.String`, while pairs such as `Int` and
  `Swift.Int` no longer produce a misleading typed-fallback warning for the
  same parser.
- Swift 6.3 CI jobs now run on the `macos-26` runner image and pin Xcode 26.6.
  The previous `macos-15` / Xcode 26.3 combination selected Swift 6.2.4 and
  rejected the package manifest before tests, DocC, coverage, performance, or
  platform gates could run. The visionOS discovery floor also follows Xcode
  26.6's function-level `xcresult` summary while parameterized test iterations
  remain validated by the test result itself.
- Performance smoke measurements now alternate small/large input order, report
  median timings, and gate scaling on the median of five pair ratios instead of
  dividing two independently aggregated medians. Transient runner preemption no
  longer masquerades as an input-scaling regression, while a slowdown present
  in at least three of five pairs still fails the unchanged ratio and
  absolute-time budgets. Failed runs also preserve the JSON report and print
  every regressed sample instead of exiting before diagnostics. Deterministic
  self-tests cover tolerated outliers and threshold/cap boundaries, while the
  wrapper rejects empty, incomplete, or internally inconsistent reports.
- Reopening an already-active immersive scene with the same route and style now
  reuses its presentation identity. A successful duplicate open can no longer
  replace the store's active UUID while the live SwiftUI root still owns the
  previous UUID, so lifecycle teardown reliably removes the scene.
- Cancelling a visionOS scene host while it awaits cleanup of a superseded
  immersive open now reconciles and releases the claimed request before the
  dispatch loop exits. Queued scene requests no longer remain permanently
  blocked behind an `awaitingSupersededImmersiveOpenCleanup` claim.
- Release publishing now fails closed when the existing `gh-pages` site cannot
  be checked out or lacks its root portal, and every version unconditionally
  merges that snapshot before deployment. All release runs share a queued
  concurrency group, preventing simultaneous tags from publishing stale site
  snapshots that erase one another or older versioned documentation. The two
  third-party actions receiving write tokens are pinned to immutable commits.
- Versioned DocC publication compares every GA against the highest existing GA
  before rebuilding `/latest/`, so rerunning an older tag cannot roll the alias
  back. GitHub's Latest Release flag follows the same monotonic decision instead
  of its default newest-publication behavior. Both surfaces consume one tested
  publication resolver covering lower, equal, higher, and prerelease versions.
  The root portal uses the shared SemVer ordering, placing a GA ahead of its
  `rc`/`beta` builds and ordering numeric prerelease ordinals correctly.
- Apple-platform runtime CI now treats a timed-out asynchronous `simctl boot`
  request as provisional and lets authoritative `bootstatus` decide readiness,
  avoiding false failures when the simulator continues booting successfully.
  When several runtime images are installed, it deterministically selects the
  highest available version instead of relying on JSON enumeration order.
- Versioned DocC source links now use the exact GA, release-candidate, or beta
  tag. Pre-release builds such as `5.0.0-rc.1` no longer send “View Source”
  links to a potentially newer `main`; preview builds remain pinned to their
  commit SHA.
- The public-API changelog gate now compares substantive `Unreleased` content
  against the merge base, so an edit to historical release prose or whitespace
  cannot satisfy a baseline change. Pull requests use the base SHA and branch
  pushes use the event's previous SHA, preventing main/develop checks from
  comparing `HEAD` with itself and silently skipping validation.
- Spatial scene inventory now tracks each live host or anchor root independently
  from primary-dispatcher election. Dormant value-based windows participate in
  appear/disappear reconciliation, overlapping roots detach a shared scene only
  after their final owner disappears, and immersive hosts unregister by a stable
  lifecycle token so SwiftUI view recreation cannot leave a stale presentation.
- Spatial fallback anchors now authorize opens by `SceneDeclaration` instead of
  exact presentation UUID. A value-based window can therefore open another
  instance of its own declared scene while the primary host is absent; genuinely
  cross-scene opens remain rejected with `.fallbackCannotDispatch`.
- The rejection-reasons catalog now covers every cancellation/rejection enum
  case and reflects the actual immersive-dismiss distinction between an empty
  inventory and a non-immersive active scene. The docs consistency gate now
  fails when a new reason is added without a matching catalog entry.
- Push and flow deep-link effect handlers now identify pending replay requests
  by an internal revision instead of value equality. If an equal URL and plan
  is handled again—or, for flow links, restored—while an asynchronous
  authorization probe is in flight, the older probe no longer consumes the
  newer request; it returns the replacement as `.pending` for an explicit
  replay.
- Push deep-link pipelines and `DeepLinkEffectHandler` now preserve a
  matcher's input-limit violation as
  `.rejected(.inputLimitExceeded(...))`. Wrapping `matcher.match` in the old
  optional resolver erased the distinction between a rejected input and an
  unmatched URL, causing the former to surface incorrectly as `.unhandled`.
  Push and flow pipelines now share the same atomic admission path and
  rejection precedence.
- Deep-link paths now split on their percent-encoded separators before each
  segment is decoded exactly once. An encoded slash (`%2F`) remains data
  inside one segment instead of matching a two-segment pattern, `%252F`
  resolves to the literal `%2F` instead of being decoded twice, and path
  segment limits use the same boundaries as pattern matching.
- Deep-link diagnostics no longer report duplicate or shadowing cascades from
  patterns that cannot match because of an invalid parameter name. Intrinsic
  invalid-pattern diagnostics remain unchanged, while pairwise diagnostics
  among valid mappings retain their original declaration indices.
- Reentrant `FlowStore.send(_:)` calls made by nested navigation or modal
  `onEvent` callbacks and telemetry sinks now wait for the originating
  inner-store operation and complete Flow mutation to finish. This includes
  path reconciliation and partial-commit rejection/coalescing, preserving
  wrapped-event and `pathChanged` ordering without losing the nested intent.
  Because `FlowStore.apply(_:)` returns its result synchronously, reentrant
  calls from Flow or inner-store observation callbacks and telemetry sinks are
  rejected without mutation; use `send(.reset(...))` when the follow-up reset
  should be queued.
- Test stores now copy the complete production configuration before
  composing their `onEvent` callbacks. Previously the wrappers reset
  custom telemetry sinks, event buffering, path reconciliation, modal
  queue cancellation, and flow queue coalescing to their defaults.
  All three wrappers preserve the user's callback; `ModalTestStore` and
  `FlowTestStore` also enqueue the corresponding `.replaced` event.
- OSLog telemetry now treats route, command, middleware debug-name,
  dismissal-reason, full event-summary, and arbitrary runtime error
  payloads as private hash-masked values. Event kinds, counts, policies,
  and outcomes remain public so logs stay useful without exposing
  route-associated values.
- `StepCoordinator.jump(to:)` now applies the same `canProceed(from:)`
  gate as `next()` when jumping forward, and only permits forward
  jumps to the immediate next step in progression order. Backward
  jumps and jumps to already-completed steps remain unrestricted.
  Previously a forward jump could bypass a step that `next()` would
  have blocked.

## 4.3.0 - 2026-06-24

4.3.0 keeps the 4.x public API surface compatible while hardening the
runtime and release toolchain against Swift 6.3 / Xcode 26.3 compiler
and CI drift.

### Fixed

- `EventBroadcaster` now stores subscriber continuations in a private
  helper whose nonisolated deinitializer finishes outstanding streams.
  This avoids the Swift 6.3 optimizer crash seen while compiling
  `InnoRouterCore` in optimized Stage / Release simulator builds, while
  preserving the existing event fan-out behavior and subscriber cleanup
  contract.

### Changed

- Release and documentation gates now resolve the macOS SDK explicitly
  when extracting symbol graphs, so `InnoRouterTesting` can reliably find
  Swift Testing's `Testing.framework` in Xcode-based environments even
  when Command Line Tools SDK discovery drifts.
- CI workflows now use the current pinned action majors
  (`actions/checkout@v7`, `codecov/codecov-action@v7`) without changing
  the package's supported Swift or platform floors.

## 4.2.1 - 2026-05-12

### Fixed

- `Package.swift` no longer uses `SwiftSetting.treatAllWarnings(as:)`.
  SwiftPM accepts that setting, but current Tuist external package conversion
  fails while decoding the Swift 6.3 manifest JSON when InnoRouter is linked as
  an external dependency. The package keeps `.swiftLanguageMode(.v6)`, and
  warnings-as-errors remain a repository gate through CI and release scripts
  instead of being imposed through the consumer-facing manifest.

## 4.2.0 - 2026-05-07

4.2.0 is the privacy manifest release. It keeps the 4.x public API
surface unchanged while making the package's privacy posture explicit
for Apple platform adopters and App Store privacy checks.

### Added

- `PrivacyInfo.xcprivacy` manifests ship with every public library
  target (`InnoRouterCore`, `InnoRouterDeepLink`,
  `InnoRouterSwiftUI`, `InnoRouter`, the effect products,
  `InnoRouterMacros`, and `InnoRouterTesting`). The manifests declare
  no tracking, no collected data types, and no required-reason API
  access because the package does not collect user data or call
  required-reason APIs directly.

## 4.1.0 - 2026-05-06

4.1.0 is the consolidated pre-adoption cleanup release. It folds
the original 4.1.0 baseline (DeepLinkInputLimits, structured
telemetry sinks, dispatcher-object cleanup, etc.) together with
the routing-surface refresh: documentation foundation,
concurrency / macro test scaffolding, the additive API surface
that fills the most acute 4.0.x gaps, and the breaking changes
that wire up the new injection / capability seams. All of it
ships together because 4.0.x was the only public OSS snapshot
and there are no production adopters yet — folding the work
into one tag avoids cutting two consecutive churn-heavy
releases.

This is a one-time pre-adoption exception that folds breaking
changes into a minor bump; additive-only SemVer guarantees resume
for later 4.x releases after this tag.

The migration is documented inline in this entry. Adopters who
ran the pre-OSS `4.0.0` snapshot follow the diffs under
"Removed" and "Changed" below; 4.0.x → 4.1.0 is a single hop.

### Added

- `Docs/CI-gates.md` — single-page reference for every gate run
  by `scripts/principle-gates.sh`, with purpose, failure signal,
  and local repro command per gate.
- `Docs/Archive/5.x/StoreSelectionGuide.md` — decision tree plus four worked
  examples (single push stack, push + independent modal, atomic
  URL → push + modal, iPad split) for new adopters choosing
  between `NavigationStore`, `ModalStore`, `FlowStore`, and the
  experimental `SceneStore`.
- `Examples/README.md` and `ExamplesSmoke/README.md` documenting
  Examples ↔ ExamplesSmoke parity rules and the macro-free
  constraint on smoke fixtures.
- `Tests/InnoRouterPlatformTests/SceneStoreVisionOSTests.swift` —
  visionOS-only platform suite pinning the spatial scene public
  envelope (handle accounting, ScenePresentation case shape,
  open/dismiss lifecycle).
- `Tests/InnoRouterMacrosBehaviorTests/MacroPerformanceTests.swift`
  with 10/50/100-case `@Routable` fixtures — runtime CasePath
  baseline and a coarse 1,000-iteration budget at N=100.
- `Tests/InnoRouterTests/Concurrency/StoreRaceStressTests.swift`
  — TaskGroup race stress for path consistency, event fan-out
  under burst, and multi-subscriber parity on `NavigationStore`.
- `NavigationExecutionResult<R>` protocol unifying the shared
  shape of `NavigationBatchResult` and `NavigationTransactionResult`.
  `NavigationTransactionResult.isSuccess` is added as a thin alias
  for `isCommitted` to satisfy the protocol's predicate.
- `NavigationStore.pathBinding(policy:)` overload — per-call
  override of `NavigationPathMismatchPolicy` for one binding
  site without flipping the store-wide configuration.
- `ModalDismissalReason.middlewareCancelled(reasonDescription:)`
  case so middleware-driven dismissals are no longer bucketed
  into `.systemDismiss` for analytics.
- Stable error codes (`InnoRouterMacro.E001` / `E002` / `E003`)
  prefixed onto every `@Routable` / `@CasePathable` diagnostic
  message, so build logs and localized release notes stay
  searchable across translations.
- `.changes/` directory holding per-PR changelog fragments;
  contributors drop `<slug>.<category>.md` files instead of
  editing this file directly.
- `AsyncNavigationMiddleware<R>` protocol (in `InnoRouterCore`)
  and `AsyncNavigationMiddlewareExecutor<R>` (in
  `InnoRouterSwiftUI`) — opt-in async middleware slot layered
  around the synchronous `NavigationStore.execute(_:)`. Stages
  run in insertion order on `willExecute`, reverse order on
  `didExecute`. Cancellation short-circuits with a typed reason.
  The synchronous engine and `NavigationStore.execute(_:)` keep
  their existing shape; apps that don't add async middleware see
  no behavioral difference.
- `ModalQueueCancellationPolicy<M>` and
  `ModalStoreConfiguration.queueCancellationPolicy` — controls
  what happens to `ModalStore.queuedPresentations` when a
  `ModalMiddleware` cancels a command. Defaults to `.preserve`
  (historical 4.x behaviour). `.dropQueued` and
  `.custom((command, reason) -> Action)` give standalone
  ModalStore users the same kind of queue policy that previously
  only flowed through `FlowStore.QueueCoalescePolicy`.
- `NavigationStore.commands(for: NavigationIntent<R>) ->
  [NavigationCommand<R>]` — projects an intent into the concrete
  command plan that `send(_:)` would execute. `send(_:)` is now
  implemented in terms of this projection so the two surfaces
  cannot drift.
- `LifecycleSignals` value type — bag of optional
  parent-cancel / teardown callbacks shared across coordinator
  types.
- `LifecycleAware` capability protocol — `ChildCoordinator`
  inherits it unconditionally; `Coordinator`, `FlowCoordinator`,
  and `TabCoordinator` opt in case-by-case to expose teardown
  hooks through host code.
- `FlowStateReading<R>` protocol — public read-only projection of
  FlowStore-shaped state (`path`, `navigationPath`,
  `currentModalRoute`, `currentModalPresentation`,
  `hasModalTail`). Replaces the `@_spi(FlowStoreInternals)`
  peephole for read-only access.

### Changed

- `FlowStore.isApplyingInternalMutation` is now backed by a depth
  counter (`mutationDepth: Int`) and surfaced as a computed
  `Bool`. Reverse-sync guards keep the same shape, but nested
  invocations no longer silently restore the flag on the inner
  `defer`. A release-mode `precondition` on counter underflow
  catches imbalances loudly.
- `scripts/principle-gates.sh` gains inline section comments
  documenting each gate's purpose, failure signal, and local
  repro command.
- `RELEASING.md` documents the toolchain pin matrix (minimum
  Xcode, bundled Swift host, package floor, swift-syntax pin,
  Apple platform floor) in one table.
- `.swiftlint.yml` enables `file_length` (warning 1800 / error
  2200) and `type_body_length` (warning 730 / error 900) as
  catastrophic-regression guardrails. Thresholds sit just above
  today's largest fixtures so no current file fails.
- `SceneStore`, `SceneHost`, and the rest of the visionOS spatial
  scene surface (`SceneAnchor`, `ScenePresentation`,
  `SceneIntent`, `SceneEvent`, `SceneRegistry`,
  `SceneDeclaration`) are documented as **experimental** —
  outside the 4.x SemVer additive guarantee. Apps adopting them
  should pin to an exact release until the surface graduates.
  README "Platform support" / "Choosing the right surface"
  tables carry a `⚠ experimental` marker.
- README "Imports" table is rewritten to recommend
  `InnoRouterEffects` (the umbrella) as the canonical import for
  app-boundary execution helpers. The split products
  (`InnoRouterNavigationEffects`, `InnoRouterDeepLinkEffects`)
  stay available for source compatibility and fold into the
  umbrella in a future major.
- `ChildCoordinator` requires `lifecycleSignals: LifecycleSignals`.
  The protocol inherits from the new `LifecycleAware` capability
  protocol. Adopters add the stored property; the protocol
  cannot supply a default for a stored requirement.
  `Coordinator.push(child:)` fires both
  `lifecycleSignals.fireParentCancel()` and the existing
  `parentDidCancel()` hook, so adopters can choose closure-style
  or override-style teardown.

### Fixed

- `FlowDeepLinkPipeline` now preserves typed input-limit rejections
  when its matcher has stricter `DeepLinkInputLimits` than the
  pipeline itself. URLs rejected by matcher limits surface as
  `.rejected(.inputLimitExceeded(...))` instead of falling through to
  `.unhandled`, so security and telemetry branches can distinguish
  malformed input from unmatched routes.
- `Tests/InnoRouterMacrosBehaviorTests/README.md` now describes the
  Swift 6.3 tuple-subscript coverage gap accurately. The suite has no
  Swift Testing `.disabled` cases; the remaining unexecutable probes
  are documented next to the affected `RoutableBehaviorTests` and
  `CasePathableBehaviorTests` tuple `[case:]` call sites.

### Refactor

- `Sources/InnoRouterMacrosPlugin/CasePathMemberBuilder.swift`
  (237 LOC) is split by responsibility into three files:
  `CasePathEnumIteration.swift` (syntax tree → CasePathEnumCase),
  `CasePathMemberGeneration.swift` (CasePathEnumCase → rendered
  source string), and `CasePathMemberBuilder.swift` (entry +
  diagnostics + orchestration). Helpers widen from `private` to
  `internal` so the orchestrator can reach them across files;
  nothing escapes the InnoRouterMacrosPlugin module. No public
  surface change.
- `Sources/InnoRouterSwiftUI/NavigationStore.swift` (807 LOC)
  is split into `NavigationStore.swift` core (~640 LOC) plus
  `+Intent`, `+Binding`, `+Middleware` extension files.
- `Sources/InnoRouterSwiftUI/ModalStore.swift` (879 LOC) is
  split into core (~810 LOC) plus `+Middleware` and `+Binding`
  extension files.
- `Sources/InnoRouterSwiftUI/FlowStore.swift` (810 LOC) gets
  the public `send(_:)` / `apply(_:)` dispatch wrappers moved to
  `FlowStore+Public.swift`. Deeper splits of the dispatch spine
  remain in the core for now.

### Internal

- `Package.swift` excludes `Examples/README.md` and
  `ExamplesSmoke/README.md` from per-file example targets so
  `-warnings-as-errors` does not surface SwiftPM's "unhandled
  file" warning on the new contributor docs.

### Removed

- `@_spi(FlowStoreInternals)` peephole removed.
  `FlowStore.navigationStore` and `FlowStore.modalStore` are plain
  `internal` properties. Adopters that imported
  `@_spi(FlowStoreInternals) [@testable] import InnoRouterSwiftUI`
  switch to plain `@testable import` for tests, or to the public
  `FlowStateReading` protocol for read-only access from production
  code. Mutations should flow through `FlowStore.send(_:)` /
  `FlowStore.apply(_:)`.

### Pre-OSS adoption baseline (folded in)

The remaining sub-sections list the 4.0.x → 4.1.0 surface
changes that originally targeted a standalone "4.1.0 baseline"
release. They ship in the same tag as the routing-surface
refresh above.

#### Added

- `DeepLinkInputLimits` caps absolute URL length, path segment count,
  and query item count before matching. Push-only and flow pipelines
  now surface limit violations as
  `DeepLinkRejectionReason.inputLimitExceeded`.
- `FlowStore.init(validating:configuration:)` validates initial
  `[RouteStep]` input and throws `FlowPlanValidationError` instead of
  relying on the compatibility initializer's empty-path fallback.
- `FlowDeepLinkMatcher.init(strict:logger:inputLimits:mappings:)` now matches
  `DeepLinkMatcher` strict diagnostics parity for both builder and
  array-based flow mapping construction.
- Deep-link pattern diagnostics now reject invalid parameter names
  (`^[A-Za-z_][A-Za-z0-9_]*$`) in both push-only and flow strict
  matchers.
- `NavigationPlan.validationFailure(on:)` / `canExecute(on:)` let
  push-only effect and coordinator boundaries dry-run a plan before
  execution.
- `ModalEvent.replaced(old:new:)` and `ModalStoreConfiguration.onReplaced`
  expose first-class modal replacement lifecycle semantics.
- `NavigationEffectHandler.events` emits command, batch, and
  transaction outcomes through `AsyncStream`.
- `resumePendingDeepLinkIfAllowed` has throwing async overloads for
  auth probes that can fail before producing a boolean decision.
- Public localized description surfaces were added to user-visible
  rejection and cancellation reason enums.
- `AnyNavigationTelemetrySink`, `AnyModalTelemetrySink`, and
  `AnyFlowTelemetrySink` provide structured telemetry adapters;
  OSLog-backed sinks remain available as defaults when a `Logger` is
  supplied.
- `StateRestorationAdapter` snapshots and restores navigation stacks
  and flow plans while reporting decode/apply failures instead of
  silently falling back to an empty state.
- Macro snapshot coverage now locks down keyword associated-value
  labels, availability propagation, and empty-enum diagnostics.
- The performance smoke report now includes resident memory footprint
  when the platform can provide it.

#### Changed

- Local and CI DocC preview checks now pass `--skip-latest` so preview
  validation does not spend work generating the release-only `latest/`
  alias.
- `DeepLinkMatcherConfiguration` emits diagnostics in Release when a
  logger is installed, so duplicate, shadowing, non-terminal wildcard,
  and invalid-parameter diagnostics are visible in release gates.
- `@EnvironmentNavigationIntent`, `@EnvironmentModalIntent`, and
  `@EnvironmentFlowIntent` now expose `@MainActor @Sendable` intent
  closures rather than public dispatcher objects.
- `NavigationStoreConfiguration`, `ModalStoreConfiguration`, and
  `FlowStoreConfiguration` now accept structured telemetry sinks
  directly. `logger` remains as the default OSLog adapter input and
  internal trace logger.
- Core middleware remains a synchronous-only contract; async policy
  checks belong in effect handlers such as `executeGuarded` and
  pending deep-link replay guards.
- `swiftformat` and `swiftlint` are wired as check-only source gates
  when those tools are present locally or in CI.

#### Fixed

- `DeepLinkMatcherStrictError.init(diagnostics:)` no longer traps when
  called with an empty diagnostics array. Strict matcher initializers
  still only throw it after producing diagnostics, but the public error
  type is now safe for custom validators and focused tests to construct.
- Push-only deep-link handlers and coordinator bridges no longer
  execute obviously invalid `NavigationPlan`s.
- Flow modal replacement now emits `.replaced` before the replacement
  command interception and before the projected flow path update.
- `@CasePathable` generation is more stable for labeled associated
  values that use Swift keywords.

#### Removed

- `NavigationIntent.resetTo` is removed. Use
  `NavigationIntent.replaceStack` for full-stack replacement.
- `AnyNavigationIntentDispatcher`, `AnyModalIntentDispatcher`,
  `AnyFlowIntentDispatcher`, and their public dispatching protocols
  are removed. Environment intent wrappers now return direct closures.
- `NavigationEffectHandler.lastResult` and `lastBatchResult` are
  removed. Subscribe to `NavigationEffectHandler.events` instead.

## 4.0.0 - 2026-04-28

4.0.0 is InnoRouter's first OSS release and the start of the public
SemVer compatibility line. Earlier private/internal snapshots are not
part of the OSS release history. This release opens the public surface
with typed navigation, modal, flow, scene, deep-link, macro, and
host-less testing APIs, plus the release/documentation gates needed to
keep that surface stable.

The notes below call out the initial OSS surface and the compatibility
details that matter for teams that tested pre-OSS snapshots.

### Initial OSS surface

- Typed navigation, modal, and flow stores with explicit command,
  batch, transaction, and intent execution.
- SwiftUI-first hosts across Apple platforms, including visionOS
  scene/window/volumetric/immersive routing through `SceneStore`.
- App-boundary deep-link planning through push-only and composite
  `FlowDeepLinkPipeline` APIs, with pending replay and state
  persistence helpers.
- `@Routable` / `@CasePathable` macros, `InnoRouterTesting`
  host-less test stores, tutorial-grade DocC, example smoke targets,
  and release gates for public API baselines, documentation snippets,
  platform builds, and performance smoke.

### Pre-OSS compatibility notes

- `@Routable` and `@CasePathable` infer the access level of every
  generated `Cases` table, `is(_:)`, `[case:]`, and case
  `static let` member from the enclosing enum. `internal` and
  `private` enums no longer leak public CasePath surface. Each
  case `static let` also receives any `@available(...)`
  attribute attached to the enum case. Mark the enclosing enum
  `public` if a consumer relies on the wider surface; an opt-in
  `@Routable(visibility: .public)` argument is on the v4.x
  roadmap. See `Articles/Guide-MacroVisibility.md` for the full
  migration matrix.
- `@Routable` / `@CasePathable` now emit an `error`-severity
  diagnostic (was `warning`) when applied to an enum with zero
  cases. The macro produces no members on an empty enum, so the
  warning was easy to miss in noisy build logs and turned the
  macro into a silent no-op. Builds now fail at the macro site
  with "add a case or remove the macro" guidance.
- `DeepLinkMatcherDiagnosticsMode.strict` is removed. The strict
  diagnostic-promotion path was always reachable only through the
  throwing `DeepLinkMatcher.init(strict:logger:inputLimits:mappings:)`
  initializer; configuring `.strict` on the non-throwing
  `init(configuration:mappings:)` previously trapped at runtime
  via `preconditionFailure`. The case removal makes the misuse
  unrepresentable. `.disabled` and `.debugWarnings` remain.
- `FlowStore.navigationStore` and `FlowStore.modalStore` are now
  `@_spi(FlowStoreInternals)` instead of public API. `FlowHost`,
  focused internal tests, and examples that must compose the inner
  hosts can opt into the SPI import; app code should route through
  `FlowStore.path`, `send(_:)`, `apply(_:)`, `events`, and
  `intentDispatcher` so FlowStore invariants cannot be bypassed.
- `DeepLinkPattern` now treats `*` as terminal-only. Patterns such
  as `/api/*/users` no longer match as "wildcard from here to the
  end"; matchers surface `.nonTerminalWildcard(pattern:index:)` in
  debug / strict diagnostics so ambiguous authoring fails before
  release.
- Middleware-mutation-during-willExecute semantics: when a
  middleware calls `registry.add(_:)` / `remove(_:)` from its own
  `willExecute`, the same set of middlewares that ran `willExecute`
  receives `didExecute` (or `discardExecution`) for the same
  command — the live `entries` snapshot at intercept time is
  authoritative. Previously, mid-flight inserts could deliver a
  one-sided `didExecute` to a middleware that had not run
  `willExecute`, and removes could orphan `didExecute` for a
  middleware that did. Internal API change:
  `NavigationMiddlewareRegistry.InterceptionOutcome.participantCount`
  is now `participants: [AnyNavigationMiddleware<R>]` (mirror for
  `AnyModalMiddleware`); `NavigationExecutionJournal` and
  `ModalExecutionJournal` carry the snapshot through their
  preview / transaction / discard paths.

### Added

- `EnvironmentMissingPolicy.assertAndLog` is a third policy
  alongside `.crash` and `.logAndDegrade`. It traps with
  `assertionFailure` in Debug while degrading to a logged no-op
  dispatcher in Release, fitting TestFlight / pre-launch ship
  configs that need loud development signal without paging
  users on a stray missing host.
- `FlowPlan(validating:)` (throwing initializer),
  `FlowPlan.validate(_:)` (public static validator), and
  `FlowPlanValidationError` (`tooManyModals`, `modalNotAtTail`)
  let deep-link planners and state-restoration drivers surface
  invariant violations up front. `FlowPlan` Codable decode runs
  the same validator and converts violations into
  `DecodingError.dataCorruptedError`.
- `QueueCoalescePolicy<R>` enum + `FlowStoreConfiguration.queueCoalescePolicy`
  setting. When a `NavigationStore` middleware cancels a
  flow-level command, the policy decides what happens to the
  modal queue: `.preserve` (default, pre-4.0 behaviour) keeps
  the queue intact; `.dropQueued` dismisses the active modal
  and drops every queued presentation (useful for
  `replaceStack` flows); `.custom(_:)` hands control to a
  closure for per-intent decisions. See
  `Articles/Guide-QueueCoalescePolicy.md`.
- `DebouncingNavigator<N: NavigationCommandExecutor, C: Clock>`
  closes the long-deferred `.debounce` roadmap item with a wrapping
  navigator: `debouncedExecute(_:)` schedules the latest command
  after a quiet window and cancels superseded ones. Generic over
  `Clock` for deterministic test injection.
- `DeepLinkParameterValue` and typed `DeepLinkParameters`
  accessors: `firstValue(forName:as:)` and `values(forName:as:)`
  parse captured path / query values into `String`, integer and
  floating-point numeric types, `Bool`, and `UUID`. Invalid values
  return `nil` or are skipped from the typed array, leaving the
  existing string accessors unchanged.
- `DeepLinkMatcherDiagnostic.nonTerminalWildcard(pattern:index:)`
  is emitted by both push-only and flow deep-link matchers when a
  wildcard is not the final pattern segment.
- `NavigationStoreConfiguration` / `ModalStoreConfiguration` /
  `FlowStoreConfiguration` stored properties are now
  `public var` so call sites can patch individual callbacks
  after construction without re-stating every parameter.
- `FlowStore.intentDispatcher` is now exposed as a cached
  property mirroring `NavigationStore` and `ModalStore`. Hosts
  no longer allocate a fresh `AnyFlowIntentDispatcher` on every
  body evaluation.
- `Tests/InnoRouterTests/ConfigurationMutationTests.swift`
  covers the `var` patchability of all three configuration
  structs.
- `Tests/InnoRouterTests/QueueCoalescePolicyTests.swift` covers
  the three policy paths (`.preserve` / `.dropQueued` /
  `.custom`) plus the caller-side invariant exclusion.
- `Sources/InnoRouterSwiftUI/InnoRouterSwiftUI.docc/Articles/Migration-FromTCA.md`
  is a step-by-step guide for migrating navigation from TCA
  (`StackState`, `@Presents`, `NavigationStackStore`) to
  InnoRouter (`NavigationStore` + `ModalStore` + `FlowStore`),
  with side-by-side reducer and view samples.
- `Sources/InnoRouterSwiftUI/InnoRouterSwiftUI.docc/Articles/CaseStudy-OnboardingFlow.md`
  is a representative composition showing how `FlowStore` +
  `ChildCoordinator` + `FlowPlan` + middleware compose into a
  12-screen onboarding sequence with deep-link rehydration and
  entitlement gating.
- `release.yml` accepts `workflow_dispatch` with `tag` and
  `prerelease` inputs so `<version>-(rc|beta).<n>` tags can be
  published as GitHub pre-releases.
- `scripts/check-docs-code-blocks.sh` requires every Swift fenced
  block in repository Markdown files (`*.md`) to declare either
  `swift compile` or `swift skip <reason>`. Compile-marked snippets
  are typechecked against the local package through a temporary
  SwiftPM target, and `principle-gates.sh` now runs the repo-wide
  check.
- `Docs/Archive/5.x/macro-dependency-cost.md`, `Examples/SampleAppExample.swift`,
  `ExamplesSmoke/SampleAppSmoke.swift`, the sequence/batch/transaction
  DocC guide, and OSS metadata files (`CONTRIBUTING.md`,
  `SECURITY.md`, `CODE_OF_CONDUCT.md`) round out adoption evidence
  and examples for the current public surface.
- `scripts/lint-source-gates.sh`,
  `scripts/check-changelog-sync.sh`, the `changelog-sync` workflow
  job, weekly Dependabot config, and platform runtime tests for tvOS /
  watchOS make release drift visible before tags are cut.
- `Docs/Archive/5.x/IntentSelectionGuide.md` names the four request types
  (`NavigationCommand` / `ModalCommand` / `*Intent` / `FlowPlan`)
  side by side with imperative-vs-view-layer guidance,
  `NavigationIntent` vs `FlowIntent` decision boundary, and three
  pitfalls that come up most often in code review. The README
  "Choosing the right surface" section gains a quick decision
  flowchart and links the guide.
- `NavigationCommand.whenCancelled` doc-comment now spells out
  the broadcaster contract: at most one `.changed` event for the
  net transition, with no leakage of intermediate states reached
  during a partially-applied primary that is later rolled back.
- `Tests/InnoRouterTests/MiddlewareParticipantSnapshotTests.swift`
  locks in the in-flight middleware add/remove invariant on both
  `NavigationMiddlewareRegistry` and `ModalMiddlewareRegistry`.
- `Tests/InnoRouterTests/WhenCancelledBroadcastTests.swift` locks
  in the `.whenCancelled` broadcaster ordering contract across
  primary success, partial-sequence rollback, middleware-cancelled
  primary, and zero-net-change paths.
- `Tests/InnoRouterTests/EventBroadcasterLeakTests.swift` smokes
  the `EventBroadcaster` subscriber lifecycle so bulk subscribe /
  cancel churn drains back to zero and concurrent subscribers
  each receive every broadcast in order.

### Changed

- `DebouncingNavigator` now logs sleep failures through a new
  `os_log` `debouncing-navigator` category before tripping
  `assertionFailure`, so Release builds leave an audit trail
  even when the trap is compiled out.
- `release.yml`, `docs-ci.yml`, and `performance-smoke.yml` now use
  the same pinned Xcode setup path as `principle-gates.yml` and
  `platforms.yml`, keeping tag validation, DocC builds, and
  performance smoke checks on the gated CI toolchain.
- `README.md` reframes the iOS 18+ / Swift 6.2 floor as the
  Sendable / strict-concurrency feature it actually buys, with
  a posture comparison against peers shipping on iOS 13+ that
  rely on `@preconcurrency` / `@unchecked Sendable`.
- `scripts/check-public-api.sh` source-level Sendable contracts
  for the three configuration structs match `public var`
  instead of `public let`, tracking the v-to-l switch.
- `swift-syntax` is now pinned with
  `.upToNextMinor(from: "603.0.1")`, matching `Package.swift` and
  `Package.resolved`. Swift 6.2 remains the package floor; the current
  host validation is clean against Swift 6.3.
- `NavigationStore`, `ModalStore`, and `FlowStore` split their
  static telemetry / path-helper helpers into sibling
  `+TelemetryAdapters.swift` / `+PathHelpers.swift` extensions so
  the primary class definitions stay focused on the `Observable`
  storage and execution surface. Public-API baseline diff = 0
  for the splits.
- `NavigationEnvironmentStorage`, `ModalEnvironmentStorage`, and
  `FlowEnvironmentStorage` setters now distinguish a benign same-owner
  environment update from a different-owner overwrite at the same
  route-type slot, surfacing duplicate host registration mistakes.
- `NavigationPathMismatchPolicy` and
  `NavigationStoreConfiguration.pathMismatchPolicy` source docs now
  spell out the default `.replace` operating stance and when to use
  `.assertAndReplace`, `.ignore`, or `.custom`.
- `EventBroadcaster.subscriberCount` is documented as an
  eventually-consistent test probe after stream cancellation because
  `AsyncStream.Continuation.onTermination` hops cleanup back to the
  main actor.

### Fixed

- `FlowStore.events` now wraps inner navigation and modal callbacks
  synchronously, so `.navigation(...)` / `.modal(...)` events cannot be
  overtaken by flow-level `.pathChanged` or `.intentRejected` events.
- `@Routable` and `@CasePathable` preserve backtick-escaped Swift
  keyword cases in generated `CasePath` members.
- `FlowStore.path` now resyncs when the inner `ModalStore` swaps its
  current presentation through `replaceCurrent(_:style:)`, including
  via typed `binding(case:style:)`.
- Middleware `participantCount` prefix-iteration corruption: see the
  pre-OSS compatibility note above. `NavigationMiddlewareRegistry` and
  `ModalMiddlewareRegistry` now operate on a frozen participants
  snapshot.
- Trace metadata hot-path: `InternalExecutionTrace.withSpan`'s
  `metadata` parameter is now `@autoclosure`, and the function
  short-circuits when no recorder is installed. `String(describing:)`
  on every command/preview argument is no longer evaluated for the
  99% of installs that do not register a `Logger` or telemetry
  recorder.
- `NavigationStore.executeBatch` and `executeTransaction` now
  `reserveCapacity(commands.count)` on their per-command result
  arrays so a 64+ command batch does not pay the doubling-grow
  reallocation cost.
- `FlowStore.withInternalMutation` carries a DEBUG-only assertion
  against reentrant invocation. The flag's "set → run → restore"
  pattern is correct only under MainActor + synchronous body
  execution; a future async path would silently misbehave at the
  reverse-sync guards. Production keeps the existing zero-cost flag
  behaviour.

### Future backlog

The following review items remain intentionally outside the 4.0 GA
surface. They are internal or low-priority follow-ups without a
promised release version:

- `MiddlewareRegistryCore` generic extraction — DRY refactor of the
  decalcomania across `NavigationMiddlewareRegistry` and
  `ModalMiddlewareRegistry`. Internal-only refactor, no API impact.
- `FlowStore.path` projection caching with invalidation token —
  amortizes per-mutation array reconstruction in deep stacks.
- `FlowStore` decomposition into `FlowDispatcher` / `FlowProjection`
  / `FlowReverseSync` — internal SRP cleanup; the public facade
  (`send` / `apply` / `events` / `intentDispatcher`) remains.
- `Package.swift` example boilerplate cleanup via SPM 5.9+ resource
  enumeration (low priority — current `exampleTarget(...)` helper
  already collapses adds to two edits).
