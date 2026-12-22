/*
 * Unpacks a zip: stored and deflated files, below 4 GB. Windows has tar.exe
 * for that, Proton (Wine) has nothing.
 */
#include "setup.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

/* ---- inflate (RFC 1951), from memory to memory of the known size ---- */

#define FAST 10

struct codes {
    uint16_t fast[1 << FAST];           /* symbol << 4 | length; 0: longer, or none */
    uint16_t count[16], symbol[288];    /* canonical: how many of each length, in order */
};

struct bits {
    const uint8_t *p, *end;
    uint64_t hold;
    unsigned n, past;                   /* bits held; bytes made up after the end */
};

static void refill(struct bits *b)
{
    while (b->n <= 56) {
        if (b->p < b->end)
            b->hold |= (uint64_t)*b->p++ << b->n;
        else
            b->past++;
        b->n += 8;
    }
}

/* Up to 32, without a refill: the caller has made sure. */
static unsigned take(struct bits *b, unsigned n)
{
    unsigned v = (unsigned)(b->hold & ((1ull << n) - 1));

    b->hold >>= n;
    b->n -= n;
    return v;
}

static BOOL codes_make(struct codes *c, const uint8_t *length, unsigned n)
{
    uint16_t next[16], at[16];
    unsigned i, len, code = 0;
    int left = 1;

    memset(c, 0, sizeof *c);
    for (i = 0; i < n; i++)
        c->count[length[i]]++;
    c->count[0] = 0;
    at[0] = 0;
    for (len = 1; len < 16; len++) {
        left = left * 2 - c->count[len];
        if (left < 0)
            return FALSE;               /* more codes than there are */
        code = (code + c->count[len - 1]) << 1;
        next[len] = (uint16_t)code;
        at[len] = len == 1 ? 0 : (uint16_t)(at[len - 1] + c->count[len - 1]);
    }
    for (i = 0; i < n; i++) {
        unsigned turned = 0, k, v;

        len = length[i];
        if (!len)
            continue;
        c->symbol[at[len]++] = (uint16_t)i;
        v = next[len]++;
        if (len > FAST)
            continue;
        for (k = 0; k < len; k++)       /* codes come with their first bit lowest */
            turned |= (v >> k & 1) << (len - 1 - k);
        for (k = turned; k < 1 << FAST; k += 1u << len)
            c->fast[k] = (uint16_t)(i << 4 | len);
    }
    return TRUE;
}

/* The next symbol, of at most 15 bits; -1: no such code. */
static int symbol(struct bits *b, const struct codes *c)
{
    unsigned e = c->fast[b->hold & ((1 << FAST) - 1)], len;
    int code = 0, first = 0, index = 0;

    if (e) {
        take(b, e & 15);
        return (int)(e >> 4);
    }
    for (len = 1; len < 16; len++) {
        code |= (int)take(b, 1);
        if (code - c->count[len] < first)
            return c->symbol[index + (code - first)];
        index += c->count[len];
        first = (first + c->count[len]) << 1;
        code <<= 1;
    }
    return -1;
}

static BOOL dynamic_codes(struct bits *b, struct codes *lit, struct codes *dist)
{
    static const uint8_t order[19] = { 16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15 };
    uint8_t length[320] = { 0 };
    unsigned nlit, ndist, n, i;

    refill(b);
    nlit = take(b, 5) + 257;
    ndist = take(b, 5) + 1;
    n = take(b, 4) + 4;
    if (nlit > 286 || ndist > 30)
        return FALSE;
    for (i = 0; i < n; i++) {
        refill(b);
        length[order[i]] = (uint8_t)take(b, 3);
    }
    if (!codes_make(lit, length, 19))
        return FALSE;
    memset(length, 0, 19);
    for (i = 0; i < nlit + ndist;) {
        int s;
        unsigned again;
        uint8_t v = 0;

        refill(b);
        s = symbol(b, lit);
        if (s < 0)
            return FALSE;
        if (s < 16) {
            length[i++] = (uint8_t)s;
            continue;
        }
        if (s == 16) {
            if (!i)
                return FALSE;
            v = length[i - 1];
        }
        again = s == 16 ? 3 + take(b, 2) : s == 17 ? 3 + take(b, 3) : 11 + take(b, 7);
        if (i + again > nlit + ndist)
            return FALSE;
        while (again--)
            length[i++] = v;
    }
    return length[256] && codes_make(lit, length, nlit) && codes_make(dist, length + nlit, ndist);
}

static void fixed_codes(struct codes *lit, struct codes *dist)
{
    uint8_t length[288];
    unsigned i;

    for (i = 0; i < 288; i++)
        length[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
    codes_make(lit, length, 288);
    memset(length, 5, 30);
    codes_make(dist, length, 30);
}

static BOOL inflate(const uint8_t *in, size_t in_size, uint8_t *out, size_t size)
{
    static const uint16_t base[29] = { 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43,
                                       51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258 };
    static const uint8_t extra[29] = { 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3,
                                       4, 4, 4, 4, 5, 5, 5, 5, 0 };
    static const uint16_t far_base[30] = { 1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257,
                                           385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193,
                                           12289, 16385, 24577 };
    struct bits b = { in, in + in_size, 0, 0, 0 };
    struct codes lit, dist;
    size_t at = 0;
    unsigned last;

    do {
        unsigned type;

        refill(&b);
        last = take(&b, 1);
        type = take(&b, 2);
        if (type == 0) {
            unsigned n;

            take(&b, b.n & 7);
            n = take(&b, 16);
            if ((n ^ 0xFFFF) != take(&b, 16) || b.past)
                return FALSE;
            b.p -= b.n / 8;             /* those held are the first of them */
            b.hold = b.n = 0;
            if (n > (size_t)(b.end - b.p) || n > size - at)
                return FALSE;
            memcpy(out + at, b.p, n);
            b.p += n;
            at += n;
            continue;
        }
        if (type == 3)
            return FALSE;
        if (type == 1)
            fixed_codes(&lit, &dist);
        else if (!dynamic_codes(&b, &lit, &dist))
            return FALSE;
        for (;;) {
            size_t n, back;
            int s;

            refill(&b);                 /* 57 bits or more: 15 + 5 + 15 + 13 at most */
            s = symbol(&b, &lit);
            if (s == 256)
                break;
            if (s >= 0 && s < 256) {
                if (at == size)
                    return FALSE;
                out[at++] = (uint8_t)s;
                continue;
            }
            if (s < 0 || s > 285)
                return FALSE;
            n = base[s - 257] + take(&b, extra[s - 257]);
            s = symbol(&b, &dist);
            if (s < 0 || s > 29)
                return FALSE;
            back = far_base[s] + take(&b, s < 4 ? 0 : (unsigned)s / 2 - 1);
            if (back > at || n > size - at)
                return FALSE;
            while (n--) {
                out[at] = out[at - back];
                at++;
            }
        }
        if (b.past > b.n / 8)
            return FALSE;               /* cut short */
    } while (!last);
    return at == size;
}

/* ---- the zip ---- */

static uint32_t le(const uint8_t *p, int bytes)
{
    uint32_t v = 0;

    while (bytes--)
        v = v << 8 | p[bytes];
    return v;
}

static uint32_t crc32_of(const uint8_t *p, size_t n)
{
    static uint32_t table[256];
    uint32_t c, i, k;

    if (!table[1])
        for (i = 0; i < 256; i++) {
            for (c = i, k = 0; k < 8; k++)
                c = c & 1 ? 0xEDB88320u ^ c >> 1 : c >> 1;
            table[i] = c;
        }
    for (c = ~0u; n--; p++)
        c = table[(c ^ *p) & 0xFF] ^ c >> 8;
    return ~c;
}

/* Every folder of a file's path, after the first `from` characters. */
static void folders_make(wchar_t *path, size_t from)
{
    wchar_t *p;

    for (p = path + from; (p = wcschr(p, L'\\')); p++) {
        *p = 0;
        CreateDirectoryW(path, NULL);
        *p = L'\\';
    }
}

static BOOL file_write(const wchar_t *path, const uint8_t *data, DWORD size)
{
    HANDLE f = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
    DWORD put = 0;
    BOOL ok;

    if (f == INVALID_HANDLE_VALUE)
        return FALSE;
    ok = !size || (WriteFile(f, data, size, &put, NULL) && put == size);
    return CloseHandle(f) && ok;
}

/* One entry of the zip's directory, at e, to under `path` (its first `from` characters). */
static BOOL entry_unpack(const uint8_t *zip, size_t zip_size, const uint8_t *e, wchar_t *path, size_t from)
{
    uint32_t method = le(e + 10, 2), packed = le(e + 20, 4), size = le(e + 24, 4);
    uint32_t name = le(e + 28, 2), at = le(e + 42, 4);
    const uint8_t *data;
    uint8_t *out = NULL;
    wchar_t *p = path + from;
    int n = MultiByteToWideChar(CP_UTF8, 0, (const char *)e + 46, (int)name, p, 1023);
    BOOL ok;

    if (!n)
        return FALSE;
    p[n] = 0;
    for (; *p; p++)
        if (*p == L'/')
            *p = L'\\';
    p = path + from;
    if (*p == L'\\' || wcschr(p, L':') || wcsstr(p, L".."))
        return FALSE;                   /* never outside the folder */
    folders_make(path, from);
    if (p[n - 1] == L'\\')
        return TRUE;
    if ((uint64_t)at + 30 > zip_size || le(zip + at, 4) != 0x04034B50)
        return FALSE;
    data = zip + at + 30;
    if ((uint64_t)at + 30 + le(zip + at + 26, 2) + le(zip + at + 28, 2) + packed > zip_size)
        return FALSE;
    data += le(zip + at + 26, 2) + le(zip + at + 28, 2);
    if (method == 0 && packed == size) {
        ok = TRUE;
    } else if (method == 8 && (out = malloc(size ? size : 1))) {
        ok = inflate(data, packed, out, size);
        data = out;
    } else {
        ok = FALSE;
    }
    ok = ok && crc32_of(data, size) == le(e + 16, 4) && file_write(path, data, size);
    free(out);
    return ok;
}

BOOL unzip(const wchar_t *zip, const wchar_t *to)
{
    HANDLE f = CreateFileW(zip, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL), map = NULL;
    wchar_t *path = malloc((MAX_PATH + 1032) * sizeof *path);
    const uint8_t *z = NULL, *end, *e;
    LARGE_INTEGER size = { 0 };
    uint32_t count, i, at;
    size_t from;
    BOOL ok = FALSE;

    if (f == INVALID_HANDLE_VALUE || !path || !GetFileSizeEx(f, &size) || size.QuadPart < 22
        || !(map = CreateFileMappingW(f, NULL, PAGE_READONLY, 0, 0, NULL))
        || !(z = MapViewOfFile(map, FILE_MAP_READ, 0, 0, 0)))
        goto done;
    /* The directory's end is last, before a comment of at most 64 KB. */
    for (end = z + size.QuadPart - 22; le(end, 4) != 0x06054B50; end--)
        if (end == z || end < z + size.QuadPart - 22 - 0xFFFF)
            goto done;
    count = le(end + 10, 2);
    at = le(end + 16, 4);
    /* Paths past MAX_PATH too. */
    from = (size_t)_snwprintf(path, MAX_PATH + 8, L"\\\\?\\%ls\\", to);
    if (from >= MAX_PATH + 8 || at > (uint64_t)size.QuadPart)
        goto done;
    CreateDirectoryW(to, NULL);
    for (i = 0, e = z + at; i < count; i++) {
        if (e + 46 > end || le(e, 4) != 0x02014B50 || e + 46 + le(e + 28, 2) > end
            || !entry_unpack(z, (size_t)size.QuadPart, e, path, from))
            goto done;
        e += 46 + le(e + 28, 2) + le(e + 30, 2) + le(e + 32, 2);
    }
    ok = TRUE;
done:
    if (z)
        UnmapViewOfFile(z);
    if (map)
        CloseHandle(map);
    if (f != INVALID_HANDLE_VALUE)
        CloseHandle(f);
    free(path);
    return ok;
}
