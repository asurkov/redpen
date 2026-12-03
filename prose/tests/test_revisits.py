"""Where a revisit the page sends goes: to the command waiting for the review's revisits; else to the
session that ran the review (its owner), marked for its Claude Code mod, and the page told when it gets
there; else, with no owner, the page copies it for the user to paste.

Run them all: python3 -m unittest discover -s ~/.claude/skills/redpen/prose/tests
"""
import atexit, json, os, pathlib, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

here = pathlib.Path(__file__).resolve().parent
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

    def test_a_store_another_sessions_command_waits_on_does_not_watch_a_request_not_its(self):
        # A session's review.py --wait takes the store's requests that name it alone, and says so.
        store = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='replies-'))
        log, reply = store / 'revisit.jsonl', {'remote': 'Google Docs:1', 'prompt': 'Draft it'}
        self.channel.beat(log, 'other-session')
        self.run_by(None)
        self.assertEqual(docdiff.revisited(self.out, reply, log), {'watched': False, 'delivery': None})
        self.assertEqual([line['by'] for line in self.channel.records(store / 'handed.jsonl')], ['clipboard'])
        self.run_by('d-session')
        self.assertEqual(docdiff.revisited(self.out, reply, log), {'watched': False, 'delivery': 'message'})
        # The owner's own waiting command takes it, and so does one that takes them all (channel.py --wait).
        self.channel.beat(log, 'd-session')
        self.assertEqual(docdiff.revisited(self.out, reply, log), {'watched': True, 'delivery': None})
        (store / 'watcher-d-session').unlink()
        self.channel.beat(log)
        self.assertEqual(docdiff.revisited(self.out, reply, log), {'watched': True, 'delivery': None})

    def test_a_review_with_no_owner_becomes_the_session_s_that_waits_on_it(self):
        # Run outside a session, or before reviews kept their owner; then a session's channel.py --wait.
        self.run_by(None)
        log = self.out / 'revisit.jsonl'
        self.channel.append(log, {'prompt': 'Shorter?'})
        waited = subprocess.run([sys.executable, '-I', str(here.parent.parent / 'base/channel.py'), '--wait', str(log)],
                                env={**os.environ, 'CLAUDE_CODE_SESSION_ID': 'e-session', 'CODEX_THREAD_ID': ''},
                                capture_output=True, text=True, timeout=30)
        self.assertIn('Shorter?', waited.stdout)
        self.assertEqual(json.loads((self.out / '.run.json').read_text())['owner'], 'e-session')
        # Its command ended, the next revisit goes to it all the same, not by the clipboard.
        (self.out / 'watcher').unlink()
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'And?'}), {'watched': False, 'delivery': 'message'})
        # An owner stays: the session that ran the review last, or that waited on it first.
        self.assertFalse(self.channel.claim(log, 'f-session'))
        self.assertEqual(json.loads((self.out / '.run.json').read_text())['owner'], 'e-session')
        # A store every page shares is no review: nobody's.
        store = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='replies-'))
        self.assertFalse(self.channel.claim(store / 'revisit.jsonl', 'f-session'))
        self.assertFalse((store / '.run.json').exists())

    def test_a_review_whose_owner_closed_becomes_the_session_s_that_waits_on_it(self):
        self.run_by('h-session')
        watcher = home / '.redpen/code/h-session/review/mod-watcher'
        watcher.parent.mkdir(parents=True)
        watcher.write_text('idle')
        log = self.out / 'revisit.jsonl'
        # Its mod beats: it stays the owner, though another session waits on the review.
        self.assertFalse(self.channel.claim(log, 'i-session'))
        # Closed, its mod stopped long ago: the waiting session takes the review over.
        os.utime(watcher, (time.time() - 120,) * 2)
        self.assertTrue(self.channel.claim(log, 'i-session'))
        self.assertEqual(json.loads((self.out / '.run.json').read_text())['owner'], 'i-session')
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'Shorter?'}), {'watched': False, 'delivery': 'message'})

    def test_one_whose_owner_closed_goes_by_the_clipboard(self):
        # Its mod beat for it once and stopped long ago: the session is closed, nobody would read it there.
        self.run_by('g-session')
        watcher = home / '.redpen/code/g-session/review/mod-watcher'
        watcher.parent.mkdir(parents=True)
        watcher.write_text('idle')
        os.utime(watcher, (time.time() - 120,) * 2)
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'Shorter?'}), {'watched': False, 'delivery': None})
        self.assertEqual([line['by'] for line in self.channel.records(self.out / 'handed.jsonl')], ['clipboard'])
        self.assertFalse((watcher.parent / 'unwatched-comment').exists())
        # In a shared store too, where the request names nobody.
        store = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='replies-'))
        reply = {'remote': 'Google Docs:1', 'prompt': 'Draft it'}
        self.assertEqual(docdiff.revisited(self.out, reply, store / 'revisit.jsonl'), {'watched': False, 'delivery': None})
        self.assertNotIn('owner', self.channel.records(store / 'revisit.jsonl')[0])
        # A beat late, it is still there: the request waits for it.
        os.utime(watcher, (time.time() - 10,) * 2)
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'And?'}), {'watched': False, 'delivery': 'message'})

    def test_one_with_no_owner_goes_by_the_clipboard(self):
        self.run_by(None)
        self.assertEqual(docdiff.revisited(self.out, {'prompt': 'Shorter?'}), {'watched': False, 'delivery': None})
        handed = self.channel.records(self.out / 'handed.jsonl')
        self.assertEqual([line['by'] for line in handed], ['clipboard'])


if __name__ == '__main__':
    unittest.main()
