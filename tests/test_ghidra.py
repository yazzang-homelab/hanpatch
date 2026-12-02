"""Exercise the external execution boundary without requiring Ghidra or a ROM."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import ghidra  # noqa: E402


def address(offset, space='ram'):
    return {'space': space, 'offset': hex(offset)}


class GhidraEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / 'Ghidra install'
        launcher = self.home / 'support' / 'analyzeHeadless'
        launcher.parent.mkdir(parents=True)
        launcher.write_text('#!/bin/sh\nexit 99\n', encoding='utf-8')
        launcher.chmod(0o700)
        self.source = self.root / 'source.rom'
        self.source.write_bytes(b'source-container')
        self.input = self.root / 'member ; $(not-a-command).bin'
        self.input.write_bytes(b'\x00\x01\x02\x03')
        self.out = self.root / 'evidence output'
        self.options = dict(ghidra_home=self.home, source_rom=self.source,
                            input=self.input, member='exefs/code.bin',
                            processor='ARM:LE:32:v7', compiler='default',
                            loader='BinaryLoader', base_address='0x8000000',
                            out=self.out, timeout=32, analysis_timeout=17,
                            max_functions=2, max_references=3)
        self.document = {
            'schema_version': 1, 'kind': 'static_analysis',
            'ghidra_version': '11.3', 'language_id': 'ARM:LE:32:v7',
            'compiler_id': 'default', 'executable_format': 'Raw Binary',
            'executable_sha256': hashlib.sha256(self.input.read_bytes()).hexdigest(),
            # BinaryLoader can leave image base zero while loading elsewhere.
            'image_base': address(0), 'analysis_timed_out': False,
            'memory_blocks': [{'name': 'ROM', 'start': address(0x8000000),
                               'end': address(0x8000003), 'size': 4,
                               'read': True, 'write': False, 'execute': True,
                               'initialized': True}],
            'functions': [{'name': 'entry', 'entry': address(0x8000000),
                           'body_address_count': 4}],
            'references': [{'from': address(0x8000000), 'to': address(0x8000002),
                            'type': 'UNCONDITIONAL_CALL', 'operand_index': -1}],
            'functions_truncated': False, 'references_truncated': False,
            'max_functions': 2, 'max_references': 3,
        }

    def execute(self, argv, **kwargs):
        output = Path(argv[argv.index('-postScript') + 2])
        output.write_text(json.dumps(self.document), encoding='utf-8')
        kwargs['stdout'].write(b'headless diagnostic\n')
        return subprocess.CompletedProcess(argv, 0)

    def analyze(self, execute=None, **overrides):
        options = dict(self.options, **overrides)
        process = Mock(pid=12345)
        def launch(argv, **kwargs):
            def wait(timeout=None):
                if timeout is None:
                    return 0
                return (execute or self.execute)(argv, **kwargs).returncode
            process.wait.side_effect = wait
            return process
        with patch.object(ghidra.subprocess, 'Popen', side_effect=launch) as run, \
                patch.object(ghidra.os, 'killpg') as killpg:
            try:
                result = ghidra.analyze(**options)
            finally:
                if run.called:
                    killpg.assert_called_once_with(process.pid, ghidra.signal.SIGKILL)
                    self.assertEqual(process.wait.call_args_list,
                                     [call(timeout=options['timeout']), call()])
        return result, run

    def verify(self):
        return ghidra.verify(out=self.out, source_rom=self.source, input=self.input)

    def test_success_argv_staging_timeout_binding_and_static_only(self):
        result, run = self.analyze()
        argv = run.call_args.args[0]
        kwargs = run.call_args.kwargs
        self.assertEqual(argv[0], str(self.home / 'support' / 'analyzeHeadless'))
        self.assertEqual(argv[argv.index('-processor') + 1], 'ARM:LE:32:v7')
        self.assertEqual(argv[argv.index('-cspec') + 1], 'default')
        self.assertEqual(argv[argv.index('-loader') + 1], 'BinaryLoader')
        self.assertEqual(argv[argv.index('-loader-baseAddr') + 1], '0x8000000')
        self.assertEqual(argv[argv.index('-analysisTimeoutPerFile') + 1], '17')
        self.assertEqual(argv[argv.index('-postScript') + 1], 'ExportStaticEvidence.java')
        self.assertEqual(argv[argv.index('-postScript') + 3:argv.index('-postScript') + 5],
                         ['2', '3'])
        self.assertFalse(kwargs['shell'])
        self.assertTrue(kwargs['start_new_session'])
        self.assertNotIn('timeout', kwargs)
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertIs(kwargs['stdout'], kwargs['stderr'])
        self.assertNotIn('-overwrite', argv)
        self.assertNotIn('-recursive', argv)
        self.assertNotEqual(argv[argv.index('-import') + 1], str(self.input))
        self.assertFalse(Path(argv[1]).exists(), 'temporary project must be cleaned')
        self.assertEqual(self.verify(), result)
        self.assertEqual(result['schema_version'], 2)
        self.assertIsNone(result['guidance'])
        evidence = self.out / 'evidence.json'
        self.assertEqual(result['result']['sha256'], hashlib.sha256(evidence.read_bytes()).hexdigest())
        self.assertEqual(result['source']['sha256'], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(result['script']['sha256'], hashlib.sha256(ghidra.SCRIPT.read_bytes()).hexdigest())
        self.assertEqual(json.loads(evidence.read_text())['kind'], 'static_analysis')
        self.assertNotIn('PASS', evidence.read_text())
        self.assertEqual((self.out / 'headless.log').read_bytes(), b'headless diagnostic\n')

    def test_nonzero_rejected_even_with_valid_output(self):
        def fail(argv, **kwargs):
            self.execute(argv, **kwargs)
            return subprocess.CompletedProcess(argv, 1)
        with self.assertRaisesRegex(ghidra.EvidenceError, 'exit 1'):
            self.analyze(fail)
        self.assertFalse(self.out.exists())

    def test_process_timeout_rejected(self):
        def timeout(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, self.options['timeout'])
        with self.assertRaisesRegex(ghidra.EvidenceError, 'process timeout'):
            self.analyze(timeout)
        self.assertFalse(self.out.exists())

    def test_missing_output_rejected(self):
        with self.assertRaisesRegex(ghidra.EvidenceError, 'did not produce'):
            self.analyze(lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0))

    def test_interrupts_and_unexpected_wait_errors_cleanup(self):
        for exception in (KeyboardInterrupt(), RuntimeError('wait failure')):
            with self.subTest(exception=type(exception).__name__):
                def interrupt(argv, **kwargs):
                    raise exception
                with self.assertRaises(type(exception)):
                    self.analyze(interrupt)
                self.assertFalse(self.out.exists())

    def test_gone_group_still_reaps_child(self):
        process = Mock(pid=12345)
        process.wait.side_effect = [subprocess.TimeoutExpired('launcher', 32), 0]
        with patch.object(ghidra.subprocess, 'Popen', return_value=process), \
                patch.object(ghidra.os, 'killpg', side_effect=ProcessLookupError) as killpg:
            with self.assertRaisesRegex(ghidra.EvidenceError, 'process timeout'):
                ghidra.analyze(**self.options)
        killpg.assert_called_once_with(process.pid, ghidra.signal.SIGKILL)
        self.assertEqual(process.wait.call_args_list, [call(timeout=32), call()])

    def test_repeated_interrupt_does_not_skip_kill_or_reap(self):
        process = Mock(pid=12345)
        process.wait.side_effect = [KeyboardInterrupt(), KeyboardInterrupt(), 0]
        with patch.object(ghidra.subprocess, 'Popen', return_value=process), \
                patch.object(ghidra.os, 'killpg', side_effect=[KeyboardInterrupt(), None]) as killpg:
            with self.assertRaises(KeyboardInterrupt):
                ghidra.analyze(**self.options)
        self.assertEqual(killpg.call_args_list,
                         [call(process.pid, ghidra.signal.SIGKILL)] * 2)
        self.assertEqual(process.wait.call_args_list, [call(timeout=32), call(), call()])
        self.assertFalse(self.out.exists())

    def test_launch_failure_does_not_signal_an_unowned_group(self):
        with patch.object(ghidra.subprocess, 'Popen', side_effect=OSError('launch failed')), \
                patch.object(ghidra.os, 'killpg') as killpg:
            with self.assertRaisesRegex(OSError, 'launch failed'):
                ghidra.analyze(**self.options)
        killpg.assert_not_called()

    def test_malformed_json_rejected(self):
        for raw in ('{', '[]', '{"a":1,"a":2}', '{"x":NaN}', '{"x":Infinity}',
                    '{"x":1.5}', '{"x":"\\ud800"}', '{"x":' + '[' * 20 +
                    '0' + ']' * 20 + '}'):
            with self.subTest(raw=raw):
                def malformed(argv, **kwargs):
                    Path(argv[argv.index('-postScript') + 2]).write_text(raw, encoding='utf-8')
                    return subprocess.CompletedProcess(argv, 0)
                with self.assertRaises(ghidra.EvidenceError):
                    self.analyze(malformed)
                self.assertFalse(self.out.exists())

    def test_bad_export_rejected(self):
        original = copy.deepcopy(self.document)
        cases = [dict(analysis_timed_out=True), dict(schema_version=True),
                 dict(ghidra_version=''), dict(language_id='x86:LE:32:default'),
                 dict(compiler_id='gcc'), dict(executable_sha256='0' * 64),
                 dict(kind='runtime_evidence'), dict(result='PASS'),
                 dict(memory_blocks=[]), dict(max_functions=True),
                 dict(functions_truncated=True), dict(image_base={'offset': '0x0'}),
                 dict(references=[{'from': 42}])]
        for update in cases:
            with self.subTest(update=update):
                self.document = dict(original, **update)
                with self.assertRaises(ghidra.EvidenceError):
                    self.analyze()
                self.assertFalse(self.out.exists())

    def test_raw_base_and_clipped_input_rejected(self):
        for field, value in (('start', address(0x9000000)), ('size', 3)):
            with self.subTest(field=field):
                original = copy.deepcopy(self.document)
                self.document['memory_blocks'][0][field] = value
                with self.assertRaises(ghidra.EvidenceError):
                    self.analyze()
                self.document = original

    def test_explicit_raw_address_and_valid_limits_required_before_launch(self):
        for overrides in ({'base_address': None}, {'base_address': '08000000'},
                          {'loader': 'ElfLoader'}, {'processor': '-postScript'},
                          {'compiler': ''}, {'timeout': 0}, {'analysis_timeout': True},
                          {'max_functions': 10001}, {'max_references': 0}, {'member': ''}):
            with self.subTest(overrides=overrides), patch.object(ghidra.subprocess, 'Popen') as run:
                with self.assertRaises(ghidra.EvidenceError):
                    ghidra.analyze(**dict(self.options, **overrides))
                run.assert_not_called()

    def test_nonraw_loader_uses_reported_image_base_without_override(self):
        self.document['executable_format'] = 'Executable and Linking Format (ELF)'
        self.document['image_base'] = address(0x400000)
        result, run = self.analyze(loader='ElfLoader', base_address=None)
        self.assertNotIn('-loader-baseAddr', run.call_args.args[0])
        self.assertIsNone(result['request']['base_address'])
        self.verify()

    def test_input_and_source_mutation_during_execution_rejected(self):
        for target in (self.input, self.source):
            with self.subTest(target=target):
                before = target.read_bytes()
                def mutate(argv, **kwargs):
                    result = self.execute(argv, **kwargs)
                    target.write_bytes(b'changed')
                    return result
                with self.assertRaisesRegex(ghidra.EvidenceError, 'changed during'):
                    self.analyze(mutate)
                target.write_bytes(before)
                self.assertFalse(self.out.exists())

    def test_staged_input_mutation_rejected(self):
        def mutate(argv, **kwargs):
            result = self.execute(argv, **kwargs)
            Path(argv[argv.index('-import') + 1]).write_bytes(b'changed')
            return result
        with self.assertRaisesRegex(ghidra.EvidenceError, 'changed during'):
            self.analyze(mutate)

    def test_staged_script_mutation_rejected(self):
        def mutate(argv, **kwargs):
            result = self.execute(argv, **kwargs)
            scripts = Path(argv[argv.index('-scriptPath') + 1])
            (scripts / ghidra.SCRIPT.name).write_text('// changed\n')
            return result
        with self.assertRaisesRegex(ghidra.EvidenceError, 'changed during'):
            self.analyze(mutate)

    def test_existing_output_never_overwritten(self):
        self.analyze()
        original = (self.out / 'sidecar.json').read_bytes()
        with patch.object(ghidra.subprocess, 'Popen') as run:
            with self.assertRaisesRegex(ghidra.EvidenceError, 'already exists'):
                ghidra.analyze(**self.options)
            run.assert_not_called()
        self.assertEqual((self.out / 'sidecar.json').read_bytes(), original)

    def test_verify_rejects_changed_inputs_and_script(self):
        self.analyze()
        for path in (self.source, self.input):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(b'new bytes')
                with self.assertRaisesRegex(ghidra.EvidenceError, 'hash/size mismatch'):
                    self.verify()
                path.write_bytes(original)
        other_script = self.root / 'different.java'
        other_script.write_text('// different')
        with patch.object(ghidra, 'SCRIPT', other_script):
            with self.assertRaisesRegex(ghidra.EvidenceError, 'script hash/size mismatch'):
                self.verify()

    def test_verify_rejects_result_tamper_even_whitespace(self):
        self.analyze()
        path = self.out / 'evidence.json'
        with path.open('ab') as stream:
            stream.write(b' ')
        with self.assertRaisesRegex(ghidra.EvidenceError, 'result digest mismatch'):
            self.verify()

    def test_verify_rejects_sidecar_tamper(self):
        self.analyze()
        path = self.out / 'sidecar.json'
        sidecar = json.loads(path.read_text())
        sidecar['request']['member'] = 'different/member'
        path.write_text(json.dumps(sidecar))
        with self.assertRaisesRegex(ghidra.EvidenceError, 'binding digest mismatch'):
            self.verify()

    def test_verify_rejects_missing_sidecar(self):
        self.out.mkdir()
        (self.out / 'evidence.json').write_text(json.dumps(self.document))
        with self.assertRaises(FileNotFoundError):
            self.verify()

    def test_generic_rejects_locations_and_legacy_binding(self):
        self.analyze()
        with self.assertRaisesRegex(ghidra.EvidenceError, '--locations'):
            ghidra.verify(out=self.out, source_rom=self.source, input=self.input,
                          locations=self.source)
        path = self.out / 'sidecar.json'
        sidecar = json.loads(path.read_text())
        sidecar['schema_version'] = 1
        path.write_text(json.dumps(sidecar))
        with self.assertRaisesRegex(ghidra.EvidenceError, 'unsupported binding'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
