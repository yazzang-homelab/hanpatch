/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- hidden-package
 * counter line (replacement for the RAM string builder 0x080300A8).
 *
 * Original contract (pristine, work/found-of-builder.asm)
 *   int32_t build(uint32_t sel [r0], uint32_t id [r1]); only caller 0x08060E10
 *   with sel/id from the HUD queue +28/+30 (setter 0x08061998: sel 79, id 159).
 *   return 0 if [0x02025810+0x1358] != 0 or [0x02025810+0x1360] != 0.
 *   n = 0x0802FFE0(sel, &total); n = min(n, total).
 *   buffer 0x02000290 = menu(157) ' ' fmt(n) ' ' menu(158) ' ' fmt(total)
 *                       ' ' menu(id)      ("FOUND 5 OF 100 PACKAGES")
 *   fmt 0x0802FF64: n > 999 -> "0", else plain decimal.
 *   id == 159, q = n / 10, n == 10q, 1 <= q <= 10: reward = menu(table
 *   0x08CA6242[q-1]); buffer += ". " reward; 0x08007CB4(reward) (briefing
 *   history push of the pack-owned reward string itself).
 *   0x0802AB90(buffer, 2) (HUD message), return 1.
 *
 * Korean path (menu 157, 158 and id all inside the pack's KO interval):
 *   the reviewed order work/package-template-review.json
 *     menu(id) ' ' fmt(n) menu(158) fmt(total) ' ' menu(157)
 *     "패키지 5/100 발견" [". " reward]
 *   is composed on the stack first (every fault before any RAM write), then
 *   copied to the original buffer and sealed with a provenance tag at
 *   GTA_PKG_TAG (magic, length, FNV-1a of the bytes). The HUD hook renders a
 *   RAM source as Korean only when the tag matches the buffer's current
 *   bytes and the source points inside it; any other writer of the buffer
 *   (the English builder, the briefing line copy 0x08007338) changes the
 *   bytes and so voids the tag. The tag area 0x020003B0..0x020003BF is past
 *   every string the original can build (English maximum 222 bytes) and no
 *   ROM code loads an address in 0x02000291..0x020003BF.
 *
 * Any other combination forwards (sel, id) unchanged to the original through
 * gta_package_legacy.S (8-byte r3 hook: the original's first eight bytes
 * F0B5 85B0 021C 0F1C are not PC-relative and never read r3).
 */
#ifndef GTA_PACKAGE_H
#define GTA_PACKAGE_H

#include <stdint.h>
#include "gta_renderer.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_PKG_STATE_BASE    0x02025810u
#define GTA_PKG_OFF_BLOCK_A   0x1358u
#define GTA_PKG_OFF_BLOCK_B   0x1360u
#define GTA_PKG_BUFFER        0x02000290u
#define GTA_PKG_TAG           0x020003B0u
#define GTA_PKG_BUFFER_BYTES  (GTA_PKG_TAG - GTA_PKG_BUFFER)   /* 288, NUL included */
#define GTA_PKG_MAGIC         0x4B504B47u                     /* "GKPK" */
#define GTA_PKG_ID_FOUND      157u
#define GTA_PKG_ID_OF         158u
#define GTA_PKG_ID_PACKAGES   159u
#define GTA_PKG_REWARDS       10u
#define GTA_PKG_HUD_MODE      2u
#define GTA_PKG_FMT_MAX       999u
#define GTA_PKG_PROLOGUE_BYTES 8u

#define GTA_FAULT_PKG_OVERFLOW 32 /* composed Korean line exceeds the buffer */
#define GTA_FAULT_PKG_REWARD   33 /* reward string is not pack-owned */

struct gta_pkg_prologue {
    uint32_t address;
    uint8_t  bytes[GTA_PKG_PROLOGUE_BYTES];
};
extern const struct gta_pkg_prologue gta_pkg_prologue_expect[1];

/* ---- bindings ---------------------------------------------------------- */
uint32_t gta_bind_pkg_word(uint32_t addr);                        /* RAM word read */
int32_t  gta_bind_pkg_count(uint32_t sel, int32_t *total);        /* 0x0802FFE0 */
const uint8_t *gta_bind_pkg_menu_text(uint32_t id);               /* 0x0805E330 */
uint32_t gta_bind_pkg_reward_id(uint32_t q);                      /* 0x08CA6242[q-1] */
void     gta_bind_pkg_briefing_push(const uint8_t *text);         /* 0x08007CB4 */
void     gta_bind_pkg_hud_show(const uint8_t *text, uint32_t mode); /* 0x0802AB90 */
uint8_t *gta_bind_pkg_buffer(void);                               /* 0x02000290 */
volatile uint32_t *gta_bind_pkg_tag(void);                        /* 0x020003B0, 4 words */
int32_t  gta_bind_pkg_legacy(uint32_t sel, uint32_t id);          /* trampoline */

/* ---- algorithms (host-testable) ---------------------------------------- */
uint32_t gta_package_hash(const uint8_t *p, uint32_t len);
/* Original 0x0802FF64 digits into out (>= 4 bytes); returns the length. */
uint32_t gta_package_format(uint32_t value, uint8_t *out);
/* Bytes from `src` to the end of the sealed Korean package buffer including
 * its NUL, or 0 when `src` is not inside a buffer whose tag matches its
 * current bytes. */
uint32_t gta_package_ram_bound(const uint8_t *src);

/* Hook export replacing 0x080300A8. */
int32_t gta_hook_package(uint32_t sel, uint32_t id);

#ifdef __cplusplus
}
#endif

#endif /* GTA_PACKAGE_H */
