"""The review page in a browser: in a rendered doc, Accept at a selection takes the lines of the source the text
selected comes from, and no more of its block, which stays to review; Unaccept of the same selection takes them
back. In a block edited, added, removed, wrapped anew or replaced, across two blocks, and in a spec's other file.
A comment made at a selection is on those lines too, and marks the words selected alone.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. The server is redpen's own, on a free port, over the scratch home.
"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

import scratch
import test_review
from scratch import listed, repo, review, reviewed, write
from test_page_held import answered, chrome, free_port, node

# The steps, in the page: {wsUrl, pageUrl, cases} on argv, cases {opened, accepted, selections: {name: [from, to]}}:
# the file shown and the one accepted in, by their names, and the text each selection runs from and to in the
# doc. Prints {steps, errors} as JSON: what the buttons at each selection said, what was accepted, and so again
# at the same selection once it was.
driver = r"""
const [wsUrl, pageUrl, given] = process.argv.slice(2);
const cases = JSON.parse(given);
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
    await sleep(50);
  }
  throw new Error(`timed out: ${what}${errors.length ? `; the page's errors: ${errors.join(' | ')}` : ''}`);
};
await send('Page.enable');
await send('Runtime.enable');
await send('Page.navigate', { url: pageUrl });
await until(`document.querySelectorAll('#list button.file').length >= 1`, 'the files listed');
await evaluate(`(() => {
  const api = '../../api/' + location.pathname.split('/')[3];
  const doc = () => document.querySelector('#renderedDoc').contentDocument;
  const fetched = path => fetch(api + path).then(r => r.json());
  window.keyOf = name => fetched('/files').then(({ files }) => files.find(file => file.path.endsWith('/' + name)).key);
  window.acceptedText = async name => (await fetched('/file/' + await keyOf(name))).texts.base.text;
  // Selects from the first text of the doc that reads from, to the end of the next that reads to.
  window.select = (from, to) => {
    const walker = doc().createTreeWalker(doc().querySelector('main'), 4);
    const range = doc().createRange();
    let isStarted = false;
    for (let text = walker.nextNode(); text; text = walker.nextNode()) {
      if (text.parentElement.closest('.chip, summary')) {
        continue;
      }
      const start = isStarted ? 0 : text.data.indexOf(from);
      if (start < 0) {
        continue;
      }
      if (!isStarted) {
        range.setStart(text, start);
        isStarted = true;
      }
      const end = text.data.indexOf(to, start);
      if (end >= 0) {
        range.setEnd(text, end + to.length);
        const selection = doc().defaultView.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        return selection.toString();
      }
    }
    return null;
  };
  const marked = name => [...doc().defaultView.CSS.highlights.get(name) || []].map(range => range.toString().replace(/\\s+/g, ' ')).join(' | ');
  window.buttons = () => {
    const chip = doc().querySelector('.chip.floating');
    const button = chip && [...chip.querySelectorAll('button')].find(button => /^(Una|A)ccept$/.test(button.textContent));
    return button ? { label: button.textContent, isOff: button.disabled, title: button.title, said: [...chip.querySelectorAll('.said')].map(node => node.textContent) } : null;
  };
  window.waiting = () => ({ added: marked('waitingAdded'), removed: marked('waitingRemoved') });
  window.commented = () => [['needs', 'waits', 'done'].map(marked).filter(Boolean).join(' | '), marked('commentedCurrent'), marked('commentedWhole')];
  window.press = () => [...doc().querySelectorAll('.chip.floating button')].find(button => /^(Una|A)ccept$/.test(button.textContent)).click();
  window.clear = () => doc().defaultView.getSelection().removeAllRanges();
})()`);
await evaluate(`keyOf(${JSON.stringify(cases.opened)}).then(key => {
  if (!location.hash.includes(key)) {
    document.querySelector('#list button.file[data-key="' + key + '"]')?.click();
  }
})`);
const shown = `!document.querySelector('#rendered').hidden && document.querySelector('#renderedDoc').contentDocument?.querySelector('main')`;
await until(`Boolean(${shown})`, 'the doc rendered');
const accepted = () => evaluate(`acceptedText(${JSON.stringify(cases.accepted)})`);
const first = await accepted();
const steps = {};
// What the buttons say at the selection, once they say it for this one; what they accept once pressed.
const at = async ([from, to], isSame) => {
  await until(`${shown}.textContent.includes(${JSON.stringify(from)})`, `the doc drawn for ${from}`);
  const before = await accepted();
  const selected = await evaluate(`clear(), select(${JSON.stringify(from)}, ${JSON.stringify(to)})`);
  if (selected === null) {
    throw new Error(`not in the doc: ${from} … ${to}`);
  }
  // Longer than the page waits for the selection to rest.
  await sleep(500);
  const step = await until('buttons()', `the buttons at ${from} … ${to}`);
  if (!step.isOff) {
    await evaluate('press()');
    for (const end = Date.now() + 5000; Date.now() < end && await accepted() === before;) {
      await sleep(50);
    }
    await sleep(500);
  }
  return { ...step, accepted: await accepted(), waiting: await evaluate('waiting()') };
};
for (const [name, selection] of Object.entries(cases.selections)) {
  const accept = await at(selection);
  steps[name] = { accept, back: accept.accepted === first ? null : await at(selection) };
  // Each starts with nothing accepted, whatever the one before it left.
  if (await accepted() !== first) {
    steps[name].isLeft = true;
    break;
  }
}
// A comment made at each selection: the lines it went on, and the words the doc then marks as commented.
const box = `(document.querySelector('#renderedDoc').contentDocument.querySelector('.threads textarea') || document.querySelector('#renderedThreads textarea'))`;
for (const [name, [from, to]] of Object.entries(cases.comments || {})) {
  await evaluate(`clear(), select(${JSON.stringify(from)}, ${JSON.stringify(to)})`);
  await sleep(500);
  await until(`(() => {
    const button = [...document.querySelector('#renderedDoc').contentDocument.querySelectorAll('.chip.floating button')].find(button => button.textContent === 'Revise');
    button?.click();
    return Boolean(button);
  })()`, `Revise at ${from}`);
  await until(`Boolean(${box})`, `the comment box at ${from}`);
  await evaluate(`(() => {
    const field = ${box};
    field.value = ${JSON.stringify(name)};
    field.dispatchEvent(new Event('input'));
    field.closest('.thread').querySelector('.foot button.main').click();
  })()`);
  const made = await until(`fetch('../../api/' + location.pathname.split('/')[3] + '/files').then(r => r.json()).then(({ threads }) => threads.find(thread => JSON.stringify(thread).includes(${JSON.stringify(name)})) || null)`, `the comment at ${from}`);
  await until(`!${box}`, `the comment sent at ${from}`);
  await sleep(300);
  const head = await evaluate(`[...document.querySelector('#renderedDoc').contentDocument.querySelectorAll('.thread'), ...document.querySelectorAll('#renderedThreads .thread')]
    .find(thread => thread.textContent.includes(${JSON.stringify(name)}))?.querySelector('.place')?.textContent || ''`);
  steps[name] = { lines: [made.side, made.start, made.end], key: made.key, marks: await evaluate('commented()'), words: made.shown, head };
}
console.log(JSON.stringify({ steps, errors }));
process.exit(0);
"""

before = """# Doc

## Edited

Kept first line of the steps,
kept second line of the steps,
kept third line of the steps.

## Added

Before them.

## Gone

Old one of the rules that go,
old two of the rules that go,
old three of the rules that go.

## Wrapped

The page asks the wallet once
for a payment and shows
what came of it.

## Replaced

Quick brown foxes jump over
lazy dogs in meadows.

End.
"""
now = """# Doc

## Edited

Kept first line of the new steps,
kept second line of the steps,
kept third line of the last steps.

## Added

Before them.

Added one is a line,
added two is a line,
added three is a line.

Next one is a line,
next two is a line.

## Gone

## Wrapped

The page asks the payer's own wallet
once for a payment and shows
what came of it.

## Replaced

Every quick fox ships
payment support nowadays over
lazy dogs without asking first.

End.
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class AcceptAtASelectionInARenderedDoc(unittest.TestCase):
    maxDiff = None

    def stepped(self, session, cases):
        """What the driver's steps on the review were."""
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        server = subprocess.Popen([sys.executable, str(scratch.code.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        answered(f'{base}/')
        profile = tempfile.mkdtemp(prefix='chrome-', dir=scratch.home)
        devtools = free_port()
        browser = subprocess.Popen([chrome, '--headless=new', f'--remote-debugging-port={devtools}', f'--user-data-dir={profile}',
                                    '--no-first-run', '--no-default-browser-check', '--use-mock-keychain', '--window-size=1400,900', 'about:blank'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(browser.wait)
        self.addCleanup(browser.kill)
        answered(f'http://127.0.0.1:{devtools}/json/version')
        pages = [page for page in json.loads(answered(f'http://127.0.0.1:{devtools}/json/list')) if page['type'] == 'page']
        script = pathlib.Path(profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), pages[0]['webSocketDebuggerUrl'], f'{base}/code/s/{session}/', json.dumps(cases)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        found = json.loads(ran.stdout.strip().splitlines()[-1])
        self.assertEqual(found['errors'], [])
        return found['steps']

    def test_accept_takes_the_lines_selected_alone_and_unaccept_at_the_same_selection_takes_them_back(self):
        top = repo({'c.md': before})
        write(top, {'c.md': now})
        steps = self.stepped(review.git_review(str(top), 'HEAD', ''), {'opened': 'c.md', 'accepted': 'c.md', 'selections': {
            'a line of an edited paragraph': ['third', 'third'],
            'a line of it that reads as it did': ['second', 'second'],
            'a line of an added paragraph': ['added two', 'two is'],
            'the end of one and the start of the next': ['added three', 'Next one'],
            'a line of a removed paragraph': ['old two', 'old two'],
            'a line of a paragraph wrapped anew': ['once for', 'once for'],
            'a line of a new paragraph in the place of another': ['payment support', 'nowadays'],
            'all of it': ['Every quick', 'asking first.'],
        }})
        edited = before.replace('third line of the steps', 'third line of the last steps')
        wrapped = before.replace('The page asks the wallet once\nfor a', "The page asks the payer's own wallet\nonce for a")
        replaced = 'Quick brown foxes jump over\nlazy dogs in meadows.\n'
        wanted = {
            'a line of an edited paragraph': edited,
            'a line of it that reads as it did': before,
            # A paragraph of its own till the rest is accepted: it stands against none of its neighbours.
            'a line of an added paragraph': before.replace('them.\n', 'them.\n\nadded two is a line,\n'),
            'the end of one and the start of the next':
                before.replace('them.\n', 'them.\n\nadded three is a line.\n\nNext one is a line,\n'),
            'a line of a removed paragraph': before.replace('old two of the rules that go,\n', ''),
            # Its words went from line to line: taken alone, one line would lose some, or have them twice.
            'a line of a paragraph wrapped anew': wrapped,
            # The paragraph it replaces, not selected, stays to review.
            'a line of a new paragraph in the place of another': before.replace(replaced, f'{replaced}\npayment support nowadays over\n'),
            'all of it': before.replace(replaced, 'Every quick fox ships\npayment support nowadays over\nlazy dogs without asking first.\n'),
        }
        for name, text in wanted.items():
            with self.subTest(name):
                self.assertEqual(steps.get(name, {}).get('accept', {}).get('accepted'), text)
        # Nothing to accept there: the button is off, and says so.
        still = steps['a line of it that reads as it did']['accept']
        self.assertEqual((still['label'], still['isOff']), ('Accept', True))
        self.assertIn('Nothing', still['title'])
        for name, step in steps.items():
            if step['back']:
                with self.subTest(f'{name}, back'):
                    self.assertEqual((step['accept']['label'], step['back']['label'], step['back']['accepted']), ('Accept', 'Unaccept', before))
        # The buttons say which lines, and what still waits in the block is marked, not what is accepted.
        added = steps['a line of an added paragraph']['accept']
        self.assertIn('line 14 of the source', added['said'])
        self.assertEqual(added['waiting']['added'], 'Added one is a line | added three is a line | Next one is a line, next two is a line')
        self.assertEqual(steps['a line of a removed paragraph']['accept']['waiting']['removed'],
                         'Old one of the rules that go | old three of the rules that go')

    def test_a_comment_at_a_selection_is_on_its_lines_and_marks_its_words_alone(self):
        top = repo({'c.md': before})
        write(top, {'c.md': now})
        chosen = {
            'on a line of an added paragraph': (['added two', 'two is'], ['disk', 14, 14], 'added two is'),
            # The first of them on line 13, and read on all of its lines.
            'on words that several lines read': (['one is a line,', 'one is a line,'], ['disk', 13, 13], 'one is a line,'),
            'on the end of one paragraph and the start of the next': (['three is', 'Next one'], ['disk', 15, 17], 'three is a line. Next one'),
            # As a drag leaves it: from the middle of a word to the middle of one.
            'on parts of words': (['xt two', 'two is a li'], ['disk', 18, 18], 'xt two is a li'),
            'on a line of a removed paragraph': (['old two', 'two of'], ['orig', 16, 16], 'old two of'),
            'on a line of an edited paragraph': (['third line', 'line of the'], ['disk', 7, 7], 'third line of the'),
        }
        steps = self.stepped(review.git_review(str(top), 'HEAD', ''), {
            'opened': 'c.md', 'accepted': 'c.md', 'selections': {}, 'comments': {name: given for name, (given, _, _) in chosen.items()}})
        for name, (_, lines, words) in chosen.items():
            with self.subTest(name):
                self.assertEqual(steps[name]['lines'], lines)
                if words:
                    self.assertIn(words, ' | '.join(steps[name]['marks'][:2]).split(' | '))
                # None is marked on its whole block.
                self.assertEqual(steps[name]['marks'][2], '')

    def test_a_comment_over_a_change_quotes_the_text_it_is_on_and_none_of_the_words_removed(self):
        steps_of = lambda last: f'# Doc\n\nIf the result of the keys algorithm is null, return {last}.\n\nOld one that goes.\n\nEnd.\n'
        top = repo({'c.md': steps_of('failure')})
        write(top, {'c.md': steps_of('the outcome of running the abort of the whole setup')})
        chosen = {
            'over the change': (['If the result', 'the whole setup'], ['disk', 3, 3]),
            'on the words removed alone': (['failure', 'failure'], ['orig', 3, 3]),
        }
        steps = self.stepped(review.git_review(str(top), 'HEAD', ''), {
            'opened': 'c.md', 'accepted': 'c.md', 'selections': {}, 'comments': {name: given for name, (given, _) in chosen.items()}})
        at = steps['over the change']
        said = 'If the result of the keys algorithm is null, return the outcome of running the abort of the whole setup'
        self.assertEqual((at['lines'], at['words']), (['disk', 3, 3], said))
        # Its head has them cut at a word.
        self.assertEqual(at['head'], 'On “If the result of the keys algorithm is null, return the outcome of running the…”')
        # Marked in the doc all the same, from the first of them to the last, the words removed between them.
        self.assertIn(said.replace('return ', 'return failure'), ' | '.join(at['marks'][:2]).split(' | '))
        self.assertEqual(at['marks'][2], '')
        at = steps['on the words removed alone']
        self.assertEqual((at['lines'], at['words'], at['head']), (['orig', 3, 3], 'failure', 'On “failure”'))

    def test_so_it_does_in_a_spec_s_other_file_than_the_one_open(self):
        section = '<h2>A</h2>\n<p>Gamma.</p>\n'
        top = repo({'spec/index.html': test_review.RenderedSpec.index, 'spec/section/a.html': section, 'spec/example.txt': '<b>as text</b>\n'})
        write(top, {'spec/index.html': test_review.RenderedSpec.index.replace('Intro text.', 'Intro words.'),
                    'spec/section/a.html': section + '<p>\n  Added one is a line,\n  added two is a line,\n  added three is a line.\n</p>\n'})
        rv = reviewed(top)
        # Its renders are kept as the page would post them, for ReSpec itself is not in the scratch spec.
        spec = test_review.RenderedSpec()
        pending = spec.rendered(rv, 'left=orig&right=disk', listed(rv)['spec/index.html']['key'])['pending']
        rv.keep_renders([{'id': item['id'], 'html': spec.render(rv, side)} for item, side in zip(pending, ('orig', 'disk'))])
        steps = self.stepped(rv.session, {'opened': 'index.html', 'accepted': 'a.html', 'selections': {'a line': ['added two', 'added two']}})
        self.assertEqual(steps['a line']['accept']['accepted'], section + '  added two is a line,\n')
        self.assertEqual((steps['a line']['back']['label'], steps['a line']['back']['accepted']), ('Unaccept', section))


if __name__ == '__main__':
    unittest.main()
