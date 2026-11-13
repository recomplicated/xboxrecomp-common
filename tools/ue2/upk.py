"""Unreal Engine 2 package tables (package version 100) inside decompressed linker data.

In an Xbox .lin file the import and export tables follow the name table directly; export offsets
are those of the original .u file, and the object data sits elsewhere, in load order (find
records by their shape).
"""
import struct

PACKAGE_TAG = 0x9E2A83C1


def ci(b, o):
    """Read a compact index at o: (value, offset after it)."""
    x = b[o]
    o += 1
    neg = x & 0x80
    v = x & 0x3f
    if x & 0x40:
        sh = 6
        while True:
            x = b[o]
            o += 1
            v |= (x & 0x7f) << sh
            sh += 7
            if not x & 0x80:
                break
    return (-v if neg else v), o


class Pkg:
    """The name, import and export tables of the package whose tag is at offset p of d."""

    def __init__(self, d, p):
        self.d = d
        self.p = p
        ver, lic, flags, nn, no, ne, eo, ni, io = struct.unpack_from('<HHIIIIIII', d, p + 4)
        self.names = []
        o = p + no
        for _ in range(nn):
            n, o = ci(d, o)
            self.names.append(d[o:o + n - 1].decode('latin1'))
            o += n + 4                      # the string, then its flags
        self.imps = []                      # (class name, outer, object name)
        for _ in range(ni):
            cp, o = ci(d, o)
            cn, o = ci(d, o)
            pk = struct.unpack_from('<i', d, o)[0]
            o += 4
            on, o = ci(d, o)
            self.imps.append((self.names[cn], pk, self.names[on]))
        self.imps_end = o
        self.exps = []
        for _ in range(ne):
            c, o = ci(d, o)
            su, o = ci(d, o)
            pk = struct.unpack_from('<i', d, o)[0]
            o += 4
            on, o = ci(d, o)
            fl = struct.unpack_from('<I', d, o)[0]
            o += 4
            sz, o = ci(d, o)
            off = 0
            if sz > 0:
                off, o = ci(d, o)
            self.exps.append(dict(cls=c, sup=su, pkg=pk, name=self.names[on], flags=fl, size=sz, off=off))
        self.end = o

    def obj(self, i):
        """Full dotted path of object reference i (> 0 export, < 0 import, 0 None)."""
        if i > 0:
            e = self.exps[i - 1]
            return (self.obj(e['pkg']) + '.' if e['pkg'] else '') + e['name']
        if i < 0:
            c, pk, n = self.imps[-i - 1]
            return (self.obj(pk) + '.' if pk else '') + n
        return 'None'
