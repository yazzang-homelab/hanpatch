"""The static-analysis CLI must not enter translation or release gates."""
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import cli, ghidra


class GhidraDispatchTests(unittest.TestCase):
    def test_dispatch_preserves_arguments_and_exit_code(self):
        arguments = ['verify', '--out', '한글 경로']
        with patch('hanpatch.ghidra.main', return_value=7) as run:
            with patch('hanpatch.cli.config.set_root') as project:
                self.assertEqual(cli.main(['ghidra'] + arguments), 7)
        run.assert_called_once_with(arguments)
        project.assert_not_called()

    def test_real_launcher_timeout_stops_descendant(self):
        # A real process-tree test, not a Ghidra engine simulation. Official
        # analyzeHeadless -> launch.sh -> JVM uses nested children, not exec.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            launcher = root / 'support' / 'analyzeHeadless'
            launcher.parent.mkdir()
            pidfile = root / 'child.pid'
            child_code = (
                'import os,time; from pathlib import Path; '
                'Path(%r).write_text(str(os.getpid())); time.sleep(60)'
                % str(pidfile))
            launcher.write_text(
                '#!%s\nimport subprocess,sys\n'
                'subprocess.Popen([sys.executable, "-c", %r]).wait()\n'
                % (sys.executable, child_code), encoding='utf-8')
            launcher.chmod(0o700)
            binary = root / 'input.bin'
            binary.write_bytes(b'\x00\x01\x02\x03')
            try:
                with self.assertRaisesRegex(ghidra.EvidenceError, 'timeout'):
                    ghidra.analyze(
                        ghidra_home=root, source_rom=binary, input=binary,
                        member='whole input', processor='ARM:LE:32:v7',
                        compiler='default', loader='BinaryLoader',
                        base_address='0x8000000', out=root / 'output',
                        timeout=2)
                self.assertTrue(pidfile.is_file(), 'descendant must actually start')
                pid = int(pidfile.read_text())
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    status = Path('/proc/%d/stat' % pid)
                    try:
                        state = status.read_text().split(') ')[1][0]
                    except FileNotFoundError:
                        break
                    if state == 'Z':
                        break
                    time.sleep(0.02)
                else:
                    self.fail('timed-out launcher left its descendant running')
                self.assertFalse((root / 'output').exists())
            finally:
                # Only this fixture's child; never broad process-name cleanup.
                if pidfile.exists():
                    try:
                        os.kill(int(pidfile.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass


if __name__ == '__main__':
    unittest.main()
