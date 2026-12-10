#if os(iOS)
import SwiftUI
import UIKit
import InnoRouter

@Router
enum IPadProbeRoute {
    @Scene(.window, id: "editor")
    case editor
    var destination: some View { Text("Native editor").padding() }
}

@MainActor
private final class WeakScene {
    weak var value: UIWindowScene?
    init(_ value: UIWindowScene) { self.value = value }
}

@MainActor
@Observable
final class IPadProbeModel {
    var status = "Starting"
    var requestedDeferral: RouterDeferralID?
    var policyEntries = 0
    var didRun = false
    var appeared: [UUID: Int] = [:]
    var nativeError: String?
    @ObservationIgnored private var scenes: [UUID: WeakScene] = [:]
    @ObservationIgnored private var controller: WeakScene?
    @ObservationIgnored lazy var store = makeStore()

    private func makeStore() -> RouterStore<IPadProbeRoute> {
        do {
            return try IPadProbeRoute.makeRouterStore(configuration: .init(hostDescriptor: .init(root: .stack, windows: .stack), policies: [
                RouterPolicy(name: "confirm-native-close") { [weak self] transition in
                    if case .dismissWindow = transition.action, let self, let id = self.requestedDeferral {
                        self.policyEntries += 1
                        return .deferRequest(id)
                    }
                    return .allow
                }
            ]))
        } catch {
            preconditionFailure("Invalid native scene probe configuration: \(error)")
        }
    }

    func attach(_ scene: UIWindowScene, to id: UUID) {
        scenes[id] = WeakScene(scene)
        log("CAPTURE " + id.uuidString)
    }

    func attachController(_ scene: UIWindowScene) {
        controller = WeakScene(scene)
    }

    /// Brings the controller scene, which hosts the scene driver, back to the
    /// foreground before a scenario opens its editor.
    ///
    /// iPadOS shows each opened editor full screen and moves the controller
    /// scene to the background. When a scenario closes its editor, the app has
    /// no foreground scene left. On CI the driver then usually opened the next
    /// editor within half a second, but once it never did, iPadOS suspended
    /// the app seven seconds later, and the probe waited for the launcher's
    /// 180-second timeout. The editor must stay in the foreground while the
    /// driver dismisses it: on the iPadOS 26.3 simulator SwiftUI's
    /// `dismissWindow` left a background editor open. So the controller is
    /// activated only after the editor has closed.
    func activateController() async throws {
        try await until("controller scene attaches") { controller?.value != nil }
        guard let scene = controller?.value else { throw IPadProbeFailure(message: "Controller scene detached") }
        if scene.activationState != .foregroundActive {
            log("ACTIVATE controller from " + sceneSummary())
            UIApplication.shared.activateSceneSession(for: UISceneSessionActivationRequest(session: scene.session)) { [weak self] error in
                self?.nativeError = "Controller activation failed: " + String(describing: error)
            }
        }
        try await until("controller returns to the foreground") { scene.activationState == .foregroundActive }
    }

    /// Keeps the probe running while it has no foreground scene, between a
    /// closed editor and the controller's activation, and while it waits for
    /// a native reopen. A stall then fails with this probe's own timeout and
    /// scene states instead of leaving a suspended process for the launcher.
    private func beginBackgroundExecution() {
        _ = UIApplication.shared.beginBackgroundTask(withName: "Router native scene probe") { [weak self] in
            self?.log("FAIL background execution expired; " + (self?.sceneSummary() ?? "no model"))
            exit(1)
        }
    }

    func sceneSummary() -> String {
        let states = UIApplication.shared.connectedScenes.map { scene in
            let role: String
            if scene === controller?.value {
                role = "controller"
            } else if let id = scenes.first(where: { $0.value.value === scene })?.key {
                role = "editor-\(id.uuidString.prefix(8))"
            } else {
                role = "scene"
            }
            return role + "=" + Self.describe(scene.activationState)
        }
        return "app=" + Self.describe(UIApplication.shared.applicationState)
            + " scenes=[" + states.sorted().joined(separator: ", ") + "]"
            + " appeared=" + String(describing: appeared)
    }

    private static func describe(_ state: UIScene.ActivationState) -> String {
        switch state {
        case .unattached: "unattached"
        case .foregroundActive: "foregroundActive"
        case .foregroundInactive: "foregroundInactive"
        case .background: "background"
        @unknown default: "unknown"
        }
    }

    private static func describe(_ state: UIApplication.State) -> String {
        switch state {
        case .active: "active"
        case .inactive: "inactive"
        case .background: "background"
        @unknown default: "unknown"
        }
    }

    func nativeScene(_ id: UUID) -> UIWindowScene? {
        guard let scene = scenes[id]?.value,
              UIApplication.shared.connectedScenes.contains(scene),
              scene.activationState != .unattached else { return nil }
        return scene
    }

    func log(_ value: String) {
        status = value
        FileHandle.standardOutput.write(Data((value + "\n").utf8))
    }

    func until(_ label: String, _ condition: () -> Bool) async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(15))
        while !condition() {
            if let nativeError { throw IPadProbeFailure(message: nativeError) }
            guard ContinuousClock.now < deadline else {
                log("SCENES " + sceneSummary())
                throw IPadProbeFailure(message: "Timeout: " + label)
            }
            try await Task.sleep(for: .milliseconds(20))
        }
    }

    func closeNative(_ id: UUID) throws {
        guard let scene = nativeScene(id) else { throw IPadProbeFailure(message: "No native scene to close") }
        UIApplication.shared.requestSceneSessionDestruction(scene.session, options: nil) { [weak self] error in
            self?.nativeError = String(describing: error)
        }
    }

    func run() async {
        guard !didRun else { return }
        didRun = true
        beginBackgroundExecution()
        do {
            guard UIDevice.current.userInterfaceIdiom == .pad,
                  UIApplication.shared.supportsMultipleScenes else {
                throw IPadProbeFailure(message: "An iPad with multiple-scene support is required")
            }
            try await until("application active") { UIApplication.shared.applicationState == .active }
            for resolution in ["allow", "reject", "cancel"] {
                try await activateController()
                requestedDeferral = nil
                let id = UUID()
                guard case .applied = await store.perform(.openWindow(.init(id: id, route: .editor))) else {
                    throw IPadProbeFailure(message: "Open rejected")
                }
                try await until("native editor appears") { nativeScene(id) != nil && appeared[id, default: 0] > 0 }
                let deferralID = RouterDeferralID()
                requestedDeferral = deferralID
                let previousEntries = policyEntries
                let previousAppearances = appeared[id, default: 0]
                try closeNative(id)
                try await until("native closure enters policy") { policyEntries > previousEntries }
                try await until("canonical editor reopens") {
                    nativeScene(id) != nil && appeared[id, default: 0] > previousAppearances
                }
                guard store.state.windows.map(\.id) == [id] else {
                    throw IPadProbeFailure(message: "Deferred closure removed canonical editor")
                }
                log("NATIVE_REOPEN " + resolution)
                requestedDeferral = nil
                switch resolution {
                case "allow":
                    _ = await store.resolveDeferred(deferralID, with: .allow)
                    try await until("allow closes native and canonical editor") {
                        nativeScene(id) == nil && store.state.windows.isEmpty
                    }
                case "reject":
                    _ = await store.resolveDeferred(deferralID, with: .reject("Keep open"))
                    guard nativeScene(id) != nil, store.state.windows.map(\.id) == [id] else {
                        throw IPadProbeFailure(message: "Reject lost editor")
                    }
                default:
                    _ = await store.cancelDeferred(deferralID)
                    guard nativeScene(id) != nil, store.state.windows.map(\.id) == [id] else {
                        throw IPadProbeFailure(message: "Cancellation lost editor")
                    }
                }
                if !store.state.windows.isEmpty {
                    _ = await store.perform(.dismissWindow(id))
                    try await until("cleanup closes editor") { nativeScene(id) == nil && store.state.windows.isEmpty }
                }
                log("PASS " + resolution)
            }
            log("PASS native iPadOS allow/reject/cancel")
            exit(0)
        } catch {
            log("FAIL " + String(describing: error))
            exit(1)
        }
    }
}

private struct IPadProbeFailure: Error, CustomStringConvertible {
    let message: String
    var description: String { message }
}

private struct ProbeSceneCapture: UIViewRepresentable {
    let attach: @MainActor (UIWindowScene) -> Void
    func makeUIView(context: Context) -> CaptureView { CaptureView(attach: attach) }
    func updateUIView(_ uiView: CaptureView, context: Context) {}

    final class CaptureView: UIView {
        let attach: @MainActor (UIWindowScene) -> Void
        init(attach: @escaping @MainActor (UIWindowScene) -> Void) {
            self.attach = attach
            super.init(frame: .zero)
        }
        required init?(coder: NSCoder) { nil }
        override func didMoveToWindow() {
            super.didMoveToWindow()
            if let scene = window?.windowScene { attach(scene) }
        }
    }
}

@main
struct IPadProbeApp: App {
    @State private var model = IPadProbeModel()
    var body: some Scene {
        WindowGroup("Router Native Probe", id: "controller") {
            RouterSceneDriver(store: model.store, onEvent: { model.log("DRIVER " + String(describing: $0)) }) {
                Text(model.status).padding()
                    .background(ProbeSceneCapture { [weak model] in model?.attachController($0) })
                    .task { await model.run() }
            }
        }
        WindowGroup("Probe Editor", id: "editor", for: UUID.self) { $id in
            if let id {
                RouterWindowHost(id: id, store: model.store)
                    .background(ProbeSceneCapture { [weak model] in model?.attach($0, to: id) })
                    .onAppear {
                        model.appeared[id, default: 0] += 1
                        model.log("HOST_APPEAR " + id.uuidString)
                    }
            }
        }
    }
}
#endif
