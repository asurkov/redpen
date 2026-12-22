"""The review page in a browser, its server slow: a file's click is said at once and the one clicked last is
shown; what loads is named once it takes more than a moment, and never where it comes at once; a look at the
review the server is slow to answer holds up no click, and one asked for before an action does not take back
what the action did; a file that cannot be read leaves the open one shown; the list stands before the first
file's text.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own
WebSocket); skipped where either is missing. The server is redpen's own, on a free port, over the
scratch home; the page's own requests are held in the page, by window.slow, as a slow server would.
"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, unittest

import scratch
from scratch import repo, review, write
from test_page_held import answered, chrome, free_port

node = shutil.which('node')

# The steps, in the page: {wsUrl, pageUrl} on argv; prints {steps} as JSON.
driver = r"""
const [wsUrl, pageUrl] = process.argv.slice(2);
const ws = new WebSocket(wsUrl);
let id = 0;
const pending = new Map();
ws.onmessage = event => {
  const message = JSON.parse(event.data);
  pending.get(message.id)?.(message);
  pending.delete(message.id);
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
    await sleep(20);
  }
  throw new Error(`timed out: ${what}`);
};

// Holds the answers of the page's requests: slow.files, slow.file, in ms; fails a file's with slow.fails. And
// keeps what the page showed: each name said to be loading, each file drawn.
await send('Page.enable');
await send('Runtime.enable');
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.slow = { files: 1200, file: 1200 };
  window.asking = { files: 0 };
  window.seen = { loading: [], drawn: [], behind: [] };
  const fetched = window.fetch;
  window.fetch = async (url, options) => {
    const kind = /\\/files(\\?|$)/.test(url) ? 'files' : /\\/file\\//.test(url) ? 'file' : '';
    if (kind === 'file' && slow.fails) {
      throw new Error('held back by the test');
    }
    const answer = await fetched(url, options);
    const body = kind && await answer.clone().text();
    asking[kind]++;
    await new Promise((resolve, reject) => {
      setTimeout(resolve, slow[kind] || 0);
      options?.signal?.addEventListener('abort', () => reject(options.signal.reason));
    }).finally(() => asking[kind]--);
    return kind ? new Response(body, { status: answer.status }) : answer;
  };
  addEventListener('DOMContentLoaded', () => new MutationObserver(() => {
    const keep = (list, value) => value && list.at(-1) !== value && list.push(value);
    const loading = document.getElementById('loading');
    keep(seen.loading, !loading.hidden && document.getElementById('loadingName').textContent);
    keep(seen.behind, !document.getElementById('behind').hidden && document.getElementById('behind').textContent);
    keep(seen.drawn, !document.getElementById('fileBar').hidden && document.getElementById('filePath').textContent);
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true }));
` });
await send('Page.navigate', { url: pageUrl });

const steps = {};
const row = name => `[...document.querySelectorAll('#list .file')].find(row => row.querySelector('.name').textContent === '${name}')`;
const click = name => evaluate(`(${row(name)}.click(), document.querySelector('#list .file.chosen .name').textContent)`);
const isLoading = `!document.getElementById('loading').hidden`;
const isDrawn = name => `document.getElementById('filePath').textContent === '${name}' && !(${isLoading}) && monaco.editor.getEditors().some(editor => editor.getModel()?.getValue().includes('${name} new'))`;
const forget = () => evaluate(`(seen.loading.length = seen.drawn.length = seen.behind.length = 0, true)`);

// The first load: the review said to be loading, then the list, while the first file still loads.
await until(`${isLoading} && document.getElementById('loadingName').textContent === 'the review'`, 'the review said to load');
await until(row('a.txt'), 'the list');
steps['first file drawn with the list'] = await evaluate(`seen.drawn.length`);
steps['first file marked'] = await evaluate(`document.querySelector('#list .file.chosen .name')?.textContent`);
await until(isDrawn('a.txt'), 'the first file');
steps['said at the first load'] = await evaluate(`seen.loading`);
steps['behind at the first load'] = await evaluate(`seen.behind`);

// Quick: nothing of loading shows.
await evaluate(`(slow.files = slow.file = 0, true)`);
await until(`!asking.files`, 'the look answered');
await forget();
steps['marked at the click'] = await click('b.txt');
await until(isDrawn('b.txt'), 'b.txt');
steps['said of a quick one'] = await evaluate(`seen.loading`);

// A look under way for long: a click does not wait for it.
await evaluate(`(slow.files = 4000, true)`);
await until(`asking.files`, 'a look under way');
const before = Date.now();
await click('a.txt');
await until(isDrawn('a.txt'), 'a.txt under a slow look');
steps['ms under a slow look'] = Date.now() - before;
steps['the look still under way'] = await evaluate(`Boolean(asking.files)`);

// That look, answered before an accept, is drawn by nobody after it: the accepted file stays off the list. The
// accept's own reading comes at once.
await evaluate(`(slow.files = 0, [...document.querySelectorAll('#fileActions button')].find(button => button.textContent === 'Accept file').click(), true)`);
await until(`!(${row('a.txt')})`, 'a.txt accepted, off the list');
await evaluate(`(window.cameBack = false, new MutationObserver(() => (cameBack ||= Boolean(${row('a.txt')}))).observe(document.getElementById('list'), { subtree: true, childList: true }), true)`);
await until(`!asking.files`, 'the old look answered');
await sleep(300);
steps['came back'] = await evaluate(`cameBack`);
await until(isDrawn('b.txt'), 'the next file');

// Two clicks while files are slow: the last one is shown, the first never, and each is named as it loads.
await evaluate(`(slow.file = 1000, true)`);
await forget();
await click('c.txt');
await until(`${isLoading}`, 'c.txt said to load');
steps['marked at the second click'] = await click('d.txt');
await until(isDrawn('d.txt'), 'd.txt');
steps['said of two'] = await evaluate(`seen.loading`);
steps['drawn of two'] = await evaluate(`seen.drawn`);

// One that cannot be read: the open file stays, marked, and the page says why.
await evaluate(`(slow.file = 0, slow.fails = true)`);
await click('b.txt');
await until(`document.getElementById('toast').textContent.includes('b.txt was not loaded')`, 'why b.txt is not shown');
steps['marked after a failure'] = await evaluate(`document.querySelector('#list .file.chosen .name').textContent`);
steps['shown after a failure'] = await evaluate(isDrawn('d.txt'));
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class LoadingInTheBrowser(unittest.TestCase):
    def setUp(self):
        names = ['a.txt', 'b.txt', 'c.txt', 'd.txt']
        self.top = repo({name: f'{name} old\n' for name in names})
        write(self.top, {name: f'{name} new\n' for name in names})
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

    def test_a_slow_file_is_named_the_last_click_is_shown_and_a_slow_look_holds_up_nothing(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'], capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertLess(steps.pop('ms under a slow look'), 2000)
        self.assertEqual(steps, {
            'first file drawn with the list': 0,
            'first file marked': 'a.txt',
            'said at the first load': ['the review', 'a.txt'],
            'behind at the first load': [],
            'marked at the click': 'b.txt',
            'said of a quick one': [],
            'the look still under way': True,
            'came back': False,
            'marked at the second click': 'd.txt',
            'said of two': ['c.txt', 'd.txt'],
            'drawn of two': ['b.txt', 'd.txt'],
            'marked after a failure': 'd.txt',
            'shown after a failure': True,
        })


if __name__ == '__main__':
    unittest.main()
