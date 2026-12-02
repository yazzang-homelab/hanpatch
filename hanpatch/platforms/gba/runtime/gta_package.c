/* GTA Advance Korean text research bridge -- package counter 0x080300A8.
 * See gta_package.h. No static storage, no libc. */
#include "gta_package.h"

static int32_t fault(uint32_t code)
{
    gta_bind_fault(code);
    return -(int32_t)code;
}

uint32_t gta_package_hash(const uint8_t *p, uint32_t len)
{
    uint32_t h = 0x811C9DC5u, i;
    for (i = 0; i < len; i++) {
        h ^= p[i];
        h *= 0x01000193u;
    }
    return h;
}

/* No libgcc in the payload: quotient by 10 through repeated subtraction
 * (values are bounded by GTA_PKG_FMT_MAX / the package total). */
static uint32_t div10(uint32_t value, uint32_t *rem)
{
    uint32_t q = 0;
    while (value >= 100u) {
        value -= 100u;
        q += 10u;
    }
    while (value >= 10u) {
        value -= 10u;
        q++;
    }
    *rem = value;
    return q;
}

uint32_t gta_package_format(uint32_t value, uint8_t *out)
{
    uint8_t tmp[4];
    uint32_t n = 0, i, rem;

    if (value > GTA_PKG_FMT_MAX) {
        out[0] = '0';
        return 1;
    }
    do {
        value = div10(value, &rem);
        tmp[n++] = (uint8_t)('0' + rem);
    } while (value);
    for (i = 0; i < n; i++)
        out[i] = tmp[n - 1 - i];
    return n;
}

/* Length of a pack-owned string (without NUL), or -1 when it is not owned
 * or runs off the text interval. */
static int32_t owned_len(const struct gta_pack_view *v, const uint8_t *s)
{
    uint32_t bound, n = 0;
    if (s == 0 || !gta_pack_owns(v, s))
        return -1;
    bound = gta_pack_remaining(v, s);
    while (n < bound && s[n] != 0)
        n++;
    return n < bound ? (int32_t)n : -1;
}

static int append(uint8_t *dst, uint32_t *len, const uint8_t *src, uint32_t n)
{
    uint32_t i;
    if (*len + n >= GTA_PKG_BUFFER_BYTES)
        return 0;
    for (i = 0; i < n; i++)
        dst[(*len)++] = src[i];
    return 1;
}

uint32_t gta_package_ram_bound(const uint8_t *src)
{
    const uint8_t *buf = gta_bind_pkg_buffer();
    volatile uint32_t *tag = gta_bind_pkg_tag();
    uint32_t len;

    if (buf == 0 || tag == 0 || src < buf || src >= buf + GTA_PKG_BUFFER_BYTES)
        return 0;
    if (tag[0] != GTA_PKG_MAGIC)
        return 0;
    len = tag[1];
    if (len >= GTA_PKG_BUFFER_BYTES || buf[len] != 0 || tag[2] != gta_package_hash(buf, len)
        || tag[3] != ~tag[2])
        return 0;
    if (src > buf + len)
        return 0;
    return (uint32_t)(buf + len - src) + 1u;
}

int32_t gta_hook_package(uint32_t sel, uint32_t id)
{
    struct gta_pack_view v;
    uint8_t line[GTA_PKG_BUFFER_BYTES], digits[4];
    const uint8_t *found, *of, *noun, *reward = 0;
    volatile uint32_t *tag;
    uint8_t *buf;
    uint32_t pack_len = 0, len = 0, i, q, rem = 1;
    int32_t rc, n, total = 0, lf, lo, ln, lr = 0;

    found = gta_bind_pack(&pack_len);     /* sets pack_len before it is read */
    rc = gta_pack_open(found, pack_len, &v);
    if (rc < 0)
        return fault((uint32_t)(-rc));
    found = gta_bind_pkg_menu_text(GTA_PKG_ID_FOUND);
    of = gta_bind_pkg_menu_text(GTA_PKG_ID_OF);
    noun = gta_bind_pkg_menu_text(id);
    lf = owned_len(&v, found);
    lo = owned_len(&v, of);
    ln = owned_len(&v, noun);
    if (lf < 0 || lo < 0 || ln < 0)
        return gta_bind_pkg_legacy(sel, id);

    if (gta_bind_pkg_word(GTA_PKG_STATE_BASE + GTA_PKG_OFF_BLOCK_A) != 0 ||
        gta_bind_pkg_word(GTA_PKG_STATE_BASE + GTA_PKG_OFF_BLOCK_B) != 0)
        return 0;

    n = gta_bind_pkg_count(sel, &total);
    if (n > total)
        n = total;

    /* compose on the stack: menu(id) ' ' n menu(158) total ' ' menu(157) */
    if (!append(line, &len, noun, (uint32_t)ln) || !append(line, &len, (const uint8_t *)" ", 1))
        return fault(GTA_FAULT_PKG_OVERFLOW);
    i = gta_package_format((uint32_t)n, digits);
    if (!append(line, &len, digits, i) || !append(line, &len, of, (uint32_t)lo))
        return fault(GTA_FAULT_PKG_OVERFLOW);
    i = gta_package_format((uint32_t)total, digits);
    if (!append(line, &len, digits, i) || !append(line, &len, (const uint8_t *)" ", 1)
        || !append(line, &len, found, (uint32_t)lf))
        return fault(GTA_FAULT_PKG_OVERFLOW);

    q = 0;
    if (n >= 0 && (uint32_t)n <= GTA_PKG_REWARDS * 10u)
        q = div10((uint32_t)n, &rem);
    if (id == GTA_PKG_ID_PACKAGES && rem == 0 && q >= 1u && q <= GTA_PKG_REWARDS) {
        reward = gta_bind_pkg_menu_text(gta_bind_pkg_reward_id(q));
        lr = owned_len(&v, reward);
        if (lr < 0)
            return fault(GTA_FAULT_PKG_REWARD);
        if (!append(line, &len, (const uint8_t *)". ", 2)
            || !append(line, &len, reward, (uint32_t)lr))
            return fault(GTA_FAULT_PKG_OVERFLOW);
    }
    line[len] = 0;

    /* publish: bytes first, then the tag that vouches for them */
    buf = gta_bind_pkg_buffer();
    tag = gta_bind_pkg_tag();
    tag[0] = 0;
    for (i = 0; i <= len; i++)
        buf[i] = line[i];
    tag[1] = len;
    tag[2] = gta_package_hash(buf, len);
    tag[3] = ~tag[2];
    tag[0] = GTA_PKG_MAGIC;

    if (reward != 0)
        gta_bind_pkg_briefing_push(reward);
    gta_bind_pkg_hud_show(buf, GTA_PKG_HUD_MODE);
    return 1;
}
