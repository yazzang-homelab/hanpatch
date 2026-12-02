"""Tests for the GTA Advance OBJ sprite inventory reader (`gta_sprites`).

Synthetic images are assembled from small builders so every axis - model
header bounds, count, pointer targets, part geometry, required-byte doubling
and DMA safety, compressed flag versus stream header (raw is never sniffed),
nominal versus decoded size, the two views of a flagged 32x64, aliases and
conflicting contexts, palette provenance, rendering and out-of-bound views -
is proved without the cartridge. The corpus cases run only when the pristine
image is on this host and assert the one model/part pair the parent measured;
they write nothing and copy no source bytes into the repository.

Run: python3 tests/test_gta_sprites.py
"""
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_compression as gc  # noqa: E402
from hanpatch.platforms.gba import gta_sprites as gs  # noqa: E402

PASS, FAIL, SKIP = [], [], []

CORPUS = '/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba'
BUS = gs.BUS_BASE


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def reason_of(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except gs.GtaSpriteError as e:
        return e.reason
    except Exception:
        return 'wrong-exception'
    return None


# --------------------------------------------------------------------------
# fixture builders

def model_bytes(count, part_array_off, palette_off, flags, raw0=b'\xA0' * 12, raw13=b'\xB1\xB2\xB3',
                raw24=b'\xC4' * 10):
    return struct.pack('<12sB3sII10sH', raw0, count, raw13, BUS + part_array_off,
                       BUS + palette_off, raw24, flags)


def part_bytes(w, h, source_off, nominal, lx=0, ly=0, flags16=0, u2=0x22, u3=0x33):
    return struct.pack('<BBBBIIhhB', w, h, u2, u3, BUS + source_off, nominal, lx, ly, flags16)


def pad4(b):
    return b + b'\0' * (-len(b) % 4)


PAL = struct.pack('<16H', *[0x7FFF - i * 0x421 for i in range(16)])


def picture(w, h, fill_index):
    """4bpp tile bytes for a w x h picture where pixel (x, y) has local
    index ((x + y + fill_index) % 15) + 1 - never 0, so nothing is transparent."""
    tiles_x = w // 8
    out = bytearray(w * h // 2)
    for y in range(h):
        for x in range(w):
            idx = ((x + y + fill_index) % 15) + 1
            ty, py = divmod(y, 8)
            tx, px = divmod(x, 8)
            o = (ty * tiles_x + tx) * 32 + py * 4 + px // 2
            if px % 2 == 0:
                out[o] |= idx
            else:
                out[o] |= idx << 4
    return bytes(out)


class Image:
    """Grows a fake ROM; every placement is 4-aligned; returns file offsets."""

    def __init__(self):
        self.buf = bytearray(b'\xEE' * 0x40)

    def put(self, data):
        off = len(self.buf)
        self.buf += pad4(data)
        return off

    def rom(self):
        return bytes(self.buf)


def simple_image(compressed=True, w=16, h=16, nominal=None, flags16=0, payload=None, source=None,
                 count=1):
    """One model, one part, one source. Returns (rom, model_off, part_off, source_off)."""
    img = Image()
    pal = img.put(PAL)
    payload = picture(w, h, 3) if payload is None else payload
    nominal = len(payload) if nominal is None else nominal
    if source is None:
        source = gc.encode(payload) if compressed else payload
    src = img.put(source)
    part = img.put(part_bytes(w, h, src, nominal, -4, 7, flags16))
    arr = img.put(struct.pack('<I', BUS + part) * count)
    flags = 0x0020 | (gs.FLAG_COMPRESSED if compressed else 0)
    model = img.put(model_bytes(count, arr, pal, flags))
    return img.rom(), model, part, src


# --------------------------------------------------------------------------

def test_records():
    rom, m, p, s = simple_image()
    model = gs.read_model(rom, m)
    case('model: fields split at +12/+16/+20/+34',
         (model.count, model.part_array_off, model.palette_off, model.flags)
         == (1, m - 4, 0x40, 0x0028) and model.compressed)
    case('model: raw runs preserved and serialize is byte identical',
         model.raw0 == b'\xA0' * 12 and model.raw13 == b'\xB1\xB2\xB3' and model.raw24 == b'\xC4' * 10
         and model.serialize() == rom[m:m + 36])
    part = gs.read_part(rom, p)
    case('part: fields split, signed offsets, unknown bytes kept',
         (part.width, part.height, part.unknown2, part.unknown3, part.source_off, part.nominal,
          part.local_x, part.local_y, part.flags16) == (16, 16, 0x22, 0x33, s, 128, -4, 7, 0)
         and part.serialize() == rom[p:p + 17])
    case('model: out of range / unaligned',
         reason_of(gs.read_model, rom, len(rom) - 8) == gs.R_MODEL_OUT_OF_RANGE
         and reason_of(gs.read_model, rom, 0x42) == gs.R_MODEL_UNALIGNED)
    case('part: out of range / unaligned',
         reason_of(gs.read_part, rom, len(rom) - 4) == gs.R_PART_OUT_OF_RANGE
         and reason_of(gs.read_part, rom, p + 1) == gs.R_PART_UNALIGNED)
    case('layout: 12 native OBJ shapes, 36/17 minimum sizes',
         len(gs.OBJ_SHAPES) == 12 and gs.MODEL_SIZE == 36 and gs.PART_SIZE == 17
         and (32, 64) in gs.OBJ_SHAPES and (64, 8) not in gs.OBJ_SHAPES)


def test_model_axes():
    rom, m, p, s = simple_image()
    for count in (0, 7):
        bad = bytearray(rom)
        bad[m + 12] = count
        inv = gs.build_inventory(bytes(bad), [m])
        case('model: count %d rejected with offset+reason' % count,
             len(inv.rejected) == 1 and inv.rejected[m].reason == gs.R_BAD_COUNT
             and inv.rejected[m].offset == m and m not in inv.models)
    rom6, m6, p6, _ = simple_image(count=6)
    inv = gs.build_inventory(rom6, [m6])
    case('model: count 6 accepted, six edges to one part (aliases counted)',
         m6 in inv.models and inv.edges == 6 and inv.parts[p6].parents == [m6] * 6
         and len(inv.sources[inv.parts[p6].source_offset].edges) == 6
         and len(inv.parts[p6].contexts) == 1 and not inv.parts[p6].conflicting)
    bad = bytearray(rom)
    struct.pack_into('<I', bad, m + 16, 0x02000000)
    inv = gs.build_inventory(bytes(bad), [m])
    case('model: part array outside ROM -> part_array_not_rom',
         inv.rejected[m].reason == gs.R_PART_ARRAY_NOT_ROM)
    bad = bytearray(rom)
    struct.pack_into('<I', bad, m - 4, BUS + len(rom) - 8)     # part pointer near the end
    inv = gs.build_inventory(bytes(bad), [m])
    case('model: part pointer without 17 bytes -> part_pointer_not_rom',
         inv.rejected[m].reason == gs.R_PART_POINTER_NOT_ROM)
    bad = bytearray(rom)
    struct.pack_into('<I', bad, m + 20, BUS + len(rom) - 16)
    inv = gs.build_inventory(bytes(bad), [m])
    case('model: palette without 32 bytes -> palette_not_rom',
         inv.rejected[m].reason == gs.R_PALETTE_NOT_ROM)
    inv = gs.build_inventory(rom, [m, m, len(rom) - 8, 0x10, 0x10, len(rom) - 8, m])
    case('inventory: duplicate candidates read once - accepted AND rejected - candidate order kept',
         len(inv.models) == 1 and list(inv.rejected) == [len(rom) - 8, 0x10]
         and inv.counts()['rejected_candidates'] == 2 and inv.edges == 1
         and inv.rejected[len(rom) - 8].reason == gs.R_MODEL_OUT_OF_RANGE
         and all('text' not in r.reason for r in inv.rejected.values()))


def test_part_geometry():
    rom, m, p, s = simple_image(compressed=False)
    ok_inv = gs.build_inventory(rom, [m])
    case('part: 16x16 raw 128 accepted', ok_inv.parts[p].accepted
         and ok_inv.parts[p].part.required_bytes == 128)

    def mutate(w=None, h=None, nominal=None, flags16=None):
        bad = bytearray(rom)
        if w is not None:
            bad[p] = w
        if h is not None:
            bad[p + 1] = h
        if nominal is not None:
            struct.pack_into('<I', bad, p + 8, nominal)
        if flags16 is not None:
            bad[p + 16] = flags16
        return gs.build_inventory(bytes(bad), [m]).parts[p]

    def only_reason(entry):
        """Reason of the single context read (geometry errors surface per context)."""
        reads = list(entry.contexts.values())
        return reads[0].reason if len(reads) == 1 else 'n-contexts=%d' % len(reads)

    case('part: 64x8 is not a native OBJ shape -> bad_shape',
         only_reason(mutate(w=64, h=8)) == gs.R_BAD_SHAPE)
    case('part: nominal 0 -> zero_bytes', only_reason(mutate(nominal=0)) == gs.R_ZERO_BYTES)
    case('part: nominal 0x10000 -> u16_overflow', only_reason(mutate(nominal=0x10000)) == gs.R_U16_OVERFLOW)
    case('part: doubled 0x8000 -> u16_overflow',
         only_reason(mutate(w=32, h=64, nominal=0x8000, flags16=1)) == gs.R_U16_OVERFLOW)
    case('part: nominal 130 -> unaligned_dma', only_reason(mutate(nominal=130)) == gs.R_UNALIGNED_DMA)
    e = mutate(nominal=len(rom))
    case('part: raw extent past image -> raw_overrun', only_reason(e) == gs.R_RAW_OVERRUN
         and e.readable and not e.accepted)
    e = mutate(w=32, h=64, nominal=1024, flags16=1)
    case('part: 32x64 alt bit doubles required bytes', e.part.required_bytes == 2048
         and e.part.doubling_applies)
    e = mutate(w=32, h=64, nominal=1024, flags16=0)
    case('part: 32x64 without alt bit does not double', e.part.required_bytes == 1024)
    e = mutate(w=64, h=32, nominal=1024, flags16=1)
    case('part: 64x32 with alt bit does not double', e.part.required_bytes == 1024
         and len(e.views) == 1)
    e = mutate(w=16, h=16, nominal=128, flags16=0xFF)
    case('part: flags16 upper bits preserved, alt read from bit 0 only',
         e.part.flags16 == 0xFF and e.part.alternate and not e.part.doubling_applies)
    inv = gs.build_inventory(rom, [m])
    entry = inv.parts[p]
    case('part: rejected part keeps parent edges', mutate(w=64, h=8).parents == [m]
         and entry.parents == [m])
    case('part: signed local offsets are metadata only; no composite API is declared',
         (entry.part.local_x, entry.part.local_y) == (-4, 7)
         and not hasattr(gs, 'compose_model') and not hasattr(gs, 'R_NOT_IMPLEMENTED'))
    # Unreadable part: pointer lands on the last aligned 4 bytes (<17 available) is refused by
    # the model gate; a part inside the image but unaligned is refused at part level with no
    # invented fields.
    bad = bytearray(rom)
    struct.pack_into('<I', bad, m - 4, BUS + p + 2)
    bad2 = bytearray(bad)
    inv = gs.build_inventory(bytes(bad2), [m])
    e = inv.parts[p + 2]
    case('part: unreadable part reported with offset+error, no PartRecord fabricated',
         not e.readable and e.part is None and e.reason == gs.R_PART_UNALIGNED and e.parents == [m]
         and e.contexts == {} and e.views == () and e.source_offset is None
         and e.as_dict()['offset'] == '0x%06X' % (p + 2) and 'width' not in e.as_dict()
         and inv.counts()['parts_unreadable'] == 1)


def test_compression_axis():
    pic = picture(16, 16, 1)
    rom, m, p, s = simple_image(compressed=True, payload=pic)
    inv = gs.build_inventory(rom, [m])
    src = gs.select_source(inv, p)
    case('compressed: model flag drives decode, full stream kept',
         src.compressed and src.data == pic and src.size_match and src.extent == len(gc.encode(pic))
         and src.stream.serialize() == rom[s:s + src.extent])
    # Same bytes, flag cleared: raw read of 128 bytes starting at the 0x30 header - no sniffing.
    bad = bytearray(rom)
    struct.pack_into('<H', bad, m + 34, 0x0020)
    inv = gs.build_inventory(bytes(bad), [m])
    src = gs.select_source(inv, p)
    case('raw: 0x30 header is NOT magic-sniffed; 128 raw bytes preserved',
         not src.compressed and src.data == rom[s:s + 128] and src.extent == 128 and src.stream is None)
    # Flag set but bytes are raw picture: strict decoder rejects with gta_compression reason.
    rom2, m2, p2, s2 = simple_image(compressed=True, source=pic)
    inv = gs.build_inventory(rom2, [m2])
    case('compressed: raw bytes under the flag -> rle:<reason>, part kept with parent',
         inv.parts[p2].readable and not inv.parts[p2].accepted
         and only_read(inv.parts[p2]).reason == gs.R_RLE
         and only_read(inv.parts[p2]).detail.startswith(gc.R_BAD_MAGIC)
         and inv.parts[p2].parents == [m2]
         and s2 in inv.sources and inv.sources[s2].accepted_reads == []
         and reason_of(gs.select_source, inv, p2) == gs.R_NO_CONTEXT)
    # Decoded 256 bytes against nominal 128: never truncated, mismatch reported.
    big = picture(16, 32, 2)
    rom3, m3, p3, s3 = simple_image(compressed=True, payload=big, nominal=128)
    inv = gs.build_inventory(rom3, [m3])
    src = gs.select_source(inv, p3)
    case('compressed: decoded 256 vs nominal 128 -> size_match False, data not truncated',
         len(src.data) == 256 and src.required_bytes == 128 and not src.size_match
         and inv.counts()['sources_size_mismatch'] == 1)
    # Stream whose bytes end at the image end before the declared output is complete.
    img = Image()
    pal4 = img.put(PAL)
    part4 = img.put(part_bytes(16, 16, 0, 128))
    arr4 = img.put(struct.pack('<I', BUS + part4))
    m4 = img.put(model_bytes(1, arr4, pal4, 0x0008))
    s4 = len(img.buf)
    rom4 = bytearray(img.rom() + gc.encode(pic)[:-3])   # unpadded: the image ends mid-stream
    struct.pack_into('<I', rom4, part4 + 4, BUS + s4)
    inv = gs.build_inventory(bytes(rom4), [m4])
    case('compressed: stream cut by image end -> rle:truncated',
         only_read(inv.parts[part4]).reason == gs.R_RLE
         and gc.R_TRUNCATED in only_read(inv.parts[part4]).detail)
    # Source pointer outside ROM.
    bad = bytearray(rom)
    struct.pack_into('<I', bad, p + 4, 0x03000000)
    inv = gs.build_inventory(bytes(bad), [m])
    case('source: pointer outside ROM window -> source_not_rom',
         only_read(inv.parts[p]).reason == gs.R_SOURCE_NOT_ROM and inv.sources == {})


def only_read(entry):
    reads = list(entry.contexts.values())
    assert len(reads) == 1, reads
    return reads[0]


def test_alternate_views():
    primary = picture(32, 64, 5)
    alt = picture(64, 32, 9)
    rom, m, p, s = simple_image(compressed=True, w=32, h=64, nominal=1024, flags16=1,
                                payload=primary + alt)
    inv = gs.build_inventory(rom, [m])
    entry = inv.parts[p]
    src = gs.select_source(inv, p)
    views = entry.views
    case('alternate: flagged 32x64 with 2048 bytes -> two views, not 32x128',
         len(views) == 2 and (views[0].role, views[0].byte_offset, views[0].width, views[0].height)
         == ('primary', 0, 32, 64)
         and (views[1].role, views[1].byte_offset, views[1].width, views[1].height)
         == ('alternate', 1024, 64, 32) and src.size_match and src.required_bytes == 2048)
    pal = inv.models[m].palette
    a = gs.render_view(src, views[0], pal, obj_mapping='1d')
    b = gs.render_view(src, views[1], pal, obj_mapping='1d')
    case('alternate: each view renders its own byte window',
         len(a) == 32 * 64 * 4 and len(b) == 64 * 32 * 4 and a != b)
    ref_a = gs.render_view(gs.Source(0, False, 1024, None, primary, 1024), gs.View('primary', 0, 32, 64),
                           pal, obj_mapping='1d')
    ref_b = gs.render_view(gs.Source(0, False, 1024, None, alt, 1024), gs.View('primary', 0, 64, 32),
                           pal, obj_mapping='1d')
    case('alternate: window 1024.. decodes as an independent 64x32 picture', a == ref_a and b == ref_b)
    case('alternate: counts report the doubled part', inv.counts()['parts_alternate'] == 1)
    case('alternate: view dicts carry role/offset/shape',
         entry.as_dict()['views'][1] == {'role': 'alternate', 'byte_offset': 1024, 'width': 64,
                                         'height': 32})


def test_aliases_and_conflicts():
    img = Image()
    pal = img.put(PAL)
    pic = picture(16, 16, 4)
    enc = img.put(gc.encode(pic))
    raw = img.put(pic)
    part_a = img.put(part_bytes(16, 16, enc, 128))          # -> compressed source
    part_b = img.put(part_bytes(16, 16, enc, 128, 3, 3))    # same source, other part
    part_c = img.put(part_bytes(16, 16, raw, 128))          # raw source
    part_d = img.put(part_bytes(16, 32, raw, 256))          # raw source, different shape
    arr1 = img.put(struct.pack('<II', BUS + part_a, BUS + part_c))
    arr2 = img.put(struct.pack('<II', BUS + part_a, BUS + part_b))
    arr3 = img.put(struct.pack('<I', BUS + part_d))
    arr4 = img.put(struct.pack('<I', BUS + part_a))
    arr5 = img.put(struct.pack('<I', BUS + part_c))
    m1 = img.put(model_bytes(2, arr1, pal, 0x0008))          # compressed: part_c fails here
    m2 = img.put(model_bytes(2, arr2, pal, 0x0008))
    m3 = img.put(model_bytes(1, arr3, pal, 0x0000))
    m4 = img.put(model_bytes(1, arr4, pal, 0x0000))          # part_a again, RAW context
    m5 = img.put(model_bytes(1, arr5, pal, 0x0000))          # part_c under RAW: valid
    rom = img.rom()
    order = [m1, m2, m3, m4, m5]
    inv = gs.build_inventory(rom, order)
    c = inv.counts()
    case('alias: 5 models, 7 edges, 4 distinct parts',
         (c['models'], c['edges'], c['parts']) == (5, 7, 4))
    ea = inv.parts[part_a]
    case('alias: part_a has three parents in candidate order',
         ea.parents == [m1, m2, m4] and c['parts_aliased'] == 2)
    ka = gs.Context(True, 128, 16, 16).key
    kr = gs.Context(False, 128, 16, 16).key
    case('context: part_a read under two contexts, both accepted, each with its own parents',
         list(ea.contexts) == [ka, kr] and ea.contexts[ka].parents == [m1, m2]
         and ea.contexts[kr].parents == [m4] and ea.contexts[ka].accepted and ea.contexts[kr].accepted
         and ea.conflicting)
    case('context: compressed read decodes, raw read is 128 header-led bytes - neither hidden',
         ea.contexts[ka].source.data == pic and ea.contexts[kr].source.data == rom[enc:enc + 128])
    case('select: ambiguous part refuses without an explicit context',
         reason_of(gs.select_source, inv, part_a) == gs.R_AMBIGUOUS_CONTEXT
         and reason_of(ea.select) == gs.R_AMBIGUOUS_CONTEXT)
    case('select: explicit Context or key tuple picks a read; unknown key -> no_context',
         gs.select_source(inv, part_a, gs.Context(True, 128, 16, 16)).compressed is True
         and gs.select_source(inv, part_a, kr).compressed is False
         and reason_of(gs.select_source, inv, part_a, (True, 256, 16, 16)) == gs.R_NO_CONTEXT
         and reason_of(gs.select_source, inv, 0x10) == gs.R_NO_CONTEXT)
    ec = inv.parts[part_c]
    kcc = gs.Context(True, 128, 16, 16).key
    case('context: part_c failed first (rle under m1) but valid second (raw under m5) - both kept',
         ec.parents == [m1, m5] and ec.contexts[kcc].reason == gs.R_RLE
         and ec.contexts[kcc].parents == [m1] and ec.contexts[kr].accepted
         and ec.contexts[kr].parents == [m5] and ec.accepted)
    case('select: single accepted context selects without naming, failed context not a fallback',
         gs.select_source(inv, part_c).data == pic and ec.select().context.key == kr)
    se = inv.sources[enc]
    case('source: enc reached by 4 edges under 2 contexts, conflicting, flag mixed (None)',
         len(se.edges) == 4 and [e[0] for e in se.edges] == [part_a, part_a, part_b, part_a]
         and [e[1] for e in se.edges] == [m1, m2, m2, m4]
         and len(se.reads) == 2 and se.conflicting and se.compressed is None
         and c['sources_conflicting'] == 2 and c['sources_mixed_flag'] == 2)
    sr = inv.sources[raw]
    case('source: raw reached under (True,128,16,16) failed, (False,128,16,16) ok, (False,256,16,32) ok',
         set(sr.reads) == {kcc, kr, gs.Context(False, 256, 16, 32).key}
         and not sr.reads[kcc].accepted and len(sr.accepted_reads) == 2 and sr.compressed is None)
    # Parent-order independence: reversed candidates give identical context reads and counts.
    inv_r = gs.build_inventory(rom, list(reversed(order)))
    same = all(
        set(inv.parts[po].contexts) == set(inv_r.parts[po].contexts)
        and all(inv.parts[po].contexts[k].accepted == inv_r.parts[po].contexts[k].accepted
                and (inv.parts[po].contexts[k].source is None
                     or inv.parts[po].contexts[k].source.data == inv_r.parts[po].contexts[k].source.data)
                and sorted(inv.parts[po].contexts[k].parents) == sorted(inv_r.parts[po].contexts[k].parents)
                for k in inv.parts[po].contexts)
        for po in inv.parts)
    case('order: reversed candidate order yields the same contexts, results and parent sets',
         same and inv_r.counts() == c and sorted(inv_r.parts[part_a].parents) == sorted(ea.parents))
    case('order: reversed order changes only insertion order of parents/edges',
         inv_r.parts[part_a].parents == [m4, m2, m1]
         and [e[1] for e in inv_r.sources[enc].edges] == [m4, m2, m2, m1])
    # Consistent contexts: two parts, same flag/bytes/shape -> alias, not conflict.
    inv2 = gs.build_inventory(rom, [m2])
    case('alias: same flag/bytes/shape contexts are aliases, not conflicts',
         len(inv2.sources[enc].edges) == 2 and len(inv2.sources[enc].reads) == 1
         and not inv2.sources[enc].conflicting and inv2.sources[enc].compressed is True
         and inv2.counts()['sources_conflicting'] == 0 and inv2.counts()['sources_rle'] == 1)
    d = inv.as_dict()
    case('inventory: as_dict is JSON-shaped with counts/models/parts/sources/rejected',
         set(d) >= {'counts', 'models', 'parts', 'sources', 'rejected', 'palette_provenance'}
         and d['parts'][0]['aliases'] == 3 and len(d['parts'][0]['contexts']) == 2
         and d['parts'][0]['conflicting'] is True and d['rejected'] == [])


def test_palette_and_render():
    rom, m, p, s = simple_image(compressed=True)
    inv = gs.build_inventory(rom, [m])
    pal = inv.models[m].palette
    case('palette: 16 raw BGR555 words preserved',
         pal.words == struct.unpack('<16H', PAL) and pal.offset == 0x40)
    case('palette: provenance names M+20, factory call 0x0806006A -> 0x08014B34, override unknown',
         pal.provenance == {'source': 'M+20', 'proven_by_call_bus': '0x0806006A',
                            'proven_target_bus': '0x08014B34',
                            'runtime_override': 'runtime_override_unknown'})
    case('palette: bgr555 -> rgba', gs.bgr555_to_rgba(0x7C1F) == (248, 0, 248, 255)
         and gs.bgr555_to_rgba(0x03E0) == (0, 248, 0, 255))
    src = gs.select_source(inv, p)
    view = inv.parts[p].views[0]
    case('render: obj_mapping must be explicit 1d',
         reason_of(gs.render_view, src, view, pal) == gs.R_OBJ_MAPPING
         and reason_of(gs.render_view, src, view, pal, obj_mapping='2d') == gs.R_OBJ_MAPPING)
    rgba = gs.render_view(src, view, pal, obj_mapping='1d')
    # pixel (x, y) index = ((x + y + 3) % 15) + 1; check (0,0)=4, (9,0)=13, (0,9)=13, (15,15)=4
    def px(x, y):
        o = (y * 16 + x) * 4
        return tuple(rgba[o:o + 4])
    case('render: 4bpp 8x8 1d tile order, low nibble left',
         px(0, 0) == pal.rgba(4) and px(9, 0) == pal.rgba(13) and px(0, 9) == pal.rgba(13)
         and px(15, 15) == pal.rgba(4) and len(rgba) == 16 * 16 * 4)
    # Local 0 transparent.
    zero = gs.Source(0, False, 32, None, b'\0' * 32, 32)
    out = gs.render_view(zero, gs.View('primary', 0, 8, 8), pal, obj_mapping='1d')
    case('render: local 0 is transparent (alpha 0)', out == b'\0' * 256)
    # Nominal shorter than geometry: view out of bound, not padded.
    short = gs.Source(0, False, 64, None, b'\x11' * 64, 64)
    case('render: 16x16 view over 64 bytes -> view_out_of_bound',
         reason_of(gs.render_view, short, gs.View('primary', 0, 16, 16), pal, obj_mapping='1d')
         == gs.R_VIEW_OUT_OF_BOUND)
    case('render: alternate view over undersized 32x64 source -> view_out_of_bound',
         reason_of(gs.render_view, gs.Source(0, False, 2048, None, b'\x11' * 1024, 1024),
                   gs.View('alternate', 1024, 64, 32), pal, obj_mapping='1d') == gs.R_VIEW_OUT_OF_BOUND)
    case('render: 1d mapping evidence flag is the observed DISPCNT bit, not a universal claim',
         gs.OBSERVED_DISPCNT_OBJ_1D is True and gs.OBJ_MAPPING_1D == '1d')


def test_pointer_run():
    img = Image()
    a = img.put(b'\x01' * 4)
    b = img.put(b'\x02' * 4)
    run = img.put(struct.pack('<III', BUS + a, BUS + b, 0x03000000))
    rom = img.rom()
    end, targets = gs.pointer_run_targets(rom, run)
    case('pointer run: targets are unlabelled offsets, stop at first non-ROM word',
         targets == [a, b] and end == run + 8)
    inv = gs.build_inventory(rom, targets)
    case('pointer run: non-model targets are kept as rejected with reason, not labelled',
         len(inv.rejected) == 2 and all(r.reason in gs.REASONS for r in inv.rejected.values()))


def test_corpus():
    if not os.path.exists(CORPUS):
        skip('corpus', 'pristine image not on this host')
        return
    with open(CORPUS, 'rb') as fh:
        rom = fh.read()
    if hashlib.sha256(rom).hexdigest() != gs.SOURCE_SHA256:
        skip('corpus', 'image is not the measured revision')
        return
    m = gs.read_model(rom, gs.ORIGINAL_MODEL_OFFSET)
    case('corpus: M 0xA824DC count 1, part array 0x08F72298, palette 0x08A824BC, flags 0x0028',
         (m.count, m.part_array_bus, m.palette_bus, m.flags) == (1, 0x08F72298, 0x08A824BC, 0x0028))
    d = gs.read_part(rom, gs.ORIGINAL_PART_OFFSET)
    case('corpus: D 0xA824A8 16x16 source 0x08A82430 nominal 128 alt 0',
         (d.width, d.height, d.source_bus, d.nominal, d.alternate) == (16, 16, 0x08A82430, 128, False))
    inv = gs.build_inventory(rom, [gs.ORIGINAL_MODEL_OFFSET])
    entry = inv.parts.get(gs.ORIGINAL_PART_OFFSET)
    case('corpus: model accepted, part reached through the array, source decodes to 128 bytes',
         gs.ORIGINAL_MODEL_OFFSET in inv.models and entry is not None and entry.accepted
         and not entry.conflicting and entry.select().context.compressed
         and gs.select_source(inv, gs.ORIGINAL_PART_OFFSET).size_match
         and inv.sources[entry.source_offset].compressed is True)
    case('corpus: parse did not mutate the source',
         hashlib.sha256(rom).hexdigest() == gs.SOURCE_SHA256)


def main():
    for fn in (test_records, test_model_axes, test_part_geometry, test_compression_axis,
               test_alternate_views, test_aliases_and_conflicts, test_palette_and_render,
               test_pointer_run, test_corpus):
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
