"""tools/setup/build.py, which builds a release on the player's PC."""
import importlib.util
import os
import struct
import types


SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'setup', 'build.py')
spec = importlib.util.spec_from_file_location('setup_build', SCRIPT)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def test_only_an_older_versions_files_go(tmp_path):
    for name in ('game/a.c', 'game/old.c', 'game/__pycache__/a.pyc'):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('x')
    build.remove_old_sources(str(tmp_path))         # no list: nothing is removed
    assert (tmp_path / 'game' / 'old.c').exists()
    (tmp_path / 'FILES').write_text('game/a.c\nFILES\n')
    build.remove_old_sources(str(tmp_path))
    left = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*') if p.is_file()}
    assert left == {'FILES', 'game/a.c', 'game/__pycache__/a.pyc'}


def test_a_failed_configure_starts_afresh(tmp_path, monkeypatch):
    (tmp_path / 'VERSION').write_text('1')
    args = types.SimpleNamespace(work=str(tmp_path / 'build'), game=str(tmp_path / 'source' / 'game'),
                                 root=str(tmp_path), toolkit='t', version=str(tmp_path / 'VERSION'))
    cache = tmp_path / 'build' / 'cmake' / 'CMakeCache.txt'
    seen, works = [], False

    def run(what, cmd, log, cwd=None):
        if what == 'configuring':
            seen.append(cache.exists())
            cache.write_text('')
            if not works:
                build.fail('no')

    monkeypatch.setattr(build, 'run', run)
    monkeypatch.setattr(build, 'compile_jobs', lambda: 1)
    for works in (False, True, True):
        try:
            build.compile_game(args, {'id': 'ag'}, str(tmp_path))
        except SystemExit:
            pass
    assert seen == [False, False, True]


def test_how_far_a_compile_is(tmp_path):
    log = tmp_path / 'compile.log'
    log.write_text('')
    assert build.compiled(str(log)) == 0
    log.write_text('[1/40] a\n[10/40] b [39/40]\nwarning: x\n')
    assert build.compiled(str(log)) == 0.25


def test_steam_gets_the_largest_picture_of_the_games_icon(tmp_path):
    pictures = [b'small', b'the large one']
    ico, at = struct.pack('<HHH', 0, 1, len(pictures)), 6 + 16 * len(pictures)
    for data in pictures:
        ico += struct.pack('<4B2H2I', 0, 0, 0, 0, 1, 32, len(data), at)
        at += len(data)
    (tmp_path / 'config').mkdir()
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'config' / 'icon.ico').write_bytes(ico + b''.join(pictures))
    build.steam_icon(types.SimpleNamespace(game=str(tmp_path), root=str(tmp_path)), '')
    assert (tmp_path / 'bin' / 'icon.png').read_bytes() == pictures[-1]
