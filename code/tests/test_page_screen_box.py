"""The review page in a browser: the strip beside the editor as drawn, its gray box, the part of the file on screen,
and the marks of its changes, by one scale (strip.js, whose own test is test_strip.py). A mark is in the box just
when its change is on screen, and the box is far taller than it, in a long file too. Looked at down a file with few
changes and one with many, with the pane made smaller, and in a short file, where the box is the whole strip; and
the box dragged, and the strip pressed, with the mouse.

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

const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('added'))`;
const open = async (name, lines) => {
  await until(`([...document.querySelectorAll('#list *')].find(node => node.textContent.trim() === '${name}').click(), true)`, `${name} listed`);
  await until(`${shown}?.getModel().getLineCount() ${lines} && document.querySelector('#editor .changeStrip')`, `${name} shown`);
  await sleep(700);
};
// The strip as drawn, with the view scrolled to top where that is given: the box, and the marks' runs of pixels in
// the lane of the lines added, [top, bottom] each; and of the lines with a change, those on screen.
const look = top => evaluate(`(async () => {
  const editor = ${shown};
  if (${top ?? null} !== null) {
    editor.setScrollTop(${top ?? 0});
  }
  await new Promise(resolve => setTimeout(resolve, 100));
  const strip = document.querySelector('#editor .changeStrip').getBoundingClientRect();
  const drawn = document.querySelector('#editor .screenBox').getBoundingClientRect();
  const canvas = document.querySelector('#editor .changeStrip > canvas');
  const ratio = canvas.width / canvas.getBoundingClientRect().width;
  const pixels = canvas.getContext('2d').getImageData(canvas.width - Math.round(5 * ratio), 0, 1, canvas.height).data;
  const marks = [];
  for (let row = 0; row < canvas.height; row += 1) {
    if (pixels[row * 4 + 3]) {
      if (marks.at(-1)?.[1] === row / ratio) {
        marks.at(-1)[1] = (row + 1) / ratio;
      } else {
        marks.push([row / ratio, (row + 1) / ratio]);
      }
    }
  }
  const { height } = editor.getLayoutInfo();
  const lines = editor.getModel().getLinesContent().flatMap((line, index) => (line.includes('added') ? [index + 1] : []));
  const isOnScreen = line => editor.getTopForLineNumber(line) + 18 > editor.getScrollTop() && editor.getTopForLineNumber(line) < editor.getScrollTop() + height;
  const under = document.elementFromPoint(strip.right - 5, strip.top + 50);
  return {
    box: [drawn.top - strip.top, drawn.bottom - strip.top],
    marks, height,
    changesOnScreen: lines.filter(isOnScreen),
    scrollTop: editor.getScrollTop(),
    scrollHeight: editor.getScrollHeight(),
    // Where the strip is on the page, for the mouse.
    strip: [strip.right - 5, strip.top],
    isTaken: Boolean(under.closest('.changeStrip')),
    others: ['.diffOverview', '.decorationsOverviewRuler', '.scrollbar.vertical']
      .map(name => getComputedStyle([...document.querySelectorAll('#editor ' + name)].at(-1)).visibility),
  };
})()`);
const lineTop = line => evaluate(`${shown}.getTopForLineNumber(${line})`);
const mouse = (type, [x, y]) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1 });
const down = async lines => {
  const { height } = await look(0);
  const at = {};
  for (const line of lines) {
    const top = await lineTop(line);
    at[`${line} under the screen`] = await look(top - height - 20);
    at[`${line} on screen`] = await look(top - height / 2);
    at[`${line} over the screen`] = await look(top + 40);
  }
  return { top: await look(0), ...at, end: await look(1e9) };
};

await open('few.js', '> 1000');
steps.few = await down([2000, 4900]);
// The mark of a change out of sight pressed: the change comes to the middle, and the box is dragged on from there.
const start = await look(0);
const mark = start.marks.at(-1);
const [x, y] = start.strip;
await mouse('mousePressed', [x, y + mark[0] + 0.5]);
steps.pressed = await look();
await mouse('mouseMoved', [x, y + mark[0] + 0.5 - 100]);
steps.dragged = await look();
await mouse('mouseMoved', [x, y - 200]);
steps.draggedToTop = await look();
await mouse('mouseMoved', [x, y + 5000]);
steps.draggedToEnd = await look();
await mouse('mouseReleased', [x, y + 100]);
await mouse('mouseMoved', [x, y + 100]);
steps.dropped = await look();
// A place with no mark, halfway down: the file's middle, or near it.
await look(0);
await mouse('mousePressed', [x, y + start.height / 2]);
await mouse('mouseReleased', [x, y + start.height / 2]);
steps.halfway = await look();
await look(0);
await send('Input.dispatchMouseEvent', { type: 'mouseWheel', x, y: y + 100, deltaX: 0, deltaY: 300 });
await sleep(300);
steps.wheeled = await look();
await open('many.js', '> 1000');
steps.many = await down([1000, 2500]);
await send('Emulation.setDeviceMetricsOverride', { width: 1200, height: 500, deviceScaleFactor: 1, mobile: false });
await until(`${shown}.getLayoutInfo().height < ${start.height}`, 'the pane made smaller');
await sleep(200);
steps['many, a smaller pane'] = await down([1000, 2500]);
await open('few.js', '> 1000');
steps['few, a smaller pane'] = await down([2000, 4900]);
await open('short.js', '< 20');
steps.short = await look(0);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

base = [f'// line {number} plain text' for number in range(1, 5001)]
few_changed = (2000, 2010, 4900)
many_changed = [*range(20, 4990, 40), 1009, 1018]


def edited(numbers):
    lines = list(base)
    for number in numbers:
        lines[number - 1] = 'const added = 1;'
    return '\n'.join(lines) + '\n'


@unittest.skipUnless(pathlib.Path(chrome).exists() and node, 'needs Google Chrome and Node')
class ScreenBox(unittest.TestCase):
    def setUp(self):
        plain = '\n'.join(base) + '\n'
        self.top = repo({'few.js': plain, 'many.js': plain, 'short.js': '// one\n'})
        write(self.top, {'few.js': edited(few_changed), 'many.js': edited(many_changed), 'short.js': '// added\n'})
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
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/#few.js'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        for name in ('few', 'many', 'few, a smaller pane', 'many, a smaller pane'):
            for place, seen in steps[name].items():
                with self.subTest(f'{name}: {place}'):
                    # In the smaller pane there is no room for 126 marks apart: near ones run together.
                    self.look(seen, len(few_changed) if name.startswith('few') else None, 5 if 'smaller' in name else 40)
            self.assertEqual(steps[name]['top']['box'][0], 0)
            self.assertAlmostEqual(steps[name]['end']['box'][1], steps[name]['end']['height'], delta=1)
        self.assertEqual(steps['few']['2000 on screen']['changesOnScreen'], [2000, 2010])
        self.assertEqual(steps['few']['2000 over the screen']['changesOnScreen'], [2010])

        def middle(seen):
            return seen['scrollTop'] + seen['height'] / 2

        # A mark pressed brings its change to the middle, though the mark is taller than the change by hundreds of lines.
        self.assertEqual(steps['pressed']['changesOnScreen'], [4900])
        self.assertLess(steps['dragged']['scrollTop'], steps['pressed']['scrollTop'])
        self.assertAlmostEqual(steps['pressed']['box'][0] - steps['dragged']['box'][0], 100, delta=1)
        self.assertEqual(steps['draggedToTop']['scrollTop'], 0)
        end = steps['draggedToEnd']
        self.assertAlmostEqual(end['scrollTop'], end['scrollHeight'] - end['height'], delta=1)
        self.assertEqual(steps['dropped']['scrollTop'], end['scrollTop'])
        self.assertAlmostEqual(middle(steps['halfway']) / steps['halfway']['scrollHeight'], 0.5, delta=0.05)
        self.assertGreater(steps['wheeled']['scrollTop'], 0)
        self.assertEqual(steps['short']['box'], [0, steps['short']['height']])
        self.assertEqual(len(steps['short']['marks']), 1)

    def look(self, seen, mark_count, runs_least):
        top, bottom = seen['box']
        self.assertGreaterEqual(bottom - top, 31)
        self.assertTrue(seen['isTaken'])
        self.assertEqual(seen['others'], ['hidden'] * 3)
        inside = [mark for mark in seen['marks'] if mark[1] > top and mark[0] < bottom]
        self.assertEqual(bool(inside), bool(seen['changesOnScreen']))
        if mark_count:
            # Each change has its own mark, 3px to its 32, and those on screen are the ones in it.
            self.assertEqual(len(seen['marks']), mark_count)
            self.assertEqual(len(inside), len(seen['changesOnScreen']))
            for mark in seen['marks']:
                self.assertAlmostEqual(mark[1] - mark[0], 3, delta=1)
        else:
            self.assertGreater(len(seen['marks']), runs_least)


if __name__ == '__main__':
    unittest.main()
