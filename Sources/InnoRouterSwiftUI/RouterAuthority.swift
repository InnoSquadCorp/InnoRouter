import Foundation

import InnoRouterCore

package typealias RouterRequestPrecondition<R: Route> = @MainActor @Sendable (
    RouterState<R>
) -> RouterRejectionReason?

package enum RouterDeferredResumePreparation<R: Route>: Sendable {
    case action(RouterAction<R>)
    case rejected(RouterRejectionReason)
}

package typealias RouterDeferredResumePreparationBuilder<R: Route> = @MainActor @Sendable (
    RouterState<R>,
    RouterDeferralResumeStrategy
) -> RouterDeferredResumePreparation<R>

package typealias RouterRequestPreparationBuilder<R: Route> = @MainActor @Sendable (
    RouterState<R>
) -> RouterDeferredResumePreparation<R>

/// Derives an authority's replacement node from the node the Store holds when
/// the request executes, within the Store's resource budget.
typealias RouterFeatureNodeTransform<R: Route> = @MainActor @Sendable (
    RouterNode<R>,
    RouterResourceBudget
) throws -> RouterNode<R>

/// Remembers the last value a request derived and the input it derived it
/// from.
///
/// A link or a transaction derives its action from the Store's state when it
/// arrives or is called, again when it is submitted, and again when it
/// executes. Each derivation is a pure function of that state, so when the
/// input is equal to the last one the earlier value is returned instead of
/// being derived again. After any commit the state differs and the value is
/// derived anew, so the request still applies to the state it executes on.
/// A memo belongs to one request and lives as long as that request.
@MainActor
final class RouterDerivationMemo<Input: Equatable, Output> {
    private var last: (input: Input, output: Output)?

    /// Records a value derived elsewhere from `input`, such as a
    /// transaction's validation when it is called.
    func record(_ output: Output, for input: Input) {
        last = (input, output)
    }

    func value(for input: Input, deriving derive: (Input) -> Output) -> Output {
        if let last, last.input == input { return last.output }
        let output = derive(input)
        last = (input, output)
        return output
    }
}

/// The memo of a request's action, keyed by the state it was derived from.
typealias RouterPreparationMemo<R: Route> = RouterDerivationMemo<
    RouterState<R>, RouterDeferredResumePreparation<R>
>

/// `derive`, answered from `memo` while the state is unchanged.
@MainActor
func memoizedRouterPreparation<R: Route>(
    _ memo: RouterPreparationMemo<R>,
    _ derive: @escaping RouterRequestPreparationBuilder<R>
) -> RouterRequestPreparationBuilder<R> {
    { state in memo.value(for: state, deriving: derive) }
}

/// A transaction's plan as validated when it was called, with the state it
/// was built from. Its request reuses the plan while the Store holds an equal
/// state.
struct RouterValidatedTransaction<R: Route>: Sendable {
    let state: RouterState<R>
    let plan: RouterPlan<R>
}

/// Internal behavior shared by a direct store scope and a typed feature
/// projection. Both paths ultimately execute on one canonical `RouterStore`.
@MainActor
protocol RouterAuthorityProtocol<R>: AnyObject, Sendable {
    associatedtype R: Route

    var path: RouterScopePath { get }
    var node: RouterNode<R>? { get }
    var state: RouterState<R>? { get }
    var resourceBudget: RouterResourceBudget? { get }
    var observedPath: [R] { get }
    var observedSceneRootRoute: R? { get }
    var observedPresentation: RouterPresentation<R>? { get }
    var observedPresentationFamily: RouterPresentationFamily<R>? { get }
    var observedSelection: RouterScopeID? { get }
    var observedBadges: [RouterScopeID: Int] { get }
    var observedSplitState: RouterSplitState? { get }
    var observedWindows: [RouterWindow<R>] { get }
    var observedImmersiveSpace: RouterImmersiveSpace<R>? { get }
    var reconciliationRevision: UInt64 { get }
    var authorityRevision: UInt64 { get }
    /// Location of this authority's node inside states returned by its outcome.
    var outcomeScopePath: RouterScopePath { get }

    func perform(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?
    ) async -> RouterOutcome<R>
    func perform(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterOutcome<R>
    func performRoot(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?
    ) async -> RouterOutcome<R>
    /// Starts fire-and-forget work on its own task. The owning Store counts
    /// it until the task begins, so a later immediate request cannot
    /// overtake it.
    func startDispatch<Output: Sendable>(
        _ work: @escaping @MainActor @Sendable () async -> Output
    ) -> Task<Output, Never>
    /// Commits before returning when the owning Store allows it. `nil` means
    /// the request must take the asynchronous path; nothing was submitted.
    func performImmediately(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        atRoot: Bool
    ) -> RouterOutcome<R>?
    func performFeatureAction(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterOutcome<R>
    func performFeaturePlan(
        _ node: RouterNode<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterOutcome<R>
    /// Replaces this authority's node with `transform` applied to the node
    /// the Store holds when the request executes.
    func performFeaturePlan(
        transforming transform: @escaping RouterFeatureNodeTransform<R>,
        context: RouterTransitionContext,
        features: [RouterFeatureCatalogEntry]
    ) async -> RouterOutcome<R>
    /// Applies `steps` to ``state`` as the Store holds it when the request
    /// executes, so a transaction builds on the requests made before it.
    /// An authority that cannot apply them then rejects the request through
    /// the Store, which reports it like any other rejection. `validated` is
    /// the plan built from ``state`` when the call was made; an authority may
    /// reuse it while the Store still holds that state.
    func dispatchTransaction(
        _ steps: [RouterPlanStep<R>],
        validated: RouterValidatedTransaction<R>?
    ) -> Task<RouterOutcome<R>, Never>
    func present<Value: Sendable>(
        _ route: R,
        style: RouterPresentationStyle,
        options: RouterPresentationOptions,
        expecting: Value.Type
    ) async -> RouterPresentationOutcome<Value>
    func present<Value: Sendable>(
        _ route: R,
        style: RouterPresentationStyle,
        options: RouterPresentationOptions,
        expecting: Value.Type,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterPresentationOutcome<Value>
    func present<Value: Sendable>(
        _ request: RouterPresentationRequest<R, Value>
    ) async -> RouterPresentationOutcome<Value>
    func presentFeature<Value: Sendable>(
        _ route: R,
        style: RouterPresentationStyle,
        options: RouterPresentationOptions,
        expecting: Value.Type,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterPresentationOutcome<Value>
    func presentFeature<Value: Sendable>(
        _ request: RouterTransientPresentationRequest<Value>,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterPresentationOutcome<Value>
    func presentationHandle() -> RouterPresentationHandle?
    func performPresentationAction(
        _ action: RouterAction<R>, using handle: RouterPresentationHandle,
        context: RouterTransitionContext, features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async -> RouterOutcome<R>
    func finishPresentation<Value: Sendable>(returning value: Value) async throws
    func finishPresentation<Value: Sendable>(
        returning value: Value,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async throws
    func finishPresentation<Value: Sendable>(
        _ request: RouterPresentationRequest<R, Value>,
        returning value: Value
    ) async throws
    func finishPresentation<Value: Sendable>(
        _ request: RouterPresentationRequest<R, Value>,
        returning value: Value,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async throws
    func finishFeaturePresentation<Value: Sendable>(
        returning value: Value,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async throws
    func finishFeaturePresentation<Value: Sendable>(
        _ request: RouterPresentationRequest<R, Value>,
        returning value: Value,
        features: [RouterFeatureCatalogEntry],
        executionPrecondition: RouterRequestPrecondition<R>?
    ) async throws
    func reject(_ reason: RouterRejectionReason) -> RouterOutcome<R>
    func reportPlatformAdaptation(_ adaptation: RouterPlatformAdaptation)
    func rebased<Root: Route>(
        replacing owner: RouterScope<Root>, with replacement: RouterAuthority<Root>
    ) -> RouterAuthority<R>?
}

package func prepareRouterFeaturePlan<R: Route>(
    node: RouterNode<R>,
    at path: RouterScopePath,
    in state: RouterState<R>,
    resourceBudget: RouterResourceBudget = .provisional
) -> RouterDeferredResumePreparation<R> {
    do {
        let target = try state.replacingNode(node, at: path, resourceBudget: resourceBudget)
        return .action(.apply(RouterPlan(state: target)))
    } catch {
        return .rejected(routerPreparationRejection(for: error, at: path))
    }
}

/// The reason a request is rejected with when deriving its action from the
/// state at execution throws `error`.
package func routerPreparationRejection(
    for error: any Error,
    at path: RouterScopePath
) -> RouterRejectionReason {
    switch error {
    case let failure as RouterResourceLimitFailure: .resourceLimit(failure)
    case let failure as RouterHostValidationFailure: .hostContract(failure)
    case let error as RouterFeatureProjectionError: .featureProjection(error)
    case let error as RouterStateValidationError: .mutation(.invalidTargetState(error))
    case let error as RouterMutationError: .mutation(error)
    default: .mutation(.incompatibleNavigationTopology(path))
    }
}

/// The one canonical authority published for a route type.
struct RouterAuthority<R: Route>: Sendable {
    let base: any RouterAuthorityProtocol<R>
    let enclosingPresentation: RouterEnclosingPresentationEndpoint<R>?

    init(scope: RouterScope<R>, enclosingPresentation: RouterEnclosingPresentationEndpoint<R>? = nil) {
        self.base = scope
        self.enclosingPresentation = enclosingPresentation
    }

    init(base: some RouterAuthorityProtocol<R>, enclosingPresentation: RouterEnclosingPresentationEndpoint<R>? = nil) {
        self.base = base
        self.enclosingPresentation = enclosingPresentation
    }
}

@MainActor
private protocol RouterAuthorityRebaseBox: Sendable {
    func rebased<Root: Route>(
        replacing owner: RouterScope<Root>, with replacement: RouterAuthority<Root>
    ) -> ErasedRouterAuthority?
}

@MainActor
private final class TypedRouterAuthorityRebaseBox<R: Route>: RouterAuthorityRebaseBox {
    let authority: RouterAuthority<R>
    init(_ authority: RouterAuthority<R>) { self.authority = authority }
    func rebased<Root: Route>(
        replacing owner: RouterScope<Root>, with replacement: RouterAuthority<Root>
    ) -> ErasedRouterAuthority? {
        authority.base.rebased(replacing: owner, with: replacement).map(ErasedRouterAuthority.init)
    }
}

@MainActor
private final class ErasedRouterAuthority: Sendable {
    private let value: Any
    private let rebaseBox: any RouterAuthorityRebaseBox

    init<R: Route>(_ authority: RouterAuthority<R>) {
        value = authority
        rebaseBox = TypedRouterAuthorityRebaseBox(authority)
    }

    func authority<R: Route>(for routeType: R.Type) -> RouterAuthority<R>? {
        _ = routeType
        return value as? RouterAuthority<R>
    }

    func rebased<Root: Route>(
        replacing owner: RouterScope<Root>, with replacement: RouterAuthority<Root>
    ) -> ErasedRouterAuthority? {
        rebaseBox.rebased(replacing: owner, with: replacement)
    }
}

/// Value-semantic route-type registry inherited through the SwiftUI tree.
struct RouterEnvironment: Sendable {
    private var authorities: [ObjectIdentifier: ErasedRouterAuthority] = [:]

    @MainActor
    subscript<R: Route>(routeType: R.Type) -> RouterAuthority<R>? {
        get {
            authorities[ObjectIdentifier(routeType)]?.authority(for: routeType)
        }
        set {
            let key = ObjectIdentifier(routeType)
            if let newValue {
                authorities[key] = ErasedRouterAuthority(newValue)
            } else {
                authorities.removeValue(forKey: key)
            }
        }
    }

    /// Rebuilds the existing finite feature-parent chains over a new rendered
    /// scope. The native host route type itself becomes the direct replacement,
    /// just like ordinary host environment registration; other route types keep
    /// their feature chains. Unrelated Stores/scopes remain untouched; no type dependency graph
    /// or fresh Store is inferred from the navigation value.
    @MainActor
    mutating func rebase<Root: Route>(
        replacing owner: RouterScope<Root>, with replacement: RouterAuthority<Root>
    ) {
        let rootKey = ObjectIdentifier(Root.self)
        for (key, authority) in authorities where key != rootKey {
            if let rebased = authority.rebased(replacing: owner, with: replacement) {
                authorities[key] = rebased
            }
        }
        authorities[rootKey] = ErasedRouterAuthority(replacement)
    }

    @MainActor
    mutating func register<R: Route>(
        _ authority: RouterAuthority<R>,
        for routeType: R.Type
    ) {
        self[routeType] = authority
    }
}
