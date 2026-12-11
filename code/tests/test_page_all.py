"""The review page in a browser: Reviewed off shows what is still to review; on, everything, the file before the
review against the file now, each change of a file accepted in part with what its review comes to, from what of
its lines was accepted and what is pending: Accepted with Unaccept, Accept for one to review, To review again with
Accept and Show since for one edited after it was accepted. Show since shows what changed since alone and Since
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
const click = (barIndex, word) => evaluate(`([...document.querySelectorAll('#editor .changeBar')][${barIndex}].querySelectorAll('button').values().find(button => button.textContent === ${JSON.stringify(word)}).click(), true)`);
// Reviewed off at first: Pending, what is still to review alone, the accepted text on the left.
await until(`document.querySelectorAll('#editor .changeBar').length === 2`, 'Pending drawn');
steps['pending'] = await barsRead();
steps['reviewed at first'] = await evaluate(`document.getElementById('reviewedButton').getAttribute('aria-pressed')`);
// The thread on the accepted text's line 4 stands on the file's line 4, where it quotes L4.
const commented = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('L7')).getModel().getAllDecorations().filter(mark => /commentedLine/.test(mark.options.className || '')).map(mark => mark.range.startLineNumber)`;
steps['thread lines in Pending'] = await until(`(${commented}).length && ${commented}`, 'the thread in Pending');

// Reviewed on: everything, each change with what its review comes to.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.querySelectorAll('#editor .changeBar').length === 3 && document.querySelector('#editor .changeBar .said')`, "All's three changes");
steps['all'] = await barsRead();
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

// Show since on the one to review again: what changed since alone, the first change, unaccepted, there too;
// Reviewed stays on, and Since goes back to the whole change.
const sinceShown = `[...document.querySelectorAll('#fileActions button')].some(button => button.textContent === 'Since')`;
await click(1, 'Show since');
await until(`${sinceShown} && document.querySelectorAll('#editor .changeBar').length === 2`, 'what changed since');
steps['since'] = await barsRead();
steps['reviewed at since'] = await evaluate(`document.getElementById('reviewedButton').getAttribute('aria-pressed')`);
await evaluate(`([...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Since').click(), true)`);
await until(`!${sinceShown} && document.querySelectorAll('#editor .changeBar').length === 3`, 'the whole change again');
steps['after since'] = (await barsRead()).map(bar => bar[0]);

// Reviewed off again: Pending, what is to review, the last change accepted out of it.
await evaluate(`(document.getElementById('reviewedButton').click(), true)`);
await until(`document.getElementById('reviewedButton').getAttribute('aria-pressed') === 'false' && document.querySelectorAll('#editor .changeBar').length === 2`, 'Pending again');
steps['pending again'] = await barsRead();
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
class AllInTheBrowser(unittest.TestCase):
    def setUp(self):
        self.top = repo({'a.txt': 'l1\nl2\nl3\nl4\nl5\nl6\nl7\n'})
        write(self.top, {'a.txt': 'L1\nl2\nl3\nL4\nl5\nl6\nL7\n'})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        # The first two changes accepted, then the second edited again.
        rv = review.Review(self.session)
        key = next(file['key'] for file in rv.listing()['files'] if file['path'].endswith('/a.txt'))
        for line in (0, 3):
            rv.apply(key, 'accept', {'leftStart': line, 'leftEnd': line + 1, 'rightStart': line, 'rightEnd': line + 1}, scratch.expected(rv, key, 'accept'))
        # A comment on the accepted text (made in the Accepted tab there was), on its line 4.
        rv.comment({'key': key, 'side': 'base', 'start': 4, 'end': 4, 'quote': 'L4', 'text': 'on the accepted text'})
        write(self.top, {'a.txt': 'L1\nl2\nl3\nL4 again\nl5\nl6\nL7\n'})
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
        self.assertEqual(steps['thread lines in All'], [4])
        self.assertEqual(steps['file actions'], ['Accept file', 'Unaccept file'])
        self.assertEqual(steps['after unaccept'][0][:2], ['', 'Accept'])
        self.assertEqual(steps['after accept'][2][:2], ['Accepted', 'Unaccept'])
        # Show since: what changed since alone, as Pending shows it, Reviewed left on; Since goes back.
        self.assertEqual([bar[:2] for bar in steps['since']], [['', 'Accept'], ['', 'Accept']])
        self.assertEqual(steps['reviewed at since'], 'true')
        self.assertEqual(steps['after since'], ['', 'To review again', 'Accepted'])
        self.assertEqual([bar[:2] for bar in steps['pending again']], [['', 'Accept'], ['', 'Accept']])

if __name__ == '__main__':
    unittest.main()
