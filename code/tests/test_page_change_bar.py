"""The review page in a browser: the buttons under a change keep to the code in sight. Where it is narrow they go on as
many rows as they need, the lines under them moved down by as much; the words on the keys, with the focus outside the
page, stand whole beside them or not at all, and neither they nor the keys' letters make a row more at a phone's width.

Drives the page in headless Google Chrome over the DevTools protocol, from a Node script (Node's own WebSocket);
skipped where either is missing. GitHub is not asked: what it said is in the record, and its API is a dead address.
"""
import os, unittest

import scratch
import test_page_talk_fold
from test_page_held import chrome, node

# Of each change's bar, at a window's width, with the focus in the page and outside it: the rows of its buttons, its
# height and the room the editor keeps for it, the buttons past the code in sight, the keys' letters shown, and whether
# the words on the keys are, whole.
bar_steps = r"""
await until(`document.querySelectorAll('#editor .changeBar').length === 2`, 'the changes drawn');
const barsAt = async (width, isFocused) => {
  await send('Emulation.setDeviceMetricsOverride', { width, height: 1000, deviceScaleFactor: 1, mobile: false });
  await evaluate(`(document.body.classList.toggle('unfocused', ${!isFocused}), true)`);
  await sleep(500);
  return evaluate(`(() => {
    const editor = monaco.editor.getEditors().find(editor => editor.getContainerDomNode().closest('#editor') && editor.getModel()?.getValue().includes('line 1\\n'));
    const strip = [...document.querySelectorAll('#editor .changeStrip')].map(node => node.getBoundingClientRect()).find(at => at.width > 0);
    return [...document.querySelectorAll('#editor .changeBar')].map((bar, index) => {
      const line = [1, 12][index];
      const buttons = [...bar.querySelectorAll('button')];
      const note = bar.querySelector('.keysNote');
      return {
        rows: new Set(buttons.map(button => button.offsetTop)).size,
        height: bar.offsetHeight,
        room: editor.getTopForLineNumber(line + 1) - editor.getTopForLineNumber(line) - editor.getOption(monaco.editor.EditorOption.lineHeight),
        past: buttons.filter(button => button.getBoundingClientRect().right > strip.left).map(button => button.textContent),
        letters: buttons.filter(button => !['none', 'normal'].includes(getComputedStyle(button, '::after').content)).length,
        isNoted: note.offsetHeight > 0 && note.scrollHeight <= note.clientHeight && note.scrollWidth <= note.clientWidth && note.getBoundingClientRect().right <= strip.left,
      };
    });
  })()`);
};
for (const width of [1400, 375, 320]) {
  steps[`focused${width}`] = await barsAt(width, true);
  steps[`unfocused${width}`] = await barsAt(width, false);
}
steps.wideAgain = await barsAt(1400, true);
"""


@unittest.skipUnless(os.path.exists(chrome) and node, 'needs Google Chrome and Node')
class ChangeBar(unittest.TestCase):
    reviewed = test_page_talk_fold.TalkFold.reviewed
    seen = test_page_talk_fold.TalkFold.seen

    def test_a_change_s_buttons_keep_to_the_code_in_sight(self):
        # A line far longer than the window, which the code is scrolled sideways for: the bar is no wider for it.
        now = ''.join(f'line {n}\n' for n in range(1, 40)) + 'long ' * 100 + '\n'
        steps = self.seen(self.reviewed('a.py', now.replace('line 1\n', 'old\n').replace('line 12\n', 'older\n'), now), bar_steps)
        one = {'rows': 1, 'height': 24, 'room': 24, 'past': [], 'letters': 0, 'isNoted': False}
        two = {**one, 'rows': 2, 'height': 46, 'room': 46}
        current = {**one, 'letters': 3}
        self.assertEqual(steps, {
            'focused1400': [current, one], 'unfocused1400': [{**one, 'isNoted': True}, one],
            'focused375': [one, one], 'unfocused375': [one, one],
            'focused320': [two, two], 'unfocused320': [two, two],
            'wideAgain': [current, one],
        })


if __name__ == '__main__':
    unittest.main()
