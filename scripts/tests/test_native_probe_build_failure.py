"""A failed native probe build must say why it failed.

`NativeSceneSmoke/script/run_simulator.sh` sends xcodebuild's output to
`build.log`. These tests run the real script against stub `xcrun` and
`xcodebuild` commands, so they need neither Xcode nor a simulator.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'NativeSceneSmoke' / 'script' / 'run_simulator.sh'
DEVICE = '6E643C63-0000-4000-8000-000000000001'

# Answers the two simctl calls the script makes before its build. Any later
# call, such as `simctl install`, ends the run with exit code 97.
XCRUN = '''#!/bin/sh
if [ "$1 $2 $3 $4" = "simctl list devices --json" ]; then
  printf '%s\\n' '{"devices":{"com.apple.CoreSimulator.SimRuntime.xrOS-26-2":[{"udid":"DEVICE","state":"Booted","isAvailable":true,"dataPath":"/nonexistent"}]}}'
  exit 0
fi
if [ "$1 $2" = "simctl spawn" ]; then exit 0; fi
echo "stub xcrun reached: $*" >&2
exit 97
'''.replace('DEVICE', DEVICE)

DEVICE_NOT_FOUND = '''#!/bin/sh
echo "Resolved source packages:"
echo "xcodebuild: error: Unable to find a device matching the provided destination specifier:"
echo "		{ id:DEVICE }"
exit 70
'''.replace('DEVICE', DEVICE)

COMPILE_ERROR = '''#!/bin/sh
echo "/tmp/ProbeApp.swift:12:5: error: cannot find 'missing' in scope"
i=0
while [ "$i" -lt 120 ]; do echo "note line $i"; i=$((i + 1)); done
echo "** BUILD FAILED **"
exit 65
'''

BUILD_SUCCEEDED = '''#!/bin/sh
echo "** BUILD SUCCEEDED **"
exit 0
'''


class NativeProbeBuildFailureTests(unittest.TestCase):
    def run_probe(self, xcodebuild):
        """Runs a copy of the script; returns the process and its build.log text."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'NativeSceneSmoke' / 'script' / 'run_simulator.sh'
            script.parent.mkdir(parents=True)
            script.write_bytes(SCRIPT.read_bytes())
            stubs = root / 'stubs'
            stubs.mkdir()
            for name, body in (('xcrun', XCRUN), ('xcodebuild', xcodebuild)):
                (stubs / name).write_text(body)
                (stubs / name).chmod(0o755)
            environment = dict(os.environ, PATH=str(stubs) + os.pathsep + os.environ['PATH'])
            result = subprocess.run(
                ['bash', str(script), 'vision', DEVICE],
                capture_output=True, text=True, env=environment, timeout=60,
            )
            logs = list((root / 'NativeSceneSmoke' / '.build').glob('native-vision.*/build.log'))
            self.assertEqual(len(logs), 1, result.stderr)
            self.assertIn('Native evidence: ' + str(logs[0].parent), result.stdout)
            return result, logs[0].read_text()

    def test_missing_device_is_reported_with_the_build_exit_code(self):
        result, log = self.run_probe(DEVICE_NOT_FOUND)
        self.assertEqual(result.returncode, 70)
        self.assertIn('Native visionOS probe build failed with exit code 70', result.stderr)
        self.assertIn('xcodebuild: error: Unable to find a device matching', result.stderr)
        self.assertIn('{ id:' + DEVICE + ' }', result.stderr)
        self.assertNotIn('stub xcrun reached', result.stderr)
        self.assertIn('Unable to find a device matching', log)

    def test_compile_error_above_the_tail_is_reported(self):
        result, log = self.run_probe(COMPILE_ERROR)
        self.assertEqual(result.returncode, 65)
        self.assertIn("error: cannot find 'missing' in scope", result.stderr)
        self.assertIn('** BUILD FAILED **', result.stderr)
        self.assertIn('note line 119\n', result.stderr)
        # The log keeps everything; the console shows errors and the tail only.
        self.assertIn('note line 0\n', log)
        self.assertNotIn('note line 0\n', result.stderr)

    def test_successful_build_prints_no_diagnostics_and_goes_on_to_install(self):
        result, log = self.run_probe(BUILD_SUCCEEDED)
        self.assertEqual(result.returncode, 97)
        self.assertIn('stub xcrun reached: simctl install ' + DEVICE, result.stderr)
        self.assertNotIn('probe build failed', result.stderr)
        self.assertNotIn('build.log', result.stderr)
        self.assertIn('** BUILD SUCCEEDED **', log)


if __name__ == '__main__':
    unittest.main()
