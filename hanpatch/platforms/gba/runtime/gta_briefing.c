/* GTA Advance Korean text research bridge -- BRIEFING line selection.
 * See gta_briefing.h for the contract. No static storage, no libc, the
 * source text is never written or copied. */
#include "gta_briefing.h"

static int32_t fault(uint32_t code)
{
    gta_bind_fault(code);
    return -(int32_t)code;
}

static int32_t decode_fault(int32_t rc)
{
    return fault(rc == GTA_ERR_MODE ? GTA_FAULT_MODE : GTA_FAULT_DECODE);
}

/* Whole-span structural validation: every token decodes, no 0x00 and no
 * 0x0D inside the explicit bound. Width is not consulted here. */
static int32_t check_span(const uint8_t *src, uint32_t len)
{
    struct gta_token tok;
    uint32_t off = 0;
    int32_t rc;

    while (off < len) {
        rc = gta_decode_token(src + off, len - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return decode_fault(rc);
        if (tok.kind == GTA_KIND_END)
            return fault(GTA_FAULT_BRF_MALFORMED);
        if (tok.kind == GTA_KIND_ASCII && tok.glyph == GTA_BRF_CR)
            return fault(GTA_FAULT_BRF_CR);
        off += tok.consumed;
    }
    return 0;
}

struct width_ctx {
    const struct gta_pack_view *v;
    int32_t err;     /* first negative gta_glyph_width result (already faulted) */
};

static int32_t width_cb(void *ctx, uint16_t glyph)
{
    struct width_ctx *c = (struct width_ctx *)ctx;
    int32_t w = gta_glyph_width(c->v, glyph);
    if (w < 0 && c->err == 0)
        c->err = w;
    return w;
}

int32_t gta_briefing_select(const struct gta_pack_view *v,
                            const uint8_t *src, uint32_t len,
                            int32_t requested_line,
                            struct gta_briefing_line *out)
{
    struct gta_line_scan scan;
    struct width_ctx wc;
    uint32_t off = 0, count = 0, seg_end;
    int32_t rc;

    if (out != 0) {
        out->selected = 0;
        out->offset = 0;
        out->length = 0;
        out->width = 0;
    }
    if (v == 0 || src == 0 || out == 0)
        return fault(GTA_FAULT_ARG);

    rc = check_span(src, len);
    if (rc < 0)
        return rc;

    /* After check_span every byte 0x20 / 0x0A in the span is a whole ASCII
     * token: pair trail bytes are >= 0x80 and an '@d' control's second byte
     * is a digit, so a byte scan for them never lands inside a token. */
    while (off < len) {
        /* original 0x080072C6: skip spaces and line feeds while the line is
         * still empty; the skipped bytes belong to no line */
        while (off < len && (src[off] == GTA_BRF_SPACE || src[off] == GTA_BRF_LF))
            off++;
        if (off >= len)
            break;
        /* hard break: the segment ends at the next 0x0A (0x080072DE) */
        seg_end = off;
        while (seg_end < len && src[seg_end] != GTA_BRF_LF)
            seg_end++;

        wc.v = v;
        wc.err = 0;
        rc = gta_scan_line(src + off, seg_end - off, GTA_MODE_KOREAN_PAIR,
                           GTA_BRF_WIDTH_PX, width_cb, &wc, &scan);
        if (rc == GTA_ERR_UNBREAKABLE)
            return fault(GTA_FAULT_DLG_UNBREAKABLE);
        if (rc == GTA_ERR_WIDTH)
            return wc.err;            /* gta_glyph_width already faulted */
        if (rc < 0)
            return decode_fault(rc);
        if (scan.break_off == 0 || scan.next_off == 0)
            return fault(GTA_FAULT_BRF_MALFORMED); /* no progress: cannot happen after the skip */

        if (requested_line >= 0 && (uint32_t)requested_line == count) {
            out->selected = 1;
            out->offset = off;
            out->length = scan.break_off;
            out->width = scan.width;
        }
        count++;
        off += scan.next_off;
    }
    return (int32_t)count;
}
