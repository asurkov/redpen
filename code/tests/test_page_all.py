"""The review page in a browser: Reviewed off shows what is still to review; on, everything, the file before the
review against the file now, each change of a file accepted in part with what its review comes to, from what of
its lines was accepted and what is pending: Accepted with Unaccept, Accept for one to review, To review again with
Accept and Show since for one edited after it was accepted; the lines of an accepted one are muted. Show since shows what changed since alone and Since
goes back to the whole change; the file bar has the file's Accept and Unaccept both. A thread made on the accepted
text stands on the file as it is now.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the
scratch home.
"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, unittest, urllib.request

import scratch
from scratch import repo, review, write

chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
node = shutil.which('node')

# The steps, in the page: {wsUrl, pageUrl} on argv; prints {steps} as JSON.
driver = r"""
import { writeFileSync } from 'node:fs';
const [wsUrl, pageUrl, file] = process.argv.slice(2);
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
  while (Date.now() < end) {
    const value = await evaluate(expression).catch(() => null);
    if (value) {
      return value;
    }
    await sleep(100);
  }
  throw new Error(`timed out: ${what}${errors.length ? `; the page's errors: ${errors.join(' | ')}` : ''}`);
};
const steps = {};

await send('Page.enable');
await send('Runtime.enable');
await send('Page.navigate', { url: pageUrl });

// Each change's bar: what it says of its review, and its buttons' words.
const bars = `[...document.querySelectorAll('#editor .changeBar')].map(bar => [bar.querySelector('.said')?.textContent || '', ...[...bar.querySelectorAll('button')].map(button => button.textContent)])`;
const barsRead = () => evaluate(bars);
// The lines muted, of changes accepted already: how many added, the removed ones' text, and the rows' and zones'
// colours beside those of a change to review, told apart.
const muted = `(rows => ({
  added: rows.filter(row => row.querySelector('.acceptedLine')).length,
  removed: [...document.querySelectorAll('#editor .line-delete.accepted')].map(zone => zone.textContent),
  addedColors: [true, false].map(isAccepted => [...new Set(rows.filter(row => Boolean(row.querySelector('.acceptedLine')) === isAccepted).map(row => getComputedStyle(row.querySelector('.line-insert')).backgroundColor))]),
  removedColors: ['.accepted', ':not(.accepted)'].map(kind => [...new Set([...document.querySelectorAll('#editor .line-delete' + kind)].map(zone => getComputedStyle(zone).backgroundColor))]),
}))([...document.querySelectorAll('#editor .view-overlays > div')].filter(row => row.querySelector('.line-insert')))`;
const mutedRemoved = count => until(`document.querySelectorAll('#editor .line-delete.accepted').length === ${count}`, `${count} removed lines muted`);
const click = (barIndex, word) => evaluate(`([...document.querySelectorAll('#editor .changeBar')][${barIndex}].querySelectorAll('button').values().find(button => button.textContent === ${JSON.stringify(word)}).click(), true)`);
// Reviewed off at first: Pending, what is still to review alone, the accepted text on the left.
await until(`document.querySelectorAll('#editor .changeBar').length === 2`, 'Pending drawn');
steps['pending'] = await barsRead();
steps['muted in Pending'] = await evaluate(muted);
steps['reviewed at first'] = await evaluate(`document.getElementById('reviewedButton').getAttribute('aria-pressed')`);
// The thread on the accepted text's line 4 stands on the file's line 4, where it quotes L4.
const commented = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('L7')).getModel().getAllDecorations().filter(mark => /commentedLine/.test(mark.options.className || '')).map(mark => mark.range.startLineNumber)`;
steps['thread lines in Pending'] = await until(`(${commented}).length && ${commented}`, 'the thread in Pending');

// Reviewed on: everything, each change with what its review comes to.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 3 && document.querySelector('#editor .changeBar .said')`, "All's three changes");
steps['all'] = await barsRead();
await mutedRemoved(1);
steps['muted in All'] = await evaluate(muted);
steps['thread lines in All'] = await evaluate(commented);
steps['file actions'] = await evaluate(`[...document.querySelectorAll('#fileActions button')].map(button => button.textContent).filter(word => /ccept/.test(word))`);

// Unaccept on the first: it is to review, still shown.
await click(0, 'Unaccept');
await until(`document.getElementById('toast').textContent.startsWith('Unaccepted')`, 'the unaccept done');
await until(`!document.querySelector('#editor .changeBar')?.querySelector('.said')`, 'the first change to review');
steps['after unaccept'] = await barsRead();

// Accept on the last, to review: Accepted, still shown.
await click(2, 'Accept');
await until(`document.querySelectorAll('#editor .changeBar')[2]?.querySelector('.said')?.textContent === 'Accepted'`, 'the last change accepted');
steps['after accept'] = await barsRead();
await until(`document.querySelector('#editor .line-delete.accepted')?.textContent === 'l7'`, 'the last change muted, the first no longer');
steps['muted after accept'] = await evaluate(muted);
// Diff off: the changes' marks in the margin, the accepted one's its own.
const diffButton = `[...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Diff')`;
const marks = `[...document.querySelectorAll('#editor .changedMark')].map(mark => mark.classList.contains('acceptedMark'))`;
await evaluate(`(${diffButton}.click(), true)`);
await until(`${marks}.length === 3`, 'the marks in the margin');
steps['marks, Diff off'] = await evaluate(marks);
await evaluate(`(${diffButton}.click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 3`, 'the diff again');
await mutedRemoved(1);

// Show since on the one to review again: what changed since alone, the first change, unaccepted, there too;
// Reviewed stays on, and Since goes back to the whole change.
const sinceShown = `[...document.querySelectorAll('#fileActions button')].some(button => button.textContent === 'Since accept')`;
await click(1, 'Show since');
await until(`${sinceShown} && document.querySelectorAll('#editor .changeBar').length === 2`, 'what changed since');
steps['since'] = await barsRead();
steps['reviewed at since'] = await evaluate(`document.getElementById('reviewedButton').getAttribute('aria-pressed')`);
await evaluate(`([...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Since accept').click(), true)`);
await until(`!${sinceShown} && document.querySelectorAll('#editor .changeBar').length === 3`, 'the whole change again');
steps['after since'] = (await barsRead()).map(bar => bar[0]);

// Reviewed off again: Pending, what is to review, the last change accepted out of it.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'false' && document.querySelectorAll('#editor .changeBar').length === 2`, 'Pending again');
steps['pending again'] = await barsRead();

// Reviewed on, lines selected: what of them is pending takes Accept, what is accepted Unaccept, at the
// selection. Lines 4 to 7, L4 edited after its accept and L7 accepted: both; Unaccept takes L4's and L7's.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 3 && document.querySelector('#editor .changeBar .said')`, 'All again');
const shownEditor = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('L7'))`;
const offered = `[...document.querySelectorAll('#editor .offerRow button')].map(button => button.textContent)`;
const select = (from, to) => evaluate(`(${shownEditor}.focus(), ${shownEditor}.setSelection({ startLineNumber: ${from}, startColumn: 1, endLineNumber: ${to}, endColumn: ${shownEditor}.getModel().getLineMaxColumn(${to}) }), true)`);
await select(4, 7);
await until(`${offered}.includes('Unaccept')`, 'the selection offered its actions');
steps['offered at 4 to 7'] = await evaluate(offered);
await evaluate(`([...document.querySelectorAll('#editor .offerRow button')].find(button => button.textContent === 'Unaccept').click(), true)`);
await until(`document.getElementById('toast').textContent.startsWith('Unaccepted the selected lines')`, 'the selected lines unaccepted');
await until(`[...document.querySelectorAll('#editor .changeBar')].every(bar => !bar.querySelector('.said'))`, 'nothing accepted left');
steps['after the selection unaccepted'] = (await barsRead()).map(bar => bar[0]);
// Line 1 alone, pending: Accept, which a takes.
await select(1, 1);
await until(`${offered}.includes('Accept')`, 'the line offered Accept');
steps['offered at 1'] = await evaluate(offered);
await evaluate(`([...document.querySelectorAll('#editor .offerRow button')].find(button => button.textContent === 'Accept').click(), true)`);
await until(`document.querySelector('#editor .changeBar .said')?.textContent === 'Accepted'`, 'line 1 accepted');
steps['after line 1 accepted'] = (await barsRead()).map(bar => bar[0]);

// Reviewed off, b.txt reviewed: not listed; opened by a link, listed while open, faded.
const rows = `[...document.querySelectorAll('#list .file')].map(row => [row.querySelector('.name').textContent, row.classList.contains('reviewed')])`;
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'false' && !${rows}.some(([name]) => name === 'b.txt')`, 'b.txt out of the list');
steps['rows, Reviewed off'] = await evaluate(rows);
await evaluate(`(location.hash = 'b.txt', true)`);
await until(`${rows}.some(([name]) => name === 'b.txt')`, 'b.txt listed while open');
steps['rows, b.txt open'] = await evaluate(rows);
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


# The steps for a big file: the page's way to CDP, as driver has it, then Reviewed turned on.
big_driver = driver[:driver.index("// Each change's bar")] + r"""
const fileBar = `[...document.querySelectorAll('#fileActions button')].map(button => [button.textContent, button.classList.contains('chosen')])`;
await until(`document.querySelectorAll('#editor .changeBar').length === 1`, 'Pending drawn');
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'true'`, 'Reviewed on');
await sleep(500);
steps['bars'] = await evaluate(`[...document.querySelectorAll('#editor .changeBar')].map(bar => bar.textContent)`);
steps['note'] = await evaluate(`document.getElementById('note').hidden ? '' : document.getElementById('note').textContent`);
steps['file bar'] = await evaluate(fileBar);
// Since off: the whole change all the same.
await evaluate(`([...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Since accept').click(), true)`);
await until(`![...document.querySelectorAll('#fileActions button')].some(button => button.textContent === 'Since accept')`, 'the whole change');
steps['file bar, the whole change'] = await evaluate(fileBar);
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

# The steps for a file whose accepted change was undone since: Reviewed turned on, then the undoing accepted.
undone_driver = driver[:driver.index("// Each change's bar")] + r"""
const rows = `[...document.querySelectorAll('#list .file')].map(row => [row.querySelector('.name').textContent, row.classList.contains('reviewed'), row.querySelector('.minus')?.textContent || ''])`;
const shown = `[document.getElementById('filePath').title.split('/').pop(), document.getElementById('fileCounts').textContent, [...document.querySelectorAll('#editor .changeBar')].map(bar => bar.querySelector('button').textContent)]`;
await until(`document.querySelectorAll('#editor .changeBar').length === 1`, 'Pending drawn');
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'true' && ${rows}.length > 1`, 'Reviewed on');
await sleep(500);
steps['rows'] = await evaluate(rows);
await evaluate(`(location.hash = 'undone.txt', true)`);
await until(`${shown}[0] === 'undone.txt' && ${shown}[2].length === 1`, 'the undone file open');
steps['shown'] = await evaluate(shown);
steps['removed lines'] = await evaluate(`document.querySelector('#editor').textContent.includes('taken')`);
await evaluate(`([...document.querySelectorAll('#editor .changeBar button')].find(button => button.textContent === 'Accept').click(), true)`);
await until(`document.getElementById('toast').textContent.startsWith('Accepted')`, 'the undoing accepted');
await until(`!${rows}.some(([name]) => name === 'undone.txt')`, 'the undone file out of the list');
steps['errors'] = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

# The steps for paragraphs between blank lines: Reviewed turned on, then the pending one accepted, the accepted
# one unaccepted.
alike_driver = driver[:driver.index("// Each change's bar")] + r"""
const bars = `[...document.querySelectorAll('#editor .changeBar')].map(bar => [bar.querySelector('.said')?.textContent || '', ...[...bar.querySelectorAll('button')].map(button => button.textContent)])`;
const press = (index, word) => evaluate(`([...document.querySelectorAll('#editor .changeBar')[${index}].querySelectorAll('button')].find(button => button.textContent === ${JSON.stringify(word)})?.click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 1`, 'Pending drawn');
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 2`, "All's two changes");
steps['all'] = await evaluate(bars);
const [added, removed] = await evaluate(`monaco.editor.getDiffEditors()[0].getLineChanges().map(change => [change.originalStartLineNumber, change.modifiedStartLineNumber])`);
const opened = await evaluate(`fetch(location.pathname.replace('/s/', '/api/') + 'files').then(answer => answer.json()).then(({ files }) => fetch(location.pathname.replace('/s/', '/api/') + 'file/' + files[0].key)).then(answer => answer.json())`);
// As the editor gives them: an insertion by the old line it stands after, a removal by the new one.
steps['added at, in the editor'] = added[0];
steps['added at, from the server'] = opened.steps.accepted[0].leftStart;
steps['removed at, in the editor'] = removed[1];
steps['removed at, from the server'] = opened.steps.pending[0].rightStart;
await press(1, 'Accept');
await sleep(1000);
steps['after accept'] = await evaluate(bars);
await press(0, 'Unaccept');
await sleep(1000);
steps['after unaccept'] = await evaluate(bars);
steps['errors'] = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


def free_port():
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', 0))
        return taken.getsockname()[1]


def answered(url, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                return response.read()
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f'no answer from {url}')


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class InTheBrowser(unittest.TestCase):
    """The server and headless Chrome over the review made() makes."""

    def setUp(self):
        self.made()
        port = free_port()
        self.base = f'http://127.0.0.1:{port}'
        server = subprocess.Popen([sys.executable, str(scratch.code.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        answered(f'{self.base}/')
        self.profile = tempfile.mkdtemp(prefix='chrome-', dir=scratch.home)
        devtools = free_port()
        browser = subprocess.Popen([chrome, '--headless=new', f'--remote-debugging-port={devtools}', f'--user-data-dir={self.profile}',
                                    '--no-first-run', '--no-default-browser-check', '--use-mock-keychain', '--window-size=1400,900', 'about:blank'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(browser.wait)
        self.addCleanup(browser.kill)
        answered(f'http://127.0.0.1:{devtools}/json/version')
        pages = [page for page in json.loads(answered(f'http://127.0.0.1:{devtools}/json/list')) if page['type'] == 'page']
        self.ws = pages[0]['webSocketDebuggerUrl']


class AllInTheBrowser(InTheBrowser):
    def made(self):
        """The review: a.txt with its first two changes accepted, then the second edited again."""
        self.top = repo({'a.txt': 'l1\nl2\nl3\nl4\nl5\nl6\nl7\n', 'b.txt': 'b\n'})
        # And b.txt, changed and accepted whole: reviewed.
        write(self.top, {'b.txt': 'B\n'})
        write(self.top, {'a.txt': 'L1\nl2\nl3\nL4\nl5\nl6\nL7\n'})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        # The first two changes accepted, then the second edited again.
        rv = review.Review(self.session)
        key = next(file['key'] for file in rv.listing()['files'] if file['path'].endswith('/a.txt'))
        b_key = next(file['key'] for file in rv.listing()['files'] if file['path'].endswith('/b.txt'))
        rv.apply(b_key, 'accept', None, scratch.expected(rv, b_key, 'accept'))
        for line in (0, 3):
            rv.apply(key, 'accept', {'leftStart': line, 'leftEnd': line + 1, 'rightStart': line, 'rightEnd': line + 1}, scratch.expected(rv, key, 'accept'))
        # A comment on the accepted text (made in the Accepted tab there was), on its line 4.
        rv.comment({'key': key, 'side': 'base', 'start': 4, 'end': 4, 'quote': 'L4', 'text': 'on the accepted text'})
        write(self.top, {'a.txt': 'L1\nl2\nl3\nL4 again\nl5\nl6\nL7\n'})

    def test_each_change_in_all_says_its_review_and_offers_what_it_comes_to(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        # Reviewed off: what is to review alone, the changes after the accepted text, no word of a review.
        self.assertEqual(steps['reviewed at first'], 'false')
        self.assertEqual([bar[:2] for bar in steps['pending']], [['', 'Accept'], ['', 'Accept']])
        self.assertEqual(steps['thread lines in Pending'], [4])
        # Reviewed on: what each bar says of its review, then its buttons (an action and its ↓, Revise).
        self.assertEqual([bar[:3] for bar in steps['all']], [['Accepted', 'Unaccept', '↓'], ['To review again', 'Accept', '↓'], ['', 'Accept', '↓']])
        self.assertIn('Show since', steps['all'][1])
        # The accepted change's lines are muted, one to review again in full colour, as in Pending all are.
        self.assertEqual([steps['muted in Pending'][kind] for kind in ('added', 'removed')], [0, []])
        self.assertEqual([steps['muted in All'][kind] for kind in ('added', 'removed')], [1, ['l1']])
        self.assertEqual([steps['muted after accept'][kind] for kind in ('added', 'removed')], [1, ['l7']])
        for kind in ('addedColors', 'removedColors'):
            accepted, to_review = steps['muted in All'][kind]
            self.assertEqual((len(accepted), len(to_review)), (1, 1))
            self.assertNotEqual(accepted, to_review)
        self.assertEqual(steps['marks, Diff off'], [False, False, True])
        self.assertEqual(steps['thread lines in All'], [4])
        self.assertEqual(steps['file actions'], ['Accept file', 'Unaccept file'])
        self.assertEqual(steps['after unaccept'][0][:2], ['', 'Accept'])
        self.assertEqual(steps['after accept'][2][:2], ['Accepted', 'Unaccept'])
        # Show since: what changed since alone, as Pending shows it, Reviewed left on; Since goes back.
        self.assertEqual([bar[:2] for bar in steps['since']], [['', 'Accept'], ['', 'Accept']])
        self.assertEqual(steps['reviewed at since'], 'true')
        self.assertEqual(steps['after since'], ['', 'To review again', 'Accepted'])
        self.assertEqual([bar[:2] for bar in steps['pending again']], [['', 'Accept'], ['', 'Accept']])
        # Selected lines in All: Accept on what of them is pending, Unaccept on what is accepted.
        self.assertEqual([word for word in steps['offered at 4 to 7'] if word in ('Accept', 'Unaccept')], ['Accept', 'Unaccept'])
        self.assertEqual(steps['after the selection unaccepted'], ['', '', ''])
        self.assertEqual([word for word in steps['offered at 1'] if word in ('Accept', 'Unaccept')], ['Accept'])
        self.assertEqual(steps['after line 1 accepted'], ['Accepted', '', ''])
        # The open file is listed though Reviewed leaves it out, faded.
        self.assertEqual(steps['rows, Reviewed off'], [['a.txt', False]])
        self.assertEqual(steps['rows, b.txt open'], [['a.txt', False], ['b.txt', True]])

class BigFileInTheBrowser(InTheBrowser):
    def made(self):
        """A file of 12,000 lines, every one changed and accepted, then one edited again: 24,000 lines changed
        since before the review, more than the editor compares, and 2 since the accepted text."""
        self.top = repo({'big.txt': ''.join(f'l{at}\n' for at in range(12000))})
        write(self.top, {'big.txt': ''.join(f'L{at}\n' for at in range(12000))})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        rv = review.Review(self.session)
        key = rv.listing()['files'][0]['key']
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        write(self.top, {'big.txt': ''.join(f'L{at}\n' if at != 5 else 'edited\n' for at in range(12000))})

    def test_a_file_too_changed_to_compare_whole_shows_what_changed_since_the_accepted_text(self):
        """Reviewed on, a file too changed since before the review to compare shows what changed since the
        accepted text, its Since on; Since off compares it whole all the same."""
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(big_driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(len(steps['bars']), 1)
        self.assertTrue(steps['bars'][0].startswith('Accept'), steps['bars'])
        self.assertEqual(steps['note'], '')
        self.assertIn(['Since accept', True], steps['file bar'])
        self.assertIn(['Unaccept file', False], steps['file bar, the whole change'])


class UndoneInTheBrowser(InTheBrowser):
    def made(self):
        """undone.txt, a line added to it and accepted, then taken away again: the file as before the review.
        And other.txt, changed and accepted."""
        self.top = repo({'undone.txt': 'one\ntwo\n', 'other.txt': 'o\n'})
        write(self.top, {'undone.txt': 'one\ntaken\ntwo\n', 'other.txt': 'O\n'})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        rv = review.Review(self.session)
        for file in rv.listing()['files']:
            rv.apply(file['key'], 'accept', None, scratch.expected(rv, file['key'], 'accept'))
        write(self.top, {'undone.txt': 'one\ntwo\n'})

    def test_a_file_whose_accepted_change_was_undone_is_listed_with_reviewed_on(self):
        """Reviewed on, All has nothing of the file: it is listed all the same, its undoing shown, to accept."""
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(undone_driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['rows'], [['other.txt', True, '−1'], ['undone.txt', False, '−1']])
        self.assertEqual(steps['shown'], ['undone.txt', '+0 −1', ['Accept']])
        self.assertTrue(steps['removed lines'])
        self.assertEqual(steps['errors'], [])


class BesideAlikeLinesInTheBrowser(InTheBrowser):
    def made(self):
        """a.txt, paragraphs with a blank line after each: one put in and accepted, then another taken away. Which
        of the blank lines around it a paragraph came or went with, the server and the editor each say their own way."""
        before = [f'line {at}' for at in range(20)] + ['', 'next', '', 'gone', 'gone too', '', 'last', '']
        added = before[:21] + ['added', 'added too', ''] + before[21:]
        self.top = repo({'a.txt': '\n'.join(before)})
        write(self.top, {'a.txt': '\n'.join(added)})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        rv = review.Review(self.session)
        key = rv.listing()['files'][0]['key']
        rv.apply(key, 'accept', None, scratch.expected(rv, key, 'accept'))
        at = added.index('gone')
        write(self.top, {'a.txt': '\n'.join(added[:at] + added[at + 3:])})

    def test_a_paragraph_put_in_or_taken_away_between_blank_lines_says_its_review(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(alike_driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        # The two tell the paragraphs' blank lines apart differently: without that the test shows nothing.
        self.assertNotEqual(steps['added at, in the editor'], steps['added at, from the server'])
        self.assertNotEqual(steps['removed at, in the editor'], steps['removed at, from the server'])
        self.assertEqual([bar[:2] for bar in steps['all']], [['Accepted', 'Unaccept'], ['', 'Accept']])
        # Each takes its own change, and that alone.
        self.assertEqual([bar[:2] for bar in steps['after accept']], [['Accepted', 'Unaccept'], ['Accepted', 'Unaccept']])
        self.assertEqual([bar[:2] for bar in steps['after unaccept']], [['', 'Accept'], ['Accepted', 'Unaccept']])
        self.assertEqual(steps['errors'], [])


if __name__ == '__main__':
    unittest.main()
