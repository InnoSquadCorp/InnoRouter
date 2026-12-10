import XCTest

/// Native interactions against the macro-first Router 7 sample, not an app pilot.
@MainActor
final class Router7HostUITests: XCTestCase {
    func testNestedModalTypedResultsAndReentry() {
        let app = launch()
        tap("host.open-outer", app)
        label("host.modal-title", "Outer modal", app)
        tap("host.open-inner", app)
        label("host.modal-title", "Inner modal", app)
        tap("host.finish", app)
        label("host.modal-title", "Outer modal", app)
        label("host.inner-result", "Inner value true", app)
        tap("host.finish", app)
        label("host.outer-result", "Outer value true", app)
        tap("host.open-outer", app)
        label("host.modal-title", "Outer modal", app)
        tap("host.close", app)
        label("host.outer-result", "Outer dismissed", app)
        capture(app, "nested-completed-and-reentered")
    }

    func testNativeAlertAndDialogInsideRecursiveChild() {
        let app = launch()
        tap("host.open-outer", app)
        tap("host.open-inner", app)
        tap("inner.alert", app)
        XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
        capture(app, "recursive-alert")
        tapAlertAction("Accept alert", app)
        label("inner.transient-result", "Alert value true", app)
        tap("inner.dialog", app)
        XCTAssertTrue(app.buttons["Accept dialog"].waitForExistence(timeout: 5))
        capture(app, "recursive-dialog")
        tapAlertAction("Accept dialog", app)
        label("inner.transient-result", "Dialog value true", app)
        tap("inner.alert", app)
        tapAlertAction("Cancel alert", app)
        label("inner.transient-result", "Alert value false", app)
        tap("host.close", app)
        label("host.inner-result", "Inner dismissed", app)
        tap("host.close", app)
        label("host.outer-result", "Outer dismissed", app)
    }

    func testNativeRootAlert() {
        let app = launch()
        tap("host.alert", app)
        XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
        capture(app, "root-alert")
        tapAlertAction("Accept alert", app)
        label("host.transient-result", "Alert value true", app)
    }

    func testNativeRootDialog() {
        let app = launch()
        tap("host.dialog", app)
        XCTAssertTrue(app.buttons["Accept dialog"].waitForExistence(timeout: 5))
        capture(app, "root-dialog")
        tapAlertAction("Accept dialog", app)
        label("host.transient-result", "Dialog value true", app)
    }

    func testClosedModalCallbackCannotDismissReenteredModal() {
        let app = launch()
        tap("host.open-outer", app)
        tap("host.capture-modal", app)
        label("host.modal-status", "Modal captured", app)
        tap("host.close", app)
        label("host.outer-result", "Outer dismissed", app)
        tap("host.open-outer", app)
        tap("host.old-modal", app)
        label("host.modal-status", "Old callback: rejected; unchanged true", app)
        label("host.modal-title", "Outer modal", app)
        capture(app, "stale-modal-callback-rejected")
        tap("host.finish", app)
        label("host.outer-result", "Outer value true", app)
    }

    func testCancelWaiterAndReenter() {
        let app = launch()
        tap("host.open-outer", app)
        tap("host.cancel-waiter", app)
        label("host.outer-result", "Outer cancelled", app)
        tap("host.open-outer", app)
        label("host.modal-title", "Outer modal", app)
        tap("host.finish", app)
        label("host.outer-result", "Outer value true", app)
        capture(app, "cancelled-and-reentered")
    }

    func testNativeTabsSplitReplacementAndStaleScope() {
        let app = launch()
        tapTab("Settings", app)
        label("host.root", "Settings root", app)
        tap("host.open-detail", app)
        label("host.detail", "Detail Settings root", app)
        tapTab("Home", app)
        label("host.root", "Home root", app)
        tapTab("Settings", app)
        label("host.detail", "Detail Settings root", app)
        tap("host.back-root", app)
        tap("host.capture-scope", app)
        label("host.status", "Scope captured", app)
        tap("host.split", app)
        label("host.status", "Replace split: applied", app)
        label("host.root", "Split detail root", app)
        XCTAssertTrue(app.staticTexts["host.sidebar"].waitForExistence(timeout: 5))
        tap("host.old-scope", app)
        label("host.status", "Old scope: rejected; unchanged true", app)
        tap("host.open-detail", app)
        label("host.detail", "Detail Split detail root", app)
        tap("host.sidebar-detail", app)
        XCTAssertTrue(app.staticTexts.matching(identifier: "host.detail").matching(NSPredicate(format: "label == %@", "Detail Sidebar")).firstMatch.waitForExistence(timeout: 5))
        capture(app, "split-independent-stacks")
        tap("host.tabs", app)
        label("host.root", "Home root", app)
        capture(app, "tabs-reentered")
    }

    func testSnapshotRestoresSelectionAndPathsAfterRelaunch() {
        let app = launch()
        tap("host.open-detail", app)
        label("host.detail", "Detail Home root", app)
        tapTab("Settings", app)
        tap("host.open-detail", app)
        label("host.detail", "Detail Settings root", app)
        tap("host.save", app)
        label("host.status", "Snapshot saved", app)
        capture(app, "snapshot-saved")
        app.terminate()
        app.launch()
        label("host.root", "Home root", app)
        tap("host.restore", app)
        label("host.status", "Snapshot restored: applied", app)
        label("host.detail", "Detail Settings root", app)
        tapTab("Home", app)
        label("host.detail", "Detail Home root", app)
        capture(app, "snapshot-restored-after-process-relaunch")
    }

    func testRejectedNativeSelectionReappearsAndCanBeAccepted() {
        let app = launch()
        tap("host.reject-next", app)
        tap("host.alert", app)
        tapAlertAction("Accept alert", app)
        backgroundLabel("host.policy", "Selections 1 · rejected", app)
        XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
        capture(app, "alert-selection-rejected-and-redisplayed")
        tapAlertAction("Accept alert", app)
        label("host.transient-result", "Alert value true", app)
        label("host.policy", "Selections 2 · allowed", app)
    }

    func testDeferredNativeSelectionAllow() { deferredSelection("allow") }
    func testDeferredNativeSelectionReject() { deferredSelection("reject") }
    func testDeferredNativeSelectionCancel() { deferredSelection("cancel") }

    func testNativeTransientCapturedCallbackDuplicateStaleAndRemoval() {
        let app = launch()
        tap("host.alert", app)
        signal("capture")
        backgroundLabel("host.status", "Transient captured", app)
        tapAlertAction("Accept alert", app)
        label("host.transient-result", "Alert value true", app)
        signal("replay")
        label("host.status", "Old transient 1: rejected; unchanged true", app)
        capture(app, "duplicate-transient-callback-rejected")
        tap("host.alert", app)
        signal("replay")
        backgroundLabel("host.status", "Old transient 2: rejected; unchanged true", app)
        XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
        capture(app, "stale-transient-callback-keeps-new-alert")
        signal("remove")
        label("host.transient-result", "Alert dismissed", app)
        label("host.status", "Transient removed: applied", app)
        XCTAssertFalse(app.alerts["Router alert"].exists)
        capture(app, "canonical-transient-removal-dismisses-native-alert")
        tap("host.alert", app)
        tapAlertAction("Accept alert", app)
        label("host.transient-result", "Alert value true", app)
    }

    func testDialogOutsideDismissAndReentry() {
        let app = launch()
        tap("host.dialog", app)
        XCTAssertTrue(app.buttons["Accept dialog"].waitForExistence(timeout: 5))
        capture(app, "dialog-before-outside-dismiss")
        // Derive the outside point from the known owner control's hierarchy.
        app.buttons["host.tabs"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        capture(app, "dialog-after-outside-dismiss")
        label("host.transient-result", "Dialog dismissed", app)
        tap("host.dialog", app)
        tapAlertAction("Accept dialog", app)
        label("host.transient-result", "Dialog value true", app)
        capture(app, "dialog-dismissed-and-reentered")
    }

    func testDialogWithoutDeclaredCancelOutsideDismiss() {
        let app = launch()
        tap("host.dialog-no-cancel", app)
        XCTAssertTrue(app.buttons["Accept only"].waitForExistence(timeout: 5))
        capture(app, "dialog-without-cancel-before-outside-dismiss")
        app.buttons["host.tabs"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        capture(app, "dialog-without-cancel-after-outside-dismiss")
        label("host.transient-result", "Dialog no cancel dismissed", app)
        capture(app, "dialog-without-cancel-dismissed")
    }

    private func deferredSelection(_ resolution: String) {
        let app = launch()
        tap("host.defer-next", app)
        tap("host.alert", app)
        tapAlertAction("Accept alert", app)
        backgroundLabel("host.policy", "Selections 1 · deferred", app)
        XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
        capture(app, "alert-selection-deferred-\(resolution)")
        signal(resolution)
        if resolution == "allow" {
            label("host.transient-result", "Alert value true", app)
            label("host.status", "Deferred allow: applied", app)
        } else {
            backgroundLabel("host.status", "Deferred \(resolution): rejected", app)
            XCTAssertTrue(app.alerts["Router alert"].waitForExistence(timeout: 5))
            tapAlertAction("Accept alert", app)
            label("host.transient-result", "Alert value true", app)
        }
        capture(app, "alert-deferred-\(resolution)-resolved")
    }

    private func signal(_ value: String) {
        let name = CFNotificationName("com.innosquad.router7.ui.resolve.\(value)" as CFString)
        CFNotificationCenterPostNotification(CFNotificationCenterGetDarwinNotifyCenter(), name, nil, nil, true)
    }

    private func backgroundLabel(_ identifier: String, _ expected: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        let element = app.staticTexts.matching(identifier: identifier).matching(NSPredicate(format: "label == %@", expected)).firstMatch
        guard !element.waitForExistence(timeout: 8) else { return }
        capture(app, "unexpected-\(identifier)")
        XCTFail("Expected observed \(identifier): \(expected); observed \(observedLabels(identifier, app))", file: file, line: line)
    }

    private func launch() -> XCUIApplication {
        continueAfterFailure = false
        XCUIDevice.shared.orientation = .landscapeLeft
        let app = XCUIApplication()
        app.launchArguments = ["--router7-host-probe", "-AppleLanguages", "(en)", "-AppleLocale", "en_US"]
        app.launch()
        label("host.status", "Ready", app)
        label("host.root", "Home root", app)
        capture(app, "initial-tabs")
        return app
    }

    // MARK: - Input delivery

    // On the iOS 26 simulator a synthesized tap can reach a control without
    // firing it: CI screen recordings show the button's press feedback while
    // its action never runs, and the app state stays exactly as before the
    // tap. Fixture receipts tell that tap from one that fired. A tap is
    // repeated only when its receipt proves it fired nothing, so a repeat
    // never sends the app or the router an input twice.

    /// Taps a fixture button and requires its action to run. The fixture
    /// counts each button action before running it, so an unchanged count
    /// proves the tap ran nothing.
    private func tap(_ identifier: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        let receipts = app.staticTexts.matching(identifier: "host.actions").firstMatch
        guard receipts.waitForExistence(timeout: 8) else {
            XCTFail("Fixture action receipts are not visible", file: file, line: line)
            return
        }
        let before = receipts.label
        press(identifier, app, file: file, line: line)
        if changed(receipts, from: before) { return }
        noteUndelivered(identifier, app, proof: "\(before) unchanged")
        press(identifier, app, attempt: "retry-", file: file, line: line)
        if changed(receipts, from: before) { return }
        capture(app, "undelivered-retry-\(identifier)")
        XCTFail("Button \(identifier) ran no action after two taps; receipts stayed \(before)", file: file, line: line)
    }

    /// Taps an action of the presented native alert or dialog and requires
    /// UIKit to fire it. UIKit dismisses an alert whenever one of its actions
    /// fires, so the same alert instance still presented afterwards proves the
    /// tap fired nothing.
    private func tapAlertAction(_ title: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        waitForHittableButton(title, app, file: file, line: line)
        guard let before = markNativeAlert(app, file: file, line: line) else { return }
        guard before != "no alert" else {
            capture(app, "unmarked-\(title)")
            XCTFail("Alert action \(title) is hittable, but the fixture found no presented alert", file: file, line: line)
            return
        }
        press(title, app, file: file, line: line)
        if nativeAlert(app, leaves: before, file: file, line: line) { return }
        noteUndelivered(title, app, proof: "\(before) still presented")
        press(title, app, attempt: "retry-", file: file, line: line)
        if nativeAlert(app, leaves: before, file: file, line: line) { return }
        capture(app, "undelivered-retry-\(title)")
        XCTFail("Alert action \(title) fired nothing after two taps; \(before) stayed presented", file: file, line: line)
    }

    /// Taps a native tab item. Its only effect is the router's selection, so
    /// no receipt can tell a dropped tap from a rejected selection; this tap
    /// is never repeated, and the caller's label check verifies it.
    private func tapTab(_ title: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        press(title, app, file: file, line: line)
    }

    private func press(_ identifier: String, _ app: XCUIApplication, attempt: String = "", file: StaticString = #filePath, line: UInt = #line) {
        let candidates = waitForHittableButton(identifier, app, file: file, line: line)
        capture(app, "before-\(attempt)\(identifier)")
        guard let button = candidates.allElementsBoundByIndex.first(where: { $0.isHittable }) else {
            XCTFail("No visible button \(identifier)", file: file, line: line)
            return
        }
        button.tap()
        capture(app, "after-\(attempt)\(identifier)")
    }

    @discardableResult
    private func waitForHittableButton(_ identifier: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) -> XCUIElementQuery {
        // Native nested sheets retain covered ancestors in the hierarchy.
        // Select the current touch target, never the first duplicate identifier.
        let candidates = app.buttons.matching(identifier: identifier)
        let predicate = NSPredicate { _, _ in
            MainActor.assumeIsolated { candidates.allElementsBoundByIndex.contains { $0.isHittable } }
        }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: nil)], timeout: 8), .completed, "Button \(identifier) not hittable", file: file, line: line)
        return candidates
    }

    /// Records the proof before a repeated tap, so every repeat shows in the
    /// result bundle and the test log.
    private func noteUndelivered(_ identifier: String, _ app: XCUIApplication, proof: String) {
        capture(app, "undelivered-\(identifier)")
        print("ROUTER7_UI_RETAP \(identifier): the tap fired nothing (\(proof)); tapping once more")
    }

    /// Whether the element's label leaves the given value within the timeout.
    private func changed(_ element: XCUIElement, from value: String, timeout: TimeInterval = 8) -> Bool {
        if element.exists, element.label != value { return true }
        let predicate = NSPredicate(format: "exists == true AND label != %@", value)
        return XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: element)], timeout: timeout) == .completed
    }

    /// Asks the fixture which native alert instance UIKit presents now:
    /// "alert N", where N changes with each new instance, or "no alert".
    private func markNativeAlert(_ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) -> String? {
        let mark = app.staticTexts.matching(identifier: "host.native-alert").firstMatch
        guard mark.waitForExistence(timeout: 8) else {
            XCTFail("Fixture native alert mark is not visible", file: file, line: line)
            return nil
        }
        let previous = mark.label
        signal("mark-alert")
        guard changed(mark, from: previous) else {
            capture(app, "unanswered-alert-mark")
            XCTFail("Fixture did not answer the native alert mark; still \(previous)", file: file, line: line)
            return nil
        }
        // The label reads "Mark <count>: alert <N>" or "Mark <count>: no alert".
        return mark.label.split(separator: ":", maxSplits: 1).last.map { $0.trimmingCharacters(in: .whitespaces) }
    }

    /// Whether UIKit stops presenting the marked alert instance within the
    /// timeout, which it does whenever one of the alert's actions fires.
    private func nativeAlert(_ app: XCUIApplication, leaves marked: String, timeout: TimeInterval = 8, file: StaticString = #filePath, line: UInt = #line) -> Bool {
        let deadline = Date.now.addingTimeInterval(timeout)
        repeat {
            // A failed mark has already failed the test; stop tapping.
            guard let current = markNativeAlert(app, file: file, line: line) else { return true }
            if current != marked { return true }
        } while Date.now < deadline
        return false
    }

    private func label(_ identifier: String, _ expected: String, _ app: XCUIApplication, file: StaticString = #filePath, line: UInt = #line) {
        let candidates = app.staticTexts.matching(identifier: identifier)
            .matching(NSPredicate(format: "label == %@", expected))
        let predicate = NSPredicate { _, _ in
            MainActor.assumeIsolated { candidates.allElementsBoundByIndex.contains { $0.isHittable } }
        }
        let result = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: nil)], timeout: 8)
        guard result != .completed else { return }
        capture(app, "unexpected-\(identifier)")
        XCTFail("Expected visible \(identifier): \(expected); observed \(observedLabels(identifier, app))", file: file, line: line)
    }

    /// The labels shown now for an identifier, for failure messages.
    private func observedLabels(_ identifier: String, _ app: XCUIApplication) -> String {
        let labels = app.staticTexts.matching(identifier: identifier).allElementsBoundByIndex.map { "\"\($0.label)\"" }
        return labels.isEmpty ? "no element" : labels.joined(separator: ", ")
    }

    private func capture(_ app: XCUIApplication, _ name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
        // Each read of `debugDescription` takes a fresh hierarchy snapshot,
        // which costs seconds on a loaded runner; read it once.
        let description = app.debugDescription
        let hierarchy = XCTAttachment(string: description)
        hierarchy.name = name + "-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)
        print("ROUTER7_UI_CAPTURE \(name)\n\(description)")
    }
}
