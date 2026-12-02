"""GTA Advance (GBA, `BGTE`) - read-only Model -> Part -> Source inventory for
the OBJ sprite records the parent traced at runtime.

Scope of this module
--------------------
A *model* record (`M`) names 1..6 *part* descriptors (`D`) through a pointer
array, carries a 32-byte base palette pointer and a flags word whose bit 3
says whether every part's source is a BIOS RL (`0x30`) stream. A part names a
source blob, a nominal byte count, a native OBJ shape and two signed local
offsets. This module reads those three layers from an *explicit* iterable of
candidate model offsets, keeps every parent/part/source edge, reports aliases
and conflicting contexts, and can render one part *view* to RGBA. It writes
nothing, composes nothing and does not walk the cartridge on its own.

Measured layout (file coordinates; `*_bus` fields are raw bus words)
--------------------------------------------------------------------
M, at least 36 bytes, 4-aligned::

    +0  ..+11  raw, meaning unknown, preserved      (`raw0`)
    +12  u8    part count, 1..6
    +13 ..+15  raw, preserved                       (`raw13`)
    +16  u32   part pointer array (bus), `count` words
    +20  u32   base palette (bus), 32 bytes = 16 BGR555 words
    +24 ..+33  raw, preserved                       (`raw24`)
    +34  u16   flags; bit 3 (0x0008) = sources are RL streams

D, at least 17 bytes, 4-aligned::

    +0  u8  width  (pixels)      +1  u8  height (pixels)
    +2  u8  unknown2             +3  u8  unknown3        (preserved raw)
    +4  u32 source (bus)         +8  u32 nominal byte count
    +12 s16 local x offset       +14 s16 local y offset  (metadata only)
    +16 u8  bit 0 = alternate view present

Original example on SOURCE_SHA256: M at 0xA824DC (count 1, part array
0x08F72298, palette 0x08A824BC, flags 0x0028); D at 0xA824A8 (16x16, source
0x08A82430, nominal 128, no alternate).

Resource bytes
--------------
`required_bytes = nominal * 2` exactly when width == 32, height == 64 and the
alternate bit is set; otherwise `nominal`. A required count that is zero,
exceeds 0xFFFF or is not a multiple of 4 is rejected as unsafe for the DMA the
runtime performs. For a compressed part the strict decoder of
`gta_compression` is the authority: the *whole* declared output is kept and
`size_match` records whether it equals `required_bytes` - nothing is
truncated to the nominal. Raw sources are never magic-sniffed; their extent is
`required_bytes` from the source offset and must lie inside the image.

Views
-----
A flagged 32x64 part with 2048 bytes exposes two view records: primary
(byte offset 0, 32x64) and alternate (byte offset 1024, 64x32). It is not a
32x128 sprite. The consumer selects the second view together with a quarter
turn of the object; this module does not claim the alternate pixels are an
exact rotation of the primary ones - that is a rendering-side observation for
the parent to make on real frames.

Rendering a view needs an explicit `obj_mapping='1d'`. The only observed
evidence is gameplay I/O with DISPCNT bit 6 = 1 (one-dimensional OBJ tile
mapping); no claim is made that every context uses it, so the caller states
it. Pixels are 4bpp, 8x8 tiles in row-major order, local index 0 transparent,
the 16 base palette words kept raw BGR555.

Palette provenance
------------------
The base palette pointer at M+20 was PROVEN by the factory call at bus
`0x0806006A`, which then runs `0x08014B34`, on SOURCE_SHA256. Palette bytes the
runtime writes over the base afterwards are *runtime overrides*: separate,
unknown, and not modelled here (`PALETTE_OVERRIDE_STATUS`).

What is not claimed
-------------------
* No root-reachability or full-ROM census. `pointer_run_targets()` merely
  returns what `gta_compression.walk_pointer_run` sees so the parent can hand
  those targets - a *mixed* run, not one table - to `build_inventory`.
* Candidates that fail the layout are kept with a reason and offset. They
  are "not a model here", never "not text" or any other positive label.
* Model composition from signed offsets is out of scope; the offsets are
  metadata and no composite API is declared.
* No writer, no reinjection.
"""

import struct

from . import gta_compression as _rle
from . import gta_text as _text

BUS_BASE = _text.BUS_BASE
SOURCE_SHA256 = _text.SOURCE_SHA256
rom_off = _rle.rom_off
walk_pointer_run = _rle.walk_pointer_run

MODEL_SIZE = 36
PART_SIZE = 17
MODEL_COUNT_MIN = 1
MODEL_COUNT_MAX = 6
PALETTE_WORDS = 16
PALETTE_BYTES = PALETTE_WORDS * 2
TILE_BYTES = 32            # 4bpp 8x8
FLAG_COMPRESSED = 0x0008   # M+34 bit 3
ALTERNATE_BIT = 0x01       # D+16 bit 0
DMA_ALIGN = 4
DMA_MAX_BYTES = 0xFFFF

#: The twelve native OBJ (width, height) pairs: square, horizontal, vertical.
OBJ_SHAPES = frozenset((
    (8, 8), (16, 16), (32, 32), (64, 64),
    (16, 8), (32, 8), (32, 16), (64, 32),
    (8, 16), (8, 32), (16, 32), (32, 64),
))

#: The shape whose alternate bit doubles the resource and yields two views.
ALTERNATE_SHAPE = (32, 64)
ALTERNATE_VIEW_SHAPE = (64, 32)

#: Bus addresses of the code path that proved M+20 is the base palette source.
PALETTE_FACTORY_CALL_BUS = 0x0806006A
PALETTE_FACTORY_TARGET_BUS = 0x08014B34
PALETTE_OVERRIDE_STATUS = 'runtime_override_unknown'

#: Observed on gameplay I/O: DISPCNT bit 6 set. Evidence, not a universal claim.
OBSERVED_DISPCNT_OBJ_1D = True
OBJ_MAPPING_1D = '1d'

#: Original records the layout was measured on (file offsets, SOURCE_SHA256).
ORIGINAL_MODEL_OFFSET = 0xA824DC
ORIGINAL_PART_OFFSET = 0xA824A8

_MODEL = struct.Struct('<12sB3sII10sH')
_PART = struct.Struct('<BBBBIIhhB')
_U32 = struct.Struct('<I')
_U16 = struct.Struct('<H')

# Closed reason vocabulary.
R_MODEL_OUT_OF_RANGE = 'model_out_of_range'
R_MODEL_UNALIGNED = 'model_unaligned'
R_BAD_COUNT = 'bad_count'
R_PART_ARRAY_NOT_ROM = 'part_array_not_rom'
R_PART_POINTER_NOT_ROM = 'part_pointer_not_rom'
R_PALETTE_NOT_ROM = 'palette_not_rom'
R_PART_OUT_OF_RANGE = 'part_out_of_range'
R_PART_UNALIGNED = 'part_unaligned'
R_BAD_SHAPE = 'bad_shape'
R_ZERO_BYTES = 'zero_bytes'
R_U16_OVERFLOW = 'u16_overflow'
R_UNALIGNED_DMA = 'unaligned_dma'
R_SOURCE_NOT_ROM = 'source_not_rom'
R_RAW_OVERRUN = 'raw_overrun'
R_RLE = 'rle'                      # detail carries the gta_compression reason
R_VIEW_OUT_OF_BOUND = 'view_out_of_bound'
R_OBJ_MAPPING = 'obj_mapping_required'
R_AMBIGUOUS_CONTEXT = 'ambiguous_context'
R_NO_CONTEXT = 'no_context'
REASONS = frozenset((
    R_MODEL_OUT_OF_RANGE, R_MODEL_UNALIGNED, R_BAD_COUNT, R_PART_ARRAY_NOT_ROM,
    R_PART_POINTER_NOT_ROM, R_PALETTE_NOT_ROM, R_PART_OUT_OF_RANGE, R_PART_UNALIGNED,
    R_BAD_SHAPE, R_ZERO_BYTES, R_U16_OVERFLOW, R_UNALIGNED_DMA, R_SOURCE_NOT_ROM,
    R_RAW_OVERRUN, R_RLE, R_VIEW_OUT_OF_BOUND, R_OBJ_MAPPING, R_AMBIGUOUS_CONTEXT, R_NO_CONTEXT,
))


class GtaSpriteError(Exception):
    """A record that fails the measured layout. `reason` is one of REASONS."""

    def __init__(self, reason, detail=''):
        if reason not in REASONS:
            raise ValueError('unknown reason %r' % (reason,))
        self.reason = reason
        self.detail = detail
        Exception.__init__(self, reason + (': ' + detail if detail else ''))


def _in_rom(bus, rom_len, size):
    """File offset of `bus` when `size` bytes fit in the image, else None."""
    off = rom_off(bus)
    if off is None or off + size > rom_len:
        return None
    return off


# --------------------------------------------------------------------------
# raw records

class ModelRecord:
    """The 36 bytes at `offset`, fields split, unknown runs preserved raw."""

    __slots__ = ('offset', 'raw0', 'count', 'raw13', 'part_array_bus', 'palette_bus',
                 'raw24', 'flags')

    def __init__(self, offset, raw0, count, raw13, part_array_bus, palette_bus, raw24, flags):
        self.offset = offset
        self.raw0, self.count, self.raw13 = raw0, count, raw13
        self.part_array_bus, self.palette_bus = part_array_bus, palette_bus
        self.raw24, self.flags = raw24, flags

    @property
    def compressed(self):
        return bool(self.flags & FLAG_COMPRESSED)

    @property
    def part_array_off(self):
        return rom_off(self.part_array_bus)

    @property
    def palette_off(self):
        return rom_off(self.palette_bus)

    def serialize(self):
        return _MODEL.pack(self.raw0, self.count, self.raw13, self.part_array_bus,
                           self.palette_bus, self.raw24, self.flags)

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset, 'count': self.count,
                'part_array_bus': '0x%08X' % self.part_array_bus,
                'palette_bus': '0x%08X' % self.palette_bus,
                'flags': '0x%04X' % self.flags, 'compressed': self.compressed,
                'raw0': self.raw0.hex(), 'raw13': self.raw13.hex(), 'raw24': self.raw24.hex()}


def read_model(rom, offset):
    """Unpack M at `offset`. Only range and alignment are checked here."""
    if offset < 0 or offset + MODEL_SIZE > len(rom):
        raise GtaSpriteError(R_MODEL_OUT_OF_RANGE, '0x%X' % offset)
    if offset % 4:
        raise GtaSpriteError(R_MODEL_UNALIGNED, '0x%X' % offset)
    return ModelRecord(offset, *_MODEL.unpack_from(rom, offset))


class PartRecord:
    """The 17 bytes at `offset`, fields split, unknown bytes preserved."""

    __slots__ = ('offset', 'width', 'height', 'unknown2', 'unknown3', 'source_bus', 'nominal',
                 'local_x', 'local_y', 'flags16')

    def __init__(self, offset, width, height, unknown2, unknown3, source_bus, nominal,
                 local_x, local_y, flags16):
        self.offset = offset
        self.width, self.height, self.unknown2, self.unknown3 = width, height, unknown2, unknown3
        self.source_bus, self.nominal = source_bus, nominal
        self.local_x, self.local_y, self.flags16 = local_x, local_y, flags16

    @property
    def shape(self):
        return (self.width, self.height)

    @property
    def alternate(self):
        return bool(self.flags16 & ALTERNATE_BIT)

    @property
    def doubling_applies(self):
        return self.alternate and self.shape == ALTERNATE_SHAPE

    @property
    def required_bytes(self):
        return self.nominal * 2 if self.doubling_applies else self.nominal

    @property
    def geometry_bytes(self):
        """Bytes one 4bpp picture of this shape occupies."""
        return self.width * self.height // 2

    @property
    def source_off(self):
        return rom_off(self.source_bus)

    def serialize(self):
        return _PART.pack(self.width, self.height, self.unknown2, self.unknown3, self.source_bus,
                          self.nominal, self.local_x, self.local_y, self.flags16)

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset, 'width': self.width, 'height': self.height,
                'unknown2': self.unknown2, 'unknown3': self.unknown3,
                'source_bus': '0x%08X' % self.source_bus, 'nominal': self.nominal,
                'local_x': self.local_x, 'local_y': self.local_y, 'flags16': self.flags16,
                'alternate': self.alternate, 'doubling_applies': self.doubling_applies,
                'required_bytes': self.required_bytes}


def read_part(rom, offset):
    if offset < 0 or offset + PART_SIZE > len(rom):
        raise GtaSpriteError(R_PART_OUT_OF_RANGE, '0x%X' % offset)
    if offset % 4:
        raise GtaSpriteError(R_PART_UNALIGNED, '0x%X' % offset)
    return PartRecord(offset, *_PART.unpack_from(rom, offset))


def check_part_geometry(part):
    """Raise unless shape and required byte count are usable by the runtime."""
    if part.shape not in OBJ_SHAPES:
        raise GtaSpriteError(R_BAD_SHAPE, '%dx%d at 0x%X' % (part.width, part.height, part.offset))
    req = part.required_bytes
    if req == 0:
        raise GtaSpriteError(R_ZERO_BYTES, 'part 0x%X' % part.offset)
    if req > DMA_MAX_BYTES:
        raise GtaSpriteError(R_U16_OVERFLOW, '%d at 0x%X' % (req, part.offset))
    if req % DMA_ALIGN:
        raise GtaSpriteError(R_UNALIGNED_DMA, '%d at 0x%X' % (req, part.offset))


# --------------------------------------------------------------------------
# sources and views

class View:
    """One renderable window into a source's resource bytes."""

    __slots__ = ('role', 'byte_offset', 'width', 'height')

    def __init__(self, role, byte_offset, width, height):
        self.role, self.byte_offset, self.width, self.height = role, byte_offset, width, height

    @property
    def byte_length(self):
        return self.width * self.height // 2

    def as_dict(self):
        return {'role': self.role, 'byte_offset': self.byte_offset,
                'width': self.width, 'height': self.height}


def views_for(part):
    """View records a part exposes. Two for a flagged 32x64, else one."""
    if part.doubling_applies:
        half = part.nominal
        return (View('primary', 0, ALTERNATE_SHAPE[0], ALTERNATE_SHAPE[1]),
                View('alternate', half, ALTERNATE_VIEW_SHAPE[0], ALTERNATE_VIEW_SHAPE[1]))
    return (View('primary', 0, part.width, part.height),)


class Source:
    """Resource bytes behind one source offset, as ONE context read them.
    A context is (model compression flag, required bytes, width, height);
    the same offset read under another context is another `Source`.

    `compressed` comes from the *model* flag, never from the first byte.
    For compressed sources `stream` is the strict `RleStream`, `data` its
    full decode and `extent` the encoded length in the image. For raw sources
    `data` is `required_bytes` from `offset` and `extent == required_bytes`.
    """

    __slots__ = ('offset', 'compressed', 'required_bytes', 'stream', 'data', 'extent')

    def __init__(self, offset, compressed, required_bytes, stream, data, extent):
        self.offset, self.compressed, self.required_bytes = offset, compressed, required_bytes
        self.stream, self.data, self.extent = stream, data, extent

    @property
    def size_match(self):
        return len(self.data) == self.required_bytes

    def as_dict(self):
        d = {'offset': '0x%06X' % self.offset, 'compressed': self.compressed,
             'required_bytes': self.required_bytes, 'data_len': len(self.data),
             'size_match': self.size_match, 'extent': self.extent}
        if self.stream is not None:
            d['declared_len'] = self.stream.declared_len
        return d


def read_source(rom, part, compressed, max_output=_rle.DEFAULT_MAX_OUTPUT):
    """Follow `part.source_bus` under the model's compression flag."""
    check_part_geometry(part)
    req = part.required_bytes
    off = part.source_off
    if off is None or off >= len(rom):
        raise GtaSpriteError(R_SOURCE_NOT_ROM, '0x%08X at part 0x%X' % (part.source_bus, part.offset))
    if compressed:
        try:
            stream = _rle.decode_stream(rom, off, None, max_output)
        except _rle.GtaCompressionError as e:
            raise GtaSpriteError(R_RLE, '%s: %s' % (e.reason, e.detail))
        return Source(off, True, req, stream, stream.decode(), stream.encoded_len)
    if off + req > len(rom):
        raise GtaSpriteError(R_RAW_OVERRUN, '0x%X + %d beyond 0x%X' % (off, req, len(rom)))
    return Source(off, False, req, None, bytes(rom[off:off + req]), req)


# --------------------------------------------------------------------------
# palette and rendering

class Palette:
    """16 raw BGR555 words read at the model's palette pointer."""

    __slots__ = ('offset', 'words')

    def __init__(self, offset, words):
        self.offset, self.words = offset, tuple(words)

    @property
    def provenance(self):
        return {'source': 'M+20', 'proven_by_call_bus': '0x%08X' % PALETTE_FACTORY_CALL_BUS,
                'proven_target_bus': '0x%08X' % PALETTE_FACTORY_TARGET_BUS,
                'runtime_override': PALETTE_OVERRIDE_STATUS}

    def rgba(self, index):
        return bgr555_to_rgba(self.words[index])

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset,
                'words': ['0x%04X' % w for w in self.words], 'provenance': self.provenance}


def read_palette(rom, model):
    off = _in_rom(model.palette_bus, len(rom), PALETTE_BYTES)
    if off is None:
        raise GtaSpriteError(R_PALETTE_NOT_ROM, '0x%08X at model 0x%X' % (model.palette_bus, model.offset))
    return Palette(off, struct.unpack_from('<16H', rom, off))


def bgr555_to_rgba(word):
    return ((word & 0x1F) << 3, ((word >> 5) & 0x1F) << 3, ((word >> 10) & 0x1F) << 3, 255)


def render_view(source, view, palette, obj_mapping=None):
    """RGBA bytes (width*height*4) of `view` over `source.data`.

    `obj_mapping` must be given as `'1d'`: tiles are 8x8, 4bpp, consecutive in
    row-major order (DISPCNT bit 6 = 1, as observed on gameplay I/O). Local
    index 0 is transparent (alpha 0). Raises view_out_of_bound when the
    source holds fewer bytes than the view needs - a nominal shorter than the
    geometry is reported, not padded.
    """
    if obj_mapping != OBJ_MAPPING_1D:
        raise GtaSpriteError(R_OBJ_MAPPING, "pass obj_mapping='1d' explicitly; got %r" % (obj_mapping,))
    w, h = view.width, view.height
    start, end = view.byte_offset, view.byte_offset + view.byte_length
    if end > len(source.data):
        raise GtaSpriteError(R_VIEW_OUT_OF_BOUND, '%s view needs bytes %d..%d, source has %d'
                             % (view.role, start, end, len(source.data)))
    data = source.data
    tiles_x = w // 8
    out = bytearray(w * h * 4)
    colours = [bytes(palette.rgba(i)) for i in range(PALETTE_WORDS)]
    colours[0] = bytes((0, 0, 0, 0))
    for y in range(h):
        ty, py = divmod(y, 8)
        row_base = y * w * 4
        for x in range(w):
            tx, px = divmod(x, 8)
            tile = start + (ty * tiles_x + tx) * TILE_BYTES
            b = data[tile + py * 4 + px // 2]
            idx = b & 0x0F if px % 2 == 0 else b >> 4
            o = row_base + x * 4
            out[o:o + 4] = colours[idx]
    return bytes(out)


# --------------------------------------------------------------------------
# inventory

class Context:
    """How one parent model asks a part's source to be read: the model's
    compression flag plus the part's required bytes and geometry. Two parents
    that agree on all four share a context key; the key never includes the
    model offset, so read results are parent-order independent."""

    __slots__ = ('compressed', 'required_bytes', 'width', 'height')

    def __init__(self, compressed, required_bytes, width, height):
        self.compressed, self.required_bytes = bool(compressed), required_bytes
        self.width, self.height = width, height

    @property
    def key(self):
        return (self.compressed, self.required_bytes, self.width, self.height)

    def __eq__(self, other):
        return isinstance(other, Context) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def as_dict(self):
        return {'compressed': self.compressed, 'required_bytes': self.required_bytes,
                'width': self.width, 'height': self.height}


class ContextRead:
    """Outcome of reading a part's source under one context: `source` when it
    parsed, else `reason`/`detail`. `parents` lists every model that asked
    for this context, in candidate order."""

    __slots__ = ('context', 'source', 'reason', 'detail', 'parents')

    def __init__(self, context, source=None, reason=None, detail=''):
        self.context, self.source, self.reason, self.detail = context, source, reason, detail
        self.parents = []

    @property
    def accepted(self):
        return self.reason is None

    def as_dict(self):
        d = self.context.as_dict()
        d['parents'] = ['0x%06X' % p for p in self.parents]
        if self.source is not None:
            d['source'] = self.source.as_dict()
        if self.reason is not None:
            d['reason'], d['detail'] = self.reason, self.detail
        return d


class PartEntry:
    """One part offset: its record (or the read error), every parent edge and
    every context it was read under. Nothing is chosen on the caller's behalf."""

    __slots__ = ('offset', 'part', 'reason', 'detail', 'parents', 'contexts')

    def __init__(self, offset, part=None, reason=None, detail=''):
        self.offset, self.part, self.reason, self.detail = offset, part, reason, detail
        self.parents = []          # model offsets, one per edge, in candidate order
        self.contexts = {}         # Context.key -> ContextRead, insertion order

    @property
    def readable(self):
        """The 17 bytes parsed as a record (says nothing about the source)."""
        return self.part is not None

    @property
    def accepted(self):
        """At least one context produced a source."""
        return any(c.accepted for c in self.contexts.values())

    @property
    def accepted_reads(self):
        return [c for c in self.contexts.values() if c.accepted]

    @property
    def source_offset(self):
        return self.part.source_off if self.part is not None else None

    @property
    def views(self):
        return views_for(self.part) if self.part is not None else ()

    @property
    def conflicting(self):
        """Parents disagree on how to read this part's bytes."""
        return len(self.contexts) > 1

    def select(self, context=None):
        """The single accepted ContextRead, or the one matching `context`.

        Raises ambiguous_context when more than one accepted context exists
        and none was named; no_context when nothing accepted matches.
        """
        reads = self.accepted_reads
        if context is not None:
            key = context.key if isinstance(context, Context) else tuple(context)
            for r in reads:
                if r.context.key == key:
                    return r
            raise GtaSpriteError(R_NO_CONTEXT, 'part 0x%X has no accepted context %r' % (self.offset, key))
        if not reads:
            raise GtaSpriteError(R_NO_CONTEXT, 'part 0x%X has no accepted context' % self.offset)
        if len(reads) > 1:
            raise GtaSpriteError(R_AMBIGUOUS_CONTEXT, 'part 0x%X has %d accepted contexts; name one'
                                 % (self.offset, len(reads)))
        return reads[0]

    def as_dict(self):
        d = self.part.as_dict() if self.part is not None else {'offset': '0x%06X' % self.offset}
        if self.reason is not None:
            d['reason'], d['detail'] = self.reason, self.detail
        d['parents'] = ['0x%06X' % p for p in self.parents]
        d['aliases'] = len(self.parents)
        d['views'] = [v.as_dict() for v in self.views]
        d['contexts'] = [c.as_dict() for c in self.contexts.values()]
        d['conflicting'] = self.conflicting
        return d


class SourceEntry:
    """One source offset with every (part, context) that reached it and each
    context's own read. No representative bytes are picked."""

    __slots__ = ('offset', 'reads', 'edges')

    def __init__(self, offset):
        self.offset = offset
        self.reads = {}        # Context.key -> ContextRead (shared with the PartEntry)
        self.edges = []        # (part_offset, model_offset, Context.key), every edge

    @property
    def contexts(self):
        return list(self.reads.values())

    @property
    def accepted_reads(self):
        return [r for r in self.reads.values() if r.accepted]

    @property
    def conflicting(self):
        return len(self.reads) > 1

    @property
    def compressed(self):
        """The flag when every context agrees, else None."""
        flags = set(k[0] for k in self.reads)
        return flags.pop() if len(flags) == 1 else None

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset,
                'contexts': [r.as_dict() for r in self.reads.values()],
                'edges': [{'part': '0x%06X' % p, 'model': '0x%06X' % m, 'context': list(k)}
                          for p, m, k in self.edges],
                'aliases': len(self.edges), 'conflicting': self.conflicting}


class ModelEntry:
    """An accepted model header with its palette and part edges."""

    __slots__ = ('model', 'palette', 'part_offsets')

    def __init__(self, model, palette, part_offsets):
        self.model, self.palette, self.part_offsets = model, palette, list(part_offsets)

    def as_dict(self):
        d = self.model.as_dict()
        d['palette'] = self.palette.as_dict()
        d['parts'] = ['0x%06X' % p for p in self.part_offsets]
        return d


class Rejected:
    """A candidate offset that is not a model under the measured layout."""

    __slots__ = ('offset', 'reason', 'detail')

    def __init__(self, offset, reason, detail):
        self.offset, self.reason, self.detail = offset, reason, detail

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset, 'reason': self.reason, 'detail': self.detail}


class Inventory:
    """Models, parts and sources reached from the given candidates, every
    edge kept. Each candidate offset is read once whatever the outcome; a
    part named by two models has two parents; a source named under two
    contexts has two reads."""

    def __init__(self):
        self.models = {}       # offset -> ModelEntry
        self.parts = {}        # offset -> PartEntry
        self.sources = {}      # offset -> SourceEntry
        self.rejected = {}     # offset -> Rejected, candidate order
        self.edges = 0         # model -> part edges, aliases included

    def counts(self):
        parts = list(self.parts.values())
        accepted_parts = [p for p in parts if p.accepted]
        accepted_reads = [r for s in self.sources.values() for r in s.accepted_reads]
        return {
            'models': len(self.models),
            'rejected_candidates': len(self.rejected),
            'edges': self.edges,
            'parts': len(parts),
            'parts_unreadable': sum(1 for p in parts if not p.readable),
            'parts_accepted': len(accepted_parts),
            'parts_rejected_all_contexts': sum(1 for p in parts if p.readable and not p.accepted),
            'parts_aliased': sum(1 for p in parts if len(p.parents) > 1),
            'parts_conflicting': sum(1 for p in parts if p.conflicting),
            'parts_alternate': sum(1 for p in accepted_parts if p.part.doubling_applies),
            'sources': len(self.sources),
            'sources_rle': sum(1 for s in self.sources.values() if s.compressed is True),
            'sources_raw': sum(1 for s in self.sources.values() if s.compressed is False),
            'sources_mixed_flag': sum(1 for s in self.sources.values() if s.compressed is None),
            'sources_size_mismatch': sum(1 for r in accepted_reads if not r.source.size_match),
            'sources_conflicting': sum(1 for s in self.sources.values() if s.conflicting),
        }

    def as_dict(self):
        return {
            'counts': self.counts(),
            'models': [m.as_dict() for m in self.models.values()],
            'parts': [p.as_dict() for p in self.parts.values()],
            'sources': [s.as_dict() for s in self.sources.values()],
            'rejected': [r.as_dict() for r in self.rejected.values()],
            'palette_provenance': Palette(0, (0,) * PALETTE_WORDS).provenance,
        }


def _model_part_offsets(rom, model):
    """File offsets of the `count` part pointers, or raise."""
    if not MODEL_COUNT_MIN <= model.count <= MODEL_COUNT_MAX:
        raise GtaSpriteError(R_BAD_COUNT, '%d at 0x%X' % (model.count, model.offset))
    arr = _in_rom(model.part_array_bus, len(rom), model.count * 4)
    if arr is None or arr % 4:
        raise GtaSpriteError(R_PART_ARRAY_NOT_ROM, '0x%08X at 0x%X' % (model.part_array_bus, model.offset))
    offs = []
    for i in range(model.count):
        bus = _U32.unpack_from(rom, arr + i * 4)[0]
        off = _in_rom(bus, len(rom), PART_SIZE)
        if off is None:
            raise GtaSpriteError(R_PART_POINTER_NOT_ROM, 'word %d = 0x%08X at 0x%X' % (i, bus, arr))
        offs.append(off)
    return offs


def _part_entry(rom, poff):
    try:
        return PartEntry(poff, read_part(rom, poff))
    except GtaSpriteError as e:
        return PartEntry(poff, reason=e.reason, detail=e.detail)


def _context_read(rom, part, ctx, max_output):
    try:
        src = read_source(rom, part, ctx.compressed, max_output)
    except GtaSpriteError as e:
        return ContextRead(ctx, reason=e.reason, detail=e.detail)
    return ContextRead(ctx, source=src)


def build_inventory(rom, candidates, max_output=_rle.DEFAULT_MAX_OUTPUT):
    """Read every distinct offset in `candidates` as a model and follow it.

    Each offset is read once; a repeated offset adds nothing (models and
    rejections alike). A candidate whose header fails lands in
    `inventory.rejected` with its reason. A part that cannot be read keeps its
    offset, error and parents with no invented field values. A readable part
    is read once per distinct context; a failed context never hides another
    context's success and no context is preferred.
    """
    inv = Inventory()
    for off in candidates:
        if off in inv.models or off in inv.rejected:
            continue
        try:
            model = read_model(rom, off)
            part_offs = _model_part_offsets(rom, model)
            palette = read_palette(rom, model)
        except GtaSpriteError as e:
            inv.rejected[off] = Rejected(off, e.reason, e.detail)
            continue
        inv.models[off] = ModelEntry(model, palette, part_offs)
        for poff in part_offs:
            inv.edges += 1
            entry = inv.parts.get(poff)
            if entry is None:
                entry = inv.parts[poff] = _part_entry(rom, poff)
            entry.parents.append(off)
            if not entry.readable:
                continue
            part = entry.part
            ctx = Context(model.compressed, part.required_bytes, part.width, part.height)
            read = entry.contexts.get(ctx.key)
            if read is None:
                read = entry.contexts[ctx.key] = _context_read(rom, part, ctx, max_output)
            read.parents.append(off)
            soff = part.source_off
            if soff is not None:
                sentry = inv.sources.get(soff)
                if sentry is None:
                    sentry = inv.sources[soff] = SourceEntry(soff)
                sentry.reads.setdefault(ctx.key, read)
                sentry.edges.append((poff, off, ctx.key))
    return inv


def select_source(inventory, part_offset, context=None):
    """The `Source` to render for `part_offset`: the only accepted context, or
    the one named by `context` (a `Context` or its key tuple). Refuses to
    guess between conflicting contexts."""
    entry = inventory.parts.get(part_offset)
    if entry is None:
        raise GtaSpriteError(R_NO_CONTEXT, 'part 0x%X not in inventory' % part_offset)
    return entry.select(context).source


def pointer_run_targets(rom, start=_rle.OBSERVED_POINTER_RUN_START, limit=None):
    """Targets of the observed pointer run, unlabelled. The run mixes model
    records, part arrays and other words; hand the result to `build_inventory`
    and let the layout decide which targets are models."""
    end, targets = walk_pointer_run(rom, start, limit)
    return end, targets
