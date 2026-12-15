# Routes and host ownership

`@Router` generates the `DestinationRoute`/route support and typed helpers. A route
enum provides `var destination: some View` with an exhaustive switch. Add `Codable`
when using the Codable snapshot adapter; route identity and stable serialization
are application contracts. Import `InnoRouter`, not internal target modules.

Use `RouterHost(AppRoute.self) { HomeView() }` for an empty stack. A child view's
`@EnvironmentRouter(AppRoute.self)` exposes focused actions such as `go`, `back`,
`sheet`, `cover`, `dismiss`; `@EnvironmentRouterState` reads path, tab state and
`presentationFamily`. Navigation-only `presentation` does not reveal alerts/dialogs.

These actions return a task and by default (`.deferred`) commit on a later
main-actor turn, so a surrounding `withAnimation` does not apply. In 7.1, pass
`dispatchTiming: .immediateWhenIdle` in the Store's `RouterStoreConfiguration`: an
action then commits before it returns, but only when the Store has no policy or
authorization and nothing else is pending (`RouterDispatchTiming` lists every
condition); otherwise it stays asynchronous. Store and scope `dispatch` and native
bindings always commit later. A request's `RouterTransitionContext.animation`
applies with either timing.

The empty `AppRoute.makeRouterStore()`/`RouterStore<AppRoute>()` is nonthrowing and
stack-shaped, even if the enum has tabs. A caller-owned store rendered by a native
host needs a matching descriptor. For the default stack root:

```swift
let store = try AppRoute.makeRouterStore(configuration: .init(hostDescriptor: .init(
    root: .stack,
    rootDeclarations: [.init(meaning: .declarationID("router.root"))]
)))
```

`RouterHost(store:)` stays nonthrowing; missing/mismatched declarations appear as
`validationFailure` and recovery UI. It does not silently register the host.
7.1's `AppRoute.makeRouterHostStore()` returns that declared stack Store without
`try`; `makeRouterHostStore(configuration:)` keeps a descriptor the configuration
already carries. `try AppRoute.makeRouterTabHostStore(initial: .home)`,
`makeRouterSplitHostStore(...)` and `makeRouterThreeColumnSplitHostStore(...)`
(not on watchOS) declare `RouterTabHost(store:)` and the split hosts the same way.
A tab Store made with `orphanPolicy: .preserveDormant` needs
`RouterTabHost(store: store, orphanPolicy: .preserveDormant)`: the policy is
part of the declared shape, so a mismatch throws `.rendererMismatch`. A
`hostDescriptor` already in the configuration is kept and the factory's
`orphanPolicy` ignored, so match the host to that descriptor.

Mark parameterless tab roots with `@TabItem`. Explicit `id:` preserves scope
identity across case renames; Codable route payload migration is still separate.
`try RouterTabHost(AppRoute.self, initial: .home)` constructs the complete topology.
Prepare a `Result<RouterTabHost<AppRoute>, Error>` in setup and render success or
an error view. Do not use `try!`, discard errors with `try?`, or wrap every route
in another Store. See the [compiled setup](../assets/consumer/Sources/RouterSkillExample/NavigationViews.swift).
In 7.1, `RouterTabHost(AppRoute.self)` does not throw and starts on the first
declared tab, so it can be written in `body`; an invalid hand-written `routerTabs`
appears as `validationFailure` and recovery UI. Inside an `@Router` enum with
`@TabItem` cases an unqualified `Tab(...)` resolves to the generated nested `Tab`;
write `SwiftUI.Tab(...)` for SwiftUI's (7.1 warns with `InnoRouterMacro.W013`).

For app-owned tabs use `RouterTabCatalog` and `catalog.hostDescriptor()`; a shape
alone does not freeze root Route meanings. Split setup uses `RouterSplitHost` or
`RouterThreeColumnSplitHost`, the matching layout and stable closure declaration
IDs. Configure `layout.hostShape` plus `layout.hostRootDeclarations(for:...)`.
The same IDs must reach the renderer. A changed root meaning requires
`replaceHost(with:descriptor:context:)`; ordinary apply/restore does not reconfigure it.

`@FeatureRoute("account.primary") case account(AccountRoute)` plus
`RouterFeatureHost(AppRoute.Feature.account)` composes an independent feature's
route into the parent. It forwards through the same policies, queue and revision.
Its projection must own its complete subtree. Scene opening remains app-owned.

Use finite `RouterResourceBudget` settings selected for the workload. Invalid
negative settings throw, zero admits no matching work, and `.unlimited` is an
explicit opt-out. Validation does not truncate input or raise a budget for it.

Exact release sources: [README](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/README.md),
[macro-first examples](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Examples/MacrosExample.swift),
[7.0 migration](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Migrating-To-InnoRouter-7.md).
