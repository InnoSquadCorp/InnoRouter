#!/usr/bin/env python3
"""Repository-local CI selection and fail-closed result evaluation (stdlib only)."""
import argparse
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

JOBS = ("policy", "core", "documentation", "docc", "platforms", "coverage",
        "sanitizers", "performance", "migration", "remote-consumer")
SHA = re.compile(r"[0-9a-f]{40}")
PR_ACTIONS = {"opened", "synchronize", "reopened", "edited", "labeled", "unlabeled"}
WORKFLOW_IMPACT = {
    "ci.yml": set(JOBS),
    "principle-gates.yml": {"core", "documentation", "docc"},
    "docs-ci.yml": {"docc"},
    "platforms.yml": {"platforms"},
    "coverage.yml": {"coverage"},
    "sanitizers.yml": {"sanitizers"},
    "performance-smoke.yml": {"performance"},
    "migration-smoke.yml": {"migration"},
    "release.yml": set(JOBS),
    "dependabot-auto-merge.yml": set(),
    "dependabot-review-notice.yml": set(),
    "unacquired-rerun.yml": set(),
}
# Gates a main merge may take from its pull request's validation of the
# identical tree (scripts/ci_verified_tree.py). policy, coverage and the
# exact-SHA consumer always run on main.
REUSABLE = ("core", "documentation", "docc", "platforms", "sanitizers", "performance", "migration")
STANDALONE = ("coverage.yml", "docs-ci.yml", "migration-smoke.yml", "performance-smoke.yml",
              "platforms.yml", "principle-gates.yml", "sanitizers.yml")


def prose_policy():
    spec = importlib.util.spec_from_file_location("ci_prose_impact", Path(__file__).with_name("ci_prose_impact.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_prose(plan):
    if "prose" in plan:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        prose_policy().revalidate(plan["prose"], Path("."), os.environ["GITHUB_EVENT_NAME"], event)


def verified_tree():
    spec = importlib.util.spec_from_file_location("ci_verified_tree", Path(__file__).with_name("ci_verified_tree.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_reuse(plan):
    """Prove the reuse again, from the API as it is now, before trusting it."""
    if "reuse" in plan:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        proof = verified_tree()
        try:
            # Bounded as a whole, so CI Required fails with this message
            # instead of being cancelled at its own limit.
            current = proof.within(proof.REPROOF_BUDGET, lambda: proof.prove(
                proof.API(os.environ["GH_TOKEN"], budget=proof.REPROOF_BUDGET),
                os.environ["GITHUB_EVENT_NAME"], event, os.environ, check_age=False))
        except Exception as error:
            raise ValueError(f"verified-tree evidence no longer holds: {error}") from error
        if current != plan["reuse"]:
            raise ValueError("verified-tree evidence changed after planning; rerun every job")


def path_impact(path):
    if not isinstance(path, str) or not path or "\x00" in path or "\n" in path:
        raise ValueError("invalid changed path")
    if path.startswith("/") or any(p in ("..", ".", "") for p in path.split("/")) or "\\" in path:
        raise ValueError("changed path must be a repository-relative POSIX path")
    if any(token in path.lower() for token in ("releasing", "changelog", "release-notes", "release_check", "release-check", "release-evidence")):
        return set(JOBS), "release metadata (all gates)"

    if path in ("Package.swift", "Package.resolved") or path.startswith(".github/actions/"):
        return set(JOBS), "shared package/toolchain"
    if path.startswith(".github/workflows/"):
        name = path.rsplit("/", 1)[1]
        if name in WORKFLOW_IMPACT:
            return WORKFLOW_IMPACT[name], "workflow:" + name
    if path == ".spi.yml" or ".docc/" in path or path == "scripts/build-docc-site.sh":
        return {"documentation", "docc"}, "DocC/SPI"
    if path.startswith(("Sources/", "Plugins/", "Tests/", "Examples/", "ExamplesSmoke/")):
        # Router runtime/SwiftUI/macro and their tests/examples have cross-platform,
        # native scene, restoration and instrumentation effects. Preserve every
        # existing protected gate; only the earlier explicit DocC scope narrows it.
        return set(JOBS), "source/macro/test/example (all Router gates)"
    if path.startswith(("ConsumerSmoke/", "NativeSceneSmoke/")):
        return {"core", "platforms", "remote-consumer"}, "consumer/native scene"
    if path.startswith("MigrationSmoke/"):
        return {"migration"}, "historical migration contract"
    if path.startswith(("scripts/tests/", ".github/ISSUE_TEMPLATE/")) or path in (
            ".github/dependabot.yml", ".github/PULL_REQUEST_TEMPLATE.md", "LICENSE", "SECURITY.md"):
        return set(), "public operations"
    if path in (".coderabbit.yaml", "skills/innorouter/references/support.json"):
        # The review bot's configuration, and the skill's support record whose
        # only reader in CI is the policy job's consumer-output test. No Swift,
        # documentation or platform gate reads either file.
        return set(), "review/support metadata (policy only)"
    if path.startswith("scripts/check-doc") or path == "scripts/test-check-doc-metadata.py":
        return {"documentation"}, "documentation checker"
    if path.startswith("scripts/"):
        return set(JOBS), "shared CI/build/release script"
    if path.endswith(".md") or path.startswith("Docs/"):
        return {"documentation"}, "documentation"
    return set(JOBS), "unknown path (full fallback)"


def changed_paths(root, base, head):
    if not SHA.fullmatch(base or "") or not SHA.fullmatch(head or ""):
        raise ValueError("diff anchors must be exact lowercase commit SHAs")
    raw = subprocess.check_output(["git", "-C", str(root), "diff", "--name-status", "-z",
                                   "--find-renames", base + "..." + head])
    tokens = raw.decode("utf-8", errors="strict").split("\x00")
    if tokens[-1] != "":
        raise ValueError("truncated Git changed-file stream")
    tokens.pop()
    paths = []
    while tokens:
        status = tokens.pop(0)
        if not re.fullmatch(r"[ACDMRTUXB][0-9]*", status):
            raise ValueError("unknown Git file status")
        count = 2 if status[0] in "RC" else 1
        if len(tokens) < count:
            raise ValueError("missing changed-file path")
        # Renames/copies must include BOTH old and new paths; deleted files
        # remain in the impact set even though they no longer exist on disk.
        paths.extend(tokens[:count])
        del tokens[:count]
    return paths


def validate_reuse(plan):
    reuse = plan["reuse"]
    if not isinstance(reuse, dict) or set(reuse) != {
            "pr", "head", "base", "merge", "commit", "tree", "run", "attempt", "runs", "jobs"}:
        raise ValueError("missing or unknown reuse fields")
    if any(type(reuse[key]) is not int or reuse[key] <= 0 for key in ("pr", "run", "attempt")):
        raise ValueError("invalid reused validation identity")
    if any(not isinstance(reuse[key], str) or not SHA.fullmatch(reuse[key])
           for key in ("head", "base", "merge", "commit", "tree")):
        raise ValueError("invalid reused commit identity")
    runs = reuse["runs"]
    if not isinstance(runs, list) or any(
            not isinstance(run, list) or len(run) != 3 or not isinstance(run[0], str) or
            any(type(value) is not int or value <= 0 for value in run[1:]) for run in runs):
        raise ValueError("invalid standalone evidence")
    # Transition evidence is all seven original workflows or none of them.
    if [run[0] for run in runs] not in ([], list(STANDALONE)):
        raise ValueError("incomplete standalone evidence")
    jobs = reuse["jobs"]
    if not isinstance(jobs, list) or not jobs or jobs != [job for job in REUSABLE if job in jobs]:
        raise ValueError("invalid reused jobs")
    if plan["lane"] != "full" or "prose" in plan or plan["changes"]:
        raise ValueError("only a full main plan can reuse a verified tree")
    return set(jobs)


def make_plan(event_name, event, paths, prose=None, reuse=None):
    if not isinstance(event, dict) or not isinstance(paths, list):
        raise ValueError("event and changed paths have invalid types")
    lane = "full"
    if event_name == "pull_request":
        pr = event.get("pull_request", {})
        if event.get("action") not in PR_ACTIONS or not isinstance(pr, dict):
            raise ValueError("unsupported PR event")
        if event["action"] == "edited" and not event.get("changes", {}).get("base"):
            raise ValueError("metadata-only edit must not create a validation plan")
        labels = pr.get("labels")
        if not isinstance(labels, list) or any(not isinstance(x, dict) or not isinstance(x.get("name"), str) for x in labels):
            raise ValueError("missing or malformed PR labels")
        author = pr.get("user", {}).get("login")
        lane = "release-validation" if author == "dependabot[bot]" or any(x["name"].lower() == "release-validation" for x in labels) else "fast"
    elif event_name == "push":
        if event.get("ref") not in ("refs/heads/main", "refs/heads/develop"):
            raise ValueError("CI push must target main/develop")
    elif event_name == "merge_group":
        if event.get("action") != "checks_requested":
            raise ValueError("unsupported merge queue event")
    elif event_name != "workflow_dispatch":
        raise ValueError("unsupported CI event")
    selected = {"policy"}
    reasons = []
    for path in paths:
        impact, reason = path_impact(path)
        selected.update(impact)
        reasons.append({"path": path, "reason": reason})
    # An empty/missing diff is never evidence that no verification is needed.
    if lane != "fast" or not paths:
        selected = set(JOBS)
    plan = {"schema": 1, "lane": lane, "jobs": {j: j in selected for j in JOBS},
            "changes": reasons}
    if prose is not None and lane == "fast":
        prose_policy().validate(prose, paths)
        plan["prose"] = prose
        plan["jobs"] = {job: job == "policy" for job in JOBS}
    if reuse is not None:
        if event_name not in ("push", "workflow_dispatch"):
            raise ValueError("only a main merge can reuse a verified tree")
        plan["reuse"] = reuse
        reused = validate_reuse(plan)
        plan["jobs"] = {job: job not in reused for job in JOBS}
    return plan


def validate_plan(plan):
    if not isinstance(plan, dict) or set(plan) - {"prose", "reuse"} != {"schema", "lane", "jobs", "changes"}:
        raise ValueError("missing or unknown plan fields")
    if type(plan["schema"]) is not int or plan["schema"] != 1 or plan["lane"] not in ("fast", "full", "release-validation"):
        raise ValueError("unsupported plan schema/lane")
    if not isinstance(plan["jobs"], dict) or set(plan["jobs"]) != set(JOBS) or any(type(v) is not bool for v in plan["jobs"].values()):
        raise ValueError("plan must declare every job with a boolean")
    if plan["jobs"]["policy"] is not True:
        raise ValueError("policy must always run")
    if not isinstance(plan["changes"], list):
        raise ValueError("invalid change evidence")
    # The only jobs a full lane may leave out are those its reuse record names;
    # CI Required proves that record again before it accepts the skip.
    reused = validate_reuse(plan) if "reuse" in plan else set()
    unselected = {job for job, selected in plan["jobs"].items() if not selected}
    if plan["lane"] != "fast" and unselected != reused:
        raise ValueError("full lanes cannot opt out of required jobs")
    if not plan["changes"] and unselected != reused:
        raise ValueError("empty change evidence requires full validation")
    for change in plan["changes"]:
        if not isinstance(change, dict) or set(change) != {"path", "reason"}:
            raise ValueError("invalid change record")
        impact, reason = path_impact(change["path"])
        if change["reason"] != reason or ("prose" not in plan and any(not plan["jobs"][j] for j in impact)):
            raise ValueError("plan suppresses changed-path requirements")

    if "prose" in plan:
        prose_policy().validate(plan["prose"], [change["path"] for change in plan["changes"]])
        if plan["lane"] != "fast" or plan["jobs"] != {job: job == "policy" for job in JOBS}:
            raise ValueError("invalid prose-only selected jobs")


def evaluate(plan, needs):
    validate_plan(plan)
    if not isinstance(needs, dict) or set(needs) != set(JOBS) | {"ci-plan"}:
        raise ValueError("missing or unexpected CI result")
    required = {"ci-plan": True, **plan["jobs"]}
    for job, selected in required.items():
        result = needs[job].get("result") if isinstance(needs[job], dict) else None
        expected = "success" if selected else "skipped"
        if result != expected:
            raise ValueError(f"{job}: expected {expected}, got {result!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan_cmd = sub.add_parser("plan")
    plan_cmd.add_argument("--event", required=True, type=Path)
    plan_cmd.add_argument("--root", type=Path, default=Path("."))
    plan_cmd.add_argument("--output", type=Path, required=True)
    plan_cmd.add_argument("--reuse-evidence", type=Path)
    evaluate_cmd = sub.add_parser("evaluate")
    evaluate_cmd.add_argument("--plan-json", default=os.environ.get("CI_PLAN", ""))
    evaluate_cmd.add_argument("--needs-json", default=os.environ.get("CI_NEEDS", ""))
    strict_cmd = sub.add_parser("require")
    strict_cmd.add_argument("--jobs", nargs="+", required=True)
    strict_cmd.add_argument("--skipped", nargs="*", default=[])
    strict_cmd.add_argument("--needs-json", default=os.environ.get("CI_NEEDS", ""))
    check_cmd = sub.add_parser("check-prose")
    check_cmd.add_argument("--plan-json", default=os.environ.get("CI_PLAN", ""))
    args = parser.parse_args()
    try:
        if args.command == "check-prose":
            plan = json.loads(args.plan_json)
            validate_plan(plan)
            verify_prose(plan)
            print("Static documentation: exact changed prose/FUNDING evidence verified (or full CI selected).")
        elif args.command == "plan":
            event = json.loads(args.event.read_text())
            event_name = os.environ["GITHUB_EVENT_NAME"]
            paths = []
            prose = None
            if event_name == "pull_request":
                pr = event["pull_request"]
                try:
                    paths = changed_paths(args.root, pr["base"]["sha"], pr["head"]["sha"])
                    prose = prose_policy().prove(args.root, pr["base"]["sha"], pr["head"]["sha"])
                    # The proof uses no-renames; a rename/copy stays conservative.
                    if prose is not None and prose["paths"] != paths:
                        prose = None
                except (ValueError, KeyError, OSError, UnicodeError, subprocess.CalledProcessError) as error:
                    print(f"::warning::Diff/prose evidence unavailable; selecting full CI: {error}", file=sys.stderr)
                    paths, prose = [], None
            reuse = None
            if args.reuse_evidence is not None:
                reuse = json.loads(args.reuse_evidence.read_text())["reuse"]
            plan = make_plan(event_name, event, paths, prose, reuse)
            validate_plan(plan)
            payload = json.dumps(plan, separators=(",", ":"))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload + "\n")
            if "GITHUB_OUTPUT" in os.environ:
                with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
                    stream.write("plan=" + payload + "\n")
                    for job, selected in plan["jobs"].items():
                        stream.write(job + "=" + str(selected).lower() + "\n")
            print(json.dumps(plan, indent=2))
        elif args.command == "evaluate":
            plan = json.loads(args.plan_json)
            validate_plan(plan)
            verify_prose(plan)
            verify_reuse(plan)
            evaluate(plan, json.loads(args.needs_json))
            if "reuse" in plan:
                print("Verified-tree reuse proven again: " + json.dumps(plan["reuse"], sort_keys=True))
            print("CI Required: every planned job succeeded; only declared non-targets skipped.")
        else:
            needs = json.loads(args.needs_json)
            all_jobs = args.jobs + args.skipped
            if len(set(all_jobs)) != len(all_jobs) or set(needs) != set(all_jobs):
                raise ValueError("missing or unexpected required result")
            for job in args.jobs:
                if not isinstance(needs[job], dict) or needs[job].get("result") != "success":
                    raise ValueError(f"{job}: required result is not success")
            for job in args.skipped:
                if not isinstance(needs[job], dict) or needs[job].get("result") != "skipped":
                    raise ValueError(f"{job}: non-target result must be skipped")
            print("All required validation jobs succeeded.")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        print(f"CI policy rejected: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
