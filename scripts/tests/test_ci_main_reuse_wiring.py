"""Workflow wiring that verified-tree reuse on main depends on.

Main runs its gates through CI alone, so a gate can be left out; pull requests
keep their original workflows. The proof's assumptions about those workflows
are pinned here, so that a later edit cannot quietly invalidate it.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / '.github/workflows'


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


proof = load('ci_verified_tree', 'ci_verified_tree.py')
policy = load('ci_policy', 'ci-policy.py')
adapter = proof.adapter
STANDALONE = sorted(adapter.LEGACY)


def definitions(names):
    paths = [str(WORKFLOWS / name) for name in names]
    loaded = json.loads(subprocess.check_output(
        ['ruby', '-ryaml', '-rjson', '-e', 'puts ARGV.map { |path| YAML.safe_load(File.read(path)) }.to_json', *paths],
        text=True))
    # Ruby's YAML 1.1 loader reads a workflow's `on` key as true.
    return {name: {**definition, 'on': definition['true'] if 'true' in definition else definition['on']}
            for name, definition in zip(names, loaded)}


class MainReuseWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflows = definitions(['ci.yml', *STANDALONE])
        cls.ci = cls.workflows['ci.yml']
        cls.source = (WORKFLOWS / 'ci.yml').read_text()

    def steps(self, job):
        return self.ci['jobs'][job]['steps']

    def step(self, job, name):
        matches = [step for step in self.steps(job) if step.get('name') == name]
        self.assertEqual(len(matches), 1, name)
        return matches[0]

    def test_original_workflows_no_longer_start_on_a_push(self):
        for name in STANDALONE:
            with self.subTest(workflow=name):
                triggers = self.workflows[name]['on']
                self.assertEqual(set(triggers), {'workflow_call', 'pull_request'})
                # Unfiltered: every pull request still gets all 24 original checks.
                self.assertIsNone(triggers['pull_request'])
        self.assertEqual(self.ci['on']['push'], {'branches': ['main', 'develop']})

    def test_main_runs_its_gates_through_ci_in_both_rollout_states(self):
        script = self.step('ci-plan', 'Select rollout mode')['run']
        def active(event, aggregate):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'output'
                subprocess.run(['bash', '-euo', 'pipefail', '-c', script], check=True,
                               env={'PATH': os.environ['PATH'], 'AGGREGATE_ACTIVE': aggregate,
                                    'EVENT_NAME': event, 'GITHUB_OUTPUT': str(output)})
                return output.read_text()
        for aggregate in ('', 'false', 'true'):
            for event in ('push', 'workflow_dispatch', 'merge_group'):
                with self.subTest(event=event, aggregate=aggregate):
                    self.assertEqual(active(event, aggregate), 'active=true\n')
            # Pull requests alone keep waiting for the original workflows.
            self.assertEqual(active('pull_request', aggregate), f"active={str(aggregate == 'true').lower()}\n")
        for job, filename in {**proof.GATES, 'coverage': 'coverage.yml'}.items():
            caller = self.ci['jobs'][job]
            self.assertEqual(caller['uses'], './.github/workflows/' + filename)
            self.assertEqual(caller['if'], "needs.ci-plan.outputs.active == 'true' && "
                                           f'fromJSON(needs.ci-plan.outputs.plan).jobs.{job}')
        for job in ('documentation', 'remote-consumer'):
            self.assertEqual(self.ci['jobs'][job]['if'], f'fromJSON(needs.ci-plan.outputs.plan).jobs.{job}')
        self.assertNotIn('if', self.ci['jobs']['policy'])

    def test_lookup_always_runs_before_the_plan_and_feeds_it(self):
        names = [step.get('name') for step in self.steps('ci-plan')]
        find = 'Find pull request validation of this exact tree'
        self.assertLess(names.index('Verify actual bot merge before recovery'), names.index(find))
        self.assertLess(names.index(find), names.index('Plan exact changed paths'))
        step = self.step('ci-plan', find)
        # Never skipped and never failing: the coordinator accepts a pull
        # request's CI Plan only if every step succeeded or is a known skip.
        self.assertNotIn('if', step)
        self.assertEqual(step['env'], {'GH_TOKEN': '${{ github.token }}'})
        self.assertEqual(step['run'], 'python3 -B scripts/ci_verified_tree.py find --output .build/ci-reuse.json')
        self.assertIn('ci-policy.py plan --event "$GITHUB_EVENT_PATH" --reuse-evidence .build/ci-reuse.json ',
                      self.step('ci-plan', 'Plan exact changed paths')['run'])
        self.assertFalse(adapter.skip_step('CI Plan', find, False))
        self.assertFalse(adapter.skip_step('CI Plan', find, True))

    def test_both_proofs_end_inside_the_jobs_that_run_them(self):
        # A job past its limit is cancelled: CI Plan then records no plan at
        # all, and CI Required no verdict. Each step waits at most its budget
        # for the whole proof (`within`, tested in test_ci_verified_tree), so
        # no request timeout is added on top. Checkout, planning and the
        # artifact upload take seconds; a minute is left for them.
        others = 60
        plan = self.ci['jobs']['ci-plan']['timeout-minutes'] * 60
        self.assertLessEqual(proof.BUDGET.total_seconds() + others, plan)
        # CI Required's limit on main, where CI runs the gates (active mode).
        required = re.fullmatch(r".*\(needs\.ci-plan\.outputs\.active == 'false' && 360 \|\| (\d+)\) \}\}",
                                self.ci['jobs']['ci-required']['timeout-minutes'])
        self.assertLessEqual(proof.REPROOF_BUDGET.total_seconds() + others, int(required[1]) * 60)
        # Whatever the lookup finished in time, the repeat can finish too.
        self.assertLess(proof.BUDGET, proof.REPROOF_BUDGET)

    def test_lookup_and_reproof_have_read_only_tokens(self):
        read = {'contents': 'read', 'actions': 'read', 'checks': 'read', 'pull-requests': 'read'}
        self.assertEqual(self.ci['jobs']['ci-plan']['permissions'], read)
        self.assertEqual(self.ci['jobs']['ci-required']['permissions'], read)
        self.assertEqual(self.ci['permissions'], {'contents': 'read'})
        writes = re.findall(r'^\s+[\w-]+: write$', self.source, re.M)
        self.assertEqual([line.strip() for line in writes], ['id-token: write'])
        self.assertEqual(self.ci['jobs']['coverage']['permissions'], {'contents': 'read', 'id-token': 'write'})
        required = self.step('ci-required', proof.REQUIRE_STEP)
        self.assertEqual(required['env']['GH_TOKEN'], '${{ github.token }}')
        self.assertIn('python3 scripts/ci-policy.py evaluate', required['run'])
        self.assertIn('python3 scripts/evaluate-transition.py', required['run'])

    def test_proof_reads_the_names_ci_actually_uses(self):
        names = [step.get('name') for step in self.steps('ci-required')]
        for name in (proof.VERIFY_STEP, proof.REQUIRE_STEP, proof.BRIDGE_STEP):
            self.assertEqual(names.count(name), 1, name)
        self.assertEqual(self.ci['jobs']['documentation']['name'], proof.DOCUMENTATION)
        self.assertEqual(self.ci['jobs']['remote-consumer']['name'], proof.CONSUMER)
        self.assertEqual(self.ci['jobs']['ci-required']['name'], proof.REQUIRED)
        for job, filename in proof.GATES.items():
            self.assertEqual(self.ci['jobs'][job]['name'], adapter.LEGACY[filename][0])
        self.assertEqual(self.ci['jobs']['coverage']['name'], adapter.LEGACY['coverage.yml'][0])
        # A validation run references exactly these workflows at its test merge.
        self.assertEqual({job['uses'].removeprefix('./.github/workflows/')
                          for job in self.ci['jobs'].values() if 'uses' in job}, set(adapter.LEGACY))
        self.assertEqual(policy.REUSABLE, proof.REUSABLE)
        self.assertEqual(list(policy.STANDALONE), STANDALONE)
        self.assertEqual(self.workflows['ci.yml']['name'], 'CI')

    def test_run_titles_are_the_ones_the_proof_parses(self):
        title = self.ci['run-name']
        values = ['101', 'a' * 40, 'b' * 40, 'c' * 40, 'true', 'false', 'false']
        fill = lambda text, items: re.sub(r'\{(\d)\}', lambda match: items[int(match[1])], text)
        validation = re.search(r"format\('(CI validation v2 [^']*)'", title)[1]
        metadata = re.search(r"format\('(CI metadata-only v1 [^']*)'", title)[1]
        self.assertEqual(proof.VALIDATION.fullmatch(fill(validation, values)).groups(), tuple(values))
        self.assertEqual(proof.METADATA.fullmatch(fill(metadata, values[:3] + ['labeled', 'c' * 40])).groups(),
                         (*values[:3], 'labeled', 'c' * 40))
        # The identities come from the event, and the release flag from the
        # event's own labels: the input that also keeps product-scoped builds full.
        self.assertIn(f"format('{validation}', github.event.pull_request.number, "
                      'github.event.pull_request.head.sha, github.event.pull_request.base.sha, github.sha, '
                      "contains(github.event.pull_request.labels.*.name, 'release-validation'), false, false)", title)
        # The same formats the metadata gate and the coordinator already bind.
        self.assertEqual(proof.VALIDATION.pattern, load('gate', 'verify-ci-metadata.py').FORMAT)
        self.assertEqual(proof.METADATA.pattern, load('metadata', 'ci-metadata-policy.py').TITLE.pattern)
        # A recovery or a plain dispatch can never be mistaken for either.
        for other in ('CI / Dependabot merge #101', 'CI validation / push / refs/heads/main',
                      'CI validation / workflow_dispatch / refs/heads/main'):
            self.assertIsNone(proof.VALIDATION.fullmatch(other) or proof.METADATA.fullmatch(other))
        self.assertEqual(load('rollout', 'rollout-ci-aggregate.py').PLAIN_DISPATCH,
                         'CI validation / workflow_dispatch / refs/heads/main')
        self.assertIn("format('CI validation / {0} / {1}', github.event_name, github.ref)", title)

    def test_every_event_that_starts_an_original_workflow_also_starts_ci(self):
        # Standalone runs name no merge commit. They are bound through the CI
        # run their event also created, which is why CI may never be filtered
        # more narrowly than they are.
        pull_request = self.ci['on']['pull_request']
        self.assertEqual(set(pull_request), {'types'})
        self.assertLessEqual({'opened', 'synchronize', 'reopened'}, set(pull_request['types']))
        self.assertNotIn('workflow_call', self.ci['on'])

    def test_standalone_jobs_run_only_while_product_scope_cannot_narrow_them(self):
        # Product-scoped builds require the aggregate variable; a standalone
        # job that ran proves the variable was off, so its builds were full.
        for name in STANDALONE:
            workflow = self.workflows[name]
            off = f"github.workflow != '{workflow['name']}' || vars.INNOROUTER_CI_AGGREGATE != 'true'"
            for job, definition in workflow['jobs'].items():
                with self.subTest(workflow=name, job=job):
                    self.assertIn(off, definition['if'])
        scoped = [(name, line.strip()) for name in ['ci.yml', *STANDALONE]
                  for line in (WORKFLOWS / name).read_text().splitlines() if 'PRODUCT_SCOPE_ENABLED' in line]
        self.assertTrue(scoped)
        for name, line in scoped:
            self.assertEqual(name, 'platforms.yml')
            self.assertEqual(line, "PRODUCT_SCOPE_ENABLED: ${{ vars.INNOROUTER_CI_AGGREGATE == 'true' && "
                                   "vars.INNOROUTER_PRODUCT_CI == 'true' && 'true' || 'false' }}")
        execution = (ROOT / 'scripts/ci_product_execution.py').read_text()
        self.assertIn("author == 'dependabot[bot]' or any(x['name'].lower() == 'release-validation' for x in labels)",
                      execution)
        self.assertIn("env.get('GITHUB_EVENT_NAME') != 'pull_request'", execution)

    def test_main_coverage_upload_survives_the_move_into_ci(self):
        codecov = self.workflows['coverage.yml']['jobs']['codecov']
        self.assertEqual(codecov['needs'], 'coverage')
        self.assertIn("github.ref == 'refs/heads/main' && (github.event_name == 'push' || ", codecov['if'])
        self.assertIn("(github.workflow != 'coverage' || vars.INNOROUTER_CI_AGGREGATE != 'true')", codecov['if'])
        self.assertNotIn('coverage', proof.REUSABLE)


if __name__ == '__main__':
    unittest.main()
