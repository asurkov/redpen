"""A closed round of a session's review: what one commit took of the session's changes, to read. A commit
closes a round (plugins/session.py's checkpoint()), and its entries in the session's journal hold each
file's text before and the committed one. The round's page reads a record made of them when it is first
asked for (made()), ~/.redpen/code/round-<session>-<id>/, of a revisions review's shape, round.json in
place of revisions.json: a file's text before is its orig and its baseline, the committed one is kept in
head/<key>, where the page reads the newer text. So the page shows each file's whole change, nothing
accepted and nothing to do to it: no Accept, no Reject, no Commit (is_read_only). A comment on it reaches
the session, whose answer is an edit in its current round. The index does not list a round: its session's
page leads to it.

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import json, os, pathlib, re

KIND = 'round'
ORDER = 15


def opened(review):
    """The source of a review whose record is a closed round; None for another's."""
    info = info_of(review.record)
    return Source(review, info) if info else None


def info_of(record):
    """What the review in the record is of: round.json, {session, group, commit, subject, title, of (the
    session's title), owner, updated}; None for another kind's record."""
    info = redpen.read_json(record / 'round.json', None)
    return info if isinstance(info, dict) and all(isinstance(info.get(n), str) for n in ('session', 'group', 'commit')) else None


def records():
    """None for the index: a round is reached from its session's page."""
    return []


def owned_by(session):
    """The session's rounds that have a record: their comments reach it as its own do."""
    return [place.parent.name for place in sorted(redpen.store.glob(f'round-{session}-*/round.json')) if info_of(place.parent)]


def rounds(review):
    """The rounds of a session's review that commits closed, the oldest first: [{id, commit, time, keys,
    subject}], each a commit's entries in the journal that moved a file's text before the session (keys:
    those files), not undone; nor of a commit HEAD left behind (isGone), nor of HEAD moved back (isMoved)."""
    found = {}
    for entry in review.journal():
        if entry.get('commit') and entry.get('group') and entry.get('target') == 'orig' and not entry['isUndone'] \
                and not entry.get('isGone') and not entry.get('isMoved'):
            each = found.setdefault(entry['group'], {'id': entry['group'], 'commit': entry['commit'], 'time': entry['time'],
                                                     'keys': set(), 'subject': ''})
            each['keys'].add(entry['key'])
            each['subject'] = each['subject'] or subject_of(entry['commit'], entry['path'])
    return sorted(found.values(), key=lambda each: each['time'])


def round_of(found, key, time):
    """The round that what was said or done of a file in the session's review went with: the first one
    closed after it that took the file, its id; None while no round took it since, the current one's."""
    if not key:
        return None
    return next((each['id'] for each in found if each['time'] > str(time) and key in each['keys']), None)


def thread_round(found, thread):
    """The round a thread of the session's review went with, by the file it is on and when it began."""
    return round_of(found, thread.get('key'), thread['entries'][0].get('time') if thread.get('entries') else '')


def closed(review):
    """The closed rounds as the page lists them, the newest first: [{id, commit, subject, files, time,
    threads}], threads how many open ones went with it or were made on its page."""
    found = rounds(review)
    went = [thread_round(found, thread) for thread in review.threads()]
    listed = []
    for each in reversed(found):
        own = 0
        record = redpen.store / record_name(review.session, each['id'])
        if info_of(record):
            try:
                own = len(redpen.Review(record.name).threads())
            except redpen.Refusal:
                pass
        listed.append({'id': each['id'], 'commit': each['commit'], 'subject': each['subject'], 'files': len(each['keys']),
                       'time': each['time'], 'threads': went.count(each['id']) + own})
    return listed


def history(review, group=None):
    """The session's History as a round's page shows it: what was accepted, rejected and unaccepted of the
    files in the round they went with (round_of()), the newest first. The current round's (group None):
    with the line of each commit that closed a round, saying which (round), to open it. A closed round's:
    with its own commit's line, and nothing to undo."""
    found = rounds(review)
    ids = {each['id'] for each in found}
    shown = []
    for entry in review.journal_shown():
        if entry.get('commit') and entry.get('group') in ids:
            # A round's own line: in the current round's History, to open it, and in its own.
            if group is None:
                shown.append({**entry, 'round': entry['group']})
            elif entry['group'] == group:
                shown.append({**entry, 'canFlip': False})
        elif round_of(found, entry.get('key'), entry.get('time')) == group:
            # Anything else, a commit's line of before rounds too: with the round that took its file since.
            shown.append(entry if group is None else {**entry, 'canFlip': False})
    return shown


def record_name(session, group):
    return f"round-{session}-{group.split('-', 1)[1]}"


subjects = {}


def subject_of(commit, path):
    """The commit's subject, asked of the repository the file is in; '' where that has no such commit."""
    top = redpen.repository_top(redpen.existing_folder(path))
    if not top:
        return ''
    if (top, commit) not in subjects:
        if len(subjects) > 500:
            subjects.clear()
        subjects[top, commit] = (redpen.git(top, 'log', '-1', '--format=%s', commit, '--') or b'').decode().strip()
    return subjects[top, commit]


def made(review, group):
    """The record of the round a commit closed in the session's review, made of the journal's entries of
    it unless it is there; its name. Refused for a round undone, or none."""
    if not isinstance(group, str) or not re.fullmatch(r'commit-[0-9a-f]+', group):
        raise redpen.Refusal(400, 'No such round.')
    found = next((each for each in rounds(review) if each['id'] == group), None)
    if not found:
        raise redpen.Refusal(404, 'No such round: its commit was undone in History, or it closed none.')
    name = record_name(review.session, group)
    record = redpen.store / name
    entries = [entry for entry in review.journal() if entry.get('group') == group and entry.get('target') == 'orig']
    # Made of these entries as they read: an amended commit's round is made anew.
    stamp = redpen.sha(json.dumps([[entry['id'], entry['commit'], entry['after']] for entry in entries]).encode())
    if (info_of(record) or {}).get('made') == stamp:
        return name
    (record / 'files').mkdir(parents=True, exist_ok=True)
    for stale in (record / 'files').glob('*.json'):
        if stale.stem not in found['keys']:
            stale.unlink()
    for entry in entries:
        texts = [None if entry[side] == '-' else redpen.read_bytes(review.folder / 'blobs' / entry[side]) for side in ('before', 'after')]
        if any(text is None and entry[side] != '-' for text, side in zip(texts, ('before', 'after'))):
            continue
        key = entry['key']
        places = {'orig': record / 'review/orig' / key, 'none': record / 'review/orig' / f'{key}.none',
                  'base': record / 'base' / key, 'head': record / 'head' / key}
        for target, data in ((places['orig'], texts[0]), (places['base'], texts[0]), (places['head'], texts[1])):
            if data is None:
                target.unlink(missing_ok=True)
            else:
                redpen.write_atomic(target, data)
        if texts[0] is None:
            redpen.write_atomic(places['none'], b'')
        # Its executable bit before and as committed: what the round's entry moved, else as the session keeps it.
        kept = (redpen.read_json(review.record / 'files' / f'{key}.json') or {}).get('executable') or {}
        before, after = entry.get('executable') or [bool(kept.get('orig'))] * 2
        if texts[1] is not None:
            os.chmod(places['head'], 0o755 if after else 0o644)
        redpen.write_atomic(record / 'files' / f'{key}.json', json.dumps(
            {'path': entry['path'], 'new': texts[0] is None, 'executable': {'orig': bool(before), 'base': bool(before)}}).encode())
    # The overview as it read when the commit closed the round, cut to its files (checkpoint() kept it).
    outline = redpen.read_json(review.folder / 'rounds' / group / 'outline.json', None)
    if isinstance(outline, dict) and not (record / 'review/outline.json').exists():
        redpen.write_atomic(record / 'review/outline.json', json.dumps(outline, indent=1).encode())
    title = redpen.info_of(review.record).get('title') or 'Claude session'
    info = {'session': review.session, 'group': group, 'commit': found['commit'], 'subject': found['subject'], 'made': stamp,
            'title': f"{title}: {found['commit']} {found['subject']}".strip(), 'of': title, 'owner': review.session,
            'updated': found['time']}
    redpen.write_atomic(record / 'round.json', json.dumps(info, indent=1).encode())
    return name


class Source:
    """What a closed round is, for the review page: the committed text is its newer one, kept in the record;
    nothing in it is to accept, reject or commit."""
    kind = 'round'
    asks_at_turn_end = False
    drafts_with_overview = False
    keeps_outline_with_edits = False
    can_reject = False
    can_commit = False
    is_read_only = True
    whose_changes = 'the changes of the round,'
    nothing_to_commit = 'A closed round has nothing to commit: a commit closed it.'
    before_words = ' before the round'

    def __init__(self, review, info):
        self.review = review
        self.of = info

    def info(self):
        return self.of

    def reached_session(self):
        return self.of['session']

    def top(self):
        """None: the page's tree starts where the round's files are (Review.top())."""
        return None

    def disk_place(self, key, file):
        """The committed text, as the record keeps it."""
        return self.review.record / 'head' / key

    def other_text(self, path, name):
        """A file the round has no change in: as it is on disk now."""
        return redpen.read_bytes(pathlib.Path(path))

    def is_other(self, path):
        return redpen.is_other(path)

    def is_edited_elsewhere(self, key, file, disk, disk_signature):
        return False

    def take_others_changes(self):
        pass

    def checkpoint(self):
        return None

    def follow_write(self, key, file, place):
        pass

    def listing_extra(self):
        """Nothing to do to it; the round it is of, and its session's rounds, for the page's way between them."""
        try:
            rounds = closed(redpen.Review(self.of['session']))
        except redpen.Refusal:
            rounds = []
        return {'isGit': False, 'canReject': False, 'canCommit': False, 'hasTree': False, 'isReadOnly': True,
                'round': {'id': self.of['group'], 'commit': self.of['commit'], 'subject': self.of.get('subject') or '',
                          'session': self.of['session'], 'of': self.of.get('of') or ''},
                'rounds': rounds}

    def changes_named(self):
        return f"the changes of the session that the commit {self.of['commit']} took"

    def diff_hint(self):
        return ''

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
        raise redpen.Refusal(400, 'A closed round shows what its commit took, all of it.')

    def scope_said(self, kept, docs):
        return ''

    def delivery(self):
        """Its comments reach the session (None: the channel says when)."""
        return None

    def keep_comment(self, comment, body):
        return False

    def drop_comment(self, comment_id):
        return False

    def threads(self):
        """The threads of the session's review that went with the round: begun on a file before the commit
        took it. Their replies and their resolving go to the session's review (forwarded())."""
        try:
            review = redpen.Review(self.of['session'])
        except redpen.Refusal:
            return []
        found = rounds(review)
        return [thread for thread in review.threads() if thread_round(found, thread) == self.of['group']]

    def forwarded(self, what, body):
        """The session's review, where a reply in one of its threads, that thread's resolving, or the taking
        back or the rewording of such a reply goes; None for what is the round's own."""
        own = self.review
        if what == 'comment' and body.get('thread') and not any(thread['id'] == body['thread'] for thread in own.threads()) \
                or what == 'resolve' and not any(thread['id'] == body.get('id') for thread in own.threads()) \
                or what in ('uncomment', 'edit-comment') and not any(comment.get('id') == body.get('id') for comment in own.comments()):
            return redpen.Review(self.of['session'])
        return None

    def on_page_load(self, lock):
        pass

    def on_poll(self, lock):
        pass
