"""The review page in a browser: a comment's Revise sends it once. Clicked again, or Enter pressed, while the
server has it, it sends nothing more; its buttons are held, and come back where the server refused it, so
that it can be sent again. So is any button whose action goes on after the click: Accept, clicked twice,
accepts once; a draft reworded, Enter pressed twice, is saved once.

Under a rendered doc, whose box stays open till the server has taken the comment and the page read the review
anew. Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the scratch home.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
from scratch import repo, review, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl} on argv; prints {steps} as JSON. A /comment is held a while in the
# page's hands before it goes (window.commentHeld, ms), and refused there, not sent, while window.commentRefused
# counts more than 0; commentPosts, the text of every /comment the page asked for; applyPosts, how many
# /apply (Accept); editPosts, the text of every /edit-comment (a draft reworded), held as a /comment is.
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
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.commentPosts = [];
  window.applyPosts = 0;
  window.editPosts = [];
  const fetched = window.fetch;
  window.fetch = async (url, options) => {
    if (options?.method === 'POST' && String(url).endsWith('/edit-comment')) {
      window.editPosts.push(JSON.parse(options.body).text);
      await new Promise(resolve => setTimeout(resolve, window.commentHeld || 0));
    }
    if (options?.method === 'POST' && String(url).endsWith('/apply')) {
      window.applyPosts += 1;
    }
    if (options?.method === 'POST' && String(url).endsWith('/comment')) {
      window.commentPosts.push(JSON.parse(options.body).text);
      await new Promise(resolve => setTimeout(resolve, window.commentHeld || 0));
      if (window.commentRefused > 0) {
        window.commentRefused -= 1;
        return new Response(JSON.stringify({ error: 'Refused for the test.' }), { status: 500, headers: { 'Content-Type': 'application/json' } });
      }
    }
    return fetched(url, options);
  };
` });
await send('Page.navigate', { url: pageUrl });

const frame = `document.querySelector('#renderedDoc')?.contentDocument`;
const docBox = `(${frame}?.querySelector('.threads textarea') || document.querySelector('#renderedThreads textarea'))`;
const docButton = word => `[...${frame}?.querySelectorAll('button') || [], ...document.querySelectorAll('#renderedThreads button')].find(button => button.textContent === ${JSON.stringify(word)})`;
// The box's own Revise, under its field.
const sendButton = `${docBox}?.closest('.thread').querySelector('.foot button.main')`;
// Held: it takes no click (ui.js's heldButton()).
const held = made => `${made}.classList.contains('acting')`;
const typeIn = (text) => until(`(() => { const input = ${docBox}; if (!input) return false; input.value = ${JSON.stringify(text)}; input.dispatchEvent(new Event('input')); return true; })()`, `typing ${text}`);
const threadSaid = text => `[...${frame}?.querySelectorAll('.thread .said') || [], ...document.querySelectorAll('#renderedThreads .thread .said')].some(said => said.textContent.includes(${JSON.stringify(text)}))`;

// The one file opens, a doc rendered.
await until(`document.querySelector('#list button.file.chosen .name')?.textContent === 'c.md' || (document.querySelector('#list button.file')?.click(), false)`, 'c.md open');
await until(`!document.querySelector('#rendered').hidden && Boolean(${docButton('Revise')})`, 'c.md rendered');
await until(`Boolean(${docBox}) || (${docButton('Revise')}?.click(), false)`, "the doc's comment box");
await typeIn('once');
// Revise clicked three times, the server not answered yet, and Enter pressed: one comment.
await evaluate('window.commentHeld = 600');
steps.disabledWhileSent = await evaluate(`(() => {
  const button = ${sendButton};
  button.click();
  const disabled = button.classList.contains('acting');
  button.click();
  button.click();
  ${docBox}.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  return disabled;
})()`);
await until(`${threadSaid('once')} && !${docBox}`, 'the comment sent, its thread shown');
steps.postsOnce = await evaluate('window.commentPosts');

// Refused: the buttons come back, the text kept, and Revise sends it then.
await evaluate('window.commentRefused = 1');
await until(`Boolean(${docBox}) || (${docButton('Revise')}?.click(), false)`, 'a second comment box');
await typeIn('again');
await evaluate(`${sendButton}.click()`);
steps.disabledTillRefused = await evaluate(held(sendButton));
steps.backAfterRefusal = await until(`${sendButton} && !${held(sendButton)} && ${docBox}.value`, 'Revise back after the refusal');
await evaluate(`${sendButton}.click()`);
await until(`${threadSaid('again')} && !${docBox}`, 'the comment sent again, its thread shown');
steps.posts = await evaluate('window.commentPosts');

// A draft reworded, Enter pressed twice while the server has the text: saved once.
const threadButton = word => `[...${frame}?.querySelectorAll('.thread button') || [], ...document.querySelectorAll('#renderedThreads .thread button')].find(button => button.textContent === ${JSON.stringify(word)})`;
const rewording = `(${frame}?.querySelector('.thread textarea[data-draft]') || document.querySelector('#renderedThreads .thread textarea[data-draft]'))`;
await until(`Boolean(${rewording}) || (${threadButton('Edit')}?.click(), false)`, 'the rewording box');
steps.savedOnce = await evaluate(`(() => {
  const input = ${rewording};
  input.value = 'once, reworded';
  input.dispatchEvent(new Event('input'));
  for (const time of [1, 2]) {
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  }
  return ${held(`${threadButton('Save')}`)};
})()`);
await until(`${threadSaid('once, reworded')} && !${rewording}`, 'the draft reworded');
steps.editPosts = await evaluate('window.editPosts');

// The change's Accept clicked twice, the server not answered yet: one accept, the button held meanwhile.
steps.acceptHeld = await evaluate(`(() => {
  const button = ${docButton('Accept')};
  button.click();
  const isHeld = ${held('button')};
  button.click();
  return isHeld;
})()`);
await until(`Boolean(${docButton('Unaccept')})`, 'the change accepted');
await sleep(500);
steps.applyPosts = await evaluate('window.applyPosts');
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class SentOnceInTheBrowser(unittest.TestCase):
    def setUp(self):
        self.top = repo({'c.md': '# Doc\n\nFirst part.\n\nSecond part.\n'})
        write(self.top, {'c.md': '# Doc\n\nFirst part, changed.\n\nSecond part.\n'})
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

    def test_revise_clicked_again_while_the_server_has_the_comment_sends_nothing_more(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        # Three clicks and Enter: one request, the button disabled from the first.
        self.assertTrue(steps['disabledWhileSent'])
        self.assertEqual(steps['postsOnce'], ['once'])
        # Refused, then sent again: the button disabled till the refusal, then back, the text kept.
        self.assertTrue(steps['disabledTillRefused'])
        self.assertEqual(steps['backAfterRefusal'], 'again')
        self.assertEqual(steps['posts'], ['once', 'again', 'again'])
        # Reworded, Enter twice: one save, Save held from the first.
        self.assertTrue(steps['savedOnce'])
        self.assertEqual(steps['editPosts'], ['once, reworded'])
        self.assertEqual(sorted(comment['text'] for comment in review.Review(self.session).comments()), ['again', 'once, reworded'])
        # Accept clicked twice: one accept, the button held from the first.
        self.assertTrue(steps['acceptHeld'])
        self.assertEqual(steps['applyPosts'], 1)


if __name__ == '__main__':
    unittest.main()
