"""Corpus-free tests of the GTA Advance width source and measurement artifact.

Synthetic canonical outlined cells and synthetic legacy tables; the only
ROM-bound fact is the pinned source sha256. The optional integration test
reads the private pristine ROM and the current outlined build when they exist.
"""
import base64
import json
import os
from pathlib import Path
import struct
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hanpatch.platforms.gba import gta_metrics as m, gta_runtime as r, gta_font as font, gta_text as text

SMALL_ROWS = [0x7C, 0x44, 0x44, 0x44, 0x7C, 0x00, 0x00, 0x00]      # ink cols 1..5, shadow to 6
LARGE_ROWS = [0x0000, 0x0000, 0x0000,
              0x7FF0, 0x4010, 0x4010, 0x4FD0, 0x4850, 0x4850, 0x4FD0, 0x4010,
              0x4010, 0x7FF0, 0x0100,
              0x0000, 0x0000]                                          # body cols 1..11 -> paint to 13
LARGE_ADVANCE = 14
SOURCE_SHA = text.SOURCE_SHA256
PRIVATE_ROM = Path('/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba')
PRIVATE_PACK = Path('/mnt/ssd256/projects/gta-advance-kr/work/native-outlined-dialogue-v1/font-pack.bin')


def small_cell(rows=SMALL_ROWS):
    ink = {(x, y) for y, row in enumerate(rows) for x in range(8) if row >> (7-x) & 1}
    cell = bytearray(64)
    for x, y in font.shadow_for(ink):
        cell[y*8+x] = font.INDEX_SHADOW
    for x, y in ink:
        cell[y*8+x] = font.INDEX_INK
    return bytes(cell)


def large_cell(rows=LARGE_ROWS):
    body = {(x, y) for y, row in enumerate(rows) for x in range(16) if row >> (15-x) & 1}
    ring = font.ring_for(body)
    shadow = font.shadow_for_outlined(body, ring)
    grid = [[0]*16 for _ in range(16)]
    for pixels, index in ((shadow, font.LARGE_INDEX_SHADOW), (ring, font.LARGE_INDEX_RING),
                          (body, font.LARGE_INDEX_BODY)):
        for x, y in pixels:
            grid[y][x] = index
    return font.pack_large_grid(grid)


def pack(cps=(0xAC00, 0xD7A3), small_adv=8, large_adv=LARGE_ADVANCE):
    small = [NS(codepoint=cp, cell=small_cell(), advance=small_adv) for cp in cps]
    large = [NS(codepoint=cp, cell=large_cell(), advance=large_adv) for cp in cps]
    return r.make_pack(small, large, {'one': ''.join(chr(cp) for cp in cps)})[0]


def facts(small=None, large=None, upper=None, sha=SOURCE_SHA):
    """Synthetic legacy tables: small width 3 (adv 6), large width 9 (adv 12),
    'a'..'z' flagged toupper, 'A' small width 5 / large width 11, 'W' large 15."""
    small = bytearray([3]*95) if small is None else bytearray(small)
    large = bytearray([9]*95) if large is None else bytearray(large)
    if upper is None:
        upper = bytearray(95)
        for ch in range(ord('a'), ord('z')+1):
            upper[ch-32] = m.TOUPPER_MASK
        small[ord('A')-32] = 5
        large[ord('A')-32] = 11
        large[ord('W')-32] = 15
        small[ord('a')-32] = 1      # must never be read: 'a' is remapped to 'A'
        large[ord('a')-32] = 1
    return m.SourceFacts(bytes(small), bytes(large), bytes(upper), sha)


def artifact_doc(data=None):
    return json.loads((data or m.build_artifact(facts(), pack())).decode('utf-8'))


def dump(doc):
    return json.dumps(doc).encode('utf-8')


class LegacyAdvanceTests(unittest.TestCase):
    def test_width_plus_two_round_even(self):
        self.assertEqual([m.legacy_advance(w) for w in (1, 2, 3, 4, 5, 6)], [4, 4, 6, 6, 8, 8])

    def test_toupper_applied_before_width_lookup(self):
        f = facts()
        self.assertEqual(f.remap(ord('a')), ord('A'))
        self.assertEqual(f.remap(ord('A')), ord('A'))
        self.assertEqual(f.remap(ord('!')), ord('!'))
        self.assertEqual(f.ascii_advance(ord('a'), m.CONSUMER_SMALL), m.legacy_advance(5))
        self.assertEqual(f.ascii_advance(ord('a'), m.CONSUMER_LARGE), m.legacy_advance(11))
        self.assertEqual(f.ascii_advance(ord('w'), m.CONSUMER_LARGE), m.legacy_advance(15))
        self.assertEqual(f.ascii_advance(ord('a'), m.CONSUMER_HUD), 8)
        self.assertEqual(f.ascii_advance(ord('!'), m.CONSUMER_SMALL), m.legacy_advance(3))

    def test_refuses_wrong_source_identity(self):
        with self.assertRaises(m.MetricsError):
            facts(sha='0'*64)

    def test_refuses_short_tables_and_out_of_range_remap(self):
        with self.assertRaises(m.MetricsError):
            m.SourceFacts(bytes(94), bytes(95), bytes(95), SOURCE_SHA)
        upper = bytearray(95)
        upper[0] = m.TOUPPER_MASK      # space - 32 leaves the printable range
        with self.assertRaises(m.MetricsError):
            m.SourceFacts(bytes(95), bytes(95), bytes(upper), SOURCE_SHA)

    def test_refuses_non_byte_ascii(self):
        with self.assertRaises(m.MetricsError):
            facts().ascii_advance(0x7F, m.CONSUMER_SMALL)
        with self.assertRaises(m.MetricsError):
            facts().ascii_advance(ord('A'), 'menu')

    def test_from_rom_refuses_wrong_image(self):
        with self.assertRaises(m.MetricsError):
            m.SourceFacts.from_rom(bytes(16))


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.metrics = m.GtaMetrics(facts(), pack())

    def test_dense_indices_ascii_then_pack_order(self):
        self.assertEqual(self.metrics.char_to_index(' '), 0)
        self.assertEqual(self.metrics.char_to_index('~'), 94)
        self.assertEqual(self.metrics.char_to_index('가'), 95)
        self.assertEqual(self.metrics.char_to_index('힣'), 96)
        self.assertEqual(len(self.metrics), 97)

    def test_hangul_conservative_vs_per_consumer(self):
        i = self.metrics.char_to_index('가')
        self.assertEqual(self.metrics.width_of(i), (0, 14, 14))
        self.assertEqual(self.metrics.consumer_advance('가', m.CONSUMER_SMALL), 8)
        self.assertEqual(self.metrics.consumer_advance('가', m.CONSUMER_LARGE), 14)
        self.assertEqual(self.metrics.consumer_advance('가', m.CONSUMER_HUD), 8)

    def test_ascii_conservative_vs_per_consumer(self):
        # '!' small 6, large 12, HUD 8 -> 12; 'a' remapped: small 8, large 14 -> 14
        self.assertEqual(self.metrics.width_of(self.metrics.char_to_index('!'))[2], 12)
        self.assertEqual(self.metrics.consumer_advance('!', m.CONSUMER_SMALL), 6)
        self.assertEqual(self.metrics.consumer_advance('!', m.CONSUMER_HUD), 8)
        self.assertEqual(self.metrics.width_of(self.metrics.char_to_index('a'))[2], 14)
        self.assertEqual(self.metrics.consumer_width('a!', m.CONSUMER_SMALL), 14)
        self.assertEqual(self.metrics.consumer_width('a!', m.CONSUMER_LARGE), 26)

    def test_hud_floor_wins_over_narrow_glyph(self):
        # ink column 1 only: small advance 4 (shadow to column 2), large body at
        # column 1 paints ring/shadow to column 3 -> advance 4
        small = [NS(codepoint=0xAC00, cell=small_cell([0x40]+[0]*7), advance=4)]
        large = [NS(codepoint=0xAC00, cell=large_cell([0]*3+[0x4000]+[0]*12), advance=4)]
        data = r.make_pack(small, large, {'one': '가'})[0]
        metrics = m.GtaMetrics(facts(), data)
        self.assertEqual(metrics.consumer_advance('가', m.CONSUMER_LARGE), 4)
        self.assertEqual(metrics.width_of(metrics.char_to_index('가'))[2], 8)

    def test_def_cw_is_widest_supported_advance(self):
        self.assertEqual(self.metrics.def_cw, m.legacy_advance(15))

    def test_missing_glyph_refused_not_defaulted(self):
        for ch in ('각', 'é', '\n', '\x7f', '한'):
            self.assertIsNone(self.metrics.char_to_index(ch))
        for bad in (97, -1, 'a', None, 1.0):
            with self.assertRaises(m.MetricsError):
                self.metrics.width_of(bad)
        with self.assertRaises(m.MetricsError):
            self.metrics.consumer_advance('각', m.CONSUMER_SMALL)
        with self.assertRaises(m.MetricsError):
            self.metrics.consumer_advance('가', 'menu')

    def test_coverage_is_pack_hangul_plus_ascii_only(self):
        cov = self.metrics.coverage()
        self.assertEqual(len(cov), 97)
        self.assertIn('@', cov)          # literal glyph 0x40, not a control token
        self.assertNotIn('각', cov)
        self.assertNotIn('\x00', cov)
        self.assertTrue({chr(c) for c in range(32, 127)} <= cov)

    def test_corrupt_pack_refused(self):
        data = bytearray(pack())
        view = r.read_pack(bytes(data))
        data[view['small_advance_offset']] = 2      # ink to column 6 exceeds advance
        with self.assertRaises(m.MetricsError):
            m.GtaMetrics(facts(), bytes(data))
        with self.assertRaises(m.MetricsError):
            m.GtaMetrics(facts(), bytes(pack())[:-1])
        data = bytearray(pack())
        struct.pack_into('<I', data, 4, 2)
        with self.assertRaises(m.MetricsError):
            m.GtaMetrics(facts(), bytes(data))
        data = bytearray(pack())
        struct.pack_into('<HH', data, r.HEADER.unpack_from(bytes(data))[6], 5, 5)   # duplicate indices
        with self.assertRaises(m.MetricsError):
            m.GtaMetrics(facts(), bytes(data))

    def test_invalid_cell_refused_by_pack_owner(self):
        data = bytearray(pack())
        off = r.read_pack(bytes(data))['large_offset']
        struct.pack_into('<H', data, off, 0x8000)      # body at column 0: no room for ring
        with self.assertRaises(m.MetricsError):
            m.GtaMetrics(facts(), bytes(data))


class ArtifactTests(unittest.TestCase):
    def test_roundtrip_preserves_hashes_and_metrics(self):
        data = m.build_artifact(facts(), pack())
        loaded = m.load_artifact(data)
        direct = m.GtaMetrics(facts(), pack())
        self.assertEqual(loaded.pack_sha256, m.sha(pack()))
        self.assertEqual(loaded.source_sha256, SOURCE_SHA)
        self.assertEqual(loaded.def_cw, direct.def_cw)
        self.assertEqual(loaded.coverage(), direct.coverage())
        self.assertEqual(loaded.width_of(95), direct.width_of(95))
        doc = artifact_doc(data)
        self.assertEqual(doc['pack_sha256'], loaded.pack_sha256)
        self.assertEqual(doc['source_sha256'], SOURCE_SHA)
        self.assertEqual(doc['hangul'][0], {'codepoint': 0xAC00, 'small': 8, 'large': 14})

    def test_read_artifact_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'metrics.json'
            path.write_bytes(m.build_artifact(facts(), pack()))
            self.assertEqual(m.read_artifact(path).char_to_index('힣'), 96)

    def assertRefused(self, mutate, message=''):
        doc = artifact_doc()
        mutate(doc)
        with self.assertRaises(m.MetricsError, msg=message):
            m.load_artifact(dump(doc))

    def test_refuses_header_faults(self):
        self.assertRefused(lambda d: d.__setitem__('magic', 'x'))
        self.assertRefused(lambda d: d.__setitem__('version', 2))
        self.assertRefused(lambda d: d.__setitem__('pack_version', 2))
        with self.assertRaises(m.MetricsError):
            m.load_artifact(b'not json')
        with self.assertRaises(m.MetricsError):
            m.load_artifact(b'[]')

    def test_refuses_source_hash_faults(self):
        self.assertRefused(lambda d: d.__setitem__('source_sha256', '0'*64))
        self.assertRefused(lambda d: d['legacy'].__setitem__('source_sha256', '0'*64))
        def both(d):
            d['source_sha256'] = d['legacy']['source_sha256'] = '0'*64
        self.assertRefused(both)

    def test_refuses_pack_hash_truncation_and_corruption(self):
        self.assertRefused(lambda d: d.__setitem__('pack_sha256', '0'*64))
        self.assertRefused(lambda d: d.__setitem__('pack_bytes', d['pack_bytes']-1))

        def truncate(d):
            raw = base64.b64decode(d['pack_base64'])[:-4]
            d['pack_base64'] = base64.b64encode(raw).decode()
            d['pack_bytes'] = len(raw)
            d['pack_sha256'] = m.sha(raw)
        self.assertRefused(truncate)

        def duplicate_indices(d):
            raw = bytearray(base64.b64decode(d['pack_base64']))
            ids = r.HEADER.unpack_from(raw)[6]
            struct.pack_into('<HH', raw, ids, 0, 0)
            d['pack_base64'] = base64.b64encode(raw).decode()
            d['pack_sha256'] = m.sha(raw)
        self.assertRefused(duplicate_indices)

        def bad_cell(d):
            raw = bytearray(base64.b64decode(d['pack_base64']))
            struct.pack_into('<H', raw, r.read_pack(bytes(raw))['large_offset'], 0x8000)
            d['pack_base64'] = base64.b64encode(raw).decode()
            d['pack_sha256'] = m.sha(raw)
        self.assertRefused(bad_cell)
        self.assertRefused(lambda d: d.__setitem__('pack_base64', '!!'))

    def test_refuses_metric_drift(self):
        self.assertRefused(lambda d: d['ascii_advances']['small'].__setitem__(0, 99))
        self.assertRefused(lambda d: d['ascii_advances']['large'].__setitem__(0, 99))
        self.assertRefused(lambda d: d['hangul'][0].__setitem__('large', 16))
        self.assertRefused(lambda d: d['hangul'].pop())
        self.assertRefused(lambda d: d.__setitem__('hud_advance', 16))
        # legacy bytes edited without re-deriving the recorded advances
        self.assertRefused(lambda d: d['legacy']['small_widths'].__setitem__(1, 7))
        self.assertRefused(lambda d: d['legacy']['toupper'].__setitem__(ord('!')-32, 0xFF))
        self.assertRefused(lambda d: d['legacy'].__setitem__('toupper', [0]*94))
        self.assertRefused(lambda d: d['legacy'].__setitem__('toupper', [256]*95))
        self.assertRefused(lambda d: d.__delitem__('legacy'))


@unittest.skipUnless(PRIVATE_ROM.exists() and PRIVATE_PACK.exists(),
                     'private pristine ROM / current outlined build not present')
class PrivateIntegrationTests(unittest.TestCase):
    def test_pristine_rom_and_current_outlined_pack(self):
        data = m.artifact_from_files(PRIVATE_ROM, PRIVATE_PACK)
        metrics = m.load_artifact(data)
        report = json.loads((PRIVATE_PACK.parent/'report.json').read_text())
        self.assertEqual(metrics.source_sha256, SOURCE_SHA)
        self.assertEqual(metrics.pack_sha256, m.sha(PRIVATE_PACK.read_bytes()))
        self.assertEqual(len(metrics) - m.ASCII_COUNT, report['glyph_count'])
        # measured facts of the pristine image: space width 6 -> 8 both fonts; 'a' folds to 'A'
        self.assertEqual(metrics.consumer_advance(' ', m.CONSUMER_SMALL), 8)
        self.assertEqual(metrics.consumer_advance(' ', m.CONSUMER_LARGE), 8)
        self.assertEqual(metrics.consumer_advance('a', m.CONSUMER_LARGE),
                         metrics.consumer_advance('A', m.CONSUMER_LARGE))
        self.assertEqual(metrics.consumer_advance('A', m.CONSUMER_LARGE), m.legacy_advance(9))
        self.assertEqual(metrics.consumer_advance('a', m.CONSUMER_SMALL), m.legacy_advance(4))
        self.assertEqual(metrics.consumer_advance('W', m.CONSUMER_LARGE), m.legacy_advance(15))
        self.assertEqual(metrics.consumer_advance('!', m.CONSUMER_SMALL), 4)
        large = {adv['large'] for _, adv in metrics.hangul()}
        self.assertEqual(sorted(large), report['glyph_storage']['large_advances'])
        for ch, adv in metrics.hangul():
            self.assertEqual(metrics.width_of(metrics.char_to_index(ch))[2],
                             max(adv.values()))
        for cp in report['targets'].values():
            for ch in cp:
                if 0xAC00 <= ord(ch) <= 0xD7A3:
                    self.assertIsNotNone(metrics.char_to_index(ch))


if __name__ == '__main__':
    unittest.main()
