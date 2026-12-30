"""Where the page finds a thread's lines in its text (code/page/places.js's placed()), run in Node, and where the
server finds them (standing_place() in code/review.py), the same; skipped where Node is missing."""
import json, pathlib, subprocess, tempfile, unittest

import scratch
from scratch import review
from test_page_held import node


@unittest.skipUnless(node, 'needs Node')
class PlacedThreads(unittest.TestCase):
    def found(self, thread, lines, by):
        """What by, a function of places.js, says of a thread in a text of these lines: [start, end], and True
        after them where its own are gone; whether nothing tells where they are; and whether it is astray then."""
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            # Named .mjs, as Node takes a module's name.
            module = pathlib.Path(folder) / 'places.mjs'
            module.write_bytes((scratch.code / 'page/places.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text(f"import {{ {by} }} from './places.mjs';\n"
                              'const [thread, lines] = JSON.parse(process.argv[2]);\n'
                              f"const {{ start, end, isGone, isUntold, isAstray }} = {by}(thread, line => lines[line - 1] ?? '', lines.length);\n"
                              'console.log(JSON.stringify([isGone ? [start, end, true] : [start, end], Boolean(isUntold), Boolean(isAstray)]));\n')
            ran = subprocess.run([node, str(script), json.dumps([thread, lines])], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout)

    def told(self, by, *given):
        """What by, a function of places.js, returns of these."""
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            (pathlib.Path(folder) / 'places.mjs').write_bytes((scratch.code / 'page/places.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text(f"import {{ {by} }} from './places.mjs';\nconsole.log(JSON.stringify({by}(...JSON.parse(process.argv[2]))));\n")
            ran = subprocess.run([node, str(script), json.dumps(given)], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout)

    def test_the_words_an_older_comment_kept_of_both_texts_are_read_by_its_lines(self):
        quote = '<li>\n  If the [=keys=] are null, return the result of running [=abort setup=].\n</li>'
        for name, shown, words in (
                ('two texts run together', 'If the keys are null, return failurethe result of running abort setup.',
                 'If the keys are null, return the result of running abort setup.'),
                ('one text, from the middle of a word', 'eys are null, return the res', 'eys are null, return the res'),
                # A link empty in the source, which the render names.
                ('words its lines have not', 'the keys (see Key Store) are null', 'the keys (see Key Store) are null'),
                ('other words', 'Nothing alike', 'Nothing alike')):
            with self.subTest(name):
                self.assertEqual(self.told('unmixedWords', shown, quote), words)

    def test_words_too_long_are_cut_at_a_word(self):
        self.assertEqual(self.told('cutWords', 'return the result of it', 80), 'return the result of it')
        self.assertEqual(self.told('cutWords', 'return the result of it', 15), 'return the…')
        self.assertEqual(self.told('cutWords', 'return the result of it', 17), 'return the result…')
        self.assertEqual(self.told('cutWords', 'null, return', 8), 'null…')
        self.assertEqual(self.told('cutWords', 'x' * 20, 8), f"{'x' * 8}…")

    def placed(self, thread, lines, by='placed'):
        """[start, end] of a thread in a text of these lines, and True after them where its own are gone
        (standingPlace() alone says so)."""
        stands, is_untold, _ = self.found(thread, lines, by)
        # The server finds the same for the lists of threads, by the same rules in review.py.
        if by == 'standingPlace' and not thread.get('isGone'):
            start, end, is_gone, *told = review.standing_place(thread, lines)
            self.assertEqual(([start, end, True] if is_gone else [start, end], told), (stands, [is_untold]))
        return stands

    def test_a_thread_whose_lines_were_rewritten_stands_between_the_lines_around_them_or_that_cannot_be_told(self):
        note = {'start': 2, 'end': 2, 'quote': 'The wallet keeps the key pair.', 'before': '<p>', 'after': '</p>'}
        rewritten = 'A wallet always keeps the pair.'
        long = 'over ' * 100
        for name, thread, lines, place, is_untold in (
                ('between lines the text has once', {**note, 'before': 'over', 'after': 'under'}, ['x', 'y', 'over', '', 'Unlike it.', '', 'under'], [5, 5], False),
                ('of several such, the most alike', note, ['<p>', 'Another one.', '</p>', '<p>', rewritten, '</p>'], [5, 5], False),
                ('more lines than there were', note, ['<p>', 'Another one.', '</p>', '<p>', 'A wallet keeps', 'the pair.', '</p>'], [5, 6], False),
                ('fewer', {**note, 'end': 3, 'quote': 'The wallet keeps\nthe key pair.'}, ['a', '<p>', rewritten, '</p>', '<p>', 'b', '</p>'], [3, 3], False),
                ('at the ends of the text', {**note, 'before': '', 'after': ''}, ['Unlike it.', 'Nor this.'], [1, 2], False),
                # Kept with a comment, a long line is cut.
                ('a long line around', {**note, 'before': long[:400], 'after': 'under'}, ['x', 'y', long + 'more', 'Unlike it.', 'under'], [4, 4], False),
                ('several, none alike', note, ['<p>', 'Another one.', '</p>', '<p>', 'Unlike it.', '</p>'], [2, 2], True),
                ('the lines around rewritten too', note, ['<div>', rewritten, '</div>', 'z'], [2, 2], True),
                ('far more than there was', {**note, 'before': 'over', 'after': 'under'}, ['over', *['z'] * 14, 'under'], [2, 2], True),
                ('no lines around kept', {'start': 2, 'end': 2, 'quote': 'gone'}, ['a', 'b', 'c'], [2, 2], True),
                ('on removed lines', {**note, 'anchorSide': 'disk'}, ['x', '<p>', rewritten, '</p>'], [2, 2], True),
                ('no quote', {'start': 2, 'end': 2, 'quote': ''}, ['a', 'b', 'c'], [2, 2], False),
                ('read as it was', note, ['x', note['quote'], 'y'], [2, 2], False)):
            with self.subTest(name):
                self.assertEqual(self.placed(thread, lines, by='standingPlace'), place)
                self.assertEqual(review.standing_place(thread, lines)[3], is_untold)

    def test_a_thread_nothing_tells_the_place_of_is_astray_but_where_its_number_has_lines_that_read_like_its_own(self):
        note = {'start': 2, 'end': 2, 'quote': 'The wallet keeps the key pair.', 'before': '<p>', 'after': '</p>'}
        for name, thread, lines, is_astray in (
                ('other text', note, ['a', 'Unlike it.', 'b'], True),
                ('a blank line', note, ['a', '', 'b'], True),
                ('past the end of the text', {**note, 'start': 9, 'end': 9}, ['a', 'b'], True),
                ('running past it', {**note, 'end': 9}, ['a', 'Unlike it.'], True),
                ('lines that read like its own', note, ['a', 'A wallet always keeps the pair.', 'b'], False),
                ('told', note, ['<p>', 'Unlike it.', '</p>'], False),
                ('deleted', note, ['<p>', '</p>'], False),
                ('on removed lines', {**note, 'anchorSide': 'disk'}, ['a', 'Unlike it.', 'b'], False)):
            with self.subTest(name):
                self.assertEqual(self.found(thread, lines, by='standingPlace')[2], is_astray)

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
