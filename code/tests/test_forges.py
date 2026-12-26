"""Tests of what the forges have alike: the server's half of each (class Forge in ../plugins/revisions.py) and
the page's (../page/forges.js) say the same of it, and either half has all that a review asks of a forge."""
import json, shutil, subprocess, unittest

from scratch import review

revisions = review.KINDS['revisions']
node = shutil.which('node')

# Where each forge says a file is among the change's, by its client, at no lines and at some of either side.
lines_of = {'none': (), 'one': ('R', 7, 7), 'several': ('R', 3, 5), 'base': ('L', 4, 4)}
info_of = {'github': {'pr': 'me/docs#7', 'head': 'a' * 40}, 'gerrit': {'cl': 'gerrit.example.com#77', 'project': 'proj/src', 'patchSet': 3}}

told = r'''
import { forgeOf, forges, placeOf } from %s;
const asked = %s;
const threads = { open: {}, resolved: { isResolved: true }, replied: { replied: 'a draft' } };
const got = Object.fromEntries(Object.entries(asked).map(([key, { filesUrl, anchor, lines }]) => {
  const forge = forgeOf(key);
  return [key, {
    members: Object.keys(forge).sort(), name: forge.name, change: forge.change, quickReplies: forge.quickReplies,
    isPlaceOf: placeOf({ origin: forge.name }) === forge && placeOf({ goesTo: forge.name }) === forge,
    settling: Object.fromEntries(Object.entries(threads).map(([name, thread]) => [name, forge.settling(thread).map(way => [way.label, way.resolved, way.word ?? null])])),
    urls: Object.fromEntries(Object.entries(lines).map(([name, at]) => [name, forge.lineUrl(filesUrl, anchor, at.length ? at : undefined)])),
  }];
}));
console.log(JSON.stringify({ got, forges: Object.keys(forges).filter(key => forgeOf(key)), none: forgeOf('now') ?? null }));
'''


class Source:
    """A review's source as far as a forge asks one of its change's addresses: nothing asked of the forge yet."""

    def __init__(self, info):
        self.of = info

    def forge_cache(self):
        return {}

    def hunks(self, relative):
        return []

    shown_hunks = hunks


class Forges(unittest.TestCase):
    def setUp(self):
        self.forges = {forge.key: forge(Source(info_of[forge.key])) for forge in revisions.forges}

    def test_each_says_all_a_review_asks_of_a_forge(self):
        self.assertEqual(set(self.forges), set(info_of))
        for key, forge in self.forges.items():
            with self.subTest(key):
                self.assertTrue(all(getattr(forge, name) for name in ('key', 'name', 'change', 'told_by', 'prefix', 'held', 'sends')))
                # What is not submitted from here says where it is.
                self.assertTrue(forge.events or forge.submit_needs)
        # A thread by the forge's own id: Gerrit's is in its id here, GitHub's is another, told with a token.
        self.assertEqual([self.forges[key].thread_ref(thread) for key, thread in (('gerrit', 'gr-12'), ('github', 'gh-12'))], ['12', None])

    def test_what_one_forge_alone_does_the_other_refuses(self):
        gerrit = self.forges['gerrit']
        for asked in (lambda: gerrit.submit(None, 'APPROVE'), lambda: gerrit.catch_up(None)):
            with self.assertRaises(review.Refusal) as refused:
                asked()
            self.assertEqual(refused.exception.status, 400)
        self.assertEqual((gerrit.is_behind(), gerrit.takes('a.cc', 'R', None, None), self.forges['github'].takes('a.md', 'R', None, None)), (False, True, False))

    def test_a_thread_reads_the_same_whichever_forge_it_is_from(self):
        shown = {key: forge.shown_thread(12, {'path': 'a'}, [{'id': 13, 'author': 'ana', 'text': 'Why?'}], url='u', canSettle=True, isResolved=False)
                 for key, forge in self.forges.items()}
        self.assertEqual(shown['github'], {'path': 'a', 'id': 'gh-12', 'origin': 'GitHub', 'canReply': True, 'url': 'u', 'canSettle': True, 'isResolved': False,
                                           'entries': [{'id': 'gh-13', 'by': 'github', 'author': 'ana', 'text': 'Why?'}]})
        self.assertEqual(json.loads(json.dumps(shown['github']).replace('gh-', 'gr-').replace('GitHub', 'Gerrit').replace('github', 'gerrit')), shown['gerrit'])

    @unittest.skipUnless(node, 'needs node')
    def test_the_page_s_half_of_each_agrees_with_the_server_s(self):
        asked = {key: {'filesUrl': forge.files_url(), 'anchor': forge.file_listing('docs/a b.md')['prAnchor'], 'lines': lines_of}
                 for key, forge in self.forges.items()}
        page = json.dumps((review.here / 'page/forges.js').as_uri())
        ran = subprocess.run([node, '--input-type=module', '-'], input=told % (page, json.dumps(asked)), capture_output=True, text=True, timeout=30)
        self.assertEqual(ran.stderr, '')
        said = json.loads(ran.stdout)
        got = said['got']
        self.assertEqual((set(said['forges']), said['none']), (set(self.forges), None))
        # Neither has a word the other lacks, for which the page would say undefined.
        self.assertEqual(got['github']['members'], got['gerrit']['members'])
        for key, forge in self.forges.items():
            with self.subTest(key):
                self.assertEqual((got[key]['name'], got[key]['change'], got[key]['isPlaceOf']), (forge.name, forge.change, True))
                self.assertEqual(set(got[key]['quickReplies']), set(forge.quick_replies))
                self.assertEqual(got[key]['urls'], {name: forge.line_url('docs/a b.md', lines) for name, lines in lines_of.items()})
        self.assertEqual(got['github']['settling'], {'open': [['Resolve', True, None]], 'resolved': [['Reopen', False, None]], 'replied': [['Resolve', True, None]]})
        self.assertEqual(got['gerrit']['settling'], {'open': [['Ack', True, 'Ack'], ['Done', True, 'Done']], 'resolved': [], 'replied': []})


if __name__ == '__main__':
    unittest.main()
