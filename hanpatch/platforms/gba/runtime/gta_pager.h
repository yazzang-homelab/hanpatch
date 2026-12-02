/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- two-line/zone
 * PAGER 0x0802AC6C (work/pager-2ac6c.asm, work/pager-2ac6c-contract.json).
 *
 * Original: void pager(const uint8_t *str [r0])
 *   state base B = 0x02025810.
 *   [B+0x112C] = str; [B+0x1134] = 0; [B+0x136C] = 1.
 *   return early if [0x02025800] != 0, [B+0x1358] != 0 or [B+0x1130] == str.
 *   len = number of leading non-NUL bytes, capped at 16 -> [B+0x1134].
 *   clear 16 map cells at 0x06009C9A to 0xF0E8.
 *   cells right-aligned: cursor = 0x06009C80 + (29 - len) * 2.
 *   per byte: 0xCD sets [0x02000278] = 1 before the mapper, which then
 *     resets it to 0; id = 0x0802DD2C(byte) & 0xFF; 0xFF -> cell 0xF0E8;
 *     else a per-call local slot table (<= 26 ids, slot = first index
 *     holding id, new ids appended while count <= 25): new slot copies the
 *     32-byte cell 0x08346478 + id*32 to 0x0600A1C0 + slot*32 by DMA3;
 *     cell = 0xF000 | (slot + 0x10E).
 *   epilogue: [B+0x135C] = 1; [B+0x1130] = [B+0x112C].
 *
 * Korean path (pointer inside the pack's KO text interval only): identical
 * state writes, early exits and geometry; one cell per token; ASCII via the
 * original mapper and cell sheet; Hangul via the small font mask expanded
 * to 4bpp with ink 2 -> nibble 0xD (the sheet's dominant body shade) and
 * shadow 1 -> nibble 1; space -> 0xF0E8. Controls occupy no cell. Preflight
 * before any VRAM write: every glyph exists, cell count <= 16, distinct
 * glyphs <= 26. Failure faults and writes nothing to VRAM.
 *
 * Hook: 8-byte r3-clobbering `ldr r3,[pc,#0]; bx r3; .word target|1`
 * (single argument). Original first 8 bytes F0B5 5746 4E46 4546,
 * continuation 0x0802AC75.
 */
#ifndef GTA_PAGER_H
#define GTA_PAGER_H

#include <stdint.h>
#include "gta_renderer.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_PG_STATE_BASE     0x02025810u
#define GTA_PG_OFF_STR        0x112Cu
#define GTA_PG_OFF_LAST       0x1130u
#define GTA_PG_OFF_LEN        0x1134u
#define GTA_PG_OFF_BUSY       0x1358u
#define GTA_PG_OFF_DONE       0x135Cu
#define GTA_PG_OFF_ACTIVE     0x136Cu
#define GTA_PG_GLOBAL_BLOCK   0x02025800u
#define GTA_PG_MAP_CLEAR      0x06009C9Au
#define GTA_PG_MAP_ROW        0x06009C80u
#define GTA_PG_MAP_RIGHT_COL  29u
#define GTA_PG_CLEAR_CELLS    16u
#define GTA_PG_MAX_CELLS      16u
#define GTA_PG_BLANK          0xF0E8u
#define GTA_PG_CACHE_BASE     0x0600A1C0u
#define GTA_PG_TILE_BYTES     32u
#define GTA_PG_TILE_BASE      0x10Eu
#define GTA_PG_MAX_SLOTS      26u
#define GTA_PG_KO_INK_NIBBLE  0xDu
#define GTA_PG_KO_SHADOW_NIBBLE 1u
#define GTA_PG_PROLOGUE_BYTES 8u

#define GTA_FAULT_PG_WIDTH    30 /* more than 16 cells */
#define GTA_FAULT_PG_CACHE    31 /* more than 26 distinct glyphs */

struct gta_pg_prologue {
    uint32_t address;
    uint8_t  bytes[GTA_PG_PROLOGUE_BYTES];
};
extern const struct gta_pg_prologue gta_pg_prologue_expect[1];

/* ---- bindings ---------------------------------------------------------- */
uint32_t gta_bind_pg_word(uint32_t addr);               /* RAM word read */
void     gta_bind_pg_word_set(uint32_t addr, uint32_t v);
int32_t  gta_bind_pg_map_byte(uint32_t byte);           /* 0x0802DD2C */
const uint8_t *gta_bind_pg_glyph_cell(uint32_t id);     /* 0x08346478 + 32*id */
void     gta_bind_pg_tile32(uint32_t addr, uint32_t v); /* VRAM word */
void     gta_bind_pg_map16(uint32_t addr, uint32_t v);  /* VRAM halfword */
void     gta_bind_pg_legacy(const uint8_t *str);        /* trampoline */

/* ---- hook export replacing 0x0802AC6C ---------------------------------- */
void gta_hook_pager(const uint8_t *str);

#ifdef __cplusplus
}
#endif

#endif /* GTA_PAGER_H */
