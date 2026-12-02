/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- DIALOGUE slice.
 *
 * Replacement for the original message routine 0x080634F0
 *   int show_message(uint16_t message_id [r0], uint32_t flag [r1])
 * for messages whose selected-language pointer lies inside the font/text
 * pack's own KO text interval. Every other message is delegated, arguments
 * untouched, to the ORIGINAL routine through the prologue trampoline in
 * gta_legacy.S (gta_legacy_message_tramp). The original global glyph code,
 * the original substitution routine 0x0802DF34 and the HUD are not touched.
 *
 * Original structure reproduced (work/dialogue-consumer.asm 0x080634F0)
 *   directory   0x08D49850, word +0x18 -> array of 1156 descriptors, 12 B:
 *               +0 name ptr, +4 pair count, +8 pairs ptr (8 B: lang, text)
 *   language    0x0805E324()  -> current language id
 *   skip byte   0x02035B1C    non-zero -> return 1 before anything else
 *   ready word  0x02000EB4    zero     -> return 0
 *   begin       0x0801223C(); 0x08005EEC(flag); 0x08003E64(flag)
 *   per page    0x080641E0(0,0,28); (0,8,28); (0,16,28)  -- clear 3 rows
 *               lines centred at x = 112 via 0x08064028; 1 line at y = 8,
 *               2 or 3 lines from y = 0; 8 px per row; 224 px max width
 *               wait: 15 x {0x0800A7B0(); 0x0806B4D4(); 0x08005E60();}
 *               then poll [0x02000D0C] & 3 (bit0 A, bit1 B), one tick trio
 *               per empty poll; on a press 0x08005C14(0x105); B sets the
 *               skip byte and ends the message; A shows the next page
 *   end         0x08005F08(); 0x08012268(); return 1
 *   The original clears the rows once more before discovering the text is
 *   exhausted; this replacement keeps that order (clear, paginate, stop).
 *
 * KO differences (declared contract, not inference)
 *   - No 40-byte line buffer: lines are bounded spans of the source text
 *     measured by gta_scan_line (space is the only break; a control token or
 *     a Hangul pair is never split; the same scan drives the preflight and
 *     the draw, so both agree). A first word wider than 224 px is a fault
 *     (GTA_FAULT_DLG_UNBREAKABLE), never a split, never hidden overflow.
 *   - Balanced pages: the original fills 3 rows greedily, so 4 lines page
 *     as 3 + 1 and 7 as 3 + 3 + 1, leaving a lone short row (observed:
 *     review/appended-dialogue-page2.png). gta_dialogue_paginate scans one
 *     line past a full 3-row page; if that line is the LAST line of the
 *     text, the third row is handed back to the next page, so 4 lines page
 *     as 2 + 2, 5 as 3 + 2, 7 as 3 + 2 + 2, 10 as 3 + 3 + 2 + 2. Only the
 *     row split moves: the bytes, the break points and the 1-line-centred
 *     (y = 8) / multi-line (y = 0) rule are unchanged, and a page always
 *     advances (rows 1 and 2 stay). The lookahead uses the same scan and
 *     the same fault mapping as the rows themselves (premature NUL, no
 *     progress, unbreakable word, missing glyph), so an error in the line
 *     after the page is reported, not skipped.
 *   - LF / CR are rejected (GTA_FAULT_DLG_LINEBREAK): none of the 1156
 *     English dialogue rows contains one, so the KO rows may not either.
 *   - Substitution: the original 0x0802DF34 only runs for the ORIGINAL
 *     path. For KO text a bounded pass expands '%0'..'%9' with
 *     0x080614A4(index) -> 0x08067100(value, tmp) (unsigned decimal, at most
 *     10 digits + NUL) and '%A'..'%Z' with 0x08061B84(letter) -> menu id,
 *     non-zero id -> 0x0805E330(id) -> string (zero id -> empty, like the
 *     original). The substituted string is copied whole: KO pair text when
 *     the pack owns it, otherwise legacy bytes that must all be ASCII
 *     (0x01..0x7F) -- a legacy high byte is GTA_FAULT_DLG_MALFORMED, never
 *     reinterpreted. Output is capped at GTA_DLG_BUF_BYTES (270, NUL
 *     included, the original's 0x10D + NUL); overflow or a malformed '%'
 *     is a fault, never a truncation. Text without '%' is rendered from ROM
 *     directly and may be longer than 270 bytes.
 *
 * Bindings (gta_dialogue_bindings.c in production, host harness in tests).
 * Every original call is one binding so a host test can record the order.
 */
#ifndef GTA_DIALOGUE_H
#define GTA_DIALOGUE_H

#include <stdint.h>
#include "gta_renderer.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_DLG_ROWS          3u
#define GTA_DLG_ROW_PX        8
#define GTA_DLG_WIDTH_PX      224u
#define GTA_DLG_CENTER_X      112
#define GTA_DLG_BUF_BYTES     270u   /* substituted text incl. NUL */
#define GTA_DLG_DIGITS_MAX    10u
#define GTA_DLG_MIN_TICKS     15u
#define GTA_DLG_KEY_A         1u
#define GTA_DLG_KEY_B         2u
#define GTA_DLG_ACK_ID        0x105u
#define GTA_DLG_DESC_BYTES    12u
#define GTA_DLG_PAIR_BYTES    8u

/* fault codes (continue gta_renderer.h; 1..8 are taken there) */
#define GTA_FAULT_DLG_UNBREAKABLE 16 /* first word of a line > 224 px */
#define GTA_FAULT_DLG_OVERFLOW    17 /* substituted text > 270 bytes */
#define GTA_FAULT_DLG_MALFORMED   18 /* bad '%x', legacy high byte, no NUL */
#define GTA_FAULT_DLG_LINEBREAK   19 /* LF or CR in KO dialogue text */

struct gta_dialogue_page {
    uint32_t rows;                    /* 0..3 */
    uint32_t line_off[GTA_DLG_ROWS];  /* byte offset of each line in src */
    uint32_t line_len[GTA_DLG_ROWS];  /* byte length of each line */
    uint32_t next_off;                /* where the next page starts */
    int32_t  y0;                      /* 8 for one row, else 0 */
};

/* ---- bindings ---------------------------------------------------------- */
/* Descriptor array (directory word +0x18) and its entry count (1156). */
const uint8_t *gta_bind_dlg_directory(uint32_t *count);
/* Resolve a 32-bit ROM word stored in a descriptor / pair (pairs pointer,
 * text pointer) to a readable pointer. Production: identity cast. Host:
 * fixture base + offset. 0 for 0. */
const uint8_t *gta_bind_dlg_resolve(uint32_t rom_word);
uint32_t gta_bind_dlg_language(void);        /* 0x0805E324 */
uint32_t gta_bind_dlg_skip_get(void);        /* [0x02035B1C] byte */
void     gta_bind_dlg_skip_set(void);        /* [0x02035B1C] = 1 */
uint32_t gta_bind_dlg_ready(void);           /* [0x02000EB4] word */
void     gta_bind_dlg_begin_bg(void);        /* 0x0801223C() */
void     gta_bind_dlg_begin_a(uint32_t flag);/* 0x08005EEC(flag) */
void     gta_bind_dlg_begin_b(uint32_t flag);/* 0x08003E64(flag) */
void     gta_bind_dlg_clear_row(int32_t x, int32_t y, int32_t w); /* 0x080641E0 */
void     gta_bind_dlg_tick_a(void);          /* 0x0800A7B0() */
void     gta_bind_dlg_tick_b(void);          /* 0x0806B4D4() */
void     gta_bind_dlg_tick_c(void);          /* 0x08005E60() */
uint32_t gta_bind_dlg_keys(void);            /* [0x02000D0C] halfword */
void     gta_bind_dlg_ack(uint32_t id);      /* 0x08005C14(id) */
void     gta_bind_dlg_end_a(void);           /* 0x08005F08() */
void     gta_bind_dlg_end_b(void);           /* 0x08012268() */
uint32_t gta_bind_dlg_number(uint32_t index);/* 0x080614A4 */
void     gta_bind_dlg_format_uint(uint32_t value, uint8_t *tmp); /* 0x08067100 */
uint32_t gta_bind_dlg_symbol(uint32_t letter);        /* 0x08061B84 -> menu id */
const uint8_t *gta_bind_dlg_menu_text(uint32_t id);   /* 0x0805E330 */
int32_t  gta_bind_dlg_legacy_message(uint32_t id, uint32_t flag); /* trampoline */

/* ---- algorithms (host-testable; each faults through gta_bind_fault and
 *      returns -(code), or >= 0) --------------------------------------- */
/* Whole-message validation: decodes every KO token up to the NUL inside
 * `bound` bytes, rejects LF/CR and a missing terminator. Returns the byte
 * length excluding the NUL. */
int32_t gta_dialogue_check_text(const uint8_t *src, uint32_t bound);
/* 1 if the KO text contains an ASCII '%' before its NUL, 0 if not, or a
 * negative fault (decode). */
int32_t gta_dialogue_has_percent(const uint8_t *src, uint32_t bound);
/* Bounded substitution of KO text into dst[GTA_DLG_BUF_BYTES]; NUL is
 * written. Returns the length excluding the NUL. */
int32_t gta_dialogue_substitute(const struct gta_pack_view *v,
                                const uint8_t *src, uint32_t bound,
                                uint8_t *dst, uint32_t dst_cap);
/* One page of up to 3 lines starting at src[start]. `len` is the byte
 * length of the validated text (no NUL required inside it). When 3 rows
 * fit and exactly one more line remains, only 2 rows are returned (the
 * third row's metadata is cleared and next_off rewinds to its line_off) so
 * the remaining 4 lines page as 2 + 2. Returns rows (0 when start == len)
 * or -(code). */
int32_t gta_dialogue_paginate(const struct gta_pack_view *v,
                              const uint8_t *src, uint32_t len,
                              uint32_t start, struct gta_dialogue_page *out);
/* Hook export replacing 0x080634F0. Returns 0/1 exactly as the original,
 * or -(code) when a returning (host) fault binding reported a fault. */
int32_t gta_hook_show_message(uint32_t message_id, uint32_t flag);

/* First 8 bytes of 0x080634F0 for the parent's pre-hook verification. */
extern const struct gta_legacy_prologue gta_dialogue_prologue_expect[1];

#ifdef __cplusplus
}
#endif

#endif /* GTA_DIALOGUE_H */
