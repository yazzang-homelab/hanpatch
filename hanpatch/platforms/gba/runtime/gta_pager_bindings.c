/* GTA Advance Korean text research bridge -- pager production bindings.
 * Pristine BGTE (sha256 215c574d...). RAM writes are only the pager
 * state words the original writes itself; VRAM writes are its map row and
 * its glyph-cache region. */
#include "gta_pager.h"

extern void gta_legacy_pager_tramp(const uint8_t *str);

#define ROM_MAPPER    0x0802DD2Cu
#define ROM_PG_CELLS  0x08346478u
#define ROM_PG_ENTRY  0x0802AC6Cu

typedef int32_t (*map_fn)(uint32_t);
#define CALL(type, addr) ((type)((addr) | 1u))

uint32_t gta_bind_pg_word(uint32_t addr) { return *(volatile uint32_t *)(uintptr_t)addr; }
void gta_bind_pg_word_set(uint32_t addr, uint32_t v) { *(volatile uint32_t *)(uintptr_t)addr = v; }
int32_t gta_bind_pg_map_byte(uint32_t byte) { return CALL(map_fn, ROM_MAPPER)(byte & 0xFFu); }
const uint8_t *gta_bind_pg_glyph_cell(uint32_t id)
{
    return (const uint8_t *)(uintptr_t)(ROM_PG_CELLS + GTA_PG_TILE_BYTES * id);
}
void gta_bind_pg_tile32(uint32_t addr, uint32_t v) { *(volatile uint32_t *)(uintptr_t)addr = v; }
void gta_bind_pg_map16(uint32_t addr, uint32_t v) { *(volatile uint16_t *)(uintptr_t)addr = (uint16_t)v; }
void gta_bind_pg_legacy(const uint8_t *str) { gta_legacy_pager_tramp(str); }

/* 0x0802AC6C: push {r4-r7,lr}; mov r7,sl; mov r6,r9; mov r5,r8. */
const struct gta_pg_prologue gta_pg_prologue_expect[1] = {
    { ROM_PG_ENTRY, { 0xF0, 0xB5, 0x57, 0x46, 0x4E, 0x46, 0x45, 0x46 } },
};
