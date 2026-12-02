"""GTA Advance (GBA, `BGTE`) shared Korean text codec -- Python oracle.

Byte-exact twin of `runtime/gta_codec.c`. The packer uses this side to encode
translated rows and the tests cross-check every decision against the C side
through ctypes. Nothing here touches a ROM or claims a hook: the game's own
pagination routine is not replaced, and where the encoded bytes go is decided
elsewhere.

Wire format (KOREAN_PAIR mode):

    0x00                 terminator
    0x01..0x7F           ASCII, glyph id = byte
    lead 0x80+(i>>7), trail 0x80+(i&127)
                         U+AC00+i, i in 0..11171, glyph id = 0x100+i
    '@0' '@8' '@9'       atomic zero-width control tokens
    other '@'            literal byte
    '%'                  literal byte (a later measured substitution pass
                         owns its meaning)

LEGACY_BYTE mode keeps every byte 0x01..0xFF as one glyph so untouched
other-language strings are decoded without sniffing. The mode is always an
explicit argument; there is no fallback between the two.

Constraints the C side shares: no read past the caller's bound, no partial
write on overflow, no normalisation or substitution of unsupported
codepoints (they are all reported with the caller's row id).
"""

MODE_LEGACY_BYTE = 0
MODE_KOREAN_PAIR = 1

KIND_END = 0
KIND_ASCII = 1
KIND_CONTROL = 2
KIND_HANGUL = 3
KIND_LEGACY = 4

HANGUL_BASE = 0xAC00
HANGUL_COUNT = 11172
LEAD_MIN = 0x80
LEAD_MAX = 0xD7
TRAIL_MIN = 0x80
TRAIL_MAX = 0xFF
EXT_GLYPH_BASE = 0x100
CONTROL_PREFIX = 0x40
CONTROL_DIGITS = frozenset(b'089')
SPACE = 0x20

ERR_TRUNCATED = -1
ERR_BAD_LEAD = -2
ERR_BAD_TRAIL = -3
ERR_RANGE = -4
ERR_MODE = -5
ERR_OVERFLOW = -6
ERR_UNBREAKABLE = -7
ERR_WIDTH = -8
ERR_ARG = -9

ERR_NAMES = {
    ERR_TRUNCATED: 'TRUNCATED', ERR_BAD_LEAD: 'BAD_LEAD', ERR_BAD_TRAIL: 'BAD_TRAIL',
    ERR_RANGE: 'RANGE', ERR_MODE: 'MODE', ERR_OVERFLOW: 'OVERFLOW',
    ERR_UNBREAKABLE: 'UNBREAKABLE', ERR_WIDTH: 'WIDTH', ERR_ARG: 'ARG',
}


class GtaCodecError(Exception):
    """A codec decision that the C side reports as a negative code."""

    def __init__(self, code, detail=''):
        self.code = code
        Exception.__init__(self, '%s(%d)%s' % (ERR_NAMES.get(code, '?'), code,
                                               ' ' + detail if detail else ''))


class UnsupportedText(Exception):
    """Target text with codepoints the encoding cannot express. Reports every
    offending codepoint together with the caller's row id; nothing is
    normalised or substituted."""

    def __init__(self, row_id, codepoints):
        self.row_id = row_id
        self.codepoints = list(codepoints)
        Exception.__init__(self, 'row %r: unsupported codepoints %s' % (
            row_id, ' '.join('U+%04X' % c for c in self.codepoints)))


class Token:
    __slots__ = ('kind', 'glyph', 'consumed')

    def __init__(self, kind, glyph, consumed):
        self.kind = kind
        self.glyph = glyph
        self.consumed = consumed

    def as_tuple(self):
        return (self.kind, self.glyph, self.consumed)

    def __eq__(self, other):
        return isinstance(other, Token) and self.as_tuple() == other.as_tuple()

    def __repr__(self):
        return 'Token(kind=%d, glyph=0x%X, consumed=%d)' % self.as_tuple()


class LineScan:
    __slots__ = ('break_off', 'next_off', 'width', 'tokens', 'end_reached', 'terminated')

    def __init__(self, break_off, next_off, width, tokens, end_reached, terminated):
        self.break_off = break_off
        self.next_off = next_off
        self.width = width
        self.tokens = tokens
        self.end_reached = end_reached
        self.terminated = terminated

    def as_tuple(self):
        return (self.break_off, self.next_off, self.width, self.tokens,
                self.end_reached, self.terminated)

    def __eq__(self, other):
        return isinstance(other, LineScan) and self.as_tuple() == other.as_tuple()

    def __repr__(self):
        return 'LineScan%r' % (self.as_tuple(),)


def _check_mode(mode):
    if mode not in (MODE_LEGACY_BYTE, MODE_KOREAN_PAIR):
        raise GtaCodecError(ERR_MODE, 'mode=%r' % (mode,))


def decode_token(src, off, bound, mode):
    """Decode one token from `src[off:bound]`. Never looks at `src[bound:]`.
    Returns a Token or raises GtaCodecError with the C error code."""
    _check_mode(mode)
    if off >= bound:
        raise GtaCodecError(ERR_TRUNCATED, 'off=%d' % off)
    b = src[off]
    if b == 0x00:
        return Token(KIND_END, 0, 1)
    if b == CONTROL_PREFIX and off + 1 < bound and src[off + 1] in CONTROL_DIGITS:
        return Token(KIND_CONTROL, src[off + 1], 2)
    if b < 0x80:
        return Token(KIND_ASCII, b, 1)
    if mode == MODE_LEGACY_BYTE:
        return Token(KIND_LEGACY, b, 1)
    if b > LEAD_MAX:
        raise GtaCodecError(ERR_BAD_LEAD, 'off=%d byte=0x%02X' % (off, b))
    if off + 1 >= bound:
        raise GtaCodecError(ERR_TRUNCATED, 'off=%d lead without trail' % off)
    t = src[off + 1]
    if t < TRAIL_MIN:
        raise GtaCodecError(ERR_BAD_TRAIL, 'off=%d byte=0x%02X' % (off + 1, t))
    index = ((b - LEAD_MIN) << 7) | (t - TRAIL_MIN)
    if index >= HANGUL_COUNT:
        raise GtaCodecError(ERR_RANGE, 'off=%d index=%d' % (off, index))
    return Token(KIND_HANGUL, EXT_GLYPH_BASE + index, 2)


def encode_hangul(cp):
    """Return the 2-byte lead/trail pair for a modern syllable."""
    if not HANGUL_BASE <= cp < HANGUL_BASE + HANGUL_COUNT:
        raise GtaCodecError(ERR_RANGE, 'U+%04X' % cp)
    index = cp - HANGUL_BASE
    return bytes((LEAD_MIN + (index >> 7), TRAIL_MIN + (index & 127)))


def encode_text(text, row_id=None, terminate=True):
    """Encode target text in KOREAN_PAIR form. ASCII 0x01..0x7F passes
    through (`@` and `%` included, literally); modern Hangul becomes pairs.
    Every other codepoint, including U+0000, is collected and reported in
    one UnsupportedText carrying `row_id`."""
    out = bytearray()
    bad = []
    for ch in text:
        cp = ord(ch)
        if 0x01 <= cp <= 0x7F:
            out.append(cp)
        elif HANGUL_BASE <= cp < HANGUL_BASE + HANGUL_COUNT:
            out += encode_hangul(cp)
        else:
            bad.append(cp)
    if bad:
        raise UnsupportedText(row_id, bad)
    if terminate:
        out.append(0)
    return bytes(out)


def decode_tokens(src, mode, bound=None):
    """Decode `src[:bound]` into a list of Tokens up to and including the
    terminator (or the bound). Errors propagate as GtaCodecError."""
    _check_mode(mode)
    bound = len(src) if bound is None else bound
    off = 0
    out = []
    while off < bound:
        tok = decode_token(src, off, bound, mode)
        out.append(tok)
        off += tok.consumed
        if tok.kind == KIND_END:
            break
    return out


def decode_text(src, bound=None):
    """KOREAN_PAIR bytes back to str, stopping at the terminator. Controls
    round-trip as their literal '@d' text."""
    parts = []
    for tok in decode_tokens(src, MODE_KOREAN_PAIR, bound):
        if tok.kind == KIND_END:
            break
        if tok.kind == KIND_ASCII:
            parts.append(chr(tok.glyph))
        elif tok.kind == KIND_CONTROL:
            parts.append('@' + chr(tok.glyph))
        else:
            parts.append(chr(HANGUL_BASE + tok.glyph - EXT_GLYPH_BASE))
    return ''.join(parts)


def append_token(dst, dst_cap, src, off, bound, mode):
    """Copy one whole token from `src[off:bound]` onto bytearray `dst`
    (len(dst) is the fill level, `dst_cap` the capacity). Returns bytes
    appended. On overflow raises ERR_OVERFLOW and leaves `dst` untouched."""
    if len(dst) > dst_cap:
        raise GtaCodecError(ERR_ARG, 'dst_len > dst_cap')
    tok = decode_token(src, off, bound, mode)
    if dst_cap - len(dst) < tok.consumed:
        raise GtaCodecError(ERR_OVERFLOW, 'need %d have %d' % (tok.consumed, dst_cap - len(dst)))
    dst += src[off:off + tok.consumed]
    return tok.consumed


def scan_line(src, off, bound, mode, max_width, width):
    """Greedy single-line scan from `off`, same policy as `gta_scan_line`.
    `width(glyph)` returns the pixel advance (negative -> ERR_WIDTH). Offsets
    in the result are absolute into `src`."""
    _check_mode(mode)
    w = 0
    tokens = 0
    have_break = False
    brk_off = brk_next = brk_w = brk_tokens = 0
    in_space_run = False
    while True:
        if off >= bound:
            return LineScan(off, off, w, tokens, 1, 0)
        tok = decode_token(src, off, bound, mode)
        if tok.kind == KIND_END:
            return LineScan(off, off + 1, w, tokens, 1, 1)
        if tok.kind == KIND_CONTROL:
            tokens += 1
            off += tok.consumed
            in_space_run = False
            continue
        if tok.kind == KIND_ASCII and tok.glyph == SPACE:
            if not in_space_run:
                in_space_run = True
                have_break = True
                brk_off, brk_w, brk_tokens = off, w, tokens
            brk_next = off + 1
            adv = width(SPACE)
            if adv < 0:
                raise GtaCodecError(ERR_WIDTH)
            if w + adv > max_width:
                return LineScan(brk_off, brk_next, brk_w, brk_tokens, 0, 0)
            w += adv
            tokens += 1
            off += 1
            continue
        in_space_run = False
        adv = width(tok.glyph)
        if adv < 0:
            raise GtaCodecError(ERR_WIDTH)
        if w + adv > max_width:
            if not have_break:
                raise GtaCodecError(ERR_UNBREAKABLE, 'off=%d' % off)
            return LineScan(brk_off, brk_next, brk_w, brk_tokens, 0, 0)
        w += adv
        tokens += 1
        off += tok.consumed


def wrap_lines(src, mode, max_width, width, bound=None):
    """Repeat scan_line until the text ends. Returns a list of LineScan."""
    bound = len(src) if bound is None else bound
    off = 0
    out = []
    while True:
        ls = scan_line(src, off, bound, mode, max_width, width)
        out.append(ls)
        if ls.end_reached:
            return out
        if ls.next_off <= off:
            raise GtaCodecError(ERR_UNBREAKABLE, 'no progress at off=%d' % off)
        off = ls.next_off
