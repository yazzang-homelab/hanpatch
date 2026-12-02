/* GTA Advance Korean text research bridge -- BRIEFING screen owner hooks.
 * See gta_briefing_owner.h for the contract. No static storage, no libc,
 * no global state: the only state is the owner's own stack frame. */
#include "gta_briefing_owner.h"

static int32_t fault(uint32_t code)
{
    gta_bind_fault(code);
    return -(int32_t)code;
}

static int32_t open_or_fault(struct gta_pack_view *v)
{
    uint32_t len = 0;
    const uint8_t *pack = gta_bind_pack(&len);
    int32_t rc = gta_pack_open(pack, len, v);
    if (rc < 0)
        return fault((uint32_t)(-rc));
    return 0;
}

/* ---- frame context ----------------------------------------------------- */
static int frame_ok(uintptr_t sp)
{
    return (sp & 3u) == 0 && gta_bind_brf_frame_in_ram(sp) != 0;
}

static uint32_t frame_rd(uintptr_t sp, uint32_t off)
{
    return *(const volatile uint32_t *)(sp + off);
}

static void frame_wr(uintptr_t sp, uint32_t off, uint32_t value)
{
    *(volatile uint32_t *)(sp + off) = value;
}

/* Byte length of the NUL-terminated pack string at src (excludes the NUL).
 * A string running off the text interval is GTA_FAULT_BRF_MALFORMED. */
static int32_t pack_strlen(const struct gta_pack_view *v, const uint8_t *src)
{
    uint32_t bound = gta_pack_remaining(v, src), n = 0;
    while (n < bound && src[n] != 0)
        n++;
    if (n >= bound)
        return fault(GTA_FAULT_BRF_MALFORMED);
    return (int32_t)n;
}

/* A RAM stream published as KO must be a complete, terminated KOREAN_PAIR
 * token stream inside GTA_BRF_STREAM_BYTES. LF is legal here (briefing
 * hard break); CR and structure are judged later by gta_briefing_select.
 * Returns the length excluding the NUL. */
static int32_t stream_len(const uint8_t *src)
{
    struct gta_token tok;
    uint32_t off = 0;
    int32_t rc;

    for (;;) {
        if (off >= GTA_BRF_STREAM_BYTES)
            return fault(GTA_FAULT_BRF_MALFORMED);
        rc = gta_decode_token(src + off, GTA_BRF_STREAM_BYTES - off, GTA_MODE_KOREAN_PAIR, &tok);
        if (rc < 0)
            return fault(rc == GTA_ERR_MODE ? GTA_FAULT_MODE : GTA_FAULT_DECODE);
        if (tok.kind == GTA_KIND_END)
            return (int32_t)off;
        off += tok.consumed;
    }
}

/* Classify the consumer's source. Returns 1 (KO: *ko_src / *ko_len set),
 * 0 (legacy: delegate with the ORIGINAL arguments) or -(fault). `lr_ok`
 * says the caller LR is one of the owner's consumer call sites; only then
 * may a RAM pointer equal to the owner SP consult the frame context. */
static int32_t resolve_source(const struct gta_pack_view *v, const uint8_t *src,
                              uintptr_t caller_sp, int lr_ok,
                              const uint8_t **ko_src, uint32_t *ko_len)
{
    int32_t rc;
    uint32_t mode, off;

    if (src == 0) {
        src = gta_bind_brf_menu_text(GTA_BRF_DEFAULT_MENU_ID);
        if (src == 0)
            return 0;
    }
    if (gta_pack_owns(v, src)) {
        rc = pack_strlen(v, src);
        if (rc < 0)
            return rc;
        *ko_src = src;
        *ko_len = (uint32_t)rc;
        return 1;
    }
    if (!lr_ok || (uintptr_t)src != caller_sp)
        return 0;                       /* plain legacy RAM/ROM string */

    /* the owner's own frame: read the producer's snapshot */
    if (!frame_ok(caller_sp))
        return fault(GTA_FAULT_BRF_FRAME);
    if (frame_rd(caller_sp, GTA_BRF_FRAME_SAVED_SRC) != (uint32_t)caller_sp)
        return fault(GTA_FAULT_BRF_CONTEXT);
    mode = frame_rd(caller_sp, GTA_BRF_FRAME_CTX_MODE);
    if (mode == GTA_BRF_MODE_LEGACY)
        return 0;
    if (mode != GTA_BRF_MODE_KO)
        return fault(GTA_FAULT_BRF_CONTEXT);
    off = frame_rd(caller_sp, GTA_BRF_FRAME_CTX_OFF);
    if (off < v->text_off || off >= v->text_off + v->text_len)
        return fault(GTA_FAULT_BRF_CONTEXT);
    rc = stream_len(src);
    if (rc < 0)
        return rc;
    *ko_src = src;
    *ko_len = (uint32_t)rc;
    return 1;
}

/* ---- hook 1: substitution producer 0x0802DF34 -------------------------- */
int32_t gta_hook_briefing_substitute(const uint8_t *src, uint8_t *dst,
                                     uintptr_t caller_sp, uintptr_t caller_lr)
{
    struct gta_pack_view v;
    int owner;
    int32_t rc;

    rc = open_or_fault(&v);
    if (rc < 0)
        return 0; /* production faults halt; a returning host fault is not success */

    owner = (caller_lr == GTA_BRF_LR_PRODUCER && (uintptr_t)dst == caller_sp);
    if (owner) {
        if (!frame_ok(caller_sp)) {
            fault(GTA_FAULT_BRF_FRAME);
            return 0;
        }
        frame_wr(caller_sp, GTA_BRF_FRAME_CTX_OFF, 0);
        frame_wr(caller_sp, GTA_BRF_FRAME_CTX_MODE, GTA_BRF_MODE_LEGACY);
    }
    if (!gta_pack_owns(&v, src))
        return gta_bind_brf_legacy_substitute(src, dst);
    if (!owner) {
        fault(GTA_FAULT_BRF_CONTEXT);
        return 0;
    }

    rc = gta_dialogue_has_percent(src, gta_pack_remaining(&v, src));
    if (rc < 0)
        return 0;
    if (rc == 0)
        return 0;                       /* owner keeps drawing from ROM */
    rc = gta_dialogue_substitute(&v, src, gta_pack_remaining(&v, src), dst, GTA_BRF_STREAM_BYTES);
    if (rc < 0)
        return 0;
    frame_wr(caller_sp, GTA_BRF_FRAME_CTX_OFF, (uint32_t)(src - v.pack));
    frame_wr(caller_sp, GTA_BRF_FRAME_CTX_MODE, GTA_BRF_MODE_KO);
    return 1;                           /* even for an empty expansion */
}

/* ---- hook 2: line count / copy 0x0800725C ----------------------------- */
int32_t gta_hook_briefing_count(int32_t requested_line, uint8_t *dst, const uint8_t *src,
                                uintptr_t caller_sp, uintptr_t caller_lr)
{
    struct gta_pack_view v;
    struct gta_briefing_line ln;
    const uint8_t *ko = 0;
    uint32_t len = 0;
    int32_t rc;

    rc = open_or_fault(&v);
    if (rc < 0)
        return rc;
    rc = resolve_source(&v, src, caller_sp, caller_lr == GTA_BRF_LR_COUNT, &ko, &len);
    if (rc < 0)
        return rc;
    if (rc == 0)
        return gta_bind_brf_legacy_count(requested_line, dst, src);
    if (dst != 0)
        return fault(GTA_FAULT_ARG);    /* KO text is never copied */
    return gta_briefing_select(&v, ko, len, requested_line, &ln);
}

/* ---- hook 3: draw wrapper 0x0800732C ----------------------------------- */
static void map_row_write(uint32_t map_row, uint32_t first_tile, int blank)
{
    uint32_t addr = GTA_BRF_MAP_BASE + GTA_BRF_MAP_ROW_BYTES * (map_row & GTA_BRF_MAP_ROW_MASK);
    uint32_t i;
    for (i = 0; i < GTA_BRF_MAP_COLS; i++)
        gta_bind_brf_map16(addr + 2u * i, blank ? GTA_BRF_MAP_BLANK_TILE : first_tile + i);
}

int32_t gta_hook_briefing_draw(int32_t requested_line, int32_t display_row,
                               const uint8_t *src, uint32_t map_row,
                               uintptr_t caller_sp, uintptr_t caller_lr)
{
    struct gta_pack_view v;
    struct gta_briefing_line ln;
    const uint8_t *ko = 0;
    uint32_t len = 0, tile;
    int lr_ok;
    int32_t total, rc;

    rc = open_or_fault(&v);
    if (rc < 0)
        return rc;
    lr_ok = caller_lr == GTA_BRF_LR_DRAW_0 || caller_lr == GTA_BRF_LR_DRAW_1 ||
            caller_lr == GTA_BRF_LR_DRAW_2;
    rc = resolve_source(&v, src, caller_sp, lr_ok, &ko, &len);
    if (rc < 0)
        return rc;
    if (rc == 0)
        return gta_bind_brf_legacy_draw(requested_line, display_row, src, map_row);

    if (display_row < 0 || display_row >= (int32_t)GTA_BRF_ROWS)
        return fault(GTA_FAULT_BRF_ROW);
    total = gta_briefing_select(&v, ko, len, requested_line, &ln);
    if (total < 0)
        return total;

    /* 0x08007342: clear the 16 px text row; 0x0800734C..0x080073A0: the
     * original's three map rows (tiles, tiles + 30, blank 0x01E6) */
    gta_bind_brf_clear_row(0, display_row * GTA_BRF_ROW_PX, GTA_BRF_CLEAR_COLS);
    tile = GTA_BRF_MAP_FIRST_TILE + GTA_BRF_MAP_TILES_PER_ROW * (uint32_t)display_row;
    map_row_write(map_row, tile, 0);
    map_row_write(map_row + 1u, tile + GTA_BRF_MAP_COLS, 0);
    map_row_write(map_row + 2u, 0, 1);

    if (ln.selected) {
        rc = gta_span_draw(ko + ln.offset, ln.length, GTA_MODE_KOREAN_PAIR,
                           GTA_BRF_CENTER_X, display_row * GTA_BRF_ROW_PX, GTA_ALIGN_CENTER);
        /* centred at 120 with width <= 224 the cursor is >= 0: a negative
         * value here is a returning host fault */
        if (rc < 0)
            return rc;
    }
    /* 0x080073A2: cmp r8, r7 (r7 = count + 9), signed */
    return (requested_line >= total + GTA_BRF_RETURN_SLACK) ? 0 : 1;
}
