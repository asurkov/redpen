"""The review page in a browser: the line over a rendered doc with nothing marked while its source changed, a link's target
or a paragraph wrapped anew say, tells that the doc reads the same and how many changes of the source wait; one with a
change marked says how many are to review, and how many more the doc does not show.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing.
"""
import os, unittest

import scratch
import test_page_since_comment
from scratch import repo, reviewed, write
from test_page_held import chrome, node

# The line's parts over each doc named, in the diff and in After: the words, then the buttons.
steps = r"""
const files = `[...document.querySelectorAll('#list button.file')]`;
const line = `(() => {
  const bar = document.querySelector('#renderedBar');
  return bar.hidden ? null : [...bar.children].map(part => part.textContent);
})()`;
const renderedButton = `document.querySelector('#fileActions button[title^="Rendered:"][aria-pressed]')`;
const doc = `document.querySelector('#renderedDoc').contentDocument`;
await until(`document.querySelector('#fileActions')?.childElementCount`, 'a file open');
for (const [name, words] of NAMED) {
  await evaluate(`(${files}.find(button => button.textContent.includes(${JSON.stringify(name)}))?.click(), true)`);
  // Rendered is pressed only where the file shows in its source: a review of docs alone shows it rendered already.
  await until(`${renderedButton} && (!document.querySelector('#rendered').hidden || (${renderedButton}.getAttribute('aria-pressed') === 'false'
    && (window.toggled ||= (${renderedButton}.click(), true)), false)) && ${doc}?.body?.textContent.includes(${JSON.stringify(words)})`, `${name} rendered`);
  await sleep(300);
  steps[name] = await evaluate(line);
}
await evaluate(`([...document.querySelectorAll('button')].find(button => button.textContent.trim() === 'After').click(), true)`);
await sleep(300);
steps.after = await evaluate(line);
"""

same = ('# One\n\nAlpha, see [this](http://x).\n\nBeta gamma\ndelta.\n', '# One\n\nAlpha, see [this](http://y).\n\nBeta\ngamma delta.\n')
marked = ('# Two\n\nEpsilon, see [that](http://x).\n\nZeta eta.\n', '# Two\n\nEpsilon, see [that](http://y).\n\nZeta theta.\n')


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class SourceAlone(unittest.TestCase):
    def seen(self, files, named):
        """The line over each doc named, {name: words of it}, of a review of files, {path: (was, now)}."""
        top = repo({path: was for path, (was, _) in files.items()})
        write(top, {path: now for path, (_, now) in files.items()})
        given = f'const NAMED = {[list(pair) for pair in named.items()]};\n'
        return test_page_since_comment.ChangedSinceYourComment.stepped(self, reviewed(top).session, given + steps)

    def test_a_doc_that_reads_the_same_says_so_with_the_count_of_its_source_s_changes(self):
        at = self.seen({'one.md': same, 'two.md': marked, 'a.py': ('old\n', 'new\n')}, {'two.md': 'Epsilon', 'one.md': 'Alpha'})
        self.assertEqual(at['one.md'], ['The doc reads the same: only its source changed, 2 changes to accept', 'Accept them', 'Show source'])
        self.assertEqual(at['two.md'], ['1 of 1 to review', '1 source change to accept that the doc does not show', 'Accept it', 'Show source'])
        self.assertEqual(at['after'], ['After: the doc as it is now, nothing marked'])

    def test_the_doc_page_says_it_too(self):
        at = self.seen({'one.md': same}, {'one.md': 'Alpha'})
        self.assertEqual(at['one.md'], ['The doc reads the same: only its source changed, 2 changes to accept', 'Accept them', 'Show source'])
        self.assertIsNone(at['after'])


if __name__ == '__main__':
    unittest.main()
