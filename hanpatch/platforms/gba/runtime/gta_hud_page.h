/* GTA Advance (GBA, `BGTE`) Korean HUD text -- PAGE PLANNER core.
 *
 * Pure, freestanding page planner for the 8x8 fixed-cell HUD font. It turns
 * a bounded span of encoded source text into ONE compact page plan: a
 * row x column matrix of cache slots, the unique key set the page needs (at
 * most 47 -- the size of the original HUD glyph cache at 0x0600A1C0), and
 * where the next page starts. It is NOT a ROM hook, does not read the
 * font/text pack, does not bind to the original mapper (0x0802DD2C) or to
 * the old map bank 15, and does not render: the native 4bpp cache
 * copy/substitution pass that consumes this plan is a later, separate
 * slice. Nothing here is integrated with the original renderer.
 *
 * Inputs (all explicit; no sniffing, no globals, no allocation)
 *   - source span   src[start_off .. src_len) and the codec mode
 *                   (GTA_MODE_KOREAN_PAIR / GTA_MODE_LEGACY_BYTE, from
 *                   gta_codec.h). Tokens are decoded by gta_decode_token, so
 *                   Hangul pairs and the '@0' '@8' '@9' controls follow the
 *                   shared codec exactly.
 *   - HUD icons     '@1'..'@4' are ONE-cell icon tokens whose key is built
 *                   from the caller-supplied language index (`lang`) and the
 *                   icon digit; icons carry no style. They are recognised
 *                   here, before the codec sees the bytes (the codec keeps
 *                   '@' + other as a literal '@').
 *   - ordinary bytes (ASCII 0x01..0x7F except the ones below, and 0x80..0xFF
 *                   in LEGACY_BYTE mode) go through the caller's mapper
 *                   callback: 1 = glyph id produced (one cell, cached),
 *                   0 = unmapped (one blank spacing cell, not cached),
 *                   < 0 = GTA_HUD_ERR_MAPPER. The mapper is never called for
 *                   0x00, 0x0A, 0x0D, 0x20, control tokens or Hangul pairs.
 *   - 0x0A (LF)     hard row break. 0x0D (CR) is skipped. 0x20 is the only
 *                   soft break opportunity. Leading spaces of a row are
 *                   ignored; a space that would start past the last column
 *                   is dropped.
 *   - style         `start_style` (0..GTA_HUD_STYLE_MAX) is the style in
 *                   force at start_off. `ctrl_style[k]` (k = 0 for '@0',
 *                   1 for '@8', 2 for '@9') is either a new style value or
 *                   GTA_HUD_STYLE_KEEP (the control is consumed and changes
 *                   nothing). The meaning of each control is declared by the
 *                   caller from its own evidence, never guessed here.
 *   - width         21, 25 or 28 cells per row; at most GTA_HUD_MAX_ROWS (8)
 *                   rows per page.
 *
 * Word policy
 *   A word is a maximal run of source tokens delimited only by space, LF,
 *   the terminator or the bound. Style controls are NOT word boundaries:
 *   they are consumed inside the word and change the style of the cells
 *   that follow them (a word may thus carry several styles). Words are
 *   measured whole in cells; a pair, a control token or a word is never
 *   split. A word wider than `width` cells is GTA_HUD_ERR_UNBREAKABLE (never
 *   truncated). A word that does not fit the current row moves to the next
 *   row. When rows are exhausted, or placing the word would need more than
 *   47 unique cache keys, the page ends BEFORE that word: next_off is the
 *   word's first byte and next_style the style in force there (controls
 *   inside the deferred word are rolled back with it). If that word alone
 *   needs more than 47 keys the result is GTA_HUD_ERR_WORD_CACHE. Every
 *   successful call either sets end_reached or returns next_off > start_off.
 *
 * Cache keys (uint32_t; distinct kinds can never alias)
 *   bits 31..28 kind (GTA_HUD_KEY_GLYPH / GTA_HUD_KEY_HANGUL / GTA_HUD_KEY_ICON)
 *   bits 19..16 style (0 for icons)
 *   bits 15..0  glyph id (mapper glyph id, 0x100 + syllable index, or
 *               (lang << 8) | icon digit)
 *   Hangul ids >= 0x100 live in their own kind, so no Hangul id can collide
 *   with any bank/style/ASCII encoding of another kind. The renderer derives
 *   kind/style/glyph of a cell from cache_keys[cell_slots[row][col]]; a
 *   blank cell (space or unmapped byte) is GTA_HUD_NO_SLOT.
 *
 * ABI: plain C, extern, no libc, no static storage, reentrant. Compiles as
 * ARM7TDMI Thumb and as host code for ctypes tests. Return values are
 * int32_t: 0 success, < 0 an error. On error the plan is left fully zeroed
 * (rows == 0). Every array write is bounds-checked first.
 *   struct gta_hud_plan layout (all uint32_t 4-aligned, then the byte
 *   matrix): width, rows, cache_count, row_cells[8], next_off, next_style,
 *   end_reached, terminated, cache_keys[47], cell_slots[8][28].
 *   sizeof == 472 (<= GTA_HUD_PLAN_MAX_BYTES 512), alignment 4.
 */
#ifndef GTA_HUD_PAGE_H
#define GTA_HUD_PAGE_H

#include <stdint.h>
#include "gta_codec.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_HUD_WIDTH_21      21u
#define GTA_HUD_WIDTH_25      25u
#define GTA_HUD_WIDTH_28      28u
#define GTA_HUD_MAX_ROWS      8u
#define GTA_HUD_MAX_COLS      GTA_HUD_WIDTH_28
#define GTA_HUD_CACHE_SLOTS   47u
#define GTA_HUD_STYLE_MAX     15u
#define GTA_HUD_STYLE_KEEP    0xFFu
#define GTA_HUD_CTRL_COUNT    3u    /* '@0', '@8', '@9' */
#define GTA_HUD_ICON_MIN      '1'
#define GTA_HUD_ICON_MAX      '4'
#define GTA_HUD_NO_SLOT       0xFFu
#define GTA_HUD_PLAN_MAX_BYTES 512u

/* key kinds (bits 31..28) */
#define GTA_HUD_KEY_GLYPH     0x1u
#define GTA_HUD_KEY_HANGUL    0x2u
#define GTA_HUD_KEY_ICON      0x3u
#define GTA_HUD_KEY_KIND_SHIFT  28u
#define GTA_HUD_KEY_STYLE_SHIFT 16u

/* errors: codec GTA_ERR_* (-1..-9) pass through unchanged */
#define GTA_HUD_ERR_WIDTH       (-20) /* width not 21/25/28 */
#define GTA_HUD_ERR_STYLE       (-21) /* start_style or ctrl_style out of range */
#define GTA_HUD_ERR_START       (-22) /* start_off > src_len */
#define GTA_HUD_ERR_UNBREAKABLE (-23) /* one word wider than the row */
#define GTA_HUD_ERR_WORD_CACHE  (-24) /* one word needs more than 47 keys */
#define GTA_HUD_ERR_MAPPER      (-25) /* mapper callback returned < 0 */
#define GTA_HUD_ERR_BOUNDS      (-26) /* internal array bound reached */

typedef int32_t (*gta_hud_map_fn)(void *ctx, uint8_t byte, uint16_t *glyph);

struct gta_hud_request {
    const uint8_t *src;
    uint32_t src_len;
    uint32_t start_off;
    uint8_t  mode;          /* GTA_MODE_* */
    uint8_t  start_style;   /* 0..GTA_HUD_STYLE_MAX */
    uint8_t  width;         /* 21, 25 or 28 */
    uint8_t  lang;          /* language index folded into icon keys */
    uint8_t  ctrl_style[GTA_HUD_CTRL_COUNT]; /* for '@0','@8','@9' */
    uint8_t  pad;
    gta_hud_map_fn map;
    void    *map_ctx;
};

struct gta_hud_plan {
    uint32_t width;                          /* cells per row as requested */
    uint32_t rows;                           /* rows containing at least one cell */
    uint32_t cache_count;                    /* unique keys used, 0..47 */
    uint32_t row_cells[GTA_HUD_MAX_ROWS];    /* cells used per row (incl. blanks) */
    uint32_t next_off;                       /* where the next page starts */
    uint32_t next_style;                     /* style in force at next_off */
    uint32_t end_reached;                    /* 1: text ended (NUL or bound) here */
    uint32_t terminated;                     /* 1: end_reached caused by 0x00 */
    uint32_t cache_keys[GTA_HUD_CACHE_SLOTS];
    uint8_t  cell_slots[GTA_HUD_MAX_ROWS][GTA_HUD_MAX_COLS]; /* slot or NO_SLOT */
};

/* Plan one page. Returns 0 or a negative error; on error *out is zeroed. */
int32_t gta_hud_plan_page(const struct gta_hud_request *req,
                          struct gta_hud_plan *out);

/* Build a cache key exactly as the planner does (for tests / renderer). */
uint32_t gta_hud_make_key(uint32_t kind, uint32_t style, uint32_t glyph);

#ifdef __cplusplus
}
#endif

#endif /* GTA_HUD_PAGE_H */
