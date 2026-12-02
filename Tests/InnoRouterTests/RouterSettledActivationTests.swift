import Foundation
import Synchronization
import Testing

import InnoRouter
@testable import InnoRouterSwiftUI

private enum SettledRoute: String, Route, Codable {
    case saved
    case current
}

private enum SettledStorageError: Error, Equatable {
    case loadFailed
    case loadTimedOut
}

/// Storage whose load blocks until the test releases it, so an activation
/// stays in progress for exactly as long as a test needs.
private final class SettledBlockingStorage: RouterSnapshotStorage {
    enum Load {
        case snapshot(Data)
        case missing
        case failure
    }

    let loads: AsyncStream<Void>
    private let loadContinuation: AsyncStream<Void>.Continuation
    private let loadBarrier = DispatchSemaphore(value: 0)
    private let result: Load
    private let loadCounter = Mutex(0)

    init(_ result: Load) {
        self.result = result
        (loads, loadContinuation) = AsyncStream.makeStream(of: Void.self)
    }

    deinit {
        loadBarrier.signal()
        loadContinuation.finish()
    }

    var loadCount: Int { loadCounter.withLock { $0 } }

    func releaseLoad() {
        loadBarrier.signal()
    }

    func load() throws -> Data? {
        loadCounter.withLock { $0 += 1 }
        loadContinuation.yield()
        guard loadBarrier.wait(timeout: .now() + 5) == .success else {
            throw SettledStorageError.loadTimedOut
        }
        switch result {
        case .snapshot(let data): return data
        case .missing: return nil
        case .failure: throw SettledStorageError.loadFailed
        }
    }

    func save(_ data: Data) throws {}

    func remove() throws {}
}

/// `settledActivation()` lets a caller wait for the activation in progress
/// that `activate()` answers with `.alreadyActive`, without changing what
/// `activate()` returns.
@Suite("Settled restoration activation", .timeLimit(.minutes(1)))
@MainActor
struct RouterSettledActivationTests {
    @Test("A caller that got alreadyActive receives the result of the activation in progress")
    func waitsForActivationInProgress() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.snapshot(try codec.encode(.rootStack(path: [.saved]))))
        let store = RouterStore<SettledRoute>()
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        let first = Task { @MainActor in try await driver.activate() }
        defer {
            first.cancel()
            storage.releaseLoad()
            driver.stop()
        }

        _ = try await firstElement(from: storage.loads, what: "initial load")
        // activate() keeps its contract and does not wait for the load.
        #expect(try await driver.activate() == .alreadyActive)
        let waiter = Task { @MainActor in try await driver.settledActivation() }
        try await waitUntil("the second waiter is registered") { driver.activationWaiterCount == 2 }
        #expect(driver.status == .loading)

        storage.releaseLoad()
        let result = try await first.value
        guard case .restored(let outcome) = result, case .applied = outcome.transition else {
            Issue.record("The activation in progress did not restore the snapshot")
            return
        }
        #expect(try await waiter.value == result)
        #expect(driver.lastActivation == result)
        #expect(store.state.root == .stack(path: [.saved]))
        #expect(storage.loadCount == 1)
        #expect(driver.activationWaiterCount == 0)
    }

    @Test("With no activation in progress the call returns lastActivation and starts nothing")
    func returnsLastActivationWhenIdle() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.missing)
        let store = RouterStore<SettledRoute>()
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        defer {
            storage.releaseLoad()
            driver.stop()
        }

        #expect(try await driver.settledActivation() == nil)
        #expect(driver.status == .inactive)
        #expect(store.eventObservationCount == 0)
        #expect(storage.loadCount == 0)

        storage.releaseLoad()
        #expect(try await driver.activate() == .noSnapshot)
        #expect(try await driver.settledActivation() == .noSnapshot)

        driver.stop()
        #expect(try await driver.settledActivation() == .noSnapshot)
        #expect(try await driver.activate() == .observationResumed)
        #expect(try await driver.settledActivation() == .observationResumed)
        #expect(storage.loadCount == 1)
    }

    @Test("The call throws the error the activation it waits for fails with")
    func throwsActivationFailure() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.failure)
        let driver = RouterRestorationDriver(store: RouterStore<SettledRoute>(), codec: codec, storage: storage)
        let first = Task { @MainActor in try await driver.activate() }
        defer {
            first.cancel()
            storage.releaseLoad()
            driver.stop()
        }

        _ = try await firstElement(from: storage.loads, what: "initial load")
        let waiter = Task { @MainActor in try await driver.settledActivation() }
        try await waitUntil("the second waiter is registered") { driver.activationWaiterCount == 2 }

        storage.releaseLoad()
        await #expect(throws: SettledStorageError.loadFailed) { _ = try await first.value }
        await #expect(throws: SettledStorageError.loadFailed) { _ = try await waiter.value }
        #expect(driver.lastActivation == nil)
        guard case .failed = driver.status else {
            Issue.record("A failed activation must stay visible through status")
            return
        }
    }

    @Test("Stopping the driver ends the wait with CancellationError")
    func stopEndsTheWait() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.snapshot(try codec.encode(.rootStack(path: [.saved]))))
        let store = RouterStore<SettledRoute>()
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        let first = Task { @MainActor in try await driver.activate() }
        defer {
            first.cancel()
            storage.releaseLoad()
            driver.stop()
        }

        _ = try await firstElement(from: storage.loads, what: "initial load")
        let waiter = Task { @MainActor in try await driver.settledActivation() }
        try await waitUntil("the second waiter is registered") { driver.activationWaiterCount == 2 }

        driver.stop()
        await #expect(throws: CancellationError.self) { _ = try await waiter.value }
        await #expect(throws: CancellationError.self) { _ = try await first.value }
        #expect(driver.activationWaiterCount == 0)
        #expect(driver.status == .inactive)
        #expect(store.eventObservationCount == 0)
    }

    @Test("Cancelling the waiting task ends only its own wait")
    func cancellingTheWaiterKeepsTheActivation() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.snapshot(try codec.encode(.rootStack(path: [.saved]))))
        let store = RouterStore<SettledRoute>()
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        let first = Task { @MainActor in try await driver.activate() }
        defer {
            first.cancel()
            storage.releaseLoad()
            driver.stop()
        }

        _ = try await firstElement(from: storage.loads, what: "initial load")
        let waiter = Task { @MainActor in try await driver.settledActivation() }
        try await waitUntil("the second waiter is registered") { driver.activationWaiterCount == 2 }

        waiter.cancel()
        await #expect(throws: CancellationError.self) { _ = try await waiter.value }
        try await waitUntil("only the activation's own caller waits") { driver.activationWaiterCount == 1 }
        #expect(driver.status == .loading)
        #expect(store.eventObservationCount == 1)

        storage.releaseLoad()
        guard case .restored(let outcome) = try await first.value, case .applied = outcome.transition else {
            Issue.record("Cancelling a waiter must not end the activation")
            return
        }
        #expect(store.state.root == .stack(path: [.saved]))
    }

    @Test("The wait holds no claim: detaching the last attachment ends the activation and the wait")
    func waitHoldsNoClaim() async throws {
        let codec = try RouterSnapshotCodec<SettledRoute>(currentVersion: 1)
        let storage = SettledBlockingStorage(.snapshot(try codec.encode(.rootStack(path: [.saved]))))
        let store = RouterStore<SettledRoute>()
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        let attachmentID = UUID()
        let attached = Task { @MainActor in try await driver.attach(attachmentID) }
        defer {
            attached.cancel()
            storage.releaseLoad()
            driver.stop()
        }

        _ = try await firstElement(from: storage.loads, what: "initial load")
        let waiter = Task { @MainActor in try await driver.settledActivation() }
        try await waitUntil("the second waiter is registered") { driver.activationWaiterCount == 2 }

        driver.detach(attachmentID)
        await #expect(throws: CancellationError.self) { _ = try await waiter.value }
        await #expect(throws: CancellationError.self) { _ = try await attached.value }
        #expect(driver.attachmentCount == 0)
        #expect(driver.status == .inactive)
        #expect(store.eventObservationCount == 0)
    }
}
