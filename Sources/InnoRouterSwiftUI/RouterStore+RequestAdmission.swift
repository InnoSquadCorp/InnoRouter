// MARK: - RouterStore+RequestAdmission.swift
// InnoRouterSwiftUI - request input admission and execution scheduling
// Copyright © 2026 Inno Squad. All rights reserved.

import InnoRouterCore

/// A request that passed input admission and was announced to request
/// observers. Both pipelines schedule and execute it from this value.
@MainActor
struct RouterAdmittedRequest<R: Route> {
    let action: RouterAction<R>
    let context: RouterTransitionContext
    let expectedRevision: UInt64?
    let transitionID: RouterTransitionID
    let rootID: RouterTransitionID
    let presentationCompletionOwner: RouterPresentationCompletionOwner
    let replayLimitationCode: String?
    /// The caller's precondition combined with the host-generation and
    /// authorization fences captured at admission.
    let executionPrecondition: RouterRequestPrecondition<R>?
}

@MainActor
enum RouterRequestAdmission<R: Route> {
    case admitted(RouterAdmittedRequest<R>)
    case rejected(RouterOutcome<R>)
}

extension RouterStore {
    package func perform(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        bypassesPolicies: Bool,
        startingPolicyIndex: Int = 0,
        transitionID: RouterTransitionID? = nil,
        requestRootID: RouterTransitionID? = nil,
        requestSemantics: RouterRequestSemantics<R> = .action,
        authorization: RouterRequestAuthorization<R>? = nil,
        lifetimeMutation: RouterScopeLifetimeMutation = .reconcile,
        hostReplacement: RouterHostReplacement<R>? = nil,
        executionPrecondition: RouterRequestPrecondition<R>? = nil,
        executionPreparation: RouterRequestPreparationBuilder<R>? = nil,
        deferredResumePreparation: RouterDeferredResumePreparationBuilder<R>? = nil,
        systemRepairIdentity: RouterSystemRepairIdentity? = nil,
        presentationResumeAuthority: RouterPresentationResumeAuthority? = nil
    ) async -> RouterOutcome<R> {
        let transitionID = transitionID ?? runtimeDependencies.makeTransitionID()
        let request: RouterAdmittedRequest<R>
        switch admitRequest(
            action,
            context: context,
            expectedRevision: expectedRevision,
            transitionID: transitionID,
            rootID: requestRootID ?? transitionID,
            semantics: requestSemantics,
            authorization: authorization,
            lifetimeMutation: lifetimeMutation,
            executionPrecondition: executionPrecondition,
            hasPreparation: executionPreparation != nil || deferredResumePreparation != nil,
            systemRepairIdentity: systemRepairIdentity,
            presentationResumeAuthority: presentationResumeAuthority
        ) {
        case .rejected(let outcome): return outcome
        case .admitted(let admitted): request = admitted
        }

        return await withTaskCancellationHandler {
            if Task.isCancelled {
                observeCancellation(transitionID)
                return reject(
                    transitionID,
                    reason: .cancelled,
                    context: context,
                    action: action
                )
            }
            // The request a lane was reserved for takes that lane over.
            if let activeTransitionID, reservedLaneID != transitionID {
                switch schedulingPolicy {
                case .rejectWhileBusy where !bypassesPolicies:
                    return reject(
                        transitionID,
                        reason: .busy(activeTransition: activeTransitionID),
                        context: context,
                        action: action
                    )
                case .rejectWhileBusy, .serialize:
                    return await withCheckedContinuation { continuation in
                        if requestCancellationIsPending(transitionID) {
                            cancelledRequestIDs.remove(transitionID)
                            continuation.resume(
                                returning: reject(
                                    transitionID,
                                    reason: .cancelled,
                                    context: context,
                                    action: action
                                )
                            )
                        } else {
                            enqueue(
                                QueuedRouterRequest(
                                    id: transitionID,
                                    rootID: request.rootID,
                                    action: action,
                                    context: context,
                                    presentationCompletionOwner: request.presentationCompletionOwner,
                                    semantics: requestSemantics,
                                    replayLimitationCode: request.replayLimitationCode,
                                    authorization: authorization,
                                    lifetimeMutation: lifetimeMutation,
                                    hostReplacement: hostReplacement,
                                    expectedRevision: expectedRevision,
                                    bypassesPolicies: bypassesPolicies,
                                    systemRepairIdentity: systemRepairIdentity,
                                    startingPolicyIndex: startingPolicyIndex,
                                    executionPrecondition: request.executionPrecondition,
                                    executionPreparation: executionPreparation,
                                    deferredResumePreparation: deferredResumePreparation,
                                    continuation: continuation
                                )
                            )
                        }
                    }
                }
            }

            beginExecution(transitionID, rootID: request.rootID,
                           requestKey: context.requestKey, systemRepairIdentity: systemRepairIdentity)
            return await execute(
                action,
                context: context,
                expectedRevision: expectedRevision,
                bypassesPolicies: bypassesPolicies,
                startingPolicyIndex: startingPolicyIndex,
                transitionID: transitionID,
                requestRootID: request.rootID,
                requestSemantics: requestSemantics,
                replayLimitationCode: request.replayLimitationCode,
                authorization: authorization,
                lifetimeMutation: lifetimeMutation,
                hostReplacement: hostReplacement,
                presentationCompletionOwner: request.presentationCompletionOwner,
                executionPrecondition: request.executionPrecondition,
                executionPreparation: executionPreparation,
                deferredResumePreparation: deferredResumePreparation
            )
        } onCancel: {
            Task { @MainActor [weak self] in
                self?.cancelRequest(transitionID)
            }
        }
    }

    /// Whether a plain request can run to its terminal outcome without
    /// suspending: nothing is in flight, and no policy or authorization exists
    /// that the asynchronous pipeline would have to await.
    ///
    /// A cancelled calling task is excluded as well. The asynchronous path
    /// starts a fresh unstructured task, so its request does not inherit the
    /// caller's cancellation; running inline would, and would reject the
    /// request.
    var canCommitImmediately: Bool {
        dispatchTiming == .immediateWhenIdle
            && activeTransitionID == nil
            && queuedRequests.isEmpty
            && queuedSystemRepairs.isEmpty
            && policies.isEmpty
            && authorization == nil
            && dispatchGate.isOpen
            && !Task.isCancelled
    }

    /// Starts fire-and-forget work on its own task and counts it until that
    /// task begins, so ``canCommitImmediately`` stays false while an earlier
    /// request is still on its way to admission.
    ///
    /// The count is released at the top of the task. When `work` submits its
    /// request before it first suspends, as a dispatched action does, that is
    /// the main-actor job that admits the request, so nothing can run between
    /// the two. Work that suspends first, such as a presentation cancellation
    /// waiting for the request it cancels, is not counted while it waits.
    func startDispatchTask<Output: Sendable>(
        _ work: @escaping @MainActor @Sendable () async -> Output
    ) -> Task<Output, Never> {
        dispatchGate.unstartedDispatches += 1
        return Task { @MainActor [weak self] in
            self?.dispatchGate.unstartedDispatches -= 1
            return await work()
        }
    }

    /// Commits a plain request before returning, or returns `nil` when the
    /// request has to take the asynchronous pipeline.
    ///
    /// This is the synchronous counterpart of ``perform(_:context:)`` for the
    /// case where that pipeline would never suspend. It admits the request
    /// through the same ``admitRequest`` as that pipeline, as a plain action
    /// with no authorization, ownership replacement, host replacement, or
    /// resume authority, then takes the idle lane and executes.
    func performImmediately(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        executionPrecondition: RouterRequestPrecondition<R>?,
        executionPreparation: RouterRequestPreparationBuilder<R>? = nil
    ) -> RouterOutcome<R>? {
        guard canCommitImmediately else { return nil }
        let transitionID = runtimeDependencies.makeTransitionID()
        let request: RouterAdmittedRequest<R>
        switch admitRequest(
            action,
            context: context,
            expectedRevision: expectedRevision,
            transitionID: transitionID,
            rootID: transitionID,
            semantics: .action,
            authorization: nil,
            lifetimeMutation: .reconcile,
            executionPrecondition: executionPrecondition,
            hasPreparation: executionPreparation != nil,
            systemRepairIdentity: nil,
            presentationResumeAuthority: nil
        ) {
        case .rejected(let outcome): return outcome
        case .admitted(let admitted): request = admitted
        }
        beginExecution(transitionID, rootID: request.rootID,
                       requestKey: context.requestKey, systemRepairIdentity: nil)
        dispatchGate.ignoresTaskCancellation = true
        defer { dispatchGate.ignoresTaskCancellation = false }
        return executeImmediately(request, executionPreparation: executionPreparation)
    }

    /// The steps every request takes before it is scheduled, in this order:
    /// ownership and input admission, replay classification, the execution
    /// fences, and request observation. The asynchronous `perform` and
    /// ``performImmediately(_:context:expectedRevision:executionPrecondition:executionPreparation:)``
    /// both start here, so the two pipelines cannot admit a request differently.
    private func admitRequest(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        transitionID: RouterTransitionID,
        rootID: RouterTransitionID,
        semantics: RouterRequestSemantics<R>,
        authorization: RouterRequestAuthorization<R>?,
        lifetimeMutation: RouterScopeLifetimeMutation,
        executionPrecondition: RouterRequestPrecondition<R>?,
        hasPreparation: Bool,
        systemRepairIdentity: RouterSystemRepairIdentity?,
        presentationResumeAuthority: RouterPresentationResumeAuthority?
    ) -> RouterRequestAdmission<R> {
        if let rejection = requestAdmissionRejection(
            for: action, context: context, presentationResumeAuthority: presentationResumeAuthority
        ) {
            return .rejected(reject(transitionID, reason: rejection, context: context))
        }
        // Resumes carry the original admission classification. Internal host,
        // lifetime, and authorization fences must not reclassify a portable
        // request, while original runtime limitations must never be erased.
        let replayLimitation = replayLimitationCode(
            action: action, semantics: semantics, authorization: authorization,
            lifetimeMutation: lifetimeMutation,
            hasPrecondition: executionPrecondition != nil,
            hasPreparation: hasPreparation,
            resumeAuthority: presentationResumeAuthority
        )
        let executionPrecondition = requestExecutionPrecondition(
            action: action, authorization: authorization, existing: executionPrecondition,
            systemRepairIdentity: systemRepairIdentity, isResumed: presentationResumeAuthority != nil
        )
        observeRequest(
            id: transitionID,
            action: action,
            context: context,
            expectedRevision: expectedRevision,
            semantics: semantics,
            replayLimitationCode: replayLimitation
        )
        return .admitted(.init(
            action: action,
            context: context,
            expectedRevision: expectedRevision,
            transitionID: transitionID,
            rootID: rootID,
            presentationCompletionOwner: presentationResumeAuthority?.owner ?? .transition(transitionID),
            replayLimitationCode: replayLimitation,
            executionPrecondition: executionPrecondition
        ))
    }

    /// Validates request ownership and input before publishing or scheduling it.
    /// Rejections omit the action so inadmissible input is never described.
    private func requestAdmissionRejection(
        for action: RouterAction<R>,
        context: RouterTransitionContext,
        presentationResumeAuthority: RouterPresentationResumeAuthority?
    ) -> RouterRejectionReason? {
        if let authority = presentationResumeAuthority {
            guard authority.store == ObjectIdentifier(self), context.resumedDeferral == authority.id else {
                return .deferralConflict(authority.id)
            }
        }
        do {
            try resourceBudget.validateInput(action)
            return nil
        } catch {
            return .resourceLimit(error)
        }
    }
}
