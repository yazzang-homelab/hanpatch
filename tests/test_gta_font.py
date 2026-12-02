"""Tests for the GTA Advance BDF-to-cell glyph builder.

Synthetic BDF text proves the strict reader (malformed headers, duplicate
encodings, missing ENDCHAR, row count/width mismatch, CHARS mismatch), the
cell geometry (baseline placement, bearings, out-of-cell refusal, shadow
rule, roundtrip) and the requested-set API. The pinned Galmuri7 cases run
when the title work tree is on this host.

Run: python3 tests/test_gta_font.py
"""
import hashlib
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_font as gf  # noqa: E402

PASS, FAIL, SKIP = [], [], []

GALMURI_DIR = '/mnt/ssd256/projects/gta-advance-kr/work/fonts/galmuri'
GALMURI_BDF = os.path.join(GALMURI_DIR, 'Galmuri7.bdf')


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def raises(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except gf.GtaFontError as e:
        return str(e)
    except Exception:
        return None
    return None


def glyph_block(name, enc, dwidth, bbx, rows):
    lines = ['STARTCHAR %s' % name, 'ENCODING %d' % enc, 'SWIDTH 500 0',
             'DWIDTH %d 0' % dwidth, 'BBX %d %d %d %d' % bbx, 'BITMAP'] + rows + ['ENDCHAR']
    return '\n'.join(lines)


def bdf(glyph_blocks, chars=None):
    n = len(glyph_blocks) if chars is None else chars
    head = ['STARTFONT 2.1', 'FONT -test-', 'SIZE 8 75 75', 'FONTBOUNDINGBOX 8 8 0 0',
            'STARTPROPERTIES 1', 'FONT_ASCENT 7', 'ENDPROPERTIES', 'CHARS %d' % n]
    return '\n'.join(head + glyph_blocks + ['ENDFONT']) + '\n'


# 7x7 box, offset 0,0: the typical Hangul syllable shape
BOX7 = ['FE', '82', '82', '82', '82', '82', 'FE']
G_BOX7 = glyph_block('U+AC00', 0xAC00, 8, (7, 7, 0, 0), BOX7)
G_DOT = glyph_block('U+002E', 0x2E, 2, (1, 1, 0, 0), ['80'])
G_SPACE = glyph_block('U+0020', 0x20, 3, (0, 0, 0, 0), [])


def test_reader_accepts():
    font = gf.parse_bdf(bdf([G_SPACE, G_DOT, G_BOX7]))
    case('reader: three glyphs parsed', len(font) == 3 and 0xAC00 in font)
    g = font.glyph(0xAC00)
    case('reader: BBX/DWIDTH kept', (g.bbx_w, g.bbx_h, g.xoff, g.yoff, g.dwidth) == (7, 7, 0, 0, 8))
    case('reader: rows shifted to declared width', g.rows[0] == 0x7F and g.rows[1] == 0x41)
    case('reader: properties read', font.properties.get('FONT_ASCENT') == '7')
    font2 = gf.parse_bdf(bdf([G_DOT, glyph_block('.notdef', -1, 8, (7, 7, 0, 0), BOX7)], chars=1))
    case('reader: CHARS excluding unencoded .notdef accepted (Bits\'n\'Picas)',
         len(font2) == 1 and font2.unencoded == ['.notdef'])
    font3 = gf.parse_bdf(bdf([G_DOT, glyph_block('.notdef', -1, 8, (7, 7, 0, 0), BOX7)], chars=2))
    case('reader: CHARS including unencoded accepted', len(font3) == 1)
    case('reader: missing glyph named', 'U+00E9' in (raises(font.glyph, 0xE9) or ''))
    case('reader: missing() sorted', font.missing([0xE9, 0x41, 0xAC00]) == [0x41, 0xE9])


def test_reader_refusals():
    case('refuse: not a BDF', raises(gf.parse_bdf, 'hello\n') is not None)
    case('refuse: no ENDFONT',
         'ENDFONT' in (raises(gf.parse_bdf, bdf([G_DOT]).replace('ENDFONT\n', '')) or ''))
    case('refuse: missing CHARS',
         'CHARS' in (raises(gf.parse_bdf, bdf([G_DOT]).replace('CHARS 1\n', '')) or ''))
    case('refuse: CHARS mismatch', 'CHARS' in (raises(gf.parse_bdf, bdf([G_DOT, G_BOX7], chars=5)) or ''))
    dup = glyph_block('dup', 0x2E, 2, (1, 1, 0, 0), ['80'])
    case('refuse: duplicate encoding', 'duplicates' in (raises(gf.parse_bdf, bdf([G_DOT, dup])) or ''))
    no_end = G_DOT.replace('\nENDCHAR', '')
    case('refuse: no ENDCHAR before next STARTCHAR',
         'no ENDCHAR' in (raises(gf.parse_bdf, bdf([no_end, G_BOX7], chars=2)) or ''))
    case('refuse: no ENDCHAR at EOF', 'no ENDCHAR' in (raises(gf.parse_bdf, bdf([no_end])) or ''))
    short = glyph_block('s', 0x41, 8, (7, 7, 0, 0), BOX7[:6])
    case('refuse: fewer rows than BBX height', 'rows' in (raises(gf.parse_bdf, bdf([short])) or ''))
    long_ = glyph_block('l', 0x41, 8, (7, 7, 0, 0), BOX7 + ['00'])
    case('refuse: more rows than BBX height', 'more than' in (raises(gf.parse_bdf, bdf([long_])) or ''))
    wide = glyph_block('w', 0x41, 8, (7, 7, 0, 0), ['FE00'] + BOX7[1:])
    case('refuse: row hex digits disagree with width', 'hex digits' in (raises(gf.parse_bdf, bdf([wide])) or ''))
    pad = glyph_block('p', 0x41, 8, (7, 7, 0, 0), ['FF'] + BOX7[1:])
    case('refuse: padding bit set beyond width', 'padding' in (raises(gf.parse_bdf, bdf([pad])) or ''))
    nothex = glyph_block('h', 0x41, 8, (7, 7, 0, 0), ['ZZ'] + BOX7[1:])
    case('refuse: non-hex row', 'not hex' in (raises(gf.parse_bdf, bdf([nothex])) or ''))
    nobbx = G_DOT.replace('BBX 1 1 0 0\n', '')
    case('refuse: missing BBX', 'missing BBX' in (raises(gf.parse_bdf, bdf([nobbx])) or ''))
    nodw = G_DOT.replace('DWIDTH 2 0\n', '')
    case('refuse: missing DWIDTH', 'missing DWIDTH' in (raises(gf.parse_bdf, bdf([nodw])) or ''))
    noenc = G_DOT.replace('ENCODING 46\n', '')
    case('refuse: missing ENCODING', 'missing ENCODING' in (raises(gf.parse_bdf, bdf([noenc])) or ''))
    nobmp = G_DOT.replace('BITMAP\n80\n', '')
    case('refuse: no BITMAP', 'BITMAP' in (raises(gf.parse_bdf, bdf([nobmp])) or ''))
    stray = bdf([G_DOT]).replace('CHARS 1', 'ENCODING 5\nCHARS 1')
    case('refuse: glyph keyword outside block', 'outside' in (raises(gf.parse_bdf, stray) or ''))
    unknown = G_DOT.replace('SWIDTH 500 0', 'WEIRD 1')
    case('refuse: unknown keyword in glyph', 'unknown keyword' in (raises(gf.parse_bdf, bdf([unknown])) or ''))
    trailing = bdf([G_DOT]) + 'STARTCHAR x\n'
    case('refuse: content after ENDFONT', 'after ENDFONT' in (raises(gf.parse_bdf, trailing) or ''))
    badint = G_DOT.replace('BBX 1 1 0 0', 'BBX 1 x 0 0')
    case('refuse: non-integer BBX', raises(gf.parse_bdf, bdf([badint])) is not None)


def test_geometry():
    font = gf.parse_bdf(bdf([G_SPACE, G_DOT, G_BOX7]))
    cell = gf.render_cell(font.glyph(0xAC00))
    grid = gf.decode_cell(cell)
    case('geometry: 64 bytes, values in {0,1,2}', len(cell) == 64 and set(cell) <= {0, 1, 2})
    ink = gf.cell_ink(cell)
    case('geometry: 7x7+0+0 ink occupies rows 0..6 cols 0..6',
         min(y for _, y in ink) == 0 and max(y for _, y in ink) == 6
         and min(x for x, _ in ink) == 0 and max(x for x, _ in ink) == 6)
    case('geometry: shadow on row 7 and col 7',
         all(grid[7][x] == 1 for x in range(1, 8)) and all(grid[y][7] == 1 for y in range(1, 8)))
    case('geometry: shadow never overwrites ink', grid[0][1] == 2 and grid[1][1] == 1)
    case('geometry: (0,0) ink, (7,0) shadow of ink at (6,0), (7,7) diagonal shadow',
         grid[0][0] == 2 and grid[0][7] == 1 and grid[7][7] == 1)
    case('geometry: cell_is_shadowed accepts', gf.cell_is_shadowed(cell))
    dot = gf.decode_cell(gf.render_cell(font.glyph(0x2E)))
    case('geometry: 1x1 dot on baseline row 6, shadow at (1,6),(0,7),(1,7)',
         dot[6][0] == 2 and dot[6][1] == 1 and dot[7][0] == 1 and dot[7][1] == 1
         and sum(v != 0 for r in dot for v in r) == 4)
    space = gf.render_cell(font.glyph(0x20))
    case('geometry: empty BBX is an all-zero cell', space == bytes(64))
    # bearings honoured: xoff 1 shifts ink one column right
    bear = gf.parse_bdf(bdf([glyph_block('b', 0x41, 8, (6, 7, 1, 0), ['FC'] * 7)])).glyph(0x41)
    bg = gf.decode_cell(gf.render_cell(bear))
    case('geometry: xoff 1 keeps column 0 empty', all(bg[y][0] == 0 for y in range(8)) and bg[0][1] == 2)
    # yoff 1 lifts the glyph one row: 7x6+0+1 spans rows 0..5, shadow row 6, row 7 empty
    lift = gf.parse_bdf(bdf([glyph_block('y', 0x41, 8, (7, 6, 0, 1), ['FE'] * 6)])).glyph(0x41)
    lg = gf.decode_cell(gf.render_cell(lift))
    case('geometry: 7x6+0+1 leaves row 7 empty', all(v == 0 for v in lg[7]) and lg[6][1] == 1)
    # shadow-only-outside-ink: solid 2x2 block has shadow of 5 pixels
    blk = gf.parse_bdf(bdf([glyph_block('k', 0x41, 4, (2, 2, 0, 0), ['C0', 'C0'])])).glyph(0x41)
    kg = gf.render_cell(blk)
    case('geometry: solid 2x2 block -> 4 ink, 5 shadow',
         kg.count(2) == 4 and kg.count(1) == 5)
    # roundtrip: decode -> re-encode
    case('geometry: decode/encode roundtrip',
         bytes(v for row in gf.decode_cell(cell) for v in row) == cell)
    case('geometry: decode refuses wrong size', raises(gf.decode_cell, b'\0' * 63) is not None)
    # tampering breaks cell_is_shadowed
    bad = bytearray(cell)
    bad[3 * 8 + 3] = 1  # box interior is transparent
    case('geometry: extra shadow pixel detected', not gf.cell_is_shadowed(bytes(bad)))
    bad = bytearray(cell)
    bad[0] = 3
    case('geometry: foreign value detected', not gf.cell_is_shadowed(bytes(bad)))


def test_bounds():
    # 8 wide at xoff 0: ink at column 7 -> its shadow leaves the cell
    wide = gf.parse_bdf(bdf([glyph_block('w', 0x41, 8, (8, 7, 0, 0), ['FF'] * 7)])).glyph(0x41)
    case('bounds: 8-wide ink refused (shadow off cell)', 'shadow' in (raises(gf.render_cell, wide) or ''))
    # 7 wide at xoff 1: ink at column 7 -> shadow off cell
    shift = gf.parse_bdf(bdf([glyph_block('s', 0x41, 8, (7, 7, 1, 0), ['FE'] * 7)])).glyph(0x41)
    case('bounds: xoff pushing ink to column 7 refused', raises(gf.render_cell, shift) is not None)
    # 8 tall: top row -1
    tall = gf.parse_bdf(bdf([glyph_block('t', 0x41, 8, (7, 8, 0, 0), ['FE'] * 8)])).glyph(0x41)
    case('bounds: 8-tall at yoff 0 refused (row -1)', 'outside 8x8' in (raises(gf.render_cell, tall) or ''))
    # descender: yoff -1 puts ink on row 7, shadow on row 8
    desc = gf.parse_bdf(bdf([glyph_block('d', 0x41, 8, (7, 7, 0, -1), ['FE'] * 7)])).glyph(0x41)
    case('bounds: descender below baseline refused', raises(gf.render_cell, desc) is not None)
    # negative xoff
    neg = gf.parse_bdf(bdf([glyph_block('n', 0x41, 8, (7, 7, -1, 0), ['FE'] * 7)])).glyph(0x41)
    case('bounds: negative xoff refused', raises(gf.render_cell, neg) is not None)
    # 8 wide is fine when only the ink pattern leaves column 7 clear? No: BBX width 8 with
    # bit 7 clear on every row is ink within cols 0..6 -> accepted (geometry follows pixels)
    ok8 = gf.parse_bdf(bdf([glyph_block('o', 0x41, 8, (8, 7, 0, 0), ['FE'] * 7)])).glyph(0x41)
    case('bounds: 8-wide BBX with column 7 clear accepted', gf.cell_is_shadowed(gf.render_cell(ok8)))
    # error names the glyph
    msg = raises(gf.render_cell, tall) or ''
    case('bounds: refusal names glyph and codepoint', "'t'" in msg and 'U+0041' in msg)


def test_widths():
    case('width: DWIDTH 8 -> width 6, advance 8',
         gf.width_byte_for_dwidth(8) == 6 and gf.game_advance(6) == 8)
    case('width: DWIDTH 5 -> advance 6 -> width 4', gf.width_byte_for_dwidth(5) == 4)
    case('width: DWIDTH 2 -> width 0', gf.width_byte_for_dwidth(2) == 0)
    case('width: DWIDTH 3 -> width 2 (advance 4)', gf.width_byte_for_dwidth(3) == 2)
    case('width: DWIDTH 1 rounds to advance 2 -> width 0', gf.width_byte_for_dwidth(1) == 0)
    case('width: DWIDTH 0 refused', raises(gf.width_byte_for_dwidth, 0) is not None)
    case('width: game rule matches renderer for odd widths', gf.game_advance(5) == 8 and gf.game_advance(4) == 6)
    for d in range(2, 20):
        if gf.game_advance(gf.width_byte_for_dwidth(d)) != gf.advance_for_dwidth(d):
            case('width: roundtrip DWIDTH %d' % d, False)
            break
    else:
        case('width: advance roundtrip for DWIDTH 2..19', True)


def test_build_set():
    font = gf.parse_bdf(bdf([G_SPACE, G_DOT, G_BOX7]))
    built = gf.build_glyph_set(font, [0xAC00, 0x2E, 0xAC00])
    case('set: sorted, deduplicated', [g.codepoint for g in built] == [0x2E, 0xAC00])
    case('set: width/advance carried', built[1].width == 6 and built[1].advance == 8 and built[0].width == 0)
    case('set: deterministic', [g.cell for g in gf.build_glyph_set(font, [0xAC00, 0x2E])] == [g.cell for g in built])
    msg = raises(gf.build_glyph_set, font, [0xAC00, 0xE9, 0x41]) or ''
    case('set: all missing codepoints named at once', 'U+0041' in msg and 'U+00E9' in msg and '2 requested' in msg)
    case('set: as_dict has cell sha1', built[1].as_dict()['cell_sha1'] == hashlib.sha1(built[1].cell).hexdigest())


def test_pinned_loader():
    tmp = tempfile.mkdtemp(prefix='gtafont-')
    text = bdf([G_DOT])
    path = os.path.join(tmp, 'F.bdf')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)
    raw = text.encode('utf-8')
    prov = {'repository': 'r', 'revision': 'x', 'license': 'OFL-1.1',
            'files': {'F.bdf': {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}}}
    pp = os.path.join(tmp, 'provenance.json')
    with open(pp, 'w', encoding='utf-8') as fh:
        json.dump(prov, fh)
    font, p = gf.load_pinned_bdf(path)
    case('pin: matching digest loads', len(font) == 1 and p['license'] == 'OFL-1.1')
    prov['files']['F.bdf']['sha256'] = '0' * 64
    with open(pp, 'w', encoding='utf-8') as fh:
        json.dump(prov, fh)
    case('pin: digest mismatch refused', 'does not match pin' in (raises(gf.load_pinned_bdf, path) or ''))
    del prov['files']['F.bdf']
    with open(pp, 'w', encoding='utf-8') as fh:
        json.dump(prov, fh)
    case('pin: unpinned file refused', 'no sha256 pin' in (raises(gf.load_pinned_bdf, path) or ''))
    with open(pp, 'w', encoding='utf-8') as fh:
        json.dump({'files': {}}, fh)
    case('pin: provenance without license refused', 'lacks' in (raises(gf.load_pinned_bdf, path) or ''))
    for f in os.listdir(tmp):
        os.remove(os.path.join(tmp, f))
    os.rmdir(tmp)


def test_galmuri():
    if not os.path.exists(GALMURI_BDF):
        skip('galmuri: pinned font', 'not on this host')
        return
    font, prov = gf.load_pinned_bdf(GALMURI_BDF)
    case('galmuri: pin verified, OFL-1.1', prov['license'] == 'OFL-1.1')
    case('galmuri: 20148 encoded + .notdef', len(font) == 20148 and font.unencoded == ['.notdef'])
    text = '한글 표시 시험. 저장 불러오기. 임무 성공!'
    cps = sorted({ord(c) for c in text if ord(c) > 0x7F})
    built = gf.build_glyph_set(font, cps)
    case('galmuri: probe text 15 syllables built', len(built) == 15)
    case('galmuri: all DWIDTH 8 -> width 6 advance 8', all(g.width == 6 and g.advance == 8 for g in built))
    case('galmuri: all cells shadow-shaped', all(gf.cell_is_shadowed(g.cell) for g in built))
    case('galmuri: 7x7+0+0 syllable fills rows 0..6',
         all(max(y for _, y in gf.cell_ink(g.cell)) == 6 for g in built if g.source_box == '7x7+0+0'))
    han = font.glyph(0xD55C)
    case('galmuri: U+D55C BBX 7x7 offset 0,0 DWIDTH 8',
         (han.bbx_w, han.bbx_h, han.xoff, han.yoff, han.dwidth) == (7, 7, 0, 0, 8))
    boxes = {}
    unfit = 0
    for cp in range(0xAC00, 0xD7A4):
        g = font.glyph(cp)
        boxes[g.box()] = boxes.get(g.box(), 0) + 1
        try:
            gf.render_cell(g)
        except gf.GtaFontError:
            unfit += 1
    case('galmuri: all 11172 syllables present and fit the 8x8 cell', unfit == 0)
    case('galmuri: box census 7x7/6x7/7x6 matches coverage.json',
         boxes.get('7x7+0+0') == 8531 and boxes.get('6x7+0+0') == 2584 and boxes.get('7x6+0+1') == 57)
    case('galmuri: missing glyph refused explicitly', 'U+10FFFF' in (raises(font.glyph, 0x10FFFF) or ''))


# 11x11 box, offset 0,0: a typical Galmuri11 Hangul syllable shape
BOX11 = ['FFE0'] + ['8020'] * 9 + ['FFE0']
G_BOX11 = glyph_block('U+AC00', 0xAC00, 12, (11, 11, 0, 0), BOX11)
# 'A'-like: 8x11 at xoff 0 -> ink rows 4..14 like the shipped large A (rows 3..14 for 12 tall)
G_LARGE_A = glyph_block('U+0041', 0x41, 9, (8, 12, 0, 0), ['FF'] * 12)
LARGE_DIR = '/mnt/ssd256/projects/gta-advance-kr/work/fonts/galmuri'
LARGE_PROV = os.path.join(LARGE_DIR, 'large-font-provenance.json')
LARGE_SAMPLE = '새 게임 옵션 음악 조작 설정 제작진 한글 표시 시험 값 밖 읽 않 젊'


def test_large_geometry():
    font = gf.parse_bdf(bdf([G_SPACE, G_BOX11, G_LARGE_A]))
    cell = gf.render_large_cell(font.glyph(0x41))
    grid = gf.decode_large_cell(cell)
    case('large: 256 bytes, values in {0,1,9}', len(cell) == 256 and set(cell) <= {0, 1, 9})
    ink = gf.large_cell_ink(cell)
    case('large: 12-tall at yoff 0 -> bottom ink row 14, top row 3',
         max(y for _, y in ink) == 14 and min(y for _, y in ink) == 3)
    case('large: shadow row 15 diagonal only: (0,15) empty, (1..8,15) shadow',
         grid[15][0] == 0 and all(grid[15][x] == 9 for x in range(1, 9)) and grid[15][9] == 0)
    case('large: right neighbour of ink is NOT shadow (no +1,0 offset)',
         grid[3][8] == 0 and grid[4][8] == 9)
    case('large: below ink is NOT shadow (no 0,+1 offset) - interior of solid block stays ink',
         grid[14][0] == 1 and grid[15][0] == 0)
    case('large: quadrant byte order TL,TR,BL,BR',
         cell[3 * 8:3 * 8 + 8] == bytes([1] * 8)            # TL row 3 all ink (cols 0..7)
         and cell[64 + 3 * 8] == 0 and cell[64 + 4 * 8] == 9  # TR row 3 col 8 empty, row 4 col 8 shadow
         and cell[128 + 6 * 8] == 1                            # BL row 14 col 0 ink
         and cell[192 + 7 * 8] == 9)                           # BR row 15 col 8 shadow
    case('large: pack/decode roundtrip', gf.pack_large_grid(grid) == cell)
    case('large: cell_is_shadowed accepts', gf.large_cell_is_shadowed(cell))
    bad = bytearray(cell)
    bad[64 + 3 * 8] = 9
    case('large: extra shadow pixel detected', not gf.large_cell_is_shadowed(bytes(bad)))
    bad = bytearray(cell)
    bad[0] = 10
    case('large: value outside 0..9 detected', not gf.large_cell_is_shadowed(bytes(bad)))
    case('large: decode refuses wrong size', raises(gf.decode_large_cell, b'\0' * 255) is not None)
    case('large: pack refuses non-16x16', raises(gf.pack_large_grid, [[0] * 8] * 8) is not None)
    box = gf.render_large_cell(font.glyph(0xAC00))
    bb = gf.ink_bbox(gf.large_cell_ink(box))
    case('large: 11x11+0+0 ink bbox (0,4,10,14)', bb == (0, 4, 10, 14))
    case('large: 11x11 box shadow at (11,15), diagonal of top row lands on (5,5), interior (5,8) transparent',
         gf.decode_large_cell(box)[15][11] == 9 and gf.decode_large_cell(box)[5][5] == 9
         and gf.decode_large_cell(box)[8][5] == 0)
    case('large: empty BBX -> zero cell', gf.render_large_cell(font.glyph(0x20)) == bytes(256))
    case('large: ink_bbox of empty is None', gf.ink_bbox(set()) is None)


def test_large_face():
    font = gf.parse_bdf(bdf([G_LARGE_A]))
    tex = gf.render_large_cell(font.glyph(0x41), face=lambda x, y, cp: 1 + (x + y) % 8)
    grid = gf.decode_large_cell(tex)
    case('large face: painter values 1..8 used', set(v for r in grid for v in r) == set(range(10)))
    case('large face: painted cell still shadow-shaped', gf.large_cell_is_shadowed(tex))
    case('large face: deterministic', gf.render_large_cell(font.glyph(0x41), face=lambda x, y, cp: 1 + (x + y) % 8) == tex)
    case('large face: painter returning 9 refused',
         'faces are 1..8' in (raises(gf.render_large_cell, font.glyph(0x41), face=lambda x, y, cp: 9) or ''))
    case('large face: painter returning 0 refused',
         raises(gf.render_large_cell, font.glyph(0x41), face=lambda x, y, cp: 0) is not None)


def test_large_bounds():
    def g(bbx, rows, dw=12):
        return gf.parse_bdf(bdf([glyph_block('g', 0x41, dw, bbx, rows)])).glyph(0x41)
    case('large bounds: 16 wide refused (shadow off cell)',
         'shadow' in (raises(gf.render_large_cell, g((16, 11, 0, 0), ['FFFF'] * 11)) or ''))
    case('large bounds: 15 wide at xoff 1 refused',
         raises(gf.render_large_cell, g((15, 11, 1, 0), ['FFFE'] * 11)) is not None)
    case('large bounds: 15 wide at xoff 0 accepted',
         gf.large_cell_is_shadowed(gf.render_large_cell(g((15, 11, 0, 0), ['FFFE'] * 11))))
    case('large bounds: 16 tall at yoff 0 refused (row -1)',
         'outside 16x16' in (raises(gf.render_large_cell, g((11, 16, 0, 0), ['FFE0'] * 16)) or ''))
    case('large bounds: 15 tall at yoff 0 accepted (rows 0..14)',
         gf.ink_bbox(gf.large_cell_ink(gf.render_large_cell(g((11, 15, 0, 0), ['FFE0'] * 15)))) == (0, 0, 10, 14))
    case('large bounds: descender yoff -1 refused',
         raises(gf.render_large_cell, g((11, 11, 0, -1), ['FFE0'] * 11)) is not None)
    case('large bounds: negative xoff refused',
         raises(gf.render_large_cell, g((11, 11, -1, 0), ['FFE0'] * 11)) is not None)
    case('large bounds: 14x14+1+0 (Galmuri14 syllable) fits with ink bbox (1,1,14,14)',
         gf.ink_bbox(gf.large_cell_ink(gf.render_large_cell(g((14, 14, 1, 0), ['FFFC'] * 14)))) == (1, 1, 14, 14))
    case('large bounds: small-cell rule still refuses 8-wide', raises(gf.render_cell, g((8, 7, 0, 0), ['FF'] * 7)) is not None)


def test_large_set():
    font = gf.parse_bdf(bdf([G_SPACE, G_BOX11, G_LARGE_A]))
    built = gf.build_large_glyph_set(font, [0xAC00, 0x41, 0xAC00])
    case('large set: sorted, deduplicated', [g.codepoint for g in built] == [0x41, 0xAC00])
    a, box = built
    case('large set: DWIDTH 12 -> width 10, advance 12, native 12',
         (box.width, box.advance, box.native_advance) == (10, 12, 12))
    case('large set: DWIDTH 9 -> native 10, width 8, advance 10',
         (a.native_advance, a.width, a.advance) == (10, 8, 10))
    case('large set: ink bbox retained', box.ink_bbox == (0, 4, 10, 14))
    d = box.as_dict()
    case('large set: as_dict fields', d['native_advance'] == 12 and d['ink_bbox'] == [0, 4, 10, 14]
         and d['cell_sha1'] == hashlib.sha1(box.cell).hexdigest())
    msg = raises(gf.build_large_glyph_set, font, [0xAC00, 0xE9, 0x42]) or ''
    case('large set: all missing named at once', 'U+0042' in msg and 'U+00E9' in msg)
    case('large set: deterministic', [g.cell for g in gf.build_large_glyph_set(font, [0x41, 0xAC00])] == [a.cell, box.cell])
    case('large set: DWIDTH 15 -> width 14 advance 16', gf.width_byte_for_dwidth(15) == 14 and gf.game_advance(14) == 16)


def test_galmuri_large():
    if not (os.path.exists(LARGE_PROV) and os.path.exists(os.path.join(LARGE_DIR, 'Galmuri14.bdf'))):
        skip('galmuri large: pinned fonts', 'not on this host')
        return
    cps = [ord(c) for c in LARGE_SAMPLE if c != ' ']
    expect = {'Galmuri11-Bold': (12695, 12, 12), 'Galmuri14': (19222, 15, 16)}
    for name, (count, dwidth, native) in expect.items():
        font, prov = gf.load_pinned_bdf(os.path.join(LARGE_DIR, name + '.bdf'), LARGE_PROV)
        case('galmuri large %s: pin verified OFL-1.1, %d glyphs' % (name, count),
             prov['license'] == 'OFL-1.1' and len(font) == count)
        built = gf.build_large_glyph_set(font, cps)
        case('galmuri large %s: 23 sample syllables built' % name, len(built) == 23)
        case('galmuri large %s: DWIDTH %d -> native advance %d for all sample' % (name, dwidth, native),
             all(g.dwidth == dwidth and g.native_advance == native and g.advance == native for g in built))
        case('galmuri large %s: all cells diagonal-shadowed' % name, all(gf.large_cell_is_shadowed(g.cell) for g in built))
        case('galmuri large %s: yoff-0 boxes bottom ink row 14, yoff-1 boxes row 13' % name,
             all(g.ink_bbox[3] == (13 if g.source_box.endswith('+1') else 14) for g in built)
             and max(g.ink_bbox[3] for g in built) == 14)
        unfit = 0
        for cp in range(0xAC00, 0xD7A4):
            try:
                gf.render_large_cell(font.glyph(cp))
            except gf.GtaFontError:
                unfit += 1
        case('galmuri large %s: all 11172 syllables present and fit 16x16' % name, unfit == 0)


def test_outlined_geometry():
    font = gf.parse_bdf(bdf([G_SPACE, G_BOX11, G_LARGE_A]))
    # 1x1 dot at BBX 1 1 0 0: body (1,13), ring 3x3 around, shadow diagonal of ring
    dot = gf.parse_bdf(bdf([glyph_block('d', 0x2E, 2, (1, 1, 0, 0), ['80'])])).glyph(0x2E)
    cell, body, ring, shadow = gf.render_outlined_large_cell(dot)
    case('outlined: dot body at (1,13) (baseline 14, x shift 1)', body == {(1, 13)})
    case('outlined: ring is the 8 neighbours', ring == {(x, y) for x in range(3) for y in range(12, 15)} - {(1, 13)})
    case('outlined: shadow is diagonal of body+ring outside shape',
         shadow == {(3, 13), (3, 14), (3, 15), (1, 15), (2, 15)})
    grid = gf.decode_large_cell(cell)
    case('outlined: indices body 1 ring 8 shadow 9 only', set(cell) == {0, 1, 8, 9})
    case('outlined: priority body over ring over shadow',
         grid[13][1] == 1 and grid[12][0] == 8 and grid[14][2] == 8 and grid[15][3] == 9
         and grid[14][3] == 9)
    case('outlined: sets disjoint', not (body & ring) and not (ring & shadow) and not (body & shadow))
    case('outlined: large_cell_is_outlined accepts', gf.large_cell_is_outlined(cell))
    bad = bytearray(cell)
    bad[64 + 5 * 8 + 4] = 8  # a stray ring pixel in TR
    case('outlined: stray ring detected', not gf.large_cell_is_outlined(bytes(bad)))
    bad = bytearray(cell)
    bad[128 + 7 * 8 + 3] = 1  # shadow pixel (3,15) turned into body
    case('outlined: body where shadow should be detected', not gf.large_cell_is_outlined(bytes(bad)))
    # 11x11 box: body rows 3..13 cols 1..11, ring rows 2..14 cols 0..12, shadow to (13,15)
    cell, body, ring, shadow = gf.render_outlined_large_cell(font.glyph(0xAC00))
    case('outlined: 11x11 body bbox (1,3,11,13)', gf.ink_bbox(body) == (1, 3, 11, 13))
    case('outlined: 11x11 ring bbox (0,2,12,14)', gf.ink_bbox(ring) == (0, 2, 12, 14))
    case('outlined: 11x11 shadow bbox (1,3,13,15)', gf.ink_bbox(shadow) == (1, 3, 13, 15))
    g = gf.decode_large_cell(cell)
    case('outlined: ring only outside ink - box interior ring at (2,4) and inner shadow (3,5)',
         g[4][2] == 8 and g[5][3] == 9 and g[6][4] == 0 and g[8][6] == 0)
    case('outlined: ring never overwrites body along stroke', all(g[y][1] == 1 for y in range(3, 14)))
    case('outlined: quadrant layout TL/TR/BL/BR',
         cell[2 * 8] == 8 and cell[3 * 8 + 1] == 1                # TL (0,2) ring, (1,3) body
         and cell[64 + 3 * 8 + 3] == 1 and cell[64 + 3 * 8 + 4] == 8   # TR (11,3) body, (12,3) ring
         and cell[128 + 6 * 8] == 8 and cell[128 + 7 * 8 + 1] == 9   # BL (0,14) ring, (1,15) shadow
         and cell[192 + 7 * 8 + 5] == 9)                             # BR (13,15) shadow
    case('outlined: pack roundtrip', gf.pack_large_grid(g) == cell)
    case('outlined: empty glyph -> zero cell', gf.render_outlined_large_cell(font.glyph(0x20))[0] == bytes(256))
    case('outlined: deterministic', gf.render_outlined_large_cell(font.glyph(0xAC00))[0] == cell)
    # unchanged historic APIs
    case('outlined: solid render_large_cell unaffected (baseline 15, x 0)',
         gf.ink_bbox(gf.large_cell_ink(gf.render_large_cell(font.glyph(0xAC00)))) == (0, 4, 10, 14))


def test_outlined_bounds():
    def g(bbx, rows, dw=12):
        return gf.parse_bdf(bdf([glyph_block('g', 0x41, dw, bbx, rows)])).glyph(0x41)
    case('outlined bounds: 13 wide at xoff 0 (body to col 13, ring 14, shadow 15) accepted',
         gf.large_cell_is_outlined(gf.render_outlined_large_cell(g((13, 11, 0, 0), ['FFF8'] * 11))[0]))
    case('outlined bounds: 14 wide refused (shadow would hit col 16)',
         'shadow' in (raises(gf.render_outlined_large_cell, g((14, 11, 0, 0), ['FFFC'] * 11)) or ''))
    case('outlined bounds: 15 wide refused (ring off cell)',
         raises(gf.render_outlined_large_cell, g((15, 11, 0, 0), ['FFFE'] * 11)) is not None)
    case('outlined bounds: 13 tall at yoff 0 (rows 1..13, ring 0..14, shadow 15) accepted',
         gf.ink_bbox(gf.render_outlined_large_cell(g((11, 13, 0, 0), ['FFE0'] * 13))[1]) == (1, 1, 11, 13))
    case('outlined bounds: 14 tall refused (ring row -1)',
         'ring' in (raises(gf.render_outlined_large_cell, g((11, 14, 0, 0), ['FFE0'] * 14)) or ''))
    case('outlined bounds: descender yoff -1 refused (body row 14, shadow 16)',
         raises(gf.render_outlined_large_cell, g((11, 11, 0, -1), ['FFE0'] * 11)) is not None)
    case('outlined bounds: xoff -1 accepted (shift puts body at col 0, ring at -1 refused)',
         'ring' in (raises(gf.render_outlined_large_cell, g((11, 11, -1, 0), ['FFE0'] * 11)) or ''))
    case('outlined bounds: xoff -2 refused as body outside',
         'body' in (raises(gf.render_outlined_large_cell, g((11, 11, -2, 0), ['FFE0'] * 11)) or ''))
    case('outlined bounds: refusal names glyph',
         "'g'" in (raises(gf.render_outlined_large_cell, g((14, 11, 0, 0), ['FFFC'] * 11)) or ''))


def test_outlined_set():
    font = gf.parse_bdf(bdf([G_SPACE, G_BOX11, G_LARGE_A]))
    built = gf.build_outlined_large_glyph_set(font, [0xAC00, 0x41, 0xAC00], font_source='test.bdf')
    case('outlined set: sorted, deduplicated', [g.codepoint for g in built] == [0x41, 0xAC00])
    a, box = built
    case('outlined set: DWIDTH 12 -> advance 14, width 12, native 12',
         (box.advance, box.width, box.native_advance, box.dwidth) == (14, 12, 12, 12))
    case('outlined set: DWIDTH 9 -> native 10, advance 12, width 10',
         (a.native_advance, a.advance, a.width) == (10, 12, 10))
    case('outlined set: painted rightmost below advance', box.painted_bbox()[2] == 13 and a.painted_bbox()[2] == 10)
    case('outlined set: bboxes and body mask', box.body_bbox == (1, 3, 11, 13) and box.ring_bbox == (0, 2, 12, 14)
         and box.shadow_bbox == (1, 3, 13, 15) and len(box.body) == 40)
    d = box.as_dict()
    case('outlined set: as_dict style/font/indices',
         d['style'] == 'outlined' and d['font_source'] == 'test.bdf' and d['body_index'] == 1
         and d['ring_index'] == 8 and d['shadow_index'] == 9 and d['advance'] == 14
         and d['cell_sha1'] == hashlib.sha1(box.cell).hexdigest())
    case('outlined set: cells outlined-shaped', all(gf.large_cell_is_outlined(g.cell) for g in built))
    msg = raises(gf.build_outlined_large_glyph_set, font, [0xAC00, 0xE9, 0x42]) or ''
    case('outlined set: all missing named at once', 'U+0042' in msg and 'U+00E9' in msg)
    case('outlined set: deterministic',
         [g.cell for g in gf.build_outlined_large_glyph_set(font, [0x41, 0xAC00])] == [a.cell, box.cell])
    # painted column >= advance: a 13-wide glyph with DWIDTH 10 -> advance 12 but shadow at col 15
    wide = gf.parse_bdf(bdf([glyph_block('w', 0x41, 10, (13, 11, 0, 0), ['FFF8'] * 11)]))
    case('outlined set: painted column at/after advance refused',
         'not below advance' in (raises(gf.build_outlined_large_glyph_set, wide, [0x41]) or ''))
    case('outlined set: odd extra advance refused', 'odd' in (raises(gf.outlined_advance_for_dwidth, 12, 1) or ''))


def test_galmuri_outlined():
    path = os.path.join(LARGE_DIR, 'Galmuri11-Bold.bdf')
    if not (os.path.exists(LARGE_PROV) and os.path.exists(path)):
        skip('galmuri outlined: pinned font', 'not on this host')
        return
    font, _ = gf.load_pinned_bdf(path, LARGE_PROV)
    cps = [ord(c) for c in LARGE_SAMPLE if c != ' ']
    built = gf.build_outlined_large_glyph_set(font, cps, font_source='Galmuri11-Bold.bdf')
    case('galmuri outlined: sample advance 14 for all', all(g.advance == 14 and g.native_advance == 12 for g in built))
    case('galmuri outlined: all cells outlined-shaped', all(gf.large_cell_is_outlined(g.cell) for g in built))
    case('galmuri outlined: 11x11+0+0 boxes place body exactly in x1..11 y3..13',
         any(g.source_box == '11x11+0+0' for g in built)
         and all(g.body_bbox == (1, 3, 11, 13) for g in built if g.source_box == '11x11+0+0'))
    case('galmuri outlined: every sample body inside x1..11 y..13 (ring keeps a spare pixel)',
         all(g.body_bbox[0] >= 1 and g.body_bbox[2] <= 11 and g.body_bbox[3] <= 13 for g in built))
    unfit = []
    for cp in range(0xAC00, 0xD7A4):
        try:
            gf.render_outlined_large_cell(font.glyph(cp))
        except gf.GtaFontError:
            unfit.append(cp)
    case('galmuri outlined: all 11172 syllables fit 16x16 with ring and shadow (%d unfit)' % len(unfit), not unfit)


def main():
    for fn in (test_reader_accepts, test_reader_refusals, test_geometry, test_bounds,
               test_widths, test_build_set, test_pinned_loader, test_galmuri,
               test_large_geometry, test_large_face, test_large_bounds, test_large_set,
               test_galmuri_large, test_outlined_geometry, test_outlined_bounds,
               test_outlined_set, test_galmuri_outlined):
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
