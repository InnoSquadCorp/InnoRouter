"""Execute changed-path selection, Git diff, and fail-closed negative controls."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ci_policy", ROOT / "scripts/ci-policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def pr(labels=(), action="opened"):
    return {"action": action, "changes": {"base": {"ref": {"from": "develop"}}} if action == "edited" else {}, "pull_request": {"labels": [{"name": x} for x in labels]}}


def results(plan):
    return {"ci-plan": {"result": "success"}, **{
        job: {"result": "success" if selected else "skipped"}
        for job, selected in plan["jobs"].items()}}


class SelectionTests(unittest.TestCase):
    def test_impact_matrix(self):
        cases = [
            (["README.md"], {"policy", "documentation"}),
            ([".github/dependabot.yml"], {"policy"}),
            ([".spi.yml"], {"policy", "documentation", "docc"}),
            (["Sources/InnoRouterUmbrella/InnoRouter.docc/InnoRouter.md"], {"policy", "documentation", "docc"}),
            ([".github/workflows/docs-ci.yml"], {"policy", "docc"}),
            ([".github/workflows/platforms.yml"], {"policy", "platforms"}),
            ([".github/workflows/coverage.yml"], {"policy", "coverage"}),
            ([".github/workflows/migration-smoke.yml"], {"policy", "migration"}),
            ([".github/workflows/sanitizers.yml"], {"policy", "sanitizers"}),
            ([".github/workflows/dependabot-auto-merge.yml"], {"policy"}),
            ([".github/workflows/unacquired-rerun.yml"], {"policy"}),
            (["Sources/InnoRouterMacrosPlugin/RouterMacro.swift"], set(policy.JOBS)),
            (["NativeSceneSmoke/Sources/Fixture.swift"], {"policy", "core", "platforms", "remote-consumer"}),
            (["MigrationSmoke/Before/Package.swift"], {"policy", "migration"}),
            (["scripts/ci-policy.py"], set(policy.JOBS)),
            (["Package.swift"], set(policy.JOBS)),
            (["Package.resolved"], set(policy.JOBS)),
            (["future/new-script"], set(policy.JOBS)),
            ([".github/workflows/future.yml"], set(policy.JOBS)),
            # Read by no gate but the policy job's own tests; their neighbours
            # and near-names keep the full fallback.
            ([".coderabbit.yaml"], {"policy"}),
            (["skills/innorouter/references/support.json"], {"policy"}),
            ([".coderabbit.yaml", "skills/innorouter/references/support.json"], {"policy"}),
            ([".coderabbit.yml"], set(policy.JOBS)),
            (["docs/.coderabbit.yaml"], set(policy.JOBS)),
            (["skills/innorouter/references/support.json.bak"], set(policy.JOBS)),
            (["skills/other/references/support.json"], set(policy.JOBS)),
            (["skills/innorouter/scripts/validate_consumer.py"], set(policy.JOBS)),
            (["skills/innorouter/assets/consumer/Package.resolved"], set(policy.JOBS)),
            ([".coderabbit.yaml", "Sources/InnoRouterCore/RouterReducer.swift"], set(policy.JOBS)),
            ([], set(policy.JOBS)),
        ]
        for paths, expected in cases:
            with self.subTest(paths=paths):
                plan = policy.make_plan("pull_request", pr(), paths)
                policy.validate_plan(plan)
                self.assertEqual({j for j, selected in plan["jobs"].items() if selected}, expected)

    def test_source_tests_and_examples_preserve_all_router_gates(self):
        # These changes can affect platforms, UI, restoration, instrumentation,
        # performance and consumers even when the portable Swift tests pass.
        paths = ["Sources/InnoRouterCore/RouterReducer.swift",
                 "Sources/InnoRouterSwiftUI/RouterHost.swift",
                 "Sources/InnoRouterInspector/RouterInspector.swift",
                 "Sources/InnoRouterMacrosPlugin/RouterMacro.swift",
                 "Plugins/RouterBuildPlugin/plugin.swift",
                 "Tests/InnoRouterTests/RouterRestorationTests.swift",
                 "Tests/InnoRouterMacrosBehaviorTests/RouterMacroTests.swift",
                 "Examples/Navigation.swift", "ExamplesSmoke/Package.swift"]
        for path in paths:
            with self.subTest(path=path):
                plan = policy.make_plan("pull_request", pr(), [path])
                self.assertTrue(all(plan["jobs"].values()))
                policy.evaluate(plan, results(plan))
                for job in policy.JOBS:
                    reduced = copy.deepcopy(plan)
                    reduced["jobs"][job] = False
                    with self.subTest(suppressed=job), self.assertRaises(ValueError):
                        policy.evaluate(reduced, results(reduced))

    def test_scoped_workflows_and_source_docc_stay_selective(self):
        for path, expected in [
                (".github/workflows/platforms.yml", {"policy", "platforms"}),
                (".github/workflows/docs-ci.yml", {"policy", "docc"}),
                ("Sources/InnoRouterUmbrella/InnoRouter.docc/Guide.md",
                 {"policy", "documentation", "docc"})]:
            with self.subTest(path=path):
                plan = policy.make_plan("pull_request", pr(), [path])
                self.assertEqual({j for j, selected in plan["jobs"].items() if selected}, expected)
                policy.evaluate(plan, results(plan))

    def test_every_pr_lifecycle_and_label_transition(self):
        for action in policy.PR_ACTIONS:
            for labels in ([], ["dependencies"], ["release-validation"]):
                plan = policy.make_plan("pull_request", pr(labels, action), [".github/dependabot.yml"])
                expected = set(policy.JOBS) if "release-validation" in labels else {"policy"}
                self.assertEqual({j for j, selected in plan["jobs"].items() if selected}, expected)
                policy.evaluate(plan, results(plan))

    def test_main_queue_dispatch_keep_full_level(self):
        for name, event in [("push", {"ref": "refs/heads/main"}),
                            ("merge_group", {"action": "checks_requested"}),
                            ("workflow_dispatch", {})]:
            plan = policy.make_plan(name, event, [".github/dependabot.yml"])
            self.assertTrue(all(plan["jobs"].values()))
            # Without a proven record nothing on main is left out.
            plan = policy.make_plan(name, event, [], reuse=None)
            policy.validate_plan(plan)
            self.assertTrue(all(plan["jobs"].values()))
            self.assertNotIn("reuse", plan)

    def test_bad_inputs_fail_instead_of_emitting_an_empty_plan(self):
        for name, event, paths in [("pull_request", {}, []),
                                   ("pull_request", {"action": "opened", "pull_request": {}}, []),
                                   ("pull_request", pr(), None),
                                   ("push", {"ref": "refs/heads/topic"}, []),
                                   ("merge_group", {"action": "destroyed"}, []),
                                   ("pull_request_target", pr(), [])]:
            with self.assertRaises(ValueError):
                policy.make_plan(name, event, paths)
        for path in ["../Package.swift", "/Package.swift", "x/../../README.md", "a\nvalue=false", "a\x00b", "a\\b", "", None]:
            with self.assertRaises(ValueError):
                policy.make_plan("pull_request", pr(), [path])

    def test_real_git_deleted_and_renamed_paths_and_missing_anchor(self):
        with tempfile.TemporaryDirectory(prefix="innodi-ci-diff-") as directory:
            root = Path(directory)
            env = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                       GIT_AUTHOR_EMAIL="fixture@example.invalid", GIT_COMMITTER_EMAIL="fixture@example.invalid")
            def git(*args):
                return subprocess.check_output(["git", "-C", directory, "-c", "commit.gpgsign=false", *args], env=env, text=True).strip()
            git("init", "-q", "-b", "main")
            (root / "Sources").mkdir()
            (root / "Sources/deleted.swift").write_text("struct Deleted {}\n")
            (root / "Sources/renamed.swift").write_text("struct Renamed {}\n" * 20)
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            (root / "Sources/deleted.swift").unlink()
            (root / "Sources/renamed.swift").rename(root / "renamed.md")
            git("add", "-A")
            git("commit", "-qm", "delete and rename source to docs")
            head = git("rev-parse", "HEAD")
            paths = policy.changed_paths(root, base, head)
            self.assertEqual(set(paths), {"Sources/deleted.swift", "Sources/renamed.swift", "renamed.md"})
            plan = policy.make_plan("pull_request", pr(), paths)
            self.assertTrue(all(plan["jobs"].values()))
            event = pr(action="synchronize")
            event["pull_request"].update(base={"sha": base}, head={"sha": head})
            event_file, output, github_output = root / "event.json", root / "plan.json", root / "github-output"
            event_file.write_text(json.dumps(event))
            cmd = ["python3", str(ROOT / "scripts/ci-policy.py"), "plan", "--event", str(event_file), "--root", directory, "--output", str(output)]
            proc = subprocess.run(cmd, env={**env, "GITHUB_EVENT_NAME": "pull_request", "GITHUB_OUTPUT": str(github_output)}, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            policy.evaluate(json.loads(output.read_text()), results(plan))
            output.unlink()
            event["pull_request"]["head"]["sha"] = "1" * 40
            event_file.write_text(json.dumps(event))
            proc = subprocess.run(cmd, env={**env, "GITHUB_EVENT_NAME": "pull_request"}, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            fallback = json.loads(output.read_text())
            self.assertTrue(all(fallback["jobs"].values()))
            self.assertNotIn("prose", fallback)


class RequiredTests(unittest.TestCase):
    def test_all_results_reject_failure_cancel_missing_and_wrong_skip(self):
        plan = policy.make_plan("pull_request", pr(), ["README.md"])
        policy.evaluate(plan, results(plan))
        for job in ("ci-plan", *policy.JOBS):
            expected = results(plan)[job]["result"]
            for status in ["failure", "cancelled", "timed_out", "neutral", "", None,
                           "skipped" if expected == "success" else "success"]:
                needs = results(plan)
                needs[job]["result"] = status
                with self.subTest(job=job, status=status), self.assertRaises(ValueError):
                    policy.evaluate(plan, needs)
            needs = results(plan)
            del needs[job]
            with self.assertRaises(ValueError):
                policy.evaluate(plan, needs)

    def test_plan_tampering_and_incomplete_evidence_fail_closed(self):
        original = policy.make_plan("pull_request", pr(), ["Package.swift"])
        mutations = [lambda p: p["jobs"].pop("sanitizers"),
                     lambda p: p["jobs"].update(sanitizers=False),
                     lambda p: p["jobs"].update(policy=False),
                     lambda p: p["jobs"].update(policy="true"),
                     lambda p: p.update(schema=2),
                     lambda p: p.update(schema=True),
                     lambda p: p.update(lane="unrecognized"),
                     lambda p: p["changes"][0].update(reason="documentation")]
        for mutate in mutations:
            plan = copy.deepcopy(original)
            mutate(plan)
            with self.assertRaises(ValueError):
                policy.evaluate(plan, results(plan))
        for value in ["", "{}", "null", "{invalid", json.dumps({**original, "unknown": True})]:
            proc = subprocess.run(["python3", str(ROOT / "scripts/ci-policy.py"), "evaluate"],
                                  env={**os.environ, "CI_PLAN": value, "CI_NEEDS": json.dumps(results(original))}, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)

    def test_matrix_or_reusable_child_failure_and_unexpected_skip_reject(self):
        for result in ["failure", "cancelled", "skipped", "success"]:
            needs = {"release-compatibility": {"result": result}}
            proc = subprocess.run(["python3", str(ROOT / "scripts/ci-policy.py"), "require", "--jobs", "release-compatibility"],
                                  env={**os.environ, "CI_NEEDS": json.dumps(needs)}, capture_output=True)
            self.assertEqual(proc.returncode == 0, result == "success")
        needs = {"sample-app": {"result": "success"}, "swiftui-example": {"result": "skipped"},
                 "preview-injection-example": {"result": "skipped"}}
        command = ["python3", str(ROOT / "scripts/ci-policy.py"), "require", "--jobs", "sample-app", "--skipped", "swiftui-example", "preview-injection-example"]
        proc = subprocess.run(command, env={**os.environ, "CI_NEEDS": json.dumps(needs)}, capture_output=True)
        self.assertEqual(proc.returncode, 0)
        needs["swiftui-example"]["result"] = "failure"
        proc = subprocess.run(command, env={**os.environ, "CI_NEEDS": json.dumps(needs)}, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)


def record(jobs=None, standalone=True):
    return {"pr": 101, "head": "a" * 40, "base": "b" * 40, "merge": "c" * 40, "commit": "d" * 40,
            "tree": "e" * 40, "run": 10, "attempt": 1,
            "runs": [[name, 20 + index, 1] for index, name in enumerate(policy.STANDALONE)] if standalone else [],
            "jobs": list(policy.REUSABLE if jobs is None else jobs)}


MAIN = ("push", {"ref": "refs/heads/main"})
RECOVERY = ("workflow_dispatch", {"inputs": {"dependabot_merge_pr": "101"}})
ALWAYS = ("policy", "coverage", "remote-consumer")


class VerifiedTreeReuseTests(unittest.TestCase):
    def test_a_main_plan_leaves_out_exactly_the_gates_its_record_names(self):
        for name, event in (MAIN, RECOVERY):
            for jobs, standalone in [(None, True), (None, False), (["documentation"], False),
                                     (["core", "platforms"], False), (["migration"], False)]:
                with self.subTest(event=name, jobs=jobs):
                    reuse = record(jobs, standalone)
                    plan = policy.make_plan(name, event, [], reuse=copy.deepcopy(reuse))
                    policy.validate_plan(plan)
                    self.assertEqual((plan["lane"], plan["changes"], plan["reuse"]), ("full", [], reuse))
                    self.assertEqual({job for job, selected in plan["jobs"].items() if not selected}, set(reuse["jobs"]))
                    self.assertTrue(all(plan["jobs"][job] for job in ALWAYS))
                    policy.evaluate(plan, results(plan))
                    self.assertEqual(json.loads(json.dumps(plan)), plan)

    def test_policy_coverage_and_the_exact_commit_consumer_are_never_reusable(self):
        self.assertFalse(set(ALWAYS) & set(policy.REUSABLE))
        self.assertEqual(set(ALWAYS) | set(policy.REUSABLE), set(policy.JOBS))
        for job in ALWAYS:
            for jobs in ([job], ["core", job], list(policy.REUSABLE) + [job]):
                with self.subTest(jobs=jobs), self.assertRaises(ValueError):
                    policy.make_plan(*MAIN, [], reuse=record(jobs))

    def test_a_reused_gate_must_not_run_and_every_other_gate_must_pass(self):
        plan = policy.make_plan(*MAIN, [], reuse=record(["core", "platforms"], False))
        for job in ("ci-plan", *policy.JOBS):
            expected = results(plan)[job]["result"]
            for status in ["failure", "cancelled", "timed_out", "", None,
                           "skipped" if expected == "success" else "success"]:
                needs = results(plan)
                needs[job]["result"] = status
                with self.subTest(job=job, status=status), self.assertRaises(ValueError):
                    policy.evaluate(plan, needs)

    def test_only_a_main_merge_may_carry_a_record(self):
        for name, event, paths in [("pull_request", pr(), ["README.md"]), ("pull_request", pr(), []),
                                   ("pull_request", pr(["release-validation"]), []),
                                   ("merge_group", {"action": "checks_requested"}, []),
                                   ("push", {"ref": "refs/heads/main"}, ["README.md"]),
                                   ("push", {"ref": "refs/heads/topic"}, [])]:
            with self.subTest(event=name, paths=paths), self.assertRaises(ValueError):
                policy.make_plan(name, event, paths, reuse=record())

    def test_a_tampered_or_malformed_record_fails_closed(self):
        runs = record()["runs"]
        mutations = [
            lambda p: p["jobs"].update(coverage=False),
            lambda p: p["jobs"].update(policy=False),
            lambda p: p["jobs"].update(core=True),
            lambda p: p["reuse"].update(jobs=[]),
            lambda p: p["reuse"].update(jobs=["docc", "core"] + list(policy.REUSABLE[3:]) + ["documentation"]),
            lambda p: p["reuse"].update(jobs=list(policy.REUSABLE) + ["core"]),
            lambda p: p["reuse"].update(jobs=list(policy.REUSABLE)[:-1]),
            lambda p: p["reuse"].update(jobs="core"),
            lambda p: p["reuse"].update(jobs=None),
            lambda p: p["reuse"].update(jobs=[["core"]]),
            lambda p: p["reuse"].pop("tree"),
            lambda p: p["reuse"].pop("runs"),
            lambda p: p["reuse"].update(note="trust me"),
            lambda p: p["reuse"].update(pr=0),
            lambda p: p["reuse"].update(pr=True),
            lambda p: p["reuse"].update(pr="101"),
            lambda p: p["reuse"].update(run=-1),
            lambda p: p["reuse"].update(attempt=0),
            lambda p: p["reuse"].update(attempt=1.0),
            lambda p: p["reuse"].update(head="A" * 40),
            lambda p: p["reuse"].update(tree="e" * 39),
            lambda p: p["reuse"].update(commit="d" * 41),
            lambda p: p["reuse"].update(merge=None),
            lambda p: p["reuse"].update(base=["b" * 40]),
            lambda p: p["reuse"].update(runs=runs[:-1]),
            lambda p: p["reuse"].update(runs=runs[::-1]),
            lambda p: p["reuse"].update(runs=runs + runs[:1]),
            lambda p: p["reuse"].update(runs=[["future.yml", 1, 1]] + runs[1:]),
            lambda p: p["reuse"].update(runs=[[runs[0][0], "20", 1]] + runs[1:]),
            lambda p: p["reuse"].update(runs=[[runs[0][0], 20, True]] + runs[1:]),
            lambda p: p["reuse"].update(runs=[runs[0][:2]] + runs[1:]),
            lambda p: p["reuse"].update(runs=[tuple(runs[0])] + runs[1:]),
            lambda p: p["reuse"].update(runs="none"),
            lambda p: p.update(reuse=None),
            lambda p: p.update(reuse=[]),
            lambda p: p.update(lane="fast"),
            lambda p: p.update(lane="release-validation"),
            lambda p: p.update(changes=[{"path": "README.md", "reason": "documentation"}]),
            lambda p: p.update(prose={"schema": 1, "paths": []}),
        ]
        for index, mutate in enumerate(mutations):
            plan = policy.make_plan(*MAIN, [], reuse=record())
            policy.evaluate(plan, results(plan))
            mutate(plan)
            with self.subTest(index=index), self.assertRaises(ValueError):
                policy.validate_plan(plan)
            with self.subTest(index=index), self.assertRaises(ValueError):
                policy.evaluate(plan, results(plan))

    def test_plan_command_applies_only_a_proven_lookup_on_a_main_event(self):
        with tempfile.TemporaryDirectory(prefix="innorouter-ci-reuse-") as directory:
            root = Path(directory)
            event, evidence, output = root / "event.json", root / "reuse.json", root / "plan.json"
            command = ["python3", str(ROOT / "scripts/ci-policy.py"), "plan", "--event", str(event),
                       "--root", directory, "--reuse-evidence", str(evidence), "--output", str(output)]
            def plan(name, payload, document):
                event.write_text(json.dumps(payload))
                if document is None:
                    evidence.unlink(missing_ok=True)
                else:
                    evidence.write_text(document)
                output.unlink(missing_ok=True)
                proc = subprocess.run(command, env={**os.environ, "GITHUB_EVENT_NAME": name}, capture_output=True, text=True)
                return proc.returncode, json.loads(output.read_text()) if output.exists() else None
            code, full = plan(*MAIN, json.dumps({"reuse": None, "reason": "tree differs"}))
            self.assertEqual(code, 0)
            self.assertTrue(all(full["jobs"].values()))
            self.assertNotIn("reuse", full)
            for name, payload in (MAIN, RECOVERY):
                code, reused = plan(name, payload, json.dumps({"reuse": record(["core", "docc"], False)}))
                self.assertEqual(code, 0)
                self.assertEqual({job for job, selected in reused["jobs"].items() if not selected}, {"core", "docc"})
                policy.evaluate(reused, results(reused))
            opened = pr()
            opened["pull_request"].update(base={"sha": "b" * 40}, head={"sha": "a" * 40})
            for name, payload, document in [
                    ("pull_request", opened, json.dumps({"reuse": record()})),
                    ("merge_group", {"action": "checks_requested"}, json.dumps({"reuse": record()})),
                    (*MAIN, json.dumps({"reuse": record(["policy"])})),
                    (*MAIN, json.dumps({"reuse": {}})),
                    (*MAIN, "{}"), (*MAIN, "[]"), (*MAIN, ""), (*MAIN, "{invalid"), (*MAIN, None)]:
                with self.subTest(event=name, document=document):
                    self.assertEqual(plan(name, payload, document), (1, None))

    def test_required_gate_proves_the_record_again_before_accepting_the_skip(self):
        plan = policy.make_plan(*MAIN, [], reuse=record())

        class Proof:
            API = staticmethod(lambda token, budget: ("api", token, budget))
            REPROOF_BUDGET = "re-proof budget"
            calls, bounds = [], []

            def within(self, budget, call):
                self.bounds.append(budget)
                return call()

            def prove(self, api, event_name, event, env, check_age=True):
                self.calls.append((api, event_name, event, check_age))
                if isinstance(self.result, Exception):
                    raise self.result
                return copy.deepcopy(self.result)

        proof = Proof()
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            event.write_text(json.dumps(MAIN[1]))
            env = {"GITHUB_EVENT_PATH": str(event), "GITHUB_EVENT_NAME": "push", "GH_TOKEN": "token"}
            with mock.patch.dict(os.environ, env), mock.patch.object(policy, "verified_tree", return_value=proof):
                proof.result = record()
                policy.verify_reuse(plan)
                # CI Required runs after main's own jobs; identity, not age, is
                # rechecked, and the whole repeat is bounded by CI Required's
                # own time budget.
                self.assertEqual(proof.calls, [(("api", "token", "re-proof budget"), "push", MAIN[1], False)])
                self.assertEqual(proof.bounds, ["re-proof budget"])
                for changed in [{**record(), "attempt": 2}, {**record(), "run": 11}, record(["core"]),
                                {**record(), "runs": []}, {**record(), "tree": "f" * 40}, None,
                                ValueError("latest validation of this head has not succeeded"),
                                ValueError("the proof did not finish within its 300-second time budget"),
                                TimeoutError("timed out"),
                                OSError("network"), KeyError("tree"), AttributeError("get"), TypeError("x")]:
                    proof.result = changed
                    with self.subTest(changed=changed), self.assertRaises(ValueError):
                        policy.verify_reuse(plan)
            with mock.patch.dict(os.environ, {key: value for key, value in env.items() if key != "GH_TOKEN"}, clear=True), \
                    mock.patch.object(policy, "verified_tree", return_value=proof):
                proof.result = record()
                with self.assertRaises(ValueError):
                    policy.verify_reuse(plan)
        # A plan without a record reads no API and needs no token.
        with mock.patch.object(policy, "verified_tree", side_effect=AssertionError("unexpected lookup")):
            policy.verify_reuse(policy.make_plan(*MAIN, []))

    def test_evaluate_command_rejects_a_record_it_cannot_prove(self):
        plan = policy.make_plan(*MAIN, [], reuse=record())
        full = policy.make_plan(*MAIN, [])
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            event.write_text(json.dumps({**MAIN[1], "before": "b" * 40, "after": "d" * 40}))
            base = {key: value for key, value in os.environ.items() if not key.startswith(("GITHUB_", "GH_"))}
            base.update(GITHUB_EVENT_PATH=str(event), GITHUB_REPOSITORY="InnoSquadCorp/InnoRouter")
            def evaluate(subject, **env):
                return subprocess.run(["python3", str(ROOT / "scripts/ci-policy.py"), "evaluate"], capture_output=True, text=True,
                                      env={**base, "CI_PLAN": json.dumps(subject), "CI_NEEDS": json.dumps(results(subject)), **env})
            # No token; then contexts that are not this main merge. None of
            # them reaches the network, and none can keep the skip.
            for env in [dict(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main", GITHUB_SHA="d" * 40),
                        dict(GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/101/merge", GITHUB_SHA="c" * 40, GH_TOKEN="t"),
                        dict(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/develop", GITHUB_SHA="d" * 40, GH_TOKEN="t"),
                        dict(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main", GITHUB_SHA="9" * 40, GH_TOKEN="t"),
                        dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main", GITHUB_SHA="d" * 40, GH_TOKEN="t")]:
                with self.subTest(env=env):
                    proc = evaluate(plan, **env)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    self.assertIn("verified-tree evidence no longer holds", proc.stderr)
                    self.assertEqual(evaluate(full, **env).returncode, 0)

    def test_transition_evaluator_never_accepts_a_record(self):
        # Shaped so that every dependency result is what the transition
        # evaluator expects; only the record itself is left to reject.
        plan = policy.make_plan(*MAIN, [], reuse=record(["documentation"], False))
        needs = {job: {"result": "success" if job in ("ci-plan", "policy", "remote-consumer") else "skipped"}
                 for job in ("ci-plan", *policy.JOBS)}
        command = ["python3", str(ROOT / "scripts/evaluate-transition.py")]
        proc = subprocess.run(command, env={**os.environ, "CI_PLAN": json.dumps(plan), "CI_NEEDS": json.dumps(needs)},
                              capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("verified tree", proc.stderr)
        plan.pop("reuse")
        plan["jobs"]["documentation"] = True
        needs["documentation"]["result"] = "success"
        proc = subprocess.run(command, env={**os.environ, "CI_PLAN": json.dumps(plan), "CI_NEEDS": json.dumps(needs)},
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
