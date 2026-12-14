#!/usr/bin/env python3
"""Reuse a pull request's validation for the identical tree on main.

A squash merge onto an unchanged base gives main the tree that the pull
request's test merge already had. Where native API evidence shows that the
latest validation of that exact pull request passed a gate on that exact tree,
main does not run the gate again.

A title is a candidate, not evidence. The merge parents, both trees, the run's
own workflow references, the complete job, step and check inventory and the
latest attempt are all read back. Anything missing, ambiguous, stale or changed
proves nothing, and every gate then runs as it did before. All transport is
read-only, and no caller waits for a proof longer than its time budget.
"""
import argparse
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


managed = _load('managed', 'ci-managed-checks.py')
adapter = _load('router_ci_adapter', 'router_ci_adapter.py')
legacy = _load('legacy', 'legacy-ci-results.py')

REPOSITORY = 'InnoSquadCorp/InnoRouter'
ROUTE = 'repos/' + REPOSITORY + '/'
WORKFLOW = '.github/workflows/ci.yml'
SHA = re.compile(r'[0-9a-f]{40}')
VALIDATION = re.compile(r'CI validation v2 pr:([1-9][0-9]*) head:([0-9a-f]{40}) '
                        r'base:([0-9a-f]{40}) source:([0-9a-f]{40}) '
                        r'release:(true|false) asan:(true|false) concurrency:(true|false)')
METADATA = re.compile(r'CI metadata-only v1 pr:([1-9][0-9]*) head:([0-9a-f]{40}) '
                      r'base:([0-9a-f]{40}) action:(labeled|unlabeled|edited) source:([0-9a-f]{40})')
# Plan job -> the workflow that implements it, standalone or called by CI.
GATES = {'core': 'principle-gates.yml', 'docc': 'docs-ci.yml', 'platforms': 'platforms.yml',
         'sanitizers': 'sanitizers.yml', 'performance': 'performance-smoke.yml',
         'migration': 'migration-smoke.yml'}
DOCUMENTATION = 'Documentation contracts'
CONSUMER = 'Exact-SHA external macro consumer'
REQUIRED = 'CI Required'
# Never reused: policy guards the plan itself and is cheap; coverage owns the
# main Codecov upload; the exact-SHA consumer's subject is the commit, which no
# pull request run could have named.
REUSABLE = ('core', 'documentation', 'docc', 'platforms', 'sanitizers', 'performance', 'migration')
REQUIRE_STEP = adapter.PRIMARY[REQUIRED]
VERIFY_STEP = 'Verify prior validation for metadata'
BRIDGE_STEP = 'Reuse original protected checks during rollout'
# The same bound as a metadata recheck: older evidence met another runner image.
MAX_AGE = timedelta(hours=24)
# Runs of one pull request event are created together; observed within 1s.
SAME_EVENT = timedelta(seconds=120)
LIMIT = 8_000_000
REQUEST_TIMEOUT = 30
# A proof reads about 60 responses, normally in about 30 seconds. CI Plan stops
# after 5 minutes, before it could record anything, so the lookup gives up well
# before that and every gate runs; a proof finished within it is used as it is.
BUDGET = timedelta(minutes=2)
# CI Required repeats the proof within its own 10-minute limit. Past this
# budget the evidence is not proven again, and CI Required fails closed.
REPROOF_BUDGET = timedelta(minutes=5)


class Ineligible(ValueError):
    """The event is not a main merge, so there is nothing to look up."""


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def positive(value):
    return type(value) is int and value > 0


def moment(value):
    require(isinstance(value, str), 'missing timestamp')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'unzoned timestamp')
    return parsed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('unexpected GitHub API redirect')


class API:
    """Read-only, bounded and scoped to this repository.

    With a budget, no request starts once it is spent, and no single wait for
    the network lasts longer than what is left of it. A response that keeps
    arriving in short pieces can still outlast the budget, so callers bound the
    whole proof with `within`.
    """

    def __init__(self, token, budget=None, clock=time.monotonic):
        self.token, self.clock = token, clock
        self.budget = None if budget is None else budget.total_seconds()
        self.deadline = None if budget is None else clock() + self.budget

    def get(self, route):
        require(route.startswith(ROUTE) and not any(c in route for c in '\r\n '), 'foreign API route')
        timeout = REQUEST_TIMEOUT
        if self.deadline is not None:
            left = self.deadline - self.clock()
            require(left > 0, f'the proof did not finish within its {self.budget:g}-second time budget')
            timeout = min(timeout, left)
        request = Request('https://api.github.com/' + route,
                          headers={'Authorization': 'Bearer ' + self.token,
                                   'Accept': 'application/vnd.github+json',
                                   'X-GitHub-Api-Version': '2022-11-28'})
        with build_opener(NoRedirect).open(request, timeout=timeout) as response:
            payload = response.read(LIMIT + 1)
        require(len(payload) <= LIMIT, 'oversized GitHub response')
        return json.loads(payload)

    def pages(self, route, key=None):
        result = []
        for page in range(1, 21):
            data = self.get(route + ('&' if '?' in route else '?') + f'per_page=100&page={page}')
            items = data if key is None else data[key]
            require(isinstance(items, list), 'malformed API page')
            result.extend(items)
            if len(items) < 100:
                require(key is None or len(result) == data['total_count'], 'incomplete API inventory')
                return result
        raise ValueError('excessive API pagination')


def within(budget, call):
    """Return call() if it finishes within budget; otherwise raise ValueError.

    The call runs in a daemon thread, so neither a response that arrives slowly
    or not at all nor a wait that no socket timeout covers can hold the caller,
    or the step's process, past the budget. A call abandoned this way is never
    used.
    """
    seconds, outcome = budget.total_seconds(), {}

    def run():
        try:
            outcome['value'] = call()
        except BaseException as error:  # Raised again in the caller below.
            outcome['error'] = error

    worker = threading.Thread(target=run, name='verified-tree proof', daemon=True)
    worker.start()
    worker.join(seconds)
    require(not worker.is_alive(), f'the proof did not finish within its {seconds:g}-second time budget')
    if 'error' in outcome:
        raise outcome['error']
    return outcome['value']


def candidate(event_name, event, env):
    """Return (commit, recovery pull request or None) for a main merge."""
    require(env.get('GITHUB_REPOSITORY') == REPOSITORY, 'unexpected repository')
    commit = env.get('GITHUB_SHA')
    on_main = env.get('GITHUB_REF') == 'refs/heads/main' and sha(commit) and isinstance(event, dict)
    if on_main and event_name == 'push':
        if (event.get('ref') == 'refs/heads/main' and event.get('after') == commit and
                not event.get('deleted') and not event.get('forced')):
            return commit, None
    elif on_main and event_name == 'workflow_dispatch':
        # Only the coordinator's recovery of a bot merge names a pull request.
        # A plain manual dispatch is a request for every gate.
        number = (event.get('inputs') or {}).get('dependabot_merge_pr')
        if isinstance(number, str) and re.fullmatch(r'[1-9][0-9]*', number):
            return commit, int(number)
    raise Ineligible('not a merge commit pushed to main')


def origin(run, workflow, head, repository_id):
    return (positive(run.get('id')) and positive(run.get('run_number')) and
            run.get('event') == 'pull_request' and run.get('head_sha') == head and
            str(run.get('path', '')).split('@')[0] == workflow['path'] and
            run.get('workflow_id') == workflow['id'] and
            (run.get('repository') or {}).get('id') == repository_id and
            (run.get('head_repository') or {}).get('id') == repository_id)


def bound_runs(api, workflow, number, head, base, tree, repository_id):
    """Bind every CI run of this head to this pull request, base and tree.

    Standalone workflow runs carry neither a title nor a merge commit, and after
    the merge the API no longer lists the pull request on any run. Every event
    that starts them also starts CI, so one CI run for another pull request,
    base or tree means their subject is unknown.
    """
    runs = api.pages(ROUTE + f"actions/workflows/{workflow['id']}/runs?head_sha={head}", 'workflow_runs')
    validations = []
    for run in runs:
        title = run.get('display_title')
        match = (VALIDATION.fullmatch(title) or METADATA.fullmatch(title)) if isinstance(title, str) else None
        require(match is not None and origin(run, workflow, head, repository_id),
                'a CI run of this head is not bound to a pull request')
        require((int(match[1]), match[2], match[3]) == (number, head, base),
                'a CI run of this head names another pull request or base')
        if match.re is VALIDATION:
            merge = api.get(ROUTE + 'git/commits/' + match[4])
            require(merge.get('sha') == match[4] and
                    [p.get('sha') for p in merge.get('parents', [])] == [base, head] and
                    (merge.get('tree') or {}).get('sha') == tree,
                    'a validation of this head tested another base or tree')
            validations.append(run)
    require(validations, 'no real validation exists for this head')
    return validations


def references(run, number, source):
    """The run itself, not its title, names the merge commit it loaded."""
    expected = {f'{REPOSITORY}/.github/workflows/{name}@{source}' for name in adapter.LEGACY}
    listed = run.get('referenced_workflows')
    require(isinstance(listed, list) and len(listed) == len(expected) and
            all(isinstance(item, dict) for item in listed) and
            {item.get('path') for item in listed} == expected and
            all(item.get('sha') == source and item.get('ref') == f'refs/pull/{number}/merge' for item in listed),
            'validation run does not reference this pull request test merge')


def attributed(run, number):
    # After the merge the API lists no pull request on the run. The binding
    # proven by bound_runs() stands in for it, for the one diagnostic step whose
    # permitted skip depends on the pull request number.
    return {**run, 'pull_requests': [{'number': number}]}


def checks(api, jobs):
    prefix = 'https://api.github.com/' + ROUTE + 'check-runs/'
    result = {}
    for job in jobs:
        url = job.get('check_run_url')
        if isinstance(url, str) and url.startswith(prefix) and url[len(prefix):].isdigit():
            result[int(url[len(prefix):])] = api.get(ROUTE + 'check-runs/' + url[len(prefix):])
    return result


def fresh(jobs, now):
    for job in jobs:
        if job.get('conclusion') == 'success':
            require(timedelta(0) <= now - moment(job.get('completed_at')) <= MAX_AGE,
                    'pull request validation is older than 24 hours or has an invalid completion time')


def inventory(jobs):
    """Expected jobs of one real validation, in either rollout shape."""
    names = [job.get('name') for job in jobs]
    require(all(isinstance(name, str) for name in names) and len(names) == len(set(names)),
            'duplicate or unnamed validation job')
    by_name = dict(zip(names, jobs))
    expected = {name: adapter.PRIMARY[name] for name in ('CI Plan', 'CI and public operations policy', REQUIRED)}
    for name in (DOCUMENTATION, CONSUMER):
        require(name in by_name, 'missing validation job: ' + name)
        expected[name] = None if by_name[name].get('conclusion') == 'skipped' else adapter.PRIMARY[name]
    ran = {}
    for filename, (caller, children) in adapter.LEGACY.items():
        ran[filename] = caller not in by_name
        if ran[filename]:
            expected.update({caller + ' / ' + child: step for child, step in children.items()})
        else:
            expected[caller] = None
    return by_name, expected, ran


def latest_standalone(api, head):
    runs = api.pages(ROUTE + f'actions/runs?head_sha={head}&event=pull_request', 'workflow_runs')
    return {path.rsplit('/', 1)[1]: run for path, run in legacy.latest_runs(runs, 'pull_request', head).items()}


def standalone(api, validations, number, head, source, repository_id, now, check_age):
    """Transition shape: the gates ran as the seven original workflows."""
    created = [moment(run.get('created_at')) for run in validations]
    evidence = []
    for filename, run in sorted(latest_standalone(api, head).items()):
        require(positive(run.get('id')) and positive(run.get('run_attempt')) and
                positive(run.get('check_suite_id')) and run.get('event') == 'pull_request' and
                run.get('head_sha') == head and (run.get('repository') or {}).get('id') == repository_id and
                (run.get('head_repository') or {}).get('id') == repository_id,
                'standalone run has a foreign origin: ' + filename)
        started = moment(run.get('created_at'))
        require(any(abs(started - other) <= SAME_EVENT for other in created),
                'standalone run does not belong to a bound validation event: ' + filename)
        jobs = api.pages(ROUTE + f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", 'jobs')
        jobs, _ = managed.validation_jobs(api, jobs, run, REPOSITORY, head, number)
        require(all(job.get('head_sha') == head for job in jobs), 'standalone job ran another head: ' + filename)
        adapter.validate_jobs(jobs, adapter.LEGACY[filename][1], attributed(run, number), head, source,
                              checks(api, jobs), REPOSITORY, require, False, number=number)
        if check_age:
            fresh(jobs, now)
        evidence.append([filename, run['id'], run['run_attempt']])
    return evidence


def prove(api, event_name, event, env, now=None, check_age=True):
    """Return the reuse record for this main commit, or raise ValueError."""
    commit_sha, recovery = candidate(event_name, event, env)
    now = now or datetime.now(timezone.utc)
    commit = api.get(ROUTE + 'git/commits/' + commit_sha)
    parents = [p.get('sha') for p in commit.get('parents', [])]
    tree = (commit.get('tree') or {}).get('sha')
    require(commit.get('sha') == commit_sha and len(parents) == 1 and sha(parents[0]) and sha(tree),
            'main commit is not a single-parent squash merge')
    base = parents[0]
    require(event_name != 'push' or event.get('before') == base, 'push did not advance main by exactly this commit')

    pulls = api.pages(ROUTE + f'commits/{commit_sha}/pulls')
    require(len(pulls) == 1 and isinstance(pulls[0], dict) and positive(pulls[0].get('number')),
            'commit was not introduced by exactly one pull request')
    number = pulls[0]['number']
    require(recovery is None or recovery == number, 'recovery names another pull request')
    pr = api.get(ROUTE + f'pulls/{number}')
    target, origin_branch = pr.get('base') or {}, pr.get('head') or {}
    repository_id = (target.get('repo') or {}).get('id')
    head = origin_branch.get('sha')
    require(pr.get('number') == number and pr.get('state') == 'closed' and pr.get('merged') is True and
            pr.get('merge_commit_sha') == commit_sha and target.get('ref') == 'main' and
            target.get('sha') == base and (target.get('repo') or {}).get('full_name') == REPOSITORY and
            positive(repository_id) and (origin_branch.get('repo') or {}).get('id') == repository_id and
            sha(head) and head != commit_sha,
            'not a same-repository pull request squash-merged onto its validated base')

    workflow = api.get(ROUTE + 'actions/workflows/ci.yml')
    require(workflow.get('path') == WORKFLOW and workflow.get('state') == 'active' and positive(workflow.get('id')),
            'wrong CI workflow identity')
    validations = bound_runs(api, workflow, number, head, base, tree, repository_id)
    listed = max(validations, key=lambda r: r['run_number'])
    run = api.get(ROUTE + f"actions/runs/{listed['id']}")
    stable = ('id', 'run_number', 'workflow_id', 'path', 'event', 'head_sha', 'display_title')
    require(all(run.get(key) == listed.get(key) for key in stable) and
            origin(run, workflow, head, repository_id) and run.get('status') == 'completed' and
            run.get('conclusion') == 'success' and positive(run.get('run_attempt')) and
            positive(run.get('check_suite_id')), 'latest validation of this head has not succeeded')
    title = VALIDATION.fullmatch(run['display_title'])
    source, release = title[4], title[5] == 'true'
    references(run, number, source)

    jobs = api.pages(ROUTE + f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", 'jobs')
    jobs, _ = managed.validation_jobs(api, jobs, run, REPOSITORY, head, number)
    require(all(job.get('head_sha') == head for job in jobs), 'validation job ran another head')
    by_name, expected, ran = inventory(jobs)
    steps = [step for step in by_name[REQUIRED].get('steps', []) if isinstance(step, dict)]
    conclusion = {step.get('name'): step.get('conclusion') for step in steps}
    require(len(conclusion) == len(steps) and conclusion.get(REQUIRE_STEP) == 'success' and
            conclusion.get(VERIFY_STEP) == 'skipped' and conclusion.get(BRIDGE_STEP) in ('success', 'skipped'),
            'validation did not evaluate its real required gate')
    # The bridge runs only while the original workflows do the work themselves.
    aggregate = conclusion[BRIDGE_STEP] == 'skipped'
    require(aggregate or not any(ran.values()), 'transition validation also ran aggregate gates')
    adapter.validate_jobs(jobs, expected, attributed(run, number), head, source, checks(api, jobs),
                          REPOSITORY, require, aggregate, number=number)
    if check_age:
        fresh(jobs, now)

    gates = {'documentation'} if by_name[DOCUMENTATION].get('conclusion') == 'success' else set()
    evidence = []
    if aggregate:
        # Product-scoped builds may narrow an ordinary pull request's platform
        # builds, and nothing in the API records that they did. Only a lane
        # that the build script itself keeps full proves main's platforms gate.
        full_builds = release or (pr.get('user') or {}).get('login') == 'dependabot[bot]'
        gates.update(job for job, filename in GATES.items()
                     if ran[filename] and (job != 'platforms' or full_builds))
    else:
        # Standalone jobs ran, so the aggregate variable was off and product
        # scope, which requires it, could not narrow any build.
        evidence = standalone(api, validations, number, head, source, repository_id, now, check_age)
        gates.update(GATES)
    require(gates, 'the pull request validated no reusable gate')

    # Re-read: a rerun or a newer validation must not be hidden by this proof.
    final = api.get(ROUTE + f"actions/runs/{run['id']}")
    require(all(final.get(key) == run.get(key) for key in stable + ('run_attempt', 'status', 'conclusion',
                                                                    'check_suite_id', 'referenced_workflows')),
            'validation changed during proof')
    # Every run is bound again; a metadata recheck that merely finishes in the
    # meantime changes nothing this proof rests on.
    current = bound_runs(api, workflow, number, head, base, tree, repository_id)
    require(max(current, key=lambda r: r['run_number'])['id'] == run['id'],
            'a newer validation of this head appeared during proof')
    if not aggregate:
        require(sorted([name, r.get('id'), r.get('run_attempt')] for name, r in latest_standalone(api, head).items())
                == evidence, 'standalone evidence changed during proof')
    return {'pr': number, 'head': head, 'base': base, 'merge': source, 'commit': commit_sha, 'tree': tree,
            'run': run['id'], 'attempt': run['run_attempt'], 'runs': evidence,
            'jobs': [job for job in REUSABLE if job in gates]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    find = sub.add_parser('find')
    find.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    document, main_merge = {'reuse': None}, True
    try:
        event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        document['reuse'] = record = within(BUDGET, lambda: prove(
            API(os.environ.get('GH_TOKEN', ''), budget=BUDGET), os.environ.get('GITHUB_EVENT_NAME'), event, os.environ))
        message = (f"Verified-tree reuse: tree {record['tree']} already passed {', '.join(record['jobs'])} "
                   f"in pull request {record['pr']} (CI run {record['run']}, attempt {record['attempt']}).")
    except Ineligible as error:
        document['reason'], main_merge = str(error), False
        message = 'No verified-tree lookup: ' + str(error) + '.'
    except Exception as error:  # No proof is never an error here: every gate runs.
        document['reason'] = str(error) or type(error).__name__
        message = 'No verified-tree reuse; every gate runs: ' + document['reason']
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, sort_keys=True) + '\n')
    print(message)
    if main_merge and os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write(message + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
