/* GTA Advance Korean HUD page planner -- freestanding implementation.
 * Contract in gta_hud_page.h. No libc, no globals, no allocation, no ROM
 * knowledge: the plan is consumed by a later native cache renderer. */
#include "gta_hud_page.h"

typedef char gta_hud_plan_fits[(sizeof(struct gta_hud_plan) <= GTA_HUD_PLAN_MAX_BYTES) ? 1 : -1];

/* Word workspace: one key per cell (0 = blank cell), plus cursor state.
 * <= 28 cells, so 112 B of keys. */
struct word {
    uint32_t keys[GTA_HUD_MAX_COLS];
    uint32_t ncells;
    uint32_t begin_off;   /* first byte of the word */
    uint32_t end_off;     /* first byte after the word */
    uint32_t end_style;   /* style after the word's controls */
    uint32_t end_reached; /* END/bound met while collecting */
    uint32_t terminated;
};

uint32_t gta_hud_make_key(uint32_t kind, uint32_t style, uint32_t glyph)
{
    return ((kind & 0xFu) << GTA_HUD_KEY_KIND_SHIFT) |
           ((style & 0xFu) << GTA_HUD_KEY_STYLE_SHIFT) |
           (glyph & 0xFFFFu);
}

static void zero_plan(struct gta_hud_plan *p)
{
    uint8_t *b = (uint8_t *)p;
    uint32_t i;
    for (i = 0; i < sizeof(*p); i++)
        b[i] = 0;
}

static int32_t ctrl_index(uint8_t digit)
{
    if (digit == '0') return 0;
    if (digit == '8') return 1;
    if (digit == '9') return 2;
    return -1;
}

static int32_t push_cell(struct word *w, uint32_t key, uint32_t width)
{
    if (w->ncells >= width)            /* one more cell than the row holds */
        return GTA_HUD_ERR_UNBREAKABLE;
    if (w->ncells >= GTA_HUD_MAX_COLS) /* unreachable while width <= 28 */
        return GTA_HUD_ERR_BOUNDS;
    w->keys[w->ncells++] = key;
    return 0;
}

/* Collect one whole word starting at `off` with `style` in force. Stops
 * (unconsumed) at space / LF; consumes controls anywhere inside the word. */
static int32_t collect_word(const struct gta_hud_request *req, uint32_t off,
                            uint32_t style, struct word *w)
{
    struct gta_token tok;
    int32_t rc;

    w->ncells = 0;
    w->begin_off = off;
    w->end_reached = 0;
    w->terminated = 0;

    for (;;) {
        const uint8_t *p;
        uint32_t rem;

        if (off >= req->src_len) {
            w->end_reached = 1;
            break;
        }
        p = req->src + off;
        rem = req->src_len - off;

        /* HUD icons '@1'..'@4' before the codec (codec keeps '@' literal) */
        if (p[0] == GTA_CONTROL_PREFIX && rem >= 2 &&
            p[1] >= GTA_HUD_ICON_MIN && p[1] <= GTA_HUD_ICON_MAX) {
            uint32_t glyph = ((uint32_t)req->lang << 8) | (uint32_t)(p[1] - '0');
            rc = push_cell(w, gta_hud_make_key(GTA_HUD_KEY_ICON, 0, glyph), req->width);
            if (rc < 0)
                return rc;
            off += 2;
            continue;
        }

        rc = gta_decode_token(p, rem, req->mode, &tok);
        if (rc < 0)
            return rc;

        if (tok.kind == GTA_KIND_END) {
            w->end_reached = 1;
            w->terminated = 1;
            off += 1;
            break;
        }
        if (tok.kind == GTA_KIND_CONTROL) {
            int32_t ci = ctrl_index((uint8_t)tok.glyph);
            uint8_t ns;
            if (ci < 0)
                return GTA_ERR_ARG;    /* codec contract: only 0/8/9 */
            ns = req->ctrl_style[ci];
            if (ns != GTA_HUD_STYLE_KEEP)
                style = ns;
            off += tok.consumed;
            continue;
        }
        if (tok.kind == GTA_KIND_HANGUL) {
            rc = push_cell(w, gta_hud_make_key(GTA_HUD_KEY_HANGUL, style, tok.glyph),
                           req->width);
            if (rc < 0)
                return rc;
            off += tok.consumed;
            continue;
        }
        /* ASCII or LEGACY single byte */
        if (tok.glyph == 0x20 || tok.glyph == 0x0A)
            break;
        if (tok.glyph == 0x0D) {
            off += 1;
            continue;
        }
        {
            uint16_t glyph = 0;
            int32_t m;
            if (req->map == 0)
                return GTA_ERR_ARG;
            m = req->map(req->map_ctx, (uint8_t)tok.glyph, &glyph);
            if (m < 0)
                return GTA_HUD_ERR_MAPPER;
            rc = push_cell(w, m == 0 ? 0u
                                     : gta_hud_make_key(GTA_HUD_KEY_GLYPH, style, glyph),
                           req->width);
            if (rc < 0)
                return rc;
            off += 1;
        }
    }
    w->end_off = off;
    w->end_style = style;
    return 0;
}

static int32_t find_key(const uint32_t *keys, uint32_t n, uint32_t key)
{
    uint32_t i;
    for (i = 0; i < n; i++)
        if (keys[i] == key)
            return (int32_t)i;
    return -1;
}

/* Number of keys the word would add to the cache (duplicates inside the
 * word counted once; blank cells ignored). */
static uint32_t word_new_keys(const struct gta_hud_plan *p, const struct word *w)
{
    uint32_t nfresh = 0, i, j;
    for (i = 0; i < w->ncells; i++) {
        uint32_t k = w->keys[i];
        uint32_t dup = 0;
        if (k == 0)
            continue;
        if (find_key(p->cache_keys, p->cache_count, k) >= 0)
            continue;
        for (j = 0; j < i; j++)
            if (w->keys[j] == k) { dup = 1; break; }
        if (!dup)
            nfresh++;
    }
    return nfresh;
}

static int32_t emit_cell(struct gta_hud_plan *p, uint32_t key,
                         uint32_t row, uint32_t col)
{
    uint8_t slot = GTA_HUD_NO_SLOT;
    if (row >= GTA_HUD_MAX_ROWS || col >= p->width || col >= GTA_HUD_MAX_COLS)
        return GTA_HUD_ERR_BOUNDS;
    if (key != 0) {
        int32_t s = find_key(p->cache_keys, p->cache_count, key);
        if (s < 0) {
            if (p->cache_count >= GTA_HUD_CACHE_SLOTS)
                return GTA_HUD_ERR_BOUNDS; /* guarded by the caller */
            p->cache_keys[p->cache_count] = key;
            s = (int32_t)p->cache_count;
            p->cache_count++;
        }
        slot = (uint8_t)s;
    }
    p->cell_slots[row][col] = slot;
    p->row_cells[row] = col + 1;
    return 0;
}

int32_t gta_hud_plan_page(const struct gta_hud_request *req,
                          struct gta_hud_plan *out)
{
    struct word w;
    uint32_t off, style, row = 0, col = 0, i, j;
    int32_t rc;

    if (out == 0)
        return GTA_ERR_ARG;
    zero_plan(out);
    if (req == 0 || req->src == 0 || req->map == 0)
        return GTA_ERR_ARG;
    if (req->mode != GTA_MODE_LEGACY_BYTE && req->mode != GTA_MODE_KOREAN_PAIR)
        return GTA_ERR_MODE;
    if (req->width != GTA_HUD_WIDTH_21 && req->width != GTA_HUD_WIDTH_25 &&
        req->width != GTA_HUD_WIDTH_28)
        return GTA_HUD_ERR_WIDTH;
    if (req->start_style > GTA_HUD_STYLE_MAX)
        return GTA_HUD_ERR_STYLE;
    for (i = 0; i < GTA_HUD_CTRL_COUNT; i++)
        if (req->ctrl_style[i] != GTA_HUD_STYLE_KEEP &&
            req->ctrl_style[i] > GTA_HUD_STYLE_MAX)
            return GTA_HUD_ERR_STYLE;
    if (req->start_off > req->src_len)
        return GTA_HUD_ERR_START;

    out->width = req->width;
    for (i = 0; i < GTA_HUD_MAX_ROWS; i++)
        for (j = 0; j < GTA_HUD_MAX_COLS; j++)
            out->cell_slots[i][j] = GTA_HUD_NO_SLOT;
    off = req->start_off;
    style = req->start_style;

    for (;;) {
        uint32_t b;

        if (off >= req->src_len) {
            out->end_reached = 1;
            break;
        }
        b = req->src[off];

        if (b == 0x00) {
            out->end_reached = 1;
            out->terminated = 1;
            off += 1;
            break;
        }
        if (b == 0x0D) {
            off += 1;
            continue;
        }
        if (b == 0x0A) {
            if (row < GTA_HUD_MAX_ROWS)
                row++;
            col = 0;
            off += 1;
            continue;
        }
        if (b == 0x20) {
            if (col != 0 && col < req->width && row < GTA_HUD_MAX_ROWS) {
                rc = emit_cell(out, 0u, row, col);
                if (rc < 0) { zero_plan(out); return rc; }
                col++;
            }
            off += 1;
            continue;
        }

        rc = collect_word(req, off, style, &w);
        if (rc < 0) { zero_plan(out); return rc; }

        if (w.ncells != 0) {
            uint32_t fresh = word_new_keys(out, &w);
            uint32_t prow = row, pcol = col;

            if (fresh > GTA_HUD_CACHE_SLOTS) {
                zero_plan(out);
                return GTA_HUD_ERR_WORD_CACHE;
            }
            if (pcol + w.ncells > req->width) {
                prow++;
                pcol = 0;
            }
            if (prow >= GTA_HUD_MAX_ROWS ||
                out->cache_count + fresh > GTA_HUD_CACHE_SLOTS) {
                /* page ends before this whole word; its controls roll back */
                out->next_off = w.begin_off;
                out->next_style = style;
                out->end_reached = 0;
                out->terminated = 0;
                goto finish;
            }
            for (i = 0; i < w.ncells; i++) {
                rc = emit_cell(out, w.keys[i], prow, pcol + i);
                if (rc < 0) { zero_plan(out); return rc; }
            }
            row = prow;
            col = pcol + w.ncells;
        }
        style = w.end_style;
        off = w.end_off;
        if (w.end_reached) {
            out->end_reached = 1;
            out->terminated = w.terminated;
            break;
        }
    }
    out->next_off = off;
    out->next_style = style;

finish:
    out->rows = 0;
    for (i = 0; i < GTA_HUD_MAX_ROWS; i++)
        if (out->row_cells[i] != 0)
            out->rows = i + 1;
    return 0;
}
