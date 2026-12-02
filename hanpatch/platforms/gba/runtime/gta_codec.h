/* GTA Advance (GBA, `BGTE`) shared Korean text codec -- algorithmic core.
 *
 * This header declares a stateless, freestanding codec that a later renderer
 * hook can call. It is NOT a ROM hook: nothing here knows the game's buffer
 * addresses, calling conventions of patched routines, or pagination. The
 * game's own pagination routine is not replaced by anything in this file.
 * `hanpatch/platforms/gba/gta_codec.py` is the byte-exact Python oracle used
 * by the packer and by the cross-check tests.
 *
 * Encoding (KOREAN_PAIR mode)
 *   0x00              string terminator                     (GTA_KIND_END)
 *   0x01..0x7F        ASCII byte, glyph id = byte           (GTA_KIND_ASCII)
 *   0x80+(i>>7), 0x80+(i&127)
 *                     modern Hangul syllable U+AC00+i,
 *                     i in 0..11171, glyph id = 0x100 + i  (GTA_KIND_HANGUL)
 *   '@' '0' / '@' '8' / '@' '9'
 *                     atomic zero-width control token,
 *                     glyph id = second byte                (GTA_KIND_CONTROL)
 *   '@' + anything else stays a literal one-byte '@'. '%' is a literal byte
 *   here; a later measured substitution pass owns its meaning.
 *   Valid lead bytes are 0x80..0xD7, valid trail bytes 0x80..0xFF, and the
 *   pair (0xD7, t) with t > 0xA3 is out of range. A lead byte at the end of
 *   the bound, a bad lead, a bad trail or an out-of-range index is an error;
 *   nothing is substituted.
 *
 * Encoding (LEGACY_BYTE mode)
 *   0x00 terminator, 0x01..0xFF one byte each, glyph id = byte
 *   (GTA_KIND_ASCII for 0x01..0x7F, GTA_KIND_LEGACY for 0x80..0xFF). The
 *   '@0/@8/@9' controls are recognised in both modes. The mode is always
 *   passed explicitly by the caller; there is no sniffing and no fallback.
 *
 * ABI notes for wrappers
 *   - All functions are plain C, `extern`, no allocation, no libc, no
 *     globals, no static storage, reentrant. They compile as ARM7TDMI Thumb
 *     (`-mcpu=arm7tdmi -mthumb -ffreestanding -fno-builtin`) and as host
 *     code for ctypes tests.
 *   - Integer widths come from <stdint.h> (a freestanding header). Every
 *     length/offset is uint32_t, every mode/kind is uint8_t, glyph ids are
 *     uint16_t. Return values are `int32_t`: >= 0 success, < 0 one of the
 *     GTA_ERR_* codes.
 *   - `struct gta_token` layout (natural alignment, both host and EABI):
 *       offset 0 uint8_t  kind
 *       offset 1 uint8_t  consumed
 *       offset 2 uint16_t glyph
 *     sizeof == 4, alignment 2.
 *   - `struct gta_line_scan` layout: six uint32_t fields in declaration
 *     order, sizeof == 24, alignment 4.
 *   - `gta_width_fn` is called with the caller's context pointer and a glyph
 *     id and must return the pixel advance as a non-negative int32_t. A
 *     negative return aborts the scan with GTA_ERR_WIDTH. The callback is
 *     never called for GTA_KIND_END or GTA_KIND_CONTROL (controls are
 *     zero-width by declaration).
 *   - No function ever reads past `src + src_len`, and no function writes a
 *     partial token: on any error the destination bytes and `*dst_len` are
 *     unchanged.
 */
#ifndef GTA_CODEC_H
#define GTA_CODEC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_MODE_LEGACY_BYTE  0u
#define GTA_MODE_KOREAN_PAIR  1u

#define GTA_KIND_END      0u
#define GTA_KIND_ASCII    1u
#define GTA_KIND_CONTROL  2u
#define GTA_KIND_HANGUL   3u
#define GTA_KIND_LEGACY   4u

#define GTA_HANGUL_BASE   0xAC00u
#define GTA_HANGUL_COUNT  11172u
#define GTA_LEAD_MIN      0x80u
#define GTA_LEAD_MAX      0xD7u
#define GTA_TRAIL_MIN     0x80u
#define GTA_TRAIL_MAX     0xFFu
#define GTA_EXT_GLYPH_BASE 0x100u
#define GTA_CONTROL_PREFIX 0x40u  /* '@' */

#define GTA_ERR_TRUNCATED    (-1)  /* bound exhausted before a whole token */
#define GTA_ERR_BAD_LEAD     (-2)  /* byte >= 0x80 that is not a valid lead */
#define GTA_ERR_BAD_TRAIL    (-3)  /* trail byte < 0x80 */
#define GTA_ERR_RANGE        (-4)  /* pair decodes to index >= 11172 */
#define GTA_ERR_MODE         (-5)  /* unknown mode value */
#define GTA_ERR_OVERFLOW     (-6)  /* whole token would not fit; nothing written */
#define GTA_ERR_UNBREAKABLE  (-7)  /* first word of the line exceeds max_width */
#define GTA_ERR_WIDTH        (-8)  /* width callback returned < 0 */
#define GTA_ERR_ARG          (-9)  /* NULL pointer or inconsistent lengths */

struct gta_token {
    uint8_t  kind;      /* GTA_KIND_* */
    uint8_t  consumed;  /* bytes used from src: 1 or 2 */
    uint16_t glyph;     /* byte value, control digit, or 0x100 + syllable index */
};

struct gta_line_scan {
    uint32_t break_off;   /* bytes [0, break_off) of src form the line */
    uint32_t next_off;    /* where the next line starts (break space skipped) */
    uint32_t width;       /* pixel width of the line as measured */
    uint32_t tokens;      /* number of tokens in the line */
    uint32_t end_reached; /* 1 if the text ended (NUL or bound) inside this line */
    uint32_t terminated;  /* 1 if end_reached was caused by a 0x00 byte */
};

typedef int32_t (*gta_width_fn)(void *ctx, uint16_t glyph);

/* Decode one token from src[0..src_len). Returns 0 and fills *out, or a
 * GTA_ERR_* code. src_len == 0 is GTA_ERR_TRUNCATED. */
int32_t gta_decode_token(const uint8_t *src, uint32_t src_len, uint8_t mode,
                         struct gta_token *out);

/* Encode one modern Hangul syllable as a lead/trail pair. Returns 2 or
 * GTA_ERR_RANGE when cp is outside U+AC00..U+D7A3. */
int32_t gta_encode_hangul(uint32_t cp, uint8_t out[2]);

/* Decode one token from src and copy its bytes whole to dst[*dst_len..).
 * Returns the number of bytes appended (== consumed) or a GTA_ERR_* code.
 * On GTA_ERR_OVERFLOW (*dst_len + consumed > dst_cap) nothing is written. */
int32_t gta_append_token(uint8_t *dst, uint32_t dst_cap, uint32_t *dst_len,
                         const uint8_t *src, uint32_t src_len, uint8_t mode);

/* Greedy single-line scan. Declared break policy:
 *   - the only break opportunity is an ASCII space (0x20); a line never
 *     splits a Hangul pair or a control token;
 *   - the break point is the first space of a space run; the whole run is
 *     consumed (next_off = last space + 1) and none of it is counted in the
 *     line width. A space that itself does not fit breaks there too;
 *   - controls are zero-width and never overflow, so a run of controls can
 *     never stall the scan;
 *   - if the first word (no space seen yet) already exceeds max_width the
 *     result is GTA_ERR_UNBREAKABLE, never a split or an empty line;
 *   - reaching 0x00 or src_len ends the line (end_reached = 1).
 * Returns 0 or a GTA_ERR_* code. */
int32_t gta_scan_line(const uint8_t *src, uint32_t src_len, uint8_t mode,
                      uint32_t max_width, gta_width_fn width, void *ctx,
                      struct gta_line_scan *out);

#ifdef __cplusplus
}
#endif

#endif /* GTA_CODEC_H */
