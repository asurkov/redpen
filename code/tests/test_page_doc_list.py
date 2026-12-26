"""The review page in a browser: the doc page's name in the bar, and the list it opens. A doc is named by its title,
its path under it; the agent's own files stand last, uncounted, each saying what it is; a PR's page lists the docs
its session wrote, and that session's page the PR, each opened on its own page.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket),
with clicks and keys the browser takes as the reader's; skipped where either is missing. The server is redpen's
own, on a free port, over the scratch home. The docs are in a repository under its ~/.claude, whose files are the
work's (is_other()), as those elsewhere in the scratch home, a temporary folder, are not to the server.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
from scratch import git, review, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl, the draft's place} on argv; prints {steps} as JSON.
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
// The bar's name and the list under it: each entry its name, the line under it and its note; a heading by itself.
const name = `document.querySelector('#filePath').textContent`;
const menu = `[...document.querySelectorAll('.menu > *')].map(node => node.tagName === 'HR' ? '—' : node.classList.contains('heading') ? node.textContent
  : [node.querySelector('.label').textContent, node.querySelector('.hint')?.textContent || '', node.querySelector('.note')?.textContent || ''])`;
const entry = words => `[...document.querySelectorAll('.menu button')].find(button => button.textContent.includes('${words}'))`;
const steps = {};
await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setFocusEmulationEnabled', { enabled: true });
await send('Page.navigate', { url: pageUrl });
const shown = async (words, what) => {
  await until(`${name}.includes(${JSON.stringify(words)}) && document.querySelector('#filePath').classList.contains('switch')`, what);
  return evaluate(name);
};
const opened = async what => {
  await click(`document.querySelector('#filePath')`);
  return until(`document.querySelector('.menu') && document.activeElement.closest('.menu') && ${menu}`, what);
};
steps.pr = await shown('Spec', "the PR's doc open");
steps.prList = await opened("the PR's list");
// The heading over it takes no focus: it is no entry.
steps.focused = await evaluate(`document.activeElement.closest('.menu') && document.activeElement.querySelector('.label').textContent`);
await click(entry('Draft issue'));
steps.draft = await shown('Draft issue', "the draft on its session's page");
steps.draftUrl = await evaluate('location.pathname');
steps.draftList = await opened("the session's list");
await click(entry('A fact'));
steps.own = await shown('A fact', "the agent's own file open");
await click(`document.querySelector('#moreButton')`);
steps.more = await until(`document.querySelector('.menu') && [...document.querySelectorAll('.menu .label')].map(label => label.textContent)`, 'the ⋯ menu');
await until(`document.activeElement.closest('.menu')`, 'the focus in the ⋯ menu');
await press('Escape');
await until(`!document.querySelector('.menu')`, 'the ⋯ menu closed');
// The title follows the doc while its page is open.
await opened('the list again');
await click(entry('Draft issue'));
await shown('Draft issue', 'the draft open again');
(await import('node:fs')).writeFileSync(process.argv[4], '# Draft, renamed\n\nText.\n');
steps.renamed = await shown('Draft, renamed', 'the new title');
await opened('the list a last time');
await click(entry('me/docs#7'));
steps.back = await shown('Guide', "back on the PR's page, at its first doc");
steps.backUrl = await evaluate('location.pathname');
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class DocList(unittest.TestCase):
    def setUp(self):
        self.top = pathlib.Path(tempfile.mkdtemp(dir=self.folder('.claude/skills'), prefix='docs-'))
        git(self.top, 'init', '-q')
        git(self.top, 'config', 'user.email', 'test@example.com')
        git(self.top, 'config', 'user.name', 'test')
        write(self.top, {'spec.md': '# Spec\n\nOne.\n', 'guide.md': '# Guide\n\nOne.\n'})
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'base')
        base = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', '-b', 'pr')
        write(self.top, {'spec.md': '# Spec\n\nTwo.\n', 'guide.md': '# Guide\n\nTwo.\n'})
        git(self.top, 'commit', '-qam', 'pr')
        head = git(self.top, 'rev-parse', 'HEAD').strip()
        git(self.top, 'checkout', '-q', base)
        self.who = scratch.session()
        self.pr = review.KINDS['revisions'].revisions_review(str(self.top), base, head, 'me/docs#7', self.who)
        self.draft = self.top / 'issues' / 'draft.md'
        self.edit(self.draft, '# Draft issue\n\nText.\n')
        self.edit(self.folder('.claude/projects/list/memory') / 'fact.md', '# A fact\n')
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

    def folder(self, name):
        place = scratch.home / name
        place.mkdir(parents=True, exist_ok=True)
        return place

    def edit(self, place, text):
        """An edit of the file by the session, as the recorder's hooks see it."""
        scratch.hook('pre', self.who, self.top, 'Write', {'file_path': str(place)})
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text)
        scratch.hook('post', self.who, self.top, 'Write', {'file_path': str(place)})

    def test_the_list_goes_between_a_pr_and_its_sessions_docs(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.pr}/#spec.md', str(self.draft)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        folder = self.top.name
        draft = ['Draft issue', f'{folder}/issues/draft.md', '+3 −0 to review']
        self.assertEqual(steps['pr'], 'Spec · 2 of 2 docs ▾')
        self.assertEqual(steps['prList'], ['In me/docs#7', ['Guide', f'{folder}/guide.md', '+1 −1 to review'],
                                           ['Spec', f'{folder}/spec.md', '+1 −1 to review'], '—', 'Written in the same session', draft])
        self.assertEqual(steps['focused'], 'Guide')
        # The draft is on the session's page, where it is the one doc of the work: no count to say.
        self.assertEqual((steps['draft'], steps['draftUrl']), ('Draft issue ▾', f'/code/s/{self.who}/'))
        self.assertEqual(steps['draftList'], ['Written in this session', draft, '—', 'Reviewed in this session', ['me/docs#7', '', '2 files'],
                                              '—', "Claude's own and temporary, not counted", ['A fact', "Claude's memory", '+1 −0']])
        self.assertEqual(steps['own'], "A fact · Claude's memory ▾")
        self.assertIn("Accept all the docs · 1 and 1 of Claude's own", steps['more'])
        self.assertEqual(steps['renamed'], 'Draft, renamed ▾')
        self.assertEqual((steps['back'], steps['backUrl']), ('Guide · 1 of 2 docs ▾', f'/code/s/{self.pr}/'))


if __name__ == '__main__':
    unittest.main()
