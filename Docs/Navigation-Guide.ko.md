# InnoRouter 7 내비게이션 상세 가이드

현재 7.0.0의 상세 가이드입니다. [빠른 시작](../README.ko.md)을 먼저 읽으세요. 과거 검증 기록이 이번 변경의 새 검증 결과를 뜻하지는 않습니다.

문맥이 필요한 코드 조각은 서로 독립적인 예제입니다. snapshot 예제의 `AppRoute`는
`Codable`을 준수해야 하며 앱이 `snapshotURL`, `HomeView` 등을 제공합니다.

## 하나의 runtime 모델

```swift skip doc-fragment
let store = AppRoute.makeRouterStore()
let outcome = await store.perform(.push(.detail(id: "42")))
```

7.0에서도 `RouterStore()`와 `AppRoute.makeRouterStore()`는 `try` 없이 사용합니다.
`initialState`, `initialPath`, `configuration`을 전달할 때는 `try`가 필요합니다.
구조·scene catalog·자원 한도를 위반한 초기 입력은 중단이나 자동 잘림 대신 오류로
반환합니다. Store를 주입받는 tab/split host 생성자도 throw하며,
`configuration.hostDescriptor`를 요구합니다. 생성자는 Store를 등록하거나 변경하지
않고 선언을 검증합니다. 기존 stack host 생성자는 nonthrowing을 유지하며 선언이
없거나 맞지 않으면 `validationFailure`와 복구 UI를 제공합니다. [생성 계약](../Docs/7.0.0-store-initialization-contract.md)을 참고하세요.

모든 요청은 `reduce → prepare → commit`을 거칩니다. 정책 거절, 취소, stale
prepare, 잘못된 action은 기존 상태를 바꾸지 않습니다. `.applied`일 때만 완성된
`RouterState` 하나를 대입하고 revision을 한 번 올립니다.

원자적인 stack 변경에는 `goIfNeeded`, `backOrGo`, `replaceTop`을 사용합니다.
짧은 시간에 요청이 몰리는 진입점은 `RouterRequestKey`와 `keepFirst` 또는
`replacePending`을 조합할 수 있으며, 관련 없는 요청의 FIFO 순서는 유지됩니다.
policy가 `deferRequest`를 반환하면 외부 결정을 기다리는 동안 실행 lane을 비우고,
이후 기존 revision을 확인해 재개하거나 현재 상태에 명시적으로 rebase할 수 있습니다.

`go`, `back`, `sheet` 같은 `RouterActions` 메서드는 task를 반환하며, 기본적으로
이후 main-actor turn에 commit합니다. `configuration.dispatchTiming =
.immediateWhenIdle`로 설정하면 호출이 반환되기 전에 commit하므로, 감싸고 있는
`withAnimation`·`withTransaction`이 navigation 변경 자체에 적용됩니다. 즉시 commit은
이번 릴리스에서는 store에 prepare policy와 authorization이 없고(요청에 해당하지 않는
authorization도 포함), 진행 중이거나 앞선 fire-and-forget 호출에서 아직 도착하지 않은
요청이 없으며, `RouterEvent`·요청 observer callback 안에서 호출한 것이 아니고, 호출한
task가 취소되지 않았을 때만 일어납니다. 그 밖의 요청은 비동기 경로를 그대로 타므로 호출
순서와 policy 보장은 달라지지 않습니다. 이후 릴리스에서는 즉시 commit하는 경우가 늘어날
수 있습니다. feature projection을 거친 요청, 그리고 표시된 콘텐츠 안에서 호출한
`dismiss()`와 `setPresentationDetent(_:)`는 항상 비동기 경로를 사용합니다. router
메서드와 `dispatch`·`dispatchRoot`(host의 native binding도 이것을 사용)로 한
fire-and-forget 호출은 호출한 순간부터 셉니다. 앱 코드가 직접 `Task`로 시작한 요청과
host의 deep link 처리·scene lifecycle이 시작한 요청은 store에 도착한 뒤에야 store가 알
수 있으므로, 같은 turn에서 그 뒤에 보낸 즉시 요청이 먼저 commit됩니다. view body 평가
중이 아니라 버튼 action 같은 사용자 상호작용 handler에서 호출하세요.

`router.transaction { ... }`은 요청이 실행되는 시점의 store 상태에 step을 적용하므로,
그보다 먼저 보낸 fire-and-forget 요청 위에 쌓입니다. 잘못된 transaction은 지금처럼
호출 시점에 throw합니다. feature projection을 거친 transaction은 요청이 실행되는
시점의 store 상태에서 그 feature의 subtree에 step을 적용합니다.

tab·split 하위 트리는 `RouterScope`로 관찰하고 요청합니다. scope는 안정적인
projection과 forwarder이며 또 다른 mutable store가 아닙니다.

`@EnvironmentRouterState`는 macro-first 읽기 surface입니다. read-only이며
Observation과 연결된 `RouterStateReader`에서 `path`, `canGoBack`, presentation,
tab selection, badge처럼 화면이 실제로 필요한 값만 읽습니다.

독립 기능 패키지는 자체 route enum만 선언하고 앱 모듈에 의존하지 않습니다. 앱의
조립 지점에서 associated-value case에 `@FeatureRoute`를 붙이면 생성된 매핑이 자식
액션과 상태를 부모 저장소에 연결합니다.

```swift skip doc-fragment
@Router
enum AppRoute {
    @FeatureRoute("account.primary")
    case account(AccountRoute)

    var destination: some View {
        RouterFeatureHost(AppRoute.Feature.account) {
            AccountRoot()
        }
    }
}
```

`AccountRoot` 안에서는 기존 `@EnvironmentRouter(AccountRoute.self)`와
`@EnvironmentRouterState(AccountRoute.self)`를 그대로 사용합니다. 요청은 부모와
같은 policy, queue, transition ID, revision, commit을 사용하며 자식 store를 만들지
않습니다. 한 기능 projection에는 그 기능 route만 있어야 하므로 부모 route가 섞이면
명시적으로 실패합니다. 앱 window와 immersive space 생성·종료 권한은 부모 조립
지점에 남습니다.

생성된 매핑은 `AppRoute.Feature.account`, 구조 메타데이터는
`AppRoute.routerFeatureCatalog`에 있습니다. 중첩 generic router를 포함해 재귀
feature payload에는 부모 route의 `Self`를 사용할 수 있습니다. 연관값이 있는
`routerFeatureCatalog` case는 정상 overload이며, 연관값이 없는 case만 생성
메타데이터와 충돌합니다.

자동 복원은 versioned codec과 앱이 선택한 저장소를 명시적으로 연결합니다.

```swift skip app-lifecycle-fragment
let store = try AppRoute.makeRouterStore(
    configuration: .init(hostDescriptor: .init(
        root: .stack,
        rootDeclarations: [.init(meaning: .declarationID("router.root"))]
    ))
)
let driver = RouterRestorationDriver(
    store: store,
    codec: try RouterSnapshotCodec(
        currentVersion: 1,
        limits: RouterSnapshotLimits(
            maximumEncodedByteCount: 2 * 1_024 * 1_024,
            maximumPayloadByteCount: 1 * 1_024 * 1_024
        )
    ),
    storage: try RouterFileSnapshotStorage(
        fileURL: snapshotURL,
        maximumByteCount: 2 * 1_024 * 1_024
    )
)

RouterHost(store: store) { HomeView() }
    .routerStateRestoration(driver)
```

driver는 일반 policy pipeline으로 복원하고 commit 저장을 coalesce하며 scene이
inactive가 될 때 flush합니다. activation 예약 시점에 관찰과 시작 revision을 확정해
snapshot load 중 들어온 최신 navigation을 덮지 않습니다. driver가 다음에 저장하는
것도 그 최신 상태이므로, 밀려난 snapshot은 대체됩니다.

실행 직후의 작업이 이전 session을 밀어내면 안 된다면 driver가 `lastActivation`을 보고한
뒤에 commit하거나, driver를 `initialRestorePrecedence: .snapshot`으로 만드세요. 이 옵션에서는
activation 시점에 아직 끝나지 않은 앞선 요청이 없으면 driver가 복원 요청이 실행될 때까지(읽기,
디코딩, migration, 검증 전체) store의 실행 lane을 잡습니다. 그 사이의 요청은 `.serialize`에서는
대기하고 `.rejectWhileBusy`에서는 busy로 거절됩니다. 앞선 요청이 남아 있었다면(실행 중이거나,
대기 중이거나, router 메서드·`dispatch`·SwiftUI binding처럼 결과를 기다리지 않는 호출로 만들어져
아직 store에 도달하지 않은 경우) driver는 lane을 잡지 않으며, 그 activation은 기본 방식으로 동작해
앞선 요청이 commit되면 복원은 stale로 거절됩니다. 앱 코드가 직접 만든 `Task` 안의 요청과 host의
deep link 처리·scene lifecycle이 만든 요청은 store에 도달한 뒤부터 셉니다.

대기하던 요청이 어떻게 되는지는 대기가 끝나는 방식에 따라 다릅니다.

- **snapshot이 복원된 경우**(복원이 적용되었거나 상태가 그대로인 경우). 모든 scope가 대체되므로
  view에서 온 요청(router 호출, host의 deep link 처리, SwiftUI navigation binding)은 더 이상 없는
  scope를 대상으로 만든 것이 되어 다른 복원 뒤와 마찬가지로 expired scope로 거절됩니다. 이른 탭이나
  실행 직후의 link는 session을 지우는 대신 거절된 요청으로 끝납니다. store에 직접 보낸 요청은
  scope에 묶이지 않으므로 복원 뒤에 실행되어 복원된 상태를 바꾸거나 대체할 수 있습니다. 기본 plan이
  상태 전체를 대체하는 `handle(_:using:)`의 link 처리도 여기에 해당합니다.
- **복원 요청이 실행되기 전에 activation이 끝난 경우.** snapshot이 없거나 removal이 snapshot을
  버렸거나, driver가 중단되었거나 마지막 attachment가 분리되었거나, activation이 실패한
  경우입니다. activation은
  load나 디코딩이 실패했는데 driver의 `recovery`가 대체 상태를 주지 않거나, snapshot을 tab
  topology에 맞출 수 없거나, 부분 복원 검증기가 실패하거나 `validationTimeout`을 넘기면
  실패합니다. scope가 대체되지 않았으므로 대기하던 요청은 현재 상태에서 실행됩니다.
  `recovery`가 돌려준 대체 상태는 복원된 snapshot처럼 적용되므로 첫 번째 경우에 해당합니다.
- **복원 transition이 defer되거나 거절된 경우.** policy나 authorization이 그렇게 할 수도 있고,
  복원된 상태가 host 계약을 어기거나 resource budget을 넘는 등 store가 적용할 수 없으면 store가
  거절합니다. 대기는 그 결과와 함께 끝나고, 대기하던 요청은 snapshot 이전 상태에서 실행되며 그
  결과가 저장됩니다.

그동안 navigation이 닫히므로 저장소의 load 시간을 제한하고 검증기에는 `validationTimeout`을
주세요.

다른 activation이 아직 진행 중일 때 `activate()`는 `.alreadyActive`를 반환하므로, 이 결과가
복원이 끝났다는 뜻은 아닙니다. 그 activation의 결과나 오류를 받으려면
`settledActivation()`을 await하세요. 진행 중인 activation이 없으면 `lastActivation`을 바로
반환합니다. 이 호출은 activation을 시작하지도, driver를 계속 실행되게 붙잡지도 않습니다.
driver가 멈추거나 마지막 host가 분리되면 대기는 `CancellationError`로 끝납니다. activation이
기다리는 policy, authorization 검사, 부분 복원 validator 안에서는 await하지 마세요.

`removeSnapshot()`은 router 상태를 바꾸지 않고 저장된 snapshot을 지웁니다. 초기 복원이 commit하기
전에 수락된 removal은 그 복원이 읽어 온 snapshot도 버립니다. load가 이미 snapshot을 읽은 뒤라도
마찬가지입니다. router 상태는 그대로이며, 지운 snapshot을 다시 쓰는 저장도 없습니다. activation이
아직 진행 중이면 그 activation은 `.noSnapshot`으로 끝나고, 이미 실행 중인 복원 요청은
`.cancelled`로 거절됩니다. 버린 snapshot의 디코딩, tab topology 맞춤, 검증 실패는 더 이상
activation을 실패시키지 않지만 load 실패는 여전히 실패시킵니다. removal 전에 policy가 복원을
defer했다면 `activate()`는 이미 `.deferred` transition을 담은 `.restored`를 반환했고,
`lastActivation`도 그 결과를 유지합니다. defer된 요청은 재개될 때 `.cancelled`로 거절되므로, 그
결과는 `configuration.onEvent` 같은 `RouterEvent` observer나
`resolveDeferred(_:with:resumeStrategy:)`의 결과에서 확인하세요. 복원이 commit된 뒤에 수락된
removal은 복원된 navigation을 그대로 두고, driver는 이후 commit을 계속 저장합니다. 로그아웃처럼
navigation이 남으면 안 될 때는 navigation 상태도 함께 교체하세요.

중단된 worker와 caller 소유권은 이후 activation을 변경할 수 없습니다. cloud sync는
계속 앱이 선택하는 별도 책임입니다.

이 driver처럼 host 외의 대상이 store를 필요로 하면 기본 host용으로 미리 선언된
store를 만들 수 있습니다. `RouterHost(store:)`에는 `AppRoute.makeRouterHostStore()`(또는
`try AppRoute.makeRouterHostStore(configuration:)`), `RouterTabHost(store:)`에는
`try AppRoute.makeRouterTabHostStore()`를 사용합니다. 복원된 snapshot에 catalog가 더 이상
선언하지 않는 tab이 남아 있을 수 있다면 tab factory에 `orphanPolicy: .preserveDormant`를,
host에도 같은 policy를 주세요. split host에는
`try AppRoute.makeRouterSplitHostStore(sidebarDeclarationID:detailDeclarationID:)` 또는
`try AppRoute.makeRouterThreeColumnSplitHostStore(...)`에 host가 받는 layout과
declaration ID를 그대로 전달합니다.

위 바이트 한도는 앱이 선택한 예시입니다. 파일 저장소는 읽는 동안 크기를 제한하고,
codec은 encoded envelope·decoded payload·각 migration 결과를 별도로 제한합니다.
7.0의 잠정 기본값은 encoded/file 4 MiB, decoded payload 2 MiB, JSON 깊이 128,
token 262,144개입니다. 명시적 nil은 제한을 해제하며 실제 앱 기반 보정은 출시 gate로 남아 있습니다.
7.0으로 이어지는 PR54 변경부터 저장소 한도를 넘은 파일은 codec이 거부한 envelope와 똑같이 driver의
recovery policy로 전달됩니다. 기본값 `.fail`은 activation을 실패시키고 파일을
보존하며, `.use`는 앱이 정한 fallback을 일반 policy를 거쳐 복원하므로 다른 복원과
마찬가지로 activation의 `transition`을 확인해야 합니다.

삭제되었거나 현재 앱에서 유효하지 않은 route가 snapshot에 있을 수 있다면
`restorePartially(from:using:validator:validationTimeout:)`를 사용합니다. decode와
migration 뒤 앱이 각 route를 유지·제거·대체하도록 판단하고, 시작 revision을 기준으로
exact plan 하나만 commit합니다. stack 중간 route가 무효면 의존 suffix만 제거하고
유효한 형제와 현재 scene은 유지합니다. 보고서에는 위치와 앱 소유 사유 코드만 있고
route 값은 없습니다. 기존에 비어 있지 않던 stack의 route가 전부 제거되면 기본적으로
실패합니다. 앱이 `RouterPartialRestorationValidator(fallback:validate:)`에 fallback을
명시한 경우에만 그 route를 한 번 더 검증한 뒤 plan에 넣습니다.

자동 driver도 필수 `validator`, 선택적 `validationTimeout`과 `tabTopology`를 받을 수
있습니다. 동일한 부분 복원 계획을 한 번의 policy transition 전에 수행하고 초기 결과는
`lastPartialRestoration`으로 노출하며, 수락된 정상화 상태만 저장합니다. 이 모드에서는
snapshot recovery fallback을 적용하지 않습니다.

명시적 탭 topology API는 **6.1.0**에 도입되었습니다. 아래 예제는 **7.0**의 host 선언을 사용합니다.

[전체 탭 복원 예제](../Examples/README.md#tab-restoration-700)는 catalog, driver,
host, 파일 저장과 결과 처리를 연결합니다. [복원 가이드](../Sources/InnoRouterUmbrella/InnoRouter.docc/Articles/Restoring-Tab-Navigation.md)에서
탭 식별자, schema migration, recovery의 적용 범위를 확인할 수 있습니다.

복원은 앱이 보정을 요청하지 않으면 exact입니다. host descriptor를 설정한 Store는
현재 탭이 빠진 snapshot을 빈 가짜 scope로 렌더링하지 않고 commit 전에 거절합니다.
지금 앱이 렌더링하는 탭을 추가하려면 topology를 명시합니다.

```swift skip app-lifecycle-fragment
let topology = try RouterTabRestorationTopology(of: AppRoute.self)

try await store.restore(from: data, using: codec, tabTopology: topology)
```

snapshot에 있는 scope는 path·presentation·badge를 그대로 유지합니다. 없는 scope는 빈
상태로 만들며 route나 badge를 임의로 만들어 넣지 않습니다. topology에 없는 branch는
현재 scope 뒤에 orphan으로 보존해 이후 catalog가 다시 도달할 수 있게 합니다. 이런
store는 `RouterTabHost(store:catalog:orphanPolicy: .preserveDormant)`로 렌더링하고,
Store의 `configuration.hostDescriptor`에도
`catalog.hostDescriptor(orphanPolicy: .preserveDormant)`를
설정해야 합니다. Store와 renderer의 선언은 같아야 합니다. topology에 없는 selection은 첫 번째 scope로 대체됩니다. 같은 parameter가
`restorePartially`에도 있으며, 이 경로에서는 보정이 검증보다 먼저 실행되어 앱이 실제로
적용될 후보를 그대로 검증합니다. `RouterRestorationDriver.init`에도 있으며 topology는
해당 driver의 생명주기에 속합니다. `RouterSnapshotRecoveryPolicy.use`가 반환한 상태는
앱이 정한 최종 답이므로 보정하지 않습니다.

탭 보정 복원은 시작 revision을 캡처하므로 디코딩 중 새 이동이 commit되면 stale로
거절합니다. 공개 보정 함수는 입력 상태를 검증하고 현재 탭의 node가 stack이 아니면
실패합니다. 부분 복원의 `report.topologyChanges`에는 추가된 scope, 순서, selection
변경을 payload 없이 기록합니다. 보고서는 후보에 대한 설명이며 실제 적용 여부는
`transition`으로 확인합니다. 6.1 이전 보고서는 구조 변경이 없는 값으로 디코딩됩니다.

## tab과 split

tab root에만 `@TabItem`을 붙이고, 일반 destination case를 같은 enum에 둡니다.

```swift skip doc-fragment
@Router
enum AppRoute {
    @TabItem("홈", systemImage: "house")
    case home

    @TabItem("설정", systemImage: "gear", id: "settings")
    case preferences

    case detail(id: String)

    var destination: some View { /* exhaustive switch */ }
}

let tabHost = try RouterTabHost(AppRoute.self, initial: .home)
```

입력이 있는 host는 오류를 처리할 수 있는 초기 설정 단계에서 만듭니다.
SwiftUI `body`는 nonthrowing으로 유지합니다. tab·split host는 전체 topology를
보존하고 잘못되거나 한도를 넘은 초기 입력을 오류로 반환합니다.
7.1.0부터 `RouterTabHost(AppRoute.self)`는 선언된 tab으로 `try` 없이 tab host를 만들므로
`body`에 바로 쓸 수 있습니다. catalog는 매크로가 이미 검증했고, 손으로 쓴 잘못된 catalog는
복구 화면과 `validationFailure`로 보고됩니다. enum 안에서 SwiftUI의 tab content는
`SwiftUI.Tab`으로 쓰세요. 이름만 쓰면 생성된 `AppRoute.Tab`을 뜻합니다(경고
`InnoRouterMacro.W013`).

`id:`를 생략하면 case 이름이 저장되는 scope ID입니다. tab case 이름을 바꾸기 전에
명시 ID를 추가하면 저장된 branch를 계속 찾을 수 있습니다. 이 ID는 tab scope만
안정화하므로 저장된 path 안의 Codable route case를 바꾸면 별도 snapshot migration이
필요합니다. 모든 탭의 실제 ID는 고유해야 합니다. `@TabItem`은 선택 상태 system
image와 native search tab role도 선언할 수 있습니다.

`RouterSplitHost`는 sidebar와 detail의 독립 history를, `RouterThreeColumnSplitHost`는
content까지 포함한 세 개의 독립 history를 유지합니다. visibility와 compact column
선호도는 `RouterSplitState`에 들어가며 같은 system-origin pipeline으로 동기화됩니다.
사용자 정의 column ID는 throwing `RouterTwoColumnSplitLayout` 또는
`RouterThreeColumnSplitLayout`으로 구성하므로, 중복·빈 값·존재하지 않는 column
topology는 host를 만들기 전에 거절됩니다. 임의의 column closure에는 안정적인
`sidebarDeclarationID`, `detailDeclarationID`를 지정하고, 3열이면
`contentDeclarationID`도 지정합니다. 외부 Store의 descriptor는
`layout.hostRootDeclarations(for:...)`에 같은 ID를 전달하거나, 같은 layout과 ID로
선언까지 마친 Store를 `makeRouterSplitHostStore(...)` 또는
`makeRouterThreeColumnSplitHostStore(...)`로 만듭니다. 라벨·번역·스타일
변경만으로 의미 ID를 바꾸지 않습니다. split host의 생성자는 모두 렌더링할 수 없는
Store에 대해 throw합니다. 마운트된 뒤 Store 소유자가 선언을 교체하면 host는 복구 UI를
그리고 그 원인을 `validationFailure`로 알립니다.

외부 tab Store는 `catalog.hostDescriptor()`로 구성합니다. 이 선언은 shape와
각 scope의 root Route 값을 함께 고정합니다. 같은 tab ID에 다른 root Route를
연결하려면 Store 소유자가 `replaceHost(with:descriptor:context:)`로 전체 상태와
선언을 원자적으로 교체한 뒤 일치하는 renderer를 만들어야 합니다. shape만 있는
선언으로는 native tab catalog를 렌더링할 수 없습니다.

기본 `RouterHost`와 bridge의 외부 Store descriptor는 root에
`.declarationID("router.root")`를 선언합니다. 앱에서 다른 의미 ID를 사용한다면
host 또는 bridge의 `rootDeclarationID`에도 같은 값을 전달합니다. 기존
nonthrowing API는 유지되며 불일치는 `validationFailure`와 복구 UI로 알립니다.

## 명시적인 플랫폼 adaptation

`RouterPlatformCapabilities.current`는 현재 Apple 플랫폼이 실제로 제공하는 router
기능의 공개 계약입니다. 요청한 presentation style이나 option을 native UI로 그대로
표현할 수 없으면 host도 같은 계약으로 fallback을 결정합니다. 이때 조용히 동작을
바꾸지 않고 중복 제거된 `RouterEvent.platformAdapted`를 내보내며, 선택형 Inspector는
payload를 노출하지 않는 설명을 기록합니다. CI는 iPhone, iPad, Apple TV, Apple Watch,
Apple Vision simulator에서 이 계약을 실행하고 macOS package suite는 native process로
검증합니다.

## deep link와 exact plan

`@DeepLink`는 literal origin allowlist를 사용하는 fail-closed parser를 생성합니다.
`RouterLinkPipeline`은 단일 route나 전체 matcher 결과를 `RouterPlan`으로 만들며,
transaction과 복원도 같은 plan을 사용합니다. 인증 대기는 부분 이동 없이 정확한
plan 전체를 보관합니다. `RouterPendingLinkSlot`은 교체·취소·재개를 명시적으로
다루며, 재개가 정책에서 거절되면 기본적으로 pending 값을 유지합니다.
프로세스 종료 뒤에도 이어야 한다면 `RouterPendingLinkPersistenceDriver`가 앱이 고른
저장소에 versioned 값을 저장합니다. 느린 복원은 더 최신 in-memory link를 덮지 않습니다.

origin은 ASCII 대소문자만 접은 뒤 byte 단위로 정확히 비교합니다. 따라서 Unicode
대소문자 변환이나 정규화를 거쳐야 허용 값과 같아지는 percent-encoding host는
거절합니다. 비교하는 host는 `URL`이 보고하는 값입니다. percent-encoding host는 디코딩만
하지만, 비ASCII 문자를 그대로 쓴 host는 이름 해석처럼 IDNA 변환을 먼저 거치므로 그대로 쓴
Kelvin 기호는 `k`로 도착합니다. user·password component는 해석할 수 없는 형태를 포함해 모두 거절합니다.
port 없이 구분자만 쓴 형태(`host:`)와 IPv6 주소가 아닌 host를 대괄호로 감싼 형태도 거절합니다. `URL`은
둘 다 일반 host처럼 보고하기 때문입니다.
올바른 UTF-8이 아닌 percent-encoding은 값으로 받아들이지 않습니다. pattern이 읽는
path segment라면 어떤 것과도 일치하지 않고, query 값이라면 `String`을 포함한 모든
type에서 잘못된 값이므로 그 값을 읽는 생성 route는 해석되지 않습니다. route가 읽지
않는 query item과 마지막 wildcard가 삼키는 segment는 일치 여부를 좌우하지 않습니다.
직접 작성한 mapping에서는 typed `firstValue(forName:as:)`가 그런 값을 거절하고, type을
지정하지 않는 accessor는 빈 문자열로 보고합니다. path literal과 query 이름은 정규 등가가
아니라 Unicode scalar로 비교합니다. Kelvin 기호로 쓴 `/%E2%84%AAiosk`는 literal `/Kiosk`와
일치하지 않고, 정규 합성형(NFC)이 아닌 query 이름은 디코딩할 수 없는 이름처럼 처리되어 닮은
이름으로 읽히지 않습니다.

`linkHandling`이 없는 host는 해석한 link를 일반 store 요청 하나로 적용합니다.
`RouterHost`는 route를 root 바로 위에 표시하며 기존 stack과 그 위에 표시된 화면을
대체하고, `RouterTabHost`는 tab root를 선택하거나 선택된 tab에 push하며,
`RouterSplitHost`는 detail column에 push합니다. exact plan은 요청이 실행되는 시점의 store 상태에서 만들기 때문에
URL 도착과 실행 사이에 들어온 commit을 오래된 plan으로 되돌리지 않습니다. `RouterTabHost`와
`RouterSplitHost`는 그 commit 위에 적용하고, `RouterHost`는 여전히 stack을 대체하므로 열린
window처럼 stack 밖에 있는 것만 유지됩니다. host가 적용할 수 없는 link(예:
sheet가 stack을 덮은 상태의 push)는 URL이 도착한 시점에 적용할 수 있는 다른 host에
양보합니다. 어떤 host도 적용할 수 없을 때도 요청은 제출되고 실행 시점에 결정됩니다. 그사이
commit으로 link를 적용할 수 있게 되었으면 적용되고, 그렇지 않으면 조용히 사라지지 않고
거절된 요청으로 끝납니다. `configuration.onEvent` 같은 `RouterEvent` observer는 이 거절을
`.deepLink` source로 받고, host는 그 종류를 log에 남깁니다. event를 관찰하지 않는 앱에서는
log에서만 확인할 수 있습니다. 여러 host가 같은 URL을 적용할 수 있으면 가장 바깥 host가
처리합니다. host는 URL 도착 시점에 정해지므로, 요청이 실행되기 전에 적용할 수 없게 된
host는 link를 다른 host에 넘기지 않고 거절합니다.

`@Router`에 `inspectorCatalog: true`를 지정하면 실제 resolver와 같은 우선순위로
payload 없는 `DeepLinkRouteCatalog`를 생성합니다. `explainDeepLink(_:)`는 인증이나
navigation을 실행하지 않고 origin 거절, path 불일치, parameter 변환 실패를 구분합니다.
catalog 항목에는 안정적인 ID, 선언 namespace, feature path, parameter schema가 있습니다.
parameter 순수성은 실제 metatype으로 판별하므로 표준 타입 이름을 가린 custom 타입은
읽기 전용 분석에서 실행하지 않습니다. feature route URL은 자식 선언의 origin을,
부모 직접 route URL은 부모 origin을 각각 유지합니다.
`RouterInspectorDeepLinkView(store:)`는 순수 reducer로 payload 없는 구조 diff를 먼저
보여주며, 별도 실행 버튼을 눌렀을 때만 URL을 resolve해 일반 store policy queue로 보냅니다.

## 제한형 이동 이력

앱 수준의 뒤로·앞으로·이름 있는 checkpoint가 필요한 곳에만 `RouterHistory`를
연결합니다. stack path, tab/split 선택, 현재 존재하는 scene 내부 이동만 기록합니다.
일반 policy와 exact plan을 거쳐 applied 또는 unchanged일 때만 cursor가 이동하며,
뒤로 간 후 새 이동이 성공하면 forward 기록을 제거합니다. badge와 열린 presentation은
보존하고 modal 아래 path 변경은 거절하며 과거 scene을 열거나 현재 scene을 닫지
않습니다. commit은 동기적으로 관찰하고 deferred 이동과 거절을 구분합니다. 계정·문서
경계의 `reset(sessionKey:)` 또는 `stop()`은 대기 중이던 이전 이동과 승인을 무효화합니다.
필요하면 snapshot 복원과 같은 부분 복원 validator를 history에도 지정할 수 있습니다.

## 값을 반환하는 presentation

```swift skip doc-fragment
@Router
enum AppRoute {
    @PresentationResult(Bool.self)
    case settings
    // destination...
}

let request = AppRoute.Presentation.settings
switch await router.present(request) {
case .value(let saved): print(saved)
case .dismissed: break
case .cancelled: break
case .rejected(let reason): print(reason)
}

// 표시된 destination 내부
try await router.finishPresentation(request, returning: true)
```

생성된 request가 표시와 완료 양쪽의 결과 타입을 컴파일 시점에 검사합니다.
presentation UUID와 하나의 완료 요청이 예약 값을 소유하므로 오래된 완료가 교체된
presentation을 닫지 못합니다. deferred presentation을 재개하는 동안에도 취소가
계속 적용되므로 취소에 협조하지 않는 policy가 늦게 반환해도 commit되지 않습니다.
사용자 dismiss, 호출자 취소,
route/result mismatch, 정책 거절을 구분합니다. sheet, cover, popover는 snapshot에
보존되는 detent, drag indicator, compact adaptation, dismiss 옵션을 공유합니다.

## scene, 시스템 진입점, 기존 앱 연결

parameterless route case에 `@Scene(.window)` 또는 `@Scene(.immersiveSpace)`를 붙이고,
SwiftUI scene 선언 옆에 `RouterSceneDriver`를 한 번 설치합니다. 일반 window는
`WindowGroup(id:for: UUID.self)`로 선언해 `RouterWindow.id` 하나가 정확한 native
window 인스턴스 하나를 열고 닫게 합니다. scene content에
`routerWindowLifecycle(_:store:)` 또는 `routerImmersiveSpaceLifecycle(_:store:)`를
붙이면 사용자 dismiss가 같은 store에 반영되고 정책 거절 시 native scene을 복구합니다.
App Intent와 Handoff는
`RouterOpenURLIntentBuilder`, `routerHandoff`, `continueRouterHandoff`를 통해 동일한
canonical URL/plan 계약을 사용합니다. Handoff는 시스템 제약에 맞춰 HTTP(S)
universal link만 받습니다. 기존 UIKit/AppKit 앱은 `RouterUIKitBridge` 또는
`RouterAppKitBridge`로 동일 store를 host하며 두 번째 stack을 만들지 않습니다.
`RouterShortcutCatalog`는 앱이 소유한 App Intent와 stable route ID를 공유하고,
`RouterObservability`는 payload 없는 OSLog/metrics hook을 제공합니다. 실제 분석
수집·전송은 framework가 수행하지 않습니다.

각 window와 immersive space는 application state 안에서 독립적인 recursive node를
소유합니다. macro가 생성한 `AppRoute.Scene` catalog는 window/immersive 요청 타입을
구분하고, `RouterWindowHost`와 `RouterImmersiveSpaceHost`가 정확한 scene-local
history를 렌더링합니다.

visionOS에서는 `RouterImmersiveSpaceScene(id:store:)`를 driver 옆에 선언하면
native appearance가 실제 open 시도의 opaque 값을 전달합니다. 실패 repair가 이미
commit된 뒤라도 같은 시도의 appearance만 새 authorization·policy 검사를 거쳐
복원할 수 있습니다. 복원은 새 revision과 scope를 발급하고 만료된 scope를 되살리지
않습니다. 기존 id-only scene은 기존 동작을 유지하며 귀속되지 않은 callback으로
만료된 scene을 복원하지 않습니다. wrapper ID는 앱 scene graph에서 Store·ID마다
하나씩 안정적으로 선언해야 합니다. 조건부 선언 제거는 모델링하지 않습니다.

## 적합한 surface 고르기

| 필요 | 7.0 surface |
| --- | --- |
| local stack과 presentation | `@Router` + `RouterHost` |
| 독립 branch history를 가진 tab | `@Router` + `@TabItem` + `RouterTabHost` |
| 2열 또는 3열 구성 | `RouterSplitHost` / `RouterThreeColumnSplitHost` |
| 외부 권한 또는 async 정책 | `RouterStore` + `RouterStoreConfiguration` |
| idempotent 또는 coalesced 요청 | 원자적 environment action + `RouterRequestKey` |
| 외부 승인이 필요한 transition | `RouterPolicyDecision.deferRequest` |
| 반응형 read-only UI 상태 | `@EnvironmentRouterState` |
| URL에서 완전한 목표 상태 생성 | `RouterLinkPipeline` + `RouterPlan` |
| 인증 대기 URL 재개 | `RouterPendingLinkSlot` |
| 인증 continuation 영속화 | `RouterPendingLinkPersistenceDriver` |
| versioned 자동 복원 | `RouterRestorationDriver` + 앱 선택 저장소 |
| host 없는 transition 테스트 | `InnoRouterTesting.RouterTestStore` |
| window와 immersive scene | `@Scene` + `RouterSceneDriver` |
| App Intent 또는 Handoff | `RouterOpenURLIntentBuilder` / `continueRouterHandoff` |
| shortcut route catalog | `RouterShortcutCatalog` |
| payload-safe 로컬 진단 | `RouterObservability` |
| UIKit 또는 AppKit 점진 도입 | `RouterUIKitBridge` / `RouterAppKitBridge` |
| 상태 트리, diff, 안전한 replay | `InnoRouterInspector` |

## 개발 도구

`RouterTestStore`는 production reducer와 policy를 그대로 실행하고 transition context,
exact plan, snapshot/restore까지 검증합니다. `RouterInspectorRecorder`는 검색 가능한
bounded timeline, 상태 트리, 구조 diff, JSON import/export, 단계 이동, session 비교,
bookmark, correlated timing, 임의 A/B 비교, rejection breakpoint, 순수 reducer replay
preview를 제공합니다. native 화면은 JSON snapshot과 버전이 있는 진단 번들을 가져오고,
framework/platform 정보가 포함된 번들을 내보냅니다. 앱이 `InnoRouterTesting`도
가져오면 `RouterInspectorScenarioController.routerScenario(store:)`로 기록 시작·진행률·
중지·완전성·원본 가져오기/내보내기를 명시적으로 연결할 수 있습니다. replay는 live store를 변경하지 않으며 route payload는 기본적으로 노출하지
않습니다. 시나리오 실패는 decoder나 앱 오류 원문 대신 payload 없는 종류로 표시하고,
가져오기 실패 뒤에는 이전 raw fixture를 내보낼 수 없게 제거합니다.

Inspector의 조작 버튼, 접근성 레이블, 일반 상태·실패 안내는 영어와 한국어·일본어·
중국어 간체/번체·스페인어·프랑스어·독일어·이탈리아어·브라질 포르투갈어·러시아어·
아랍어·힌디어·인도네시아어·베트남어·태국어로 제공합니다. 화면을 다시 만들지 않아도
SwiftUI locale 변경을 반영하며, 미지원 언어는 영어로 표시합니다. 진단 식별자와
앱이 제공한 내용은 번역하지 않습니다. 언어 지정 방법, 의미 검토 기준, 검증 범위는
[Inspector 다국어 안내](../Docs/inspector-localization.md)를 참고하세요.

`RouterActionSequence`는 액션마다 transition context를 저장하고 `RouterTestStore`로
순서대로 재생합니다. 원래 initial state와 dependency를 제공하면 출처와 요청 메타데이터에
따른 policy 동작을 검증할 수 있습니다. 이 fixture에는 앱 payload가 포함되므로 공유 전에
확인해야 합니다. `RouterObservability.signposts`는 payload 없이 Instruments 전환 구간을
기록하고 adapter 수명이 끝날 때 진행 중인 구간도 닫습니다.

`RouterScenarioRecorder`는 reduction 전 거절과 unchanged를 포함해 요청·시작·terminal
경계를 같은 actor에서 동기적으로 기록하므로 완료 직후 stop해도 기록을 놓치지
않습니다. fixture v9은 route schema, 실행 환경, 의존성/효과 capability, 시작 revision,
요청별 상대 revision precondition과 cancellation origin, 논리 요청별
submit/wait/cancel/terminal, 가상 시간 이동, 명시적 deferral 결정을 저장합니다.
history 탐색은 queue 대기나 반복된 deferral rebase 뒤에도 원래 stale-state 조건을
유지하며 production의 탐색 전용 merge를 통해 replay됩니다. v9의 bounded fixture codec은 alert/dialog 표시 descriptor도 전송하지만
실행 중인 typed result 권한은 복원하지 않습니다. 탐색 전용 v8 fixture는 계속 읽을 수 있고,
v8 이전 및 알 수 없는 미래 버전은 거절합니다.
첫 요청 전에 metadata와 전체 initial state 호환성을 검사하고 캡처 deferral
ID를 새 실행 ID에 매핑합니다. 실패나 취소가 반환되기 전에 replay가 소유한 요청과
deferral만 취소하고 terminal을 회수합니다. deferral은 recorder의
`resolveDeferred`를 통해 결정해야 하며, 누락된 제어 사건·용량 초과·미종료 요청은
통과 가능한 자료로 추측하지 않고 불완전 fixture로 표시됩니다.
관찰 결과와 `RouterScenarioExpectation`은 분리되어 있어 개발자가 각 기대
state·revision·terminal 결과를 채우기 전에는 테스트 소스를 만들 수 없습니다.
완료된 자료는 `RouterScenarioSourceGenerator.generateFiles`가 별도 JSON fixture와
Swift Testing 소스를 만들며, `RouterScenarioRunner`, 실제
`RouterTestStore`, 상대 revision, 앱이 제공한 policy factory를 사용하는 Swift Testing
코드로 생성합니다. 겹친 busy/queue 결과, 취소, timeout과 승인은 순차 send로
평탄화하지 않고 기록한 제어 사건 순서대로 재현합니다. 기본 Inspector 공유에는 판정과
선언된 route pattern만 포함되고 원본 URL/fixture는 별도 명시적 내보내기 동작이 필요합니다.
