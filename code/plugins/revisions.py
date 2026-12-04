"""A review of two revisions of a repository: every file that differs between a base commit and a head
commit, no work tree's (review.py --git REPO --base REV --head REV), such as a GitHub PR's (with --pr, the
PR it is: owner/repo#N, its URL, or N for the origin remote's). Its record, ~/.redpen/code/<name>/, is of a
git review's shape, revisions.json in place of git.json; the head's texts are kept in it (head/<key>),
where the page reads a file's newer text, as nothing on disk holds them: the repository may be a clone
with no files checked out, as docdiff's clones of PRs are.

Accept marks a change reviewed, the review's baseline as ever. There is nothing to reject into nor to
commit: neither is offered. Run again with another head (the PR got commits), the head's texts are read
anew and what was accepted stays, so a change still in the head stays reviewed; with another base (the
PR was rebased), what was accepted is put into the new base's text where it fits, as a git review's is
carried over (rebased_text() in plugins/git.py).

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import json, os, pathlib, re, threading, time

KIND = 'revisions'
ORDER = 20


def opened(review):
    """The source of a review whose record is a review of two revisions; None for another's."""
    info = info_of(review.record)
    return Source(review, info) if info else None


def info_of(record):
    """What the review in the record is of: revisions.json, {repo, base, head, pr, title, owner, updated};
    None for another kind's record."""
    info = redpen.read_json(record / 'revisions.json', None)
    return info if isinstance(info, dict) and all(isinstance(info.get(n), str) for n in ('repo', 'base', 'head')) else None


def records():
    return [(place.parent, info) for place in sorted(redpen.store.glob('*/revisions.json'))
            for info in [info_of(place.parent)] if info]


def owned_by(session):
    """The reviews of two revisions made from the session: their comments reach it as its own do."""
    return [folder.name for folder, info in records() if info.get('owner') == session]


def pr_of(repo, pr):
    """The PR's owner/repo and number, from its URL, owner/repo#N, or N of the origin remote's repository."""
    m = re.fullmatch(r'(?:https://github\.com/)?(?:([\w.-]+/[\w.-]+)(?:/pull/|#))?#?(\d+)(?:/.*)?', pr.strip())
    if not m:
        raise redpen.Refusal(400, f'--pr {pr}: not a PR URL, owner/repo#N or N')
    slug = m.group(1)
    if not slug:
        origin = (redpen.git(repo, 'remote', 'get-url', 'origin') or b'').decode().strip()
        o = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', origin)
        if not o:
            raise redpen.Refusal(400, f'--pr {pr}: the origin remote is not on GitHub ({origin or "none"}); use owner/repo#N')
        slug = o.group(1)
    return slug, int(m.group(2))


def revisions_review(folder, base, head, pr, owner):
    """Makes the review of the repository's base..head (the commits both name), or brings the one there
    is up to them: of a PR, the one of that PR, whatever its revisions; else the one of those revisions.
    owner is the session its comments reach. Returns the record's name."""
    top = redpen.git(folder, 'rev-parse', '--show-toplevel')
    if top is None:
        raise redpen.Refusal(404, f'{folder} is in no git repository.')
    top = pathlib.Path(os.fsdecode(top).rstrip('\n'))
    commits = {}
    for name, rev in (('base', base), ('head', head)):
        found = redpen.git(top, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}')
        if found is None:
            raise redpen.Refusal(404, f'{rev} names no commit in {top}.')
        commits[name] = found.decode().strip()
    slug, number = pr_of(top, pr) if pr else (None, None)
    # Of a PR, named by it and the clone it is read from, whatever its revisions; else by those.
    name = (f"pr-{re.sub(r'[^A-Za-z0-9_-]', '_', slug)}-{number}-{redpen.sha(str(top).encode())[:6]}" if slug else
            f"revs-{re.sub(r'[^A-Za-z0-9_-]', '_', top.name)}-{redpen.sha(str(top).encode())[:6]}-{commits['base'][:10]}-{commits['head'][:10]}")
    record = redpen.store / name
    old = info_of(record)
    title = f'{slug}#{number}' if slug else f"{top.name}: {commits['base'][:10]}..{commits['head'][:10]}"
    info = {'repo': str(top), **commits, 'pr': f'{slug}#{number}' if slug else None, 'title': title, 'owner': owner,
            'updated': redpen.now(), **({'rebased': old['rebased']} if old and old.get('rebased') else {})}
    (record / 'files').mkdir(parents=True, exist_ok=True)
    if old and old['base'] != commits['base']:
        info['rebased'] = {'from': old['base'], 'to': commits['base'], 'time': redpen.now(), 'isAhead': False}
    read(record, info, old)
    redpen.write_atomic(record / 'revisions.json', json.dumps(info, indent=1).encode())
    return name


def read(record, info, old=None):
    """Writes into the record each file that differs between the base and the head: its base text as its
    orig, the head's in head/; a file it had keeps what was accepted of it, put into a new base's text
    where the base moved (old, what it was of before), and leaves it once the head is its base's again
    with nothing accepted."""
    top = pathlib.Path(info['repo'])
    listed = redpen.git(top, 'diff', '--name-only', '-z', '--no-renames', '--no-ext-diff', info['base'], info['head'], '--')
    if listed is None:
        raise redpen.Refusal(404, f"git could not compare {info['base'][:10]} with {info['head'][:10]}.")
    names = sorted({os.fsdecode(name) for name in listed.split(b'\0') if name})
    if len(names) > redpen.scanned_files:
        raise redpen.Refusal(413, f'{len(names)} files differ: not a change to review file by file.')
    kept = {}
    for entry in (record / 'files').glob('*.json'):
        file = redpen.read_json(entry)
        if isinstance(file, dict) and isinstance(file.get('path'), str):
            kept[os.path.relpath(file['path'], top)] = entry.stem
    for name in sorted(set(names) | set(kept)):
        place = top / name
        k = redpen.key(str(place))
        orig = redpen.checked_out(top, info['base'], name)
        head = redpen.checked_out(top, info['head'], name)
        places = {'orig': record / 'review/orig' / k, 'none': record / 'review/orig' / f'{k}.none',
                  'base': record / 'base' / k, 'head': record / 'head' / k}
        if name in kept:
            was_orig = redpen.read_bytes(places['orig'])
            accepted = redpen.read_bytes(places['base'])
            if was_orig != orig:
                # The base moved: what was accepted, into the new base's text where it fits.
                accepted, is_carried = redpen.KINDS['git'].rebased_text(was_orig, accepted, orig)
                if not is_carried:
                    accepted = orig
            if head == orig and accepted == orig:
                for place_ in (record / 'files' / f'{k}.json', *places.values()):
                    place_.unlink(missing_ok=True)
                continue
        else:
            if head == orig:
                continue
            accepted = orig
        for target, data in ((places['orig'], orig), (places['base'], accepted), (places['head'], head)):
            if data is None:
                target.unlink(missing_ok=True)
            else:
                redpen.write_atomic(target, data)
        if orig is None:
            redpen.write_atomic(places['none'], b'')
        else:
            places['none'].unlink(missing_ok=True)
        modes = {side: (redpen.git(top, 'ls-tree', info[side], '--', name) or b'').startswith(redpen.executable_mode + b' ')
                 for side in ('base', 'head')}
        if head is not None:
            os.chmod(places['head'], 0o755 if modes['head'] else 0o644)
        redpen.write_atomic(record / 'files' / f'{k}.json', json.dumps(
            {'path': str(place), 'new': orig is None, 'executable': {'orig': modes['base'], 'base': modes['base']}}).encode())


class Source:
    """What a review of two revisions is, for the review page: the head's text is its newer one, kept in
    the record; Accept marks a change reviewed; there is nothing to reject into nor to commit."""
    kind = 'revisions'
    asks_at_turn_end = False
    drafts_with_overview = False
    keeps_outline_with_edits = False
    can_reject = False
    can_commit = False
    whose_changes = 'the changes they accepted,'
    nothing_to_commit = 'A review of two revisions has nothing to commit: its head is a commit already.'
    before_words = ' at the base commit'

    def __init__(self, review, info):
        self.review = review
        self.of = info

    def info(self):
        return self.of

    def reached_session(self):
        return self.of.get('owner') or ''

    def top(self):
        return self.of['repo'].rstrip('/') + '/'

    def disk_place(self, key, file):
        """The head's text, as the record keeps it."""
        return self.review.record / 'head' / key

    def other_text(self, path, name):
        """A file the review has no change in, as a text of it reads: the base's in orig, else the head's
        (a spec's include, an image a doc shows)."""
        relative = os.path.relpath(path, self.of['repo'])
        return None if relative.startswith('..') else redpen.checked_out(
            pathlib.Path(self.of['repo']), self.of['base'] if name == 'orig' else self.of['head'], relative)

    def is_other(self, path):
        return False

    def is_edited_elsewhere(self, key, file, disk, disk_signature):
        return False

    def take_others_changes(self):
        pass

    def checkpoint(self):
        return None

    def follow_write(self, key, file, place):
        pass

    def listing_extra(self):
        """A git review's, with nothing to reject into nor to commit, and no work tree to list."""
        return {'isGit': True, 'canReject': False, 'canCommit': False, 'hasTree': False, 'pr': self.of.get('pr'),
                'rebased': self.of.get('rebased')}

    def changes_named(self):
        return (f"the changes of the PR {self.of['pr']}" if self.of.get('pr') else
                f"the changes in {self.of['repo']} from {self.of['base'][:10]} to {self.of['head'][:10]}")

    def diff_hint(self):
        return f" (`git -C {self.of['repo']} diff {self.of['base']} {self.of['head']}`)"

    def is_outline_old(self, outline):
        """As a git review's: any change, a file's text not the one the overview saw."""
        return redpen.KINDS['git'].Source.is_outline_old(self, outline)

    def commit_asked(self):
        return ''

    def note_commit_ask(self, moment):
        pass

    def after_commit(self):
        pass

    def set_scope(self, paths, docs):
        """Files or folders of the repository, their changes alone; docs, its Markdown files and its specs'
        files alone, among the paths if any."""
        review, top = self.review, self.of['repo'].rstrip('/')
        kept, missed = [], []
        for path in dict.fromkeys(os.path.realpath(path).rstrip('/') for path in paths):
            (kept if path == top or path.startswith(f'{top}/') else missed).append(path)
        missed = [(path, 'outside the repository') for path in missed]
        if kept or docs:
            redpen.write_atomic(review.folder / 'scope.json', json.dumps({'time': redpen.now(), 'paths': kept, 'docs': bool(docs)}, indent=1).encode())
        else:
            (review.folder / 'scope.json').unlink(missing_ok=True)
        return kept, missed

    def scope_said(self, kept, docs):
        if not kept and not docs:
            return 'The review shows every file the head changed.'
        shown = len(self.review.listing()['files'])
        which = 'the docs in the paths named' if docs and kept else 'its docs' if docs else 'those in the paths named'
        return f"The review shows {shown} file{'s' if shown != 1 else ''}: {which}."

    def remote_threads(self):
        """The PR's review threads on GitHub, read only, as the page shows threads: each on the lines of the
        head (a comment on GitHub's right side) or the base (its left) it is on, found again by the lines it
        quotes where the text moved; its comments, the oldest first, each its author's. Not the pending
        review's (GitHub shows them to its author alone), nor a resolved thread. From the record's
        review/github.json, which on_page_load() brings up to date."""
        cache = redpen.read_json(self.review.folder / 'github.json', {}) or {}
        data = cache.get('data') or {}
        pending = {r.get('id') for r in data.get('reviews') or [] if r.get('state') == 'PENDING'}
        resolved = {t.get('root') for t in cache.get('threads') or [] if t.get('resolved')}
        roots = {}
        for c in sorted((c for c in data.get('review') or [] if c.get('pull_request_review_id') not in pending),
                        key=lambda c: c.get('created_at') or ''):
            roots.setdefault(c.get('in_reply_to_id') or c.get('id'), []).append(c)
        out = []
        for root_id, said in roots.items():
            root = next((c for c in said if c.get('id') == root_id), said[0])
            if root_id in resolved or not root.get('path'):
                continue
            out.append({**self.commented_lines(root), 'id': f'gh-{root_id}', 'origin': 'GitHub', 'url': root.get('html_url'),
                        'entries': [{'id': f"gh-{c.get('id')}", 'by': 'github', 'author': (c.get('user') or {}).get('login') or '?',
                                     'time': c.get('created_at'), 'text': c.get('body') or '', 'url': c.get('html_url')} for c in said]})
        return out

    def commented_lines(self, comment):
        """Where a GitHub line comment is in the review's texts: its file, its side (the head's text, disk,
        for GitHub's right side; the base's, orig, for its left), its lines, and the lines it quotes, the
        last of its diff hunk on that side; an outdated one (no line in GitHub's head now) by its old lines,
        and with none, on the whole file."""
        path = str(pathlib.Path(self.of['repo']) / comment['path'])
        side = 'orig' if comment.get('side') == 'LEFT' else 'disk'
        end = comment.get('line') or comment.get('original_line')
        start = comment.get('start_line') or comment.get('original_start_line') or end
        hunk = [line for line in (comment.get('diff_hunk') or '').split('\n')[1:]
                if line[:1] in (('-', ' ') if side == 'orig' else ('+', ' '))]
        count = (end - start + 1) if end and start else 1
        quote = '\n'.join(line[1:] for line in hunk[-count:]) if hunk else ''
        return {'key': redpen.key(path), 'path': path, 'side': side, 'start': start, 'end': end, 'quote': quote,
                'isFile': not end, 'isOutdated': comment.get('line') is None}

    def on_page_load(self, lock):
        """A PR's comments on GitHub are asked for again as its page loads, once they are older than
        github.FRESH, behind the page: it shows those it has at once."""
        if not self.of.get('pr'):
            return
        place = self.review.folder / 'github.json'
        cache = redpen.read_json(place, {}) or {}
        if time.time() - (cache.get('checked') or 0) <= redpen.shared('github').FRESH:
            return
        with fetching_lock:
            if self.review.session in fetching:
                return
            fetching.add(self.review.session)

        def run():
            try:
                github = redpen.shared('github')
                slug, number = self.of['pr'].split('#')
                got = github.fetch(slug, int(number), redpen.read_json(place, {}) or {})
                redpen.write_atomic(place, json.dumps(got, ensure_ascii=False).encode())
            except (OSError, ValueError):
                pass
            finally:
                with fetching_lock:
                    fetching.discard(self.review.session)

        threading.Thread(target=run, daemon=True).start()

    def on_poll(self, lock):
        pass


# The reviews whose PR's comments are being asked of GitHub now, and the lock that set is read and written under.
fetching = set()
fetching_lock = threading.Lock()
