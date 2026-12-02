"""Tests for the GTA Advance menu table and dialogue record readers.

Synthetic images are built word by word so slot ids, alias relationships,
empty and control-bearing strings, EOF pointers, rejection reporting and the
byte-identical roundtrip are proved without the cartridge. The corpus cases run
when the pristine image is present on this host and assert the measured
counts; they do not write any extracted text.

Run: python3 tests/test_gta_text.py
"""
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_text as gt  # noqa: E402

PASS, FAIL, SKIP = [], [], []

#: The measured source, when the title work tree is on this host.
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


def u32(v):
    return struct.pack('<I', v)


class Image:
    """A small ROM with a string pool at `pool`, tables placed by the test."""

    def __init__(self, size=0x4000, pool=0x1000):
        self.rom = bytearray(size)
        self.cursor = pool
        self.ptrs = {}

    def string(self, raw):
        """Place `raw` + NUL once, 4-aligned, and return its bus pointer."""
        if raw in self.ptrs:
            return self.ptrs[raw]
        off = self.cursor
        self.rom[off:off + len(raw) + 1] = raw + b'\0'
        self.cursor = off + len(raw) + 1
        self.cursor += (-self.cursor) % 4
        ptr = gt.BUS_BASE + off
        self.ptrs[raw] = ptr
        return ptr

    def words(self, off, values):
        for i, v in enumerate(values):
            self.rom[off + i * 4:off + i * 4 + 4] = u32(v)

    def record(self, off, ptrs):
        words = []
        for lang, p in enumerate(ptrs):
            words += [lang, p]
        self.words(off, words)

    def directory(self, root, rows_at, rows, count=None):
        """Root {count @+0, descriptors_ptr @+0x18} and 12-byte rows.

        `rows` is `[(label_bytes, pair_count, pairs_off)]`; each row's pairs
        block must already have been placed with `record`.
        """
        self.words(root, [len(rows) if count is None else count])
        self.words(root + 0x18, [gt.BUS_BASE + rows_at])
        for i, (label, pc, pairs_off) in enumerate(rows):
            self.words(rows_at + i * 12,
                       [self.string(label), pc, gt.BUS_BASE + pairs_off])
        return gt.DialogueLayout(root_off=root)


# --------------------------------------------------------------------------
# menu table

def menu_image():
    img = Image()
    layout = gt.MenuLayout(table_off=0x100, lang_stride=0x10, languages=2)  # 4 slots
    en = [img.string(b'ENGLISH'), img.string(b''), img.string(b'A'),
          img.string(b'LINE1\nLINE2\r')]
    es = [img.string(b'ESPA\xd1OL'), img.string(b''), img.string(b'A'),
          img.string(b'\x01\x02\x7f')]
    img.words(layout.table_off, en)
    img.words(layout.table_off + layout.lang_stride, es)
    return img, layout


def test_menu_parse():
    img, layout = menu_image()
    m = gt.parse_menu_table(img.rom, layout)
    case('menu: slot count = languages * stride/4',
         len(m.slots) == 8 and layout.slots_per_language == 4)
    case('menu: stable ids, english first',
         [s.slot_id for s in m.slots[:4]] == ['menu:0:0', 'menu:0:1', 'menu:0:2', 'menu:0:3'])
    case('menu: exact word offsets',
         m.slot('menu:1:2').word_off == 0x100 + 0x10 + 8)
    case('menu: exact pointer and string offset',
         m.slot('menu:0:0').ptr == img.ptrs[b'ENGLISH']
         and m.slot('menu:0:0').string_off == img.ptrs[b'ENGLISH'] - gt.BUS_BASE)
    case('menu: empty string is a real slot', m.text('menu:0:1') == b'')
    case('menu: one-byte string kept', m.text('menu:0:2') == b'A')
    case('menu: control bytes kept exactly',
         m.text('menu:0:3') == b'LINE1\nLINE2\r' and m.text('menu:1:3') == b'\x01\x02\x7f')
    case('menu: latin-1 high bytes kept', m.text('menu:1:0') == b'ESPA\xd1OL')
    al = m.aliases()
    case('menu: duplicate pointers reported as aliases',
         al.get(img.ptrs[b'A']) == ['menu:0:2', 'menu:1:2']
         and al.get(img.ptrs[b'']) == ['menu:0:1', 'menu:1:1'] and len(al) == 2)
    c = m.counts()
    case('menu: counts distinguish pointers from slots',
         c['distinct_pointers'] == 6 and c['empty_strings'] == 1
         and c['empty_slots'] == 2 and c['control_bearing_strings'] == 2)


def test_menu_refusals():
    img, layout = menu_image()
    case('menu: table past image refused',
         raises(gt.GtaTextError, gt.parse_menu_table, img.rom,
                gt.MenuLayout(len(img.rom) - 8, 0x10, 1)))
    case('menu: unaligned stride refused',
         raises(gt.GtaTextError, gt.MenuLayout, 0x100, 0x12, 1))
    bad = bytearray(img.rom)
    bad[0x104:0x108] = u32(0x02000000)  # EWRAM, not ROM
    case('menu: non-ROM pointer refused',
         raises(gt.GtaTextError, gt.parse_menu_table, bad, layout))
    bad = bytearray(img.rom)
    bad[0x104:0x108] = u32(gt.BUS_BASE + len(bad))  # one past EOF
    case('menu: pointer one past EOF refused',
         raises(gt.GtaTextError, gt.parse_menu_table, bad, layout))
    # last byte is a NUL -> empty string at EOF is legal
    ok = bytearray(img.rom)
    ok[0x104:0x108] = u32(gt.BUS_BASE + len(ok) - 1)
    m = gt.parse_menu_table(ok, layout)
    case('menu: empty string on the last byte accepted', m.text('menu:0:1') == b'')
    # a string running to EOF with no NUL
    bad = bytearray(img.rom)
    bad[-4:] = b'ABCD'
    bad[0x104:0x108] = u32(gt.BUS_BASE + len(bad) - 4)
    case('menu: unterminated string at EOF refused',
         raises(gt.GtaTextError, gt.parse_menu_table, bad, layout))
    bad = bytearray(img.rom)
    bad[0x2000:0x2000 + gt.MAX_STRING + 8] = b'X' * (gt.MAX_STRING + 8)
    bad[0x104:0x108] = u32(gt.BUS_BASE + 0x2000)
    case('menu: string longer than bound refused',
         raises(gt.GtaTextError, gt.parse_menu_table, bad, layout))


# --------------------------------------------------------------------------
# dialogue records

def dialogue_image():
    img = Image()
    a = [img.string(b'HELLO'), img.string(b'HOLA'), img.string(b'SALUT'),
         img.string(b'CIAO'), img.string(b'HALLO')]
    b = [img.string(b''), img.string(b'X'), img.string(b'X'),
         img.string(b'\x0b\x0c'), img.string(b'HELLO')]
    img.record(0x200, a)
    img.record(0x300, b)             # not contiguous with the first
    # candidates that must be rejected, not skipped silently
    img.record(0x400, [0, 1, 2, 3, 4])                       # small ints
    img.record(0x500, a[:4] + [gt.BUS_BASE + len(img.rom)])  # one past EOF
    # lang words present at an unaligned offset: not a candidate
    img.rom[0x601:0x601 + 40] = bytes(img.rom[0x200:0x200 + 40])
    return img, a, b


def test_dialogue_scan():
    img, a, b = dialogue_image()
    m = gt.scan_dialogue_records(img.rom)
    case('dlg: two records found at exact offsets', m.dialogue_records == [0x200, 0x300])
    case('dlg: ten slots with stable ids',
         len(m.slots) == 10 and m.slots[0].slot_id == 'dlg:0x000200:0'
         and m.slots[9].slot_id == 'dlg:0x000300:4')
    case('dlg: word offset is record + lang*8 + 4',
         m.slot('dlg:0x000300:3').word_off == 0x300 + 3 * 8 + 4)
    case('dlg: index is the record offset', m.slot('dlg:0x000300:3').index == 0x300)
    case('dlg: empty string kept', m.text('dlg:0x000300:0') == b'')
    case('dlg: control-only string kept', m.text('dlg:0x000300:3') == b'\x0b\x0c')
    al = m.aliases()
    case('dlg: intra-record and cross-record aliases',
         al[img.ptrs[b'X']] == ['dlg:0x000300:1', 'dlg:0x000300:2']
         and al[img.ptrs[b'HELLO']] == ['dlg:0x000200:0', 'dlg:0x000300:4'])
    # The small-int record is itself a lang pattern at +4 (0,1,1,2,2,3,3,4,4), so
    # it yields two rejected candidates - the same shape the shipped image has
    # at 0xCA5F34/0xCA5F38. Both are reported.
    case('dlg: rejected candidates reported with offsets and reasons',
         [r.offset for r in m.rejected] == [0x400, 0x404, 0x500]
         and 'lang 0' in m.rejected[0].reason and 'lang 4' in m.rejected[2].reason
         and m.rejected[2].as_dict()['offset'] == '0x000500')
    case('dlg: unaligned pattern is not a candidate',
         all(r.offset != 0x601 for r in m.rejected))
    case('dlg: scan range recorded', m.scan_range == (0, len(img.rom)))
    sub = gt.scan_dialogue_records(img.rom, 0x280, 0x380)
    case('dlg: bounded scan honours the window', sub.dialogue_records == [0x300])


def test_dialogue_eof():
    img = Image(size=0x1000, pool=0x800)
    ptrs = [img.string(b'A'), img.string(b'B'), img.string(b'C'), img.string(b'D')]
    img.rom[-1] = 0
    img.rom[-3:-1] = b'ZZ'
    last = gt.BUS_BASE + len(img.rom) - 3  # 'ZZ\0' ending on the final byte
    img.record(0x200, ptrs + [last])
    m = gt.scan_dialogue_records(img.rom)
    case('dlg: string ending on the last byte accepted',
         m.dialogue_records == [0x200] and m.text('dlg:0x000200:4') == b'ZZ')
    case('dlg: roundtrip with EOF string identical', gt.roundtrip(img.rom, m) == 10)
    # record that itself straddles EOF is never matched
    img2 = Image(size=0x1000, pool=0x800)
    tail = len(img2.rom) - 36
    img2.rom[tail:tail + 36] = b''.join(u32(i) + u32(gt.BUS_BASE + 0x800) for i in range(4))
    img2.rom[tail + 32:tail + 36] = u32(4)
    m2 = gt.scan_dialogue_records(img2.rom)
    case('dlg: truncated record at EOF neither accepted nor crashes',
         m2.dialogue_records == [] and m2.rejected == [])


# --------------------------------------------------------------------------
# credits table (nullable words)

def credits_image():
    img = Image()
    lay = gt.CreditsLayout(table_off=0x100, lang_stride=0x14, languages=2)  # 5 slots
    en = [img.string(b'ORIGINAL CONTENT'), img.string(b''), img.string(b'A Name'), 0, 0]
    es = [img.string(b'CONTENIDO'), img.string(b''), img.string(b'A Name'),
          img.string(b' '), 0]
    img.words(lay.table_off, en)
    img.words(lay.table_off + lay.lang_stride, es)
    return img, lay


def test_credits_parse():
    img, lay = credits_image()
    m = gt.parse_credits_table(img.rom, lay)
    case('credits: pointers become slots, zeros become null words',
         len(m.by_container('credits')) == 7 and len(m.null_words) == 3)
    case('credits: stable ids for both kinds, language first',
         [s.slot_id for s in m.slots] == ['credits:0:0', 'credits:0:1', 'credits:0:2',
                                         'credits:1:0', 'credits:1:1', 'credits:1:2',
                                         'credits:1:3']
         and [n.slot_id for n in m.null_words] == ['credits:0:3', 'credits:0:4', 'credits:1:4'])
    case('credits: null word owns its exact table bytes',
         m.null_words[0].word_off == 0x100 + 12 and m.null_words[2].word_off == 0x114 + 16)
    case('credits: null vs empty vs space distinguished',
         m.text('credits:0:1') == b'' and m.text('credits:1:3') == b' '
         and not any(s.slot_id == 'credits:0:3' for s in m.slots))
    case('credits: active/null indices per language',
         gt.credits_active_indices(m, 0) == ([0, 1, 2], [3, 4])
         and gt.credits_active_indices(m, 1) == ([0, 1, 2, 3], [4]))
    case('credits: names are ordinary text and alias across languages',
         m.text('credits:0:2') == b'A Name'
         and m.aliases()[img.ptrs[b'A Name']] == ['credits:0:2', 'credits:1:2'])
    c = m.counts()
    case('credits: counts', c['credits_slots'] == 7 and c['credits_null_words'] == 3
         and c['credits_slots_per_language'] == 5)
    # 7 slot words + 3 null words + 5 distinct strings
    case('credits: identity roundtrip incl. null words', gt.roundtrip(img.rom, m) == 7 + 3 + 5)


def test_credits_refusals():
    img, lay = credits_image()
    case('credits: menu parser refuses a NULL word',
         raises(gt.GtaTextError, gt.parse_menu_table, img.rom,
                gt.MenuLayout(0x100, 0x14, 2)))
    case('credits: credits parser needs CreditsLayout',
         raises(gt.GtaTextError, gt.parse_credits_table, img.rom, gt.MenuLayout(0x100, 0x14, 2)))
    bad = bytearray(img.rom)
    bad[0x108:0x10C] = u32(0x02000000)
    case('credits: dangling non-ROM pointer refused',
         raises(gt.GtaTextError, gt.parse_credits_table, bad, lay))
    bad = bytearray(img.rom)
    bad[0x108:0x10C] = u32(gt.BUS_BASE + len(bad))
    case('credits: pointer past EOF refused',
         raises(gt.GtaTextError, gt.parse_credits_table, bad, lay))
    bad = bytearray(img.rom)
    bad[-4:] = b'ABCD'
    bad[0x108:0x10C] = u32(gt.BUS_BASE + len(bad) - 4)
    case('credits: unterminated string refused',
         raises(gt.GtaTextError, gt.parse_credits_table, bad, lay))
    case('credits: table past image refused',
         raises(gt.GtaTextError, gt.parse_credits_table, img.rom,
                gt.CreditsLayout(len(img.rom) - 16, 0x14, 1)))
    case('credits: unaligned table refused',
         raises(gt.GtaTextError, gt.parse_credits_table, img.rom,
                gt.CreditsLayout(0x102, 0x14, 1)))
    # count: a layout with more languages than the image has data for must
    # either parse the trailing zero words as nulls or refuse - never invent
    m = gt.parse_credits_table(img.rom, gt.CreditsLayout(0x100, 0x14, 3))
    case('credits: extra all-zero language parses as 5 null words, no slots',
         gt.credits_active_indices(m, 2) == ([], [0, 1, 2, 3, 4]))
    # repack refusals
    m = gt.parse_credits_table(img.rom, lay)
    m.null_words[0].word_off = 0x100  # collides with credits:0:0
    case('credits repack: null word sharing a slot word refused',
         raises(gt.GtaTextError, m.spans))
    m = gt.parse_credits_table(img.rom, lay)
    m.null_words[0].word_off = len(img.rom)
    case('credits repack: null word outside image refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_credits_table(img.rom, lay)
    m.null_words[0].word_off = 0x10D
    case('credits repack: unaligned null word refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_credits_table(img.rom, lay)
    n = m.null_words.pop(0)
    m.slots.append(gt.Slot(n.slot_id, 'credits', 0, 3, n.word_off, img.ptrs[b''],
                           img.ptrs[b''] - gt.BUS_BASE))
    case('credits repack: promoting a null to a pointer no longer roundtrips',
         raises(gt.GtaTextError, gt.roundtrip, img.rom, m))
    m = gt.parse_credits_table(img.rom, lay)
    s = m.slots.pop(1)  # credits:0:1 (empty string)
    m.null_words.append(gt.NullWord(s.slot_id, 'credits', 0, 1, s.word_off))
    case('credits repack: demoting an empty string to null no longer roundtrips',
         raises(gt.GtaTextError, gt.roundtrip, img.rom, m))


# --------------------------------------------------------------------------
# dialogue directory (production path)

def directory_image():
    img = Image(size=0x4000, pool=0x2000)
    a = [img.string(b'HELLO'), img.string(b'HOLA'), img.string(b'SALUT'),
         img.string(b'CIAO'), img.string(b'HALLO')]
    b = [img.string(b'')] + [img.string(b'X')] * 4
    img.record(0x800, a)
    img.record(0x900, b)
    # a well-formed record the directory does not name
    img.record(0xA00, [img.string(b'ORPHAN')] * 5)
    lay = img.directory(0x100, 0x400, [(b'text_a', 5, 0x800), (b'text_b', 5, 0x900)])
    return img, lay


def test_directory_parse():
    img, lay = directory_image()
    m = gt.parse_dialogue_directory(img.rom, lay)
    case('dir: two descriptors in index order',
         [d.index for d in m.descriptors] == [0, 1]
         and [d.row_off for d in m.descriptors] == [0x400, 0x40C])
    case('dir: labels retained as metadata, not slots',
         [d.label for d in m.descriptors] == [b'text_a', b'text_b']
         and img.ptrs[b'text_a'] in m.strings
         and not any(s.ptr == img.ptrs[b'text_a'] for s in m.slots))
    case('dir: records keyed by pairs offset with the scan-compatible ids',
         m.dialogue_records == [0x800, 0x900]
         and m.slot('dlg:0x000900:0').word_off == 0x904
         and m.text('dlg:0x000900:0') == b'' and m.text('dlg:0x000800:2') == b'SALUT')
    case('dir: orphan record not in the directory is not parsed',
         0xA00 not in m.dialogue_records)
    cc = gt.cross_check_dialogue(img.rom, m)
    case('dir: cross-check exposes the scan-only orphan and no directory-only',
         cc['both'] == 2 and cc['scan_only'] == [0xA00] and cc['directory_only'] == [])
    case('dir: counts report descriptors', m.counts()['dialogue_descriptors'] == 2)
    n = gt.roundtrip(img.rom, m)
    # 10 slot words + 9 strings (7 distinct dialogue + 2 labels) + count + ptr
    # + 2 rows + 10 lang words; ORPHAN is not in the model
    case('dir: directory + records + strings roundtrip identical',
         n == 10 + 9 + 2 + 2 + 10 and len(m.strings) == 9)
    owners = set(sp.owner for sp in m.spans())
    case('dir: spans cover root, rows and lang words',
         {'dlgdir:count', 'dlgdir:descriptors', 'dlgdir:row:1', 'dlg:0x000800:4:lang'} <= owners)


def test_directory_refusals():
    def broken(mutate):
        img, lay = directory_image()
        mutate(img, lay)
        return raises(gt.GtaTextError, gt.parse_dialogue_directory, img.rom, lay)

    case('dir: zero count refused', broken(lambda i, l: i.words(0x100, [0])))
    case('dir: count past image refused', broken(lambda i, l: i.words(0x100, [0x10000])))
    case('dir: count 3 walking into zero row refused (pair_count 0)',
         broken(lambda i, l: i.words(0x100, [3])))
    case('dir: descriptors pointer outside image refused',
         broken(lambda i, l: i.words(0x118, [gt.BUS_BASE + len(i.rom)])))
    case('dir: descriptors pointer unaligned refused',
         broken(lambda i, l: i.words(0x118, [gt.BUS_BASE + 0x402])))
    case('dir: root outside image refused',
         raises(gt.GtaTextError, gt.parse_dialogue_directory, directory_image()[0].rom,
                gt.DialogueLayout(root_off=0x3FF0)))
    case('dir: row pair_count != layout refused',
         broken(lambda i, l: i.words(0x404, [4])))
    case('dir: label pointer outside image refused',
         broken(lambda i, l: i.words(0x400, [0x02000000])))
    case('dir: pairs pointer outside image refused',
         broken(lambda i, l: i.words(0x408, [gt.BUS_BASE + len(i.rom) - 4])))
    case('dir: duplicate pairs block across rows refused',
         broken(lambda i, l: i.words(0x414, [gt.BUS_BASE + 0x800])))
    case('dir: pairs blocks overlapping each other refused',
         broken(lambda i, l: (i.record(0x810, [i.string(b'Q')] * 5),
                              i.words(0x414, [gt.BUS_BASE + 0x810]))))
    case('dir: pairs block overlapping the directory refused (cycle)',
         broken(lambda i, l: i.words(0x408, [gt.BUS_BASE + 0x400])))
    case('dir: pairs block lang out of order refused',
         broken(lambda i, l: i.words(0x910, [7])))
    case('dir: pairs string pointer bad refused',
         broken(lambda i, l: i.words(0x914, [0])))
    case('dir: pairs block truncated by EOF refused',
         broken(lambda i, l: (i.record(len(i.rom) - 32, [i.ptrs[b'X']] * 4),
                              i.words(0x414, [gt.BUS_BASE + len(i.rom) - 32]))))


def test_directory_repack_refusals():
    img, lay = directory_image()
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.descriptors[1].pairs_off = 0x800
    case('dir repack: repeated pairs block refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.descriptors[1].label = b'renamed'
    case('dir repack: label disagreeing with payload refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.descriptors.pop()
    case('dir repack: dropped descriptor changes the count word and no longer roundtrips',
         raises(gt.GtaTextError, gt.roundtrip, img.rom, m))
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.descriptors[1].pair_count = 4
    case('dir repack: pair count off layout refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.slots = [s for s in m.slots if s.slot_id != 'dlg:0x000900:2']
    case('dir repack: descriptor whose slot is missing refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    m.descriptors[0], m.descriptors[1] = m.descriptors[1], m.descriptors[0]
    case('dir repack: reordered descriptors refused', raises(gt.GtaTextError, m.spans))
    m = gt.TextModel(len(img.rom))
    m.dialogue_layout = lay
    case('dir repack: layout with zero descriptors refused', raises(gt.GtaTextError, m.spans))


# --------------------------------------------------------------------------
# sibling arrays (metadata census)

def sibling_image():
    """Directory image plus arrays 1 (stride 16, 2 recs) and 5 (stride 8, 1 rec)."""
    img, lay = directory_image()
    # array 1 at 0x600: label ptr + 12 opaque bytes
    img.words(0x600, [img.string(b'object0')])
    img.rom[0x604:0x610] = b'\x11' * 12
    img.words(0x610, [img.string(b'genericcar0')])
    img.rom[0x614:0x620] = bytes(range(12))
    img.words(0x100 + 4, [2])
    img.words(0x118 + 4, [gt.BUS_BASE + 0x600])
    # array 5 at 0x700
    img.words(0x700, [img.string(b'gta_script_island1'), 0x08000000])
    img.words(0x100 + 20, [1])
    img.words(0x118 + 20, [gt.BUS_BASE + 0x700])
    sibs = (gt.SiblingLayout(1, 16), gt.SiblingLayout(5, 8))
    return img, lay, sibs


def test_sibling_parse():
    img, lay, sibs = sibling_image()
    m = gt.parse_dialogue_directory(img.rom, lay)
    gt.parse_sibling_directories(img.rom, lay, sibs, model=m)
    a1, a5 = m.siblings[1], m.siblings[5]
    case('sib: counts, spans and strides from the root',
         (a1.count, a1.array_off, a1.end) == (2, 0x600, 0x620)
         and (a5.count, a5.array_off, a5.end) == (1, 0x700, 0x708))
    case('sib: labels read, bodies verbatim and opaque',
         [r.label for r in a1.records] == [b'object0', b'genericcar0']
         and a1.records[0].body == b'\x11' * 12 and a1.records[1].body == bytes(range(12))
         and a5.records[0].body == u32(0x08000000))
    case('sib: array digest matches the source bytes',
         a1.sha256 == hashlib.sha256(bytes(img.rom[0x600:0x620])).hexdigest())
    case('sib: label pointers exposed, excluded from slots',
         m.label_ptrs() == {img.ptrs[b'text_a'], img.ptrs[b'text_b'], img.ptrs[b'object0'],
                            img.ptrs[b'genericcar0'], img.ptrs[b'gta_script_island1']}
         and not any(s.ptr in m.label_ptrs() for s in m.slots))
    c = m.counts()
    case('sib: counts reported',
         c['sibling_arrays'] == 2 and c['sibling_records'] == 3 and c['label_pointers'] == 5)
    # 10 slots + 12 strings (7 dlg + 2 dir labels + 3 sib labels) + 2 root words for
    # array 0 + 2 rows + 10 lang words + 4 root words for arrays 1,5 + 3 records
    case('sib: identity roundtrip including root words and record bodies',
         gt.roundtrip(img.rom, m) == 10 + 12 + 2 + 2 + 10 + 4 + 3)
    owners = set(sp.owner for sp in m.spans())
    case('sib: span owners name root words and records',
         {'root:count:1', 'root:ptr:5', 'sib:1:1', 'sib:5:0'} <= owners)
    alone = gt.parse_sibling_directories(img.rom, lay, sibs)
    case('sib: parse without the dialogue directory also roundtrips',
         gt.roundtrip(img.rom, alone) == 3 + 4 + 3)


def test_sibling_refusals():
    def broken(mutate, sibs=None, with_dir=True):
        img, lay, default = sibling_image()
        mutate(img)
        m = gt.parse_dialogue_directory(img.rom, lay) if with_dir else None
        return raises(gt.GtaTextError, gt.parse_sibling_directories, img.rom, lay,
                      sibs or default, m)

    case('sib: zero count refused', broken(lambda i: i.words(0x104, [0])))
    case('sib: count past image refused', broken(lambda i: i.words(0x104, [0x1000])))
    case('sib: array pointer outside image refused',
         broken(lambda i: i.words(0x11C, [gt.BUS_BASE + len(i.rom)])))
    case('sib: array pointer unaligned refused',
         broken(lambda i: i.words(0x11C, [gt.BUS_BASE + 0x602])))
    case('sib: label pointer outside image refused',
         broken(lambda i: i.words(0x610, [0x03000000])))
    case('sib: label without NUL refused',
         broken(lambda i: (i.rom.__setitem__(slice(0x3F00, 0x4000), b'A' * 0x100),
                           i.words(0x610, [gt.BUS_BASE + 0x3F00]))))
    case('sib: duplicate label within one array refused',
         broken(lambda i: i.words(0x610, [i.ptrs[b'object0']])))
    case('sib: overlap with dialogue directory rows refused',
         broken(lambda i: i.words(0x11C, [gt.BUS_BASE + 0x400])))
    case('sib: overlap with the root refused',
         broken(lambda i: i.words(0x11C, [gt.BUS_BASE + 0x110])))
    case('sib: overlap between two sibling arrays refused',
         broken(lambda i: i.words(0x12C, [gt.BUS_BASE + 0x610])))
    case('sib: index 0 or 6 refused',
         broken(lambda i: None, sibs=(gt.SiblingLayout(0, 12),))
         and broken(lambda i: None, sibs=(gt.SiblingLayout(6, 8),)))
    case('sib: same index twice refused',
         broken(lambda i: None, sibs=(gt.SiblingLayout(1, 16), gt.SiblingLayout(1, 16))))
    case('sib: bad stride refused', raises(gt.GtaTextError, gt.SiblingLayout, 1, 6))
    img, lay, sibs = sibling_image()
    m = gt.parse_dialogue_directory(img.rom, lay)
    gt.parse_sibling_directories(img.rom, lay, sibs, model=m)
    m.siblings[1].records[0].body = b'\x22' * 12
    case('sib repack: edited body no longer roundtrips',
         raises(gt.GtaTextError, gt.roundtrip, img.rom, m))
    m.siblings[1].records[0].body = b'\x11' * 11
    case('sib repack: body of wrong length refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    gt.parse_sibling_directories(img.rom, lay, sibs, model=m)
    m.siblings[1].records.pop()
    case('sib repack: count/record mismatch refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_dialogue_directory(img.rom, lay)
    gt.parse_sibling_directories(img.rom, lay, sibs, model=m)
    m.siblings[1].records[1].label = b'other'
    case('sib repack: label disagreeing with payload refused', raises(gt.GtaTextError, m.spans))


# --------------------------------------------------------------------------
# roundtrip and repack validation

def test_roundtrip():
    img, layout = menu_image()
    m = gt.parse_menu_table(img.rom, layout)
    dimg, _, _ = dialogue_image()
    dm = gt.scan_dialogue_records(dimg.rom)
    case('roundtrip: menu spans reproduce the source', gt.roundtrip(img.rom, m) == 8 + 6)
    case('roundtrip: dialogue spans reproduce the source',
         gt.roundtrip(dimg.rom, dm) == 10 + 8)
    rebuilt = gt.apply_spans(dimg.rom, dm.spans())
    case('roundtrip: apply_spans is byte identical', rebuilt == bytes(dimg.rom))
    case('roundtrip: source not mutated by parse or rebuild',
         hashlib.sha256(dimg.rom).hexdigest()
         == hashlib.sha256(dialogue_image()[0].rom).hexdigest())
    # combined model, both containers on one image
    both = Image()
    lay = gt.MenuLayout(0x100, 8, 1)
    both.words(0x100, [both.string(b'MENU'), both.string(b'SHARED')])
    both.record(0x200, [both.string(b'SHARED')] * 5)
    cm = gt.parse_menu_table(both.rom, lay)
    gt.scan_dialogue_records(both.rom, model=cm)
    case('roundtrip: combined containers identical',
         gt.roundtrip(both.rom, cm) == 2 + 5 + 2
         and cm.aliases()[both.ptrs[b'SHARED']][0] == 'menu:0:1'
         and len(cm.aliases()[both.ptrs[b'SHARED']]) == 6)


def test_repack_refusals():
    img, layout = menu_image()
    m = gt.parse_menu_table(img.rom, layout)
    # payload inconsistent with an aliased pointer cannot exist: keyed by ptr
    m.strings[img.ptrs[b'A']] = b'ABCD'  # 'A\0' + pad is 4 bytes; 5 hit the next string
    case('repack: payload overlap refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.strings[img.ptrs[b'A']] = b'A\0B'
    case('repack: embedded NUL refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.slot('menu:0:0').ptr = 0x09000000
    case('repack: pointer outside image refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.slot('menu:0:0').ptr = gt.BUS_BASE + 0x3000
    case('repack: pointer without payload refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.slot('menu:0:0').word_off = len(img.rom) - 2
    case('repack: table word past image refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.slot('menu:0:0').word_off = 0x101
    case('repack: unaligned table word refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    p = gt.BUS_BASE + len(img.rom) - 2
    m.strings[p] = b'XY'
    m.slot('menu:0:0').ptr = p
    case('repack: payload truncated by EOF refused', raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.strings[img.ptrs[b'ENGLISH']] = b'FRANCAIS'  # longer, into 'ESPA\xd1OL'? no: next is ''
    # 'ENGLISH\0' occupies 8 bytes; 'FRANCAIS\0' needs 9 -> collides with the next span
    case('repack: modified payload that grows into a neighbour refused',
         raises(gt.GtaTextError, m.spans))
    m = gt.parse_menu_table(img.rom, layout)
    m.strings[img.ptrs[b'ENGLISH']] = b'ANGLAIS'  # same length: a legal edit
    out = gt.apply_spans(img.rom, m.spans())
    case('repack: same-length edit lands and roundtrip then differs',
         out[img.ptrs[b'ENGLISH'] - gt.BUS_BASE:][:8] == b'ANGLAIS\0'
         and raises(gt.GtaTextError, gt.roundtrip, img.rom, m))
    # an existing pointer whose bytes are re-read differently is a bad image
    two = Image()
    lay = gt.MenuLayout(0x100, 4, 1)
    two.words(0x100, [two.string(b'AB')])
    two.record(0x200, [two.string(b'AB')] * 5)
    case('repack: model built from a consistent image is consistent',
         gt.roundtrip(two.rom, gt.scan_dialogue_records(
             two.rom, model=gt.parse_menu_table(two.rom, lay))) == 1 + 5 + 1)


# --------------------------------------------------------------------------
# source binding

def test_source_binding():
    rom = bytearray(gt.SOURCE_SIZE)
    case('source: wrong size refused', raises(gt.GtaTextError, gt.check_source, b'\0' * 16))
    case('source: wrong header refused', raises(gt.GtaTextError, gt.check_source, rom, False))
    rom[0xA0:0xAC] = gt.SOURCE_TITLE
    rom[0xAC:0xB0] = gt.SOURCE_CODE
    rom[0xB0:0xB2] = gt.SOURCE_MAKER
    case('source: right header, wrong hash refused',
         raises(gt.GtaTextError, gt.check_source, rom, True))
    case('source: header-only check passes with matching header',
         gt.check_source(rom, require_hash=False) is None)
    # a 32 MiB image is never a source, even with the right header and even without hash
    big = bytearray(2 * gt.SOURCE_SIZE)
    big[0xA0:0xB2] = rom[0xA0:0xB2]
    case('source: 32 MiB image refused as source (hash optional or not)',
         raises(gt.GtaTextError, gt.check_source, big, False)
         and raises(gt.GtaTextError, gt.check_source, big, True)
         and raises(gt.GtaTextError, gt.parse_gta_advance, big, False))
    case('source: OUTPUT_SIZES declares 16 and 32 MiB inside the cart window',
         gt.OUTPUT_SIZES == (gt.SOURCE_SIZE, 2 * gt.SOURCE_SIZE)
         and 2 * gt.SOURCE_SIZE <= gt.ROM_WINDOW)


def output_image(size):
    """Header-correct image of `size` with the measured tables minimally populated.

    Menu/credits tables are filled with pointers to one string each; the
    dialogue root declares one descriptor whose five pairs share a string;
    the five sibling arrays hold one record each. All strings sit in a pool
    that the caller may relocate into the 0x09 window.
    """
    img = Image(size=size, pool=0xF00000)
    img.rom[0xA0:0xAC] = gt.SOURCE_TITLE
    img.rom[0xAC:0xB0] = gt.SOURCE_CODE
    img.rom[0xB0:0xB2] = gt.SOURCE_MAKER
    s = img.string(b'menu')
    lay = gt.GTA_ADVANCE_MENU
    img.words(lay.table_off, [s] * (lay.size // 4))
    lay = gt.GTA_ADVANCE_CREDITS
    img.words(lay.table_off, [s] * (lay.size // 4))
    d = gt.GTA_ADVANCE_DIALOGUE
    img.record(0xD00000, [img.string(b'line')] * 5)
    img.words(d.root_off + d.count_at, [1])
    img.words(d.root_off + d.descriptors_at, [gt.BUS_BASE + 0xD00100])
    img.words(0xD00100, [img.string(b'label'), 5, gt.BUS_BASE + 0xD00000])
    base = 0xD01000
    for sl in gt.GTA_ADVANCE_SIBLINGS:
        img.words(d.root_off + d.count_at + 4 * sl.index, [1])
        img.words(d.root_off + d.descriptors_at + 4 * sl.index, [gt.BUS_BASE + base])
        img.words(base, [img.string(b'sib%d' % sl.index)])
        base += sl.stride
    return img


def test_output_readback():
    small = output_image(gt.SOURCE_SIZE)
    m = gt.parse_gta_advance_output(small.rom, gt.SOURCE_SIZE)
    case('output: 16 MiB output readback parses without hash',
         len(m.slots) == 3090 + 855 + 5 and m.text('menu:0:0') == b'menu')
    case('output: 16 MiB output is not accepted as 32 MiB',
         raises(gt.GtaTextError, gt.parse_gta_advance_output, small.rom, 2 * gt.SOURCE_SIZE))
    case('output: undeclared size refused',
         raises(gt.GtaTextError, gt.check_output, small.rom, gt.SOURCE_SIZE + 4)
         and raises(gt.GtaTextError, gt.check_output, small.rom, gt.ROM_WINDOW))
    big = output_image(2 * gt.SOURCE_SIZE)
    # move menu slot 62 (EN) to a string in the appended window at bus 0x09000010
    off = gt.SOURCE_SIZE + 0x10
    big.rom[off:off + 5] = b'appd\0'
    big.words(gt.GTA_ADVANCE_MENU.word_off(0, 62), [gt.BUS_BASE + off])
    m = gt.parse_gta_advance_output(big.rom, 2 * gt.SOURCE_SIZE)
    case('output: 32 MiB output accepts a 0x09 window pointer and reads it back',
         m.slot('menu:0:62').ptr == 0x09000010 and m.text('menu:0:62') == b'appd'
         and m.slot('menu:0:62').string_off == off and m.text('menu:0:63') == b'menu')
    case('output: 32 MiB output refused when declared 16 MiB',
         raises(gt.GtaTextError, gt.parse_gta_advance_output, big.rom, gt.SOURCE_SIZE))
    case('output: 32 MiB output is still not a source',
         raises(gt.GtaTextError, gt.check_source, big.rom, False))
    wrong = bytearray(big.rom)
    wrong[0xAC:0xB0] = b'XXXX'
    case('output: wrong header refused at either size',
         raises(gt.GtaTextError, gt.parse_gta_advance_output, wrong, 2 * gt.SOURCE_SIZE)
         and raises(gt.GtaTextError, gt.check_output, wrong[:gt.SOURCE_SIZE], gt.SOURCE_SIZE))
    case('output: wrong length (off by one) refused',
         raises(gt.GtaTextError, gt.check_output, big.rom[:-1], 2 * gt.SOURCE_SIZE)
         and raises(gt.GtaTextError, gt.check_output, big.rom + b'\0', 2 * gt.SOURCE_SIZE))
    # a pointer past 0x0A000000 or into a 16 MiB image's phantom 0x09 window is refused
    for size, img, ptr in ((2 * gt.SOURCE_SIZE, output_image(2 * gt.SOURCE_SIZE), 0x0A000000),
                           (gt.SOURCE_SIZE, output_image(gt.SOURCE_SIZE), 0x09000010)):
        img.words(gt.GTA_ADVANCE_MENU.word_off(0, 62), [ptr])
        case('output: pointer 0x%08X outside a %d MiB image refused' % (ptr, size >> 20),
             raises(gt.GtaTextError, gt.parse_gta_advance_output, img.rom, size))
    case('output: rom_off bounds by image length inside the 32 MiB window',
         gt.rom_off(0x09000010, 2 * gt.SOURCE_SIZE) == gt.SOURCE_SIZE + 0x10
         and gt.rom_off(0x09000010, gt.SOURCE_SIZE) is None
         and gt.rom_off(0x0A000000, 2 * gt.SOURCE_SIZE) is None
         and gt.ROM_WINDOW == 0x02000000)


def test_corpus():
    if not os.path.exists(CORPUS):
        skip('corpus: measured source parses', 'no pristine image on this host')
        return
    with open(CORPUS, 'rb') as fh:
        rom = fh.read()
    if hashlib.sha256(rom).hexdigest() != gt.SOURCE_SHA256:
        skip('corpus: measured source parses', 'image is not the measured revision')
        return
    m = gt.parse_gta_advance(rom)
    c = m.counts()
    case('corpus: 5 x 618 menu slots, every pointer valid',
         c['menu_slots'] == 3090 and c['menu_slots_per_language'] == 618)
    case('corpus: first menu slot is ENGLISH at 0x087C9650',
         m.slot('menu:0:0').ptr == 0x087C9650 and m.text('menu:0:0') == b'ENGLISH')
    case('corpus: menu keeps empty and newline-bearing slots',
         c['empty_slots'] > 0 and c['control_bearing_strings'] > 0)
    case('corpus: 1156 dialogue records, more than the 739 printable-boundary scan',
         c['dialogue_records'] == 1156 and c['dialogue_slots'] == 5780)
    case('corpus: runtime-proven record 0xCBFB68 -> 0x083549E8',
         0xCBFB68 in m.dialogue_records
         and m.slot('dlg:0xCBFB68:0').ptr == 0x083549E8
         and m.text('dlg:0xCBFB68:0').startswith(b'THIS IS OUR BIG CHANCE'))
    # dialogue-selector-events.json: r0=0x08CBFB90 (record), r4=0 (lang EN),
    # read at bus 0x08CBFB94 returned 0x08354BE0 - the record right after 0xCBFB68.
    case('corpus: runtime trace word 0xCBFB94 is dlg:0xCBFB90 lang 0 holding 0x08354BE0',
         0xCBFB90 in m.dialogue_records
         and m.slot('dlg:0xCBFB90:0').word_off == 0xCBFB94
         and m.slot('dlg:0xCBFB90:0').ptr == 0x08354BE0)
    case('corpus: first and last records match the survey',
         m.dialogue_records[0] == 0xCABF84 and m.dialogue_records[-1] == 0xD1A16C
         and m.text('dlg:0xCABF84:0') == b'MISSION SUCCESS')
    case('corpus: directory root 0xD49850 count 1156, rows at 0xD1B1AC..0xD1E7DC',
         len(m.descriptors) == 1156 and m.descriptors[0].row_off == 0xD1B1AC
         and m.descriptors[-1].row_off + 12 == 0xD1E7DC
         and all(d.pair_count == 5 for d in m.descriptors))
    case('corpus: first rows are the survey rows with labels retained as metadata',
         m.descriptors[0].name_ptr == 0x083D2EC8 and m.descriptors[0].pairs_ptr == 0x08CABF84
         and m.descriptors[0].label == b'text_mis_succ'
         and m.descriptors[1].pairs_ptr == 0x08CABFAC
         and m.descriptors[1].label == b'text_mis_fail'
         and not any(s.ptr == 0x083D2EC8 for s in m.slots))
    case('corpus: labels unique, pairs blocks unique',
         len(set(d.label for d in m.descriptors)) == 1156
         and len(set(d.pairs_off for d in m.descriptors)) == 1156)
    cc = gt.cross_check_dialogue(rom, m)
    case('corpus: directory and diagnostic scan agree exactly, 21 scan rejects reported',
         cc['both'] == 1156 and cc['directory_only'] == [] and cc['scan_only'] == []
         and len(cc['scan_rejected']) == 21
         and all('outside the image' in r['reason'] for r in cc['scan_rejected']))
    case('corpus: no dialogue control bytes, menu has LF/CR only',
         all(not any(b < 0x20 for b in m.text(s.slot_id)) for s in m.by_container('dialogue'))
         and set(b for s in m.by_container('menu') for b in m.text(s.slot_id) if b < 0x20)
         == {0x0A, 0x0D})
    sib = m.siblings
    case('corpus: five sibling arrays with measured counts, strides and spans',
         [(i, a.count, a.layout.stride, a.array_off) for i, a in sorted(sib.items())]
         == [(1, 1505, 64, 0xD1E7DC), (2, 228, 28, 0xD47F30), (3, 1037, 36, 0xD3601C),
             (4, 1130, 32, 0xD3F1F0), (5, 3, 16, 0xD49820)]
         and sib[5].end == 0xD49850)
    case('corpus: six arrays tile 0xD1B1AC..0xD49850 without gaps',
         sorted([(0xD1B1AC, 0xD1E7DC)] + [(a.array_off, a.end) for a in sib.values()])
         == [(0xD1B1AC, 0xD1E7DC), (0xD1E7DC, 0xD3601C), (0xD3601C, 0xD3F1F0),
             (0xD3F1F0, 0xD47F30), (0xD47F30, 0xD49820), (0xD49820, 0xD49850)])
    case('corpus: sibling labels sampled as metadata',
         sib[5].records[0].label == b'gta_script_island1'
         and b'dummy_start' in set(r.label for r in sib[2].records)
         and b'playerstart' in set(r.label for r in sib[3].records)
         and b'e_mafia' in set(r.label for r in sib[4].records))
    lp = m.label_ptrs()
    case('corpus: 5059 label pointers, none a translation slot',
         len(lp) == 1156 + 3903 and not any(s.ptr in lp for s in m.slots)
         and min(lp) == 0x083CEB88 and max(lp) == 0x083E2C40)
    case('corpus: sibling bodies kept verbatim',
         all(bytes(rom[r.record_off + 4:r.record_off + a.layout.stride]) == r.body
             for a in sib.values() for r in a.records))
    cr = m.by_container('credits')
    case('corpus: credits 171 x 5 words = 835 slots + 20 null words',
         m.credits_layout.slots_per_language == 171 and len(cr) == 835
         and len(m.null_words) == 20 and len(cr) + len(m.null_words) == 855)
    case('corpus: credits per-language active/null indices match the disasm loop',
         [gt.credits_active_indices(m, l) for l in range(5)] == [
             (list(range(164)), list(range(164, 171))),
             (list(range(168)), [168, 169, 170]),
             (list(range(170)), [170]),
             (list(range(169)), [169, 170]),
             (list(range(164)), list(range(164, 171)))])
    case('corpus: credits slot 170 is the terminator in every language',
         all(n.index == 170 for n in m.null_words if n.index == 170)
         and sum(1 for n in m.null_words if n.index == 170) == 5)
    case('corpus: credits first EN slot ORIGINAL CONTENT, names kept unfiltered',
         m.text('credits:0:0') == b'ORIGINAL CONTENT'
         and m.text('credits:0:2') == b'Rockstar North'
         and m.slot('credits:0:0').word_off == 0xC997CC
         and m.slot('credits:1:0').word_off == 0xC997CC + 684)
    case('corpus: credits empty strings (7 per language) are slots, not nulls',
         all(sum(1 for s in cr if s.lang == l and m.text(s.slot_id) == b' ') >= 1
             for l in range(5))
         and all(sum(1 for s in cr if s.lang == l and m.text(s.slot_id) == b'') == 7
                 for l in range(5)))
    case('corpus: credits table 0xC997CC..0xC9A528 does not touch label pointers',
         not any(s.ptr in m.label_ptrs() for s in cr))
    # slots + null words + strings + root count/ptr for 6 arrays + 1156 rows
    # + 5780 lang words + 3903 sibling records
    case('corpus: menu + credits + directory + siblings + strings roundtrip byte identical',
         gt.roundtrip(rom, m) == len(m.slots) + len(m.null_words) + len(m.strings)
         + 12 + 1156 + 5780 + 3903)
    case('corpus: parse did not mutate the source',
         hashlib.sha256(rom).hexdigest() == gt.SOURCE_SHA256)


def main():
    for fn in (test_menu_parse, test_menu_refusals, test_credits_parse, test_credits_refusals,
               test_dialogue_scan, test_dialogue_eof,
               test_directory_parse, test_directory_refusals, test_directory_repack_refusals,
               test_sibling_parse, test_sibling_refusals,
               test_roundtrip, test_repack_refusals, test_source_binding, test_output_readback,
               test_corpus):
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
