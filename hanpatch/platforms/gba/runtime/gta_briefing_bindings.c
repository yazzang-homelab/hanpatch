/* GTA Advance Korean text research bridge -- BRIEFING owner production
 * bindings.
 *
 * Fixed-address bindings for the pristine BGTE ROM (sha256 215c574d...).
 * Compiled only into the ARM7TDMI Thumb payload; the host harness in
 * tests/test_gta_briefing_owner.py supplies its own gta_bind_brf_* set. No
 * RAM is reserved: the only RAM writes are the owner's own frame context
 * (ownerSP + 288 / + 292, reserved by the parent's frame-size patch) and the
 * VRAM map rows the original wrapper writes itself.
 *
 * 0x0802DF34, 0x0800725C and 0x0800732C are hooked (parent), so the
 * originals are reached through the trampolines in gta_briefing_legacy.S.
 * 0x0805E330 and 0x080641E0 are unhooked and called directly (Thumb bit).
 */
#include "gta_briefing_owner.h"

extern int32_t gta_legacy_brf_substitute_tramp(const uint8_t *src, uint8_t *dst);
extern int32_t gta_legacy_brf_count_tramp(int32_t requested_line, uint8_t *dst, const uint8_t *src);
extern int32_t gta_legacy_brf_draw_tramp(int32_t requested_line, int32_t display_row,
                                         const uint8_t *src, uint32_t map_row);

#define ROM_MENU_TEXT   0x0805E330u
#define ROM_CLEAR_ROW   0x080641E0u
#define IWRAM_START     0x03000000u
#define IWRAM_END       0x03008000u  /* exclusive */

typedef const uint8_t *(*text_fn)(uint32_t);
typedef void (*clear_fn)(int32_t, int32_t, int32_t);

#define CALL(type, addr) ((type)((addr) | 1u))

int32_t gta_bind_brf_frame_in_ram(uintptr_t sp)
{
    uint32_t p = (uint32_t)sp;
    return (p >= IWRAM_START && p <= IWRAM_END - GTA_BRF_FRAME_BYTES) ? 1 : 0;
}

const uint8_t *gta_bind_brf_menu_text(uint32_t id) { return CALL(text_fn, ROM_MENU_TEXT)(id); }
void gta_bind_brf_clear_row(int32_t x, int32_t y, int32_t w) { CALL(clear_fn, ROM_CLEAR_ROW)(x, y, w); }

void gta_bind_brf_map16(uint32_t addr, uint32_t value)
{
    *(volatile uint16_t *)(uintptr_t)addr = (uint16_t)value;
}

int32_t gta_bind_brf_legacy_substitute(const uint8_t *src, uint8_t *dst)
{
    return gta_legacy_brf_substitute_tramp(src, dst);
}

int32_t gta_bind_brf_legacy_count(int32_t requested_line, uint8_t *dst, const uint8_t *src)
{
    return gta_legacy_brf_count_tramp(requested_line, dst, src);
}

int32_t gta_bind_brf_legacy_draw(int32_t requested_line, int32_t display_row,
                                 const uint8_t *src, uint32_t map_row)
{
    return gta_legacy_brf_draw_tramp(requested_line, display_row, src, map_row);
}

/* Displaced original bytes (work/briefing-hook-preconditions.json). The
 * parent compares them before hooking. */
const struct gta_briefing_prologue gta_briefing_prologue_expect[3] = {
    { 0x0802DF34u, 8u,  { 0xF0, 0xB5, 0x4F, 0x46, 0x46, 0x46, 0xC0, 0xB4, 0, 0, 0, 0 } },
    { 0x0800725Cu, 8u,  { 0xF0, 0xB5, 0x4F, 0x46, 0x46, 0x46, 0xC0, 0xB4, 0, 0, 0, 0 } },
    { 0x0800732Cu, 12u, { 0xF0, 0xB5, 0x47, 0x46, 0x80, 0xB4, 0x80, 0x46, 0x0E, 0x1C, 0x1D, 0x1C } },
};

const uint32_t gta_briefing_frame_layout[4] = {
    GTA_BRF_FRAME_BYTES, GTA_BRF_FRAME_SAVED_SRC,
    GTA_BRF_FRAME_CTX_OFF, GTA_BRF_FRAME_CTX_MODE
};
