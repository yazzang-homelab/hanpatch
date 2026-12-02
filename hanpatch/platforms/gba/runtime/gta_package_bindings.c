/* GTA Advance Korean text research bridge -- package counter production
 * bindings. Pristine BGTE (sha256 215c574d...). RAM writes are the
 * original's own buffer 0x02000290 plus the 16-byte provenance tag at
 * 0x020003B0 (unreferenced by ROM code, see gta_package.h). */
#include "gta_package.h"

extern int32_t gta_legacy_package_tramp(uint32_t sel, uint32_t id);

#define ROM_PKG_ENTRY    0x080300A8u
#define ROM_PKG_COUNT    0x0802FFE0u
#define ROM_MENU_TEXT    0x0805E330u
#define ROM_REWARD_IDS   0x08CA6242u
#define ROM_BRIEF_PUSH   0x08007CB4u
#define ROM_HUD_SHOW     0x0802AB90u

typedef int32_t (*count_fn)(uint32_t, int32_t *);
typedef const uint8_t *(*menu_fn)(uint32_t);
typedef void (*push_fn)(const uint8_t *);
typedef void (*show_fn)(const uint8_t *, uint32_t);
#define CALL(type, addr) ((type)((addr) | 1u))

uint32_t gta_bind_pkg_word(uint32_t addr) { return *(volatile uint32_t *)(uintptr_t)addr; }
int32_t gta_bind_pkg_count(uint32_t sel, int32_t *total) { return CALL(count_fn, ROM_PKG_COUNT)(sel, total); }
const uint8_t *gta_bind_pkg_menu_text(uint32_t id) { return CALL(menu_fn, ROM_MENU_TEXT)(id); }
uint32_t gta_bind_pkg_reward_id(uint32_t q)
{
    return (uint32_t)(int32_t)((const volatile int16_t *)(uintptr_t)ROM_REWARD_IDS)[q - 1u];
}
void gta_bind_pkg_briefing_push(const uint8_t *text) { CALL(push_fn, ROM_BRIEF_PUSH)(text); }
void gta_bind_pkg_hud_show(const uint8_t *text, uint32_t mode) { CALL(show_fn, ROM_HUD_SHOW)(text, mode); }
uint8_t *gta_bind_pkg_buffer(void) { return (uint8_t *)(uintptr_t)GTA_PKG_BUFFER; }
volatile uint32_t *gta_bind_pkg_tag(void) { return (volatile uint32_t *)(uintptr_t)GTA_PKG_TAG; }
int32_t gta_bind_pkg_legacy(uint32_t sel, uint32_t id) { return gta_legacy_package_tramp(sel, id); }

/* 0x080300A8: push {r4-r7,lr}; sub sp,#20; adds r2,r0,#0; adds r7,r1,#0. */
const struct gta_pkg_prologue gta_pkg_prologue_expect[1] = {
    { ROM_PKG_ENTRY, { 0xF0, 0xB5, 0x85, 0xB0, 0x02, 0x1C, 0x0F, 0x1C } },
};
