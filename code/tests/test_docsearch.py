"""What Find finds in a doc shown rendered (code/page/docsearch.js's readDoc() and foundMatches()), run in Node on
the doc's text in pieces, as the page reads them off it; skipped where Node is missing."""
import json, pathlib, subprocess, tempfile, unittest

import scratch
from test_page_held import node


def removed(text, **more):
    return {'text': text, 'isRemoved': True, **more}


def added(text, **more):
    return {'text': text, 'isAdded': True, **more}


def block(text, **more):
    return {'text': text, 'isBroken': True, **more}


@unittest.skipUnless(node, 'needs Node')
class FoundInADoc(unittest.TestCase):
    def found(self, query, *pieces):
        """The matches of a query in a doc of these pieces, a plain string one of no marks: each the words of its
        parts, joined by | where one part ends and the next begins."""
        pieces = [{'text': piece} if isinstance(piece, str) else piece for piece in pieces]
        with tempfile.TemporaryDirectory(dir=scratch.home) as folder:
            # Named .mjs, as Node takes a module's name.
            module = pathlib.Path(folder) / 'docsearch.mjs'
            module.write_bytes((scratch.code / 'page/docsearch.js').read_bytes())
            script = pathlib.Path(folder) / 'run.mjs'
            script.write_text("import { readDoc, foundMatches } from './docsearch.mjs';\n"
                              'const [pieces, query] = JSON.parse(process.argv[2]);\n'
                              'const matches = foundMatches(readDoc(pieces), query);\n'
                              'console.log(JSON.stringify(matches.map(match => match.map(({ piece, from, to }) => pieces[piece].text.slice(from, to)).join("|"))));\n')
            ran = subprocess.run([node, str(script), json.dumps([pieces, query])], capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout)

    def test_a_phrase_is_found_whatever_its_letters_case_its_tags_and_its_lines(self):
        for name, query, pieces, matches in (
                ('each, in order', 'wallet', ['A wallet, the Wallet, no purse, WALLETS.'], ['wallet', 'Wallet', 'WALLET']),
                ('across a link', 'run the disconnect a wallet algorithm', ['Run the ', 'disconnect a wallet', ' algorithm.'],
                 ['Run the |disconnect a wallet| algorithm']),
                ('across a word in two tags', 'walletAddress', ['wallet', 'Address'], ['wallet|Address']),
                ('across lines wrapped in the source', 'no wallet is connected', ['no wallet\n      is', '\n  ', ' connected'], ['no wallet\n      is|\n|connected']),
                ('typed with blanks around, and more within', '  no   wallet ', ['There is no wallet.'], ['no wallet']),
                ('across blocks', 'title the text', [block('A title'), block('The text')], ['title|The text']),
                ('not as one word across blocks', 'titlethe', [block('A title'), block('The text')], []),
                ('nothing typed', '  ', ['Any text'], []),
                ('what the doc does not have', 'purse', ['A wallet'], []),
                ('overlapping none', 'aa', ['aaaaa'], ['aa', 'aa'])):
            with self.subTest(name):
                self.assertEqual(self.found(query, *pieces), matches)

    def test_what_a_reader_cannot_tell_apart_is_the_same(self):
        for name, query, text, match in (
                ('a curled quote', "user's \"wallet\"", 'the user’s “wallet”', 'user’s “wallet”'),
                ('a straight one', 'user’s', "the user's", "user's"),
                ('a hyphen no line breaks at', 'pre-paid', 'a pre\u2011paid card', 'pre\u2011paid'),
                ('a blank no line breaks at', '10 USD', 'costs 10\u00a0USD', '10\u00a0USD'),
                ('a soft hyphen', 'connection', 'connec\u00adtion', 'connec\u00adtion'),
                ('a letter whose small one is two characters', 'stanbul x', 'İstanbul x', 'stanbul x')):
            with self.subTest(name):
                self.assertEqual(self.found(query, text), [match])

    def test_in_a_diff_a_phrase_is_found_as_the_doc_reads_now_and_as_it_read_before(self):
        reworded = ['Run the store ', removed('max rate of pay'), added('wallet connection'), ' algorithm']
        for name, query, pieces, matches in (
                ('now, over the struck-out words', 'run the store wallet connection algorithm', reworded, ['Run the store |wallet connection| algorithm']),
                ('before, over the added ones', 'run the store max rate of pay algorithm', reworded, ['Run the store |max rate of pay| algorithm']),
                ('the struck-out words alone', 'rate of pay', reworded, ['rate of pay']),
                ('never the two as one', 'pay wallet', reworded, []),
                ('nor run together', 'paywallet', reworded, []),
                ('in what did not change, once', 'run the store', reworded, ['Run the store']),
                ('in both, in the doc\'s order', 'pay', ['Pay. ', removed('Pay less. '), added('Pay more. '), 'Pay on.'], ['Pay', 'Pay', 'Pay', 'Pay']),
                ('a block removed whole', 'let interval be', [block('Before it.'), removed('Let ', isBroken=True), removed('interval'), removed(' be one.'), block('After it.')],
                 ['Let |interval| be']),
                ('across a block removed whole', 'before it. after it.', [block('Before it.'), removed('Let it be.', isBroken=True), block('After it.')],
                 ['Before it.|After it.']),
                ('no word across the edges of one', 'it.after', [block('Before it.'), removed('Let it be.', isBroken=True), 'After it.'], [])):
            with self.subTest(name):
                self.assertEqual(self.found(query, *pieces), matches)


if __name__ == '__main__':
    unittest.main()
