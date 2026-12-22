"""The review page in a browser: a thread on Gerrit whose reply Claude drafted, though the draft says it resolves the
thread, is not resolved on the page until the user accepts the reply: it is open, on a ground of its own, counted
to accept and stepped to, with nothing to copy; accepted, it folds as resolved; reworded by Claude since, it
waits again.

On the page of a CL's work tree review since its latest patch set, against a Gerrit of the test's own
(test_page_answered's); drives the page in headless Google Chrome over the DevTools protocol, from a Node script
(Node's own WebSocket); skipped where Chrome or Node is missing.
"""
import json, pathlib, subprocess, sys, unittest
from unittest import mock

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
const said = { waits: 'WAITS for a reply', plain: 'PLAIN and open' };
const state = `(() => {
  const boxOf = text => [...document.querySelectorAll('#editor .view-zones .thread[data-kind=theirs]')].find(node => node.textContent.includes(text));
  const box = boxOf(${JSON.stringify(said.waits)});
  const row = [...document.querySelectorAll('#commentList li.theirs')].find(node => node.textContent.includes(${JSON.stringify(said.waits)}));
  return box && boxOf(${JSON.stringify(said.plain)}) && {
    classes: ['settled', 'open', 'toAccept'].filter(name => box.classList.contains(name)),
    fold: box.querySelector(':scope > .settledFold') ? 'folded' : 'none',
    status: box.querySelector('.draftCard .status')?.textContent,
    buttons: [...box.querySelectorAll('.draftCard > .foot button, .settledFold > summary > button')].map(button => button.textContent),
    row: row ? ['settled', 'open', 'toAccept'].filter(name => row.classList.contains(name)) : null,
    tally: document.getElementById('threadTally').textContent,
    isCurrent: box.classList.contains('current'),
  };
})()`;
const draft = item => run(['--draft', session], JSON.stringify({ comments: [item] }));
const press = word => evaluate(`(() => [...document.querySelectorAll('#editor .view-zones .draftCard .foot button')].find(button => button.textContent === ${JSON.stringify(word)}).click())()`);
await until(state, 'the threads drawn');
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`(${state}).row`, 'the Comments drawer');
steps.before = await evaluate(state);
draft({ thread: 'gr-c1', text: 'Done, as you say.', resolved: true });
await until(`(${state}).classes.includes('toAccept')`, 'the reply drafted');
steps.drafted = await evaluate(state);
for (let tries = 0; tries < 4 && !(await evaluate(state)).isCurrent; tries++) {
  await evaluate(`(document.getElementById('nextThread').click(), true)`);
  await sleep(800);
}
steps.steppedTo = await evaluate(state);
await press('Accept & resolve');
await until(`(${state}).fold === 'folded'`, 'the thread resolved here');
steps.accepted = await evaluate(state);
draft({ id: await evaluate(`fetch('../../api/${session}/files').then(r => r.json()).then(listing => listing.threads.find(thread => thread.replyTo === 'gr-c1').id)`), text: 'Done, in other words.' });
await until(`(${state}).classes.includes('toAccept')`, 'the reply reworded');
steps.reworded = await evaluate(state);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


class ReplyToAccept(test_page_answered.AnsweredInTheBrowser):
    # The fixture's own test is its module's to run, not this one's.
    test_an_answer_and_a_draft_show_in_their_threads_and_nothing_else_moves = None

    def setUp(self):
        said = lambda id, line, text: {'id': id, 'patch_set': 1, 'line': line, 'message': text, 'unresolved': True,
                                       'updated': '2026-12-01 10:00:00.000000000', 'author': {'name': 'Ana'}}
        told = mock.patch.object(test_page_answered.Gerrit, 'comments', {'a.cc': [said('c1', 158, 'WAITS for a reply'), said('c2', 162, 'PLAIN and open')]})
        told.start()
        self.addCleanup(told.stop)
        super().setUp()

    def test_a_thread_claude_answered_reads_as_open_till_the_reply_is_accepted(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([test_page_answered.node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', sys.executable,
                              str(scratch.code / 'review.py'), self.session, self.owner],
                             capture_output=True, text=True, timeout=180, env=self.env)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        self.assertEqual((steps['before']['classes'], steps['before']['tally']), (['open'], '2 unresolved'))
        for step in ('drafted', 'steppedTo', 'reworded'):
            at = steps[step]
            self.assertEqual((at['classes'], at['fold'], at['status'], at['row'], at['tally']),
                             (['open', 'toAccept'], 'none', 'To accept', ['open', 'toAccept'], '1 to accept, 2 unresolved'), step)
            self.assertIn('Accept & resolve', at['buttons'])
            self.assertFalse([word for word in at['buttons'] if word.startswith('Copy')], step)
        self.assertTrue(steps['steppedTo']['isCurrent'])
        at = steps['accepted']
        self.assertEqual((at['classes'], at['fold'], at['tally'], at['row']), (['settled'], 'folded', '1 unresolved', []))
        self.assertIn('Copy & open thread ↗', at['buttons'])


if __name__ == '__main__':
    unittest.main()
