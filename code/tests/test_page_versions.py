"""The review page in a browser: the way among a review's versions, one button in the doc page's bar and in the header
of a patch's: a PR's whole change, what it changed since its last review and since an older push, each a page of its own
that Back leaves and a link names; what "behind" brought, offered once it did; and a session's rounds. With one version
alone there is no button. A line removed since an older push is linked, and told of, by the base's line it is.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. GitHub is a stand-in, or a dead address where the page asks nothing of it.
"""
import http.server, json, os, pathlib, tempfile, threading, time, unittest
from unittest import mock

import scratch
import test_page_since_comment
from scratch import git, review, write
from test_page_held import chrome, node

# What the steps read: the button, its menu, and a click on one of its lines.
reading = r"""
const button = `document.getElementById('versionButton')`;
const shown = `(${button}.offsetWidth ? ${button}.textContent : '')`;
const menu = `[...document.querySelectorAll('.menu > *')].map(node => node.tagName === 'HR' ? '—' : node.classList.contains('heading') ? node.textContent
  : [node.querySelector('.label').textContent, ...[...node.querySelectorAll('.hint, .note')].map(said => said.textContent), ...(node.disabled ? ['off'] : [])])`;
const opened = async () => {
  await evaluate(`(${button}.click(), true)`);
  return until(`document.querySelector('.menu') && ${menu}`, 'the menu');
};
const choose = async (words, label) => {
  await opened();
  await evaluate(`([...document.querySelectorAll('.menu button')].find(line => line.textContent.includes(${JSON.stringify(words)})).click(), true)`);
  await until(`${shown} === ${JSON.stringify(label)}`, label);
};
const at = `location.pathname.split('/').at(-2) + location.search`;
const docText = `document.querySelector('#renderedDoc').contentDocument?.querySelector('main')`;
const marked = `[...${docText}.querySelectorAll('ins, del')].map(node => node.textContent.trim()).filter(Boolean)`;
"""

doc_steps = reading + r"""
steps.first = await until(shown, 'the button');
steps.follows = await evaluate(`${button}.previousElementSibling.id`);
steps.menu = await opened();
await evaluate(`(${button}.click(), true)`);
await choose("@rick's review", "Since @rick's review ▾");
steps.review = await evaluate(at);
steps.reviewMarks = await until(`${docText} && ${marked}.length && ${marked}`, 'the doc since the review');
steps.isChosen = await evaluate(`${button}.classList.contains('chosen')`);
await evaluate(`(history.back(), true)`);
await until(`${shown} === 'Whole PR ▾'`, 'the whole PR, by Back');
steps.back = await evaluate(at);
// By a link to it, though the page is of another version now.
await send('Page.navigate', { url: pageUrl.replace(/\/$/, '-since/?v=' + steps.menu.id) });
"""

link_steps = r"""
await until(`${shown} === 'Since the Nov 20 push ▾'`, 'the version a link names');
steps.linked = await until(`${docText} && ${marked}.length && ${marked}`, 'the doc since that push');
await choose('Whole PR', 'Whole PR ▾');
steps.whole = await evaluate(at);
"""

behind_steps = reading + r"""
steps.first = await until(shown, 'the button');
await until(`document.querySelector('#prLink .state.again')`, 'behind');
await evaluate(`(document.querySelector('#prLink .state.again').click(), true)`);
steps.toast = await until(`document.getElementById('toast').textContent.startsWith('Now at') && document.getElementById('toast').textContent`, 'what the review is of now');
await until(`!document.querySelector('#prLink .state.again')`, 'behind no more');
steps.stays = await evaluate(at);
await evaluate(`(document.querySelector('#toast button').click(), true)`);
steps.since = await until(`${shown}.startsWith('Since') && ${shown}`, 'what changed since');
steps.marks = await until(`${docText} && ${marked}.length && ${marked}`, 'the doc since the push it was of');
"""

patch_steps = reading + r"""
steps.first = await until(shown, 'the button');
steps.follows = await evaluate(`${button}.previousElementSibling.id`);
await choose('Nov 20', 'Since the Nov 20 push ▾');
await until(`document.querySelectorAll('#editor .changeBar').length === 2`, 'the two changes since');
// Reviewed on: against the push itself, not what was accepted of it.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'true' && document.querySelectorAll('#editor .changeBar').length === 2`, 'the same with Reviewed on');
await sleep(500);
// Where each change's own button goes on GitHub.
steps.changes = [];
for (const n of [0, 1]) {
  const bar = `document.querySelectorAll('#editor .changeBar')[${n}]`;
  await evaluate(`(window.did = [], window.open = url => did.push(url), [...${bar}.querySelectorAll('button, a')].find(node => node.textContent.startsWith('GitHub')).click(), true)`);
  steps.changes.push(await evaluate(`did.map(url => url.split('#')[1].replace(/^diff-[0-9a-f]+/, ''))`));
}
"""

alone_steps = reading + r"""
await until(`document.querySelector('#editor .changeBar')`, 'the change');
steps.isHidden = await evaluate(`${button}.hidden`);
"""

round_steps = reading + r"""
steps.first = await until(shown, 'the button');
steps.isInBar = await evaluate(`Boolean(${button}.closest('#fileBar'))`);
steps.menu = await opened();
await evaluate(`(${button}.click(), true)`);
await evaluate(`(document.getElementById('moreButton').click(), true)`);
steps.more = await until(`document.querySelector('.menu') && [...document.querySelectorAll('.menu .label')].map(label => label.textContent)`, 'the ⋯ menu');
await evaluate(`(document.getElementById('moreButton').click(), true)`);
await choose('Say two', steps.menu.round);
steps.marks = await until(`${docText} && ${marked}.length && ${marked}`, 'the round');
"""


class GitHub(http.server.BaseHTTPRequestHandler):
    """GitHub, for a PR nobody commented on: told, the PR and what was pushed to its branch, as its API gives them."""
    told = {}

    def do_GET(self):
        path = self.path.split('?')[0]
        body = json.dumps(self.told.get(path, [])).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class Versions(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        # Under the scratch home's ~/.claude, whose files are the work's to the server.
        within = scratch.home / '.claude/skills'
        within.mkdir(parents=True, exist_ok=True)
        self.top = pathlib.Path(tempfile.mkdtemp(dir=within, prefix='versions-'))
        git(self.top, 'init', '-q', '-b', 'main')
        git(self.top, 'config', 'user.email', 'test@example.com')
        git(self.top, 'config', 'user.name', 'test')
        signed_out = mock.patch.dict(os.environ, {'REDPEN_GITHUB_API': 'http://127.0.0.1:9', 'GITHUB_TOKEN': ''})
        signed_out.start()
        self.addCleanup(signed_out.stop)

    def committed(self, files, subject='A push', on=None):
        """A commit of the files, on another of the PR's or on the branch it is for, which stays checked out."""
        git(self.top, 'checkout', '-q', '--detach', on or 'main')
        write(self.top, files)
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', subject)
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', 'main')
        return head

    def based(self, files):
        """The PR's base: the files, on the branch it is for."""
        write(self.top, files)
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'base')

    def pr(self, head, pushes, reviews=(), now=None):
        """The PR's review of head, with what GitHub said of it: the pushes to its branch [(commit, day)], the newest
        first, its reviews [(whose, the commit, day)], and its head now."""
        name = review.KINDS['revisions'].revisions_review(str(self.top), git(self.top, 'rev-parse', 'main').strip(), head, 'me/docs#7', scratch.session())
        day = lambda said, hour=12: time.strftime(f'%Y-%m-%dT{hour}:00:00Z', time.strptime(f'{time.gmtime().tm_year} {said}', '%Y %b %d'))
        pr = {'title': 'Say more', 'state': 'open', 'author': 'ana', 'head': now or head, 'base': 'main', 'branch': 'more', 'repo': 'me/docs',
              'opened': day(pushes[-1][1], 13) if pushes else None}
        said = [{'id': n, 'state': 'COMMENTED', 'body': 'Read.', 'user': {'login': who, 'type': 'User'}, 'commit_id': commit, 'submitted_at': day(when)}
                for n, (who, commit, when) in enumerate(reviews, 1)]
        data = {'pr': pr, 'review': [], 'issue': [], 'reviews': said, 'pushes': [{'commit': commit, 'time': day(when)} for commit, when in pushes], 'pushedTo': now or head}
        # Asked just now, after the review was made: the page asks nothing of it.
        write(review.Review(name).folder, {'github.json': json.dumps({'data': data, 'checked': time.time(), 'fetched': time.time() + 60})})
        return name

    def stepped(self, session, steps):
        return test_page_since_comment.ChangedSinceYourComment.stepped(self, session, steps)

    def test_a_prs_versions_are_chosen_in_the_doc_pages_bar_and_each_is_a_page_of_its_own(self):
        self.based({'a.md': '# Doc\n\nOne.\n\nTwo.\n\nThree.\n'})
        first = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo.\n\nThree.\n'}, 'First version')
        second = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo, second.\n\nThree.\n'}, 'Address review comments', on=first)
        third = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo, second.\n\nThree, third.\n'}, 'Say three', on=second)
        git(self.top, 'commit', '-q', '--allow-empty', '-m', 'main goes on')
        last = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo, second.\n\nThree, third.\n'}, 'Say three')
        name = self.pr(last, [(last, 'Dec 18'), (third, 'Dec 14'), (second, 'Dec 3'), (first, 'Nov 20')], [('rick', second, 'Dec 4')])
        seen = self.stepped(name, doc_steps.replace('steps.menu.id', json.dumps(first)) + link_steps)
        self.assertEqual((seen['first'], seen['follows']), ('Whole PR ▾', 'prLink'))
        # The last push alone rebased the one before it; the push the review was of is listed as the review.
        self.assertEqual(seen['menu'], [['Whole PR', 'base → now'], ["Since @rick's review", 'Dec 4'], '—', 'Since an older push',
                                        ['Dec 14 · Say three', 'only rebased since', 'off'], ['Nov 20 · First version']])
        self.assertEqual((seen['review'], seen['reviewMarks'], seen['isChosen']), (f'{name}-since?v=review', [', third'], True))
        self.assertEqual(seen['back'], name)
        self.assertEqual(seen['linked'], [', second', ', third'])
        self.assertEqual(seen['whole'], name)

    def test_behind_offers_what_the_pr_changed_since_the_version_the_review_was_of(self):
        self.based({'a.md': '# Doc\n\nOne.\n\nTwo.\n'})
        first = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo.\n'}, 'First version')
        last = self.committed({'a.md': '# Doc\n\nOne, first.\n\nTwo, second.\n'}, 'Say two', on=first)
        git(self.top, 'update-ref', 'refs/pull/7/head', last)
        hub = scratch.home / f'{self.top.name}-hub'
        git(self.top, 'clone', '-q', '--mirror', str(self.top), str(hub))
        git(self.top, 'config', f'url.{hub}.insteadOf', 'https://github.com/me/docs.git')
        name = self.pr(first, [(last, 'Dec 18'), (first, 'Nov 20')], now=last)
        year = time.gmtime().tm_year
        told = {'/repos/me/docs/pulls/7': {'title': 'Say more', 'state': 'open', 'user': {'login': 'ana'}, 'created_at': f'{year}-11-20T13:00:00Z', 'base': {'ref': 'main'},
                                           'head': {'sha': last, 'ref': 'more', 'repo': {'full_name': 'me/docs'}}},
                '/repos/me/docs/activity': [{'activity_type': 'push', 'after': last, 'timestamp': f'{year}-12-18T12:00:00Z'},
                                            {'activity_type': 'branch_creation', 'after': first, 'timestamp': f'{year}-11-20T12:00:00Z'}]}
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), type('Told', (GitHub,), {'told': told}))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with mock.patch.dict(os.environ, {'REDPEN_GITHUB_API': f'http://127.0.0.1:{server.server_port}'}):
            seen = self.stepped(name, behind_steps.replace("await until(shown, 'the button')", "''"))
        self.assertEqual(seen['toast'], 'Now at the Dec 18 push. What you accepted stays.Show what changed')
        self.assertEqual((seen['stays'], seen['since'], seen['marks']), (name, 'Since the Nov 20 push ▾', [', second']))

    def test_a_line_gone_since_an_older_push_goes_to_the_bases_line_on_github(self):
        lines = [f'l{n}' for n in range(1, 41)]
        text = lambda edited: ''.join(f'{line}\n' for line in edited)
        self.based({'a.py': text(lines)})
        added = ['one', 'two', 'three']
        first = self.committed({'a.py': text([*added, *lines[:20], 'own', *lines[20:]])}, 'First version')
        # Gone since: the base's line 10, the push's line 13; and the push's own line, which the base never had.
        last = self.committed({'a.py': text([*added, *lines[:9], *lines[10:]])}, 'Take two lines away', on=first)
        name = self.pr(last, [(last, 'Dec 18'), (first, 'Nov 20')])
        seen = self.stepped(name, patch_steps)
        self.assertEqual((seen['first'], seen['follows']), ('Whole PR ▾', 'title'))
        # The base's line by its own number; the push's own by the head's line it stood after.
        self.assertEqual(seen['changes'], [['L10'], ['R22']])

    def test_a_pr_with_one_version_has_no_button(self):
        self.based({'a.py': 'one\n'})
        last = self.committed({'a.py': 'two\n'})
        self.assertEqual(self.stepped(self.pr(last, [(last, 'Dec 18')]), alone_steps), {'isHidden': True})

    def test_a_sessions_rounds_are_in_the_doc_pages_bar(self):
        self.based({'a.md': '# Doc\n\nOne.\n\nTwo.\n\nThree.\n'})
        who = scratch.session()

        def edit(text):
            scratch.hook('pre', who, self.top, 'Edit', {'file_path': str(self.top / 'a.md')})
            write(self.top, {'a.md': text})
            scratch.hook('post', who, self.top, 'Edit', {'file_path': str(self.top / 'a.md')})
        edit('# Doc\n\nOne.\n\nTwo, second.\n\nThree.\n')
        rv = review.Review(who)
        rv.checkpoint()
        git(self.top, 'commit', '-qam', 'Say two')
        commit = rv.checkpoint()['commit']
        edit('# Doc\n\nOne.\n\nTwo, second.\n\nThree, third.\n')
        seen = self.stepped(who, round_steps.replace('steps.menu.round', json.dumps(f'Round {commit} ▾')))
        self.assertEqual((seen['first'], seen['isInBar']), ('Current round ▾', True))
        self.assertEqual(seen['menu'], [['Current round', 'what no commit took yet'], '—', [f'{commit} Say two', '1 file']])
        self.assertFalse([label for label in seen['more'] if 'ound' in label])
        self.assertEqual(seen['marks'], [', second'])


if __name__ == '__main__':
    unittest.main()
