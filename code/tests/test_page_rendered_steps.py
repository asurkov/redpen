"""The review page in a browser: in a rendered doc, a thread's › and ‹ step to the next and the previous thread
and show it open, in sight, where both threads are on one change of several blocks: the box of threads drawn anew
by the step takes the button pressed with it, and the click that reaches the doc then is no click on the doc.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket),
with clicks the browser takes as the reader's (Input.dispatchMouseEvent), whose listeners each run with the
promises before settled; skipped where either is missing. The server is redpen's own, on a free port, over the
scratch home.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
from scratch import repo, review, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl} on argv; prints {steps} as JSON.
driver = r"""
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
await until(`document.querySelectorAll('#list button.file').length >= 1`, 'the file listed');
const api = `'../../api/' + location.pathname.split('/')[3]`;
const key = await evaluate(`fetch(${api} + '/files').then(r => r.json()).then(listing => listing.files[0].key)`);
const ask = (line, quote, text) => evaluate(`fetch(${api} + '/comment', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ key: ${JSON.stringify(key)}, side: 'disk', start: ${line}, end: ${line}, quote: ${JSON.stringify(quote)}, text: ${JSON.stringify(text)}, ask: true }) }).then(r => r.json())`);
await ask(5, 'First added part.', 'On the first?');
await ask(9, 'Third added part.', 'On the third?');
// The reload is answered before the page goes: the file still listed in the page before is not the one to click.
await evaluate(`(window.isBeforeReload = true)`);
await send('Page.reload');
await until(`!window.isBeforeReload && document.querySelectorAll('#list button.file').length >= 1`, 'the file listed again');
await evaluate(`document.querySelector('#list button.file').click()`);
// Rendered is turned on only where the file shows in another view: a review of docs alone shows them rendered
// already, and a press while that render is under way would turn it off.
const renderedButton = `document.querySelector('#fileActions button[title^="Rendered:"][aria-pressed]')`;
await until(renderedButton, 'the views offered');
await until(`!document.querySelector('#rendered').hidden || (${renderedButton}.getAttribute('aria-pressed') === 'false'
  && (window.toggled ||= (${renderedButton}.click(), true)), false)`, 'the doc rendered');
const frame = `document.querySelector('#renderedDoc').contentDocument`;
// The thread shown in the doc: its lines, its place, and whether it is in sight.
const shownThread = `(() => {
  const box = ${frame}.querySelector('.threads');
  const rect = box?.getBoundingClientRect();
  return box ? { title: box.querySelector('.threadSteps')?.parentElement?.textContent.match(/On lines? [0-9–]+/)?.[0], place: box.querySelector('.stepPlace')?.textContent,
    isInSight: rect.top >= 0 && rect.top < ${frame}.defaultView.innerHeight } : null;
})()`;
await evaluate(`document.querySelector('#nextThread').click()`);
steps.first = await until(`(${shownThread})?.place === '1 of 2' && ${shownThread}`, 'the first thread stepped to');
// A press of the thread's own button, as the reader's: at its middle, through the frame, once the doc has
// stopped scrolling to the thread; none where the doc shows no thread.
const press = async label => {
  const middle = `(() => {
    const at = document.querySelector('#renderedDoc').getBoundingClientRect();
    const button = [...${frame}.querySelectorAll('.threads .threadSteps button')].find(button => button.textContent === ${JSON.stringify(label)});
    const rect = button?.getBoundingClientRect();
    return rect ? [at.left + rect.left + rect.width / 2, at.top + rect.top + rect.height / 2] : [];
  })()`;
  let [x, y] = [];
  for (let last = ''; ; await sleep(200)) {
    [x, y] = await evaluate(middle);
    if (x === undefined) {
      return;
    }
    if (`${x},${y}` === last) {
      break;
    }
    last = `${x},${y}`;
  }
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
    await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: type === 'mouseMoved' ? 0 : 1 });
  }
  await sleep(1000);
};
await press('›');
steps.next = await evaluate(shownThread);
await press('‹');
steps.previous = await evaluate(shownThread);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class StepsFromAThreadInARenderedDoc(unittest.TestCase):
    def setUp(self):
        self.top = repo({'c.md': '# Doc\n\nIntro.\n\nEnd.\n'})
        # Three paragraphs added together: one change of three blocks.
        write(self.top, {'c.md': '# Doc\n\nIntro.\n\nFirst added part.\n\nSecond added part.\n\nThird added part.\n\nEnd.\n'})
        self.session = review.git_review(str(self.top), 'HEAD', '')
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

    def test_a_threads_steps_show_the_next_and_the_previous_thread_on_the_same_change(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        self.assertEqual(steps['first']['title'], 'On line 5')
        self.assertEqual(steps['next'], {'title': 'On line 9', 'place': '2 of 2', 'isInSight': True})
        self.assertEqual(steps['previous'], {'title': 'On line 5', 'place': '1 of 2', 'isInSight': True})


if __name__ == '__main__':
    unittest.main()
