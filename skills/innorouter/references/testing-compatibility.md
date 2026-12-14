# Testing and version boundaries

Add the optional `InnoRouterTesting` product to test targets. `RouterTestStore`
runs production transitions and captures lifecycle events synchronously. An empty
harness is nonthrowing; supplied initial state/configuration uses `try`.

```swift
let test = RouterTestStore<AppRoute>()
_ = await test.send(.push(.product(id: "42")))
test.receiveStarted()
test.receiveCommitted { state, revision in
    state == .rootStack(path: [.product(id: "42")]) && revision == 1
}
await test.finish()
```

Assert all lifecycle events in order, including policy preparation or rejection
when relevant, complete state and revision, and finish with no unresolved requests,
deferrals/timers/waiters. `finish()` reports pending work; it is not permission to
ignore it. For suspended work use `start`, lifecycle barriers and `RouterTestRuntime`
manual clock. Wait for timer registration before advancing time. Do not broadly
skip events or use wall-clock sleeps to make assertions pass.

Run the self-contained example with an external scratch directory:

```bash
python3 scripts/validate_consumer.py --scratch-path /tmp/innorouter-skill-validation
```

The script copies the fixture and verifies its exact remote pins, active graph,
workspace state, checkout SHAs/cleanliness and SwiftSyntax prebuilt, then uses
`swift test --jobs 2 --no-parallel` with strict concurrency and warnings as errors.
Keep separate scratch paths for concurrent builds. The source repository requires
`--no-parallel`: synchronous restoration storage doubles can starve concurrent suites.

The fixture pins published **7.1.0** at **27f39be5502b7db49da5db1ff147f4f2202ef98b**.
It requires Swift tools 6.3+, Apple platform floors iOS/tvOS 18, macOS 15,
watchOS 11 and visionOS 2. The package admits SwiftSyntax `>=603.0.2 <605.0.0`;
the fixture uses 604.0.0. Compatible declared ranges do not prove a combined app graph.

Support is **stable 7.1.x only** (`>=7.1.0 <7.2.0`), excluding prereleases.
The 7.1.0 tag and GitHub Release were verified independently, and the exact-tag
consumer was tested. This does not qualify every patch. For another 7.1.x patch,
verify its actual tag/commit, inspect release notes and manifest/API differences,
and test the consumer while retaining its selected patch. 7.2+ requires a
separate review. A 7.0.x consumer is outside this range: keep its patch, do not
use 7.1 additions such as the host-store factories, `RouterTabHost(AppRoute.self)`,
`dispatchTiming` or `initialRestorePrecedence`, and see the skill as tagged
`7.0.1`, which covered 7.0.x. The validator checks the baseline tag identity before
and after testing so a moved tag cannot silently replace the reviewed release.

Use the [support record](support.json) and the consumer's actual lock together.
Migration execution, optional feature/split composition, native UI/scene behavior,
Inspector, alternate toolchains and release preflight need their own evidence.
Release [testing API](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Sources/InnoRouterTesting/RouterTestStore.swift)
and [release guide](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/RELEASING.md)
remain the detailed references.
