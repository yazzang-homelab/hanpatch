"""Guidance execution boundary: no Ghidra, ROM fixture or runtime claims."""
import copy
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import ghidra  # noqa: E402

spec = importlib.util.spec_from_file_location('ghidra_test_support',
                                            Path(__file__).with_name('test_ghidra.py'))
generic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generic)


class GuidanceTests(unittest.TestCase):
    analyze = generic.GhidraEvidenceTests.analyze

    def setUp(self):
        generic.GhidraEvidenceTests.setUp(self)
        self.source.write_bytes(self.input.read_bytes())
        self.locations = self.root / 'external-locations.json'
        self.locations.write_text(json.dumps({'marker': 'declared'}))
        self.plan = {
            'schema_version': 1, 'kind': 'code_location_plan', 'adapter': 'test-platform',
            'adapter_version': 1, 'source_sha256': ghidra._file(self.source)['sha256'],
            'provenance': 'declared', 'mappings': [],
            'locations': [{'id': 'entry', 'space': 'ram', 'offset': '0x8000000',
                           'file_offset': 0, 'bytes': '0001'}],
        }
        def prepare(rom, document):
            plan = copy.deepcopy(self.plan)
            plan['provenance'] = document['marker']
            return plan
        self.adapter_source = self.root / 'adapter.py'
        self.adapter_source.write_text('# test adapter source\n')
        self.adapter = SimpleNamespace(__file__=str(self.adapter_source),
                                       ADAPTER_VERSION=1, PROCESSOR='ARM:LE:32:v7',
                                       COMPILER='default', LOADER='BinaryLoader', prepare=prepare)
        self.lookup = patch.object(ghidra, 'get_adapter', return_value=self.adapter).start()
        self.addCleanup(patch.stopall)
        self.options.update(adapter='test-platform', locations=self.locations,
                            processor=None, compiler=None, loader=None)

    def execute(self, argv, **kwargs):
        generic.GhidraEvidenceTests.execute(self, argv, **kwargs)
        index = argv.index('-preScript')
        self.assertEqual(argv[index + 1], 'ImportCodeLocations.java')
        plan_path, input_path, receipt_path = map(Path, argv[index + 2:index + 5])
        self.assertEqual(str(input_path), argv[argv.index('-import') + 1])
        self.assertEqual(json.loads(plan_path.read_text()), self.plan)
        receipt = {'schema_version': 1, 'kind': 'code_locations_import',
                   'source_sha256': self.plan['source_sha256'],
                   'plan_sha256': hashlib.sha256(plan_path.read_bytes()).hexdigest(),
                   'locations': [{key: row[key] for key in ('id', 'space', 'offset', 'bytes')}
                                 | {'mnemonic': 'nop'} for row in self.plan['locations']]}
        receipt_path.write_text(json.dumps(receipt))
        return subprocess.CompletedProcess(argv, 0)

    def verify(self, **overrides):
        options = dict(out=self.out, source_rom=self.source, input=self.input,
                       locations=self.locations)
        return ghidra.verify(**dict(options, **overrides))

    def rewrite_binding(self, receipt_key, filename, mutate):
        path = self.out / filename
        document = json.loads(path.read_text())
        mutate(document)
        path.write_bytes(ghidra._encode(document))
        binding_path = self.out / 'sidecar.json'
        binding = json.loads(binding_path.read_text())
        binding['guidance'][receipt_key] = ghidra._file(path)
        binding.pop('binding_sha256')
        binding['binding_sha256'] = ghidra._digest(ghidra._encode(binding))
        binding_path.write_bytes(ghidra._encode(binding))

    def test_success_preserves_inputs_and_orders_scripts(self):
        result, run = self.analyze()
        argv = run.call_args.args[0]
        self.assertLess(argv.index('-preScript'), argv.index('-postScript'))
        self.assertEqual(self.verify(), result)
        self.assertEqual((self.out / 'locations.json').read_bytes(), self.locations.read_bytes())
        self.assertEqual(json.loads((self.out / 'plan.json').read_text()), self.plan)
        self.assertEqual(result['guidance']['adapter'], 'test-platform')
        self.assertNotIn('PASS', (self.out / 'sidecar.json').read_text())

    def test_same_explicit_configuration_allowed(self):
        self.analyze(processor=self.adapter.PROCESSOR, compiler=self.adapter.COMPILER,
                     loader=self.adapter.LOADER)
        self.verify()

    def test_conflicts_pairing_and_source_mismatch_fail_before_launch(self):
        for overrides in ({'processor': 'other'}, {'compiler': 'other'}, {'loader': 'other'},
                          {'adapter': None}, {'locations': None}):
            with self.subTest(overrides=overrides), patch.object(ghidra.subprocess, 'Popen') as run:
                with self.assertRaises(ghidra.EvidenceError):
                    ghidra.analyze(**dict(self.options, **overrides))
                run.assert_not_called()
        self.source.write_bytes(b'different container')
        with self.assertRaisesRegex(ghidra.EvidenceError, 'full source'):
            self.analyze()

    def test_unsupported_adapter(self):
        self.lookup.side_effect = ghidra.EvidenceError('unsupported adapter')
        with self.assertRaisesRegex(ghidra.EvidenceError, 'unsupported adapter'):
            self.analyze()

    def test_cli_pairing_and_optional_fixed_configuration(self):
        args = ['analyze', '--ghidra-home', str(self.home), '--source-rom', str(self.source),
                '--input', str(self.input), '--member', 'whole-rom', '--out', str(self.out)]
        for extras in (['--adapter', 'test-platform'], ['--locations', str(self.locations)], []):
            with self.subTest(extras=extras), contextlib.redirect_stderr(io.StringIO()), \
                    patch.object(ghidra.subprocess, 'Popen') as run:
                self.assertEqual(ghidra.main(args + extras), 1)
                run.assert_not_called()
        with patch.object(ghidra, 'analyze', return_value={'binding_sha256': 'digest'}) as analyze, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ghidra.main(args + ['--adapter', 'test-platform',
                                               '--locations', str(self.locations)]), 0)
        self.assertIsNone(analyze.call_args.kwargs['processor'])
        self.assertEqual(analyze.call_args.kwargs['adapter'], 'test-platform')

    def test_missing_import_receipt_exit_zero_is_failure_with_log(self):
        with self.assertRaisesRegex(ghidra.EvidenceError, 'headless diagnostic'):
            self.analyze(lambda argv, **kwargs: generic.GhidraEvidenceTests.execute(self, argv, **kwargs))
        self.assertFalse(self.out.exists())

    def test_invalid_import_receipt_rows(self):
        changes = [lambda d: d.update(locations=[]),
                   lambda d: d['locations'].append(copy.deepcopy(d['locations'][0])),
                   lambda d: d['locations'][0].update(bytes='ff'),
                   lambda d: d['locations'][0].update(id='unknown'),
                   lambda d: d['locations'][0].update(offset='0x99'),
                   lambda d: d['locations'][0].update(mnemonic=''),
                   lambda d: d.update(plan_sha256='0' * 64),
                   lambda d: d.update(schema_version=True)]
        for change in changes:
            with self.subTest(change=change):
                def corrupt(argv, **kwargs):
                    result = self.execute(argv, **kwargs)
                    path = Path(argv[argv.index('-preScript') + 4])
                    receipt = json.loads(path.read_text())
                    change(receipt)
                    path.write_text(json.dumps(receipt))
                    return result
                with self.assertRaises(ghidra.EvidenceError):
                    self.analyze(corrupt)
                self.assertFalse(self.out.exists())

    def test_locations_and_importer_mutation_during_execution(self):
        original = self.locations.read_bytes()
        for target in ('locations', 'staged-plan', 'staged-importer'):
            with self.subTest(target=target):
                def mutate(argv, **kwargs):
                    result = self.execute(argv, **kwargs)
                    index = argv.index('-preScript')
                    path = (self.locations if target == 'locations' else
                            Path(argv[index + 2]) if target == 'staged-plan' else
                            Path(argv[argv.index('-scriptPath') + 1]) / ghidra.IMPORTER_SCRIPT.name)
                    path.write_bytes(b'changed')
                    return result
                with self.assertRaisesRegex(ghidra.EvidenceError, 'changed during'):
                    self.analyze(mutate)
                self.locations.write_bytes(original)

    def test_verify_requires_external_and_rejects_changed_inputs(self):
        self.analyze()
        with self.assertRaisesRegex(ghidra.EvidenceError, '--locations'):
            ghidra.verify(out=self.out, source_rom=self.source, input=self.input)
        self.locations.write_text('{"marker":"observed"}')
        with self.assertRaisesRegex(ghidra.EvidenceError, 'locations hash/size mismatch'):
            self.verify()

    def test_verify_current_importer_hash(self):
        self.analyze()
        script = self.root / 'changed.java'
        script.write_text('// changed')
        with patch.object(ghidra, 'IMPORTER_SCRIPT', script):
            with self.assertRaisesRegex(ghidra.EvidenceError, 'importer_script hash/size mismatch'):
                self.verify()

    def test_verify_adapter_source_hash_without_version_change(self):
        self.analyze()
        self.adapter_source.write_text('# changed implementation\n')
        with self.assertRaisesRegex(ghidra.EvidenceError, 'adapter_script hash/size mismatch'):
            self.verify()

    def test_original_importer_and_adapter_mutation_during_execution(self):
        importer = self.root / 'ImportCodeLocations.java'
        importer.write_bytes(ghidra.IMPORTER_SCRIPT.read_bytes())
        for target in (importer, self.adapter_source):
            original = target.read_bytes()
            with self.subTest(target=target), patch.object(ghidra, 'IMPORTER_SCRIPT', importer):
                def mutate(argv, **kwargs):
                    result = self.execute(argv, **kwargs)
                    target.write_bytes(b'changed')
                    return result
                with self.assertRaisesRegex(ghidra.EvidenceError, 'changed during'):
                    self.analyze(mutate)
            target.write_bytes(original)

    def test_verify_rederives_plan_even_when_digest_rebound(self):
        self.analyze()
        self.rewrite_binding('plan', 'plan.json', lambda d: d.update(provenance='observed'))
        with self.assertRaisesRegex(ghidra.EvidenceError, 're-derived plan mismatch'):
            self.verify()

    def test_verify_receipt_semantics_even_when_digest_rebound(self):
        self.analyze()
        self.rewrite_binding('import_result', 'import-result.json',
                             lambda d: d['locations'][0].update(bytes='ff'))
        with self.assertRaisesRegex(ghidra.EvidenceError, 'import receipt location mismatch'):
            self.verify()

    def test_missing_and_tampered_artifacts(self):
        self.analyze()
        for name in ('locations.json', 'plan.json', 'import-result.json'):
            path = self.out / name
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(original + b' ')
                with self.assertRaisesRegex(ghidra.EvidenceError, 'hash/size mismatch'):
                    self.verify()
                path.unlink()
                with self.assertRaises(ghidra.EvidenceError):
                    self.verify()
                path.write_bytes(original)

    def test_verify_adapter_configuration_mismatch(self):
        self.analyze()
        self.adapter.PROCESSOR = 'other'
        with self.assertRaisesRegex(ghidra.EvidenceError, 'conflicts'):
            self.verify()

    def test_gbc_adapter_end_to_end_mocked_headless(self):
        from hanpatch.ghidra_adapters import gbc
        rom = bytearray(32768)
        rom[0x143] = 0x80
        checksum = 0
        for value in rom[0x134:0x14d]:
            checksum = (checksum - value - 1) & 0xff
        rom[0x14d] = checksum
        self.source.write_bytes(rom)
        self.input.write_bytes(rom)
        declaration = {'schema_version': 1, 'kind': 'code_locations', 'platform': 'gbc',
                       'source_sha256': ghidra._file(self.source)['sha256'],
                       'provenance': 'declared',
                       'locations': [{'id': 'entry', 'bank': 0, 'pc': 0x100, 'bytes': '00'}]}
        self.locations.write_text(json.dumps(declaration))
        self.plan = gbc.prepare(bytes(rom), declaration)
        self.lookup.return_value = gbc
        self.options.update(adapter='gbc', base_address=None)
        self.document.update(language_id=gbc.PROCESSOR, compiler_id=gbc.COMPILER,
                             executable_format='Game Boy',
                             executable_sha256=ghidra._file(self.input)['sha256'])
        result, run = self.analyze()
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index('-loader') + 1], gbc.LOADER)
        self.assertNotIn('-loader-baseAddr', argv)
        self.assertEqual(self.verify(), result)


if __name__ == '__main__':
    unittest.main()
