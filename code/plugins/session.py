"""A session's review: the files a Claude Code (or Codex) session edited, as redpen's recorder keeps them in
~/.redpen/code/<session>/ (session.json, files/, base/, after/), each with its text before the session.
The kind of review every record is that no other kind takes (ORDER, last).

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import datetime, json, os, pathlib, time

KIND = 'session'
ORDER = 100
# A HEAD moved by more commits than this closes one round, not one by commit.
stepped_commits = 20
# What review/rounded says once the files committed as they read were taken out of the review: a mark that
# says otherwise is of a look that missed some (a file whose folder went with it had no work tree found; the
# old place of a file a commit moved was not among the files git said the commit changed).
rounded_as = b'3'


def opened(review):
    """The source of any review no other kind took: a session's."""
    return Source(review)


def info_of(record):
    """What the review in the record is of: its session.json, {title, updated, agent, ...}."""
    return redpen.read_json(record / 'session.json', {})


def records():
    """The sessions' records, each with its session.json."""
    return [(place.parent, redpen.read_json(place, {})) for place in sorted(redpen.store.glob('*/session.json'))]


def owned_by(session):
    """A session owns no other review."""
    return []


class Source:
    """What a session's review is, for the review page: its changes are the session's own, its comments
    reach the session, a commit of them counts as accepted (checkpoint()), and a change of someone
    else's to a file of it is taken in as theirs (take_others_changes())."""
    kind = 'session'
    # The overview is asked for at the end of a turn that edited too, and drafts the commit message with it.
    asks_at_turn_end = True
    drafts_with_overview = True
    keeps_outline_with_edits = True
    whose_changes = 'the changes of yours they accepted,'
    nothing_to_commit = "Nothing of the session's is to commit there now."
    before_words = ' before your edits'
    # Reject writes into the work tree; Commit commits it.
    can_reject = True
    can_commit = True

    def __init__(self, review):
        self.review = review

    def info(self):
        return redpen.read_json(self.review.record / 'session.json', {})

    def reached_session(self):
        return self.review.session

    def top(self):
        """None: the page's tree starts at the repository its files are in (Review.top())."""
        return None

    def disk_place(self, key, file):
        return pathlib.Path(file['path'])

    def other_text(self, path, name):
        """A file the review has no change in, as every text of it reads: as it is on disk."""
        return redpen.read_bytes(pathlib.Path(path))

    def is_other(self, path):
        """Claude Code's own files and temporary ones are not the work's."""
        return redpen.is_other(path)

    def follow_write(self, key, file, place):
        """What the review writes is not someone else's change: the session's hash follows it."""
        review = self.review
        if (review.record / 'after' / key).exists():
            redpen.write_atomic(review.record / 'after' / key, redpen.sha(review.read(file, 'disk', place)).encode())

    def listing_extra(self):
        """A session's own: and the rounds its commits closed, each with a page of its own (plugins/round.py)."""
        kind = redpen.KINDS['round']
        found = kind.rounds(self.review)
        return {'isGit': False, 'canReject': True, 'canCommit': True, 'hasTree': True, 'rebased': None,
                'rounds': kind.closed(self.review),
                # The current round's threads: one begun on a file before a commit took it went with that round.
                'threads': [thread for thread in self.review.threads() if not kind.thread_round(found, thread)]}

    def changes_named(self):
        return 'your changes'

    def diff_hint(self):
        return ''

    def note_commit_ask(self, moment):
        """Its own mod sees the ask in its own record (review/commit-ask.json)."""

    def after_commit(self):
        """A commit counts as accepted at the next look (checkpoint())."""

    def scope_said(self, kept, docs):
        return (f"The review shows {len(kept)} file{'s' if len(kept) != 1 else ''} of the session's." if kept else
                "The review shows the session's whole work.")

    def threads(self):
        """Threads the review adds to its own: none."""
        return []

    def delivery(self):
        """Its comments reach the session, when the channel says (None)."""
        return None

    def keep_comment(self, comment, body):
        """Its comments are the review's own, kept to be sent: it keeps none itself."""
        return False

    def drop_comment(self, comment_id):
        return False

    def on_page_load(self, lock):
        pass

    def on_poll(self, lock):
        pass

    def is_edited_elsewhere(self, key, file, disk, disk_signature):
        """Whether a session's file was changed by someone or something else since the session's last
        edit to it: now, or before an edit of the session's since (marked so by the recorder)."""
        review = self.review
        if (review.record / 'outside' / key).exists():
            return True
        try:
            after = (review.record / 'after' / key).read_text()
        except OSError:
            return False
        return review.disk_hash(file, disk, disk_signature) != after

    def take_others_changes(self):
        """Of a session's review, a file with nothing of the session's left to review: the text its last
        edit left (after/) is its baseline (all accepted), HEAD's (committed), or the one it was when
        others' changes were taken before (review/taken/), the session not having edited it since. A change
        since is someone else's (another session's, the user's), each time: the file's text now becomes its
        baseline. Not in History, as nothing of the session's is to undo; it says edited elsewhere. Not while
        a shell command of the session's runs (is_command_running()): what it writes is the session's, which
        the recorder says only as the command ends."""
        review = self.review
        if self.is_command_running():
            return
        heads = {}
        for key, file, places, signatures in review.rows():
            try:
                after = (review.record / 'after' / key).read_text()
            except OSError:
                continue
            disk = review.disk_hash(file, places['disk'], signatures['disk'])
            base = redpen.hashed(places['base'], signatures['base'])
            if disk == after or base == disk:
                continue
            taken = review.folder / 'taken' / key
            if base == after or (redpen.read_bytes(taken) or b'').decode() == after or review.head_hash(file, heads) == after:
                review.write(key, file, 'base', review.read(file, 'disk', places['disk']))
                redpen.write_atomic(taken, after.encode())

    def is_command_running(self):
        """Whether a shell command of the session's runs now, by the mark the recorder keeps of one from its
        start to its end (pending/shell-*.json); a mark older than the recorder's stale_hours is of a command
        cut short."""
        stale = redpen.recorder().stale_hours * 3600
        for staged in (self.review.record / 'pending').glob('shell-*.json'):
            if time.time() - ((redpen.read_json(staged) or {}).get('time') or 0) < stale:
                return True
        return False

    def checkpoint(self):
        """Of a session's review, a commit closes a round: what it took of the session's changes leaves the
        review. For each work tree the record's files are in, the HEAD seen last is kept (review/heads.json),
        and where it moved since, commit by commit (commits_between()), each file of the record a commit
        touched gets the committed text as its baseline and as its text before the session (its orig), as
        one History entry by commit, which Undo takes back. So a file committed as it reads has no change
        left and shows no more, and one committed in part keeps what the commit left, measured from it.
        The first look at a work tree, and once each record's first look since redpen does so, take only a
        file whose text is HEAD's though its baseline is not: committed as it is before HEAD was kept
        (review/settled marks that once). So a part accepted is never taken back to an older commit. Once
        too (review/rounded), the files committed as they read before a commit closed a round are taken out
        of the review as one. With a round go the agents' own files all accepted (others_settled()), which
        no commit takes. A file committed as it reads is no more edited elsewhere: whatever changed it is
        in the commit. A commit of someone else's change to a file the session has no change in closes no
        round of it: the file follows the commit, with nothing in History. The overview goes with the round
        (outline_with_round()), and keeps no block the commit left no change in; once too (review/outline-cut),
        one that commits before that left theirs in is cut so. Where HEAD moved off its
        commits (an amend, a rebase, a reset), the rounds follow them (follow_rewrite()): a round of a commit
        made anew is that commit's, and takes what an amend changed; what moved the files otherwise is one
        History entry and no round (isMoved). Returns the newest entry, or None."""
        review = self.review
        place = review.folder / 'heads.json'
        seen = redpen.read_json(place, {})
        settled_mark, rounded_mark = review.folder / 'settled', review.folder / 'rounded'
        # Rounded anew where the mark is of a look that missed files (rounded_as: one whose folder went with it).
        is_settling, is_rounding = not settled_mark.exists(), redpen.read_bytes(rounded_mark) != rounded_as
        trees = {}
        for key, file in review.entries():
            # A deleted file's folder may be gone with it: its work tree is the nearest folder's that is there.
            top = None if file.get('link') else redpen.repository_top(redpen.existing_folder(file['path']))
            if top:
                trees.setdefault(top, []).append((key, file))
        # The rounds to close, oldest first: [commit, [(key, the committed text)], whether HEAD moved on to it].
        heads, steps = {}, []
        for top, files in trees.items():
            head = (redpen.git(top, 'rev-parse', 'HEAD') or b'').decode().strip()
            if not head:
                continue
            heads[top] = head
            if seen.get(top) and seen[top] != head:
                is_forward = redpen.git(top, 'merge-base', '--is-ancestor', seen[top], head) is not None
                if not is_forward:
                    self.follow_rewrite(top, {key for key, _ in files}, head)
                for commit, touched in self.commits_between(top, seen[top], head):
                    taken = [(key, redpen.committed_text(top, commit, os.path.relpath(file['path'], top)))
                             for key, file in files if os.path.relpath(file['path'], top) in touched]
                    if taken:
                        steps.append([commit, taken, is_forward])
            if is_settling or is_rounding or not seen.get(top):
                # Each with the commit that took it, the last to change it, oldest first.
                paths = dict(files)
                took = {}
                for key, text in self.committed_as_is(top, head, files, is_rounding):
                    name = os.path.relpath(paths[key]['path'], top)
                    last = (redpen.git(top, 'log', '-1', '--format=%H %ct', head, '--', name) or b'').decode().split()
                    commit, when = (last[0], int(last[1])) if len(last) == 2 else (head, 0)
                    took.setdefault((when, commit), []).append((key, text))
                for (when, commit), as_is in sorted(took.items()):
                    step = next((step for step in steps if step[0] == commit), None)
                    if step:
                        step[1].extend(as_is)
                    else:
                        steps.append([commit, as_is, True])
        if steps:
            self.release_landed_scope(steps)
        newest = None
        closing = [index for index, step in enumerate(steps) if step[2]]
        for index, (commit, taken, is_forward) in enumerate(steps):
            if closing and index == closing[-1]:
                taken = taken + self.others_settled({key for key, _ in taken})
            # What the commit changes of the record: a baseline, a text before the session, or both.
            todo = []
            for key, text in dict(taken).items():
                file = review.file(key)
                places = review.places(key, file)
                base, orig = redpen.read_bytes(places['base']), redpen.read_bytes(places['orig'])
                if base == text and orig == text:
                    continue
                left = self.left(key)
                if is_forward and base == orig and left and (
                        left == redpen.sha(orig) or left == (redpen.read_bytes(review.folder / 'taken' / key) or b'').decode()):
                    # Nothing of the session's is in the file: its last edit left the text the round began
                    # with, or one a commit took since (review/taken/). The commit took someone else's
                    # change, which the file follows, in no round.
                    for target in ('base', 'orig'):
                        review.write(key, file, target, text)
                    continue
                todo.append((key, file, base, orig, text))
            if not todo:
                continue
            # HEAD moved off where it was (not is_forward) to a commit with no round: no round, the files moved
            # with HEAD.
            journal = review.journal()
            # The round of this commit, where there is one already: of an amend (follow_rewrite() found it one,
            # and it takes the amend's changes), or of a commit a file is found late to have been taken by.
            amended = next(
                (entry['group'] for entry in journal if entry.get('commit') == commit[:10] and entry.get('group')
                 and entry.get('target') == 'orig' and not entry['isUndone'] and not entry.get('isGone')
                 and not entry.get('isMoved')), None)
            group = amended or f'commit-{time.time_ns():x}'
            marks = {'commit': commit[:10], 'files': len(todo), **({} if is_forward or amended else {'isMoved': True})}
            members = {(entry['key'], entry['target']): entry['id'] for entry in journal if entry.get('group') == amended} if amended else {}
            for target in ('base', 'orig'):
                for key, file, base, orig, text in todo:
                    if (base if target == 'base' else orig) == text:
                        continue
                    if (key, target) in members:
                        review.amended(members[key, target], text)
                    elif target == 'base':
                        review.applied(key, file, 'accept', None, base, text, group, marks)
                    else:
                        review.closed(key, text, group, marks)
            whole = {key for key, file, base, orig, text in todo if redpen.read_bytes(pathlib.Path(file['path'])) == text}
            for key in set() if is_forward else {key for key, *_ in todo}:
                # HEAD moved back: what a commit took of the file is the session's to commit again.
                (review.folder / 'taken' / key).unlink(missing_ok=True)
            if is_forward:
                for key in whole:
                    (review.record / 'outside' / key).unlink(missing_ok=True)
                    # Nothing of the session's is left in it, till its next edit (take_others_changes() too).
                    if self.left(key):
                        redpen.write_atomic(review.folder / 'taken' / key, self.left(key).encode())
                self.outline_with_round(group, {key for key, *_ in todo})
            entries = self.counted(group)
            newest = redpen.shown_entry(entries[0], entries) if entries else newest
        if any(seen.get(top) != head for top, head in heads.items()):
            redpen.write_atomic(place, json.dumps({**seen, **heads}, indent=1).encode())
        for mark, is_new, said in ((settled_mark, is_settling, b''), (rounded_mark, is_rounding, rounded_as)):
            if is_new:
                redpen.write_atomic(mark, said)
        # Once: the one round a review of before rounds dropped its committed files as, by its commits.
        if not (review.folder / 'split').exists():
            self.split_rounds()
            redpen.write_atomic(review.folder / 'split', b'')
        # Once: the overview of a review whose commits left their blocks in it (one the session's edits had
        # made old was not cut), cut now.
        if not (review.folder / 'outline-cut').exists():
            self.cut_outline(review.folder / 'outline-before-cut.json')
            redpen.write_atomic(review.folder / 'outline-cut', b'')
        return newest

    def split_rounds(self):
        """Makes the one round a review of before rounds dropped its committed files as (review/rounded) the
        rounds its commits would have closed, once (review/split). Before rounds, a commit that took
        something not accepted yet left a line in the journal, "Committed in <sha>", with each file's text
        as committed. Each such line becomes a round: of each of its files, from the text before (the
        session's, or the line's before it) to the one it committed; and the round that held the file keeps
        what its own commit took after the last of them, or lets the file go where that is nothing. A commit
        that left no line (all it took was accepted already) stays part of that round. The journal as it
        was is kept beside it (journal-before-split.json)."""
        review = self.review
        journal = review.journal()
        found = redpen.KINDS['round'].rounds(review)
        ids = {each['id'] for each in found}
        # The commits' lines of before rounds, by file, the oldest first.
        lines = {}
        for entry in journal:
            if entry.get('commit') and entry.get('group') and entry['group'] not in ids and entry.get('target') == 'base' \
                    and not entry['isUndone'] and not entry.get('isGone') and not entry.get('isMoved'):
                lines.setdefault(entry['key'], []).append(entry)
        # merged: a line of the round's own commit is that round's, not one beside it.
        made, gone, changed, merged = [], [], set(), {}
        for each in found:
            for entry in [entry for entry in journal if entry.get('group') == each['id'] and entry['target'] == 'orig']:
                # The texts by their names among the blobs, their hashes.
                text = entry['before']
                for line in [line for line in lines.get(entry['key'], []) if line['time'] < entry['time']]:
                    lines[entry['key']].remove(line)
                    if line['commit'] == each['commit']:
                        merged[line['group']] = each['id']
                        changed.add(each['id'])
                        continue
                    if line['after'] == text:
                        continue
                    made.append({'id': f'{time.time_ns():x}', 'time': line['time'], 'action': 'accept', 'key': entry['key'],
                                 'path': entry['path'], 'change': None, 'target': 'orig', 'before': text, 'after': line['after'],
                                 'isUndone': False, 'group': line['group'], 'commit': line['commit'], 'files': 0})
                    text = line['after']
                    changed.update((line['group'], each['id']))
                if text == entry['after']:
                    gone.append(entry)
                else:
                    entry['before'] = text
        if not changed:
            return
        redpen.write_atomic(review.folder / 'journal-before-split.json', json.dumps(review.journal(), indent=1).encode())
        journal = [entry for entry in journal if not any(entry is other for other in gone)] + made
        for entry in journal:
            if entry.get('group') in merged:
                entry['group'] = merged[entry['group']]
        journal.sort(key=lambda entry: str(entry.get('time')))
        redpen.write_atomic(review.folder / 'journal.json', json.dumps(journal, indent=1).encode())
        for group in changed:
            self.counted(group)

    def left(self, key):
        """The hash of the text the session's last edit left the file with, as the recorder keeps it; None
        where it kept none."""
        try:
            return (self.review.record / 'after' / key).read_text()
        except OSError:
            return None

    def counted(self, group):
        """The group's entries, each saying how many files the group is of, as History's line does."""
        review = self.review
        journal = review.journal()
        entries = [entry for entry in journal if entry.get('group') == group]
        files = len({entry['key'] for entry in entries})
        if any(entry.get('files') != files for entry in entries):
            for entry in entries:
                entry['files'] = files
            redpen.write_atomic(review.folder / 'journal.json', json.dumps(journal, indent=1).encode())
        return entries

    def follow_rewrite(self, top, keys, head):
        """HEAD moved off where it was, not on from it (an amend, a rebase, a reset): each round of the work
        tree's files whose commit is behind HEAD no more follows it. A commit made anew, found among HEAD's
        last ones by its author, its author's date and its subject, or, its subject changed, HEAD itself
        where that has the commit's parent (an amend): the round is that commit's now (its entries say which
        it was, was). Else the commit is gone, and its round one no more (isGone)."""
        review = self.review
        journal = review.journal()
        rounds = {}
        for entry in journal:
            if entry.get('commit') and entry.get('group') and entry.get('key') in keys and entry.get('target') == 'orig' \
                    and not entry.get('isGone') and not entry.get('isMoved'):
                rounds[entry['group']] = entry['commit']
        lost = {commit for commit in rounds.values() if redpen.git(top, 'merge-base', '--is-ancestor', commit, head) is None}
        if not lost:
            return
        said = lambda *args: (redpen.git(top, 'log', *args) or b'').decode()
        recent = {}
        for line in said('-n', '300', '--format=%H %at %ae %s', head).splitlines():
            commit, _, stamp = line.partition(' ')
            recent.setdefault(stamp, commit)
        parent = lambda commit: said('-1', '--format=%P', commit).split()[:1]
        now = {}
        for commit in lost:
            stamp = said('-1', '--format=%at %ae %s', commit).strip()
            now[commit] = recent.get(stamp) if stamp else None
            if not now[commit] and stamp and parent(commit) == parent(head):
                now[commit] = head
        for entry in journal:
            if entry.get('group') in rounds and rounds[entry['group']] in lost and entry.get('commit') == rounds[entry['group']]:
                if now[entry['commit']]:
                    entry.update(was=entry.get('was') or entry['commit'], commit=now[entry['commit']][:10])
                else:
                    entry['isGone'] = True
        redpen.write_atomic(review.folder / 'journal.json', json.dumps(journal, indent=1).encode())

    def outline_with_round(self, group, taken):
        """The overview goes with the round a commit closes: as it reads, cut to the blocks of the files the
        round took, it is kept for the round's page (review/rounds/<group>/outline.json), unless the
        session's edits made it old; and the session's own keeps no block the commit left no change in
        (cut_outline()), old or not: an update of it is asked about the items it has."""
        review = self.review
        outline = redpen.read_json(review.folder / 'outline.json', None)
        if not isinstance(outline, dict):
            return
        of_round = [{**item, 'blocks': blocks} for item in outline.get('items') or []
                    for blocks in [[block for block in item.get('blocks') or [] if block.get('key') in taken]] if blocks]
        if of_round and not self.is_outline_old(outline):
            redpen.write_atomic(review.folder / 'rounds' / group / 'outline.json',
                                json.dumps({'time': outline.get('time'), 'items': of_round}, indent=1).encode())
        self.cut_outline()

    def cut_outline(self, kept=None):
        """The session's overview keeps no block with no change of the review left in it: one of a file that
        has none now (committed as it reads, say), or whose lines, found in the file, no change touches (the
        part of it a commit took); nor an item left with no block. A block whose lines are gone from a file
        that still has a change stays, for the overview's next update to judge. kept: where the overview as
        it was is kept, if it is cut."""
        review = self.review
        place = review.folder / 'outline.json'
        outline = redpen.read_json(place, None)
        if not isinstance(outline, dict):
            return
        # A moved file's blocks may name its old place: they are the file's at its new one.
        owner = {old: new for new, old in review.moves(review.rows()).items()}
        facts = {}

        def facts_of(key):
            """Whether the file has a change now, and its lines before the session and now, where it has."""
            if key not in facts:
                try:
                    file = review.file(key)
                    places = review.places(key, file)
                    moved = review.move_of(key)
                    if moved:
                        places = review.moved_places(places, review.places(*moved))
                    is_changed = bool(file.get('link')) or \
                        review.read(file, 'orig', places['orig']) != review.read(file, 'disk', places['disk'])
                    facts[key] = (is_changed, review.lines_of(key) if is_changed else None)
                except redpen.Refusal:
                    # A file the record has no more.
                    facts[key] = (False, None)
            return facts[key]

        def has_change(block):
            is_changed, lines = facts_of(owner.get(block.get('key'), block.get('key')))
            if not is_changed or block.get('start') is None or None in (lines['orig'], lines['disk']):
                return is_changed
            span = redpen.located(lines[block['side']], block)
            if span is None:
                return True
            return any(redpen.touches((a1, a2) if block['side'] == 'orig' else (b1, b2), *span)
                       for _, a1, a2, b1, b2 in redpen.changes_between(lines['orig'], lines['disk']))

        items = outline.get('items') or []
        left = [{**item, 'blocks': blocks} for item in items
                for blocks in [[block for block in item.get('blocks') or [] if has_change(block)]]
                if blocks or not item.get('blocks')]
        if left != items:
            if kept:
                redpen.write_atomic(kept, json.dumps(outline, indent=1).encode())
            redpen.write_atomic(place, json.dumps({**outline, 'items': left}, indent=1).encode())

    @staticmethod
    def commits_between(top, old, new):
        """The commits from old to new along the first parents, oldest first, each with the files it changed
        from the one before: [(commit, {name})]. As one step, new with all that changed, where old is not
        behind new (a reset, an amend) or the commits are many."""
        # No renames: a file moved is one gone and one made, each named, as the record has them.
        whole = [(new, set((redpen.git(top, 'diff', '--name-only', '--no-renames', '-z', old, new) or b'').decode().split('\0')) - {''})]
        if redpen.git(top, 'merge-base', '--is-ancestor', old, new) is None:
            return whole
        commits = (redpen.git(top, 'rev-list', '--reverse', '--first-parent', f'{old}..{new}') or b'').decode().split()
        if not commits or commits[-1] != new or len(commits) > stepped_commits:
            return whole
        steps = []
        for before, commit in zip([old] + commits, commits):
            names = set((redpen.git(top, 'diff', '--name-only', '--no-renames', '-z', before, commit) or b'').decode().split('\0')) - {''}
            steps.append((commit, names))
        return steps

    def committed_as_is(self, top, head, files, with_orig=False):
        """Of the record's files in a work tree, each whose text is HEAD's while its baseline is not, a
        deletion too: committed as it is. with_orig: or while its text before the session is not, a file a
        commit took before commits closed rounds. [(key, HEAD's text)]"""
        review = self.review
        found = []
        for key, file in files:
            now_text = redpen.committed_text(top, head, os.path.relpath(file['path'], top))
            places = review.places(key, file)
            if redpen.read_bytes(pathlib.Path(file['path'])) != now_text:
                continue
            if redpen.read_bytes(places['base']) != now_text or with_orig and redpen.read_bytes(places['orig']) != now_text:
                found.append((key, now_text))
        return found

    def others_settled(self, taken):
        """The agents' own files and temporary ones (is_other()) with nothing pending and something accepted,
        apart from those taken already: no commit takes them, so they leave the review with the round a
        commit closes. [(key, the file's text)]"""
        review = self.review
        found = []
        for key, file in review.entries():
            if key in taken or file.get('link') or not self.is_other(file['path']):
                continue
            places = review.places(key, file)
            text = redpen.read_bytes(pathlib.Path(file['path']))
            if redpen.read_bytes(places['base']) == text and redpen.read_bytes(places['orig']) != text:
                found.append((key, text))
        return found

    def commit_asked(self):
        """What asks, with the overview, for the commit message of the session's changes in each git work tree,
        as the page's Commit offers it once they are reviewed; '' with none."""
        review = self.review
        trees = []
        for top, entries in review.commit_files().items():
            listed = [listed for listed, why, _ in entries if why in (None, redpen.still_to_review)]
            if listed:
                trees.append({'top': top, 'branch': (redpen.git(top, 'rev-parse', '--abbrev-ref', 'HEAD') or b'').decode().strip(),
                              'files': [{'path': file['path'], 'movedFrom': file['movedFrom'], 'isNew': file['isNew'],
                                         'isGone': file['isGone'], 'all': file['all']} for file in listed]})
        if not trees:
            return ''
        return '\n'.join([
            f'With the overview, draft the commit message of these changes in each git work tree below {redpen.commit_style} '
            'The user commits them from the review page once they are reviewed. Add it to the JSON: '
            '"commit": {"<work tree>": "<message>"}.', *redpen.commit_trees_told(trees)])

    def is_outline_old(self, outline):
        """Whether the work changed since the overview was asked for. A session's: its edits, the record's
        edited not the one kept with it; one kept before edited was, by the times of the session's edits
        (after/), which the review's Reject moves too."""
        review = self.review
        if 'edited' in outline:
            return outline['edited'] != review.edited()
        try:
            written = datetime.datetime.fromisoformat(str(outline.get('time'))).timestamp()
        except ValueError:
            return False
        return any(after.stat().st_mtime > written for after in (review.record / 'after').glob('*'))

    def release_landed_scope(self, steps):
        """Retire a patch only when all its paths landed. The next edit may already
        be on disk by the time the page polls, so remember the scoped text too."""
        place = self.review.folder / 'scope.json'
        scope = redpen.read_json(place, None)
        if not scope or not scope.get('paths'):
            return
        remaining = set(scope.get('remaining', scope['paths']))
        for _, taken, forward in steps:
            if not forward:
                continue
            for key, text in taken:
                path = self.review.file(key)['path']
                if path in remaining and (scope.get('hashes', {}).get(key) == redpen.sha(text)
                                          or redpen.read_bytes(pathlib.Path(path)) == text):
                    remaining.remove(path)
        if not remaining:
            place.unlink(missing_ok=True)
        elif len(remaining) < len(scope.get('remaining', scope['paths'])):
            redpen.write_atomic(place, json.dumps({**scope, 'remaining': sorted(remaining)}, indent=1).encode())

    def set_scope(self, paths, docs):
        """Scope this patch to named files. Use HEAD for a missed edit, leaving existing
        review decisions and earlier rounds intact. No paths clears the scope."""
        review = self.review
        if docs:
            raise redpen.Refusal(400, "Only a git review is scoped to its docs: a session's is scoped to the files of a patch.")
        kept, missed = [], []
        for path in dict.fromkeys(os.path.realpath(path) for path in paths):
            if (review.record / 'files' / f'{redpen.key(path)}.json').exists():
                kept.append(path)
                continue
            top = redpen.repository_top(redpen.existing_folder(path))
            if not top:
                missed.append((path, 'in no git work tree'))
                continue
            at_head = redpen.committed_text(top, 'HEAD', os.path.relpath(path, top))
            disk = (redpen.link_mark + os.readlink(path).encode() if os.path.islink(path) else
                    redpen.read_bytes(pathlib.Path(path)))
            if at_head == disk:
                missed.append((path, 'no change from HEAD' if disk is not None else 'no file the session could have changed there'))
                continue
            redpen.recorder().record(review.session, path, at_head, os.path.islink(path) or (at_head or b'').startswith(redpen.link_mark))
            k = redpen.key(path)
            redpen.write_atomic(review.folder / 'orig' / (f'{k}.none' if at_head is None else k), at_head or b'')
            redpen.recorder().keep_after(review.session, path)
            kept.append(path)
        if kept:
            hashes = {redpen.key(path): redpen.sha(redpen.read_bytes(pathlib.Path(path))) for path in kept}
            scope = {'time': redpen.now(), 'paths': kept, 'hashes': hashes}
            redpen.write_atomic(review.folder / 'scope.json', json.dumps(scope, indent=1).encode())
        else:
            (review.folder / 'scope.json').unlink(missing_ok=True)
        return kept, missed
