#!/usr/bin/env python3
"""Trusted executor: rerun the failed jobs of CI runs whose jobs no runner took.

It runs only from main's own workflow file. Workflow completions, the hourly
schedule and manual dispatch wake it; it reads no event payload, and each run
re-reads main's head and every open pull request against main from the API.
It is a dry run unless the trusted job passes --apply. The one write is
POST .../actions/runs/<id>/rerun-failed-jobs, sent only after main, the pull
request and the run were read again. It never downloads pull request code,
artifacts or logs.
"""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.request


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


plan = load('unacquired_rerun_plan', 'unacquired_rerun_plan.py')
managed = load('managed', 'ci-managed-checks.py')

REPOSITORY = plan.REPOSITORY
PREFIX = 'repos/' + REPOSITORY
WORKFLOW = '.github/workflows/unacquired-rerun.yml'
# workflow_run is a wake-up only: the ref and workflow_ref checks keep each of
# these events on main's own workflow file, and no payload is read.
EVENTS = {'workflow_run', 'schedule', 'workflow_dispatch'}
PAGES = 10
RESPONSE_LIMIT = 8 * 1024 * 1024
# What must be unchanged between the plan and the rerun request.
IDENTITY = (('state',), ('head', 'sha'), ('base', 'sha'), ('base', 'ref'), ('merge_commit_sha',), ('mergeable',))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('unexpected GitHub API redirect')


def permitted(method, path):
    """The whole API surface: reads of this repository and one kind of write."""
    if (method not in ('GET', 'POST') or not isinstance(path, str) or
            not (path == PREFIX or path.startswith(PREFIX + '/')) or
            '..' in path or any(character.isspace() for character in path)):
        raise ValueError('foreign API operation')
    if method == 'POST' and not re.fullmatch(re.escape(PREFIX) + r'/actions/runs/[1-9][0-9]*/rerun-failed-jobs', path):
        raise ValueError("only a rerun of one run's failed jobs may be requested")


class API:
    def __init__(self, repository, token):
        if repository != REPOSITORY or not token:
            raise ValueError('repository and token required')
        self.token = token

    def request(self, method, path):
        permitted(method, path)
        request = urllib.request.Request(
            'https://api.github.com/' + path, method=method, data=b'{}' if method == 'POST' else None,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                     'Content-Type': 'application/json', 'X-GitHub-Api-Version': '2022-11-28'})
        with urllib.request.build_opener(NoRedirect).open(request, timeout=30) as response:
            if response.status != (201 if method == 'POST' else 200):
                raise ValueError('unexpected GitHub API status')
            raw = response.read(RESPONSE_LIMIT + 1)
            if len(raw) > RESPONSE_LIMIT:
                raise ValueError('oversized API response')
            return json.loads(raw) if raw else {}

    def get(self, path):
        return self.request('GET', path)

    def post(self, path):
        return self.request('POST', path)

    def pages(self, path, key=None):
        results = []
        for page in range(1, PAGES + 1):
            data = self.get(path + ('&' if '?' in path else '?') + f'per_page=100&page={page}')
            items = data if key is None else plan.at(data, key)
            if not isinstance(items, list):
                raise ValueError('malformed API page')
            results.extend(items)
            if len(items) < 100:
                if key is not None and data.get('total_count') != len(results):
                    raise ValueError('incomplete API inventory')
                return results
        raise ValueError('API inventory exceeds its page limit')


def validate_context(context):
    if context.get('event_name') not in EVENTS:
        raise ValueError('trusted completion, schedule or dispatch event required')
    if context.get('repository') != REPOSITORY or context.get('ref') != 'refs/heads/main':
        raise ValueError('trusted default-branch context required')
    if context.get('workflow_ref') != REPOSITORY + '/' + WORKFLOW + '@refs/heads/main':
        raise ValueError('untrusted workflow source')
    sha = context.get('source_sha')
    if not isinstance(sha, str) or not plan.SHA.fullmatch(sha) or context.get('checkout_sha') != sha:
        raise ValueError('checkout must equal immutable trusted workflow source')


def describe(error):
    # A non-secret diagnostic: never a response body, a header or a token.
    if isinstance(error, urllib.error.HTTPError):
        return f'GitHub API returned HTTP {error.code}'
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return f'{type(error).__name__}: {error}'
    return type(error).__name__


def main_head(api):
    sha = plan.at(api.get(PREFIX + '/git/ref/heads/main'), 'object', 'sha')
    if not isinstance(sha, str) or not plan.SHA.fullmatch(sha):
        raise ValueError('missing main commit')
    return sha


def pull(api, number):
    pr = api.get(f'{PREFIX}/pulls/{number}')
    if isinstance(pr, dict) and pr.get('state') == 'open' and pr.get('mergeable') is None:
        # GitHub computes mergeability in the background: one bounded re-read.
        pr = api.get(f'{PREFIX}/pulls/{number}')
    return pr


def open_heads(api):
    """Number and head of every open pull request against main, from the listing."""
    heads = {}
    for row in api.pages(PREFIX + '/pulls?state=open&base=main'):
        number, head = plan.at(row, 'number'), plan.at(row, 'head', 'sha')
        if not plan.positive(number) or not isinstance(head, str) or not plan.SHA.fullmatch(head):
            raise ValueError('malformed pull request listing')
        heads[number] = head
    return sorted(heads.items())


def request_rerun(api, main_sha, pr, run, entry, report):
    """Read main, the pull request and the run again, then ask for the rerun once."""
    route = f'{PREFIX}/actions/runs/{run["id"]}'
    current = api.get(route)
    moved = main_head(api) != main_sha
    if pr is not None:
        live = pull(api, pr['number'])
        moved = moved or any(plan.at(live, *keys) != plan.at(pr, *keys) for keys in IDENTITY)
    if (moved or current.get('id') != run['id'] or current.get('run_attempt') != run['run_attempt'] or
            current.get('head_sha') != run.get('head_sha') or not plan.failed(current)):
        report['changed'].append(entry)
        return
    try:
        api.post(route + '/rerun-failed-jobs')
    except (OSError, ValueError) as error:
        # Unknown outcome: read back once, never send the request again.
        observed = api.get(route)
        if observed.get('run_attempt') == run['run_attempt'] and observed.get('status') == 'completed':
            raise ValueError('rerun request not confirmed (' + describe(error) + '); not retried') from error
    report['requested'].append(entry)


def inspect(api, repository, main_sha, number, head, now, aggregate_active, apply, report):
    label = 'main' if number is None else f'#{number}'
    if number is None:
        runs = api.pages(f'{PREFIX}/actions/workflows/ci.yml/runs?branch=main&head_sha={main_sha}', 'workflow_runs')
        pr, head = None, main_sha
        selection = plan.main_branch(main_sha, repository, runs, now)
    else:
        runs = api.pages(f'{PREFIX}/actions/runs?head_sha={head}&event=pull_request', 'workflow_runs')
        if not any(isinstance(run, dict) and plan.workflow(run) in plan.WORKFLOWS and plan.failed(run) for run in runs):
            return
        pr = pull(api, number)
        selection = plan.pull_request(pr, repository, main_sha, runs, now, aggregate_active)
        head = plan.at(pr, 'head', 'sha')
    report['skipped'].extend({'target': label, 'reason': reason} for reason in selection['skipped'])
    for item in selection['candidates']:
        run = item['run']
        entry = {'target': label, 'run_id': run['id'], 'attempt': run['run_attempt'],
                 'workflow': item['workflow'], 'stage': item['stage']}
        try:
            jobs = api.pages(f'{PREFIX}/actions/runs/{run["id"]}/attempts/{run["run_attempt"]}/jobs', 'jobs')
            # The coordinator's Ready check can be listed among a run's jobs.
            jobs, _ = managed.validation_jobs(api, jobs, run, REPOSITORY, head, number)
            evidence = {}
            for job in plan.evidence_needed(item['workflow'], run, jobs, item['alone']):
                identity = plan.check_id(job)
                if identity is None:
                    break
                evidence[job.get('id')] = (api.get(f'{PREFIX}/check-runs/{identity}'),
                                           api.get(f'{PREFIX}/check-runs/{identity}/annotations?per_page=100'))
                if not plan.unacquired(job, run, *evidence[job.get('id')]):
                    # One job cancelled for another reason settles the run: read no more.
                    break
            entry.update(plan.verdict(item['workflow'], run, jobs, evidence, item['alone']))
            report['planned'].append(entry)
            if apply:
                request_rerun(api, main_sha, pr, run, entry, report)
        except plan.Ineligible as error:
            report['skipped'].append({**entry, 'reason': str(error)})
        except (ValueError, KeyError, TypeError, OSError) as error:
            # Fail closed for this run only; the job still fails after the others.
            report['rejected'].append({**entry, 'reason': describe(error)})


def execute(context, api, apply=False, now=None, aggregate_active=False):
    validate_context(context)
    if apply and context.get('enable_writes') != 'enabled':
        raise ValueError('reruns are not enabled')
    now = now or datetime.now(timezone.utc)
    repository = api.get(PREFIX)
    if (repository.get('full_name') != REPOSITORY or not plan.positive(repository.get('id')) or
            repository.get('default_branch') != 'main'):
        raise ValueError('repository authority changed')
    main_sha = main_head(api)
    report = {'dry_run': not apply, 'repository': REPOSITORY, 'main': main_sha, 'targets': [],
              'planned': [], 'requested': [], 'changed': [], 'skipped': [], 'rejected': []}
    for number, head in [(None, main_sha)] + open_heads(api):
        label = 'main' if number is None else f'#{number}'
        report['targets'].append(label)
        try:
            inspect(api, repository, main_sha, number, head, now, aggregate_active, apply, report)
        except (ValueError, KeyError, TypeError, OSError) as error:
            # Fail closed for this target only; the job still fails after the others.
            report['rejected'].append({'target': label, 'reason': describe(error)})
    return report


def summary(report):
    lines = ['### Unacquired job rerun', '',
             ('Dry run: nothing was rerun.' if report['dry_run'] else
              f'Rerun requested for {len(report["requested"])} run(s).'), '']
    for title, key in (('Would rerun' if report['dry_run'] else 'Assessed as unacquired', 'planned'),
                       ('Changed before the request', 'changed'), ('Left alone', 'skipped'), ('Rejected', 'rejected')):
        if report[key]:
            lines.append(f'**{title}**')
            lines.extend('- `' + json.dumps(item, sort_keys=True) + '`' for item in report[key])
            lines.append('')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    context = {'event_name': os.environ.get('GITHUB_EVENT_NAME'), 'repository': os.environ.get('GITHUB_REPOSITORY'),
               'ref': os.environ.get('GITHUB_REF'), 'workflow_ref': os.environ.get('GITHUB_WORKFLOW_REF'),
               'source_sha': os.environ.get('RERUN_SOURCE_SHA'),
               'checkout_sha': subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip(),
               'enable_writes': os.environ.get('RERUN_ENABLE_WRITES')}
    report = execute(context, API(REPOSITORY, os.environ.get('GH_TOKEN')), args.apply,
                     aggregate_active=os.environ.get('RERUN_AGGREGATE_ACTIVE') == 'true')
    print(json.dumps(report, indent=2))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write(summary(report))
    if report['rejected']:
        raise SystemExit('unacquired rerun rejected ' + ', '.join(item['target'] for item in report['rejected']))


if __name__ == '__main__':
    main()
