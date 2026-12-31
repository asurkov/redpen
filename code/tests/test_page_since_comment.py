"""The review page in a browser: a thread whose lines read otherwise now holds them in its fold "Changed since
your comment" as Diff, and as Before and After at a click, the way the file bar shows a doc. In a rendered doc they
are rendered as the doc is, in the source they are its lines; the way chosen for a thread stays from the one to the
other. So for a review of the work tree, and for a Gerrit CL's threads, a resolved one among them.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. The Gerrit is a stand-in of test_page_answered's.
"""
import json, os, pathlib, subprocess, sys, tempfile, time, unittest
from unittest import mock

import scratch
import test_page_answered
from scratch import git, listed, repo, review, reviewed, write
from test_page_held import answered, chrome, free_port, node

# What every script of steps starts with: the page driven, and since(text), what the fold of the thread whose box
# has that text shows, in the doc's frame or in the page; press(text, label), a click on a button of its switch.
opening = r"""
const [wsUrl, pageUrl] = process.argv.slice(2);
const ws = new WebSocket(wsUrl);
let id = 0;
const pending = new Map();
const errors = [];
ws.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.method === 'Runtime.exceptionThrown') {
    errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  }
  if (message.id && pending.has(message.id)) {
    pending.get(message.id)(message);
    pending.delete(message.id);
  }
};
await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
const send = (method, params = {}) => new Promise(resolve => {
  const at = ++id;
  pending.set(at, resolve);
  ws.send(JSON.stringify({ id: at, method, params }));
});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const evaluate = async expression => {
  const { result, error } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (error || result.exceptionDetails) {
    throw new Error(JSON.stringify(error || result.exceptionDetails));
  }
  return result.result.value;
};
const until = async (expression, what, ms = 20000) => {
  const end = Date.now() + ms;
  let failed = '';
  while (Date.now() < end) {
    const value = await evaluate(expression).catch(error => {
      failed = `; at last: ${error.message}`;
      return null;
    });
    if (value) {
      return value;
    }
    await sleep(50);
  }
  throw new Error(`timed out: ${what}${failed}${errors.length ? `; the page's errors: ${errors.join(' | ')}` : ''}; the threads: ${await evaluate(`[...document.querySelectorAll('.thread'), ...document.querySelector('#renderedDoc')?.contentDocument?.querySelectorAll('.thread') || []].map(box => box.textContent.slice(0, 200)).join(' || ')`)}`);
};
await send('Page.enable');
await send('Runtime.enable');
await send('Page.navigate', { url: pageUrl });
const helpers = `
  window.foldOf = text => {
    const frame = document.querySelector('#renderedDoc')?.contentDocument;
    const isDoc = !document.querySelector('#rendered').hidden;
    const boxes = isDoc ? [...frame.querySelectorAll('.thread'), ...document.querySelectorAll('#renderedThreads .thread')]
      : [...document.querySelectorAll('#editor .view-zones .thread')];
    return boxes.find(box => box.textContent.includes(text))?.querySelector('.since');
  };
  window.since = text => {
    const fold = foldOf(text);
    if (!fold) {
      return null;
    }
    const shown = fold.lastElementChild;
    const words = nodes => [...nodes].map(node => node.textContent.trim());
    const modes = fold.querySelector('.modes');
    const [line, at] = [fold.querySelector('summary').getBoundingClientRect(), modes.getBoundingClientRect()];
    // The block of the doc its box stands under, less the block's buttons; '' under the doc.
    let over = fold.closest('.threads')?.previousElementSibling;
    while (over && over.querySelector('button')) {
      over = over.previousElementSibling;
    }
    const highlights = fold.ownerDocument.defaultView.CSS.highlights;
    return {
      // What its thread is on, as the head of its box in a doc says.
      place: fold.closest('.thread').querySelector('.head .place')?.textContent,
      over: over?.textContent.replace(/\\s+/g, ' ').trim() ?? '',
      // The words of the doc washed or underlined as commented.
      washed: [...new Set(['needs', 'waits', 'done', 'commentedCurrent', 'commentedWhole'].flatMap(name => [...highlights.get(name) || []].map(range => range.toString().trim())))],
      // The lines of the source washed so.
      washedLines: document.querySelectorAll('#editor .commentedLine').length,
      line: fold.querySelector('summary > span').textContent,
      // The folds in its box, and the draft of a reply there.
      folds: words(fold.closest('.thread').querySelectorAll('.since > summary > span:first-child')),
      reply: fold.closest('.thread').querySelector('.thread .draftCard')?.textContent,
      isOpen: fold.open,
      isSwitchShown: at.width > 0,
      isSwitchWithin: at.left >= line.left && at.right <= line.right + 0.5,
      isShownWithin: shown.scrollWidth <= shown.clientWidth,
      modes: words(modes.children),
      pressed: words(modes.querySelectorAll('[aria-pressed="true"]')),
      kind: shown.className,
      text: shown.textContent.replace(/\\s+/g, ' ').trim(),
      went: words(shown.querySelectorAll('del')),
      came: words(shown.querySelectorAll('ins')),
      strong: words(shown.querySelectorAll('strong')),
    };
  };
  window.press = (text, label) => [...foldOf(text).querySelectorAll('.modes button')].find(button => button.textContent === label).click();
  true`;
await until(`document.readyState === 'complete' && Boolean(document.querySelector('#rendered'))`, 'the page loaded');
await evaluate(helpers);
const said = text => evaluate(`since(${JSON.stringify(text)})`);
const press = async (text, label) => {
  await evaluate(`press(${JSON.stringify(text)}, ${JSON.stringify(label)})`);
  await sleep(100);
  return said(text);
};
const steps = {};
// A doc has the thread stepped to alone: to the one that has text, whose fold then shows the lines as kind,
// where that is asked.
const stepTo = async (text, kind) => {
  for (let tries = 0; tries < 6 && !(await said(text)); tries++) {
    await evaluate(`(document.getElementById('nextThread').click(), true)`);
    await sleep(500);
  }
  await until(kind ? `since(${JSON.stringify(text)})?.kind === ${JSON.stringify(kind)}` : `Boolean(since(${JSON.stringify(text)}))`, `the lines of ${text} as ${kind}`);
};
"""
closing = r"""
console.log(JSON.stringify({ steps, errors }));
process.exit(0);
"""

# A doc's threads, in the doc and then in its source.
doc_steps = r"""
await until(`!document.querySelector('#rendered').hidden && document.querySelector('#renderedDoc').contentDocument?.querySelector('main')`, 'the doc rendered');
await stepTo('REWORDED', 'doc');
steps.first = await said('REWORDED');
steps.before = await press('REWORDED', 'Before');
steps.after = await press('REWORDED', 'After');
// On lines the doc does not show, its thread stands under the doc, out of its look: its lines as the source has them.
await stepTo('EMPTIED', 'text');
steps.other = await said('EMPTIED');
steps.blank = await press('EMPTIED', 'After');
await stepTo('DELETED', 'doc');
steps.deletedDiff = await said('DELETED');
steps.deletedBefore = await press('DELETED', 'Before');
steps.deletedAfter = await press('DELETED', 'After');
for (const [name, text] of [['several', 'SEVERAL'], ['words', 'WORDS']]) {
  await stepTo(text);
  steps[`${name}After`] = await press(text, 'After');
}
await stepTo('UNTOLD', 'doc');
steps.untoldDiff = await said('UNTOLD');
steps.untoldBefore = await press('UNTOLD', 'Before');
steps.untold = await press('UNTOLD', 'After');
await stepTo('ALIKE', 'doc');
steps.alike = await press('ALIKE', 'After');
await stepTo('REWORDED', 'doc');
// Its line closes the fold and opens it, its switch as it was.
const toggle = `(foldOf('REWORDED').querySelector('summary > span').click(), true)`;
await evaluate(toggle);
await sleep(100);
steps.closed = await said('REWORDED');
await evaluate(toggle);
await sleep(100);
steps.opened = await said('REWORDED');
await send('Emulation.setDeviceMetricsOverride', { width: 420, height: 900, deviceScaleFactor: 1, mobile: false });
await sleep(500);
steps.narrow = await said('REWORDED');
await send('Emulation.clearDeviceMetricsOverride');
await sleep(300);
// The source, as v shows it.
await evaluate(`document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', bubbles: true }))`);
await until(`document.querySelector('#rendered').hidden && since('REWORDED')?.kind === 'text'`, 'the thread in the source');
steps.inSource = await said('REWORDED');
steps.sourceBefore = await press('REWORDED', 'Before');
steps.sourceDiff = await press('REWORDED', 'Diff');
steps.deletedInSource = await said('DELETED');
steps.untoldInSource = await said('UNTOLD');
steps.wrapped = await evaluate(`[...document.querySelectorAll('#editor .view-zones .thread')].filter(box => box.textContent.includes('WRAPPED')).map(box => Boolean(box.querySelector('.since')))`);
"""

# The strip's list of threads, of a file that is not open, which the script then writes anew (PLACE, TEXT); a row
# opens its file at the lines it names.
strip_steps = r"""
const whereOf = `[...document.querySelectorAll('#waitingList li .where')].map(where => where.textContent)`;
await until(`document.querySelectorAll('#waitingList li').length === 2 && document.querySelector('#filePath').textContent.includes('a.py')`, 'the strip with a.py open');
await evaluate(`(document.getElementById('waitingButton').click(), true)`);
steps.made = await evaluate(whereOf);
(await import('node:fs')).writeFileSync(PLACE, TEXT);
await until(`${whereOf}.join() !== ${JSON.stringify(steps.made.join())}`, 'the strip after the edit');
steps.moved = await evaluate(whereOf);
steps.open = await evaluate(`document.querySelector('#filePath').textContent`);
await evaluate(`([...document.querySelectorAll('#waitingList li')].find(row => row.textContent.includes('SECOND')).querySelector('button.text').click(), true)`);
await until(`document.querySelector('#filePath').textContent.includes('b.py') && [...document.querySelectorAll('#editor .view-zones .thread')].some(box => {
  const at = box.getBoundingClientRect();
  return box.textContent.includes('SECOND') && at.height > 0 && at.top > 0 && at.top < innerHeight;
})`, 'the thread in sight in its file');
steps.washed = await evaluate(`[...document.querySelectorAll('#editor .commentedLine')].length`);
steps.opened = await evaluate(whereOf);
"""

# A PR's two drafts, ready to push: each box, whether it is folded into its one line, and why no push takes it.
draft_steps = r"""
const boxed = text => `(() => {
  const box = [...document.querySelectorAll('#editor .view-zones .thread')].find(node => node.textContent.includes(${JSON.stringify(text)}));
  return box && { isFolded: Boolean(box.querySelector(':scope > .readyFold')), left: box.querySelector('.left')?.textContent || null };
})()`;
steps.moved = await until(boxed('MOVED'), 'the draft whose line moved');
steps.gone = await until(boxed('GONE'), 'the draft whose line is gone');
"""

# A CL's threads in the source: an open one and a resolved one, opened.
gerrit_steps = r"""
await until(`Boolean(since('STILL open'))`, 'the open thread drawn');
// Resolved ones are shown from the end of the list of all, which is put away again.
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`document.getElementById('resolvedButton')?.textContent === 'Show'`, 'the list of all the comments');
await evaluate(`(document.getElementById('resolvedButton').click(), true)`);
await until(`document.getElementById('resolvedButton').textContent === 'Hide'`, 'the resolved threads listed');
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`(() => {
  const fold = [...document.querySelectorAll('#editor .view-zones .thread .settledFold')].find(fold => fold.textContent.includes('RESOLVED since'));
  if (fold && !fold.open) {
    fold.querySelector(':scope > summary').click();
  }
  return Boolean(fold?.open && since('RESOLVED since'));
})()`, 'the resolved thread opened');
await sleep(500);
for (const [name, text] of [['open', 'STILL open'], ['resolved', 'RESOLVED since'], ['deleted', 'DELETED since']]) {
  steps[name] = { diff: await said(text), before: await press(text, 'Before'), after: await press(text, 'After') };
}
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class ChangedSinceYourComment(unittest.TestCase):
    maxDiff = None

    def stepped(self, session, steps):
        """What the steps on the review's page saw."""
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        server = subprocess.Popen([sys.executable, str(scratch.code.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        answered(f'{base}/')
        profile = tempfile.mkdtemp(prefix='chrome-', dir=scratch.home)
        devtools = free_port()
        browser = subprocess.Popen([chrome, '--headless=new', f'--remote-debugging-port={devtools}', f'--user-data-dir={profile}',
                                    '--no-first-run', '--no-default-browser-check', '--use-mock-keychain', '--window-size=1400,900', 'about:blank'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(browser.wait)
        self.addCleanup(browser.kill)
        answered(f'http://127.0.0.1:{devtools}/json/version')
        pages = [page for page in json.loads(answered(f'http://127.0.0.1:{devtools}/json/list')) if page['type'] == 'page']
        return driven(self, profile, pages[0]['webSocketDebuggerUrl'], f'{base}/code/s/{session}/', steps)

    def test_a_doc_s_lines_show_rendered_in_the_doc_and_as_they_are_in_the_source(self):
        top = repo({'c.md': '# Doc\n\nFirst.\n\nLast.\n'})
        asked = 'The **old note** says what disconnecting does.'
        deleted = 'A note that is **deleted** whole.'
        write(top, {'c.md': f'# Doc\n\nFirst.\n\n{asked}\n\nMiddle.\n\nA line that goes.\n\nLast one.\n\n{deleted}\n\nUnder it, moved up.\n\nEnd.\n\nTwo lines\nof one note.\n\nEnd two.\n\nSome words picked here.\n\nEnd three.\n\nTwo lines\nof another note.\n\nOver it.\n\nThe key is kept\nand used again.\n\nBelow it.\n\nIt is held by the wallet.\n\nPast it.\n\nA note to be\nbroken anew.\n\nEnd four.\n'})
        rv = reviewed(top)
        key = listed(rv)['c.md']['key']
        rv.comment({'key': key, 'side': 'disk', 'start': 5, 'end': 5, 'quote': asked, 'text': 'REWORDED it is', 'before': 'First.', 'after': 'Middle.'})
        rv.comment({'key': key, 'side': 'disk', 'start': 9, 'end': 9, 'quote': 'A line that goes.', 'text': 'EMPTIED it is'})
        rv.comment({'key': key, 'side': 'disk', 'start': 13, 'end': 13, 'quote': deleted, 'text': 'DELETED it is', 'before': 'Last one.', 'after': 'Under it, moved up.'})
        rv.comment({'key': key, 'side': 'disk', 'start': 19, 'end': 20, 'quote': 'Two lines\nof one note.', 'text': 'SEVERAL lines', 'before': 'End.', 'after': 'End two.'})
        rv.comment({'key': key, 'side': 'disk', 'start': 24, 'end': 24, 'quote': 'Some words picked here.', 'text': 'WORDS of one', 'before': 'End two.', 'after': 'End three.',
                    'shown': 'words picked'})
        rv.comment({'key': key, 'side': 'disk', 'start': 33, 'end': 34, 'quote': 'The key is kept\nand used again.', 'text': 'UNTOLD place', 'before': 'Over it.', 'after': 'Below it.'})
        rv.comment({'key': key, 'side': 'disk', 'start': 38, 'end': 38, 'quote': 'It is held by the wallet.', 'text': 'ALIKE still', 'before': 'Below it.', 'after': 'Past it.'})
        rv.comment({'key': key, 'side': 'disk', 'start': 42, 'end': 43, 'quote': 'A note to be\nbroken anew.', 'text': 'WRAPPED anew', 'before': 'Past it.', 'after': 'End four.'})
        # The agent's answer: another note in its place, nothing in the second's, and the others deleted, the
        # line under each now at its number, and a note that begins as one of them did left further down. The
        # next two's lines were rewritten with those around them: the one's numbers are another text's, the
        # other's has what reads like its own. The last one's words are there, broken into other lines.
        write(top, {'c.md': '# Doc\n\nFirst.\n\nA **new note** is about keys left over from earlier.\n\nMiddle.\n\n\n\nLast one.\n\nUnder it, moved up.\n\nEnd.\n\nEnd two.\n\nEnd three.\n\nTwo lines\nof another note.\n\nOne.\n\nTwo.\n\nThree.\n\nFour.\n\n\nNothing alike\nstands here.\n\nFive.\n\nIt was held by the wallet.\n\nSix.\n\nSeven.\n\nA note\nto be broken anew.\n'})
        steps = self.stepped(rv.session, doc_steps)
        now, was = 'A new note is about keys left over from earlier.', 'The old note says what disconnecting does.'
        first = steps['first']
        self.assertEqual((first['line'], first['modes'], first['pressed'], first['isOpen']),
                         ('Changed since your comment', ['Before', 'Diff', 'After'], ['Diff'], True))
        # Rendered: its bold is bold, and no Markdown is left. The diff has both.
        self.assertEqual(first['strong'], ['old note', 'new note'])
        for words in (now, was):
            self.assertIn(words, first['text'])
        self.assertEqual([(steps[name]['pressed'], steps[name]['text'], steps[name]['strong']) for name in ('before', 'after')],
                         [(['Before'], was, ['old note']), (['After'], now, ['new note'])])
        # A thread's switch is its own.
        self.assertEqual(steps['other']['pressed'], ['Diff'])
        gone = 'The lines are gone, with nothing in their place'
        # A blank line at its number, and no lines around it kept: that it was deleted is not told either.
        untold = 'The lines were rewritten, and nothing tells where they are now'
        self.assertEqual(steps['blank']['text'], untold)
        # Of one nothing tells the place of, what it was on, rendered, and not the text that has its numbers.
        kept = 'The key is kept and used again.'
        self.assertEqual([(steps[name]['kind'], steps[name]['text']) for name in ('untoldBefore', 'untold')], [('doc', kept), ('text none', untold)])
        self.assertIn(kept, steps['untoldDiff']['text'])
        self.assertNotIn('Nothing alike', steps['untoldDiff']['text'])
        self.assertEqual((steps['untoldDiff']['came'], steps['untoldInSource']['text']), ([], untold))
        # But where that text reads like it, it was rewritten there.
        self.assertEqual(steps['alike']['text'], 'It was held by the wallet.')
        # Words that are all there did not change.
        self.assertEqual(steps['wrapped'], [False])
        # Deleted, not what moved up to their number: in the doc and in the source.
        self.assertEqual((steps['deletedBefore']['text'], steps['deletedBefore']['strong']), ('A note that is deleted whole.', ['deleted']))
        self.assertNotIn('moved up', steps['deletedDiff']['text'])
        self.assertEqual((steps['deletedAfter']['text'], steps['deletedInSource']['text']), (gone, gone))
        # The thread names no line then, which would be another text's.
        self.assertEqual([steps[name]['place'] for name in ('first', 'blank', 'deletedAfter', 'severalAfter', 'wordsAfter', 'untold', 'alike')],
                         ['On line 5', 'On a line rewritten since', 'On a line now gone', 'On lines now gone', 'On “words picked”, now gone',
                          'On lines rewritten since', 'On a line rewritten since'])
        # It stands under what they stood under, which is not marked as commented; one whose lines are there is.
        self.assertEqual([(steps[name]['over'], steps[name]['washed']) for name in ('deletedAfter', 'severalAfter', 'wordsAfter', 'untold', 'alike', 'opened')],
                         [('Last one.', []), ('End.', []), ('End two.', []), ('Nothing alike stands here.', []),
                          ('It was held by the wallet.', ['It was held by the wallet.']), (now, [now])])
        # The reworded one's, and that of the one whose number has what reads like it.
        self.assertEqual(steps['inSource']['washedLines'], 2)
        self.assertEqual((steps['closed']['isOpen'], steps['closed']['isSwitchShown']), (False, False))
        self.assertEqual((steps['opened']['isOpen'], steps['opened']['pressed']), (True, ['After']))
        self.assertTrue(steps['narrow']['isSwitchWithin'] and steps['narrow']['isShownWithin'], steps['narrow'])
        # In the source, the way chosen in the doc, of the lines as they are written.
        self.assertEqual((steps['inSource']['pressed'], steps['inSource']['text']), (['After'], now.replace('new note', '**new note**')))
        self.assertEqual((steps['sourceBefore']['pressed'], steps['sourceBefore']['text']), (['Before'], asked))
        self.assertEqual(steps['sourceDiff']['pressed'], ['Diff'])
        self.assertTrue(steps['sourceDiff']['went'] and steps['sourceDiff']['came'])

    def test_the_list_of_threads_names_the_lines_they_stand_at_now_in_a_file_not_open_too(self):
        lines = [f'line {n} of b' for n in range(1, 201)]
        top = repo({'a.py': 'a\n'})
        write(top, {'a.py': 'A\n', 'b.py': '\n'.join(lines)})
        rv = reviewed(top)
        key = listed(rv)['b.py']['key']
        for n, text in ((150, 'FIRST'), (60, 'SECOND')):
            rv.comment({'key': key, 'side': 'disk', 'start': n, 'end': n + 1, 'quote': '\n'.join(lines[n - 1:n + 1]), 'nth': 0,
                        'before': lines[n - 2], 'after': lines[n + 1], 'text': text})
        # The lines one is on go to the top, and new ones over the other's.
        now = '\n'.join([*lines[149:151], *(f'new {n}' for n in range(80)), *lines[:149], *lines[151:]])
        steps = self.stepped(rv.session, strip_steps.replace('PLACE', json.dumps(str(top / 'b.py'))).replace('TEXT', json.dumps(now)))
        self.assertEqual(steps['made'], ['b.py:60–61', 'b.py:150–151'])
        # In the order they stand in now, with a.py open all along.
        self.assertEqual(steps['moved'], ['b.py:1–2', 'b.py:142–143'])
        self.assertIn('a.py', steps['open'])
        self.assertEqual((steps['opened'], steps['washed']), (steps['moved'], 2))

    def test_a_pr_s_draft_whose_line_is_gone_stays_open_and_says_that_no_push_takes_it(self):
        top = repo({'a.py': 'a\n'})
        base = git(top, 'rev-parse', 'HEAD').strip()

        def reviewed_at(text):
            write(top, {'a.py': text})
            git(top, 'commit', '-qam', 'pr')
            rv = review.Review(review.KINDS['revisions'].revisions_review(str(top), base, git(top, 'rev-parse', 'HEAD').strip(), 'me/docs#7', ''))
            # GitHub was asked just now: the page asks nothing of it.
            write(rv.folder, {'github.json': json.dumps({'data': {'review': [], 'issue': [], 'reviews': []}, 'checked': time.time()})})
            return rv
        rv = reviewed_at('a\nb\nc\nd\n')
        key = listed(rv)['a.py']['key']
        for n, quote, before, after, text in ((2, 'b', 'a', 'c', 'MOVED'), (4, 'd', 'c', '', 'GONE')):
            rv.comment({'key': key, 'side': 'disk', 'start': n, 'end': n, 'quote': quote, 'nth': 0, 'before': before, 'after': after, 'text': text})
        steps = self.stepped(reviewed_at('new\na\nb\nc\n').session, draft_steps)
        self.assertEqual(steps['moved'], {'isFolded': True, 'left': None})
        self.assertEqual(steps['gone'], {'isFolded': False,
                                         'left': 'Not pushed: its lines are gone from the PR since: delete it, or draft it on other lines'})


class ChangedSinceTheComment(test_page_answered.AnsweredInTheBrowser):
    # The fixture's own test is its module's to run, not this one's.
    test_an_answer_and_a_draft_show_in_their_threads_and_nothing_else_moves = None

    def setUp(self):
        said = lambda id, text, is_open, line=160: {'id': id, 'patch_set': 1, 'line': line, 'message': text, 'unresolved': is_open,
                                                    'updated': '2026-12-01 10:00:00.000000000', 'author': {'name': 'Ana'}}
        lines = [f'line {n}' if n != 150 else 'LINE 150 in the patch set' for n in range(1, 301)]
        # In the patch set only, under line 163: deleted since.
        lines.insert(163, 'a line deleted since')
        for told in (mock.patch.object(test_page_answered.Gerrit, 'files', {'a.cc': '\n'.join(lines) + '\n'}),
                     mock.patch.object(test_page_answered.Gerrit, 'comments',
                                       {'a.cc': [said('c1', 'STILL open', True), said('c2', 'RESOLVED since', False),
                                                 said('c3', 'DELETED since', True, 164)]})):
            told.start()
            self.addCleanup(told.stop)
        super().setUp()

    def test_a_cl_s_threads_have_it_a_resolved_one_too(self):
        subprocess.run([sys.executable, str(scratch.code / 'review.py'), '--draft', self.session, '--session', self.owner],
                       input=json.dumps({'comments': [{'thread': 'gr-c1', 'text': 'A REPLY to it.'}]}),
                       capture_output=True, text=True, timeout=60, env=self.env, check=True)
        steps = driven(self, self.profile, self.ws, f'{self.base}/code/s/{self.session}/', gerrit_steps)
        for name in ('open', 'resolved'):
            with self.subTest(name):
                shown = steps[name]
                self.assertEqual((shown['diff']['line'], shown['diff']['pressed']), ('Changed since the comment', ['Diff']))
                self.assertTrue(shown['diff']['went'] and shown['diff']['came'])
                self.assertEqual((shown['before']['pressed'], shown['before']['text']), (['Before'], 'line 160'))
                self.assertEqual((shown['after']['pressed'], shown['after']['text']), (['After'], 'LINE 160 in the work tree'))
        # Once in a thread's box, for the draft of a reply in it too, which is on the same lines.
        self.assertIn('A REPLY to it.', steps['open']['diff']['reply'] or '')
        self.assertEqual(steps['open']['diff']['folds'], ['Changed since the comment'])
        # One whose line was deleted says so, not the line over it, which the thread stands on.
        self.assertEqual([steps['deleted'][name]['text'] for name in ('before', 'after')],
                         ['a line deleted since', 'The lines are gone, with nothing in their place'])
        self.assertEqual(steps['deleted']['diff']['came'], [])
        # Of the three, the two whose line is there have it washed.
        self.assertEqual(steps['deleted']['diff']['washedLines'], 2)


def driven(test, profile, ws, page, steps):
    """What the steps saw, run in the page at the browser's ws; the page raised no error."""
    script = pathlib.Path(profile) / 'drive.mjs'
    script.write_text(opening + steps + closing)
    ran = subprocess.run([node, str(script), ws, page], capture_output=True, text=True, timeout=120)
    test.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
    found = json.loads(ran.stdout.strip().splitlines()[-1])
    test.assertEqual(found['errors'], [])
    return found['steps']


if __name__ == '__main__':
    unittest.main()
