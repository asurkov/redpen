"""A review of two revisions of a repository: every file that differs between a base commit and a head
commit, no work tree's (review.py --git REPO --base REV --head REV), such as a GitHub PR's (with --pr, the
PR it is: owner/repo#N, its URL, or N for the origin remote's). Its record, ~/.redpen/code/<name>/, is of a
git review's shape, revisions.json in place of git.json; the head's texts are kept in it (head/<key>),
where the page reads a file's newer text, as nothing on disk holds them: the repository may be a clone
with no files checked out.

Accept marks a change reviewed, the review's baseline as ever. There is nothing to reject into nor to
commit: neither is offered. A PR's review: its threads on GitHub show read only, each resolved or reopened
there on a click (with GITHUB_TOKEN); a comment made on it is a draft for GitHub, review/github-drafts.json,
which reaches no session, or, asked of the agent (Ask Claude), a conversation with the session that made the
review, which one action turns into such a draft (draft_thread()): Push sends the drafts as your pending review, which you submit on GitHub. The
review's text, which GitHub shows over those comments, is kept with the drafts: Claude writes it when the
page asks, you edit it there (review_text()), and a push sends it with them; Submit, in the page's drawer,
pushes and then submits the review on GitHub as a comment, an approval or a request for changes (submit()). Run again with another head (the PR got commits), the head's texts are read
anew and what was accepted stays, so a change still in the head stays reviewed; with another base (the
PR was rebased), what was accepted is put into the new base's text where it fits, as a git review's is
carried over (rebased_text() in plugins/git.py).

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import datetime, difflib, functools, json, os, pathlib, re, subprocess, threading, time

KIND = 'revisions'
ORDER = 20
# A PR review's text is kept up to this many characters: GitHub takes 65536 of a review's body, and a push
# adds the comments it can place on no line.
review_text_chars = 40000
# How many comments one review.py --draft may keep.
drafted_comments = 50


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


def read(record, info, old=None, names=None, newer=None):
    """Writes into the record each file that differs between the base and the head: its base text as its
    orig, the head's in head/; a file it had keeps what was accepted of it, put into a new base's text
    where the base moved (old, what it was of before), and leaves it once the head is its base's again
    with nothing accepted. Another kind's newer texts are no commit's: names, the files to compare, and
    newer(name), a file's newer text (plugins/gdocs.py's)."""
    top = pathlib.Path(info['repo'])
    if names is None:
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
        head = newer(name) if newer else redpen.checked_out(top, info['head'], name)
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
        modes = {side: (redpen.git(top, 'ls-tree', info.get(side) or info['base'], '--', name) or b'').startswith(redpen.executable_mode + b' ')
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

    def spec_commits(self):
        """The commits a spec's index.html is read from (review.py's spec_index()), the repository's work
        tree being none of the revisions': the head's, then the base's, for a spec the head deleted."""
        return self.of['head'], self.of['base']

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
        """A git review's, with nothing to reject into nor to commit, and no work tree to list; a PR's, how
        many of its drafts for GitHub a push would send (toPush), where the PR is on GitHub (prUrl) and its
        files as the head has them (prFilesUrl, which a file's prAnchor and a line follow, as
        base/github.py's line_url() makes them), and what GitHub last said of it, once asked: its title,
        its state (open, draft, merged or closed) and who opened it (prTitle, prState, prAuthor), and
        whether it has commits the review has not (prBehind, is_behind())."""
        extra = {'isGit': True, 'canReject': False, 'canCommit': False, 'hasTree': False, 'pr': self.of.get('pr'),
                 'rebased': self.of.get('rebased')}
        if not self.of.get('pr'):
            return extra
        github, told = redpen.shared('github'), (self.github_cache().get('data') or {}).get('pr') or {}
        return {**extra,
                'toPush': sum(1 for c in self.drafts()['comments'] if (c.get('pushed') or {}).get('body') != c.get('text')),
                # Whether a push can reach GitHub: without a token the page offers the drafts to copy instead.
                'canPush': bool(os.environ.get('GITHUB_TOKEN')),
                # The review's text by its hash, '' with none: Copy drafts copies it at their head.
                'reviewTextStamp': redpen.sha(((self.review_text() or {}).get('body') or '').encode())[:16] if self.review_text() else '',
                'prUrl': github.pr_url(*self.pr()), 'prFilesUrl': github.files_url(*self.pr(), self.of['head']),
                **{name: told[fact] for name, fact in (('prTitle', 'title'), ('prState', 'state'), ('prAuthor', 'author'))
                   if isinstance(told.get(fact), str)},
                **({'prBehind': True} if self.is_behind() else {})}

    def is_behind(self):
        """Whether the PR has commits the review has not: GitHub, asked since the review was last made, named
        another head than the review's. Asked before that it says nothing, as the review may be of a newer
        head than the one GitHub named then."""
        cache = self.github_cache()
        head = ((cache.get('data') or {}).get('pr') or {}).get('head')
        try:
            made = datetime.datetime.fromisoformat(self.of.get('updated') or '').timestamp()
        except ValueError:
            return False
        return bool(head) and head != self.of['head'] and (cache.get('fetched') or 0) > made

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

    def delivery(self):
        """A PR review's comments are drafts for GitHub, which Push sends ('github'); another's reach the
        session that made the review (None: the channel says when)."""
        return 'github' if self.of.get('pr') else None

    def drafts(self):
        """The comments made on a PR's review, for GitHub, {comments, last}: each comment as review.py keeps
        one, with what the last push made of it (pushed, {review, id, body}) or why it left it (left); last,
        what it made your pending review, {review, body}."""
        drafts = redpen.read_json(self.review.folder / 'github-drafts.json', {})
        return drafts if isinstance(drafts, dict) and isinstance(drafts.get('comments'), list) else {'comments': []}

    def keep_drafts(self, drafts):
        redpen.write_atomic(self.review.folder / 'github-drafts.json', json.dumps(drafts, indent=1, ensure_ascii=False).encode())

    def keep_comment(self, comment, body):
        """A PR review keeps a comment as a draft for GitHub, which reaches no one until Push sends it: True.
        One asked of the agent (ask) is no draft: it goes to the session the review's asks reach, as another
        review's comment does, and is a conversation with the agent, which draft_thread() turns into a
        draft (False). So is a reply under a draft, which asks the agent about it, and one in such a
        conversation. GitHub's threads are answered on GitHub. Another review of two revisions keeps none:
        False."""
        if not self.of.get('pr'):
            return False
        if body.get('thread'):
            if not any(c.get('id') == body['thread'] for c, _ in self.drafted()) \
                    and not any(thread['id'] == body['thread'] for thread in self.review.threads()):
                raise redpen.Refusal(409, "A PR's thread is answered on GitHub: Open on GitHub.")
            if not self.reached_session():
                raise redpen.Refusal(409, 'No session made this review: there is no one to ask about the draft.')
            return False
        if body.get('ask') is True:
            if not self.reached_session():
                raise redpen.Refusal(409, 'No session made this review: there is no one to ask. Draft it for GitHub.')
            return False
        drafts = self.drafts()
        drafts['comments'].append(comment)
        self.keep_drafts(drafts)
        return True

    def answered_here(self):
        """The drafts for GitHub that take a reply here, by their ids: each, while a session made the review
        and so can be asked about it."""
        return {c.get('id') for c, _ in self.drafted()} if self.of.get('pr') and self.reached_session() else set()

    def drop_comment(self, comment_id):
        """Deletes a draft for GitHub not pushed yet; True where the comment is one of the drafts."""
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            return False
        if found.get('pushed'):
            raise redpen.Refusal(409, 'It is in your pending review on GitHub: delete it there.')
        drafts['comments'].remove(found)
        self.keep_drafts(drafts)
        return True

    def edit_comment(self, comment_id, text):
        """Rewords a draft for GitHub; True where the comment is one of the drafts. One your pending review
        has already is a draft again, as it reads otherwise here than there: the next push updates it. One
        the agent drafted for the user is the user's own once they reword it, and no longer said to be the
        agent's: accepted so, as accept_draft() accepts one as it reads."""
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            return False
        found['text'] = text
        if found.pop('draftedBy', None):
            found['accepted'] = redpen.now()
        self.keep_drafts(drafts)
        return True

    def accept_draft(self, comment_id):
        """Makes a draft the agent made for the user (add_drafts()) the user's own as it reads, no longer
        said to be the agent's, and says when (accepted): what was said of it with the agent till then is
        folded on the page."""
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            raise redpen.Refusal(404, 'The page has no such draft.')
        if not found.get('draftedBy'):
            raise redpen.Refusal(409, 'The draft is yours already.')
        del found['draftedBy']
        found['accepted'] = redpen.now()
        self.keep_drafts(drafts)

    def draft_thread(self, thread_id, answer=None):
        """Turns a conversation with the agent on the PR's page (one the user opened with ask) into a draft
        for GitHub, on the same place and under the same id, so what was said in it stays under the draft
        as its discussion: its text the agent's answer of that time (answer), else its last answer, the
        agent's draft then, to accept or reword; with no answer yet, the user's comment that opened it,
        theirs. Returns the draft."""
        if not self.of.get('pr'):
            raise redpen.Refusal(400, 'Only a PR review keeps drafts for GitHub.')
        drafts = self.drafts()
        if any(c.get('id') == thread_id for c in drafts['comments']):
            raise redpen.Refusal(409, 'It is a draft for GitHub already.')
        thread = next((t for t in self.review.threads() if t['id'] == thread_id), None)
        if not thread:
            raise redpen.Refusal(404, 'No such thread.')
        answers = [entry for entry in thread['entries'] if entry['by'] == 'claude']
        said = next((entry for entry in answers if entry.get('time') == answer), None) if answer is not None \
            else (answers[-1] if answers else None)
        if answer is not None and not said:
            raise redpen.Refusal(404, 'The thread has no such answer.')
        where = {name: thread[name] for name in ('key', 'path', 'side', 'start', 'end', 'quote', 'nth', 'before', 'after',
                                                 'anchor', 'anchorSide', 'isFile', 'item', 'folder', 'shown')
                 if thread.get(name) is not None}
        draft = {**where, 'id': thread_id, 'time': redpen.now(), 'text': (said or thread['entries'][0])['text'].strip()[:4000],
                 **({'draftedBy': self.review.agent()} if said else {})}
        drafts['comments'].append(draft)
        self.keep_drafts(drafts)
        return draft

    # The text of the user's review of a PR, which GitHub shows over the review's line comments: Claude
    # writes it when the page asks (review.py --outline, {"body"}), the user edits it there. Kept with the
    # drafts (text, {body, time, by, seen}): by, who left it as it reads ('claude' or 'user'); seen, the
    # drafts it was written from, each by its id with its text's hash.

    def review_text(self):
        """The review's text as kept, {body, time, by, seen}; None before any."""
        text = self.drafts().get('text')
        return text if isinstance(text, dict) and isinstance(text.get('body'), str) and text['body'] else None

    def waiting_drafts(self, drafts):
        """The drafts no submitted review has, as drafted_threads() shows them."""
        states = {r.get('id'): r.get('state') for r in ((self.github_cache().get('data') or {}).get('reviews') or [])}
        return [c for c in drafts['comments'] if states.get((c.get('pushed') or {}).get('review')) in (None, 'PENDING')]

    def seen_drafts(self, drafts):
        return {c['id']: redpen.sha((c.get('text') or '').encode())[:16] for c in self.waiting_drafts(drafts)}

    def set_review_text(self, body, by):
        """Keeps the review's text as its writer left it, with the drafts as they read now; an empty one
        takes it away."""
        drafts = self.drafts()
        body = body.strip()[:review_text_chars]
        if body:
            drafts['text'] = {'body': body, 'time': redpen.now(), 'by': by, 'seen': self.seen_drafts(drafts)}
        else:
            drafts.pop('text', None)
        self.keep_drafts(drafts)

    def outline_extra(self):
        """What a PR review's page shows with the overview, in the same drawer (review): the review's text
        (body, time, by), how many drafts were added, edited or deleted since it was written (changed), how
        many there are (drafts), where an ask for the text is (asked, as Review.asked_state() says), and
        whether the server has the token a push and Submit need (canPush)."""
        if not self.of.get('pr'):
            return {}
        text = self.review_text() or {}
        now, seen = self.seen_drafts(self.drafts()), text.get('seen') or {}
        return {'review': {'body': text.get('body') or '', 'time': text.get('time'), 'by': text.get('by'),
                           'changed': sum(now.get(c) != seen.get(c) for c in now.keys() | seen.keys()) if text else 0,
                           'drafts': len(now), 'asked': self.review.asked_state('text'),
                           'canPush': bool(os.environ.get('GITHUB_TOKEN'))}}

    def outline_signature(self):
        """What changes with what outline_extra() shows: the drafts' file."""
        return redpen.signature(self.review.folder / 'github-drafts.json')

    def review_text_asked(self):
        """What tells the model to write the review's text: the PR, the user's drafts in the order of its
        files and their lines, each with its place and the lines it quotes, the text there is, and the
        command that takes the new one."""
        # As the page lists them: by where a reader meets each file, where the listing says it (readingOrder),
        # then by path and line.
        order = {listed['key']: listed.get('readingOrder', 0) for listed in self.review.listing()['files']}
        drafts = sorted(self.waiting_drafts(self.drafts()),
                        key=lambda c: (order.get(c.get('key'), len(order)), c.get('path') or '', c.get('start') or 0))
        text = self.review_text()
        told = [f"The user asked on the redpen review page for the text of their review of the PR {self.of['pr']}"
                f"{self.diff_hint()}: what GitHub shows over the review's line comments once they submit it."]
        if drafts:
            told += ['', 'Their comments on the PR, drafts for GitHub, in the order of its files and their lines:']
            for n, c in enumerate(drafts, 1):
                told += ['', f"{n}. {self.pushed_form(c)['where']}:"]
                if c.get('quote'):
                    told.append(redpen.fenced(c['quote']))
                told.append(f"Comment: {c.get('text') or ''}")
        else:
            told += ['', 'They have drafted no comment on it yet.']
        if text:
            whose = 'as the user edited it on the page' if text.get('by') == 'user' else 'written before these comments read as they do'
            told += ['', f'The text there is, {whose}, which the new one replaces:', redpen.fenced(text['body'])]
        return '\n'.join(told + [
            '', f"Write it as JSON and run `python3 {redpen.here / 'review.py'} --outline {self.review.session}` with it on stdin:",
            '```json', '{"body": "<the review\'s text, Markdown>"}', '```',
            "Say in a sentence or two what the review comes to, then its main points in the comments' order, a line or "
            'two each: what the comments bear out, not the comments again, and nothing they do not say. Keep what the '
            'user wrote into the text there is, where it still holds. The user edits it on the page and submits it with '
            'the comments.'])

    def add_drafts(self, data):
        """Keeps comments the agent drafted for the user (review.py --draft) as drafts for GitHub, as those
        the user makes on the page are, each said there to be the agent's draft: {comments: [{path, start,
        end, side, text}]}, path absolute or from the repository's top, lines counted from 1 in the file as
        the head has it, or with side "orig" as it was at the base commit; one with no lines is on the
        whole file. One with an id, {id, text}, rewords the draft of that id where it stands, the agent's
        draft from then on. Refuses them all where one names a file the PR does not change, as GitHub takes a
        comment there alone, or lines its file does not have, or a draft the page has not, or says nothing,
        saying which. Returns [(the draft kept, whether GitHub takes it on its lines)], those reworded first."""
        if not self.of.get('pr'):
            raise redpen.Refusal(400, 'Only a PR review takes drafts: what you have to say of another review, say in the chat.')
        items = data.get('comments') if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise redpen.Refusal(400, 'No comments: {"comments": [{"path", "start", "end", "text"}]}.')
        if len(items) > drafted_comments:
            raise redpen.Refusal(400, f'{len(items)} comments: at most {drafted_comments} at a time.')
        review, problems, bodies, reworded = self.review, [], [], []
        drafts = self.drafts()
        for n, item in enumerate(items, 1):
            where = f'Comment {n}'
            if isinstance(item, dict) and item.get('id') is not None:
                # A draft there is, reworded: by its id, its place kept.
                found = next((c for c in drafts['comments'] if c.get('id') == item['id']), None)
                if not found:
                    problems.append(f"{where}: the page has no draft {item['id']}.")
                elif not isinstance(item.get('text'), str) or not item['text'].strip():
                    problems.append(f'{where} says nothing.')
                else:
                    reworded.append((found, item['text'].strip()[:4000]))
                continue
            if not isinstance(item, dict) or not isinstance(item.get('path'), str):
                problems.append(f'{where} names no path.')
                continue
            if not isinstance(item.get('text'), str) or not item['text'].strip():
                problems.append(f'{where} says nothing.')
                continue
            path = os.path.normpath(os.path.join(self.of['repo'], item['path']))
            found = next((redpen.key(p) for p in (path, os.path.realpath(path))
                          if (review.record / 'files' / f'{redpen.key(p)}.json').exists()), None)
            side = item.get('side') or 'disk'
            if not found:
                problems.append(f"{where}: {path} is not among the PR's changed files, where alone GitHub takes a comment.")
                continue
            if side not in ('disk', 'orig'):
                problems.append(f'{where}: side is "disk" (the file as the head has it) or "orig" (as it was at the base commit).')
                continue
            texts = review.lines_of(found)
            body = {'key': found, 'text': item['text'], 'draftedBy': review.agent()}
            if item.get('start') is None and item.get('end') is None:
                # On the whole file, as the page makes one: all the lines of the text shown.
                bodies.append({**body, 'side': 'disk', 'start': 1, 'end': max(1, len(texts['disk'] or [])), 'quote': '', 'isFile': True})
                continue
            try:
                start, end = int(item['start']), int(item['end'] if item.get('end') is not None else item['start'])
            except (KeyError, TypeError, ValueError):
                problems.append(f'{where}: start and end are line numbers.')
                continue
            if texts[side] is None:
                problems.append(f'{where}: {path} is no text the page shows by lines; leave out start and end.')
                continue
            if not 1 <= start <= end <= len(texts[side]):
                problems.append(f'{where}: {path} has no lines {start}-{end}{" at the base commit" if side == "orig" else ""}: '
                                f'it has {len(texts[side])}.')
                continue
            # The base's lines: on the head's where they read the same there, else by the head's line they stood at.
            place = ({'side': side, 'start': start, 'end': end} if side == 'disk' else
                     on_newer(redpen.read_bytes(review.record / 'review/orig' / found), redpen.read_bytes(review.record / 'head' / found), start, end))
            lines = texts[place['side']]
            quote = '\n'.join(lines[place['start'] - 1:place['end']])
            bodies.append({**body, **place, 'quote': quote, **copy_of(lines, quote, place['start'], place['end'])})
        if problems:
            raise redpen.Refusal(400, 'No draft was kept:\n' + '\n'.join(problems))
        # One reworded is the agent's draft as it reads now, whoever wrote it before, and to accept anew.
        for found, text in reworded:
            found.update(text=text, draftedBy=review.agent())
            found.pop('accepted', None)
        if reworded:
            self.keep_drafts(drafts)
        kept = [found for found, _ in reworded] + [review.comment(body) for body in bodies]
        return [(comment, self.pushed_form(comment)['path'] is not None) for comment in kept]

    def draft_asked(self, comment):
        """What tells the agent of a reply the user made under a draft for GitHub (comment, its thread the
        draft's id): the draft as it reads, whose it is and where, then the reply; None for a comment that
        is no such reply. A draft deleted since is said to be gone."""
        if not self.of.get('pr') or not comment.get('thread'):
            return None
        found = next((c for c in self.drafts()['comments'] if c.get('id') == comment['thread']), None)
        if not found:
            return '\n'.join([f"A draft the page has no more, {comment['thread']} (comment {comment.get('id')}, a reply under it):",
                              f"Reply: {comment['text']}"])
        whose = 'your draft' if found.get('draftedBy') else "the user's own draft"
        return '\n'.join([f"Draft {found['id']}, {whose}, on {self.pushed_form(found)['where']} "
                          f"(comment {comment.get('id')}, a reply under it):",
                          redpen.fenced(found.get('text') or ''), f"Reply: {comment['text']}"])

    def threads(self):
        """The threads the review adds to its own: a PR's drafts for GitHub, then its threads there."""
        return self.drafted_threads() + self.github_threads()

    def drafted(self):
        """The drafts that are still drafts here, [(comment, whether your pending review has it as it
        reads)]: not those of a review you submitted, which are GitHub's own threads now."""
        states = {r.get('id'): r.get('state') for r in ((self.github_cache().get('data') or {}).get('reviews') or [])}
        return [(c, bool(c.get('pushed')) and c['pushed'].get('body') == c.get('text')) for c in self.drafts()['comments']
                if states.get((c.get('pushed') or {}).get('review')) in (None, 'PENDING')]

    def drafted_threads(self):
        """The drafts for GitHub, each a thread of one comment: 'draft' until a push sent it as it reads,
        then 'pushed', with where to submit it; gone from here once its review is submitted, when it is
        GitHub's own thread. Each with where its lines are among the PR's files on GitHub (lineUrl), if it
        is on a file; and one a push puts in the review's text, by its place, says why GitHub takes it on no
        line (inText): 'lines', it is on lines no hunk of the diff has; 'place', on none, a whole file, a
        folder or an item of the overview. canAsk: the agent can be asked about it, in a reply under it."""
        out = []
        # Whether the agent can be asked about a draft: a session made the review.
        can_ask = bool(self.reached_session())
        for c, is_pushed in self.drafted():
            where = {name: c.get(name) for name in ('key', 'path', 'side', 'start', 'end', 'quote', 'nth', 'before', 'after',
                                                     'anchor', 'anchorSide', 'isFile', 'item', 'folder', 'shown')}
            has_lines = bool(c.get('path')) and not c.get('isFile') and isinstance(c.get('start'), int) and isinstance(c.get('end'), int)
            out.append({**where, 'id': c['id'], 'goesTo': 'GitHub', 'lineUrl': self.line_url(c), 'canAsk': can_ask,
                        **({'inText': 'lines' if has_lines else 'place'} if not self.pushed_form(c)['path'] else {}),
                        **({'url': redpen.shared('github').files_url(*self.pr())} if is_pushed else {}),
                        'entries': [{'id': c['id'], 'by': 'user', 'time': c.get('time'), 'text': c.get('text'),
                                     'state': 'pushed' if is_pushed else 'draft', **({'left': c['left']} if c.get('left') else {}),
                                     # One the agent drafted for the user (add_drafts()): the page says whose.
                                     **({'draftedBy': c['draftedBy']} if c.get('draftedBy') else {}),
                                     # When the user accepted the agent's draft (accept_draft()).
                                     **({'accepted': c['accepted']} if c.get('accepted') else {})}]})
        return out

    def pr(self):
        """The PR's owner/repo and number."""
        slug, number = self.of['pr'].split('#')
        return slug, int(number)

    def github_cache(self):
        return redpen.read_json(self.review.folder / 'github.json', {}) or {}

    def github_threads(self):
        """The PR's review threads on GitHub, read only, as the page shows threads: each on the lines of the
        head (a comment on GitHub's right side) or the base (its left) it is on, found again by the lines it
        quotes where the text moved; its comments, the oldest first, each its author's; whether it can be
        resolved from here (canSettle: GitHub named it, which it does with a token). Not the pending
        review's (GitHub shows them to its author alone, and they are the drafts here), nor a resolved
        thread. From the record's review/github.json, which on_page_load() brings up to date."""
        cache = self.github_cache()
        data = cache.get('data') or {}
        pending = {r.get('id') for r in data.get('reviews') or [] if r.get('state') == 'PENDING'}
        named = {t.get('root'): t for t in cache.get('threads') or []}
        roots = {}
        for c in sorted((c for c in data.get('review') or [] if c.get('pull_request_review_id') not in pending),
                        key=lambda c: c.get('created_at') or ''):
            roots.setdefault(c.get('in_reply_to_id') or c.get('id'), []).append(c)
        out = []
        for root_id, said in roots.items():
            root = next((c for c in said if c.get('id') == root_id), said[0])
            if (named.get(root_id) or {}).get('resolved') or not root.get('path'):
                continue
            out.append({**self.commented_lines(root), 'id': f'gh-{root_id}', 'origin': 'GitHub', 'url': root.get('html_url'),
                        'canSettle': root_id in named,
                        'entries': [{'id': f"gh-{c.get('id')}", 'by': 'github', 'author': (c.get('user') or {}).get('login') or '?',
                                     'time': c.get('created_at'), 'text': c.get('body') or '', 'url': c.get('html_url')} for c in said]})
        return out

    def push(self, lock):
        """Sends the drafts to the PR as your pending review, never submitted (base/github.py's push()):
        each on its lines where GitHub's diff has them, else in the review's text with its place. GitHub is
        asked outside the lock, which the record's reads and writes take. Returns {pushed, left: [why],
        url, error}: how many are in your pending review now, and why the others are not."""
        if not self.of.get('pr'):
            raise redpen.Refusal(400, 'Not a PR review: nothing goes to GitHub.')
        github = redpen.shared('github')
        with lock:
            drafts = self.drafts()
            sent = [self.pushed_form(c) for c in drafts['comments']]
        # With them the review's text, which heads the pending review's.
        got = github.push(*self.pr(), self.of['head'], sent, drafts.get('last'), body=(self.review_text() or {}).get('body') or '')
        acts = {step['id']: step for step in got['plan']}
        with lock:
            drafts = self.drafts()
            for c in drafts['comments']:
                if c['id'] in got['pushed']:
                    c['pushed'] = got['pushed'][c['id']]
                step = acts.get(c['id']) or {}
                if step.get('act') == 'leave':
                    c['left'] = step.get('why')
                elif step:
                    c.pop('left', None)
            if got.get('review'):
                drafts['last'] = got['review']
            self.keep_drafts(drafts)
        is_in = lambda c: (c.get('pushed') or {}).get('body') == c.get('text')
        text = got.get('text') or {}
        # review: your pending review there now, if any; textLeft: why its text is not the one here.
        return {'pushed': sum(map(is_in, drafts['comments'])), 'left': [c['left'] for c in drafts['comments'] if c.get('left')],
                'url': got['url'], 'error': got.get('error'), 'review': (got.get('review') or {}).get('review'),
                'textLeft': text.get('why') if text.get('act') == 'leave' else None}

    def submit(self, event, lock):
        """Submits the review to the PR, on the user's click alone: a push first, so that your pending
        review has the drafts and the text as they read here, then what Submit review does on GitHub, as
        event (COMMENT, APPROVE or REQUEST_CHANGES; base/github.py's submit()). Nothing is submitted where
        the push failed or left a draft or the text out. Submitted, the drafts it had are GitHub's own
        threads and the text went with them: the record's copy of GitHub says so at once, and is asked for
        anew behind the page. Returns the push's answer with {submitted, state, reviewUrl}."""
        github = redpen.shared('github')
        if event not in github.EVENTS:
            raise redpen.Refusal(400, 'A review is submitted as COMMENT, APPROVE or REQUEST_CHANGES.')
        got = self.push(lock)
        if got['error'] or got['left'] or got['textLeft']:
            return {**got, 'submitted': False}
        try:
            done = github.submit(*self.pr(), self.of['head'], got['review'], event)
        except github.Refused as e:
            return {**got, 'submitted': False, 'error': str(e)}
        with lock:
            drafts = self.drafts()
            drafts.pop('text', None)
            drafts.pop('last', None)
            self.keep_drafts(drafts)
            cache = self.github_cache()
            data = cache.get('data') or {}
            data['reviews'] = ([r for r in data.get('reviews') or [] if r.get('id') != done['review']] +
                               [{'id': done['review'], 'state': done['state']}])
            redpen.write_atomic(self.review.folder / 'github.json', json.dumps({**cache, 'data': data, 'checked': 0}, ensure_ascii=False).encode())
        self.on_page_load(lock)
        return {**got, 'submitted': True, 'state': done['state'], 'reviewUrl': done['url']}

    def pushed_form(self, comment):
        """A draft as base/github.py's push() takes it: on its lines (side L, the base's; R, the head's)
        where they are in one of the diff's hunks, as GitHub can only take a comment there; else, and on a
        whole file, an item of the overview or a folder, by its place for the review's text."""
        repo = self.of['repo']
        relative = os.path.relpath(comment['path'], repo) if comment.get('path') else None
        side = 'L' if comment.get('side') == 'orig' else 'R'
        start, end = comment.get('start'), comment.get('end')
        has_lines = bool(relative) and not comment.get('isFile') and isinstance(start, int) and isinstance(end, int)
        is_placed = has_lines and self.is_in_hunk(relative, side, start, end)
        lines = '' if not has_lines else f':{start}' if start == end else f':{start}-{end}'
        where = (f"Overview: {comment['item']}" if comment.get('item') is not None
                 else os.path.relpath(comment['folder'].rstrip('/'), repo) + '/' if comment.get('folder') is not None
                 else f"{relative}{lines}{' (base)' if has_lines and side == 'L' else ''}")
        return {'id': comment['id'], 'body': comment.get('text') or '', 'pushed': comment.get('pushed'), 'side': side,
                'path': relative if is_placed else None, 'line': start if is_placed else None,
                'end': end if is_placed and end > start else None, 'where': where, 'quote': comment.get('quote')}

    def line_url(self, comment):
        """Where a draft's lines are among the PR's files on GitHub, as the review's head has them: the
        head's lines, or the base's for one on the text before; a whole file's, the file there; None for one
        on an item of the overview or on a folder. One whose push goes into the review's text, its lines in
        no hunk of the diff, has its link as well: GitHub opens the file's diff for it, not the line. The
        base's lines that read the same in the head are linked by the head's, as GitHub finds an unchanged
        line by those alone (on_head()); of those the diff takes away in part, the first run of lines it
        takes away (taken_away())."""
        if not comment.get('path') or comment.get('item') is not None or comment.get('folder') is not None:
            return None
        relative = os.path.relpath(comment['path'], self.of['repo'])
        start, end = comment.get('start'), comment.get('end')
        has_lines = not comment.get('isFile') and isinstance(start, int) and isinstance(end, int)
        lines = ('R', start, end) if has_lines else ()
        if has_lines and comment.get('side') == 'orig':
            there = on_head(self.hunks(relative), start, end)
            lines = ('R', *there) if there else ('L', *taken_away(self.hunks(relative), start, end))
        return redpen.shared('github').line_url(*self.pr(), self.of['head'], relative, *lines)

    def hunks(self, relative):
        """The hunks of a file's diff from the base to the head, less their context (hunks_between())."""
        return hunks_between(self.of['repo'], self.of['base'], self.of['head'], relative)

    def drafts_text(self):
        """The review's text and the drafts your pending review does not have as they read, as Markdown to
        post on the PR by hand where Push cannot (no token): {text, count, left, hasText}. The review's text
        heads them, as it heads a push's review (hasText, whether there is one). The drafts in the order a
        reader meets them (the listing's
        readingOrder, then their lines; those on no file last), each its place, linked to its lines on
        GitHub (line_url()), the text it quotes, cut short as a push's review text cuts it, and the
        comment as written; left, how many the pending review has already, which are left out: pasted
        again, they would be posted twice."""
        github = redpen.shared('github')
        order = {listed['key']: listed['readingOrder'] for listed in self.review.listing()['files']}
        drafted = self.drafted()
        ours = sorted((c for c, is_pushed in drafted if not is_pushed),
                      key=lambda c: (order.get(c.get('key'), len(order)), c.get('start') if isinstance(c.get('start'), int) else 0))
        said = []
        for c in ours:
            where, url, quote = self.pushed_form(c)['where'], self.line_url(c), github.short(c.get('quote'))
            said.append(f"**{f'[{where}]({url})' if url else where}**\n\n" + (f'> {quote}\n\n' if quote else '') + (c.get('text') or ''))
        body = (self.review_text() or {}).get('body') or ''
        return {'text': '\n\n---\n\n'.join(([body] if body else []) + said), 'count': len(ours), 'left': len(drafted) - len(ours),
                'hasText': bool(body)}

    def shown_hunks(self, relative):
        """The hunks of a file's diff from the base to the head as GitHub shows them, with git's three
        lines of context (hunks_between()): where it takes a comment on a line."""
        return hunks_between(self.of['repo'], self.of['base'], self.of['head'], relative, 3)

    def is_in_hunk(self, relative, side, start, end):
        """Whether the lines are in one hunk of the file's diff from the base to the head, on its side,
        with git's three lines of context, as GitHub's. The page tells the same of a comment being written
        (inTextWhy() in page/page.js)."""
        at = 0 if side == 'L' else 2
        return any(hunk[at] <= start and end <= hunk[at] + hunk[at + 1] - 1 for hunk in self.shown_hunks(relative))

    def settle(self, thread_id, resolved, lock):
        """Resolves a PR's thread on GitHub, or reopens it, as its Resolve conversation does, on the user's
        click alone; the record's copy then says what GitHub answered. Returns {resolved, by}."""
        root = thread_id[3:] if isinstance(thread_id, str) and thread_id.startswith('gh-') else None
        with lock:
            named = next((t for t in self.github_cache().get('threads') or [] if str(t.get('root')) == root), None)
        if not self.of.get('pr') or not named:
            raise redpen.Refusal(404, 'GitHub has not named that thread: resolving needs GITHUB_TOKEN.')
        github = redpen.shared('github')
        try:
            got = github.settle(named['id'], resolved)
        except github.Refused as e:
            raise redpen.Refusal(502, str(e))
        with lock:
            cache = self.github_cache()
            for t in cache.get('threads') or []:
                if t.get('id') == named['id']:
                    t.update(got)
            redpen.write_atomic(self.review.folder / 'github.json', json.dumps(cache, ensure_ascii=False).encode())
        return got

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
        k = redpen.key(path)
        # On the base's lines: on the head's where they read the same there, else by the head's line they
        # stood at, as the page shows a comment on removed lines.
        place = (on_newer(redpen.read_bytes(self.review.record / 'review/orig' / k), redpen.read_bytes(self.review.record / 'head' / k),
                          start, end) if side == 'orig' and end else {'side': side, 'start': start, 'end': end})
        return {'key': k, 'path': path, **place, 'quote': quote, 'isFile': not end, 'isOutdated': comment.get('line') is None}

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
                self.ask_github()
            except (OSError, ValueError):
                pass
            finally:
                with fetching_lock:
                    fetching.discard(self.review.session)

        threading.Thread(target=run, daemon=True).start()

    def on_poll(self, lock):
        pass

    def ask_github(self):
        """Asks GitHub for the PR's comments and the PR itself again (base/github.py's fetch()) and keeps
        what it said in the record's github.json: what it had, where GitHub is not reached. Returns it."""
        place = self.review.folder / 'github.json'
        got = redpen.shared('github').fetch(*self.pr(), redpen.read_json(place, {}) or {})
        redpen.write_atomic(place, json.dumps(got, ensure_ascii=False).encode())
        return got

    def catch_up(self, lock):
        """Brings the review up to the PR as GitHub has it now, on the user's click (the page's behind):
        GitHub is asked which branch the PR is for, that branch and the PR's head are fetched into the
        clone, and the review is made again of their merge base and that head, as the command makes it
        (revisions_review()), so what was accepted stays. GitHub and git are asked outside the lock, which
        the record's writing takes. Returns {head, isMoved}: the head the review is of now, and whether it
        was of another head or base."""
        if not self.of.get('pr'):
            raise redpen.Refusal(400, 'Not a PR review: there is no PR to catch up with.')
        slug, number = self.pr()
        told = self.ask_github()
        branch = ((told.get('data') or {}).get('pr') or {}).get('base')
        if not branch:
            raise redpen.Refusal(502, f"GitHub did not say which branch the PR is for: {told.get('error') or 'no answer'}.")
        repo = self.of['repo']
        remote = remote_of(repo, slug)
        # One at a time: what a fetch brought is read from the clone's FETCH_HEAD.
        with fetched_lock:
            tip, head = [fetched(repo, remote, ref) for ref in (branch, f'pull/{number}/head')]
        base = (redpen.git(repo, 'merge-base', tip, head) or b'').decode().strip()
        if not base:
            raise redpen.Refusal(502, f'The PR and {branch} have no commit in common.')
        with lock:
            revisions_review(repo, base, head, self.of['pr'], self.of.get('owner'))
        return {'head': head, 'isMoved': (base, head) != (self.of['base'], self.of['head'])}


def remote_of(repo, slug):
    """What git fetches a repository on GitHub from, in a clone: the clone's remote that is it, by its
    name, else its address there."""
    listed = (redpen.git(repo, 'config', '--get-regexp', r'^remote\..*\.url$') or b'').decode()
    for name, url in (line.split(' ', 1) for line in listed.splitlines() if ' ' in line):
        if re.search(rf'github\.com[:/]{re.escape(slug)}(?:\.git)?/?$', url, re.I):
            return name[len('remote.'):-len('.url')]
    return f'https://github.com/{slug}.git'


def fetched(repo, remote, ref):
    """The commit a ref of a remote names, fetched into the repository: git asks for no password, and is
    given fetch_seconds. A Refusal, in git's words, where it brought none."""
    try:
        ran = subprocess.run(['git', '-C', str(repo), 'fetch', '-q', remote, ref], capture_output=True, text=True,
                             timeout=fetch_seconds, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
        why = ran.stderr.strip().splitlines()[-1:] if ran.returncode else None
    except (OSError, subprocess.TimeoutExpired) as e:
        why = [f'no answer in {fetch_seconds} s' if isinstance(e, subprocess.TimeoutExpired) else str(e)]
    commit = None if why is not None else redpen.git(repo, 'rev-parse', '--verify', '--quiet', 'FETCH_HEAD^{commit}')
    if not commit:
        raise redpen.Refusal(502, f"git could not fetch {ref} from {remote}{': ' + why[0] if why else ''}.")
    return commit.decode().strip()


@functools.lru_cache(maxsize=4096)
def hunks_between(repo, base, head, relative, context=0):
    """The hunks of a file's diff between two commits as git tells them with no context, GitHub's own less
    theirs: ((first, count, first, count), ...), the base's lines taken away, then the head's lines in
    their place; with a count of 0, first is the line they go after. With context, git's three lines say,
    each hunk has the lines around it as GitHub shows them. What two commits hold never changes, so it is
    kept."""
    diff = redpen.git(repo, 'diff', '--no-ext-diff', '--no-renames', f'-U{context}', base, head, '--', relative)
    return tuple(tuple(int(n) if n else 1 for n in found.groups())
                 for found in re.finditer(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', diff or b'', re.M))


def on_head(hunks, start, end):
    """Where the base's lines start..end stand in the head, (start, end), when the diff's hunks
    (hunks_between()) take none of them away: they read the same there, moved by what the hunks before
    them added and took away. None when a hunk takes one of them away. The page does the same for its own
    links (githubUrl() in page/page.js)."""
    if any(count and first <= end and start <= first + count - 1 for first, count, _, _ in hunks):
        return None
    moved = sum(added - count for first, count, _, added in hunks if (first + count - 1 if count else first) < start)
    return start + moved, end + moved


def taken_away(hunks, start, end):
    """Of the base's lines start..end, some of which the diff's hunks take away (on_head() has none for
    them): the first run of them taken away, one hunk's, (start, end). GitHub finds a range of the base's
    lines by its first line, which it knows only if the diff takes it away, and selects up to its last
    only if it takes that one away too; a range that went on to a later hunk's lines would select all
    between the two, the head's lines put in there too. The page does the same (githubUrl() in
    page/page.js)."""
    first, count = next((first, count) for first, count, _, _ in hunks if count and first <= end and start <= first + count - 1)
    return max(start, first), min(end, first + count - 1)


def copy_of(lines, quote, start, end):
    """Which copy of its quote's first line in its text a comment on lines start..end is on, as the page
    says it of a comment made there (copyOf() in page/places.js), so that its lines are found again once
    the text moved: {nth, before, after}; {} for a quote with no line that is not blank."""
    quoted = next((line.strip() for line in quote.split('\n') if line.strip()), None)
    if not quoted:
        return {}
    read = lambda numbers: next((lines[n - 1].strip() for n in numbers if lines[n - 1].strip()), '')
    return {'nth': sum(quoted in line for line in lines[:start - 1]), 'before': read(range(start - 1, 0, -1)),
            'after': read(range(end + 1, len(lines) + 1))}


def on_newer(orig, newer, start, end):
    """Where lines start..end of the older text orig stand for the page, which shows the newer text: on the
    newer text's lines where they read the same there (side disk); else on the older's, by the newer
    line they stood at (anchor), as a comment on removed lines is. Texts as bytes, or None."""
    lines = [(text or b'').decode('utf-8', 'replace').split('\n') for text in (orig, newer)]
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, *lines, autojunk=False).get_opcodes():
        if i1 < start <= i2:
            if op == 'equal' and end <= i2:
                return {'side': 'disk', 'start': start + j1 - i1, 'end': end + j1 - i1}
            return {'side': 'orig', 'start': start, 'end': end, 'anchor': max(1, j1 + 1 if j2 > j1 else j1), 'anchorSide': 'disk'}
    return {'side': 'orig', 'start': start, 'end': end, 'anchor': 1, 'anchorSide': 'disk'}


# The reviews whose PR's comments are being asked of GitHub now, and the lock that set is read and written under.
fetching = set()
fetching_lock = threading.Lock()
# A fetch into a clone, for a review catching up with its PR, has this many seconds; one runs at a time.
fetch_seconds = 60
fetched_lock = threading.Lock()
