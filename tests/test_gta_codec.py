"""Cross-check of the GTA Advance shared Korean codec: C (via host gcc +
ctypes) against the Python oracle.

Covers all 11172 syllables and ASCII in both directions, every lead/trail
boundary byte, embedded NUL, exact-fit / one-over append atomicity, controls
at the bound, zero-width control runs that must not stall the scan, and
word-wrap decisions under one shared width table. The compiled object lives
in a temporary directory, never in the repo. This exercises the algorithmic
core only: nothing here is a ROM hook or a pagination replacement.

Run: python3 tests/test_gta_codec.py
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_codec as gc  # noqa: E402

RUNTIME = os.path.join(ROOT, 'hanpatch', 'platforms', 'gba', 'runtime')
HOST_CC = os.environ.get('CC', '/usr/bin/gcc')
ARM_CC = '/mnt/ssd256/projects/gta-advance-kr/work/toolchain/root/usr/bin/arm-none-eabi-gcc'
ARM_B = '/mnt/ssd256/projects/gta-advance-kr/work/toolchain/bin/'

PASS, FAIL, SKIP = [], [], []


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def code_of(fn, *args):
    try:
        fn(*args)
    except gc.GtaCodecError as e:
        return e.code
    return 0


# --- C side -----------------------------------------------------------------

class CToken(ctypes.Structure):
    _fields_ = [('kind', ctypes.c_uint8), ('consumed', ctypes.c_uint8), ('glyph', ctypes.c_uint16)]


class CLineScan(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in
                ('break_off', 'next_off', 'width', 'tokens', 'end_reached', 'terminated')]


WIDTH_FN = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint16)


class CCodec:
    def __init__(self, tmpdir):
        so = os.path.join(tmpdir, 'gta_codec.so')
        cmd = [HOST_CC, '-std=c99', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
               '-ffreestanding', '-fno-builtin', '-nostdlib',
               '-I', RUNTIME, os.path.join(RUNTIME, 'gta_codec.c'), '-o', so]
        subprocess.run(cmd, check=True)
        self.cmd = cmd
        lib = ctypes.CDLL(so)
        lib.gta_decode_token.restype = ctypes.c_int32
        lib.gta_decode_token.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint8,
                                         ctypes.POINTER(CToken)]
        lib.gta_encode_hangul.restype = ctypes.c_int32
        lib.gta_encode_hangul.argtypes = [ctypes.c_uint32, ctypes.c_char_p]
        lib.gta_append_token.restype = ctypes.c_int32
        lib.gta_append_token.argtypes = [ctypes.c_char_p, ctypes.c_uint32,
                                         ctypes.POINTER(ctypes.c_uint32),
                                         ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint8]
        lib.gta_scan_line.restype = ctypes.c_int32
        lib.gta_scan_line.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint8,
                                      ctypes.c_uint32, WIDTH_FN, ctypes.c_void_p,
                                      ctypes.POINTER(CLineScan)]
        self.lib = lib

    def decode(self, src, off, bound, mode):
        """Mirror gc.decode_token: pass only src[off:bound] so an over-read
        would touch bytes ctypes never handed over."""
        buf = ctypes.create_string_buffer(bytes(src[off:bound]), max(bound - off, 1))
        tok = CToken()
        rc = self.lib.gta_decode_token(buf, bound - off, mode, ctypes.byref(tok))
        if rc < 0:
            return rc, None
        return 0, gc.Token(tok.kind, tok.glyph, tok.consumed)

    def encode_hangul(self, cp):
        out = ctypes.create_string_buffer(2)
        rc = self.lib.gta_encode_hangul(cp, out)
        return rc, out.raw

    def append(self, dst, dst_cap, src, off, bound, mode):
        """dst is a bytearray with len == fill level. Returns (rc, new_dst)."""
        size = max(dst_cap, len(dst), 1)
        buf = ctypes.create_string_buffer(bytes(dst) + b'\xEE' * (size - len(dst)), size)
        n = ctypes.c_uint32(len(dst))
        sbuf = ctypes.create_string_buffer(bytes(src[off:bound]), max(bound - off, 1))
        rc = self.lib.gta_append_token(buf, dst_cap, ctypes.byref(n), sbuf, bound - off, mode)
        return rc, bytearray(buf.raw[:n.value]), buf.raw[:dst_cap]

    def scan(self, src, off, bound, mode, max_width, width):
        calls = []

        def cb(_ctx, glyph):
            calls.append(glyph)
            return width(glyph)
        sbuf = ctypes.create_string_buffer(bytes(src[off:bound]), max(bound - off, 1))
        out = CLineScan()
        rc = self.lib.gta_scan_line(sbuf, bound - off, mode, max_width, WIDTH_FN(cb), None,
                                    ctypes.byref(out))
        if rc < 0:
            return rc, None, calls
        return 0, gc.LineScan(out.break_off + off, out.next_off + off, out.width, out.tokens,
                              out.end_reached, out.terminated), calls


def both_decode(c, src, off, bound, mode):
    prc, ptok = 0, None
    try:
        ptok = gc.decode_token(src, off, bound, mode)
    except gc.GtaCodecError as e:
        prc = e.code
    crc, ctok = c.decode(src, off, bound, mode)
    return (prc, ptok), (crc, ctok)


def both_scan(c, src, mode, max_width, width, off=0, bound=None):
    bound = len(src) if bound is None else bound
    prc, pls = 0, None
    try:
        pls = gc.scan_line(src, off, bound, mode, max_width, width)
    except gc.GtaCodecError as e:
        prc = e.code
    crc, cls, calls = c.scan(src, off, bound, mode, max_width, width)
    return (prc, pls), (crc, cls), calls


# --- tests ------------------------------------------------------------------

def test_abi(c):
    case('abi: gta_token is 4 bytes, align 2',
         ctypes.sizeof(CToken) == 4 and ctypes.alignment(CToken) == 2)
    case('abi: gta_line_scan is 24 bytes, align 4',
         ctypes.sizeof(CLineScan) == 24 and ctypes.alignment(CLineScan) == 4)
    case('abi: NULL src -> ERR_ARG',
         c.lib.gta_decode_token(None, 1, gc.MODE_KOREAN_PAIR, ctypes.byref(CToken())) == gc.ERR_ARG)
    case('abi: unknown mode -> ERR_MODE both sides',
         c.decode(b'A', 0, 1, 7)[0] == gc.ERR_MODE and code_of(gc.decode_token, b'A', 0, 1, 7) == gc.ERR_MODE)


def test_hangul_roundtrip(c):
    mism = 0
    glyph_mism = 0
    seen = set()
    for cp in range(0xAC00, 0xD7A4):
        py = gc.encode_hangul(cp)
        rc, cb = c.encode_hangul(cp)
        if rc != 2 or cb != py:
            mism += 1
        seen.add(py)
        (prc, ptok), (crc, ctok) = both_decode(c, py, 0, 2, gc.MODE_KOREAN_PAIR)
        want = gc.Token(gc.KIND_HANGUL, 0x100 + cp - 0xAC00, 2)
        if prc or crc or ptok != want or ctok != want:
            glyph_mism += 1
    case('hangul: all 11172 encodings identical C/Python', mism == 0)
    case('hangul: all 11172 pairs are distinct', len(seen) == 11172)
    case('hangul: all 11172 decode to 0x100+index on both sides', glyph_mism == 0)
    case('hangul: lead range is exactly 0x80..0xD7',
         gc.encode_hangul(0xAC00)[0] == 0x80 and gc.encode_hangul(0xD7A3) == b'\xD7\xA3')
    case('hangul: encode out of range refused both sides',
         code_of(gc.encode_hangul, 0xABFF) == gc.ERR_RANGE and c.encode_hangul(0xD7A4)[0] == gc.ERR_RANGE
         and c.encode_hangul(0x41)[0] == gc.ERR_RANGE)
    text = '한글 테스트 GTA@8@9%s@x'
    enc = gc.encode_text(text, row_id='r1')
    case('hangul: encode_text roundtrips through decode_text', gc.decode_text(enc) == text)
    case('hangul: encode_text terminates with NUL', enc[-1] == 0)
    try:
        gc.encode_text('한\u00e9글\u3042\u0000', row_id='row-7')
        case('hangul: unsupported codepoints reported', False)
    except gc.UnsupportedText as e:
        case('hangul: unsupported codepoints all reported with row id',
             e.row_id == 'row-7' and e.codepoints == [0xE9, 0x3042, 0x0])
    try:
        gc.encode_text('\u3131', 1)
        norm_ok = False
    except gc.UnsupportedText:
        norm_ok = True
    case('hangul: jamo U+3131 refused, not folded', norm_ok)


def test_ascii(c):
    bad = 0
    for b in range(0x01, 0x80):
        for mode in (gc.MODE_LEGACY_BYTE, gc.MODE_KOREAN_PAIR):
            (prc, ptok), (crc, ctok) = both_decode(c, bytes([b, 0x41]), 0, 2, mode)
            want = gc.Token(gc.KIND_ASCII, b, 1)
            if prc or crc or ptok != want or ctok != want:
                bad += 1
    case('ascii: 0x01..0x7F decode to themselves in both modes, both sides', bad == 0)
    for mode in (gc.MODE_LEGACY_BYTE, gc.MODE_KOREAN_PAIR):
        (prc, ptok), (crc, ctok) = both_decode(c, b'\x00A', 0, 2, mode)
        case('ascii: NUL is KIND_END consumed 1 (mode %d)' % mode,
             ptok == ctok == gc.Token(gc.KIND_END, 0, 1))
    bad = 0
    for b in range(0x80, 0x100):
        (prc, ptok), (crc, ctok) = both_decode(c, bytes([b]), 0, 1, gc.MODE_LEGACY_BYTE)
        if ptok != ctok or ptok != gc.Token(gc.KIND_LEGACY, b, 1):
            bad += 1
    case('legacy: 0x80..0xFF single byte glyphs, no pairing', bad == 0)
    case('legacy: 0x80 0x80 is two legacy tokens, not a syllable',
         [t.kind for t in gc.decode_tokens(b'\x80\x80\x00', gc.MODE_LEGACY_BYTE)] ==
         [gc.KIND_LEGACY, gc.KIND_LEGACY, gc.KIND_END])
    case('ascii: percent stays literal',
         gc.decode_token(b'%d', 0, 2, gc.MODE_KOREAN_PAIR) == gc.Token(gc.KIND_ASCII, 0x25, 1))


def test_pair_boundaries(c):
    mism = []
    for lead in range(0x80, 0x100):
        for trail in (0x00, 0x1F, 0x20, 0x7F, 0x80, 0x81, 0xA3, 0xA4, 0xFE, 0xFF):
            src = bytes([lead, trail])
            p, cc = both_decode(c, src, 0, 2, gc.MODE_KOREAN_PAIR)
            if p != cc:
                mism.append((lead, trail, p, cc))
                continue
            rc, tok = p
            idx = ((lead - 0x80) << 7) | (trail - 0x80)
            if lead > 0xD7:
                want = gc.ERR_BAD_LEAD
            elif trail < 0x80:
                want = gc.ERR_BAD_TRAIL
            elif idx >= 11172:
                want = gc.ERR_RANGE
            else:
                want = 0
            if rc != want:
                mism.append((lead, trail, rc, want))
    case('pairs: every lead x boundary trail agrees and matches the spec', not mism)
    full = 0
    for trail in range(0x80, 0x100):
        p, cc = both_decode(c, bytes([0xD7, trail]), 0, 2, gc.MODE_KOREAN_PAIR)
        if p != cc or (p[0] == 0) != (trail <= 0xA3):
            full += 1
    case('pairs: last lead 0xD7 accepts trail 0x80..0xA3 only', full == 0)
    p, cc = both_decode(c, b'\xD8\x80', 0, 2, gc.MODE_KOREAN_PAIR)
    case('pairs: lead 0xD8 is BAD_LEAD, not RANGE', p[0] == cc[0] == gc.ERR_BAD_LEAD)
    p, cc = both_decode(c, b'\x80\x00', 0, 2, gc.MODE_KOREAN_PAIR)
    case('pairs: embedded NUL as trail is BAD_TRAIL (no terminator swallowing)',
         p[0] == cc[0] == gc.ERR_BAD_TRAIL)
    p, cc = both_decode(c, b'\x80\x80', 0, 1, gc.MODE_KOREAN_PAIR)
    case('pairs: lead at bound is TRUNCATED, trail byte beyond bound never read',
         p[0] == cc[0] == gc.ERR_TRUNCATED)
    p, cc = both_decode(c, b'', 0, 0, gc.MODE_KOREAN_PAIR)
    case('pairs: empty bound is TRUNCATED', p[0] == cc[0] == gc.ERR_TRUNCATED)
    src = bytes([0xD7, 0xA3, 0x80, 0x80])
    p, cc = both_decode(c, src, 2, 4, gc.MODE_KOREAN_PAIR)
    case('pairs: decoding at a byte offset uses the offset only',
         p == cc and p[1] == gc.Token(gc.KIND_HANGUL, 0x100, 2))


def test_controls(c):
    for s in (b'@0', b'@8', b'@9'):
        for mode in (gc.MODE_LEGACY_BYTE, gc.MODE_KOREAN_PAIR):
            p, cc = both_decode(c, s, 0, 2, mode)
            case('controls: %s atomic control mode %d' % (s.decode(), mode),
                 p == cc and p[1] == gc.Token(gc.KIND_CONTROL, s[1], 2))
    for s in (b'@1', b'@@', b'@ ', b'@\x00', b'@\x80'):
        p, cc = both_decode(c, s, 0, 2, gc.MODE_KOREAN_PAIR)
        case('controls: %r is literal @' % s, p == cc and p[1] == gc.Token(gc.KIND_ASCII, 0x40, 1))
    p, cc = both_decode(c, b'@8', 0, 1, gc.MODE_KOREAN_PAIR)
    case('controls: @ at bound is literal @ consumed 1, second byte never read',
         p == cc and p[1] == gc.Token(gc.KIND_ASCII, 0x40, 1))
    toks = gc.decode_tokens(b'@8\x00', gc.MODE_KOREAN_PAIR)
    case('controls: @8 then NUL decodes as control, end', [t.kind for t in toks] == [gc.KIND_CONTROL, gc.KIND_END])
    case('controls: @ followed by NUL yields literal @ then end',
         [t.kind for t in gc.decode_tokens(b'@\x00', gc.MODE_KOREAN_PAIR)] == [gc.KIND_ASCII, gc.KIND_END])


def test_append(c):
    han = gc.encode_hangul(0xAC00)

    def both(dst, cap, src, off, bound, mode=gc.MODE_KOREAN_PAIR):
        pd = bytearray(dst)
        prc = code_of(gc.append_token, pd, cap, src, off, bound, mode)
        crc, cd, craw = c.append(bytearray(dst), cap, src, off, bound, mode)
        return prc, pd, crc, cd, craw

    prc, pd, crc, cd, craw = both(b'ab', 4, han, 0, 2)
    case('append: exact fit pair (2 + 2 = 4) written both sides',
         prc == 0 and crc == 2 and pd == cd == bytearray(b'ab' + han))
    prc, pd, crc, cd, craw = both(b'abc', 4, han, 0, 2)
    case('append: one byte over -> OVERFLOW, dst untouched both sides',
         prc == crc == gc.ERR_OVERFLOW and pd == cd == bytearray(b'abc') and craw[3:] == b'\xEE')
    prc, pd, crc, cd, craw = both(b'abc', 4, b'@8', 0, 2)
    case('append: control needs 2 bytes, one free -> OVERFLOW atomic',
         prc == crc == gc.ERR_OVERFLOW and cd == bytearray(b'abc'))
    prc, pd, crc, cd, craw = both(b'abc', 4, b'@x', 0, 2)
    case('append: literal @ needs 1, fits', prc == 0 and crc == 1 and pd == cd == bytearray(b'abc@'))
    prc, pd, crc, cd, craw = both(b'abc', 4, b'\x00', 0, 1)
    case('append: terminator fits in last byte', crc == 1 and pd == cd == bytearray(b'abc\x00'))
    prc, pd, crc, cd, craw = both(b'abcd', 4, b'\x00', 0, 1)
    case('append: terminator at full cap -> OVERFLOW', prc == crc == gc.ERR_OVERFLOW)
    prc, pd, crc, cd, craw = both(b'', 0, b'A', 0, 1)
    case('append: zero cap -> OVERFLOW', prc == crc == gc.ERR_OVERFLOW)
    prc, pd, crc, cd, craw = both(b'', 40, han[:1], 0, 1)
    case('append: truncated source pair -> TRUNCATED, nothing written',
         prc == crc == gc.ERR_TRUNCATED and cd == bytearray())
    prc, pd, crc, cd, craw = both(b'', 40, b'\xF0\x80', 0, 2)
    case('append: bad lead -> BAD_LEAD, nothing written', prc == crc == gc.ERR_BAD_LEAD and not cd)
    prc, pd, crc, cd, craw = both(b'', 40, b'\xF0\x80', 0, 2, gc.MODE_LEGACY_BYTE)
    case('append: same bytes in LEGACY mode append one byte', crc == 1 and cd == bytearray(b'\xF0'))
    case('append: dst_len > cap -> ERR_ARG', both(b'abcde', 4, b'A', 0, 1)[2] == gc.ERR_ARG)
    # fill a 40-byte line buffer whole-token; the 41st byte never lands
    text = gc.encode_text('가' * 19 + 'ab', terminate=False)  # 38 + 2 = 40 bytes
    dst = bytearray()
    cdst = bytearray()
    off = 0
    ok = True
    while off < len(text):
        n = gc.append_token(dst, 40, text, off, len(text), gc.MODE_KOREAN_PAIR)
        crc, cdst, _ = c.append(cdst, 40, text, off, len(text), gc.MODE_KOREAN_PAIR)
        ok = ok and crc == n
        off += n
    case('append: 40-byte buffer filled exactly, C/Python identical', ok and dst == cdst == bytearray(text))
    prc, pd, crc, cd, craw = both(bytes(dst), 40, han, 0, 2)
    case('append: full 40-byte buffer refuses the next pair', prc == crc == gc.ERR_OVERFLOW)


# One shared width table: ASCII widths vary, syllables are 8px, space 3px.
def make_width(table=None):
    table = table or {}

    def width(glyph):
        if glyph in table:
            return table[glyph]
        if glyph >= 0x100:
            return 8
        if glyph == 0x20:
            return 3
        return 6
    return width


def test_scan(c):
    W = make_width()
    K = gc.MODE_KOREAN_PAIR

    def check(name, src, max_width, want, width=W, mode=K, off=0, bound=None):
        p, cc, calls = both_scan(c, src, mode, max_width, width, off, bound)
        ok = p == cc and (p[1] == want if isinstance(want, gc.LineScan) else p[0] == want)
        if not ok:
            name += '  py=%r c=%r' % (p, cc)
        case('scan: ' + name, ok)
        return calls

    check('empty bound ends immediately', b'', 100, gc.LineScan(0, 0, 0, 0, 1, 0))
    check('NUL only terminates', b'\x00', 100, gc.LineScan(0, 1, 0, 0, 1, 1))
    check('fits whole line, terminated', b'ab cd\x00', 100, gc.LineScan(5, 6, 27, 5, 1, 1))
    check('fits whole line, bound without NUL', b'ab cd', 100, gc.LineScan(5, 5, 27, 5, 1, 0))
    # ab=12 sp=3 cd=12 -> 27; max 26 breaks at the space
    check('break at space, space consumed and unmeasured', b'ab cd\x00', 26, gc.LineScan(2, 3, 12, 2, 0, 0))
    check('break exactly when next glyph is one px over', b'ab cd\x00', 26 - 6, gc.LineScan(2, 3, 12, 2, 0, 0))
    check('exact fit does not break', b'ab cd\x00', 27, gc.LineScan(5, 6, 27, 5, 1, 1))
    check('first word too long -> UNBREAKABLE', b'abcdef\x00', 30, gc.ERR_UNBREAKABLE)
    check('first word too long even with later space', b'abcdef gh\x00', 30, gc.ERR_UNBREAKABLE)
    check('space run consumed whole, width excludes it', b'ab   cd\x00', 20, gc.LineScan(2, 5, 12, 2, 0, 0))
    check('space that itself overflows breaks there', b'ab cd\x00', 13, gc.LineScan(2, 3, 12, 2, 0, 0))
    check('leading space overflow yields empty line with progress', b' abc\x00', 2, gc.LineScan(0, 1, 0, 0, 0, 0))
    han = gc.encode_text('가나 다라', terminate=True)
    # 16 + 3 + 16 = 35
    check('hangul pairs never split: break at space', han, 34, gc.LineScan(4, 5, 16, 2, 0, 0))
    check('hangul pairs never split: 3 syllables would be 24 > 20', gc.encode_text('가나다'), 20, gc.ERR_UNBREAKABLE)
    check('hangul whole line fits', han, 35, gc.LineScan(9, 10, 35, 5, 1, 1))
    check('offsets are absolute from off', b'xx ' + han, 35, gc.LineScan(12, 13, 35, 5, 1, 1), off=3)
    check('bound stops scan even mid-text', han, 100, gc.LineScan(4, 4, 16, 2, 1, 0), bound=4)
    check('bound inside a pair -> TRUNCATED', han, 100, gc.ERR_TRUNCATED, bound=3)
    check('truncated pair reported not silently split', b'ab \x80', 100, gc.ERR_TRUNCATED)
    check('bad lead surfaces', b'ab \xF0\x80', 100, gc.ERR_BAD_LEAD)
    check('legacy mode treats high bytes as 6px glyphs', b'\x80\x80 \x81\x00', 100,
          gc.LineScan(4, 5, 21, 4, 1, 1), mode=gc.MODE_LEGACY_BYTE)
    check('unknown mode -> ERR_MODE', b'ab', 100, gc.ERR_MODE, mode=9)
    # controls
    calls = check('controls are zero width and counted as tokens', b'@8ab@9\x00', 100, gc.LineScan(6, 7, 12, 4, 1, 1))
    case('scan: width callback never sees controls or END',
         calls == [0x61, 0x62])
    check('run of controls at max width cannot stall', b'ab' + b'@8' * 50 + b'\x00', 12,
          gc.LineScan(102, 103, 12, 52, 1, 1))
    check('controls before an overflowing glyph break at the earlier space', b'ab @8@9cd\x00', 20,
          gc.LineScan(2, 3, 12, 2, 0, 0))
    check('control between spaces splits the run at the second space', b'ab @8 cd\x00', 20,
          gc.LineScan(5, 6, 15, 4, 0, 0))
    check('control attached to first word does not make it breakable', b'@8abcdef\x00', 30, gc.ERR_UNBREAKABLE)
    check('literal @ is 6px', b'@x\x00', 12, gc.LineScan(2, 3, 12, 2, 1, 1))
    check('literal @ at 11px overflows', b'@x\x00', 11, gc.ERR_UNBREAKABLE)
    check('control token straddling bound: @ literal, digit unread', b'ab@8', 100, gc.LineScan(3, 3, 18, 3, 1, 0), bound=3)
    check('zero max width with only controls ends cleanly', b'@0@8@9\x00', 0, gc.LineScan(6, 7, 0, 3, 1, 1))
    # width callback failure
    bad = make_width({0x62: -1})
    check('negative width -> ERR_WIDTH', b'ab\x00', 100, gc.ERR_WIDTH, width=bad)
    # same metrics, both sides, on a realistic wrap of a longer sentence
    sentence = gc.encode_text('이 게임은 리버티 시티를 배경으로 한다 @8다음 줄@9 끝')
    plines = gc.wrap_lines(sentence, K, 40, W)
    off, clines, rc = 0, [], 0
    while True:
        rc, ls, _ = c.scan(sentence, off, len(sentence), K, 40, W)
        if rc < 0:
            break
        clines.append(ls)
        if ls.end_reached:
            break
        off = ls.next_off
    case('scan: multi-line wrap identical C/Python', rc == 0 and plines == clines)
    case('scan: wrapped lines each measure <= 40 and cover the text',
         all(l.width <= 40 for l in plines) and plines[-1].terminated == 1
         and plines[0].break_off == 9 and plines[-1].next_off == len(sentence))
    starts = [0] + [l.next_off for l in plines[:-1]]
    rendered = [gc.decode_text(sentence[s:l.break_off] + b'\x00') for s, l in zip(starts, plines)]
    case('scan: wrapped text pieces are whole words, controls kept with their word',
         rendered == ['이 게임은', '리버티', '시티를', '배경으로', '한다 @8다음', '줄@9 끝'])


def test_arm_hint():
    if not os.path.exists(ARM_CC):
        skip('arm: cross compile', 'ARM gcc not present; command printed only')
    print('  info ARM Thumb compile (not run here):')
    print('       %s -B %s -mcpu=arm7tdmi -mthumb -ffreestanding -fno-builtin -O2 -Wall -Wextra '
          '-Werror -c -I %s %s -o /tmp/gta_codec.o' % (ARM_CC, ARM_B, RUNTIME, os.path.join(RUNTIME, 'gta_codec.c')))


def main():
    if not os.path.exists(HOST_CC):
        print('host compiler %s missing' % HOST_CC)
        return 1
    tmp = tempfile.mkdtemp(prefix='gta_codec_')
    try:
        c = CCodec(tmp)
        print('compiled: ' + ' '.join(c.cmd))
        for fn in (test_abi, test_hangul_roundtrip, test_ascii, test_pair_boundaries,
                   test_controls, test_append, test_scan):
            print(fn.__name__)
            fn(c)
        print('test_arm_hint')
        test_arm_hint()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
