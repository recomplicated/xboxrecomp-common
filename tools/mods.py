"""A game's mod list (config/mods.ini) as C, compiled into the exe.

    mods.py <mods.ini> <out.c>

A missing mods.ini is a game without mods. One section per mod, its name the
mod's id (letters, digits, '_'), with:

    name    what the launcher's Mods tab shows
    text    one or two sentences for the player: what it changes
    credit  where the idea or the values came from
    kind    code (the game's C asks xr_mod_on("id")) or data (patch lines)
    patch   data only, one or more: <disc path> <offset> <original> <new>,
            bytes in hex without spaces, both the same length, e.g.
            D:\\Data\\x.bin 0x20FC 00009642 00C05A45
    saves   yes when the mod changes what is written to saves; no by default
    default on for a mod that is on until the player turns it off (a fix most
            players want, such as a widescreen view); off by default

Lines starting with ';' or '#' are comments. The out file is rewritten only when
its text changes, so an unchanged list rebuilds nothing. Design: docs/mods.md.
"""

import os
import re
import sys

KEYS = {'name', 'text', 'credit', 'kind', 'patch', 'saves', 'default'}
ID = re.compile(r'^[A-Za-z0-9_]+$')
MAX_BYTES = 4096        # one patch (the toolkit's PATCH_MAX_BYTES)


class ModsError(Exception):
    pass


def parse_bytes(text, where):
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{2})+', text):
        raise ModsError(f'{where}: bytes are pairs of hex digits, not {text!r}')
    return bytes.fromhex(text)


def parse_patch(value, where):
    parts = value.rsplit(None, 3)
    if len(parts) != 4:
        raise ModsError(f'{where}: patch is <disc path> <offset> <original> <new>')
    path, offset, original, new = parts
    if not re.match(r'^[Dd]:\\', path):
        raise ModsError(f'{where}: a patch changes a file of the disc, D:\\...: {path}')
    try:
        offset = int(offset, 0)
    except ValueError:
        raise ModsError(f'{where}: offset {offset!r} is not a number') from None
    if offset < 0:
        raise ModsError(f'{where}: negative offset')
    original = parse_bytes(original, where)
    new = parse_bytes(new, where)
    if len(original) != len(new):
        raise ModsError(f'{where}: original and new bytes differ in length')
    if len(original) > MAX_BYTES:
        raise ModsError(f'{where}: more than {MAX_BYTES} bytes in one patch')
    return {'file': path, 'offset': offset, 'original': original, 'new': new}


def parse(text):
    """The mods, in the file's order: dicts with id, name, text, credit, kind,
    saves (bool) and patches."""
    mods, mod = [], None
    for number, line in enumerate(text.splitlines(), 1):
        where = f'mods.ini line {number}'
        line = line.strip()
        if not line or line[0] in ';#':
            continue
        if line.startswith('['):
            if not line.endswith(']'):
                raise ModsError(f'{where}: a section is [id]')
            ident = line[1:-1].strip()
            if not ID.match(ident):
                raise ModsError(f'{where}: an id is letters, digits and _: {ident!r}')
            if any(m['id'].lower() == ident.lower() for m in mods):
                raise ModsError(f'{where}: {ident} twice')
            mod = {'id': ident, 'patches': [], 'line': number}
            mods.append(mod)
            continue
        if mod is None:
            raise ModsError(f'{where}: a key before the first [id]')
        key, eq, value = line.partition('=')
        key, value = key.strip(), value.strip()
        if not eq or key not in KEYS:
            raise ModsError(f'{where}: expected one of {", ".join(sorted(KEYS))} = ...')
        if '\t' in value:
            raise ModsError(f'{where}: no tabs in a value')
        if key == 'patch':
            mod['patches'].append(parse_patch(value, where))
        elif key in mod:
            raise ModsError(f'{where}: {key} twice in [{mod["id"]}]')
        else:
            mod[key] = value
    for mod in mods:
        where = f'mods.ini [{mod["id"]}]'
        for key in ('name', 'text', 'credit', 'kind'):
            if not mod.get(key):
                raise ModsError(f'{where}: no {key}')
        if mod['kind'] not in ('code', 'data'):
            raise ModsError(f'{where}: kind is code or data')
        if mod['kind'] == 'data' and not mod['patches']:
            raise ModsError(f'{where}: a data mod needs a patch line')
        if mod['kind'] == 'code' and mod['patches']:
            raise ModsError(f'{where}: a code mod has no patch lines')
        saves = mod.get('saves', 'no')
        if saves not in ('yes', 'no'):
            raise ModsError(f'{where}: saves is yes or no')
        mod['saves'] = saves == 'yes'
        default = mod.get('default', 'off')
        if default not in ('on', 'off'):
            raise ModsError(f'{where}: default is on or off')
        mod['default'] = default == 'on'
        del mod['line']
    return mods


def c_string(text):
    out = []
    for ch in text:
        if ch in '\\"':
            out.append('\\' + ch)
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:                                   # UTF-8, byte by byte
            out.extend(f'\\{b:03o}' for b in ch.encode('utf-8'))
    return '"' + ''.join(out) + '"'


def c_bytes(data):
    return ', '.join(f'0x{b:02X}' for b in data)


def to_c(mods):
    lines = ['/* Generated by common/tools/mods.py from config/mods.ini: do not edit. */',
             '#include "xr_mods.h"', '']
    for i, mod in enumerate(mods):
        for j, p in enumerate(mod['patches']):
            lines.append(f'static const unsigned char m{i}p{j}o[] = {{ {c_bytes(p["original"])} }};')
            lines.append(f'static const unsigned char m{i}p{j}n[] = {{ {c_bytes(p["new"])} }};')
        if mod['patches']:
            lines.append(f'static const XrModPatch m{i}p[] = {{')
            for j, p in enumerate(mod['patches']):
                lines.append(f'    {{ {c_string(p["file"])}, 0x{p["offset"]:X}ull, '
                             f'{len(p["original"])}, m{i}p{j}o, m{i}p{j}n }},')
            lines.append('};')
    lines.append('')
    if mods:
        lines.append('const XrMod xr_mod_table[] = {')
        for i, mod in enumerate(mods):
            patches = f'm{i}p, {len(mod["patches"])}' if mod['patches'] else '0, 0'
            lines.append(f'    {{ {c_string(mod["id"])}, {c_string(mod["name"])},')
            lines.append(f'      {c_string(mod["text"])},')
            lines.append(f'      {c_string(mod["credit"])}, {int(mod["kind"] == "code")}, '
                         f'{int(mod["saves"])}, {int(mod["default"])}, {patches} }},')
        lines.append('};')
    else:
        lines.append('const XrMod xr_mod_table[1] = { { 0 } };')
    lines.append(f'const int xr_mod_count = {len(mods)};')
    return '\n'.join(lines) + '\n'


def main(argv):
    if len(argv) != 3:
        print(__doc__.split('\n\n')[1], file=sys.stderr)
        return 2
    source, out = argv[1], argv[2]
    try:
        text = ''
        if os.path.exists(source):
            with open(source, encoding='utf-8') as f:
                text = f.read()
        code = to_c(parse(text))
    except ModsError as e:
        print(f'{source}: {e}', file=sys.stderr)
        return 1
    try:
        with open(out, encoding='utf-8', newline='') as f:
            old = f.read()
    except OSError:
        old = None
    if old != code:
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(code)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
