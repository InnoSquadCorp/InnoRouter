"""The trusted executor: what it reads, the one request it may send, and when it refuses."""
import copy
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = load('unacquired_rerun', ROOT / 'scripts/unacquired_rerun.py')
# Fixtures only: a module attribute is not collected as a test case.
f = load('unacquired_rerun_fixtures', Path(__file__).with_name('test_unacquired_rerun_plan.py'))
routing = load('event_routing', Path(__file__).with_name('test_ci_event_routing.py'))
p = m.plan
HEAD, BASE, MERGE, OTHER = f.HEAD, f.BASE, f.MERGE, f.OTHER
NOW = f.NOW
WORKFLOW = '.github/workflows/unacquired-rerun.yml'
SOURCE = 'e' * 40
PAGE = re.compile(r'[?&]per_page=100&page=([1-9][0-9]*)$')


class FakeAPI(m.API):
    """GitHub as the executor sees it. Only request() is replaced."""

    def __init__(self):
        self.repository = dict(f.REPOSITORY)
        self.main = BASE
        self.prs, self.runs, self.jobs, self.checks, self.annotations = {}, [], {}, {}, {}
        self.calls, self.failure, self.before, self.accept = [], None, None, True

    def add(self, run, jobs):
        self.runs.append(run)
        self.set_jobs(run, jobs)
        return run

    def set_jobs(self, run, jobs):
        """The jobs of the run's attempt, each unassigned one with GitHub's unacquired annotation."""
        self.jobs[run['id'], run['run_attempt']] = jobs
        for job in jobs:
            if p.unassigned(job):
                self.checks[job['id']], self.annotations[job['id']] = f.proof(run, job)

    def run(self, identity):
        return next(run for run in self.runs if run['id'] == identity)

    @property
    def posts(self):
        return [path for method, path in self.calls if method == 'POST']

    def request(self, method, path):
        m.permitted(method, path)
        self.calls.append((method, path))
        if self.before:
            self.before(self, method, path)
        route = path[len(m.PREFIX):]
        if method == 'POST':
            if self.failure:
                raise self.failure
            if self.accept:
                run = self.run(int(route.split('/')[3]))
                run.update(run_attempt=run['run_attempt'] + 1, status='queued', conclusion=None)
            return {}
        if route == '':
            return copy.deepcopy(self.repository)
        if route == '/git/ref/heads/main':
            return {'ref': 'refs/heads/main', 'object': {'sha': self.main, 'type': 'commit'}}
        if route.startswith('/pulls?state=open&base=main&'):
            rows = [pr for pr in self.prs.values() if pr['state'] == 'open']
            return self.paged(path, rows)
        if re.fullmatch(r'/pulls/[0-9]+', route):
            return copy.deepcopy(self.prs[int(route.rsplit('/', 1)[1])])
        if route.startswith('/actions/workflows/ci.yml/runs?branch=main&head_sha='):
            sha = route.split('head_sha=')[1].split('&')[0]
            return self.paged(path, [run for run in self.runs if run['head_sha'] == sha and run['head_branch'] == 'main' and
                                     p.workflow(run) == p.CI], 'workflow_runs')
        if route.startswith('/actions/runs?head_sha='):
            sha = route.split('head_sha=')[1].split('&')[0]
            self.assert_event = route.split('&event=')[1].split('&')[0]
            return self.paged(path, [run for run in self.runs if run['head_sha'] == sha and run['event'] == 'pull_request'],
                              'workflow_runs')
        found = re.fullmatch(r'/actions/runs/([0-9]+)/attempts/([0-9]+)/jobs\?per_page=100&page=[0-9]+', route)
        if found:
            return self.paged(path, self.jobs[int(found[1]), int(found[2])], 'jobs')
        found = re.fullmatch(r'/actions/runs/([0-9]+)', route)
        if found:
            return copy.deepcopy(self.run(int(found[1])))
        found = re.fullmatch(r'/check-runs/([0-9]+)', route)
        if found:
            return copy.deepcopy(self.checks[int(found[1])])
        found = re.fullmatch(r'/check-runs/([0-9]+)/annotations\?per_page=100', route)
        if found:
            return copy.deepcopy(self.annotations[int(found[1])])
        raise AssertionError('unexpected API path ' + path)

    def paged(self, path, rows, key=None):
        number = int(PAGE.search(path)[1])
        page = copy.deepcopy(rows[(number - 1) * 100:number * 100])
        return page if key is None else {'total_count': len(rows), key: page}


def green(run, *names):
    return [f.job(run, name) for name in names]


def skipped(run, name):
    return f.job(run, name, 'skipped', steps=[], runner_id=None, runner_name=None)


class Scenario(unittest.TestCase):
    """PR #55: thread sanitizer was never acquired, so the validation's bridge failed."""

    def setUp(self):
        self.api = FakeAPI()
        self.context = {'event_name': 'workflow_run', 'repository': m.REPOSITORY, 'ref': 'refs/heads/main',
                        'workflow_ref': f'{m.REPOSITORY}/{WORKFLOW}@refs/heads/main',
                        'source_sha': SOURCE, 'checkout_sha': SOURCE, 'enable_writes': 'enabled'}
        self.api.prs[55] = f.pull_request()
        self.runs = f.head_runs(sanitizers='failure')
        for path, run in self.runs.items():
            if path == p.CI:
                jobs = green(run, 'CI Plan', 'Documentation contracts') + [skipped(run, 'CI platforms'),
                                                                           f.reporting(run, p.REQUIRED, p.BRIDGE)]
            elif path == f.SANITIZERS:
                jobs = green(run, 'address sanitizer') + [f.waiting(run, 'thread sanitizer'),
                                                          f.reporting(run, 'Sanitizers Required', p.MATRIX)]
            else:
                jobs = green(run, path.rsplit('/', 1)[1].split('.')[0])
            self.api.add(run, jobs)
        self.validation, self.sanitizers = self.runs[p.CI], self.runs[f.SANITIZERS]
        # Main's own CI run passed.
        self.push = f.run(p.CI, 90, title='CI validation / push / refs/heads/main', event='push', head_branch='main',
                          head_sha=BASE, pull_requests=[])
        self.api.add(self.push, green(self.push, 'CI Plan', p.REQUIRED))

    def execute(self, apply=False, **options):
        return m.execute(self.context, self.api, apply, NOW, **options)

    def rerun(self, run):
        return f'{m.PREFIX}/actions/runs/{run["id"]}/rerun-failed-jobs'

    def finish(self, run, conclusion='success'):
        """The attempt a rerun started completes."""
        run.update(status='completed', conclusion=conclusion)
        self.api.jobs[run['id'], run['run_attempt']] = [
            {**job, 'run_attempt': run['run_attempt'], 'conclusion': 'success', 'runner_id': 1000097234,
             'runner_name': 'GitHub Actions 1000097234', 'steps': [f.step('Set up job'), f.step('Complete job')]}
            for job in self.api.jobs[run['id'], run['run_attempt'] - 1]]


class ExecutorTests(Scenario):
    def test_a_dry_run_only_reads_and_reports_what_it_would_rerun(self):
        report = self.execute()
        self.assertEqual({method for method, _ in self.api.calls}, {'GET'})
        self.assertEqual((report['dry_run'], report['main'], report['targets']), (True, BASE, ['main', '#55']))
        self.assertEqual(report['planned'], [{'target': '#55', 'run_id': self.sanitizers['id'], 'attempt': 1,
                                             'workflow': f.SANITIZERS, 'stage': 'original',
                                             'unacquired': ['thread sanitizer'], 'consequences': ['Sanitizers Required']}])
        self.assertEqual(report['skipped'], [{'target': '#55',
                                             'reason': 'the validation run waits for the original workflows to pass'}])
        self.assertEqual((report['requested'], report['changed'], report['rejected']), ([], [], []))
        self.assertEqual(self.api.assert_event, 'pull_request')

    def test_apply_needs_the_opt_in_and_rereads_everything_before_its_one_request(self):
        for setting in ('', 'disabled', 'true', None):
            self.context['enable_writes'] = setting
            with self.assertRaisesRegex(ValueError, 'not enabled'):
                self.execute(True)
            self.assertEqual(self.api.calls, [])
        self.context['enable_writes'] = 'enabled'
        report = self.execute(True)
        self.assertFalse(report['dry_run'])
        self.assertEqual([item['run_id'] for item in report['requested']], [self.sanitizers['id']])
        self.assertEqual(self.api.posts, [self.rerun(self.sanitizers)])
        self.assertEqual(self.api.calls[-4:], [('GET', f'{m.PREFIX}/actions/runs/{self.sanitizers["id"]}'),
                                               ('GET', f'{m.PREFIX}/git/ref/heads/main'),
                                               ('GET', f'{m.PREFIX}/pulls/55'), ('POST', self.rerun(self.sanitizers))])

    def test_the_stages_follow_each_other_across_wakes_and_then_stop(self):
        self.assertEqual(len(self.execute(True)['requested']), 1)
        # Woken again while the rerun is queued: nothing more.
        again = self.execute(True)
        self.assertEqual((again['planned'], again['requested']), ([], []))
        self.finish(self.sanitizers)
        report = self.execute(True)
        self.assertEqual(report['requested'], [{'target': '#55', 'run_id': self.validation['id'], 'attempt': 1,
                                               'workflow': p.CI, 'stage': 'validation', 'unacquired': [],
                                               'consequences': [p.REQUIRED]}])
        self.finish(self.validation)
        # A label change while the validation was red left a failed metadata-only run.
        metadata = f.run(p.CI, 20, 'failure', title=f.METADATA_TITLE)
        self.api.add(metadata, [skipped(metadata, 'CI Plan'), f.reporting(metadata, p.REQUIRED, p.METADATA_STEP)])
        report = self.execute(True)
        self.assertEqual([(item['run_id'], item['stage']) for item in report['requested']], [(metadata['id'], 'metadata')])
        self.finish(metadata)
        final = self.execute(True)
        self.assertEqual((final['planned'], final['requested'], final['skipped'], final['rejected']), ([], [], [], []))
        self.assertEqual(self.api.posts, [self.rerun(self.sanitizers), self.rerun(self.validation), self.rerun(metadata)])

    def test_a_pull_request_without_a_failed_run_costs_one_read(self):
        for run in self.runs.values():
            run['conclusion'] = 'success'
        self.api.calls.clear()
        report = self.execute(True)
        self.assertEqual(report['planned'], [])
        self.assertEqual([path for _, path in self.api.calls if '55' in path or HEAD in path],
                         [f'{m.PREFIX}/actions/runs?head_sha={HEAD}&event=pull_request&per_page=100&page=1'])

    def test_a_job_that_ran_a_step_and_failed_is_never_rerun(self):
        jobs = self.api.jobs[self.sanitizers['id'], 1]
        jobs[0] = f.job(self.sanitizers, 'address sanitizer', 'failure',
                        steps=[f.step('Set up job'), f.step('Run sanitizer', 'failure')])
        report = self.execute(True)
        self.assertEqual(self.api.posts, [])
        self.assertEqual(report['planned'], [])
        self.assertIn('a job ran and did not succeed: address sanitizer', [item.get('reason') for item in report['skipped']])
        # Decided from the job list: the unacquired job's check is not even read.
        self.assertFalse([path for _, path in self.api.calls if '/check-runs/' in path])

    def test_a_job_cancelled_on_purpose_is_never_rerun(self):
        target = self.api.jobs[self.sanitizers['id'], 1][1]
        self.api.annotations[target['id']][0]['message'] = 'The run was canceled by @maintainer.'
        report = self.execute(True)
        self.assertEqual(self.api.posts, [])
        self.assertIn('a job was cancelled without the unacquired annotation: thread sanitizer',
                      [item.get('reason') for item in report['skipped']])
        # A cancelled run is not a failed run, whatever its jobs look like.
        self.api.annotations[target['id']][0]['message'] = p.ANNOTATION
        self.sanitizers['conclusion'] = 'cancelled'
        self.assertEqual(self.execute(True)['planned'], [])
        self.assertEqual(self.api.posts, [])
        # The first such job settles the run, so the evidence of the others is not read.
        self.setUp()
        jobs = self.api.jobs[self.sanitizers['id'], 1]
        jobs[0] = f.waiting(self.sanitizers, 'address sanitizer')
        self.api.checks[jobs[0]['id']], self.api.annotations[jobs[0]['id']] = f.proof(
            self.sanitizers, jobs[0], 'The run was canceled by @maintainer.')
        report = self.execute(True)
        self.assertEqual(self.api.posts, [])
        self.assertIn('a job was cancelled without the unacquired annotation: address sanitizer',
                      [item.get('reason') for item in report['skipped']])
        self.assertEqual(len([path for _, path in self.api.calls if '/check-runs/' in path]), 2)

    def test_nothing_is_requested_when_the_target_changed_after_the_plan(self):
        def moved_head(api, method, path):
            api.prs[55]['head']['sha'] = OTHER

        def new_test_merge(api, method, path):
            api.prs[55]['merge_commit_sha'] = OTHER

        def closed(api, method, path):
            api.prs[55]['state'] = 'closed'

        def conflicted(api, method, path):
            api.prs[55]['mergeable'] = False

        def main_moved(api, method, path):
            api.main = OTHER

        def rerun_by_a_person(api, method, path):
            self.sanitizers.update(run_attempt=2, status='queued', conclusion=None)

        def finished_otherwise(api, method, path):
            self.sanitizers['conclusion'] = 'cancelled'

        def failed_again_in_a_newer_attempt(api, method, path):
            # The plan read attempt 1's jobs; attempt 2 has to be assessed on its own.
            self.sanitizers['run_attempt'] = 2

        for change in (moved_head, new_test_merge, closed, conflicted, main_moved, rerun_by_a_person, finished_otherwise,
                       failed_again_in_a_newer_attempt):
            self.setUp()
            trigger = f'{m.PREFIX}/check-runs/'

            def before(api, method, path, change=change):
                # The last read of the plan: everything after it is the recheck.
                if path.startswith(trigger) and path.endswith('/annotations?per_page=100'):
                    change(api, method, path)

            self.api.before = before
            with self.subTest(change=change.__name__):
                report = self.execute(True)
                self.assertEqual(self.api.posts, [])
                self.assertEqual([item['run_id'] for item in report['changed']], [self.sanitizers['id']])
                self.assertEqual((report['requested'], report['rejected']), ([], []))

    def test_a_refused_request_is_not_retried_and_fails_the_job_after_the_other_targets(self):
        other = f.pull_request(number=56, head={'sha': OTHER, 'repo': {'id': 7}}, merge_commit_sha='f' * 40)
        self.api.prs[56] = other
        title = f.VALIDATION_TITLE.replace('pr:55', 'pr:56').replace(HEAD, OTHER).replace(MERGE, 'f' * 40)
        link = [{'number': 56, 'head': {'sha': OTHER}, 'base': {'sha': BASE}}]
        validation = f.run(p.CI, 60, 'failure', title=title, head_sha=OTHER, pull_requests=link)
        self.api.add(validation, green(validation, 'CI Plan') + [f.reporting(validation, p.REQUIRED, p.BRIDGE)])
        migration = f.run('.github/workflows/migration-smoke.yml', 61, 'failure', head_sha=OTHER, pull_requests=link)
        self.api.add(migration, [f.waiting(migration, 'migration')])
        self.api.failure = urllib.error.HTTPError('https://api.github.com', 403, 'Forbidden', {}, None)
        report = self.execute(True)
        # One request per run, no second try, and the second pull request was still handled.
        self.assertEqual(self.api.posts, [self.rerun(self.sanitizers), self.rerun(migration)])
        self.assertEqual(report['requested'], [])
        self.assertEqual([(item['target'], item['run_id'], item['reason']) for item in report['rejected']],
                         [('#55', self.sanitizers['id'], 'ValueError: rerun request not confirmed (GitHub API returned HTTP 403); not retried'),
                          ('#56', migration['id'], 'ValueError: rerun request not confirmed (GitHub API returned HTTP 403); not retried')])
        self.assertEqual(self.api.calls[-1], ('GET', f'{m.PREFIX}/actions/runs/{migration["id"]}'))

    def test_a_lost_response_counts_as_requested_only_when_the_run_moved_on(self):
        def lost(api, method, path):
            if method == 'POST':
                self.sanitizers.update(run_attempt=2, status='queued', conclusion=None)

        self.api.before, self.api.failure = lost, TimeoutError('timed out')
        report = self.execute(True)
        self.assertEqual(self.api.posts, [self.rerun(self.sanitizers)])
        self.assertEqual(([item['run_id'] for item in report['requested']], report['rejected']), ([self.sanitizers['id']], []))

    def test_malformed_evidence_rejects_that_target_only(self):
        other = f.pull_request(number=54, head={'sha': OTHER, 'repo': {'id': 7}}, merge_commit_sha='f' * 40)
        self.api.prs[54] = other
        link = [{'number': 54, 'head': {'sha': OTHER}, 'base': {'sha': BASE}}]
        title = f.VALIDATION_TITLE.replace('pr:55', 'pr:54').replace(HEAD, OTHER).replace(MERGE, 'f' * 40)
        validation = f.run(p.CI, 60, 'failure', title=title, head_sha=OTHER, pull_requests=link)
        self.api.add(validation, green(validation, 'CI Plan') + [f.reporting(validation, p.REQUIRED, p.BRIDGE)])
        broken = f.run(f.PLATFORMS, 61, 'failure', head_sha=OTHER, pull_requests=link)
        self.api.add(broken, [f.waiting(broken, 'build iOS')])
        self.api.jobs[broken['id'], 1][0]['run_attempt'] = 2
        report = self.execute(True)
        self.assertEqual([(item['target'], item['run_id']) for item in report['rejected']], [('#54', broken['id'])])
        self.assertEqual(self.api.posts, [self.rerun(self.sanitizers)])
        # A target whose pull request cannot be read is rejected whole, and the next one is still handled.
        self.setUp()
        self.api.prs[56] = other = f.pull_request(number=56, head={'sha': OTHER, 'repo': {'id': 7}}, merge_commit_sha='f' * 40)
        link[0]['number'] = 56
        title = title.replace('pr:54', 'pr:56')
        self.api.add(f.run(p.CI, 60, 'failure', title=title, head_sha=OTHER, pull_requests=link), [])
        migration = f.run('.github/workflows/migration-smoke.yml', 61, 'failure', head_sha=OTHER, pull_requests=link)
        self.api.add(migration, [f.waiting(migration, 'migration')])

        def unavailable(api, method, path):
            if path == f'{m.PREFIX}/pulls/55':
                raise urllib.error.HTTPError('https://api.github.com', 502, 'Bad Gateway', {}, None)

        self.api.before = unavailable
        report = self.execute(True)
        self.assertEqual(report['rejected'], [{'target': '#55', 'reason': 'GitHub API returned HTTP 502'}])
        self.assertEqual(self.api.posts, [self.rerun(migration)])
        # A listing that cannot be trusted stops the whole run before any request.
        self.setUp()
        self.api.prs[55]['number'] = 'fifty-five'
        with self.assertRaisesRegex(ValueError, 'malformed pull request listing'):
            self.execute(True)
        self.assertEqual(self.api.posts, [])

    def test_the_coordinator_s_ready_check_is_not_a_ci_job(self):
        jobs = self.api.jobs[self.sanitizers['id'], 1]
        ready = {'id': 777, 'name': 'Dependabot Merge Ready', 'run_id': self.sanitizers['id'], 'run_attempt': 1,
                 'status': 'completed', 'conclusion': 'failure', 'runner_id': None, 'runner_name': None, 'steps': [],
                 'check_run_url': f'https://api.github.com/repos/{m.REPOSITORY}/check-runs/777'}
        jobs.append(ready)
        self.api.checks[777] = {'id': 777, 'app': {'id': p.APP}, 'name': 'Dependabot Merge Ready', 'head_sha': HEAD,
                                'external_id': f'dependabot-policy:55:{HEAD}',
                                'check_suite': {'id': self.sanitizers['check_suite_id']},
                                'details_url': f'https://github.com/{m.REPOSITORY}/runs/777'}
        self.assertEqual([item['run_id'] for item in self.execute(True)['requested']], [self.sanitizers['id']])
        # An unverified one is malformed evidence, never a reason to rerun.
        self.setUp()
        self.api.jobs[self.sanitizers['id'], 1].append(ready)
        self.api.checks[777] = {'id': 777, 'app': {'id': 347564}, 'name': 'Dependabot Merge Ready'}
        report = self.execute(True)
        self.assertEqual(self.api.posts, [])
        self.assertEqual([(item['run_id'], item['reason']) for item in report['rejected']],
                         [(self.sanitizers['id'], 'ValueError: unverified managed Ready check provenance')])

    def test_main_s_newest_ci_run_is_rerun_only_while_main_has_not_moved(self):
        self.push.update(conclusion='failure')
        self.api.set_jobs(self.push, green(self.push, 'CI Plan') + [
            f.waiting(self.push, 'CI docc / docc'), f.reporting(self.push, p.REQUIRED, p.DEPENDENCIES)])
        self.sanitizers['conclusion'] = 'success'
        report = self.execute()
        self.assertEqual([(item['target'], item['run_id'], item['stage'], item['unacquired']) for item in report['planned']][:1],
                         [('main', self.push['id'], 'main', ['CI docc / docc'])])
        self.api.calls.clear()
        report = self.execute(True)
        self.assertEqual(self.api.posts[:1], [self.rerun(self.push)])
        # A run of main's previous commit is not listed for the new commit at all.
        self.setUp()
        self.push.update(conclusion='failure')
        self.api.main = OTHER
        report = self.execute(True)
        self.assertNotIn(self.rerun(self.push), self.api.posts)
        self.assertEqual([item for item in report['planned'] if item['target'] == 'main'], [])

    def test_the_aggregate_setting_reaches_the_plan(self):
        self.sanitizers['conclusion'] = 'success'
        self.assertEqual([item['stage'] for item in self.execute()['planned']], ['validation'])
        # With the gates inside CI no bridge step runs, so its failure is not a reason.
        report = self.execute(aggregate_active=True)
        self.assertEqual(report['planned'], [])
        self.assertEqual([item['reason'] for item in report['skipped']], ['no unacquired job'])

    def test_untrusted_context_never_reaches_the_api(self):
        for key, value in [('event_name', 'pull_request'), ('event_name', 'pull_request_target'), ('event_name', 'push'),
                           ('event_name', 'merge_group'), ('event_name', None), ('repository', 'fork/InnoRouter'),
                           ('ref', 'refs/heads/feature'), ('ref', 'refs/pull/55/merge'),
                           ('workflow_ref', f'{m.REPOSITORY}/{WORKFLOW}@refs/heads/feature'),
                           ('workflow_ref', f'{m.REPOSITORY}/.github/workflows/ci.yml@refs/heads/main'),
                           ('workflow_ref', f'fork/InnoRouter/{WORKFLOW}@refs/heads/main'),
                           ('source_sha', 'main'), ('source_sha', None), ('checkout_sha', OTHER), ('checkout_sha', None)]:
            context = {**self.context, key: value}
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                m.execute(context, self.api, True, NOW)
            self.assertEqual(self.api.calls, [])
        for event in sorted(m.EVENTS):
            self.context['event_name'] = event
            self.assertEqual(len(self.execute()['planned']), 1)
        self.assertEqual(m.EVENTS, {'workflow_run', 'schedule', 'workflow_dispatch'})

    def test_a_repository_that_is_not_the_reviewed_one_is_refused(self):
        for key, value in [('full_name', 'InnoSquadCorp/Other'), ('default_branch', 'develop'), ('id', None)]:
            self.setUp()
            self.api.repository[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'repository authority changed'):
                self.execute(True)
            self.assertEqual(self.api.posts, [])
        with self.assertRaises(ValueError):
            m.API('InnoSquadCorp/Other', 'test-token')
        with self.assertRaises(ValueError):
            m.API(m.REPOSITORY, '')

    def test_the_api_surface_is_reads_of_this_repository_and_one_write(self):
        allowed = f'{m.PREFIX}/actions/runs/123/rerun-failed-jobs'
        m.permitted('POST', allowed)
        m.permitted('GET', m.PREFIX)
        m.permitted('GET', f'{m.PREFIX}/pulls/55')
        for method, path in [('POST', f'{m.PREFIX}/actions/runs/123/rerun'), ('POST', f'{m.PREFIX}/actions/runs/123/cancel'),
                             ('POST', f'{m.PREFIX}/actions/runs/123/force-cancel'),
                             ('POST', f'{m.PREFIX}/actions/jobs/123/rerun'), ('POST', f'{m.PREFIX}/actions/runs/0/rerun-failed-jobs'),
                             ('POST', allowed + '/'), ('POST', allowed + '?enable_debug_logging=true'),
                             ('POST', f'{m.PREFIX}/actions/workflows/release.yml/dispatches'),
                             ('POST', f'{m.PREFIX}/pulls/55/merge'), ('POST', f'{m.PREFIX}/check-runs'),
                             ('POST', 'repos/InnoSquadCorp/Other/actions/runs/123/rerun-failed-jobs'),
                             ('POST', f'{m.PREFIX}/../Other/actions/runs/123/rerun-failed-jobs'),
                             ('GET', 'repos/InnoSquadCorp/InnoRouterFork/pulls/55'), ('GET', 'user'),
                             ('GET', f'{m.PREFIX}/pulls/55 '), ('GET', None),
                             ('DELETE', f'{m.PREFIX}/actions/runs/123'), ('PUT', f'{m.PREFIX}/pulls/55/merge'),
                             ('PATCH', f'{m.PREFIX}/pulls/55')]:
            with self.subTest(method=method, path=path), self.assertRaises(ValueError):
                m.permitted(method, path)
        # The real client refuses before it opens a connection.
        with mock.patch.object(m.urllib.request, 'build_opener') as opener:
            with self.assertRaises(ValueError):
                m.API(m.REPOSITORY, 'test-token').request('POST', f'{m.PREFIX}/actions/runs/123/cancel')
            opener.assert_not_called()
        with self.assertRaises(ValueError):
            m.NoRedirect().redirect_request(None, None, 302, 'redirect', {}, 'https://example.test')

    def test_an_inventory_that_is_incomplete_or_too_long_is_refused(self):
        original = self.api.paged

        def short(path, rows, key=None):
            value = original(path, rows, key)
            if key == 'jobs':
                value['total_count'] += 1
            return value

        self.api.paged = short
        report = self.execute(True)
        self.assertEqual(self.api.posts, [])
        self.assertEqual([item['reason'] for item in report['rejected']], ['ValueError: incomplete API inventory'])
        self.setUp()
        self.api.paged = lambda path, rows, key=None: ([{}] * 100 if key is None else {'total_count': 5000, key: [{}] * 100})
        with self.assertRaisesRegex(ValueError, 'page limit|malformed'):
            self.execute(True)
        self.assertLessEqual(len(self.api.calls), 3 + m.PAGES)
        self.assertEqual(self.api.posts, [])

    def test_main_passes_the_runner_context_writes_a_summary_and_fails_after_a_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = Path(directory) / 'summary.md'
            environment = {'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_REPOSITORY': m.REPOSITORY, 'GITHUB_REF': 'refs/heads/main',
                           'GITHUB_WORKFLOW_REF': f'{m.REPOSITORY}/{WORKFLOW}@refs/heads/main', 'RERUN_SOURCE_SHA': SOURCE,
                           'RERUN_ENABLE_WRITES': 'enabled', 'RERUN_AGGREGATE_ACTIVE': '', 'GH_TOKEN': 'test-token',
                           'GITHUB_STEP_SUMMARY': str(summary)}
            report = self.execute()
            with mock.patch.dict(m.os.environ, environment), \
                    mock.patch.object(m.subprocess, 'check_output', return_value=SOURCE + '\n'), \
                    mock.patch.object(m, 'execute', return_value=report) as execute, \
                    mock.patch.object(sys, 'argv', ['unacquired_rerun.py', '--apply']), \
                    mock.patch('builtins.print') as printed:
                m.main()
                context, api, apply = execute.call_args[0]
                self.assertEqual(context, {'event_name': 'schedule', 'repository': m.REPOSITORY, 'ref': 'refs/heads/main',
                                           'workflow_ref': environment['GITHUB_WORKFLOW_REF'], 'source_sha': SOURCE,
                                           'checkout_sha': SOURCE, 'enable_writes': 'enabled'})
                self.assertEqual((type(api), apply, execute.call_args[1]), (m.API, True, {'aggregate_active': False}))
                self.assertEqual(json.loads(printed.call_args[0][0]), report)
                self.assertIn('Dry run: nothing was rerun.', summary.read_text())
                self.assertIn('**Would rerun**', summary.read_text())
                self.assertNotIn('test-token', summary.read_text() + printed.call_args[0][0])
                report['rejected'] = [{'target': '#55', 'reason': 'ValueError: incomplete API inventory'}]
                with self.assertRaisesRegex(SystemExit, 'unacquired rerun rejected #55'):
                    m.main()
            with mock.patch.dict(m.os.environ, {**environment, 'RERUN_AGGREGATE_ACTIVE': 'true'}), \
                    mock.patch.object(m.subprocess, 'check_output', return_value=SOURCE + '\n'), \
                    mock.patch.object(m, 'execute', return_value=self.execute()) as execute, \
                    mock.patch.object(sys, 'argv', ['unacquired_rerun.py']), mock.patch('builtins.print'):
                m.main()
                self.assertEqual((execute.call_args[0][2], execute.call_args[1]), (False, {'aggregate_active': True}))

    def test_a_diagnostic_never_carries_a_response_body(self):
        error = urllib.error.HTTPError('https://api.github.com/secret', 403, 'Forbidden: token ghs_secret', {}, None)
        self.assertEqual(m.describe(error), 'GitHub API returned HTTP 403')
        self.assertEqual(m.describe(TimeoutError('ghs_secret')), 'TimeoutError')
        self.assertEqual(m.describe(ValueError('incomplete API inventory')), 'ValueError: incomplete API inventory')


class WorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / WORKFLOW).read_text()
        cls.definitions = f.workflows()
        cls.definition = cls.definitions[WORKFLOW]

    def test_it_wakes_on_the_completion_of_exactly_the_rerunnable_workflows(self):
        triggers = self.definition['true']
        self.assertEqual(set(triggers), {'workflow_run', 'schedule', 'workflow_dispatch'})
        self.assertEqual(triggers['workflow_run']['types'], ['completed'])
        self.assertNotIn('branches', triggers['workflow_run'])
        # A renamed workflow would silently stop waking this one.
        names = {self.definitions[path]['name'] for path in p.WORKFLOWS}
        self.assertEqual(sorted(triggers['workflow_run']['workflows']), sorted(names))
        self.assertEqual(len(names), len(p.WORKFLOWS))
        self.assertNotIn(self.definition['name'], names)
        for excluded in ('.github/workflows/release.yml', '.github/workflows/dependabot-auto-merge.yml',
                         '.github/workflows/merged-pr-cleanup.yml'):
            self.assertNotIn(self.definitions[excluded]['name'], triggers['workflow_run']['workflows'])
        self.assertEqual(triggers['schedule'], [{'cron': '32 * * * *'}])
        crons = [item['cron'] for definition in self.definitions.values()
                 for item in (definition['true'].get('schedule') or []) if isinstance(definition['true'], dict)]
        self.assertEqual(len([cron for cron in crons if cron.split()[0] == '32']), 1)
        self.assertIsNone(triggers['workflow_dispatch'])

    def test_no_event_payload_reaches_a_step_and_nothing_else_is_checked_out(self):
        self.assertEqual(self.definition['permissions'], {'contents': 'read'})
        self.assertNotIn('concurrency', self.definition)
        for job in self.definition['jobs'].values():
            for step in job['steps']:
                self.assertNotIn('github.event', json.dumps(step))
                self.assertNotIn('github.head_ref', json.dumps(step))
        for forbidden in ('GITHUB_EVENT_PATH', 'contents: write', 'pull-requests: write', 'checks: write', 'gh run',
                          'gh api', 'download-artifact', 'queue:', 'pull_request_target', 'secrets.'):
            self.assertNotIn(forbidden, self.text)
        self.assertEqual(self.text.count('github.event.'), 4)

    def test_the_variable_selects_one_job_and_only_that_job_can_write(self):
        trusted = {'github.repository': m.REPOSITORY, 'github.ref': 'refs/heads/main',
                   'github.workflow_ref': f'{m.REPOSITORY}/{WORKFLOW}@refs/heads/main', 'github.event_name': 'schedule',
                   'github.event.workflow_run.conclusion': '', 'github.event.workflow_run.run_attempt': 0}

        def chosen(**values):
            return [job for job in ('inspect', 'rerun')
                    if routing.evaluate(routing.condition(self.text, job), {**trusted, 'vars.INNO_UNACQUIRED_RERUN': '', **values})]

        for setting, job in [('', 'inspect'), ('disabled', 'inspect'), ('true', 'inspect'), ('enable', 'inspect'),
                             ('enabled', 'rerun')]:
            self.assertEqual(chosen(**{'vars.INNO_UNACQUIRED_RERUN': setting}), [job], setting)
        for key, value in [('github.repository', 'fork/InnoRouter'), ('github.ref', 'refs/heads/feature'),
                           ('github.workflow_ref', f'{m.REPOSITORY}/{WORKFLOW}@refs/heads/feature')]:
            for setting in ('', 'enabled'):
                self.assertEqual(chosen(**{key: value, 'vars.INNO_UNACQUIRED_RERUN': setting}), [], (key, setting))
        # A first attempt that passed leaves nothing to rerun; everything else wakes it.
        completion = {'github.event_name': 'workflow_run', 'vars.INNO_UNACQUIRED_RERUN': 'enabled'}
        for conclusion, attempt, woken in [('success', 1, False), ('failure', 1, True), ('cancelled', 1, True),
                                           ('timed_out', 1, True), ('success', 2, True), ('failure', 5, True)]:
            self.assertEqual(chosen(**completion, **{'github.event.workflow_run.conclusion': conclusion,
                                                      'github.event.workflow_run.run_attempt': attempt}),
                             ['rerun'] if woken else [], (conclusion, attempt))
        for event in ('schedule', 'workflow_dispatch'):
            self.assertEqual(chosen(**{'github.event_name': event}), ['inspect'])

        jobs = self.definition['jobs']
        self.assertEqual(set(jobs), {'inspect', 'rerun'})
        for name, actions, writes in [('inspect', 'read', ''),
                                      ('rerun', 'write', "${{ vars.INNO_UNACQUIRED_RERUN == 'enabled' && 'enabled' || 'disabled' }}")]:
            job = jobs[name]
            self.assertEqual(job['permissions'], {'contents': 'read', 'actions': actions, 'checks': 'read', 'pull-requests': 'read'})
            # Per job: a workflow-level group is entered by every completion, also one whose job is skipped.
            self.assertEqual(job['concurrency'], {'group': 'unacquired-rerun', 'cancel-in-progress': False})
            self.assertEqual((job['runs-on'], job['timeout-minutes']), ('ubuntu-latest', 10))
            checkout, step = job['steps']
            self.assertEqual(checkout['uses'], 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1')
            self.assertEqual(checkout['with'], {
                'ref': '${{ github.workflow_sha }}', 'persist-credentials': False, 'sparse-checkout-cone-mode': False,
                'sparse-checkout': '/scripts/unacquired_rerun.py\n/scripts/unacquired_rerun_plan.py\n/scripts/ci-managed-checks.py\n'})
            self.assertEqual(step['env'], {'GH_TOKEN': '${{ github.token }}', 'RERUN_SOURCE_SHA': '${{ github.workflow_sha }}',
                                           'RERUN_AGGREGATE_ACTIVE': '${{ vars.INNOROUTER_CI_AGGREGATE }}',
                                           'RERUN_ENABLE_WRITES': writes})
            self.assertTrue(step['run'].endswith('python3 -B scripts/unacquired_rerun.py "${args[@]}"\n'))
            self.assertIn("if [[ \"$RERUN_ENABLE_WRITES\" == 'enabled' ]]; then args+=(--apply); fi", step['run'])

    def test_the_sparse_checkout_holds_every_file_the_executor_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            scripts = Path(directory) / 'scripts'
            scripts.mkdir()
            for name in ('unacquired_rerun.py', 'unacquired_rerun_plan.py', 'ci-managed-checks.py'):
                (scripts / name).write_bytes((ROOT / 'scripts' / name).read_bytes())
            result = subprocess.run([sys.executable, '-B', str(scripts / 'unacquired_rerun.py'), '--help'],
                                    capture_output=True, text=True, cwd=directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('--apply', result.stdout)

    def test_a_change_to_the_workflow_file_alone_runs_the_policy_job_only(self):
        policy = load('ci_policy', ROOT / 'scripts/ci-policy.py')
        self.assertEqual(policy.WORKFLOW_IMPACT['unacquired-rerun.yml'], set())


if __name__ == '__main__':
    unittest.main()
