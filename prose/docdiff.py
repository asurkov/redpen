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
accepted_html(), next_round()); --reviewed-at REV, or the header's picker, makes REV the version last reviewed. The server runs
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
import argparse, base64, difflib, functools, hashlib, html, http.server, importlib.util, itertools, json, mimetypes, os
import pathlib, re, shlex, shutil, subprocess, sys, threading, time, traceback, urllib.parse, webbrowser

# Every review's dir, <name>, and the clones of PRs' repos (clones/); the server's log. DOCDIFF_HOME
# puts them elsewhere, for a test server that must not see the reviews in use.
HOME = pathlib.Path(os.environ.get('DOCDIFF_HOME') or pathlib.Path.home() / '.docdiff').expanduser()
NAME = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]*')
# No review's names: the clones' dir, and where the server has the reviews of code (/code/…).
RESERVED = ('clones', 'code')
# A link's part of its project's address: no dot, so it is no file of a review's dir; and not src, which
# localhost may read (see framed()).
PART = re.compile(r'(?!src$)[A-Za-z0-9_][A-Za-z0-9_-]*')

# Tags, entities, words and single punctuation marks, each with its trailing space: "nothing," and
# "nothing" share the word.
TOKEN = re.compile(r"<[^>]+>|&#?\w+;\s*|\w+(?:['’]\w+)*\s*|[^\w\s<]\s*|\s+")
BLOCK = re.compile(r'</?(?:p|li|ul|ol|h\d|tr|td|th|table|pre|blockquote|div)\b')
# Edits this few words apart in one block are one change to step to.
MERGE_WORDS = 3
# Unchanged words on each side that go into a change's key, so an accepted change comes back when
# the text right around it is edited, and not when the doc changes elsewhere.
CONTEXT = 4
# Word similarity of an old and a new block: at REWRITE or above the block is word-diffed; below it
# the block shows as rewritten, its old text folded above the new; below PAIR the two are not matched
# and show as one removed block and one added.
REWRITE = 0.5
PAIR = 0.3
SHORT = 6
# Removed or rewritten text longer than this many words starts folded; shorter, it shows open.
FOLD = 200
TAG = re.compile(r'<(/?)([a-zA-Z][\w-]*)[^>]*?(/?)>')
VOID = {'area', 'br', 'col', 'hr', 'img', 'input', 'wbr'}
# Elements that sit in a line of text: bare text between blocks, with these in it, is a block of its own.
INLINE = {'a', 'abbr', 'b', 'bdi', 'bdo', 'br', 'cite', 'code', 'data', 'del', 'dfn', 'em', 'i', 'img', 'ins', 'kbd',
          'mark', 'q', 's', 'samp', 'small', 'span', 'strong', 'sub', 'sup', 'time', 'u', 'var', 'wbr'}
COMMENT = re.compile(r'<!--.*?-->', re.S)
# A ReSpec algorithm's wrapper, which the diff sees through: its steps are items of its list.
ALGORITHM = re.compile(r'<div\s(?:[^>]*?\s)?class="(?:[^"]*\s)?algorithm[\s"]')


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


def render(markdown):
    r = subprocess.run(['pandoc', '-f', 'gfm', '-t', 'html'], input=markdown, capture_output=True)
    if r.returncode:
        sys.exit(f'pandoc: {r.stderr.decode().strip()}')
    return r.stdout.decode()


def inline_images(page, repo, rel_dir, base, from_tree):
    """Embed relative images as data URIs: the page is served from outside the repo."""
    def repl(m):
        src = m.group(2)
        if re.match(r'[a-z]+:|/|#', src):
            return m.group(0)
        path = os.path.normpath(os.path.join(rel_dir, src))
        data = None
        if from_tree and (repo / path).is_file():
            data = (repo / path).read_bytes()
        else:
            r = git(repo, 'show', f'{base}:{path}', check=False)
            data = r.stdout if r.returncode == 0 else None
        if data is None:
            return m.group(0)
        mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
        return f'{m.group(1)}data:{mime};base64,{base64.b64encode(data).decode()}{m.group(3)}'
    return re.sub(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', repl, page)


def is_tag(t):
    return t.startswith('<')


def words(tokens):
    return [t.strip() for t in tokens if not is_tag(t) and t.strip()]


def nesting(page):
    """What a piece of a block does to its nesting: its block tags, less each open tag its close tag
    follows and each close tag an open tag of the same name follows (an item split in two)."""
    out = []
    for m in TAG.finditer(page):
        if not BLOCK.match(m.group(0)):
            continue
        t = (m.group(1), m.group(2).lower())
        if out and out[-1][1] == t[1] and out[-1][0] != t[0]:
            out.pop()
        else:
            out.append(t)
    return out


def diff(old, new, gid):
    a, b = TOKEN.findall(old), TOKEN.findall(new)
    key = lambda t: t if is_tag(t) else t.strip()
    sm = difflib.SequenceMatcher(None, [key(t) for t in a], [key(t) for t in b], autojunk=False)
    out, n, split = [], 0, True
    # Changes with text to show; one that only changes a tag, a link target say, renders as nothing.
    shown = set()
    # Per change: CONTEXT words before it, what it removes and adds, the unchanged words inside it,
    # and CONTEXT words after it. Hashed, that is the key an accept is stored under.
    sig, last = {}, []
    # (group number, old text, new text) per opcode, 0 for unchanged text: what applying one change needs.
    parts = []

    def wrap(tokens, tag, keep_tags):
        run = []

        def flush():
            if ''.join(run).strip():
                out.append(f'<{tag} class="chg" data-g="{gid}-{n}">{"".join(run)}</{tag}>')
                shown.add(n)
            else:
                out.extend(run)
            run.clear()
        for t in tokens:
            if is_tag(t):
                flush()
                if keep_tags:
                    out.append(t)
            else:
                run.append(t)
        flush()

    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            seg = b[j1:j2]
            text = words(seg)
            count = sum(1 for t in seg if not is_tag(t) and re.match(r'\w', t))
            split = split or count > MERGE_WORDS or any(BLOCK.match(t) for t in seg)
            if n:
                sig[n] += ['|', *text[:CONTEXT]] if split else ['=', *text]
            last = text
            out.extend(seg)
            parts.append((0, ''.join(a[i1:i2]), ''.join(seg)))
            continue
        if split:
            n, split = n + 1, False
            sig[n] = [*last[-CONTEXT:], '|']
        sig[n] += ['-', *words(a[i1:i2]), '+', *words(b[j1:j2])]
        parts.append((n, ''.join(a[i1:i2]), ''.join(b[j1:j2])))
        if i2 > i1:
            wrap(a[i1:i2], 'del', False)
        if j2 > j1:
            wrap(b[j1:j2], 'ins', True)
    # A change that opens block tags a later one closes (list items folded into a paragraph, say) is one
    # change with it: accepted alone, either would leave the accepted copy's tags unbalanced.
    olds, news, head, merged = {}, {}, None, {}
    for g, x, y in parts:
        if g:
            olds[g], news[g] = olds.get(g, '') + x, news.get(g, '') + y
    acc = ['', '']
    for g in sorted(sig):
        head = head or g
        merged[g] = head
        acc = [acc[0] + olds[g], acc[1] + news[g]]
        if nesting(acc[0]) == nesting(acc[1]):
            head, acc = None, ['', '']
    sigs = {}
    for g in sorted(sig):
        sigs.setdefault(merged[g], []).extend(sig[g])
    keys = {g: hashlib.sha1(' '.join(sigs[merged[g]]).encode()).hexdigest()[:12] for g in sig}
    page = re.sub(rf'data-g="{gid}-(\d+)"',
                  lambda m: f'data-g="{gid}-{merged[int(m.group(1))]}" data-k="{keys[int(m.group(1))]}"',
                  ''.join(out))
    return page, len({merged[g] for g in shown}), [(keys.get(g), x, y) for g, x, y in parts]


class ListTag(str):
    """The opening tag of the list a block is an item of, with the item's number in that list (n), so a
    list that reopens after a change boxed on its own goes on counting from there."""
    def __new__(cls, tag, n):
        self = super().__new__(cls, tag)
        self.n = n
        return self


def split_blocks(page):
    """pandoc HTML as its top-level blocks, each list item a block of its own, and so is bare text between
    blocks, with its inline elements: [(list tag or '', html)]. A ReSpec algorithm (ALGORITHM) is seen through
    and left out, as the render leaves out sections: its steps are items of a list, and text that opens it
    outside a paragraph is bare text. So the pages apply() puts back together have no such wrappers."""
    out, depth, start, lst, n, bare, gap, algorithms = [], 0, None, '', 1, None, 0, 0

    def end_bare(at):
        nonlocal bare
        if bare is not None and COMMENT.sub('', page[bare:at]).strip():
            out.append(('', page[bare:at]))
        bare = None
    for m in TAG.finditer(page):
        closing, name = m.group(1), m.group(2).lower()
        top = 1 if lst else 0
        # Between top-level blocks, text or an inline element starts bare text, and anything else ends it.
        loose = depth == 0 and start is None and not lst
        inline = name in INLINE and not closing
        if loose and bare is None and (inline or COMMENT.sub('', page[gap:m.start()]).strip()):
            bare = gap
        gap = m.end()
        if loose and not inline:
            end_bare(m.start())
            if closing and name == 'div' and algorithms:
                algorithms -= 1
                continue
            if ALGORITHM.match(m.group(0)):
                algorithms += 1
                continue
        if name in VOID or m.group(3):
            if depth == top and start is None and bare is None:
                out.append((lst, m.group(0)))
            continue
        if not closing:
            if depth == 0 and not lst and name in ('ul', 'ol'):
                lst = m.group(0)
                first = re.search(r'\sstart="?(-?\d+)', lst)
                n = int(first.group(1)) if first else 1
            elif depth == top and start is None and bare is None:
                start = m.start()
            depth += 1
            continue
        depth -= 1
        if depth == top and start is not None:
            out.append((ListTag(lst, n) if lst else lst, page[start:m.end()]))
            n += name == 'li'
            start = None
        elif depth == 0 and lst:
            lst = ''
    if depth == 0 and start is None and not lst and bare is None and COMMENT.sub('', page[gap:]).strip():
        bare = gap
    end_bare(len(page))
    return out


def text(block):
    return ' '.join(words(TOKEN.findall(block))) if block else ''


def plain_words(block):
    """A block's words, lowercased, punctuation left out."""
    return [w.lower() for w in text(block).split() if re.match(r'\w', w)]


def similarity(a, b):
    """Share of words two blocks have in common, punctuation left out. A block of a few words, a
    heading say, has to keep most of them to count as similar at all."""
    return likeness(plain_words(a), plain_words(b))


def likeness(wa, wb):
    """similarity() of two blocks' plain_words(); 0 for any share at or below PAIR."""
    if wa == wb:
        return 1.0 if wa else 0
    sm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
    # The quick bounds first: most blocks of a long replaced run are nothing alike.
    if sm.real_quick_ratio() <= PAIR or sm.quick_ratio() <= PAIR:
        return 0
    r = sm.ratio()
    return r if r > PAIR and (min(len(wa), len(wb)) >= SHORT or r >= REWRITE) else 0


def pair(olds, news):
    """Match the blocks of a replaced run, keeping their order: [(old index or None, new index or None)].
    Of all the ways to, the one whose matches are the most alike in all, each counting by how far it is
    above PAIR: so a block keeps its own match rather than give it up for a weak one further on, and an
    item inserted in a list leaves the items after it matched with themselves. Between two matches, the
    removed blocks come before the added ones, as the old text came first."""
    wo, wn, n, m = [plain_words(b) for b in olds], [plain_words(b) for b in news], len(olds), len(news)
    # most[i][j]: the most that olds[i:] and news[j:] match for.
    gain, most = {}, [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            r = likeness(wo[i], wn[j])
            if r:
                gain[i, j] = r - PAIR
            most[i][j] = max(most[i + 1][j], most[i][j + 1], most[i + 1][j + 1] + gain[i, j] if r else 0)
    out, gone, added, i, j = [], [], [], 0, 0
    while i < n and j < m:
        if (i, j) in gain and most[i][j] == most[i + 1][j + 1] + gain[i, j]:
            out += gone + added + [(i, j)]
            gone, added, i, j = [], [], i + 1, j + 1
        elif most[i][j] == most[i + 1][j]:
            gone.append((i, None))
            i += 1
        else:
            added.append((None, j))
            j += 1
    return out + gone + [(k, None) for k in range(i, n)] + added + [(None, k) for k in range(j, m)]


def box_of(kinds):
    """The box of whole_blocks() each block of a run goes in, by the blocks' kinds ('del', 'add' or 'rw'):
    consecutive removed blocks share one, and so do consecutive added ones."""
    out, n = [], -1
    for i, kind in enumerate(kinds):
        n += not (i and kind in ('del', 'add') and kinds[i - 1] == kind)
        out.append(n)
    return out


def whole_blocks(run, gid):
    """A run of added, removed or rewritten blocks [(list tag, kind, old, new)] as one change under one
    key. Old text sits under a one-line summary, open when it is short. Consecutive removed blocks share
    one box, and so do consecutive added ones, paragraphs and list items alike."""
    key = hashlib.sha1('|'.join(f'{k}|{text(o)}|{text(w)}' for _, k, o, w in run).encode()).hexdigest()[:12]
    inner = lambda b: re.sub(r'^<li\b[^>]*>|</li>$', '', b)
    merged = []
    for (lst, kind, old, new), box in zip(run, box_of([kind for _, kind, _, _ in run])):
        if box < len(merged):
            merged[-1][2 if kind == 'del' else 3].append((lst, old or new))
        else:
            merged.append((lst, kind, [(lst, old)] if old else [], [(lst, new)] if new else []))
    out = []
    for lst, kind, olds, news in merged:
        # Several blocks go in one box outside any list, so one bar marks them all; so does an item removed
        # from an ordered list, where it would take a number from the items after it.
        lst = '' if len(olds) > 1 or len(news) > 1 or kind == 'del' and lst.startswith('<ol') else lst
        body = lambda bs: inner(bs[0][1]) if lst else wrap_lists(bs)
        was = ''
        if olds:
            lsts = {l for l, _ in olds}
            head = ' '.join(html.unescape(re.sub(r'<[^>]+>', lambda m: ' ' if BLOCK.match(m.group(0)) else '', olds[0][1])).split())
            head = head if len(head) <= 80 else head[:80].rsplit(' ', 1)[0] + '…'
            label = ('was' if kind == 'rw' else 'removed' if len(olds) == 1
                     else f'removed {len(olds)} {"paragraphs" if lsts == {""} else "items" if "" not in lsts else "blocks"}')
            short = len(' '.join(text(o) for _, o in olds).split()) <= FOLD
            was = (f'<details class="was"{" open" if short else ""}><summary>{label}: {html.escape(head)}</summary>'
                   f'<div class="old">{body(olds)}</div></details>')
        now = f'<div class="now">{body(news)}</div>' if news else ''
        tag = 'li' if lst else 'div'
        out.append((lst, f'<{tag} class="chg blk" data-kind="{kind}" data-g="{gid}" data-k="{key}">{was}{now}</{tag}>'))
    return out, key


# A build diffs each doc's texts again, and an accept the same ones: the latest answers are kept. Their
# callers only read them.
@functools.lru_cache(maxsize=32)
def block_diff(old, new, gid):
    """Diff block by block (paragraph, heading, list item, table...): unchanged blocks plain, added,
    removed and rewritten ones marked whole, and only a lightly edited one word by word. Also returns
    the pieces apply() takes: per block, its list tag on each side and [(change key or None, old, new)]."""
    a, b = split_blocks(old), split_blocks(new)
    # Comments left out: a render of ReSpec's writes a random number in one all over the page, and a block
    # without words (an svg, say) differing only there would show as removed and added.
    norm = lambda h: re.sub(r'\s+', ' ', COMMENT.sub('', h)).strip()
    sm = difflib.SequenceMatcher(None, [norm(h) for _, h in a], [norm(h) for _, h in b], autojunk=False)
    # Bare text (see split_blocks()) shows in a paragraph, where the page finds it as a block.
    para = lambda h, body: body if re.match(r'<(?!(?:%s)\b)\w' % '|'.join(INLINE), h) else f'<p>{body}</p>'
    items, pieces, n = [], [], 0
    run, sides = [], []

    def flush():
        nonlocal n
        if run:
            # A change that adds or removes blocks reads as one rewrite: all its old text, then all its new
            # text. Only a change of one-to-one rewrites keeps each old block above its new one.
            if any(k != 'rw' for _, k, _, _ in run):
                both = list(zip(run, sides))
                run[:] = ([(s[0], 'del', r[2], None) for r, s in both if r[2]] +
                          [(s[1], 'add', None, r[3]) for r, s in both if r[3]])
                sides[:] = ([(s[0], '', s[2], '') for r, s in both if r[2]] +
                            [('', s[1], '', s[3]) for r, s in both if r[3]])
            out, key = whole_blocks(run, f'{gid}-b{len(items)}')
            items.extend(out)
            pieces.extend((lo, lw, [(key, o, w)]) for lo, lw, o, w in sides)
            n += 1
            run.clear()
            sides.clear()

    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == 'equal':
            items += [(lst, para(h, h)) for lst, h in b[j1:j2]]
            pieces += [(x[0], y[0], [(None, x[1], y[1])]) for x, y in zip(a[i1:i2], b[j1:j2])]
            continue
        for i, j in pair([h for _, h in a[i1:i2]], [h for _, h in b[j1:j2]]):
            o = a[i1 + i] if i is not None else None
            w = b[j1 + j] if j is not None else None
            lst = (w or o)[0]
            if o and w and similarity(o[1], w[1]) >= REWRITE:
                flush()
                body, k, parts = diff(o[1], w[1], f'{gid}-b{len(items)}')
                items.append((lst, para(w[1], body)))
                pieces.append((o[0], w[0], parts))
                n += k
            else:
                # A new section starts a new change.
                if run and w and re.match(r'<h\d', w[1]):
                    flush()
                run.append((lst, 'rw' if o and w else 'add' if w else 'del', o and o[1], w and w[1]))
                sides.append((o[0] if o else '', w[0] if w else '', o[1] if o else '', w[1] if w else ''))
        flush()
    return wrap_lists(items), n, pieces


def wrap_lists(items, shown=True):
    """Blocks [(list tag or '', html)] back into one page: consecutive items of one list go back into it.
    Shown (on the page, not compared), an ordered list opened again around a change starts at its first
    item's number, and a line parts two blocks, so that text read across them has a space between."""
    out, open_ = [], ''
    for lst, h in items:
        if not h:
            continue
        if lst != open_:
            out += [f'</{open_[1:3]}>'] if open_ else []
            out += [numbered(lst) if shown else lst] if lst else []
            open_ = lst
        out.append(h)
    out += [f'</{open_[1:3]}>'] if open_ else []
    return ('\n' if shown else '').join(out)


def numbered(lst):
    """An ordered list's opening tag, starting at the number of the item it carries (ListTag)."""
    if not lst.startswith('<ol') or not hasattr(lst, 'n'):
        return lst
    tag = re.sub(r'\sstart="?-?\d+"?', '', lst)
    return tag if lst.n == 1 else f'<ol start="{lst.n}"{tag[3:]}'


def apply(pieces, side, flip):
    """The page that block_diff() compared, with every change from `side` ('old' or 'new') except the
    changes whose keys are in `flip`, which come from the other side."""
    new = lambda k: (side == 'new') != (k in flip)
    items = []
    for lst_old, lst_new, parts in pieces:
        text = []
        for i, (k, o, w) in enumerate(parts):
            t = w if new(k) else o
            # Unchanged text before a change ends in the spacing of whichever side that change takes:
            # "End " before an inserted word, "End" before a deleted one.
            if k is None and i + 1 < len(parts):
                src = w if new(parts[i + 1][0]) else o
                t = t.rstrip() + src[len(src.rstrip()):]
            text.append(t)
        keyed = [k for k, _, _ in parts if k]
        items.append((lst_new if new(keyed[0] if keyed else None) else lst_old, ''.join(text)))
    return wrap_lists(items, shown=False)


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

STYLE = '''
:root{--bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;--ins:#dafbe1;--insb:#1a7f37;--del:#ffebe9;--delb:#cf222e;--rw:#bf8700;--code:#f6f8fa;--link:#0969da;--btn:#f6f8fa;--btnh:#eff2f5;--new:#0969da}
@media (prefers-color-scheme: dark){:root{--bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--line:#3d444d;--ins:#033a16;--insb:#3fb950;--del:#4b1113;--delb:#f85149;--rw:#d29922;--code:#161b22;--link:#4493f8;--btn:#212830;--btnh:#262c36;--new:#4493f8}}
body{background:var(--bg);color:var(--fg);font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0}
main{max-width:920px;margin:0 auto;padding:16px 16px 40vh;overflow-wrap:anywhere}
header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 16px;z-index:1;display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:14px}
.what a,.files a{color:var(--fg);font-weight:600} .n{color:var(--muted)}
.flow{flex:1 0 100%;display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.flow .node{font-weight:600} .flow .ln{display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border:1px solid var(--line);border-radius:999px;color:var(--muted);text-decoration:none}
.flow .ln b{color:var(--fg);font-weight:600} .flow .ln i{font-style:normal} .flow .ln:hover{border-color:var(--muted)}
.flow .ln.on{background:var(--fg);border-color:var(--fg);color:var(--bg)} .flow .ln.on b{color:var(--bg)}
.what{display:flex;align-items:baseline;gap:10px;padding:10px 16px 0;font-size:13px;white-space:nowrap} .what b{flex:none;font-size:15px}
.what .n{min-width:0;overflow:hidden;text-overflow:ellipsis} .files{padding:2px 16px 8px;font-size:14px} .files:empty{display:none}
.tl{position:relative;height:86px;margin:10px 16px 0;font-size:12px;line-height:16px} .tll{position:absolute;left:6px;right:6px;top:5px;height:2px;background:var(--line)}
.tlp{position:absolute;top:0;display:flex;flex-direction:column;align-items:flex-start;height:auto;padding:0;border:0;background:none;color:var(--fg);font:inherit;white-space:nowrap;cursor:default}
.tlp:not(:disabled):hover{background:none} .tlp[data-go]{cursor:pointer} .tlp[data-go]:hover b{text-decoration:underline}
.tlp i{width:12px;height:12px;margin-bottom:3px;border-radius:50%;background:var(--muted);box-shadow:0 0 0 3px var(--bg)} .tlp b{font:600 12px ui-monospace,Menlo,monospace}
.tl-base{left:0} .tl-head{right:0;align-items:flex-end} .tl-head i{background:var(--fg)} .tl-last{left:50%;transform:translateX(-50%);align-items:center} .tl-last i{background:var(--new)}
.tlb{position:absolute;left:6px;right:6px;height:7px;border:1.5px solid var(--line);border-top:0;border-radius:0 0 4px 4px}
.tlb span{position:absolute;left:50%;top:0;transform:translateX(-50%);padding:0 6px;background:var(--bg);color:var(--muted);white-space:nowrap}
.tlb span[data-go]{cursor:pointer} .tlb span[data-go]:hover{text-decoration:underline}
.tl-all{top:50px} .tl:has(.tl-mid) .tl-all span{left:25%} .tl-new{top:68px;border-color:color-mix(in srgb,var(--new) 55%,var(--bg))} .tl-new span{color:var(--new)} .tl-mid{left:50%}
button:disabled{opacity:.4;cursor:default}
button{font:inherit;padding:4px 10px;border:1px solid var(--line);background:var(--btn);color:var(--fg);border-radius:6px;cursor:pointer;transition:background-color .1s;-webkit-user-select:none;user-select:none}
button:not(:disabled):hover{background:var(--btnh)} button:focus-visible{outline:2px solid var(--link);outline-offset:-2px}
.file{margin:48px 0 8px;padding:6px 10px;background:var(--code);border:1px solid var(--line);border-radius:6px;font:600 14px ui-monospace,Menlo,monospace;display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
.fbar{margin-left:auto;display:flex;flex-wrap:wrap;gap:6px}
.state{color:var(--muted);font-weight:400}
.accf,.cpath{font:12px -apple-system,BlinkMacSystemFont,sans-serif;padding:1px 8px}
.cpy{position:relative;display:inline-flex} .cpy .cpath::after{content:"›";margin-left:5px;color:var(--muted)} .cpy.open .cpath{background:var(--btnh);border-radius:6px 0 0 6px} .cpy.open .cpath::after{content:"‹"}
.cpo{position:absolute;left:100%;top:0;bottom:0;margin-left:-1px;z-index:1;display:flex;overflow:hidden;background:var(--btn);border:1px solid var(--line);border-radius:0 6px 6px 0}
.cpo[hidden]{display:none} .cpo button{display:flex;align-items:center;height:100%;padding:0 7px;border:0;border-radius:0;background:none;color:var(--muted)} .cpo button+button{border-left:1px solid var(--line)}
.cpo button:hover,.cpo button:focus-visible{background:var(--btnh);color:var(--fg)} .cpo button.ok{color:var(--insb)} .cpo svg{width:14px;height:14px}
.cpt{position:absolute;left:0;top:calc(100% + 5px);z-index:1;box-sizing:border-box;max-width:min(640px,100vw - 16px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:1px 8px;background:var(--bg);border:1px solid var(--line);border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,.12);font:12px -apple-system,BlinkMacSystemFont,sans-serif;color:var(--muted)}
.cpt b{color:var(--fg);font-weight:600}
ins{background:var(--ins);text-decoration:none;box-shadow:inset 0 -2px var(--insb)}
del{background:var(--del);color:var(--delb);text-decoration:line-through}
.chg{cursor:pointer}
.blk{border-left:3px solid var(--line);padding-left:10px;margin-left:-13px} li.blk{margin-left:0;padding-left:6px}
.blk[data-kind=add]{border-color:var(--insb)} .blk[data-kind=del]{border-color:var(--delb)} .blk[data-kind=rw]{border-color:var(--rw)}
.blk[data-kind=del] .was .old{border-left:0;padding-left:0}
.blk.fresh{border-left-color:var(--new)} .fresh-b{box-shadow:-10px 0 0 var(--bg),-13px 0 0 var(--new)} li.fresh-b,td.fresh-b,th.fresh-b{box-shadow:inset 3px 0 var(--new);padding-left:9px}
#fresh::before{content:'';display:inline-block;width:8px;height:8px;margin-right:6px;border-radius:50%;background:var(--new)}
.pick{position:relative;display:inline-flex} .pick button::after{content:'▾';margin-left:5px;color:var(--muted)} .pick button[aria-expanded=true]{background:var(--btnh)}
.lpm{position:absolute;top:calc(100% + 4px);left:0;z-index:5;box-sizing:border-box;width:min(460px,calc(100vw - 16px));max-height:min(60vh,420px);overflow:auto;padding:4px 0;background:var(--bg);border:1px solid var(--line);border-radius:8px;box-shadow:0 4px 16px rgba(0,0,0,.14);font-size:13px;line-height:1.4;font-weight:400;text-align:left}
.lph{padding:6px 12px 8px;margin-bottom:4px;border-bottom:1px solid var(--line);color:var(--muted);font-size:12px}
.lpo{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:1px 8px;align-items:baseline;padding:6px 12px;cursor:pointer;outline:0}
.lpo:hover,.lpo:focus{background:var(--code)} .lpo:focus-visible{box-shadow:inset 2px 0 var(--link)} .lpk{color:var(--new);font-weight:600}
.lpt{display:flex;align-items:baseline;gap:6px;min-width:0} .lpt code{flex:none;padding:0;background:none;font-size:12px;color:var(--muted)}
.lps{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap} .lpo[aria-selected=true] .lps{font-weight:600}
.lpg{display:inline-block;margin-left:6px;padding:0 6px;border:1px solid var(--line);border-radius:999px;color:var(--muted);font-size:11px;line-height:16px;white-space:nowrap}
.lpg-on{border-color:color-mix(in srgb,var(--new) 50%,var(--bg));color:var(--new)}
.lpd{font:12px ui-monospace,Menlo,monospace;white-space:nowrap;text-align:right;color:var(--muted)} .lpa{color:var(--insb)} .lpr{color:var(--delb)} .lpw{grid-column:2/4;font-size:12px}
#newp .pick button{margin-left:-1px;border-radius:0 6px 6px 0} #newp .pick:first-child button{margin-left:0;border-radius:6px}
#fresh[aria-pressed=true]{background:color-mix(in srgb,var(--new) 14%,var(--bg));border-color:var(--new);color:var(--new)}
#since{position:absolute;z-index:3;overflow:auto;overscroll-behavior:contain;box-sizing:border-box;background:var(--bg);border:1px solid var(--line);border-left:3px solid var(--new);border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,.12);font-size:15px}
#since[hidden]{display:none} #since .sch{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:8px;padding:6px 12px;background:var(--bg);border-bottom:1px solid var(--line);font-size:12px;color:var(--muted)}
#since .sch button{margin-left:auto;padding:0 8px;font-size:13px} #since .scb{padding:2px 12px 8px 16px} #since .chg{cursor:default}
.was summary{color:var(--muted);font-size:13px;cursor:pointer} .was summary~*{margin-top:4px}
.was .old{color:var(--muted);border-left:2px solid var(--delb);padding-left:8px} .old>:first-child,.now>:first-child{margin-top:0}
code{background:var(--code);padding:1px 4px;border-radius:4px;font-size:90%}
pre{background:var(--code);padding:12px;overflow-x:auto}
img{max-width:100%}
table{border-collapse:collapse;display:block;overflow-x:auto;font-size:14px} td,th{border:1px solid var(--line);padding:4px 8px;vertical-align:top}
a{color:var(--link)} .cur{outline:2px solid #bf8700;outline-offset:2px}
.ddhit{outline:2px solid var(--link);outline-offset:3px;border-radius:2px} #ddback{position:fixed;left:16px;bottom:16px;z-index:3;box-shadow:0 1px 4px rgba(0,0,0,.15)} #ddback[hidden]{display:none}
body:not(.show-diff) .v-diff,body:not(.show-old) .v-old,body:not(.show-new) .v-new,body:not(.show-since) .v-since{display:none}
.show-old .step,.show-new .step,.show-since :is(#filt,#fresh){display:none} body:not(.show-diff) .accf{display:none}
.show-since #newp .pick button{margin-left:0;border-radius:6px}
.seg,.pair{display:inline-flex;max-width:100%} .seg button,.pair button{border-radius:0;margin-left:-1px;white-space:nowrap}
.seg button:first-child,.pair button:first-child{border-radius:6px 0 0 6px;margin-left:0} .seg button:last-child,.pair button:last-child{border-radius:0 6px 6px 0}
.seg button[aria-pressed=true]{background:var(--fg);color:var(--bg);border-color:var(--fg)}
#pos{flex:1 1 0;min-width:0;margin:0 6px;font-size:13px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
header button,.panel button{height:28px;padding:0 12px;line-height:26px;font-size:13px;font-weight:500}
.primary{background:var(--ins);color:var(--insb);border-color:color-mix(in srgb,var(--insb) 40%,transparent)} .primary:not(:disabled):hover{background:color-mix(in srgb,var(--ins),var(--insb) 14%)}
header .step:disabled{opacity:1;color:color-mix(in srgb,var(--muted) 60%,var(--bg));background:var(--bg);border-color:var(--line)}
[data-key]::after{content:attr(data-key);display:inline-block;margin-left:7px;padding:0 4px;min-width:7px;border:1px solid color-mix(in srgb,currentColor 25%,transparent);border-radius:4px;font:11px/15px ui-monospace,SFMono-Regular,Menlo,monospace;color:color-mix(in srgb,currentColor 70%,transparent);text-align:center;vertical-align:1px}
.seg[data-key]::after{align-self:center;color:var(--muted);border-color:var(--line)}
@media (max-width:640px){[data-key]::after,.lbl{display:none} header button{padding:0 8px}}
.panel{position:fixed;left:0;right:0;bottom:0;background:var(--bg);border-top:1px solid var(--line);box-shadow:0 -2px 8px rgba(0,0,0,.06);padding:12px max(16px,calc(50% - 444px));z-index:4;font-size:14px;display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:8px}
.panel[hidden]{display:none} #cmx{flex:1 0 100%;white-space:pre-wrap;font:13px ui-monospace,Menlo,monospace} #cmm{flex:1 0 100%;box-sizing:border-box;font:inherit;padding:4px 6px} #pt{flex:1 0 100%;white-space:pre-wrap;max-height:40vh;overflow:auto;font:13px ui-monospace,Menlo,monospace} .panel>blockquote,.panel>textarea,.panel>#rx{flex:1 0 100%;box-sizing:border-box} #rx{font-size:12px} .panel .hint{margin-right:auto;font-size:12px}
#pop{position:absolute;z-index:3;display:flex;background:var(--bg);border:1px solid var(--line);border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,.12);overflow:hidden}
#pop[hidden]{display:none} #pop button,#pop a{border:0;border-radius:0;background:none;color:var(--muted);padding:2px 9px;font-size:14px;line-height:1.5;text-decoration:none}
#pop button:hover,#pop a:hover{background:var(--code);color:var(--fg)} #pop button+button,#pop button+a{border-left:1px solid var(--line)}
.panel blockquote{margin:0;padding:2px 10px;border-left:3px solid var(--line);color:var(--muted);font-size:13px;max-height:6em;overflow:auto;white-space:pre-wrap}
.panel textarea{display:block;width:100%;box-sizing:border-box;min-height:4.5em;margin:0;font:inherit;line-height:1.5;resize:vertical;background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:6px 10px}
.panel textarea:focus{outline:none;border-color:var(--link);box-shadow:0 0 0 3px color-mix(in srgb,var(--link) 20%,transparent)}
'''

SCRIPT = '''
const $=id=>document.getElementById(id),body=document.body,repo=body.dataset.repo,W=JSON.parse($('words').textContent);
// A sessionStorage or localStorage key of this review's: every review's page shares the server's origin.
const sk=k=>k+'@'+location.pathname.replace(/[^/]*$/,'');
// The words for accepting change x (null: none current); a plugin may set its own, per change.
let wordsOf=x=>W;
// Runs before changes xs are accepted (accepting) or taken back, one or a whole file's; a plugin may set
// its own, to act on what is on them.
let onAccept=async(xs,accepting)=>{};
// Runs once changes of a file are shown accepted, or taken back, in place (restate()): a plugin redraws what
// it drew of them.
let onRestate=file=>{};
const pos=$('pos'),next=$('next'),prev=$('prev'),acc=$('acc'),rev=$('rev'),rp=$('rp'),rq=$('rq'),rt=$('rt'),pop=$('pop'),pa=$('pa'),pr=$('pr');
// The status line is one line, cut short where narrow: its title holds it whole.
new MutationObserver(()=>pos.title=pos.textContent).observe(pos,{childList:true,characterData:true,subtree:true});
// The changes of base to head, each reviewed (accepted, x.done: class done) or still to review (see states()).
const groups=[],byG=new Map(),dones=new Map([...document.querySelectorAll('script.done')].map(j=>[j.closest('section'),new Set(JSON.parse(j.textContent))]));
for(const e of document.querySelectorAll('.v-diff .chg')){let x=byG.get(e.dataset.g);if(!x){const s=e.closest('section');
x={k:e.dataset.k,file:s.dataset.file,sec:s,view:'diff',done:!!dones.get(s)?.has(e.dataset.k),els:[]};byG.set(e.dataset.g,x);groups.push(x);}
x.els.push(e);if(x.done)e.classList.add('done');}
// The changes of the version last reviewed to the head, in the Since view: n and p step through them all,
// with no filter (each is new).
const sinceGroups=[];{const byS=new Map();for(const e of document.querySelectorAll('.v-since .chg')){let x=byS.get(e.dataset.g);
if(!x){const s=e.closest('section');x={k:e.dataset.k,file:s.dataset.file,sec:s,view:'since',els:[]};byS.set(e.dataset.g,x);sinceGroups.push(x);}x.els.push(e);}}
// What changed since the last review (see news()): per doc, the changes it touched, each with the changes
// of last review to now in it (x.since). Each is new: a blue edge on it, or on the block it is in; of a change
// in several boxes, on the boxes those touched (on).
const rounds=new Map([...document.querySelectorAll('script.round')].map(j=>[j.closest('section'),JSON.parse(j.textContent)]));
const blocks='p,li,dt,dd,td,th,h1,h2,h3,h4,h5,h6,pre,blockquote,figcaption';
for(const x of groups){const r=rounds.get(x.sec),on=r?.boxes?.[x.k];x.since=r?.fresh[x.k]||null;
if(x.since)x.els.forEach((e,i)=>{if(on&&!on.includes(i))return;e.classList.add('fresh');if(!e.classList.contains('blk'))e.closest(blocks)?.classList.add('fresh-b');});}
// A change of the Since view lies in changes of base to head (x.diffs, those whose x.since names it): accepting
// it accepts them, whole, and it reads as reviewed while they all are.
for(const x of sinceGroups){x.diffs=groups.filter(y=>y.sec===x.sec&&y.since?.includes(x.k));
x.done=x.diffs.length>0&&x.diffs.every(y=>y.done);if(x.done)x.els.forEach(e=>e.classList.add('done'));}
// The filter: which changes n and p step through and the status counts, all of them, the ones to review or
// the reviewed ones; ● new (onlyNew), pressed, narrows it to the ones in it new since the last review. It
// hides nothing (the body's class only-new says it is pressed, for styles). ● new counts the ones in the
// filter on; each filter's title says how many of its own are new. Beside it, the picker of the version last
// reviewed (see last_picker()): a pick posts it, and the page reloads into the rebuild.
const fb=$('fresh'),pk=$('lastp'),fresh=groups.some(x=>x.since),lasts=[...new Set([...rounds.values()].map(r=>r.last))],
since=pk?.dataset.last||(lasts.length===1?lasts[0]:'last review');
const fbs=[...document.querySelectorAll('#filt button')],inF={all:x=>true,todo:x=>!x.done,done:x=>x.done},
named={all:'changes',todo:'to review',done:W.accepted},count=(f,n)=>groups.filter(x=>inF[f](x)&&(!n||x.since)).length;
if(fresh)fb.onclick=()=>filter(filt,!onlyNew);
else if(pk?.dataset.last)Object.assign(fb,{textContent:'0 new',disabled:true,title:'Nothing changed since '+since});else fb.remove();
// The picker's list: each version with its subject, author, date and the lines the docs change from it to
// the head; ↑ ↓ (Home, End) move, ↵ picks, esc or a click elsewhere closes.
if(pk){const{versions,last,head}=JSON.parse(pk.dataset.versions),tb=pk.querySelector('button'),was=versions.find(v=>v.id===last),
ce=(t,c,x)=>Object.assign(document.createElement(t),{className:c},x),
when=d=>{const t=new Date(d);return isNaN(t)?'':t.toLocaleString(undefined,{month:'short',day:'numeric',
...(t.getFullYear()===new Date().getFullYear()?{hour:'2-digit',minute:'2-digit'}:{year:'numeric'})});},
tags={base:'base · all new',head:'head · nothing new',gone:'no longer in this diff'};
tb.title=was?'New marks: what changed from '+was.short+(was.date?' ('+when(was.date)+')':'')+' to the head, '+head+'. Click to pick another version':
'Pick the version you last reviewed: what changed from it to the head shows as new';
let menu=null;
const close=back=>{if(!menu)return;menu.remove();menu=null;tb.setAttribute('aria-expanded','false');if(back)tb.focus();};
const pick=async v=>{close();if(v.id===last)return;tb.textContent='since '+v.short+'…';tb.disabled=true;
try{await post('reviewed-at',{rev:v.id});location.reload();}catch(e){tb.disabled=false;tb.textContent=was?'since '+was.short:'new since…';pos.textContent='not saved: '+e.message;}};
const openMenu=()=>{menu=ce('div','lpm ui');menu.setAttribute('role','listbox');menu.setAttribute('aria-label','Version last reviewed');
menu.append(ce('div','lph',{textContent:'What changed after the version you pick, up to the head ('+head+'), shows as new. On the right: the lines changed since it.'}));
const rows=versions.map(v=>{const r=ce('div','lpo',{tabIndex:-1,title:v.subject}),on=v.id===last,top=ce('div','lpt'),st=ce('div','lpd');
r.setAttribute('role','option');r.setAttribute('aria-selected',on);
top.append(ce('code','',{textContent:v.short}),ce('span','lps',{textContent:v.subject||'(not in this clone)'}));
const meta=ce('div','lpw n',{textContent:[v.author,when(v.date)].filter(Boolean).join(' · ')});
for(const g of [v.tag&&tags[v.tag],on&&'last reviewed'].filter(Boolean))meta.append(ce('span','lpg'+(g==='last reviewed'?' lpg-on':''),{textContent:g}));
if(v.lines){const[a,d]=v.lines;if(a||d)st.append(ce('span','lpa',{textContent:'+'+a}),' ',ce('span','lpr',{textContent:'−'+d}));else st.textContent='none';}
r.append(ce('span','lpk',{textContent:on?'✓':''}),top,st,meta);
r.onclick=()=>pick(v);return r;});
menu.append(...rows);
menu.onkeydown=e=>{e.stopPropagation();const i=rows.indexOf(document.activeElement),k=e.key;
if(k==='ArrowDown'||k==='ArrowUp'){e.preventDefault();rows[Math.max(0,Math.min(rows.length-1,i+(k==='ArrowDown'?1:-1)))].focus();}
else if(k==='Home'||k==='End'){e.preventDefault();rows[k==='Home'?0:rows.length-1].focus();}
else if(k==='Enter'||k===' '){e.preventDefault();if(i>=0)pick(versions[i]);}
else if(k==='Escape'){e.preventDefault();close(true);}else if(k==='Tab')close();};
pk.append(menu);tb.setAttribute('aria-expanded','true');
const b=pk.getBoundingClientRect();menu.style.left=Math.max(8,Math.min(b.left,innerWidth-8-menu.offsetWidth))-b.left+'px';
(rows.find(r=>r.getAttribute('aria-selected')==='true')||rows[rows.length-1]).focus();};
tb.onclick=()=>menu?close():openMenu();
tb.addEventListener('keydown',e=>{if(e.key==='ArrowDown'&&!menu){e.preventDefault();e.stopPropagation();openMenu();}});
document.addEventListener('mousedown',e=>{if(menu&&!pk.contains(e.target))close();},true);}
// The versions compared (see timeline()): the views' and the points' dates, the page's counts under the
// line, and each point a way in: the base and the head open their views, the last reviewed the picker.
{const day=d=>{const t=new Date(d);return isNaN(t)?'':t.toLocaleDateString(undefined,{month:'short',day:'numeric',
...(t.getFullYear()===new Date().getFullYear()?{}:{year:'numeric'})});},tl=document.querySelector('.tl'),
view=v=>()=>document.querySelector('#views button[data-v='+v+']').click();
for(const b of document.querySelectorAll('#views button[data-date]'))b.title+=', '+day(b.dataset.date);
if(tl){const n=groups.length,m=groups.filter(x=>x.since).length,go=(cls,f,said)=>{const p=tl.querySelector(cls);if(!p)return;
p.querySelector('.tlw').textContent=p.dataset.date?' · '+day(p.dataset.date):'';if(f){p.dataset.go='';p.onclick=f;p.title+=' · '+said;}};
go('.tl-base',view('old'),'click to see it clean');go('.tl-head',view('new'),'click to see it clean');
go('.tl-last',pk&&(()=>pk.querySelector('button').click()),'click to pick another version');
// Under each span, its view and that view's own count of changes; with no view of its own, how many of the
// Diff's are new.
const ns=n=>n+' change'+(n===1?'':'s'),sv=document.querySelector('#views button[data-v=since]');
$('tl-all').textContent='Diff: '+ns(n);if($('tl-new'))$('tl-new').textContent=sv?sv.textContent+': '+ns(sinceGroups.length):m?m+' new':'nothing new';
// The counts under the line open the views of those diffs: the base's to the head, and the last reviewed's.
for(const[id,v]of[['tl-all','diff'],['tl-new','since']]){const s=$(id),b=document.querySelector('#views button[data-v='+v+']');
if(s&&b)Object.assign(s,{title:b.title+' · click to see it',onclick:view(v)}).dataset.go='';}}}
for(const b of fbs){const f=b.dataset.f,n=count(f),m=fresh&&count(f,true);b.dataset.label=b.textContent;b.append(' '+n);
if(m)b.title=n+' '+named[f]+', '+m+' of them new since '+since;
b.onclick=()=>filter(f);}
let cur=body.dataset.view,c=null,anchor=null,mark=null,req=null,filt='todo',onlyNew=false;
const listed=()=>cur==='since'?sinceGroups:groups,gi=x=>(x.view==='since'?sinceGroups:groups).indexOf(x),
L=()=>cur==='since'?sinceGroups:groups.filter(x=>x.view===cur&&inF[filt](x)&&(!onlyNew||x.since)),said=()=>(onlyNew?'new ':'')+named[filt];
function filter(f,o=onlyNew){filt=f;onlyNew=fresh&&o;body.classList.toggle('only-new',onlyNew);fbs.forEach(b=>b.setAttribute('aria-pressed',b.dataset.f===f));
if(fresh){const n=count(f),m=count(f,true);fb.textContent=m+' new'+(pk?'':' since '+since);fb.setAttribute('aria-pressed',onlyNew);fb.disabled=!m&&!onlyNew;
fb.title=onlyNew?'Stepping through the '+m+' of the '+n+' '+named[f]+' that are new since '+since+'; click for all '+n:'Step through only the '+m+' of the '+n+' '+named[f]+' that are new since '+since;}
status();}
// A change's removed (-) or added (+) text: an inline <del>/<ins>, or a whole block's old/new part.
const part=(e,s)=>e.classList.contains('blk')?e.querySelector(s==='-'?'.old':'.now')?.textContent||'':e.tagName===(s==='-'?'DEL':'INS')?e.textContent:'';
const txt=(x,s)=>x.els.map(e=>part(e,s)).join(' ').replace(/\\s+/g,' ').trim();
function summary(x){const d=txt(x,'-'),i=txt(x,'+');return [d&&'−'+d,i&&'+'+i].filter(Boolean).join(' ').slice(0,300);}
// n and p step from the current change; with none, from the height clicked last (mark, in page
// coordinates) or else the change current last, while on screen; otherwise from the top of the screen.
function step(d){const l=L(),top=document.querySelector('header').getBoundingClientRect().bottom;
const m=c&&c.view===cur?c:mark===null&&anchor&&anchor.view===cur&&inView(anchor)?anchor:null;
if(m)return (d>0?l.find(x=>gi(x)>gi(m)):l.findLast(x=>gi(x)<gi(m)))||null;
const y=mark!==null&&mark-scrollY>top&&mark-scrollY<innerHeight?mark-scrollY:top,r=x=>x.els.find(e=>e.offsetParent)?.getBoundingClientRect();
return (d>0?l.find(x=>r(x)?.bottom>y):l.findLast(x=>r(x)?.top<y))||null;}
// The doc a change is in, where there are several. With nothing current, the filter's counts say it all.
const where=x=>new Set(groups.map(y=>y.file)).size>1?' · '+x.file:'';
// Accept (a) reads by the current change: accept on one to review, unaccept on a reviewed one.
function status(){const l=L(),i=l.indexOf(c);prev.disabled=!step(-1);next.disabled=!step(1);
const w=wordsOf(c),un=!!c?.done;acc.disabled=!accepts(c);acc.textContent=un?w.unaccept:w.accept;acc.classList.toggle('primary',!un);
acc.title=un?w.unaccept_title:w.accept_title;
pos.textContent=cur==='since'?(i>=0?(i+1)+' of ':'')+l.length+' change'+(l.length===1?'':'s')+' since '+since+(c?.done?' · '+W.accepted:'')+(c?where(c):''):
cur!=='diff'?W.select:i>=0?(i+1)+' of '+l.length+' '+said()+where(c):
c?'change '+(gi(c)+1)+' of '+groups.length+' · '+(c.done?W.accepted:'to review')+(c.since?' · new':'')+where(c):'';pos.title=pos.textContent;}
function focus(x,scroll=true){hidePop();if(c)c.els.forEach(e=>e.classList.remove('cur'));c=x;if(x){anchor=x;mark=null;}
if(c){c.els.forEach(e=>e.classList.add('cur'));if(scroll)c.els.find(e=>e.offsetParent)?.scrollIntoView({block:'center',behavior:'smooth'});}status();}
function go(d){const x=step(d);if(x)focus(x);}
async function post(url,data){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
if(!r.ok)throw new Error(url+' '+r.status);return r.json();}
// An accept moves the change into the accepted copy, an unaccept takes it back out, in one request, and the
// page shows it so in place (moveIn()). It stays where it is: the next change in the filter becomes current
// only if it is already in view; otherwise nothing is current and n goes to it.
// In the Since view, it moves the changes of base to head the current one lies in, the ones not yet as it goes.
function accepts(x){return !!x&&x.view===cur&&(cur==='diff'||cur==='since'&&x.diffs.length>0);}
async function accept(){if(!accepts(c))return;const x=c,l=L(),nx=l.find(y=>gi(y)>gi(x))||l.findLast(y=>gi(y)<gi(x))||null,
xs=x.view==='since'?x.diffs.filter(y=>y.done===x.done):[x];
try{await onAccept(xs,!x.done).catch(()=>{});await moveIn(x.done?'unaccept':'accept',x.file,{keys:xs.map(y=>y.k)});}catch(e){pos.textContent='not saved: '+e.message+' (is the docdiff server running?)';return;}
focus(nx&&inView(nx)?nx:null,false);if(!c)anchor=x;}
// Moves changes of a file into the accepted copy, or out of it, and shows the file's changes as they then
// stand, by the keys the server says read as accepted; it rebuilds the page behind, under a build the page
// takes as its own (builds), so it does not load again.
async function moveIn(a,file,data){const r=await post(a,{file,...data});builds.add(r.build);restate(file,r.done);}
function restate(file,done){const ks=new Set(done);
for(const x of groups)if(x.file===file){x.done=ks.has(x.k);x.els.forEach(e=>e.classList.toggle('done',x.done));}
for(const x of sinceGroups)if(x.file===file){x.done=x.diffs.length>0&&x.diffs.every(y=>y.done);x.els.forEach(e=>e.classList.toggle('done',x.done));}
recount();onRestate(file);filter(filt);}
// The counts the build wrote, made again from the changes as they stand: the filter's, each doc's line at
// the top (its first text; plugins add to the rest) and its bar's buttons, and the publish and commit
// buttons' files.
function recount(){for(const b of fbs){const f=b.dataset.f,n=count(f),m=fresh&&count(f,true);b.textContent=b.dataset.label+' '+n;
if(m)b.title=n+' '+named[f]+', '+m+' of them new since '+since;}
const per=new Map();for(const x of groups){const p=per.get(x.file)||[0,0];p[x.done?1:0]++;per.set(x.file,p);}
for(const s of document.querySelectorAll('section[data-file]')){const[t,d]=per.get(s.dataset.file)||[0,0],
t0=document.querySelector('.files a[href="#'+s.id+'"]+.n')?.firstChild;
if(t0?.nodeType===3&&t0.textContent)t0.textContent=t+' to review · '+d+' '+W.accepted;
s.querySelectorAll('.accf').forEach(b=>b.hidden=b.dataset.a==='accept'?!t:!d);}
const pb=$('pub');if(pb){const fs=[...per].filter(([,[,d]])=>d).map(([f,[,d]])=>[f,d]);
Object.assign(pb,{hidden:!fs.length,textContent:'⇪ publish accepted ('+fs.reduce((a,[,d])=>a+d,0)+')',title:'Publish the accepted changes of '+fs.length+' file(s)'});pb.dataset.files=JSON.stringify(fs);}
const cb=$('cmt');if(cb){const fs=[...per].filter(([,[t,d]])=>d&&!t).map(([f])=>f),ws=[...per].filter(([,[t,d]])=>d&&t).map(([f,[t]])=>[f,t]);
Object.assign(cb,{hidden:!fs.length,textContent:'⇪ commit accepted ('+fs.length+')',title:'Commit the '+fs.length+' file(s) whose changes are all accepted, as they read on disk'});
cb.dataset.files=JSON.stringify(fs);cb.dataset.waiting=JSON.stringify(ws);}}
function inView(x){const top=document.querySelector('header').getBoundingClientRect().bottom;
return x.els.some(e=>{const r=e.getBoundingClientRect();return e.offsetParent&&r.bottom>top&&r.top<innerHeight;});}
document.querySelectorAll('.accf').forEach(b=>b.onclick=async()=>{const s=b.closest('section'),a=b.dataset.a==='accept';
try{await onAccept(groups.filter(x=>x.sec===s&&x.done!==a),a).catch(()=>{});await moveIn(b.dataset.a,s.dataset.file,{all:true});}
catch(e){pos.textContent='not saved: '+e.message;}});
// A doc's bar copies the doc (see copy_options()). One option is the button itself. Several open from it
// as a strip of icons beside it, over the bar, so nothing moves (a click or ↵; ← → move, esc or a click
// elsewhere closes), and what the pointed or focused one copies shows under it; a copied one turns ✓ and
// says what went, then the strip closes. An option holds its text, or where to ask for it ({text, html,
// said}), asked as soon as it is pointed at, so the copy on its click need not wait.
{const tick='<svg viewBox="0 0 24 24"><path fill="currentColor" d="M 20.292969 5.2929688 L 9 16.585938 L 4.7070312 12.292969 L 3.2929688 13.707031 L 9 19.414062 L 21.707031 6.7070312 L 20.292969 5.2929688 z"/></svg>';
const held=x=>x.held||(x.held=x.dataset.get?fetch(x.dataset.get).then(r=>{if(!r.ok)throw new Error(r.status);return r.json();}):Promise.resolve({text:x.dataset.text}));
const copied=async x=>{try{const g=await held(x);return await copy(g.text,g.html)&&g;}catch(e){return null;}finally{x.held=null;}};
document.querySelectorAll('button.cpath:not([aria-haspopup])').forEach(b=>{const words=b.textContent;
b.onclick=async()=>{b.textContent=await copied(b)?'copied':'copying failed';setTimeout(()=>b.textContent=words,1500);};});
let shut=null;
document.querySelectorAll('.cpy').forEach(w=>{const b=w.firstElementChild,o=b.nextElementSibling,items=[...o.children];let t=null,timer=0,busy=false;
// Kept inside the window, where the bar leaves no room beside the button.
const fit=x=>{x.style.marginLeft='';const over=x.getBoundingClientRect().right-(document.documentElement.clientWidth-8);if(over>0)x.style.marginLeft=-over+'px';};
const tip=(lead,rest)=>{t?.remove();t=null;if(!lead||o.hidden)return;t=document.createElement('span');t.className='cpt';
t.append(Object.assign(document.createElement('b'),{textContent:lead}),' '+rest);w.append(t);fit(t);};
const say=x=>tip(x.getAttribute('aria-label'),x.dataset.note);
const open=(on,keyed)=>{if(on&&shut&&shut!==open)shut(false);shut=on?open:null;clearTimeout(timer);o.hidden=!on;w.classList.toggle('open',on);b.setAttribute('aria-expanded',on);
for(const x of items){x.held=null;if(x.icon){x.innerHTML=x.icon;x.icon=null;x.classList.remove('ok');}}tip();if(on){fit(o);if(keyed)items[0].focus();}};
b.onclick=e=>open(o.hidden,!e.detail);
for(const x of items){x.onmouseenter=x.onfocus=()=>{if(busy||x.icon)return;say(x);held(x).catch(()=>{});};
x.onmouseleave=()=>{if(busy||items.some(y=>y.icon))return;x.held=null;const f=items.find(y=>y===document.activeElement);f?say(f):tip();};
x.onclick=async()=>{const had=w.contains(document.activeElement);busy=true;tip('copying…','');const g=await copied(x);if(had&&!w.contains(document.activeElement))x.focus();busy=false;
if(o.hidden)return;if(!g){tip('copying failed','');return;}clearTimeout(timer);for(const y of items)if(y.icon){y.innerHTML=y.icon;y.icon=null;y.classList.remove('ok');}
x.icon=x.innerHTML;x.innerHTML=tick;x.classList.add('ok');tip('✓ copied',g.said||x.getAttribute('aria-label'));
timer=setTimeout(()=>{const within=w.contains(document.activeElement);open(false);if(within)b.focus();},1100);};}
w.addEventListener('keydown',e=>{const i=items.indexOf(document.activeElement),n=items.length,k=e.key;
if(k==='Escape'&&!o.hidden){open(false);b.focus();}
else if(i>=0&&(k==='ArrowRight'||k==='ArrowDown'))items[(i+1)%n].focus();
else if(i>=0&&(k==='ArrowLeft'||k==='ArrowUp'))items[(i+n-1)%n].focus();
else if(i>=0&&k==='Home')items[0].focus();else if(i>=0&&k==='End')items[n-1].focus();
else if(e.target===b&&o.hidden&&(k==='ArrowRight'||k==='ArrowDown'))open(true,true);
else return;e.preventDefault();e.stopPropagation();});
w.addEventListener('focusout',e=>{if(!busy&&!o.hidden&&e.relatedTarget&&!w.contains(e.relatedTarget))open(false);});});
document.addEventListener('click',e=>{if(shut&&!e.target.closest('.cpy.open'))shut(false);});}
// Publish runs the --publish command on each file's accepted changes in turn. Its panel asks first, shows
// which file is being published, then what each printed; the page reloads on Done. (No confirm() or
// alert(): an embedded browser may block them, and then nothing would happen.)
const pb=document.getElementById('pub');if(pb){const pp=document.getElementById('pp'),pt=document.getElementById('pt'),
pc=document.getElementById('pc'),ps=document.getElementById('ps');let fs=[];
pb.onclick=()=>{fs=JSON.parse(pb.dataset.files);pt.textContent='Publish the accepted changes?\\n\\n'+fs.map(([f,n])=>f+': '+n+' change(s)').join('\\n');pp.hidden=false;ps.focus();};
pc.onclick=()=>{pp.hidden=true;};
ps.onclick=async()=>{if(ps.dataset.done){location.reload();return;}pc.hidden=true;ps.disabled=pb.disabled=true;const said=[];
for(const[i,[f]]of fs.entries()){pb.textContent=ps.textContent='publishing '+(i+1)+' of '+fs.length+'…';pt.textContent=[...said,'Publishing '+f+'…'].join('\\n\\n');
try{const r=await fetch('publish',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:f})});
said.push((r.ok?'✓ Published ':'✗ Not published ')+f+'\\n'+(await r.text()).trim());}catch(e){said.push('✗ Not published '+f+': '+e.message);}}
pt.textContent=said.join('\\n\\n');ps.textContent='Done';ps.disabled=false;ps.dataset.done=1;ps.focus();};}
// Commit accepted, with --commit: its panel lists the files it commits, as they read on disk, and the ones
// still waiting on changes to review; the message is editable (↵ commits); the page reloads on Done.
const cb=document.getElementById('cmt');if(cb){const cp=document.getElementById('cmp'),cx=document.getElementById('cmx'),cm=document.getElementById('cmm'),
cc=document.getElementById('cmc'),cs=document.getElementById('cms');let fs=[],ws=[];
cb.onclick=()=>{fs=JSON.parse(cb.dataset.files);ws=JSON.parse(cb.dataset.waiting);cx.textContent='Commit, as they read on disk:\\n'+fs.join('\\n')+(ws.length?'\\n\\nNot these, with changes still to review:\\n'+ws.map(([f,n])=>f+': '+n).join('\\n'):'');
cm.value=cm.value||'Update '+fs.join(', ');cp.hidden=false;cm.focus();};cc.onclick=()=>{cp.hidden=true;};
cs.onclick=async()=>{if(cs.dataset.done){location.reload();return;}cs.disabled=cb.disabled=true;cs.textContent='committing…';let t;
try{const r=await fetch('commit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({files:fs,message:cm.value})});t=(r.ok?'✓ ':'✗ ')+(await r.text()).trim();}
catch(e){t='✗ '+e.message;}cx.textContent=t;cs.textContent='Done';cs.disabled=false;cs.dataset.done=1;cc.hidden=true;cs.focus();};
cm.addEventListener('keydown',e=>{e.stopPropagation();if(e.key==='Enter'){e.preventDefault();cs.click();}if(e.key==='Escape')cc.click();});}
function hidePop(){pop.hidden=true;popX=null;}
if(fresh)fb.title='Changed since your last review, at '+lasts.join(', ')+': n and p step through these alone. '+
'Once every new change is reviewed, the next update counts from the version you have now.';
// A new change's diff since its last review: the blocks of last review to now that it holds, in a card under it.
const sc=$('since'),psn=$('psn');
function showSince(x){if(!x?.since)return;const t=x.sec.querySelector('template.since'),bs=[];hidePop();
for(const k of x.since)for(const e of t.content.querySelectorAll('.chg[data-k="'+k+'"]')){let b=e;
while(b.parentNode!==t.content&&!(b.tagName==='LI'&&b.parentNode.parentNode===t.content))b=b.parentNode;if(!bs.includes(b))bs.push(b);}
const h=document.createElement('div'),bd=document.createElement('div'),close=document.createElement('button');let list=null;
h.className='sch';h.textContent='What changed here since your review at '+rounds.get(x.sec).last;close.textContent='×';close.title='Close (esc)';
close.onclick=()=>{sc.hidden=true;};h.append(close);bd.className='scb';
for(const b of bs){if(b.tagName!=='LI'){list=null;bd.append(b.cloneNode(true));continue;}
if(!list||list.from!==b.parentNode){list=b.parentNode.cloneNode(false);list.from=b.parentNode;bd.append(list);}list.append(b.cloneNode(true));}
sc.replaceChildren(h,bd);sc.hidden=false;const r=(x.els.find(e=>e.offsetParent)||x.els[0]).getBoundingClientRect(),w=Math.min(760,innerWidth-16);
sc.style.width=w+'px';sc.style.maxHeight=Math.max(160,innerHeight*.6)+'px';sc.style.left=Math.max(8,Math.min(r.left,innerWidth-w-8))+scrollX+'px';
sc.style.top=r.bottom+scrollY+6+'px';sc.scrollTop=0;sc.scrollIntoView({block:'nearest',behavior:'smooth'});}
document.addEventListener('click',e=>{if(!e.target.closest('#since,#pop'))sc.hidden=true;});
// Plugins' buttons per change (see load_plugins): [label, key, href], href opened in a new tab.
const acts=new Map([...document.querySelectorAll('script.acts')].map(j=>[j.closest('section'),JSON.parse(j.textContent)]));
const actsOf=x=>x&&acts.get(x.sec)?.[x.k]||[];let popX=null;
// Under a clicked change x: accept, revisit and the plugins' buttons. Under the end of a text selection: revisit only.
function showPop(r,withAccept,x){pa.hidden=!withAccept;psn.hidden=!x?.since;if(x?.since){const l=rounds.get(x.sec).last;
psn.textContent='Δ since '+l;psn.title='What changed in it since your review at '+l+' (s)';}pa.textContent=x?.done?'↺':'✓';pa.title=x?.done?wordsOf(x).unaccept_key:wordsOf(x).accept_key;popX=x||null;
pop.querySelectorAll('.act').forEach(b=>b.remove());
for(const[label,key,href]of actsOf(x)){const b=document.createElement('a');b.className='act';b.textContent=label;b.title=label+' ('+key+')';
b.href=href;b.target='_blank';b.rel='noopener';b.onmousedown=e=>e.preventDefault();b.onclick=hidePop;pop.append(b);}
pop.hidden=false;
pop.style.left=Math.max(8,Math.min(r.left,innerWidth-pop.offsetWidth-8))+scrollX+'px';pop.style.top=r.bottom+scrollY+4+'px';}
// A link opens elsewhere or leads back. One to the web opens in the default browser (the server opens it, as
// the page may be in an embedded browser), or failing that in a new tab; one to docdiff's own pages
// (127.0.0.1) in a new tab; in the doc, one into the doc goes to its target (follow()), and one to another doc
// (links are not rewritten) does nothing. With a modifier key the browser follows any link as usual.
document.addEventListener('click',e=>{const a=e.target.closest('a[href]');if(!a||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;
const web=/^https?:/.test(a.getAttribute('href'));
if(web&&!['127.0.0.1','localhost'].includes(new URL(a.href).hostname)){e.preventDefault();
fetch('open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:a.href})})
.then(r=>{if(!r.ok)throw new Error(r.status);}).catch(()=>window.open(a.href,'_blank','noopener'));return;}
if(!a.closest('main')||a.classList.contains('lnk'))return;e.preventDefault();if(web)window.open(a.href,'_blank','noopener');else follow(a);},true);
// A link into the doc goes to its target in the view on screen, flashed: the shown copy (not one a change
// removed), by its id, or in the Old and New views its data-anchor. The history entry it leaves holds where
// the page was, so Back returns there; until then a chip offers the same.
const back=Object.assign(document.createElement('button'),{id:'ddback',className:'ui',textContent:'↩ Back to where you were',hidden:true});
back.onclick=()=>history.back();body.append(back);
function follow(a){const h=a.getAttribute('href');if(!h.startsWith('#')||h.length<2)return;const id=CSS.escape(decodeURIComponent(h.slice(1))),
ts=[...(document.querySelector('.v-'+cur)||document).querySelectorAll('[id="'+id+'"],[data-anchor="'+id+'"]')],seen=x=>x.getClientRects().length,
t=ts.find(x=>seen(x)&&!x.closest('del,.was'))||ts.find(seen);if(!t)return;
history.replaceState({...history.state,ddY:scrollY},'');history.pushState({ddAway:1},'');
t.scrollIntoView({block:'center',behavior:'smooth'});t.classList.add('ddhit');setTimeout(()=>t.classList.remove('ddhit'),1600);back.hidden=false;}
addEventListener('popstate',e=>{if(e.state?.ddY!=null){scrollTo({top:e.state.ddY,behavior:'smooth'});back.hidden=true;}else back.hidden=!e.state?.ddAway;});
// A link to another of the project's links (class lnk: the strip of versions, a doc's counts) opens it at
// the doc being read, at the paragraph on the reading line (near: how it starts; by: how far the line is
// into it), or else as far into the doc.
const leaves=s=>[...s.querySelectorAll('.v-'+cur+' :is(p,li,h1,h2,h3,h4,h5,h6,pre,tr)')].filter(x=>x.offsetParent&&!x.querySelector('p,li,pre,tr'));
const reads=(x,drop)=>{const y=x.cloneNode(true);y.querySelectorAll(drop).forEach(z=>z.remove());return y.textContent.replace(/\\s+/g,' ').trim();};
document.addEventListener('click',e=>{const a=e.target.closest('a.lnk');if(!a)return;a.dataset.href=a.dataset.href||a.getAttribute('href');
if(a.dataset.href.includes('#'))return;const at=place();let to='';
if(at&&at.r>0){const s=[...document.querySelectorAll('section')].find(s=>s.dataset.file===at.file);
const x=leaves(s).find(x=>x.getBoundingClientRect().bottom>80),near=x&&(reads(x,'del')||reads(x,'ins')).slice(0,48);
to='#file='+encodeURIComponent(at.file)+'&at='+at.r.toFixed(3)+(near?'&near='+encodeURIComponent(near)+'&by='+Math.round(80-x.getBoundingClientRect().top):'');}
a.setAttribute('href',a.dataset.href+to);},true);
// Clicks on the page's controls (plugins mark theirs .ui) are not clicks on the text.
document.addEventListener('click',e=>{if(e.target.closest('header,.what,.files,#pop,.panel,.ui')||!getSelection().isCollapsed)return;
// A removed block's summary only folds and unfolds it.
if(e.target.closest('summary')){hidePop();return;}
const t=e.target.closest('.v-'+cur+' .chg');
if(t){focus(listed().find(x=>x.view===cur&&x.els.includes(t)),false);showPop(t.getBoundingClientRect(),accepts(c),c);}
else{mark=e.clientY+scrollY;focus(null,false);}});
// Without a current change, where n and p start moves with the screen.
addEventListener('scroll',()=>{if(!c)status();},{passive:true});
// Runs once the click has settled: clicking inside a selection clears it only after the click handler.
document.addEventListener('mouseup',e=>{if(e.target.closest('header,.what,.files,#pop,.panel,.ui'))return;setTimeout(()=>{const s=getSelection();
if(s.isCollapsed||!s.rangeCount){if(!popX)hidePop();return;}
if(!s.anchorNode.parentElement?.closest('main .v'))return;
mark=e.clientY+scrollY;if(!c)status();
const rs=s.getRangeAt(0).getClientRects();if(rs.length)showPop(rs[rs.length-1],false);});});
[pa,pr,psn].forEach(b=>b.onmousedown=e=>e.preventDefault());
pa.onclick=()=>{hidePop();accept();};pr.onclick=()=>{hidePop();openRev(grab());};psn.onclick=()=>showSince(popX);
const vb=[...document.querySelectorAll('.seg button[data-v]')],views=vb.map(b=>b.dataset.v);
function view(v){if(v===cur)return;hidePop();sc.hidden=true;
const secs=[...document.querySelectorAll('section')];let s=secs[0],r=0;
for(const x of secs){const b=x.getBoundingClientRect();if(b.bottom>80){s=x;r=Math.max(0,80-b.top)/Math.max(1,b.height);break;}}
body.classList.replace('show-'+cur,'show-'+v);cur=v;vb.forEach(b=>b.setAttribute('aria-pressed',b.dataset.v===v));
if(c&&c.view!==v)focus(null,false);else status();
if(s){const b=s.getBoundingClientRect();scrollTo(0,scrollY+b.top+r*b.height-80);}}
// The selected text as it now reads: deleted words and folded old blocks left out, unless that is
// all the selection holds.
function quoteOf(s){const f=s.getRangeAt(0).cloneContents();f.querySelectorAll('del,.was').forEach(e=>e.remove());
return f.textContent.replace(/\\s+/g,' ').trim()||s.toString().trim();}
function grab(){const s=getSelection();
if(!s.isCollapsed&&s.rangeCount&&!rp.contains(s.anchorNode))return{quote:quoteOf(s),el:s.anchorNode.parentElement};
return c?{quote:summary(c),el:c.els[0],key:c.k}:null;}
function heading(el){const v=el.closest('.v');if(!v)return '';
const h=[...v.querySelectorAll('h1,h2,h3,h4')].filter(h=>h.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING).pop();
if(!h)return '';const k=h.cloneNode(true);k.querySelectorAll('del').forEach(d=>d.remove());return k.textContent.trim();}
// g: the text revisited (quote), an element in it (el), its change's key, fields plugins add to the
// request, and words on what it goes on from (context), shown above the quote. A part of the quote the
// ask is about (focus) shows in its place; Claude gets the whole quote, and the part after it.
function openRev(g){const s=g&&g.el.closest('section');if(!s){pos.textContent='select text, or step to a change, then press r';return;}
req={file:s.dataset.file,section:heading(g.el),quote:g.quote,view:cur,key:g.key,...g.fields,...(g.focus?{focus:g.focus}:{})};rq.textContent=g.focus||g.quote;
const x=[g.context,g.focus&&'on the part you selected'].filter(Boolean).join(', ');$('rx').textContent=x;$('rx').hidden=!x;rp.hidden=false;rt.focus();}
function closeRev(){rp.hidden=true;rt.value='';req=null;}
// Text for the clipboard; with h, that as formatted text (HTML) beside it, for a paste that keeps formatting.
async function copy(t,h){try{await(h?navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([t],{type:'text/plain'}),'text/html':new Blob([h],{type:'text/html'})})]):navigator.clipboard.writeText(t));return true;}
catch(e){const a=document.createElement('textarea'),both=e=>{e.clipboardData.setData('text/plain',t);e.clipboardData.setData('text/html',h);e.preventDefault();};
a.value=t;body.append(a);a.select();if(h)document.addEventListener('copy',both);const done=document.execCommand('copy');document.removeEventListener('copy',both);a.remove();return done;}}
// The request as Claude reads it: what it is about (a plugin may lead it its own way: lead), the quote, the ask.
async function send(){const ask=rt.value.trim();if(!ask||!req)return;
const q=t=>'> '+t.replace(/\\n/g,'\\n> '),text=(req.lead||W.prompt+repo+'/'+req.file+(req.section?', section "'+req.section+'"':'')+(req.view==='old'?' (old version)':''))+':\\n'+q(req.quote)+
(req.focus?'\\n\\nAbout this part of it:\\n'+q(req.focus):'')+'\\n\\n'+ask;
let queued=true,got={};try{got=await post('revisit',{...req,prompt:ask,text});}catch(e){queued=false;}
// The server says whether Claude is watching (watched); with nobody, the clipboard is the way in.
const watched=queued&&got.watched;
closeRev();pos.textContent=W.sent+': '+(watched?'sent, Claude is watching':await copy(text)?
'copied; nobody is watching, paste it in the chat':'not sent: nobody is watching and copying failed');}
rev.onmousedown=e=>e.preventDefault();rev.onclick=()=>openRev(grab());
$('rs').onclick=send;$('rc').onclick=closeRev;
rt.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send();}if(e.key==='Escape')closeRev();});
next.onclick=()=>go(1);prev.onclick=()=>go(-1);acc.onclick=accept;vb.forEach(b=>b.onclick=()=>view(b.dataset.v));
document.addEventListener('keydown',e=>{if(e.target.closest('input,textarea')||e.metaKey||e.ctrlKey||e.altKey)return;
if(e.key==='Escape'){hidePop();sc.hidden=true;}
if(e.key==='v')view(views[(views.indexOf(cur)+1)%views.length]);
if(e.key==='r'){e.preventDefault();openRev(grab());}
if(cur==='old'||cur==='new')return;
if(e.key==='n'||e.key==='j')go(1);if(e.key==='p'||e.key==='k')go(-1);if(e.key==='a')accept();if(e.key==='s')showSince(c);
const a=actsOf(c).find(a=>a[1]===e.key);if(a)open(a[2],'_blank','noopener');});
// Every reload keeps the view, the filter, the current change and the place in the doc; a rebuild reloads
// the page, unless a panel is open (a revisit, or a plugin's, being typed).
history.scrollRestoration='manual';
function place(){const secs=[...document.querySelectorAll('section')];
for(const x of secs){const b=x.getBoundingClientRect();if(b.bottom>80)return{file:x.dataset.file,r:Math.max(0,80-b.top)/Math.max(1,b.height)};}return null;}
addEventListener('pagehide',()=>{try{sessionStorage.setItem(sk('docdiff'),JSON.stringify({view:cur,filter:filt,fresh:onlyNew,at:place(),c:c&&[c.file,c.k],ci:c?L().indexOf(c):-1,a:anchor&&[anchor.file,anchor.k]}));}catch(e){}});
// The views before the filter, To review, Reviewed and Diff, are its filters now; the filter new before ● new
// was the filter All with ● new.
const was={review:'todo',acc:'done',diff:'all'};
function restore(){let st=null;try{st=JSON.parse(sessionStorage.getItem(sk('docdiff')));}catch(e){}if(!st)return;
const find=p=>p&&listed().find(x=>x.view===cur&&x.file===p[0]&&x.k===p[1])||null;
if(views.includes(st.view)&&st.view!==cur){body.classList.replace('show-'+cur,'show-'+st.view);cur=st.view;vb.forEach(b=>b.setAttribute('aria-pressed',b.dataset.v===cur));}
const f=st.filter==='new'?'all':st.filter||was[st.view];if(inF[f])filt=f;onlyNew=fresh&&(!!st.fresh||st.filter==='new');
anchor=find(st.a);const x=find(st.c)||(st.c&&L()[Math.min(st.ci,L().length-1)]);if(x)focus(x,false);
const back=()=>{const s=st.at&&[...document.querySelectorAll('section')].find(z=>z.dataset.file===st.at.file);
if(s){const b=s.getBoundingClientRect();scrollTo(0,scrollY+b.top+st.at.r*b.height-80);}};
document.readyState==='complete'?back():addEventListener('load',back);}
// The page's own builds: the one it loaded and those its accepts made behind it (moveIn()). Another is the
// repo's or docdiff's having moved on, and the page loads it.
const builds=new Set([body.dataset.build]);
setInterval(()=>fetch('build.json').then(r=>r.json()).then(b=>{if(!builds.has(b.id)&&!document.querySelector('.panel:not([hidden])'))location.reload();}).catch(()=>{}),1500);
restore();filter(filt);
// A link to #file=<name> (from gdocsync's docs list, say) opens the page at that doc, just below the header,
// or &at=<part of it, 0 to 1> into it, or at its paragraph that starts &near, the reading line &by pixels
// into it (of the ones that start so, the one nearest &at); and &view=<view> in that view, or with the
// filter that view was before (review, acc, diff).
{const at=()=>{const q=new URLSearchParams(location.hash.slice(1)),want=q.get('file')||'',s=want&&[...document.querySelectorAll('section')].find(s=>s.dataset.file===want);
if(!want)return;history.replaceState(null,'',location.pathname);const v=q.get('view');
if(was[v]){view('diff');filter(was[v],false);}else if(views.includes(v))view(v);
const r=Math.min(1,Math.max(0,parseFloat(q.get('at'))||0)),near=q.get('near');
const go=()=>{const sb=s.getBoundingClientRect(),off=x=>Math.abs((x.getBoundingClientRect().top-sb.top)/Math.max(1,sb.height)-r);
const x=near&&leaves(s).filter(x=>['del','ins','none'].some(d=>reads(x,d).startsWith(near))).sort((a,b)=>off(a)-off(b))[0];
scrollTo(0,scrollY+(x?x.getBoundingClientRect().top+(parseFloat(q.get('by'))||0)-80:sb.top+(r?r*sb.height-80:-document.querySelector('header').offsetHeight-8)));};
if(s)document.readyState==='complete'?go():addEventListener('load',go);};at();addEventListener('hashchange',at);}
'''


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
        last, wait = version(repo, head, out, name, old, new, rnd['last'], 'last')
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
    not kept, or a commit the repo no longer has. While it is not rendered yet (a spec renders in the page),
    also what the file's section shows meanwhile, (state, html)."""
    f, rev = out / 'accepted' / f'{name}.{which}.html', rec['id']
    if f.exists():
        return f.read_text(), None
    if rev.startswith('tree:') or git(repo, 'cat-file', '-e', f'{rev}^{{commit}}', check=False).returncode:
        return None, None
    got, _, wait = htmls(repo, rev, head, new if new and read(repo, rev, new) is not None else old, new, out)
    if wait:
        return None, (f'rendering {version_name(rec)}, {"last reviewed" if which == "last" else "reviewed"}, with ReSpec…', wait[1])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(got)
    return got, None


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


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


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
    STYLE, SCRIPT: CSS and JavaScript for the page, after docdiff's own. An element of class panel holds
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
# The code a page is built with, docdiff's and its plugins', which bakes its styles, script and bars into the
# page: a build made with other code is stale (see fingerprint()).
CODE = hashlib.sha256(b''.join(f.read_bytes() for f in [pathlib.Path(__file__),
                                                         *sorted((pathlib.Path(__file__).parent / 'plugins').glob('*.py'))])).hexdigest()[:12]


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
        last, wait = version(repo, head, out, name, old, new, rnd['last'], 'last') if 'last' in rnd and not wait else (None, wait)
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
        # The Diff view keeps the ids; the Old and New views keep theirs as data-anchor, so none clash and a
        # link into the doc finds its target in any view (follow()).
        plain = lambda h, missing: re.sub(r'\sid="([^"]*)"', r' data-anchor="\1"', h) or f'<p class="n">({missing})</p>'
        # Both, the one with nothing to move hidden: an accept on the page shows the other in place.
        bar = (f'<button class="accf" data-a="accept"{"" if todo else " hidden"}>{words["accept_file"]}</button>'
               f'<button class="accf" data-a="unaccept"{"" if accepted else " hidden"}>{words["unaccept_file"]}</button>')
        if publish and accepted:
            pubs.append([name, accepted])
        # With --commit, a file whose changes are all accepted can be committed as it reads on disk.
        if run and run.get('commit') and not head and accepted:
            (waiting.append([name, todo]) if todo else commits.append(name))
        view = lambda v, h: f'<div class="v v-{v}" data-view="{v}">{h}</div>'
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
                '</script>' + f'<template class="since">{since}</template>')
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
    script = SCRIPT + ''.join(getattr(m, 'SCRIPT', '') for m in PLUGINS)
    allowed = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="script-src 'sha256-{allowed}'; form-action 'none'">
<title>{html.escape(title)}</title><style>{STYLE}{"".join(getattr(m, 'STYLE', '') for m in PLUGINS)}</style></head><body class="show-diff" data-view="diff" data-repo="{html.escape(str(repo))}" data-build="{build_id}">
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
    """What a build was made from: docdiff's code (CODE), the revisions, and the working tree's changed files
    with their sizes and times, so the server can tell when the repo has moved on (a commit, an edit, a new
    export), or docdiff has."""
    repo = pathlib.Path(run['repo'])
    revs = [CODE] + [git(repo, 'rev-parse', '--verify', '--quiet', r, check=False).stdout.decode().strip()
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
    date and the lines the docs (paths) change from it to the head (the page's script draws the list). Only
    where there is a choice: two commits on top of the base at least, or a last reviewed that is gone."""
    if not gone and len(its) < 3:
        return ''
    kind = lambda i: 'base' if i == 0 else 'head' if i == len(its) - 1 else ''
    versions = [{'id': c, 'short': h, 'subject': s, 'author': a, 'date': d, 'tag': k, 'lines': lines_to(repo, c, head, paths)}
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
            # Through redpen's channel (../base/channel.py), which knows who hands it to Claude.
            _, watcher = shared('channel').asked(out / 'revisit.jsonl', req, unwatched='clipboard')
            reply = {'watched': bool(watcher)}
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


def send(h, code, data, mime):
    h.send_response(code)
    h.send_header('Content-Type', mime)
    h.send_header('Content-Length', str(len(data)))
    h.end_headers()
    h.wfile.write(data)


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


def main():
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
    p.add_argument('paths', nargs='*')
    for m in PLUGINS:
        if hasattr(m, 'add_args'):
            m.add_args(p)
    a = p.parse_args()
    if not shutil.which('pandoc'):
        sys.exit('pandoc not found: brew install pandoc')
    top = git(pathlib.Path(a.repo), 'rev-parse', '--show-toplevel').stdout.decode().strip()
    repo = pathlib.Path(top)
    for rev in filter(None, (a.base, a.head)):
        if git(repo, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}', check=False).returncode:
            sys.exit(f'unknown revision: {rev}')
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
    run = {**{k: v for k, v in vars(a).items() if k != 'reviewed_at'}, 'project': project, 'link': part,
           'name': name, 'repo': str(repo), 'out': str(out.resolve())}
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
