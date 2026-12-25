"""The review page in a browser: an answer under a comment (review.py --answer) and a draft (review.py --draft),
on the open page of a CL's work tree review since its latest patch set, show in their threads and in the
Comments drawer quietly: no bar, no "Updating…", no toast, the file not drawn anew, the text where it was, and
a reply being written in another thread kept with its text, its selection and the keys. Nor does the desktop
app's Browser pane, hiding and showing the tab it fronts as an agent's turn ends, dim the page while the
server is slow to answer. An accept made on the page under the reply edits the text shown in place, with no
bar; a change of the file from elsewhere is still held under it.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket), against a Gerrit of the test's own (REDPEN_GERRIT_API); skipped where Chrome or Node is missing.
"""
import base64, http.server, json, os, pathlib, subprocess, sys, tempfile, threading, time, unittest

import scratch
from scratch import git, repo, review, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl, python, script, session} on argv; prints {steps} as JSON.
driver = r"""
import { execFileSync } from 'node:child_process';
const [wsUrl, pageUrl, python, script, session, poster, owner] = process.argv.slice(2);
const ws = new WebSocket(wsUrl);
let id = 0;
const pending = new Map();
const errors = [];
// The page's reads of the review held back a while, as a large work tree's are (Chromium's): a second each.
let isSlow = false;
ws.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.method === 'Runtime.exceptionThrown') {
    errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  }
  if (message.method === 'Fetch.requestPaused') {
    const { requestId } = message.params;
    setTimeout(() => send('Fetch.continueRequest', { requestId }), isSlow ? 1000 : 0);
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
// As the session the review's comments reach runs them.
const run = (args, input) => execFileSync(python, [script, ...args, '--session', owner], { input, encoding: 'utf8' });
const steps = {};

await send('Page.enable');
await send('Runtime.enable');
await send('Fetch.enable', { patterns: [{ urlPattern: '*/files*' }] });
await send('Page.navigate', { url: pageUrl });
const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('LINE 160'))`;
await until(`Boolean(${shown})`, 'a.cc shown');

// Two comments asked of the agent, as the box sends them.
const ask = (line, text) => evaluate(`fetch('../../api/${session}/comment', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ key: ${shown}.__key, side: 'disk', start: ${line}, end: ${line}, quote: ${shown}.getModel().getLineContent(${line}), text: ${JSON.stringify(text)}, ask: true }) }).then(r => r.json())`);
const key = await evaluate(`fetch('../../api/${session}/files').then(r => r.json()).then(listing => listing.files.find(file => file.path.endsWith('/a.cc')).key)`);
await evaluate(`(${shown}.__key = ${JSON.stringify(key)}, true)`);
const first = await ask(160, 'Why upper case?');
const second = await ask(170, 'And this one?');
// Handed to the agent, as its waiting command does; the second one answered: a reply goes under it.
execFileSync(python, [poster], { encoding: 'utf8' });
run(['--answer', second.id], 'Answered first.');
const boxOf = text => `[...document.querySelectorAll('#editor .view-zones .thread')].find(node => node.textContent.includes(${JSON.stringify(text)}))`;
await until(`document.querySelector('#editor').textContent.includes('Answered first.')`, 'the threads drawn');

// The Comments drawer open, and a reply written in the second thread, part of it selected.
await evaluate(`(document.getElementById('threadsButton').click(), true)`);
await until(`!document.getElementById('comments').hidden && document.getElementById('comments').textContent.includes('Answered first.')`, 'the Comments drawer');
await until(`(() => { const button = [...(${boxOf('And this one?')}?.querySelectorAll('button') || [])].find(button => button.textContent === 'Reply'); button?.click(); return Boolean(button); })()`, 'Reply');
const field = `${boxOf('And this one?')}?.querySelector('textarea')`;
await until(`Boolean(${field})`, 'the reply box');
// The box takes the keys as it opens.
await until(`document.activeElement === ${field}`, 'the keys in the reply box');
await send('Input.insertText', { text: 'half a reply' });
steps['typed at once'] = await evaluate(`${field}.value`);
// The page brings the box opened up into view a frame after it has the keys (bringUp()), and the browser the
// caret as it types. Scrolled before that, the view would start further down, at the removed line over line 160
// say: the accept takes that line away, and the scroll offset goes with it, the text staying where it is.
await evaluate(`new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done(true))))`);
await evaluate(`${shown}.setScrollTop(${shown}.getTopForLineNumber(155))`);
await sleep(1000);
// The keys in it, part of it selected, once the box has settled (in view: Monaco hides the zones out of it).
await evaluate(`(${field}.focus(), ${field}.setSelectionRange(5, 8), true)`);
await sleep(500);
steps['typed'] = await evaluate(`[${field}.value, document.activeElement === ${field}]`);

// What shows from here on, every 20 ms: the bar, the dim, a toast; and what stays.
await evaluate(`(() => {
  window.seen = { held: [], behind: [], toast: [] };
  window.was = { model: ${shown}.getModel(), field: ${field}, scroll: ${shown}.getScrollTop() };
  setInterval(() => {
    const held = document.getElementById('held');
    if (!held.hidden) seen.held.push(held.textContent);
    if (document.body.classList.contains('behind') || !document.getElementById('behind').hidden) seen.behind.push(document.getElementById('behind').textContent);
    const toast = document.getElementById('toast');
    if (!toast.hidden && toast.textContent) seen.toast.push(toast.textContent);
  }, 20);
  return true;
})()`);
const kept = async () => evaluate(`(() => ({
  held: [...new Set(seen.held)], behind: [...new Set(seen.behind)], toast: [...new Set(seen.toast)],
  sameModel: monaco.editor.getEditors().some(editor => editor.getModel() === was.model), scrolled: ${shown}.getScrollTop() - was.scroll,
  field: ${field} === was.field && was.field.isConnected, value: was.field.value,
  selection: [was.field.selectionStart, was.field.selectionEnd], focused: document.activeElement === was.field,
}))()`);

// Claude answers the first comment.
steps['answered'] = run(['--answer', first.id], 'ANSWERED under it').trim();
await until(`document.querySelector('#editor').textContent.includes('ANSWERED under it')`, 'the answer in its thread');
await until(`document.getElementById('comments').textContent.includes('ANSWERED under it')`, 'the answer in the Comments drawer');
await sleep(2500);
steps['after the answer'] = await kept();

// The pane hides and shows the page for a blink, while the server is slow to answer.
isSlow = true;
await evaluate(`(() => {
  let hidden = true;
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
  document.dispatchEvent(new Event('visibilitychange'));
  setTimeout(() => { hidden = false; document.dispatchEvent(new Event('visibilitychange')); }, 20);
  return true;
})()`);
await sleep(2500);
isSlow = false;
steps['after a blink'] = await kept();

// Claude drafts a comment for Gerrit.
steps['drafted'] = run(['--draft', session], JSON.stringify({ comments: [{ path: 'a.cc', start: 165, text: 'DRAFTED for Gerrit' }] })).trim();
await until(`document.querySelector('#editor').textContent.includes('DRAFTED for Gerrit')`, 'the draft at its line');
await until(`document.getElementById('comments').textContent.includes('DRAFTED for Gerrit')`, 'the draft in the Comments drawer');
await sleep(2500);
steps['after the draft'] = await kept();


// The change accepted, the reply being written: the base text is edited where it changed, in place, no bar; the
// file leaves Pending and stays shown while the reply is written.
await evaluate(`(seen.toast = [], [...document.querySelectorAll('#editor button')].find(button => button.textContent === 'Accept').click(), true)`);
await until(`document.getElementById('toast').textContent.startsWith('Accepted')`, 'the accept done');
await sleep(2500);
steps['after an accept'] = await kept();

// A real change of the open file, the reply being written: held, and the bar says so.
writeFileSync(process.env.CHANGED, process.env.CHANGED_TEXT);
steps['held at a change'] = await until(`!document.getElementById('held').hidden`, 'the bar at a change', 60000).catch(() => false);
steps['errors'] = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
""".replace("import { execFileSync } from 'node:child_process';", "import { execFileSync } from 'node:child_process';\nimport { writeFileSync } from 'node:fs';")


class Gerrit(http.server.BaseHTTPRequestHandler):
    """A Gerrit of the test's own, of change 77: its latest patch set, the CL's commit; no comments,
    but where a test says some (comments, as Gerrit tells them), nor its files' texts (files, by path), by
    which a comment is on lines and not on the whole file."""
    head = message = None
    comments = {}
    files = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith('/changes/77/detail'):
            said = {'project': 'proj/src', '_number': 77, 'subject': 'Add things', 'status': 'NEW', 'owner': {'name': 'me'},
                    'current_revision': self.head, 'revisions': {self.head: {'_number': 1}}, 'unresolved_comment_count': 0}
        elif self.path == '/changes/77/comments':
            said = self.comments
        elif self.path.endswith('/diff'):
            said = {'content': [{'ab': self.message.split('\n')}]}
        elif self.path.endswith('/content') and self.path.split('/')[-2] in self.files:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(base64.b64encode(self.files[self.path.split('/')[-2]].encode()))
            return
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b")]}'\n" + json.dumps(said).encode())


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class AnsweredInTheBrowser(unittest.TestCase):
    def setUp(self):
        lines = [f'line {n}' for n in range(1, 301)]
        self.top = repo({'a.cc': '\n'.join(lines) + '\n'})
        base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', '-b', 'cl')
        lines[149] = 'LINE 150 in the patch set'
        write(self.top, {'a.cc': '\n'.join(lines) + '\n'})
        git(self.top, 'commit', '-qam', 'Add things')
        Gerrit.head = git(self.top, 'rev-parse', 'HEAD').strip()
        Gerrit.message = f'Parent:     {base[:8]} (base)\nAuthor:     me\n\nAdd things\n\nBody line.\n'
        # The work tree's edit since the patch set.
        lines[159] = 'LINE 160 in the work tree'
        write(self.top, {'a.cc': '\n'.join(lines) + '\n'})
        lines[179] = 'LINE 180 edited again'
        self.changed_text = '\n'.join(lines) + '\n'
        gerrit = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Gerrit)
        threading.Thread(target=gerrit.serve_forever, daemon=True).start()
        self.addCleanup(gerrit.server_close)
        self.addCleanup(gerrit.shutdown)
        api = {'REDPEN_GERRIT_API': f'http://127.0.0.1:{gerrit.server_address[1]}'}
        os.environ.update(api)
        self.addCleanup(os.environ.pop, 'REDPEN_GERRIT_API', None)
        self.env = {**os.environ, 'HOME': str(scratch.home), **api}
        self.owner = scratch.session()
        tree = review.KINDS['revisions'].revisions_review(str(self.top), None, None, None, self.owner,
                                                          'https://gerrit.example.com/c/proj/src/+/77', tree=True)
        self.session = tree + review.KINDS['revisions'].since_suffix
        port = free_port()
        self.base = f'http://127.0.0.1:{port}'
        server = subprocess.Popen([sys.executable, str(scratch.code.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.env)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        answered(f'{self.base}/')
        # The view since the patch set is made as the work tree's review is read anew, as its page loads.
        answered(f'{self.base}/code/api/{tree}/files?away=1')
        end = time.time() + 30
        while not (review.store / self.session / 'files').is_dir() and time.time() < end:
            time.sleep(0.2)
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

    def test_an_answer_and_a_draft_show_in_their_threads_and_nothing_else_moves(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        # Hands the page's comments to the agent, as its waiting command (--wait) does.
        poster = pathlib.Path(self.profile) / 'post.py'
        poster.write_text('import importlib.util\n'
                          f'spec = importlib.util.spec_from_file_location("review", {str(scratch.code / "review.py")!r})\n'
                          'review = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(review)\n'
                          f'review.Review({self.session!r}).post(review.shared("channel"))\n')
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', sys.executable,
                              str(scratch.code / 'review.py'), self.session, str(poster), self.owner],
                             capture_output=True, text=True, timeout=240,
                             env={**self.env, 'CHANGED': str(self.top / 'a.cc'), 'CHANGED_TEXT': self.changed_text})
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['typed at once'], 'half a reply')
        self.assertEqual(steps['typed'], ['half a reply', True])
        self.assertIn('Answered under comment', steps['answered'])
        self.assertIn('1 draft is on the page', steps['drafted'])
        quiet = {'held': [], 'behind': [], 'toast': [], 'sameModel': True, 'scrolled': 0, 'field': True,
                 'value': 'half a reply', 'selection': [5, 8], 'focused': True}
        for step in ('after the answer', 'after a blink', 'after the draft'):
            self.assertEqual(steps[step], quiet, step)
        # Accept is pressed by a script, as a click would be: the keys stay in the reply here.
        accepted = steps['after an accept']
        self.assertTrue(accepted.pop('toast')[0].startswith('Accepted a change in a.cc'), accepted)
        self.assertEqual(accepted, {name: value for name, value in quiet.items() if name != 'toast'})
        # A change of the file's text is held under the reply, as before.
        self.assertTrue(steps['held at a change'])
        self.assertEqual(steps['errors'], [])


if __name__ == '__main__':
    unittest.main()
