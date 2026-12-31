"""A review of two revisions of a repository: every file that differs between a base commit and a head
commit, no work tree's (review.py --git REPO --base REV --head REV), such as a GitHub PR's (with --pr, the
PR it is: owner/repo#N, its URL, or N for the origin remote's) or a Gerrit CL's (with --cl, the change it
is: its number, its URL or crrev.com/c/N). Its record, ~/.redpen/code/<name>/, is of a
git review's shape, revisions.json in place of git.json; the head's texts are kept in it (head/<key>),
where the page reads a file's newer text, as nothing on disk holds them: the repository may be a clone
with no files checked out.

Accept marks a change reviewed, the review's baseline as ever. There is nothing to reject into nor to
commit: neither is offered. A PR's review: its threads on GitHub show at their lines, each resolved or reopened
there on a click (with GITHUB_TOKEN); a comment made on it, or a reply in one of those threads, is a draft for GitHub, review/github-drafts.json,
which reaches no session, or, asked of the agent (Ask Claude), a conversation with the session that made the
review, which one action turns into such a draft (draft_thread()): Push sends the drafts as your pending review, which you submit on GitHub. The
review's text, which GitHub shows over those comments, is kept with the drafts: Claude writes it when the
page asks, you edit it there (review_text()), and a push sends it with them; Submit, in the page's drawer,
pushes and then submits the review on GitHub as a comment, an approval or a request for changes (submit()). Run again with another head (the PR got commits), the head's texts are read
anew and what was accepted stays, so a change still in the head stays reviewed; with another base (the
PR was rebased), what was accepted is put into the new base's text where it fits, as a git review's is
carried over (rebased_text() in plugins/git.py).

A PR and a CL are each a change on a forge, GitHub or Gerrit (the Source's forge, a GitHub or a Gerrit
below): what the review does with one, its drafts, its threads there and the ways to them, is the same
code for both, and each forge says what is its own, where its threads are and what it takes a comment on.
A CL's review differs so: its drafts are pushed to Gerrit as drafts of the user's there (Gerrit.push()),
or copied out to post by hand, and sent there by the user alone, so a thread is resolved by a reply
drafted in it; its work tree's review (--tree) keeps
the same drafts as the CL's own (drafts_place()); and the CL's description is a file of the
review, COMMIT_MSG, numbered as Gerrit numbers it, with the threads on it and on the patch set as a whole.

Either's review has a view beside it of what the change changed since an older version of it, chosen on the
page (views()): your last review, an older push of a PR, an older patch set of a CL. That version is taken
as if it were rebased onto the review's base (since_review()), so that what the branch went on with does
not show; what is accepted in either page is accepted in both, and the drafts are the same ones.

A kind of review for review.py (see load_kinds() there): redpen is review.py's names."""
import abc, datetime, difflib, functools, json, os, pathlib, re, subprocess, sys, threading, time, urllib.parse

KIND = 'revisions'
ORDER = 20
# A PR review's text is kept up to this many characters: GitHub takes 65536 of a review's body, and a push
# adds the comments it can place on no line.
review_text_chars = 40000
# How many comments one review.py --draft may keep.
drafted_comments = 50
# What a thread is placed by on the page: a comment's fields that say where it is.
placed_by = ('key', 'path', 'side', 'start', 'end', 'quote', 'nth', 'before', 'after', 'anchor', 'anchorSide', 'isFile',
             'item', 'folder', 'shown')


def opened(review):
    """The source of a review whose record is a review of two revisions; None for another's."""
    info = info_of(review.record)
    return Source(review, info) if info else None


def info_of(record):
    """What the review in the record is of: revisions.json, {repo, base, head, pr, title, owner, updated};
    a CL's, with no pr, {cl: its Gerrit host and number, <host>#<N>, project, patchSet: the CL's latest when
    the review was made}; left, the head it was of before this one, once that moved; since, of a view since
    an older version of the change, that version ({id, commit, parent, label, …}, since_review()). None for
    another kind's record."""
    info = redpen.read_json(record / 'revisions.json', None)
    return info if isinstance(info, dict) and all(isinstance(info.get(n), str) for n in ('repo', 'base', 'head')) else None


def records():
    return [(place.parent, info) for place in sorted(redpen.store.glob('*/revisions.json'))
            for info in [info_of(place.parent)] if info]


def owned_by(session):
    """The reviews of two revisions made from the session: their comments reach it as its own do."""
    return [folder.name for folder, info in records() if info.get('owner') == session]


def tied_views():
    """The views of another review, each with that one's name, whose session their comments reach: a PR's or
    a CL's view since an older version of it (since_review()), or a copy of one, the whole change's review,
    named from the change and the clone. One whose whole change's review is gone is left out."""
    found = []
    for folder, info in records():
        kind = next((kind for kind in ('pr', 'cl') if info.get(kind)), None)
        if info.get('since') and kind:
            slug, number = info[kind].split('#')
            whole = change_name(kind, slug, number, info['repo']) + ('-tree' if info.get('tree') else '')
            if whole != folder.name and (redpen.store / whole / 'files').is_dir():
                found.append((folder.name, whole))
    return found


def change_name(kind, slug, number, top):
    """The record's name of a review of a PR or a CL ('pr' or 'cl' its kind), whatever its revisions: by the
    change and the clone it is read from."""
    return f"{kind}-{re.sub(r'[^A-Za-z0-9_-]', '_', slug)}-{number}-{redpen.sha(str(top).encode())[:6]}"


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


def cl_of(repo, cl):
    """The CL's Gerrit host and number, from its number, its URL or crrev.com/c/N; a number alone is on the
    host depot_tools keeps for the branch whose change it is (branch.<name>.gerritserver beside
    gerritissue), else on Gerrit's default one (base/gerrit.py's HOST)."""
    gerrit = redpen.shared('gerrit')
    found = gerrit.named(cl)
    if not found:
        raise redpen.Refusal(400, f'--cl {cl}: not a number, a Gerrit change URL or crrev.com/c/N')
    host, number = found
    if not host:
        said, branch = cl_branch(repo, number)
        host = re.sub(r'^https?://|/+$', '', said.get(f'{branch}.gerritserver', '').strip()) or gerrit.HOST
    return host, number


def cl_branch(repo, number):
    """What depot_tools keeps of the clone's branches' changes (git config's branch.<name>.gerritissue and
    .gerritserver, each by its name), and the name there of the branch the CL of that number is on,
    branch.<name>; None where no branch is its."""
    kept = (redpen.git(repo, 'config', '--get-regexp', r'^branch\..*\.gerrit(issue|server)$') or b'').decode()
    said = dict(line.split(' ', 1) for line in kept.splitlines() if ' ' in line)
    return said, next((name[:-len('.gerritissue')] for name, value in said.items()
                       if name.endswith('.gerritissue') and value.strip() == str(number)), None)


def cl_head(top, number):
    """What a CL's review is of where no head is named: the CL's own branch in the clone, as depot_tools
    keeps it; else what is checked out."""
    branch = cl_branch(top, number)[1]
    return f"refs/heads/{branch[len('branch.'):]}" if branch else 'HEAD'


def moved_commits(info):
    """Of a work tree's CL review, the commits it is of now where they moved since the record was read,
    {base, head}; else None. Its head is the CL's branch as it is now, its base that commit's parent, as
    revisions_review() takes them: a rebase of the branch moves the base, and the work tree compared with
    the old one would differ in every file the new base brought in."""
    top, number = pathlib.Path(info['repo']), info['cl'].split('#')[1]
    ref = cl_head(top, number)
    commits = {name: (redpen.git(top, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}') or b'').decode().strip()
               for name, rev in (('base', f'{ref}^'), ('head', ref))}
    if not all(commits.values()) or all(commits[name] == info[name] for name in commits):
        return None
    return commits


def elsewhere(info):
    """Of a work tree's CL review, why its work tree is not the CL's where it is not: the checkout's HEAD
    has not the CL's head commit, another CL's branch checked out in a clone several CLs share, whose work
    tree compared with this CL's base would show this CL's files taken away and the other's changes added.
    A branch stacked on the CL's has it, and is read. None where the work tree is the CL's."""
    top = pathlib.Path(info['repo'])
    if redpen.git(top, 'merge-base', '--is-ancestor', info['head'], 'HEAD') is not None:
        return None
    on = (redpen.git(top, 'symbolic-ref', '--short', '-q', 'HEAD') or b'').decode().strip()
    if not on:
        on = f"a detached HEAD at {(redpen.git(top, 'rev-parse', '--short', 'HEAD') or b'').decode().strip()}"
    branch = cl_branch(top, info['cl'].split('#')[1])[1]
    return f"The work tree is on {on}, not this CL's {branch[len('branch.'):] if branch else info['head'][:10]}"


def checked_out_head(top):
    """The commit the clone has checked out, and the branch, where one is: what a checkout or a rebase
    moves."""
    return tuple((redpen.git(top, *args) or b'').decode().strip()
                 for args in (('rev-parse', '--verify', '--quiet', 'HEAD'), ('symbolic-ref', '-q', 'HEAD')))


def revisions_review(folder, base, head, pr, owner, cl=None, tree=False, told=None):
    """Makes the review of the repository's base..head (the commits both name), or brings the one there
    is up to them: of a PR or a CL, the one of that change, whatever its revisions; else the one of those
    revisions. With no base, of the head's own change, from its parent. owner is the session its comments
    reach. With tree, of a CL only: the newer texts are the work tree's as they are now, the CL's commit
    with the edits not committed yet, so that its threads stand at their lines in the code being reworked;
    a review of its own beside the CL's, read anew as its page loads (reread()). told, what Gerrit says of
    the CL, where it was just asked. Returns the record's name."""
    top = redpen.git(folder, 'rev-parse', '--show-toplevel')
    if top is None:
        raise redpen.Refusal(404, f'{folder} is in no git repository.')
    top = pathlib.Path(os.fsdecode(top).rstrip('\n'))
    if pr and cl:
        raise redpen.Refusal(400, 'A review is of a PR or of a CL, not of both.')
    if tree and not cl:
        raise redpen.Refusal(400, "--tree is a CL's: the work tree with the CL's threads.")
    if cl and not head:
        head = cl_head(top, cl_of(top, cl)[1])
    commits = {}
    for name, rev in (('base', base or f'{head}^'), ('head', head)):
        found = redpen.git(top, 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}')
        if found is None:
            raise redpen.Refusal(404, f'{rev} names no commit in {top}.')
        commits[name] = found.decode().strip()
    slug, number = pr_of(top, pr) if pr else cl_of(top, cl) if cl else (None, None)
    # Of a PR or a CL, named by it and the clone it is read from, whatever its revisions; else by those.
    name = (change_name('pr' if pr else 'cl', slug, number, top) + ('-tree' if tree else '') if slug else
            f"revs-{re.sub(r'[^A-Za-z0-9_-]', '_', top.name)}-{redpen.sha(str(top).encode())[:6]}-{commits['base'][:10]}-{commits['head'][:10]}")
    record = redpen.store / name
    old = info_of(record)
    title = f'{slug}#{number}' if pr else f'crrev.com/c/{number}' if cl else f"{top.name}: {commits['base'][:10]}..{commits['head'][:10]}"
    info = {'repo': str(top), **commits, 'pr': f'{slug}#{number}' if pr else None, 'title': title, 'owner': owner,
            'updated': redpen.now(), **({'rebased': old['rebased']} if old and old.get('rebased') else {}),
            **({'tree': True} if tree else {})}
    left = old and (old['head'] if old['head'] != commits['head'] else old.get('left'))
    if left and slug and not tree:
        info['left'] = left
    described = None
    if cl:
        # The change as Gerrit has it now, asked before the review is made: its project names it, and its
        # description is one of the review's files.
        told = told or Gerrit.asked(record, slug, number)
        change = told['data']['change']
        info.update(cl=f'{slug}#{number}', project=change['project'], patchSet=change['patchSet'],
                    title=f"{change['project']}#{number}" + (' in the work tree' if tree else ''))
        described = told['data']['message']
    if tree and (why := elsewhere(info)):
        raise redpen.Refusal(409, f'{why}: check it out to review its work tree.')
    (record / 'files').mkdir(parents=True, exist_ok=True)
    if old and old['base'] != commits['base']:
        info['rebased'] = {'from': old['base'], 'to': commits['base'], 'time': redpen.now(), 'isAhead': False}
    if described is None:
        read(record, info, old)
    else:
        read_cl(record, info, old, described)
    redpen.write_atomic(record / 'revisions.json', json.dumps(info, indent=1).encode())
    return name


def read_cl(record, info, old, described, texts=None, known=None):
    """Writes a CL's files into its record, as read() does: the CL's description is one, a file no commit
    has, the head's text of it what Gerrit shows. Of a work tree's review (tree), the newer texts are the
    work tree's, its untracked files among them: texts, as tree_texts() read them, else read now."""
    top = pathlib.Path(info['repo'])
    if info.get('tree'):
        texts = tree_texts(info) if texts is None else texts
        # A file the record has that no longer differs reads as it is on disk, its base's text again.
        names, newer = sorted(texts), lambda name: texts[name] if name in texts else redpen.read_bytes(top / name)
    else:
        names, newer = changed_names(top, info), lambda name: redpen.checked_out(top, info['head'], name)
    newest = lambda name: described.encode() if name == Gerrit.message_file else newer(name)
    if known is None:
        known = gathered(record, info, names + [Gerrit.message_file], newest)
    read(record, info, old, known=known)
    return known


def tree_texts(info):
    """The work tree's text of each file that differs from the review's base, tracked or not, by its path;
    None for one taken away. An untracked file is the CL's only where it lies in the folder of a file the
    CL changes, or under it: a checkout holds untracked files that are no CL's (what a gclient sync for
    another branch's DEPS left, a third_party library's sources), and a new file elsewhere is the CL's once
    git knows of it (git add -N). The repository's top counts for its own files alone, else every folder is
    under it. An untracked file in a hidden folder is a tool's own (an agent's .claude/settings.local.json,
    a test runner's .wptcache/). Either is None, so a record that has one lets it go.
    In Chromium's work tree git takes seconds to say which: never under the records' lock."""
    top = pathlib.Path(info['repo'])
    files = redpen.KINDS['git'].changed_files(top, info['base'])
    if files is None:
        raise redpen.Refusal(404, f"git could not compare {top} with {info['base'][:10]}.")
    cl_folders = {pathlib.PurePath(name).parent for name in changed_names(top, info)}
    is_in_cl_folder = lambda path: path.parent in cl_folders or any(
        folder.parts and path.is_relative_to(folder) for folder in cl_folders)
    is_not_cl_s = lambda name, modes: modes == () and (
        any(part.startswith('.') for part in pathlib.PurePath(name).parts[:-1]) or not is_in_cl_folder(pathlib.PurePath(name)))
    return {name: None if is_not_cl_s(name, modes) else redpen.read_bytes(top / name)
            for name, modes in files[0].items() if not (top / name).is_dir()}


def reread(review, lock):
    """Reads a work tree's CL review anew from the work tree, behind its page (read_behind()): git is only
    read, outside the records' lock, which every review's page waits on, and the record is written under
    it. Gerrit's description is the one it had. Its view since an older patch set (since_review()) is
    read with it, whichever of the two pages loads."""
    tree_record = review.record.with_name(review.record.name.removesuffix(since_suffix))

    def run():
        info = old = info_of(tree_record)
        moved = moved_commits(info)
        # Another branch checked out: nothing is read, the texts read last stay, and the page says why.
        # A move of the CL's branch waits too, to be taken with the work tree it is read with.
        why = elsewhere({**info, **(moved or {})})
        elsewhere_said[tree_record.name] = why
        if why:
            return
        # What is checked out as the read starts: a checkout or rebase under way moves HEAD while git
        # reads, and a read across it mixes the two branches' files, the other's taken for the CL's.
        checked = checked_out_head(pathlib.Path(info['repo']))
        if moved:
            info = {**old, **moved, 'updated': redpen.now()}
            if moved['base'] != old['base']:
                info['rebased'] = {'from': old['base'], 'to': moved['base'], 'time': redpen.now(), 'isAhead': False}
        described = redpen.read_bytes(tree_record / 'head' / redpen.key(str(pathlib.Path(info['repo']) / Gerrit.message_file)))
        if described is not None:
            described = described.decode('utf-8', 'replace')
            texts = tree_texts(info)
            # git read outside the lock; only the record's own files are written under it.
            names = sorted(texts) + [Gerrit.message_file]
            newest = lambda name: (described.encode() if name == Gerrit.message_file else
                                   texts[name] if name in texts else redpen.read_bytes(pathlib.Path(info['repo']) / name))
            known = gathered(tree_record, info, names, newest)
            if checked_out_head(pathlib.Path(info['repo'])) != checked or moved_commits(old) != moved:
                # HEAD or the CL's branch moved while it was read: nothing written, read again at a later poll.
                read_again_soon(tree_record.name)
                return
            with lock:
                read_cl(tree_record, info, old, described, texts, known)
                if moved:
                    write_changed(tree_record / 'revisions.json', json.dumps(info, indent=1).encode())
            since_review(tree_record, lock)

    read_behind(tree_record.name, run)


def read_behind(name, run):
    """Reads a review anew behind its page (run()), which shows the new texts at its next poll, at most once
    in reread_gap seconds, name the whole change's review of the page's."""
    with fetching_lock:
        if name in rereading or time.monotonic() - reread_at.get(name, -reread_gap) < reread_gap:
            return
        rereading.add(name)
        reread_at[name] = time.monotonic()

    def told():
        try:
            run()
            refused.pop(name, None)
        except (redpen.Refusal, OSError) as e:
            # Behind the page, which keeps showing what it had: said in the server's log, once until it
            # changes, as the poll asks again every reread_gap seconds.
            if refused.get(name) != str(e):
                refused[name] = str(e)
                print(f'redpen: {name} not read again: {e}', file=sys.stderr)
        finally:
            with fetching_lock:
                rereading.discard(name)

    threading.Thread(target=told, daemon=True).start()


def read_again_soon(name):
    """Has the review read anew at its page's next poll, not reread_gap seconds after its last read."""
    with fetching_lock:
        reread_at.pop(name, None)


def since_review(whole, lock, version=None):
    """Makes, or brings up to the whole change's review (its record, whole), the view of it since an older
    version of the change: a review of its own beside it (its name the whole's and since_suffix), of the
    same newer texts, whose older ones are that version's as if it were rebased onto the review's base
    (replayed()), so that it shows what the change changed since and nothing the base brought in. Every
    file of the whole's review is in it, the unchanged ones too, so that a thread stands at its lines in
    both. version, one of the forge's versions(), else the one it is of (Source.current_version()): its
    commit is fetched where the clone has it not, and git read, outside the records' lock. Made for
    another version, what was accepted stays where its text does. Whether there is a version to make it of."""
    record = whole.with_name(whole.name + since_suffix)
    with making_lock:
        source = redpen.Review(whole.name).source
        version = version or source.current_version()
        # Read again where the whole's review was made of other commits meanwhile.
        for _ in range(3):
            info = info_of(whole)
            if not version or not info:
                return False
            top, base, commit = pathlib.Path(info['repo']), info['base'], version['commit']
            if redpen.git(top, 'cat-file', '-t', commit) is None:
                source.forge.bring(version)
                for kept in (subject_of, is_only_rebased):
                    kept.cache_clear()
            parent = source.forge.parent_of(commit, base)
            if not parent:
                return False
            since = {**info, 'title': f"{source.forge.label()} {version['label'][:1].lower()}{version['label'][1:]}",
                     'since': {**{name: said for name, said in version.items() if name not in ('hint', 'isOff')}, 'parent': parent}}
            changed = changed_in(top, parent, commit)
            texts = functools.cache(lambda name: whole_texts(whole, info, name))
            names = sorted(kept_names(whole, top) | set(changed))
            # The description is of the change as it is now, no version's.
            older = lambda name: (texts(name)[1] if name == Gerrit.message_file and info.get('cl') else
                                  replayed(top, base, parent, commit, name, texts(name)[1]))
            known = gathered(record, since, names, lambda name: texts(name)[1], older)
            # A file the version made executable, or no longer, or made at all: its mode there, not the base's.
            for name, (was_mode, mode, *_) in changed.items():
                if was_mode != mode and name in known:
                    known[name][2]['base'] = mode == redpen.executable_mode
            runs = {name: alike_runs(known[name][0], texts(name)[0]) for name in names if known[name][0] != texts(name)[0]}
            with lock:
                now, old = info_of(whole), info_of(record)
                if not now or any(now[name] != info[name] for name in ('base', 'head')):
                    continue
                (record / 'files').mkdir(parents=True, exist_ok=True)
                (record / 'review').mkdir(parents=True, exist_ok=True)
                read(record, since, old, known=known, listed=set(names))
                write_changed(record / 'review' / 'base-runs.json', json.dumps(runs).encode())
                write_changed(record / 'revisions.json', json.dumps(since, indent=1).encode())
                share_scope(whole)
                if not old or any(old[name] != since[name] for name in ('base', 'head')) or (old.get('since') or {}).get('commit') != commit:
                    joined_mark(record).unlink(missing_ok=True)
                join_accepts(redpen.Review(record.name), is_read=True)
            return True
        return False


def whole_texts(whole, info, name):
    """A file's base text and its newer one, of the whole change's review: as its record has them, else, of a
    file it has not, the base's, which the newer text is too."""
    k = redpen.key(str(pathlib.Path(info['repo']) / name))
    if (whole / 'files' / f'{k}.json').exists():
        return redpen.read_bytes(whole / 'review/orig' / k), redpen.read_bytes(whole / 'head' / k)
    return (redpen.checked_out(pathlib.Path(info['repo']), info['base'], name),) * 2


def alike_runs(older, base):
    """The runs of lines an older version's text has alike with the base's, [[the first there, the first in
    the base, how many]], by which a place on the one is told on the other (Source.on_base())."""
    texts = [(text or b'').decode('utf-8', 'replace').split('\n') for text in (older, base)]
    blocks = difflib.SequenceMatcher(None, *texts, autojunk=False).get_matching_blocks()
    return [[block.a + 1, block.b + 1, block.size] for block in blocks if block.size]


def share_scope(whole):
    """Scopes the view since an older version, where there is one, to what the whole change's review is."""
    place = whole.with_name(whole.name + since_suffix) / 'review' / 'scope.json'
    if place.parent.is_dir():
        scope = redpen.read_bytes(whole / 'review' / 'scope.json')
        if scope is None:
            place.unlink(missing_ok=True)
        else:
            write_changed(place, scope)


@functools.lru_cache(maxsize=512)
def subject_of(top, commit, head):
    """The first line of a commit's message, None where the clone has it not: kept too, as every listing
    asks, till the review's head, head, is another, or a version is fetched."""
    said = redpen.git(top, 'log', '-1', '--format=%s', commit, '--')
    return said.decode('utf-8', 'replace').strip() if said else None


def changed_in(top, older, newer):
    """The files two commits differ in, with git's word of each: {name: [its mode in the older, in the newer,
    its text's hash in the older, in the newer, what became of it]}."""
    said = (redpen.git(top, 'diff', '--raw', '-z', '--no-abbrev', '--no-renames', '--no-ext-diff', older, newer, '--') or b'').split(b'\0')
    return {os.fsdecode(name): of.lstrip(b':').split() for of, name in zip(said[::2], said[1::2])}


@functools.lru_cache(maxsize=512)
def is_only_rebased(top, base, commit, head):
    """Whether a PR changes at its head what an older version of it changed, on another base alone: that
    version put onto the review's base (replayed()) is the head, so the view since it has nothing to show.
    Not by the two diffs, whose lines around a change are the base's. Kept as subject_of() keeps it."""
    parent = (redpen.git(top, 'merge-base', commit, base) or b'').decode().strip()
    if not parent:
        return False
    was, now = changed_in(top, parent, commit), changed_in(top, base, head)
    merged = []
    for name in was.keys() | now.keys():
        older, newer = was.get(name), now.get(name)
        if older and newer and older[1] != newer[1]:
            return False
        if not (older and newer) or older[2] != newer[2]:
            merged.append(name)
        elif older[3] != newer[3]:
            return False
    # What the base changed too, or one of the two alone, last: git is run for each.
    texts = ((name, redpen.checked_out(top, head, name)) for name in merged)
    return all(replayed(top, base, parent, commit, name, text) == text for name, text in texts)


def user_of(top, name):
    """Who the user is, by the clone's git configuration (name, github.user or user.name); read again as a
    page loads."""
    slot = (top, name)
    if slot not in users:
        users[slot] = (redpen.git(top, 'config', name) or b'').decode('utf-8', 'replace').strip() or None
    return users[slot]


def day_of(time, is_timed=False):
    """A forge's time as the menu of versions says it, here: Dec 14, its year where it is not this one, and
    with is_timed its hour; '' where it is none."""
    at = moment(time)
    if not at:
        return ''
    at = at.astimezone()
    year = '' if at.year == datetime.datetime.now().year else f' {at.year}'
    return f"{at:%b} {at.day}{year}{f', {at:%H:%M}' if is_timed else ''}"


def replayed(top, base, parent, commit, name, newer=None):
    """A file as a patch set has it, put onto another base, as git would rebase it: its own change (parent
    to commit) merged into the base's text. Where the two changed the same lines, git leaves a conflict,
    which whoever rebased resolved by hand: each is resolved here as newer (the text the view compares it
    with) comes closest to (resolved()), so that the view shows what that resolution changed and none of
    the base's lines as taken away. Without newer, both sides are kept, the base's first."""
    based, was, uploaded = (redpen.checked_out(top, rev, name) for rev in (base, parent, commit))
    if was == uploaded:
        return based
    if based == was or None in (based, was, uploaded):
        return uploaded
    # The three texts read from the repository's objects, nothing written. The conflicts' marks are
    # longer than git's own, so that a file holding git's marks is not misread, and in git's plain style
    # whatever merge.conflictStyle the user's configuration sets.
    try:
        ran = subprocess.run(['git', '-C', str(top), '-c', 'merge.conflictStyle=merge', 'merge-file', '-p',
                              f'--marker-size={marker_size}', '--object-id', *(f'{rev}:{name}' for rev in (base, parent, commit))],
                             capture_output=True, env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except OSError:
        return uploaded
    # merge-file exits with the number of conflicts, a negative number where it failed.
    if ran.returncode == 0:
        return ran.stdout
    if not 0 < ran.returncode < 128:
        return uploaded
    return resolved(ran.stdout, newer)


marker_size = 17


def resolved(merged, newer):
    """A merge's text with each conflict resolved as newer comes closest to: the base's side, the patch
    set's, both in either order, or both with the lines after the conflict between them too, where both
    added a block ending as the text goes on (two functions, each with the closing brace and blank line
    git's merge left after the conflict). Conflicts are taken one by one, the others as they stand; each
    starts with both sides kept, the base's first, which is also what stays without newer."""
    # parts: the lines both sides agree on, a list, and between them each conflict, a tuple of the base's
    # lines and the patch set's.
    parts, side = [[]], None
    for line in merged.splitlines(keepends=True):
        mark = line.rstrip(b'\r\n')
        if side is None and mark.startswith(b'<' * marker_size):
            parts.append(([], []))
            side = 0
        elif side == 0 and mark == b'=' * marker_size:
            side = 1
        elif side == 1 and mark.startswith(b'>' * marker_size):
            parts.append([])
            side = None
        elif side is None:
            parts[-1].append(line)
        else:
            parts[-1][side].append(line)

    def ways(index):
        ours, theirs = parts[index]
        after = parts[index + 1] if index + 1 < len(parts) else []
        between = [after[:n] for n in range(1, 4) if n <= len(after) and ours and theirs]
        return [ours + theirs, theirs, ours, theirs + ours, *(ours + lines + theirs for lines in between)]

    conflicts = [i for i, part in enumerate(parts) if isinstance(part, tuple)]
    chosen = {i: ways(i)[0] for i in conflicts}
    text = lambda: b''.join(b''.join(chosen[i] if i in chosen else part) for i, part in enumerate(parts))
    if newer is not None and len(conflicts) <= 20:
        wanted = newer.splitlines(keepends=True)
        for i in conflicts:
            costs = []
            for way in ways(i):
                chosen[i] = way
                costs.append((unlikeness(text().splitlines(keepends=True), wanted), len(costs), way))
            chosen[i] = min(costs)[2]
    return text()


def matched(a, b):
    """For each line of b, the index of a's line it is, or None for one added. An added or removed run that
    reads the same a line lower (a function with the blank line before or after it) is taken at its lowest
    place, as git takes it, so that each pair of a file's texts places the same run alike."""
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    ops = [(op, i1 + head, i2 + head, j1 + head, j2 + head) for op, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, a[head:len(a) - tail], b[head:len(b) - tail], autojunk=False).get_opcodes() if op != 'equal'] + [('end', len(a), len(a), len(b), len(b))]
    found, i, j = [None] * len(b), 0, 0
    for (op, i1, i2, j1, j2), following in zip(ops, ops[1:] + [None]):
        # What a run before it slid over is taken already: i and j say how far.
        while i < i1 and j < j1:
            found[j] = i
            i, j = i + 1, j + 1
        if op == 'end':
            break
        run, i, j = (b, j1, j2) if op == 'insert' else (a, i1, i2), i2, j2
        lines, start, end = run
        while op in ('insert', 'delete') and i < following[1] and j < following[3] and lines[start] == lines[end]:
            # The run's first line is the text's own, and the one after the run is the run's.
            found[start if op == 'insert' else j] = i if op == 'insert' else start
            start, end, i, j = start + 1, end + 1, i + 1, j + 1
    return found


def inverse(found):
    return {i: j for j, i in enumerate(found) if i is not None}


def carried_accept(older, was, now, newer, other_older, other, is_to_since):
    """What is accepted of a file in one of a CL work tree's two views (other), once the same was done
    there as took the accepted text of the other view from was to now. Each view measures the same newer
    text from an older one of its own (older, other_older: the base's, the patch set's), so they cut the
    same lines into other changes: what is shared is each line. A line of the newer text accepted, or no
    longer, is so in both, where both show it as added; a line taken away too, where both older texts have
    it. The rest stays as it was: accepting what changed since the patch set leaves the lines the patch set
    itself brought to review in the whole CL.

    The view since the patch set also shows what the whole CL cannot, being gone from both its texts: lines
    of the patch set taken away since, or put back as the base has them. They go with the whole CL's change
    they are in or beside (is_to_since), once all of that is accepted, as all of them do once the whole
    file is. The other way round they stay that view's own. Texts as bytes, or None for no file."""
    if older == other_older and other == was:
        return now
    if is_to_since and now == newer != older:
        return newer
    if any(text and b'\0' in text[:8000] for text in (older, was, now, newer, other_older, other)):
        # No lines to tell apart: the whole file, where the whole CL's accepted text is the one this began from.
        if is_to_since:
            return other_older if now == older and other == newer else other
        return now if other == was or was == newer == other else other
    x, a, b, h, y, o = ((text or b'').splitlines(keepends=True) for text in (older, was, now, newer, other_older, other))
    before, after = matched(a, h), matched(b, h)
    done = matched(a, b)
    undone = inverse(done)
    # The newer text's lines accepted by the action, and those no longer.
    on = {n for n, at in enumerate(after) if at is not None and done[at] is None}
    off = {n for n, at in enumerate(before) if at is not None and at not in undone}
    in_x, in_y = matched(x, h), matched(y, h)
    of_y = inverse(in_y)
    x_to_y = inverse(matched(x, y))
    y_known = set(x_to_y.values())
    # The other view's accepted text, a line at a time: [line, its place in the newer text, its place in the older one].
    in_h = inverse(matched(o, h))
    y_at = matched(y, o)
    kept = [[line, in_h.get(at), y_at[at]] for at, line in enumerate(o)]
    # Of one the newer text has, only its place there counts.
    for each in kept:
        if each[1] is not None:
            each[2] = in_y[each[1]]
    a_to_o = inverse(matched(a, o))
    before_h = inverse(before)
    dropped = {id(kept[a_to_o[at]]) for at in range(len(a)) if at not in undone and at not in before_h and at in a_to_o}
    x_of_a = matched(x, a)
    # The older text's lines whose removal the action accepted, and those it no longer does.
    x_h = inverse(in_x)
    x_on = {x_of_a[at] for at in range(len(a)) if at not in undone and x_of_a[at] is not None and x_of_a[at] not in x_h}
    x_of_b = matched(x, b)
    x_off = {x_of_b[at] for at in range(len(b)) if done[at] is None and x_of_b[at] is not None and x_of_b[at] not in x_h}
    kept = [each for each in kept if each[1] is not None or id(each) not in dropped]
    kept = [each for each in kept if each[1] is None or each[1] not in off or in_y[each[1]] is not None]

    def put(n):
        """The newer text's line n, accepted: after the lines before it, and what it takes the place of."""
        if any(each[1] == n for each in kept):
            return
        ahead = min((in_y[m] for m in range(n + 1, len(h)) if in_y[m] is not None), default=len(y))
        at = max((i + 1 for i, each in enumerate(kept) if each[1] is not None and each[1] < n), default=0)
        while at < len(kept) and kept[at][1] is None and (kept[at][2] is None or kept[at][2] < ahead):
            at += 1
        kept.insert(at, [h[n], n, None])

    def put_back(m, above=None):
        """The older text's line m, its removal to review again: under the newer text's line above it in the
        view of the action (above), as far as the older text's own order lets it."""
        if any(each[2] == m for each in kept):
            return
        first = max((i + 1 for i, each in enumerate(kept) if each[2] is not None and each[2] < m), default=0)
        last = min((i for i, each in enumerate(kept) if each[2] is not None and each[2] > m), default=len(kept))
        at = next((i + 1 for i, each in enumerate(kept) if above is not None and each[1] == above), first)
        kept.insert(max(first, min(at, last)), [y[m], None, m])

    for n in sorted(on):
        if in_y[n] is None:
            put(n)
    after_h, above = inverse(after), None
    for at, m in enumerate(x_of_b):
        if m in x_off and m in x_to_y and x_to_y[m] not in of_y:
            put_back(x_to_y[m], above)
        above = after_h.get(at, above)
    if is_to_since:
        # Where in the newer text each line of the base taken away was.
        gap = lambda at, places: next((places[m] for m in range(at, -1, -1) if m in places), -1) + 1
        gaps_on, gaps_off = ({gap(m, x_h) for m in side} for side in (x_on, x_off))
        accepted = {n for n, at in enumerate(after) if at is not None}
        x_left = {gap(m, x_h) for m in x_of_b if m is not None and m not in x_h}
        for y1, y2, h1, h2 in blocks_of(in_y, len(y)):
            hidden = [m for m in range(y1, y2) if m not in y_known]
            unseen = [n for n in range(h1, h2) if in_x[n] is not None]
            if not hidden and not unseen:
                continue
            seen = [n for n in range(h1, h2) if in_x[n] is None] if h1 < h2 else \
                [n for n in (h1 - 1, h1) if 0 <= n < len(h) and in_x[n] is None]
            gaps = set(range(h1, h2 + 1))
            if any(n in off for n in seen) or gaps & gaps_off:
                for m in hidden:
                    put_back(m)
            elif (any(n in on for n in seen) or gaps & gaps_on) and all(n in accepted for n in seen) and not gaps & x_left:
                kept = [each for each in kept if each[1] is not None or each[2] not in hidden]
                for n in unseen:
                    put(n)
    # Lines accepted once and edited since go with the last of the lines that took their place.
    places = [-1] + [each[1] for each in kept if each[1] is not None] + [len(h)]
    whole = {n for n, following in zip(places, places[1:]) if following == n + 1 and (n in on or following in on)}
    result, last = [], -1
    for each in kept:
        last = each[1] if each[1] is not None else last
        if each[1] is not None or each[2] is not None or last not in whole:
            result.append(each[0])
    if result == h:
        return newer
    if result == y:
        return other_older
    if result == o:
        return other
    # A line that ended its text, with no newline, may have others after it now.
    text = b''.join(line if line.endswith((b'\n', b'\r')) or at == len(result) - 1 else line + b'\n' for at, line in enumerate(result))
    return text if text or None not in (other_older, newer) else None


def blocks_of(found, count):
    """The changes matched() found, each as the lines it takes away and adds: (a1, a2, b1, b2). count: how many lines a has."""
    blocks, a_at, b_at = [], 0, 0
    for j, i in [*((j, i) for j, i in enumerate(found) if i is not None), (len(found), count)]:
        if i > a_at or j > b_at:
            blocks.append((a_at, i, b_at, j))
        a_at, b_at = i + 1, j + 1
    return blocks


def placed_files(review):
    """The review's files by their keys, as its page lists them, a moved one at its new place alone: (its
    own places, those its texts are at, which of a moved file are at its old one too (moved_places()), the
    old place's key). Moves are found once for all: they are of the texts no accept touches."""
    rows = {k: (file, places) for k, file, places, _ in review.rows()}
    moves = review.moves(review.rows())
    gone = set(moves.values())
    return {k: (places, review.moved_places(places, rows[moves[k]][1]) if k in moves else places, moves.get(k))
            for k, (_, places) in rows.items() if k not in gone}


def accepts_of(review):
    """What is accepted of each file: its accepted text, whether its move is (None: not moved), and its
    executable bit as accepted. Of a moved file the text at its new place once the move is accepted, else
    at its old one."""
    return {k: (redpen.read_bytes(places['base']), own['base'].exists() if old else None, (review.file(k).get('executable') or {}).get('base'))
            for k, (own, places, old) in placed_files(review).items()}


def share(review, twin, before, after, action):
    """Carries what changed in one view's accepts (accepts_of() before and after) over to the other
    (carried_accept()). Returns the other's journal entries, none for a file with nothing changed there."""
    changed = [k for k, was in before.items() if after.get(k, was) != was]
    if not changed:
        return []
    files, others, held = placed_files(review), placed_files(twin), accepts_of(twin)
    is_to_since = bool(twin.source.of.get('since'))
    made = []
    for k in changed:
        if k not in others:
            continue
        (was, was_moved, was_on), (now, now_moved, now_on) = before[k], after[k]
        (_, places, moved), (own, other_places, other_moved) = files[k], others[k]
        older, newer, other_older = (redpen.read_bytes(place) for place in (places['orig'], places['disk'], other_places['orig']))
        other, is_move_kept, is_on = held[k]
        result = carried_accept(older, was, now, newer, other_older, other, is_to_since)
        target, there, is_changed = k, other, result != other
        if other_moved:
            # The move is accepted where it is in this view, or where the whole CL has the file as new and all of it is.
            is_kept = now_moved if moved and was_moved != now_moved else is_move_kept if moved or not is_to_since else \
                now == newer or is_move_kept and now != older
            if is_kept != is_move_kept:
                there, result, is_changed = redpen.read_bytes(own['base']), result if is_kept else None, True
            elif not is_kept:
                # It stays to accept: what is accepted of its text is kept at its old place.
                target = other_moved
        mode, file = None, twin.file(k)
        if was_on != now_on and None not in (now_on, is_on):
            wanted = twin.modes(file, file, own['disk'])['disk' if action == 'accept' else 'orig']
            mode = [is_on, wanted] if wanted is not None and wanted != is_on else None
        if not is_changed and not mode:
            continue
        entry = {'id': f'{time.time_ns():x}', 'time': redpen.now(), 'action': action, 'key': target, 'path': file['path'],
                 'change': None if result in (newer, other_older) else span_changed(there, result), 'target': 'base',
                 'before': twin.kept(there), 'after': twin.kept(result), 'isUndone': False}
        if is_changed:
            twin.write(target, twin.file(target), 'base', result)
        if mode:
            twin.set_mode(target, 'base', mode[1])
            entry['executable'] = mode
        made.append(entry)
    return made


def span_changed(before, after):
    """The lines a text changed in, as a journal's entry names a change's, or several (a list)."""
    spans = [dict(zip(('leftStart', 'leftEnd', 'rightStart', 'rightEnd'), op[1:])) for op in
             redpen.changes_between((before or b'').splitlines(), (after or b'').splitlines())]
    return spans[0] if len(spans) == 1 else spans or None


def joined_mark(record):
    """The file that says what was accepted in either of a change's two views is accepted in both, kept
    beside the view since an older version."""
    return record.with_name(record.name.removesuffix(since_suffix) + since_suffix) / 'review' / 'accepts-joined'


def join_accepts(review, is_read=False):
    """Accepts in each of a change's two views what is accepted in the other: once as the view since an older
    version is made, and again where a rebase, a new head or another version moved a text what was
    accepted is measured from, which may have dropped it in one view alone. Nothing is taken back. From then
    on each action is done in both (share_accepts()). Under the records' lock; not while the review is
    read anew, one view written and the other not yet, but as that read ends (is_read)."""
    mark = joined_mark(review.record)
    if mark.exists() or not mark.parent.is_dir() or not is_read and review.record.name.removesuffix(since_suffix) in rereading:
        return
    twin = review.source.twin()
    if not twin:
        return
    held = {rv: accepts_of(rv) for rv in (review, twin)}
    for rv, other in ((review, twin), (twin, review)):
        # From nothing accepted to what is.
        none = {k: (redpen.read_bytes(places['orig']), False if old else None, (rv.file(k).get('executable') or {}).get('orig'))
                for k, (_, places, old) in placed_files(rv).items()}
        made = share(rv, other, none, held[rv], 'accept')
        if made:
            redpen.write_atomic(other.folder / 'journal.json', json.dumps(other.journal() + made, indent=1).encode())
    redpen.write_atomic(mark, b'')


def unlikeness(lines, wanted):
    """How many lines a diff from lines to wanted takes away and adds."""
    return sum(i2 - i1 + j2 - j1 for op, i1, i2, j1, j2 in
               difflib.SequenceMatcher(None, lines, wanted, autojunk=False).get_opcodes() if op != 'equal')


def changed_names(top, info):
    """The files that differ between the review's base and its head, by their paths in the repository."""
    listed = redpen.git(top, 'diff', '--name-only', '-z', '--no-renames', '--no-ext-diff', info['base'], info['head'], '--')
    if listed is None:
        raise redpen.Refusal(404, f"git could not compare {info['base'][:10]} with {info['head'][:10]}.")
    return sorted({os.fsdecode(name) for name in listed.split(b'\0') if name})


def read(record, info, old=None, names=None, newer=None, known=None, listed=()):
    """Writes into the record each file that differs between the base and the head: its base text as its
    orig, the head's in head/; a file it had keeps what was accepted of it, put into a new base's text
    where the base moved (old, what it was of before), and leaves it once the head is its base's again
    with nothing accepted. Another kind's newer texts are no commit's: names, the files to compare, and
    newer(name), a file's newer text (plugins/gdocs.py's). known, what git says of each file, as
    gathered() reads it beforehand; else it is read now. listed, the files kept though their texts do not
    differ: a view's that shows every file of another review (since_review())."""
    top = pathlib.Path(info['repo'])
    if known is None:
        known = gathered(record, info, names, newer)
    kept = kept_names(record, top)
    is_moved = False
    for name, (orig, head, modes) in sorted(known.items()):
        place = top / name
        k = redpen.key(str(place))
        places = {'orig': record / 'review/orig' / k, 'none': record / 'review/orig' / f'{k}.none',
                  'base': record / 'base' / k, 'head': record / 'head' / k}
        if name in kept:
            was_orig = redpen.read_bytes(places['orig'])
            accepted = redpen.read_bytes(places['base'])
            if was_orig != orig:
                is_moved = True
                # The base moved: what was accepted, into the new base's text where it fits.
                accepted, is_carried = redpen.KINDS['git'].rebased_text(was_orig, accepted, orig)
                if not is_carried:
                    accepted = orig
            if head == orig and accepted == orig and (name not in listed or head is None):
                for place_ in (record / 'files' / f'{k}.json', *places.values()):
                    place_.unlink(missing_ok=True)
                continue
        else:
            if head == orig and (name not in listed or head is None):
                continue
            is_moved = True
            accepted = orig
        # Only what changed is written: a file's signature moves with every write, and its open page draws
        # the file anew, a comment box being written over it gone with it, as the work tree is read again
        # at its poll (reread()) with nothing new.
        for target, data in ((places['orig'], orig), (places['base'], accepted), (places['head'], head), (places['none'], b'' if orig is None else None)):
            if data is None:
                target.unlink(missing_ok=True)
            else:
                write_changed(target, data)
        if head is not None:
            mode = 0o755 if modes['head'] else 0o644
            if places['head'].stat().st_mode & 0o777 != mode:
                os.chmod(places['head'], mode)
        # Executable as the base has it, and as accepted where that was another bit.
        was = ((redpen.read_json(record / 'files' / f'{k}.json') or {}).get('executable') or {}) if name in kept else {}
        is_on = was['base'] if was.get('base') is not None and was['base'] != was.get('orig') else modes['base']
        write_changed(record / 'files' / f'{k}.json', json.dumps(
            {'path': str(place), 'new': orig is None, 'executable': {'orig': modes['base'], 'base': is_on}}).encode())
    if is_moved and (info.get('pr') or info.get('cl')):
        # An accept that did not fit the new text may still stand in the other view: joined again.
        joined_mark(record).unlink(missing_ok=True)


def write_changed(target, data):
    """Writes data at target, as write_atomic() does, unless the file there holds it already."""
    if redpen.read_bytes(target) != data:
        redpen.write_atomic(target, data)


def kept_names(record, top):
    """The files the record has, by their paths in the repository."""
    kept = set()
    for entry in (record / 'files').glob('*.json'):
        file = redpen.read_json(entry)
        if isinstance(file, dict) and isinstance(file.get('path'), str):
            kept.add(os.path.relpath(file['path'], top))
    return kept


def gathered(record, info, names=None, newer=None, older=None):
    """What git says of each file read() writes, the ones that differ and the ones the record has: its
    base's text (older(name), where the older texts are no commit's), its newer one and whether each side
    keeps it executable, {name: (orig, head, modes)}. In Chromium's repository that is many seconds of
    git: read before the records' lock is taken."""
    top = pathlib.Path(info['repo'])
    if names is None:
        names = changed_names(top, info)
    if len(names) > redpen.scanned_files:
        raise redpen.Refusal(413, f'{len(names)} files differ: not a change to review file by file.')
    known = {}
    for name in sorted(set(names) | kept_names(record, top)):
        modes = {side: (redpen.git(top, 'ls-tree', info.get(side) or info['base'], '--', name) or b'').startswith(redpen.executable_mode + b' ')
                 for side in ('base', 'head')}
        known[name] = (older(name) if older else redpen.checked_out(top, info['base'], name),
                       newer(name) if newer else redpen.checked_out(top, info['head'], name), modes)
    return known


def take_draft(draft):
    """Makes a draft the agent's no longer but the user's, who accepted it, as it reads or reworded, and says
    when (accepted); whether it was the agent's."""
    if not draft.pop('draftedBy', None):
        return False
    draft['accepted'] = redpen.now()
    return True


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
        # The forge its change is on, a PR's GitHub or a CL's Gerrit; None for two revisions that are neither's.
        self.forge = next((forge(self) for forge in forges if info.get(forge.told_by)), None)
        self.known_drafts = set()
        # A view since an older version lists the change's files with no change since too.
        self.lists_unchanged = bool(info.get('since'))

    def info(self):
        return self.of

    def reached_session(self):
        return self.of.get('owner') or ''

    @functools.cached_property
    def whole(self):
        """The source of the whole change's review, of a view since an older version of it (since_review());
        itself of another review, and of a copy of such a view with no whole one beside it."""
        name = self.review.record.name.removesuffix(since_suffix)
        info = info_of(self.review.record.with_name(name)) if self.of.get('since') and name != self.review.record.name else None
        is_its = bool(info) and not info.get('since') and all(info.get(n) == self.of.get(n) for n in ('repo', 'pr', 'cl', 'tree'))
        return redpen.Review(name).source if is_its else self

    def twin(self):
        """The other view of a PR's or a CL's review, the whole change's or the one since an older version of
        it, whose accepts are this one's too (share_accepts()); None for another review, a copy of one view
        alone, which has none, and while the view since is still of the commits the whole's was of before."""
        name = self.review.record.name
        other = name.removesuffix(since_suffix) if self.of.get('since') else name + since_suffix
        info = info_of(self.review.record.with_name(other)) if self.forge else None
        is_other = bool(info) and bool(info.get('since')) != bool(self.of.get('since'))
        same = ('repo', 'pr', 'cl', 'tree') + (() if self.of.get('tree') else ('base', 'head'))
        return redpen.Review(other) if is_other and all(info.get(n) == self.of.get(n) for n in same) else None

    def accepts(self):
        """What is accepted of each file, before an action of the page (share_accepts()); None where no
        other view shares it."""
        return accepts_of(self.review) if self.twin() else None

    def share_accepts(self, before, entry, is_flip=False):
        """Does in the other view what an action of the page, its journal's entry, did here: accepting is
        one act on a change, in whichever view it is made. The other view's History has the same entry, by
        its id or its group, of the files the action changed there, so an Undo in either is one of both.
        before: accepts() before the action. Under the records' lock, as the action."""
        twin = self.twin() if before is not None else None
        if not twin:
            return
        members = [e for e in twin.journal() if (e.get('group') == entry['group'] if entry.get('group') else e['id'] == entry['id'])]
        if is_flip and members and all(e['isUndone'] != entry['isUndone'] for e in members):
            try:
                twin.flipped(members[0]['id'])
                return
            except redpen.Refusal:
                # Its text moved since by an accept this view does not show: only what was undone here is there.
                pass
        action = entry['action'] if not entry['isUndone'] else {'accept': 'unaccept', 'unaccept': 'accept'}[entry['action']]
        marks = {name: entry[name] for name in ('group', 'folder', 'generated', 'all', 'item') if entry.get(name)}
        made = share(self.review, twin, before, accepts_of(self.review), action)
        journal = twin.journal()
        if is_flip and members:
            ids = {e['id'] for e in members}
            journal = [{**e, 'isUndone': entry['isUndone']} if e['id'] in ids else e for e in journal]
        elif is_flip:
            journal += made
        else:
            if marks.get('folder') or marks.get('generated') or marks.get('all') or marks.get('item'):
                marks['files'] = len(made)
            for index, e in enumerate(made):
                e.update({'id': entry['id']} if not index else {}, **marks)
            journal += made
        if made or members:
            redpen.write_atomic(twin.folder / 'journal.json', json.dumps(journal, indent=1).encode())

    def top(self):
        return self.of['repo'].rstrip('/') + '/'

    def disk_place(self, key, file):
        """The head's text, as the record keeps it."""
        return self.review.record / 'head' / key

    def other_text(self, path, name):
        """A file the review has no change in, as a text of it reads: the base's in orig, else the head's
        (a spec's include, an image a doc shows); the work tree's, of a work tree's review."""
        relative = os.path.relpath(path, self.of['repo'])
        if not relative.startswith('..') and name != 'orig' and self.of.get('tree'):
            return redpen.read_bytes(pathlib.Path(path))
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
        """A git review's, with nothing to reject into nor to commit, and no work tree to list; a PR's or a
        CL's, which forge it is on (forge, 'github' or 'gerrit'), how it is named (pr), how many of its
        drafts for the forge a push would send, or a copy takes (toPush: the user's, none of the agent's they have not accepted), where it is there (prUrl) and its
        files as the head has them (prFilesUrl, which a file's prAnchor and a line follow, as the forge's
        line_url() makes them), and what the forge last said of it, once asked: its title, its state (open,
        draft, merged or closed; a CL's, open, wip, merged or abandoned) and who opened it (prTitle,
        prState, prAuthor), and whether it has commits the review has not (prBehind, the forge's
        is_behind()). Of either's, the views of it to choose between (views()). A work tree's CL review, why
        it shows the texts read last where the work tree is another branch's (treeElsewhere, elsewhere())."""
        forge = self.forge
        extra = {'isGit': True, 'canReject': False, 'canCommit': False, 'hasTree': False, 'pr': forge.label() if forge else None,
                 'rebased': self.of.get('rebased'), **({'views': self.views()} if forge else {}),
                 **({'treeElsewhere': f'{why}: showing the last read'} if self.of.get('tree') and (why := elsewhere_said.get(
                     self.review.record.name.removesuffix(since_suffix))) else {})}
        if not forge:
            return extra
        told = forge.facts()
        return {**extra, 'forge': forge.key,
                'toPush': sum(1 for c, is_pushed in self.drafted() if not is_pushed and not c.get('draftedBy')),
                # Whether a push can reach the forge: where it cannot, the page offers the drafts to copy instead.
                'canPush': forge.can_push(),
                # The review's text by its hash, '' with none: Copy drafts copies it at their head.
                'reviewTextStamp': redpen.sha(((self.review_text() or {}).get('body') or '').encode())[:16] if self.review_text() else '',
                'prUrl': forge.url(), 'prFilesUrl': forge.files_url(),
                **{name: told[fact] for name, fact in (('prTitle', 'title'), ('prState', 'state'), ('prAuthor', 'author'))
                   if isinstance(told.get(fact), str)},
                **({'prBehind': True} if forge.is_behind() else {})}

    def views(self):
        """A PR's or a CL's review's views, for the page's menu: the whole change, its base to its head (a work
        tree's, to the work tree), and what it changed since each older version of it (the forge's
        versions()), one page (since_review()) which is of the version chosen last (choose_version()):
        [{name, label, note, title, isChosen, id, the version's, with item, its short name in the menu, isOld,
        listed among the older ones, hint, what is said of it, and isOff, that it is not to choose}]. A work
        tree's, the whole CL alone until the other is read."""
        change, is_tree, whole = self.forge.change, bool(self.of.get('tree')), self.whole.review.record.name
        now = 'work tree' if is_tree else 'now'
        # The first such views, all a work tree's, were since its latest patch set and do not name it.
        chosen = {'id': 'latest', **self.of['since']} if self.of.get('since') else None
        listed = [{'name': whole, 'label': f'Whole {change}', 'note': f'base → {now}', 'isChosen': not chosen,
                   'title': f"The {change}'s whole change: its base to the work tree, the CL's commit with the edits not committed yet" if is_tree
                            else f"The {change}'s whole change: its base to its last commit"}]
        if is_tree and not info_of(self.review.record.with_name(whole + since_suffix)):
            return listed
        versions = self.whole.forge.versions()
        if chosen and all(version['id'] != chosen['id'] for version in versions):
            # One the forge tells no more of, as it was when it was chosen; the first a review kept, a patch set by its number.
            versions = [{'label': f"Since patch set {chosen.get('patchSet')}", **chosen}, *versions]
        for version in versions:
            is_chosen = bool(chosen) and version['id'] == chosen['id']
            listed.append({**{name: version[name] for name in ('id', 'label', 'item', 'note', 'isOld', 'hint', 'isOff') if version.get(name)},
                           'name': whole + since_suffix, 'isChosen': is_chosen,
                           'title': f"What the {'work tree' if is_tree else change} changed {version['label'][:1].lower()}{version['label'][1:]}: that version "
                                    f"rebased onto the base, so nothing the base brought in shows; the {change}'s other files are there unchanged"})
        return listed

    def current_version(self):
        """Of the whole change's review, the older version the view beside it is since: the one chosen, as the
        forge tells it now (your last review may be a later one), else as it was; of a work tree's with none
        chosen, its latest patch set. None where there is no such view, or no version."""
        kept = (info_of(self.review.record.with_name(self.review.record.name + since_suffix)) or {}).get('since') or {}
        wanted = kept.get('id') or ('latest' if self.of.get('tree') else None)
        found = next((version for version in self.forge.versions() if version['id'] == wanted and not version.get('isOff')), None)
        return found or (kept if kept.get('commit') and kept.get('label') else None)

    def choose_version(self, wanted, lock):
        """Makes the view since an older version one since the version wanted, on the user's choice in the
        page's menu: by its id there, or by its commit. Its commit is fetched outside the lock where the
        clone has it not. Returns {name, id}: the view's review and the version's id."""
        whole = self.whole
        version = next((each for each in whole.forge.versions() if wanted in (each['id'], each['commit'])), None) if self.forge else None
        if not version:
            raise redpen.Refusal(404, f'The {self.forge.change if self.forge else "review"} has no such version.')
        if version.get('isOff'):
            raise redpen.Refusal(409, f"{version['label']}: {version['hint']}.")
        if not since_review(whole.review.record, lock, version):
            raise redpen.Refusal(502, f"{version['label']}: the clone has not what it was made on. Try again.")
        return {'name': whole.review.record.name + since_suffix, 'id': version['id']}

    @functools.cached_property
    def base_runs(self):
        """Of a view since an older version, the lines each file's older text there has alike with the base's
        (alike_runs()), by its path in the repository, those alone whose two texts differ; None of another review."""
        return redpen.read_json(self.review.folder / 'base-runs.json', {}) or {} if self.of.get('since') else None

    def on_base(self, relative, start, end, is_back=False):
        """Lines of the older text a view since an older version shows, in the base's text, (start, end); is_back,
        the base's in the older one's. None where the other text has not all of them, one after the other."""
        runs = (self.base_runs or {}).get(relative)
        if runs is None:
            return start, end
        for older, base, count in runs:
            here, there = (base, older) if is_back else (older, base)
            if here <= start and end < here + count:
                return start + there - here, end + there - here
        return None

    def base_text(self, key, relative):
        """A file's text at the review's base, which is the older text of the whole change's review alone."""
        if self.of.get('since'):
            return redpen.kept_checked_out(pathlib.Path(self.of['repo']), self.of['base'], relative)
        return redpen.read_bytes(self.review.record / 'review/orig' / key)

    def commented_text(self, key, relative, side):
        """The lines of a file's text a comment is on, side's, orig or disk; none where it is no text. A file the
        change leaves as the base has it is in no record of the whole change's: a comment on it was made in the
        view since an older version, which had changed it."""
        if (self.review.record / 'files' / f'{key}.json').exists():
            return self.review.lines_of(key).get(side) or []
        text = whole_texts(self.review.record, self.of, relative)[side == 'disk']
        return text.decode('utf-8', 'replace').split('\n') if text else []

    def on_older(self, relative, place):
        """A place on lines the change took away from the base (on_newer()'s), as this review shows it: on its
        older text's lines, and in a view since an older version whose text has them not, gone, at the
        newer text's line they stood at."""
        there = self.on_base(relative, place['start'], place['end'], is_back=True)
        if there:
            return {**place, 'start': there[0], 'end': there[1]}
        line = place.get('anchor') or 1
        return {**{name: at for name, at in place.items() if name not in ('anchor', 'anchorSide')},
                'side': 'disk', 'start': line, 'end': line, 'isGone': True}

    def file_extra(self, relative):
        """What the listing says of a file of a PR or a CL, by its path in the repository: its place among
        the change's files on the forge (prAnchor) and its diff's hunks, as the forge's file_listing() tells
        them; and in a view since an older version, the lines its older text has alike with the base's
        (baseRuns), which the forge knows a line taken away by."""
        runs = (self.base_runs or {}).get(relative)
        return {**self.forge.file_listing(relative), **({'baseRuns': runs} if runs is not None else {})} if self.forge else {}

    def changes_named(self):
        return (f"the changes of the {self.forge.change} {self.forge.label()}" if self.forge else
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
        if not self.of.get('since'):
            share_scope(review.record)
        return kept, missed

    def scope_said(self, kept, docs):
        if not kept and not docs:
            return 'The review shows every file the head changed.'
        shown = len(self.review.listing()['files'])
        which = 'the docs in the paths named' if docs and kept else 'its docs' if docs else 'those in the paths named'
        return f"The review shows {shown} file{'s' if shown != 1 else ''}: {which}."

    def delivery(self):
        """A PR's or a CL's review's comments are drafts for its forge, which Push sends or the user posts
        by hand ('github', 'gerrit'); another's reach the session that made the review (None: the channel
        says when)."""
        return self.forge.key if self.forge else None

    def drafts_place(self):
        """Where the drafts for the forge are kept: review/github-drafts.json, review/gerrit-drafts.json. A
        work tree's CL review keeps them where the CL's own review does, in that review's record, so that a
        draft made on either page is on both; a view since an older version, where the whole change's does."""
        record = self.review.record
        name = record.name.removesuffix(since_suffix) if self.of.get('since') else record.name
        name = name.removesuffix('-tree') if self.of.get('tree') else name
        return record.with_name(name) / self.review.folder.name / f'{self.forge.key}-drafts.json'

    def drafts(self):
        """The comments made on a PR's or a CL's review, for its forge, {comments, last}: each comment as
        review.py keeps one, with what the last push made of it (pushed, {review, id, body}) or why it left
        it (left), and one that answers a thread there, with that thread's id (replyTo); last, what a push
        made your pending review, {review, body}."""
        drafts = redpen.read_json(self.drafts_place(), {}) if self.forge else {}
        drafts = drafts if isinstance(drafts, dict) and isinstance(drafts.get('comments'), list) else {'comments': []}
        # Those there before a write, which adds its own (keep_drafts()).
        self.known_drafts = {c.get('id') for c in drafts['comments']}
        # Those a work tree's review kept in its own record, before it kept them with the CL's.
        own = self.review.folder / f'{self.forge.key}-drafts.json' if self.forge and self.of.get('tree') else None
        were = redpen.read_json(own, {}) if own and own.exists() else None
        if isinstance(were, dict) and isinstance(were.get('comments'), list):
            had = {c.get('id') for c in drafts['comments']}
            drafts['comments'] += [c for c in were['comments'] if c.get('id') not in had]
            self.keep_drafts(drafts)
            own.unlink(missing_ok=True)
        return drafts

    def keep_drafts(self, drafts):
        # One made on a work tree's page says so: its lines are the work tree's, not the patch set's.
        if self.of.get('tree'):
            known = self.known_drafts
            for c in drafts['comments']:
                if c.get('id') not in known and not c.get('replyTo'):
                    c['onTree'] = True
        place = self.drafts_place()
        place.parent.mkdir(parents=True, exist_ok=True)
        redpen.write_atomic(place, json.dumps(drafts, indent=1, ensure_ascii=False).encode())

    def keep_comment(self, comment, body):
        """A PR review keeps a comment as a draft for GitHub, which reaches no one until Push sends it: True.
        One asked of the agent (ask) is no draft: it goes to the session the review's asks reach, as another
        review's comment does, and is a conversation with the agent, which draft_thread() turns into a
        draft (False). So is a reply under a draft, which asks the agent about it, and one in such a
        conversation. A reply in a thread of the forge's is a draft too (it says which thread it answers,
        replyTo), unless it asks the agent about the thread. Another review of two revisions keeps none: False."""
        if not self.forge:
            return False
        replied = body.get('replyTo') or body.get('thread')
        theirs = next((thread for thread in self.forge.threads() if thread['id'] == replied), None) if replied else None
        if theirs:
            if body.get('ask') is True:
                if not self.reached_session():
                    raise redpen.Refusal(409, 'No session made this review: there is no one to ask. Draft the reply.')
                return False
            # At the thread's place, as the thread is found, whatever the page sent of it.
            for name in placed_by:
                comment.pop(name, None)
            comment.update({name: theirs[name] for name in placed_by if theirs.get(name) is not None}, replyTo=theirs['id'])
            # The agent's draft says whether it resolves the thread (add_drafts()'s resolved).
            if isinstance(body.get('settles'), bool) and self.forge.settles_by_reply:
                comment['settles'] = body['settles']
            drafts = self.drafts()
            drafts['comments'].append(comment)
            self.keep_drafts(drafts)
            return True
        if body.get('thread'):
            if not any(c.get('id') == body['thread'] for c, _ in self.drafted()) \
                    and not any(thread['id'] == body['thread'] for thread in self.review.threads()):
                raise redpen.Refusal(409, f"A {self.forge.change}'s thread is answered on {self.forge.name}: Open on {self.forge.name}.")
            if not self.reached_session():
                raise redpen.Refusal(409, 'No session made this review: there is no one to ask about the draft.')
            return False
        if body.get('ask') is True:
            if not self.reached_session():
                raise redpen.Refusal(409, f'No session made this review: there is no one to ask. Draft it for {self.forge.name}.')
            return False
        self.put_on_whole(comment)
        drafts = self.drafts()
        drafts['comments'].append(comment)
        self.keep_drafts(drafts)
        return True

    def put_on_whole(self, comment):
        """Puts a comment made in a view since an older version on the texts of the whole change's review, whose
        drafts are the view's too. One on the newer text's lines is on them in both. One on lines taken away
        is on the base's, where the base has them all, as the forge has them; else it stays on the version's,
        and names it (version, {commit, name}): the change had put them in by then, and took them away since."""
        since, key = self.of.get('since'), comment.get('key')
        side, start, end = (comment.get(name) for name in ('side', 'start', 'end'))
        if not since or not key or comment.get('isFile') or side not in ('orig', 'base') or side == 'base' and not comment.get('anchorSide'):
            return
        texts, moved = self.review.lines_of(key), self.review.move_of(key)
        if None in texts.values():
            return
        relative = os.path.relpath(moved[1]['path'] if moved else comment['path'], self.of['repo'])
        text = {name: '\n'.join(lines).encode() for name, lines in texts.items()}
        if side == 'base':
            place = on_newer(text['base'], text['orig'], start, end)
            if place['side'] != 'disk':
                # Lines of neither text, which only what was accepted has.
                return
            start, end = place['start'], place['end']
        older, there = text['orig'], self.on_base(relative, start, end)
        if there:
            older, (start, end) = self.base_text(key, relative) or b'', there
        place = on_newer(older, text['disk'], start, end)
        lines = texts['disk'] if place['side'] == 'disk' else older.decode('utf-8', 'replace').split('\n')
        for name in ('anchor', 'anchorSide', 'nth', 'before', 'after'):
            comment.pop(name, None)
        comment.update(place, **copy_of(lines, comment.get('quote') or '', place['start'], place['end']))
        if not there and place['side'] == 'orig':
            name = f"patch set {since['patchSet']}" if since.get('patchSet') else since['commit'][:7]
            comment['version'] = {'commit': since['commit'], 'name': name}

    def drafted_place(self, draft):
        """Where a draft that answers no thread is in this review's texts, of those of the whole change's that it
        is kept by (put_on_whole()): one on lines an older version had stands on them in the view since that
        version alone, and one on the base's lines, in such a view, where its older text has them."""
        where = {name: draft.get(name) for name in placed_by}
        since, version, line = self.of.get('since') or {}, draft.get('version'), draft.get('anchor') or 1
        gone = {**where, 'side': 'disk', 'start': line, 'end': line, 'anchor': None, 'anchorSide': None, 'isGone': True}
        if version:
            return where if version.get('commit') == since.get('commit') else gone
        is_on_removed = draft.get('side') == 'orig' or draft.get('side') == 'base' and draft.get('anchorSide')
        if not since or not is_on_removed or draft.get('isFile') or not (self.review.record / 'files' / f"{draft.get('key')}.json").exists():
            return where
        stood = self.whole.stood_on_base(draft) if draft['side'] == 'base' else self.whole.stood(draft)
        if stood.get('isGone'):
            return gone
        moved = self.review.move_of(draft['key'])
        place = self.on_older(os.path.relpath(moved[1]['path'] if moved else draft['path'], self.of['repo']),
                              {name: stood.get(name) for name in placed_by})
        lines = self.review.lines_of(draft['key'])['orig'] if place['side'] == 'orig' else None
        return {**place, **(copy_of(lines, draft.get('quote') or '', place['start'], place['end']) if lines else {})}

    def answered_here(self):
        """The threads the review adds that take a reply here, by their ids, while a session made the review
        and so can be asked: each draft for the forge, asked about under it, and each thread of the forge's,
        the agent asked about it there."""
        if not self.forge or not self.reached_session():
            return set()
        return {c.get('id') for c, _ in self.drafted()} | {thread['id'] for thread in self.forge.threads()}

    def drop_comment(self, comment_id):
        """Deletes a draft for the forge not pushed yet; True where the comment is one of the drafts."""
        if not self.forge:
            return False
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            return False
        if found.get('pushed'):
            raise redpen.Refusal(409, f'It is {self.forge.held}: delete it there.')
        drafts['comments'].remove(found)
        self.keep_drafts(drafts)
        return True

    def edit_comment(self, comment_id, text):
        """Rewords a draft for GitHub; True where the comment is one of the drafts. One your pending review
        has already is a draft again, as it reads otherwise here than there: the next push updates it. One
        the agent drafted for the user is the user's own once they reword it, and no longer said to be the
        agent's: accepted so, as accept_draft() accepts one as it reads."""
        if not self.forge:
            return False
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            return False
        found['text'] = text
        take_draft(found)
        self.keep_drafts(drafts)
        return True

    def accept_draft(self, comment_id):
        """Makes a draft the agent made for the user (add_drafts()) the user's own as it reads, no longer
        said to be the agent's, and says when (accepted): what was said of it with the agent till then is
        folded on the page. Only from then on does it settle its thread here (threads()) and leave with the
        others (accepted_drafts())."""
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            raise redpen.Refusal(404, 'The page has no such draft.')
        if not take_draft(found):
            raise redpen.Refusal(409, 'The draft is yours already.')
        self.keep_drafts(drafts)

    def unaccept_draft(self, comment_id):
        """Takes back the user's accept of a draft the agent made (take_draft(), as it read or reworded): the
        agent's again, to accept, it settles no thread here and leaves with none of the others. Its text stays
        as it reads, the user's own words with it. Not one the user wrote, which was never accepted, nor one the
        forge has as it reads."""
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found:
            raise redpen.Refusal(404, 'The page has no such draft.')
        if not found.get('accepted'):
            raise redpen.Refusal(409, 'The draft has no accept to take back.')
        if (found.get('pushed') or {}).get('body') == found.get('text'):
            raise redpen.Refusal(409, f'It is {self.forge.held}: delete it there.')
        del found['accepted']
        found['draftedBy'] = self.review.agent()
        self.keep_drafts(drafts)

    def draft_thread(self, thread_id, answer=None):
        """Turns a conversation with the agent on the PR's page (one the user opened with ask) into a draft
        for GitHub, on the same place and under the same id, so what was said in it stays under the draft
        as its discussion: its text the agent's answer of that time (answer), else its last answer, the
        agent's draft then, to accept or reword; with no answer yet, the user's comment that opened it,
        theirs. Returns the draft."""
        if not self.forge:
            raise redpen.Refusal(400, 'Only a review of a PR or a CL keeps drafts.')
        drafts = self.drafts()
        if any(c.get('id') == thread_id for c in drafts['comments']):
            raise redpen.Refusal(409, f'It is a draft for {self.forge.name} already.')
        thread = next((t for t in self.review.threads() if t['id'] == thread_id), None)
        if not thread:
            raise redpen.Refusal(404, 'No such thread.')
        # One asked under a thread of the forge's is, as a draft, a reply in that thread, at its lines.
        theirs = next((t for t in self.forge.threads() if t['id'] == thread_id), None)
        answers = [entry for entry in thread['entries'] if entry['by'] == 'claude']
        said = next((entry for entry in answers if entry.get('time') == answer), None) if answer is not None \
            else (answers[-1] if answers else None)
        if answer is not None and not said:
            raise redpen.Refusal(404, 'The thread has no such answer.')
        if theirs:
            if not said:
                raise redpen.Refusal(409, f'{self.review.agent()} has not answered there yet: nothing to draft.')
            draft = {**{name: theirs[name] for name in placed_by if theirs.get(name) is not None}, 'id': f'{time.time_ns():x}',
                     'time': redpen.now(), 'text': said['text'].strip()[:4000], 'draftedBy': self.review.agent(), 'replyTo': thread_id}
            drafts['comments'].append(draft)
            self.keep_drafts(drafts)
            return draft
        draft = self.conversation_draft(thread, (said or thread['entries'][0])['text'], self.review.agent() if said else None)
        drafts['comments'].append(draft)
        self.keep_drafts(drafts)
        return draft

    def conversation_draft(self, conversation, text, drafted_by=None):
        """A conversation with the agent on this review's page as a draft for the forge that says text, the
        agent's (drafted_by) or the user's own: at its place and under its id, by which it stays under it."""
        draft = {**{name: conversation[name] for name in placed_by if conversation.get(name) is not None}, 'id': conversation['id'],
                 'time': redpen.now(), 'text': text.strip()[:4000], **({'draftedBy': drafted_by} if drafted_by else {})}
        self.put_on_whole(draft)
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
        """The drafts that are still drafts here, as drafted_threads() shows them, and the ones a push sends:
        not those of a review you submitted, which are GitHub's own threads now; nor those posted on the
        forge by hand (is_posted()), nor replies the forge's thread answered since (is_overtaken())."""
        states = self.forge.review_states()
        said, settled = self.forge.said(), self.forge.settled()
        return [c for c in drafts['comments'] if states.get((c.get('pushed') or {}).get('review')) in (None, 'PENDING')
                and not self.is_posted(c, said) and not self.is_overtaken(c, settled)]

    def accepted_drafts(self, drafts):
        """The waiting drafts that are the user's, written by them or accepted: what a push sends and a copy
        takes. One of the agent's stays here until they accept it, as nobody has read it for them."""
        return [c for c in self.waiting_drafts(drafts) if not c.get('draftedBy')]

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
        if not self.forge:
            return {}
        text = self.review_text() or {}
        now, seen = self.seen_drafts(self.drafts()), text.get('seen') or {}
        return {'review': {'body': text.get('body') or '', 'time': text.get('time'), 'by': text.get('by'),
                           'changed': sum(now.get(c) != seen.get(c) for c in now.keys() | seen.keys()) if text else 0,
                           'drafts': len(now), 'asked': self.review.asked_state('text'),
                           'canPush': self.forge.can_push()}}

    def outline_signature(self):
        """What changes with what outline_extra() shows: the drafts' file."""
        return redpen.signature(self.drafts_place()) if self.forge else ''

    def review_text_asked(self):
        """What tells the model to write the review's text: the PR, the user's drafts in the order of its
        files and their lines, each with its place and the lines it quotes, the text there is, and the
        command that takes the new one."""
        # As the page lists them: by where a reader meets each file, where the listing says it (readingOrder),
        # then by path and line.
        order = {listed['key']: listed.get('readingOrder', 0) for listed in self.review.listing()['files']}
        drafts = sorted(map(self.stood, self.waiting_drafts(self.drafts())),
                        key=lambda c: (order.get(c.get('key'), len(order)), c.get('path') or '', c.get('start') or 0))
        text = self.review_text()
        forge = self.forge
        told = [f"The user asked on the redpen review page for the text of their review of the {forge.change} {forge.label()}"
                f"{self.diff_hint()}: what {forge.name} shows over the review's line comments once they {forge.sends} it."]
        if drafts:
            told += ['', f'Their comments on the {forge.change}, drafts for {forge.name}, in the order of its files and their lines:']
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

    def add_drafts(self, data, page=None):
        """Keeps comments the agent drafted for the user (review.py --draft) as drafts for the forge, as those
        the user makes on the page are, each said there to be the agent's draft: {comments: [{path, start,
        end, side, text}]}, theirs to accept before it settles a thread or goes to the forge; path absolute or from the repository's top, lines counted from 1 in the file as
        the head has it, or with side "orig" as it was at the base commit; one with no lines is on the
        whole file. One with a thread, {thread, text}, answers that thread of the forge's (its id, as
        review.py --threads prints it), at the thread's lines; or it is what a conversation with the agent on
        the page came to (the id of any of the user's comments in it), and stands in its place, the
        conversation under it, as the page's own Draft this makes one (conversation_draft()). One
        with an id, {id, text}, rewords the draft of that id where it stands, the agent's draft from then
        on. Refuses them all where one names a file the change does not have, as the forge takes a comment
        there alone, or lines its file does not have, or a draft or a thread the page has not, or says
        nothing, saying which. page: the source whose page has the conversations, a view's since an older
        version, where that is not this one. Returns [(the draft kept, whether the forge takes it on its
        place)], those reworded first, then the conversations'."""
        if not self.forge:
            raise redpen.Refusal(400, 'Only a review of a PR or a CL takes drafts: what you have to say of another review, say in the chat.')
        page = page or self
        if self.whole is not self:
            # The base's lines are named, which a view since an older version has not: the whole change's review has.
            return self.whole.add_drafts(data, page)
        items = data.get('comments') if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise redpen.Refusal(400, 'No comments: {"comments": [{"path", "start", "end", "text"}]}.')
        if len(items) > drafted_comments:
            raise redpen.Refusal(400, f'{len(items)} comments: at most {drafted_comments} at a time.')
        review, problems, bodies, reworded, conversed = self.review, [], [], [], []
        drafts = self.drafts()
        theirs = {thread['id']: thread for thread in self.forge.threads()}
        # Each of the user's comments asked of the agent, by its id: what was said there, a conversation of its own, or one
        # under a draft or a thread of the forge's, by whose id it goes.
        asked = {entry['id']: thread for thread in page.review.threads() for entry in thread['entries'] if entry.get('id')}
        for n, item in enumerate(items, 1):
            where = f'Comment {n}'
            if isinstance(item, dict) and item.get('thread') is not None:
                # A reply in a thread of the forge's: at the thread's place, which it is found by.
                conversation = asked.get(item['thread'])
                thread = theirs.get(conversation['id'] if conversation else item['thread'])
                if not thread and not conversation:
                    problems.append(f"{where}: the {self.forge.change} has no thread {item['thread']} on {self.forge.name}, nor the page a discussion by that id.")
                elif not isinstance(item.get('text'), str) or not item['text'].strip():
                    problems.append(f'{where} says nothing.')
                elif not thread:
                    if any(c.get('id') == conversation['id'] for c in [*drafts['comments'], *conversed]):
                        problems.append(f"{where}: the discussion {item['thread']} has a draft already, {conversation['id']}: "
                                        f'reword it, {{"id": "{conversation["id"]}", "text"}}.')
                    else:
                        conversed.append(page.conversation_draft(conversation, item['text'], review.agent()))
                else:
                    # Its Resolved, where a reply settles the thread (Gerrit): ticked or not as the thread is now, unless said.
                    settles = item.get('resolved') if isinstance(item.get('resolved'), bool) and self.forge.settles_by_reply \
                        and item['resolved'] != bool(thread.get('isResolved')) else None
                    bodies.append({**{name: thread[name] for name in placed_by if thread.get(name) is not None},
                                   'text': item['text'], 'draftedBy': review.agent(), 'replyTo': thread['id'],
                                   **({'settles': settles} if settles is not None else {})})
                continue
            if isinstance(item, dict) and item.get('id') is not None:
                # A draft there is, reworded: by its id, its place kept.
                found = next((c for c in drafts['comments'] if c.get('id') == item['id']), None)
                if not found:
                    problems.append(f"{where}: the page has no draft {item['id']}.")
                elif not isinstance(item.get('text'), str) or not item['text'].strip():
                    problems.append(f'{where} says nothing.')
                else:
                    reworded.append((found, item['text'].strip()[:4000], item.get('resolved')))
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
                problems.append(f"{where}: {path} is not among the {self.forge.change}'s changed files, where alone {self.forge.name} takes a comment.")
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
        for found, text, resolved in reworded:
            found.update(text=text, draftedBy=review.agent())
            found.pop('accepted', None)
            if isinstance(resolved, bool) and found.get('replyTo') and self.forge.settles_by_reply:
                answered = theirs.get(found['replyTo'])
                if answered and bool(answered.get('isResolved')) == resolved:
                    found.pop('settles', None)
                else:
                    found['settles'] = resolved
        drafts['comments'] += conversed
        if reworded or conversed:
            self.keep_drafts(drafts)
        kept = [found for found, _, _ in reworded] + conversed + [review.comment(body) for body in bodies]
        return [(comment, self.pushed_form(comment)['path'] is not None) for comment in kept]

    def draft_asked(self, comment):
        """What tells the agent of a reply the user made under a draft for the forge (comment, its thread the
        draft's id): the draft as it reads, whose it is and where, then the reply; None for a comment that
        is no such reply. A draft deleted since is said to be gone. One made in a thread of the forge's (a
        CL's on Gerrit), which asks the agent about that thread: the thread as it reads there, then the ask."""
        if not self.forge or not comment.get('thread'):
            return None
        found = next((c for c in self.drafts()['comments'] if c.get('id') == comment['thread']), None)
        theirs = next((t for t in self.forge.threads() if t['id'] == comment['thread']), None) if not found else None
        if theirs:
            said = [line for entry in theirs['entries'] for line in (f"{entry.get('author')}:", redpen.fenced(entry.get('text') or ''))]
            return '\n'.join([f"Thread {theirs['id']} on {self.forge.name}, {theirs.get('note') or 'open'}, on "
                              f"{self.pushed_form({**theirs, 'id': theirs['id']})['where']} (comment {comment.get('id')}, asked under it):",
                              *said, f"Ask: {comment['text']}",
                              *self.reply_drafting(theirs)])
        if not found:
            return '\n'.join([f"A draft the page has no more, {comment['thread']} (comment {comment.get('id')}, a reply under it):",
                              f"Reply: {comment['text']}"])
        whose = 'your draft' if found.get('draftedBy') else "the user's own draft"
        return '\n'.join([f"Draft {found['id']}, {whose}, on {self.pushed_form(found)['where']} "
                          f"(comment {comment.get('id')}, a reply under it):",
                          redpen.fenced(found.get('text') or ''), f"Reply: {comment['text']}"])

    def reply_drafting(self, thread):
        """What an ask under a thread of the forge's is for, said to the agent: the reply's draft, made or
        reworded by review.py --draft, with its Resolved where a reply settles the thread."""
        mine = [c for c, _ in self.drafted() if c.get('replyTo') == thread['id']]
        resolved = ', "resolved": true|false' if self.forge.settles_by_reply else ''
        how = (f'reword its draft {mine[-1]["id"]}: {{"comments": [{{"id": "{mine[-1]["id"]}", "text": "…"{resolved}}}]}}' if mine
               else f'{{"comments": [{{"thread": "{thread["id"]}", "text": "…"{resolved}}}]}}')
        return [f'Draft the reply in the thread with review.py --draft, {how}; then say in a line what you drafted (--answer).']

    def threads(self):
        """The threads the review adds to its own: a PR's or a CL's threads on its forge, each with the drafts
        that answer it after it, then the other drafts for the forge."""
        if not self.forge:
            return []
        drafted, out = self.drafted_threads(), []
        for thread in self.forge.threads():
            replies = [draft for draft in drafted if draft.get('replyTo') == thread['id']]
            # A thread with a draft of a reply says so (replied, its id): its draft is answered there, not again.
            # One whose draft resolves it, still open on the forge, is resolved here (isResolvedHere): the page
            # shows it as resolved, its draft the comment that goes with it, to post by hand. Not by a draft that
            # is still the agent's: that thread waits for the user to accept the reply (hasUnacceptedReply), and
            # reads as open till then, whatever the draft says of it.
            is_unaccepted = bool(replies and replies[-1]['entries'][0].get('draftedBy'))
            resolved_here = bool(replies and replies[-1].get('resolves') and not thread.get('isResolved') and not is_unaccepted)
            out += [{**thread, 'replied': replies[-1]['id'], **({'isResolvedHere': True} if resolved_here else {}),
                     **({'hasUnacceptedReply': True} if is_unaccepted else {})}
                    if replies else thread] + replies
        return out + [draft for draft in drafted if all(draft is not listed for listed in out)]

    def drafted(self):
        """The drafts that are still drafts here (waiting_drafts()), [(comment, whether your pending review
        has it as it reads)]."""
        return [(c, bool(c.get('pushed')) and c['pushed'].get('body') == c.get('text')) for c in self.waiting_drafts(self.drafts())]

    def is_overtaken(self, comment, settled):
        """Whether a draft of a reply was overtaken on the forge: its thread is resolved there and was said in
        after the draft was made (settled, the forge's settled()), as when the user answered it there in
        other words ("Acknowledged" for a drafted "Done, …") or its reviewer took it back. It leaves the
        drafts as a posted one does, and its thread is hidden as any resolved there; a reply drafted to a
        thread resolved before it was made stays, the user's to post."""
        said, drafted = moment(settled.get(comment.get('replyTo'))), moment(comment.get('time'))
        return bool(said and drafted and said > drafted)

    def gone_replies(self):
        """The drafts of a reply that left the drafts, posted or overtaken on the forge, {draft id: the thread
        it answers}: what was asked under one goes with that thread (Review.listed_threads())."""
        if not self.forge:
            return {}
        kept = {c.get('id') for c, _ in self.drafted()}
        return {c['id']: c['replyTo'] for c in self.drafts()['comments'] if c.get('replyTo') and c.get('id') not in kept}

    def is_posted(self, comment, said):
        """Whether a draft was posted on the forge, which the user does by hand: the forge's comments have its
        text, as written, but for spaces, in a comment made after the draft was (said, the forge's said()): a
        reply's in the thread it answers, another's as the first comment of a thread on its file, so that a
        "Done" posted in one thread does not take a "Done" drafted for another, nor one said there before
        the draft was made. One marked so by hand (posted), as the page once did, stays posted."""
        if comment.get('posted'):
            return True
        where = comment['replyTo'] if comment.get('replyTo') \
            else f"file:{os.path.relpath(comment['path'], self.of['repo'])}" if comment.get('path') else None
        posted, drafted = moment(said.get((where, said_form(comment.get('text'))))), moment(comment.get('time'))
        return bool(posted and (not drafted or posted >= drafted))

    def drafted_threads(self):
        """The drafts for the forge, each a thread of one comment: 'draft' until a push sent it as it reads,
        then 'pushed', with where to submit it; gone from here once its review is submitted, when it is
        the forge's own thread. Each with where its lines are among the change's files on the forge
        (lineUrl), if it is on a file; and one a push puts in the review's text, by its place, says why the
        forge takes it on no line (inText): 'lines', it is on lines no hunk of the diff has; 'place', on
        none, a whole file, a folder or an item of the overview. One that answers a thread of the forge's
        names it (replyTo) and whom it answers (replyToAuthor), its lineUrl the thread there. canAsk: the
        agent can be asked about it, in a reply under it."""
        out = []
        # Whether the agent can be asked about a draft: a session made the review.
        can_ask = bool(self.reached_session())
        drafted = self.drafted()
        theirs = {thread['id']: thread for thread in self.forge.threads()} if any(c.get('replyTo') for c, _ in drafted) else {}
        for c, is_pushed in drafted:
            answered = theirs.get(c.get('replyTo'))
            # A reply is where the thread it answers is now, in this review's texts: the thread may have
            # moved since, and the draft may be of the CL's other review, whose lines are others.
            where = {name: answered.get(name) for name in placed_by} if answered else self.drafted_place(c)
            has_lines = bool(c.get('path')) and not c.get('isFile') and isinstance(c.get('start'), int) and isinstance(c.get('end'), int)
            where.update({name: True for name in ('isPlaced', 'isGone') if answered and answered.get(name)})
            form = self.pushed_form(c)
            # Why a push left it, or would, having no lines to put it on: said before one is made, and no more
            # once it has them. One pushed already is on the forge where it was put, and is only reworded there.
            left = None if c.get('left') in self.unplaced_whys().values() and not form.get('why') else c.get('left')
            if form.get('why') and not c.get('pushed'):
                left = form['why']
            out.append({**where, 'id': c['id'], 'goesTo': self.forge.name, 'lineUrl': self.line_url(c), 'canAsk': can_ask,
                        **({'replyTo': c['replyTo'], 'replyToAuthor': answered['entries'][-1].get('author') if answered else None}
                           if c.get('replyTo') else {}),
                        # One that resolves the thread it answers, or reopens it (settled_draft(), set_resolves()), and,
                        # where a reply settles a thread (Gerrit), whether the thread is resolved once it is posted
                        # (resolves), its Resolved: as it is now, unless the draft settles it.
                        **({'settles': c['settles']} if isinstance(c.get('settles'), bool) else {}),
                        **({'resolves': c['settles'] if isinstance(c.get('settles'), bool) else bool(answered and answered.get('isResolved'))}
                           if c.get('replyTo') and self.forge.settles_by_reply else {}),
                        **({'inText': 'lines' if has_lines else 'place'} if not form['path'] and not form.get('why') else {}),
                        **({'url': self.forge.files_url(pinned=False)} if is_pushed else {}),
                        'entries': [{'id': c['id'], 'by': 'user', 'time': c.get('time'), 'text': c.get('text'),
                                     'state': 'pushed' if is_pushed else 'draft', **({'left': left} if left else {}),
                                     # One the agent drafted for the user (add_drafts()): the page says whose.
                                     **({'draftedBy': c['draftedBy']} if c.get('draftedBy') else {}),
                                     # When the user accepted the agent's draft (accept_draft()).
                                     **({'accepted': c['accepted']} if c.get('accepted') else {})}]})
        return out

    def forge_cache(self):
        """What the forge last said of the change, as the record keeps it (review/github.json,
        review/gerrit.json), which on_page_load() brings up to date; the whole change's record, for a view of it."""
        return redpen.read_json(self.whole.review.folder / f'{self.forge.key}.json', {}) or {}

    def keep_forge_cache(self, cache):
        redpen.write_atomic(self.whole.review.folder / f'{self.forge.key}.json', json.dumps(cache, ensure_ascii=False).encode())

    def push(self, lock):
        """Sends the drafts to the forge, never submitted: to a PR as your pending review (base/github.py's
        push()), each on its lines where GitHub's diff has them, else in the review's text with its place;
        to a CL as drafts of yours on the change (base/gerrit.py's push()), which you send there. The forge
        is asked outside the lock, which the record's reads and writes take. Returns {pushed, left: [why],
        url, error}: how many are there now, and why the others are not; error, what the forge said, or that
        the server has no credential for it."""
        if not self.forge:
            raise redpen.Refusal(400, 'Not a review of a PR or a CL: nothing is pushed from here.')
        with lock:
            drafts = self.drafts()
        # Only those still drafts here: not one posted or overtaken on the forge, which a push would put
        # there again, nor one of the agent's the user has not accepted. With them the review's text, which
        # heads the pending review's.
        got = self.forge.push(self.accepted_drafts(drafts), drafts.get('last'), (self.review_text() or {}).get('body') or '')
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
        waiting = self.accepted_drafts(drafts)
        text = got.get('text') or {}
        # review: your pending review there now, if any; textLeft: why its text is not the one here.
        return {'pushed': sum(map(is_in, waiting)), 'left': [c['left'] for c in waiting if c.get('left')],
                'url': got['url'], 'error': got.get('error'), 'review': (got.get('review') or {}).get('review'),
                'textLeft': text.get('why') if text.get('act') == 'leave' else None}

    def submit(self, event, lock):
        """Submits the review to the forge, on the user's click alone, where it takes one from here (its
        events: a PR's on GitHub): a push first, so that your pending review has the drafts and the text as
        they read here, then what Submit review does there, as event, one of those. Nothing is submitted
        where the push failed or left a draft or the text out. Submitted, the drafts it had are the forge's
        own threads and the text went with them: the record's copy of the forge says so at once
        (noted_review()), and the forge is asked for anew behind the page. Returns the push's answer with
        {submitted, state, reviewUrl}."""
        if not self.forge or not self.forge.events:
            raise redpen.Refusal(400, self.forge.submit_needs if self.forge else 'Not a PR review: nothing is submitted from here.')
        if event not in self.forge.events:
            raise redpen.Refusal(400, f"A review is submitted as {', '.join(self.forge.events[:-1])} or {self.forge.events[-1]}.")
        got = self.push(lock)
        if got['error'] or got['left'] or got['textLeft']:
            return {**got, 'submitted': False}
        try:
            done = self.forge.submit(got['review'], event)
        except self.forge.api.Refused as e:
            return {**got, 'submitted': False, 'error': str(e)}
        with lock:
            drafts = self.drafts()
            drafts.pop('text', None)
            drafts.pop('last', None)
            self.keep_drafts(drafts)
            cache = self.forge_cache()
            self.keep_forge_cache({**cache, 'data': self.forge.noted_review(cache.get('data') or {}, done), 'checked': 0})
        self.on_page_load(lock)
        return {**got, 'submitted': True, 'state': done['state'], 'reviewUrl': done['url']}

    def stood(self, comment):
        """A draft on the lines its text stands at now (Review.standing()), as the page shows it and a push
        sends it: the change may have moved them since it was made. As it was made where it is a reply, which
        is in its thread, or on an older version's lines, whose text stays, and in a work tree's review, whose
        text is not the one on the forge. In the whole change's texts, by which the drafts are kept."""
        if self.whole is not self:
            return self.whole.stood(comment)
        if self.of.get('tree') or comment.get('replyTo') or comment.get('version'):
            return comment
        if comment.get('side') == 'base' and comment.get('anchorSide'):
            return self.stood_on_base(comment)
        return {**comment, **(self.review.standing(comment) or {})}

    def stood_on_base(self, comment):
        """A draft on lines a change takes away from the accepted text, which is what the changes to review
        show against, as on those lines of the change's base, the one text the forge has them in: their
        numbers differ once a change over them is accepted. The base has no such lines where the change itself
        had put them in before it took them away, as in a file it adds: they are gone, and it is at the head's
        line they stood after."""
        on_base = {**comment, 'side': 'orig', 'anchorSide': None}
        on_base.update(self.review.standing(on_base) or {})
        file = redpen.read_json(self.review.record / 'files' / f"{comment['key']}.json", {})
        is_added = bool(file.get('new')) and not self.review.move_of(comment['key'])
        if not is_added and not self.unplaced_why(on_base):
            return on_base
        line = comment.get('anchor') or 1
        return {**comment, 'side': 'disk', 'start': line, 'end': line, 'isGone': True}

    def unplaced_whys(self):
        """Why a push leaves a draft that has no lines to be put on: they were deleted since, or rewritten so
        that nothing tells where they are. On any other line it would be said of other text."""
        otherwise = 'delete it, or draft it on other lines'
        return {'isGone': f'its lines are gone from the {self.forge.change} since: {otherwise}',
                'isUntold': f'its lines were rewritten in the {self.forge.change} since, and nothing tells where they are now: {otherwise}'}

    def unplaced_why(self, comment):
        """That of a draft on the lines it stands at now (stood()); None of one that has them."""
        return next((why for name, why in self.unplaced_whys().items() if comment.get(name)), None)

    def pushed_form(self, comment):
        """A draft as a push takes it (base/github.py's push()), and as it is said where it is: on its lines
        as they stand now (stood(); side L, the base's; R, the head's) where the forge takes a comment there
        (its takes(): GitHub, in one of the diff's hunks alone; Gerrit, on any line of the change's files and
        on a whole file), and in the thread it answers, of either's; else, and on an item of the overview or a
        folder, by its place for the review's text; so too one on lines that an older version alone had, said to
        be that version's. One whose lines are gone, or rewritten so that nothing
        tells where they are, is on none, and says so (why)."""
        comment = self.stood(comment)
        repo = self.of['repo']
        relative = os.path.relpath(comment['path'], repo) if comment.get('path') else None
        side = 'L' if comment.get('side') == 'orig' else 'R'
        start, end = comment.get('start'), comment.get('end')
        has_lines = bool(relative) and not comment.get('isFile') and isinstance(start, int) and isinstance(end, int)
        is_on_file = bool(relative) and comment.get('item') is None and comment.get('folder') is None
        why = self.unplaced_why(comment) if has_lines and not comment.get('replyTo') else None
        # A reply is in its thread, wherever that is.
        version = comment.get('version')
        is_placed = is_on_file and not why and not version and (
            bool(comment.get('replyTo')) or self.forge.takes(relative, side, *((start, end) if has_lines else (None, None))))
        lines = '' if not has_lines else f':{start}' if start == end else f':{start}-{end}'
        where = (f"Overview: {comment['item']}" if comment.get('item') is not None
                 else os.path.relpath(comment['folder'].rstrip('/'), repo) + '/' if comment.get('folder') is not None
                 else f"{relative}{lines}" + (f" (as in {version['name']}, gone since)" if version else ' (base)' if has_lines and side == 'L' else '')
                      + ('' if not why else ', its lines gone since' if comment.get('isGone') else ', its lines rewritten since'))
        if comment.get('replyTo'):
            settles = {True: ', resolving it', False: ', reopening it'}.get(comment.get('settles'), '')
            where = f"{where}, a reply in its thread on {self.forge.name}{settles}"
        return {'id': comment['id'], 'body': comment.get('text') or '', 'pushed': comment.get('pushed'), 'side': side,
                'path': relative if is_placed else None, 'line': start if is_placed and has_lines else None,
                'end': end if is_placed and has_lines and end > start else None, 'where': where, 'quote': comment.get('quote'),
                **({'why': why} if why else {}),
                # The thread a reply answers, as the forge names it for a push; None where it has not named it.
                **({'replyTo': self.forge.thread_ref(comment['replyTo'])} if comment.get('replyTo') else {})}

    def line_url(self, comment):
        """Where a draft's lines, as they stand now (stood()), are among the change's files on its forge (said
        here of GitHub, whose rules they are; Gerrit goes to any line), as the review's head has them: the
        head's lines, or the base's for one on the text before; a whole file's, the file there; None for one
        on an item of the overview or on a folder. One whose push goes into the review's text, its lines in
        no hunk of the diff, has its link as well: GitHub opens the file's diff for it, not the line. The
        base's lines that read the same in the head are linked by the head's, as GitHub finds an unchanged
        line by those alone (on_head()); of those the diff takes away in part, the first run of lines it
        takes away (taken_away())."""
        if comment.get('replyTo'):
            # One that answers a thread there: the thread, where it is posted.
            return self.forge.thread_url(comment['replyTo'])
        if not comment.get('path') or comment.get('item') is not None or comment.get('folder') is not None:
            return None
        comment = self.stood(comment)
        relative = os.path.relpath(comment['path'], self.of['repo'])
        start, end = comment.get('start'), comment.get('end')
        # The file alone where nothing tells which lines, or an older version alone has them: those of its numbers have other text.
        has_lines = not any(comment.get(name) for name in ('isFile', 'isUntold', 'version')) and isinstance(start, int) and isinstance(end, int)
        lines = ('R', start, end) if has_lines else ()
        if has_lines and comment.get('side') == 'orig':
            there = on_head(self.hunks(relative), start, end)
            lines = ('R', *there) if there else ('L', *taken_away(self.hunks(relative), start, end))
        return self.forge.line_url(relative, lines)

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
        again, they would be posted twice; unaccepted, how many of the agent's the user has not accepted,
        left out too."""
        if not self.forge:
            raise redpen.Refusal(400, 'Not a review of a PR or a CL: it has no drafts to copy.')
        github = redpen.shared('github')
        order = {listed['key']: listed['readingOrder'] for listed in self.review.listing()['files']}
        drafted = self.drafted()
        unaccepted = sum(1 for c, is_pushed in drafted if not is_pushed and c.get('draftedBy'))
        ours = sorted((self.stood(c) for c, is_pushed in drafted if not is_pushed and not c.get('draftedBy')),
                      key=lambda c: (order.get(c.get('key'), len(order)), c.get('start') if isinstance(c.get('start'), int) else 0))
        said = []
        for c in ours:
            where, url, quote = self.pushed_form(c)['where'], self.line_url(c), github.short(c.get('quote'))
            said.append(f"**{f'[{where}]({url})' if url else where}**\n\n" + (f'> {quote}\n\n' if quote else '') + (c.get('text') or ''))
        body = (self.review_text() or {}).get('body') or ''
        return {'text': '\n\n---\n\n'.join(([body] if body else []) + said), 'count': len(ours),
                'left': len(drafted) - len(ours) - unaccepted, 'unaccepted': unaccepted, 'hasText': bool(body)}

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

    def settle(self, thread_id, resolved, lock, text=None):
        """Resolves a thread of the forge's, or reopens it, on the user's click alone, as the forge does it
        (its settle()): a PR's on GitHub at once, a CL's on Gerrit by a reply drafted in it."""
        if not self.forge:
            raise redpen.Refusal(400, 'Not a review of a PR or a CL: it has no thread to resolve.')
        return self.forge.settle(thread_id, resolved, lock, text)

    def settled_draft(self, thread_id, resolved, text=None):
        """Drafts the reply that resolves a thread of the forge's (a CL's on Gerrit), one of the forge's quick
        replies (text, the first of them by default), or reopens it, "Reopened", for the user to post with the
        other drafts: the one such draft of the thread, a second click's in place of the first's. A thread
        with a draft of a reply of another kind has its own Resolved to tick (set_resolves()), and takes no
        second. Returns {drafted: its id, resolved}."""
        theirs = next((t for t in self.forge.threads() if t['id'] == thread_id), None)
        if not theirs:
            raise redpen.Refusal(404, f'The {self.forge.change} has no such thread on {self.forge.name}.')
        quick = self.forge.quick_replies
        if text is not None and text not in quick:
            raise redpen.Refusal(400, f"A quick reply is {' or '.join(map(json.dumps, quick))}.")
        drafts = self.drafts()
        if any(c.get('replyTo') == thread_id and 'settles' not in c for c, _ in self.drafted()):
            raise redpen.Refusal(409, 'The thread has a draft of a reply already: tick its Resolved.')
        drafts['comments'] = [c for c in drafts['comments'] if not (c.get('replyTo') == thread_id and 'settles' in c and not c.get('posted'))]
        draft = {**{name: theirs[name] for name in placed_by if theirs.get(name) is not None}, 'id': f'{time.time_ns():x}',
                 'time': redpen.now(), 'text': (text or quick[0]) if resolved else 'Reopened', 'replyTo': thread_id, 'settles': resolved}
        drafts['comments'].append(draft)
        self.keep_drafts(drafts)
        return {'drafted': draft['id'], 'resolved': resolved}

    def set_resolves(self, comment_id, resolved):
        """Ticks a draft of a reply's Resolved, or unticks it, as Gerrit's reply box has it: whether the thread
        it answers is resolved once it is posted. Kept (settles) only where that is not how the thread is now,
        so a reply that leaves the thread as it is says nothing of it. Resolving with the agent's draft takes
        the draft as it reads, as Accept does; leaving the thread open does not. A forge that resolves no
        thread by a reply (GitHub) has none."""
        if not self.forge or not self.forge.settles_by_reply:
            raise redpen.Refusal(400, f'A reply on {self.forge.name if self.forge else "no forge"} resolves no thread.')
        drafts = self.drafts()
        found = next((c for c in drafts['comments'] if c.get('id') == comment_id), None)
        if not found or not found.get('replyTo'):
            raise redpen.Refusal(404, 'The page has no such draft of a reply.')
        theirs = next((t for t in self.forge.threads() if t['id'] == found['replyTo']), None)
        if theirs and bool(theirs.get('isResolved')) == resolved:
            found.pop('settles', None)
        else:
            found['settles'] = resolved
        if resolved:
            take_draft(found)
        self.keep_drafts(drafts)

    def on_page_load(self, lock):
        """A PR's comments on GitHub, a CL's on Gerrit, are asked for again as its page loads, once they are
        older than the forge's FRESH, behind the page: it shows those it has at once. A work tree's CL
        review reads the work tree again, and a view since an older version what it is behind in (follow())."""
        if not self.forge:
            return
        users.clear()
        self.follow(lock)
        if time.time() - (self.forge_cache().get('checked') or 0) <= self.forge.api.FRESH:
            return
        # One at a time for the whole change's page and the view's, which keep one answer.
        name = self.whole.review.session
        with fetching_lock:
            if name in fetching:
                return
            fetching.add(name)

        def run():
            try:
                was = self.forge.facts()
                got = self.ask_forge()
                if self.of.get('tree') and ((got.get('data') or {}).get('change') or {}).get('revision') != was.get('revision'):
                    # A new patch set, told of after the reread above began: read again at the page's next
                    # poll, for the view since it.
                    read_again_soon(name)
            except (OSError, ValueError):
                pass
            finally:
                with fetching_lock:
                    fetching.discard(name)

        threading.Thread(target=run, daemon=True).start()

    def follow(self, lock):
        """Reads again, behind the page, what the review is behind in: a work tree's CL review, the work tree
        (reread()); a view since an older version, the whole change's review where that was made of a newer
        head, and the version where it is another now, your last review's commit once you reviewed again."""
        whole = self.whole
        if self.of.get('tree'):
            reread(self.review, lock)
        elif whole is not self:
            version = whole.current_version() or {}
            if any(whole.of[name] != self.of[name] for name in ('base', 'head')) or version.get('commit') != self.of['since']['commit']:
                read_behind(whole.review.record.name, lambda: since_review(whole.review.record, lock))

    def ask_git(self):
        """Has what git says of the forge's threads (the file one was renamed to, the base's text one is on)
        and of the change's older versions kept, for the listing to find under the records' lock
        (Review.ask_git())."""
        if self.forge:
            self.forge.threads()
            self.whole.forge.versions()

    def on_poll(self, lock):
        """What the review is behind in is read again behind its open page too (follow()), at most once in
        reread_gap seconds: else an edit made while the page is open, one a comment asked for, shows only
        once the page loads again. What was accepted in one of its two views alone is first joined
        (join_accepts()): the poll has the records' lock."""
        if self.forge:
            join_accepts(self.review)
            self.follow(lock)

    def fresh_forge(self):
        """Asks the forge again where what the record has of it is older than the forge's FRESH, as a page
        load does, for a command that reads it with no page loaded (review.py --threads, --draft): a thread
        made, answered or resolved there since is known to it."""
        if self.forge and time.time() - (self.forge_cache().get('checked') or 0) > self.forge.api.FRESH:
            self.ask_forge()

    def ask_forge(self):
        """Asks the forge for the change's comments and the change itself again (its fetch()) and keeps what
        it said in the record (forge_cache()): what it had, where the forge is not reached. Returns it."""
        got = self.forge.api.fetch(*self.forge.ref(), self.forge_cache())
        self.keep_forge_cache(got)
        return got

    def catch_up(self, lock):
        """Brings the review up to the change as its forge has it now, on the user's click (the page's
        behind), as the forge does it (its catch_up()), and its view since an older version with it, where
        there is one. Returns the forge's answer, with the version the review is of now by its name (at),
        and the one it was of before (left, {id, and hint where nothing changed since}), where the page can
        show what changed since."""
        if not self.forge:
            raise redpen.Refusal(400, 'Not a PR review: there is no PR to catch up with.')
        whole = self.whole
        got = whole.forge.catch_up(lock)
        now = redpen.Review(whole.review.record.name).source
        if info_of(whole.review.record.with_name(whole.review.record.name + since_suffix)):
            try:
                since_review(whole.review.record, lock)
            except redpen.Refusal:
                # The review is up to the change; its view follows behind its page (follow()).
                pass
        left = next((version for version in now.forge.versions() if version['commit'] == whole.of['head']), None)
        return {**got, 'at': now.forge.head_name(),
                **({'left': {name: left[name] for name in ('id', 'hint') if left.get(name)}} if got['isMoved'] and left else {})}


def said_form(text):
    """A comment's text as comments are matched by it: its words, whatever spaces are between them."""
    return ' '.join((text or '').split())


def said_at(said, key, time):
    """Keeps in said, a forge's said(), when a comment (key, its thread and text) was said, the latest of
    those that read the same; in a forge's settled(), by its thread alone, when it was last said in."""
    if time and (key not in said or moment(time) > moment(said[key])):
        said[key] = time


def moment(time):
    """A time as records and forges write it (ISO 8601, a Z for UTC too), to compare; None where it is none."""
    try:
        found = datetime.datetime.fromisoformat(time.replace('Z', '+00:00'))
    except (AttributeError, ValueError):
        return None
    return found if found.tzinfo else found.replace(tzinfo=datetime.timezone.utc)


class Forge(abc.ABC):
    """The place a review's change is on, as its review (the Source) and the page have it, whichever it is:
    what it last said of the change (the record's review/<key>.json, as its client's fetch() leaves it,
    base/<key>.py), the change's threads there, the ways to them, and what goes there. What the forges have
    alike is here, and what one alone does is refused here; each (GitHub, Gerrit, listed in forges) says the
    rest, and a review's comments ask for none of them by its name. Another is a class more there, its client in
    base/, and its half of the page in page/forges.js, whose words and addresses the page makes itself.

    Each says of itself: key, its client's name and the page's for it; name, as it is read; change, what a
    change is called there; told_by, what names its change in the review's info ("<place>#<number>");
    prefix, what a comment's id here has before the forge's own; held, where a pushed draft is; sends, what
    the user does with the review there, once its comments are in."""
    key = name = change = told_by = prefix = held = sends = None
    # What a pushed review may be submitted as from here; none where it is the user's to send there, which
    # submit_needs then says.
    events, submit_needs = (), None
    # The words of a reply that resolves the thread it is drafted in, the first the default; none where a
    # thread is resolved at a click.
    quick_replies = ()
    # Whether the change is the user's own, its files theirs to have changed.
    is_users_change = False

    def __init__(self, source):
        self.source, self.of = source, source.of
        self.api = redpen.shared(self.key)

    @property
    def settles_by_reply(self):
        """Whether a thread is resolved by a reply drafted in it, not at a click."""
        return bool(self.quick_replies)

    def ref(self):
        """The change as its client takes it: a PR's owner/repo and number, a CL's Gerrit host and number."""
        place, number = self.of[self.told_by].split('#')
        return place, int(number)

    def data(self):
        """What the forge last said of the change and its comments, as its client keeps it."""
        return self.source.forge_cache().get('data') or {}

    @abc.abstractmethod
    def label(self):
        """What the change is called: its repository and number."""

    @abc.abstractmethod
    def facts(self):
        """What the forge last said of the change itself: {title, state, author, …}."""

    @abc.abstractmethod
    def can_push(self):
        """Whether the server has what a push there needs."""

    @abc.abstractmethod
    def push(self, comments, last, body):
        """Sends the user's drafts there, never submitted, body the review's text: Source.push() says what of it."""

    def submit(self, review, event):
        """Submits the review a push made there, as one of events: {review, state, url}."""
        raise redpen.Refusal(400, self.submit_needs)

    def noted_review(self, data, done):
        """data(), with the review submit() has just submitted (done) in it."""
        return data

    @abc.abstractmethod
    def settle(self, thread_id, resolved, lock, text=None):
        """Resolves a thread, or reopens it: at once, {resolved, by}, or by a reply drafted, text one of
        quick_replies, {drafted, resolved}."""

    def catch_up(self, lock):
        """Makes the review again of the change as the forge has it now: {head, isMoved}, the head it is of
        then, and whether it was of another head or base."""
        raise redpen.Refusal(400, f"A {self.change}'s review is not brought up from the page: make it again.")

    def is_behind(self):
        """Whether the change has commits the review has not; False where that is not told."""
        return False

    @abc.abstractmethod
    def head_name(self):
        """What the version of the change the review is of is called: the Dec 18 push, patch set 14; a commit
        by its hash where the forge tells no more of it."""

    @abc.abstractmethod
    def versions(self):
        """The older versions of the change that the review can show what changed since, for the page's menu:
        your last review's first, else another's, then the others, the newest first (isOld): each {id,
        commit, label, item, its name in the menu, note, patchSet, a CL's}, and where there is nothing to
        show since it, why (hint, isOff). None in the menu twice."""

    @abc.abstractmethod
    def bring(self, version):
        """Fetches a version's commit into the clone."""

    @abc.abstractmethod
    def parent_of(self, commit, base):
        """The commit a version of the change is made on, base the review's; '' where the clone has none."""

    @abc.abstractmethod
    def url(self):
        """Where the change is."""

    @abc.abstractmethod
    def files_url(self, pinned=True):
        """Where its files are: as the review has them, or (not pinned) as the forge has them now."""

    @abc.abstractmethod
    def line_url(self, relative, lines):
        """A file among the change's files, at lines of it: (side, start, end), side R the head's, L the
        base's; the file alone with none."""

    def file_url(self, relative):
        """A file among the change's files, as an address to hand on."""
        return self.line_url(relative, ())

    @abc.abstractmethod
    def file_listing(self, relative):
        """What the page makes a file's own line_url() of (lineUrl in page/forges.js), beside prFilesUrl."""

    @abc.abstractmethod
    def thread_url(self, thread_id):
        """Where a thread is there, by its id here."""

    def thread_ref(self, thread_id):
        """A thread as a push names it, by its id here."""
        return thread_id.removeprefix(self.prefix)

    def takes(self, relative, side, start, end):
        """Whether the forge takes a comment on those lines of a file of the change, or on the whole of one
        (no lines): anywhere, but where a forge says otherwise."""
        return True

    @abc.abstractmethod
    def review_states(self):
        """What became of what was pushed, {the id a push gave it: its state there}: PENDING, not sent yet."""

    @abc.abstractmethod
    def told_threads(self):
        """The change's threads there in short, by which a draft is told to be posted or overtaken: each {id,
        its id here; path, its file's, None for one on none; isResolved; comments, [(text, time)], the
        oldest first}."""

    def said(self):
        """The change's comments there as is_posted() matches a draft by them, {(thread, text): when it was
        last said}: each with its thread's id, and a thread's first with its file too (file:<path>), as a
        draft on lines names no thread."""
        out = {}
        for thread in self.told_threads():
            if thread['path']:
                text, time = thread['comments'][0]
                said_at(out, (f"file:{thread['path']}", said_form(text)), time)
            for text, time in thread['comments']:
                said_at(out, (thread['id'], said_form(text)), time)
        return out

    def settled(self):
        """The change's threads resolved there, {thread id: when it was last said in}, as is_overtaken() takes
        a draft of a reply that one was answered in since."""
        out = {}
        for thread in self.told_threads():
            if thread['isResolved']:
                for _, time in thread['comments']:
                    said_at(out, thread['id'], time)
        return out

    @abc.abstractmethod
    def threads(self):
        """The change's threads there, as the page shows any (shown_thread()), the resolved ones too, each at
        its lines in the review's texts."""

    def shown_thread(self, ref, where, comments, **told):
        """One thread as the page shows it, whichever forge it is from, answered by a draft made here
        (canReply): where, its place in the review's texts, {key, path, side, start, end, quote, …}; its
        comments, the oldest first, {id, author, time, text, url, isAi, an AI reviewer's}, their ids the
        forge's own, as ref, the thread's; told, what is said of it: url, the way to it; isResolved, which
        the page hides till asked; canSettle, whether that is changed from here; note, what else stands
        beside that way."""
        return {**where, 'id': f'{self.prefix}{ref}', 'origin': self.name, 'canReply': True, **told,
                'entries': [{**comment, 'id': f"{self.prefix}{comment['id']}", 'by': self.key} for comment in comments]}


class GitHub(Forge):
    """A PR's forge. The drafts are pushed there as the user's pending review, with a token, which is
    submitted from here; a thread is resolved there at a click."""
    key, name, change, told_by, prefix = 'github', 'GitHub', 'PR', 'pr', 'gh-'
    held, sends = 'in your pending review on GitHub', 'submit'

    @property
    def events(self):
        return self.api.EVENTS

    def label(self):
        return self.of['pr']

    def facts(self):
        """What GitHub last said of the PR: {title, state, author, head, base, branch, repo, opened}."""
        return self.data().get('pr') or {}

    def can_push(self):
        return bool(os.environ.get('GITHUB_TOKEN'))

    def push(self, comments, last, body):
        """The drafts as your pending review on the PR, the review's text at its head (base/github.py's push())."""
        return self.api.push(*self.ref(), self.of['head'], [self.source.pushed_form(c) for c in comments], last, body=body)

    def submit(self, review, event):
        return self.api.submit(*self.ref(), self.of['head'], review, event)

    def noted_review(self, data, done):
        return {**data, 'reviews': [r for r in data.get('reviews') or [] if r.get('id') != done['review']] +
                                   [{'id': done['review'], 'state': done['state']}]}

    def settle(self, thread_id, resolved, lock, text=None):
        """At once, as GitHub's Resolve conversation does; the record's copy then says what GitHub answered."""
        with lock:
            thread = self.thread_ref(thread_id)
        if not thread:
            raise redpen.Refusal(404, 'GitHub has not named that thread: resolving needs GITHUB_TOKEN.')
        try:
            got = self.api.settle(thread, resolved)
        except self.api.Refused as e:
            raise redpen.Refusal(502, str(e))
        with lock:
            cache = self.source.forge_cache()
            for named in cache.get('threads') or []:
                if named.get('id') == thread:
                    named.update(got)
            self.source.keep_forge_cache(cache)
        return got

    def catch_up(self, lock):
        """GitHub is asked which branch the PR is for, that branch and the PR's head are fetched into the
        clone, and the review is made again of their merge base and that head, as the command makes it
        (revisions_review()), so what was accepted stays. GitHub and git are asked outside the lock, which
        the record's writing takes."""
        slug, number = self.ref()
        told = self.source.ask_forge()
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

    def url(self):
        return self.api.pr_url(*self.ref())

    def files_url(self, pinned=True):
        return self.api.files_url(*self.ref(), self.of['head']) if pinned else self.api.files_url(*self.ref())

    def line_url(self, relative, lines):
        return self.api.line_url(*self.ref(), self.of['head'], relative, *lines)

    def file_url(self, relative):
        """Not pinned to the review's head: of the PR as it is when read."""
        return self.api.line_url(*self.ref(), None, relative)

    def thread_url(self, thread_id):
        """A thread's first comment's address."""
        return next((c.get('html_url') for c in self.data().get('review') or [] if f"gh-{c.get('id')}" == thread_id), None)

    def thread_ref(self, thread_id):
        """A thread as a push names it, GitHub's own id of it, which it tells with a token; None before."""
        named = next((t for t in self.source.forge_cache().get('threads') or [] if f"gh-{t.get('root')}" == thread_id), None)
        return named and named.get('id')

    def takes(self, relative, side, start, end):
        """Whether GitHub takes a comment there: on lines in one hunk of the file's diff alone."""
        return start is not None and self.source.is_in_hunk(relative, side, start, end)

    def file_listing(self, relative):
        """A file's place on the page of the PR's files, which the PR's address there goes before (prFilesUrl)
        and a line may follow; and its diff's hunks, by which the page tells the base's lines that read the
        same in the head, linked by the head's (the source's hunks()), and, with their context as GitHub
        shows them, the lines it takes a comment on (shown_hunks())."""
        return {'prAnchor': self.api.file_anchor(relative), 'prHunks': self.source.hunks(relative),
                'prShownHunks': self.source.shown_hunks(relative)}

    def line_comments(self):
        """The PR's comments on lines by their threads, {the first's id: [comment, …], the oldest first}, as
        GitHub gives them. Not the pending review's, which it shows to its author alone: they are drafts
        pushed from here."""
        data, out = self.data(), {}
        pending = {r.get('id') for r in data.get('reviews') or [] if r.get('state') == 'PENDING'}
        for c in sorted((c for c in data.get('review') or [] if c.get('pull_request_review_id') not in pending),
                        key=lambda c: c.get('created_at') or ''):
            out.setdefault(c.get('in_reply_to_id') or c.get('id'), []).append(c)
        return out

    def told_threads(self):
        resolved = {t.get('root') for t in self.source.forge_cache().get('threads') or [] if t.get('resolved')}
        # One whose first comment was deleted has the others alone, none of them made on the file.
        return [{'id': f'gh-{root}', 'path': comments[0].get('path') if comments[0].get('id') == root else None,
                 'isResolved': root in resolved, 'comments': [(c.get('body'), c.get('created_at')) for c in comments]}
                for root, comments in self.line_comments().items()]

    def review_states(self):
        """The PR's reviews on GitHub, each one's state by its id: a pushed draft's is PENDING until submitted."""
        return {r.get('id'): r.get('state') for r in self.data().get('reviews') or []}

    def is_behind(self):
        """GitHub, asked since the review was last made, named another head than the review's. Asked before that it says nothing, as the review may be of a newer
        head than the one GitHub named then."""
        cache = self.source.forge_cache()
        head = ((cache.get('data') or {}).get('pr') or {}).get('head')
        try:
            made = datetime.datetime.fromisoformat(self.of.get('updated') or '').timestamp()
        except ValueError:
            return False
        return bool(head) and head != self.of['head'] and (cache.get('fetched') or 0) > made

    def head_name(self):
        day = next((day_of(push.get('time')) for push in self.data().get('pushes') or [] if push['commit'] == self.of['head']), '')
        return f'the {day} push' if day else self.of['head'][:7]

    def versions(self):
        """By what GitHub tells of the PR's reviews, each with the commit it was made on, and of the pushes to
        its branch: those since it was opened, and the one it was opened with, before the review's head.
        Where GitHub tells no pushes, the head the review was of before this one."""
        repo, head, base = self.of['repo'], self.of['head'], self.of['base']
        pr, data = self.facts(), self.data()
        opened, pushes = moment(pr.get('opened')), []
        for push in data.get('pushes') or []:
            pushes.append(push)
            if opened and (moment(push.get('time')) or opened) <= opened:
                break
        at = next((n for n, push in enumerate(pushes) if push['commit'] == head), -1)
        pushes = pushes[at + 1:]
        if self.of.get('left') and not data.get('pushes'):
            pushes = [{'commit': self.of['left'], 'time': None}]
        pushes = list({push['commit']: push for push in reversed(pushes) if push['commit'] != head}.values())[::-1]
        days = [day_of(push['time']) for push in pushes]
        off = lambda commit: {'hint': 'only rebased since', 'isOff': True} if is_only_rebased(repo, base, commit, head) else {}
        out, review = [], self.last_review()
        if review:
            commit = review['commit_id']
            whose = 'your' if review['isYours'] else f"@{review['user']['login']}'s"
            count = review['count']
            said = [day_of(review.get('submitted_at')), f"{count} comment{'s' if count != 1 else ''}" if count else '']
            out.append({'id': 'review', 'commit': commit, 'label': f'Since {whose} review', 'item': f'Since {whose} review',
                        'note': ', '.join(filter(None, said)), **({'hint': 'nothing new since', 'isOff': True} if commit == head else off(commit))})
        for push, day in zip(pushes, days):
            if push['commit'] == (review or {}).get('commit_id'):
                continue
            when = day_of(push['time'], is_timed=days.count(day) > 1) or push['commit'][:7]
            out.append({'id': push['commit'], 'commit': push['commit'], 'label': f'Since the {when} push' if day else f'Since {when}', 'item': when,
                        'note': subject_of(repo, push['commit'], head) or '', 'isOld': True, **off(push['commit'])})
        return out[:versions_listed]

    def last_review(self):
        """The last review of the PR submitted on GitHub, yours where you made one: as GitHub gives it, with
        whether it is yours (isYours: by the token's user, else git's github.user) and how many comments that
        reviewer made on that commit (count). Not the author's, a bot's, nor one that is a reply alone."""
        data, author = self.data(), self.facts().get('author')
        you = (self.source.forge_cache().get('me') or user_of(self.of['repo'], 'github.user') or '').lower()
        said = {}
        for comment in data.get('review') or []:
            said.setdefault(comment.get('pull_request_review_id'), []).append(comment)
        is_reply = lambda review: review.get('state') == 'COMMENTED' and not review.get('body') and bool(said.get(review['id'])) \
            and all(comment.get('in_reply_to_id') for comment in said[review['id']])
        reviews = [review for review in data.get('reviews') or []
                   if review.get('commit_id') and review.get('state') != 'PENDING' and (review.get('user') or {}).get('login')
                   and review['user'].get('type') != 'Bot' and review['user']['login'] != author and not is_reply(review)]
        of_you = [review for review in reviews if review['user']['login'].lower() == you]
        last = max(of_you or reviews, key=lambda review: review.get('submitted_at') or '', default=None)
        if not last:
            return None
        count = sum(len(said.get(review['id']) or ()) for review in reviews
                    if review['user']['login'] == last['user']['login'] and review['commit_id'] == last['commit_id'])
        return {**last, 'isYours': bool(of_you), 'count': count}

    def bring(self, version):
        with fetched_lock:
            fetched(self.of['repo'], remote_of(self.of['repo'], self.ref()[0]), version['commit'])

    def parent_of(self, commit, base):
        """Where the PR's branch left the one it is for, at that commit."""
        return (redpen.git(self.of['repo'], 'merge-base', commit, base) or b'').decode().strip()

    def threads(self):
        """Each on the lines of the head (a comment on GitHub's right side) or the base (its left) it is on,
        found again by the lines it quotes where the text moved (commented_lines()); resolved from here where
        GitHub named it, which it does with a token."""
        named = {t.get('root'): t for t in self.source.forge_cache().get('threads') or []}
        out = []
        for root_id, comments in self.line_comments().items():
            root = next((c for c in comments if c.get('id') == root_id), comments[0])
            if root.get('path'):
                out.append(self.shown_thread(
                    root_id, self.commented_lines(root),
                    [{'id': c.get('id'), 'author': (c.get('user') or {}).get('login') or '?', 'time': c.get('created_at'),
                      'text': c.get('body') or '', 'url': c.get('html_url')} for c in comments],
                    url=root.get('html_url'), canSettle=root_id in named, isResolved=bool((named.get(root_id) or {}).get('resolved'))))
        return out

    def commented_lines(self, comment):
        """Where a GitHub line comment is in the review's texts: its file, its side (the head's text, disk,
        for GitHub's right side; the base's, orig, for its left), its lines, and the lines it quotes, the
        last of its diff hunk on that side; an outdated one (no line in GitHub's head now) by its old lines,
        or where they were deleted, said to be gone (isGone), on the line they stood under; and with none, on
        the whole file."""
        record = self.source.review.record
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
        place = (on_newer(self.source.base_text(k, comment['path']), redpen.read_bytes(record / 'head' / k), start, end)
                 if side == 'orig' and end else {'side': side, 'start': start, 'end': end})
        if place['side'] == 'orig':
            place = self.source.on_older(comment['path'], place)
        is_outdated = comment.get('line') is None
        # An outdated one's lines, which GitHub says no more of: whether they were deleted, nothing put in their
        # place, as the file at the commit they were on tells, where the clone has it. It is then on the line they
        # stood under, as one of Gerrit's is; lines that read elsewhere now were moved, and it goes with them.
        made_on = comment.get('original_commit_id')
        then = (text_at(self.of['repo'], made_on, comment['path'], self.of['head'])
                if is_outdated and side == 'disk' and end and re.fullmatch(r'[0-9a-f]{40}', made_on or '') else None)
        if then is not None:
            now = redpen.read_bytes(record / 'head' / k) or b''
            over = deleted_under(then, now, start, end)
            if over is not None and ' '.join(quote.split()) not in ' '.join(now.decode('utf-8', 'replace').split()):
                place = {'side': side, 'start': max(1, over), 'end': max(1, over), 'isGone': True}
        return {'key': k, 'path': path, **place, 'quote': quote, 'isFile': not end, 'isOutdated': is_outdated}


class Gerrit(Forge):
    """A CL's forge. Its threads are found again in the review's texts by the lines they were made on; the
    drafts are pushed there as drafts of the user's on the change, with depot_tools' sign-in, or copied out
    to post by hand; nothing is sent there from here: the user sends their drafts on Gerrit. A thread is
    resolved by a reply that says so, as Gerrit's quick replies do."""
    key, name, change, told_by, prefix = 'gerrit', 'Gerrit', 'CL', 'cl', 'gr-'
    held, sends = 'among your drafts on Gerrit', 'send'
    quick_replies, is_users_change = ('Done', 'Ack'), True
    submit_needs = 'Nothing is sent on Gerrit from here: push the drafts, then send them there (Reply).'
    # The CL's description as a file of the review, at the repository's top: Gerrit's /COMMIT_MSG.
    message_file = 'COMMIT_MSG'

    @staticmethod
    def asked(record, host, number):
        """What Gerrit says of the change now, asked as a review of it is made and kept in its record
        (review/gerrit.json), where the page finds it; refused where Gerrit does not tell of the change and
        the record has nothing of it yet."""
        place = record / 'review' / 'gerrit.json'
        told = redpen.shared('gerrit').fetch(host, number, redpen.read_json(place, {}) or {})
        if not (told.get('data') or {}).get('change'):
            raise redpen.Refusal(502, f"The CL {number} on {host}: {told.get('error') or 'Gerrit did not answer'}.")
        place.parent.mkdir(parents=True, exist_ok=True)
        redpen.write_atomic(place, json.dumps(told, ensure_ascii=False).encode())
        return told

    def label(self):
        return f"{self.of.get('project') or self.ref()[0]}#{self.ref()[1]}"

    def facts(self):
        """What Gerrit last said of the change: {project, number, title, state, author, patchSet, revision,
        patchSets, unresolved}."""
        return self.data().get('change') or {}

    def is_behind(self):
        """The review is of a patch set, by its commit, and there is a later one. Not told of a work tree's,
        nor of one of a commit of the clone that is no patch set."""
        sets = self.facts().get('patchSets') or []
        return not self.of.get('tree') and any(each['revision'] == self.of['head'] for each in sets[:-1])

    def catch_up(self, lock):
        """Gerrit is asked for the CL's latest patch set, that is fetched into the clone, and the review is
        made again of it, as the command makes it (revisions_review()), so what was accepted stays. Gerrit
        and git are asked outside the lock."""
        if self.of.get('tree') or all(each['revision'] != self.of['head'] for each in self.facts().get('patchSets') or []):
            raise redpen.Refusal(400, 'The review is of a commit of the clone, not of a patch set: make it again.')
        told = self.source.ask_forge()
        change = self.facts()
        head = change['revision']
        if redpen.git(self.of['repo'], 'cat-file', '-t', head) is None:
            self.bring({'commit': head, 'patchSet': change['patchSet']})
        base = self.parent_of(head, None)
        with lock:
            revisions_review(self.of['repo'], base, head, None, self.of.get('owner'), self.url(), told=told)
        return {'head': head, 'isMoved': (base, head) != (self.of['base'], self.of['head'])}

    def head_name(self):
        number = next((each['number'] for each in self.facts().get('patchSets') or [] if each['revision'] == self.of['head']), None)
        return f'patch set {number}' if number else self.of['head'][:7]

    def versions(self):
        """The CL's patch sets before the review's own, or all of them where the review is of no patch set: of
        a commit of the clone, or of a work tree, which starts since the latest one (its id latest). With the
        last patch set a reviewer commented on, as your last review where you did."""
        change, is_tree = self.facts(), bool(self.of.get('tree'))
        sets = [each for each in change.get('patchSets') or [{'number': change.get('patchSet'), 'revision': change.get('revision')}]
                if each.get('number') and isinstance(each.get('revision'), str)]
        at = None if is_tree else next((n for n, each in enumerate(sets) if each['revision'] == self.of['head']), None)

        def told(n):
            """Of a patch set, what is the same whichever way it is listed."""
            each, off = sets[n], {}
            if at is not None:
                kinds = {later.get('kind') for later in sets[n + 1:at + 1]}
                why = ('nothing new since' if n >= at else 'only rebased since' if kinds <= {'TRIVIAL_REBASE', 'NO_CHANGE'} else
                       'no code changed since' if kinds <= {'TRIVIAL_REBASE', 'NO_CHANGE', 'NO_CODE_CHANGE', 'TRIVIAL_REBASE_WITH_MESSAGE_UPDATE'} else None)
                off = {'hint': why, 'isOff': True} if why else {}
            return {'commit': each['revision'], 'patchSet': each['number'], **off}
        out = []
        if is_tree and sets:
            number = sets[-1]['number']
            out.append({'id': 'latest', 'label': f'Since patch set {number}', 'item': f'Since patch set {number}',
                        'note': f'patch set {number} → work tree', **told(len(sets) - 1)})
        reviewed, whose = self.last_reviewed()
        n = next((n for n, each in enumerate(sets) if each['number'] == reviewed), None)
        if n is not None and not (out and n == len(sets) - 1):
            out.append({'id': 'review', 'label': f'Since {whose} review', 'item': f'Since {whose} review', 'note': f'patch set {reviewed}', **told(n)})
        listed = {version['patchSet'] for version in out}
        for n in range(len(sets) if at is None else at)[::-1]:
            number = sets[n]['number']
            if number not in listed:
                out.append({'id': sets[n]['revision'], 'label': f'Since patch set {number}', 'item': str(number), 'note': day_of(sets[n].get('time')),
                            'isOld': True, **told(n)})
        return out[:versions_listed]

    def last_reviewed(self):
        """The last patch set a reviewer commented on, and whose review that is, as the menu says it: yours, by
        git's user.name, where you commented on one; (None, '') where nobody has. Not the CL's owner's
        comments, nor an AI's."""
        owner, by = self.facts().get('author'), {}
        for comment in self.data().get('comments') or []:
            if comment.get('patchSet') and not comment.get('isAi') and comment.get('author') not in (owner, None):
                by[comment['author']] = max(comment['patchSet'], by.get(comment['author'], 0))
        if not by:
            return None, ''
        you = user_of(self.of['repo'], 'user.name')
        who = you if you in by else max(by, key=by.get)
        return by[who], 'your' if who == you else f"{who}'s"

    def bring(self, version):
        """From Gerrit's git host, its review host's name without -review: chromium-review.googlesource.com's,
        chromium.googlesource.com. Fetched by its address, no remote of the clone named or changed."""
        host, number = self.ref()
        project = self.facts().get('project') or self.of.get('project')
        if project:
            with fetched_lock:
                fetched(self.of['repo'], f"https://{host.replace('-review.', '.', 1)}/{project}",
                        f"refs/changes/{number % 100:02d}/{number}/{version['patchSet']}")

    def parent_of(self, commit, base):
        """A patch set is one commit, on its parent."""
        return (redpen.git(self.of['repo'], 'rev-parse', '--verify', '--quiet', f'{commit}^') or b'').decode().strip()

    def patch_set(self):
        """The CL's latest patch set, as Gerrit last said, which a link to a file there is of."""
        return self.facts().get('patchSet') or self.of.get('patchSet') or 1

    def can_push(self):
        return self.api.can_push(self.ref()[0])

    def push(self, comments, last, body):
        """The drafts as drafts of yours on the CL (base/gerrit.py's push()). The review's text is left:
        Gerrit keeps no draft of a reply's own words."""
        # Those still drafts here (Source.push()): not sent, posted or overtaken on Gerrit since.
        got = self.api.push(*self.ref(), [self.pushed_input(c) for c in comments])
        why = 'Gerrit keeps no draft of the review\'s text: copy it into your Reply there' if body else None
        return {**got, 'url': self.url(), 'review': None, 'text': {'act': 'leave' if why else 'same', 'why': why}}

    def pushed_input(self, comment):
        """A draft as base/gerrit.py's push() takes it: Gerrit's own place for it. A reply is where its
        thread is, on the thread's patch set, under the thread's last comment, and leaves the thread
        resolved or not as it was unless it settles it; another is on its lines in the latest patch set, as
        they stand there now (Source.stood()), which the review's head must be. One on no file of the CL, one
        made on a work tree's lines, which no patch set has, and one that has no lines there now
        (Source.unplaced_why()) is left, saying why."""
        form = {'id': comment['id'], 'body': comment.get('text') or '', 'pushed': comment.get('pushed')}
        if comment.get('replyTo'):
            thread = next((t for t in self.comment_threads() if t['comments'][0]['id'] == self.thread_ref(comment['replyTo'])), None)
            if not thread:
                return {**form, 'why': 'the thread it answers is no longer on Gerrit'}
            root = thread['comments'][0]
            return {**form, 'path': root['path'], 'patchSet': root['patchSet'], 'side': root['side'], 'line': root.get('end'),
                    'replyTo': thread['comments'][-1]['id'],
                    'unresolved': not comment['settles'] if isinstance(comment.get('settles'), bool) else thread['unresolved']}
        if not comment.get('path') or comment.get('item') is not None or comment.get('folder') is not None:
            return {**form, 'why': 'on no file of the CL: copy it into your Reply on Gerrit'}
        if comment.get('onTree'):
            return {**form, 'why': "made on the work tree's lines, which no patch set has: copy it, or upload the patch set and draft it on the CL's page"}
        revision = self.facts().get('revision')
        if revision and revision != self.of['head']:
            return {**form, 'why': f'the review is not of patch set {self.patch_set()}: run it again, then push'}
        comment = self.source.stood(comment)
        why = f"on lines {comment['version']['name']} had and the CL has no more: copy it into your Reply on Gerrit" if comment.get('version') \
            else self.source.unplaced_why(comment)
        if why:
            return {**form, 'why': why}
        start, end = comment.get('start'), comment.get('end')
        has_lines = not comment.get('isFile') and isinstance(start, int) and isinstance(end, int)
        side, relative = 'orig' if comment.get('side') == 'orig' else 'disk', os.path.relpath(comment['path'], self.of['repo'])
        lines = self.source.whole.commented_text(comment['key'], relative, side) if has_lines and end > start else []
        return {**form, 'path': self.named(relative), 'patchSet': self.patch_set(),
                'side': 'PARENT' if side == 'orig' else 'REVISION', 'unresolved': True,
                **({'line': end} if has_lines else {}),
                **({'range': {'start_line': start, 'start_character': 0, 'end_line': end, 'end_character': len(lines[end - 1])}}
                   if len(lines) >= end > 0 else {})}

    def settle(self, thread_id, resolved, lock, text=None):
        """By the reply that does it there, drafted: nothing is sent."""
        with lock:
            return self.source.settled_draft(thread_id, resolved, text)

    def at(self):
        return (self.ref()[0], self.of.get('project') or '', self.ref()[1])

    def url(self):
        return self.api.change_url(*self.at())

    def files_url(self, pinned=True):
        """The CL's latest patch set there, which a file's path follows; not pinned, the CL."""
        return self.api.files_url(*self.at(), self.patch_set()) if pinned else self.url()

    def named(self, relative):
        """A file of the review by Gerrit's name for it: the description's is its own."""
        return self.api.MESSAGE if relative == self.message_file else relative

    def line_url(self, relative, lines):
        """A file of the CL's latest patch set, at the first of the lines: (side, start, end), side R the
        patch set's, L its base's."""
        return self.api.line_url(*self.at(), self.patch_set(), self.named(relative), *lines[:2])

    def thread_url(self, thread_id):
        return self.api.comment_url(*self.at(), self.thread_ref(thread_id))

    def file_listing(self, relative):
        """A file's place in the CL's patch set, which the patch set's address goes before (prFilesUrl), a
        slash between them, and a line may follow."""
        return {'prAnchor': urllib.parse.quote(self.named(relative))}

    def comment_threads(self):
        """The CL's comments by their threads, as base/gerrit.py's threads() puts them together."""
        return self.api.threads(self.data().get('comments') or [])

    def told_threads(self):
        """The description's file as the review names it, COMMIT_MSG."""
        return [{'id': f"gr-{thread['comments'][0]['id']}", 'path': (thread['comments'][0].get('path') or '').lstrip('/'),
                 'isResolved': not thread['unresolved'], 'comments': [(c.get('text'), c.get('time')) for c in thread['comments']]}
                for thread in self.comment_threads()]

    def review_states(self):
        """A pushed draft's state by its id on Gerrit: sent, once it is one of the CL's comments there,
        when it is a thread of Gerrit's and no draft here."""
        return {c.get('id'): 'SENT' for c in self.data().get('comments') or []}

    def threads(self):
        """Each said to be resolved or not in its note too, and on the lines of the review's text
        that read as the lines it was made on did in its patch set (base/gerrit.py's found()), the patch
        set's text in the head's, its base's in the base's; where no lines read so now, on the line it
        was at, said to be outdated, with the lines as they were, and to be placed (isPlaced): the page leaves
        it there, not at another line that reads as its quote. One on a patch set as a whole, and one
        on a file the review has not, is on the description's file, whole, its note saying what it is on.
        Each comment its author's, the oldest first, with its address there."""
        gerrit, record = self.api, self.source.review.record
        cache = self.source.forge_cache()
        data, places = cache.get('data') or {}, cache.get('places') or {}
        latest = (data.get('change') or {}).get('patchSet')
        texts = {}

        def lines_of(place):
            if place not in texts:
                read = redpen.read_bytes(place)
                texts[place] = None if read is None else read.decode('utf-8', 'replace').split('\n')
            return texts[place]
        message = str(pathlib.Path(self.of['repo']) / self.message_file)
        # The file a file the review has not was renamed to, asked once a listing.
        renamed_to = functools.cache(self.renamed_to)
        out = []
        for thread in self.comment_threads():
            root = thread['comments'][0]
            notes = ['unresolved' if thread['unresolved'] else 'resolved']
            if root.get('patchSet') and root['patchSet'] != latest:
                notes.append(f"patch set {root['patchSet']}")
            path = message if root['path'] in (gerrit.MESSAGE, gerrit.PATCH_SET) else str(pathlib.Path(self.of['repo']) / root['path'])
            k = redpen.key(path)
            place = places.get(root['id']) or {}
            if root['path'] == gerrit.PATCH_SET:
                notes.append('on the patch set')
                place = {}
            elif not (record / 'head' / k).exists() and (moved := renamed_to(root['path'])):
                # A file the work tree renamed: on the file as it is named now, its note naming the one it was made on.
                # The view since a patch set has the old one too, taken away, as the patch set had it.
                notes.append(f"made on {root['path']}")
                path = str(pathlib.Path(self.of['repo']) / moved)
                k = redpen.key(path)
            elif not (record / 'files' / f'{k}.json').exists():
                # A file the review has not: one the patch set of that time changed and the head does not.
                notes.append(f"on {root['path']}" + (f":{root['start']}" if root.get('start') else '') + ', not in this review')
                path, place = message, {}
                k = redpen.key(path)
            head, orig = lines_of(record / 'head' / k), lines_of(record / 'review/orig' / k)
            text = orig if root['side'] == 'PARENT' and place else head
            # The view since a patch set has that patch set's text as its older one: a thread on the base's
            # lines is found in the base's, as git has it.
            relative = os.path.relpath(path, self.of['repo'])
            based = self.source.base_text(k, relative) if text is orig and place and self.of.get('since') and path != message else None
            if based is not None:
                text = based.decode('utf-8', 'replace').split('\n')
            at = gerrit.found(place, text) if place and text is not None else None
            where = {'side': 'disk', 'start': 1, 'end': max(1, len(head or [])), 'quote': '', 'isFile': True}
            if at:
                start, end, is_there = at
                where = {'side': 'disk', 'start': start, 'end': end, 'quote': place['quote']}
                if text is not head and orig is not head:
                    # On the base's lines: on the head's where they read the same there, else as on removed lines.
                    older = based if based is not None else redpen.read_bytes(record / 'review/orig' / k)
                    where.update(on_newer(older, redpen.read_bytes(record / 'head' / k), start, end))
                if based is not None and where['side'] == 'orig':
                    where = self.source.on_older(relative, where)
                    if where.get('isGone'):
                        # Lines the head took away, which the patch set's text has not: on the file, outdated.
                        where = {'side': 'disk', 'start': 1, 'end': max(1, len(head or [])), 'quote': place['quote'], 'isFile': True}
                        is_there = False
                shown = head if where['side'] == 'disk' else orig
                # An outdated one with the lines that stood over and under it, which tell the page what is between them now.
                where.update(copy_of(shown, place['quote'], where['start'], where['end']) if is_there else
                             {'isOutdated': True, 'isPlaced': True, **{name: place[name] for name in ('before', 'after') if name in place}})
            last = thread['comments'][-1]
            out.append(self.shown_thread(
                root['id'], {'key': k, 'path': path, **where},
                # An AI reviewer's comment says so in its author's name, for the agent, and by isAi, for the page.
                [{'id': c['id'], 'author': c['author'] + (' (AI)' if c.get('isAi') else ''), 'time': c['time'], 'text': c['text'],
                  'url': gerrit.comment_url(*self.at(), c['id']), **({'isAi': True} if c.get('isAi') else {})} for c in thread['comments']],
                url=gerrit.comment_url(*self.at(), last['id']), canSettle=True, isResolved=not thread['unresolved'], note=' · '.join(notes)))
        return out

    def renamed_to(self, old):
        """Of a work tree's review, the file the work tree renamed old to, by its path in the repository: old
        a file of the CL's commit that the work tree has not, the new one a file of the review the commit has
        not, of old's kind, whose text is most like old's there, as git finds a rename (half alike at least).
        None where there is none, and in the CL's own review, whose files are its commit's."""
        if not self.of.get('tree'):
            return None
        top, head = pathlib.Path(self.of['repo']), self.of['head']
        if (top / old).exists():
            return None
        record = self.source.review.record
        named = {}
        for listed in (record / 'files').glob('*.json'):
            path = (redpen.read_json(listed, {}) or {}).get('path') or ''
            relative = os.path.relpath(path, top) if path else '..'
            if not relative.startswith('..') and relative != self.message_file and pathlib.PurePath(relative).suffix == pathlib.PurePath(old).suffix:
                named[relative] = listed.stem
        if not named:
            return None
        # Every listing asks, under the records' lock: found again only once one of the texts it is found by
        # changed (a commit's never do).
        slot = (str(record), head, old)
        mark = {relative: redpen.signature(record / 'head' / k) for relative, k in named.items()}
        kept = renames_found.get(slot)
        if not kept or kept[0] != mark:
            kept = renames_found[slot] = (mark, self.likest(old, named))
        return kept[1]

    def likest(self, old, named):
        """The file renamed_to() finds for old, a file of the CL's commit, among named, {path: key}."""
        top, head, record = pathlib.Path(self.of['repo']), self.of['head'], self.source.review.record
        was = redpen.git(top, 'show', f'{head}:{old}')
        if was is None:
            return None
        committed = redpen.git(top, 'ls-tree', '-z', '--name-only', head, '--', *named) or b''
        committed = {os.fsdecode(name) for name in committed.split(b'\0') if name}
        was_lines = was.decode('utf-8', 'replace').splitlines()
        best, best_ratio = None, 0.5
        for relative, k in sorted(named.items()):
            text = relative not in committed and redpen.read_bytes(record / 'head' / k)
            if not text:
                continue
            likeness = difflib.SequenceMatcher(None, was_lines, text.decode('utf-8', 'replace').splitlines(), autojunk=False)
            if likeness.quick_ratio() >= best_ratio and likeness.ratio() >= best_ratio:
                best, best_ratio = relative, likeness.ratio()
        return best


# The forges a review's change may be on, each by what names it in the review's info (its told_by).
forges = (GitHub, Gerrit)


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
    links (forgeUrl() in page/page.js)."""
    if any(count and first <= end and start <= first + count - 1 for first, count, _, _ in hunks):
        return None
    moved = sum(added - count for first, count, _, added in hunks if (first + count - 1 if count else first) < start)
    return start + moved, end + moved


def taken_away(hunks, start, end):
    """Of the base's lines start..end, some of which the diff's hunks take away (on_head() has none for
    them): the first run of them taken away, one hunk's, (start, end). GitHub finds a range of the base's
    lines by its first line, which it knows only if the diff takes it away, and selects up to its last
    only if it takes that one away too; a range that went on to a later hunk's lines would select all
    between the two, the head's lines put in there too. The page does the same (forgeUrl() in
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


@functools.lru_cache(maxsize=64)
def text_at(top, commit, name, head):
    """A file's bytes at a commit a comment was made on, as redpen.checked_out() has them; None where the clone has
    no such commit or file, which is kept too, as every listing asks: till the review's head, head, is
    another, whose fetch may bring the commit."""
    return redpen.checked_out(top, commit, name)


@functools.lru_cache(maxsize=256)
def deleted_under(then, now, start, end):
    """The line of the text now under which lines start..end of a text then were deleted, nothing put in their
    place: the nearest over them that is not blank, 0 over the first; None where they were not. Both texts as
    bytes. Where a deletion begins is the diff's choice among equal lines (of two notes one after the other, the
    first one's "<p>" or the second's), so the lines may be in it as it stands or moved along those: then it is
    taken to begin where an element or a block does, at the line indented the least that closes none, and of
    those at the first, not within what follows."""
    a, b = (text.decode('utf-8', 'replace').split('\n') for text in (then, now))
    changes = redpen.changes_between(a, b)
    for at, (_, a0, a1, b0, b1) in enumerate(changes):
        if b0 != b1:
            continue
        floor = changes[at - 1][2] if at else 0
        ceiling = changes[at + 1][1] if at + 1 < len(changes) else len(a)
        up = down = 0
        while a0 - up > floor and a[a0 - up - 1] == a[a1 - up - 1]:
            up += 1
        while a1 + down < ceiling and a[a0 + down] == a[a1 + down]:
            down += 1

        def begins(shift):
            line = next((line for line in a[a0 + shift:a1 + shift] if line.strip()), '')
            return line.lstrip().startswith(('</', '}', ')', ']')), len(line) - len(line.lstrip()), shift
        shifts = [shift for shift in range(-up, down + 1) if a0 + shift < start and end <= a1 + shift]
        if shifts:
            over = b0 + min(shifts, key=begins)
            while over and not b[over - 1].strip():
                over -= 1
            return over
    return None


# What the view since an older version of a change adds to the name of the whole one's record (since_review()).
since_suffix = '-since'
# One such view is made at a time: its page and the whole change's, and a choice in either, may each ask for it.
making_lock = threading.Lock()
# How many versions of a change the page's menu lists.
versions_listed = 20
# Who the user is by each clone's git configuration (user_of()).
users = {}
# The reviews being read anew now, when each was last, and how many seconds apart (read_behind()).
rereading = set()
reread_at = {}
# Of each work tree's CL review, why its last reread() found the work tree not the CL's (elsewhere()).
elsewhere_said = {}
# What each review was last refused, as its read_behind() logged it.
refused = {}
reread_gap = 30
# The file each file a CL's work tree has no more was renamed to, by (record, head, name), with the texts it was found by (Gerrit.renamed_to()).
renames_found = {}
# The reviews whose PR's comments are being asked of GitHub now, and the lock that set is read and written under.
fetching = set()
fetching_lock = threading.Lock()
# A fetch into a clone, for a review catching up with its PR, has this many seconds; one runs at a time.
fetch_seconds = 60
fetched_lock = threading.Lock()
