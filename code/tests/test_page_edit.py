"""The review page in a browser: Edit makes the open file's text one to type in, its letters no keys of the page's;
a change of the file on disk meanwhile takes nothing typed away, and Save then writes nothing over it; another
file does not open over an edit not saved; Cancel asks before it lets one go; Save (Cmd+S) writes the file, and the
page shows its changes with their bars again; a file of mixed line endings is not edited. A doc shown rendered is
edited in its source, at the place it stood at, and shows rendered there again.

Drives the page as test_page_held.py does, with its server, its browser and the head of its script.
"""
import json, os, pathlib, subprocess, unittest

import test_page_held
from scratch import git, write
from test_page_held import chrome, node

# argv: {wsUrl, pageUrl, file}, file the one edited, on disk; prints {steps} as JSON.
driver_head = test_page_held.driver.split("// The open file's editor", 1)[0].replace(
    "import { writeFileSync } from 'node:fs';", "import { readFileSync, writeFileSync } from 'node:fs';") + r"""
const shown = `monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor .modified') && editor.getModel())`;
const text = `${shown}?.getModel().getValue()`;
const pressed = label => `(() => { const button = [...document.querySelectorAll('#fileActions button')].find(button => button.textContent === '${label}'); button?.click(); return Boolean(button); })()`;
const buttons = `[...document.querySelectorAll('#fileActions button')].map(button => button.textContent)`;
const bars = `document.querySelectorAll('#editor .changeBar').length`;
const said = `document.getElementById('toast').textContent`;
const held = `!document.getElementById('held').hidden`;
const opened = name => `(() => { const row = [...document.querySelectorAll('#list .file')].find(row => row.textContent.includes('${name}')); row?.click(); return Boolean(row); })()`;
const name = `document.getElementById('filePath').textContent`;
const onDisk = () => readFileSync(file, 'utf8');
// Typed at the end of the first line, key by key, as a and n are the page's keys out of an edit.
const typed = async letters => {
  await evaluate(`(${shown}.setPosition({ lineNumber: 1, column: 100 }), ${shown}.focus(), true)`);
  for (const letter of letters) {
    const key = { key: letter, code: `Key${letter.toUpperCase()}`, windowsVirtualKeyCode: letter.toUpperCase().charCodeAt(0) };
    await send('Input.dispatchKeyEvent', { type: 'keyDown', text: letter, ...key });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
  }
};
const save = async () => {
  const key = { key: 's', code: 'KeyS', windowsVirtualKeyCode: 83, modifiers: 4 };
  await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
};
"""
driver = driver_head + r"""
await until(`${text}?.includes('TWO') && ${bars} === 1`, 'a.txt shown with its bar');

// Edit: Save and Cancel alone in the bar, no bar at a change, and letters are text.
await until(pressed('Edit'), 'Edit');
await until(`${buttons}.includes('Save')`, 'Save');
steps['buttons'] = await evaluate(buttons);
steps['bars in the edit'] = await evaluate(bars);
await typed('an');
steps['typed'] = await evaluate(text);

// Another file is not opened over it, and Cancel asks before it lets it go.
await evaluate(opened('b.txt'));
await until(`${said}.includes('first')`, 'the word on another file').catch(() => {});
steps['said of another file'] = await evaluate(said);
steps['typed after another file'] = await evaluate(text);

// The file changed on disk: the edit stays, the page says so, and Save writes nothing over the change.
writeFileSync(file, 'one\nTWO\nthree\nfour\n');
steps['held at a change'] = await until(held, 'the bar at a change on disk').catch(() => false);
steps['typed under the change'] = await evaluate(text);
await save();
await until(`${said}.startsWith('Not saved')`, 'Save refused');
steps['disk at a refused Save'] = onDisk();
steps['typed after the refused Save'] = await evaluate(text);
await evaluate(pressed('Cancel'));
steps['buttons at Cancel'] = await evaluate(buttons);
await evaluate(pressed('Discard my edit'));
await until(`${text}?.includes('four') && ${buttons}.includes('Edit')`, 'the file as it is');
steps['shown after Cancel'] = await evaluate(text);
steps['held after Cancel'] = await evaluate(held);

// Saved by Cmd+S: the file on disk, then the page as it was, not to type in, the changes' bars back.
await until(pressed('Edit'), 'Edit again');
await until(`${buttons}.includes('Save')`, 'Save again');
await typed('an');
await save();
await until(`${buttons}.includes('Edit')`, 'the edit saved');
steps['disk after Save'] = onDisk();
steps['said at Save'] = await evaluate(said);
steps['bars after Save'] = await until(bars, 'the bars after Save');
steps['read only after Save'] = await evaluate(`${shown}.getOption(monaco.editor.EditorOption.readOnly)`);
await evaluate(`(document.querySelector('#toast button').click(), true)`);
await until(`${text} === 'one\\nTWO\\nthree\\nfour\\n'`, 'Undo drawn');
steps['disk after Undo'] = onDisk();

// Mixed line endings, which the editor would make one.
await evaluate(opened('mixed.txt'));
await until(`${name}.includes('mixed.txt')`, 'mixed.txt shown');
await until(pressed('Edit'), 'Edit of mixed.txt');
await until(`${said}.startsWith('Not edited here')`, 'mixed.txt refused');
steps['buttons at mixed.txt'] = await evaluate(buttons);
steps['errors'] = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""

# The same of a long doc, d.md, shown rendered: argv's file is it.
rendered_driver = driver_head + r"""
const frame = `document.querySelector('#renderedDoc').contentDocument`;
const isRendered = `!document.querySelector('#rendered').hidden && ${frame}?.querySelectorAll('p').length > 50`;
const atRendered = (words, does) => `(() => { const block = [...${frame}.querySelectorAll('p')].find(block => block.textContent === '${words}'); return (${does})(block); })()`;
const place = `Math.round(${frame}.defaultView.scrollY)`;
const inSight = `${shown}.getVisibleRanges().map(range => [range.startLineNumber, range.endLineNumber])[0]`;
const cursor = `${shown}.getPosition().lineNumber`;
const renderedButton = `document.querySelector('#fileActions button[title^="Rendered:"]')`;
await until(opened('d.md'), 'd.md listed');
await until(`${name}.includes('d.md') && ${renderedButton}`, 'd.md shown');
await evaluate(`(${renderedButton}.click(), true)`);
await until(isRendered, 'the doc rendered');
steps['buttons'] = await evaluate(buttons);

// The first Edit of the page, far from the change: its line in the middle.
await evaluate(atRendered('Part 70.', 'block => (block.scrollIntoView(), true)'));
await sleep(300);
await until(pressed('Edit'), 'the first Edit');
await until(`${buttons}.includes('Save')`, 'Save at first');
steps['in sight first'] = await evaluate(inSight);
await evaluate(pressed('Cancel'));
await until(`${isRendered} && ${buttons}.includes('Edit')`, 'rendered after the first Edit');

// At the change, the current one: its line.
await evaluate(atRendered('Part 6.', "block => (block.scrollIntoView({ block: 'center' }), true)"));
await sleep(300);
await until(pressed('Edit'), 'Edit at the change');
await until(`${buttons}.includes('Save')`, 'Save at the change');
steps['cursor at the change'] = await evaluate(cursor);
steps['buttons in the edit'] = await evaluate(buttons);
await evaluate(pressed('Cancel'));
await until(`${isRendered} && ${buttons}.includes('Edit')`, 'rendered after Cancel');

// Scrolled far from it: the line of the first block in sight, and the doc there again once it is saved.
await evaluate(atRendered('Part 70.', 'block => (block.scrollIntoView(), true)'));
await sleep(300);
const before = await evaluate(place);
await until(pressed('Edit'), 'Edit far down');
await until(`${buttons}.includes('Save')`, 'Save far down');
steps['cursor far down'] = await evaluate(cursor);
steps['in sight far down'] = await evaluate(inSight);
await evaluate(`(${shown}.trigger('test', 'cursorEnd', null), true)`);
for (const letter of ['a', 'n']) {
  const key = { key: letter, code: `Key${letter.toUpperCase()}`, windowsVirtualKeyCode: letter.toUpperCase().charCodeAt(0) };
  await send('Input.dispatchKeyEvent', { type: 'keyDown', text: letter, ...key });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', ...key });
}
await save();
await until(`${isRendered} && ${buttons}.includes('Edit')`, 'rendered after Save');
steps['line on disk'] = onDisk().split('\n').filter(line => line.startsWith('Part 70.'));
steps['rendered after Save'] = await until(atRendered('Part 70.an', 'Boolean'), 'the edit in the doc');
steps['moved by'] = Math.abs(await evaluate(place) - before);

// Mixed line endings: not edited, and rendered still.
await evaluate(opened('mixed.md'));
await until(`${name}.includes('mixed.md') && !document.querySelector('#rendered').hidden`, 'mixed.md rendered');
await until(pressed('Edit'), 'Edit of mixed.md');
await until(`${said}.startsWith('Not edited here')`, 'mixed.md refused');
steps['rendered still'] = await until(`!document.querySelector('#rendered').hidden && ${buttons}.includes('Edit')`, 'mixed.md rendered still');
steps['errors'] = errors;
console.log(JSON.stringify({ steps }));
ws.close();
process.exit(0);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class EditInTheBrowser(unittest.TestCase):
    def setUp(self):
        test_page_held.HeldDrawingInTheBrowser.setUp(self)
        write(self.top, {'mixed.txt': 'one\r\ntwo\nthree\n'})
        self.session = test_page_held.review.git_review(str(self.top), 'HEAD', '')

    def driven(self, script_text, name):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(script_text)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', str(self.top / name)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        return json.loads(ran.stdout.strip().splitlines()[-1])['steps']

    def test_a_doc_shown_rendered_is_edited_in_its_source_where_it_stands(self):
        parts = [f'Part {number}.' for number in range(1, 101)]
        write(self.top, {'d.md': '\n\n'.join(parts) + '\n', 'mixed.md': 'one\n\ntwo\n'})
        git(self.top, 'add', '-A')
        git(self.top, 'commit', '-qm', 'docs')
        parts[4] = 'Part five.'
        write(self.top, {'d.md': '\n\n'.join(parts) + '\n', 'mixed.md': 'one\r\n\ntwo, more\n', 'a.txt': 'ONE\n'})
        self.session = test_page_held.review.git_review(str(self.top), 'HEAD', '')
        steps = self.driven(rendered_driver, 'd.md')
        self.assertIn('Edit', steps['buttons'])
        self.assertIn('Diff', steps['buttons'])
        self.assertEqual(steps['cursor at the change'], 9)
        self.assertEqual(steps['buttons in the edit'], ['Save', 'Cancel'])
        # Part 70 is on line 139; the block over it may show its last pixels.
        self.assertIn(steps['cursor far down'], (137, 139))
        first, last = steps['in sight far down']
        self.assertTrue(first <= 139 <= last, steps['in sight far down'])
        # In the middle, also as the editor comes in sight for the first time.
        first, last = steps['in sight first']
        self.assertLess(abs((first + last) / 2 - 139), 6, steps['in sight first'])
        self.assertLess(steps['moved by'], 5)
        self.assertEqual(steps['line on disk'], ['Part 70.an'])
        self.assertTrue(steps['rendered after Save'])
        self.assertTrue(steps['rendered still'])
        self.assertEqual(steps['errors'], [])

    def test_the_open_file_is_edited_saved_and_kept_from_what_changes_meanwhile(self):
        steps = self.driven(driver, 'a.txt')
        self.assertEqual(steps['buttons'], ['Save', 'Cancel'])
        self.assertEqual(steps['bars in the edit'], 0)
        self.assertEqual(steps['typed'], 'onean\nTWO\nthree\n')
        self.assertIn('Save your edit of a.txt first', steps['said of another file'])
        self.assertEqual(steps['typed after another file'], steps['typed'])
        self.assertTrue(steps['held at a change'])
        self.assertEqual(steps['typed under the change'], steps['typed'])
        self.assertEqual(steps['disk at a refused Save'], 'one\nTWO\nthree\nfour\n')
        self.assertEqual(steps['typed after the refused Save'], steps['typed'])
        self.assertEqual(steps['buttons at Cancel'], ['Save', 'Discard my edit'])
        self.assertEqual(steps['shown after Cancel'], 'one\nTWO\nthree\nfour\n')
        self.assertFalse(steps['held after Cancel'])
        self.assertEqual(steps['disk after Save'], 'onean\nTWO\nthree\nfour\n')
        self.assertIn('Edited a.txt', steps['said at Save'])
        self.assertGreater(steps['bars after Save'], 0)
        self.assertTrue(steps['read only after Save'])
        self.assertEqual(steps['disk after Undo'], 'one\nTWO\nthree\nfour\n')
        self.assertNotIn('Save', steps['buttons at mixed.txt'])
        self.assertEqual(steps['errors'], [])


if __name__ == '__main__':
    unittest.main()
