"""The review page in a browser: a comment says whose turn it is, by one word in its box, its row in the Comments drawer
and the header's tally. A thread on Gerrit is the user's to resolve; one whose reply Claude drafted, though the draft
says it resolves the thread, is the user's to accept: it is open, counted once and stepped to, and copied by accepting it.
Accepted, whether it resolves the thread or not, the thread is one line, to post; opened, the reply stands first and
the thread it answers under it, folded. Reworded by Claude since, it waits again.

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
  const boxOf = text => [...document.querySelectorAll('#editor .view-zones .thread')].find(node => !node.parentElement.closest('.thread') && node.textContent.includes(text));
  const told = said => {
    const box = boxOf(said);
    const fold = box?.querySelector(':scope > .readyFold');
    const row = [...document.querySelectorAll('#commentList li:not(.reply)')].find(node => node.textContent.includes(said));
    const chipsOf = node => [...node?.querySelectorAll('.turn') || []].map(chip => chip.textContent);
    const reply = row?.nextElementSibling?.matches('.reply') ? row.nextElementSibling : null;
    return box && {
      turn: box.dataset.turn,
      fold: fold ? (fold.open ? 'open' : 'folded') : 'none',
      line: fold?.querySelector(':scope > summary > span').textContent,
      // What the opened fold holds, in its order, and whether the thread under the reply is open.
      held: fold ? [...fold.querySelector(':scope > .folded').children].map(node => node.className.split(' ')[0]) : [],
      isEarlierOpen: Boolean(box.querySelector('.earlierFold')?.open),
      chips: chipsOf(box),
      buttons: [...box.querySelectorAll('.draftCard > .foot button, .readyFold > summary > button')].map(button => button.textContent),
      row: row ? [row.dataset.turn, chipsOf(row)] : null,
      reply: reply && [reply.dataset.turn, chipsOf(reply)],
      isCurrent: box.classList.contains('current'),
    };
  };
  const [waits, plain] = ${JSON.stringify([said.waits, said.plain])}.map(told);
  return waits && plain && { ...waits, plain, tally: document.getElementById('todoButton').title.split('. Lists')[0] };
})()`;
const draft = item => run(['--draft', session], JSON.stringify({ comments: [item] }));
const press = word => evaluate(`(() => [...document.querySelectorAll('#editor .view-zones .draftCard .foot button')].find(button => button.textContent === ${JSON.stringify(word)}).click())()`);
await until(state, 'the threads drawn');
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`(${state}).row`, 'the Comments drawer');
steps.before = await evaluate(state);
draft({ thread: 'gr-c1', text: 'Done, as you say.', resolved: true });
await until(`(${state}).chips.includes('To accept')`, 'the reply drafted');
steps.drafted = await evaluate(state);
for (let tries = 0; tries < 4 && !(await evaluate(state)).isCurrent; tries++) {
  await evaluate(`(document.getElementById('nextThread').click(), true)`);
  await sleep(800);
}
steps.steppedTo = await evaluate(state);
await press('Accept & resolve');
await until(`(${state}).fold === 'folded'`, 'the thread answered');
steps.accepted = await evaluate(state);
await evaluate(`(document.querySelector('#editor .readyFold > summary').click(), true)`);
await until(`(${state}).fold === 'open'`, 'the fold opened');
steps.opened = await evaluate(state);
draft({ id: await evaluate(`fetch('../../api/${session}/files').then(r => r.json()).then(listing => listing.threads.find(thread => thread.replyTo === 'gr-c1').id)`), text: 'Done, in other words.' });
await until(`(${state}).chips.includes('To accept')`, 'the reply reworded');
steps.reworded = await evaluate(state);
// A reply that resolves nothing, as every one of a PR's.
draft({ thread: 'gr-c2', text: 'NOTED, thanks.' });
await until(`(${state}).plain.chips.includes('To accept')`, 'the other reply drafted');
await press('Accept');
await until(`(${state}).plain.fold === 'folded'`, 'the other thread answered');
steps.noted = await evaluate(state);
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

    def test_a_thread_claude_answered_waits_on_the_user_till_the_reply_is_accepted_then_is_one_line(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([test_page_answered.node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', sys.executable,
                              str(scratch.code / 'review.py'), self.session, self.owner],
                             capture_output=True, text=True, timeout=180, env=self.env)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        at = steps['before']
        self.assertEqual((at['turn'], at['chips'], at['row'], at['tally']), ('needs', ['To resolve'], ['needs', ['To resolve']], '2 to resolve'))
        for step in ('drafted', 'steppedTo', 'reworded'):
            at = steps[step]
            # One chip for the one thing to do: on the reply, in the thread's box and in the drawer's rows.
            self.assertEqual((at['turn'], at['fold'], at['chips'], at['row'], at['reply'], at['tally']),
                             ('needs', 'none', ['To accept'], ['done', []], ['needs', ['To accept']], '1 to accept, 1 to resolve'), step)
            self.assertIn('Accept & resolve', at['buttons'])
            # Claude's, still to accept, is copied by nothing that does not say it accepts it.
            self.assertEqual([word for word in at['buttons'] if 'copy' in word.lower()], ['Accept, copy & open on Gerrit ↗'], step)
        self.assertTrue(steps['steppedTo']['isCurrent'])
        at = steps['accepted']
        self.assertEqual((at['turn'], at['fold'], at['row'], at['reply'], at['tally']),
                         ('waits', 'folded', ['done', []], ['waits', ['To post']], '1 to resolve, 1 to post'))
        self.assertEqual(at['line'], 'To post Your reply to Ana that resolves the thread · Done, as you say.')
        self.assertIn('Copy & open on Gerrit ↗', at['buttons'])
        self.assertEqual((steps['opened']['held'], steps['opened']['isEarlierOpen']), (['thread', 'earlierFold'], False))
        at = steps['noted']
        self.assertEqual((at['plain']['turn'], at['plain']['line'], at['tally']), ('waits', 'To post Your reply to Ana · NOTED, thanks.', '1 to accept, 1 to post'))


if __name__ == '__main__':
    unittest.main()
