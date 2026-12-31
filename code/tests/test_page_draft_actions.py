"""The review page in a browser: what each draft for a forge offers, by its kind (a comment on lines, a reply in a
thread), its state (Claude's to accept, yours to post, pending on the forge), its place (its box at its lines, its row in
the Comments drawer) and the forge (a PR's GitHub, a CL's Gerrit), and what leaves them all, with the server's sign-in to
the forge and without. Every draft not on the forge yet is copied and its place there opened by one click, Claude's too,
which the click accepts, as its label says: copied, it is yours; where the copying failed, it is Claude's still.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. Neither forge is asked: what it said is in the record, and each API is a dead address.
"""
import hashlib, json, os, time, unittest
from unittest import mock

import scratch
import test_page_since_comment
from scratch import git, listed, repo, review, write
from test_page_held import chrome, node

# What each draft offers, by the first word of its text, then what the copying does.
steps = r"""
const words = ['NEWACCEPT', 'NEWPOST', 'NEWPENDING', 'REPLYACCEPT', 'REPLYPOST', 'REPLYPENDING'];
const labels = `(nodes => [...nodes].map(node => node.textContent))`;
const offered = `Object.fromEntries(${JSON.stringify(words)}.map(word => {
  const card = [...document.querySelectorAll('#editor .view-zones .draftCard')].find(node => node.textContent.includes(word));
  const line = card?.closest('.readyFold')?.querySelector(':scope > summary');
  const row = [...document.querySelectorAll('#commentList li')].find(node => node.querySelector('.note')?.textContent.startsWith(word));
  return [word, { turn: card?.querySelector('.turn').textContent, line: line ? ${labels}(line.querySelectorAll('button')) : null,
    card: ${labels}(card?.querySelectorAll('.foot button, .foot a') || []), row: ${labels}(row?.querySelectorAll('.rowEnds > *') || []) }];
}))`;
await until(`${JSON.stringify(words)}.every(word => [...document.querySelectorAll('#editor .view-zones .draftCard')].some(node => node.textContent.includes(word)))`, 'the drafts drawn');
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`document.querySelectorAll('#commentList li .note').length >= 9`, 'the Comments drawer');
steps.offered = await evaluate(offered);
// What is to do, as the header says it, and by what it is, as it says on hover.
const tally = `[document.querySelector('#todoButton .threadCount').textContent, document.getElementById('todoButton').title.split('. Lists')[0]]`;
steps.tally = await evaluate(tally);
await evaluate(`(document.getElementById('overviewButton').click(), true)`);
steps.review = await until(`document.querySelector('.reviewFoot') && ${labels}(document.querySelectorAll('.reviewFoot button'))`, 'the Review drawer');
steps.left = await evaluate(`${labels}(document.querySelectorAll('.reviewFoot p'))`);
await evaluate(`(document.getElementById('threadsButton').click(), true)`);

// The clipboard and the way out, the test's.
await evaluate(`(() => {
  window.did = [];
  window.isRefused = true;
  navigator.clipboard.writeText = async text => {
    if (isRefused) {
      throw new Error('no clipboard');
    }
    did.push(['copied', text]);
  };
  document.execCommand = () => false;
  window.open = url => did.push(['opened', url]);
  return true;
})()`);
const session = pageUrl.match(/\/s\/([^/]+)\//)[1];
const copyIn = (where, word) => evaluate(`(() => {
  const at = [...document.querySelectorAll(${JSON.stringify(where)})].find(node => node.textContent.includes(${JSON.stringify(word)}));
  const button = [...at.querySelectorAll('button')].find(button => /copy/i.test(button.textContent));
  if (!button) {
    throw new Error('nothing copies ${word}');
  }
  did.length = 0;
  button.click();
  // A second click while the first is under way does nothing more.
  button.click();
})()`);
const told = async word => ({
  did: await evaluate('did'), toast: await evaluate(`document.getElementById('toast').textContent`),
  draft: await evaluate(`fetch('../../api/${session}/files').then(r => r.json()).then(listing => {
    const { draftedBy, accepted } = listing.threads.map(thread => thread.entries[0]).find(entry => entry.text.startsWith('${word}'));
    return { draftedBy: draftedBy || null, isAccepted: Boolean(accepted) };
  })`),
});
const cards = '#editor .view-zones .draftCard';
const isYours = word => `(${offered}).${word}.turn === 'To post' && (${offered}).${word}.row.some(label => label === 'Copy & open ↗')`;
await copyIn(cards, 'NEWACCEPT');
await until(`document.getElementById('toast').textContent.startsWith('Copying failed')`, 'the copying failed');
await sleep(500);
steps.refused = await told('NEWACCEPT');
await evaluate(`(window.isRefused = false, true)`);
await copyIn(cards, 'NEWACCEPT');
await until(isYours('NEWACCEPT'), 'the comment copied from its box');
steps.comment = await told('NEWACCEPT');
await copyIn('#commentList li.reply', 'REPLYACCEPT');
await until(isYours('REPLYACCEPT'), 'the reply copied from its row');
steps.reply = await told('REPLYACCEPT');
await copyIn('#editor .view-zones .readyFold > summary', 'NEWPOST');
await until(`did.length === 2`, 'yours copied from its line');
steps.yours = await told('NEWPOST');

// The accepts taken back, each from its box, which its line opens; a reply that resolved its thread, reopened first.
const cardOf = word => `[...document.querySelectorAll('${cards}')].find(node => node.textContent.includes('${word}'))`;
const pressIn = (word, label) => evaluate(`(() => [...${cardOf(word)}.querySelectorAll('.foot button')].find(button => button.textContent === '${label}').click())()`);
const now = `(() => ({ offered: ${offered}, tally: ${tally} }))()`;
steps.accepted = await evaluate(now);
for (const word of ['NEWACCEPT', 'REPLYACCEPT']) {
  await evaluate(`(${cardOf(word)}.closest('.readyFold').querySelector(':scope > summary').click(), true)`);
  await until(`${cardOf(word)}.closest('.readyFold').open`, 'the line opened');
  if ((await evaluate(offered))[word].card.includes('Reopen')) {
    await pressIn(word, 'Reopen');
    await until(`(${offered}).${word}.card.includes('Unaccept')`, 'the thread reopened');
  }
  await pressIn(word, 'Unaccept');
  await until(`(${offered}).${word}.turn === 'To accept'`, 'the accept taken back');
}
steps.back = { ...await evaluate(now), comment: (await told('NEWACCEPT')).draft, reply: (await told('REPLYACCEPT')).draft };
// Accepted again, it is one line again, though it was opened to be put back.
await pressIn('NEWACCEPT', 'Accept');
await until(`(${offered}).NEWACCEPT.turn === 'To post'`, 'accepted again');
steps.isFoldedAgain = await evaluate(`!${cardOf('NEWACCEPT')}.closest('.readyFold').open`);
"""

# A folder's draft, in the list of files: what its card says it is, and its first button, as each click leaves it.
folder_steps = r"""
const card = `document.querySelector('#list .draftCard')`;
const seen = `[${card}.querySelector('.turn').textContent, ${card}.querySelector('.foot button').textContent]`;
const pressFirst = () => evaluate(`(${card}.querySelector('.foot button').click(), true)`);
await until(card, 'the folder with its draft');
steps.made = await evaluate(seen);
await pressFirst();
await until(`document.querySelector('#todoButton .threadCount').textContent === '1 to post'`, 'the draft accepted');
await sleep(500);
steps.accepted = await evaluate(seen);
await pressFirst();
await until(`document.querySelector('#todoButton .threadCount').textContent === '1 to accept'`, 'the accept taken back');
await sleep(500);
steps.back = await evaluate(seen);
"""

# The header's two counts, of what is to do and of all: what each lists, and what › goes to, from the one to the next.
count_steps = r"""
const words = ['NEWACCEPT', 'NEWPOST', 'NEWPENDING', 'REPLYACCEPT', 'REPLYPOST', 'REPLYPENDING'];
const wordIn = `(text => ${JSON.stringify(words)}.find(word => text.includes(word)))`;
const seen = `(() => {
  const shown = id => { const made = document.getElementById(id); return made.hidden ? null : [...made.children].find(node => getComputedStyle(node).visibility === 'visible').textContent; };
  const list = document.getElementById('comments');
  return { todo: shown('todoButton'), all: shown('threadsButton'), chosen: [...document.querySelectorAll('#threadStepper .chosen')].map(node => node.id),
    title: list.hidden ? null : document.getElementById('commentsTitle').textContent,
    rows: list.hidden ? null : [...document.querySelectorAll('#commentList li:not(.reply)')].map(row => ${wordIn}((row.nextElementSibling?.matches('.reply') ? row.nextElementSibling : row).textContent) ?? 'none') };
})()`;
const pressed = async id => (await evaluate(`(document.getElementById('${id}').click(), true)`), await sleep(600), evaluate(seen));
// The box in sight after a step, by its draft, with its own place among those stepped through.
const at = `(() => {
  const box = document.querySelector('#editor .view-zones .thread.current');
  return box && [${wordIn}(box.textContent), box.parentElement.querySelector('.stepPlace')?.textContent ?? null, ${seen}[document.querySelector('#threadStepper .chosen')?.id === 'todoButton' ? 'todo' : 'all']];
})()`;
const stepped = async (id, times) => {
  const went = [];
  for (let step = 0; step < times; step++) {
    await evaluate(`(document.getElementById('${id}').click(), true)`);
    await sleep(700);
    went.push(await evaluate(at));
  }
  return went;
};
await until(`${JSON.stringify(words)}.every(word => [...document.querySelectorAll('#editor .view-zones .draftCard')].some(node => node.textContent.includes(word)))`, 'the drafts drawn');
steps.first = await evaluate(seen);
steps.todoSteps = await stepped('nextThread', 5);
steps.todoListed = await pressed('todoButton');
steps.todoPutAway = await pressed('todoButton');
steps.allListed = await pressed('threadsButton');
steps.allSteps = await stepped('nextThread', 6);
// On one that is not to do, then what is to do alone: › goes on from it.
await evaluate(`([...document.querySelectorAll('#commentList li')].find(row => row.textContent.includes('NEWPENDING')).click(), true)`);
await sleep(700);
steps.pending = await evaluate(at);
steps.todoAgain = await pressed('todoButton');
steps.pendingApart = await evaluate(at);
steps.onward = await stepped('nextThread', 1);
await evaluate(`([...document.querySelectorAll('#commentList li')].find(row => row.textContent.includes('NEWPOST')).click(), true)`);
await sleep(700);
steps.backward = await stepped('previousThread', 2);
// A way in from the Review drawer: the first to post.
await evaluate(`(document.getElementById('overviewButton').click(), true)`);
await until(`document.querySelectorAll('.reviewFoot .going a').length === 2`, 'the steps left');
await evaluate(`(document.querySelectorAll('.reviewFoot .going a')[1].click(), true)`);
await sleep(700);
steps.toPost = await evaluate(at);
// Each to do deleted: with none left, all are listed.
await pressed('todoButton');
for (let left = 4; left; left--) {
  await evaluate(`([...document.querySelectorAll('#commentList .rowEnds button')].find(button => button.textContent === '✕').click(), true)`);
  await until(`${left > 1 ? `document.getElementById('todoButton').title.split('. ').some(said => (said.match(/\\d+(?= to)/g) || []).reduce((sum, count) => sum + Number(count), 0) === ${left - 1})` : `document.getElementById('todoButton').hidden`}`, 'the draft deleted');
}
await sleep(500);
steps.none = await evaluate(seen);
steps.nonePutAway = await pressed('threadsButton');
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class DraftActions(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        lines = [f'line {n}' for n in range(1, 61)]
        self.top = repo({'a.py': 'old\n'})
        self.base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', '-b', 'change')
        write(self.top, {'a.py': '\n'.join(lines) + '\n'})
        git(self.top, 'commit', '-qam', 'Add things')
        self.head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', self.base)

    def seen(self, rv, env, threads, taken=steps, **reply):
        """What the steps taken saw on the review's page, served with env: six drafts, a comment on lines and a reply in
        one of threads in each state; reply, what else Claude's reply says."""
        source, key = rv.source, listed(rv)['a.py']['key']
        source.add_drafts({'comments': [{'path': 'a.py', 'start': 10, 'end': 11, 'text': 'NEWACCEPT it'}, {'thread': threads[0], 'text': 'REPLYACCEPT it', **reply}]})
        for start, word in ((20, 'NEWPOST'), (30, 'NEWPENDING')):
            rv.comment({'key': key, 'side': 'disk', 'start': start, 'end': start, 'quote': f'line {start}', 'text': f'{word} it'})
        for thread, word in zip(threads[1:], ('REPLYPOST', 'REPLYPENDING')):
            rv.comment({'key': key, 'side': 'disk', 'start': 1, 'end': 1, 'text': f'{word} it', 'thread': thread})
        drafts = source.drafts()
        for draft in drafts['comments']:
            if 'PENDING' in draft['text']:
                draft['pushed'] = {'body': draft['text']}
        source.keep_drafts(drafts)
        signed_out = dict.fromkeys(('GITHUB_TOKEN', 'REDPEN_GERRIT_TOKEN', 'REDPEN_GERRIT_PUSH'), '')
        with mock.patch.dict(os.environ, {'REDPEN_GITHUB_API': 'http://127.0.0.1:9', 'REDPEN_GERRIT_API': 'http://127.0.0.1:9', **signed_out, **env}):
            return test_page_since_comment.ChangedSinceYourComment.stepped(self, rv.session, taken)

    def pr(self, env, taken=steps):
        said = lambda id, line: {'id': id, 'path': 'a.py', 'side': 'RIGHT', 'line': line, 'original_line': line, 'body': f'Why {line}?',
                                 'diff_hunk': f'@@ -1 +1,60 @@\n+line {line}', 'user': {'login': 'ana'},
                                 'html_url': f'https://github.com/me/docs/pull/7#discussion_r{id}', 'created_at': '2026-12-01T10:00:00Z'}
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, self.head, 'me/docs#7', scratch.session()))
        # GitHub was asked just now: the page asks nothing of it.
        write(rv.folder, {'github.json': json.dumps({'data': {'review': [said(n, 40 + n) for n in (1, 2, 3)], 'issue': [], 'reviews': []},
                                                     'checked': time.time()})})
        return self.seen(rv, env, ['gh-1', 'gh-2', 'gh-3'], taken)

    def cl(self, env):
        comments = [{'id': f'c{n}', 'path': 'a.py', 'replies': None, 'patchSet': 1, 'side': 'REVISION', 'start': 40 + n, 'end': 40 + n, 'unresolved': True,
                     'author': 'ana', 'time': '2026-12-01T10:00:00Z', 'text': f'Why {40 + n}?', 'isAi': False} for n in (1, 2, 3)]
        told = {'data': {'change': {'project': 'proj/src', 'number': 77, 'title': 'Add things', 'state': 'open', 'author': 'me', 'patchSet': 1, 'unresolved': 3},
                         'comments': comments, 'message': 'Add things\n'},
                'places': {f'c{n}': {'quote': f'line {40 + n}', 'line': 40 + n, 'before': f'line {39 + n}', 'after': f'line {41 + n}'} for n in (1, 2, 3)},
                'fetched': time.time(), 'checked': time.time(), 'error': None}
        with mock.patch.object(review.shared('gerrit'), 'fetch', return_value=told):
            rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), None, self.head, None, scratch.session(),
                                                                          'https://gerrit.example.com/c/proj/src/+/77'))
        return self.seen(rv, env, ['gr-c1', 'gr-c2', 'gr-c3'], resolved=True)

    def assert_offered(self, at, forge, accept=('Accept',), resolve=()):
        """What each draft offers; accept, what takes Claude's reply, and resolve, what yours has first, which differ
        where a reply resolves its thread."""
        there, edits = f'Open on {forge} ↗', ['Edit', 'Ask Claude']
        # The button says which forge it opens: accepted, a draft has no other way there.
        copying, accepting = f'Copy & open on {forge} ↗', f'Accept, copy & open on {forge} ↗'
        self.assertEqual(at['offered'], {
            # Claude's: the click that copies it accepts it, so its box has the plain way there too, to look first.
            'NEWACCEPT': {'turn': 'To accept', 'line': None, 'card': ['Accept', *edits, accepting, there], 'row': ['Accept, copy & open ↗', '✕']},
            'REPLYACCEPT': {'turn': 'To accept', 'line': None, 'card': [*accept, *edits, accepting, there], 'row': ['Accept, copy & open ↗', '✕']},
            # Yours: one line, which opens to its box.
            'NEWPOST': {'turn': 'To post', 'line': [copying], 'card': [*edits, copying], 'row': ['Copy & open ↗', '✕']},
            'REPLYPOST': {'turn': 'To post', 'line': [copying], 'card': [*resolve, *edits, copying], 'row': ['Copy & open ↗', '✕']},
            # On the forge already: nothing to paste there.
            'NEWPENDING': {'turn': f'Pending on {forge}', 'line': [], 'card': [*edits, there], 'row': [f'{forge} ↗']},
            'REPLYPENDING': {'turn': f'Pending on {forge}', 'line': [], 'card': [*resolve, *edits, there], 'row': [f'{forge} ↗']},
        })

    def assert_copied(self, at, lines, new_lines, thread, tick=''):
        """What the copying did; lines, new_lines and thread, where Claude's comment, yours and Claude's reply are on
        the forge."""
        claude_s, yours = {'draftedBy': 'Claude', 'isAccepted': False}, {'draftedBy': None, 'isAccepted': True}
        self.assertEqual((at['refused']['did'], at['refused']['draft']), ([['opened', lines]], claude_s))
        for step, did, draft, toast in (
                ('comment', [['copied', 'NEWACCEPT it'], ['opened', lines]], yours, 'Accepted and copied the comment: paste it at a.py:10–11.'),
                ('reply', [['copied', 'REPLYACCEPT it'], ['opened', thread]], yours, f'Accepted and copied the reply: paste it in its thread{tick}.'),
                ('yours', [['copied', 'NEWPOST it'], ['opened', new_lines]], {**yours, 'isAccepted': False}, 'Copied the comment: paste it at a.py:20.')):
            self.assertEqual((sorted(at[step]['did']), at[step]['draft']), (did, draft), step)
            self.assertTrue(at[step]['toast'].startswith(toast), at[step]['toast'])

    def assert_taken_back(self, at, forge, accepted_reply, reply=()):
        """What Unaccept did to Claude's comment and Claude's reply, both accepted: they are as they were before, and
        what the header says is to do is too. accepted_reply, what the reply's box has
        then; reply, what it has once taken back beside what any has, where it resolved its thread."""
        copying = f'Copy & open on {forge} ↗'
        then, back = at['accepted'], at['back']
        self.assertEqual(then['offered']['NEWACCEPT']['card'], ['Unaccept', 'Edit', 'Ask Claude', copying])
        self.assertEqual(then['offered']['REPLYACCEPT']['card'], [*accepted_reply, copying])
        # Not on one the user wrote, before nor after.
        self.assertEqual([word for word in ('NEWPOST', 'NEWPENDING', 'REPLYPOST', 'REPLYPENDING') if 'Unaccept' in then['offered'][word]['card']], [])
        # All of them one thing, the header says which.
        self.assertEqual((at['tally'], then['tally']), (['4 to do', '2 to accept, 2 to post'], ['4 to post', '4 to post']))
        was = at['offered']
        if reply:
            was = {**was, 'REPLYACCEPT': {**was['REPLYACCEPT'], 'card': [*reply, *was['REPLYACCEPT']['card'][2:]]}}
        self.assertEqual((back['offered'], back['tally']), (was, at['tally']))
        self.assertEqual((back['comment'], back['reply']), ({'draftedBy': 'Claude', 'isAccepted': False},) * 2)
        self.assertTrue(at['isFoldedAgain'])

    def test_every_draft_of_a_pr_s_not_on_github_yet_is_copied_and_opened_there_by_one_click(self):
        at = self.pr({})
        self.assert_offered(at, 'GitHub')
        self.assertEqual(at['review'], ['Open the PR ↗', 'Copy all as one text'])
        # The steps left till the review is on GitHub, in the words of the drafts' chips.
        self.assertEqual(at['left'], ['2 to accept first', '2 to post, each with its own Copy & open on GitHub ↗', '2 pending on GitHub',
                                      'Then submit the review on GitHub', "redpen's server has no GITHUB_TOKEN, so it cannot send them itself."])
        file = f'https://github.com/me/docs/pull/7/files/{self.head}#diff-{hashlib.sha256(b"a.py").hexdigest()}'
        self.assert_copied(at, f'{file}R10-R11', f'{file}R20', 'https://github.com/me/docs/pull/7#discussion_r1')
        self.assert_taken_back(at, 'GitHub', ['Unaccept', 'Edit', 'Ask Claude'])

    def test_the_server_s_github_token_changes_what_sends_them_all_and_no_draft_s_own(self):
        at = self.pr({'GITHUB_TOKEN': 'test'})
        self.assert_offered(at, 'GitHub')
        self.assertEqual((at['review'], at['left']), (['Comment ▾', 'Submit…', 'Push as pending', 'Copy all as one text'],
                                                      ['2 to accept first', '2 to post', '2 pending on GitHub']))

    def test_a_cl_s_drafts_offer_what_a_pr_s_do_and_a_reply_what_becomes_of_its_thread(self):
        at = self.cl({})
        self.assert_offered(at, 'Gerrit', ['Accept & resolve', 'Leave open'], ['Resolve'])
        self.assertEqual(at['review'], ['Open the CL ↗', 'Copy all as one text'])
        cl = 'https://gerrit.example.com/c/proj/src/+/77'
        self.assert_copied(at, f'{cl}/1/a.py#10', f'{cl}/1/a.py#20', f'{cl}/comment/c1/', ', tick Resolved')
        # A reply that resolved its thread has Reopen alone: reopened, it is any accepted one.
        self.assert_taken_back(at, 'Gerrit', ['Reopen'], ['Accept', 'Resolve'])

    def test_the_server_s_gerrit_token_changes_no_draft_s_own(self):
        at = self.cl({'REDPEN_GERRIT_TOKEN': 'test'})
        self.assert_offered(at, 'Gerrit', ['Accept & resolve', 'Leave open'], ['Resolve'])
        # Not those pending there, which a push leaves as they are.
        self.assertEqual(at['review'], ['Push 2 to Gerrit', 'Copy all as one text'])

    def test_the_header_s_counts_list_and_step_through_what_is_to_do_or_all(self):
        at = self.pr({}, count_steps)
        todo, every = ['NEWACCEPT', 'NEWPOST', 'REPLYACCEPT', 'REPLYPOST'], ['NEWACCEPT', 'NEWPOST', 'NEWPENDING', 'REPLYACCEPT', 'REPLYPOST', 'REPLYPENDING']
        self.assertEqual(at['first'], {'todo': '4 to do', 'all': '6 comments', 'chosen': ['todoButton'], 'title': None, 'rows': None})
        # What is to do is stepped through from the start, round the ends, its place in its count's stead.
        placed = lambda words: [[word, f'{n} of {len(words)}', f'{n} of {len(words)}'] for n, word in enumerate(words, 1)]
        self.assertEqual(at['todoSteps'], [*placed(todo), placed(todo)[0]])
        self.assertEqual(at['todoListed'], {'todo': '1 of 4', 'all': '6 comments', 'chosen': ['todoButton'], 'title': '4 to do', 'rows': todo})
        self.assertIsNone(at['todoPutAway']['rows'])
        self.assertEqual(at['allListed'], {'todo': '4 to do', 'all': '1 of 6', 'chosen': ['threadsButton'], 'title': '6 comments', 'rows': every})
        self.assertEqual(at['allSteps'], [*placed(every)[1:], placed(every)[0]])
        # One not to do has no place among those that are; ‹ and › go on from it.
        self.assertEqual((at['pending'], at['pendingApart']), (['NEWPENDING', '3 of 6', '3 of 6'], ['NEWPENDING', None, '4 to do']))
        self.assertEqual((at['todoAgain']['title'], at['todoAgain']['rows']), ('4 to do', todo))
        self.assertEqual((at['onward'], at['backward']), ([placed(todo)[2]], [placed(todo)[0], placed(todo)[3]]))
        self.assertEqual(at['toPost'], placed(todo)[1])
        self.assertEqual(at['none'], {'todo': None, 'all': '4 comments', 'chosen': ['threadsButton'], 'title': '4 comments',
                                      'rows': ['NEWPENDING', 'none', 'none', 'REPLYPENDING']})
        self.assertEqual((at['nonePutAway']['chosen'], at['nonePutAway']['rows']), ([], None))

    def test_a_folder_s_draft_accepted_and_taken_back_is_drawn_so_in_the_list(self):
        git(self.top, 'checkout', '-q', 'change')
        write(self.top, {'sub/b.py': 'one\n', 'sub/c.py': 'two\n'})
        git(self.top, 'add', 'sub')
        git(self.top, 'commit', '-qm', 'Add a folder')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', self.base)
        rv = review.Review(review.KINDS['revisions'].revisions_review(str(self.top), self.base, head, 'me/docs#7', scratch.session()))
        write(rv.folder, {'github.json': json.dumps({'data': {'review': [], 'issue': [], 'reviews': []}, 'checked': time.time()})})
        rv.comment({'folder': listed(rv)['sub/b.py']['path'].removesuffix('b.py'), 'text': 'FOLDER of it'})
        drafts = rv.source.drafts()
        drafts['comments'][0]['draftedBy'] = 'Claude'
        rv.source.keep_drafts(drafts)
        with mock.patch.dict(os.environ, {'REDPEN_GITHUB_API': 'http://127.0.0.1:9', 'GITHUB_TOKEN': ''}):
            at = test_page_since_comment.ChangedSinceYourComment.stepped(self, rv.session, folder_steps)
        self.assertEqual(at['made'], ['To accept', 'Accept'])
        self.assertEqual(at['accepted'], ['To post', 'Unaccept'])
        self.assertEqual(at['back'], at['made'])


if __name__ == '__main__':
    unittest.main()
