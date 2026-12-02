"""Source-pinned research drawing payloads; not a production title adapter.

Only direct main-menu string slots are admitted by default; the dialogue, HUD,
credits and briefing consumers each need their own flag. Dialogue pagination,
RAM-produced Korean, and production allocation ownership remain outside scope.
"""
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from ... import expected_write as ew
from . import gta_codec as codec, gta_font as font, gta_text as text

MAGIC = 0x504B5447
#: v3: small ink masks unchanged; large masks are the OUTLINED body (user-requested
#: style change from the v2 solid cells, not an equivalence with them). v1/v2 refused.
PACK_VERSION = 3
HEADER = struct.Struct('<11I')
SMALL_MASK_BYTES = 8
LARGE_MASK_BYTES = 32
SMALL_CELL_BYTES = 64
LARGE_CELL_BYTES = 256
#: outlined body must leave one pixel for the ring on every side and one more
#: right/below for the ring's shadow: columns/rows 1..13
LARGE_BODY_MIN = 1
LARGE_BODY_MAX = 13
LARGE_STYLE_NAME = 'Galmuri11 Bold outlined: body 1, 8-neighbour ring 8, diagonal shadow 9 of body|ring'
SMALL_STYLE_NAME = 'Galmuri7: ink 2, shadow 1 right/down/diagonal'
LEASE_START = 0xFD4000
LEASE_END = 0x1000000
#: Original tail the research build never owns: libc fields, guard and the
#: 16 MiB lease. In append mode the whole tail is protected; in lease mode the
#: lease itself is the (still research-only) allocation.
ORIGINAL_TAIL_START = 0xFD2700
#: Appended research allocation: one 16 MiB suffix after the strict 16 MiB
#: source, file 0x01000000..0x02000000 = bus 0x09000000..0x0A000000. The raw
#: source is never padded before identity/checker; the suffix is a separate
#: append declaration authenticated by digest.
APPEND_START = text.SOURCE_SIZE
APPEND_END = 2*text.SOURCE_SIZE
ALLOCATIONS = {'original-lease': (LEASE_START, LEASE_END),
               'appended-suffix': (APPEND_START, APPEND_END)}
APPEND_OWNER = 'research-native-renderer-and-pack-append'
MENU_INDICES = frozenset((58, 62, 63, 351, 532))
DIALOGUE_SLOTS = frozenset(('dlg:0xCBFB68:0', 'dlg:0xCBFB90:0'))
DIALOGUE_HOOK = (0x634F0, 'gta_hook_show_message', bytes.fromhex('f0b557464e464546'))
HUD_SLOTS = frozenset(('dlg:0xCBFD98:0',))
#: Credits consumer (work/credits-text.asm, credits-consumer-binding.json,
#: credits-draw-events.json): the loop at 0x080071F2 walks indices 0..169 of
#: 0x08C997CC + lang*684, skips a zero word, and calls the LEFT renderer
#: 0x08063FAC at 0x08007212 with x=8 and the pointer as-is. No extra hook: the
#: existing gta_hook_draw_left already owns that entry. Font globals measured at
#: the call: large font 0x088314D0, widths 0x0883F4D0, colour 0xA0, small flag 0.
CREDITS_LANG = 0
CREDITS_X = 8
CREDITS_SCREEN_WIDTH = 240
CREDITS_MAX_WIDTH = CREDITS_SCREEN_WIDTH - CREDITS_X
CREDITS_LAYOUT = {'table_bus': 0x08C997CC, 'lang_stride': 171*4, 'loop_indices': [0, 169],
                  'terminator_index': 170, 'null_word_skipped': True,
                  'callsite_bus': 0x08007212, 'renderer_bus': 0x08063FAC, 'x': CREDITS_X,
                  'font_globals': {'large_font': 0x088314D0, 'widths': 0x0883F4D0,
                                   'color': 0xA0, 'small_flag': 0, 'dest': 0x06004180,
                                   'tiles': 30},
                  'max_width': CREDITS_MAX_WIDTH}
HUD_HOOK = (0x2E04C, 'gta_hook_hud_text', bytes.fromhex('f0b557464e464546e0b4fcb0071c61ac'))
#: Legacy BG tilemap text writer 0x08004A5C (runtime/gta_tilemap.h). Four
#: arguments with the string in r3, so it takes the 16-byte r3-preserving front.
TILEMAP_HOOK = (0x4A5C, 'gta_hook_tilemap_write', bytes.fromhex('f0b557464e464546e0b491461f1c4000'))
#: Zone/2-line pager 0x0802AC6C (runtime/gta_pager.h): one argument, 8-byte front.
PAGER_HOOK = (0x2AC6C, 'gta_hook_pager', bytes.fromhex('f0b557464e464546'))
#: Hidden-package counter builder 0x080300A8 (runtime/gta_package.h): two
#: arguments, 8-byte front; compiled with the HUD sources it feeds.
PACKAGE_HOOK = (0x300A8, 'gta_hook_package', bytes.fromhex('f0b585b0021c0f1c'))
#: Briefing screen owner 0x080073D8 (runtime/gta_briefing_owner.h,
#: work/briefing-hook-preconditions.json). The flag admits ONLY the English
#: default text `NO BRIEFING AVAILABLE.` (menu index 537, lang 0); the portrait
#: and tutorial slots it can also display stay behind their own flags.
BRIEFING_MENU_INDICES = frozenset((537,))
BRIEFING_MENU_LANG = 0
BRIEFING_HOOKS = (
    (0x2DF34, 'gta_hook_briefing_substitute_entry', bytes.fromhex('f0b54f464646c0b4')),
    (0x725C, 'gta_hook_briefing_count_entry', bytes.fromhex('f0b54f464646c0b4')),
    (0x732C, 'gta_hook_briefing_draw_entry', bytes.fromhex('f0b5474680b480460e1c1d1c')),
)
#: The owner's frame grows 288 -> 296 bytes so the producer can publish the
#: KO source offset / mode at ownerSP+288 / +292. Both halfwords are written
#: together or not at all: `sub sp,#288` at 0x080073E2 and `add sp,#288` at
#: 0x080076EE. (offset, original, patched, name)
BRIEFING_FRAME_PATCHES = (
    (0x73E2, bytes.fromhex('c8b0'), bytes.fromhex('cab0'), 'gta_briefing_frame_sub_sp_288_to_296'),
    (0x76EE, bytes.fromhex('48b0'), bytes.fromhex('4ab0'), 'gta_briefing_frame_add_sp_288_to_296'),
)
#: gta_briefing_frame_layout[4]: frame bytes, saved source, ctx offset, ctx mode
BRIEFING_FRAME_LAYOUT = (296, 280, 288, 292)
BRIEFING_FRAME_LAYOUT_SYMBOL = 'gta_briefing_frame_layout'
BRIEFING_PROLOGUE_SYMBOL = 'gta_briefing_prologue_expect'
BRIEFING_PROLOGUE = struct.Struct('<II12s')
HOOKS = (
    (0x63FAC, 'gta_hook_draw_left', bytes.fromhex('f0b5474680b4051c')),
    (0x64028, 'gta_hook_draw_center', bytes.fromhex('f0b5474680b4041c')),
    (0x640B0, 'gta_hook_draw_right', bytes.fromhex('f0b5474680b4041c')),
    (0x64174, 'gta_hook_string_width', bytes.fromhex('30b5041c002527e0')),
)
RUNTIME = Path(__file__).with_name('runtime')
DEFAULT_TOOLCHAIN = Path('/mnt/ssd256/projects/gta-advance-kr/work/toolchain')


class RuntimeError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _cell_offset(x, y, small):
    """Byte offset of pixel (x, y) in a raw cell: linear 8x8, or TL/TR/BL/BR quadrants."""
    if small:
        return y*8 + x
    return (y >> 3)*128 + (x >> 3)*64 + (y & 7)*8 + (x & 7)


def _mask_rows(mask, small):
    """Ink rows as integers, MSB = leftmost pixel (small: u8 rows, large: u16 LE rows)."""
    if small:
        return list(mask)
    return list(struct.unpack('<16H', mask))


def _mask_pixels(mask, small):
    mask_bytes, width = (SMALL_MASK_BYTES, 8) if small else (LARGE_MASK_BYTES, 16)
    if len(mask) != mask_bytes:
        raise RuntimeError('mask is %d bytes, not %d' % (len(mask), mask_bytes))
    rows = _mask_rows(mask, small)
    if not any(rows):
        raise RuntimeError('blank Hangul glyph mask')
    return width, [(x, y) for y, row in enumerate(rows) for x in range(width)
                   if row >> (width-1-x) & 1]


def expand_mask(mask, small):
    """Independent expansion of one mask to the styled raw cell (C mirror).

    Small: ink 2 with shadow 1 right/down/diagonal. Large: outlined body 1,
    ring 8 at every 8-neighbour of body, black shadow 9 at (+1,+1) of body or
    ring; priority body > ring > shadow. Refuses a mask whose ink, ring or
    shadow would leave the cell, an empty mask, or a wrong-length mask;
    never crops.
    """
    width, pixels = _mask_pixels(mask, small)
    if small:
        cell = bytearray(SMALL_CELL_BYTES)
        for x, y in pixels:
            for dx, dy in font.SHADOW_OFFSETS:
                if x+dx >= width or y+dy >= width:
                    raise RuntimeError('glyph shadow at (%d,%d) leaves the 8x8 cell' % (x+dx, y+dy))
                cell[_cell_offset(x+dx, y+dy, True)] = font.INDEX_SHADOW
        for x, y in pixels:
            cell[_cell_offset(x, y, True)] = font.INDEX_INK
        return bytes(cell)
    body = set(pixels)
    for x, y in body:
        if not (LARGE_BODY_MIN <= x <= LARGE_BODY_MAX and LARGE_BODY_MIN <= y <= LARGE_BODY_MAX):
            raise RuntimeError('outlined body at (%d,%d) leaves no room for ring and shadow '
                               'inside the 16x16 cell' % (x, y))
    ring = {(x+dx, y+dy) for x, y in body for dx, dy in font.RING_OFFSETS} - body
    shape = body | ring
    shadow = {(x+1, y+1) for x, y in shape} - shape
    cell = bytearray(LARGE_CELL_BYTES)
    for pixel_set, index in ((shadow, font.LARGE_INDEX_SHADOW), (ring, font.LARGE_INDEX_RING),
                             (body, font.LARGE_INDEX_BODY)):
        for x, y in pixel_set:
            cell[_cell_offset(x, y, False)] = index
    return bytes(cell)


def expand_small_mask(mask):
    return expand_mask(mask, True)


def expand_large_mask(mask):
    return expand_mask(mask, False)


def mask_from_cell(cell, small):
    """Lossless mask of a raw cell; refuses any cell the mask cannot reproduce.

    Small: ink index 2. Large: BODY index 1 only -- ring 8 and shadow 9 are
    reconstructed, never stored. Byte-exact: the mask is expanded again and
    compared to the input, so an old solid/textured large cell (no ring), a
    stray palette index, a missing or extra ring/shadow pixel or an
    unsupported shadow style is refused rather than approximated.
    """
    cell_bytes, width, ink = (SMALL_CELL_BYTES, 8, font.INDEX_INK) if small \
        else (LARGE_CELL_BYTES, 16, font.LARGE_INDEX_BODY)
    if len(cell) != cell_bytes:
        raise RuntimeError('cell is %d bytes, not %d' % (len(cell), cell_bytes))
    rows = []
    for y in range(width):
        row = 0
        for x in range(width):
            if cell[_cell_offset(x, y, small)] == ink:
                row |= 1 << (width-1-x)
        rows.append(row)
    mask = bytes(rows) if small else struct.pack('<16H', *rows)
    try:
        reproduced = expand_mask(mask, small)
    except RuntimeError as e:
        raise RuntimeError('cell styling is not reproducible from an ink mask: %s' % e)
    if reproduced != bytes(cell):
        raise RuntimeError('cell styling is not reproducible from an ink mask '
                           '(solid/textured face without ring, stray index or unsupported shadow)')
    return mask


def small_mask_from_cell(cell):
    return mask_from_cell(cell, True)


def large_mask_from_cell(cell):
    return mask_from_cell(cell, False)


def read_pack(data):
    """Independently validate the serialized byte spans, indices and glyph masks."""
    if len(data) < HEADER.size:
        raise RuntimeError('short pack header')
    magic, version, total, txt, txtlen, n, ids, sm, lg, sa, la = HEADER.unpack_from(data)
    if magic != MAGIC or version != PACK_VERSION or total != len(data) or not 1 <= n <= 11172:
        raise RuntimeError('invalid pack header')
    spans = [(txt, txtlen), (ids, n*2), (sm, n*SMALL_MASK_BYTES), (lg, n*LARGE_MASK_BYTES),
             (sa, n), (la, n)]
    for off, size in spans:
        if off < HEADER.size or size <= 0 or off + size > len(data):
            raise RuntimeError('pack span outside actual bytes')
    ordered = sorted(spans)
    if any(a+s > b for (a, s), (b, _) in zip(ordered, ordered[1:])):
        raise RuntimeError('overlapping pack regions')
    indices = struct.unpack_from('<%dH' % n, data, ids)
    if any(v >= 11172 for v in indices) or any(a >= b for a, b in zip(indices, indices[1:])):
        raise RuntimeError('glyph indices must be sorted absolute syllable offsets')
    for small, offset, advances in ((True, sm, sa), (False, lg, la)):
        size, width = (SMALL_MASK_BYTES, 8) if small else (LARGE_MASK_BYTES, 16)
        for i in range(n):
            advance = data[advances+i]
            if not advance or advance & 1 or advance > width:
                raise RuntimeError('invalid glyph advance')
            cell = expand_mask(data[offset+i*size:offset+(i+1)*size], small)
            right = max(x+1 for y in range(width) for x in range(width)
                        if cell[_cell_offset(x, y, small)])
            if right > advance:
                raise RuntimeError('glyph exceeds declared advance')
    return {'text_offset': txt, 'text_length': txtlen, 'indices': indices,
            'small_offset': sm, 'large_offset': lg,
            'small_advance_offset': sa, 'large_advance_offset': la}


def decode_text(data, offset, end):
    """Read one terminated Korean-pair string without normalizing any text."""
    if not 0 <= offset < end <= len(data):
        raise RuntimeError('text read outside declared interval')
    out = []
    while offset < end:
        token = codec.decode_token(data, offset, end, codec.MODE_KOREAN_PAIR)
        offset += token.consumed
        if token.kind == codec.KIND_END:
            return ''.join(out)
        if token.kind == codec.KIND_HANGUL:
            out.append(chr(0xAC00 + token.glyph - 0x100))
        elif token.kind == codec.KIND_CONTROL:
            out.append('@' + chr(token.glyph))
        elif token.kind == codec.KIND_ASCII:
            out.append(chr(token.glyph))
        else:
            raise RuntimeError('unexpected token in Korean text')
    raise RuntimeError('unterminated packed text')


def make_pack(small, large, targets):
    """Serialize actual font records and target strings; return bytes and offsets."""
    sm = {g.codepoint: g for g in small}
    lg = {g.codepoint: g for g in large}
    cps = sorted(sm)
    if not cps or set(sm) != set(lg) or len(sm) != len(small) or len(lg) != len(large):
        raise RuntimeError('font codepoint sets differ, are empty or have duplicates')
    if any(not 0xAC00 <= cp <= 0xD7A3 for cp in cps):
        raise RuntimeError('pack supports modern Hangul glyphs only')
    if any(len(sm[cp].cell) != SMALL_CELL_BYTES or len(lg[cp].cell) != LARGE_CELL_BYTES
           for cp in cps):
        raise RuntimeError('font cell byte length differs from native format')
    if not targets:
        raise RuntimeError('empty target set')
    masks = {}
    for cp in cps:
        try:
            masks[cp] = (small_mask_from_cell(sm[cp].cell), large_mask_from_cell(lg[cp].cell))
        except RuntimeError as e:
            raise RuntimeError('U+%04X: %s' % (cp, e))
    data = bytearray(HEADER.size)

    def append(raw):
        data.extend(bytes((-len(data)) % 4))
        off = len(data)
        data.extend(raw)
        return off

    string_blob = bytearray()
    offsets = {}
    for key, value in sorted(targets.items()):
        needed = {ord(ch) for ch in value if 0xAC00 <= ord(ch) <= 0xD7A3}
        if needed - set(cps):
            raise RuntimeError('target glyph missing: %s' % key)
        offsets[key] = len(string_blob)
        string_blob.extend(codec.encode_text(value, row_id=key))
    txt = append(string_blob)
    offsets = {key: txt+off for key, off in offsets.items()}
    ids = append(struct.pack('<%dH' % len(cps), *(cp-0xAC00 for cp in cps)))
    a = append(b''.join(masks[cp][0] for cp in cps))
    b = append(b''.join(masks[cp][1] for cp in cps))
    c = append(bytes(sm[cp].advance for cp in cps))
    d = append(bytes(lg[cp].advance for cp in cps))
    HEADER.pack_into(data, 0, MAGIC, PACK_VERSION, len(data), txt, len(string_blob), len(cps),
                     ids, a, b, c, d)
    result = bytes(data)
    view = read_pack(result)
    for i, cp in enumerate(cps):
        if expand_small_mask(result[a+i*SMALL_MASK_BYTES:a+(i+1)*SMALL_MASK_BYTES]) != sm[cp].cell \
                or expand_large_mask(result[b+i*LARGE_MASK_BYTES:b+(i+1)*LARGE_MASK_BYTES]) != lg[cp].cell:
            raise RuntimeError('packed glyph readback differs: U+%04X' % cp)
    for key, value in targets.items():
        if decode_text(result, offsets[key], txt+view['text_length']) != value:
            raise RuntimeError('packed text readback differs: %s' % key)
    return result, offsets


def credits_slot_ids(model):
    """Every parsed English credits pointer slot; NULL words are not slots."""
    return {slot.slot_id for slot in model.slots
            if slot.container == 'credits' and slot.lang == CREDITS_LANG}


def validate_targets(model, targets, dialogue=False, hud=False, credits=False, briefing=False):
    slots = {slot.slot_id: slot for slot in model.slots}
    selected = {}
    for key in targets:
        slot = slots.get(key)
        menu = slot is not None and slot.container == 'menu' and slot.index in MENU_INDICES
        portrait = dialogue and key in DIALOGUE_SLOTS and slot is not None
        tutorial = hud and key in HUD_SLOTS and slot is not None
        roll = credits and slot is not None and slot.container == 'credits' \
            and slot.lang == CREDITS_LANG
        default = briefing and slot is not None and slot.container == 'menu' \
            and slot.index in BRIEFING_MENU_INDICES and slot.lang == BRIEFING_MENU_LANG
        if not (menu or portrait or tutorial or roll or default):
            raise RuntimeError('not an admitted research consumer slot: %s' % key)
        selected[key] = slot
    if credits:
        missing = credits_slot_ids(model) - set(targets)
        if missing:
            raise RuntimeError('credits mode covers every English credits slot; missing: %s'
                               % sorted(missing, key=lambda k: int(k.rsplit(':', 1)[1])))
    if not selected:
        raise RuntimeError('no research pointer replacements')
    return selected


def read_slot_text(data, slot, pool_end_file_offset):
    if slot.ptr != text.BUS_BASE + slot.string_off:
        raise RuntimeError('slot bus pointer and file offset disagree')
    return decode_text(data, slot.string_off, pool_end_file_offset)


def _run(argv):
    result = subprocess.run([str(v) for v in argv], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('%s failed:\n%s%s' % (argv[0], result.stdout, result.stderr))
    return result.stdout


def allocation(append_rom=False):
    """(kind, file start, file end) of the research allocation for this build."""
    kind = 'appended-suffix' if append_rom else 'original-lease'
    start, end = ALLOCATIONS[kind]
    return kind, start, end


def validate_elf(data, start=LEASE_START, end=LEASE_END):
    """Reject writable storage and loadable sections outside `[start, end)` (file offsets)."""
    if not (0 <= start < end <= text.ROM_WINDOW):
        raise RuntimeError('allocation bounds 0x%X..0x%X leave the cart window' % (start, end))
    if len(data) < 52 or data[:6] != b'\x7fELF\x01\x01' or struct.unpack_from('<H', data, 18)[0] != 40:
        raise RuntimeError('expected little-endian ARM ELF32')
    off = struct.unpack_from('<I', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 46)
    if size != 40 or not count or off + size*count > len(data):
        raise RuntimeError('invalid ELF section table')
    sections = []
    for i in range(count):
        row = struct.unpack_from('<10I', data, off+i*size)
        flags, address, length = row[2], row[3], row[5]
        if length and flags & 1:
            raise RuntimeError('writable ELF section forbidden')
        if length and flags & 2:
            if not text.BUS_BASE+start <= address < address+length <= text.BUS_BASE+end:
                raise RuntimeError('allocated ELF section outside research allocation '
                                   '0x%08X..0x%08X' % (text.BUS_BASE+start, text.BUS_BASE+end))
            sections.append({'address': address, 'bytes': length, 'flags': flags})
    if not sections:
        raise RuntimeError('ELF has no payload sections')
    return sections


def _has_control_expansion(value):
    """LF/CR/control bytes, or a literal `@d` the codec turns into a control token."""
    if any(ord(ch) < 32 or ord(ch) == 0x7F for ch in value):
        return True
    return any(value[i] == '@' and ord(value[i+1]) in codec.CONTROL_DIGITS
               for i in range(len(value)-1))


def _label_width(rom, value, large, limit=224):
    if _has_control_expansion(value):
        raise RuntimeError('research direct-renderer labels must be single-line printable '
                           'text without control expansions')
    metrics = {g.codepoint: g.advance for g in large}
    width = 0
    for token in codec.decode_tokens(codec.encode_text(value), codec.MODE_KOREAN_PAIR):
        if token.kind in (codec.KIND_END, codec.KIND_CONTROL):
            continue
        if token.kind == codec.KIND_HANGUL:
            width += metrics[0xAC00+token.glyph-0x100]
        else:
            char = token.glyph
            if rom[0xBD3165+char] & 2:
                char -= 32
            raw = rom[0x83F4D0+char-32]+2
            width += raw + (raw & 1)
    if limit is not None and width > limit:
        raise RuntimeError('research label exceeds %d pixels: %d' % (limit, width))
    return width


def credits_widths(rom, targets, selected, large):
    """Large-font pixel width of every credits target; one error names every offender."""
    widths, bad = {}, []
    for key, slot in selected.items():
        if slot.container != 'credits':
            continue
        value = targets[key]
        if _has_control_expansion(value):
            bad.append('%s: control expansion unsupported by the direct credits renderer' % key)
            continue
        width = _label_width(rom, value, large, limit=None)
        widths[key] = width
        if width > CREDITS_MAX_WIDTH:
            bad.append('%s: %d px > %d' % (key, width, CREDITS_MAX_WIDTH))
    if bad:
        raise RuntimeError('credits targets refused (x=%d, screen %d): %s'
                           % (CREDITS_X, CREDITS_SCREEN_WIDTH, '; '.join(bad)))
    return widths


def linker_script(start=LEASE_START, end=LEASE_END):
    """The one linker script, placed at the bus address of `[start, end)`."""
    if not (0 <= start < end <= text.ROM_WINDOW):
        raise RuntimeError('allocation bounds 0x%X..0x%X leave the cart window' % (start, end))
    return '''ENTRY(gta_hook_draw_left)
SECTIONS {
 . = 0x%08X;
 .text : { *(.text*) *(.rodata*) }
 .fontpack ALIGN(4) : { *(.fontpack) }
 .data : { *(.data*) }
 .bss (NOLOAD) : { *(.bss*) *(COMMON) }
 /DISCARD/ : { *(.comment) *(.ARM.attributes) *(.ARM.exidx*) *(.eh_frame*) }
}
ASSERT(SIZEOF(.data) == 0, "Unexpected writable data")
ASSERT(SIZEOF(.bss) == 0, "Unexpected BSS")
ASSERT(. <= 0x%08X, "Research allocation overflow")
''' % (text.BUS_BASE+start, text.BUS_BASE+end)


def hook_bytes(target, size):
    """Full 32-bit literal veneer for a displaced Thumb prologue.

    Three sizes with three different stack contracts at the hooked entry:

    8   `ldr r3,[pc]; bx r3; .word target|1`. r3 is clobbered and nothing is
        pushed: the target runs on the caller's SP exactly as the original
        would, so it suits routines with at most three register arguments.
    12  `push {r3}; ldr r3,[pc,#4]; bx r3; nop; .word target|1`. r3 IS the
        fourth argument, so it is parked on the stack before the literal
        load. The target entry stub (gta_briefing_legacy.S draw entry) must
        FIRST `pop {r3}` to restore both the argument and the original SP
        before it captures the caller SP/LR; the target sees SP-4 on entry.
    16  `push {r3}; ldr r3,[pc,#8]; mov r12,r3; pop {r3}; bx r12; nop;
        .word target|1`. r3 is preserved by the veneer itself and SP is back
        to the caller's value before the jump, at the cost of r12 (the HUD
        entry does not use it). Unlike the 12-byte form the target has no
        pop obligation.

    The literal carries any bus address, so a 0x09xxxxxx target in the
    appended window needs no different ABI.
    """
    if not text.BUS_BASE <= target < text.BUS_BASE+text.ROM_WINDOW:
        raise RuntimeError('hook target 0x%08X leaves the cart window' % target)
    if size == 8:
        return struct.pack('<HHI', 0x4B00, 0x4718, target | 1)
    if size == 12:
        return struct.pack('<4HI', 0xB408, 0x4B01, 0x4718, 0x46C0, target | 1)
    if size == 16:
        return struct.pack('<6HI', 0xB408, 0x4B02, 0x469C, 0xBC08, 0x4760, 0x46C0, target | 1)
    raise RuntimeError('unsupported hook entry size')


def hook_literal(veneer):
    """The `target|1` word every veneer size ends with."""
    if len(veneer) not in (8, 12, 16):
        raise RuntimeError('unsupported hook entry size')
    return struct.unpack_from('<I', veneer, len(veneer)-4)[0]


def briefing_sites(briefing):
    """(hooks, frame patches) the briefing flag adds; nothing when disabled."""
    if not briefing:
        return (), ()
    return BRIEFING_HOOKS, BRIEFING_FRAME_PATCHES


def check_frame_preconditions(rom, patches):
    """Every frame halfword must still hold its original before any is written."""
    for off, original, patched, name in patches:
        if len(original) != len(patched):
            raise RuntimeError('frame patch %s changes length' % name)
        if rom[off:off+len(original)] != original:
            raise RuntimeError('frame precondition mismatch: %s at 0x%X' % (name, off))


def apply_frame_patches(result, patches, changes):
    """Install all frame patches into `result` and register each as an ordinary write."""
    for off, original, patched, name in patches:
        result[off:off+len(patched)] = patched
        changes.append((off, len(patched), name))


def validate_briefing_metadata(payload, payload_bus, symbols, hooks=BRIEFING_HOOKS,
                               frame_layout=BRIEFING_FRAME_LAYOUT):
    """Compiled owner metadata must agree with the source hook and frame records.

    `gta_briefing_frame_layout` is four LE u32 (frame bytes, saved source,
    ctx offset, ctx mode); `gta_briefing_prologue_expect` is one 20-byte
    (address, length, bytes[12]) struct per hook, in hook order. Missing,
    out-of-payload or differing values are refused: the C side and the ROM
    writer must describe the same five sites.
    """
    def read(name, size):
        address = symbols.get(name)
        if address is None:
            raise RuntimeError('briefing metadata symbol missing: %s' % name)
        rel = address-payload_bus
        if not 0 <= rel <= rel+size <= len(payload):
            raise RuntimeError('briefing metadata symbol leaves the payload: %s' % name)
        return payload[rel:rel+size]

    layout = struct.unpack('<4I', read(BRIEFING_FRAME_LAYOUT_SYMBOL, 16))
    if layout != tuple(frame_layout):
        raise RuntimeError('compiled briefing frame layout %r differs from %r'
                           % (layout, tuple(frame_layout)))
    raw = read(BRIEFING_PROLOGUE_SYMBOL, BRIEFING_PROLOGUE.size*len(hooks))
    for i, (off, name, expected) in enumerate(hooks):
        address, length, data = BRIEFING_PROLOGUE.unpack_from(raw, i*BRIEFING_PROLOGUE.size)
        want = (text.BUS_BASE+off, len(expected), expected.ljust(12, b'\0'))
        if (address, length, data) != want:
            raise RuntimeError('compiled briefing prologue record %d differs from %s' % (i, name))
    return {'frame_layout': list(layout), 'prologue_records': len(hooks)}


COMPILER_FLAGS = ('-mcpu=arm7tdmi', '-mthumb', '-Os', '-ffreestanding', '-fno-builtin',
                  '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', '-fstack-usage',
                  '-Wall', '-Wextra', '-Werror')
BASE_SOURCES = ('gta_codec.c', 'gta_renderer.c', 'gta_bindings.c', 'gta_legacy.S')
TILEMAP_SOURCES = ('gta_tilemap.c', 'gta_tilemap_bindings.c', 'gta_tilemap_legacy.S',
                   'gta_pager.c', 'gta_pager_bindings.c', 'gta_pager_legacy.S')
DIALOGUE_SOURCES = ('gta_dialogue.c', 'gta_dialogue_bindings.c')
HUD_SOURCES = ('gta_hud_page.c', 'gta_hud.c', 'gta_hud_bindings.c', 'gta_hud_legacy.S',
               'gta_package.c', 'gta_package_bindings.c', 'gta_package_legacy.S')
BRIEFING_SOURCES = ('gta_briefing.c', 'gta_briefing_owner.c', 'gta_briefing_bindings.c',
                    'gta_briefing_legacy.S')


def payload_sources(dialogue=False, hud=False, briefing=False, tilemap=False):
    """The one runtime source selection: base renderer plus each enabled consumer."""
    names = list(BASE_SOURCES)
    if dialogue or hud or briefing:
        names.extend(DIALOGUE_SOURCES)
    if hud:
        names.extend(HUD_SOURCES)
    if briefing:
        names.extend(BRIEFING_SOURCES)
    if tilemap:
        names.extend(TILEMAP_SOURCES)
    return [RUNTIME/name for name in names]


def compile_payload(pack, out_dir, start, end, dialogue=False, hud=False, briefing=False,
                    toolchain=DEFAULT_TOOLCHAIN, tilemap=False):
    """Compile and link the native renderer around a serialized v3 pack.

    `pack` is validated independently before any toolchain runs; `[start, end)`
    are file offsets of the allocation the payload must fit and link into;
    `out_dir` must not exist yet and is created here (compile artifacts:
    font-pack.bin, pack.S, link.ld, *.o, renderer.elf/.map/.bin). The result
    dict holds `payload` (linked bytes), `payload_bus`, `symbols`,
    `sections` (validated read-only ELF sections), `source_files`
    (path -> sha256 of every compiled source, pack.S included),
    `briefing_metadata` (compiled owner records when `briefing`, else None)
    and `out_dir`. Writable sections/BSS, unresolved symbols, payloads outside
    the allocation and a linked pack that differs from `pack` are refused.
    No ROM is involved: source authentication, hooks and pointer writes stay
    with the caller.
    """
    read_pack(pack)
    if not (0 <= start < end <= text.ROM_WINDOW):
        raise RuntimeError('allocation bounds 0x%X..0x%X leave the cart window' % (start, end))
    alloc_size = end-start
    if len(pack) >= alloc_size:
        raise RuntimeError('font/text pack exceeds research allocation before code')
    linker = linker_script(start, end)
    sources = payload_sources(dialogue, hud, briefing, tilemap)
    out = Path(out_dir)
    if out.exists():
        raise RuntimeError('payload output directory already exists: %s' % out)
    out.mkdir(parents=True, exist_ok=False)
    (out/'font-pack.bin').write_bytes(pack)
    pack_asm = '.section .fontpack,"a"\n.balign 4\n.global gta_font_pack\ngta_font_pack:\n.incbin %s\n.global gta_font_pack_end\ngta_font_pack_end:\n' % json.dumps(str((out/'font-pack.bin').resolve()), ensure_ascii=False)
    (out/'pack.S').write_text(pack_asm)
    (out/'link.ld').write_text(linker)
    # link order is layout: base renderer, pack, then the enabled consumers
    sources.insert(len(BASE_SOURCES), out/'pack.S')
    tc = Path(toolchain)
    cc = tc/'root/usr/bin/arm-none-eabi-gcc'
    flags = ['-B', str(tc/'bin')+'/', *COMPILER_FLAGS]
    objects = []
    for source in sources:
        obj = out/(source.stem+'.o')
        _run([cc, *flags, '-c', source, '-o', obj])
        objects.append(obj)
    elf = out/'renderer.elf'
    _run(['arm-none-eabi-ld', '-T', out/'link.ld', '-Map', out/'renderer.map', '-o', elf, *objects])
    sections = validate_elf(elf.read_bytes(), start, end)
    if _run(['arm-none-eabi-nm', '-u', elf]).strip():
        raise RuntimeError('unresolved native symbols')
    symbols = {}
    for line in _run(['arm-none-eabi-nm', '-n', elf]).splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    payload_path = out/'renderer.bin'
    _run(['arm-none-eabi-objcopy', '-O', 'binary', elf, payload_path])
    payload = payload_path.read_bytes()
    if len(payload) > alloc_size:
        raise RuntimeError('linked payload exceeds research allocation')
    payload_bus = text.BUS_BASE+start
    for name in ('gta_font_pack', 'gta_font_pack_end'):
        if name not in symbols:
            raise RuntimeError('linked payload lacks symbol: %s' % name)
    pack_relative = symbols['gta_font_pack']-payload_bus
    if not 0 <= pack_relative <= pack_relative+len(pack) <= len(payload):
        raise RuntimeError('linked font pack symbol leaves the payload')
    if payload[pack_relative:pack_relative+len(pack)] != pack:
        raise RuntimeError('linked font pack differs from serialized bytes')
    if symbols['gta_font_pack_end']-symbols['gta_font_pack'] != len(pack):
        raise RuntimeError('linked pack length differs')
    briefing_metadata = validate_briefing_metadata(payload, payload_bus, symbols) if briefing else None
    return {'payload': payload, 'payload_bus': payload_bus, 'symbols': symbols,
            'sections': sections,
            'source_files': {str(s): sha(s.read_bytes()) for s in sources},
            'briefing_metadata': briefing_metadata, 'out_dir': out}


def build_probe(rom, out_dir, targets, fonts_dir, extra_glyphs=(), toolchain=DEFAULT_TOOLCHAIN,
                dialogue=False, hud=False, credits=False, append_rom=False, briefing=False):
    """Build a real, guarded drawing probe. The output directory must be new.

    `briefing=True` hooks the briefing screen owner (three entries) and grows
    its stack frame by 8 bytes through two halfword patches that are checked
    and installed together; disabled, all five sites stay untouched.

    `append_rom=False` (default) places the payload in the zero research lease
    inside the 16 MiB source. `append_rom=True` leaves the whole original tail
    untouched and appends a 16 MiB suffix (payload + zero filler) so the output
    is exactly 32 MiB; the suffix is authenticated as one append declaration.
    Both paths take the same strict 16 MiB hash-pinned source and admit the
    same narrow research slots; neither is production ownership proof.
    """
    text.check_source(rom)
    model = text.parse_gta_advance(rom)
    selected = validate_targets(model, targets, dialogue, hud, credits, briefing)
    briefing_hooks, frame_patches = briefing_sites(briefing)
    hooks = HOOKS + ((DIALOGUE_HOOK,) if dialogue else ()) + ((HUD_HOOK, PACKAGE_HOOK) if hud else ()) \
        + briefing_hooks
    kind, alloc_start, alloc_end = allocation(append_rom)
    alloc_size = alloc_end-alloc_start
    output_size = alloc_end if append_rom else text.SOURCE_SIZE
    if not append_rom and any(rom[LEASE_START:LEASE_END]):
        raise RuntimeError('research lease no longer has its exact zero precondition')
    for off, name, expected in hooks:
        if rom[off:off+len(expected)] != expected:
            raise RuntimeError('hook precondition mismatch: %s' % name)
    check_frame_preconditions(rom, frame_patches)
    wanted = set(extra_glyphs) | {ord(ch) for value in targets.values() for ch in value
                                if 0xAC00 <= ord(ch) <= 0xD7A3}
    fonts_dir = Path(fonts_dir)
    small_font, small_prov = font.load_pinned_bdf(fonts_dir/'Galmuri7.bdf')
    large_font, large_prov = font.load_pinned_bdf(fonts_dir/'Galmuri11-Bold.bdf', fonts_dir/'large-font-provenance.json')
    small = font.build_glyph_set(small_font, wanted)
    large = font.build_outlined_large_glyph_set(large_font, wanted, font_source='Galmuri11-Bold.bdf')
    widths = {key: _label_width(rom, value, large) for key, value in targets.items()
              if selected[key].container == 'menu'}
    widths.update(credits_widths(rom, targets, selected, large))
    if any('\n' in targets[key] or '\r' in targets[key] for key in targets if key in DIALOGUE_SLOTS):
        raise RuntimeError('research dialogue contract forbids hard linebreaks')
    pack, offsets = make_pack(small, large, targets)
    if len(pack) >= alloc_size:
        raise RuntimeError('font/text pack exceeds research allocation before code')
    compiled = compile_payload(pack, out_dir, alloc_start, alloc_end, dialogue=dialogue, hud=hud,
                               briefing=briefing, toolchain=toolchain)
    out = compiled['out_dir']
    payload, payload_bus, symbols = compiled['payload'], compiled['payload_bus'], compiled['symbols']
    sections, briefing_metadata = compiled['sections'], compiled['briefing_metadata']
    result = bytearray(rom)
    changes = []
    if append_rom:
        suffix = payload + bytes(alloc_size-len(payload))
        append = ew.AppendDeclaration(alloc_end, APPEND_OWNER, expected_sha256=sha(suffix))
        protected = [(0, 0xC0, 'GBA header'),
                     (ORIGINAL_TAIL_START, text.SOURCE_SIZE-ORIGINAL_TAIL_START,
                      'whole original tail: libc fields, guard and unused lease')]
    else:
        suffix, append = b'', None
        result[alloc_start:alloc_start+len(payload)] = payload
        changes.append((alloc_start, len(payload), 'research-native-renderer-and-pack'))
        protected = [(0, 0xC0, 'GBA header'),
                     (ORIGINAL_TAIL_START, LEASE_START-ORIGINAL_TAIL_START,
                      'libc fields and guard')]
    for off, name, expected in hooks:
        target = symbols[name]
        if not payload_bus <= target < payload_bus+len(payload):
            raise RuntimeError('hook target leaves linked payload')
        result[off:off+len(expected)] = hook_bytes(target, len(expected))
        changes.append((off, len(expected), name))
    apply_frame_patches(result, frame_patches, changes)
    for key, slot in selected.items():
        address = symbols['gta_font_pack']+offsets[key]
        if not payload_bus <= address < payload_bus+len(payload):
            raise RuntimeError('target string pointer leaves linked payload: %s' % key)
        struct.pack_into('<I', result, slot.word_off, address)
        changes.append((slot.word_off, 4, key))
    if any(off+length > text.SOURCE_SIZE for off, length, _ in changes):
        raise RuntimeError('ordinary write leaves the raw source')
    plan = ew.plan_from_writes(rom, changes, protected, append=append)
    output = bytes(result)+suffix
    if len(output) != output_size:
        raise RuntimeError('output is %d bytes, allocation expects %d' % (len(output), output_size))
    findings = plan.verify(rom, output)
    if findings:
        raise RuntimeError('write plan failed: %s' % [f.as_dict() for f in findings])
    parsed = text.parse_gta_advance_output(output, output_size)
    original_values = {s.slot_id: model.strings[s.ptr] for s in model.slots}
    for slot in parsed.slots:
        if slot.slot_id in targets:
            value = read_slot_text(output, slot, symbols['gta_font_pack_end']-text.BUS_BASE)
            if value != targets[slot.slot_id]:
                raise RuntimeError('ROM text readback differs')
        elif parsed.strings[slot.ptr] != original_values[slot.slot_id]:
            raise RuntimeError('unassigned text changed: %s' % slot.slot_id)
    if [(n.slot_id, n.word_off) for n in parsed.null_words] != \
            [(n.slot_id, n.word_off) for n in model.null_words]:
        raise RuntimeError('credits NULL words changed')
    if len(parsed.slots) != len(model.slots):
        raise RuntimeError('slot census changed')
    for off, name, expected in hooks:
        if hook_literal(output[off:off+len(expected)]) != (symbols[name] | 1):
            raise RuntimeError('hook literal readback differs: %s' % name)
    for off, original, patched, name in frame_patches:
        if output[off:off+len(patched)] != patched:
            raise RuntimeError('frame patch readback differs: %s' % name)
    for off, original, patched, name in (() if briefing else BRIEFING_FRAME_PATCHES):
        if output[off:off+len(original)] != original:
            raise RuntimeError('frame site changed without briefing: %s' % name)
    report = {'source_sha256': sha(rom), 'output_sha256': sha(output), 'output_bytes': len(output),
              'raw_source_bytes': len(rom),
              'allocation': {'kind': kind, 'file_start': alloc_start, 'file_end': alloc_end,
                             'bus_start': text.BUS_BASE+alloc_start,
                             'bus_end': text.BUS_BASE+alloc_end,
                             'append_rom': append_rom, 'suffix_bytes': len(suffix),
                             'suffix_sha256': sha(suffix) if append_rom else None,
                             'append_owner': APPEND_OWNER if append_rom else None,
                             'mirror_behavior_runtime': 'NOT_RUN',
                             'expanded_production_validated': False},
              'payload_bytes': len(payload), 'glyph_count': len(small), 'targets': targets,
              'pack_bytes': len(pack), 'pack_version': PACK_VERSION,
              'glyph_storage': {'style': 'lossless-ink-mask',
                                'small_bytes_per_glyph': SMALL_MASK_BYTES,
                                'large_bytes_per_glyph': LARGE_MASK_BYTES,
                                'stored_bytes': len(small)*(SMALL_MASK_BYTES+LARGE_MASK_BYTES),
                                'expanded_bytes': len(small)*(SMALL_CELL_BYTES+LARGE_CELL_BYTES),
                                'small_style': SMALL_STYLE_NAME,
                                'large_style': LARGE_STYLE_NAME,
                                'large_style_id': font.LARGE_STYLE_OUTLINED,
                                'large_baseline_row': font.LARGE_OUTLINED_BASELINE_ROW,
                                'large_x_shift': font.LARGE_OUTLINED_X_SHIFT,
                                'large_extra_advance': font.LARGE_OUTLINED_EXTRA_ADVANCE,
                                'large_advances': sorted({g.advance for g in large}),
                                'lossless_against': 'outlined cells from build_outlined_large_glyph_set (a user-requested style change, not the v2 solid cells)'},
              'target_widths': widths, 'relative_text_offsets': offsets, 'symbols': symbols,
              'sections': sections, 'source_files': compiled['source_files'],
              'font_provenance': [small_prov, large_prov], 'write_plan_findings': 0,
              'runtime': 'NOT_RUN', 'admission': 'NOT_RUN', 'release_approved': False,
              'dialogue_hook_enabled': dialogue,
              'hud_hook_enabled': hud,
              'credits_enabled': credits,
              'briefing_enabled': briefing,
              'briefing_hooks': [{'file_offset': off, 'bus': text.BUS_BASE+off, 'symbol': name,
                                  'bytes': len(expected), 'target': symbols[name]}
                                 for off, name, expected in briefing_hooks],
              'briefing_frame_patches': [{'file_offset': off, 'bus': text.BUS_BASE+off,
                                          'bytes': len(patched), 'original': original.hex(),
                                          'patched': patched.hex(), 'name': name}
                                         for off, original, patched, name in frame_patches],
              'briefing_frame_layout': briefing_metadata,
              'briefing_runtime': 'NOT_RUN',
              'credits_layout': CREDITS_LAYOUT if credits else None,
              'credits_slots': sorted(k for k, s in selected.items() if s.container == 'credits'),
              'credits_null_words': len(model.null_words),
              'limitations': ['Research allocation only; not whole-game ownership proof',
                              'Appended 32 MiB output: 0x09 window mapping/mirror behaviour NOT_RUN on hardware or emulator; never expanded-production validated',
                              'Only explicitly allowed menu/portrait/tutorial/credits/briefing-default probe slots; other consumers are not admitted',
                              'Briefing: three owner hooks and a 288 -> 296 byte frame growth are byte-checked at build time only; the screen, its history substitution and the extended frame are NOT_RUN',
                              'Credits: static large-font width bound only; scrolling/layout runtime not verified',
                              'Mask storage is 8x smaller than raw cells; full-corpus capacity, HUD, voice and build admission remain unproven']}
    (out/'research.gba').write_bytes(output)
    plan.save(out/'write-plan.json')
    (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    return report
