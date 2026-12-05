import Foundation
import SwiftUI
import Testing

import InnoRouter
@testable import InnoRouterSwiftUI

#if !os(watchOS)
private enum SplitHostedRoute: String, Codable, DestinationRoute {
    case inbox, message, settings

    static func destination(for route: Self) -> some View { Text(route.rawValue) }
}

/// Split hosts report a contract their Store no longer satisfies, and their
/// Stores can be created already declared for them, as the stack and tab
/// hosts' can.
@Suite("Hosted split stores and split host validation")
@MainActor
struct RouterSplitHostedStoreTests {
    @Test("A hosted two-column Store satisfies RouterSplitHost(store:) as is")
    func hostedTwoColumnStore() throws {
        let store = try SplitHostedRoute.makeRouterSplitHostStore(
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail"
        )
        #expect(store.revision == 0)
        #expect(rootSplitState(of: store.state) == RouterTwoColumnSplitLayout.standard.splitState)
        #expect(store.scope().observedSelection == "detail")
        #expect(store.scope(at: ["sidebar"]).node == .stack(path: []))
        #expect(store.scope(at: ["detail"]).node == .stack(path: []))

        let host = try RouterSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, root: { Text("Detail") }
        )
        #expect(host.validationFailure == nil)

        // The declaration IDs are part of the host the Store declares.
        expectHostFailure(.rendererMismatch) {
            _ = try RouterSplitHost(
                store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.other",
                sidebar: { Text("Sidebar") }, root: { Text("Other") }
            )
        }
        expectHostFailure(.rendererMismatch) {
            _ = try RouterThreeColumnSplitHost(
                store: store, sidebarDeclarationID: "app.sidebar",
                contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
                sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
            )
        }
        #expect(store.revision == 0)
    }

    @Test("A hosted three-column Store satisfies RouterThreeColumnSplitHost(store:) as is")
    func hostedThreeColumnStore() throws {
        let store = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
            sidebarDeclarationID: "app.sidebar", contentDeclarationID: "app.content", detailDeclarationID: "app.detail"
        )
        #expect(store.revision == 0)
        #expect(rootSplitState(of: store.state) == RouterThreeColumnSplitLayout.standard.splitState)
        #expect(store.scope().observedSelection == "detail")
        #expect(store.scope(at: ["sidebar"]).node == .stack(path: []))
        #expect(store.scope(at: ["content"]).node == .stack(path: []))
        #expect(store.scope(at: ["detail"]).node == .stack(path: []))

        let host = try RouterThreeColumnSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar",
            contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
        )
        #expect(host.validationFailure == nil)
        expectHostFailure(.rendererMismatch) {
            _ = try RouterSplitHost(
                store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
                sidebar: { Text("Sidebar") }, root: { Text("Detail") }
            )
        }
    }

    @Test("Hosted split Stores honour initial paths, the layout, and the configuration")
    func hostedSplitStoreInputs() throws {
        let layout = try RouterTwoColumnSplitLayout(
            sidebarScopeID: "list", detailScopeID: "reader", visibility: .all, preferredCompactColumn: .sidebar
        )
        let store = try SplitHostedRoute.makeRouterSplitHostStore(
            initialSidebarPath: [.settings], initialPath: [.message], layout: layout,
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
            configuration: .init(dispatchTiming: .immediateWhenIdle)
        )
        #expect(store.scope(at: ["list"]).node == .stack(path: [.settings]))
        #expect(store.scope(at: ["reader"]).node == .stack(path: [.message]))
        #expect(store.scope().observedSelection == "reader")
        #expect(rootSplitState(of: store.state) == layout.splitState)
        #expect(store.dispatchTiming == .immediateWhenIdle)
        _ = try RouterSplitHost(
            store: store, layout: layout, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, root: { Text("Detail") }
        )
        expectHostFailure(.rendererMismatch) {
            _ = try RouterSplitHost(
                store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
                sidebar: { Text("Sidebar") }, root: { Text("Detail") }
            )
        }

        let threeLayout = try RouterThreeColumnSplitLayout(
            sidebarScopeID: "folders", contentScopeID: "list", detailScopeID: "reader", visibility: .doubleColumn
        )
        let three = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
            initialSidebarPath: [.settings], initialContentPath: [.inbox], initialDetailPath: [.message],
            layout: threeLayout, sidebarDeclarationID: "app.sidebar",
            contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
            configuration: .init(dispatchTiming: .immediateWhenIdle)
        )
        #expect(three.scope(at: ["folders"]).node == .stack(path: [.settings]))
        #expect(three.scope(at: ["list"]).node == .stack(path: [.inbox]))
        #expect(three.scope(at: ["reader"]).node == .stack(path: [.message]))
        #expect(rootSplitState(of: three.state) == threeLayout.splitState)
        #expect(three.dispatchTiming == .immediateWhenIdle)
        _ = try RouterThreeColumnSplitHost(
            store: three, layout: threeLayout, sidebarDeclarationID: "app.sidebar",
            contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
        )
    }

    @Test("A host descriptor already in the configuration is kept", arguments: [false, true])
    func hostedSplitStoreKeepsSuppliedDescriptor(threeColumn: Bool) throws {
        if threeColumn {
            let layout = RouterThreeColumnSplitLayout.standard
            let supplied = RouterHostDescriptor(root: layout.hostShape, rootDeclarations: layout.hostRootDeclarations(
                for: SplitHostedRoute.self, sidebarDeclarationID: "custom.sidebar",
                contentDeclarationID: "custom.content", detailDeclarationID: "custom.detail"
            ))
            let store = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
                sidebarDeclarationID: "app.sidebar", contentDeclarationID: "app.content",
                detailDeclarationID: "app.detail", configuration: .init(hostDescriptor: supplied)
            )
            _ = try RouterThreeColumnSplitHost(
                store: store, sidebarDeclarationID: "custom.sidebar",
                contentDeclarationID: "custom.content", detailDeclarationID: "custom.detail",
                sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
            )
            expectHostFailure(.rendererMismatch) {
                _ = try RouterThreeColumnSplitHost(
                    store: store, sidebarDeclarationID: "app.sidebar",
                    contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
                    sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
                )
            }
        } else {
            let layout = RouterTwoColumnSplitLayout.standard
            let supplied = RouterHostDescriptor(root: layout.hostShape, rootDeclarations: layout.hostRootDeclarations(
                for: SplitHostedRoute.self, sidebarDeclarationID: "custom.sidebar", detailDeclarationID: "custom.detail"
            ))
            let store = try SplitHostedRoute.makeRouterSplitHostStore(
                sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
                configuration: .init(hostDescriptor: supplied)
            )
            _ = try RouterSplitHost(
                store: store, sidebarDeclarationID: "custom.sidebar", detailDeclarationID: "custom.detail",
                sidebar: { Text("Sidebar") }, root: { Text("Detail") }
            )
            expectHostFailure(.rendererMismatch) {
                _ = try RouterSplitHost(
                    store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
                    sidebar: { Text("Sidebar") }, root: { Text("Detail") }
                )
            }
        }
    }

    @Test("The split Store factories throw for an empty declaration ID or an over-budget path")
    func hostedSplitStoreRejectsInvalidInput() throws {
        expectHostFailure(.invalidDeclaration) {
            _ = try SplitHostedRoute.makeRouterSplitHostStore(sidebarDeclarationID: "", detailDeclarationID: "app.detail")
        }
        expectHostFailure(.invalidDeclaration) {
            _ = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
                sidebarDeclarationID: "app.sidebar", contentDeclarationID: "", detailDeclarationID: "app.detail"
            )
        }
        let budget = RouterResourceBudget(snapshot: try .init(maximumStackPath: 1))
        #expect(throws: RouterResourceLimitFailure.self) {
            _ = try SplitHostedRoute.makeRouterSplitHostStore(
                initialPath: [.inbox, .message], sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
                configuration: .init(resourceBudget: budget)
            )
        }
        #expect(throws: RouterResourceLimitFailure.self) {
            _ = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
                initialContentPath: [.inbox, .message], sidebarDeclarationID: "app.sidebar",
                contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
                configuration: .init(resourceBudget: budget)
            )
        }
    }

    @Test("A two-column host reports a replaced contract without changing the Store")
    func twoColumnHostReportsReplacedContract() async throws {
        let store = try SplitHostedRoute.makeRouterSplitHostStore(
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail"
        )
        let host = try RouterSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, root: { Text("Detail") }
        )
        #expect(host.validationFailure == nil)

        // The owner gives the detail column's root another meaning.
        let layout = RouterTwoColumnSplitLayout.standard
        let replacement = RouterHostDescriptor(root: layout.hostShape, rootDeclarations: layout.hostRootDeclarations(
            for: SplitHostedRoute.self, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail.v2"
        ))
        guard case .applied = await store.replaceHost(with: .init(state: store.state), descriptor: replacement) else {
            Issue.record("The owner's host replacement was not applied")
            return
        }
        let state = store.state
        #expect(host.validationFailure?.code == .rendererMismatch)
        #expect(store.state == state)
        #expect(store.revision == 1)

        let replaced = try RouterSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail.v2",
            sidebar: { Text("Sidebar") }, root: { Text("Detail v2") }
        )
        #expect(replaced.validationFailure == nil)

        // A Store replaced by another shape is reported the same way.
        let stack = RouterHostDescriptor<SplitHostedRoute>(
            root: .stack, rootDeclarations: [.init(meaning: .declarationID("router.root"))]
        )
        guard case .applied = await store.replaceHost(with: .init(state: .rootStack), descriptor: stack) else {
            Issue.record("The owner's stack replacement was not applied")
            return
        }
        #expect(replaced.validationFailure?.code == .rendererMismatch)
        #expect(RouterHost(store: store) { Text("Root") }.validationFailure == nil)
    }

    @Test("A three-column host reports a replaced contract without changing the Store")
    func threeColumnHostReportsReplacedContract() async throws {
        let store = try SplitHostedRoute.makeRouterThreeColumnSplitHostStore(
            sidebarDeclarationID: "app.sidebar", contentDeclarationID: "app.content", detailDeclarationID: "app.detail"
        )
        let host = try RouterThreeColumnSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar",
            contentDeclarationID: "app.content", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, content: { Text("Content") }, detail: { Text("Detail") }
        )
        #expect(host.validationFailure == nil)

        let layout = RouterThreeColumnSplitLayout.standard
        let replacement = RouterHostDescriptor(root: layout.hostShape, rootDeclarations: layout.hostRootDeclarations(
            for: SplitHostedRoute.self, sidebarDeclarationID: "app.sidebar",
            contentDeclarationID: "app.content.v2", detailDeclarationID: "app.detail"
        ))
        guard case .applied = await store.replaceHost(with: .init(state: store.state), descriptor: replacement) else {
            Issue.record("The owner's host replacement was not applied")
            return
        }
        let state = store.state
        #expect(host.validationFailure?.code == .rendererMismatch)
        #expect(store.state == state)
        #expect(store.revision == 1)
    }

    @Test("A host's own Store passes validation")
    func ownedStoreHostsValidate() throws {
        let two = try RouterSplitHost(
            SplitHostedRoute.self, initialPath: [.message],
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail"
        ) {
            Text("Sidebar")
        } root: {
            Text("Detail")
        }
        #expect(two.validationFailure == nil)

        let three = try RouterThreeColumnSplitHost(
            SplitHostedRoute.self, initialContentPath: [.inbox],
            sidebarDeclarationID: "app.sidebar", contentDeclarationID: "app.content", detailDeclarationID: "app.detail"
        ) {
            Text("Sidebar")
        } content: {
            Text("Content")
        } detail: {
            Text("Detail")
        }
        #expect(three.validationFailure == nil)
    }

    @Test("A hosted split Store restores through a driver with no further setup")
    func hostedSplitStoreWithRestoration() async throws {
        let directory = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let storage = RouterFileSnapshotStorage(fileURL: directory.appending(path: "navigation.json"))
        let codec = try RouterSnapshotCodec<SplitHostedRoute>(currentVersion: 1)

        let writerStore = try SplitHostedRoute.makeRouterSplitHostStore(
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail"
        )
        let writer = RouterRestorationDriver(store: writerStore, codec: codec, storage: storage)
        _ = await writerStore.perform(.push(.message).inScope("detail"))
        try await writer.save()

        let store = try SplitHostedRoute.makeRouterSplitHostStore(
            sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail"
        )
        let driver = RouterRestorationDriver(store: store, codec: codec, storage: storage)
        defer { driver.stop() }
        guard case .restored(let outcome) = try await driver.activate(), case .applied = outcome.transition else {
            Issue.record("The hosted split Store did not restore")
            return
        }
        #expect(store.scope(at: ["detail"]).node == .stack(path: [.message]))
        let host = try RouterSplitHost(
            store: store, sidebarDeclarationID: "app.sidebar", detailDeclarationID: "app.detail",
            sidebar: { Text("Sidebar") }, root: { Text("Detail") }
        )
        #expect(host.validationFailure == nil)
    }
}

@MainActor
private func expectHostFailure(
    _ code: RouterHostValidationFailure.Code,
    operation: () throws -> Void
) {
    do {
        try operation()
        Issue.record("Expected a typed host validation failure")
    } catch let failure as RouterHostValidationFailure {
        #expect(failure.code == code)
    } catch {
        Issue.record("Expected a host validation failure, received \(type(of: error))")
    }
}
#endif
