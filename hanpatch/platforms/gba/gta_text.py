"""GTA Advance (GBA, `BGTE`) - the two text containers the code is known to read.

Both containers are plain tables of 32-bit GBA bus pointers (`0x08000000 +
ROM file offset`) to NUL-terminated 8-bit strings. Nothing is compressed and
nothing is indexed by a header; the layouts below are *measured*, taken from
the disassembly and a runtime trace, not inferred from the bytes.

Menu table (`work/menu-table.asm`, lookup at `0x0805E330`)::

    ldr r3, =0x08EC4324      ; table base
    lsls r0, r0, #2          ; index * 4
    ldr r2, [language]
    ldr r1, =0x9A8
    muls r1, r2              ; language * 0x9A8
    ldr r0, [r0 + r1 + r3]   ; -> string pointer

so the table is `languages` blocks of `0x9A8 / 4 = 618` pointer words, one
block per language, English first. Every word is read as a pointer; there is
no sentinel, no count and no minimum string length. Empty strings (pointer to a
lone NUL) and strings carrying `\\n` / `\\r` are real entries.

Credits table (`work/credits-text.asm`, `0x080071FA`): `0x08C997CC + language *
171*4 + index*4`, 171 words per language, English first, a zero word is
skipped by the drawing loop. See `CreditsLayout`.

Dialogue directory (`work/dialogue-consumer.asm`, `0x08063502..0x0806350C`,
selector `0x08063544`, string load `0x0806356A ldr r0,[r0,#4]`)::

    root  0xD49850:  u32 count[6]         ; [0] = 0x484 = 1156 dialogue rows
          +0x18:     u32 array_ptr[6]     ; [0] -> 0x08D1B1AC

    Arrays 1..5 are sibling directories of fixed stride 64/28/36/32/16 whose
    records start with a label pointer; see `SiblingLayout`. The six arrays
    tile 0xD1B1AC..0xD49850 with no gaps.
    descriptor row, 12 bytes, `count` of them:
                     u32 name_ptr         ; -> NUL string, a script label
                     u32 pair_count       ; 5
                     u32 pairs_ptr        ; -> { u32 lang, u32 ptr } x pair_count

The consumer takes `root+0x18`, indexes by `12 * index`, reads `pair_count`
at `+4` and `pairs_ptr` at `+8`; the selector then walks the pairs comparing
`lang` and loads the string pointer at `+4`. That directory is the
production denominator for dialogue: `parse_dialogue_directory` follows it
strictly, refusing a bad count, a row outside the image, a duplicated or
overlapping pairs block, a label without a NUL, or a pair whose lang is out
of order. Labels (`text_mis_succ` ...) are retained as metadata: they are
script identifiers, not text the player sees.

`scan_dialogue_records` is the earlier *diagnostic* enumerator: it finds the
five-lang byte pattern anywhere in the image and validates pointers, and
reports the candidates it rejects. It exists to cross-check the directory
(`cross_check_dialogue`) - records the directory has but the scan misses, or
the scan has but the directory does not - and it makes no completeness claim
of its own.

Language ids as observed in the target text: 0=EN 1=ES 2=FR 3=IT 4=DE.

Scope
-----
This module owns exactly those two containers. It does not claim that they
hold all the text the game displays, it does not know the renderer, and it
does not translate. Parsing produces a `TextModel` whose `spans()` rebuild the
declared table words and string bytes; `roundtrip()` proves that rebuilding
an unmodified model reproduces the source bytes exactly. Editing the model is
for a later adapter; the validation in `spans()` (pointer window, overlap,
payload consistency, truncation) is what that adapter will lean on.

Run as a module for counts only - no corpus is written::

    python3 -m hanpatch.platforms.gba.gta_text /path/to/rom.gba [--json] [--scan]
"""

import hashlib
import json
import re
import struct
import sys

BUS_BASE = 0x08000000
ROM_WINDOW = 0x02000000  # 32 MiB GBA cart window

#: The revision every offset in this module was measured on.
SOURCE_SHA256 = '215c574d5afbda0aadbf89dc76b765cfaaeb35953eab63f7687d8bfe8a8e0f4d'
SOURCE_SIZE = 16 * 1024 * 1024
#: Images a *builder output* may be read back as: the original size, or the
#: original followed by one appended 16 MiB suffix filling the cart window.
#: Source acceptance (`check_source`) never consults this; it stays 16 MiB + hash.
OUTPUT_SIZES = (SOURCE_SIZE, 2 * SOURCE_SIZE)
SOURCE_TITLE = b'GTA\0\0\0\0\0\0\0\0\0'
SOURCE_CODE = b'BGTE'
SOURCE_MAKER = b'7S'

LANGUAGES = 5
LANGUAGE_NAMES = ('EN', 'ES', 'FR', 'IT', 'DE')

#: Longest string this reader will follow before calling a pointer unterminated.
#: Shipped maximum is 645 bytes (dialogue); the bound exists so a bad pointer
#: into code cannot walk the whole image looking for a NUL.
MAX_STRING = 4096

_U32 = struct.Struct('<I')
_RECORD = struct.Struct('<10I')
RECORD_SIZE = _RECORD.size  # 40


class GtaTextError(Exception):
    """Bytes that do not fit the measured layout, or a model that cannot be repacked."""


# --------------------------------------------------------------------------
# layouts

class MenuLayout:
    """Where the fixed menu table is and how wide one language block is."""

    __slots__ = ('table_off', 'lang_stride', 'languages')

    def __init__(self, table_off, lang_stride, languages=LANGUAGES):
        if lang_stride % 4:
            raise GtaTextError('language stride 0x%X is not word aligned' % lang_stride)
        self.table_off = table_off
        self.lang_stride = lang_stride
        self.languages = languages

    @property
    def slots_per_language(self):
        return self.lang_stride // 4

    @property
    def size(self):
        return self.lang_stride * self.languages

    def word_off(self, lang, index):
        return self.table_off + lang * self.lang_stride + index * 4


#: Measured on SOURCE_SHA256: `0x0805E330` reads `0x08EC4324 + lang*0x9A8 + index*4`.
GTA_ADVANCE_MENU = MenuLayout(table_off=0xEC4324, lang_stride=0x9A8, languages=5)


class CreditsLayout(MenuLayout):
    """Credits table: like the menu table, but a word may be NULL.

    `work/credits-text.asm` at `0x080071FA`: `171 * 4 * language + [0x08007254
    literal] + index * 4`, loop `r6 <= 169`, and a loaded word of zero is
    skipped (`cmp r0,#0; beq`) rather than drawn. Slot 170 is a terminator (zero
    in all five languages); the earlier trailing slots of a shorter language
    are zero too. A NULL word therefore owns its four bytes but names no
    string: it is kept as a `NullWord`, not a `Slot`, so it is never offered
    for translation and the null / empty-string distinction survives repack.
    Credits text is ordinary player-visible text (names included) and is not
    filtered.
    """

    __slots__ = ()


#: Measured on SOURCE_SHA256: literal at 0x08007254 -> 0x08C997CC, 171 slots x 5.
GTA_ADVANCE_CREDITS = CreditsLayout(table_off=0xC997CC, lang_stride=171 * 4, languages=5)


class DialogueLayout:
    """Where the dialogue root is and what shape its descriptor rows have."""

    __slots__ = ('root_off', 'count_at', 'descriptors_at', 'row_size', 'pair_count')

    def __init__(self, root_off, count_at=0x0, descriptors_at=0x18, row_size=12,
                 pair_count=LANGUAGES):
        self.root_off = root_off
        self.count_at = count_at
        self.descriptors_at = descriptors_at
        self.row_size = row_size
        self.pair_count = pair_count


#: Measured on SOURCE_SHA256: `0x08063502` reads `[root+0x18] + index*12`, `[row+4]`
#: pairs, `[row+8]` pairs pointer. Root first word is the row count (0x484).
GTA_ADVANCE_DIALOGUE = DialogueLayout(root_off=0xD49850)

#: Rows all declare five pairs on the measured source; a row that says
#: otherwise is a layout mismatch, not a variant to accommodate.
MAX_PAIRS = 16


class SiblingLayout:
    """One of the root's fixed-stride arrays, described only by count/pointer/stride.

    The root at 0xD49850 holds six counts at `+0` and six pointers at `+0x18`.
    Array 0 is the dialogue directory above. Arrays 1..5 have a measured
    stride (the six arrays tile 0xD1B1AC..0xD49850 with no gaps) and every
    record's first word is a pointer to a NUL-terminated label; the rest of
    each record is *opaque* here. `parse_sibling_directories` records the
    label pointer set and the raw body bytes so a survey can reconcile label
    strings to structure, and so a rebuild can prove it left them untouched.
    It does not say what the bodies mean.
    """

    __slots__ = ('index', 'stride')

    def __init__(self, index, stride):
        if stride < 4 or stride % 4:
            raise GtaTextError('sibling %d stride %d is not a word multiple >= 4'
                               % (index, stride))
        self.index = index
        self.stride = stride


#: Measured on SOURCE_SHA256: counts [1156,1505,228,1037,1130,3], strides by index.
#: Array 0 (stride 12) is the dialogue directory and is parsed by its own layout.
GTA_ADVANCE_SIBLINGS = (SiblingLayout(1, 64), SiblingLayout(2, 28), SiblingLayout(3, 36),
                        SiblingLayout(4, 32), SiblingLayout(5, 16))
ROOT_ARRAYS = 6


# --------------------------------------------------------------------------
# pointer / string primitives

def rom_off(ptr, rom_len):
    """File offset for a bus pointer, or None when it does not land in the image."""
    if ptr < BUS_BASE or ptr >= BUS_BASE + ROM_WINDOW:
        return None
    off = ptr - BUS_BASE
    if off >= rom_len:
        return None
    return off


def read_string(rom, ptr, max_len=MAX_STRING):
    """Bytes at `ptr` up to (not including) the first NUL.

    Raises when the pointer misses the image or no NUL appears within
    `max_len` bytes of it - both are how a wrong pointer looks from here.
    """
    off = rom_off(ptr, len(rom))
    if off is None:
        raise GtaTextError('pointer 0x%08X is outside the image' % ptr)
    limit = min(len(rom), off + max_len + 1)
    end = rom.find(b'\0', off, limit)
    if end < 0:
        raise GtaTextError('string at 0x%08X has no NUL within %d bytes' % (ptr, max_len))
    return bytes(rom[off:end])


# --------------------------------------------------------------------------
# model

class NullWord:
    """A zero pointer word in a nullable table: owned bytes, no string."""

    __slots__ = ('slot_id', 'container', 'lang', 'index', 'word_off')

    def __init__(self, slot_id, container, lang, index, word_off):
        self.slot_id = slot_id
        self.container = container
        self.lang = lang
        self.index = index
        self.word_off = word_off

    def __repr__(self):
        return 'NullWord(%s)' % self.slot_id


class Slot:
    """One pointer word in a container and the string it names.

    `slot_id` is stable across parses of the same image:
    `menu:<lang>:<index>` and `dlg:<record file offset hex>:<lang>`.
    `word_off` is the file offset of the pointer word, `ptr` the bus pointer it
    holds, `string_off` the file offset the pointer names.
    """

    __slots__ = ('slot_id', 'container', 'lang', 'index', 'word_off', 'ptr', 'string_off')

    def __init__(self, slot_id, container, lang, index, word_off, ptr, string_off):
        self.slot_id = slot_id
        self.container = container
        self.lang = lang
        self.index = index
        self.word_off = word_off
        self.ptr = ptr
        self.string_off = string_off

    def __repr__(self):
        return 'Slot(%s ptr=0x%08X)' % (self.slot_id, self.ptr)


class Rejected:
    """A dialogue-record candidate that matched the lang pattern but not the rest."""

    __slots__ = ('offset', 'reason', 'words')

    def __init__(self, offset, reason, words):
        self.offset = offset
        self.reason = reason
        self.words = tuple(words)

    def as_dict(self):
        return {'offset': '0x%06X' % self.offset, 'reason': self.reason,
                'words': ['0x%08X' % w for w in self.words]}


class Descriptor:
    """One 12-byte row of the dialogue directory.

    `label` is the NUL-terminated script name the row points to; it is kept
    as metadata, not as a translatable slot. `pairs_off` is the file offset of
    the `{lang,ptr}` block, which is what the slots `dlg:0x<pairs_off>:<lang>`
    are keyed by, so directory slots and diagnostic-scan slots of the same
    record share an id.
    """

    __slots__ = ('index', 'row_off', 'name_ptr', 'label', 'pair_count', 'pairs_ptr',
                 'pairs_off')

    def __init__(self, index, row_off, name_ptr, label, pair_count, pairs_ptr):
        self.index = index
        self.row_off = row_off
        self.name_ptr = name_ptr
        self.label = label
        self.pair_count = pair_count
        self.pairs_ptr = pairs_ptr
        self.pairs_off = pairs_ptr - BUS_BASE

    def __repr__(self):
        return 'Descriptor(%d %r pairs=0x%08X)' % (self.index, self.label, self.pairs_ptr)


class SiblingRecord:
    """One fixed-stride record of a sibling array: label plus opaque body.

    `body` is the record bytes after the label pointer word, kept verbatim.
    Any pointers inside it are unaccounted evidence, not parsed.
    """

    __slots__ = ('array', 'index', 'record_off', 'label_ptr', 'label', 'body')

    def __init__(self, array, index, record_off, label_ptr, label, body):
        self.array = array
        self.index = index
        self.record_off = record_off
        self.label_ptr = label_ptr
        self.label = label
        self.body = bytes(body)

    def __repr__(self):
        return 'SiblingRecord(%d:%d %r)' % (self.array, self.index, self.label)


class SiblingArray:
    """A parsed sibling array with its source span and a digest of its bytes."""

    __slots__ = ('layout', 'count', 'array_off', 'records', 'sha256')

    def __init__(self, layout, count, array_off, records, sha256):
        self.layout = layout
        self.count = count
        self.array_off = array_off
        self.records = records
        self.sha256 = sha256

    @property
    def end(self):
        return self.array_off + self.count * self.layout.stride

    def label_ptrs(self):
        return [r.label_ptr for r in self.records]


class Span:
    """Bytes that belong at `offset` in the rebuilt image."""

    __slots__ = ('offset', 'data', 'owner')

    def __init__(self, offset, data, owner):
        self.offset = offset
        self.data = bytes(data)
        self.owner = owner

    @property
    def end(self):
        return self.offset + len(self.data)


class TextModel:
    """Slots plus the string payload behind each distinct pointer.

    `strings` maps a bus pointer to its bytes without the NUL. Several slots
    may share one pointer (`aliases()`); they necessarily share the payload,
    which is why payload is keyed by pointer and not by slot.
    """

    def __init__(self, rom_len):
        self.rom_len = rom_len
        self.slots = []
        self.strings = {}
        self.rejected = []
        self.menu_layout = None
        self.credits_layout = None
        #: Zero words of nullable tables (credits), in table order.
        self.null_words = []
        self.dialogue_layout = None
        #: Directory rows in index order, when parsed from the root.
        self.descriptors = []
        #: Pairs-block file offsets of every dialogue record, in discovery order.
        self.dialogue_records = []
        #: index -> SiblingArray for root arrays parsed as metadata.
        self.siblings = {}
        self.scan_range = None

    # -- queries ----------------------------------------------------------

    def slot(self, slot_id):
        for s in self.slots:
            if s.slot_id == slot_id:
                return s
        raise KeyError(slot_id)

    def text(self, slot_id):
        return self.strings[self.slot(slot_id).ptr]

    def aliases(self):
        """ptr -> [slot_id, ...] for every pointer named by more than one slot."""
        by_ptr = {}
        for s in self.slots:
            by_ptr.setdefault(s.ptr, []).append(s.slot_id)
        return {p: ids for p, ids in by_ptr.items() if len(ids) > 1}

    def by_container(self, container):
        return [s for s in self.slots if s.container == container]

    def label_ptrs(self):
        """Every label pointer named by the dialogue directory and sibling arrays.

        These are structural metadata: excluded from translation slots, exposed
        so a survey can subtract them from its unexplained-string candidates.
        """
        out = set(d.name_ptr for d in self.descriptors)
        for arr in self.siblings.values():
            out.update(arr.label_ptrs())
        return out

    def counts(self):
        menu = self.by_container('menu')
        dlg = self.by_container('dialogue')
        empty = sum(1 for p, b in self.strings.items() if not b)
        control = sum(1 for b in self.strings.values()
                      if any(c < 0x20 or c == 0x7F for c in b))
        return {
            'menu_slots': len(menu),
            'menu_languages': self.menu_layout.languages if self.menu_layout else 0,
            'menu_slots_per_language': (self.menu_layout.slots_per_language
                                        if self.menu_layout else 0),
            'credits_slots': len(self.by_container('credits')),
            'credits_null_words': len(self.null_words),
            'credits_slots_per_language': (self.credits_layout.slots_per_language
                                           if self.credits_layout else 0),
            'dialogue_descriptors': len(self.descriptors),
            'dialogue_records': len(self.dialogue_records),
            'dialogue_slots': len(dlg),
            'dialogue_rejected': len(self.rejected),
            'sibling_arrays': len(self.siblings),
            'sibling_records': sum(a.count for a in self.siblings.values()),
            'label_pointers': len(self.label_ptrs()),
            'distinct_pointers': len(self.strings),
            'aliased_pointers': len(self.aliases()),
            'empty_strings': empty,
            'empty_slots': sum(1 for s in self.slots if not self.strings[s.ptr]),
            'control_bearing_strings': control,
            'string_bytes_with_nul': sum(len(b) + 1 for b in self.strings.values()),
        }

    # -- repack -----------------------------------------------------------

    def spans(self):
        """Every byte span the model declares, validated.

        Rejects: a pointer outside the image, a string span that runs past the
        end of the image, two payloads that overlap without being the same
        pointer, and a table word that lands outside the image. Identical
        pointers necessarily carry identical payload because `strings` is keyed
        by pointer, so the aliasing case cannot disagree.
        """
        out = []
        for s in self.slots:
            if s.word_off < 0 or s.word_off + 4 > self.rom_len:
                raise GtaTextError('%s: table word at 0x%X is outside the image'
                                   % (s.slot_id, s.word_off))
            if s.word_off % 4:
                raise GtaTextError('%s: table word at 0x%X is not aligned'
                                   % (s.slot_id, s.word_off))
            if rom_off(s.ptr, self.rom_len) is None:
                raise GtaTextError('%s: pointer 0x%08X is outside the image'
                                   % (s.slot_id, s.ptr))
            if s.ptr not in self.strings:
                raise GtaTextError('%s: pointer 0x%08X has no payload' % (s.slot_id, s.ptr))
            out.append(Span(s.word_off, _U32.pack(s.ptr), s.slot_id))
        slot_words = set(s.word_off for s in self.slots)
        for n in self.null_words:
            if n.word_off < 0 or n.word_off % 4 or n.word_off + 4 > self.rom_len:
                raise GtaTextError('%s: null word at 0x%X is outside the image or unaligned'
                                   % (n.slot_id, n.word_off))
            if n.word_off in slot_words:
                raise GtaTextError('%s: null word and slot share table word 0x%X'
                                   % (n.slot_id, n.word_off))
            out.append(Span(n.word_off, _U32.pack(0), n.slot_id))
        out.extend(self._directory_spans())
        out.extend(self._sibling_spans())
        for ptr, raw in self.strings.items():
            off = rom_off(ptr, self.rom_len)
            if off is None:
                raise GtaTextError('payload pointer 0x%08X is outside the image' % ptr)
            if b'\0' in raw:
                raise GtaTextError('payload at 0x%08X contains a NUL' % ptr)
            if len(raw) > MAX_STRING:
                raise GtaTextError('payload at 0x%08X is %d bytes, bound is %d'
                                   % (ptr, len(raw), MAX_STRING))
            if off + len(raw) + 1 > self.rom_len:
                raise GtaTextError('payload at 0x%08X (%d bytes + NUL) runs past the image'
                                   % (ptr, len(raw)))
            out.append(Span(off, raw + b'\0', 'str:0x%08X' % ptr))
        out.sort(key=lambda sp: (sp.offset, sp.end))
        for a, b in zip(out, out[1:]):
            if b.offset < a.end and not (a.offset == b.offset and a.data == b.data):
                raise GtaTextError('spans %s [0x%X,0x%X) and %s [0x%X,0x%X) overlap'
                                   % (a.owner, a.offset, a.end, b.owner, b.offset, b.end))
        return out

    def _directory_spans(self):
        """Root count word, descriptors pointer, each row, each pair's lang word.

        Slot pointer words are emitted by `spans()`; this adds everything else
        the directory declares so a rebuilt directory is proved whole, not just
        its string pointers.
        """
        lay = self.dialogue_layout
        if lay is None:
            if self.descriptors:
                raise GtaTextError('descriptors present without a dialogue layout')
            return []
        out = []
        n = len(self.descriptors)
        count_off = lay.root_off + lay.count_at
        ptr_off = lay.root_off + lay.descriptors_at
        if ptr_off + 4 > self.rom_len or count_off + 4 > self.rom_len:
            raise GtaTextError('dialogue root at 0x%X is outside the image' % lay.root_off)
        if not self.descriptors:
            if self.siblings:
                return []  # root shared with a sibling-only census
            raise GtaTextError('dialogue layout present with zero descriptors')
        first_row = self.descriptors[0].row_off
        out.append(Span(count_off, _U32.pack(n), 'dlgdir:count'))
        out.append(Span(ptr_off, _U32.pack(first_row + BUS_BASE), 'dlgdir:descriptors'))
        seen_pairs = set()
        slot_ids = set(s.slot_id for s in self.slots)
        for i, d in enumerate(self.descriptors):
            if d.index != i or d.row_off != first_row + i * lay.row_size:
                raise GtaTextError('descriptor %d is out of place (row 0x%X)' % (i, d.row_off))
            if d.row_off + lay.row_size > self.rom_len:
                raise GtaTextError('descriptor %d row runs past the image' % i)
            if d.pair_count != lay.pair_count:
                raise GtaTextError('descriptor %d declares %d pairs, layout has %d'
                                   % (i, d.pair_count, lay.pair_count))
            if rom_off(d.name_ptr, self.rom_len) is None or d.name_ptr not in self.strings:
                raise GtaTextError('descriptor %d label pointer 0x%08X has no payload'
                                   % (i, d.name_ptr))
            if self.strings[d.name_ptr] != d.label:
                raise GtaTextError('descriptor %d label disagrees with its payload' % i)
            if d.pairs_off in seen_pairs:
                raise GtaTextError('descriptor %d repeats pairs block 0x%X' % (i, d.pairs_off))
            seen_pairs.add(d.pairs_off)
            if d.pairs_off % 4 or d.pairs_off < 0 \
                    or d.pairs_off + 8 * d.pair_count > self.rom_len:
                raise GtaTextError('descriptor %d pairs block 0x%X is unaligned or truncated'
                                   % (i, d.pairs_off))
            out.append(Span(d.row_off, struct.pack('<3I', d.name_ptr, d.pair_count, d.pairs_ptr),
                            'dlgdir:row:%d' % i))
            for lang in range(d.pair_count):
                out.append(Span(d.pairs_off + lang * 8, _U32.pack(lang),
                                'dlg:0x%06X:%d:lang' % (d.pairs_off, lang)))
                sid = 'dlg:0x%06X:%d' % (d.pairs_off, lang)
                if sid not in slot_ids:
                    raise GtaTextError('descriptor %d has no slot %s' % (i, sid))
        return out

    def _sibling_spans(self):
        """Root count/pointer words and every record of each sibling array, verbatim."""
        if not self.siblings:
            return []
        lay = self.dialogue_layout
        if lay is None:
            raise GtaTextError('sibling arrays present without a root layout')
        out = []
        for idx in sorted(self.siblings):
            arr = self.siblings[idx]
            if idx < 1 or idx >= ROOT_ARRAYS or arr.layout.index != idx:
                raise GtaTextError('sibling array index %d is out of range' % idx)
            if arr.count != len(arr.records) or arr.count == 0:
                raise GtaTextError('sibling %d count %d does not match %d records'
                                   % (idx, arr.count, len(arr.records)))
            if arr.array_off % 4 or arr.array_off < 0 or arr.end > self.rom_len:
                raise GtaTextError('sibling %d span 0x%X..0x%X is unaligned or past the image'
                                   % (idx, arr.array_off, arr.end))
            out.append(Span(lay.root_off + lay.count_at + 4 * idx, _U32.pack(arr.count),
                            'root:count:%d' % idx))
            out.append(Span(lay.root_off + lay.descriptors_at + 4 * idx,
                            _U32.pack(arr.array_off + BUS_BASE), 'root:ptr:%d' % idx))
            stride = arr.layout.stride
            for k, r in enumerate(arr.records):
                if r.index != k or r.record_off != arr.array_off + k * stride:
                    raise GtaTextError('sibling %d record %d is out of place' % (idx, k))
                if len(r.body) != stride - 4:
                    raise GtaTextError('sibling %d record %d body is %d bytes, stride %d'
                                       % (idx, k, len(r.body), stride))
                if self.strings.get(r.label_ptr) != r.label:
                    raise GtaTextError('sibling %d record %d label disagrees with payload'
                                       % (idx, k))
                out.append(Span(r.record_off, _U32.pack(r.label_ptr) + r.body,
                                'sib:%d:%d' % (idx, k)))
        return out


def apply_spans(rom, spans):
    out = bytearray(rom)
    for sp in spans:
        if sp.end > len(out):
            raise GtaTextError('span %s runs past the image' % sp.owner)
        out[sp.offset:sp.end] = sp.data
    return bytes(out)


# --------------------------------------------------------------------------
# parsers

def parse_credits_table(rom, layout, model=None):
    """Every word of the nullable credits table: slots for pointers, NullWords for zero.

    Every non-zero word must be a valid pointer to a NUL-terminated string,
    exactly as for the menu table; a word that is zero is recorded in
    `model.null_words` with the same stable id form `credits:<lang>:<index>`.
    The layout must be a `CreditsLayout`; the plain menu parser refuses NULL.
    """
    if not isinstance(layout, CreditsLayout):
        raise GtaTextError('credits parser needs a CreditsLayout')
    model = model or TextModel(len(rom))
    if layout.table_off < 0 or layout.table_off + layout.size > len(rom):
        raise GtaTextError('credits table 0x%X+0x%X does not fit a %d byte image'
                           % (layout.table_off, layout.size, len(rom)))
    if layout.table_off % 4:
        raise GtaTextError('credits table at 0x%X is not word aligned' % layout.table_off)
    model.credits_layout = layout
    for lang in range(layout.languages):
        for index in range(layout.slots_per_language):
            word_off = layout.word_off(lang, index)
            ptr = _U32.unpack_from(rom, word_off)[0]
            sid = 'credits:%d:%d' % (lang, index)
            if ptr == 0:
                model.null_words.append(NullWord(sid, 'credits', lang, index, word_off))
                continue
            try:
                raw = read_string(rom, ptr)
            except GtaTextError as e:
                raise GtaTextError('%s (word 0x%X): %s' % (sid, word_off, e))
            _put_string(model, ptr, raw)
            model.slots.append(Slot(sid, 'credits', lang, index, word_off, ptr, ptr - BUS_BASE))
    return model


def credits_active_indices(model, lang):
    """Indices of `lang` holding a pointer (drawn) vs. zero (skipped), in order."""
    active = sorted(s.index for s in model.by_container('credits') if s.lang == lang)
    nulls = sorted(n.index for n in model.null_words if n.lang == lang)
    return active, nulls


def parse_menu_table(rom, layout, model=None):
    """Every pointer word of the fixed menu table, as slots in `model`.

    Empty and control-bearing strings are kept; only a pointer that misses the
    image or a string without a NUL within `MAX_STRING` is an error, because
    the code would read exactly those words.
    """
    model = model or TextModel(len(rom))
    if layout.table_off < 0 or layout.table_off + layout.size > len(rom):
        raise GtaTextError('menu table 0x%X+0x%X does not fit a %d byte image'
                           % (layout.table_off, layout.size, len(rom)))
    if layout.table_off % 4:
        raise GtaTextError('menu table at 0x%X is not word aligned' % layout.table_off)
    model.menu_layout = layout
    for lang in range(layout.languages):
        for index in range(layout.slots_per_language):
            word_off = layout.word_off(lang, index)
            ptr = _U32.unpack_from(rom, word_off)[0]
            try:
                raw = read_string(rom, ptr)
            except GtaTextError as e:
                raise GtaTextError('menu:%d:%d (word 0x%X): %s' % (lang, index, word_off, e))
            _put_string(model, ptr, raw)
            model.slots.append(Slot('menu:%d:%d' % (lang, index), 'menu', lang, index,
                                    word_off, ptr, ptr - BUS_BASE))
    return model


def _read_record(rom, off, pair_count):
    """`{lang,ptr} x pair_count` at `off`: (ptrs, raws) or raises with the reason."""
    if off < 0 or off % 4:
        raise GtaTextError('record at 0x%X is not word aligned' % off)
    if off + 8 * pair_count > len(rom):
        raise GtaTextError('record at 0x%X runs past the image' % off)
    ptrs, raws = [], []
    for lang in range(pair_count):
        got, ptr = struct.unpack_from('<II', rom, off + lang * 8)
        if got != lang:
            raise GtaTextError('record 0x%X pair %d has lang %d' % (off, lang, got))
        try:
            raws.append(read_string(rom, ptr))
        except GtaTextError as e:
            raise GtaTextError('lang %d: %s' % (lang, e))
        ptrs.append(ptr)
    return ptrs, raws


def _add_record(model, off, ptrs, raws):
    record_id = 'dlg:0x%06X' % off
    model.dialogue_records.append(off)
    for lang, (ptr, raw) in enumerate(zip(ptrs, raws)):
        _put_string(model, ptr, raw)
        model.slots.append(Slot('%s:%d' % (record_id, lang), 'dialogue', lang,
                                off, off + lang * 8 + 4, ptr, ptr - BUS_BASE))


def parse_dialogue_directory(rom, layout, model=None):
    """Follow the dialogue root strictly: count, descriptor rows, pairs, strings.

    Refuses: root or descriptor array outside the image, a count of zero or
    beyond what the image can hold, a row whose `pair_count` differs from the
    layout, a label or string pointer that misses the image or lacks a NUL, a
    pairs block that is unaligned, truncated, out of lang order, repeated by
    another row, or overlapping another row's block or the directory itself.
    Labels are stored on `Descriptor.label` and in `strings` (they are bytes
    the directory names) but produce no slot: they are script identifiers.
    """
    model = model or TextModel(len(rom))
    lay = layout
    count_off = lay.root_off + lay.count_at
    ptr_off = lay.root_off + lay.descriptors_at
    if lay.root_off < 0 or lay.root_off % 4 or max(count_off, ptr_off) + 4 > len(rom):
        raise GtaTextError('dialogue root at 0x%X is outside the image or unaligned'
                           % lay.root_off)
    count = _U32.unpack_from(rom, count_off)[0]
    desc_ptr = _U32.unpack_from(rom, ptr_off)[0]
    arr = rom_off(desc_ptr, len(rom))
    if arr is None or arr % 4:
        raise GtaTextError('descriptor pointer 0x%08X is outside the image or unaligned'
                           % desc_ptr)
    if count == 0:
        raise GtaTextError('dialogue directory declares zero rows')
    if arr + count * lay.row_size > len(rom):
        raise GtaTextError('%d descriptor rows at 0x%X run past the image' % (count, arr))
    if lay.pair_count > MAX_PAIRS:
        raise GtaTextError('layout pair count %d exceeds bound %d' % (lay.pair_count, MAX_PAIRS))
    dir_end = arr + count * lay.row_size
    model.dialogue_layout = lay
    seen_pairs = {}
    for i in range(count):
        row_off = arr + i * lay.row_size
        name_ptr, pair_count, pairs_ptr = struct.unpack_from('<3I', rom, row_off)
        where = 'descriptor %d (row 0x%X)' % (i, row_off)
        if pair_count != lay.pair_count:
            raise GtaTextError('%s declares %d pairs, layout has %d'
                               % (where, pair_count, lay.pair_count))
        try:
            label = read_string(rom, name_ptr)
        except GtaTextError as e:
            raise GtaTextError('%s label: %s' % (where, e))
        pairs_off = rom_off(pairs_ptr, len(rom))
        if pairs_off is None:
            raise GtaTextError('%s pairs pointer 0x%08X is outside the image'
                               % (where, pairs_ptr))
        if pairs_off in seen_pairs:
            raise GtaTextError('%s repeats pairs block 0x%X of descriptor %d'
                               % (where, pairs_off, seen_pairs[pairs_off]))
        block = (pairs_off, pairs_off + 8 * pair_count)
        if block[0] < dir_end and block[1] > arr:
            raise GtaTextError('%s pairs block 0x%X overlaps the directory' % (where, pairs_off))
        for other, j in seen_pairs.items():
            if block[0] < other + 8 * pair_count and block[1] > other:
                raise GtaTextError('%s pairs block 0x%X overlaps descriptor %d'
                                   % (where, pairs_off, j))
        try:
            ptrs, raws = _read_record(rom, pairs_off, pair_count)
        except GtaTextError as e:
            raise GtaTextError('%s: %s' % (where, e))
        seen_pairs[pairs_off] = i
        _put_string(model, name_ptr, label)
        model.descriptors.append(Descriptor(i, row_off, name_ptr, label, pair_count, pairs_ptr))
        _add_record(model, pairs_off, ptrs, raws)
    return model


def parse_sibling_directories(rom, root_layout, siblings, model=None):
    """Census of the root's other arrays: label per record, body kept opaque.

    Refuses a count of zero or one that runs past the image, an array pointer
    outside the image or unaligned, a label pointer that misses the image or
    lacks a NUL, duplicate labels inside one array, and any array whose span
    overlaps another root array (including the dialogue directory, when it
    has been parsed into `model`) or the root itself. Bodies are stored
    verbatim and their contents are not interpreted.
    """
    model = model or TextModel(len(rom))
    lay = root_layout
    if model.dialogue_layout is None:
        model.dialogue_layout = lay
    elif model.dialogue_layout is not lay:
        raise GtaTextError('sibling arrays must share the dialogue root layout')
    root_end = lay.root_off + lay.descriptors_at + 4 * ROOT_ARRAYS
    if lay.root_off < 0 or lay.root_off % 4 or root_end > len(rom):
        raise GtaTextError('root at 0x%X does not fit the image' % lay.root_off)
    claimed = [(lay.root_off, root_end, 'root')]
    if model.descriptors:
        first = model.descriptors[0].row_off
        claimed.append((first, first + len(model.descriptors) * lay.row_size, 'array 0'))
    for arr in model.siblings.values():
        claimed.append((arr.array_off, arr.end, 'array %d' % arr.layout.index))
    for sl in siblings:
        idx = sl.index
        if idx < 1 or idx >= ROOT_ARRAYS:
            raise GtaTextError('sibling index %d is not in 1..%d' % (idx, ROOT_ARRAYS - 1))
        if idx in model.siblings:
            raise GtaTextError('sibling %d parsed twice' % idx)
        count = _U32.unpack_from(rom, lay.root_off + lay.count_at + 4 * idx)[0]
        ptr = _U32.unpack_from(rom, lay.root_off + lay.descriptors_at + 4 * idx)[0]
        arr_off = rom_off(ptr, len(rom))
        if arr_off is None or arr_off % 4:
            raise GtaTextError('sibling %d pointer 0x%08X is outside the image or unaligned'
                               % (idx, ptr))
        if count == 0:
            raise GtaTextError('sibling %d declares zero records' % idx)
        end = arr_off + count * sl.stride
        if end > len(rom):
            raise GtaTextError('sibling %d: %d records x %d at 0x%X run past the image'
                               % (idx, count, sl.stride, arr_off))
        for a, b, who in claimed:
            if arr_off < b and end > a:
                raise GtaTextError('sibling %d span 0x%X..0x%X overlaps %s'
                                   % (idx, arr_off, end, who))
        records = []
        seen = {}
        for k in range(count):
            rec_off = arr_off + k * sl.stride
            label_ptr = _U32.unpack_from(rom, rec_off)[0]
            try:
                label = read_string(rom, label_ptr)
            except GtaTextError as e:
                raise GtaTextError('sibling %d record %d label: %s' % (idx, k, e))
            if label in seen:
                raise GtaTextError('sibling %d record %d repeats label %r of record %d'
                                   % (idx, k, label, seen[label]))
            seen[label] = k
            _put_string(model, label_ptr, label)
            records.append(SiblingRecord(idx, k, rec_off, label_ptr, label,
                                         rom[rec_off + 4:rec_off + sl.stride]))
        digest = hashlib.sha256(bytes(rom[arr_off:end])).hexdigest()
        model.siblings[idx] = SiblingArray(sl, count, arr_off, records, digest)
        claimed.append((arr_off, end, 'array %d' % idx))
    return model


def cross_check_dialogue(rom, model, start=0, end=None):
    """Compare directory records against the diagnostic pattern scan.

    Returns `{'directory_only': [...], 'scan_only': [...], 'both': n,
    'scan_rejected': [...]}` with pairs-block file offsets. `directory_only`
    means the runtime path reaches a record the pattern scan cannot see;
    `scan_only` means bytes look like a record but nothing in the directory
    names them - dead data, or a consumer this module does not know.
    Neither list is an error; both are reported for the caller to judge.
    """
    scan = scan_dialogue_records(rom, start, end)
    dir_set = set(model.dialogue_records)
    scan_set = set(scan.dialogue_records)
    return {
        'directory_only': sorted(dir_set - scan_set),
        'scan_only': sorted(scan_set - dir_set),
        'both': len(dir_set & scan_set),
        'scan_rejected': [r.as_dict() for r in scan.rejected],
    }


_LANG_PATTERN = re.compile(
    b''.join(_U32.pack(i) + b'.{4}' for i in range(LANGUAGES)), re.S)


def scan_dialogue_records(rom, start=0, end=None, model=None):
    """Diagnostic: enumerate `{u32 lang,u32 ptr} x 5` patterns in `rom[start:end]`.

    Not the production path - `parse_dialogue_directory` is. This exists to
    cross-check the directory and to surface candidates it rejects.

    A candidate is the byte pattern `00000000 ???????? 01000000 ???????? ...
    04000000 ????????` at a 4-byte aligned offset. It becomes a record when all
    five pointers land in the image and every string is NUL-terminated within
    `MAX_STRING`; otherwise it is appended to `model.rejected` with the reason.
    Accepted records are consumed whole so one record cannot also be scanned
    as a candidate at an inner word. The scan does not require the candidates
    to be contiguous, printable, or of any minimum length.
    """
    model = model or TextModel(len(rom))
    end = len(rom) if end is None else end
    model.scan_range = (start, end)
    pos = start
    while True:
        m = _LANG_PATTERN.search(rom, pos, end)
        if m is None:
            break
        off = m.start()
        if off % 4:
            pos = off + 1
            continue
        words = _RECORD.unpack_from(rom, off)
        try:
            ptrs, raws = _read_record(rom, off, LANGUAGES)
        except GtaTextError as e:
            model.rejected.append(Rejected(off, str(e), words))
            pos = off + 4
            continue
        _add_record(model, off, ptrs, raws)
        pos = off + RECORD_SIZE
    return model


def _put_string(model, ptr, raw):
    have = model.strings.get(ptr)
    if have is not None and have != raw:
        raise GtaTextError('pointer 0x%08X read twice with different bytes' % ptr)
    model.strings[ptr] = raw


# --------------------------------------------------------------------------
# source binding and roundtrip

def check_header(rom):
    """Refuse an image whose cartridge header names another game."""
    if len(rom) < 0xC0:
        raise GtaTextError('image is %d bytes, shorter than a GBA header' % len(rom))
    if bytes(rom[0xA0:0xAC]) != SOURCE_TITLE or bytes(rom[0xAC:0xB0]) != SOURCE_CODE \
            or bytes(rom[0xB0:0xB2]) != SOURCE_MAKER:
        raise GtaTextError('header %r/%r/%r is not %r/%r/%r'
                           % (bytes(rom[0xA0:0xAC]), bytes(rom[0xAC:0xB0]),
                              bytes(rom[0xB0:0xB2]), SOURCE_TITLE, SOURCE_CODE, SOURCE_MAKER))


def check_source(rom, require_hash=True):
    """Refuse an image that is not the revision the offsets were measured on.

    The header fields catch the wrong game cheaply; the hash catches the wrong
    revision of the right game, which is what would silently move the tables.
    A source is exactly `SOURCE_SIZE` bytes; an appended output is never a
    source and is read back only through `check_output`.
    """
    if len(rom) != SOURCE_SIZE:
        raise GtaTextError('image is %d bytes, source is %d' % (len(rom), SOURCE_SIZE))
    check_header(rom)
    if require_hash:
        digest = hashlib.sha256(rom).hexdigest()
        if digest != SOURCE_SHA256:
            raise GtaTextError('sha256 %s is not the measured source %s'
                               % (digest, SOURCE_SHA256))


def check_output(image, expected_size):
    """Accept a builder OUTPUT of exactly the declared size with the source header.

    `expected_size` must be one of `OUTPUT_SIZES` and must be stated by the
    caller: the image length alone never chooses the layout. No hash is
    checked - an output differs from the source by construction - so this
    is only a readback gate, never source admission.
    """
    if expected_size not in OUTPUT_SIZES:
        raise GtaTextError('output size %r is not a declared layout %s'
                           % (expected_size, list(OUTPUT_SIZES)))
    if len(image) != expected_size:
        raise GtaTextError('output is %d bytes, declared %d' % (len(image), expected_size))
    check_header(image)


def _parse_layout(rom):
    """Both containers plus the sibling census at the measured offsets."""
    model = parse_menu_table(rom, GTA_ADVANCE_MENU)
    parse_credits_table(rom, GTA_ADVANCE_CREDITS, model=model)
    parse_dialogue_directory(rom, GTA_ADVANCE_DIALOGUE, model=model)
    parse_sibling_directories(rom, GTA_ADVANCE_DIALOGUE, GTA_ADVANCE_SIBLINGS, model=model)
    return model


def parse_gta_advance(rom, require_hash=True):
    """Both containers of the measured revision in one model (source path)."""
    check_source(rom, require_hash=require_hash)
    return _parse_layout(rom)


def parse_gta_advance_output(image, expected_size):
    """Read back a builder output of the declared size with the measured layout.

    Pointers may land anywhere inside the image, including the appended
    `[SOURCE_SIZE, 2*SOURCE_SIZE)` suffix (bus 0x09000000..0x0A000000) when
    `expected_size` is 32 MiB; `rom_off` still bounds every pointer by the
    actual image length and the cart window.
    """
    check_output(image, expected_size)
    return _parse_layout(image)


def roundtrip(rom, model):
    """Prove `model.spans()` applied to `rom` reproduces `rom` byte for byte.

    Returns the number of spans checked. Raises naming the first span that
    differs. This is the identity check on an unmodified model; a modified
    model is expected to differ and should not be passed here.
    """
    spans = model.spans()
    for sp in spans:
        if bytes(rom[sp.offset:sp.end]) != sp.data:
            raise GtaTextError('span %s at 0x%X does not reproduce the source'
                               % (sp.owner, sp.offset))
    if apply_spans(rom, spans) != bytes(rom):
        raise GtaTextError('rebuilt image differs from the source')
    return len(spans)


# --------------------------------------------------------------------------
# CLI: counts only, never the corpus

def _main(argv):
    args = [a for a in argv if not a.startswith('--')]
    flags = set(a for a in argv if a.startswith('--'))
    if len(args) != 1:
        sys.stderr.write('usage: gta_text.py ROM [--json] [--scan] [--no-hash]\n')
        return 2
    with open(args[0], 'rb') as fh:
        rom = fh.read()
    model = parse_gta_advance(rom, require_hash='--no-hash' not in flags)
    checked = roundtrip(rom, model)
    report = model.counts()
    report['roundtrip_spans'] = checked
    report['roundtrip'] = 'identical'
    report['descriptor_labels_sample'] = [d.label.decode('latin-1')
                                          for d in model.descriptors[:3]]
    report['credits_per_language'] = {
        str(lang): {'active': len(credits_active_indices(model, lang)[0]),
                    'null': credits_active_indices(model, lang)[1]}
        for lang in range(model.credits_layout.languages)} if model.credits_layout else {}
    report['siblings'] = {
        str(i): {'count': a.count, 'stride': a.layout.stride,
                 'span': ['0x%06X' % a.array_off, '0x%06X' % a.end],
                 'sha256': a.sha256,
                 'labels_sample': [r.label.decode('latin-1') for r in a.records[:3]]}
        for i, a in sorted(model.siblings.items())}
    report['label_pointer_range'] = ['0x%08X' % min(model.label_ptrs()),
                                     '0x%08X' % max(model.label_ptrs())]
    if '--scan' in flags:
        cc = cross_check_dialogue(rom, model)
        report['cross_check'] = {
            'both': cc['both'],
            'directory_only': ['0x%06X' % o for o in cc['directory_only']],
            'scan_only': ['0x%06X' % o for o in cc['scan_only']],
            'scan_rejected': cc['scan_rejected'],
        }
    report['scope'] = ('menu + credits tables + dialogue directory + sibling label census only; '
                       'sibling bodies opaque; not a claim about all text in the image')
    if '--json' in flags:
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write('\n')
    else:
        for k, v in report.items():
            if k == 'credits_per_language':
                v = ' '.join('%s:%d+%dnull' % (i, d['active'], len(d['null']))
                             for i, d in v.items())
            if k == 'siblings':
                v = ' '.join('%s:%dx%d' % (i, d['count'], d['stride']) for i, d in v.items())
            if k == 'cross_check':
                v = 'both=%d directory_only=%d scan_only=%d scan_rejected=%d' % (
                    v['both'], len(v['directory_only']), len(v['scan_only']),
                    len(v['scan_rejected']))
            print('%-28s %s' % (k, v))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
