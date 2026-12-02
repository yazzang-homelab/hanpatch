/* GTA Advance Korean text research bridge -- DIALOGUE slice (algorithms).
 * See gta_dialogue.h for the contract. No static storage, no libc. */
#include "gta_dialogue.h"

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int32_t fault(uint32_t code)
{
    gta_bind_fault(code);
    return -(int32_t)code;
}

static int32_t decode_fault(int32_t rc)
{
    return fault(rc == GTA_ERR_MODE ? GTA_FAULT_MODE : GTA_FAULT_DECODE);
}

static int is_linebreak(const struct gta_token *t)
{
    return t->kind == GTA_KIND_ASCII && (t->glyph == 0x0A || t->glyph == 0x0D);
}

/* ---- validation -------------------------------------------------------- */
int32_t gta_dialogue_check_text(const uint8_t *src, uint32_t bound)
{
    struct gta_token tok;
    uint32_t off = 0;
    int32_t rc;

    if (src == 0)
        return fault(GTA_FAULT_ARG);
    for (;;) {
        if (off >= bound)
            return fault(GTA_FAULT_DLG_MALFORMED);   /* no NUL inside the bound */
        rc = gta_decode_token(src + off, bound - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return decode_fault(rc);
        if (tok.kind == GTA_KIND_END)
            return (int32_t)off;
        if (is_linebreak(&tok))
            return fault(GTA_FAULT_DLG_LINEBREAK);
        off += tok.consumed;
    }
}

int32_t gta_dialogue_has_percent(const uint8_t *src, uint32_t bound)
{
    struct gta_token tok;
    uint32_t off = 0;
    int32_t rc;

    if (src == 0)
        return fault(GTA_FAULT_ARG);
    while (off < bound) {
        rc = gta_decode_token(src + off, bound - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return decode_fault(rc);
        if (tok.kind == GTA_KIND_END)
            return 0;
        if (tok.kind == GTA_KIND_ASCII && tok.glyph == '%')
            return 1;
        off += tok.consumed;
    }
    return fault(GTA_FAULT_DLG_MALFORMED);
}

/* ---- substitution ------------------------------------------------------ */
static int32_t append_bytes(uint8_t *dst, uint32_t cap, uint32_t *len,
                            const uint8_t *s, uint32_t n)
{
    uint32_t i;
    if (n > cap - *len)
        return fault(GTA_FAULT_DLG_OVERFLOW);
    for (i = 0; i < n; i++)
        dst[*len + i] = s[i];
    *len += n;
    return 0;
}

/* Copy a whole NUL-terminated value: KO tokens when the pack owns it,
 * otherwise plain ASCII bytes only. */
static int32_t append_value(const struct gta_pack_view *v, const uint8_t *s,
                            uint8_t *dst, uint32_t cap, uint32_t *len)
{
    uint32_t off = 0, bound;
    int32_t rc;

    if (s == 0)
        return fault(GTA_FAULT_DLG_MALFORMED);
    if (gta_pack_owns(v, s)) {
        struct gta_token tok;
        bound = gta_pack_remaining(v, s);
        for (;;) {
            if (off >= bound)
                return fault(GTA_FAULT_DLG_MALFORMED);
            rc = gta_decode_token(s + off, bound - off, GTA_MODE_KOREAN_PAIR, &tok);
            if (rc < 0)
                return decode_fault(rc);
            if (tok.kind == GTA_KIND_END)
                return 0;
            if (is_linebreak(&tok))
                return fault(GTA_FAULT_DLG_LINEBREAK);
            rc = gta_append_token(dst, cap, len, s + off, bound - off, GTA_MODE_KOREAN_PAIR);
            if (rc == GTA_ERR_OVERFLOW)
                return fault(GTA_FAULT_DLG_OVERFLOW);
            if (rc < 0)
                return decode_fault(rc);
            off += (uint32_t)rc;
        }
    }
    /* legacy value: ASCII only; bounded by the output cap so a missing NUL
     * becomes an overflow fault instead of an unbounded read */
    for (;;) {
        uint8_t b = s[off];
        if (b == 0)
            return 0;
        if (b >= 0x80 || b == 0x0A || b == 0x0D)
            return fault(GTA_FAULT_DLG_MALFORMED);
        rc = append_bytes(dst, cap, len, &b, 1);
        if (rc < 0)
            return rc;
        off++;
    }
}

int32_t gta_dialogue_substitute(const struct gta_pack_view *v,
                                const uint8_t *src, uint32_t bound,
                                uint8_t *dst, uint32_t dst_cap)
{
    struct gta_token tok;
    uint32_t off = 0, len = 0, cap;
    int32_t rc;

    if (v == 0 || src == 0 || dst == 0 || dst_cap == 0 || dst_cap > GTA_DLG_BUF_BYTES)
        return fault(GTA_FAULT_ARG);
    cap = dst_cap - 1;                         /* room for the NUL */
    for (;;) {
        if (off >= bound)
            return fault(GTA_FAULT_DLG_MALFORMED);
        rc = gta_decode_token(src + off, bound - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return decode_fault(rc);
        if (tok.kind == GTA_KIND_END)
            break;
        if (tok.kind != GTA_KIND_ASCII || tok.glyph != '%') {
            rc = gta_append_token(dst, cap, &len, src + off, bound - off, GTA_MODE_KOREAN_PAIR);
            if (rc == GTA_ERR_OVERFLOW)
                return fault(GTA_FAULT_DLG_OVERFLOW);
            if (rc < 0)
                return decode_fault(rc);
            off += (uint32_t)rc;
            continue;
        }
        if (off + 1 >= bound)
            return fault(GTA_FAULT_DLG_MALFORMED);
        {
            uint8_t sel = src[off + 1];
            if (sel >= '0' && sel <= '9') {
                uint8_t tmp[GTA_DLG_DIGITS_MAX + 1];
                uint32_t n = 0;
                gta_bind_dlg_format_uint(gta_bind_dlg_number((uint32_t)(sel - '0')), tmp);
                while (n <= GTA_DLG_DIGITS_MAX && tmp[n] != 0) {
                    if (tmp[n] < '0' || tmp[n] > '9')
                        return fault(GTA_FAULT_DLG_MALFORMED);
                    n++;
                }
                if (n > GTA_DLG_DIGITS_MAX || n == 0)
                    return fault(GTA_FAULT_DLG_MALFORMED);
                rc = append_bytes(dst, cap, &len, tmp, n);
            } else if (sel >= 'A' && sel <= 'Z') {
                uint32_t id = gta_bind_dlg_symbol(sel);
                rc = 0;
                if (id != 0)
                    rc = append_value(v, gta_bind_dlg_menu_text(id), dst, cap, &len);
            } else {
                return fault(GTA_FAULT_DLG_MALFORMED);
            }
            if (rc < 0)
                return rc;
        }
        off += 2;
    }
    dst[len] = 0;
    return (int32_t)len;
}

/* ---- pagination -------------------------------------------------------- */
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

/* One line scan at src[off] with the dialogue fault mapping. The same
 * routine measures the rows of the page and the bounded lookahead, so an
 * error in the line after the page faults exactly as it would on its own
 * page. Returns 0 or the negated fault (already reported). */
static int32_t scan_row(const struct gta_pack_view *v, const uint8_t *src,
                        uint32_t len, uint32_t off, struct gta_line_scan *scan)
{
    struct width_ctx wc;
    int32_t rc;

    wc.v = v;
    wc.err = 0;
    rc = gta_scan_line(src + off, len - off, GTA_MODE_KOREAN_PAIR,
                       GTA_DLG_WIDTH_PX, width_cb, &wc, scan);
    if (rc == GTA_ERR_UNBREAKABLE)
        return fault(GTA_FAULT_DLG_UNBREAKABLE);
    if (rc == GTA_ERR_WIDTH)
        return wc.err; /* gta_glyph_width already faulted */
    if (rc < 0)
        return decode_fault(rc);
    if (scan->terminated)
        return fault(GTA_FAULT_DLG_MALFORMED); /* NUL before declared len */
    if (scan->next_off == 0)
        return fault(GTA_FAULT_DLG_MALFORMED); /* no progress */
    return 0;
}

int32_t gta_dialogue_paginate(const struct gta_pack_view *v,
                              const uint8_t *src, uint32_t len,
                              uint32_t start, struct gta_dialogue_page *out)
{
    struct gta_line_scan scan;
    uint32_t off = start, row;
    int32_t rc;

    if (v == 0 || src == 0 || out == 0 || start > len)
        return fault(GTA_FAULT_ARG);
    out->rows = 0;
    for (row = 0; row < GTA_DLG_ROWS; row++) {
        out->line_off[row] = 0;
        out->line_len[row] = 0;
    }
    for (row = 0; row < GTA_DLG_ROWS && off < len; row++) {
        rc = scan_row(v, src, len, off, &scan);
        if (rc < 0)
            return rc;
        out->line_off[row] = off;
        out->line_len[row] = scan.break_off;
        out->rows = row + 1;
        off += scan.next_off;
    }
    /* Balance: a full page followed by exactly one more line would strand
     * that line alone on the next page ("WW / WW / WW" then "W"). Look one
     * line ahead; when it exhausts the text, give the third row back so the
     * four lines page as 2 + 2. Rows 1 and 2 each made progress, so the page
     * still advances past `start`. */
    if (out->rows == GTA_DLG_ROWS && off < len) {
        rc = scan_row(v, src, len, off, &scan);
        if (rc < 0)
            return rc;
        if (off + scan.next_off >= len) {
            off = out->line_off[GTA_DLG_ROWS - 1];
            out->line_off[GTA_DLG_ROWS - 1] = 0;
            out->line_len[GTA_DLG_ROWS - 1] = 0;
            out->rows = GTA_DLG_ROWS - 1;
        }
    }
    out->next_off = off;
    out->y0 = (out->rows == 1) ? GTA_DLG_ROW_PX : 0;
    return (int32_t)out->rows;
}

/* ---- message hook ------------------------------------------------------ */
static const uint8_t *select_text(const struct gta_pack_view *v, uint32_t id)
{
    uint32_t count = 0, n, i, lang;
    const uint8_t *dir = gta_bind_dlg_directory(&count);
    const uint8_t *desc, *pairs, *text;

    if (dir == 0 || id >= count)
        return 0;
    desc = dir + id * GTA_DLG_DESC_BYTES;
    n = rd32(desc + 4);
    pairs = gta_bind_dlg_resolve(rd32(desc + 8));
    if (pairs == 0)
        return 0;
    lang = gta_bind_dlg_language();
    for (i = 0; i < n; i++) {
        const uint8_t *pair = pairs + i * GTA_DLG_PAIR_BYTES;
        if (rd32(pair) != lang)
            continue;
        text = gta_bind_dlg_resolve(rd32(pair + 4));
        return (text != 0 && gta_pack_owns(v, text)) ? text : 0;
    }
    return 0;
}

static void clear_rows(void)
{
    gta_bind_dlg_clear_row(0, 0, 28);
    gta_bind_dlg_clear_row(0, 8, 28);
    gta_bind_dlg_clear_row(0, 16, 28);
}

static void tick(void)
{
    gta_bind_dlg_tick_a();
    gta_bind_dlg_tick_b();
    gta_bind_dlg_tick_c();
}

int32_t gta_hook_show_message(uint32_t message_id, uint32_t flag)
{
    struct gta_pack_view v;
    struct gta_dialogue_page page;
    uint8_t buf[GTA_DLG_BUF_BYTES];
    const uint8_t *text, *src;
    uint32_t len = 0, off = 0, bound, i, keys;
    int32_t rc;

    message_id &= 0xFFFFu;
    bound = 0;
    text = gta_bind_pack(&bound);
    rc = gta_pack_open(text, bound, &v);
    if (rc < 0)
        return fault((uint32_t)(-rc));
    text = select_text(&v, message_id);
    if (text == 0)
        return gta_bind_dlg_legacy_message(message_id, flag);

    if (gta_bind_dlg_skip_get() != 0)
        return 1;
    if (gta_bind_dlg_ready() == 0)
        return 0;

    bound = gta_pack_remaining(&v, text);
    rc = gta_dialogue_check_text(text, bound);
    if (rc < 0)
        return rc;
    len = (uint32_t)rc;

    gta_bind_dlg_begin_bg();
    gta_bind_dlg_begin_a(flag);
    gta_bind_dlg_begin_b(flag);

    rc = gta_dialogue_has_percent(text, bound);
    if (rc < 0)
        return rc;
    src = text;
    if (rc == 1) {
        rc = gta_dialogue_substitute(&v, text, bound, buf, GTA_DLG_BUF_BYTES);
        if (rc < 0)
            return rc;
        src = buf;
        len = (uint32_t)rc;
    }

    for (;;) {
        clear_rows();
        rc = gta_dialogue_paginate(&v, src, len, off, &page);
        if (rc < 0)
            return rc;
        if (page.rows == 0)
            break;
        for (i = 0; i < page.rows; i++) {
            rc = gta_span_draw(src + page.line_off[i], page.line_len[i],
                               GTA_MODE_KOREAN_PAIR, GTA_DLG_CENTER_X,
                               page.y0 + (int32_t)i * GTA_DLG_ROW_PX, GTA_ALIGN_CENTER);
            /* centred at 112 with width <= 224 the final cursor is >= 0, so
             * a negative return here can only be a returning host fault */
            if (rc < 0)
                return rc;
        }
        for (i = 0; i < GTA_DLG_MIN_TICKS; i++)
            tick();
        for (;;) {
            keys = gta_bind_dlg_keys() & (GTA_DLG_KEY_A | GTA_DLG_KEY_B);
            if (keys != 0)
                break;
            tick();
        }
        gta_bind_dlg_ack(GTA_DLG_ACK_ID);
        if (gta_bind_dlg_keys() & GTA_DLG_KEY_B) {
            gta_bind_dlg_skip_set();
            break;
        }
        off = page.next_off;
    }
    gta_bind_dlg_end_a();
    gta_bind_dlg_end_b();
    return 1;
}
