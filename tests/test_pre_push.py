"""The pre-push hook, run against commits in a scratch repository.

Run from the repository root: python -m unittest discover -s tests
"""
import os
import shutil
import subprocess
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'pre-push-check.sh')
ZERO = '0' * 40


@unittest.skipUnless(shutil.which('git') and shutil.which('sh'), 'needs git and sh')
class PrePushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git('init', '-q')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'core.autocrlf', 'false')
        self.base = self.commit({'README.md': 'hello\n'})

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', self.repo, *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, files):
        for path, content in files.items():
            full = os.path.join(self.repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'wb') as f:
                f.write(content.encode() if isinstance(content, str) else content)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'test')
        return self.git('rev-parse', 'HEAD')

    def push(self, local, remote):
        """Run the hook as git would for pushing local over remote; (exit code, stderr)."""
        return self.run_hook(f'refs/heads/main {local} refs/heads/main {remote}\n')

    def run_hook(self, stdin, env=None):
        # Bytes, so Windows does not turn the newline into CRLF.
        r = subprocess.run(['sh', HOOK], cwd=self.repo, input=stdin.encode(), capture_output=True, env=env)
        return r.returncode, r.stderr.decode()

    def test_code_passes(self):
        head = self.commit({'src/main.c': 'int main(void) { return 0; }\n'})
        self.assertEqual(self.push(head, self.base), (0, ''))

    def test_new_branch_checks_every_commit(self):
        self.commit({'src/gen/recomp_0000.c': 'generated\n'})
        head = self.commit({'src/ok.c': 'ok\n'})
        code, err = self.push(head, ZERO)
        self.assertEqual(code, 1)
        self.assertIn('src/gen/recomp_0000.c (blocked path or type)', err)

    def test_blocked_types_and_folders(self):
        for path in ('default.xbe', 'disc.iso', 'runs/r1/f.bmp', 'saves/sc1/a.img', 'game/x.txt',
                     'maps/level.lin'):
            with self.subTest(path=path):
                head = self.commit({path: 'x\n'})
                code, err = self.push(head, self.base)
                self.assertEqual(code, 1)
                self.assertIn(f'{path} (blocked path or type)', err)
                self.assertIn('refused', err)
                self.git('reset', '-q', '--hard', self.base)

    def test_game_folder_below_the_root_is_code(self):
        head = self.commit({'src/game/logic.c': 'code\n'})
        self.assertEqual(self.push(head, self.base)[0], 0)

    def test_large_file(self):
        head = self.commit({'data/big.txt': b'x' * (1024 * 1024 + 1)})
        code, err = self.push(head, self.base)
        self.assertEqual(code, 1)
        self.assertIn('over 1 MB', err)

    def test_allow_list_lifts_the_size_limit_for_its_paths_only(self):
        big = b'x' * (1024 * 1024 + 1)
        head = self.commit({'src/shaders.h': big, 'src/other.h': big, 'runs/big.bmp': big})
        with open(os.path.join(self.repo, '.git', 'pre-push-allow'), 'wb') as f:
            f.write(b'src/shaders.h\nruns/big.bmp\n')
        code, err = self.push(head, self.base)
        self.assertEqual(code, 1)
        self.assertIn('src/shaders.h (1048577 bytes) is over 1 MB, allowed', err)
        self.assertNotIn('adds src/shaders.h', err)
        self.assertIn('adds src/other.h (1048577 bytes, over 1 MB)', err)
        self.assertIn('adds runs/big.bmp (blocked path or type)', err)
        self.git('reset', '-q', '--hard', self.base)
        head = self.commit({'src/shaders.h': big})
        self.assertEqual(self.push(head, self.base)[0], 0)

    def test_branch_delete_and_bypass(self):
        self.assertEqual(self.push(ZERO, self.base)[0], 0)
        head = self.commit({'default.xbe': 'x'})
        env = dict(os.environ, SKIP_GAME_DATA_CHECK='1')
        self.assertEqual(self.run_hook(f'refs/heads/main {head} refs/heads/main {self.base}\n', env)[0], 0)

    def test_unknown_remote_commit_refuses(self):
        head = self.commit({'src/ok.c': 'ok\n'})
        code, err = self.push(head, 'f' * 40)
        self.assertEqual(code, 1)
        self.assertIn('cannot list the commits', err)


if __name__ == '__main__':
    unittest.main()
