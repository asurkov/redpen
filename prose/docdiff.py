#!/usr/bin/env python3
"""Render a repo's uncommitted Markdown changes against a base revision as one inline-diff page.

Usage: docdiff.py [--repo PATH] [--base REV] [--head REV] [--name NAME] [--out DIR] [--new-label TEXT]
                  [--publish CMD] [--reviewed-at REV] [--project NAME --link PART FROM TO] [--serve] [--port N]
                  [plugins' options] [paths...]

paths are pathspecs relative to the repo root (default: every *.md, and the files plugins make docs of).

Old = the file at REV (default HEAD); new = the file at --head, or without it the working tree,
staged or not, untracked included. Each review is named (--name; by default the repo's name, with --pr
the repo's name and the PR's number) and keeps its page and state in ~/.docdiff/<name>, or in --out, which
~/.docdiff/<name> then links to. redpen's server (../base/server.py) serves every review in ~/.docdiff under
/<name>/ on 127.0.0.1:7878 (--port), with an index of them at /. With --serve, the review is built,
the server started if it is not running, and "URL: ..." printed. The server stores what the page
sends in the review's dir: accepted/<file>.html, the file as accepted so far, which tells which changes
are still to review; revisit requests in revisit.jsonl. When the head or the base moves, the accepted copy is carried
over by where its changes are, and what changed since the last review is new, with a blue edge (see
accepted_html(), next_round(); of commits, the base's own changes since are none of it: last_reviewed()); --reviewed-at REV, or the header's picker, makes REV the version last reviewed. The server runs
docdiff's code as it is on disk at each request; restarting it, stopping it and the LaunchAgent that keeps
it running are ../base/server.py's.

The page's header says what is compared (a plugin's title(), or else commits or the uncommitted edits)
and names both sides: a revision with its commit, or the working tree; --new-label TEXT names the new
side instead, for a working tree that stands for something else.

--project NAME with --link PART FROM TO makes the review one link between two versions of a project's docs,
FROM and TO in words ("my edits", "committed", "Google Docs"). A project's reviews are one page, /<NAME>/:
each link's diff is at /<NAME>/<PART>/, under a strip of the versions that says what each link has left
(see links(), flow()), and a change accepted on one link before it is committed comes to the next link
accepted (see hand_on()). A rerun without the two keeps the review in its project.

--publish CMD puts "publish accepted" in the header while any file has accepted changes; it publishes
each such file in turn. For each, it writes the accepted copy as Markdown and runs CMD in a shell, {file} replaced by the file's name and {target} by
that Markdown's path; CMD is to publish it and bring the base up to date, after which the accepted copy
starts over from the base. gdocsync's push --target, then its export, is such a command.

Plugins, the modules in plugins/, add their own arguments, docs and buttons (see load_plugins):
respec.py diffs ReSpec specs, gdoc_comments.py shows a Google Doc's comments (--comments), github_pr.py
links changes to a GitHub PR (--pr), review.py keeps review comments and shows revisits' answers,
git_remote.py links a doc to its copy on the repo's remote.
"""
import argparse, base64, glob, hashlib, html, http.server, importlib.util, itertools, json, mimetypes, os, pathlib, re, shlex
import shutil, subprocess, sys, threading, time, traceback, urllib.parse, urllib.request, webbrowser

# Every review's dir, <name>, and the clones of PRs' repos (clones/); the server's log. DOCDIFF_HOME
# puts them elsewhere, for a test server that must not see the reviews in use.
HOME = pathlib.Path(os.environ.get('DOCDIFF_HOME') or pathlib.Path.home() / '.docdiff').expanduser()
NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*')
# No review's names: the clones' dir, and where the server has the reviews of code (/code/…).
RESERVED = ('clones', 'code')
# A link's part of its project's address: no dot, so it is no file of a review's dir; and not src, which
# localhost may read (see framed()).
PART = re.compile(r'(?!src$)[A-Za-z0-9_][A-Za-z0-9_-]*')


def shared(name):
    """A module of redpen's base, ../base/<name>.py, loaded by its path, as python -I keeps this script's
    dir off the path; the server's own copy, when it is the server that runs this code."""
    mod = sys.modules.get(f'redpen_base_{name}')
    if not mod:
        spec = importlib.util.spec_from_file_location(
            f'redpen_base_{name}', pathlib.Path(__file__).resolve().parent.parent / 'base' / f'{name}.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules[spec.name] = mod
    return mod


# The Markdown diff is redpen's base/rendered_diff.py, which the code page's Rendered view diffs .md files
# with too; these are the names docdiff and its plugins call it by (docdiff.block_diff, say).
rendered_diff = shared('rendered_diff')
TOKEN, render, split_blocks, text = rendered_diff.TOKEN, rendered_diff.render, rendered_diff.split_blocks, rendered_diff.text
block_diff, apply, wrap_lists, box_of = rendered_diff.block_diff, rendered_diff.apply, rendered_diff.wrap_lists, rendered_diff.box_of
# The time as redpen's channel writes it in its logs, and an answer as the server sends one.
now, send = shared('channel').stamp, shared('server').send


def git(repo, *args, check=True):
    # No optional locks: a page's polls must not hold the index against a command that needs it.
    r = subprocess.run(['git', '--no-optional-locks', '-C', str(repo), *args], capture_output=True)
    if check and r.returncode:
        sys.exit(f'git {" ".join(args)}: {r.stderr.decode().strip()}')
    return r


def side(repo, rev):
    """One side of the diff: the revision in words (a hash short, a name with its short hash) and its
    commit's subject; for the working tree, its words and its path."""
    if not rev:
        return 'working tree', str(repo).replace(str(pathlib.Path.home()), '~', 1)
    h, _, s = git(repo, 'log', '-1', '--format=%h%n%s', rev).stdout.decode().strip().partition('\n')
    return (h if re.fullmatch(r'[0-9a-f]{7,40}', rev) else f'{rev} ({h})'), s


def read(repo, rev, path):
    """A file at rev, or in the working tree with rev None; None where it does not exist."""
    if rev is None:
        p = repo / path
        return p.read_bytes() if p.is_file() else None
    r = git(repo, 'show', f'{rev}:{path}', check=False)
    return r.stdout if r.returncode == 0 else None


def changed_files(repo, base, head, paths):
    """Changed Markdown files and plugins' docs, ReSpec specs say: [(old path or None, new path or None)]."""
    spec = ['--', *(paths or ['*.md', *(p for m in PLUGINS for p in getattr(m, 'PATHS', []))])]
    out = git(repo, 'diff', '--name-status', '--find-renames', base, *([head] if head else []), *spec).stdout.decode()
    names = []
    for line in out.splitlines():
        status, *ns = line.split('\t')
        names.append((None if status == 'A' else ns[0], None if status == 'D' else ns[-1]))
    if not head:
        untracked = git(repo, 'ls-files', '--others', '--exclude-standard', *spec).stdout.decode()
        names += [(None, f) for f in untracked.splitlines()]
    files, docs, memo = [], set(), {}
    for old, new in names:
        name = new or old
        if name.endswith('.md'):
            files.append((old, new))
            continue
        # Any other file stands for the doc a plugin makes of it, if one does.
        doc = next(filter(None, (m.doc(repo, (base, head), name, memo) for m in PLUGINS if hasattr(m, 'doc'))), None)
        if doc and doc not in docs:
            docs.add(doc)
            files.append(tuple(doc if read(repo, rev, doc) is not None else None for rev in (base, head)))
    return files


def inline_images(page, repo, rel_dir, base, from_tree):
    """Embed relative images as data URIs: the page is served from outside the repo."""
    def read_image(path):
        if from_tree and (repo / path).is_file():
            return (repo / path).read_bytes()
        r = git(repo, 'show', f'{base}:{path}', check=False)
        return r.stdout if r.returncode == 0 else None
    return rendered_diff.embed_images(page, rel_dir, read_image)


# Images from the web that pages show, each by the hash of its address: its data URI, or <hash>.failed while it
# could not be fetched, tried again RETRY_FAILED seconds on.
IMAGES = HOME / 'images'
RETRY_FAILED = 3600
IMAGE_TIMEOUT, IMAGE_BYTES = 10, 10 << 20


def remote_images_inlined(page):
    """The page with each <img> from the web as a data URI, fetched by this machine once: the page asks no other
    host for an image (its policy lets it load none), so a host never learns when the page is opened. One that
    cannot be fetched stays as it is, and shows missing."""
    def inlined(m):
        uri = remote_image(html.unescape(m.group(3)))
        return f'{m.group(1)}{m.group(2)}{uri}{m.group(2)}' if uri else m.group(0)
    return re.sub(r'''(<img\b[^>]*?\bsrc=)(["'])(https?://[^"']+)\2''', inlined, page, flags=re.I)


def remote_image(url):
    """An image from the web as a data URI, kept in IMAGES; None while it cannot be fetched or is no image."""
    kept = IMAGES / hashlib.sha256(url.encode()).hexdigest()
    if kept.exists():
        return kept.read_text()
    failed = kept.with_suffix('.failed')
    if failed.exists() and time.time() - failed.stat().st_mtime < RETRY_FAILED:
        return None
    IMAGES.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'redpen docdiff'}),
                                    timeout=IMAGE_TIMEOUT) as r:
            mime, data = r.headers.get_content_type(), r.read(IMAGE_BYTES + 1)
        if not mime.startswith('image/') or len(data) > IMAGE_BYTES:
            raise ValueError(f'{mime}, {len(data)} bytes')
    except Exception as e:
        failed.write_text(f'{url}: {e!r}\n')
        return None
    uri = f'data:{mime};base64,{base64.b64encode(data).decode()}'
    # Whole or not at all, as two builds may fetch it at once.
    part = kept.with_suffix(f'.{os.getpid()}-{threading.get_ident()}')
    part.write_text(uri)
    part.replace(kept)
    return uri


def isolated_html(page):
    """A doc's HTML for the element just before it, as data the page parses into that element
    (page/docdiff.js's first line): parsed on its own, a tag it leaves open (a <textarea>, an <a>, a comment) ends with it rather than
    take in the rest of the page. Its images from the web come inlined (remote_images_inlined())."""
    return ('<script type="application/json" class="html">' +
            json.dumps(remote_images_inlined(page), ensure_ascii=False).replace('<', '\\u003c') + '</script>')


def news(last, new_html, k, diffed):
    """What changed since the last review (last, rendered): each change of base to head it touches, with the
    changes of last to now that touch it, {key: [since keys]}; of such a change in several boxes of whole
    blocks (whole_blocks()), the boxes they touch, where not all of them, {key: [box]}; the blocks of
    last to now that changed, for the page to show what changed in a change since its last review; and the
    whole diff of last to now, for its view."""
    since = block_diff(last, new_html, f's{k}')
    hit, fresh, touched, spans = [(c, s, e) for c, _, _, s, e in places(since) if c], {}, {}, by_key(places(diffed))
    for c, ss in spans.items():
        got = list(dict.fromkeys(h for h, s, e in hit if meets(ss, [(s, e)])))
        if got:
            fresh[c] = got
    # A change of whole blocks has one part per block, in its run's order; a key the page shows in another
    # number of boxes (two runs alike) keeps its edge on all of them. A box takes what shares text with it
    # (overlaps()): blocks added next to a removed one leave it alone.
    page, _, pieces = diffed
    shown = re.findall(r'class="chg blk"[^>]*data-k="(\w+)"', page)
    for c, got in fresh.items():
        box = box_of(['rw' if o and w else 'del' if o else 'add' for _, _, parts in pieces for g, o, w in parts if g == c])
        if not 1 < shown.count(c) == len(set(box)):
            continue
        on = sorted({b for b, s in zip(box, spans[c]) if overlaps([s], [(x, y) for h, x, y in hit if h in got])})
        if len(on) < len(set(box)):
            touched[c] = on
    return fresh, touched, wrap_lists([b for b in split_blocks(since[0]) if 'data-k="' in b[1]]), since[0]


def states(diffed, reviewing, reviewed):
    """Where each change of base to head stands: {key: (to review, reviewed)}, the keys of the changes of the
    accepted copy to head at its place (what is still to review there; none once it is reviewed) and of base
    to the copy (what is reviewed). Copy to head is laid over it on head, the side they share; base to copy
    in the copy, the change's text traced there through what copy to head left alone, or else, for removed
    text between two changes still to review, on base, the side those two share."""
    rv, rd, spans, out = places(reviewing), places(reviewed), {}, {}
    for k, o0, o1, n0, n1 in places(diffed):
        if k:
            spans.setdefault(k, []).append(((o0, o1), (n0, n1)))
    for k, ss in spans.items():
        base, head = [b for b, _ in ss], [h for _, h in ss]
        copy = [(across(rv, s), across(rv, e)) for s, e in head]
        on_base = any(None in x for x in copy)
        out[k] = (sorted({r for r, _, _, s, e in rv if r and overlaps(head, [(s, e)])}),
                  sorted({r for r, b0, b1, c0, c1 in rd if r and overlaps(base if on_base else copy, [(b0, b1) if on_base else (c0, c1)])}))
    return out


def places(diffed):
    """Where the parts of a block_diff() are: [(change key or None, old start, old end, new start, new end)],
    in tokens of each side's blocks put together, so two diffs with the same new side (a review round's and
    the PR's) can be laid over each other. A change with nothing to show (a link target) counts as none."""
    page, _, pieces = diffed
    shown, out, o, n = set(re.findall(r'data-k="(\w+)"', page)), [], 0, 0
    for _, _, parts in pieces:
        for k, a, b in parts:
            da, db = len(TOKEN.findall(a)), len(TOKEN.findall(b))
            out.append((k if k in shown else None, o, o + da, n, n + db))
            o, n = o + da, n + db
    return out


def meets(xs, ys):
    """Whether any stretch [start, end) of xs meets one of ys: they overlap, or an empty one (where text was
    removed) is inside the other or at its ends."""
    def one(a, b):
        if a[0] == a[1]:
            return b[0] <= a[0] <= b[1]
        if b[0] == b[1]:
            return a[0] <= b[0] <= a[1]
        return a[0] < b[1] and b[0] < a[1]
    return any(one(x, y) for x in xs for y in ys)


def overlaps(xs, ys):
    """Whether a stretch of xs and one of ys share text, or an empty one is strictly inside the other, or two
    empty ones are at one place: unlike meets(), stretches that only touch at an end do not."""
    def one(a, b):
        e, f = (a, b) if a[0] == a[1] else (b, a)
        if e[0] != e[1]:
            return a[0] < b[1] and b[0] < a[1]
        return e == f if f[0] == f[1] else f[0] < e[0] < f[1]
    return any(one(x, y) for x in xs for y in ys)


def across(ps, x):
    """Where position x of a diff's new side is on its old side, through the text the diff left alone; None
    inside a change."""
    for k, o0, o1, n0, n1 in ps:
        if not k and n0 <= x <= n1:
            return min(o0 + x - n0, o1)
    return None


def by_key(ps, side=3):
    """The stretches of each change of a diff on one side (3 new, 1 old): {key: [(start, end)]}."""
    out = {}
    for p in ps:
        if p[0]:
            out.setdefault(p[0], []).append((p[side], p[side + 1]))
    return out


def back(ps, x, end):
    """Where position x of a diff's new side is on its old side, as across() through the text the diff left
    alone; inside a change, where that change starts there, or ends, for the end of a stretch."""
    at = [p for p in ps if p[3] <= x <= p[4]]
    near = [p for p in at if p[3] == p[4] or (p[3] < x if end else x < p[4])] or at
    return (max if end else min)(min(o0 + x - n0, o1) if not k else o1 if end else o0 for k, o0, o1, n0, n1 in near)


def carry(copy, seen, old_html, new_html, agreed=False):
    """The accepted copy once the head (or the base) has moved from seen: each change of base to head that
    the move left alone, and that was reviewed at seen, stays reviewed, found by where it is (its text
    traced back through what the move left alone) rather than by its words; one the move touched comes
    back to review, whole, and so does one that was still to review. A move that was itself reviewed and
    accepted (agreed: see arrived()) brings its changes in accepted: a change it touched is reviewed too,
    unless it reaches into text that was still to review at seen."""
    moved = places(block_diff(seen, new_html, 'x'))
    hit = [(s, e) for k, _, _, s, e in moved if k]
    todo = [(s, e) for k, _, _, s, e in places(block_diff(copy, seen, 'x')) if k]
    diffed = block_diff(old_html, new_html, 'x')
    keep = set()
    for k, ss in by_key(places(diffed)).items():
        then = [(across(moved, s), across(moved, e)) for s, e in ss]
        if meets(ss, hit):
            then = [(back(moved, s, False), back(moved, e, True)) for s, e in ss] if agreed else [(None, None)]
        if all(None not in t for t in then) and not meets(then, todo):
            keep.add(k)
    return apply(diffed[2], 'old', keep)


# The actions' words. On your own docs (the working tree, or a Google Doc's export) an accept takes a change
# into the accepted copy and a revisit asks for an edit; on commits (--head: a PR, say) there is nothing to
# edit, so an accept only records that the change was reviewed, and a revisit is a question about it.
WORDS = {
    False: {'accept': '✓ accept', 'unaccept': '↺ unaccept', 'accept_key': 'Accept (a)', 'unaccept_key': 'Unaccept (a)',
            'accept_title': 'Accept the current change (a)', 'unaccept_title': 'Unaccept the current change (a)',
            'accepted': 'accepted', 'Accepted': 'Accepted', 'accept_file': 'accept file', 'unaccept_file': 'unaccept file',
            'revisit': '✎ revisit', 'revisit_key': 'Revisit (r)', 'revisit_title': 'Revisit the selection or the current change (r)',
            'select': 'select text to revisit', 'question': 'What should change?', 'prompt': 'Revisit ', 'sent': 'revisit',
            'revisits': 'revisits'},
    True: {'accept': '✓ looks good', 'unaccept': '↺ not reviewed', 'accept_key': 'Looks good (a)', 'unaccept_key': 'Not reviewed (a)',
           'accept_title': 'Looks good: the current change is reviewed (a)',
           'unaccept_title': 'Not reviewed: the current change goes back to review (a)',
           'accepted': 'reviewed', 'Accepted': 'Reviewed', 'accept_file': 'file looks good', 'unaccept_file': 'file not reviewed',
           'revisit': '✎ ask', 'revisit_key': 'Ask (r)', 'revisit_title': 'Ask Claude about the selection or the current change (r)',
           'select': 'select text to ask about', 'question': 'What do you want to know?', 'prompt': 'Ask about ', 'sent': 'ask',
           'revisits': 'questions',
           # For a change that carries remarks for its author, which a plugin tells (see wordsOf).
           'reviewed': '✓ reviewed', 'reviewed_key': 'Reviewed (a)',
           'reviewed_title': 'Reviewed: you commented on it, so it leaves To review without saying it looks good (a)'},
}

# The page's own style and script are files of page/, docdiff.css and docdiff.js, and a plugin's are
# page/<plugin>.css and .js beside them (see page_code()), each read as a page is built and put in it.
PAGE = pathlib.Path(__file__).resolve().parent / 'page'
# The colours of every page of redpen, light and dark, put in the page before its own style.
TOKENS = PAGE.parent.parent / 'base/tokens.css'


def page_code(name):
    """A file of the page's own code in page/, as build() puts it in the page; '' where there is none."""
    try:
        return (PAGE / name).read_text()
    except OSError:
        return ''


def page_signature():
    """What the page's code files and colours are now, by their times and sizes: a build made with others
    is stale."""
    return ' '.join(f'{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}'
                    for f in [*sorted(PAGE.glob('*')), TOKENS] if f.is_file())


def htmls(repo, base, head, old, new, out):
    """The file at base and at head (or in the working tree), rendered; '' for a side it does not exist
    on. Also, while a plugin's doc is not rendered yet, what to show for it instead (see load_plugins);
    None for a doc that is."""
    for m in PLUGINS:
        got = hasattr(m, 'htmls') and m.htmls(repo, base, head, old, new, out)
        if got:
            return got
    old_html = inline_images(render(git(repo, 'show', f'{base}:{old}').stdout), repo, os.path.dirname(old), base,
                             False) if old else ''
    new_html = inline_images(render(read(repo, head, new)), repo, os.path.dirname(new), head or base,
                             not head) if new else ''
    return old_html, new_html, None


def accepted_html(repo, base, head, out, old, new, old_html, new_html):
    """The file as accepted so far, and None; or, while a version it needs is not rendered yet, the copy as
    it is and what the file's section shows meanwhile (state, html). The copy is the base until an accept
    moves a change in, and it goes with the head it was last made for, its round's seen (see round_of()).
    When the head or the base has moved since, carry() keeps the accepted changes the move left alone and
    brings back the others, and the round moves on (see next_round()); the copy never keeps text the new
    base dropped. A copy from before rounds were kept moves onto a new base by its changes' keys: those
    that still read the same carry over. Accepts kept as keys in accepted.json, from before the copy
    existed, move in the first time it is needed."""
    name = new or old
    copy, was = out / 'accepted' / f'{name}.html', out / 'accepted' / f'{name}.base'
    if copy.exists():
        then, rnd = was.read_text() if was.exists() else None, round_of(out, name)
        moved = then not in (None, commit(repo, base))
        if 'seen' in rnd:
            seen, wait = version(repo, head, out, name, old, new, rnd['seen'], 'seen')
            if wait or seen == new_html and not moved:
                return copy.read_text(), wait
            if seen is not None:
                return next_round(repo, base, head, out, name, old, new, rnd, seen, old_html, new_html)
            # The working tree it went with was not kept: it goes with this one from now on.
            rnd.pop('seen')
            save_round(out, name, rnd)
        if not moved or git(repo, 'cat-file', '-e', f'{then}^{{commit}}', check=False).returncode:
            see(repo, head, out, name, new_html)
            return copy.read_text(), None
        then_html, _, wait = htmls(repo, then, head, old, new, out)
        if wait:
            return copy.read_text(), None
        keys = {k for _, _, ps in block_diff(then_html, copy.read_text(), 'x')[2] for k, _, _ in ps}
    else:
        legacy = out / 'accepted.json'
        keys = json.loads(legacy.read_text()).get(name, {}) if legacy.exists() else {}
    pieces = block_diff(old_html, new_html, 'x')[2] if keys else []
    found = {k for _, _, ps in pieces for k, _, _ in ps if k in keys}
    text = apply(pieces, 'old', found) if found else old_html
    if found or copy.exists():
        save_copy(repo, base, out, name, text)
        see(repo, head, out, name, new_html)
    return text, None


def next_round(repo, base, head, out, name, old, new, rnd, seen, old_html, new_html):
    """The accepted copy carried over from the head it went with (seen, rendered) to this one, and None;
    the copy and its round as they were go to <out>/backup first. The round's last reviewed version, which
    the page's "new since last review" counts from, moves up to seen once every change that was new there
    had been reviewed (or when there was none yet); otherwise it stays, and what is new adds up."""
    acc, copy = out / 'accepted', (out / 'accepted' / f'{name}.html').read_text()
    if 'last' in rnd:
        # On the base that seen and the copy went with, as what was new there was counted.
        then = acc / f'{name}.base'
        last, wait = last_reviewed(repo, then.read_text() if then.exists() else base, head, out, name, old, new, rnd['last'])
        if wait:
            return copy, wait
        if last is None or not meets([(s, e) for k, _, _, s, e in places(block_diff(last, seen, 'x')) if k],
                                     [(s, e) for k, _, _, s, e in places(block_diff(copy, seen, 'x')) if k]):
            rnd.pop('last')
    backup(out, name)
    if 'last' not in rnd:
        rnd['last'] = rnd['seen']
        (acc / f'{name}.last.html').write_text(seen)
    text = carry(copy, seen, old_html, new_html, arrived(out, name, seen, new_html))
    save_copy(repo, base, out, name, text)
    rnd['seen'] = {'id': head_id(repo, head, new_html), 'time': now()}
    (acc / f'{name}.seen.html').write_text(new_html)
    save_round(out, name, rnd)
    return text, None


def ident(page):
    """A rendered version by its words alone: the same for one text rendered two ways, as a repo's Markdown
    and an export's plain text of it are."""
    return hashlib.sha1(''.join(re.findall(r'\w+', text(page))).encode()).hexdigest()


def arrived(out, name, seen, new_html):
    """Whether the file's move from seen to new_html is one reviewed and accepted on the link before this one
    (accept once: see hand_on(), which notes such moves in accepted/<file>.arrived.json). It is when the
    moves noted lead from seen to new_html; those are then done with. A move to anything else drops the
    note; one of the base alone leaves it."""
    mark = out / 'accepted' / f'{name}.arrived.json'
    if not mark.exists() or ident(seen) == ident(new_html):
        return False
    chain = json.loads(mark.read_text())
    led = bool(chain) and chain[0]['old'] == ident(seen) and all(a['new'] == b['old'] for a, b in zip(chain, chain[1:]))
    at = next((i for i, x in enumerate(chain) if x['new'] == ident(new_html)), None) if led else None
    if at is None or not chain[at + 1:]:
        mark.unlink()
    else:
        mark.write_text(json.dumps(chain[at + 1:]))
    return at is not None


def round_of(out, name):
    """A file's review round, beside its accepted copy in accepted/<file>.round.json: seen, the head the copy
    was last made for, and last, the version last reviewed, which what is new since last review counts
    from; each {id, time}, id a commit or, for the working tree, tree:<hash of its render>. Each version is
    kept rendered beside it too, <file>.seen.html and <file>.last.html."""
    f = out / 'accepted' / f'{name}.round.json'
    return json.loads(f.read_text()) if f.exists() else {}


def save_round(out, name, rnd):
    f = out / 'accepted' / f'{name}.round.json'
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rnd))


def head_id(repo, head, new_html):
    return commit(repo, head) if head else 'tree:' + hashlib.sha1(new_html.encode()).hexdigest()[:12]


def version_name(rec):
    """A version of a round in words: its commit, short, or for the working tree when it was seen."""
    if rec['id'].startswith('tree:'):
        return time.strftime('%b %-d, %H:%M', time.strptime(rec['time'], '%Y-%m-%dT%H:%M:%S'))
    return rec['id'][:7]


def version(repo, head, out, name, old, new, rec, which):
    """A version of the file that its round names (rec, which is 'seen' or 'last'), rendered: as kept beside
    the accepted copy, or else rendered from its commit and kept; None for the working tree's when it was
    not kept, or a commit the repo no longer has. A kept one reads as renders read now (plugins' kept()).
    While it is not rendered yet (a spec renders in the page), also what the file's section shows meanwhile,
    (state, html)."""
    f, rev = out / 'accepted' / f'{name}.{which}.html', rec['id']
    if f.exists():
        page = f.read_text()
        for m in PLUGINS:
            page = m.kept(page) if hasattr(m, 'kept') else page
        return page, None
    if rev.startswith('tree:') or git(repo, 'cat-file', '-e', f'{rev}^{{commit}}', check=False).returncode:
        return None, None
    got, _, wait = htmls(repo, rev, head, new if new and read(repo, rev, new) is not None else old, new, out)
    if wait:
        return None, (f'rendering {version_name(rec)}, {"last reviewed" if which == "last" else "reviewed"}, with ReSpec…', wait[1])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(got)
    return got, None


def last_reviewed(repo, base, head, out, name, old, new, rec):
    """The version last reviewed (rec, a round's last), rendered, for what is new since it: of commits, with
    the changes base has had since it replayed into it (replayed()), so that a base merged into the head
    since (main into a PR), or a head rebased onto it, brings nothing new of the base's own; otherwise, and
    for the working tree, as version() has it. While it is not rendered yet, also what the file's section
    shows meanwhile, (state, html)."""
    tree = head and not rec['id'].startswith('tree:') and replayed(repo, base, rec['id'])
    if not tree:
        return version(repo, head, out, name, old, new, rec, 'last')
    got, _, wait = htmls(repo, tree, head, new if new and read(repo, tree, new) is not None else old, new, out)
    if wait:
        return None, (f'rendering {version_name(rec)}, last reviewed, on the base with ReSpec…', wait[1])
    return got, None


def replayed(repo, base, rev, fetch=True):
    """rev with the changes base has had since rev forked off it: the tree git merge-tree makes of the two,
    which writes objects and moves no ref, by its full id. None where base is in rev already, where the
    two conflict, or where the merge needs a file the clone lacks and fetch is false (a blobless clone
    fetches it otherwise, as read() does)."""
    if git(repo, 'merge-base', '--is-ancestor', base, rev, check=False).returncode != 1:
        return None
    r = git(repo, *([] if fetch else ['--no-lazy-fetch']), 'merge-tree', '--write-tree', '--no-messages', base, rev, check=False)
    return r.stdout.decode().split()[0] if r.returncode == 0 else None


def see(repo, head, out, name, new_html):
    """Notes the head the accepted copy goes with, where none was noted yet (see round_of())."""
    rnd = round_of(out, name)
    if 'seen' not in rnd:
        rnd['seen'] = {'id': head_id(repo, head, new_html), 'time': now()}
        (out / 'accepted' / f'{name}.seen.html').write_text(new_html)
        save_round(out, name, rnd)


# What a file's accepted copy and round are kept in, beside each other in accepted/, with the moves that
# come to it accepted (see hand_on()).
COPY_FILES = ('.html', '.base', '.round.json', '.seen.html', '.last.html', '.arrived.json')
# Rounds' backups kept, the last ones.
BACKUPS = 20


def backup(out, name):
    """The file's accepted copy and round as they are, kept in <out>/backup/<time>/accepted/ before a new
    round rewrites them; the BACKUPS last are kept."""
    to = out / 'backup' / time.strftime('%Y%m%d-%H%M%S')
    for s in COPY_FILES:
        f = out / 'accepted' / f'{name}{s}'
        if f.exists():
            (to / 'accepted' / f'{name}{s}').parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to / 'accepted' / f'{name}{s}')
    for d in sorted((out / 'backup').iterdir() if (out / 'backup').is_dir() else [])[:-BACKUPS]:
        shutil.rmtree(d, ignore_errors=True)


def save_copy(repo, base, out, name, text):
    copy = out / 'accepted' / f'{name}.html'
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text)
    (out / 'accepted' / f'{name}.base').write_text(commit(repo, base))


def commit(repo, rev):
    return git(repo, 'rev-parse', f'{rev}^{{commit}}').stdout.decode().strip()


def load_plugins():
    """The modules in plugins/, each with this module as `docdiff` in it, for git(), read() and the
    like. run below is the run's arguments as .run.json holds them, repo and out as full paths. A plugin
    may define:

    add_args(parser): its arguments, which go into .run.json with the rest.
    name(run): None, or the review's name when --name and --out give none (github_pr.py's names the PR);
      run there has the arguments and repo alone.
    counts(run): None, or words for the review's line in the index of reviews, such as '3 comments'.
    PATHS and doc(repo, (base, head), path, memo): pathspecs of the files it makes docs of, beside *.md,
      and the doc a changed file stands for, None for none; memo lasts one listing of the changes.
    htmls(repo, base, head, old, new, out): None for a doc not its own, else as htmls() returns it: both
      sides rendered, and while they are not, (state, html) for the file's section, words for its bar
      and what gets the page to render it.
    kept(page): a version a review round kept (see version()), any doc's, as its htmls() would give it
      now: respec.py's takes out what ReSpec's day put in, as its htmls() does.
    section(run, name): None, or (state, html) to add to a file's section: words for its bar, data for
      the page.
    share(run, name, memo): None, or what the doc's bar offers to copy beside docdiff's own (see
      copy_options()), a source or a destination each: [{id, order, label, note, icon, text}], order its
      place among the bar's options (docdiff's are 10 to 30), label what it copies and note the detail
      shown with it, icon an <svg>, text what goes on the clipboard; in place of text, get: an address
      within the review that answers {text, html, said} when asked (html to paste formatted, said what to
      say was copied); short: its word on the button when it is the doc's only option. An option whose
      text is where readers elsewhere find the doc is an address of it: address names the place
      ('GitHub'), and anchors says the doc's headings are anchors there as in its Markdown; a Markdown
      doc copied from the bar has its links to the repo's other files point at those files' first
      addresses (see copied_text()). memo lasts one build of the page, or one copy.
    title(run): None where the plugin does not apply, or else (what the page compares, a link or None)
      for the header's first line, in place of "Uncommitted edits" or "Commits".
    top(run): None, or html to put above the docs, such as gdoc_docs.py's list of them; a page with it
      is served even when no doc changed.
    actions(run): None where the plugin does not apply, or else a function (old path, new path, blocks)
      that returns buttons for the popup of a file's changes, {change key: [(label, key, href)]}; the
      button opens href in a new tab, and so does the key on the current change. blocks is the file's
      diff as text, per block [(change key or None, old text, new text)], as block_diff() pairs them.
    place(run, old path, new path, side, before, after): where text of a file's block is in its source,
      for other plugins: github_pr.py's (see there).
    suggested(run, doc, path, text): None for a doc not its own, else the doc at the head with its source
      file path reading text, for review.py's suggestion(): {old, new}, the head's render and that one, or
      {pending, src} while it renders them (respec.py's, see there).
    remarks(run, out, refresh): comments made on the docs elsewhere, for other plugins, one source per
      plugin: github_pr.py's reads the PR's on GitHub, gdoc_comments.py's the Google Docs' (see there).
    STYLE, SCRIPT: CSS and JavaScript for the page, after docdiff's own; or else page/<plugin>.css and .js,
      read as each page is built (page_code()). An element of class panel holds
      off the reload after a rebuild while it shows, and clicks in it leave the doc alone, as they do in
      an element of class ui (a card or side panel), which does not hold off the reload; openRev(g) opens
      the revisit panel on g.quote, g.fields adding to the request it sends and g.context shown above
      it, and g.focus, a part of the quote the ask is about, shown in its place and sent after it (the
      request's focus); wordsOf(x), which a plugin may replace, gives the words for accepting change x, W (WORDS for
      the run's mode) by default; onAccept(xs, accepting), which it may replace too, runs before changes
      xs are accepted or taken back.
    get(run, path, query), post(out, path, req): the server's routes. None for a path not its own, else
      (data, content type) with data None for a 404, or the reply to a post, after which the page
      rebuilds, unless the path is in the plugin's IN_PLACE: posts the page shows in place."""
    mods = []
    for f in sorted((pathlib.Path(__file__).parent / 'plugins').glob('*.py')):
        spec = importlib.util.spec_from_file_location(f'docdiff_{f.stem}', f)
        mods.append(importlib.util.module_from_spec(spec))
        mods[-1].docdiff = sys.modules[__name__]
        spec.loader.exec_module(mods[-1])
    return mods


PLUGINS = load_plugins()
# The code a page is built with, docdiff's, its plugins' and the diff's, and what specs render with, which
# bakes its styles, script, bars and changes into the page: a build made with other code is stale (see
# fingerprint()).
CODE = hashlib.sha256(b''.join(f.read_bytes() for f in [pathlib.Path(__file__),
                                                         *sorted((pathlib.Path(__file__).parent / 'plugins').glob('*.py')),
                                                         pathlib.Path(rendered_diff.__file__),
                                                         pathlib.Path(shared('respec').__file__)])).hexdigest()[:12]


def plugin_actions(actors, old, new, pieces):
    """The buttons plugins give a file's changes, from the pieces of its block_diff()."""
    acts = {}
    for act in actors:
        got = act(old, new, [[(key, text(o), text(w)) for key, o, w in parts] for _, _, parts in pieces])
        for key, a in got.items():
            acts.setdefault(key, []).extend(a)
    return acts


# The icons of what a doc's bar copies: docdiff's own options', and the ones plugins' options share.
ICONS = {  # icons8 Material Outlined: folder, markdown, rich text converter, link, github
    'path': '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M 4 4 C 2.9057453 4 2 4.9057453 2 6 L 2 18 C 2 19.094255 2.9057453 20 4 20 L 20 20 C 21.094255 20 22 19.094255 22 18 L 22 8 C 22 6.9057453 21.094255 6 20 6 L 12 6 L 10 4 L 4 4 z M 4 6 L 9.171875 6 L 11.171875 8 L 20 8 L 20 18 L 4 18 L 4 6 z"/></svg>',
    'md': '<svg viewBox="0 3 24 18" style="width:20px"><path fill="currentColor" d="M 2 4 C 0.9069372 4 0 4.9069372 0 6 L 0 18 C 0 19.093063 0.9069372 20 2 20 L 22 20 C 23.093063 20 24 19.093063 24 18 L 24 6 C 24 4.9069372 23.093063 4 22 4 L 2 4 z M 2 6 L 22 6 L 22 18 L 2 18 L 2 6 z M 5 8 L 5 16 L 7 16 L 7 11.675781 L 7.625 13 L 9.375 13 L 10 11.675781 L 10 16 L 12 16 L 12 8 L 10 8 L 8.5 11.058594 L 7 8 L 5 8 z M 16 8 L 16 12 L 14 12 L 17 16 L 20 12 L 18 12 L 18 8 L 16 8 z"/></svg>',
    'rich': '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M 5 3 C 3.9045455 3 3 3.9045455 3 5 L 5 5 L 19 5 L 19 14 L 17 14 L 20 17 L 23 14 L 21 14 L 21 5 C 21 3.9069372 20.093063 3 19 3 L 5 3 z M 4 7 L 1 10 L 3 10 L 3 19 C 3 20.095455 3.9045455 21 5 21 L 19 21 C 20.093063 21 21 20.093063 21 19 L 19 19 L 5 19 L 5 10 L 7 10 L 4 7 z M 8 7 L 8 9 L 16 9 L 16 7 L 8 7 z M 8 11 L 8 13 L 13 13 L 13 11 L 8 11 z M 8 15 L 8 17 L 16 17 L 16 15 L 8 15 z"/></svg>',
    'link': '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M 6 7 C 3.239 7 1 9.239 1 12 C 1 14.761 3.239 17 6 17 L 10 17 L 10 15 L 6 15 C 4.343 15 3 13.657 3 12 C 3 10.343 4.343 9 6 9 L 10 9 L 10 7 L 6 7 z M 14 7 L 14 9 L 18 9 C 19.657 9 21 10.343 21 12 C 21 13.657 19.657 15 18 15 L 14 15 L 14 17 L 18 17 C 20.761 17 23 14.761 23 12 C 23 9.239 20.761 7 18 7 L 14 7 z M 7 11 L 7 13 L 17 13 L 17 11 L 7 11 z"/></svg>',
    'github': '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M10.9,2.1c-4.6,0.5-8.3,4.2-8.8,8.7c-0.5,4.7,2.2,8.9,6.3,10.5C8.7,21.4,9,21.2,9,20.8v-1.6c0,0-0.4,0.1-0.9,0.1 c-1.4,0-2-1.2-2.1-1.9c-0.1-0.4-0.3-0.7-0.6-1C5.1,16.3,5,16.3,5,16.2C5,16,5.3,16,5.4,16c0.6,0,1.1,0.7,1.3,1c0.5,0.8,1.1,1,1.4,1 c0.4,0,0.7-0.1,0.9-0.2c0.1-0.7,0.4-1.4,1-1.8c-2.3-0.5-4-1.8-4-4c0-1.1,0.5-2.2,1.2-3C7.1,8.8,7,8.3,7,7.6C7,7.2,7,6.6,7.3,6 c0,0,1.4,0,2.8,1.3C10.6,7.1,11.3,7,12,7s1.4,0.1,2,0.3C15.3,6,16.8,6,16.8,6C17,6.6,17,7.2,17,7.6c0,0.8-0.1,1.2-0.2,1.4 c0.7,0.8,1.2,1.8,1.2,3c0,2.2-1.7,3.5-4,4c0.6,0.5,1,1.4,1,2.3v2.6c0,0.3,0.3,0.6,0.7,0.5c3.7-1.5,6.3-5.1,6.3-9.3 C22,6.1,16.9,1.4,10.9,2.1z"/></svg>',
}


def copy_options(run, name, memo):
    """What a doc's bar offers to copy, in the bar's order, each as a plugin's share() gives it (see
    load_plugins). docdiff's own: the path to the file on this machine, where the page compares the
    working tree; and a Markdown doc's text, plain and formatted (see copied_text()), unless the working
    tree stands for something else (--new-label: gdocsync's export, whose text is a flattened copy). Then
    the plugins': the doc's links elsewhere."""
    repo, found = pathlib.Path(run['repo']), []
    if not run.get('head'):
        path = str(repo / name)
        found.append({'id': 'path', 'order': 10, 'label': 'Path on this machine', 'short': 'path', 'icon': ICONS['path'],
                      'note': path.replace(str(pathlib.Path.home()), '~', 1), 'text': path})
    if name.endswith('.md') and not run.get('new_label'):
        asked = f'copy?file={urllib.parse.quote(name, safe="")}'
        found += [{'id': 'md', 'order': 20, 'label': 'Markdown', 'icon': ICONS['md'], 'get': f'{asked}&as=md',
                   'note': 'its links to other docs pointing at where those are published'},
                  {'id': 'rich', 'order': 30, 'label': 'Formatted text', 'icon': ICONS['rich'], 'get': f'{asked}&as=rich',
                   'note': 'for mail, chat, Google Docs'}]
    for m in PLUGINS:
        found += hasattr(m, 'share') and m.share(run, name, memo) or []
    return sorted(found, key=lambda o: o['order'])


def copy_control(options):
    """The copy control of a doc's bar: one option is the button itself (copy path); several open from the
    button as a strip of icons, each holding its text or where to ask for it (the page's script has the
    rest). Of class ui, so a click on it is not a click on the text."""
    e = html.escape
    held = lambda o: f'data-get="{e(o["get"])}"' if 'get' in o else f'data-text="{e(o["text"])}"'
    if len(options) < 2:
        return ''.join(f' <button class="cpath ui" {held(o)} title="{e(o["label"])}: {e(o["note"])}">copy {e(o.get("short") or o["label"])}</button>'
                       for o in options)
    items = ''.join(f'<button role="menuitem" aria-label="{e(o["label"])}" data-note="{e(o["note"])}" {held(o)}>{o["icon"]}</button>'
                    for o in options)
    return (f' <span class="cpy ui"><button class="cpath" aria-haspopup="menu" aria-expanded="false" '
            f'title="Copy this doc: {e(", ".join(o["label"] for o in options))}">copy</button>'
            f'<span class="cpo" role="menu" hidden>{items}</span></span>')


# In Markdown, a fenced block or a code span, which hold no links; or a link's target, inline
# ([words](target), found by the bracket that closes its words) or in a reference's definition
# ([name]: target; a footnote's, [^name]:, is none).
LINK = re.compile(r'^ {0,3}(?P<fence>```+|~~~+).*?^ {0,3}(?P=fence)[^\n]*$|`+[^`\n]*`+|'
                  r'(?P<lead>\]\(\s*<?|^ {0,3}\[[^\]\n^][^\]\n]*\]:[ \t]*<?)(?P<to>[^\s<>()]+)', re.M | re.S)


def copied_text(run, name, rich):
    """A Markdown doc for the clipboard, as the page's new side has it: {text, said}, and with rich also
    html, the text rendered, for a paste that keeps the formatting. Its relative links to the repo's other
    files point at where readers elsewhere find those: a file's first address among what plugins offer to
    copy for it (see load_plugins, share()), with the link's anchor where the place has the Markdown's.
    A link to a file with no address stays as it is, and so does an image, which html has embedded. said
    is what to say was copied, with where its links went and how many stayed relative."""
    repo, head, memo = pathlib.Path(run['repo']), run.get('head'), {}
    if name not in {new for _, new in files_for(repo, run['base'], head, run['paths'])[0]} or not any(
            o['id'] == 'md' for o in copy_options(run, name, memo)):
        raise LookupError('no such doc to copy')
    went, stayed, addresses = {}, [], {}

    def address(path):
        if path not in addresses:
            addresses[path] = min((o for m in PLUGINS if hasattr(m, 'share') for o in m.share(run, path, memo) or []
                                   if o.get('address')), key=lambda o: o['order'], default=None)
        return addresses[path]

    def point(m):
        to = m.group('to')
        if to is None or re.match(r'[A-Za-z][A-Za-z0-9+.-]*:|/|#', to):
            return m.group(0)
        path, _, anchor = to.partition('#')
        path = os.path.normpath(os.path.join(os.path.dirname(name), urllib.parse.unquote(path.partition('?')[0])))
        if (mimetypes.guess_type(path)[0] or '').startswith('image/'):
            return m.group(0)
        o = None if path.startswith('..') else address(path)
        if not o:
            stayed.append(to)
            return m.group(0)
        went[o['address']] = went.get(o['address'], 0) + 1
        return m.group('lead') + o['text'] + (f'#{anchor}' if anchor and o.get('anchors') else '')
    text = LINK.sub(point, read(repo, head, name).decode())
    links = [f'{n} link{"s" if n > 1 else ""} → {place}' for place, n in went.items()] + [f'{len(stayed)} left relative'] * bool(stayed)
    got = {'text': text, 'said': ' · '.join(['formatted text' if rich else 'Markdown', *links])}
    if rich:
        got['html'] = '<meta charset="utf-8">' + inline_images(render(text.encode()), repo, os.path.dirname(name), head or run['base'], not head)
    return got


def build(repo, base, head, files, build_id, out, keep=(), run=None, new_label=None, publish=False, actors=()):
    sections, nav, words, pubs, commits, waiting, counts, per = [], [], WORDS[bool(head)], [], [], [], [0, 0], {}
    # The version each doc was last reviewed at, and the docs' paths, for the header's picker of it.
    lasts, docs = set(), [p for f in files for p in dict.fromkeys(f) if p]
    # Plugins' memo of what the docs' bars copy, for this build.
    memo = {}
    waiting_for = lambda k, name, wait: (f'<section id="f{k}" data-file="{html.escape(name)}"><div class="file">{html.escape(name)}'
                                         f' <span class=state>· {html.escape(wait[0])}</span></div>{wait[1]}</section>')
    for k, (old, new) in enumerate(files):
        name = new or old
        old_html, new_html, wait = htmls(repo, base, head, old, new, out)
        if wait:
            sections.append(waiting_for(k, name, wait))
            continue
        diffed = block_diff(old_html, new_html, f'f{k}')
        body, n, pieces = diffed
        if not n and name not in keep:
            continue
        copy, wait = accepted_html(repo, base, head, out, old, new, old_html, new_html)
        rnd = round_of(out, name)
        lasts.add(rnd.get('last', {}).get('id'))
        last, wait = last_reviewed(repo, base, head, out, name, old, new, rnd['last']) if 'last' in rnd and not wait else (None, wait)
        if wait:
            sections.append(waiting_for(k, name, wait))
            continue
        # Each change of base to head is still to review where the accepted copy to head has a change, and
        # reviewed (accepted) where it has none.
        stand = states(diffed, block_diff(copy, new_html, 'x'), block_diff(old_html, copy, 'x'))
        done = sorted(c for c, (t, _) in stand.items() if not t)
        todo, accepted = len(stand) - len(done), len(done)
        acts = plugin_actions(actors, old, new, pieces)
        fresh, boxes, since, interdiff = news(last, new_html, k, diffed) if last is not None else ({}, {}, '', None)
        counts[0] += todo
        counts[1] += accepted
        per[name] = [todo, accepted]
        state = 'new file' if not old else 'deleted' if not new else f'renamed from {old}' if old != new else ''
        sid = f'f{k}'
        label = html.escape(name)
        # The doc's bar copies it: its path on this machine, its text, its links elsewhere (a deleted doc has none).
        copier = copy_control(copy_options(run, new, memo)) if new else ''
        # A doc shown only because it was named, with nothing changed, stays out of the docs at the top.
        if n:
            nav.append((sid, label, f'{todo} to review · {accepted} {words["accepted"]}'))
        # The page moves a doc's ids into data-anchor in every view (page/docdiff.js's first line).
        plain = lambda h, missing: h or f'<p class="n">({missing})</p>'
        # Both, the one with nothing to move hidden: an accept on the page shows the other in place.
        bar = (f'<button class="accf" data-a="accept"{"" if todo else " hidden"}>{words["accept_file"]}</button>'
               f'<button class="accf" data-a="unaccept"{"" if accepted else " hidden"}>{words["unaccept_file"]}</button>')
        if publish and accepted:
            pubs.append([name, accepted])
        # With --commit, a file whose changes are all accepted can be committed as it reads on disk.
        if run and run.get('commit') and not head and accepted:
            (waiting.append([name, todo]) if todo else commits.append(name))
        view = lambda v, h: f'<div class="v v-{v}" data-view="{v}"></div>{isolated_html(h)}'
        # What plugins add to the file: words for its bar, data for the page.
        extra = [x for x in (m.section(run, name) for m in PLUGINS if hasattr(m, 'section')) if x]
        state = ' · '.join(filter(None, [state, *(s for s, _ in extra)]))
        data = ''.join(h for _, h in extra) + (('<script type="application/json" class="acts">' +
                                                json.dumps(acts, ensure_ascii=False).replace('</', '<\\/') + '</script>') if acts else '')
        data += f'<script type="application/json" class="done">{json.dumps(done)}</script>'
        # What changed since the last review, for its blue edges and the changes' own diffs since then.
        if fresh:
            data += ('<script type="application/json" class="round">' + json.dumps(
                {'last': version_name(rnd['last']), 'time': rnd['last']['time'], 'fresh': fresh, 'boxes': boxes}).replace('</', '<\\/') +
                '</script>' + f'<template class="since"></template>{isolated_html(since)}')
        sections.append(f'<section id="{sid}" data-file="{label}">{data}<div class="file">{label}'
                        f'{f" <span class=state>· {html.escape(state)}</span>" if state else ""}{copier}'
                        f'{f"<span class=fbar>{bar}</span>" if bar else ""}</div>'
                        f'{view("diff", body)}{view("old", plain(old_html, "new file"))}{view("new", plain(new_html, "deleted"))}'
                        f'{view("since", plain(interdiff, "deleted") if interdiff is not None else plain("", "not reviewed before: all of it is new, as in Diff"))}'
                        f'</section>')
    # This build's counts, for what is made of the run from here on: the strip of versions, plugins' tops.
    run['counted'] = {'todo': counts[0], 'done': counts[1], 'files': per}
    what, href = compared(run)
    shown = f'<a href="{html.escape(href)}" target="_blank" rel="noopener">{html.escape(what)}</a>' if href else html.escape(what)
    # The two sides in short (the old one's subject and the working tree's path only in the title).
    (old_name, old_subject), (new_name, new_subject) = side(repo, base), side(repo, head)
    sides = f'{old_name} → {new_label or (f"{new_name} {new_subject}" if head else new_name)}'
    sides_title = f'Old: {old_name} {old_subject} — New: {new_label or f"{new_name} {new_subject}"}'
    # Each doc's counts, where there are several docs: of one, the filter's counts say as much. The span
    # stays, for what plugins add to a doc's line.
    files = ' · '.join(f'<a href="#{sid}">{label}</a> <span class="n">{counted if len(nav) > 1 else ""}</span>'
                       for sid, label, counted in nav)
    title = f'docdiff · {what}'
    # One button publishes every file with accepted changes, each in turn; hidden while there are none, as
    # an accept on the page shows it in place (recount()).
    pub = (f'<button id="pub" data-files="{html.escape(json.dumps(pubs, ensure_ascii=False))}"{"" if pubs else " hidden"} '
           f'title="Publish the accepted changes of {len(pubs)} file(s)">⇪ publish accepted ({sum(n for _, n in pubs)})</button>'
           if publish else '')
    # And one commits every file whose changes are all accepted; the ones with changes left wait.
    cmt = (f'<button id="cmt" data-files="{html.escape(json.dumps(commits, ensure_ascii=False))}"{"" if commits else " hidden"} '
           f'data-waiting="{html.escape(json.dumps(waiting, ensure_ascii=False))}" '
           f'title="Commit the {len(commits)} file(s) whose changes are all accepted, as they read on disk">⇪ commit accepted ({len(commits)})</button>'
           if run and run.get('commit') and not head else '')
    # Comparing commits, the views are named by the versions they show: the base and the head. Since is the
    # diff of the version last reviewed to the head, where that is neither (to the working tree: where a
    # doc was reviewed before).
    its, last, gone = versions_compared(repo, base, head, lasts)
    named = its and not new_label
    told = lambda label, at: f'{label}, {at[1]}: {at[2]}' + (' — ' + at[3] if at[3] else '')
    if named:
        between = last and last[0] not in (its[0][0], its[-1][0])
        buttons = [('diff', 'Diff', None, f'Diff of the base, {its[0][1]}, to the head, {its[-1][1]}: every change'),
                   *([('since', f'Since {last[1]}', last, f'Diff of {last[1]}, the version last reviewed, to the head, '
                       f'{its[-1][1]}: what changed since your review. {told("Last reviewed", last)}')] if between else []),
                   ('old', 'Base', its[0], told('Base', its[0])), ('new', 'Head', its[-1], told('Head', its[-1]))]
    else:
        buttons = [('diff', 'Diff', None, None),
                   *([('since', 'Since review', None, 'Diff of the version last reviewed to now: what changed since your review')]
                     if lasts - {None} else []),
                   ('old', 'Old', None, None), ('new', 'New', None, None)]
    seg = ''.join(f'<button data-v="{v}" aria-pressed="{str(v == "diff").lower()}"'
                  + (f' data-date="{html.escape(at[4])}"' if at else '') + (f' title="{html.escape(title)}"' if title else '')
                  + f'>{label}</button>' for v, label, at, title in buttons)
    sides = '' if named else f'<span class="n" title="{html.escape(sides_title)}">{html.escape(sides)}</span>'
    # The filter: which changes n and p step through, and the status counts; ● new narrows it to the new ones.
    filters = [('all', 'All'), ('todo', 'To review'), ('done', words['Accepted'])]
    filt = ''.join(f'<button data-f="{f}" aria-pressed="false">{label}</button>' for f, label in filters)
    # The page runs its own script alone. A doc's raw HTML stays in its render (an <img onerror>, a <script>,
    # a javascript: link), and would run as this page, whose origin the server takes POSTs from, docdiff's
    # and the code review's; the policy allows only the script whose hash it names, here or put in later.
    # Nor does a doc's <form> post when clicked: the server reads any POST's body as JSON, and the page has none.
    # Nor does a doc's <base> send the page's requests, all relative, to another host. Nor does an image load from
    # another host (remote_images_inlined()).
    named_plugins = [(m.__name__.removeprefix('docdiff_'), m) for m in PLUGINS]
    script = page_code('docdiff.js') + ''.join(getattr(m, 'SCRIPT', '') + page_code(f'{name}.js') for name, m in named_plugins)
    style = TOKENS.read_text() + page_code('docdiff.css') + ''.join(getattr(m, 'STYLE', '') + page_code(f'{name}.css') for name, m in named_plugins)
    allowed = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="script-src 'sha256-{allowed}'; form-action 'none'; base-uri 'none'; img-src 'self' data:">
<title>{html.escape(title)}</title><style>{style}</style></head><body class="show-diff" data-view="diff" data-repo="{html.escape(str(repo))}" data-build="{build_id}">
<div class="what"><b>{shown}</b>{sides}</div>
{timeline(its, last, gone) if named else ""}<div class="files">{files}</div>
<header>{flow(run)}<span id="views" class="seg" data-key="v" title="v cycles the views: the diffs, and the old and new versions clean">{seg}</span>
<span id="filt" class="seg step">{filt}</span><span id="newp" class="pair step"><button id="fresh" class="step" aria-pressed="false"></button>{last_picker(repo, head, its, last, gone, docs)}</span><span class="pair step"><button id="prev" class="step" data-key="p" title="Previous change (p or k)">↑<span class="lbl"> prev</span></button><button id="next" class="step" data-key="n" title="Next change (n or j)"><span class="lbl">next change </span>↓</button></span>
<span id="pos" class="n"></span><button id="acc" class="step primary" data-key="a">{words['accept']}</button><button id="rev" data-key="r" title="{words['revisit_title']}">{words['revisit']}</button>{pub}{cmt}</header>
<main>{page_top(run)}{"".join(sections)}</main>
<div id="rp" class="panel" hidden><div id="rx" class="n" hidden></div><blockquote id="rq"></blockquote><textarea id="rt" placeholder="{words['question']}"></textarea>
<span class="hint n">⇧↵ adds a line</span><button id="rc" data-key="esc">Cancel</button><button id="rs" class="primary" data-key="↵">Send</button></div>
{'<div id="pp" class="panel" hidden><div id="pt"></div><button id="pc">Cancel</button><button id="ps" class="primary">Publish</button></div>' if pub else ''}
{'<div id="cmp" class="panel" hidden><div id="cmx"></div><input id="cmm" placeholder="Commit message"><button id="cmc">Cancel</button><button id="cms" class="primary">Commit</button></div>' if cmt else ''}
<div id="pop" hidden><button id="pa">✓</button><button id="pr" title="{words['revisit_key']}">✎</button><button id="psn" hidden></button></div>
<div id="since" class="ui" hidden></div>
<script type="application/json" id="words">{json.dumps(words, ensure_ascii=False)}</script>
<script>{script}</script></body></html>''', len(sections), counts, per


def compared(run):
    """What a run compares, for the page's header and the index of reviews: a plugin's words (a PR, a Google
    Doc) with a link or None, or else commits or the uncommitted edits."""
    repo = pathlib.Path(run['repo'])
    return next((t for t in (m.title(run) for m in PLUGINS if hasattr(m, 'title')) if t), None) or (
        (f'Commits · {repo.name} · {run["base"]}..{run["head"]}' if run.get('head') else f'Uncommitted edits · {repo.name}'), None)


def page_top(run):
    """What plugins put above the docs (their top())."""
    return ''.join(t for t in (m.top(run) for m in PLUGINS if run and hasattr(m, 'top')) if t)


def files_for(repo, base, head, paths):
    """Changed files [(old, new)], plus files named in paths that have no changes, so they can be
    revised as edits land, files named in paths in their order; and the names of those."""
    files = changed_files(repo, base, head, paths)
    named = [p for p in paths if (repo / p).is_file() and p not in {new for _, new in files}]
    place = {p: i for i, p in enumerate(paths)}
    return sorted(files + [(p, p) for p in named], key=lambda f: place.get(f[1] or f[0], len(place))), named


def rebuild(out, build_id=None):
    """The page for the run recorded in out, then build.json, so an open page reloads into it, unless the
    build's id is one it took as its own (see review_post())."""
    run = json.loads((out / '.run.json').read_text())
    repo = pathlib.Path(run['repo'])
    files, named = files_for(repo, run['base'], run.get('head'), run['paths'])
    build_id = build_id or str(time.time_ns())
    # Read before the page is made: an edit that lands meanwhile then shows as the repo having moved on,
    # and the next request rebuilds. Read after, it would pass for built, and the page would keep changes
    # the files no longer have ("that change is gone" on accept, and no reload to cure it).
    built_from = fingerprint(run)
    actors = [f for f in (m.actions(run) for m in PLUGINS if hasattr(m, 'actions')) if f]
    page, shown, (todo, done), per = build(repo, run['base'], run.get('head'), files, build_id, out, named, run,
                                           run.get('new_label'), bool(run.get('publish')), actors)
    # Each written whole and then swapped in, so a page that reloads meanwhile never gets half of one. The
    # counts, each file's too, are for the index of reviews and for the project's other links, whose counts
    # this page was made with (see refresh()).
    for name, text in (('index.html', page), ('build.json', json.dumps(
            {'id': build_id, 'from': built_from, 'todo': todo, 'done': done, 'files': per, 'with': beside(run)}))):
        (out / f'{name}.tmp').write_text(text)
        (out / f'{name}.tmp').replace(out / name)
    return repo, run['base'], shown


def rebuild_after(out, lock, build_id):
    """rebuild(), once the request that asked for it lets go of the review's lock."""
    with lock:
        try:
            rebuild(out, build_id)
        except Exception:
            traceback.print_exc()


def fingerprint(run):
    """What a build was made from: docdiff's code (CODE, and the page's, page_signature()), the revisions, and
    the working tree's changed files with their sizes and times, so the server can tell when the repo has moved
    on (a commit, an edit, a new export), or docdiff has."""
    repo = pathlib.Path(run['repo'])
    revs = [CODE, page_signature()] + [git(repo, 'rev-parse', '--verify', '--quiet', r, check=False).stdout.decode().strip()
                     for r in filter(None, (run['base'], run.get('head')))]
    if run.get('head'):
        return ' '.join(revs)
    marks = []
    for line in git(repo, 'status', '--porcelain', '-uall', check=False).stdout.decode().splitlines():
        try:
            s = (repo / line[3:].split(' -> ')[-1]).stat()
            marks.append(f'{line}:{s.st_size}:{s.st_mtime_ns}')
        except OSError:
            marks.append(line)
    return ' '.join(revs) + '|' + '|'.join(marks)


def reviews():
    """Every review in HOME, (dir, run), by name: one whose dir is elsewhere (--out) once, by the name its
    link in HOME has; one whose run cannot be read is left out."""
    for d in sorted(HOME.iterdir()) if HOME.is_dir() else []:
        try:
            run = json.loads((d / '.run.json').read_text())
        except (OSError, ValueError):
            continue
        if NAME.fullmatch(d.name) and run.get('name', d.name) == d.name:
            yield d, run


def built(out):
    """A review's last build, as build.json keeps it; {} before the first."""
    try:
        return json.loads((out / 'build.json').read_text())
    except (OSError, ValueError):
        return {}


def links(project):
    """A project's reviews, [(dir, run)], each a link between two versions of the project's docs (--link PART
    FROM TO), as the versions flow: a link into a version before the links out of it, and the project's
    own review first among the links into one. A review whose repo is gone (a session's worktree,
    removed) is no link any more."""
    found = [(d, run) for d, run in reviews() if run.get('project') == project and run.get('link')
             and pathlib.Path(run['repo']).is_dir()] if project else []
    to = {run['link'][1]: run['link'][2] for _, run in found}

    def ahead(v, seen=()):
        return 0 if v not in to or v in seen else 1 + ahead(to[v], (*seen, v))
    return sorted(found, key=lambda x: (-ahead(x[1]['link'][1]), x[1]['link'][2], x[0].name != project, x[0].name))


def linked(run):
    """The links of the run's project in that order, for the strip of versions and for plugins: each one's
    part of the address, its two versions, whether it is the run's own, what it does with accepted changes
    (commit, publish or nothing), and its counts, each file's too ({file: [to review, accepted]}): the
    run's own from the build being made, the others' from their last (None before it). A link with
    nothing left gives way to another into the same version, unless it is the run's own."""
    found, first = [], {}
    for d, r in links(run.get('project')):
        mine = r.get('name') == run.get('name')
        b = run.get('counted') if mine and run.get('counted') else built(d)
        b = b if 'files' in b else {}
        found.append({'part': r['link'][0], 'from': r['link'][1], 'to': r['link'][2], 'current': mine,
                      'action': 'commit' if r.get('commit') and not r.get('head') else 'publish' if r.get('publish') else None,
                      'commits': bool(r.get('head')), 'todo': b.get('todo'), 'done': b.get('done'), 'files': b.get('files', {})})
        first.setdefault(r['link'][2], found[-1])
    return [x for x in found if x['current'] or x['todo'] or x['done'] or first[x['to']] is x]


def left(x, name=None):
    """What a link (of linked()) has left, in words, of all its docs or of the one named: what is to review,
    then what is accepted, by what comes of it next: 'to commit' once its doc has nothing to review (a
    commit takes whole docs), 'to publish'; 'in step' with neither."""
    if x['todo'] is None:
        return ['not built yet']
    per = [x['files'].get(name, [0, 0])] if name else list(x['files'].values())
    todo, done = (sum(c[i] for c in per) for i in (0, 1))
    ready = sum(d for t, d in per if not t) if x['action'] == 'commit' else done if x['action'] == 'publish' else 0
    counts = [(todo, 'to review'), (ready, f'to {x["action"]}'), (done - ready, WORDS[x['commits']]['accepted'])]
    return [f'{n} {w}' for n, w in counts if n] or ['in step']


def flow(run):
    """The strip of a project's versions, first in the page's header: each link a chip from its version to
    the next, with what it has left (see left()), the page's own filled; a click swaps the diff below for
    that link's. Nothing for a review in no project."""
    e, out, last = html.escape, [], None
    for to, group in itertools.groupby(linked(run), key=lambda x: x['to']):
        for x in group:
            words = e(', '.join(left(x)))
            # A link out of the version just named needs no name of its own.
            source = f'<b>{e(x["from"])}</b>' if x['from'] != last else ''
            out.append(f'<a class="ln lnk{" on" if x["current"] else ""}" href="../{e(x["part"])}/" '
                       f'title="{e(x["from"])} → {e(to)}: {words}">{source}<span>{words}</span><i>→</i></a>')
        out.append(f'<span class="node">{e(to)}</span>')
        last = to
    return f'<nav class="flow ui">{"".join(out)}</nav>' if out else ''


def beside(run):
    """What a page shows of its project's other links, which its build is made with too: their counts."""
    return [[x['part'], x['from'], x['to'], x['todo'], x['done'], x['files']] for x in linked(run) if not x['current']]


def refresh(out, run):
    """Rebuilds the review's page when its repo has moved on since the build (a commit, an edit, a new
    export), or, in a project, when another link's counts have: those links first, each when its own
    repo has moved on, so the strip shows no count that link's page would not."""
    for d, r in links(run.get('project')):
        if r.get('name') != run.get('name') and ('files' not in built(d) or built(d).get('from') != fingerprint(r)):
            # One link that cannot be built (its base gone, say) leaves the others their pages.
            try:
                rebuild(d)
            except (Exception, SystemExit):
                pass
    b = built(out)
    if b.get('from') != fingerprint(run) or b.get('with', []) != beside(run):
        rebuild(out)


def opening(project):
    """The part a project's page opens on: its first link, as the versions flow, that has changes to review
    or accepted ones to hand on; the last one when none has."""
    found = links(project)
    return next((r for d, r in found if built(d).get('todo') or built(d).get('done')), found[-1][1])['link'][0]


def hand_on(run, moves):
    """Accept once: the files a commit just moved from one text to another, every change accepted (moves:
    {file: (ident() before, after)}), are noted on the project's next links, the ones out of the version
    this link leads to, in accepted/<file>.arrived.json. When the move shows up there (after an export,
    say), its changes come accepted (see arrived(), carry()), so what was reviewed before the commit is
    not reviewed again before it is published. A next link takes the note when its new side is the text
    the move starts from, or its last note ends there; its accepted copy and round are started for it,
    as the note is about the text that round has seen. Any other loses its note."""
    for d, r in links(run.get('project')):
        if r.get('name') == run.get('name') or r['link'][1] != run['link'][2]:
            continue
        try:
            repo, base, head = pathlib.Path(r['repo']), r['base'], r.get('head')
            files = {new or old: (old, new) for old, new in files_for(repo, base, head, r['paths'])[0]}
            for name, (was, then) in moves.items():
                mark = d / 'accepted' / f'{name}.arrived.json'
                chain = json.loads(mark.read_text()) if mark.exists() else []
                if name not in files:
                    continue
                if not chain or chain[-1]['new'] != was:
                    old, new = files[name]
                    old_html, new_html, wait = htmls(repo, base, head, old, new, d)
                    copy, wait = (None, wait) if wait else accepted_html(repo, base, head, d, old, new, old_html, new_html)
                    if wait or ident(new_html) != was:
                        mark.unlink(missing_ok=True)
                        continue
                    if not (d / 'accepted' / f'{name}.html').exists():
                        save_copy(repo, base, d, name, copy)
                    see(repo, head, d, name, new_html)
                    chain = []
                mark.write_text(json.dumps(chain + [{'old': was, 'new': then, 'time': now()}]))
        # One link that cannot be read leaves the commit, and the other links, as they are.
        except (Exception, SystemExit):
            continue


def move(out, req, accept):
    """Accept changes of a file (req keys, or the one key), or the whole file (all), into the accepted copy,
    or take them back out. Returns the keys of the file's changes that read as accepted then, as a build
    marks them (see build()); the page settles them in place."""
    run = json.loads((out / '.run.json').read_text())
    repo, base, head, name = pathlib.Path(run['repo']), run['base'], run.get('head'), req['file']
    old, new = next((f for f in files_for(repo, base, head, run['paths'])[0] if (f[1] or f[0]) == name), (None, None))
    old_html, new_html, wait = htmls(repo, base, head, old, new, out)
    if wait:
        raise LookupError('that file is not rendered yet; reload the page')
    copy, wait = accepted_html(repo, base, head, out, old, new, old_html, new_html)
    if wait:
        raise LookupError('that file is not rendered yet; reload the page')
    diffed = block_diff(old_html, new_html, 'x')
    if req.get('all'):
        text = new_html if accept else old_html
    else:
        # The key is a change's of base to head: the changes of the accepted copy at its place move (see
        # states()). A page from before keys a change of copy to head, or of base to copy, itself.
        reviewing, reviewed = block_diff(copy, new_html, 'x'), block_diff(old_html, copy, 'x')
        stand, keys = states(diffed, reviewing, reviewed), set()
        for key in req.get('keys') or [req['key']]:
            todo, done = stand.get(key, ([key],) * 2)
            keys |= set(todo if accept else done)
        pieces = (reviewing if accept else reviewed)[2]
        if not keys or not keys <= {k for _, _, ps in pieces for k, _, _ in ps}:
            raise LookupError('that change is gone; reload the page')
        text = apply(pieces, 'old' if accept else 'new', keys)
    save_copy(repo, base, out, name, text)
    see(repo, head, out, name, new_html)
    stand = states(diffed, block_diff(text, new_html, 'x'), block_diff(old_html, text, 'x'))
    return sorted(c for c, (t, _) in stand.items() if not t)


def reviewed_at(repo, base, head, out, paths, rev):
    """Makes rev the version each changed file was last reviewed at, as if you had reviewed it there (on
    GitHub, say): what changed since then is new since your last review. What is reviewed stays as it is;
    a round there was goes to <out>/backup first."""
    if git(repo, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}', check=False).returncode:
        sys.exit(f'unknown revision: {rev}')
    for old, new in files_for(repo, base, head, paths)[0]:
        name, rnd = new or old, round_of(out, new or old)
        if rnd:
            backup(out, name)
        rnd['last'] = {'id': commit(repo, rev), 'time': now()}
        (out / 'accepted' / f'{name}.last.html').unlink(missing_ok=True)
        save_round(out, name, rnd)


def iterations(repo, base, head):
    """The versions of base..head to count what is new from, oldest first, each (commit, short, subject,
    author, date): the base, then the commits on top of it, first parents only, as GitHub lists a PR's.
    None for the working tree."""
    if not head:
        return []
    return commits_of(repo, '-1', base) + commits_of(repo, '--first-parent', '--reverse', f'{base}..{head}')


def commits_of(repo, *args):
    return [l.split('\0') for l in git(repo, 'log', '--format=%H%x00%h%x00%s%x00%an%x00%cI', *args, check=False).stdout.decode().splitlines()]


def lines_to(repo, rev, head, paths):
    """How many lines the docs (paths) gain and lose from rev to head, or None where the clone does not have
    both at hand: a blobless clone fetches nothing for it."""
    r = git(repo, '--no-lazy-fetch', 'diff', '--shortstat', rev, head, '--', *paths, check=False)
    if r.returncode:
        return None
    said = r.stdout.decode()
    return [int(m.group(1)) if (m := re.search(rf'(\d+) {w}', said)) else 0 for w in ('insertion', 'deletion')]


def versions_compared(repo, base, head, lasts):
    """The versions a review of commits compares: iterations(), and the version last reviewed, one of them
    or, where the docs' rounds name another (a head from before a force push), that one, gone. ([], None,
    False) for the working tree. lasts holds each doc's last reviewed, None for a doc with none."""
    its, last = iterations(repo, base, head), next(iter(lasts)) if len(lasts) == 1 else None
    if not its or not last or last.startswith('tree:'):
        return its, None, False
    found = next((v for v in its if v[0] == last), None)
    return its, found or (commits_of(repo, '-1', last) or [[last, last[:7], '', '', '']])[0], not found


def last_picker(repo, head, its, last, gone, paths):
    """The header's picker of the version last reviewed (see reviewed_at(), versions_compared()): a button
    that shows it and opens a list of its and, first, last where it is gone, each with its subject, author,
    date and the lines the docs (paths) change from it to the head (the page's script draws the list), from
    it with the base's later changes in it, as Since counts (replayed(), with nothing fetched). Only where
    there is a choice: two commits on top of the base at least, or a last reviewed that is gone."""
    if not gone and len(its) < 3:
        return ''
    kind = lambda i: 'base' if i == 0 else 'head' if i == len(its) - 1 else ''
    lines = lambda c: lines_to(repo, replayed(repo, its[0][0], c, fetch=False) or c, head, paths)
    versions = [{'id': c, 'short': h, 'subject': s, 'author': a, 'date': d, 'tag': k, 'lines': lines(c)}
                for (c, h, s, a, d), k in [*([(last, 'gone')] if gone else []), *((v, kind(i)) for i, v in enumerate(its))]]
    picked = last and last[1]
    data = html.escape(json.dumps({'versions': versions, 'last': last and last[0], 'head': its[-1][1]}, ensure_ascii=False))
    return (f'<span id="lastp" class="pick"{f" data-last={picked}" if picked else ""} data-versions="{data}">'
            f'<button type="button" aria-haspopup="listbox" aria-expanded="false">{f"since {picked}" if picked else "new since…"}</button></span>')


def timeline(its, last, gone):
    """The versions a review of commits compares, on a line above the toolbar: the base and the head, with
    the page's diff between them under it, and the version last reviewed, with what is new since it under
    it (see versions_compared()). The page's script adds the dates and the counts, and makes each point a
    way in: the base and the head open their views, the last reviewed the picker."""
    if not its:
        return ''
    e, (b, h), lr = html.escape, (its[0], its[-1]), ' · last reviewed'
    point = lambda v, role, cls: (f'<button type="button" class="tlp {cls}" data-date="{e(v[4])}" title="{e(v[2] + (" — " + v[3] if v[3] else ""))}">'
                                  f'<i></i><b>{e(v[1])}</b><span class="n">{e(role)}<span class="tlw"></span></span></button>')
    middle = last and last[0] not in (b[0], h[0])
    return ('<div class="tl ui"><div class="tll"></div>'
            + point(b, 'base' + (lr if last and last[0] == b[0] else ''), 'tl-base')
            + (point(last, 'last reviewed' + (', gone' if gone else ''), 'tl-last') if middle else '')
            + point(h, 'head' + (lr if last and last[0] == h[0] else ''), 'tl-head')
            + '<div class="tlb tl-all"><span id="tl-all"></span></div>'
            + (f'<div class="tlb tl-new{" tl-mid" if middle else ""}"><span id="tl-new"></span></div>' if last and last[0] != h[0] else '')
            + '</div>')


def publish(out, name):
    """Runs the --publish command on the file's accepted copy, written as Markdown, and returns what it
    printed; once it succeeds, the accepted copy and its round start over from the base, which the command
    updated."""
    run = json.loads((out / '.run.json').read_text())
    copy, target = out / 'accepted' / f'{name}.html', out / 'accepted' / f'{name}.md'
    if name not in {new or old for old, new in files_for(pathlib.Path(run['repo']), run['base'], run.get('head'), run['paths'])[0]}:
        raise LookupError('no such file in this diff')
    if not copy.exists():
        raise LookupError('nothing accepted in that file')
    # Links are the render's own (bare addresses), not the text's, and would come back as Markdown links.
    page = re.sub(r'</?a\b[^>]*>', '', copy.read_text())
    r = subprocess.run(['pandoc', '-f', 'html', '-t', 'gfm', '--wrap=none'], input=page, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'pandoc: {r.stderr.strip()}')
    target.write_text(r.stdout)
    cmd = run['publish'].replace('{file}', shlex.quote(name)).replace('{target}', shlex.quote(str(target)))
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    printed = (r.stdout + r.stderr).strip()
    if r.returncode:
        raise RuntimeError(printed or f'{cmd}: exit {r.returncode}')
    for f in (target, *(out / 'accepted' / f'{name}{s}' for s in COPY_FILES)):
        f.unlink(missing_ok=True)
    rebuild(out)
    return printed


def commit_accepted(out, req):
    """Commits the files req['files'] names, each as it reads on disk, once every change in it is accepted,
    with req['message'] (or one naming them). With --commit-into PATH (this page is an edit session's
    worktree), the commit then lands on that checkout too, cherry-picked; if it does not apply there, it
    stays on the session's branch and the reply says so. Then runs --after-commit in the background, if
    given (an export, so a page of the Google Docs shows the commit). Returns what happened."""
    run = json.loads((out / '.run.json').read_text())
    repo, base, head = pathlib.Path(run['repo']), run['base'], run.get('head')
    if not run.get('commit') or head:
        raise LookupError('this page does not commit')
    names, moves = [str(n) for n in req.get('files') or []], {}
    files = {new or old: (old, new) for old, new in files_for(repo, base, head, run['paths'])[0]}
    for n in names:
        if n not in files:
            raise LookupError(f'{n}: not in this diff')
        old, new = files[n]
        old_html, new_html, wait = htmls(repo, base, head, old, new, out)
        copy, wait = (None, wait) if wait else accepted_html(repo, base, head, out, old, new, old_html, new_html)
        if wait or block_diff(copy, new_html, 'c')[1] or not block_diff(old_html, copy, 'c')[1]:
            raise LookupError(f'{n}: not every change in it is accepted')
        moves[n] = (ident(old_html), ident(new_html))
    if not names:
        raise LookupError('nothing to commit')
    message = str(req.get('message') or '').strip() or 'Update ' + ', '.join(names)
    for args in (['add', '--', *names], ['commit', '-q', '-m', message, '--', *names]):
        r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError((r.stdout + r.stderr).strip() or f'git {args[0]} failed')
    done, landed = f"committed {git(repo, 'log', '-1', '--format=%h %s').stdout.decode().strip()}", True
    if run.get('commit_into'):
        into, sha = run['commit_into'], git(repo, 'rev-parse', 'HEAD').stdout.decode().strip()
        r = subprocess.run(['git', '-C', into, 'cherry-pick', sha], capture_output=True, text=True)
        if r.returncode:
            subprocess.run(['git', '-C', into, 'cherry-pick', '--abort'], capture_output=True)
            why = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith(('CONFLICT', 'error', 'fatal'))]
            done += f'; not landed on {into}, it stays on this session\'s branch: ' + (why[0] if why else 'git cherry-pick failed')
            landed = False
        else:
            done += f"; landed on {into} as {git(pathlib.Path(into), 'log', '-1', '--format=%h').stdout.decode().strip()}"
    if landed and run.get('project'):
        hand_on(run, moves)
    if run.get('after_commit'):
        with open(out / 'after-commit.log', 'w') as log:
            subprocess.Popen(run['after_commit'], shell=True, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    rebuild(out)
    return done


def framed(path):
    """Whether a GET of path is answered on localhost too, where specs render (respec.py): a review's
    sources alone (/<name>/src/…, or /<project>/<part>/src/… of a project's link, no part being src), so a
    spec's own scripts read no review's state. Only the page posts: a spec's render
    frame is on localhost, another origin, though the same server."""
    m = re.fullmatch(r'/([^/]*)/([^/]*)/src/.*', path)
    return bool(re.fullmatch(r'/[^/]*/src/.*', path) or m and any(r['link'][0] == m.group(2) for _, r in links(m.group(1))))


def respond(h, method):
    """A request redpen's server (../base/server.py) hands on, in docdiff's code as it is now: /<name>/… is
    a review's: the files in its dir and its routes (see review_get(), review_post()). A project's reviews
    (--project, --link) are at /<project>/<part>/… instead, each link at its part, and /<project>/ opens
    the first of them with work (see opening()); a link's review asked for by its own name leads there
    too. Where the request comes from, the server has checked (see framed())."""
    url = urllib.parse.urlsplit(h.path)
    query = f'?{url.query}' if url.query else ''
    m = re.fullmatch(r'/([^/]*)(/.*)?', url.path)
    if not m or not NAME.fullmatch(m.group(1)):
        return h.send_error(404, 'no such review')

    def lead(code, where):
        h.send_response(code)
        h.send_header('Location', where + query)
        h.send_header('Content-Length', '0')
        h.end_headers()

    def moved(path, where):
        """What is left at an address a review had before it was a project's link: its page leads to the
        link's, and a page still open there reloads into that (it asks for build.json)."""
        if path in ('/', '/index.html'):
            return lead(302, where())
        if path == '/build.json':
            return send(h, 200, json.dumps({'id': 'moved'}).encode(), 'application/json')
        h.send_error(404, 'no such review')
    first, rest = m.group(1), m.group(2)
    if rest is None:
        return lead(301, f'{url.path}/')
    found = links(first)
    if found:
        part, slash, rest = rest[1:].partition('/')
        out = next((d for d, r in found if r['link'][0] == part), None)
        lock = h.server.locks.setdefault(first, threading.Lock())
        if not out:
            def where():
                # The counts that pick the link are the repos' as they are now.
                with lock:
                    refresh(*found[0])
                return f'/{first}/{opening(first)}/'
            return moved(f'/{part}', where)
        if not slash:
            return lead(301, f'{url.path}/')
        rest = f'/{rest}'
    else:
        out = HOME / first
        try:
            run = json.loads((out / '.run.json').read_text())
        except (OSError, ValueError):
            return h.send_error(404, 'no such review')
        if any(d.name == first for d, _ in links(run.get('project'))):
            return moved(rest, lambda: f'/{run["project"]}/{run["link"][0]}/')
        # Rebuilds and posts take turns, per review, or per project: a link's page shows the other links' counts.
        lock = h.server.locks.setdefault(first, threading.Lock())
    h.path, h.directory = rest + query, str(out)
    if method == 'HEAD':
        return http.server.SimpleHTTPRequestHandler.do_HEAD(h)
    (review_post if method == 'POST' else review_get)(h, out, lock)


def review_get(h, out, lock):
    """A GET in a review: its page or build.json, rebuilt first if the repo has moved on (see refresh());
    /copy, a doc's text for the clipboard (see copied_text()); a plugin's route (see load_plugins); or
    else a file in its dir."""
    url = urllib.parse.urlsplit(h.path)
    run = json.loads((out / '.run.json').read_text())
    # An open page asks for build.json every second or two: when the repo has moved on since the
    # build, rebuild first, so the page reloads into what the repo now holds.
    if url.path in ('/', '/index.html', '/build.json'):
        with lock:
            refresh(out, run)
    # A doc's text for the clipboard, asked by its bar's copy control.
    if url.path == '/copy':
        asked = urllib.parse.parse_qs(url.query)
        try:
            got = copied_text(run, asked.get('file', [''])[0], asked.get('as') == ['rich'])
        except LookupError as e:
            return h.send_error(404, str(e))
        return send(h, 200, json.dumps(got, ensure_ascii=False).encode(), 'application/json')
    got = next(filter(None, (m.get(run, urllib.parse.unquote(url.path), url.query)
                             for m in PLUGINS if hasattr(m, 'get'))), None)
    if not got:
        return http.server.SimpleHTTPRequestHandler.do_GET(h)
    data, mime = got
    if data is None:
        return h.send_error(404)
    send(h, 200, data, mime)


def revisited(out, req, log=None):
    """A revisit the page sends, kept in the review's revisit.jsonl, or in log, a store every page showing
    a thread from elsewhere shares (a reply request, see plugins/review.py), through redpen's channel
    (../base/channel.py); and what the page is told: whether a command waits for it (watched), and else
    when it reaches the review's owner, the session that ran it (delivery: 'now', 'turn' or 'message', as
    the channel says), marked for its mod; with no owner (docdiff run outside a session), or one that is
    closed (its requests would wait unread until it is resumed), the page copies it for the user to paste.
    In a store, an ask names its owner, the store being every page's, and the owner's prompt hook and
    waiting command look there too; a command waiting on a store may be another session's, so the owner's
    mod is told all the same."""
    channel, own = shared('channel'), out / 'revisit.jsonl'
    log = log or own
    owner = json.loads((out / '.run.json').read_text()).get('owner')
    owner = owner if channel.session_record(owner) and not channel.is_closed(owner) else None
    is_shared = log != own
    if owner and is_shared:
        req = {**req, 'owner': owner}
        channel.note_log(owner, log)
    _, watcher = channel.asked(log, req, unwatched=None if owner else 'clipboard')
    if owner and (not watcher or is_shared):
        channel.mark_unwatched(owner)
    return {'watched': bool(watcher), 'delivery': channel.delivery(log, owner) if owner and not watcher else None}


def review_post(h, out, lock):
    """The page's POSTs in a review: /accept and /unaccept move a change into or out of the accepted copy
    and rebuild the page; /reviewed-at makes a version the one last reviewed (see last_picker()) and rebuilds
    it; /revisit appends to revisit.jsonl; /commit and /publish commit or publish the
    accepted changes (see commit_accepted(), publish()); /open opens a link. Plugins add routes of their
    own (see load_plugins)."""
    req = json.loads(h.rfile.read(int(h.headers['Content-Length'])))
    # A link to the web, opened in the default browser rather than in the page's own, which may be an
    # embedded browser's tab.
    if h.path == '/open':
        url = str(req.get('url', ''))
        if not re.match(r'https?://', url) or urllib.parse.urlsplit(url).hostname in ('127.0.0.1', 'localhost'):
            return h.send_error(400)
        return send(h, 200, json.dumps({'opened': webbrowser.open(url)}).encode(), 'application/json')
    with lock:
        if h.path in ('/accept', '/unaccept'):
            try:
                done = move(out, req, h.path == '/accept')
            except LookupError as e:
                return h.send_error(409, str(e))
            # The page settles the file's changes in place, by done; the rest of the page a rebuild makes
            # after the answer, under the id the answer gives, which the page takes as its own, so it does
            # not load again.
            build_id = str(time.time_ns())
            threading.Thread(target=rebuild_after, args=(out, lock, build_id), daemon=True).start()
            reply = {'done': done, 'build': build_id}
        elif h.path == '/reviewed-at':
            # The header's picker of the version last reviewed (see last_picker()).
            run = json.loads((out / '.run.json').read_text())
            repo, rev = pathlib.Path(run['repo']), str(req.get('rev', ''))
            if not re.fullmatch(r'[0-9a-f]{40}', rev) or git(repo, 'cat-file', '-e', f'{rev}^{{commit}}', check=False).returncode:
                return h.send_error(409, 'unknown revision')
            reviewed_at(repo, run['base'], run.get('head'), out, run['paths'], rev)
            rebuild(out)
            reply = {}
        elif h.path == '/revisit':
            reply = revisited(out, req)
        elif h.path == '/commit':
            try:
                data, code = commit_accepted(out, req).encode(), 200
            except (LookupError, RuntimeError) as e:
                data, code = str(e).encode(), 409 if isinstance(e, LookupError) else 500
            return send(h, code, data, 'text/plain; charset=utf-8')
        elif h.path == '/publish':
            try:
                data, code = publish(out, req['file']).encode(), 200
            except (LookupError, RuntimeError) as e:
                data, code = str(e).encode(), 409 if isinstance(e, LookupError) else 500
            return send(h, code, data, 'text/plain; charset=utf-8')
        else:
            reply = next(filter(lambda r: r is not None, (m.post(out, h.path, req)
                                                          for m in PLUGINS if hasattr(m, 'post'))), None)
            if reply is None:
                return h.send_error(404)
            if h.path not in {p for m in PLUGINS for p in getattr(m, 'IN_PLACE', ())}:
                rebuild(out)
    send(h, 200, json.dumps(reply).encode(), 'application/json')


def listed_reviews():
    """The reviews, for the server's index: each one's name, where its page is, what it compares and from
    where, its counts (to review and reviewed, and the plugins' counts()), and when it was last active (run,
    accepted, commented, asked or answered). A project's reviews are one row: its versions as they flow,
    and each link's counts."""
    rows, projects = [], {}
    for d, run in reviews():
        # One review that cannot be read (its repo gone, say) leaves the others listed.
        try:
            what, link = compared(run)
            b = built(d)
            counts = ([f'{b["todo"]} to review', f'{b["done"]} {WORDS[bool(run.get("head"))]["accepted"]}'] if 'todo' in b else [])
            more = [w for m in PLUGINS if hasattr(m, 'counts') for w in m.counts(run) or []]
        except (Exception, SystemExit) as x:
            what, link, counts, more = f'not readable: {x}', None, [], []
        when = max(f.stat().st_mtime for f in [d / '.run.json', *(d / n for n in ('review.json', 'revisit.jsonl', 'answers.jsonl')),
                                                 *d.glob('accepted/*')] if f.exists())
        where = ' · '.join([str(run.get('repo', '')).replace(str(pathlib.Path.home()), '~', 1), *run.get('paths', [])])
        project = run.get('project')
        if not any(x == d for x, _ in links(project)):
            rows.append({'name': d.name, 'href': f'{d.name}/index.html', 'when': when, 'what': what, 'link': link,
                         'counts': counts + more, 'where': where})
            continue
        if project not in projects:
            xs, chain, last = linked({'project': project}), [], None
            for to, group in itertools.groupby(xs, key=lambda x: x['to']):
                chain += [', '.join(x['from'] for x in group if x['from'] != last), to]
                last = to
            projects[project] = {'name': project, 'href': f'{project}/', 'when': when, 'what': ' → '.join(filter(None, chain)),
                                 'link': None, 'counts': [f'{x["from"]} → {x["to"]}: {", ".join(left(x))}' for x in xs],
                                 'where': where}
            rows.append(projects[project])
        row = projects[project]
        row['when'] = max(row['when'], when)
        row['counts'] += [w for w in more if w not in row['counts']]
        # The project's own review is of its repo; another link's may be of a copy or a worktree.
        if d.name == project:
            row['where'] = where
    return {'title': 'Documents', 'rows': rows,
            'note': f'Every review in {str(HOME).replace(str(pathlib.Path.home()), "~", 1)}, the last active first.'}


# The arguments of a run docdiff's own page serves: two revisions, a PR, a review named or kept apart, a
# project's link and what it commits, publishes and shows from Google Docs, review rounds. A run with none
# of them, of a repository's docs against a commit, is the code page's (is_code_page_run()).
OWN_PAGE_ARGS = ('head', 'name', 'out', 'project', 'link', 'new_label', 'publish', 'commit', 'after_commit',
                 'commit_into', 'reviewed_at', 'pr', 'pr_comments', 'comments', 'refresh', 'docs')
# The code page's command, where such a run opens.
CODE_REVIEW = pathlib.Path(__file__).resolve().parent.parent / 'code' / 'review.py'


def is_code_page_run(a):
    """Whether a run is the code page's: of a repository's docs against a commit, none of its arguments
    one that only docdiff's own page serves (OWN_PAGE_ARGS), nor that page asked for (--docdiff-page)."""
    return not a.docdiff_page and not any(getattr(a, name, None) for name in OWN_PAGE_ARGS)


def code_page_command(a, repo):
    """The command that opens a code-page run's review: the git review of the work tree against --base,
    scoped to its docs, Markdown and specs, and to the paths named (from the repository's top; a glob's
    matches there)."""
    paths = [str(place) for path in a.paths
             for place in (sorted(repo.glob(path)) if glob.has_magic(path) else [repo / path])]
    return [sys.executable, '-I', str(CODE_REVIEW), '--git', str(repo), '--base', a.base, '--port', str(a.port),
            '--docs', *(['--scope', *paths] if paths else [])]


def code_page(a, repo):
    """Opens a code-page run's review, and prints what it shows and its URL as a run of docdiff's own does."""
    ran = subprocess.run(code_page_command(a, repo), capture_output=True, text=True)
    if ran.returncode:
        sys.exit((ran.stderr or ran.stdout).strip())
    shown = ran.stderr.strip().splitlines()
    print(f'{repo} vs {a.base}, on the code page (review.py --git --docs): {shown[-1] if shown else "its review"}', flush=True)
    print(f'URL: {ran.stdout.strip().splitlines()[-1]}', flush=True)


def arguments():
    """The run's arguments, the plugins' among them."""
    server = shared('server')
    p = argparse.ArgumentParser()
    p.add_argument('--repo', default='.')
    p.add_argument('--base', default='HEAD')
    p.add_argument('--head')
    p.add_argument('--name', help="the review's name: its dir is ~/.docdiff/<name> and its page /<name>/ (default: "
                                  "--out's dir name, or else the repo's name, with --pr and the PR's number)")
    p.add_argument('--out', help="the review's dir, elsewhere than ~/.docdiff/<name>, which then links to it")
    p.add_argument('--project', help="the project this review is a link of (with --link): its page is then "
                                     "/<project>/<part>/, under the strip of the project's versions")
    p.add_argument('--link', nargs=3, metavar=('PART', 'FROM', 'TO'),
                   help="the review as a link of its project: its part of the address, then in words the version "
                        "its changes come from (the new side) and the one they go to (the old side): edits "
                        "'my edits' committed")
    p.add_argument('--new-label')
    p.add_argument('--publish')
    p.add_argument('--commit', action='store_true')
    p.add_argument('--after-commit')
    p.add_argument('--commit-into')
    p.add_argument('--reviewed-at', metavar='REV',
                   help='count what changed since REV as new since your last review (once: it is not kept for reruns)')
    p.add_argument('--serve', action='store_true')
    p.add_argument('--port', type=int, default=server.default_port, help="the server's port")
    p.add_argument('--docdiff-page', action='store_true',
                   help="a repository's docs against a commit on docdiff's own page, not the code page's review of them")
    p.add_argument('paths', nargs='*')
    for m in PLUGINS:
        if hasattr(m, 'add_args'):
            m.add_args(p)
    return p.parse_args()


def main():
    server = shared('server')
    a = arguments()
    if not shutil.which('pandoc'):
        sys.exit('pandoc not found: brew install pandoc')
    top = git(pathlib.Path(a.repo), 'rev-parse', '--show-toplevel').stdout.decode().strip()
    repo = pathlib.Path(top)
    for rev in filter(None, (a.base, a.head)):
        if git(repo, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}', check=False).returncode:
            sys.exit(f'unknown revision: {rev}')
    if is_code_page_run(a):
        return code_page(a, repo)
    if a.name and (not NAME.fullmatch(a.name) or a.name in RESERVED):
        sys.exit(f'--name {a.name}: letters, digits, _, . and -, starting with a letter, digit or _; not {" or ".join(RESERVED)}')
    name = a.name or re.sub(r'[^A-Za-z0-9_.-]+', '-', pathlib.Path(a.out).resolve().name if a.out else next(
        filter(None, (m.name({**vars(a), 'repo': str(repo)}) for m in PLUGINS if hasattr(m, 'name'))), None) or repo.name).lstrip('.-')
    if name in RESERVED:
        sys.exit(f'{name} names no review: name this one with --name')
    out = pathlib.Path(a.out) if a.out else HOME / name
    before = json.loads((out / '.run.json').read_text()) if (out / '.run.json').exists() else {}
    if before.get('repo', str(repo)) != str(repo):
        sys.exit(f'{out} is the review of {before["repo"]}: name this one with --name')
    # Run again without them, a review stays the link of its project that it was.
    project, part = (a.project, a.link) if a.project or a.link else (before.get('project'), before.get('link'))
    if bool(project) != bool(part):
        sys.exit('--project and --link go together')
    if not project and links(name):
        sys.exit(f'{name} is a project, of other reviews: name this one with --name')
    if project:
        if not NAME.fullmatch(project) or project in RESERVED:
            sys.exit(f'--project {project}: a name as --name takes')
        if not PART.fullmatch(part[0]):
            sys.exit(f'--link {part[0]}: letters, digits, _ and -, starting with a letter, digit or _; not src')
        if project != name and (HOME / project / '.run.json').exists() and not any(d.name == project for d, _ in links(project)):
            sys.exit(f'{project} is a review, in no project of that name: name the project otherwise')
        if any(r['link'][0] == part[0] and d.name != name for d, r in links(project)):
            sys.exit(f'--link {part[0]}: another review is that link of {project}')
    out.mkdir(parents=True, exist_ok=True)
    # A dir elsewhere is served by a link to it in HOME, by the review's name.
    link = HOME / name
    if link.resolve() != out.resolve():
        if link.is_symlink() and not (link / '.run.json').exists():
            link.unlink()
        if link.exists():
            sys.exit(f'{link} is another review\'s: name this one with --name')
        HOME.mkdir(parents=True, exist_ok=True)
        link.symlink_to(out.resolve())
    # The server rebuilds from this after an accept; plugins read their arguments from it.
    # The session that ran it last, its owner: the page's revisits reach it as the code page's comments reach
    # theirs, by its prompt hook and its mod (see ../base/channel.py), where no command waits for them.
    owner = os.environ.get('CLAUDE_CODE_SESSION_ID') or os.environ.get('CODEX_THREAD_ID') or before.get('owner')
    run = {**{k: v for k, v in vars(a).items() if k != 'reviewed_at'}, 'project': project, 'link': part,
           'name': name, 'repo': str(repo), 'out': str(out.resolve()), 'owner': owner}
    (out / '.run.json').write_text(json.dumps(run))
    if a.reviewed_at:
        reviewed_at(repo, a.base, a.head, out, a.paths, a.reviewed_at)
    _, _, shown = rebuild(out)
    print(f'{shown} changed doc(s) in {repo} vs {a.base}{f"..{a.head}" if a.head else ""} → {out / "index.html"}',
          flush=True)
    if not shown and not page_top(run) and not project:
        return
    if a.serve:
        if not server.running(a.port):
            server.start(a.port)
        # A project's address opens its first link with work (see opening()).
        print(f'URL: http://127.0.0.1:{a.port}/' + (f'{project}/' if project else f'{name}/index.html'), flush=True)


if __name__ == '__main__':
    main()
