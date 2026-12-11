"""find_session.py over a scratch home: which of the desktop app's sessions a title names, in what
order, and which of a session's ids hold recorded edits."""
import json, os, pathlib, subprocess, sys, tempfile, unittest

script = pathlib.Path(__file__).resolve().parents[1] / 'find_session.py'


class TitledSessions(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.scratch.name)
        self.addCleanup(self.scratch.cleanup)

    def session(self, local, title, current, prior=(), last=0, archived=False, edited=()):
        folder = self.home / 'Library/Application Support/Claude/claude-code-sessions/account/org'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'local_{local}.json').write_text(json.dumps({
            'sessionId': f'local_{local}', 'title': title, 'cliSessionId': current,
            'priorCliSessionIds': list(prior), 'lastActivityAt': last, 'isArchived': archived}))
        for each in edited:
            record = self.home / '.redpen/code' / each
            record.mkdir(parents=True)
            (record / 'edited').write_text('')

    def find(self, *words, host=''):
        ran = subprocess.run([sys.executable, str(script), *words], capture_output=True, text=True,
                             env={**os.environ, 'HOME': str(self.home), 'CLAUDE_CODE_HOST_SESSION_ID': host})
        return ran.returncode, (ran.stdout + ran.stderr).splitlines()

    def test_an_alias_finds_its_session_alone_and_holds_across_a_clear(self):
        self.session('a', 'CA import of the seed', 'id-a', last=1000)
        self.session('b', 'ca-import', 'id-b', last=2000)
        self.assertEqual(self.find('--alias', '@CA-Import', host='local_a')[0], 0)
        self.session('a', 'CA import of the seed', 'id-a2', prior=['id-a'], last=3000)
        code, lines = self.find('@ca-import')
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["'CA import of the seed' local_a last " + lines[0].split(' last ')[1],
                                 '  id-a2', '  id-a'])
        self.assertTrue(lines[0].endswith(' alias ca-import'))

    def test_an_alias_of_another_session_is_taken_only_with_force(self):
        self.session('a', 'One', 'id-a')
        self.session('b', 'Two', 'id-b')
        self.find('--alias', 'x', host='local_a')
        code, lines = self.find('--alias', 'x', host='local_b')
        self.assertEqual((code, lines), (1, ["'x' is 'One' local_a: --force to take it"]))
        self.assertEqual(self.find('--alias', 'x', '--force', host='local_b')[0], 0)
        self.assertIn(' local_b ', self.find('x')[1][0])

    def test_the_list_marks_archived_and_gone_sessions_and_an_alias_is_removed(self):
        self.session('a', 'One', 'id-a', archived=True)
        self.session('b', 'Two', 'id-b')
        for name, host in (('one', 'local_a'), ('two', 'local_b'), ('zed', 'local_z')):
            self.find('--alias', name, host=host)
        _, lines = self.find('--aliases')
        self.assertTrue(lines[0].startswith("one  'One'  last ") and lines[0].endswith('  archived'))
        self.assertTrue(lines[1].startswith("two  'Two'  last ") and not lines[1].endswith('archived'))
        self.assertEqual(lines[2], 'zed  local_z  gone')
        self.assertEqual(self.find('--unalias', 'zed'), (0, ["'zed' removed"]))
        self.assertEqual(self.find('--unalias', 'zed'), (1, ["no alias 'zed'"]))

    def test_an_alias_needs_a_desktop_session_and_a_plain_name(self):
        self.assertEqual(self.find('--alias', 'x')[0], 1)
        code, lines = self.find('--alias', 'two words', host='local_a')
        self.assertEqual(code, 1)
        self.assertIn('an alias is letters', lines[0])

    def test_a_whole_title_comes_before_a_part_and_an_open_session_before_an_archived_one(self):
        self.session('a', 'Design review notes', 'id-a', last=3000)
        self.session('b', 'Design', 'id-b', last=1000, archived=True)
        self.session('c', 'design', 'id-c', last=2000)
        code, lines = self.find('@Design')
        self.assertEqual(code, 0)
        self.assertIn(' local_c ', lines[0])
        self.assertEqual([line.strip() for line in lines if line.startswith('  ')], ['id-c', 'id-b', 'id-a'])

    def test_the_ids_before_a_clear_follow_the_current_one_marked_where_edits_were_kept(self):
        self.session('a', 'Bugs', 'new', prior=['oldest', 'older'], edited=['older'])
        _, lines = self.find('bugs')
        self.assertEqual(lines[1:], ['  new', '  older redpen', '  oldest'])

    def test_a_session_is_found_by_its_app_id_and_by_an_id_before_a_clear(self):
        self.session('a', 'Bugs', 'new', prior=['old'])
        self.session('b', 'Other', 'other')
        for query in ('local_a', 'old'):
            _, lines = self.find(query)
            self.assertEqual(len([line for line in lines if line.startswith("'")]), 1, query)
            self.assertIn('local_a', lines[0])

    def test_no_match_says_so_and_fails(self):
        self.session('a', 'Bugs', 'new')
        code, lines = self.find('@"no such title"')
        self.assertEqual((code, lines), (1, ["no session matches 'no such title'"]))

    def test_more_than_five_matches_ask_for_more_of_the_title(self):
        for n in range(7):
            self.session(str(n), f'Router {n}', f'id-{n}', last=n)
        _, lines = self.find('router')
        self.assertEqual(lines[-1], '… and 2 more: give more of the title')
        self.assertEqual(len([line for line in lines if line.startswith("'")]), 5)


if __name__ == '__main__':
    unittest.main()
