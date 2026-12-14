"""Verified-tree reuse: positive controls for both rollout shapes, and every
piece of evidence whose absence, staleness or change must leave main with its
full validation."""
import contextlib
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('ci_verified_tree', ROOT / 'scripts/ci_verified_tree.py')
proof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proof)
adapter = proof.adapter

HEAD, BASE, MERGE, MAIN, TREE, OTHER = ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40, 'e' * 40, 'f' * 40)
REPO, ROUTE = proof.REPOSITORY, proof.ROUTE
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
STAMP = lambda delta: (NOW - delta).isoformat().replace('+00:00', 'Z')
TESTS = {'test ' + name for name in ('iOS', 'iPadOS', 'Mac-Catalyst', 'tvOS', 'watchOS', 'visionOS')}
DIAGNOSTIC = 'Compare original and explicit visionOS tab mounting'


def title(number=101, head=HEAD, base=BASE, source=MERGE, release=False):
    return (f'CI validation v2 pr:{number} head:{head} base:{base} source:{source} '
            f'release:{str(release).lower()} asan:false concurrency:false')


def metadata_title(number=101, head=HEAD, base=BASE, source=MERGE):
    return f'CI metadata-only v1 pr:{number} head:{head} base:{base} action:labeled source:{source}'


def references(number=101, source=MERGE):
    return [dict(path=f'{REPO}/.github/workflows/{name}@{source}', sha=source, ref=f'refs/pull/{number}/merge')
            for name in adapter.LEGACY]


class World:
    """A squash-merged pull request and its validation, as the API reports them."""

    def __init__(self, aggregate=False, release=False, author='octocat', documentation=True, unselected=()):
        self.aggregate = aggregate
        self.commits = {MAIN: dict(sha=MAIN, parents=[dict(sha=BASE)], tree=dict(sha=TREE)),
                        MERGE: dict(sha=MERGE, parents=[dict(sha=BASE), dict(sha=HEAD)], tree=dict(sha=TREE))}
        self.pulls = [dict(number=101)]
        self.pr = dict(number=101, state='closed', merged=True, merge_commit_sha=MAIN, user=dict(login=author),
                       base=dict(ref='main', sha=BASE, repo=dict(id=7, full_name=REPO)),
                       head=dict(sha=HEAD, repo=dict(id=7)))
        self.workflow = dict(id=500, path=proof.WORKFLOW, state='active')
        self.runs, self.jobs, self.checks, self.calls, self.hooks = {}, {}, {}, [], []
        self.identity = 1000
        self.validation = self.run('ci.yml', display_title=title(release=release), run_number=230,
                                   referenced_workflows=references())
        run = self.validation
        self.job(run, 'CI Plan', steps=[('Verify actual bot merge before recovery', 'skipped'),
                                        ('Find pull request validation of this exact tree', 'success'),
                                        ('Plan exact changed paths', 'success'), ('Select rollout mode', 'success')])
        self.job(run, 'CI and public operations policy',
                 steps=[(name, 'success') for name in adapter.PRIMARY['CI and public operations policy']])
        self.job(run, proof.DOCUMENTATION, *(() if documentation else ('skipped',)),
                 steps=[(adapter.PRIMARY[proof.DOCUMENTATION], 'success')] if documentation else [])
        self.job(run, proof.CONSUMER, steps=[(adapter.PRIMARY[proof.CONSUMER], 'success')])
        self.standalone = {}
        for filename, (caller, children) in adapter.LEGACY.items():
            if not aggregate or filename in unselected:
                self.job(run, caller, 'skipped')
            else:
                self.children(run, children, caller + ' / ')
            if not aggregate:
                self.standalone[filename] = self.run(filename, display_title='feat: change', run_number=40)
                self.children(self.standalone[filename], children, '')
        self.job(run, proof.REQUIRED, steps=[(proof.VERIFY_STEP, 'skipped'), (proof.REQUIRE_STEP, 'success'),
                                             (proof.BRIDGE_STEP, 'skipped' if aggregate else 'success')])

    def run(self, filename, **fields):
        self.identity += 1
        run = {**dict(id=self.identity, run_attempt=1, event='pull_request', head_sha=HEAD,
                      path='.github/workflows/' + filename, workflow_id=500 if filename == 'ci.yml' else 600,
                      status='completed', conclusion='success', check_suite_id=self.identity + 5000,
                      created_at=STAMP(timedelta(hours=3)), repository=dict(id=7), head_repository=dict(id=7),
                      pull_requests=[], referenced_workflows=[]), **fields}
        self.runs[run['id']] = run
        self.jobs[run['id'], 1] = []
        return run

    def job(self, run, name, conclusion='success', steps=()):
        self.identity += 1
        job, check = self.identity, self.identity + 20000
        self.jobs[run['id'], run['run_attempt']].append(dict(
            id=job, name=name, run_id=run['id'], run_attempt=run['run_attempt'], head_sha=HEAD,
            status='completed', conclusion=conclusion, completed_at=STAMP(timedelta(hours=1)),
            check_run_url=f'https://api.github.com/{ROUTE}check-runs/{check}',
            steps=[dict(name=step, status='completed', conclusion=result) for step, result in steps]))
        self.checks[check] = dict(id=check, name=name, app=dict(id=15368), head_sha=HEAD, status='completed',
                                  conclusion=conclusion, check_suite=dict(id=run['check_suite_id']),
                                  details_url=f"https://github.com/{REPO}/actions/runs/{run['id']}/job/{job}")
        return self.jobs[run['id'], run['run_attempt']][-1]

    def children(self, run, children, prefix):
        for child, step in children.items():
            if step is None:
                self.job(run, prefix + child, 'skipped')
                continue
            steps = [(name, 'success') for name in ((step,) if isinstance(step, str) else step)]
            if child in TESTS:
                steps.append((DIAGNOSTIC, 'skipped'))
            self.job(run, prefix + child, steps=steps)

    def named(self, name, run=None):
        run = run or self.validation
        return next(job for job in self.jobs[run['id'], run['run_attempt']] if job['name'] == name)

    def check(self, job):
        return self.checks[int(job['check_run_url'].rsplit('/', 1)[1])]

    def step(self, job, name):
        return next(step for step in job['steps'] if step['name'] == name)

    def get(self, route):
        assert route.startswith(ROUTE), route
        path = route[len(ROUTE):]
        self.calls.append(path)
        for hook in self.hooks:
            hook(path, self.calls.count(path))
        if path.startswith('git/commits/'):
            return copy.deepcopy(self.commits[path.rsplit('/', 1)[1]])
        if path == 'pulls/101':
            return copy.deepcopy(self.pr)
        if path == 'actions/workflows/ci.yml':
            return copy.deepcopy(self.workflow)
        if match := re.fullmatch(r'actions/runs/(\d+)', path):
            return copy.deepcopy(self.runs[int(match[1])])
        if match := re.fullmatch(r'check-runs/(\d+)', path):
            return copy.deepcopy(self.checks[int(match[1])])
        raise AssertionError(route)

    def pages(self, route, key=None):
        assert route.startswith(ROUTE), route
        path = route[len(ROUTE):]
        self.calls.append(path)
        for hook in self.hooks:
            hook(path, self.calls.count(path))
        if path == f'commits/{MAIN}/pulls' and key is None:
            return copy.deepcopy(self.pulls)
        if path == f'actions/workflows/500/runs?head_sha={HEAD}' and key == 'workflow_runs':
            return copy.deepcopy([r for r in self.runs.values() if r['path'].endswith('/ci.yml')])
        if path == f'actions/runs?head_sha={HEAD}&event=pull_request' and key == 'workflow_runs':
            return copy.deepcopy([r for r in self.runs.values() if r['event'] == 'pull_request'])
        if (match := re.fullmatch(r'actions/runs/(\d+)/attempts/(\d+)/jobs', path)) and key == 'jobs':
            return copy.deepcopy(self.jobs[int(match[1]), int(match[2])])
        raise AssertionError(route)

    env = dict(GITHUB_REPOSITORY=REPO, GITHUB_REF='refs/heads/main', GITHUB_SHA=MAIN)

    def push(self):
        return dict(ref='refs/heads/main', before=BASE, after=MAIN, deleted=False, forced=False)

    def prove(self, event_name='push', event=None, env=None, **options):
        return proof.prove(self, event_name, self.push() if event is None else event,
                           self.env if env is None else env, now=NOW, **options)

    def rerun(self, run, **fields):
        """A new attempt of an existing run, with the same jobs unless changed."""
        previous = self.jobs[run['id'], run['run_attempt']]
        run.update(run_attempt=run['run_attempt'] + 1, **fields)
        self.jobs[run['id'], run['run_attempt']] = []
        for job in previous:
            self.job(run, job['name'], job['conclusion'], [(s['name'], s['conclusion']) for s in job['steps']])


class PositiveControls(unittest.TestCase):
    def test_transition_shape_reuses_every_gate_the_original_workflows_passed(self):
        world = World()
        record = world.prove()
        self.assertEqual(record, dict(
            pr=101, head=HEAD, base=BASE, merge=MERGE, commit=MAIN, tree=TREE,
            run=world.validation['id'], attempt=1,
            runs=[[name, world.standalone[name]['id'], 1] for name in sorted(adapter.LEGACY)],
            jobs=list(proof.REUSABLE)))
        self.assertEqual(json.loads(json.dumps(record)), record)

    def test_policy_coverage_and_the_exact_commit_consumer_always_run_on_main(self):
        for world in (World(), World(aggregate=True, release=True), World(aggregate=True, author='dependabot[bot]')):
            self.assertFalse({'policy', 'coverage', 'remote-consumer'} & set(world.prove()['jobs']))
        self.assertFalse({'policy', 'coverage', 'remote-consumer'} & set(proof.REUSABLE))
        self.assertEqual(set(proof.GATES) | {'documentation'}, set(proof.REUSABLE))
        self.assertLessEqual(set(proof.GATES.values()) | {'coverage.yml'}, set(adapter.LEGACY))

    def test_aggregate_shape_reuses_only_what_the_validation_itself_ran(self):
        world = World(aggregate=True, release=True)
        record = world.prove()
        self.assertEqual((record['runs'], record['jobs']), ([], list(proof.REUSABLE)))
        self.assertFalse(any('event=pull_request' in call for call in world.calls))
        world = World(aggregate=True, release=True, unselected={'platforms.yml', 'docs-ci.yml'}, documentation=False)
        self.assertEqual(world.prove()['jobs'], ['core', 'sanitizers', 'performance', 'migration'])

    def test_platform_builds_an_ordinary_pull_request_may_have_narrowed_are_not_reused(self):
        # Product scope can skip an unaffected consumer build in an ordinary
        # pull request and still report success; main always builds them all.
        self.assertNotIn('platforms', World(aggregate=True).prove()['jobs'])
        self.assertEqual(World(aggregate=True).prove()['jobs'],
                         [job for job in proof.REUSABLE if job != 'platforms'])
        self.assertIn('platforms', World(aggregate=True, release=True).prove()['jobs'])
        self.assertIn('platforms', World(aggregate=True, author='dependabot[bot]').prove()['jobs'])
        # Standalone jobs run only while the aggregate variable, which product
        # scope requires, is off.
        self.assertIn('platforms', World().prove()['jobs'])

    def test_documentation_is_reused_only_when_the_validation_ran_it(self):
        self.assertNotIn('documentation', World(documentation=False).prove()['jobs'])
        self.assertIn('core', World(documentation=False).prove()['jobs'])

    def test_recovery_dispatch_reuses_only_the_pull_request_it_names(self):
        world = World(author='dependabot[bot]')
        record = world.prove('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr='101')))
        self.assertEqual(record['pr'], 101)
        with self.assertRaisesRegex(ValueError, 'another pull request'):
            world.prove('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr='102')))

    def test_superseded_and_metadata_runs_of_the_same_binding_do_not_block(self):
        world = World()
        world.run('ci.yml', display_title=title(), run_number=229, conclusion='cancelled',
                  referenced_workflows=[])
        world.run('ci.yml', display_title=metadata_title(), run_number=231, referenced_workflows=references())
        self.assertEqual(world.prove()['run'], world.validation['id'])

    def test_a_managed_ready_check_in_the_job_list_is_not_validation_evidence(self):
        world = World(author='dependabot[bot]')
        run = world.validation
        ready = world.job(run, 'Dependabot Merge Ready')
        check = world.check(ready)
        ready['id'] = check['id']
        check.update(external_id=f'dependabot-policy:101:{HEAD}',
                     details_url=f"https://github.com/{REPO}/runs/{check['id']}")
        self.assertEqual(world.prove()['run'], run['id'])
        check.update(external_id=f'dependabot-policy:102:{HEAD}')
        with self.assertRaises(ValueError):
            world.prove()


class Eligibility(unittest.TestCase):
    def test_only_a_main_merge_looks_anything_up(self):
        world = World()
        push = world.push()
        cases = [('pull_request', dict(action='opened', pull_request={}), world.env),
                 ('merge_group', dict(action='checks_requested'), world.env),
                 ('workflow_dispatch', {}, world.env),
                 ('workflow_dispatch', dict(inputs=None), world.env),
                 ('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr='')), world.env),
                 ('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr='0101')), world.env),
                 ('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr=101)), world.env),
                 ('workflow_dispatch', dict(inputs=dict(dependabot_merge_pr='101')),
                  {**world.env, 'GITHUB_REF': 'refs/heads/topic'}),
                 ('schedule', {}, world.env), (None, push, world.env),
                 ('push', {**push, 'ref': 'refs/heads/develop'}, {**world.env, 'GITHUB_REF': 'refs/heads/develop'}),
                 ('push', {**push, 'ref': 'refs/tags/7.1.0'}, world.env),
                 ('push', {**push, 'after': OTHER}, world.env),
                 ('push', {**push, 'deleted': True}, world.env),
                 ('push', {**push, 'forced': True}, world.env),
                 ('push', push, {**world.env, 'GITHUB_SHA': 'main'}),
                 ('push', push, {**world.env, 'GITHUB_REF': 'refs/heads/topic'}),
                 ('push', [], world.env)]
        for index, (name, event, env) in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(proof.Ineligible):
                world.prove(name, event, env)
        with self.assertRaises(ValueError):
            world.prove('push', push, {**world.env, 'GITHUB_REPOSITORY': 'fork/InnoRouter'})
        self.assertEqual(world.calls, [])


class NoReuse(unittest.TestCase):
    """Each mutation alone must leave main without a reuse record."""

    def rejects(self, mutations, **shape):
        for index, mutate in enumerate(mutations):
            world = World(**shape)
            world.prove()
            mutate(world)
            with self.subTest(index=index, **shape), self.assertRaises(ValueError):
                world.prove()

    def test_the_tree_and_the_base_must_be_the_ones_the_pull_request_tested(self):
        def newer_base(world):
            # Merged on a main that moved after the validation: the commit,
            # the push and even the recorded base agree, the test merge does not.
            world.commits[MAIN]['parents'] = [dict(sha=OTHER)]
            world.pr['base']['sha'] = OTHER
            world.push = lambda: dict(ref='refs/heads/main', before=OTHER, after=MAIN)
        self.rejects([
            lambda w: w.commits[MERGE]['tree'].update(sha=OTHER),
            lambda w: w.commits[MAIN]['tree'].update(sha=OTHER),
            lambda w: w.commits[MAIN].update(parents=[dict(sha=OTHER)]),
            lambda w: w.commits[MAIN].update(parents=[dict(sha=BASE), dict(sha=HEAD)]),
            lambda w: w.commits[MAIN].update(parents=[]),
            lambda w: w.commits[MAIN].update(sha=OTHER),
            lambda w: w.commits[MERGE].update(parents=[dict(sha=HEAD), dict(sha=BASE)]),
            lambda w: w.commits[MERGE].update(parents=[dict(sha=OTHER), dict(sha=HEAD)]),
            lambda w: w.commits[MERGE].update(sha=OTHER),
            lambda w: w.pr['base'].update(sha=OTHER),
            lambda w: setattr(w, 'push', lambda: dict(ref='refs/heads/main', before=OTHER, after=MAIN)),
            newer_base])

    def test_the_commit_must_be_one_same_repository_squash_merge(self):
        self.rejects([
            lambda w: w.pulls.clear(),
            lambda w: w.pulls.append(dict(number=102)),
            lambda w: w.pulls[0].update(number='101'),
            lambda w: w.pr.update(merged=False),
            lambda w: w.pr.update(state='open'),
            lambda w: w.pr.update(merge_commit_sha=OTHER),
            lambda w: w.pr.update(number=102),
            lambda w: w.pr['base'].update(ref='develop'),
            lambda w: w.pr['base']['repo'].update(full_name='fork/InnoRouter'),
            lambda w: w.pr['head']['repo'].update(id=8),
            lambda w: w.pr['head'].update(repo=None),
            lambda w: w.pr['head'].update(sha='main'),
            lambda w: w.pr['head'].update(sha=MAIN)])

    def test_every_ci_run_of_the_head_must_be_this_pull_request_on_this_base(self):
        def another(world, **fields):
            world.run('ci.yml', **{'display_title': title(), 'run_number': 229,
                                   'referenced_workflows': references(), **fields})
        def moved_base(world):
            # An earlier event of the same head merged with an older main, and
            # the original workflows it started may be the ones still latest.
            world.commits[OTHER] = dict(sha=OTHER, parents=[dict(sha='9' * 40), dict(sha=HEAD)], tree=dict(sha=TREE))
            another(world, display_title=title(source=OTHER))
        self.rejects([
            lambda w: w.workflow.update(state='disabled_manually'),
            lambda w: w.workflow.update(path='.github/workflows/other.yml'),
            lambda w: w.validation.update(display_title='feat: change'),
            lambda w: w.validation.update(display_title=title() + ' '),
            lambda w: w.validation.update(display_title=metadata_title()),
            lambda w: w.validation.update(display_title=title(number=102)),
            lambda w: w.validation.update(display_title=title(base=OTHER)),
            lambda w: w.validation.update(display_title=title(head=OTHER)),
            lambda w: w.validation.update(event='workflow_dispatch'),
            lambda w: w.validation.update(head_sha=OTHER),
            lambda w: w.validation.update(workflow_id=501),
            lambda w: w.validation.update(repository=dict(id=8)),
            lambda w: w.validation.update(head_repository=dict(id=8)),
            lambda w: w.validation.update(head_repository=None),
            lambda w: another(w, display_title='CI validation / workflow_dispatch / refs/heads/topic',
                              event='workflow_dispatch'),
            lambda w: another(w, display_title=title(number=102)),
            lambda w: another(w, display_title=title(base=OTHER)),
            lambda w: another(w, display_title=metadata_title(number=102), run_number=231),
            lambda w: another(w, display_title=metadata_title(base=OTHER), run_number=231),
            moved_base])

    def test_the_latest_real_validation_must_have_succeeded(self):
        def newer(world, **fields):
            world.run('ci.yml', **{'display_title': title(), 'run_number': 231,
                                   'referenced_workflows': references(), **fields})
        self.rejects([
            lambda w: w.validation.update(conclusion='failure'),
            lambda w: w.validation.update(conclusion='cancelled'),
            lambda w: w.validation.update(conclusion='skipped'),
            lambda w: w.validation.update(status='in_progress', conclusion=None),
            lambda w: w.validation.update(status='queued', conclusion=None),
            lambda w: newer(w, conclusion='failure'),
            lambda w: newer(w, status='in_progress', conclusion=None),
            lambda w: newer(w, conclusion='cancelled'),
            # A newer success has no jobs recorded here: it, not the older
            # success, is the one that would have to be proven.
            lambda w: newer(w)])

    def test_the_run_itself_must_reference_the_test_merge(self):
        self.rejects([
            lambda w: w.validation.update(referenced_workflows=[]),
            lambda w: w.validation.pop('referenced_workflows'),
            lambda w: w.validation.update(referenced_workflows=references(source=OTHER)),
            lambda w: w.validation.update(referenced_workflows=references(number=102)),
            lambda w: w.validation.update(referenced_workflows=references()[1:]),
            lambda w: w.validation.update(referenced_workflows=references() + references()[:1]),
            lambda w: w.validation['referenced_workflows'][0].update(ref='refs/heads/main'),
            lambda w: w.validation['referenced_workflows'][0].update(sha=OTHER)])

    def test_the_required_gate_must_be_a_real_evaluation(self):
        required = lambda w: w.named(proof.REQUIRED)
        mutations = [
            lambda w: w.step(required(w), proof.REQUIRE_STEP).update(conclusion='skipped'),
            lambda w: w.step(required(w), proof.REQUIRE_STEP).update(conclusion='failure'),
            lambda w: w.step(required(w), proof.VERIFY_STEP).update(conclusion='success'),
            lambda w: w.step(required(w), proof.BRIDGE_STEP).update(conclusion='failure'),
            lambda w: w.step(required(w), proof.BRIDGE_STEP).update(conclusion='cancelled'),
            lambda w: required(w)['steps'].pop(),
            lambda w: required(w)['steps'].append(dict(name=proof.REQUIRE_STEP, status='completed', conclusion='success')),
            lambda w: required(w)['steps'].append(dict(name='Unknown', status='completed', conclusion='skipped')),
            lambda w: required(w).update(conclusion='failure'),
            lambda w: w.check(required(w)).update(conclusion='failure')]
        self.rejects(mutations)
        self.rejects(mutations, aggregate=True, release=True)
        # The bridge's own result fixes the shape. Where it did not run, the
        # original workflows are no evidence and only what the validation ran
        # itself counts; where it ran, the validation cannot also have run
        # aggregate gates.
        world = World()
        world.step(required(world), proof.BRIDGE_STEP).update(conclusion='skipped')
        record = world.prove()
        self.assertEqual((record['runs'], record['jobs']), ([], ['documentation']))
        self.rejects([lambda w: w.step(required(w), proof.BRIDGE_STEP).update(conclusion='success')],
                     aggregate=True, release=True)

    def test_every_job_step_and_check_of_the_validation_is_accounted_for(self):
        def drop(world, name):
            jobs = world.jobs[world.validation['id'], 1]
            jobs.remove(world.named(name))
        mutations = [
            lambda w: drop(w, 'CI Plan'),
            lambda w: drop(w, proof.DOCUMENTATION),
            lambda w: drop(w, proof.CONSUMER),
            lambda w: w.job(w.validation, 'CI Plan'),
            lambda w: w.job(w.validation, 'Unknown job'),
            lambda w: w.named('CI and public operations policy').update(conclusion='failure'),
            lambda w: w.named('CI and public operations policy')['steps'].pop(),
            lambda w: w.named('CI Plan').update(status='in_progress'),
            lambda w: w.named('CI Plan').update(run_attempt=2),
            lambda w: w.named('CI Plan').update(head_sha=OTHER),
            lambda w: w.named('CI Plan').update(check_run_url='https://example.invalid/check-runs/1'),
            lambda w: w.named(proof.CONSUMER)['steps'][0].update(conclusion='skipped'),
            lambda w: w.named(proof.DOCUMENTATION)['steps'][0].update(conclusion='failure'),
            lambda w: w.check(w.named('CI Plan'))['app'].update(id=347564),
            lambda w: w.check(w.named('CI Plan'))['check_suite'].update(id=1),
            lambda w: w.check(w.named('CI Plan')).update(head_sha=OTHER),
            lambda w: w.check(w.named('CI Plan')).update(name='CI Required'),
            lambda w: w.check(w.named('CI Plan')).update(details_url='https://example.invalid'),
            lambda w: w.check(w.named('CI Plan')).update(status='in_progress')]
        self.rejects(mutations)
        self.rejects(mutations, aggregate=True, release=True)

    def test_aggregate_children_must_be_complete_and_successful(self):
        def drop(world, name):
            world.jobs[world.validation['id'], 1].remove(world.named(name))
        self.rejects([
            lambda w: drop(w, 'CI core / gates'),
            lambda w: drop(w, 'CI platforms / test visionOS'),
            lambda w: w.named('CI core / gates').update(conclusion='failure'),
            lambda w: w.named('CI sanitizers / thread sanitizer').update(conclusion='cancelled'),
            lambda w: w.named('CI coverage / codecov').update(conclusion='success'),
            lambda w: w.named('CI core / gates')['steps'][0].update(conclusion='skipped'),
            lambda w: w.named('CI core / gates')['steps'].clear(),
            lambda w: w.named('CI platforms / build iOS')['steps'].append(
                dict(name=DIAGNOSTIC, status='completed', conclusion='skipped')),
            lambda w: w.job(w.validation, 'CI core'),
            lambda w: w.check(w.named('CI docc / docc')).update(conclusion='failure')],
            aggregate=True, release=True)

    def test_a_transition_validation_cannot_also_claim_aggregate_gates(self):
        def mixed(world):
            jobs = world.jobs[world.validation['id'], 1]
            jobs.remove(world.named('CI docc'))
            world.children(world.validation, adapter.LEGACY['docs-ci.yml'][1], 'CI docc / ')
        self.rejects([mixed])

    def test_the_original_workflows_must_be_the_latest_complete_and_successful(self):
        gates, coverage, platforms = 'principle-gates.yml', 'coverage.yml', 'platforms.yml'
        def later(world, filename, **fields):
            run = world.run(filename, display_title='feat: change', run_number=41,
                            **{'created_at': STAMP(timedelta(hours=2)), **fields})
            world.children(run, adapter.LEGACY[filename][1], '')
        def drop(world, filename, name):
            run = world.standalone[filename]
            world.jobs[run['id'], 1].remove(world.named(name, run))
        self.rejects([
            lambda w: w.runs.pop(w.standalone[gates]['id']),
            lambda w: w.standalone[gates].update(conclusion='failure'),
            lambda w: w.standalone[coverage].update(conclusion='cancelled'),
            lambda w: w.standalone[platforms].update(status='in_progress', conclusion=None),
            lambda w: w.standalone[gates].update(head_repository=dict(id=8)),
            lambda w: w.standalone[gates].update(repository=dict(id=8)),
            lambda w: w.standalone[gates].update(check_suite_id=None),
            # A later run of the same workflow is the latest, whatever it is.
            lambda w: later(w, gates, conclusion='failure'),
            lambda w: later(w, platforms, status='queued', conclusion=None),
            lambda w: w.rerun(w.standalone[gates], status='in_progress', conclusion=None),
            lambda w: w.rerun(w.standalone[gates], conclusion='failure'),
            lambda w: drop(w, gates, 'forward toolchain (Xcode 27)'),
            lambda w: drop(w, platforms, 'Platforms Required'),
            lambda w: w.job(w.standalone[gates], 'gates'),
            lambda w: w.named('gates', w.standalone[gates]).update(conclusion='failure'),
            lambda w: w.named('gates', w.standalone[gates]).update(head_sha=OTHER),
            lambda w: w.named('gates', w.standalone[gates])['steps'][0].update(conclusion='skipped'),
            lambda w: w.named('codecov', w.standalone[coverage]).update(conclusion='success'),
            lambda w: w.named('test iOS', w.standalone[platforms])['steps'][0].update(conclusion='failure'),
            lambda w: w.check(w.named('lint', w.standalone[gates]))['app'].update(id=1),
            lambda w: w.check(w.named('lint', w.standalone[gates])).update(conclusion='failure'),
            lambda w: w.check(w.named('docc', w.standalone['docs-ci.yml']))['check_suite'].update(id=1)])

    def test_an_original_workflow_run_from_an_unbound_event_proves_nothing(self):
        # Standalone runs name no merge commit. One that no bound CI validation
        # was created with may have tested this head on another base.
        def lonely(world):
            for run in world.standalone.values():
                run.update(created_at=STAMP(timedelta(hours=9)))
        def one(world):
            world.standalone['platforms.yml'].update(created_at=STAMP(timedelta(hours=3, seconds=121)))
        self.rejects([lonely, one,
                      lambda w: w.standalone['platforms.yml'].update(created_at=None),
                      lambda w: w.standalone['platforms.yml'].update(created_at='2026-12-13T09:00:00'),
                      lambda w: w.validation.update(created_at='yesterday')])
        world = World()
        world.standalone['platforms.yml'].update(created_at=STAMP(timedelta(hours=3, seconds=-119)))
        self.assertIn('platforms', world.prove()['jobs'])

    def test_a_rerun_passes_only_as_the_latest_attempt(self):
        world = World()
        gates = world.standalone['principle-gates.yml']
        world.rerun(gates)
        self.assertIn(['principle-gates.yml', gates['id'], 2], world.prove()['runs'])
        world = World()
        world.rerun(world.validation)
        self.assertEqual(world.prove()['attempt'], 2)

    def test_evidence_older_than_a_day_is_not_fresh_enough(self):
        old = STAMP(timedelta(hours=24, seconds=1))
        mutations = [lambda w: w.named(proof.REQUIRED).update(completed_at=old),
                     lambda w: w.named('CI Plan').update(completed_at=old),
                     lambda w: w.named(proof.REQUIRED).update(completed_at=STAMP(timedelta(seconds=-1))),
                     lambda w: w.named(proof.REQUIRED).update(completed_at=None),
                     lambda w: w.named(proof.REQUIRED).update(completed_at='2026-12-13T11:00:00')]
        self.rejects(mutations)
        self.rejects(mutations, aggregate=True, release=True)
        # A validation refreshed by a later event still rests on the original
        # workflows' jobs: their age counts, not only the gate's.
        self.rejects([lambda w: w.named('gates', w.standalone['principle-gates.yml']).update(completed_at=old),
                      lambda w: w.named('test visionOS', w.standalone['platforms.yml']).update(completed_at=old)])
        self.rejects([lambda w: w.named('CI platforms / test visionOS').update(completed_at=old)],
                     aggregate=True, release=True)
        world = World()
        world.named(proof.REQUIRED).update(completed_at=STAMP(timedelta(hours=23, minutes=59)))
        self.assertEqual(world.prove()['pr'], 101)

    def test_changes_while_the_proof_is_read_are_not_hidden(self):
        def on(world, suffix, count, change):
            def hook(path, seen):
                if path.endswith(suffix) and seen == count:
                    change()
            world.hooks.append(hook)
        def rerun_validation(world):
            run = f"actions/runs/{world.validation['id']}"
            on(world, run, 2, lambda: world.validation.update(run_attempt=2, status='in_progress', conclusion=None))
        def newer_validation(world):
            on(world, f'runs?head_sha={HEAD}', 2, lambda: world.run(
                'ci.yml', display_title=title(), run_number=231, status='queued', conclusion=None,
                referenced_workflows=references()))
        def foreign_validation(world):
            on(world, f'runs?head_sha={HEAD}', 2, lambda: world.run(
                'ci.yml', display_title=title(number=102), run_number=231))
        def rerun_original(world):
            on(world, 'event=pull_request', 2, lambda: world.standalone['platforms.yml'].update(
                run_attempt=2, status='in_progress', conclusion=None))
        for index, arrange in enumerate([rerun_validation, newer_validation, foreign_validation, rerun_original]):
            world = World()
            arrange(world)
            with self.subTest(index=index), self.assertRaises(ValueError):
                world.prove()
        # A metadata recheck of the same binding that merely finishes while the
        # proof is read is not evidence, so it cannot turn main red either.
        world = World()
        recheck = world.run('ci.yml', display_title=metadata_title(), run_number=231, status='in_progress',
                            conclusion=None, referenced_workflows=references())
        on(world, f'runs?head_sha={HEAD}', 2, lambda: recheck.update(status='completed', conclusion='failure'))
        self.assertEqual(world.prove()['run'], world.validation['id'])
        self.assertEqual(recheck['conclusion'], 'failure')


class Reverification(unittest.TestCase):
    def test_the_required_gate_repeats_the_proof_without_the_age_bound(self):
        # CI Required reads the evidence again after main's own jobs, which a
        # runner queue can hold for hours; identity, not age, is what it checks.
        world = World()
        record = world.prove()
        for run in (world.validation, *world.standalone.values()):
            for job in world.jobs[run['id'], 1]:
                job['completed_at'] = STAMP(timedelta(hours=30))
        with self.assertRaises(ValueError):
            world.prove()
        self.assertEqual(world.prove(check_age=False), record)
        world.standalone['principle-gates.yml'].update(conclusion='failure')
        with self.assertRaises(ValueError):
            world.prove(check_age=False)

    def test_a_rerun_after_planning_changes_the_record(self):
        world = World()
        record = world.prove()
        world.rerun(world.standalone['sanitizers.yml'])
        self.assertNotEqual(world.prove(check_age=False), record)


class Lookup(unittest.TestCase):
    def find(self, event_name, event, result=None, error=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'event.json').write_text(json.dumps(event))
            env = {**World.env, 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                   'GITHUB_STEP_SUMMARY': str(root / 'summary.md')}
            if event_name is not None:
                env['GITHUB_EVENT_NAME'] = event_name
            prove = mock.Mock(return_value=result, side_effect=error)
            output = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(proof, 'prove', prove), \
                    mock.patch('sys.argv', ['find', 'find', '--output', str(root / 'out/reuse.json')]), \
                    contextlib.redirect_stdout(output):
                code = proof.main()
            summary = (root / 'summary.md').read_text() if (root / 'summary.md').exists() else ''
            return code, json.loads((root / 'out/reuse.json').read_text()), output.getvalue(), summary

    def test_no_proof_is_not_an_error_and_never_a_record(self):
        for error in (ValueError('tree differs'), KeyError('tree'), OSError('network'), AttributeError('x'),
                      TypeError('y'), RuntimeError()):
            code, document, output, summary = self.find('push', World().push(), error=error)
            self.assertEqual((code, document['reuse']), (0, None))
            self.assertTrue(document['reason'])
            self.assertIn('every gate runs', output)
            self.assertIn('every gate runs', summary)

    def test_a_pull_request_event_reads_nothing_and_writes_no_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'event.json').write_text(json.dumps(dict(action='opened', pull_request={})))
            env = {**World.env, 'GITHUB_EVENT_NAME': 'pull_request', 'GITHUB_REF': 'refs/pull/101/merge',
                   'GITHUB_EVENT_PATH': str(root / 'event.json'), 'GITHUB_STEP_SUMMARY': str(root / 'summary.md')}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(proof.API, 'get', side_effect=AssertionError('network')), \
                    mock.patch('sys.argv', ['find', 'find', '--output', str(root / 'reuse.json')]), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(proof.main(), 0)
            self.assertEqual(json.loads((root / 'reuse.json').read_text()),
                             dict(reuse=None, reason='not a merge commit pushed to main'))
            self.assertFalse((root / 'summary.md').exists())

    def test_a_proven_record_is_written_and_summarized(self):
        record = World().prove()
        code, document, output, summary = self.find('push', World().push(), result=record)
        self.assertEqual((code, document), (0, dict(reuse=record)))
        self.assertIn('pull request 101', output)
        self.assertEqual(summary, output)

    def test_transport_is_read_only_bounded_and_scoped(self):
        api = proof.API('token')
        for route in ('repos/other/repo/pulls/1', 'user', ROUTE + 'pulls/1\r\nHost: x', ROUTE + 'pulls/1 x'):
            with self.subTest(route=route), self.assertRaises(ValueError):
                api.get(route)
        source = (ROOT / 'scripts/ci_verified_tree.py').read_text()
        for word in ('method=', 'POST', 'PATCH', 'PUT', 'DELETE', 'subprocess', 'data='):
            self.assertNotIn(word, source)
        class Paged(proof.API):
            def get(self, route):
                page = int(route.rsplit('page=', 1)[1])
                return dict(total_count=101, jobs=[dict(name=str(n)) for n in range(100 if page == 1 else 1)])
        self.assertEqual(len(Paged('token').pages(ROUTE + 'actions/runs/1/attempts/1/jobs', 'jobs')), 101)
        class Short(Paged):
            def get(self, route):
                return dict(total_count=3, jobs=[dict(name='only')])
        with self.assertRaises(ValueError):
            Short('token').pages(ROUTE + 'actions/runs/1/attempts/1/jobs', 'jobs')
        class Endless(Paged):
            def get(self, route):
                return [dict(number=1)] * 100
        with self.assertRaises(ValueError):
            Endless('token').pages(ROUTE + f'commits/{MAIN}/pulls')


REAL_API = proof.API


class Frozen(datetime):
    """The lookup's own clock reads the moment the World was built for."""

    @classmethod
    def now(cls, tz=None):
        return NOW


class Network:
    """The real transport serving a World, on a clock that each request advances.

    A request slower than its timeout fails when the timeout expires, as a
    socket would.
    """

    def __init__(self, world, seconds):
        self.world, self.seconds, self.now, self.timeouts = world, seconds, 0.0, []

    def clock(self):
        return self.now

    def api(self, token, budget=None):
        return REAL_API(token, budget, clock=self.clock)

    def opener(self, *handlers):
        assert handlers == (proof.NoRedirect,), handlers
        return self

    def open(self, request, timeout):
        assert request.get_method() == 'GET' and request.data is None
        assert 0 < timeout <= proof.REQUEST_TIMEOUT, timeout
        self.timeouts.append(timeout)
        self.now += min(self.seconds, timeout)
        if self.seconds > timeout:
            raise TimeoutError('timed out')
        route, _, query = request.full_url.removeprefix('https://api.github.com/').partition('?')
        params = [item for item in query.split('&') if item]
        rest = [item for item in params if not item.startswith(('per_page=', 'page='))]
        route += '?' + '&'.join(rest) if rest else ''
        if rest == params:
            payload = self.world.get(route)
        else:
            key = None if route.endswith('/pulls') else 'jobs' if route.endswith('/jobs') else 'workflow_runs'
            items = self.world.pages(route, key) if 'page=1' in params else []
            payload = items if key is None else {'total_count': len(items), key: items}
        return io.BytesIO(json.dumps(payload).encode())


class TimeBudget(unittest.TestCase):
    """CI Plan stops after 5 minutes, before it could record anything, so the
    lookup must end inside it; CI Required must end its repeated proof too."""

    def lookup(self, seconds, world=None):
        network = Network(world or World(), seconds)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'event.json').write_text(json.dumps(World().push()))
            env = {**World.env, 'GITHUB_EVENT_NAME': 'push', 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                   'GITHUB_STEP_SUMMARY': str(root / 'summary.md'), 'GH_TOKEN': 'token'}
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(proof, 'API', network.api), \
                    mock.patch.object(proof, 'build_opener', network.opener), \
                    mock.patch.object(proof, 'datetime', Frozen), \
                    mock.patch('sys.argv', ['find', 'find', '--output', str(root / 'reuse.json')]), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = proof.main()
            return code, json.loads((root / 'reuse.json').read_text()), (root / 'summary.md').read_text(), network

    def test_no_request_starts_after_the_budget_and_none_outlives_it(self):
        network = Network(World(), 25)
        api = REAL_API('token', timedelta(seconds=120), clock=network.clock)
        with mock.patch.object(proof, 'build_opener', network.opener):
            for _ in range(4):
                self.assertEqual(api.get(ROUTE + 'pulls/101')['number'], 101)
            with self.assertRaises(TimeoutError):
                api.get(ROUTE + 'pulls/101')
            with self.assertRaisesRegex(ValueError, 'within its 120-second time budget'):
                api.get(ROUTE + 'pulls/101')
        self.assertEqual((network.timeouts, network.now), ([30, 30, 30, 30, 20], 120))
        # Without a budget, only each request is bounded.
        network = Network(World(), 25)
        with mock.patch.object(proof, 'build_opener', network.opener):
            api = REAL_API('token', clock=network.clock)
            for _ in range(6):
                api.get(ROUTE + 'pulls/101')
        self.assertEqual(network.timeouts, [proof.REQUEST_TIMEOUT] * 6)

    def test_a_proof_finished_within_the_budget_is_used_as_it_is(self):
        for shape in (dict(), dict(aggregate=True, release=True)):
            with self.subTest(**shape):
                code, document, summary, network = self.lookup(0.5, World(**shape))
                self.assertEqual((code, document), (0, dict(reuse=World(**shape).prove())))
                self.assertIn('Verified-tree reuse', summary)
                # Every response went through the real transport, each with its full timeout.
                self.assertGreater(len(network.timeouts), 30)
                self.assertEqual(set(network.timeouts), {proof.REQUEST_TIMEOUT})
                self.assertLess(network.now, proof.BUDGET.total_seconds())

    def test_a_lookup_past_its_budget_runs_every_gate_and_ends_in_time(self):
        budget = proof.BUDGET.total_seconds()
        # Requests that end exactly on the budget, then one that would cross it.
        for seconds, reason in ((5, f'the proof did not finish within its {budget:g}-second time budget'),
                                (7, 'timed out')):
            with self.subTest(seconds=seconds):
                code, document, summary, network = self.lookup(seconds)
                self.assertEqual((code, document['reuse']), (0, None))
                self.assertIn(reason, document['reason'])
                self.assertIn('No verified-tree reuse; every gate runs: ' + reason, summary)
                self.assertEqual(network.now, budget)

    def test_the_required_gate_proves_again_within_its_own_budget(self):
        spec = importlib.util.spec_from_file_location('ci_policy', ROOT / 'scripts/ci-policy.py')
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
        plan = policy.make_plan('push', World().push(), [], reuse=World().prove())
        def reprove(seconds):
            network = Network(World(), seconds)
            with tempfile.TemporaryDirectory() as directory:
                event = Path(directory) / 'event.json'
                event.write_text(json.dumps(World().push()))
                env = {**World.env, 'GITHUB_EVENT_NAME': 'push', 'GITHUB_EVENT_PATH': str(event), 'GH_TOKEN': 'token'}
                with mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(policy, 'verified_tree', return_value=proof), \
                        mock.patch.object(proof, 'API', network.api), \
                        mock.patch.object(proof, 'build_opener', network.opener):
                    policy.verify_reuse(plan)
            return network
        # A speed at which the lookup still finished also lets the repeat finish.
        self.assertEqual(self.lookup(1.5)[1], dict(reuse=plan['reuse']))
        self.assertLess(reprove(1.5).now, proof.REPROOF_BUDGET.total_seconds())
        # Past its own budget the repeat proves nothing, so CI Required fails.
        budget = proof.REPROOF_BUDGET.total_seconds()
        with self.assertRaisesRegex(ValueError, f'no longer holds: .*within its {budget:g}-second time budget'):
            reprove(6)


class Arriving:
    """A response that arrives in short pieces (one per `pace` seconds), or not
    at all (`pace` None), until the test releases it.

    Each piece comes long before any socket timeout, so no single wait for the
    network fails. After SAFETY seconds the read fails, so that a regression
    fails a test instead of hanging it.
    """

    SAFETY = 20

    def __init__(self, pace):
        self.pace, self.timeouts = pace, []
        self.started, self.finished, self.release = threading.Event(), threading.Event(), threading.Event()

    def opener(self, *handlers):
        assert handlers == (proof.NoRedirect,), handlers
        return self

    def open(self, request, timeout):
        assert request.get_method() == 'GET' and request.data is None
        self.timeouts.append(timeout)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self, size):
        self.started.set()
        try:
            received, deadline = b'', time.monotonic() + self.SAFETY
            while not self.release.wait(self.pace or 0.05):
                if time.monotonic() > deadline:
                    raise TimeoutError('test safety limit')
                if self.pace:
                    received += b' '  # Another piece, well within any timeout.
            return received + b'{}'
        finally:
            self.finished.set()


class HardBound(unittest.TestCase):
    """A response that keeps arriving in short pieces, or a wait that no socket
    timeout covers (a stalled name lookup), cannot hold CI Plan or CI Required
    past their budgets: each step stops waiting for the whole proof."""

    BUDGET = timedelta(seconds=0.3)
    REASON = 'the proof did not finish within its 0.3-second time budget'
    # Well below the response's own end (Arriving.SAFETY).
    PROMPT = 5

    def arriving(self, pace):
        response = Arriving(pace)
        self.addCleanup(response.release.set)
        return response

    def env(self, root):
        (root / 'event.json').write_text(json.dumps(World().push()))
        return {**World.env, 'GITHUB_EVENT_NAME': 'push', 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                'GITHUB_STEP_SUMMARY': str(root / 'summary.md'), 'GH_TOKEN': 'token'}

    def test_the_lookup_stops_waiting_at_its_budget_and_every_gate_runs(self):
        for pace in (0.01, None):
            with self.subTest(pace=pace), tempfile.TemporaryDirectory() as directory:
                root, response = Path(directory), self.arriving(pace)
                started = time.monotonic()
                with mock.patch.dict(os.environ, self.env(root), clear=True), \
                        mock.patch.object(proof, 'BUDGET', self.BUDGET), \
                        mock.patch.object(proof, 'build_opener', response.opener), \
                        mock.patch('sys.argv', ['find', 'find', '--output', str(root / 'reuse.json')]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    code = proof.main()
                elapsed = time.monotonic() - started
                self.assertEqual((code, json.loads((root / 'reuse.json').read_text())),
                                 (0, dict(reuse=None, reason=self.REASON)))
                self.assertEqual((root / 'summary.md').read_text(),
                                 f'No verified-tree reuse; every gate runs: {self.REASON}\n')
                # The response was still arriving when the lookup stopped waiting.
                self.assertTrue(response.started.is_set())
                self.assertFalse(response.finished.is_set())
                self.assertLess(elapsed, self.PROMPT)
                # Its one wait for the network was already limited to the budget.
                self.assertEqual(len(response.timeouts), 1)
                self.assertLessEqual(response.timeouts[0], self.BUDGET.total_seconds())

    def test_the_required_gate_fails_closed_at_its_budget(self):
        spec = importlib.util.spec_from_file_location('ci_policy', ROOT / 'scripts/ci-policy.py')
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
        plan = policy.make_plan('push', World().push(), [], reuse=World().prove())
        for pace in (0.01, None):
            with self.subTest(pace=pace), tempfile.TemporaryDirectory() as directory:
                root, response = Path(directory), self.arriving(pace)
                started = time.monotonic()
                with mock.patch.dict(os.environ, self.env(root), clear=True), \
                        mock.patch.object(policy, 'verified_tree', return_value=proof), \
                        mock.patch.object(proof, 'REPROOF_BUDGET', self.BUDGET), \
                        mock.patch.object(proof, 'build_opener', response.opener), \
                        self.assertRaises(ValueError) as raised:
                    policy.verify_reuse(plan)
                elapsed = time.monotonic() - started
                self.assertEqual(str(raised.exception), 'verified-tree evidence no longer holds: ' + self.REASON)
                self.assertTrue(response.started.is_set())
                self.assertFalse(response.finished.is_set())
                self.assertLess(elapsed, self.PROMPT)

    def test_the_step_ends_while_the_response_is_still_arriving(self):
        # The abandoned proof waits in a daemon thread, which cannot keep the
        # step's process alive: the step ends at the budget, not with the response.
        script = textwrap.dedent('''
            import importlib.util, sys, threading
            from datetime import timedelta
            spec = importlib.util.spec_from_file_location('ci_verified_tree', sys.argv[1])
            proof = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(proof)

            class Never:
                def open(self, request, timeout):
                    return self
                def __enter__(self):
                    return self
                def __exit__(self, *exc_info):
                    return False
                def read(self, size):
                    threading.Event().wait(600)  # Nothing ever arrives.
                    return b'{}'

            proof.BUDGET = timedelta(seconds=0.3)
            proof.build_opener = lambda *handlers: Never()
            sys.argv = ['find', 'find', '--output', sys.argv[2]]
            sys.exit(proof.main())
        ''')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            started = time.monotonic()
            result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT / 'scripts/ci_verified_tree.py'),
                                     str(root / 'reuse.json')], env=self.env(root), capture_output=True, text=True,
                                    timeout=60)
            elapsed = time.monotonic() - started
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((root / 'reuse.json').read_text()), dict(reuse=None, reason=self.REASON))
            self.assertEqual(result.stdout, f'No verified-tree reuse; every gate runs: {self.REASON}\n')
        self.assertLess(elapsed, 30)


if __name__ == '__main__':
    unittest.main()
