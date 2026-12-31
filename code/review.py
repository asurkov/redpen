#!/usr/bin/env python3
"""Review a Claude Code session's edits on a page: each file whole, its changes inline, with Accept and
Reject per change and per file. Or a git work tree's changes against a commit, whoever made them.

Usage: review.py [--session ID] [--port N]   start the server unless it runs; print the page's URL
       review.py --git [REPO] [--base REV]   make or refresh the git review of REPO's work tree (the
                                             current folder's) against REV (the branch's upstream,
                                             else HEAD); print its page's URL
       review.py --current [PATH...]         print the URL of the review that shows the session's work now:
                                             the git review it made last if that holds every PATH (with
                                             none, if made after the session's last edit), else its own;
                                             before it, a line of JSON, {review, isOwn, title}
       review.py --round [COMMIT]            print the URL of the page of the round COMMIT closed in the
                                             session's review, what it took of the session's changes,
                                             to read; with no COMMIT, list the closed rounds
       review.py --wait [--session ID]       print the comments nobody took that the pages of the
                                             session and of its git reviews sent, or else wait for
                                             the next ones; Claude keeps it running in the background
       review.py --answer ID                 put Claude's answer, read from stdin, under the comment
                                             on its page
       review.py --generated PATH...         print those of the files their projects generate
       review.py --outline [REVIEW]          keep the overview of the changes, JSON read from stdin,
                                             for the page of REVIEW (the session's); say the changes
                                             it leaves out; a PR review's, also the review's text
                                             ({"body"})
       review.py --draft REVIEW              keep the comments on stdin, JSON, as drafts for GitHub
                                             or Gerrit on the page of a PR's or a CL's review, the
                                             agent's for the user to post
       review.py --threads REVIEW            print the threads a PR's or a CL's review has on its
                                             forge, each with its id, its place and what was said
       review.py --prompt-hook               UserPromptSubmit hook: hands the session's comments to
                                             the model, those no waiting command took
       review.py --count-comments            print how many comments of the session's and its git
                                             reviews' pages wait for the hook: the Claude Code mod's
                                             prompt sends them on

The server is redpen's (../base/server.py): it has the pages under /code/, lists the sessions in its
index, and runs this file as it is on disk at each request.

The page reads the record recorder.py keeps in ~/.redpen/code/<session>/: files/<key>.json
names a file the session edited, and base/<key> is its baseline, the text its pending changes are
measured from. Beside them, in the record's review/ folder, the page keeps:

  orig/<key>        the file's text before the session's first edit, apart from the baseline, which
                    moves; orig/<key>.none for a file the session created
  journal.json      what was accepted, rejected, unaccepted and edited here, oldest first, each naming the
                    text it replaced and the text it wrote, so it can be undone and redone
  told-edits.json   which of the user's own edits on the page the session was told of, by their ids in the
                    journal, each as it was then: undone or not
  blobs/<sha256>    those texts
  comments.json     the comments made while Claude's command did not wait: not sent yet
  sent.jsonl        the batches of comments sent, one per line: by the page as each is made, while
                    the command Claude keeps waiting (--wait) runs; by that command as it starts;
                    or else by the hook, with the session's next message
  unwatched-comment the time of the last comment made while no command waited, for one of this
                    session's pages or a git review's it made: the Claude Code mod's mark to send
                    the comments on with a prompt of its own
  mod-watcher       'idle' or 'busy', rewritten every 1.5 s by the session's Claude Code mod while
                    it runs: whether a comment made now reaches the session at once or as its
                    turn ends
  reached-by        the session the review's comments reach instead of the one that made it: the
                    last that opened it from its row (review.py --current), as a CL's work tree review
                    another session made shows its threads beside this one's edits
  handed.jsonl      which of them Claude was handed, and how (see ../base/channel.py)
  answers.jsonl     Claude's answers, each naming the comment it is under, and the threads the user
                    resolved, one per line
  outline.json      the overview Claude wrote when asked (an ask among the comments, {describe}):
                    items by purpose, each with the blocks of lines it is made of, each block with
                    those lines as they were, to find them again; and the record's edited as it was
                    when asked, so an overview the session's edits since made old is not shown
  asked-edited      the record's edited when a fork was asked for an overview, till it answers
  heads.json        the HEAD of each work tree of the record's files, as last seen: a commit since
                    closes a round, what it committed of the session's changes leaving the review
  settled           there once the files committed as they are before HEAD was kept were taken so
  rounded           there once the files committed as they read before a commit closed a round were
                    taken out of the review so, each into its commit's round; it says which look that was
                    (the session kind's rounded_as), and an older look's is done anew
  rounds/<id>/      what went with a closed round beside its journal entries: outline.json, the
                    overview as it read then, cut to the round's files
  split             there once that one round was made the rounds its commits would have closed (the
                    session kind's split_rounds()); journal-before-split.json, the journal as it was
  outline-cut       there once the overview was cut to the blocks that still have a change of the
                    review in them (the session kind's cut_outline(), as each commit cuts it since);
                    outline-before-cut.json, the overview as it was, if it was cut

A session's review is of a round: the session's changes no commit took yet. A commit closes it (the
session kind's checkpoint()): each file it touched gets the committed text as its baseline and as its
orig, so a file committed as it reads has no change left and shows no more, and one committed in part
keeps what the commit left. The round is the commit's entry in the journal, which holds the texts
before, and Undo opens it again.

So a file has three texts: orig, base and disk (the file itself). Pending changes are base → disk:
Accept moves one into base, Reject writes base's lines back into the file. Accepted changes are
orig → base: Unaccept puts orig's lines back into base, which makes the change pending again.

A change is named by line ranges of the two texts it lies between, counted the way the page's editor
counts lines: a text split at every "\\n", so a text that ends in a newline has an empty last line.

A review is of a kind, each a plugin, plugins/<kind>.py: a session's (plugins/session.py), the record
above, a closed round of it (plugins/round.py), read only, and a git review (plugins/git.py), a record of
the same shape that no hook keeps, of a git work tree's every change against a commit. A kind says what the record is of and decides what differs
between kinds: whose the changes are, who comments reach, what a scope means, what follows a commit,
where the newer text is (see the Source in each, and load_kinds()).
"""
import argparse, base64, datetime, difflib, functools, hashlib, html, importlib.util, json, mimetypes, os, pathlib, re
import subprocess, sys, tempfile, textwrap, threading, time, urllib.error, urllib.parse, urllib.request

home = pathlib.Path.home()
store = home / '.redpen/code'
history = home / '.claude/file-history'
here = pathlib.Path(__file__).resolve().parent
# The colours of every page of redpen, light and dark, the review page's among them.
shared_tokens = here.parent / 'base/tokens.css'
# The agents' own folders, Claude Code's, Codex's and OpenCode's: their settings, skills, sessions and memory.
agent_homes = (f'{home}/.claude/', f"{(os.environ.get('CODEX_HOME') or f'{home}/.codex').rstrip('/')}/",
               f'{home}/.config/opencode/')
# The Claude app's folder, with the notes its sessions leave each other.
app_home = f'{home}/Library/Application Support/Claude/'
# Files under these are the agents' own and temporary ones, not the work's: the page lists them apart.
other_roots = (*agent_homes, '/tmp/', '/private/tmp/', '/var/folders/', '/private/var/folders/', app_home)
# A text past this is not sent to the page.
shown_bytes = 16 << 20
# A comment's quote is kept whole up to this, a quarter of what the page may post: the agent is told the lines
# it quotes, and a draft pushes them.
quoted_at_most = 1 << 18
# How much of the line over a comment's own, and of the one under them, is kept with it, to find them again by
# (keptOfLine in page/places.js).
kept_of_line = 400
# The files the page also shows rendered, their changes marked block by block: Markdown, and the
# .html files of a ReSpec spec (spec_index()), which the page renders in a frame (rendered_spec()).
rendered_endings = ('.md',)
# The files an index.html that holds a respecConfig includes, in its order (included_files()), or None
# for one that holds none, by the file and its signature: every listing asks.
spec_indexes = {}
# The renders of specs a review keeps (see keep_renders()): the newest so many, a few views' and actions'.
kept_renders = 16
# The most lines of a diff the model is told of the user's own edit of a file (edits_said()).
told_edit_lines = 80
# What takes a file away: to the Trash, where it can be got back from.
trash_command = ['/usr/bin/trash']
# How a symbolic link is kept as a text, before where it points: no text the page reads starts with
# it, so one that does is a link to make, not bytes to write. recorder.py keeps links the same way.
link_mark = b'\0symlink\0'
# The modes git keeps a link, an executable file and a submodule in.
link_mode = b'120000'
executable_mode = b'100755'
submodule_mode = b'160000'
# A git review of more changed files than this is refused: the base is not the one meant.
scanned_files = 5000
# The most files of one folder the page's full tree lists.
listed_files = 2000
# Whether git ignores a path, by repository: {path: (whether, until when it holds)}; said again after
# this many seconds, so an edited .gitignore shows, or after ten times as long as git took to say it: in
# Chromium's tree, while it builds, git takes a minute to say it of a thousand paths.
ignore_verdicts = {}
ignore_seconds = 60
held_times = 10
# The commit each work tree's HEAD is at, by its top, with what HEAD and its ref were on disk then (head_commit()).
heads_known = {}
# What kept_checked_out() read of commits, by (top, commit, name).
texts_checked_out = {}
# Files a project generates, which the page folds away: those its .gitattributes marks
# linguist-generated, as GitHub reads it; where it says nothing, these lockfiles, and a file whose
# first lines carry a generator's banner: Meta's @generated (Cargo.lock's too); "generated" with "do
# not edit" (Go's "Code generated … DO NOT EDIT.", protoc's, Thrift's, GraphQL codegen's, Prisma's);
# or "this file is autogenerated" (pip-compile's). A "DO NOT EDIT" alone, or a "generated" alone, is
# no banner.
generated_names = {'package-lock.json', 'npm-shrinkwrap.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lockb',
                   'Cargo.lock', 'poetry.lock', 'Pipfile.lock', 'uv.lock', 'Gemfile.lock', 'composer.lock',
                   'go.sum', 'flake.lock'}
generated_banners = [
    re.compile(r'@generated\b'),
    re.compile(r'\b(?:this|the) file (?:is|was|has been) (?:auto-?generated|automatically generated|generated)\b', re.I),
]
generated_word = re.compile(r'\b(?:auto-?generated|automatically generated|generated)\b', re.I)
do_not_edit = re.compile(r'\bdo not (?:edit|modify)\b', re.I)
generated_head_lines = 5
# What a project's .gitattributes says of a path being generated, by repository: {path: (True, False
# or None for nothing, until when it holds)}, asked again as ignore_verdicts are.
generated_verdicts = {}
# Whether a file's first lines say it is generated, by its path: (its signature then, whether).
generated_heads = {}
# A git review nothing was done in for this many seconds is not one the model is told to wait on.
active_seconds = 12 * 3600
# The git reviews whose files are being found now, and the lock that set is read and written under.
scans = set()
scans_lock = threading.Lock()

# What each action reads and writes: the two texts the change lies between, the one written, and
# whether the left text's lines go into the right one (else the right one's into the left).
actions = {
    'accept': ('base', 'disk', 'base', False),
    'reject': ('base', 'disk', 'disk', True),
    'unaccept': ('orig', 'base', 'base', True),
}

# The text a comment's lines are counted in, as the model is told; the file as it is goes unsaid.
sides = {
    'orig': ' (of the file as it was before your edits)',
    'base': ' (of the accepted text, not the file as it is)',
    'disk': '',
}

types = {
    '.css': 'text/css; charset=utf-8',
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json',
    '.svg': 'image/svg+xml',
    '.ttf': 'font/ttf',
}


class Refusal(Exception):
    """A request the server does not carry out: the HTTP status and what to tell the page."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')


def key(path):
    """A file's name in a record, as recorder.py makes it."""
    return hashlib.sha256(path.encode()).hexdigest()[:16]


def sha(data):
    return '-' if data is None else hashlib.sha256(data).hexdigest()


def signature(place):
    """Changes whenever the file at place does; '-' while there is none: its modification time, its
    change time, which every write moves and no tool can set back as one can the other, and its size,
    last."""
    try:
        stat = place.stat()
    except OSError:
        return '-'
    return f'{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}' if place.is_file() else '-'


def read_bytes(place):
    try:
        return place.read_bytes()
    except OSError:
        return None


def is_executable(place):
    """Whether the file at place is executable, by its owner's bit, the one git keeps; None with no
    file there."""
    try:
        return bool(os.stat(place).st_mode & 0o100)
    except OSError:
        return None


def set_executable(place, is_on):
    """Makes the file at place executable, for whoever can read it, or not executable for anyone."""
    mode = os.stat(place).st_mode
    os.chmod(place, mode | (mode & 0o444) >> 2 if is_on else mode & ~0o111)


def read_link_place(place):
    """What is at a link's place: the link itself, as a link's text; else the file there, or None."""
    try:
        return link_mark + os.fsencode(os.readlink(place)) if os.path.islink(place) else read_bytes(pathlib.Path(place))
    except OSError:
        return None


def write_link_place(place, data):
    """Puts at a link's place the link or the file the text is, in place of what is there; with no
    text, takes away what is there: a link, as a link is no more than its text, a file to the Trash."""
    is_link = data is not None and data.startswith(link_mark)
    if os.path.islink(place):
        os.unlink(place)
    elif os.path.lexists(place) and (data is None or is_link):
        ran = subprocess.run([*trash_command, str(place)], capture_output=True, text=True)
        if ran.returncode:
            raise Refusal(500, f'Could not move the file to the Trash: {ran.stderr.strip()}')
    if data is None:
        return
    pathlib.Path(place).parent.mkdir(parents=True, exist_ok=True)
    if is_link:
        os.symlink(os.fsdecode(data[len(link_mark):]), place)
    else:
        with open(place, 'wb') as f:
            f.write(data)


def link_signature(place):
    """Changes whenever what is at a link's place does; '-' while there is nothing."""
    try:
        return f'link:{os.readlink(place)}' if os.path.islink(place) else signature(pathlib.Path(place))
    except OSError:
        return '-'


def link_counts(a, b):
    """How a link's text, or the file in its place, differs from another: whole, a line for a link."""
    if a == b:
        return None
    lines = lambda data: 0 if not data else 1 if data.startswith(link_mark) else data.count(b'\n') + (not data.endswith(b'\n'))
    return {'added': lines(b), 'removed': lines(a)}


def read_json(place, default=None):
    try:
        return json.loads(place.read_text())
    except (OSError, ValueError):
        return default


def write_atomic(target, data):
    """Readers see the old file or the new one, never a part of it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix='.tmp-')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    os.replace(tmp, target)


def shown(data):
    """The text the page shows for a file's bytes; None when it is not text the page can show."""
    if data is None:
        return ''
    if data.startswith(link_mark):
        return f'symbolic link → {os.fsdecode(data[len(link_mark):])}'
    if len(data) > shown_bytes:
        return None
    try:
        return data.decode()
    except UnicodeDecodeError:
        return None


def image_type(data):
    """The media type of the image the bytes are, by how they start; None for any other kind."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data[4:12] in (b'ftypavif', b'ftypavis'):
        return 'image/avif'
    if data[:2] == b'BM' and len(data) > 26:
        return 'image/bmp'
    if data[:4] == b'\x00\x00\x01\x00':
        return 'image/x-icon'
    return None


counts = {}
likenesses = {}
# The hash of a file as it is, by its place and signature: remembered until the file changes.
disk_hashes = {}
# A Markdown doc's title (doc_title()) and how many files a review shows (files_shown()), kept the same way.
titles = {}
shown_counts = {}
# As much of a doc as its title is looked for in.
titled_bytes = 64 << 10
# A review with nothing beside its own files in the doc page's list (Review.related()).
nothing_related = {'session': None, 'sessionTitle': None, 'docs': [], 'reviews': [], 'older': 0}
# The reviews a session made that the doc page's list names, the newest; the older ones are counted.
related_reviews = 5
# How many answers each of those keeps before it starts anew: enough for reviews of thousands of
# files, three texts each, as one listing asks of them all.
cached_answers = 200_000
# A text past this is counted by git, whose diff is quicker on it than Python's.
counted_bytes = 256 << 10
# The moves found, by the files gone and made as they were; and the most pairs of them compared
# to find moves, a refactor of thousands of files say: past it, those of one extension, else none.
moves_found = {}
moved_pairs = 100_000
# The most an overview holds: items, blocks in all, and changes it leaves out that the page lists.
outline_items = 40
outline_blocks = 400
uncovered_shown = 300
# An ask for an overview Claude took this long ago with none written was dropped (its turn cut short by
# Esc or an error): it waits no more, so it can be asked again.
taken_minutes = 20
# The subjects of a repository's last commits a commit message is drafted after, for their style.
style_subjects = 10
# Why a file is left out of a commit: some of it is pending; or someone or something else changed it too
# (isEditedElsewhere), so it holds changes that are not the session's.
still_to_review = 'still to review'
edited_elsewhere = 'edited elsewhere'
# How long the page's ask for a commit message waits for the draft: past it, or once the mod's fork brought
# none, the page says that none came, as a mod that never answers (an old one, one stopped) would leave it
# waiting each time Commit opens.
commit_draft_seconds = 180
# How a commit message is drafted, after "the commit message of each work tree".
commit_style = ('in the style of its recent subjects: a subject line alone, unless a later reader needs more than it '
                'can say, then a blank line and a short body; no attribution line (no Co-Authored-By). Say what the '
                'change does.')
# How long a push from the page may take.
push_seconds = 60
# The page's commits take turns: git stages and commits one's files before the next one's.
commit_turn = threading.Lock()
# The most of the changes, in characters, the question for an overview shows a model with no tools, and
# of each line of them.
# How an overview reads: a summary with links into the code, not a walk through it.
overview_shape = ('Keep it high-level: three to six items in all (one for a small change), the most important first, '
                  'each a title and one sentence; small changes go together in a last item, "Smaller changes". Each '
                  'item links to its code with few blocks: a whole file (no start and end) where the item is that '
                  "file's change, else the lines where it is. A note only where the block's place does not say what "
                  'it is, in a few words.')
shown_change_chars = 200_000
shown_line_chars = 400
# How alike a file gone from its place and a new file must be to be one file moved, as git's rename
# threshold has it.
moved_likeness = 0.5


def likeness(a, a_signature, b, b_signature):
    """How alike the texts at a and b are, from 0 to 1. Remembered until either file changes."""
    slot = (str(a), a_signature, str(b), b_signature)
    if slot not in likenesses:
        if len(likenesses) > cached_answers:
            likenesses.clear()
        likenesses[slot] = alike(read_bytes(a), read_bytes(b))
    return likenesses[slot]


def alike(a, b):
    """The share of two texts' lines they have in common; 0 for an empty text, or two of sizes too far
    apart, or too long to compare but the same."""
    if not a or not b or not a.strip() or not b.strip() or min(len(a), len(b)) < moved_likeness * max(len(a), len(b)):
        return 0
    if a == b:
        return 1
    lefts, rights = a.splitlines(), b.splitlines()
    if max(len(lefts), len(rights)) > 20000:
        return 0
    matcher = difflib.SequenceMatcher(None, lefts, rights, autojunk=False)
    return matcher.ratio() if matcher.quick_ratio() >= moved_likeness else 0


def counted(left, right):
    """How the text right differs from left, as git's numstat says it: None for the same; else lines
    added and removed, a line's ending part of it; binary for a text with a NUL in its first 8000
    bytes, as git tells one."""
    if left == right:
        return None
    if any(text and b'\0' in text[:8000] for text in (left, right)):
        return {'isBinary': True}
    lefts, rights = (left or b'').splitlines(keepends=True), (right or b'').splitlines(keepends=True)
    # The lines both start and end with are not looked at again.
    head = 0
    while head < min(len(lefts), len(rights)) and lefts[head] == rights[head]:
        head += 1
    tail = 0
    while tail < min(len(lefts), len(rights)) - head and lefts[-1 - tail] == rights[-1 - tail]:
        tail += 1
    lefts, rights = lefts[head:len(lefts) - tail], rights[head:len(rights) - tail]
    added = removed = 0
    if lefts and rights:
        for kind, i1, i2, j1, j2 in difflib.SequenceMatcher(None, lefts, rights, autojunk=False).get_opcodes():
            if kind != 'equal':
                removed += i2 - i1
                added += j2 - j1
    else:
        added, removed = len(rights), len(lefts)
    return {'added': added, 'removed': removed}


def hashed(place, place_signature):
    """The hash of the file at place. Remembered until the file changes."""
    slot = (str(place), place_signature, False)
    if slot not in disk_hashes:
        if len(disk_hashes) > cached_answers:
            disk_hashes.clear()
        disk_hashes[slot] = sha(read_bytes(place))
    return disk_hashes[slot]


def compared(a, a_signature, b, b_signature):
    """How the file at b differs from the one at a: None when it does not, else its added and removed
    line counts. Remembered until either file changes."""
    slot = (str(a), a_signature, str(b), b_signature)
    if slot not in counts:
        if len(counts) > cached_answers:
            counts.clear()
        counts[slot] = count(None if a_signature == '-' else a, None if b_signature == '-' else b)
    return counts[slot]


def count(a, b):
    # The bytes themselves: filecmp would answer from its own memory of a file's size and mtime, which
    # a tool can put back over a change.
    texts = [None if place is None else read_bytes(place) for place in (a, b)]
    if texts[0] == texts[1]:
        return None
    # An ordinary text is counted here, as git would; a git process for each file would take seconds
    # over a review of thousands.
    if all(text is None or len(text) <= counted_bytes for text in texts):
        return counted(*texts)
    ran = subprocess.run(['git', 'diff', '--no-index', '--numstat', '--no-ext-diff', '--',
                          a or '/dev/null', b or '/dev/null'], capture_output=True, text=True, cwd='/')
    found = re.match(r'(\d+|-)\t(\d+|-)\t', ran.stdout)
    # No line differs, yet the files do: an empty file against none.
    if not found:
        return {'added': 0, 'removed': 0}
    if found.group(1) == '-':
        return {'isBinary': True}
    return {'added': int(found.group(1)), 'removed': int(found.group(2))}


def shown_entry(entry, members):
    """A journal entry as the page shows it: of an action on a folder's files, at the folder, saying
    how many; of one on a moved file, at its new place, saying the old one; of an overview item's
    Accept, by the item's title, saying how many files."""
    if entry.get('item') or entry.get('generated') or entry.get('commit') or entry.get('all'):
        return {**entry, 'change': None}
    if entry.get('folder'):
        return {**entry, 'path': entry['folder'], 'change': None}
    # The user's edit of an accepted file, two entries of one file (Review.edit()).
    if len(members) < 2 or entry['action'] == 'edit':
        return entry
    return {**entry, 'path': members[-1]['path'], 'movedFrom': members[0]['path']}


def spliced(left, right, change, is_left_taken):
    """The right text with the change's lines replaced by the left text's, or the other way round.
    A list of changes, the parts of them the user selected, is taken as one."""
    try:
        lefts, rights = (left or b'').decode().split('\n'), (right or b'').decode().split('\n')
    except UnicodeDecodeError:
        raise Refusal(422, 'The file is not text.')
    try:
        parts = change if isinstance(change, list) else [change]
        spans = sorted([int(part[name]) for name in ('leftStart', 'leftEnd', 'rightStart', 'rightEnd')]
                       for part in parts)
    except (KeyError, TypeError, ValueError):
        raise Refusal(400, 'The change names no line ranges.')
    if not spans:
        raise Refusal(400, 'The change names no line ranges.')
    left_floor = right_floor = 0
    for left_start, left_end, right_start, right_end in spans:
        if not (left_floor <= left_start <= left_end <= len(lefts)
                and right_floor <= right_start <= right_end <= len(rights)):
            raise Refusal(409, 'The change lies outside the file.')
        left_floor, right_floor = left_end, right_end
    # From the last one up: the lines of those above stay where they were.
    for left_start, left_end, right_start, right_end in reversed(spans):
        if is_left_taken:
            rights[right_start:right_end] = lefts[left_start:left_end]
        else:
            lefts[left_start:left_end] = rights[right_start:right_end]
    return '\n'.join(rights if is_left_taken else lefts).encode()


def changes_between(a, b):
    """The changes from lines a to lines b, as difflib's opcodes, the equal stretches left out:
    (tag, a_start, a_end, b_start, b_end), each span counted from 0, its end left out."""
    return [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != 'equal']


def shown_line(line):
    """A line of the changes as the question for an overview shows it: cut past shown_line_chars."""
    return line if len(line) <= shown_line_chars else line[:shown_line_chars] + '…'


def touches(span, start, end):
    """Whether lines start..end of a text (from 1, both in) touch a change's span [a, b) of it: overlap
    it or, where the change only took lines away (an empty span), stand right beside it."""
    a, b = span
    return a < end and start - 1 < b if a < b else start - 1 <= a <= end


def located(lines, block):
    """Where an overview block's lines are in the text now, (start, end) from 1: its own place while
    they are still there, else the nearest place they are; None when they are nowhere."""
    quote = block['quote'].split('\n')
    start, end = block['start'], block['end']
    if lines[start - 1:end] == quote:
        return start, end
    found = [at + 1 for at in range(len(lines) - len(quote) + 1)
             if lines[at] == quote[0] and lines[at:at + len(quote)] == quote]
    nearest = min(found, key=lambda at: abs(at - start), default=None)
    return None if nearest is None else (nearest, nearest + len(quote) - 1)


def standing_place(comment, lines):
    """Where a comment's lines stand in its text as it reads now (lines): (start, end, is_gone, is_untold), at
    the copy of its quote it was made on; where they were rewritten, between the lines that stood over and
    under them; or, where they were deleted, on the line they stood under. The page finds the same for the
    file it shows (standingPlace() in page/places.js, whose rules these are, and which says why): the two
    change together. is_untold says that its quote reads nowhere and nothing tells where its lines are: they
    are its own numbers then, which other text may have now."""
    start, end = comment['start'], comment['end']
    over = line_deleted_under(comment, lines)
    if over is not None:
        return max(1, over), max(1, over), True, False
    quoted = next((line.strip() for line in (comment.get('quote') or '').split('\n') if line.strip()), None)
    reads = [n for n, line in enumerate(lines, 1) if quoted in line] if quoted else []
    if not reads:
        rewritten = rewritten_place(comment, lines)
        return (*rewritten, False, False) if rewritten else (start, end, False, quoted is not None)
    read = lambda numbers: next((lines[n - 1].strip() for n in numbers if lines[n - 1].strip()), '')
    before, after = comment.get('before'), comment.get('after')
    around = lambda n: ((before is not None and is_kept_line(read(range(n - 1, 0, -1)), before))
                        + (after is not None and is_kept_line(read(range(n + end - start + 1, len(lines) + 1)), after)))
    alike = {n: around(n) for n in reads}
    best = max(alike.values())
    likeliest = [n for n in reads if alike[n] == best]
    nth = comment.get('nth')
    made_on = reads[nth] if nth is not None and nth < len(reads) else None
    line = (likeliest[0] if len(likeliest) == 1 else made_on if made_on in likeliest else start if start in likeliest
            else min(likeliest, key=lambda n: abs(n - start)))
    return line, end + line - start, False, False


def is_kept_line(line, kept):
    """Whether a line, trimmed, is the one a comment keeps as over or under its own, cut at kept_of_line
    (isKeptLine() in page/places.js)."""
    return line == kept or len(kept) >= kept_of_line and line.startswith(kept)


def kept_lines(kept, past, read):
    """The lines of a text, each trimmed (read), that are the one a comment keeps as over or under its own,
    from 1; past, the text's end on that side, where it keeps none (keptLines() in page/places.js)."""
    return [past] if kept == '' else [n for n, line in enumerate(read, 1) if is_kept_line(line, kept)]


def stretch_under(comment, over, read):
    """What stands now from under a line that reads as the one over a comment's lines (over) to the one that
    stood under them: (its first line, its last), less the blank ones at its ends, the first past the last
    where the two meet; None where none does (stretchUnder() in page/places.js)."""
    under = min((n for n in kept_lines(comment['after'], len(read) + 1, read) if n > over),
                key=lambda n: abs(n - (over + comment['end'] - comment['start'] + 2)), default=None)
    if under is None:
        return None
    first, last = over + 1, under - 1
    while first <= last and not read[first - 1]:
        first += 1
    while last >= first and not read[last - 1]:
        last -= 1
    return first, last


def is_findable(comment):
    """Whether a comment keeps the lines that stood over and under its own, which tell what became of them:
    not one on removed lines, in whose place no rewrite of them stands."""
    return (not comment.get('anchorSide') and bool((comment.get('quote') or '').strip())
            and isinstance(comment.get('before'), str) and isinstance(comment.get('after'), str))


def rewritten_place(comment, lines):
    """The lines a comment's own were rewritten as, (start, end), its quote's first line read nowhere; None
    where that cannot be told (rewrittenPlace() in page/places.js)."""
    if not is_findable(comment):
        return None
    read = [line.strip() for line in lines]
    words_of = lambda text: set(re.findall(r'\w+', text))
    quoted, start = words_of(comment['quote']), comment['start']
    overs, found = kept_lines(comment['before'], 0, read), []
    for over in overs:
        first, last = stretch_under(comment, over, read) or (1, 0)
        if not first <= last < first + 3 * (comment['end'] - start + 1) + 10:
            continue
        words = words_of('\n'.join(read[first - 1:last]))
        alike = 2 * len(words & quoted) / max(1, len(words) + len(quoted))
        found.append((-alike, abs(first - start), first, last))
    best = min(found, default=None)
    is_only = len(overs) == len(kept_lines(comment['after'], len(read) + 1, read)) == 1
    return best[2:] if best and (is_only or best[0] <= -0.5) else None


def line_deleted_under(comment, lines):
    """The line a comment's lines were deleted under, nothing put in their place, 0 over the first; None
    where they were not, and where it cannot be told (deletedUnder() in page/places.js)."""
    if not is_findable(comment):
        return None
    read, before, after = [line.strip() for line in lines], comment['before'], comment['after']
    over = min(kept_lines(before, 0, read), key=lambda n: abs(n - (comment['start'] - 1)), default=None)
    first, last = (None if over is None else stretch_under(comment, over, read)) or (0, 0)
    if first <= last:
        return None
    told = ['', *filter(None, read), '']
    is_only = sum(is_kept_line(above, before) and is_kept_line(below, after) for above, below in zip(told, told[1:])) == 1
    return over if is_only and ' '.join(comment['quote'].split()) not in ' '.join(' '.join(read).split()) else None


# What a comment's lines are found by in its text, once that moved.
found_by = ('start', 'end', 'quote', 'nth', 'before', 'after', 'anchorSide')


@functools.lru_cache(maxsize=4096)
def standing_in(place, place_signature, *found):
    """standing_place() of a comment (found, its found_by) in the text kept at place, None where that is no
    text the page shows: read again only once it changed (place_signature), as every open page's look asks."""
    lines = text_lines(place, place_signature)
    return lines and standing_place(dict(zip(found_by, found)), lines)


@functools.lru_cache(maxsize=8)
def text_lines(place, place_signature):
    """The lines of the text at place, None where it is none the page shows: kept while the comments on it
    are found, one after another."""
    text = shown(read_bytes(pathlib.Path(place)))
    return None if text is None else text.split('\n')


def shares_accepts(act):
    """An action of the page that moves what is accepted: where the review's kind has another view of the
    same changes (a PR's or a CL's since an older version of it), what it did is done there too
    (share_accepts() in plugins/revisions.py)."""
    @functools.wraps(act)
    def shared_act(self, *args, **named):
        if not hasattr(self.source, 'share_accepts'):
            return act(self, *args, **named)
        before = self.source.accepts()
        entry = act(self, *args, **named)
        self.source.share_accepts(before, entry, is_flip=act.__name__ == 'flip')
        return entry
    return shared_act


class Review:
    """One session's record, and what the page keeps beside it."""

    def __init__(self, session):
        if not re.fullmatch(r'[\w-]+', session) or not (store / session / 'files').is_dir():
            raise Refusal(404, 'No such session.')
        self.session = session
        self.record = store / session
        # What a git review is of ({repo, base, spec, title, owner, updated}, as its source keeps it); None
        # for another kind's.
        self.git = None
        # What kind of review it is, and what the kind decides (plugins/<kind>.py).
        self.source = next(source for kind in kinds() for source in [kind.opened(self)] if source)
        self.folder = self.record / 'review'
        # The log of the comments sent to Claude, kept by redpen's channel (../base/channel.py).
        self.sent = self.folder / 'sent.jsonl'
        self.twins = None

    # What its kind does, asked of the review itself: a commit of a session's work counted as accepted, a
    # change of someone else's taken in, the scope, the commit message asked with the overview.
    def checkpoint(self):
        return self.source.checkpoint()

    def check_action(self, action):
        """Refuses a Reject where there is nothing to reject into: a review of two revisions'."""
        if action == 'reject' and not self.source.can_reject:
            raise Refusal(400, 'Nothing to reject into: the newer text is a commit. Accept marks a change reviewed.')

    def take_others_changes(self):
        return self.source.take_others_changes()

    def set_scope(self, paths, docs=False):
        return self.source.set_scope(paths, docs)

    def commit_asked(self):
        return self.source.commit_asked()

    def entries(self):
        for entry in sorted((self.record / 'files').glob('*.json')):
            file = read_json(entry)
            if isinstance(file, dict) and isinstance(file.get('path'), str):
                yield entry.stem, file

    def file(self, key):
        if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{16}', key):
            raise Refusal(400, 'No such file.')
        file = read_json(self.record / 'files' / f'{key}.json')
        if not isinstance(file, dict) or not isinstance(file.get('path'), str):
            raise Refusal(404, 'The session did not edit this file.')
        return file

    def places(self, key, file):
        """Where the file's three texts are; a place may hold no file."""
        self.settle(key, file)
        return {
            'orig': self.folder / 'orig' / key,
            'base': self.record / 'base' / key,
            'disk': self.source.disk_place(key, file),
        }

    def settle(self, key, file):
        """Keeps the file's text before the session, once: for a file the session did not create, from
        Claude Code's file history, else the baseline as it is now. A file the session created has none,
        whatever the history holds: of a file a shell command moved there, then edited, its first version
        is the moved text, which would hide the move (moves())."""
        orig = self.folder / 'orig' / key
        none = self.folder / 'orig' / f'{key}.none'
        if orig.exists() or none.exists():
            return
        first = history / self.session / f'{key}@v1'
        base = self.record / 'base' / key
        source = None if file.get('new') else first if first.is_file() else base if base.is_file() else None
        if source:
            write_atomic(orig, source.read_bytes())
        else:
            write_atomic(none, b'')

    def rows(self):
        """Each file of the record: (key, file, the places of its three texts, their signatures)."""
        rows = []
        for key, file in self.entries():
            places = self.places(key, file)
            signatures = {name: signature(place) for name, place in places.items()}
            if file.get('link'):
                signatures['disk'] = link_signature(places['disk'])
            elif signatures['disk'] != '-' and not self.is_there(places['disk']):
                signatures['disk'] = '-'
            rows.append((key, file, places, signatures))
        return rows

    def placed_rows(self):
        """The rows as the review lists them, a moved file at its new place alone: (key, file, the row of the
        file it was moved from or None, the places of its three texts, their signatures)."""
        rows = self.rows()
        moves = self.moves(rows)
        by_key = {row[0]: row for row in rows}
        for key, file, places, signatures in rows:
            if key in moves.values():
                continue
            moved_from = by_key[moves[key]] if key in moves else None
            if moved_from:
                places = self.moved_places(places, moved_from[2])
                signatures = {name: signature(place) for name, place in places.items()}
            yield key, file, moved_from, places, signatures

    def case_twins(self):
        """The record's paths another of its paths differs from by case alone: the two names of a file
        renamed by its case, on a file system that keeps case but ignores it, as macOS's does."""
        if self.twins is None:
            paths = [file['path'] for _, file in self.entries()]
            folded = {}
            for path in paths:
                folded[path.casefold()] = folded.get(path.casefold(), 0) + 1
            self.twins = {path for path in paths if folded[path.casefold()] > 1}
        return self.twins

    def is_there(self, place):
        """Whether a file of the record is at its place: for one of case twins, by its name's very case,
        as the file system finds the other name's file there too."""
        if str(place) not in self.case_twins():
            return True
        folder, name = os.path.split(str(place))
        try:
            return name in os.listdir(folder)
        except OSError:
            return False

    @staticmethod
    def modes(orig_file, base_file, disk):
        """Whether the file is executable as it was, as accepted and as it is: the first two as its
        record keeps them, the last from the file at disk; None where that is not known, or for a
        link."""
        if orig_file.get('link'):
            return {'orig': None, 'base': None, 'disk': None}
        kept = lambda file, name: (file.get('executable') or {}).get(name)
        return {'orig': kept(orig_file, 'orig'), 'base': kept(base_file, 'base'), 'disk': is_executable(disk)}

    def set_mode(self, key, target, is_on):
        """Makes the file executable, or not, as accepted (target 'base') or as it is ('disk')."""
        file = self.file(key)
        if target == 'disk':
            set_executable(file['path'], is_on)
        else:
            kept = {**file, 'executable': {**(file.get('executable') or {}), target: is_on}}
            write_atomic(self.record / 'files' / f'{key}.json', json.dumps(kept).encode())

    def disk_hash(self, file, disk, disk_signature):
        """The hash of the file's text on disk, a link's its own: remembered until it changes."""
        slot = (str(disk), disk_signature, bool(file.get('link')))
        if slot not in disk_hashes:
            if len(disk_hashes) > cached_answers:
                disk_hashes.clear()
            disk_hashes[slot] = sha(self.read(file, 'disk', disk))
        return disk_hashes[slot]

    def head_hash(self, file, heads):
        """The hash of the file's text at HEAD, a link's as a link's; None outside a work tree or with no such
        file. heads: the HEAD of each work tree asked, kept for the caller's round."""
        top = repository_top(os.path.dirname(file['path']) or '/')
        if not top:
            return None
        if top not in heads:
            heads[top] = head_commit(top)
        return committed_hash(top, heads[top], os.path.relpath(file['path'], top)) if heads[top] else None

    def read(self, file, name, place):
        """One of the file's texts; of a link, at its own place, the link itself, not what it points to;
        none at the place of a name a case rename took away."""
        if name == 'disk' and file.get('link'):
            return read_link_place(place)
        if name == 'disk' and not self.is_there(place):
            return None
        return read_bytes(place)

    def moves(self, rows):
        """The files moved, as git finds renames: a file gone from its place paired with a new file
        whose text is mostly its old one, the likest pairs first; {new file's key: old file's key}."""
        # A link moved is a link gone and one made, as git sees it.
        gone = [(key, places['orig'], signatures['orig'], file['path']) for key, file, places, signatures in rows
                if signatures['orig'] != '-' and signatures['disk'] == '-' and not file.get('link')]
        made = [(key, places['disk'], signatures['disk'], file['path']) for key, file, places, signatures in rows
                if signatures['orig'] == '-' and signatures['disk'] != '-' and not file.get('link')]
        # Found once for the files as they are: every listing asks.
        slot = (str(self.record), tuple((key, sig) for key, _, sig, _ in gone), tuple((key, sig) for key, _, sig, _ in made))
        if slot in moves_found:
            return moves_found[slot]
        size = lambda sig: int(sig.rsplit(':', 1)[1])
        moves = {}
        # As git finds renames: first the files moved as they were, by their texts' hashes, the
        # likeliest one of the same name; an empty file is no one file.
        by_hash = {}
        for old in gone:
            if size(old[2]):
                by_hash.setdefault(hashed(old[1], old[2]), []).append(old)
        for new in made:
            olds = by_hash.get(hashed(new[1], new[2])) if size(new[2]) else None
            if olds:
                old = next((old for old in olds if os.path.basename(old[3]) == os.path.basename(new[3])), olds[0])
                olds.remove(old)
                moves[new[0]] = old[0]
        # Then, of those left, the ones of the same name; then any two, or past so many pairs those
        # of the same extension, else no more. A pair of sizes too far apart is not one file.
        def pair_up(group):
            """Pairs the files left of each group, if there are few enough pairs; says whether."""
            olds, news = {}, {}
            for old in gone:
                if old[0] not in moves.values():
                    olds.setdefault(group(old), []).append(old)
            for new in made:
                if new[0] not in moves:
                    news.setdefault(group(new), []).append(new)
            if sum(len(found) * len(news.get(each, ())) for each, found in olds.items()) > moved_pairs:
                return False
            scored = sorted(((likeness(old[1], old[2], new[1], new[2]), new[0], old[0])
                             for each, found in olds.items() for old in found for new in news.get(each, ())
                             if min(size(old[2]), size(new[2])) >= moved_likeness * max(size(old[2]), size(new[2])) > 0),
                            reverse=True)
            for score, new_key, old_key in scored:
                if score >= moved_likeness and new_key not in moves and old_key not in moves.values():
                    moves[new_key] = old_key
            return True
        pair_up(lambda found: os.path.basename(found[3]))
        if not pair_up(lambda found: ''):
            pair_up(lambda found: os.path.splitext(found[3])[1])
        if len(moves_found) > 100:
            moves_found.clear()
        moves_found[slot] = moves
        return moves

    def move_of(self, key):
        """The file the file at key was moved from, (key, file); None when it was not moved."""
        old = self.moves(self.rows()).get(key)
        return (old, self.file(old)) if old else None

    @staticmethod
    def moved_places(new, old):
        """A moved file's three texts: its old text, at its old place; what was accepted of it, at its
        new place once the move was, else at its old place; and the file at its new place."""
        return {'orig': old['orig'], 'base': new['base'] if new['base'].exists() else old['base'], 'disk': new['disk']}

    def ask_git(self):
        """Asks git, before the records' lock is taken, what listing() will want of it, so that it finds the
        answers kept: which files are generated, which are a spec's, what HEAD has of them, the same of the
        docs a doc page lists beside them (related()), and what the review's kind asks (its ask_git()). A git process in a large repository takes a second and more
        while something else reads its work tree (a build, a reread of the review), a listing asks dozens
        as its page first loads, and every review's page waits for the lock. The records are read without
        it, each file written whole: one changed meanwhile has git asked of it under the lock, as before."""
        files = [file for _, file in self.entries()]
        attribute_verdicts([file['path'] for file in files if not self.source.is_other(file['path'])])
        top, commits, heads = self.top(), self.spec_commits(), {}
        for file in files:
            spec_index(file['path'], top, commits)
            if self.source.can_commit and repository_top(existing_folder(file['path'])):
                self.head_hash(file, heads)
        work = [file['path'] for file in files if not self.source.is_other(file['path'])]
        if self.scope()[1] or work and all(is_rendered(path) or spec_index(path, top, commits) for path in work):
            self.related([])
        if hasattr(self.source, 'ask_git'):
            self.source.ask_git()

    def listing(self):
        files, heads, tops = [], {}, {}
        # Asked before the files are read: a search that ends meanwhile may have added some after.
        is_scanning = self.session in scans
        for key, file, moved_from, places, signatures in self.placed_rows():
            pending = compared(places['base'], signatures['base'], places['disk'], signatures['disk'])
            accepted = compared(places['orig'], signatures['orig'], places['base'], signatures['base'])
            files.append({
                'key': key,
                'path': file['path'],
                'movedFrom': moved_from[1]['path'] if moved_from else None,
                'isNew': signatures['orig'] == '-',
                'isGone': signatures['disk'] == '-',
                'signature': ' '.join(signatures.values()),
                'pending': pending,
                'accepted': accepted,
                # With nothing accepted, all of it is what is pending; with nothing pending, what was
                # accepted: a third comparison only for a file with both.
                'all': pending if accepted is None else accepted if pending is None else
                       compared(places['orig'], signatures['orig'], places['disk'], signatures['disk']),
                'isOther': self.source.is_other(file['path']),
                # What the doc page's list calls it: a doc's title; and of what kind a file not the work's is.
                'title': doc_title(file['path'], places['disk'], signatures['disk']),
                'otherKind': other_kind(file['path']) if self.source.is_other(file['path']) else None,
                # The session's subagents that edited it, by their types.
                'agents': file.get('agents') or [],
            })
            # Made executable, or no longer: a change of its own, its text the same or not.
            is_new_base = moved_from and places['base'] != moved_from[2]['base']
            mode = self.modes(moved_from[1] if moved_from else file, file if not moved_from or is_new_base else moved_from[1], places['disk'])
            files[-1]['mode'] = mode
            for view, (a, b) in {'pending': ('base', 'disk'), 'accepted': ('orig', 'base'), 'all': ('orig', 'disk')}.items():
                if None not in (mode[a], mode[b]) and mode[a] != mode[b]:
                    files[-1][view] = files[-1][view] or {'added': 0, 'removed': 0}
            if getattr(self.source, 'lists_unchanged', False):
                # A view that has another review's files, those with no change in it too (a PR's or a CL's
                # since an older version of it), so that their threads open there: marked, neither listed nor
                # counted as reviewed.
                files[-1]['isUnchanged'] = files[-1]['all'] is None and files[-1]['pending'] is None
            if file.get('link'):
                # A link, or a file a link took the place of or gave its place to: whole.
                texts = {name: self.read(file, name, place) for name, place in places.items()}
                files[-1].update(isLink=True, pending=link_counts(texts['base'], texts['disk']),
                                 accepted=link_counts(texts['orig'], texts['base']), all=link_counts(texts['orig'], texts['disk']))
            if moved_from:
                # The move is a change of its own, its text the same or not: pending until accepted,
                # which keeps a baseline at the new place.
                is_kept = places['base'] != moved_from[2]['base']
                unchanged = {'added': 0, 'removed': 0}
                files[-1]['pending'] = files[-1]['pending'] or (None if is_kept else unchanged)
                files[-1]['accepted'] = files[-1]['accepted'] or (unchanged if is_kept else None)
                files[-1]['all'] = files[-1]['all'] or unchanged
            files[-1]['isEditedElsewhere'] = self.source.is_edited_elsewhere(key, file, places['disk'], signatures['disk'])
            # Its text as it reads is HEAD's: its change is committed (from a terminal, say), and Commit has
            # nothing of it to take; a file moved it takes all the same. Of a review that commits alone.
            tops[key] = self.source.can_commit and repository_top(existing_folder(file['path']))
            files[-1]['isCommitted'] = bool(tops[key] and not moved_from and self.head_hash(file, heads)
                                            == self.disk_hash(file, places['disk'], signatures['disk']))
            # What was accepted in it was lost to a rebase, and something of it is to look at.
            is_uncarried = file.get('uncarried') or moved_from and moved_from[1].get('uncarried')
            files[-1]['isUncarried'] = bool(is_uncarried) and files[-1]['pending'] is not None
        # Scoped to a patch (--scope) or to docs (--docs): its files alone, a moved one by either of its places.
        top = self.top()
        paths, is_docs = self.scope()
        is_scoped = bool(paths) or is_docs
        if is_scoped:
            files = [listed for listed in files if self.in_scope(listed, paths, is_docs, top)]
        # Generated files, which the page folds away; Claude's own and temporary ones are folded already.
        marked = generated_paths([listed['path'] for listed in files if not listed['isOther']])
        extra = self.source.listing_extra()
        specs = {listed['key']: spec_index(listed['path'], top, self.spec_commits()) for listed in files}
        # Where a reader meets each file (readingOrder): the threads are stepped through and listed by it.
        order = reading_order(files, specs, self.spec_commits())
        for listed in files:
            listed['readingOrder'] = order[listed['key']]
            listed['isGenerated'] = listed['path'] in marked
            # A file of a ReSpec spec, which shows rendered as the whole spec (spec: its index.html, the same
            # for all its files).
            listed['isSpec'] = bool(specs[listed['key']])
            listed['spec'] = specs[listed['key']]
            # A PR's or a CL's file: its place among the change's files on its forge, and, of a PR's, its
            # diff's hunks (the forge's file_listing() in plugins/revisions.py).
            if extra.get('forge') and top:
                listed.update(self.source.file_extra(os.path.relpath(listed['path'], top)))
        # A review the page lays out as a doc to read, by the page's own rule (isDocReview()): its list has what
        # else its session wrote or reviewed too.
        work = [listed for listed in files if not listed['isOther'] and not listed['isGenerated']]
        is_doc_page = bool(work) and (is_docs or all(is_rendered(listed['path'], listed['isSpec']) for listed in work))
        info = self.source.info()
        channel = shared('channel')
        # The folders a deleted file was in that are gone with it, its own and those up from it.
        gone_folders = set()
        for listed in files:
            folder = os.path.dirname(listed['path']) if listed['isGone'] else ''
            while folder not in ('', '/') and folder not in gone_folders and not os.path.isdir(folder):
                gone_folders.add(folder)
                folder = os.path.dirname(folder)
        listing = {
                'session': self.session, 'title': info.get('title') or 'Claude session', 'agent': self.agent(), 'files': files,
                'goneFolders': sorted(gone_folders),
                'comments': [comment for comment in self.comments() if not comment.get('describe')],
                # Its own threads, then those its kind adds: a PR's drafts for GitHub and its threads there.
                'threads': self.listed_threads(),
                # The overview kept, by its file's signature, where an ask for one is, and when the session's
                # edits last changed the work, which may make it old.
                # And what its kind shows with it, by what that changes with (a PR review's text and drafts).
                'outline': {'signature': signature(self.folder / 'outline.json'), 'asked': self.asked_state(),
                            'edited': self.edited(), 'extra': getattr(self.source, 'outline_signature', str)()},
                # When a comment made now reaches Claude (delivery()), and how many sent ones nobody took.
                'delivery': self.delivery(),
                # When what is asked of the agent now reaches it, where the review's comments go elsewhere (a
                # PR's, to GitHub): a reply under a draft there.
                'askDelivery': channel.delivery(self.sent, self.reached_session()),
                # Whether a session made the review, which can be asked: a PR review's comment may then be a
                # conversation with it, Ask Claude, beside a draft for GitHub.
                'canAsk': bool(self.reached_session()),
                # The session it reaches, by its title, where that is not the review's own: the page names it
                # beside where an ask goes, so a review tied to another session than the one in use shows it.
                'askSession': self.reached_title(),
                # Whether a git review's files are still being found.
                'isScanning': is_scanning,
                # How many files the scope (a patch, a git review's paths or docs) shows; None for the whole.
                'scope': len(files) if is_scoped else None,
                # Scoped to its docs: the page shows them rendered.
                'docs': is_docs,
                'related': self.related(files) if is_doc_page else nothing_related,
                # Whether Commit has a file to take, now or once it is reviewed (commit_files()): a change in a
                # git work tree, not the agents' own, not committed as it reads.
                'hasToCommit': any(listed['all'] and not listed['isOther'] and tops[listed['key']] and not listed['isCommitted']
                                   for listed in files),
                # What its kind adds: whether it is a git review, whose changes are anyone's (isGit), and its
                # last move to another base commit ({from, to, time, isAhead}, rebased).
                **extra,
                # Where the page's full tree starts.
                'top': top,
                # What the page's own code is now: a page made of other code loads itself again.
                'page': page_code(),
                'untaken': sum(len(ask.get('comments') or []) for ask in channel.waiting(self.sent))}
        # Each thread whose lines moved since it was made, or are gone, with where they stand now.
        for thread in listing['threads']:
            standing = self.standing(thread)
            if standing:
                thread['standing'] = standing
        return listing

    def related(self, files):
        """What the doc page's list has beside the review's own files, by the session at work: for a review it
        made (a PR's, say), the docs it wrote, an issue drafted for the PR among them, each opened on the
        session's own page, where a comment reaches the agent and is no draft for GitHub; for the session's own,
        the reviews it made, the newest first ('older': how many more there are)."""
        if self.source.kind == 'session':
            made = reviews_made(self.session)
            return {**nothing_related, 'reviews': [
                {'name': name, 'title': info.get('title') or name, **files_shown(name)} for name, info in made[:related_reviews]],
                'older': max(0, len(made) - related_reviews)}
        maker = self.source.reached_session() if self.source.kind != 'round' else ''
        if not re.fullmatch(r'[\w-]+', maker) or not (store / maker / 'files').is_dir():
            return nothing_related
        here = {place for listed in files for place in (listed['path'], listed['movedFrom'])}
        return {**nothing_related, 'session': maker, 'sessionTitle': info_of(store / maker).get('title') or f'session {maker[:8]}',
                'docs': [doc for doc in Review(maker).changed_docs() if doc['path'] not in here]}

    def changed_docs(self):
        """The work's Markdown docs the session's review lists with a change that is not committed as it reads,
        the one written last first: {path, title, top, pending}."""
        paths, is_docs = self.scope()
        heads, found = {}, []
        for _, file, moved_from, places, signatures in self.placed_rows():
            path = file['path']
            if not is_rendered(path) or self.source.is_other(path) or file.get('link') or signatures['disk'] == '-':
                continue
            if not moved_from and compared(places['orig'], signatures['orig'], places['disk'], signatures['disk']) is None:
                continue
            listed = {'path': path, 'movedFrom': moved_from[1]['path'] if moved_from else None}
            if paths and not self.in_scope(listed, paths, is_docs, None):
                continue
            if not moved_from and self.head_hash(file, heads) == self.disk_hash(file, places['disk'], signatures['disk']):
                continue
            found.append((signatures['disk'], {
                'path': path, 'title': doc_title(path, places['disk'], signatures['disk']),
                'top': repository_top(os.path.dirname(path)) or None,
                'pending': compared(places['base'], signatures['base'], places['disk'], signatures['disk'])}))
        return [doc for written, doc in sorted(found, key=lambda each: int(each[0].split(':')[0]), reverse=True)]

    def opened(self, key, is_bare=False):
        """The file's three texts as the page shows them; is_bare: their hashes and sizes alone, for a
        file the page does not compare."""
        file = self.file(key)
        places = self.places(key, file)
        moved = self.move_of(key)
        if moved:
            places = self.moved_places(places, self.places(*moved))
        texts = {}
        for name, place in places.items():
            data = self.read(file, name, place)
            texts[name] = {'sha': sha(data), 'exists': data is not None, 'text': None if is_bare else shown(data),
                           'size': None if data is None else len(data)}
            if is_bare:
                continue
            # An image the page cannot show as text it shows as the picture it is.
            kind = image_type(data) if data is not None and texts[name]['text'] is None and len(data) <= shown_bytes else None
            if kind:
                texts[name]['image'] = f'data:{kind};base64,{base64.b64encode(data).decode()}'
        opened = {'key': key, 'path': file['path'], 'movedFrom': moved[1]['path'] if moved else None,
                  'isLink': bool(file.get('link')), 'texts': texts}
        # A text there is none of is empty, as spliced() takes it: a new file's text before, a deleted one's now.
        lines = {name: text['text'].split('\n') for name, text in texts.items() if text['text'] is not None}
        if not is_bare and not file.get('link') and len(lines) == 3 and lines['orig'] != lines['base'] != lines['disk']:
            # Accepted in part: All's changes, from the text before to the file, are each matched against what
            # was accepted (from the text before to the accepted one) and what is pending (from that to the
            # file), as the spans Unaccept and Accept take (reviewSteps() in page/views/code.js).
            opened['steps'] = {'accepted': [span_of(op[1:]) for op in changes_between(lines['orig'], lines['base'])],
                               'pending': [span_of(op[1:]) for op in changes_between(lines['base'], lines['disk'])]}
        return opened

    def side_text(self, path, name):
        """The file at path as one of the review's texts has it (orig, base or disk), for a spec's render:
        a file of the record's as that text of it is, any other as it is on disk, the same in every text.
        Each at its own path: a moved file is at its old one in orig, as the spec then read it."""
        k = key(path)
        if (self.record / 'files' / f'{k}.json').exists():
            file = self.file(k)
            return self.read(file, name, self.places(k, file)[name])
        return self.source.other_text(path, name)

    def spec_commits(self):
        """The commits a spec's files are read from where no work tree holds them, as in a review of two
        revisions (its source's spec_commits()); None for a review of files on disk."""
        return self.source.spec_commits() if hasattr(self.source, 'spec_commits') else None

    def spec_sources(self, index, name):
        """Names the sources of the spec at index as one of the review's texts has them, for its render to
        be kept by: a hash of the texts of the record's files in its folder, of the signatures of the
        others (with no work tree, of the commits they are read from, spec_commits()), of the code that
        marks and renders them (../base/respec.py), and of the day. ReSpec dates
        a spec with the day it renders it, so a render kept from the day before differs from one made
        today with no edit; both sides render anew each day."""
        folder = os.path.dirname(index)
        recorded = {file['path'] for _, file in self.entries() if file['path'].startswith(f'{folder}/')}
        paths = set(recorded)
        for root, folders, names in os.walk(folder):
            folders[:] = [each for each in folders if not each.startswith('.') and each != 'node_modules']
            paths.update(os.path.join(root, each) for each in names)
        hashed_sources = hashlib.sha1((here.parent / 'base/respec.py').read_bytes() + time.strftime('%Y-%m-%d').encode()
                                      + ''.join(self.spec_commits() or ()).encode())
        for path in sorted(paths):
            mark = sha(self.side_text(path, name)) if path in recorded else signature(pathlib.Path(path))
            hashed_sources.update(f'{path}\0{mark}\0'.encode())
        return hashed_sources.hexdigest()

    def keep_renders(self, renders):
        """Keeps the renders of a spec the page made (see rendered_spec()), each by the name of its
        sources, and of those kept before, the newest few."""
        if not isinstance(renders, list):
            raise Refusal(400, 'No renders.')
        folder = self.folder / 'rendered'
        for render in renders:
            if (isinstance(render, dict) and isinstance(render.get('id'), str) and re.fullmatch(r'[0-9a-f]{40}', render['id'])
                    and isinstance(render.get('html'), str)):
                write_atomic(folder / f'{render["id"]}.html', render['html'].encode())
        # Those of a text a thread quotes are counted apart (keep_quoted()): going through a doc's threads takes
        # away none of the doc's own.
        docs = [place for place in folder.glob('*.html') if not place.with_suffix('.json').exists()]
        for old in sorted(docs, key=lambda place: place.stat().st_mtime_ns, reverse=True)[kept_renders:]:
            old.unlink(missing_ok=True)
        return {}

    def keep_quoted(self, sources, path, side, text):
        """Keeps a file of a spec's as a thread quotes it, for the page to render the spec with (quoted()):
        text, the file's at path, in the review's text side, whose sources' name is sources. Returns its
        render's name, by which the file is kept beside the render; of those, the newest few are."""
        folder = self.folder / 'rendered'
        name = hashlib.sha1('\0'.join((sources, path, text)).encode()).hexdigest()
        write_atomic(folder / f'{name}.json', json.dumps({'path': path, 'side': side, 'text': text}).encode())
        for old in sorted(folder.glob('*.json'), key=lambda place: place.stat().st_mtime_ns, reverse=True)[kept_renders:]:
            old.with_suffix('.html').unlink(missing_ok=True)
            old.unlink(missing_ok=True)
        return name

    def quoted_text(self, path, name):
        """The file at path as the spec has it with the text kept under name by keep_quoted(), its bytes."""
        try:
            kept = json.loads((self.folder / 'rendered' / f'{name}.json').read_text())
        except FileNotFoundError:
            return None
        return kept['text'].encode() if path == kept['path'] else self.side_text(path, kept['side'])

    def top(self):
        """The folder the page's full tree starts from, with its closing slash: a git review's work
        tree; for a session, the repository the work's files are in, else the folder they all are in.
        None with no such files."""
        top = self.source.top()
        if top:
            return top
        paths = [file['path'] for _, file in self.entries() if not is_other(file['path'])]
        if not paths:
            return None
        common = os.path.commonpath([os.path.dirname(path) for path in paths])
        top = repository_top(common)
        return (top if top and f'{common}/'.startswith(f'{top}/') else common).rstrip('/') + '/'

    @shares_accepts
    def apply(self, key, action, change, expected):
        """Carries out accept, reject or unaccept, for one change, for the selected parts of some (a
        list) or, with no change named, the whole file, if the two texts are still the ones the page
        showed."""
        file = self.file(key)
        if action not in actions:
            raise Refusal(400, 'No such action.')
        self.check_action(action)
        left_name, right_name = actions[action][:2]
        moved = self.move_of(key)
        if moved and change is None:
            return self.apply_move(key, file, *moved, action, change, expected)
        if file.get('link') and change is not None:
            raise Refusal(400, 'A link is accepted or rejected whole.')
        places = self.places(key, file)
        # A change of a moved file is between its texts as the move has them (moved_places()); what an
        # action writes goes to its new place: accepted, the change is the new place's baseline from then
        # on, and the move itself stays to accept or reject with the whole file.
        if moved:
            places = self.moved_places(places, self.places(*moved))
        left, right = self.read(file, left_name, places[left_name]), self.read(file, right_name, places[right_name])
        if not isinstance(expected, dict) or (sha(left), sha(right)) != (expected.get('left'), expected.get('right')):
            raise Refusal(409, 'The file changed since it was shown.')
        entry = self.applied(key, file, action, change, left, right)
        if file.get('uncarried') and read_bytes(places['base']) == self.read(file, 'disk', places['disk']):
            # Looked at again, to the end: the mark a rebase left goes.
            kept = {name: value for name, value in self.file(key).items() if name != 'uncarried'}
            write_atomic(self.record / 'files' / f'{key}.json', json.dumps(kept).encode())
        return entry

    def apply_move(self, key, file, old_key, old_file, action, change, expected):
        """Carries out an action on a moved file, whole: on its old place and its new one, as one
        entry of the journal (a group). Accept keeps the move, Reject puts the file back where it was,
        with what was accepted of it, and Unaccept makes the move pending again."""
        if change is not None:
            raise Refusal(400, 'A moved file is accepted or rejected whole.')
        left_name, right_name = actions[action][:2]
        places = self.moved_places(self.places(key, file), self.places(old_key, old_file))
        left, right = read_bytes(places[left_name]), read_bytes(places[right_name])
        if not isinstance(expected, dict) or (sha(left), sha(right)) != (expected.get('left'), expected.get('right')):
            raise Refusal(409, 'The file changed since it was shown.')
        entries = self.moved_applied(key, file, old_key, old_file, action, f'move-{time.time_ns():x}')
        if not entries:
            raise Refusal(409, 'Nothing to do: the file changed since it was shown.')
        return {**entries[0], 'path': file['path'], 'movedFrom': old_file['path']}

    def moved_applied(self, key, file, old_key, old_file, action, group, marks=None):
        """Carries out the action on a moved file's old place and its new one, each an entry of the
        journal in group; returns the entries."""
        left_name, right_name = actions[action][:2]
        entries = []
        # The old place first: a file put back is there before the new one goes. But for a file renamed
        # by its case the two places are one to the file system: the new name goes first, or putting
        # the old one back would write into it, and taking it away then would take the file.
        members = [(old_key, old_file), (key, file)]
        if old_file['path'].casefold() == file['path'].casefold():
            members.reverse()
        for member_key, member in members:
            member_places = self.places(member_key, member)
            member_left = self.read(member, left_name, member_places[left_name])
            member_right = self.read(member, right_name, member_places[right_name])
            if member_left != member_right:
                entries.append(self.applied(member_key, member, action, None, member_left, member_right, group, marks))
        return entries

    def accept_all(self, signatures=None):
        """Accepts what is pending of every file of the review, as one entry of History, which one Undo takes
        back: a rubber stamp. With signatures (the page's), only while each file is as the page listed it.
        Returns that entry as the page shows it."""
        pending = {file['key']: file for file in self.listing()['files'] if file['pending']}
        if not pending:
            raise Refusal(409, 'Nothing is pending.')
        if signatures is not None and any((signatures or {}).get(key) != file['signature'] for key, file in pending.items()):
            raise Refusal(409, 'A file changed since the page showed it.')
        return self.apply_files(list(pending), 'accept', {key: file['signature'] for key, file in pending.items()},
                                None, is_all=True)

    @shares_accepts
    def apply_files(self, keys, action, signatures, folder, is_generated=False, is_all=False):
        """Carries out a whole-file action on each of the files, a folder's or the generated ones,
        that has something in the action's view, as one entry of the journal, if each is still as the
        page listed it. Returns that entry as the page shows it, its id the one Undo takes."""
        if action not in actions:
            raise Refusal(400, 'No such action.')
        self.check_action(action)
        if not isinstance(keys, list) or not keys or not isinstance(signatures, dict) or not (isinstance(folder, str) or is_generated or is_all):
            raise Refusal(400, 'No files named.')
        listed = {listed['key']: listed for listed in self.listing()['files']}
        if any(key not in listed or listed[key]['signature'] != signatures.get(key) for key in keys):
            raise Refusal(409, 'A file changed since the page showed it.')
        view = {'accept': 'pending', 'reject': 'pending', 'unaccept': 'accepted'}[action]
        todo = [key for key in keys if listed[key][view]]
        if not todo:
            raise Refusal(409, 'Nothing to do.')
        left_name, right_name = actions[action][:2]
        group = f'folder-{time.time_ns():x}'
        marks = {'generated': True, 'files': len(todo)} if is_generated else {'all': True, 'files': len(todo)} if is_all \
            else {'folder': folder, 'files': len(todo)}
        entries = []
        for key in todo:
            file = self.file(key)
            moved = self.move_of(key)
            if moved:
                entries += self.moved_applied(key, file, *moved, action, group, marks)
                continue
            places = self.places(key, file)
            left, right = self.read(file, left_name, places[left_name]), self.read(file, right_name, places[right_name])
            entries.append(self.applied(key, file, action, None, left, right, group, marks))
        return shown_entry(entries[0], entries)

    def applied(self, key, file, action, change, left, right, group=None, marks=None):
        """Writes what the action makes of the two texts, and adds it to the journal; group ties the
        entries of one action on a moved file, or a folder's files; marks go with each, the folder say."""
        right_name, target, is_left_taken = actions[action][1:]
        result = (left if is_left_taken else right) if change is None else spliced(left, right, change, is_left_taken)
        # All of a file's lines taken from a side where there is no file (accepting a deletion by its
        # change, as Space does, or rejecting a new file's): no file, as the whole file's action makes,
        # not an empty one.
        if change is not None and not result and (left if is_left_taken else right) is None:
            result = None
        before = right if target == right_name else left
        entry = {
            'id': f'{time.time_ns():x}',
            'time': now(),
            'action': action,
            'key': key,
            'path': file['path'],
            'change': change,
            'target': target,
            'before': self.kept(before),
            'after': self.kept(result),
            'isUndone': False,
            **({'group': group} if group else {}),
            **(marks or {}),
        }
        self.write(key, file, target, result)
        # The whole file's action takes its executable bit along, as the text: [before, after].
        if change is None and not file.get('link'):
            current = self.file(key)
            mode = self.modes(current, current, current['path'])
            source = {'accept': 'disk', 'reject': 'base', 'unaccept': 'orig'}[action]
            if None not in (mode[target], mode[source]) and mode[target] != mode[source]:
                self.set_mode(key, target, mode[source])
                entry['executable'] = [mode[target], mode[source]]
        write_atomic(self.folder / 'journal.json', json.dumps(self.journal() + [entry], indent=1).encode())
        return entry

    def edit(self, key, text, expected):
        """Writes the file as the user edited it on the page, if it is still the text they edited (expected,
        its hash). With something of the file pending, the edit is pending beside it; with nothing, what the
        user wrote is accepted as it is written. One entry of History either way, which Undo takes back whole.
        The session is told with its next message (untold_edits())."""
        if not self.source.can_reject:
            raise Refusal(400, 'The newer text is not a file of the work tree: there is nothing to edit.')
        file = self.file(key)
        places = self.places(key, file)
        disk, base = self.read(file, 'disk', places['disk']), read_bytes(places['base'])
        if file.get('link') or disk is None or shown(disk) is None:
            raise Refusal(400, 'Only a file that is text is edited here.')
        if not isinstance(text, str):
            raise Refusal(400, 'No text to write.')
        if sha(disk) != expected:
            raise Refusal(409, 'The file changed since you began to edit it.')
        try:
            data = text.encode()
        except UnicodeEncodeError:
            raise Refusal(400, 'The text has characters no file can hold.')
        if len(data) > shown_bytes:
            raise Refusal(400, 'The text is too long to be shown here again.')
        if data == disk:
            raise Refusal(409, 'Nothing to save: the file reads so already.')
        # The file last: written, it is the entry the page shows.
        targets = ['base', 'disk'] if base == disk else ['disk']
        group = {'group': f'edit-{time.time_ns():x}'} if len(targets) > 1 else {}
        entries = []
        for target in targets:
            entries.append({'id': f'{time.time_ns():x}', 'time': now(), 'action': 'edit', 'key': key, 'path': file['path'],
                            'change': None, 'target': target, 'before': self.kept(disk), 'after': self.kept(data),
                            'isUndone': False, **group})
            self.write(key, file, target, data, is_own=False)
        write_atomic(self.folder / 'journal.json', json.dumps(self.journal() + entries, indent=1).encode())
        return entries[-1]

    def untold_edits(self):
        """The user's edits on the page the session was not told of, or was before they were undone or redone:
        ([entry], what is told of each edit once these are, by id). Kept apart from the journal
        (told-edits.json), which the server alone writes."""
        told = read_json(self.folder / 'told-edits.json', {})
        edits = [entry for entry in self.journal() if entry.get('action') == 'edit' and entry.get('target') == 'disk']
        # One undone before it was told of is nothing to tell.
        return ([entry for entry in edits if told.get(entry['id'], True) != entry['isUndone']],
                {entry['id']: entry['isUndone'] for entry in edits})

    def take_edits(self):
        """What to tell the session of the user's edits on the page, once; '' with none. Under the channel's
        lock, which the caller holds."""
        entries, told = self.untold_edits()
        if not entries:
            return ''
        write_atomic(self.folder / 'told-edits.json', json.dumps(told).encode())
        return edits_said(self, entries)

    @shares_accepts
    def flip(self, entry_id):
        return self.flipped(entry_id)

    def flipped(self, entry_id):
        """Undoes a journal entry, or redoes an undone one, if the text it wrote is still in place; an
        entry of a moved file's action with the rest of its group, the last first when undone."""
        journal = self.journal()
        entry = next((e for e in journal if e['id'] == entry_id), None)
        if not entry:
            raise Refusal(404, 'No such entry.')
        members = [e for e in journal if e.get('group') == entry['group']] if entry.get('group') else [entry]
        here_name, there_name = ('before', 'after') if entry['isUndone'] else ('after', 'before')
        flips = []
        for member in members if entry['isUndone'] else reversed(members):
            file = self.file(member['key'])
            place = self.places(member['key'], file)[member['target']]
            if sha(self.read(file, member['target'], place)) != member[here_name]:
                raise Refusal(409, 'The file changed since.')
            there = None if member[there_name] == '-' else read_bytes(self.folder / 'blobs' / member[there_name])
            if member[there_name] != '-' and there is None:
                raise Refusal(410, 'The text to put back is gone.')
            flips.append((member, file, there))
        for member, file, there in flips:
            self.write(member['key'], file, member['target'], there)
            # A round opened again or closed anew: what said nothing of the session's is left in the file
            # (review/taken/, the session kind's) holds no more.
            if member['target'] == 'orig':
                (self.folder / 'taken' / member['key']).unlink(missing_ok=True)
            # The executable bit it moved goes back too, where there is a file to have it.
            if member.get('executable') and (member['target'] != 'disk' or there is not None):
                self.set_mode(member['key'], member['target'], member['executable'][0 if not member['isUndone'] else 1])
            member['isUndone'] = not member['isUndone']
        write_atomic(self.folder / 'journal.json', json.dumps(journal, indent=1).encode())
        return shown_entry(entry, members)

    def closed(self, key, text, group, marks):
        """Of a round a commit closes (the kind's checkpoint()): the committed text becomes the file's text
        before the session's changes, so what the commit took of them shows no more, and what it left is
        measured from the commit. An entry of the journal in the commit's group, which Undo takes back with
        the rest; None where that text is the committed one already."""
        file = self.file(key)
        before = read_bytes(self.places(key, file)['orig'])
        if before == text:
            return None
        entry = {'id': f'{time.time_ns():x}', 'time': now(), 'action': 'accept', 'key': key, 'path': file['path'],
                 'change': None, 'target': 'orig', 'before': self.kept(before), 'after': self.kept(text),
                 'isUndone': False, 'group': group, **marks}
        self.write(key, file, 'orig', text)
        # Its executable bit as accepted goes with the text.
        mode = file.get('executable') or {}
        if not file.get('link') and None not in (mode.get('orig'), mode.get('base')) and mode['orig'] != mode['base']:
            self.set_mode(key, 'orig', mode['base'])
            entry['executable'] = [mode['orig'], mode['base']]
        write_atomic(self.folder / 'journal.json', json.dumps(self.journal() + [entry], indent=1).encode())
        return entry

    def amended(self, entry_id, text):
        """Of a round whose commit was amended: the entry's text written is the amended commit's now."""
        journal = self.journal()
        entry = next(entry for entry in journal if entry['id'] == entry_id)
        self.write(entry['key'], self.file(entry['key']), entry['target'], text)
        entry['after'] = self.kept(text)
        write_atomic(self.folder / 'journal.json', json.dumps(journal, indent=1).encode())
        return entry

    def journal(self):
        journal = read_json(self.folder / 'journal.json', [])
        return journal if isinstance(journal, list) else []

    def journal_shown(self):
        """The newest entries first, each saying whether it can be undone (or redone) now; the entries
        of one action on a moved file as one."""
        hashes = {}
        journal = self.journal()[-200:]
        groups = {}
        for entry in journal:
            if entry.get('group'):
                groups.setdefault(entry['group'], []).append(entry)

        def can_flip(entry):
            try:
                file = self.file(entry['key'])
                place = self.places(entry['key'], file)[entry['target']]
            except Refusal:
                return False
            if place not in hashes:
                hashes[place] = sha(self.read(file, entry['target'], place))
            return hashes[place] == entry['before' if entry['isUndone'] else 'after']

        entries = []
        for entry in reversed(journal):
            members = groups.get(entry.get('group')) or [entry]
            if entry is members[0]:
                entries.append({**shown_entry(entry, members), 'canFlip': all(can_flip(member) for member in members)})
        return entries

    def last_commit(self):
        """The newest commit's entry in History, as the page shows it, not undone; None with none: the
        page says so when it comes, whoever had it taken."""
        journal = self.journal()
        last = next((entry for entry in reversed(journal) if entry.get('commit') and not entry['isUndone']), None)
        if not last:
            return None
        return shown_entry(last, [entry for entry in journal if entry.get('group') == last.get('group')])

    def kept(self, data):
        """Keeps the text among the blobs; returns its name there."""
        name = sha(data)
        blob = self.folder / 'blobs' / name
        if data is not None and not blob.exists():
            write_atomic(blob, data)
        return name

    def write(self, key, file, target, data, is_own=True):
        """Writes one of the file's texts; is_own: the review's own doing (a Reject, an Undo), not words of the
        user's (edit()), which an overview has yet to see."""
        place = self.places(key, file)[target]
        if target == 'disk':
            was = sha(self.read(file, 'disk', place))
            self.write_disk(file, place, data)
            if is_own:
                self.follow_seen(key, was, data)
            if data is None:
                self.remove_emptied(place)
            # What the review writes is not someone else's change: the session's hash follows it.
            self.source.follow_write(key, file, place)
        elif target == 'orig':
            # The text before the session's changes, or the mark of none (settle()): one of the two, always.
            none = place.with_name(f'{key}.none')
            if data is None:
                write_atomic(none, b'')
                place.unlink(missing_ok=True)
            else:
                write_atomic(place, data)
                none.unlink(missing_ok=True)
        elif data is None:
            # A deleted file kept as deleted: no baseline, and new.
            place.unlink(missing_ok=True)
            kept = {'path': file['path'], 'new': True, **{name: file[name] for name in ('link', 'executable') if name in file}}
            write_atomic(self.record / 'files' / f'{key}.json', json.dumps(kept).encode())
        else:
            write_atomic(place, data)

    def remove_emptied(self, place):
        """Takes away the folders a file taken away leaves empty, a moved folder's say, from its own
        up, never the review's top nor above it; a folder with anything in it stays."""
        top = self.top()
        folder = os.path.dirname(str(place))
        while top and folder.startswith(top) and f'{folder}/' != top:
            try:
                os.rmdir(folder)
            except OSError:
                return
            folder = os.path.dirname(folder)

    @staticmethod
    def write_disk(file, place, data):
        """Puts the text in the file itself, or with none, takes the file away."""
        if file.get('link'):
            return write_link_place(place, data)
        if data is None:
            # A file taken away goes to the Trash, not out of reach.
            ran = subprocess.run([*trash_command, str(place)], capture_output=True, text=True)
            if ran.returncode:
                raise Refusal(500, f'Could not move the file to the Trash: {ran.stderr.strip()}')
            return
        place.parent.mkdir(parents=True, exist_ok=True)
        # In place: the file keeps its mode and its links.
        with open(place, 'wb') as f:
            f.write(data)

    def comments(self):
        comments = read_json(self.folder / 'comments.json', [])
        return comments if isinstance(comments, list) else []

    def comment(self, body):
        text = body.get('text')
        if not isinstance(text, str) or not text.strip():
            raise Refusal(400, 'The comment is empty.')
        if body.get('item') is not None:
            return self.kept_comment(self.item_comment(body, text.strip()[:4000]), body)
        if body.get('folder') is not None:
            return self.kept_comment(self.folder_comment(body, text.strip()[:4000]), body)
        # On a file the review has no change in, shown as it is (plain: its path): on its text on disk,
        # under the key a change of it would have, so the thread stays with the file once it has one.
        plain = body.get('plain')
        if plain is not None:
            if self.source.delivery():
                raise Refusal(409, f"This review's comments go to {self.source.forge.name}, which takes them on the changed files alone.")
            file, file_key = unchanged_text(self.top(), plain), key(plain)
        else:
            file, file_key = self.file(body.get('key')), body['key']
        try:
            start, end = int(body.get('start')), int(body.get('end'))
        except (TypeError, ValueError):
            raise Refusal(400, 'The comment names no lines.')
        comment = {
            'id': f'{time.time_ns():x}',
            'time': now(),
            'key': file_key,
            'path': file['path'],
            'side': body['side'] if plain is None and body.get('side') in sides else 'disk',
            'start': start,
            'end': end,
            'quote': str(body.get('quote') or '')[:quoted_at_most],
            'text': text.strip()[:4000],
        }
        # Which copy of its quote's first line in its text the comment is on, so the page finds its lines
        # again among copies of that text once the text has moved.
        if isinstance(body.get('nth'), int) and not isinstance(body['nth'], bool) and body['nth'] >= 0:
            comment['nth'] = body['nth']
        # And the text's nearest lines that are not blank above and below its lines, which tell that copy
        # from one added since.
        for name in ('before', 'after'):
            if isinstance(body.get(name), str):
                comment[name] = body[name][:kept_of_line]
        # The words selected in a rendered doc, where the comment was made on a selection there: its lines
        # are those of whole blocks, and the doc underlines these words alone.
        if isinstance(body.get('shown'), str) and body['shown'].strip():
            comment['shown'] = body['shown'].strip()[:600]
        # A comment on removed lines: the line of the text shown that they stood after, and that text.
        if isinstance(body.get('anchor'), int) and body.get('anchorSide') in sides:
            comment.update(anchor=body['anchor'], anchorSide=body['anchorSide'])
        # A comment on the whole file, its lines all of the text it was made on.
        if body.get('isFile') is True:
            comment['isFile'] = True
        # One the agent drafted for the user (a PR review's, review.py --draft): the page says whose it is.
        if isinstance(body.get('draftedBy'), str):
            comment['draftedBy'] = body['draftedBy'][:40]
        if plain is not None:
            comment['isUnchanged'] = True
        return self.kept_comment(comment, body)

    def item_comment(self, body, text):
        """A comment on an item of the overview, as the page showed it: by its place and its title. It
        quotes the item, its text and its blocks."""
        outline = read_json(self.folder / 'outline.json', {})
        items = outline.get('items') if isinstance(outline, dict) else None
        index = body.get('item')
        if not isinstance(items, list) or not isinstance(index, int) or not 0 <= index < len(items) \
                or items[index].get('title') != body.get('title'):
            raise Refusal(409, 'The overview changed since the page showed it.')
        item = items[index]
        blocks = []
        for block in item.get('blocks') or []:
            lines = '' if block.get('start') is None else ':%s-%s' % (block['start'], block['end'])
            side = ' (as it was)' if block.get('side') == 'orig' else ''
            note = ' — ' + block['note'] if block.get('note') else ''
            blocks.append(block['path'] + lines + side + note)
        return {'id': f'{time.time_ns():x}', 'time': now(), 'item': item['title'],
                'quote': '\n'.join([item.get('text') or '', *blocks]).strip()[:quoted_at_most], 'text': text}

    def folder_comment(self, body, text):
        """A comment on a folder of the list, by its path with the closing slash. It quotes the
        review's changed files under it as they were then, each by its path from the folder, said new,
        deleted or moved."""
        folder = body.get('folder')
        if not isinstance(folder, str) or not folder.startswith('/') or not folder.endswith('/'):
            raise Refusal(400, 'The comment names no folder.')
        lines = []
        for listed in sorted(self.listing()['files'], key=lambda listed: listed['path']):
            if not listed['path'].startswith(folder) or not listed['all']:
                continue
            marks = ['new'] if listed['isNew'] else ['deleted'] if listed['isGone'] else []
            if listed['movedFrom']:
                marks.append(f"moved from {listed['movedFrom']}")
            lines.append(listed['path'][len(folder):] + (f" ({', '.join(marks)})" if marks else ''))
        if not lines:
            raise Refusal(409, 'The folder has no changes now.')
        return {'id': f'{time.time_ns():x}', 'time': now(), 'folder': folder, 'quote': '\n'.join(lines)[:quoted_at_most],
                'text': text}

    def kept_comment(self, comment, body):
        """Keeps a comment to be sent, in the thread it replies in if any; sends it at once while
        Claude's command waits, else marks it for the Claude Code mod of the session it reaches. One its
        kind keeps itself (a PR review's, a draft for GitHub) reaches no session."""
        if self.source.keep_comment(comment, body):
            return comment
        if body.get('thread'):
            # Its own thread, or one its kind adds and lets be answered here (a PR's draft for GitHub).
            if body['thread'] not in self.answered_here() and not any(thread['id'] == body['thread'] for thread in self.threads()):
                raise Refusal(404, 'No such thread.')
            comment['thread'] = body['thread']
        # Under the channel's lock, as the hook and the waiting command empty the file under it.
        channel = shared('channel')
        with channel.locked(self.sent):
            write_atomic(self.folder / 'comments.json', json.dumps(self.comments() + [comment], indent=1).encode())
            # Claude's command waits for comments now: this one is sent, with any made before it.
            if channel.watching(self.sent) == 'wait':
                self.post(channel)
            else:
                channel.mark_unwatched(self.reached_session())
        return comment

    def reached_session(self):
        """The session the review's comments reach: its own, or a git review's, the one that ran
        --git last ('' where none did); the one that last opened it from its row where that is another
        (review/reached-by)."""
        return reader_of(self.session) or self.source.reached_session()

    def reached_title(self):
        """The title of the session the review's comments reach, where that is another than the review's own
        (a CL's review made or opened from a session); None for its own, or where none is reached."""
        reached = self.reached_session()
        if not reached or reached == self.session:
            return None
        return (info_of(store / reached) or {}).get('title') or f'session {reached[:8]}'

    def delivery(self):
        """When a comment made now reaches Claude (see delivery() in ../base/channel.py), or where it goes
        instead, as its kind says ('github': a draft for a PR, which Push sends)."""
        return self.source.delivery() or shared('channel').delivery(self.sent, self.reached_session())

    def uncomment(self, comment_id):
        if self.source.drop_comment(comment_id):
            return
        with shared('channel').locked(self.sent):
            left = [c for c in self.comments() if c.get('id') != comment_id]
            write_atomic(self.folder / 'comments.json', json.dumps(left, indent=1).encode())

    def edit_comment(self, comment_id, text):
        """Rewords a comment that is still a draft: one its kind keeps (a PR review's draft for GitHub,
        the source's edit_comment()), or one waiting to be sent. One the agent has already is answered in
        its thread."""
        if not isinstance(text, str) or not text.strip():
            raise Refusal(400, 'The comment is empty.')
        text = text.strip()[:4000]
        edit = getattr(self.source, 'edit_comment', None)
        if edit and edit(comment_id, text):
            return
        with shared('channel').locked(self.sent):
            comments = self.comments()
            found = next((c for c in comments if c.get('id') == comment_id), None)
            if not found:
                raise Refusal(409, 'The comment was sent already: reply in its thread.')
            found['text'] = text
            write_atomic(self.folder / 'comments.json', json.dumps(comments, indent=1).encode())

    def accept_draft(self, comment_id):
        """Makes a draft the agent made for the user theirs as it reads, where the review's kind keeps such
        (a PR review's draft for GitHub, the source's accept_draft())."""
        accept = getattr(self.source, 'accept_draft', None)
        if not accept:
            raise Refusal(404, 'The page has no such draft.')
        accept(comment_id)

    def unaccept_draft(self, comment_id):
        """Takes that accept back (the source's unaccept_draft())."""
        unaccept = getattr(self.source, 'unaccept_draft', None)
        if not unaccept:
            raise Refusal(404, 'The page has no such draft.')
        unaccept(comment_id)

    def draft_thread(self, thread_id, answer=None):
        """Turns a conversation with the agent into a draft for GitHub, where the review's kind keeps such (a
        PR review's, the source's draft_thread())."""
        turn = getattr(self.source, 'draft_thread', None)
        if not turn:
            raise Refusal(400, 'Only a review of a PR or a CL keeps drafts.')
        return turn(thread_id, answer)

    def send_now(self):
        """Sends the waiting comments to the command Claude keeps waiting for them (review.py --wait);
        with none waiting, they stay for the session's next message."""
        channel = shared('channel')
        with channel.locked(self.sent):
            comments = self.comments()
            if not comments:
                raise Refusal(409, 'No comment is waiting.')
            if channel.watching(self.sent) != 'wait':
                raise Refusal(409, 'Claude is not waiting for comments now: they go with your next message.')
            self.post(channel)
        return {'sent': len(comments)}

    def post(self, channel):
        """Sends the comments not sent yet, as one ask; returns how many. Under the channel's lock,
        which the caller holds."""
        comments = self.comments()
        if comments:
            channel.append(self.sent, {'comments': comments})
            write_atomic(self.folder / 'comments.json', b'[]')
        return len(comments)

    def threads(self):
        """The comments as the page shows them, each first one with what followed it: the user's
        replies and Claude's answers, the oldest first, and of each of the user's whether Claude has
        it ('draft', 'sent' and not taken, 'taken'). A thread the user resolved is left out."""
        channel = shared('channel')
        handed = {line.get('ask') for line in channel.records(self.folder / 'handed.jsonl')}
        said = [dict(comment, state='taken' if ask.get('id') in handed else 'sent')
                for ask in channel.records(self.sent) for comment in ask.get('comments') or []
                if isinstance(comment, dict) and not comment.get('describe')]
        # The ask for an overview goes the comments' way, and is no thread.
        said += [dict(comment, state='draft') for comment in self.comments()
                 if isinstance(comment, dict) and not comment.get('describe')]
        notes = channel.records(self.folder / 'answers.jsonl')
        threads, firsts = {}, {}
        # The threads its kind adds that take replies here (a PR's drafts for GitHub): a reply under one
        # is of that thread, which listed_threads() then gives it to. The replies under one deleted since
        # stay one thread, by its id, said to be under a removed draft (underRemovedDraft).
        added = self.answered_here()
        for comment in said:
            first = comment.get('thread') or comment.get('id')
            firsts[comment.get('id')] = first
            where = {name: comment.get(name) for name in ('key', 'path', 'side', 'start', 'end', 'quote', 'nth', 'before', 'after', 'anchor', 'anchorSide', 'isFile', 'item', 'folder', 'shown')}
            thread = threads.setdefault(first, {**where, 'id': first, 'entries': []})
            thread['entries'].append({'id': comment.get('id'), 'by': 'user', 'time': comment.get('time'),
                                      'text': comment.get('text'), 'state': comment['state']})
        for note in notes:
            thread = threads.get(firsts.get(note.get('comment')))
            if thread and isinstance(note.get('text'), str):
                thread['entries'].append({'by': 'claude', 'time': note.get('time'), 'text': note['text'],
                                          'change': note.get('change')})
        resolved = {note.get('comment') for note in notes if note.get('resolved')}
        for first, thread in threads.items():
            thread['entries'].sort(key=lambda entry: str(entry.get('time')))
            if first not in added and not any(entry['id'] == first for entry in thread['entries'] if entry['by'] == 'user'):
                thread['underRemovedDraft'] = True
        # Resolved by its id, or, under a removed draft, each reply resolved by its own, as each was its own thread once.
        is_resolved = lambda first, thread: first in resolved or thread.get('underRemovedDraft') and \
            all(entry['id'] in resolved for entry in thread['entries'] if entry['by'] == 'user')
        return [thread for first, thread in threads.items() if not is_resolved(first, thread)]

    def answered_here(self):
        """The threads its kind adds that take replies here, by their ids: a PR's drafts for GitHub, a reply
        under one asking the agent about it (plugins/revisions.py); none of another kind's."""
        return getattr(self.source, 'answered_here', set)()

    def listed_threads(self):
        """The threads the page lists: its own, then those its kind adds (a PR's drafts for GitHub and its
        threads there), each of these with what was said here under it (asked: the user's replies, which ask
        the agent about it, and the agent's answers, as a thread's entries are), apart from its own entries.
        What was asked under a draft of a reply that left the drafts, posted or overtaken on the forge
        (gone_replies()), is of the thread it answered, hidden with it where that is resolved there."""
        own, added = self.threads(), self.source.threads()
        under = {thread['id']: thread for thread in added}
        gone = getattr(self.source, 'gone_replies', dict)()
        for thread in own:
            if thread['id'] in under:
                under[thread['id']]['asked'] = thread['entries']
        for thread in own:
            answered = under.get(gone.get(thread['id']))
            if answered is not None and thread['id'] not in under:
                answered['asked'] = sorted(answered.get('asked', []) + thread['entries'], key=lambda entry: str(entry.get('time')))
                thread['isMoved'] = True
        return [thread for thread in own if thread['id'] not in under and not thread.pop('isMoved', None)] + added

    def standing(self, comment):
        """Where a comment's lines stand now, {start, end, isGone}, for the lists, which name those of files
        the page has no text of, with isUntold where nothing tells (standing_place()); None where they stand
        as it was made, for one on no lines, one the forge's side placed already (its own threads, isPlaced,
        isGone), and one on a text not at hand."""
        if (not comment.get('key') or comment.get('isFile') or any(comment.get(name) for name in ('origin', 'isPlaced', 'isGone'))
                or not all(isinstance(comment.get(name), int) for name in ('start', 'end'))):
            return None
        # One on the accepted text stands on the file as it is, which the page shows (onShownText() in page.js).
        side = 'disk' if comment.get('side') == 'base' and not comment.get('anchorSide') else comment.get('side')
        file = read_json(self.record / 'files' / f"{comment['key']}.json")
        if isinstance(file, dict) and file.get('path'):
            place = None if file.get('link') else self.places(comment['key'], file).get(side)
        else:
            # A file the review has no change in, or no more: as it is on disk, where its comments are on that.
            place = pathlib.Path(comment['path']) if side == 'disk' and comment.get('path') and not self.source.delivery() else None
        place_signature = signature(place) if place else '-'
        if place_signature == '-':
            return None
        found = standing_in(str(place), place_signature, *(comment.get(name) for name in found_by))
        if not found or found == (comment['start'], comment['end'], False, False):
            return None
        *place, is_untold = found
        return {**dict(zip(('start', 'end', 'isGone'), place)), **({'isUntold': True} if is_untold else {})}

    def resolve(self, thread_id):
        """Takes a thread off the page; the log keeps what was said in it."""
        if not any(thread['id'] == thread_id for thread in self.threads()):
            raise Refusal(404, 'No such thread.')
        channel = shared('channel')
        with channel.locked(self.sent):
            channel.add_line(self.folder / 'answers.jsonl', {'comment': thread_id, 'time': now(), 'resolved': True})

    def answer(self, comment_id, text, change=None):
        """Puts Claude's answer under a comment that was sent to it, with the change made in answer,
        {key, path, line}, if one was; says whether the comment is this record's."""
        channel = shared('channel')
        with channel.locked(self.sent):
            sent = [comment.get('id') for ask in channel.records(self.sent) for comment in ask.get('comments') or []
                    if isinstance(comment, dict)]
            if comment_id not in sent:
                return False
            note = {'comment': comment_id, 'time': now(), 'text': text}
            # The file as the record names it, if it does under the path's other spelling.
            for path in (change['path'], os.path.realpath(change['path'])) if change else ():
                if (self.record / 'files' / f'{key(path)}.json').exists():
                    change = dict(change, key=key(path), path=path)
                    break
            channel.add_line(self.folder / 'answers.jsonl', dict(note, change=change) if change else note)
        return True

    # The overview Claude writes of the changes when the user asks: items by purpose, each with the
    # blocks of code it is made of. A block is lines of a file on one side (disk: the file as it is;
    # orig: as it was before), kept with the lines it named, so they are found again when lines above
    # them move, and marked stale when they are gone.

    def describe(self, what=None):
        """Asks Claude for the overview: an ask among the comments, sent at once while Claude's
        command waits, else with the session's next message. With what, for what the review's kind has
        written beside it: a PR review's text ('text')."""
        if what is not None and (what != 'text' or not getattr(self.source, 'outline_extra', dict)()):
            raise Refusal(400, 'Only a PR review has a text of its own to ask for.')
        channel = shared('channel')
        with channel.locked(self.sent):
            if not any(map(asked_for(what), self.comments())):
                ask = {'id': f'{time.time_ns():x}', 'time': now(), 'describe': True, **({'what': what} if what else {})}
                write_atomic(self.folder / 'comments.json', json.dumps(self.comments() + [ask], indent=1).encode())
            if channel.watching(self.sent) == 'wait':
                self.post(channel)
        return {'asked': self.asked_state(what)}

    def needs_overview(self):
        """Whether the work's changes have a part no overview covers: none written yet while the work has
        changes, or changes no block of it touches; never while an ask for one waits."""
        if self.asked_state():
            return False
        shown = self.outline_shown()
        if shown['time'] is None:
            return any(file['all'] and not file['isOther'] and not file['isGenerated'] for file in self.listing()['files'])
        # One kept with the session's edited: asked anew once they made it old, not for the changes its
        # writer left out, at each look. A git review's, or one kept before: for those too.
        outline = read_json(self.folder / 'outline.json', {})
        is_kept_with_edits = self.source.keeps_outline_with_edits and isinstance(outline, dict) and 'edited' in outline
        return shown['isOld'] or bool(shown['uncovered']) and not is_kept_with_edits

    def agent(self):
        """Whom the page names as the one its comments go to and its answers come from: the session's
        agent (Claude, Codex, OpenCode), as the recorder keeps it; a git review's, that of the session its comments
        reach; Claude where nothing says."""
        session = self.reached_session()
        info = read_json(store / session / 'session.json', {}) if re.fullmatch(r'[\w-]+', session) else {}
        return (info.get('agent') if isinstance(info, dict) else None) or 'Claude'

    def edited(self):
        """When the session's own edits last changed its work, as the recorder keeps it; '' before any."""
        return (read_bytes(self.record / 'edited') or b'').decode()

    def describe_by_fork(self):
        """Asks for the overview by a question over the session's own conversation, which the Claude Code
        mod asks as a fork with no tools: the ask, the page's Describe where one waits, is logged as sent and
        handed over at once, so the page says Claude writes it and nothing hands it over again. Returns the
        question: how to write it, the items of the one written before, to keep those that still hold, and
        the changes, numbered."""
        channel = shared('channel')
        with channel.locked(self.sent):
            # The page's Describe, waiting to go with the next message: the fork answers it now.
            comments = self.comments()
            drafted = [comment for comment in comments if comment.get('describe')]
            if drafted:
                write_atomic(self.folder / 'comments.json',
                             json.dumps([comment for comment in comments if not comment.get('describe')], indent=1).encode())
            ask = channel.append(self.sent, {'comments': drafted or [{'id': f'{time.time_ns():x}', 'time': now(), 'describe': True}]})
            channel.mark(self.sent, [ask], 'fork')
            # The work the fork describes: an edit of the session's while it writes makes its overview old.
            write_atomic(self.folder / 'asked-edited', self.edited().encode())
            # The files as the fork reads them: an update of what it writes is asked about the changes since.
            write_atomic(self.folder / 'asked-seen', json.dumps(self.texts_seen()).encode())
        outline = read_json(self.folder / 'outline.json', {})
        outline = outline if isinstance(outline, dict) else {}
        titles = [item.get('title') for item in outline.get('items') or []]
        changes = self.source.changes_named()
        # Asked by itself, of one that saw the files: an update, the changes since and the items it had, which it
        # keeps by their numbers. The user's Describe: the whole anew.
        # With it, the commit message of the changes, for the page's Commit.
        commit = self.commit_asked()
        commit = f'\n\n{commit}' if commit else ''
        if not drafted and titles and isinstance(outline.get('seen'), dict):
            items = self.outline_shown(is_whole=True)['items']
            return outline_update_asked(changes, items) + commit + '\n\n' + self.changes_since(outline['seen'])
        return (outline_asked(changes, self.source, self.session, titles, is_forked=True, is_users=bool(drafted)) + commit +
                '\n\n' + self.changes_shown())

    def drop_ask(self):
        """The last ask for an overview, taken by a fork that brought none: it waits no more."""
        channel = shared('channel')
        asks = [ask for ask in channel.records(self.sent) for comment in ask.get('comments') or []
                if isinstance(comment, dict) and comment.get('describe')]
        if asks:
            channel.add_line(self.folder / 'handed.jsonl', {'ask': asks[-1].get('id'), 'time': channel.stamp(), 'dropped': True})
        (self.folder / 'asked-edited').unlink(missing_ok=True)
        (self.folder / 'asked-seen').unlink(missing_ok=True)

    def scope(self):
        """What the review is scoped to (review/scope.json, --scope, --docs): (its paths, a set, or None for
        all; whether to its docs alone). A session's paths are files, a patch of its work; a git review's,
        files or folders."""
        kept = read_json(self.folder / 'scope.json', None)
        kept = kept if isinstance(kept, dict) else {}
        paths = kept.get('paths')
        return set(paths) if isinstance(paths, list) and paths else None, kept.get('docs') is True

    def in_scope(self, listed, paths, is_docs, top):
        """Whether a file of the listing is in the scope: at a path of it or in a folder of it, a moved one by
        either of its places; and, scoped to docs, a Markdown file or a file of a ReSpec spec."""
        places = [place for place in (listed['path'], listed['movedFrom']) if place]
        if paths and not any(place in paths or any(place.startswith(f'{path}/') for path in paths) for place in places):
            return False
        return not is_docs or is_rendered(listed['path']) or bool(spec_index(listed['path'], top, self.spec_commits()))

    def commit_files(self):
        """The session's work files a commit takes once they are reviewed, by the git work tree each is in:
        {top: [(listed, why, hash)]}, each a file with a change, not the agents' own, whose text is not HEAD's
        (a moved one always); why it is left out of a commit now, if it is (still_to_review, or edited
        elsewhere), else None; the hash of its text as it reads."""
        trees = {}
        for listed in self.listing()['files']:
            # Committed as it reads: nothing to commit, nor to say of it.
            if listed['isOther'] or not listed['all'] or listed['isCommitted']:
                continue
            top = repository_top(existing_folder(listed['path']))
            if not top:
                continue
            entries = trees.setdefault(top, [])
            file = self.file(listed['key'])
            place = self.places(listed['key'], file)['disk']
            hashed = self.disk_hash(file, place, signature(place))
            why = (still_to_review if listed['pending'] else
                   edited_elsewhere if listed.get('isEditedElsewhere') else None)
            entries.append((listed, why, hashed))
        return trees

    def commit_plan(self):
        """What Commit on the page takes, by the git work tree each file is in: the session's work files with
        nothing pending and a text other than HEAD's, to commit (a moved file with its old place); the ones
        left out, each with why; the branch, and the one a push goes to (None with no upstream); and the
        message drafted for just those files as they read (review/commit-draft.json), with the overview or
        as the page asked; else one drafted of some of them, or as they read before, isDraftOld, which the page
        shows at once while it asks for a new one. drafter: who drafts the message the page asks for, the session's agent while its
        Claude Code mod runs and a work tree has files of the session's alone to draft it of, else None; isDrafting: an ask of the page's waits for it
        (review/commit-ask.json), commit_draft_seconds at most; failedDraft: why the last ask brought no
        draft, once it waits no more for one, else None.
        Of a git review, the work tree's files whose changes are all accepted, whoever made them, in its scope;
        their message is drafted by the mod of the session that ran the review (its owner), as it drafts its
        own's. A review with nothing to commit (two revisions') has an empty plan."""
        if not self.source.can_commit:
            return {'asked': None, 'drafter': None, 'trees': [], 'isDrafting': False, 'failedDraft': None}
        draft = read_json(self.folder / 'commit-draft.json', {}) or {}
        trees = []
        for top, entries in self.commit_files().items():
            shown = [{'path': listed['path'], 'movedFrom': listed['movedFrom'], 'isNew': listed['isNew'],
                      'isGone': listed['isGone'], 'all': listed['all'], 'why': why} for listed, why, _ in entries]
            files = [{key: value for key, value in file.items() if key != 'why'} for file in shown if not file['why']]
            left = [file for file in shown if file['why']]
            if not files and not left:
                continue
            covered = {listed['key']: hashed for listed, why, hashed in entries if not why}
            message = (draft.get('messages') or {}).get(top)
            drafted = (draft.get('covers') or {}).get(top) or {}
            is_covered = bool(files) and drafted == covered
            # A draft of other files or texts (some accepted since, or edited), if of any of these: shown at
            # once all the same, while a new one is drafted.
            is_old = bool(files and message) and not is_covered and bool(set(drafted) & set(covered))
            trees.append({'top': top, 'files': files, 'left': left,
                          'branch': (git(top, 'rev-parse', '--abbrev-ref', 'HEAD') or b'').decode().strip(),
                          'upstream': (git(top, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}') or b'').decode().strip() or None,
                          'draft': message if is_covered or is_old else None, 'isDraftOld': is_old})
        asked = read_json(self.folder / 'commit-ask.json', {}) or {}
        # Files edited elsewhere alone: a draft would be of no file of the session's.
        drafter = self.agent() if shared('channel').mod_state(self.reached_session()) and any(tree['files'] for tree in trees) else None
        is_waiting = bool(drafter and asked.get('time') and str(draft.get('answered') or '') < asked['time'])
        failed = None
        if is_waiting:
            try:
                waited = time.time() - datetime.datetime.fromisoformat(asked['time']).timestamp()
            except (TypeError, ValueError):
                waited = commit_draft_seconds
            failed = asked.get('failed') or (f'no answer in {commit_draft_seconds // 60} minutes'
                                             if waited >= commit_draft_seconds else None)
        return {'asked': asked.get('time'), 'drafter': drafter, 'trees': trees,
                'isDrafting': is_waiting and not failed, 'failedDraft': failed}

    def ask_commit(self, is_redrafted=False):
        """The page's Commit opened, or its Redraft: a message is asked for, where no draft is of the files to
        commit as they read, or anew (is_redrafted), which the Claude Code mod drafts by a fork of the session
        (--ask-commit, --commit-message); nothing is asked with no mod to draft it. A git review's ask is named
        in its owner's record too (review/git-commit-asks.json), where that session's mod looks, and drafts it
        with --session naming the review. Returns the plan."""
        plan = self.commit_plan()
        if plan['drafter'] and (is_redrafted or any(tree['files'] and (not tree['draft'] or tree['isDraftOld']) for tree in plan['trees'])):
            moment = now()
            write_atomic(self.folder / 'commit-ask.json', json.dumps({'time': moment}).encode())
            self.source.note_commit_ask(moment)
            plan = self.commit_plan()
        return plan

    def commit_question(self):
        """The question that drafts the commit messages while the page's ask waits, of each work tree with
        files to commit: its recent subjects, for their style, its files, and the overview; None with none."""
        asked = read_json(self.folder / 'commit-ask.json', {}) or {}
        draft = read_json(self.folder / 'commit-draft.json', {}) or {}
        if not asked.get('time') or asked.get('failed') or str(draft.get('answered') or '') >= asked['time']:
            return None
        trees = [tree for tree in self.commit_plan()['trees'] if tree['files']]
        if not trees:
            return None
        whose = self.source.whose_changes
        out = [f'The user is about to commit, from the redpen review page, {whose} in each git work tree below. Draft '
               f'the commit message of each {commit_style} Answer with JSON alone, no words and no fence around it: '
               '{"<work tree>": "<message>"}.', *commit_trees_told(trees)]
        items = self.outline_shown(is_whole=True)['items']
        if items:
            out += ['', 'The overview of the changes:', *(f"- {item['title']}: {item['text']}" for item in items)]
        # The patch itself: the message says what the commit does, not what the overview said of it.
        keys = {listed['key'] for entries in self.commit_files().values() for listed, why, _ in entries if not why}
        out += ['', 'The changes to commit, by file, each changed stretch with the lines around it; a line starts with '
                '+ (added), - (taken away) or neither:', self.changes_shown(keys)]
        return '\n'.join(out)

    def set_commit_draft(self, data):
        """Keeps the drafted commit messages, {work tree: message}, for the page's Commit, each of the files to
        commit there as they read now; the page's ask is answered."""
        if not isinstance(data, dict) or not data or not all(isinstance(v, str) and v.strip() for v in data.values()):
            raise Refusal(400, 'The draft is JSON: {"<work tree>": "<message>"}.')
        covers = {top: {listed['key']: hashed for listed, why, hashed in entries if not why}
                  for top, entries in self.commit_files().items()}
        unknown = {top for top in data if not covers.get(top)}
        if unknown:
            raise Refusal(400, "No work tree of the session's to commit there: " + ', '.join(sorted(unknown)))
        asked = read_json(self.folder / 'commit-ask.json', {}) or {}
        self.keep_commit_draft(data, covers, asked.get('time'))

    def fail_commit_draft(self, why):
        """The mod's fork brought no commit message for the page's ask (it failed, or its answer was
        refused): the ask waits no more, the page says why, and the mod does not ask the fork again."""
        asked = read_json(self.folder / 'commit-ask.json', {}) or {}
        if asked.get('time'):
            write_atomic(self.folder / 'commit-ask.json', json.dumps({**asked, 'failed': why.strip() or 'no draft'}).encode())

    def keep_overview_commit(self, messages, seen):
        """The commit messages the overview's answer drafted, {work tree: message}, each kept for the files a
        commit takes there once they are reviewed, as the fork saw them (seen, by key; else as they read):
        the page's Commit shows one at once while it commits just those. A message of no such work tree, or
        no text, is left out unsaid: the overview is kept whatever its draft."""
        if not isinstance(messages, dict):
            return
        covers = {top: {listed['key']: (seen or {}).get(listed['key'], hashed) for listed, why, hashed in entries
                        if why in (None, still_to_review)} for top, entries in self.commit_files().items()}
        drafted = {top: message for top, message in messages.items()
                   if isinstance(message, str) and message.strip() and covers.get(top)}
        if drafted:
            self.keep_commit_draft(drafted, covers, None)

    def keep_commit_draft(self, messages, covers, answered):
        """Writes the messages, by work tree, with the files each is of (covers); answered, the time of the
        page's ask they answer, else the last one answered."""
        draft = read_json(self.folder / 'commit-draft.json', {}) or {}
        write_atomic(self.folder / 'commit-draft.json', json.dumps({
            'answered': answered or draft.get('answered'),
            'messages': {**(draft.get('messages') or {}), **{top: message.strip() for top, message in messages.items()}},
            'covers': {**(draft.get('covers') or {}), **{top: covers[top] for top in messages}},
        }, indent=1).encode())

    def commit(self, top, paths, message, is_pushed=False, lock=None):
        """The user's Commit on the page: commits in the work tree top the files named, as they read, with the
        message; only files the plan has to commit there, or leaves out as edited elsewhere, which the user
        ticked to commit whole, others' changes with them (a moved file's old place with it), and only them,
        whatever else is staged (git commit -- <paths>); then, is_pushed, pushes the branch. A commit git
        refuses (a hook, say) leaves staged no more than was. Returns the commit and what the push said.
        The records are read and written under the lock, the server's (page_commit()); git commits and pushes
        outside it, a commit at a time (commit_turn): a commit's hooks may take a while, and no other
        request waits on them, of this review or another."""
        lock = lock or threading.Lock()
        with lock:
            tree = next((tree for tree in self.commit_plan()['trees'] if tree['top'] == top), None)
            committable = (tree['files'] + [left for left in tree['left'] if left['why'] == edited_elsewhere]) if tree else []
            if not committable:
                raise Refusal(409, self.source.nothing_to_commit)
            if not isinstance(paths, list) or not paths or not set(paths) <= {file['path'] for file in committable}:
                raise Refusal(409, 'Those are not the files the page showed to commit: open Commit again.')
            if not isinstance(message, str) or not message.strip():
                raise Refusal(400, 'The commit has no message.')
        moved = {file['path']: file['movedFrom'] for file in committable if file['movedFrom']}
        names = [os.path.relpath(place, top) for path in paths for place in [path, *([moved[path]] if path in moved else [])]]
        with commit_turn:
            staged = set((git(top, 'diff', '--cached', '--name-only', '-z', '--', *names) or b'').decode().split('\0'))
            for args in (['add', '-A', '--', *names], ['commit', '-q', '-m', message.strip(), '--', *names]):
                ran = subprocess.run(['git', '-C', top, *args], capture_output=True, text=True)
                if ran.returncode:
                    unstaged = [name for name in names if name not in staged]
                    if unstaged:
                        subprocess.run(['git', '-C', top, 'reset', '-q', '--', *unstaged], capture_output=True)
                    raise Refusal(409, f"git {args[0]} failed: {(ran.stderr or ran.stdout).strip()[-2000:]}")
            result = {'commit': (git(top, 'rev-parse', '--short=10', 'HEAD') or b'').decode().strip(),
                      'subject': message.strip().split('\n')[0]}
        with lock:
            # A git review against HEAD follows it at once: what the commit took leaves it. Read anew: a
            # poll that saw HEAD move may have carried it over already.
            Review(self.session).source.after_commit()
            # Its message is spent: the work tree's next commit is of other changes.
            draft = read_json(self.folder / 'commit-draft.json', {}) or {}
            if top in (draft.get('messages') or {}):
                write_atomic(self.folder / 'commit-draft.json', json.dumps({
                    **draft, 'messages': {t: m for t, m in draft['messages'].items() if t != top},
                    'covers': {t: c for t, c in (draft.get('covers') or {}).items() if t != top}}, indent=1).encode())
            # What the commit took of files with nothing pending was accepted: a kind that carries it on to a
            # later review hears of it (plugins/gdocs.py: accept once along gdocsync's chain).
            accepted = {file['path'] for file in tree['files']}
            for kind in kinds():
                if hasattr(kind, 'committed'):
                    kind.committed(top, [os.path.relpath(path, top) for path in paths if path in accepted])
        if is_pushed:
            try:
                ran = subprocess.run(['git', '-C', top, 'push'], capture_output=True, text=True, timeout=push_seconds)
                result.update(pushed=ran.returncode == 0, push=(ran.stderr or ran.stdout).strip()[-2000:])
            except subprocess.TimeoutExpired:
                result.update(pushed=False, push=f'git push took more than {push_seconds} s, and was stopped.')
        return result

    def texts_seen(self, is_kept=True):
        """What an overview is written of: each work file's text as it reads now, by its hash and key; is_kept,
        the texts kept among the blobs too, as an update of the overview is asked about the changes since
        (changes_since()), else only hashed, the latest hashes remembered."""
        seen = {}
        for listed in self.listing()['files']:
            if listed['all'] and not listed['isOther'] and not listed['isGenerated']:
                file = self.file(listed['key'])
                place = self.places(listed['key'], file)['disk']
                seen[listed['key']] = (self.kept(self.read(file, 'disk', place)) if is_kept else
                                       self.disk_hash(file, place, signature(place)))
        return seen

    def follow_seen(self, key, was, data):
        """The review wrote the file's text (Reject, Undo): the overview saw that write's, if it saw the text
        before it, so the page's own writes leave it as new as it was."""
        outline = read_json(self.folder / 'outline.json', None)
        seen = outline.get('seen') if isinstance(outline, dict) else None
        if isinstance(seen, dict) and seen.get(key) == was:
            seen[key] = self.kept(data)
            write_atomic(self.folder / 'outline.json', json.dumps(outline, indent=1).encode())

    def changes_since(self, seen):
        """The work's changes since an overview saw it (seen, as texts_seen() keeps it), as changes_shown()
        shows them: of a file whose text is not the one seen, the stretches changed since, their lines taken
        away with no number; a file it saw no change of, its changes whole, numbered as changes_shown()
        numbers them; and the files it saw changed that have no change now."""
        out, left, listed_keys, size = [], [], set(), 0
        for file in self.listing()['files']:
            if not file['all'] or file['isOther'] or file['isGenerated']:
                continue
            listed_keys.add(file['key'])
            record = self.file(file['key'])
            disk = self.read(record, 'disk', self.places(file['key'], record)['disk'])
            if seen.get(file['key']) == sha(disk):
                continue
            if size > shown_change_chars:
                left.append(file['path'])
                continue
            lines = self.lines_of(file['key'])
            was = read_bytes(self.folder / 'blobs' / str(seen.get(file['key'])))
            was_lines = None if was is None else was.decode(errors='replace').split('\n')
            if lines['disk'] is None or (was_lines or lines['orig']) is None:
                part = [f"=== {file['path']}: no text to show by lines (a link, binary, or too long)"]
            else:
                state = ' (deleted)' if file['isGone'] else '' if was_lines is not None else ' (new)' if file['isNew'] else ' (changed before too)'
                part = [f"=== {file['path']}{state}"]
                matcher = difflib.SequenceMatcher(None, was_lines or lines['orig'], lines['disk'], autojunk=False)
                for group in matcher.get_grouped_opcodes(3):
                    part.append('@@')
                    for tag, a1, a2, b1, b2 in group:
                        if tag == 'equal':
                            part += [f'  {b + 1} | {shown_line(lines["disk"][b])}' for b in range(b1, b2)]
                            continue
                        part += [f'- {"" if was_lines is not None else f"({a + 1}) "}| {shown_line((was_lines or lines["orig"])[a])}'
                                 for a in range(a1, a2)]
                        part += [f'+ {b + 1} | {shown_line(lines["disk"][b])}' for b in range(b1, b2)]
            size += sum(len(line) + 1 for line in part)
            out += part
        for gone in sorted(set(seen) - listed_keys):
            try:
                out.append(f"=== {self.file(gone)['path']}: no change left in it")
            except Refusal:
                continue
        if left:
            out.append('=== Not shown, past what the question holds: ' + ', '.join(left))
        return '\n'.join(out) or '(No file changed since: keep the items that still hold.)'

    def changes_shown(self, keys=None):
        """The work's changes as a model with no tools reads them: by file, each changed stretch with the
        lines around it, each line marked + (added), - (taken away) or neither, and numbered in the file as
        it is now, or, in brackets, as it was; past shown_change_chars, the files left are only named. keys:
        of those files alone."""
        out, left = [], []
        size = 0
        for file in self.listing()['files']:
            if not file['all'] or file['isOther'] or file['isGenerated'] or keys is not None and file['key'] not in keys:
                continue
            if size > shown_change_chars:
                left.append(file['path'])
                continue
            moved = f" (moved from {file['movedFrom']})" if file.get('movedFrom') else ''
            lines = self.lines_of(file['key'])
            if lines['orig'] is None or lines['disk'] is None:
                part = [f"=== {file['path']}{moved}: no text to show by lines (a link, binary, or too long)"]
            else:
                part = [f"=== {file['path']}{moved}" + (' (new)' if file['isNew'] else ' (deleted)' if file['isGone'] else '')]
                matcher = difflib.SequenceMatcher(None, lines['orig'], lines['disk'], autojunk=False)
                for group in matcher.get_grouped_opcodes(3):
                    part.append('@@')
                    for tag, a1, a2, b1, b2 in group:
                        if tag == 'equal':
                            part += [f'  {b + 1} | {shown_line(lines["disk"][b])}' for b in range(b1, b2)]
                            continue
                        part += [f'- ({a + 1}) | {shown_line(lines["orig"][a])}' for a in range(a1, a2)]
                        part += [f'+ {b + 1} | {shown_line(lines["disk"][b])}' for b in range(b1, b2)]
            size += sum(len(line) + 1 for line in part)
            out += part
        if left:
            out.append('=== Not shown, past what the question holds: ' + ', '.join(left))
        return '\n'.join(out)

    def asked_state(self, what=None):
        """Where the last ask for an overview is: 'draft', to go with the next message; 'sent', not
        taken yet; 'taken', Claude writes it; None, answered, dropped or never asked. With what, the last
        ask for what the review's kind has written beside the overview ('text': a PR review's text)."""
        is_asked = asked_for(what)
        if any(is_asked(comment) for comment in self.comments()):
            return 'draft'
        channel = shared('channel')
        asks = [(ask, comment) for ask in channel.records(self.sent) for comment in ask.get('comments') or []
                if is_asked(comment)]
        if not asks:
            return None
        # By the ask's own time, which now() wrote, as it writes the overview's; the log's is local.
        last, asked = asks[-1]
        written = self.source.review_text() if what else read_json(self.folder / 'outline.json', {})
        if isinstance(written, dict) and str(written.get('time') or '') >= str(asked.get('time') or ''):
            return None
        handed = [line for line in channel.records(self.folder / 'handed.jsonl') if line.get('ask') == last.get('id')]
        if any(line.get('dropped') for line in handed):
            return None
        taken = handed[0] if handed else None
        if not taken:
            return 'sent'
        try:
            taken_at = time.mktime(time.strptime(str(taken.get('time')), '%Y-%m-%dT%H:%M:%S'))
        except ValueError:
            return 'taken'
        return 'taken' if time.time() - taken_at < taken_minutes * 60 else None

    def lines_of(self, key):
        """The file's three texts as lines, split as spliced() splits them: a missing text has none of
        its own, [''], and one that is no text (a link, binary, or past what is counted) is None. A moved
        file's at its new place, its orig the old place's."""
        file = self.file(key)
        places = self.places(key, file)
        moved = self.move_of(key)
        if moved:
            places = self.moved_places(places, self.places(*moved))
        lines = {}
        for name, place in places.items():
            data = None if file.get('link') else self.read(file, name, place)
            try:
                is_text = not file.get('link') and (data is None or len(data) <= counted_bytes)
                lines[name] = (data or b'').decode().split('\n') if is_text else None
            except UnicodeDecodeError:
                lines[name] = None
        return lines

    def set_outline(self, data):
        """Keeps Claude's overview, each block's lines read from its file as it is now; refuses one that
        names a file the review does not have, or lines its file does not have, saying which. An update
        (keep, as outline_update_asked() asks for it) keeps the items of the one before that keep numbers,
        as they are, each new item in the place of the one it replaces, else after them all. A PR review's
        text (body) is kept first, with the overview or alone (set_review_text())."""
        if isinstance(data, dict) and data.get('body') is not None:
            shown = self.set_review_text(data['body'])
            if 'items' not in data and 'keep' not in data:
                return shown
        items = data.get('items') if isinstance(data, dict) else None
        keep = data.get('keep') if isinstance(data, dict) else None
        before = (read_json(self.folder / 'outline.json', {}) or {}).get('items') or [] if keep is not None else []
        if keep is not None and (not isinstance(keep, list) or
                                 not all(isinstance(n, int) and 0 <= n < len(before) for n in keep)):
            raise Refusal(400, f'keep lists the numbers of the items before that still hold, 0 to {len(before) - 1}.')
        if not isinstance(items, list) or not items and keep is None:
            raise Refusal(400, 'The overview has no items: {"items": [{"title", "text", "blocks": [...]}]}.')
        if len(items) > outline_items:
            raise Refusal(400, f'The overview has {len(items)} items: at most {outline_items}.')
        problems, kept_items, replaced = [], [], []
        for n, item in enumerate(items, 1):
            if not isinstance(item, dict) or not isinstance(item.get('title'), str) or not item['title'].strip():
                problems.append(f'Item {n} has no title.')
                continue
            place = item.get('replaces') if keep is not None else None
            if place is not None and (not isinstance(place, int) or not 0 <= place < len(before) or place in keep
                                      or place in replaced):
                problems.append(f'Item {n}: replaces names an item before, by its number, that keep leaves out, once.')
                continue
            blocks = []
            for m, block in enumerate(item.get('blocks') or [], 1):
                where = f'Item {n}, block {m}'
                if not isinstance(block, dict) or not isinstance(block.get('path'), str):
                    problems.append(f'{where} names no path.')
                    continue
                path = os.path.abspath(block['path'])
                found = next((key(p) for p in (path, os.path.realpath(path))
                              if (self.record / 'files' / f'{key(p)}.json').exists()), None)
                side = block.get('side') or 'disk'
                if not found:
                    problems.append(f"{where}: {path} is not among the review's files.")
                    continue
                if side not in ('disk', 'orig'):
                    problems.append(f'{where}: side is "disk" (the file as it is) or "orig" (as it was).')
                    continue
                kept = {'key': found, 'path': self.file(found)['path'], 'side': side,
                        'note': str(block.get('note') or '').strip()[:300]}
                if block.get('start') is not None or block.get('end') is not None:
                    try:
                        start, end = int(block['start']), int(block['end'] if block.get('end') is not None else block['start'])
                    except (KeyError, TypeError, ValueError):
                        problems.append(f'{where}: start and end are line numbers.')
                        continue
                    lines = self.lines_of(found)[side]
                    if lines is None:
                        problems.append(f'{where}: {path} is no text the page shows by lines; leave out start and end.')
                        continue
                    if not 1 <= start <= end <= len(lines):
                        problems.append(f'{where}: {path} has no lines {start}-{end}{" as it was" if side == "orig" else ""}: it has {len(lines)}.')
                        continue
                    kept.update(start=start, end=end, quote='\n'.join(lines[start - 1:end]))
                blocks.append(kept)
            kept_items.append({'title': item['title'].strip()[:160], 'text': str(item.get('text') or '').strip()[:1200],
                               'blocks': blocks})
            replaced.append(place)
        if keep is not None:
            # The items before, kept or replaced, in their order; then the new ones.
            by_place = {place: item for item, place in zip(kept_items, replaced) if place is not None}
            kept_items = ([before[n] if n in keep else by_place[n] for n in range(len(before)) if n in keep or n in by_place] +
                          [item for item, place in zip(kept_items, replaced) if place is None])
            if len(kept_items) > outline_items:
                problems.append(f'The overview has {len(kept_items)} items: at most {outline_items}.')
        count = sum(len(item['blocks']) for item in kept_items)
        if count > outline_blocks:
            problems.append(f'The overview has {count} blocks: at most {outline_blocks}.')
        if problems:
            raise Refusal(400, 'The overview was not kept:\n' + '\n'.join(problems))
        channel = shared('channel')
        with channel.locked(self.sent):
            # The work as it was when the fork was asked, else as it is: what the session last changed, and
            # each file's text, which an update of it is asked about the changes since (changes_since()).
            asked_edited, asked_seen = self.folder / 'asked-edited', self.folder / 'asked-seen'
            edited, seen = read_bytes(asked_edited), read_json(asked_seen)
            write_atomic(self.folder / 'outline.json', json.dumps({
                'time': now(), 'edited': self.edited() if edited is None else edited.decode(),
                'seen': seen or self.texts_seen(), 'items': kept_items,
            }, indent=1).encode())
            asked_edited.unlink(missing_ok=True)
            asked_seen.unlink(missing_ok=True)
            self.ask_answered(channel)
        # With it, the commit message of the changes, for the page's Commit.
        if self.source.drafts_with_overview:
            self.keep_overview_commit(data.get('commit'), seen)
        return self.outline_shown()

    def ask_answered(self, channel, what=None):
        """An ask for the overview still waiting (with what, for what the review's kind has written beside
        it) is answered: it goes, and is not told again. Under the channel's lock, which the caller holds."""
        is_asked = asked_for(what)
        left = [comment for comment in self.comments() if not is_asked(comment)]
        if len(left) != len(self.comments()):
            write_atomic(self.folder / 'comments.json', json.dumps(left, indent=1).encode())
        answered = [ask for ask in channel.waiting(self.sent) if ask.get('comments') and all(map(is_asked, ask['comments']))]
        if answered:
            channel.mark(self.sent, answered, 'outline')

    def set_review_text(self, body, by='claude'):
        """Keeps the text of a PR's review, which its kind has beside the overview (plugins/revisions.py):
        Claude's, which answers the page's ask for it, or as the user left it on the page (by 'user').
        Claude's does not replace the user's, unless they asked for a new one since."""
        keep = getattr(self.source, 'set_review_text', None)
        if not keep or not self.source.outline_extra():
            raise Refusal(400, 'Only a PR review has a text of its own: an overview is {"items": [...]}.')
        if not isinstance(body, str):
            raise Refusal(400, 'The review\'s text is a string: {"body": "<Markdown>"}.')
        channel = shared('channel')
        with channel.locked(self.sent):
            if by != 'user' and (self.source.review_text() or {}).get('by') == 'user' and not self.asked_state('text'):
                raise Refusal(409, "The user edited the review's text on the page, and asked for no new one since: "
                                   'theirs is kept. Write again on the page asks for one.')
            keep(body, by)
            self.ask_answered(channel, 'text')
        return self.outline_shown()

    def outline_shown(self, is_whole=False):
        """The overview as the page shows it: each block where its lines are now and what is left of
        it to review ('pending', 'accepted', 'unchanged', 'stale': its lines are gone), each item's
        pending blocks counted; the changes no block touches; and where an ask for it is. One the session's
        edits made old has no items: it would pass for one of the changes since (isOld)."""
        # isAskedAtTurnEnd: a session's is asked for anew as a turn that edited ends, by Claude Code's mod alone;
        # a git review's, and another agent's session's, on Describe.
        # What its kind shows with it, in the same drawer: a PR review's text (review).
        shown = {'asked': self.asked_state(), 'time': None, 'isOld': False,
                 'isAskedAtTurnEnd': self.source.asks_at_turn_end and self.agent() == 'Claude',
                 'items': [], 'uncovered': [], **getattr(self.source, 'outline_extra', dict)()}
        outline = read_json(self.folder / 'outline.json', None)
        if not isinstance(outline, dict):
            return shown
        if not is_whole and self.source.is_outline_old(outline):
            return {**shown, 'time': outline.get('time'), 'isOld': True}
        listed = {file['key']: file for file in self.listing()['files']}
        # A moved file's blocks may name its old place: they are the file's at its new one.
        owner = {key(file['movedFrom']): file['key'] for file in listed.values() if file.get('movedFrom')}
        facts = {}

        def facts_of(file_key):
            if file_key not in facts:
                try:
                    lines = self.lines_of(file_key)
                except Refusal:
                    lines = {'orig': None, 'base': None, 'disk': None}
                compared = lambda a, b: changes_between(lines[a], lines[b]) if None not in (lines[a], lines[b]) else None
                facts[file_key] = (lines, compared('base', 'disk'), compared('orig', 'disk'))
            return facts[file_key]

        def state_of(block, file_key):
            file = listed.get(file_key)
            whole = 'pending' if file and file['pending'] else 'accepted' if file and file['all'] else 'unchanged'
            if block.get('start') is None:
                return whole, None
            lines, pending, changed = facts_of(file_key)
            span = located(lines[block['side']], block) if lines[block['side']] is not None else None
            if span is None:
                return 'stale', None
            # Lines taken away: the file's state; the file as it is: its own lines'.
            if block['side'] == 'orig' or pending is None or changed is None:
                return whole, span
            if any(touches((b1, b2), *span) for _, _, _, b1, b2 in pending):
                return 'pending', span
            if any(touches((b1, b2), *span) for _, _, _, b1, b2 in changed):
                return 'accepted', span
            return 'unchanged', span

        covers = {}
        for item in outline.get('items') or []:
            blocks = []
            for block in item.get('blocks') or []:
                file_key = owner.get(block['key'], block['key'])
                state, span = state_of(block, file_key)
                blocks.append({'key': file_key, 'path': block['path'], 'side': block['side'], 'note': block.get('note') or '',
                               'start': span[0] if span else block.get('start'), 'end': span[1] if span else block.get('end'),
                               'isFile': block.get('start') is None, 'state': state})
                if block.get('start') is None:
                    covers.setdefault(file_key, []).append(('file', None))
                elif span:
                    covers.setdefault(file_key, []).append((block['side'], span))
            shown['items'].append({'title': item.get('title') or '', 'text': item.get('text') or '', 'blocks': blocks,
                                   'pending': sum(block['state'] == 'pending' for block in blocks)})
        for file_key, file in listed.items():
            if not file['all'] or file['isOther'] or file['isGenerated'] or len(shown['uncovered']) >= uncovered_shown:
                continue
            marks = covers.get(file_key, [])
            if any(side == 'file' for side, _ in marks):
                continue
            changed = facts_of(file_key)[2]
            if not changed:
                # No text to compare by lines, or a change of its own (a move, a mode): the file whole.
                if not marks:
                    shown['uncovered'].append({'key': file_key, 'path': file['path'], 'start': None, 'end': None})
                continue
            for _, a1, a2, b1, b2 in changed:
                if not any(touches((b1, b2) if side == 'disk' else (a1, a2), *span) for side, span in marks):
                    shown['uncovered'].append({'key': file_key, 'path': file['path'], 'start': b1 + 1, 'end': max(b1 + 1, b2),
                                               'isRemoval': b1 == b2})
        shown['time'] = outline.get('time')
        return shown

    @shares_accepts
    def apply_item(self, index, stamp, signatures):
        """Accepts what is pending of one overview item, as one entry of the journal: in each file the
        changes its blocks touch, or the whole file for a block on all of it or on a deleted file. If the
        overview and the files are as the page showed them."""
        outline = read_json(self.folder / 'outline.json', None)
        if not isinstance(outline, dict) or outline.get('time') != stamp:
            raise Refusal(409, 'The overview changed since the page showed it.')
        items = outline.get('items') or []
        if not isinstance(index, int) or not 0 <= index < len(items):
            raise Refusal(400, 'No such item.')
        listed = {file['key']: file for file in self.listing()['files']}
        owner = {key(file['movedFrom']): file['key'] for file in listed.values() if file.get('movedFrom')}
        named = {}
        for block in items[index]['blocks']:
            named.setdefault(owner.get(block['key'], block['key']), []).append(block)
        if not isinstance(signatures, dict) or any(k in listed and listed[k]['signature'] != signatures.get(k) for k in named):
            raise Refusal(409, 'A file changed since the page showed it.')
        todo = []
        for file_key, blocks in named.items():
            if file_key not in listed or not listed[file_key]['pending']:
                continue
            file = self.file(file_key)
            # A moved file and a link are accepted whole, from their own file bar.
            if self.move_of(file_key) or file.get('link'):
                continue
            places = self.places(file_key, file)
            base, disk = self.read(file, 'base', places['base']), self.read(file, 'disk', places['disk'])
            if disk is None or any(block.get('start') is None for block in blocks):
                todo.append((file_key, file, None, base, disk))
                continue
            lines = self.lines_of(file_key)
            if None in (lines['base'], lines['disk']):
                continue
            touched = []
            for _, a1, a2, b1, b2 in changes_between(lines['base'], lines['disk']):
                for block in blocks:
                    # Lines taken away are found in the accepted text while it is still the old one.
                    side = 'disk' if block['side'] == 'disk' else 'base' if lines['orig'] == lines['base'] else None
                    span = side and located(lines[side], block)
                    if span and touches((b1, b2) if side == 'disk' else (a1, a2), *span):
                        touched.append({'leftStart': a1, 'leftEnd': a2, 'rightStart': b1, 'rightEnd': b2})
                        break
            if touched:
                todo.append((file_key, file, touched, base, disk))
        if not todo:
            raise Refusal(409, 'Nothing of it is pending.')
        group = f'item-{time.time_ns():x}'
        marks = {'item': items[index]['title'], 'files': len(todo)}
        entries = [self.applied(file_key, file, 'accept', change, base, disk, group, marks)
                   for file_key, file, change, base, disk in todo]
        return shown_entry(entries[0], entries)


def asked_for(what=None):
    """Tells an ask for the overview among the comments ({describe}), or, with what, one for what the
    review's kind has written beside it ({describe, what})."""
    return lambda comment: isinstance(comment, dict) and bool(comment.get('describe')) and comment.get('what') == what


def fenced(text):
    longest = max((len(run) for run in re.findall(r'`+', text)), default=0)
    fence = '`' * max(3, longest + 1)
    return f'{fence}\n{text}\n{fence}'


def described(comments, review):
    """The comments as the model is told them, and an ask for an overview among them, with the commit
    message of the changes (Review.commit_asked()): the review's, as its source names its changes."""
    changes = review.source.changes_named()
    asks = list(filter(asked_for(), comments))
    # An ask for a PR review's text, which its kind words (plugins/revisions.py).
    texts = list(filter(asked_for('text'), comments))
    comments = [comment for comment in comments if not comment.get('describe')]
    told = [outline_asked(changes, review.source, review.session)] if asks else []
    commit = review.commit_asked() if asks else ''
    if commit:
        told.append(commit)
    if texts:
        told += [''] * bool(told) + [review.source.review_text_asked()]
    # Replies under a PR review's drafts for GitHub, which its kind words (plugins/revisions.py): they ask
    # about a draft, and revise nothing of the PR.
    draft_asked = getattr(review.source, 'draft_asked', lambda comment: None)
    drafted = [(comment, about) for comment in comments for about in [draft_asked(comment)] if about]
    comments = [comment for comment in comments if all(comment is not other for other, _ in drafted)]
    # The forge of a PR's or a CL's review, GitHub or Gerrit (plugins/revisions.py); None of another review.
    forge = getattr(review.source, 'forge', None)
    if drafted:
        # A thread on the forge takes a reply from here, and an ask under one is about that thread. A CL is
        # the user's own, to change where they say so; a PR is another's: none of it is changed.
        told = [f'The user, reviewing {changes} on the redpen review page, asks about drafts of comments for {forge.name} '
                f"that wait there for them to post, or about the {forge.change}'s threads on {forge.name}"
                ': each reply quotes the draft or the thread it is under, as it reads now.',
                *(line for _, about in drafted for line in ('', about)), '',
                'Answer each under it on the page (its Markdown is drawn: fenced code, lists, `code`, **bold**): '
                f"`python3 {here / 'review.py'} --answer <comment id>`, the answer on stdin. Where they ask for the draft "
                f"itself to read otherwise, reword it: `python3 {here / 'review.py'} --draft {review.session}` with "
                '`{"comments": [{"id": "<draft id>", "text": "<the draft as it should read>"}]}` on stdin; it stays a '
                'draft, yours, for them to accept, anew where they had, and then to post.'
                ' Where they ask for a reply in a thread, draft it the same way, with `{"comments": [{"thread": "<thread id>", '
                '"text": "<the reply>"}]}`: it shows under the thread, for them to read and to post there; an edit you propose in '
                'it is a ```suggestion block, the lines the thread is on as they should read. '
                + ('Change a file only where they ask for the change' if forge.is_users_change else f'Change no file of the {forge.change}')
                + f', and send nothing to {forge.name}.',
                *([''] * bool(told)), *told]
    if not comments:
        return '\n'.join(told)
    # The page's Revise: what to change, or what to ask before accepting; a reply goes on in its thread. A
    # PR's or a CL's review's, Ask Claude: a conversation about the change, which changes none of it.
    is_pr = bool(forge)
    out = [f'The user, reviewing {changes} on the redpen review page, asks you about it here: each note quotes '
           f'the lines it is on as they saw them. Answer what is asked; change no file of the {forge.change}, and send nothing '
           f'to {forge.name}. They may turn the conversation into a draft of a comment for {forge.name}, its text your answer, so '
           f"where they ask for a comment, answer with it as it should read. Or draft it yourself: `python3 {here / 'review.py'} --draft "
           f'{review.session}` with `{{"comments": [{{"thread": "<comment id>", "text": "<the comment>"}}]}}` on stdin puts it over the '
           'conversation it comes from, one box for both; with a path and lines, it stands apart from it.'] if is_pr else \
          [f'The user, reviewing {changes} on the redpen review page, revises them here: each note quotes '
           'the lines it is on as they saw them, and says what to change there, or asks what they want to '
           'know before they accept it. Make the changes asked for; answer what is asked.']
    for comment in comments:
        reply = f", a reply in the thread of comment {comment['thread']}" if comment.get('thread') else ''
        said = 'Reply' if comment.get('thread') else 'Ask' if is_pr else 'Revise'
        if comment.get('item') is not None:
            # On an item of the overview: it quotes the item, its text and its blocks.
            out += ['', f"The overview's item \"{comment['item']}\" (comment {comment.get('id')}{reply}):"]
            if comment.get('quote'):
                out.append(fenced(comment['quote']))
            out.append(f"{said}: {comment['text']}")
            continue
        if comment.get('folder') is not None:
            # On a folder: it quotes the folder's changed files.
            out += ['', f"The folder {comment['folder']}, its changed files (comment {comment.get('id')}{reply}):"]
            if comment.get('quote'):
                out.append(fenced(comment['quote']))
            out.append(f"{said}: {comment['text']}")
            continue
        lines = f"line {comment['start']}" if comment['start'] == comment['end'] else f"lines {comment['start']}-{comment['end']}"
        if comment.get('isFile'):
            lines = 'the whole file'
        side = sides.get(comment.get('side'), '')
        if git and comment.get('side') == 'orig':
            side = ' (of the file as it was at the base commit)'
        if comment.get('isUnchanged'):
            side = ' (a file the review has no change in)'
        out += ['', f"{comment['path']}, {lines}{side} (comment {comment.get('id')}{reply}):"]
        if comment.get('quote'):
            out.append(fenced(comment['quote']))
        out.append(f"{said}: {comment['text']}")
    out += ['', 'Answer each under it on the page (its Markdown is drawn: fenced code, lists, `code`, **bold**): '
            f"`python3 {here / 'review.py'} --answer <comment id>`, the answer on stdin."] if is_pr else \
           ['', 'Besides what you say or do about each, put a short answer under it on the page '
            '(its Markdown is drawn: fenced code, lists, `code`, **bold**): '
            f"`python3 {here / 'review.py'} --answer <comment id>`, the answer on stdin; after a change made "
            'in answer, add `--change <file>:<line>`, and the answer links to it.']
    return '\n'.join(out + ['', *told] if told else out)


def outline_asked(changes, source, name, titles=None, is_forked=False, is_users=False):
    """What tells the model to write the overview the user asked for, of the review whose source names its
    changes' older text and how to see them; with titles, the items of the one written before, the ask the
    page's own, made when the review opened with changes it does not cover, unless is_users, the user's
    Describe; is_forked, asked of a fork with no tools, which answers with the overview and is shown the
    changes."""
    diffed = '' if is_forked else source.diff_hint()
    before = source.before_words
    asker = 'The user asked on the redpen review page' if titles is None or is_users else \
        'The redpen review page opened with changes no overview covers, and asks'
    again = [] if not titles else [
        'It replaces the one written before, whose items were: ' + '; '.join(f'"{title}"' for title in titles) +
        '. Keep those that still hold, and give the changes they do not cover items of their own.']
    write = ('Answer with it as JSON alone, no words and no fence around it:' if is_forked else
             f"Write it as JSON and run `python3 {here / 'review.py'} --outline {name}` with it on stdin:")
    shown = [] if not is_forked else [
        'You have no tools here: the changes are below, by file, each changed stretch with the lines around it. '
        'A line starts with + (added), - (taken away) or neither (unchanged), then its number in the file as it is '
        f'now, or, in brackets, as it was{before}.']
    return '\n'.join([
        f'{asker} for an overview of {changes}{diffed}: a high-level summary a reviewer takes in at a glance, by '
        f'purpose, each part linking to its code. {write}',
        '```json',
        '{"items": [{"title": "<a few words>", "text": "<one sentence: what it does and why>",',
        '  "blocks": [{"path": "<absolute path>", "start": <first line>, "end": <last line>, "note": "<a few words, or none>"}]}]}',
        '```',
        overview_shape,
        'Lines are counted from 1 in the file as it is now. For lines taken away, or a deleted file, add '
        f'"side": "orig" and count in the file as it was{before}. A block with no start and end is the whole '
        f'file, and covers all its changes: {"the page lists" if is_forked else "the command and the page list"} '
        'those no block covers. Leave out the files the project generates (lockfiles, those marked '
        'linguist-generated or by a generator\'s banner). Say only what the code shows.', *again, *shown])


def commit_trees_told(trees):
    """Each work tree as a question for its commit message tells it: its branch, its recent subjects, for
    their style, and its files with their lines added and taken away."""
    out = []
    for tree in trees:
        subjects = (git(tree['top'], 'log', f'-{style_subjects}', '--format=%s') or b'').decode().splitlines()
        out += ['', f"=== {tree['top']} (branch {tree['branch']})", 'Recent subjects:', *(f'  {s}' for s in subjects),
                'Files:', *(f"  {f['path']}" + (f" (moved from {f['movedFrom']})" if f['movedFrom'] else
                                                ' (new)' if f['isNew'] else ' (deleted)' if f['isGone'] else '') +
                            f" +{f['all']['added']} -{f['all']['removed']}" for f in tree['files'])]
    return out


def outline_update_asked(changes, items):
    """What asks a fork with no tools to bring an overview of the changes up to date: the items it has, each
    numbered, with its blocks where their lines are now; it answers with the numbers of those to keep, as
    they are, and the items it writes anew, each new one or in the place of one (replaces)."""
    states = {'pending': 'to review', 'accepted': 'accepted', 'unchanged': 'no change now', 'stale': 'its lines are gone'}
    shown = []
    for n, item in enumerate(items):
        shown.append(f'[{n}] "{item["title"]}": {item["text"]}')
        for block in item['blocks']:
            lines = '' if block['isFile'] else f":{block['start']}-{block['end']}"
            side = ' (as it was)' if block['side'] == 'orig' else ''
            shown.append(f"    {block['path']}{lines}{side} ({states.get(block['state'], block['state'])}) — {block['note']}")
    return '\n'.join([
        f'The redpen review page has an overview of {changes}, written before the changes below were made, and asks '
        'for it brought up to date. Its items, numbered, each with its blocks where their lines are now:',
        '', *shown, '',
        'Answer with JSON alone, no words and no fence around it:',
        '```json',
        '{"keep": [<the numbers of the items above that still hold as they are>],',
        ' "items": [{"title": "<a few words>", "text": "<one sentence: what it does and why>",',
        '   "replaces": <the number of the item above it rewrites; none for a new one>,',
        '   "blocks": [{"path": "<absolute path>", "start": <first line>, "end": <last line>, "note": "<a few words, or none>"}]}]}',
        '```',
        overview_shape,
        'Keep an item whose code and words still hold. Rewrite one that the changes alter or add to, with all its '
        'blocks, as "replaces" it; leave out one whose code is gone. A change below that fits an item goes into it, '
        'rewritten; one that fits none into a new item or "Smaller changes". Let each change below belong to a '
        'block. Lines are counted from 1 in the file as it is now; a block with no start and end is the whole file, '
        'and covers all its changes. Leave out the files the project generates. Say only what the code shows.',
        'You have no tools here: the changes since are below, by file, each changed stretch with the lines around '
        'it. A line starts with + (added), - (taken away) or neither (unchanged), then its number in the file as it '
        'is now; a line taken away has none, but in a file the overview saw no change of, its number in brackets, '
        f"in the file as it was{' at the base commit' if git else ' before your edits'}."])


def edits_said(review, entries):
    """What the model is told of the user's edits on the review page, the journal's entries: each file with what
    they changed in it, as a diff, or that they took an edit back."""
    told = ['The user edited files themself on the redpen review page. What they wrote is theirs: keep it, and read '
            'the file again before you change it. Nothing else is asked by this.']
    for path in dict.fromkeys(entry['path'] for entry in entries):
        kept = [entry for entry in entries if entry['path'] == path and not entry['isUndone']]
        if not kept:
            told.append(f'{path}: they took back an edit you were told of.')
            continue
        before, after = ((read_bytes(review.folder / 'blobs' / name) or b'').decode(errors='replace').splitlines()
                         for name in (kept[0]['before'], kept[-1]['after']))
        lines = list(difflib.unified_diff(before, after, lineterm='', n=1))[2:]
        more = [f'… {len(lines) - told_edit_lines} more lines of the diff'] if len(lines) > told_edit_lines else []
        told.append('\n'.join([f'{path}:', *lines[:told_edit_lines], *more]))
    return '\n\n'.join(told)


def prompt_hook():
    """Hands the session's comments to the model with the prompt being submitted: the waiting ones,
    and the sent ones no waiting command took, of the session's own record and of the git reviews
    made from it, and says what the user edited on their pages. A failure never blocks the prompt: it goes to stderr and the exit status stays 0."""
    try:
        data = json.load(sys.stdin)
        session = data.get('session_id', '')
        if not re.fullmatch(r'[\w-]+', session):
            return
        folders = [store / name / 'review' for name in heard(session)]
        commented = [f for f in folders if (f / 'comments.json').is_file() or (f / 'sent.jsonl').is_file()]
        channel = shared('channel')
        found = []
        for review in [Review(folder.parent.name) for folder in commented]:
            with channel.locked(review.sent):
                comments, asks = review.comments(), channel.waiting(review.sent)
                told = [comment for ask in asks for comment in ask.get('comments') or []] + comments
                if told:
                    found.append((review, comments, asks, described(told, review)))
        # A command left waiting does not wake Codex (its hook input alone has a turn_id): its comments
        # come with the prompt, so it is not told to start one. Nor is OpenCode, whose plugin sends them on.
        unwaited = [] if 'turn_id' in data or data.get('host') == 'OpenCode' else unwaited_reviews(session)
        edited = []
        for folder in [folder for folder in folders if (folder / 'journal.json').is_file()]:
            try:
                review = Review(folder.parent.name)
            except Refusal:
                continue
            with channel.locked(review.sent):
                edited += filter(None, [review.take_edits()])
        if not found and not unwaited and not edited:
            return
        context = '\n\n'.join([text for *_, text in found] + edited + unwaited)
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': context}}))
        sys.stdout.flush()
        for review, comments, asks, _ in found:
            with channel.locked(review.sent):
                # Kept in the log, so a batch the prompt did not carry after all can be read back.
                if comments:
                    told = {comment.get('id') for comment in comments}
                    asks.append(channel.append(review.sent, {'comments': comments}))
                    left = [comment for comment in review.comments() if comment.get('id') not in told]
                    write_atomic(review.folder / 'comments.json', json.dumps(left, indent=1).encode())
                channel.mark(review.sent, asks, 'prompt')
    except Exception as e:
        print(f'redpen review hook: {e!r}', file=sys.stderr)


def count_comments(session):
    """Prints how many comments of the session's page and of its git reviews' wait for the prompt hook:
    made while no command of the session's waited, and handed to nobody yet. The Claude Code mod's
    prompt says so, and the hook hands them over with it. An ask for an overview is no comment: the
    mod asks a fork for it."""
    channel = shared('channel')
    count = 0
    for name in heard(session) if re.fullmatch(r'[\w-]+', session or '') else []:
        folder = store / name / 'review'
        if not folder.is_dir() or channel.watching(folder / 'sent.jsonl') == 'wait':
            continue
        told = (read_json(folder / 'comments.json', []) +
                [comment for ask in channel.waiting(folder / 'sent.jsonl') for comment in ask.get('comments') or []])
        count += sum(1 for comment in told if isinstance(comment, dict) and not comment.get('describe'))
    print(count)


def unwaited_reviews(session):
    """What tells the model to start its waiting command: said while a git review of the session's that
    something was done in lately has no command waiting for its comments, and no Claude Code mod sends
    them on."""
    channel = shared('channel')
    titles = []
    is_unsent = not channel.mod_state(session)
    for name in heard(session)[1:] if is_unsent else []:
        folder = store / name / 'review'
        marks = [store / name / 'git.json', folder / 'journal.json', folder / 'comments.json',
                 folder / 'sent.jsonl', folder / 'answers.jsonl']
        last = max((mark.stat().st_mtime for mark in marks if mark.exists()), default=0)
        if time.time() - last < active_seconds and channel.watching(folder / 'sent.jsonl') != 'wait':
            titles.append(info_of(store / name).get('title') or name)
    if not titles:
        return []
    return [f"No command of yours waits for the comments of the review page of {'; '.join(titles)}. Run "
            f"`python3 {here / 'review.py'} --wait` in the background now, and again each time it ends: a "
            'comment the user sends from the page then reaches you at once.']


def waited_reviews(session):
    """The records one waiting command of the session's watches: its own and its git reviews'."""
    found = []
    for name in heard(session) if session else [session]:
        try:
            found.append(Review(name))
        except Refusal:
            pass
    return found


def current_review(session, paths):
    """The review that shows the session's work now, its record's name: the git review the session made
    last (review.py --git), while that is the one the user reviews in; else a CL's review of its work tree
    (--cl --tree) that holds the files in that work tree, whoever made it, as the CL's threads stand beside
    the code being reworked there (tree_review()); else the session's own. With the files in question given (the ones a turn edited, or
    the session's with changes pending), a review if it holds them all: in its work tree and in its scope.
    With none, the git review if it was made after the session's last recorded edit. A git review nothing
    was done in for active_seconds is left out. None where the session has neither."""
    try:
        own = Review(session)
    except Refusal:
        own = None
    made = [(updated, review) for updated, review, last in made_reviews(session) if time.time() - last < active_seconds]
    if made:
        updated, review = max(made, key=lambda found: found[0])
        is_made = holds_all(review, paths) if paths else own is None or updated > str(own.source.info().get('updated') or '')
        if is_made or own is None:
            return review.session
    tree = tree_review(paths) if paths else None
    return tree or (own.session if own else None)


def holds_all(review, paths):
    """Whether the review holds every one of the files: in its work tree and in its scope."""
    top = review.top() or ''
    scope, is_docs = review.scope()
    holds = lambda path: path.startswith(top) and review.in_scope({'path': path, 'movedFrom': None}, scope, is_docs, top)
    return bool(top) and all(holds(os.path.realpath(path)) or holds(path) for path in paths)


def tree_review(paths):
    """The CL's review of a work tree (--cl --tree) that holds all the files in its work tree, at least
    one, the one made last, whoever made it: a session reworking a CL edits the work tree another session
    reviews it in, and may edit files of another repository on the way (a tool it fixes), which the
    session's own page shows. None where none does. Not its view since an older patch set, a page of the
    same review."""
    found = []
    for folder, info in KINDS['revisions'].records():
        if not (info.get('tree') and info.get('cl')) or info.get('since'):
            continue
        try:
            review = Review(folder.name)
        except Refusal:
            continue
        top = review.top() or ''
        inside = [path for path in paths if top and (os.path.realpath(path).startswith(top) or path.startswith(top))]
        if inside and holds_all(review, inside):
            found.append((str(info.get('updated') or ''), review.session))
    return max(found)[1] if found else None


def made_reviews(session):
    """The reviews the session made (a git review, a PR's or a CL's, the Google Docs'), each as (when it was
    made, the review, when anything was last done in it: made again, commented, drafted). Not its rounds:
    pages of what a commit took, to read; nor a PR's or a CL's view since an older version of it, a page of
    the whole change's review."""
    made = []
    for name in owned(session) if session else []:
        try:
            review = Review(name)
        except Refusal:
            continue
        if review.source.kind == 'round' or review.source.info().get('since'):
            continue
        marks = [review.record / f'{review.source.kind}.json', review.folder / 'journal.json', review.folder / 'sent.jsonl']
        last = max((mark.stat().st_mtime for mark in marks if mark.exists()), default=0)
        made.append((str(review.source.info().get('updated') or ''), review, last))
    return made


def wait(session):
    """Prints the comments nobody took that the pages of the session and of its git reviews sent, or
    else waits for the next ones, and ends: Claude keeps it running in the background while the user
    reviews, and starts it again each time. A git review made while it waits is waited on too."""
    if not waited_reviews(session):
        sys.exit(f'No record of session {session!r}: it edited no file and ran no git review yet, or --session names no session.')
    channel = shared('channel')
    while True:
        handed = 0
        for review in waited_reviews(session):
            review.folder.mkdir(parents=True, exist_ok=True)
            channel.beat(review.sent)
            # The comments made while nobody waited are taken with the sent ones.
            with channel.locked(review.sent):
                review.post(channel)
            handed += channel.hand_over(review.sent, 'wait',
                                        lambda ask: print(described(ask.get('comments') or [], review)))
        if handed:
            # What the user edited goes with their comments; alone it ends no wait.
            for review in waited_reviews(session):
                with channel.locked(review.sent):
                    edited = review.take_edits()
                if edited:
                    print(f'\n{edited}')
            return
        time.sleep(1)


def answer(session, comment_id, where=None):
    """Puts the answer on stdin under the comment on its page: Claude's, to a comment it was handed.
    where, PATH or PATH:LINE, is the change made in answer. The session's own records are looked in
    first."""
    text = sys.stdin.read().strip()[:8000]
    if not text:
        sys.exit('No answer on stdin.')
    change = None
    if where:
        path, _, line = where.rpartition(':') if re.search(r':\d+$', where) else (where, '', '')
        path = os.path.abspath(path)
        change = {'key': key(path), 'path': path, 'line': int(line) if line else None}
    names = [review.session for review in waited_reviews(session)] + [s['session'] for s in sessions()]
    for name in dict.fromkeys(names):
        try:
            if Review(name).answer(comment_id, text, change):
                return print(f'Answered under comment {comment_id} on the page of {name}.')
        except Refusal:
            pass
    sys.exit(f'No comment {comment_id!r} was sent from a review page.')


def accepted_all(session, port=None):
    """Accept all from outside the page (the Claude Code mod's row): through the running server, under its
    lock as the page's actions are, else, with none running, here. Returns the History entry."""
    server = shared('server')
    port = port or server.default_port
    url = f"http://127.0.0.1:{port}{server.mounts['code']}/api/{session}/accept-all"
    request = urllib.request.Request(url, data=b'{}', method='POST',
                                     headers={'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}'})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as e:
        sys.exit(json.load(e).get('error') or str(e))
    except OSError:
        pass
    try:
        return Review(session).accept_all()
    except Refusal as e:
        sys.exit(str(e))


def describe_if_needed(session):
    """Prints the question that asks for the session's overview, if the page's Describe waits for it or its
    review needs one; else nothing."""
    try:
        review = Review(session)
        if (store / session / 'files').is_dir() and (review.asked_state() == 'draft' or review.needs_overview()):
            print(review.describe_by_fork())
    except Refusal as e:
        sys.exit(str(e))


def scoped(session, paths, docs=False):
    """Scopes the session's review, or a git review, to the paths, read from the folder the command runs in,
    and, docs, to its docs, saying which it could not take; with neither, the whole again."""
    if not re.fullmatch(r'[\w-]+', session or ''):
        sys.exit('--scope needs the session: run it from the session, or give --session.')
    (store / session / 'files').mkdir(parents=True, exist_ok=True)
    try:
        review = Review(session)
        kept, missed = review.set_scope([os.path.abspath(path) for path in paths], docs)
    except Refusal as e:
        sys.exit(str(e))
    for path, why in missed:
        print(f'Not in the review: {path}: {why}', file=sys.stderr)
    print(review.source.scope_said(kept, docs), file=sys.stderr)


def commit_draft(session, is_kept, failed=None):
    """Prints the question that drafts the commit messages while the page asks for them, else nothing; or,
    is_kept, keeps the drafted messages, JSON on stdin, for the page; or, failed, says why none came."""
    try:
        review = Review(session)
        if failed is not None:
            return review.fail_commit_draft(failed)
        if not is_kept:
            return print(review.commit_question() or '', end='')
        try:
            data = json.load(sys.stdin)
        except ValueError as e:
            sys.exit(f'The draft on stdin is not JSON: {e}')
        review.set_commit_draft(data)
        print('The commit messages are on the page.')
    except Refusal as e:
        sys.exit(str(e))


def draft(name):
    """Keeps the comments on stdin, JSON, as drafts for its forge (GitHub, Gerrit) on the page of a PR's or a
    CL's review, the agent's for the user to read, delete and post (plugins/revisions.py's add_drafts()),
    the forge asked again first where what the record has is old (fresh_forge()), and says where each goes."""
    try:
        data = json.load(sys.stdin)
    except ValueError as e:
        sys.exit(f'The comments on stdin are not JSON: {e}')
    try:
        review = Review(name)
        add = getattr(review.source, 'add_drafts', None)
        if not add:
            raise Refusal(400, 'Only a review of a PR or a CL takes drafts: what you have to say of another review, say in the chat.')
        # The forge asked again where what the record has is old: a thread made there since takes a reply.
        review.source.fresh_forge()
        kept = add(data)
    except Refusal as e:
        sys.exit(str(e))
    print(f"{len(kept)} draft{'s are' if len(kept) != 1 else ' is'} on the page of {name}, for the user to accept, and then to post:"
          ' until they accept one, its thread reads as open, whatever it says of it, and it is not posted.')
    for comment, is_placed in kept:
        where = review.source.pushed_form(comment)['where']
        print(f"  {where}" + ('' if is_placed else f" (in no hunk of the {review.source.forge.change}'s diff, or on a whole file: it goes in the review's text, by its place)"))


def forge_threads(name):
    """Prints the threads a PR's or a CL's review has on its forge, as its page shows them (the forge's
    threads() in plugins/revisions.py), asked of the forge again where what the record has is old: each
    with its id, which a reply drafted in it names (--draft, {"thread"}), whether it is resolved, its place
    in the review's files, its address there, and what was said in it, the oldest first; under each, the
    drafts on the page that answer it, and after them all the page's other drafts, each with its id, which
    rewords it (--draft, {"id"}), and whose it is."""
    try:
        review = Review(name)
        forge = getattr(review.source, 'forge', None)
        if not forge:
            raise Refusal(400, 'Only a review of a PR or a CL has threads on a forge.')
        review.source.fresh_forge()
        threads = forge.threads()
        drafted = [comment for comment, _ in review.source.drafted()]
    except Refusal as e:
        sys.exit(str(e))

    def told(comment):
        whose = f"{comment['draftedBy']}'s, for the user to accept" if comment.get('draftedBy') else "the user's"
        return [f"Draft {comment['id']}, {whose}, not on {forge.name} yet:", fenced(comment.get('text') or '')]
    error = review.source.forge_cache().get('error')
    if error:
        print(f'{forge.name} was not reached ({error}): the threads as last read.\n')
    top = review.top() or ''
    print(f"{len(threads)} thread{'s' if len(threads) != 1 else ''} of {review.source.forge.label()} on {forge.name}"
          + ': a reply is drafted with --draft, {"comments": [{"thread": "<id>", "text": "<the reply>"}]}.')
    for thread in threads:
        lines = '' if thread.get('isFile') else f":{thread['start']}" + (f"-{thread['end']}" if thread['end'] != thread['start'] else '')
        said = [thread.get('note') or ('resolved' if thread.get('isResolved') else 'unresolved'), 'outdated' if thread.get('isOutdated') else '',
                f"{os.path.relpath(thread['path'], top) if top else thread['path']}{lines}{' (base)' if thread.get('side') == 'orig' else ''}",
                thread.get('url') or '']
        print(f"\nThread {thread['id']} · " + ' · '.join(part for part in said if part))
        if thread.get('quote'):
            print(fenced(thread['quote']))
        for entry in thread['entries']:
            print(f"{entry.get('author')}, {entry.get('time')}:")
            print(fenced(entry.get('text') or ''))
        for comment in drafted:
            if comment.get('replyTo') == thread['id']:
                print('\n'.join(told(comment)))
    answered = {thread['id'] for thread in threads}
    others = [comment for comment in drafted if comment.get('replyTo') not in answered]
    if others:
        print(f"\n{len(others)} draft{'s' if len(others) != 1 else ''} on the page in no thread of {forge.name}'s:")
        for comment in others:
            print(f"\n{review.source.pushed_form(comment)['where']}")
            print('\n'.join(told(comment)))


def outline(name):
    """Keeps the overview on stdin for the review's page, and says what it leaves out."""
    try:
        data = json.load(sys.stdin)
    except ValueError as e:
        sys.exit(f'The overview on stdin is not JSON: {e}')
    try:
        shown = Review(name).set_outline(data)
    except Refusal as e:
        sys.exit(str(e))
    if isinstance(data, dict) and data.get('body') is not None:
        print(f"The review's text is on the page of {name}.")
        if 'items' not in data and 'keep' not in data:
            return
    if shown['isOld']:
        print(f'The overview is kept, but the page of {name} does not show it: the session edited its files since it '
              'was asked for. The end of the turn asks for one anew.')
        return
    blocks = sum(len(item['blocks']) for item in shown['items'])
    print(f"The overview is on the page of {name}: {len(shown['items'])} items, {blocks} blocks.")
    if shown['uncovered']:
        print(f"{len(shown['uncovered'])} changes no block covers: add each to an item, unless it needs no word.")
        for change in shown['uncovered'][:40]:
            lines = '' if change['start'] is None else f":{change['start']}-{change['end']}"
            print(f"  {change['path']}{lines}{' (lines taken away there)' if change.get('isRemoval') else ''}")


def git(repo, *args):
    """What a git command prints, run in the repository without writing there (no index refresh);
    None when it fails."""
    try:
        ran = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                             env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except OSError:
        return None
    return None if ran.returncode else ran.stdout


@functools.cache
def recorder():
    """recorder.py, beside this script, loaded by its path: a file the review takes in is recorded as its
    hooks record one."""
    spec = importlib.util.spec_from_file_location('redpen_recorder', here / 'recorder.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def existing_folder(path):
    """The folder a path is in, or the nearest one up from it that is there: a deleted file's may be gone."""
    folder = os.path.dirname(path) or '/'
    while folder != '/' and not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    return folder


@functools.lru_cache(maxsize=512)
def repository_top(folder):
    """The top of the git work tree the folder is in; None outside one."""
    top = git(folder, 'rev-parse', '--show-toplevel')
    return top.decode().strip() if top else None


@functools.lru_cache(maxsize=512)
def git_folders(top):
    """The work tree's own git folder and the one its worktrees share, absolute; None where git names none."""
    said = git(top, 'rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir')
    lines = os.fsdecode(said or b'').splitlines()
    return (lines[0], lines[1]) if len(lines) == 2 else None


def head_commit(top):
    """The commit HEAD of the work tree at top is at; '' where git names none. git is asked again only once
    HEAD, or the ref it names, changed on disk: every open page's poll asks, under the records' lock, and
    in a large repository on a loaded machine (Chromium's, while it builds) a git process takes a second."""
    folders = git_folders(str(top))
    if not folders:
        return (git(top, 'rev-parse', 'HEAD') or b'').decode().strip()
    own, common = folders
    head = read_bytes(pathlib.Path(own, 'HEAD'))
    mark = [head]
    if head and head.startswith(b'ref: '):
        ref = os.fsdecode(head[5:].strip())
        # The branch's ref where it is a file of its own, packed, or in a reftable.
        mark += [signature(pathlib.Path(common, ref)), signature(pathlib.Path(common, 'packed-refs')),
                 signature(pathlib.Path(common, 'reftable', 'tables.list'))]
    kept = heads_known.get(str(top))
    if kept and kept[0] == mark:
        return kept[1]
    # Read after the mark: a ref moved meanwhile moves the mark again, and git is asked at the next call.
    commit = (git(top, 'rev-parse', 'HEAD') or b'').decode().strip()
    heads_known[str(top)] = (mark, commit)
    return commit


def ignored(repository, paths):
    """Which of the paths, each in the repository, git ignores; all of them when git cannot say. git
    reads the whole index to say it, so what it said holds for a while (held_until())."""
    known = ignore_verdicts.setdefault(repository, {})
    if len(known) > 100_000:
        known.clear()
    asked = [path for path in paths if known.get(path, (False, 0))[1] < time.time()]
    if asked:
        started = time.time()
        try:
            ran = subprocess.run(['git', '-C', repository, 'check-ignore', '-z', '--stdin'],
                                 input=b'\0'.join(os.fsencode(path) for path in asked), capture_output=True,
                                 env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
        except OSError:
            return set(paths)
        # 1: none of them is ignored.
        if ran.returncode not in (0, 1):
            return set(paths)
        said = {os.fsdecode(path) for path in ran.stdout.split(b'\0') if path}
        until = held_until(started)
        known.update((path, (path in said, until)) for path in asked)
    # A path another read cleared meanwhile counts as ignored, till git is asked again.
    return {path for path in paths if known.get(path, (True, 0))[0]}


def held_until(started):
    """Until when what git said, asked at started, holds: ignore_seconds, or held_times as long as it took."""
    now = time.time()
    return now + max(ignore_seconds, held_times * (now - started))


def generated_paths(paths):
    """The paths of the files generated, as their projects mark them (see generated_names)."""
    verdicts = attribute_verdicts(paths)
    return {path for path in paths
            if verdicts.get(path) or verdicts.get(path) is None and (os.path.basename(path) in generated_names or is_marked_generated(path))}


def attribute_verdicts(paths):
    """What each path's .gitattributes says of linguist-generated: True, False, or None for nothing, as
    for a path outside a git work tree."""
    verdicts, by_top = {}, {}
    for path in paths:
        # A deleted file's repository, by the nearest folder still there.
        folder = os.path.dirname(path)
        while folder not in ('', '/') and not os.path.isdir(folder):
            folder = os.path.dirname(folder)
        top = repository_top(folder) if folder not in ('', '/') else None
        if top:
            by_top.setdefault(top, []).append(path)
        else:
            verdicts[path] = None
    for top, members in by_top.items():
        known = generated_verdicts.setdefault(top, {})
        if len(known) > 100_000:
            known.clear()
        asked = {path: os.path.relpath(os.path.realpath(path), top) for path in members
                 if known.get(path, (None, 0))[1] < time.time()}
        if asked:
            started = time.time()
            try:
                ran = subprocess.run(['git', '-C', top, 'check-attr', '-z', '--stdin', 'linguist-generated'],
                                     input=b'\0'.join(os.fsencode(name) for name in asked.values()), capture_output=True,
                                     env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
                said = ran.stdout.split(b'\0') if ran.returncode == 0 else []
            except OSError:
                said = []
            # path NUL attribute NUL value NUL, for each.
            values = {os.fsdecode(said[at]): said[at + 2].decode() for at in range(0, len(said) - 2, 3)}
            until = held_until(started)
            for path, name in asked.items():
                known[path] = ({'set': True, 'true': True, 'unset': False, 'false': False}.get(values.get(name)), until)
        verdicts.update((path, known[path][0]) for path in members)
    return verdicts


def is_marked_generated(path):
    """Whether the file's first lines say it is generated."""
    place = pathlib.Path(path)
    place_signature = signature(place)
    if place_signature == '-':
        return False
    kept = generated_heads.get(path)
    if kept and kept[0] == place_signature:
        return kept[1]
    try:
        with open(place, 'rb') as f:
            head = f.read(4096)
    except OSError:
        head = b''
    is_marked = is_generated_banner(b'\n'.join(head.split(b'\n')[:generated_head_lines]).decode(errors='replace'))
    if len(generated_heads) > cached_answers:
        generated_heads.clear()
    generated_heads[path] = (place_signature, is_marked)
    return is_marked


def is_generated_banner(text):
    """Whether a file's first lines carry a generator's banner (see generated_banners)."""
    return any(banner.search(text) for banner in generated_banners) or bool(generated_word.search(text) and do_not_edit.search(text))


def listed_folders(top, wanted):
    """What each wanted folder of a review's tree holds: {folder: {folders, files, more}}, the names of
    its folders and files and how many files past listed_files are left out. top is the review's, from
    Review.top(); folders are paths under it with their closing slash. What is on disk, one level of
    it, with what git ignores left out in a git work tree. Read without the lock, as it reads no
    record."""
    if not top or not isinstance(wanted, list):
        raise Refusal(404, 'The review has no folder to show.')
    real_top = os.path.realpath(top).rstrip('/') + '/'
    # Of each folder, its children's names, each with whether it is a folder.
    found = {}
    # Of each repository, its folders' children by their paths in it, for git to say which it ignores.
    asked = {}
    for folder in wanted:
        is_under = isinstance(folder, str) and (folder == top or folder.startswith(top) and f'{os.path.normpath(folder)}/' == folder)
        if not is_under or not f'{os.path.realpath(folder)}/'.startswith(real_top):
            continue
        try:
            with os.scandir(folder) as entries:
                found[folder] = {entry.name: entry.is_dir(follow_symlinks=False) for entry in entries if entry.name != '.git'}
        except OSError:
            found[folder] = {}
        repository = repository_top(folder)
        if repository:
            place = os.path.relpath(os.path.realpath(folder), repository)
            if place.startswith('..'):
                found[folder] = {}
                continue
            for name in found[folder]:
                asked.setdefault(repository, {})[os.path.normpath(os.path.join(place, name))] = (folder, name)
    for repository, children in asked.items():
        for path in ignored(repository, list(children)):
            folder, name = children.get(path, (None, None))
            found.get(folder, {}).pop(name, None)
    shown_folders = {}
    for folder, held in found.items():
        files = sorted(name for name, is_folder in held.items() if not is_folder)
        shown_folders[folder] = {'folders': sorted(name for name, is_folder in held.items() if is_folder),
                                 'files': files[:listed_files], 'more': max(len(files) - listed_files, 0)}
    return shown_folders


def unchanged_text(top, path):
    """The text of a file a review's tree lists, for the page to show unchanged; top as for
    listed_folders(), and read without the lock too."""
    if not isinstance(path, str) or '/' not in path:
        raise Refusal(404, 'No such file.')
    folder, name = path.rsplit('/', 1)
    listed = listed_folders(top, [f'{folder}/']).get(f'{folder}/')
    if not listed or name not in listed['files'] or not os.path.realpath(path).startswith(os.path.realpath(top).rstrip('/') + '/'):
        raise Refusal(404, 'The tree has no such file.')
    data = read_bytes(pathlib.Path(path))
    if data is None:
        raise Refusal(404, 'The file is not on disk.')
    return {'path': path, 'sha': sha(data), 'text': shown(data)}


def rendered(path, left, right, images=(None, None), between=None):
    """A Markdown file's two texts as the page's Rendered view shows them: rendered and diffed block by
    block (../base/rendered_diff.py), {html, changes, lines, unrendered}. Their
    relative images are each text's own (images: a reader of each, side_image()), else the work tree's.

    lines, by each rendered change's key: the source lines its blocks come from on each side, {left,
    right}, each [first, last] from 1 or None, and spans, the parts of the source's changes it takes,
    as the page's actions name them (spliced()): what accepting it accepts. unrendered: the source's
    changes no rendered change takes (a paragraph wrapped anew, a comment, a link's reference), whole.
    blocks: each block of the right text, for the page to stand a thread on its lines at: [first, last,
    its words, whether it shows unchanged in the doc, its first line in the left text where it does], or
    None where pandoc places it nowhere. All three are None where the blocks cannot be placed in the
    source.

    between: the accepted text, where the two are the file before the review and as it is now. Each
    change then has how far its review is (reviewed_parts()): its state, and what Accept and Unaccept
    take; and unrendered is what is still pending of the changes that do not render."""
    if not path.lower().endswith(rendered_endings):
        raise Refusal(400, 'Only a Markdown file, or a file of a ReSpec spec, is shown rendered.')
    if left is None or right is None:
        raise Refusal(422, 'The file is not text.')
    diff = shared('rendered_diff')
    try:
        raws = [rendered_page(diff, text) for text in (left, right)]
        page, changes, pieces = diff.block_diff(*(diff.embed_images(raw, os.path.dirname(path), read or work_tree_image)
                                                  for raw, read in zip(raws, images)), 'r')
        return {'html': page, 'changes': changes, **placed_in_source(diff, (left, right), raws, pieces, page, between=between)}
    except FileNotFoundError:
        raise Refusal(500, 'pandoc is not installed: brew install pandoc')
    except SystemExit as e:
        raise Refusal(500, str(e))


# A doc shown again, after an accept say, has two of its three texts as they were: their renders, and
# where pandoc places their blocks, are kept by the text, and by the module that made them, which the
# server loads anew when its file changes.
@functools.lru_cache(maxsize=24)
def rendered_page(diff, text):
    """A Markdown text as pandoc renders it (rendered_diff's render()); nothing of no text."""
    return diff.render(text.encode()) if text else ''


@functools.lru_cache(maxsize=24)
def placed_blocks(diff, text):
    """block_lines() of a Markdown text and its render, kept: its callers only read them."""
    return block_lines(diff, text, rendered_page(diff, text))


# A git remote's host by a word of its name: what it is called, and its address of a file at a ref of a
# repository. GitHub, GitLab and Bitbucket each address a file their own way; another host's is not guessed.
remote_hosts = (('github', 'GitHub', '{}/blob/{}/{}'), ('gitlab', 'GitLab', '{}/-/blob/{}/{}'), ('bitbucket', 'Bitbucket', '{}/src/{}/{}'))
# A remote's URL, over ssh (git@host:owner/repo.git, ssh://git@host:22/owner/repo) or https: its host and
# the repository's path there.
remote_url = re.compile(r'(?:\w+://)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/](.+?)(?:\.git)?/?$')
# In Markdown, a fenced block or a code span, which hold no links; or a link's target, inline
# ([words](target), found by the bracket that closes its words) or in a reference's definition
# ([name]: target; a footnote's, [^name]:, is none).
markdown_link = re.compile(r'^ {0,3}(?P<fence>```+|~~~+).*?^ {0,3}(?P=fence)[^\n]*$|`+[^`\n]*`+|'
                           r'(?P<lead>\]\(\s*<?|^ {0,3}\[[^\]\n^][^\]\n]*\]:[ \t]*<?)(?P<to>[^\s<>()]+)', re.M | re.S)


def copy_options(path, extra, forge=None):
    """What the page's Copy offers of a file, in its order: [{id, label, note, text}], the text to copy;
    or, with get in its place, what to ask copied_text() for. Its path on this machine, where the review's
    files are on disk; a Markdown doc's text, plain and formatted; and its addresses elsewhere
    (addresses()). extra: what the review's kind says of it (its Source's listing_extra()); forge, its own."""
    options = []
    if extra.get('hasTree') is not False and os.path.exists(path):
        options.append({'id': 'path', 'label': 'Path', 'note': path.replace(str(home), '~', 1), 'text': path})
    if path.lower().endswith(rendered_endings):
        options += [{'id': 'md', 'label': 'Markdown', 'note': 'its links to other docs pointing where those are published', 'get': 'md'},
                    {'id': 'rich', 'label': 'Formatted text', 'note': 'for mail, chat, a Google Doc', 'get': 'rich'}]
    return options + addresses(path, extra, {}, forge)


def addresses(path, extra, memo, forge=None):
    """Where readers elsewhere find a file: [{id, label, note, text, place, hasAnchors}], text the address,
    place what it is called, hasAnchors whether a Markdown doc's own anchors hold there. A PR's file in
    the PR, a CL's in the CL (forge, the review's, where the address is wanted); else the file on its repository's remote, where the remote has it (published()),
    its note saying when the file there reads otherwise than this one; and its Google Doc, where gdocsync
    keeps one (~/.gdocsync/<repository>/map.json). All read off the clone, nothing asked of the network.
    memo: what is known of each repository, for one answer."""
    repo = repository_top(existing_folder(path))
    if not repo:
        return []
    name = os.path.relpath(path, repo)
    found = []
    if forge:
        found.append({'id': 'pr', 'label': f'Link in the {forge.change}', 'place': f'the {forge.change}', 'hasAnchors': False,
                      'note': forge.label(), 'text': forge.file_url(name)})
    elif extra.get('hasTree') is not False:
        if repo not in memo:
            memo[repo] = published(repo)
        if memo[repo] and git(repo, 'ls-tree', memo[repo][3], '--', name):
            place, base, shape, ref, at = memo[repo]
            is_other = git(repo, 'diff', '--quiet', ref, '--', name) is None
            found.append({'id': 'remote', 'label': f'Link on {place}', 'place': place, 'hasAnchors': True,
                          'note': ' · '.join([urllib.parse.urlsplit(base).path[1:], at, *(['differs from this copy'] if is_other else [])]),
                          'text': shape.format(base, urllib.parse.quote(at), urllib.parse.quote(name))})
    # gdocsync's export of a repository <name> is <name>-google: its docs' Google Docs are that one's.
    docs = read_json(home / '.gdocsync' / os.path.basename(repo).removesuffix('-google') / 'map.json', {})
    if isinstance(docs, dict) and isinstance(docs.get(name), str):
        found.append({'id': 'gdoc', 'label': 'Link to its Google Doc', 'place': 'Google Docs', 'hasAnchors': False,
                      'note': 'the doc gdocsync keeps of it', 'text': f'https://docs.google.com/document/d/{docs[name]}/edit'})
    return found


def published(repo):
    """Where the remote has a work tree's files: (the host's name, the repository's address there, its
    address of a file, the clone's ref that holds what the remote has, that ref as an address names it):
    the branch's upstream, or else the default branch of origin, or of the only remote. None with no
    remote, or on a host whose addresses are not known."""
    said = lambda *args: (git(repo, *args) or b'').decode().rstrip('\n')
    remotes = said('remote').split()
    branch = said('symbolic-ref', '--quiet', 'HEAD')
    upstream = said('for-each-ref', '--format=%(upstream:remotename)\t%(upstream:remoteref)\t%(upstream)', branch) if branch else ''
    remote, at, ref = (upstream.split('\t') + ['', ''])[:3]
    at = at.removeprefix('refs/heads/')
    if remote not in remotes:
        remote = 'origin' if 'origin' in remotes else remotes[0] if len(remotes) == 1 else None
        refs = (said('rev-parse', '--verify', '--quiet', '--symbolic-full-name', f'refs/remotes/{remote}/{each}')
                for each in ('HEAD', 'main', 'master'))
        ref = remote and next(filter(None, refs), None)
        at = (ref or '').removeprefix(f'refs/remotes/{remote}/')
    found = remote_url.match(said('remote', 'get-url', remote)) if remote and ref else None
    # A host is a name with a dot: an ssh alias or a path says nothing of where the repository is.
    host = found and '.' in found.group(1) and next((each for each in remote_hosts if each[0] in found.group(1).lower()), None)
    return (host[1], f'https://{found.group(1)}/{found.group(2)}', host[2], ref, at) if host else None


def copied_text(path, text, extra, is_rich, images=None):
    """A Markdown doc's text for the clipboard: {text, said}, and with is_rich also html, the text rendered,
    for a paste that keeps the formatting, its images embedded (images, a reader of them as rendered()
    takes one). Its relative links to the repository's other files point where readers elsewhere find
    those: the file on the remote, or else its Google Doc, with the link's anchor where the place has the
    Markdown's (addresses(); not a PR's, which has the PR's files alone). A link to a file with no address
    stays as it is, and so does an image. said: what to say was copied, with where its links went and how
    many stayed relative."""
    if not path.lower().endswith(rendered_endings) or text is None:
        raise Refusal(400, 'Only a Markdown file is copied as text.')
    went, stayed, known, memo = {}, [], {}, {}
    folder = os.path.dirname(path)

    def pointed(m):
        to = m.group('to')
        if to is None or re.match(r'[A-Za-z][A-Za-z0-9+.-]*:|/|#', to):
            return m.group(0)
        name, _, anchor = to.partition('#')
        target = os.path.normpath(os.path.join(folder, urllib.parse.unquote(name.partition('?')[0])))
        if (mimetypes.guess_type(target)[0] or '').startswith('image/'):
            return m.group(0)
        if target not in known:
            known[target] = next(iter(addresses(target, extra, memo)), None)
        there = known[target]
        if not there:
            stayed.append(to)
            return m.group(0)
        went[there['place']] = went.get(there['place'], 0) + 1
        return m.group('lead') + there['text'] + (f'#{anchor}' if anchor and there['hasAnchors'] else '')
    copied = markdown_link.sub(pointed, text)
    links = [f'{count} link{"s" if count > 1 else ""} → {place}' for place, count in went.items()]
    links += [f'{len(stayed)} left relative'] if stayed else []
    got = {'text': copied, 'said': ' · '.join(['formatted text' if is_rich else 'Markdown', *links])}
    if is_rich:
        diff = shared('rendered_diff')
        try:
            got['html'] = '<meta charset="utf-8">' + diff.embed_images(diff.render(copied.encode()), folder, images or work_tree_image)
        except FileNotFoundError:
            raise Refusal(500, 'pandoc is not installed: brew install pandoc')
        except SystemExit as e:
            raise Refusal(500, str(e))
    return got


def work_tree_image(place):
    """An image a rendered doc shows, as the work tree has it; None for a file that is no image."""
    return image_shown(place, read_bytes(pathlib.Path(place)))


def side_image(review, name):
    """What reads the images a rendered doc shows as the review's text name (orig, base, disk) has them:
    an image of the record's as that text of it is, any other as the work tree has it (side_text())."""
    return lambda place: image_shown(place, review.side_text(place, name))


def image_shown(place, data):
    """The file's bytes, data, where they are an image a rendered doc shows; else None."""
    return data if data and len(data) <= shown_bytes and (image_type(data) or place.lower().endswith('.svg')) else None


def spec_index(path, top, commits=None):
    """The ReSpec spec an .html file is of: the nearest index.html at or above its folder, in the tree
    from top (with its closing slash), that holds a respecConfig; None if there is none. Each index.html
    is read from disk, or, where no work tree holds the review's files, from the first of the commits
    named (commits, Review.spec_commits()) that has it."""
    if not path.lower().endswith('.html'):
        return None
    folder = os.path.dirname(path)
    own = os.path.relpath(folder, top) if commits else None
    while True:
        index = os.path.join(folder, 'index.html')
        mark = commits or signature(pathlib.Path(index))
        if (index, mark) not in spec_indexes:
            if len(spec_indexes) > 1000:
                spec_indexes.clear()
            if commits:
                name = os.path.relpath(index, top)
                found = (checked_out(pathlib.Path(top), commit, name) for commit in commits if name in indexes_above(top, commit, own))
                data = next((each for each in found if each is not None), None)
            else:
                data = read_bytes(pathlib.Path(index)) if mark != '-' else None
            spec_indexes[(index, mark)] = included_files(data, folder) if b'respecConfig' in (data or b'') else None
        if spec_indexes[(index, mark)] is not None:
            return index
        if not top or f'{folder}/' == top or not f'{folder}/'.startswith(top) or folder == os.path.dirname(folder):
            return None
        folder = os.path.dirname(folder)


@functools.lru_cache(maxsize=1000)
def indexes_above(top, commit, folder):
    """The index.html files the commit has in the folder and in those above it, by their paths from top, all
    asked of git at once: a page of a deep folder would else cost several git processes a folder."""
    folders = [pathlib.PurePath(folder), *pathlib.PurePath(folder).parents]
    listed = git(top, 'ls-tree', '-z', '--name-only', commit, '--', *(str(each / 'index.html') for each in folders)) or b''
    return {os.fsdecode(name) for name in listed.split(b'\0') if name}


def included_files(data, folder):
    """The files a spec's entry file (data, its bytes, in folder) includes, in its order, by their paths."""
    addresses = (address for _, _, address in shared('respec').INCLUDE.findall(data.decode('utf-8', 'replace')))
    return [os.path.normpath(os.path.join(folder, urllib.parse.unquote(re.split('[?#]', address)[0]))) for address in addresses if address]


def reading_order(files, indexes, commits=None):
    """Where a reader meets each of the listed files, {key: place}, for what goes through a review's
    threads in the docs' order: the order of the page's tree of files (the work's files before the
    others, a folder before the files beside it, by name; treeOrder() in page.js), but a spec's files
    stand together, where the first of them is, in the order the spec includes them (indexes: each
    file's spec by its key, as spec_index() finds it, read as it does with commits); its entry file
    before them, and a file it does not include itself after them."""
    def in_tree(listed):
        *folders, name = listed['path'].split('/')
        return bool(listed.get('isOther')), [(0, folder.casefold(), folder) for folder in folders] + [(1, name.casefold(), name)]
    firsts, places = {}, {}
    for at, listed in enumerate(sorted(files, key=in_tree)):
        index, among = indexes.get(listed['key']), 0
        if index:
            included = spec_indexes.get((index, commits or signature(pathlib.Path(index)))) or []
            among = 0 if listed['path'] == index else included.index(listed['path']) + 1 if listed['path'] in included else len(included) + 1
        places[listed['key']] = (firsts.setdefault(index, at) if index else at, among, at)
    return {key: place for place, key in enumerate(sorted(places, key=places.get))}


def rendered_spec(kept, path, texts, top, index, sources, sides, images=(None, None), between=None):
    """An .html file of a ReSpec spec (index, its entry file) as the page's Rendered view shows it: the
    whole spec, as the view's two texts (sides) have its sources, rendered by the page and diffed as
    rendered() diffs Markdown, its blocks placed in the file's source by the marks they come with
    (../base/respec.py). Until the renders of both, by their sources' names, are kept (kept, the review's
    folder), {pending}: each one the page is to make, {id, src}, src the address its frame loads, from the
    review's API. Its relative images are each text's own (images, as rendered() takes them).

    A change of the spec's other files names that file (elsewhere), where it is accepted, and has its lines
    in each of them (there); the blocks of those files have theirs (otherBlocks): a thread on another file's lines is
    found by them, whichever file the spec is shown by. The source's changes no rendered change takes are
    counted (unrenderedCount) and not offered: whether taking them leaves the spec rendering as it does
    would take another render. between, the file's accepted text, as rendered() takes it."""
    if texts[0] is None or texts[1] is None:
        raise Refusal(422, 'The file is not text.')
    pages, pending = spec_renders(kept, index, top, sources, sides)
    if pending:
        return {'pending': pending}
    diff, respec = shared('rendered_diff'), shared('respec')
    raws = [respec.unmarked(page) for page in pages]
    page, changes, pieces = diff.block_diff(*(diff.embed_images(raw, os.path.dirname(index), read or work_tree_image)
                                              for raw, read in zip(raws, images)), 'r')
    blocks, elsewhere = zip(*(spec_block_lines(diff, respec, marked, os.path.relpath(path, top), top) for marked in pages))
    return {'html': page, 'changes': changes, **placed_in_source(diff, texts, raws, pieces, page, blocks, elsewhere, between)}


def spec_renders(kept, index, top, sources, sides):
    """The spec's renders kept by these names of their sources (rendered_spec()), its marks in them; and the
    ones not kept yet, for the page to make, each {id, src}, with no renders then."""
    got = [kept / 'rendered' / f'{name}.html' for name in sources]
    entry = urllib.parse.quote(os.path.relpath(index, top))
    pending = {name: {'id': name, 'src': f'src/{side}/{entry}?render=1'}
               for name, side, place in zip(sources, sides, got) if not place.exists()}
    return ([] if pending else [shared('respec').undated(place.read_text()) for place in got]), list(pending.values())


def quoted(h, session, key, body):
    """The lines a thread quotes, where they read otherwise now, as the Rendered view shows its doc: {before,
    diff, after}, HTML each, of the blocks those lines are in as they were, as they are, and the two diffed.
    side: the review's text the thread is on, and sha, its hash as the page has it; first, last: the lines
    now, from 1; was: the lines quoted. {} where it cannot be told what the lines render as, or they render
    alike; for a spec, {pending} first, as rendered_spec() has it.

    The text before is the one now with the quote in it, so the quote reads as the doc had it: its links, a
    list it is an item of, a spec's terms. It takes those lines' place where they are what became of it: the
    lines around them are still the ones the quote was between (isInPlace), or they read like it. Else what was
    quoted is gone and they are only what stands there now, and the quote, part of a sentence maybe, would read
    as words of theirs: it is a block of its own, at the text's end. So it is where the lines were deleted with
    nothing in their place, or nothing tells what they were rewritten as (isGone, of both), and after is ''
    then, whatever stands at their number now."""
    side, first, last, was = (body.get(name) for name in ('side', 'first', 'last', 'was'))
    if side not in sides or type(first) is not int or type(last) is not int or not 1 <= first <= last or not isinstance(was, str):
        raise Refusal(400, 'No such lines.')
    diff = shared('rendered_diff')
    # The texts read under the lock, rendered without it, as /rendered's are.
    with kept_lock(h):
        review = Review(session)
        opened = review.opened(key)
        path, now = opened['path'], opened['texts'][side]['text']
        if now is None:
            raise Refusal(422, 'The file is not text.')
        if opened['texts'][side]['sha'] != body.get('sha'):
            raise Refusal(409, 'The file changed since it was shown.')
        top = review.top()
        index = spec_index(path, top, review.spec_commits())
        lines, quote = now.split('\n'), was.split('\n')
        is_gone = body.get('isGone') is True
        is_apart = is_gone or body.get('isInPlace') is not True and not diff.similarity(was, '\n'.join(lines[first - 1:last]))
        if is_apart:
            opening, closing = ('<div data-quoted>', '</div>') if index else ('', '')
            # Its indent is that of the list it was in, and would make it a block of code.
            quote = quote if index else textwrap.dedent(was).split('\n')
            then, start = '\n'.join([*lines, opening, *quote, closing, '']), len(lines) + 2
        else:
            then, start = '\n'.join([*lines[:first - 1], *quote, *lines[last:]]), first
        if index:
            sources = review.spec_sources(index, side)
            names = [review.keep_quoted(sources, path, side, then), sources]
        elif not path.lower().endswith(rendered_endings):
            raise Refusal(400, 'Only a Markdown file, or a file of a ReSpec spec, is shown rendered.')
    if index:
        respec = shared('respec')
        marked, pending = spec_renders(review.folder, index, top, names, [f'was-{names[0]}', side])
        if pending:
            return {'pending': pending}
        pages = [respec.unmarked(page) for page in marked]
        name = os.path.relpath(path, top)

        def place_of(block):
            source, *place = spec_place(respec, block) or (None,)
            return place if source == name else None
    else:
        try:
            pages, marked = ([made(diff, text) for text in (then, now)] for made in (rendered_page, marked_page))
        except FileNotFoundError:
            raise Refusal(500, 'pandoc is not installed: brew install pandoc')
        except SystemExit as e:
            raise Refusal(500, str(e))
        place_of = marked_lines
    parts = [blocks_at(diff, *of, place_of, text.split('\n'), *places)
             for *of, text, places in zip(marked, pages, (then, now), ((start, start + len(quote) - 1), (first, last))) if None not in of]
    if len(parts) < 2 or None in parts:
        return {}
    if is_gone:
        parts[1] = []
    if is_apart and index:
        box = re.fullmatch(r'<div data-quoted\b[^>]*>(.*)</div>', ''.join(block for _, block in parts[0]).strip(), re.S)
        if not box:
            return {}
        parts[0] = diff.split_blocks(box.group(1))
    before, after = (diff.embed_images(diff.wrap_lists(blocks), os.path.dirname(index or path), side_image(review, side)) for blocks in parts)
    if before == after:
        return {}
    shown = lambda *texts: diff.block_diff(*texts, 'q')[0]
    return {'before': shown(before, before), 'diff': shown(before, after), 'after': shown(after, after)}


def blocks_at(diff, marked, shown, place_of, lines, first, last):
    """The blocks of a doc's render (shown) that lines first to last of its source (lines) are in, as
    split_blocks() has them. marked: the same render with the marks that say where a block comes from, and
    place_of(block), which reads them: its first line and last, or None. Of a list's item, those of its
    parts alone the lines are in (a note in a long step, say), unless they are in all of them, or a line is
    in none of them: the item's own words, that is. None where the two renders are not the same blocks."""
    blocks, sources = diff.split_blocks(shown), [source for _, source in diff.split_blocks(marked)]
    if len(blocks) != len(sources):
        return None
    inside = lambda item: re.sub(r'^\s*<(?:li|dt|dd)\b[^>]*>|</(?:li|dt|dd)>\s*$', '', item)
    found = []
    for (tag, block), source in zip(blocks, sources):
        place = place_of(source)
        if not place or place[0] > last or place[1] < first:
            continue
        parts = None
        if tag:
            places = [place_of(part) for _, part in diff.split_blocks(inside(source))]
            met = [place and place[0] <= last and place[1] >= first for place in places]
            quoted_lines = (n for n in range(max(first, place[0]), min(last, place[1]) + 1) if ''.join(lines[n - 1:n]).strip())
            if not all(met) and all(any(part and part[0] <= n <= part[1] for part in places) for n in quoted_lines):
                parts = blocks_at(diff, inside(source), inside(block), place_of, lines, first, last)
        found += parts or [(tag, block)]
    return found


def spec_place(respec, block):
    """Where a block of a spec's render comes from, by its marks: (the file, from the top of its tree, the
    block's first line there, its last), or None. An include's blocks, its placeholder's mark in them, are
    the include's: the file most marks are of."""
    found = respec.places(block)
    source = max(found, key=lambda each: found[each][2]) if found else None
    return (source, *found[source][:2]) if found else None


def spec_block_lines(diff, respec, page, name, top):
    """Where each top-level block of a spec's render (page, its marks in it) comes from, as block_lines()
    has it of Markdown: its lines in the file name (from top), [(first, last)], None for a block of
    another file or of none; and the other file each block comes from, (its path, the block's first line
    there, its last), else None. None for both where no block has a mark: the spec has none to give, its
    body read as Markdown, say."""
    lines, others = [], []
    for _, block in diff.split_blocks(page):
        source, *place = spec_place(respec, block) or (None,)
        lines.append(tuple(place) if source == name else None)
        others.append((os.path.join(top, source), *place) if source and source != name else None)
    return (lines, others) if any(lines) or any(others) else (None, None)


def placed_in_source(diff, texts, raws, pieces, page, blocks=None, elsewhere=None, between=None):
    """Where the rendered changes of block_diff()'s pieces lie in the two source texts (raws, their
    renders; page, the diff shown), the source's changes none of them takes, and where the right text's
    blocks lie: rendered()'s lines, unrendered and blocks. blocks: each text's blocks' lines as
    block_lines() finds them; for a spec, as spec_block_lines() does, with elsewhere, the other file each
    block comes from and its lines there, and rendered_spec()'s elsewhere, there, otherBlocks and
    unrenderedCount. between: the accepted text, which gives each change its state (reviewed_parts())."""
    is_spec = blocks is not None
    if blocks is None:
        blocks = [placed_blocks(diff, text) for text in texts]
    # A change with nothing to mark in the doc, of whitespace or a link's target alone, is none of the doc's:
    # its block shows unchanged, and what it comes of in the source is among what no rendered change takes.
    marked = set(re.findall(r'data-k="(\w+)"', page))
    pieces = [(was_list, now_list, [(key if key in marked else None, old, new) for key, old, new in parts])
              for was_list, now_list, parts in pieces]
    # Each piece is of an old block, a new block or both, in both texts' order.
    sides, counted = [], [0, 0]
    for _, _, parts in pieces:
        had = [any(old for _, old, _ in parts), any(new for _, _, new in parts)]
        sides.append([counted[n] if had[n] else None for n in (0, 1)])
        counted = [counted[n] + had[n] for n in (0, 1)]
    if None in blocks or counted != [len(blocks[0]), len(blocks[1])]:
        return {'lines': None, 'unrendered': None, 'blocks': None}
    split = [text.split('\n') for text in texts]
    ops = slid(changes_between(*split), split, blocks)
    found, taken, others = {}, set(), {}
    for places, (_, _, parts) in zip(sides, pieces):
        for key in {key for key, _, _ in parts if key}:
            spans = found.setdefault(key, [[], []])
            for n in (0, 1):
                if places[n] is not None and blocks[n][places[n]]:
                    spans[n].append(blocks[n][places[n]])
                elif places[n] is not None and elsewhere and elsewhere[n][places[n]]:
                    # Its lines in each other file it has blocks of, in each text.
                    path, *there = elsewhere[n][places[n]]
                    others.setdefault(key, {}).setdefault(path, [[], []])[n].append(there)
    # Where each change stands in the two texts: after the last line of the last block before it, in each
    # (0 with none before). Blocks it adds or removes alone are put in, or put back, there.
    stands, passed = {}, [0, 0]
    for places, (_, _, parts) in zip(sides, pieces):
        for key in {key for key, _, _ in parts if key}:
            stands.setdefault(key, list(passed))
        for n in (0, 1):
            if places[n] is not None and blocks[n][places[n]]:
                passed[n] = blocks[n][places[n]][1]
    lines, beside = {}, set()
    around = lambda placed: [min(first for first, _ in placed), max(last for _, last in placed)] if placed else None
    for key, (olds, news) in found.items():
        left, right = around(olds), around(news)
        parts = parts_taken(ops, left, right, split, False, stands[key])
        # One on lines of the source that did not change, a paragraph split by a blank line or two joined,
        # comes of the change beside them.
        if not parts:
            parts = parts_taken(ops, left, right, split, True)
            beside.add(key)
        taken.update(at for ats, _ in parts for at in ats)
        lines[key] = {'left': left, 'right': right, 'spans': [span_of(part) for _, part in parts], 'stands': stands[key]}
        if key in others:
            # Where it lies in each of the spec's other files it is of, as left and right say of this one: a
            # thread on those lines stands at it.
            lines[key]['there'] = [{'path': path, 'left': around(olds_there), 'right': around(news_there)}
                                   for path, (olds_there, news_there) in others[key].items()]
            # A change of a spec's other files alone is accepted there: in the first of them.
            if not olds and not news:
                lines[key]['elsewhere'] = next(iter(others[key]))
    unrendered = [span_of(op[1:]) for at, op in enumerate(ops) if at not in taken]
    older = raws[0]
    if between is not None:
        # A spec's accepted text has no render of its own to place its blocks by.
        between_blocks = None if is_spec else placed_blocks(diff, between)
        unrendered = reviewed_parts(texts, between, blocks, between_blocks, lines, beside, unrendered)
        older = older if is_spec or between == texts[0] else rendered_page(diff, between)
    # Offered only while taking them leaves the doc rendering as it does: half of a paragraph wrapped anew
    # can be in a change of the source a rendered change takes, and its other half is not, till that one is.
    # But with every change the doc shows accepted, they are all that is left, and taking them makes the
    # accepted text the file's: offered whatever they render, or nothing in the doc would accept them (an
    # accepted change the file no longer has, say).
    accepted_text = texts[0] if between is None else between
    is_all_left = between is not None and not any(placed['state'] == 'pending' for placed in lines.values())
    if (elsewhere is None and unrendered and not is_all_left
            and diff.block_diff(older, diff.render(spliced(accepted_text.encode(), texts[1].encode(), unrendered, False)), 'u')[1]):
        unrendered = []
    # A block shows unchanged where no change of it is marked in the doc.
    still, was = [False] * len(blocks[1]), [None] * len(blocks[1])
    for places, (_, _, parts) in zip(sides, pieces):
        if places[1] is not None:
            still[places[1]] = not any(key for key, _, _ in parts)
            was[places[1]] = blocks[0][places[0]] if places[0] is not None else None
    shown = [[*place, block_words(diff, block), still[n], was[n][0] if still[n] and was[n] else None] if place else None
             for n, (place, (_, block)) in enumerate(zip(blocks[1], diff.split_blocks(raws[1])))]
    if elsewhere is not None:
        # The blocks that are not this file's, as shown has this file's: [first line, last, words, shown
        # unchanged, the path of the spec's other file they are of], the lines and the path None for a block
        # of no file (what ReSpec adds of its own).
        rest = [None if place else [*(other[1:] if other else (None, None)), block_words(diff, block), still[n], other[0] if other else None]
                for n, (place, other, (_, block)) in enumerate(zip(blocks[1], elsewhere[1], diff.split_blocks(raws[1])))]
        return {'lines': lines, 'unrendered': None, 'unrenderedCount': len(unrendered), 'blocks': shown, 'otherBlocks': rest}
    return {'lines': lines, 'unrendered': unrendered, 'blocks': shown}


def parts_taken(ops, left, right, texts, is_beside_taken, stands=(None, None)):
    """The parts of the source's changes (ops) a rendered change takes, its lines left and right, and where
    it stands in the two texts, as part_taken() has them: [(the places among ops of the changes it is of,
    the part)]. is_beside_taken:
    the changes beside its lines instead, whole (is_beside()), for one on lines of the source that did not
    change.

    Old lines taken out of one change of the source and new ones put into the next are one part, the new
    lines in the old ones' place: a paragraph edited, with a list added before it, has its old line in the
    change the list makes and its new one in the next. As two parts, put back (Unaccept) its old line
    would stand before the list, where the first change is, not where the paragraph reads."""
    if is_beside_taken:
        return [([at], op[1:]) for at, op in enumerate(ops) if is_beside(op, (left, right), texts)]
    parts, floor = [], 0
    for at, op in enumerate(ops):
        part = part_taken(op, left, right, texts, stands)
        if not part:
            continue
        # Two parts may both reach for the one blank line between their changes: it is the first one's.
        a_low, a_high, b_low, b_high = part
        b_low = max(b_low, floor)
        floor = b_high = max(b_high, b_low)
        before = parts[-1][1] if parts else None
        if before and before[2] == before[3] and before[0] < before[1] and a_low == a_high and b_low < b_high:
            parts[-1] = (parts[-1][0] + [at], (before[0], before[1], b_low, b_high))
        elif before and before[0] == before[1] and before[2] < before[3] and b_low == b_high and a_low < a_high:
            parts[-1] = (parts[-1][0] + [at], (a_low, a_high, before[2], before[3]))
        else:
            parts.append(([at], (a_low, a_high, b_low, b_high)))
    return parts


def reviewed_parts(texts, between, blocks, between_blocks, lines, beside, unrendered):
    """How far the review of each rendered change is (lines, placed_in_source()'s, each given its share
    here), of a doc shown as it was before the review and as it is now (texts): the accepted text
    (between) lies between the two, and a change is pending while that text differs from the file on the
    change's lines, else accepted.

    accept: the parts it takes of the changes from the accepted text to the file, as the page's Accept
    names them (spliced()); unaccept: of the changes from the text before to the accepted one, as
    Unaccept does; state: 'pending' with anything to accept, else 'accepted', None where it takes none;
    earlier: how one pending stands to what was accepted of it before (earlier_accept()).
    beside: the changes placed by the changes beside their lines (parts_taken()); blocks, between_blocks:
    each text's blocks' lines, or None. Returns what is pending and no rendered change takes: unrendered
    as it is still to accept."""
    if between in texts:
        # Nothing accepted yet, or all of it: each change's own spans are what it accepts, or unaccepts.
        is_pending = between == texts[0] != texts[1]
        for placed in lines.values():
            mine = placed['spans'] if not placed.get('elsewhere') else []
            placed.update(accept=mine if is_pending else [], unaccept=[] if is_pending else mine,
                          state=None if not mine else 'pending' if is_pending else 'accepted')
        return unrendered if is_pending else []
    before, accepted, now = (text.split('\n') for text in (texts[0], between, texts[1]))
    opcodes = lambda a, b: difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    done, todo = opcodes(before, accepted), opcodes(accepted, now)
    changes = lambda ops: [op for op in ops if op[0] != 'equal']
    done_ops = slid(changes(done), [before, accepted], [blocks[0], between_blocks or []])
    todo_ops = slid(changes(todo), [accepted, now], [between_blocks or [], blocks[1]])
    taken = set()
    for key, placed in lines.items():
        if placed.get('elsewhere'):
            placed.update(accept=[], unaccept=[], state=None)
            continue
        # The change's lines in the accepted text, and where it stands there: its old ones carried forward,
        # its new ones back.
        left, right = carried(placed['left'], done), carried(placed['right'], todo, True)
        was, is_now = placed['stands']
        accept = parts_taken(todo_ops, left, placed['right'], [accepted, now], key in beside, (stood(was, done), is_now))
        unaccept = parts_taken(done_ops, placed['left'], right, [before, accepted], key in beside, (was, stood(is_now, todo, True)))
        taken.update(at for ats, _ in accept for at in ats)
        placed.update(accept=[span_of(part) for _, part in accept], unaccept=[span_of(part) for _, part in unaccept],
                      state='pending' if accept else 'accepted' if unaccept else None)
        placed['earlier'] = earlier_accept(placed['accept'], placed['unaccept'], accepted)
    return [span_of(op[1:]) for at, op in enumerate(todo_ops) if at not in taken]


def earlier_accept(accept, unaccept, accepted):
    """How a change still pending stands to what was accepted of it before (accept: its spans from the
    accepted text to the file; unaccept: from the text before to the accepted one; accepted: that text's
    lines): 'edited' where lines accepted were changed or removed since; 'part' where what waits is lines
    put beside or among them, which an accept of some of its blocks leaves as lines added since do; None
    with nothing of it accepted, or nothing pending."""
    if not accept or not unaccept:
        return None
    is_blank = lambda line: not accepted[line].strip()
    for u in unaccept:
        # What was accepted, in the accepted text's lines, less the blank lines it took at its ends.
        low, high = u['rightStart'], u['rightEnd']
        while low < high and is_blank(low):
            low += 1
        while low < high and is_blank(high - 1):
            high -= 1
        if any(max(a['leftStart'], low) < min(a['leftEnd'], high) for a in accept):
            return 'edited'
    return 'part'


def stood(line, ops, is_back=False):
    """Where a change that stands after a line of one text (0: at its top) stands in another, by the
    opcodes between the two as carried() reads them: after the line that one is there; None where it is
    not there."""
    there = carried([line, line], ops, is_back) if line else None
    return 0 if not line else there[1] if there else None


def carried(lines, ops, is_back=False):
    """Where lines [first, last] (from 1) of one text lie in another, by difflib's opcodes between the
    two (ops, the equal stretches among them; is_back: from the newer text to the older): [first, last],
    or None where none of them is there. Lines in a change go with the lines at their places on its
    other side, as part_taken() pairs them."""
    if not lines:
        return None
    start, end = lines[0] - 1, lines[1]
    found = []
    for tag, a0, a1, b0, b1 in ops:
        if is_back:
            a0, a1, b0, b1 = b0, b1, a0, a1
        low, high = max(start, a0), min(end, a1)
        if low >= high:
            continue
        if tag == 'equal':
            found.append((b0 + low - a0, b0 + high - a0))
        else:
            found.append((min(b0 + low - a0, b1), b1 if high == a1 else min(b0 + high - a0, b1)))
    first, last = min((a for a, _ in found), default=0), max((b for _, b in found), default=0)
    return [first + 1, last] if last > first else None


def block_words(diff, block):
    """A block's words as the page reads them in the doc (words() in page/rendered.js): its text as a
    browser has it, comments and tags left out, entities read."""
    return ' '.join(re.findall(r'\w+', html.unescape(re.sub(r'<[^>]*>', '', diff.COMMENT.sub('', block)))))


def block_lines(diff, text, page):
    """The lines of a Markdown text each top-level block of its render (page) comes from: [(first,
    last)], from 1, or None for a block pandoc places nowhere; None for all of them where the render
    that places them (pandoc's sourcepos) does not split into the same blocks."""
    if not text:
        return []
    placed = marked_page(diff, text)
    if placed is None:
        return None
    blocks, shown = diff.split_blocks(placed), diff.split_blocks(page)
    tag = lambda block: (re.match(r'\s*<(\w+)', block) or [None, None])[1]
    if len(blocks) != len(shown) or any(tag(a) != tag(b) for (_, a), (_, b) in zip(blocks, shown)):
        return None
    return [marked_lines(block) for _, block in blocks]


@functools.lru_cache(maxsize=24)
def marked_page(diff, text):
    """A Markdown text's render with pandoc's marks (sourcepos) in it, which say where each part comes from
    (marked_lines()), less what render() drops, as it drops it, so the two split alike; None where pandoc
    makes none."""
    placed = subprocess.run(['pandoc', '-f', 'gfm+sourcepos', '-t', 'html'], input=text.encode(), capture_output=True)
    return None if placed.returncode else diff.PAGE_WIDE_TAGS.sub('', placed.stdout.decode())


def marked_lines(block):
    """The lines a block of marked_page() comes from, (first, last), or None. A place is
    line:column-line:column; one that ends at a line's first column ends before it."""
    places = [(int(a), int(c) - (d == '1')) for value in re.findall(r'data-pos="([^"]*)"', block)
              for a, _, c, d in re.findall(r'(\d+):(\d+)-(\d+):(\d+)', value)]
    return (min(a for a, _ in places), max(max(a, c) for a, c in places)) if places else None


def slid(ops, texts, blocks):
    """The source's changes (changes_between()'s ops), each that only adds lines or only takes lines
    away moved along the equal lines around it to where it meets the fewest blocks of its text (texts,
    each split into its lines; blocks, each text's [first, last] from 1, or None), of those the nearest
    to where the line diff put it. A line diff may put a paragraph added after another as "</p>", a
    blank line, "<p>" and its text: as true as a blank line, "<p>", its text and "</p>", but its first
    line in the paragraph before, whose rendered change would take it."""
    moved = []
    for at, op in enumerate(ops):
        tag, a0, a1, b0, b1 = op
        side = 1 if a0 == a1 else 0 if b0 == b1 else None
        if side is None:
            moved.append(op)
            continue
        lines, (lo, hi) = texts[side], (op[3:5] if side else op[1:3])
        # Along the equal lines between the change before it, as moved, and the one after.
        floor = moved[-1][4 if side else 2] if moved else 0
        ceiling = ops[at + 1][3 if side else 1] if at + 1 < len(ops) else len(lines)
        shifts, up, down = [0], 0, 0
        while lo + up - 1 >= floor and lines[lo + up - 1] == lines[hi + up - 1]:
            up -= 1
            shifts.append(up)
        while hi + down < ceiling and lines[lo + down] == lines[hi + down]:
            down += 1
            shifts.append(down)
        met = lambda shift: sum(1 for place in blocks[side] if place and place[0] - 1 < hi + shift and lo + shift < place[1])
        shift = min(shifts, key=lambda shift: (met(shift), abs(shift)))
        moved.append((tag, a0 + shift, a1 + shift, b0 + shift, b1 + shift))
    return moved


def part_taken(op, left, right, texts, stands=(None, None)):
    """The part of a change of the source (changes_between()'s op) a rendered change takes, its lines
    in the new text right and in the old text left ([first, last] from 1, or None): (left start, left
    end, right start, right end), counted from 0, the ends left out; None where it takes none. Of a
    change with new lines, those in right, with the old lines that go with them as the page's
    selection takes them (spansWithin() in page/editor.js); a change that only removed lines, within
    right; and else its old lines in left alone, removed, its new lines left to the change they
    render in (a removed paragraph's lines and the next one's, rewrapped, can be one change of the
    source). Of a change that only adds lines or only takes lines away, the blank lines beside the
    part taken go with it (texts, each split into its lines): they render nothing, and left behind
    they would be a change no rendered one takes. So do they of blocks added alone (no left) in a change
    that also replaces lines, and no old line goes with those: the lines replaced are another block's, a
    paragraph wrapped anew beside the added one, and taken they would leave the older text without it.
    stands: where the change stands in each text, after which of its lines (None: not known), for blocks
    added alone to go in there among the lines replaced, and removed ones to be put back there."""
    _, a0, a1, b0, b1 = op
    if right:
        start, end = right[0] - 1, right[1]
        if b1 > b0 and max(b0, start) < min(b1, end):
            first, last = max(b0, start), min(b1, end)
            if a0 == a1:
                first, last = with_blanks(texts[1], first, last, b0, b1)
                return a0, a1, first, last
            if not left:
                return added_alone(texts[1], op, first, last, stands[0])
            # In a change that replaces lines, its new lines take the place of its own old ones there, not
            # of those at their places: an item edited under one added has the added one's place, and by
            # that would stand beside its old self. With none of its old lines there, the lines replaced
            # are another change's, and its new ones go in before them or after, as its old ones lie.
            low, high = max(a0, left[0] - 1), min(a1, left[1])
            if low < high:
                return low, high, first, last
            return put_in(texts[1], op, first, last, left[1] > a0)
        if b1 == b0 and start < b0 < end:
            return a0, a1, b0, b1
    if left and max(a0, left[0] - 1) < min(a1, left[1]):
        first, last = max(a0, left[0] - 1), min(a1, left[1])
        if b0 == b1:
            first, last = with_blanks(texts[0], first, last, a0, a1)
        elif not right and stands[1] is not None and stands[1] >= b1:
            # Blocks removed alone that stood after the lines put in their change's place, another block's:
            # put back (Unaccept), they stand there again, the blank line before them with them.
            while first > max(a0 - 1, 0) and not texts[0][first - 1].strip():
                first -= 1
            return first, last, b1, b1
        else:
            # Old lines removed alone stand before the lines put in their change's place, another block's: the
            # blank lines after them go with them, one right outside the change if need be, but the text's
            # last, so that put back (Unaccept) they do not run into those.
            while last < min(a1 + 1, len(texts[0]) - 1) and not texts[0][last].strip():
                last += 1
        return first, last, b0, b0
    return None


def added_alone(lines, op, first, last, stands=None):
    """The part blocks added alone take of a change of the source that also replaces lines (op; their
    new lines first..last, as part_taken() counts them, lines the new text's): those lines and no old
    one, put where the change stands in the old text (stands, after which of its lines): before the lines
    replaced, after them, or among them. Where that is not known, after them where the new lines end the
    change, else before the ones at their place. The blank lines that part them from the lines replaced
    go with them (put_in())."""
    _, a0, a1, b0, b1 = op
    if stands is not None and not a0 < stands < a1:
        return put_in(lines, op, first, last, stands >= a1)
    if stands is not None:
        while last < b1 and not lines[last].strip():
            last += 1
        return stands, stands, first, last
    if last == b1:
        return put_in(lines, op, first, last, True)
    while last < b1 and not lines[last].strip():
        last += 1
    at = min(a0 + first - b0, a1)
    return at, at, first, last


def put_in(lines, op, first, last, is_after):
    """New lines first..last of a change of the source (op; lines, the new text's) that take no old line's
    place: put in before the lines the change replaces, or after them (is_after), with the blank lines
    that part them from those, the ones after them, or before them: within the change, or one right
    outside it (the line there is in no change), but the text's last."""
    _, a0, a1, b0, b1 = op
    if is_after:
        while first > max(b0 - 1, 0) and not lines[first - 1].strip():
            first -= 1
        return a1, a1, first, last
    while last < min(b1 + 1, len(lines) - 1) and not lines[last].strip():
        last += 1
    return a0, a0, first, last


def with_blanks(lines, first, last, start, end):
    """Lines first..last (from 0, the end left out) with the blank lines beside them, within start..end."""
    while first > start and not lines[first - 1].strip():
        first -= 1
    while last < end and not lines[last].strip():
        last += 1
    return first, last


def is_beside(op, sides, texts):
    """Whether a change of the source (changes_between()'s op) meets a rendered change's lines (sides,
    its left and right as part_taken() has them) in either text, or the blank lines around them (texts,
    each split into its lines)."""
    for span, lines, text in zip((op[1:3], op[3:5]), sides, texts):
        if lines:
            first, last = lines
            while first > 1 and not text[first - 2].strip():
                first -= 1
            while last < len(text) and not text[last].strip():
                last += 1
            if touches(span, first, last):
                return True
    return False


def span_of(part):
    return dict(zip(('leftStart', 'leftEnd', 'rightStart', 'rightEnd'), part))


def is_other(path):
    """Whether the file is an agent's own (one of agent_homes) or a temporary one, not the work's.
    One under an agent's folder in a git work tree of its own, a skill kept in its repository say, is
    the work's."""
    if path.startswith(agent_homes) and repository_top(os.path.dirname(path)):
        return False
    return path.startswith(other_roots)


def other_kind(path):
    """What a file not the work's is (is_other()), for the doc page's list to say: the agent's 'memory', its
    'notes' for other sessions, a 'handoff' of a session's state, another file of its 'own', or a 'temporary'
    one."""
    if not path.startswith((*agent_homes, app_home)):
        return 'temporary'
    folders = path.split('/')[:-1]
    return next((kind for folder, kind in (('memory', 'memory'), ('side-session-notes', 'notes'), ('handoffs', 'handoff'))
                 if folder in folders), 'own')


def is_rendered(path, is_spec=False):
    """Whether the page shows the file rendered: a Markdown file, or one of a ReSpec spec."""
    return is_spec or path.lower().endswith(rendered_endings)


def doc_title(path, place, place_signature):
    """The title of the Markdown doc at path, its text at place, remembered until it changes: its first heading
    of the first level, as words. None for a doc with none, and for any other file."""
    if not is_rendered(path) or place_signature == '-':
        return None
    slot = (str(place), place_signature)
    if slot not in titles:
        if len(titles) > cached_answers:
            titles.clear()
        try:
            with open(place, 'rb') as doc:
                titles[slot] = title_in(doc.read(titled_bytes).decode(errors='replace'))
        except OSError:
            return None
    return titles[slot]


def title_in(text):
    """The words of the first heading of the first level in the Markdown text, past its front matter and what is
    fenced as code; None where it has none."""
    lines = text.splitlines()
    if lines and lines[0].rstrip() == '---' and '---' in [line.rstrip() for line in lines[1:]]:
        lines = lines[[line.rstrip() for line in lines[1:]].index('---') + 2:]
    fence = None
    for line, after in zip(lines, [*lines[1:], '']):
        mark = re.match(r' {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)', line)
        if fence:
            # Closed by as long a run of the same character, with nothing after it.
            fence = None if mark and mark[1].startswith(fence) and not mark[2].strip() else fence
            continue
        if mark:
            fence = mark[1]
            continue
        heading = re.match(r' {0,3}#[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$', line)
        under = heading or line.strip() and not line.startswith(('    ', '\t')) and re.match(r' {0,3}=+[ \t]*$', after)
        words = words_of(heading[1] if heading else line) if under else ''
        if words:
            return words
    return None


def words_of(markdown):
    """A heading's Markdown as the words it reads as: no marks of code or emphasis, a link as its text."""
    linked = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', markdown)
    linked = re.sub(r'\[([^\]]+)\](?:\([^)]*\)|\[[^\]]*\])', r'\1', linked)
    # The text between code spans, the marks of each, and what it holds, which is shown as written.
    pieces = re.split(r'(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)', linked)
    for at in range(0, len(pieces), 3):
        piece = re.sub(r'(?<!\\)(?:\*{1,3}(?=\S)|(?<=\S)\*{1,3}|(?<!\w)_{1,3}(?=\S)|(?<=\S)_{1,3}(?!\w)|~~)', '', pieces[at])
        piece = re.sub(r'</?[A-Za-z][^>]*>', '', piece)
        pieces[at] = html.unescape(re.sub(r'\\([!-/:-@\[-`{-~])', r'\1', piece))
    return ' '.join(''.join(piece for at, piece in enumerate(pieces) if at % 3 != 1).split())


def reviews_made(session):
    """The reviews the session made that a reader would open from its page, (name, what it is of), the newest
    first: not its closed rounds, which that page has a way to, nor a view of another review, nor one of a
    folder that is gone."""
    names = [name for name in owned(session) if not name.startswith('round-')]
    views = dict(all_views()) if names else {}
    made = [(name, info_of(store / name)) for name in names if name not in views]
    there = [(name, info) for name, info in made if os.path.isdir(info.get('repo') or '/')]
    return sorted(there, key=lambda each: each[1].get('updated') or '', reverse=True)


def files_shown(name):
    """How many files the review shows, and whether it is of docs alone: {files, isDocs}, remembered until its
    record or its scope changes."""
    place = store / name
    try:
        mark = (place / 'files').stat().st_mtime_ns, signature(place / 'review/scope.json')
    except OSError:
        return {'files': 0, 'isDocs': False}
    kept = shown_counts.get(name)
    if not kept or kept[0] != mark:
        review = Review(name)
        paths, is_docs = review.scope()
        top = review.top()
        held = [file for _, file in review.entries()
                if review.in_scope({'path': file['path'], 'movedFrom': None}, paths, is_docs, top)]
        kept = shown_counts[name] = (mark, {'files': len(held), 'isDocs': is_docs})
    return kept[1]


@functools.lru_cache(maxsize=512)
def committed_hash(top, commit, name):
    """The hash of a file's text at the commit, as committed_text() reads it."""
    return sha(committed_text(top, commit, name))


def checked_out(top, commit, name, is_link=False):
    """A file's bytes at the commit as checking it out writes them, the repository's line endings and
    filters applied (Git LFS's say), else, where a filter fails, as git keeps them; a link's target as
    git keeps it. None where there is none."""
    spec = f'{commit}:{name}'
    data = None if is_link else git(top, 'cat-file', '--filters', spec)
    return data if data is not None else git(top, 'cat-file', 'blob', spec)


def kept_checked_out(top, commit, name):
    """checked_out(), its answer kept: for what each listing reads of a commit named by its whole hash, which
    stays as it is. No file there is asked again, as git may have failed."""
    slot = (str(top), commit, name)
    data = texts_checked_out.get(slot)
    if data is None:
        data = checked_out(top, commit, name)
        if data is not None:
            if len(texts_checked_out) >= 64:
                texts_checked_out.clear()
            texts_checked_out[slot] = data
    return data


def committed_text(top, commit, name):
    """A file's text at the commit, a link's as a link's text; None where there is none."""
    listed = git(top, 'ls-tree', '-z', commit, '--', name)
    is_link = bool(listed) and listed.startswith(link_mode + b' ')
    data = checked_out(top, commit, name, is_link) if listed else None
    return None if data is None else link_mark + data if is_link else data


def owned(session):
    """The reviews made from the session (a git review it ran, say): their comments reach it as its own do."""
    return [name for kind in kinds() for name in kind.owned_by(session)]


def reader_of(name):
    """The session that last opened the review from its row, where that is not the one that made it
    (review/reached-by): the one its comments reach. '' where none did. A view of another review (a PR's or
    a CL's since an older version of it) has that one's."""
    name = viewed(name)
    try:
        reader = (store / name / 'review' / 'reached-by').read_text().strip()
    except OSError:
        return ''
    return reader if re.fullmatch(r'[\w-]+', reader) else ''


def heard(session):
    """The reviews whose comments reach the session: its own, the ones it made that no other session has
    opened from its row since, and the ones made by another that it has."""
    readers = {place.parent.parent.name: reader_of(place.parent.parent.name) for place in store.glob('*/review/reached-by')}
    # A view's comments reach where the review it is a view of reaches.
    readers.update({view: readers[of] for view, of in all_views() if of in readers})
    names = [session] + owned(session) + [name for name, reader in readers.items() if reader == session]
    return [name for name in dict.fromkeys(names) if readers.get(name) in (None, '', session)]


def reach(name, session):
    """Ties the review's comments to the session that opens it from its row; the one that made it again
    takes them back by making it again (review.py --git). A view's, the review's it is a view of, with
    that one's own."""
    name = viewed(name)
    place = store / name / 'review' / 'reached-by'
    made_by = Review(name).source.reached_session()
    if session == made_by or not re.fullmatch(r'[\w-]+', session or ''):
        place.unlink(missing_ok=True)
    elif reader_of(name) != session:
        place.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(place, session.encode())


def all_views():
    """The views of another review, of every kind, each with that one's name (a PR's or a CL's since an older
    version of it, with the whole change's)."""
    return [pair for kind in kinds() if hasattr(kind, 'tied_views') for pair in kind.tied_views()]


def viewed(name):
    """The review the one named is a view of, whose session its comments reach; else that one."""
    return dict(all_views()).get(name, name)


def sessions():
    """Every review with a record, of every kind, the one edited last first."""
    found = []
    for kind in kinds():
        for folder, data in kind.records():
            if (folder / 'files').is_dir():
                found.append({'session': folder.name, 'title': data.get('title') or 'Claude session',
                              'updated': data.get('updated') or '', 'files': len(list((folder / 'files').glob('*.json')))})
    return sorted(found, key=lambda s: s['updated'], reverse=True)


def listed_reviews():
    """The sessions and git reviews with a record, for the server's index: each one's title, where
    its page is, how many files it changed, and when it was last active (edited, reviewed or
    commented)."""
    rows = []
    for s in sessions():
        folder = store / s['session']
        # Its kind's own file (a PR's and Google Docs' reviews written again on each run), then the page's.
        marks = [folder / 'session.json', folder / 'git.json', folder / 'revisions.json', folder / 'gdocs.json',
                 folder / 'review/journal.json', folder / 'review/comments.json', folder / 'review/sent.jsonl']
        rows.append({'name': s['title'], 'href': f's/{s["session"]}/',
                     'counts': [f'{s["files"]} file{"" if s["files"] == 1 else "s"}'],
                     'when': max((f.stat().st_mtime for f in marks if f.exists()), default=0)})
    return {'title': "Claude's edits", 'rows': rows,
            'note': 'Every session and git review with a record in ~/.redpen/code, the last active first.'}


def shared(name):
    """A module of redpen's base, ../base/<name>.py, loaded by its path, as python -I keeps this
    script's folder off the path; the server's own copy, when it is the server that runs this code."""
    module = sys.modules.get(f'redpen_base_{name}')
    if not module:
        spec = importlib.util.spec_from_file_location(f'redpen_base_{name}', here.parent / 'base' / f'{name}.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[spec.name] = module
    return module


def kept_lock(h):
    """The lock the records' reads and writes take turns under: the server keeps it, as this code
    comes and goes. Its key is no review's name in the server's other part."""
    return h.server.locks.setdefault('/code', threading.Lock())


def send(h, status, body, kind='text/plain; charset=utf-8', cache='no-store'):
    h.send_response(status)
    h.send_header('Content-Type', kind)
    h.send_header('Content-Length', str(len(body)))
    h.send_header('Cache-Control', cache)
    h.end_headers()
    if h.command != 'HEAD':
        h.wfile.write(body)


def send_json(h, value, status=200):
    send(h, status, json.dumps(value).encode(), 'application/json')


def page_code():
    """What the review page's own code is now, by its files' signatures, the colours it shares with the
    other pages too (shared_tokens)."""
    return ' '.join([*(signature(place) for place in sorted((here / 'page').rglob('*')) if place.suffix in ('.html', '.js', '.css')),
                     signature(shared_tokens)])


def send_file(h, root, name, cache='no-store'):
    target = (root / name).resolve()
    if root.resolve() not in target.parents or not target.is_file():
        raise Refusal(404, 'Not found.')
    send(h, 200, target.read_bytes(), types.get(target.suffix, 'application/octet-stream'), cache)


def send_source(h, session, name, path):
    """A file of the review's tree, its path from the top, as one of the review's texts has it (see
    side_text()), or as it is with the lines a thread quotes (was-<name>, quoted()), for the frame a spec
    renders in (rendered_spec()): with ?render=1, the spec's entry file, marked (../base/respec.py) and with
    RENDER after it; with ?rp=1, an include, marked."""
    path = os.path.normpath(path)
    with kept_lock(h):
        review = Review(session)
        top = review.top()
        place = os.path.join(top or '/', path)
        if not top or os.path.isabs(path) or path.startswith('..') or not os.path.realpath(place).startswith(os.path.realpath(top).rstrip('/') + '/'):
            raise Refusal(404, 'Not found.')
        data = review.quoted_text(place, name[4:]) if name.startswith('was-') else review.side_text(place, name)
    if data is None:
        raise Refusal(404, 'Not found.')
    query = urllib.parse.urlsplit(h.path).query
    if path.lower().endswith('.html') and query in ('render=1', 'rp=1'):
        respec = shared('respec')
        try:
            data = respec.marked(data.decode(), path).encode()
        except UnicodeDecodeError:
            pass
        if query == 'render=1':
            data += f'<script>{respec.RENDER}</script>'.encode()
    send(h, 200, data, types.get(os.path.splitext(path)[1].lower()) or mimetypes.guess_type(path)[0] or 'application/octet-stream')


def framed(path):
    """Whether a GET of path is answered on localhost too (see ../base/server.py), where a spec renders, on
    another origin than the page's: a review's sources alone (send_source()), so a spec's own scripts read
    none of its state."""
    return bool(re.fullmatch(r'/api/[\w-]+/src/(?:orig|base|disk|was-[0-9a-f]{40})/.+', path))


def respond(h, method):
    """Answers a request redpen's server (../base/server.py) hands on, its path the one within /code.
    That a page of the server's own asks, the server has checked."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(h.path).path)
    try:
        if method != 'POST':
            return get(h, path)
        length = int(h.headers.get('Content-Length') or 0)
        # A spec's render runs to megabytes, and so may a file edited; anything else the page posts is small.
        if not 0 < length <= (64 << 20 if path.endswith(('/renders', '/edit')) else 1 << 20):
            raise Refusal(400, 'No request body.')
        try:
            body = json.loads(h.rfile.read(length))
        except ValueError:
            raise Refusal(400, 'The request body is not JSON.')
        if not isinstance(body, dict):
            raise Refusal(400, 'The request body is not an object.')
        # A read, but of a list of folders too long for a query; without the lock, as top_of() says.
        found = re.fullmatch(r'/api/([\w-]+)/folders', path)
        if found:
            return send_json(h, listed_folders(top_of(h, found.group(1)), body.get('folders')))
        # A read too, of a quote as long.
        found = re.fullmatch(r'/api/([\w-]+)/quoted/([0-9a-f]{16})', path)
        if found:
            return send_json(h, quoted(h, found.group(1), found.group(2), body))
        # A page loaded before these were any forge's asks for them as github-….
        found = re.fullmatch(r'/api/([\w-]+)/(?:((?:forge|github)-(?:push|submit|resolve|catch-up|version))|(gdocs-publish|gdocs-refresh))', path)
        if found:
            return send_json(h, elsewhere(h, found.group(1), found.group(3) or found.group(2).replace('github-', 'forge-'), body))
        found = re.fullmatch(r'/api/([\w-]+)/commit', path)
        if found:
            return send_json(h, page_commit(h, found.group(1), body))
        with kept_lock(h):
            return post(h, path, body)
    except Refusal as e:
        send_json(h, {'error': str(e)}, e.status)


def get(h, path):
    # The page and its Rendered view's frame link the colours as one of the page's files.
    if path == '/page/tokens.css':
        return send_file(h, shared_tokens.parent, shared_tokens.name)
    if path.startswith('/page/'):
        return send_file(h, here / 'page', path[6:])
    if path.startswith('/vs/'):
        return send_file(h, here / 'vendor/monaco', path[1:], 'public, max-age=86400')
    found = re.fullmatch(r'/s/([\w-]+)(/?)', path)
    if found:
        review = Review(found.group(1))
        if not found.group(2):
            h.send_response(301)
            h.send_header('Location', f'{found.group(1)}/')
            h.send_header('Content-Length', '0')
            h.end_headers()
            return
        # What its kind does as its page loads (a git review finds its files anew behind the page).
        review.source.on_page_load(kept_lock(h))
        # The page says what code it is made of: it knows its code changed even when it did not start.
        page = (here / 'page' / 'page.html').read_bytes().replace(
            b'<meta name="redpen-code" content="">', f'<meta name="redpen-code" content="{page_code()}">'.encode())
        return send(h, 200, page, types['.html'])
    found = re.fullmatch(r'/api/([\w-]+)/plain', path)
    if found:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
        return send_json(h, unchanged_text(top_of(h, found.group(1)), (query.get('path') or [None])[0]))
    found = re.fullmatch(r'/api/([\w-]+)/rendered/([0-9a-f]{16})', path)
    if found:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
        named = [(query.get(name) or [None])[0] for name in ('left', 'right')]
        if not all(name in sides for name in named):
            raise Refusal(400, 'No such text.')
        # The texts read under the lock, rendered without it: pandoc takes a while.
        with kept_lock(h):
            review = Review(found.group(1))
            opened = review.opened(found.group(2))
            texts = [opened['texts'][name]['text'] for name in named]
            # The doc before the review against the file now: the accepted text says how far each change is.
            between = opened['texts']['base']['text'] if named == ['orig', 'disk'] else None
            top = review.top()
            index = spec_index(opened['path'], top, review.spec_commits())
            sources = [review.spec_sources(index, name) for name in named] if index else None
        # Each text's images as it has them, read without the lock as the renders are: written whole.
        images = [side_image(review, name) for name in named]
        if index:
            return send_json(h, rendered_spec(review.folder, opened['path'], texts, top, index, sources, named, images, between))
        return send_json(h, rendered(opened['path'], *texts, images, between))
    found = re.fullmatch(r'/api/([\w-]+)/copy/([0-9a-f]{16})', path)
    if found:
        # What Copy offers of the file; or, asked as=md or as=rich, its text as one of its sides has it.
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
        kind, side = (query.get('as') or [None])[0], (query.get('side') or ['disk'])[0]
        if kind not in (None, 'md', 'rich') or side not in sides:
            raise Refusal(400, 'No such copy.')
        with kept_lock(h):
            review = Review(found.group(1))
            opened = review.opened(found.group(2))
            extra = review.source.listing_extra()
        if not kind:
            return send_json(h, {'options': copy_options(opened['path'], extra, getattr(review.source, 'forge', None))})
        return send_json(h, copied_text(opened['path'], opened['texts'][side]['text'], extra, kind == 'rich', side_image(review, side)))
    found = re.fullmatch(r'/api/([\w-]+)/src/(orig|base|disk|was-[0-9a-f]{40})/(.+)', path)
    if found:
        return send_source(h, *found.groups())
    found = re.fullmatch(r'/api/([\w-]+)/(files|journal|outline|commit|drafts|file/([0-9a-f]{16}))', path)
    if not found:
        raise Refusal(404, 'Not found.')
    if found.group(2) == 'files' and 'away=1' in urllib.parse.urlsplit(h.path).query.split('&'):
        # The page was away (came forward, or went without an answer for a while): its kind does what it
        # does as its page loads, before the list is read, without the lock as there.
        Review(found.group(1)).source.on_page_load(kept_lock(h))
    if found.group(2) == 'files':
        Review(found.group(1)).ask_git()
    # Sent once the lock is let go: a page slow to take its answer holds up no other.
    return send_json(h, answered(h, found))


def answered(h, found):
    """What a page's read of its review's records gets (found, the match of its path in get()), read under
    the records' lock."""
    with kept_lock(h):
        # Read under the lock: a git review may have been carried over to another base meanwhile.
        review = Review(found.group(1))
        if found.group(2) == 'files':
            # What a commit took of the session's changes is accepted before the list is read; a git review
            # whose HEAD moved while its page is open is carried over behind it, as its page loading does.
            review.source.checkpoint()
            review.source.on_poll(kept_lock(h))
            review.source.take_others_changes()
            return {**review.listing(), 'committed': review.last_commit()}
        if found.group(2) == 'journal':
            # A session's History is of its current round, a closed round's of what went with it.
            if review.source.kind == 'session':
                return KINDS['round'].history(review)
            if review.source.kind == 'round':
                return KINDS['round'].history(Review(review.source.of['session']), review.source.of['group'])
            return review.journal_shown()
        if found.group(2) == 'outline':
            return review.outline_shown()
        if found.group(2) == 'commit':
            return review.commit_plan()
        if found.group(2) == 'drafts':
            # A PR's or a CL's review's drafts for its forge, as text to post there by hand (Copy drafts).
            if not getattr(review.source, 'forge', None):
                raise Refusal(400, 'Not a review of a PR or a CL: it has no drafts to copy.')
            return review.source.drafts_text()
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
        return review.opened(found.group(3), query.get('texts') == ['none'])


def top_of(h, session):
    """Where the review's tree starts, read under the lock; what is under it is read without, so a
    large repository's slow listing holds up no other request, of this review or another."""
    with kept_lock(h):
        return Review(session).top()


def elsewhere(h, session, what, body):
    """What a review does in another place: a PR's or a CL's Push of its drafts, Submit of the review, Resolve
    of a thread, catching up with the change there (behind), or an older version of it to show what changed
    since (its commit fetched), each as its forge does it or refuses it
    (class Forge in plugins/revisions.py); a review of Google Docs' Publish or ↻ Google Docs. That place is
    asked without the lock, which the record's reads and writes take, so no other review waits on it."""
    lock = kept_lock(h)
    with lock:
        source = Review(session).source
    # Resolve's text: a quick reply's word, where a reply resolves the thread (a CL's on Gerrit).
    doings = {'forge-push': lambda: source.push(lock),
              'forge-submit': lambda: source.submit(body.get('event'), lock),
              'forge-resolve': lambda: source.settle(body.get('id'), body.get('resolved') is True, lock,
                                                     body['text'] if isinstance(body.get('text'), str) else None),
              'forge-catch-up': lambda: source.catch_up(lock),
              'forge-version': lambda: source.choose_version(body.get('id'), lock),
              'gdocs-publish': lambda: source.publish(lock),
              'gdocs-refresh': lambda: source.refresh(lock)}
    if what.startswith('forge-') and not getattr(source, 'forge', None):
        raise Refusal(400, 'Not a review that does that: a PR\'s review pushes to GitHub, a CL\'s to Gerrit.')
    if what.startswith('gdocs-') and source.kind != 'gdocs':
        raise Refusal(400, 'Not a review that does that: a review of Google Docs publishes to them.')
    return doings[what]()


def page_commit(h, session, body):
    """The page's Commit. The review takes the lock for its records alone and lets git run without it
    (Review.commit()), so a commit whose hooks take a while holds up no other request."""
    lock = kept_lock(h)
    with lock:
        review = Review(session)
    if getattr(review.source, 'is_read_only', False):
        raise Refusal(400, 'A closed round is to read: its changes are committed.')
    return review.commit(body.get('top'), body.get('paths'), body.get('message'), body.get('push') is True, lock)


def open_outside(url):
    """Opens a page of the web in the default browser, for the page in the Claude app's Browser pane: a
    forge's thread, where the user is signed in. An http(s) address alone; the server's own check of the
    asking page's origin keeps other pages from asking."""
    if not isinstance(url, str) or not re.match(r'https?://[^\s/]+', url) or any(c.isspace() for c in url):
        raise Refusal(400, 'Not an address of the web.')
    return subprocess.run(['open', url] if sys.platform == 'darwin' else ['xdg-open', url],
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=10).returncode == 0


def post(h, path, body):
    found = re.fullmatch(r'/api/([\w-]+)/(apply-files|apply-item|accept-all|apply|edit|flip|comment|uncomment|edit-comment|accept-draft|unaccept-draft|draft-thread|resolves|send|resolve|describe'
                         r'|review-text|commit-ask|unscope|renders|round|open)', path)
    if not found:
        raise Refusal(404, 'Not found.')
    if found.group(2) == 'open':
        return send_json(h, {'opened': open_outside(body.get('url'))})
    review = Review(found.group(1))
    if found.group(2) == 'round':
        # The page of a round a commit closed, asked from the session's page or another round's: its record,
        # made unless it is there.
        of = Review(review.source.of['session']) if review.source.kind == 'round' else review
        return send_json(h, {'name': KINDS['round'].made(of, body.get('id'))})
    if getattr(review.source, 'is_read_only', False) and found.group(2) in (
            'apply', 'apply-files', 'accept-all', 'apply-item', 'edit', 'flip', 'commit-ask', 'unscope'):
        raise Refusal(400, 'A closed round is to read: its changes are committed.')
    # On a closed round's page, what is said in a thread of the session's review goes to that review.
    if review.source.kind == 'round' and found.group(2) in ('comment', 'resolve', 'uncomment', 'edit-comment'):
        review = review.source.forwarded(found.group(2), body) or review
    if found.group(2) == 'apply':
        return send_json(h, review.apply(body.get('key'), body.get('action'), body.get('change'), body.get('expected')))
    if found.group(2) == 'edit':
        return send_json(h, review.edit(body.get('key'), body.get('text'), body.get('expected')))
    if found.group(2) == 'apply-files':
        return send_json(h, review.apply_files(body.get('keys'), body.get('action'), body.get('signatures'), body.get('folder'),
                                               body.get('generated') is True))
    if found.group(2) == 'accept-all':
        return send_json(h, review.accept_all(body.get('signatures')))
    if found.group(2) == 'apply-item':
        return send_json(h, review.apply_item(body.get('index'), body.get('time'), body.get('signatures')))
    if found.group(2) == 'describe':
        return send_json(h, review.describe(body.get('what')))
    if found.group(2) == 'review-text':
        # A PR review's text, as the user left it on the page.
        return send_json(h, review.set_review_text(body.get('body'), 'user'))
    if found.group(2) == 'renders':
        return send_json(h, review.keep_renders(body.get('renders')))
    if found.group(2) == 'commit-ask':
        return send_json(h, review.ask_commit(body.get('redraft') is True))
    if found.group(2) == 'unscope':
        review.set_scope([])
        return send_json(h, {})
    if found.group(2) == 'flip':
        return send_json(h, review.flip(body.get('id')))
    if found.group(2) == 'comment':
        return send_json(h, review.comment(body))
    if found.group(2) == 'send':
        return send_json(h, review.send_now())
    if found.group(2) == 'resolve':
        review.resolve(body.get('id'))
        return send_json(h, {})
    if found.group(2) == 'edit-comment':
        review.edit_comment(body.get('id'), body.get('text'))
        return send_json(h, {})
    if found.group(2) == 'accept-draft':
        review.accept_draft(body.get('id'))
        return send_json(h, {})
    if found.group(2) == 'unaccept-draft':
        review.unaccept_draft(body.get('id'))
        return send_json(h, {})
    if found.group(2) == 'draft-thread':
        return send_json(h, review.draft_thread(body.get('id'), body.get('answer')))
    if found.group(2) == 'resolves':
        # A draft of a reply's Resolved, ticked or not: whether its thread is resolved once it is posted.
        set_resolves = getattr(review.source, 'set_resolves', None)
        if not set_resolves:
            raise Refusal(400, 'Not a review whose replies resolve threads.')
        set_resolves(body.get('id'), body.get('resolved') is True)
        return send_json(h, {})
    review.uncomment(body.get('id'))
    send_json(h, {})


class Names:
    """review.py's names, as its plugins read them (redpen.<name>), each looked up when it is read: a plugin
    is loaded with this script, wherever this script was loaded from (the server, the command, a test)."""

    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


def load_kinds():
    """The kinds of review, plugins/<kind>.py, by their KIND, each with review.py's names in it as redpen.
    A kind has: opened(review), its Source for the review if the record is its kind's, else None; and
    info_of(record), records() and owned_by(session) (see plugins/git.py). The server loads them again
    with this script whenever one changes (../base/server.py's sources())."""
    found = {}
    for place in sorted((here / 'plugins').glob('*.py')):
        spec = importlib.util.spec_from_file_location(f'redpen_code_{place.stem}', place)
        module = importlib.util.module_from_spec(spec)
        module.redpen = Names()
        spec.loader.exec_module(module)
        found[module.KIND] = module
    return found


KINDS = load_kinds()


def kinds():
    """The kinds of review in the order they are tried: a session's, which takes any record, last."""
    return sorted(KINDS.values(), key=lambda kind: kind.ORDER)


def info_of(record):
    """What the review in the record is of, as its kind keeps it: {title, updated, ...}."""
    return next((info for kind in kinds() for info in [kind.info_of(record)] if info is not None), {})


# The command's and the tests' way to a git review (plugins/git.py).
git_review = KINDS['git'].git_review


def main():
    parser = argparse.ArgumentParser(description='Review a Claude Code session\'s edits on a page.')
    parser.add_argument('--session', default=os.environ.get('CLAUDE_CODE_SESSION_ID') or os.environ.get('CODEX_THREAD_ID')
                        or os.environ.get('OPENCODE_SESSION_ID', ''))
    parser.add_argument('--port', type=int)
    parser.add_argument('--prompt-hook', action='store_true')
    parser.add_argument('--wait', action='store_true')
    parser.add_argument('--count-comments', action='store_true')
    parser.add_argument('--answer', metavar='ID')
    parser.add_argument('--outline', nargs='?', const='', metavar='REVIEW')
    parser.add_argument('--draft', metavar='REVIEW',
                        help="keep the comments on stdin, JSON, as drafts for GitHub or Gerrit on the page of a PR's or a CL's review")
    parser.add_argument('--threads', metavar='REVIEW',
                        help="print the threads a PR's or a CL's review has on GitHub or Gerrit, each with its id and its place")
    parser.add_argument('--generated', nargs='+', metavar='PATH')
    parser.add_argument('--accept-all', action='store_true', help="accept what is pending of every file of the session's review")
    # Not --describe, the flag of the mod that asked by a prompt in the chat: that mod, loaded until a
    # session reloads its plugins, now fails to ask, as it should, not posting this question there.
    parser.add_argument('--ask-overview', action='store_true',
                        help="print the question for an overview, logged as handed over, if the session's review needs one")
    parser.add_argument('--ask-commit', action='store_true',
                        help='print the question that drafts the commit messages, while the page asks for them')
    parser.add_argument('--commit-message', action='store_true',
                        help='keep the drafted commit messages, JSON {work tree: message} from stdin, for the page')
    parser.add_argument('--commit-message-failed', metavar='WHY',
                        help="the question for the commit messages brought none: the page's ask waits no more, and says why")
    parser.add_argument('--drop-ask', action='store_true',
                        help='the question for an overview brought none: the ask waits no more')
    parser.add_argument('--change', metavar='PATH[:LINE]')
    parser.add_argument('--scope', nargs='*', metavar='PATH',
                        help="scope the session's review to these paths, a patch of its work, or with --git the review "
                             "to these files and folders, and print its page; none: the whole again")
    parser.add_argument('--current', nargs='*', metavar='PATH',
                        help="the page of the review that shows the session's work now: the git review it made last "
                             "if that holds every PATH (with none: if it was made after the session's last edit), "
                             "else the session's own; a line of JSON says which, before the URL")
    parser.add_argument('--round', nargs='?', const='', metavar='COMMIT',
                        help="the page of the round of the session's review that COMMIT closed, what it took of the "
                             "session's changes, to read; with no COMMIT, lists the closed rounds")
    parser.add_argument('--git', nargs='?', const='.', metavar='REPO')
    parser.add_argument('--base', metavar='REV', help="default: the branch's upstream, else HEAD")
    parser.add_argument('--head', metavar='REV',
                        help='with --git: the review of base..head, two revisions, no work tree (plugins/revisions.py)')
    parser.add_argument('--pr', metavar='PR', help='with --head: the GitHub PR they are, its URL, owner/repo#N, or N'),
    parser.add_argument('--cl', metavar='CL',
                        help="with --git: the Gerrit CL the head is, its number, its URL or crrev.com/c/N; with no --head, the "
                             "branch depot_tools keeps the CL on, else HEAD; with no --base, the head's parent")
    parser.add_argument('--tree', action='store_true',
                        help="with --cl: the CL's commit with the work tree's edits not committed yet, the CL's threads at "
                             "their lines there; a review of its own beside the CL's")
    parser.add_argument('--docs', action='store_true',
                        help='with --git: scope the review to its Markdown files and ReSpec specs, shown rendered')
    parser.add_argument('--gdocs', metavar='EXPORT',
                        help="the review of Google Docs against their Markdown, gdocsync's export (plugins/gdocs.py)")
    parser.add_argument('--publish', metavar='CMD',
                        help='with --gdocs: what Publish runs for each doc with accepted changes, {file} its name and '
                             "{target} the Google Doc's text with them taken in (gdocsync's push --target, then export)")
    parser.add_argument('--refresh', metavar='CMD', help="with --gdocs: what ↻ Google Docs runs (gdocsync's export)")
    args = parser.parse_args()
    # The hook reads the record alone, and no change to the server's code can fail it.
    if args.prompt_hook:
        return prompt_hook()
    if args.wait:
        return wait(args.session)
    if args.count_comments:
        return count_comments(args.session)
    if args.answer:
        return answer(args.session, args.answer, args.change)
    if args.outline is not None:
        return outline(args.outline or args.session)
    if args.draft or args.threads:
        # The session drafting or reading a CL's threads works the CL: the page's asks reach it, wherever the
        # tab came from (the row, or moved there by hand), as they reach the one that opened it from its row.
        try:
            reach(args.draft or args.threads, args.session)
        except (Refusal, OSError):
            pass
        return draft(args.draft) if args.draft else forge_threads(args.threads)
    if args.generated:
        return print('\n'.join(sorted(generated_paths([os.path.abspath(path) for path in args.generated]))))
    if args.ask_overview:
        return describe_if_needed(args.session)
    if args.accept_all:
        entry = accepted_all(args.session, args.port)
        return print(f"Accepted {entry['files']} file{'s' if entry['files'] != 1 else ''}.")
    if args.drop_ask:
        return Review(args.session).drop_ask()
    if args.ask_commit or args.commit_message or args.commit_message_failed is not None:
        return commit_draft(args.session, args.commit_message, args.commit_message_failed)
    if args.round is not None:
        # The round a commit closed, named by the commit, as much of it as tells it from the others.
        try:
            rounds = KINDS['round'].closed(Review(args.session))
        except Refusal as e:
            sys.exit(str(e))
        if not args.round:
            return print('\n'.join(f"{each['commit']}  {each['files']} file{'s' if each['files'] != 1 else ''}  {each['subject']}"
                                   for each in rounds) or "No commit closed a round of the session's review yet.")
        named = [each for each in rounds if each['commit'].startswith(args.round) or args.round.startswith(each['commit'])]
        if len(named) != 1:
            sys.exit(f"--round {args.round}: {'no round of that commit' if not named else 'more than one round'}; "
                     'review.py --round lists them.')
    if args.docs and not args.git:
        sys.exit('--docs goes with --git: a session\'s review is scoped to the files of a patch (--scope).')
    if args.scope is not None and not args.git:
        scoped(args.session, args.scope)
    server = shared('server')
    port = args.port or server.default_port
    if not server.running(port):
        server.start(port)
    session = args.session or next((s['session'] for s in sessions()), '')
    if args.gdocs:
        try:
            session = KINDS['gdocs'].gdocs_review(args.gdocs, args.publish, args.refresh, args.session)
        except Refusal as e:
            sys.exit(str(e))
    elif args.round:
        session = KINDS['round'].made(Review(args.session), named[0]['id'])
    elif args.current is not None:
        # Which review it is, for the mod's row and its opening: its name, whether the session's own, its title.
        session = current_review(args.session, [os.path.abspath(path) for path in args.current]) or session
        if session and (store / session / 'files').is_dir():
            if session != args.session:
                reach(session, args.session)
            print(json.dumps({'review': session, 'isOwn': session == args.session,
                              'title': info_of(store / session).get('title') or ''}))
    elif args.git:
        try:
            session = (KINDS['revisions'].revisions_review(args.git, args.base or (None if args.cl else 'HEAD'), args.head,
                                                           args.pr, args.session, args.cl, args.tree)
                       if args.head or args.cl else
                       git_review(args.git, args.base, args.session,
                                  [os.path.realpath(path) for path in args.scope] if args.scope else None))
        except Refusal as e:
            sys.exit(str(e))
        # Made again, its comments reach the session that made it, not the one that opened it last.
        (store / session / 'review' / 'reached-by').unlink(missing_ok=True)
        if args.scope is not None or args.docs:
            scoped(session, args.scope or [], args.docs)
    elif args.session and not (store / args.session / 'files').is_dir():
        # A session that edited no file, which made a git review or a PR's (or a CL's): the one it made last,
        # however long ago.
        made = made_reviews(args.session)
        if made:
            session = max(made, key=lambda found: found[0])[1].session
    if session and (store / session / 'files').is_dir():
        print(f'http://127.0.0.1:{port}{server.mounts["code"]}/s/{session}/')
    else:
        if session:
            print(f'session {session} has edited no file yet', file=sys.stderr)
        print(f'http://127.0.0.1:{port}/')


if __name__ == '__main__':
    main()
