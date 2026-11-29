// MARK: - RouterScope+Dispatch.swift
// InnoRouterSwiftUI - immediate commits and ordered fire-and-forget dispatch
// Copyright © 2026 Inno Squad. All rights reserved.

import InnoRouterCore

extension RouterScope {
    func performImmediately(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        atRoot: Bool
    ) -> RouterOutcome<R>? {
        // A missing Store or an inadmissible scope is reported by the
        // asynchronous path, which already owns those outcomes. Checking the
        // Store first keeps the default timing from building a request it
        // would discard.
        guard let store, store.canCommitImmediately, resourceAdmissionRejection == nil else { return nil }
        return store.performImmediately(
            atRoot ? action : action.inScope(path),
            context: context,
            expectedRevision: expectedRevision,
            executionPrecondition: combinedExecutionPrecondition(nil)
        )
    }

    /// Applies `steps` to the state the Store holds when the request runs.
    ///
    /// A transaction is the latest in a sequence of fire-and-forget calls, so
    /// it builds on the requests made before it, including ones that have not
    /// executed yet. A plan built when the call was made would either revert
    /// those requests or be rejected as stale because of them. The plan is
    /// built again only when the state has changed since it was last built:
    /// `validated`, the call's own plan, is reused while the state is equal.
    func dispatchTransaction(
        _ steps: [RouterPlanStep<R>],
        validated: RouterValidatedTransaction<R>?
    ) -> Task<RouterOutcome<R>, Never> {
        guard let store else { return Task { Self.missingAuthorityOutcome() } }
        let path = path
        let resourceBudget = store.resourceBudget
        let memo = RouterPreparationMemo<R>()
        if let validated { memo.record(.action(.apply(validated.plan)), for: validated.state) }
        let preparation = memoizedRouterPreparation(memo) { state in
            let builder: () -> [RouterPlanStep<R>] = { steps }
            do {
                return .action(.apply(try RouterPlan(from: state, resourceBudget: resourceBudget, builder)))
            } catch {
                return .rejected(routerPreparationRejection(for: error, at: path))
            }
        }
        if resourceAdmissionRejection == nil, store.canCommitImmediately,
           case .action(let action) = preparation(store.state),
           let outcome = store.performImmediately(
               action, context: .init(), expectedRevision: nil,
               executionPrecondition: combinedExecutionPrecondition(nil), executionPreparation: preparation
           ) {
            return Task { outcome }
        }
        return startDispatch { [self] in
            await performRoot(preparedBy: preparation, context: .init(), executionPrecondition: nil)
        }
    }

    /// Replaces this scope's node with `transform` applied to the node the
    /// Store holds when the request runs, and again when a deferred request
    /// is rebased.
    ///
    /// A feature projection's transaction takes this path, so it builds on
    /// the requests made before it exactly as
    /// ``dispatchTransaction(_:validated:)`` does. Like that request, and
    /// unlike an exact feature plan, it reconciles scope lifetimes instead of
    /// replacing the subtree's ownership, so the requests made after it
    /// through the same scopes stay valid.
    func performFeaturePlan(
        transforming transform: @escaping RouterFeatureNodeTransform<R>,
        context: RouterTransitionContext,
        features: [RouterFeatureCatalogEntry]
    ) async -> RouterOutcome<R> {
        guard let store else { return Self.missingAuthorityOutcome() }
        if let rejection = resourceAdmissionRejection {
            return store.rejectRequest(reason: rejection, context: context)
        }
        let path = path
        let resourceBudget = store.resourceBudget
        // Submission and execution share both derivations while the state
        // they see is equal; a commit in between derives both again.
        let transformed = RouterDerivationMemo<RouterNode<R>, Result<RouterNode<R>, any Error>>()
        let transformNode: @MainActor @Sendable (RouterNode<R>) -> Result<RouterNode<R>, any Error> = { node in
            transformed.value(for: node) { node in Result { try transform(node, resourceBudget) } }
        }
        let preparation = memoizedRouterPreparation(RouterPreparationMemo<R>()) { state in
            guard let current = state.node(at: path) else {
                return .rejected(.mutation(.incompatibleNavigationTopology(path)))
            }
            switch transformNode(current) {
            case .success(let node):
                return prepareRouterFeaturePlan(node: node, at: path, in: state, resourceBudget: resourceBudget)
            case .failure(let error):
                return .rejected(routerPreparationRejection(for: error, at: path))
            }
        }
        // Only describes the request to observers; execution derives it from
        // the state it runs on.
        guard let currentNode = store.state.node(at: path) else {
            return store.rejectRequest(reason: .mutation(.incompatibleNavigationTopology(path)), context: context)
        }
        let submittedNode = (try? transformNode(currentNode).get()) ?? currentNode
        let submittedAction: RouterAction<R> = switch preparation(store.state) {
        case .action(let action): action
        case .rejected: .apply(RouterPlan(state: store.state))
        }
        return await store.perform(
            submittedAction,
            context: context,
            expectedRevision: nil,
            bypassesPolicies: false,
            requestSemantics: .featurePlan(
                scope: path,
                lifetime: sceneLifetime,
                node: submittedNode,
                features: features
            ),
            executionPrecondition: combinedExecutionPrecondition(nil),
            executionPreparation: preparation,
            deferredResumePreparation: { state, _ in preparation(state) }
        )
    }

    func startDispatch<Output: Sendable>(
        _ work: @escaping @MainActor @Sendable () async -> Output
    ) -> Task<Output, Never> {
        store?.startDispatchTask(work) ?? Task { @MainActor in await work() }
    }
}
