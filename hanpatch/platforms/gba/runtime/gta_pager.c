/* GTA Advance Korean text research bridge -- pager 0x0802AC6C hook.
 * See gta_pager.h. No static storage, no libc.
 *
 * [B+0x1134] receives the CELL count for Korean text (the original stores
 * its byte count, which equals its cell count). Every original reader of
 * that word uses it as the number of drawn cells, so the geometry stays
 * the original's. */
#include "gta_pager.h"

#define B GTA_PG_STATE_BASE

struct pg_cell {
    int32_t  key;      /* -1 blank, else mapper id or 0x10000|syllable index */
};

static int32_t ko_tile(const struct gta_pack_view *v, uint32_t index, uint32_t out[8])
{
    uint8_t cell[GTA_SMALL_CELL_BYTES];
    int32_t slot = gta_pack_slot(v, index), rc;
    uint32_t y, x;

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
                nib = GTA_PG_KO_INK_NIBBLE;
            else if (px == GTA_SMALL_SHADOW)
                nib = GTA_PG_KO_SHADOW_NIBBLE;
            else
                return -GTA_FAULT_GLYPH_CELL;
            w |= nib << (4 * x);
        }
        out[y] = w;
    }
    return 0;
}

static int32_t scan(const struct gta_pack_view *v, const uint8_t *str, struct pg_cell cells[GTA_PG_MAX_CELLS])
{
    struct gta_token tok;
    uint32_t bound = gta_pack_remaining(v, str), off = 0, n = 0;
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
        if (n >= GTA_PG_MAX_CELLS)
            return -GTA_FAULT_PG_WIDTH;
        if (tok.kind == GTA_KIND_HANGUL) {
            cells[n].key = (int32_t)(0x10000u | (tok.glyph - GTA_EXT_GLYPH_BASE));
        } else if (tok.kind == GTA_KIND_ASCII) {
            int32_t id = gta_bind_pg_map_byte(tok.glyph) & 0xFF;
            cells[n].key = id == 0xFF ? -1 : id;
        } else {
            return -GTA_FAULT_DECODE;
        }
        n++;
    }
}

void gta_hook_pager(const uint8_t *str)
{
    struct gta_pack_view v;
    struct pg_cell cells[GTA_PG_MAX_CELLS];
    uint32_t keys[GTA_PG_MAX_SLOTS], tile[8], len = 0, addr, y;
    const uint8_t *pack;
    int32_t rc, n, i, j, slots = 0;

    pack = gta_bind_pack(&len);
    rc = gta_pack_open(pack, len, &v);
    if (rc < 0) {
        gta_bind_fault((uint32_t)(-rc));
        return;
    }
    if (str == 0 || !gta_pack_owns(&v, str)) {
        gta_bind_pg_legacy(str);
        return;
    }
    /* preflight: decode, glyphs and slot budget, before any write */
    n = scan(&v, str, cells);
    if (n < 0) {
        gta_bind_fault((uint32_t)(-n));
        return;
    }
    for (i = 0; i < n; i++) {
        uint32_t k;
        if (cells[i].key < 0)
            continue;
        k = (uint32_t)cells[i].key;
        if (k >= 0x10000u) {
            rc = ko_tile(&v, k & 0xFFFFu, tile);
            if (rc < 0) {
                gta_bind_fault((uint32_t)(-rc));
                return;
            }
        } else if (gta_bind_pg_glyph_cell(k) == 0) {
            gta_bind_fault(GTA_FAULT_GLYPH_MISSING);
            return;
        }
        for (j = 0; j < slots && keys[j] != k; j++)
            ;
        if (j == slots) {
            if (slots >= (int32_t)GTA_PG_MAX_SLOTS) {
                gta_bind_fault(GTA_FAULT_PG_CACHE);
                return;
            }
            keys[slots++] = k;
        }
    }

    /* original prologue state writes and early exits */
    gta_bind_pg_word_set(B + GTA_PG_OFF_STR, (uint32_t)(uintptr_t)str);
    gta_bind_pg_word_set(B + GTA_PG_OFF_LEN, 0);
    gta_bind_pg_word_set(B + GTA_PG_OFF_ACTIVE, 1);
    if (gta_bind_pg_word(GTA_PG_GLOBAL_BLOCK) != 0 || gta_bind_pg_word(B + GTA_PG_OFF_BUSY) != 0 ||
        gta_bind_pg_word(B + GTA_PG_OFF_LAST) == (uint32_t)(uintptr_t)str)
        return;
    gta_bind_pg_word_set(B + GTA_PG_OFF_LEN, (uint32_t)n);

    for (i = 0; i < (int32_t)GTA_PG_CLEAR_CELLS; i++)
        gta_bind_pg_map16(GTA_PG_MAP_CLEAR + 2u * (uint32_t)i, GTA_PG_BLANK);

    addr = GTA_PG_MAP_ROW + (GTA_PG_MAP_RIGHT_COL - (uint32_t)n) * 2u;
    slots = 0;
    for (i = 0; i < n; i++, addr += 2) {
        uint32_t k;
        if (cells[i].key < 0) {
            gta_bind_pg_map16(addr, GTA_PG_BLANK);
            continue;
        }
        k = (uint32_t)cells[i].key;
        for (j = 0; j < slots && keys[j] != k; j++)
            ;
        if (j == slots) {
            if (k >= 0x10000u) {
                (void)ko_tile(&v, k & 0xFFFFu, tile);   /* preflighted */
            } else {
                const uint8_t *c = gta_bind_pg_glyph_cell(k);
                for (y = 0; y < 8; y++)
                    tile[y] = (uint32_t)c[4 * y] | ((uint32_t)c[4 * y + 1] << 8) |
                              ((uint32_t)c[4 * y + 2] << 16) | ((uint32_t)c[4 * y + 3] << 24);
            }
            for (y = 0; y < 8; y++)
                gta_bind_pg_tile32(GTA_PG_CACHE_BASE + GTA_PG_TILE_BYTES * (uint32_t)j + 4u * y, tile[y]);
            keys[slots++] = k;
        }
        gta_bind_pg_map16(addr, 0xF000u | ((uint32_t)j + GTA_PG_TILE_BASE));
    }
    gta_bind_pg_word_set(B + GTA_PG_OFF_DONE, 1);
    gta_bind_pg_word_set(B + GTA_PG_OFF_LAST, gta_bind_pg_word(B + GTA_PG_OFF_STR));
}
