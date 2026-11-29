import Foundation

import InnoRouterCore

@MainActor
extension RouterStore {
    func commitPreparedTransition(
        _ transition: RouterTransition<R>,
        requestRootID: RouterTransitionID,
        presentationCompletionOwner: RouterPresentationCompletionOwner,
        lifetimeMutation: RouterScopeLifetimeMutation,
        hostReplacement: RouterHostReplacement<R>?,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) -> RouterOutcome<R> {
        guard revision == transition.initialRevision else {
            return reject(
                transition.id,
                reason: .staleState(
                    expectedRevision: transition.initialRevision,
                    actualRevision: revision
                ),
                context: transition.context,
                action: transition.action
            )
        }
        guard !requestCancellationIsPending(transition.id) else {
            return reject(
                transition.id,
                reason: .cancelled,
                context: transition.context,
                action: transition.action
            )
        }
        if let rejection = executionPrecondition?(state) {
            return reject(
                transition.id,
                reason: rejection,
                context: transition.context,
                action: transition.action
            )
        }
        guard !requestCancellationIsPending(transition.id) else {
            return reject(
                transition.id,
                reason: .cancelled,
                context: transition.context,
                action: transition.action
            )
        }

        do {
            try (hostReplacement?.descriptor ?? hostDescriptor)?.validate(
                transition.proposedState, resourceBudget: resourceBudget
            )
        } catch {
            return reject(transition.id, reason: .hostContract(error), context: transition.context)
        }

        let isUnchanged = hostReplacement == nil && transition.proposedState == transition.initialState
        // Catalog resolvers and equality are synchronous application work. A
        // cancellation or captured authority change during validation must be
        // observed before entering the irreversible publication section.
        if let rejection = executionPrecondition?(state) {
            return reject(transition.id, reason: rejection, context: transition.context)
        }
        guard !requestCancellationIsPending(transition.id) else {
            return reject(transition.id, reason: .cancelled, context: transition.context)
        }
        if isUnchanged {
            let previousScopes = Array(scopes.values)
            let retired = updateScopeLifetimes(after: state, mutation: lifetimeMutation, requestRootID: requestRootID)
            finishDismissedPresentations(
                ids: retired, before: transition.initialState, action: transition.action,
                owner: presentationCompletionOwner
            )
            return unchangedOutcome(
                id: transition.id, state: state, revision: revision,
                action: transition.action, context: transition.context,
                including: previousScopes
            )
        }
        return commitOutcome(
            id: transition.id,
            requestRootID: requestRootID,
            before: transition.initialState,
            after: transition.proposedState,
            action: transition.action,
            context: transition.context,
            lifetimeMutation: lifetimeMutation,
            hostReplacement: hostReplacement,
            presentationCompletionOwner: presentationCompletionOwner
        )
    }

    func makeProposedState(
        _ action: RouterAction<R>,
        from initialState: RouterState<R>,
        hostReplacement: RouterHostReplacement<R>?
    ) throws -> RouterState<R> {
        let proposedState = try RouterReducer.reduce(action, from: initialState, resourceBudget: resourceBudget)
        try (hostReplacement?.descriptor ?? hostDescriptor)?.validate(proposedState, resourceBudget: resourceBudget)
        if let error = Self.sceneCatalogValidationError(in: proposedState) {
            throw error
        }
        return proposedState
    }

    func unchangedOutcome(
        id: RouterTransitionID,
        state: RouterState<R>,
        revision: UInt64,
        action: RouterAction<R>,
        context: RouterTransitionContext,
        including previousScopes: [WeakRouterScope<R>] = []
    ) -> RouterOutcome<R> {
        reconcileImmersiveActivationUnchanged(action)
        // Outside the request's animation, like a rejection or a deferral: no
        // new state was committed, so a native binding re-read here returns
        // to the value it already showed instead of starting a transition.
        refreshScopes(after: action, context: context, including: previousScopes)
        emit(.unchanged(
            transitionID: id,
            state: state,
            revision: revision,
            context: context
        ))
        return .unchanged(id: id, state: state, revision: revision)
    }

    func commitOutcome(
        id: RouterTransitionID,
        requestRootID: RouterTransitionID,
        before: RouterState<R>,
        after: RouterState<R>,
        action: RouterAction<R>,
        context: RouterTransitionContext,
        lifetimeMutation: RouterScopeLifetimeMutation,
        hostReplacement: RouterHostReplacement<R>?,
        presentationCompletionOwner: RouterPresentationCompletionOwner
    ) -> RouterOutcome<R> {
        let previousScopes = Array(scopes.values)
        // A host replacement changes what the graph means even when its
        // value is the same, so it always takes the general path.
        let changedPaths = hostReplacement == nil && !lifetimeMutation.replacesOwnership
            ? Self.subtreesChanged(from: before, to: after) : nil
#if DEBUG
        let previousSceneLifetime = immersiveSpaceLifecycleToken
#endif
        let oldRevision = revision
        var retired: Set<UUID> = []
        // Hosts render the scope projections and the lifetime slots behind
        // presentation handles, not only `state`. Publishing all of them, in
        // their usual order, inside one transaction gives every view that
        // reads any of them the request's animation.
        RouterNativeTransaction.commit(animation: context.animation) {
            retired = updateScopeLifetimes(
                after: after, mutation: lifetimeMutation, requestRootID: requestRootID,
                keepsStructure: changedPaths != nil
            )
            updateSceneLifecycleTokens(before: before, after: after)
            commit(after, hostReplacement: hostReplacement)
            reconcileImmersiveActivationCommit(
                before: before, after: after, action: action,
                hostReplacement: hostReplacement != nil, oldRevision: oldRevision
            )
            refreshScopes(after: action, context: context, including: previousScopes, changedPaths: changedPaths)
        }
#if DEBUG
        if previousSceneLifetime != immersiveSpaceLifecycleToken {
            RouterSceneLifecycleTrace.record("scene.commit", "transition=\(id) revision=\(revision) previousLifetime=\(String(describing: previousSceneLifetime)) currentLifetime=\(String(describing: immersiveSpaceLifecycleToken)) source=\(context.source)")
        }
#endif
        finishDismissedPresentations(
            ids: retired,
            before: before,
            action: action,
            owner: presentationCompletionOwner
        )
        emit(.committed(
            transitionID: id,
            before: before,
            after: after,
            revision: revision,
            context: context
        ))
        return .applied(id: id, before: before, after: after, revision: revision)
    }

    /// The one assignment of an accepted transition. The caller wraps it in
    /// the request's ``RouterNativeTransaction``.
    func commit(
        _ proposedState: RouterState<R>,
        hostReplacement: RouterHostReplacement<R>?
    ) {
        committedValue = .init(
            state: proposedState,
            hostDescriptor: hostReplacement?.descriptor ?? hostDescriptor,
            hostGeneration: hostReplacement == nil ? committedValue.hostGeneration : UUID(),
            revision: revision &+ 1
        )
    }
}
