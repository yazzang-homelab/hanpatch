/* GTA Advance (GBA, `BGTE`) Korean text research bridge -- legacy BG
 * TILEMAP text writer 0x08004A5C.
 *
 * Original (pristine sha256 215c574d..., work/tilemap-writer-4a5c.asm)
 *   void write(uint32_t col [r0], uint32_t row [r1], int32_t width [r2],
 *              const uint8_t *str [r3])
 *   map cursor = 0x0600E800 + row*64 + col*2 (one halfword per 8x8 cell)
 *   str == NULL or strlen(str) == 0: fill `width` cells with 0xF000.
 *   else: pad = max(width - strlen, 0) cells of 0xF000 on the LEFT
 *         (right-aligned text), then one cell per byte until `width`
 *         cells are written or NUL, then 0xF000 for the rest.
 *   per byte: id = 0x0802DD2C(byte); -1 -> 0xF000 blank cell;
 *     else look id up in the key array 0x02010CA0[0..count) with
 *     count = [0x0200142C]; miss and count <= 36 -> DMA3 the 32-byte cell
 *     0x08346F78 + id*32 to 0x060085E0 + count*32, store key, count+1;
 *     miss and count > 36 -> 0xF000 blank; hit or new slot s ->
 *     0xF000 | (s + 47).
 *   Cache globals are shared with the original and are NOT reset here.
 *
 * Korean path (pointer inside the pack's KO text interval only)
 *   Same geometry: right-aligned in `width` cells, blank 0xF000 padding.
 *   One cell per token: ASCII -> original mapper / cell (same keys as the
 *   original, so ASCII shares cache slots with legacy text); Hangul ->
 *   small font mask expanded to 4bpp (ink 2 -> nibble 3, shadow 1 ->
 *   nibble 1), keyed 0x10000 | syllable index so it never aliases a
 *   mapper id; space -> 0xF000. Controls @0/@8/@9 occupy no cell.
 *   Preflight before ANY write: every glyph must exist and the token count
 *   must be <= width; any failure faults and writes nothing.
 *
 *   Cache pressure: the original is only ever reset on screen entry (shop
 *   init 0x08004E9E), and English needs <= 37 distinct glyphs, so it never
 *   fills. Korean item names together need more distinct syllables than
 *   the 37 slots, so browsing a shop exhausts the cache. When the new keys
 *   do not fit, the cache is compacted: a slot is live iff some cell of the
 *   32x32 map at 0x0600E800 (the only map using this charblock) references
 *   tile 47+slot, excluding the `width` cells this call overwrites. Live
 *   slots move down in order (tile, key, and every referencing map cell are
 *   rewritten), count becomes the live total, then the string is appended
 *   as usual. Only a single screen needing > 37 distinct glyphs still
 *   faults (GTA_FAULT_TM_CACHE).
 *
 * Hook: r3 is the fourth argument (the string), so the r3-clobbering
 * 8-byte veneer cannot be used. The parent installs the same 16-byte
 * r3-preserving front as the HUD hook (push {r3}; ldr r3,[pc,#8];
 * mov ip,r3; pop {r3}; bx ip; nop; .word target|1). Original first 16
 * bytes F0B5 5746 4E46 4546 E0B4 9146 1F1C 4000 (none PC-relative),
 * continuation 0x08004A6D.
 */
#ifndef GTA_TILEMAP_H
#define GTA_TILEMAP_H

#include <stdint.h>
#include "gta_renderer.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GTA_TM_MAP_BASE        0x0600E800u
#define GTA_TM_MAP_ROW_BYTES   64u
#define GTA_TM_BLANK           0xF000u
#define GTA_TM_TILE_BASE       47u
#define GTA_TM_CACHE_BASE      0x060085E0u
#define GTA_TM_TILE_BYTES      32u
#define GTA_TM_CACHE_LAST      36          /* insert allowed while count <= 36 */
#define GTA_TM_CACHE_SLOTS     37u
#define GTA_TM_MAP_CELLS       1024u       /* 32x32 screen block */
#define GTA_TM_KEY_HANGUL      0x10000u
#define GTA_TM_KO_INK_NIBBLE   3u
#define GTA_TM_KO_SHADOW_NIBBLE 1u
#define GTA_TM_PROLOGUE_BYTES  16u

/* fault codes (renderer 1..8, dialogue 16..19, HUD 20..22, briefing 23..27) */
#define GTA_FAULT_TM_WIDTH     28 /* Korean string needs more cells than width */
#define GTA_FAULT_TM_CACHE     29 /* new glyphs would exceed the 37-slot cache */

struct gta_tm_prologue {
    uint32_t address;
    uint8_t  bytes[GTA_TM_PROLOGUE_BYTES];
};
extern const struct gta_tm_prologue gta_tm_prologue_expect[1];

/* ---- bindings ---------------------------------------------------------- */
int32_t  gta_bind_tm_map_byte(uint32_t byte);          /* 0x0802DD2C: id or -1 */
const uint8_t *gta_bind_tm_glyph_cell(uint32_t id);    /* 0x08346F78 + 32*id */
int32_t  gta_bind_tm_cache_count(void);                /* [0x0200142C] */
void     gta_bind_tm_cache_count_set(int32_t count);
uint32_t gta_bind_tm_cache_key(int32_t slot);          /* 0x02010CA0[slot] */
void     gta_bind_tm_cache_key_set(int32_t slot, uint32_t key);
void     gta_bind_tm_tile32(uint32_t addr, uint32_t value); /* VRAM word */
void     gta_bind_tm_map16(uint32_t addr, uint32_t value);  /* VRAM halfword */
uint32_t gta_bind_tm_tile_read32(uint32_t addr);            /* VRAM word */
uint32_t gta_bind_tm_map_read16(uint32_t addr);             /* VRAM halfword */
void     gta_bind_tm_legacy(uint32_t col, uint32_t row, int32_t width,
                            const uint8_t *str);            /* trampoline */

/* ---- hook export replacing 0x08004A5C ---------------------------------- */
void gta_hook_tilemap_write(uint32_t col, uint32_t row, int32_t width,
                            const uint8_t *str);

/* ---- shop MAX+count composite (6 call sites, work/ram-composite-callsites.json)
 * The original builds  getmenu(569) + " " + itoa(count)  in a stack buffer
 * and passes that RAM copy to 0x08004A5C, which loses pack provenance. The
 * parent redirects exactly those six BL instructions to this entry. It
 * recognises the buffer structurally, never by sniffing encodings: the
 * bytes must equal  menu569 ++ ' ' ++ ASCII digits  where menu569 is the
 * string the getter returns right now (the pack-owned Korean text). The
 * Korean prefix is re-read from its pack pointer and composed with the
 * digits into a bounded local pair-encoded string, which then takes the
 * same native path as any pack-owned string. Anything else (a legacy
 * English build, a mismatch) is delegated unchanged to the original.
 *
 * Selection: a Thumb BL cannot reach the appended payload, so the six call
 * sites are not retargeted. The hook front at 0x08004A5C transfers with
 * `bx` and leaves LR as the caller's return address; gta_hook_tilemap_write
 * passes that address to gta_bind_tm_max_site(), which matches it exactly
 * against the six measured return addresses. Identity of the call site, not
 * the buffer contents, decides which path is even considered.
 */
int32_t gta_bind_tm_max_site(uint32_t return_address);
#define GTA_TM_MAX_MENU_ID     569u
#define GTA_TM_COMPOSE_BYTES   48u
const uint8_t *gta_bind_tm_menu_text(uint32_t id);        /* 0x0805E330 */
void gta_hook_tilemap_max_count(uint32_t col, uint32_t row, int32_t width,
                                const uint8_t *buf);

/* Host-testable core: returns the number of composed bytes (NUL excluded) or
 * -1 when `buf` is not exactly prefix ++ ' ' ++ digits. `out` receives a
 * NUL-terminated pair-encoded string of at most GTA_TM_COMPOSE_BYTES. */
int32_t gta_tm_compose_max_count(const uint8_t *prefix, uint32_t prefix_len,
                                 const uint8_t *buf, uint8_t *out);

#ifdef __cplusplus
}
#endif

#endif /* GTA_TILEMAP_H */
