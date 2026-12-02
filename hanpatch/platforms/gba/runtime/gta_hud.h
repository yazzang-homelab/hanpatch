/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- gameplay HUD
 * text slice (native page renderer on top of the gta_hud_page planner).
 *
 * Replacement for the original HUD text routine 0x0802E04C
 *   const uint8_t *hud_text(uint32_t aux [r0], const uint8_t *src [r1],
 *                           uint32_t alt [r2], uint8_t *style [r3])
 * which lays out ONE page of 8x8 4bpp text into the HUD map and glyph cache
 * and returns where the next page starts (NULL = dismiss). Only strings
 * whose pointer lies inside the font/text pack's KO text interval, or inside
 * the package counter buffer while its provenance tag matches its bytes
 * (gta_package.h, via gta_bind_hud_ram_bound), are rendered here; every other pointer is forwarded, all four arguments
 * untouched, to the ORIGINAL routine through gta_hud_legacy.S
 * (gta_legacy_hud_tramp). The pack is validated FIRST, so a broken pack is
 * a fault even for a legacy string.
 *
 * Hook front (16 bytes, applied and byte-verified by the parent; r3 is the
 * fourth argument and must survive):
 *   push {r3}; ldr r3,[pc,#8]; mov ip,r3; pop {r3}; bx ip; nop; .word target|1
 * The original 16-byte prologue (F0B5 5746 4E46 4546 E0B4 FCB0 071C 61AC:
 * push {r4-r7,lr}; mov r7,sl; mov r6,r9; mov r5,r8; push {r5-r7};
 * sub sp,#496; adds r7,r0,#0; add r4,sp,#388 -- SP-relative, not
 * PC-relative) is re-executed by the trampoline, which then jumps to
 * 0x0802E05D with r3 preserved via IP. gta_hud_prologue_expect carries the
 * 16 bytes for the parent's pre-hook comparison.
 *
 * KO page contract (declared, every number is the original's)
 *   geometry   width  = alt ? 25 : aux ? 21 : 28 cells per row
 *              margin = alt ? 4  : aux ? 8  : 1  map columns
 *              at most 8 rows, 47 cache slots (gta_hud_page.h)
 *   input      leading 0x09 / 0x0A / 0x0D / 0x20 are skipped (original
 *              predicate at 0x0802DDE0). A NUL there returns NULL
 *              (dismissal) and writes nothing. '@0' '@8' '@9' reset the
 *              style to 0; '@1'..'@4' are icons (planner). Ordinary bytes go
 *              through the original mapper 0x0802DD2C (index 0..71 or -1:
 *              -1 is a blank spacing cell).
 *   percent    '%' text is expanded with gta_dialogue_substitute (270-byte
 *              cap, faults on overflow / malformed). The expanded text MUST
 *              fit one whole page or the call faults (GTA_FAULT_HUD_PAGE)
 *              BEFORE any VRAM write; a successful expanded page returns
 *              src + strlen(src) (the original's NUL). Text without '%' is
 *              rendered from ROM directly.
 *   state      [0x02026B88] (the original's stored input source) is set to
 *              `src` through gta_bind_hud_source_set; *style receives the
 *              planner's next_style. Nothing else is touched.
 *   return     page end -> src + next_off (pointing at the NUL after the
 *              last non-empty page); a further page -> src + next_off.
 *   preflight  every cache key is resolved and validated (kind, index,
 *              style, cache bounds, pack glyph) before the first VRAM write,
 *              so a failure leaves the HUD untouched.
 *   clear      8 rows x 30 map entries from 0x06009B00, 64-byte row pitch,
 *              value 0xF0E8; then 192 contiguous halfwords from 0x06009B40
 *              with 0xF0E8 (the original does both).
 *   layout     row r of the plan lands at
 *                0x06009B00 + 2*margin + 64*(r + (8 - rows)/2)
 *                          + 2*((width - row_cells[r])/2)
 *              row_cells[r] entries: blank -> 0xF13D, slot s ->
 *              0xF000 | (0x10E + s). Everything else stays 0xF0E8.
 *   cache      slot s tile = 0x0600A1C0 + 32*s, 8 x 32-bit row writes.
 *              kind 1 (mapper glyph)  ROM 0x083478D8 + 32*index (4bpp)
 *              kind 2 (Hangul)        gta_pack_expand_glyph(small): 64 indices
 *                                     -> nibbles ink 2 -> 3, shadow 1 -> 1,
 *                                     0 -> 0, packed low nibble first
 *              kind 3 (icon)          glyph = (lang << 8) | digit,
 *                                     ROM 0x08346D78 + 32*(4*lang + digit-1)
 *              style: 1 -> nibble 3 becomes 6; other non-zero -> 2; 0 as is.
 *
 * Bindings (gta_hud_bindings.c in production, host harness in tests).
 */
#ifndef GTA_HUD_H
#define GTA_HUD_H

#include <stdint.h>
#include "gta_renderer.h"
#include "gta_hud_page.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_HUD_MAP_BASE        0x06009B00u
#define GTA_HUD_MAP_ROW_BYTES   64u
#define GTA_HUD_MAP_CLEAR_ROWS  8u
#define GTA_HUD_MAP_CLEAR_COLS  30u
#define GTA_HUD_MAP_EXTRA_BASE  0x06009B40u
#define GTA_HUD_MAP_EXTRA_COUNT 192u
#define GTA_HUD_MAP_EMPTY       0xF0E8u
#define GTA_HUD_MAP_BLANK       0xF13Du
#define GTA_HUD_MAP_TILE_BASE   0x10Eu   /* slot s -> 0xF000 | (0x10E + s) */
#define GTA_HUD_MAP_PAL         0xF000u
#define GTA_HUD_CACHE_BASE      0x0600A1C0u
#define GTA_HUD_TILE_BYTES      32u
#define GTA_HUD_MAPPER_MAX      71u
#define GTA_HUD_ICON_PER_LANG   4u
#define GTA_HUD_LANGUAGE_COUNT  5u
#define GTA_HUD_KO_INK_NIBBLE   3u
#define GTA_HUD_KO_SHADOW_NIBBLE 1u
#define GTA_HUD_STYLE1_NIBBLE   6u
#define GTA_HUD_STYLEN_NIBBLE   2u
#define GTA_HUD_PROLOGUE_BYTES  16u

/* fault codes (renderer 1..8, dialogue 16..19) */
#define GTA_FAULT_HUD_PLAN   20 /* planner refused the KO text (mapper, width, ...) */
#define GTA_FAULT_HUD_PAGE   21 /* expanded '%' text does not fit one page */
#define GTA_FAULT_HUD_KEY    22 /* cache key kind/index/style/slot out of range */

struct gta_hud_prologue {
    uint32_t address;
    uint8_t  bytes[GTA_HUD_PROLOGUE_BYTES];
};
extern const struct gta_hud_prologue gta_hud_prologue_expect[1];

/* ---- bindings ---------------------------------------------------------- */
uint32_t gta_bind_hud_language(void);                 /* 0x0805E324 */
int32_t  gta_bind_hud_map_byte(uint32_t byte);        /* 0x0802DD2C: 0..71 or -1 */
const uint8_t *gta_bind_hud_glyph_cell(uint32_t index); /* 0x083478D8 + 32*index */
const uint8_t *gta_bind_hud_icon_cell(uint32_t index);  /* 0x08346D78 + 32*index */
void     gta_bind_hud_map16(uint32_t addr, uint32_t value);  /* VRAM halfword */
void     gta_bind_hud_tile32(uint32_t addr, uint32_t value); /* VRAM word */
void     gta_bind_hud_source_set(const uint8_t *src);        /* [0x02026B88] */
const uint8_t *gta_bind_hud_legacy(uint32_t aux, const uint8_t *src,
                                   uint32_t alt, uint8_t *style); /* trampoline */
/* Bytes from a non-pack `src` to the end of a sealed Korean RAM line
 * (gta_package.h: tag matches the buffer's current bytes), NUL included;
 * 0 = not Korean, forward to the original. */
uint32_t gta_bind_hud_ram_bound(const uint8_t *src);

/* ---- algorithms (host-testable) ---------------------------------------- */
/* Resolve one planner cache key into its styled 4bpp tile (8 words, one per
 * row). Returns 0 or -(GTA_FAULT_*) without calling the fault binding. */
int32_t gta_hud_resolve_key(const struct gta_pack_view *v, uint32_t key,
                            uint32_t out[8]);
/* Hook export replacing 0x0802E04C. Faults call gta_bind_fault; when that
 * binding returns (host) the hook returns NULL after writing nothing. */
const uint8_t *gta_hook_hud_text(uint32_t aux, const uint8_t *src,
                                 uint32_t alt, uint8_t *style);

#ifdef __cplusplus
}
#endif

#endif /* GTA_HUD_H */
