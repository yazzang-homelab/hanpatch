/* GTA Advance shared Korean text codec -- freestanding implementation.
 * See gta_codec.h for the contract. No libc, no globals, no allocation.
 * This is the algorithmic core only; it is not wired into the ROM. */
#include "gta_codec.h"

static int32_t control_digit(uint8_t b)
{
    return (b == '0' || b == '8' || b == '9') ? 1 : 0;
}

int32_t gta_decode_token(const uint8_t *src, uint32_t src_len, uint8_t mode,
                         struct gta_token *out)
{
    uint8_t b;

    if (src == 0 || out == 0)
        return GTA_ERR_ARG;
    if (mode != GTA_MODE_LEGACY_BYTE && mode != GTA_MODE_KOREAN_PAIR)
        return GTA_ERR_MODE;
    if (src_len == 0)
        return GTA_ERR_TRUNCATED;

    b = src[0];
    if (b == 0x00) {
        out->kind = GTA_KIND_END;
        out->consumed = 1;
        out->glyph = 0;
        return 0;
    }
    if (b == GTA_CONTROL_PREFIX && src_len >= 2 && control_digit(src[1])) {
        out->kind = GTA_KIND_CONTROL;
        out->consumed = 2;
        out->glyph = src[1];
        return 0;
    }
    if (b < 0x80) {
        out->kind = GTA_KIND_ASCII;
        out->consumed = 1;
        out->glyph = b;
        return 0;
    }
    if (mode == GTA_MODE_LEGACY_BYTE) {
        out->kind = GTA_KIND_LEGACY;
        out->consumed = 1;
        out->glyph = b;
        return 0;
    }
    /* KOREAN_PAIR, b >= 0x80 */
    if (b > GTA_LEAD_MAX)
        return GTA_ERR_BAD_LEAD;
    if (src_len < 2)
        return GTA_ERR_TRUNCATED;
    if (src[1] < GTA_TRAIL_MIN)
        return GTA_ERR_BAD_TRAIL;
    {
        uint32_t index = ((uint32_t)(b - GTA_LEAD_MIN) << 7) |
                         (uint32_t)(src[1] - GTA_TRAIL_MIN);
        if (index >= GTA_HANGUL_COUNT)
            return GTA_ERR_RANGE;
        out->kind = GTA_KIND_HANGUL;
        out->consumed = 2;
        out->glyph = (uint16_t)(GTA_EXT_GLYPH_BASE + index);
    }
    return 0;
}

int32_t gta_encode_hangul(uint32_t cp, uint8_t out[2])
{
    uint32_t index;

    if (out == 0)
        return GTA_ERR_ARG;
    if (cp < GTA_HANGUL_BASE || cp >= GTA_HANGUL_BASE + GTA_HANGUL_COUNT)
        return GTA_ERR_RANGE;
    index = cp - GTA_HANGUL_BASE;
    out[0] = (uint8_t)(GTA_LEAD_MIN + (index >> 7));
    out[1] = (uint8_t)(GTA_TRAIL_MIN + (index & 127u));
    return 2;
}

int32_t gta_append_token(uint8_t *dst, uint32_t dst_cap, uint32_t *dst_len,
                         const uint8_t *src, uint32_t src_len, uint8_t mode)
{
    struct gta_token tok;
    int32_t rc;
    uint32_t i;

    if (dst == 0 || dst_len == 0)
        return GTA_ERR_ARG;
    if (*dst_len > dst_cap)
        return GTA_ERR_ARG;
    rc = gta_decode_token(src, src_len, mode, &tok);
    if (rc < 0)
        return rc;
    if (dst_cap - *dst_len < tok.consumed)
        return GTA_ERR_OVERFLOW;
    for (i = 0; i < tok.consumed; i++)
        dst[*dst_len + i] = src[i];
    *dst_len += tok.consumed;
    return (int32_t)tok.consumed;
}

int32_t gta_scan_line(const uint8_t *src, uint32_t src_len, uint8_t mode,
                      uint32_t max_width, gta_width_fn width, void *ctx,
                      struct gta_line_scan *out)
{
    uint32_t off = 0, w = 0, tokens = 0;
    uint32_t have_break = 0, brk_off = 0, brk_next = 0, brk_w = 0, brk_tokens = 0;
    uint32_t in_space_run = 0;
    struct gta_token tok;
    int32_t rc, adv;

    if (src == 0 || width == 0 || out == 0)
        return GTA_ERR_ARG;
    if (mode != GTA_MODE_LEGACY_BYTE && mode != GTA_MODE_KOREAN_PAIR)
        return GTA_ERR_MODE;

    for (;;) {
        if (off >= src_len) {
            out->break_off = off;
            out->next_off = off;
            out->width = w;
            out->tokens = tokens;
            out->end_reached = 1;
            out->terminated = 0;
            return 0;
        }
        rc = gta_decode_token(src + off, src_len - off, mode, &tok);
        if (rc < 0)
            return rc;
        if (tok.kind == GTA_KIND_END) {
            out->break_off = off;
            out->next_off = off + 1;
            out->width = w;
            out->tokens = tokens;
            out->end_reached = 1;
            out->terminated = 1;
            return 0;
        }
        if (tok.kind == GTA_KIND_CONTROL) {
            tokens++;
            off += tok.consumed;
            in_space_run = 0;
            continue;
        }
        if (tok.kind == GTA_KIND_ASCII && tok.glyph == 0x20) {
            if (!in_space_run) {
                in_space_run = 1;
                have_break = 1;
                brk_off = off;
                brk_w = w;
                brk_tokens = tokens;
            }
            brk_next = off + 1;
            adv = width(ctx, 0x20);
            if (adv < 0)
                return GTA_ERR_WIDTH;
            if (w + (uint32_t)adv > max_width) {
                /* the space itself does not fit: break here, drop it */
                out->break_off = brk_off;
                out->next_off = brk_next;
                out->width = brk_w;
                out->tokens = brk_tokens;
                out->end_reached = 0;
                out->terminated = 0;
                return 0;
            }
            w += (uint32_t)adv;
            tokens++;
            off += 1;
            continue;
        }
        in_space_run = 0;
        adv = width(ctx, tok.glyph);
        if (adv < 0)
            return GTA_ERR_WIDTH;
        if (w + (uint32_t)adv > max_width) {
            if (!have_break)
                return GTA_ERR_UNBREAKABLE;
            out->break_off = brk_off;
            out->next_off = brk_next;
            out->width = brk_w;
            out->tokens = brk_tokens;
            out->end_reached = 0;
            out->terminated = 0;
            return 0;
        }
        w += (uint32_t)adv;
        tokens++;
        off += tok.consumed;
    }
}
