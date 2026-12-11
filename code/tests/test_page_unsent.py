"""The review page in a browser: a comment written and not sent is kept as it is typed, comes back in its
place when its file is opened again or the page is loaded again, and reaches no one till it is sent.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the
scratch home.
"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, unittest, urllib.request

import scratch
from scratch import repo, review, write

chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
node = shutil.which('node')

# The steps, in the page: {wsUrl, pageUrl} on argv; prints {posts, steps} as JSON. posts: every request the
# page made that was not a GET, by its path, from the page's load on.
driver = r"""
const [wsUrl, pageUrl] = process.argv.slice(2);
const ws = new WebSocket(wsUrl);
let id = 0;
const pending = new Map();
// The page's errors, said with a step that times out.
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
const started = Date.now();
const until = async (expression, what, ms = 20000) => {
  const end = Date.now() + ms;
  process.stderr.write(`${Date.now() - started} ms: ${what}\n`);
  while (Date.now() < end) {
    const value = await evaluate(expression).catch(() => null);
    if (value) {
      return value;
    }
    await sleep(100);
  }
  throw new Error(`timed out: ${what}${errors.length ? `; the page's errors: ${errors.join(' | ')}` : ''}`);
};
const steps = [];
const step = (name, value) => steps.push([name, value]);

await send('Page.enable');
await send('Runtime.enable');
// Every request but a GET, kept across loads of the page.
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  const posts = JSON.parse(sessionStorage.getItem('testPosts') || '[]');
  const fetched = window.fetch;
  window.fetch = (url, options) => {
    if ((options?.method || 'GET') !== 'GET') {
      posts.push(new URL(String(url), location.href).pathname);
      sessionStorage.setItem('testPosts', JSON.stringify(posts));
    }
    return fetched(url, options);
  };
  window.testPosts = () => posts;
` });
await send('Page.navigate', { url: pageUrl });

const rows = `[...document.querySelectorAll('#list button.file')]`;
const open = name => `(${rows}.find(row => row.querySelector('.name')?.textContent === ${JSON.stringify(name)})?.click(), true)`;
const chosen = name => `document.querySelector('#list button.file.chosen .name')?.textContent === ${JSON.stringify(name)}`;
const box = `document.querySelector('#editor .commentWidget textarea')`;
const reply = `document.querySelector('#editor .thread textarea')`;
const typeIn = (field, text) => until(`(() => { const input = ${field}; if (!input) return false; input.value = ${JSON.stringify(text)}; input.dispatchEvent(new Event('input')); return true; })()`, `typing ${text}`);
const kept = `JSON.parse(localStorage.getItem('redpenUnsent' + location.pathname) || '{}')`;
const keptTexts = `Object.values(${kept}).map(entry => [entry.kind, entry.text])`;

// A comment on a.txt's change, typed and not sent.
await until(`${rows}.length >= 2`, 'the files listed');
await evaluate(open('a.txt'));
await until(chosen('a.txt'), 'a.txt open');
const clicked = selector => `(() => { const button = document.querySelector(${JSON.stringify(selector)}); button?.click(); return Boolean(button); })()`;
// Clicked again till a box stays: a click while the file is still being drawn is drawn over.
await until(`Boolean(${box}) || (${clicked('#editor button[title$="(r)"]')}, false)`, 'the comment box');
await typeIn(box, 'half a thought');
step('kept as typed', await evaluate(keptTexts));

// A second one, on the whole file: the first box closes, its lines marked, and its chip opens it again.
const chip = `document.querySelector('#editor .unsentChip')`;
await until(`(() => { const button = [...document.querySelectorAll('#fileActions button')].find(button => /^(Revise|Comment)$/.test(button.textContent)); button?.click(); return Boolean(button); })()`, "the file bar's Revise");
await until(`${box} && !${box}.value`, 'the whole file box');
await typeIn(box, 'on the whole file');
// Its words are its hover's: the chip says what it is (page.css).
// The editor draws spaces as no-break ones.
const chipAt = `(() => { const at = ${chip}; return at && at.closest('.view-line')?.textContent.replace(/\\u00a0/g, ' '); })()`;
step('marked', await until(chipAt, 'the first marked'));
const { x, y } = await until(`(() => { const r = ${chip}.getBoundingClientRect(); return r.width ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null; })()`, "the chip's place");
for (const type of ['mousePressed', 'mouseReleased']) {
  await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
}
step('chip opened', await until(`${box}?.value === 'half a thought' && ${chipAt}`, 'the first open again, the second marked'));
// The second let go from the strip's list: its mark goes.
await until(`(() => { const row = [...document.querySelectorAll('#waitingList li.unsent')].find(row => row.textContent.includes('whole file')); row?.querySelector('button[title^="Discard"]').click(); return Boolean(row); })()`, "the strip's ✕");
step('marks left', await until(`!${chip} && 'none'`, 'no mark'));

// Another file, and back: the box is open again with it.
await evaluate(open('b.txt'));
await until(`${chosen('b.txt')} && !${box}`, 'b.txt open, no box');
await evaluate(open('a.txt'));
step('back on a.txt', await until(`${box}?.value`, 'the box again'));

// The page loaded again: the same.
await send('Page.reload');
await sleep(500);
await until(`${rows}.length >= 2`, 'the files listed again');
await evaluate(open('a.txt'));
step('after a load', await until(`${box}?.value`, 'the box after a load'));
step('posts before sending', await evaluate('testPosts()'));

// Sent: it leaves what is kept, once the server took it.
await evaluate(`(() => { const input = ${box}; input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true; })()`);
await until(`document.querySelector('#editor .thread') && !${box}`, 'the comment sent, its thread shown');
step('kept after sending', await until(`(() => { const left = ${keptTexts}; return left.length ? null : left; })()`, 'nothing kept after sending', 5000).catch(() => evaluate(keptTexts)));

// A reply in b.txt's thread, typed and not sent, through another file and back.
await evaluate(open('b.txt'));
await until(chosen('b.txt'), 'b.txt open');
await until(`Boolean(${reply}) || ((() => [...document.querySelectorAll('#editor .thread button')].find(button => button.textContent === 'Reply')?.click())(), false)`, 'the reply box');
await typeIn(reply, 'and another');
await evaluate(open('a.txt'));
await until(`${chosen('a.txt')} && !${reply}`, 'a.txt open, no reply');
await evaluate(open('b.txt'));
step('reply back', await until(`${reply}?.value`, 'the reply again'));
step('unsent listed', await until(`[...document.querySelectorAll('#waitingList li.unsent .text')].map(row => row.textContent).join('|')`, 'the strip lists it'));

// Cancel lets it go.
await evaluate(`[...document.querySelectorAll('#editor .thread button')].find(button => button.textContent === 'Cancel').click()`);
step('kept after Cancel', await evaluate(keptTexts));

// The comment sent on a.txt, not yet taken, reworded and not saved: the page loaded again opens it as it was left.
const edited = `document.querySelector('#editor .thread textarea[data-draft]')`;
await evaluate(open('a.txt'));
await until(chosen('a.txt'), 'a.txt open again');
await until(`Boolean(${edited}) || ((() => [...document.querySelectorAll('#editor .thread button')].find(button => button.textContent === 'Edit')?.click())(), false)`, 'the rewording box');
await typeIn(edited, 'a whole thought');
await send('Page.reload');
await sleep(500);
await until(`${rows}.length >= 2`, 'the files listed after rewording');
await evaluate(open('a.txt'));
step('rewording after a load', await until(`${edited}?.value`, 'the rewording box after a load'));
await evaluate(`[...document.querySelectorAll('#editor .thread button')].find(button => button.textContent === 'Cancel').click()`);
step('kept after the rewording is cancelled', await evaluate(keptTexts));

// Under a rendered doc: a box closed is not followed by the doc's other one, which opens again with the doc.
const frame = `document.querySelector('#renderedDoc').contentDocument`;
const docBox = `(${frame}?.querySelector('.threads textarea') || document.querySelector('#renderedThreads textarea'))`;
const docButton = word => `[...${frame}?.querySelectorAll('button') || [], ...document.querySelectorAll('#renderedThreads button')].find(button => button.textContent === ${JSON.stringify(word)})`;
await evaluate(open('c.md'));
await until(chosen('c.md'), 'c.md open');
await until(`!document.querySelector('#rendered').hidden || ((window.toggled ||= (document.querySelector('button[title^="Rendered:"]').click(), true)), false)`, 'c.md rendered');
await until(`Boolean(${docBox}) || (${docButton('Revise')}?.click(), false)`, "the doc's comment box");
await typeIn(docBox, 'doc one');
await until(`(() => { const button = [...document.querySelectorAll('#fileActions button')].find(button => /^(Revise|Comment)$/.test(button.textContent)); button?.click(); return Boolean(button); })()`, "c.md's Revise");
await until(`${docBox} && !${docBox}.value`, 'the whole doc box');
await typeIn(docBox, 'doc two');
await evaluate(`${docButton('Cancel')}.click()`);
await sleep(2500);
step('doc after Cancel', await evaluate(`${docBox}?.value ?? 'none'`));
await evaluate(open('a.txt'));
await until(chosen('a.txt'), 'a.txt open from the doc');
await evaluate(open('c.md'));
step('doc back', await until(`${docBox}?.value`, "the doc's box again"));
await evaluate(`${docButton('Cancel')}.click()`);

// An overview item's box, through a load of the page.
const itemBox = `document.querySelector('#outline .item textarea')`;
const itemButton = word => `[...document.querySelectorAll('#outline .item button')].find(button => button.textContent === ${JSON.stringify(word)})`;
const showOverview = `!document.querySelector('#overview').hidden || ((window.overviewOpened ||= (document.querySelector('#overviewButton').click(), true)), false)`;
await until(showOverview, 'the overview');
await until(`Boolean(${itemBox}) || (${itemButton('Revise')}?.click(), false)`, "the item's box");
await typeIn(itemBox, 'item wip');
step('item kept', await evaluate(keptTexts));
await send('Page.reload');
await sleep(500);
await until(`${rows}.length >= 2`, 'the files listed with the item written');
await until(showOverview, 'the overview after a load');
step('item after a load', await until(`${itemBox}?.value`, "the item's box after a load"));
await evaluate(`${itemButton('Cancel')}.click()`);
step('kept at the end', await evaluate(keptTexts));
step('posts', await evaluate('testPosts()'));
console.log(JSON.stringify({ steps: Object.fromEntries(steps) }));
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
                return json.loads(response.read())
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f'no answer from {url}')


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class UnsentCommentsInTheBrowser(unittest.TestCase):
    def setUp(self):
        # a.txt's change far enough down that a box at its top, which stands over the lines under it, leaves it in sight.
        lines = [f'line {n}' for n in range(1, 31)]
        self.top = repo({'a.txt': '\n'.join(lines) + '\n', 'b.txt': 'alpha\nbeta\n', 'c.md': '# Doc\n\nFirst part.\n\nSecond part.\n'})
        lines[19] = 'LINE 20'
        write(self.top, {'a.txt': '\n'.join(lines) + '\n', 'b.txt': 'alpha\nBETA\n', 'c.md': '# Doc\n\nFirst part, changed.\n\nSecond part.\n'})
        self.session = review.git_review(str(self.top), 'HEAD', '')
        # A thread on b.txt that Claude answered, which takes a reply.
        rv = review.Review(self.session)
        keys = {file['path'].rsplit('/', 1)[-1]: file['key'] for file in rv.listing()['files']}
        asked = rv.comment({'key': keys['b.txt'], 'side': 'disk', 'start': 2, 'end': 2, 'quote': 'BETA', 'text': 'Why capitals?'})
        rv.post(review.shared('channel'))
        self.assertTrue(rv.answer(asked['id'], 'For the test.'))
        # An overview of one item, which takes a comment of its own.
        rv.set_outline({'items': [{'title': 'Capitals', 'blocks': [{'path': f'{self.top}/b.txt', 'start': 2, 'end': 2}]}]})
        port = free_port()
        self.base = f'http://127.0.0.1:{port}'
        self.server = subprocess.Popen([sys.executable, str(scratch.code.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Killed, then waited for (cleanups run last first).
        self.addCleanup(self.server.wait)
        self.addCleanup(self.server.kill)
        self._wait_server()
        self.profile = tempfile.mkdtemp(prefix='chrome-', dir=scratch.home)
        devtools = free_port()
        self.chrome = subprocess.Popen([chrome, '--headless=new', f'--remote-debugging-port={devtools}', f'--user-data-dir={self.profile}',
                                        '--no-first-run', '--no-default-browser-check', '--use-mock-keychain', '--window-size=1400,900', 'about:blank'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.chrome.wait)
        self.addCleanup(self.chrome.kill)
        answered(f'http://127.0.0.1:{devtools}/json/version')
        pages = [page for page in answered(f'http://127.0.0.1:{devtools}/json/list') if page['type'] == 'page']
        self.ws = pages[0]['webSocketDebuggerUrl']

    def _wait_server(self):
        end = time.time() + 20
        while time.time() < end:
            try:
                urllib.request.urlopen(f'{self.base}/', timeout=2).read()
                return
            except OSError:
                time.sleep(0.2)
        raise AssertionError('the server did not start')

    def test_a_comment_typed_and_not_sent_survives_another_file_and_a_load_and_reaches_no_one(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        page = f'{self.base}/code/s/{self.session}/'
        ran = subprocess.run([node, str(script), self.ws, page], capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['kept as typed'], [['lines', 'half a thought']])
        # Marked at the line each is on: the change's, then the file's first.
        self.assertEqual(steps['marked'], 'LINE 20')
        self.assertEqual(steps['chip opened'], 'line 1')
        self.assertEqual(steps['marks left'], 'none')
        self.assertEqual(steps['back on a.txt'], 'half a thought')
        self.assertEqual(steps['after a load'], 'half a thought')
        # Nothing went to the server while it was only typed: no request but the list's own (/folders, which
        # folders are open).
        self.assertEqual([path for path in steps['posts before sending'] if not path.endswith('/folders')], [])
        self.assertEqual(steps['kept after sending'], [])
        self.assertEqual(steps['reply back'], 'and another')
        self.assertIn('and another', steps['unsent listed'])
        self.assertEqual(steps['kept after Cancel'], [])
        self.assertEqual(steps['rewording after a load'], 'a whole thought')
        self.assertEqual(steps['kept after the rewording is cancelled'], [])
        self.assertEqual((steps['doc after Cancel'], steps['doc back']), ('none', 'doc one'))
        self.assertEqual((steps['item kept'], steps['item after a load']), ([['item', 'item wip']], 'item wip'))
        self.assertEqual(steps['kept at the end'], [])
        # Sent, the one comment went, the reply never did.
        self.assertEqual([path for path in steps['posts'] if path.endswith('/comment')], [f'/code/api/{self.session}/comment'])
        self.assertEqual([comment['text'] for comment in review.Review(self.session).comments()], ['half a thought'])


if __name__ == '__main__':
    unittest.main()
