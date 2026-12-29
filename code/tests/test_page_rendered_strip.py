"""The review page in a browser: the strip beside a doc shown rendered, the one the code has (strip.js), in the frame's
scrollbar's place. A change's mark, red for what it removed and green for what it added, is in the gray box just when
the change is on screen, down the doc and with a thread opened in it; a comment has its mark in its turn's colour; the
box drags and a mark pressed brings its change to the middle, a comment being written keeping the keys; a change
accepted keeps its marks, faded, though what it removed is out of sight; Before and After have the box, and the marks
of the comments they show, alone.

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
const until = async (expression, what, ms = 10000) => {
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

const frame = `document.querySelector('#renderedDoc')`;
await until(`document.querySelectorAll('#list button.file').length >= 1`, 'the file listed');
await evaluate(`(async () => {
  const api = '../../api/' + location.pathname.split('/')[3];
  const { key } = (await (await fetch(api + '/files')).json()).files[0];
  const line = COMMENTED;
  await fetch(api + '/comment', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, side: 'disk', start: line, end: line, quote: 'Paragraph 100 stays.', text: 'Why?', ask: true }) });
  window.isBeforeReload = true;
})()`);
await send('Page.reload');
await until(`!window.isBeforeReload && ${frame}?.contentDocument?.querySelector('.talk')`, 'the doc rendered, its comment marked');

// The strip as drawn, with the doc scrolled to top where that is given: the box, and the marks' runs of pixels in each
// lane, [top, bottom, how opaque] each; and of each of the doc's changes, how much of it is on screen, from 0 to 1.
const look = top => evaluate(`(async () => {
  const win = ${frame}.contentWindow;
  if (${top ?? null} !== null) {
    win.scrollTo(0, ${top ?? 0});
  }
  await new Promise(resolve => setTimeout(resolve, 150));
  const strip = document.querySelector('#renderedView .changeStrip').getBoundingClientRect();
  const drawn = document.querySelector('#renderedView .screenBox').getBoundingClientRect();
  const canvas = document.querySelector('#renderedView .changeStrip > canvas');
  const ratio = canvas.width / canvas.getBoundingClientRect().width;
  const runs = x => {
    const pixels = canvas.getContext('2d').getImageData(Math.round(x * ratio), 0, 1, canvas.height).data;
    const found = [];
    for (let row = 0; row < canvas.height; row += 1) {
      const opacity = pixels[row * 4 + 3];
      if (opacity) {
        if (found.at(-1)?.[1] === row / ratio) {
          found.at(-1)[1] = (row + 1) / ratio;
        } else {
          found.push([row / ratio, (row + 1) / ratio, opacity]);
        }
      }
    }
    return found;
  };
  const groups = new Map();
  for (const mark of win.document.querySelectorAll('[data-g]')) {
    groups.set(mark.dataset.g, [...(groups.get(mark.dataset.g) || []), mark]);
  }
  const at = ${frame}.getBoundingClientRect();
  return {
    box: [drawn.top - strip.top, drawn.bottom - strip.top],
    comments: runs(7), removed: runs(20), added: runs(36),
    onScreen: [...groups.values()].map(marks => Math.max(...marks.map(mark => mark.getBoundingClientRect())
      .map(({ top, bottom, height }) => (height ? Math.max(0, Math.min(bottom, win.innerHeight) - Math.max(top, 0)) / height : 0)))),
    height: win.innerHeight, scrollTop: win.scrollY, scrollHeight: win.document.documentElement.scrollHeight,
    strip: [strip.right - 5, strip.top],
    edges: [at.right, strip.left, strip.right, innerWidth],
    scrollbar: win.innerWidth - win.document.documentElement.clientWidth,
    accepted: win.document.querySelectorAll('.accepted').length,
  };
})()`);
const mouse = (type, [x, y]) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 });
const press = async place => {
  await mouse('mousePressed', place);
  await mouse('mouseReleased', place);
};
const key = async text => {
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: text, text });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: text });
};
const down = async () => {
  const { height, scrollHeight } = await look(0);
  const seen = [];
  for (let top = 0; top < scrollHeight; top += height * 0.8) {
    seen.push(await look(top));
  }
  return seen;
};

steps.down = await down();
const start = await look(0);
const [x, y] = start.strip;
const last = start.added.at(-1);
await mouse('mousePressed', [x, y + last[0] + 1]);
steps.pressed = await look();
await mouse('mouseMoved', [x, y + last[0] + 1 - 100]);
steps.dragged = await look();
await mouse('mouseMoved', [x, y + 5000]);
steps.draggedToEnd = await look();
await mouse('mouseReleased', [x, y + 100]);
await look(0);
await send('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y: y + 100, deltaX: 0, deltaY: 300 });
await sleep(300);
steps.wheeled = await look();

// The comment's thread opened in the doc, which what is under it gives way to, and the comment edited in it.
await evaluate(`${frame}.contentDocument.querySelector('.talk').click()`);
await until(`${frame}.contentDocument.querySelector('.threads .thread')`, 'the thread in the doc');
steps.threadOpen = await down();
const box = `${frame}.contentDocument.querySelector('.threads textarea')`;
const threadButton = word => `[...${frame}.contentDocument.querySelectorAll('.threads button')].find(button => button.textContent === '${word}')`;
await until(`Boolean(${box}) || (${threadButton('Edit')}?.click(), false)`, 'the comment typed in');
await evaluate(`${box}.focus()`);
await key('H');
await press([x, y + 5]);
await key('i');
steps.typed = await evaluate(`${box}.value`);
await evaluate(`${threadButton('Cancel')}.click()`);

// The changes that only removed something accepted, on the server, as their buttons do.
for (const words of ['needlessly', 'Paragraph 250']) {
  await evaluate(`(() => {
    const mark = [...${frame}.contentDocument.querySelectorAll('[data-g]')].find(mark => mark.textContent.includes(${JSON.stringify(words)}));
    mark.scrollIntoView({ block: 'center' });
    mark.click();
  })()`);
  await until(`${frame}.contentDocument.querySelector('.current')?.textContent.includes(${JSON.stringify(words)}) && ${frame}.contentDocument.querySelector('.chip')`, `${words} current`);
  const before = await evaluate(`${frame}.contentDocument.querySelectorAll('.accepted').length`);
  await evaluate(`[...${frame}.contentDocument.querySelectorAll('.chip button')].find(button => button.textContent.startsWith('Accept')).click()`);
  await until(`${frame}.contentDocument.querySelectorAll('.accepted').length > ${before}`, `${words} accepted`);
}
// None current: both read as the doc does now.
await evaluate(`${frame}.contentDocument.querySelector('h1').click()`);
await until(`${frame}.contentDocument.querySelectorAll('.settled').length >= 2`, 'both settled');
steps.accepted = await look(0);

// The comment, on the text as it is now, is none of the text as it was.
for (const [name, talk] of [['Before', 0], ['After', 1]]) {
  await evaluate(`[...document.querySelectorAll('button')].find(button => button.textContent === '${name}').click()`);
  await until(`!${frame}.contentDocument.querySelector('[data-g]') && ${frame}.contentDocument.querySelectorAll('.talk').length === ${talk}`, `the doc in ${name}`);
  steps[name] = await look(0);
}

// The source shown, and the doc again: the strip beside it as it was, with nothing amiss between.
await evaluate(`[...document.querySelectorAll('button')].find(button => button.textContent === 'Diff').click()`);
await until(`${frame}.contentDocument.querySelectorAll('.settled').length >= 2`, 'the diff again');
for (const isHidden of [true, false]) {
  await key('v');
  await until(`document.querySelector('#rendered').hidden === ${isHidden}`, isHidden ? 'the source' : 'the doc again');
  await sleep(500);
}
steps.again = await look(0);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

before = {number: f'Paragraph {number} stays.' for number in range(1, 301)}
before[200] = 'Paragraph 200 says needlessly much.'
after = {**before, 50: 'Paragraph 50 stays put.', 150: 'Paragraph 150 leaves.', 200: 'Paragraph 200 says much.', 250: None,
         290: 'Paragraph 290 stays.\n\nA paragraph of its own.'}


def text(paragraphs):
    return '# Doc\n\n' + '\n\n'.join(words for words in paragraphs.values() if words) + '\n'


@unittest.skipUnless(pathlib.Path(chrome).exists() and node, 'needs Google Chrome and Node')
class StripBesideARenderedDoc(unittest.TestCase):
    def setUp(self):
        self.top = repo({'doc.md': text(before)})
        write(self.top, {'doc.md': text(after)})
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

    def test_the_strip_as_drawn_and_moved(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver.replace('COMMENTED', str(text(after).split('\n').index('Paragraph 100 stays.') + 1)))
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        # Words added; words rewritten; words removed; a paragraph removed; a paragraph added.
        for name in ('down', 'threadOpen'):
            for seen in steps[name]:
                with self.subTest(f'{name}: at {seen["scrollTop"]}'):
                    self.look(seen)
        self.assertTrue(any(any(seen['onScreen']) for seen in steps['down']))

        top = steps['down'][0]
        # At the frame's right, to the page's edge, in place of its scrollbar.
        right, left, end, page = top['edges']
        self.assertEqual((right, end, end - left, top['scrollbar']), (left, page, 44, 0))
        self.assertEqual(len(top['comments']), 1)

        pressed = steps['pressed']
        self.assertEqual(pressed['onScreen'], [0, 0, 0, 0, 1])
        self.assertAlmostEqual(pressed['box'][0] - steps['dragged']['box'][0], 100, delta=1)
        self.assertLess(steps['dragged']['scrollTop'], pressed['scrollTop'])
        dragged = steps['draggedToEnd']
        self.assertAlmostEqual(dragged['scrollTop'], dragged['scrollHeight'] - dragged['height'], delta=1)
        self.assertAlmostEqual(dragged['box'][1], dragged['height'], delta=1)
        self.assertEqual(steps['wheeled']['scrollTop'], 300)
        self.assertIn('Hi', steps['typed'])

        accepted = steps['accepted']
        self.assertEqual([opacity < 128 for _, _, opacity in accepted['removed']], [False, True, True])
        self.assertEqual([opacity < 128 for _, _, opacity in accepted['added']], [False, False, False])

        for name, comment_count in (('Before', 0), ('After', 1)):
            seen = steps[name]
            self.assertEqual((seen['removed'], seen['added'], len(seen['comments'])), ([], [], comment_count))
            self.assertGreaterEqual(seen['box'][1] - seen['box'][0], 31)
        for lane in ('comments', 'removed', 'added'):
            self.assertEqual(len(steps['again'][lane]), len(accepted[lane]))

    def look(self, seen):
        top, bottom = seen['box']
        self.assertGreaterEqual(bottom - top, 31)
        inside = [[mark for mark in seen[lane] if mark[1] > top and mark[0] < bottom] for lane in ('removed', 'added')]
        isRemoving, isAdding = [False, True, True, True, False], [True, True, False, False, True]
        for lane, marks, kinds in (('removed', inside[0], isRemoving), ('added', inside[1], isAdding)):
            self.assertEqual(len(seen[lane]), 3)
            # Of a change that only begins to show, the mark is in the box by less than a pixel: either way will do.
            shares = [share for kind, share in zip(kinds, seen['onScreen']) if kind]
            self.assertGreaterEqual(len(marks), sum(share > 0.5 for share in shares))
            self.assertLessEqual(len(marks), sum(share > 0 for share in shares))
            for start, end, opacity in seen[lane]:
                self.assertAlmostEqual(end - start, 3, delta=1)
                self.assertEqual(opacity, 255)


if __name__ == '__main__':
    unittest.main()
