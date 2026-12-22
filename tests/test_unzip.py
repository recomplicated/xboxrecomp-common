"""tools/setup/unzip.c against zips Python makes."""
import json
import os
import random
import struct
import subprocess
import sys
import zipfile
import zlib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SETUP = os.path.join(HERE, '..', 'tools', 'setup')
sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
import build
import release

pytestmark = pytest.mark.skipif(sys.platform != 'win32', reason='a Windows program')


@pytest.fixture(scope='module')
def unzip(tmp_path_factory):
    exe = str(tmp_path_factory.mktemp('exe') / 'unzip.exe')
    tool = next(t for t in json.loads(build.tools_json())['tools'] if t['name'] == 'llvm-mingw')
    deps = os.path.join(HERE, '..', '..', '..', 'deps')     # the workspace's, as tools/build.py
    clang = os.path.join(release.tool_folder(tool, deps), 'bin', 'x86_64-w64-mingw32-clang.exe')
    if not os.path.isfile(clang):
        pytest.skip('no llvm-mingw: tools/build.py --get-tools downloads it')
    subprocess.run([clang, '-O2', '-Wall', '-Werror', '-municode', '-I', SETUP, '-o', exe,
                    os.path.join(HERE, 'unzip_main.c'), os.path.join(SETUP, 'unzip.c')], check=True)
    return lambda zip_file, to: subprocess.run([exe, str(zip_file), str(to)]).returncode == 0


def contents():
    r = random.Random(1)
    words = [r.randbytes(r.randint(1, 12)) for _ in range(300)]
    return {
        'empty': b'',
        'one': b'x',
        'zeros': bytes(1 << 20),
        'noise': r.randbytes(200_000),              # deflate stores it in blocks of 64 KB
        'words': b''.join(r.choices(words, k=60_000)),
        'skewed': bytes(min(int(r.expovariate(0.06)), 255) for _ in range(300_000)),   # codes over 10 bits
        'folder/deep/\u00e9\u4e2d.txt': b'text\n' * 1000,
        'l' * 100 + '/' + 'm' * 100 + '/' + 'n' * 100: b'a path over 260 characters',
    }


def read_all(folder):
    top = '\\\\?\\' + str(folder)
    return {os.path.relpath(os.path.join(d, n), top).replace('\\', '/'): open(os.path.join(d, n), 'rb').read()
            for d, _, names in os.walk(top) for n in names}


@pytest.mark.parametrize('method,level', [(zipfile.ZIP_STORED, None)] + [(zipfile.ZIP_DEFLATED, n) for n in (1, 6, 9)])
def test_same_files_as_python(unzip, tmp_path, method, level):
    files = contents()
    with zipfile.ZipFile(tmp_path / 'a.zip', 'w', method, compresslevel=level) as z:
        z.mkdir('nothing in it')
        for name, data in files.items():
            z.writestr(name, data)
        z.comment = b'a comment after the directory'
    assert unzip(tmp_path / 'a.zip', tmp_path / 'out')
    assert read_all(tmp_path / 'out') == files
    assert (tmp_path / 'out' / 'nothing in it').is_dir()


def with_data(path, packed, data):
    """A zip of one deflated file with these exact packed bytes."""
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('f', packed)
    raw = bytearray(path.read_bytes())
    at = raw.index(b'PK\x01\x02')
    struct.pack_into('<H', raw, at + 10, zipfile.ZIP_DEFLATED)
    struct.pack_into('<I', raw, at + 16, zlib.crc32(data))
    struct.pack_into('<I', raw, at + 24, len(data))
    path.write_bytes(raw)


def test_fixed_codes(unzip, tmp_path):
    data = b'the fixed codes, the fixed codes' * 40 + bytes(range(256))
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_FIXED)
    with_data(tmp_path / 'a.zip', c.compress(data) + c.flush(), data)
    assert unzip(tmp_path / 'a.zip', tmp_path / 'out')
    assert (tmp_path / 'out' / 'f').read_bytes() == data


def still_whole(packed, data):
    """zlib's opinion: a bit flipped after the last code changes nothing."""
    d = zlib.decompressobj(-15)
    try:
        return d.decompress(packed) == data and d.eof
    except zlib.error:
        return False


def test_damaged_data_is_refused(unzip, tmp_path):
    data = contents()['words'][:20_000]
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = c.compress(data) + c.flush()
    r = random.Random(2)
    for i in range(100):
        bad = bytearray(packed)
        if i % 2:
            bad = bad[:r.randrange(len(bad))]
        else:
            bad[r.randrange(len(bad))] ^= 1 << r.randrange(8)
        with_data(tmp_path / 'a.zip', bytes(bad), data)
        assert unzip(tmp_path / 'a.zip', tmp_path / 'out') == still_whole(bad, data), i
    (tmp_path / 'a.zip').write_bytes(b'not a zip' * 100)
    assert not unzip(tmp_path / 'a.zip', tmp_path / 'out')


@pytest.mark.parametrize('name', ['../out.txt', '/out.txt', 'C:/out.txt', 'a/../../out.txt'])
def test_never_outside_the_folder(unzip, tmp_path, name):
    with zipfile.ZipFile(tmp_path / 'a.zip', 'w') as z:
        z.writestr(name, b'x')
    assert not unzip(tmp_path / 'a.zip', tmp_path / 'out')
    assert not (tmp_path / 'out.txt').exists()
