"""The review page in a browser: Ask Claude under a draft opens its box, and sends what is asked, which then waits
under the draft: a draft of a reply, which stands in its thread's box, Claude's to accept, accepted, and the user's own;
and in the box of a new comment. Pressed with nothing written, it sends nothing and the box says so.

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
const draft = item => run(['--draft', session], JSON.stringify({ comments: [item] }));
// The innermost box that says a text: a draft of a reply's own, in its thread's.
const boxOf = text => `[...document.querySelectorAll('#editor .view-zones .thread')].filter(node => node.textContent.includes(${JSON.stringify(text)})).at(-1)`;
const fieldOf = text => `${boxOf(text)}?.querySelector('textarea')`;
const press = (within, word) => evaluate(`(() => {
  const button = [...(${within}).querySelectorAll('button')].find(button => button.textContent === ${JSON.stringify(word)});
  button?.click();
  return Boolean(button);
})()`);
// The box brought in view, as the user has it: Monaco hides the ones out of it, which take no keys. The threads
// stand over the file's first line here, the change's bar under line 160.
const scrollTo = top => evaluate(`(monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('LINE 160')).setScrollTop(${top}), true)`);
const inView = async text => {
  for (let top = 0; top < 2400; top += 200) {
    await scrollTo(top);
    await sleep(150);
    if (await evaluate(`${boxOf(text)}?.offsetParent !== null`)) {
      return;
    }
  }
  throw new Error(`"${text}" is nowhere in view`);
};
const note = within => evaluate(`(${within}).querySelector('.goesNote').textContent`);
const posts = () => evaluate('window.commentPosts');
await evaluate(`(() => {
  window.commentPosts = [];
  const was = window.fetch;
  window.fetch = (url, options) => {
    if (String(url).endsWith('/comment')) {
      window.commentPosts.push(JSON.parse(options.body));
    }
    return was(url, options);
  };
  return true;
})()`);
// Asks under the draft that says text: its button, the box, sent empty, then with words.
const askUnder = async (text, words) => {
  await inView(text);
  const at = { hasButton: await press(boxOf(text), `Ask Claude`) };
  await until(`Boolean(${fieldOf(text)})`, `the box under "${text}"`, 5000);
  at.hasKeys = await until(`document.activeElement === ${fieldOf(text)}`, 'the keys in the box', 5000);
  const before = (await posts()).length;
  await press(boxOf(text), 'Ask Claude');
  at.empty = await note(boxOf(text));
  at.sentEmpty = (await posts()).length - before;
  await send('Input.insertText', { text: words });
  at.typed = await note(boxOf(text));
  await press(boxOf(text), 'Ask Claude');
  await until(`Boolean(${boxOf(text)}?.querySelector('.awaited')) && ${boxOf(text)}.textContent.includes(${JSON.stringify(words)})`, `the ask waiting under "${text}"`);
  const sent = (await posts()).slice(before);
  at.sent = sent.map(post => post.text);
  at.isClosed = !(await evaluate(`Boolean(${fieldOf(text)})`));
  return at;
};
await until(boxOf('WAITS for a reply') + ' && true', 'the threads drawn');

// Claude's draft of a reply, to accept, its box opened and closed, then asked about.
draft({ thread: 'gr-c1', text: 'CLAUDE drafted it.', resolved: true });
await until(`Boolean(${boxOf('CLAUDE drafted it.')}?.querySelector('.draftCard'))`, 'the reply drafted');
await press(boxOf('CLAUDE drafted it.'), 'Ask Claude');
await until(`Boolean(${fieldOf('CLAUDE drafted it.')})`, 'the box under the draft');
await press(boxOf('CLAUDE drafted it.'), 'Cancel');
steps.cancelled = await until(`!(${fieldOf('CLAUDE drafted it.')})`, 'the box closed', 5000);
steps.toAccept = await askUnder('CLAUDE drafted it.', 'Shorten it?');

// Accepted, resolving nothing.
draft({ thread: 'gr-c2', text: 'ACCEPTED as it reads.' });
await until(`Boolean(${boxOf('ACCEPTED as it reads.')}?.querySelector('.draftCard'))`, 'the second reply drafted');
await press(boxOf('ACCEPTED as it reads.'), 'Accept');
await until(`Boolean(${boxOf('ACCEPTED as it reads.')}?.querySelector('.readyFold'))`, 'the reply accepted');
steps.accepted = await askUnder('ACCEPTED as it reads.', 'Is it polite?');

// Reworded: Save and Cancel alone while its box is open.
await press(boxOf('ACCEPTED as it reads.'), 'Edit');
await until(`Boolean(${boxOf('PLAIN and open')}.querySelector('.draftCard textarea'))`, 'the draft reworded');
steps.reworded = await evaluate(`[...${boxOf('PLAIN and open')}.querySelectorAll('.draftCard button')].map(button => button.textContent)`);
await press(`document.querySelector('#editor .draftCard')?.closest('.view-zones')`, 'Cancel');

// The user's own reply, saved as a draft.
await inView('MINE to answer');
await press(boxOf('MINE to answer'), 'Reply');
await until(`document.activeElement === ${fieldOf('MINE to answer')}`, 'the reply box');
await send('Input.insertText', { text: 'WRITTEN by hand.' });
await press(boxOf('MINE to answer'), 'Save draft');
await until(`Boolean(${boxOf('WRITTEN by hand.')}?.querySelector('.draftCard'))`, 'the reply saved');
steps.own = await askUnder('WRITTEN by hand.', 'Say it better?');

// A new comment.
await scrollTo(2800);
await sleep(300);
await evaluate(`([...document.querySelectorAll('#editor button')].find(button => button.textContent === 'Comment').click(), true)`);
const box = `document.querySelector('#editor .commentBox')`;
await until(`document.activeElement === ${box}?.querySelector('textarea')`, 'the comment box');
const before = (await posts()).length;
await press(box, 'Ask Claude');
steps.newEmpty = [await note(box), (await posts()).length - before];
await send('Input.insertText', { text: 'NEW question' });
await press(box, 'Ask Claude');
await until(`Boolean(${boxOf('NEW question')}?.querySelector('.awaited'))`, 'the comment waiting');
steps.newSent = (await posts()).slice(before).map(post => [post.text, post.ask]);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


class AskAboutDraft(test_page_answered.AnsweredInTheBrowser):
    # The fixture's own test is its module's to run, not this one's.
    test_an_answer_and_a_draft_show_in_their_threads_and_nothing_else_moves = None

    def setUp(self):
        said = lambda id, line, text: {'id': id, 'patch_set': 1, 'line': line, 'message': text, 'unresolved': True,
                                       'updated': '2026-12-01 10:00:00.000000000', 'author': {'name': 'Ana'}}
        told = mock.patch.object(test_page_answered.Gerrit, 'comments', {'a.cc': [
            said('c1', 157, 'WAITS for a reply'), said('c2', 158, 'PLAIN and open'), said('c3', 162, 'MINE to answer')]})
        told.start()
        self.addCleanup(told.stop)
        super().setUp()

    def test_ask_claude_under_each_kind_of_draft_sends_the_ask_or_says_why_not(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([test_page_answered.node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', sys.executable,
                              str(scratch.code / 'review.py'), self.session, self.owner],
                             capture_output=True, text=True, timeout=180, env=self.env)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        self.assertTrue(steps['cancelled'])
        unsent = 'Not sent: nothing is written yet'
        for step, words in (('toAccept', 'Shorten it?'), ('accepted', 'Is it polite?'), ('own', 'Say it better?')):
            at = steps[step]
            self.assertTrue(at.pop('typed').startswith('Goes to Claude'), step)
            self.assertEqual(at, {'hasButton': True, 'hasKeys': True, 'empty': unsent, 'sentEmpty': 0, 'sent': [words], 'isClosed': True}, step)
        self.assertNotIn('Ask Claude', steps['reworded'])
        self.assertIn('Save', steps['reworded'])
        self.assertEqual((steps['newEmpty'], steps['newSent']), ([unsent, 0], [['NEW question', True]]))


if __name__ == '__main__':
    unittest.main()
