"""CI installs its lint tools in one place, from exact and verified upstream releases."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock
import urllib.error
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('install_lint_tools', ROOT / 'scripts/install-lint-tools.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

INSTALL = 'python3 -B scripts/install-lint-tools.py'
# A release run builds the release commit, and 7.1.0 and older commits have no
# installer. The build job runs the one from the workflow's own revision instead.
RELEASE_CONTROL = '.build/release-control'
RELEASE_INSTALL = 'python3 -B ' + RELEASE_CONTROL + '/scripts/install-lint-tools.py'
RELEASE_CONTROL_CHECKOUT = {
    'ref': '${{ github.workflow_sha }}', 'path': RELEASE_CONTROL, 'persist-credentials': False,
    'sparse-checkout-cone-mode': False, 'sparse-checkout': '/scripts/install-lint-tools.py',
}
# Every job that runs a gate script, and the one install command it runs first.
EXPECTED_INSTALLS = {
    ('ci.yml', 'documentation'): INSTALL + ' rg',
    ('principle-gates.yml', 'gates'): INSTALL,
    ('principle-gates.yml', 'lint'): INSTALL,
    ('release.yml', 'build'): RELEASE_INSTALL,
}
# The tools each gate script finds on PATH. The runner images carry their own
# swiftformat, so a job that skipped the installer would lint with whatever
# version the image had that week instead of failing.
REQUIRED_TOOLS = {
    'scripts/check-docs-code-blocks.sh': {'rg'},
    'scripts/check-docs-consistency.sh': {'rg'},
    'scripts/lint-source-gates.sh': {'rg', 'swiftformat', 'swiftlint'},
    'scripts/principle-gates.sh': {'rg', 'swiftformat', 'swiftlint'},
}


def workflow_definitions(directory):
    paths = sorted(Path(directory).glob('*.y*ml'))
    definitions = json.loads(subprocess.check_output(['ruby', '-ryaml', '-rjson', '-e',
        'puts ARGV.map { |path| YAML.safe_load(File.read(path)) }.to_json', *map(str, paths)], text=True))
    return dict(zip((path.name for path in paths), definitions))


def workflow_jobs(directory):
    for name, definition in workflow_definitions(directory).items():
        for job, body in (definition.get('jobs') or {}).items():
            steps = []
            for step in body.get('steps') or []:
                # ci.yml groups some steps under native `parallel:`.
                steps.extend(step['parallel'] if 'parallel' in step else [step])
            yield name, job, steps


def install_contract(directory):
    """Each job's install command; fails on an unpinned, partial or late install."""
    for path in sorted(Path(directory).glob('*.y*ml')):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if re.search(r'\bbrew\s+(install|reinstall|upgrade)\b', line):
                raise AssertionError(f'{path.name}:{number}: install tools with scripts/install-lint-tools.py')
    installs = {}
    for workflow, job, steps in workflow_jobs(directory):
        installed = None
        for step in steps:
            command = step.get('run', '').strip()
            if 'install-lint-tools.py' in command:
                if (workflow, job) in installs:
                    raise AssertionError(f'{workflow} {job}: install the tools once')
                installs[(workflow, job)] = command
                installed = set(command.split()[3:]) or set(installer.TOOLS)
            for script, needed in REQUIRED_TOOLS.items():
                if script in command and not needed <= (installed or set()):
                    raise AssertionError(f'{workflow} {job}: {script} runs before the pinned '
                                         f'{", ".join(sorted(needed - (installed or set())))} is installed')
    return installs


def release_install_contract(directory):
    """Count release installs; fails on one that runs from the release checkout."""
    definitions = workflow_definitions(directory)
    # Every workflow release.yml calls checks out the release commit too.
    release = {'release.yml'} | {Path(job['uses']).name for job in definitions['release.yml']['jobs'].values()
                                 if str(job.get('uses', '')).startswith('./.github/workflows/')}
    if len(release) == 1:
        raise AssertionError('release.yml calls no reusable workflow; review this contract')
    installs = 0
    for workflow, job, steps in workflow_jobs(directory):
        if workflow not in release:
            continue
        control = False
        for step in steps:
            options = step.get('with') or {}
            if options.get('path') == RELEASE_CONTROL:
                if not str(step.get('uses', '')).startswith('actions/checkout@') or options != RELEASE_CONTROL_CHECKOUT:
                    raise AssertionError(f'{workflow} {job}: {RELEASE_CONTROL} must be a credential-free '
                                         'checkout of github.workflow_sha limited to the installer')
                control = True
            command = step.get('run', '').strip()
            if 'install-lint-tools.py' in command:
                if not control or command.split()[:3] != RELEASE_INSTALL.split():
                    raise AssertionError(f'{workflow} {job}: run the installer from {RELEASE_CONTROL}, '
                                         'checked out at github.workflow_sha, not from the release checkout')
                installs += 1
    return installs


def mutate_workflows(test, directory, name, replacements):
    """Copy every workflow into directory, then make each unique replacement in one."""
    for source in (ROOT / '.github/workflows').glob('*.y*ml'):
        shutil.copyfile(source, Path(directory) / source.name)
    target = Path(directory) / name
    source = target.read_text()
    for old, new in replacements:
        test.assertEqual(source.count(old), 1, old)
        source = source.replace(old, new)
    target.write_text(source)


def archive(url, member, content, symlink=False):
    buffer = io.BytesIO()
    if url.endswith('.zip'):
        with zipfile.ZipFile(buffer, 'w') as package:
            info = zipfile.ZipInfo(member)
            info.create_system = 3
            info.external_attr = ((stat.S_IFLNK | 0o777) if symlink else (stat.S_IFREG | 0o755)) << 16
            package.writestr(info, b'/untrusted/executable' if symlink else content)
            package.writestr('LICENSE', b'license')
    else:
        with tarfile.open(fileobj=buffer, mode='w:gz') as package:
            info = tarfile.TarInfo(member)
            if symlink:
                info.type, info.linkname = tarfile.SYMTYPE, '/untrusted/executable'
                package.addfile(info)
            else:
                info.size, info.mode = len(content), 0o755
                package.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def fake_tool(name, line=None, feature_exit=0):
    """A stand-in executable that reports a version line, the pinned one by default."""
    tool = installer.TOOLS[name]
    line = tool['version_line'].format(version=tool['version']) if line is None else line
    return (f'#!/bin/sh\nif [ "$1" = --pcre2-version ]; then exit {feature_exit}; fi\n'
            f"printf '%s\\n\\nfeatures:+pcre2\\n' '{line}'\n").encode()


def synthetic_release():
    """The pinned table with every asset replaced by a verified stand-in archive."""
    table, payloads = {}, {}
    for name, tool in installer.TOOLS.items():
        assets = {}
        for key, asset in tool['assets'].items():
            data = archive(asset.url, asset.member, fake_tool(name))
            payloads[asset.url] = data
            assets[key] = installer.Asset(asset.url, hashlib.sha256(data).hexdigest(), asset.member)
        table[name] = {**tool, 'assets': assets}
    return table, payloads


class WorkflowInstallContract(unittest.TestCase):
    def test_every_gate_job_installs_the_pinned_tools_first(self):
        self.assertEqual(install_contract(ROOT / '.github/workflows'), EXPECTED_INSTALLS)
        self.assertLessEqual(set().union(*REQUIRED_TOOLS.values()), set(installer.TOOLS))

    def test_unpinned_partial_missing_or_late_installs_are_rejected(self):
        gates = '        run: ./scripts/principle-gates.sh --skip-docc-site --skip-source-lint\n'
        install_gate_tools = '      - name: Install gate tools\n        run: ' + INSTALL + '\n'
        mutations = (
            ('release.yml', [(RELEASE_INSTALL + '\n', 'brew install ripgrep swiftformat swiftlint\n')]),
            ('ci.yml', [(INSTALL + ' rg\n', 'brew install ripgrep\n')]),
            ('release.yml', [(RELEASE_INSTALL + '\n', RELEASE_INSTALL + ' rg\n')]),
            ('principle-gates.yml', [('      - name: Install lint tools\n        run: ' + INSTALL + '\n', '')]),
            ('principle-gates.yml', [(install_gate_tools + '\n', ''), (gates, gates + '\n' + install_gate_tools)]),
        )
        for name, replacements in mutations:
            with self.subTest(name=name, replacements=replacements), tempfile.TemporaryDirectory() as directory:
                mutate_workflows(self, directory, name, replacements)
                with self.assertRaises(AssertionError):
                    install_contract(directory)

    def test_release_runs_take_the_installer_from_the_workflow_revision(self):
        # A release run builds a tag's or candidate's exact commit, and 7.1.0
        # and older commits have no installer. RELEASING.md's recovery path
        # dispatches release.yml from main with such a tag, so the build job
        # installs from a checkout of the workflow's own revision instead.
        workflows = ROOT / '.github/workflows'
        self.assertEqual(release_install_contract(workflows), 1)
        checkout = workflow_definitions(workflows)['release.yml']['jobs']['build']['steps'][0]
        self.assertEqual(checkout['with']['ref'], '${{ needs.preflight.outputs.commit_sha }}')

    def test_release_installs_from_the_release_checkout_are_rejected(self):
        control = '          path: ' + RELEASE_CONTROL + '\n'
        install = '      - name: Install gate tools\n        run: ' + RELEASE_INSTALL + '\n'
        checkout = '      - name: Checkout gate tool installer from the workflow revision\n'
        mutations = (
            ('release.yml', [(RELEASE_INSTALL + '\n', INSTALL + '\n')]),
            ('release.yml', [('          ref: ${{ github.workflow_sha }}\n',
                              '          ref: ${{ needs.preflight.outputs.commit_sha }}\n')]),
            ('release.yml', [(control, '          path: .build/other-checkout\n')]),
            ('release.yml', [(control + '          persist-credentials: false\n',
                              control + '          persist-credentials: true\n')]),
            ('release.yml', [('          sparse-checkout: /scripts/install-lint-tools.py\n', '')]),
            ('release.yml', [(install + '\n', ''), (checkout, install + '\n' + checkout)]),
            ('migration-smoke.yml', [('      - name: Compare 5.2.1 and 6.0 consumers\n',
                                      '      - name: Install gate tools\n        run: ' + INSTALL + '\n\n'
                                      '      - name: Compare 5.2.1 and 6.0 consumers\n')]),
        )
        for name, replacements in mutations:
            with self.subTest(name=name, replacements=replacements), tempfile.TemporaryDirectory() as directory:
                mutate_workflows(self, directory, name, replacements)
                with self.assertRaises(AssertionError):
                    release_install_contract(directory)


class PinnedReleaseAssets(unittest.TestCase):
    def test_every_pin_names_one_exact_digest_pinned_release_asset(self):
        installer.check_pins(installer.TOOLS)
        rg = installer.TOOLS['rg']
        asset = rg['assets']['arm64']
        for name, tool in (
                ('rg', {**rg, 'version': '16'}),
                ('rg', {**rg, 'version': 'latest'}),
                ('rg', {**rg, 'assets': {'arm64': asset}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(
                    url=asset.url.replace('download/16.0.0', 'latest/download'))}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(
                    url=asset.url.replace('download/16.0.0', 'download/15.1.0'))}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(sha256='')}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(sha256=asset.sha256.upper())}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(sha256=asset.sha256[:-1])}}),
                ('rg', {**rg, 'assets': {**rg['assets'], 'arm64': asset._replace(member='ripgrep/rga')}})):
            with self.subTest(tool=tool), self.assertRaises(ValueError):
                installer.check_pins({name: tool})

    def test_only_the_verified_regular_executable_is_written(self):
        content = b'#!/bin/sh\nexit 0\n'
        for url in ('https://github.com/o/r/releases/download/1.0.0/tool.zip',
                    'https://github.com/o/r/releases/download/1.0.0/tool.tar.gz'):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as directory:
                destination = Path(directory) / 'bin' / 'tool'
                data = archive(url, 'dist/tool', content)
                asset = installer.Asset(url, hashlib.sha256(data).hexdigest(), 'dist/tool')
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    installer.extract_verified(data + b'tampered', asset, destination)
                with self.assertRaisesRegex(ValueError, 'has no'):
                    installer.extract_verified(data, asset._replace(member='dist/other'), destination)
                linked = archive(url, 'dist/tool', content, symlink=True)
                with self.assertRaisesRegex(ValueError, 'regular file'):
                    installer.extract_verified(linked, asset._replace(sha256=hashlib.sha256(linked).hexdigest()),
                                               destination)
                self.assertFalse(destination.parent.exists())
                self.assertEqual(installer.extract_verified(data, asset, destination), destination)
                self.assertEqual(destination.read_bytes(), content)
                self.assertEqual(destination.stat().st_mode & 0o777, 0o755)
                self.assertEqual(sorted(p.name for p in destination.parent.iterdir()), ['tool'])

    def test_an_installed_tool_must_report_its_pinned_version(self):
        rg, swiftformat = (installer.TOOLS[name]['version'] for name in ('rg', 'swiftformat'))
        cases = (
            ('rg', None, 0, True),
            ('rg', f'ripgrep {rg} (rev 0123456789)', 0, True),
            ('rg', f'ripgrep {rg}.1', 0, False),
            ('rg', f'ripgrep {rg}', 1, False),
            ('swiftformat', None, 0, True),
            ('swiftformat', swiftformat + '0', 0, False),
            ('swiftformat', '', 0, False),
            ('swiftlint', None, 0, True),
            ('swiftlint', installer.TOOLS['swiftformat']['version'], 0, False),
        )
        for name, line, feature_exit, accepted in cases:
            with self.subTest(name=name, line=line, feature_exit=feature_exit), \
                    tempfile.TemporaryDirectory() as directory:
                executable = Path(directory) / name
                executable.write_bytes(fake_tool(name, line, feature_exit))
                executable.chmod(0o755)
                if accepted:
                    installer.verify(name, executable)
                else:
                    with self.assertRaises(ValueError):
                        installer.verify(name, executable)


class Installation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)
        self.github_path = self.temp / 'github_path'
        self.github_path.write_text('')
        table, self.payloads = synthetic_release()
        self.downloads = []

        def download(url):
            self.downloads.append(url)
            return self.payloads[url]
        for patch in (mock.patch.object(installer, 'TOOLS', table),
                      mock.patch.object(installer, 'download', download),
                      mock.patch.object(installer.platform, 'system', return_value='Darwin'),
                      mock.patch.dict(os.environ, {'RUNNER_TEMP': str(self.temp),
                                                   'GITHUB_PATH': str(self.github_path)})):
            patch.start()
            self.addCleanup(patch.stop)

    def run_main(self, machine, *arguments):
        with mock.patch.object(installer.platform, 'machine', return_value=machine), \
                mock.patch('sys.stdout', io.StringIO()), mock.patch('sys.stderr', io.StringIO()) as errors:
            return installer.main(list(arguments)), errors.getvalue()

    def test_verified_tools_go_first_on_the_job_path(self):
        destination = (self.temp / 'innorouter-lint-tools').resolve()
        for machine in installer.MACHINES:
            self.github_path.write_text('')
            self.downloads.clear()
            self.assertEqual(self.run_main(machine), (0, ''))
            self.assertEqual(self.github_path.read_text(), f'{destination}\n')
            self.assertEqual(sorted(p.name for p in destination.iterdir()), sorted(installer.TOOLS))
            expected = [tool['assets'].get('universal', tool['assets'].get(machine)).url
                        for tool in installer.TOOLS.values()]
            self.assertEqual(self.downloads, expected)
        self.assertEqual(self.run_main('arm64', 'rg', 'rg')[0], 0)
        self.assertEqual(self.downloads[-1], installer.TOOLS['rg']['assets']['arm64'].url)
        self.assertEqual(len(self.downloads), len(installer.TOOLS) + 1)

    def test_any_failure_installs_nothing_on_the_job_path(self):
        url = installer.TOOLS['swiftlint']['assets']['universal'].url
        self.payloads[url] += b'tampered'
        code, errors = self.run_main('arm64')
        self.assertEqual(code, 1)
        self.assertIn('checksum mismatch', errors)
        self.assertEqual(self.github_path.read_text(), '')
        with mock.patch.object(installer.platform, 'system', return_value='Linux'):
            self.assertEqual(self.run_main('x86_64', 'rg')[0], 1)
        self.assertEqual(self.run_main('ppc64', 'rg')[0], 1)
        self.assertEqual(self.github_path.read_text(), '')
        with self.assertRaises(SystemExit):
            self.run_main('arm64', 'swift-format')
        with mock.patch.dict(os.environ, {'RUNNER_TEMP': ''}), self.assertRaises(SystemExit):
            self.run_main('arm64')


class Download(unittest.TestCase):
    def test_only_transient_failures_are_retried(self):
        url = 'https://github.com/o/r/releases/download/1.0.0/tool.zip'
        reset = urllib.error.URLError('connection reset')
        missing = urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
        unavailable = urllib.error.HTTPError(url, 503, 'Service Unavailable', {}, None)
        for outcomes, result, calls in (
                ([reset, io.BytesIO(b'asset')], b'asset', 2),
                ([unavailable, unavailable, io.BytesIO(b'asset')], b'asset', 3),
                ([missing], urllib.error.HTTPError, 1),
                ([reset] * installer.ATTEMPTS, urllib.error.URLError, installer.ATTEMPTS),
                ([io.BytesIO(b'x' * 9)], ValueError, 1)):
            with self.subTest(outcomes=outcomes), \
                    mock.patch.object(installer, 'DOWNLOAD_LIMIT', 8), \
                    mock.patch.object(installer.time, 'sleep') as sleep, \
                    mock.patch.object(installer.urllib.request, 'urlopen', side_effect=outcomes) as urlopen:
                if isinstance(result, bytes):
                    self.assertEqual(installer.download(url), result)
                else:
                    with self.assertRaises(result):
                        installer.download(url)
                self.assertEqual(urlopen.call_count, calls)
                self.assertEqual(sleep.call_count, calls - 1)


if __name__ == '__main__':
    unittest.main()
