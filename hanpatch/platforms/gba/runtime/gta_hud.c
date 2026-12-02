/* GTA Advance Korean text research bridge -- HUD slice (algorithms).
 * See gta_hud.h for the contract. No static storage, no libc. */
#include "gta_hud.h"
#include "gta_dialogue.h"

static int32_t fault(uint32_t code)
{
    gta_bind_fault(code);
    return -(int32_t)code;
}

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int is_lead_skip(uint8_t b)
{
    return b == 0x09 || b == 0x0A || b == 0x0D || b == 0x20;
}

/* planner mapper callback over the original 0x0802DD2C */
static int32_t map_byte(void *ctx, uint8_t byte, uint16_t *glyph)
{
    int32_t r = gta_bind_hud_map_byte(byte);
    (void)ctx;
    if (r < 0)
        return 0;                         /* unmapped: blank spacing cell */
    if ((uint32_t)r > GTA_HUD_MAPPER_MAX)
        return -1;
    *glyph = (uint16_t)r;
    return 1;
}

/* style recolouring: 1 -> nibble 3 becomes 6, other non-zero -> 2 */
static void apply_style(uint32_t style, uint32_t out[8])
{
    uint32_t y, x, repl;

    if (style == 0)
        return;
    repl = (style == 1) ? GTA_HUD_STYLE1_NIBBLE : GTA_HUD_STYLEN_NIBBLE;
    for (y = 0; y < 8; y++) {
        uint32_t w = out[y];
        for (x = 0; x < 8; x++) {
            uint32_t sh = 4 * x;
            if (((w >> sh) & 0xFu) == GTA_HUD_KO_INK_NIBBLE)
                w = (w & ~(0xFu << sh)) | (repl << sh);
        }
        out[y] = w;
    }
}

int32_t gta_hud_resolve_key(const struct gta_pack_view *v, uint32_t key,
                            uint32_t out[8])
{
    uint32_t kind = key >> GTA_HUD_KEY_KIND_SHIFT;
    uint32_t style = (key >> GTA_HUD_KEY_STYLE_SHIFT) & 0xFu;
    uint32_t glyph = key & 0xFFFFu;
    uint32_t y;

    if (out == 0 || v == 0)
        return -GTA_FAULT_ARG;
    if (((key >> 20) & 0xFFu) != 0)
        return -GTA_FAULT_HUD_KEY;        /* reserved bits must be zero */

    if (kind == GTA_HUD_KEY_GLYPH) {
        const uint8_t *cell;
        if (glyph > GTA_HUD_MAPPER_MAX)
            return -GTA_FAULT_HUD_KEY;
        cell = gta_bind_hud_glyph_cell(glyph);
        if (cell == 0)
            return -GTA_FAULT_HUD_KEY;
        for (y = 0; y < 8; y++)
            out[y] = rd32(cell + 4 * y);
    } else if (kind == GTA_HUD_KEY_HANGUL) {
        uint8_t cell[GTA_SMALL_CELL_BYTES];
        int32_t slot, rc;
        uint32_t x;
        if (glyph < GTA_EXT_GLYPH_BASE ||
            glyph - GTA_EXT_GLYPH_BASE >= GTA_HANGUL_COUNT)
            return -GTA_FAULT_HUD_KEY;
        slot = gta_pack_slot(v, glyph - GTA_EXT_GLYPH_BASE);
        if (slot < 0)
            return -GTA_FAULT_GLYPH_MISSING;
        rc = gta_pack_expand_glyph(v, slot, 1u, cell, sizeof cell);
        if (rc < 0)
            return rc;
        if (rc != (int32_t)GTA_SMALL_CELL_BYTES)
            return -GTA_FAULT_GLYPH_CELL;
        for (y = 0; y < 8; y++) {
            uint32_t w = 0;
            for (x = 0; x < 8; x++) {
                uint32_t px = cell[8 * y + x], nib;
                if (px == 0)
                    nib = 0;
                else if (px == GTA_SMALL_INK)
                    nib = GTA_HUD_KO_INK_NIBBLE;
                else if (px == GTA_SMALL_SHADOW)
                    nib = GTA_HUD_KO_SHADOW_NIBBLE;
                else
                    return -GTA_FAULT_GLYPH_CELL;
                w |= nib << (4 * x);
            }
            out[y] = w;
        }
    } else if (kind == GTA_HUD_KEY_ICON) {
        uint32_t lang = glyph >> 8, digit = glyph & 0xFFu, index;
        const uint8_t *cell;
        if (lang >= GTA_HUD_LANGUAGE_COUNT || style != 0 || digit < 1 || digit > GTA_HUD_ICON_PER_LANG)
            return -GTA_FAULT_HUD_KEY;
        index = GTA_HUD_ICON_PER_LANG * lang + digit - 1;
        cell = gta_bind_hud_icon_cell(index);
        if (cell == 0)
            return -GTA_FAULT_HUD_KEY;
        for (y = 0; y < 8; y++)
            out[y] = rd32(cell + 4 * y);
    } else {
        return -GTA_FAULT_HUD_KEY;
    }
    apply_style(style, out);
    return 0;
}

static void clear_map(void)
{
    uint32_t r, c;

    for (r = 0; r < GTA_HUD_MAP_CLEAR_ROWS; r++)
        for (c = 0; c < GTA_HUD_MAP_CLEAR_COLS; c++)
            gta_bind_hud_map16(GTA_HUD_MAP_BASE + GTA_HUD_MAP_ROW_BYTES * r + 2 * c,
                               GTA_HUD_MAP_EMPTY);
    for (c = 0; c < GTA_HUD_MAP_EXTRA_COUNT; c++)
        gta_bind_hud_map16(GTA_HUD_MAP_EXTRA_BASE + 2 * c, GTA_HUD_MAP_EMPTY);
}

static void write_layout(const struct gta_hud_plan *p, uint32_t margin)
{
    uint32_t r, c;
    uint32_t row0 = (GTA_HUD_MAX_ROWS - p->rows) / 2;

    for (r = 0; r < p->rows; r++) {
        uint32_t cells = p->row_cells[r];
        uint32_t addr = GTA_HUD_MAP_BASE + 2 * margin +
                        GTA_HUD_MAP_ROW_BYTES * (r + row0) +
                        2 * ((p->width - cells) / 2);
        for (c = 0; c < cells; c++) {
            uint32_t slot = p->cell_slots[r][c];
            uint32_t value = (slot == GTA_HUD_NO_SLOT)
                ? GTA_HUD_MAP_BLANK
                : (GTA_HUD_MAP_PAL | (GTA_HUD_MAP_TILE_BASE + slot));
            gta_bind_hud_map16(addr + 2 * c, value);
        }
    }
}

/* Resolve every key; upload when `upload` is set. Same order both passes. */
static int32_t walk_cache(const struct gta_pack_view *v,
                          const struct gta_hud_plan *p, int upload)
{
    uint32_t s, y, tile[8];
    int32_t rc;

    if (p->cache_count > GTA_HUD_CACHE_SLOTS)
        return -GTA_FAULT_HUD_KEY;
    for (s = 0; s < p->cache_count; s++) {
        rc = gta_hud_resolve_key(v, p->cache_keys[s], tile);
        if (rc < 0)
            return rc;
        if (upload)
            for (y = 0; y < 8; y++)
                gta_bind_hud_tile32(GTA_HUD_CACHE_BASE + GTA_HUD_TILE_BYTES * s + 4 * y,
                                    tile[y]);
    }
    return 0;
}

static int32_t plan_check(const struct gta_hud_plan *p, uint32_t margin)
{
    uint32_t r;

    if (p->rows > GTA_HUD_MAX_ROWS || p->cache_count > GTA_HUD_CACHE_SLOTS)
        return -GTA_FAULT_HUD_KEY;
    for (r = 0; r < p->rows; r++) {
        uint32_t c;
        if (p->row_cells[r] > p->width ||
            margin + p->width > GTA_HUD_MAP_CLEAR_COLS)
            return -GTA_FAULT_HUD_KEY;
        for (c = 0; c < p->row_cells[r]; c++) {
            uint32_t slot = p->cell_slots[r][c];
            if (slot != GTA_HUD_NO_SLOT && slot >= p->cache_count)
                return -GTA_FAULT_HUD_KEY;
        }
    }
    return 0;
}

const uint8_t *gta_hook_hud_text(uint32_t aux, const uint8_t *src,
                                 uint32_t alt, uint8_t *style)
{
    struct gta_pack_view v;
    struct gta_hud_request req;
    struct gta_hud_plan plan;
    uint8_t buf[GTA_DLG_BUF_BYTES];
    const uint8_t *text, *pack;
    uint32_t bound, skip, text_len, width, margin;
    int32_t rc, expanded;

    bound = 0;
    pack = gta_bind_pack(&bound);
    rc = gta_pack_open(pack, bound, &v);
    if (rc < 0) {
        fault((uint32_t)(-rc));
        return 0;
    }
    if (src == 0)
        return gta_bind_hud_legacy(aux, src, alt, style);
    if (gta_pack_owns(&v, src))
        bound = gta_pack_remaining(&v, src);
    else
        bound = gta_bind_hud_ram_bound(src);   /* sealed Korean RAM line or 0 */
    if (bound == 0)
        return gta_bind_hud_legacy(aux, src, alt, style);
    if (style == 0) {
        fault(GTA_FAULT_ARG);
        return 0;
    }

    width  = alt ? GTA_HUD_WIDTH_25 : (aux ? GTA_HUD_WIDTH_21 : GTA_HUD_WIDTH_28);
    margin = alt ? 4u : (aux ? 8u : 1u);

    gta_bind_hud_source_set(src);
    skip = 0;
    while (skip < bound && is_lead_skip(src[skip]))
        skip++;
    if (skip >= bound) {
        fault(GTA_FAULT_DLG_MALFORMED);   /* no NUL inside the pool */
        return 0;
    }
    if (src[skip] == 0x00)
        return 0;                          /* dismissal, nothing written */

    rc = gta_dialogue_has_percent(src + skip, bound - skip);
    if (rc < 0)
        return 0;                          /* fault already reported */
    expanded = rc;
    if (expanded) {
        rc = gta_dialogue_substitute(&v, src + skip, bound - skip, buf, sizeof buf);
        if (rc < 0)
            return 0;
        text = buf;
        text_len = (uint32_t)rc + 1;       /* include the NUL */
    } else {
        text = src + skip;
        text_len = bound - skip;
    }

    req.src = text;
    req.src_len = text_len;
    req.start_off = 0;
    req.mode = GTA_MODE_KOREAN_PAIR;
    req.start_style = *style;
    req.width = (uint8_t)width;
    {
        uint32_t language = gta_bind_hud_language();
        if (language >= GTA_HUD_LANGUAGE_COUNT) {
            fault(GTA_FAULT_HUD_KEY);
            return 0;
        }
        req.lang = (uint8_t)language;
    }
    req.ctrl_style[0] = 0;
    req.ctrl_style[1] = 0;
    req.ctrl_style[2] = 0;
    req.pad = 0;
    req.map = map_byte;
    req.map_ctx = 0;
    rc = gta_hud_plan_page(&req, &plan);
    if (rc < 0) {
        fault(GTA_FAULT_HUD_PLAN);
        return 0;
    }
    if (expanded && !plan.end_reached) {
        fault(GTA_FAULT_HUD_PAGE);
        return 0;
    }
    if (plan.end_reached && !plan.terminated) {
        fault(GTA_FAULT_DLG_MALFORMED);   /* pool ended without a NUL */
        return 0;
    }
    rc = plan_check(&plan, margin);
    if (rc < 0) {
        fault((uint32_t)(-rc));
        return 0;
    }
    rc = walk_cache(&v, &plan, 0);         /* preflight: no VRAM touched yet */
    if (rc < 0) {
        fault((uint32_t)(-rc));
        return 0;
    }

    clear_map();
    write_layout(&plan, margin);
    (void)walk_cache(&v, &plan, 1);        /* same keys, already validated */
    *style = (uint8_t)plan.next_style;

    if (expanded) {
        uint32_t n = 0;
        while (n < bound && src[n] != 0x00)
            n++;
        return src + n;                    /* original source + strlen */
    }
    if (plan.terminated)
        return src + skip + plan.next_off - 1;   /* points at the NUL */
    return src + skip + plan.next_off;
}
