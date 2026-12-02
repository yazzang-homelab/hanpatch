"""GTA Advance (GBA, `BGTE`) - BIOS run-length (`0x30`) streams and the records
that point at them.

What is known
-------------
The Thumb wrapper at `0x0806B4B0` is `swi 0x15` / `bx lr` = BIOS
`RLUnCompVram`; its neighbour at `0x0806B4AC` is `swi 0x11` = `LZ77UnCompWram`.
A contiguous run of ROM pointers starting at file offset `0xF72298` targets
12-byte-ish records whose second word (`+4`) frequently points at a byte
sequence beginning `30 00 08 00` - a BIOS RL header (type 3, reserved 0, 24-bit
decompressed length). That is the whole factual basis of this module.

What is *not* known, and deliberately not modelled
--------------------------------------------------
* Record word `+0` and word `+8` have no assigned meaning here. `+8` often
  equals the decoded length the `0x30` header declares, and the census reports
  that equality as an observation. It is not used as an acceptance filter and
  it is not turned into a width, a height, a tile count or a palette.
* `+4` is a *candidate* source pointer until a runtime trace shows the
  wrapper being fed from it. The census follows it because the bytes it lands
  on parse as strict RL streams, nothing more.
* A record whose `+4` does not land on `0x30` is reported as
  `no_rle_magic`; that says nothing about what the record is. It may be LZ77,
  raw, or not a record. No LZ77 guessing happens here.
* Neither the pointer run nor the record population is an authoritative
  catalogue. The run is walked until the first non-ROM word; the bounds are
  observed on `SOURCE_SHA256`, not derived from the consumer's index range.

Stream format (GBATEK "BIOS Uncompression Functions", RL)
----------------------------------------------------------
Header u32: bits 0-3 reserved (0), bits 4-7 type (3), bits 8-31 output length.
Then commands: flag byte `f`; if `f & 0x80` copy the next byte `(f & 0x7F) + 3`
times, else copy the next `(f & 0x7F) + 1` bytes literally. The BIOS stops
when it has written *at least* the declared length. This module is strict: a
stream whose last command writes past the declared length is `overrun`, one
that runs out of input is `truncated`. Both are kept as rejection reasons so a
census can count them instead of silently accepting either interpretation.

`RleStream` keeps every command exactly as encoded so `serialize()` of an
unmodified stream is byte-identical to the source. `encode()` is a
deterministic greedy encoder for payloads that *do* change; it makes no
attempt to reproduce the original tool's command boundaries.
"""

import hashlib
import struct

from . import gta_text as _text

BUS_BASE = _text.BUS_BASE
SOURCE_SHA256 = _text.SOURCE_SHA256

RLE_TYPE = 3
RLE_MAGIC = 0x30           # type 3 in the high nibble, reserved low nibble 0
HEADER_SIZE = 4
MAX_DECLARED = 0xFFFFFF    # 24-bit length field
LITERAL_MAX = 0x80         # (0x7F) + 1
RUN_MIN = 3
RUN_MAX = 0x82             # (0x7F) + 3

#: Output cap for a single stream when the caller gives none. Big enough for
#: any VRAM-sized asset, small enough that a stray pointer cannot make the
#: decoder allocate the whole cartridge.
DEFAULT_MAX_OUTPUT = 0x40000

#: Thumb `swi 0x15; bx lr` (RLUnCompVram) and `swi 0x11; bx lr` (LZ77UnCompWram)
#: measured on SOURCE_SHA256. Bus addresses.
RLUNCOMP_VRAM_WRAPPER = 0x0806B4B0
LZ77_WRAM_WRAPPER = 0x0806B4AC

#: First word of the pointer run the parent observed (file offset). Its end is
#: derived from the bytes by `walk_pointer_run`, never hard-coded.
OBSERVED_POINTER_RUN_START = 0xF72298

RECORD_SIZE = 12
_REC = struct.Struct('<3I')
_U32 = struct.Struct('<I')

# Rejection reasons - a closed vocabulary so census JSON stays comparable.
R_SHORT_HEADER = 'short_header'
R_BAD_MAGIC = 'bad_magic'
R_ZERO_LENGTH = 'zero_length'
R_OUTPUT_LIMIT = 'output_limit'
R_TRUNCATED = 'truncated'
R_OVERRUN = 'overrun'
R_RECORD_OUT_OF_RANGE = 'record_out_of_range'
R_SOURCE_NOT_ROM = 'source_not_rom'
R_NO_RLE_MAGIC = 'no_rle_magic'
REASONS = frozenset((R_SHORT_HEADER, R_BAD_MAGIC, R_ZERO_LENGTH, R_OUTPUT_LIMIT,
                     R_TRUNCATED, R_OVERRUN, R_RECORD_OUT_OF_RANGE, R_SOURCE_NOT_ROM,
                     R_NO_RLE_MAGIC))


class GtaCompressionError(Exception):
    """A stream or record that fails a strict check. `reason` is one of REASONS."""

    def __init__(self, reason, detail=''):
        if reason not in REASONS:
            raise ValueError('unknown reason %r' % (reason,))
        self.reason = reason
        self.detail = detail
        Exception.__init__(self, reason + (': ' + detail if detail else ''))


# --------------------------------------------------------------------------
# stream model

class RleCommand:
    """One encoded command. `run` is a (count, byte) pair, `literal` is bytes.
    The flag byte is re-derived from the payload, so it cannot disagree."""

    __slots__ = ('literal', 'run_count', 'run_byte')

    def __init__(self, literal=None, run_count=None, run_byte=None):
        if literal is not None:
            if run_count is not None or run_byte is not None:
                raise ValueError('command is either literal or run')
            if not 1 <= len(literal) <= LITERAL_MAX:
                raise ValueError('literal length %d outside 1..%d' % (len(literal), LITERAL_MAX))
            self.literal = bytes(literal)
            self.run_count = self.run_byte = None
        else:
            if run_count is None or run_byte is None:
                raise ValueError('run needs count and byte')
            if not RUN_MIN <= run_count <= RUN_MAX:
                raise ValueError('run length %d outside %d..%d' % (run_count, RUN_MIN, RUN_MAX))
            if not 0 <= run_byte <= 0xFF:
                raise ValueError('run byte %r' % (run_byte,))
            self.literal = None
            self.run_count, self.run_byte = run_count, run_byte

    @property
    def is_run(self):
        return self.literal is None

    @property
    def output_len(self):
        return self.run_count if self.is_run else len(self.literal)

    @property
    def encoded_len(self):
        return 2 if self.is_run else 1 + len(self.literal)

    def output(self):
        return bytes((self.run_byte,)) * self.run_count if self.is_run else self.literal

    def serialize(self):
        if self.is_run:
            return bytes((0x80 | (self.run_count - RUN_MIN), self.run_byte))
        return bytes((len(self.literal) - 1,)) + self.literal

    def __eq__(self, other):
        return isinstance(other, RleCommand) and self.serialize() == other.serialize()

    def __repr__(self):
        if self.is_run:
            return 'RleCommand(run_count=%d, run_byte=0x%02X)' % (self.run_count, self.run_byte)
        return 'RleCommand(literal=%r)' % (self.literal,)


class RleStream:
    """A strictly parsed (or freshly encoded) stream. `serialize()` of a
    parsed, unmodified stream equals the source bytes it came from."""

    __slots__ = ('declared_len', 'commands')

    def __init__(self, declared_len, commands):
        if not 1 <= declared_len <= MAX_DECLARED:
            raise ValueError('declared length %d outside 1..0x%X' % (declared_len, MAX_DECLARED))
        self.declared_len = declared_len
        self.commands = list(commands)
        total = sum(c.output_len for c in self.commands)
        if total != declared_len:
            raise ValueError('commands produce %d bytes, header declares %d' % (total, declared_len))

    @property
    def encoded_len(self):
        """Header plus every command, in bytes."""
        return HEADER_SIZE + sum(c.encoded_len for c in self.commands)

    def header(self):
        return _U32.pack(RLE_MAGIC | (self.declared_len << 8))

    def serialize(self):
        return self.header() + b''.join(c.serialize() for c in self.commands)

    def decode(self):
        return b''.join(c.output() for c in self.commands)

    def summary(self):
        out = self.decode()
        return {
            'declared_len': self.declared_len,
            'encoded_len': self.encoded_len,
            'commands': len(self.commands),
            'runs': sum(1 for c in self.commands if c.is_run),
            'literals': sum(1 for c in self.commands if not c.is_run),
            'output_sha256': hashlib.sha256(out).hexdigest(),
        }


# --------------------------------------------------------------------------
# strict decoder

def parse_header(buf, off=0, bound=None):
    """Declared output length of the RL header at `buf[off:]`, or raise."""
    bound = len(buf) if bound is None else min(bound, len(buf))
    if off < 0 or off + HEADER_SIZE > bound:
        raise GtaCompressionError(R_SHORT_HEADER, 'need %d bytes at 0x%X' % (HEADER_SIZE, off))
    if buf[off] != RLE_MAGIC:
        raise GtaCompressionError(R_BAD_MAGIC, 'byte 0x%02X at 0x%X' % (buf[off], off))
    declared = int.from_bytes(buf[off + 1:off + 4], 'little')
    if declared == 0:
        raise GtaCompressionError(R_ZERO_LENGTH, 'header at 0x%X' % off)
    return declared


def decode_stream(buf, off=0, bound=None, max_output=DEFAULT_MAX_OUTPUT):
    """Parse the stream at `buf[off:bound]` strictly into an `RleStream`.

    Never reads at or past `bound` (default: end of `buf`). Raises
    GtaCompressionError with one of: short_header, bad_magic, zero_length,
    output_limit (declared length > `max_output`), truncated (a command needs
    bytes beyond `bound`), overrun (the final command would write past the
    declared length - the BIOS tolerates this, this decoder does not).
    """
    bound = len(buf) if bound is None else min(bound, len(buf))
    declared = parse_header(buf, off, bound)
    if declared > max_output:
        raise GtaCompressionError(R_OUTPUT_LIMIT, '%d > %d' % (declared, max_output))
    p = off + HEADER_SIZE
    produced = 0
    commands = []
    while produced < declared:
        if p >= bound:
            raise GtaCompressionError(R_TRUNCATED, 'flag byte at 0x%X beyond 0x%X' % (p, bound))
        flag = buf[p]
        p += 1
        if flag & 0x80:
            count = (flag & 0x7F) + RUN_MIN
            if p >= bound:
                raise GtaCompressionError(R_TRUNCATED, 'run byte at 0x%X beyond 0x%X' % (p, bound))
            if produced + count > declared:
                raise GtaCompressionError(R_OVERRUN, 'run of %d at 0x%X passes %d'
                                          % (count, p - 1, declared))
            commands.append(RleCommand(run_count=count, run_byte=buf[p]))
            p += 1
        else:
            count = (flag & 0x7F) + 1
            if p + count > bound:
                raise GtaCompressionError(R_TRUNCATED, 'literal of %d at 0x%X beyond 0x%X'
                                          % (count, p, bound))
            if produced + count > declared:
                raise GtaCompressionError(R_OVERRUN, 'literal of %d at 0x%X passes %d'
                                          % (count, p - 1, declared))
            commands.append(RleCommand(literal=buf[p:p + count]))
            p += count
        produced += count
    return RleStream(declared, commands)


def decode(buf, off=0, bound=None, max_output=DEFAULT_MAX_OUTPUT):
    """Decoded bytes of the strict stream at `buf[off:bound]`."""
    return decode_stream(buf, off, bound, max_output).decode()


# --------------------------------------------------------------------------
# deterministic encoder

def encode_stream(data):
    """Greedy encoder: a run of >= RUN_MIN equal bytes becomes a run command
    (split at RUN_MAX), everything else is folded into literals of at most
    LITERAL_MAX. Same input always yields the same commands; the result is
    not expected to match the original tool's boundaries."""
    n = len(data)
    if n == 0:
        raise ValueError('cannot encode an empty payload: header length 0 is not a stream')
    if n > MAX_DECLARED:
        raise ValueError('payload %d exceeds the 24-bit header length' % n)
    data = bytes(data)
    commands = []
    lit_start = None
    i = 0

    def flush(end):
        s = lit_start
        while s < end:
            commands.append(RleCommand(literal=data[s:min(end, s + LITERAL_MAX)]))
            s = min(end, s + LITERAL_MAX)

    while i < n:
        b = data[i]
        j = i + 1
        while j < n and data[j] == b:
            j += 1
        run = j - i
        if run >= RUN_MIN:
            if lit_start is not None:
                flush(i)
                lit_start = None
            while run:
                take = min(run, RUN_MAX)
                if run - take and run - take < RUN_MIN:
                    take = run - RUN_MIN   # leave a legal tail run
                commands.append(RleCommand(run_count=take, run_byte=b))
                run -= take
            i = j
        else:
            if lit_start is None:
                lit_start = i
            i = j
    if lit_start is not None:
        flush(n)
    return RleStream(n, commands)


def encode(data):
    """Header plus commands for `data`; `decode(encode(x)) == x`."""
    return encode_stream(data).serialize()


# --------------------------------------------------------------------------
# records and the pointer run

def rom_off(bus):
    """File offset for a ROM-window bus address, or None."""
    if BUS_BASE <= bus < BUS_BASE + _text.ROM_WINDOW:
        return bus - BUS_BASE
    return None


class Record:
    """Three raw words at `offset`. Only `source_bus` (word +4) has a working
    hypothesis; `word0` and `word8` are carried opaque."""

    __slots__ = ('offset', 'word0', 'source_bus', 'word8')

    def __init__(self, offset, word0, source_bus, word8):
        self.offset, self.word0, self.source_bus, self.word8 = offset, word0, source_bus, word8

    @property
    def source_off(self):
        return rom_off(self.source_bus)

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset, 'word0': '0x%08X' % self.word0,
                'source_bus': '0x%08X' % self.source_bus, 'word8': '0x%08X' % self.word8}


def read_record(rom, offset):
    if offset < 0 or offset % 4 or offset + RECORD_SIZE > len(rom):
        raise GtaCompressionError(R_RECORD_OUT_OF_RANGE, '0x%X' % offset)
    return Record(offset, *_REC.unpack_from(rom, offset))


def walk_pointer_run(rom, start=OBSERVED_POINTER_RUN_START, limit=None):
    """Consecutive aligned words from `start` that are bus addresses inside
    this image. Stops at the first word that is not; returns
    (end_offset_exclusive, [target file offsets in order]). The bound is what
    the bytes show, not a catalogue size."""
    if start % 4 or start < 0 or start >= len(rom):
        raise ValueError('run start 0x%X not an aligned in-image offset' % start)
    limit = len(rom) if limit is None else min(limit, len(rom))
    targets = []
    off = start
    while off + 4 <= limit:
        bus = _U32.unpack_from(rom, off)[0]
        t = rom_off(bus)
        if t is None or t >= len(rom):
            break
        targets.append(t)
        off += 4
    return off, targets


class RecordCheck:
    """Outcome of following one record's `+4` word strictly."""

    __slots__ = ('record', 'stream', 'reason', 'detail', 'aliases')

    def __init__(self, record, stream=None, reason=None, detail='', aliases=1):
        self.record, self.stream, self.reason, self.detail, self.aliases = \
            record, stream, reason, detail, aliases

    @property
    def accepted(self):
        return self.stream is not None

    def as_dict(self):
        d = self.record.as_dict()
        d['aliases'] = self.aliases
        if self.accepted:
            s = self.stream.summary()
            d.update({'status': 'rle_strict', 'source_off': '0x%06X' % self.record.source_off,
                      'declared_len': s['declared_len'], 'encoded_len': s['encoded_len'],
                      'commands': s['commands'], 'runs': s['runs'], 'literals': s['literals'],
                      'output_sha256': s['output_sha256'],
                      'word8_equals_declared_len': self.record.word8 == s['declared_len']})
        else:
            d.update({'status': 'rejected', 'reason': self.reason, 'detail': self.detail})
            if self.record.source_off is not None:
                d['source_off'] = '0x%06X' % self.record.source_off
        return d


def check_record(rom, offset, max_output=DEFAULT_MAX_OUTPUT):
    """Read the record, follow `+4`, decode strictly. Never raises for data
    faults; they become `reason`."""
    try:
        rec = read_record(rom, offset)
    except GtaCompressionError as e:
        return RecordCheck(Record(offset, 0, 0, 0), reason=e.reason, detail=e.detail)
    src = rec.source_off
    if src is None or src >= len(rom):
        return RecordCheck(rec, reason=R_SOURCE_NOT_ROM, detail='0x%08X' % rec.source_bus)
    if rom[src] != RLE_MAGIC:
        return RecordCheck(rec, reason=R_NO_RLE_MAGIC, detail='byte 0x%02X' % rom[src])
    try:
        return RecordCheck(rec, stream=decode_stream(rom, src, max_output=max_output))
    except GtaCompressionError as e:
        return RecordCheck(rec, reason=e.reason, detail=e.detail)


def source_overlaps(checks):
    """Pairs of accepted streams whose encoded extents overlap in the image.
    Distinct records sharing one stream start are aliases, not overlaps."""
    spans = sorted((c.record.source_off, c.record.source_off + c.stream.encoded_len, c.record.offset)
                   for c in checks if c.accepted)
    out = []
    for (a0, a1, ra), (b0, b1, rb) in zip(spans, spans[1:]):
        if b0 < a1 and b0 != a0:
            out.append({'record_a': '0x%06X' % ra, 'record_b': '0x%06X' % rb,
                        'a': ['0x%06X' % a0, '0x%06X' % a1], 'b': ['0x%06X' % b0, '0x%06X' % b1]})
    return out


def find_thumb_bl_callers(rom, target_bus, start=0, end=None):
    """Bus addresses of Thumb `bl` pairs in `rom[start:end]` whose target is
    `target_bus`. Halfword-aligned pattern scan, not a disassembly: a data
    word can match. Report as candidates for a runtime breakpoint."""
    end = len(rom) if end is None else min(end, len(rom))
    hits = []
    for a in range(start & ~1, end - 3, 2):
        h1, h2 = struct.unpack_from('<HH', rom, a)
        if (h1 & 0xF800) != 0xF000 or (h2 & 0xF800) != 0xF800:
            continue
        off = ((h1 & 0x7FF) << 12) | ((h2 & 0x7FF) << 1)
        if off & 0x400000:
            off -= 0x800000
        if BUS_BASE + a + 4 + off == target_bus:
            hits.append(BUS_BASE + a)
    return hits
