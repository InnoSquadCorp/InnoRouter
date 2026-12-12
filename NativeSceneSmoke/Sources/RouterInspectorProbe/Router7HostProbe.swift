import Foundation
import SwiftUI
import InnoRouter
#if canImport(UIKit)
import UIKit
#endif

// UI-only fixture. Every rendered host below uses the same Store authority.
@Router
enum HostProbeRoute: Codable {
    @TabItem("Home", systemImage: "house") case home
    @TabItem("Settings", systemImage: "gear") case settings
    case detail(name: String)
    @PresentationResult(Bool.self) case outer
    @PresentationResult(Bool.self) case inner

    @ViewBuilder var destination: some View {
        switch self {
        case .home: HostProbeActions(title: "Home root")
        case .settings: HostProbeActions(title: "Settings root")
        case .detail(let name): HostProbeDetail(name: name)
        case .outer: HostProbeModal(isInner: false)
        case .inner: HostProbeModal(isInner: true)
        }
    }
}

@MainActor @Observable
final class HostProbeSelectionPolicy {
    var next = "allow"
    var count = 0
    var result = "idle"
    var pending: RouterDeferralID?

    func makePolicy() -> RouterPolicy<HostProbeRoute> {
        .init(name: "native-ui-selection") { [weak self] transition in
            guard let self, Self.isSelection(transition.action) else { return .allow }
            count += 1
            let choice = next
            next = "allow"
            switch choice {
            case "reject":
                result = "rejected"
                return .reject("Native UI probe rejected this selection")
            case "defer":
                let id = RouterDeferralID()
                pending = id
                result = "deferred"
                return .deferRequest(id)
            default:
                result = "allowed"
                return .allow
            }
        }
    }

    private static func isSelection(_ action: RouterAction<HostProbeRoute>) -> Bool {
        switch action {
        case .selectPresentationAction: true
        case .scoped(_, let child), .presentationScoped(_, let child),
             .windowScoped(_, let child), .immersiveSpaceScoped(_, let child): isSelection(child)
        default: false
        }
    }
}

// Test-only signals let XCUITest resolve a pending policy while a real native
// alert covers the app, or ask which native alert is presented. The signal
// carries no navigation state or result value.
@MainActor
private enum HostProbeSignalBridge {
    static var model: HostProbeModel?
    static func install(_ model: HostProbeModel) {
        self.model = model
        for choice in ["allow", "reject", "cancel", "capture", "replay", "remove", "mark-alert"] {
            let name = "com.innosquad.router7.ui.resolve.\(choice)"
            CFNotificationCenterAddObserver(CFNotificationCenterGetDarwinNotifyCenter(), nil, { _, _, name, _, _ in
                guard let name else { return }
                let choice = (name.rawValue as String).split(separator: ".").last.map(String.init) ?? ""
                Task { @MainActor in await HostProbeSignalBridge.model?.receiveSignal(choice) }
            }, name as CFString, nil, .deliverImmediately)
        }
    }
}

@MainActor @Observable
final class HostProbeModel {
    let store: RouterStore<HostProbeRoute>
    let catalog: RouterTabCatalog<HostProbeRoute>
    let codec: RouterSnapshotCodec<HostProbeRoute>
    let selectionPolicy: HostProbeSelectionPolicy
    var mode = "tabs"
    var status = "Ready"
    var outerResult = "Outer idle"
    var innerResult = "Inner idle"
    var transientResult = "Transient idle"
    // Delivery receipts for the UI tests, which repeat a synthesized tap only
    // when its receipt proves the tap fired nothing. They are never navigation
    // state and never reach the store.
    var actionReceipts = 0
    var nativeAlertMark = "Mark 0: not checked"
    @ObservationIgnored private var nativeAlertMarks = 0
    @ObservationIgnored private var nativeAlertInstances = 0
    #if canImport(UIKit)
    @ObservationIgnored private weak var markedAlert: UIAlertController?
    #endif
    @ObservationIgnored var savedActions: RouterActions<HostProbeRoute>?
    @ObservationIgnored var savedModalActions: RouterActions<HostProbeRoute>?
    @ObservationIgnored var outerTask: Task<Void, Never>?
    @ObservationIgnored var capturedTransient: RouterPresentationHandle?
    @ObservationIgnored var transientReplayCount = 0

    init() throws {
        catalog = try RouterTabCatalog(HostProbeRoute.routerTabs)
        codec = try RouterSnapshotCodec(currentVersion: 1)
        let policy = HostProbeSelectionPolicy()
        selectionPolicy = policy
        store = try HostProbeRoute.makeRouterStore(initialState: Self.tabsState(), configuration: .init(hostDescriptor: catalog.hostDescriptor(), policies: [policy.makePolicy()]))
        HostProbeSignalBridge.install(self)
    }

    static func tabsState() throws -> RouterState<HostProbeRoute> {
        try .init(root: .container(.init(style: .tabs, selection: "home", branches: [.init(id: "home"), .init(id: "settings")])))
    }

    var snapshotURL: URL { URL.documentsDirectory.appending(path: "router7-ui-snapshot.json") }

    func replace(with newMode: String) async {
        do {
            let state: RouterState<HostProbeRoute>
            let descriptor: RouterHostDescriptor<HostProbeRoute>
            if newMode == "tabs" {
                state = try Self.tabsState()
                descriptor = catalog.hostDescriptor()
            } else {
                let layout = RouterTwoColumnSplitLayout.standard
                state = try .init(root: .container(.init(style: .split, selection: "detail", branches: [.init(id: "sidebar"), .init(id: "detail")], split: .init(visibility: .all))))
                descriptor = .init(root: layout.hostShape, rootDeclarations: layout.hostRootDeclarations(for: HostProbeRoute.self, sidebarDeclarationID: "probe.sidebar", detailDeclarationID: "probe.detail"))
            }
            let outcome = await store.replaceHost(with: .init(state: state), descriptor: descriptor)
            if case .applied = outcome { mode = newMode }
            report("Replace \(newMode): \(Self.describe(outcome))")
        } catch { report("ERROR \(error)") }
    }

    func save() async {
        do {
            let data = try await store.snapshot(using: codec)
            let url = snapshotURL
            try await Task.detached { try data.write(to: url, options: .atomic) }.value
            report("Snapshot saved")
        } catch { report("ERROR save \(error)") }
    }

    func restore() async {
        do {
            let url = snapshotURL
            let data = try await Task.detached { try Data(contentsOf: url) }.value
            let result = try await store.restore(from: data, using: codec)
            report("Snapshot restored: \(Self.describe(result))")
        } catch { report("ERROR restore \(error)") }
    }

    func startOuter(using router: RouterActions<HostProbeRoute>) {
        outerResult = "Outer waiting"
        innerResult = "Inner idle"
        outerTask = Task { [weak self] in
            let outcome = await router.present(HostProbeRoute.Presentation.outer)
            self?.outerResult = "Outer \(Self.describe(outcome))"
            self?.report(self?.outerResult ?? "Outer ended")
        }
    }

    func replayOldScope() async {
        guard let savedActions else { report("ERROR no old scope"); return }
        let before = store.state
        let revision = store.revision
        let outcome = await savedActions.perform(.push(.detail(name: "STALE")))
        report("Old scope: \(Self.describe(outcome)); unchanged \(before == store.state && revision == store.revision)")
    }

    func replayOldModal() async {
        guard let savedModalActions else { report("ERROR no old modal"); return }
        let before = store.state
        let revision = store.revision
        let outcome = await savedModalActions.dismiss().value
        report("Old callback: \(Self.describe(outcome)); unchanged \(before == store.state && revision == store.revision)")
    }

    func resolveSelection(_ choice: String) async {
        guard let id = selectionPolicy.pending else { report("ERROR no pending selection"); return }
        selectionPolicy.pending = nil
        let outcome: RouterOutcome<HostProbeRoute>
        switch choice {
        case "allow": outcome = await store.resolveDeferred(id, with: .allow)
        case "reject": outcome = await store.resolveDeferred(id, with: .reject("Native UI probe kept alert"))
        default: outcome = await store.cancelDeferred(id)
        }
        report("Deferred \(choice): \(Self.describe(outcome))")
    }

    func receiveSignal(_ choice: String) async {
        switch choice {
        case "capture":
            capturedTransient = store.presentationHandle(at: .root.appending("home"))
            report(capturedTransient == nil ? "ERROR no transient" : "Transient captured")
        case "replay":
            guard let capturedTransient else { report("ERROR no captured transient"); return }
            let before = store.state
            let revision = store.revision
            let outcome = await store.selectPresentationAction("accept", using: capturedTransient)
            transientReplayCount += 1
            report("Old transient \(transientReplayCount): \(Self.describe(outcome)); unchanged \(before == store.state && revision == store.revision)")
        case "remove":
            guard let handle = store.presentationHandle(at: .root.appending("home")) else { report("ERROR no current transient"); return }
            let outcome = await store.dismissPresentation(using: handle)
            report("Transient removed: \(Self.describe(outcome))")
        case "mark-alert": markNativeAlert()
        default: await resolveSelection(choice)
        }
    }

    func report(_ value: String) { status = value; print("ROUTER7_UI \(value) revision=\(store.revision)") }

    /// Counts a fixture button's action before the action runs.
    func recordAction() { actionReceipts += 1 }

    /// Publishes which native alert instance UIKit presents now, which
    /// XCUITest cannot tell apart. UIKit dismisses an alert whenever one of its
    /// actions fires, so an unchanged instance after a tap proves the tap fired
    /// nothing.
    func markNativeAlert() {
        nativeAlertMarks += 1
        #if canImport(UIKit)
        let alert = Self.presentedAlert()
        if let alert, alert !== markedAlert {
            markedAlert = alert
            nativeAlertInstances += 1
        }
        nativeAlertMark = "Mark \(nativeAlertMarks): " + (alert == nil ? "no alert" : "alert \(nativeAlertInstances)")
        #else
        nativeAlertMark = "Mark \(nativeAlertMarks): unsupported"
        #endif
    }

    #if canImport(UIKit)
    private static func presentedAlert() -> UIAlertController? {
        var visited = Set<ObjectIdentifier>()
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            for window in scene.windows {
                if let root = window.rootViewController, let alert = presentedAlert(in: root, visited: &visited) {
                    return alert
                }
            }
        }
        return nil
    }

    // Searches presented and child controllers alike: UIKit may report the
    // alert on the presenting ancestor or on the anchor that requested it.
    private static func presentedAlert(in controller: UIViewController, visited: inout Set<ObjectIdentifier>) -> UIAlertController? {
        guard visited.insert(ObjectIdentifier(controller)).inserted else { return nil }
        if let alert = controller as? UIAlertController {
            // A dismissing alert has already fired an action or been cancelled.
            return alert.isBeingDismissed ? nil : alert
        }
        if let presented = controller.presentedViewController,
           let alert = presentedAlert(in: presented, visited: &visited) {
            return alert
        }
        for child in controller.children {
            if let alert = presentedAlert(in: child, visited: &visited) { return alert }
        }
        return nil
    }
    #endif

    static func describe(_ outcome: RouterOutcome<HostProbeRoute>) -> String {
        switch outcome {
        case .applied: "applied"
        case .unchanged: "unchanged"
        case .deferred: "deferred"
        case .rejected: "rejected"
        }
    }
    static func describe(_ outcome: RouterPresentationOutcome<Bool>) -> String {
        switch outcome {
        case .value(let value): "value \(value)"
        case .dismissed: "dismissed"
        case .cancelled: "cancelled"
        case .rejected: "rejected"
        }
    }
}

@MainActor
struct Router7HostProbe: View {
    @State private var model: HostProbeModel?
    @State private var setupError: String?
    var body: some View {
        Group {
            if let model {
                VStack(spacing: 8) {
                    HostProbeOwnerControls(model: model)
                    HostProbeSurface(model: model)
                }
                .environment(model)
            } else if let setupError {
                Text("ERROR setup \(setupError)")
            } else { ProgressView("Preparing Router 7") }
        }
        .task {
            guard model == nil else { return }
            do { model = try HostProbeModel() }
            catch { setupError = String(describing: error) }
        }
    }
}

/// A fixture button that records a receipt before its action runs, so a UI
/// test can prove that a synthesized tap fired nothing before repeating it.
@MainActor
private struct HostProbeButton: View {
    let title: LocalizedStringKey
    let identifier: String
    let action: () -> Void
    @Environment(HostProbeModel.self) private var model

    init(_ title: LocalizedStringKey, id identifier: String, action: @escaping () -> Void) {
        self.title = title
        self.identifier = identifier
        self.action = action
    }

    var body: some View {
        Button(title) {
            model.recordAction()
            action()
        }
        .accessibilityIdentifier(identifier)
    }
}

@MainActor
private struct HostProbeOwnerControls: View {
    let model: HostProbeModel
    var body: some View {
        VStack(spacing: 6) {
            Text("Router 7 · \(model.mode) · revision \(model.store.revision)").accessibilityIdentifier("host.mode")
            HStack {
                HostProbeButton("Tabs", id: "host.tabs") { Task { await model.replace(with: "tabs") } }
                HostProbeButton("Split", id: "host.split") { Task { await model.replace(with: "split") } }
                HostProbeButton("Save", id: "host.save") { Task { await model.save() } }
                HostProbeButton("Restore", id: "host.restore") { Task { await model.restore() } }
                HostProbeButton("Old scope", id: "host.old-scope") { Task { await model.replayOldScope() } }
            }
            .buttonStyle(.bordered)
            HStack {
                HostProbeButton("Reject next selection", id: "host.reject-next") { model.selectionPolicy.next = "reject" }
                HostProbeButton("Defer next selection", id: "host.defer-next") { model.selectionPolicy.next = "defer" }
                Text("Selections \(model.selectionPolicy.count) · \(model.selectionPolicy.result)").accessibilityIdentifier("host.policy")
                Text("Actions \(model.actionReceipts)").accessibilityIdentifier("host.actions")
                Text(model.nativeAlertMark).accessibilityIdentifier("host.native-alert")
            }
            Text(model.status).accessibilityIdentifier("host.status")
            Text(model.outerResult).accessibilityIdentifier("host.outer-result")
        }
        .font(.footnote)
        .padding(.horizontal)
    }
}

@MainActor
private struct HostProbeSurface: View {
    let model: HostProbeModel
    var body: some View {
        if model.mode == "tabs" {
            switch Result(catching: { try RouterTabHost(store: model.store, catalog: model.catalog) }) {
            case .success(let host): host
            case .failure(let error): Text("ERROR tabs \(String(describing: error))")
            }
        } else {
            switch Result(catching: {
                try RouterSplitHost(store: model.store, sidebarDeclarationID: "probe.sidebar", detailDeclarationID: "probe.detail") {
                    HostProbeSidebar()
                } root: { HostProbeActions(title: "Split detail root") }
            }) {
            case .success(let host): host
            case .failure(let error): Text("ERROR split \(String(describing: error))")
            }
        }
    }
}

@MainActor
private struct HostProbeSidebar: View {
    @EnvironmentRouter(HostProbeRoute.self) private var router
    var body: some View {
        VStack(spacing: 18) {
            Text("Split sidebar").accessibilityIdentifier("host.sidebar")
            HostProbeButton("Sidebar detail", id: "host.sidebar-detail") { router.go(.detail(name: "Sidebar")) }
        }
        .navigationTitle("Sidebar")
    }
}

@MainActor
private struct HostProbeActions: View {
    let title: String
    @Environment(HostProbeModel.self) private var model
    @EnvironmentRouter(HostProbeRoute.self) private var router
    var body: some View {
        VStack(spacing: 18) {
            Text(title).accessibilityIdentifier("host.root")
            HostProbeButton("Open detail", id: "host.open-detail") { router.go(.detail(name: title)) }
            HostProbeButton("Open outer", id: "host.open-outer") { model.startOuter(using: router) }
            HostProbeButton("Capture scope", id: "host.capture-scope") { model.savedActions = router; model.report("Scope captured") }
            HostProbeTransientControls()
        }
        .buttonStyle(.bordered)
        .navigationTitle(title)
    }
}

@MainActor
private struct HostProbeDetail: View {
    let name: String
    @EnvironmentRouter(HostProbeRoute.self) private var router
    var body: some View {
        VStack(spacing: 18) {
            Text("Detail \(name)").accessibilityIdentifier("host.detail")
            HostProbeButton("Back to root", id: "host.back-root") { router.backToRoot() }
        }
        .navigationTitle("Saved detail")
    }
}

@MainActor
private struct HostProbeTransientControls: View {
    var scopeID = "host"
    @Environment(HostProbeModel.self) private var model
    @EnvironmentRouter(HostProbeRoute.self) private var router
    var body: some View {
        VStack(spacing: 12) {
            HostProbeButton("Show alert", id: "\(scopeID).alert") {
                Task {
                    model.transientResult = "Alert \(HostProbeModel.describe(await router.present(.alert(title: "Router alert", message: "Native alert in this scope", actions: [.init(id: "accept", label: "Accept alert", value: true), .init(id: "cancel", label: "Cancel alert", role: .cancel, value: false)]))))"
                }
            }
            HostProbeButton("Show dialog", id: "\(scopeID).dialog") {
                Task {
                    model.transientResult = "Dialog \(HostProbeModel.describe(await router.present(.confirmationDialog(title: "Router dialog", actions: [.init(id: "accept", label: "Accept dialog", value: true), .init(id: "cancel", label: "Cancel dialog", role: .cancel, value: false)]))))"
                }
            }
            if scopeID == "host" {
                HostProbeButton("Dialog without cancel", id: "host.dialog-no-cancel") {
                    Task {
                        model.transientResult = "Dialog no cancel \(HostProbeModel.describe(await router.present(.confirmationDialog(title: "Router dialog without cancel", actions: [.init(id: "accept", label: "Accept only", value: true)]))))"
                    }
                }
            }
            Text(model.transientResult).accessibilityIdentifier("\(scopeID).transient-result")
        }
    }
}

@MainActor
private struct HostProbeModal: View {
    let isInner: Bool
    @Environment(HostProbeModel.self) private var model
    @EnvironmentRouter(HostProbeRoute.self) private var router
    var body: some View {
        VStack(spacing: 14) {
            Text(isInner ? "Inner modal" : "Outer modal").accessibilityIdentifier("host.modal-title")
            if !isInner {
                HostProbeButton("Open inner", id: "host.open-inner") {
                    Task { model.innerResult = "Inner \(HostProbeModel.describe(await router.present(HostProbeRoute.Presentation.inner)))" }
                }
                Text(model.innerResult).accessibilityIdentifier("host.inner-result")
                HostProbeButton("Capture modal callback", id: "host.capture-modal") { model.savedModalActions = router; model.report("Modal captured") }
                HostProbeButton("Replay old callback", id: "host.old-modal") { Task { await model.replayOldModal() } }
                Text(model.status).accessibilityIdentifier("host.modal-status")
                HostProbeButton("Cancel waiter", id: "host.cancel-waiter") { model.outerTask?.cancel() }
            }
            HostProbeTransientControls(scopeID: isInner ? "inner" : "outer")
            HostProbeButton("Finish value", id: "host.finish") {
                Task {
                    do { try await router.finishPresentation(isInner ? HostProbeRoute.Presentation.inner : HostProbeRoute.Presentation.outer, returning: true) }
                    catch { model.report("ERROR finish \(error)") }
                }
            }
            HostProbeButton("Close modal", id: "host.close") { router.dismiss() }
        }
        .buttonStyle(.bordered)
        .padding()
        .navigationTitle(isInner ? "Inner" : "Outer")
    }
}
