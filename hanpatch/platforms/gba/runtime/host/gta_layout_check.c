/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- HOST layout
 * check for the paged consumers: PORTRAIT dialogue, BRIEFING and the HUD
 * text page (hud21 / hud28).
 *
 * This is a host-only executable (never linked into the ARM payload). It
 * links the real planners gta_dialogue.c / gta_briefing.c / gta_hud_page.c
 * with the real codec and renderer and answers exactly one question per
 * invocation:
 *
 *   gta_layout_check <pack.bin> <tables.bin> portrait|briefing <text_offset>
 *   gta_layout_check <pack.bin> <tables.bin> hud21|hud25|hud28 <text_offset> <width>
 *
 *   pack.bin     the serialized v3 font/text pack, opened by gta_pack_open
 *   tables.bin   448 bytes read by the Python owner from the AUTHENTICATED
 *                source ROM: small width table (ROM 0x851310, 96 bytes,
 *                indexed by byte - 32 for bytes 0x20..0x7F), large width
 *                table (ROM 0x83F4D0, 96 bytes), toupper flag table (ROM
 *                0xBD3165, 256 bytes, indexed by the byte itself)
 *   text_offset  pack-relative offset of the NUL-terminated KO string; the
 *                Python owner has already proven it lies inside the text
 *                interval, the C side re-checks with gta_pack_owns
 *
 * portrait: small font (0x0203631C non-zero), gta_dialogue_check_text
 *           (LF/CR refused, NUL required inside the interval), then
 *           gta_dialogue_paginate page after page with strict progress
 *           (next_off > start, next_off <= len) until the text is
 *           exhausted. Pages and rows are counted, nothing is drawn.
 * briefing: large font, byte length up to the NUL inside the interval,
 *           gta_briefing_select(-1) counting every non-empty line (LF is a
 *           hard break there, CR is refused by the planner itself).
 * hud21 /  hud28: the real HUD page planner gta_hud_plan_page, driven
 *           exactly as gta_hook_hud_text drives it: KOREAN_PAIR, the leading
 *           0x09/0x0A/0x0D/0x20 bytes skipped, start_off 0, start_style 0,
 *           ctrl_style all 0, the NUL inside the span, and page after page
 *           with strict progress until the terminator is reached. The skip
 *           matters: a leading LF would otherwise eat a row and a leading TAB
 *           a cell, which can change the page count. A string that is empty
 *           after the skip is reported as bytes=0 pages=0 cache=0, the same
 *           way an empty portrait string reports zero pages. The kind string
 *           carries the row width (hud21 = 21 cells, margin 8; hud28 = 28
 *           cells, margin 1) and the width argument must agree with it (21
 *           for hud21, 28 for hud28). `bytes` is the length the planner
 *           consumed (after the lead skip); pages and the maximum cache slots
 *           one page needed are counted, nothing is drawn.
 *           The mapper callback is the CONSERVATIVE ASCII stand-in: bytes
 *           0x21..0x7E map to the distinct glyph id equal to the byte, every
 *           other byte is an unmapped blank spacing cell. That proves the
 *           planner's key/cache accounting for distinct keys, not pixel
 *           identity with the original mapper at 0x0802DD2C (whose table
 *           this host does not have).
 *
 * Substitution: a '%' in the text (gta_dialogue_has_percent) means the
 * runtime expands values this host does not have. That is reported as
 * `status=unresolved domain=substitution`, never as a layout pass and never
 * with invented values.
 *
 * Output (stdout, exactly one line, exit 0):
 *   status=valid kind=portrait bytes=N pages=P lines=L
 *   status=valid kind=briefing bytes=N lines=L
 *   status=valid kind=hud21|hud28 bytes=N pages=P cache=C
 *   status=fault kind=<k> code=<GTA_FAULT_*>
 *   status=fault kind=hud21|hud28 code=<signed codec or HUD error code>
 *   status=unresolved kind=<k> domain=substitution
 * The HUD planner returns negative codes whose magnitudes collide with the
 * positive GTA_FAULT_* namespace (GTA_HUD_ERR_WIDTH is -20, GTA_FAULT_HUD_PLAN
 * is 20), so a hud fault is printed signed and never folded into the fault
 * code global.
 * Exit 2: usage / file error (stderr says why). Exit 3: the planner broke its
 * own progress contract (stderr). Any draw or game binding: abort() -- a
 * layout check must never reach one, and a silent no-op would hide it.
 *
 * Mutable state (pack buffer, tables, font globals, fault code) is host-only
 * static storage; the ARM slices keep their no-globals rule untouched.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gta_dialogue.h"
#include "gta_briefing.h"
#include "gta_hud_page.h"

#define WIDTH_TABLE_BYTES   96u   /* bytes 0x20..0x7F */
#define TOUPPER_TABLE_BYTES 256u
#define TABLES_BYTES        (2u * WIDTH_TABLE_BYTES + TOUPPER_TABLE_BYTES)
#define PACK_MAX_BYTES      (4u * 1024u * 1024u)

static uint8_t *pack;
static uint32_t pack_len;
static uint8_t small_widths[WIDTH_TABLE_BYTES];
static uint8_t large_widths[WIDTH_TABLE_BYTES];
static uint8_t toupper_flags[TOUPPER_TABLE_BYTES];
static struct gta_font_globals globals;
static uint32_t fault_code;

/* ---- renderer bindings ------------------------------------------------- */
const uint8_t *gta_bind_pack(uint32_t *n) { *n = pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { *out = globals; }
uint32_t gta_bind_toupper(uint32_t b)
{
    b &= 0xFFu;
    return (toupper_flags[b] & 0x02u) ? b - 32u : b;   /* 0x0806DAD4 */
}
int32_t gta_bind_fault(uint32_t code)
{
    if (fault_code == 0)
        fault_code = code;
    return -(int32_t)code;
}

/* ---- every drawing / game binding is unreachable from a layout check ---- */
static void unexpected(const char *name)
{
    fprintf(stderr, "gta_layout_check: unexpected binding %s\n", name);
    fflush(stderr);
    abort();
}
void gta_bind_blit_cell8(uint32_t d, int32_t x, const uint8_t *c, int32_t t) { (void)d; (void)x; (void)c; (void)t; unexpected("blit_cell8"); }
void gta_bind_legacy_draw_glyph(uint32_t b, int32_t x, int32_t y) { (void)b; (void)x; (void)y; unexpected("legacy_draw_glyph"); }
int32_t gta_bind_legacy_draw_left(const uint8_t *s, int32_t x, int32_t y) { (void)s; (void)x; (void)y; unexpected("legacy_draw_left"); return 0; }
void gta_bind_legacy_draw_center(const uint8_t *s, int32_t x, int32_t y) { (void)s; (void)x; (void)y; unexpected("legacy_draw_center"); }
void gta_bind_legacy_draw_right(const uint8_t *s, int32_t x, int32_t y) { (void)s; (void)x; (void)y; unexpected("legacy_draw_right"); }
const uint8_t *gta_bind_dlg_directory(uint32_t *count) { (void)count; unexpected("dlg_directory"); return 0; }
const uint8_t *gta_bind_dlg_resolve(uint32_t w) { (void)w; unexpected("dlg_resolve"); return 0; }
uint32_t gta_bind_dlg_language(void) { unexpected("dlg_language"); return 0; }
uint32_t gta_bind_dlg_skip_get(void) { unexpected("dlg_skip_get"); return 0; }
void gta_bind_dlg_skip_set(void) { unexpected("dlg_skip_set"); }
uint32_t gta_bind_dlg_ready(void) { unexpected("dlg_ready"); return 0; }
void gta_bind_dlg_begin_bg(void) { unexpected("dlg_begin_bg"); }
void gta_bind_dlg_begin_a(uint32_t f) { (void)f; unexpected("dlg_begin_a"); }
void gta_bind_dlg_begin_b(uint32_t f) { (void)f; unexpected("dlg_begin_b"); }
void gta_bind_dlg_clear_row(int32_t x, int32_t y, int32_t w) { (void)x; (void)y; (void)w; unexpected("dlg_clear_row"); }
void gta_bind_dlg_tick_a(void) { unexpected("dlg_tick_a"); }
void gta_bind_dlg_tick_b(void) { unexpected("dlg_tick_b"); }
void gta_bind_dlg_tick_c(void) { unexpected("dlg_tick_c"); }
uint32_t gta_bind_dlg_keys(void) { unexpected("dlg_keys"); return 0; }
void gta_bind_dlg_ack(uint32_t id) { (void)id; unexpected("dlg_ack"); }
void gta_bind_dlg_end_a(void) { unexpected("dlg_end_a"); }
void gta_bind_dlg_end_b(void) { unexpected("dlg_end_b"); }
uint32_t gta_bind_dlg_number(uint32_t i) { (void)i; unexpected("dlg_number"); return 0; }
void gta_bind_dlg_format_uint(uint32_t v, uint8_t *tmp) { (void)v; (void)tmp; unexpected("dlg_format_uint"); }
uint32_t gta_bind_dlg_symbol(uint32_t l) { (void)l; unexpected("dlg_symbol"); return 0; }
const uint8_t *gta_bind_dlg_menu_text(uint32_t id) { (void)id; unexpected("dlg_menu_text"); return 0; }
int32_t gta_bind_dlg_legacy_message(uint32_t id, uint32_t f) { (void)id; (void)f; unexpected("dlg_legacy_message"); return 0; }

/* ---- I/O ---------------------------------------------------------------- */
static int usage(const char *why)
{
    fprintf(stderr, "gta_layout_check: %s\n", why);
    return 2;
}

static int read_file(const char *path, uint8_t *dst, uint32_t cap, uint32_t *n)
{
    FILE *f = fopen(path, "rb");
    size_t got;
    if (!f)
        return 0;
    got = fread(dst, 1, cap, f);
    if (got == cap && fgetc(f) != EOF) {   /* longer than the buffer */
        fclose(f);
        return 0;
    }
    fclose(f);
    *n = (uint32_t)got;
    return 1;
}

static int load_tables(const char *path)
{
    uint8_t buf[TABLES_BYTES];
    uint32_t n = 0;
    if (!read_file(path, buf, TABLES_BYTES, &n) || n != TABLES_BYTES)
        return 0;
    memcpy(small_widths, buf, WIDTH_TABLE_BYTES);
    memcpy(large_widths, buf + WIDTH_TABLE_BYTES, WIDTH_TABLE_BYTES);
    memcpy(toupper_flags, buf + 2u * WIDTH_TABLE_BYTES, TOUPPER_TABLE_BYTES);
    return 1;
}

static int parse_u32(const char *s, uint32_t *out)
{
    char *end = 0;
    unsigned long v;
    if (*s == 0 || *s == '-' || *s == '+')
        return 0;
    v = strtoul(s, &end, 10);
    if (*end != 0 || v > 0xFFFFFFFFul)
        return 0;
    *out = (uint32_t)v;
    return 1;
}

static void set_font(uint32_t small_font)
{
    globals.cell_base = 0;
    globals.tiles_per_row = 30;
    globals.dest_base = 0;
    globals.width_table = small_font ? small_widths : large_widths;
    globals.colour_offset = 0;
    globals.small_font = small_font;
}

/* the HUD lead skip of gta_hook_hud_text (gta_hud.c is_lead_skip) */
static int is_lead_skip(uint8_t b)
{
    return b == 0x09u || b == 0x0Au || b == 0x0Du || b == 0x20u;
}

static int report_fault(const char *kind, int32_t rc)
{
    uint32_t code = fault_code ? fault_code : (uint32_t)(-rc);
    printf("status=fault kind=%s code=%u\n", kind, (unsigned)code);
    return 0;
}

static int report_substitution(const char *kind)
{
    printf("status=unresolved kind=%s domain=substitution\n", kind);
    return 0;
}

/* A HUD planner error is a signed codec/HUD code; the positive fault global
 * (which only gta_dialogue_has_percent can still set here) must not swallow it. */
static int report_hud_fault(const char *kind, int32_t rc)
{
    printf("status=fault kind=%s code=%d\n", kind, (int)rc);
    return 0;
}

/* ---- portrait: real dialogue validation + real balanced pagination ---- */
static int check_portrait(const struct gta_pack_view *v, const uint8_t *src, uint32_t bound)
{
    struct gta_dialogue_page page;
    uint32_t len, off = 0, pages = 0, lines = 0;
    int32_t rc;

    set_font(1);
    rc = gta_dialogue_check_text(src, bound);
    if (rc < 0)
        return report_fault("portrait", rc);
    len = (uint32_t)rc;
    rc = gta_dialogue_has_percent(src, bound);
    if (rc < 0)
        return report_fault("portrait", rc);
    if (rc == 1)
        return report_substitution("portrait");
    while (off < len) {
        rc = gta_dialogue_paginate(v, src, len, off, &page);
        if (rc < 0)
            return report_fault("portrait", rc);
        if (page.rows == 0 || page.rows > GTA_DLG_ROWS || page.next_off <= off || page.next_off > len) {
            fprintf(stderr, "gta_layout_check: paginate broke progress at %u (rows %u next %u len %u)\n",
                    (unsigned)off, (unsigned)page.rows, (unsigned)page.next_off, (unsigned)len);
            return 3;
        }
        pages++;
        lines += page.rows;
        off = page.next_off;
    }
    rc = gta_dialogue_paginate(v, src, len, len, &page);
    if (rc != 0 || page.rows != 0) {
        fprintf(stderr, "gta_layout_check: paginate did not stop at len\n");
        return 3;
    }
    if (fault_code) {
        fprintf(stderr, "gta_layout_check: fault %u reported on a passing path\n", (unsigned)fault_code);
        return 3;
    }
    printf("status=valid kind=portrait bytes=%u pages=%u lines=%u\n",
           (unsigned)len, (unsigned)pages, (unsigned)lines);
    return 0;
}

/* ---- hud: real page planner, conservative ASCII mapper ------------------- */
static int32_t hud_map(void *ctx, uint8_t byte, uint16_t *glyph)
{
    (void)ctx;
    if (byte < 0x21u || byte > 0x7Eu)
        return 0;                  /* unmapped: blank spacing cell */
    *glyph = (uint16_t)byte;       /* distinct key per printable byte */
    return 1;
}

static int check_hud(const uint8_t *src, uint32_t bound, uint32_t width, const char *kind)
{
    struct gta_hud_request req;
    struct gta_hud_plan plan;
    uint32_t len = 0, skip = 0, off = 0, style = 0, pages = 0, max_cache = 0;
    int32_t rc;

    while (len < bound && src[len] != 0)
        len++;
    if (len >= bound) {
        /* no NUL inside the text interval: the pack string is malformed */
        gta_bind_fault(GTA_FAULT_DLG_MALFORMED);
        return report_fault(kind, -GTA_FAULT_DLG_MALFORMED);
    }
    /* gta_hook_hud_text skips leading 0x09/0x0A/0x0D/0x20 before planning. The
     * skip is NOT cosmetic: a leading LF would otherwise consume a row and a
     * leading TAB a cell, which can change the page count. A NUL right after
     * the skipped bytes is the hook's dismissal (nothing drawn), reported as
     * the empty layout -- bytes=0, no page, no cache -- the same way an empty
     * portrait string reports zero pages. */
    while (skip < bound && is_lead_skip(src[skip]))
        skip++;
    src += skip;
    len -= skip;
    if (len == 0) {
        printf("status=valid kind=%s bytes=0 pages=0 cache=0\n", kind);
        return 0;
    }
    rc = gta_dialogue_has_percent(src, bound - skip);
    if (rc < 0)
        return report_fault(kind, rc);
    if (rc == 1)
        return report_substitution(kind);

    req.src = src;
    req.src_len = len + 1;         /* the NUL is inside the span, as in the hook */
    req.mode = GTA_MODE_KOREAN_PAIR;
    req.width = (uint8_t)width;
    req.lang = 0;
    req.ctrl_style[0] = 0;
    req.ctrl_style[1] = 0;
    req.ctrl_style[2] = 0;
    req.pad = 0;
    req.map = hud_map;
    req.map_ctx = 0;

    for (;;) {
        req.start_off = off;
        req.start_style = (uint8_t)style;
        rc = gta_hud_plan_page(&req, &plan);
        if (rc < 0)
            return report_hud_fault(kind, rc);
        if (plan.width != width || plan.rows > GTA_HUD_MAX_ROWS ||
            plan.cache_count > GTA_HUD_CACHE_SLOTS || plan.next_style > GTA_HUD_STYLE_MAX) {
            fprintf(stderr, "gta_layout_check: hud plan broke its bounds at %u (width %u rows %u cache %u style %u)\n",
                    (unsigned)off, (unsigned)plan.width, (unsigned)plan.rows,
                    (unsigned)plan.cache_count, (unsigned)plan.next_style);
            return 3;
        }
        if (plan.next_off > len + 1) {
            fprintf(stderr, "gta_layout_check: hud plan left the span at %u (next %u len %u)\n",
                    (unsigned)off, (unsigned)plan.next_off, (unsigned)len);
            return 3;
        }
        pages++;
        if (plan.cache_count > max_cache)
            max_cache = plan.cache_count;
        if (plan.end_reached) {
            if (!plan.terminated || plan.next_off <= off) {
                fprintf(stderr, "gta_layout_check: hud plan ended without a terminator at %u\n",
                        (unsigned)off);
                return 3;
            }
            off = plan.next_off;
            break;
        }
        if (plan.next_off <= off) {
            fprintf(stderr, "gta_layout_check: hud plan broke progress at %u (rows %u next %u)\n",
                    (unsigned)off, (unsigned)plan.rows, (unsigned)plan.next_off);
            return 3;
        }
        off = plan.next_off;
        style = plan.next_style;
    }
    if (off != len + 1 || pages == 0) {
        fprintf(stderr, "gta_layout_check: hud pages did not consume the text (%u of %u)\n",
                (unsigned)off, (unsigned)(len + 1));
        return 3;
    }
    if (fault_code) {
        fprintf(stderr, "gta_layout_check: fault %u reported on a passing path\n", (unsigned)fault_code);
        return 3;
    }
    printf("status=valid kind=%s bytes=%u pages=%u cache=%u\n",
           kind, (unsigned)len, (unsigned)pages, (unsigned)max_cache);
    return 0;
}

/* ---- briefing: real line planner, count-only request --------------------- */
static int check_briefing(const struct gta_pack_view *v, const uint8_t *src, uint32_t bound)
{
    struct gta_briefing_line ln;
    uint32_t len = 0;
    int32_t rc;

    set_font(0);
    while (len < bound && src[len] != 0)
        len++;
    if (len >= bound) {
        /* no NUL inside the text interval: the pack string is malformed */
        gta_bind_fault(GTA_FAULT_BRF_MALFORMED);
        return report_fault("briefing", -GTA_FAULT_BRF_MALFORMED);
    }
    rc = gta_dialogue_has_percent(src, bound);
    if (rc < 0)
        return report_fault("briefing", rc);
    if (rc == 1)
        return report_substitution("briefing");
    rc = gta_briefing_select(v, src, len, -1, &ln);
    if (rc < 0)
        return report_fault("briefing", rc);
    if (ln.selected != 0 || fault_code) {
        fprintf(stderr, "gta_layout_check: briefing count-only call selected a line or faulted\n");
        return 3;
    }
    printf("status=valid kind=briefing bytes=%u lines=%u\n", (unsigned)len, (unsigned)rc);
    return 0;
}

int main(int argc, char **argv)
{
    struct gta_pack_view v;
    uint32_t off = 0, bound, width = 0;
    const uint8_t *src;
    int32_t rc;
    int hud;

    if (argc != 5 && argc != 6)
        return usage("usage: gta_layout_check <pack.bin> <tables.bin> "
                     "portrait|briefing <text_offset> | "
                     "hud21|hud25|hud28 <text_offset> <width>");
    hud = strcmp(argv[3], "hud21") == 0 || strcmp(argv[3], "hud25") == 0 ||
          strcmp(argv[3], "hud28") == 0;
    if (hud) {
        if (argc != 6)
            return usage("hud kinds take the row width as the fifth argument");
        if (!parse_u32(argv[5], &width) ||
            width != (strcmp(argv[3], "hud21") == 0 ? GTA_HUD_WIDTH_21 :
                      strcmp(argv[3], "hud25") == 0 ? GTA_HUD_WIDTH_25 : GTA_HUD_WIDTH_28))
            return usage("hud width must match the kind (21, 25 or 28)");
    } else if (strcmp(argv[3], "portrait") != 0 && strcmp(argv[3], "briefing") != 0) {
        return usage("kind must be portrait, briefing, hud21, hud25 or hud28");
    } else if (argc != 5) {
        return usage("portrait and briefing take no width argument");
    }
    pack = (uint8_t *)malloc(PACK_MAX_BYTES);
    if (!pack)
        return usage("out of memory");
    if (!read_file(argv[1], pack, PACK_MAX_BYTES, &pack_len))
        return usage("cannot read pack");
    if (!load_tables(argv[2]))
        return usage("tables file must hold exactly 448 bytes");
    if (!parse_u32(argv[4], &off))
        return usage("text offset must be an unsigned decimal");

    if (!hud)
        set_font(strcmp(argv[3], "portrait") == 0);   /* the HUD planner reads no font */
    rc = gta_pack_open(pack, pack_len, &v);
    if (rc < 0) {
        printf("status=fault kind=%s code=%u\n", argv[3], (unsigned)(-rc));
        return 0;
    }
    if (off >= pack_len)
        return usage("text offset outside the pack");
    src = pack + off;
    if (!gta_pack_owns(&v, src))
        return usage("text offset outside the text interval");
    bound = gta_pack_remaining(&v, src);
    if (hud)
        rc = check_hud(src, bound, width, argv[3]);
    else
        rc = (strcmp(argv[3], "portrait") == 0) ? check_portrait(&v, src, bound)
                                                 : check_briefing(&v, src, bound);
    free(pack);
    return rc;
}
