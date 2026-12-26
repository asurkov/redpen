"""The review page's editor in a browser: texts shown in place of others whose comparison is still to come, as when a file
changes on disk and is opened anew at once, are compared, the others are let go with their comparison, and nothing fails.
So with the diff shown, and hidden, where an unseen editor compares.

The editor compares edited texts a moment after the edit, on a timer; the timer is held here till the new texts are
compared, the one moment at which the old ones' comparison would find its texts gone.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing.
"""
import os, unittest

import scratch
import test_page_since_comment
from scratch import repo, reviewed, write
from test_page_held import chrome, node

steps = r"""
// The page's own file is open by then: its texts, in the page's editor, are in every count below.
await until(`window.monaco && monaco.editor.getModels().length`, 'the open file in the editor');
const compared = isDiffHidden => evaluate(`(async () => {
  const { DiffView } = await import('/code/page/editor.js');
  const place = document.body.appendChild(document.createElement('div'));
  place.style.cssText = 'position: fixed; inset: 0';
  const view = new DiffView(place, {});
  const show = (path, right, place) => {
    const settled = new Promise(resolve => (view.whenSettled = resolve));
    view.show({ path, left: 'one\\ntwo\\nthree\\n', right, changeActions: [], canSplice: true, sides: { left: 'base', right: 'disk' }, threads: [], place, isDiffHidden: ${isDiffHidden} });
    return settled;
  };
  const before = monaco.editor.getModels().length;
  await show('/a.txt', 'one\\nTWO\\nthree\\n');
  const { modified: first } = view.editor.getModel();
  const held = [];
  const { setTimeout } = window;
  window.setTimeout = (act, ms, ...more) => (ms === 200 ? held.push(act) : setTimeout(act, ms, ...more));
  show('/a.txt', 'one\\nTWO!\\nthree\\n', 'kept');
  window.setTimeout = setTimeout;
  const draw = view.drawBars;
  view.drawBars = by => {
    if (by.getLineChanges()) {
      held.splice(0).forEach(act => act());
    }
    draw.call(view, by);
  };
  const heldCount = held.length;
  await show('/b.txt', 'one\\ntwo\\nthree\\nfour\\n');
  await new Promise(resolve => setTimeout(resolve, 500));
  place.remove();
  return { isHeld: heldCount > 0, isLetGo: first.isDisposed(), added: monaco.editor.getModels().length - before,
    changes: view.changes.map(change => change.modifiedStartLineNumber) };
})()`);
steps.shown = await compared(false);
steps.hidden = await compared(true);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class Comparison(unittest.TestCase):
    def test_texts_shown_before_are_let_go_with_their_comparison(self):
        top = repo({'a.py': 'old\n'})
        write(top, {'a.py': 'new\n'})
        # The page raising no error is stepped()'s to check.
        at = test_page_since_comment.ChangedSinceYourComment.stepped(self, reviewed(top).session, steps)
        self.assertEqual(at['shown'], {'isHeld': True, 'isLetGo': True, 'added': 2, 'changes': [4]})
        self.assertEqual(at['hidden'], {'isHeld': True, 'isLetGo': True, 'added': 4, 'changes': [4]})


if __name__ == '__main__':
    unittest.main()
