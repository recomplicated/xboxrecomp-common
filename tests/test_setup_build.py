"""tools/setup/build.py, which builds a release on the player's PC."""
import importlib.util
import os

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


def test_how_far_a_compile_is(tmp_path):
    log = tmp_path / 'compile.log'
    log.write_text('')
    assert build.compiled(str(log)) == 0
    log.write_text('[1/40] a\n[10/40] b [39/40]\nwarning: x\n')
    assert build.compiled(str(log)) == 0.25


def test_the_launchers_name():
    assert build.launcher_name({'name': 'A Game (Xbox)', 'title': 'A: Game'}) == 'A Game.exe'
    assert build.launcher_name({'name': 'A Game (Xbox)'}) == 'A Game (Xbox).exe'
