/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- DRAWING / METRICS
 * slice only.
 *
 * What this layer is
 *   Glyph width / glyph draw / left-center-right string draw / whole-string
 *   width for two text sources:
 *     - legacy byte strings (English ROM text, RAM-built menu/HUD strings):
 *       routed to the ORIGINAL game routines, unchanged behaviour;
 *     - Korean pair-encoded strings living in the ONE text interval that the
 *       serialized font/text pack carries INSIDE ITSELF, or passed through
 *       the explicit span API with GTA_MODE_KOREAN_PAIR.
 *   Text-source routing is by pointer interval only: a string pointer is
 *   Korean iff it points inside the pack's own text interval (provable from
 *   the pack pointer and the binding-supplied pack length, never from a
 *   self-declared absolute address). There is no encoding sniffing: a RAM
 *   string (menu formatter output, HUD, credits 0xF6) is always legacy
 *   unless a caller uses gta_span_* with an explicit mode. Consequence,
 *   documented as a limit: Korean text produced into RAM by any original
 *   producer is NOT rendered as Korean by the hook exports below.
 *
 * What this layer is NOT
 *   - not the dialogue/pagination/substitution bridge (later slice; nothing
 *     for message IDs is declared here on purpose);
 *   - not the gameplay HUD (separate 4bpp renderer with its own glyph cache);
 *   - not a ROM patch: no hook is applied, no payload address is chosen, no
 *     RAM global is reserved. `gta_font_pack` / `gta_font_pack_end` are
 *     extern symbols the later pack builder defines from real bytes; this
 *     slice has no placeholder pack.
 *
 * Fail-closed rule
 *   Every hook export and span entry validates the pack FIRST. An invalid
 *   pack is a fault even for a legacy string: a broken pack is never turned
 *   into "everything is legacy" by gta_pack_owns() returning 0.
 *
 * Original routines consumed (Thumb, pristine BGTE
 * sha256 215c574d5afbda0aadbf89dc76b765cfaaeb35953eab63f7687d8bfe8a8e0f4d)
 *   0x08063B28 blit_cell8(dst_tile, x_in_tile, cell64, tile_col)
 *              8bpp 8x8 cell copy with x offset spill into the next tile;
 *              pixel byte 0 = transparent, else byte + [0x02036318].
 *              tile_col must satisfy -2 < tile_col <= 29 or it draws nothing.
 *   0x08063C70 draw_glyph(byte, x, y)      -- unchanged, called directly
 *   0x08063FAC draw_left(str, x, y)        -- trampolined (legacy);
 *              RETURNS the final x cursor in r0 (0x0806401C mov r0,r6).
 *              The hook export and the binding preserve that return.
 *   0x08064028 draw_center(str, x, y)      -- trampolined (legacy), return
 *              value unspecified, treated as void
 *   0x080640B0 draw_right(str, x, y)       -- trampolined (legacy), void
 *   0x08064134 glyph_width(byte)           -- first 8 bytes contain a
 *              branch: NOT trampolined, reimplemented exactly in C
 *              (0x92 -> 0x27, toupper remap, index byte-32 (< 0 => 0),
 *              width table 0x02036314 byte + 2 rounded up to even)
 *   0x08064174 string_width(str)           -- reimplemented exactly in C:
 *              sums glyph widths, "@0"/"@8"/"@9" skip both bytes; LF/CR
 *              have index < 0 in the table and therefore width 0.
 *   0x0806DAD4 toupper_remap(byte)         -- table 0x08BD3165, byte & 0x02
 *              set => byte - 32
 *   Font globals (written by 0x08063F5C / 0x08063F9C):
 *     0x02036308 cell base   (small: id*64, large: id*256)
 *     0x0203630C tiles per row
 *     0x02036310 destination tile base (8bpp, 64 B per tile)
 *     0x02036314 width table pointer (indexed by byte-32)
 *     0x02036318 colour offset added to non-zero pixel bytes
 *     0x0203631C small-font flag (non-zero: 8x8 cells, 8 px line;
 *                zero: 16x16 cells from four 64 B quadrants, 16 px line)
 *   Legacy glyph geometry reproduced for KO glyphs: x rounded up to even,
 *   x <= 239, -16 < x, 0 <= y <= 159, skipped when x + advance <= 0;
 *   large glyph quadrant layout cell+0x00 TL, +0x40 TR, +0x80 BL, +0xC0 BR;
 *   the right column is drawn only when advance > 8.
 *
 * Serialized pack (little-endian u32 fields; EVERY offset is relative to
 * the pack start, there are no absolute addresses and no host-size
 * pointers). The binding supplies the ACTUAL byte length of the pack
 * (production: gta_font_pack_end - gta_font_pack) and validation trusts only
 * that length; total_bytes must equal it exactly.
 *   +0x00 magic         'G','T','K','P' (0x504B5447 LE)
 *   +0x04 version       GTA_PACK_VERSION
 *   +0x08 total_bytes   == actual pack length (from the binding)
 *   +0x0C text_off      KO text pool (pair-encoded, NUL-terminated strings)
 *   +0x10 text_len      > 0; the pool is [text_off, text_off + text_len)
 *   +0x14 glyph_count   N (1..11172)
 *   +0x18 index_off     N x u16: ABSOLUTE syllable indices (U+AC00 + i),
 *                       strictly increasing, all < 11172. Lookup is a
 *                       binary search on this table; sortedness is verified
 *                       once per gta_pack_open (O(N)), never per glyph.
 *   +0x1C small_off     N x 8 B INK MASKS (GTA_SMALL_MASK_BYTES): row y is
 *                       byte y, bit (7 - x) set <=> ink at column x (MSB is
 *                       the leftmost pixel)
 *   +0x20 large_off     N x 32 B INK MASKS (GTA_LARGE_MASK_BYTES): row y is
 *                       the little-endian u16 at 2*y, bit (15 - x) set <=>
 *                       ink at column x (MSB is the leftmost pixel)
 *   +0x24 small_adv_off N x u8 small advances in PIXELS (even, 2..8)
 *   +0x28 large_adv_off N x u8 large advances in PIXELS (even, 2..16)
 *   +0x2C header end (GTA_PACK_HEADER_BYTES)
 *   All six intervals (text, index, small, large, small_adv, large_adv)
 *   must lie inside [header end, total_bytes) and must not overlap one
 *   another. Pack advances are final pixel advances: the legacy +2 /
 *   round-to-even bias is never applied to them.
 *
 * Version 3 -- lossless mask storage, OUTLINED large style (versions 1 and
 * 2 are REFUSED; there is no compatibility path)
 *   The pack stores ink (small) / body (large) bits only; the styled 8bpp
 *   cells the original blitter consumes are expanded on the caller's stack
 *   at draw time by gta_pack_expand_glyph, byte-for-byte identical to the
 *   raw cells the font builders produce (the exporter proves this per glyph
 *   before it writes a pack). The two shipped styles are the ONLY ones
 *   expressible:
 *     small (Galmuri7, unchanged since v2):
 *         0 transparent, 2 ink, 1 shadow at (+1,0), (0,+1), (+1,+1) of every
 *         ink pixel that is not itself ink.
 *     large (Galmuri11 Bold, user-requested OUTLINED style; this is a style
 *         change from the v2 SOLID cells, not an equivalence with them):
 *         0 transparent, 1 bright BODY (= the mask bits), 8 RING at every
 *         8-neighbour of a body pixel that is not body, 9 black SHADOW at
 *         (+1,+1) of every body or ring pixel that is neither body nor
 *         ring. Paint priority body > ring > shadow. Expanded cell is 256 B
 *         in TL(+0x00), TR(+0x40), BL(+0x80), BR(+0xC0) quadrants.
 *   GTA_SMALL_CELL_BYTES (64) / GTA_LARGE_CELL_BYTES (256) keep meaning
 *   the EXPANDED raw cell; the serialized strides are the *_MASK_BYTES.
 *
 * Glyph mask validation (per selected glyph, on width AND draw)
 *   The mask selected for the current font size is checked before use;
 *   nothing is ever cropped, a violation is GTA_FAULT_GLYPH_CELL:
 *     - at least one mask bit; advance even and <= cell width;
 *     small: no ink in column 7 or row 7 (shadow would leave the cell);
 *            max ink x + 2 <= advance (ink column + its shadow column).
 *     large: body only inside columns 1..13 and rows 1..13 -- the ring
 *            needs one spare pixel on every side and the ring's shadow one
 *            more right/below (body at x=14 would put the ring's shadow at
 *            x=16); max body x + 3 <= advance (body, ring, shadow columns).
 *            Galmuri11 Bold with the builder's +1 x shift / baseline 14
 *            gives body x 1..11, y 3..13, painted to column 13 / row 15,
 *            advance 14.
 *
 * Faults
 *   Any invalid pack, missing glyph, bad cell, decode error or bad argument
 *   calls gta_bind_fault(code). Production (gta_legacy.S gta_fault_halt):
 *   r0 = fault code, r1 = GTA_FAULT_MAGIC, spins forever with interrupts
 *   untouched -- research execution stops visibly, no '?' glyph, no empty
 *   success. The host binding records the code and returns; every renderer
 *   entry then returns -(code) and draws nothing further.
 *
 * Hook contract (parent applies, byte-verifies, links)
 *   ARM7TDMI Thumb. Each hooked original entry is replaced by a word-aligned
 *   8-byte sequence `ldr r3,[pc,#0]; bx r3; .word target|1`; only r3 is
 *   clobbered, legal because every hooked entry has <= 3 arguments.
 *   gta_legacy.S re-executes the ORIGINAL first 8 bytes of each trampolined
 *   routine (none contains a PC-relative instruction) and jumps to entry+8.
 *   Expected original bytes are exported in gta_legacy_prologue_expect.
 *
 * Build (parent runs; printed here as the contract):
 *   TC=/mnt/ssd256/projects/gta-advance-kr/work/toolchain
 *   CC="$TC/root/usr/bin/arm-none-eabi-gcc -B $TC/bin/ -mcpu=arm7tdmi -mthumb
 *       -ffreestanding -fno-builtin -O2 -Wall -Wextra -Werror"
 *   $CC -c gta_codec.c && $CC -c gta_renderer.c && $CC -c gta_bindings.c
 *   $CC -c gta_legacy.S
 *   (link with a pack object defining gta_font_pack and gta_font_pack_end
 *    from real bytes; ROM address unapproved)
 */
#ifndef GTA_RENDERER_H
#define GTA_RENDERER_H

#include <stdint.h>
#include "gta_codec.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ---- pack layout ------------------------------------------------------- */
#define GTA_PACK_MAGIC          0x504B5447u /* "GTKP" little-endian */
#define GTA_PACK_VERSION        3u
#define GTA_PACK_HEADER_BYTES   0x2Cu
#define GTA_PACK_OFF_MAGIC      0x00u
#define GTA_PACK_OFF_VERSION    0x04u
#define GTA_PACK_OFF_TOTAL      0x08u
#define GTA_PACK_OFF_TEXT_OFF   0x0Cu
#define GTA_PACK_OFF_TEXT_LEN   0x10u
#define GTA_PACK_OFF_COUNT      0x14u
#define GTA_PACK_OFF_INDEX      0x18u
#define GTA_PACK_OFF_SMALL      0x1Cu
#define GTA_PACK_OFF_LARGE      0x20u
#define GTA_PACK_OFF_SMALL_ADV  0x24u
#define GTA_PACK_OFF_LARGE_ADV  0x28u
/* EXPANDED raw cell sizes handed to the original blitter. */
#define GTA_SMALL_CELL_BYTES    64u
#define GTA_LARGE_CELL_BYTES    256u
/* SERIALIZED per-glyph strides inside the pack (ink masks, see above). */
#define GTA_SMALL_MASK_BYTES    8u
#define GTA_LARGE_MASK_BYTES    32u
#define GTA_SMALL_CELL_WIDTH    8u
#define GTA_LARGE_CELL_WIDTH    16u
#define GTA_SMALL_SHADOW        1u   /* expanded small cell: 0 transparent, 1 shadow, 2 ink */
#define GTA_SMALL_INK           2u
#define GTA_LARGE_INK           1u   /* expanded large cell: 0 transparent, 1 body, 8 ring, 9 shadow */
#define GTA_LARGE_BODY          GTA_LARGE_INK
#define GTA_LARGE_RING          8u
/* Unselected (dim) large sheet: the original sets the cell base to
 * 0x0883F7B0 instead of 0x088314D0; per-index map measured over the shared
 * glyphs of both sheets (work/mainmenu-dim): 1->5, 8->12, 9->9, 0->0. */
#define GTA_LARGE_DIM_CELL_BASE 0x0883F7B0u
#define GTA_LARGE_DIM_BODY      5u
#define GTA_LARGE_DIM_RING      12u
#define GTA_LARGE_SHADOW        9u
/* Body bits are legal only in [GTA_LARGE_BODY_MIN, GTA_LARGE_BODY_MAX] on both axes. */
#define GTA_LARGE_BODY_MIN      1u
#define GTA_LARGE_BODY_MAX      13u

/* ---- fault codes (r0 in gta_fault_halt; negated return on host) -------- */
#define GTA_FAULT_MAGIC         0x4B4F4654u /* "KOFT", held in r1 */
#define GTA_FAULT_PACK_HEADER   1  /* NULL, magic, version, total != length, count */
#define GTA_FAULT_PACK_SPAN     2  /* an interval leaves the pack or overlaps */
#define GTA_FAULT_GLYPH_MISSING 3  /* syllable not in the glyph index */
#define GTA_FAULT_DECODE        4  /* gta_codec refused the span */
#define GTA_FAULT_ARG           5  /* NULL / inconsistent arguments */
#define GTA_FAULT_MODE          6  /* unknown text mode */
#define GTA_FAULT_GLYPH_CELL    7  /* palette / blank / advance violation */
#define GTA_FAULT_PACK_INDEX    8  /* glyph index not strictly increasing / >= 11172 */

/* ---- alignment for gta_span_draw --------------------------------------- */
#define GTA_ALIGN_LEFT    0u
#define GTA_ALIGN_CENTER  1u
#define GTA_ALIGN_RIGHT   2u

/* ---- fixed geometry ---------------------------------------------------- */
#define GTA_SCREEN_MAX_X  239
#define GTA_SCREEN_MAX_Y  159
#define GTA_GLYPH_MIN_X   (-15)  /* legacy: x > -16 */

/* Snapshot of the six original font globals 0x02036308..0x0203631C. */
struct gta_font_globals {
    uint32_t cell_base;      /* 0x02036308 */
    uint32_t tiles_per_row;  /* 0x0203630C */
    uint32_t dest_base;      /* 0x02036310 */
    const uint8_t *width_table; /* 0x02036314 (byte table, indexed by byte-32) */
    uint32_t colour_offset;  /* 0x02036318 */
    uint32_t small_font;     /* 0x0203631C, non-zero => small */
};

/* Validated view of a pack: header parsed, all intervals proven inside the
 * ACTUAL length and disjoint, index table proven sorted. Lives on the
 * caller's stack for one string operation; never cached in RAM. */
struct gta_pack_view {
    const uint8_t *pack;
    uint32_t len;          /* actual bytes supplied by the binding */
    uint32_t text_off;
    uint32_t text_len;
    uint32_t count;
    uint32_t index_off;
    uint32_t small_off;
    uint32_t large_off;
    uint32_t small_adv_off;
    uint32_t large_adv_off;
};

/* Byte-exact copy of an original routine's first 8 bytes for the parent's
 * pre-hook verification (see gta_legacy.S). */
struct gta_legacy_prologue {
    uint32_t address;
    uint8_t  bytes[8];
};
extern const struct gta_legacy_prologue gta_legacy_prologue_expect[3];

/* ---- bindings: defined by gta_bindings.c (production) or the host harness */
/* Pack start and ACTUAL byte length (production: gta_font_pack_end -
 * gta_font_pack). Returns NULL / *len = 0 when no pack is bound. */
const uint8_t *gta_bind_pack(uint32_t *len);
void     gta_bind_font_globals(struct gta_font_globals *out);
uint32_t gta_bind_toupper(uint32_t byte);           /* 0x0806DAD4 */
void     gta_bind_blit_cell8(uint32_t dst_tile, int32_t x_in_tile,
                             const uint8_t *cell64, int32_t tile_col); /* 0x08063B28 */
void     gta_bind_legacy_draw_glyph(uint32_t byte, int32_t x, int32_t y); /* 0x08063C70 */
int32_t  gta_bind_legacy_draw_left(const uint8_t *str, int32_t x, int32_t y);   /* 0x08063FAC, final x */
void     gta_bind_legacy_draw_center(const uint8_t *str, int32_t x, int32_t y); /* 0x08064028 */
void     gta_bind_legacy_draw_right(const uint8_t *str, int32_t x, int32_t y);  /* 0x080640B0 */
int32_t  gta_bind_fault(uint32_t code);             /* production never returns */

/* ---- pack access ------------------------------------------------------- */
/* Full header, interval and index validation against the ACTUAL length.
 * Returns 0 and fills *out, or -(GTA_FAULT_*) without calling fault. */
int32_t gta_pack_open(const uint8_t *pack, uint32_t len, struct gta_pack_view *out);
/* Is `str` inside the view's text interval? 0/1 (pointer arithmetic against
 * the pack start; the interval is relative, so this needs no bus address). */
int32_t gta_pack_owns(const struct gta_pack_view *v, const uint8_t *str);
/* Bytes from `str` to the end of the text interval (0 when not owned). */
uint32_t gta_pack_remaining(const struct gta_pack_view *v, const uint8_t *str);
/* Slot of syllable index (0..11171) in the glyph index, or -1 when absent.
 * Binary search; O(log N). */
int32_t gta_pack_slot(const struct gta_pack_view *v, uint32_t syllable_index);
/* Validate the ink mask + advance of `slot` for the given font size
 * (small_font non-zero => small). Returns the advance (> 0) or
 * -(GTA_FAULT_GLYPH_CELL) without calling fault. */
int32_t gta_pack_glyph_check(const struct gta_pack_view *v, int32_t slot, uint32_t small_font);
/* Expand the ink/body mask of `slot` into the styled raw 8bpp cell the
 * original blitter consumes (small: 64 B, 8x8; large: 256 B outlined cell
 * in TL/TR/BL/BR quadrants), exactly as documented above. Runs gta_pack_glyph_check first.
 * Returns the number of bytes written (64 or 256), -(GTA_FAULT_ARG) when
 * `out` is NULL or `capacity` is too small, or -(GTA_FAULT_GLYPH_CELL);
 * never calls the fault binding. Status: fully implemented and used by
 * gta_glyph_draw itself; a HUD/dialogue caller that needs real cell bytes
 * (e.g. for its own glyph cache) must use this instead of reading
 * small_off / large_off, which hold masks. */
int32_t gta_pack_expand_glyph(const struct gta_pack_view *v, int32_t slot, uint32_t small_font,
                              uint8_t *out, uint32_t capacity);

/* ---- exact legacy metrics (0x08064134 / 0x08064174 semantics) ---------- */
int32_t gta_legacy_glyph_width(uint32_t byte);
int32_t gta_legacy_string_width(const uint8_t *str);

/* ---- engine-aware glyph API (view from gta_pack_open) ------------------ */
/* Advance of one codec glyph id: bytes use the legacy table (v may be NULL),
 * ids >= 0x100 use the validated pack cell for the current font size.
 * Faults on missing glyph / bad cell; -(code) on the host. */
int32_t gta_glyph_width(const struct gta_pack_view *v, uint16_t glyph);
/* Draw one codec glyph id at (x, y) with legacy clipping. Bytes go to the
 * original draw routine; ids >= 0x100 go to the pack cells. 0 or -(code). */
int32_t gta_glyph_draw(const struct gta_pack_view *v, uint16_t glyph, int32_t x, int32_t y);

/* ---- explicit span API (mode always explicit; this is the only way a RAM
 *      string can be rendered as Korean). Both open and validate the bound
 *      pack once per call and fault when it is invalid, in every mode. ---- */
int32_t gta_span_width(const uint8_t *src, uint32_t src_len, uint8_t mode);
/* LF/CR behave as in the original draw loop: x back to the start column,
 * y += 8 (small) / 16 (large). Alignment offsets use the whole-span width
 * exactly like the originals. Stops when x passes 239 like the originals.
 * Returns the final x cursor, including negative values for fully clipped
 * text, as 0x08063FAC does. Errors invoke the fault binding (non-returning
 * in production); a returning host fault binding also yields -(code).
 * A negative cursor alone therefore must not be interpreted as a fault. */
int32_t gta_span_draw(const uint8_t *src, uint32_t src_len, uint8_t mode,
                      int32_t x, int32_t y, uint8_t align);

/* ---- hook exports (targets for the 8-byte hooks; same signatures as the
 *      originals; legacy pointers are delegated unchanged; an invalid pack
 *      faults BEFORE any routing decision) ------------------------------- */
int32_t gta_hook_string_width(const uint8_t *str);                       /* 0x08064174 */
int32_t gta_hook_draw_left(const uint8_t *str, int32_t x, int32_t y);    /* 0x08063FAC, final x */
void    gta_hook_draw_center(const uint8_t *str, int32_t x, int32_t y);  /* 0x08064028 */
void    gta_hook_draw_right(const uint8_t *str, int32_t x, int32_t y);   /* 0x080640B0 */

#ifdef __cplusplus
}
#endif

#endif /* GTA_RENDERER_H */
