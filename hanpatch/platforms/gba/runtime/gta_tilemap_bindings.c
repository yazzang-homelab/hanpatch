/* GTA Advance Korean text research bridge -- tilemap writer production
 * bindings. Fixed addresses for the pristine BGTE ROM (sha256 215c574d...).
 * RAM/VRAM writes are only the ones the original routine performs itself:
 * the shared glyph-cache count and key array and the VRAM cache/map. */
#include "gta_tilemap.h"

extern void gta_legacy_tilemap_tramp(uint32_t col, uint32_t row, int32_t width,
                                     const uint8_t *str);

#define ROM_MAPPER      0x0802DD2Cu
#define ROM_TM_CELLS    0x08346F78u
#define RAM_TM_COUNT    0x0200142Cu
#define RAM_TM_KEYS     0x02010CA0u
#define ROM_TM_ENTRY    0x08004A5Cu
#define ROM_MENU_TEXT   0x0805E330u

typedef int32_t (*map_fn)(uint32_t);
typedef const uint8_t *(*menu_fn)(uint32_t);
#define CALL(type, addr) ((type)((addr) | 1u))

int32_t gta_bind_tm_map_byte(uint32_t byte) { return CALL(map_fn, ROM_MAPPER)(byte & 0xFFu); }
const uint8_t *gta_bind_tm_menu_text(uint32_t id) { return CALL(menu_fn, ROM_MENU_TEXT)(id); }

/* Return addresses (Thumb bit cleared) of the six BL 0x08004A5C that draw the
 * shop 'MAX <count>' stack buffer (work/ram-composite-callsites.json). */
static const uint32_t max_sites[6] = {
    0x080050FEu, 0x080054C6u, 0x0800565Eu, 0x080057AAu, 0x0800582Au, 0x080061F2u,
};

int32_t gta_bind_tm_max_site(uint32_t return_address)
{
    uint32_t i, ra = return_address & ~1u;
    for (i = 0; i < 6; i++)
        if (max_sites[i] == ra)
            return 1;
    return 0;
}

const uint8_t *gta_bind_tm_glyph_cell(uint32_t id)
{
    return (const uint8_t *)(uintptr_t)(ROM_TM_CELLS + GTA_TM_TILE_BYTES * id);
}

int32_t gta_bind_tm_cache_count(void) { return *(volatile int32_t *)RAM_TM_COUNT; }
void gta_bind_tm_cache_count_set(int32_t count) { *(volatile int32_t *)RAM_TM_COUNT = count; }
uint32_t gta_bind_tm_cache_key(int32_t slot) { return ((volatile uint32_t *)RAM_TM_KEYS)[slot]; }
void gta_bind_tm_cache_key_set(int32_t slot, uint32_t key) { ((volatile uint32_t *)RAM_TM_KEYS)[slot] = key; }
void gta_bind_tm_tile32(uint32_t addr, uint32_t value) { *(volatile uint32_t *)(uintptr_t)addr = value; }
void gta_bind_tm_map16(uint32_t addr, uint32_t value) { *(volatile uint16_t *)(uintptr_t)addr = (uint16_t)value; }
uint32_t gta_bind_tm_tile_read32(uint32_t addr) { return *(volatile uint32_t *)(uintptr_t)addr; }
uint32_t gta_bind_tm_map_read16(uint32_t addr) { return *(volatile uint16_t *)(uintptr_t)addr; }

void gta_bind_tm_legacy(uint32_t col, uint32_t row, int32_t width, const uint8_t *str)
{
    gta_legacy_tilemap_tramp(col, row, width, str);
}

/* 0x08004A5C: push {r4-r7,lr}; mov r7,sl; mov r6,r9; mov r5,r8;
 * push {r5-r7}; mov r9,r2; adds r7,r3,#0; lsls r0,r0,#1. */
const struct gta_tm_prologue gta_tm_prologue_expect[1] = {
    { ROM_TM_ENTRY, { 0xF0, 0xB5, 0x57, 0x46, 0x4E, 0x46, 0x45, 0x46,
                      0xE0, 0xB4, 0x91, 0x46, 0x1F, 0x1C, 0x40, 0x00 } },
};
