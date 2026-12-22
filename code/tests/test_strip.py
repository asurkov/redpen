"""The strip beside the code, its one scale for the gray box and the marks (code/page/strip.js), run in Node over
files of many shapes, scrolled all the way down; skipped where Node is missing."""
import json, pathlib, subprocess, tempfile, unittest

import scratch
from test_page_held import node

# Files by name: {content, view, changes: [[top, bottom]]}, in pixels. Prints of each its scale and, at every
# scroll top looked at, the box, the marks and what is on screen.
driver = r"""
import { boxTopAt, markInStrip, placeInContent, placeInStrip, scrollTopAt, stripScale } from './strip.mjs';
const files = JSON.parse(process.argv[2]);
const seen = {};
for (const [name, { content, view, changes }] of Object.entries(files)) {
  const parts = changes.map(([top, bottom]) => ({ top, bottom }));
  const scale = stripScale(content, view, parts);
  const looks = [];
  const tops = Array.from({ length: 201 }, (_, step) => scale.scrollHeight * step / 200);
  // Around each change's crossing of the screen's edges, line by line.
  for (const { top, bottom } of [...parts.slice(0, 6), ...parts.slice(-6)]) {
    for (let by = -40; by <= 40; by += 5) {
      tops.push(top + by, bottom + by, top - view + by, bottom - view + by);
    }
  }
  for (const scrollTop of [...new Set(tops)].filter(at => at >= 0 && at <= scale.scrollHeight).sort((one, other) => one - other)) {
    const boxTop = boxTopAt(scale, scrollTop);
    looks.push({
      scrollTop, boxTop,
      back: scrollTopAt(scale, boxTop),
      marks: parts.map(part => { const { top, bottom } = markInStrip(scale, scrollTop, part); return [top, bottom]; }),
      trips: [0.1, 0.5, 0.9].map(share => placeInStrip(scale, scrollTop, placeInContent(scale, scrollTop, share * view)) - share * view),
    });
  }
  seen[name] = { boxHeight: scale.boxHeight, scrollHeight: scale.scrollHeight, looks };
}
console.log(JSON.stringify(seen));
"""

line = 18


def lines(*spans):
    return [[(first - 1) * line, last * line] for first, last in spans]


files = {
    'few': {'content': 5270 * line, 'view': 667, 'changes': lines((684, 685), (940, 943))},
    'near': {'content': 5270 * line, 'view': 667, 'changes': lines((1, 1), (2000, 2000), (2010, 2010), (2020, 2020), (5270, 5270))},
    'many': {'content': 5000 * line, 'view': 667, 'changes': lines(*((at, at + at % 4) for at in range(7, 4990, 31)))},
    'crowded': {'content': 9000 * line, 'view': 300, 'changes': lines(*((at, at) for at in range(3, 8990, 12)))},
    'tall': {'content': 5000 * line, 'view': 667, 'changes': lines((100, 1400), (1403, 1403), (3000, 3100))},
    'small pane': {'content': 5270 * line, 'view': 90, 'changes': lines((684, 685), (940, 943))},
    'middling': {'content': 120 * line, 'view': 667, 'changes': lines((60, 60), (62, 62))},
    'short': {'content': 667, 'view': 667, 'changes': lines((5, 5))},
}


@unittest.skipUnless(node, 'needs Node')
class StripScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            # Named .mjs, as Node takes a module's name.
            (pathlib.Path(folder) / 'strip.mjs').write_bytes((scratch.code / 'page/strip.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text(driver)
            ran = subprocess.run([node, str(script), json.dumps(files)], capture_output=True, text=True, timeout=60)
        if ran.returncode:
            raise AssertionError(ran.stderr)
        cls.seen = json.loads(ran.stdout)

    def test_a_mark_is_in_the_box_just_when_its_change_is_on_screen(self):
        for name, seen in self.seen.items():
            file = files[name]
            with self.subTest(name):
                for look in seen['looks']:
                    box = [look['boxTop'], look['boxTop'] + seen['boxHeight']]
                    for (top, bottom), mark in zip(file['changes'], look['marks']):
                        shown = min(bottom, look['scrollTop'] + file['view']) - max(top, look['scrollTop'])
                        inside = min(mark[1], box[1]) - max(mark[0], box[0])
                        # At the very edge neither is by more than a rounding.
                        if shown >= 1:
                            self.assertGreater(inside, 0, look['scrollTop'])
                        elif shown <= 0:
                            self.assertLessEqual(inside, 1e-6, look['scrollTop'])
                        # Whole on screen, whole in the box.
                        if shown >= bottom - top:
                            self.assertGreaterEqual(inside, mark[1] - mark[0] - 1e-6)

    def test_the_box_is_far_taller_than_a_small_changes_mark_and_every_mark_is_seen(self):
        for name, seen in self.seen.items():
            file = files[name]
            with self.subTest(name):
                self.assertGreaterEqual(seen['boxHeight'], min(32, file['view'] / 3))
                for look in seen['looks']:
                    for (top, bottom), mark in zip(file['changes'], look['marks']):
                        self.assertGreaterEqual(mark[1] - mark[0], 3 - 1e-6)
                        self.assertGreaterEqual(mark[0], -1e-6)
                        self.assertLessEqual(mark[1], file['view'] + 1e-6)
                        if bottom - top <= 4 * line and file['content'] > 4000 * line and file['view'] > 100:
                            self.assertLessEqual(mark[1] - mark[0], seen['boxHeight'] / 5)

    def test_a_scroll_moves_the_box_one_way_from_end_to_end_with_no_jump(self):
        for name, seen in self.seen.items():
            file = files[name]
            with self.subTest(name):
                looks = seen['looks']
                self.assertEqual(looks[0]['boxTop'], 0)
                self.assertAlmostEqual(looks[-1]['boxTop'] + seen['boxHeight'], file['view'], delta=1e-6)
                for before, after in zip(looks, looks[1:]):
                    scrolled = after['scrollTop'] - before['scrollTop']
                    moved = after['boxTop'] - before['boxTop']
                    self.assertGreater(moved, 0)
                    # A screen scrolled moves the box by its own height at most, and past a change at the file's
                    # very end by its mark's 3px more.
                    self.assertLessEqual(moved, scrolled / file['view'] * seen['boxHeight'] + 3 + 1e-6)
                    self.assertLessEqual(moved, scrolled * max(3 / line, seen['boxHeight'] / file['view']) + 1e-6)

    def test_a_mark_out_of_sight_stands_still_and_one_in_sight_moves_smoothly(self):
        for name, seen in self.seen.items():
            file = files[name]
            with self.subTest(name):
                for before, after in zip(seen['looks'], seen['looks'][1:]):
                    scrolled = after['scrollTop'] - before['scrollTop']
                    for (top, bottom), was, now in zip(file['changes'], before['marks'], after['marks']):
                        isAbove = bottom <= before['scrollTop']
                        isBelow = top >= after['scrollTop'] + file['view']
                        if isAbove or isBelow:
                            self.assertAlmostEqual(was[0], now[0], delta=1e-6)
                        # A line's crossing of the edge takes its mark across it, 3px, over the box's own move.
                        self.assertLessEqual(abs(now[0] - was[0]), scrolled * (3 / line + max(3 / line, seen['boxHeight'] / file['view'])) + 1e-6)

    def test_near_changes_stand_apart_where_there_is_room(self):
        for name in ('few', 'near'):
            for look in self.seen[name]['looks']:
                view = files[name]['view']
                for (one, other), (mark, after) in zip(zip(files[name]['changes'], files[name]['changes'][1:]), zip(look['marks'], look['marks'][1:])):
                    # Both above the screen, or both below it: there the strip is at its closest.
                    if other[1] <= look['scrollTop'] or one[0] >= look['scrollTop'] + view:
                        self.assertGreaterEqual(after[0] - mark[1], 2 - 1e-3)

    def test_the_way_back_from_a_place_in_the_strip_is_the_way_there(self):
        for name, seen in self.seen.items():
            file = files[name]
            with self.subTest(name):
                for look in seen['looks']:
                    self.assertAlmostEqual(look['back'], look['scrollTop'], delta=1e-3)
                    for off in look['trips']:
                        self.assertAlmostEqual(off, 0, delta=1e-6)

    def test_a_file_the_box_is_tall_enough_for_is_to_scale(self):
        file, seen = files['middling'], self.seen['middling']
        scale = file['view'] / file['content']
        self.assertAlmostEqual(seen['boxHeight'], file['view'] * scale)
        for look in seen['looks']:
            self.assertAlmostEqual(look['boxTop'], look['scrollTop'] * scale, delta=1e-6)
        self.assertEqual(self.seen['short']['boxHeight'], files['short']['view'])


if __name__ == '__main__':
    unittest.main()
