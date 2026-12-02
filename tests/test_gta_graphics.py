"""Tests for the GTA Advance tiled-background descriptor reader.

Synthetic images are built field by field so descriptor gates (lengths,
pointers, palette counts, map indices, banks, flips), transparency of local
colour 0 under a non-zero bank, the census classification and the
byte-identical roundtrip are proved without the cartridge. The corpus cases
run when the pristine image is on this host and assert the measured logo
binding; they write nothing.

Run: python3 tests/test_gta_graphics.py
"""
import copy
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_graphics as gg  # noqa: E402

PASS, FAIL, SKIP = [], [], []

CORPUS = '/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba'


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def raises(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return True
    except Exception:
        return False
    return False


def bus(off):
    return gg.BUS_BASE + off


class Image:
    """A small ROM; the test places palette/tiles/map/descriptor explicitly."""

    def __init__(self, size=0x4000):
        self.rom = bytearray(size)

    def put(self, off, data):
        self.rom[off:off + len(data)] = data
        return off

    def descriptor(self, off, width, height, flags, pal, pal_count, tiles, tilebytes, mp):
        self.put(off, struct.pack('<5IHHI', bus(pal), pal_count, bus(tiles), tilebytes,
                                  bus(mp), width, height, flags))
        return off


def tile(fill):
    """32-byte 4bpp tile with every pixel = `fill` (0..15)."""
    return bytes([fill | (fill << 4)]) * 32


def tile8(fill):
    """64-byte 8bpp tile with every pixel = `fill` (0..255)."""
    return bytes([fill]) * 64


def tile8_rows(rows):
    return bytes(v for r in rows for v in r)


def tile_rows(rows):
    """8 rows of 8 local indices -> 32 bytes, low nibble = left pixel."""
    out = bytearray()
    for r in rows:
        for x in range(0, 8, 2):
            out.append(r[x] | (r[x + 1] << 4))
    return bytes(out)


def palette(bank_words):
    return b''.join(struct.pack('<H', w) for w in bank_words)


def pal16(seed):
    return [(seed + i) & 0xFFFF for i in range(16)]


def build(width=2, height=2, flags=0x22, pal_count=1, ntiles=2, entries=None, size=0x4000,
          tiles=None):
    """4bpp unless `tiles` (a list of tile blobs) is given; tilebytes follows the blobs."""
    img = Image(size)
    pal_off = 0x100
    for b in range(pal_count):
        img.put(pal_off + b * 32, palette(pal16(0x1000 * (b + 1))))
    td_off = 0x400
    if tiles is None:
        tiles = [tile(i + 1) for i in range(ntiles)]
    img.put(td_off, b''.join(tiles))
    map_off = 0x800
    entries = list(entries) if entries is not None else [0] * (width * height)
    img.put(map_off, b''.join(struct.pack('<H', e) for e in entries))
    desc_off = 0x1000
    img.descriptor(desc_off, width, height, flags, pal_off, pal_count, td_off,
                   sum(len(t) for t in tiles), map_off)
    return img, desc_off


def test_descriptor_parse():
    img, off = build(entries=[0, 1, 1, 0])
    d = gg.read_descriptor(img.rom, off)
    case('fields unpack in struct order', (d.palette_bus, d.palette_count, d.tiledata_bus,
                                           d.tilebytes, d.map_bus, d.width, d.height, d.flags)
         == (bus(0x100), 1, bus(0x400), 64, bus(0x800), 2, 2, 0x22))
    case('flags live at +24 and palette_count at +4, as the loader reads them',
         struct.unpack_from('<H', img.rom, off + 24)[0] == 0x22
         and struct.unpack_from('<H', img.rom, off + 4)[0] == 1)
    case('table index is None off the loader table', d.table_index is None)
    case('table index arithmetic is stride 28 from TABLE_BASE',
         gg.Descriptor(gg.TABLE_BASE + 15 * 28, *([0] * 8)).table_index == 15
         and gg.Descriptor(gg.TABLE_BASE + 2, *([0] * 8)).table_index is None)
    case('derived sizes', d.palette_bytes == 32 and d.map_bytes == 8 and d.tile_count == 2)
    case('0x22 is 4bpp, 32 bytes/tile, not streaming, capability write',
         d.bpp == 4 and d.bytes_per_tile == 32 and not d.stream and d.capability == 'write'
         and d.writable and d.decodable)
    case('pack is the identity on the 28 bytes', d.pack() == bytes(img.rom[off:off + 28]))
    case('candidate id is offset based', d.candidate_id == 'gfx:0x001000')
    a = gg.decode(img.rom, d)
    case('palette words kept raw', a.palette == [pal16(0x1000)])
    case('tiles kept as 32-byte objects', a.tiles == [tile(1), tile(2)])
    case('map entries decoded', [e.tile for e in a.entries] == [0, 1, 1, 0])
    case('payload bytes identical to source',
         a.palette_bytes() == bytes(img.rom[0x100:0x120])
         and a.tiledata_bytes() == bytes(img.rom[0x400:0x440])
         and a.map_bytes() == bytes(img.rom[0x800:0x808]))
    case('unaligned descriptor offset refused',
         raises(gg.GtaGraphicsError, gg.read_descriptor, img.rom, off + 2))
    case('descriptor past image refused',
         raises(gg.GtaGraphicsError, gg.read_descriptor, img.rom, len(img.rom) - 20))


def test_structural_refusals():
    def bad(**kw):
        img, off = build(size=0x10000)
        d = gg.read_descriptor(img.rom, off)
        for k, v in kw.items():
            setattr(d, k, v)
        return gg.structural_reason(d, len(img.rom))

    case('width 0 rejected', 'size' in bad(width=0))
    case('height 65 rejected', 'size' in bad(height=65))
    case('palette_count 0 rejected', 'palette_count' in bad(palette_count=0))
    case('palette_count 17 rejected', 'palette_count' in bad(palette_count=17))
    case('tilebytes 0 rejected', 'tilebytes' in bad(tilebytes=0))
    case('tilebytes not a tile multiple rejected', 'multiple' in bad(tilebytes=33))
    case('tilebytes beyond 1024 tiles rejected', 'names' in bad(tilebytes=1025 * 32))
    case('8bpp: tilebytes must be a multiple of 64', 'multiple of 64' in bad(flags=0x01, tilebytes=96)
         and bad(flags=0x01, tilebytes=128) is None)
    case('8bpp: 1024-tile bound uses 64 bytes/tile',
         'names' in bad(flags=0x01, tilebytes=1025 * 64, tiledata_bus=bus(0)))
    case('stream 0x10: pool > 1024 tiles is not a structural failure',
         bad(flags=0x10, tilebytes=1069 * 32, tiledata_bus=bus(0x2000)) is None)
    case('stream 0x10: tilebytes still a 32-byte multiple', 'multiple' in bad(flags=0x10, tilebytes=48))
    case('non-stream flags still bounded at 1024 tiles',
         'names' in bad(flags=0x00, tilebytes=1069 * 32, tiledata_bus=bus(0)))
    case('palette pointer outside image rejected', 'outside' in bad(palette_bus=0x02000000))
    case('palette pointer past end rejected', 'runs past' in bad(palette_bus=bus(0xFFF0)))
    case('tiledata pointer past end rejected', 'runs past' in bad(tiledata_bus=bus(0xFFF0)))
    case('map pointer past end rejected', 'runs past' in bad(map_bus=bus(0xFFFC)))
    case('odd palette pointer rejected', 'halfword' in bad(palette_bus=bus(0x101)))
    case('unaligned tiledata pointer rejected', 'word aligned' in bad(tiledata_bus=bus(0x402)))
    case('odd map pointer rejected', 'halfword' in bad(map_bus=bus(0x801)))
    case('measured shape passes', bad() is None)
    img, off = build()
    d = gg.read_descriptor(img.rom, off)
    d.map_bus = bus(0x3FFC)
    case('decode raises with the structural reason',
         raises(gg.GtaGraphicsError, gg.decode, img.rom, d))


def test_flags_and_indices():
    img, off = build(flags=0x08)
    case('untraced flags refused by decode',
         raises(gg.GtaGraphicsError, gg.decode, img.rom, gg.read_descriptor(img.rom, off)))
    c = gg.classify(img.rom, gg.read_descriptor(img.rom, off))
    case('untraced flags classified unsupported_flags, not rejected',
         c.status == 'unsupported_flags' and '0x08' in c.reason and c.asset is None
         and c.capability is None)
    # recognised bits in an unobserved combination are refused, not guessed
    for fl in (0x06, 0x11, 0x12, 0x21, 0x23, 0x30, 0x42, 0x81, 0x90, 0xA2):
        img, off = build(flags=fl, tiles=[tile8(1), tile8(2)] if fl & 1 else None)
        c = gg.classify(img.rom, gg.read_descriptor(img.rom, off))
        case('unobserved combination 0x%02X is unsupported_flags' % fl,
             c is not None and c.status == 'unsupported_flags')
    case('flag sets are disjoint; writable = 0x22 (BG1) + 0x20 (BG3) + 0x60 (BG2 prompt) + '
         '0x00 (BG1 legal layer binding) only',
         gg.WRITE_FLAGS == frozenset((0x00, 0x20, 0x22, 0x60))
         and gg.WRITE_FLAGS <= gg.DECODE_FLAGS_4BPP
         and not (gg.DECODE_FLAGS_4BPP & gg.DECODE_FLAGS_8BPP)
         and not (gg.DECODE_FLAGS_STREAM & (gg.DECODE_FLAGS_4BPP | gg.DECODE_FLAGS_8BPP))
         and gg.DECODE_FLAGS == frozenset((0x00, 0x01, 0x02, 0x03, 0x04, 0x10, 0x20, 0x22,
                                            0x60, 0x80, 0x82)))
    case('SUPPORTED_FLAGS is gone (no ambiguous read/write list)',
         not hasattr(gg, 'SUPPORTED_FLAGS'))
    img, off = build(entries=[0, 2, 0, 0])
    case('map tile index past tile data refused',
         raises(gg.GtaGraphicsError, gg.decode, img.rom, gg.read_descriptor(img.rom, off)))
    c = gg.classify(img.rom, gg.read_descriptor(img.rom, off))
    case('bad map index classified rejected with reason',
         c.status == 'rejected' and 'tile 2 >= 2' in c.reason)
    img, off = build(entries=[0x1000, 0, 0, 0])
    case('bank past palette_count refused',
         raises(gg.GtaGraphicsError, gg.decode, img.rom, gg.read_descriptor(img.rom, off)))
    img, off = build(pal_count=2, entries=[0x1001, 0, 0, 0])
    a = gg.decode(img.rom, gg.read_descriptor(img.rom, off))
    case('bank within palette_count accepted, both banks raw',
         a.entries[0].bank == 1 and a.palette == [pal16(0x1000), pal16(0x2000)])


def test_flips_and_transparency():
    img = Image()
    img.put(0x100, palette([0x7C1F] + [0x0100 * i for i in range(1, 16)]))
    img.put(0x120, palette([0x03E0] + [0x0200 * i for i in range(1, 16)]))
    # tile 0: a single pixel of local 3 at (0,0); tile 1: local 0 everywhere but (7,7)=5
    t0 = tile_rows([[3] + [0] * 7] + [[0] * 8] * 7)
    t1 = tile_rows([[0] * 8] * 7 + [[0] * 7 + [5]])
    img.put(0x400, t0 + t1)
    # 2x1 map: cell0 = tile0 hflip+vflip, cell1 = tile1 bank1
    img.put(0x800, struct.pack('<HH', 0x0C00, 0x1001))
    off = img.descriptor(0x1000, 2, 1, 0x22, 0x100, 2, 0x400, 64, 0x800)
    a = gg.decode(img.rom, gg.read_descriptor(img.rom, off))
    case('flip bits decoded', a.entries[0].hflip and a.entries[0].vflip
         and not a.entries[1].hflip and not a.entries[1].vflip)
    px = a.indexed()
    case('h+v flip moves (0,0) to (7,7)', px[7 * 16 + 7] == (0, 3) and px[0] == (0, 0))
    case('bank carried per pixel', px[7 * 16 + 15] == (1, 5))
    rgba = a.rgba()
    case('local 0 under bank 1 is transparent, not bank-1 word 0',
         rgba[8] == (0, 0, 0, 0) and rgba[7 * 16 + 8] == (0, 0, 0, 0))
    case('local 0 under bank 0 is transparent, not backdrop word', rgba[0] == (0, 0, 0, 0))
    case('opaque pixel takes bank colour, 5-bit << 3',
         rgba[7 * 16 + 15] == gg.bgr555_to_rgba(0x0200 * 5) and rgba[7 * 16 + 15][3] == 255)
    case('opaque count', a.opaque_pixels() == 2)
    case('bgr555 channel order', gg.bgr555_to_rgba(0x001F) == (248, 0, 0, 255)
         and gg.bgr555_to_rgba(0x03E0) == (0, 248, 0, 255)
         and gg.bgr555_to_rgba(0x7C00) == (0, 0, 248, 255))


def test_read_only_formats():
    # --- 8bpp (flags 0x01 / 0x03): 64 bytes per tile, byte = palette index ---
    # tile 0: byte 0 everywhere except (7,0) = 1 ; tile 1: (0,0) = 17, rest 0
    t0 = tile8_rows([[0] * 7 + [1]] + [[0] * 8] * 7)
    t1 = tile8_rows([[17] + [0] * 7] + [[0] * 8] * 7)
    img, off = build(width=2, height=1, flags=0x01, pal_count=2, tiles=[t0, t1],
                     entries=[0, 1])
    d = gg.read_descriptor(img.rom, off)
    case('8bpp descriptor: 64 bytes/tile, 2 tiles from 128 tilebytes',
         d.bpp == 8 and d.bytes_per_tile == 64 and d.tile_count == 2 and d.capability == 'read')
    a = gg.decode(img.rom, d)
    case('8bpp tiles kept as 64-byte objects, bytes verbatim', a.tiles == [t0, t1])
    px = a.indexed()
    case('8bpp pixel is the whole byte, bank 0', px[7] == (0, 1) and px[8] == (0, 17)
         and px[0] == (0, 0))
    rgba = a.rgba()
    case('8bpp byte 0 is a hole (alpha 0), not palette word 0',
         rgba[0] == (0, 0, 0, 0) and rgba[16 + 7] == (0, 0, 0, 0))
    case('8bpp index 1 -> stored bank-0 word 1, index 17 -> bank-1 word 1 (flattened)',
         rgba[7] == gg.bgr555_to_rgba(pal16(0x1000)[1])
         and rgba[8] == gg.bgr555_to_rgba(pal16(0x2000)[1]))
    case('8bpp fully resolved with 2 banks', a.unresolved_indices() == []
         and gg.classify(img.rom, d).status == 'readable')
    # same tiles, one stored bank: index 17 has no stored word -> unresolved, no fallback
    img1, off1 = build(width=2, height=1, flags=0x01, pal_count=1, tiles=[t0, t1],
                       entries=[0, 1])
    d1 = gg.read_descriptor(img1.rom, off1)
    a1 = gg.decode(img1.rom, d1)
    case('8bpp index past stored palette words decodes but is unresolved',
         a1.unresolved_indices() == [17] and a1.resolve(0, 17) is None
         and a1.resolve(0, 1) == pal16(0x1000)[1])
    case('8bpp rgba refuses to paint an unresolved index (no black fallback)',
         raises(gg.GtaGraphicsError, a1.rgba))
    c1 = gg.classify(img1.rom, d1)
    case('classified unresolved_palette with asset kept and indices reported',
         c1.status == 'unresolved_palette' and c1.asset is not None and '17' in c1.reason
         and c1.capability == 'unresolved' and c1.as_dict()['unresolved_indices'] == [17])
    case('unresolved asset still roundtrips (bytes preserved)',
         gg.roundtrip(bytes(img1.rom), gg.census(bytes(img1.rom), table=None)) == 4)
    case('8bpp with flags 0x03 decodes the same way',
         gg.decode(*(lambda i, o: (i.rom, gg.read_descriptor(i.rom, o)))(
             *build(width=2, height=1, flags=0x03, pal_count=2, tiles=[t0, t1],
                    entries=[0, 1]))).indexed() == px)
    # invalid reference in 8bpp: tile index 2 of 2 -> rejected with the masked index
    img2, off2 = build(width=2, height=1, flags=0x01, pal_count=1, tiles=[t0, t1],
                       entries=[0, 2])
    c2 = gg.classify(img2.rom, gg.read_descriptor(img2.rom, off2))
    case('8bpp invalid tile reference rejected', c2.status == 'rejected' and 'tile 2 >= 2' in c2.reason)
    img2, off2 = build(width=2, height=1, flags=0x01, pal_count=1, tiles=[t0, t1],
                       entries=[0, 0x1000])
    c2 = gg.classify(img2.rom, gg.read_descriptor(img2.rom, off2))
    case('8bpp map bank past palette_count rejected', c2.status == 'rejected' and 'bank 1' in c2.reason)

    # --- 4bpp read-only variants decode exactly like 0x22 and keep bank-0 transparency ---
    ink = tile_rows([[3] + [0] * 7] + [[0] * 8] * 7)
    for fl in sorted(gg.DECODE_FLAGS_4BPP - gg.WRITE_FLAGS):
        img, off = build(width=2, height=1, flags=fl, tiles=[ink, tile(0)], entries=[0, 0x400])
        c = gg.classify(img.rom, gg.read_descriptor(img.rom, off))
        ok = c.status == 'readable' and c.asset.desc.bpp == 4
        if ok:
            rgba = c.asset.rgba()
            ok = (rgba[0] == gg.bgr555_to_rgba(pal16(0x1000)[3]) and rgba[1] == (0, 0, 0, 0)
                  and rgba[8 + 7] == gg.bgr555_to_rgba(pal16(0x1000)[3])   # hflip honoured
                  and c.asset.opaque_pixels() == 2)
        case('4bpp flags 0x%02X: readable, local 0 transparent, flips honoured' % fl, ok)
    # 0x80 metadata bit: same bytes decode identically under 0x00, 0x80, 0x02, 0x82
    pics = []
    for fl in (0x00, 0x80, 0x02, 0x82):
        img, off = build(width=2, height=1, flags=fl, tiles=[ink, tile(0)], entries=[0, 0x400])
        pics.append(gg.decode(img.rom, gg.read_descriptor(img.rom, off)).indexed())
    case('0x80 has no encoding effect: identical pixels to 0x00 / 0x02', len(set(map(tuple, pics))) == 1)

    # --- streaming 0x10: pool > 1024 tiles, references & 0x3FF, flip bits ignored ---
    pool = [tile(0)] + [tile((i % 15) + 1) for i in range(1, 1069)]
    img = Image(0x20000)
    img.put(0x100, palette(pal16(0x1000)))
    img.put(0x400, b''.join(pool))
    entries = [1023, 0x400 | 5, 0x800 | 5, 5, 0]
    img.put(0x9000, b''.join(struct.pack('<H', e) for e in entries) + b'\0' * 2)
    off = img.descriptor(0x10000, 3, 2, 0x10, 0x100, 1, 0x400, 1069 * 32, 0x9000)
    d = gg.read_descriptor(img.rom, off)
    case('stream descriptor: 1069-tile pool passes the gates', gg.structural_reason(d, len(img.rom)) is None
         and d.stream and d.tile_count == 1069 and d.capability == 'read')
    a = gg.decode(img.rom, d)
    case('stream: all 1069 pool tiles extracted verbatim', a.tiles == pool)
    case('stream: reference 1023 valid (masked max), 0x405 -> tile 5',
         a.entries[0].tile == 1023 and a.entries[1].tile == 5 and a.entries[2].tile == 5)
    px = a.indexed()
    w = 24

    def cell(cx, cy):
        return [px[(cy * 8 + y) * w + cx * 8 + x] for y in range(8) for x in range(8)]
    case('stream: flip bits discarded - hflip/vflip cells identical to the plain tile-5 cell',
         cell(1, 0) == cell(2, 0) == cell(0, 1) and set(cell(1, 0)) == {(0, (5 % 15) + 1)})
    case('stream: flip_bits_ignored counts the two entries, plain decode counts 0',
         a.flip_bits_ignored() == 2)
    case('stream: cell 0 shows pool tile 1023 (fill %d)' % ((1023 % 15) + 1),
         px[0] == (0, (1023 % 15) + 1))
    c = gg.classify(img.rom, d)
    dd = c.as_dict()
    case('stream candidate reports pool size and masked max in the census',
         c.status == 'readable' and dd['tile_pool'] == 1069 and dd['max_masked_reference'] == 1023
         and dd['flip_bits_ignored_by_stream_consumer'] == 2 and dd['descriptor']['stream'] is True)
    # a stream pool can never be referenced past its own length either
    small = Image(0x4000)
    small.put(0x100, palette(pal16(0x1000)))
    small.put(0x400, tile(1) + tile(2))
    small.put(0x800, struct.pack('<HH', 0, 0x3FF))
    off = small.descriptor(0x1000, 2, 1, 0x10, 0x100, 1, 0x400, 64, 0x800)
    c = gg.classify(small.rom, gg.read_descriptor(small.rom, off))
    case('stream: masked reference past a small pool is rejected',
         c.status == 'rejected' and 'tile 1023 >= 2' in c.reason)
    # non-stream 4bpp keeps honouring flips (contrast with stream)
    img, off = build(width=2, height=1, flags=0x00, tiles=[ink, tile(0)], entries=[0x400, 0])
    a = gg.decode(img.rom, gg.read_descriptor(img.rom, off))
    case('non-stream: flip bits honoured (ink moves to x=7)', a.indexed()[7] == (0, 3)
         and a.flip_bits_ignored() == 0)


def test_writer_refusal_for_read_only_flags():
    pic = [0] * 128
    pic[0] = 7
    for fl in sorted(gg.DECODE_FLAGS - gg.WRITE_FLAGS):
        eight = bool(fl & 1)
        tiles = [tile8(0), tile8(1)] if eight else [tile(0), tile(1)]
        img, off = build(width=2, height=1, flags=fl, tiles=tiles, entries=[1, 0])
        src = bytes(img.rom)
        m = gg.census(src, table=None)
        a = m.assets[0]
        case('0x%02X: replace_indexed refused before touching the asset' % fl,
             raises(gg.GtaGraphicsError, a.replace_indexed, pic)
             and a.tiles == tiles and [e.raw for e in a.entries] == [1, 0] and not a.writable)
        case('0x%02X: unmodified read-only asset roundtrips' % fl, gg.roundtrip(src, m) == 4)
        # each structure, hand-modified, is refused at spans()/rebuild - fail closed
        m1 = gg.census(src, table=None); m1.assets[0].tiles[0] = tiles[1]
        case('0x%02X: modified tiledata refused' % fl, raises(gg.GtaGraphicsError, m1.spans)
             and raises(gg.GtaGraphicsError, gg.rebuild, src, m1))
        m1 = gg.census(src, table=None); m1.assets[0].entries[1] = gg.MapEntry(1)
        case('0x%02X: modified map refused' % fl, raises(gg.GtaGraphicsError, m1.spans))
        m1 = gg.census(src, table=None); m1.assets[0].palette[0][2] ^= 1
        case('0x%02X: modified palette word refused' % fl, raises(gg.GtaGraphicsError, m1.spans))
        m1 = gg.census(src, table=None); m1.assets[0].desc.flags = 0x22
        case('0x%02X: relabelling the descriptor to a writable flags value refused' % fl,
             raises(gg.GtaGraphicsError, m1.spans))
        image, changed = gg.rebuild(src, gg.census(src, table=None))
        case('0x%02X: rebuild of an untouched model changes nothing' % fl,
             changed == [] and image == src)
    # a read-only asset without its source snapshot cannot be proven unchanged
    img, off = build(flags=0x04)
    a = gg.decode(img.rom, gg.read_descriptor(img.rom, off))
    a.source = None
    case('read-only asset without source snapshot refused', raises(gg.GtaGraphicsError, a.validate))
    # writable asset does not need the snapshot
    img, off = build(flags=0x22)
    a = gg.decode(img.rom, gg.read_descriptor(img.rom, off))
    a.source = None
    case('writable asset validates without snapshot', a.validate() is None)


def test_census_and_roundtrip():
    img = Image(0x8000)
    img.put(0x100, palette(pal16(0x1000)))
    img.put(0x400, tile(1) + tile(2))
    img.put(0x800, struct.pack('<4H', 0, 1, 1, 0))
    img.put(0x900, struct.pack('<4H', 1, 0, 0, 1))
    img.put(0xA00, struct.pack('<4H', 5, 0, 0, 0))
    img.descriptor(0x1000, 2, 2, 0x22, 0x100, 1, 0x400, 64, 0x800)   # writable
    img.descriptor(0x101C, 2, 2, 0x22, 0x100, 1, 0x400, 64, 0x900)   # shares pal+tiles
    img.descriptor(0x1038, 0x60, 2, 0x22, 0x100, 1, 0x400, 64, 0x800)  # structural: width 96
    img.descriptor(0x1054, 2, 2, 0x22, 0x100, 1, 0x400, 64, 0xA00)   # bad map index
    img.descriptor(0x1070, 2, 2, 0x22, 0x100, 1, 0x400, 65, 0x800)   # structural: silent
    img.descriptor(0x108C, 0, 2, 0x22, 0x100, 1, 0x400, 64, 0x800)   # structural: silent
    img.descriptor(0x10A8, 2, 2, 0x02, 0x100, 1, 0x400, 64, 0x800)   # readable, shares all
    img.descriptor(0x10C4, 2, 2, 0x08, 0x100, 1, 0x400, 64, 0x800)   # untraced flags
    m = gg.census(bytes(img.rom), table=None)
    ids = [c.desc.candidate_id for c in m.candidates]
    case('census finds exactly the shape-valid descriptors, sorted',
         ids == ['gfx:0x001000', 'gfx:0x00101C', 'gfx:0x001054', 'gfx:0x0010A8', 'gfx:0x0010C4'])
    case('statuses', [c.status for c in m.candidates]
         == ['writable', 'writable', 'rejected', 'readable', 'unsupported_flags'])
    case('counts', m.counts() == {'candidates': 5, 'writable': 2, 'readable': 1,
                                  'readable_flags_histogram': {'0x02': 1},
                                  'unresolved_palette': 0, 'unsupported_flags': 1,
                                  'unsupported_flags_histogram': {'0x08': 1}, 'rejected': 1})
    case('rejected reason visible', 'tile 5 >= 2' in m.by_status('rejected')[0].reason)
    case('readable candidate carries a decoded asset and says write is refused',
         m.by_status('readable')[0].asset is not None
         and 'write refused' in m.by_status('readable')[0].reason
         and m.by_status('readable')[0].capability == 'read')
    case('decoded() = writable + readable + unresolved', len(m.decoded()) == 3)
    src = bytes(img.rom)
    n = gg.roundtrip(src, m)
    case('roundtrip identical with shared palette/tiles/map across capabilities (12 spans)',
         n == 12)
    case('roundtrip did not mutate source', bytes(img.rom) == src)
    spans = m.spans()
    case('spans sorted by offset', [s.offset for s in spans] == sorted(s.offset for s in spans))
    # table walk records structural failures as rejected
    m2 = gg.census(src, table=(0x1000, 0x10E0))
    rej = {c.desc.candidate_id: c.reason for c in m2.by_status('rejected')}
    case('table walk exposes structural rejections',
         'gfx:0x001038' in rej and 'size' in rej['gfx:0x001038']
         and 'gfx:0x001070' in rej and 'multiple' in rej['gfx:0x001070']
         and 'gfx:0x00108C' in rej and 'size' in rej['gfx:0x00108C'])
    case('table walk does not duplicate scan hits', len(m2.candidates) == 8)
    # scan_range restricts the scan
    m3 = gg.census(src, start=0x1030, end=0x1054 + gg.DESCRIPTOR_SIZE, table=None)
    case('scan range honoured', [c.desc.candidate_id for c in m3.candidates]
         == ['gfx:0x001054'])
    # a writable asset that modifies a structure shared with a read-only asset conflicts
    m4 = gg.census(src, table=None)
    m4.asset('gfx:0x001000').tiles[1] = tile(9)
    case('modified shared tiledata vs read-only alias is a conflict, not silently merged',
         raises(gg.GtaGraphicsError, m4.spans))
    # the same modification with no read-only alias is legal between two writable assets
    # only when both agree; here 0x101C still holds the source bytes -> conflict too
    m5 = gg.census(src[:0x10A8] + b'\0' * (len(src) - 0x10A8), table=None)
    m5.asset('gfx:0x001000').tiles[1] = tile(9)
    case('writable aliases that disagree are a conflict', raises(gg.GtaGraphicsError, m5.spans))
    m5.asset('gfx:0x00101C').tiles[1] = tile(9)
    case('writable aliases that agree rebuild', len(m5.spans()) == 8)


def test_repack_refusals():
    img, off = build(entries=[0, 1, 1, 0])
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    a = m.assets[0]

    def fresh():
        return gg.census(src, table=None)

    m1 = fresh(); m1.assets[0].palette[0][3] = 0x10000
    case('palette word out of range refused', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].palette.append(pal16(9))
    case('palette bank count mismatch refused', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].tiles[0] = b'\0' * 31
    case('short tile refused', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].tiles.append(tile(3))
    case('tile count drift from tilebytes refused', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].entries.pop()
    case('map entry count mismatch refused', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].entries[0] = gg.MapEntry(1 | 0x1000)
    case('bank beyond palette_count refused at repack', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].entries[0] = gg.MapEntry(7)
    case('tile index beyond tiles refused at repack', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].desc.flags = 0x04
    case('flags drift to a read-only value refused at repack (descriptor differs from source)',
         raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh(); m1.assets[0].desc.flags = 0x08
    case('flags drift to an untraced value refused at repack', raises(gg.GtaGraphicsError, m1.spans))
    # overlap conflicts: second asset shares palette offset but disagrees on bytes
    m1 = fresh()
    b = copy.deepcopy(m1.assets[0])
    b.desc.offset = 0x2000
    b.palette[0][1] ^= 1
    m1.candidates.append(gg.Candidate(b.desc, gg.STATUS_WRITABLE, asset=b))
    case('same offset different bytes is a conflict', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh()
    b = copy.deepcopy(m1.assets[0])
    b.desc.offset = 0x2000
    b.map_off = 0x402   # map now lands inside the tile data
    b.desc.map_bus = bus(0x402)
    m1.candidates.append(gg.Candidate(b.desc, gg.STATUS_WRITABLE, asset=b))
    case('partial overlap is a conflict', raises(gg.GtaGraphicsError, m1.spans))
    m1 = fresh()
    b = copy.deepcopy(m1.assets[0])
    b.desc.offset = 0x2000
    m1.candidates.append(gg.Candidate(b.desc, gg.STATUS_WRITABLE, asset=b))
    spans = m1.spans()
    case('identical shared structures are not a conflict (2 descriptors + 3 shared x2)',
         len(spans) == 8 and gg.apply_spans(src, spans)[:0x1000] == src[:0x1000])
    # a modified model must fail roundtrip, not pass silently
    m1 = fresh(); m1.assets[0].tiles[1] = tile(9)
    case('changed tile fails identity', raises(gg.GtaGraphicsError, gg.roundtrip, src, m1))
    case('unmodified asset validates', a.validate() is None)


def test_replace():
    img, off = build(width=2, height=2, ntiles=3, entries=[0, 1, 1, 0])
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    a = m.assets[0]
    pal_before = [list(b) for b in a.palette]
    desc_before = a.desc.pack()
    # picture: 16x16, top-left tile ink, top-right = hflip of it, bottom row blank
    pic = [0] * 256
    for y in range(8):
        for x in range(4):
            pic[y * 16 + x] = 7
            pic[y * 16 + 8 + 7 - x] = 7
    budget = a.replace_indexed(pic)
    case('replace: 2 unique tiles needed (blank + one), flip reused once',
         budget.needed == 2 and budget.available == 3 and budget.flip_reuse == 1
         and budget.blank_cells == 2 and not budget.overflow)
    case('replace: tiles padded to declared tile count', len(a.tiles) == 3
         and a.tiles[2] == b'\0' * 32 and a.tiledata_bytes() and len(a.tiledata_bytes()) == 96)
    case('replace: map uses hflip entry', [e.raw for e in a.entries] == [1, 1 | 0x400, 0, 0])
    case('replace: palette and descriptor untouched',
         a.palette == pal_before and a.desc.pack() == desc_before)
    case('replace: read-back equals picture', [l for _, l in a.indexed()] == pic)
    image, changed = gg.rebuild(src, m)
    case('rebuild: only tiledata and map spans changed',
         sorted(o for o, _, _ in changed) == ['gfx:0x001000/map', 'gfx:0x001000/tiledata'])
    case('rebuild: bytes outside declared spans identical',
         image[:0x400] == src[:0x400] and image[0x460:0x800] == src[0x460:0x800]
         and image[0x808:0x1000] == src[0x808:0x1000] and image[0x101C:] == src[0x101C:])
    back = gg.census(image, table=None).assets[0]
    case('rebuild: re-parse reproduces picture and raw palette',
         [l for _, l in back.indexed()] == pic and back.palette == pal_before)
    case('rebuild: modified model no longer roundtrips the source',
         raises(gg.GtaGraphicsError, gg.roundtrip, src, m))
    # overflow: four distinct tiles into a budget of 3 -> refused, asset untouched
    img2, off2 = build(width=2, height=2, ntiles=3, entries=[0, 1, 1, 0])
    b = gg.census(bytes(img2.rom), table=None).assets[0]
    tiles_before, entries_before = list(b.tiles), [e.raw for e in b.entries]
    pic2 = [((x // 8) + 2 * (y // 8) + 1) if (x % 8 == y % 8) else 0
            for y in range(16) for x in range(16)]
    try:
        b.replace_indexed(pic2)
        case('replace: overflow refused', False)
    except gg.TileBudgetError as e:
        case('replace: overflow refused with counts', e.budget.needed == 5
             and e.budget.available == 3 and e.budget.overflow)
    case('replace: overflow leaves asset untouched',
         b.tiles == tiles_before and [e.raw for e in b.entries] == entries_before)
    case('replace: wrong pixel count refused',
         raises(gg.GtaGraphicsError, b.replace_indexed, [0] * 255))
    case('replace: index 16 refused', raises(gg.GtaGraphicsError, b.replace_indexed,
                                             [16] + [0] * 255))
    # build_tiles: vflip and hv reuse, blank is tile 0
    rows = [[1] * 8] + [[0] * 8] * 7
    pic3 = [0] * (16 * 16)
    for y in range(8):
        for x in range(8):
            pic3[y * 16 + x] = rows[y][x]
            pic3[(8 + y) * 16 + x] = rows[7 - y][x]           # vflip
            pic3[(8 + y) * 16 + 8 + x] = rows[7 - y][7 - x]   # hv
    tiles, entries, bud = gg.build_tiles(pic3, 16, 16, 10)
    # the ink row is horizontally symmetric, so the hv cell also matches the
    # plain v variant; the first matching orientation in (none,h,v,hv) wins.
    case('build_tiles: blank tile 0, one ink tile, both flipped cells reuse it via v',
         tiles[0] == b'\0' * 32 and len(tiles) == 2
         and entries == [1, 0, 1 | 0x800, 1 | 0x800] and bud.flip_reuse == 2)
    case('build_tiles: non-multiple-of-8 refused',
         raises(gg.GtaGraphicsError, gg.build_tiles, [0] * 100, 10, 10, 4))
    case('pack_tile: low nibble is left pixel',
         gg.pack_tile([[1, 2] + [0] * 6] + [[0] * 8] * 7)[0] == 0x21)
    blank_img, _ = build(entries=[0, 0, 0, 0])
    blank_img.put(0x400, b'\0' * 32)   # tile 0 really blank
    case('opaque_bbox: none for blank asset',
         gg.census(bytes(blank_img.rom), table=None).assets[0].opaque_bbox() is None)
    case('opaque_bbox: inclusive corners', a.opaque_bbox() == (0, 0, 15, 7))


def test_contact_sheets():
    try:
        import PIL  # noqa: F401
    except ImportError:
        skip('contact sheets', 'Pillow not installed')
        return
    import json
    import tempfile
    img = Image(0x8000)
    img.put(0x100, palette(pal16(0x1000)))
    img.put(0x400, tile(0) + tile(1))
    img.put(0x500, tile8(0) + tile8(40))          # 8bpp index 40 > 16 stored words
    img.put(0x800, struct.pack('<4H', 0, 1, 1, 0))
    img.put(0x900, struct.pack('<HH', 1, 0))
    offs = []
    for k in range(18):                             # 17 x 4bpp (mixed flags) + 1 unresolved 8bpp
        fl = 0x22 if k < 5 else (0x04, 0x02, 0x82)[k % 3]
        offs.append(img.descriptor(0x1000 + k * 28, 2, 2, fl, 0x100, 1, 0x400, 64, 0x800))
    offs.append(img.descriptor(0x1000 + 18 * 28, 2, 1, 0x01, 0x100, 1, 0x500, 128, 0x900))
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    case('contact fixture: 5 writable, 13 readable, 1 unresolved',
         (m.counts()['writable'], m.counts()['readable'], m.counts()['unresolved_palette'])
         == (5, 13, 1))
    case('page size above 16 refused',
         raises(gg.GtaGraphicsError, gg.contact_sheets, m, tempfile.gettempdir(), page_size=17))
    with tempfile.TemporaryDirectory() as td:
        man = gg.contact_sheets(m, td, scale=2)
        pages = man['pages']
        case('19 decoded assets paginate into 16 + 3', [len(p['entries']) for p in pages] == [16, 3])
        case('pages written with sha256 and manifest', all(os.path.exists(p['path']) for p in pages)
             and os.path.exists(man['manifest']) and all(len(p['sha256']) == 64 for p in pages))
        with open(man['manifest']) as fh:
            disk = json.load(fh)
        case('manifest on disk matches return (minus path key)',
             disk['pages'] == pages and disk['decoded_candidates'] == 19)
        ents = [e for p in pages for e in p['entries']]
        case('labels carry table index / flags / capability, no visual class',
             all(e['label'].startswith(e['id']) and ('fl=%s' % e['flags']) in e['label']
                 and e['capability'] in e['label'] for e in ents)
             and all(set(e) <= {'id', 'table_index', 'flags', 'status', 'capability', 'label',
                                'cell', 'drawn', 'unresolved_indices'} for e in ents))
        un = [e for e in ents if e['status'] == 'unresolved_palette']
        case('unresolved cell not drawn, indices listed',
             len(un) == 1 and un[0]['drawn'] is False and un[0]['unresolved_indices'] == [40]
             and all(e['drawn'] for e in ents if e is not un[0]))
        case('capabilities in page order: 5 write then read', [e['capability'] for e in ents[:6]]
             == ['write'] * 5 + ['read'])
        from PIL import Image as PImage
        with PImage.open(pages[0]['path']) as sheet:
            case('page 1 size matches manifest', list(sheet.size) == pages[0]['size'])
    case('contact sheets did not touch the model', gg.roundtrip(src, m) == 19 * 4)


def test_writer_0x20_positive():
    img, off = build(width=2, height=2, flags=0x20, ntiles=3, entries=[0, 1, 1, 0])
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    a = m.assets[0]
    case('0x20: classified writable', m.candidates[0].status == 'writable' and a.writable)
    pic = [0] * 256
    for y in range(8):
        for x in range(4):
            pic[y * 16 + x] = 15
    budget = a.replace_indexed(pic)
    case('0x20: replace accepted within budget', not budget.overflow and budget.needed == 2)
    image, changed = gg.rebuild(src, m)
    owners = set(o for o, _, _ in changed)
    case('0x20: only tiledata/map spans change',
         owners and owners <= {'gfx:0x001000/tiledata', 'gfx:0x001000/map'})
    case('0x20: descriptor and palette bytes untouched',
         image[0x1000:0x101C] == src[0x1000:0x101C] and image[0x100:0x120] == src[0x100:0x120])
    back = gg.census(image, table=None).assets[0]
    case('0x20: read-back equals picture', [l for _, l in back.indexed()] == pic)
    # neighbours that only differ by the 0x02 / 0x04 / 0x80 bits are NOT thereby writable
    for fl in (0x04, 0x02, 0x82):
        img2, off2 = build(flags=fl, ntiles=3, entries=[0, 1, 1, 0])
        b = gg.census(bytes(img2.rom), table=None).assets[0]
        case('0x%02X: still refused by replace_indexed' % fl,
             not b.writable and raises(gg.GtaGraphicsError, b.replace_indexed, pic))


def test_writer_0x60_positive():
    # the same picture, flags 0x60 (0x20 | 0x40 destination-map init): admitted on
    # the asset-16 BG2 binding; descriptor bytes (incl. the flags halfword) untouched
    img, off = build(width=2, height=2, flags=0x60, ntiles=3, entries=[0, 1, 1, 0])
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    a = m.assets[0]
    case('0x60: classified writable with capability write',
         m.candidates[0].status == 'writable' and a.writable and a.desc.capability == 'write')
    pic = [0] * 256
    for y in range(8):
        for x in range(4):
            pic[y * 16 + x] = 9
    budget = a.replace_indexed(pic)
    case('0x60: replace accepted within budget', not budget.overflow and budget.needed == 2)
    image, changed = gg.rebuild(src, m)
    owners = set(o for o, _, _ in changed)
    case('0x60: only tiledata/map spans change',
         owners and owners <= {'gfx:0x001000/tiledata', 'gfx:0x001000/map'})
    case('0x60: descriptor (flags halfword 0x60 at +24) and palette bytes untouched',
         image[0x1000:0x101C] == src[0x1000:0x101C] and image[0x100:0x120] == src[0x100:0x120]
         and struct.unpack_from('<H', image, 0x1000 + 24)[0] == 0x60)
    back = gg.census(image, table=None).assets[0]
    case('0x60: read-back equals picture, local 0 still the hole',
         [l for _, l in back.indexed()] == pic and back.rgba()[15] == (0, 0, 0, 0))
    # relabelling a read-only descriptor to 0x60 is refused like 0x22
    img2, off2 = build(flags=0x40 | 0x02, ntiles=3, entries=[0, 1, 1, 0])
    case('0x42: unobserved neighbour of 0x60 is unsupported, not writable',
         gg.classify(img2.rom, gg.read_descriptor(img2.rom, off2)).status == 'unsupported_flags')
    img3, off3 = build(flags=0x04, ntiles=3, entries=[0, 1, 1, 0])
    m3 = gg.census(bytes(img3.rom), table=None)
    m3.assets[0].desc.flags = 0x60
    case('0x04 relabelled to 0x60 refused at spans()', raises(gg.GtaGraphicsError, m3.spans))


def test_writer_0x00_positive():
    # flags 0x00: admitted on the asset-99 BG1 layer binding (decoded layer,
    # not visible text). Palette word 0 is never written: local 0 is the hole.
    img, off = build(width=2, height=2, flags=0x00, ntiles=3, entries=[0, 1, 1, 0])
    src = bytes(img.rom)
    m = gg.census(src, table=None)
    a = m.assets[0]
    case('0x00: classified writable', m.candidates[0].status == 'writable' and a.writable)
    pic = [0] * 256
    for y in range(8):
        for x in range(4):
            pic[y * 16 + x] = 3
    budget = a.replace_indexed(pic)
    case('0x00: replace accepted within budget', not budget.overflow and budget.needed == 2)
    image, changed = gg.rebuild(src, m)
    owners = set(o for o, _, _ in changed)
    case('0x00: only tiledata/map spans change',
         owners and owners <= {'gfx:0x001000/tiledata', 'gfx:0x001000/map'})
    case('0x00: descriptor (flags halfword 0x00) and every palette word incl. word 0 untouched',
         image[0x1000:0x101C] == src[0x1000:0x101C] and image[0x100:0x120] == src[0x100:0x120])
    back = gg.census(image, table=None).assets[0]
    case('0x00: read-back equals picture, local 0 transparent regardless of word 0',
         [l for _, l in back.indexed()] == pic and back.rgba()[15] == (0, 0, 0, 0))
    img2, off2 = build(flags=0x04, ntiles=3, entries=[0, 1, 1, 0])
    m2 = gg.census(bytes(img2.rom), table=None)
    m2.assets[0].desc.flags = 0x00
    case('0x04 relabelled to 0x00 refused at spans()', raises(gg.GtaGraphicsError, m2.spans))


def test_corpus():
    if not os.path.exists(CORPUS):
        skip('corpus', 'pristine image not on this host')
        return
    with open(CORPUS, 'rb') as fh:
        rom = fh.read()
    if hashlib.sha256(rom).hexdigest() != gg.SOURCE_SHA256:
        skip('corpus', 'image is not the measured revision')
        return
    d = gg.read_descriptor(rom, gg.LOGO_DESCRIPTOR_OFFSET)
    case('corpus: logo is table index 15 at 0xC98B1C (runtime r1)',
         gg.LOGO_DESCRIPTOR_OFFSET == 0xC98B1C and d.table_index == 15)
    case('corpus: logo descriptor fields match the binding',
         (d.palette_bus, d.palette_count, d.tiledata_bus, d.tilebytes, d.map_bus,
          d.width, d.height, d.flags)
         == (0x08330F60, 1, 0x08C7E20C, 4320, 0x08C7F2EC, 30, 20, 0x22))
    case('corpus: runtime-watched halfword 0x08C98B34 is this record\'s flags at +24',
         0x08C98B34 - gg.BUS_BASE == gg.LOGO_DESCRIPTOR_OFFSET + 24
         and struct.unpack_from('<H', rom, gg.LOGO_DESCRIPTOR_OFFSET + 24)[0] == 0x22)
    case('corpus: table entry 0 at TABLE_BASE is shape-valid, entry 116 is all zero',
         gg.structural_reason(gg.read_descriptor(rom, gg.TABLE_BASE), len(rom)) is None
         and rom[gg.OBSERVED_TABLE[1]:gg.OBSERVED_TABLE[1] + 28] == b'\0' * 28)
    a = gg.decode(rom, d)
    case('corpus: 135 tiles, 600 entries, bank 0 only, 2 flipped',
         len(a.tiles) == 135 and len(a.entries) == 600
         and set(e.bank for e in a.entries) == {0}
         and sum(1 for e in a.entries if e.hflip or e.vflip) == 2)
    case('corpus: palette word 0 is 0x7C1F, word 1 0xFFFF, raw',
         a.palette[0][0] == 0x7C1F and a.palette[0][1] == 0xFFFF)
    case('corpus: 6833 opaque pixels as bound to live BG1', a.opaque_pixels() == 6833)
    m = gg.parse_gta_advance(rom)
    case('corpus: logo is a writable candidate',
         any(c.desc.offset == gg.LOGO_DESCRIPTOR_OFFSET and c.status == 'writable'
             for c in m.candidates))
    case('corpus: writable = every 0x00/0x20/0x22/0x60 entry (80); readable = 36',
         len(m.by_status('writable')) == 80 and len(m.by_status('readable')) == 36
         and set(c.desc.flags for c in m.by_status('writable')) == gg.WRITE_FLAGS)
    case('corpus: runtime-bound anchors 15 (0x22), 16 (0x60), 21 (0x20), 99 (0x00) all writable',
         all(any(c.desc.table_index == i and c.status == 'writable' for c in m.candidates)
             for i in (15, 16, 21, 99)))
    legal = m.asset(gg.candidate_id(gg.TABLE_BASE + 99 * 28))
    case('corpus: index 99 (0xC9944C) flags 0x00, 15872 tile bytes, 22315 opaque px, word 0 0x7C1F',
         legal.desc.offset == 0xC9944C and legal.desc.flags == 0x00
         and legal.desc.tilebytes == 15872 and legal.tiledata_off == 0xC7F79C
         and legal.opaque_pixels() == 22315 and legal.palette[0][0] == 0x7C1F)
    tiny = m.asset(gg.candidate_id(gg.TABLE_BASE + 10 * 28))
    case('corpus: index 10 (0xC98A90) flags 0x20, 6 tiles, palette 0x330EC0, bbox (112,52,124,64)',
         tiny.desc.offset == 0xC98A90 and tiny.desc.flags == 0x20 and len(tiny.tiles) == 6
         and tiny.palette_off == 0x330EC0 and tiny.opaque_bbox() == (112, 52, 124, 64))
    case('corpus: six physical logo palettes 0x330EC0..0x330F60, identical bytes',
         [m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).palette_off for i in range(10, 16)]
         == [0x330EC0, 0x330EE0, 0x330F00, 0x330F20, 0x330F40, 0x330F60]
         and len(set(m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).palette_bytes()
                     for i in range(10, 16))) == 1)
    case('corpus: flags 0x02/0x04/0x80/0x82/8bpp/stream still read-only',
         all(not c.asset.writable for c in m.candidates
             if c.asset is not None and c.desc.flags not in gg.WRITE_FLAGS))
    prompt = m.asset(gg.candidate_id(gg.TABLE_BASE + 16 * 28))
    case('corpus: index 16 (0xC98B38) is the bound 0x60 prompt: tiles 0xBE0634, 1056 bytes, '
         '33 tiles, palette 0x32FDE8, 1587 opaque px, bbox (89,122,146,150), bank 0',
         prompt.desc.offset == 0xC98B38 and prompt.desc.flags == 0x60
         and prompt.tiledata_off == 0xBE0634 and prompt.desc.tilebytes == 1056
         and len(prompt.tiles) == 33 and prompt.palette_off == 0x32FDE8
         and prompt.opaque_pixels() == 1587 and prompt.opaque_bbox() == (89, 122, 146, 150)
         and set(e.bank for e in prompt.entries) == {0} and prompt.writable)
    case('corpus: the five 0x60 language prompts 16..20 share no palette/tiledata/map span',
         len(set((m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).palette_off,
                  m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).tiledata_off,
                  m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).map_off)
                 for i in range(16, 21))) == 5)
    case('corpus: every candidate lies in the observed table',
         all(gg.OBSERVED_TABLE[0] <= c.desc.offset < gg.OBSERVED_TABLE[1]
             for c in m.candidates))
    counts = m.counts()
    case('corpus: 116 candidates = 80 writable + 36 readable, none unresolved/unsupported/rejected',
         counts['candidates'] == 116 and counts['writable'] == 80 and counts['readable'] == 36
         and counts['unresolved_palette'] == 0 and counts['unsupported_flags'] == 0
         and counts['rejected'] == 0)
    case('corpus: readable flags histogram is the traced set minus WRITE_FLAGS',
         counts['readable_flags_histogram'] == {'0x01': 1, '0x02': 6, '0x03': 1,
                                                '0x04': 8, '0x10': 1,
                                                '0x80': 1, '0x82': 18})
    case('corpus: no readable asset is writable', all(not c.asset.writable for c in m.by_status('readable')))
    s34 = m.asset(gg.candidate_id(gg.TABLE_BASE + 34 * 28))
    case('corpus: entry 34 (0x10) pool of 1069 tiles, 30x40 map, max masked ref 1023, 54 flip bits ignored',
         s34.desc.stream and len(s34.tiles) == 1069 and (s34.desc.width, s34.desc.height) == (30, 40)
         and max(e.tile for e in s34.entries) == 1023 and s34.flip_bits_ignored() == 54)
    for i in (25, 26):
        a8 = m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28))
        case('corpus: entry %d is 8bpp, 7x64-byte tiles, 30x5, indices {0,2} resolved by bank 0' % i,
             a8.desc.bpp == 8 and len(a8.tiles) == 7 and all(len(t) == 64 for t in a8.tiles)
             and (a8.desc.width, a8.desc.height) == (30, 5)
             and set(l for _, l in a8.indexed()) == {0, 2} and a8.unresolved_indices() == [])
    case('corpus: every decoded asset renders without an unresolved pixel',
         all(len(c.asset.rgba()) == c.asset.width_px * c.asset.height_px for c in m.decoded()))
    n = gg.roundtrip(rom, m)
    case('corpus: roundtrip byte identical (116 x 4 spans incl. identical shared ones)', n == 464)
    case('corpus: parse did not mutate the source',
         hashlib.sha256(rom).hexdigest() == gg.SOURCE_SHA256)
    ro = m.asset(gg.candidate_id(gg.TABLE_BASE + 0 * 28))
    case('corpus: writing a read-only corpus asset is refused',
         raises(gg.GtaGraphicsError, ro.replace_indexed, [0] * (ro.width_px * ro.height_px)))
    # writing the logo leaves every non-logo span byte-identical and the model rebuilds
    a = m.asset(gg.candidate_id(gg.LOGO_DESCRIPTOR_OFFSET))
    a.replace_indexed([l for _, l in a.indexed()][::-1])
    image, changed = gg.rebuild(rom, m)
    case('corpus: rebuilding with one logo change touches only that tiledata+map',
         sorted(o for o, _, _ in changed) == ['gfx:0xC98B1C/map', 'gfx:0xC98B1C/tiledata']
         and all(image[o:o + 28] == rom[o:o + 28] for o in range(gg.TABLE_BASE, gg.OBSERVED_TABLE[1], 28)))
    protected = [(0xC98978, 116 * 28)] + [(c.asset.palette_off, c.desc.palette_bytes) for c in m.decoded()]
    case('corpus: descriptor table and every palette word unchanged after a logo rebuild',
         all(image[o:o + n_] == rom[o:o + n_] for o, n_ in protected))
    m = gg.parse_gta_advance(rom)
    case('corpus: logo variants 11..15 opaque bboxes measured',
         [m.asset(gg.candidate_id(gg.TABLE_BASE + i * 28)).opaque_bbox() for i in (11, 15)]
         == [(97, 32, 149, 87), (77, 4, 183, 114)])
    a = m.asset(gg.candidate_id(gg.LOGO_DESCRIPTOR_OFFSET))
    same = a.replace_indexed([l for _, l in a.indexed()])
    case('corpus: re-tiling the logo\'s own picture fits its budget',
         not same.overflow and same.available == 135)


def main():
    for fn in (test_descriptor_parse, test_structural_refusals, test_flags_and_indices,
               test_flips_and_transparency, test_read_only_formats, test_writer_0x20_positive,
               test_writer_0x60_positive, test_writer_0x00_positive,
               test_writer_refusal_for_read_only_flags, test_census_and_roundtrip,
               test_repack_refusals, test_replace, test_contact_sheets, test_corpus):
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
