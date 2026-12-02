/* GTA Advance Korean text research bridge -- DIALOGUE production bindings.
 *
 * Fixed-address bindings for the pristine BGTE ROM (sha256 215c574d...).
 * Compiled only into the ARM7TDMI Thumb payload; the host harness in
 * tests/test_gta_dialogue.py supplies its own gta_bind_dlg_* set. No RAM is
 * reserved and no ROM global is mutated: the only writes are the ones the
 * original routine performs itself (the skip byte 0x02035B1C).
 *
 * 0x080634F0 is hooked (first 8 bytes replaced by the parent), so the
 * original is reached through gta_legacy_message_tramp in gta_legacy.S.
 * Every other address below is unhooked and called directly (Thumb bit).
 */
#include "gta_dialogue.h"

extern int32_t gta_legacy_message_tramp(uint32_t id, uint32_t flag);

#define ROM_DIRECTORY   0x08D49850u
#define ROM_DIR_COUNT   1156u
#define ROM_LANGUAGE    0x0805E324u
#define RAM_SKIP_BYTE   0x02035B1Cu
#define RAM_READY_WORD  0x02000EB4u
#define RAM_KEYS        0x02000D0Cu
#define ROM_BEGIN_BG    0x0801223Cu
#define ROM_BEGIN_A     0x08005EECu
#define ROM_BEGIN_B     0x08003E64u
#define ROM_CLEAR_ROW   0x080641E0u
#define ROM_TICK_A      0x0800A7B0u
#define ROM_TICK_B      0x0806B4D4u
#define ROM_TICK_C      0x08005E60u
#define ROM_ACK         0x08005C14u
#define ROM_END_A       0x08005F08u
#define ROM_END_B       0x08012268u
#define ROM_NUMBER      0x080614A4u
#define ROM_FORMAT_UINT 0x08067100u
#define ROM_SYMBOL      0x08061B84u
#define ROM_MENU_TEXT   0x0805E330u

typedef void (*v_fn)(void);
typedef void (*v_u_fn)(uint32_t);
typedef uint32_t (*u_fn)(void);
typedef uint32_t (*u_u_fn)(uint32_t);
typedef void (*clear_fn)(int32_t, int32_t, int32_t);
typedef void (*fmt_fn)(uint32_t, uint8_t *);
typedef const uint8_t *(*text_fn)(uint32_t);

#define CALL(type, addr) ((type)((addr) | 1u))

const uint8_t *gta_bind_dlg_directory(uint32_t *count)
{
    const volatile uint32_t *dir = (const volatile uint32_t *)ROM_DIRECTORY;
    *count = ROM_DIR_COUNT;
    return (const uint8_t *)(uintptr_t)dir[6]; /* word +0x18 */
}

const uint8_t *gta_bind_dlg_resolve(uint32_t rom_word)
{
    return (const uint8_t *)(uintptr_t)rom_word;
}

uint32_t gta_bind_dlg_language(void) { return CALL(u_fn, ROM_LANGUAGE)(); }
uint32_t gta_bind_dlg_skip_get(void) { return *(const volatile uint8_t *)RAM_SKIP_BYTE; }
void     gta_bind_dlg_skip_set(void) { *(volatile uint8_t *)RAM_SKIP_BYTE = 1; }
uint32_t gta_bind_dlg_ready(void) { return *(const volatile uint32_t *)RAM_READY_WORD; }
void     gta_bind_dlg_begin_bg(void) { CALL(v_fn, ROM_BEGIN_BG)(); }
void     gta_bind_dlg_begin_a(uint32_t flag) { CALL(v_u_fn, ROM_BEGIN_A)(flag); }
void     gta_bind_dlg_begin_b(uint32_t flag) { CALL(v_u_fn, ROM_BEGIN_B)(flag); }
void     gta_bind_dlg_clear_row(int32_t x, int32_t y, int32_t w) { CALL(clear_fn, ROM_CLEAR_ROW)(x, y, w); }
void     gta_bind_dlg_tick_a(void) { CALL(v_fn, ROM_TICK_A)(); }
void     gta_bind_dlg_tick_b(void) { CALL(v_fn, ROM_TICK_B)(); }
void     gta_bind_dlg_tick_c(void) { CALL(v_fn, ROM_TICK_C)(); }
uint32_t gta_bind_dlg_keys(void) { return *(const volatile uint16_t *)RAM_KEYS; }
void     gta_bind_dlg_ack(uint32_t id) { CALL(v_u_fn, ROM_ACK)(id); }
void     gta_bind_dlg_end_a(void) { CALL(v_fn, ROM_END_A)(); }
void     gta_bind_dlg_end_b(void) { CALL(v_fn, ROM_END_B)(); }
uint32_t gta_bind_dlg_number(uint32_t index) { return CALL(u_u_fn, ROM_NUMBER)(index); }
void     gta_bind_dlg_format_uint(uint32_t value, uint8_t *tmp) { CALL(fmt_fn, ROM_FORMAT_UINT)(value, tmp); }
uint32_t gta_bind_dlg_symbol(uint32_t letter) { return CALL(u_u_fn, ROM_SYMBOL)(letter); }
const uint8_t *gta_bind_dlg_menu_text(uint32_t id) { return CALL(text_fn, ROM_MENU_TEXT)(id); }

int32_t gta_bind_dlg_legacy_message(uint32_t id, uint32_t flag)
{
    return gta_legacy_message_tramp(id, flag);
}

/* 0x080634F0: push {r4-r7,lr}; mov r7,sl; mov r6,r9; mov r5,r8
 * (work/dialogue-consumer.asm). The parent compares before hooking. */
const struct gta_legacy_prologue gta_dialogue_prologue_expect[1] = {
    { 0x080634F0u, { 0xF0, 0xB5, 0x57, 0x46, 0x4E, 0x46, 0x45, 0x46 } },
};
