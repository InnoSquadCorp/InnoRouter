import Foundation
import Synchronization
import Testing

import InnoRouter
@testable import InnoRouterSwiftUI

private enum RemovalStorageError: Error {
    case loadTimedOut, decodeTimedOut, removeFailed
}

/// Holds the first route decode open on its thread while installed, so a
/// removal can be accepted after the load returned but before decoding ends.
private final class RemovalDecodeGate: Sendable {
    static let active = Mutex<RemovalDecodeGate?>(nil)
    let entered: AsyncStream<Void>
    private let enteredContinuation: AsyncStream<Void>.Continuation
    private let signal = DispatchSemaphore(value: 0)

    init() {
        (entered, enteredContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    deinit {
        signal.signal()
        enteredContinuation.finish()
    }

    func release() { signal.signal() }

    func block() throws {
        enteredContinuation.yield()
        guard signal.wait(timeout: .now() + 5) == .success else {
            throw RemovalStorageError.decodeTimedOut
        }
    }
}

/// `poisoned` encodes normally but fails to decode, after the decode gate.
private enum RemovalRoute: String, Route, Codable {
    case saved, current, poisoned

    init(from decoder: any Decoder) throws {
        let container = try decoder.singleValueContainer()
        let rawValue = try container.decode(String.self)
        guard let route = Self(rawValue: rawValue) else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unknown route")
        }
        let gate = RemovalDecodeGate.active.withLock { value in
            let gate = value
            value = nil
            return gate
        }
        try gate?.block()
        guard route != .poisoned else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Poisoned route")
        }
        self = route
    }
}

/// Storage whose `load()` reads the stored bytes, then holds the storage actor
/// on a real thread until the test releases it. A removal accepted meanwhile
/// therefore reaches storage only after the load has already read the bytes it
/// deletes, as in sanitizer run 46327185573.
private final class RemovalDuringLoadStorage: RouterSnapshotStorage {
    let loads: AsyncStream<Void>
    private let loadContinuation: AsyncStream<Void>.Continuation
    private let loadBarrier = DispatchSemaphore(value: 0)
    private let removeFails: Bool
    private let log: Mutex<(file: Data?, operations: [String])>

    init(data: Data?, removeFails: Bool = false) {
        self.removeFails = removeFails
        log = Mutex((file: data, operations: []))
        (loads, loadContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    deinit {
        loadBarrier.signal()
        loadContinuation.finish()
    }

    var file: Data? { log.withLock { $0.file } }
    var operations: [String] { log.withLock { $0.operations } }
    func releaseLoad() { loadBarrier.signal() }

    func load() throws -> Data? {
        let data = log.withLock { $0.file }
        loadContinuation.yield()
        guard loadBarrier.wait(timeout: .now() + 5) == .success else {
            throw RemovalStorageError.loadTimedOut
        }
        return data
    }

    func save(_ data: Data) throws {
        log.withLock {
            $0.file = data
            $0.operations.append("save")
        }
    }

    func remove() throws {
        if removeFails { throw RemovalStorageError.removeFailed }
        log.withLock {
            $0.file = nil
            $0.operations.append("remove")
        }
    }
}

/// Every durable reservation the driver accepted, in acceptance order.
private final class RemovalReservationLog: Sendable {
    let accepted: AsyncStream<RouterDurabilityReservation>
    private let continuation: AsyncStream<RouterDurabilityReservation>.Continuation
    private let entries = Mutex<[RouterDurabilityReservation]>([])

    init() {
        (accepted, continuation) = AsyncStream.makeStream(of: RouterDurabilityReservation.self)
    }

    deinit { continuation.finish() }

    var all: [RouterDurabilityReservation] { entries.withLock { $0 } }

    func record(_ reservation: RouterDurabilityReservation) {
        entries.withLock { $0.append(reservation) }
        continuation.yield(reservation)
    }
}

private final class RemovalCounter: Sendable {
    private let count = Mutex(0)
    var value: Int { count.withLock { $0 } }
    func increment() { count.withLock { $0 += 1 } }
}

/// Holds a policy or validator open until the test releases it.
private final class RemovalGate: Sendable {
    let entered: AsyncStream<Void>
    private let enteredContinuation: AsyncStream<Void>.Continuation
    private let state = Mutex<(released: Bool, waiters: [CheckedContinuation<Void, Never>])>(
        (released: false, waiters: [])
    )

    init() {
        (entered, enteredContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    deinit {
        release()
        enteredContinuation.finish()
    }

    func wait() async {
        enteredContinuation.yield()
        await withCheckedContinuation { continuation in
            let resumesNow = state.withLock { state in
                if state.released { return true }
                state.waiters.append(continuation)
                return false
            }
            if resumesNow { continuation.resume() }
        }
    }

    func release() {
        let waiters = state.withLock { state in
            state.released = true
            let waiters = state.waiters
            state.waiters.removeAll()
            return waiters
        }
        waiters.forEach { $0.resume() }
    }
}

/// A removal accepted before the initial restore commits discards the snapshot
/// that restore loaded: router state is unchanged, and no automatic save writes
/// the removed snapshot back. An activation still in progress finishes as
/// `.noSnapshot`; a restore that a policy already deferred keeps its activation
/// result and is rejected as cancelled when it resumes.
@Suite("Restoration removal during the initial load", .serialized, .timeLimit(.minutes(1)))
@MainActor
struct RouterRestorationRemovalDuringLoadTests {
    private typealias R = RemovalRoute
    private typealias Activation = Task<RouterRestorationDriverActivation<R>, any Error>

    private struct Fixture {
        let codec: RouterSnapshotCodec<R>
        let store: RouterStore<R>
        let storage: RemovalDuringLoadStorage
        let driver: RouterRestorationDriver<R>
        let enqueuedSaves: RemovalCounter
        let reservations: RemovalReservationLog

        /// Waits until no automatic save is scheduled or running, so the
        /// storage log holds every write the driver will make.
        func settle() async throws {
            try await waitUntil("no automatic save is pending") { driver.scheduledSaveTask == nil }
        }

        /// Reads the persisted state, or `nil` when storage holds no snapshot.
        func storedState() throws -> RouterState<R>? {
            try storage.file.map { try codec.decode($0) }
        }
    }

    private func makeFixture(
        initial: RouterState<R> = .rootStack,
        stored: RouterState<R> = .rootStack(path: [.saved]),
        bytes: Data? = nil,
        removeFails: Bool = false,
        precedence: RouterRestorationPrecedence = .navigation,
        policies: [RouterPolicy<R>] = [],
        tabTopology: RouterTabRestorationTopology? = nil,
        validator: RouterPartialRestorationValidator<R>? = nil,
        saveDebounce: Duration = .zero
    ) throws -> Fixture {
        let codec = try RouterSnapshotCodec<R>(currentVersion: 1)
        let storage = RemovalDuringLoadStorage(
            data: try bytes ?? codec.encode(stored),
            removeFails: removeFails
        )
        let enqueuedSaves = RemovalCounter()
        var configuration = RouterStoreConfiguration<R>(policies: policies)
        configuration.runtimeDependencies.willEnqueueRestorationSave = { enqueuedSaves.increment() }
        let store = try RouterStore(initialState: initial, configuration: configuration)
        let driver: RouterRestorationDriver<R>
        if let validator {
            driver = RouterRestorationDriver(
                store: store, codec: codec, storage: storage, validator: validator,
                tabTopology: tabTopology, saveDebounce: saveDebounce,
                initialRestorePrecedence: precedence
            )
        } else if let tabTopology {
            driver = RouterRestorationDriver(
                store: store, codec: codec, storage: storage, tabTopology: tabTopology,
                saveDebounce: saveDebounce, initialRestorePrecedence: precedence
            )
        } else {
            driver = RouterRestorationDriver(
                store: store, codec: codec, storage: storage,
                saveDebounce: saveDebounce, initialRestorePrecedence: precedence
            )
        }
        return Fixture(
            codec: codec, store: store, storage: storage, driver: driver,
            enqueuedSaves: enqueuedSaves, reservations: RemovalReservationLog()
        )
    }

    /// Runs `body` with every durable reservation recorded, including the
    /// automatic saves scheduled from tasks the body starts.
    private func recordingReservations<Value>(
        _ fixture: Fixture,
        _ body: @MainActor () async throws -> Value
    ) async throws -> Value {
        let log = fixture.reservations
        return try await RouterDurabilityTestSupport.withReservationObserver({ log.record($0) }, operation: body)
    }

    /// Waits for the driver to accept a removal, skipping earlier saves.
    private func acceptedRemoval(_ fixture: Fixture) async throws -> RouterDurabilityReservation {
        while true {
            let reservation = try await firstElement(
                from: fixture.reservations.accepted, what: "the removal was accepted"
            )
            if reservation.command == .remove { return reservation }
        }
    }

    // MARK: - The load already read the snapshot

    @Test("A removal accepted while the load runs discards the snapshot the load read")
    func removalDuringLoadDiscardsSnapshot() async throws {
        let fixture = try makeFixture()
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            let waiter = Task { try await fixture.driver.settledActivation() }
            let removal = Task { try await fixture.driver.removeSnapshot() }
            #expect(try await acceptedRemoval(fixture) == .init(ticket: 0, command: .remove))
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            #expect(try await waiter.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.store.state == .rootStack)
        #expect(fixture.store.revision == 0)
        #expect(fixture.driver.lastActivation == .noSnapshot)
        #expect(fixture.driver.status == .active)
        // Without the discard the restore commits after the removal, and that
        // commit's automatic save, accepted after it, writes `[.saved]` back.
        #expect(fixture.reservations.all == [.init(ticket: 0, command: .remove)])
        #expect(fixture.enqueuedSaves.value == 0)
        #expect(fixture.storage.operations == ["remove"])
        #expect(fixture.storage.file == nil)
    }

    @Test("A removal still waiting for storage when the load runs discards what it read")
    func pendingRemovalDiscardsSnapshot() async throws {
        let fixture = try makeFixture()
        defer { fixture.driver.stop() }
        // An earlier durable command keeps its turn, so the removal is accepted
        // but cannot reach storage, and the load overtakes it there.
        let earlier = fixture.driver.durability.reserve(.save)
        try await recordingReservations(fixture) {
            let removal = Task { try await fixture.driver.removeSnapshot() }
            #expect(try await acceptedRemoval(fixture) == .init(ticket: 1, command: .remove))
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load overtook the removal")
            fixture.driver.durability.finish(earlier)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.store.revision == 0)
        #expect(fixture.reservations.all == [.init(ticket: 1, command: .remove)])
        #expect(fixture.enqueuedSaves.value == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("Snapshot precedence runs the held request on the state before the snapshot")
    func snapshotPrecedenceRunsHeldRequestOnCurrentState() async throws {
        let fixture = try makeFixture(precedence: .snapshot)
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            let push = Task { await fixture.store.perform(.push(.current)) }
            try await waitUntil("the push waits behind the held lane") {
                fixture.store.queuedRequests.count == 1
            }
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            guard case .applied = await push.value else {
                Issue.record("The held push did not apply after the hold ended")
                return
            }
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.store.state == .rootStack(path: [.current]))
        #expect(fixture.store.revision == 1)
        // The push committed after the removal, so its own save is kept.
        #expect(try fixture.storedState() == .rootStack(path: [.current]))
        #expect(fixture.storage.operations == ["remove", "save"])
    }

    @Test("A navigation committed during the load does not turn the discard into a stale rejection")
    func navigationDuringLoadStillEndsWithoutSnapshot() async throws {
        let fixture = try makeFixture()
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            guard case .applied = await fixture.store.perform(.push(.current)) else {
                Issue.record("The push during the load did not commit")
                return
            }
            try await waitUntil("the push's save is queued behind the load") {
                fixture.enqueuedSaves.value == 1
            }
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.store.state == .rootStack(path: [.current]))
        #expect(fixture.store.revision == 1)
        // The removal revoked the push's save, which was accepted before it.
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("A topology-reconciled snapshot is discarded the same way")
    func tabSnapshotIsDiscarded() async throws {
        let initial = try RouterState<R>(root: .container(.init(
            style: .tabs, selection: "home", branches: [.init(id: "home"), .init(id: "settings")]
        )))
        let stored = try RouterState<R>(root: .container(.init(
            style: .tabs, selection: "home", branches: [.init(id: "home", node: .stack(path: [.saved]))]
        )))
        let fixture = try makeFixture(
            initial: initial,
            stored: stored,
            tabTopology: try RouterTabRestorationTopology(scopeIDs: ["home", "settings"])
        )
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.store.state == initial)
        #expect(fixture.store.revision == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    // MARK: - The restore request was already under way

    @Test("A removal accepted while a policy holds the restore rejects it as cancelled")
    func removalDuringPolicyCancelsRestore() async throws {
        let gate = RemovalGate()
        let fixture = try makeFixture(policies: [
            RouterPolicy(name: "restore-gate") { transition in
                guard transition.context.source == .restoration else { return .allow }
                await gate.wait()
                return .allow
            },
        ])
        defer { fixture.driver.stop() }
        let rejections = Mutex<[RouterRejectionReason]>([])
        let observer = fixture.store.addSynchronousEventObserver { event in
            if case .rejected(_, _, _, let reason, let context) = event, context.source == .restoration {
                rejections.withLock { $0.append(reason) }
            }
        }
        defer { fixture.store.removeSynchronousEventObserver(observer) }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            fixture.storage.releaseLoad()
            _ = try await firstElement(from: gate.entered, what: "the policy holds the restore")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            gate.release()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(rejections.withLock { $0 } == [.cancelled])
        #expect(fixture.store.state == .rootStack)
        #expect(fixture.store.revision == 0)
        #expect(fixture.enqueuedSaves.value == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("A restore that a policy defers after the removal is cancelled with the activation")
    func deferralAfterRemovalIsCancelled() async throws {
        let gate = RemovalGate()
        let deferral = RouterDeferralID()
        let fixture = try makeFixture(policies: [
            RouterPolicy(name: "restore-approval") { transition in
                guard transition.context.source == .restoration else { return .allow }
                await gate.wait()
                return .deferRequest(deferral)
            },
        ])
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            fixture.storage.releaseLoad()
            _ = try await firstElement(from: gate.entered, what: "the policy holds the restore")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            gate.release()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }

        // The deferral the removal made moot is gone, not waiting for approval.
        guard case .rejected(_, _, _, .deferralNotFound(deferral)) = await fixture.store.resolveDeferred(
            deferral, with: .allow
        ) else {
            Issue.record("The discarded restore was still deferred")
            return
        }
        try await fixture.settle()
        #expect(fixture.store.revision == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("A deferred restore resumed after a removal is rejected as cancelled")
    func deferredRestoreResumedAfterRemovalIsCancelled() async throws {
        let deferral = RouterDeferralID()
        let fixture = try makeFixture(policies: [
            RouterPolicy(name: "restore-approval") { transition in
                transition.context.source == .restoration ? .deferRequest(deferral) : .allow
            },
        ])
        defer { fixture.driver.stop() }
        let rejections = Mutex<[RouterRejectionReason]>([])
        let observer = fixture.store.addSynchronousEventObserver { event in
            if case .rejected(_, _, _, let reason, let context) = event, context.source == .restoration {
                rejections.withLock { $0.append(reason) }
            }
        }
        defer { fixture.store.removeSynchronousEventObserver(observer) }
        fixture.storage.releaseLoad()
        guard case .restored(let outcome) = try await fixture.driver.activate(),
              case .deferred = outcome.transition else {
            Issue.record("Expected the restore to be deferred")
            return
        }

        try await fixture.driver.removeSnapshot()
        guard case .rejected(_, _, _, .cancelled) = await fixture.store.resolveDeferred(
            deferral, with: .allow
        ) else {
            Issue.record("The deferred restore applied the removed snapshot")
            return
        }
        try await fixture.settle()

        // The activation returned before the removal, so its result stays the
        // deferral. Only the resumed request's own outcome reports the cancel.
        #expect(fixture.driver.lastActivation == .restored(outcome))
        #expect(rejections.withLock { $0 } == [.cancelled])
        #expect(fixture.store.state == .rootStack)
        #expect(fixture.store.revision == 0)
        #expect(fixture.enqueuedSaves.value == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    // MARK: - Partial restoration

    @Test("A removal during the load skips partial validation")
    func removalDuringLoadSkipsValidation() async throws {
        let validations = RemovalCounter()
        let fixture = try makeFixture(validator: .init { _, _ in
            validations.increment()
            return .keep
        })
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(validations.value == 0)
        #expect(fixture.driver.lastPartialRestoration == nil)
        #expect(fixture.store.revision == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("A removal during partial validation discards the validated candidate")
    func removalDuringValidationDiscardsCandidate() async throws {
        let gate = RemovalGate()
        let fixture = try makeFixture(validator: .init { _, _ in
            await gate.wait()
            return .keep
        })
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            fixture.storage.releaseLoad()
            _ = try await firstElement(from: gate.entered, what: "the validator holds the candidate")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            gate.release()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(fixture.driver.lastPartialRestoration == nil)
        #expect(fixture.store.state == .rootStack)
        #expect(fixture.store.revision == 0)
        #expect(fixture.enqueuedSaves.value == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    // MARK: - Failures and status

    @Test("A failed removal still owns status and the snapshot stays discarded")
    func failedRemovalOwnsStatus() async throws {
        let fixture = try makeFixture(removeFails: true)
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the snapshot")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            await #expect(throws: RemovalStorageError.removeFailed) { try await removal.value }
        }
        try await fixture.settle()

        // The activation's own `.active` does not replace the newer removal's
        // failure, and the decision to discard was made when it was accepted.
        #expect(fixture.driver.status == .failed(String(describing: RemovalStorageError.removeFailed)))
        #expect(fixture.store.revision == 0)
        #expect(fixture.storage.operations.isEmpty)
        #expect(try fixture.storedState() == .rootStack(path: [.saved]))
    }

    @Test("A snapshot that would fail to decode is discarded instead of failing activation")
    func discardedCorruptSnapshotDoesNotFailActivation() async throws {
        let fixture = try makeFixture(bytes: Data("not a snapshot".utf8))
        defer { fixture.driver.stop() }
        try await recordingReservations(fixture) {
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: fixture.storage.loads, what: "the load read the corrupt bytes")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            fixture.storage.releaseLoad()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        #expect(fixture.driver.status == .active)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test("A decode failure after the removal was accepted does not fail activation")
    func discardedSnapshotDecodeFailureDoesNotFailActivation() async throws {
        let fixture = try makeFixture(stored: .rootStack(path: [.poisoned]))
        defer { fixture.driver.stop() }
        let gate = RemovalDecodeGate()
        RemovalDecodeGate.active.withLock { $0 = gate }
        defer {
            gate.release()
            RemovalDecodeGate.active.withLock { $0 = nil }
        }
        try await recordingReservations(fixture) {
            fixture.storage.releaseLoad()
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: gate.entered, what: "the snapshot is decoding")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            gate.release()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        #expect(fixture.driver.status == .active)
        #expect(fixture.driver.lastActivation == .noSnapshot)
        #expect(fixture.storage.operations == ["remove"])
    }

    @Test(
        "A removal accepted while the snapshot decodes discards it before any restore request",
        arguments: [false, true]
    )
    func removalDuringDecodeDiscardsBeforeRequest(partial: Bool) async throws {
        let validations = RemovalCounter()
        let fixture = try makeFixture(validator: partial ? .init { _, _ in
            validations.increment()
            return .keep
        } : nil)
        defer { fixture.driver.stop() }
        let restorationEvents = RemovalCounter()
        let observer = fixture.store.addSynchronousEventObserver { event in
            switch event {
            case .started(let transition) where transition.context.source == .restoration:
                restorationEvents.increment()
            case .rejected(_, _, _, _, let context) where context.source == .restoration:
                restorationEvents.increment()
            default:
                break
            }
        }
        defer { fixture.store.removeSynchronousEventObserver(observer) }
        let gate = RemovalDecodeGate()
        RemovalDecodeGate.active.withLock { $0 = gate }
        defer {
            gate.release()
            RemovalDecodeGate.active.withLock { $0 = nil }
        }
        try await recordingReservations(fixture) {
            fixture.storage.releaseLoad()
            let activation = Activation { try await fixture.driver.activate() }
            _ = try await firstElement(from: gate.entered, what: "the snapshot is decoding")
            let removal = Task { try await fixture.driver.removeSnapshot() }
            _ = try await acceptedRemoval(fixture)
            gate.release()

            #expect(try await activation.value == .noSnapshot)
            try await removal.value
        }
        try await fixture.settle()

        #expect(restorationEvents.value == 0)
        #expect(validations.value == 0)
        #expect(fixture.driver.lastPartialRestoration == nil)
        #expect(fixture.store.revision == 0)
        #expect(fixture.storage.operations == ["remove"])
    }

    // MARK: - Boundaries that keep the snapshot

    @Test("A removal that finished before the load keeps a snapshot saved after it")
    func finishedRemovalKeepsLaterSnapshot() async throws {
        let fixture = try makeFixture(initial: .rootStack(path: [.current]))
        defer { fixture.driver.stop() }
        try await fixture.driver.removeSnapshot()
        try await fixture.driver.save()
        fixture.storage.releaseLoad()

        guard case .restored(let outcome) = try await fixture.driver.activate(),
              case .unchanged = outcome.transition else {
            Issue.record("A snapshot saved after a finished removal was discarded")
            return
        }
        #expect(fixture.storage.operations == ["remove", "save"])
    }

    @Test("A removal after the restore committed keeps the restored navigation")
    func removalAfterCommitKeepsRestoredNavigation() async throws {
        let fixture = try makeFixture(saveDebounce: .seconds(3_600))
        defer { fixture.driver.stop() }
        fixture.storage.releaseLoad()
        guard case .restored(let outcome) = try await fixture.driver.activate(),
              case .applied = outcome.transition else {
            Issue.record("Expected the restore to apply")
            return
        }

        try await fixture.driver.removeSnapshot()

        #expect(fixture.store.state == .rootStack(path: [.saved]))
        #expect(fixture.store.revision == 1)
        #expect(fixture.driver.scheduledSaveTask == nil)
        #expect(fixture.storage.operations == ["remove"])
    }
}
