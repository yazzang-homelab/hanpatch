"""GTA Advance (GBA, `BGTE`) small-font cells from a pinned BDF bitmap font.

The dialogue renderer draws glyphs out of a table of 64-byte cells, one per
character code from 0x20 upward (`work/glyph-blitter.asm`, cell index
`(ch - 32) << 6`). A cell is an 8x8 linear 8bpp tile whose values are palette
indices: 0 transparent, 1 shadow (measured 0x2108 gray), 2 ink (0x7FFF
white). Every shipped glyph carries a shadow one pixel right, one pixel down
and one pixel diagonal of each ink pixel wherever that pixel is not itself
ink; nothing else ever uses index 1. The renderer advances by
`widths[ch - 32] + 2` rounded up to even (`0x08064154`).

This module builds cells of exactly that shape from a BDF font so the pixel
data comes from a hand-drawn bitmap source rather than a rasterised and
downscaled outline. The reader is strict: the BDF must be well formed, each
glyph must declare `ENCODING`, `DWIDTH`, `BBX` and a `BITMAP` of exactly
`BBX.h` rows of `ceil(BBX.w / 8) * 2` hex digits, terminated by `ENDCHAR`;
duplicate encodings and a `CHARS` count that matches neither the encoded
glyph count nor the total (Bits'n'Picas omits its unencoded `.notdef`) are
errors. Glyph geometry is never cropped or scaled: a glyph whose ink or shadow
would fall outside the 8x8 cell is refused by name, and a requested codepoint
the font lacks is refused rather than substituted.

Placement puts the BDF baseline on cell row `BASELINE_ROW` (= 7), so a glyph
with `BBX 7 7 0 0` occupies rows 0..6 and columns 0..6 with its shadow on row
7 / column 7: exactly the box the shipped Latin glyphs use. Horizontal
bearing (`BBX.xoff`) is honoured, not normalised. The width byte is derived
from `DWIDTH` so the game's `+2, round-even` advance rule reproduces the
font's own advance: `width = advance - 2` where `advance = DWIDTH` rounded up
to even.

Provenance: `load_pinned_bdf` reads the font next to a `provenance.json`
naming the upstream repository, revision, licence and per-file sha256, and
refuses a file whose digest does not match the pin.

Nothing here writes a ROM. `build_glyph_set` returns a sorted, deterministic
list of `(codepoint, cell, width, advance)` that a renderer or probe writes
where it decides to.

Large font (menu, ROM `0x8314D0`, widths `0x83F4D0`, 224 cells of 256 bytes)
------------------------------------------------------------------------------

A large cell is 16x16 pixels stored as four 8x8 linear 8bpp quadrants in the
order TL, TR, BL, BR (`LARGE_QUADRANTS`). Values: 0 transparent, 1..8 the
textured face (the shipped glyphs sample several of these), 9 the shadow.
Measured on A/M/W/!/., the large shadow is *only* the diagonal (+1,+1)
neighbour of ink where that pixel is not ink - not the small font's
right+down+diagonal. `A` has its bottom ink on row 14 and shadow on row 15,
so the large baseline is `LARGE_BASELINE_ROW` = 15. `build_large_glyph_set`
is the 16x16 counterpart of `build_glyph_set`: solid face index 1 plus
shadow 9 by default (`face=None`), or a caller-supplied deterministic face
painter for texture experiments. The width byte is again `round_even(DWIDTH)
- 2` so the shared `+2, round-even` advance rule reproduces the BDF advance;
`LargeGlyph.native_advance` keeps the BDF's own DWIDTH-derived advance so the
two can be compared honestly.

Outlined large style (`build_outlined_large_glyph_set`)
--------------------------------------------------------

The shipped menu glyphs are not solid: every ink pixel on the silhouette edge
is the darker index 8 (palette 0x8312D0: 1 = RGB 248,232,0 body, 8 = RGB
200,152,32 edge, 9 = black shadow), the interior a lighter texture. The
`outlined` style reproduces the *shape* of that treatment deterministically
without sampling any face: the BDF ink is the body (index 1), a one-pixel
8-neighbour ring outside the ink is index 8, and the black diagonal (+1,+1)
shadow (index 9) hangs off body and ring together. Paint priority is body >
ring > shadow, so a ring pixel never covers body and a shadow pixel never
covers either. The ring needs one spare pixel on every side, so the ink is
placed with baseline row `LARGE_OUTLINED_BASELINE_ROW` (= 14) and shifted
`LARGE_OUTLINED_X_SHIFT` (= 1) column right; the glyph advance grows by
`LARGE_OUTLINED_EXTRA_ADVANCE` (= 2) over the BDF's round-even DWIDTH so the
ring and shadow of one glyph never overlap the next. Nothing is clipped: any
body, ring or shadow pixel outside 16x16 is a refusal by glyph name, as is an
odd advance or a painted column at or beyond the advance.
"""

import hashlib
import json
import os

CELL_PX = 8
CELL_BYTES = CELL_PX * CELL_PX
BASELINE_ROW = 7
INDEX_TRANSPARENT = 0
INDEX_SHADOW = 1
INDEX_INK = 2
SHADOW_OFFSETS = ((1, 0), (0, 1), (1, 1))

LARGE_PX = 16
LARGE_CELL_BYTES = LARGE_PX * LARGE_PX
LARGE_BASELINE_ROW = 15
LARGE_INDEX_FACE = 1
LARGE_FACE_INDICES = tuple(range(1, 9))
LARGE_INDEX_SHADOW = 9
LARGE_SHADOW_OFFSETS = ((1, 1),)
#: quadrant origins (x, y) in raw byte order
LARGE_QUADRANTS = ((0, 0), (8, 0), (0, 8), (8, 8))

LARGE_STYLE_SOLID = 'solid'
LARGE_STYLE_OUTLINED = 'outlined'
LARGE_INDEX_BODY = LARGE_INDEX_FACE
LARGE_INDEX_RING = 8
LARGE_OUTLINED_BASELINE_ROW = 14
LARGE_OUTLINED_X_SHIFT = 1
LARGE_OUTLINED_EXTRA_ADVANCE = 2
RING_OFFSETS = tuple((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx, dy) != (0, 0))

_REQUIRED_GLYPH_KEYS = ('ENCODING', 'DWIDTH', 'BBX')


class GtaFontError(Exception):
    """A BDF that does not parse strictly, or a glyph that does not fit a cell."""


class BdfGlyph:
    """One `STARTCHAR` block. `rows` are the raw bitmap rows as integers, MSB left."""

    __slots__ = ('name', 'codepoint', 'dwidth', 'bbx_w', 'bbx_h', 'xoff', 'yoff', 'rows')

    def __init__(self, name, codepoint, dwidth, bbx_w, bbx_h, xoff, yoff, rows):
        self.name = name
        self.codepoint = codepoint
        self.dwidth = dwidth
        self.bbx_w = bbx_w
        self.bbx_h = bbx_h
        self.xoff = xoff
        self.yoff = yoff
        self.rows = rows

    def ink_pixels(self):
        """Set of `(x, y)` in glyph-local coordinates (origin top-left of BBX)."""
        out = set()
        for y, row in enumerate(self.rows):
            for x in range(self.bbx_w):
                if row >> (self.bbx_w - 1 - x) & 1:
                    out.add((x, y))
        return out

    def box(self):
        return '%dx%d+%d+%d' % (self.bbx_w, self.bbx_h, self.xoff, self.yoff)


class BdfFont:
    def __init__(self, properties, glyphs, unencoded):
        self.properties = properties
        self.glyphs = glyphs        # codepoint -> BdfGlyph
        self.unencoded = unencoded  # glyph names with ENCODING -1

    def __contains__(self, codepoint):
        return codepoint in self.glyphs

    def __len__(self):
        return len(self.glyphs)

    def glyph(self, codepoint):
        try:
            return self.glyphs[codepoint]
        except KeyError:
            raise GtaFontError('font has no glyph for U+%04X' % codepoint)

    def missing(self, codepoints):
        return sorted(cp for cp in set(codepoints) if cp not in self.glyphs)


# --------------------------------------------------------------------------
# BDF reader

def _int_fields(line, n, lineno):
    parts = line.split()
    if len(parts) != n + 1:
        raise GtaFontError('line %d: %r needs %d integer fields' % (lineno, parts[0], n))
    try:
        return [int(p) for p in parts[1:]]
    except ValueError:
        raise GtaFontError('line %d: %r fields are not integers' % (lineno, parts[0]))


def parse_bdf(text):
    """Parse BDF 2.1 text strictly. Returns `BdfFont`; raises `GtaFontError`."""
    lines = text.splitlines()
    if not lines or not lines[0].startswith('STARTFONT '):
        raise GtaFontError('not a BDF: first line is not STARTFONT')
    properties = {}
    glyphs = {}
    unencoded = []
    declared_chars = None
    i = 1
    n = len(lines)
    saw_endfont = False
    while i < n:
        line = lines[i]
        lineno = i + 1
        i += 1
        if not line.strip():
            continue
        key = line.split(None, 1)[0]
        if key == 'CHARS':
            declared_chars = _int_fields(line, 1, lineno)[0]
        elif key == 'STARTPROPERTIES':
            count = _int_fields(line, 1, lineno)[0]
            for _ in range(count):
                if i >= n:
                    raise GtaFontError('properties block runs past end of file')
                parts = lines[i].split(None, 1)
                properties[parts[0]] = parts[1] if len(parts) > 1 else ''
                i += 1
            if i >= n or lines[i].strip() != 'ENDPROPERTIES':
                raise GtaFontError('line %d: expected ENDPROPERTIES after %d properties'
                                   % (i + 1, count))
            i += 1
        elif key == 'STARTCHAR':
            name = line.split(None, 1)[1].strip() if ' ' in line else ''
            if not name:
                raise GtaFontError('line %d: STARTCHAR without a name' % lineno)
            glyph, i = _parse_glyph(lines, i, name, lineno)
            if glyph.codepoint < 0:
                unencoded.append(name)
            elif glyph.codepoint in glyphs:
                raise GtaFontError('glyph %r duplicates encoding %d (first %r)'
                                   % (name, glyph.codepoint, glyphs[glyph.codepoint].name))
            else:
                glyphs[glyph.codepoint] = glyph
        elif key == 'ENDFONT':
            saw_endfont = True
            if any(l.strip() for l in lines[i:]):
                raise GtaFontError('line %d: content after ENDFONT' % (i + 1))
            break
        elif key in ('ENCODING', 'DWIDTH', 'BBX', 'BITMAP', 'ENDCHAR', 'SWIDTH'):
            raise GtaFontError('line %d: %s outside a STARTCHAR block' % (lineno, key))
        # other header keywords (FONT, SIZE, FONTBOUNDINGBOX, COMMENT...) are accepted
    if not saw_endfont:
        raise GtaFontError('missing ENDFONT')
    if declared_chars is None:
        raise GtaFontError('missing CHARS count')
    # Bits'n'Picas (the pinned font's exporter) counts only encoded glyphs in
    # CHARS and appends an unencoded .notdef; the spec counts every glyph.
    # Either exact reading is accepted, anything else is a truncated or padded body.
    total = len(glyphs) + len(unencoded)
    if declared_chars not in (len(glyphs), total):
        raise GtaFontError('CHARS declares %d glyphs, body has %d encoded + %d unencoded'
                           % (declared_chars, len(glyphs), len(unencoded)))
    return BdfFont(properties, glyphs, unencoded)


def _parse_glyph(lines, i, name, start_lineno):
    n = len(lines)
    fields = {}
    bitmap_at = None
    while i < n:
        line = lines[i]
        lineno = i + 1
        i += 1
        if not line.strip():
            raise GtaFontError('glyph %r: blank line inside header (line %d)' % (name, lineno))
        key = line.split(None, 1)[0]
        if key == 'BITMAP':
            if line.strip() != 'BITMAP':
                raise GtaFontError('glyph %r: malformed BITMAP line %d' % (name, lineno))
            bitmap_at = lineno
            break
        if key in ('STARTCHAR', 'ENDFONT', 'ENDCHAR'):
            raise GtaFontError('glyph %r (line %d): %s before BITMAP' % (name, start_lineno, key))
        if key == 'ENCODING':
            vals = _int_fields(line, 1, lineno) if len(line.split()) == 2 \
                else _int_fields(line, 2, lineno)
            fields['ENCODING'] = vals[0]
        elif key == 'DWIDTH':
            fields['DWIDTH'] = _int_fields(line, 2, lineno)[0]
        elif key == 'BBX':
            fields['BBX'] = _int_fields(line, 4, lineno)
        elif key in ('SWIDTH', 'DWIDTH1', 'SWIDTH1', 'VVECTOR'):
            pass
        else:
            raise GtaFontError('glyph %r: unknown keyword %s at line %d' % (name, key, lineno))
    if bitmap_at is None:
        raise GtaFontError('glyph %r (line %d): no BITMAP' % (name, start_lineno))
    for k in _REQUIRED_GLYPH_KEYS:
        if k not in fields:
            raise GtaFontError('glyph %r (line %d): missing %s' % (name, start_lineno, k))
    w, h, xoff, yoff = fields['BBX']
    if w < 0 or h < 0:
        raise GtaFontError('glyph %r: negative BBX %dx%d' % (name, w, h))
    if fields['DWIDTH'] < 0:
        raise GtaFontError('glyph %r: negative DWIDTH' % name)
    digits = ((w + 7) // 8) * 2
    rows = []
    while True:
        if i >= n:
            raise GtaFontError('glyph %r (line %d): no ENDCHAR' % (name, start_lineno))
        line = lines[i]
        lineno = i + 1
        i += 1
        stripped = line.strip()
        if stripped == 'ENDCHAR':
            break
        if stripped in ('STARTCHAR', 'ENDFONT') or stripped.startswith('STARTCHAR '):
            raise GtaFontError('glyph %r (line %d): no ENDCHAR' % (name, start_lineno))
        if len(rows) >= h:
            raise GtaFontError('glyph %r: more than %d bitmap rows (line %d)' % (name, h, lineno))
        if w == 0:
            raise GtaFontError('glyph %r: bitmap row for zero-width BBX (line %d)' % (name, lineno))
        if len(stripped) != digits:
            raise GtaFontError('glyph %r: row %d has %d hex digits, BBX width %d needs %d'
                               % (name, len(rows), len(stripped), w, digits))
        try:
            value = int(stripped, 16)
        except ValueError:
            raise GtaFontError('glyph %r: row %d is not hex: %r' % (name, len(rows), stripped))
        # bits beyond the declared width must be zero: they have no pixel to land on
        pad = digits * 4 - w
        if pad and value & ((1 << pad) - 1):
            raise GtaFontError('glyph %r: row %d sets padding bits beyond BBX width %d'
                               % (name, len(rows), w))
        rows.append(value >> pad)
    if len(rows) != h:
        raise GtaFontError('glyph %r: %d bitmap rows, BBX height %d' % (name, len(rows), h))
    return BdfGlyph(name, fields['ENCODING'], fields['DWIDTH'], w, h, xoff, yoff, rows), i


def load_pinned_bdf(bdf_path, provenance_path=None):
    """Read `bdf_path`, verify it against `provenance.json` beside it, parse strictly.

    Returns `(BdfFont, provenance_dict)`. The provenance entry for the file
    (keyed by basename) must carry `sha256` matching the bytes; `license`
    and `revision` must be present at the top level.
    """
    if provenance_path is None:
        provenance_path = os.path.join(os.path.dirname(bdf_path), 'provenance.json')
    with open(provenance_path, 'r', encoding='utf-8') as fh:
        prov = json.load(fh)
    for key in ('repository', 'revision', 'license', 'files'):
        if key not in prov:
            raise GtaFontError('provenance lacks %r' % key)
    entry = prov['files'].get(os.path.basename(bdf_path))
    if not entry or 'sha256' not in entry:
        raise GtaFontError('provenance has no sha256 pin for %s' % os.path.basename(bdf_path))
    with open(bdf_path, 'rb') as fh:
        raw = fh.read()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != entry['sha256']:
        raise GtaFontError('%s sha256 %s does not match pin %s'
                           % (os.path.basename(bdf_path), digest, entry['sha256']))
    if 'bytes' in entry and entry['bytes'] != len(raw):
        raise GtaFontError('%s is %d bytes, pin says %d'
                           % (os.path.basename(bdf_path), len(raw), entry['bytes']))
    return parse_bdf(raw.decode('utf-8')), prov


# --------------------------------------------------------------------------
# cell builder

def advance_for_dwidth(dwidth):
    return dwidth + (dwidth & 1)


def width_byte_for_dwidth(dwidth):
    """Width byte such that the game's `+2, round-even` rule yields the BDF advance."""
    adv = advance_for_dwidth(dwidth)
    if adv < 2:
        raise GtaFontError('DWIDTH %d cannot be expressed: advance below 2' % dwidth)
    if adv - 2 > 0xFF:
        raise GtaFontError('DWIDTH %d exceeds the width byte' % dwidth)
    return adv - 2


def game_advance(width_byte):
    """The renderer's rule at 0x08064154: `w = width + 2; if w & 1: w += 1`."""
    w = width_byte + 2
    return w + 1 if w & 1 else w


def place_ink(glyph, baseline_row=BASELINE_ROW):
    """Cell coordinates of the glyph's ink. Refuses anything outside the 8x8 cell."""
    top = baseline_row - (glyph.yoff + glyph.bbx_h)
    out = set()
    for (gx, gy) in glyph.ink_pixels():
        x = glyph.xoff + gx
        y = top + gy
        if not (0 <= x < CELL_PX and 0 <= y < CELL_PX):
            raise GtaFontError('glyph %r (U+%04X) BBX %s puts ink at cell (%d,%d) outside 8x8'
                               % (glyph.name, glyph.codepoint, glyph.box(), x, y))
        out.add((x, y))
    return out


def shadow_for(ink):
    """Shadow pixels: right/down/diagonal of ink, only where there is no ink.

    Refuses a shadow pixel that would leave the cell: the shipped glyphs never
    lose their shadow, so a glyph that would has no faithful cell.
    """
    out = set()
    for (x, y) in ink:
        for dx, dy in SHADOW_OFFSETS:
            sx, sy = x + dx, y + dy
            if (sx, sy) in ink:
                continue
            if sx >= CELL_PX or sy >= CELL_PX:
                raise GtaFontError('shadow of ink at (%d,%d) falls outside the 8x8 cell'
                                   % (x, y))
            out.add((sx, sy))
    return out


def render_cell(glyph, baseline_row=BASELINE_ROW):
    """64-byte linear 8bpp cell: 0 transparent, 1 shadow, 2 ink."""
    ink = place_ink(glyph, baseline_row)
    try:
        shadow = shadow_for(ink)
    except GtaFontError as e:
        raise GtaFontError('glyph %r (U+%04X): %s' % (glyph.name, glyph.codepoint, e))
    cell = bytearray(CELL_BYTES)
    for (x, y) in shadow:
        cell[y * CELL_PX + x] = INDEX_SHADOW
    for (x, y) in ink:
        cell[y * CELL_PX + x] = INDEX_INK
    return bytes(cell)


def decode_cell(cell):
    """Inverse of `render_cell`'s layout: 8 rows of 8 palette indices."""
    if len(cell) != CELL_BYTES:
        raise GtaFontError('cell is %d bytes, not %d' % (len(cell), CELL_BYTES))
    return [list(cell[y * CELL_PX:(y + 1) * CELL_PX]) for y in range(CELL_PX)]


def cell_ink(cell):
    grid = decode_cell(cell)
    return {(x, y) for y in range(CELL_PX) for x in range(CELL_PX) if grid[y][x] == INDEX_INK}


def cell_is_shadowed(cell):
    """True when index 1 is exactly the shadow `shadow_for` would derive from index 2."""
    grid = decode_cell(cell)
    ink = cell_ink(cell)
    have = {(x, y) for y in range(CELL_PX) for x in range(CELL_PX) if grid[y][x] == INDEX_SHADOW}
    want = set()
    for (x, y) in ink:
        for dx, dy in SHADOW_OFFSETS:
            sx, sy = x + dx, y + dy
            if (sx, sy) not in ink and sx < CELL_PX and sy < CELL_PX:
                want.add((sx, sy))
    return have == want and set(v for row in grid for v in row) <= {0, 1, 2}


class BuiltGlyph:
    __slots__ = ('codepoint', 'cell', 'width', 'advance', 'source_box', 'dwidth')

    def __init__(self, codepoint, cell, width, advance, source_box, dwidth):
        self.codepoint = codepoint
        self.cell = cell
        self.width = width
        self.advance = advance
        self.source_box = source_box
        self.dwidth = dwidth

    def as_dict(self):
        return {'codepoint': 'U+%04X' % self.codepoint, 'char': chr(self.codepoint),
                'width': self.width, 'advance': self.advance, 'dwidth': self.dwidth,
                'bbx': self.source_box, 'cell_sha1': hashlib.sha1(self.cell).hexdigest()}


# --------------------------------------------------------------------------
# large (16x16, four-quadrant) cells

def place_ink_large(glyph, baseline_row=LARGE_BASELINE_ROW):
    """Cell coordinates of the glyph's ink inside 16x16; refuses anything outside."""
    top = baseline_row - (glyph.yoff + glyph.bbx_h)
    out = set()
    for (gx, gy) in glyph.ink_pixels():
        x = glyph.xoff + gx
        y = top + gy
        if not (0 <= x < LARGE_PX and 0 <= y < LARGE_PX):
            raise GtaFontError('glyph %r (U+%04X) BBX %s puts ink at cell (%d,%d) outside 16x16'
                               % (glyph.name, glyph.codepoint, glyph.box(), x, y))
        out.add((x, y))
    return out


def shadow_for_large(ink):
    """Large shadow: diagonal (+1,+1) of ink only, where not ink. Refuses off-cell."""
    out = set()
    for (x, y) in ink:
        for dx, dy in LARGE_SHADOW_OFFSETS:
            sx, sy = x + dx, y + dy
            if (sx, sy) in ink:
                continue
            if sx >= LARGE_PX or sy >= LARGE_PX:
                raise GtaFontError('shadow of ink at (%d,%d) falls outside the 16x16 cell'
                                   % (x, y))
            out.add((sx, sy))
    return out


def pack_large_grid(grid):
    """16 rows of 16 indices -> 256 bytes in TL,TR,BL,BR quadrant order."""
    if len(grid) != LARGE_PX or any(len(r) != LARGE_PX for r in grid):
        raise GtaFontError('large grid must be 16x16')
    out = bytearray()
    for qx, qy in LARGE_QUADRANTS:
        for y in range(8):
            out.extend(grid[qy + y][qx:qx + 8])
    return bytes(out)


def decode_large_cell(cell):
    """256 raw bytes (TL,TR,BL,BR quadrants) -> 16 rows of 16 indices."""
    if len(cell) != LARGE_CELL_BYTES:
        raise GtaFontError('large cell is %d bytes, not %d' % (len(cell), LARGE_CELL_BYTES))
    grid = [[0] * LARGE_PX for _ in range(LARGE_PX)]
    for q, (qx, qy) in enumerate(LARGE_QUADRANTS):
        for y in range(8):
            row = cell[q * 64 + y * 8:q * 64 + y * 8 + 8]
            grid[qy + y][qx:qx + 8] = list(row)
    return grid


def large_cell_ink(cell):
    grid = decode_large_cell(cell)
    return {(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX)
            if grid[y][x] in LARGE_FACE_INDICES}


def large_cell_is_shadowed(cell):
    """True when index 9 is exactly the diagonal shadow of the face pixels (1..8)
    and every value is in 0..9. Holds for the shipped large glyphs."""
    grid = decode_large_cell(cell)
    ink = large_cell_ink(cell)
    have = {(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX)
            if grid[y][x] == LARGE_INDEX_SHADOW}
    want = set()
    for (x, y) in ink:
        for dx, dy in LARGE_SHADOW_OFFSETS:
            sx, sy = x + dx, y + dy
            if (sx, sy) not in ink and sx < LARGE_PX and sy < LARGE_PX:
                want.add((sx, sy))
    values = set(v for row in grid for v in row)
    return have == want and values <= set(range(10))


def solid_face(x, y, codepoint):
    """Default face painter: every ink pixel is index 1."""
    return LARGE_INDEX_FACE


def render_large_cell(glyph, baseline_row=LARGE_BASELINE_ROW, face=None):
    """256-byte quadrant-ordered cell: face 1..8 for ink, 9 for shadow, 0 elsewhere.

    `face(x, y, codepoint) -> index in 1..8` decides the ink index per pixel;
    `None` paints solid index 1. A painter returning anything outside 1..8 is
    refused - the shadow and transparent indices are not faces.
    """
    painter = solid_face if face is None else face
    ink = place_ink_large(glyph, baseline_row)
    try:
        shadow = shadow_for_large(ink)
    except GtaFontError as e:
        raise GtaFontError('glyph %r (U+%04X): %s' % (glyph.name, glyph.codepoint, e))
    grid = [[0] * LARGE_PX for _ in range(LARGE_PX)]
    for (x, y) in shadow:
        grid[y][x] = LARGE_INDEX_SHADOW
    for (x, y) in ink:
        v = painter(x, y, glyph.codepoint)
        if v not in LARGE_FACE_INDICES:
            raise GtaFontError('face painter returned %r at (%d,%d); faces are 1..8' % (v, x, y))
        grid[y][x] = v
    return pack_large_grid(grid)


def ink_bbox(pixels):
    """`(x0, y0, x1, y1)` inclusive bounds of a pixel set, or None when empty."""
    if not pixels:
        return None
    xs = [x for x, _ in pixels]
    ys = [y for _, y in pixels]
    return (min(xs), min(ys), max(xs), max(ys))


class LargeGlyph:
    """One 16x16 cell. `width`/`advance` follow the game's width byte rule;
    `native_advance` is the BDF's own round-even DWIDTH for honest comparison."""

    __slots__ = ('codepoint', 'cell', 'width', 'advance', 'native_advance', 'dwidth',
                 'source_box', 'ink_bbox')

    def __init__(self, codepoint, cell, width, advance, native_advance, dwidth,
                 source_box, bbox):
        self.codepoint = codepoint
        self.cell = cell
        self.width = width
        self.advance = advance
        self.native_advance = native_advance
        self.dwidth = dwidth
        self.source_box = source_box
        self.ink_bbox = bbox

    def as_dict(self):
        return {'codepoint': 'U+%04X' % self.codepoint, 'char': chr(self.codepoint),
                'width': self.width, 'advance': self.advance,
                'native_advance': self.native_advance, 'dwidth': self.dwidth,
                'bbx': self.source_box,
                'ink_bbox': list(self.ink_bbox) if self.ink_bbox else None,
                'cell_sha1': hashlib.sha1(self.cell).hexdigest()}


def build_large_glyph_set(font, codepoints, baseline_row=LARGE_BASELINE_ROW, face=None):
    """16x16 cells for exactly `codepoints`, sorted by codepoint.

    Same contract as `build_glyph_set`: all missing codepoints named at once,
    any glyph whose ink or shadow leaves the cell refused, never cropped or
    scaled. Returns `LargeGlyph` objects whose `cell` is 256 raw bytes in
    TL,TR,BL,BR quadrant order, ready for a `(cell, width)` pack.
    """
    wanted = sorted(set(codepoints))
    missing = font.missing(wanted)
    if missing:
        raise GtaFontError('font lacks %d requested glyph(s): %s'
                           % (len(missing), ' '.join('U+%04X' % cp for cp in missing)))
    out = []
    for cp in wanted:
        g = font.glyph(cp)
        cell = render_large_cell(g, baseline_row, face)
        width = width_byte_for_dwidth(g.dwidth)
        out.append(LargeGlyph(cp, cell, width, game_advance(width), advance_for_dwidth(g.dwidth),
                              g.dwidth, g.box(), ink_bbox(large_cell_ink(cell))))
    return out


def build_glyph_set(font, codepoints, baseline_row=BASELINE_ROW):
    """Cells for exactly `codepoints`, sorted by codepoint.

    Every requested codepoint must exist and fit; the error names all
    missing codepoints at once so a caller sees the whole gap, not the first.
    """
    wanted = sorted(set(codepoints))
    missing = font.missing(wanted)
    if missing:
        raise GtaFontError('font lacks %d requested glyph(s): %s'
                           % (len(missing), ' '.join('U+%04X' % cp for cp in missing)))
    out = []
    for cp in wanted:
        g = font.glyph(cp)
        cell = render_cell(g, baseline_row)
        width = width_byte_for_dwidth(g.dwidth)
        out.append(BuiltGlyph(cp, cell, width, game_advance(width), g.box(), g.dwidth))
    return out


# --------------------------------------------------------------------------
# outlined large cells (body 1, ring 8, diagonal shadow 9)

def place_ink_outlined(glyph, baseline_row=LARGE_OUTLINED_BASELINE_ROW,
                       x_shift=LARGE_OUTLINED_X_SHIFT):
    """Body pixels for the outlined style: BDF ink on `baseline_row`, shifted
    `x_shift` columns right. Refuses any body pixel outside 16x16."""
    top = baseline_row - (glyph.yoff + glyph.bbx_h)
    out = set()
    for (gx, gy) in glyph.ink_pixels():
        x = glyph.xoff + gx + x_shift
        y = top + gy
        if not (0 <= x < LARGE_PX and 0 <= y < LARGE_PX):
            raise GtaFontError('glyph %r (U+%04X) BBX %s puts body at cell (%d,%d) outside 16x16'
                               % (glyph.name, glyph.codepoint, glyph.box(), x, y))
        out.add((x, y))
    return out


def ring_for(body):
    """One-pixel 8-neighbour ring strictly outside `body`. Refuses off-cell."""
    out = set()
    for (x, y) in body:
        for dx, dy in RING_OFFSETS:
            rx, ry = x + dx, y + dy
            if (rx, ry) in body:
                continue
            if not (0 <= rx < LARGE_PX and 0 <= ry < LARGE_PX):
                raise GtaFontError('ring of body at (%d,%d) falls outside the 16x16 cell' % (x, y))
            out.add((rx, ry))
    return out


def shadow_for_outlined(body, ring):
    """Black diagonal (+1,+1) shadow of body and ring, only where neither is."""
    shape = body | ring
    out = set()
    for (x, y) in shape:
        for dx, dy in LARGE_SHADOW_OFFSETS:
            sx, sy = x + dx, y + dy
            if (sx, sy) in shape:
                continue
            if sx >= LARGE_PX or sy >= LARGE_PX:
                raise GtaFontError('shadow of outline at (%d,%d) falls outside the 16x16 cell'
                                   % (x, y))
            out.add((sx, sy))
    return out


def render_outlined_large_cell(glyph, baseline_row=LARGE_OUTLINED_BASELINE_ROW,
                               x_shift=LARGE_OUTLINED_X_SHIFT):
    """256-byte quadrant-ordered cell in the outlined style.

    Returns `(cell, body, ring, shadow)`; the three pixel sets are disjoint
    and paint priority is body > ring > shadow (enforced by construction,
    the ring and shadow being defined strictly outside the shapes they wrap).
    """
    body = place_ink_outlined(glyph, baseline_row, x_shift)
    try:
        ring = ring_for(body)
        shadow = shadow_for_outlined(body, ring)
    except GtaFontError as e:
        raise GtaFontError('glyph %r (U+%04X): %s' % (glyph.name, glyph.codepoint, e))
    grid = [[0] * LARGE_PX for _ in range(LARGE_PX)]
    for (x, y) in shadow:
        grid[y][x] = LARGE_INDEX_SHADOW
    for (x, y) in ring:
        grid[y][x] = LARGE_INDEX_RING
    for (x, y) in body:
        grid[y][x] = LARGE_INDEX_BODY
    return pack_large_grid(grid), body, ring, shadow


def large_cell_is_outlined(cell):
    """True when index 8 is exactly the ring `ring_for` derives from index 1,
    index 9 exactly the diagonal shadow of body+ring, and nothing else is set."""
    grid = decode_large_cell(cell)
    body = {(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX)
            if grid[y][x] == LARGE_INDEX_BODY}
    have_ring = {(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX)
                 if grid[y][x] == LARGE_INDEX_RING}
    have_shadow = {(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX)
                   if grid[y][x] == LARGE_INDEX_SHADOW}
    try:
        ring = ring_for(body)
        shadow = shadow_for_outlined(body, ring)
    except GtaFontError:
        return False
    values = set(v for row in grid for v in row)
    return (have_ring == ring and have_shadow == shadow
            and values <= {0, LARGE_INDEX_BODY, LARGE_INDEX_RING, LARGE_INDEX_SHADOW})


class OutlinedLargeGlyph:
    """One outlined 16x16 cell plus the metadata a pack or preview needs.

    `advance` is the BDF round-even DWIDTH plus `LARGE_OUTLINED_EXTRA_ADVANCE`;
    `width` is the game width byte reproducing it. `body_bbox`/`ring_bbox`/
    `shadow_bbox` are inclusive `(x0, y0, x1, y1)` or None. `body` is the
    exact body pixel set so a later pack can store the mask losslessly.
    """

    __slots__ = ('codepoint', 'cell', 'width', 'advance', 'native_advance', 'dwidth',
                 'source_box', 'body', 'body_bbox', 'ring_bbox', 'shadow_bbox', 'font_source')

    style = LARGE_STYLE_OUTLINED

    def __init__(self, codepoint, cell, width, advance, native_advance, dwidth, source_box,
                 body, body_bbox, ring_bbox, shadow_bbox, font_source):
        self.codepoint = codepoint
        self.cell = cell
        self.width = width
        self.advance = advance
        self.native_advance = native_advance
        self.dwidth = dwidth
        self.source_box = source_box
        self.body = body
        self.body_bbox = body_bbox
        self.ring_bbox = ring_bbox
        self.shadow_bbox = shadow_bbox
        self.font_source = font_source

    def painted_bbox(self):
        grid = decode_large_cell(self.cell)
        return ink_bbox({(x, y) for y in range(LARGE_PX) for x in range(LARGE_PX) if grid[y][x]})

    def as_dict(self):
        return {'codepoint': 'U+%04X' % self.codepoint, 'char': chr(self.codepoint),
                'style': self.style, 'font_source': self.font_source,
                'width': self.width, 'advance': self.advance,
                'native_advance': self.native_advance, 'dwidth': self.dwidth,
                'bbx': self.source_box,
                'body_index': LARGE_INDEX_BODY, 'ring_index': LARGE_INDEX_RING,
                'shadow_index': LARGE_INDEX_SHADOW,
                'body_bbox': list(self.body_bbox) if self.body_bbox else None,
                'ring_bbox': list(self.ring_bbox) if self.ring_bbox else None,
                'shadow_bbox': list(self.shadow_bbox) if self.shadow_bbox else None,
                'cell_sha1': hashlib.sha1(self.cell).hexdigest()}


def outlined_advance_for_dwidth(dwidth, extra=LARGE_OUTLINED_EXTRA_ADVANCE):
    adv = advance_for_dwidth(dwidth) + extra
    if adv & 1:
        raise GtaFontError('outlined advance %d for DWIDTH %d is odd' % (adv, dwidth))
    return adv


def build_outlined_large_glyph_set(font, codepoints, font_source='',
                                   baseline_row=LARGE_OUTLINED_BASELINE_ROW,
                                   x_shift=LARGE_OUTLINED_X_SHIFT,
                                   extra_advance=LARGE_OUTLINED_EXTRA_ADVANCE):
    """Outlined 16x16 cells for exactly `codepoints`, sorted by codepoint.

    All missing codepoints are named at once. Every glyph whose body, ring or
    shadow leaves the cell is refused; nothing is cropped or scaled. The
    rightmost painted column must be below the glyph's advance (so a ring or
    shadow never bleeds under the next glyph) and the advance must be even
    (the renderer rounds up). `font_source` is recorded verbatim on each glyph.
    """
    wanted = sorted(set(codepoints))
    missing = font.missing(wanted)
    if missing:
        raise GtaFontError('font lacks %d requested glyph(s): %s'
                           % (len(missing), ' '.join('U+%04X' % cp for cp in missing)))
    out = []
    for cp in wanted:
        g = font.glyph(cp)
        cell, body, ring, shadow = render_outlined_large_cell(g, baseline_row, x_shift)
        advance = outlined_advance_for_dwidth(g.dwidth, extra_advance)
        painted = body | ring | shadow
        if painted:
            rightmost = max(x for x, _ in painted)
            if rightmost >= advance:
                raise GtaFontError('glyph %r (U+%04X): painted column %d is not below advance %d'
                                   % (g.name, cp, rightmost, advance))
        width = advance - 2
        if not 0 <= width <= 0xFF:
            raise GtaFontError('glyph %r (U+%04X): advance %d has no width byte' % (g.name, cp, advance))
        if game_advance(width) != advance:
            raise GtaFontError('glyph %r (U+%04X): advance %d not reproducible' % (g.name, cp, advance))
        out.append(OutlinedLargeGlyph(cp, cell, width, advance, advance_for_dwidth(g.dwidth),
                                      g.dwidth, g.box(), frozenset(body), ink_bbox(body),
                                      ink_bbox(ring), ink_bbox(shadow), font_source))
    return out
