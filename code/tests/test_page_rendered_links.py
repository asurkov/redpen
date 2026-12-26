"""The links of a doc shown rendered: a click on one follows it, in a change and in text a change removed alike, into
the review where it leads there and apart from the page where it leads to the web; one that leads nowhere says so;
and its address, which the browser's own menu opens in a tab, is a link into the page, at the same place.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket),
with clicks the browser takes as the reader's (Input.dispatchMouseEvent); skipped where either is missing. The server
is redpen's own, on a free port, over the scratch home.
"""
import json, os, pathlib, re, subprocess, sys, tempfile, unittest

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
// What the page opens apart from it is noted, not opened.
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.opened = []; window.open = url => { opened.push(String(url)); return null; };` });
const doc = `document.querySelector('#renderedDoc').contentDocument`;
const link = text => `[...${doc}.querySelectorAll('main a')].find(a => a.textContent.replace(/\\s+/g, ' ').trim() === ${JSON.stringify(text)})`;
// Whether a doc shows, by its heading: the doc page names it by that too.
const drawn = title => `!document.querySelector('#rendered').hidden && ${doc}.querySelector('main h1').textContent.trim() === ${JSON.stringify(title)}`;
// Opens an address as a new tab does: none of the page before is left.
const load = async url => {
  await send('Page.navigate', { url: 'about:blank' });
  await until(`location.href === 'about:blank'`, 'the page before gone');
  await send('Page.navigate', { url });
};
const guide = async () => {
  await load(`${pageUrl}#docs/guide.md`);
  await until(drawn('Guide'), 'the guide drawn');
  await until(link('new link'), 'its links drawn');
  await sleep(300);
};
const middle = expression => evaluate(`(() => {
  const element = ${expression};
  element.scrollIntoView({ block: 'center' });
  const at = document.querySelector('#renderedDoc').getBoundingClientRect();
  const rect = element.getClientRects()[0];
  return [at.left + rect.left, at.top + rect.top + rect.height / 2, rect.width];
})()`);
const mouse = (type, x, y) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: type === 'mouseMoved' ? 0 : 1 });
const press = async expression => {
  const [x, y, width] = await middle(expression);
  await sleep(100);
  await mouse('mousePressed', x + width / 2, y);
  await mouse('mouseReleased', x + width / 2, y);
};
// The place a link led to: its words, edged and in sight.
const landed = `(() => {
  const place = ${doc}.querySelector('.landed');
  const rect = place?.getBoundingClientRect();
  return place && rect.top >= -1 && rect.top < ${doc}.defaultView.innerHeight ? place.textContent.trim() : '';
})()`;
const toast = `document.querySelector('#toast:not([hidden])')?.textContent`;

await guide();
steps.opened = {};
for (const text of ['new link', 'former page', 'whole link']) {
  await evaluate(`(opened.length = 0, true)`);
  await press(link(text));
  steps.opened[text] = await until(`opened.join(' ')`, `${text} opened`);
}
steps.isStruck = await evaluate(`Boolean(${link('former page')}.querySelector('del'))`);
await press(link('new place'));
steps.place = await until(landed, 'the new place');
await evaluate(`(${doc}.querySelector('.landed').classList.remove('landed'), true)`);
// Its heading was reworded with the change, and has another id by now.
await press(link('old place'));
steps.oldPlace = await until(landed, 'the old place');
await press(link('dead place'));
steps.dead = await until(toast, 'the dead link told of');
// Text selected across the two links, from the words before them to those after, is selected, and neither followed.
await evaluate(`(opened.length = 0, true)`);
const [x, y] = await middle(link('former page'));
const [lastX, , lastWidth] = await middle(link('new link'));
const end = lastX + lastWidth + 15;
await sleep(300);
await mouse('mousePressed', x - 45, y);
for (const at of [x, (x + end) / 2, end]) {
  await mouse('mouseMoved', at, y);
}
await mouse('mouseReleased', end, y);
await sleep(400);
steps.selected = await evaluate(`${doc}.getSelection().toString()`);
steps.isFollowedSelected = await evaluate(`opened.length > 0`);
await evaluate(`(${doc}.getSelection().removeAllRanges(), true)`);
// The change a link clicked is in is the current one, its Accept under it.
await sleep(400);
await press(link('new link'));
const accept = `[...${doc}.querySelectorAll('.chip button')].find(button => /^Accept/.test(button.textContent))`;
await until(accept, 'the Accept of the change of the link');
await press(accept);
steps.isAccepted = await until(`${link('new link')}.querySelector('ins').matches('.accepted')`, 'the change accepted');
await press(link('new file'));
await until(drawn('Other'), 'the other doc drawn');
steps.file = await until(landed, 'the place in the other doc');
// Opened by their addresses, as the browser's menu opens them in a tab.
await guide();
const addresses = await evaluate(`Object.fromEntries([['place', ${link('new place')}], ['file', ${link('new file')}], ['plain', ${link('plain file')}], ['web', ${link('new link')}]].map(([name, a]) => [name, a.href]))`);
steps.web = addresses.web;
await load(addresses.place);
await until(drawn('Guide'), 'the guide drawn in a tab');
steps.tabPlace = await until(landed, 'the place in a tab');
await load(addresses.file);
await until(drawn('Other'), 'the other doc drawn in a tab');
steps.tabFile = await until(landed, 'the place in the other doc in a tab');
await load(addresses.plain);
steps.tabPlain = await until(`document.querySelector('#rendered').hidden && document.querySelector('#filePath').title.endsWith('docs/plain.md')`, 'the unchanged file in a tab');
steps.errors = errors;
console.log(JSON.stringify({ steps }));
process.exit(0);
"""

old = {
    'docs/guide.md': """# Guide

Words that stay as they are, with a [former page](https://example.com/old) among them, go on here.

This old paragraph is rewritten whole and leads to its [old place](#old-section-of-it).

""" + 'A paragraph between.\n\n' * 30 + """## Old section of it

End.
""",
    'docs/other.md': '# Other\n\n' + 'A paragraph between.\n\n' * 30 + '## Second part\n\nEnd.\n',
    'docs/plain.md': '# Plain\n\nText.\n',
}
new = {
    'docs/guide.md': """# Guide

Words that stay as they are, with a [new link](https://example.com/new) among them, go on here.

Nothing here reads like that: [new place](#new-section-of-it), [new file](other.md#second-part), [plain file](plain.md), [dead place](#nowhere).

""" + 'A paragraph between.\n\n' * 30 + """## New section of it

End.

An added paragraph with a [whole link](https://example.com/whole).
""",
    'docs/other.md': '# Other\n\nAdded.\n\n' + 'A paragraph between.\n\n' * 30 + '## Second part\n\nEnd.\n',
}


class LinksInAWordDiff(unittest.TestCase):
    def diffed(self, was, now):
        page = review.shared('rendered_diff').block_diff(was, now, 'r')[0]
        return re.sub(r' class="chg"| data-[gk]="[^"]*"', '', page)

    def test_removed_words_that_were_a_link_are_one_still(self):
        self.assertEqual(self.diffed('<p>See the <a href="x">old name</a> and all of these words.</p>', '<p>See the and all of these words.</p>'),
                         '<p>See the <a href="x"><del>old name</del></a> and all of these words.</p>')
        self.assertEqual(self.diffed('<p>See the <a href="x">old name</a> and all of these words.</p>',
                                     '<p>See the <a href="y">new title</a> and all of these words.</p>'),
                         '<p>See the <a href="x"><del>old name</del></a><a href="y"><ins>new title</ins></a> and all of these words.</p>')

    def test_a_link_removed_inside_one_that_stays_is_left_out(self):
        page = self.diffed('<p>One <a href="x">two three</a> and <a href="y">four</a> of all these words.</p>',
                           '<p>One <a href="x">two and more</a> of all these words.</p>')
        self.assertNotIn('href="y"', page)

    def test_a_link_removed_from_the_start_of_an_item_now_a_paragraph_is_in_the_paragraph(self):
        page = self.diffed('<ul>\n<li><a href="x">Neither</a> changes with the permission given.</li>\n</ul>',
                           '<p>Test: nothing changes with the permission given.</p>')
        self.assertTrue(page.startswith('<p><a href="x"><del>Neither</del></a>'), page)

    def test_a_block_keeps_the_ids_its_places_had(self):
        self.assertEqual(self.diffed('<h2 id="old-name-of-it">Old name of it</h2>', '<h2 id="new-name-of-it">New name of it</h2>'),
                         '<h2 data-old-ids="old-name-of-it" id="new-name-of-it"><del>Old </del><ins>New </ins>name of it</h2>')
        # A link's own id is no place links lead to.
        self.assertNotIn('data-old-ids', self.diffed('<p>All of <a href="#x" id="ref-1">these words</a> here stay.</p>',
                                                     '<p>All of <a href="#x" id="ref-2">these words</a> here still stay.</p>'))


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class LinksInARenderedDoc(unittest.TestCase):
    def setUp(self):
        self.top = repo(old)
        write(self.top, new)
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

    def test_a_link_is_followed_from_a_change_and_by_its_address(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/'],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
        self.assertEqual(steps['errors'], [])
        # To the web: apart from the page, from words added, from words removed, and from a block added.
        self.assertEqual(steps['opened'], {'new link': 'https://example.com/new', 'former page': 'https://example.com/old',
                                           'whole link': 'https://example.com/whole'})
        self.assertTrue(steps['isStruck'])
        # To a place in the doc, one the old text alone names too, and to one in another file of the review.
        self.assertIn('New section of it', steps['place'])
        self.assertIn('section of it', steps['oldPlace'])
        self.assertEqual(steps['file'], 'Second part')
        self.assertEqual(steps['dead'], 'The doc shown has no place #nowhere.')
        self.assertIn('new link', steps['selected'])
        self.assertFalse(steps['isFollowedSelected'])
        self.assertTrue(steps['isAccepted'])
        # In a tab, redpen at the same places; a link to the web keeps its own address.
        self.assertIn('New section of it', steps['tabPlace'])
        self.assertEqual(steps['tabFile'], 'Second part')
        self.assertTrue(steps['tabPlain'])
        self.assertEqual(steps['web'], 'https://example.com/new')


if __name__ == '__main__':
    unittest.main()
