/* GTA Advance Korean text research bridge -- HUD production bindings.
 *
 * Fixed-address bindings for the pristine BGTE ROM (sha256 215c574d...).
 * Compiled only into the ARM7TDMI Thumb payload; tests/test_gta_hud.py
 * supplies its own gta_bind_hud_* set. The only RAM write is the one the
 * original routine performs itself (the input source word 0x02026B88);
 * VRAM writes are the original's map/cache regions.
 *
 * 0x0802E04C is hooked (first 16 bytes replaced by the parent), so the
 * original is reached through gta_legacy_hud_tramp in gta_hud_legacy.S.
 * 0x0805E324 and 0x0802DD2C are unhooked and called directly (Thumb bit).
 */
#include "gta_hud.h"
#include "gta_package.h"

extern const uint8_t *gta_legacy_hud_tramp(uint32_t aux, const uint8_t *src,
                                           uint32_t alt, uint8_t *style);

#define ROM_LANGUAGE    0x0805E324u
#define ROM_MAPPER      0x0802DD2Cu
#define ROM_GLYPH_CELLS 0x083478D8u
#define ROM_ICON_CELLS  0x08346D78u
#define RAM_SOURCE      0x02026B88u
#define ROM_HUD_ENTRY   0x0802E04Cu

typedef uint32_t (*u_fn)(void);
typedef int32_t (*map_fn)(uint32_t);

#define CALL(type, addr) ((type)((addr) | 1u))

uint32_t gta_bind_hud_language(void) { return CALL(u_fn, ROM_LANGUAGE)(); }

int32_t gta_bind_hud_map_byte(uint32_t byte)
{
    /* 0x0802DD2C takes the byte in r0 and returns the index or -1 */
    return CALL(map_fn, ROM_MAPPER)(byte & 0xFFu);
}

const uint8_t *gta_bind_hud_glyph_cell(uint32_t index)
{
    return (const uint8_t *)(uintptr_t)(ROM_GLYPH_CELLS + GTA_HUD_TILE_BYTES * index);
}

const uint8_t *gta_bind_hud_icon_cell(uint32_t index)
{
    return (const uint8_t *)(uintptr_t)(ROM_ICON_CELLS + GTA_HUD_TILE_BYTES * index);
}

void gta_bind_hud_map16(uint32_t addr, uint32_t value)
{
    *(volatile uint16_t *)(uintptr_t)addr = (uint16_t)value;
}

void gta_bind_hud_tile32(uint32_t addr, uint32_t value)
{
    *(volatile uint32_t *)(uintptr_t)addr = value;
}

void gta_bind_hud_source_set(const uint8_t *src)
{
    *(volatile uint32_t *)RAM_SOURCE = (uint32_t)(uintptr_t)src;
}

const uint8_t *gta_bind_hud_legacy(uint32_t aux, const uint8_t *src,
                                   uint32_t alt, uint8_t *style)
{
    return gta_legacy_hud_tramp(aux, src, alt, style);
}

/* 0x0802E04C: push {r4-r7,lr}; mov r7,sl; mov r6,r9; mov r5,r8;
 * push {r5-r7}; sub sp,#496; adds r7,r0,#0; add r4,sp,#388.
 * The parent compares all 16 bytes before hooking. */
const struct gta_hud_prologue gta_hud_prologue_expect[1] = {
    { ROM_HUD_ENTRY, { 0xF0, 0xB5, 0x57, 0x46, 0x4E, 0x46, 0x45, 0x46,
                       0xE0, 0xB4, 0xFC, 0xB0, 0x07, 0x1C, 0x61, 0xAC } },
};

/* Korean RAM text is admitted only through the package counter's sealed
 * buffer (gta_package.c); every other RAM pointer stays legacy. */
uint32_t gta_bind_hud_ram_bound(const uint8_t *src) { return gta_package_ram_bound(src); }
