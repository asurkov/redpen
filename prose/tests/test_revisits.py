"""Where a revisit the page sends goes: to the command waiting for the review's revisits; else to the
session that ran the review (its owner), marked for its Claude Code mod, and the page told when it gets
there; else, with no owner, the page copies it for the user to paste.

Run them all: python3 -m unittest discover -s ~/.claude/skills/redpen/prose/tests
"""
import atexit, json, os, pathlib, shutil, sys, tempfile, time, unittest
from unittest import mock

home = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix='docdiff-revisits-')))
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ.setdefault('DOCDIFF_HOME', str(home / '.docdiff'))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import docdiff  # noqa: E402  (after DOCDIFF_HOME: it reads it once)


class Revisits(unittest.TestCase):
    def setUp(self):
        # The sessions' records, where an owner's mod and marks are, under a scratch home.
        patched = mock.patch.dict(os.environ, {'HOME': str(home)})
        patched.start()
        self.addCleanup(patched.stop)
        self.out = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='review-'))
        self.channel = docdiff.shared('channel')

    def run_by(self, owner):
        (self.out / '.run.json').write_text(json.dumps({'name': 'notes', 'owner': owner}))

    def test_one_with_an_owner_waits_for_it_marked_for_its_mod(self):
        self.run_by('a-session')
        got = docdiff.revisited(self.out, {'file': 'a.md', 'prompt': 'Shorter?'})
        self.assertEqual(got, {'watched': False, 'delivery': 'message'})
        self.assertEqual([ask['prompt'] for ask in self.channel.waiting(self.out / 'revisit.jsonl')], ['Shorter?'])
        mark = home / '.redpen/code/a-session/review/unwatched-comment'
        self.assertTrue(mark.exists())
        # Its mod runs and is idle: the next one goes at once.
        (mark.parent / 'mod-watcher').write_text('idle')
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'And?'})['delivery'], 'now')

    def test_one_a_command_waits_for_is_its_and_marks_nothing(self):
        self.run_by('b-session')
        self.channel.beat(self.out / 'revisit.jsonl')
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'Shorter?'}), {'watched': True, 'delivery': None})
        self.assertFalse((home / '.redpen/code/b-session').exists())

    def test_a_reply_request_in_a_shared_store_names_its_owner_who_looks_there(self):
        self.run_by('c-session')
        store = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='replies-'))
        got = docdiff.revisited(self.out, {'remote': 'Google Docs:1', 'prompt': 'Draft it'}, store / 'revisit.jsonl')
        self.assertEqual(got, {'watched': False, 'delivery': 'message'})
        self.assertEqual([ask['owner'] for ask in self.channel.waiting(store / 'revisit.jsonl')], ['c-session'])
        self.assertEqual(self.channel.noted_logs('c-session'), [store / 'revisit.jsonl'])
        self.assertTrue((home / '.redpen/code/c-session/review/unwatched-comment').exists())
        # The review's own revisits name nobody: they are all its owner's.
        docdiff.revisited(self.out, {'prompt': 'Shorter?'})
        self.assertNotIn('owner', self.channel.waiting(self.out / 'revisit.jsonl')[0])

    def test_one_with_no_owner_goes_by_the_clipboard(self):
        self.run_by(None)
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'Shorter?'}), {'watched': False, 'delivery': None})
        handed = self.channel.records(self.out / 'handed.jsonl')
        self.assertEqual([line['by'] for line in handed], ['clipboard'])


if __name__ == '__main__':
    unittest.main()
