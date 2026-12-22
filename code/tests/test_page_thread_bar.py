"""The review page in a browser: a thread on a line within a change stands under the change's bar, not between
the change's lines; so a change rewritten longer on disk under a thread at its first line keeps its lines together
and Accept right under them, as the agent's rewrites of a commented line do. A thread on a line outside any change
stays under its own line, and so does one in a new file, which is all one change.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. The server is redpen's own, on a free port, over the scratch home.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
from scratch import repo, review, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl, file, rewritten} on argv; prints {steps} as JSON.
driver = r"""
import { writeFileSync } from 'node:fs';
const [wsUrl, pageUrl, file, rewritten] = process.argv.slice(2);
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
const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('NEW'))`;
await until(`Boolean(${shown})`, 'a.h shown');
const api = `'../../api/' + location.pathname.split('/')[3]`;
const key = await evaluate(`fetch(${api} + '/files').then(r => r.json()).then(listing => listing.files.find(file => !file.isNew).key)`);
// A thread on the changed line, and one on a line no change has.
const ask = (line, quote, text) => evaluate(`fetch(${api} + '/comment', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ key: ${JSON.stringify(key)}, side: 'disk', start: ${line}, end: ${line}, quote: ${JSON.stringify(quote)}, text: ${JSON.stringify(text)}, ask: true }) }).then(r => r.json())`);
await ask(63, 'NEW 63', 'On the change?');
await ask(90, 'LINE 90', 'Elsewhere?');
await until(`document.querySelectorAll('#editor .view-zones .thread').length === 2`, 'the threads');
// Where each stands: what is drawn after a line pushes the next one down by its height.
const layout = `(() => {
  const editor = ${shown};
  const gap = line => editor.getTopForLineNumber(line + 1) - editor.getTopForLineNumber(line) - editor.getOption(monaco.editor.EditorOption.lineHeight);
  editor.revealLineNearTop(60);
  const bar = document.querySelector('#editor .changeBar');
  return { gaps: Object.fromEntries([62, 63, 64, 65, 66, 67, 89, 90, 92, 93].map(line => [line, gap(line)])), bar: bar?.textContent, isBarShown: Boolean(bar) && getComputedStyle(bar).visibility === 'visible' };
})()`;
await sleep(500);
steps.oneLine = await evaluate(layout);
// The agent rewrites the changed line as four.
writeFileSync(file, rewritten);
await until(`${shown}.getModel().getValue().includes('NEW 66')`, 'the rewrite drawn');
await sleep(1000);
steps.rewritten = await evaluate(layout);
// A new file, all one change: a thread stands under its own line, the bar under the file's last.
const fresh = await evaluate(`fetch(${api} + '/files').then(r => r.json()).then(listing => listing.files.find(file => file.isNew).key)`);
await evaluate(`fetch(${api} + '/comment', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ key: ${JSON.stringify(fresh)}, side: 'disk', start: 5, end: 5, quote: 'FRESH 5', text: 'In a new file?', ask: true }) }).then(r => r.json())`);
await evaluate(`[...document.querySelectorAll('span.name')].find(name => name.textContent.trim() === 'fresh.h').click()`);
const freshShown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('FRESH'))`;
await until(`Boolean(${freshShown}) && document.querySelectorAll('#editor .view-zones .thread').length === 1 && document.querySelector('#editor .changeBar')`, 'fresh.h and its thread');
await sleep(1000);
steps.fresh = await evaluate(`(() => {
  const editor = ${freshShown};
  const gap = line => editor.getTopForLineNumber(line + 1) - editor.getTopForLineNumber(line) - editor.getOption(monaco.editor.EditorOption.lineHeight);
  return Object.fromEntries([4, 5, 6, 19].map(line => [line, gap(line)]));
})()`);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class ThreadUnderTheBar(unittest.TestCase):
    def setUp(self):
        self.lines = [f'LINE {n}' for n in range(1, 121)]
        self.top = repo({'a.h': self.text(63)})
        write(self.top, {'a.h': self.text(63, 'NEW 63')})
        write(self.top, {'fresh.h': ''.join(f'FRESH {n}\n' for n in range(1, 21))})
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

    def text(self, line, *new):
        """The lines, line put in place of new ones where given."""
        return '\n'.join(self.lines[:line - 1] + list(new or [self.lines[line - 1]]) + self.lines[line:]) + '\n'

    def test_a_thread_within_a_change_stands_under_its_bar_as_the_change_grows(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        rewritten = self.text(63, 'NEW 63', 'NEW 64', 'NEW 65', 'NEW 66')
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', str(self.top / 'a.h'), rewritten],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        # One line changed: its bar, then its thread, under it.
        one = steps['oneLine']
        self.assertTrue(one['isBarShown'])
        self.assertIn('Accept', one['bar'])
        self.assertGreater(one['gaps']['63'], 60)
        self.assertGreater(one['gaps']['90'], 20)
        # Four lines now: kept together, the bar and the thread under the last; the thread elsewhere under its line.
        four = steps['rewritten']
        self.assertTrue(four['isBarShown'])
        self.assertIn('Accept', four['bar'])
        self.assertEqual([four['gaps'][str(line)] for line in (63, 64, 65)], [0, 0, 0], four)
        self.assertGreater(four['gaps']['66'], 60)
        self.assertEqual(four['gaps']['67'], 0)
        # LINE 90 is line 93 now.
        self.assertEqual(four['gaps']['92'], 0)
        self.assertGreater(four['gaps']['93'], 20)
        fresh = steps['fresh']
        self.assertGreater(fresh['5'], 20, fresh)
        self.assertEqual([fresh[line] for line in ('4', '6', '19')], [0, 0, 0], fresh)


if __name__ == '__main__':
    unittest.main()
