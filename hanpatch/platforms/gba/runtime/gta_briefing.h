/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- BRIEFING line
 * selection primitive.
 *
 * What this is
 *   A stateless replacement for the line-planning core of the original
 *   briefing text producer 0x0800725C (work/briefing-producer-entry.asm,
 *   work/unknown-text-caller-073c2.asm):
 *     int produce_line(int requested [r0], char *out [r1], const char *text [r2])
 *   The original walks the whole text once, counting wrapped lines, and
 *   copies the requested line into a caller buffer (the briefing screen
 *   0x080073D8 keeps that buffer at 0x02000290 and draws it centred through
 *   0x08064028). Its byte-wise walk splits Korean pairs; this primitive
 *   plans lines as bounded spans of the source text instead and never
 *   copies text anywhere.
 *
 * Original semantics reproduced (declared, from the disassembly)
 *   - A line starts by skipping every 0x20 / 0x0A while the line width is
 *     still zero (0x080072C6..0x080072D4); skipped bytes belong to no line.
 *   - 0x0A ends the line where it stands (hard break, 0x080072DE); the next
 *     line's skip loop consumes it. Consecutive 0x0A never produce an empty
 *     line: only a non-empty byte span increments the count (0x080072E4).
 *   - Soft wrap at 224 px (0x080072B8): the line is cut back to the last
 *     space, which is dropped; the next line starts after it.
 *   - Text ending at the bound / NUL closes the last line; trailing spaces
 *     inside that last span stay part of the span and its width, as in the
 *     original ([r1, r4) with r4 at the terminator).
 *   - The count is the number of non-empty spans; the requested index is
 *     compared with that running count. A negative index (the screen passes
 *     -1 for its count-only call) or an index >= total selects nothing.
 *
 * KO differences (declared contract)
 *   - Break policy is gta_scan_line: the only break opportunity is an ASCII
 *     space, a Hangul pair or an '@d' control token is never split, a run of
 *     spaces at the break is dropped whole. Same scan, same widths as the
 *     dialogue and HUD slices, so preflight and draw agree.
 *   - Widths come from gta_glyph_width for the CURRENT font globals (the
 *     briefing screen selects the large font via 0x08063F9C before it
 *     calls the producer): Hangul uses the pack's large advance (14 px for
 *     the shipped Galmuri11 Bold), ASCII the legacy width table.
 *   - The original's 8-bit walk treats 0x0D as a zero-width glyph (width
 *     table index < 0). No KO briefing row carries one, and the meaning is
 *     unmeasured on the real screen, so 0x0D is REFUSED
 *     (GTA_FAULT_BRF_CR) rather than silently normalised to a line break.
 *   - A first word wider than 224 px sends the original into an endless
 *     loop (empty span, same start). Here it is GTA_FAULT_DLG_UNBREAKABLE,
 *     never a split, never a hang.
 *   - `len` is an explicit byte bound: a 0x00 inside it is
 *     GTA_FAULT_BRF_MALFORMED (the caller measured the text wrongly).
 *   - The WHOLE span is validated on every call, whichever line is
 *     requested: the total count needs the full walk anyway, and a late
 *     malformed pair, missing glyph or oversize word faults even when only
 *     line 0 was asked for.
 *
 * What this is NOT
 *   - not the briefing screen loop, not a hook, not an ARM binding: nothing
 *     here knows 0x02000290, 0x080073D8 or the draw routine. The parent
 *     wires a producer/wrapper on top of this primitive.
 *   - not a text copier: the source is read only; the result is offsets.
 *   - not the dialogue paginator: no balancing, no page geometry; briefing
 *     lines scroll one by one.
 *
 * ABI
 *   Plain C, extern, no libc, no globals, no static storage, no allocation,
 *   reentrant; compiles as ARM7TDMI Thumb and as host code. Faults go
 *   through gta_bind_fault(code) and return -(code) like the other slices.
 *   `struct gta_briefing_line`: four uint32_t in declaration order,
 *   sizeof == 16, alignment 4.
 */
#ifndef GTA_BRIEFING_H
#define GTA_BRIEFING_H

#include <stdint.h>
#include "gta_renderer.h"
#include "gta_dialogue.h"   /* GTA_FAULT_DLG_UNBREAKABLE is shared */

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_BRF_WIDTH_PX   224u
#define GTA_BRF_LF         0x0Au
#define GTA_BRF_CR         0x0Du
#define GTA_BRF_SPACE      0x20u

/* fault codes (renderer 1..8, dialogue 16..19, HUD 20..22) */
#define GTA_FAULT_BRF_CR         23 /* 0x0D in KO briefing text: unsupported, refused */
#define GTA_FAULT_BRF_MALFORMED  24 /* 0x00 inside the explicit len, or a line made no progress */

struct gta_briefing_line {
    uint32_t selected; /* 1 when requested_line named an existing line, else 0 */
    uint32_t offset;   /* byte offset of the selected line inside src */
    uint32_t length;   /* byte length of the selected line (whole tokens) */
    uint32_t width;    /* measured pixel width of the selected line (<= 224) */
};

/* Plan the wrapped lines of the KOREAN_PAIR text src[0..len) at 224 px with
 * the current font and select line `requested_line`.
 *   v              validated pack view (gta_pack_open) for Hangul advances
 *   src, len       explicit byte span; no 0x00 may occur inside it
 *   requested_line signed; < 0 or >= total selects nothing (count only)
 *   out            always written: zeroed first, then filled when selected
 * Returns the total number of non-empty lines (0 for an empty span or one
 * made only of spaces / 0x0A), or -(GTA_FAULT_*):
 *   GTA_FAULT_ARG              v, src or out NULL
 *   GTA_FAULT_DECODE           malformed pair (bad lead / trail, range,
 *                              truncated pair at the bound)
 *   GTA_FAULT_BRF_MALFORMED    0x00 inside len
 *   GTA_FAULT_BRF_CR           0x0D anywhere in the span
 *   GTA_FAULT_GLYPH_MISSING /  from gta_glyph_width for the current font
 *   GTA_FAULT_GLYPH_CELL
 *   GTA_FAULT_DLG_UNBREAKABLE  a word wider than 224 px
 * The span is validated whole before any line is measured, so the fault for
 * a structural defect (NUL, CR, bad pair) is reported before a width fault,
 * and a defect after the requested line still faults. */
int32_t gta_briefing_select(const struct gta_pack_view *v,
                            const uint8_t *src, uint32_t len,
                            int32_t requested_line,
                            struct gta_briefing_line *out);

#ifdef __cplusplus
}
#endif

#endif /* GTA_BRIEFING_H */
