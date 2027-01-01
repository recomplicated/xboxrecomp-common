"""tools/release.py: a release comes only from tags that belong together."""
import io
import json
import os
import subprocess
import sys
import time
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools'))
import release


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'c')
    return git(repo, 'rev-parse', 'HEAD')


@pytest.fixture
def game(tmp_path, monkeypatch):
    for v in ('GIT_AUTHOR', 'GIT_COMMITTER'):
        monkeypatch.setenv(v + '_NAME', 't')
        monkeypatch.setenv(v + '_EMAIL', 't@t')
    toolkit, game = tmp_path / 'toolkit', tmp_path / 'game'
    for repo, url in ((toolkit, 'o/xboxrecomp'), (game, 'o/pun'), (game / 'common', 'o/xboxrecomp-common')):
        repo.mkdir()
        git(repo, 'init', '-q')
        git(repo, 'remote', 'add', 'origin', f'https://github.com/{url}.git')
    pin = commit(toolkit, {'t.c': 'toolkit\n'})
    commit(game / 'common', {'tools/setup/setup.c': 'setup\n',
                             'tools/setup/tools.json': '{}\n', 'tools/setup/third-party.txt': '# none\n',
                             'tools/setup/setup-linux.sh': '#!/bin/bash\n',
                             'tools/setup/README.txt': '{name} {version} {id}\n'})
    commit(game, {'TOOLKIT_COMMIT': pin + '\n', '.gitignore': 'dist/\nsaves/\n',
                  'config/setup.json': json.dumps({'name': 'A Game', 'id': 'ag', 'title': 'A Game', 'release': 'agame'})})
    monkeypatch.setenv('XBOXRECOMP_DIR', str(toolkit))
    # The compiler is a 170 MB download: the tagged setup.c stands for the exe.
    monkeypatch.setattr(release, 'build_program', lambda files, about, cache: b'exe of ' + files['source/game/common/tools/setup/setup.c'])
    monkeypatch.setattr(release, 'build_programs', lambda files: {})        # needs cargo and the toolkit
    monkeypatch.setattr(release, 'build_tools', lambda tools_json, cache: {})
    return game


def names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_zip_holds_the_tagged_files_only(game):
    r = release.Release(str(game), '0.1')
    release.make_tags(r)
    (game / 'saves').mkdir()
    (game / 'saves' / 'mine').write_text('x')
    (game / 'TOOLKIT_COMMIT').write_text('changed since\n')
    [(name, data)] = release.make_zip(r)[1].items()
    files = names(data)
    assert name == 'agame-0.1-windows-x64.zip'
    assert set(files) == {
        'A Game.exe', 'README.txt', 'VERSION', 'source/xboxrecomp/t.c',
        'source/game/.gitignore', 'source/game/TOOLKIT_COMMIT', 'source/game/config/setup.json',
        'source/game/common/tools/setup/setup.c',
        'source/game/common/tools/setup/tools.json', 'source/game/common/tools/setup/README.txt',
        'source/game/common/tools/setup/third-party.txt',
        'source/game/common/tools/setup/setup-linux.sh', 'setup-linux.sh', 'source/FILES'}
    assert files['A Game.exe'] == b'exe of setup\n'
    assert files['README.txt'] == b'A Game 0.1 ag\r\n'
    assert b'changed' not in files['source/game/TOOLKIT_COMMIT']
    assert release.make_zip(r)[1] == {name: data}
    with zipfile.ZipFile(io.BytesIO(data)) as z:      # in the past in every time zone
        assert all(i.date_time < time.gmtime(time.time() - 12 * 3600)[:6] for i in z.infolist())


def test_tag_refuses_uncommitted_changes_and_an_existing_tag(game):
    r = release.Release(str(game), '0.1')
    (game / 'common' / 'new').write_text('x')
    with pytest.raises(SystemExit, match='uncommitted'):
        release.make_tags(r)
    (game / 'common' / 'new').unlink()
    release.make_tags(r)
    with pytest.raises(SystemExit, match='already has tag'):
        release.make_tags(r)


def test_build_refuses_missing_and_mismatched_tags(game):
    r = release.Release(str(game), '0.1')
    with pytest.raises(SystemExit, match='has no tag'):
        release.make_zip(r)
    release.make_tags(r)
    commit(game / 'common', {'later': 'x'})
    git(game / 'common', 'tag', '-f', 'pun-v0.1')
    with pytest.raises(SystemExit, match="game's tag needs"):
        release.make_zip(r)


def test_the_tools_are_trimmed(tmp_path):
    tools = json.dumps({'tools': [{'name': 'llvm-mingw', 'sha256': 'a' * 64}, {'name': 'ninja', 'sha256': 'b' * 64}]})
    for name in ('llvm-mingw-aaaaaaaaaaaa/bin/clang-23.exe', 'llvm-mingw-aaaaaaaaaaaa/bin/clang-tidy.exe',
                 'llvm-mingw-aaaaaaaaaaaa/bin/mingw32-common.cfg',
                 'llvm-mingw-aaaaaaaaaaaa/include/sys/types.h', 'llvm-mingw-aaaaaaaaaaaa/include/unknwn.idl',
                 'llvm-mingw-aaaaaaaaaaaa/lib/clang/23/include/immintrin.h',
                 'llvm-mingw-aaaaaaaaaaaa/lib/clang/23/include/arm_neon.h',
                 'llvm-mingw-aaaaaaaaaaaa/aarch64-w64-mingw32/lib/libm.a',
                 'llvm-mingw-aaaaaaaaaaaa/x86_64-w64-mingw32/lib/libm.a',
                 'llvm-mingw-aaaaaaaaaaaa/python/lib/python3.14/json/decoder.py',
                 'llvm-mingw-aaaaaaaaaaaa/python/lib/python3.14/test/a.py',
                 'llvm-mingw-aaaaaaaaaaaa/python/lib/python3.14/__pycache__/os.pyc', 'ninja-bbbbbbbbbbbb/ninja.exe'):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(name)
    files = release.build_tools(tools, str(tmp_path))
    llvm = 'source/tools/llvm-mingw/'
    assert set(files) == {
        llvm + 'bin/clang-23.exe', llvm + 'bin/mingw32-common.cfg', llvm + 'include/sys/types.h', llvm + 'lib/clang/23/include/immintrin.h',
        llvm + 'x86_64-w64-mingw32/lib/libm.a', llvm + 'python/lib/python3.14/json/decoder.py',
        'source/tools/ninja/ninja.exe'}


def test_third_party_file_must_match_its_hash(tmp_path):
    blob = 'ce013625030ba8dba906f756967f9e9ca394464a'      # "hello\n"
    (tmp_path / blob).write_bytes(b'hello\n')
    listing = f'lib o/lib c0ffee   # v1\n{blob} a/b.h\n'
    assert release.third_party(listing, str(tmp_path)) == {'lib/a/b.h': b'hello\n'}
    (tmp_path / blob).write_bytes(b'other\n')
    with pytest.raises(SystemExit, match='not the expected file'):
        release.third_party(listing, str(tmp_path))


SETTINGS = ('setting\tscale\t-\t3\tfirst\tInternal resolution\tSharper.\\nSlower.\t1=1x\t3=3x\n'
            'setting\tvsync\t-\ton\t-\tVsync\tNo tearing.\toff=Off\ton=On\n')
ABOUT = {'name': 'A Game (Xbox, USA)', 'id': 'ag', 'release': 'agame', 'title': 'A Game', 'title_id': '4541005b',
         'disk_gb': 5}


def test_launcher_file():
    m = json.loads(json.dumps(release.launcher_file(ABOUT, 'o/pun', SETTINGS)))
    assert m['name'] == 'A Game' and m['repo'] == 'o/pun'
    # The copy is one argument: a launcher leaves it out to build again without the disc.
    assert m['prepare']['args'] == ['--prepare', '--game={input:game}'] and m['prepare']['keeps_copy']
    assert m['prepare']['program'] == m['start']['program']        # one program does both
    assert m['start'] == {'program': ['A Game.exe'], 'args': ['--play'], 'opens': 'game'}
    assert m['config'][0]['new'] == {'video/scale': '3'}
    scale = m['settings'][0]
    assert scale['help'] == 'Sharper.\nSlower.'
    assert scale['choices'][1] == {'label': '3x', 'set': {'video/scale': '3'}}
    assert m['settings'][1]['defaults'] == {'video/vsync': 'on'}
    assert '{install}/saves/UDATA/4541005b' in m['saves']


def test_transparency_antialiasing_is_gray_without_antialiasing():
    text = ('setting\tantialiasing\t-\toff\t-\tAntialiasing\tEdges.\toff=Off\tmsaa2=MSAA 2x\n'
            'setting\talpha_test_aa\t-\tsharp\t-\tTransparency\tLeaves.\tpixel=Off\tsharp=Sharp\n')
    aa, leaves = release.launcher_settings(text, None)[0][:2]
    on = 'video/antialiasing_on'
    assert [c['set'][on] for c in aa['choices']] == ['off', 'on'] and aa['defaults'][on] == 'off'
    assert leaves['when'] == {on: 'on'} and 'when' not in aa


def test_a_game_with_a_title_id_gets_its_launcher_file(game, monkeypatch):
    monkeypatch.setattr(release, 'settings_of', lambda game, about: SETTINGS)
    commit(game, {'config/setup.json': json.dumps(ABOUT)})
    with pytest.raises(SystemExit, match='release.py settings'):
        release.make_tags(release.Release(str(game), '0.1'))
    commit(game, {'config/settings.txt': SETTINGS})
    r = release.Release(str(game), '0.2')
    release.make_tags(r)
    files = names(release.make_zip(r)[1]['agame-0.2-windows-x64.zip'])
    assert json.loads(files['recomplauncher.json'])['format'] == 1
    # The list build.py keeps source/ by names every file there, and itself.
    assert set(files['source/FILES'].decode().split('\n')) - {''} == {
        n[len('source/'):] for n in files if n.startswith('source/')}


def test_versions_that_had_a_setup_exe_get_a_zip_with_one(game):
    commit(game, {'config/setup.json': json.dumps({'name': 'A Game', 'id': 'ag', 'title': 'A Game',
                                                   'release': 'agame', 'setup_exe': True})})
    r = release.Release(str(game), '0.1')
    release.make_tags(r)
    zips = release.make_zip(r)[1]
    assert list(zips) == ['agame-0.1-windows-x64.zip', 'agame-0.1.zip']
    new, old = (names(data) for data in zips.values())
    assert old.pop('setup.exe') == new['A Game.exe']
    assert old == new


def test_a_title_must_name_a_file(game):
    commit(game, {'config/setup.json': json.dumps({'name': 'A', 'id': 'ag', 'title': 'A: Game', 'release': 'a'})})
    r = release.Release(str(game), '0.1')
    release.make_tags(r)
    with pytest.raises(SystemExit, match='no title'):
        release.make_zip(r)


MODS = ('[detail]\nname = Detail\ntext = More of it.\ncredit = Someone.\nkind = code\n'
        'value = distance float 1 3 1 10 | Distance | From the next race.\n'
        'value = small float 0 0.5 0 1 | Small | At once.\n'
        'value = count int 1 2 1 9 | Count | At once.\n'
        '[wide]\nname = Wide\ntext = Wider.\ncredit = Someone.\nkind = code\ndefault = on\nsaves = yes\n')


def test_mods_are_settings():
    m = release.launcher_file(ABOUT, 'o/pun', SETTINGS, MODS)
    detail, distance, small, count, wide = [s for s in m['settings'] if s['group'] == 'Mods']
    assert [c['set'] for c in detail['choices']] == [{'mods/detail': 'off'}, {'mods/detail': 'on'}]
    assert detail['defaults'] == {'mods/detail': 'off'} and wide['defaults'] == {'mods/wide': 'on'}
    assert 'saved' in wide['help'] and 'saved' not in detail['help']
    assert detail['help'] == 'More of it.'
    assert distance['slider'] == {'key': 'mods/detail.distance', 'min': 1, 'max': 10, 'step': 0.5}
    assert distance['defaults'] == {'mods/detail.distance': '3'} and distance['when'] == {'mods/detail': 'on'}
    assert small['slider']['step'] == 0.1 and count['slider']['step'] == 1
    ids = [s['id'] for s in m['settings']]
    assert len(set(ids)) == len(ids)
    assert 'Mods' not in {s['group'] for s in release.launcher_file(ABOUT, 'o/pun', SETTINGS)['settings']}


def test_upscaled_textures_are_a_choice():
    m = release.launcher_file({**ABOUT, 'textures': {'mb': 2000, 'time': 'about 1 minute'}}, 'o/pun', SETTINGS)
    [option] = m['prepare']['options']
    assert option['args'] == ['--textures'] and option['default'] is False
    assert '2.0 GB' in option['note'] and 'about 1 minute' in option['note']
    [row] = [s for s in m['settings'] if s['id'] == 'texture_upscale']
    assert row['defaults'] == {'video/texture_upscale': 'off'}
    without = release.launcher_file(ABOUT, 'o/pun', SETTINGS)
    assert 'options' not in without['prepare']
    assert not [s for s in without['settings'] if s['id'] == 'texture_upscale']
