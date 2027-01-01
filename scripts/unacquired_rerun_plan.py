"""Rules for rerunning CI jobs that GitHub never assigned to a runner.

Selection only: no authentication, no API call and no write. The trusted
executor (unacquired_rerun.py) reads every input from the API and re-reads the
pull request and the run immediately before each rerun request.

GitHub's only rerun for several jobs, rerun-failed-jobs, reruns every job of a
run that did not succeed, together with the jobs that depend on them. A run is
therefore rerun as a whole or not at all: one job that ran a step and did not
succeed leaves the run to a person.
"""
from datetime import datetime, timedelta
import re

REPOSITORY = 'InnoSquadCorp/InnoRouter'
APP = 15368
# The failure annotation GitHub leaves on a job no hosted runner took. A queued
# job that was cancelled on purpose has the same job fields (cancelled, no
# runner, no steps) and another annotation, such as "The run was canceled by
# @login.", so the annotation is what tells them apart.
ANNOTATION = 'The job was not acquired by Runner of type hosted even after multiple attempts'
ANNOTATION_LEVELS = {'notice', 'warning', 'failure'}
# Attempts of one run, counting those a person started. PR #110's platforms run
# needed its fifth attempt on 2026-12-24; GitHub itself stops at 50 reruns.
MAX_ATTEMPTS = 5
# The bound of a metadata recheck and of verified-tree reuse.
MAX_AGE = timedelta(hours=24)

CI = '.github/workflows/ci.yml'
# The original workflows the transition bridge (legacy-ci-results.py) requires.
LEGACY = tuple('.github/workflows/' + name for name in (
    'principle-gates.yml', 'docs-ci.yml', 'coverage.yml', 'migration-smoke.yml',
    'performance-smoke.yml', 'sanitizers.yml', 'platforms.yml'))
# Not a gate: its runs are rerun, and no other rerun waits for them.
OPTIONAL = ('.github/workflows/swift-floor.yml',)
WORKFLOWS = (CI,) + LEGACY + OPTIONAL

DEPENDENCIES = 'Require exact planned dependencies'
BRIDGE = 'Reuse original protected checks during rollout'
METADATA_STEP = 'Verify prior validation for metadata'
MATRIX = 'Require every matrix'
REQUIRED = 'CI Required'
# Jobs that only report the results of other jobs, with the step that does it.
# They run steps, and GitHub reruns them with the jobs they depend on. Next to
# an unacquired job, one may have failed in that step and nowhere else.
AGGREGATES = {
    CI: {REQUIRED: DEPENDENCIES,
         'CI platforms / Platforms Required': MATRIX,
         'CI sanitizers / Sanitizers Required': MATRIX},
    '.github/workflows/platforms.yml': {'Platforms Required': MATRIX},
    '.github/workflows/sanitizers.yml': {'Sanitizers Required': MATRIX},
}

BOT = {'login': 'dependabot[bot]', 'id': 49699333, 'type': 'Bot'}
SHA = re.compile(r'[0-9a-f]{40}')
BINDING = r'pr:([1-9][0-9]*) head:([0-9a-f]{40}) base:([0-9a-f]{40}) '
VALIDATION = re.compile('CI validation v2 ' + BINDING + r'source:([0-9a-f]{40}) '
                        r'release:(?:true|false) asan:(?:true|false) concurrency:(?:true|false)')
METADATA = re.compile('CI metadata-only v1 ' + BINDING + r'action:(?:labeled|unlabeled|edited) source:([0-9a-f]{40})')


class Ineligible(Exception):
    """An expected reason to leave a run alone. Malformed evidence is a ValueError."""


def positive(value):
    return type(value) is int and value > 0


def at(value, *keys):
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('missing run timestamp')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timestamp must be timezone aware')
    return parsed


def workflow(run):
    return str(run.get('path', '')).split('@')[0]


def bot(pr):
    return all(at(pr, 'user', key) == value for key, value in BOT.items())


def failed(run):
    return run.get('status') == 'completed' and run.get('conclusion') == 'failure'


def succeeded(run):
    return run.get('status') == 'completed' and run.get('conclusion') == 'success'


def check_id(job):
    """The check run GitHub created for a job, from the job's own link to it."""
    prefix = f'https://api.github.com/repos/{REPOSITORY}/check-runs/'
    url = job.get('check_run_url')
    if not isinstance(url, str) or not url.startswith(prefix) or not re.fullmatch(r'[1-9][0-9]*', url[len(prefix):]):
        return None
    return int(url[len(prefix):])


def unassigned(job):
    """The job fields of a job no runner took. A cancelled queued job has them too."""
    return (job.get('status') == 'completed' and job.get('conclusion') == 'cancelled' and
            job.get('steps') == [] and
            type(job.get('runner_id')) is int and job['runner_id'] == 0 and job.get('runner_name') == '')


def unacquired(job, run, check, annotations):
    """Whether GitHub itself reports that no hosted runner took this job."""
    if not unassigned(job) or not isinstance(check, dict) or not isinstance(annotations, list):
        return False
    if not all(isinstance(a, dict) and a.get('annotation_level') in ANNOTATION_LEVELS for a in annotations):
        return False
    failures = [a for a in annotations if a['annotation_level'] == 'failure']
    return (positive(job.get('id')) and positive(run.get('check_suite_id')) and
            check_id(job) is not None and check.get('id') == check_id(job) and
            at(check, 'app', 'id') == APP and check.get('name') == job.get('name') and
            at(check, 'check_suite', 'id') == run['check_suite_id'] and
            check.get('status') == 'completed' and check.get('conclusion') == 'cancelled' and
            check.get('details_url') == f'https://github.com/{REPOSITORY}/actions/runs/{run["id"]}/job/{job["id"]}' and
            # Every annotation was read, and the only failure is GitHub's own.
            at(check, 'output', 'annotations_count') == len(annotations) and
            len(failures) == 1 and failures[0].get('message') == ANNOTATION)


def consequence(job, step):
    """Whether a reporting job ran, and failed in its reporting step and nowhere else."""
    steps = job.get('steps')
    if (job.get('status') != 'completed' or job.get('conclusion') != 'failure' or
            not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps)):
        return False
    unsuccessful = [s for s in steps if s.get('conclusion') not in ('success', 'skipped')]
    return (all(s.get('status') == 'completed' for s in steps) and len(unsuccessful) == 1 and
            unsuccessful[0].get('name') == step and unsuccessful[0].get('conclusion') == 'failure')


def partition(run, jobs):
    """Split an attempt's jobs into those no runner took and the other unsuccessful ones."""
    if not isinstance(jobs, list) or not jobs or not all(isinstance(job, dict) for job in jobs):
        raise ValueError('missing job inventory')
    waiting, others = [], []
    for job in jobs:
        if job.get('run_id') != run['id'] or job.get('run_attempt') != run['run_attempt']:
            raise ValueError('job belongs to another run or attempt')
        if job.get('status') == 'completed' and job.get('conclusion') in ('success', 'skipped'):
            continue
        (waiting if unassigned(job) else others).append(job)
    return waiting, others


def alone_step(path, others, alone):
    """The step of a lone failed CI Required that justifies a rerun with no unacquired job."""
    if path != CI or len(others) != 1 or others[0].get('name') != REQUIRED:
        return None
    return next((step for step in alone if consequence(others[0], step)), None)


def evidence_needed(path, run, jobs, alone=()):
    """The jobs whose check run and annotations decide the verdict.

    Raises Ineligible before any of that evidence is read when a job that ran
    already rules the rerun out."""
    waiting, others = partition(run, jobs)
    if not waiting:
        if alone_step(path, others, alone) is None:
            raise Ineligible('no unacquired job')
        return []
    for job in others:
        step = AGGREGATES.get(path, {}).get(job.get('name'))
        if step is None or not consequence(job, step):
            raise Ineligible(f'a job ran and did not succeed: {job.get("name")}')
    return waiting


def verdict(path, run, jobs, evidence, alone=()):
    """Why the run's latest attempt may be rerun; raises Ineligible otherwise.

    evidence maps a job id to (check run, annotations). alone lists the
    CI Required steps that justify a rerun when no job of the run is unacquired:
    the bridge once the original workflows pass, the metadata verifier once the
    validation passes."""
    waiting = evidence_needed(path, run, jobs, alone)
    for job in waiting:
        proof = evidence.get(job.get('id'))
        if not isinstance(proof, tuple) or len(proof) != 2 or not unacquired(job, run, *proof):
            raise Ineligible(f'a job was cancelled without the unacquired annotation: {job.get("name")}')
    _, others = partition(run, jobs)
    return {'unacquired': sorted(job['name'] for job in waiting),
            'consequences': sorted(job['name'] for job in others)}


def limit(run, now):
    """Why the run is past its automatic reruns, if it is."""
    if run['run_attempt'] >= MAX_ATTEMPTS:
        return f'run already has {run["run_attempt"]} attempts'
    age = now - timestamp(run.get('created_at'))
    if age < timedelta(0):
        raise ValueError('run was created in the future')
    if age > MAX_AGE:
        return 'run was created more than 24 hours ago'
    return None


def identified(runs):
    if not all(positive(run.get('id')) and positive(run.get('run_number')) and positive(run.get('run_attempt'))
               for run in runs):
        raise ValueError('invalid run identity')
    return runs


def newest(runs):
    return max(runs, key=lambda run: (run['run_number'], run['id']))


def bound(run, pr, repository):
    """A pull_request run of an allowlisted workflow, linked to exactly this pull request and head."""
    if not isinstance(run, dict):
        return False
    links = run.get('pull_requests')
    head = pr['head']['sha']
    return (workflow(run) in WORKFLOWS and run.get('event') == 'pull_request' and
            run.get('head_sha') == head and at(run, 'repository', 'id') == repository['id'] and
            at(run, 'head_repository', 'id') == repository['id'] and
            isinstance(links, list) and len(links) == 1 and at(links[0], 'number') == pr['number'] and
            at(links[0], 'head', 'sha') == head and at(links[0], 'base', 'sha') == pr['base']['sha'])


def candidate(run, stage, alone=()):
    return {'run': run, 'workflow': workflow(run), 'stage': stage, 'alone': tuple(alone)}


def pull_request(pr, repository, main_sha, runs, now, aggregate_active=False):
    """The runs of an open pull request's head worth assessing, and why others are not.

    The original workflows come first. The validation run follows once they all
    pass, because its bridge fails as soon as one of them has failed, and a
    failed metadata-only run follows once the validation passes."""
    if not isinstance(pr, dict) or not positive(pr.get('number')) or not positive(at(repository, 'id')):
        raise ValueError('malformed pull request')
    head, base = at(pr, 'head', 'sha'), at(pr, 'base', 'sha')
    if not all(isinstance(value, str) and SHA.fullmatch(value) for value in (head, base, main_sha)):
        raise ValueError('malformed pull request head, base or main')
    if not isinstance(runs, list):
        raise ValueError('missing run inventory')

    def stop(reason):
        return {'candidates': [], 'skipped': [reason]}

    if pr.get('state') != 'open':
        return stop('pull request is not open')
    if at(pr, 'base', 'ref') != 'main' or at(pr, 'base', 'repo', 'id') != repository['id']:
        return stop('pull request does not target main')
    if at(pr, 'head', 'repo', 'id') != repository['id']:
        return stop('pull request head is in another repository')
    if pr.get('mergeable') is not True:
        return stop('conflict or unknown mergeability')
    if base != main_sha:
        return stop('main moved since this head was validated; a fresh CI run is required')

    mine = identified([run for run in runs if bound(run, pr, repository)])
    ci = [run for run in mine if workflow(run) == CI]
    bindings = {}
    for run in ci:
        title = str(run.get('display_title', ''))
        real, recheck = VALIDATION.fullmatch(title), METADATA.fullmatch(title)
        if real is None and recheck is None:
            return stop('a CI run of this head has no recognized binding in its title')
        bindings[run['id']] = ('validation', real.groups()) if real else ('metadata', recheck.groups())
    validations = [run for run in ci if bindings[run['id']][0] == 'validation']
    if not validations:
        return stop('no validation run for this head')
    validation = newest(validations)
    # The validation names the test merge it ran on. A rerun runs on that same
    # commit, and the bridge rejects it once the pull request has another one.
    binding = (str(pr['number']), head, base, pr.get('merge_commit_sha'))
    if bindings[validation['id']][1] != binding:
        return stop('the test merge changed since the latest validation; a fresh CI run is required')

    candidates, skipped = [], []

    def offer(run, stage, alone=()):
        reason = limit(run, now)
        if reason:
            skipped.append(f'{workflow(run)}: {reason}')
        else:
            candidates.append(candidate(run, stage, alone))

    latest = {}
    for path in LEGACY + OPTIONAL:
        matching = [run for run in mine if workflow(run) == path]
        if matching:
            latest[path] = newest(matching)
            if failed(latest[path]):
                offer(latest[path], 'original')

    # ci.yml's concurrency group is shared by the pull request's CI runs, so a
    # rerun that enters it could cancel one that is still running.
    busy = any(run.get('status') != 'completed' for run in ci)
    last = newest(ci)
    if failed(validation):
        if busy:
            skipped.append('CI is still running for this head')
        elif not aggregate_active and not all(path in latest and succeeded(latest[path]) for path in LEGACY):
            skipped.append('the validation run waits for the original workflows to pass')
        else:
            # While pull requests run their gates through CI itself, the bridge
            # step does not run, and only an unacquired job justifies a rerun.
            offer(validation, 'validation', () if aggregate_active else (BRIDGE,))
    elif succeeded(validation) and last is not validation and failed(last):
        if bot(pr):
            # The coordinator rejects a metadata-only run that failed in any
            # attempt, so a rerun would not unblock a Dependabot pull request.
            skipped.append('a failed metadata-only run on a Dependabot pull request is left alone')
        elif busy:
            skipped.append('CI is still running for this head')
        elif bindings[last['id']][1] != binding:
            skipped.append('the failed metadata-only run names another test merge')
        else:
            offer(last, 'metadata', (METADATA_STEP,))
    return {'candidates': candidates, 'skipped': skipped}


def main_branch(main_sha, repository, runs, now):
    """The newest CI run of main's current commit, if it failed."""
    if not isinstance(main_sha, str) or not SHA.fullmatch(main_sha) or not positive(at(repository, 'id')):
        raise ValueError('malformed main commit')
    if not isinstance(runs, list):
        raise ValueError('missing run inventory')
    mine = identified([run for run in runs if isinstance(run, dict) and workflow(run) == CI and
                       run.get('event') in ('push', 'workflow_dispatch') and
                       run.get('head_branch') == 'main' and run.get('head_sha') == main_sha and
                       at(run, 'repository', 'id') == repository['id'] and
                       at(run, 'head_repository', 'id') == repository['id']])
    if not mine or not failed(newest(mine)):
        return {'candidates': [], 'skipped': []}
    if any(run.get('status') != 'completed' for run in mine):
        return {'candidates': [], 'skipped': ['CI is still running on main']}
    reason = limit(newest(mine), now)
    if reason:
        return {'candidates': [], 'skipped': [f'{CI}: {reason}']}
    return {'candidates': [candidate(newest(mine), 'main')], 'skipped': []}
