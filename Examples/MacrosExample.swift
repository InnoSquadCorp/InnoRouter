import SwiftUI

import InnoRouter

// MARK: - Shared route declaration

@Router(
    deepLinkSchemes: ["example"],
    deepLinkHosts: ["router"]
)
enum MacroFirstRoute {
    @DeepLink("/products/:id")
    case product(id: String)

    @PresentationResult(Bool.self)
    case settings

    @Scene(.window, id: "editor")
    case editor

    var destination: some View {
        switch self {
        case .product(let id):
            Text("Product \(id)")
        case .settings:
            MacroFirstSettingsDestination()
        case .editor:
            Text("Editor")
        }
    }
}

// MARK: - Stack and presentation

struct MacroFirstStackExample: View {
    var body: some View {
        // A matching onOpenURL value is resolved and shown directly above the
        // root, replacing whatever the stack held before.
        RouterHost(MacroFirstRoute.self) {
            MacroFirstStackActions()
        }
    }
}

private struct MacroFirstStackActions: View {
    @EnvironmentRouter(MacroFirstRoute.self) private var router

    var body: some View {
        List {
            Button("Open product") {
                router.go(.product(id: "42"))
            }
            Button("Present settings") {
                Task {
                    _ = await router.present(MacroFirstRoute.Presentation.settings)
                }
            }
        }
        .navigationTitle("Products")
    }
}

private struct MacroFirstSettingsDestination: View {
    @EnvironmentRouter(MacroFirstRoute.self) private var router

    var body: some View {
        VStack {
            Text("Settings")
            Button("Dismiss") {
                Task {
                    try? await router.finishPresentation(
                        MacroFirstRoute.Presentation.settings,
                        returning: true
                    )
                }
            }
        }
    }
}

// MARK: - Split detail

#if !os(watchOS)
struct MacroFirstSplitExample: View {
    private let host: Result<RouterSplitHost<MacroFirstRoute, MacroFirstSplitSidebar, Text>, Error>

    init() {
        do {
            host = .success(try RouterSplitHost(
                MacroFirstRoute.self,
                sidebarDeclarationID: "split.sidebar", detailDeclarationID: "split.detail"
            ) {
                MacroFirstSplitSidebar()
            } root: {
                Text("Select a product")
            })
        } catch {
            host = .failure(error)
        }
    }

    var body: some View {
        switch host {
        case .success(let host): host
        case .failure:
            ContentUnavailableView("Navigation unavailable", systemImage: "exclamationmark.triangle")
        }
    }
}

/// The same split view over a Store that something besides the host also
/// needs, such as a restoration driver. The factory declares the Store for
/// this host, so both receive the same declaration IDs.
struct MacroFirstRetainedSplitExample: View {
    static func makeStore() throws -> RouterStore<MacroFirstRoute> {
        try MacroFirstRoute.makeRouterSplitHostStore(
            sidebarDeclarationID: "split.sidebar", detailDeclarationID: "split.detail"
        )
    }

    private let host: Result<RouterSplitHost<MacroFirstRoute, MacroFirstSplitSidebar, Text>, Error>

    init(store: RouterStore<MacroFirstRoute>) {
        do {
            host = .success(try RouterSplitHost(
                store: store,
                sidebarDeclarationID: "split.sidebar", detailDeclarationID: "split.detail"
            ) {
                MacroFirstSplitSidebar()
            } root: {
                Text("Select a product")
            })
        } catch {
            host = .failure(error)
        }
    }

    var body: some View {
        switch host {
        // If the Store's owner later replaces its host declaration, the host
        // renders recovery UI, and its `validationFailure` names the cause.
        case .success(let host): host
        case .failure:
            ContentUnavailableView("Navigation unavailable", systemImage: "exclamationmark.triangle")
        }
    }
}

private struct MacroFirstSplitSidebar: View {
    @EnvironmentRouter(MacroFirstRoute.self) private var router

    var body: some View {
        List {
            Button("Product 42") {
                router.go(.product(id: "42"))
            }
            Button("Settings sheet") {
                router.sheet(.settings)
            }
        }
        .navigationTitle("Catalog")
    }
}
#endif

// MARK: - Native tabs

@Router
enum MacroFirstTab {
    @TabItem("Home", systemImage: "house")
    case home

    @TabItem("Settings", systemImage: "gear")
    case settings

    var destination: some View {
        switch self {
        case .home:
            MacroFirstTabActions()
        case .settings:
            Text("Settings")
        }
    }
}

struct MacroFirstTabsExample: View {
    // The macro validated the tab catalog at compile time, so this host needs
    // no `try` and starts on the first declared tab. Use a throwing
    // initializer to choose the initial tab, badges, or a configuration.
    var body: some View {
        RouterTabHost(MacroFirstTab.self)
    }
}

private struct MacroFirstTabActions: View {
    @EnvironmentRouter(MacroFirstTab.self) private var router

    var body: some View {
        VStack {
            Button("Select settings") {
                router.select(.settings)
            }
            Button("Badge settings") {
                router.setBadge(1, for: .settings)
            }
        }
    }
}
