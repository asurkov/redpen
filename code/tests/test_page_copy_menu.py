"""The review page in a browser: the doc page's Copy opens its menu under the button, each item its name with a
line under it saying what it is, the doc's path apart from its text; ↓ moves among them, round from the last to
the first; a choice, by Enter or by a click, copies, closes the menu, gives the focus back to Copy and has it
say Copied; Esc closes it too.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket),
with clicks and keys the browser takes as the reader's (Input.dispatchMouseEvent, Input.dispatchKeyEvent), the
clipboard read back as the page wrote it; skipped where either is missing. The server is redpen's own, on a
free port, over the scratch home.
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
// A click at an element's middle, and a key, as the reader's.
const click = async selector => {
  const [x, y] = await evaluate(`(() => { const rect = ${selector}.getBoundingClientRect(); return [rect.left + rect.width / 2, rect.top + rect.height / 2]; })()`);
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
    await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: type === 'mouseMoved' ? 0 : 1 });
  }
};
const keys = { ArrowDown: 40, ArrowUp: 38, Enter: 13, Escape: 27 };
const press = async key => {
  for (const type of ['rawKeyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, key, code: key, windowsVirtualKeyCode: keys[key], ...(key === 'Enter' && type === 'rawKeyDown' ? { text: '\r' } : {}) });
  }
  if (key === 'Enter') {
    await send('Input.dispatchKeyEvent', { type: 'char', key, text: '\r', windowsVirtualKeyCode: 13 });
  }
};
// The menu open, if one is: its place against Copy's, its items and groups, the item with the focus.
const menu = `(() => {
  const menu = document.querySelector('.menu');
  const button = document.querySelector('#copyButton');
  if (!menu) {
    return { isOpen: false, focused: document.activeElement?.id || '', button: button.textContent, expanded: button.getAttribute('aria-expanded') };
  }
  return { isOpen: true, isUnder: menu.getBoundingClientRect().top >= button.getBoundingClientRect().bottom, expanded: button.getAttribute('aria-expanded'),
    items: [...menu.children].map(node => node.tagName === 'HR' ? '—' : [node.querySelector('.label').textContent, node.querySelector('.hint')?.textContent || '']),
    focused: document.activeElement?.closest('.menu') ? document.activeElement.querySelector('.label').textContent : '' };
})()`;
const steps = {};
await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setFocusEmulationEnabled', { enabled: true });
await send('Browser.grantPermissions', { origin: new URL(pageUrl).origin, permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite'] });
await send('Page.navigate', { url: pageUrl });
await until(`(() => { const button = document.querySelector('#copyButton'); return button && !button.hidden && button.offsetWidth > 0; })()`, 'Copy shown');
const opened = async what => {
  await click(`document.querySelector('#copyButton')`);
  return until(`(${menu}).isOpen && document.activeElement.closest('.menu') && ${menu}`, what);
};
steps.opened = await opened('the menu open');
await press('ArrowDown');
steps.down = (await evaluate(menu)).focused;
await press('Enter');
steps.entered = await until(`!(${menu}).isOpen && ${menu}`, 'the menu closed by Enter');
await until(`document.querySelector('#copyButton').classList.contains('copied')`, 'Copy saying Copied');
steps.entered.button = await evaluate(`document.querySelector('#copyButton').textContent`);
steps.entered.toast = await evaluate(`document.querySelector('#toast').textContent`);
steps.entered.clipboard = await evaluate(`navigator.clipboard.readText()`);
await opened('the menu open again');
await press('ArrowUp');
steps.up = (await evaluate(menu)).focused;
await press('ArrowDown');
steps.round = (await evaluate(menu)).focused;
await press('Escape');
steps.escaped = await until(`!(${menu}).isOpen && ${menu}`, 'the menu closed by Esc');
await opened('the menu open a third time');
await click(`document.querySelector('.menu button')`);
steps.clicked = await until(`!(${menu}).isOpen && ${menu}`, 'the menu closed by a click');
steps.clicked.clipboard = await until(`navigator.clipboard.readText().then(text => text.endsWith('c.md') && text)`, 'the path copied');
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class CopyMenuOfADoc(unittest.TestCase):
    def setUp(self):
        self.top = repo({'c.md': '# Doc\n\nIntro.\n'})
        write(self.top, {'c.md': '# Doc\n\nIntro, longer.\n'})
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

    def test_a_choice_copies_and_closes_the_menu_under_copy(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        path = str(pathlib.Path(self.top) / 'c.md')
        opened = steps['opened']
        self.assertEqual((opened['isUnder'], opened['expanded'], opened['focused']), (True, 'true', 'Path'))
        self.assertEqual(opened['items'], [['Path', path.replace(str(scratch.home), '~', 1)], '—',
                                           ['Markdown', 'its links to other docs pointing where those are published'],
                                           ['Formatted text', 'for mail, chat, a Google Doc']])
        self.assertEqual(steps['down'], 'Markdown')
        entered = steps['entered']
        self.assertEqual((entered['focused'], entered['expanded'], entered['button'], entered['toast']),
                         ('copyButton', 'false', 'Copied', 'Copied Markdown'))
        self.assertEqual(entered['clipboard'], '# Doc\n\nIntro, longer.\n')
        self.assertEqual((steps['up'], steps['round']), ('Formatted text', 'Path'))
        self.assertEqual((steps['escaped']['focused'], steps['escaped']['expanded']), ('copyButton', 'false'))
        self.assertEqual(steps['clicked']['clipboard'], path)


if __name__ == '__main__':
    unittest.main()
