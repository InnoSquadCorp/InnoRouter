// MARK: - RouterStore.swift
// InnoRouterSwiftUI - canonical InnoRouter 6 state authority
// Copyright © 2026 Inno Squad. All rights reserved.

import Foundation
import Observation

import InnoRouterCore

/// The single mutable navigation authority for one `@Router` route type.
///
/// Every request is first reduced into a complete candidate value, then offered
/// to policies, and finally committed with one observable state assignment.
/// No mutable router state is held across a suspension.
@MainActor
@Observable
public final class RouterStore<R: Route> {
    /// The complete committed navigation state.
    public var state: RouterState<R> { committedValue.state }

    /// Frozen host contract committed atomically with the navigation value.
    public var hostDescriptor: RouterHostDescriptor<R>? { committedValue.hostDescriptor }

    /// The one observable value behind `state`, `hostDescriptor`, and
    /// `revision`.
    ///
    /// Written out instead of left to `@Observable` for one reason: the macro's
    /// accessors spell `\.committedValue` at every use, and a key path inside a
    /// generic class is instantiated by the runtime each time it is evaluated.
    /// The request pipeline reads this value dozens of times per transition, and
    /// that instantiation measured about a third of the cost of a commit. These
    /// accessors register the same access and mutation with the same key path
    /// identity; only the repeated instantiation is gone.
    var committedValue: RouterCommittedValue<R> {
        get {
            _$observationRegistrar.access(self, keyPath: committedValueKeyPath)
            return committedStorage
        }
        set {
            _$observationRegistrar.withMutation(of: self, keyPath: committedValueKeyPath) {
                committedStorage = newValue
            }
        }
    }

    @ObservationIgnored
    private var committedStorage: RouterCommittedValue<R>
    @ObservationIgnored
    private let committedValueKeyPath: KeyPath<RouterStore<R>, RouterCommittedValue<R>> = \.committedValue

    /// Monotonic committed-state revision used for stale-prepare detection.
    public var revision: UInt64 { committedValue.revision }

    /// Payload-safe unresolved requests released by prepare policies.
    public package(set) var deferredTransitions: [RouterDeferredTransition] = []

    @ObservationIgnored
    public let resourceBudget: RouterResourceBudget
    @ObservationIgnored
    let policies: [RouterPolicy<R>]
    @ObservationIgnored
    let authorization: RouterAuthorizationConfiguration<R>?
    @ObservationIgnored
    let schedulingPolicy: RouterSchedulingPolicy
    @ObservationIgnored
    let dispatchTiming: RouterDispatchTiming
    @ObservationIgnored
    let maximumPendingRequestCount: Int
    @ObservationIgnored
    let requestOverflowStrategy: RouterRequestOverflowStrategy
    @ObservationIgnored
    let policyTimeout: Duration?
    @ObservationIgnored
    let policyOperations: RouterOperationRegistry
    @ObservationIgnored
    let restorationOperations: RouterOperationRegistry
    @ObservationIgnored
    let deferralConfiguration: RouterDeferralConfiguration
    @ObservationIgnored
    let runtimeDependencies: RouterRuntimeDependencies
    @ObservationIgnored
    let broadcaster: EventBroadcaster<RouterEvent<R>>
    @ObservationIgnored
    let requestBroadcaster: EventBroadcaster<RouterRequestObservation<R>>
    @ObservationIgnored
    let onEvent: (@MainActor @Sendable (RouterEvent<R>) -> Void)?
    @ObservationIgnored
    var synchronousEventObservers: [UUID: @MainActor @Sendable (RouterEvent<R>) -> Void] = [:]
    @ObservationIgnored
    var synchronousRequestObservers: [UUID: @MainActor @Sendable (RouterRequestObservation<R>) -> Void] = [:]
    @ObservationIgnored
    var synchronousCancellationObservers: [UUID: @MainActor @Sendable (RouterTransitionID) -> Void] = [:]
    @ObservationIgnored
    var activeTransitionID: RouterTransitionID?
    /// The lane owner that has not started executing yet. See `reserveExecutionLane(for:)`.
    @ObservationIgnored var reservedLaneID: RouterTransitionID?
    @ObservationIgnored var dispatchGate = RouterDispatchGate()
    @ObservationIgnored
    var activeRequestRootID: RouterTransitionID?
    @ObservationIgnored
    var activeRequestKey: RouterRequestKey?
    @ObservationIgnored
    var activeSystemRepairIdentity: RouterSystemRepairIdentity?
    @ObservationIgnored
    var activeQueuedExecutionTask: Task<Void, Never>?
    @ObservationIgnored
    var activePolicyRaces: [RouterTransitionID: RouterTimeoutRace<RouterPolicyDecision>] = [:]
    @ObservationIgnored
    var activeAuthorizationRaces: [RouterTransitionID: RouterTimeoutRace<Bool>] = [:]
    @ObservationIgnored
    var queuedRequests: [QueuedRouterRequest<R>] = []
    @ObservationIgnored
    var queuedSystemRepairs: [QueuedRouterRequest<R>] = []
    @ObservationIgnored
    var cancelledRequestIDs: Set<RouterTransitionID> = []
    @ObservationIgnored
    var requestCompletionWaiters: [
        RouterTransitionID: [CheckedContinuation<Void, Never>]
    ] = [:]
    @ObservationIgnored
    var deferredRequests: [RouterDeferralID: DeferredRouterRequest<R>] = [:]
    @ObservationIgnored
    var deferralExpirationTasks: [RouterDeferralID: RouterDeferralExpiration] = [:]
    @ObservationIgnored
    var scopes: [RouterScopePath: WeakRouterScope<R>] = [:]
    @ObservationIgnored
    var scopeLifetimes: [RouterScopePath: RouterScopeRuntimeLifetime<R>]
    @ObservationIgnored
    var presentationLifetimes: [UUID: RouterPresentationRuntimeLifetime]
    @ObservationIgnored
    var presentationLifetimeObservations: [RouterScopePath: RouterPresentationLifetimeObservation] = [:]
    @ObservationIgnored
    var scopeLifetimeObservations: [RouterScopePath: RouterScopeLifetimeObservation] = [:]
    @ObservationIgnored
    var presentationWaiters: [UUID: AnyRouterPresentationWaiter] = [:]
    @ObservationIgnored
    var presentationRequestIDs: [UUID: Set<RouterTransitionID>] = [:]
    @ObservationIgnored
    package var platformAdaptationHistory = RouterPlatformAdaptationHistory()
    @ObservationIgnored
    var immersiveSpaceLifecycleToken: UUID?
    @ObservationIgnored
    var windowLifecycleTokens: [UUID: UUID]
    @ObservationIgnored
    let sceneRestorationRegistry = RouterSceneRestorationRegistry()
    @ObservationIgnored
    let immersiveActivationStoreID = UUID()
    @ObservationIgnored
    var immersiveActivation: RouterImmersiveActivationRecord<R>?
    @ObservationIgnored
    var pendingImmersiveDismissal: RouterImmersiveDismissal<R>?
    // Effect identity must wake the Driver even for an accepted unchanged close.
    var immersiveDismissalEpoch: UUID?

    /// A multicast stream of correlated transition events.
    public var events: AsyncStream<RouterEvent<R>> {
        broadcaster.stream()
    }

    /// Opt-in stream of resource-admitted requests before scheduling or reduction.
    /// Oversized inputs produce only a payload-safe terminal rejection event.
    public var requestObservations: AsyncStream<RouterRequestObservation<R>> {
        requestBroadcaster.stream()
    }

    /// Creates an empty root stack with the library's finite default budget.
    /// This overload has no external state or configuration to validate.
    public convenience init() {
        self.init(validatedState: .rootStack, configuration: .init())
    }

    /// No application state, declaration or configuration is accepted here.
    /// Keeps the empty native stack convenience nonthrowing without a trap.
    package static func makeDefaultHostedStack() -> RouterStore<R> {
        RouterStore(validatedState: .rootStack, configuration: .init(hostDescriptor: .init(
            root: .stack, rootDeclarations: [.init(path: [], meaning: .declarationID("router.root"))]
        )))
    }

    /// Validates resource, structural, and scene-catalog invariants before
    /// creating any scopes or retaining the supplied state.
    public convenience init(
        initialState: RouterState<R>,
        configuration: RouterStoreConfiguration<R> = .init()
    ) throws {
        try configuration.validate()
        try configuration.resourceBudget.validate(initialState)
        try initialState.validate()
        try configuration.hostDescriptor?.validate(initialState, resourceBudget: configuration.resourceBudget)
        if let error = Self.sceneCatalogValidationError(in: initialState) {
            throw error
        }
        self.init(validatedState: initialState, configuration: configuration)
    }

    private init(
        validatedState initialState: RouterState<R>,
        configuration: RouterStoreConfiguration<R>
    ) {
        self.resourceBudget = configuration.resourceBudget
        self.committedStorage = .init(state: initialState, hostDescriptor: configuration.hostDescriptor)
        let scopeLifetimes = Self.makeScopeLifetimes(in: initialState)
        self.scopeLifetimes = scopeLifetimes
        self.presentationLifetimes = Self.makePresentationLifetimes(in: initialState, scopes: scopeLifetimes)
        self.policies = configuration.policies
        self.authorization = configuration.authorization
        self.schedulingPolicy = configuration.schedulingPolicy
        self.dispatchTiming = configuration.dispatchTiming
        self.maximumPendingRequestCount = resourceBudget.maximumPendingRequests
        self.requestOverflowStrategy = configuration.requestOverflowStrategy
        self.policyTimeout = resourceBudget.policyTimeout
        self.policyOperations = RouterOperationRegistry(
            maximumCount: resourceBudget.maximumActivePolicyOperations
        )
        self.restorationOperations = RouterOperationRegistry(
            maximumCount: resourceBudget.maximumActiveRestorationOperations
        )
        var deferrals = configuration.deferrals
        deferrals.maximumPendingCount = resourceBudget.maximumDeferrals
        deferrals.timeToLive = resourceBudget.deferralLifetime
        self.deferralConfiguration = deferrals
        self.runtimeDependencies = configuration.runtimeDependencies
        self.broadcaster = EventBroadcaster(
            bufferingPolicy: configuration.eventBufferingPolicy
        )
        self.requestBroadcaster = EventBroadcaster(
            bufferingPolicy: configuration.eventBufferingPolicy
        )
        self.onEvent = configuration.onEvent
        self.windowLifecycleTokens = Dictionary(
            uniqueKeysWithValues: initialState.windows.map { ($0.id, UUID()) }
        )
        self.immersiveSpaceLifecycleToken = initialState.immersiveSpace.map { _ in UUID() }
    }

    /// Creates a root stack after resource admission of its supplied path.
    public convenience init(
        initialPath: [R],
        configuration: RouterStoreConfiguration<R> = .init()
    ) throws {
        try configuration.validate()
        let state = try RouterStateDraft<R>(root: .stack(path: initialPath))
            .build(resourceBudget: configuration.resourceBudget)
        try self.init(initialState: state, configuration: configuration)
    }

    /// Even an empty configured Store uses throwing input admission. A future
    /// configuration can narrow its resources without hiding initialization errors.
    public convenience init(configuration: RouterStoreConfiguration<R>) throws {
        try self.init(initialState: .rootStack, configuration: configuration)
    }

    /// Performs one request through reduce, prepare, stale-check, and commit.
    ///
    /// Requests are serialized by default, so rapid view and system events
    /// retain FIFO ordering while an async policy is suspended. Configure
    /// `.rejectWhileBusy` only when immediate back-pressure is required.
    public func perform(
        _ action: RouterAction<R>,
        context: RouterTransitionContext = .init()
    ) async -> RouterOutcome<R> {
        await perform(
            action,
            context: context,
            expectedRevision: nil,
            bypassesPolicies: false,
            startingPolicyIndex: 0,
            transitionID: runtimeDependencies.makeTransitionID()
        )
    }

    package func reserveTransitionID() -> RouterTransitionID {
        runtimeDependencies.makeTransitionID()
    }
}

enum RouterExecutionAdmission<R: Route> {
    case action(RouterAction<R>)
    case terminal(RouterOutcome<R>)
}

/// A request that passed every synchronous admission stage and announced its
/// transition. Only authorization, policies, and the commit remain.
@MainActor
struct RouterStartedExecution<R: Route> {
    let transition: RouterTransition<R>
    /// The request precondition combined with any transient-selection fence.
    let executionPrecondition: RouterRequestPrecondition<R>?
    let selection: RouterTransientSelectionPreparation<R>?
}

@MainActor
enum RouterExecutionStart<R: Route> {
    case terminal(RouterOutcome<R>)
    case started(RouterStartedExecution<R>)
}

extension RouterStore {
    /// Runs every stage that precedes authorization and policies. All of it is
    /// synchronous, so the asynchronous and immediate pipelines share it.
    ///
    /// A `.started` result transfers ownership of the prepared transient
    /// selection to the caller, which must clear it when the request ends.
    private func startExecution(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        transitionID: RouterTransitionID,
        requestRootID: RouterTransitionID,
        authorization: RouterRequestAuthorization<R>?,
        lifetimeMutation: RouterScopeLifetimeMutation,
        hostReplacement: RouterHostReplacement<R>?,
        presentationCompletionOwner: RouterPresentationCompletionOwner,
        executionPrecondition: RouterRequestPrecondition<R>?,
        executionPreparation: RouterRequestPreparationBuilder<R>?
    ) -> RouterExecutionStart<R> {
        let preparedAction: RouterAction<R>
        switch admitExecution(
            action,
            context: context,
            expectedRevision: expectedRevision,
            transitionID: transitionID,
            executionPrecondition: executionPrecondition,
            executionPreparation: executionPreparation
        ) {
        case .action(let action):
            preparedAction = action
        case .terminal(let outcome):
            return .terminal(outcome)
        }

        let initialState = state, initialRevision = revision
        let proposedState: RouterState<R>
        do {
            proposedState = try makeProposedState(preparedAction, from: initialState, hostReplacement: hostReplacement)
        } catch let failure as RouterResourceLimitFailure {
            return .terminal(reject(transitionID, reason: .resourceLimit(failure), context: context))
        } catch let failure as RouterHostValidationFailure {
            return .terminal(reject(transitionID, reason: .hostContract(failure), context: context))
        } catch let error as RouterMutationError {
            return .terminal(reject(
                transitionID,
                reason: .mutation(error),
                context: context,
                action: preparedAction
            ))
        } catch {
            preconditionFailure("RouterReducer surfaced an undocumented error: \(error)")
        }

        // A pending typed show reserves its ID for its own request lineage.
        // Descriptor-only or restore requests cannot acquire its result waiter.
        if let id = pendingPresentationConflict(in: proposedState, requestRootID: requestRootID) {
            return .terminal(reject(transitionID, reason: .mutation(.presentationIdentityConflict(id)),
                                    context: context, action: preparedAction))
        }

        let selection: RouterTransientSelectionPreparation<R>?
        switch prepareTransientSelection(for: preparedAction, owner: presentationCompletionOwner) {
        case .none: selection = nil
        case .ready(let prepared): selection = prepared
        case .rejected(let reason):
            return .terminal(reject(transitionID, reason: reason, context: context, action: preparedAction))
        }
        var transfersSelection = false
        defer { if !transfersSelection { selection?.clear() } }
        let originalPrecondition = executionPrecondition
        let executionPrecondition: RouterRequestPrecondition<R>? = if let selectedPrecondition = selection?.precondition {
            { state in originalPrecondition?(state) ?? selectedPrecondition(state) }
        } else { originalPrecondition }
        if let reason = executionPrecondition?(state) {
            return .terminal(reject(transitionID, reason: reason, context: context, action: preparedAction))
        }

        if proposedState == initialState && hostReplacement == nil && !lifetimeMutation.replacesOwnership
            && self.authorization == nil && authorization?.configuration == nil {
            return .terminal(unchangedOutcome(
                id: transitionID,
                state: initialState,
                revision: initialRevision,
                action: preparedAction,
                context: context
            ))
        }

        let transition = RouterTransition(
            id: transitionID,
            action: preparedAction,
            initialState: initialState,
            proposedState: proposedState,
            initialRevision: initialRevision,
            context: context
        )
        emit(.started(transition))
        transfersSelection = true
        return .started(.init(
            transition: transition,
            executionPrecondition: executionPrecondition,
            selection: selection
        ))
    }

    func execute(
        _ action: RouterAction<R>,
        context: RouterTransitionContext,
        expectedRevision: UInt64?,
        bypassesPolicies: Bool,
        startingPolicyIndex: Int,
        transitionID: RouterTransitionID,
        requestRootID: RouterTransitionID,
        requestSemantics: RouterRequestSemantics<R>,
        replayLimitationCode: String?,
        authorization: RouterRequestAuthorization<R>?,
        lifetimeMutation: RouterScopeLifetimeMutation,
        hostReplacement: RouterHostReplacement<R>?,
        presentationCompletionOwner: RouterPresentationCompletionOwner,
        executionPrecondition: RouterRequestPrecondition<R>?,
        executionPreparation: RouterRequestPreparationBuilder<R>?,
        deferredResumePreparation: RouterDeferredResumePreparationBuilder<R>?
    ) async -> RouterOutcome<R> {
        defer { finishExecution(transitionID) }

        let started: RouterStartedExecution<R>
        switch startExecution(
            action,
            context: context,
            expectedRevision: expectedRevision,
            transitionID: transitionID,
            requestRootID: requestRootID,
            authorization: authorization,
            lifetimeMutation: lifetimeMutation,
            hostReplacement: hostReplacement,
            presentationCompletionOwner: presentationCompletionOwner,
            executionPrecondition: executionPrecondition,
            executionPreparation: executionPreparation
        ) {
        case .terminal(let outcome): return outcome
        case .started(let value): started = value
        }
        defer { started.selection?.clear() }
        let transition = started.transition
        let executionPrecondition = started.executionPrecondition

        if let rejection = await prepareAuthorization(
            for: transition, request: authorization, executionPrecondition: executionPrecondition
        ) {
            return reject(transitionID, reason: rejection, context: context, action: transition.action)
        }

        let preparation = await prepare(
            for: transition,
            bypassesPolicies: bypassesPolicies,
            startingAt: startingPolicyIndex,
            requestSemantics: requestSemantics,
            replayLimitationCode: replayLimitationCode,
            authorization: authorization,
            lifetimeMutation: lifetimeMutation,
            hostReplacement: hostReplacement,
            requestRootID: requestRootID,
            presentationCompletionOwner: presentationCompletionOwner,
            executionPrecondition: executionPrecondition,
            deferredResumePreparation: deferredResumePreparation
        )
        return resolvePreparedTransition(
            preparation,
            transition: transition,
            requestRootID: requestRootID,
            presentationCompletionOwner: presentationCompletionOwner,
            lifetimeMutation: lifetimeMutation,
            hostReplacement: hostReplacement,
            executionPrecondition: executionPrecondition
        )
    }

    /// The pipeline of ``execute`` for a Store that has no asynchronous stage:
    /// no policy and no authorization can suspend, so the request commits
    /// before this call returns.
    ///
    /// The caller establishes that precondition through
    /// ``canCommitImmediately`` and admits `request` as a plain action, with no
    /// authorization, ownership replacement, or host replacement. Admission,
    /// reduction, events, and commit are the same code the asynchronous
    /// pipeline runs; only the two awaits are absent, and with nothing to
    /// await they could not have changed the outcome.
    func executeImmediately(
        _ request: RouterAdmittedRequest<R>,
        executionPreparation: RouterRequestPreparationBuilder<R>?
    ) -> RouterOutcome<R> {
        let transitionID = request.transitionID
        defer { finishExecution(transitionID) }

        let started: RouterStartedExecution<R>
        switch startExecution(
            request.action,
            context: request.context,
            expectedRevision: request.expectedRevision,
            transitionID: transitionID,
            requestRootID: request.rootID,
            authorization: nil,
            lifetimeMutation: .reconcile,
            hostReplacement: nil,
            presentationCompletionOwner: request.presentationCompletionOwner,
            executionPrecondition: request.executionPrecondition,
            executionPreparation: executionPreparation
        ) {
        case .terminal(let outcome): return outcome
        case .started(let value): started = value
        }
        defer { started.selection?.clear() }

        // Mirrors the cancellation check that opens policy preparation.
        guard !requestCancellationIsPending(transitionID) else {
            return reject(
                transitionID, reason: .cancelled, context: request.context, action: started.transition.action
            )
        }
        return resolvePreparedTransition(
            .allowed,
            transition: started.transition,
            requestRootID: request.rootID,
            presentationCompletionOwner: request.presentationCompletionOwner,
            lifetimeMutation: .reconcile,
            hostReplacement: nil,
            executionPrecondition: started.executionPrecondition
        )
    }

    private func resolvePreparedTransition(
        _ preparation: RouterPolicyPreparation,
        transition: RouterTransition<R>,
        requestRootID: RouterTransitionID,
        presentationCompletionOwner: RouterPresentationCompletionOwner,
        lifetimeMutation: RouterScopeLifetimeMutation,
        hostReplacement: RouterHostReplacement<R>?,
        executionPrecondition: RouterRequestPrecondition<R>?
    ) -> RouterOutcome<R> {
        switch preparation {
        case .allowed:
            return commitPreparedTransition(
                transition,
                requestRootID: requestRootID,
                presentationCompletionOwner: presentationCompletionOwner,
                lifetimeMutation: lifetimeMutation,
            hostReplacement: hostReplacement,
                executionPrecondition: executionPrecondition
            )
        case .rejected(let reason):
            return reject(
                transition.id,
                reason: reason,
                context: transition.context,
                action: transition.action
            )
        case .deferred(let deferral):
            emit(
                .deferred(
                    transitionID: transition.id,
                    state: state,
                    revision: revision,
                    deferral: deferral,
                    context: transition.context
                )
            )
            refreshScopes(after: transition.action, context: transition.context)
            return .deferred(
                id: transition.id,
                state: state,
                revision: revision,
                deferral: deferral
            )
        }
    }
}
