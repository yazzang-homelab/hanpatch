"""Synthetic GBC ROMs exercise physical-bank mapping without an emulator."""
import copy
import hashlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch.ghidra_adapters import get_adapter, gbc  # noqa: E402
from hanpatch.runtime_evidence import EvidenceError  # noqa: E402


def checksum(rom):
    rom[0x14d] = (-sum(rom[0x134:0x14d]) - 25) & 0xff
    return bytes(rom)


def make_rom(size_code=1, cartridge=0x19, flag=0x80):
    rom = bytearray(32768 << size_code)
    for bank in range(len(rom) // 16384):
        rom[bank * 16384:(bank + 1) * 16384] = bytes([bank & 0xff]) * 16384
    rom[0x143], rom[0x147], rom[0x148] = flag, cartridge, size_code
    return checksum(rom)


def document(rom, *positions, provenance='declared'):
    rows = []
    for index, (bank, pc, size) in enumerate(positions):
        offset = bank * 16384 + pc % 16384
        rows.append({'id': 'site_%d' % index, 'bank': bank, 'pc': pc,
                     'bytes': rom[offset:offset + size].hex()})
    return {'schema_version': 1, 'kind': 'code_locations', 'platform': 'gbc',
            'source_sha256': hashlib.sha256(rom).hexdigest(),
            'provenance': provenance, 'locations': rows}


class GbcAdapterTests(unittest.TestCase):
    def setUp(self):
        self.rom = make_rom()
        self.doc = document(self.rom, (1, 0x4010, 3))

    def reject(self, doc=None, rom=None):
        with self.assertRaises(EvidenceError):
            gbc.prepare(self.rom if rom is None else rom,
                        self.doc if doc is None else doc)

    def test_registry_and_tool_contract(self):
        self.assertIs(get_adapter('gbc'), gbc)
        self.assertEqual((gbc.ADAPTER_VERSION, gbc.PROCESSOR, gbc.COMPILER, gbc.LOADER),
                         (1, 'SM83:LE:16:default', 'default', 'GameBoyLoader'))
        for name in ('GBc', 'gba', '', None, []):
            with self.subTest(name=name), self.assertRaises(EvidenceError):
                get_adapter(name)

    def test_same_pc_separate_banks_exact_schema_hashes_and_no_mutation(self):
        doc = document(self.rom, (2, 0x4010, 3), (1, 0x4010, 2),
                       (2, 0x4020, 1), (0, 0x100, 1), provenance='observed')
        before = copy.deepcopy(doc)
        plan = gbc.prepare(self.rom, doc)
        self.assertEqual(doc, before)
        self.assertEqual(set(plan), {'schema_version', 'kind', 'adapter',
                         'adapter_version', 'source_sha256', 'provenance',
                         'mappings', 'locations'})
        self.assertEqual(plan['kind'], 'code_location_plan')
        self.assertEqual(plan['provenance'], 'observed')
        self.assertEqual([m['space'] for m in plan['mappings']], ['ram', 'rom1', 'rom2'])
        self.assertEqual([r['space'] for r in plan['locations']],
                         ['rom2', 'rom1', 'rom2', 'ram'])
        self.assertEqual([r['file_offset'] for r in plan['locations']],
                         [32784, 16400, 32800, 256])
        for mapping in plan['mappings']:
            self.assertEqual(set(mapping), {'space', 'start', 'file_offset', 'size',
                                           'sha256', 'create'})
            offset = mapping['file_offset']
            self.assertEqual(mapping['size'], 16384)
            self.assertFalse(mapping['create'])
            self.assertEqual(mapping['sha256'],
                             hashlib.sha256(self.rom[offset:offset + 16384]).hexdigest())
        for row, original in zip(plan['locations'], doc['locations']):
            self.assertEqual(set(row), {'id', 'space', 'offset', 'file_offset', 'bytes'})
            self.assertEqual(row['bytes'], original['bytes'])
            self.assertEqual(row['offset'], hex(original['pc']))

    def test_mbc5_bank_zero_high_and_ninth_bit(self):
        rom = make_rom(8)
        plan = gbc.prepare(rom, document(rom, (0, 0x4100, 1), (256, 0x4100, 2)))
        self.assertEqual(plan['locations'][0]['space'], 'rom0_hi')
        self.assertEqual(plan['locations'][0]['file_offset'], 0x100)
        self.assertEqual(plan['locations'][1]['space'], 'rom256')
        self.assertEqual(plan['locations'][1]['file_offset'], 256 * 16384 + 0x100)
        self.assertTrue(plan['mappings'][0]['create'])
        self.assertEqual(plan['mappings'][0]['start'], '0x4000')

    def test_mbc1_lower_bank32_mirror(self):
        rom = make_rom(5, 0x01)
        plan = gbc.prepare(rom, document(rom, (32, 0x200, 3)))
        self.assertEqual(plan['locations'][0], {
            'id': 'site_0', 'space': 'rom32_lo', 'offset': '0x200',
            'file_offset': 32 * 16384 + 0x200, 'bytes': '202020'})
        self.assertEqual(plan['mappings'][0]['start'], '0x0')
        self.assertTrue(plan['mappings'][0]['create'])
        for bank, pc in ((32, 0x4000), (1, 0), (0, 0x4000)):
            self.reject(document(rom, (bank, pc, 1)), rom)

    def test_supported_cartridges_and_fixed_windows(self):
        for cartridge in gbc.CARTRIDGE_TYPES:
            with self.subTest(cartridge=cartridge):
                rom = make_rom(0, cartridge, 0xc0)
                plan = gbc.prepare(rom, document(rom, (0, 0x100, 1), (1, 0x4000, 1)))
                self.assertEqual([r['space'] for r in plan['locations']], ['ram', 'ram'])
                self.assertEqual([r['offset'] for r in plan['locations']], ['0x100', '0x4000'])
                self.assertEqual([r['file_offset'] for r in plan['locations']], [256, 16384])
                self.assertEqual(plan['mappings'], [{
                    'space': 'ram', 'start': '0x0', 'file_offset': 0,
                    'size': 32768, 'sha256': hashlib.sha256(rom).hexdigest(),
                    'create': False}])
                self.reject(document(rom, (0, 0x3fff, 2)), rom)
                self.reject(document(rom, (1, 0x100, 1)), rom)
                if gbc.CARTRIDGE_TYPES[cartridge] != 'MBC5':
                    self.reject(document(rom, (0, 0x4000, 1)), rom)

    def test_invalid_fields_and_types(self):
        for key, bad in (
                ('schema_version', True), ('schema_version', 2), ('kind', 'trace'),
                ('platform', 'gba'), ('source_sha256', '0' * 64),
                ('source_sha256', 'g' * 64), ('source_sha256', None),
                ('provenance', 'PASS'), ('provenance', []), ('locations', []),
                ('locations', {}), ('locations', [None])):
            with self.subTest(key=key, bad=bad):
                doc = copy.deepcopy(self.doc)
                doc[key] = bad
                self.reject(doc)
        for key, bad in (
                ('bank', True), ('bank', -1), ('bank', 4), ('bank', '1'),
                ('bank', 1.0), ('pc', True), ('pc', -1), ('pc', 0x8000),
                ('pc', 0xa000), ('pc', '0x4000'), ('pc', 1.0),
                ('id', ''), ('id', '  '), ('id', 1), ('id', '\ud800'),
                ('bytes', ''), ('bytes', '0'), ('bytes', '00000000'),
                ('bytes', 'AA'), ('bytes', '01 01'), ('bytes', 'gg'),
                ('bytes', 'ff'), ('bytes', None)):
            with self.subTest(key=key, bad=bad):
                doc = copy.deepcopy(self.doc)
                doc['locations'][0][key] = bad
                self.reject(doc)
        self.reject(None, b'')
        for bad in ({}, [], None):
            with self.assertRaises(EvidenceError):
                gbc.prepare(self.rom, bad)

    def test_unknown_and_missing_keys_at_each_level(self):
        for row_level in (False, True):
            doc = copy.deepcopy(self.doc)
            target = doc['locations'][0] if row_level else doc
            for key in list(target):
                removed = target.pop(key)
                self.reject(doc)
                target[key] = removed
            target['unexpected'] = 'value'
            self.reject(doc)

    def test_duplicate_ids_and_maximum_volume(self):
        doc = copy.deepcopy(self.doc)
        doc['locations'] *= 2
        self.reject(doc)
        doc['locations'] = [dict(self.doc['locations'][0], id='site_%d' % i)
                            for i in range(10000)]
        self.assertEqual(len(gbc.prepare(self.rom, doc)['locations']), 10000)
        doc['locations'].append(dict(doc['locations'][0], id='overflow'))
        self.reject(doc)

    def test_boundary_bytes_do_not_wrap_or_continue_to_next_bank(self):
        for bank, pc, size in ((0, 0x3fff, 2), (1, 0x7fff, 2),
                               (2, 0x7ffe, 3), (0, 0x7fff, 2)):
            with self.subTest(bank=bank, pc=pc):
                self.reject(document(self.rom, (bank, pc, size)))
        for bank, pc in ((0, 0x3fff), (1, 0x7fff)):
            self.assertEqual(len(gbc.prepare(self.rom,
                             document(self.rom, (bank, pc, 1)))['locations']), 1)

    def test_header_checksum_flag_size_cartridge_and_mapper_capacity(self):
        for offset, value in ((0x143, 0), (0x148, 9), (0x148, 0), (0x147, 0xff)):
            rom = bytearray(self.rom)
            rom[offset] = value
            rom = checksum(rom)
            self.reject(document(rom, (1, 0x4000, 1)), rom)
        rom = bytearray(self.rom)
        rom[0x134] ^= 1
        self.reject(document(rom, (1, 0x4000, 1)), bytes(rom))
        for rom in (b'', self.rom[:16384], self.rom[:-1], self.rom + bytes(16384)):
            self.reject(rom=rom)
        self.reject(rom=bytearray(self.rom))
        for code, cartridge in ((1, 0), (4, 5), (7, 1), (7, 0x11)):
            rom = make_rom(code, cartridge)
            self.reject(document(rom, (1, 0x4000, 1)), rom)

    def test_uppercase_digest_is_rejected(self):
        self.doc['source_sha256'] = self.doc['source_sha256'].upper()
        self.reject()

    def test_label_safe_id_boundaries(self):
        for identifier in ('_', 'A', 'a0_Z', 'a' * 64):
            self.doc['locations'][0]['id'] = identifier
            self.assertEqual(gbc.prepare(self.rom, self.doc)['locations'][0]['id'],
                             identifier)
        for identifier in ('0a', 'site-0', '한글', 'a b', 'a\n', 'a' * 65):
            with self.subTest(identifier=identifier):
                self.doc['locations'][0]['id'] = identifier
                self.reject()

    def test_32k_mbc5_mirror_stays_independent_of_flat_loader_block(self):
        rom = make_rom(0)
        plan = gbc.prepare(rom, document(rom, (0, 0x100, 1), (1, 0x4100, 1),
                                        (0, 0x4100, 1)))
        self.assertEqual([m['space'] for m in plan['mappings']], ['ram', 'rom0_hi'])
        self.assertEqual([m['size'] for m in plan['mappings']], [32768, 16384])
        self.assertEqual([m['create'] for m in plan['mappings']], [False, True])
        self.assertEqual([r['file_offset'] for r in plan['locations']],
                         [0x100, 0x4100, 0x100])


if __name__ == '__main__':
    unittest.main()
