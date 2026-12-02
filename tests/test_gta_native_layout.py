"""Host layout validation of the paged native consumers (portrait /
briefing / hud21 / hud28) through the REAL C planners, driven from Python by
gta_native_layout.NativeLayoutSession.

Fixtures are synthetic: a 16 MiB image carrying the BGTE header and width /
toupper tables written at the measured ROM offsets (every ASCII byte width
4 -> legacy advance 6 px; lowercase flagged for toupper), and a pack from the
real serializer gta_runtime.make_pack with 8 px small / 14 px large Hangul
advances. Source authentication is the ONLY thing mocked, and only in this
test module: the synthetic image cannot carry the commercial hash.
"""
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hanpatch.platforms.gba import gta_codec as codec
from hanpatch.platforms.gba import gta_metrics as metrics
from hanpatch.platforms.gba import gta_native_layout as layout
from hanpatch.platforms.gba import gta_runtime as r
from hanpatch.platforms.gba import gta_text as text

W = "가" * 10                 # 80 px small word; "WW" = 168 px, three W overflow 224
W7 = "가" * 7                 # 98 px large word; W7 W7 = 202 px
MESSAGES = {
    "short": "가 나",
    "lines3": " ".join([W] * 6),                    # WW / WW / WW -> 1 page of 3 rows
    "lines4": " ".join([W] * 8),                    # 4 lines -> 2 + 2, never 3 + 1
    "lines7": " ".join([W] * 14),                   # 3 + 2 + 2
    "lf": "가\n나",
    "cr": "가\r나",
    "unbreakable": "가" * 29,                       # 232 px small, 406 px large
    "fits28": "가" * 28,                            # exactly 224 px small
    "brf_soft": " ".join([W7] * 4),                 # large: 2 lines of 202 px
    "brf_hard": "가\n나\n\n다",                      # 3 lines, empty span counts nothing
    "brf_fit16": "가" * 16,                         # exactly 224 px large
    "ascii": "ab 가",                               # toupper -> 'A','B': 6 + 6 + 6 + 8/14 px
    "pct_num": "가 %0 나",
    "pct_sym": "%A 가",
    "ctrl": "가@9나 다",
    # HUD: 8x8 fixed cells, 21 or 28 per row, 8 rows, 47-slot glyph cache
    "hud_long": " ".join(["가나"] * 200),         # 7 words/row at 21, 9 at 28
    "hud_wide": "가" * 22,                          # one word wider than 21 cells
    "hud_lf": "가\n나",                             # LF is a hard row break for the HUD
    "hud_ascii": "AB CD",                          # mapper glyph ids, blanks
    "hud_cache48": " ".join(chr(0xAC00 + i) for i in range(48)),  # 48 keys > 47 slots
    # 8 full rows of 가나 at 21 cells: exactly one page -- unless the leading LF
    # is planned instead of skipped, which pushes the eighth row onto page 2
    "hud_lead": "\n" + " ".join(["가나"] * 56),
    "hud_ws": "   ",                              # only the lead-skip bytes, then the NUL
}


def glyph(cp, size, advance):
    mask = bytes([0x80]) + bytes(7) if size == 64 else bytes([0, 0, 0, 0x40]) + bytes(28)
    cell = r.expand_small_mask(mask) if size == 64 else r.expand_large_mask(mask)
    return NS(codepoint=cp, cell=cell, advance=advance)


def make_pack():
    cps = sorted({ord(ch) for t in MESSAGES.values() for ch in t if 0xAC00 <= ord(ch) <= 0xD7A3})
    return r.make_pack([glyph(cp, 64, 8) for cp in cps], [glyph(cp, 256, 14) for cp in cps], MESSAGES)


def make_source():
    rom = bytearray(text.SOURCE_SIZE)
    rom[0xA0:0xAC] = text.SOURCE_TITLE
    rom[0xAC:0xB0] = text.SOURCE_CODE
    rom[0xB0:0xB2] = text.SOURCE_MAKER
    rom[metrics.SMALL_WIDTHS_OFFSET:metrics.SMALL_WIDTHS_OFFSET + 96] = bytes([4]) * 96
    rom[metrics.LARGE_WIDTHS_OFFSET:metrics.LARGE_WIDTHS_OFFSET + 96] = bytes([4]) * 96
    for ch in range(ord('a'), ord('z') + 1):
        rom[metrics.TOUPPER_OFFSET + ch] = 0x02
    return bytes(rom)


PACK, OFFSETS = make_pack()
SOURCE = make_source()


REAL_CHECK_SOURCE = text.check_source


def accept_synthetic(rom, require_hash=True):
    """Header-only authentication for the synthetic image (test-only mock)."""
    REAL_CHECK_SOURCE(rom, require_hash=False)


def open_session(source=SOURCE, pack=PACK):
    with mock.patch.object(layout.text, 'check_source', accept_synthetic):
        return layout.NativeLayoutSession(source, pack)


def corrupt(pack, offset, value):
    data = bytearray(pack)
    data[offset] = value
    return bytes(data)


@unittest.skipUnless(shutil.which('cc'), 'host C compiler unavailable')
class NativeLayoutSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = open_session()
        cls.session.open()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def validate(self, kind, name):
        return self.session.validate(kind, OFFSETS[name])

    # ---- portrait: real dialogue planner -----------------------------------
    def test_portrait_single_row(self):
        res = self.validate('portrait', 'short')
        self.assertTrue(res.valid)
        self.assertEqual((res.status, res.page_count, res.line_count, res.byte_length), ('valid', 1, 1, 5))
        self.assertEqual(res.kind, 'portrait')
        self.assertNotIn('title', res.as_dict())

    def test_portrait_balanced_pages(self):
        self.assertEqual((self.validate('portrait', 'lines3').page_count, self.validate('portrait', 'lines3').line_count), (1, 3))
        four = self.validate('portrait', 'lines4')
        self.assertEqual((four.page_count, four.line_count), (2, 4))      # 2 + 2, not 3 + 1
        seven = self.validate('portrait', 'lines7')
        self.assertEqual((seven.page_count, seven.line_count), (3, 7))    # 3 + 2 + 2

    def test_portrait_exact_fit_and_unbreakable(self):
        self.assertEqual(self.validate('portrait', 'fits28').line_count, 1)
        res = self.validate('portrait', 'unbreakable')
        self.assertEqual((res.status, res.valid, res.fault), ('fault', False, '16:DLG_UNBREAKABLE'))
        self.assertIsNone(res.page_count)

    def test_portrait_rejects_lf_briefing_accepts(self):
        self.assertEqual(self.validate('portrait', 'lf').fault, '19:DLG_LINEBREAK')
        brf = self.validate('briefing', 'lf')
        self.assertTrue(brf.valid)
        self.assertEqual(brf.line_count, 2)

    def test_cr_refused_everywhere(self):
        self.assertEqual(self.validate('portrait', 'cr').fault, '19:DLG_LINEBREAK')
        self.assertEqual(self.validate('briefing', 'cr').fault, '23:BRF_CR')

    def test_control_token_and_toupper_widths(self):
        self.assertEqual(self.validate('portrait', 'ctrl').line_count, 1)
        self.assertTrue(self.validate('portrait', 'ascii').valid)
        self.assertTrue(self.validate('briefing', 'ascii').valid)

    # ---- briefing: real line planner ---------------------------------------
    def test_briefing_counts_lines(self):
        soft = self.validate('briefing', 'brf_soft')
        self.assertEqual((soft.status, soft.line_count, soft.page_count, soft.byte_length), ('valid', 2, None, 59))
        self.assertEqual(self.validate('briefing', 'brf_hard').line_count, 3)
        self.assertEqual(self.validate('briefing', 'brf_fit16').line_count, 1)
        # the same 4-word text wraps differently under the large font
        self.assertEqual(self.validate('briefing', 'lines4').line_count, 8)
        self.assertEqual(self.validate('briefing', 'unbreakable').fault, '16:DLG_UNBREAKABLE')

    # ---- hud: real page planner, kind string carries the row width ----------
    def test_hud_widths_page_the_same_text_differently(self):
        wide = self.validate('hud21', 'hud_long')
        narrow = self.validate('hud28', 'hud_long')
        self.assertTrue(wide.valid and narrow.valid)
        self.assertGreater(wide.page_count, narrow.page_count)
        self.assertIsNone(wide.line_count)
        self.assertEqual(wide.cache_count, 2)                # 가 and 나 only
        self.assertIn('layout only', wide.scope)

    def test_hud_word_wider_than_the_row_faults_only_at_21(self):
        faulted = self.validate('hud21', 'hud_wide')
        self.assertEqual((faulted.status, faulted.valid, faulted.fault),
                         ('fault', False, '-23:HUD_UNBREAKABLE'))
        self.assertIsNone(faulted.page_count)
        fits = self.validate('hud28', 'hud_wide')
        self.assertTrue(fits.valid)
        self.assertEqual((fits.page_count, fits.cache_count), (1, 1))

    def test_hud_lf_is_a_hard_row_break(self):
        res = self.validate('hud21', 'hud_lf')
        self.assertEqual((res.status, res.page_count, res.cache_count), ('valid', 1, 2))

    def test_hud_ascii_bytes_are_mapped_cells(self):
        res = self.validate('hud21', 'hud_ascii')
        self.assertEqual((res.status, res.page_count, res.cache_count), ('valid', 1, 4))

    def test_hud_cache_spans_pages_at_47_slots(self):
        for kind in ('hud21', 'hud28'):
            res = self.validate(kind, 'hud_cache48')
            self.assertEqual((res.status, res.page_count, res.cache_count), ('valid', 2, 47))

    def test_hud_lead_skip_matches_the_hook(self):
        # the hook skips leading LF/TAB/CR/space before planning, so the leading
        # LF costs no row and the 56 words stay on one page
        res = self.validate('hud21', 'hud_lead')
        self.assertEqual((res.status, res.page_count, res.cache_count), ('valid', 1, 2))
        encoded = codec.encode_text(MESSAGES['hud_lead'])
        # consumed bytes = encoded length less the skipped LF and the NUL
        self.assertEqual(res.byte_length, len(encoded) - 2)
        # only skip bytes before the NUL: nothing is planned, nothing is drawn
        empty = self.validate('hud28', 'hud_ws')
        self.assertEqual((empty.status, empty.byte_length, empty.page_count, empty.cache_count),
                         ('valid', 0, 0, 0))

    def test_hud_substitution_unresolved(self):
        for kind in ('hud21', 'hud28'):
            res = self.validate(kind, 'pct_num')
            self.assertEqual((res.status, res.valid, res.domain, res.page_count),
                             ('unresolved', False, 'substitution', None))
            self.assertIn('conservative ASCII stand-in', res.scope)

    # ---- substitution is an unresolved domain, never a pass -----------------
    def test_substitution_unresolved(self):
        for kind in ('portrait', 'briefing'):
            for name in ('pct_num', 'pct_sym'):
                res = self.validate(kind, name)
                self.assertEqual((res.status, res.valid, res.domain), ('unresolved', False, 'substitution'))
                self.assertIsNone(res.line_count)

    # ---- refused kinds / offsets --------------------------------------------
    def test_other_kinds_refused(self):
        for kind in ('hud', 'hud2', 'hud21x', 'hud210', 'HUD21', 'hud24', 'hud250', 'direct',
                     'substitution', '', None):
            with self.assertRaises(layout.LayoutError):
                self.session.validate(kind, OFFSETS['short'])

    def test_hud25_uses_the_real_planner_at_width_25(self):
        res = self.session.validate('hud25', OFFSETS['short'])
        self.assertTrue(res.valid)
        self.assertGreaterEqual(res.page_count, 1)

    def test_offset_must_be_inside_text_interval(self):
        view = r.read_pack(PACK)
        for off in (0, view['text_offset'] - 1, view['text_offset'] + view['text_length'], len(PACK), -1, True):
            with self.assertRaises(layout.LayoutError):
                self.session.validate('portrait', off)
        # an offset inside the interval but not at a string start is judged by the planner
        inside = self.session.validate('portrait', OFFSETS['short'] + 1)
        self.assertEqual(inside.status, 'fault')

    def test_result_scope_is_layout_only(self):
        res = self.validate('portrait', 'short')
        self.assertIn('layout only', res.scope)
        self.assertEqual(set(res.as_dict()), {'kind', 'text_offset', 'status', 'valid', 'scope', 'byte_length',
                                              'page_count', 'line_count', 'cache_count', 'fault', 'domain'})


@unittest.skipUnless(shutil.which('cc'), 'host C compiler unavailable')
class CorruptionTests(unittest.TestCase):
    def test_missing_glyph_faults(self):
        off = OFFSETS['short']
        pack = bytearray(PACK)
        pack[off:off + 2] = codec.encode_hangul(0xD7A3)         # a syllable the pack lacks
        with open_session(pack=bytes(pack)) as s:
            self.assertEqual(s.validate('portrait', off).fault, '3:GLYPH_MISSING')
            self.assertEqual(s.validate('briefing', off).fault, '3:GLYPH_MISSING')

    def test_malformed_text_faults(self):
        off = OFFSETS['short']
        bad_trail = corrupt(PACK, off + 1, 0x41)                  # lead followed by ASCII
        with open_session(pack=bad_trail) as s:
            self.assertEqual(s.validate('portrait', off).fault, '4:DECODE')
            self.assertEqual(s.validate('briefing', off).fault, '4:DECODE')
            # the hud path faults inside gta_dialogue_has_percent, which maps a
            # codec error to the positive GTA_FAULT_DECODE the other kinds use
            self.assertEqual(s.validate('hud21', off).fault, '4:DECODE')
        view = r.read_pack(PACK)
        end = view['text_offset'] + view['text_length']
        last = max(OFFSETS.values())
        unterminated = bytearray(PACK)
        for i in range(last, end):
            unterminated[i] = 0x41                                # no NUL before the interval end
        with open_session(pack=bytes(unterminated)) as s:
            self.assertEqual(s.validate('portrait', last).fault, '18:DLG_MALFORMED')
            self.assertEqual(s.validate('briefing', last).fault, '24:BRF_MALFORMED')
            # hud reuses the same positive code, reached through gta_bind_fault
            self.assertEqual(s.validate('hud28', last).fault, '18:DLG_MALFORMED')

    def test_corrupt_pack_refused_before_build(self):
        with self.assertRaises(layout.LayoutError):
            open_session(pack=corrupt(PACK, 0, 0))               # magic
        with self.assertRaises(layout.LayoutError):
            open_session(pack=PACK[:-1])                          # total_bytes != length

    def test_corrupt_source_refused(self):
        with self.assertRaises(layout.LayoutError):
            open_session(source=SOURCE[:-1])
        with self.assertRaises(layout.LayoutError):
            open_session(source=bytes(len(SOURCE)))               # header gone
        # the real authentication (no mock) refuses the synthetic hash
        with self.assertRaises(layout.LayoutError):
            layout.NativeLayoutSession(SOURCE, PACK)

    def test_source_tables_reach_the_planner(self):
        wide = bytearray(SOURCE)
        wide[metrics.SMALL_WIDTHS_OFFSET:metrics.SMALL_WIDTHS_OFFSET + 96] = bytes([250]) * 96
        with open_session(source=bytes(wide)) as s:
            # "가 나": a 252 px space does not fit after 가 -> break there, 2 rows
            self.assertEqual(s.validate('portrait', OFFSETS['short']).line_count, 2)
            self.assertEqual(s.validate('briefing', OFFSETS['short']).line_count, 1)   # large table untouched
        upper = bytearray(SOURCE)
        upper[metrics.TOUPPER_OFFSET + ord('a')] = 0
        with open_session(source=bytes(upper)) as s:
            self.assertTrue(s.validate('portrait', OFFSETS['ascii']).valid)


@unittest.skipUnless(shutil.which('cc'), 'host C compiler unavailable')
class SessionLifecycleTests(unittest.TestCase):
    def test_builds_once_and_cleans_up(self):
        calls = []
        real_run = layout.subprocess.run

        def counting_run(argv, **kw):
            calls.append([str(a) for a in argv])
            return real_run(argv, **kw)

        with mock.patch.object(layout.subprocess, 'run', counting_run):
            with open_session() as s:
                build_dir = s.build_dir
                self.assertTrue(build_dir.is_dir())
                self.assertTrue((build_dir / 'gta_layout_check').exists())
                for name in ('short', 'lines4', 'brf_soft'):
                    s.validate('portrait', OFFSETS[name])
                    s.validate('briefing', OFFSETS[name])
        self.assertFalse(build_dir.exists())
        self.assertIsNone(s.build_dir)
        compiles = [c for c in calls if c[0] == s._compiler]
        self.assertEqual(len(compiles), 1)
        self.assertIn('-fsanitize=undefined', compiles[0])
        self.assertIn('-Werror', compiles[0])
        self.assertEqual(len(calls) - 1, 6)
        with self.assertRaises(layout.LayoutError):
            s.validate('portrait', OFFSETS['short'])

    def test_build_failure_cleans_up(self):
        seen = []

        def failing_run(argv, **kw):
            seen.append(Path(argv[-1]).parent)
            return NS(returncode=1, stdout='', stderr='boom')

        with mock.patch.object(layout.subprocess, 'run', failing_run):
            with self.assertRaises(layout.LayoutError):
                open_session().open()
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].exists())

    def test_missing_compiler_refused(self):
        with mock.patch.object(layout.shutil, 'which', lambda name: None):
            with self.assertRaises(layout.LayoutError):
                open_session()

    def test_temp_dirs_are_private(self):
        with open_session() as s:
            self.assertTrue(s.build_dir.name.startswith('gta-native-layout-'))
            self.assertEqual(Path(tempfile.gettempdir()), s.build_dir.parent)


if __name__ == '__main__':
    unittest.main()
