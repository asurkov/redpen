"""The review page in a browser: your draft for the forge, ready to post with nothing said of it since, is one line
until it is opened, so what stays open is what waits on you: Claude's draft, not accepted yet, stays open. Stepped
to, it stays folded, as a resolved thread does; opened or closed by hand, it stays so as the steps go on.

On the page of a CL's work tree review since its latest patch set, against a Gerrit of the test's own
(test_page_answered's); drives the page in headless Google Chrome over the DevTools protocol, from a Node script
(Node's own WebSocket); skipped where Chrome or Node is missing.
"""
import json, pathlib, subprocess, sys, unittest

import scratch
import test_page_answered

# The steps, in the page: {wsUrl, pageUrl, python, script, session, owner} on argv; prints {steps} as JSON.
driver = r"""
import { execFileSync } from 'node:child_process';
const [wsUrl, pageUrl, python, script, session, owner] = process.argv.slice(2);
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
const run = (args, input) => execFileSync(python, [script, ...args, '--session', owner], { input, encoding: 'utf8' });
const steps = {};
await send('Page.enable');
await send('Runtime.enable');
await send('Page.navigate', { url: pageUrl });
await until(`monaco.editor.getEditors().some(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('LINE 160'))`, 'a.cc shown');
// Claude drafts two comments for Gerrit; the first is accepted, as its Accept does.
run(['--draft', session], JSON.stringify({ comments: [{ path: 'a.cc', start: 165, text: 'KEPT as it reads' }, { path: 'a.cc', start: 175, text: 'STILL to accept' }] }));
const boxOf = text => `[...document.querySelectorAll('#editor .view-zones .thread')].find(node => node.textContent.includes(${JSON.stringify(text)}))`;
await until(`Boolean(${boxOf('KEPT as it reads')}) && Boolean(${boxOf('STILL to accept')})`, 'the drafts drawn');
await evaluate(`(() => [...${boxOf('KEPT as it reads')}.querySelectorAll('button')].find(button => button.textContent === 'Accept').click())()`);
// Each box: whether it is the one stepped to, and its fold as done with, open or not (none: no fold).
const state = `(() => Object.fromEntries(['KEPT as it reads', 'STILL to accept'].map(text => {
  const box = [...document.querySelectorAll('#editor .view-zones .thread')].find(node => node.textContent.includes(text));
  const fold = box?.querySelector(':scope > .readyFold');
  return [text, { isCurrent: Boolean(box?.classList.contains('current')), fold: fold ? (fold.open ? 'open' : 'folded') : 'none',
    line: fold?.querySelector('summary > span')?.textContent || '' }];
})))()`;
await until(`(${state})['KEPT as it reads'].fold === 'folded'`, 'the accepted draft folded');
steps.accepted = await evaluate(state);
// Stepped to, with t, till the accepted one is the one stepped to: open.
const stepTo = async text => {
  for (let tries = 0; tries < 4 && !(await evaluate(`(${state})[${JSON.stringify(text)}].isCurrent`)); tries++) {
    await evaluate(`(document.getElementById('nextThread').click(), true)`);
    await sleep(800);
  }
};
await stepTo('KEPT as it reads');
steps.steppedTo = await evaluate(state);
// Opened by hand, then a step away: kept open. Closed by hand, then a step back to it: kept folded.
const toggle = async () => {
  await evaluate(`(${boxOf('KEPT as it reads')}.querySelector(':scope > .readyFold > summary').click(), true)`);
  await sleep(500);
};
await toggle();
steps.openedByHand = await evaluate(state);
await stepTo('STILL to accept');
steps.steppedAway = await evaluate(state);
await toggle();
steps.closedByHand = await evaluate(state);
await stepTo('KEPT as it reads');
steps.steppedBack = await evaluate(state);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


class ReadyDraftFolded(test_page_answered.AnsweredInTheBrowser):
    # The fixture's own test is its module's to run, not this one's.
    test_an_answer_and_a_draft_show_in_their_threads_and_nothing_else_moves = None

    def test_your_ready_draft_is_one_line_stepped_to_too(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([test_page_answered.node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', sys.executable,
                              str(scratch.code / 'review.py'), self.session, self.owner],
                             capture_output=True, text=True, timeout=180, env=self.env)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        kept, still = 'KEPT as it reads', 'STILL to accept'
        # Accepted, not stepped to: one line, whose, where to, its state and first words. Claude's: open, no fold.
        self.assertEqual(steps['accepted'][kept]['fold'], 'folded')
        self.assertRegex(steps['accepted'][kept]['line'], r'^To post Your draft for Gerrit · KEPT as it reads$')
        self.assertEqual(steps['accepted'][still]['fold'], 'none')
        self.assertEqual((steps['steppedTo'][kept]['isCurrent'], steps['steppedTo'][kept]['fold']), (True, 'folded'))
        self.assertEqual(steps['openedByHand'][kept]['fold'], 'open')
        self.assertEqual((steps['steppedAway'][still]['isCurrent'], steps['steppedAway'][kept]['fold']), (True, 'open'))
        self.assertEqual(steps['closedByHand'][kept]['fold'], 'folded')
        self.assertEqual((steps['steppedBack'][kept]['isCurrent'], steps['steppedBack'][kept]['fold']), (True, 'folded'))


if __name__ == '__main__':
    unittest.main()
