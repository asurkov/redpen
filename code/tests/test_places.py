"""Where the page finds a thread's lines in its text (code/page/places.js's placed()), run in Node; skipped
where Node is missing."""
import json, pathlib, subprocess, tempfile, unittest

import scratch
from test_page_held import node


@unittest.skipUnless(node, 'needs Node')
class PlacedThreads(unittest.TestCase):
    def placed(self, thread, lines):
        """[start, end] of a thread in a text of these lines."""
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            # Named .mjs, as Node takes a module's name.
            module = pathlib.Path(folder) / 'places.mjs'
            module.write_bytes((scratch.code / 'page/places.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text("import { placed } from './places.mjs';\n"
                              'const [thread, lines] = JSON.parse(process.argv[2]);\n'
                              "const { start, end } = placed(thread, line => lines[line - 1] ?? '', lines.length);\n"
                              'console.log(JSON.stringify([start, end]));\n')
            ran = subprocess.run([node, str(script), json.dumps([thread, lines])], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout)

    def test_an_outdated_thread_the_server_placed_stays_there_and_another_goes_to_its_quote(self):
        lines = ['a', '    } else {', 'b', 'c', 'case kManifest:', 'd']
        thread = {'start': 5, 'end': 5, 'quote': '  } else {', 'isOutdated': True}
        self.assertEqual(self.placed({**thread, 'isPlaced': True}, lines), [5, 5])
        # An outdated one of GitHub's has its old number alone, so it is found by its quote.
        self.assertEqual(self.placed(thread, lines), [2, 2])


if __name__ == '__main__':
    unittest.main()
