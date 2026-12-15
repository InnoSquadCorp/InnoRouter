#!/usr/bin/env python3
"""Install the exact lint tools CI uses, each verified by SHA-256.

The gate scripts need rg, and the source lint gates run swiftformat and
swiftlint. An unversioned package-manager install takes whatever version the
runner image or Homebrew carries that day, so an upstream release could turn
pull request CI, or a release run, red with no source change. Every workflow
job that runs the gate scripts installs the tools through this script instead,
from the exact upstream release assets pinned below, and puts them first on
the job's PATH.

Bump a tool in its own pull request: change its version, asset URLs and
digests together, compare each digest with the upstream release, and let that
pull request's CI lint the tree with the new version. Dependabot does not
track these pins.
"""
import argparse
import hashlib
import http.client
import io
import os
from pathlib import Path, PurePosixPath
import platform
import re
import stat
import subprocess
import sys
import tarfile
import time
from typing import NamedTuple
import urllib.error
import urllib.request
import zipfile


class Asset(NamedTuple):
    url: str
    sha256: str
    # The executable's path inside the archive.
    member: str


# Each digest is the SHA-256 that GitHub records for the upstream release asset
# (`digest` in the releases API), reviewed with that version; ripgrep's also
# match the .sha256 files it publishes. SwiftFormat and SwiftLint ship one
# universal macOS binary, ripgrep one archive per architecture.
TOOLS = {
    'rg': {
        'version': '16.0.0',
        'assets': {
            'arm64': Asset(
                'https://github.com/BurntSushi/ripgrep/releases/download/16.0.0/ripgrep-16.0.0-aarch64-apple-darwin.tar.gz',
                '5a145656d5067144001bfce6648767fd3254599aa736f1ffdb7fb907760b8ca1',
                'ripgrep-16.0.0-aarch64-apple-darwin/rg'),
            'x86_64': Asset(
                'https://github.com/BurntSushi/ripgrep/releases/download/16.0.0/ripgrep-16.0.0-x86_64-apple-darwin.tar.gz',
                'aa9183b0e0bfac03c5818895ad18b75001c402d230063898abfe5a58cd413caa',
                'ripgrep-16.0.0-x86_64-apple-darwin/rg'),
        },
        # ripgrep may append its git revision to this line.
        'version_command': ('--version',),
        'version_line': 'ripgrep {version}',
        # lint-source-gates.sh searches with `rg -P`. Without PCRE2, rg exits 2
        # inside that `if`, and the check would pass without searching.
        'feature_command': ('--pcre2-version',),
    },
    'swiftformat': {
        'version': '0.64.8',
        'assets': {
            'universal': Asset(
                'https://github.com/nicklockwood/SwiftFormat/releases/download/0.64.8/swiftformat.zip',
                '0e72c4bbd35c795723fcb1d9baf672eecac1a9569fed1bd8afc2f79f0c0ce67b',
                'swiftformat'),
        },
        'version_command': ('--version',),
        'version_line': '{version}',
    },
    'swiftlint': {
        'version': '0.65.1',
        'assets': {
            'universal': Asset(
                'https://github.com/realm/SwiftLint/releases/download/0.65.1/portable_swiftlint.zip',
                'c1e429b0599cf1b516f369a2d9ec04eaf0e436f3c12b637df8851fa52ff694d0',
                'swiftlint'),
        },
        'version_command': ('version',),
        'version_line': '{version}',
    },
}
MACHINES = ('arm64', 'x86_64')
DOWNLOAD_LIMIT = 64 * 1024 * 1024
ATTEMPTS = 3


def check_pins(tools):
    """Refuse a table entry that is not one exact, digest-pinned release asset."""
    for name, tool in tools.items():
        version = tool['version']
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
            raise ValueError(f'{name}: pin an exact release version, not {version!r}')
        assets = tool['assets']
        if set(assets) not in ({'universal'}, set(MACHINES)):
            raise ValueError(f'{name}: pin one universal asset or one asset per macOS architecture')
        release = r'https://github\.com/[\w.-]+/[\w.-]+/releases/download/v?' + re.escape(version)
        for asset in assets.values():
            if not re.fullmatch(release + r'/[\w.-]+\.(zip|tar\.gz)', asset.url):
                raise ValueError(f'{name}: {asset.url} is not a {version} release asset')
            if not re.fullmatch(r'[0-9a-f]{64}', asset.sha256):
                raise ValueError(f'{name}: {asset.url} needs its SHA-256 digest')
            if PurePosixPath(asset.member).name != name:
                raise ValueError(f'{name}: the archive member must be the {name} executable')


def download(url):
    """Read one release asset, retrying only failures that a retry can fix."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                data = response.read(DOWNLOAD_LIMIT + 1)
        except urllib.error.HTTPError as error:
            # A missing or forbidden asset does not appear on a retry.
            if error.code < 500 or attempt == ATTEMPTS:
                raise
        except (OSError, http.client.HTTPException):
            if attempt == ATTEMPTS:
                raise
        else:
            if len(data) > DOWNLOAD_LIMIT:
                raise ValueError(f'{url} exceeds the download limit')
            return data
        time.sleep(5 * attempt)
    raise AssertionError('ATTEMPTS must be at least 1')


def extract_verified(archive, asset, destination):
    """Write the asset's one executable, and only from the reviewed bytes."""
    if hashlib.sha256(archive).hexdigest() != asset.sha256:
        raise ValueError(f'{destination.name} archive checksum mismatch: {asset.url}')
    if asset.url.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(archive)) as package:
            try:
                info = package.getinfo(asset.member)
            except KeyError:
                raise ValueError(f'{asset.url} has no {asset.member}') from None
            if not stat.S_ISREG(info.external_attr >> 16):
                raise ValueError(f'{asset.member} must be a regular file in {asset.url}')
            content = package.read(info)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as package:
            try:
                info = package.getmember(asset.member)
            except KeyError:
                raise ValueError(f'{asset.url} has no {asset.member}') from None
            if not info.isfile():
                raise ValueError(f'{asset.member} must be a regular file in {asset.url}')
            content = package.extractfile(info).read()
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + '.partial')
    partial.write_bytes(content)
    partial.chmod(0o755)
    partial.replace(destination)
    return destination


def run(executable, arguments):
    result = subprocess.run([str(executable), *arguments], capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise ValueError(f'{executable.name} {" ".join(arguments)} exited {result.returncode}: {result.stderr.strip()}')
    return result.stdout


def verify(name, executable):
    """Require the installed executable to report the pinned version."""
    tool = TOOLS[name]
    expected = tool['version_line'].format(version=tool['version'])
    lines = run(executable, tool['version_command']).splitlines()
    reported = lines[0].strip() if lines else ''
    if reported != expected and not reported.startswith(expected + ' '):
        raise ValueError(f'{name} reports {reported!r}, expected {expected!r}')
    if 'feature_command' in tool:
        run(executable, tool['feature_command'])
    return reported


def install(names, destination, machine):
    for name in names:
        tool = TOOLS[name]
        assets = tool['assets']
        asset = assets.get('universal') or assets.get(machine)
        if asset is None:
            raise ValueError(f'{name} {tool["version"]} has no pinned asset for macOS on {machine}')
        executable = extract_verified(download(asset.url), asset, destination / name)
        reported = verify(name, executable)
        print(f'{name} {tool["version"]} ({reported}) from {asset.url}, sha256 {asset.sha256}')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Install the pinned lint tools, each verified by SHA-256.')
    parser.add_argument('--destination', type=Path,
                        help='directory for the executables (default: $RUNNER_TEMP/innorouter-lint-tools)')
    parser.add_argument('tools', nargs='*', metavar='TOOL', help='rg, swiftformat or swiftlint (default: all three)')
    args = parser.parse_args(argv)
    names = list(dict.fromkeys(args.tools)) or list(TOOLS)
    unknown = [name for name in names if name not in TOOLS]
    if unknown:
        parser.error('unknown tool: ' + ', '.join(unknown))
    destination = args.destination
    if destination is None:
        if not os.environ.get('RUNNER_TEMP'):
            parser.error('pass --destination outside GitHub Actions')
        destination = Path(os.environ['RUNNER_TEMP']) / 'innorouter-lint-tools'
    try:
        check_pins(TOOLS)
        if platform.system() != 'Darwin':
            raise ValueError(f'the pinned lint tools are macOS release assets, not for {platform.system()}')
        destination = destination.resolve()
        install(names, destination, platform.machine())
        github_path = os.environ.get('GITHUB_PATH')
        if github_path:
            # The job's later steps find these copies before any the runner image carries.
            with open(github_path, 'a', encoding='utf-8') as handle:
                handle.write(f'{destination}\n')
    except (ValueError, OSError, http.client.HTTPException, subprocess.SubprocessError,
            tarfile.TarError, zipfile.BadZipFile) as error:
        print(f'install-lint-tools: {error}', file=sys.stderr)
        return 1
    print(f'Installed {", ".join(names)} in {destination}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
