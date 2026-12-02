"""Corpus-free tests of the actual pack owner and research guardrails."""
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hanpatch import expected_write as ew
from hanpatch.platforms.gba import gta_runtime as r, gta_codec as c, gta_font as font, gta_text as gt

# Synthetic canonical cells with the real styles the font builders emit. The
# large body sits in the Galmuri11 Bold outlined box (x 1..11, y 3..13) so
# ring/shadow paint to column 13 / row 15 and the advance is 14.
SMALL_ROWS = [0x7C, 0x44, 0x44, 0x44, 0x7C, 0x00, 0x00, 0x00]      # hollow box, cols 1..5
LARGE_ROWS = [0x0000, 0x0000, 0x0000,
              0x7FF0, 0x4010, 0x4010, 0x4FD0, 0x4850, 0x4850, 0x4FD0, 0x4010,
              0x4010, 0x7FF0, 0x0100,
              0x0000, 0x0000]
LARGE_ADVANCE = 14
SMALL_MASK = bytes(SMALL_ROWS)
LARGE_MASK = struct.pack('<16H', *LARGE_ROWS)


def small_cell(rows=SMALL_ROWS):
    ink = {(x, y) for y, row in enumerate(rows) for x in range(8) if row >> (7-x) & 1}
    cell = bytearray(64)
    for x, y in font.shadow_for(ink):
        cell[y*8+x] = font.INDEX_SHADOW
    for x, y in ink:
        cell[y*8+x] = font.INDEX_INK
    return bytes(cell)


def large_cell(rows=LARGE_ROWS):
    """Outlined large cell built with the font module's own ring/shadow rules."""
    body = {(x, y) for y, row in enumerate(rows) for x in range(16) if row >> (15-x) & 1}
    ring = font.ring_for(body)
    shadow = font.shadow_for_outlined(body, ring)
    grid = [[0]*16 for _ in range(16)]
    for pixels, index in ((shadow, font.LARGE_INDEX_SHADOW), (ring, font.LARGE_INDEX_RING),
                          (body, font.LARGE_INDEX_BODY)):
        for x, y in pixels:
            grid[y][x] = index
    return font.pack_large_grid(grid)


def solid_large_cell(rows=LARGE_ROWS, face=font.LARGE_INDEX_FACE):
    """The retired v2 solid style (face + diagonal shadow, no ring)."""
    ink = {(x, y) for y, row in enumerate(rows) for x in range(16) if row >> (15-x) & 1}
    grid = [[0]*16 for _ in range(16)]
    for x, y in font.shadow_for_large(ink):
        grid[y][x] = font.LARGE_INDEX_SHADOW
    for x, y in ink:
        grid[y][x] = face
    return font.pack_large_grid(grid)


def glyph(cp, size, advance):
    return NS(codepoint=cp, cell=small_cell() if size == 64 else large_cell(), advance=advance)


def fixture():
    small = [glyph(cp, 64, 8) for cp in (0xAC00, 0xD7A3)]
    large = [glyph(cp, 256, LARGE_ADVANCE) for cp in (0xAC00, 0xD7A3)]
    data, offsets = r.make_pack(small, large, {'one': '가@9힣 A', 'two': '힣'})
    return data, offsets, small, large


class MaskTests(unittest.TestCase):
    def test_mask_bit_order_and_quadrants(self):
        # small: row y = byte y, MSB = column 0
        cell = r.expand_small_mask(bytes([0x80] + [0]*7))
        self.assertEqual(cell[0], 2)
        self.assertEqual({cell[1], cell[8], cell[9]}, {1})
        self.assertEqual(sum(cell), 2+1+1+1)
        # large: row y = u16 LE at 2y, bit 15 = column 0; TL/TR/BL/BR quadrants;
        # outlined: body 1, 8-neighbour ring 8, diagonal shadow 9 of body|ring
        rows = [0]*16
        rows[1] = 0x4000 | 0x0004        # (1,1) TL, (13,1) TR
        rows[7] = 0x0100                 # (7,7) TL -> ring into all quadrants, shadow (9,9) BR
        rows[9] = 0x4000                 # (1,9) BL
        cell = r.expand_large_mask(struct.pack('<16H', *rows))
        self.assertEqual(cell[0x00+1*8+1], 1)
        self.assertEqual(cell[0x00], 8)
        self.assertEqual(cell[0x00+2*8+2], 8)
        self.assertEqual(cell[0x00+3*8+3], 9)
        self.assertEqual(cell[0x00+1*8+3], 9)
        self.assertEqual(cell[0x40+1*8+5], 1)
        self.assertEqual(cell[0x40+2*8+6], 8)
        self.assertEqual(cell[0x40+3*8+7], 9)
        self.assertEqual(cell[0x40+1*8+7], 9)
        self.assertEqual(cell[0x00+7*8+7], 1)
        self.assertEqual(cell[0xC0], 8)
        self.assertEqual(cell[0x40+6*8+0], 8)
        self.assertEqual(cell[0x80+0*8+6], 8)
        self.assertEqual(cell[0xC0+1*8+1], 9)
        self.assertEqual(cell[0x80+1*8+1], 1)
        self.assertEqual(cell[0x80+3*8+3], 9)
        self.assertEqual(sorted(set(cell)), [0, 1, 8, 9])
        self.assertEqual(cell.count(1), 4)
        self.assertEqual(cell.count(8), 32)
        self.assertEqual(cell.count(9), 20)
        # priority body > ring > shadow: adjacent bodies never get ring/shadow between them
        pair = r.expand_large_mask(struct.pack('<16H', 0, 0x6000, *[0]*14))
        self.assertEqual((pair[0x00+1*8+1], pair[0x00+1*8+2]), (1, 1))
        self.assertEqual(pair[0x00+2*8+2], 8)
        self.assertEqual(pair[0x00+3*8+3], 9)

    def test_roundtrip_is_byte_exact_and_matches_font_builders(self):
        sc, lc = small_cell(), large_cell()
        self.assertTrue(font.cell_is_shadowed(sc))
        self.assertTrue(font.large_cell_is_outlined(lc))
        self.assertTrue(font.large_cell_is_shadowed(lc))
        self.assertIn(8, lc)
        self.assertEqual(r.small_mask_from_cell(sc), SMALL_MASK)
        self.assertEqual(r.large_mask_from_cell(lc), LARGE_MASK)
        self.assertEqual(r.expand_small_mask(SMALL_MASK), sc)
        self.assertEqual(r.expand_large_mask(LARGE_MASK), lc)

    def test_non_reproducible_cells_refused_not_approximated(self):
        sc, lc = bytearray(small_cell()), bytearray(large_cell())
        # the retired v2 solid style (no ring) and a textured face are refused
        with self.assertRaisesRegex(r.RuntimeError, 'not reproducible'):
            r.large_mask_from_cell(solid_large_cell())
        with self.assertRaisesRegex(r.RuntimeError, 'not reproducible'):
            r.large_mask_from_cell(solid_large_cell(face=3))
        # missing shadow pixel / extra shadow pixel / stray index / missing ring / extra ring
        for cell, idx, value, small in ((sc, 6, 0, True), (sc, 63, 1, True), (sc, 0, 3, True),
                                        (lc, 0xC0+63, 9, False), (lc, 0, 5, False),
                                        (lc, 0x00+2*8+0, 0, False), (lc, 0x00, 8, False),
                                        (lc, 0x00+2*8+0, 9, False)):
            bad = bytearray(cell)
            bad[idx] = value
            with self.assertRaises(r.RuntimeError):
                r.mask_from_cell(bad, small)
        # body on the outer border cannot carry its ring: refused, not cropped
        border = bytearray(large_cell())
        border[0x00] = 1
        with self.assertRaises(r.RuntimeError):
            r.large_mask_from_cell(border)
        # wrong lengths
        with self.assertRaises(r.RuntimeError):
            r.small_mask_from_cell(bytes(65))
        with self.assertRaises(r.RuntimeError):
            r.expand_large_mask(bytes(31))

    def test_edge_masks_refused_not_cropped(self):
        with self.assertRaisesRegex(r.RuntimeError, 'blank'):
            r.expand_small_mask(bytes(8))
        with self.assertRaisesRegex(r.RuntimeError, 'blank'):
            r.expand_large_mask(bytes(32))
        for mask in (bytes([0x01]+[0]*7), bytes([0]*7+[0x80])):
            with self.assertRaisesRegex(r.RuntimeError, 'leaves'):
                r.expand_small_mask(mask)
        # large body outside columns/rows 1..13: ring or ring shadow would leave the cell
        for rows in ([0x0001]+[0]*15, [0]*15+[0x8000], [0x4000]+[0]*15, [0]*15+[0x4000],
                     [0]*14+[0x4000, 0], [0, 0x8000]+[0]*14, [0, 0x0002]+[0]*14,
                     [0, 0x0001]+[0]*14):
            with self.assertRaisesRegex(r.RuntimeError, 'leaves'):
                r.expand_large_mask(struct.pack('<16H', *rows))
        # widest legal columns: small ink 6 (shadow 7); large body 13 (ring 14, shadow 15)
        self.assertEqual(r.expand_small_mask(bytes([0x02]+[0]*7))[7], 1)
        corner = r.expand_large_mask(struct.pack('<16H', *([0]*13 + [0x0004, 0, 0])))
        self.assertEqual((corner[0xC0+5*8+5], corner[0xC0+6*8+6], corner[0xC0+63]), (1, 8, 9))
        self.assertEqual((corner[0xC0+4*8+4], corner[0xC0+7*8+5], corner[0xC0+5*8+7]), (8, 9, 9))


class PackTests(unittest.TestCase):
    def test_real_roundtrip_and_absolute_indices(self):
        data, offsets, _, _ = fixture()
        view = r.read_pack(data)
        self.assertEqual(view['indices'], (0, 11171))
        end = view['text_offset'] + view['text_length']
        self.assertEqual(r.decode_text(data, offsets['one'], end), '가@9힣 A')
        self.assertEqual(r.decode_text(data, offsets['two'], end), '힣')
        self.assertEqual(data[view['small_advance_offset']], 8)
        self.assertEqual(data[view['large_advance_offset']], LARGE_ADVANCE)
        self.assertEqual(r.HEADER.unpack_from(data)[1], 3)
        self.assertEqual(r.PACK_VERSION, 3)

    def test_storage_is_masks_with_no_styling_loss(self):
        data, _, sm, lg = fixture()
        view = r.read_pack(data)
        a, b = view['small_offset'], view['large_offset']
        self.assertEqual(data[a:a+8], SMALL_MASK)
        self.assertEqual(data[a+8:a+16], SMALL_MASK)
        self.assertEqual(data[b:b+32], LARGE_MASK)
        for i, (s, l) in enumerate(zip(sm, lg)):
            self.assertEqual(r.expand_small_mask(data[a+i*8:a+(i+1)*8]), s.cell)
            self.assertEqual(r.expand_large_mask(data[b+i*32:b+(i+1)*32]), l.cell)
        stored = 2*(r.SMALL_MASK_BYTES+r.LARGE_MASK_BYTES)
        self.assertEqual(stored*8, 2*(64+256))
        self.assertLess(len(data), r.HEADER.size + 2*(64+256))

    def test_old_pack_versions_refused(self):
        data, _, _, _ = fixture()
        for version in (1, 2, 4):
            bad = bytearray(data)
            struct.pack_into('<I', bad, 4, version)
            with self.assertRaisesRegex(r.RuntimeError, 'header'):
                r.read_pack(bad)

    def test_non_outlined_or_unsupported_font_cells_refused_by_exporter(self):
        _, _, sm, lg = fixture()
        for cell in (solid_large_cell(), solid_large_cell(face=2)):
            old = [NS(codepoint=g.codepoint, cell=cell, advance=g.advance) for g in lg]
            with self.assertRaisesRegex(r.RuntimeError, 'U\\+AC00.*not reproducible'):
                r.make_pack(sm, old, {'x': '가'})
        unshadowed = bytearray(sm[0].cell)
        unshadowed[1*8+6] = 0
        bad_small = [NS(codepoint=sm[0].codepoint, cell=bytes(unshadowed), advance=8), sm[1]]
        with self.assertRaises(r.RuntimeError):
            r.make_pack(bad_small, lg, {'x': '가'})

    def test_deterministic_serialization(self):
        data, _, sm, lg = fixture()
        self.assertEqual(r.make_pack(sm, lg, {'two': '힣', 'one': '가@9힣 A'})[0], data)

    def test_corrupt_headers_and_regions(self):
        data, _, _, _ = fixture()
        for field, value in [(0, 0), (1, 1), (2, len(data)+1), (3, 0),
                             (4, 0xFFFFFFFF), (5, 0), (5, 11173), (6, 0xFFFFFFFE)]:
            with self.subTest(field=field, value=value):
                bad = bytearray(data)
                struct.pack_into('<I', bad, field*4, value)
                with self.assertRaises(r.RuntimeError):
                    r.read_pack(bad)
        with self.assertRaises(r.RuntimeError):
            r.read_pack(data[:43])
        bad = bytearray(data)
        fields = r.HEADER.unpack_from(data)
        struct.pack_into('<I', bad, 9*4, fields[6])
        with self.assertRaisesRegex(r.RuntimeError, 'overlapping'):
            r.read_pack(bad)

    def test_map_is_strictly_sorted(self):
        data, _, _, _ = fixture()
        index = r.HEADER.unpack_from(data)[6]
        for a, b in [(0, 0), (11171, 0), (0, 11172)]:
            bad = bytearray(data)
            struct.pack_into('<HH', bad, index, a, b)
            with self.assertRaises(r.RuntimeError):
                r.read_pack(bad)

    def test_bad_cell_and_advance_refused(self):
        data, _, _, _ = fixture()
        fields = r.HEADER.unpack_from(data)
        # ink in last column (small), ink in last row (small), large body in column
        # 15 / 14 / row 15 / row 0, advance 0, odd advance, advance over cell width
        for offset, value in [(fields[7], 0x7D), (fields[7]+7, 0x80), (fields[8]+3*2, 0x01),
                              (fields[8]+3*2, 0x02), (fields[8]+31, 0x40), (fields[8]+1, 0x40),
                              (fields[9], 0), (fields[10], 3),
                              (fields[9], 10), (fields[10], 18)]:
            bad = bytearray(data)
            bad[offset] = value
            with self.assertRaises(r.RuntimeError):
                r.read_pack(bad)
        bad = bytearray(data)
        bad[fields[7]:fields[7]+8] = bytes(8)
        with self.assertRaisesRegex(r.RuntimeError, 'blank'):
            r.read_pack(bad)
        bad = bytearray(data)
        bad[fields[8]:fields[8]+32] = bytes(32)
        with self.assertRaisesRegex(r.RuntimeError, 'blank'):
            r.read_pack(bad)
        # shadow column must be covered by the advance: ink at col 5 -> shadow col 6 -> adv >= 8
        bad = bytearray(data)
        bad[fields[9]] = 6
        with self.assertRaisesRegex(r.RuntimeError, 'advance'):
            r.read_pack(bad)
        # large body to column 11 paints ring 12 and shadow 13: advance 14 is the minimum
        bad = bytearray(data)
        bad[fields[10]] = 12
        with self.assertRaisesRegex(r.RuntimeError, 'advance'):
            r.read_pack(bad)
        good = bytearray(data)
        good[fields[10]] = 16
        r.read_pack(good)
        good = bytearray(data)
        good[fields[7]:fields[7]+8] = bytes([0x20]+[0]*7)
        good[fields[9]] = 4
        r.read_pack(good)
        good[fields[9]] = 2
        with self.assertRaisesRegex(r.RuntimeError, 'advance'):
            r.read_pack(good)

    def test_invalid_font_sets_and_target_characters(self):
        _, _, sm, lg = fixture()
        for a, b in [(sm, lg[:1]), (sm+sm[:1], lg), ([], [])]:
            with self.assertRaises(r.RuntimeError):
                r.make_pack(a, b, {'x': '가'})
        with self.assertRaises(r.RuntimeError):
            r.make_pack(sm, lg, {'x': '각'})
        with self.assertRaises(c.UnsupportedText):
            r.make_pack(sm, lg, {'x': 'é'})
        with self.assertRaises(r.RuntimeError):
            r.make_pack([NS(codepoint=0xAC00, cell=bytes(65), advance=8)], lg[:1], {'x': '가'})

    def test_no_implicit_terminator_or_range(self):
        with self.assertRaisesRegex(r.RuntimeError, 'unterminated'):
            r.decode_text(bytes([0x80, 0x80]), 0, 2)
        with self.assertRaises(r.RuntimeError):
            r.decode_text(bytes(3), 2, 1)

    def test_pointer_allowlist_is_not_a_general_adapter(self):
        slots = [NS(slot_id='menu:0:62', container='menu', index=62),
                 NS(slot_id='menu:0:10', container='menu', index=10),
                 NS(slot_id='dlg:x', container='dialogue', index=62)]
        model = NS(slots=slots)
        self.assertEqual(set(r.validate_targets(model, {'menu:0:62': '가'})), {'menu:0:62'})
        for key in ('menu:0:10', 'dlg:x', 'absent'):
            with self.assertRaises(r.RuntimeError):
                r.validate_targets(model, {key: '가'})

    def test_hud_requires_its_own_admission_and_preserves_four_arguments(self):
        key = 'dlg:0xCBFD98:0'
        model = NS(slots=[NS(slot_id=key, container='dialogue', index=0)])
        with self.assertRaises(r.RuntimeError):
            r.validate_targets(model, {key: '가'}, dialogue=True)
        self.assertEqual(set(r.validate_targets(model, {key: '가'}, hud=True)), {key})
        words = struct.unpack('<6HI', r.hook_bytes(0x08FD4440, 16))
        self.assertEqual(words, (0xB408, 0x4B02, 0x469C, 0xBC08, 0x4760, 0x46C0, 0x08FD4441))
        self.assertEqual(struct.unpack('<HHI', r.hook_bytes(0x08FD4440, 8)), (0x4B00, 0x4718, 0x08FD4441))
        with self.assertRaises(r.RuntimeError):
            r.hook_bytes(0x08FD4440, 20)

    def test_briefing_twelve_byte_veneer_parks_r3_and_differs_from_hud_form(self):
        veneer = r.hook_bytes(0x09000440, 12)
        self.assertEqual(len(veneer), 12)
        # push {r3}; ldr r3,[pc,#4]; bx r3; nop; .word target|1
        self.assertEqual(struct.unpack('<4HI', veneer), (0xB408, 0x4B01, 0x4718, 0x46C0, 0x09000441))
        self.assertEqual(veneer.hex(), '08b4014b1847c046' + '41040009')
        # the 16-byte HUD form pops r3 itself (r12 jump) and stays unchanged
        hud = r.hook_bytes(0x09000440, 16)
        self.assertEqual(len(hud), 16)
        self.assertEqual(struct.unpack('<6HI', hud), (0xB408, 0x4B02, 0x469C, 0xBC08, 0x4760, 0x46C0, 0x09000441))
        self.assertIn(0xBC08, struct.unpack('<6H', hud[:12]))     # pop {r3} present in 16
        self.assertNotIn(0xBC08, struct.unpack('<4H', veneer[:8]))  # absent in 12: entry pops
        for size in (8, 12, 16):
            self.assertEqual(r.hook_literal(r.hook_bytes(0x09000440, size)), 0x09000441)
        with self.assertRaises(r.RuntimeError):
            r.hook_literal(bytes(10))
        with self.assertRaisesRegex(r.RuntimeError, 'cart window'):
            r.hook_bytes(0x0A000000, 12)
        for size, (off, name, expected) in zip((8, 8, 12), r.BRIEFING_HOOKS):
            self.assertEqual(len(expected), size)
            self.assertEqual(len(r.hook_bytes(0x09000440, len(expected))), size)
        self.assertEqual([h[0] for h in r.BRIEFING_HOOKS], [0x2DF34, 0x725C, 0x732C])
        self.assertEqual(r.BRIEFING_HOOKS[0][2], bytes.fromhex('f0b54f464646c0b4'))
        self.assertEqual(r.BRIEFING_HOOKS[1][2], bytes.fromhex('f0b54f464646c0b4'))
        self.assertEqual(r.BRIEFING_HOOKS[2][2], bytes.fromhex('f0b5474680b480460e1c1d1c'))
        self.assertEqual([h[1] for h in r.BRIEFING_HOOKS],
                         ['gta_hook_briefing_substitute_entry', 'gta_hook_briefing_count_entry',
                          'gta_hook_briefing_draw_entry'])

    def test_briefing_admits_only_english_default_537(self):
        slots = [NS(slot_id='menu:0:537', container='menu', lang=0, index=537),
                 NS(slot_id='menu:1:537', container='menu', lang=1, index=537),
                 NS(slot_id='menu:0:536', container='menu', lang=0, index=536),
                 NS(slot_id='dlg:0xCBFB68:0', container='dialogue', lang=0, index=0),
                 NS(slot_id='dlg:0xCBFD98:0', container='dialogue', lang=0, index=0),
                 NS(slot_id='menu:0:62', container='menu', lang=0, index=62)]
        model = NS(slots=slots)
        # wrong flag: 537 is not a plain menu, dialogue, hud or credits consumer
        for flags in ({}, {'dialogue': True}, {'hud': True}, {'credits': True}):
            with self.assertRaisesRegex(r.RuntimeError, 'not an admitted'):
                r.validate_targets(model, {'menu:0:537': '가'}, **flags)
        self.assertEqual(set(r.validate_targets(model, {'menu:0:537': '가'}, briefing=True)), {'menu:0:537'})
        # Spanish 537 and a neighbouring English index stay refused
        for key in ('menu:1:537', 'menu:0:536'):
            with self.assertRaisesRegex(r.RuntimeError, key):
                r.validate_targets(model, {key: '가'}, briefing=True)
        # briefing alone does not open the portrait/tutorial slots; their flags still do
        with self.assertRaisesRegex(r.RuntimeError, 'dlg:0xCBFB68:0'):
            r.validate_targets(model, {'dlg:0xCBFB68:0': '가'}, briefing=True)
        with self.assertRaisesRegex(r.RuntimeError, 'dlg:0xCBFD98:0'):
            r.validate_targets(model, {'dlg:0xCBFD98:0': '가'}, briefing=True)
        combined = {'menu:0:537': '가', 'dlg:0xCBFB68:0': '가', 'dlg:0xCBFD98:0': '가', 'menu:0:62': '가'}
        self.assertEqual(set(r.validate_targets(model, combined, dialogue=True, hud=True, briefing=True)),
                         set(combined))
        self.assertEqual(r.BRIEFING_MENU_INDICES, frozenset({537}))
        self.assertNotIn(537, r.MENU_INDICES)

    def test_briefing_frame_patches_are_atomic_and_absent_when_disabled(self):
        self.assertEqual(r.briefing_sites(False), ((), ()))
        hooks, patches = r.briefing_sites(True)
        self.assertEqual(hooks, r.BRIEFING_HOOKS)
        self.assertEqual([(o, a.hex(), b.hex()) for o, a, b, _ in patches],
                         [(0x73E2, 'c8b0', 'cab0'), (0x76EE, '48b0', '4ab0')])
        rom = bytearray(0x8000)
        rom[0x73E2:0x73E4] = bytes.fromhex('c8b0')
        rom[0x76EE:0x76F0] = bytes.fromhex('48b0')
        r.check_frame_preconditions(rom, patches)
        # either halfword wrong refuses the whole set before anything is written
        for off in (0x73E2, 0x76EE):
            bad = bytearray(rom)
            bad[off] ^= 0xFF
            with self.assertRaisesRegex(r.RuntimeError, 'frame precondition mismatch.*0x%X' % off):
                r.check_frame_preconditions(bad, patches)
        # both are installed together and registered as ordinary source-owned writes
        result, changes = bytearray(rom), []
        r.apply_frame_patches(result, patches, changes)
        self.assertEqual(result[0x73E2:0x73E4].hex(), 'cab0')
        self.assertEqual(result[0x76EE:0x76F0].hex(), '4ab0')
        self.assertEqual([(o, n) for o, n, _ in changes], [(0x73E2, 2), (0x76EE, 2)])
        self.assertTrue(all(o+n <= gt.SOURCE_SIZE for o, n, _ in changes))
        # disabled: no writes, no change records
        result, changes = bytearray(rom), []
        r.check_frame_preconditions(rom, ())
        r.apply_frame_patches(result, (), changes)
        self.assertEqual((bytes(result), changes), (bytes(rom), []))
        # both patches shrink to a single mutable byte: 0xC8 -> 0xCA is sub sp,#288 -> #296
        self.assertEqual((0xCA-0xC8)*4, 8)
        self.assertEqual((0x4A-0x48)*4, 8)
        self.assertEqual(r.BRIEFING_FRAME_LAYOUT, (296, 280, 288, 292))

    def _metadata_payload(self, layout=r.BRIEFING_FRAME_LAYOUT, hooks=r.BRIEFING_HOOKS, base=0x09000000):
        layout_bytes = struct.pack('<4I', *layout)
        records = b''.join(r.BRIEFING_PROLOGUE.pack(gt.BUS_BASE+off, len(exp), exp.ljust(12, b'\0'))
                           for off, _, exp in hooks)
        payload = bytes(16) + layout_bytes + records + bytes(8)
        symbols = {r.BRIEFING_FRAME_LAYOUT_SYMBOL: base+16,
                   r.BRIEFING_PROLOGUE_SYMBOL: base+32}
        return payload, symbols, base

    def test_briefing_compiled_metadata_must_match_source_records(self):
        payload, symbols, base = self._metadata_payload()
        self.assertEqual(r.validate_briefing_metadata(payload, base, symbols),
                         {'frame_layout': [296, 280, 288, 292], 'prologue_records': 3})
        self.assertEqual(r.BRIEFING_PROLOGUE.size, 20)
        # missing symbol
        for name in (r.BRIEFING_FRAME_LAYOUT_SYMBOL, r.BRIEFING_PROLOGUE_SYMBOL):
            partial = dict(symbols)
            del partial[name]
            with self.assertRaisesRegex(r.RuntimeError, 'missing: %s' % name):
                r.validate_briefing_metadata(payload, base, partial)
        # out of payload
        for name, address in ((r.BRIEFING_FRAME_LAYOUT_SYMBOL, base+len(payload)-8),
                              (r.BRIEFING_PROLOGUE_SYMBOL, base+len(payload)-40),
                              (r.BRIEFING_FRAME_LAYOUT_SYMBOL, base-4)):
            moved = dict(symbols, **{name: address})
            with self.assertRaisesRegex(r.RuntimeError, 'leaves the payload'):
                r.validate_briefing_metadata(payload, base, moved)
        # frame layout mismatch (old 288 frame)
        bad, _, _ = self._metadata_payload(layout=(288, 280, 288, 292))
        with self.assertRaisesRegex(r.RuntimeError, 'frame layout'):
            r.validate_briefing_metadata(bad, base, symbols)
        # prologue address, length and bytes each refused
        bad, _, _ = self._metadata_payload(hooks=(r.BRIEFING_HOOKS[0], r.BRIEFING_HOOKS[1],
                                                  (0x732E, 'gta_hook_briefing_draw_entry', r.BRIEFING_HOOKS[2][2])))
        with self.assertRaisesRegex(r.RuntimeError, 'prologue record 2'):
            r.validate_briefing_metadata(bad, base, symbols)
        bad, _, _ = self._metadata_payload(hooks=((0x2DF34, 'x', r.BRIEFING_HOOKS[0][2][:6]),) + r.BRIEFING_HOOKS[1:])
        with self.assertRaisesRegex(r.RuntimeError, 'prologue record 0'):
            r.validate_briefing_metadata(bad, base, symbols)
        flipped = bytearray(payload)
        flipped[32+20+8] ^= 1
        with self.assertRaisesRegex(r.RuntimeError, 'prologue record 1'):
            r.validate_briefing_metadata(bytes(flipped), base, symbols)

    def test_credits_requires_flag_and_admits_all_english_slots_only(self):
        slots = [NS(slot_id='credits:0:1', container='credits', lang=0, index=1),
                 NS(slot_id='credits:0:5', container='credits', lang=0, index=5),
                 NS(slot_id='credits:2:1', container='credits', lang=2, index=1),
                 NS(slot_id='menu:0:62', container='menu', lang=0, index=62)]
        model = NS(slots=slots, null_words=[NS(slot_id='credits:0:170', lang=0, index=170)])
        full = {'credits:0:1': '제작', 'credits:0:5': ''}
        # wrong flag: credits slots are not menu/dialogue/hud consumers
        for flags in ({}, {'dialogue': True}, {'hud': True}):
            with self.assertRaisesRegex(r.RuntimeError, 'not an admitted'):
                r.validate_targets(model, full, **flags)
        self.assertEqual(set(r.validate_targets(model, full, credits=True)), set(full))
        # menu override stays admitted next to credits; narrow menu allowlist unchanged
        both = dict(full, **{'menu:0:62': '가'})
        self.assertEqual(set(r.validate_targets(model, both, credits=True)), set(both))
        # Spanish credits refused even with the flag
        with self.assertRaisesRegex(r.RuntimeError, 'credits:2:1'):
            r.validate_targets(model, dict(full, **{'credits:2:1': 'x'}), credits=True)
        # index 170 terminator is a NULL word, never a slot
        with self.assertRaisesRegex(r.RuntimeError, 'credits:0:170'):
            r.validate_targets(model, dict(full, **{'credits:0:170': 'x'}), credits=True)
        # every English credits slot must be assigned: a partial set is refused, naming the gap
        with self.assertRaisesRegex(r.RuntimeError, r"missing: \['credits:0:5'\]"):
            r.validate_targets(model, {'credits:0:1': '제작'}, credits=True)
        self.assertEqual(r.credits_slot_ids(model), {'credits:0:1', 'credits:0:5'})

    def test_credits_layout_fact_and_width_bound_at_x8(self):
        self.assertEqual(r.CREDITS_MAX_WIDTH, 232)
        self.assertEqual(r.CREDITS_LAYOUT['table_bus'], 0x08C997CC)
        self.assertEqual(r.CREDITS_LAYOUT['lang_stride'], 684)
        self.assertEqual(r.CREDITS_LAYOUT['loop_indices'], [0, 169])
        self.assertEqual(r.CREDITS_LAYOUT['terminator_index'], 170)
        self.assertEqual(r.CREDITS_LAYOUT['callsite_bus'], 0x08007212)
        self.assertEqual(r.CREDITS_LAYOUT['renderer_bus'], 0x08063FAC)
        self.assertEqual(r.CREDITS_LAYOUT['font_globals'],
                         {'large_font': 0x088314D0, 'widths': 0x0883F4D0, 'color': 0xA0,
                          'small_flag': 0, 'dest': 0x06004180, 'tiles': 30})
        _, _, _, lg = fixture()
        rom = bytearray(0xBD3165 + 128)          # no upper-case folding, ASCII widths 0 -> 2px
        selected = {'credits:0:1': NS(container='credits'), 'credits:0:2': NS(container='credits'),
                    'menu:0:62': NS(container='menu')}
        widths = r.credits_widths(rom, {'credits:0:1': '가'*16 + 'A'*4, 'credits:0:2': '',
                                        'menu:0:62': '\n'}, selected, lg)
        self.assertEqual(widths, {'credits:0:1': 16*LARGE_ADVANCE + 4*2, 'credits:0:2': 0})
        with self.assertRaisesRegex(r.RuntimeError, 'credits:0:1: 234 px > 232'):
            r.credits_widths(rom, {'credits:0:1': '가'*16 + 'A'*5}, {'credits:0:1': selected['credits:0:1']}, lg)
        # every offender listed, control expansions refused, empty target kept distinct
        with self.assertRaisesRegex(r.RuntimeError, r'credits:0:1: 234 px.*credits:0:2: control expansion'):
            r.credits_widths(rom, {'credits:0:1': '가'*16 + 'A'*5, 'credits:0:2': 'a\nb'},
                             {k: selected[k] for k in ('credits:0:1', 'credits:0:2')}, lg)
        with self.assertRaisesRegex(r.RuntimeError, r'credits:0:1: 280 px.*credits:0:2: control expansion'):
            r.credits_widths(rom, {'credits:0:1': '가'*20, 'credits:0:2': 'a\nb'},
                             {k: selected[k] for k in ('credits:0:1', 'credits:0:2')}, lg)
        for value in ('a\rb', '@9x', 'x\x7f'):
            with self.assertRaisesRegex(r.RuntimeError, 'control expansion'):
                r.credits_widths(rom, {'credits:0:1': value}, {'credits:0:1': selected['credits:0:1']}, lg)
        self.assertEqual(r.credits_widths(rom, {'credits:0:1': 'a@b'}, {'credits:0:1': selected['credits:0:1']}, lg),
                         {'credits:0:1': 6})

    def test_slot_readback_distinguishes_bus_and_file_coordinates(self):
        data = bytes(32) + c.encode_text('가')
        slot = NS(ptr=0x08000020, string_off=32)
        self.assertEqual(r.read_slot_text(data, slot, len(data)), '가')
        slot.ptr = 32
        with self.assertRaisesRegex(r.RuntimeError, 'disagree'):
            r.read_slot_text(data, slot, len(data))

    def test_bad_source_cannot_create_build_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            with self.assertRaises(r.text.GtaTextError):
                r.build_probe(b'not a cartridge', out, {'menu:0:62': '가'}, Path(tmp))
            self.assertFalse(out.exists())


def elf_image(flags=6, address=0x08FD4000, length=16):
    data = bytearray(108)
    data[:6] = b'\x7fELF\x01\x01'
    struct.pack_into('<H', data, 18, 40)
    struct.pack_into('<I', data, 32, 52)
    struct.pack_into('<HH', data, 46, 40, 1)
    struct.pack_into('<10I', data, 52, 0, 1, flags, address, 92, length, 0, 0, 4, 0)
    return data


class CompilePayloadTests(unittest.TestCase):
    """The reusable compile/link/readback step, driven by a mocked toolchain."""
    START, END = r.APPEND_START, r.APPEND_END

    def fake_toolchain(self, pack, payload=None, symbols=None, unresolved=''):
        """A `_run` stand-in that emits a synthetic ELF, symbol table and payload."""
        bus = gt.BUS_BASE+self.START
        payload = bytes(16)+pack if payload is None else payload
        if symbols is None:
            symbols = {'gta_hook_draw_left': bus, 'gta_font_pack': bus+16,
                       'gta_font_pack_end': bus+16+len(pack)}
        calls = []

        def run(argv):
            argv = [str(v) for v in argv]
            calls.append(argv)
            tool = Path(argv[0]).name
            if tool == 'arm-none-eabi-gcc':
                Path(argv[argv.index('-o')+1]).write_bytes(b'obj')
                return ''
            if tool == 'arm-none-eabi-ld':
                Path(argv[argv.index('-o')+1]).write_bytes(elf_image(address=bus, length=len(payload)))
                return ''
            if tool == 'arm-none-eabi-nm':
                if '-u' in argv:
                    return unresolved
                return ''.join('%08x T %s\n' % (a, n) for n, a in sorted(symbols.items(), key=lambda kv: kv[1]))
            if tool == 'arm-none-eabi-objcopy':
                Path(argv[-1]).write_bytes(payload)
                return ''
            raise AssertionError('unexpected tool %s' % tool)
        return run, calls

    def compile(self, pack, out, run, **kw):
        with mock.patch.object(r, '_run', run):
            return r.compile_payload(pack, out, self.START, self.END, toolchain=Path('/nonexistent-tc'), **kw)

    def test_invalid_pack_and_allocation_refused_before_any_artifact(self):
        pack, _, _, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            run, calls = self.fake_toolchain(pack)
            with mock.patch.object(r, '_run', run):
                with self.assertRaises(r.RuntimeError):
                    r.compile_payload(b'not a pack', out, self.START, self.END)
                bad = bytearray(pack)
                struct.pack_into('<I', bad, 4, 2)   # retired pack version
                with self.assertRaises(r.RuntimeError):
                    r.compile_payload(bytes(bad), out, self.START, self.END)
                with self.assertRaisesRegex(r.RuntimeError, 'leave the cart window'):
                    r.compile_payload(pack, out, self.END, self.START)
                with self.assertRaisesRegex(r.RuntimeError, 'leave the cart window'):
                    r.compile_payload(pack, out, self.START, gt.ROM_WINDOW+4)
                with self.assertRaisesRegex(r.RuntimeError, 'exceeds research allocation before code'):
                    r.compile_payload(pack, out, self.START, self.START+len(pack))
            self.assertFalse(out.exists())
            self.assertEqual(calls, [])

    def test_refuses_to_overwrite_existing_directory(self):
        pack, _, _, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            out.mkdir()
            (out/'renderer.bin').write_bytes(b'previous artifact')
            run, calls = self.fake_toolchain(pack)
            with self.assertRaisesRegex(r.RuntimeError, 'already exists'):
                self.compile(pack, out, run)
            self.assertEqual((out/'renderer.bin').read_bytes(), b'previous artifact')
            self.assertEqual(sorted(p.name for p in out.iterdir()), ['renderer.bin'])
            self.assertEqual(calls, [])

    def test_source_selection_is_one_path_shared_with_the_builder(self):
        base = [r.RUNTIME/n for n in r.BASE_SOURCES]
        self.assertEqual(r.payload_sources(), base)
        self.assertEqual(r.payload_sources(dialogue=True), base+[r.RUNTIME/n for n in r.DIALOGUE_SOURCES])
        self.assertEqual(r.payload_sources(hud=True),
                         base+[r.RUNTIME/n for n in r.DIALOGUE_SOURCES+r.HUD_SOURCES])
        self.assertEqual(r.payload_sources(briefing=True),
                         base+[r.RUNTIME/n for n in r.DIALOGUE_SOURCES+r.BRIEFING_SOURCES])
        self.assertEqual(r.payload_sources(dialogue=True, hud=True, briefing=True),
                         base+[r.RUNTIME/n for n in r.DIALOGUE_SOURCES+r.HUD_SOURCES+r.BRIEFING_SOURCES])
        for path in r.payload_sources(dialogue=True, hud=True, briefing=True):
            self.assertTrue(path.exists(), path)

    def test_compiles_selected_sources_and_returns_linked_facts(self):
        pack, _, _, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            run, calls = self.fake_toolchain(pack)
            result = self.compile(pack, out, run, hud=True)
            self.assertEqual(result['payload'], bytes(16)+pack)
            self.assertEqual(result['payload_bus'], gt.BUS_BASE+self.START)
            self.assertEqual(result['symbols']['gta_font_pack'], gt.BUS_BASE+self.START+16)
            self.assertEqual(result['sections'][0]['address'], gt.BUS_BASE+self.START)
            self.assertIsNone(result['briefing_metadata'])
            self.assertEqual(result['out_dir'], out)
            compiled = [Path(a[a.index('-c')+1]) for a in calls if Path(a[0]).name == 'arm-none-eabi-gcc']
            expected = r.payload_sources(hud=True)
            expected.insert(len(r.BASE_SOURCES), out/'pack.S')
            self.assertEqual(compiled, expected)
            self.assertEqual(set(result['source_files']), {str(p) for p in expected})
            self.assertEqual(result['source_files'][str(out/'pack.S')], r.sha((out/'pack.S').read_bytes()))
            self.assertEqual((out/'font-pack.bin').read_bytes(), pack)
            self.assertIn('. = 0x09000000;', (out/'link.ld').read_text())
            gcc = [a for a in calls if Path(a[0]).name == 'arm-none-eabi-gcc'][0]
            self.assertEqual(gcc[0], '/nonexistent-tc/root/usr/bin/arm-none-eabi-gcc')
            self.assertIn('-Werror', gcc)

    def test_linked_pack_must_equal_serialized_bytes(self):
        pack, _, _, _ = fixture()
        bus = gt.BUS_BASE+self.START
        mismatch = bytearray(bytes(16)+pack)
        mismatch[16+r.HEADER.size] ^= 0x01
        cases = [(dict(payload=bytes(mismatch)), 'differs from serialized bytes'),
                 (dict(symbols={'gta_font_pack': bus+16, 'gta_font_pack_end': bus+16+len(pack)-4}),
                  'pack length differs'),
                 (dict(symbols={'gta_font_pack': bus+len(pack), 'gta_font_pack_end': bus+2*len(pack)}),
                  'leaves the payload'),
                 (dict(symbols={'gta_hook_draw_left': bus}), 'lacks symbol'),
                 (dict(payload=bytes(self.END-self.START+4)), 'outside research allocation'),
                 (dict(unresolved='         U memcpy\n'), 'unresolved native symbols')]
        for kw, message in cases:
            with tempfile.TemporaryDirectory() as tmp:
                run, _ = self.fake_toolchain(pack, **kw)
                with self.assertRaisesRegex(r.RuntimeError, message):
                    self.compile(pack, Path(tmp)/'build', run)

    def test_writable_elf_refused_through_helper(self):
        pack, _, _, _ = fixture()
        run, _ = self.fake_toolchain(pack)

        def writable(argv):
            argv = [str(v) for v in argv]
            if Path(argv[0]).name == 'arm-none-eabi-ld':
                Path(argv[argv.index('-o')+1]).write_bytes(elf_image(flags=7, address=gt.BUS_BASE+self.START))
                return ''
            return run(argv)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(r.RuntimeError, 'writable'):
                self.compile(pack, Path(tmp)/'build', writable)

    def test_briefing_requires_compiled_metadata(self):
        pack, _, _, _ = fixture()
        bus = gt.BUS_BASE+self.START
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.fake_toolchain(pack)
            with self.assertRaisesRegex(r.RuntimeError, 'briefing metadata symbol missing'):
                self.compile(pack, Path(tmp)/'build', run, briefing=True)
        layout = struct.pack('<4I', *r.BRIEFING_FRAME_LAYOUT)
        records = b''.join(r.BRIEFING_PROLOGUE.pack(gt.BUS_BASE+off, len(exp), exp.ljust(12, b'\0'))
                           for off, _, exp in r.BRIEFING_HOOKS)
        payload = bytes(16)+pack+layout+records
        symbols = {'gta_font_pack': bus+16, 'gta_font_pack_end': bus+16+len(pack),
                   r.BRIEFING_FRAME_LAYOUT_SYMBOL: bus+16+len(pack),
                   r.BRIEFING_PROLOGUE_SYMBOL: bus+16+len(pack)+16}
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.fake_toolchain(pack, payload=payload, symbols=symbols)
            result = self.compile(pack, Path(tmp)/'build', run, briefing=True)
            self.assertEqual(result['briefing_metadata'],
                             {'frame_layout': list(r.BRIEFING_FRAME_LAYOUT), 'prologue_records': 3})
        bad = bytearray(payload)
        bad[16+len(pack)] ^= 0x01
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.fake_toolchain(pack, payload=bytes(bad), symbols=symbols)
            with self.assertRaisesRegex(r.RuntimeError, 'frame layout'):
                self.compile(pack, Path(tmp)/'build', run, briefing=True)


class ElfTests(unittest.TestCase):
    def image(self, flags=6, address=0x08FD4000):
        return elf_image(flags, address)

    def test_readonly_rom_sections_and_writable_refusal(self):
        self.assertEqual(r.validate_elf(self.image())[0]['bytes'], 16)
        for data in (self.image(flags=7), self.image(address=0x02000000),
                     self.image(address=0x08FFFFF8), self.image()[:70]):
            with self.assertRaises(r.RuntimeError):
                r.validate_elf(data)

    def test_append_window_bounds_are_parameterized_not_duplicated(self):
        start, end = r.APPEND_START, r.APPEND_END
        self.assertEqual((start, end), (0x01000000, 0x02000000))
        self.assertEqual(r.allocation(True), ('appended-suffix', start, end))
        self.assertEqual(r.allocation(False), ('original-lease', r.LEASE_START, r.LEASE_END))
        # payload in the 0x09 window is accepted only when the bounds say so
        good = self.image(address=0x09000000)
        self.assertEqual(r.validate_elf(good, start, end)[0]['address'], 0x09000000)
        with self.assertRaisesRegex(r.RuntimeError, 'outside research allocation'):
            r.validate_elf(good)                       # default lease refuses the 0x09 window
        with self.assertRaisesRegex(r.RuntimeError, 'outside research allocation'):
            r.validate_elf(self.image(), start, end)   # old lease refused in append mode
        for data in (self.image(flags=7, address=0x09000000),     # writable
                     self.image(address=0x09FFFFF8),               # overflows 0x0A000000
                     self.image(address=0x0A000000)):              # past the window
            with self.assertRaises(r.RuntimeError):
                r.validate_elf(data, start, end)
        with self.assertRaisesRegex(r.RuntimeError, 'cart window'):
            r.validate_elf(good, start, 0x02000001)

    def test_linker_script_is_one_template_with_both_bounds(self):
        lease = r.linker_script()
        self.assertIn('. = 0x08FD4000;', lease)
        self.assertIn('ASSERT(. <= 0x09000000', lease)
        appended = r.linker_script(r.APPEND_START, r.APPEND_END)
        self.assertIn('. = 0x09000000;', appended)
        self.assertIn('ASSERT(. <= 0x0A000000', appended)
        self.assertEqual(lease.replace('08FD4000', 'X').replace('09000000', 'Y'),
                         appended.replace('09000000', 'X').replace('0A000000', 'Y'))
        with self.assertRaises(r.RuntimeError):
            r.linker_script(r.APPEND_START, 0x02000004)

    def test_hook_veneer_carries_full_32bit_literal_for_09_window(self):
        self.assertEqual(struct.unpack('<HHI', r.hook_bytes(0x09000440, 8)),
                         (0x4B00, 0x4718, 0x09000441))
        self.assertEqual(struct.unpack('<6HI', r.hook_bytes(0x09FFFFF0, 16))[6], 0x09FFFFF1)
        for target in (0x0A000000, 0x07FFFFFC, 0x02000000):
            with self.assertRaisesRegex(r.RuntimeError, 'cart window'):
                r.hook_bytes(target, 8)


class AppendOwnershipTests(unittest.TestCase):
    """Synthetic ownership shape of append mode: no toolchain, no corpus."""

    SOURCE = 0x4000    # stands in for text.SOURCE_SIZE; tail from 0x3000

    def plan(self, source, payload, tail_start, changes=()):
        suffix = payload + bytes(self.SOURCE - len(payload))
        append = ew.AppendDeclaration(2*self.SOURCE, r.APPEND_OWNER, expected_sha256=r.sha(suffix))
        protected = [(0, 0xC0, 'GBA header'),
                     (tail_start, self.SOURCE - tail_start, 'whole original tail')]
        return ew.plan_from_writes(source, list(changes), protected, append=append), suffix

    def test_whole_old_tail_protected_and_suffix_authenticated(self):
        source = bytes(range(256))*(self.SOURCE//256)
        payload = b'\x11'*40
        plan, suffix = self.plan(source, payload, 0x3000, [(0x100, 4, 'menu:0:62')])
        result = bytearray(source)
        struct.pack_into('<I', result, 0x100, gt.BUS_BASE + self.SOURCE + 8)
        good = bytes(result) + suffix
        self.assertEqual(plan.verify(source, good), [])
        self.assertEqual(len(good), 2*self.SOURCE)
        self.assertEqual(good[:self.SOURCE][0x3000:], source[0x3000:])
        # source itself is never padded: identity is derived from the raw 16 MiB stand-in
        self.assertEqual(plan.source_length, self.SOURCE)
        self.assertEqual(plan.source_sha256, r.sha(source))
        # a stray write into the old tail is refused even though the lease used to be writable
        bad_plan, _ = self.plan(source, payload, 0x3000, [(0x3800, 4, 'lease write')])
        self.assertIn(ew.PROTECTED_REGION, {f.reason for f in bad_plan.verify_source(source)})
        # a byte flipped in the old tail is an unregistered diff
        tampered = bytearray(good)
        tampered[0x3F00] ^= 1
        self.assertEqual({f.reason for f in plan.verify(source, bytes(tampered))}, {ew.UNREGISTERED_DIFF})
        # a changed suffix byte (payload or filler) breaks the append digest
        for index in (self.SOURCE + 3, 2*self.SOURCE - 1):
            tampered = bytearray(good)
            tampered[index] ^= 1
            self.assertEqual({f.reason for f in plan.verify(source, bytes(tampered))},
                             {ew.APPENDED_CONTENT_MISMATCH})
        # wrong output length
        self.assertEqual({f.reason for f in plan.verify(source, good[:-1])}, {ew.LENGTH_CHANGED})
        self.assertEqual({f.reason for f in plan.verify(source, good + b'\0')}, {ew.LENGTH_CHANGED})

    def test_ordinary_write_bound_to_raw_source(self):
        source = bytes(self.SOURCE)
        with self.assertRaises(ew.PlanError):
            self.plan(source, b'\x11', 0x3000, [(self.SOURCE - 2, 4, 'past end')])
        with self.assertRaises(ew.PlanError):
            self.plan(source, b'\x11', 0x3000, [(self.SOURCE + 8, 4, 'in suffix')])

    def test_generated_suffix_expectation_is_bound_to_declared_end(self):
        source = bytes(self.SOURCE)
        payload = b'\x22'*16
        plan, suffix = self.plan(source, payload, 0x3000)
        self.assertEqual(len(suffix), self.SOURCE)
        self.assertEqual(plan.append.final_length, 2*self.SOURCE)
        self.assertEqual(plan.append.owner, r.APPEND_OWNER)
        self.assertEqual(plan.append.expected_sha256, r.sha(payload + bytes(self.SOURCE - 16)))
        # a suffix with the right payload but non-zero filler is refused by the digest
        dirty = payload + b'\x01' + bytes(self.SOURCE - 17)
        self.assertEqual({f.reason for f in plan.verify(source, source + dirty)},
                         {ew.APPENDED_CONTENT_MISMATCH})
        # the plan survives save/load with the append intact
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'plan.json'
            plan.save(path)
            self.assertEqual(ew.WritePlan.load(path).append.as_dict(), plan.append.as_dict())

    def test_real_constants_describe_a_32mib_output(self):
        self.assertEqual(r.APPEND_START, gt.SOURCE_SIZE)
        self.assertEqual(r.APPEND_END, 2*gt.SOURCE_SIZE)
        self.assertIn(r.APPEND_END, gt.OUTPUT_SIZES)
        self.assertEqual(gt.BUS_BASE + r.APPEND_START, 0x09000000)
        self.assertEqual(gt.BUS_BASE + r.APPEND_END, 0x0A000000)
        self.assertLessEqual(r.APPEND_END, gt.ROM_WINDOW)
        self.assertEqual(r.ORIGINAL_TAIL_START, 0xFD2700)
        self.assertLess(r.ORIGINAL_TAIL_START, r.LEASE_START)

    def test_append_mode_still_refuses_bad_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            for rom in (b'not a cartridge', bytes(2*gt.SOURCE_SIZE)):
                with self.assertRaises(gt.GtaTextError):
                    r.build_probe(rom, out, {'menu:0:62': '가'}, Path(tmp), append_rom=True)
                self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
