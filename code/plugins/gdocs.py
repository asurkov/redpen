"""A review of Google Docs against their Markdown, what a push would change in each (review.py --gdocs
EXPORT [--publish CMD] [--refresh CMD]): EXPORT is gdocsync's export, a git repository whose tag google
holds each Google Doc's text and whose work tree holds its Markdown's, both as the plain text a push
compares, with comments.json, the docs' open comments, beside them. A doc's Google Doc text is its older
text, its Markdown's the newer, kept in the record (head/<key>) as a review of two revisions keeps its
head's (plugins/revisions.py, whose record's shape it has, gdocs.json in place of revisions.json).

Accept marks a change to publish. Publish runs --publish for each doc with accepted changes, {file} its
name and {target} a file holding its baseline, the Google Doc's text with them taken in (gdocsync's push
--target, then its export): the export's new Google Doc text is then the base, and what was accepted of
the rest is carried into it. There is nothing to reject into nor to commit. The docs' open comments show
as threads, read only, on the lines they quote, with Open in Google Docs ↗ and what a push does to their
text; ↻ Google Docs runs --refresh (gdocsync's export) behind the page. Both commands run without the
review's lock, and the review reads the export again once they are done, as its page loading does when
the export changed.

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import json, os, pathlib, re, shlex, subprocess, threading

KIND = 'gdocs'
ORDER = 15
# What a push does to a comment's text, as gdocsync's export says it (fate).
FATES = {'goes': 'a push deletes its text', 'edited': 'a push edits its text'}
# The command running for a review, by the review's name: 'publish' or 'refresh'; and the lock it is read
# and written under.
jobs = {}
jobs_lock = threading.Lock()


def opened(review):
    """The source of a review whose record is a review of Google Docs; None for another's."""
    info = info_of(review.record)
    return Source(review, info) if info else None


def info_of(record):
    """What the review in the record is of: gdocs.json, {repo (the export), base (its google commit), title,
    owner, publish, refresh, updated, seen (the export as last read), said (how the last command went)};
    None for another kind's record."""
    info = redpen.read_json(record / 'gdocs.json', None)
    return info if isinstance(info, dict) and all(isinstance(info.get(n), str) for n in ('repo', 'base')) else None


def records():
    return [(place.parent, info) for place in sorted(redpen.store.glob('*/gdocs.json'))
            for info in [info_of(place.parent)] if info]


def owned_by(session):
    """The reviews of Google Docs made from the session: their comments reach it as its own do."""
    return [folder.name for folder, info in records() if info.get('owner') == session]


def gdocs_review(export, publish, refresh, owner):
    """Makes the review of the export's Google Docs against their Markdown, or brings the one there is up to
    the export as it is now. publish and refresh are the commands Publish and ↻ Google Docs run; one not
    given is kept from an earlier run. owner is the session its comments reach. Returns the record's name."""
    top = pathlib.Path(export).resolve()
    if google_commit(top) is None:
        raise redpen.Refusal(404, f'{top}: not an export of gdocsync (no tag google).')
    name = f"gdocs-{re.sub(r'[^A-Za-z0-9_-]', '_', top.name)}-{redpen.sha(str(top).encode())[:6]}"
    record = redpen.store / name
    info = {**(info_of(record) or {}), 'repo': str(top), 'title': f"Google Docs vs Markdown · {top.name.removesuffix('-google')}",
            'owner': owner, 'updated': redpen.now(), **{n: v for n, v in (('publish', publish), ('refresh', refresh)) if v}}
    (record / 'files').mkdir(parents=True, exist_ok=True)
    reread(record, info)
    return name


def google_commit(top):
    found = redpen.git(top, 'rev-parse', '--verify', '--quiet', 'google^{commit}')
    return found.decode().strip() if found else None


def reread(record, info):
    """Reads the export into the record as it is now, its Google Docs' text the base: each doc whose Markdown
    differs from its Google Doc's text, or that the record had (plugins/revisions.py's read())."""
    top = pathlib.Path(info['repo'])
    info = {**info, 'base': google_commit(top) or info.get('base'), 'seen': signature(top)}
    redpen.KINDS['revisions'].read(record, info, names=docs(top, info['base']), newer=lambda name: redpen.read_bytes(top / name))
    redpen.write_atomic(record / 'gdocs.json', json.dumps(info, indent=1, ensure_ascii=False).encode())


def docs(top, base):
    """The export's docs: those its Google Docs' text has, and those docs.json lists."""
    listed = redpen.git(top, 'ls-tree', '-r', '-z', '--name-only', base) or b''
    names = {os.fsdecode(name) for name in listed.split(b'\0') if name.endswith(b'.md')}
    for doc in redpen.read_json(top / 'docs.json', []) or []:
        if isinstance(doc, dict) and isinstance(doc.get('file'), str):
            names.add(doc['file'])
    return sorted(names)


def signature(top):
    """The export as it is now: its Google Docs' commit and each of its files' size and time."""
    files = sorted((place.name, place.stat().st_size, place.stat().st_mtime_ns) for place in top.iterdir() if place.is_file())
    return json.loads(json.dumps([google_commit(top), files]))


def quoted_lines(lines, quote):
    """The lines [first, last] (from 1) of a text as gdocsync's export writes it, a paragraph a line with
    Markdown's marks escaped, that a comment's quote reads in, a paragraph of it a line, in order; None
    where it reads nowhere (edited since the comment was made)."""
    plain = [' '.join(re.sub(r'\\(.)', r'\1', line).split()) for line in lines]
    parts = [' '.join(part.split()) for part in quote.split('\n') if part.strip()]
    for first, line in enumerate(plain if parts else []):
        if parts[0] not in line:
            continue
        last = first
        for part in parts[1:]:
            last = next((at for at in range(last + 1, len(plain)) if part in plain[at]), None)
            if last is None:
                break
        if last is not None:
            return first + 1, last + 1
    return None


class Source:
    """What a review of Google Docs is, for the review page: each doc's Markdown is its newer text, kept in
    the record; Accept marks a change to publish; there is nothing to reject into nor to commit."""
    kind = 'gdocs'
    asks_at_turn_end = False
    drafts_with_overview = False
    keeps_outline_with_edits = False
    can_reject = False
    can_commit = False
    whose_changes = 'the changes they accepted,'
    nothing_to_commit = 'A review of Google Docs publishes what you accepted: it has nothing to commit.'
    before_words = ' in the Google Doc'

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
        """The Markdown's text, as the record keeps it."""
        return self.review.record / 'head' / key

    def other_text(self, path, name):
        """A file the review has no change in: the Google Docs' text in orig, else the export's own."""
        relative = os.path.relpath(path, self.of['repo'])
        if relative.startswith('..'):
            return None
        return redpen.checked_out(pathlib.Path(self.of['repo']), self.of['base'], relative) if name == 'orig' else redpen.read_bytes(pathlib.Path(path))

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

    def accepted(self):
        """The docs with accepted changes, [(name, the Google Doc's text with them taken in)]."""
        record, out = self.review.record, []
        for entry in sorted((record / 'files').glob('*.json')):
            file = redpen.read_json(entry)
            orig, base = (redpen.read_bytes(record / folder / entry.stem) for folder in ('review/orig', 'base'))
            if isinstance(file, dict) and isinstance(file.get('path'), str) and base is not None and base != orig:
                out.append((os.path.relpath(file['path'], self.of['repo']), base))
        return out

    def listing_extra(self):
        """A git review's, with nothing to reject into nor to commit, and no work tree to list; and what
        Publish and ↻ Google Docs can do: how many docs have accepted changes, whether there are commands
        for them, the one running, and how the last one went."""
        with jobs_lock:
            busy = jobs.get(self.review.session)
        return {'isGit': True, 'canReject': False, 'canCommit': False, 'hasTree': False,
                'gdocs': {'toPublish': len(self.accepted()), 'canPublish': bool(self.of.get('publish')),
                          'canRefresh': bool(self.of.get('refresh')), 'busy': busy, 'said': self.of.get('said')}}

    def changes_named(self):
        return f"what a push would change in the Google Docs of {pathlib.Path(self.of['repo']).name.removesuffix('-google')}"

    def diff_hint(self):
        return f" (`git -C {self.of['repo']} diff google`)"

    def is_outline_old(self, outline):
        return redpen.KINDS['git'].Source.is_outline_old(self, outline)

    def commit_asked(self):
        return ''

    def note_commit_ask(self, moment):
        pass

    def after_commit(self):
        pass

    def set_scope(self, paths, docs):
        return redpen.KINDS['revisions'].Source.set_scope(self, paths, docs)

    def scope_said(self, kept, docs):
        return redpen.KINDS['revisions'].Source.scope_said(self, kept, docs)

    def delivery(self):
        return None

    def keep_comment(self, comment, body):
        return False

    def drop_comment(self, comment_id):
        return False

    def threads(self):
        """The docs' open comments in their Google Docs, read only, as the page shows threads: each on the
        lines it quotes in the Google Doc's text, shown on the Markdown's where they read the same there;
        one whose quote reads nowhere now, on the whole doc. Each with its replies, a way to it in the
        Google Doc, and what a push does to its text (note). From the export's comments.json; a doc the
        review has no change in shows none."""
        top, record = pathlib.Path(self.of['repo']), self.review.record
        notes = redpen.read_json(top / 'comments.json', {})
        out = []
        for name, said in sorted(notes.items() if isinstance(notes, dict) else []):
            path = str(top / name)
            k = redpen.key(path)
            if not isinstance(said, list) or not (record / 'files' / f'{k}.json').exists():
                continue
            orig, newer = redpen.read_bytes(record / 'review/orig' / k), redpen.read_bytes(record / 'head' / k)
            lines = (orig or b'').decode('utf-8', 'replace').split('\n')
            for index, comment in enumerate(c for c in said if isinstance(c, dict)):
                found = quoted_lines(lines, comment.get('quote') or '')
                place = (redpen.KINDS['revisions'].on_newer(orig, newer, *found) if found
                         else {'side': 'disk', 'start': 1, 'end': 1, 'isFile': True})
                note = FATES.get(comment.get('fate')) or (None if found else 'its text reads otherwise now')
                said_id = (comment.get('url') or '').partition('disco=')[2] or f'{name}#{index}'
                time = comment.get('time') or comment.get('date')
                out.append({'key': k, 'path': path, **place, 'quote': '\n'.join(lines[found[0] - 1:found[1]]) if found else '',
                            'id': f'gd-{said_id}', 'origin': 'Google Docs', 'url': comment.get('url'), **({'note': note} if note else {}),
                            'entries': [{'id': f'gd-{said_id}', 'by': 'gdocs', 'author': comment.get('author') or '?', 'time': time,
                                         'text': comment.get('text') or '', 'url': comment.get('url')},
                                        *({'id': f'gd-{said_id}-{at}', 'by': 'gdocs', 'author': reply.get('author') or '?',
                                           'time': reply.get('time') or time, 'text': reply.get('text') or ''}
                                          for at, reply in enumerate(r for r in comment.get('replies') or [] if isinstance(r, dict)))]})
        return out

    def publish(self, lock):
        """Publishes each doc's accepted changes behind the page: --publish, {file} the doc's name and {target}
        a file holding its baseline. Returns {running}."""
        if not self.of.get('publish'):
            raise redpen.Refusal(409, "This review has no --publish command: gdocsync's browse gives it one.")
        with lock:
            accepted = self.accepted()
        if not accepted:
            raise redpen.Refusal(409, 'Nothing is accepted to publish.')
        steps = []
        for name, text in accepted:
            target = self.review.record / 'publish' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            redpen.write_atomic(target, text)
            steps.append((name, self.of['publish'].replace('{file}', shlex.quote(name)).replace('{target}', shlex.quote(str(target))), target))
        return self.run('publish', steps, lock)

    def refresh(self, lock):
        """Reads the Google Docs again behind the page: --refresh, gdocsync's export. Returns {running}."""
        if not self.of.get('refresh'):
            raise redpen.Refusal(409, "This review has no --refresh command: gdocsync's browse gives it one.")
        return self.run('refresh', [(None, self.of['refresh'], None)], lock)

    def run(self, what, steps, lock):
        """Runs the steps' commands one after another in a thread, stopping at one that fails; then reads the
        export again and keeps how it went (said: {time, what, done, error}) for the page to say."""
        session, record = self.review.session, self.review.record
        with jobs_lock:
            if session in jobs:
                raise redpen.Refusal(409, f"Still {'publishing' if jobs[session] == 'publish' else 'reading the Google Docs'}.")
            jobs[session] = what

        def go():
            done, error = [], None
            try:
                for name, command, target in steps:
                    ran = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=900)
                    if ran.returncode:
                        printed = (ran.stdout + ran.stderr).strip().splitlines()
                        error = (f'{name}: ' if name else '') + (printed[-1] if printed else f'exit {ran.returncode}')[:300]
                        break
                    done.append(name)
                    if target:
                        target.unlink(missing_ok=True)
            except (OSError, subprocess.TimeoutExpired) as e:
                error = str(e)[:300]
            finally:
                try:
                    with lock:
                        info = info_of(record) or self.of
                        reread(record, {**info, 'said': {'time': redpen.now(), 'what': what, 'done': [n for n in done if n], 'error': error}})
                except redpen.Refusal:
                    pass
                with jobs_lock:
                    jobs.pop(session, None)

        threading.Thread(target=go, daemon=True).start()
        return {'running': what}

    def on_page_load(self, lock):
        """The export changed since the review read it (an export ran elsewhere): it is read again."""
        with jobs_lock:
            if self.review.session in jobs:
                return
        with lock:
            info = info_of(self.review.record)
            if info and info.get('seen') != signature(pathlib.Path(info['repo'])):
                reread(self.review.record, info)

    def on_poll(self, lock):
        pass
