"""redpen's diff of rendered Markdown: a doc rendered by pandoc, split into its blocks (paragraphs,
headings, list items, a definition list's terms and definitions, table rows), and diffed block by block,
a lightly edited block word by word, a rewritten one whole. It reads no repository: texts in, HTML out.

code/review.py diffs a .md file with it for the review page's Rendered view.

  render(markdown)                  pandoc's HTML of GitHub Markdown
  embed_images(page, folder, read)  the page's relative images as data URIs, read(path) their bytes
  block_diff(old, new, gid)         the diff as one page, how many changes it has, and its pieces
"""
import base64, difflib, functools, hashlib, html, mimetypes, os, re, subprocess, sys

# Tags, entities, words and single punctuation marks, each with its trailing space: "nothing," and
# "nothing" share the word.
TOKEN = re.compile(r"<[^>]+>|&#?\w+;\s*|\w+(?:['’]\w+)*\s*|[^\w\s<]\s*|\s+")
BLOCK = re.compile(r'</?(?:p|li|ul|ol|dl|dt|dd|h\d|tr|td|th|table|pre|blockquote|div)\b')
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
# An image, which a block's word diff shows as it shows a word: removed, struck; added, marked.
IMAGE = re.compile(r'<img\b', re.I)
# Elements that sit in a line of text: bare text between blocks, with these in it, is a block of its own.
INLINE = {'a', 'abbr', 'b', 'bdi', 'bdo', 'br', 'cite', 'code', 'data', 'del', 'dfn', 'em', 'i', 'img', 'ins', 'kbd',
          'mark', 'q', 's', 'samp', 'small', 'span', 'strong', 'sub', 'sup', 'time', 'u', 'var', 'wbr'}
COMMENT = re.compile(r'<!--.*?-->', re.S)
# A ReSpec algorithm's wrapper, which the diff sees through: its steps are items of its list.
ALGORITHM = re.compile(r'<div\s(?:[^>]*?\s)?class="(?:[^"]*\s)?algorithm[\s"]')
# Elements of a doc's raw HTML that act on the page it shows in, not on the doc: a <meta> refresh navigates
# the page away, a <link> or <style> restyles it and, by its selectors, can send its attributes to another
# host. GitHub drops them too; style attributes stay (pandoc aligns table cells with them). An unclosed
# <style> goes to the end.
PAGE_WIDE_TAGS = re.compile(r'<style(?=[\s/>]).*?(?:</style\s*>|$)|<(?:meta|link)(?=[\s/>])[^>]*>', re.S | re.I)
# A link's opening tag, and the id of a place links lead to: a heading's or a definition's, not a link's own,
# which ReSpec numbers anew with each link added before it.
LINK = re.compile(r'<a\s(?:[^>]*\s)?href=', re.I)
PLACE_ID = re.compile(r'<(?!a\s(?:[^>]*\s)?href=)\w[^>]*?\sid="([^"]+)"', re.I)


def render(markdown):
    r = subprocess.run(['pandoc', '-f', 'gfm', '-t', 'html'], input=markdown, capture_output=True)
    if r.returncode:
        sys.exit(f'pandoc: {r.stderr.decode().strip()}')
    return PAGE_WIDE_TAGS.sub('', r.stdout.decode())


def embed_images(page, folder, read):
    """The page with its relative images as data URIs, as a page is served from elsewhere than its doc:
    read(path) gives an image's bytes, or None, by its path from the doc's folder joined to the src."""
    def embedded(m):
        src = m.group(2)
        if re.match(r'[a-z]+:|/|#', src):
            return m.group(0)
        path = os.path.normpath(os.path.join(folder, src))
        data = read(path)
        if data is None:
            return m.group(0)
        mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
        return f'{m.group(1)}data:{mime};base64,{base64.b64encode(data).decode()}{m.group(3)}'
    return re.sub(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', embedded, page)


def is_tag(t):
    return t.startswith('<')


def words(tokens):
    return [t.strip() for t in tokens if not is_tag(t) and t.strip()]


def shown_marks(tokens):
    """What a change shows of tokens, for its key: their words, and a mark of each image, by its tag."""
    return [*words(tokens), *(f'img:{hashlib.sha1(t.encode()).hexdigest()[:8]}' for t in tokens if IMAGE.match(t))]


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


def ends_in_link(tokens, in_link):
    """Whether a text is inside a link after these tokens, given whether it was before them."""
    for t in tokens:
        in_link = t != '</a>' and (in_link or bool(LINK.match(t)))
    return in_link


def diff(old, new, gid):
    a, b = TOKEN.findall(old), TOKEN.findall(new)
    key = lambda t: t if is_tag(t) else t.strip()
    sm = difflib.SequenceMatcher(None, [key(t) for t in a], [key(t) for t in b], autojunk=False)
    out, n, split = [], 0, True
    # Changes with text or an image to show; one that only changes another tag, a link target say, renders as
    # nothing.
    shown = set()
    # Per change: CONTEXT words before it, what it removes and adds, the unchanged words inside it,
    # and CONTEXT words after it. Hashed, that is the key an accept is stored under.
    sig, last = {}, []
    # (group number, old text, new text) per opcode, 0 for unchanged text: what applying one change needs.
    parts = []
    # Whether the new text so far is inside a link, which can hold no other.
    in_link = False

    def wrap(tokens, tag, keep_tags):
        # The old text's tags are left out, but for its links: removed words that were a link are one still.
        run, link = [], ''

        def flush():
            if ''.join(run).strip():
                marked = f'<{tag} class="chg" data-g="{gid}-{n}">{"".join(run)}</{tag}>'
                out.append(f'{link}{marked}</a>' if link else marked)
                shown.add(n)
            else:
                out.extend(run)
            run.clear()
        for t in tokens:
            if is_tag(t) and not IMAGE.match(t):
                flush()
                if keep_tags:
                    out.append(t)
                elif t == '</a>':
                    link = ''
                elif LINK.match(t) and not in_link:
                    link = t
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
            in_link = ends_in_link(seg, in_link)
            parts.append((0, ''.join(a[i1:i2]), ''.join(seg)))
            continue
        if split:
            n, split = n + 1, False
            sig[n] = [*last[-CONTEXT:], '|']
        sig[n] += ['-', *shown_marks(a[i1:i2]), '+', *shown_marks(b[j1:j2])]
        parts.append((n, ''.join(a[i1:i2]), ''.join(b[j1:j2])))
        if i2 > i1:
            wrap(a[i1:i2], 'del', False)
        if j2 > j1:
            wrap(b[j1:j2], 'ins', True)
            in_link = ends_in_link(b[j1:j2], in_link)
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
    """pandoc HTML as its top-level blocks, each list item a block of its own, and each term and definition
    of a definition list, and so is bare text between blocks, with its inline elements: [(list tag or '',
    html)]. A ReSpec algorithm (ALGORITHM) is seen through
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
            if depth == 0 and not lst and name in ('ul', 'ol', 'dl'):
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
    # An item's own tag (li; dt or dd, a definition list's), which its box stands in place of.
    item = lambda b: re.match(r'<(\w+)', b).group(1).lower()
    inner = lambda b: re.sub(r'^<(?:li|dt|dd)\b[^>]*>|</(?:li|dt|dd)>$', '', b)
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
        tag = item((news or olds)[0][1]) if lst else 'div'
        out.append((lst, f'<{tag} class="chg blk" data-kind="{kind}" data-g="{gid}" data-k="{key}">{was}{now}</{tag}>'))
    return out, key


# A build diffs each doc's texts again, and an accept the same ones: the latest answers are kept. Their
# callers only read them.
@functools.lru_cache(maxsize=32)
def block_diff(old, new, gid):
    """Diff block by block (paragraph, heading, list item, table...): unchanged blocks plain, added,
    removed and rewritten ones marked whole, and only a lightly edited one word by word. Also returns
    its pieces: per block, its list tag on each side and [(change key or None, old, new)]."""
    a, b = split_blocks(old), split_blocks(new)
    # Comments left out: a render of ReSpec's writes a random number in one all over the page, and a block
    # without words (an svg, say) differing only there would show as removed and added.
    norm = lambda h: re.sub(r'\s+', ' ', COMMENT.sub('', h)).strip()
    sm = difflib.SequenceMatcher(None, [norm(h) for _, h in a], [norm(h) for _, h in b], autojunk=False)
    # Bare text (see split_blocks()) shows in a paragraph, where the page finds it as a block.
    para = lambda h, body: body if re.match(r'<(?!(?:%s)\b)\w' % '|'.join(INLINE), h) else f'<p>{body}</p>'
    items, pieces, n = [], [], 0
    run, sides = [], []
    # A change's key is made of its words and those around it, so the same edit of the same sentence in
    # another block has the same: each after the first is told apart by its place among them (own()), for a
    # change is accepted, and commented on, on its own lines.
    seen = {}

    def own(keys):
        """The keys of one block's changes, each as it is known in this doc: {key: its own}."""
        owned = {}
        for key in dict.fromkeys(keys):
            seen[key] = seen.get(key, 0) + 1
            owned[key] = key if seen[key] == 1 else f'{key}_{seen[key]}'
        return owned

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
            mine = own([key])[key]
            items.extend((lst, h.replace(f'data-k="{key}"', f'data-k="{mine}"', 1)) for lst, h in out)
            pieces.extend((lo, lw, [(mine, o, w)]) for lo, lw, o, w in sides)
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
                owned = own(key for key, _, _ in parts if key)
                body = re.sub(r'data-k="(\w+)"', lambda m: f'data-k="{owned.get(m.group(1), m.group(1))}"', body)
                # A block of another kind than it was, a list's item now a paragraph say: words removed from
                # its start go inside it. Before its tag they would be a block of their own to the page, which
                # finds the doc's blocks by their place among them.
                body = re.sub(r'^((?:(?:<a\s[^>]*>)?<del class="chg"[^>]*>.*?</del>(?:</a>)?\s*)+)(<(?:p|li|d[td]|h[1-6])\b[^>]*>)', r'\2\1', body, flags=re.S)
                # The ids the block's places had and have no more (a heading's, reworded): the links to them,
                # the old text's say, lead to the block still.
                old_ids = [i for i in dict.fromkeys(PLACE_ID.findall(o[1])) if i not in PLACE_ID.findall(w[1])]
                if old_ids:
                    body = re.sub(r'<(?!(?:del|ins)\b)\w+', lambda m: f'{m.group(0)} data-old-ids="{" ".join(old_ids)}"', body, count=1)
                items.append((lst, para(w[1], body)))
                pieces.append((o[0], w[0], [(owned.get(key), x, y) for key, x, y in parts]))
                n += k
            else:
                # A new section starts a new change.
                if run and w and re.match(r'<h\d', w[1]):
                    flush()
                run.append((lst, 'rw' if o and w else 'add' if w else 'del', o and o[1], w and w[1]))
                sides.append((o[0] if o else '', w[0] if w else '', o[1] if o else '', w[1] if w else ''))
        flush()
    return wrap_lists(items), n, pieces


def wrap_lists(items):
    """Blocks [(list tag or '', html)] back into one page: consecutive items of one list go back into it.
    An ordered list opened again around a change starts at its first item's number, and a line parts two
    blocks, so that text read across them has a space between."""
    out, open_ = [], ''
    for lst, h in items:
        if not h:
            continue
        if lst != open_:
            out += [f'</{open_[1:3]}>'] if open_ else []
            out += [numbered(lst)] if lst else []
            open_ = lst
        out.append(h)
    out += [f'</{open_[1:3]}>'] if open_ else []
    return '\n'.join(out)


def numbered(lst):
    """An ordered list's opening tag, starting at the number of the item it carries (ListTag)."""
    if not lst.startswith('<ol') or not hasattr(lst, 'n'):
        return lst
    tag = re.sub(r'\sstart="?-?\d+"?', '', lst)
    return tag if lst.n == 1 else f'<ol start="{lst.n}"{tag[3:]}'
