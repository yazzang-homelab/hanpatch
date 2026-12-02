"""GTA Advance (GBA, `BGTE`) - the tiled background descriptor the title logo uses.

One observed structure, measured on the source revision. The loader at
`0x08003306..` (`work/graphics-loader.asm`) takes an index, computes
`index * 28` (`lsls #3; subs; lsls #2`), adds the table literal `0x08C98978`
(`0x8003360`) and reads `ldrh [desc, #24]` for the flags and `ldrh [desc, #4]`
for the palette count. A runtime watchpoint on the logo's flags halfword
(`work/logo-descriptor-events.json`) fired from that `ldrh` with
`r3 = 0x08C98978, r2 = 420 = 15*28, r1 = 0x08C98B1C, r12 = 15`, so the logo
is table index 15 and one descriptor is 28 bytes laid out as::

    struct '<5IHHI'
      u32 palette_bus      0x08330F60  -> palette_count * 16 BGR555 words
      u32 palette_count    1           (loader reads the low halfword)
      u32 tiledata_bus     0x08C7E20C  -> tilebytes of linear 4bpp 8x8 tiles
      u32 tilebytes        4320        (32 bytes per tile -> 135 tiles)
      u32 map_bus          0x08C7F2EC  -> width*height u16 GBA text-BG entries
      u16 width_tiles      30
      u16 height_tiles     20
      u32 flags            0x22        <- the only variant this module *writes*

The decode of that record matches the live BG1 layer pixel for pixel
(`work/logo-source-binding.json`: 6833 opaque pixels, zero mismatches).

Map entry bits: 0..9 tile index, 10 horizontal flip, 11 vertical flip, 12..15
palette bank. In a 4bpp tile the low nibble is the left pixel; local colour 0
is transparent *before* the palette bank is added, so index 0 of every bank
is a hole and the GBA backdrop (palette RAM word 0) shows through at
composition time - the module never paints that hole with a colour of its own.

Flags (`work/graphics-loader-full.asm`, `work/graphics-allocator-prefix.asm`)
---------------------------------------------------------------------------
The consumers read `flags` bit by bit; the bits that change how the *source
bytes* are laid out are few, the rest steer VRAM/palette allocation:

    0x01  8bpp tiles, 64 bytes each (`0x80033e8`: +64 per tile vs +32). The
          8bpp upload (`0x80045e4..0x800461e`) emits 0 for a zero byte and
          adds `region << 4` to every non-zero byte, so 8bpp index 0 is a hole
          and indices 1.. are relative to a palette region chosen at runtime.
          The descriptor stores `palette_count` 16-word banks only; an 8bpp
          pixel whose index lies past those words is *unresolved* here.
    0x02  allocation-group sharing            (no source-encoding effect)
    0x04  extra backdrop palette write       (no source-encoding effect)
    0x10  streaming raw 4bpp: the consumer (`0x80044e6..0x800453e`) gathers
          tiles by `map_word & 0x3FF` from a source pool that may exceed 1024
          tiles, writes sequential VRAM tile numbers and discards the flip
          bits (`& 0xC00` on the already-masked word is dead). At runtime only
          a 21-row window scrolls; this module extracts the full source map.
    0x20  character-block-relative allocation (no source-encoding effect)
    0x40  destination map initialisation      (no source-encoding effect)
    0x80  no encoding or routing effect in the measured allocator/consumers;
          retained as uninterpreted metadata (it is *not* BGxCNT bit 7)

Only the combinations observed in the table *and* traced through a consumer
are decoded (`DECODE_FLAGS`); recognised bits in an unobserved combination are
still refused. The map is always raw row-major u16 - no decompressor exists
on any traced path. Decoding is static source extraction, not a claim of
runtime-equivalent previews; writing (`WRITE_FLAGS`) stays limited to the
variants a live layer was matched against (0x22, 0x20, 0x60 and 0x00).

The table runs from `0xC98978` at stride 28; entries 0..115 pass the shape
gates and entry 116 (`0xC99628`) is all zero. How many indices the code ever
passes is not measured, so `OBSERVED_TABLE` ends at that first all-zero
record as an observation, not a bound proven from the caller.

Scope
-----
`census()` enumerates every 4-byte aligned offset whose 28 bytes satisfy the
structural gates (bounds, alignment, sizes) and reports each candidate as
writable / readable / unresolved_palette / unsupported_flags / rejected with
the reason. The gates are tight enough that on the source revision every
survivor sits in the observed descriptor table, but the census is not a claim
that it found every graphic in the image - anything not laid out as this
descriptor is invisible to it.

`GraphicsModel.spans()` rebuilds the bytes every decoded descriptor declares
(descriptor, palette, tile data, map). Assets outside `WRITE_FLAGS` are held
byte-exactly: any drift from their source bytes is refused at `validate()`,
so a read-only asset can never be written through the model. `roundtrip()`
proves an unmodified model reproduces the source image. Shared payload
(several descriptors naming one palette) is legal when the spans coincide
and the bytes agree; any other overlap is a conflict.

Run as a module for the census - no ROM bytes and no corpus are written::

    python3 -m hanpatch.platforms.gba.gta_graphics ROM --census=out.json
                             [--contact=DIR] [--contact-scale=N] [--no-hash] [--json]
"""

import hashlib
import json
import os
import struct
import sys

from . import gta_text as _text

BUS_BASE = _text.BUS_BASE
SOURCE_SHA256 = _text.SOURCE_SHA256
check_source = _text.check_source
rom_off = _text.rom_off
Span = _text.Span
apply_spans = _text.apply_spans

_DESC = struct.Struct('<5IHHI')
DESCRIPTOR_SIZE = _DESC.size  # 28
_U16 = struct.Struct('<H')

TILE_BYTES_4BPP = 32
TILE_BYTES_8BPP = 64
PALETTE_WORDS = 16
PALETTE_BYTES = PALETTE_WORDS * 2
MAX_TILES_DIM = 64        # GBA text BG is at most 64x64 tiles
MAX_PALETTES = 16         # 16 banks of 16 colours
MAX_TILE_INDEX = 0x3FF    # 10-bit tile index in a map entry

FLAG_8BPP = 0x01
FLAG_STREAM = 0x10

#: Observed `flags` combinations whose source format was traced through a
#: consumer (see module docstring). Read-only extraction; not a write list.
DECODE_FLAGS_4BPP = frozenset((0x00, 0x02, 0x04, 0x20, 0x22, 0x60, 0x80, 0x82))
DECODE_FLAGS_8BPP = frozenset((0x01, 0x03))
DECODE_FLAGS_STREAM = frozenset((0x10,))
DECODE_FLAGS = DECODE_FLAGS_4BPP | DECODE_FLAGS_8BPP | DECODE_FLAGS_STREAM

#: The `flags` values this module writes back. Each one is admitted only after
#: a runtime binding proved the source bytes reach VRAM unchanged and the
#: decode matches the selected layer pixel for pixel:
#:   0x22  title logo, live BG1 (`work/logo-source-binding.json`)
#:   0x20  publisher asset index 21, 1600 source bytes == VRAM 0x5440, all 50
#:         non-blank map cells vote the same tile base, 3080 opaque pixels and
#:         alpha match the selected BG3 exactly (`work/flags20-runtime-binding.json`).
#:         0x20 differs from 0x22 only by the allocation-group bit (0x02), which
#:         has no source-encoding effect.
#:   0x60  English PRESS START prompt, asset index 16 (`gfx:0xC98B38`): the
#:         parent trapped the actual source tile read at 0x08BE0634, all 1056
#:         tile bytes matched VRAM 0x5020, all 32 non-blank map cells sit on
#:         BG2 with one tile delta (129) and palette bank 2, the 32 palette
#:         bytes matched exactly, and all 38400 logical pixels including
#:         alpha (1587 opaque) matched with 0 mismatches
#:         (`work/flags60-runtime-binding.json`). 0x60 = 0x20 | 0x40; 0x40 is
#:         destination-map initialisation, which has no source-encoding
#:         effect, and the raw 4bpp reader is the one used for 0x20/0x22.
#:         The admission covers the format, not every 0x60 asset's runtime
#:         path: only index 16 was bound to a live layer.
#:   0x00  legal-notice asset index 99 (`gfx:0xC9944C`): all 15872 source tile
#:         bytes matched VRAM 0x40, the selected BG1 screen at 0xD800 matched
#:         all 38400 logical pixel indices and alpha (22315 opaque) with 0
#:         mismatches, palette entries 1..15 (30 bytes) matched. Palette index
#:         0 differs (source 0x7C1F vs runtime backdrop 0x0000) - local 0 is
#:         transparent before the bank is added, so this is the expected hole,
#:         recorded explicitly. The capture was taken at BLDY 16 (screen
#:         black): the evidence is an exact decoded-layer binding, NOT a claim
#:         that the text is visible (`work/flags00-runtime-binding.json`).
#: Every other decoded variant (0x02, 0x04, 0x80, 0x82, 8bpp, stream) is
#: preserved byte-exactly; recognised bits in an unbound combination stay
#: read-only and a descriptor's flags field is never relabelled to buy a write.
WRITE_FLAGS = frozenset((0x00, 0x20, 0x22, 0x60))

#: Loader table literal at `0x8003360` (`work/graphics-loader.asm`), file offset.
TABLE_BASE = 0xC98978

#: The descriptor the decode was proven on: table index 15
#: (`work/logo-descriptor-events.json`, `work/logo-source-binding.json`).
LOGO_INDEX = 15
LOGO_DESCRIPTOR_OFFSET = TABLE_BASE + LOGO_INDEX * DESCRIPTOR_SIZE  # 0xC98B1C

#: Observed extent on SOURCE_SHA256: 116 shape-valid entries, then an all-zero
#: record at 0xC99628. The census walks this range at stride 28 but does not
#: restrict itself to it; the upper bound is observed, not proven from the
#: caller's index range.
OBSERVED_TABLE_ENTRIES = 116
OBSERVED_TABLE = (TABLE_BASE, TABLE_BASE + OBSERVED_TABLE_ENTRIES * DESCRIPTOR_SIZE)


class GtaGraphicsError(Exception):
    """Bytes that do not fit the measured layout, or a model that cannot be repacked."""


def candidate_id(offset):
    return 'gfx:0x%06X' % offset


# --------------------------------------------------------------------------
# descriptor

class Descriptor:
    """The 28 raw fields of one descriptor, plus derived offsets. No decoding."""

    __slots__ = ('offset', 'palette_bus', 'palette_count', 'tiledata_bus', 'tilebytes',
                 'map_bus', 'width', 'height', 'flags')

    def __init__(self, offset, palette_bus, palette_count, tiledata_bus, tilebytes,
                 map_bus, width, height, flags):
        self.offset = offset
        self.palette_bus = palette_bus
        self.palette_count = palette_count
        self.tiledata_bus = tiledata_bus
        self.tilebytes = tilebytes
        self.map_bus = map_bus
        self.width = width
        self.height = height
        self.flags = flags

    @property
    def table_index(self):
        """Index the loader would pass for this offset, or None if off the table."""
        rel = self.offset - TABLE_BASE
        if rel < 0 or rel % DESCRIPTOR_SIZE:
            return None
        return rel // DESCRIPTOR_SIZE

    @property
    def candidate_id(self):
        return candidate_id(self.offset)

    @property
    def palette_bytes(self):
        return self.palette_count * PALETTE_BYTES

    @property
    def map_bytes(self):
        return self.width * self.height * 2

    @property
    def bpp(self):
        return 8 if self.flags & FLAG_8BPP else 4

    @property
    def bytes_per_tile(self):
        return TILE_BYTES_8BPP if self.flags & FLAG_8BPP else TILE_BYTES_4BPP

    @property
    def stream(self):
        """Flags 0x10: map-indexed gather from a pool that may exceed 1024 tiles."""
        return bool(self.flags & FLAG_STREAM)

    @property
    def tile_count(self):
        return self.tilebytes // self.bytes_per_tile

    @property
    def decodable(self):
        return self.flags in DECODE_FLAGS

    @property
    def writable(self):
        return self.flags in WRITE_FLAGS

    @property
    def capability(self):
        """'write' | 'read' | None - what this module may do with the flags value."""
        if self.writable:
            return 'write'
        if self.decodable:
            return 'read'
        return None

    def pack(self):
        return _DESC.pack(self.palette_bus, self.palette_count, self.tiledata_bus,
                          self.tilebytes, self.map_bus, self.width, self.height, self.flags)

    def as_dict(self):
        return {
            'offset': '0x%06X' % self.offset,
            'table_index': self.table_index,
            'palette_bus': '0x%08X' % self.palette_bus, 'palette_count': self.palette_count,
            'tiledata_bus': '0x%08X' % self.tiledata_bus, 'tilebytes': self.tilebytes,
            'map_bus': '0x%08X' % self.map_bus,
            'width_tiles': self.width, 'height_tiles': self.height,
            'flags': '0x%02X' % self.flags,
            'bpp': self.bpp, 'bytes_per_tile': self.bytes_per_tile, 'stream': self.stream,
            'capability': self.capability,
        }


def read_descriptor(rom, offset):
    """Unpack 28 bytes at `offset`; only the offset itself is validated here."""
    if offset < 0 or offset % 4:
        raise GtaGraphicsError('descriptor offset 0x%X is not word aligned' % offset)
    if offset + DESCRIPTOR_SIZE > len(rom):
        raise GtaGraphicsError('descriptor at 0x%X runs past the image' % offset)
    return Descriptor(offset, *_DESC.unpack_from(rom, offset))


def _payload_off(rom_len, bus, size, what):
    """File offset of `bus`, or a rejection string."""
    off = rom_off(bus, rom_len)
    if off is None:
        return None, '%s pointer 0x%08X is outside the image' % (what, bus)
    if off + size > rom_len:
        return None, '%s 0x%08X+%d runs past the image' % (what, bus, size)
    return off, None


def structural_reason(desc, rom_len):
    """Why `desc` cannot be a descriptor at all, or None when its shape holds.

    These gates are about layout only (ranges, alignment, sizes, pointers in
    the image). `flags` enters only through the two source-format bits that
    change the layout: 0x01 (bytes per tile) and 0x10 (a tile pool larger
    than the 10-bit map index can name is legal because the stream consumer
    masks references to `& 0x3FF`). Whether the flags value is decodable at
    all is the split done by `classify()`.
    """
    if not 1 <= desc.width <= MAX_TILES_DIM or not 1 <= desc.height <= MAX_TILES_DIM:
        return 'size %dx%d tiles outside 1..%d' % (desc.width, desc.height, MAX_TILES_DIM)
    if not 1 <= desc.palette_count <= MAX_PALETTES:
        return 'palette_count %d outside 1..%d' % (desc.palette_count, MAX_PALETTES)
    bpt = desc.bytes_per_tile
    if desc.tilebytes == 0 or desc.tilebytes % bpt:
        return 'tilebytes %d is not a positive multiple of %d (%dbpp)' % (
            desc.tilebytes, bpt, desc.bpp)
    if desc.tile_count > MAX_TILE_INDEX + 1 and not desc.stream:
        return 'tilebytes %d names %d tiles, map can index %d' % (
            desc.tilebytes, desc.tile_count, MAX_TILE_INDEX + 1)
    if desc.palette_bus % 2:
        return 'palette pointer 0x%08X is not halfword aligned' % desc.palette_bus
    if desc.tiledata_bus % 4:
        return 'tiledata pointer 0x%08X is not word aligned' % desc.tiledata_bus
    if desc.map_bus % 2:
        return 'map pointer 0x%08X is not halfword aligned' % desc.map_bus
    for bus, size, what in ((desc.palette_bus, desc.palette_bytes, 'palette'),
                            (desc.tiledata_bus, desc.tilebytes, 'tiledata'),
                            (desc.map_bus, desc.map_bytes, 'map')):
        _, why = _payload_off(rom_len, bus, size, what)
        if why:
            return why
    return None


# --------------------------------------------------------------------------
# decoded asset

class MapEntry:
    __slots__ = ('raw', 'tile', 'hflip', 'vflip', 'bank')

    def __init__(self, raw):
        self.raw = raw
        self.tile = raw & MAX_TILE_INDEX
        self.hflip = bool(raw & 0x400)
        self.vflip = bool(raw & 0x800)
        self.bank = raw >> 12


class Asset:
    """Palette words, tiles and map of one decodable descriptor, bytes preserved.

    `palette` is a list of `palette_count` lists of 16 raw BGR555 words -
    never converted in place, so a repack cannot drift a colour. `tiles` is a
    list of `desc.bytes_per_tile`-byte objects. `entries` is a list of
    `MapEntry`, one per map cell in row-major order.

    `source` is the byte-exact snapshot of the four structures as decoded.
    An asset whose flags are outside `WRITE_FLAGS` is *read-only*: `validate()`
    refuses it as soon as any structure differs from `source`, so the model
    can preserve it but never write it.
    """

    def __init__(self, desc, palette, tiles, entries, palette_off, tiledata_off, map_off,
                 source=None):
        self.desc = desc
        self.palette = palette
        self.tiles = tiles
        self.entries = entries
        self.palette_off = palette_off
        self.tiledata_off = tiledata_off
        self.map_off = map_off
        self.source = source

    @property
    def candidate_id(self):
        return self.desc.candidate_id

    @property
    def writable(self):
        return self.desc.writable

    def payload(self):
        """Current bytes of the four structures, keyed by structure name."""
        return {'descriptor': self.desc.pack(), 'palette': self.palette_bytes(),
                'tiledata': self.tiledata_bytes(), 'map': self.map_bytes()}

    def require_writable(self, what):
        """Raise unless this asset's flags are in `WRITE_FLAGS`."""
        if not self.writable:
            raise GtaGraphicsError(
                '%s: flags 0x%02X is read-only (capability %r); %s refused, writable flags: %s'
                % (self.candidate_id, self.desc.flags, self.desc.capability, what,
                   ', '.join('0x%02X' % f for f in sorted(WRITE_FLAGS))))

    @property
    def width_px(self):
        return self.desc.width * 8

    @property
    def height_px(self):
        return self.desc.height * 8

    def palette_bytes(self):
        return b''.join(_U16.pack(w) for bank in self.palette for w in bank)

    def tiledata_bytes(self):
        return b''.join(self.tiles)

    def map_bytes(self):
        return b''.join(_U16.pack(e.raw) for e in self.entries)

    def validate(self):
        """Checks a repack relies on; raises on the first inconsistency.

        Shape and reference bounds are checked for every decodable asset. An
        asset outside `WRITE_FLAGS` must in addition still equal its `source`
        snapshot byte for byte - it may be preserved, never written.
        """
        d = self.desc
        if not d.decodable:
            raise GtaGraphicsError('%s: flags 0x%02X not decodable' % (self.candidate_id, d.flags))
        if len(self.palette) != d.palette_count or any(len(b) != PALETTE_WORDS for b in self.palette):
            raise GtaGraphicsError('%s: palette shape does not match palette_count %d'
                                   % (self.candidate_id, d.palette_count))
        if any(not 0 <= w <= 0xFFFF for b in self.palette for w in b):
            raise GtaGraphicsError('%s: palette word out of u16 range' % self.candidate_id)
        bpt = d.bytes_per_tile
        if len(self.tiles) != d.tile_count or any(len(t) != bpt for t in self.tiles):
            raise GtaGraphicsError('%s: %d tiles of %s bytes do not match tilebytes %d at %d/tile'
                                   % (self.candidate_id, len(self.tiles),
                                      sorted(set(len(t) for t in self.tiles)), d.tilebytes, bpt))
        if len(self.entries) != d.width * d.height:
            raise GtaGraphicsError('%s: %d map entries for %dx%d'
                                   % (self.candidate_id, len(self.entries), d.width, d.height))
        for i, e in enumerate(self.entries):
            if e.tile >= len(self.tiles):
                raise GtaGraphicsError('%s: map[%d] tile %d >= %d tiles'
                                       % (self.candidate_id, i, e.tile, len(self.tiles)))
            if e.bank >= d.palette_count:
                raise GtaGraphicsError('%s: map[%d] palette bank %d >= palette_count %d'
                                       % (self.candidate_id, i, e.bank, d.palette_count))
        if self.source is not None and d.pack() != self.source['descriptor']:
            # no path in this module writes a descriptor; in particular the
            # flags field may not be relabelled to buy write capability
            raise GtaGraphicsError('%s: descriptor differs from its source bytes (flags 0x%02X '
                                   'in source); descriptors are never written'
                                   % (self.candidate_id,
                                      _DESC.unpack(self.source['descriptor'])[7]))
        if not self.writable:
            if self.source is None:
                raise GtaGraphicsError('%s: read-only asset without a source snapshot cannot '
                                       'be proven unchanged' % self.candidate_id)
            now = self.payload()
            drift = [k for k in ('palette', 'tiledata', 'map') if now[k] != self.source[k]]
            if drift:
                self.require_writable('modified %s' % ', '.join(drift))

    # -- pixels -----------------------------------------------------------

    def indexed(self):
        """Row-major list of (bank, local_index) per pixel; local 0 is a hole.

        4bpp: `bank` is the map entry's palette bank, `local` the nibble.
        8bpp: `bank` is always 0 and `local` the whole byte 0..255 - the
        consumer adds a runtime palette region to every non-zero byte, so the
        byte is an index into the flattened stored palette (see `resolve`).
        Streaming (0x10) maps: the consumer discards the flip bits, so they
        are ignored here too; `flip_bits_ignored()` counts them.
        """
        w, h = self.width_px, self.height_px
        out = [None] * (w * h)
        eight = self.desc.bpp == 8
        stream = self.desc.stream
        for cell, e in enumerate(self.entries):
            tx, ty = (cell % self.desc.width) * 8, (cell // self.desc.width) * 8
            tile = self.tiles[e.tile]
            hflip, vflip = (False, False) if stream else (e.hflip, e.vflip)
            for py in range(8):
                sy = 7 - py if vflip else py
                if eight:
                    row = tile[sy * 8:sy * 8 + 8]
                    for px in range(8):
                        sx = 7 - px if hflip else px
                        out[(ty + py) * w + tx + px] = (0, row[sx])
                    continue
                row = tile[sy * 4:sy * 4 + 4]
                for px in range(8):
                    sx = 7 - px if hflip else px
                    b = row[sx >> 1]
                    local = (b >> 4) if (sx & 1) else (b & 0x0F)
                    out[(ty + py) * w + tx + px] = (e.bank, local)
        return out

    def flat_palette(self):
        """All stored palette words in bank order (what an 8bpp index addresses)."""
        return [w for bank in self.palette for w in bank]

    def resolve(self, bank, local):
        """Raw BGR555 word for an `indexed()` pixel, or None when not stored.

        4bpp banks are bounded by `validate()`, so the word always exists.
        An 8bpp index past `palette_count * 16` names a palette region the
        descriptor does not carry: unresolved, never a guessed colour.
        """
        if self.desc.bpp == 8:
            flat = self.flat_palette()
            return flat[local] if local < len(flat) else None
        return self.palette[bank][local]

    def unresolved_indices(self):
        """Sorted non-hole pixel indices with no stored palette word."""
        if self.desc.bpp != 8:
            return []
        limit = self.desc.palette_count * PALETTE_WORDS
        return sorted(set(local for _, local in self.indexed() if local and local >= limit))

    def flip_bits_ignored(self):
        """Map entries carrying flip bits the stream consumer discards (0 unless 0x10)."""
        if not self.desc.stream:
            return 0
        return sum(1 for e in self.entries if e.hflip or e.vflip)

    def rgba(self):
        """Row-major (r,g,b,a) tuples; index 0 -> alpha 0, else 255.

        Colour comes from `resolve()`, 5-bit channels shifted left by 3. The
        hole is left fully transparent: what shows through is the GBA
        backdrop at composition time, which this module does not know.
        Raises when any pixel is unresolved - no fallback colour is painted.
        """
        cache = {}
        px = []
        for bank, local in self.indexed():
            if local == 0:
                px.append((0, 0, 0, 0))
                continue
            key = (bank, local)
            if key not in cache:
                word = self.resolve(bank, local)
                if word is None:
                    raise GtaGraphicsError(
                        '%s: 8bpp index %d has no stored palette word (%d stored); '
                        'palette region unresolved' % (self.candidate_id, local,
                                                       len(self.flat_palette())))
                cache[key] = bgr555_to_rgba(word)
            px.append(cache[key])
        return px

    def opaque_pixels(self):
        return sum(1 for _, local in self.indexed() if local)

    def hashes(self):
        return {
            'descriptor': hashlib.sha256(self.desc.pack()).hexdigest(),
            'palette': hashlib.sha256(self.palette_bytes()).hexdigest(),
            'tiledata': hashlib.sha256(self.tiledata_bytes()).hexdigest(),
            'map': hashlib.sha256(self.map_bytes()).hexdigest(),
        }

    def structure_spans(self):
        """[(name, offset, size)] of the four structures this asset owns."""
        d = self.desc
        return [('descriptor', d.offset, DESCRIPTOR_SIZE),
                ('palette', self.palette_off, d.palette_bytes),
                ('tiledata', self.tiledata_off, d.tilebytes),
                ('map', self.map_off, d.map_bytes)]


    def opaque_bbox(self):
        """(x0, y0, x1, y1) inclusive of every pixel with local colour != 0, or None."""
        w = self.width_px
        xs, ys = [], []
        for k, (_, local) in enumerate(self.indexed()):
            if local:
                xs.append(k % w)
                ys.append(k // w)
        if not xs:
            return None
        return (min(xs), min(ys), max(xs), max(ys))

    # -- replace ----------------------------------------------------------

    def replace_indexed(self, local_indices):
        """Rebuild `tiles` and `entries` so the asset shows `local_indices`.

        `local_indices` is a row-major list of `width_px * height_px` local
        colours 0..15 into `palette[0]`; 0 is the hole. The descriptor, the
        palette words and `tilebytes` are not touched: the new picture must
        fit in the same number of tiles (`desc.tile_count`) after flip-aware
        deduplication, or `TileBudgetError` is raised with the count needed.
        Bank is always 0 because that is the only bank the measured assets
        use; a multi-bank picture is out of scope and refused.

        Returns the `TileBudget` describing what was needed and what fit.
        Refused outright for an asset outside `WRITE_FLAGS`.
        """
        self.require_writable('replace_indexed')
        w, h = self.width_px, self.height_px
        if len(local_indices) != w * h:
            raise GtaGraphicsError('%s: %d pixels for %dx%d' % (self.candidate_id,
                                                                len(local_indices), w, h))
        if any(not 0 <= v <= 15 for v in local_indices):
            raise GtaGraphicsError('%s: local index outside 0..15' % self.candidate_id)
        tiles, entries, budget = build_tiles(local_indices, w, h, self.desc.tile_count)
        if budget.overflow:
            raise TileBudgetError(self.candidate_id, budget)
        # keep the byte count the descriptor declares: pad with blank tiles
        tiles = tiles + [b'\0' * TILE_BYTES_4BPP] * (self.desc.tile_count - len(tiles))
        self.tiles = tiles
        self.entries = [MapEntry(e) for e in entries]
        self.validate()
        return budget


class TileBudget:
    """How many distinct tiles a picture needs against what the descriptor holds."""

    __slots__ = ('needed', 'available', 'cells', 'blank_cells', 'flip_reuse')

    def __init__(self, needed, available, cells, blank_cells, flip_reuse):
        self.needed = needed
        self.available = available
        self.cells = cells
        self.blank_cells = blank_cells
        self.flip_reuse = flip_reuse

    @property
    def overflow(self):
        return self.needed > self.available

    def as_dict(self):
        return {'unique_tiles_needed': self.needed, 'tiles_available': self.available,
                'cells': self.cells, 'blank_cells': self.blank_cells,
                'cells_reused_via_flip': self.flip_reuse, 'overflow': self.overflow}


class TileBudgetError(GtaGraphicsError):
    def __init__(self, cid, budget):
        self.budget = budget
        GtaGraphicsError.__init__(self, '%s: picture needs %d unique tiles, descriptor holds %d'
                                  % (cid, budget.needed, budget.available))


def pack_tile(rows):
    """8 rows of 8 local indices -> 32 bytes, low nibble = left pixel."""
    out = bytearray()
    for r in rows:
        for x in range(0, 8, 2):
            out.append((r[x] & 0x0F) | ((r[x + 1] & 0x0F) << 4))
    return bytes(out)


def _flip_variants(rows):
    """[(hflip, vflip, packed)] of the four orientations of `rows`."""
    out = []
    for vf in (False, True):
        rr = rows[::-1] if vf else rows
        for hf in (False, True):
            out.append((hf, vf, pack_tile([r[::-1] if hf else r for r in rr])))
    return out


def build_tiles(local_indices, w, h, budget):
    """Tile a `w`x`h` local-index picture with flip-aware deduplication.

    Tile 0 is always the blank tile so cells with no ink map to entry 0, the
    convention every measured logo variant uses. Every other distinct tile
    (after trying the four flips against tiles already emitted) is appended
    in raster order. Returns `(tiles, entries, TileBudget)`; when the budget
    is exceeded the returned tiles/entries are still complete so the caller
    can inspect them, but `budget.overflow` is True.
    """
    if w % 8 or h % 8:
        raise GtaGraphicsError('%dx%d is not a multiple of 8' % (w, h))
    blank = b'\0' * TILE_BYTES_4BPP
    tiles = [blank]
    index = {blank: 0}
    entries = []
    blank_cells = 0
    flip_reuse = 0
    for ty in range(h // 8):
        for tx in range(w // 8):
            rows = [local_indices[(ty * 8 + py) * w + tx * 8:(ty * 8 + py) * w + tx * 8 + 8]
                    for py in range(8)]
            packed = pack_tile(rows)
            if packed == blank:
                blank_cells += 1
                entries.append(0)
                continue
            hit = None
            for hf, vf, variant in _flip_variants(rows):
                if variant in index:
                    hit = (hf, vf, index[variant])
                    break
            if hit is None:
                index[packed] = len(tiles)
                tiles.append(packed)
                hit = (False, False, index[packed])
            elif hit[0] or hit[1]:
                flip_reuse += 1
            hf, vf, t = hit
            entries.append(t | (0x400 if hf else 0) | (0x800 if vf else 0))
    return tiles, entries, TileBudget(len(tiles), budget, len(entries), blank_cells, flip_reuse)


def bgr555_to_rgba(word):
    return ((word & 0x1F) << 3, ((word >> 5) & 0x1F) << 3, ((word >> 10) & 0x1F) << 3, 255)


def decode(rom, desc):
    """Read palette, tiles and map behind a *decodable* descriptor into an Asset.

    One reader for every flags value in `DECODE_FLAGS`: the only layout
    differences are bytes per tile (bit 0x01) and the map's tile references
    being masked to 10 bits against a pool that may exceed 1024 tiles (bit
    0x10). Raises for a flags value outside `DECODE_FLAGS`, any structural
    failure, a map entry whose (masked) tile index is past the tile data, or
    a bank past `palette_count`. Payload bytes are copied verbatim and kept
    as `asset.source`. An 8bpp asset whose pixels name palette words the
    descriptor does not store still decodes; `Asset.unresolved_indices()`
    reports them and `rgba()` refuses to paint them.
    """
    why = structural_reason(desc, len(rom))
    if why:
        raise GtaGraphicsError('%s: %s' % (desc.candidate_id, why))
    if not desc.decodable:
        raise GtaGraphicsError('%s: flags 0x%02X not decodable (traced: %s)'
                               % (desc.candidate_id, desc.flags,
                                  ', '.join('0x%02X' % f for f in sorted(DECODE_FLAGS))))
    pal_off = desc.palette_bus - BUS_BASE
    td_off = desc.tiledata_bus - BUS_BASE
    map_off = desc.map_bus - BUS_BASE
    palette = []
    for bank in range(desc.palette_count):
        base = pal_off + bank * PALETTE_BYTES
        palette.append(list(struct.unpack_from('<%dH' % PALETTE_WORDS, rom, base)))
    bpt = desc.bytes_per_tile
    tiles = [bytes(rom[td_off + i * bpt:td_off + (i + 1) * bpt]) for i in range(desc.tile_count)]
    words = struct.unpack_from('<%dH' % (desc.width * desc.height), rom, map_off)
    source = {'descriptor': bytes(rom[desc.offset:desc.offset + DESCRIPTOR_SIZE]),
              'palette': bytes(rom[pal_off:pal_off + desc.palette_bytes]),
              'tiledata': bytes(rom[td_off:td_off + desc.tilebytes]),
              'map': bytes(rom[map_off:map_off + desc.map_bytes])}
    asset = Asset(desc, palette, tiles, [MapEntry(w) for w in words], pal_off, td_off, map_off,
                  source=source)
    asset.validate()
    return asset


# --------------------------------------------------------------------------
# census

#: Candidate statuses, most to least capable. Every status but the last two
#: carries a decoded `asset` whose bytes are preserved through `spans()`.
STATUS_WRITABLE = 'writable'                  # flags in WRITE_FLAGS, pixels resolved
STATUS_READABLE = 'readable'                  # decoded, pixels resolved, write refused
STATUS_UNRESOLVED = 'unresolved_palette'      # decoded, some pixel has no stored palette word
STATUS_UNSUPPORTED = 'unsupported_flags'      # shape holds, flags value never traced
STATUS_REJECTED = 'rejected'                  # decodable flags, bytes contradict the layout
DECODED_STATUSES = (STATUS_WRITABLE, STATUS_READABLE, STATUS_UNRESOLVED)


class Candidate:
    """One aligned offset that passed the structural gates."""

    __slots__ = ('desc', 'status', 'reason', 'asset')

    def __init__(self, desc, status, reason=None, asset=None):
        self.desc = desc
        self.status = status
        self.reason = reason
        self.asset = asset

    @property
    def capability(self):
        """'write' | 'read' | 'unresolved' | None for this candidate as classified."""
        return {STATUS_WRITABLE: 'write', STATUS_READABLE: 'read',
                STATUS_UNRESOLVED: 'unresolved'}.get(self.status)

    def as_dict(self):
        d = {'id': self.desc.candidate_id, 'status': self.status,
             'capability': self.capability, 'descriptor': self.desc.as_dict()}
        if self.reason:
            d['reason'] = self.reason
        a = self.asset
        if a is not None:
            d['tiles'] = len(a.tiles)
            d['size_px'] = [a.width_px, a.height_px]
            d['opaque_pixels'] = a.opaque_pixels()
            d['flipped_entries'] = sum(1 for e in a.entries if e.hflip or e.vflip)
            if a.desc.stream:
                d['flip_bits_ignored_by_stream_consumer'] = a.flip_bits_ignored()
                d['tile_pool'] = len(a.tiles)
                d['max_masked_reference'] = max(e.tile for e in a.entries)
            d['banks_used'] = sorted(set(e.bank for e in a.entries))
            d['palette_bgr555'] = [['0x%04X' % w for w in bank] for bank in a.palette]
            if a.desc.bpp == 8:
                d['unresolved_indices'] = a.unresolved_indices()
            d['spans'] = [{'structure': n, 'offset': '0x%06X' % o, 'size': s,
                           'end': '0x%06X' % (o + s)} for n, o, s in a.structure_spans()]
            d['sha256'] = a.hashes()
        return d


def classify(rom, desc):
    """Candidate for `desc`, or None when it fails the structural gates."""
    if structural_reason(desc, len(rom)):
        return None
    if not desc.decodable:
        return Candidate(desc, STATUS_UNSUPPORTED,
                         'flags 0x%02X not in the traced set' % desc.flags)
    try:
        asset = decode(rom, desc)
    except GtaGraphicsError as e:
        return Candidate(desc, STATUS_REJECTED, str(e))
    missing = asset.unresolved_indices()
    if missing:
        return Candidate(desc, STATUS_UNRESOLVED,
                         '8bpp indices %s name palette words past the %d stored; the runtime '
                         'palette region is not in the descriptor'
                         % (missing[:8] + (['...'] if len(missing) > 8 else []),
                            desc.palette_count * PALETTE_WORDS), asset=asset)
    if desc.writable:
        return Candidate(desc, STATUS_WRITABLE, asset=asset)
    return Candidate(desc, STATUS_READABLE,
                     'flags 0x%02X decoded from traced source format; write refused' % desc.flags,
                     asset=asset)


class GraphicsModel:
    """Accepted assets plus the census bookkeeping around them."""

    def __init__(self, rom_len):
        self.rom_len = rom_len
        self.candidates = []
        self.scan_range = None

    def by_status(self, status):
        return [c for c in self.candidates if c.status == status]

    @property
    def assets(self):
        return [c.asset for c in self.candidates if c.asset is not None]

    def asset(self, cid):
        for a in self.assets:
            if a.candidate_id == cid:
                return a
        raise KeyError(cid)

    def decoded(self):
        return [c for c in self.candidates if c.status in DECODED_STATUSES]

    def counts(self):
        def histogram(cands):
            h = {}
            for c in cands:
                key = '0x%02X' % c.desc.flags
                h[key] = h.get(key, 0) + 1
            return dict(sorted(h.items()))
        return {
            'candidates': len(self.candidates),
            'writable': len(self.by_status(STATUS_WRITABLE)),
            'readable': len(self.by_status(STATUS_READABLE)),
            'readable_flags_histogram': histogram(self.by_status(STATUS_READABLE)),
            'unresolved_palette': len(self.by_status(STATUS_UNRESOLVED)),
            'unsupported_flags': len(self.by_status(STATUS_UNSUPPORTED)),
            'unsupported_flags_histogram': histogram(self.by_status(STATUS_UNSUPPORTED)),
            'rejected': len(self.by_status(STATUS_REJECTED)),
        }

    def spans(self):
        """Every byte span the decoded assets declare, validated for conflicts.

        Two assets may name the same palette (or tiles, or map) - that is a
        shared structure and legal exactly when the spans coincide and the
        bytes agree. A partial overlap, or the same offset with different
        bytes, is a conflict and raises - including a writable asset that
        modified a structure it shares with a read-only one. Read-only assets
        are proven unchanged by `Asset.validate()` before their spans count.
        """
        out = []
        for a in self.assets:
            a.validate()
            d = a.desc
            if d.offset < 0 or d.offset + DESCRIPTOR_SIZE > self.rom_len:
                raise GtaGraphicsError('%s: descriptor outside the image' % a.candidate_id)
            payload = a.payload()
            for name, off, size in a.structure_spans():
                if off < 0 or off + size > self.rom_len:
                    raise GtaGraphicsError('%s: %s [0x%X,0x%X) outside the image'
                                           % (a.candidate_id, name, off, off + size))
                data = payload[name]
                if len(data) != size:
                    raise GtaGraphicsError('%s: %s is %d bytes, descriptor declares %d'
                                           % (a.candidate_id, name, len(data), size))
                out.append(Span(off, data, '%s/%s' % (a.candidate_id, name)))
        out.sort(key=lambda sp: (sp.offset, sp.end, sp.owner))
        for x, y in zip(out, out[1:]):
            if y.offset < x.end:
                if x.offset == y.offset and x.data == y.data:
                    continue
                raise GtaGraphicsError('spans %s [0x%X,0x%X) and %s [0x%X,0x%X) overlap'
                                       % (x.owner, x.offset, x.end, y.owner, y.offset, y.end))
        return out


def census(rom, start=0, end=None, model=None, table=OBSERVED_TABLE):
    """Classify every 4-byte aligned offset in `rom[start:end]`.

    Structural failures are silent across the image (they are almost every
    offset); anything that passes the shape gates is recorded as writable,
    readable, unresolved_palette, unsupported_flags or rejected with a reason.
    Inside `table` - the loader's
    descriptor table, walked at stride 28 from `TABLE_BASE` - structural
    failures *are* recorded as rejected so that table's denominator is
    visible. Candidates are sorted by offset.
    """
    model = model or GraphicsModel(len(rom))
    end = len(rom) if end is None else end
    start += (-start) % 4
    model.scan_range = (start, end)
    rom_len = len(rom)
    unpack = _DESC.unpack_from
    for off in range(start, min(end, rom_len) - DESCRIPTOR_SIZE + 1, 4):
        fields = unpack(rom, off)
        pc, w, h = fields[1], fields[5], fields[6]
        # cheap pre-gates before building an object
        if not (1 <= w <= MAX_TILES_DIM and 1 <= h <= MAX_TILES_DIM and 1 <= pc <= MAX_PALETTES):
            continue
        if fields[0] < BUS_BASE or fields[2] < BUS_BASE or fields[4] < BUS_BASE:
            continue
        cand = classify(rom, Descriptor(off, *fields))
        if cand is not None:
            model.candidates.append(cand)
    if table:
        seen = set(c.desc.offset for c in model.candidates)
        t0, t1 = max(table[0], start), min(table[1], end, rom_len)
        for off in range(t0, t1 - DESCRIPTOR_SIZE + 1, DESCRIPTOR_SIZE):
            if off in seen:
                continue
            desc = Descriptor(off, *unpack(rom, off))
            why = structural_reason(desc, rom_len)
            if why:
                model.candidates.append(Candidate(desc, STATUS_REJECTED, why))
    model.candidates.sort(key=lambda c: c.desc.offset)
    return model


def roundtrip(rom, model):
    """Prove `model.spans()` applied to `rom` reproduces `rom` byte for byte."""
    spans = model.spans()
    for sp in spans:
        if bytes(rom[sp.offset:sp.end]) != sp.data:
            raise GtaGraphicsError('span %s at 0x%X does not reproduce the source'
                                   % (sp.owner, sp.offset))
    rebuilt = apply_spans(rom, spans)
    if rebuilt != bytes(rom):
        raise GtaGraphicsError('rebuilt image differs from the source')
    if hashlib.sha256(rebuilt).hexdigest() != hashlib.sha256(rom).hexdigest():
        raise GtaGraphicsError('rebuilt image hash differs from the source')
    return len(spans)


def rebuild(rom, model):
    """Apply `model.spans()` to a copy of `rom`; report which spans changed.

    Returns `(image, changed)` where `changed` is `[(owner, offset, size)]`
    of the spans whose bytes differ from `rom`. Every byte outside the
    declared spans is provably unchanged because only spans are written;
    the caller re-parses `image` to prove the read-back matches the model.
    """
    spans = model.spans()
    changed = [(sp.owner, sp.offset, len(sp.data)) for sp in spans
               if bytes(rom[sp.offset:sp.end]) != sp.data]
    return apply_spans(rom, spans), changed


def parse_gta_advance(rom, require_hash=True, start=0, end=None):
    check_source(rom, require_hash=require_hash)
    return census(rom, start=start, end=end)


# --------------------------------------------------------------------------
# reports

def census_report(rom, model, checked_spans):
    counts = model.counts()
    return {
        'source': {'sha256': hashlib.sha256(rom).hexdigest(), 'size': len(rom)},
        'descriptor_struct': '<5IHHI',
        'table_base': '0x%06X' % TABLE_BASE,
        'table_stride': DESCRIPTOR_SIZE,
        'observed_table_entries': OBSERVED_TABLE_ENTRIES,
        'loader_evidence': ['work/graphics-loader.asm', 'work/graphics-loader-full.asm',
                            'work/graphics-allocator-prefix.asm',
                            'work/logo-descriptor-events.json'],
        'decode_flags': {
            'raw_4bpp': ['0x%02X' % f for f in sorted(DECODE_FLAGS_4BPP)],
            'raw_8bpp': ['0x%02X' % f for f in sorted(DECODE_FLAGS_8BPP)],
            'stream_raw_4bpp': ['0x%02X' % f for f in sorted(DECODE_FLAGS_STREAM)],
            'scope': 'static source extraction of traced raw formats; not a claim of '
                     'runtime-equivalent previews',
        },
        'write_flags': ['0x%02X' % f for f in sorted(WRITE_FLAGS)],
        'scan_range': ['0x%X' % model.scan_range[0], '0x%X' % model.scan_range[1]],
        'counts': counts,
        'roundtrip': {'spans': checked_spans, 'result': 'identical',
                      'scope': 'descriptor + palette + tiledata + map of every decoded '
                               'candidate (writable, readable, unresolved_palette); identity '
                               'of the full image after reapplying those spans'},
        'candidate_ids': [c.desc.candidate_id for c in model.candidates],
        'candidates': [c.as_dict() for c in model.candidates],
        'transparency': 'index 0 of each tile (4bpp nibble or 8bpp byte) is a hole before '
                        'the palette bank/region is added; the GBA backdrop (palette RAM '
                        'word 0) shows through at composition; not painted here',
        'limitations': [
            'flags outside DECODE_FLAGS are counted, not interpreted; recognised bits in an '
            'untraced combination are refused rather than guessed',
            'only flags 0x22, 0x20, 0x60 and 0x00 are written (each admitted by a runtime '
            'binding of one asset to a live layer); every other decoded asset is preserved '
            'byte-exactly and any modification of it is refused',
            '8bpp pixels index a runtime palette region the descriptor does not store; '
            'indices past the stored words are reported unresolved, never painted',
            'flags 0x10 is extracted as the full source map; the runtime shows a 21-row '
            'scrolling window and discards map flip bits',
            'flags 0x80 is retained as uninterpreted metadata (no encoding effect measured)',
            'table extent (116 entries) is observed from the bytes; the index range the '
            'caller passes to the loader has not been measured',
            'the census sees only 28-byte descriptors of this shape; graphics stored '
            'any other way (sprites, compressed data, code-driven blits) are outside it',
            'structural gates admit any offset whose bytes fit; the result is not a '
            'claim of having found all graphics in the image',
            'palette words are kept raw BGR555; RGB shown anywhere is 5-bit << 3',
            'OCR was not used; labels are table index / flags / capability, no visual '
            'classification is made here',
        ],
    }


CONTACT_PAGE_SIZE = 16


def contact_label(cand):
    idx = cand.desc.table_index
    return '%s idx=%s fl=0x%02X %s %dx%d' % (
        cand.desc.candidate_id, '-' if idx is None else idx, cand.desc.flags,
        cand.capability, cand.desc.width * 8, cand.desc.height * 8)


def contact_sheets(model, out_dir, scale=1, pad=8, label_height=12, page_size=CONTACT_PAGE_SIZE,
                   prefix='contact'):
    """Paginated PNG grids of every decoded candidate, at most `page_size` per page.

    Resolved assets are composited over their own bank-0 word 0 - a stand-in
    for the GBA backdrop so the hole is visible; the raw asset keeps the hole
    transparent (see `Asset.rgba`). An `unresolved_palette` asset gets a cell
    with its label and the word UNRESOLVED and *no pixels*: its indices name
    palette words the descriptor does not store, and painting a fallback
    would fabricate a picture. Labels are candidate id / table index / flags /
    capability only; nothing is classified visually here.

    Returns the manifest written to `<out_dir>/<prefix>-pages.json`.
    """
    from PIL import Image, ImageDraw
    cands = model.decoded()
    if not cands:
        raise GtaGraphicsError('no decoded assets to draw')
    if not 1 <= page_size <= CONTACT_PAGE_SIZE:
        raise GtaGraphicsError('page_size %d outside 1..%d' % (page_size, CONTACT_PAGE_SIZE))
    os.makedirs(out_dir, exist_ok=True)
    pages = []
    for p in range(0, len(cands), page_size):
        chunk = cands[p:p + page_size]
        cols = min(len(chunk), 4)
        rows = (len(chunk) + cols - 1) // cols
        cell_w = max(c.asset.width_px for c in chunk) * scale + pad
        cell_h = max(c.asset.height_px for c in chunk) * scale + pad + label_height
        sheet = Image.new('RGB', (cols * cell_w + pad, rows * cell_h + pad), (40, 40, 40))
        draw = ImageDraw.Draw(sheet)
        entries = []
        for i, c in enumerate(chunk):
            a = c.asset
            x = pad + (i % cols) * cell_w
            y = pad + (i // cols) * cell_h
            label = contact_label(c)
            draw.text((x, y), label, fill=(255, 255, 255))
            entry = {'id': c.desc.candidate_id, 'table_index': c.desc.table_index,
                     'flags': '0x%02X' % c.desc.flags, 'status': c.status,
                     'capability': c.capability, 'label': label,
                     'cell': [x, y + label_height, a.width_px * scale, a.height_px * scale]}
            if c.status == STATUS_UNRESOLVED:
                w, h = a.width_px * scale, a.height_px * scale
                draw.rectangle([x, y + label_height, x + w - 1, y + label_height + h - 1],
                               outline=(200, 60, 60))
                draw.text((x + 2, y + label_height + 2), 'UNRESOLVED', fill=(200, 60, 60))
                entry['drawn'] = False
                entry['unresolved_indices'] = a.unresolved_indices()
            else:
                backdrop = bgr555_to_rgba(a.palette[0][0])[:3]
                img = Image.new('RGBA', (a.width_px, a.height_px))
                img.putdata(a.rgba())
                base = Image.new('RGB', img.size, backdrop)
                base.paste(img, (0, 0), img)
                if scale != 1:
                    base = base.resize((base.width * scale, base.height * scale), Image.NEAREST)
                sheet.paste(base, (x, y + label_height))
                entry['drawn'] = True
            entries.append(entry)
        path = os.path.join(out_dir, '%s-%02d.png' % (prefix, len(pages) + 1))
        sheet.save(path, 'PNG')
        with open(path, 'rb') as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        pages.append({'path': path, 'sha256': digest, 'size': list(sheet.size),
                      'scale': scale, 'entries': entries})
    manifest = {
        'page_size_max': CONTACT_PAGE_SIZE, 'page_size': page_size, 'pages': pages,
        'decoded_candidates': len(cands),
        'note': 'labels are table index / flags / capability; unresolved_palette cells carry '
                'no pixels; no OCR or visual classification was performed by the tool',
    }
    mpath = os.path.join(out_dir, '%s-pages.json' % prefix)
    with open(mpath, 'w') as fh:
        json.dump(manifest, fh, indent=2)
        fh.write('\n')
    manifest['manifest'] = mpath
    return manifest


# --------------------------------------------------------------------------
# CLI

def _main(argv):
    args = [a for a in argv if not a.startswith('--')]
    flags = [a for a in argv if a.startswith('--')]
    opts = {}
    for f in flags:
        k, _, v = f[2:].partition('=')
        opts[k] = v
    if len(args) != 1:
        sys.stderr.write('usage: gta_graphics.py ROM [--census=out.json] [--contact=DIR] '
                         '[--contact-scale=N] [--no-hash] [--json]\n')
        return 2
    with open(args[0], 'rb') as fh:
        rom = fh.read()
    model = parse_gta_advance(rom, require_hash='no-hash' not in opts)
    checked = roundtrip(rom, model)
    report = census_report(rom, model, checked)
    if opts.get('contact'):
        report['contact_sheets'] = contact_sheets(model, opts['contact'],
                                                  scale=int(opts.get('contact-scale') or 1))
    if opts.get('census'):
        with open(opts['census'], 'w') as fh:
            json.dump(report, fh, indent=2)
            fh.write('\n')
    if 'json' in opts:
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write('\n')
    else:
        for k, v in report['counts'].items():
            print('%-28s %s' % (k, v))
        print('%-28s %s' % ('roundtrip_spans', checked))
        for status in DECODED_STATUSES:
            print('%-28s %s' % (status + '_ids', ' '.join(
                c.desc.candidate_id for c in model.by_status(status))))
        for c in model.by_status(STATUS_UNRESOLVED):
            print('unresolved %s: %s' % (c.desc.candidate_id, c.reason))
        for c in model.by_status(STATUS_REJECTED):
            print('rejected %s: %s' % (c.desc.candidate_id, c.reason))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
