/* GTA Advance Korean text research bridge -- PRODUCTION bindings.
 *
 * Fixed-address bindings for the pristine BGTE ROM. Compiled only into the
 * ARM7TDMI Thumb payload; the host test harness supplies its own versions
 * of every gta_bind_* function instead of this file (no duplicated
 * algorithm code -- all logic lives in gta_renderer.c).
 *
 * The legacy string draw routines are hooked (their first 8 bytes are replaced by
 * the parent), so calling their ROM addresses directly would re-enter the
 * hook. They are reached through the prologue trampolines in gta_legacy.S.
 * 0x0806DAD4 and 0x08063B28 are NOT hooked and are called at their ROM
 * addresses (Thumb bit set).
 *
 * `gta_font_pack` and `gta_font_pack_end` are defined by the later pack
 * builder from real bytes (end = one past the last pack byte, so the actual
 * length is end - start and the pack never has to be trusted about its own
 * size). ROM placement is a separate, unapproved decision; nothing here
 * assumes one.
 */
#include "gta_renderer.h"

extern const uint8_t gta_font_pack[];
extern const uint8_t gta_font_pack_end[];

/* gta_legacy.S */
extern int32_t gta_legacy_draw_left_tramp(const uint8_t *str, int32_t x, int32_t y); /* final x in r0 */
extern void gta_legacy_draw_center_tramp(const uint8_t *str, int32_t x, int32_t y);
extern void gta_legacy_draw_right_tramp(const uint8_t *str, int32_t x, int32_t y);
extern void gta_fault_halt(uint32_t code); /* never returns */

#define ROM_TOUPPER    0x0806DAD4u
#define ROM_BLIT_CELL8 0x08063B28u
#define ROM_DRAW_GLYPH 0x08063C70u
#define RAM_FONT_GLOBALS 0x02036308u

typedef uint32_t (*toupper_fn)(uint32_t);
typedef void (*blit_fn)(uint32_t, int32_t, const uint8_t *, int32_t);
typedef void (*glyph_fn)(uint32_t, int32_t, int32_t);

const uint8_t *gta_bind_pack(uint32_t *len)
{
    *len = (uint32_t)((uintptr_t)gta_font_pack_end - (uintptr_t)gta_font_pack);
    return gta_font_pack;
}

void gta_bind_font_globals(struct gta_font_globals *out)
{
    const volatile uint32_t *g = (const volatile uint32_t *)RAM_FONT_GLOBALS;
    out->cell_base     = g[0];
    out->tiles_per_row = g[1];
    out->dest_base     = g[2];
    out->width_table   = (const uint8_t *)(uintptr_t)g[3];
    out->colour_offset = g[4];
    out->small_font    = g[5];
}

uint32_t gta_bind_toupper(uint32_t byte)
{
    return ((toupper_fn)(ROM_TOUPPER | 1u))(byte);
}

void gta_bind_blit_cell8(uint32_t dst_tile, int32_t x_in_tile,
                         const uint8_t *cell64, int32_t tile_col)
{
    ((blit_fn)(ROM_BLIT_CELL8 | 1u))(dst_tile, x_in_tile, cell64, tile_col);
}

void gta_bind_legacy_draw_glyph(uint32_t byte, int32_t x, int32_t y)
{
    ((glyph_fn)(ROM_DRAW_GLYPH | 1u))(byte, x, y);
}

int32_t gta_bind_legacy_draw_left(const uint8_t *str, int32_t x, int32_t y)
{
    return gta_legacy_draw_left_tramp(str, x, y);
}

void gta_bind_legacy_draw_center(const uint8_t *str, int32_t x, int32_t y)
{
    gta_legacy_draw_center_tramp(str, x, y);
}

void gta_bind_legacy_draw_right(const uint8_t *str, int32_t x, int32_t y)
{
    gta_legacy_draw_right_tramp(str, x, y);
}

int32_t gta_bind_fault(uint32_t code)
{
    gta_fault_halt(code);
    return -(int32_t)code; /* unreachable; keeps the signature honest */
}

/* Byte-exact first 8 bytes of every trampolined original, from the pristine
 * disassembly (work/glyph-blitter.asm, work/dialogue-renderer.asm). The
 * parent compares these against the ROM before applying any hook. */
const struct gta_legacy_prologue gta_legacy_prologue_expect[3] = {
    /* 0x08063FAC: push {r4-r7,lr}; mov r7,r8; push {r7}; adds r5,r0,#0 */
    { 0x08063FACu, { 0xF0, 0xB5, 0x47, 0x46, 0x80, 0xB4, 0x05, 0x1C } },
    /* 0x08064028: push {r4-r7,lr}; mov r7,r8; push {r7}; adds r4,r0,#0 */
    { 0x08064028u, { 0xF0, 0xB5, 0x47, 0x46, 0x80, 0xB4, 0x04, 0x1C } },
    /* 0x080640B0: push {r4-r7,lr}; mov r7,r8; push {r7}; adds r4,r0,#0 */
    { 0x080640B0u, { 0xF0, 0xB5, 0x47, 0x46, 0x80, 0xB4, 0x04, 0x1C } },
};
