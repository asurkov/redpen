"""Gerrit's REST API, for redpen's parts: a change named (named()), what the page says of it (facts()), its
comments as threads (threads()), each with the lines it was made on as its patch set read them (placed()),
the change's description as Gerrit numbers its lines (message()), and the change's addresses there
(change_url(), files_url(), line_url(), comment_url()). All of it read with no credential, as a public
change is; nothing is written there: what the user has to say goes there by their own hand.
REDPEN_GERRIT_API sends every call to a stand-in for a Gerrit host instead, a test's."""
import base64, json, os, re, time, urllib.error, urllib.parse, urllib.request

# The host a change named by its number alone, or by crrev.com/c/N, is on.
HOST = 'chromium-review.googlesource.com'
AGENT = 'redpen'
# A page load asks Gerrit for the change's comments again once they are older than this, in seconds.
FRESH = 300
# Gerrit's own names for what is no file of the tree: the change's description, and the patch set as a whole.
MESSAGE, PATCH_SET = '/COMMIT_MSG', '/PATCHSET_LEVEL'


class Refused(Exception):
    """Gerrit said no, or was not reached."""


def named(text):
    """The change a command names, (host, number): its number alone (host None: the caller's to tell), its
    address on a Gerrit host, https://<host>/c/<project>/+/<N> with or without a patch set after it, or
    crrev.com/c/<N>. None for anything else."""
    text = text.strip()
    if re.fullmatch(r'\d+', text):
        return None, int(text)
    short = re.fullmatch(r'(?:https?://)?(?:www\.)?crrev\.com/c/(\d+)(?:[/?#].*)?', text)
    if short:
        return HOST, int(short.group(1))
    long = re.fullmatch(r'(?:https?://)?([\w.-]+\.[\w-]+)/(?:c/)?(?:.+/\+/)?(\d+)(?:[/?#].*)?', text)
    return (long.group(1), int(long.group(2))) if long else None


def asked(host, path, is_json=True):
    """What the host answers at a path of its REST API: JSON, less the line Gerrit puts before it, or the
    bytes as they come. Refused where it says no or is not reached."""
    url = (os.environ.get('REDPEN_GERRIT_API') or f'https://{host}') + path
    try:
        # A file's content comes as base64 when not asked for as JSON.
        headers = {'User-Agent': AGENT, **({'Accept': 'application/json'} if is_json else {})}
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
            body = r.read()
        return json.loads(body.split(b'\n', 1)[1] if body.startswith(b")]}'") else body) if is_json else body
    except urllib.error.HTTPError as e:
        raise Refused(f'Gerrit answered {e.code}' + (': no such change, or not a public one' if e.code in (401, 403, 404) else ''))
    except (urllib.error.URLError, OSError, ValueError):
        raise Refused('Gerrit not reached (offline?)')


def fetch(host, n, cache):
    """Asks Gerrit for the change and its comments, and for the lines of each thread it has not placed yet
    (placed(), which a patch set's text never changes); offline or refused, keeps what it had and says why.
    {data: {change: facts(), comments: [each as slim() leaves it], message: the description as message()
    reads it}, places: {a thread's first comment's id: placed()}, fetched, checked, error}."""
    now = time.time()
    try:
        change = facts(asked(host, f'/changes/{n}/detail?o=ALL_REVISIONS'))
        comments = [slim(path, c) for path, said in asked(host, f'/changes/{n}/comments').items() for c in said]
        places, texts = dict(cache.get('places') or {}), {}
        for thread in threads(comments):
            root = thread['comments'][0]
            if root['id'] not in places:
                at = (root['patchSet'], root['path'], root['side'])
                if at not in texts:
                    texts[at] = None if root['path'] == PATCH_SET else text(host, n, *at)
                places[root['id']] = placed(texts[at], root.get('start'), root.get('end'))
        told = (cache.get('data') or {})
        described = (told.get('message') if (told.get('change') or {}).get('patchSet') == change['patchSet'] else None) \
            or text(host, n, change['patchSet'], MESSAGE, 'REVISION')
    except Refused as e:
        return {**cache, 'checked': now, 'error': str(e)}
    return {**cache, 'data': {'change': change, 'comments': comments, 'message': described}, 'places': places,
            'fetched': now, 'checked': now, 'error': None}


def facts(detail):
    """What the page says of a change, of what Gerrit tells of it: {project, number, title, state, author,
    patchSet, unresolved}: state one of open, wip, merged and abandoned; patchSet its latest one's number."""
    state = {'MERGED': 'merged', 'ABANDONED': 'abandoned'}.get(detail.get('status'), 'wip' if detail.get('work_in_progress') else 'open')
    owner = detail.get('owner') or {}
    current = (detail.get('revisions') or {}).get(detail.get('current_revision')) or {}
    return {'project': detail.get('project'), 'number': detail.get('_number'), 'title': detail.get('subject'), 'state': state,
            'author': owner.get('name') or owner.get('display_name') or owner.get('email'),
            'patchSet': current.get('_number') or max([r.get('_number') or 0 for r in (detail.get('revisions') or {}).values()], default=0),
            'unresolved': detail.get('unresolved_comment_count')}


def slim(path, c):
    """A comment as Gerrit gives it, less what the page has no use for: {id, path, replies (the comment it
    answers), patchSet, side (REVISION, the patch set's text; PARENT, its base's), start and end (its
    lines, from 1; none on a whole file), unresolved, author, time, text, isAi}."""
    span, line = c.get('range') or {}, c.get('line')
    author = c.get('author') or {}
    # A range ending before a line's first character has that line's number, and none of its text.
    end = (span.get('end_line', line) - (1 if span and span.get('end_character') == 0 and span['end_line'] > span['start_line'] else 0)) if line or span else None
    return {'id': c.get('id'), 'path': path, 'replies': c.get('in_reply_to'), 'patchSet': c.get('patch_set'),
            'side': c.get('side') or 'REVISION', 'start': span.get('start_line', line) if end else None, 'end': end,
            'unresolved': bool(c.get('unresolved')), 'time': stamp(c.get('updated')), 'text': c.get('message') or '',
            'author': author.get('name') or author.get('display_name') or author.get('email') or f"account {author.get('_account_id', '?')}",
            'isAi': bool(c.get('is_ai'))}


def stamp(said):
    """Gerrit's time, 2026-12-08 21:58:29.000000000 in UTC, as the page reads one."""
    return f"{said[:10]}T{said[11:19]}Z" if isinstance(said, str) and len(said) >= 19 else said


def threads(comments):
    """The comments (each as slim() leaves it) as threads, [{comments, unresolved}]: a thread is a comment
    that answers none with those that answer it and one another, the oldest first; it is unresolved while
    its last comment is. In the order of their first comments' times."""
    by_id = {c['id']: c for c in comments}

    def root(c):
        seen = set()
        while c.get('replies') in by_id and c['id'] not in seen:
            seen.add(c['id'])
            c = by_id[c['replies']]
        return c['id']
    found = {}
    for c in sorted(comments, key=lambda c: str(c.get('time'))):
        found.setdefault(root(c), []).append(c)
    out = []
    for first, said in found.items():
        said.sort(key=lambda c: (c['id'] != first, str(c.get('time'))))
        out.append({'comments': said, 'unresolved': said[-1]['unresolved']})
    return out


def text(host, n, patch_set, path, side):
    """A file's text in a patch set of the change (side REVISION), or in the commit the patch set is made on
    (PARENT), as Gerrit numbers its lines: the description's (MESSAGE) with the lines Gerrit puts over it,
    the parent and who wrote and committed it. None where that commit has no such file."""
    at = f'/changes/{n}/revisions/{patch_set}/files/{urllib.parse.quote(path, safe="")}'
    try:
        if path == MESSAGE:
            diff = asked(host, f'{at}/diff')
            lines = [line for part in diff.get('content') or [] for line in part.get('ab', part.get('a' if side == 'PARENT' else 'b', []))]
            return '\n'.join(lines)
        return base64.b64decode(asked(host, f'{at}/content' + ('?parent=1' if side == 'PARENT' else ''), is_json=False)).decode('utf-8', 'replace')
    except Refused as e:
        if '404' in str(e):
            return None
        raise


def placed(text, start, end):
    """What a comment on lines start..end of a text is found by again in another text of the file: {quote,
    line, before, after}: the lines it is on, its first line's number, and the text's nearest lines that
    are not blank over and under them, trimmed. {} for one on no lines, or on a text Gerrit has not."""
    if text is None or not start or not end:
        return {}
    lines = text.split('\n')
    if not 1 <= start <= end <= len(lines):
        return {}
    read = lambda numbers: next((lines[n - 1].strip() for n in numbers if lines[n - 1].strip()), '')
    return {'quote': '\n'.join(lines[start - 1:end]), 'line': start, 'before': read(range(start - 1, 0, -1)),
            'after': read(range(end + 1, len(lines) + 1))}


def found(place, lines):
    """Where the lines a comment was made on (place, as placed() keeps them) stand in a text as it reads now
    (lines): (start, end, True) where they read there as they did, the copy of them between the same
    lines as then, else the nearest to where they were; else (line, line, False), the line they were at,
    or the last one. None for a place with no lines."""
    quote = place.get('quote')
    if quote is None:
        return None
    wanted = quote.split('\n')
    count, was = len(wanted), place.get('line') or 1
    read = lambda numbers: next((lines[n - 1].strip() for n in numbers if lines[n - 1].strip()), '')
    copies = [at for at in range(1, len(lines) - count + 2) if lines[at - 1:at - 1 + count] == wanted] if quote.strip() else []
    if not copies:
        line = max(1, min(was, len(lines)))
        return line, line, False
    around = lambda at: (read(range(at - 1, 0, -1)) == place.get('before')) + (read(range(at + count, len(lines) + 1)) == place.get('after'))
    at = min(copies, key=lambda at: (-around(at), abs(at - was)))
    return at, at + count - 1, True


def change_url(host, project, n):
    """Where the change is on Gerrit."""
    return f'https://{host}/c/{project}/+/{n}'


def files_url(host, project, n, patch_set):
    """Where a patch set of the change is: a file's path follows it."""
    return f'{change_url(host, project, n)}/{patch_set}'


def line_url(host, project, n, patch_set, name, side=None, start=None):
    """Where a file is in a patch set of the change, at a line of it: side R, the patch set's; L, its
    base's. With no line, the file there."""
    return f'{files_url(host, project, n, patch_set)}/{urllib.parse.quote(name)}' + (f"#{'b' if side == 'L' else ''}{start}" if start else '')


def comment_url(host, project, n, comment):
    """Where a comment of the change is, in its thread."""
    return f'{change_url(host, project, n)}/comment/{comment}/'
