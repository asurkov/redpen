"""Where the page finds a thread's lines in its text (code/page/places.js's placed()), run in Node, and where the
server finds them (standing_place() in code/review.py), the same; skipped where Node is missing."""
import json, pathlib, subprocess, tempfile, unittest

import scratch
from scratch import review
from test_page_held import node


@unittest.skipUnless(node, 'needs Node')
class PlacedThreads(unittest.TestCase):
    def placed(self, thread, lines, by='placed'):
        """[start, end] of a thread in a text of these lines, and True after them where its own are gone
        (standingPlace() alone says so)."""
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            # Named .mjs, as Node takes a module's name.
            module = pathlib.Path(folder) / 'places.mjs'
            module.write_bytes((scratch.code / 'page/places.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text(f"import {{ {by} }} from './places.mjs';\n"
                              'const [thread, lines] = JSON.parse(process.argv[2]);\n'
                              f"const {{ start, end, isGone }} = {by}(thread, line => lines[line - 1] ?? '', lines.length);\n"
                              'console.log(JSON.stringify(isGone ? [start, end, true] : [start, end]));\n')
            ran = subprocess.run([node, str(script), json.dumps([thread, lines])], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        stands = json.loads(ran.stdout)
        # The server finds the same for the lists of threads, by the same rules in review.py.
        if by == 'standingPlace' and not thread.get('isGone'):
            start, end, is_gone = review.standing_place(thread, lines)
            self.assertEqual([start, end, True] if is_gone else [start, end], stands)
        return stands

    def test_an_outdated_thread_the_server_placed_stays_there_and_another_goes_to_its_quote(self):
        lines = ['a', '    } else {', 'b', 'c', 'case kManifest:', 'd']
        thread = {'start': 5, 'end': 5, 'quote': '  } else {', 'isOutdated': True}
        self.assertEqual(self.placed({**thread, 'isPlaced': True}, lines), [5, 5])
        # An outdated one of GitHub's has its old number alone, so it is found by its quote.
        self.assertEqual(self.placed(thread, lines), [2, 2])

    def test_a_thread_whose_lines_were_deleted_stands_where_they_stood_and_not_at_lines_that_begin_as_they_did(self):
        stands = lambda thread, lines: self.placed(thread, lines, by='standingPlace')
        note = {'start': 4, 'end': 6, 'quote': '<p>\nfirst\n</p>', 'before': 'over', 'after': 'under'}
        now = ['a', 'b', 'over', '', 'under', '<p>', 'second', '</p>']
        self.assertEqual(stands(note, now), [3, 3, True])
        # Said by the server, which has the text they were in: on the line it gives.
        self.assertEqual(stands({'start': 2, 'end': 2, 'quote': note['quote'], 'isGone': True}, now), [2, 2, True])
        # At the top of the text, on its first line.
        self.assertEqual(stands({**note, 'start': 1, 'end': 3, 'before': ''}, ['under', 'z']), [1, 1, True])
        # A comment not sent yet is not a thread: its box stays with its quote.
        self.assertEqual(self.placed(note, now), [6, 8])

    def test_a_thread_stands_at_its_quote_where_its_lines_were_not_deleted_or_that_cannot_be_told(self):
        stands = lambda thread, lines: self.placed(thread, lines, by='standingPlace')
        thread = {'start': 2, 'end': 2, 'quote': 'said', 'before': 'over', 'after': 'under'}
        for name, lines, place in (('still there', ['x', 'over', 'said', 'under'], [3, 3]),
                                   ('rewritten', ['over', 'said anew', 'under'], [2, 2]),
                                   ('moved', ['over', 'under', 'x', 'said'], [4, 4]),
                                   ('two such pairs', ['over', 'under', 'over', 'under'], [2, 2])):
            with self.subTest(name):
                self.assertEqual(stands(thread, lines), place)

    def test_of_several_copies_of_its_quote_a_thread_stands_at_the_one_it_was_made_on(self):
        lines = ['a', '  }', 'b', '  }', '', 'c', '  }', 'd']
        for name, thread, place in (('the lines around it', {'start': 2, 'quote': '  }', 'nth': 0, 'before': 'c', 'after': 'd'}, [7, 7]),
                                    ('which copy it was', {'start': 6, 'quote': '  }', 'nth': 1}, [4, 4]),
                                    ('its own line', {'start': 4, 'quote': '  }'}, [4, 4]),
                                    ('the nearest, the one above first', {'start': 3, 'quote': '  }', 'nth': 9}, [2, 2]),
                                    ('several lines', {'start': 1, 'end': 3, 'quote': '\n  }\n\nc', 'before': 'b', 'after': '}'}, [4, 6]),
                                    ('no copy', {'start': 3, 'quote': 'gone'}, [3, 3])):
            with self.subTest(name):
                self.assertEqual(self.placed({'end': thread['start'], **thread}, lines, by='standingPlace'), place)


if __name__ == '__main__':
    unittest.main()
