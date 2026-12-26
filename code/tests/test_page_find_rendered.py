"""The review page in a browser: Cmd+F (Ctrl+F where there is no Cmd) in a doc shown rendered opens the page's own
Find, with the keys in the page or in the doc, and the browser's does not get the key. It finds, counts, marks and
goes to the doc's text as it reads now, over what is struck out in it, and what is struck out, in Diff, Before and
After, and leaves the doc's markup as it was.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket),
with keys and clicks the browser takes as the reader's (Input.dispatchKeyEvent, dispatchMouseEvent); skipped where
either is missing. The server is redpen's own, on a free port, over the scratch home.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
from scratch import repo, review, write
from test_page_held import answered, chrome, free_port, node

filler = ''.join(f'Paragraph {number} says nothing of it.\n\n' for number in range(1, 41))
# Longer than the words of a removed block that shows open: it starts folded.
removed_block = 'A purse nobody holds. ' + 'Its words go on. ' * 60
before_text = f'# Doc\n\nRun the [store max rate of pay](#pay) algorithm with *rate* as a string.\n\n{filler}{removed_block}\n\nThe last line.\n'
after_text = (f'# Doc\n\nRun the [store wallet connection](#pay) algorithm with *rate* as a string.\n\n{filler}'
              'After the [previous step](#step) no `wallet` is\nconnected.\n\nThe last line.\n')

# The steps, in the page: {wsUrl, pageUrl, file, changedText} on argv; prints {steps} as JSON.
driver = r"""
import { writeFileSync } from 'node:fs';
const [wsUrl, pageUrl, file, changedText] = process.argv.slice(2);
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
await evaluate(`document.querySelector('#list button.file').click()`);
// Rendered is turned on only where the file shows in another view: a review of docs alone shows them rendered
// already, and a press while that render is under way would turn it off.
const renderedButton = `document.querySelector('#fileActions button[title^="Rendered:"][aria-pressed]')`;
await until(renderedButton, 'the views offered');
await until(`!document.querySelector('#rendered').hidden || (${renderedButton}.getAttribute('aria-pressed') === 'false'
  && (window.toggled ||= (${renderedButton}.click(), true)), false)`, 'the doc rendered');
const frame = `document.querySelector('#renderedDoc')`;
await until(`${frame}.contentDocument.querySelector('ins.chg')`, 'the changes marked in the doc');
await sleep(500);
// Every key, before the page takes it, wherever it is pressed: whether its default was prevented is read after.
const noteKeys = `[window, ${frame}.contentWindow].forEach(win => win.addEventListener('keydown', event => (window.pressed = event), true))`;
await evaluate(noteKeys);
// The doc's markup, but for its folds, which a match in one opens.
const markup = `${frame}.contentDocument.querySelector('main').innerHTML.replaceAll(' open=""', '')`;
await evaluate(`(window.markupBefore = ${markup}, true)`);
// What Find shows: its count, the words of the current match, by the tags they stand in, whether they are in
// sight, and how many other pieces of text are marked.
const found = `(() => {
  const box = document.querySelector('#renderedFind');
  const { contentWindow: win, contentDocument: doc } = ${frame};
  const current = [...win.CSS.highlights.get('currentMatch') || []];
  const range = doc.createRange();
  if (current.length) {
    range.setStart(current[0].startContainer, current[0].startOffset);
    range.setEnd(current.at(-1).endContainer, current.at(-1).endOffset);
  }
  const { top, bottom } = range.getBoundingClientRect();
  return {
    count: box.hidden ? null : box.querySelector('.count').textContent,
    words: current.map(part => part.startContainer.data.slice(part.startOffset, part.endOffset)).join('|'),
    isInSight: current.length > 0 && top >= 0 && bottom <= win.innerHeight && bottom > top,
    marked: win.CSS.highlights.get('foundMatch')?.size || 0,
  };
})()`;
const command = process.platform === 'darwin' ? 4 : 2;
const press = async (key, modifiers = 0) => {
  const code = key.length === 1 ? `Key${key.toUpperCase()}` : key;
  const windowsVirtualKeyCode = { f: 70, Enter: 13, Escape: 27 }[key];
  for (const type of ['rawKeyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, key, code, windowsVirtualKeyCode, modifiers });
  }
  await sleep(200);
};
// What Cmd+F did: whether the box shows with the keys in it, and whether the browser was kept from the key.
const openFind = async () => {
  await press('f', command);
  return evaluate(`({ isShown: !document.querySelector('#renderedFind').hidden, hasKeys: document.activeElement === document.querySelector('#renderedFind input'),
    isPrevented: window.pressed.key === 'f' && window.pressed.defaultPrevented })`);
};
// Types words over what the box holds, which Cmd+F selects.
const find = async words => {
  await openFind();
  await send('Input.insertText', { text: words });
  await sleep(200);
  return evaluate(found);
};
const click = async at => {
  const [x, y] = await evaluate(at);
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
    await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: type === 'mouseMoved' ? 0 : 1 });
  }
  await sleep(300);
};
const middleOf = element => `(() => { const { left, top, width, height } = ${element}.getBoundingClientRect(); return [left + width / 2, top + height / 2]; })()`;
const barButton = name => `[...document.querySelectorAll('#fileActions button')].find(button => button.textContent.trim() === ${JSON.stringify(name)})`;
const focused = `document.activeElement === ${frame} ? 'doc' : document.activeElement.matches('input, textarea') ? 'field' : 'page'`;

// Diff, with the keys in the page.
steps.focusedFirst = await evaluate(`(document.activeElement.blur(), window.focus(), ${focused})`);
steps.openedFromPage = await openFind();
steps.sentence = await find('after the previous step no wallet is connected');
steps.now = await find('Run the store wallet connection algorithm');
steps.before = await find('Run the store max rate of pay algorithm');
const isFoldOpen = `${frame}.contentDocument.querySelector('details.was').open`;
steps.isFoldOpen = [await evaluate(isFoldOpen)];
steps.folded = await find('a purse nobody holds');
steps.isFoldOpen.push(await evaluate(isFoldOpen));
steps.none = await find('a purse somebody holds');
// From the top of the view, at the fold: the first match there is the doc's last.
steps.several = [await find('wallet')];
for (const modifiers of [0, 0, 8, 8]) {
  await press('Enter', modifiers);
  steps.several.push(await evaluate(found));
}
await press('Escape');
steps.closed = await evaluate(found);
steps.focusedAfter = await evaluate(focused);
steps.isMarkupKept = await evaluate(`window.markupBefore === ${markup}`);
// With the keys in the doc: Esc left them there, and so does a click on its blank margin.
await click(`(() => { const { right, top, height } = ${frame}.getBoundingClientRect(); return [right - 30, top + height / 2]; })()`);
steps.focusedInDoc = await evaluate(focused);
steps.openedFromDoc = await openFind();
steps.fromDoc = await find('no wallet is connected');
// The doc drawn anew under the open box, whose words Cmd+F left selected: its matches are found anew.
await openFind();
writeFileSync(file, changedText);
steps.changed = await until(`(${found}).count?.endsWith('of 2') && ${found}`, 'the matches of the changed doc');
// Before and After, the box open from the one to the other.
for (const mode of ['Before', 'After']) {
  await click(middleOf(barButton(mode)));
  await until(`${barButton(mode)}?.getAttribute('aria-pressed') === 'true' || ${barButton(mode)}?.classList.contains('on')`, mode);
  await sleep(500);
  steps[mode] = [await find('run the store max rate of pay algorithm'), await find('run the store wallet connection algorithm')];
}
await press('Escape');
await click(middleOf(`document.querySelector('#fileActions button[aria-label="Find"], #fileActions button[title^="Find:"]')`));
steps.openedByButton = await evaluate(found);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class FindInARenderedDoc(unittest.TestCase):
    def setUp(self):
        self.top = repo({'c.md': before_text})
        write(self.top, {'c.md': after_text})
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

    def test_find_goes_to_the_docs_words_from_the_page_and_from_the_doc_in_each_of_its_modes(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        changed_text = after_text.replace('The last line.', 'Still no wallet is connected.')
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', str(self.top / 'c.md'), changed_text],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']

        def shown(count, words, marked=0):
            return {'count': count, 'words': words, 'isInSight': True, 'marked': marked}

        none = {'count': 'No results', 'words': '', 'isInSight': False, 'marked': 0}
        opened = {'isShown': True, 'hasKeys': True, 'isPrevented': True}
        self.assertEqual(steps['errors'], [])
        self.assertEqual((steps['focusedFirst'], steps['openedFromPage']), ('page', opened))
        self.assertEqual(steps['sentence'], shown('1 of 1', 'After the |previous step| no |wallet| is\nconnected'))
        self.assertEqual(steps['now'], shown('1 of 1', 'Run the |store |wallet connection| algorithm'))
        self.assertEqual(steps['before'], shown('1 of 1', 'Run the |store |max rate of pay| algorithm'))
        self.assertEqual((steps['folded'], steps['isFoldOpen']), (shown('1 of 1', 'A purse nobody holds'), [False, True]))
        self.assertEqual(steps['none'], none)
        first, last = shown('1 of 2', 'wallet', marked=1), shown('2 of 2', 'wallet', marked=1)
        self.assertEqual(steps['several'], [last, first, last, first, last])
        self.assertEqual(steps['closed'], {'count': None, 'words': '', 'isInSight': False, 'marked': 0})
        self.assertEqual((steps['focusedAfter'], steps['isMarkupKept']), ('doc', True))
        self.assertEqual((steps['focusedInDoc'], steps['openedFromDoc']), ('doc', opened))
        self.assertEqual(steps['fromDoc'], shown('1 of 1', 'no |wallet| is\nconnected'))
        self.assertEqual(steps['changed']['count'], '1 of 2')
        self.assertEqual(steps['Before'], [shown('1 of 1', 'Run the |store max rate of pay| algorithm'), none])
        self.assertEqual(steps['After'], [none, shown('1 of 1', 'Run the |store wallet connection| algorithm')])
        self.assertEqual(steps['openedByButton']['count'], '1 of 1')


if __name__ == '__main__':
    unittest.main()
