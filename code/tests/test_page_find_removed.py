"""The review page in a browser: the editor's Find widget (Cmd+F) finds the removed lines' text too, which the
inline diff draws in view zones, out of the text the widget searches. Their matches are counted in its
"n of m", stepped to in their place among the others by its next and previous match (Enter, Shift+Enter),
and marked in their zones, the one stepped to as the current one; in a selection (Find in Selection), those
drawn between two of its lines.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the scratch home.
"""
import json, pathlib, subprocess, sys, tempfile, unittest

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

const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('addedDelta'))`;
await until(`Boolean(${shown}) && document.querySelectorAll('#editor .view-zones > .line-delete').length === 3`, 'demo.js shown, its removed lines drawn');
await evaluate(`(${shown}.setPosition({ lineNumber: 1, column: 1 }), ${shown}.focus(), ${shown}.getAction('actions.find').run(), true)`);
await until(`document.querySelector('#editor .find-widget textarea')`, 'the Find box');
await evaluate(`(document.querySelector('#editor .find-widget textarea').focus(), document.querySelector('#editor .find-widget textarea').select(), true)`);
await send('Input.insertText', { text: 'removedOnly' });
const count = `document.querySelector('#editor .find-widget .matchesCount')?.textContent`;
await until(`${count}?.endsWith('of 6')`, 'six matches counted');
await sleep(300);
// Where each step lands: the count, the line the caret is on, and the text marked as the current removed match.
const where = `[${count}, ${shown}.getPosition().lineNumber, [...CSS.highlights.get('removedMatchCurrent')].map(range => range.toString()).join()]`;
const press = async (key, shift = false) => {
  for (const type of ['keyDown', 'keyUp']) {
    await send('Input.dispatchKeyEvent', { type, key, code: key, windowsVirtualKeyCode: 13, modifiers: shift ? 8 : 0 });
  }
  await sleep(300);
  return evaluate(where);
};
// Typed from line 1: the first match is in the removed lines.
steps.typed = await evaluate(where);
steps.forward = [];
for (let step = 0; step < 7; step++) {
  steps.forward.push(await press('Enter'));
}
steps.back = [];
for (let step = 0; step < 2; step++) {
  steps.back.push(await press('Enter', true));
}
steps.marked = await evaluate(`[...CSS.highlights.get('removedMatch')].map(range => range.toString())`);
// A click elsewhere leaves the removed match stepped to: "?" till the next step.
steps.again = await press('Enter');
await evaluate(`(${shown}.setPosition({ lineNumber: 40, column: 1 }), true)`);
await sleep(100);
steps.afterMove = await evaluate(count);
steps.fromThere = await press('Enter');
// In a selection, lines 20 to 45 (Find in Selection): the removed lines drawn between two of them alone.
await evaluate(`(${shown}.setSelection(new monaco.Range(20, 1, 46, 1)), document.querySelector('#editor .find-widget .codicon-find-selection').click(), true)`);
await until(`${count}?.endsWith('of 3')`, 'three matches in the selection');
steps.inSelection = [];
for (let step = 0; step < 4; step++) {
  steps.inSelection.push(await press('Enter'));
}
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

base = [f'// line {number} plain text' for number in range(1, 61)]
base[9] = 'const removedOnlyAlpha = 1;'
base[30] = '\tconst\tremovedOnlyBeta = removedOnlyAlpha + 2;'
base[31] = 'function keptGamma() { return removedOnlyAlpha; }'
base[50] = '// removedOnlyAlpha at the end'
edited = list(base)
edited[9] = 'const addedDelta = 1;'
edited[50] = '// kept removedOnlyAlpha, now addedDelta'
del edited[30]


@unittest.skipUnless(pathlib.Path(chrome).exists() and node, 'needs Google Chrome and Node')
class FindInRemovedLines(unittest.TestCase):
    def setUp(self):
        self.top = repo({'demo.js': '\n'.join(base) + '\n'})
        write(self.top, {'demo.js': '\n'.join(edited) + '\n'})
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

    def test_the_find_widget_counts_steps_to_and_marks_matches_in_removed_lines(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        self.assertEqual(steps['typed'], ['1 of 6', 10, 'removedOnly'])
        # In the order the page shows them: line 10 removed; line 31 removed, twice, drawn after line 30; line 31
        # kept; line 51 removed, drawn before line 50, which is its change; line 50 kept. Then round to the first.
        # The caret stands at a removed match's change.
        self.assertEqual([[count, line] for count, line, _ in steps['forward']],
                         [['2 of 6', 30], ['3 of 6', 30], ['4 of 6', 31], ['5 of 6', 50], ['6 of 6', 50], ['1 of 6', 10],
                          ['2 of 6', 30]])
        self.assertEqual([marked for _, _, marked in steps['forward']],
                         ['removedOnly', 'removedOnly', '', 'removedOnly', '', 'removedOnly', 'removedOnly'])
        self.assertEqual([[count, line] for count, line, _ in steps['back']], [['1 of 6', 10], ['6 of 6', 50]])
        # The removed matches not stepped to are marked too, a tab drawn as spaces before one of them.
        self.assertEqual(len(steps['marked']), 4)
        self.assertEqual(steps['again'], ['1 of 6', 10, 'removedOnly'])
        self.assertEqual(steps['afterMove'], '? of 6')
        self.assertEqual(steps['fromThere'][:2], ['5 of 6', 50])
        # In lines 20 to 45: the two removed after line 30 and the one kept on line 31; round to the first.
        # Where the first step lands is the widget's (the caret was at the selection); each step after is the
        # next, round to the first.
        lines = {'1 of 3': 30, '2 of 3': 30, '3 of 3': 31}
        self.assertEqual([[count, lines.get(count)] for count, _, _ in steps['inSelection']],
                         [[count, line] for count, line, _ in steps['inSelection']])
        places = [int(count.split()[0]) for count, _, _ in steps['inSelection']]
        self.assertEqual(places[1:], [place % 3 + 1 for place in places[:-1]])


if __name__ == '__main__':
    unittest.main()
