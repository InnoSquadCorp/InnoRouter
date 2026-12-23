#if canImport(InnoRouterMacrosPlugin)
import SwiftParser
import SwiftSyntax
import Testing

@testable import InnoRouterMacrosPlugin

/// W013 exists to explain one compiler error. It must not warn on code that
/// compiled before the warning existed, because a client that builds with
/// warnings as errors cannot downgrade a macro diagnostic.
@Suite("Shadowed SwiftUI Tab finder")
struct RouterShadowedTabFinderTests {
    /// Line numbers (1-based) of the calls the finder reports in `source`,
    /// whose first declaration must be the router enum.
    private func flaggedLines(_ source: String) throws -> [Int] {
        let file = Parser.parse(source: source)
        let enumDecl = try #require(file.statements.first?.item.as(EnumDeclSyntax.self))
        let converter = SourceLocationConverter(fileName: "Router.swift", tree: file)
        return ShadowedSwiftUITabCallFinder.references(in: enumDecl).map {
            $0.startLocation(converter: converter).line
        }
    }

    @Test("Every SwiftUI Tab initializer shape is reported")
    func swiftUIShapes() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            var a: some View { TabView { Tab("Home", systemImage: "house") { EmptyView() } } }
            var b: some View { TabView { Tab(value: 1) { EmptyView() } label: { Text("x") } } }
            var c: some View { TabView { Tab { EmptyView() } label: { Text("x") } } }
            var d: some View { TabView { Tab("Home", image: "house", content: makeHome) } }
            var e: some View { TabView { Tab(role: .search) { EmptyView() } } }
        }
        """) == [2, 3, 4, 5, 6])
    }

    @Test("Uses of the generated type are not reported")
    func generatedTypeUses() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            static let a = Tab(rawValue: "home")
            static let b = Tab.home
            static let c = Tab.allCases
            static func tab(for scope: RouterScopeID) -> Tab? { Tab(scope: scope) }
            static let d = Self.Tab(scope: "home")
            static let e = [Tab](repeating: .home, count: 2)
        }
        """).isEmpty)
    }

    @Test("A qualified call with a content closure is not reported")
    func qualifiedCallsWithContent() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            static let a = Self.Tab("Home", systemImage: "house") { EmptyView() }
            static let b = AppRoute.Tab("Home", systemImage: "house") { EmptyView() }
            var c: some View { TabView { SwiftUI.Tab("Home", systemImage: "house") { EmptyView() } } }
        }
        """).isEmpty)
    }

    @Test("A nested type that rebinds Tab is not searched")
    func nestedRebinding() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            struct Aliased {
                typealias Tab = SwiftUI.Tab
                var body: some View { TabView { Tab("a", systemImage: "b") { EmptyView() } } }
            }
            struct Declares {
                struct Tab { init(_ title: String, content: () -> Void) {} }
                static let value = Tab("a") {}
            }
            struct Plain {
                var body: some View { TabView { Tab("a", systemImage: "b") { EmptyView() } } }
            }
        }
        """) == [11])
    }

    @Test("Every kind of nested type named Tab counts as a rebinding")
    func everyNestedTypeKind() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            struct ClassScope {
                final class Tab { init(_ title: String, content: () -> Void) {} }
                static let value = Tab("a") {}
            }
            struct EnumScope {
                enum Tab { init(_ title: String, content: () -> Void) { self = .b }; case b }
                static let value = Tab("c") {}
            }
            struct ActorScope {
                actor Tab { init(_ title: String, content: () -> Void) {} }
                static let value = Tab("d") {}
            }
            struct Unrelated {
                final class Tabs {}
                var body: some View { TabView { Tab("e", systemImage: "f") { EmptyView() } } }
            }
        }
        """) == [16])
    }

    @Test("A body that rebinds Tab locally is not searched")
    func localRebinding() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            func make() -> some View {
                typealias Tab = SwiftUI.Tab
                return TabView { Tab("a", systemImage: "b") { EmptyView() } }
            }
            var computed: some View {
                typealias Tab = SwiftUI.Tab
                return TabView { Tab("a", systemImage: "b") { EmptyView() } }
            }
            var closure: some View {
                build {
                    struct Tab { init(_ title: String, content: () -> Void) {} }
                    _ = Tab("a") {}
                }
            }
            func plain() -> some View { TabView { Tab("a", systemImage: "b") { EmptyView() } } }
        }
        """) == [16])
    }

    @Test("A local value or function named Tab is not mistaken for SwiftUI's Tab")
    func localValueOrFunction() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            func value() -> Int {
                let Tab: (() -> Int) -> Int = { $0() }
                return Tab { 1 }
            }
            func function() -> Int {
                func Tab(_ body: () -> Int) -> Int { body() }
                return Tab { 2 }
            }
        }
        """).isEmpty)
    }

    @Test("A generic parameter named Tab is not mistaken for SwiftUI's Tab")
    func genericParameter() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            struct Box<Tab: Builder> { let value = Tab { "a" } }
            final class Holder<Tab: Builder> { let value = Tab { "b" } }
            actor Worker<Tab: Builder> { func make() -> Tab { Tab { "c" } } }
            enum Factory<Tab: Builder> { static func make() -> Tab { Tab { "d" } } }
            static func make<Tab: Builder>(_ type: Tab.Type) -> Tab { Tab { "e" } }
            init<Tab: Builder>(_ type: Tab.Type) { _ = Tab(content: { "f" }) }
            subscript<Tab: Builder>(_ type: Tab.Type) -> Tab { Tab { "g" } }
            static func other<Key>(_ key: Key) -> some View { TabView { Tab("h", systemImage: "i") { EmptyView() } } }
        }
        """) == [9])
    }

    @Test("A nested enum's case named Tab is not mistaken for SwiftUI's Tab")
    func enumCase() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            enum Section {
                case Tab(Int, () -> Void)
                static func make() -> Section { Tab(1) {} }
            }
            enum Listed {
                case header, Tab(Int, () -> Void)
                static func make() -> Listed { Tab(2) {} }
            }
            enum Conditional {
                #if os(iOS)
                case Tab(Int, () -> Void)
                #endif
                static func make() -> Conditional { Tab(3) {} }
            }
            enum Plain {
                case tab
                var body: some View { TabView { Tab("a", systemImage: "b") { EmptyView() } } }
            }
        }
        """) == [18])
    }

    @Test("A Tab declared inside an #if clause counts as a rebinding")
    func conditionalRebinding() throws {
        #expect(try flaggedLines("""
        enum AppRoute {
            struct Shell {
                #if os(iOS)
                typealias Tab = SwiftUI.Tab
                #else
                typealias Tab = SwiftUI.Tab
                #endif
                var body: some View { TabView { Tab("a", systemImage: "b") { EmptyView() } } }
            }
            func make() -> some View {
                #if DEBUG
                let Tab: (() -> Int) -> Int = { $0() }
                #endif
                return Text(String(Tab { 1 }))
            }
        }
        """).isEmpty)
    }

    @Test("A nested tab router is recognised through a qualified attribute")
    func qualifiedTabItemAttribute() throws {
        #expect(try flaggedLines("""
        enum Outer {
            @Router
            enum Inner {
                @InnoRouterMacros.TabItem("B", systemImage: "b")
                case b
                var destination: some View { TabView { Tab("x", systemImage: "y") { EmptyView() } } }
            }
        }
        """).isEmpty)
    }

    @Test("A nested tab router reports its own calls")
    func nestedTabRouter() throws {
        let source = """
        enum Outer {
            @TabItem("A", systemImage: "a")
            case a
            @Router
            enum Inner {
                @TabItem("B", systemImage: "b")
                case b
                var destination: some View { TabView { Tab("x", systemImage: "y") { EmptyView() } } }
            }
            @Router
            enum Plain {
                case c
                var destination: some View { TabView { Tab("x", systemImage: "y") { EmptyView() } } }
            }
        }
        """
        // `Inner` generates its own `Tab`; `Plain` does not, so inside it the
        // name still means `Outer.Tab`.
        #expect(try flaggedLines(source) == [13])
    }
}
#endif
