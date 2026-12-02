/* GTA Advance Korean text research bridge -- drawing / metrics slice.
 * Contract, original-routine facts and pack layout: gta_renderer.h.
 * Freestanding: no libc, no static writable state. */
#include "gta_renderer.h"

/* ---------------------------------------------------------------------- */
/* pack access                                                             */
/* ---------------------------------------------------------------------- */

static uint32_t rd32(const uint8_t *p, uint32_t off)
{
    return (uint32_t)p[off] | ((uint32_t)p[off + 1] << 8) |
           ((uint32_t)p[off + 2] << 16) | ((uint32_t)p[off + 3] << 24);
}

static uint32_t rd16(const uint8_t *p, uint32_t off)
{
    return (uint32_t)p[off] | ((uint32_t)p[off + 1] << 8);
}

struct interval {
    uint32_t off;
    uint32_t size;
};

/* [off, off+size) must lie inside [GTA_PACK_HEADER_BYTES, len); size > 0.
 * Overflow-safe: every comparison is done on the remaining space. */
static int interval_ok(uint32_t len, uint32_t off, uint32_t size)
{
    if (size == 0)
        return 0;
    if (off < GTA_PACK_HEADER_BYTES || off >= len)
        return 0;
    return size <= len - off;
}

static int intervals_disjoint(const struct interval *a, const struct interval *b)
{
    /* both already proven inside len, so the sums cannot wrap */
    return (a->off + a->size <= b->off) || (b->off + b->size <= a->off);
}

int32_t gta_pack_open(const uint8_t *pack, uint32_t len, struct gta_pack_view *out)
{
    struct interval iv[6];
    uint32_t n, i, prev;

    if (out == 0)
        return -(int32_t)GTA_FAULT_ARG;
    if (pack == 0 || len < GTA_PACK_HEADER_BYTES)
        return -(int32_t)GTA_FAULT_PACK_HEADER;
    if (rd32(pack, GTA_PACK_OFF_MAGIC) != GTA_PACK_MAGIC)
        return -(int32_t)GTA_FAULT_PACK_HEADER;
    if (rd32(pack, GTA_PACK_OFF_VERSION) != GTA_PACK_VERSION)
        return -(int32_t)GTA_FAULT_PACK_HEADER;
    if (rd32(pack, GTA_PACK_OFF_TOTAL) != len)
        return -(int32_t)GTA_FAULT_PACK_HEADER;
    n = rd32(pack, GTA_PACK_OFF_COUNT);
    if (n == 0 || n > GTA_HANGUL_COUNT)
        return -(int32_t)GTA_FAULT_PACK_HEADER;

    out->pack = pack;
    out->len = len;
    out->text_off = rd32(pack, GTA_PACK_OFF_TEXT_OFF);
    out->text_len = rd32(pack, GTA_PACK_OFF_TEXT_LEN);
    out->count = n;
    out->index_off = rd32(pack, GTA_PACK_OFF_INDEX);
    out->small_off = rd32(pack, GTA_PACK_OFF_SMALL);
    out->large_off = rd32(pack, GTA_PACK_OFF_LARGE);
    out->small_adv_off = rd32(pack, GTA_PACK_OFF_SMALL_ADV);
    out->large_adv_off = rd32(pack, GTA_PACK_OFF_LARGE_ADV);

    iv[0].off = out->text_off;      iv[0].size = out->text_len;
    iv[1].off = out->index_off;     iv[1].size = n * 2u;
    iv[2].off = out->small_off;     iv[2].size = n * GTA_SMALL_MASK_BYTES;
    iv[3].off = out->large_off;     iv[3].size = n * GTA_LARGE_MASK_BYTES;
    iv[4].off = out->small_adv_off; iv[4].size = n;
    iv[5].off = out->large_adv_off; iv[5].size = n;

    /* n <= 11172 above, so every fixed-stride product in iv fits u32. */
    for (i = 0; i < 6; i++)
        if (!interval_ok(len, iv[i].off, iv[i].size))
            return -(int32_t)GTA_FAULT_PACK_SPAN;

    for (i = 0; i < 6; i++) {
        uint32_t j;
        for (j = i + 1; j < 6; j++)
            if (!intervals_disjoint(&iv[i], &iv[j]))
                return -(int32_t)GTA_FAULT_PACK_SPAN;
    }

    /* Sorted absolute index: strictly increasing, all < 11172. Checked once
     * here so every later lookup may binary search without re-walking. */
    prev = 0;
    for (i = 0; i < n; i++) {
        uint32_t idx = rd16(pack, out->index_off + i * 2u);
        if (idx >= GTA_HANGUL_COUNT)
            return -(int32_t)GTA_FAULT_PACK_INDEX;
        if (i != 0 && idx <= prev)
            return -(int32_t)GTA_FAULT_PACK_INDEX;
        prev = idx;
    }
    return 0;
}

int32_t gta_pack_owns(const struct gta_pack_view *v, const uint8_t *str)
{
    uintptr_t base, lo, hi, p;
    if (v == 0 || v->pack == 0 || str == 0)
        return 0;
    base = (uintptr_t)v->pack;
    lo = base + v->text_off;
    hi = lo + v->text_len;
    p = (uintptr_t)str;
    return (p >= lo && p < hi) ? 1 : 0;
}

uint32_t gta_pack_remaining(const struct gta_pack_view *v, const uint8_t *str)
{
    uintptr_t end;
    if (!gta_pack_owns(v, str))
        return 0;
    end = (uintptr_t)v->pack + v->text_off + v->text_len;
    return (uint32_t)(end - (uintptr_t)str);
}

int32_t gta_pack_slot(const struct gta_pack_view *v, uint32_t syllable_index)
{
    uint32_t lo = 0, hi;

    if (v == 0 || syllable_index >= GTA_HANGUL_COUNT)
        return -1;
    hi = v->count;
    while (lo < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        uint32_t idx = rd16(v->pack, v->index_off + mid * 2u);
        if (idx == syllable_index)
            return (int32_t)mid;
        if (idx < syllable_index)
            lo = mid + 1;
        else
            hi = mid;
    }
    return -1;
}

/* Ink row y of the mask of `slot`, MSB = leftmost pixel (bit width-1 is
 * column 0). Small: one byte per row. Large: little-endian u16 per row. */
static uint32_t mask_row(const struct gta_pack_view *v, int32_t slot, uint32_t small_font,
                         uint32_t y)
{
    if (small_font)
        return v->pack[v->small_off + (uint32_t)slot * GTA_SMALL_MASK_BYTES + y];
    return rd16(v->pack, v->large_off + (uint32_t)slot * GTA_LARGE_MASK_BYTES + y * 2u);
}

int32_t gta_pack_glyph_check(const struct gta_pack_view *v, int32_t slot, uint32_t small_font)
{
    uint32_t width, adv, y, any = 0, rightmost = 0;

    if (v == 0 || slot < 0 || (uint32_t)slot >= v->count)
        return -(int32_t)GTA_FAULT_GLYPH_CELL;
    if (small_font) {
        width = GTA_SMALL_CELL_WIDTH;
        adv = v->pack[v->small_adv_off + (uint32_t)slot];
    } else {
        width = GTA_LARGE_CELL_WIDTH;
        adv = v->pack[v->large_adv_off + (uint32_t)slot];
    }
    if (adv == 0 || (adv & 1u) || adv > width)
        return -(int32_t)GTA_FAULT_GLYPH_CELL;
    for (y = 0; y < width; y++) {
        uint32_t row = mask_row(v, slot, small_font, y), x;
        if (row == 0)
            continue;
        if (small_font) {
            /* ink in the last row / column: its shadow would leave the cell */
            if (y == width - 1u || (row & 1u))
                return -(int32_t)GTA_FAULT_GLYPH_CELL;
        } else {
            /* outlined body needs the ring (1 px all round) and the ring's
             * shadow (1 more px right/below) inside the cell: rows/cols 1..13 */
            if (y < GTA_LARGE_BODY_MIN || y > GTA_LARGE_BODY_MAX)
                return -(int32_t)GTA_FAULT_GLYPH_CELL;
            if (row & ~(((1u << (GTA_LARGE_BODY_MAX - GTA_LARGE_BODY_MIN + 1u)) - 1u)
                        << (width - 1u - GTA_LARGE_BODY_MAX)))
                return -(int32_t)GTA_FAULT_GLYPH_CELL;
        }
        any = 1;
        for (x = 0; x < width; x++) {
            /* exclusive rightmost painted column: small ink+shadow = x+2,
             * large body+ring+shadow = x+3 */
            uint32_t right = x + (small_font ? 2u : 3u);
            if ((row & (1u << (width - 1u - x))) && right > rightmost)
                rightmost = right;
        }
    }
    if (!any || rightmost > adv)
        return -(int32_t)GTA_FAULT_GLYPH_CELL;
    return (int32_t)adv;
}

/* Expanded cell byte offset of pixel (x, y). Small: linear 8x8. Large:
 * TL +0x00, TR +0x40, BL +0x80, BR +0xC0, each an 8x8 linear quadrant. */
static uint32_t cell_offset(uint32_t x, uint32_t y, uint32_t small_font)
{
    if (small_font)
        return y * 8u + x;
    return ((y >> 3) * 0x80u) + ((x >> 3) * 0x40u) + ((y & 7u) * 8u) + (x & 7u);
}

int32_t gta_pack_expand_glyph(const struct gta_pack_view *v, int32_t slot, uint32_t small_font,
                              uint8_t *out, uint32_t capacity)
{
    uint32_t width, bytes, ink_index, shadow_index, y, x, i;
    int32_t rc;

    rc = gta_pack_glyph_check(v, slot, small_font);
    if (rc < 0)
        return rc;
    if (small_font) {
        width = GTA_SMALL_CELL_WIDTH; bytes = GTA_SMALL_CELL_BYTES;
        ink_index = GTA_SMALL_INK; shadow_index = GTA_SMALL_SHADOW;
    } else {
        width = GTA_LARGE_CELL_WIDTH; bytes = GTA_LARGE_CELL_BYTES;
        ink_index = GTA_LARGE_INK; shadow_index = GTA_LARGE_SHADOW;
    }
    if (out == 0 || capacity < bytes)
        return -(int32_t)GTA_FAULT_ARG;
    for (i = 0; i < bytes; i++)
        out[i] = 0;
    if (small_font) {
        /* Shadow first, ink second, so ink always wins where both land. The
         * check above guarantees no ink in row/column 7, so every shadow
         * pixel written here is inside the cell. */
        for (y = 0; y < width; y++) {
            uint32_t row = mask_row(v, slot, small_font, y);
            for (x = 0; x < width; x++) {
                if (!(row & (1u << (width - 1u - x))))
                    continue;
                out[cell_offset(x + 1u, y + 1u, 1)] = (uint8_t)shadow_index;
                out[cell_offset(x + 1u, y, 1)] = (uint8_t)shadow_index;
                out[cell_offset(x, y + 1u, 1)] = (uint8_t)shadow_index;
            }
        }
        for (y = 0; y < width; y++) {
            uint32_t row = mask_row(v, slot, small_font, y);
            for (x = 0; x < width; x++)
                if (row & (1u << (width - 1u - x)))
                    out[cell_offset(x, y, 1)] = (uint8_t)ink_index;
        }
        return (int32_t)bytes;
    }
    /* Large outlined: pass 1 ring at every 8-neighbour of body; pass 2 body
     * overwrites ring; pass 3 shadow at (+1,+1) of body|ring only where the
     * cell is still transparent. The check above bounds body to 1..13 on
     * both axes, so ring lands in 0..14 and shadow in 1..15: never outside. */
    for (y = 0; y < width; y++) {
        uint32_t row = mask_row(v, slot, 0, y);
        for (x = 0; x < width; x++) {
            int32_t dx, dy;
            if (!(row & (1u << (width - 1u - x))))
                continue;
            for (dy = -1; dy <= 1; dy++)
                for (dx = -1; dx <= 1; dx++)
                    out[cell_offset((uint32_t)((int32_t)x + dx), (uint32_t)((int32_t)y + dy), 0)] =
                        (uint8_t)GTA_LARGE_RING;
        }
    }
    for (y = 0; y < width; y++) {
        uint32_t row = mask_row(v, slot, 0, y);
        for (x = 0; x < width; x++)
            if (row & (1u << (width - 1u - x)))
                out[cell_offset(x, y, 0)] = (uint8_t)ink_index;
    }
    for (y = 0; y + 1u < width; y++) {
        for (x = 0; x + 1u < width; x++) {
            uint32_t here = out[cell_offset(x, y, 0)];
            uint32_t target;
            if (here != GTA_LARGE_BODY && here != GTA_LARGE_RING)
                continue;
            target = cell_offset(x + 1u, y + 1u, 0);
            if (out[target] == 0)
                out[target] = (uint8_t)shadow_index;
        }
    }
    return (int32_t)bytes;
}

/* Open the bound pack or fault. Returns 0 on success, -(code) otherwise. */
static int32_t open_or_fault(struct gta_pack_view *v)
{
    uint32_t len = 0;
    const uint8_t *pack = gta_bind_pack(&len);
    int32_t rc = gta_pack_open(pack, len, v);
    if (rc != 0) {
        gta_bind_fault((uint32_t)(-rc));
        return rc;
    }
    return 0;
}

/* Validated advance of a codec glyph id >= 0x100 for the current font, or a
 * fault. Never truncates the id. */
static int32_t ext_advance_or_fault(const struct gta_pack_view *v, uint16_t glyph,
                                    uint32_t small_font, int32_t *slot_out)
{
    int32_t slot, adv;
    if (v == 0) {
        gta_bind_fault(GTA_FAULT_ARG);
        return -(int32_t)GTA_FAULT_ARG;
    }
    slot = gta_pack_slot(v, (uint32_t)glyph - GTA_EXT_GLYPH_BASE);
    if (slot < 0) {
        gta_bind_fault(GTA_FAULT_GLYPH_MISSING);
        return -(int32_t)GTA_FAULT_GLYPH_MISSING;
    }
    adv = gta_pack_glyph_check(v, slot, small_font);
    if (adv < 0) {
        gta_bind_fault((uint32_t)(-adv));
        return adv;
    }
    *slot_out = slot;
    return adv;
}

/* ---------------------------------------------------------------------- */
/* exact legacy metrics                                                    */
/* ---------------------------------------------------------------------- */

/* 0x08064134: 0x92 -> apostrophe, toupper remap, index = byte - 32 (negative
 * => 0), table byte + 2 rounded up to even. */
int32_t gta_legacy_glyph_width(uint32_t byte)
{
    struct gta_font_globals g;
    int32_t idx, w;

    byte &= 0xFFu;
    if (byte == 0x92u)
        byte = 0x27u;
    byte = gta_bind_toupper(byte) & 0xFFu;
    idx = (int32_t)byte - 32;
    if (idx < 0)
        return 0;
    gta_bind_font_globals(&g);
    w = (int32_t)g.width_table[idx] + 2;
    if (w & 1)
        w += 1;
    return w;
}

/* Original "@0/@8/@9" test: byte after '@' is '8', '9' or '0'. */
static int legacy_is_control_digit(uint8_t b)
{
    return (b == '8' || b == '9' || b == '0');
}

/* 0x08064174: sum of glyph widths; "@d" skips both bytes; LF/CR are NOT
 * special here (index < 0 in the table => width 0, like the original). */
int32_t gta_legacy_string_width(const uint8_t *str)
{
    int32_t total = 0;
    uint8_t b;

    if (str == 0)
        return 0;
    for (;;) {
        b = *str++;
        if (b == 0)
            return total;
        if (b == GTA_CONTROL_PREFIX && legacy_is_control_digit(*str)) {
            str++;
            continue;
        }
        total += gta_legacy_glyph_width(b);
    }
}

/* ---------------------------------------------------------------------- */
/* engine-aware glyph API                                                  */
/* ---------------------------------------------------------------------- */

int32_t gta_glyph_width(const struct gta_pack_view *v, uint16_t glyph)
{
    struct gta_font_globals g;
    int32_t slot;

    if (glyph < GTA_EXT_GLYPH_BASE)
        return gta_legacy_glyph_width(glyph);
    gta_bind_font_globals(&g);
    return ext_advance_or_fault(v, glyph, g.small_font, &slot);
}

/* Destination tile address for pixel (x, y): dest_base + (x>>3)*64 +
 * (y>>3)*tiles_per_row*64, exactly as 0x08063C70 computes it. */
static uint32_t dest_tile(const struct gta_font_globals *g, int32_t x, int32_t y)
{
    int32_t tx = x >> 3, ty = y >> 3;
    return g->dest_base + ((uint32_t)tx << 6) + (((uint32_t)ty * g->tiles_per_row) << 6);
}

/* Legacy clipping of 0x08063C70. Returns 0 when the glyph is skipped. */
static int glyph_visible(int32_t x, int32_t y, int32_t advance)
{
    if (x > GTA_SCREEN_MAX_X || y > GTA_SCREEN_MAX_Y || y < 0 || x <= -16)
        return 0;
    if (x & 1)
        x += 1;
    if (x + advance <= 0)
        return 0;
    return 1;
}

int32_t gta_glyph_draw(const struct gta_pack_view *v, uint16_t glyph, int32_t x, int32_t y)
{
    struct gta_font_globals g;
    int32_t slot = -1, adv, xin, tcol, rc;
    /* Bounded stack expansion of the selected mask; no RAM global. */
    uint8_t cell[GTA_LARGE_CELL_BYTES];

    if (glyph < GTA_EXT_GLYPH_BASE) {
        gta_bind_legacy_draw_glyph(glyph, x, y);
        return 0;
    }
    gta_bind_font_globals(&g);
    adv = ext_advance_or_fault(v, glyph, g.small_font, &slot);
    if (adv < 0)
        return adv;
    if (!glyph_visible(x, y, adv))
        return 0;
    rc = gta_pack_expand_glyph(v, slot, g.small_font, cell, sizeof cell);
    if (rc < 0) {
        gta_bind_fault((uint32_t)(-rc));
        return rc;
    }
    if (x & 1)
        x += 1;
    tcol = x >> 3;
    xin = x - tcol * 8;

    if (g.small_font) {
        gta_bind_blit_cell8(dest_tile(&g, x, y), xin, cell, tcol);
        return 0;
    }

    /* The original dims an unselected large label by pointing the cell base
     * at a second sheet (0x0883F7B0) whose glyphs carry darker indices; pack
     * cells are drawn instead, so apply that sheet's measured index map
     * (body 1 -> 5, ring 8 -> 12; shadow 9 and hole 0 unchanged). */
    if (g.cell_base == GTA_LARGE_DIM_CELL_BASE) {
        uint32_t i;
        for (i = 0; i < GTA_LARGE_CELL_BYTES; i++) {
            if (cell[i] == GTA_LARGE_BODY)
                cell[i] = (uint8_t)GTA_LARGE_DIM_BODY;
            else if (cell[i] == GTA_LARGE_RING)
                cell[i] = (uint8_t)GTA_LARGE_DIM_RING;
        }
    }

    /* Large: TL, BL at column x; TR, BR at column x+8 only when adv > 8,
     * matching the original quadrant order 0x00, 0x80, then 0x40, 0xC0. */
    {
        uint32_t top = dest_tile(&g, x, y);
        uint32_t row = g.tiles_per_row << 6;
        gta_bind_blit_cell8(top, xin, cell + 0x00, tcol);
        gta_bind_blit_cell8(top + row, xin, cell + 0x80, tcol);
        if (adv > 8) {
            int32_t x2 = x + 8;
            int32_t tcol2 = x2 >> 3;
            int32_t xin2 = x2 - tcol2 * 8;
            uint32_t top2 = dest_tile(&g, x2, y);
            gta_bind_blit_cell8(top2, xin2, cell + 0x40, tcol2);
            gta_bind_blit_cell8(top2 + row, xin2, cell + 0xC0, tcol2);
        }
    }
    return 0;
}

/* ---------------------------------------------------------------------- */
/* explicit span API                                                       */
/* ---------------------------------------------------------------------- */

static int32_t token_or_fault(const uint8_t *src, uint32_t len, uint8_t mode,
                              struct gta_token *tok)
{
    int32_t rc = gta_decode_token(src, len, mode, tok);
    if (rc < 0) {
        uint32_t code = (rc == GTA_ERR_MODE) ? GTA_FAULT_MODE : GTA_FAULT_DECODE;
        gta_bind_fault(code);
        return -(int32_t)code;
    }
    return 0;
}

/* Width of the whole span (all lines summed, like the original string_width
 * which has no LF handling). Controls are zero-width. */
static int32_t span_width_v(const struct gta_pack_view *v, const uint8_t *src,
                            uint32_t src_len, uint8_t mode)
{
    uint32_t off = 0;
    int32_t total = 0, w, rc;
    struct gta_token tok;

    if (mode != GTA_MODE_LEGACY_BYTE && mode != GTA_MODE_KOREAN_PAIR) {
        gta_bind_fault(GTA_FAULT_MODE);
        return -GTA_FAULT_MODE;
    }
    while (off < src_len) {
        rc = token_or_fault(src + off, src_len - off, mode, &tok);
        if (rc < 0)
            return rc;
        if (tok.kind == GTA_KIND_END)
            break;
        off += tok.consumed;
        if (tok.kind == GTA_KIND_CONTROL)
            continue;
        w = gta_glyph_width(v, tok.glyph);
        if (w < 0)
            return w;
        total += w;
    }
    return total;
}

int32_t gta_span_width(const uint8_t *src, uint32_t src_len, uint8_t mode)
{
    struct gta_pack_view v;
    int32_t rc;

    rc = open_or_fault(&v);
    if (rc < 0)
        return rc;
    if (src == 0) {
        gta_bind_fault(GTA_FAULT_ARG);
        return -(int32_t)GTA_FAULT_ARG;
    }
    return span_width_v(&v, src, src_len, mode);
}

static int32_t span_draw_v(const struct gta_pack_view *v, const uint8_t *src,
                           uint32_t src_len, uint8_t mode,
                           int32_t x, int32_t y, uint8_t align)
{
    struct gta_font_globals g;
    struct gta_token tok;
    uint32_t off = 0;
    int32_t width, x0, w, rc;

    width = span_width_v(v, src, src_len, mode);
    if (width < 0)
        return width;
    if (align == GTA_ALIGN_CENTER)
        x -= width >> 1;          /* asrs #1 like 0x08064038 */
    else if (align == GTA_ALIGN_RIGHT)
        x -= width;
    x0 = x;
    gta_bind_font_globals(&g);

    while (off < src_len) {
        rc = token_or_fault(src + off, src_len - off, mode, &tok);
        if (rc < 0)
            return rc;
        if (tok.kind == GTA_KIND_END)
            break;
        off += tok.consumed;
        if (tok.kind == GTA_KIND_CONTROL)
            continue;
        if (tok.kind == GTA_KIND_ASCII && (tok.glyph == 0x0A || tok.glyph == 0x0D)) {
            x = x0;
            y += g.small_font ? 8 : 16;
            continue;
        }
        rc = gta_glyph_draw(v, tok.glyph, x, y);
        if (rc < 0)
            return rc;
        w = gta_glyph_width(v, tok.glyph);
        if (w < 0)
            return w;
        x += w;
        if (x > GTA_SCREEN_MAX_X)
            break;                /* original loops stop past column 239 */
    }
    return x;                     /* 0x0806401C: final cursor in r0 */
}

int32_t gta_span_draw(const uint8_t *src, uint32_t src_len, uint8_t mode,
                      int32_t x, int32_t y, uint8_t align)
{
    struct gta_pack_view v;
    int32_t rc;

    rc = open_or_fault(&v);
    if (rc < 0)
        return rc;
    if (src == 0 || align > GTA_ALIGN_RIGHT) {
        gta_bind_fault(GTA_FAULT_ARG);
        return -(int32_t)GTA_FAULT_ARG;
    }
    return span_draw_v(&v, src, src_len, mode, x, y, align);
}

/* ---------------------------------------------------------------------- */
/* hook exports: validate pack, then route by pointer interval only        */
/* ---------------------------------------------------------------------- */

static int32_t open_text_or_fault(const uint8_t *str, struct gta_pack_view *v)
{
    int32_t rc = open_or_fault(v);
    if (rc < 0)
        return rc;
    if (str == 0) {
        gta_bind_fault(GTA_FAULT_ARG);
        return -GTA_FAULT_ARG;
    }
    return 0;
}

int32_t gta_hook_string_width(const uint8_t *str)
{
    struct gta_pack_view v;
    int32_t rc = open_text_or_fault(str, &v);
    if (rc < 0)
        return rc;
    if (!gta_pack_owns(&v, str))
        return gta_legacy_string_width(str);
    return span_width_v(&v, str, gta_pack_remaining(&v, str), GTA_MODE_KOREAN_PAIR);
}

int32_t gta_hook_draw_left(const uint8_t *str, int32_t x, int32_t y)
{
    struct gta_pack_view v;
    int32_t rc = open_text_or_fault(str, &v);
    if (rc < 0)
        return rc;
    if (!gta_pack_owns(&v, str))
        return gta_bind_legacy_draw_left(str, x, y);
    return span_draw_v(&v, str, gta_pack_remaining(&v, str), GTA_MODE_KOREAN_PAIR,
                       x, y, GTA_ALIGN_LEFT);
}

void gta_hook_draw_center(const uint8_t *str, int32_t x, int32_t y)
{
    struct gta_pack_view v;
    if (open_text_or_fault(str, &v) < 0)
        return;
    if (!gta_pack_owns(&v, str)) {
        gta_bind_legacy_draw_center(str, x, y);
        return;
    }
    (void)span_draw_v(&v, str, gta_pack_remaining(&v, str), GTA_MODE_KOREAN_PAIR,
                      x, y, GTA_ALIGN_CENTER);
}

void gta_hook_draw_right(const uint8_t *str, int32_t x, int32_t y)
{
    struct gta_pack_view v;
    if (open_text_or_fault(str, &v) < 0)
        return;
    if (!gta_pack_owns(&v, str)) {
        gta_bind_legacy_draw_right(str, x, y);
        return;
    }
    (void)span_draw_v(&v, str, gta_pack_remaining(&v, str), GTA_MODE_KOREAN_PAIR,
                      x, y, GTA_ALIGN_RIGHT);
}
