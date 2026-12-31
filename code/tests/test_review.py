"""review.py on git reviews of scratch repositories: what the page lists, what its actions do to the
files and the journal, moves, generated files, the overview, and how a comment reaches Claude."""
import base64, contextlib, datetime, hashlib, io, json, os, pathlib, re, shutil, subprocess, threading, time, unittest
from unittest import mock

import scratch
from scratch import git, listed, repo, reviewed, write

review = scratch.review


@contextlib.contextmanager
def git_asked():
    """The git processes run meanwhile, each its arguments: those a listing runs, it runs under the records' lock."""
    asked, run = [], subprocess.run

    def noted(args, *more, **options):
        if args[0] == 'git':
            asked.append(args[1:])
        return run(args, *more, **options)

    with mock.patch.object(subprocess, 'run', noted):
        yield asked


def counts(file, view='pending'):
    count = file[view]
    return None if count is None else (count['added'], count['removed'])


class Listing(unittest.TestCase):
    def test_a_changed_a_made_and_a_deleted_file(self):
        top = repo({'a.py': 'one\ntwo\n', 'gone.py': 'x\n'})
        write(top, {'a.py': 'one\nTWO\nthree\n', 'gone.py': None, 'new.py': 'n\n'})
        files = listed(reviewed(top))
        self.assertEqual(counts(files['a.py']), (2, 1))
        self.assertTrue(files['gone.py']['isGone'])
        self.assertTrue(files['new.py']['isNew'])
        self.assertIsNone(files['a.py']['accepted'])

    def test_a_same_size_edit_is_seen(self):
        # The change time and the bytes tell it, not the size and the modification time alone.
        top = repo({'a.py': 'abc\n'})
        rv = reviewed(top)
        self.assertEqual(listed(rv), {})
        stat = os.stat(top / 'a.py')
        write(top, {'a.py': 'xyz\n'})
        os.utime(top / 'a.py', ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(counts(listed(reviewed(top))['a.py']), (1, 1))


class Actions(unittest.TestCase):
    def test_accept_a_change_reject_the_rest_and_undo(self):
        top = repo({'a.py': 'l1\nl2\nl3\nl4\nl5\n'})
        write(top, {'a.py': 'L1\nl2\nl3\nl4\nL5\n'})
        rv = reviewed(top)
        key = listed(rv)['a.py']['key']
        first = {'leftStart': 0, 'leftEnd': 1, 'rightStart': 0, 'rightEnd': 1}
        rv.apply(key, 'accept', first, scratch.expected(rv, key, 'accept'))
        file = listed(rv)['a.py']
        self.assertEqual(counts(file), (1, 1))
        self.assertEqual(counts(file, 'accepted'), (1, 1))
        rejected = rv.apply(key, 'reject', None, scratch.expected(rv, key, 'reject'))
        self.assertEqual((top / 'a.py').read_text(), 'L1\nl2\nl3\nl4\nl5\n')
        self.assertIsNone(listed(rv)['a.py']['pending'])
        rv.flip(rejected['id'])
        self.assertEqual((top / 'a.py').read_text(), 'L1\nl2\nl3\nl4\nL5\n')

    def test_a_file_accepted_in_part_is_opened_with_its_steps_for_all(self):
        top = repo({'a.py': 'l1\nl2\nl3\nl4\nl5\n'})
        write(top, {'a.py': 'L1\nl2\nl3\nl4\nL5\n'})
        rv = reviewed(top)
        key = listed(rv)['a.py']['key']
        # Nothing accepted: All's changes are Pending's, and need no steps.
        self.assertNotIn('steps', rv.opened(key))
        first = {'leftStart': 0, 'leftEnd': 1, 'rightStart': 0, 'rightEnd': 1}
        rv.apply(key, 'accept', first, scratch.expected(rv, key, 'accept'))
        last = {'leftStart': 4, 'leftEnd': 5, 'rightStart': 4, 'rightEnd': 5}
        self.assertEqual(rv.opened(key)['steps'], {'accepted': [first], 'pending': [last]})
        # Nor with all of it accepted, nor for a file the page only counts.
        self.assertNotIn('steps', rv.opened(key, is_bare=True))
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        self.assertNotIn('steps', rv.opened(key))
        # A new file's text before is empty, as an accept splices it.
        write(top, {'new.py': 'n1\nn2\n'})
        rv = reviewed(top)
        key = listed(rv)['new.py']['key']
        rv.apply(key, 'accept', {'leftStart': 0, 'leftEnd': 0, 'rightStart': 0, 'rightEnd': 1}, scratch.expected(rv, key, 'accept'))
        self.assertEqual(rv.opened(key)['steps'], {'accepted': [{'leftStart': 0, 'leftEnd': 0, 'rightStart': 0, 'rightEnd': 1}],
                                                   'pending': [{'leftStart': 1, 'leftEnd': 1, 'rightStart': 1, 'rightEnd': 2}]})

    def test_an_action_on_a_file_changed_since_is_refused(self):
        top = repo({'a.py': 'one\n'})
        write(top, {'a.py': 'two\n'})
        rv = reviewed(top)
        key = listed(rv)['a.py']['key']
        shown = scratch.expected(rv, key, 'accept')
        write(top, {'a.py': 'three\n'})
        with self.assertRaises(review.Refusal) as refused:
            rv.apply(key, 'accept', None, shown)
        self.assertEqual(refused.exception.status, 409)

    def test_rejecting_a_made_file_takes_it_and_its_emptied_folder_away(self):
        top = repo({'a.py': 'a\n'})
        write(top, {'deep/er/new.py': 'n\n'})
        rv = reviewed(top)
        key = listed(rv)['deep/er/new.py']['key']
        rv.apply(key, 'reject', None, scratch.expected(rv, key, 'reject'))
        self.assertFalse((top / 'deep').exists())

    def test_accepting_all_of_a_deleted_files_change_accepts_the_deletion(self):
        top = repo({'a.py': 'a1\na2\n', 'b.py': 'b\n'})
        write(top, {'a.py': None})
        rv = reviewed(top)
        key = listed(rv)['a.py']['key']
        # Its one change, as the page sends it (Space, or a and the change's Accept): all its lines gone.
        removal = {'leftStart': 0, 'leftEnd': 2, 'rightStart': 0, 'rightEnd': 0}
        entry = rv.apply(key, 'accept', removal, scratch.expected(rv, key, 'accept'))
        self.assertIsNone(listed(rv)['a.py']['pending'])
        self.assertFalse((rv.record / 'base' / key).exists())
        # Undo puts the text back as the baseline: the deletion is pending again.
        rv.flip(entry['id'])
        self.assertEqual(counts(listed(rv)['a.py']), (0, 2))

    def test_rejecting_all_of_a_new_files_change_takes_it_away(self):
        top = repo({'b.py': 'b\n'})
        write(top, {'new.py': 'n1\nn2\n'})
        rv = reviewed(top)
        key = listed(rv)['new.py']['key']
        addition = {'leftStart': 0, 'leftEnd': 0, 'rightStart': 0, 'rightEnd': 2}
        rv.apply(key, 'reject', addition, scratch.expected(rv, key, 'reject'))
        self.assertFalse((top / 'new.py').exists())

    def test_a_folder_action_is_one_entry_undone_at_once(self):
        top = repo({'src/a.py': 'a\n', 'src/b.py': 'b\n', 'other.py': 'o\n'})
        write(top, {'src/a.py': 'A\n', 'src/b.py': 'B\n', 'other.py': 'O\n'})
        rv = reviewed(top)
        files = listed(rv)
        inside = [files['src/a.py'], files['src/b.py']]
        entry = rv.apply_files([file['key'] for file in inside], 'accept',
                               {file['key']: file['signature'] for file in inside}, f'{top}/src/')
        self.assertEqual(entry['files'], 2)
        files = listed(rv)
        self.assertIsNone(files['src/a.py']['pending'])
        self.assertIsNotNone(files['other.py']['pending'])
        rv.flip(entry['id'])
        self.assertIsNotNone(listed(rv)['src/b.py']['pending'])


class Edits(unittest.TestCase):
    """The user's own edit of a file on the page (Edit): written if the file is still what they edited, pending
    beside what is pending, else accepted as it is written, undone whole, and told to the session once."""

    def edited(self, rv, key, text):
        return rv.edit(key, text, rv.opened(key)['texts']['disk']['sha'])

    def told(self, who):
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': who}))), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            review.prompt_hook()
        return json.loads(out.getvalue())['hookSpecificOutput']['additionalContext'] if out.getvalue() else ''

    def session_review(self):
        self.top, self.who = repo({'a.py': 'one\ntwo\nthree\n'}), scratch.session()
        self.claude_edits('one\nTWO\nthree\n')
        rv = review.Review(self.who)
        return rv, listed(rv)['a.py']['key']

    def claude_edits(self, text):
        scratch.hook('pre', self.who, self.top, 'Edit', {'file_path': str(self.top / 'a.py')})
        write(self.top, {'a.py': text})
        scratch.hook('post', self.who, self.top, 'Edit', {'file_path': str(self.top / 'a.py')})

    def test_an_edit_beside_a_pending_change_is_pending_and_undone(self):
        rv, key = self.session_review()
        entry = self.edited(rv, key, 'one\nTWO\nthree\nmine\n')
        self.assertEqual((self.top / 'a.py').read_text(), 'one\nTWO\nthree\nmine\n')
        file = listed(rv)['a.py']
        self.assertEqual(counts(file), (2, 1))
        self.assertFalse(file['isEditedElsewhere'])
        shown = rv.journal_shown()
        self.assertEqual([(each['action'], each['canFlip']) for each in shown], [('edit', True)])
        rv.flip(entry['id'])
        self.assertEqual((self.top / 'a.py').read_text(), 'one\nTWO\nthree\n')
        self.assertEqual(counts(listed(rv)['a.py']), (1, 1))

    def test_an_edit_with_nothing_pending_is_accepted_and_undone_whole(self):
        rv, key = self.session_review()
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        entry = self.edited(rv, key, 'one\nTWO\nthree\nmine\n')
        self.assertIsNone(listed(rv)['a.py']['pending'])
        shown = rv.journal_shown()[0]
        self.assertEqual((shown['action'], shown.get('movedFrom'), shown['canFlip']), ('edit', None, True))
        # What Claude edits next is pending alone, the user's line no part of it.
        self.claude_edits('ONE\nTWO\nthree\nmine\n')
        file = listed(rv)['a.py']
        self.assertEqual((counts(file), file['isEditedElsewhere']), ((1, 1), False))
        self.claude_edits('one\nTWO\nthree\nmine\n')
        rv.flip(entry['id'])
        self.assertEqual((self.top / 'a.py').read_text(), 'one\nTWO\nthree\n')
        self.assertIsNone(listed(rv)['a.py']['pending'])

    def test_an_edit_of_a_file_changed_since_is_refused_and_writes_nothing(self):
        rv, key = self.session_review()
        was = rv.opened(key)['texts']['disk']['sha']
        write(self.top, {'a.py': 'one\nTWO\nthree\nfour\n'})
        with self.assertRaises(review.Refusal) as refused:
            rv.edit(key, 'mine\n', was)
        self.assertEqual(refused.exception.status, 409)
        self.assertEqual((self.top / 'a.py').read_text(), 'one\nTWO\nthree\nfour\n')
        self.assertEqual(rv.journal(), [])

    def test_a_link_a_deleted_file_a_binary_and_a_text_no_file_holds_are_refused(self):
        top = repo({'gone.py': 'x\n', 'a.py': 'a\n'})
        (top / 'link').symlink_to('a.py')
        (top / 'raw').write_bytes(b'\xff\0')
        write(top, {'gone.py': None, 'a.py': 'A\n'})
        rv = reviewed(top)
        for name, text in (('gone.py', 'y\n'), ('link', 'y\n'), ('raw', 'y\n'), ('a.py', '\ud800'), ('a.py', None), ('a.py', 'A\n')):
            with self.subTest(name=name, text=text), self.assertRaises(review.Refusal):
                self.edited(rv, listed(rv)[name]['key'], text)
        self.assertEqual((top / 'a.py').read_text(), 'A\n')
        self.assertTrue((top / 'link').is_symlink())

    def test_line_endings_and_the_executable_bit_are_kept(self):
        top = repo({'a.sh': 'one\r\n'})
        write(top, {'a.sh': 'two\r\n'})
        os.chmod(top / 'a.sh', 0o755)
        rv = reviewed(top)
        self.edited(rv, listed(rv)['a.sh']['key'], 'two\r\nmine\r\n')
        self.assertEqual((top / 'a.sh').read_bytes(), b'two\r\nmine\r\n')
        self.assertTrue(os.access(top / 'a.sh', os.X_OK))

    def test_the_session_is_told_of_an_edit_once_with_its_next_message_and_is_not_woken(self):
        rv, key = self.session_review()
        self.assertEqual(self.told(self.who), '')
        entry = self.edited(rv, key, 'one\nTWO\nthree\nmine\n')
        # No comment: nothing the mod would start a turn for.
        self.assertFalse((rv.folder / 'unwatched-comment').exists())
        told = self.told(self.who)
        self.assertIn(str(self.top / 'a.py'), told)
        self.assertIn('+mine', told)
        self.assertEqual(self.told(self.who), '')
        # Taken back after it was told of, it is said so; one undone before is nothing to tell.
        rv.flip(entry['id'])
        self.assertIn('took back', self.told(self.who))
        rv.flip(self.edited(rv, key, 'mine\n')['id'])
        self.assertEqual(self.told(self.who), '')

    def test_an_edit_of_a_git_review_is_told_to_the_session_that_made_it(self):
        top, who = repo({'a.py': 'a\n'}), scratch.session()
        write(top, {'a.py': 'A\n'})
        rv = review.Review(review.git_review(str(top), 'HEAD', who))
        self.edited(rv, listed(rv)['a.py']['key'], 'A\nmine\n')
        self.assertIn('+mine', self.told(who))


class Agents(unittest.TestCase):
    def test_the_page_names_the_sessions_agent_and_a_git_reviews_owners(self):
        top = repo({'a.py': 'a\n'})
        claude, codex = scratch.session(), scratch.session()
        for who in (claude, codex):
            scratch.hook('pre', who, top, 'Edit', {'file_path': str(top / 'a.py')})
            write(top, {'a.py': f'{who}\n'})
            scratch.hook('post', who, top, 'Edit', {'file_path': str(top / 'a.py')})
        # The recorder keeps the agent in session.json; a Codex session's says Codex.
        info = scratch.home / '.redpen/code' / codex / 'session.json'
        info.write_text(json.dumps({**json.loads(info.read_text()), 'agent': 'Codex'}))
        self.assertEqual(review.Review(claude).listing()['agent'], 'Claude')
        self.assertEqual(review.Review(codex).listing()['agent'], 'Codex')
        self.assertEqual(review.Review(review.git_review(str(top), 'HEAD', codex)).listing()['agent'], 'Codex')
        self.assertEqual(reviewed(top).listing()['agent'], 'Claude')
        # The page promises an overview at a turn's end for Claude Code alone, whose mod asks for it.
        self.assertTrue(review.Review(claude).outline_shown()['isAskedAtTurnEnd'])
        self.assertFalse(review.Review(codex).outline_shown()['isAskedAtTurnEnd'])


class FolderComments(unittest.TestCase):
    def test_a_comment_on_a_folder_lists_its_changed_files_and_is_answered_under_it(self):
        top = repo({'src/a.py': 'a\n', 'src/same.py': 's\n', 'src/gone.py': 'g\n', 'other.py': 'o\n'})
        write(top, {'src/a.py': 'A\n', 'src/gone.py': None, 'src/deep/new.py': 'n\n', 'other.py': 'O\n'})
        rv = reviewed(top)
        said = rv.comment({'folder': f'{top}/src/', 'text': 'Put these under lib/.'})
        self.assertEqual(said['quote'], 'a.py\ndeep/new.py (new)\ngone.py (deleted)')
        thread = next(thread for thread in rv.threads() if thread['folder'] == f'{top}/src/')
        self.assertEqual((thread['key'], thread['entries'][0]['text']), (None, 'Put these under lib/.'))
        told = review.described(rv.comments(), rv)
        self.assertIn(f'The folder {top}/src/, its changed files (comment {said["id"]}):', told)
        self.assertIn('gone.py (deleted)', told)
        self.assertIn('Revise: Put these under lib/.', told)
        rv.post(review.shared('channel'))
        self.assertTrue(rv.answer(said['id'], 'Moved.'))
        time.sleep(0.01)
        rv.comment({'folder': f'{top}/src/', 'text': 'Thanks.', 'thread': said['id']})
        thread = next(thread for thread in rv.threads() if thread['folder'] == f'{top}/src/')
        self.assertEqual([entry['by'] for entry in thread['entries']], ['user', 'claude', 'user'])
        self.assertIn('Reply: Thanks.', review.described(rv.comments(), rv))

    def test_a_folder_with_no_changes_or_no_folder_is_refused(self):
        top = repo({'src/a.py': 'a\n', 'b.py': 'b\n'})
        write(top, {'b.py': 'B\n'})
        rv = reviewed(top)
        for folder, status in ((f'{top}/src/', 409), (f'{top}/src', 400), ('src/', 400)):
            with self.assertRaises(review.Refusal) as refused:
                rv.comment({'folder': folder, 'text': 'Why?'})
            self.assertEqual(refused.exception.status, status, folder)


class Commits(unittest.TestCase):
    def edit(self, top, who, name, text):
        scratch.hook('pre', who, top, 'Edit', {'file_path': str(top / name)})
        write(top, {name: text})
        scratch.hook('post', who, top, 'Edit', {'file_path': str(top / name)})

    def test_a_commit_closes_the_round_and_undo_opens_it_again(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        # The first look notes HEAD and accepts nothing.
        self.assertIsNone(rv.checkpoint())
        self.assertEqual(counts(listed(rv)['a.py']), (1, 1))
        git(top, 'commit', '-qam', 'a2')
        entry = rv.checkpoint()
        self.assertEqual((entry['files'], entry['commit']), (1, git(top, 'rev-parse', 'HEAD')[:10]))
        # Committed as it reads, the file has no change left in the review: none pending, none accepted.
        self.assertEqual([listed(rv)['a.py'][view] for view in ('pending', 'accepted', 'all')], [None, None, None])
        # The next edit is all the round holds, measured from the commit; a look with HEAD where it was does nothing.
        self.edit(top, who, 'a.py', 'a3\n')
        self.assertIsNone(rv.checkpoint())
        self.assertEqual((counts(listed(rv)['a.py']), counts(listed(rv)['a.py'], 'all')), ((1, 1), (1, 1)))
        texts = lambda: {name: text['sha'] for name, text in rv.opened(listed(rv)['a.py']['key'])['texts'].items()}
        self.assertEqual((texts()['orig'], texts()['base']), (review.sha(b'a2\n'), review.sha(b'a2\n')))
        # Undo opens the round again: the committed change is pending, with the one after it.
        self.assertTrue(rv.journal_shown()[0]['canFlip'])
        rv.flip(entry['id'])
        self.assertEqual((texts()['orig'], texts()['base']), (review.sha(b'a1\n'), review.sha(b'a1\n')))
        # And Redo closes it.
        rv.flip(entry['id'])
        self.assertEqual((texts()['orig'], texts()['base']), (review.sha(b'a2\n'), review.sha(b'a2\n')))

    def test_a_file_committed_in_part_keeps_what_the_commit_left(self):
        top, who = repo({'a.py': 'one\ntwo\nthree\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'ONE\ntwo\nTHREE\n')
        rv = review.Review(who)
        rv.checkpoint()
        rv.accept_all()
        # The first line's change alone is committed, the file left as it is.
        (top / 'a.py').write_text('ONE\ntwo\nthree\n')
        git(top, 'commit', '-qam', 'one')
        (top / 'a.py').write_text('ONE\ntwo\nTHREE\n')
        self.assertEqual(rv.checkpoint()['files'], 1)
        file = listed(rv)['a.py']
        self.assertEqual((counts(file), file['accepted'], counts(file, 'all')), ((1, 1), None, (1, 1)))
        self.assertFalse(file['isCommitted'])

    def test_each_commit_closes_a_round_of_its_own(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'commit', '-qm', 'a2', 'a.py')
        first = git(top, 'rev-parse', 'HEAD')[:10]
        git(top, 'commit', '-qm', 'b2', 'b.py')
        entry = rv.checkpoint()
        # Seen at one look, two rounds: the newest is the one said.
        self.assertEqual((entry['commit'], entry['files']), (git(top, 'rev-parse', 'HEAD')[:10], 1))
        rounds = [(shown['commit'], os.path.basename(shown['path'])) for shown in rv.journal_shown()]
        self.assertEqual(rounds, [(entry['commit'], 'b.py'), (first, 'a.py')])
        self.assertEqual([listed(rv)[name]['all'] for name in ('a.py', 'b.py')], [None, None])

    def test_a_closed_round_has_a_page_of_its_own_to_read(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'new.py', 'n\n')
        self.edit(top, who, 'b.py', 'b2\n')
        rv = review.Review(who)
        rv.checkpoint()
        self.assertEqual(rv.listing()['rounds'], [])
        git(top, 'add', 'a.py', 'new.py')
        git(top, 'commit', '-qm', 'Change a, add new')
        entry = rv.checkpoint()
        rounds = rv.listing()['rounds']
        self.assertEqual([(found['id'], found['commit'], found['subject'], found['files']) for found in rounds],
                         [(entry['group'], entry['commit'], 'Change a, add new', 2)])
        # Its record is made as its page is asked for, once; the index does not list it, and its comments
        # reach the session.
        name = review.KINDS['round'].made(rv, entry['group'])
        self.assertEqual(review.KINDS['round'].made(rv, entry['group']), name)
        self.assertNotIn(name, [s['session'] for s in review.sessions()])
        self.assertIn(name, review.owned(who))
        closed = review.Review(name)
        shown = closed.listing()
        self.assertEqual((shown['isReadOnly'], shown['canCommit'], shown['hasToCommit'], shown['round']['commit']),
                         (True, False, False, entry['commit']))
        self.assertEqual(shown['title'].endswith(f"{entry['commit']} Change a, add new"), True)
        files = listed(closed)
        self.assertEqual(sorted(files), ['a.py', 'new.py'])
        self.assertEqual((counts(files['a.py']), counts(files['a.py'], 'all'), files['new.py']['isNew']), ((1, 1), (1, 1), True))
        texts = closed.opened(files['a.py']['key'])['texts']
        self.assertEqual((texts['orig']['sha'], texts['disk']['sha']), (review.sha(b'a1\n'), review.sha(b'a2\n')))
        self.assertEqual(closed.source.reached_session(), who)
        # The session's later edits do not reach it; undone in History, the round is one no more.
        self.edit(top, who, 'a.py', 'a3\n')
        self.assertEqual(closed.opened(files['a.py']['key'])['texts']['disk']['sha'], review.sha(b'a2\n'))
        rv.flip(entry['id'])
        self.assertEqual(rv.listing()['rounds'], [])
        with self.assertRaises(review.Refusal):
            review.KINDS['round'].made(rv, 'commit-0')

    def test_history_threads_and_the_overview_go_with_their_round(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        rv = review.Review(who)
        rv.checkpoint()
        keys = {name: file['key'] for name, file in listed(rv).items()}
        for name in ('a.py', 'b.py'):
            rv.apply(keys[name], 'accept', None, scratch.expected(rv, keys[name], 'accept'))
        on_a = rv.comment({'key': keys['a.py'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'a2', 'text': 'Why a2?'})
        on_b = rv.comment({'key': keys['b.py'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'b2', 'text': 'Why b2?'})
        rv.set_outline({'items': [
            {'title': 'a', 'blocks': [{'path': f'{top}/a.py', 'start': 1, 'end': 1}]},
            {'title': 'both', 'blocks': [{'path': f'{top}/a.py', 'start': 1, 'end': 1}, {'path': f'{top}/b.py', 'start': 1, 'end': 1}]}]})
        time.sleep(0.01)
        git(top, 'commit', '-qm', 'a2', 'a.py')
        entry = rv.checkpoint()
        kind = review.KINDS['round']
        # The current round keeps b.py's: its Accept, its thread, its block; and the commit's line, to open.
        history = kind.history(rv)
        self.assertEqual([(os.path.basename(shown['path']), shown.get('commit'), shown.get('round')) for shown in history],
                         [('a.py', entry['commit'], entry['group']), ('b.py', None, None)])
        self.assertEqual([thread['id'] for thread in rv.listing()['threads']], [on_b['id']])
        self.assertEqual([(item['title'], [os.path.basename(block['path']) for block in item['blocks']])
                          for item in rv.outline_shown()['items']], [('both', ['b.py'])])
        self.assertEqual(rv.listing()['rounds'][0]['threads'], 1)
        # The closed round has a.py's: its Accept and the commit, with nothing to undo; its thread; its blocks.
        closed = review.Review(kind.made(rv, entry['group']))
        mine = kind.history(rv, entry['group'])
        self.assertEqual([(os.path.basename(shown['path']), shown.get('commit'), shown['canFlip']) for shown in mine],
                         [('a.py', entry['commit'], False), ('a.py', None, False)])
        self.assertEqual([thread['id'] for thread in closed.listing()['threads']], [on_a['id']])
        self.assertEqual([(item['title'], [os.path.basename(block['path']) for block in item['blocks']])
                          for item in closed.outline_shown()['items']], [('a', ['a.py']), ('both', ['a.py'])])
        # A reply in that thread from the round's page, and its resolving, go to the session's review.
        reply = {'key': keys['a.py'], 'side': 'disk', 'start': 1, 'end': 1, 'text': 'Still?', 'thread': on_a['id']}
        self.assertEqual(closed.source.forwarded('comment', reply).record, rv.record)
        closed.source.forwarded('comment', reply).comment(reply)
        self.assertEqual(len(closed.listing()['threads'][0]['entries']), 2)
        closed.source.forwarded('resolve', {'id': on_a['id']}).resolve(on_a['id'])
        self.assertEqual((closed.listing()['threads'], rv.listing()['rounds'][0]['threads']), ([], 0))
        # A thread begun on the round's page is the round's own, and counts with it.
        own = closed.comment({'key': keys['a.py'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'a2', 'text': 'And this?'})
        self.assertIsNone(closed.source.forwarded('comment', {'thread': own['id']}))
        self.assertEqual(([thread['id'] for thread in closed.listing()['threads']], rv.listing()['rounds'][0]['threads']), ([own['id']], 1))

    def test_a_commit_cuts_what_it_took_from_the_overview_though_edits_made_it_old(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n', 'c.py': 'c1\n', 'd.py': 'd1\n2\n3\n4\nd5\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        self.edit(top, who, 'd.py', 'd1!\n2\n3\n4\nd5!\n')
        rv = review.Review(who)
        rv.checkpoint()
        rv.set_outline({'items': [
            {'title': 'a', 'blocks': [{'path': f'{top}/a.py', 'start': 1, 'end': 1}]},
            {'title': 'b', 'blocks': [{'path': f'{top}/b.py', 'start': 1, 'end': 1}]},
            {'title': 'd top', 'blocks': [{'path': f'{top}/d.py', 'start': 1, 'end': 1}]},
            {'title': 'd end', 'blocks': [{'path': f'{top}/d.py', 'start': 5, 'end': 5}]}]})
        titles = lambda: [item['title'] for item in rv.outline_shown(is_whole=True)['items']]
        # An edit since makes the overview old: the commit's round gets none of it, and the session's own is
        # cut all the same, of the file committed as it reads and of the part of d.py the commit took.
        self.edit(top, who, 'c.py', 'c2\n')
        self.assertTrue(rv.outline_shown()['isOld'])
        (top / 'd.py').write_text('d1!\n2\n3\n4\nd5\n')
        git(top, 'add', 'a.py', 'd.py')
        (top / 'd.py').write_text('d1!\n2\n3\n4\nd5!\n')
        git(top, 'commit', '-qm', 'a2, d top')
        entry = rv.checkpoint()
        self.assertEqual(titles(), ['b', 'd end'])
        self.assertFalse((rv.folder / 'rounds' / entry['group'] / 'outline.json').exists())
        # One of before, with a committed file's block left in it: cut once, the overview as it was kept.
        rv.set_outline({'items': [
            {'title': 'a', 'blocks': [{'path': f'{top}/a.py', 'start': 1, 'end': 1}]},
            {'title': 'b', 'blocks': [{'path': f'{top}/b.py', 'start': 1, 'end': 1}]}]})
        rv.checkpoint()
        self.assertEqual(titles(), ['a', 'b'])
        (rv.folder / 'outline-cut').unlink()
        rv.checkpoint()
        self.assertEqual(titles(), ['b'])
        self.assertEqual([item['title'] for item in json.loads((rv.folder / 'outline-before-cut.json').read_text())['items']], ['a', 'b'])

    def test_an_amended_commit_keeps_its_round_which_takes_what_the_amend_changed(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'commit', '-qam', 'a2')
        entry = rv.checkpoint()
        kind = review.KINDS['round']
        name = kind.made(rv, entry['group'])
        # Amended with another message alone: the round is the new commit's.
        git(top, 'commit', '-q', '--amend', '-m', 'a2, said better')
        rv.checkpoint()
        head = git(top, 'rev-parse', 'HEAD')[:10]
        self.assertEqual([(found['id'], found['commit'], found['subject'], found['files']) for found in rv.listing()['rounds']],
                         [(entry['group'], head, 'a2, said better', 1)])
        # Amended with more of the session's work: the round takes it, and its page shows it.
        self.edit(top, who, 'a.py', 'a3\n')
        self.edit(top, who, 'b.py', 'b2\n')
        git(top, 'commit', '-qa', '--amend', '-m', 'a3 b2')
        amended = rv.checkpoint()
        head = git(top, 'rev-parse', 'HEAD')[:10]
        self.assertEqual((amended['commit'], amended['files'], amended.get('isMoved')), (head, 2, None))
        self.assertEqual([(found['id'], found['commit'], found['files']) for found in rv.listing()['rounds']], [(entry['group'], head, 2)])
        self.assertEqual([listed(rv)[each]['all'] for each in ('a.py', 'b.py')], [None, None])
        self.assertEqual(kind.made(rv, entry['group']), name)
        closed = review.Review(name)
        texts = closed.opened(listed(closed)['a.py']['key'])['texts']
        self.assertEqual((sorted(listed(closed)), texts['orig']['sha'], texts['disk']['sha']),
                         (['a.py', 'b.py'], review.sha(b'a1\n'), review.sha(b'a3\n')))
        # Undo opens it whole: both files back as they were before the session.
        rv.flip(amended['id'])
        self.assertEqual([counts(listed(rv)[each]) for each in ('a.py', 'b.py')], [(1, 1), (1, 1)])

    def test_a_reset_takes_the_round_away_and_brings_its_files_back(self):
        top, who = repo({'a.py': 'a1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'commit', '-qam', 'a2')
        entry = rv.checkpoint()
        self.assertEqual(len(rv.listing()['rounds']), 1)
        git(top, 'reset', '-q', '--soft', 'HEAD~1')
        moved = rv.checkpoint()
        self.assertEqual((moved['isMoved'], moved['commit']), (True, git(top, 'rev-parse', 'HEAD')[:10]))
        self.assertEqual((rv.listing()['rounds'], counts(listed(rv)['a.py'])), ([], (1, 1)))
        gone = next(shown for shown in review.KINDS['round'].history(rv) if shown['id'] == entry['id'])
        self.assertEqual((gone['isGone'], gone.get('round')), (True, None))
        # Committed again, it is a round again.
        git(top, 'commit', '-qam', 'a2 again')
        self.assertEqual([found['subject'] for found in (rv.checkpoint(), rv.listing())[1]['rounds']], ['a2 again'])

    def test_a_file_a_commit_moved_leaves_at_both_its_places(self):
        text = ''.join(f'line {n}\n' for n in range(20))
        top, who = repo({'t-a.js': text, 'b.py': 'b\n'}), scratch.session()
        scratch.shell(who, top, 'mkdir sub && mv t-a.js sub/t-a.js')
        rv = review.Review(who)
        rv.checkpoint()
        self.assertEqual([file['movedFrom'] is not None for file in rv.listing()['files'] if file['all']], [True])
        # git says the commit renamed the file: its old place is among what the commit changed all the same.
        git(top, 'add', '-A')
        git(top, 'commit', '-qm', 'moved')
        entry = rv.checkpoint()
        self.assertEqual((entry['files'], [file['path'] for file in rv.listing()['files'] if file['all']]), (2, []))

    def test_a_file_whose_folder_went_with_it_leaves_with_its_commit(self):
        top, who = repo({'old/a.py': 'a\n', 'old/b.py': 'b\n', 'c.py': 'c\n'}), scratch.session()
        scratch.shell(who, top, 'rm -r old')
        rv = review.Review(who)
        rv.checkpoint()
        self.assertEqual(sorted(name for name, file in listed(rv).items() if file['isGone']), ['a.py', 'b.py'])
        git(top, 'add', '-A')
        git(top, 'commit', '-qm', 'old goes')
        gone = git(top, 'rev-parse', 'HEAD')[:10]
        entry = rv.checkpoint()
        self.assertEqual((entry['commit'], entry['files'], [listed(rv)[name]['all'] for name in ('a.py', 'b.py')]), (gone, 2, [None, None]))

    def test_a_review_whose_look_missed_files_gets_them_into_their_commits_round_once(self):
        top, who = repo({'old/a.py': 'a\n', 'c.py': 'c\n'}), scratch.session()
        scratch.shell(who, top, 'rm -r old')
        self.edit(top, who, 'c.py', 'c2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'add', '-A')
        git(top, 'commit', '-qm', 'old goes, c2')
        gone = git(top, 'rev-parse', 'HEAD')[:10]
        rv.checkpoint()
        # As a look of before left it: c.py in its commit's round, the deleted file missed, its deletion accepted since.
        key = listed(rv)['old/a.py']['key']
        missed = [entry for entry in rv.journal() if entry['key'] == key]
        (rv.folder / 'journal.json').write_text(json.dumps([entry for entry in rv.journal() if entry['key'] != key]))
        rv.write(key, rv.file(key), 'orig', b'a\n')
        self.assertEqual((len(missed), counts(listed(rv)['old/a.py'], 'accepted'), rv.listing()['rounds'][0]['files']), (2, (0, 1), 1))
        self.edit(top, who, 'c.py', 'c3\n')
        git(top, 'commit', '-qam', 'c3')
        (rv.folder / 'heads.json').write_text(json.dumps({str(top): git(top, 'rev-parse', 'HEAD').strip()}))
        (rv.folder / 'rounded').write_text('')
        rv.checkpoint()
        # Rounded anew, once: the file is in the round of the commit that deleted it, not one beside it.
        self.assertIsNone(listed(rv)['old/a.py']['all'])
        self.assertEqual(sorted((found['commit'], found['files']) for found in rv.listing()['rounds'] if found['commit'] == gone), [(gone, 2)])
        journal = rv.journal()
        rv.checkpoint()
        self.assertEqual(rv.journal(), journal)

    def test_a_file_accepted_whole_then_committed_leaves_too(self):
        top, who = repo({'a.py': 'a1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        rv.accept_all()
        git(top, 'commit', '-qam', 'a2')
        # Its baseline is the committed text already: the round closes all the same.
        entry = rv.checkpoint()
        self.assertEqual((entry['files'], entry['target']), (1, 'orig'))
        self.assertIsNone(listed(rv)['a.py']['all'])

    def test_a_new_and_a_deleted_file_committed_leave_and_come_back_on_undo(self):
        top, who = repo({'gone.py': 'g\n'}), scratch.session()
        self.edit(top, who, 'new.py', 'n\n')
        scratch.hook('pre', who, top, 'Bash', {'command': 'rm gone.py'})
        (top / 'gone.py').unlink()
        scratch.hook('post', who, top, 'Bash', {'command': 'rm gone.py'})
        rv = review.Review(who)
        rv.checkpoint()
        self.assertEqual((listed(rv)['new.py']['isNew'], listed(rv)['gone.py']['isGone']), (True, True))
        git(top, 'add', '-A')
        git(top, 'commit', '-qm', 'new, gone')
        entry = rv.checkpoint()
        self.assertEqual(entry['files'], 2)
        self.assertEqual([listed(rv)[name]['all'] for name in ('new.py', 'gone.py')], [None, None])
        self.assertEqual((listed(rv)['new.py']['isNew'], listed(rv)['gone.py']['isGone']), (False, True))
        rv.flip(entry['id'])
        self.assertEqual((listed(rv)['new.py']['isNew'], counts(listed(rv)['new.py']), counts(listed(rv)['gone.py'])),
                         (True, (1, 0), (0, 1)))

    def test_files_committed_before_rounds_were_leave_once_as_one_round(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'commit', '-qm', 'a2', 'a.py')
        # A record of before: the commit took a.py as accepted, its text before the session kept.
        key = listed(rv)['a.py']['key']
        (rv.record / 'base' / key).write_text('a2\n')
        (rv.folder / 'heads.json').write_text(json.dumps({str(top): git(top, 'rev-parse', 'HEAD').strip()}))
        (rv.folder / 'rounded').unlink()
        self.assertEqual(counts(listed(rv)['a.py'], 'accepted'), (1, 1))
        entry = rv.checkpoint()
        self.assertEqual((entry['files'], os.path.basename(entry['path'])), (1, 'a.py'))
        self.assertEqual((listed(rv)['a.py']['all'], counts(listed(rv)['b.py'])), (None, (1, 1)))
        self.assertIsNone(rv.checkpoint())

    def test_a_review_of_before_rounds_gets_a_round_by_commit(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n', 'c.py': 'c1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        for mark in ('rounded', 'split'):
            (rv.folder / mark).unlink()
        keys = lambda: {name: file['key'] for name, file in listed(rv).items()}
        on_a = rv.comment({'key': keys()['a.py'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'a2', 'text': 'Why a2?'})

        def committed(message, texts):
            """A commit as a review of before rounds took it: what it committed accepted, as one line."""
            git(top, 'commit', '-qam', message)
            head = git(top, 'rev-parse', 'HEAD').strip()
            group = f'commit-{len(rv.journal()) + 1:x}'
            for name, (was, now_text) in texts.items():
                rv.applied(keys()[name], rv.file(keys()[name]), 'accept', None, was, now_text, group,
                           {'commit': head[:10], 'files': len(texts)})
            (rv.folder / 'heads.json').write_text(json.dumps({str(top): head}))
            return head[:10]

        first = committed('First', {'a.py': (b'a1\n', b'a2\n')})
        self.edit(top, who, 'a.py', 'a3\n')
        self.edit(top, who, 'b.py', 'b2\n')
        second = committed('Second', {'a.py': (b'a2\n', b'a3\n'), 'b.py': (b'b1\n', b'b2\n')})
        self.edit(top, who, 'c.py', 'c2\n')
        self.assertEqual(counts(listed(rv)['a.py'], 'accepted'), (1, 1))
        rv.checkpoint()
        # The files committed as they read left as one round, which became the two its commits would have closed.
        rounds = rv.listing()['rounds']
        self.assertEqual([(found['commit'], found['subject'], found['files'], found['threads']) for found in rounds],
                         [(second, 'Second', 2, 0), (first, 'First', 1, 1)])
        self.assertEqual(([listed(rv)[name]['all'] for name in ('a.py', 'b.py')], counts(listed(rv)['c.py'])), ([None, None], (1, 1)))
        kind = review.KINDS['round']
        texts = lambda closed, name: tuple(text['sha'] for side, text in closed.opened(listed(closed)[name]['key'])['texts'].items() if side != 'base')
        older, newer = (review.Review(kind.made(rv, found['id'])) for found in reversed(rounds))
        self.assertEqual((sorted(listed(older)), texts(older, 'a.py')), (['a.py'], (review.sha(b'a1\n'), review.sha(b'a2\n'))))
        self.assertEqual((sorted(listed(newer)), texts(newer, 'a.py'), texts(newer, 'b.py')),
                         (['a.py', 'b.py'], (review.sha(b'a2\n'), review.sha(b'a3\n')), (review.sha(b'b1\n'), review.sha(b'b2\n'))))
        # The thread begun before the first commit is that round's; once, and the journal of before is kept.
        self.assertEqual([thread['id'] for thread in older.listing()['threads']], [on_a['id']])
        self.assertEqual([shown['commit'] for shown in kind.history(rv)], [second, first])
        self.assertTrue((rv.folder / 'journal-before-split.json').exists())
        journal = rv.journal()
        rv.checkpoint()
        self.assertEqual(rv.journal(), journal)
        # The newest round undone, its files are back with what its commit took alone.
        rv.flip(next(shown['id'] for shown in kind.history(rv) if shown.get('round') == rounds[0]['id']))
        self.assertEqual(texts(rv, 'a.py'), (review.sha(b'a2\n'), review.sha(b'a3\n')))

    def test_a_commit_of_someone_elses_change_to_a_file_i_have_no_change_in_closes_no_round(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(top, 'commit', '-qm', 'a2', 'a.py')
        rv.checkpoint()
        # Theirs, committed: a.py follows the commit, and no round is of it, nor a line in History.
        write(top, {'a.py': 'a3, theirs\n'})
        git(top, 'commit', '-qm', 'theirs', 'a.py')
        self.assertIsNone(rv.checkpoint())
        self.assertEqual(([found['subject'] for found in rv.listing()['rounds']], listed(rv)['a.py']['all']), (['a2'], None))
        self.assertEqual(len(review.KINDS['round'].history(rv)), 1)
        # My next edit of it is all of its change, measured from theirs, and mine alone.
        self.edit(top, who, 'a.py', 'a4\n')
        file = listed(rv)['a.py']
        self.assertEqual((counts(file), counts(file, 'all'), file['isEditedElsewhere']), ((1, 1), (1, 1), False))
        self.assertEqual(rv.opened(file['key'])['texts']['orig']['sha'], review.sha(b'a3, theirs\n'))
        # Theirs with mine pending in the file is a round all the same: the commit took the file as it read.
        write(top, {'b.py': 'b2\ntheirs\n'})
        git(top, 'commit', '-qm', 'b2 and theirs', 'b.py')
        self.assertEqual(rv.checkpoint()['files'], 1)

    def test_the_agents_own_files_all_accepted_leave_with_the_round(self):
        top, who = repo({'a.py': 'a1\n'}), scratch.session()
        own = review.home / '.claude' / f'notes-{who}'
        own.mkdir(parents=True)
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(own, who, 'kept.md', 'k\n')
        self.edit(own, who, 'pending.md', 'p\n')
        rv = review.Review(who)
        rv.checkpoint()
        by_name = lambda: {os.path.basename(file['path']): file for file in rv.listing()['files']}
        self.assertTrue(by_name()['kept.md']['isOther'])
        rv.apply(by_name()['kept.md']['key'], 'accept', None, scratch.expected(rv, by_name()['kept.md']['key'], 'accept'))
        git(top, 'commit', '-qam', 'a2')
        self.assertEqual(rv.checkpoint()['files'], 2)
        self.assertEqual((by_name()['kept.md']['all'], counts(by_name()['pending.md'])), (None, (1, 0)))

    def test_a_file_committed_as_it_reads_is_no_more_edited_elsewhere(self):
        top, who = repo({'a.py': 'a1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        key = listed(rv)['a.py']['key']
        (rv.record / 'outside').mkdir(exist_ok=True)
        (rv.record / 'outside' / key).write_text('')
        self.assertTrue(listed(rv)['a.py']['isEditedElsewhere'])
        git(top, 'commit', '-qam', 'a2')
        rv.checkpoint()
        self.edit(top, who, 'a.py', 'a3\n')
        self.assertEqual((counts(listed(rv)['a.py']), listed(rv)['a.py']['isEditedElsewhere']), ((1, 1), False))

    def test_files_a_commit_took_show_committed_and_leave_commit_nothing_to_offer(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        # A file of the session's in no work tree, a note say: no commit takes it.
        notes = review.home / f'notes-{who}'
        notes.mkdir()
        self.edit(notes, who, 'n.md', 'n\n')
        rv = review.Review(who)
        rv.checkpoint()
        by_name = lambda: {os.path.basename(file['path']): file for file in rv.listing()['files']}
        self.assertTrue(rv.listing()['hasToCommit'])
        # Committed from a terminal: the next look takes the commit as accepted, and its files read as HEAD has them.
        git(top, 'commit', '-qam', 'a2 b2')
        rv.checkpoint()
        self.assertEqual([by_name()[name]['isCommitted'] for name in ('a.py', 'b.py', 'n.md')], [True, True, False])
        self.assertEqual([by_name()[name]['all'] for name in ('a.py', 'b.py')], [None, None])
        self.assertFalse(rv.listing()['hasToCommit'])
        self.assertEqual(rv.commit_plan()['trees'], [])
        # An edit after the commit is the session's to commit again.
        self.edit(top, who, 'a.py', 'a3\n')
        self.assertFalse(by_name()['a.py']['isCommitted'])
        self.assertTrue(rv.listing()['hasToCommit'])

    def test_files_committed_before_head_was_kept_are_settled_once(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        self.edit(top, who, 'b.py', 'b2\n')
        git(top, 'commit', '-qm', 'a2', 'a.py')
        # A record kept before HEAD was: its HEAD seen first after the commit, nothing settled yet.
        rv = review.Review(who)
        (rv.folder / 'heads.json').write_text(json.dumps({str(top): git(top, 'rev-parse', 'HEAD').strip()}))
        entry = rv.checkpoint()
        self.assertEqual(entry['files'], 1)
        self.assertIsNone(listed(rv)['a.py']['pending'])
        self.assertEqual(counts(listed(rv)['b.py']), (1, 1))
        # Once: undone, it stays undone.
        rv.flip(entry['id'])
        self.assertIsNone(rv.checkpoint())
        self.assertEqual(counts(listed(rv)['a.py']), (1, 1))

    def test_a_commit_before_the_page_ever_looked_counts_too(self):
        top, who = repo({'a.py': 'a1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        git(top, 'commit', '-qam', 'a2')
        rv = review.Review(who)
        self.assertEqual(rv.checkpoint()['files'], 1)
        self.assertIsNone(listed(rv)['a.py']['pending'])

    def test_a_file_another_session_changes_once_all_of_mine_was_accepted_is_theirs(self):
        top, mine, theirs = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session(), scratch.session()
        self.edit(top, mine, 'a.py', 'a2\n')
        self.edit(top, mine, 'b.py', 'b2\n')
        rv = review.Review(mine)
        rv.checkpoint()
        # a.py all accepted by its commit; b.py's change pending still.
        git(top, 'add', 'a.py')
        git(top, 'commit', '-qm', 'a2')
        rv.checkpoint()
        self.edit(top, theirs, 'a.py', 'a3\n')
        self.edit(top, theirs, 'b.py', 'b3\n')
        rv.take_others_changes()
        files = listed(rv)
        # a.py: theirs alone, its baseline now, and said so.
        self.assertIsNone(files['a.py']['pending'])
        self.assertTrue(files['a.py']['isEditedElsewhere'])
        # b.py: mine pending, theirs in it, as before.
        self.assertEqual(counts(files['b.py']), (1, 1))
        self.assertEqual(rv.opened(files['b.py']['key'])['texts']['base']['sha'], review.sha(b'b1\n'))
        # They change it again: taken again, as I have not edited it since.
        self.edit(top, theirs, 'a.py', 'a3 again\n')
        rv.take_others_changes()
        self.assertIsNone(listed(rv)['a.py']['pending'])
        # My next edit of a.py is all of its diff.
        self.edit(top, mine, 'a.py', 'a4\n')
        files = listed(rv)
        self.assertEqual(rv.opened(files['a.py']['key'])['texts']['base']['sha'], review.sha(b'a3 again\n'))
        self.assertFalse(files['a.py']['isEditedElsewhere'])

    def test_what_my_running_command_writes_is_not_taken_as_someone_elses(self):
        top, mine = repo({'a.py': 'a1\n'}), scratch.session()
        self.edit(top, mine, 'a.py', 'a2\n')
        rv = review.Review(mine)
        rv.accept_all()
        # A shell command of mine rewrites the file; the page looks while it still runs, before the recorder
        # has said the change is mine.
        looked = []
        scratch.shell(mine, top, "python3 - <<'EOF'\nopen('a.py', 'w').write('a3\\n')\nEOF\n", 'c1',
                      between=lambda: looked.append((rv.take_others_changes(), counts(listed(rv)['a.py']))))
        self.assertEqual(looked, [(None, (1, 1))])
        # The command ended: the change is mine, pending, and not said edited elsewhere.
        rv.take_others_changes()
        file = listed(rv)['a.py']
        self.assertEqual((counts(file), file['isEditedElsewhere']), ((1, 1), False))

    def test_a_file_all_accepted_takes_others_changes_each_time_and_writes_nothing_between(self):
        top, mine, theirs = repo({'a.py': 'a1\n'}), scratch.session(), scratch.session()
        self.edit(top, mine, 'a.py', 'a2\n')
        rv = review.Review(mine)
        rv.accept_all()
        # Accepted, not committed: they change it twice, and both are theirs.
        self.edit(top, theirs, 'a.py', 'a3\n')
        rv.take_others_changes()
        self.edit(top, theirs, 'a.py', 'a4\n')
        rv.take_others_changes()
        self.assertIsNone(listed(rv)['a.py']['pending'])
        # With nothing new, the baseline stays as it is: no write at each look.
        base = rv.record / 'base' / listed(rv)['a.py']['key']
        written = base.stat().st_mtime_ns
        rv.take_others_changes()
        self.assertEqual(base.stat().st_mtime_ns, written)

    def test_a_file_whose_text_i_left_is_committed_takes_others_changes_whatever_its_baseline(self):
        top, mine, theirs = repo({'a.py': 'a1\n'}), scratch.session(), scratch.session()
        self.edit(top, mine, 'a.py', 'a2\n')
        git(top, 'commit', '-qam', 'a2')
        self.edit(top, theirs, 'a.py', 'a3\n')
        rv = review.Review(mine)
        # A part of theirs accepted on the page left a baseline that is neither; HEAD holds what I left.
        (rv.record / 'base' / listed(rv)['a.py']['key']).write_text('a2, and a part of a3\n')
        rv.take_others_changes()
        self.assertIsNone(listed(rv)['a.py']['pending'])

    def test_a_commit_of_other_files_leaves_the_record_alone(self):
        top, who = repo({'a.py': 'a1\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit(top, who, 'a.py', 'a2\n')
        rv = review.Review(who)
        rv.checkpoint()
        write(top, {'b.py': 'b2\n'})
        git(top, 'add', 'b.py')
        git(top, 'commit', '-qm', 'b2')
        self.assertIsNone(rv.checkpoint())
        self.assertEqual(counts(listed(rv)['a.py']), (1, 1))


class CurrentReview(unittest.TestCase):
    def edit(self, top, who, name, text):
        scratch.hook('pre', who, top, 'Edit', {'file_path': str(top / name)})
        write(top, {name: text})
        scratch.hook('post', who, top, 'Edit', {'file_path': str(top / name)})

    def test_the_git_review_a_session_made_is_its_current_one_while_it_holds_the_files(self):
        top, who = repo({'a.py': 'a1\n', 'docs/d.md': 'd1\n'}), scratch.session()
        # Nothing yet: no review at all.
        self.assertIsNone(review.current_review(who, []))
        self.edit(top, who, 'a.py', 'a2\n')
        a, d = str(top / 'a.py'), str(top / 'docs/d.md')
        self.assertEqual(review.current_review(who, [a]), who)
        # The session makes a git review of the work tree: it is the one to open, for the files it holds.
        time.sleep(0.01)
        made = review.git_review(str(top), 'HEAD', who)
        self.assertEqual((review.current_review(who, [a]), review.current_review(who, [])), (made, made))
        # Scoped to the docs folder, it holds a.py no more: the session's own review shows that.
        review.Review(made).set_scope([str(top / 'docs')])
        self.assertEqual((review.current_review(who, [a]), review.current_review(who, [d]), review.current_review(who, [a, d])),
                         (who, made, who))
        # With no files named, the one touched last: the session edited since the git review was made.
        time.sleep(0.01)
        self.edit(top, who, 'docs/d.md', 'd2\n')
        self.assertEqual(review.current_review(who, []), who)
        # Another session's git review is not this one's.
        other = scratch.session()
        self.edit(top, other, 'a.py', 'a3\n')
        self.assertEqual(review.current_review(other, [a]), other)
        # A git review nothing was done in for long is left out.
        old = time.time() - review.active_seconds - 60
        os.utime(review.store / made / 'git.json', (old, old))
        for mark in ('journal.json', 'sent.jsonl'):
            if (review.store / made / 'review' / mark).exists():
                os.utime(review.store / made / 'review' / mark, (old, old))
        self.assertEqual(review.current_review(who, [d]), who)

    def test_a_pr_review_a_session_made_is_its_current_one_and_its_page(self):
        top, who = repo({'a.md': 'a1\n'}), scratch.session()
        base = git(top, 'rev-parse', 'HEAD').strip()
        write(top, {'a.md': 'a2\n'})
        git(top, 'commit', '-qam', 'pr')
        head = git(top, 'rev-parse', 'HEAD').strip()
        made = review.KINDS['revisions'].revisions_review(str(top), base, head, 'me/docs#7', who)
        # The session edited no file: the PR's review is the one to show, to the mod (--current) and to
        # review.py with no arguments, and its comments reach the session (--wait).
        self.assertEqual(review.current_review(who, []), made)
        self.assertEqual([r.session for r in review.waited_reviews(who)], [made])
        printed = io.StringIO()
        with mock.patch('sys.argv', ['review.py', '--session', who]), \
                mock.patch.object(review.shared('server'), 'running', return_value=True), contextlib.redirect_stdout(printed):
            review.main()
        self.assertTrue(printed.getvalue().strip().endswith(f'/s/{made}/'), printed.getvalue())
        # Left long untouched, the mod's row leaves it out; review.py with no arguments still opens it.
        old = time.time() - review.active_seconds - 60
        os.utime(review.store / made / 'revisions.json', (old, old))
        self.assertIsNone(review.current_review(who, []))
        printed = io.StringIO()
        with mock.patch('sys.argv', ['review.py', '--session', who]), \
                mock.patch.object(review.shared('server'), 'running', return_value=True), contextlib.redirect_stdout(printed):
            review.main()
        self.assertTrue(printed.getvalue().strip().endswith(f'/s/{made}/'), printed.getvalue())


class AcceptAll(unittest.TestCase):
    def test_everything_pending_is_accepted_as_one_entry_and_undone_at_once(self):
        top = repo({'a.py': 'a\n', 'src/b.py': 'b\n'})
        write(top, {'a.py': 'A\n', 'src/b.py': 'B\n', 'new.py': 'n\n'})
        rv = reviewed(top)
        shown = {file['key']: file['signature'] for file in rv.listing()['files'] if file['pending']}
        entry = rv.accept_all(shown)
        self.assertEqual((entry['all'], entry['files']), (True, 3))
        self.assertTrue(all(file['pending'] is None for file in listed(rv).values()))
        self.assertEqual([e['id'] for e in rv.journal_shown()], [entry['id']])
        rv.flip(entry['id'])
        self.assertTrue(all(file['pending'] for file in listed(rv).values()))

    def test_a_file_changed_since_the_page_showed_it_or_nothing_pending_is_refused(self):
        top = repo({'a.py': 'a\n'})
        write(top, {'a.py': 'A\n'})
        rv = reviewed(top)
        shown = {file['key']: file['signature'] for file in rv.listing()['files'] if file['pending']}
        write(top, {'a.py': 'AA\n'})
        with self.assertRaises(review.Refusal) as refused:
            rv.accept_all(shown)
        self.assertEqual(refused.exception.status, 409)
        rv.accept_all()
        with self.assertRaises(review.Refusal):
            rv.accept_all()


class Moves(unittest.TestCase):
    def test_a_file_a_session_moved_then_edited_is_one_moved_row(self):
        # A shell command moves the file, then Edit calls change it at its new place: Claude Code's file
        # history keeps the moved text as the new path's first version, which is no text before the session.
        text = ''.join(f'line {n}\n' for n in range(20))
        top, who = repo({'docs/a.md': text, 'archive/b.md': 'b\n'}), scratch.session()
        scratch.shell(who, top, 'mv docs/a.md archive/a.md')
        moved = top / 'archive/a.md'
        first = scratch.home / '.claude/file-history' / who / f'{review.key(str(moved))}@v1'
        first.parent.mkdir(parents=True, exist_ok=True)
        first.write_text(text)
        scratch.hook('pre', who, top, 'Edit', {'file_path': str(moved)})
        write(top, {'archive/a.md': text.replace('line 3\n', 'line three\n')})
        scratch.hook('post', who, top, 'Edit', {'file_path': str(moved)})
        files = listed(review.Review(who))
        self.assertEqual(set(files), {'archive/a.md'})
        self.assertEqual(files['archive/a.md']['movedFrom'], f'{top}/docs/a.md')
        self.assertEqual((files['archive/a.md']['pending']['added'], files['archive/a.md']['pending']['removed']), (1, 1))

    def test_a_renamed_file_is_one_row_and_reject_puts_it_back(self):
        top = repo({'a.py': 'one\ntwo\nthree\n'})
        git(top, 'mv', 'a.py', 'b.py')
        rv = reviewed(top)
        files = listed(rv)
        self.assertEqual(set(files), {'b.py'})
        self.assertEqual(files['b.py']['movedFrom'], f'{top}/a.py')
        key = files['b.py']['key']
        rv.apply(key, 'reject', None, scratch.expected(rv, key, 'reject'))
        self.assertEqual(sorted(os.listdir(top)), ['.git', 'a.py'])

    def test_a_moved_files_changes_are_accepted_and_rejected_one_by_one_and_the_move_whole(self):
        top = repo({'a.py': 'one\ntwo\nthree\nfour\n'})
        git(top, 'mv', 'a.py', 'b.py')
        write(top, {'b.py': 'ONE\ntwo\nthree\nFOUR\n'})
        rv = reviewed(top)
        key = listed(rv)['b.py']['key']
        self.assertEqual(counts(listed(rv)['b.py']), (2, 2))
        # Accept the first change: the second is all that is pending, the file still moved.
        first = {'leftStart': 0, 'leftEnd': 1, 'rightStart': 0, 'rightEnd': 1}
        entry = rv.apply(key, 'accept', first, scratch.expected(rv, key, 'accept'))
        file = listed(rv)['b.py']
        self.assertEqual((counts(file), file['movedFrom']), ((1, 1), f'{top}/a.py'))
        # Reject the second: the file as it is takes the old line back, at its new place.
        last = {'leftStart': 3, 'leftEnd': 4, 'rightStart': 3, 'rightEnd': 4}
        rv.apply(key, 'reject', last, scratch.expected(rv, key, 'reject'))
        self.assertEqual((top / 'b.py').read_text(), 'ONE\ntwo\nthree\nfour\n')
        self.assertIsNone(listed(rv)['b.py']['pending'])
        # Undone, the first change is pending again; the move, whole, is still Accept file's.
        rv.flip(entry['id'])
        self.assertEqual(counts(listed(rv)['b.py']), (1, 1))
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        self.assertIsNone(listed(rv)['b.py']['pending'])

    def test_a_rename_by_case_alone_is_put_back_under_its_old_name(self):
        top = repo({'Foo.py': 'foo\n'})
        if not os.path.exists(top / 'foo.py'):
            self.skipTest('the file system tells case apart')
        git(top, 'mv', 'Foo.py', 'foo.py')
        rv = reviewed(top)
        files = listed(rv)
        self.assertEqual(files['foo.py']['movedFrom'], f'{top}/Foo.py')
        key = files['foo.py']['key']
        rv.apply(key, 'reject', None, scratch.expected(rv, key, 'reject'))
        self.assertIn('Foo.py', os.listdir(top))
        self.assertNotIn('foo.py', os.listdir(top))


class Generated(unittest.TestCase):
    def test_marked_and_default_generated_files(self):
        files = {'.gitattributes': 'dist/** linguist-generated\nCargo.lock -linguist-generated\n',
                 'app.js': 'a\n', 'dist/b.js': 'b\n', 'yarn.lock': 'y\n', 'Cargo.lock': 'c\n',
                 'x.pb.go': '// Code generated by protoc-gen-go. DO NOT EDIT.\npackage x\n',
                 'notes.txt': 'notes\nDO NOT EDIT below\n'}
        top = repo(files)
        write(top, {name: text + 'more\n' for name, text in files.items() if name != '.gitattributes'})
        rv = reviewed(top)
        marked = {name for name, file in listed(rv).items() if file['isGenerated']}
        self.assertEqual(marked, {'dist/b.js', 'yarn.lock', 'x.pb.go'})
        generated = [file for name, file in listed(rv).items() if name in marked]
        entry = rv.apply_files([file['key'] for file in generated], 'accept',
                               {file['key']: file['signature'] for file in generated}, None, True)
        self.assertEqual((entry['generated'], entry['files']), (True, 3))
        left = {name for name, file in listed(rv).items() if file['pending']}
        self.assertEqual(left, {'app.js', 'Cargo.lock', 'notes.txt'})

    def test_banners(self):
        banners = [
            '// Code generated by protoc-gen-go. DO NOT EDIT.\npackage x',
            '# Generated by the protocol buffer compiler.  DO NOT EDIT!',
            '#\n# Autogenerated by Thrift Compiler (0.9.3)\n#\n# DO NOT EDIT UNLESS YOU ARE SURE',
            '/* eslint-disable */\n// THIS IS A GENERATED FILE, DO NOT EDIT',
            '/* !!! This is code generated by Prisma. Do not edit directly. !!! */',
            '#\n# This file is autogenerated by pip-compile with Python 3.11',
            '# This file is automatically @generated by Cargo.',
            '// Automatically generated file. Do not modify.',
        ]
        plain = ['line\nDO NOT EDIT below\n', '# DO NOT EDIT: managed by Terraform', '# Generated reports go to /tmp',
                 '#!/bin/sh\n# makes the generated files\nmake gen', 'import os\n']
        for text in banners:
            self.assertTrue(review.is_generated_banner(text), text)
        for text in plain:
            self.assertFalse(review.is_generated_banner(text), text)


class Overview(unittest.TestCase):
    def setUp(self):
        self.top = repo({'a.py': ''.join(f'a{n}\n' for n in range(1, 11)), 'b.py': 'b1\nb2\n'})
        write(self.top, {'a.py': ''.join(f'A{n}\n' if n in (3, 8) else f'a{n}\n' for n in range(1, 11)),
                         'b.py': 'b1\nB2\n'})
        self.rv = reviewed(self.top)

    def outline(self, *items):
        return self.rv.set_outline({'items': [{'title': title, 'blocks': [
            {'path': f'{self.top}/{path}', 'start': start, 'end': end, 'note': title} for path, start, end in blocks]}
            for title, blocks in items]})

    def states(self, shown):
        return [[(block['start'], block['state']) for block in item['blocks']] for item in shown['items']]

    def test_a_path_or_lines_the_review_has_not_are_refused(self):
        with self.assertRaises(review.Refusal) as refused:
            self.outline(('x', [('nope.py', 1, 1), ('b.py', 5, 9)]))
        self.assertIn('nope.py is not among', str(refused.exception))
        self.assertIn('has no lines 5-9', str(refused.exception))

    def test_blocks_follow_their_lines_and_leave_the_rest_uncovered(self):
        self.outline(('three', [('a.py', 3, 3)]), ('eight', [('a.py', 8, 8)]))
        write(self.top, {'a.py': 'new1\nnew2\n' + (self.top / 'a.py').read_text()})
        # Changed since, it is old, and the page shows it no more; its update is asked with its blocks so.
        self.assertTrue(self.rv.outline_shown()['isOld'])
        shown = self.rv.outline_shown(is_whole=True)
        self.assertEqual(self.states(shown), [[(5, 'pending')], [(10, 'pending')]])
        uncovered = {(os.path.basename(change['path']), change['start']) for change in shown['uncovered']}
        self.assertEqual(uncovered, {('a.py', 1), ('b.py', 2)})

    def test_an_items_accept_takes_its_blocks_alone_and_undoes_at_once(self):
        shown = self.outline(('three', [('a.py', 3, 3)]), ('eight', [('a.py', 8, 8)]))
        signatures = {file['key']: file['signature'] for file in self.rv.listing()['files']}
        entry = self.rv.apply_item(0, shown['time'], signatures)
        self.assertEqual(entry['item'], 'three')
        self.assertEqual(self.states(self.rv.outline_shown()), [[(3, 'accepted')], [(8, 'pending')]])
        self.rv.flip(entry['id'])
        self.assertEqual(self.states(self.rv.outline_shown()), [[(3, 'pending')], [(8, 'pending')]])

    def test_a_block_whose_lines_changed_is_stale(self):
        self.outline(('eight', [('a.py', 8, 8)]))
        write(self.top, {'a.py': (self.top / 'a.py').read_text().replace('A8', 'A8 again')})
        shown = self.rv.outline_shown(is_whole=True)
        self.assertEqual(self.states(shown), [[(8, 'stale')]])
        self.assertIn(8, [change['start'] for change in shown['uncovered']])

    def test_a_change_to_the_files_makes_it_old_but_the_pages_own_writes_do_not(self):
        self.outline(('three', [('a.py', 3, 3)]), ('b', [('b.py', 2, 2)]))
        # Reject b.py's change on the page, and Undo: the overview stays as new as it was.
        key = listed(self.rv)['b.py']['key']
        entry = self.rv.apply(key, 'reject', None, scratch.expected(self.rv, key, 'reject'))
        self.assertFalse(self.rv.outline_shown()['isOld'])
        self.rv.flip(entry['id'])
        self.assertFalse(self.rv.outline_shown()['isOld'])
        # A change of anyone's to the files: old, its items not shown, and Describe, not a turn's end, asks anew.
        write(self.top, {'b.py': 'b1\nB2 again\n'})
        shown = self.rv.outline_shown()
        self.assertEqual((shown['isOld'], shown['items'], shown['isAskedAtTurnEnd']), (True, [], False))
        # One kept before it saw the files never is.
        place = self.rv.folder / 'outline.json'
        place.write_text(json.dumps({k: v for k, v in json.loads(place.read_text()).items() if k != 'seen'}))
        self.assertFalse(self.rv.outline_shown()['isOld'])

    def test_the_ask_goes_as_a_comment_and_an_overview_answers_it(self):
        self.rv.describe()
        self.assertEqual(self.rv.asked_state(), 'draft')
        listing = self.rv.listing()
        self.assertEqual((listing['comments'], listing['threads']), ([], []))
        told = review.described(self.rv.comments(), self.rv)
        self.assertIn(f'--outline {self.rv.session}', told)
        self.outline(('three', [('a.py', 3, 3)]))
        self.assertIsNone(self.rv.asked_state())
        self.assertEqual(self.rv.comments(), [])

    def test_a_comment_on_an_item_quotes_it_and_is_answered_under_it(self):
        self.outline(('three', [('a.py', 3, 3)]), ('eight', [('a.py', 8, 8)]))
        said = self.rv.comment({'item': 1, 'title': 'eight', 'text': 'Why this one?'})
        thread = next(thread for thread in self.rv.threads() if thread['item'] == 'eight')
        self.assertEqual((thread['key'], thread['entries'][0]['text']), (None, 'Why this one?'))
        told = review.described(self.rv.comments(), self.rv)
        self.assertIn('The overview\'s item "eight"', told)
        self.assertIn(f'{self.top}/a.py:8-8 — eight', told)
        self.rv.post(review.shared('channel'))
        self.assertTrue(self.rv.answer(said['id'], 'Because.'))
        # A reply comes later than the answer it replies to: the thread is in the order of its times.
        time.sleep(0.01)
        self.rv.comment({'item': 1, 'title': 'eight', 'text': 'And?', 'thread': said['id']})
        thread = next(thread for thread in self.rv.threads() if thread['item'] == 'eight')
        self.assertEqual([entry['by'] for entry in thread['entries']], ['user', 'claude', 'user'])

    def test_the_page_asks_for_an_overview_while_changes_have_none(self):
        self.assertTrue(self.rv.needs_overview())
        asked = self.rv.describe_by_fork()
        # A question a fork with no tools answers: the JSON alone, the changes numbered in it.
        self.assertIn('opened with changes no overview covers', asked)
        self.assertIn('Answer with it as JSON alone', asked)
        self.assertNotIn(' --outline', asked)
        self.assertIn(f'=== {self.top}/a.py\n@@\n  1 | a1\n  2 | a2\n- (3) | a3\n+ 3 | A3\n', asked)
        self.assertIn(f'=== {self.top}/b.py\n@@\n  1 | b1\n- (2) | b2\n+ 2 | B2', asked)
        # Handed over with the question: Claude writes it, and nothing asks again meanwhile.
        self.assertEqual(self.rv.asked_state(), 'taken')
        self.assertFalse(self.rv.needs_overview())
        self.assertEqual(review.shared('channel').waiting(self.rv.sent), [])
        self.outline(('three', [('a.py', 3, 3)]), ('eight', [('a.py', 8, 8)]), ('b', [('b.py', 2, 2)]))
        self.assertIsNone(self.rv.asked_state())
        self.assertFalse(self.rv.needs_overview())
        # A change since that no block covers: asked again, as an update of the items written before, numbered,
        # with that change alone.
        write(self.top, {'a.py': (self.top / 'a.py').read_text().replace('a1\n', 'A1\n')})
        self.assertTrue(self.rv.needs_overview())
        asked = self.rv.describe_by_fork()
        for n, title in enumerate(['three', 'eight', 'b']):
            self.assertIn(f'[{n}] "{title}"', asked)
        self.assertIn('- | a1\n+ 1 | A1', asked)
        self.assertIn('as it was at the base commit', asked)
        self.assertNotIn(f'=== {self.top}/b.py', asked)

    def test_the_pages_describe_waiting_for_the_next_message_is_the_forks_to_answer(self):
        self.outline(('three', [('a.py', 3, 3)]), ('eight', [('a.py', 8, 8)]), ('b', [('b.py', 2, 2)]))
        self.rv.describe()
        self.assertEqual(self.rv.asked_state(), 'draft')
        asked = self.rv.describe_by_fork()
        # The user's ask, the items written before named, and gone from what waits for the next message.
        self.assertIn('The user asked on the redpen review page', asked)
        self.assertIn('"three"; "eight"; "b"', asked)
        self.assertEqual(self.rv.comments(), [])
        self.assertEqual(self.rv.asked_state(), 'taken')

    def test_an_ask_the_fork_brought_no_overview_for_is_asked_again(self):
        self.rv.describe_by_fork()
        self.assertEqual(self.rv.asked_state(), 'taken')
        self.rv.drop_ask()
        self.assertIsNone(self.rv.asked_state())
        self.assertTrue(self.rv.needs_overview())

    def test_an_ask_taken_long_ago_with_no_overview_is_asked_again(self):
        self.rv.describe_by_fork()
        self.assertEqual(self.rv.asked_state(), 'taken')
        # Its turn was cut short: Claude took it taken_minutes and more ago and wrote none.
        handed = self.rv.folder / 'handed.jsonl'
        then = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(time.time() - review.taken_minutes * 60 - 5))
        handed.write_text(''.join(json.dumps({**json.loads(line), 'time': then}) + '\n'
                                  for line in handed.read_text().splitlines()))
        self.assertIsNone(self.rv.asked_state())
        self.assertTrue(self.rv.needs_overview())

    def test_a_comment_on_an_item_the_overview_no_longer_has_is_refused(self):
        self.outline(('three', [('a.py', 3, 3)]))
        with self.assertRaises(review.Refusal) as refused:
            self.rv.comment({'item': 0, 'title': 'eight', 'text': 'Why?'})
        self.assertEqual(refused.exception.status, 409)


class SessionOverview(unittest.TestCase):
    """The overview of a session's review against the session's edits since: one they made old is not
    shown, and the next turn's end asks for one anew."""

    def setUp(self):
        self.top, self.who = repo({'a.py': 'a1\na2\n', 'b.py': 'b1\n'}), scratch.session()
        self.edit('a.py', 'A1\na2\n')
        self.edit('b.py', 'B1\n')
        self.rv = review.Review(self.who)

    def edit(self, name, text):
        scratch.hook('pre', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})
        write(self.top, {name: text})
        scratch.hook('post', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})

    def outline(self):
        # Blocks on the whole files: every change to them counts as covered.
        return self.rv.set_outline({'items': [{'title': 'both', 'blocks': [
            {'path': f'{self.top}/a.py'}, {'path': f'{self.top}/b.py'}]}]})

    def test_an_old_overview_is_asked_for_as_an_update_of_the_changes_since(self):
        self.rv.set_outline({'items': [{'title': 'a', 'text': 'A1', 'blocks': [{'path': f'{self.top}/a.py', 'start': 1, 'end': 1}]},
                                       {'title': 'b', 'blocks': [{'path': f'{self.top}/b.py'}]}]})
        self.edit('a.py', 'A1\nA2\n')
        asked = self.rv.describe_by_fork()
        # Its items numbered, where their lines are now; the change since alone, not b.py's, seen before.
        self.assertIn('"keep"', asked)
        self.assertIn(f'[0] "a": A1\n    {self.top}/a.py:1-1 (', asked)
        self.assertIn(f'=== {self.top}/a.py\n@@\n  1 | A1\n- | a2\n+ 2 | A2', asked)
        self.assertNotIn(f'=== {self.top}/b.py', asked)
        # The answer keeps b as it is and rewrites a in its place, with the line since.
        shown = self.rv.set_outline({'keep': [1], 'items': [{'title': 'a, both lines', 'replaces': 0,
                                                             'blocks': [{'path': f'{self.top}/a.py', 'start': 1, 'end': 2}]}]})
        self.assertEqual([item['title'] for item in shown['items']], ['a, both lines', 'b'])
        self.assertFalse(shown['isOld'])
        # A new one goes after them; numbers it does not have, or one kept and replaced, are refused.
        self.edit('b.py', 'B1\nB2\n')
        self.rv.describe_by_fork()
        shown = self.rv.set_outline({'keep': [0, 1], 'items': [{'title': 'b2', 'blocks': [{'path': f'{self.top}/b.py', 'start': 2, 'end': 2}]}]})
        self.assertEqual([item['title'] for item in shown['items']], ['a, both lines', 'b', 'b2'])
        for wrong in ({'keep': [3], 'items': []}, {'keep': [0], 'items': [{'title': 'x', 'replaces': 0, 'blocks': []}]}):
            with self.assertRaises(review.Refusal):
                self.rv.set_outline(wrong)

    def test_the_users_describe_asks_for_the_whole_anew(self):
        self.outline()
        self.edit('a.py', 'A1\nA2\n')
        self.rv.describe()
        asked = self.rv.describe_by_fork()
        self.assertNotIn('"keep"', asked)
        self.assertIn(f'=== {self.top}/b.py', asked)

    def test_an_overview_the_sessions_edits_made_old_is_not_shown_and_asked_for_anew(self):
        self.assertFalse(self.outline()['isOld'])
        self.assertFalse(self.rv.needs_overview())
        self.edit('a.py', 'A1\nA2\n')
        shown = self.rv.outline_shown()
        self.assertEqual((shown['isOld'], shown['items']), (True, []))
        self.assertTrue(self.rv.needs_overview())
        # Asked anew, naming the old one's items; its answer is shown.
        self.assertIn('"both"', self.rv.describe_by_fork())
        self.assertFalse(self.outline()['isOld'])

    def test_a_change_its_writer_left_out_is_not_asked_for_again(self):
        self.rv.set_outline({'items': [{'title': 'a', 'blocks': [{'path': f'{self.top}/a.py'}]}]})
        shown = self.rv.outline_shown()
        self.assertEqual([os.path.basename(change['path']) for change in shown['uncovered']], ['b.py'])
        self.assertFalse(self.rv.needs_overview())

    def test_the_reviews_reject_and_a_commit_leave_it_current(self):
        self.outline()
        key = listed(self.rv)['b.py']['key']
        self.rv.apply(key, 'reject', None, scratch.expected(self.rv, key, 'reject'))
        self.assertEqual((self.top / 'b.py').read_text(), 'b1\n')
        scratch.shell(self.who, self.top, 'git commit -qam a.py')
        shown = self.rv.outline_shown()
        self.assertEqual((shown['isOld'], len(shown['items'])), (False, 1))

    def test_an_edit_while_the_fork_writes_makes_its_overview_old(self):
        self.rv.describe_by_fork()
        self.edit('a.py', 'A1\nA2\n')
        self.assertTrue(self.outline()['isOld'])
        self.assertTrue(self.rv.needs_overview())

    def test_one_kept_before_edited_was_is_old_by_the_times_of_the_edits(self):
        place = self.rv.folder / 'outline.json'
        self.outline()
        kept = json.loads(place.read_text())
        del kept['edited']
        for when, is_old in (('2000-01-01T00:00:00.000+00:00', True), ('2999-01-01T00:00:00.000+00:00', False)):
            place.write_text(json.dumps({**kept, 'time': when}))
            self.assertEqual(self.rv.outline_shown()['isOld'], is_old)


class CommentDelivery(unittest.TestCase):
    """A comment no command of Claude's waits for reaches the session by its Claude Code mod: marked
    for it, counted for its prompt, and handed over by the prompt hook with that prompt."""

    def setUp(self):
        self.who = scratch.session()
        self.top = repo({'a.py': 'a\n'})
        write(self.top, {'a.py': 'A\n'})
        self.rv = review.Review(review.git_review(str(self.top), 'HEAD', self.who))
        self.key = listed(self.rv)['a.py']['key']
        self.mine = review.store / self.who / 'review'

    def comment(self, text):
        return self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'text': text})

    def counted(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            review.count_comments(self.who)
        return int(out.getvalue())

    def test_a_comment_still_waiting_is_reworded_and_one_sent_is_not(self):
        comment = self.comment('Why upper case?')
        self.rv.edit_comment(comment['id'], 'Why the upper case?')
        self.assertEqual([(c['id'], c['text']) for c in self.rv.comments()], [(comment['id'], 'Why the upper case?')])
        with self.assertRaises(review.Refusal) as refused:
            self.rv.edit_comment('gone', 'Too late.')
        self.assertEqual(refused.exception.status, 409)

    def test_the_mods_state_says_where_a_comment_goes(self):
        self.assertEqual(self.rv.listing()['delivery'], 'message')
        for state, delivery in (('idle', 'now'), ('busy', 'turn')):
            write(self.mine, {'mod-watcher': state})
            self.assertEqual(self.rv.listing()['delivery'], delivery)
        # The mod stopped: its word is old.
        os.utime(self.mine / 'mod-watcher', (time.time() - 60,) * 2)
        self.assertEqual(self.rv.listing()['delivery'], 'message')
        review.shared('channel').beat(self.rv.sent)
        self.assertEqual(self.rv.listing()['delivery'], 'now')

    def test_a_comment_nobody_waits_for_is_marked_counted_and_handed_with_the_mods_prompt(self):
        self.comment('Why?')
        self.rv.describe()
        mark = (self.mine / 'unwatched-comment').read_text()
        time.sleep(0.01)
        self.comment('And this?')
        self.assertNotEqual((self.mine / 'unwatched-comment').read_text(), mark)
        # The ask for an overview is the fork's, no comment.
        self.assertEqual(self.counted(), 2)
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': self.who}))), \
                contextlib.redirect_stdout(io.StringIO()) as told:
            review.prompt_hook()
        self.assertIn('Revise: And this?', told.getvalue())
        self.assertEqual(self.counted(), 0)
        self.assertEqual({entry['state'] for thread in self.rv.threads() for entry in thread['entries']}, {'taken'})

    def test_a_comment_keeps_which_copy_of_its_quote_it_is_on(self):
        made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'nth': 2, 'text': 'Why?'})
        self.assertEqual(made['nth'], 2)
        self.assertEqual([thread['nth'] for thread in self.rv.threads()], [2])
        # And the lines around it, which tell that copy from one added since.
        made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'nth': 0,
                                'before': '', 'after': 'Omega.', 'text': 'Here?'})
        self.assertEqual((made['before'], made['after']), ('', 'Omega.'))
        self.assertIn(('', 'Omega.'), [(thread.get('before'), thread.get('after')) for thread in self.rv.threads()])
        # What is no count of copies is not kept.
        for nth in (-1, True, '2'):
            made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'nth': nth, 'text': 'And?'})
            self.assertNotIn('nth', made)

    def test_the_listing_says_where_a_comment_stands_now_whose_lines_moved_or_are_gone(self):
        text = ['one', 'two', 'three', 'four', 'five']
        write(self.top, {'b.py': '\n'.join(text), 'same.py': 'x\ny\n'})
        git(self.top, 'add', 'same.py')
        git(self.top, 'commit', '-qm', 'same')
        rv = reviewed(self.top)
        key, same = listed(rv)['b.py']['key'], str(self.top / 'same.py')
        on = lambda start, end, before, after, **more: rv.comment({'key': key, 'side': 'disk', 'start': start, 'end': end, 'nth': 0,
                                                                   'quote': '\n'.join(text[start - 1:end]), 'before': before, 'after': after, 'text': '?', **more})['id']
        first, moved, gone = on(1, 1, '', 'two'), on(3, 4, 'two', 'five'), on(2, 2, 'one', 'three')
        accepted, whole = on(5, 5, 'four', '', side='base'), on(1, 5, '', '', isFile=True)
        untouched = rv.comment({'plain': same, 'start': 2, 'end': 2, 'quote': 'y', 'nth': 0, 'before': 'x', 'after': '', 'text': '?'})['id']
        standing = lambda: {thread['id']: thread.get('standing') for thread in reviewed(self.top).listing()['threads']}
        self.assertEqual(standing(), dict.fromkeys((first, moved, gone, accepted, whole, untouched)))
        write(self.top, {'b.py': '\n'.join(['one', 'three', 'four', 'more', 'five'])})
        # One made on the accepted text stands in the file as it is, as the page shows it.
        self.assertEqual(standing(), {first: None, moved: {'start': 2, 'end': 3, 'isGone': False}, gone: {'start': 1, 'end': 1, 'isGone': True},
                                      accepted: None, whole: None, untouched: None})
        # Each look tells it anew; what a comment was made on, which its session is told, stays.
        write(self.top, {'b.py': '\n'.join(['zero', *text]), 'same.py': 'w\nx\ny\n'})
        at = lambda line: {'start': line, 'end': line, 'isGone': False}
        self.assertEqual(standing(), {first: at(2), moved: {'start': 4, 'end': 5, 'isGone': False}, gone: at(3), accepted: at(6), whole: None, untouched: at(3)})
        self.assertEqual({thread['id']: thread['start'] for thread in rv.listing()['threads']},
                         {first: 1, moved: 3, gone: 2, accepted: 5, whole: 1, untouched: 2})

    def test_a_session_s_own_review_says_it_of_its_threads_too(self):
        top, who = repo({'a.py': 'a\nb\n'}), scratch.session()
        for text in ('a\nB\n', 'new\na\nB\n'):
            scratch.hook('pre', who, top, 'Edit', {'file_path': str(top / 'a.py')})
            write(top, {'a.py': text})
            scratch.hook('post', who, top, 'Edit', {'file_path': str(top / 'a.py')})
            rv = review.Review(who)
            if text.startswith('a'):
                rv.comment({'key': listed(rv)['a.py']['key'], 'side': 'disk', 'start': 2, 'end': 2, 'quote': 'B', 'text': '?'})
        self.assertEqual([thread['standing'] for thread in rv.listing()['threads']], [{'start': 3, 'end': 3, 'isGone': False}])

    def test_a_comment_keeps_a_long_quote_whole(self):
        quote = '\n'.join(f'<p>Line {n} of a long algorithm.</p>' for n in range(1, 200))
        made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 199, 'quote': quote, 'text': 'Why?'})
        self.assertGreater(len(quote), 4000)
        self.assertEqual((made['quote'], self.rv.threads()[-1]['quote']), (quote, quote))

    def test_a_comment_made_on_words_selected_in_a_rendered_doc_keeps_them(self):
        # Its lines are whole blocks': the words are what the doc underlines.
        made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'shown': '  two words ', 'text': 'Why?'})
        self.assertEqual(made['shown'], 'two words')
        self.assertEqual([thread['shown'] for thread in self.rv.threads()], ['two words'])
        # One made in the source, or on blank space alone, keeps none.
        for shown in (None, '   ', 7):
            made = self.rv.comment({'key': self.key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A', 'shown': shown, 'text': 'And?'})
            self.assertNotIn('shown', made)

    def test_a_comment_the_waiting_command_takes_is_not_marked(self):
        review.shared('channel').beat(self.rv.sent)
        self.comment('Why?')
        self.assertFalse((self.mine / 'unwatched-comment').exists())
        self.assertEqual(self.counted(), 0)


class Commit(unittest.TestCase):
    """Commit on the page: the session's accepted files alone, with the user's message, whatever else is
    staged; the message drafted for the page's ask."""

    def setUp(self):
        self.top, self.who = repo({'a.py': 'a1\n', 'b.py': 'b1\n', 'other.py': 'o1\n'}), scratch.session()
        self.edit('a.py', 'A1\n')
        self.edit('b.py', 'B1\n')
        self.rv = review.Review(self.who)
        key = listed(self.rv)['a.py']['key']
        self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))

    def edit(self, name, text):
        scratch.hook('pre', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})
        write(self.top, {name: text})
        scratch.hook('post', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})

    def tree(self):
        return self.rv.commit_plan()['trees'][0]

    def test_the_accepted_files_alone_are_committed_with_the_message(self):
        # Someone else's change, staged: it stays out of the commit, and staged.
        write(self.top, {'other.py': 'O1\n'})
        git(self.top, 'add', 'other.py')
        tree = self.tree()
        self.assertEqual([os.path.basename(f['path']) for f in tree['files']], ['a.py'])
        self.assertEqual([(os.path.basename(f['path']), f['why']) for f in tree['left']], [('b.py', 'still to review')])
        done = self.rv.commit(tree['top'], [f['path'] for f in tree['files']], 'Change a\n')
        self.assertEqual(git(self.top, 'log', '-1', '--format=%s').strip(), 'Change a')
        self.assertEqual(done['commit'], git(self.top, 'rev-parse', '--short=10', 'HEAD').strip())
        self.assertEqual(git(self.top, 'show', '--name-only', '--format=', 'HEAD').split(), ['a.py'])
        self.assertEqual(git(self.top, 'diff', '--cached', '--name-only').split(), ['other.py'])
        # Committed, a.py is no more to commit; nor, committed as it reads, once someone changed it since.
        self.assertEqual(self.tree()['files'], [])
        write(self.top, {'a.py': 'A1 theirs\n'})
        git(self.top, 'commit', '-qm', 'theirs', 'a.py')
        self.assertEqual([os.path.basename(f['path']) for f in self.tree()['left']], ['b.py'])

    def test_files_the_page_did_not_show_or_no_message_are_refused(self):
        top = self.tree()['top']
        for paths, message in (([f'{self.top}/b.py'], 'x'), ([f'{self.top}/a.py'], '  ')):
            with self.assertRaises(review.Refusal):
                self.rv.commit(top, paths, message)

    def test_a_commit_git_refuses_leaves_staged_only_what_was(self):
        hook = self.top / '.git' / 'hooks' / 'pre-commit'
        hook.write_text('#!/bin/sh\necho no >&2\nexit 1\n')
        hook.chmod(0o755)
        with self.assertRaises(review.Refusal) as refused:
            self.rv.commit(self.tree()['top'], [f'{self.top}/a.py'], 'Change a')
        self.assertIn('git commit failed: no', str(refused.exception))
        self.assertEqual(git(self.top, 'diff', '--cached', '--name-only').split(), [])

    def accept(self, name):
        key = listed(self.rv)[name]['key']
        self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))

    def test_the_message_is_drafted_for_the_ask_and_shown_with_the_plan(self):
        # No mod runs to draft it: nothing is asked, nor promised.
        plan = self.rv.ask_commit()
        self.assertEqual((plan['drafter'], plan['isDrafting']), (None, False))
        self.assertIsNone(self.rv.commit_question())
        write(review.store / self.who / 'review', {'mod-watcher': 'idle'})
        self.assertIsNone(self.rv.commit_question())
        plan = self.rv.ask_commit()
        self.assertEqual((plan['drafter'], plan['isDrafting']), ('Claude', True))
        top = self.tree()['top']
        asked = self.rv.commit_question()
        self.assertIn(f'=== {top} (branch ', asked)
        self.assertIn('Recent subjects:\n  base\nFiles:\n  ' + f'{self.top}/a.py +1 -1', asked)
        # The patch itself, of the files to commit alone.
        self.assertIn(f'=== {self.top}/a.py\n', asked)
        self.assertIn('+ 1 | A1', asked)
        self.assertNotIn(f'{self.top}/b.py\n', asked)
        self.rv.set_commit_draft({top: 'Change a\n'})
        self.assertEqual(self.tree()['draft'], 'Change a')
        self.assertFalse(self.rv.commit_plan()['isDrafting'])
        self.assertIsNone(self.rv.commit_question())
        # Opened again, the draft holds: nothing is asked. Redraft asks anew.
        self.assertFalse(self.rv.ask_commit()['isDrafting'])
        time.sleep(0.002)
        self.assertTrue(self.rv.ask_commit(is_redrafted=True)['isDrafting'])
        self.assertIsNotNone(self.rv.commit_question())
        # Of a.py alone: with b.py accepted too, it is no draft of what Commit takes, but shows at once, old,
        # while a new one is asked for.
        self.accept('b.py')
        self.assertEqual((self.tree()['draft'], self.tree()['isDraftOld']), ('Change a', True))
        time.sleep(0.002)
        self.assertTrue(self.rv.ask_commit()['isDrafting'])
        # Committed, the message is spent: none shows for the next commit.
        self.rv.set_commit_draft({top: 'Change a and b'})
        self.rv.commit(top, [f'{self.top}/a.py'], 'Change a and b')
        self.edit('b.py', 'B2\n')
        self.accept('b.py')
        self.assertIsNone(self.tree()['draft'])
        with self.assertRaises(review.Refusal):
            self.rv.set_commit_draft({'/nowhere': 'x'})

    def drafting(self):
        plan = self.rv.commit_plan()
        return plan['isDrafting'], plan['failedDraft']

    def test_an_ask_waits_three_minutes_at_most_or_till_the_mod_says_no_draft_came(self):
        write(review.store / self.who / 'review', {'mod-watcher': 'idle'})
        self.rv.ask_commit()
        self.assertEqual(self.drafting(), (True, None))
        # The mod's fork brought none: the ask waits no more, says why, and no fork is asked again.
        self.rv.fail_commit_draft('cancelled')
        self.assertEqual(self.drafting(), (False, 'cancelled'))
        self.assertIsNone(self.rv.commit_question())
        # An ask from long ago nothing answered (a mod that never drafts): it waits no more, whatever draft
        # came since, as the overview's, which answers no ask.
        old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=review.commit_draft_seconds)
        write(review.store / self.who / 'review', {'commit-ask.json': json.dumps({'time': old.isoformat()})})
        self.assertEqual(self.drafting(), (False, 'no answer in 3 minutes'))
        self.accept('b.py')
        self.rv.keep_overview_commit({self.tree()['top']: 'Change a'}, None)
        self.assertEqual((self.tree()['draft'], self.rv.ask_commit()['isDrafting']), ('Change a', False))

    def test_a_file_edited_elsewhere_too_is_left_out_and_committed_whole_once_named(self):
        # Another session's change after this one's, all accepted: the page takes it in, and it is not this
        # session's alone to commit.
        write(self.top, {'a.py': 'A1\nanother session\n'})
        self.rv.take_others_changes()
        tree = self.tree()
        self.assertEqual(tree['files'], [])
        left = {os.path.basename(f['path']): f for f in tree['left']}
        self.assertEqual((left['a.py']['why'], left['a.py']['all']['added'], left['a.py']['all']['removed']),
                         ('edited elsewhere', 2, 1))
        # With nothing of the session's alone to commit, nobody drafts, and no draft is asked: it would be of
        # no file.
        write(review.store / self.who / 'review', {'mod-watcher': 'idle'})
        plan = self.rv.ask_commit(is_redrafted=True)
        self.assertEqual((plan['drafter'], plan['isDrafting']), (None, False))
        # Ticked on the page, it is committed whole, the other session's change with it; one still to review
        # is not.
        with self.assertRaises(review.Refusal):
            self.rv.commit(tree['top'], [f'{self.top}/b.py'], 'Change b')
        self.rv.commit(tree['top'], [f'{self.top}/a.py'], 'Change a, and theirs')
        self.assertEqual(git(self.top, 'show', 'HEAD:a.py'), 'A1\nanother session\n')
        self.assertEqual([os.path.basename(f['path']) for f in self.tree()['left']], ['b.py'])

    def test_the_branch_says_where_a_push_goes(self):
        self.assertIsNone(self.tree()['upstream'])
        remote = scratch.home / f'remote-{self.who}.git'
        git(self.top, 'init', '-q', '--bare', str(remote))
        git(self.top, 'remote', 'add', 'origin', str(remote))
        git(self.top, 'push', '-q', '-u', 'origin', 'HEAD')
        self.assertEqual(self.tree()['upstream'], f"origin/{self.tree()['branch']}")

    def test_the_overview_drafts_the_message_commit_shows_once_its_files_are_reviewed(self):
        top = self.tree()['top']
        asked = self.rv.describe_by_fork()
        self.assertIn('draft the commit message of these changes', asked)
        self.assertIn(f'{self.top}/b.py +1 -1', asked)
        self.rv.set_outline({'items': [{'title': 'A and B', 'text': 't', 'blocks': [{'path': f'{self.top}/a.py'}]}],
                             'commit': {top: 'Change a and b', '/nowhere': 'x'}})
        # b.py is still to review: the draft is of both, shown old.
        self.assertEqual((self.tree()['draft'], self.tree()['isDraftOld']), ('Change a and b', True))
        self.accept('b.py')
        self.assertEqual((self.tree()['draft'], self.tree()['isDraftOld']), ('Change a and b', False))
        # The mod runs, and the draft holds: Commit asks for none.
        write(review.store / self.who / 'review', {'mod-watcher': 'idle'})
        self.assertFalse(self.rv.ask_commit()['isDrafting'])
        # A file changed since, and accepted: the draft is not of it as it reads.
        self.edit('b.py', 'B2\n')
        self.accept('b.py')
        self.assertEqual(len(self.tree()['files']), 2)
        self.assertEqual((self.tree()['draft'], self.tree()['isDraftOld']), ('Change a and b', True))
        # An answer with no draft, or a broken one, keeps the overview.
        self.assertEqual(len(self.rv.set_outline({'items': [{'title': 'A', 'text': 't'}], 'commit': 'x'})['items']), 1)


class GitCommit(unittest.TestCase):
    """Commit on a git review's page: the files whose changes are all accepted, whoever made them, with the
    user's message, none drafted; in the scope alone."""

    def setUp(self):
        self.top = repo({'a.md': 'a1\n', 'b.md': 'b1\n'})
        write(self.top, {'a.md': 'A1\n', 'b.md': 'B1\n'})
        self.rv = reviewed(self.top)
        self.accept('a.md')

    def accept(self, name):
        key = listed(self.rv)[name]['key']
        self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))

    def test_the_accepted_files_alone_are_committed_with_the_message(self):
        plan = self.rv.ask_commit()
        tree = plan['trees'][0]
        self.assertEqual((plan['drafter'], plan['isDrafting']), (None, False))
        self.assertEqual([os.path.basename(f['path']) for f in tree['files']], ['a.md'])
        self.assertEqual([(os.path.basename(f['path']), f['why']) for f in tree['left']], [('b.md', 'still to review')])
        self.rv.commit(tree['top'], [f['path'] for f in tree['files']], 'Change a\n')
        self.assertEqual(git(self.top, 'log', '-1', '--format=%s').strip(), 'Change a')
        self.assertEqual(git(self.top, 'show', '--name-only', '--format=', 'HEAD').split(), ['a.md'])
        # Committed, it is no more to commit: the review follows HEAD, and the file left it.
        self.assertEqual(self.rv.commit_plan()['trees'][0]['files'], [])
        self.assertNotIn('a.md', listed(self.rv))

    def test_the_session_that_ran_it_drafts_the_message_while_its_mod_runs(self):
        who = scratch.session()
        rv = review.Review(review.git_review(str(self.top), 'HEAD', who))
        # No mod runs for it: nothing is asked.
        self.assertIsNone(rv.ask_commit()['drafter'])
        write(review.store / who / 'review', {'mod-watcher': 'idle'})
        plan = rv.ask_commit()
        self.assertEqual((plan['drafter'], plan['isDrafting']), ('Claude', True))
        # Its own record names the review for its mod, which asks the question of a fork of the session.
        self.assertIn(rv.session, json.loads((review.store / who / 'review/git-commit-asks.json').read_text()))
        question = rv.commit_question()
        self.assertIn('whoever made them', question)
        self.assertIn(f'{self.top}/a.md', question)
        rv.set_commit_draft({str(self.top): 'Change a'})
        self.assertEqual(rv.commit_plan()['trees'][0]['draft'], 'Change a')

    def test_a_scoped_review_commits_in_its_scope_alone(self):
        self.rv.set_scope([f'{self.top}/b.md'])
        self.accept('b.md')
        self.assertEqual([os.path.basename(f['path']) for f in self.rv.commit_plan()['trees'][0]['files']], ['b.md'])
        with self.assertRaises(review.Refusal):
            self.rv.commit(str(self.top), [f'{self.top}/a.md'], 'Change a')


class GitFollowsHead(unittest.TestCase):
    """A git review against HEAD on a branch follows HEAD: carried over a commit made on top, under the
    same name, what the commit took leaving it and what was accepted of the rest staying accepted."""

    def setUp(self):
        self.top = repo({'a.md': 'a1\n', 'b.md': 'b1\n', 'c.md': 'c1\n'})
        write(self.top, {'a.md': 'A1\n', 'b.md': 'B1\n', 'c.md': 'C1\n'})
        self.rv = reviewed(self.top)
        for name in ('a.md', 'c.md'):
            key = listed(self.rv)[name]['key']
            self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))

    def assertCarried(self, rv):
        self.assertEqual(rv.session, self.rv.session)
        self.assertEqual(rv.git['base'], git(self.top, 'rev-parse', 'HEAD').strip())
        files = listed(rv)
        self.assertEqual(set(files), {'b.md', 'c.md'})
        self.assertEqual((files['b.md']['pending'] is not None, files['c.md']['pending']), (True, None))

    def test_a_commit_made_on_top_carries_it_as_the_command_runs_again(self):
        git(self.top, 'commit', '-qm', 'a', 'a.md')
        self.assertCarried(reviewed(self.top))

    def test_the_pages_commit_carries_it_at_once(self):
        self.rv.commit(str(self.top), [f'{self.top}/a.md'], 'Change a')
        self.assertCarried(review.Review(self.rv.session))

    def test_the_pages_commit_holds_the_lock_for_the_records_alone_not_while_its_hook_runs(self):
        hook, mark = self.top / '.git/hooks/pre-commit', self.top / '.git/hook-runs'
        hook.write_text(f'#!/bin/sh\ntouch "{mark}"\nwhile [ -e "{mark}" ]; do sleep 0.05; done\n')
        hook.chmod(0o755)
        lock, done = threading.Lock(), []
        commit = threading.Thread(target=lambda: done.append(self.rv.commit(str(self.top), [f'{self.top}/a.md'], 'Change a', lock=lock)))
        commit.start()
        for _ in range(200):
            if mark.exists():
                break
            time.sleep(0.05)
        self.assertTrue(mark.exists())
        # Another request, a page's poll say, has the lock while the hook runs.
        is_free = lock.acquire(timeout=2)
        if is_free:
            lock.release()
        mark.unlink()
        commit.join(20)
        self.assertTrue(is_free)
        self.assertEqual(done[0]['subject'], 'Change a')
        self.assertCarried(review.Review(self.rv.session))

    def polled(self, query=''):
        """The page's poll of its file list."""
        answer = io.BytesIO()
        h = mock.Mock(path=f'/api/{self.rv.session}/files{query}', command='GET', wfile=answer, server=mock.Mock(locks={}))
        review.respond(h, 'GET')
        return json.loads(answer.getvalue())

    def searched(self):
        """Waits for the search for the review's files that a poll started behind it."""
        for _ in range(100):
            if self.rv.session not in review.KINDS['git'].searching:
                break
            time.sleep(0.05)

    def names(self):
        return {file['path'].rsplit('/', 1)[1] for file in self.polled()['files']}

    def test_an_open_page_follows_a_commit_made_meanwhile(self):
        self.polled()
        self.searched()
        git(self.top, 'commit', '-qm', 'a', 'a.md')
        self.polled()
        self.searched()
        self.assertCarried(review.Review(self.rv.session))
        self.assertEqual(self.names(), {'b.md', 'c.md'})

    def test_an_open_page_follows_a_commit_made_before_the_code_was_loaded_anew(self):
        kind = review.KINDS['git']
        self.polled()
        self.searched()
        git(self.top, 'commit', '-qm', 'a', 'a.md')
        # What loading the code anew leaves of the HEADs the polls found; the search every few seconds is not due.
        kind.heads_seen.clear()
        self.polled()
        self.searched()
        self.assertCarried(review.Review(self.rv.session))

    def test_an_open_page_finds_a_file_changed_since_it_loaded_quietly(self):
        kind = review.KINDS['git']
        self.polled()
        self.searched()
        write(self.top, {'d.md': 'd1\n'})
        # Not before the next search is due.
        self.assertFalse(self.polled()['isScanning'])
        self.searched()
        self.assertEqual(self.names(), {'a.md', 'b.md', 'c.md'})
        with mock.patch.object(kind, 'search_gap', 0):
            self.assertFalse(self.polled()['isScanning'])
        self.searched()
        self.assertEqual(self.names(), {'a.md', 'b.md', 'c.md', 'd.md'})

    def test_a_page_that_was_away_has_its_files_found_at_once(self):
        self.polled()
        self.searched()
        write(self.top, {'d.md': 'd1\n'})
        self.polled('?away=1')
        self.searched()
        self.assertEqual(self.names(), {'a.md', 'b.md', 'c.md', 'd.md'})

    def test_a_scoped_review_has_git_look_in_its_scope_alone(self):
        kind = review.KINDS['git']
        write(self.top, {'docs/e.md': 'e1\n', 'tools/.cache/f.json': '{}\n', '[x]/g.md': 'g1\n'})
        self.rv.set_scope([f'{self.top}/docs', f'{self.top}/[x]'])
        self.polled('?away=1')
        self.searched()
        record = {os.path.relpath(file['path'], self.top) for _, file in self.rv.entries()}
        # Its scope's files were found, a bracket in a name taken as it is; nothing outside it was looked at.
        self.assertTrue({'docs/e.md', '[x]/g.md'} <= record)
        self.assertNotIn('tools/.cache/f.json', record)
        self.assertEqual(kind.pathspecs(self.top, None), None)
        self.assertEqual(kind.pathspecs(self.top, [str(self.top)]), None)
        self.assertEqual(kind.pathspecs(self.top, ['/elsewhere']), [])
        # Show all: the whole work tree again.
        self.rv.set_scope([])
        self.polled('?away=1')
        self.searched()
        self.assertIn('tools/.cache/f.json', {os.path.relpath(file['path'], self.top) for _, file in self.rv.entries()})

    def test_a_scope_in_a_submodule_has_git_look_in_the_submodule(self):
        kind = review.KINDS['git']
        sub = self.top / 'third_party/sub'
        sub.mkdir(parents=True)
        (sub / '.git').write_text('gitdir: elsewhere\n')
        self.assertEqual(kind.pathspecs(self.top, [f'{sub}/x/y.md']),
                         [':(literal)third_party/sub/x/y.md', ':(literal)third_party/sub'])
        self.assertEqual(kind.pathspecs(sub, [f'{sub}/x/y.md']), [':(literal)x/y.md'])

    def test_the_head_a_poll_reads_moves_with_a_commit_and_asks_git_only_then(self):
        head = review.head_commit(self.top)
        self.assertEqual(head, git(self.top, 'rev-parse', 'HEAD').strip())
        with mock.patch.object(review, 'git', side_effect=AssertionError('git asked')):
            self.assertEqual(review.head_commit(self.top), head)
        git(self.top, 'commit', '-qm', 'a', 'a.md')
        self.assertEqual(review.head_commit(self.top), git(self.top, 'rev-parse', 'HEAD').strip())
        git(self.top, 'checkout', '-q', '--detach', head)
        self.assertEqual(review.head_commit(self.top), head)


class Revisions(unittest.TestCase):
    """A review of two revisions, a PR's: the head's texts kept in the record, Accept marking a change
    reviewed, nothing to reject into nor to commit, and what was accepted kept as the PR gets commits."""

    def setUp(self):
        self.top = repo({'a.md': 'a1\nshared\n', 'b.md': 'b1\n', 'gone.md': 'g\n', 'long.md': ''.join(f'l{n}\n' for n in range(1, 21))})
        self.base = git(self.top, 'rev-parse', 'HEAD').strip()
        self.head = self.committed({'a.md': 'A1\nshared\n', 'b.md': 'B1\n', 'new.md': 'n\n', 'gone.md': None})
        self.rv = self.reviewed(self.head)

    def committed(self, files, on=None):
        """A commit of the files on the PR's branch (on its last commit), the work tree left at the base."""
        git(self.top, 'checkout', '-q', on or self.base, '-B', 'pr')
        write(self.top, files)
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'pr')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', self.base)
        return head

    def reviewed(self, head):
        return review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, head, 'me/docs#7', ''))

    def test_the_index_has_it_active_from_when_it_was_made(self):
        row = next(row for row in review.listed_reviews()['rows'] if row['href'] == f's/{self.rv.session}/')
        self.assertLess(time.time() - row['when'], 60)

    def accept(self, name):
        key = listed(self.rv)[name]['key']
        self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))

    def test_its_files_are_the_heads_accept_marks_them_reviewed_and_nothing_is_rejected_or_committed(self):
        files = listed(self.rv)
        self.assertEqual(set(files), {'a.md', 'b.md', 'new.md', 'gone.md'})
        self.assertEqual((files['new.md']['isNew'], files['gone.md']['isGone']), (True, True))
        self.assertEqual(self.rv.opened(files['a.md']['key'])['texts']['disk']['text'], 'A1\nshared\n')
        listing = self.rv.listing()
        self.assertEqual((listing['title'], listing['canReject'], listing['canCommit'], listing['hasTree']), ('me/docs#7', False, False, False))
        self.accept('a.md')
        self.assertIsNone(listed(self.rv)['a.md']['pending'])
        key = files['b.md']['key']
        with self.assertRaises(review.Refusal):
            self.rv.apply(key, 'reject', None, scratch.expected(self.rv, key, 'reject'))
        self.assertEqual(self.rv.commit_plan()['trees'], [])
        # The work tree, at the base, is never read nor written.
        self.assertEqual((self.top / 'a.md').read_text(), 'a1\nshared\n')

    def test_a_new_head_of_the_pr_keeps_what_was_accepted(self):
        self.accept('a.md')
        head = self.committed({'b.md': 'B2\n', 'new.md': None}, on=self.head)
        rv = self.reviewed(head)
        self.assertEqual(rv.session, self.rv.session)
        files = listed(rv)
        # a.md is as accepted; b.md shows its new text; new.md, gone from the head, left the review.
        self.assertEqual(set(files), {'a.md', 'b.md', 'gone.md'})
        self.assertIsNone(files['a.md']['pending'])
        self.assertEqual(rv.opened(files['b.md']['key'])['texts']['disk']['text'], 'B2\n')

    def github_data(self):
        """The PR's comments as GitHub's API lists them, each diff hunk ending at the line it is on: a thread on
        a.md's head (a comment and a reply), one on gone.md's base, one of a pending review, and one resolved."""
        line = lambda id, path, side, line, body, hunk, reply=None, review=1: {
            'id': id, 'path': path, 'side': side, 'line': line, 'original_line': line, 'body': body, 'diff_hunk': hunk,
            'in_reply_to_id': reply, 'pull_request_review_id': review, 'user': {'login': 'ana'}, 'html_url': f'https://github.com/me/docs/pull/7#r{id}',
            'created_at': f'2026-12-01T10:0{id % 10}:00Z'}
        return {'review': [line(11, 'a.md', 'RIGHT', 1, 'Why upper case?', '@@ -1,2 +1,2 @@\n-a1\n+A1'),
                           line(12, 'a.md', 'RIGHT', 1, 'Agreed.', '@@ -1,2 +1,2 @@\n-a1\n+A1', reply=11),
                           line(13, 'gone.md', 'LEFT', 1, 'Keep this one.', '@@ -1 +0,0 @@\n-g'),
                           line(14, 'b.md', 'RIGHT', 1, 'Not posted yet.', '@@ -1 +1 @@\n-b1\n+B1', review=2),
                           line(15, 'b.md', 'RIGHT', 1, 'Settled.', '@@ -1 +1 @@\n-b1\n+B1')],
                'issue': [], 'reviews': [{'id': 2, 'state': 'PENDING'}]}

    def test_an_outdated_thread_on_github_says_its_lines_are_gone_where_they_were_deleted_with_nothing_put_there(self):
        note = lambda words: f'<p>\n{words}\n</p>\n'
        long = [f'l{n}\n' for n in range(1, 21)]
        text = lambda *notes, edited='l10\n': ''.join(long[:5] + list(notes) + long[5:9] + [edited] + long[10:])
        made_on = self.committed({'long.md': text(note('first'), note('second'))}, on=self.head)
        # The first of the two notes deleted since, the second moved up into its lines; and l10 reworded.
        rv = self.reviewed(self.committed({'long.md': text(note('second'), edited='l10 reworded\n')}, on=made_on))
        said = lambda id, start, line, hunk, commit=made_on: {
            'id': id, 'path': 'long.md', 'side': 'RIGHT', 'line': None, 'original_line': line, 'original_start_line': start,
            'original_commit_id': commit, 'diff_hunk': '@@ -1 +1 @@\n' + '\n'.join(f'+{each}' for each in hunk), 'body': 'Why?',
            'user': {'login': 'ana'}, 'created_at': f'2026-12-01T10:0{id % 10}:00Z'}
        write(rv.folder, {'github.json': json.dumps({'checked': time.time(), 'threads': [], 'data': {'issue': [], 'reviews': [], 'review': [
            said(21, 6, 8, ['<p>', 'first', '</p>']), said(22, None, 7, ['first']), said(23, None, 16, ['l10']),
            said(24, 9, 11, ['<p>', 'second', '</p>']), said(25, None, 7, ['first'], '0' * 40)]}})})
        rv.source.add_drafts({'comments': [{'thread': 'gh-21', 'text': 'Dropped.'}]})
        threads = rv.listing()['threads']
        self.assertEqual({thread['id']: thread.get('isGone') for thread in threads if thread['id'].startswith('gh-')},
                         # Reworded, still there, or on a commit the clone has not: nothing is said.
                         {'gh-21': True, 'gh-22': True, 'gh-23': None, 'gh-24': None, 'gh-25': None})
        # On the line they stood under, l5, not at the other note, which begins as the first did; the others on their own.
        self.assertEqual({thread['id']: (thread['start'], thread['end']) for thread in threads if thread['id'].startswith('gh-')},
                         {'gh-21': (5, 5), 'gh-22': (5, 5), 'gh-23': (16, 16), 'gh-24': (9, 11), 'gh-25': (7, 7)})
        # The reply drafted to one, on the same lines, says so too.
        self.assertEqual([(thread.get('isGone'), thread['start'], thread['end']) for thread in threads if thread.get('replyTo')], [(True, 5, 5)])
        # A commit the clone has not is asked of git once.
        with git_asked() as asked:
            rv.listing()
        self.assertEqual([args for args in asked if 'cat-file' in args], [])

    def test_a_draft_whose_thread_was_answered_and_resolved_on_github_since_leaves_the_drafts(self):
        cache = lambda data, resolved: write(self.rv.folder, {'github.json': json.dumps(
            {'data': data, 'checked': time.time(), 'threads': [{'id': 'T11', 'root': 11, 'resolved': resolved}]})})
        data = self.github_data()
        cache(data, False)
        [(draft, _)] = self.rv.source.add_drafts({'comments': [{'thread': 'gh-11', 'text': 'Lowered.'}]})
        drafted = lambda: [c['id'] for c, _ in self.rv.source.drafted()]
        # Resolved there with nothing said since the draft: it stays.
        cache(data, True)
        self.assertEqual((drafted(), self.rv.source.forge.settled()), ([draft['id']], {'gh-11': '2026-12-01T10:02:00Z'}))
        # Said in after it, in other words, and resolved: overtaken; open again, it is a draft again.
        later = {**data['review'][1], 'id': 16, 'body': 'Fixed, thanks.', 'created_at': '2999-01-01T10:00:00Z'}
        cache({**data, 'review': data['review'] + [later]}, True)
        self.assertEqual((drafted(), self.rv.listing()['toPush']), ([], 0))
        cache({**data, 'review': data['review'] + [later]}, False)
        self.assertEqual(drafted(), [draft['id']])

    def test_a_thread_on_github_the_agent_answered_waits_for_the_user_and_only_an_accepted_reply_is_pushed(self):
        write(self.rv.folder, {'github.json': json.dumps({'data': self.github_data(), 'checked': time.time(),
                                                          'threads': [{'id': 'T11', 'root': 11, 'resolved': False}]})})
        [(reply, _), (note, _)] = self.rv.source.add_drafts({'comments': [{'thread': 'gh-11', 'text': 'Lowered.'}, {'path': 'a.md', 'start': 1, 'text': 'A note.'}]})
        thread = lambda: next(each for each in self.rv.listing()['threads'] if each['id'] == 'gh-11')
        self.assertEqual((thread()['hasUnacceptedReply'], 'isResolvedHere' in thread()), (True, False))
        github, sent = review.shared('github'), []
        pushed = lambda *args, **more: sent.append([c['id'] for c in args[3]]) or {'plan': [], 'pushed': {}, 'review': None, 'url': '', 'error': None}
        with mock.patch.object(github, 'push', pushed):
            self.rv.source.push(threading.Lock())
            self.rv.accept_draft(reply['id'])
            self.rv.source.push(threading.Lock())
        self.assertEqual(sent, [[], [reply['id']]])
        self.assertEqual('hasUnacceptedReply' in thread(), False)

    def test_the_prs_comments_on_github_are_threads_of_their_own_each_answered_by_a_draft(self):
        write(self.rv.folder, {'github.json': json.dumps({'data': self.github_data(), 'checked': time.time(),
                                                          'threads': [{'id': 'T15', 'root': 15, 'resolved': True, 'by': 'ana'}]})})
        threads = {thread['id']: thread for thread in self.rv.listing()['threads']}
        # The resolved one too, said so, which the page hides till asked; not the pending review's.
        self.assertEqual({id: thread['isResolved'] for id, thread in threads.items()}, {'gh-11': False, 'gh-13': False, 'gh-15': True})
        on_a, on_gone = threads['gh-11'], threads['gh-13']
        self.assertEqual((on_a['side'], on_a['start'], on_a['end'], on_a['quote'], on_a['origin']), ('disk', 1, 1, 'A1', 'GitHub'))
        self.assertEqual([(entry['by'], entry['author'], entry['text']) for entry in on_a['entries']],
                         [('github', 'ana', 'Why upper case?'), ('github', 'ana', 'Agreed.')])
        self.assertEqual((on_gone['side'], on_gone['quote'], on_gone['key']), ('orig', 'g', listed(self.rv)['gone.md']['key']))
        # A reply in one is a draft at the thread's lines, under it, linked to the thread on GitHub.
        self.assertTrue(on_a['canReply'])
        reply = self.rv.comment({'key': on_a['key'], 'side': 'disk', 'start': 2, 'end': 2, 'text': 'Me too.', 'thread': 'gh-11'})
        listing = self.rv.listing()
        ids = [each['id'] for each in listing['threads']]
        self.assertEqual(ids.index(reply['id']), ids.index('gh-11') + 1)
        draft = next(each for each in listing['threads'] if each['id'] == reply['id'])
        self.assertEqual([draft.get(name) for name in ('start', 'quote', 'goesTo', 'replyTo', 'replyToAuthor', 'lineUrl', 'inText')],
                         [1, 'A1', 'GitHub', 'gh-11', 'ana', 'https://github.com/me/docs/pull/7#r11', None])
        self.assertIn('a.md:1, a reply in its thread on GitHub](https://github.com/me/docs/pull/7#r11)', self.rv.source.drafts_text()['text'])
        # A push adds it to its thread in your pending review, by GitHub's id of the thread; one in a
        # thread GitHub has not named (asked with no token) is left, saying why.
        other = self.rv.comment({'key': on_gone['key'], 'side': 'orig', 'start': 1, 'end': 1, 'text': 'Kept.', 'thread': 'gh-13'})
        cache = review.read_json(self.rv.folder / 'github.json', {})
        write(self.rv.folder, {'github.json': json.dumps({**cache, 'threads': cache['threads'] + [{'id': 'T11', 'root': 11, 'resolved': False}]})})
        reviews = '/repos/me/docs/pulls/7/reviews'
        answered = {'data': {'addPullRequestReviewThreadReply': {'comment': {'fullDatabaseId': '601'}}}}
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 50, 'node_id': 'R50'},
                                 ('GET', f'{reviews}/50/comments'): [], ('POST', '/graphql'): answered})
        with patches[0], patches[1]:
            got = self.rv.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['error']), (1, None))
        self.assertIn('GitHub has not named its thread yet', got['left'][0])
        made, replied = [call[2] for call in self.calls if call[0] == 'POST']
        self.assertEqual(made['comments'], [])
        self.assertEqual(replied['variables'], {'r': 'R50', 't': 'T11', 'b': 'Me too.'})
        kept = {c['id']: c for c in self.rv.source.drafts()['comments']}
        self.assertEqual(kept[reply['id']]['pushed'], {'review': 50, 'body': 'Me too.', 'id': 601})
        self.assertNotIn('pushed', kept[other['id']])

    def test_the_page_loading_asks_github_for_them_behind_it(self):
        github = review.shared('github')
        with mock.patch.object(github, 'fetch', return_value={'data': self.github_data(), 'checked': time.time()}) as fetched:
            self.rv.source.on_page_load(None)
            for _ in range(100):
                if self.rv.session not in review.KINDS['revisions'].fetching:
                    break
                time.sleep(0.02)
        self.assertEqual(fetched.call_args.args[:2], ('me/docs', 7))
        self.assertIn('gh-11', {thread['id'] for thread in self.rv.listing()['threads']})

    def test_a_prs_listing_says_where_it_is_on_github_and_each_file_its_place_among_the_prs_files(self):
        listing = self.rv.listing()
        self.assertEqual((listing['prUrl'], listing['prFilesUrl']),
                         ('https://github.com/me/docs/pull/7', f'https://github.com/me/docs/pull/7/files/{self.head}'))
        anchor = f"diff-{hashlib.sha256(b'a.md').hexdigest()}"
        self.assertEqual(listed(self.rv)['a.md']['prAnchor'], anchor)
        # GitHub was not asked yet: nothing of the PR's title, state or author.
        self.assertFalse({'prTitle', 'prState', 'prAuthor'} & set(listing))
        # Copy's link of the file is that place among the PR's files as they are now.
        links = [option['text'] for option in review.copy_options(str(self.top / 'a.md'), self.rv.source.listing_extra(), self.rv.source.forge) if option['id'] == 'pr']
        self.assertEqual(links, [f'https://github.com/me/docs/pull/7/files#{anchor}'])
        # Two revisions that are no PR's have none of it.
        plain = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, None, '')).listing()
        self.assertFalse('prUrl' in plain or any('prAnchor' in file for file in plain['files']))

    def test_what_github_said_of_the_pr_is_in_its_listing(self):
        said = {'title': 'Upper case', 'state': 'draft', 'author': 'ana', 'head': self.head}
        write(self.rv.folder, {'github.json': json.dumps({'data': {**self.github_data(), 'pr': said}, 'checked': time.time()})})
        listing = self.rv.listing()
        self.assertEqual((listing['prTitle'], listing['prState'], listing['prAuthor']), ('Upper case', 'draft', 'ana'))

    def test_a_pr_with_commits_the_review_has_not_is_said_to_be_behind(self):
        def told(head, fetched):
            said = {'title': 'T', 'state': 'open', 'author': 'ana', 'head': head}
            write(self.rv.folder, {'github.json': json.dumps({'data': {**self.github_data(), 'pr': said}, 'checked': time.time(), 'fetched': fetched})})
            return self.rv.listing().get('prBehind')
        self.assertIsNone(told(self.head, time.time() + 60))
        self.assertIs(told('f' * 40, time.time() + 60), True)
        # Asked before the review was made, GitHub says nothing of it: the review may be of the newer head.
        self.assertIsNone(told('f' * 40, time.time() - 3600))

    def test_behind_pressed_brings_the_review_up_to_the_pr_as_github_has_it_and_what_was_accepted_stays(self):
        github, revisions = review.shared('github'), review.KINDS['revisions']
        self.accept('a.md')
        newer = self.committed({'b.md': 'B2\n', 'new.md': None}, on=self.head)
        # GitHub's repository, as git reaches it: the PR has a commit more, and the branch it is for went on.
        git(self.top, 'update-ref', 'refs/pull/7/head', newer)
        git(self.top, 'update-ref', 'refs/heads/main', self.committed({'c.md': 'c\n'}))
        hub = self.top.parent / f'{self.top.name}-hub'
        git(self.top, 'clone', '-q', '--mirror', str(self.top), str(hub))
        git(self.top, 'config', f'url.{hub}.insteadOf', 'https://github.com/me/docs.git')
        self.assertEqual(revisions.remote_of(str(self.top), 'me/docs'), 'https://github.com/me/docs.git')
        told = lambda **pr: {'data': {**self.github_data(), 'pr': {'title': 'T', 'state': 'open', 'author': 'ana', 'head': newer, **pr}},
                             'fetched': time.time() + 60, 'error': None}
        with mock.patch.object(github, 'fetch', return_value=told(base='main')):
            self.assertIs(self.rv.listing().get('prBehind'), None)
            got = self.rv.source.catch_up(threading.Lock())
        # With the head it was of before, for the page to show what changed since.
        self.assertEqual(got, {'head': newer, 'isMoved': True, 'at': newer[:7], 'left': {'id': self.head}})
        # Of the merge base, which the branch going on left where it was, and the PR's head now.
        rv = review.Review(self.rv.session)
        self.assertEqual([rv.source.info()[name] for name in ('base', 'head')], [self.base, newer])
        files = listed(rv)
        self.assertEqual(set(files), {'a.md', 'b.md', 'gone.md'})
        self.assertIsNone(files['a.md']['pending'])
        self.assertEqual(rv.opened(files['b.md']['key'])['texts']['disk']['text'], 'B2\n')
        self.assertIsNone(rv.listing().get('prBehind'))
        # Pressed again, nothing moved; a branch GitHub does not name, or git does not find, is said.
        pushed = told(base='main')
        pushed['data']['pushes'] = [{'commit': newer, 'time': f'{time.gmtime().tm_year}-12-18T12:00:00Z'}]
        with mock.patch.object(github, 'fetch', return_value=pushed):
            self.assertEqual(rv.source.catch_up(threading.Lock()), {'head': newer, 'isMoved': False, 'at': 'the Dec 18 push'})
        for pr, why in (({}, 'GitHub did not say which branch'), ({'base': 'gone'}, 'git could not fetch gone from https://github.com/me/docs.git')):
            with mock.patch.object(github, 'fetch', return_value=told(**pr)), self.assertRaises(review.Refusal) as refused:
                rv.source.catch_up(threading.Lock())
            self.assertIn(why, str(refused.exception))
        # The clone's own remote of that repository is fetched from by its name.
        git(self.top, 'remote', 'add', 'hub', 'git@github.com:me/docs.git')
        self.assertEqual(revisions.remote_of(str(self.top), 'me/docs'), 'hub')

    def versions_told(self, head, pushes, reviews=(), comments=()):
        """What GitHub said of the PR last, as the record keeps it: its head, the pushes to its branch ({commit:
        the day of December}, the newest first; the first was the PR's own, opened that day), and the reviews
        submitted, each (id, whose, its commit, its day)."""
        days = list(pushes.values())
        pr = {'title': 'T', 'state': 'open', 'author': 'ana', 'head': head, 'base': 'main', 'branch': 'pr', 'repo': 'me/docs',
              'opened': f'2026-12-{days[-1]:02}T12:30:00Z'}
        said = [{'id': id, 'state': 'COMMENTED', 'body': 'Read.', 'user': {'login': who, 'type': 'User'}, 'commit_id': commit,
                 'submitted_at': f'2026-12-{day:02}T12:45:00Z'} for id, who, commit, day in reviews]
        data = {'pr': pr, 'reviews': said, 'review': list(comments), 'issue': [], 'pushedTo': head,
                'pushes': [{'commit': commit, 'time': f'2026-12-{day:02}T12:00:00Z'} for commit, day in pushes.items()]}
        write(self.rv.folder, {'github.json': json.dumps({'data': data, 'checked': time.time(), 'fetched': time.time()})})

    def many_pushes(self):
        """A PR of three pushes: long.md edited, and b.md; b.md edited again and long.md's edits partly taken
        back; the same rebased onto the base's branch, which went on in c.md. Its review is of the last."""
        lines = [f'l{n}' for n in range(1, 21)]
        text = lambda edited: ''.join(f'{line}\n' for line in edited)
        first = self.committed({'long.md': text(['top', *lines[:4], 'five', *lines[5:]]), 'b.md': 'B1\n'})
        newer = {'long.md': text(lines[:9] + lines[10:]), 'b.md': 'B2\n'}
        second = self.committed(newer, on=first)
        main = self.committed({'c.md': 'c\n'})
        self.base, was = main, self.base
        self.addCleanup(setattr, self, 'base', was)
        last = self.committed(newer)
        self.rv = self.reviewed(last)
        self.versions_told(last, {last: 18, second: 14, first: 3}, [(1, 'rick', first, 4)])
        return first, second, last

    def chosen(self, wanted='review'):
        """The view since the version, as the page's menu asks for it."""
        got = review.elsewhere(mock.Mock(server=mock.Mock(locks={})), self.rv.session, 'forge-version', {'id': wanted})
        self.assertEqual(got['name'], f'{self.rv.session}-since')
        return review.Review(got['name'])

    def test_a_prs_menu_has_the_whole_pr_its_last_review_and_the_older_pushes(self):
        first, second, last = self.many_pushes()
        menu = lambda rv: [(view['label'], view.get('note'), view.get('hint'), view['isChosen']) for view in rv.listing()['views']]
        # The last push only rebased the one before it, so there is nothing to show since that one.
        rebased = ('Since the Dec 14 push', 'pr', 'only rebased since', False)
        self.assertEqual(menu(self.rv), [('Whole PR', 'base → now', None, True), ("Since @rick's review", 'Dec 4', None, False), rebased])
        # Yours, once git knows who you are on GitHub; else the last anyone's.
        git(self.top, 'config', 'github.user', 'Rick')
        self.versions_told(last, {last: 18, second: 14, first: 3}, [(1, 'rick', first, 4), (2, 'eve', second, 15), (3, 'ana', last, 19)],
                           [{'id': 1, 'path': 'b.md', 'pull_request_review_id': 1}, {'id': 2, 'path': 'b.md', 'pull_request_review_id': 1}])
        review.KINDS['revisions'].users.clear()
        self.assertEqual(menu(self.rv)[1], ('Since your review', 'Dec 4, 2 comments', None, False))
        since = self.chosen()
        self.assertEqual([chosen for *_, chosen in menu(since)], [False, True, False])
        self.assertEqual([view['name'] for view in since.listing()['views']], [self.rv.session] + [since.session] * 2)
        # One with nothing to show since, or none of the PR's, is refused.
        for wanted, status in ((second, 409), ('f' * 40, 404)):
            with self.assertRaises(review.Refusal) as refused:
                self.chosen(wanted)
            self.assertEqual(refused.exception.status, status)

    def test_a_push_only_rebased_is_told_by_what_the_view_since_it_would_show(self):
        lines = [f'l{n}' for n in range(1, 21)]
        text = lambda edited: ''.join(f'{line}\n' for line in edited)
        # The base's branch went on right beside the PR's edit, whose diff has other lines around it now.
        pushed = self.committed({'long.md': text([*lines[:9], 'ten', *lines[10:]]), 'b.md': 'B\n'})
        main = self.committed({'long.md': text([*lines[:6], 'seven', *lines[7:]])})
        was, self.base = self.base, main
        self.addCleanup(setattr, self, 'base', was)
        rebased = text([*lines[:6], 'seven', *lines[7:9], 'ten', *lines[10:]])
        is_only_rebased = lambda head: review.KINDS['revisions'].is_only_rebased(str(self.top), main, pushed, head)
        self.assertTrue(is_only_rebased(self.committed({'long.md': rebased, 'b.md': 'B\n'})))
        # One line more, in a file the base has as it was, or in the one it changed; and a file left out.
        for files in ({'long.md': rebased, 'b.md': 'B\nb\n'}, {'long.md': f'{rebased}l21\n', 'b.md': 'B\n'}, {'long.md': rebased}):
            self.assertFalse(is_only_rebased(self.committed(files)))
        # The clone has not the push.
        self.assertFalse(review.KINDS['revisions'].is_only_rebased(str(self.top), main, 'f' * 40, main))

    def test_a_review_that_only_answers_is_not_your_last_one(self):
        first, second, last = self.many_pushes()
        self.versions_told(last, {last: 18, second: 14, first: 3}, [(1, 'rick', first, 4), (2, 'rick', last, 19)],
                           [{'id': 5, 'path': 'b.md', 'pull_request_review_id': 2, 'in_reply_to_id': 4}])
        cache = json.loads((self.rv.folder / 'github.json').read_text())
        cache['data']['reviews'][1]['body'] = ''
        write(self.rv.folder, {'github.json': json.dumps(cache)})
        self.assertEqual(self.rv.source.forge.versions()[0]['commit'], first)
        # One on the last push is told, and has nothing since.
        cache['data']['reviews'][1]['state'] = 'APPROVED'
        write(self.rv.folder, {'github.json': json.dumps(cache)})
        self.assertEqual([(each['item'], each.get('hint')) for each in self.rv.source.forge.versions()],
                         [("Since @rick's review", 'nothing new since'), ('Dec 14', 'only rebased since'), ('Dec 3', None)])

    def test_the_view_since_a_review_shows_what_the_pr_changed_since_and_none_of_what_its_base_did(self):
        first, second, last = self.many_pushes()
        since = self.chosen()
        files = listed(since)
        self.assertEqual({name: (file['isUnchanged'], file['all']) for name, file in files.items()},
                         {'long.md': (False, {'added': 1, 'removed': 3}), 'b.md': (False, {'added': 1, 'removed': 1})})
        self.assertEqual(since.listing()['title'], "me/docs#7 since @rick's review")
        # What is accepted in one is in the other, and undone there.
        since.apply(files['b.md']['key'], 'accept', None, scratch.expected(since, files['b.md']['key'], 'accept'))
        # The base's line the version had taken away already is the whole PR's to review still.
        self.assertEqual(listed(self.rv)['b.md']['pending'], {'added': 0, 'removed': 1})
        self.accept('long.md')
        self.assertIsNone(listed(since)['long.md']['pending'])
        self.rv.flip(self.rv.journal_shown()[0]['id'])
        self.assertTrue(all(listed(rv)['long.md']['pending'] for rv in (self.rv, since)))
        # What GitHub said is kept once, for both; so is what the review is scoped to.
        self.assertFalse((since.folder / 'github.json').exists())
        self.rv.source.set_scope([str(self.top / 'b.md')], False)
        self.assertEqual(set(listed(since)), {'b.md'})
        # Chosen again, since another version: the same view.
        self.rv.source.set_scope([], False)
        self.versions_told(last, {last: 18, first: 3}, [(1, 'rick', last, 19)])
        again = self.chosen(first)
        self.assertEqual((again.session, again.source.of['since']['label']), (since.session, 'Since the Dec 3 push'))

    def test_a_comment_on_a_line_taken_away_is_on_the_same_line_in_both_views_or_on_the_version_that_had_it(self):
        first, second, last = self.many_pushes()
        since = self.chosen()
        key = listed(since)['long.md']['key']
        on_removed = lambda rv, line, quote, text: rv.comment({'key': key, 'side': 'orig', 'start': line, 'end': line, 'quote': quote, 'anchor': line,
                                                               'anchorSide': 'disk', 'text': text})['id']
        # l10 is the base's line, one lower in the version, which had a line more at its top; its fifth is its own.
        l10, five = on_removed(since, 11, 'l10', 'Why gone?'), on_removed(since, 6, 'five', 'Better so.')
        kept = {c['id']: c for c in self.rv.source.drafts()['comments']}
        self.assertEqual([kept[l10].get(name) for name in ('side', 'start', 'end', 'version')], ['orig', 10, 10, None])
        self.assertEqual([kept[five].get(name) for name in ('side', 'start', 'version')], ['orig', 6, {'commit': first, 'name': first[:7]}])
        at = lambda rv: {thread['id']: (thread['side'], thread['start'], thread['quote'], bool((thread.get('standing') or thread).get('isGone')),
                                        thread['lineUrl'].rpartition('#diff-')[2][64:]) for thread in rv.listing()['threads'] if thread['id'] in (l10, five)}
        self.assertEqual(at(since), {l10: ('orig', 11, 'l10', False, 'L10'), five: ('orig', 6, 'five', False, '')})
        self.assertEqual(at(self.rv)[l10], ('orig', 10, 'l10', False, 'L10'))
        self.assertEqual([at(self.rv)[five][n] for n in (0, 2, 3, 4)], ['disk', 'five', True, ''])
        # One made in the whole PR's, on the base's line that the version had edited already: gone in the view since it.
        l5 = on_removed(self.rv, 10, 'l10', 'Again.')
        self.assertEqual([(thread['side'], thread['start']) for thread in since.listing()['threads'] if thread['id'] == l5], [('orig', 11)])
        # Pushed, one is on the base's line; the other, whose line GitHub has nowhere, is in the review's text.
        forms = {c['id']: rv.source.pushed_form(c) for rv in (since,) for c in rv.source.drafts()['comments']}
        self.assertEqual((forms[l10]['path'], forms[l10]['line'], forms[l10]['side']), ('long.md', 10, 'L'))
        self.assertIsNone(forms[five]['path'])
        self.assertIn(f'(as in {first[:7]}, gone since)', forms[five]['where'])

    def test_a_thread_on_a_line_the_pr_took_away_is_on_it_in_the_view_since_a_version_that_had_it_still(self):
        first, second, last = self.many_pushes()
        since = self.chosen()
        comment = {'id': 21, 'path': 'long.md', 'side': 'LEFT', 'line': 10, 'original_line': 10, 'body': 'Keep it.', 'user': {'login': 'rick'},
                   'diff_hunk': '@@ -7,4 +7,3 @@\n l7\n l8\n l9\n-l10', 'pull_request_review_id': 1, 'html_url': 'https://x/#r21',
                   'created_at': '2026-12-19T10:00:00Z', 'commit_id': last}
        self.versions_told(last, {last: 18, second: 14, first: 3}, [(1, 'rick', first, 4)], [comment])
        at = lambda rv: [(thread['side'], thread['start']) for thread in review.Review(rv.session).listing()['threads']]
        self.assertEqual((at(self.rv), at(since)), ([('orig', 10)], [('orig', 11)]))
        # The page tells a line of the version by the base's, which GitHub's address has.
        runs = listed(since)['long.md']['baseRuns']
        self.assertEqual(runs, [[2, 1, 4], [7, 6, 16]])
        self.assertNotIn('baseRuns', listed(self.rv)['long.md'])

    def test_reviewed_again_the_view_is_since_that_review_and_behind_brings_it_up_too(self):
        first, second, last = self.many_pushes()
        since = self.chosen()
        third = self.committed({'b.md': 'B3\n'}, on=last)
        revisions = review.KINDS['revisions']
        is_run_now = mock.patch.object(revisions.threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))

        def polled():
            revisions.reread_at.clear()
            with is_run_now:
                review.Review(since.session).source.on_poll(threading.Lock())
            return review.Review(since.session)
        # The whole's review made again, of a push more: the view follows it, and shows that push's change too.
        self.rv = self.reviewed(third)
        since = polled()
        self.assertEqual((since.source.of['head'], since.source.of['since']['commit']), (third, first))
        self.assertEqual(since.opened(listed(since)['b.md']['key'])['texts']['disk']['text'], 'B3\n')
        # Reviewed again at the push before it: since that, only its change.
        self.versions_told(third, {third: 20, last: 18, second: 14, first: 3}, [(1, 'rick', first, 4), (2, 'rick', last, 19)])
        since = polled()
        self.assertEqual(since.source.of['since']['commit'], last)
        self.assertEqual({name for name, file in listed(since).items() if not file['isUnchanged']}, {'b.md'})

    def test_a_prs_facts_are_its_title_its_author_its_head_its_branch_and_one_state(self):
        github = review.shared('github')
        told = lambda **more: {'title': 'T', 'state': 'open', 'draft': False, 'merged': False, 'user': {'login': 'ana'},
                               'head': {'sha': 'abc', 'ref': 'fix', 'repo': {'full_name': 'ana/docs'}}, 'base': {'ref': 'main', 'sha': 'def'},
                               'created_at': '2026-12-01T10:00:00Z', 'body': 'long', **more}
        self.assertEqual(github.facts(told()), {'title': 'T', 'state': 'open', 'author': 'ana', 'head': 'abc', 'base': 'main', 'branch': 'fix',
                                                'repo': 'ana/docs', 'opened': '2026-12-01T10:00:00Z'})
        states = [github.facts(told(**more))['state'] for more in ({'draft': True}, {'state': 'closed'}, {'state': 'closed', 'merged': True},
                                                                    {'state': 'closed', 'draft': True})]
        self.assertEqual(states, ['draft', 'closed', 'merged', 'closed'])
        # Facts kept are told as they are.
        self.assertEqual(github.facts(github.facts(told())), github.facts(told()))

    def test_github_is_asked_for_the_pr_itself_and_what_it_said_is_kept_while_nothing_changed(self):
        github = review.shared('github')
        asked = []

        class Answer(io.BytesIO):
            headers = {'ETag': 'W/"1"'}

        def answer(request, timeout=None):
            etag = request.get_header('If-none-match')
            asked.append((request.full_url, etag))
            if etag:
                raise github.urllib.error.HTTPError(request.full_url, 304, 'Not Modified', {}, io.BytesIO())
            pr = {'title': 'Upper case', 'state': 'open', 'draft': True, 'user': {'login': 'ana'}, 'created_at': '2026-12-01T10:00:00Z',
                  'head': {'sha': head, 'ref': 'fix/case', 'repo': {'full_name': 'ana/docs'}}, 'base': {'ref': 'main'}, 'body': 'long'}
            pushed = lambda kind, after: {'activity_type': kind, 'after': after, 'timestamp': '2026-12-01T09:00:00Z', 'actor': {'login': 'ana'}}
            activity = [pushed('push', 'abc'), pushed('branch_deletion', '0' * 40), pushed('branch_creation', 'aaa')]
            return Answer(json.dumps(pr if request.full_url.endswith('/pulls/7') else activity if '/activity' in request.full_url else []).encode())
        with mock.patch.dict(os.environ), mock.patch.object(github.urllib.request, 'urlopen', side_effect=answer):
            os.environ.pop('GITHUB_TOKEN', None)
            head = 'abc'
            first = github.fetch('me/docs', 7, {})
            again = github.fetch('me/docs', 7, first)
            # Facts kept before the PR's own branch was one of them are asked for anew, whatever their ETag.
            url = f'{github.API}/repos/me/docs/pulls/7'
            kept = {name: fact for name, fact in first['data']['pr'].items() if name != 'branch'}
            head = 'fed'
            anew = github.fetch('me/docs', 7, {**first, 'pages': {**first['pages'], url: {**first['pages'][url], 'items': kept}}})
        facts = {'title': 'Upper case', 'state': 'draft', 'author': 'ana', 'head': 'abc', 'base': 'main', 'branch': 'fix/case', 'repo': 'ana/docs',
                 'opened': '2026-12-01T10:00:00Z'}
        self.assertEqual((first['data']['pr'], again['data']['pr'], first['error'], again['error']), (facts, facts, None, None))
        self.assertEqual(([url for url, _ in asked[:4]][-1], len(asked)), (f'{github.API}/repos/me/docs/pulls/7', 14))
        # Asked again with each page's ETag, GitHub says nothing changed.
        self.assertTrue(all(etag for _, etag in asked[5:9]))
        # What was pushed to its branch is asked for once a push, of the repository it is in.
        pushed = (f'{github.API}/repos/ana/docs/activity?ref=refs/heads/fix/case&per_page=100', None)
        self.assertEqual([call for call in asked if '/activity' in call[0]], [asked[4], asked[-1]])
        self.assertEqual((asked[4], asked[-1]), (pushed, pushed))
        self.assertEqual([each['commit'] for each in again['data']['pushes']], ['abc', 'aaa'])
        self.assertEqual((anew['data']['pr'], anew['data']['pushedTo'], asked[-2]), ({**facts, 'head': 'fed'}, 'fed', (url, None)))

    def test_a_line_of_a_prs_file_has_its_address_among_the_prs_files(self):
        github = review.shared('github')
        at = f"https://github.com/me/docs/pull/7/files/abc#diff-{hashlib.sha256(b'docs/a.md').hexdigest()}"
        url = lambda *lines: github.line_url('me/docs', 7, 'abc', 'docs/a.md', *lines)
        self.assertEqual([url(), url('R', 3, 3), url('R', 3, 5), url('L', 2, 4)], [at, f'{at}R3', f'{at}R3-R5', f'{at}L2-L4'])
        self.assertEqual(github.line_url('me/docs', 7, None, 'docs/a.md'), at.replace('/files/abc', '/files'))

    def test_the_bases_lines_that_read_the_same_in_the_head_are_linked_by_the_heads(self):
        on_head = review.KINDS['revisions'].on_head
        # Line 2 taken away, and two lines put in after line 5: the base's lines, then the head's.
        hunks = ((2, 1, 1, 0), (5, 0, 5, 2))
        self.assertEqual([on_head(hunks, *lines) for lines in ((1, 1), (2, 2), (1, 3), (3, 5), (6, 7))],
                         [(1, 1), None, None, (2, 4), (7, 8)])
        # a.md's first line was changed, its second reads the same; long.md has no change.
        self.assertEqual((self.rv.source.hunks('a.md'), self.rv.source.hunks('long.md')), (((1, 1, 1, 1),), ()))
        files = listed(self.rv)
        self.assertEqual(files['a.md']['prHunks'], ((1, 1, 1, 1),))
        draft = lambda line, quote: self.rv.comment({'key': files['a.md']['key'], 'side': 'orig', 'start': line, 'end': line, 'quote': quote,
                                                      'anchor': line, 'anchorSide': 'disk', 'text': 'On the text before.'})['id']
        changed, same = draft(1, 'a1'), draft(2, 'shared')
        # Lines taken away in part: the first run of them taken away, one hunk's, which GitHub finds a range by.
        taken_away = review.KINDS['revisions'].taken_away
        gone = ((2, 2, 2, 0), (6, 3, 4, 1))
        self.assertEqual([taken_away(gone, *lines) for lines in ((1, 3), (3, 9), (1, 9), (4, 7))], [(2, 3), (3, 3), (2, 3), (6, 7)])
        both = self.rv.comment({'key': files['a.md']['key'], 'side': 'orig', 'start': 1, 'end': 2, 'quote': 'a1\nshared', 'anchor': 1,
                                'anchorSide': 'disk', 'text': 'On both.'})['id']
        links = {thread['id']: thread['lineUrl'].rpartition('#diff-')[2][64:] for thread in self.rv.listing()['threads']}
        self.assertEqual((links[changed], links[same], links[both]), ('L1', 'R2', 'L1'))

    def test_a_comment_on_a_pr_is_a_draft_for_github_that_reaches_no_session(self):
        key = listed(self.rv)['a.md']['key']
        comment = self.rv.comment({'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1', 'text': 'Lower case, please.'})
        listing = self.rv.listing()
        self.assertEqual((listing['delivery'], listing['comments'], listing['toPush']), ('github', [], 1))
        [thread] = listing['threads']
        self.assertEqual((thread['id'], thread['goesTo'], thread['start'], thread['quote']), (comment['id'], 'GitHub', 1, 'A1'))
        self.assertEqual([(entry['by'], entry['state'], entry['text']) for entry in thread['entries']], [('user', 'draft', 'Lower case, please.')])
        self.assertFalse((self.rv.folder / 'comments.json').exists() and json.loads((self.rv.folder / 'comments.json').read_text()))
        self.rv.uncomment(comment['id'])
        self.assertEqual(self.rv.listing()['threads'], [])

    def test_a_draft_is_listed_and_linked_at_the_lines_it_stands_at_once_the_pr_moved_them(self):
        key = listed(self.rv)['a.md']['key']
        self.rv.comment({'key': key, 'side': 'disk', 'start': 2, 'end': 2, 'quote': 'shared', 'nth': 0, 'before': 'A1', 'after': '', 'text': 'Why shared?'})
        said = lambda rv: [(thread['start'], thread.get('standing'), thread['lineUrl'].rpartition('#diff-')[2][64:]) for thread in rv.listing()['threads']]
        self.assertEqual(said(self.rv), [(2, None, 'R2')])
        rv = self.reviewed(self.committed({'a.md': 'A0\nA1\nshared\n'}, on=self.head))
        self.assertEqual(said(rv), [(2, {'start': 3, 'end': 3, 'isGone': False}, 'R3')])

    def test_a_draft_for_github_is_reworded_and_one_pushed_is_a_draft_again(self):
        key = listed(self.rv)['a.md']['key']
        comment = self.rv.comment({'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1', 'text': 'Lower case, please.'})
        said = lambda: [(entry['state'], entry['text']) for thread in self.rv.listing()['threads'] for entry in thread['entries']]
        self.rv.edit_comment(comment['id'], '  Lower case here.\n')
        self.assertEqual(said(), [('draft', 'Lower case here.')])
        # One your pending review has as it reads is pushed; reworded, it waits for the next push, which
        # updates it there.
        drafts = self.rv.source.drafts()
        drafts['comments'][0]['pushed'] = {'review': 50, 'id': 501, 'body': 'Lower case here.'}
        self.rv.source.keep_drafts(drafts)
        self.assertEqual((said(), self.rv.listing()['toPush']), ([('pushed', 'Lower case here.')], 0))
        self.rv.edit_comment(comment['id'], 'Lower case, everywhere.')
        self.assertEqual((said(), self.rv.listing()['toPush']), ([('draft', 'Lower case, everywhere.')], 1))
        self.assertEqual(self.rv.source.drafts()['comments'][0]['pushed']['id'], 501)
        with self.assertRaises(review.Refusal):
            self.rv.edit_comment(comment['id'], '  ')
        # One the agent drafted for the user is said to be its draft until the user rewords it.
        whose = lambda: [entry.get('draftedBy') for thread in self.rv.listing()['threads'] for entry in thread['entries']]
        drafts['comments'][0]['draftedBy'] = 'Claude'
        self.rv.source.keep_drafts(drafts)
        self.assertEqual(whose(), ['Claude'])
        self.rv.edit_comment(comment['id'], 'Lower case, I think.')
        self.assertEqual(whose(), [None])

    def drafted(self, name, text):
        key = listed(self.rv)[name]['key']
        return self.rv.comment({'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': self.rv.lines_of(key)['disk'][0], 'text': text})

    def test_a_prs_review_has_a_text_that_claude_writes_and_the_user_edits(self):
        text = lambda: self.rv.outline_shown()['review']
        with mock.patch.dict(os.environ, {'GITHUB_TOKEN': 'test'}):
            self.assertEqual(text(), {'body': '', 'time': None, 'by': None, 'changed': 0, 'drafts': 0, 'asked': None, 'canPush': True})
        on_a = self.drafted('a.md', 'Lower case, please.')
        stamp = self.rv.listing()['outline']
        # Claude's, alone: no overview comes with it.
        shown = self.rv.set_outline({'body': 'Reads well. One nit on case.\n'})
        self.assertEqual((shown['review']['body'], shown['review']['by'], shown['review']['changed'], shown['review']['drafts'], shown['items']),
                         ('Reads well. One nit on case.', 'claude', 0, 1, []))
        self.assertFalse((self.rv.folder / 'outline.json').exists())
        self.assertNotEqual(self.rv.listing()['outline'], stamp)
        # A draft made since, and one deleted: the text was written from neither.
        self.drafted('b.md', 'Why B?')
        self.assertEqual((text()['changed'], text()['drafts']), (1, 2))
        self.rv.uncomment(on_a['id'])
        self.assertEqual((text()['changed'], text()['drafts']), (2, 1))
        # The user's edit is kept: Claude's does not replace it, unless they asked for a new one since.
        self.rv.set_review_text('Mine.', 'user')
        self.assertEqual((text()['body'], text()['by'], text()['changed']), ('Mine.', 'user', 0))
        with self.assertRaises(review.Refusal) as refused:
            self.rv.set_outline({'body': 'Claude again.'})
        self.assertEqual((refused.exception.status, text()['body']), (409, 'Mine.'))
        self.rv.describe('text')
        self.rv.set_outline({'body': 'Claude again.'})
        self.assertEqual((text()['body'], text()['by']), ('Claude again.', 'claude'))
        # With an overview, both are kept; an empty text takes it away.
        shown = self.rv.set_outline({'body': 'Both.', 'items': [{'title': 'A', 'blocks': [{'path': f'{self.top}/a.md'}]}]})
        self.assertEqual((shown['review']['body'], [item['title'] for item in shown['items']]), ('Both.', ['A']))
        self.rv.set_review_text('', 'user')
        self.assertEqual((text()['body'], text()['by']), ('', None))
        with self.assertRaises(review.Refusal):
            self.rv.set_review_text(None, 'user')

    def test_the_ask_for_the_reviews_text_tells_the_drafts_in_the_order_of_the_files(self):
        self.drafted('b.md', 'Why B?')
        self.drafted('a.md', 'Lower case, please.')
        self.assertEqual(self.rv.describe('text'), {'asked': 'draft'})
        self.assertEqual((self.rv.outline_shown()['review']['asked'], self.rv.asked_state(), self.rv.listing()['comments']), ('draft', None, []))
        told = review.described(self.rv.comments(), self.rv)
        self.assertIn('the text of their review of the PR me/docs#7', told)
        self.assertIn(f'--outline {self.rv.session}', told)
        self.assertLess(told.index('1. a.md:1:'), told.index('2. b.md:1:'))
        self.assertIn('Comment: Lower case, please.', told)
        self.assertNotIn('by purpose', told)
        # Answered: it waits no more. The text there is goes with the next ask, and an overview is asked beside it.
        self.rv.set_outline({'body': 'Two nits.'})
        self.assertEqual((self.rv.comments(), self.rv.asked_state('text')), ([], None))
        self.rv.describe()
        self.rv.describe('text')
        told = review.described(self.rv.comments(), self.rv)
        self.assertIn('by purpose', told)
        self.assertIn('The text there is, written before these comments read as they do, which the new one replaces:\n```\nTwo nits.\n```', told)
        self.rv.set_outline({'body': 'Two nits, still.'})
        self.assertEqual((self.rv.asked_state(), self.rv.asked_state('text')), ('draft', None))

    def test_a_review_of_two_revisions_that_is_no_prs_has_no_text(self):
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, None, ''))
        self.assertNotIn('review', rv.outline_shown())
        for refused in (lambda: rv.set_outline({'body': 'Fine.'}), lambda: rv.describe('text')):
            with self.assertRaises(review.Refusal) as said:
                refused()
            self.assertEqual(said.exception.status, 400)

    def test_a_file_the_pr_has_no_change_in_takes_no_comment_as_github_takes_none_there(self):
        with self.assertRaises(review.Refusal) as refused:
            self.rv.comment({'plain': str(self.top / 'long.md'), 'start': 2, 'end': 2, 'quote': 'l2', 'text': 'Why so long?'})
        self.assertEqual(refused.exception.status, 409)
        listing = self.rv.listing()
        self.assertEqual((listing['threads'], listing['toPush']), ([], 0))

    def stand_in(self, answers):
        """GitHub's API as a test's stand-in: each call's answer by its method and the URL's path, the calls
        kept in self.calls; nothing reaches GitHub."""
        github = review.shared('github')
        self.calls = []

        def call(method, url, data=None):
            path = url[len(github.API):].split('?')[0]
            self.calls.append((method, path, data))
            return answers[(method, path)], None
        return mock.patch.multiple(github, call=call), mock.patch.dict(os.environ, {'GITHUB_TOKEN': 'test'})

    def test_push_sends_the_drafts_as_your_pending_review_never_submitted(self):
        head = self.committed({'long.md': 'L1\n' + ''.join(f'l{n}\n' for n in range(2, 21))}, on=self.head)
        rv = self.reviewed(head)
        files = listed(rv)
        on_a = rv.comment({'key': files['a.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1', 'text': 'Lower case.'})
        far = rv.comment({'key': files['long.md']['key'], 'side': 'disk', 'start': 15, 'end': 15, 'quote': 'l15', 'text': 'Far off.'})
        whole = rv.comment({'key': files['b.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'B1\n', 'isFile': True, 'text': 'Why this file?'})
        # The drafts on a line out of every hunk and on the whole file say beforehand that they go into the
        # review's text, and why; the page tells the same of a comment being written, by the file's hunks as
        # GitHub shows them, context and all.
        in_text = {thread['id']: thread.get('inText') for thread in rv.listing()['threads']}
        self.assertEqual([in_text[comment['id']] for comment in (on_a, far, whole)], [None, 'lines', 'place'])
        self.assertEqual([list(hunk) for hunk in files['long.md']['prShownHunks']], [[1, 4, 1, 4]])
        reviews = '/repos/me/docs/pulls/7/reviews'
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 50, 'node_id': 'R50'},
                                 ('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'a.md', 'body': 'Lower case.'}]})
        with patches[0], patches[1]:
            got = rv.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['left'], got['error'], got['url']), (3, [], None, 'https://github.com/me/docs/pull/7/files'))
        [(_, _, sent)] = [call for call in self.calls if call[0] == 'POST']
        # A review with no event: pending, which you submit on GitHub. The line in a hunk is a line comment;
        # the line out of every hunk and the whole file go into its text, each by its place.
        self.assertNotIn('event', sent)
        self.assertEqual((sent['commit_id'], sent['comments']), (head, [{'path': 'a.md', 'line': 1, 'side': 'RIGHT', 'body': 'Lower case.'}]))
        self.assertIn('**long.md:15**\n\n> l15\n\nFar off.', sent['body'])
        self.assertIn('**b.md**', sent['body'])
        listing = rv.listing()
        self.assertEqual(listing['toPush'], 0)
        self.assertEqual({thread['id']: thread['entries'][0]['state'] for thread in listing['threads']},
                         {on_a['id']: 'pushed', far['id']: 'pushed', whole['id']: 'pushed'})
        with self.assertRaises(review.Refusal):
            rv.uncomment(on_a['id'])
        # Pushed again with nothing new: GitHub is read, nothing written.
        pending = {'id': 50, 'node_id': 'R50', 'state': 'PENDING', 'commit_id': head, 'body': sent['body']}
        patches = self.stand_in({('GET', reviews): [pending], ('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'a.md', 'body': 'Lower case.'}]})
        with patches[0], patches[1]:
            rv.source.push(threading.Lock())
        self.assertEqual({call[0] for call in self.calls}, {'GET'})
        # Submitted on GitHub: they are GitHub's threads now, no longer drafts here.
        write(rv.folder, {'github.json': json.dumps({'data': {'review': [], 'issue': [], 'reviews': [{**pending, 'state': 'COMMENTED'}]},
                                                     'checked': time.time()})})
        self.assertEqual(rv.listing()['threads'], [])

    def drafted_then_moved(self):
        """Three drafts on b.md at one head of the PR, (the review at the next one, their ids): the next moved the
        lines of two, one line's and two lines', and took the third's away."""
        lines = ['one', 'two', 'three', 'four', 'five', 'six']
        made = self.committed({'b.md': '\n'.join(lines) + '\n'}, on=self.head)
        rv = self.reviewed(made)
        key = listed(rv)['b.md']['key']
        ids = [rv.comment({'key': key, 'side': 'disk', 'start': start, 'end': end, 'quote': '\n'.join(lines[start - 1:end]), 'nth': 0,
                           'before': lines[start - 2], 'after': (lines + [''])[end], 'text': text})['id']
               for start, end, text in ((2, 2, 'Why two?'), (3, 4, 'Both?'), (6, 6, 'Why six?'))]
        self.moved_head = self.committed({'b.md': 'zero\none\ntwo\nthree\nfour\nfive\n'}, on=made)
        return self.reviewed(self.moved_head), ids

    def test_a_push_puts_a_draft_where_its_text_stands_now_and_leaves_one_whose_lines_are_gone(self):
        rv, (moved, ranged, gone) = self.drafted_then_moved()
        why = 'its lines are gone from the PR since: delete it, or draft it on other lines'
        threads = lambda rv: {thread['id']: thread for thread in rv.listing()['threads']}
        # Said before a push, and not that it would go into the review's text.
        self.assertEqual([(threads(rv)[id]['entries'][0].get('left'), threads(rv)[id].get('inText')) for id in (moved, ranged, gone)],
                         [(None, None), (None, None), (why, None)])
        # Copied, it goes with the others: the user posts those by hand, and reads where it was.
        self.assertEqual([said.split('](')[0] for said in rv.source.drafts_text()['text'].split('\n\n---\n\n')],
                         ['**[b.md:3', '**[b.md:4-5', '**[b.md:6, its lines gone since'])
        reviews = '/repos/me/docs/pulls/7/reviews'
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 50, 'node_id': 'R50'},
                                 ('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'b.md', 'body': 'Why two?'}, {'id': 502, 'path': 'b.md', 'body': 'Both?'}]})
        with patches[0], patches[1]:
            got = rv.source.submit('COMMENT', threading.Lock())
        # Nothing is submitted without it.
        self.assertEqual((got['submitted'], got['pushed'], got['left'], got['error']), (False, 2, [why], None))
        self.assertEqual([data for method, _, data in self.calls if method == 'POST'], [{'commit_id': self.moved_head, 'comments': [
            {'path': 'b.md', 'line': 3, 'side': 'RIGHT', 'body': 'Why two?'},
            {'path': 'b.md', 'line': 5, 'side': 'RIGHT', 'body': 'Both?', 'start_line': 4, 'start_side': 'RIGHT'}]}])
        self.assertEqual((rv.listing()['toPush'], threads(rv)[gone]['entries'][0]['left']), (1, why))
        # Its lines back, it is a draft as any other.
        back = self.reviewed(self.committed({'b.md': 'zero\none\ntwo\nthree\nfour\nfive\nsix\n'}, on=self.moved_head))
        self.assertNotIn('left', threads(back)[gone]['entries'][0])
        self.assertEqual(back.source.pushed_form(back.source.drafts()['comments'][2])['line'], 7)

    def test_a_push_puts_a_draft_on_the_lines_its_own_were_rewritten_as_and_leaves_one_where_nothing_tells(self):
        lines = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight']
        made = self.committed({'b.md': '\n'.join(lines) + '\n'}, on=self.head)
        rv = self.reviewed(made)
        key = listed(rv)['b.md']['key']
        moved, ranged, last = [rv.comment({'key': key, 'side': 'disk', 'start': start, 'end': end, 'quote': '\n'.join(lines[start - 1:end]), 'nth': 0,
                                           'before': lines[start - 2], 'after': (lines + [''])[end], 'text': text})['id']
                               for start, end, text in ((2, 2, 'Why two?'), (4, 5, 'Both?'), (8, 8, 'Why eight?'))]
        # The lines of the last one were rewritten with the one over them, those of the others alone.
        rv = self.reviewed(self.committed({'b.md': 'zero\none\n2\nthree\n4\n5\nsix\n7\n8\n'}, on=made))
        why ='its lines were rewritten in the PR since, and nothing tells where they are now: delete it, or draft it on other lines'
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        self.assertEqual([(threads[id].get('standing'), threads[id]['entries'][0].get('left')) for id in (moved, ranged, last)],
                         [({'start': 3, 'end': 3, 'isGone': False}, None), ({'start': 5, 'end': 6, 'isGone': False}, None),
                          ({'start': 8, 'end': 8, 'isGone': False, 'isUntold': True}, why)])
        # Its link goes to the file: other text has its number.
        self.assertRegex(threads[last]['lineUrl'], r'#diff-[0-9a-f]{64}$')
        self.assertEqual([said.split('](')[0] for said in rv.source.drafts_text()['text'].split('\n\n---\n\n')],
                         ['**[b.md:3', '**[b.md:5-6', '**[b.md:8, its lines rewritten since'])
        # Into the pending review there is, one by one, several lines as a range.
        reviews = '/repos/me/docs/pulls/7/reviews'
        added = {'data': {'addPullRequestReviewThread': {'thread': {'comments': {'nodes': [{'fullDatabaseId': '601'}]}}}}}
        patches = self.stand_in({('GET', reviews): [{'id': 50, 'node_id': 'R50', 'state': 'PENDING', 'commit_id': rv.source.of['head'], 'body': ''}],
                                 ('GET', f'{reviews}/50/comments'): [], ('POST', '/graphql'): added})
        with patches[0], patches[1]:
            got = rv.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['left'], got['error']), (2, [why], None))
        self.assertEqual([data['variables'] for method, _, data in self.calls if method == 'POST'],
                         [{'r': 'R50', 'p': 'b.md', 'l': 3, 's': 'RIGHT', 'b': 'Why two?'},
                          {'r': 'R50', 'p': 'b.md', 'f': 5, 'fs': 'RIGHT', 'l': 6, 's': 'RIGHT', 'b': 'Both?'}])
        # What GitHub is asked names each of those, and takes one line's without a start.
        asked = next(data['query'] for method, _, data in self.calls if method == 'POST')
        for name in ('$f:Int,', '$fs:DiffSide,', 'startLine:$f', 'startSide:$fs', 'line:$l', 'side:$s'):
            self.assertIn(name, asked)

    def test_a_push_puts_a_draft_on_removed_lines_on_the_bases_and_leaves_one_on_lines_the_base_never_had(self):
        self.base = self.committed({'b.md': 'one\ntwo\nthree\nfour\nfive\n'}, on=self.base)
        rv = self.reviewed(self.committed({'b.md': 'zero\nnought\none\ntwo\nthree\nfour\nfive\n', 'new.md': 'x\ny\nz\n'}, on=self.base))
        accept_all = lambda: [rv.apply(file['key'], 'accept', None, scratch.expected(rv, file['key'], 'accept'))
                              for name, file in listed(rv).items() if name in ('b.md', 'new.md')]
        accept_all()
        # The PR then takes away two of the base's lines, and one of its own in each file, all accepted before.
        rv = self.reviewed(self.committed({'b.md': 'zero\none\ntwo\nfive\n', 'new.md': 'x\nz\n'}, on=rv.source.of['head']))
        # Made where only what is to review shows, against the accepted text, whose numbers they have.
        for name, start, end, quote, before, after, anchor in (('b.md', 5, 6, 'three\nfour', 'two', 'five', 3), ('b.md', 2, 2, 'nought', 'zero', 'one', 1),
                                                               ('new.md', 2, 2, 'y', 'x', 'z', 1)):
            rv.comment({'key': listed(rv)[name]['key'], 'side': 'base', 'start': start, 'end': end, 'quote': quote, 'nth': 0,
                        'before': before, 'after': after, 'anchor': anchor, 'anchorSide': 'disk', 'text': f'Why no {quote.split()[0]}?'})
        why = 'its lines are gone from the PR since: delete it, or draft it on other lines'
        pushed = lambda: [tuple(rv.source.pushed_form(c).get(name) for name in ('side', 'path', 'line', 'end', 'where', 'why')) for c in rv.source.drafts()['comments']]
        placed = [('L', 'b.md', 3, 4, 'b.md:3-4 (base)', None), ('R', None, None, None, 'b.md:1, its lines gone since', why),
                  ('R', None, None, None, 'new.md:1, its lines gone since', why)]
        self.assertEqual(pushed(), placed)
        urls = [thread['lineUrl'] for thread in rv.listing()['threads']]
        self.assertEqual([url[-5:] if url.endswith('L4') else url[-2:] for url in urls], ['L3-L4', 'R1', 'R1'])
        # Their removal accepted, the text they were made on has them no more: they are where they were.
        accept_all()
        self.assertEqual((pushed(), [thread['entries'][0].get('left') for thread in rv.listing()['threads']]), (placed, [None, why, why]))

    def test_a_draft_your_pending_review_has_stays_there_once_its_lines_are_gone(self):
        rv, (moved, ranged, gone) = self.drafted_then_moved()
        drafts = rv.source.drafts()
        there = {moved: {'review': 50, 'id': 501, 'body': 'Why two?'}, ranged: {'review': 50, 'body': 'Both?'}, gone: {'review': 50, 'id': 503, 'body': 'Why six?'}}
        for c in drafts['comments']:
            c['pushed'] = there[c['id']]
        rv.source.keep_drafts({**drafts, 'last': {'review': 50, 'body': '**b.md:3-4**\n\nBoth?'}})
        rv.source.edit_comment(gone, 'Why six lines?')
        # The lines of the one in the review's text are gone too now.
        last = self.reviewed(self.committed({'b.md': 'zero\none\ntwo\nfive\n'}, on=self.moved_head))
        self.assertEqual([thread['entries'][0].get('left') for thread in last.listing()['threads']], [None, None, None])
        reviews = '/repos/me/docs/pulls/7/reviews'
        pending = {'id': 50, 'node_id': 'R50', 'state': 'PENDING', 'commit_id': self.moved_head, 'body': '**b.md:3-4**\n\nBoth?'}
        patches = self.stand_in({('GET', reviews): [pending], ('PATCH', '/repos/me/docs/pulls/comments/503'): {}, ('PUT', f'{reviews}/50'): {},
                                 ('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'b.md', 'body': 'Why two?'}, {'id': 503, 'path': 'b.md', 'body': 'Why six?'}]})
        with patches[0], patches[1]:
            got = last.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['left'], got['error']), (3, [], None))
        # Reworded where it is, and nowhere a second time.
        self.assertEqual([(method, data) for method, _, data in self.calls if method != 'GET'],
                         [('PATCH', {'body': 'Why six lines?'}), ('PUT', {'body': '**b.md:3, its lines gone since**\n\n> three four\n\nBoth?'})])

    def test_the_drafts_copy_as_markdown_in_reading_order_each_linked_to_its_lines_in_the_pr(self):
        files = listed(self.rv)
        on_b = self.rv.comment({'key': files['b.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'B1', 'text': 'Why upper case?'})
        self.rv.comment({'key': files['a.md']['key'], 'side': 'disk', 'start': 1, 'end': 2, 'quote': 'A1\nshared',
                         'text': 'Both?\n\n```suggestion\na1\nshared\n```'})
        self.rv.comment({'key': files['a.md']['key'], 'side': 'orig', 'start': 1, 'end': 1, 'quote': 'a1', 'anchor': 1, 'anchorSide': 'disk',
                         'text': 'It read better.'})
        whole = self.rv.comment({'key': files['new.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'n\n', 'isFile': True,
                                 'text': 'Why this file?'})
        # Each at its lines among the PR's files as the review's head has them: R the head's, L the base's.
        at = lambda name, lines='': (f'https://github.com/me/docs/pull/7/files/{self.head}'
                                     f'#diff-{hashlib.sha256(name.encode()).hexdigest()}{lines}')
        got = self.rv.source.drafts_text()
        self.assertEqual((got['count'], got['left']), (4, 0))
        # The files in the list's order, a file's by their lines; a suggestion whole; the quote on one line.
        self.assertEqual(got['text'].split('\n\n---\n\n'), [
            f'**[a.md:1-2]({at("a.md", "R1-R2")})**\n\n> A1 shared\n\nBoth?\n\n```suggestion\na1\nshared\n```',
            f'**[a.md:1 (base)]({at("a.md", "L1")})**\n\n> a1\n\nIt read better.',
            f'**[b.md:1]({at("b.md", "R1")})**\n\n> B1\n\nWhy upper case?',
            f'**[new.md]({at("new.md")})**\n\n> n\n\nWhy this file?'])
        links = {thread['id']: thread['lineUrl'] for thread in self.rv.listing()['threads']}
        self.assertEqual((links[on_b['id']], links[whole['id']]), (at('b.md', 'R1'), at('new.md')))
        self.assertEqual((got['hasText'], self.rv.listing()['reviewTextStamp']), (False, ''))
        # The review's text heads them, as it heads a push's review, and the listing says there is one.
        self.rv.source.set_review_text('Looks good, a few nits.', 'user')
        got = self.rv.source.drafts_text()
        self.assertEqual((got['hasText'], got['count'], got['text'].split('\n\n---\n\n')[0]), (True, 4, 'Looks good, a few nits.'))
        self.assertTrue(self.rv.listing()['reviewTextStamp'])
        # One your pending review has as it reads is left out: pasted again, it would be posted twice.
        drafts = self.rv.source.drafts()
        next(c for c in drafts['comments'] if c['id'] == on_b['id'])['pushed'] = {'review': 50, 'id': 501, 'body': 'Why upper case?'}
        self.rv.source.keep_drafts(drafts)
        answer = io.BytesIO()
        review.respond(mock.Mock(path=f'/api/{self.rv.session}/drafts', command='GET', wfile=answer, server=mock.Mock(locks={})), 'GET')
        got = json.loads(answer.getvalue())
        self.assertEqual((got['count'], got['left'], 'Why upper case?' in got['text']), (3, 1, False))

    def test_the_review_drawer_is_told_whether_a_push_can_reach_github(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('GITHUB_TOKEN', None)
            self.assertIs(self.rv.outline_shown()['review']['canPush'], False)
        with mock.patch.dict(os.environ, {'GITHUB_TOKEN': 'test'}):
            self.assertIs(self.rv.outline_shown()['review']['canPush'], True)

    def test_the_agent_drafts_comments_on_a_pr_for_the_user_by_a_command(self):
        added = self.committed({'long.md': ''.join(f'l{n}\n' for n in range(1, 21)) + 'shared\nmore\n'}, on=self.head)
        rv = self.reviewed(added)
        kept = rv.source.add_drafts({'comments': [
            {'path': 'a.md', 'start': 1, 'end': 1, 'text': 'Lower case, please.'},
            {'path': f'{self.top}/long.md', 'start': 21, 'text': 'Which shared?'},
            {'path': 'long.md', 'start': 2, 'end': 3, 'text': 'Far from the change.'},
            {'path': 'gone.md', 'start': 1, 'end': 1, 'side': 'orig', 'text': 'Why gone?'},
            {'path': 'b.md', 'text': 'Why this file?'}]})
        # Whether GitHub takes each on its lines: in a hunk of the diff, and not a whole file.
        self.assertEqual([is_placed for _, is_placed in kept], [True, True, False, True, False])
        threads = {thread['entries'][0]['text']: thread for thread in rv.listing()['threads']}
        # None leaves for GitHub, pushed nor copied, before the user accepted it.
        self.assertEqual((rv.listing()['toPush'], rv.source.drafts_text()['count'], rv.source.drafts_text()['unaccepted']), (0, 0, 5))
        rv.accept_draft(kept[1][0]['id'])
        self.assertEqual((rv.listing()['toPush'], rv.source.drafts_text()['count'], rv.source.drafts_text()['unaccepted']), (1, 1, 4))
        self.assertIn('Which shared?', rv.source.drafts_text()['text'])
        case = threads['Lower case, please.']
        self.assertEqual((case['goesTo'], case['side'], case['start'], case['quote'], case['nth'], case['before'], case['after']),
                         ('GitHub', 'disk', 1, 'A1', 0, '', 'shared'))
        self.assertEqual([(entry['by'], entry['state'], entry['draftedBy']) for entry in case['entries']], [('user', 'draft', 'Claude')])
        shared = threads['Which shared?']
        self.assertEqual((shared['start'], shared['end'], shared['quote'], shared['before'], shared['after']), (21, 21, 'shared', 'l20', 'more'))
        # On the base's lines of a file the head deleted: by the head's line they stood at.
        gone = threads['Why gone?']
        self.assertEqual((gone['side'], gone['start'], gone['quote'], gone['anchorSide']), ('orig', 1, 'g', 'disk'))
        self.assertEqual((threads['Why this file?']['isFile'], threads['Why this file?']['quote']), (True, ''))
        # One wrong, none kept: a file the PR does not change, lines its file has not, nothing said.
        with self.assertRaises(review.Refusal) as refused:
            rv.source.add_drafts({'comments': [{'path': 'a.md', 'start': 1, 'text': 'Fine.'}, {'path': 'README.md', 'start': 1, 'text': 'x'},
                                               {'path': 'a.md', 'start': 9, 'text': 'x'}, {'path': 'a.md', 'start': 1, 'text': ' '}]})
        said = str(refused.exception)
        self.assertEqual((refused.exception.status, len(rv.listing()['threads'])), (400, 5))
        for why in ("Comment 2: ", "is not among the PR's changed files", 'Comment 3: ', 'has no lines 9-9: it has 3', 'Comment 4 says nothing'):
            self.assertIn(why, said)
        # Another review of two revisions takes none.
        plain = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, None, ''))
        with self.assertRaises(review.Refusal):
            plain.source.add_drafts({'comments': [{'path': 'a.md', 'start': 1, 'text': 'Fine.'}]})

    def test_the_agents_draft_accepted_is_the_users_own_as_it_reads_and_says_when(self):
        [(draft, _)] = self.rv.source.add_drafts({'comments': [{'path': 'a.md', 'start': 1, 'end': 1, 'text': 'Lower case, please.'}]})
        mine = self.drafted('b.md', 'Why this file?')
        entry = lambda: {thread['id']: thread for thread in self.rv.listing()['threads']}[draft['id']]['entries'][0]
        self.assertEqual((entry().get('draftedBy'), entry().get('accepted')), ('Claude', None))
        self.rv.accept_draft(draft['id'])
        accepted = entry()
        self.assertEqual((accepted['text'], accepted.get('draftedBy'), accepted['state']), ('Lower case, please.', None, 'draft'))
        self.assertLessEqual(draft['time'], accepted['accepted'])
        # Nothing to accept: the user's own, one accepted already, one the page has not.
        for comment_id, status in ((mine['id'], 409), (draft['id'], 409), ('gone', 404)):
            with self.assertRaises(review.Refusal) as refused:
                self.rv.accept_draft(comment_id)
            self.assertEqual(refused.exception.status, status)
        # Reworded by the agent since, it is the agent's draft, to accept anew.
        self.rv.source.add_drafts({'comments': [{'id': draft['id'], 'text': 'Lower case, as the others.'}]})
        self.assertEqual((entry().get('draftedBy'), entry().get('accepted')), ('Claude', None))
        # Reworded by the user, it is accepted as well; their own draft reworded is not.
        self.rv.edit_comment(draft['id'], 'Lower case.')
        self.rv.edit_comment(mine['id'], 'Why this file at all?')
        threads = {thread['id']: thread['entries'][0] for thread in self.rv.listing()['threads']}
        self.assertEqual((threads[draft['id']].get('draftedBy'), bool(threads[draft['id']].get('accepted')), threads[mine['id']].get('accepted')),
                         (None, True, None))
        # A review of another kind keeps no such draft.
        with self.assertRaises(review.Refusal) as refused:
            review.Review(scratch.session()).accept_draft(draft['id'])
        self.assertEqual(refused.exception.status, 404)

    def test_an_accept_taken_back_leaves_the_draft_the_agents_with_the_words_the_user_gave_it(self):
        [(draft, _)] = self.rv.source.add_drafts({'comments': [{'path': 'a.md', 'start': 1, 'end': 1, 'text': 'Lower case, please.'}]})
        mine = self.drafted('b.md', 'Why this file?')
        entry = lambda: {thread['id']: thread for thread in self.rv.listing()['threads']}[draft['id']]['entries'][0]
        leaves = lambda: (self.rv.listing()['toPush'], self.rv.source.drafts_text()['count'], self.rv.source.drafts_text()['unaccepted'])
        as_made = (entry(), leaves())
        self.assertEqual(as_made[1], (1, 1, 1))
        self.rv.accept_draft(draft['id'])
        self.assertEqual(leaves(), (2, 2, 0))
        self.rv.unaccept_draft(draft['id'])
        self.assertEqual((entry(), leaves()), as_made)
        # Accepted by rewording it: the user's words stay in it, to accept anew.
        self.rv.edit_comment(draft['id'], 'Lower case.')
        self.rv.unaccept_draft(draft['id'])
        self.assertEqual((entry()['text'], entry().get('draftedBy'), entry().get('accepted'), leaves()), ('Lower case.', 'Claude', None, (1, 1, 1)))
        # No accept to take back: the user's own, reworded too, one that is the agent's still, one the page has not.
        self.rv.edit_comment(mine['id'], 'Why this file at all?')
        for comment_id, status in ((mine['id'], 409), (draft['id'], 409), ('gone', 404)):
            with self.assertRaises(review.Refusal) as refused:
                self.rv.unaccept_draft(comment_id)
            self.assertEqual(refused.exception.status, status)
        # Nor one the pending review has as it reads: reworded since, it is a draft here again, and goes back.
        self.rv.accept_draft(draft['id'])
        drafts = self.rv.source.drafts()
        next(each for each in drafts['comments'] if each['id'] == draft['id'])['pushed'] = {'body': 'Lower case.'}
        self.rv.source.keep_drafts(drafts)
        with self.assertRaises(review.Refusal) as refused:
            self.rv.unaccept_draft(draft['id'])
        self.assertEqual((refused.exception.status, str(refused.exception)), (409, 'It is in your pending review on GitHub: delete it there.'))
        self.rv.edit_comment(draft['id'], 'Lower case, all of it.')
        self.rv.unaccept_draft(draft['id'])
        self.assertEqual((entry()['text'], entry().get('draftedBy')), ('Lower case, all of it.', 'Claude'))
        with self.assertRaises(review.Refusal) as refused:
            review.Review(scratch.session()).unaccept_draft(draft['id'])
        self.assertEqual(refused.exception.status, 404)

    def test_a_push_heads_the_pending_reviews_text_with_the_reviews_own(self):
        self.drafted('a.md', 'Lower case.')
        self.rv.comment({'key': listed(self.rv)['b.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'B1\n', 'isFile': True, 'text': 'Why this file?'})
        self.rv.set_outline({'body': 'Two nits.'})
        reviews = '/repos/me/docs/pulls/7/reviews'
        there = {('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'a.md', 'body': 'Lower case.'}]}
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 50, 'node_id': 'R50'}, **there})
        with patches[0], patches[1]:
            got = self.rv.source.push(threading.Lock())
        [(_, _, sent)] = [call for call in self.calls if call[0] == 'POST']
        # The user's text, then the comment GitHub takes on no line.
        self.assertEqual(sent['body'], 'Two nits.\n\n---\n\n**b.md**\n\n> B1\n\nWhy this file?')
        self.assertEqual((got['pushed'], got['review'], got['textLeft'], self.rv.outline_shown()['review']['body']), (2, 50, None, 'Two nits.'))
        # Edited here since: put there again.
        self.rv.set_review_text('Two nits, one of them small.', 'user')
        pending = {'id': 50, 'node_id': 'R50', 'state': 'PENDING', 'commit_id': self.head, 'body': sent['body']}
        patches = self.stand_in({('GET', reviews): [pending], ('PUT', f'{reviews}/50'): {}, **there})
        with patches[0], patches[1]:
            self.rv.source.push(threading.Lock())
        [(_, _, put)] = [call for call in self.calls if call[0] == 'PUT']
        self.assertEqual(put['body'], 'Two nits, one of them small.\n\n---\n\n**b.md**\n\n> B1\n\nWhy this file?')
        # Edited on GitHub since: left as it reads there, and the push says so.
        patches = self.stand_in({('GET', reviews): [{**pending, 'body': 'Rewritten on GitHub.'}], **there})
        with patches[0], patches[1]:
            got = self.rv.source.push(threading.Lock())
        self.assertEqual(({call[0] for call in self.calls}, got['textLeft']), ({'GET'}, "the review's text was edited on GitHub: left as it reads there"))

    def test_a_reply_under_a_draft_asks_the_agent_which_answers_under_it_and_rewords_the_draft(self):
        who = scratch.session()
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#7', who))
        key = listed(rv)['a.md']['key']
        mine = rv.comment({'key': key, 'side': 'disk', 'start': 2, 'end': 2, 'quote': 'shared', 'text': 'Shared with what?'})
        [(draft, _)] = rv.source.add_drafts({'comments': [{'path': 'a.md', 'start': 1, 'end': 1, 'text': 'Lower case, please.'}]})
        place = {'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1'}
        ask = rv.comment({**place, 'text': 'Say why.', 'thread': draft['id']})
        # No draft for GitHub: it waits for the session that made the review, under the draft it asks about.
        listing = rv.listing()
        threads = {thread['id']: thread for thread in listing['threads']}
        self.assertEqual((listing['delivery'], listing['askDelivery'], listing['toPush'], [c['id'] for c in listing['comments']], set(threads)),
                         ('github', 'message', 1, [ask['id']], {mine['id'], draft['id']}))
        said = lambda: [(entry['by'], entry.get('state'), entry['text']) for entry in {t['id']: t for t in rv.listing()['threads']}[draft['id']].get('asked', [])]
        self.assertEqual(([entry['text'] for entry in threads[draft['id']]['entries']], threads[draft['id']]['canAsk'], said()),
                         (['Lower case, please.'], True, [('user', 'draft', 'Say why.')]))
        self.assertNotIn('asked', threads[mine['id']])
        # The agent is told the draft as it reads, whose it is, and how to answer and to reword it; nothing of
        # the PR is to be changed.
        told = review.described(rv.comments(), rv)
        self.assertIn(f"Draft {draft['id']}, your draft, on a.md:1 (comment {ask['id']}, a reply under it):", told)
        self.assertIn('Lower case, please.', told)
        self.assertIn('Reply: Say why.', told)
        self.assertIn(f'--draft {rv.session}', told)
        self.assertNotIn('Make the changes asked for', told)
        rv.post(review.shared('channel'))
        self.assertTrue(rv.answer(ask['id'], 'The others are lower case.'))
        self.assertEqual(said(), [('user', 'sent', 'Say why.'), ('claude', None, 'The others are lower case.')])
        # Reworded by its id, it stands where it stood, the agent's draft; the user's own is the agent's too
        # once the agent reworded it.
        kept = rv.source.add_drafts({'comments': [{'id': draft['id'], 'text': 'Lower case, as the other headings are.'},
                                                  {'id': mine['id'], 'text': 'Shared with which file?'}]})
        self.assertEqual([(c['id'], c['text'], c['draftedBy'], c['start']) for c, _ in kept],
                         [(draft['id'], 'Lower case, as the other headings are.', 'Claude', 1), (mine['id'], 'Shared with which file?', 'Claude', 2)])
        # Both the agent's now, the user's own reworded too: none to push till accepted.
        self.assertEqual((rv.listing()['toPush'], said()[-1][2]), (0, 'The others are lower case.'))
        with self.assertRaises(review.Refusal) as refused:
            rv.source.add_drafts({'comments': [{'id': 'gone', 'text': 'Nothing.'}]})
        self.assertIn('the page has no draft gone', str(refused.exception))
        # A review no session made has no one to ask; GitHub's own thread is answered there.
        unowned = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#8', ''))
        unowned.comment({**place, 'key': listed(unowned)['a.md']['key'], 'text': 'Lower case, please.'})
        [thread] = unowned.listing()['threads']
        self.assertIs(thread['canAsk'], False)
        with self.assertRaises(review.Refusal) as refused:
            unowned.comment({**place, 'key': listed(unowned)['a.md']['key'], 'text': 'Say why.', 'thread': thread['id']})
        self.assertEqual(refused.exception.status, 409)
        with self.assertRaises(review.Refusal) as refused:
            rv.comment({**place, 'text': 'Say why.', 'thread': 'of-github'})
        self.assertEqual(refused.exception.status, 409)
        # The draft deleted, what was asked under it stays, one thread under its id, said to be under a removed draft.
        again = rv.comment({**place, 'text': 'And the title?', 'thread': draft['id']})
        rv.uncomment(draft['id'])
        left = {thread['id']: thread for thread in rv.listing()['threads']}
        self.assertEqual((set(left), [entry['id'] for entry in left[draft['id']]['entries'] if entry['by'] == 'user'],
                          left[draft['id']].get('goesTo'), left[draft['id']].get('underRemovedDraft')),
                         ({mine['id'], draft['id']}, [ask['id'], again['id']], None, True))
        self.assertNotIn('underRemovedDraft', left[mine['id']])
        # Each reply resolved by its own id, as each was a thread once, the conversation is resolved too; not while one is not.
        resolved = lambda comment_id: review.shared('channel').add_line(rv.folder / 'answers.jsonl',
                                                                        {'comment': comment_id, 'time': review.now(), 'resolved': True})
        resolved(ask['id'])
        self.assertIn(draft['id'], {thread['id'] for thread in rv.listing()['threads']})
        resolved(again['id'])
        self.assertEqual({thread['id'] for thread in rv.listing()['threads']}, {mine['id']})

    def test_a_comment_asked_of_the_agent_on_a_pr_is_a_conversation_that_turns_into_a_draft(self):
        who = scratch.session()
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#7', who))
        place = {'key': listed(rv)['a.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1'}
        ask = rv.comment({**place, 'text': 'Is upper case the spec style?', 'ask': True})
        # No draft for GitHub: it waits for the session that made the review, a thread of its own.
        listing = rv.listing()
        [thread] = listing['threads']
        self.assertEqual((listing['canAsk'], listing['toPush'], [c['id'] for c in listing['comments']], thread['id'], thread.get('goesTo')),
                         (True, 0, [ask['id']], ask['id'], None))
        # The agent is told it as a question about the PR, to answer and not to change.
        told = review.described(rv.comments(), rv)
        self.assertIn(f"(comment {ask['id']}):", told)
        self.assertIn('Ask: Is upper case the spec style?', told)
        self.assertIn('change no file of the PR', told)
        self.assertNotIn('Make the changes asked for', told)
        rv.post(review.shared('channel'))
        self.assertTrue(rv.answer(ask['id'], 'It is not: headings are lower case.'))
        reply = rv.comment({**place, 'text': 'Then draft it.', 'thread': ask['id']})
        rv.post(review.shared('channel'))
        self.assertTrue(rv.answer(reply['id'], 'Headings are lower case in the spec: "a1".'))
        first = next(entry['time'] for entry in rv.listing()['threads'][0]['entries'] if entry['by'] == 'claude')
        # Turned into a draft: by default the last answer, the agent's draft, the conversation under it.
        draft = rv.draft_thread(ask['id'])
        self.assertEqual((draft['id'], draft['text'], draft['draftedBy'], draft['start'], draft['quote']),
                         (ask['id'], 'Headings are lower case in the spec: "a1".', 'Claude', 1, 'A1'))
        listing = rv.listing()
        [thread] = listing['threads']
        self.assertEqual((thread['goesTo'], listing['toPush'], [e['text'] for e in thread['entries']], len(thread['asked'])),
                         ('GitHub', 0, ['Headings are lower case in the spec: "a1".'], 4))
        rv.accept_draft(ask['id'])
        self.assertEqual(rv.listing()['toPush'], 1)
        self.assertIn('Headings are lower case in the spec', rv.source.drafts_text()['text'])
        with self.assertRaises(review.Refusal) as refused:
            rv.draft_thread(ask['id'])
        self.assertEqual(refused.exception.status, 409)
        # Deleted, the conversation is its own again; an answer named turns into the draft, and with no
        # answer, the comment itself, the user's own.
        rv.uncomment(ask['id'])
        self.assertEqual(rv.draft_thread(ask['id'], first)['text'], 'It is not: headings are lower case.')
        other = rv.comment({**place, 'text': 'Lower case, please.', 'ask': True})
        self.assertNotIn('draftedBy', rv.draft_thread(other['id']))
        # A review no session made has no one to ask.
        unowned = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#8', ''))
        with self.assertRaises(review.Refusal) as refused:
            unowned.comment({**place, 'key': listed(unowned)['a.md']['key'], 'text': 'Why?', 'ask': True})
        self.assertEqual((refused.exception.status, unowned.listing()['canAsk']), (409, False))

    def test_the_agent_drafts_what_a_conversation_came_to_in_its_place_the_conversation_under_it(self):
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#7', scratch.session()))
        place = {'key': listed(rv)['a.md']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'A1', 'shown': 'A1'}
        ask = rv.comment({**place, 'text': 'Is upper case the spec style?', 'ask': True})
        # The agent is told how, by the comment's id.
        self.assertIn('{"comments": [{"thread": "<comment id>", "text": "<the comment>"}]}', review.described(rv.comments(), rv))
        rv.post(review.shared('channel'))
        reply = rv.comment({**place, 'text': 'Then draft it.', 'thread': ask['id']})
        rv.post(review.shared('channel'))
        other = rv.comment({**place, 'text': 'And this?', 'ask': True})
        # Named by the reply that asked for it, or by the comment that began it: one draft, of the conversation.
        kept = rv.source.add_drafts({'comments': [{'path': 'b.md', 'start': 1, 'text': 'Apart.'}, {'thread': reply['id'], 'text': ' Lower case, please. '}]})
        self.assertEqual([(comment['text'], is_placed) for comment, is_placed in kept], [('Lower case, please.', True), ('Apart.', True)])
        self.assertEqual(rv.source.pushed_form(kept[0][0])['where'], 'a.md:1')
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        draft = threads[ask['id']]
        self.assertEqual((draft['goesTo'], draft['start'], draft['quote'], draft['shown'], draft['entries'][0]['draftedBy'], [entry['text'] for entry in draft['asked']]),
                         ('GitHub', 1, 'A1', 'A1', 'Claude', ['Is upper case the spec style?', 'Then draft it.']))
        self.assertEqual((set(threads), threads[other['id']].get('goesTo')), ({ask['id'], other['id'], kept[1][0]['id']}, None))
        # One draft of each: it has one already, or is named twice; and none is kept with one refused.
        for items, why in (([{'thread': ask['id'], 'text': 'Again.'}], f"has a draft already, {ask['id']}: reword it"),
                           ([{'thread': other['id'], 'text': 'One.'}, {'thread': other['id'], 'text': 'Two.'}], 'Comment 2: '),
                           ([{'thread': other['id'], 'text': ' '}], 'says nothing'),
                           ([{'thread': other['id'], 'text': 'One.'}, {'thread': 'gone', 'text': 'x'}], 'no thread gone on GitHub, nor the page a discussion')):
            with self.assertRaises(review.Refusal) as refused:
                rv.source.add_drafts({'comments': items})
            self.assertIn(why, str(refused.exception))
        self.assertEqual(len(rv.source.drafts()['comments']), 2)

    def test_a_conversation_in_a_view_since_a_version_is_drafted_on_the_whole_prs_lines(self):
        self.many_pushes()
        since = self.chosen()
        with mock.patch.object(review.KINDS['revisions'].Source, 'reached_session', return_value='asked'):
            ask = since.comment({'key': listed(since)['long.md']['key'], 'side': 'orig', 'start': 11, 'end': 11, 'quote': 'l10', 'anchor': 11, 'anchorSide': 'disk',
                                 'text': 'Why gone?', 'ask': True})
        # l10 is the base's line, one lower in the version, which had a line more at its top.
        [(draft, _)] = since.source.add_drafts({'comments': [{'thread': ask['id'], 'text': 'Keep it.'}]})
        self.assertEqual([(c['id'], c['side'], c['start'], c['text']) for c in self.rv.source.drafts()['comments']], [(ask['id'], 'orig', 10, 'Keep it.')])
        [thread] = [thread for thread in since.listing()['threads'] if thread['id'] == draft['id']]
        self.assertEqual((thread['goesTo'], thread['start'], len(thread['asked'])), ('GitHub', 11, 1))

    def test_submit_pushes_the_drafts_and_the_text_then_submits_the_review_as_the_event_chosen(self):
        github, source = review.shared('github'), review.KINDS['revisions'].Source
        self.drafted('a.md', 'Lower case.')
        self.rv.set_outline({'body': 'One nit.'})
        text = lambda: self.rv.outline_shown()['review']['body']
        with self.assertRaises(review.Refusal) as refused:
            self.rv.source.submit('MERGE', threading.Lock())
        self.assertEqual(refused.exception.status, 400)
        # Without a token nothing is sent.
        with mock.patch.dict(os.environ), mock.patch.object(github, 'call') as called:
            os.environ.pop('GITHUB_TOKEN', None)
            got = self.rv.source.submit('COMMENT', threading.Lock())
        self.assertEqual((got['submitted'], got['error'], called.called), (False, 'the server has no GITHUB_TOKEN, which a push needs', False))
        # GitHub says no (your own PR takes no approval): its words, and the drafts stay in your pending review.
        reviews = '/repos/me/docs/pulls/7/reviews'
        there = {('GET', f'{reviews}/50/comments'): [{'id': 501, 'path': 'a.md', 'body': 'Lower case.'}]}
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 50, 'node_id': 'R50'}, **there})
        no = 'GitHub answered 422: Can not approve your own pull request'
        with patches[0], patches[1], mock.patch.object(github, 'submit', side_effect=github.Refused(no)):
            got = self.rv.source.submit('APPROVE', threading.Lock())
        self.assertEqual((got['submitted'], got['error'], got['pushed'], text()), (False, no, 1, 'One nit.'))
        self.assertEqual([thread['entries'][0]['state'] for thread in self.rv.listing()['threads']], ['pushed'])
        # Submitted as a comment: your pending review, as the push left it, by its id; the drafts are GitHub's
        # threads from then on, the text went with them, and GitHub is asked for the PR's comments anew.
        pending = {'id': 50, 'node_id': 'R50', 'state': 'PENDING', 'commit_id': self.head, 'body': 'One nit.'}
        url = 'https://github.com/me/docs/pull/7#pullrequestreview-50'
        patches = self.stand_in({('GET', reviews): [pending], ('POST', f'{reviews}/50/events'): {'id': 50, 'state': 'COMMENTED', 'html_url': url}, **there})
        with patches[0], patches[1], mock.patch.object(source, 'on_page_load') as asked_anew:
            got = self.rv.source.submit('COMMENT', threading.Lock())
        self.assertEqual((got['submitted'], got['state'], got['reviewUrl'], asked_anew.call_count), (True, 'COMMENTED', url, 1))
        self.assertEqual([call for call in self.calls if call[0] != 'GET'], [('POST', f'{reviews}/50/events', {'event': 'COMMENT'})])
        listing = self.rv.listing()
        self.assertEqual((listing['threads'], listing['toPush'], text()), ([], 0, ''))

    def test_submit_with_nothing_pending_is_a_review_of_the_event_alone(self):
        reviews = '/repos/me/docs/pulls/7/reviews'
        patches = self.stand_in({('GET', reviews): [], ('POST', reviews): {'id': 60, 'state': 'APPROVED', 'html_url': 'https://github.com/me/docs/pull/7#pullrequestreview-60'}})
        with patches[0], patches[1], mock.patch.object(review.KINDS['revisions'].Source, 'on_page_load'):
            got = self.rv.source.submit('APPROVE', threading.Lock())
        self.assertEqual((got['submitted'], got['state']), (True, 'APPROVED'))
        self.assertEqual([call for call in self.calls if call[0] == 'POST'], [('POST', reviews, {'commit_id': self.head, 'event': 'APPROVE'})])

    def test_a_thread_on_github_resolves_and_reopens_from_here(self):
        write(self.rv.folder, {'github.json': json.dumps({'data': self.github_data(), 'checked': time.time(),
                                                          'threads': [{'id': 'T11', 'root': 11, 'resolved': False}]})})
        threads = {thread['id']: thread for thread in self.rv.listing()['threads']}
        self.assertEqual((threads['gh-11']['canSettle'], threads['gh-13']['canSettle']), (True, False))
        settled = lambda verb, is_resolved: {('POST', '/graphql'): {'data': {verb: {'thread': {'isResolved': is_resolved, 'resolvedBy': {'login': 'me'}}}}}}
        patches = self.stand_in(settled('resolveReviewThread', True))
        with patches[0], patches[1]:
            self.assertEqual(self.rv.source.settle('gh-11', True, threading.Lock()), {'resolved': True, 'by': 'me'})
        self.assertEqual(self.calls[0][2]['variables'], {'t': 'T11'})
        resolved = lambda: {thread['id']: thread.get('isResolved') for thread in self.rv.listing()['threads']}['gh-11']
        # Resolved, it is still listed, said so: the page hides it till its Resolved shows them.
        self.assertIs(resolved(), True)
        patches = self.stand_in(settled('unresolveReviewThread', False))
        with patches[0], patches[1]:
            self.rv.source.settle('gh-11', False, threading.Lock())
        self.assertIs(resolved(), False)
        # One GitHub has not named (no token when it was read) is not resolved from here.
        with self.assertRaises(review.Refusal):
            self.rv.source.settle('gh-13', True, threading.Lock())

    def test_a_file_the_review_has_no_change_in_reads_as_each_revision_has_it(self):
        head = self.committed({'a.md': 'A1\nshared\n', 'img.txt': 'head\n'})
        rv = self.reviewed(head)
        self.assertEqual(rv.side_text(str(self.top / 'img.txt'), 'disk'), b'head\n')
        self.assertIsNone(rv.side_text(str(self.top / 'img.txt'), 'orig'))


class GerritChange(unittest.TestCase):
    """A review of a CL on Gerrit: the CL's commit against its parent with the description as a file, its
    threads on Gerrit at their lines, a reply in one a draft that is copied out, or pushed there as a draft
    of the user's with their sign-in, which no test has: depot_tools' helper is not looked for."""

    described = 'Parent:     0123abcd (base)\nAuthor:     me\nAuthorDate: 2026-12-01\nCommit:     me\nCommitDate: 2026-12-01\n\nAdd things\n\nBody line.\n'

    def setUp(self):
        self.gerrit = review.shared('gerrit')
        no_helper = mock.patch.object(self.gerrit, 'helper', return_value=None)
        no_helper.start()
        self.addCleanup(no_helper.stop)
        self.top = repo({'a.cc': 'one\ntwo\nthree\nfour\n', 'b.cc': 'b1\n'})
        self.base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', '-b', 'cl')
        write(self.top, {'a.cc': 'one\nTWO\nnew\nthree\nfour\n', 'b.cc': 'B1\n'})
        git(self.top, 'commit', '-qam', 'Add things')
        self.head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', self.base)
        self.rv = self.reviewed()

    def told(self):
        """What Gerrit says of the change, as fetch() leaves it: a thread on a line of the patch set (an AI's,
        answered), one on lines an older patch set had and the head has not, one on a line that moved since
        its patch set, one on the base's line, one on the description, one on the patch set as a whole and
        one on a file the review has not."""
        said = lambda id, path, text, patch_set=3, line=None, side='REVISION', replies=None, unresolved=True, ai=False: {
            'id': id, 'path': path, 'replies': replies, 'patchSet': patch_set, 'side': side, 'start': line, 'end': line,
            'unresolved': unresolved, 'author': 'rick', 'time': f'2026-12-0{len(id)}T10:00:0{id[-1]}Z', 'text': text, 'isAi': ai}
        comments = [said('c1', 'a.cc', 'Why upper case?', line=2, ai=True),
                    said('c1r2', 'a.cc', 'It reads louder.', line=2, replies='c1'),
                    said('c3', 'a.cc', 'Drop this.', patch_set=1, line=3, unresolved=False),
                    said('c4', 'a.cc', 'Keep three.', patch_set=2, line=3),
                    said('c5', 'a.cc', 'It read fine.', line=2, side='PARENT'),
                    said('c6', '/COMMIT_MSG', 'Say why.', line=9),
                    said('c7', '/PATCHSET_LEVEL', 'Looks good.', unresolved=False),
                    said('c8', 'gone.cc', 'Still needed?', patch_set=1, line=5)]
        places = {'c1': {'quote': 'TWO', 'line': 2, 'before': 'one', 'after': 'new'},
                  'c3': {'quote': 'old three', 'line': 3, 'before': 'TWO', 'after': 'four'},
                  'c4': {'quote': 'three', 'line': 3, 'before': 'TWO', 'after': 'four'},
                  'c5': {'quote': 'two', 'line': 2, 'before': 'one', 'after': 'three'},
                  'c6': {'quote': 'Body line.', 'line': 9, 'before': 'Add things', 'after': ''},
                  'c7': {}, 'c8': {'quote': 'g5', 'line': 5, 'before': 'g4', 'after': ''}}
        change = {'project': 'proj/src', 'number': 77, 'title': 'Add things', 'state': 'open', 'author': 'me', 'patchSet': 3, 'unresolved': 6}
        return {'data': {'change': change, 'comments': comments, 'message': self.described}, 'places': places,
                'fetched': time.time(), 'checked': time.time(), 'error': None}

    def reviewed(self, cl='https://gerrit.example.com/c/proj/src/+/77', head=None, base=None):
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()) as self.fetched:
            return review.Review(review.KINDS['revisions'].revisions_review(str(self.top), base, head or self.head, None, '', cl))

    def threads(self):
        return {thread['id']: thread for thread in self.rv.listing()['threads']}

    def test_a_change_is_named_by_its_number_its_address_or_crrev(self):
        named = self.gerrit.named
        self.assertEqual(named('8801574'), (None, 8801574))
        self.assertEqual(named('https://crrev.com/c/8801574'), (self.gerrit.HOST, 8801574))
        self.assertEqual(named('https://chromium-review.googlesource.com/c/chromium/src/+/8801574/11'), ('chromium-review.googlesource.com', 8801574))
        self.assertEqual(named('gerrit.example.com/c/proj/src/+/77'), ('gerrit.example.com', 77))
        self.assertIsNone(named('a branch'))

    def test_a_number_alone_is_on_the_host_depot_tools_keeps_for_its_branch_which_is_its_head(self):
        git(self.top, 'config', 'branch.cl.gerritissue', '77')
        git(self.top, 'config', 'branch.cl.gerritserver', 'https://gerrit.example.com')
        rv = self.reviewed(cl='77', head='')
        self.assertEqual(rv.session, self.rv.session)
        self.assertEqual(self.fetched.call_args.args[:2], ('gerrit.example.com', 77))
        self.assertEqual((rv.source.of['head'], rv.source.of['base']), (self.head, self.base))
        # No branch is another number's: Gerrit's default host.
        self.assertEqual(review.KINDS['revisions'].cl_of(self.top, '78'), (self.gerrit.HOST, 78))
        with self.assertRaises(review.Refusal):
            review.KINDS['revisions'].revisions_review(str(self.top), None, self.head, 'me/docs#7', '', '77')

    def test_its_review_is_the_commit_against_its_parent_with_the_description_as_a_file(self):
        self.assertEqual(self.rv.session, f"cl-gerrit_example_com-77-{review.sha(str(self.top).encode())[:6]}")
        files = listed(self.rv)
        self.assertEqual(set(files), {'a.cc', 'b.cc', 'COMMIT_MSG'})
        self.assertEqual(self.rv.opened(files['COMMIT_MSG']['key'])['texts']['disk']['text'], self.described)
        self.assertEqual((files['COMMIT_MSG']['prAnchor'], files['a.cc']['prAnchor']), ('/COMMIT_MSG', 'a.cc'))
        listing = self.rv.listing()
        at = 'https://gerrit.example.com/c/proj/src/+/77'
        self.assertEqual([listing[name] for name in ('title', 'delivery', 'forge', 'pr', 'prUrl', 'prFilesUrl', 'prTitle', 'prState')],
                         ['proj/src#77', 'gerrit', 'gerrit', 'proj/src#77', at, f'{at}/3', 'Add things', 'open'])
        links = [option['text'] for option in review.copy_options(str(self.top / 'a.cc'), self.rv.source.listing_extra(), self.rv.source.forge) if option['id'] == 'pr']
        self.assertEqual(links, [f'{at}/3/a.cc'])

    def test_its_threads_on_gerrit_stand_at_their_lines_resolved_or_not(self):
        threads = self.threads()
        self.assertEqual(set(threads), {f'gr-c{n}' for n in (1, 3, 4, 5, 6, 7, 8)})
        files = listed(self.rv)
        on = lambda id: tuple(threads[id].get(name) for name in ('side', 'start', 'end', 'quote', 'isResolved', 'note'))
        # On the patch set's line, as it reads; each comment its author's, an AI's said so, with its address.
        self.assertEqual(on('gr-c1'), ('disk', 2, 2, 'TWO', False, 'unresolved'))
        first = threads['gr-c1']
        self.assertEqual((first['key'], first['origin'], first['canReply'], first['canSettle']), (files['a.cc']['key'], 'Gerrit', True, True))
        self.assertEqual([(entry['by'], entry['author'], entry['text']) for entry in first['entries']],
                         [('gerrit', 'rick (AI)', 'Why upper case?'), ('gerrit', 'rick', 'It reads louder.')])
        self.assertEqual([entry.get('isAi') for entry in first['entries']], [True, None])
        self.assertEqual((first['entries'][0]['url'], first['url']), ('https://gerrit.example.com/c/proj/src/+/77/comment/c1/',
                                                                      'https://gerrit.example.com/c/proj/src/+/77/comment/c1r2/'))
        # Lines of an older patch set the head has not: on the line it was at, outdated, as they were.
        self.assertEqual(on('gr-c3') + (threads['gr-c3'].get('isOutdated'),), ('disk', 3, 3, 'old three', True, 'resolved · patch set 1', True))
        # A line that moved since its patch set: where it is now.
        self.assertEqual(on('gr-c4') + (threads['gr-c4'].get('isOutdated'),), ('disk', 4, 4, 'three', False, 'unresolved · patch set 2', None))
        # On the base's line, which the head changed.
        self.assertEqual(on('gr-c5')[:4], ('orig', 2, 2, 'two'))
        # On the description, by Gerrit's numbers of its lines.
        self.assertEqual((threads['gr-c6']['key'],) + on('gr-c6')[:4], (files['COMMIT_MSG']['key'], 'disk', 9, 9, 'Body line.'))
        # On the patch set as a whole, and on a file the review has not: on the description's file, whole.
        for id, note in (('gr-c7', 'resolved · on the patch set'), ('gr-c8', 'unresolved · patch set 1 · on gone.cc:5, not in this review')):
            self.assertEqual((threads[id]['key'], threads[id]['isFile'], threads[id]['note']), (files['COMMIT_MSG']['key'], True, note))

    def test_a_reply_in_a_thread_is_a_draft_at_the_threads_lines_copied_out_with_the_threads_address(self):
        thread = self.threads()['gr-c4']
        # The page sends the thread's place as it had it: the draft takes the thread's own.
        reply = self.rv.comment({'key': thread['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'one', 'text': 'Kept.', 'thread': 'gr-c4'})
        listing = self.rv.listing()
        ids = [each['id'] for each in listing['threads']]
        # The draft follows the thread it answers.
        self.assertEqual(ids.index(reply['id']), ids.index('gr-c4') + 1)
        draft = next(each for each in listing['threads'] if each['id'] == reply['id'])
        at = 'https://gerrit.example.com/c/proj/src/+/77'
        self.assertEqual([draft.get(name) for name in ('start', 'end', 'quote', 'goesTo', 'replyTo', 'replyToAuthor', 'lineUrl')],
                         [4, 4, 'three', 'Gerrit', 'gr-c4', 'rick', f'{at}/comment/c4/'])
        self.assertEqual(listing['toPush'], 1)
        on_line = self.rv.comment({'key': listed(self.rv)['b.cc']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'B1', 'text': 'Why?'})
        self.assertEqual(next(each for each in self.rv.listing()['threads'] if each['id'] == on_line['id'])['lineUrl'], f'{at}/3/b.cc#1')
        got = self.rv.source.drafts_text()
        self.assertEqual((got['count'], got['left']), (2, 0))
        self.assertEqual(got['text'].split('\n\n---\n\n'), [
            f'**[a.cc:4, a reply in its thread on Gerrit]({at}/comment/c4/)**\n\n> three\n\nKept.',
            f'**[b.cc:1]({at}/3/b.cc#1)**\n\n> B1\n\nWhy?'])
        # Asked of the agent instead, with no session to ask: refused, and no draft is made.
        with self.assertRaises(review.Refusal):
            self.rv.comment({'key': thread['key'], 'side': 'disk', 'start': 4, 'end': 4, 'text': 'What does it mean?', 'thread': 'gr-c4', 'ask': True})
        self.assertEqual(self.rv.listing()['toPush'], 2)

    def test_the_agent_drafts_a_reply_in_a_thread_by_its_id(self):
        kept = self.rv.source.add_drafts({'comments': [{'thread': 'gr-c6', 'text': 'Reworded.'}, {'path': 'a.cc', 'start': 3, 'text': 'A note.'}]})
        self.assertEqual([self.rv.source.pushed_form(comment)['where'] for comment, _ in kept],
                         ['COMMIT_MSG:9, a reply in its thread on Gerrit', 'a.cc:3'])
        self.assertEqual([is_placed for _, is_placed in kept], [True, True])
        draft = next(each for each in self.rv.listing()['threads'] if each.get('replyTo') == 'gr-c6')
        self.assertEqual((draft['start'], draft['quote'], draft['entries'][0]['text']), (9, 'Body line.', 'Reworded.'))
        with self.assertRaises(review.Refusal) as refused:
            self.rv.source.add_drafts({'comments': [{'thread': 'gr-none', 'text': 'Where?'}]})
        self.assertIn('no thread gr-none', str(refused.exception))

    def test_a_draft_posted_by_hand_is_found_in_its_thread_said_after_it_and_leaves_the_drafts(self):
        source = self.rv.source
        kept = source.add_drafts({'comments': [{'thread': 'gr-c4', 'text': 'Done.'}, {'thread': 'gr-c1', 'text': 'Done.'},
                                               {'path': 'b.cc', 'start': 1, 'text': 'Why  upper\ncase?'}]})
        ids = [comment['id'] for comment, _ in kept]
        for each in ids:
            source.accept_draft(each)
        drafted = lambda: [comment['id'] for comment, _ in source.drafted()]
        self.assertEqual((self.rv.listing()['toPush'], source.drafts_text()['count']), (3, 3))
        self.assertFalse(hasattr(source, 'mark_posted'))
        cache = source.forge_cache()
        told = lambda comments: review.write_atomic(source.review.folder / 'gerrit.json',
                                                    json.dumps({**cache, 'data': {**cache['data'], 'comments': cache['data']['comments'] + comments}}).encode())
        said = lambda time: [
            {**cache['data']['comments'][3], 'id': 'c4r', 'replies': 'c4', 'text': ' Done.\n', 'time': time},
            {**cache['data']['comments'][0], 'id': 'cb', 'path': 'b.cc', 'start': 1, 'end': 1, 'text': 'Why upper case?', 'time': time}]
        # The same words said there before the draft was made are not the draft posted.
        told(said('2020-01-01T10:00:00Z'))
        self.assertEqual(drafted(), ids)
        # Gerrit's thread has a later reply that reads as the draft does: posted, and the same words drafted
        # for another thread are not. One on lines is posted once a thread there starts with its words.
        told(said('2999-01-01T10:00:00Z'))
        self.assertEqual((drafted(), self.rv.listing()['toPush'], source.drafts_text()['count']), ([ids[1]], 1, 1))
        self.assertEqual([each['id'] for each in self.rv.listing()['threads'] if each.get('goesTo')], [ids[1]])

    def test_a_draft_whose_thread_was_answered_and_resolved_since_leaves_the_drafts_with_what_was_asked_under_it(self):
        who = scratch.session()
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), None, self.head, None, who,
                                                                          'https://gerrit.example.com/c/proj/src/+/77'))
        source = rv.source
        kept = source.add_drafts({'comments': [{'thread': 'gr-c4', 'text': 'Done, three kept.', 'resolved': True},
                                               {'thread': 'gr-c1', 'text': 'Done.'}, {'thread': 'gr-c3', 'text': 'Dropped now.'}]})
        ids = [comment['id'] for comment, _ in kept]
        for each in ids:
            source.accept_draft(each)
        thread = next(each for each in rv.listing()['threads'] if each['id'] == 'gr-c4')
        ask = rv.comment({'key': thread['key'], 'side': 'disk', 'start': 4, 'end': 4, 'quote': 'three', 'text': 'Why kept?', 'thread': ids[0]})
        self.assertEqual(rv.listing()['toPush'], 3)
        cache = source.forge_cache()
        comments = cache['data']['comments']
        told = lambda *said: review.write_atomic(rv.folder / 'gerrit.json', json.dumps({**cache, 'data': {**cache['data'], 'comments': comments + list(said)}}).encode())
        answered = lambda time, unresolved=False: {**comments[3], 'id': 'c4r', 'replies': 'c4', 'text': 'Acknowledged', 'time': time, 'unresolved': unresolved}
        # Answered there in other words, still open: the draft stays, the user's to post or delete.
        told(answered('2999-01-01T10:00:00Z', unresolved=True))
        self.assertEqual([c['id'] for c, _ in source.drafted()], ids)
        # Answered and resolved there before the draft was made: the draft stays too, a reply to a resolved thread.
        told(answered('2020-01-01T10:00:00Z'))
        self.assertEqual([c['id'] for c, _ in source.drafted()], ids)
        # Answered and resolved after it: overtaken, it leaves the drafts and their count, as a posted one
        # does; what was asked under it is the thread's, which the page hides as resolved there. gr-c3, resolved
        # before its draft was made, keeps it.
        told(answered('2999-01-01T10:00:00Z'))
        listing = rv.listing()
        threads = {each['id']: each for each in listing['threads']}
        self.assertEqual(([c['id'] for c, _ in source.drafted()], listing['toPush']), (ids[1:], 2))
        self.assertNotIn(ids[0], threads)
        self.assertEqual((threads['gr-c4']['isResolved'], 'replied' in threads['gr-c4'], [entry['id'] for entry in threads['gr-c4']['asked']]),
                         (True, False, [ask['id']]))
        self.assertEqual((threads['gr-c3']['isResolved'], threads['gr-c3']['replied']), (True, ids[2]))
        self.assertEqual(source.gone_replies(), {ids[0]: 'gr-c4'})

    def test_a_work_tree_review_has_the_cl_s_threads_at_their_lines_in_the_edits_not_committed(self):
        git(self.top, 'checkout', '-q', 'cl')
        # Uncommitted: a line put over the patch set's TWO, three reworded, and a new file.
        write(self.top, {'a.cc': 'zero\none\nTWO\nnew\nTHREE\nfour\n', 'c.cc': 'c1\n'})
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        rv = review.Review(name)
        self.assertEqual(name, f"{self.rv.session}-tree")
        self.assertEqual((rv.source.of['head'], rv.source.of['base']), (self.head, self.base))
        files = listed(rv)
        self.assertEqual(set(files), {'a.cc', 'b.cc', 'c.cc', 'COMMIT_MSG'})
        self.assertEqual(rv.opened(files['a.cc']['key'])['texts']['disk']['text'], 'zero\none\nTWO\nnew\nTHREE\nfour\n')
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        on = lambda id: tuple(threads[id].get(name) for name in ('start', 'end', 'quote', 'isOutdated'))
        # The patch set's line where it is now; one whose line reads otherwise now, outdated where it stood:
        # under TWO, not at its old number, which the line put over moved.
        self.assertEqual(on('gr-c1'), (3, 3, 'TWO', None))
        self.assertEqual(on('gr-c4'), (4, 4, 'three', True))
        # The page leaves the outdated one there, and finds the other by its quote.
        self.assertEqual([threads[id].get('isPlaced') for id in ('gr-c1', 'gr-c4')], [None, True])
        # The lines that stood over and under it in its patch set tell the page what is there now, or that nothing is.
        self.assertEqual([threads['gr-c4'].get(name) for name in ('before', 'after')], ['TWO', 'four'])
        # The page loading reads the work tree again; the CL's own review is untouched.
        write(self.top, {'a.cc': 'one\nTWO\nnew\nthree\nfour\n'})
        with mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target)):
            rv.source.on_page_load(threading.Lock())
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        self.assertEqual(on('gr-c4'), (4, 4, 'three', None))
        self.assertEqual(self.rv.opened(listed(self.rv)['a.cc']['key'])['texts']['disk']['text'], 'one\nTWO\nnew\nthree\nfour\n')
        with self.assertRaises(review.Refusal):
            review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', None, True)

    def test_a_work_tree_review_leaves_out_untracked_files_outside_the_cl_s_folders(self):
        git(self.top, 'checkout', '-q', 'cl')
        # A CL's files in a folder of their own, and what a sync for another branch left untracked elsewhere.
        write(self.top, {'mod/m.cc': 'm1\n'})
        git(self.top, 'add', 'mod/m.cc')
        git(self.top, 'commit', '-qm', 'Add things too')
        self.head = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, {'mod/new.cc': 'n\n', 'mod/test/t.cc': 't\n', 'c.cc': 'c1\n',
                         'third_party/lib/cipher.c': 'x\n', 'other/known.cc': 'k\n'})
        git(self.top, 'add', '-N', 'other/known.cc')
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            name = review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        rv = review.Review(name)
        self.assertEqual(set(listed(rv)), {'a.cc', 'b.cc', 'c.cc', 'mod/m.cc', 'mod/new.cc', 'mod/test/t.cc', 'other/known.cc', 'COMMIT_MSG'})
        # Each read of the work tree says so of the file, so a record that had it lets it go.
        texts = review.KINDS['revisions'].tree_texts(rv.source.of)
        self.assertEqual((texts['third_party/lib/cipher.c'], texts['mod/new.cc']), (None, b'n\n'))

    def test_a_work_tree_review_keeps_its_texts_while_another_branch_is_checked_out_and_says_why(self):
        # Several CLs share the clone, each checked out in turn: with another CL's branch checked out, its
        # work tree compared with this CL's base would show this CL's files taken away and the other's added.
        git(self.top, 'checkout', '-q', 'cl')
        git(self.top, 'config', 'branch.cl.gerritissue', '77')
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        is_run_now = mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        tree = review.Review(name)
        texts = lambda: {path: tree.opened(file['key'])['texts']['disk']['text'] for path, file in listed(tree).items()}
        was = texts()
        git(self.top, 'checkout', '-q', '-f', '-b', 'other', self.base)
        write(self.top, {'o.cc': 'other\n'})
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            tree.source.on_page_load(threading.Lock())
        self.assertEqual(texts(), was)
        told = "The work tree is on other, not this CL's cl"
        self.assertEqual(tree.listing()['treeElsewhere'], f'{told}: showing the last read')
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()), self.assertRaises(review.Refusal) as refused:
            review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        self.assertIn(told, str(refused.exception))
        # Back on the CL's branch, the next read is of its work tree again, and the page says nothing more.
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'a.cc': 'one\nTWO\nback\n'})
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            tree.source.on_page_load(threading.Lock())
        self.assertNotIn('treeElsewhere', tree.listing())
        self.assertEqual(texts()['a.cc'], 'one\nTWO\nback\n')

    def test_a_session_editing_a_cl_s_work_tree_opens_its_work_tree_review_whoever_made_it(self):
        git(self.top, 'checkout', '-q', 'cl')
        who, a = scratch.session(), str(self.top / 'a.cc')
        scratch.hook('pre', who, self.top, 'Edit', {'file_path': a})
        write(self.top, {'a.cc': 'zero\none\nTWO\nnew\nthree\nfour\n'})
        scratch.hook('post', who, self.top, 'Edit', {'file_path': a})
        # No work tree review yet: the session's own; the CL's own review is of its commit, not of the edits.
        self.assertEqual(review.current_review(who, [a]), who)
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            tree = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, 'another', 'https://gerrit.example.com/c/proj/src/+/77', True)
        # Made by another session, it shows the CL's threads beside this one's edits: the one the row opens.
        self.assertEqual(review.current_review(who, [a]), tree)
        # A file outside its work tree, another repository's, leaves it the one the row opens: the
        # session's own review shows that file. With none of its files in the work tree, the session's own.
        self.assertEqual(review.current_review(who, [a, str(scratch.home / 'elsewhere.py')]), tree)
        self.assertEqual(review.current_review(who, [str(scratch.home / 'elsewhere.py')]), who)
        # Opened from this session's row, a thread's ask there (Ask Claude) reaches this session's next
        # message, not the one of the session that made the review.
        printed = io.StringIO()
        with mock.patch('sys.argv', ['review.py', '--session', who, '--current', a]), \
                mock.patch.object(review.shared('server'), 'running', return_value=True), contextlib.redirect_stdout(printed):
            review.main()
        self.assertIn(f'/s/{tree}/', printed.getvalue())
        rv = review.Review(tree)
        self.assertEqual(rv.reached_session(), who)
        thread = next(each for each in rv.listing()['threads'] if each['id'] == 'gr-c1')
        rv.comment({'key': thread['key'], 'side': 'disk', 'start': 3, 'end': 3, 'text': 'Why loud?', 'thread': 'gr-c1', 'ask': True})
        self.assertTrue((review.store / who / 'review' / 'unwatched-comment').is_file())
        told = {}
        for session in ('another', who):
            with mock.patch('sys.stdin', io.StringIO(json.dumps({'session_id': session}))), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                review.prompt_hook()
            told[session] = out.getvalue()
        self.assertEqual(told['another'], '')
        self.assertIn('Why loud?', told[who])
        # Made again by the session that made it: its comments reach that one again.
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()), \
                mock.patch('sys.argv', ['review.py', '--session', 'another', '--git', str(self.top),
                                        '--cl', 'https://gerrit.example.com/c/proj/src/+/77', '--tree']), \
                mock.patch.object(review.shared('server'), 'running', return_value=True), contextlib.redirect_stdout(io.StringIO()):
            review.main()
        self.assertEqual((review.Review(tree).reached_session(), tree in review.heard(who), tree in review.heard('another')),
                         ('another', False, True))
        # The page names that session, which made it: no record, so by its id.
        self.assertEqual(review.Review(tree).listing()['askSession'], 'session another')
        # A session reading the CL's threads (its tab moved to the page by hand) works the CL: tied to it, by title.
        with mock.patch('sys.argv', ['review.py', '--session', who, '--threads', tree]), \
                mock.patch.object(self.gerrit, 'fetch', return_value=self.told()), contextlib.redirect_stdout(io.StringIO()):
            review.main()
        self.assertEqual((review.Review(tree).reached_session(), tree in review.heard(who)), (who, True))
        self.assertEqual(review.Review(tree).listing()['askSession'], review.info_of(review.store / who)['title'])
        self.assertIsNone(review.Review(who).listing()['askSession'])

    def test_a_work_tree_review_and_the_cl_s_own_keep_the_same_drafts_a_reply_under_its_thread_on_both(self):
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'a.cc': 'zero\none\nTWO\nnew\nthree\nfour\n'})
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            tree = review.Review(review.KINDS['revisions'].revisions_review(
                str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True))
        # Drafted on the CL's page: on the work tree's too, at the thread's lines there.
        self.rv.source.add_drafts({'comments': [{'thread': 'gr-c4', 'text': 'Kept.'}]})
        at = lambda rv: [(each['start'], each['entries'][0]['text']) for each in rv.listing()['threads'] if each.get('replyTo') == 'gr-c4']
        self.assertEqual((at(self.rv), at(tree)), ([(4, 'Kept.')], [(5, 'Kept.')]))
        # Drafted on the work tree's page: on the CL's too, one file's drafts for both.
        thread = next(each for each in tree.listing()['threads'] if each['id'] == 'gr-c1')
        tree.comment({'key': thread['key'], 'side': 'disk', 'start': 3, 'end': 3, 'text': 'Louder.', 'thread': 'gr-c1'})
        at = lambda rv: [(each['start'], each['entries'][0]['text']) for each in rv.listing()['threads'] if each.get('replyTo') == 'gr-c1']
        self.assertEqual((at(self.rv), at(tree)), ([(2, 'Louder.')], [(3, 'Louder.')]))
        # The agent's reply is not to push till accepted, on either page for both.
        self.assertEqual((self.rv.listing()['toPush'], tree.listing()['toPush']), (1, 1))
        tree.accept_draft(next(each['id'] for each in tree.listing()['threads'] if each.get('replyTo') == 'gr-c4'))
        self.assertEqual((self.rv.listing()['toPush'], tree.listing()['toPush']), (2, 2))
        self.assertFalse((tree.folder / 'gerrit-drafts.json').exists())
        # Those a work tree's review kept in its own record before are taken over.
        write(tree.folder, {'gerrit-drafts.json': json.dumps({'comments': [{'id': 'old1', 'text': 'Before.', 'replyTo': 'gr-c6'}]})})
        self.assertEqual(len(self.rv.source.drafts()['comments']), 2)
        self.assertEqual([c['id'] for c in tree.source.drafts()['comments']][-1], 'old1')
        self.assertEqual(len(self.rv.source.drafts()['comments']), 3)
        self.assertFalse((tree.folder / 'gerrit-drafts.json').exists())

    def test_the_threads_are_printed_with_the_drafts_that_answer_them_and_the_other_drafts_after(self):
        self.rv.source.add_drafts({'comments': [{'thread': 'gr-c6', 'text': 'Reworded.'}, {'path': 'a.cc', 'start': 3, 'text': 'A note.'}]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            review.forge_threads(self.rv.session)
        said = out.getvalue()
        under = said[said.index('Thread gr-c6'):said.index('Thread gr-c7')]
        self.assertRegex(under, r"Draft \w+, Claude's, for the user to accept, not on Gerrit yet:\n```\nReworded\.\n```")
        self.assertRegex(said[said.index("1 draft on the page in no thread of Gerrit's:"):], r"a\.cc:3\nDraft \w+, .*\n```\nA note\.")

    def test_a_reply_drafted_by_the_command_asks_gerrit_again_where_what_the_record_has_is_old(self):
        told = self.told()
        told['data']['comments'].append({**told['data']['comments'][0], 'id': 'c9', 'text': 'New since.', 'time': '2026-12-09T10:00:00Z'})
        drafted = lambda: review.draft(self.rv.session)
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'comments': [{'thread': 'gr-c9', 'text': 'Done.'}]}))), \
                contextlib.redirect_stdout(io.StringIO()), mock.patch.object(self.gerrit, 'fetch', return_value=told) as fetched:
            # Fresh: Gerrit is not asked, and a thread it has not told of is none.
            with self.assertRaises(SystemExit) as refused:
                drafted()
            self.assertIn('no thread gr-c9', str(refused.exception))
            self.assertFalse(fetched.called)
        cache = self.rv.source.forge_cache()
        write(self.rv.folder, {'gerrit.json': json.dumps({**cache, 'checked': time.time() - 3600})})
        with mock.patch('sys.stdin', io.StringIO(json.dumps({'comments': [{'thread': 'gr-c9', 'text': 'Done.'}]}))), \
                contextlib.redirect_stdout(io.StringIO()), mock.patch.object(self.gerrit, 'fetch', return_value=told) as fetched:
            drafted()
        self.assertTrue(fetched.called)
        self.assertEqual([c['replyTo'] for c, _ in self.rv.source.drafted()], ['gr-c9'])

    def test_a_work_tree_review_has_a_thread_on_a_file_the_work_tree_renamed_on_the_file_as_named_now(self):
        git(self.top, 'checkout', '-q', 'cl')
        test_text = ''.join(f't{n}\n' for n in range(1, 9))
        write(self.top, {'t.html': test_text, 'u.html': 'other\n'})
        git(self.top, 'add', 't.html', 'u.html')
        git(self.top, 'commit', '-qm', 'Add tests')
        # Uncommitted: t.html renamed and a line of it edited; another file of its kind, unlike it.
        os.rename(self.top / 't.html', self.top / 't.https.html')
        write(self.top, {'t.https.html': test_text.replace('t2\n', 'T2\n'), 'v.html': 'v1\n'})
        told = self.told()
        told['data']['comments'] += [
            {'id': 'c9', 'path': 't.html', 'replies': None, 'patchSet': 3, 'side': 'REVISION', 'start': 5, 'end': 5, 'unresolved': True,
             'author': 'rick', 'time': '2026-12-09T10:00:09Z', 'text': 'Rename it.', 'isAi': False},
            {'id': 'c10', 'path': 't.html', 'replies': None, 'patchSet': 3, 'side': 'REVISION', 'start': 2, 'end': 2, 'unresolved': True,
             'author': 'rick', 'time': '2026-12-09T10:00:10Z', 'text': 'Why t2?', 'isAi': False}]
        told['places'].update({'c9': {'quote': 't5', 'line': 5, 'before': 't4', 'after': 't6'},
                               'c10': {'quote': 't2', 'line': 2, 'before': 't1', 'after': 't3'}})
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True))
        files = listed(rv)
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        on = lambda id: tuple(threads[id].get(name) for name in ('key', 'start', 'quote', 'isOutdated', 'note'))
        # At its line in the renamed file; one on the line edited since, outdated there.
        self.assertEqual(on('gr-c9'), (files['t.https.html']['key'], 5, 't5', None, 'unresolved · made on t.html'))
        self.assertEqual(on('gr-c10'), (files['t.https.html']['key'], 2, 't2', True, 'unresolved · made on t.html'))
        # A file no file of the review is like stays on the description's.
        self.assertEqual(threads['gr-c8']['key'], files['COMMIT_MSG']['key'])
        # Git, slow in a large repository, is asked before the records' lock, and the listing under it asks none.
        review.texts_checked_out.clear()
        rv.ask_git()
        with git_asked() as asked:
            rv.listing()
        self.assertEqual(asked, [])
        # The renamed file rewritten, like the old one no more: found anew.
        (rv.record / 'head' / files['t.https.html']['key']).write_text('nothing\nof\nit\n')
        threads = {thread['id']: thread for thread in rv.listing()['threads']}
        self.assertEqual(threads['gr-c9']['key'], files['COMMIT_MSG']['key'])

    def test_a_work_tree_review_has_a_view_since_the_latest_patch_set_rebased_onto_its_base(self):
        # The patch set is the CL's commit on the old base; the clone rebased it onto a newer one, which adds
        # five and u.cc, and reworded three since, not committed yet.
        git(self.top, 'checkout', '-q', self.base)
        write(self.top, {'a.cc': 'one\ntwo\nthree\nfour\nfive\n', 'u.cc': 'u1\n'})
        git(self.top, 'add', 'u.cc')
        git(self.top, 'commit', '-qam', 'Upstream')
        git(self.top, 'checkout', '-q', '-b', 'rebased')
        git(self.top, 'cherry-pick', self.head)
        local = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nfour\nfive\n'})
        # Untracked: a tool's file in a hidden folder, which neither view lists.
        (self.top / '.cache').mkdir()
        write(self.top, {'.cache/state.json': '{}\n'})
        told = self.told()
        told['data']['change']['revision'] = self.head
        cl = 'https://gerrit.example.com/c/proj/src/+/77'
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, local, None, '', cl, True)
        tree = review.Review(name)
        self.assertEqual([view['name'] for view in tree.listing()['views']], [name])
        with mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target)):
            tree.source.on_page_load(threading.Lock())
        since = review.Review(f'{name}-since')
        self.assertEqual(since.source.of['since']['patchSet'], 3)
        self.assertEqual([(view['name'], view['isChosen']) for view in since.listing()['views']], [(name, False), (f'{name}-since', True)])
        # Every file of the CL, none the new base brought in; a.cc's one change since the patch set is three's.
        files = listed(since)
        self.assertEqual(set(files), {'a.cc', 'b.cc', 'COMMIT_MSG'})
        self.assertEqual(since.opened(files['a.cc']['key'])['texts']['orig']['text'], 'one\nTWO\nnew\nthree\nfour\nfive\n')
        self.assertEqual(since.opened(files['b.cc']['key'])['texts']['orig']['text'], 'B1\n')
        self.assertEqual((files['b.cc']['pending'], files['b.cc']['all']), (None, None))
        self.assertEqual(set(listed(tree)), {'a.cc', 'b.cc', 'COMMIT_MSG'})
        # The threads at their lines in both views; one on the base's line the patch set replaced, outdated.
        for rv in (tree, since):
            threads = {thread['id']: thread for thread in rv.listing()['threads']}
            on = lambda id: tuple(threads[id].get(name) for name in ('start', 'end', 'quote', 'isOutdated'))
            self.assertEqual(on('gr-c1'), (2, 2, 'TWO', None))
            self.assertEqual(on('gr-c4'), (3, 3, 'three', True))
            self.assertEqual(threads['gr-c6']['key'], files['COMMIT_MSG']['key'])
        self.assertTrue({thread['id']: thread for thread in since.listing()['threads']}['gr-c5'].get('isOutdated'))
        # The view is the work tree review's page, not a review a session made.
        self.assertEqual(review.tree_review([f'{self.top}/a.cc']), name)
        # Its comments reach the session the work tree review's reach, and a copy's too; tying the view ties the tree.
        shutil.copytree(review.store / f'{name}-since', review.store / f'{name}-copy-since')
        review.reach(name, 'asker')
        for view in (f'{name}-since', f'{name}-copy-since'):
            self.assertEqual((review.Review(view).reached_session(), view in review.heard('asker')), ('asker', True))
        review.reach(f'{name}-since', 'other')
        self.assertEqual((review.reader_of(name), (review.store / f'{name}-since/review/reached-by').exists()), ('other', False))
        self.assertNotIn(f'{name}-since', review.heard('asker'))

    def test_an_open_page_of_the_view_since_the_patch_set_sees_an_edit_made_after_an_accept(self):
        # The work tree reworded three since the patch set; the view's page accepts it, then the work tree
        # adds a line, the page open all along: its poll reads the work tree again.
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        told = self.told()
        told['data']['change']['revision'] = self.head
        is_run_now = mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        with is_run_now:
            review.Review(name).source.on_page_load(threading.Lock())
        since = review.Review(f'{name}-since')
        key = listed(since)['a.cc']['key']
        since.apply(key, 'accept', None, scratch.expected(since, key, 'accept'))
        self.assertIsNone(listed(since)['a.cc']['pending'])
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nadded\nfour\n'})
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            since.source.on_poll(threading.Lock())
        self.assertEqual(listed(since)['a.cc']['pending'], {'added': 1, 'removed': 0})

    def two_views(self, work, uploaded=None):
        """The CL's work tree review and its view since the latest patch set, the work tree's texts work
        ({name: text}) and, where uploaded is given, the patch set's those."""
        git(self.top, 'checkout', '-q', 'cl')
        if uploaded:
            write(self.top, uploaded)
            git(self.top, 'add', *uploaded)
            git(self.top, 'commit', '-q', '--amend', '--no-edit')
            self.head = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, work)
        told = self.told()
        told['data']['change']['revision'] = self.head
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        self.read_again(name)
        return review.Review(name), review.Review(f'{name}-since')

    def read_again(self, name):
        review.KINDS['revisions'].reread_at.clear()
        with mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target)):
            review.Review(name).source.on_poll(threading.Lock())

    def act(self, rv, name, action='accept', line=None):
        """An action of a view's page on a file, or on its change whose newer text has the line."""
        key = listed(rv)[name]['key']
        change = None
        if line is not None:
            left, right = (rv.opened(key)['texts'][side]['text'].split('\n') for side in review.actions[action][:2])
            _, a, b, c, d = next(op for op in review.changes_between(left, right) if line in right[op[3]:op[4]] or line in left[op[1]:op[2]])
            change = {'leftStart': a, 'leftEnd': b, 'rightStart': c, 'rightEnd': d}
        return rv.apply(key, action, change, scratch.expected(rv, key, action))

    def accepted(self, rv, name):
        return rv.opened(listed(rv)[name]['key'])['texts']['base']['text']

    def many_patch_sets(self):
        """The CL's patch sets, by their numbers: the second the first rebased onto a base that went on, the
        third with a line dropped, the fourth with another description alone. rick commented on the first."""
        def uploaded(base, files, message):
            git(self.top, 'checkout', '-q', base)
            write(self.top, files)
            git(self.top, 'add', '-A')
            git(self.top, 'commit', '-qm', message)
            return git(self.top, 'rev-parse', 'HEAD').strip()
        base = uploaded(self.base, {'c.cc': 'c1\n', 'a.cc': 'one\ntwo\nthree\nfour\nfive\n'}, 'Went on')
        first = {'a.cc': 'one\nTWO\nnew\nthree\nfour\nfive\n', 'b.cc': 'B1\n'}
        third = {**first, 'a.cc': 'one\nTWO\nthree\nfour\nfive\n'}
        sets = {1: self.head, 2: uploaded(base, first, 'Add things'), 3: uploaded(base, third, 'Add things'), 4: uploaded(base, third, 'Add two things')}
        git(self.top, 'checkout', '-q', self.base)
        return sets

    def told_of(self, sets, latest):
        """What Gerrit says of the change with the patch sets up to the latest."""
        kinds = {1: 'REWORK', 2: 'TRIVIAL_REBASE', 3: 'REWORK', 4: 'NO_CODE_CHANGE'}
        told = self.told()
        told['data']['change'].update(patchSet=latest, revision=sets[latest], patchSets=[
            {'number': n, 'revision': sets[n], 'kind': kinds[n], 'time': f'2026-12-0{n}T12:00:00Z'} for n in sets if n <= latest])
        told['data']['comments'] = [c for c in told['data']['comments'] if c['patchSet'] == 1]
        return told

    def reviewed_at(self, sets, latest):
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told_of(sets, latest)):
            return review.Review(review.KINDS['revisions'].revisions_review(str(self.top), None, sets[latest], None, '', 'https://gerrit.example.com/c/proj/src/+/77'))

    def chosen(self, rv, wanted):
        got = review.elsewhere(mock.Mock(server=mock.Mock(locks={})), rv.session, 'forge-version', {'id': wanted})
        return review.Review(got['name'])

    def test_a_cls_menu_has_the_whole_cl_the_last_review_and_the_older_patch_sets(self):
        sets = self.many_patch_sets()
        rv = self.reviewed_at(sets, 4)
        menu = lambda rv: [(view['label'], view.get('note'), view.get('hint'), view['isChosen']) for view in rv.listing()['views']]
        whole, older = ('Whole CL', 'base → now', None), [('Since patch set 3', 'Dec 3', 'no code changed since', False), ('Since patch set 2', 'Dec 2', None, False)]
        self.assertEqual(menu(rv), [(*whole, True), ("Since rick's review", 'patch set 1', None, False), *older])
        git(self.top, 'config', 'user.name', 'rick')
        review.KINDS['revisions'].users.clear()
        since = self.chosen(rv, 'review')
        self.assertEqual(menu(since), [(*whole, False), ('Since your review', 'patch set 1', None, True), *older])
        # Nothing of what the base brought in, in a file of the CL's or in another.
        self.assertEqual({name: (file['isUnchanged'], file['all']) for name, file in listed(since).items()},
                         {'a.cc': (False, {'added': 0, 'removed': 1}), 'b.cc': (True, None), 'COMMIT_MSG': (True, None)})
        with self.assertRaises(review.Refusal) as refused:
            self.chosen(rv, sets[3])
        self.assertEqual((refused.exception.status, str(refused.exception)), (409, 'Since patch set 3: no code changed since.'))

    def test_a_comment_on_a_line_only_an_older_patch_set_had_is_said_to_be_its_and_goes_to_no_other(self):
        rv = self.reviewed_at(self.many_patch_sets(), 4)
        since = self.chosen(rv, 'review')
        key = listed(since)['a.cc']['key']
        made = since.comment({'key': key, 'side': 'orig', 'start': 3, 'end': 3, 'quote': 'new', 'anchor': 3, 'anchorSide': 'disk', 'text': 'Good.'})
        [kept] = rv.source.drafts()['comments']
        self.assertEqual(kept['version']['name'], 'patch set 1')
        entry = lambda rv: next(thread for thread in rv.listing()['threads'] if thread['id'] == made['id'])
        self.assertEqual([(entry(each)['side'], entry(each)['start']) for each in (since, rv)], [('orig', 3), ('disk', 2)])
        self.assertIn('on lines patch set 1 had', rv.source.forge.pushed_input(kept)['why'])

    def test_a_comment_on_a_file_the_cl_changes_no_more_goes_to_the_lines_it_is_on(self):
        # The second patch set takes back what the first did to c.cc, which is in the view since the first alone.
        git(self.top, 'checkout', '-q', self.base)
        write(self.top, {'c.cc': 'c1\nc2\nc3\n'})
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'Went on')
        base, sets = git(self.top, 'rev-parse', 'HEAD').strip(), {}
        for n, edited in ((1, 'c1\nC2\nc3\n'), (2, None)):
            git(self.top, 'checkout', '-q', base)
            write(self.top, {'b.cc': 'B1\n', **({'c.cc': edited} if edited else {})})
            git(self.top, 'add', '-A')
            git(self.top, 'commit', '-qm', 'Add things')
            sets[n] = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', self.base)
        told = self.told_of(sets, 2)
        told['data']['change']['patchSets'][1]['kind'] = 'REWORK'
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), None, sets[2], None, '', 'https://gerrit.example.com/c/proj/src/+/77'))
        since = self.chosen(rv, sets[1])
        self.assertNotIn('c.cc', listed(rv))
        since.comment({'key': listed(since)['c.cc']['key'], 'side': 'disk', 'start': 1, 'end': 2, 'quote': 'c1\nc2', 'text': 'Good.'})
        [kept] = rv.source.drafts()['comments']
        pushed = rv.source.forge.pushed_input(kept)
        self.assertEqual([pushed.get(name) for name in ('why', 'path', 'side', 'line')], [None, 'c.cc', 'REVISION', 2])
        self.assertEqual(pushed['range'], {'start_line': 1, 'start_character': 0, 'end_line': 2, 'end_character': 2})
        # Its thread is told in both.
        for each in (since, rv):
            self.assertEqual([(thread['side'], thread['start'], thread['end']) for thread in each.listing()['threads'] if thread['entries'][0]['text'] == 'Good.'], [('disk', 1, 2)])

    def test_behind_pressed_brings_a_cls_review_up_to_its_latest_patch_set(self):
        sets = self.many_patch_sets()
        rv = self.reviewed_at(sets, 3)
        self.assertIsNone(rv.listing().get('prBehind'))
        self.act(rv, 'b.cc')
        since = self.chosen(rv, sets[1])
        # Uploaded since from elsewhere: the clone has it not, Gerrit's git host does.
        hub = self.top.parent / f'{self.top.name}-hub'
        git(self.top, 'clone', '-q', '--mirror', str(self.top), str(hub))
        other = self.top.parent / f'{self.top.name}-other'
        git(self.top, 'clone', '-q', str(self.top), str(other))
        git(other, 'config', 'user.email', 'test@example.com')
        git(other, 'config', 'user.name', 'test')
        git(other, 'fetch', '-q', str(self.top), sets[3])
        git(other, 'checkout', '-q', 'FETCH_HEAD')
        write(other, {'a.cc': 'one\nTWO\nthree\nFOUR\nfive\n'})
        git(other, 'commit', '-qa', '--amend', '--no-edit')
        sets[4] = git(other, 'rev-parse', 'HEAD').strip()
        git(other, 'push', '-q', str(hub), 'HEAD:refs/changes/77/77/4')
        git(self.top, 'config', f'url.{hub}.insteadOf', 'https://gerrit.example.com/proj/src')
        told = self.told_of(sets, 4)
        told['data']['change']['patchSets'][3]['kind'] = 'REWORK'
        write(rv.folder, {'gerrit.json': json.dumps(told)})
        self.assertIs(rv.listing().get('prBehind'), True)
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            got = since.source.catch_up(threading.Lock())
        self.assertEqual(got, {'head': sets[4], 'isMoved': True, 'at': 'patch set 4', 'left': {'id': sets[3]}})
        rv, since = review.Review(rv.session), review.Review(since.session)
        self.assertIsNone(rv.listing().get('prBehind'))
        self.assertIsNone(listed(rv)['b.cc']['pending'])
        # The view beside it is of the new one too, and what changed since the one left is a version of its own.
        self.assertEqual((since.source.of['head'], since.source.of['since']['commit']), (sets[4], sets[1]))
        self.assertEqual(listed(self.chosen(rv, sets[3]))['a.cc']['all'], {'added': 1, 'removed': 1})
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            self.assertEqual(rv.source.catch_up(threading.Lock()), {'head': sets[4], 'isMoved': False, 'at': 'patch set 4'})

    def test_a_work_trees_view_is_since_the_patch_set_chosen_until_the_latest_is_again(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        first = self.head
        git(self.top, 'commit', '-qa', '--amend', '--no-edit')
        second = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, {'b.cc': 'B1\nB2\n'})
        cache = json.loads((tree.folder / 'gerrit.json').read_text())
        cache['data']['change'].update(revision=second, patchSet=4, patchSets=[
            {'number': n, 'revision': commit, 'kind': 'REWORK', 'time': None} for n, commit in ((3, first), (4, second))])
        write(tree.folder, {'gerrit.json': json.dumps(cache)})
        self.read_again(tree.session)
        changed = lambda: {name for name, file in listed(review.Review(since.session)).items() if not file['isUnchanged']}
        self.assertEqual(changed(), {'b.cc'})
        labels = [(view['label'], view['isChosen']) for view in review.Review(since.session).listing()['views']]
        self.assertEqual(labels, [('Whole CL', False), ('Since patch set 4', True), ("Since rick's review", False)])
        # The first such views named no version: the latest, and no other beside it.
        info = json.loads((since.record / 'revisions.json').read_text())
        write(since.record, {'revisions.json': json.dumps({**info, 'since': {name: info['since'][name] for name in ('patchSet', 'commit', 'parent')}})})
        self.assertEqual([(view['label'], view['isChosen']) for view in review.Review(since.session).listing()['views']], labels)
        self.chosen(tree, 'review')
        self.assertEqual(changed(), {'a.cc', 'b.cc'})
        # Read anew, it stays the one chosen.
        write(self.top, {'b.cc': 'B1\n'})
        self.read_again(tree.session)
        self.assertEqual(changed(), {'a.cc'})
        self.chosen(tree, 'latest')
        self.assertEqual(changed(), set())

    def test_the_view_since_the_patch_set_counts_none_of_the_files_with_no_change_since(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        files = listed(since)
        # Neither reviewed nor listed (all), but there for the threads on them.
        self.assertEqual({name: (file['isUnchanged'], bool(file['all'])) for name, file in files.items()},
                         {'a.cc': (False, True), 'b.cc': (True, False), 'COMMIT_MSG': (True, False)})
        self.act(tree, 'b.cc')
        self.assertIsNone(listed(since)['b.cc']['accepted'])
        self.act(since, 'a.cc')
        self.assertEqual((listed(since)['a.cc']['isUnchanged'], listed(since)['a.cc']['pending']), (False, None))

    def test_a_file_the_patch_set_made_executable_is_no_change_since_it(self):
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'run.sh': 'run\n'})
        (self.top / 'run.sh').chmod(0o755)
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'}, {'run.sh': 'run\n'})
        self.assertTrue(listed(since)['run.sh']['isUnchanged'])
        self.assertTrue(listed(tree)['run.sh']['pending'])

    def test_a_change_accepted_in_one_view_is_accepted_in_the_other_and_so_is_its_unaccept_and_undo(self):
        text = 'one\nTWO\nnew\nTHREE\nfour\n'
        tree, since = self.two_views({'a.cc': text})
        unreviewed = {tree.session: 'one\ntwo\nthree\nfour\n', since.session: 'one\nTWO\nnew\nthree\nfour\n'}
        for here, there in ((tree, since), (since, tree)):
            with self.subTest(view=here.session):
                entry = self.act(here, 'a.cc', line='THREE')
                self.assertIsNone(listed(since)['a.cc']['pending'])
                self.assertIn('THREE', self.accepted(tree, 'a.cc'))
                # In both Histories, and undone from either.
                self.assertEqual([(e['id'], e['canFlip']) for rv in (here, there) for e in rv.journal_shown()[:1]], [(entry['id'], True)] * 2)
                there.flip(entry['id'])
                self.assertEqual({rv.session: self.accepted(rv, 'a.cc') for rv in (tree, since)}, unreviewed)
                self.assertTrue(all(rv.journal_shown()[0]['isUndone'] for rv in (here, there)))
                here.flip(entry['id'])
                self.assertIsNone(listed(since)['a.cc']['pending'])
                self.act(there, 'a.cc', 'unaccept', 'THREE')
                # Of the whole change, the patch set's own lines stay accepted.
                left = {**unreviewed, tree.session: 'one\nTWO\nnew\nthree\nfour\n'}
                self.assertEqual({rv.session: self.accepted(rv, 'a.cc') for rv in (tree, since)}, left if here is tree else unreviewed)
                self.act(tree, 'a.cc', 'unaccept') if here is tree else None

    def test_accepting_what_changed_since_the_patch_set_leaves_the_rest_of_the_whole_change_to_review(self):
        # One change of the whole CL, three lines the patch set added, one of them reworded since.
        tree, since = self.two_views({'n.cc': 'p1\nP2\np3\n'}, {'n.cc': 'p1\np2\np3\n'})
        self.act(since, 'n.cc')
        self.assertEqual(self.accepted(tree, 'n.cc'), 'P2\n')
        self.assertEqual(listed(tree)['n.cc']['pending'], {'added': 2, 'removed': 0})
        self.act(tree, 'n.cc')
        self.act(since, 'n.cc', 'unaccept')
        self.assertEqual(self.accepted(tree, 'n.cc'), 'p1\np3\n')
        # The whole change accepted: what the patch set had in its place is no more to review since it.
        self.act(tree, 'n.cc')
        self.assertIsNone(listed(since)['n.cc']['pending'])
        self.act(tree, 'n.cc', 'unaccept')
        self.assertEqual(self.accepted(since, 'n.cc'), 'p1\np2\np3\n')

    def test_accepting_all_in_one_view_is_one_entry_of_both_histories(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n', 'n.cc': 'p1\nP2\n'}, {'n.cc': 'p1\np2\n'})
        entry = since.accept_all()
        self.assertEqual([(e['id'], e['files'], e['all']) for e in tree.journal_shown()], [(entry['id'], 2, True)])
        self.assertEqual({name for name, file in listed(tree).items() if file['pending']}, {'a.cc', 'b.cc', 'n.cc', 'COMMIT_MSG'})
        tree.flip(tree.journal_shown()[0]['id'])
        self.assertEqual({name for name, file in listed(since).items() if file['pending']}, {'a.cc', 'n.cc'})
        tree.accept_all()
        self.assertEqual([file for rv in (tree, since) for file in listed(rv).values() if file['pending']], [])

    def test_an_edit_made_after_an_accept_is_to_review_again_in_both_views(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        self.act(tree, 'a.cc')
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE!\nfour\n'})
        self.read_again(tree.session)
        for rv in (tree, since):
            self.assertEqual(listed(rv)['a.cc']['pending'], {'added': 1, 'removed': 1})
        self.act(since, 'a.cc')
        self.assertEqual([listed(rv)['a.cc']['pending'] for rv in (tree, since)], [None, None])

    def test_accepts_made_in_each_view_before_they_were_shared_are_joined_once(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n', 'n.cc': 'p1\nP2\n'}, {'n.cc': 'p1\np2\n'})
        with mock.patch.object(type(tree.source), 'twin', return_value=None):
            self.act(tree, 'a.cc')
            self.act(since, 'n.cc')
        mark = since.folder / 'accepts-joined'
        mark.unlink()
        self.assertTrue(listed(since)['a.cc']['pending'])
        self.read_again(since.session)
        self.assertEqual([listed(rv)['a.cc']['pending'] for rv in (tree, since)], [None, None])
        self.assertEqual((self.accepted(tree, 'n.cc'), listed(since)['n.cc']['pending']), ('P2\n', None))
        # Once: what is unaccepted after stays so.
        self.assertTrue(mark.exists())
        self.act(since, 'a.cc', 'unaccept')
        self.read_again(since.session)
        self.assertTrue(all(listed(rv)['a.cc']['pending'] for rv in (tree, since)))

    def test_a_new_patch_set_leaves_what_was_accepted_accepted_in_both_views(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\nfive\n'})
        self.act(tree, 'a.cc', line='THREE')
        # Uploaded with three reworded another way, then reworded back in the work tree.
        write(self.top, {'a.cc': 'one\nTWO\nnew\nthird\nfour\n'})
        git(self.top, 'commit', '-qa', '--amend', '--no-edit')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nfour\nfive\n'})
        cache = json.loads((tree.folder / 'gerrit.json').read_text())
        cache['data']['change'].update(revision=head, patchSet=4)
        write(tree.folder, {'gerrit.json': json.dumps(cache)})
        self.read_again(tree.session)
        since = review.Review(since.session)
        self.assertEqual(since.source.of['since']['patchSet'], 4)
        self.assertEqual(self.accepted(since, 'a.cc'), 'one\nTWO\nnew\nTHREE\nfour\n')
        self.assertEqual(listed(since)['a.cc']['pending'], {'added': 1, 'removed': 0})

    def test_a_patch_set_told_of_as_the_since_view_s_page_loads_is_the_one_it_compares_with(self):
        # Uploaded with a line the work tree then drops; the since view's page loads, the whole CL's does not.
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nthree\nfour\n'})
        write(self.top, {'a.cc': 'one\nTWO\nnew\nthree\nfour\ndropped\n'})
        git(self.top, 'commit', '-qa', '--amend', '--no-edit')
        told = self.told()
        told['data']['change'].update(revision=git(self.top, 'rev-parse', 'HEAD').strip(), patchSet=4)
        write(self.top, {'a.cc': 'one\nTWO\nnew\nthree\nfour\n'})
        # What Gerrit said is kept once, for both.
        self.assertFalse((since.folder / 'gerrit.json').exists())
        cache = json.loads((tree.folder / 'gerrit.json').read_text())
        write(tree.folder, {'gerrit.json': json.dumps({**cache, 'checked': 0})})
        revisions = review.KINDS['revisions']
        is_run_now = mock.patch.object(revisions.threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        revisions.reread_at.clear()
        with is_run_now, mock.patch.object(self.gerrit, 'fetch', return_value=told):
            review.Review(since.session).source.on_page_load(threading.Lock())
            # The page's next poll, with no wait for reread_gap: the new patch set is read at once.
            review.Review(since.session).source.on_poll(threading.Lock())
        since = review.Review(since.session)
        self.assertEqual(since.source.of['since']['patchSet'], 4)
        self.assertEqual(listed(since)['a.cc']['all'], {'added': 0, 'removed': 1})

    def test_a_renamed_file_s_accepts_are_shared_and_its_rename_stays_to_review_where_only_its_edit_was(self):
        lines = [f'l{n}\n' for n in range(1, 9)]
        edited = ''.join(lines).replace('l3\n', 'L3\n')
        # Renamed since the patch set: a new file of the whole CL's.
        tree, since = self.two_views({'n.cc': None, 'm.cc': edited}, {'n.cc': ''.join(lines)})
        self.assertEqual((listed(since)['m.cc']['movedFrom'], listed(tree)['m.cc']['movedFrom']), (f'{self.top}/n.cc', None))
        self.act(tree, 'm.cc')
        self.assertIsNone(listed(since)['m.cc']['pending'])
        self.act(tree, 'm.cc', 'unaccept')
        self.assertEqual(listed(since)['m.cc']['pending'], {'added': 1, 'removed': 1})
        self.act(since, 'm.cc')
        self.assertEqual(self.accepted(tree, 'm.cc'), 'L3\n')

    def test_a_rename_the_patch_set_made_stays_to_review_when_what_changed_since_is_accepted(self):
        lines = [f'l{n}\n' for n in range(1, 9)]
        git(self.top, 'checkout', '-q', self.base)
        write(self.top, {'old.cc': ''.join(lines)})
        git(self.top, 'add', 'old.cc')
        git(self.top, 'commit', '-qm', 'Upstream')
        self.base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', 'cl')
        git(self.top, 'rebase', '-q', self.base)
        git(self.top, 'mv', 'old.cc', 'new.cc')
        git(self.top, 'commit', '-q', '--amend', '--no-edit')
        self.head = git(self.top, 'rev-parse', 'HEAD').strip()
        tree, since = self.two_views({'new.cc': ''.join(lines).replace('l3\n', 'L3\n')})
        self.assertEqual((listed(since)['new.cc']['movedFrom'], listed(tree)['new.cc']['movedFrom']), (None, f'{self.top}/old.cc'))
        entry = self.act(since, 'new.cc')
        # The line's accepted in both, the rename to review in the whole CL.
        self.assertEqual(listed(tree)['new.cc']['pending'], {'added': 0, 'removed': 0})
        tree.flip(entry['id'])
        self.assertEqual([listed(rv)['new.cc']['pending'] for rv in (tree, since)], [{'added': 1, 'removed': 1}] * 2)
        self.act(tree, 'new.cc')
        self.assertEqual([listed(rv)['new.cc']['pending'] for rv in (tree, since)], [None, None])

    def test_an_overview_item_accepted_in_one_view_is_accepted_in_the_other(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        file = listed(tree)['a.cc']
        item = {'title': 'Shout', 'blocks': [{'key': file['key'], 'side': 'disk', 'start': 2, 'end': 4, 'quote': 'TWO\nnew\nTHREE'}]}
        write(tree.folder, {'outline.json': json.dumps({'time': 't', 'items': [item]})})
        tree.apply_item(0, 't', {file['key']: file['signature']})
        self.assertIsNone(listed(since)['a.cc']['pending'])
        self.assertEqual([(e['item'], e['files']) for e in since.journal_shown()], [('Shout', 1)])

    def test_a_copy_of_one_view_shares_no_accepts(self):
        tree, since = self.two_views({'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        shutil.copytree(since.record, review.store / f'{tree.session}-copy-since')
        self.act(review.Review(f'{tree.session}-copy-since'), 'a.cc')
        self.assertEqual([bool(listed(rv)['a.cc']['accepted']) for rv in (tree, since)], [False, False])

    def test_a_work_tree_review_follows_its_branch_rebased_onto_a_newer_base(self):
        # The review is made on the CL's branch, which depot_tools ties to the CL; the branch is then
        # rebased onto a base that adds u.cc. Compared with the old base, the work tree would differ in
        # every file the new one brought in: the next read takes the new base, and u.cc is in neither view.
        git(self.top, 'checkout', '-q', 'cl')
        git(self.top, 'config', 'branch.cl.gerritissue', '77')
        told = self.told()
        told['data']['change']['revision'] = self.head
        is_run_now = mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        with is_run_now:
            review.Review(name).source.on_page_load(threading.Lock())
        git(self.top, 'checkout', '-q', self.base)
        write(self.top, {'u.cc': 'u1\n'})
        git(self.top, 'add', 'u.cc')
        git(self.top, 'commit', '-qm', 'Upstream')
        upstream = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', 'cl')
        git(self.top, 'rebase', '-q', upstream)
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            review.Review(f'{name}-since').source.on_poll(threading.Lock())
        tree, since = review.Review(name), review.Review(f'{name}-since')
        self.assertEqual((tree.source.of['base'], tree.source.of['head']), (upstream, git(self.top, 'rev-parse', 'cl').strip()))
        self.assertEqual(tree.source.of['rebased']['from'], self.base)
        self.assertEqual(since.source.of['base'], upstream)
        for rv in (tree, since):
            self.assertEqual(set(listed(rv)), {'a.cc', 'b.cc', 'COMMIT_MSG'})

    def test_a_read_of_the_work_tree_refused_is_said_in_the_log_once(self):
        git(self.top, 'checkout', '-q', 'cl')
        told = self.told()
        told['data']['change']['revision'] = self.head
        is_run_now = mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        said = io.StringIO()
        too_many = mock.patch.object(review.KINDS['revisions'], 'gathered', side_effect=review.Refusal(413, '6000 files differ'))
        with is_run_now, too_many, contextlib.redirect_stderr(said):
            for _ in range(2):
                review.KINDS['revisions'].reread_at.clear()
                review.Review(name).source.on_poll(threading.Lock())
        self.assertEqual(said.getvalue(), f'redpen: {name} not read again: 6000 files differ\n')

    def test_a_poll_that_reads_the_work_tree_again_leaves_a_file_with_nothing_new_as_it_was(self):
        # The open page redraws a file whose signature moved, and a comment box open over it went with
        # the redraw: a read of the work tree that finds the same texts writes none of them again.
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nfour\n'})
        told = self.told()
        told['data']['change']['revision'] = self.head
        is_run_now = mock.patch.object(review.KINDS['revisions'].threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        tree = review.Review(name)
        with is_run_now:
            tree.source.on_page_load(threading.Lock())
        since = review.Review(f'{name}-since')
        signed = lambda rv: {path: file['signature'] for path, file in listed(rv).items()}
        was = {rv.session: signed(rv) for rv in (tree, since)}
        time.sleep(0.01)
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            since.source.on_poll(threading.Lock())
        self.assertEqual({rv.session: signed(rv) for rv in (tree, since)}, was)
        # An edit moves the edited file's signature alone.
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nadded\nfour\n'})
        review.KINDS['revisions'].reread_at.clear()
        with is_run_now:
            since.source.on_poll(threading.Lock())
        for rv in (tree, since):
            now = signed(rv)
            self.assertNotEqual(now['a.cc'], was[rv.session]['a.cc'])
            self.assertEqual({path: s for path, s in now.items() if path != 'a.cc'},
                             {path: s for path, s in was[rv.session].items() if path != 'a.cc'})

    def test_a_read_of_the_work_tree_across_a_checkout_writes_nothing_and_is_made_again(self):
        # A checkout or rebase under way while git reads mixes two branches' files: that read is dropped.
        git(self.top, 'checkout', '-q', 'cl')
        told = self.told()
        told['data']['change']['revision'] = self.head
        revisions = review.KINDS['revisions']
        is_run_now = mock.patch.object(revisions.threading, 'Thread', side_effect=lambda target, daemon: mock.Mock(start=target))
        with mock.patch.object(self.gerrit, 'fetch', return_value=told):
            name = revisions.revisions_review(str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True)
        tree = review.Review(name)
        signed = lambda: {path: file['signature'] for path, file in listed(tree).items()}
        was = signed()
        write(self.top, {'a.cc': 'one\nTWO\nnew\nTHREE\nadded\nfour\n'})
        texts = revisions.tree_texts

        def moving(info):
            read = texts(info)
            git(self.top, 'checkout', '-q', '-b', 'moving')
            return read
        revisions.reread_at.clear()
        with is_run_now, mock.patch.object(revisions, 'tree_texts', side_effect=moving):
            tree.source.on_poll(threading.Lock())
        self.assertEqual(signed(), was)
        self.assertNotIn(name, revisions.reread_at)
        # Back on the CL's branch, the next poll reads it.
        git(self.top, 'checkout', '-q', 'cl')
        with is_run_now:
            tree.source.on_poll(threading.Lock())
        self.assertNotEqual(signed()['a.cc'], was['a.cc'])

    def test_a_patch_set_replayed_onto_another_base_keeps_lines_both_added_next_to_each_other(self):
        top = repo({'h': 'a\nb\nc\n'})
        parent = git(top, 'rev-parse', 'HEAD').strip()
        write(top, {'h': 'a\nb\nmine\nc\n'})
        git(top, 'commit', '-qam', 'Patch set')
        uploaded = git(top, 'rev-parse', 'HEAD').strip()
        git(top, 'checkout', '-q', parent)
        write(top, {'h': 'a\nb\ntheirs\nc\n'})
        git(top, 'commit', '-qam', 'Upstream')
        based = git(top, 'rev-parse', 'HEAD').strip()
        replayed = review.KINDS['revisions'].replayed(top, based, parent, uploaded, 'h')
        self.assertEqual(replayed, b'a\nb\ntheirs\nmine\nc\n')
        self.assertEqual(review.KINDS['revisions'].replayed(top, based, parent, parent, 'h'), b'a\nb\ntheirs\nc\n')

    def test_a_patch_set_replayed_onto_another_base_takes_each_conflict_as_the_newer_text_resolves_it(self):
        test = 'f {\n  one;\n}\n\n}  // ns\n'
        top = repo({'h': 'a\nloop old\nb\n', 't': test})
        parent = git(top, 'rev-parse', 'HEAD').strip()
        write(top, {'h': 'a\nloop mine\nb\n', 't': test.replace('}  //', 'mine {\n  two;\n}\n\n}  //')})
        git(top, 'commit', '-qam', 'Patch set')
        uploaded = git(top, 'rev-parse', 'HEAD').strip()
        git(top, 'checkout', '-q', parent)
        write(top, {'h': 'a\nloop upstream\nb\n', 't': test.replace('}  //', 'theirs {\n  three;\n}\n\n}  //')})
        git(top, 'commit', '-qam', 'Upstream')
        based = git(top, 'rev-parse', 'HEAD').strip()
        replayed = lambda name, newer: review.KINDS['revisions'].replayed(top, based, parent, uploaded, name, newer)
        # The conflict resolved as upstream's line with one of its own before it: the base's side is the
        # patch set's text before, and upstream's line is not shown taken away.
        self.assertEqual(replayed('h', b'a\nprep\nloop upstream\nb\n'), b'a\nloop upstream\nb\n')
        # Both tests kept: both sides, each with its closing brace and blank line, nothing shown changed.
        both = test.replace('}  //', 'theirs {\n  three;\n}\n\nmine {\n  two;\n}\n\n}  //').encode()
        self.assertEqual(replayed('t', both), both)

    def test_the_threads_print_with_their_ids_for_the_agent(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            review.forge_threads(self.rv.session)
        said = said.getvalue()
        self.assertIn('7 threads of proj/src#77 on Gerrit', said)
        self.assertIn('Thread gr-c4 · unresolved · patch set 2 · a.cc:4 · https://gerrit.example.com/c/proj/src/+/77/comment/c4/', said)
        self.assertIn('Thread gr-c3 · resolved · patch set 1 · outdated · a.cc:3 · ', said)
        self.assertIn('Thread gr-c5 · unresolved · a.cc:2 (base) · ', said)
        self.assertIn('rick (AI), 2026-12-02T10:00:01Z:', said)

    def test_with_no_sign_in_nothing_is_pushed_to_gerrit_and_nothing_is_ever_submitted_there(self):
        self.rv.comment({'key': listed(self.rv)['b.cc']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'B1', 'text': 'Why?'})
        self.assertFalse(self.rv.outline_shown()['review']['canPush'])
        got = self.rv.source.push(threading.Lock())
        self.assertEqual(got['pushed'], 0)
        self.assertIn('no Gerrit credential for gerrit.example.com', got['error'])
        # depot_tools' sign-in is Google's hosts' alone: its token goes to no other host.
        # The push is parked: the helper is asked only by a server started with REDPEN_GERRIT_PUSH.
        with mock.patch.object(self.gerrit, 'helper', return_value='/bin/echo'):
            self.assertFalse(self.gerrit.can_push('chromium-review.googlesource.com'))
        with mock.patch.object(self.gerrit, 'helper', return_value='/bin/echo'), mock.patch.dict(os.environ, {'REDPEN_GERRIT_PUSH': '1'}):
            self.assertEqual((self.gerrit.can_push('gerrit.example.com'), self.gerrit.can_push('chromium-review.googlesource.com')), (False, True))
            with self.assertRaises(self.gerrit.Refused):
                self.gerrit.token('gerrit.example.com')
        for sent in (lambda: self.rv.source.submit('COMMENT', threading.Lock()),
                     lambda: review.elsewhere(mock.Mock(server=mock.Mock(locks={})), self.rv.session, 'forge-submit', {})):
            with self.assertRaises(review.Refusal) as refused:
                sent()
            self.assertIn('Nothing is sent on Gerrit from here', str(refused.exception))

    def test_push_saves_the_drafts_as_your_drafts_on_the_cl_a_reply_in_its_thread_never_sent(self):
        files = listed(self.rv)
        reply = self.rv.comment({'key': files['a.cc']['key'], 'side': 'disk', 'start': 4, 'end': 4, 'text': 'Kept.', 'thread': 'gr-c4'})
        done = review.elsewhere(mock.Mock(server=mock.Mock(locks={})), self.rv.session, 'forge-resolve', {'id': 'gr-c1', 'resolved': True})
        ranged = self.rv.comment({'key': files['a.cc']['key'], 'side': 'disk', 'start': 2, 'end': 3, 'quote': 'TWO\nnew', 'text': 'Both?'})
        whole = self.rv.comment({'key': files['b.cc']['key'], 'side': 'disk', 'start': 1, 'end': 1, 'quote': '', 'isFile': True, 'text': 'Why this file?'})
        on_text = self.rv.comment({'key': files['COMMIT_MSG']['key'], 'side': 'disk', 'start': 9, 'end': 9, 'quote': 'Body line.', 'text': 'Say more.'})
        calls, there = [], {}

        def asked(host, path, is_json=True, method='GET', data=None, token=None):
            calls.append((method, path, data, token))
            if method == 'GET':
                return there
            return {'id': f'd{len(calls)}'}
        signed = mock.patch.dict(os.environ, {'REDPEN_GERRIT_TOKEN': 'test'})
        with signed, mock.patch.object(self.gerrit, 'asked', asked):
            self.assertTrue(self.rv.outline_shown()['review']['canPush'])
            got = self.rv.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['left'], got['error'], got['url']), (5, [], None, 'https://gerrit.example.com/c/proj/src/+/77'))
        self.assertEqual({call[3] for call in calls}, {'test'})
        self.assertEqual(calls[0][:2], ('GET', '/changes/77/drafts'))
        sent = {data['message']: (path, data) for method, path, data, _ in calls if method == 'PUT'}
        # A reply: on its thread's patch set and line, under the thread's last comment, the thread left as it was.
        self.assertEqual(sent['Kept.'], ('/changes/77/revisions/2/drafts', {'path': 'a.cc', 'message': 'Kept.', 'unresolved': True, 'line': 3, 'in_reply_to': 'c4'}))
        # The reply that resolves a thread says so, under its last comment.
        self.assertEqual(sent['Done'], ('/changes/77/revisions/3/drafts', {'path': 'a.cc', 'message': 'Done', 'unresolved': False, 'line': 2, 'in_reply_to': 'c1r2'}))
        # Lines of the latest patch set, as a range; a whole file, with no line; the description by Gerrit's name of it.
        self.assertEqual(sent['Both?'][1], {'path': 'a.cc', 'message': 'Both?', 'unresolved': True, 'line': 3,
                                            'range': {'start_line': 2, 'start_character': 0, 'end_line': 3, 'end_character': 3}})
        self.assertEqual(sent['Why this file?'][1], {'path': 'b.cc', 'message': 'Why this file?', 'unresolved': True})
        self.assertEqual(sent['Say more.'], ('/changes/77/revisions/3/drafts', {'path': '/COMMIT_MSG', 'message': 'Say more.', 'unresolved': True, 'line': 9}))
        listing = self.rv.listing()
        self.assertEqual(listing['toPush'], 0)
        states = {thread['id']: thread['entries'][0]['state'] for thread in listing['threads'] if thread.get('goesTo')}
        self.assertEqual(set(states.values()), {'pushed'})
        with self.assertRaises(review.Refusal) as refused:
            self.rv.uncomment(whole['id'])
        self.assertIn('among your drafts on Gerrit', str(refused.exception))
        # Reworded here, it is rewritten there; one edited on Gerrit since is left as it reads there.
        kept = {c['id']: c['pushed'] for c in self.rv.source.drafts()['comments']}
        there.update({'a.cc': [{'id': kept[reply['id']]['review'], 'message': 'Kept.'}, {'id': kept[ranged['id']]['review'], 'message': 'Both of them?'},
                               {'id': kept[done['drafted']]['review'], 'message': 'Done'}],
                      'b.cc': [{'id': kept[whole['id']]['review'], 'message': 'Why this file?'}],
                      '/COMMIT_MSG': [{'id': kept[on_text['id']]['review'], 'message': 'Say more.'}]})
        self.rv.source.edit_comment(reply['id'], 'Kept as it is.')
        self.rv.source.edit_comment(ranged['id'], 'Both lines?')
        del calls[:]
        with signed, mock.patch.object(self.gerrit, 'asked', asked):
            got = self.rv.source.push(threading.Lock())
        self.assertEqual((got['pushed'], got['left']), (4, ['edited on Gerrit since it was pushed: left as it reads there']))
        [(_, path, data, _)] = [call for call in calls if call[0] == 'PUT']
        self.assertEqual((path, data['message']), (f"/changes/77/revisions/2/drafts/{kept[reply['id']]['review']}", 'Kept as it is.'))
        # Sent on Gerrit, it is one of the CL's comments there: Gerrit's thread now, no draft here.
        told = self.told()
        told['data']['comments'].append({**told['data']['comments'][0], 'id': kept[whole['id']]['review'], 'path': 'b.cc', 'text': 'Why this file?', 'replies': None})
        write(self.rv.folder, {'gerrit.json': json.dumps(told)})
        self.assertNotIn(whole['id'], [thread['id'] for thread in self.rv.listing()['threads']])

    def test_a_push_to_gerrit_goes_to_the_lines_the_text_stands_at_and_rewords_a_draft_where_it_is(self):
        def uploaded(text):
            git(self.top, 'checkout', '-q', 'cl')
            write(self.top, {'a.cc': text})
            git(self.top, 'commit', '-qam', 'Next patch set')
            self.head = git(self.top, 'rev-parse', 'HEAD').strip()
            git(self.top, 'checkout', '-q', self.base)
            return self.reviewed(base=self.base)
        key = listed(self.rv)['a.cc']['key']
        self.rv.comment({'key': key, 'side': 'disk', 'start': 2, 'end': 3, 'quote': 'TWO\nnew', 'nth': 0, 'before': 'one', 'after': 'three', 'text': 'Both?'})
        self.rv.comment({'key': key, 'side': 'disk', 'start': 5, 'end': 5, 'quote': 'four', 'nth': 0, 'before': 'three', 'after': '', 'text': 'Why four?'})
        puts, there = [], {}
        asked = lambda host, path, is_json=True, method='GET', data=None, token=None: (puts.append((path, data)) or {'id': 'd1'}) if method == 'PUT' else there

        def pushed(rv):
            del puts[:]
            with mock.patch.dict(os.environ, {'REDPEN_GERRIT_TOKEN': 'test'}), mock.patch.object(self.gerrit, 'asked', asked):
                return rv.source.push(threading.Lock())
        got = pushed(uploaded('zero\none\nTWO\nnew\nthree\n'))
        self.assertEqual((got['pushed'], got['left']), (1, ['its lines are gone from the CL since: delete it, or draft it on other lines']))
        place = {'line': 4, 'range': {'start_line': 3, 'start_character': 0, 'end_line': 4, 'end_character': 3}}
        self.assertEqual(puts, [('/changes/77/revisions/3/drafts', {'path': 'a.cc', 'message': 'Both?', 'unresolved': True, **place})])
        # Moved again by a later patch set, and reworded here: the draft there is on its own patch set's lines.
        there['a.cc'] = [{'id': 'd1', 'patch_set': 3, 'message': 'Both?', 'unresolved': True, **place}]
        rv = uploaded('zero\nzero\none\nTWO\nnew\nthree\n')
        rv.source.edit_comment(rv.source.drafts()['comments'][0]['id'], 'Both of them?')
        self.assertEqual((pushed(rv)['pushed'], puts),
                         (1, [('/changes/77/revisions/3/drafts/d1', {'path': 'a.cc', 'message': 'Both of them?', 'unresolved': True, **place})]))

    def test_a_draft_posted_or_overtaken_on_gerrit_is_not_pushed_there_again(self):
        source = self.rv.source
        kept = source.add_drafts({'comments': [{'thread': 'gr-c4', 'text': 'Done, three kept.'}, {'thread': 'gr-c1', 'text': 'Lowered.'},
                                               {'thread': 'gr-c6', 'text': 'Said why.'}, {'path': 'a.cc', 'start': 3, 'text': 'Not read yet.'}]})
        # The last stays the agent's: a push leaves it here, and says nothing of it.
        for comment, _ in kept[:3]:
            source.accept_draft(comment['id'])
        cache = source.forge_cache()
        comments = cache['data']['comments']
        # gr-c4 answered in other words and resolved after its draft; gr-c1's draft posted as written.
        review.write_atomic(self.rv.folder / 'gerrit.json', json.dumps({**cache, 'data': {**cache['data'], 'comments': comments + [
            {**comments[3], 'id': 'c4r', 'replies': 'c4', 'text': 'Acknowledged', 'time': '2999-01-01T10:00:00Z', 'unresolved': False},
            {**comments[1], 'id': 'c1r3', 'replies': 'c1r2', 'text': 'Lowered.', 'time': '2999-01-01T10:00:00Z'}]}}).encode())
        calls = []

        def asked(host, path, is_json=True, method='GET', data=None, token=None):
            calls.append((method, path, data))
            return {} if method == 'GET' else {'id': f'd{len(calls)}'}
        with mock.patch.dict(os.environ, {'REDPEN_GERRIT_TOKEN': 'test'}), mock.patch.object(self.gerrit, 'asked', asked):
            got = source.push(threading.Lock())
        self.assertEqual(([data['message'] for method, _, data in calls if method == 'PUT'], got['pushed'], got['left']), (['Said why.'], 1, []))
        self.assertEqual([c['id'] for c, _ in source.drafted()], [kept[2][0]['id'], kept[3][0]['id']])

    def test_a_draft_made_on_the_work_trees_lines_is_not_pushed_a_reply_made_there_is(self):
        git(self.top, 'checkout', '-q', 'cl')
        write(self.top, {'a.cc': 'zero\none\nTWO\nnew\nthree\nfour\n'})
        with mock.patch.object(self.gerrit, 'fetch', return_value=self.told()):
            tree = review.Review(review.KINDS['revisions'].revisions_review(
                str(self.top), None, None, None, '', 'https://gerrit.example.com/c/proj/src/+/77', True))
        key = listed(tree)['a.cc']['key']
        tree.comment({'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'quote': 'zero', 'text': 'New line.'})
        tree.comment({'key': key, 'side': 'disk', 'start': 3, 'end': 3, 'text': 'Louder.', 'thread': 'gr-c1'})
        puts = []
        asked = lambda host, path, is_json=True, method='GET', data=None, token=None: puts.append(data) or {'id': 'd1'} if method == 'PUT' else {}
        with mock.patch.dict(os.environ, {'REDPEN_GERRIT_TOKEN': 'test'}), mock.patch.object(self.gerrit, 'asked', asked):
            got = tree.source.push(threading.Lock())
        self.assertEqual([data['message'] for data in puts], ['Louder.'])
        self.assertEqual(got['pushed'], 1)
        self.assertIn("made on the work tree's lines", got['left'][0])

    def test_resolving_a_gerrit_thread_drafts_the_reply_that_does_it_once_for_the_thread(self):
        got = review.elsewhere(mock.Mock(server=mock.Mock(locks={})), self.rv.session, 'forge-resolve', {'id': 'gr-c4', 'resolved': True})
        self.assertEqual(got['resolved'], True)
        mine = [c for c in self.rv.source.drafts()['comments'] if c.get('replyTo') == 'gr-c4']
        self.assertEqual([(c['id'], c['text'], c['settles']) for c in mine], [(got['drafted'], 'Done', True)])
        shown = next(t for t in self.rv.source.drafted_threads() if t['id'] == got['drafted'])
        self.assertEqual((shown['replyTo'], shown['settles']), ('gr-c4', True))
        self.assertIn('a reply in its thread on Gerrit, resolving it', self.rv.source.drafts_text()['text'])
        # A second click's draft takes the first's place.
        self.rv.source.settle('gr-c4', False, threading.Lock())
        mine = [c for c in self.rv.source.drafts()['comments'] if c.get('replyTo') == 'gr-c4']
        self.assertEqual([(c['text'], c['settles']) for c in mine], [('Reopened', False)])
        with self.assertRaises(review.Refusal):
            self.rv.source.settle('gr-none', True, threading.Lock())

    def test_gerrit_s_quick_replies_and_a_reply_s_resolved_are_drafts_and_nothing_else(self):
        source, lock = self.rv.source, threading.Lock()
        shown = lambda id: next(t for t in self.rv.listing()['threads'] if t['id'] == id)
        # Ack, as Gerrit's quick reply: a draft that resolves the thread, its Resolved ticked.
        got = source.settle('gr-c4', True, lock, 'Ack')
        draft = shown(got['drafted'])
        self.assertEqual((draft['entries'][0]['text'], draft['settles'], draft['resolves']), ('Ack', True, True))
        self.assertEqual((shown('gr-c4')['replied'], shown('gr-c4').get('isResolvedHere')), (got['drafted'], True))
        with self.assertRaises(review.Refusal):
            source.settle('gr-c4', True, lock, 'Sure')
        # Unticked, it leaves the thread open, as it is: nothing said of the thread.
        source.set_resolves(got['drafted'], False)
        draft = shown(got['drafted'])
        self.assertEqual(('settles' in draft, draft['resolves'], 'isResolvedHere' in shown('gr-c4')), (False, False, False))
        # A thread with a draft of a reply of its own takes no quick reply: its Resolved says it.
        with self.assertRaises(review.Refusal):
            source.settle('gr-c4', True, lock, 'Done')
        # The agent's draft says its Resolved; reworded, it says it anew.
        (kept, _), = source.add_drafts({'comments': [{'thread': 'gr-c1', 'text': 'Done, lower case now.', 'resolved': True}]})
        self.assertEqual((shown(kept['id'])['settles'], shown(kept['id'])['resolves']), (True, True))
        source.add_drafts({'comments': [{'id': kept['id'], 'text': 'Kept upper case.', 'resolved': False}]})
        self.assertEqual(shown(kept['id'])['resolves'], False)
        # On a resolved thread a reply keeps it resolved unless unticked, which reopens it.
        (kept, _), = source.add_drafts({'comments': [{'thread': 'gr-c3', 'text': 'Thanks.'}]})
        self.assertEqual((shown(kept['id'])['resolves'], 'isResolvedHere' in shown('gr-c3')), (True, False))
        source.set_resolves(kept['id'], False)
        self.assertEqual(shown(kept['id'])['settles'], False)
        # An ask under a thread is for the reply's draft, by its id where there is one.
        asked = source.draft_asked({'id': 'q1', 'thread': 'gr-c1', 'text': 'Say why.'})
        self.assertIn(f'reword its draft {source.drafts()["comments"][1]["id"]}', asked)
        self.assertIn('"resolved": true|false', asked)

    def test_a_thread_the_agent_answered_is_resolved_here_only_once_the_user_accepted_the_reply(self):
        source = self.rv.source
        shown = lambda id: next(t for t in self.rv.listing()['threads'] if t['id'] == id)
        state = lambda id: (shown(id).get('isResolvedHere', False), shown(id).get('hasUnacceptedReply', False))
        (kept, _), (open_, _), (settled, _) = source.add_drafts({'comments': [
            {'thread': 'gr-c4', 'text': 'Done, three kept.', 'resolved': True}, {'thread': 'gr-c1', 'text': 'Why?', 'resolved': False},
            {'thread': 'gr-c3', 'text': 'Thanks.'}]})
        # What the draft says of the thread is kept, and settles nothing yet; one resolved on Gerrit waits too.
        self.assertEqual((shown(kept['id'])['resolves'], shown(kept['id'])['settles']), (True, True))
        self.assertEqual([state(id) for id in ('gr-c4', 'gr-c1', 'gr-c3')], [(False, True)] * 3)
        self.assertEqual(self.rv.listing()['toPush'], 0)
        self.rv.accept_draft(kept['id'])
        self.assertEqual((state('gr-c4'), self.rv.listing()['toPush']), ((True, False), 1))
        # Reworded by the agent since, though it says nothing of the thread: to accept anew.
        source.add_drafts({'comments': [{'id': kept['id'], 'text': 'Done.'}]})
        self.assertEqual((state('gr-c4'), self.rv.listing()['toPush']), ((False, True), 0))
        # Reworded by the user, it is theirs.
        self.rv.edit_comment(kept['id'], 'Done, as you say.')
        self.assertEqual(state('gr-c4'), (True, False))
        # Resolve on the agent's draft is the user's word too; leaving the thread open accepts nothing.
        source.set_resolves(open_['id'], True)
        self.assertEqual((state('gr-c1'), bool(shown(open_['id'])['entries'][0].get('accepted'))), ((True, False), True))
        source.add_drafts({'comments': [{'id': open_['id'], 'text': 'Done.', 'resolved': True}]})
        source.set_resolves(open_['id'], False)
        self.assertEqual((state('gr-c1'), shown(open_['id'])['resolves']), ((False, True), False))
        # The user's own quick reply needs no accepting; one of the agent's from before, as recorded then, does.
        source.settle('gr-c6', True, threading.Lock(), 'Ack')
        self.assertEqual(state('gr-c6'), (True, False))
        drafts = source.drafts()
        next(c for c in drafts['comments'] if c.get('replyTo') == 'gr-c6').update(draftedBy='Claude')
        source.keep_drafts(drafts)
        self.assertEqual(state('gr-c6'), (False, True))

    def test_the_page_loading_asks_gerrit_again_once_what_it_has_is_old(self):
        told = self.told()
        write(self.rv.folder, {'gerrit.json': json.dumps({**told, 'checked': time.time() - self.gerrit.FRESH - 1})})
        answered = {**told, 'data': {**told['data'], 'comments': told['data']['comments'][:1]}}
        with mock.patch.object(self.gerrit, 'fetch', return_value=answered) as fetched:
            self.rv.source.on_page_load(None)
            for _ in range(100):
                if self.rv.session not in review.KINDS['revisions'].fetching:
                    break
                time.sleep(0.02)
        self.assertEqual(fetched.call_args.args[:2], ('gerrit.example.com', 77))
        self.assertEqual(set(self.threads()), {'gr-c1'})

    def test_gerrit_is_asked_with_no_credential_and_each_thread_is_placed_by_its_patch_sets_text(self):
        line = lambda id, at, text, **more: {'id': id, 'line': at, 'patch_set': 2, 'message': text, 'updated': '2026-12-01 10:00:00.000000000',
                                              'author': {'name': 'rick'}, **more}
        answers = {
            '/changes/77/detail?o=ALL_REVISIONS': {'project': 'proj/src', '_number': 77, 'subject': 'Add things', 'status': 'NEW',
                                                   'owner': {'name': 'me'}, 'current_revision': 'r2', 'unresolved_comment_count': 1,
                                                   'revisions': {'r2': {'_number': 2, 'kind': 'TRIVIAL_REBASE', 'created': '2026-12-01 09:00:00.000000000'},
                                                                 'r1': {'_number': 1, 'kind': 'REWORK'}}},
            '/changes/77/comments': {'a.cc': [line('c1', 3, 'Why?', unresolved=True, is_ai=True),
                                              line('c2', 3, 'Done.', in_reply_to='c1'),
                                              # A range ending before a line's first character has none of that line.
                                              line('c3', 4, 'These.', side='PARENT', range={'start_line': 2, 'start_character': 0, 'end_line': 4, 'end_character': 0})],
                                     '/PATCHSET_LEVEL': [{'id': 'c4', 'patch_set': 2, 'message': 'LGTM', 'updated': '2026-12-01 11:00:00.000000000',
                                                          'author': {'_account_id': 5}}]},
            '/changes/77/revisions/2/files/a.cc/content': base64.b64encode(b'one\n\nthree\nfour\n'),
            '/changes/77/revisions/2/files/a.cc/content?parent=1': base64.b64encode(b'one\ntwo\nthree\nfour\n'),
            '/changes/77/revisions/2/files/%2FCOMMIT_MSG/diff': {'content': [{'ab': ['Parent: x', '']}, {'a': ['Old'], 'b': ['Add things']}]},
        }
        asked = []

        def answer(host, path, is_json=True):
            asked.append((host, path, is_json))
            return answers[path]
        with mock.patch.object(self.gerrit, 'asked', answer):
            got = self.gerrit.fetch('gerrit.example.com', 77, {})
        self.assertEqual(got['data']['change'], {'project': 'proj/src', 'number': 77, 'title': 'Add things', 'state': 'open', 'author': 'me',
                                                 'patchSet': 2, 'revision': 'r2', 'unresolved': 1,
                                                 'patchSets': [{'number': 1, 'revision': 'r1', 'kind': 'REWORK', 'time': None},
                                                               {'number': 2, 'revision': 'r2', 'kind': 'TRIVIAL_REBASE', 'time': '2026-12-01T09:00:00Z'}]})
        self.assertEqual(got['data']['message'], 'Parent: x\n\nAdd things')
        by_id = {c['id']: c for c in got['data']['comments']}
        self.assertEqual([(c['start'], c['end'], c['side'], c['replies'], c['unresolved'], c['isAi'], c['time']) for c in (by_id['c1'], by_id['c3'])],
                         [(3, 3, 'REVISION', None, True, True, '2026-12-01T10:00:00Z'), (2, 3, 'PARENT', None, False, False, '2026-12-01T10:00:00Z')])
        self.assertEqual((by_id['c4']['author'], by_id['c4']['start']), ('account 5', None))
        # A thread is placed by its first comment's lines in its patch set, the nearest lines that are not blank around them.
        self.assertEqual(got['places'], {'c1': {'quote': 'three', 'line': 3, 'before': 'one', 'after': 'four'},
                                         'c3': {'quote': 'two\nthree', 'line': 2, 'before': 'one', 'after': 'four'}, 'c4': {}})
        self.assertEqual([thread['unresolved'] for thread in self.gerrit.threads(got['data']['comments'])], [False, False, False])
        # Asked again, the texts of the threads it placed are not read again, nor a patch set's description.
        asked.clear()
        with mock.patch.object(self.gerrit, 'asked', answer):
            self.gerrit.fetch('gerrit.example.com', 77, got)
        self.assertEqual([path for _, path, _ in asked], ['/changes/77/detail?o=ALL_REVISIONS', '/changes/77/comments'])
        # Not reached: what it had, and why.
        with mock.patch.object(self.gerrit, 'asked', side_effect=self.gerrit.Refused('Gerrit not reached (offline?)')):
            kept = self.gerrit.fetch('gerrit.example.com', 77, got)
        self.assertEqual((kept['data'], kept['error']), (got['data'], 'Gerrit not reached (offline?)'))

    def test_lines_are_found_again_where_they_read_the_same_nearest_to_where_they_were(self):
        found = self.gerrit.found
        place = {'quote': 'x', 'line': 2, 'before': 'a', 'after': 'b'}
        self.assertEqual(found(place, ['x', 'c', 'a', 'x', 'b']), (4, 4, True))
        # One line around as then is enough, the nearest of such copies; with none, a copy among several is
        # another's line ("} else {"), and the comment's own is outdated where it was; an only copy is it.
        self.assertEqual(found({**place, 'before': '?'}, ['x', 'c', 'a', 'x', 'b']), (4, 4, True))
        self.assertEqual(found({**place, 'before': '?', 'after': '?'}, ['x', 'c', 'a', 'x', 'b']), (2, 2, False))
        self.assertEqual(found({**place, 'before': '?', 'after': '?'}, ['c', 'a', 'd', 'x', 'b']), (4, 4, True))
        self.assertEqual(found(place, ['a', 'y']), (2, 2, False))
        # Lines taken away, with lines added above them: under the line that stood over them, not at their old number.
        self.assertEqual(found({**place, 'line': 3}, ['p', 'q', 'r', 'a', 'b']), (4, 4, False))
        # Lines rewritten: the lines between the same two now.
        self.assertEqual(found({**place, 'line': 2}, ['p', 'q', 'a', 'z', 'b']), (4, 4, False))
        # At the text's start, with nothing over them then.
        self.assertEqual(found({**place, 'before': ''}, ['b', 'c']), (1, 1, False))
        self.assertIsNone(found({}, ['a']))


class GoogleDocs(unittest.TestCase):
    """A review of Google Docs against their Markdown, gdocsync's export: the Google Doc's text the older,
    the Markdown's the newer; the docs' comments as threads on what they quote; Publish running its command
    on what was accepted, then reading the export again. A stand-in export and command: no Google Doc."""

    # A stand-in for gdocsync's push --target then export: the target becomes the doc's Google Doc text, a
    # new google commit made through an index of its own, the work tree left alone.
    published = ('t=$(mktemp) && export GIT_INDEX_FILE="$t" && rm "$t" && git read-tree google && '
                 'git update-index --add --cacheinfo 100644,$(git hash-object -w {target}),{file} && '
                 'git tag -f google $(git commit-tree $(git write-tree) -p google -m published) >/dev/null && rm -f "$t"')

    def setUp(self):
        self.top = repo({'a.md': 'Alpha\n\nbeta\n\ngamma\n', 'b.md': 'same\n'})
        git(self.top, 'tag', 'google')
        write(self.top, {'a.md': 'Alpha\n\nBeta two\n\ngamma\n', 'docs.json': json.dumps([{'file': 'a.md'}, {'file': 'b.md'}]),
                         'comments.json': json.dumps({'a.md': [
                             {'quote': 'gamma', 'author': 'Ana', 'time': '2026-12-01T10:00:00Z', 'text': 'Keep.', 'fate': None,
                              'url': 'https://docs.google.com/document/d/D/edit?disco=AAA', 'replies': [{'author': 'Bo', 'text': 'Sure.'}]},
                             {'quote': 'beta', 'author': 'Ana', 'time': '2026-12-01T10:01:00Z', 'text': 'Why?', 'fate': 'edited', 'replies': []},
                             {'quote': 'gone words', 'author': 'Bo', 'time': '2026-12-01T10:02:00Z', 'text': 'Old.', 'replies': []}]})})
        self.rv = self.reviewed()

    def reviewed(self, publish=None):
        return review.Review(review.KINDS['gdocs'].gdocs_review(str(self.top), publish, None, ''))

    def test_the_review_a_session_made_is_its_current_one_and_its_page(self):
        who = scratch.session()
        made = review.KINDS['gdocs'].gdocs_review(str(self.top), None, None, who)
        self.assertEqual((review.current_review(who, []), [r.session for r in review.waited_reviews(who)]), (made, [made]))
        printed = io.StringIO()
        with mock.patch('sys.argv', ['review.py', '--session', who]), \
                mock.patch.object(review.shared('server'), 'running', return_value=True), contextlib.redirect_stdout(printed):
            review.main()
        self.assertTrue(printed.getvalue().strip().endswith(f'/s/{made}/'), printed.getvalue())
        # Left long untouched, the mod's row leaves it out.
        old = time.time() - review.active_seconds - 60
        os.utime(review.store / made / 'gdocs.json', (old, old))
        self.assertIsNone(review.current_review(who, []))

    def test_the_index_has_it_active_from_when_it_was_made(self):
        row = next(row for row in review.listed_reviews()['rows'] if row['href'] == f's/{self.rv.session}/')
        self.assertLess(time.time() - row['when'], 60)

    def test_each_doc_is_its_google_docs_text_against_its_markdown(self):
        files = listed(self.rv)
        self.assertEqual(set(files), {'a.md'})
        texts = self.rv.opened(files['a.md']['key'])['texts']
        self.assertEqual((texts['orig']['text'], texts['disk']['text']), ('Alpha\n\nbeta\n\ngamma\n', 'Alpha\n\nBeta two\n\ngamma\n'))
        listing = self.rv.listing()
        self.assertEqual((listing['title'], listing['canReject'], listing['canCommit'], listing['gdocs']['toPublish']),
                         (f'Google Docs vs Markdown · {self.top.name}', False, False, 0))

    def test_the_docs_comments_are_threads_on_the_lines_they_quote(self):
        threads = {thread['entries'][0]['text']: thread for thread in self.rv.listing()['threads']}
        keep, why, old = threads['Keep.'], threads['Why?'], threads['Old.']
        # On unchanged text: the Markdown's line; on changed text, the Google Doc's, by the line it stood at.
        self.assertEqual((keep['side'], keep['start'], keep['quote'], keep['origin'], keep['id']), ('disk', 5, 'gamma', 'Google Docs', 'gd-AAA'))
        self.assertEqual([(entry['by'], entry['author'], entry['text']) for entry in keep['entries']], [('gdocs', 'Ana', 'Keep.'), ('gdocs', 'Bo', 'Sure.')])
        self.assertEqual((why['side'], why['start'], why['anchor'], why['anchorSide'], why['note']), ('orig', 3, 3, 'disk', 'a push edits its text'))
        self.assertEqual((old['isFile'], old['note']), (True, 'its text reads otherwise now'))

    def test_publish_runs_its_command_on_what_was_accepted_then_reads_the_export_again(self):
        rv = self.reviewed(publish=f'cd {self.top} && {self.published}')
        key = listed(rv)['a.md']['key']
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        self.assertEqual(rv.listing()['gdocs']['toPublish'], 1)
        rv.source.publish(threading.Lock())
        for _ in range(200):
            if rv.session not in review.KINDS['gdocs'].jobs:
                break
            time.sleep(0.02)
        rv = review.Review(rv.session)
        said = rv.listing()['gdocs']['said']
        self.assertEqual((said['what'], said['done'], said['error']), ('publish', ['a.md'], None))
        # The Google Doc now reads as the Markdown: nothing left to publish, and the doc leaves the review.
        self.assertEqual(git(self.top, 'show', 'google:a.md'), 'Alpha\n\nBeta two\n\ngamma\n')
        self.assertEqual((rv.listing()['gdocs']['toPublish'], listed(rv)), (0, {}))

    def test_a_commit_of_accepted_doc_changes_comes_to_the_google_docs_review_accepted(self):
        # The repository whose docs are in Google Docs, and its export beside it, in step; gdocsync stood in
        # for: every doc mapped, its export the Markdown as it is, ↻ a copy of the committed text.
        source = repo({'a.md': 'One\n\ntwo\n\nthree\n'})
        export = source.with_name(f'{source.name}-google')
        export.mkdir()
        for args in (['init', '-q'], ['config', 'user.email', 't@t'], ['config', 'user.name', 't']):
            git(export, *args)
        write(export, {'a.md': 'One\n\ntwo\n\nthree\n'})
        git(export, 'add', 'a.md')
        git(export, 'commit', '-qm', 'google')
        git(export, 'tag', 'google')
        kind = review.KINDS['gdocs']
        refresh = f'git -C {source} show HEAD:a.md > {export}/a.md'
        with mock.patch.object(kind, 'mapped', return_value={'a.md'}), mock.patch.object(kind, 'exporter', return_value=lambda md: md):
            docs = review.Review(kind.gdocs_review(str(export), None, refresh, ''))
            self.assertEqual(listed(docs), {})
            # My edits, accepted on the page and committed there.
            write(source, {'a.md': 'One\n\nTWO\n\nthree\n\nfour\n'})
            edits = reviewed(source)
            key = listed(edits)['a.md']['key']
            edits.apply(key, 'accept', None, scratch.expected(edits, key, 'accept'))
            tree = edits.commit_plan()['trees'][0]
            edits.commit(tree['top'], [f['path'] for f in tree['files']], 'Edit a')
            self.assertEqual(len(kind.handed(source.name)['a.md']), 2)
            # The review of the Google Docs sees the commit handed on, reads the export again, and has the
            # commit's changes accepted, to publish, as one History entry of the commit.
            kind.Source(docs, kind.info_of(docs.record)).on_poll(threading.Lock())
            for _ in range(200):
                if docs.session not in kind.jobs:
                    break
                time.sleep(0.02)
            docs = review.Review(docs.session)
            files = listed(docs)
            self.assertEqual((files['a.md']['pending'], docs.listing()['gdocs']['toPublish']), (None, 1))
            self.assertEqual((docs.last_commit()['commit'], kind.handed(source.name)), (git(source, 'rev-parse', '--short=10', 'HEAD').strip(), {}))
            # A commit made elsewhere, not reviewed on the page: its change comes to review.
            write(source, {'a.md': 'One\n\nTWO\n\nthree\n\nfour\n\nfive\n'})
            git(source, 'commit', '-qam', 'unreviewed')
            write(export, {'a.md': git(source, 'show', 'HEAD:a.md')})
            docs.source.on_page_load(threading.Lock())
            self.assertIsNotNone(listed(review.Review(docs.session))['a.md']['pending'])

    def test_the_page_loading_reads_the_export_again_once_it_changed(self):
        write(self.top, {'a.md': 'Alpha\n\nBeta three\n\ngamma\n'})
        self.rv.source.on_page_load(threading.Lock())
        key = listed(self.rv)['a.md']['key']
        self.assertEqual(review.Review(self.rv.session).opened(key)['texts']['disk']['text'], 'Alpha\n\nBeta three\n\ngamma\n')


class Scope(unittest.TestCase):
    """A session's review scoped to a patch of its work (--scope): its files alone, a change the recorder did
    not see taken in, and Commit of the patch alone."""

    def setUp(self):
        self.top, self.who = repo({'a.py': 'a1\n', 'b.py': 'b1\n', 'c.py': 'c1\n', 'd.py': 'd1\n'}), scratch.session()
        for name in ('a.py', 'b.py'):
            scratch.hook('pre', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})
            write(self.top, {name: name[0].upper() + '1\n'})
            scratch.hook('post', self.who, self.top, 'Edit', {'file_path': str(self.top / name)})
        self.rv = review.Review(self.who)

    def test_a_scope_shows_its_files_alone_and_takes_in_a_change_the_recorder_missed(self):
        write(self.top, {'c.py': 'C1\n'})
        kept, missed = self.rv.set_scope([f'{self.top}/a.py', f'{self.top}/c.py', f'{self.top}/d.py', f'{self.top}/nope.py'])
        self.assertEqual([os.path.basename(path) for path in kept], ['a.py', 'c.py'])
        self.assertEqual([(os.path.basename(path), why) for path, why in missed],
                         [('d.py', 'no change from HEAD'), ('nope.py', 'no file the session could have changed there')])
        files = listed(self.rv)
        self.assertEqual((set(files), counts(files['c.py']), self.rv.listing()['scope']), ({'a.py', 'c.py'}, (1, 1), 2))
        # Commit offers the patch alone, once accepted.
        for name in ('a.py', 'c.py'):
            key = files[name]['key']
            self.rv.apply(key, 'accept', None, scratch.expected(self.rv, key, 'accept'))
        tree = self.rv.commit_plan()['trees'][0]
        self.assertEqual(({os.path.basename(f['path']) for f in tree['files']}, tree['left']), ({'a.py', 'c.py'}, []))
        # No paths: the whole review again.
        self.rv.set_scope([])
        self.assertEqual(set(listed(self.rv)), {'a.py', 'b.py', 'c.py'})

    def test_a_missed_file_starts_at_head_even_when_reviewed_changes_are_shown(self):
        write(self.top, {'c.py': 'landed\n', 'd.py': 'also landed\n'})
        git(self.top, 'commit', '-qm', 'previous patch', 'c.py', 'd.py')
        write(self.top, {'c.py': 'landed\nnext\n'})
        kept, missed = self.rv.set_scope([f'{self.top}/c.py', f'{self.top}/d.py'])
        self.assertEqual((kept, missed), ([f'{self.top}/c.py'], [(f'{self.top}/d.py', 'no change from HEAD')]))
        file = listed(self.rv)['c.py']
        self.assertEqual((counts(file), counts(file, 'accepted')), ((1, 0), None))

    def test_a_landed_scope_releases_even_if_the_next_edit_is_already_on_disk(self):
        self.rv.checkpoint()
        self.rv.set_scope([f'{self.top}/a.py', f'{self.top}/b.py'])
        git(self.top, 'commit', '-qm', 'first', 'a.py')
        self.rv.checkpoint()
        self.assertIsNotNone(self.rv.scope()[0])
        git(self.top, 'commit', '-qm', 'second', 'b.py')
        write(self.top, {'b.py': 'next patch\n'})
        self.rv.checkpoint()
        self.assertIsNone(self.rv.scope()[0])
        files = listed(self.rv)
        self.assertIsNone(files['a.py']['all'])
        self.assertEqual(counts(files['b.py'], 'all'), (1, 1))

    def test_unrelated_commit_keeps_a_partial_scope(self):
        self.rv.checkpoint()
        self.rv.set_scope([f'{self.top}/a.py'])
        git(self.top, 'commit', '-qm', 'other', 'b.py')
        self.rv.checkpoint()
        self.assertEqual(self.rv.scope()[0], {f'{self.top}/a.py'})


class GitScope(unittest.TestCase):
    """A git review scoped to paths (--scope) or to its docs (--docs): their files alone."""

    def setUp(self):
        self.top = repo({'docs/a.md': '# A\n', 'docs/old.md': '# Old\n', 'spec/b.html': '<p>b</p>\n', 'src/c.py': 'c\n',
                         'notes.txt': 'n\n', 'spec/index.html': '<script>var respecConfig = {};</script>\n<p>x</p>\n'})
        write(self.top, {'docs/a.md': '# A2\n', 'spec/b.html': '<p>B</p>\n', 'src/c.py': 'C\n', 'notes.txt': 'N\n'})
        git(self.top, 'mv', 'docs/old.md', 'src/old.md')
        self.rv = reviewed(self.top)
        self.everything = {'docs/a.md', 'src/old.md', 'spec/b.html', 'src/c.py', 'notes.txt'}

    def test_paths_and_folders_keep_their_files_alone(self):
        self.assertEqual(set(listed(self.rv)), self.everything)
        kept, missed = self.rv.set_scope([f'{self.top}/docs', f'{self.top}/notes.txt', '/elsewhere/x'])
        self.assertEqual(missed, [('/elsewhere/x', 'outside the work tree')])
        # A moved file by either of its places.
        self.assertEqual(set(listed(self.rv)), {'docs/a.md', 'src/old.md', 'notes.txt'})
        self.assertEqual((self.rv.listing()['scope'], self.rv.listing()['docs']), (3, False))
        self.rv.set_scope([])
        self.assertEqual((set(listed(self.rv)), self.rv.listing()['scope']), (self.everything, None))

    def test_docs_keeps_its_markdown_and_spec_files_alone(self):
        self.rv.set_scope([], docs=True)
        self.assertEqual(set(listed(self.rv)), {'docs/a.md', 'src/old.md', 'spec/b.html'})
        self.assertTrue(self.rv.listing()['docs'])
        # With paths, the docs among them.
        self.rv.set_scope([f'{self.top}/src'], docs=True)
        self.assertEqual(set(listed(self.rv)), {'src/old.md'})

    def test_a_session_s_review_is_not_scoped_to_docs(self):
        who = scratch.session()
        scratch.hook('pre', who, self.top, 'Edit', {'file_path': str(self.top / 'docs/a.md')})
        write(self.top, {'docs/a.md': '# A3\n'})
        scratch.hook('post', who, self.top, 'Edit', {'file_path': str(self.top / 'docs/a.md')})
        with self.assertRaises(review.Refusal):
            review.Review(who).set_scope([], docs=True)


class AgentFiles(unittest.TestCase):
    def test_codexs_own_files_stand_apart_unless_kept_in_a_repository(self):
        codex = scratch.home / '.codex'
        skill = codex / 'skills' / 'mine'
        skill.mkdir(parents=True, exist_ok=True)
        git(skill, 'init', '-q')
        self.assertTrue(review.is_other(f'{codex}/config.toml'))
        self.assertFalse(review.is_other(f'{skill}/SKILL.md'))
        self.assertTrue(review.is_other(f'{scratch.home}/.claude/settings.json'))
        self.assertTrue(review.is_other(f'{scratch.home}/.config/opencode/opencode.json'))


class DocPageList(unittest.TestCase):
    """What the doc page's list says and links: titles, the agent's own files, and a session's docs and reviews
    beside each other (Review.related())."""

    def setUp(self):
        self.top = repo({'spec.md': '# Spec\n\nOne.\n', 'draft.md': '# Old\n', 'code.py': 'x = 1\n'})
        self.who = scratch.session()

    def edit(self, place, text, who=None):
        """An edit of the file by the session, as the recorder's hooks see it."""
        who = who or self.who
        scratch.hook('pre', who, self.top, 'Edit', {'file_path': str(place)})
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text)
        scratch.hook('post', who, self.top, 'Edit', {'file_path': str(place)})

    def pr(self, files, owner, name='me/docs#7'):
        """A PR's review of the files, made by the owner, the work tree left at the base."""
        base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', '-b', f'pr-{name[-1]}')
        write(self.top, files)
        git(self.top, 'commit', '-qam', 'pr')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', base)
        return review.KINDS['revisions'].revisions_review(str(self.top), base, head, name, owner)

    def related(self, name):
        return review.Review(name).listing()['related']

    def test_a_docs_title_is_its_first_heading_of_the_first_level_as_words(self):
        for text, title in (('# Draft: issue for #8\n', 'Draft: issue for #8'),
                            ('---\nname: x\n# no\n---\n\n# A `b*c` **bold** [link](u) #\n', 'A b*c bold link'),
                            ('```\n# no\n```\nTitle _it_ snake_case\n===\n', 'Title it snake_case'),
                            ('````\n```\n# no\n````\n# Yes\n', 'Yes'),
                            ('```x``` a\n# After a code span\n', 'After a code span'),
                            ('## Two\n\n# One\n', 'One'), ('# `Map<K>` &amp; 2 * 3\n', 'Map<K> & 2 * 3'),
                            ('    # code\n#no\n', None), ('No heading.\n', None), ('', None)):
            self.assertEqual(review.title_in(text), title, text)

    def test_the_listing_names_a_doc_by_its_title_and_follows_it(self):
        write(self.top, {'spec.md': '# Spec, renamed\n', 'code.py': '# not a title\n'})
        rv = reviewed(self.top)
        self.assertEqual({name: file['title'] for name, file in listed(rv).items()}, {'spec.md': 'Spec, renamed', 'code.py': None})
        write(self.top, {'spec.md': '# Spec again\n'})
        self.assertEqual(listed(rv)['spec.md']['title'], 'Spec again')

    def test_an_agents_own_file_says_what_it_is(self):
        claude = f'{scratch.home}/.claude'
        app = f'{scratch.home}/Library/Application Support/Claude'
        for path, kind in ((f'{claude}/projects/p/memory/note.md', 'memory'), (f'{app}/side-session-notes/s/n.md', 'notes'),
                           (f'{claude}/handoffs/h.md', 'handoff'), (f'{claude}/settings.json', 'own'), ('/private/tmp/memory/a.md', 'temporary')):
            self.assertEqual(review.other_kind(path), kind, path)
        note = scratch.home / '.claude/projects/p/memory/note.md'
        self.edit(note, 'A fact.\n')
        self.edit(self.top / 'draft.md', '# Draft\n')
        kinds = {pathlib.Path(file['path']).name: file['otherKind'] for file in review.Review(self.who).listing()['files']}
        self.assertEqual(kinds, {'note.md': 'memory', 'draft.md': None})

    def test_a_pr_lists_the_docs_its_session_wrote_and_the_session_the_pr(self):
        made = self.pr({'spec.md': '# Spec\n\nTwo.\n'}, self.who)
        self.assertEqual(self.related(made), review.nothing_related)
        self.edit(self.top / 'draft.md', '# Draft issue\n\nText.\n')
        self.edit(scratch.home / '.claude/projects/p/memory/fact.md', '# A fact\n')
        found = self.related(made)
        self.assertEqual((found['session'], found['reviews']), (self.who, []))
        # The agent's own note is no doc of the work's: it is left on the session's page.
        self.assertEqual(found['docs'], [{'path': str(self.top / 'draft.md'), 'title': 'Draft issue', 'top': str(self.top),
                                          'pending': {'added': 3, 'removed': 1}}])
        back = self.related(self.who)
        self.assertEqual((back['docs'], back['older']), ([], 0))
        self.assertEqual(back['reviews'], [{'name': made, 'title': 'me/docs#7', 'files': 1, 'isDocs': False}])

    def test_git_is_asked_of_the_related_docs_before_the_records_lock(self):
        made = self.pr({'spec.md': '# Spec\n\nTwo.\n'}, self.who)
        self.edit(self.top / 'issues' / 'draft.md', '# Draft issue\n')
        for name in (made, self.who):
            rv = review.Review(name)
            rv.ask_git()
            with git_asked() as asked:
                related = rv.listing()['related']
            # But for the hunks GitHub has of a PR's own files, which it asks for as it did.
            self.assertEqual([args for args in asked if 'diff' not in args], [], name)
            self.assertTrue(related['docs'] or related['reviews'], name)

    def test_the_related_docs_are_those_waiting_the_last_written_first(self):
        made = self.pr({'spec.md': '# Spec\n\nTwo.\n'}, self.who)
        for name, when in (('late.md', 300), ('early.md', 100), ('gone.md', 200), ('landed.md', 400)):
            self.edit(self.top / name, f'# {name}\n')
            os.utime(self.top / name, (when, when))
        self.edit(self.top / 'code.py', 'x = 2\n')
        (self.top / 'gone.md').unlink()
        git(self.top, 'add', 'landed.md')
        git(self.top, 'commit', '-qm', 'landed')
        self.assertEqual([doc['title'] for doc in self.related(made)['docs']], ['late.md', 'early.md'])

    def test_a_doc_the_review_has_itself_is_not_listed_twice(self):
        write(self.top, {'spec.md': '# Spec\n\nMine.\n'})
        self.edit(self.top / 'draft.md', '# Draft\n')
        made = review.git_review(str(self.top), 'HEAD', self.who)
        self.assertEqual(self.related(made)['docs'], [])

    def test_only_a_doc_page_has_them_and_only_of_its_own_session(self):
        self.edit(self.top / 'draft.md', '# Draft\n')
        self.assertEqual(self.related(self.pr({'code.py': 'x = 3\n'}, self.who)), review.nothing_related)
        other = scratch.session()
        self.assertEqual(self.related(self.pr({'spec.md': '# Spec\n\nTwo.\n'}, other, 'me/docs#8')), review.nothing_related)
        self.assertEqual(self.related(self.pr({'spec.md': '# Spec\n\nThree.\n'}, '', 'me/docs#9')), review.nothing_related)

    def test_a_session_of_many_reviews_names_the_newest_and_counts_the_rest(self):
        self.edit(self.top / 'draft.md', '# Draft\n')
        made = [self.pr({'spec.md': f'# Spec\n\n{n}.\n'}, self.who, f'me/docs#{n}') for n in range(1, 8)]
        for at, name in enumerate(made):
            info = json.loads((review.store / name / 'revisions.json').read_text())
            (review.store / name / 'revisions.json').write_text(json.dumps({**info, 'updated': f'2026-01-0{at + 1}T00:00:00'}))
        found = self.related(self.who)
        self.assertEqual(([each['name'] for each in found['reviews']], found['older']), (made[:1:-1], 2))


class Rendered(unittest.TestCase):
    """The Rendered view of a Markdown file: two of its texts rendered and diffed block by block."""

    def setUp(self):
        self.top = repo({'docs/a.md': '# Notes\n\nAlpha beta gamma.\n', 'a.py': 'x\n'})

    def asked(self, path):
        """What the page's GET of path within /code answers: (status, JSON)."""
        answer = io.BytesIO()
        h = mock.Mock(path=path, command='GET', wfile=answer, server=mock.Mock(locks={}))
        review.respond(h, 'GET')
        return h.send_response.call_args.args[0], json.loads(answer.getvalue())

    def test_a_view_s_two_texts_are_diffed_rendered(self):
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha beta delta.\n\nA new paragraph.\n'})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        status, diff = self.asked(f'/api/{rv.session}/rendered/{key}?left=base&right=disk')
        self.assertEqual((status, diff['changes']), (200, 2))
        self.assertIn('<del class="chg"', diff['html'])
        self.assertIn('delta', diff['html'])
        self.assertIn('data-kind="add"', diff['html'])
        # Accepted, nothing accepted yet: its two texts are the same.
        self.assertEqual(self.asked(f'/api/{rv.session}/rendered/{key}?left=orig&right=base')[1]['changes'], 0)

    def test_a_text_the_review_has_not_is_refused(self):
        write(self.top, {'docs/a.md': '# Notes\n'})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        self.assertEqual(self.asked(f'/api/{rv.session}/rendered/{key}?left=base&right=nowhere')[0], 400)

    def test_only_a_markdown_file_is_rendered(self):
        write(self.top, {'a.py': 'y\n'})
        rv = reviewed(self.top)
        status, answer = self.asked(f'/api/{rv.session}/rendered/{listed(rv)["a.py"]["key"]}?left=base&right=disk')
        self.assertEqual((status, answer['error']), (400, 'Only a Markdown file, or a file of a ReSpec spec, is shown rendered.'))

    def rendered_now(self, rv, key):
        texts = rv.opened(key)['texts']
        return review.rendered(rv.opened(key)['path'], texts['base']['text'], texts['disk']['text'])

    def test_each_rendered_change_takes_the_lines_of_the_source_it_comes_from(self):
        old = ('# Guide\n\nNodes come from a fresh image.\n\n1. Order the node.\n2. Install the OS.\n3. Join it.\n\n'
               'An old paragraph, removed.\n\nSee the notes, wrapped\non two lines.\n')
        new = ('# Guide\n\nNodes come from a snapshot image.\n\n1. Order the node.\n2. Join it.\n\n'
               'See the notes, wrapped on\ntwo lines.\n')
        write(self.top, {'docs/a.md': old})
        git(self.top, 'commit', '-qam', 'old')
        write(self.top, {'docs/a.md': new})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        diff = self.rendered_now(rv, key)
        self.assertEqual(diff['changes'], 3)
        by_line = {tuple(placed['left'] or ()): placed for placed in diff['lines'].values()}
        self.assertEqual((by_line[(3, 3)]['right'], by_line[(3, 3)]['spans']),
                         ([3, 3], [{'leftStart': 2, 'leftEnd': 3, 'rightStart': 2, 'rightEnd': 3}]))
        # A removed block takes its old lines alone: the next paragraph's, wrapped anew, can share a change
        # of the source with them.
        self.assertTrue(all(span['rightStart'] == span['rightEnd'] for span in by_line[(9, 9)]['spans']))
        # The rewrap, half in a change of the source a rendered change takes, is not offered yet: taking it
        # now would change how the doc renders.
        self.assertEqual(diff['unrendered'], [])
        # Accepted one by one, as the page does, each in the doc as it then renders.
        for _ in range(diff['changes']):
            first = next(iter(self.rendered_now(rv, key)['lines'].values()))
            rv.apply(key, 'accept', first['spans'], scratch.expected(rv, key, 'accept'))
        after = self.rendered_now(rv, key)
        self.assertEqual((after['changes'], after['lines']), (0, {}))
        # What is left renders the same: the list renumbered, the paragraph wrapped anew.
        self.assertTrue(after['unrendered'])
        rv.apply(key, 'accept', after['unrendered'], scratch.expected(rv, key, 'accept'))
        self.assertIsNone(listed(rv)['docs/a.md']['pending'])

    def test_a_sentence_edited_alike_in_two_places_is_two_changes_each_on_its_own_lines(self):
        # A change's key is its words' with those around them: the same edit of the same sentence elsewhere
        # in the doc reads the same, and is another change all the same.
        old = '# One\n\nPerform a fetch with the request and the body given.\n\nBetween the two.\n\n# Two\n\nPerform a fetch with the request and the body given.\n'
        new = old.replace('the body', 'the response body')
        diff = review.rendered(str(self.top / 'docs/a.md'), old, new)
        self.assertEqual((diff['changes'], len(set(re.findall(r'data-k="(\w+)"', diff['html'])))), (2, 2))
        self.assertEqual(sorted((placed['left'], placed['right'], len(placed['spans'])) for placed in diff['lines'].values()),
                         [([3, 3], [3, 3], 1), ([9, 9], [9, 9], 1)])
        # So are a block added alike in two places, each under a key of its own.
        added = review.rendered(str(self.top / 'docs/a.md'), '# One\n\nA.\n\n# Two\n\nB.\n', '# One\n\nA.\n\nSame words.\n\n# Two\n\nB.\n\nSame words.\n')
        self.assertEqual(sorted(placed['right'] for placed in added['lines'].values()), [[5, 5], [11, 11]])

    def test_a_paragraph_split_or_two_joined_is_accepted_from_each_of_its_rendered_changes(self):
        # A blank line put between two lines of a paragraph splits it; one taken away joins two. Its rendered
        # changes, words gone from one paragraph and a paragraph added (or the other way round), stand on
        # lines of the source that did not change: each takes the blank line, so either accepts both.
        split = ('# T\n\nAlpha beta.\nGamma delta.\n\nEnd.\n', '# T\n\nAlpha beta.\n\nGamma delta.\n\nEnd.\n')
        blank_line = {'leftStart': 3, 'leftEnd': 3, 'rightStart': 3, 'rightEnd': 4}
        joined = {'leftStart': 3, 'leftEnd': 4, 'rightStart': 3, 'rightEnd': 3}
        for (old, new), span in ((split, blank_line), (split[::-1], joined)):
            with self.subTest(new=new):
                top = repo({'docs/a.md': old})
                write(top, {'docs/a.md': new})
                rv = reviewed(top)
                key = listed(rv)['docs/a.md']['key']
                diff = self.rendered_now(rv, key)
                self.assertEqual([placed['spans'] for placed in diff['lines'].values()], [[span], [span]])
                rv.apply(key, 'accept', diff['lines'][list(diff['lines'])[-1]]['spans'], scratch.expected(rv, key, 'accept'))
                self.assertIsNone(listed(rv)['docs/a.md']['pending'])

    def test_a_paragraph_wrapped_anew_alone_does_not_render(self):
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha beta\ngamma.\n'})
        git(self.top, 'commit', '-qam', 'wrapped')
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha\nbeta gamma.\n'})
        rv = reviewed(self.top)
        diff = self.rendered_now(rv, listed(rv)['docs/a.md']['key'])
        self.assertEqual((diff['changes'], diff['lines']), (0, {}))
        self.assertEqual(diff['unrendered'], [{'leftStart': 2, 'leftEnd': 4, 'rightStart': 2, 'rightEnd': 4}])

    def test_a_link_s_target_alone_changed_is_a_source_change_the_doc_does_not_show(self):
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha, see [this](http://x).\n'})
        git(self.top, 'commit', '-qam', 'linked')
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha, see [this](http://y).\n'})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        diff = self.rendered_now(rv, key)
        self.assertEqual((diff['changes'], diff['lines']), (0, {}))
        self.assertEqual(diff['unrendered'], [{'leftStart': 2, 'leftEnd': 3, 'rightStart': 2, 'rightEnd': 3}])
        rv.apply(key, 'accept', diff['unrendered'], scratch.expected(rv, key, 'accept'))
        self.assertIsNone(listed(rv)['docs/a.md']['pending'])

    def test_a_doc_with_raw_html_its_render_drops_is_placed_in_the_source_still(self):
        write(self.top, {'docs/a.md': '# T\n\n<style>p{color:red}</style>\n\nAlpha beta.\n'})
        git(self.top, 'commit', '-qam', 'styled')
        write(self.top, {'docs/a.md': '# T\n\n<style>p{color:red}</style>\n\nAlpha gamma.\n'})
        rv = reviewed(self.top)
        diff = self.rendered_now(rv, listed(rv)['docs/a.md']['key'])
        self.assertEqual([placed['right'] for placed in diff['lines'].values()], [[5, 5]])

    def test_each_block_of_the_new_text_has_its_lines_words_and_whether_it_shows_unchanged(self):
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha, see [this](http://x).\n\n- one\n- two\n\nGamma &amp; delta.\n'})
        git(self.top, 'commit', '-qam', 'notes')
        # A link's target alone changed shows no change in the doc.
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha, see [this](http://y).\n\n- one\n- two more\n\nGamma &amp; delta.\n'})
        rv = reviewed(self.top)
        diff = self.rendered_now(rv, listed(rv)['docs/a.md']['key'])
        self.assertEqual(diff['blocks'], [[1, 1, 'Notes', True, 1], [3, 3, 'Alpha see this', True, 3], [5, 5, 'one', True, 5],
                                          [6, 6, 'two more', False, None], [8, 8, 'Gamma delta', True, 8]])

    def reviewed_now(self, rv, key):
        """The doc before the review against the file now, each change with how far its review is."""
        opened = rv.opened(key)
        texts = opened['texts']
        return review.rendered(opened['path'], texts['orig']['text'], texts['disk']['text'], between=texts['base']['text'])

    def test_a_doc_before_and_now_says_how_far_each_change_is_and_what_accept_and_unaccept_take(self):
        old = ('# Guide\n\nNodes come from a fresh image.\n\n1. Order the node.\n2. Install the OS.\n3. Join it.\n\n'
               'An old paragraph, removed.\n\nSee the notes, wrapped\non two lines.\n')
        new = ('# Guide\n\nNodes come from a snapshot image.\n\n1. Order the node.\n2. Join it.\n\n'
               'See the notes, wrapped on\ntwo lines.\n\nA paragraph added.\n')
        write(self.top, {'docs/a.md': old})
        git(self.top, 'commit', '-qam', 'old')
        write(self.top, {'docs/a.md': new})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        states = lambda diff: [placed['state'] for placed in diff['lines'].values()]
        act = lambda action, spans: rv.apply(key, action, spans, scratch.expected(rv, key, action))
        diff = self.reviewed_now(rv, key)
        keys = list(diff['lines'])
        # Nothing accepted yet: each change is pending, and accepts what it takes of the source's changes.
        self.assertEqual(states(diff), ['pending'] * 4)
        self.assertTrue(all(placed['accept'] == placed['spans'] and not placed['unaccept'] for placed in diff['lines'].values()))
        # Accepted one by one: the doc compared stays the one before the review, so the changes keep their
        # keys, and each says it is accepted, with what Unaccept takes back.
        for done, each in enumerate(keys):
            act('accept', self.reviewed_now(rv, key)['lines'][each]['accept'])
            after = self.reviewed_now(rv, key)
            self.assertEqual(list(after['lines']), keys)
            self.assertEqual(states(after), ['accepted'] * (done + 1) + ['pending'] * (3 - done))
            self.assertEqual(after['lines'][each]['accept'], [])
            self.assertTrue(after['lines'][each]['unaccept'])
        # What is left pending renders the same, the list renumbered and the paragraph wrapped anew: offered
        # once no rendered change shares a change of the source with it.
        self.assertTrue(after['unrendered'])
        act('accept', after['unrendered'])
        self.assertIsNone(listed(rv)['docs/a.md']['pending'])
        done = self.reviewed_now(rv, key)
        self.assertEqual((states(done), done['unrendered']), (['accepted'] * 4, []))
        # Unaccepted one by one, each pending again as it was; the last leaves nothing accepted that renders.
        for undone, each in enumerate(keys):
            act('unaccept', self.reviewed_now(rv, key)['lines'][each]['unaccept'])
            self.assertEqual(states(self.reviewed_now(rv, key)), ['pending'] * (undone + 1) + ['accepted'] * (3 - undone))
        accepted = rv.opened(key)['texts']['base']['text']
        self.assertEqual(review.rendered(str(self.top / 'docs/a.md'), old, accepted)['changes'], 0)

    def reviewed_of(self, old, new, between):
        return review.rendered(str(self.top / 'docs/a.md'), old, new, between=between)

    def test_an_item_edited_under_one_added_takes_its_own_old_line_s_place_not_the_added_one_s(self):
        # The source's change pairs the old item with the added one, the first of the two new lines.
        old = '# T\n\n- Per site rates, which only the extension has.\n- Cross currency: the prototype never compares the two assets.\n- Grant continuation by redirect.\n'
        new = ('# T\n\n- Per site rates, which only the extension has.\n- Grants and top up: who manages money once native holds the key.\n'
               '- Cross currency: the prototype never compares the two assets at all.\n- Grant continuation by redirect.\n')
        diff = self.reviewed_of(old, new, old)
        edited = next(placed for placed in diff['lines'].values() if placed['left'])
        accepted = review.spliced(old.encode(), new.encode(), edited['accept'], False).decode()
        # One accept: the item reads as it does now, once, the added one still to accept.
        self.assertEqual(accepted, old.replace('two assets.', 'two assets at all.'))
        self.assertEqual(sorted(placed['state'] for placed in self.reviewed_of(old, new, accepted)['lines'].values()), ['accepted', 'pending'])

    def test_a_paragraph_edited_with_a_list_added_before_it_is_accepted_and_put_back_where_it_reads(self):
        # Its old line is in the source's change that brings the list, its new one in the next.
        old = ('Why it matters.\n\nSo the moment Chrome answers, the extension stops delivering events.\n\n'
               'Fix: split the bail into checks.\n\nWorth knowing when touching it.\n')
        new = ('Why it matters.\n\n- The polyfill returns early.\n- Load and error dispatch elsewhere.\n\n'
               'So the moment Chrome answers, the extension stops firing events.\n\nWorth knowing when touching it.\n')
        edited = lambda diff: next(placed for placed in diff['lines'].values() if placed['left'] and placed['right'])
        accepted = review.spliced(old.encode(), new.encode(), edited(self.reviewed_of(old, new, old))['accept'], False).decode()
        self.assertEqual(accepted, old.replace('delivering', 'firing'))
        # Put back from all accepted, its old line stands after the list, parted from it, not before.
        back = review.spliced(old.encode(), new.encode(), edited(self.reviewed_of(old, new, new))['unaccept'], True).decode()
        self.assertEqual(back, new.replace('firing', 'delivering'))
        # The list accepted alone stands parted from the paragraph that stays under it.
        added = next(placed for placed in self.reviewed_of(old, new, old)['lines'].values() if not placed['left'])
        listed_alone = review.spliced(old.encode(), new.encode(), added['accept'], False).decode()
        self.assertIn('- Load and error dispatch elsewhere.\n\nSo the moment Chrome answers, the extension stops delivering events.', listed_alone)

    def test_a_change_edited_after_its_accept_says_so_and_one_with_more_beside_what_was_accepted_says_part(self):
        old = '# Guide\n\nIt needs a database and a provider.\n\nDeploy as usual.\n\nKeys live in the file.\n'
        first = '# Guide\n\nIt needs a database, a cache and a provider.\n\nDeploy as usual, then check.\n\nKeys live in the file.\n\nRotate them.\n'
        earlier = lambda new, between: [placed.get('earlier') for placed in self.reviewed_of(old, new, between)['lines'].values()]
        # Nothing accepted, all of it, or some changes whole: none stands to an earlier accept.
        self.assertEqual((earlier(first, old), earlier(first, first)), ([None] * 3, [None] * 3))
        accepted = first.replace(', then check', '')
        self.assertEqual(earlier(first, accepted), [None] * 3)
        # The first one's line edited again, a paragraph added under the last: both to review again, the one
        # edited since, the other accepted in part; the change never accepted says neither.
        again = first.replace('a cache', 'a cache, a queue') + '\nKeep the old one a day.\n'
        diff = self.reviewed_of(old, again, accepted)
        self.assertEqual([(placed['state'], placed['earlier']) for placed in diff['lines'].values()],
                         [('pending', 'edited'), ('pending', None), ('pending', 'part')])
        # Two paragraphs of several added in one block, accepted with the blank lines beside them, as a
        # selection in the doc takes them: the block is accepted in part, none of it edited since.
        old = '# Rollout\n\nHow a change moves.\n\n## Keys\n\nKeys live in the file.\n'
        paragraphs = [f'Paragraph {n} of the new step.' for n in range(1, 5)]
        grown = old.replace('## Keys', '## Step\n\n' + '\n\n'.join(paragraphs) + '\n\n- first point\n- second point\n\n## Keys')
        some = old.replace('## Keys', '\n' + '\n\n'.join(paragraphs[1:3]) + '\n\n## Keys')
        self.assertEqual([(placed['state'], placed['earlier']) for placed in self.reviewed_of(old, grown, some)['lines'].values()], [('pending', 'part')])
        # So is one whose first paragraphs were taken back: they wait among the lines that stay accepted.
        back = grown.replace('\n\n'.join(paragraphs[:2]) + '\n\n', '')
        self.assertEqual([(placed['state'], placed['earlier']) for placed in self.reviewed_of(old, grown, back)['lines'].values()], [('pending', 'part')])
        # The accepted text against the file has what changed since alone, each change's own spans what
        # Accept takes of it: the paragraph added since is accepted without the edit of the first line.
        since = self.reviewed_of(accepted, again, None)
        self.assertEqual(since['changes'], 3)
        added = next(placed for placed in since['lines'].values() if not placed['left'])
        taken = review.spliced(accepted.encode(), again.encode(), added['spans'], False).decode()
        self.assertEqual(taken, accepted + '\nKeep the old one a day.\n')

    def test_a_file_the_review_has_no_change_in_takes_a_comment_which_stays_with_it_once_it_has_one(self):
        write(self.top, {'docs/b.md': '# Other\n\nUntouched.\n'})
        git(self.top, 'add', 'docs/b.md')
        git(self.top, 'commit', '-qm', 'other')
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha beta delta.\n'})
        rv = reviewed(self.top)
        path = str(self.top / 'docs/b.md')
        self.assertNotIn('docs/b.md', listed(rv))
        said = rv.comment({'plain': path, 'side': 'base', 'start': 3, 'end': 3, 'quote': 'Untouched.', 'text': 'Why untouched?'})
        # On its text on disk, under the key a change of it would have; told as a file with no change.
        self.assertEqual((said['key'], said['path'], said['side'], said['isUnchanged']), (review.key(path), path, 'disk', True))
        thread = next(thread for thread in rv.threads() if thread['id'] == said['id'])
        self.assertEqual((thread['path'], thread['start'], thread['quote']), (path, 3, 'Untouched.'))
        self.assertIn(f"{path}, line 3 (a file the review has no change in) (comment {said['id']}):", review.described([said], rv))
        # A path the tree has not, or one outside it, takes none.
        for bad in (str(self.top / 'docs/none.md'), '/etc/hosts'):
            with self.assertRaises(review.Refusal):
                rv.comment({'plain': bad, 'start': 1, 'end': 1, 'text': 'No.'})
        # Once the file has a change the thread is its file's: the same key.
        write(self.top, {'docs/b.md': '# Other\n\nTouched.\n'})
        self.assertEqual(listed(reviewed(self.top))['docs/b.md']['key'], said['key'])

    def test_the_page_is_told_each_change_s_state_of_the_doc_before_against_the_file_now_alone(self):
        write(self.top, {'docs/a.md': '# Notes\n\nAlpha beta delta.\n\nA new paragraph.\n'})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        diff = self.asked(f'/api/{rv.session}/rendered/{key}?left=orig&right=disk')[1]
        self.assertEqual([placed['state'] for placed in diff['lines'].values()], ['pending', 'pending'])
        rv.apply(key, 'accept', list(diff['lines'].values())[1]['accept'], scratch.expected(rv, key, 'accept'))
        diff = self.asked(f'/api/{rv.session}/rendered/{key}?left=orig&right=disk')[1]
        self.assertEqual([placed['state'] for placed in diff['lines'].values()], ['pending', 'accepted'])
        # The accepted text against the file, as a change's Accept reads them, has the one still pending.
        pending = self.asked(f'/api/{rv.session}/rendered/{key}?left=base&right=disk')[1]
        self.assertEqual((pending['changes'], 'state' in next(iter(pending['lines'].values()))), (1, False))

    def test_a_changed_image_in_a_paragraph_shows_as_it_was_and_as_it_is(self):
        diff = review.shared('rendered_diff')
        old = '<p>See <img src="data:image/png;base64,OLD" alt="the dot" /> here.</p>'
        new = '<p>See <img src="data:image/png;base64,NEW" alt="the dot" /> here.</p>'
        page, changes, _ = diff.block_diff(old, new, 'r')
        self.assertEqual(changes, 1)
        self.assertRegex(page, r'<del class="chg"[^>]*><img src="data:image/png;base64,OLD"')
        self.assertRegex(page, r'<ins class="chg"[^>]*><img src="data:image/png;base64,NEW"')
        # Two images changed alike in one doc are two changes, each under a key of its own.
        twice = diff.block_diff(old + old.replace('See', 'Also'), new + new.replace('NEW', 'NEWER').replace('See', 'Also'), 'r')[0]
        self.assertEqual(len(set(re.findall(r'data-k="(\w+)"', twice))), 2)

    def test_words_removed_from_the_start_of_an_item_now_a_paragraph_are_in_the_paragraph(self):
        diff = review.shared('rendered_diff')
        page, changes, _ = diff.block_diff('<ul>\n<li>Neither changes with the permission given.</li>\n</ul>',
                                           '<p>Test: nothing changes with the permission given.</p>', 'r')
        # Before the paragraph they would be a block of the doc more than the server lists lines of.
        self.assertEqual(changes, 1)
        self.assertRegex(page, r'^<p><del class="chg"[^>]*>Neither ?</del><ins ')

    def test_each_texts_images_are_its_own(self):
        old, new = b'\x89PNG\r\n\x1a\n' + bytes(16), b'\x89PNG\r\n\x1a\n' + bytes([1]) * 16
        (self.top / 'docs/pic.png').write_bytes(old)
        write(self.top, {'docs/a.md': '# Notes\n\n![a picture](pic.png)\n'})
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'pic')
        (self.top / 'docs/pic.png').write_bytes(new)
        write(self.top, {'docs/a.md': '# Notes\n\n![a picture](pic.png) Now blue.\n'})
        rv = reviewed(self.top)
        key = listed(rv)['docs/a.md']['key']
        shown = lambda side: self.asked(f'/api/{rv.session}/rendered/{key}?left={side}&right={side}')[1]['html']
        # The doc as it was shows the image as it was; as it is now, the image now.
        self.assertIn(base64.b64encode(old).decode(), shown('base'))
        self.assertNotIn(base64.b64encode(new).decode(), shown('base'))
        self.assertIn(base64.b64encode(new).decode(), shown('disk'))

    def test_its_relative_images_are_the_work_tree_s_and_no_other_file_is_read(self):
        (self.top / 'docs/pic.png').write_bytes(b'\x89PNG\r\n\x1a\n' + bytes(16))
        (self.top / 'docs/notes.txt').write_text('not an image')
        text = '# Notes\n\n![a picture](pic.png) ![a text](notes.txt)\n'
        diff = review.rendered(str(self.top / 'docs/a.md'), text, text)
        self.assertIn('src="data:image/png;base64,', diff['html'])
        self.assertIn('src="notes.txt"', diff['html'])


class Copied(unittest.TestCase):
    """What the page's Copy offers of a file: its path, a doc's text, plain and formatted, and its
    addresses elsewhere."""

    def setUp(self):
        self.top = repo({'docs/a.md': '# Notes\n\nSee [the guide](guide.md#steps), [the web](https://example.com), '
                                      '[nothing](gone.md) and `[code](guide.md)`.\n\n![a picture](pic.png)\n',
                         'docs/guide.md': '# Guide\n'})
        # The remote has the files, as the clone last saw it: nothing is asked of the network.
        git(self.top, 'remote', 'add', 'origin', 'git@github.com:acme/notes.git')
        git(self.top, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        write(self.top, {'docs/a.md': (self.top / 'docs/a.md').read_text() + '\nMore.\n'})
        self.rv = reviewed(self.top)
        self.key = listed(self.rv)['docs/a.md']['key']

    def asked(self, path):
        answer = io.BytesIO()
        h = mock.Mock(path=path, command='GET', wfile=answer, server=mock.Mock(locks={}))
        review.respond(h, 'GET')
        return h.send_response.call_args.args[0], json.loads(answer.getvalue())

    def test_a_doc_offers_its_path_its_text_and_its_link_on_the_remote(self):
        status, answer = self.asked(f'/api/{self.rv.session}/copy/{self.key}')
        options = {option['id']: option for option in answer['options']}
        self.assertEqual((status, list(options)), (200, ['path', 'md', 'rich', 'remote']))
        self.assertEqual(options['path']['text'], str(self.top / 'docs/a.md'))
        self.assertEqual((options['md'].get('get'), options['rich'].get('get')), ('md', 'rich'))
        self.assertEqual(options['remote']['text'], 'https://github.com/acme/notes/blob/main/docs/a.md')
        self.assertEqual(options['remote']['note'], 'acme/notes · main · differs from this copy')

    def test_a_doc_copied_has_its_links_to_the_repository_s_files_on_the_remote(self):
        status, copied = self.asked(f'/api/{self.rv.session}/copy/{self.key}?as=md')
        self.assertEqual(status, 200)
        # A link to a file the remote has, with its anchor; the web's, a file that is nowhere, a code
        # span's and an image stay as they are.
        self.assertIn('[the guide](https://github.com/acme/notes/blob/main/docs/guide.md#steps)', copied['text'])
        for kept in ('[the web](https://example.com)', '[nothing](gone.md)', '`[code](guide.md)`', '![a picture](pic.png)', 'More.'):
            self.assertIn(kept, copied['text'])
        self.assertEqual(copied['said'], 'Markdown · 1 link → GitHub · 1 left relative')
        # The doc before the review, as Before shows it, has not the line added since.
        self.assertNotIn('More.', self.asked(f'/api/{self.rv.session}/copy/{self.key}?as=md&side=orig')[1]['text'])

    def test_formatted_it_is_the_text_rendered_with_the_markdown_beside_it(self):
        copied = self.asked(f'/api/{self.rv.session}/copy/{self.key}?as=rich')[1]
        self.assertIn('href="https://github.com/acme/notes/blob/main/docs/guide.md#steps"', copied['html'])
        self.assertIn('<h1', copied['html'])
        self.assertIn('[the guide](https://github.com/acme/notes/blob/main/docs/guide.md#steps)', copied['text'])
        self.assertTrue(copied['said'].startswith('formatted text'))

    def test_a_file_that_is_no_doc_has_no_text_to_copy_and_one_with_no_remote_no_link(self):
        top = repo({'a.py': 'x\n'})
        write(top, {'a.py': 'y\n'})
        rv = reviewed(top)
        key = listed(rv)['a.py']['key']
        self.assertEqual([option['id'] for option in self.asked(f'/api/{rv.session}/copy/{key}')[1]['options']], ['path'])
        self.assertEqual(self.asked(f'/api/{rv.session}/copy/{key}?as=md')[0], 400)


class RenderedSpec(unittest.TestCase):
    """The Rendered view of a file of a ReSpec spec: the whole spec, rendered by the page from the review's
    texts of its sources, marked so its blocks are placed in them (../base/respec.py)."""
    index = ('<script class="remove">var respecConfig = {};</script>\n<p>Intro text.</p>\n'
             '<div data-include="section/a.html" data-include-replace="true"></div>\n'
             '<pre data-include="example.txt" data-include-format="text"></pre>\n')

    def setUp(self):
        self.respec = review.shared('respec')
        self.top = repo({'spec/index.html': self.index, 'spec/section/a.html': '<h2>A</h2>\n<p>Alpha beta.</p>\n<p>Gamma.</p>\n',
                         'spec/example.txt': '<b>as text</b>\n', 'site/page.html': '<p>Not a spec.</p>\n'})

    def asked(self, path, as_json=True):
        """What the page's GET of path within /code answers: (status, JSON, or the body)."""
        answer = io.BytesIO()
        h = mock.Mock(path=path, command='GET', wfile=answer, server=mock.Mock(locks={}))
        review.respond(h, 'GET')
        return h.send_response.call_args.args[0], json.loads(answer.getvalue()) if as_json else answer.getvalue()

    def rendered(self, rv, sides='left=base&right=disk', key=None):
        return self.asked(f'/api/{rv.session}/rendered/{key or listed(rv)["spec/section/a.html"]["key"]}?{sides}')[1]

    def render(self, rv, side):
        """The spec as ReSpec renders the review's text side of it, as RENDER posts it up: the entry's body,
        its include in place, the marks kept, the scripts gone and the text include's text in."""
        served = lambda path, query: self.asked(f'/api/{rv.session}/src/{side}/spec/{path}?{query}', False)[1].decode()
        page = served('index.html', 'render=1').split('<script>')[0]
        page = re.sub(r'<script class="remove"[^>]*>.*?</script>\n', '', page)
        page = re.sub(r'<div data-include="section/a.html\?rp=1"[^>]*></div>', lambda m: served('section/a.html', 'rp=1'), page)
        return page.replace('</pre>', '&lt;b&gt;as text&lt;/b&gt;\n</pre>')

    def test_marks_give_each_element_its_lines_and_come_out_whole(self):
        text = '<ul>\n<li>one\n<li>two\n  more\n</ul>\n<p>a\n<p>b\n\n<div>c</div>\n<script>if (a<b) x("<p>")</script>\n'
        found = self.respec.marked(text, 'f.html')
        self.assertEqual(re.findall(r'<(\w+) data-rp="f.html:(\d+-\d+)"', found),
                         [('ul', '1-5'), ('li', '2-2'), ('li', '3-4'), ('p', '6-6'), ('p', '7-7'), ('div', '9-9'), ('script', '10-10')])
        self.assertEqual(self.respec.unmarked(found), text)
        # An include in HTML asks for its file marked too; one of text, for it as it is.
        found = self.respec.marked(self.index, 'spec/index.html')
        self.assertIn('data-include="section/a.html?rp=1"', found)
        self.assertIn('data-include="example.txt" data-include-format="text"', found)
        # A body read as Markdown has no tags to mark.
        markdown = '<script>var respecConfig = {format: "markdown"};</script>\n<p>x</p>\n'
        self.assertEqual(self.respec.marked(markdown, 'i.html'), markdown)

    def test_a_spec_s_html_files_are_listed_as_a_spec_s(self):
        write(self.top, {'spec/section/a.html': '<p>Alpha.</p>\n', 'site/page.html': '<p>Changed.</p>\n'})
        rv = reviewed(self.top)
        self.assertEqual((listed(rv)['spec/section/a.html']['isSpec'], listed(rv)['site/page.html']['isSpec']), (True, False))
        # Which spec, for the page to step through its files as the one doc they show as: its index.html.
        self.assertEqual((listed(rv)['spec/section/a.html']['spec'], listed(rv)['site/page.html']['spec']), (str(self.top / 'spec/index.html'), None))
        status, answer = self.asked(f'/api/{rv.session}/rendered/{listed(rv)["site/page.html"]["key"]}?left=base&right=disk')
        self.assertEqual((status, answer['error']), (400, 'Only a Markdown file, or a file of a ReSpec spec, is shown rendered.'))

    def test_a_pr_s_spec_in_a_clone_with_no_files_checked_out_is_its_docs_and_renders_from_its_commits(self):
        base = git(self.top, 'rev-parse', 'HEAD').strip()
        write(self.top, {'spec/section/a.html': '<h2>A</h2>\n<p>Alpha beta delta.</p>\n<p>Gamma.</p>\n', 'site/page.html': '<p>Changed.</p>\n'})
        git(self.top, 'commit', '-qam', 'pr')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        clone = self.top.with_name(f'{self.top.name}-clone')
        git(self.top, 'clone', '-q', '--no-checkout', '.', str(clone))
        self.assertFalse((clone / 'spec/index.html').exists())
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(clone), base, head, 'me/spec#1', ''))
        self.assertEqual({path: file['isSpec'] for path, file in listed(rv).items()}, {'spec/section/a.html': True, 'site/page.html': False})
        # Which spec a file is of, git tells of all the folders above it at once, before the records' lock.
        review.spec_indexes.clear()
        review.indexes_above.cache_clear()
        with git_asked() as asked:
            rv.ask_git()
        self.assertLessEqual(sum('ls-tree' in args for args in asked), 4)
        with git_asked() as asked:
            rv.listing()
        self.assertEqual(asked, [])
        rv.set_scope([], docs=True)
        self.assertEqual(set(listed(rv)), {'spec/section/a.html'})
        # Each side renders from its commit's texts, the spec's index.html and include among them.
        pending = self.rendered(rv, 'left=orig&right=disk')['pending']
        self.assertEqual([item['src'] for item in pending], ['src/orig/spec/index.html?render=1', 'src/disk/spec/index.html?render=1'])
        rv.keep_renders([{'id': item['id'], 'html': self.render(rv, side)} for item, side in zip(pending, ('orig', 'disk'))])
        self.assertEqual(self.rendered(rv, 'left=orig&right=disk')['changes'], 1)

    def test_a_spec_s_files_are_met_in_the_order_it_includes_them_not_of_their_paths(self):
        index = ('<script class="remove">var respecConfig = {};</script>\n'
                 '<div data-include="section/storage.html"></div>\n<div data-include="section/algorithms.html?v=2"></div>\n')
        sections = ('algorithms', 'loose', 'storage')
        top = repo({'spec/index.html': index, **{f'spec/section/{name}.html': '<p>Old.</p>\n' for name in sections}, 'notes.md': 'n\n', 'zeta.md': 'z\n'})
        write(top, {'spec/index.html': index + '<p>More.</p>\n', **{f'spec/section/{name}.html': '<p>New.</p>\n' for name in sections},
                    'notes.md': 'n2\n', 'zeta.md': 'z2\n'})
        files = listed(reviewed(top))
        # The spec's files stand together where the tree of files has them, a folder before the files beside
        # it: its entry file, its includes in its order, then the file it does not include itself; the other
        # docs keep the tree's order.
        self.assertEqual(sorted(files, key=lambda name: files[name]['readingOrder']),
                         ['spec/index.html', 'spec/section/storage.html', 'spec/section/algorithms.html', 'spec/section/loose.html', 'notes.md', 'zeta.md'])

    def test_its_sources_are_served_as_each_text_has_them_and_on_localhost_alone_these(self):
        write(self.top, {'spec/section/a.html': '<p>Alpha.</p>\n'})
        rv = reviewed(self.top)
        source = lambda side, path, query='': self.asked(f'/api/{rv.session}/src/{side}/{path}{query}', False)
        self.assertEqual(source('orig', 'spec/section/a.html')[1], b'<h2>A</h2>\n<p>Alpha beta.</p>\n<p>Gamma.</p>\n')
        self.assertEqual(source('disk', 'spec/section/a.html')[1], b'<p>Alpha.</p>\n')
        self.assertEqual(source('disk', 'spec/section/a.html', '?rp=1')[1], b'<p data-rp="spec/section/a.html:1-1">Alpha.</p>\n')
        entry = source('orig', 'spec/index.html', '?render=1')[1].decode()
        self.assertIn('<p data-rp="spec/index.html:2-2">Intro text.</p>', entry)
        self.assertIn('document.respec', entry)
        # A file the review has not is as it is on disk, in every text; none outside the tree.
        self.assertEqual(source('orig', 'spec/example.txt')[1], b'<b>as text</b>\n')
        self.assertEqual(source('disk', '../outside')[0], 404)
        self.assertTrue(review.framed(f'/api/{rv.session}/src/disk/spec/index.html'))
        self.assertFalse(review.framed(f'/api/{rv.session}/rendered/{listed(rv)["spec/section/a.html"]["key"]}'))
        self.assertFalse(review.framed(f'/api/{rv.session}/files'))

    def test_a_spec_shows_once_the_page_rendered_it_its_changes_placed_in_this_file_or_named_in_another(self):
        write(self.top, {'spec/index.html': self.index.replace('Intro text.', 'Intro words.'),
                         'spec/section/a.html': '<h2>A</h2>\n<p>Alpha beta delta.</p>\n<p>Gamma.</p>\n<!-- a note -->\n'})
        rv = reviewed(self.top)
        key = listed(rv)['spec/section/a.html']['key']
        # The page renders each side the server has no render of, from the sources' address on the API.
        pending = self.rendered(rv)['pending']
        self.assertEqual([item['src'] for item in pending], ['src/base/spec/index.html?render=1', 'src/disk/spec/index.html?render=1'])
        rv.keep_renders([{'id': item['id'], 'html': self.render(rv, side)} for item, side in zip(pending, ('base', 'disk'))])
        diff = self.rendered(rv)
        self.assertEqual(diff['changes'], 2)
        self.assertNotIn('data-rp', diff['html'])
        by_side = {placed.get('elsewhere') or tuple(placed['right']): placed for placed in diff['lines'].values()}
        self.assertEqual(by_side[(2, 2)]['spans'], [{'leftStart': 1, 'leftEnd': 2, 'rightStart': 1, 'rightEnd': 2}])
        # The intro is index.html's, accepted there; the comment renders nowhere and is counted.
        self.assertEqual(by_side[str(self.top / 'spec/index.html')]['spans'], [])
        self.assertEqual(diff['unrenderedCount'], 1)
        self.assertIsNone(diff['unrendered'])
        # Accepted on its lines, the file's base is new: that side renders again, the other is kept.
        rv.apply(key, 'accept', by_side[(2, 2)]['spans'], scratch.expected(rv, key, 'accept'))
        self.assertEqual([item['src'] for item in self.rendered(rv)['pending']], ['src/base/spec/index.html?render=1'])
        # Its index.html shows the same spec, the intro its own to accept.
        index_key = listed(rv)['spec/index.html']['key']
        self.assertEqual(self.rendered(rv, 'left=orig&right=disk', index_key).get('pending'), None)
        diff = self.rendered(rv, 'left=orig&right=disk', index_key)
        self.assertEqual([placed['right'] for placed in diff['lines'].values() if not placed.get('elsewhere')], [[2, 2]])

    def test_a_spec_s_tags_set_anew_alone_are_all_counted_as_source_changes_that_do_not_render(self):
        # A formatter's work: whitespace put inside the blocks, which read the same.
        write(self.top, {'spec/section/a.html': '<h2>\n  A\n</h2>\n<p>Alpha beta.</p>\n<p>\n  Gamma.\n</p>\n'})
        rv = reviewed(self.top)
        pending = self.rendered(rv)['pending']
        rv.keep_renders([{'id': item['id'], 'html': self.render(rv, side)} for item, side in zip(pending, ('base', 'disk'))])
        diff = self.rendered(rv)
        self.assertEqual((diff['changes'], diff['lines'], diff['unrenderedCount']), (0, {}, 2))
        self.assertEqual([block[3] for block in diff['blocks'] if block], [True, True, True])

    def test_what_is_of_the_spec_s_other_file_has_its_lines_there_for_a_thread_on_them(self):
        write(self.top, {'spec/index.html': self.index.replace('Intro text.', 'Intro words.'),
                         'spec/section/a.html': '<h2>A</h2>\n<p>Alpha beta delta.</p>\n<p>Gamma.</p>\n'})
        rv = reviewed(self.top)
        pending = self.rendered(rv)['pending']
        rv.keep_renders([{'id': item['id'], 'html': self.render(rv, side)} for item, side in zip(pending, ('base', 'disk'))])
        index, section = str(self.top / 'spec/index.html'), str(self.top / 'spec/section/a.html')
        # Shown by a.html: the intro's change is index.html's, on its line 2 there in both texts; and so are
        # its blocks, by their lines there, their words and whether they show unchanged, where a.html has none.
        diff = self.rendered(rv)
        self.assertEqual([placed['there'] for placed in diff['lines'].values() if placed.get('elsewhere')],
                         [[{'path': index, 'left': [2, 2], 'right': [2, 2]}]])
        self.assertEqual([placed.get('there') for placed in diff['lines'].values() if not placed.get('elsewhere')], [None])
        self.assertEqual(diff['otherBlocks'], [[2, 2, 'Intro words', False, index], None, None, None, [4, 4, 'b as text b', True, index]])
        self.assertEqual([block and block[:4] for block in diff['blocks']],
                         [None, [1, 1, 'A', True], [2, 2, 'Alpha beta delta', False], [3, 3, 'Gamma', True], None])
        # Shown by index.html, a.html's are the ones there: a thread on its line 2, or on its line 3, which
        # shows unchanged, is found by them.
        diff = self.rendered(rv, 'left=orig&right=disk', listed(rv)['spec/index.html']['key'])
        self.assertEqual([placed['there'] for placed in diff['lines'].values() if placed.get('elsewhere')],
                         [[{'path': section, 'left': [2, 2], 'right': [2, 2]}]])
        self.assertEqual(diff['otherBlocks'], [None, [1, 1, 'A', True, section], [2, 2, 'Alpha beta delta', False, section],
                                               [3, 3, 'Gamma', True, section], None])

    def test_a_change_of_two_other_files_has_its_lines_in_each(self):
        index = ('<script class="remove">var respecConfig = {};</script>\n<p>Intro text.</p>\n'
                 '<div data-include="section/a.html" data-include-replace="true"></div>\n'
                 '<div data-include="section/b.html" data-include-replace="true"></div>\n')
        top = repo({'spec/index.html': index, 'spec/section/a.html': '<p>Alpha.</p>\n<p>Beta.</p>\n', 'spec/section/b.html': '<p>Gamma.</p>\n<p>Delta.</p>\n'})
        write(top, {'spec/index.html': index.replace('Intro text.', 'Intro words.'), 'spec/section/a.html': '<p>Alpha.</p>\n<p>Beta one.</p>\n<p>New.</p>\n',
                    'spec/section/b.html': '<p>Other.</p>\n<p>Gamma two.</p>\n<p>Delta.</p>\n'})
        rv = reviewed(top)
        key = listed(rv)['spec/index.html']['key']
        served = lambda side, path, query: self.asked(f'/api/{rv.session}/src/{side}/spec/{path}?{query}', False)[1].decode()
        def render(side):
            page = re.sub(r'<script class="remove"[^>]*>.*?</script>\n', '', served(side, 'index.html', 'render=1').split('<script>')[0])
            return re.sub(r'<div data-include="section/(\w)\.html\?rp=1"[^>]*></div>', lambda m: served(side, f'section/{m[1]}.html', 'rp=1'), page)
        pending = self.rendered(rv, key=key)['pending']
        rv.keep_renders([{'id': item['id'], 'html': render(side)} for item, side in zip(pending, ('base', 'disk'))])
        # Shown by index.html: a paragraph added at the end of a.html and one at the start of b.html, side by
        # side in the doc, are one change, on its lines in each of the two; it is accepted in the first.
        both = [placed for placed in self.rendered(rv, key=key)['lines'].values() if len(placed.get('there') or []) > 1]
        section = lambda name: str(top / f'spec/section/{name}.html')
        self.assertEqual([placed['there'] for placed in both], [[{'path': section('a'), 'left': None, 'right': [3, 3]},
                                                                 {'path': section('b'), 'left': None, 'right': [1, 1]}]])
        self.assertEqual(both[0]['elsewhere'], section('a'))

    def test_a_definition_list_s_terms_are_placed_each_on_its_own_lines(self):
        terms = '<dl>\n<dt>GNAP</dt>\n<dd>Grant one.</dd>\n<dt>AS</dt>\n<dd>A server.</dd>\n</dl>\n'
        write(self.top, {'spec/section/a.html': terms})
        git(self.top, 'commit', '-qam', 'terms')
        write(self.top, {'spec/section/a.html': terms.replace('Grant one', 'Grant two').replace('A server', 'A scoped server')})
        rv = reviewed(self.top)
        pending = self.rendered(rv)['pending']
        rv.keep_renders([{'id': item['id'], 'html': self.render(rv, side)} for item, side in zip(pending, ('base', 'disk'))])
        diff = self.rendered(rv)
        self.assertEqual(diff['changes'], 2)
        # Each definition its own block: accepting one takes its own line alone.
        self.assertEqual(sorted(placed['right'] for placed in diff['lines'].values() if placed['right']), [[3, 3], [5, 5]])

    def test_a_change_takes_no_line_of_a_block_added_after_it(self):
        # The line diff may put a paragraph added after another as "</p>, a blank line, <p>, its text", its
        # first line in the other paragraph's lines, whose change would take it and leave two </p> there.
        old = '<h2>A</h2>\n<p>\nAlpha beta.\nMore text.\n</p>\n\n<p class="x">\nGamma.\n</p>\n'
        new = old.replace('Alpha beta.', 'Alpha delta.').replace('\n\n<p class="x">', '\n\n<p>\nNew.\n</p>\n\n<p class="x">')
        write(self.top, {'spec/section/a.html': old})
        git(self.top, 'commit', '-qam', 'old')
        write(self.top, {'spec/section/a.html': new})
        rv = reviewed(self.top)
        key = listed(rv)['spec/section/a.html']['key']

        def diff():
            pending = self.rendered(rv).get('pending') or []
            rv.keep_renders([{'id': item['id'], 'html': self.render(rv, item['src'].split('/')[1])} for item in pending])
            return self.rendered(rv)

        by_right = {tuple(placed['right']): placed for placed in diff()['lines'].values() if placed['right']}
        self.assertEqual(by_right[(2, 5)]['spans'], [{'leftStart': 2, 'leftEnd': 3, 'rightStart': 2, 'rightEnd': 3}])
        rv.apply(key, 'accept', by_right[(2, 5)]['spans'], scratch.expected(rv, key, 'accept'))
        self.assertEqual(rv.opened(key)['texts']['base']['text'], old.replace('Alpha beta.', 'Alpha delta.'))
        # The added paragraph's change takes the rest, its blank line with it.
        rv.apply(key, 'accept', next(iter(diff()['lines'].values()))['spans'], scratch.expected(rv, key, 'accept'))
        self.assertIsNone(listed(rv)['spec/section/a.html']['pending'])

    def test_a_spec_renders_anew_each_day_as_respec_dates_it_so(self):
        write(self.top, {'spec/section/a.html': '<p>Alpha.</p>\n'})
        rv = reviewed(self.top)
        index = str(self.top / 'spec/index.html')
        today = rv.spec_sources(index, 'disk')
        self.assertEqual(rv.spec_sources(index, 'disk'), today)
        with mock.patch.object(review.time, 'strftime', return_value='2001-01-01'):
            self.assertNotEqual(rv.spec_sources(index, 'disk'), today)

    def test_a_spec_whose_blocks_have_no_marks_shows_without_its_lines(self):
        write(self.top, {'spec/section/a.html': '<p>Alpha.</p>\n'})
        rv = reviewed(self.top)
        pending = self.rendered(rv)['pending']
        rv.keep_renders([{'id': item['id'], 'html': html} for item, html in zip(pending, ('<p>Alpha beta.</p>', '<p>Alpha.</p>'))])
        diff = self.rendered(rv)
        self.assertEqual((diff['changes'], diff['lines'], diff['blocks']), (1, None, None))


class QuotedRendered(unittest.TestCase):
    """The lines a thread quotes that read otherwise now, as a rendered doc shows them: before, diff and after,
    for the thread's fold on the page."""

    def quoted(self, rv, name, was, lines, /, **said):
        """What the page's POST for the lines (first, last) of a file, a thread quoting was, answers: (status,
        JSON), of the text on disk but where said says otherwise."""
        key = listed(rv)[name]['key']
        body = json.dumps({'side': 'disk', 'sha': rv.opened(key)['texts']['disk']['sha'], 'first': lines[0], 'last': lines[1],
                           'was': was, 'isInPlace': False, **said}).encode()
        answer = io.BytesIO()
        h = mock.Mock(path=f'/api/{rv.session}/quoted/{key}', command='POST', headers={'Content-Length': str(len(body))},
                      rfile=io.BytesIO(body), wfile=answer, server=mock.Mock(locks={}))
        review.respond(h, 'POST')
        return h.send_response.call_args.args[0], json.loads(answer.getvalue())

    def words(self, page):
        return ' '.join(re.sub(r'<[^>]*>', ' ', page).split())

    def reviewed_doc(self, text):
        top = repo({'a.md': '# Notes\n'})
        write(top, {'a.md': text})
        return reviewed(top)

    def test_the_lines_show_as_they_were_as_they_are_and_diffed_each_rendered(self):
        rv = self.reviewed_doc('# Notes\n\nAlpha *beta* gamma, the one paragraph.\n\nLast.\n')
        status, made = self.quoted(rv, 'a.md', 'Alpha *beta* delta, the one paragraph.', (3, 3))
        self.assertEqual((status, set(made)), (200, {'before', 'diff', 'after'}))
        self.assertEqual((self.words(made['before']), self.words(made['after'])),
                         ('Alpha beta delta, the one paragraph.', 'Alpha beta gamma, the one paragraph.'))
        self.assertIn('<em>beta</em>', made['before'])
        # Nothing is marked in either; the diff has both, marked.
        for name in ('before', 'after'):
            self.assertNotRegex(made[name], r'<(?:ins|del)\b')
        self.assertRegex(made['diff'], r'<del\b[^>]*>delta')
        self.assertRegex(made['diff'], r'<ins\b[^>]*>gamma')

    def test_a_quote_is_put_back_where_it_was_by_the_lines_around_it_or_by_its_words(self):
        # A line within a paragraph: the doc shows it in its paragraph.
        rv = self.reviewed_doc('Over it.\nNothing alike now.\nUnder it.\n')
        was = 'Quoted long ago here.'
        self.assertEqual(self.words(self.quoted(rv, 'a.md', was, (2, 2), isInPlace=True)[1]['before']), f'Over it. {was} Under it.')
        rv = self.reviewed_doc('Over it.\nQuoted not so long ago here.\nUnder it.\n')
        self.assertEqual(self.words(self.quoted(rv, 'a.md', was, (2, 2))[1]['before']), f'Over it. {was} Under it.')

    def test_a_quote_that_is_gone_stands_apart_from_what_is_there_now(self):
        rv = self.reviewed_doc('Over it.\nNothing alike now.\nUnder it.\n')
        made = self.quoted(rv, 'a.md', '  - an item of a list, *gone*', (2, 2))[1]
        # No sentence of the two mixed; and its indent makes no code of it.
        self.assertEqual((self.words(made['before']), self.words(made['after'])), ('an item of a list, gone', 'Over it. Nothing alike now. Under it.'))
        self.assertIn('<li>', made['before'])
        self.assertNotIn('<pre', made['before'])

    def test_a_quote_that_was_deleted_has_nothing_after_whatever_stands_at_its_number(self):
        rv = self.reviewed_doc('Over it.\n\nA note like the one quoted here.\n')
        made = self.quoted(rv, 'a.md', 'A note like the one before it.', (3, 3), isGone=True)[1]
        self.assertEqual((self.words(made['before']), made['after']), ('A note like the one before it.', ''))
        self.assertIn('A note like the one before it.', self.words(made['diff']))
        self.assertNotIn('quoted here', self.words(made['diff']))

    def test_of_a_long_list_item_the_part_quoted_shows_alone(self):
        rv = self.reviewed_doc('1. First step.\n\n2. The step itself.\n\n   A note in it, reworded a little.\n\n   More of the step.\n')
        made = self.quoted(rv, 'a.md', '   A note in it, worded a little.', (5, 5))[1]
        self.assertEqual((self.words(made['before']), self.words(made['after'])), ('A note in it, worded a little.', 'A note in it, reworded a little.'))
        # The item's parts all quoted, it shows whole, as an item.
        made = self.quoted(rv, 'a.md', '2. The step itself.\n\n   A note in it, worded a little.\n\n   More of the step.', (3, 7))[1]
        self.assertIn('<li', made['before'])
        self.assertIn('More of the step.', self.words(made['before']))

    def test_lines_that_render_alike_or_that_are_blank_now_say_so(self):
        rv = self.reviewed_doc('One line of it\nand another.\n\n\n\nLast.\n')
        self.assertEqual(self.quoted(rv, 'a.md', 'One line of it and\nanother.', (1, 2)), (200, {}))
        made = self.quoted(rv, 'a.md', 'What was there once.', (4, 4))[1]
        self.assertEqual((self.words(made['before']), self.words(made['after'])), ('What was there once.', ''))

    def test_what_cannot_be_told_is_refused(self):
        rv = self.reviewed_doc('Alpha.\n')
        self.assertEqual(self.quoted(rv, 'a.md', 'Beta.', (1, 1), sha='0' * 40)[0], 409)
        for said in ({'side': 'nowhere'}, {'first': 0}, {'first': 3}, {'was': None}, {'last': '1'}):
            with self.subTest(said):
                self.assertEqual(self.quoted(rv, 'a.md', 'Beta.', (1, 1), **said)[0], 400)
        top = repo({'a.py': 'x\n'})
        write(top, {'a.py': 'y\n'})
        self.assertEqual(self.quoted(reviewed(top), 'a.py', 'x', (1, 1))[0], 400)

    def spec(self, section):
        """The spec's review with its section's text now, and what answers for it as the page renders it."""
        spec = RenderedSpec()
        spec.setUp()
        write(spec.top, {'spec/section/a.html': section})
        rv = reviewed(spec.top)

        def asked(was, lines, **said):
            pending = self.quoted(rv, 'spec/section/a.html', was, lines, **said)[1]['pending']
            # Each rendered from the text its src names: the one as it was from the texts kept for the quote.
            names = [re.match(r'src/([^/]+)/spec/index\.html\?render=1$', item['src'])[1] for item in pending]
            rv.keep_renders([{'id': item['id'], 'html': spec.render(rv, name)} for item, name in zip(pending, names)])
            return names, self.quoted(rv, 'spec/section/a.html', was, lines, **said)[1]
        return rv, asked

    def test_a_spec_s_lines_show_as_the_spec_renders_them(self):
        rv, asked = self.spec('<h2>A</h2>\n<p>Alpha <b>beta</b> delta.</p>\n<p>Gamma.</p>\n')
        names, made = asked('<p>Alpha <b>beta</b> gamma.</p>', (2, 2))
        self.assertRegex(names[0], r'^was-[0-9a-f]{40}$')
        self.assertEqual(names[1:], ['disk'])
        self.assertEqual((self.words(made['before']), self.words(made['after'])), ('Alpha beta gamma.', 'Alpha beta delta.'))
        self.assertIn('<b>beta</b>', made['before'])
        # None of the marks that place the blocks in their files is left.
        self.assertNotIn('data-rp', ''.join(made.values()))

    def test_a_spec_s_line_that_is_gone_stands_apart(self):
        rv, asked = self.spec('<h2>A</h2>\n<p>Alpha is\nthe first letter\nof them.</p>\n')
        _, made = asked('  fails before a grant <b>is</b> requested', (3, 3))
        self.assertEqual((self.words(made['before']), self.words(made['after'])),
                         ('fails before a grant is requested', 'Alpha is the first letter of them.'))
        self.assertNotIn('data-quoted', ''.join(made.values()))

    def test_the_renders_of_quotes_push_none_of_the_doc_s_own_out(self):
        rv, asked = self.spec('<h2>A</h2>\n<p>Alpha beta delta.</p>\n<p>Gamma.</p>\n')
        spec = RenderedSpec()
        docs = [item['id'] for item in spec.rendered(rv)['pending']]
        rv.keep_renders([{'id': name, 'html': '<p>x</p>'} for name in docs])
        folder = rv.folder / 'rendered'
        for number in range(review.kept_renders + 3):
            name = rv.keep_quoted('sources', '/a.html', 'disk', f'text {number}')
            rv.keep_renders([{'id': name, 'html': '<p>y</p>'}])
        self.assertTrue(all((folder / f'{name}.html').exists() for name in docs))
        # Of the quotes', the newest few are kept, each with its text.
        self.assertEqual(len(list(folder.glob('*.json'))), review.kept_renders)
        self.assertEqual(len(list(folder.glob('*.html'))), review.kept_renders + len(docs))


if __name__ == '__main__':
    unittest.main()
