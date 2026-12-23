"""The review page in a browser: Edit makes the open file's text one to type in, its letters no keys of the page's;
a change of the file on disk meanwhile takes nothing typed away, and Save then writes nothing over it; another
file does not open over an edit not saved; Cancel asks before it lets one go; Save (Cmd+S) writes the file, and the
page shows its changes with their bars again; a file of mixed line endings is not edited.

Drives the page as test_page_held.py does, with its server, its browser and the head of its script.
"""
import json, os, pathlib, subprocess, unittest

import test_page_held
from scratch import write
from test_page_held import chrome, node

# argv: {wsUrl, pageUrl, file}, file the one edited, on disk; prints {steps} as JSON.
driver = test_page_held.driver.split("// The open file's editor", 1)[0].replace(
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


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class EditInTheBrowser(unittest.TestCase):
    def setUp(self):
        test_page_held.HeldDrawingInTheBrowser.setUp(self)
        write(self.top, {'mixed.txt': 'one\r\ntwo\nthree\n'})
        self.session = test_page_held.review.git_review(str(self.top), 'HEAD', '')

    def test_the_open_file_is_edited_saved_and_kept_from_what_changes_meanwhile(self):
        script = pathlib.Path(self.profile) / 'drive.mjs'
        script.write_text(driver)
        ran = subprocess.run([node, str(script), self.ws, f'{self.base}/code/s/{self.session}/', str(self.top / 'a.txt')],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr or ran.stdout)
        steps = json.loads(ran.stdout.strip().splitlines()[-1])['steps']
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
