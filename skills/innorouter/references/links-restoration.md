# Links, persistence and migration

Declare explicit scheme/host allowlists on `@Router` and route patterns with
`@DeepLink("/products/:id")`. `AppRoute.resolveDeepLink(url)` returns a route or
nil; foreign origins and malformed input must stay rejected. Use generated URL
rendering/resolution and `RouterLinkPipeline` for canonical plan/auth decisions.
Test an accepted URL beside foreign-origin and invalid-input controls. Application
authentication effects belong outside routing policies; pending links retain the
complete plan and must be revalidated after the session changes.

7.1 admission is stricter. Generated `@Router` resolvers and `.allowlisted`
pipelines match origins byte for byte after ASCII case folding and reject user
information in any form; `.trustedInProcess` skips these checks and suits only
URLs the process builds itself. Percent-encoding that is not valid UTF-8 is never
a typed value. A host without `linkHandling` derives a link's plan when its
request runs. A link that resolves to a route but that no host can apply on
arrival is decided then too and, if still inapplicable, ends as a rejected request
that `RouterEvent` observers see with the `.deepLink` source. A URL that resolves
to no route submits no request and produces no `RouterEvent`; a `linkHandling`
host reports it only to its own `onEvent`.

For exact state, copy `RouterStateDraft(existingState)`, change the draft and call
`try draft.build(resourceBudget:)`. Submit `RouterPlan(state:)` through the owning
Store. Valid construction does not authorize execution or bypass its frozen host.
Restore and explicit subtree replacement retire affected scope execution lifetimes,
even when a replacement reuses IDs or has an equal state value.

Choose the persisted contract deliberately: `RouterSnapshotCodec<Route>` supports
Codable routes; `RouterGraphSnapshotCodec` supports stable route keys/versioned
payloads. Both use explicit schema/migration and resource rules. `RouterRestorationDriver`
coordinates app-selected storage and normal policies. Restore errors, typed storage
rejections and transition rejection are separate results. Partial-validation mode
does not use snapshot recovery fallback. Never describe a decoded plan as applied
until the actual transition is accepted.

By default navigation committed while the initial snapshot loads wins, and the
snapshot is rejected as stale. 7.1's `initialRestorePrecedence: .snapshot` runs the
restore first unless a request was already pending at activation; view requests
held meanwhile are rejected once the snapshot is restored. A second `activate()`
returns `.alreadyActive`; await `settledActivation()` (7.1) for the activation in
progress, never from a policy, authorization check or partial-restoration validator.

New tab catalogs require `RouterTabRestorationTopology` before admission. A retired
branch kept with `.preserveDormant` retains state but cannot become a selected
renderer. Ordinary restoration preserves the configured declaration. Intentional
topology/root meaning replacement uses `replaceHost` with a complete matching plan
and descriptor, then a matching renderer. Rejection preserves state and declaration.

Alerts and confirmation dialogs are transient. Snapshot and pending-link codecs
reject them by default before app route encoding. `transientPresentations: .omit`
is an explicit encode-only projection; it leaves live state/results untouched.
Decode, migration admission and restoration must not recreate transient waiters.
Bare Codable is not a persistence workaround. Bounded scenario fixture transport
in `InnoRouterTesting` is separate and cannot import live result authority.

For 6→7 migration, audit: external state writes → drafts; input-bearing setup →
throwing setup; independent host shape and root meanings; finite resource admission;
retired scopes/results; explicit authorization generation/catalog contracts;
transient persistence. For 5.x start from the 6 migration and then 7. Do not migrate
an existing stable consumer solely because this skill knows a newer release.

Native windows and immersive spaces need matching app scene declarations and
stable Store/scene identities. `RouterImmersiveSpaceScene(id:store:)` carries bound
activation identity; an old ID-only callback cannot recover expired authority.
Desktop consumer tests are not native visionOS/iOS lifecycle evidence.

Read the actual patch's guides when implementing advanced behavior. Release baseline:
[7.0 migration](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Migrating-To-InnoRouter-7.md),
[tab restoration](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Restoring-Tab-Navigation.md),
[5.x migration](https://github.com/InnoSquadCorp/InnoRouter/blob/27f39be5502b7db49da5db1ff147f4f2202ef98b/Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Migrating-To-InnoRouter-6.md).
