// MARK: - RouterStateRestoration+Observation.swift
// InnoRouterSwiftUI - commit observation and the initial restore request it tracks
// Copyright © 2026 Inno Squad. All rights reserved.

import InnoRouterCore

@MainActor
extension RouterRestorationDriver {
    func startObservation() {
        guard observationID == nil else { return }
        observationID = store.addSynchronousEventObserver { [weak self] event in
            self?.observe(event)
        }
    }

    private func observe(_ event: RouterEvent<R>) {
        switch event {
        case .committed(let transitionID, _, _, _, let context):
            automaticSaveIsEnabled = true
            finishRestoreIfNeeded(transitionID: transitionID, context: context)
            scheduleSave()
        case .unchanged(let transitionID, _, _, let context):
            if isActiveRestoreEvent(transitionID: transitionID, context: context) {
                automaticSaveIsEnabled = true
            }
            finishRestoreIfNeeded(transitionID: transitionID, context: context)
        case .rejected(let transitionID, _, _, _, let context):
            finishRestoreIfNeeded(transitionID: transitionID, context: context)
        case .deferred(let transitionID, _, _, let deferral, let context):
            guard isActiveRestoreEvent(transitionID: transitionID, context: context) else {
                return
            }
            activeRestoreDeferralID = deferral.id
        case .started, .policyPrepared, .platformAdapted:
            break
        }
    }

    private func finishRestoreIfNeeded(
        transitionID: RouterTransitionID,
        context: RouterTransitionContext
    ) {
        guard isActiveRestoreEvent(transitionID: transitionID, context: context) else {
            return
        }
        clearActiveRestoreRequest()
    }

    private func isActiveRestoreEvent(
        transitionID: RouterTransitionID,
        context: RouterTransitionContext
    ) -> Bool {
        guard context.source == .restoration else { return false }
        if transitionID == activeRestoreTransitionID { return true }
        guard let activeRestoreDeferralID else { return false }
        return context.resumedDeferral == activeRestoreDeferralID
    }

    func clearActiveRestoreRequest(_ matching: RouterTransitionID? = nil) {
        guard matching == nil || activeRestoreRequestRootID == matching else { return }
        activeRestoreTransitionID = nil
        activeRestoreRequestRootID = nil
        activeRestoreDeferralID = nil
    }

    func cancelActiveRestoreRequest() {
        releaseInitialRestoreLane(reservedRestoreLane)
        if let activeRestoreRequestRootID {
            store.cancelRequestFamily(activeRestoreRequestRootID)
        }
        clearActiveRestoreRequest()
    }

    func stopObservation() {
        guard let observationID else { return }
        store.removeSynchronousEventObserver(observationID)
        self.observationID = nil
    }
}
