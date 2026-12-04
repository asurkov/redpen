"""docdiff's plugins on a scratch repository with a base and a head commit, as a PR's review reads it:
where a comment's quote is in the PR's files (its line range and the text there), what a push to
GitHub sends, GitHub played by a stand-in, and where the page draws a comment's mark and what its Review
panel says of it, as headless Chrome renders it from a server of the test's own. docdiff keeps its state
in a scratch DOCDIFF_HOME.

Run them all: python3 -m unittest discover -s ~/.claude/skills/redpen/prose/tests
"""
import atexit, fcntl, http.server, json, os, pathlib, re, select, shutil, socket, subprocess, sys, tempfile, threading, time, unittest
import urllib.request

home = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix='docdiff-tests-')))
atexit.register(shutil.rmtree, home, ignore_errors=True)
os.environ['DOCDIFF_HOME'] = str(home / '.docdiff')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import docdiff  # noqa: E402  (after DOCDIFF_HOME: it reads it once)

review = next(m for m in docdiff.PLUGINS if m.__name__.endswith('review'))
github = next(m for m in docdiff.PLUGINS if m.__name__.endswith('github_pr'))

BASE = '# Notes\n\nAlpha beta gamma\ndelta epsilon.\nZeta eta theta.\n\nIota kappa lambda.\n'
HEAD = '# Notes\n\nAlpha beta gamma\ndelta epsilon.\nZeta eta theta.\n\nIota kappa lambda mu.\n'
# A head that adds a paragraph and the list after it, one change of two blocks; the paragraph starts on line 7.
STEPS = BASE.replace('Iota', "To frob a widget, given a gadget,\nperform the following steps:\n\n1. Let knob be the gadget's knob.\n"
                             "2. Turn knob.\n\nIota")
CHROME = next((c for c in ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', shutil.which('google-chrome'),
                           shutil.which('chromium')) if c and os.path.exists(c)), None)


def git(top, *args):
    return subprocess.run(['git', '-C', str(top), *args], check=True, capture_output=True, text=True).stdout.strip()


def pr_run(head=HEAD, base=BASE):
    """A repository with docs/a.md at a base and a head commit (base and head their texts), and the run of a
    review of it as a PR."""
    top = pathlib.Path(tempfile.mkdtemp(dir=home, prefix='repo-'))
    git(top, 'init', '-q')
    git(top, 'config', 'user.email', 'test@example.com')
    git(top, 'config', 'user.name', 'test')
    (top / 'docs').mkdir()
    (top / 'docs/a.md').write_text(base)
    git(top, 'add', '-A')
    git(top, 'commit', '-qm', 'base')
    base = git(top, 'rev-parse', 'HEAD')
    (top / 'docs/a.md').write_text(head)
    git(top, 'commit', '-qam', 'head')
    return {'repo': str(top), 'base': base, 'head': git(top, 'rev-parse', 'HEAD'), 'pr': 'owner/repo#1', 'paths': []}


def comment(quote, before='', body='nit'):
    """A comment of the page's on docs/a.md as the head reads it."""
    return {'id': 'c1', 'file': 'docs/a.md', 'side': 'R', 'quote': quote, 'before': before, 'after': '', 'body': body}


class Places(unittest.TestCase):
    def test_a_quote_over_lines_is_placed_at_their_range(self):
        run, c = pr_run(), comment('Alpha beta gamma delta epsilon.')
        review.locate(run, [c])
        g = c['github']
        self.assertEqual((g['path'], g['line'], g['end']), ('docs/a.md', 3, 4))
        self.assertTrue(g['href'].endswith('R3-R4'), g['href'])
        self.assertEqual(g['old'], ['Alpha beta gamma', 'delta epsilon.'])
        self.assertTrue(g['ranged'])

    def test_a_quote_on_one_line_has_no_range(self):
        run, c = pr_run(), comment('Iota kappa lambda mu.')
        review.locate(run, [c])
        self.assertEqual(c['github']['line'], 7)
        self.assertNotIn('end', c['github'])

    def test_a_suggestion_ending_with_the_next_line_takes_it_in(self):
        body = 'nit:\n\n```suggestion\nAlpha beta gamma, delta epsilon.\nZeta eta theta.\n```'
        run, c = pr_run(), comment('Alpha beta gamma delta epsilon.', body=body)
        review.locate(run, [c])
        g = c['github']
        self.assertEqual((g['line'], g['end']), (3, 5))
        self.assertTrue(g['href'].endswith('R3-R5'), g['href'])
        self.assertEqual(g['old'], ['Alpha beta gamma', 'delta epsilon.', 'Zeta eta theta.'])

    def test_file_text_is_the_file_at_the_revision(self):
        run = pr_run()
        self.assertEqual(review.file_text(run['repo'], run['base'], 'docs/a.md')[-2], 'Iota kappa lambda.')
        self.assertEqual(review.file_text(run['repo'], run['head'], 'docs/a.md')[-2], 'Iota kappa lambda mu.')
        self.assertIsNone(review.file_text(run['repo'], run['head'], 'docs/none.md'))


class Blocks(unittest.TestCase):
    """block_diff() on two renders of a page. In this file rather than one of its own, which would import
    docdiff before the scratch home above is set."""

    def test_a_block_without_words_that_differs_only_in_a_comment_is_no_change(self):
        # ReSpec writes a random number in a comment of its own all over each render.
        page = '<p>Alpha beta.</p>\n<svg class="respec-visually-hidden"><!---%s%%--><path d="M0 0"/></svg>\n<p>Gamma.</p>'
        old, new = page % '0.467906', page % '0.639278'
        _, n, pieces = docdiff.block_diff(old, new, 'x')
        self.assertEqual(n, 0)
        # Each side keeps its own comment: an accepted copy is the base's page.
        self.assertEqual(docdiff.apply(pieces, 'old', set()), docdiff.apply(docdiff.block_diff(old, old, 'x')[2], 'old', set()))

    def test_a_definition_list_s_terms_and_definitions_are_blocks_of_their_own(self):
        old = '<dl>\n<dt>GNAP</dt>\n<dd>Grant one.</dd>\n<dt>AS</dt>\n<dd>A server.</dd>\n<dt>RS</dt>\n<dd>Resource.</dd>\n</dl>'
        new = old.replace('Grant one', 'Grant two').replace('A server', 'A scoped server').replace('<dt>RS</dt>\n<dd>Resource.</dd>\n', '')
        page, n, pieces = docdiff.block_diff(old, new, 'x')
        # Two definitions edited, each a change of its own, and a term removed with its definition.
        self.assertEqual(n, 3)
        self.assertRegex(page, r'<div class="chg blk" data-kind="del"[^>]*>.*<dl>\s*<dt>RS</dt>')
        # The accepted copies put the list back together.
        self.assertEqual(docdiff.apply(pieces, 'new', set()), new.replace('\n', ''))
        self.assertEqual(docdiff.apply(pieces, 'old', set()), old.replace('\n', ''))
        # A definition rewritten whole is boxed as a definition.
        page = docdiff.block_diff(old, old.replace('Resource.', 'Entirely other words, written anew from the start.'), 'x')[0]
        self.assertRegex(page, r'<dd class="chg blk" data-kind="add"')


class Renders(unittest.TestCase):
    def test_a_docs_meta_link_and_style_elements_are_dropped_and_its_style_attributes_kept(self):
        page = docdiff.render(b'<meta http-equiv="refresh" content="0;url=http://127.0.0.1:9/">\n\n'
                              b'<LINK rel=stylesheet href="http://127.0.0.1:9/a.css">\n\n<style>#acc{display:none}</style>\n\n'
                              b'| a |\n|--:|\n| 1 |\n\n<style-note>kept</style-note>\n\n<style>p{color:red}\n')
        self.assertNotRegex(page, r'(?i)<(?:meta|link|style)[\s/>]|display:none|color:red')
        # pandoc's table alignment, and an element whose name only starts so.
        self.assertIn('style="text-align: right;"', page)
        self.assertIn('<style-note>kept</style-note>', page)

    def test_an_icon_sprite_a_newer_respec_adds_is_no_change_and_a_kept_version_reads_without_it(self):
        respec = next(m for m in docdiff.PLUGINS if m.__name__.endswith('respec'))
        older = '<p>Alpha beta gamma.</p>\n\n<h2 id="references">References</h2>'
        newer = older.replace('\n\n<h2', '\n\n<svg class="respec-visually-hidden" aria-hidden="true">\n<symbol '
                                          'id="respec-dfn-panel-copy-icon"><path d="M2 13h4v1H2z"></path></symbol>\n</svg><h2')
        self.assertTrue(docdiff.block_diff(older, newer, 'x')[1])
        self.assertFalse(docdiff.block_diff(respec.undated(older), respec.undated(newer), 'x')[1])
        # A round's version kept from before (here its seen) reads as a render does now.
        out = pathlib.Path(tempfile.mkdtemp(dir=home))
        (out / 'accepted').mkdir()
        (out / 'accepted/spec.html.seen.html').write_text(newer)
        self.assertEqual(docdiff.version(None, None, out, 'spec.html', None, 'spec.html', {'id': 'tree:0'}, 'seen'),
                         (respec.undated(newer), None))


class Since(unittest.TestCase):
    """What is new since the last review, where main moved on after it and was merged into the PR."""

    def test_a_base_merged_into_the_head_after_the_last_review_brings_none_of_its_changes_into_since(self):
        # Reviewed at the PR's first commit; then main moves on, is merged into the PR, and the PR adds a word.
        top, reviewed, main, _ = moved_on(BASE.replace('gamma', 'gamma omicron'), BASE.replace('lambda', 'lambda sigma'))
        changed = since_changed(top, main, pushed(top, 'theta', 'theta upsilon'), reviewed)
        self.assertIn('upsilon', changed)
        self.assertNotIn('sigma', changed)
        self.assertNotIn('omicron', changed)

    def test_a_last_review_that_conflicts_with_the_moved_base_counts_from_itself_as_before(self):
        # Main rewords the line the reviewed commit did; the merge keeps both words.
        top, reviewed, main, _ = moved_on(BASE.replace('gamma', 'gamma omicron'), BASE.replace('gamma', 'gamma sigma'),
                                          BASE.replace('gamma', 'gamma omicron sigma'))
        self.assertIsNone(docdiff.replayed(top, main, reviewed))
        changed = since_changed(top, main, pushed(top, 'theta', 'theta upsilon'), reviewed)
        self.assertIn('upsilon', changed)
        self.assertIn('sigma', changed)

    def test_a_round_on_a_moved_base_takes_none_of_its_changes_for_new(self):
        # Reviewed at a commit that rewrote a paragraph, not accepted yet; main drops the paragraph after it and
        # is merged in. Nothing of the PR's is new at the merge, so when the PR is pushed to again, the version
        # last reviewed moves up to the merge.
        base = '# Notes\n\nAlpha beta\n\nGamma delta\n\nEpsilon zeta\n\nEta theta\n'
        top, reviewed, main, merged = moved_on(base.replace('Gamma delta', 'Kappa lambda'),
                                               base.replace('Epsilon zeta\n\n', ''), base=base)
        doc, out = 'docs/a.md', docdiff.HOME / f'round-{top.name}'
        docdiff.reviewed_at(top, main, merged, out, [], reviewed)
        old, new = docdiff.htmls(top, main, merged, doc, doc, out)[:2]
        docdiff.save_copy(top, main, out, doc, old)
        docdiff.see(top, merged, out, doc, new)
        head = pushed(top, 'Eta theta', 'Eta theta iota')
        old, new = docdiff.htmls(top, main, head, doc, doc, out)[:2]
        docdiff.accepted_html(top, main, head, out, doc, doc, old, new)
        self.assertEqual(docdiff.round_of(out, doc)['last']['id'], merged)


def moved_on(pr, on_main, merged=None, base=BASE):
    """A PR's repository: docs/a.md at base, then the PR's commit (pr its text), the version reviewed; then a
    commit of main's on base (on_main) merged into the PR, the merge reading merged where the two conflict.
    The repository, and the commits reviewed, of main and the merge."""
    run = pr_run(pr, base)
    top, reviewed = pathlib.Path(run['repo']), run['head']
    git(top, 'checkout', '-q', run['base'])
    (top / 'docs/a.md').write_text(on_main)
    git(top, 'commit', '-qam', 'main')
    main = git(top, 'rev-parse', 'HEAD')
    git(top, 'checkout', '-q', reviewed)
    if subprocess.run(['git', '-C', str(top), 'merge', '-q', '--no-edit', main], capture_output=True).returncode:
        (top / 'docs/a.md').write_text(merged)
        git(top, 'commit', '-qam', 'merge')
    return top, reviewed, main, git(top, 'rev-parse', 'HEAD')


def pushed(top, old, new):
    """The PR's next commit, docs/a.md with old replaced by new."""
    (top / 'docs/a.md').write_text((top / 'docs/a.md').read_text().replace(old, new))
    git(top, 'commit', '-qam', 'push')
    return git(top, 'rev-parse', 'HEAD')


def since_changed(top, base, head, reviewed):
    """The words the Since view marks as changed in the review of base..head last reviewed at reviewed."""
    name = f'since-{top.name}'
    subprocess.run([sys.executable, '-I', str(pathlib.Path(docdiff.__file__)), '--repo', str(top), '--base', base,
                    '--head', head, '--reviewed-at', reviewed, '--name', name], check=True, capture_output=True)
    page = (docdiff.HOME / name / 'index.html').read_text()
    since = json.loads(re.search(r'<script type="application/json" class="html">(.*?)</script>', view(page, 'since'), re.S).group(1))
    return ' '.join(t for _, t in re.findall(r'<(ins|del)\b[^>]*>(.*?)</\1>', since, re.S))


class Suggestions(unittest.TestCase):
    """A comment's suggestion as its doc reads with it (review.py's suggestion()): a Markdown doc rendered
    here, a ReSpec spec by the page, from the head's sources with the suggestion's file patched."""

    def test_a_suggestion_shows_the_blocks_it_changes_marked_as_a_change(self):
        body = 'nit:\n\n```suggestion\nAlpha beta gamma\ndelta epsilon, omega.\n```'
        run, c = pr_run(), comment('Alpha beta gamma delta epsilon.', body=body)
        review.locate(run, [c])
        page = review.suggestion(run, c)['html']
        self.assertRegex(page, r'<ins\b[^>]*>[^<]*omega')
        self.assertIn('Zeta eta theta.', page)
        # Only the block it changes, and none of the page's change keys, which would make it a change of the page's.
        self.assertNotIn('Iota', page)
        self.assertNotRegex(page, r'data-[gk]=')

    def test_a_suggestion_that_reads_as_the_head_does_says_so(self):
        body = '```suggestion\nAlpha beta gamma\ndelta epsilon.\n```'
        run, c = pr_run(), comment('Alpha beta gamma delta epsilon.', body=body)
        review.locate(run, [c])
        self.assertEqual(review.suggestion(run, c), {'same': True})

    def test_a_comment_without_a_suggestion_or_a_place_has_none(self):
        run, c = pr_run(), comment('Alpha beta gamma delta epsilon.')
        review.locate(run, [c])
        self.assertIsNone(review.suggestion(run, c))
        c = comment('Alpha beta gamma delta epsilon.', body='```suggestion\nAlpha.\n```')
        self.assertIsNone(review.suggestion(run, c))

    def test_a_spec_suggestion_renders_from_the_head_with_its_file_patched(self):
        respec = next(m for m in docdiff.PLUGINS if m.__name__.endswith('respec'))
        spec = '<script>var respecConfig = {};</script>\n<p>Alpha beta.</p>\n<p>Gamma delta.</p>\n'
        run = pr_run()
        top = pathlib.Path(run['repo'])
        (top / 'spec').mkdir()
        (top / 'spec/index.html').write_text(spec)
        (top / 'spec/b.html').write_text('<p>Included.</p>\n')
        git(top, 'add', '-A')
        git(top, 'commit', '-qm', 'spec')
        run.update(head=git(top, 'rev-parse', 'HEAD'), out=tempfile.mkdtemp(dir=home, prefix='out-'))
        c = {**comment('Gamma delta.', body='```suggestion\n<p>Gamma delta, epsilon.</p>\n```'), 'file': 'spec/index.html',
             'github': {'path': 'spec/index.html', 'line': 3}}
        s = review.suggestion(run, c)
        self.assertIsNotNone(s['src'])
        self.assertTrue(s['src'].startswith(f"src/p-{s['pending']}/spec/index.html"), s['src'])
        # Its frame gets the head's sources, the suggestion in its file and RENDER after it.
        served = respec.get(run, f"/src/p-{s['pending']}/spec/index.html", 'render=1')[0].decode()
        self.assertIn('<p>Gamma delta, epsilon.</p>', served)
        self.assertIn('<p>Alpha beta.</p>', served)
        self.assertIn('document.respec', served)
        self.assertEqual(respec.get(run, f"/src/p-{s['pending']}/spec/b.html", '')[0], b'<p>Included.</p>\n')
        # Its render comes up in place; with the head's, the card has the blocks it changes.
        self.assertIn('/suggested', respec.IN_PLACE)
        out = pathlib.Path(run['out'])
        respec.post(out, '/suggested', {'renders': [{'id': s['pending'], 'html': '<p>Alpha beta.</p><p>Gamma delta, epsilon.</p>'}]})
        self.assertEqual(review.suggestion(run, c), {'pending': s['pending'], 'src': None})
        respec.post(out, '/rendered', {'renders': [{'id': respec.spec_id(top, run['head'], 'spec/index.html'),
                                                    'html': '<p>Alpha beta.</p><p>Gamma delta.</p>'}]})
        page = review.suggestion(run, c)['html']
        self.assertRegex(page, r'<ins\b[^>]*>[^<]*epsilon')
        self.assertNotIn('Alpha', page)


class Pushes(unittest.TestCase):
    def setUp(self):
        self.sent = []
        # GitHub's client, where the plugin's calls go (../base/github.py).
        self.client = docdiff.shared('github')
        self.call = self.client.call
        os.environ['GITHUB_TOKEN'] = 'test'

        # GitHub: no pending review yet; the POST starts one, review 7, with the comments it sends.
        def call(method, url, data=None):
            self.sent.append((method, url, data))
            if method == 'POST':
                return {'id': 7, 'commit_id': data['commit_id']}, None
            posted = next((d for m, _, d in self.sent if m == 'POST'), None)
            if url.endswith('/reviews/7/comments') and posted:
                return [{'id': 70 + i, 'path': c['path'], 'body': c['body']} for i, c in enumerate(posted['comments'])], None
            return [], None
        self.client.call = call

    def tearDown(self):
        self.client.call = self.call
        os.environ.pop('GITHUB_TOKEN', None)

    def test_a_comment_over_lines_goes_as_a_range_and_one_on_a_line_as_that_line(self):
        run = pr_run()
        ranged, single = comment('Alpha beta gamma delta epsilon.'), {**comment('Iota kappa lambda mu.'), 'id': 'c2'}
        review.locate(run, [ranged, single])
        cs = [{'id': c['id'], 'body': c['body'], 'pushed': None, 'quote': c['quote'], 'where': 'docs/a.md',
               **{k: c['github'].get(k) for k in ('path', 'line', 'end', 'side')}} for c in (ranged, single)]
        got = github.push(run, cs, None)
        self.assertIsNone(got['error'])
        posted = next(data for method, url, data in self.sent if method == 'POST')
        self.assertEqual([{k: c.get(k) for k in ('path', 'start_line', 'line', 'side')} for c in posted['comments']], [
            {'path': 'docs/a.md', 'start_line': 3, 'line': 4, 'side': 'RIGHT'},
            {'path': 'docs/a.md', 'start_line': None, 'line': 7, 'side': 'RIGHT'},
        ])


class Reads(unittest.TestCase):
    def test_a_line_comment_keeps_its_first_line_and_the_lines_it_is_on_in_the_head(self):
        run, out, older = pr_run(), pathlib.Path(tempfile.mkdtemp(dir=home, prefix='out-')), 'f' * 40
        on = lambda i, **k: {'id': i, 'user': {'login': 'me'}, 'created_at': '2026-12-01T12:00:00Z', 'path': 'docs/a.md',
                             'side': 'RIGHT', 'body': '```suggestion\nAlpha\n```', **k}
        (out / 'pr.json').write_text(json.dumps({'issue': [], 'reviews': [], 'review': [
            # Posted at the head: over lines 3–4, and with the + on line 7 alone.
            on(1, start_line=3, line=4, original_start_line=3, original_line=4, commit_id=run['head'], original_commit_id=run['head']),
            on(2, start_line=None, line=7, original_line=7, commit_id=run['head'], original_commit_id=run['head']),
            # Posted on line 5 of an older commit, and moved to line 7 by the push of the head.
            on(3, line=7, original_line=5, commit_id=run['head'], original_commit_id=older),
            # Outdated: its lines are an older commit's alone.
            on(4, line=None, original_start_line=3, original_line=4, commit_id=older, original_commit_id=older)]}))
        got = github.remarks({**run, 'pr_comments': str(out / 'pr.json')}, out)['comments']
        self.assertEqual([(c['start_line'], c['line'], c['span'], c['outdated']) for c in got], [
            (3, 4, [3, 4], False), (None, 7, [7, 7], False), (None, 7, [7, 7], False), (3, 4, None, True)])


@unittest.skipUnless(CHROME, 'no Chrome to draw the page with')
class Marks(unittest.TestCase):
    def page(self, run, on_github, comments, script=None):
        """The page of run's review as a PR, its line comments on_github (as GitHub's API lists them) and
        comments its own, as headless Chrome draws it; with script, what that comes to on it (in_page())."""
        name, prs = f"marks-{pathlib.Path(run['repo']).name}", home / 'pr-comments.json'
        prs.write_text(json.dumps({'review': on_github, 'issue': [], 'reviews': []}))
        env, here = {**os.environ, 'DOCDIFF_GITHUB_API': 'http://127.0.0.1:9'}, pathlib.Path(docdiff.__file__).parent
        subprocess.run([sys.executable, '-I', str(here / 'docdiff.py'), '--repo', run['repo'], '--base', run['base'],
                        '--head', run['head'], '--pr', run['pr'], '--pr-comments', str(prs), '--me', 'me', '--name', name],
                       env=env, check=True, capture_output=True)
        (docdiff.HOME / name / 'review.json').write_text(json.dumps({'comments': comments}))
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, '-I', str(here.parent / 'base/server.py'), '--serve', '--port', str(port)],
                                  env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        url = f'http://127.0.0.1:{port}/{name}/index.html'
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        if script:
            return in_page(url, script)
        return subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', f'--user-data-dir={home / "chrome"}',
                               '--virtual-time-budget=5000', '--dump-dom', url], capture_output=True, text=True, timeout=60).stdout

    def test_a_github_comment_on_the_first_block_of_a_change_is_marked_there_with_a_comment_of_yours(self):
        run = pr_run(STEPS)
        dom = self.page(run, [{'id': 101, 'user': {'login': 'someone'}, 'created_at': '2026-11-23T12:00:00Z',
                               'body': 'Move this out?', 'path': 'docs/a.md', 'side': 'RIGHT', 'line': 7}],
                        [{**comment('To frob a widget, given a gadget, perform the following steps:', body='Rename it?'),
                          'time': '2026-11-23T11:00:00', 'view': 'new', 'key': None, 'section': 'Notes'}])
        diff, new = view(dom, 'diff'), view(dom, 'new')
        # In Diff, on the change: one mark at the end of the paragraph, the GitHub thread's and yours.
        marks = re.findall(r'<span class="rvb[^"]*" title="([^"]*)"', block(diff, 'To frob'))
        self.assertEqual(len(marks), 1, marks)
        self.assertIn('On GitHub: someone', marks[0])
        self.assertIn('Rename it?', marks[0])
        self.assertNotIn('class="rvb', block(diff, 'Let knob'))
        # In Head, where its quote reads.
        self.assertIn('On GitHub: someone', block(new, 'To frob'))
        self.assertNotIn('class="rvb', block(new, 'Let knob'))


    def test_a_suggestion_of_yours_on_github_on_other_lines_than_it_was_written_for_is_flagged_in_red(self):
        run, sug = pr_run(), '\n\n```suggestion\nAlpha beta gamma delta epsilon.\n```'
        mine = lambda i, body, quote: {**comment(quote, body=body), 'id': i, 'time': '2026-11-23T11:00:00', 'view': 'new', 'key': None,
                                       'section': 'Notes'}
        posted = lambda i, body, line: {'id': i, 'user': {'login': 'me'}, 'created_at': '2026-11-23T12:00:00Z', 'body': body,
                                        'path': 'docs/a.md', 'side': 'RIGHT', 'line': line, 'original_line': line,
                                        'commit_id': run['head'], 'original_commit_id': run['head']}
        # Written for lines 3–4 and posted on line 3 alone: as written (c1), and in other words (c2, the one
        # there a thread of its own). Written for line 7, and posted there: no flag.
        joined = '\n\n```suggestion\nOmega psi chi phi upsilon.\n```'
        rows = self.page(run, [posted(201, 'Tighter:' + sug, 3), posted(202, 'Fix:\n\n```suggestion\nIota kappa.\n```', 7),
                               posted(203, 'Join them:' + joined, 3)],
                         [mine('c1', 'Tighter:' + sug, 'Alpha beta gamma delta epsilon.'),
                          mine('c2', 'Join them, say:' + joined, 'Alpha beta gamma delta epsilon.'),
                          mine('c3', 'Fix:\n\n```suggestion\nIota kappa.\n```', 'Iota kappa lambda mu.')], '''
            const soon=async f=>{for(let i=0;i<100;i++){const v=f();if(v)return v;await new Promise(r=>setTimeout(r,100));}};
            (await soon(()=>document.querySelector('[title^="Review:"]'))).click();
            await soon(()=>document.querySelectorAll('#rvp .rvi').length>=4);
            return [...document.querySelectorAll('#rvp .rvi')].map(r=>[r.querySelector('.rvih').innerText,
                [...r.querySelectorAll('.rvmis')].map(m=>m.textContent)]);''')
        said = ['posted on 3, written for 3–4: applying its suggestion would replace the wrong lines']
        flagged = [head for head, mis in rows if mis]
        self.assertEqual([mis for _, mis in rows if mis], [said, said, said], rows)
        kinds = ['posted' if 'your comment, posted' in h else 'twin' if 'in other words' in h else 'thread' if 'a.md:3 ·' in h
                 else h for h in flagged]
        self.assertEqual(sorted(kinds), ['posted', 'thread', 'twin'], rows)
        self.assertTrue(any('a.md:7' in head and not mis for head, mis in rows), rows)


@unittest.skipUnless(CHROME, 'no Chrome to draw the page with')
class Scripts(unittest.TestCase):
    page = Marks.page

    def test_a_docs_raw_html_runs_no_script_on_the_page(self):
        # A PR's doc whose raw HTML has a handler: run as the page, it could post to the server.
        run = pr_run(HEAD + '\nA picture: <img src="x" onerror="document.body.dataset.ran=1">\n')
        dom = self.page(run, [], [])
        self.assertIn('onerror=', view(dom, 'diff'))
        body = re.search(r'<body[^>]*>', dom).group(0)
        self.assertNotIn('data-ran', body)
        # The page's own script runs: review.py's settles the page.
        self.assertIn('rv-settled', body)
        # A doc's form posts nowhere when clicked (headless Chrome clicks nothing, so the policy's word for it).
        self.assertRegex(dom, r'<meta http-equiv="Content-Security-Policy" content="[^"]*form-action \'none\'')

    def test_a_docs_base_leaves_the_pages_requests_on_its_server(self):
        # Under the doc's <base>, the page would ask a closed port for its review, and draw no comment's mark.
        run = pr_run(HEAD + '\n<base href="http://127.0.0.1:9/">\n')
        dom = self.page(run, [], [{**comment('Iota kappa lambda mu.', body='Why?'), 'time': '2026-11-23T11:00:00',
                                   'view': 'new', 'key': None, 'section': 'Notes'}])
        self.assertIn('<base href="http://127.0.0.1:9/">', dom)
        self.assertIn('class="rvb', block(view(dom, 'new'), 'Iota'))

    def test_a_tag_a_doc_leaves_open_ends_with_its_view(self):
        # Unclosed, the <textarea> would take in the rest of the page as its text, the page's script with it.
        run = pr_run(HEAD + '\n<textarea>Left open\n')
        dom = self.page(run, [], [])
        self.assertIn('rv-settled', re.search(r'<body[^>]*>', dom).group(0))
        new = view(dom, 'new')
        self.assertIn('<textarea>Left open', new)
        self.assertIn('</textarea></div>', new)
        self.assertIn('<div id="rp" class="panel"', dom)

    def test_a_docs_images_from_the_web_are_fetched_once_by_the_build_and_never_by_the_page(self):
        asked = []

        class Host(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', '3')
                self.end_headers()
                self.wfile.write(b'png')

            def log_message(self, *a):
                pass
        host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Host)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)
        at = f'http://127.0.0.1:{host.server_address[1]}'
        # The second one only a browser would fetch, as the build inlines src alone.
        run = pr_run(HEAD + f'\n<img src="{at}/a.png" alt="a"> <img srcset="{at}/b.png" alt="b">\n')
        dom = self.page(run, [], [])
        self.assertIn('src="data:image/png;base64,cG5n"', view(dom, 'new'))
        self.assertEqual(asked, ['/a.png'])

    def test_a_docs_ids_and_names_take_the_place_of_none_of_the_pages_own(self):
        # pandoc's id for a heading "Words" is the page's word list's; a name of document's own replaces it.
        run = pr_run(HEAD + '\n## Words\n\n<img name="querySelectorAll" alt="q"> <span id="pop">p</span>\n')
        dom = self.page(run, [], [])
        self.assertIn('rv-settled', re.search(r'<body[^>]*>', dom).group(0))
        self.assertIn('<h2 data-anchor="words">Words</h2>', view(dom, 'diff'))
        self.assertNotRegex(view(dom, 'diff') + view(dom, 'new'), r'\s(?:id|name)="(?:words|pop|querySelectorAll)"')


def view(dom, v):
    """One view of the page's doc, its markup."""
    i = dom.index(f'<div class="v v-{v}"')
    j = dom.find('<div class="v ', i + 1)
    return dom[i:j if j >= 0 else None]


def block(markup, start):
    """The paragraph or list item whose text starts with start, its markup."""
    return re.search(r'<(p|li)>' + re.escape(start) + r'.*?</\1>', markup, re.S).group(0)


def in_page(url, script):
    """What script (a function's body, which may await) returns on the page at url once it has loaded, as JSON,
    in headless Chrome driven over its DevTools pipe: it reads commands from fd 3 and answers on fd 4, each
    message JSON ended by a NUL."""
    (ours, its_in), (its_out, theirs) = os.pipe(), os.pipe()

    def onto_3_and_4():
        # Moved out of the way first, so neither end lands on the other's place, nor on its own, where dup2
        # would keep it closed on exec.
        a, b = (fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in (ours, theirs))
        os.dup2(a, 3), os.dup2(b, 4)
    chrome = subprocess.Popen([CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--remote-debugging-pipe',
                               f'--user-data-dir={home / "chrome-pipe"}', 'about:blank'], pass_fds=(3, 4),
                              preexec_fn=onto_3_and_4, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(ours), os.close(theirs)
    said, seen, n = b'', [], 0

    def heard():
        nonlocal said
        while b'\0' not in said:
            if not select.select([its_out], [], [], 30)[0] or not (got := os.read(its_out, 1 << 16)):
                raise RuntimeError('Chrome said nothing')
            said += got
        m, said = said.split(b'\0', 1)
        return json.loads(m)

    def ask(method, session=None, **params):
        nonlocal n
        n += 1
        os.write(its_in, json.dumps({'id': n, 'method': method, 'params': params, **({'sessionId': session} if session else {})}).encode() + b'\0')
        while (m := heard()).get('id') != n:
            seen.append(m.get('method'))
        if 'error' in m:
            raise RuntimeError(m['error'])
        return m['result']

    try:
        target = ask('Target.createTarget', url='about:blank')['targetId']
        session = ask('Target.attachToTarget', targetId=target, flatten=True)['sessionId']
        ask('Page.enable', session)
        ask('Page.navigate', session, url=url)
        while 'Page.loadEventFired' not in seen:
            seen.append(heard().get('method'))
        got = ask('Runtime.evaluate', session, expression=f'(async()=>{{{script}}})()', awaitPromise=True, returnByValue=True)
        if 'exceptionDetails' in got:
            raise RuntimeError(got['exceptionDetails'])
        return got['result'].get('value')
    finally:
        chrome.kill()
        chrome.wait()
        os.close(its_in), os.close(its_out)


if __name__ == '__main__':
    unittest.main()
