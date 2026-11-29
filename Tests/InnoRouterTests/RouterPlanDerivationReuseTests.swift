import Foundation
import Testing

import InnoRouterCore
import InnoRouterDeepLink
@testable import InnoRouterSwiftUI

private enum ReuseRoute: String, Route, Codable, DeepLinkRoute {
    case first, second, third

    static func resolveDeepLink(_ url: URL) -> Self? {
        guard url.scheme == "reuse", url.host == "links.test" else { return nil }
        return Self(rawValue: String(url.path.dropFirst()))
    }
}

/// A link or a transaction derives its plan from the Store's state when it
/// arrives or is called, when it is submitted, and when it executes. The
/// derivation is a pure function of that state, so it runs once while the
/// state stays equal and again after a commit changes it.
@Suite("Plan derivation reuse", .serialized)
@MainActor
struct RouterPlanDerivationReuseTests {
    private typealias R = ReuseRoute

    @Test("The memo derives once per equal input and again for a different one")
    func memoDerivesPerInput() {
        let memo = RouterDerivationMemo<Int, String>()
        var derivations = 0
        func derive(_ input: Int) -> String {
            derivations += 1
            return String(input)
        }

        #expect(memo.value(for: 1, deriving: derive) == "1")
        #expect(memo.value(for: 1, deriving: derive) == "1")
        #expect(derivations == 1)
        #expect(memo.value(for: 2, deriving: derive) == "2")
        #expect(derivations == 2)
        memo.record("recorded", for: 3)
        #expect(memo.value(for: 3, deriving: derive) == "recorded")
        #expect(derivations == 2)
    }

    /// Submits `path` as a default-host link whose plan pushes the route, and
    /// counts how often that plan is derived.
    private func submitLink(
        _ path: String, to store: RouterStore<R>, arbiter: RouterDeepLinkArbiter, derivations: TestCell<Int>
    ) throws -> URL {
        let url = try #require(URL(string: "reuse://links.test/\(path)"))
        submitRouterPlanLink(
            R.self, url: url, scope: store.scope(),
            context: RouterDeepLinkContext(arbiter: arbiter, depth: 0),
            source: RouterDeepLinkSource(), handling: nil,
            fallbackPlan: { route, state in
                derivations.value += 1
                return RouterPlan(state: try RouterReducer.reduce(.push(route), from: state))
            }
        )
        return url
    }

    @Test("A link derives its plan once when nothing commits before it runs")
    func linkDerivesOnce() async throws {
        let store = RouterStore<R>()
        let arbiter = RouterDeepLinkArbiter()
        let derivations = TestCell(0)
        let url = try submitLink("first", to: store, arbiter: arbiter, derivations: derivations)

        arbiter.flush(url)
        try await waitUntil("the link committed") { store.revision == 1 }
        #expect(store.state.root == .stack(path: [.first]))
        // Arrival, submission, and execution saw the same state.
        #expect(derivations.value == 1)
    }

    @Test("A link derives its plan again when a commit lands before it runs")
    func linkDerivesAgainAfterCommit() async throws {
        let store = RouterStore<R>()
        let arbiter = RouterDeepLinkArbiter()
        let derivations = TestCell(0)
        let url = try submitLink("first", to: store, arbiter: arbiter, derivations: derivations)

        guard case .applied = await store.perform(.push(.second)) else {
            Issue.record("The intervening push did not apply")
            return
        }
        arbiter.flush(url)
        try await waitUntil("the link committed") { store.revision == 2 }
        // Derived again from the state the push left, so the push survives.
        #expect(store.state.root == .stack(path: [.second, .first]))
        #expect(derivations.value == 2)
    }

    private func makeStore(_ timing: RouterDispatchTiming) throws -> RouterStore<R> {
        var configuration = RouterStoreConfiguration<R>()
        configuration.dispatchTiming = timing
        return try RouterStore<R>(configuration: configuration)
    }

    @Test("A transaction reuses the plan validated at its call while the state is equal", arguments: [
        RouterDispatchTiming.deferred, .immediateWhenIdle,
    ])
    func transactionReusesValidatedPlan(timing: RouterDispatchTiming) async throws {
        let store = try makeStore(timing)
        // A plan these steps would not build, so the outcome shows which ran.
        let validated = RouterValidatedTransaction<R>(
            state: store.state, plan: RouterPlan(state: .rootStack(path: [.third]))
        )

        let outcome = await store.scope().dispatchTransaction([.stack([.first])], validated: validated).value
        guard case .applied = outcome else {
            Issue.record("The transaction did not apply: \(outcome)")
            return
        }
        #expect(store.state.root == .stack(path: [.third]))
    }

    @Test("A transaction derives its plan again when the state differs from its call", arguments: [
        RouterDispatchTiming.deferred, .immediateWhenIdle,
    ])
    func transactionDerivesForChangedState(timing: RouterDispatchTiming) async throws {
        let store = try makeStore(timing)
        let validated = RouterValidatedTransaction<R>(
            state: .rootStack(path: [.second]), plan: RouterPlan(state: .rootStack(path: [.third]))
        )

        let outcome = await store.scope().dispatchTransaction([.stack([.first])], validated: validated).value
        guard case .applied = outcome else {
            Issue.record("The transaction did not apply: \(outcome)")
            return
        }
        #expect(store.state.root == .stack(path: [.first]))
    }

    @Test("A feature plan transforms its node once when nothing commits before it runs")
    func featurePlanTransformsOnce() async throws {
        let store = try RouterStore<R>(initialState: .rootStack(path: [.first]))
        let transforms = TestCell(0)

        let outcome = await store.scope().performFeaturePlan(
            transforming: { _, _ in
                transforms.value += 1
                return .stack(path: [.second])
            },
            context: .init(),
            features: []
        )
        guard case .applied = outcome else {
            Issue.record("The feature plan did not apply: \(outcome)")
            return
        }
        #expect(store.state.root == .stack(path: [.second]))
        // Submission and execution saw the same state.
        #expect(transforms.value == 1)
    }
}
