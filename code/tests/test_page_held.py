"""The review page in a browser: the open file changed on disk is drawn anew at once unless a comment is being
written over it, when the bar says the file changed; Monaco's Find box, a search typed in it, is not a comment;
Show now draws the file, and a look with nothing new does not bring the bar back; an accept made on the page
under the comment is the user's own doing, drawn at once, in place, with no bar; one made elsewhere is held.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the
scratch home.
"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, unittest, urllib.request

import scratch
from scratch import repo, review, write

chrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
node = shutil.which('node')

# The steps, in the page: {wsUrl, pageUrl, file} on argv, file the changed file on disk; prints {steps} as JSON.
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
// Two looks of the page and more (lookGap), with nothing new on disk.
const quiet = () => sleep(5000);

await send('Page.enable');
await send('Runtime.enable');
await send('Page.navigate', { url: pageUrl });

// The open file's editor, its side on disk; whether the bar shows.
const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('TWO'))`;
const shows = text => `${shown}?.getModel().getValue().includes(${JSON.stringify(text)})`;
const held = `!document.getElementById('held').hidden`;
await until(shows('three'), 'a.txt shown');

// A search typed in Find, its box left open, the keys elsewhere.
await evaluate(`(${shown}.focus(), ${shown}.getAction('actions.find').run(), true)`);
await until(`document.querySelector('#editor .find-widget textarea')`, 'the Find box');
await evaluate(`(document.querySelector('#editor .find-widget textarea').focus(), true)`);
await send('Input.insertText', { text: 'OwnerRemoved' });
await evaluate(`(document.activeElement.blur(), true)`);
steps['find'] = await evaluate(`document.querySelector('#editor .find-widget textarea').value`);

// A change on disk: drawn at once, the bar not shown, the search kept.
writeFileSync(file, 'one\nTWO\nthree\nfour\n');
await until(shows('four'), 'the change drawn under Find');
steps['held under Find'] = await evaluate(held);
await quiet();
steps['held under Find, quiet'] = await evaluate(held);
steps['find kept'] = await evaluate(`document.querySelector('#editor .find-widget textarea')?.value`);

// A comment being written: a change on disk is held back, and the bar says so.
await until(`(() => { const button = document.querySelector('#editor button[title$="(r)"]'); button?.click(); return Boolean(button); })()`, "the change's comment button");
const box = `document.querySelector('#editor .commentWidget textarea')`;
await until(`Boolean(${box})`, 'the comment box');
await evaluate(`(() => { const input = ${box}; input.focus(); input.value = 'half a thought'; input.dispatchEvent(new Event('input')); return true; })()`);
writeFileSync(file, 'one\nTWO\nthree\nfour\nfive\n');
await until(held, 'the bar under a comment');
steps['drawn under a comment'] = await evaluate(shows('five'));

// Show now draws it, the box kept; looks with nothing new leave the bar away.
await evaluate(`(document.querySelector('#held button').click(), true)`);
await until(shows('five'), 'the change drawn by Show now');
steps['held after Show now'] = await evaluate(held);
await quiet();
steps['held after Show now, quiet'] = await evaluate(held);
steps['box kept'] = await evaluate(`${box}?.value`);

// The file accepted whole under the comment, the user's own doing: drawn at once, in place (the text it shows
// is the one shown before), no bar; it leaves Pending, and stays shown as it is while the comment is written.
await evaluate(`(window.acceptedModel = ${shown}.getModel(), true)`);
await evaluate(`([...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Accept file').click(), true)`);
await until(`document.getElementById('toast').textContent.startsWith('Accepted')`, 'the accept done');
steps['held at the accept'] = await evaluate(held);
await quiet();
steps['held after the accept, quiet'] = await evaluate(held);
steps['drawn in place at the accept'] = await evaluate(`monaco.editor.getEditors().some(editor => editor.getModel() === acceptedModel)`);
steps['box kept after the accept'] = await evaluate(`${box}?.value`);

// A real change after it: held, and the bar says so.
writeFileSync(file, 'one\nTWO\nthree\nfour\nfive\nsix\n');
steps['held at a change after'] = await until(held, 'the bar at a change after the accept').catch(() => false);
steps['drawn under the comment after'] = await evaluate(shows('six'));

// Accepted whole from elsewhere (the mod's Accept all) under the comment: it leaves Pending, which holds it; Show
// now draws it as it is, out of that view, and looks with nothing new leave the bar away.
await evaluate(`(document.querySelector('#held button').click(), true)`);
// Either side may hold TWO once it is accepted: any of the editors shows six.
await until(`document.getElementById('held').hidden && monaco.editor.getEditors().some(editor => editor.getModel()?.getValue().includes('six'))`, 'six drawn by Show now');
const { origin, pathname } = new URL(pageUrl);
await fetch(`${origin}/code/api/${pathname.split('/').at(-2)}/accept-all`, { method: 'POST', body: '{}', headers: { 'Content-Type': 'application/json', Origin: origin } });
steps['held at an accept from elsewhere'] = await until(held, 'the bar after an accept from elsewhere').catch(() => false);
await evaluate(`(document.querySelector('#held button').click(), true)`);
await until(`document.getElementById('held').hidden`, 'the bar gone at Show now');
await quiet();
steps['held after Show now of the accepted, quiet'] = await evaluate(held);
steps['box kept after Show now of the accepted'] = await evaluate(`${box}?.value`);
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
class HeldDrawingInTheBrowser(unittest.TestCase):
    def setUp(self):
        self.top = repo({'a.txt': 'one\ntwo\nthree\n', 'b.txt': 'b\n'})
        write(self.top, {'a.txt': 'one\nTWO\nthree\n', 'b.txt': 'B\n'})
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

    def test_a_search_in_find_holds_nothing_back_and_a_look_with_nothing_new_brings_no_bar(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', str(self.top / 'a.txt')],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['find'], 'OwnerRemoved')
        # Find's text is a search, not a comment: the change is drawn, no bar.
        self.assertFalse(steps['held under Find'])
        self.assertFalse(steps['held under Find, quiet'])
        self.assertEqual(steps['find kept'], 'OwnerRemoved')
        # A comment being written holds the change back.
        self.assertFalse(steps['drawn under a comment'])
        self.assertFalse(steps['held after Show now'])
        self.assertFalse(steps['held after Show now, quiet'])
        self.assertEqual(steps['box kept'], 'half a thought')
        # Accepted whole by the user, the file left Pending: drawn there at once, in place, and the bar stays
        # away till the file changes again.
        self.assertFalse(steps['held at the accept'])
        self.assertFalse(steps['held after the accept, quiet'])
        self.assertTrue(steps['drawn in place at the accept'])
        self.assertEqual(steps['box kept after the accept'], 'half a thought')
        self.assertTrue(steps['held at a change after'])
        self.assertFalse(steps['drawn under the comment after'])
        # Accepted whole from elsewhere: held; Show now draws it out of Pending, and the bar stays away.
        self.assertTrue(steps['held at an accept from elsewhere'])
        self.assertFalse(steps['held after Show now of the accepted, quiet'])
        self.assertEqual(steps['box kept after Show now of the accepted'], 'half a thought')


if __name__ == '__main__':
    unittest.main()
