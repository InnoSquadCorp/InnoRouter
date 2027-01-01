"""Which CI runs may be rerun automatically, and every reason one may not."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


p = load('unacquired_rerun_plan', 'unacquired_rerun_plan.py')
REPOSITORY = {'id': 7, 'full_name': p.REPOSITORY, 'default_branch': 'main'}
HEAD, BASE, MERGE, OTHER = 'a' * 40, 'b' * 40, 'c' * 40, 'd' * 40
NOW = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)
CREATED = '2026-12-24T02:04:52Z'
VALIDATION_TITLE = f'CI validation v2 pr:55 head:{HEAD} base:{BASE} source:{MERGE} release:false asan:false concurrency:false'
METADATA_TITLE = f'CI metadata-only v1 pr:55 head:{HEAD} base:{BASE} action:edited source:{MERGE}'
PLATFORMS = '.github/workflows/platforms.yml'
SANITIZERS = '.github/workflows/sanitizers.yml'
SWIFT_FLOOR = '.github/workflows/swift-floor.yml'
CAPACITY = 'Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times.'


def pull_request(**changes):
    pr = {'number': 55, 'state': 'open', 'mergeable': True, 'merge_commit_sha': MERGE,
          'user': {'login': 'maintainer', 'id': 5, 'type': 'User'},
          'head': {'sha': HEAD, 'repo': {'id': 7}}, 'base': {'sha': BASE, 'ref': 'main', 'repo': {'id': 7}}}
    pr.update(changes)
    return pr


def run(path, number, conclusion='success', status='completed', attempt=1, title='pull request title', **changes):
    value = {'id': 1000 + number, 'run_number': number, 'run_attempt': attempt, 'path': path, 'event': 'pull_request',
             'head_sha': HEAD, 'head_branch': 'feature', 'status': status, 'conclusion': conclusion,
             'created_at': CREATED, 'check_suite_id': 5000 + number, 'display_title': title,
             'repository': {'id': 7}, 'head_repository': {'id': 7},
             'pull_requests': [{'number': 55, 'head': {'sha': HEAD}, 'base': {'sha': BASE}}]}
    value.update(changes)
    return value


def head_runs(validation='failure', **conclusions):
    """One validation run and the seven original workflow runs of the head, keyed by path."""
    runs = {p.CI: run(p.CI, 1, validation, title=VALIDATION_TITLE)}
    for index, path in enumerate(p.LEGACY, 2):
        name = path.rsplit('/', 1)[1].split('.')[0].replace('-', '_')
        runs[path] = run(path, index, conclusions.get(name, 'success'))
    return runs


def selected(result):
    return [(item['workflow'], item['stage'], item['alone']) for item in result['candidates']]


def choose(runs, pr=None, main=BASE, now=NOW, active=False):
    values = list(runs.values()) if isinstance(runs, dict) else runs
    return p.pull_request(pr or pull_request(), REPOSITORY, main, values, now, active)


STEP = 0


def job(owner, name, conclusion='success', steps=None, **changes):
    global STEP
    STEP += 1
    identity = 900000 + STEP
    value = {'id': identity, 'name': name, 'run_id': owner['id'], 'run_attempt': owner['run_attempt'],
             'status': 'completed', 'conclusion': conclusion, 'runner_id': 1000097234,
             'runner_name': 'GitHub Actions 1000097234',
             'steps': steps if steps is not None else [step('Set up job'), step('Run tests'), step('Complete job')],
             'check_run_url': f'https://api.github.com/repos/{p.REPOSITORY}/check-runs/{identity}'}
    value.update(changes)
    return value


def step(name, conclusion='success'):
    return {'name': name, 'status': 'completed', 'conclusion': conclusion}


def waiting(owner, name):
    """The job the API returned for `CI docc / docc` in run 51586781924."""
    return job(owner, name, 'cancelled', steps=[], runner_id=0, runner_name='', runner_group_id=0, runner_group_name='')


def reporting(owner, name, failed):
    """The steps the API returned for a failed CI Required or Platforms Required."""
    names = [p.METADATA_STEP, p.DEPENDENCIES, p.BRIDGE] if name == p.REQUIRED else [p.MATRIX]
    steps = [step('Set up job'), step('Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1')]
    reached = True
    for current in names:
        if current == failed:
            steps.append(step(current, 'failure'))
            reached = False
        else:
            # A validation run skips the metadata verifier; a step after the failed one is skipped.
            steps.append(step(current, 'success' if reached and current != p.METADATA_STEP else 'skipped'))
    steps += [step('Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1'), step('Complete job')]
    return job(owner, name, 'failure', steps=steps)


def proof(owner, target, message=p.ANNOTATION):
    check = {'id': target['id'], 'app': {'id': p.APP}, 'name': target['name'],
             'check_suite': {'id': owner['check_suite_id']}, 'status': 'completed', 'conclusion': 'cancelled',
             'details_url': f'https://github.com/{p.REPOSITORY}/actions/runs/{owner["id"]}/job/{target["id"]}',
             'output': {'annotations_count': 3}}
    annotations = [{'annotation_level': 'failure', 'message': message},
                   {'annotation_level': 'notice', 'message': CAPACITY},
                   {'annotation_level': 'notice', 'message': CAPACITY}]
    return check, annotations


def evidence(owner, jobs):
    return {item['id']: proof(owner, item) for item in jobs if p.unassigned(item)}


class UnacquiredJobTests(unittest.TestCase):
    def setUp(self):
        self.run = run(PLATFORMS, 8, 'failure')
        self.job = waiting(self.run, 'build iOS')
        self.check, self.annotations = proof(self.run, self.job)

    def accepted(self, target=None, owner=None, check=None, annotations=None):
        return p.unacquired(target or self.job, owner or self.run, check or self.check,
                            self.annotations if annotations is None else annotations)

    def test_github_s_own_annotation_marks_a_job_no_runner_took(self):
        self.assertTrue(p.unassigned(self.job))
        self.assertTrue(self.accepted())

    def test_a_job_that_ran_or_was_assigned_is_never_unacquired(self):
        for key, value in [('conclusion', 'failure'), ('conclusion', 'success'), ('conclusion', 'skipped'),
                           ('status', 'in_progress'), ('steps', [step('Set up job')]), ('steps', None),
                           ('runner_id', 1000097234), ('runner_id', None), ('runner_id', False),
                           ('runner_name', 'GitHub Actions 1000097234'), ('runner_name', None)]:
            changed = {**self.job, key: value}
            with self.subTest(key=key, value=value):
                self.assertFalse(p.unassigned(changed))
                self.assertFalse(self.accepted(changed))

    def test_a_queued_job_cancelled_on_purpose_has_the_same_fields_and_another_annotation(self):
        # PR #110's platforms run 51487785504: cancelled, no runner, no steps.
        for message in ('The run was canceled by @maintainer.', 'Canceling since a higher priority waiting request exists',
                        '', p.ANNOTATION + '.', p.ANNOTATION.lower()):
            with self.subTest(message=message):
                self.assertTrue(p.unassigned(self.job))
                self.assertFalse(self.accepted(annotations=proof(self.run, self.job, message)[1]))

    def test_every_annotation_must_be_read_and_only_one_may_be_a_failure(self):
        notice = {'annotation_level': 'notice', 'message': CAPACITY}
        failure = {'annotation_level': 'failure', 'message': p.ANNOTATION}
        for annotations in ([], [notice, notice, notice], [failure, failure, notice],
                            [failure, {'annotation_level': 'failure', 'message': 'Process completed with exit code 1.'}, notice],
                            [failure, notice], [failure, notice, notice, notice],
                            [failure, notice, {'annotation_level': 'error', 'message': CAPACITY}],
                            [failure, notice, 'notice'], None, {'message': p.ANNOTATION}):
            with self.subTest(annotations=annotations):
                self.assertFalse(p.unacquired(self.job, self.run, self.check, annotations))
        self.assertTrue(self.accepted(annotations=[failure, {'annotation_level': 'warning', 'message': 'x'}, notice]))

    def test_the_annotation_must_sit_on_the_job_s_own_actions_check(self):
        for key, value in [('id', self.job['id'] + 1), ('app', {'id': 347564}), ('app', None), ('name', 'build iPadOS'),
                           ('check_suite', {'id': 1}), ('status', 'in_progress'), ('conclusion', 'failure'),
                           ('details_url', 'https://example.test'), ('output', {'annotations_count': 2}), ('output', None)]:
            with self.subTest(key=key, value=value):
                self.assertFalse(self.accepted(check={**self.check, key: value}))
        self.assertFalse(p.unacquired(self.job, self.run, None, self.annotations))
        for url in (None, 'https://api.github.com/repos/Other/Repo/check-runs/' + str(self.job['id']),
                    f'https://api.github.com/repos/{p.REPOSITORY}/check-runs/', self.job['check_run_url'] + '/annotations'):
            with self.subTest(url=url):
                self.assertFalse(self.accepted({**self.job, 'check_run_url': url}))
        self.assertFalse(self.accepted(owner={**self.run, 'check_suite_id': None}))


class VerdictTests(unittest.TestCase):
    def platforms(self):
        owner = run(PLATFORMS, 8, 'failure')
        jobs = [job(owner, 'test iOS'), waiting(owner, 'build iOS'), waiting(owner, 'build macOS'),
                job(owner, 'build tvOS', 'skipped', steps=[], runner_id=None, runner_name=None),
                reporting(owner, 'Platforms Required', p.MATRIX)]
        return owner, jobs

    def refused(self, path, owner, jobs, alone=(), message=''):
        with self.assertRaisesRegex(p.Ineligible, message):
            p.verdict(path, owner, jobs, evidence(owner, jobs), alone)

    def test_unacquired_jobs_and_the_aggregate_that_reports_them_may_be_rerun(self):
        owner, jobs = self.platforms()
        self.assertEqual(p.verdict(PLATFORMS, owner, jobs, evidence(owner, jobs)),
                         {'unacquired': ['build iOS', 'build macOS'], 'consequences': ['Platforms Required']})
        self.assertEqual([item['name'] for item in p.evidence_needed(PLATFORMS, owner, jobs)], ['build iOS', 'build macOS'])
        single = run('.github/workflows/migration-smoke.yml', 5, 'failure')
        lone = [waiting(single, 'migration')]
        self.assertEqual(p.verdict(single['path'], single, lone, evidence(single, lone)),
                         {'unacquired': ['migration'], 'consequences': []})

    def test_one_job_that_ran_and_did_not_succeed_leaves_the_whole_run_alone(self):
        for conclusion, steps in [('failure', [step('Set up job'), step('Run tests', 'failure')]),
                                  ('cancelled', [step('Set up job'), step('Run tests', 'cancelled')]),
                                  ('timed_out', [step('Set up job')]), ('failure', []), (None, [])]:
            owner, jobs = self.platforms()
            jobs[0] = job(owner, 'test iOS', conclusion, steps=steps)
            with self.subTest(conclusion=conclusion, steps=len(steps)):
                self.refused(PLATFORMS, owner, jobs, message='a job ran and did not succeed: test iOS')
                # The rule is known from the job list: no check or annotation is read first.
                with self.assertRaises(p.Ineligible):
                    p.evidence_needed(PLATFORMS, owner, jobs)

    def test_a_job_cancelled_on_purpose_leaves_the_whole_run_alone(self):
        owner, jobs = self.platforms()
        proofs = evidence(owner, jobs)
        proofs[jobs[2]['id']] = proof(owner, jobs[2], 'The run was canceled by @maintainer.')
        with self.assertRaisesRegex(p.Ineligible, 'without the unacquired annotation: build macOS'):
            p.verdict(PLATFORMS, owner, jobs, proofs)
        for missing in ({}, {jobs[1]['id']: proofs[jobs[1]['id']]}, {**proofs, jobs[2]['id']: None},
                        {**proofs, jobs[2]['id']: proofs[jobs[2]['id']][:1]}):
            with self.assertRaises(p.Ineligible):
                p.verdict(PLATFORMS, owner, jobs, missing)

    def test_an_aggregate_counts_only_when_its_reporting_step_alone_failed(self):
        owner, jobs = self.platforms()
        self.assertTrue(p.consequence(jobs[-1], p.MATRIX))
        for change in (lambda j: j['steps'].__setitem__(1, step('Run actions/checkout', 'failure')),
                       lambda j: j['steps'].__setitem__(2, step('Require every matrix', 'cancelled')),
                       lambda j: j['steps'].__setitem__(2, step('Another step', 'failure')),
                       lambda j: j['steps'][2].update(status='in_progress'),
                       lambda j: j.update(steps=[]), lambda j: j.update(steps=None),
                       lambda j: j.update(conclusion='cancelled'), lambda j: j.update(status='in_progress')):
            owner, jobs = self.platforms()
            change(jobs[-1])
            with self.subTest(steps=jobs[-1]['steps']):
                self.assertFalse(p.consequence(jobs[-1], p.MATRIX))
                self.refused(PLATFORMS, owner, jobs, message='a job ran and did not succeed: Platforms Required')

    def test_a_failed_job_is_an_aggregate_only_in_its_own_workflow(self):
        owner = run('.github/workflows/coverage.yml', 4, 'failure')
        jobs = [waiting(owner, 'coverage'), reporting(owner, 'Platforms Required', p.MATRIX)]
        self.refused(owner['path'], owner, jobs, message='Platforms Required')
        owner = run(SANITIZERS, 7, 'failure')
        jobs = [waiting(owner, 'thread sanitizer'), job(owner, 'address sanitizer'),
                reporting(owner, 'Sanitizers Required', p.MATRIX)]
        self.assertEqual(p.verdict(SANITIZERS, owner, jobs, evidence(owner, jobs))['consequences'], ['Sanitizers Required'])

    def test_main_s_nested_aggregates_follow_their_unacquired_jobs(self):
        # Main push run 51586781924: twelve unacquired jobs, two failed aggregates.
        owner = run(p.CI, 1, 'failure', event='push', title='CI validation / push / refs/heads/main')
        jobs = [job(owner, 'CI Plan'), waiting(owner, 'CI docc / docc'), waiting(owner, 'CI platforms / build iOS'),
                job(owner, 'CI coverage / codecov', 'skipped', steps=[], runner_id=None, runner_name=None),
                reporting(owner, 'CI platforms / Platforms Required', p.MATRIX), reporting(owner, p.REQUIRED, p.DEPENDENCIES)]
        self.assertEqual(p.verdict(p.CI, owner, jobs, evidence(owner, jobs)),
                         {'unacquired': ['CI docc / docc', 'CI platforms / build iOS'],
                          'consequences': ['CI Required', 'CI platforms / Platforms Required']})
        jobs[-1] = reporting(owner, p.REQUIRED, p.BRIDGE)
        self.refused(p.CI, owner, jobs, message='a job ran and did not succeed: CI Required')

    def test_without_an_unacquired_job_only_the_named_gate_step_justifies_a_rerun(self):
        owner = run(p.CI, 1, 'failure', title=VALIDATION_TITLE)
        green = [job(owner, 'CI Plan'), job(owner, 'Documentation contracts'),
                 job(owner, 'CI platforms', 'skipped', steps=[], runner_id=None, runner_name=None)]
        bridge = green + [reporting(owner, p.REQUIRED, p.BRIDGE)]
        self.assertEqual(p.verdict(p.CI, owner, bridge, {}, (p.BRIDGE,)), {'unacquired': [], 'consequences': ['CI Required']})
        self.assertEqual(p.evidence_needed(p.CI, owner, bridge, (p.BRIDGE,)), [])
        self.refused(p.CI, owner, bridge, message='no unacquired job')
        self.refused(p.CI, owner, bridge, (p.METADATA_STEP,), 'no unacquired job')
        self.refused(p.CI, owner, green + [reporting(owner, p.REQUIRED, p.DEPENDENCIES)], (p.BRIDGE,), 'no unacquired job')
        self.refused(p.CI, owner, bridge + [job(owner, 'CI and public operations policy', 'failure')], (p.BRIDGE,),
                     'no unacquired job')
        self.refused(p.CI, owner, green, (p.BRIDGE,), 'no unacquired job')
        self.refused(PLATFORMS, owner, [reporting(owner, p.REQUIRED, p.BRIDGE)], (p.BRIDGE,), 'no unacquired job')
        metadata = run(p.CI, 2, 'failure', title=METADATA_TITLE)
        verifier = [job(metadata, 'CI Plan', 'skipped', steps=[], runner_id=None, runner_name=None),
                    reporting(metadata, p.REQUIRED, p.METADATA_STEP)]
        self.assertEqual(p.verdict(p.CI, metadata, verifier, {}, (p.METADATA_STEP,))['consequences'], ['CI Required'])
        self.refused(p.CI, metadata, verifier, (p.BRIDGE,), 'no unacquired job')

    def test_jobs_of_another_attempt_or_no_jobs_are_malformed_evidence(self):
        owner, jobs = self.platforms()
        for bad in ([], None, jobs + ['job'], [{**jobs[0], 'run_attempt': 2}] + jobs[1:],
                    [{**jobs[0], 'run_id': 1}] + jobs[1:]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p.verdict(PLATFORMS, owner, bad, {})


class PullRequestSelectionTests(unittest.TestCase):
    def test_failed_original_workflows_come_first_and_the_validation_waits_for_them(self):
        runs = head_runs(sanitizers='failure', migration_smoke='failure')
        runs[PLATFORMS].update(status='queued', conclusion=None)
        result = choose(runs)
        self.assertEqual(selected(result), [('.github/workflows/migration-smoke.yml', 'original', ()),
                                            (SANITIZERS, 'original', ())])
        self.assertEqual(result['skipped'], ['the validation run waits for the original workflows to pass'])
        # A rerun that is still queued or running keeps the validation waiting too.
        waiting_runs = head_runs()
        waiting_runs[SANITIZERS].update(status='in_progress', conclusion=None, run_attempt=2)
        self.assertEqual(selected(choose(waiting_runs)), [])

    def test_the_validation_follows_once_every_original_workflow_passed(self):
        result = choose(head_runs())
        self.assertEqual(selected(result), [(p.CI, 'validation', (p.BRIDGE,))])
        self.assertEqual(result['skipped'], [])
        for conclusion in ('cancelled', 'skipped', 'timed_out', 'startup_failure', 'neutral', None):
            runs = head_runs(platforms=conclusion)
            with self.subTest(conclusion=conclusion):
                self.assertEqual(selected(choose(runs)), [])
        missing = head_runs()
        del missing[PLATFORMS]
        self.assertEqual(selected(choose(missing)), [])

    def test_swift_floor_is_rerun_and_nothing_waits_for_it(self):
        runs = head_runs()
        runs[SWIFT_FLOOR] = run(SWIFT_FLOOR, 9, 'failure')
        self.assertEqual(selected(choose(runs)), [(SWIFT_FLOOR, 'original', ()), (p.CI, 'validation', (p.BRIDGE,))])
        runs[SWIFT_FLOOR].update(status='queued', conclusion=None)
        self.assertEqual(selected(choose(runs)), [(p.CI, 'validation', (p.BRIDGE,))])

    def test_a_failed_metadata_only_run_is_last_and_never_on_a_dependabot_pull_request(self):
        runs = head_runs(validation='success')
        runs['metadata'] = run(p.CI, 20, 'failure', title=METADATA_TITLE)
        self.assertEqual(selected(choose(runs)), [(p.CI, 'metadata', (p.METADATA_STEP,))])
        self.assertEqual(choose(runs)['candidates'][0]['run']['id'], runs['metadata']['id'])
        # While the validation is red it comes first; the metadata-only run waits.
        red = head_runs()
        red['metadata'] = run(p.CI, 20, 'failure', title=METADATA_TITLE)
        self.assertEqual(selected(choose(red)), [(p.CI, 'validation', (p.BRIDGE,))])
        # Only the newest CI run decides the pull request's CI Required check.
        newer = dict(runs, newer=run(p.CI, 21, 'success', title=METADATA_TITLE))
        self.assertEqual(selected(choose(newer)), [])
        bot = pull_request(user=dict(p.BOT))
        result = choose(runs, bot)
        self.assertEqual(selected(result), [])
        self.assertEqual(result['skipped'], ['a failed metadata-only run on a Dependabot pull request is left alone'])
        other = dict(runs, metadata=run(p.CI, 20, 'failure', title=METADATA_TITLE.replace(MERGE, OTHER)))
        self.assertEqual(choose(other)['skipped'], ['the failed metadata-only run names another test merge'])

    def test_a_dependabot_pull_request_gets_the_original_and_validation_stages(self):
        bot = pull_request(user=dict(p.BOT))
        self.assertEqual(selected(choose(head_runs(sanitizers='failure'), bot)), [(SANITIZERS, 'original', ())])
        self.assertEqual(selected(choose(head_runs(), bot)), [(p.CI, 'validation', (p.BRIDGE,))])

    def test_nothing_is_rerun_when_the_pull_request_no_longer_matches_its_runs(self):
        runs = head_runs(sanitizers='failure')
        self.assertEqual(len(choose(runs)['candidates']), 1)
        for name, pr, main, reason in [
                ('closed', pull_request(state='closed'), BASE, 'not open'),
                ('fork', pull_request(head={'sha': HEAD, 'repo': {'id': 8}}), BASE, 'another repository'),
                ('deleted fork', pull_request(head={'sha': HEAD, 'repo': None}), BASE, 'another repository'),
                ('other base branch', pull_request(base={'sha': BASE, 'ref': 'develop', 'repo': {'id': 7}}), BASE, 'main'),
                ('foreign base', pull_request(base={'sha': BASE, 'ref': 'main', 'repo': {'id': 8}}), BASE, 'main'),
                ('conflict', pull_request(mergeable=False), BASE, 'mergeability'),
                ('unknown mergeability', pull_request(mergeable=None), BASE, 'mergeability'),
                ('main moved', pull_request(), OTHER, 'main moved'),
                ('new test merge', pull_request(merge_commit_sha=OTHER), BASE, 'test merge changed'),
                ('no test merge', pull_request(merge_commit_sha=None), BASE, 'test merge changed'),
                ('new head', pull_request(head={'sha': OTHER, 'repo': {'id': 7}}), BASE, 'no validation run'),
                ('new base', pull_request(base={'sha': OTHER, 'ref': 'main', 'repo': {'id': 7}}), OTHER, 'no validation run')]:
            with self.subTest(name=name):
                result = choose(runs, pr, main)
                self.assertEqual(result['candidates'], [])
                self.assertEqual(len(result['skipped']), 1)
                self.assertIn(reason, result['skipped'][0])

    def test_the_validation_title_binds_number_head_base_and_test_merge(self):
        for old, new in [('pr:55', 'pr:56'), (HEAD, OTHER), (BASE, OTHER), (MERGE, OTHER)]:
            runs = head_runs(sanitizers='failure')
            runs[p.CI]['display_title'] = VALIDATION_TITLE.replace(old, new)
            with self.subTest(old=old):
                self.assertEqual(choose(runs), {'candidates': [], 'skipped': [
                    'the test merge changed since the latest validation; a fresh CI run is required']})
        for title in ('CI validation / pull_request / refs/pull/55/merge', '', VALIDATION_TITLE + ' extra',
                      VALIDATION_TITLE.replace('v2', 'v1'), METADATA_TITLE.replace('edited', 'opened')):
            runs = head_runs(sanitizers='failure')
            runs[p.CI]['display_title'] = title
            with self.subTest(title=title):
                self.assertEqual(choose(runs)['skipped'], ['a CI run of this head has no recognized binding in its title'])
        only_metadata = head_runs(sanitizers='failure')
        only_metadata[p.CI]['display_title'] = METADATA_TITLE
        self.assertEqual(choose(only_metadata)['skipped'], ['no validation run for this head'])
        # The newest validation decides, not an older one that still matches.
        newer = dict(head_runs(sanitizers='failure'),
                     newer=run(p.CI, 30, 'failure', title=VALIDATION_TITLE.replace(MERGE, OTHER)))
        self.assertEqual(choose(newer)['candidates'], [])

    def test_only_runs_linked_to_exactly_this_pull_request_and_head_count(self):
        link = {'number': 55, 'head': {'sha': HEAD}, 'base': {'sha': BASE}}
        for name, change in [('no link', {'pull_requests': []}), ('missing link', {'pull_requests': None}),
                             ('two links', {'pull_requests': [link, {**link, 'number': 56}]}),
                             ('other number', {'pull_requests': [{**link, 'number': 56}]}),
                             ('other head', {'pull_requests': [{**link, 'head': {'sha': OTHER}}]}),
                             ('other base', {'pull_requests': [{**link, 'base': {'sha': OTHER}}]}),
                             ('malformed link', {'pull_requests': ['55']}),
                             ('push event', {'event': 'push'}), ('manual event', {'event': 'workflow_dispatch'}),
                             ('other head sha', {'head_sha': OTHER}), ('foreign repository', {'repository': {'id': 8}}),
                             ('fork head', {'head_repository': {'id': 8}}), ('missing head repository', {'head_repository': None}),
                             ('other workflow', {'path': '.github/workflows/release.yml'}),
                             ('unlisted workflow', {'path': '.github/workflows/macos-15-runtime.yml'})]:
            runs = head_runs(sanitizers='failure')
            runs[SANITIZERS].update(change)
            with self.subTest(name=name):
                # The run is not this pull request's, so it is not rerun, and the
                # validation keeps waiting for a sanitizers run that is.
                result = choose(runs)
                self.assertEqual(result['candidates'], [])
                self.assertEqual(result['skipped'], ['the validation run waits for the original workflows to pass'])
        # An entry that is not a run is not this pull request's either.
        mixed = list(head_runs(sanitizers='failure').values()) + ['run', None]
        self.assertEqual(selected(choose(mixed)), [(SANITIZERS, 'original', ())])

    def test_only_the_newest_run_of_a_workflow_is_offered(self):
        runs = head_runs()
        older_failure = dict(runs, old=run(SANITIZERS, 1, 'failure', id=900))
        self.assertEqual(selected(choose(older_failure)), [(p.CI, 'validation', (p.BRIDGE,))])
        runs = head_runs(sanitizers='failure')
        newer_success = dict(runs, new=run(SANITIZERS, 40))
        self.assertEqual(selected(choose(newer_success)), [(p.CI, 'validation', (p.BRIDGE,))])
        newer_failure = dict(head_runs(), new=run(SANITIZERS, 40, 'failure'))
        result = choose(newer_failure)
        self.assertEqual([(item['workflow'], item['run']['run_number']) for item in result['candidates']], [(SANITIZERS, 40)])
        # A newer validation that is still running: neither it nor the old one is rerun.
        newer_validation = dict(head_runs(), new=run(p.CI, 40, None, 'in_progress', title=VALIDATION_TITLE))
        self.assertEqual(selected(choose(newer_validation)), [])

    def test_a_ci_rerun_waits_while_another_ci_run_of_the_head_is_unfinished(self):
        runs = head_runs()
        runs['metadata'] = run(p.CI, 20, None, 'queued', title=METADATA_TITLE)
        result = choose(runs)
        self.assertEqual((selected(result), result['skipped']), ([], ['CI is still running for this head']))
        green = head_runs(validation='success')
        green['metadata'] = run(p.CI, 20, 'failure', title=METADATA_TITLE)
        green['queued'] = run(p.CI, 19, None, 'in_progress', title=METADATA_TITLE)
        result = choose(green)
        self.assertEqual((selected(result), result['skipped']), ([], ['CI is still running for this head']))
        # The original workflows have their own concurrency groups and do not wait.
        busy = head_runs(sanitizers='failure')
        busy['metadata'] = run(p.CI, 20, None, 'queued', title=METADATA_TITLE)
        self.assertEqual(selected(choose(busy)), [(SANITIZERS, 'original', ())])

    def test_attempts_and_age_are_bounded(self):
        self.assertEqual((p.MAX_ATTEMPTS, p.MAX_AGE), (5, timedelta(hours=24)))
        for attempt, offered in [(1, True), (4, True), (5, False), (6, False), (50, False)]:
            runs = head_runs(sanitizers='failure')
            runs[SANITIZERS]['run_attempt'] = attempt
            result = choose(runs)
            with self.subTest(attempt=attempt):
                self.assertEqual(bool(result['candidates']), offered)
                if not offered:
                    self.assertIn(f'{SANITIZERS}: run already has {attempt} attempts', result['skipped'])
        created = datetime(2026, 12, 24, 2, 4, 52, tzinfo=timezone.utc)
        for age, offered in [(timedelta(0), True), (timedelta(hours=24), True), (timedelta(hours=24, seconds=1), False),
                             (timedelta(days=7), False)]:
            for runs in (head_runs(sanitizers='failure'), head_runs()):
                result = choose(runs, now=created + age)
                with self.subTest(age=age, stage=selected(result)):
                    self.assertEqual(bool(result['candidates']), offered)
                    if not offered:
                        self.assertTrue(any(reason.endswith('run was created more than 24 hours ago')
                                            for reason in result['skipped']), result['skipped'])
        for created_at in (None, '2026-12-24T02:04:52', '2026-12-25T02:04:52Z', 'yesterday'):
            runs = head_runs(sanitizers='failure')
            runs[SANITIZERS]['created_at'] = created_at
            with self.subTest(created_at=created_at), self.assertRaises((ValueError, TypeError)):
                choose(runs)

    def test_once_pull_requests_run_their_gates_through_ci_the_bridge_is_not_awaited(self):
        runs = head_runs(platforms='skipped', sanitizers='skipped')
        self.assertEqual(selected(choose(runs)), [])
        # No bridge step runs then, so only an unacquired job justifies the rerun.
        self.assertEqual(selected(choose(runs, active=True)), [(p.CI, 'validation', ())])

    def test_malformed_pull_requests_and_runs_are_errors_not_decisions(self):
        runs = list(head_runs(sanitizers='failure').values())
        for pr in (None, pull_request(number=0), pull_request(number='55'), pull_request(head={'sha': 'main'}),
                   pull_request(base={'sha': None, 'ref': 'main'})):
            with self.subTest(pr=pr), self.assertRaises(ValueError):
                p.pull_request(pr, REPOSITORY, BASE, runs, NOW)
        for arguments in ((pull_request(), {'id': None}, BASE, runs, NOW), (pull_request(), REPOSITORY, 'main', runs, NOW),
                          (pull_request(), REPOSITORY, BASE, None, NOW)):
            with self.assertRaises(ValueError):
                p.pull_request(*arguments)
        for key, value in [('id', None), ('id', 0), ('run_number', '3'), ('run_attempt', 0), ('run_attempt', True)]:
            bad = head_runs(sanitizers='failure')
            bad[SANITIZERS][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                choose(bad)


class MainSelectionTests(unittest.TestCase):
    def push(self, number=1, conclusion='failure', status='completed', **changes):
        value = run(p.CI, number, conclusion, status, title='CI validation / push / refs/heads/main',
                    event='push', head_branch='main', head_sha=BASE, pull_requests=[])
        value.update({'display_title' if key == 'title' else key: item for key, item in changes.items()})
        return value

    def choose(self, runs, main=BASE, now=NOW):
        return p.main_branch(main, REPOSITORY, runs, now)

    def test_the_newest_ci_run_of_main_s_current_commit_is_offered(self):
        self.assertEqual(selected(self.choose([self.push()])), [(p.CI, 'main', ())])
        recovery = self.push(2, event='workflow_dispatch', title='CI / Dependabot merge #112')
        result = self.choose([self.push(1, 'success'), recovery])
        self.assertEqual([item['run']['run_number'] for item in result['candidates']], [2])
        self.assertEqual(self.choose([self.push(1), self.push(2, 'success')])['candidates'], [])
        for conclusion in ('success', 'cancelled', 'skipped', 'timed_out', None):
            self.assertEqual(self.choose([self.push(1, conclusion)]), {'candidates': [], 'skipped': []})
        self.assertEqual(self.choose([]), {'candidates': [], 'skipped': []})

    def test_a_run_of_an_older_main_commit_or_another_branch_is_never_offered(self):
        self.assertEqual(self.choose([self.push()], main=OTHER)['candidates'], [])
        for change in ({'head_branch': 'develop'}, {'head_branch': 'feature'}, {'event': 'pull_request'},
                       {'event': 'merge_group'}, {'event': 'schedule'}, {'path': '.github/workflows/release.yml'},
                       {'path': PLATFORMS}, {'repository': {'id': 8}}, {'head_repository': {'id': 8}}, {'head_sha': OTHER}):
            with self.subTest(change=change):
                self.assertEqual(self.choose([self.push(**change)])['candidates'], [])

    def test_main_waits_for_unfinished_ci_and_keeps_the_same_bounds(self):
        result = self.choose([self.push(2), self.push(1, None, 'in_progress', event='workflow_dispatch')])
        self.assertEqual(result, {'candidates': [], 'skipped': ['CI is still running on main']})
        self.assertEqual(self.choose([self.push(1), self.push(2, None, 'queued')]), {'candidates': [], 'skipped': []})
        self.assertEqual(self.choose([self.push(run_attempt=5)]),
                         {'candidates': [], 'skipped': [p.CI + ': run already has 5 attempts']})
        self.assertEqual(self.choose([self.push()], now=NOW + timedelta(days=2)),
                         {'candidates': [], 'skipped': [p.CI + ': run was created more than 24 hours ago']})
        for arguments in (('main', REPOSITORY, [], NOW), (BASE, {}, [], NOW), (BASE, REPOSITORY, None, NOW)):
            with self.assertRaises(ValueError):
                p.main_branch(*arguments)
        with self.assertRaises(ValueError):
            self.choose([self.push(id=0)])


def workflows():
    """Every workflow file, parsed. Ruby's YAML 1.1 loader reads `on` as true."""
    paths = sorted((ROOT / '.github/workflows').glob('*.y*ml'))
    definitions = json.loads(subprocess.check_output(
        ['ruby', '-ryaml', '-rjson', '-e', 'puts ARGV.map { |path| YAML.safe_load(File.read(path)) }.to_json',
         *map(str, paths)], text=True))
    return {'.github/workflows/' + path.name: definition for path, definition in zip(paths, definitions)}


class RepositoryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflows = workflows()

    def job_steps(self, path, name):
        found = [job for job in self.workflows[path]['jobs'].values() if job.get('name') == name]
        self.assertEqual(len(found), 1, (path, name))
        return [item.get('name') for item in found[0].get('steps', [])]

    def test_rerun_workflows_are_reviewed_validation_workflows_and_never_release_or_coordination(self):
        cleanup = json.loads((ROOT / 'scripts/ci-cleanup-workflows.json').read_text())
        self.assertLessEqual(set(p.WORKFLOWS), set(cleanup['merged_pr_pull_request_workflow_allowlist']))
        self.assertFalse(set(p.WORKFLOWS) & set(cleanup['always_preserved_workflows']))
        protected = load('cleanup_selector', 'merged_pr_cleanup_plan.py').PROTECTED
        for path in p.WORKFLOWS:
            self.assertIn(path, self.workflows)
            self.assertIsNone(protected.search(path), path)
        self.assertEqual(len(set(p.WORKFLOWS)), len(p.WORKFLOWS))
        self.assertTrue(set(p.AGGREGATES) <= set(p.WORKFLOWS))

    def test_the_original_workflows_are_exactly_the_bridge_s_inventory(self):
        bridge = load('legacy', 'legacy-ci-results.py')
        self.assertEqual(set(p.LEGACY), set(bridge.LEGACY))
        self.assertFalse(set(p.OPTIONAL) & set(bridge.LEGACY))
        policy = load('ci_policy', 'ci-policy.py')
        self.assertEqual({path.rsplit('/', 1)[1] for path in p.LEGACY}, set(policy.STANDALONE))

    def test_every_aggregate_and_its_reporting_step_exists_in_the_workflow_files(self):
        ci = self.workflows[p.CI]['jobs']
        self.assertEqual([step for step in self.job_steps(p.CI, p.REQUIRED) if step],
                         [p.METADATA_STEP, p.DEPENDENCIES, p.BRIDGE])
        for path, aggregates in p.AGGREGATES.items():
            for name, step in aggregates.items():
                if ' / ' in name:
                    caller, child = name.split(' / ')
                    called = [job['uses'] for job in ci.values() if job.get('name') == caller]
                    self.assertEqual(len(called), 1, name)
                    self.assertIn(step, self.job_steps('.github/workflows/' + called[0].rsplit('/', 1)[1], child))
                else:
                    self.assertIn(step, self.job_steps(path, name))
        # Every job that waits for others with always() is a listed aggregate.
        for path in p.WORKFLOWS:
            for job in self.workflows[path]['jobs'].values():
                if 'always()' in str(job.get('if', '')) and job.get('needs'):
                    self.assertIn(job['name'], p.AGGREGATES.get(path, {}), (path, job['name']))

    def test_titles_are_the_ones_ci_writes_and_the_other_policies_read(self):
        source = (ROOT / '.github/workflows/ci.yml').read_text()
        self.assertIn("format('CI validation v2 pr:{0} head:{1} base:{2} source:{3} release:{4} asan:{5} concurrency:{6}'", source)
        self.assertIn("format('CI metadata-only v1 pr:{0} head:{1} base:{2} action:{3} source:{4}'", source)
        verifier = load('verify_ci_metadata', 'verify-ci-metadata.py')
        metadata = load('ci_metadata_policy', 'ci-metadata-policy.py')
        self.assertEqual(p.VALIDATION.fullmatch(VALIDATION_TITLE).groups(), ('55', HEAD, BASE, MERGE))
        self.assertEqual(verifier.TITLE.fullmatch(VALIDATION_TITLE).groups()[:4], ('55', HEAD, BASE, MERGE))
        self.assertEqual(p.METADATA.fullmatch(METADATA_TITLE).groups(), ('55', HEAD, BASE, MERGE))
        self.assertEqual(metadata.TITLE.fullmatch(METADATA_TITLE).groups(), ('55', HEAD, BASE, 'edited', MERGE))
        self.assertIsNone(p.VALIDATION.fullmatch(METADATA_TITLE))
        self.assertIsNone(p.METADATA.fullmatch(VALIDATION_TITLE))

    def test_the_dependabot_identity_is_the_coordinator_s(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        try:
            coordinator = load('dependabot_merge_policy', 'dependabot-merge-policy.py')
        finally:
            sys.path.remove(str(ROOT / 'scripts'))
        self.assertEqual((p.BOT, p.APP, p.REPOSITORY), (coordinator.BOT, coordinator.APP, coordinator.REPOSITORY))
        self.assertTrue(p.bot({'user': dict(p.BOT)}))
        for user in ({**p.BOT, 'id': 1}, {**p.BOT, 'type': 'User'}, {**p.BOT, 'login': 'dependabot'}, None):
            self.assertFalse(p.bot({'user': user}))


if __name__ == '__main__':
    unittest.main()
