/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- BRIEFING screen
 * OWNER bindings: the three hooks that let the briefing screen 0x080073D8
 * (work/briefing-screen-owner.asm) show Korean text without porting its UI
 * loop, and the invocation-local context that carries encoding authority
 * from the producer to the consumers.
 *
 * Why a frame context
 *   The owner copies substituted text into its own stack frame (SP+0, the
 *   0x0802DF34 substitution) and later hands that RAM pointer to the count
 *   routine 0x0800725C and the draw wrapper 0x0800732C. A RAM pointer has no
 *   encoding provenance and no sniffing is allowed, so the parent extends
 *   the owner's frame by 8 bytes (0x080073E2 B0C8->B0CA, 0x080076EE
 *   B048->B04A: 288 -> 296 bytes; agent 39-GtaRamConsumers approved the
 *   layout) and the producer hook writes the provenance there:
 *     ownerSP + 288  uint32 pack-relative byte offset of the KO source
 *     ownerSP + 292  uint32 mode: 0 legacy (or never published), 1 KO
 *   Offsets 0..287 keep their original meaning; the owner's own saved
 *   source pointer is at ownerSP + 280 (0x0800740E / 0x0800741E). The
 *   context is a snapshot written by the actual producer call; no global,
 *   no BSS, no history table reread, no byte sniffing.
 *
 * Hooks (parent applies and byte-verifies; expected bytes exported below)
 *   1. 0x0802DF34 substitute(src [r0], dst [r1]) -> 0/1
 *        8-byte hook (r3 clobbered; 2 args). Original first 8 bytes
 *        F0B5 4F46 4646 C0B4, continuation 0x0802DF3D.
 *        Native entry gta_hook_briefing_substitute_entry captures the
 *        caller's SP and LR and calls gta_hook_briefing_substitute.
 *        - LR == 0x08007419 and dst == callerSP: the briefing owner is the
 *          caller; the context is initialised to offset 0 / mode 0 first
 *          (frame pointer validated: 4-byte aligned, inside the RAM the
 *          binding declares).
 *        - src not owned by the pack: original routine (trampoline),
 *          arguments untouched, return value passed through.
 *        - src owned by the pack outside the owner context: fault
 *          (GTA_FAULT_BRF_CONTEXT). No other caller may consume KO text
 *          through the byte-wise original.
 *        - owned + owner: gta_dialogue_has_percent; 0 -> return 0 exactly
 *          (the owner then draws from ROM, saved source stays the ROM
 *          pointer); 1 -> gta_dialogue_substitute into dst with 270-byte
 *          capacity; success publishes offset / mode 1 and returns 1 even
 *          for an empty expansion. Faults never return as non-zero.
 *          The dialogue slice's LF/CR and legacy high-byte policy is used
 *          unchanged (not loosened here).
 *   2. 0x0800725C count(requested_line [r0, signed], dst [r1], src [r2])
 *        8-byte hook, same first 8 bytes, continuation 0x08007265.
 *        gta_hook_briefing_count_entry passes callerSP / callerLR as extra
 *        arguments.
 *        - src == NULL -> menu text 537 (0x0805E330(0x219)), as the original.
 *        - src owned by the pack: KO.
 *        - src is RAM: the frame context is read ONLY when LR == 0x0800748B,
 *          src == callerSP, the frame is valid and [src+280] == src.
 *          mode 0 -> legacy; mode 1 -> offset must lie in the pack text
 *          interval and src must hold a NUL-terminated KO stream inside 270
 *          bytes; any other mode, or LR/src matching with [src+280] != src,
 *          faults (GTA_FAULT_BRF_CONTEXT). Any other RAM call (including the
 *          ORIGINAL wrapper's copy request at 0x0800733F) is legacy.
 *        - KO requires dst == NULL (the screen's count-only call). A KO copy
 *          request is GTA_FAULT_ARG: the replaced wrapper never asks for one.
 *          Returns gta_briefing_select's total line count.
 *   3. 0x0800732C draw(requested_line [r0, signed], display_row [r1],
 *                     src [r2], map_row [r3]) -> 0/1
 *        12-byte veneer installed by the parent:
 *          push {r3}; ldr r3,[pc,#4]; bx r3; nop; .word target|1
 *        so gta_hook_briefing_draw_entry FIRST pops r3 (fourth argument and
 *        original SP restored), then captures SP / LR and calls
 *        gta_hook_briefing_draw with six arguments. Original first 12 bytes
 *        F0B5 4746 80B4 8046 0E1C 1D1C, continuation 0x08007339.
 *        - RAM context allowed only at LR 0x0800749D / 0x080075A3 /
 *          0x080075F1 with the same frame checks as the count hook.
 *        - legacy -> original wrapper through the trampoline (it performs
 *          its own count/copy through the hooked 0x0800725C, which routes
 *          that RAM copy to the legacy count).
 *        - KO (direct pack, default 537 or mode-1 frame): display_row must
 *          be 0..7 (GTA_FAULT_BRF_ROW); lines via gta_briefing_select;
 *          clear row 0x080641E0(0, display_row*16, 30); the original map
 *          writes at 0x0600F000 + 64*((map_row+k)&31): row 0 tiles
 *          6+60*display_row.., row 1 continues +30, row 2 the blank tile
 *          0x01E6 (the third row is the original's, kept so the map matches
 *          the legacy wrapper byte for byte); then the selected span is
 *          drawn with gta_span_draw(KOREAN_PAIR, x=120, y=display_row*16,
 *          centred). Nothing is written to the scratch line 0x02000290.
 *          Return: requested_line >= total + 9 -> 0, else 1 (signed, as
 *          0x080073A2 cmp r8,r7 / blt); clear and map rows happen for an
 *          absent selection too (including -1).
 *
 * ARM entry contract (gta_briefing_legacy.S)
 *   The owner's SP may be 4 mod 8. Each entry saves r4-r6 and LR, keeps the
 *   pre-alignment SP in r5, aligns SP down to 8 for the C call, marshals
 *   the stack arguments (count: LR; draw: SP, LR), restores the exact SP
 *   and r4-r6 and returns through the saved LR. r3 is scratch on return.
 *   Trampolines replay the exact displaced instructions once (none is
 *   PC-relative) and jump to the continuation; the draw veneer's popped r3
 *   is consumed by the replayed `adds r5, r3, #0`.
 *
 * ABI
 *   Plain C, no libc, no static storage, no globals. `uintptr_t` carries
 *   the captured SP/LR so the same source runs on the 64-bit host harness.
 */
#ifndef GTA_BRIEFING_OWNER_H
#define GTA_BRIEFING_OWNER_H

#include <stdint.h>
#include "gta_briefing.h"

#ifdef __cplusplus
extern "C" {
#endif

/* frame layout (owner SP relative, AFTER the parent's 288 -> 296 change) */
#define GTA_BRF_FRAME_BYTES     296u
#define GTA_BRF_FRAME_SAVED_SRC 280u
#define GTA_BRF_FRAME_CTX_OFF   288u
#define GTA_BRF_FRAME_CTX_MODE  292u
#define GTA_BRF_MODE_LEGACY     0u
#define GTA_BRF_MODE_KO         1u

/* exact return addresses (Thumb bit set) */
#define GTA_BRF_LR_PRODUCER     0x08007419u /* bl 0x0802DF34 at 0x08007414 */
#define GTA_BRF_LR_COUNT        0x0800748Bu /* bl 0x0800725C at 0x08007486 */
#define GTA_BRF_LR_DRAW_0       0x0800749Du /* bl 0x0800732C at 0x08007498 */
#define GTA_BRF_LR_DRAW_1       0x080075A3u /* bl 0x0800732C at 0x0800759E */
#define GTA_BRF_LR_DRAW_2       0x080075F1u /* bl 0x0800732C at 0x080075EC */

#define GTA_BRF_DEFAULT_MENU_ID 537u        /* 0x0800727A literal 0x219 */
#define GTA_BRF_STREAM_BYTES    GTA_DLG_BUF_BYTES /* 270: RAM stream incl. NUL */
#define GTA_BRF_ROWS            8u
#define GTA_BRF_ROW_PX          16
#define GTA_BRF_CENTER_X        120
#define GTA_BRF_CLEAR_COLS      30
#define GTA_BRF_MAP_BASE        0x0600F000u
#define GTA_BRF_MAP_ROW_BYTES   64u
#define GTA_BRF_MAP_COLS        30u
#define GTA_BRF_MAP_ROW_MASK    31u
#define GTA_BRF_MAP_TILES_PER_ROW 60u
#define GTA_BRF_MAP_FIRST_TILE  6u
#define GTA_BRF_MAP_BLANK_TILE  0x01E6u
#define GTA_BRF_RETURN_SLACK    9           /* 0x08007370 adds r7, #9 */

/* fault codes (renderer 1..8, dialogue 16..19, HUD 20..22, briefing 23..24) */
#define GTA_FAULT_BRF_CONTEXT   25 /* KO text outside its owner context, bad mode, inconsistent frame */
#define GTA_FAULT_BRF_FRAME     26 /* frame pointer misaligned or outside the declared RAM */
#define GTA_FAULT_BRF_ROW       27 /* display_row outside 0..7 */

struct gta_briefing_prologue {
    uint32_t address;
    uint32_t length;
    uint8_t  bytes[12];
};
/* [0] substitute 0x0802DF34 (8), [1] count 0x0800725C (8), [2] draw 0x0800732C (12) */
extern const struct gta_briefing_prologue gta_briefing_prologue_expect[3];
/* Builder checks these compiled values against the two frame-size patches. */
extern const uint32_t gta_briefing_frame_layout[4];

/* ---- bindings (gta_briefing_bindings.c in production; host harness in
 *      tests/test_gta_briefing_owner.py) ------------------------------- */
/* 1 when [sp, sp + GTA_BRF_FRAME_BYTES) lies inside the game's stack RAM
 * (production: IWRAM 0x03000000..0x03007FFF). Alignment is checked by the
 * caller, not here. */
int32_t  gta_bind_brf_frame_in_ram(uintptr_t sp);
const uint8_t *gta_bind_brf_menu_text(uint32_t id);                   /* 0x0805E330 */
void     gta_bind_brf_clear_row(int32_t x, int32_t y, int32_t w);     /* 0x080641E0 */
void     gta_bind_brf_map16(uint32_t addr, uint32_t value);           /* VRAM halfword */
int32_t  gta_bind_brf_legacy_substitute(const uint8_t *src, uint8_t *dst);          /* 0x0802DF34 tramp */
int32_t  gta_bind_brf_legacy_count(int32_t requested_line, uint8_t *dst,
                                   const uint8_t *src);                             /* 0x0800725C tramp */
int32_t  gta_bind_brf_legacy_draw(int32_t requested_line, int32_t display_row,
                                  const uint8_t *src, uint32_t map_row);            /* 0x0800732C tramp */

/* ---- hook targets (called by the entries in gta_briefing_legacy.S) ---- */
int32_t gta_hook_briefing_substitute(const uint8_t *src, uint8_t *dst,
                                     uintptr_t caller_sp, uintptr_t caller_lr);
int32_t gta_hook_briefing_count(int32_t requested_line, uint8_t *dst, const uint8_t *src,
                                uintptr_t caller_sp, uintptr_t caller_lr);
int32_t gta_hook_briefing_draw(int32_t requested_line, int32_t display_row,
                               const uint8_t *src, uint32_t map_row,
                               uintptr_t caller_sp, uintptr_t caller_lr);

#ifdef __cplusplus
}
#endif

#endif /* GTA_BRIEFING_OWNER_H */
