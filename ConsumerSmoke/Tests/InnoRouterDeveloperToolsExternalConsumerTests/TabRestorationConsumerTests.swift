import Foundation
import SwiftUI
import Testing

import InnoRouter
import InnoRouterTesting

@Router
private enum ConsumerTabRoute: Codable {
    @TabItem("Home", systemImage: "house") case home
    @TabItem("Settings", systemImage: "gearshape", id: "settings") case settings
    case detail(String)
    var destination: some View { Text(String(describing: self)) }
}

private struct ConsumerTabSnapshotStorage: RouterSnapshotStorage {
    let data: Data
    func load() throws -> Data? { data }
    func save(_ data: Data) throws {}
    func remove() throws {}
}

@Suite("External tab restoration")
@MainActor
struct TabRestorationConsumerTests {
    @Test("Macro catalogs, manual hosts, test stores and snapshots share the public topology")
    func explicitTopologyConsumer() async throws {
        typealias R = ConsumerTabRoute
        let catalog = try RouterTabCatalog(R.routerTabs)
        let topology = RouterTabRestorationTopology(catalog: catalog)
        #expect(topology == (try RouterTabRestorationTopology(of: R.self)))
        let old = try RouterState<R>(root: .container(.init(
            style: .tabs, selection: "legacy", branches: [
                .init(id: "home", node: .stack(path: [.detail("saved")])), .init(id: "legacy"),
            ]
        )))
        let codec = try RouterSnapshotCodec<R>(currentVersion: 1)
        let data = try codec.encode(old)
        let initial = try RouterState<R>(root: .container(.init(
            style: .tabs, selection: "home", branches: [.init(id: "home"), .init(id: "settings")]
        )))
        let configuration = RouterStoreConfiguration<R>(hostDescriptor: catalog.hostDescriptor(orphanPolicy: .preserveDormant))
        let store = try R.makeRouterStore(initialState: initial, configuration: configuration)
        guard case .applied = try await store.restore(from: data, using: codec, tabTopology: topology) else {
            Issue.record("Expected the external explicit restoration to apply")
            return
        }
        _ = try RouterTabHost(store: store, catalog: catalog, orphanPolicy: .preserveDormant)
        do {
            _ = try RouterTabHost(store: store, catalog: catalog)
            Issue.record("A strict renderer must not silently adopt a preservation contract")
        } catch {
            // The initializer throws `RouterHostValidationFailure` only, so
            // `error` already has that type.
            #expect(error.code == .rendererMismatch)
            #expect(error.scope == .root)
        }
        #expect(store.revision == 1)
        let testStore = RouterTestStore<R>()
        let restored = try await testStore.restore(from: data, using: codec, tabTopology: topology)
        guard case .applied(_, _, let testState, _) = restored.transition else {
            Issue.record("Expected test store restoration to apply")
            return
        }
        #expect(testState == store.state)
        testStore.receiveStarted()
        testStore.receiveCommitted { state, revision in state == testState && revision == 1 }
        await testStore.finish()
        let partial = try await store.restorePartially(
            from: data, using: codec, validator: .init { _, _ in .keep }, tabTopology: topology
        )
        #expect(partial.report.topologyChanges.contains(.insertedScope("settings")))
        _ = await store.perform(.select("settings"))
        _ = await store.scope(at: ["settings"]).perform(.push(.detail("next")))
        _ = await store.scope(at: ["settings"]).perform(.pop(count: 1))
        #expect(store.scope(at: ["settings"]).node == .stack())
        let saved = try await store.snapshot(using: codec)
        let reopened = try R.makeRouterStore(initialState: initial, configuration: configuration)
        _ = try await reopened.restore(from: saved, using: codec, tabTopology: topology)
        #expect(reopened.state == store.state)

        let driverStore = try R.makeRouterStore(initialState: initial, configuration: configuration)
        let driver = RouterRestorationDriver(
            store: driverStore,
            codec: codec,
            storage: ConsumerTabSnapshotStorage(data: data),
            validator: .init(
                fallback: { _ in .detail("fallback") },
                validate: { route, _ in
                    route == .detail("saved") ? .remove(reason: "retired") : .keep
                }
            ),
            tabTopology: topology,
            saveDebounce: .zero
        )
        defer { driver.stop() }
        guard case .restored(let activation) = try await driver.activate(),
              case .applied = activation.transition else {
            Issue.record("Expected automatic partial topology restoration")
            return
        }
        // With no activation in progress, the settled result is the last one.
        #expect(try await driver.settledActivation() == .restored(activation))
        #expect(driver.lastPartialRestoration?.report.entries.contains {
            $0.change == .removed && $0.reason == "retired"
        } == true)
        #expect(driverStore.scope(at: ["home"]).node == .stack(path: [.detail("fallback")]))
        #expect(driverStore.scope(at: ["settings"]).node == .stack())
    }
}
