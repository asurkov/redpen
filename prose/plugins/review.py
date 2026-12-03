"""Review comments, and revisits with Claude's answers, on the page.

A comment is made on a change or on selected text (💬 in its popup, or c) and kept in <out>/review.json,
{comments: [{id, time, file, view, key, quote, side, before, after, section, body, github}]}: key the
change's (None on a selection), quote its text as it reads on its side, side L for the base's text (in
Old, a change that only removes, or a selection within removed text) and R otherwise, before and after the
text of its block around it. A comment Claude put there (by 'claude') is a suggestion until the user
accepts it (accept) or edits it, which makes it theirs.
github is where a plugin's place() (github_pr.py's, with --pr) finds that text in the PR's files,
{pr, head, path, line, side, href}, found again when the run's PR or head is another. Pushed to the PR
as your pending review (a plugin's push(), github_pr.py's), a comment keeps what it became there,
pushed {review, id, body, time}, and review.json the review, {push: {review, body, url, time}}.

The page marks each comment on its change in every view that has the change, and elsewhere where its
quote reads, the text before it picking among repeats: so a comment stays on a change once it is
accepted. All there is at one place is one 💬 mark, which opens it, or a card of all of it; its look says
who sees the most public thing in it, everyone on GitHub, nobody yet (a draft) or you and Claude (a ✎
question). Revisits are marked the same way, from revisit.jsonl, each with the answers Claude appends to
answers.jsonl, {time: the revisit's time, answer: Markdown}. Revisits of one change or one quote are one
thread under one mark: pending while the last has no answer, new while an answer is unread, and resolved,
folded to a dot, while all of them are; asking again reopens it. On commits, accepting a change resolves the answered threads on it alone, and taking it
back reopens those. review.json keeps that by revisit time, {revisits: {time: {resolved, resolved_by,
seen}}}, resolved_by 'accept' for a thread its change's accept resolved, seen the number of its answers
read. A thread from elsewhere (on GitHub, where your login is known) has its comments by others newer than
your last look unread, until its card or panel entry is opened; review.json keeps the newest comment's time
read, by the thread's source and first comment, {threads: {"GitHub:id": {seen}}}.

An answer's blockquotes are its drafted comments, each a proposal: used (made into a comment), dismissed,
or replaced (a revisit that revises it, its fields thread and revises, got a new draft, or, for a rework
of a comment of yours, a later one was used). review.json keeps
the first two by the time of the revisit that first proposed the draft and the draft's hash,
{proposals: {"time#hash": {state, comment}}}; deleting the comment a proposal made frees it again. The two
.jsonl files are logs, only ever appended to. The page polls GET /review for all of it, and posts /review
to add (using proposals), edit or delete a comment, to resolve, reopen or read revisits or threads from
elsewhere, or to set the state of proposals, shown in place.
"""
# docdiff, the running docdiff.py, is set by its load_plugins().
import collections, hashlib, html, json, os, pathlib, re, secrets, subprocess, threading, time

# Posts the page shows in place, with no rebuild.
IN_PLACE = ['/review']
# What the page sends of a new comment; the server adds its id, time and place in the PR.
FIELDS = ('file', 'view', 'key', 'quote', 'side', 'before', 'after', 'section', 'body', 'by')
lock = threading.Lock()
# Answers rendered, by their Markdown.
rendered = {}
# Suggestions as their docs read with them (see suggestion()), by what they are of.
suggestions = {}
# A .jsonl file's records, and the time, as redpen's channel reads and writes its logs.
records, now = docdiff.shared('channel').records, docdiff.now

# This plugin's style and script for the page are page/review.css and page/review.js (see page_code() in
# docdiff.py).


def get(run, path, query):
    """The comments, and the revisits with their answers, for the page."""
    if path != '/review':
        return None
    return json.dumps(state(run), ensure_ascii=False).encode(), 'application/json'


def post(out, path, req):
    """Adds a comment, marking the proposals req['uses'] names as used by it, or edits (with uses too: a
    draft reworked by Claude in its place) or deletes the one req['id'] names; or resolves (resolve true), reopens (false) or reads (seen) the revisits
    req['revisits'] names by time (by 'accept': as their change was accepted); or makes the comment
    req['id'] names, one Claude suggested, the user's (accept); or reads the threads from
    elsewhere req['threads'] names, {rid: the newest comment's time}; or sets the state of the
    proposals req['proposals'] names, dismissed or none; or brings the PR's comments on GitHub up to date
    (req['github']: 'auto' or 'now', as remarks() in github_pr.py takes it); or files a request for a reply
    to a thread from elsewhere (req['reply']); or pushes comments to the PR (req['push'], see push()); or
    resolves (resolved true) or reopens the thread from elsewhere that req['resolve_thread'] names, on its
    source (req['source']), saying what went wrong as refused. Returns what get() does."""
    if path != '/review':
        return None
    run = json.loads((out / '.run.json').read_text())
    if req.get('github'):
        return state(run, req['github'], req.get('source'))
    if 'push' in req:
        return push(run, out, req)
    if req.get('resolve_thread'):
        m = next((m for m in docdiff.PLUGINS if hasattr(m, 'resolve') and getattr(m, 'SOURCE', None) == req.get('source')), None)
        why = (m.resolve(run, out, str(req['resolve_thread']), bool(req.get('resolved'))) if m
               else f"threads on {req.get('source')} cannot be resolved from here")
        return {**state(run), 'refused': why}
    # A request for a reply to a thread from elsewhere goes to its source's shared store (or else the page's
    # revisit.jsonl), with where that is (store), for Claude to answer there.
    if req.get('reply'):
        r = dict(req['reply'])
        d = stores(run).get(str(r.get('remote') or '').partition(':')[0]) or out
        _, watcher = docdiff.shared('channel').asked(d / 'revisit.jsonl', {**r, 'store': str(d)}, unwatched='clipboard')
        return {**state(run), 'watched': bool(watcher)}
    with lock:
        doc = load(out)
        cs = doc['comments']
        was = next((c for c in cs if req.get('id') and c['id'] == req['id']), None)
        if isinstance(req.get('threads'), dict):
            for rid, t in req['threads'].items():
                doc['threads'][str(rid)] = {'seen': str(t)}
        elif req.get('proposals'):
            for p in map(str, req['proposals']):
                if req.get('state') == 'dismissed':
                    doc['proposals'][p] = {'state': 'dismissed', 'time': now()}
                else:
                    doc['proposals'].pop(p, None)
        elif req.get('revisits'):
            read = collections.Counter(a.get('time') for a in answer_records(run))
            for t in map(str, req['revisits']):
                st = doc['revisits'].setdefault(t, {})
                # Resolved by accepting its change (by 'accept'), it reopens when that is taken back; by hand, not.
                if req.get('resolve'):
                    st.update(resolved=now(), **({'resolved_by': 'accept'} if req.get('by') == 'accept' else {}))
                    if req.get('by') != 'accept':
                        st.pop('resolved_by', None)
                elif 'resolve' in req:
                    st.pop('resolved', None)
                    st.pop('resolved_by', None)
                if req.get('seen'):
                    st['seen'] = read[t]
        elif was and req.get('delete'):
            cs.remove(was)
            doc['proposals'] = {p: st for p, st in doc['proposals'].items() if st.get('comment') != was['id']}
        elif was and req.get('accept'):
            was.pop('by', None)
        elif was:
            # A draft Claude reworked, used in its place, keeps the text it replaced, for Undo.
            for p in map(str, req.get('uses') or []):
                doc['proposals'][p] = {'state': 'used', 'comment': was['id'], 'was': was['body'], 'time': now()}
            was['body'], was['edited'] = str(req['body']), now()
            # Edited by the user, a comment Claude suggested is theirs; Claude's own edit keeps it Claude's.
            if req.get('by') == 'claude':
                was['by'] = 'claude'
            else:
                was.pop('by', None)
        elif not req.get('id'):
            cs.append({'id': secrets.token_hex(4), 'time': now(), **{k: req.get(k) for k in FIELDS}})
            locate(run, cs[-1:])
            for p in map(str, req.get('uses') or []):
                doc['proposals'][p] = {'state': 'used', 'comment': cs[-1]['id'], 'time': now()}
        save(out, doc)
    return state(run)


def state(run, refresh=None, source=None):
    out = pathlib.Path(run['out'])
    with lock:
        doc = load(out)
        # Another PR or head (the PR moved on): find the comments in its files again; and those found before
        # a quote's range was (no ranged), once.
        moved = [c for c in doc['comments']
                 if [(c.get('github') or {}).get(k) for k in ('pr', 'head')] != [run.get('pr'), run.get('head')]
                 or run.get('pr') and not (c.get('github') or {}).get('ranged')]
        if moved:
            locate(run, moved)
            save(out, doc)
    answers = {}
    for a in answer_records(run):
        text = str(a.get('answer') or '')
        answers.setdefault(a.get('time'), []).append({'html': markdown(text), 'drafts': [
            {'text': d, 'hash': hashlib.sha1(' '.join(d.split()).encode()).hexdigest()[:8]} for d in drafts(text)]})
    # Comments made elsewhere, read only, from each plugin that has them: github_pr.py's on the PR (with
    # --pr), gdoc_comments.py's in the Google Docs (with --comments).
    # A refresh named for one source (its ↻) goes to that source's plugin (its SOURCE) alone.
    remotes = [r for r in (m.remarks(run, out, refresh if not source or getattr(m, 'SOURCE', None) == source else None)
                           for m in docdiff.PLUGINS if hasattr(m, 'remarks')) if r]
    for r in remotes:
        for c in r.get('comments', []):
            c['html'] = markdown(c['body'])
    # Comments read rendered, as GitHub shows them (html), their Markdown kept to edit (body), and a
    # suggestion in one as its doc reads with it (suggestion).
    return {'comments': [{**c, 'html': markdown(c.get('body') or ''), **({'suggestion': s} if (s := suggestion(run, c)) else {})}
                         for c in doc['comments']], 'proposals': doc['proposals'], 'threads': doc['threads'], 'remotes': remotes,
            'revisits': [{**{k: r.get(k) for k in ('time', 'file', 'section', 'quote', 'view', 'prompt', 'key',
                                                    'thread', 'revises', 'remote', 'mode', 'weigh', 'comment', 'focus')},
                          'answers': answers.get(r.get('time'), []), **doc['revisits'].get(r.get('time'), {})}
                         for r in revisit_records(run)],
            # Whether Claude is watching each shared store: read by the pages built before a reply request's
            # answer said so itself (watched).
            'stores': {src: {'watched': (d / 'watcher').exists() and time.time() - (d / 'watcher').stat().st_mtime < 5}
                       for src, d in stores(run).items()}}


def push(run, out, req):
    """Sends the comments req['push'] names, in that order, to the PR as your pending review, through the
    plugin that pushes (github_pr.py's push()), or with req['dry'] only says what that would do; keeps
    what each became there in its pushed, and the review in push. Returns what get() does, with the
    push's own answer as pushed."""
    m = next((m for m in docdiff.PLUGINS if hasattr(m, 'push')), None)
    if not m or not run.get('pr') or not run.get('head'):
        return {**state(run), 'pushed': {'error': 'nothing to push to: this page is not a PR\'s (--pr)'}}
    ids = {str(i): n for n, i in enumerate(req['push'])}
    doc = load(out)
    cs = sorted((c for c in doc['comments'] if c['id'] in ids), key=lambda c: ids[c['id']])
    got = m.push(run, [{'id': c['id'], 'body': c['body'], 'pushed': c.get('pushed'), 'quote': c.get('quote'),
                        'where': ' · '.join(filter(None, [(c.get('github') or {}).get('path') or c['file'], c.get('section')])),
                        **{k: (c.get('github') or {}).get(k) for k in ('path', 'line', 'end', 'side')}} for c in cs],
                 doc.get('push'), bool(req.get('dry')))
    if not req.get('dry') and (got['pushed'] or got['review']):
        with lock:
            doc = load(out)
            for c in doc['comments']:
                if c['id'] in got['pushed']:
                    c['pushed'] = {**got['pushed'][c['id']], 'time': now()}
            if got['review']:
                doc['push'] = {**got['review'], 'url': got['url'], 'time': now()}
            save(out, doc)
    return {**state(run), 'pushed': got}


def counts(run):
    """For the index of reviews, by who sees them, as the page's header counts them (tallies()): your
    comments not posted (drafts, where a source takes posts), the open threads from elsewhere with a place in
    the doc and your comments posted there, and the open threads of revisits, grouped as the page groups
    them (threads()): by the thread a revisit goes on in, its change, or its quote. Comments from elsewhere
    are the copy the page read last (remarks() with no refresh): no request for them."""
    out, ts = pathlib.Path(run['out']), []
    doc = load(out)
    remotes = [r for r in (m.remarks(run, out) for m in docdiff.PLUGINS if hasattr(m, 'remarks')) if r]
    posted, on = set(), collections.Counter()
    for r in remotes:
        cs, me = r.get('comments') or [], r.get('me')
        by, told = {c['id']: c for c in cs}, set()
        mine = [g for g in cs if not me or g.get('author') == me]
        for c in doc['comments'] if r.get('posting') else []:
            g = next((g for g in mine if same(g.get('body'), c.get('body'))), None)
            if g:
                posted.add(c['id'])
                on[r['source']] += not root(g, by).get('resolved')
                if me:
                    told.add(g['id'])
        roots = collections.defaultdict(list)
        for c in cs:
            roots[root(c, by)['id']].append(c)
        on[r['source']] += sum(1 for i, ms in roots.items() if by[i].get('file') and not by[i].get('resolved')
                               and not any(c['id'] in told for c in ms))
    for r in (r for r in records(out / 'revisit.jsonl') if not r.get('remote')):
        t = next((t for t in ts if t[0].get('file') == r.get('file') and any(
            r.get('thread') == m.get('time') or r.get('key') and m.get('key') == r.get('key') or m.get('quote') == r.get('quote')
            for m in t)), None)
        t.append(r) if t else ts.append([r])
    n, k = len(doc['comments']) - len(posted), sum(1 for t in ts if not all(doc['revisits'].get(m.get('time'), {}).get('resolved') for m in t))
    what, mine = ('question' if run.get('head') else 'revisit'), ('draft' if any(r.get('posting') for r in remotes) else 'comment')
    return [w for w in (n and f'{n} {mine}{"s" * (n != 1)}', *(f'{g} on {src}' for src, g in on.items() if g),
                        k and f'{k} open {what}{"s" * (k != 1)}') if w]


def same(a, b):
    """Whether two comments say the same, spacing aside, or one holds the other (20 characters at least), as
    the page finds a comment of yours posted (same())."""
    a, b = ' '.join(str(a or '').split()), ' '.join(str(b or '').split())
    return bool(a and b and (a == b or len(a) >= 20 and a in b or len(b) >= 20 and b in a))


def root(c, by):
    """The first comment of the thread c is in, following reply_to."""
    while c.get('reply_to') in by:
        c = by[c['reply_to']]
    return c


def stores(run):
    """Each source's shared store of drafted replies, {source: dir}, from its plugin (store(), as
    gdoc_comments.py's): replies drafted for its comments there are seen by every page that shows them."""
    return {m.SOURCE: d for m in docdiff.PLUGINS if hasattr(m, 'store') and hasattr(m, 'SOURCE') and (d := m.store(run))}


def revisit_records(run):
    """The page's revisits, then each store's reply requests; a reply request to a source with a store is read
    from the store alone, so one sent before the store existed is not counted twice."""
    out, ss = pathlib.Path(run['out']), stores(run)
    own = [r for r in records(out / 'revisit.jsonl') if str(r.get('remote') or '').partition(':')[0] not in ss]
    return own + [r for d in ss.values() for r in records(d / 'revisit.jsonl')]


def answer_records(run):
    """Claude's answers, the page's and each store's, each once."""
    seen, out = set(), []
    for a in [*records(pathlib.Path(run['out']) / 'answers.jsonl'), *(x for d in stores(run).values() for x in records(d / 'answers.jsonl'))]:
        k = (a.get('time'), a.get('answer'))
        if k not in seen:
            seen.add(k)
            out.append(a)
    return out


def locate(run, cs):
    """Sets each comment's github to where a plugin's place() finds its text in the PR's files: {pr,
    head, path, line, side, href}, with no path, line or href where none does; with end and old, for a
    quote over several lines: the line its last word is on, the link taking the range, and the file's
    text of those lines, which a suggestion in the comment replaces."""
    finder = next((m for m in docdiff.PLUGINS if hasattr(m, 'place')), None)
    files = {}
    if finder and run.get('pr'):
        repo = pathlib.Path(run['repo'])
        files = {new or old: (old, new) for old, new in docdiff.files_for(repo, run['base'], run.get('head'), run['paths'])[0]}
    for c in cs:
        got = c['file'] in files and finder.place(run, *files[c['file']], c['side'], c['before'] or '',
                                                  f"{c['quote'] or ''} {c['after'] or ''}")
        c['github'] = {'pr': run.get('pr'), 'head': run.get('head'), 'side': c['side'], 'ranged': True,
                       **(dict(zip(('path', 'line', 'href'), got)) if got else {})}
        words = (c['quote'] or '').split()
        if got and got[1] and len(words) > 1:
            last = finder.place(run, *files[c['file']], c['side'], f"{c['before'] or ''} {' '.join(words[:-1])}",
                                f"{words[-1]} {c['after'] or ''}")
            if last and last[0] == got[0] and last[1] and last[1] > got[1]:
                text, end = file_text(run['repo'], run['base'] if c['side'] == 'L' else run['head'], got[0]), last[1]
                # A suggestion that ends with the line after the quote's own (a closing tag, say) replaces it too.
                sug = re.search(r'```suggestion\n(.*?)\n```', c.get('body') or '', re.S)
                tail = sug and sug.group(1).split('\n')[-1].strip()
                if text and tail and end < len(text) and text[end].strip() == tail and text[end - 1].strip() != tail:
                    end += 1
                c['github'].update(end=end, href=f"{got[2]}-{c['side']}{end}", old=text[got[1] - 1:end] if text else None)


def suggestion(run, c):
    """A comment's ```suggestion as its doc reads with it, the lines its place has (github's path, line and
    end) in the PR's head taken out for its own: {html}, the blocks it changes as the page marks a change, or
    {same} where it reads as the head does; or, while a plugin renders it (respec.py's suggested()),
    {pending, src}, src the frame that renders it, None while another render is awaited. None for a comment
    with no suggestion, or none of the head's lines to replace."""
    g, sug = c.get('github') or {}, re.search(r'```suggestion\n(?:(.*?)\n)?```', c.get('body') or '', re.S)
    lines = sug and c.get('side') == 'R' and g.get('line') and run.get('head') and file_text(run['repo'], run['head'], g['path'])
    end = g.get('end') or g.get('line')
    if not lines or end > len(lines):
        return None
    text = '\n'.join(lines[:g['line'] - 1] + ([sug.group(1)] if sug.group(1) is not None else []) + lines[end:])
    key = hashlib.sha1('\0'.join((run['repo'], run['head'], c['file'], g['path'], text)).encode()).hexdigest()
    if key not in suggestions:
        repo = pathlib.Path(run['repo'])
        sides = next((s for m in docdiff.PLUGINS if hasattr(m, 'suggested') and (s := m.suggested(run, c['file'], g['path'], text))),
                     None)
        if not sides and c['file'] == g['path']:
            at = lambda md: docdiff.inline_images(docdiff.render(md), repo, os.path.dirname(g['path']), run['head'], False)
            sides = {'old': at(docdiff.read(repo, run['head'], g['path'])), 'new': at(text.encode())}
        if not sides or 'pending' in sides:
            return sides
        page = changed_blocks(sides['old'], sides['new'])
        suggestions[key] = {'html': page} if page else {'same': True}
    # Its images from the web inlined each time, as one that could not be fetched may be by now.
    got = suggestions[key]
    return {**got, 'html': docdiff.remote_images_inlined(got['html'])} if 'html' in got else got


def changed_blocks(old, new):
    """The blocks of new that differ from old, marked as block_diff() marks them on the page, though not as
    changes of the page's: without their keys. Blocks apart from each other have a gap between them."""
    blocks, items, last = docdiff.split_blocks(docdiff.block_diff(old, new, 'sg')[0]), [], None
    for i, block in enumerate(blocks):
        if 'class="chg' in block[1]:
            items += [('', '<div class="rvsgap">⋯</div>')] if last is not None and i > last + 1 else []
            items.append(block)
            last = i
    return re.sub(r'\sdata-[gk]="[^"]*"', '', docdiff.wrap_lists(items))


def file_text(repo, rev, path, kept={}):
    """The file's lines at the revision, kept by both; None where git has no such file."""
    if (rev, path) not in kept:
        r = subprocess.run(['git', '-C', str(repo), 'show', f'{rev}:{path}'], capture_output=True, text=True)
        kept[(rev, path)] = r.stdout.split('\n') if not r.returncode else None
    return kept[(rev, path)]


def load(out):
    f = out / 'review.json'
    doc = json.loads(f.read_text()) if f.exists() else {}
    return {'comments': doc.get('comments', []), 'revisits': doc.get('revisits', {}), 'proposals': doc.get('proposals', {}),
            'threads': doc.get('threads', {}),
            **({'push': doc['push']} if doc.get('push') else {})}


def save(out, doc):
    # Written whole and then moved in, so a crash never leaves half a file.
    f = out / 'review.json'
    f.with_suffix('.tmp').write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    f.with_suffix('.tmp').replace(f)


def drafts(text):
    """An answer's drafted comments: its blockquotes, as Markdown without the quote marks."""
    out, inside = [], False
    for line in text.splitlines():
        m = re.match(r' {0,3}> ?(.*)', line)
        if m and not inside:
            out.append([])
        if m:
            out[-1].append(m.group(1))
        inside = bool(m)
    return [d for d in ('\n'.join(q).strip() for q in out) if d]


def markdown(text):
    """An answer rendered, raw HTML in it shown as text, and no javascript: links. pandoc's Markdown, as
    its gfm reader keeps raw HTML even without raw_html; with GFM's bare links, straight quotes, and lists,
    quotes and headings right after a line of text."""
    if text not in rendered:
        r = subprocess.run(['pandoc', '-f', 'markdown-raw_html-raw_tex-raw_attribute-smart-blank_before_blockquote'
                            '-blank_before_header+autolink_bare_uris+lists_without_preceding_blankline', '-t', 'html'],
                           input=text, capture_output=True, text=True)
        rendered[text] = (re.sub(r'\shref="\s*javascript:[^"]*"', '', r.stdout, flags=re.I) if not r.returncode
                          else f'<pre>{html.escape(text)}</pre>')
    # Its images from the web inlined, as the page loads none (docdiff's remote_images_inlined()).
    return docdiff.remote_images_inlined(rendered[text])
