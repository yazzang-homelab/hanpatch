/* GTA Advance Korean text research bridge -- legacy tilemap writer hook.
 * See gta_tilemap.h for the contract. No static storage, no libc. */
#include "gta_tilemap.h"

#define TM_MAX_CELLS 32u   /* a text-mode map row holds 32 cells */

static void fault(uint32_t code)
{
    gta_bind_fault(code);
}

/* cell key per token: mapper id (ASCII), 0x10000|index (Hangul), or -1 */
struct tm_cell {
    int32_t  key;          /* -1 blank */
    uint32_t hangul;       /* syllable index when key >= GTA_TM_KEY_HANGUL */
};

static int32_t korean_tile(const struct gta_pack_view *v, uint32_t index, uint32_t out[8])
{
    uint8_t cell[GTA_SMALL_CELL_BYTES];
    int32_t slot, rc;
    uint32_t y, x;

    slot = gta_pack_slot(v, index);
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
                nib = GTA_TM_KO_INK_NIBBLE;
            else if (px == GTA_SMALL_SHADOW)
                nib = GTA_TM_KO_SHADOW_NIBBLE;
            else
                return -GTA_FAULT_GLYPH_CELL;
            w |= nib << (4 * x);
        }
        out[y] = w;
    }
    return 0;
}

static int32_t find_slot(uint32_t key, int32_t count)
{
    int32_t s;
    for (s = 0; s < count; s++)
        if (gta_bind_tm_cache_key(s) == key)
            return s;
    return -1;
}

static int32_t scan(const uint8_t *str, uint32_t bound,
                    struct tm_cell cells[TM_MAX_CELLS], uint32_t width)
{
    struct gta_token tok;
    uint32_t off = 0, n = 0;
    int32_t rc;

    for (;;) {
        if (off >= bound)
            return -GTA_FAULT_DECODE;
        rc = gta_decode_token(str + off, bound - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return rc == GTA_ERR_MODE ? -GTA_FAULT_MODE : -GTA_FAULT_DECODE;
        if (tok.kind == GTA_KIND_END)
            return (int32_t)n;
        off += tok.consumed;
        if (tok.kind == GTA_KIND_CONTROL)
            continue;
        if (n >= width || n >= TM_MAX_CELLS)
            return -GTA_FAULT_TM_WIDTH;
        if (tok.kind == GTA_KIND_HANGUL) {
            cells[n].key = (int32_t)(GTA_TM_KEY_HANGUL | (tok.glyph - GTA_EXT_GLYPH_BASE));
            cells[n].hangul = tok.glyph - GTA_EXT_GLYPH_BASE;
        } else if (tok.kind == GTA_KIND_ASCII) {
            cells[n].key = gta_bind_tm_map_byte(tok.glyph);
            cells[n].hangul = 0;
        } else {
            return -GTA_FAULT_DECODE;
        }
        n++;
    }
}

/* Distinct keys of cells[0..n) that are not cached yet; -1 if more than the
 * cache could ever take. */
static int32_t collect_new(const struct tm_cell *cells, int32_t n, int32_t count,
                           uint32_t keys_new[TM_MAX_CELLS])
{
    int32_t i, new_count = 0;
    for (i = 0; i < n; i++) {
        uint32_t k;
        int32_t j, dup = 0;
        if (cells[i].key < 0)
            continue;
        k = (uint32_t)cells[i].key;
        if (find_slot(k, count) >= 0)
            continue;
        for (j = 0; j < new_count; j++)
            if (keys_new[j] == k)
                dup = 1;
        if (!dup)
            keys_new[new_count++] = k;
    }
    return new_count;
}

/* Drop cache slots no map cell references (outside the [skip, skip+width)
 * cells about to be overwritten), moving live slots down in order and
 * rewriting their map cells. Returns the new count. */
static int32_t compact(uint32_t skip, int32_t width, int32_t count)
{
    uint8_t live[GTA_TM_CACHE_SLOTS];
    int8_t remap[GTA_TM_CACHE_SLOTS];
    uint32_t i, y, end = skip + (uint32_t)width;
    int32_t s, next = 0;

    for (s = 0; s < count; s++)
        live[s] = 0;
    for (i = 0; i < GTA_TM_MAP_CELLS; i++) {
        uint32_t t;
        if (i >= skip && i < end)
            continue;
        t = gta_bind_tm_map_read16(GTA_TM_MAP_BASE + 2u * i) & 0x3FFu;
        if (t >= GTA_TM_TILE_BASE && t < GTA_TM_TILE_BASE + (uint32_t)count)
            live[t - GTA_TM_TILE_BASE] = 1;
    }
    for (s = 0; s < count; s++) {
        if (!live[s]) {
            remap[s] = -1;
            continue;
        }
        remap[s] = (int8_t)next;
        if (next != s) {
            uint32_t from = GTA_TM_CACHE_BASE + GTA_TM_TILE_BYTES * (uint32_t)s;
            uint32_t to = GTA_TM_CACHE_BASE + GTA_TM_TILE_BYTES * (uint32_t)next;
            for (y = 0; y < 8; y++)
                gta_bind_tm_tile32(to + 4u * y, gta_bind_tm_tile_read32(from + 4u * y));
            gta_bind_tm_cache_key_set(next, gta_bind_tm_cache_key(s));
        }
        next++;
    }
    for (i = 0; i < GTA_TM_MAP_CELLS; i++) {
        uint32_t a = GTA_TM_MAP_BASE + 2u * i, e, t;
        if (i >= skip && i < end)
            continue;
        e = gta_bind_tm_map_read16(a);
        t = e & 0x3FFu;
        if (t >= GTA_TM_TILE_BASE && t < GTA_TM_TILE_BASE + (uint32_t)count &&
            remap[t - GTA_TM_TILE_BASE] != (int8_t)(t - GTA_TM_TILE_BASE))
            gta_bind_tm_map16(a, (e & ~0x3FFu) |
                              ((uint32_t)remap[t - GTA_TM_TILE_BASE] + GTA_TM_TILE_BASE));
    }
    gta_bind_tm_cache_count_set(next);
    return next;
}

/* Native draw of a KOREAN_PAIR string with an explicit byte bound. */
static void draw_korean(const struct gta_pack_view *vp, uint32_t col, uint32_t row,
                        int32_t width, const uint8_t *str, uint32_t bound)
{
    const struct gta_pack_view v = *vp;
    struct tm_cell cells[TM_MAX_CELLS];
    uint32_t addr, tile[8], y, keys_new[TM_MAX_CELLS], new_count = 0;
    int32_t rc, n, i, count, pad;

    if (width <= 0 || (uint32_t)width > TM_MAX_CELLS) {
        fault(GTA_FAULT_TM_WIDTH);
        return;
    }
    n = scan(str, bound, cells, (uint32_t)width);
    if (n < 0) {
        fault((uint32_t)(-n));
        return;
    }

    /* preflight: glyphs exist and the cache holds every new key */
    count = gta_bind_tm_cache_count();
    if (count < 0 || count > (int32_t)GTA_TM_CACHE_SLOTS) {
        fault(GTA_FAULT_TM_CACHE);
        return;
    }
    for (i = 0; i < n; i++) {
        uint32_t k;
        if (cells[i].key < 0)
            continue;
        k = (uint32_t)cells[i].key;
        if (k >= GTA_TM_KEY_HANGUL) {
            rc = korean_tile(&v, cells[i].hangul, tile);
            if (rc < 0) {
                fault((uint32_t)(-rc));
                return;
            }
        } else if (gta_bind_tm_glyph_cell(k) == 0) {
            fault(GTA_FAULT_GLYPH_MISSING);
            return;
        }
    }
    new_count = (uint32_t)collect_new(cells, n, count, keys_new);
    if (count + (int32_t)new_count > (int32_t)GTA_TM_CACHE_SLOTS) {
        count = compact(row * (GTA_TM_MAP_ROW_BYTES / 2u) + col, width, count);
        new_count = (uint32_t)collect_new(cells, n, count, keys_new);
        if (count + (int32_t)new_count > (int32_t)GTA_TM_CACHE_SLOTS) {
            fault(GTA_FAULT_TM_CACHE);
            return;
        }
    }

    /* write: right-aligned, identical map geometry to the original */
    addr = GTA_TM_MAP_BASE + row * GTA_TM_MAP_ROW_BYTES + col * 2u;
    pad = width - n;
    for (i = 0; i < pad; i++, addr += 2)
        gta_bind_tm_map16(addr, GTA_TM_BLANK);
    for (i = 0; i < n; i++, addr += 2) {
        int32_t slot;
        uint32_t k;
        if (cells[i].key < 0) {
            gta_bind_tm_map16(addr, GTA_TM_BLANK);
            continue;
        }
        k = (uint32_t)cells[i].key;
        slot = find_slot(k, count);
        if (slot < 0) {
            slot = count;
            if (k >= GTA_TM_KEY_HANGUL) {
                (void)korean_tile(&v, cells[i].hangul, tile);   /* preflighted */
            } else {
                const uint8_t *c = gta_bind_tm_glyph_cell(k);
                for (y = 0; y < 8; y++)
                    tile[y] = (uint32_t)c[4 * y] | ((uint32_t)c[4 * y + 1] << 8) |
                              ((uint32_t)c[4 * y + 2] << 16) | ((uint32_t)c[4 * y + 3] << 24);
            }
            for (y = 0; y < 8; y++)
                gta_bind_tm_tile32(GTA_TM_CACHE_BASE + GTA_TM_TILE_BYTES * (uint32_t)slot + 4u * y,
                                   tile[y]);
            gta_bind_tm_cache_key_set(slot, k);
            count++;
            gta_bind_tm_cache_count_set(count);
        }
        gta_bind_tm_map16(addr, 0xF000u | ((uint32_t)slot + GTA_TM_TILE_BASE));
    }
}

static int32_t open_pack(struct gta_pack_view *v)
{
    uint32_t len = 0;
    const uint8_t *pack = gta_bind_pack(&len);
    int32_t rc = gta_pack_open(pack, len, v);
    if (rc < 0)
        fault((uint32_t)(-rc));
    return rc;
}

void gta_hook_tilemap_write(uint32_t col, uint32_t row, int32_t width,
                            const uint8_t *str)
{
    struct gta_pack_view v;

    if (gta_bind_tm_max_site((uint32_t)(uintptr_t)__builtin_return_address(0))) {
        gta_hook_tilemap_max_count(col, row, width, str);
        return;
    }
    if (open_pack(&v) < 0)
        return;
    if (str == 0 || !gta_pack_owns(&v, str)) {
        gta_bind_tm_legacy(col, row, width, str);
        return;
    }
    draw_korean(&v, col, row, width, str, gta_pack_remaining(&v, str));
}

int32_t gta_tm_compose_max_count(const uint8_t *prefix, uint32_t prefix_len,
                                 const uint8_t *buf, uint8_t *out)
{
    uint32_t i, n = 0, digits = 0;

    for (i = 0; i < prefix_len; i++)
        if (buf[i] != prefix[i])
            return -1;
    if (buf[prefix_len] != ' ')
        return -1;
    for (i = prefix_len + 1; buf[i] != 0; i++) {
        if (buf[i] < '0' || buf[i] > '9' || ++digits > 10)
            return -1;
    }
    if (digits == 0 || prefix_len + 1 + digits + 1 > GTA_TM_COMPOSE_BYTES)
        return -1;
    for (i = 0; i < prefix_len + 1 + digits; i++)
        out[n++] = buf[i];
    out[n] = 0;
    return (int32_t)n;
}

void gta_hook_tilemap_max_count(uint32_t col, uint32_t row, int32_t width,
                                const uint8_t *buf)
{
    struct gta_pack_view v;
    uint8_t out[GTA_TM_COMPOSE_BYTES];
    const uint8_t *prefix;
    uint32_t prefix_len = 0, bound;
    int32_t n;

    if (open_pack(&v) < 0)
        return;
    prefix = gta_bind_tm_menu_text(GTA_TM_MAX_MENU_ID);
    if (buf == 0 || prefix == 0 || !gta_pack_owns(&v, prefix)) {
        gta_bind_tm_legacy(col, row, width, buf);
        return;
    }
    bound = gta_pack_remaining(&v, prefix);
    while (prefix_len < bound && prefix[prefix_len] != 0)
        prefix_len++;
    if (prefix_len >= bound || prefix_len + 2 > GTA_TM_COMPOSE_BYTES) {
        fault(GTA_FAULT_DECODE);
        return;
    }
    n = gta_tm_compose_max_count(prefix, prefix_len, buf, out);
    if (n < 0) {
        gta_bind_tm_legacy(col, row, width, buf);
        return;
    }
    draw_korean(&v, col, row, width, out, (uint32_t)n + 1u);
}
