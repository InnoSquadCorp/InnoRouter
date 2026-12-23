import Foundation
import SwiftUI
import Synchronization
import Testing

import InnoRouterCore
@testable import InnoRouterSwiftUI

#if os(macOS)
import AppKit
#elseif canImport(UIKit) && !os(watchOS)
import UIKit
#endif

#if os(macOS) || (canImport(UIKit) && !os(watchOS))
private enum LifetimeRoute: String, DestinationRoute, Codable {
    case saved, current

    @MainActor
    static func destination(for route: Self) -> some View {
        Text(verbatim: route.rawValue)
    }
}

private final class LifetimeStorage: RouterSnapshotStorage {
    private let bytes: Mutex<Data?>
    private let loads = Mutex(0)

    init(_ data: Data) { bytes = Mutex(data) }
    var loadCount: Int { loads.withLock { $0 } }
    func load() -> Data? {
        loads.withLock { $0 += 1 }
        return bytes.withLock { $0 }
    }
    func save(_ data: Data) { bytes.withLock { $0 = data } }
    func remove() { bytes.withLock { $0 = nil } }
}

private final class FailingLifetimeStorage: RouterSnapshotStorage {
    enum Failure: Error { case unreadable }

    private let saves = Mutex(0)
    let fileURL: URL
    init(fileURL: URL) { self.fileURL = fileURL }
    var saveCount: Int { saves.withLock { $0 } }

    func load() throws -> Data? { throw Failure.unreadable }
    func save(_ data: Data) throws {
        try data.write(to: fileURL, options: .atomic)
        saves.withLock { $0 += 1 }
    }
    func remove() {}
}

@MainActor
@Observable
private final class LifetimeScenePhase {
    var value: ScenePhase = .active
    var rendered: ScenePhase?
}

@MainActor
private struct RestorationLifecycleRoot: View {
    let driver: RouterRestorationDriver<LifetimeRoute>
    let phase: LifetimeScenePhase

    var body: some View {
        Text(verbatim: "Root")
            .routerStateRestoration(driver)
            .environment(\.scenePhase, phase.value)
            .onChange(of: phase.value, initial: true) { _, value in phase.rendered = value }
    }
}

/// Deliberately ignores cancellation so an old worker can finish after its
/// replacement. The test releases every continuation, including on failure.
@MainActor
private final class LifetimeWorkerGate {
    private(set) var entered = 0
    private(set) var finished = 0
    private var waiters: [Int: CheckedContinuation<Void, Never>] = [:]
    var pendingCount: Int { waiters.count }

    func wait() async {
        await withCheckedContinuation { continuation in
            entered += 1
            waiters[entered] = continuation
        }
    }
    func release(_ id: Int) { waiters.removeValue(forKey: id)?.resume() }
    func didFinish() { finished += 1 }
    func releaseAll() {
        let pending = waiters.values
        waiters.removeAll()
        pending.forEach { $0.resume() }
    }
}

@MainActor
private final class RestorationMount {
    #if os(macOS)
    private let host: NSHostingView<AnyView>
    private let window: NSWindow
    #else
    private let host: UIHostingController<AnyView>
    private let window: UIWindow
    #endif

    init(_ content: AnyView) {
        #if os(macOS)
        host = NSHostingView(rootView: content)
        window = NSWindow(
            contentRect: .init(x: 0, y: 0, width: 240, height: 240),
            styleMask: [.titled], backing: .buffered, defer: false
        )
        window.isReleasedWhenClosed = false
        window.contentView = host
        #else
        host = UIHostingController(rootView: content)
        window = UIWindow(frame: .init(x: 0, y: 0, width: 320, height: 480))
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.loadViewIfNeeded()
        host.beginAppearanceTransition(true, animated: false)
        host.endAppearanceTransition()
        #endif
        layout()
    }

    func replace(_ content: AnyView) { host.rootView = content; layout() }
    func removeRoot() { replace(AnyView(Color.clear)) }
    func layout() {
        #if os(macOS)
        host.layoutSubtreeIfNeeded()
        #else
        host.view.layoutIfNeeded()
        #endif
    }
    func close() {
        #if os(macOS)
        window.contentView = nil
        window.orderOut(nil)
        #else
        host.beginAppearanceTransition(false, animated: false)
        host.endAppearanceTransition()
        window.isHidden = true
        window.rootViewController = nil
        #endif
    }
}

/// Shows one plain window before the first mounted test of the process.
///
/// The first window a process shows also starts the platform's rendering and
/// input services. On a cold visionOS simulator that has blocked the main
/// thread for more than a minute, so whichever mounted test ran first exceeded
/// its time limit before it reached its first wait. A suite's scope runs
/// outside the time limit of each test, so the start-up cost is paid here and
/// the limits keep measuring the tests alone. The window shows no InnoRouter
/// view, so a hang in the product still fails the test that meets it.
private struct FirstWindowWarmUp: SuiteTrait, TestScoping {
    @MainActor private static let firstWindow = Task { @MainActor in
        let start = ContinuousClock.now
        let mount = RestorationMount(AnyView(Text(verbatim: "Warm-up")))
        // Render now instead of in a later turn, which would belong to a test.
        CATransaction.flush()
        mount.close()
        print("[mounted-lifetime] first window took \(start.duration(to: .now))")
    }

    func provideScope(
        for test: Test,
        testCase: Test.Case?,
        performing function: @Sendable () async throws -> Void
    ) async throws {
        await Self.firstWindow.value
        try await function()
    }
}

/// Waits for `condition`, optionally laying out `mount` on every turn.
///
/// The mounted window is never ordered on screen, so AppKit schedules no
/// display pass for it. A change that reaches SwiftUI only through
/// observation (such as the injected scene phase) is therefore rendered
/// only when something asks the host to lay out; draining the main queue
/// alone leaves the view on its previous value.
///
/// The five seconds count turns of the main queue, not wall-clock time. The
/// awaited work advances on the same main queue as this loop, so while one
/// turn is blocked neither can move. A wall-clock deadline that expires during
/// such a turn fails before the work gets its next turn, although nothing is
/// wrong with it. One turn therefore uses up at most 100 milliseconds. A
/// condition that stays false still times out, and the suite's time limit
/// still bounds the wall-clock time.
@MainActor
private func until(
    pumping mount: RestorationMount? = nil,
    _ condition: () -> Bool
) async throws {
    var remaining = Duration.seconds(5)
    while !condition() {
        try Task.checkCancellation()
        guard remaining > .zero else { throw LifetimeTimeout() }
        let turnStart = ContinuousClock.now
        mount?.layout()
        await drainUI()
        remaining -= min(turnStart.duration(to: .now), .milliseconds(100))
    }
}

@MainActor
private func drainUI() async {
    await withCheckedContinuation { continuation in
        DispatchQueue.main.async { continuation.resume() }
    }
}

private struct LifetimeTimeout: Error {}

@Suite("Mounted restoration lifetime", .serialized, FirstWindowWarmUp(), .timeLimit(.minutes(1)))
@MainActor
struct RestorationLifetimeTests {
    @Test("A mounted background transition preserves a failed restoration")
    func backgroundAfterRestoreFailure() async throws {
        let directory = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let url = directory.appending(path: "snapshot.json")
        let original = Data("unreadable snapshot".utf8)
        try original.write(to: url)
        let storage = FailingLifetimeStorage(fileURL: url)
        var completedFlushes = 0
        var configuration = RouterStoreConfiguration<LifetimeRoute>()
        configuration.runtimeDependencies.didFinishSceneLifecycleSave = { completedFlushes += 1 }
        let store = try RouterStore<LifetimeRoute>(configuration: configuration)
        let driver = RouterRestorationDriver(
            store: store,
            codec: try RouterSnapshotCodec(currentVersion: 1),
            storage: storage,
            saveDebounce: .zero
        )
        let phase = LifetimeScenePhase()
        let mount = RestorationMount(AnyView(RestorationLifecycleRoot(driver: driver, phase: phase)))
        defer { mount.close(); driver.stop() }

        try await until(pumping: mount) {
            if case .failed = driver.status { return true }
            return false
        }
        phase.value = .background
        try await until(pumping: mount) { completedFlushes == 1 }
        #expect(storage.saveCount == 0)
        #expect(try Data(contentsOf: url) == original)
        #expect(store.revision == 0)
        guard case .failed = driver.status else {
            Issue.record("Skipped lifecycle persistence must preserve the restore failure")
            return
        }

        _ = await store.perform(.push(.current))
        phase.value = .active
        try await until(pumping: mount) { phase.rendered == .active }
        phase.value = .background
        try await until(pumping: mount) { completedFlushes == 2 }
        #expect(storage.saveCount == 1)
        let codec = try RouterSnapshotCodec<LifetimeRoute>(currentVersion: 1)
        #expect(try codec.decode(Data(contentsOf: url)) == store.state)
        #expect(store.revision == 1)
    }

    @Test("A late detached worker cannot remove its mounted replacement")
    func lastDetachAndLateWorker() async throws {
        let (store, driver, storage, gate) = try fixture()
        let mount = RestorationMount(root(driver))
        defer { gate.releaseAll(); mount.close(); driver.stop() }
        try await until { gate.entered == 1 && driver.activationWaiterCount == 1 }
        #expect(storage.loadCount == 0)
        mount.removeRoot()
        try await until { driver.attachmentCount == 0 && store.eventObservationCount == 0 }
        #expect(driver.activationWaiterCount == 0)
        #expect(driver.status == .inactive)

        mount.replace(root(driver))
        try await until { gate.entered == 2 && driver.activationWaiterCount == 1 }
        gate.release(1)
        try await until { gate.finished == 1 }
        #expect(driver.attachmentCount == 1)
        #expect(driver.activationWaiterCount == 1)
        #expect(store.eventObservationCount == 1)
        #expect(storage.loadCount == 0)
        #expect(store.revision == 0)

        gate.release(2)
        try await until { gate.finished == 2 }
        #expect(store.state.root == .stack(path: [.saved]))
        #expect(store.revision == 1)
        #expect(storage.loadCount == 1)
        #expect(driver.activationWaiterCount == 0)
        mount.removeRoot()
        try await until { driver.attachmentCount == 0 && store.eventObservationCount == 0 }
        #expect(driver.status == .inactive)
        #expect(gate.pendingCount == 0)
    }

    @Test("Mounted stop and two reconnects do not replay the stopped restore")
    func stoppedRootReconnects() async throws {
        let (store, driver, storage, gate) = try fixture()
        let mount = RestorationMount(root(driver))
        defer { gate.releaseAll(); mount.close(); driver.stop() }
        try await until { gate.entered == 1 }
        _ = await store.perform(.push(.current))
        driver.stop()
        #expect(driver.activationWaiterCount == 0)
        #expect(store.eventObservationCount == 0)
        mount.removeRoot()
        await drainUI()

        for cycle in 0 ..< 2 {
            mount.replace(root(driver))
            try await until { driver.attachmentCount == 1 && store.eventObservationCount == 1 }
            #expect(driver.lastActivation == .observationResumed)
            if cycle == 0 {
                gate.release(1)
                try await until { gate.finished == 1 }
            }
            #expect(driver.status == .active)
            #expect(driver.activationWaiterCount == 0)
            #expect(store.state.root == .stack(path: [.current]))
            #expect(store.revision == 1)
            #expect(storage.loadCount == 0)
            mount.removeRoot()
            try await until { driver.attachmentCount == 0 && store.eventObservationCount == 0 }
            #expect(driver.status == .inactive)
        }
        #expect(gate.entered == 1)
        #expect(gate.pendingCount == 0)
    }

    @Test("Natural removal preserves a shared owner and latest navigation")
    func sharedRootsAndPreWorkerNavigation() async throws {
        let (store, driver, storage, gate) = try fixture()
        let first = RestorationMount(root(driver))
        let second = RestorationMount(root(driver))
        defer { gate.releaseAll(); first.close(); second.close(); driver.stop() }
        try await until { gate.entered == 1 && driver.attachmentCount == 2 }
        first.removeRoot()
        try await until { driver.attachmentCount == 1 }
        #expect(store.eventObservationCount == 1)
        _ = await store.perform(.push(.current))
        gate.release(1)
        try await until { gate.finished == 1 }
        #expect(storage.loadCount == 1)
        #expect(store.state.root == .stack(path: [.current]))
        #expect(store.revision == 1)
        #expect(driver.status == .active)
        #expect(driver.activationWaiterCount == 0)
        second.removeRoot()
        try await until { driver.attachmentCount == 0 && store.eventObservationCount == 0 }
        #expect(driver.status == .inactive)
        #expect(gate.pendingCount == 0)
    }

    private func fixture() throws -> (
        RouterStore<LifetimeRoute>, RouterRestorationDriver<LifetimeRoute>, LifetimeStorage, LifetimeWorkerGate
    ) {
        let codec = try RouterSnapshotCodec<LifetimeRoute>(currentVersion: 1)
        let storage = LifetimeStorage(try codec.encode(.rootStack(path: [.saved])))
        let gate = LifetimeWorkerGate()
        var configuration = RouterStoreConfiguration<LifetimeRoute>()
        configuration.runtimeDependencies.beforeRestorationWorker = { await gate.wait() }
        configuration.runtimeDependencies.didFinishRestorationWorker = { gate.didFinish() }
        let store = try RouterStore(configuration: configuration)
        let driver = RouterRestorationDriver(
            store: store, codec: codec, storage: storage, saveDebounce: .seconds(3_600)
        )
        return (store, driver, storage, gate)
    }

    private func root(_ driver: RouterRestorationDriver<LifetimeRoute>) -> AnyView {
        // The modifier under test needs a mounted view, not an App Scene.
        // Keep SceneStorage/URL handling in the separate native consumer probe.
        AnyView(Text(verbatim: "Root").routerStateRestoration(driver))
    }
}

private enum ImmersiveLifetimeRoute: DestinationRoute, RouterSceneRoute {
    case theater
    static let routerScenes: [RouterSceneDescriptor<Self>] = [
        .init(route: .theater, id: "theater", style: .immersiveSpace),
    ]
    @MainActor
    static func destination(for route: Self) -> some View { Text("Theater") }
}

@MainActor
private final class ImmersiveLifetimeObservation {
    var appeared = false
    var disappeared = false
    var renderedRevision: UInt64?
    var finished = 0
}

@MainActor
private struct ImmersiveLifetimeRoot: View {
    let store: RouterStore<ImmersiveLifetimeRoute>
    let observation: ImmersiveLifetimeObservation
    var body: some View {
        RouterImmersiveSpaceHost(id: "theater", store: store)
            .onAppear { observation.appeared = true }
            .onDisappear { observation.disappeared = true }
            .onChange(of: store.revision, initial: true) { _, revision in
                observation.renderedRevision = revision
            }
    }
}

@Suite("Mounted immersive lifetime", .serialized, FirstWindowWarmUp(), .timeLimit(.minutes(1)))
@MainActor
struct MountedImmersiveLifetimeTests {
    @Test("Native disappearance owns its appearance token", arguments: [false, true])
    func disappearanceOwnership(replaceBeforeDetach: Bool) async throws {
        let observation = ImmersiveLifetimeObservation()
        var dependencies = RouterRuntimeDependencies.live
        dependencies.didFinishImmersiveDisappearance = { observation.finished += 1 }
        var configuration = RouterStoreConfiguration<ImmersiveLifetimeRoute>()
        configuration.runtimeDependencies = dependencies
        configuration.hostDescriptor = .init(
            root: .stack,
            immersiveSpaces: .init(entries: [.init("theater", shape: .stack)], declaration: { _ in "theater" })
        )
        let store = try RouterStore(
            initialState: try RouterState<ImmersiveLifetimeRoute>(
                immersiveSpace: .init(id: "theater", route: .theater)
            ),
            configuration: configuration
        )
        let firstLifetime = try #require(store.immersiveSpaceLifecycleToken)
        #expect(RouterImmersiveSpaceHost(id: "theater", store: store).validationFailure == nil)
        let ticket = try #require(store.sceneRestorationRegistry.beginImmersiveSpaceRestoration(
            id: "theater", lifecycleToken: firstLifetime
        ))
        let mount = RestorationMount(AnyView(ImmersiveLifetimeRoot(store: store, observation: observation)))
        defer { mount.close() }
        // Parent appearance alone does not acknowledge the nested lifecycle
        // modifier. Its consumption of the restoration ticket does.
        try await until {
            observation.appeared && !store.sceneRestorationRegistry.isCurrentImmersiveSpaceRestoration(
                id: "theater", lifecycleToken: firstLifetime, ticket: ticket
            )
        }
        if replaceBeforeDetach {
            _ = await store.perform(.dismissImmersiveSpace)
            _ = await store.perform(.enterImmersiveSpace(.init(id: "theater", route: .theater)))
            try await until { observation.renderedRevision == 2 }
            #expect(store.immersiveSpaceLifecycleToken != firstLifetime)
            #expect(observation.finished == 0)
        }
        mount.removeRoot()
        try await until { observation.disappeared }
        if !replaceBeforeDetach { try await until { observation.finished == 1 } }
        #expect(observation.finished == (replaceBeforeDetach ? 0 : 1))
        #expect((store.state.immersiveSpace != nil) == replaceBeforeDetach)
        #expect(store.revision == (replaceBeforeDetach ? 2 : 1))
    }
}
#endif
