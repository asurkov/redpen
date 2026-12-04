"""Which runs of docdiff the code page takes: a repository's docs against a commit, none of the arguments
only docdiff's own page serves, open as the code page's git review scoped to its docs (review.py --git
--docs), the paths named its scope.

Run them all: python3 -m unittest discover -s ~/.claude/skills/redpen/prose/tests
"""
import atexit, io, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from unittest import mock

home = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix='docdiff-runs-')))
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ.setdefault('DOCDIFF_HOME', str(home / '.docdiff'))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import docdiff  # noqa: E402  (after DOCDIFF_HOME: it reads it once)


def parsed(*argv):
    """docdiff's arguments, as main() reads them."""
    with mock.patch.object(sys, 'argv', ['docdiff.py', *argv]):
        return docdiff.arguments()


class CodePage(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='repo-'))
        for name in ('docs/a.md', 'docs/b.md', 'README.md'):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text('# x\n')
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)

    def test_a_local_run_is_the_code_pages_unless_it_asks_for_docdiffs_own(self):
        self.assertTrue(docdiff.is_code_page_run(parsed('--repo', str(self.repo), '--serve')))
        self.assertTrue(docdiff.is_code_page_run(parsed('--repo', str(self.repo), '--base', 'HEAD~2', 'docs')))
        for own in (['--head', 'HEAD'], ['--docdiff-page'], ['--name', 'notes'], ['--project', 'p', '--link', 'e', 'a', 'b'],
                    ['--commit'], ['--reviewed-at', 'HEAD'], ['--pr', '12']):
            with self.subTest(own=own):
                self.assertFalse(docdiff.is_code_page_run(parsed('--repo', str(self.repo), *own)))

    def test_its_command_is_the_git_review_of_the_docs_the_paths_named_its_scope(self):
        command = docdiff.code_page_command(parsed('--repo', str(self.repo), '--base', 'main', '--port', '7999', 'docs/*.md', 'README.md'), self.repo)
        self.assertEqual(command[1:], ['-I', str(docdiff.CODE_REVIEW), '--git', str(self.repo), '--base', 'main', '--port', '7999',
                                       '--docs', '--scope', str(self.repo / 'docs/a.md'), str(self.repo / 'docs/b.md'),
                                       str(self.repo / 'README.md')])
        self.assertNotIn('--scope', docdiff.code_page_command(parsed('--repo', str(self.repo)), self.repo))

    def test_it_prints_the_code_pages_url_as_docdiffs_own_run_does(self):
        done = subprocess.CompletedProcess([], 0, stdout='http://127.0.0.1:7878/code/s/git-x-1-2/\n',
                                           stderr='The review shows 2 files: its docs.\n')
        out = io.StringIO()
        with mock.patch.object(docdiff.subprocess, 'run', return_value=done), redirect_stdout(out):
            docdiff.code_page(parsed('--repo', str(self.repo), '--serve'), self.repo)
        self.assertIn('URL: http://127.0.0.1:7878/code/s/git-x-1-2/', out.getvalue().splitlines())


if __name__ == '__main__':
    unittest.main()
