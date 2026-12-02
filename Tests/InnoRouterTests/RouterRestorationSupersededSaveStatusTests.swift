import Foundation
import Synchronization
import Testing

import InnoRouterCore
import InnoRouterSwiftUI

private enum SupersededSaveRoute: String, Route, Codable {
    case a, b, c
}

/// Storage that holds a real thread in the first call of one command until
/// the test releases it, so the commands accepted after it queue.
private final class HeldSnapshotStorage: RouterSnapshotStorage {
    enum Command: Sendable {
        case save, removal
    }

    let held: AsyncStream<Void>
    private let heldEntered: AsyncStream<Void>.Continuation
    private let heldCommand: Command
    private let release = DispatchSemaphore(value: 0)
    private let heldCalls = Mutex(0)
    private let stored = Mutex<Data?>(nil)

    init(holdingFirst command: Command) {
        heldCommand = command
        (held, heldEntered) = AsyncStream.makeStream()
    }

    deinit { heldEntered.finish() }

    var data: Data? { stored.withLock { $0 } }
    func releaseHeld() { release.signal() }

    func load() throws -> Data? { nil }

    func save(_ data: Data) throws {
        try holdIfFirst(.save)
        stored.withLock { $0 = data }
    }

    func remove() throws {
        try holdIfFirst(.removal)
        stored.withLock { $0 = nil }
    }

    private func holdIfFirst(_ command: Command) throws {
        guard command == heldCommand else { return }
        let isFirst = heldCalls.withLock { calls in
            calls += 1
            return calls == 1
        }
        guard isFirst else { return }
        heldEntered.yield()
        guard release.wait(timeout: .now() + 10) == .success else {
            throw RouterTestWaitFailure.conditionNotMet("release the held \(command)", timeout: .seconds(10))
        }
    }
}

/// A driver whose automatic saves wait in a manual debounce, and the number of
/// saves that have returned, whether or not they wrote.
@MainActor
private struct SupersededSaveFixture {
    typealias R = SupersededSaveRoute

    let storage: HeldSnapshotStorage
    let sleeper: ManualRuntimeSleeper
    let finishedSaves: TestCell<Int>
    let codec: RouterSnapshotCodec<R>
    let store: RouterStore<R>
    let driver: RouterRestorationDriver<R>

    init(holdingFirst command: HeldSnapshotStorage.Command) throws {
        let sleeper = ManualRuntimeSleeper()
        let finishedSaves = TestCell(0)
        var configuration = RouterStoreConfiguration<R>()
        configuration.runtimeDependencies.sleep = { try await sleeper.sleep(for: $0) }
        configuration.runtimeDependencies.didFinishRestorationSave = { finishedSaves.value += 1 }
        self.sleeper = sleeper
        self.finishedSaves = finishedSaves
        storage = HeldSnapshotStorage(holdingFirst: command)
        codec = try RouterSnapshotCodec<R>(currentVersion: 1)
        store = try RouterStore<R>(configuration: configuration)
        driver = RouterRestorationDriver(
            store: store, codec: codec, storage: storage, saveDebounce: .seconds(30)
        )
    }

    /// Commits a push and waits until the save it schedules is in its debounce.
    func commit(_ route: R) async throws {
        _ = await store.perform(.push(route))
        _ = try await firstElement(from: sleeper.registrations, what: "debounce after pushing \(route)")
    }

    func stored() throws -> RouterState<R>? {
        try storage.data.map { try codec.decode($0) }
    }
}

/// A newer commit revokes an automatic save that is still waiting for its turn
/// at storage. No newer operation owns status at that point, so the revoked
/// save must not leave `.saving` behind with nothing writing.
///
/// gN is the automatic save scheduled by the Nth commit.
@Suite("Superseded queued save status", .timeLimit(.minutes(1)))
@MainActor
struct RouterRestorationSupersededSaveStatusTests {
    @Test("A save superseded while it waits behind another save does not stay .saving")
    func supersededBehindSave() async throws {
        let fixture = try SupersededSaveFixture(holdingFirst: .save)
        let (storage, sleeper, driver) = (fixture.storage, fixture.sleeper, fixture.driver)
        defer { storage.releaseHeld(); driver.stop() }
        #expect(try await driver.activate() == .noSnapshot)

        // g1 reaches storage and holds it.
        try await fixture.commit(.a)
        await sleeper.resumeAll()
        _ = try await firstElement(from: storage.held, what: "g1 holds storage")

        // Restarting observation gives status to a newer operation, so g2's
        // own `.saving` shows that g2 passed its last check and queued.
        driver.stop()
        #expect(try await driver.activate() == .observationResumed)
        try #require(driver.status == .active)
        try await fixture.commit(.b)
        await sleeper.resumeAll()
        try await waitUntil("g2 queues behind g1") { driver.status == .saving }

        // g3 supersedes g2 and stays in its debounce.
        try await fixture.commit(.c)
        storage.releaseHeld()
        try await waitUntil("g1 and g2 return") { fixture.finishedSaves.value == 2 }
        #expect(driver.status == .active, "nothing is writing")
        #expect(try fixture.stored() == .rootStack(path: [.a]))

        await sleeper.resumeAll()
        try await waitUntil("g3 returns") { fixture.finishedSaves.value == 3 }
        #expect(driver.status == .active)
        #expect(try fixture.stored() == .rootStack(path: [.a, .b, .c]))
    }

    @Test("A save superseded while it waits behind an earlier removal does not stay .saving")
    func supersededBehindRemoval() async throws {
        let fixture = try SupersededSaveFixture(holdingFirst: .removal)
        let (storage, sleeper, driver) = (fixture.storage, fixture.sleeper, fixture.driver)
        #expect(try await driver.activate() == .noSnapshot)
        let removal = Task { try await driver.removeSnapshot() }
        defer { storage.releaseHeld(); removal.cancel(); driver.stop() }
        _ = try await firstElement(from: storage.held, what: "removal holds storage")
        // A removal publishes nothing until it finishes.
        try #require(driver.status == .active)

        // g1 publishes `.saving` only after its last check before it queues.
        try await fixture.commit(.a)
        await sleeper.resumeAll()
        try await waitUntil("g1 queues behind the removal") { driver.status == .saving }

        // g2 supersedes g1 and stays in its debounce. The removal started
        // before g1, so it no longer owns status when it finishes.
        try await fixture.commit(.b)
        storage.releaseHeld()
        try await removal.value
        try await waitUntil("g1 returns") { fixture.finishedSaves.value == 1 }
        #expect(driver.status == .active, "nothing is writing")
        #expect(try fixture.stored() == nil)

        await sleeper.resumeAll()
        try await waitUntil("g2 returns") { fixture.finishedSaves.value == 2 }
        #expect(driver.status == .active)
        #expect(try fixture.stored() == .rootStack(path: [.a, .b]))
    }
}
