"""The review page in a browser: the gray box in the strip beside the editor, and on the scrollbar, stands for
the part of the file on screen on the scale of the changes' marks. In a long file the editor's own box is
held at 20px, several screens, and a change out of sight had its mark in it. Looked at down the file, with
the pane made smaller, and in another file, short, where the box is the whole strip.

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
await until(`${shown}?.getModel().getLineCount() > 1000 && document.querySelector('#editor .diffOverview')`, 'long.js shown');
await sleep(500);
// With the view scrolled to top: the boxes as drawn, [top, height] of each strip's, the part on screen on the
// marks' scale, and of the change at line 2000, whether its mark is in the box and whether it is on screen.
const look = top => evaluate(`(async () => {
  const editor = ${shown};
  editor.setScrollTop(${top});
  await new Promise(resolve => setTimeout(resolve, 200));
  const { height } = editor.getLayoutInfo();
  const scale = height / editor.getScrollHeight();
  const strips = ['.diffOverview', '.editor.modified .editor-scrollable > .scrollbar.vertical'];
  const boxes = strips.map(strip => {
    const style = getComputedStyle(document.querySelector('#editor ' + strip), '::after');
    return [parseFloat(style.top), parseFloat(style.height)];
  });
  const at = editor.getTopForLineNumber(2000) + 1;
  const [boxTop, boxHeight] = boxes[0];
  return {
    boxes,
    onScreen: [editor.getScrollTop() * scale, height * scale],
    isMarkInBox: at * scale >= boxTop && at * scale <= boxTop + boxHeight,
    isChangeOnScreen: at >= editor.getScrollTop() && at <= editor.getScrollTop() + height,
    native: getComputedStyle(document.querySelector('#editor .diffViewport')).backgroundColor,
    height,
  };
})()`);
const lineTop = await evaluate(`${shown}.getTopForLineNumber(2000)`);
const height = await evaluate(`${shown}.getLayoutInfo().height`);
steps.places = {
  top: await look(0),
  above: await look(lineTop - height - 300),
  at: await look(lineTop - 100),
  below: await look(lineTop + 300),
  end: await look(1e9),
};
await send('Emulation.setDeviceMetricsOverride', { width: 1200, height: 500, deviceScaleFactor: 1, mobile: false });
await until(`${shown}.getLayoutInfo().height < ${height}`, 'the pane made smaller');
await sleep(200);
steps.places.smaller = await look(lineTop - 100);
await evaluate(`([...document.querySelectorAll('#list *')].find(node => node.textContent.trim() === 'short.js').click(), true)`);
await until(`${shown}?.getModel().getLineCount() < 10`, 'short.js shown');
steps.short = await look(0);
steps.errors = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

base = [f'// line {number} plain text' for number in range(1, 5001)]
edited = list(base)
edited[1999] = 'const added = 1;'


@unittest.skipUnless(pathlib.Path(chrome).exists() and node, 'needs Google Chrome and Node')
class ScreenBox(unittest.TestCase):
    def setUp(self):
        self.top = repo({'long.js': '\n'.join(base) + '\n', 'short.js': '// one\n'})
        write(self.top, {'long.js': '\n'.join(edited) + '\n', 'short.js': '// added\n'})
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

    def test_the_gray_box_is_the_part_on_screen_on_the_scale_of_the_marks(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/#long.js'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        for place, seen in steps['places'].items():
            with self.subTest(place):
                for box in seen['boxes']:
                    self.assertAlmostEqual(box[0], seen['onScreen'][0], delta=0.5)
                    self.assertAlmostEqual(box[1], seen['onScreen'][1], delta=0.5)
                self.assertEqual(seen['isMarkInBox'], seen['isChangeOnScreen'])
                self.assertEqual(seen['isChangeOnScreen'], place in ('at', 'smaller'))
                self.assertEqual(seen['native'], 'rgba(0, 0, 0, 0)')
        self.assertEqual(steps['short']['boxes'][0], [0, steps['short']['height']])


if __name__ == '__main__':
    unittest.main()
