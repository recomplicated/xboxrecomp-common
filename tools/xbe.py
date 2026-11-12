"""An XBE file and its section table, mapped between file offsets and virtual addresses.

The section table comes from the toolkit's analysis (`python -m tools.xbe_parser default.xbe
--json analysis.json`, which regen.sh writes to build/xr/analysis.json).
"""
import json


def num(value):
    """A JSON number that may be written as a hex string."""
    return int(value, 0) if isinstance(value, str) else value


class Xbe:
    def __init__(self, xbe_path, analysis_path):
        with open(xbe_path, "rb") as f:
            self.data = f.read()
        with open(analysis_path) as f:
            self.sections = [
                {
                    "name": s["name"],
                    "va": num(s["virtual_addr"]),
                    "raw": num(s["raw_addr"]),
                    "size": num(s["raw_size"]),
                    "executable": bool(s.get("executable")),
                }
                for s in json.load(f)["sections"]
            ]

    def section_at_va(self, va, length=1):
        for s in self.sections:
            if s["va"] <= va and va + length <= s["va"] + s["size"]:
                return s
        return None

    def va_to_offset(self, va):
        s = self.section_at_va(va)
        return None if s is None else s["raw"] + va - s["va"]

    def offset_to_va(self, offset):
        """(va, section name) of a file offset, or (None, None) outside every section."""
        for s in self.sections:
            if s["raw"] <= offset < s["raw"] + s["size"]:
                return s["va"] + offset - s["raw"], s["name"]
        return None, None

    def read(self, va, length):
        """Bytes at a virtual address, or None when they are not all in one section."""
        s = self.section_at_va(va, length)
        if s is None:
            return None
        o = s["raw"] + va - s["va"]
        return self.data[o:o + length]


def load_function_starts(functions_path):
    """{start: end} from the toolkit's disasm functions.json (a list, or a dict of them)."""
    with open(functions_path) as f:
        fj = json.load(f)
    items = fj.get("functions", fj) if isinstance(fj, dict) else fj
    if isinstance(items, dict):
        items = items.values()
    out = {}
    for fn in items:
        start = num(fn.get("start", fn.get("address")))
        end = num(fn.get("end")) if fn.get("end") is not None else None
        out[start] = end
    return out
