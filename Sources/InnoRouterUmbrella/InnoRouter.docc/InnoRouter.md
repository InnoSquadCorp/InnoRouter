# InnoRouter

Macro-first typed navigation for SwiftUI.

## Release and requirements

This catalog describes stable InnoRouter **7.0.0**. Use Swift 6.2+ with
iOS/iPadOS/Mac Catalyst 18+, macOS 15+, tvOS 18+, watchOS 11+, or visionOS 2+.
Swift 6.2 support starts with the release after 7.1.0; releases 5.0.0 through
7.1.0 require Swift 6.3+.
Apps import the `InnoRouter` product; `InnoRouterTesting` and
`InnoRouterInspector` are optional. Platform-specific scenes and presentations
retain their availability constraints. Read <doc:Migrating-To-InnoRouter-7>
when moving from 6.x; older release notes remain historical evidence.

## Overview

Declare one route enum with `@Router`. The generated conformance unlocks one
`RouterStore<Route>`, one recursive `RouterState<Route>`, and one
`RouterAction<Route>` request vocabulary.

`RouterHost`, `RouterTabHost`, and `RouterSplitHost` render native SwiftUI
containers over that authority. `RouterPlan<Route>` represents an exact target
shared by deep links, restoration, and transactions.

InnoRouter supports typed presentations and scenes, native tab
and split hosts, deep-link admission, snapshot restoration, bounded scheduling,
and optional testing and Inspector tools. Applications choose their storage,
recovery, and policy behavior explicitly while the store remains the single
navigation authority.

### Added in 7.1.0

Version 7.1.0 adds the opt-in behaviors and conveniences below, each off by
default. Some fixes apply without opting in: `router.transaction` and a host's
default link handling build on the state the Store holds when their request
runs, and deep-link admission is stricter, as described after the list.

- Set `RouterStoreConfiguration.dispatchTiming` to `.immediateWhenIdle` to let
  a fire-and-forget request made through `RouterActions` (`router.go(_:)` and
  the other `@EnvironmentRouter` methods) commit before the call returns when
  the Store has no policy or authorization, nothing is pending, the call is
  not made from an event or request observer callback, and the calling task
  is not cancelled, so a surrounding `withAnimation` applies to the navigation
  change. `RouterDispatchTiming.immediateWhenIdle` lists the conditions. The
  Store's and scopes' own `dispatch` methods and the hosts' native bindings
  keep committing on a later turn. With either timing, a request whose
  `RouterTransitionContext.animation` is set commits with that animation
  instead, which now covers what the hosts render, not only the Store's
  `state`.
- Create a `RouterRestorationDriver` with `initialRestorePrecedence: .snapshot`
  to keep the Store from committing anything until the initial restore has
  run, unless an earlier request is still pending when activation starts,
  including a fire-and-forget call through `RouterActions`, `dispatch`, or
  `dispatchRoot` that has not reached the Store yet. A request inside your own
  `Task` counts only once it arrives. Navigation requested meanwhile waits
  under the default `.serialize` scheduling and is rejected as busy under
  `.rejectWhileBusy`. Once the snapshot is restored, a waiting request a view
  made is rejected instead of displacing the previous session.
  <doc:Restoring-Tab-Navigation> describes the other outcomes.
- `RouterRestorationDriver.settledActivation()` waits for the activation in
  progress, such as one a restoration modifier started, and returns its
  result. `activate()` still returns `.alreadyActive` at once to a second
  caller.
- `RouterTabHost(AppRoute.self)` builds the tab host of an `@Router` enum
  without `try`. `validationFailure` reports a hand-written catalog that is
  invalid.
- `makeRouterHostStore()`, `makeRouterHostStore(configuration:)`, and
  `makeRouterTabHostStore(initial:badges:orphanPolicy:configuration:)` create
  Stores already declared for `RouterHost(store:)` and `RouterTabHost(store:)`.
- `makeRouterSplitHostStore(initialSidebarPath:initialPath:layout:sidebarDeclarationID:detailDeclarationID:configuration:)`
  and `makeRouterThreeColumnSplitHostStore(...)` do the same for
  `RouterSplitHost(store:)` and `RouterThreeColumnSplitHost(store:)`. Both
  split hosts also expose `validationFailure`, which reports a declaration the
  Store's owner replaced after the host was built.

Deep-link admission is stricter: origins match byte for byte after folding
ASCII case only, user information is rejected in any form, path literals and
query names match by Unicode scalars, and percent-encoding that is not valid
UTF-8 is never accepted as a typed value; the untyped parameter accessors
report it as the empty string.

### Added in 6.1.0

Version 6.1.0 adds explicit tab-topology restoration for apps whose tab
catalog changes between launches. `RouterTabRestorationTopology` adds missing
current scopes while preserving saved paths and orphaned branches. Partial
restoration reports describe structural changes through `topologyChanges`.
It also added opt-in snapshot byte limits, automatic partial validation,
and explicit `@TabItem` identifiers while preserving the 6.0 defaults at that
time. In 7.0, legacy snapshot codecs and file storage have finite provisional
defaults. Codec JSON depth, token and duplicate-key preflight also runs before
typed decoding and after every migration. Use measured finite overrides when
needed; an explicit nil opt-out is excluded from the bounded-decoding guarantee.

Read <doc:Restoring-Tab-Navigation> for catalog ownership, outcome handling,
and a complete, compiled example with file persistence.

```swift compile
import SwiftUI
import InnoRouter

@Router
enum AppRoute {
    case detail(id: String)

    var destination: some View {
        switch self {
        case .detail(let id):
            Text("Detail \(id)")
        }
    }
}

struct AppRoot: View {
    var body: some View {
        RouterHost(AppRoute.self) {
            Text("Home")
        }
    }
}
```

## API overview

### Runtime

- `RouterStore`
- `RouterState`
- `RouterAction`
- `RouterPlan`
- `RouterPlanBuilder`
- `RouterSnapshotCodec`
- `RouterSnapshotMigration`
- `InnoRouterVersion`
- `EnvironmentRouter`
- `EnvironmentRouterState`
- `RouterStateReader`
- `RouterHost`
- `RouterTabHost`
- `RouterSplitHost`
- `RouterThreeColumnSplitHost`
- `RouterWindowHost`
- `RouterImmersiveSpaceHost`
- `RouterPendingLinkSlot`
- `RouterPendingLinkPersistenceDriver`
- `RouterRestorationDriver`
- `RouterRestorationPrecedence` (7.1.0+)
- `RouterDispatchTiming` (7.1.0+)
- `RouterTabRestorationTopology` (6.1.0+)
- `RouterTabRestorationChange` (6.1.0+)
- `RouterPartialRestorationReport`
- `RouterFileSnapshotStorage`
- `RouterTabCatalog`
- `RouterSceneCatalog`

### System integration

- `RouterSceneDriver`
- `RouterImmersiveSpaceScene` (visionOS)
- `RouterOpenURLIntentBuilder`
- `RouterShortcutCatalog`
- `RouterObservability`
- `RouterHandoffConfiguration`
- `RouterUIKitBridge`
- `RouterAppKitBridge`

## Migration

- <doc:Migrating-To-InnoRouter-7>
- <doc:Migrating-To-InnoRouter-6>
- <doc:Restoring-Tab-Navigation>
