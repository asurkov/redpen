"""A git review: every file of a git work tree that differs from a commit, whoever changed it (review.py
--git). Its record, ~/.redpen/code/git-<name>/, is of the same shape as a session's, which no hook keeps:
git.json names the repository, the base commit, the spec it comes from and the session that ran it last
(its owner), in place of session.json, and each file that differs from the base commit has that commit's
text as its orig and as its first baseline. Its files are found when the command runs, each time its
page loads or comes forward, and every few seconds while its page is open; git is only read. The review of a branch against another commit than HEAD follows its base:
when the branch was rebased, the record is carried over to the new base commit (carried()), under the
name it has. One against HEAD on a branch follows HEAD wherever it moves, a commit made on top as an
amend or a rebase (follows_head()): what a commit took leaves it, and what was accepted of the rest stays
accepted.

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import json, os, pathlib, re, subprocess, tempfile, threading, time

KIND = 'git'
# Tried before a session's, which takes any record.
ORDER = 10
# The HEAD of each git review's work tree as its page's poll found it last, by review (head_moved()).
heads_seen = {}
# When each git review's last search for its files ended (or, while none has, started), by review, and how
# many seconds its page's poll leaves after one before the next; the reviews being searched now, quietly or
# not (rescan()). Counted from the end: in a large repository a search can take longer than the gap.
searched = {}
search_gap = 6
searching = set()


def opened(review):
    """The source of a review whose record is a git review's; None for another's."""
    info = git_info(review.record)
    return Source(review, info) if info else None


def info_of(record):
    """What the review in the record is of, if it is a git review's: git.json; else None."""
    return git_info(record)


def records():
    """The git reviews' records, each with what it is of."""
    return [(place.parent, info) for place in sorted(redpen.store.glob('git-*/git.json'))
            for info in [git_info(place.parent)] if info]


def owned_by(session):
    """The git reviews made from the session: their comments reach it as its own do."""
    return [folder.name for folder, info in records() if info.get('owner') == session]


class Source:
    """What a git review is, for the review page: its changes are anyone's, its title and top are its work
    tree's, its comments reach the session that ran --git last (its owner), and it follows its base."""
    kind = 'git'
    # The overview is asked for by Describe alone, and drafts no commit message with it; its Commit drafts
    # one by its owner's mod (note_commit_ask()).
    asks_at_turn_end = False
    drafts_with_overview = False
    keeps_outline_with_edits = False
    whose_changes = 'the changes they accepted, whoever made them,'
    nothing_to_commit = 'Nothing accepted is to commit there now.'
    before_words = ' at the base commit'
    # Reject writes into the work tree; Commit commits it.
    can_reject = True
    can_commit = True

    def __init__(self, review, info):
        self.review = review
        # What it is of: {repo, base, spec, branch, title, owner, updated, rebased}; review.git, as the
        # functions here read it.
        review.git = info

    def info(self):
        return self.review.git

    def reached_session(self):
        """The session its comments reach: the one that ran --git last ('' where none did)."""
        return self.review.git.get('owner') or ''

    def top(self):
        return self.review.git['repo'].rstrip('/') + '/'

    def disk_place(self, key, file):
        return pathlib.Path(file['path'])

    def other_text(self, path, name):
        """A file the review has no change in, as every text of it reads: as it is on disk."""
        return redpen.read_bytes(pathlib.Path(path))

    def is_other(self, path):
        """A file of the work tree is the work's, wherever it is."""
        return False

    def is_edited_elsewhere(self, key, file, disk, disk_signature):
        """Its changes are anyone's: none is edited elsewhere."""
        return False

    def take_others_changes(self):
        pass

    def checkpoint(self):
        """A commit moves the review over, as it follows HEAD (after_commit(), on_poll())."""
        return None

    def follow_write(self, key, file, place):
        pass

    def listing_extra(self):
        """What the page's listing says of it: a git review, and the last move to another base commit,
        {from, to, time, isAhead}."""
        return {'isGit': True, 'canReject': True, 'canCommit': True, 'hasTree': True, 'rebased': self.review.git.get('rebased')}

    def changes_named(self):
        return f"the changes in {self.review.git['repo']} against {self.review.git['spec']}"

    def diff_hint(self):
        return f" (`git -C {self.review.git['repo']} diff {self.review.git['base']}`, and its untracked files)"


    def is_outline_old(self, outline):
        """Whether the work changed since the overview was asked for: any change, a work file's text not the
        one it saw (seen; the review's own writes follow it); one kept before seen was never is."""
        review = self.review
        seen = outline.get('seen')
        if not isinstance(seen, dict):
            return False
        now = review.texts_seen(is_kept=False)
        # A file it saw that has no change left now (all of it rejected, say): its text as it reads.
        for gone in set(seen) - set(now):
            try:
                file = review.file(gone)
            except redpen.Refusal:
                continue
            place = review.places(gone, file)['disk']
            now[gone] = review.disk_hash(file, place, redpen.signature(place))
        return seen != now

    def commit_asked(self):
        """No commit message is asked with the overview: its changes are anyone's."""
        return ''

    def note_commit_ask(self, moment):
        """The page's Commit asked for a message: named in its owner's record (review/git-commit-asks.json),
        where that session's mod looks, and drafts it with --session naming this review."""
        asks = redpen.shared('channel').session_record(self.reached_session()) / 'review' / 'git-commit-asks.json'
        asks.parent.mkdir(parents=True, exist_ok=True)
        redpen.write_atomic(asks, json.dumps({**(redpen.read_json(asks, {}) or {}), self.review.session: moment}).encode())

    def after_commit(self):
        """A commit made from the page: against HEAD, the review follows it at once, what it took leaving it."""
        followed(self.review)

    def set_scope(self, paths, docs):
        """Its paths are files or folders of its work tree, its changes there alone; docs, its Markdown files
        and its specs' files alone, among the paths if any: kept as given, those outside the tree not."""
        review = self.review
        top = review.git['repo'].rstrip('/')
        kept, missed = [], []
        for path in dict.fromkeys(os.path.realpath(path).rstrip('/') for path in paths):
            (kept if path == top or path.startswith(f'{top}/') else missed).append(path)
        missed = [(path, 'outside the work tree') for path in missed]
        if kept or docs:
            redpen.write_atomic(review.folder / 'scope.json', json.dumps({'time': redpen.now(), 'paths': kept, 'docs': bool(docs)}, indent=1).encode())
        else:
            (review.folder / 'scope.json').unlink(missing_ok=True)
        return kept, missed

    def scope_said(self, kept, docs):
        """What the command says of its scope: how many files it shows, and which."""
        if not kept and not docs:
            return "The review shows the work tree's every change."
        shown = len(self.review.listing()['files'])
        which = 'the docs in the paths named' if docs and kept else 'its docs' if docs else 'those in the paths named'
        return f"The review shows {shown} file{'s' if shown != 1 else ''}: {which}."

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
        """Its files are found anew as its page loads, or comes forward: the page shows those it has at
        once, and the others as they are found."""
        heads_seen[self.review.session] = head_of(self.review)
        rescan(self.review, lock)

    def on_poll(self, lock):
        """A commit, an amend or a rebase made while its page is open moves it over behind the page. A
        file that changed since its files were last found is looked for every few seconds, quietly: the
        page says nothing of a search that mostly finds none."""
        if head_moved(self.review):
            # A search under way may have started before HEAD moved: the next poll asks again.
            if not rescan(self.review, lock):
                heads_seen.pop(self.review.session, None)
        elif time.monotonic() - searched.get(self.review.session, 0) >= search_gap:
            rescan(self.review, lock, is_quiet=True)


def git_info(record):
    """What the git review in the record is of; None for a session's record."""
    info = redpen.read_json(record / 'git.json')
    return info if isinstance(info, dict) and all(isinstance(info.get(n), str) for n in ('repo', 'base', 'spec')) else None


def git_review(folder, spec, owner, scope=None):
    """Makes the git review of the folder's repository against the commit its work tree and spec both
    come from, or refreshes the one there is, carried over to that commit if its branch was rebased,
    and makes owner the session its comments reach. With no spec, it is the branch's upstream, else
    HEAD. scope: the paths the command scopes it to, which alone are looked in, else the scope it has.
    Returns the record's name."""
    top = redpen.git(folder, 'rev-parse', '--show-toplevel')
    if top is None:
        raise redpen.Refusal(404, f'{folder} is in no git work tree.')
    top = pathlib.Path(os.fsdecode(top).rstrip('\n'))
    if spec is None:
        upstream = redpen.git(top, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}')
        spec = (upstream or b'').decode().strip() or 'HEAD'
    base = redpen.git(top, 'merge-base', spec, 'HEAD')
    if base is None:
        raise redpen.Refusal(404, f'{spec} names no commit that HEAD comes from.')
    base = base.decode().strip()
    branch = (redpen.git(top, 'rev-parse', '--abbrev-ref', 'HEAD') or b'').decode().strip()
    info = {
        'repo': str(top),
        'base': base,
        'spec': spec,
        'branch': branch,
        'title': titled(top, branch, spec, base),
        'owner': owner,
        'updated': redpen.now(),
    }
    name = record_named(info)
    old = git_info(redpen.store / name)
    if old and old['base'] != base:
        info = {**carried(redpen.store / name, base), 'owner': owner, 'updated': redpen.now()}
    elif old and old.get('rebased'):
        info['rebased'] = old['rebased']
    scanned(redpen.store / name, info, scope or scope_paths(redpen.store / name))
    (redpen.store / name / 'files').mkdir(parents=True, exist_ok=True)
    redpen.write_atomic(redpen.store / name / 'git.json', json.dumps(info, indent=1).encode())
    return name


def scope_paths(record):
    """The paths a git review is scoped to (review/scope.json, Review.scope()); None for all of it."""
    kept = redpen.read_json(record / 'review/scope.json', None)
    paths = kept.get('paths') if isinstance(kept, dict) else None
    return [path for path in paths if isinstance(path, str)] or None if isinstance(paths, list) else None


def titled(top, branch, spec, base):
    return f'{top.name}: {branch} against {spec} ({base[:10]})'


def branch_of(info):
    """The branch a git review is of; read out of the title of a record made before it was kept."""
    if isinstance(info.get('branch'), str):
        return info['branch']
    title = info.get('title') if isinstance(info.get('title'), str) else ''
    lead, tail = titled(pathlib.Path(info['repo']), '\0', info['spec'], info['base']).split('\0')
    return title[len(lead):-len(tail)] if title.startswith(lead) and title.endswith(tail) else ''


def is_against_head(info):
    """Whether a git review is against HEAD, or a commit HEAD names (HEAD~1, @^)."""
    return bool(re.fullmatch(r'(HEAD|@)([~^].*)?', info['spec']))


def is_followed(info):
    """Whether a git review follows its base: the review of a branch against another commit than its
    own HEAD. One against HEAD follows HEAD instead (follows_head()); with no branch checked out (a
    rebase half done is so) there is none to follow."""
    return not is_against_head(info) and branch_of(info) not in ('', 'HEAD')


def follows_head(info):
    """Whether a review against HEAD follows it: one of a branch, carried over to the commit HEAD is at
    wherever it moves, a commit made on top as an amend or a rebase, so that it is of the work not
    committed yet. With no branch checked out (a rebase half done is so) there is none to follow, and
    the review keeps its base."""
    return is_against_head(info) and branch_of(info) not in ('', 'HEAD')


def record_named(info):
    """The name of the record of the git review info describes: the one there is of the repository
    and the spec, of the same branch whatever its base when the review follows its base, else of the
    same base, or, against HEAD, of the same branch, which it follows; the one refreshed last of
    several. With none, a new name, of the base it starts from: a record keeps
    its name, and its page's URL, when its base moves."""
    def is_same(other):
        if (other['repo'], other['spec'], is_followed(other)) != (info['repo'], info['spec'], is_followed(info)):
            return False
        if is_followed(info):
            return branch_of(other) == info['branch']
        return other['base'] == info['base'] or branch_of(other) == info['branch'] and follows_head(other)

    found = [(str(other.get('updated') or ''), place.parent.name) for place in redpen.store.glob('git-*/git.json')
             for other in [git_info(place.parent)] if other and is_same(other)]
    if found:
        return max(found)[1]
    top = pathlib.Path(info['repo'])
    first = f"git-{re.sub(r'[^A-Za-z0-9_-]', '_', top.name)}-{redpen.sha(str(top).encode())[:6]}-{info['base'][:10]}"
    name, number = first, 1
    # Another review's: of another branch or spec that started from the same commit.
    while (redpen.store / name).exists():
        number += 1
        name = f'{first}-{number}'
    return name


def rebased_text(orig, accepted, new):
    """The new base's text with what was accepted put in again, orig → accepted, as a three-way merge
    does it, and whether it fit; where the two changed the same lines, or one of the three is no
    text (None: no file), the new base's text as it is. git merges temporary copies: the repository
    is not touched."""
    if accepted in (orig, new):
        return new, True
    if None in (orig, accepted, new):
        return new, False
    with tempfile.TemporaryDirectory(prefix='redpen-') as folder:
        for name, data in (('accepted', accepted), ('orig', orig), ('new', new)):
            pathlib.Path(folder, name).write_bytes(data)
        try:
            ran = subprocess.run(['git', 'merge-file', '-p', 'accepted', 'orig', 'new'], capture_output=True, cwd=folder)
        except OSError:
            return new, False
    return (new, False) if ran.returncode else (ran.stdout, True)


def carried(record, base):
    """Carries a git review's record over to another base commit, as its branch was rebased onto it.
    A file whose text is the same at both commits stays as it is. Of another, the new commit's text is
    the orig, and the baseline is that text with what was accepted put in again; where that does not
    fit, nothing of the file is accepted and the file is marked (uncarried) for the page to say so. A
    file that is the new commit's again, with nothing accepted, leaves the record. The comments and
    the journal stay, and the journal says what was done. Returns what the review is of now, as it
    wrote it to git.json. Under the channel's lock: the command and the server may both come here."""
    with redpen.shared('channel').locked(record / 'review/sent.jsonl'):
        info = git_info(record)
        if info['base'] == base:
            return info
        top = pathlib.Path(info['repo'])
        moved = redpen.git(top, 'diff', '--name-only', '-z', '--no-renames', '--ignore-submodules', info['base'], base, '--')
        # Without the old commit (pruned since), every file is looked at.
        moved = None if moved is None else {os.fsdecode(name) for name in moved.split(b'\0') if name}
        uncarried = dropped = 0
        for entry in sorted((record / 'files').glob('*.json')):
            file = redpen.read_json(entry)
            if not isinstance(file, dict) or not isinstance(file.get('path'), str):
                continue
            k, name = entry.stem, os.path.relpath(file['path'], top)
            if name.startswith('..') or moved is not None and name not in moved:
                continue
            # A submodule's file is compared with a commit of its own: the work tree's moving leaves it.
            if redpen.repository_top(os.path.dirname(file['path'])) not in (None, str(top)):
                continue
            places = {'orig': record / 'review/orig' / k, 'none': record / 'review/orig' / f'{k}.none',
                      'base': record / 'base' / k}
            orig, accepted = redpen.read_bytes(places['orig']), redpen.read_bytes(places['base'])
            new = redpen.committed_text(top, base, name) if file.get('link') else redpen.checked_out(top, base, name)
            # The record's own orig decides: a file carried before this was interrupted is not again.
            if new == orig:
                continue
            merged, is_carried = rebased_text(orig, accepted, new)
            on_disk = redpen.read_link_place(file['path']) if file.get('link') else redpen.read_bytes(pathlib.Path(file['path']))
            if merged == new and on_disk == new:
                for place in (entry, *places.values()):
                    place.unlink(missing_ok=True)
                dropped += 1
                continue
            for place, data in ((places['orig'], new), (places['base'], merged)):
                if data is None:
                    place.unlink(missing_ok=True)
                else:
                    redpen.write_atomic(place, data)
            if new is None:
                redpen.write_atomic(places['none'], b'')
            else:
                places['none'].unlink(missing_ok=True)
            mark = ({} if is_carried else {'uncarried': base}) | ({'link': True} if file.get('link') else {})
            if new is not None and not file.get('link'):
                # Executable as the new commit has it, and as accepted where that was another bit.
                was = file.get('executable') or {}
                is_on = (redpen.git(top, 'ls-tree', base, '--', name) or b'').startswith(redpen.executable_mode + b' ')
                mark['executable'] = {'orig': is_on, 'base': is_on if was.get('base') == was.get('orig') else was['base']}
            redpen.write_atomic(entry, json.dumps({'path': file['path'], 'new': new is None, **mark}).encode())
            uncarried += not is_carried
        moment = redpen.now()
        # Commits made on top (the new base comes from the old one), not a rebase: what they took left the review.
        is_ahead = redpen.git(top, 'merge-base', '--is-ancestor', info['base'], base) is not None
        line = {'id': f'{time.time_ns():x}', 'time': moment, 'action': 'rebase', 'key': None, 'path': '',
                'change': None, 'from': info['base'], 'to': base, 'uncarried': uncarried, 'dropped': dropped,
                'isAhead': is_ahead, 'isUndone': False}
        journal = redpen.read_json(record / 'review/journal.json', [])
        redpen.write_atomic(record / 'review/journal.json',
                     json.dumps((journal if isinstance(journal, list) else []) + [line], indent=1).encode())
        branch = branch_of(info)
        info = {**info, 'base': base, 'branch': branch, 'title': titled(top, branch, info['spec'], base),
                'updated': moment, 'rebased': {'from': info['base'], 'to': base, 'time': moment, 'isAhead': is_ahead}}
        redpen.write_atomic(record / 'git.json', json.dumps(info, indent=1).encode())
        return info


def followed(review):
    """Carries a git review that follows its base, or one against HEAD of a branch that moved (a commit
    made on top, an amend, a rebase), over to the commit its branch and spec both come from now, if that
    is another one. Says whether it was."""
    info = review.git
    if not info or not (is_followed(info) or follows_head(info)):
        return False
    # Against HEAD, still at the base: nothing to carry, and no git process under the records' lock.
    if follows_head(info) and info['spec'] in ('HEAD', '@') and redpen.head_commit(info['repo']) == info['base']:
        return False
    branch = (redpen.git(info['repo'], 'rev-parse', '--abbrev-ref', 'HEAD') or b'').decode().strip()
    base = (redpen.git(info['repo'], 'merge-base', info['spec'], 'HEAD') or b'').decode().strip()
    # Another branch is checked out, or none: its base is not this review's.
    if branch != branch_of(info) or not base or base == info['base']:
        return False
    review.git = carried(review.record, base)
    return True


def scanned(record, info, paths=None):
    """Adds to a git review's record each file that differs from the base commit now, tracked or not
    (ignored ones apart), with that commit's text as its orig and its baseline; and of each submodule
    that differs, each of its files that differs from the commit the base keeps for it, with that
    commit's text. A file the record has stays as it is, so what was accepted stays accepted. paths: the
    review's scope (absolute paths, files or folders), the only places git looks at; None for the whole
    work tree. Returns how many it added."""
    top = pathlib.Path(info['repo'])
    # The work tree and, under it, each submodule that differs, with the commit to compare it with:
    # the one the base keeps for it.
    found, trees = [], [(top, info['base'])]
    while trees:
        tree, base = trees.pop(0)
        specs = pathspecs(tree, paths)
        if specs == []:
            continue
        listed = changed_files(tree, base, specs)
        if listed is None:
            if tree == top:
                raise redpen.Refusal(404, f'git could not compare {top} with {info["base"][:10]}.')
            continue
        files, submodules = listed
        found += [(tree, base, name, modes) for name, modes in sorted(files.items())]
        # A submodule checked out, whose base commit it has: one added or taken away is not followed.
        trees += [(tree / path, commit) for path, commit in submodules
                  if (tree / path / '.git').exists() and redpen.git(tree / path, 'cat-file', '-e', f'{commit}^{{commit}}') is not None]
        if len(found) > redpen.scanned_files:
            raise redpen.Refusal(413, f'{len(found)} files differ from {info["spec"]}: not a change to review file by file.')
    added = 0
    for tree, base, name, modes in found:
        place = tree / name
        k = redpen.key(str(place))
        entry = record / 'files' / f'{k}.json'
        is_link = redpen.link_mode in modes or place.is_symlink()
        if entry.exists() or place.is_dir() and not place.is_symlink():
            continue
        old_mode = modes[0] if modes else b''
        old = redpen.checked_out(tree, base, name, old_mode == redpen.link_mode)
        if old is not None and old_mode == redpen.link_mode:
            old = redpen.link_mark + old
        if old is None and not os.path.lexists(place):
            continue
        if old is None:
            redpen.write_atomic(record / 'review/orig' / f'{k}.none', b'')
        else:
            redpen.write_atomic(record / 'review/orig' / k, old)
            redpen.write_atomic(record / 'base' / k, old)
        kept = {'path': str(place), 'new': old is None, **({'link': True} if is_link else {})}
        if old is not None and not is_link:
            # As it was at the base commit, whether git kept it executable.
            kept['executable'] = {'orig': old_mode == redpen.executable_mode, 'base': old_mode == redpen.executable_mode}
        redpen.write_atomic(entry, json.dumps(kept).encode())
        added += 1
    return added


def pathspecs(tree, paths):
    """What of a work tree a scan looks at, as git pathspecs: the scope's paths in it, each literal, and the
    submodule of the tree each lies in, whose own scan then looks in it; None for all of the tree (no scope,
    or a path of it at or above the tree), [] for none of it. In Chromium's tree, of half a million files,
    git takes seconds to compare all of it, and a minute and more while a build runs; a scope's few
    folders take a tenth of a second."""
    if not paths:
        return None
    tree = str(tree).rstrip('/')
    found = []
    for path in sorted(paths):
        if path == tree or tree.startswith(f'{path}/'):
            return None
        if not path.startswith(f'{tree}/'):
            continue
        found.append(path)
        # The outermost submodule on the way up, the one the tree has a commit for: a pathspec of a file in it
        # does not match the submodule itself.
        folder, outermost = os.path.dirname(path), None
        while folder.startswith(f'{tree}/'):
            if os.path.lexists(os.path.join(folder, '.git')):
                outermost = folder
            folder = os.path.dirname(folder)
        if outermost:
            found.append(outermost)
    return [f':(literal){os.path.relpath(path, tree)}' for path in dict.fromkeys(found)]


def changed_files(top, base, specs=None):
    """What differs under the work tree at top from the base commit: the files, tracked or not
    (ignored ones apart), by their paths in it, each with its modes then and now, which say a link
    (120000), () for an untracked one; and the submodules that differ, (path, the commit the base
    keeps for it). specs: the pathspecs git looks at (pathspecs()), None for all of it. None where git
    cannot compare."""
    changed = redpen.git(top, 'diff', '--raw', '-z', '--no-renames', '--no-abbrev', base, '--', *(specs or []))
    untracked = redpen.git(top, 'ls-files', '--others', '--exclude-standard', '-z', '--', *(specs or []))
    if changed is None or untracked is None:
        return None
    parts = changed.split(b'\0')
    files, submodules = {}, []
    for header, name in zip(parts[0::2], parts[1::2]):
        if not header.startswith(b':'):
            continue
        old_mode, new_mode, old_commit = header[1:].split(b' ')[:3]
        if redpen.submodule_mode in (old_mode, new_mode):
            if old_mode == new_mode:
                submodules.append((os.fsdecode(name), old_commit.decode()))
            continue
        files[os.fsdecode(name)] = (old_mode, new_mode)
    for name in untracked.split(b'\0'):
        if name:
            files.setdefault(os.fsdecode(name), ())
    return files, submodules


def head_of(review):
    """The commit the HEAD of a git review's work tree is at; '' where git names none."""
    return redpen.head_commit(review.git['repo'])


def head_moved(review):
    """Whether the HEAD of a git review's work tree moved since its page last asked, as it loaded or by
    its poll: a commit, an amend or a rebase made while the page is open. With no HEAD kept for it (this
    code was loaded anew since, which forgets them), it may have: the page that polls loaded before."""
    head = head_of(review)
    was = heads_seen.get(review.session)
    heads_seen[review.session] = head
    return head != was


def rescan(review, lock, is_quiet=False):
    """Finds a git review's files anew behind the page, one search at a time, after carrying the
    record over to its new base if the branch was rebased, under the records' lock; a failure
    leaves those it has. The page says it is looking (the listing's isScanning) unless the search is
    a quiet one. Says whether it started one: not while another is under way."""
    def run():
        try:
            with lock:
                followed(review)
            scanned(review.record, review.git, scope_paths(review.record))
        except (redpen.Refusal, OSError):
            pass
        finally:
            with redpen.scans_lock:
                redpen.scans.discard(review.session)
                searching.discard(review.session)
                searched[review.session] = time.monotonic()

    with redpen.scans_lock:
        if review.session in searching:
            return False
        searching.add(review.session)
        searched[review.session] = time.monotonic()
        if not is_quiet:
            redpen.scans.add(review.session)
    threading.Thread(target=run, daemon=True).start()
    return True
