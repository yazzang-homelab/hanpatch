"""Host tests for the GTA Advance Korean HUD page planner (real C via gcc +
ctypes, synthetic mapper). The planner is the algorithmic core only: it is
not a ROM hook, reads no pack storage and is not integrated with the
original HUD renderer. The compiled object lives in a temporary directory.

Run: python3 tests/test_gta_hud_page.py
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, 'hanpatch', 'platforms', 'gba', 'runtime')
HOST_CC = os.environ.get('CC', '/usr/bin/gcc')

PASS, FAIL = [], []

MODE_LEGACY, MODE_PAIR = 0, 1
MAX_ROWS, MAX_COLS, SLOTS = 8, 28, 47
KEEP, NO_SLOT = 0xFF, 0xFF
KEY_GLYPH, KEY_HANGUL, KEY_ICON = 1, 2, 3
ERR_TRUNCATED, ERR_BAD_LEAD, ERR_MODE, ERR_ARG = -1, -2, -5, -9
ERR_WIDTH, ERR_STYLE, ERR_START, ERR_UNBREAKABLE, ERR_WORD_CACHE, ERR_MAPPER = \
    -20, -21, -22, -23, -24, -25


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


MAP_FN = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint8,
                          ctypes.POINTER(ctypes.c_uint16))


class Request(ctypes.Structure):
    _fields_ = [('src', ctypes.c_char_p), ('src_len', ctypes.c_uint32),
                ('start_off', ctypes.c_uint32), ('mode', ctypes.c_uint8),
                ('start_style', ctypes.c_uint8), ('width', ctypes.c_uint8),
                ('lang', ctypes.c_uint8), ('ctrl_style', ctypes.c_uint8 * 3),
                ('pad', ctypes.c_uint8), ('map', MAP_FN), ('map_ctx', ctypes.c_void_p)]


class Plan(ctypes.Structure):
    _fields_ = [('width', ctypes.c_uint32), ('rows', ctypes.c_uint32),
                ('cache_count', ctypes.c_uint32), ('row_cells', ctypes.c_uint32 * MAX_ROWS),
                ('next_off', ctypes.c_uint32), ('next_style', ctypes.c_uint32),
                ('end_reached', ctypes.c_uint32), ('terminated', ctypes.c_uint32),
                ('cache_keys', ctypes.c_uint32 * SLOTS),
                ('cell_slots', (ctypes.c_uint8 * MAX_COLS) * MAX_ROWS)]


def build(tmpdir):
    so = os.path.join(tmpdir, 'gta_hud_page.so')
    cmd = [HOST_CC, '-std=c99', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
           '-ffreestanding', '-fno-builtin', '-nostdlib', '-I', RUNTIME,
           os.path.join(RUNTIME, 'gta_codec.c'), os.path.join(RUNTIME, 'gta_hud_page.c'),
           '-o', so]
    subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(so)
    lib.gta_hud_plan_page.restype = ctypes.c_int32
    lib.gta_hud_plan_page.argtypes = [ctypes.POINTER(Request), ctypes.POINTER(Plan)]
    lib.gta_hud_make_key.restype = ctypes.c_uint32
    lib.gta_hud_make_key.argtypes = [ctypes.c_uint32] * 3
    return lib, cmd


# synthetic mapper: printable ASCII 0x21..0x7D -> glyph id (byte - 0x20);
# '~' (0x7E) is deliberately unmapped; 0x7F and legacy bytes unmapped;
# byte 0x01 makes the mapper fail.
@MAP_FN
def synth_map(_ctx, byte, out):
    if byte == 0x01:
        return -1
    if 0x21 <= byte <= 0x7D:
        out[0] = byte - 0x20
        return 1
    return 0


def hangul(text):
    out = bytearray()
    for ch in text:
        i = ord(ch) - 0xAC00
        out += bytes([0x80 + (i >> 7), 0x80 + (i & 127)])
    return bytes(out)


def plan(lib, src, start=0, mode=MODE_PAIR, style=0, width=28, lang=0,
         ctrl=(KEEP, KEEP, KEEP), mapper=synth_map, src_len=None):
    req = Request()
    req.src = src
    req.src_len = len(src) if src_len is None else src_len
    req.start_off = start
    req.mode = mode
    req.start_style = style
    req.width = width
    req.lang = lang
    req.ctrl_style = (ctypes.c_uint8 * 3)(*ctrl)
    req.map = mapper
    req.map_ctx = None
    out = Plan()
    ctypes.memset(ctypes.byref(out), 0x5A, ctypes.sizeof(out))  # prove zeroing on error
    rc = lib.gta_hud_plan_page(ctypes.byref(req), ctypes.byref(out))
    return rc, out


def cells(p):
    """[(row, col, slot)] for every used cell in reading order."""
    out = []
    for r in range(MAX_ROWS):
        for c in range(p.row_cells[r]):
            out.append((r, c, p.cell_slots[r][c]))
    return out


def keys(p):
    """cache key per used cell (0 for blanks) in reading order."""
    return [0 if s == NO_SLOT else p.cache_keys[s] for _, _, s in cells(p)]


def kind_of(k):
    return k >> 28


def style_of(k):
    return (k >> 16) & 0xF


def glyph_of(k):
    return k & 0xFFFF


def used_cells(p):
    return sum(p.row_cells[r] for r in range(MAX_ROWS))


def plan_zeroed(p):
    return all(b == 0 for b in bytes(p))


def key(lib, kind, style, glyph):
    return lib.gta_hud_make_key(kind, style, glyph)


def G(lib, ch, style=0):
    return key(lib, KEY_GLYPH, style, ord(ch) - 0x20)


def H(lib, ch, style=0):
    return key(lib, KEY_HANGUL, style, 0x100 + ord(ch) - 0xAC00)


def matrix_consistent(p):
    """cells past row_cells are NO_SLOT, slots < cache_count, rows correct."""
    for r in range(MAX_ROWS):
        for c in range(MAX_COLS):
            s = p.cell_slots[r][c]
            if c >= p.row_cells[r] or c >= p.width:
                if s != NO_SLOT:
                    return False
            elif s != NO_SLOT and s >= p.cache_count:
                return False
    last = max([r + 1 for r in range(MAX_ROWS) if p.row_cells[r]] or [0])
    return p.rows == last and len(set(p.cache_keys[:p.cache_count])) == p.cache_count


def test_abi(lib):
    case('abi: plan compact (<= 512 B, 4-aligned, 47 keys kept)',
         ctypes.sizeof(Plan) <= 512 and ctypes.sizeof(Plan) % 4 == 0 and ctypes.sizeof(Plan) == 472)
    k = key(lib, KEY_HANGUL, 3, 0x100)
    case('abi: key layout kind<<28 | style<<16 | glyph', k == (2 << 28) | (3 << 16) | 0x100)


def test_mixed(lib):
    src = b'HP ' + hangul('체력') + b' 100\x00'
    rc, p = plan(lib, src)
    case('mixed: ok, single row of 9 cells', rc == 0 and p.rows == 1 and p.row_cells[0] == 9
         and matrix_consistent(p))
    ks = keys(p)
    case('mixed: cell keys ASCII/blank/Hangul/blank/ASCII',
         ks == [G(lib, 'H'), G(lib, 'P'), 0, H(lib, '체'), H(lib, '력'), 0,
                G(lib, '1'), G(lib, '0'), G(lib, '0')])
    case('mixed: spaces are NO_SLOT', p.cell_slots[0][2] == NO_SLOT and p.cell_slots[0][5] == NO_SLOT)
    case('mixed: "00" shares a slot; 6 uniques',
         p.cache_count == 6 and p.cell_slots[0][7] == p.cell_slots[0][8])
    case('mixed: end reached, terminated, next_off after NUL',
         p.end_reached == 1 and p.terminated == 1 and p.next_off == len(src))
    rc, p = plan(lib, src, mode=MODE_LEGACY)
    case('mixed: legacy mode treats high bytes as unmapped blanks',
         rc == 0 and keys(p)[3:7] == [0, 0, 0, 0] and p.row_cells[0] == 11)


def test_225_ids_across_pages(lib):
    syll = [chr(0xAC00 + i * 37) for i in range(225)]
    src = b' '.join(hangul(s) for s in syll) + b'\x00'
    off, style, pages, seen, ok = 0, 0, 0, [], True
    while True:
        rc, p = plan(lib, src, start=off, style=style)
        if rc != 0:
            break
        pages += 1
        ok = ok and p.cache_count <= SLOTS and matrix_consistent(p)
        seen += list(p.cache_keys[:p.cache_count])
        if p.end_reached:
            break
        assert p.next_off > off
        off, style = p.next_off, p.next_style
        if pages > 50:
            break
    expect = [H(lib, s) for s in syll]
    case('225: all ids planned once, in order, over %d pages' % pages,
         rc == 0 and ok and seen == expect and pages == 5)


def test_47_vs_48(lib):
    words47 = [hangul(chr(0xAC00 + i)) for i in range(47)]
    src = b' '.join(words47) + b'\x00'
    rc, p = plan(lib, src)
    case('cache: 47 uniques fit one page', rc == 0 and p.cache_count == 47 and p.end_reached == 1)
    src48 = b' '.join(words47 + [hangul(chr(0xAC00 + 47))]) + b'\x00'
    rc, p = plan(lib, src48)
    # 14 one-cell words + 14 spaces fill each 28-col row; row 3 holds 5 words,
    # 4 inner spaces and the blank before the deferred 48th word.
    case('cache: 48th unique ends the page before its word',
         rc == 0 and p.cache_count == 47 and p.end_reached == 0
         and p.next_off == len(src48) - 3 and used_cells(p) == 94
         and list(p.row_cells[:4]) == [28, 28, 28, 10] and matrix_consistent(p))
    rc, p2 = plan(lib, src48, start=p.next_off, style=p.next_style)
    case('cache: continuation page holds the 48th', rc == 0 and p2.cache_count == 1 and p2.end_reached == 1)
    src_dup = b' '.join(words47) + b' ' + hangul(chr(0xAC00)) * 5 + b'\x00'
    rc, p = plan(lib, src_dup)
    case('cache: word of already-cached keys adds nothing', rc == 0 and p.cache_count == 47 and p.end_reached == 1)
    # 47 uniques then a word crossing a style control: the control makes the
    # already-cached '가' a NEW key -> page ends before the word, next_style
    # is the style BEFORE the word (control rolled back with the word).
    src_ctl = b' '.join(words47) + b' ' + hangul('가') + b'@8' + hangul('가') + b'\x00'
    rc, p = plan(lib, src_ctl, ctrl=(KEEP, 5, KEEP))
    case('cache: styled duplicate in word crossing control needs a 48th key -> deferred whole',
         rc == 0 and p.cache_count == 47 and p.end_reached == 0
         and p.next_off == len(src_ctl) - 7 and p.next_style == 0)
    rc, q = plan(lib, src_ctl, start=p.next_off, style=p.next_style, ctrl=(KEEP, 5, KEEP))
    case('cache: continuation places both styles of the word',
         rc == 0 and q.cache_count == 2 and keys(q) == [H(lib, '가', 0), H(lib, '가', 5)]
         and q.next_style == 5)
    # 46 uniques, then a word '나@8나' where '나' is new: two fresh keys -> 48 -> deferred
    src46 = b' '.join(words47[:46]) + b' ' + hangul('나') + b'@8' + hangul('나') + b'\x00'
    rc, p = plan(lib, src46, ctrl=(KEEP, 5, KEEP))
    case('cache: 46 + two-style word (2 fresh) deferred, not partially cached',
         rc == 0 and p.cache_count == 46 and p.end_reached == 0 and p.next_off == len(src46) - 7)
    # 45 uniques + the same word fits exactly at 47
    src45 = b' '.join(words47[:45]) + b' ' + hangul('나') + b'@8' + hangul('나') + b'\x00'
    rc, p = plan(lib, src45, ctrl=(KEEP, 5, KEEP))
    case('cache: 45 + two-style word fits at exactly 47',
         rc == 0 and p.cache_count == 47 and p.end_reached == 1 and p.next_style == 5)


def test_aliasing(lib):
    s = hangul('가')
    src = b'@8' + s + b' @9' + s + b' A @1\x00'
    rc, p = plan(lib, src, ctrl=(KEEP, 1, 2), lang=7)
    ks = keys(p)
    case('alias: styled Hangul gets two keys', rc == 0 and ks[0] != ks[2]
         and style_of(ks[0]) == 1 and style_of(ks[2]) == 2)
    case('alias: icon key style-less with lang folded',
         ks[6] == key(lib, KEY_ICON, 0, (7 << 8) | 1) and kind_of(ks[6]) == KEY_ICON)
    case('alias: cache 4 uniques', p.cache_count == 4 and len(set(p.cache_keys[:4])) == 4)
    case('alias: kinds differ in top nibble',
         {kind_of(k) for k in p.cache_keys[:4]} == {KEY_GLYPH, KEY_HANGUL, KEY_ICON})

    @MAP_FN
    def map100(_c, b, out):
        out[0] = 0x100
        return 1
    rc, p = plan(lib, b'A' + s + b'\x00', mapper=map100)
    case('alias: glyph id 0x100 vs Hangul 0x100 distinct', rc == 0 and p.cache_count == 2)
    rc, p = plan(lib, b'@1 @2\x00', lang=1)
    rc2, q = plan(lib, b'@1 @2\x00', lang=2)
    case('alias: icons differ by lang and digit',
         rc == 0 and rc2 == 0 and p.cache_count == 2 and not set(p.cache_keys[:2]) & set(q.cache_keys[:2]))
    rc, p = plan(lib, b'@8@1@9@1\x00', ctrl=(KEEP, 1, 2))
    case('alias: icon ignores style (one key across controls)', rc == 0 and p.cache_count == 1
         and p.row_cells[0] == 2 and p.next_style == 2)


def test_word_boundary(lib):
    src = b'a' * 10 + b' ' + b'b' * 10 + b' ' + b'c' * 10 + b'\x00'
    rc, p = plan(lib, src, width=21)
    case('wrap: word moved whole to next row', rc == 0 and p.rows == 2
         and p.row_cells[0] == 21 and p.row_cells[1] == 10
         and keys(p)[21:] == [G(lib, 'c')] * 10 and matrix_consistent(p))
    case('wrap: trailing space of row 0 not emitted', used_cells(p) == 31)
    src = b' '.join([bytes([0x41 + i]) * 21 for i in range(9)]) + b'\x00'
    rc, p = plan(lib, src, width=21)
    case('wrap: page ends before 9th word, offset returned',
         rc == 0 and p.rows == 8 and p.end_reached == 0 and p.next_off == 8 * 22
         and used_cells(p) == 8 * 21 and p.cache_count == 8)
    rc, q = plan(lib, src, start=p.next_off, style=p.next_style, width=21)
    case('wrap: continuation renders 9th word', rc == 0 and q.rows == 1 and q.end_reached == 1)
    rc, p = plan(lib, b'   x  y\x00')
    case('wrap: leading spaces ignored', rc == 0 and keys(p) == [G(lib, 'x'), 0, 0, G(lib, 'y')])
    rc, p = plan(lib, hangul('가' * 28) + b' ' + hangul('나' * 28) + b'\x00')
    case('wrap: exact-fit 28 cells then next row', rc == 0 and p.row_cells[0] == 28 and p.row_cells[1] == 28)
    # style control inside a word: NOT a boundary; cells adjacent, style switches
    rc, p = plan(lib, b'ab@8cd\x00', ctrl=(KEEP, 5, KEEP))
    case('wrap: control inside word keeps cells adjacent, style switches',
         rc == 0 and p.row_cells[0] == 4
         and keys(p) == [G(lib, 'a'), G(lib, 'b'), G(lib, 'c', 5), G(lib, 'd', 5)])
    # regression: 20 + control + 2 = 22 cells with no whitespace on width 21
    rc, p = plan(lib, b'A' * 20 + b'@8' + b'B' * 2 + b'\x00', width=21, ctrl=(KEEP, 5, KEEP))
    case('wrap: control does not split an unbreakable 22-cell word',
         rc == ERR_UNBREAKABLE and plan_zeroed(p))
    rc, p = plan(lib, b'A' * 20 + b'@8' + b'B' + b'\x00', width=21, ctrl=(KEEP, 5, KEEP))
    case('wrap: 20 + control + 1 = 21 cells fits exactly', rc == 0 and p.row_cells[0] == 21
         and keys(p)[-1] == G(lib, 'B', 5))
    # near end of line: 'xxxx yy@8yy' on width 21 with 4 + 1 + 4 = 9 fits; on a
    # row with 18 used, the 4-cell two-style word must wrap whole.
    src = b'x' * 18 + b' ' + b'yy@8yy\x00'
    rc, p = plan(lib, src, width=21, ctrl=(KEEP, 5, KEEP))
    case('wrap: two-style word near row end wraps whole',
         rc == 0 and p.row_cells[0] == 19 and p.row_cells[1] == 4
         and keys(p)[19:] == [G(lib, 'y'), G(lib, 'y'), G(lib, 'y', 5), G(lib, 'y', 5)])
    src = b'x' * 17 + b' ' + b'y@8yy\x00'
    rc, p = plan(lib, src, width=21, ctrl=(KEEP, 5, KEEP))
    case('wrap: two-style word ending exactly at last column stays on the row',
         rc == 0 and p.rows == 1 and p.row_cells[0] == 21)
    # controls only before a word: consumed with it and rolled back when deferred
    src = b' '.join([b'w' * 21] * 8) + b' @9' + b'z' + b'\x00'
    rc, p = plan(lib, src, width=21, ctrl=(KEEP, KEEP, 9))
    case('wrap: deferred word keeps its leading control (offset at "@9", style rolled back)',
         rc == 0 and p.end_reached == 0 and p.next_off == 8 * 22 and p.next_style == 0)
    rc, q = plan(lib, src, start=p.next_off, style=p.next_style, width=21, ctrl=(KEEP, KEEP, 9))
    case('wrap: continuation applies that control', rc == 0 and keys(q) == [G(lib, 'z', 9)])


def test_style_cursor(lib):
    src = b'@9' + b'x' * 28 + b' ' + b'y' * 28 + b'\x00'
    rc, p = plan(lib, src, style=2, ctrl=(KEEP, KEEP, 6))
    case('style: control before first word applied', rc == 0 and style_of(keys(p)[0]) == 6)
    case('style: next_style is style in force at next_off', p.next_style == 6 and p.end_reached == 1)
    src = b'@8' + b' '.join([b'w' * 28] * 9) + b'\x00'
    rc, p = plan(lib, src, ctrl=(KEEP, 3, KEEP))
    case('style: continued style at page break', rc == 0 and p.end_reached == 0
         and p.next_style == 3 and p.next_off == 2 + 8 * 29)
    rc, q = plan(lib, src, start=p.next_off, style=p.next_style, ctrl=(KEEP, 3, KEEP))
    case('style: continuation uses carried style', rc == 0 and style_of(keys(q)[0]) == 3)
    rc, p = plan(lib, b'@8a@0b\x00', ctrl=(0, 4, KEEP))
    case('style: @0 resets when declared', rc == 0 and [style_of(k) for k in keys(p)] == [4, 0])
    rc, p = plan(lib, b'@8a\x00', style=7)
    case('style: KEEP leaves style', rc == 0 and style_of(keys(p)[0]) == 7 and p.next_style == 7)
    rc, p = plan(lib, b'a@9\x00', ctrl=(KEEP, KEEP, 9))
    case('style: trailing control updates next_style', rc == 0 and p.next_style == 9 and p.terminated == 1)
    rc, p = plan(lib, b'a@9', src_len=3, ctrl=(KEEP, KEEP, 9))
    case('style: trailing control at bound updates next_style', rc == 0 and p.next_style == 9
         and p.end_reached == 1 and p.terminated == 0 and p.next_off == 3)


def test_lf_cr(lib):
    rc, p = plan(lib, b'ab\ncd\r\ne\x00')
    case('lf: hard break, cr skipped', rc == 0 and p.rows == 3
         and list(p.row_cells[:3]) == [2, 2, 1] and matrix_consistent(p))
    rc, p = plan(lib, b'\n' * 7 + b'z' + b'\n' + b'q\x00')
    case('lf: 8th LF exhausts rows; next word ends page', rc == 0 and p.rows == 8
         and p.end_reached == 0 and p.next_off == 9)
    rc, p = plan(lib, b'a \nb\x00')
    case('lf: space before LF is emitted, row restarts at col 0',
         rc == 0 and cells(p) == [(0, 0, 0), (0, 1, NO_SLOT), (1, 0, 1)])
    rc, p = plan(lib, b'x' + b'\n' * 40 + b'\x00')
    case('lf: many LFs do not overflow rows', rc == 0 and p.rows == 1 and p.end_reached == 1)
    rc, p = plan(lib, b'a\rb\x00')
    case('cr: inside a word is skipped, cells adjacent', rc == 0 and p.row_cells[0] == 2)


def test_empty_and_controls(lib):
    rc, p = plan(lib, b'\x00')
    case('empty: NUL only', rc == 0 and p.rows == 0 and used_cells(p) == 0 and p.cache_count == 0
         and p.end_reached == 1 and p.terminated == 1 and p.next_off == 1)
    rc, p = plan(lib, b'')
    case('empty: zero-length bound', rc == 0 and p.end_reached == 1 and p.terminated == 0 and p.next_off == 0)
    rc, p = plan(lib, b'@8@9@0\x00', ctrl=(1, 2, 3))
    case('control-only: no cells, last style returned', rc == 0 and used_cells(p) == 0
         and p.next_style == 1 and p.end_reached == 1)
    rc, p = plan(lib, b'abc', src_len=3)
    case('bound: no NUL ends at bound', rc == 0 and p.end_reached == 1 and p.terminated == 0
         and p.next_off == 3 and used_cells(p) == 3)
    rc, p = plan(lib, b'abc\x00', start=4)
    case('start: start_off == src_len is an empty page', rc == 0 and p.end_reached == 1 and used_cells(p) == 0)
    rc, p = plan(lib, b'\x00')
    case('empty: matrix all NO_SLOT', all(p.cell_slots[r][c] == NO_SLOT
                                          for r in range(MAX_ROWS) for c in range(MAX_COLS)))


def test_errors(lib):
    rc, p = plan(lib, b'a' + bytes([0x81]) + b'\x00', src_len=2)
    case('err: truncated pair passes codec code, plan zeroed', rc == ERR_TRUNCATED and plan_zeroed(p))
    rc, p = plan(lib, bytes([0xE0, 0x80, 0x00]))
    case('err: bad lead', rc == ERR_BAD_LEAD and plan_zeroed(p))
    rc, p = plan(lib, b'a\x00', mode=2)
    case('err: bad mode', rc == ERR_MODE and plan_zeroed(p))
    rc, p = plan(lib, b'a\x00', width=24)
    case('err: width not 21/25/28', rc == ERR_WIDTH and plan_zeroed(p))
    rc, p = plan(lib, b'a\x00', style=16)
    case('err: start_style > 15', rc == ERR_STYLE and plan_zeroed(p))
    rc, p = plan(lib, b'a\x00', ctrl=(KEEP, 16, KEEP))
    case('err: ctrl_style > 15 (not KEEP)', rc == ERR_STYLE)
    rc, p = plan(lib, b'a\x00', start=3)
    case('err: start_off past bound', rc == ERR_START)
    rc, p = plan(lib, b'a' * 22 + b'\x00', width=21)
    case('err: unbreakable word at 22 cells on width 21', rc == ERR_UNBREAKABLE and plan_zeroed(p))
    rc, p = plan(lib, b'ok ' + hangul('가' * 29) + b'\x00')
    case('err: unbreakable Hangul word (29 cells) even after a fitting word',
         rc == ERR_UNBREAKABLE and plan_zeroed(p))
    rc, p = plan(lib, b'a' * 28 + b'\x00')
    case('err: 28 cells at width 28 is not unbreakable', rc == 0 and p.row_cells[0] == 28)
    rc, p = plan(lib, b'a\x01b\x00')
    case('err: mapper failure', rc == ERR_MAPPER and plan_zeroed(p))
    rc, p = plan(lib, b'a~b\x00')
    case('unmapped: "~" becomes a blank spacing cell in the word',
         rc == 0 and keys(p) == [G(lib, 'a'), 0, G(lib, 'b')] and p.cache_count == 2)
    req = Request()
    out = Plan()
    rc = lib.gta_hud_plan_page(None, ctypes.byref(out))
    case('err: NULL request', rc == ERR_ARG)
    rc = lib.gta_hud_plan_page(ctypes.byref(req), None)
    case('err: NULL plan', rc == ERR_ARG)
    rc, p = plan(lib, b'a\x00', mapper=ctypes.cast(None, MAP_FN))
    case('err: NULL mapper', rc == ERR_ARG)


def test_max_bounds(lib):
    letters = bytes(0x21 + i for i in range(47))
    rows = [bytes(letters[(r * 28 + i) % 47] for i in range(28)) for r in range(8)]
    src = b'\n'.join(rows) + b' more\x00'
    rc, p = plan(lib, src)
    case('bounds: 224 cells, 47 keys, 8 rows all full', rc == 0 and used_cells(p) == 224
         and p.cache_count == 47 and all(p.row_cells[i] == 28 for i in range(8))
         and p.end_reached == 0 and p.next_off == len(src) - 5 and matrix_consistent(p))
    case('bounds: every slot < 47 and each cell key matches its source letter',
         all(s < 47 for _, _, s in cells(p))
         and keys(p) == [G(lib, chr(b)) for r in rows for b in r])
    src = b'\n'.join(rows[:7]) + b'\n' + letters[:27] + b' ' + bytes([0x7D]) + b'\x00'
    rc, p = plan(lib, src)
    case('bounds: 48th unique that would fit the row ends page before it',
         rc == 0 and p.cache_count == 47 and p.end_reached == 0 and p.next_off == len(src) - 2
         and p.row_cells[7] == 28 and p.cell_slots[7][27] == NO_SLOT)
    pre = b' '.join(bytes([0x21 + i]) for i in range(20))
    word = bytes(0x21 + 20 + i for i in range(28))
    rc, p = plan(lib, pre + b' ' + word + b'\x00')
    case('bounds: word pushing to 48 ends page before it',
         rc == 0 and p.cache_count == 20 and p.next_off == len(pre) + 1)
    rc, q = plan(lib, pre + b' ' + word + b'\x00', start=p.next_off)
    case('bounds: continuation places 28-unique word', rc == 0 and q.cache_count == 28 and q.end_reached == 1)
    # width 21 / 25: columns beyond width never written
    for w in (21, 25):
        rc, p = plan(lib, b'\n'.join([b'q' * w] * 8) + b'\x00', width=w)
        case('bounds: width %d full page leaves cols >= width untouched' % w,
             rc == 0 and used_cells(p) == 8 * w and p.width == w and matrix_consistent(p))


def main():
    if not os.path.exists(HOST_CC):
        print('host compiler %s missing' % HOST_CC)
        return 1
    tmp = tempfile.mkdtemp(prefix='gta_hud_page_')
    try:
        lib, cmd = build(tmp)
        print('compiled: ' + ' '.join(cmd))
        for fn in (test_abi, test_mixed, test_225_ids_across_pages, test_47_vs_48,
                   test_aliasing, test_word_boundary, test_style_cursor, test_lf_cr,
                   test_empty_and_controls, test_errors, test_max_bounds):
            print(fn.__name__)
            fn(lib)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
