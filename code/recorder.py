#!/usr/bin/env python3
"""Record the files a Claude Code, Codex or OpenCode session edits, for review on redpen's page and in Cursor.

Usage: recorder.py pre|post
       recorder.py prune [DAYS] [--dry-run]   delete the records nothing was done in for DAYS (30)

pre and post run as PreToolUse and PostToolUse hooks on Edit|Write|MultiEdit|NotebookEdit|Bash (Claude
Code) or apply_patch|Bash (Codex) and read the hook's JSON on stdin; redpen's plugin for OpenCode
(opencode/plugin/) runs them with the same JSON. Each session's record is in ~/.redpen/code/<session>/:

  session.json      {session, title, updated, agent}, rewritten after every edit; agent: Claude,
                    Codex or OpenCode, whom the review's pages name
  files/<key>.json  {path, new, link?, executable?}: a file the session edited; new when the session
                    created it; link for a change to a link itself; executable: {orig, base},
                    whether it was executable before the session and as accepted
  base/<key>        the file's baseline: its text before the session's first edit to it, or as the
                    review page last accepted it; absent for a new file not accepted since
  after/<key>       the SHA-256 of the file as the session's last edit (or the review's Reject) left
                    it: a file that differs was changed since by someone or something else
  outside/<key>     there when the file was changed so before one of the session's edits: its diff
                    takes in changes not the session's
  edited            when the session's own edits last changed its work (the review's Reject does
                    not): an overview written before it is old

<key> is the first 16 hex digits of the SHA-256 of the file's path, as in Claude Code's file history.
pre keeps the file's text in pending/ the first time the session goes to edit the file, and post moves
it into the record once the edit has succeeded, so an edit that is denied or fails records nothing.

Of a shell command that may write (any but one made of reading commands alone: ls, cat, grep, git log,
sed without -i, …, with no output into a file), pre keeps what git says is changed, deleted and made
in the work trees the session works in, of the places the command names (all of the trees when it
names none), with each changed file's signature, and post records what the command changed of it, of
the files it names: by name anywhere in it (in a script given on its input too), by a glob, or, for
a command that deletes or moves, by a folder of theirs; and a new file with the name of a file it
names and took away, which is that file moved (by a script it runs, to a place its words do not
name), with the new files beside it in a folder the command made. A hook cannot tell who wrote a
file, so a
change the command does not name (a formatter's on ".", a background job's, another session's, an
editor's) is not recorded. Of what it names: a tracked file it changed or deleted, with its last
committed text as its baseline, and a file it made, as new; a link as a link. A file that was changed
already before the command, or that changed during a long one, is marked as taking in changes not the
session's (outside/); one another session's own edit left as it is, during the command, is that
session's and not recorded, and so is one made while another session's command ran in the tree that
names the file, or else began after this command did, before the change, unless this command names the
file. In a work tree whose status
took git long, for a day, a command is asked only of the files its text names, anywhere in it (in a
script on its input too), but one that can delete or move files (rm, mv, unlink, trash, find -delete) of
the whole as before. Of a chmod, a file it names that it made executable, or no longer, is recorded
with its text as it is and its executable bit as it was. A failure never blocks an edit: it goes to
stderr and the exit status stays 0.

Once a day post deletes the records, sessions' and git reviews', that nothing was done in for 30 days:
no edit, no action or comment on their page. Their review is the files' history by then, not the
page's; the files themselves are never touched.
"""
import datetime, fnmatch, glob, hashlib, json, os, pathlib, re, shlex, shutil, subprocess, sys, tempfile, time

home = pathlib.Path.home()
store = home / '.redpen/code'
# How a link is kept as a text, before where it points, as review.py keeps it.
link_mark = b'\0symlink\0'
# A shell command that can delete or move files: an rm, mv, unlink or trash among its words, or find's
# -delete.
moving = re.compile(r'(^|[\s;&|(`])(rm|mv|unlink|trash)(?=\s)|\s-delete(?=\s|;|$)')
# What reads as a path in a command's text: words with a / in them, or names with an extension.
path_like = re.compile(r'[\w.@+~-]*/[\w.@+/-]*[\w@+-]|[\w@+-][\w.@+-]*\.[A-Za-z0-9]+')
# The paths of a command's text asked of a slow tree, at most.
mentioned_cap = 200
# A word of a shell command that is a glob.
glob_marks = re.compile(r'[*?[]')
# One that can make a file executable, or no longer.
chmodding = re.compile(r'(^|[\s;&|(`])chmod(?=\s)')
# A git command that moves HEAD: what a commit took of the session's changes counts as accepted at once.
committing = re.compile(r'\bgit\b[^;&|]*\b(commit|merge|pull|rebase|cherry-pick|revert|am|reset)\b')
# Commands that only read: a shell command made of these alone, writing no output into a file, changes
# no file, and git is not asked around it. sed, find and git read too, but for what they are told.
reading = {'ls', 'cat', 'head', 'tail', 'less', 'more', 'grep', 'egrep', 'fgrep', 'rg', 'ag', 'wc', 'sort', 'uniq',
           'cut', 'tr', 'nl', 'echo', 'printf', 'stat', 'file', 'which', 'type', 'command', 'pwd', 'date', 'diff',
           'cmp', 'comm', 'du', 'df', 'tree', 'jq', 'column', 'basename', 'dirname', 'realpath', 'readlink',
           'printenv', 'whoami', 'id', 'uname', 'hostname', 'ps', 'pgrep', 'lsof', 'true', 'false', 'test', '[',
           'sleep', 'cd', 'pushd', 'popd', 'hexdump', 'xxd', 'od', 'strings', 'shasum', 'sha256sum', 'md5',
           'md5sum', 'awk', 'ping', 'dig', 'host', 'nslookup', 'man', 'time'}
git_reading = {'log', 'show', 'diff', 'status', 'rev-parse', 'ls-files', 'ls-tree', 'cat-file', 'blame', 'grep',
               'describe', 'shortlog', 'reflog', 'rev-list', 'for-each-ref', 'merge-base', 'check-attr',
               'check-ignore', 'fetch', 'remote', 'config', 'branch', 'tag', 'worktree', 'help', 'version'}
find_writing = {'-delete', '-exec', '-execdir', '-ok', '-okdir', '-fprint', '-fprint0', '-fprintf', '-fls'}
# Where an output goes that writes no file.
no_file = {'/dev/null', '/dev/stdout', '/dev/stderr'}
# A command that took this long may have met someone else's edits: what it changed is marked so.
long_seconds = 30
# A work tree whose status took git this long is asked, for slow_hours, only of the files a command's text
# names, but around commands that delete or move files: {top: when it was found slow}.
slow_seconds = 1.5
slow_hours = 24
# Another session's shell snapshot this old is of a command cut short, whose post hook never came: the
# Bash tool stops a command it waits on after 10 minutes, and one in the background returns at once.
stale_hours = 1
slow_trees = store / 'slow-trees.json'
# More new files than this from one shell command are no edits to review: a tree moved or unpacked where
# git does not ignore it (a node_modules set aside under another name, an archive), which git lists file by
# file, and a record of thousands of files answers no one in time.
made_files = int(os.environ.get('REDPEN_MADE_FILES') or 1000)
# A record nothing was done in for this many days goes, looked for once a day; the stamp says when.
idle_days = 30
pruned_stamp = store / '.pruned'


def key(path):
    return hashlib.sha256(path.encode()).hexdigest()[:16]


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')


def write_atomic(target, data):
    """Readers see the old file or the new one, never a part of it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix='.tmp-')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    os.replace(tmp, target)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def record(session, path, old, is_link=False, executable=None):
    """Adds the file to the session's record with its text before the session (None for a file the
    session created), unless the record has it already; is_link: a change to a link itself, which the
    review reads and writes as a link, not as the file it points to; executable: whether the file was
    executable before the session, None where that is not known."""
    folder = store / session
    entry = folder / 'files' / f'{key(path)}.json'
    if entry.exists():
        return
    if old is not None:
        write_atomic(folder / 'base' / key(path), old)
    kept = {'path': path, 'new': old is None, **({'link': True} if is_link else {})}
    if old is not None and not is_link and executable is not None:
        kept['executable'] = {'orig': executable, 'base': executable}
    write_atomic(entry, json.dumps(kept).encode())
    note_head(session, path)


def note_head(session, path):
    """Notes the HEAD of the work tree the file is in, the first time the record has a file there: a
    commit after it takes the session's changes, which the review then counts as accepted."""
    top = tree_of(path)
    place = store / session / 'review' / 'heads.json'
    heads = read_json(place, {})
    if not top or top in heads:
        return
    head = (git(top, 'rev-parse', 'HEAD') or b'').decode().strip()
    if head:
        write_atomic(place, json.dumps({**heads, top: head}, indent=1).encode())


def checkpoint_soon(session):
    """Asks the review server, where it runs, to read the session's file list, which takes what a commit
    took as accepted: in the background, quietly."""
    url = f"http://127.0.0.1:{os.environ.get('REDPEN_PORT', '7878')}/code/api/{session}/files"
    try:
        subprocess.Popen(['curl', '-s', '-m', '15', '-o', '/dev/null', url], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def sha(data):
    return '-' if data is None else hashlib.sha256(data).hexdigest()


def disk_text(path, is_link=False):
    """The file at path as the review reads it: a link's own text for a link the record keeps as one,
    else the bytes; None with nothing there."""
    try:
        if is_link and os.path.islink(path):
            return link_mark + os.fsencode(os.readlink(path))
        return pathlib.Path(path).read_bytes()
    except OSError:
        return None


def keep_after(session, path):
    """Keeps a hash of the file as the session's own edit left it: a file that differs from it was
    changed since by someone or something else. A hash unlike the one kept is a change to the session's
    work, and edited says when: an overview written before it is old."""
    entry = read_json(store / session / 'files' / f'{key(path)}.json')
    if entry is not None:
        kept = store / session / 'after' / key(path)
        hashed = sha(disk_text(path, entry.get('link'))).encode()
        try:
            was = kept.read_bytes()
        except OSError:
            was = None
        if was != hashed:
            write_atomic(store / session / 'edited', now().encode())
        write_atomic(kept, hashed)


def note_outside(session, path):
    """Before the session edits a file it edited before: marks it, for good, as changed outside the
    session if it differs from how the session's last edit left it, as its diff takes those changes
    in from now on. With nothing of the session's pending in it (the text its last edit left is its
    baseline, all accepted, HEAD's, committed, or the one the review page took others' changes at, its
    review/taken/ mark; or its baseline is the text now), those changes are not taken in: the baseline is
    the text now, so the diff holds the coming edit alone."""
    k = key(path)
    entry = read_json(store / session / 'files' / f'{k}.json')
    try:
        after = (store / session / 'after' / k).read_text()
    except OSError:
        return
    if entry is None:
        return
    now = disk_text(path, entry.get('link'))
    if sha(now) == after:
        return
    base = store / session / 'base' / k
    try:
        was = sha(base.read_bytes())
    except OSError:
        was = sha(None)
    if now is not None and is_left_settled(session, path, k, after, was):
        write_atomic(base, now)
    elif now is None or was != sha(now):
        write_atomic(store / session / 'outside' / k, b'')


def is_left_settled(session, path, k, after, was):
    """Whether the text the session's last edit left (its hash, after) has nothing left to review: it is
    the baseline (was, its hash), the one the review page took others' changes at, or HEAD's."""
    if was == after:
        return True
    try:
        if (store / session / 'review' / 'taken' / k).read_text() == after:
            return True
    except OSError:
        pass
    top = tree_of(path)
    head = committed(top, path) if top else None
    return head is not None and sha(head[0]) == after


def is_executable(path):
    """Whether the file at path is executable, by its owner's bit, the one git keeps; None with none."""
    try:
        return bool(os.stat(path).st_mode & 0o100)
    except OSError:
        return None


def recorded(session):
    """Each file in the session's record with its baseline: None for a new file not kept since."""
    folder = store / session
    for entry in sorted((folder / 'files').glob('*.json')):
        file = json.loads(entry.read_text())
        base = folder / 'base' / entry.stem
        if base.exists():
            yield file['path'], base.read_bytes()
        elif file['new']:
            yield file['path'], None


def stage(session, path):
    """Before an edit: keeps the file's text, unless the record has the file already."""
    folder = store / session
    k = key(path)
    if (folder / 'files' / f'{k}.json').exists():
        return
    # A session that edited the file before these hooks were installed has the file's text before
    # that first edit in Claude Code's file history.
    history = home / '.claude/file-history' / session / f'{k}@v1'
    source = history if history.exists() else pathlib.Path(path)
    new = not source.exists()
    if new:
        (folder / 'pending' / k).unlink(missing_ok=True)
    else:
        write_atomic(folder / 'pending' / k, source.read_bytes())
    staged = {'path': path, 'new': new, 'executable': is_executable(path)}
    write_atomic(folder / 'pending' / f'{k}.json', json.dumps(staged).encode())


def commit(session, path):
    """After a successful edit: moves the text stage() kept into the record."""
    pending = store / session / 'pending'
    k = key(path)
    staged = pending / f'{k}.json'
    if not staged.exists():
        return
    kept = json.loads(staged.read_text())
    record(session, path, None if kept['new'] else (pending / k).read_bytes(), executable=kept.get('executable'))
    staged.unlink()
    (pending / k).unlink(missing_ok=True)


def stage_shell(session, data, name):
    """Before a shell command that may write: keeps what git says is changed, deleted and made in the
    work trees the session works in, each changed file with its signature, and the time."""
    command = (data.get('tool_input') or {}).get('command') or ''
    cwd = data.get('cwd') or '/'
    trees = {}
    is_moving = bool(moving.search(command))
    if is_moving or not is_reading(command):
        slow = read_json(slow_trees, {})
        # As git spells them: its work trees' tops are real paths.
        named = [os.path.realpath(path) for path in named_paths(command, cwd)]
        # Each path is asked of the work tree it is in: a submodule's, not the one around it, which
        # refuses a path in a submodule and with it the rest.
        owners = {path: tree_of(path) for path in named}
        for top in sorted(set(work_trees(session, cwd)) | {top for top in owners.values() if top}):
            # In a large tree git's status takes seconds: it is asked of the paths the command names
            # in the tree alone, and of a tree it names none in, not at all, unless it names no path.
            paths = [path for path, owner in owners.items() if owner == top]
            # And of the files a script on its input names (a heredoc's), which its words do not: a file it
            # edits there is the command's as much as one it names as a word.
            if paths:
                paths += [path for path in dict.fromkeys(os.path.realpath(found) for found in mentioned_paths(command, cwd))
                          if path not in paths and tree_of(path) == top]
            if not is_moving and time.time() - slow.get(top, 0) < slow_hours * 3600:
                # One whose whole status took long: asked only of the files the command's text names,
                # in a script on its input too; of none, not at all.
                paths = [path for path in mentioned_paths(command, cwd) if tree_of(path) == top]
                if not paths:
                    continue
            if paths or not named:
                began = time.time()
                found = changed(top, paths)
                if time.time() - began > slow_seconds and not paths:
                    write_atomic(slow_trees, json.dumps({**read_json(slow_trees, {}), top: time.time()}).encode())
                trees[top] = {'paths': paths, 'changed': found,
                              'signatures': {path: file_signature(path) for path, kind in found.items() if kind != 'gone'}}
    # Of a chmod, whether each file it names is executable before it: in a git work tree or not.
    modes = {path: is_executable(path) for path in named_files(command, cwd)} if chmodding.search(command) else {}
    if trees or modes:
        write_atomic(store / session / 'pending' / name,
                     json.dumps({'trees': trees, 'modes': modes, 'time': time.time(), 'command': command, 'cwd': cwd}).encode())


def commit_shell(session, name, agent=None):
    """After the command: records a tracked file it changed or deleted, with its last committed text
    as its baseline, and a file it made, as new; one the record has stays as it is. Says whether it
    recorded any."""
    staged = store / session / 'pending' / name
    before = read_json(staged) or {}
    staged.unlink(missing_ok=True)
    added = False
    began = before.get('time') or time.time()
    is_long = time.time() - began > long_seconds
    command = before.get('command') or ''
    # What the command changed is the session's own doing, recorded or not before.
    touched = set()
    # Other sessions' shell commands running now, by the work trees they watch: what one of them began
    # before a file changed may be its doing.
    running = others_running(session)
    # A file a chmod made executable, or no longer: its text as it is, and its bit as it was.
    for path, was in (before.get('modes') or {}).items():
        if was is None or is_executable(path) in (None, was):
            continue
        touched.add(path)
        if not (store / session / 'files' / f'{key(path)}.json').exists():
            record(session, path, pathlib.Path(path).read_bytes(), executable=was)
            added = True
    for top, kept in (before.get('trees') or {}).items():
        was = kept['changed']
        marks = kept.get('signatures') or {}
        now = changed(top, kept['paths'])
        # The files the command names and took away: a new file with the name of one is that file, moved,
        # though the command names it only where it was (a script it runs moved the files a glob gave it,
        # each into a folder its words do not name).
        cwd = before.get('cwd') or '/'
        taken_away = {path for path, kind in now.items()
                      if kind == 'gone' and was.get(path) != 'gone' and is_named(path, command, cwd, kept['paths'])}
        now.update(made_near(top, taken_away, kept['paths'], now, began))
        moved_names = {os.path.basename(path) for path in taken_away}
        # And a new file beside it in a folder the command made is the command's too: the script's own (an
        # index it writes into each folder it moves files into).
        made_folders = new_folders(top, {os.path.dirname(path) for path, kind in now.items()
                                         if kind == 'made' and path not in was and os.path.basename(path) in moved_names}, was)
        # A command that made more files than made_files made a tree, not edits: none of them is recorded.
        is_flood = sum(kind == 'made' and path not in was for path, kind in now.items()) > made_files
        for path, kind in now.items():
            if is_flood and kind == 'made' and path not in was:
                continue
            # As it was: in the same state, and, for a file there, as it was written.
            if was.get(path) == kind and (kind == 'gone' or marks.get(path, file_signature(path)) == file_signature(path)):
                continue
            # A change the command does not name may be anyone's: a hook cannot tell who wrote a file.
            # Moved over a new file that was there too (a move done again, onto the file the first one left).
            is_moved = kind == 'made' and (os.path.basename(path) in moved_names or os.path.dirname(path) in made_folders)
            if not is_moved and not is_named(path, command, cwd, kept['paths']):
                continue
            # Another session's own edit, made while the command ran, is that session's.
            if kind != 'gone' and is_others_edit(session, path, began):
                continue
            # Changed while another session's command ran in the tree, and that one's doing rather than this
            # one's: its own record takes it once it ends.
            if is_others_doing(running, top, path, command, began):
                continue
            touched.add(path)
            if (store / session / 'files' / f'{key(path)}.json').exists():
                continue
            if kind == 'made':
                record(session, path, None, os.path.islink(path))
            else:
                old = committed(top, path)
                if old is None:
                    continue
                record(session, path, *old)
            # Changed before the command, or perhaps by someone else while a long one ran, or one the
            # command does not mention (your editor's save while it ran, say), unless it is a file it moved or
            # made beside one: its diff may take in changes not the session's.
            if kind != 'gone' and (path in was or is_long or os.path.basename(path) not in command and not is_moved):
                write_atomic(store / session / 'outside' / key(path), b'')
            added = True
    # A command that edits a file and commits it leaves it clean, so git's status says nothing of it: a file
    # of the record it names whose text is now the committed one is the session's own edit, as it reads.
    if committing.search(command):
        for top in before.get('trees') or {}:
            for entry in (store / session / 'files').glob('*.json'):
                path = (read_json(entry) or {}).get('path') or ''
                if path in touched or not path.startswith(top + os.sep) or os.path.basename(path) not in command:
                    continue
                text, old = disk_text(path), committed(top, path)
                if text is not None and old is not None and old[0] == text:
                    touched.add(path)
    for path in touched:
        keep_after(session, path)
        if agent:
            note_agent(session, path, agent)
    return added


def is_named(path, command, cwd, named):
    """Whether a shell command names a file it changed: by the file's name anywhere in it (in a script
    given on its input too), by a glob of it that matches the file, or, for a command that deletes or
    moves, by a folder of the file's among the places it names (named, as git spells them)."""
    if os.path.basename(path) in command:
        return True
    if moving.search(command) and any(path.startswith(place.rstrip(os.sep) + os.sep) for place in named):
        return True
    words = command_words(command)
    folders = [os.path.realpath(folder) for folder in command_folders(words, cwd)]
    return any(fnmatch.fnmatchcase(path, os.path.normpath(os.path.join(folder, os.path.expanduser(word.rstrip(';')))))
               for word in words if glob_marks.search(word) for folder in folders)


def made_near(top, taken_away, asked, now, began):
    """The new files in the folders of the files a command took away, where git was not asked of those
    folders (a slow tree is asked of the files a command names alone, and a file a script moves lands by
    where it was): {path: 'made'}, of those written or moved there since the command began, which git's
    status before it does not tell. Not at the tree's top, whose status is the whole tree's."""
    folders = sorted({os.path.dirname(path) for path in taken_away} - {top})
    if not asked or not folders:
        return {}
    folders = [folder for folder in folders
               if not any((folder + os.sep).startswith(place.rstrip(os.sep) + os.sep) for place in asked)]
    found = {}
    for path, kind in (changed(top, folders) if folders else {}).items():
        try:
            if kind == 'made' and path not in now and os.lstat(path).st_ctime >= began:
                found[path] = kind
        except OSError:
            pass
    return found


def new_folders(top, folders, was):
    """Of the folders, those a command made: with no file there before it that git told of, new or
    changed (was), and none that git tracks."""
    folders = sorted(folder for folder in folders if not any(path.startswith(folder + os.sep) for path in was))
    listed = git(top, 'ls-files', '-z', '--', *folders) if folders else None
    if listed is None:
        return set()
    tracked = [os.path.join(top, os.fsdecode(name)) for name in listed.split(b'\0') if name]
    return {folder for folder in folders if not any(path.startswith(folder + os.sep) for path in tracked)}


def note_agent(session, path, agent):
    """Notes that a subagent of the session, by its type, edited the file: its record holds the session's
    edits and its subagents', and the review says whose."""
    entry = store / session / 'files' / f'{key(path)}.json'
    kept = read_json(entry)
    if isinstance(kept, dict) and agent not in (kept.get('agents') or []):
        write_atomic(entry, json.dumps({**kept, 'agents': [*(kept.get('agents') or []), agent]}).encode())


def committed(top, path):
    """The file's last committed text, as checking it out writes it (the repository's line endings and
    filters, Git LFS's say, applied, else as git keeps it), whether git keeps it as a link, whether as
    executable: as record() takes them. None when HEAD has no such file."""
    name = os.path.relpath(path, top)
    listed = git(top, 'ls-tree', 'HEAD', '--', name) or b''
    is_link = listed.startswith(b'120000 ')
    old = None if is_link else git(top, 'cat-file', '--filters', f'HEAD:{name}')
    old = old if old is not None else git(top, 'cat-file', 'blob', f'HEAD:{name}')
    if old is None:
        return None
    # A link is kept as a link's text: the review puts it back as a link.
    return (link_mark + old if is_link else old), is_link, listed.startswith(b'100755 ')


def file_signature(path):
    """Changes whenever the file does: its modification and change times and its size; '-' with none."""
    try:
        stat = os.lstat(path)
    except OSError:
        return '-'
    return f'{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}'


def others_running(session):
    """The shell commands of other sessions running now: [(when each began, the work trees it watches, the
    command)]. A stale snapshot goes: its command ended long ago."""
    found = []
    for staged in store.glob('*/pending/shell-*.json'):
        if staged.parent.parent.name == session:
            continue
        kept = read_json(staged) or {}
        if time.time() - (kept.get('time') or 0) > stale_hours * 3600:
            staged.unlink(missing_ok=True)
            continue
        if kept.get('trees'):
            found.append((kept.get('time') or 0, set(kept['trees']), kept.get('command') or ''))
    return found


def is_others_doing(running, top, path, command, began):
    """Whether a change to the file, made while a command that began at the time given ran, is rather one of
    the commands running in the work tree: never while this command names the file; else one that names
    it, or else one that began after this command and before the file last changed (for a file gone,
    after this command at all), the one likelier to have changed it than a command running all along (a
    test suite, a push)."""
    name = os.path.basename(path)
    if name in command:
        return False
    others = [(when, other) for when, trees, other in running if top in trees]
    if any(name in other for _, other in others):
        return True
    try:
        changed_at = os.lstat(path).st_mtime
    except OSError:
        changed_at = None
    return any(began <= when and (changed_at is None or when <= changed_at) for when, _ in others)


def is_others_edit(session, path, since):
    """Whether another session's own edit, made since the time given, left the file as it is."""
    found = None
    for after in store.glob(f'*/after/{key(path)}'):
        if after.parent.parent.name == session:
            continue
        try:
            if after.stat().st_mtime < since:
                continue
            found = found or sha(disk_text(path))
            if after.read_text() == found:
                return True
        except OSError:
            continue
    return False


def is_reading(command):
    """Whether a shell command only reads: each of its commands one of the reading ones, none writing
    its output into a file. A heredoc or a command substitution runs what is not read here: no."""
    if '<<' in command or '`' in command or '$(' in command:
        return False
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    words = []
    for token in tokens + [';']:
        if token in ('&&', '||', ';', ';;', '|', '&', '(', ')', '|&'):
            if words and not is_reading_one(words):
                return False
            words = []
        else:
            words.append(token)
    return True


def is_reading_one(words):
    """Whether one command, its words as the shell splits them, only reads."""
    for at, word in enumerate(words):
        if word in ('>', '>>', '&>', '&>>', '>|') and (at + 1 == len(words) or words[at + 1] not in no_file):
            return False
    # Its name, past the variables set for it.
    while words and re.fullmatch(r'\w+=.*', words[0]):
        words = words[1:]
    if not words:
        return True
    name, rest = os.path.basename(words[0]), words[1:]
    if name == 'sed':
        return not any(word.startswith(('-i', '--in-place')) for word in rest)
    if name == 'find':
        return not find_writing & set(rest)
    if name == 'git':
        # Past git's own options, -C and -c taking a value.
        at = 0
        while at < len(rest) and rest[at].startswith('-'):
            at += 2 if rest[at] in ('-C', '-c') else 1
        return at < len(rest) and rest[at] in git_reading
    return name in reading


def work_trees(session, cwd):
    """The tops of the git work trees the session works in: the command's folder's, and its recorded
    files'."""
    folders = {cwd}
    for entry in (store / session / 'files').glob('*.json'):
        path = (read_json(entry) or {}).get('path')
        if isinstance(path, str):
            folders.add(os.path.dirname(path))
    tops = set()
    for folder in folders:
        top = git(folder, 'rev-parse', '--show-toplevel') if os.path.isdir(folder) else None
        if top:
            tops.add(os.fsdecode(top).rstrip('\n'))
    return sorted(tops)


def mentioned_paths(command, cwd):
    """The paths a shell command's text names anywhere in it, quoted in a script on its input too, read
    from its folder and from each folder a cd in it goes to: a file there, or a path with a / in it whose
    folder is there (a file the command may make), and the files a glob among its words matches; as git
    spells them, at most mentioned_cap."""
    words = command_words(command)
    folders = command_folders(words, cwd)
    found = [os.path.realpath(path) for word in words if glob_marks.search(word) for folder in folders
             for path in sorted(glob.glob(os.path.normpath(os.path.join(folder, os.path.expanduser(word.rstrip(';'))))))
             if os.path.isfile(path)][:mentioned_cap]
    for token in dict.fromkeys(path_like.findall(command)):
        for folder in folders:
            path = os.path.normpath(os.path.join(folder, os.path.expanduser(token)))
            if os.path.isfile(path) or '/' in token and os.path.isdir(os.path.dirname(path)) and not os.path.isdir(path):
                found.append(os.path.realpath(path))
                break
        if len(found) >= mentioned_cap:
            break
    return list(dict.fromkeys(found))


def command_words(command):
    """A shell command's words, as the shell splits them; by blanks where it cannot be split so."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def command_folders(words, cwd):
    """The folders a shell command, by its words, reads a path from: its own, and each a cd in it goes to,
    whether the command ends there with && or with a ; right after the folder (cd tests; ls)."""
    return [cwd] + [os.path.normpath(os.path.join(cwd, os.path.expanduser(word.rstrip(';'))))
                    for before, word in zip([''] + words, words) if before == 'cd']


def named_paths(command, cwd):
    """The places a shell command names, read from the command's folder and from each folder a cd in
    it goes to: of a word that is a file, its folder, where a file moved next to it lands too; of one
    that is a folder, the folder; of a glob, the same of each file and folder it matches, as the shell
    gives them to the command (a script given t-*.js moves each into a folder beside it); of one with a
    / in it, or given to an mv, that is not there yet but its folder is, the path (where a folder moved
    lands), a * in it matching as in a git pathspec; and of one given to a mkdir, the folder, its own
    folder there or not (where a file moved into it lands)."""
    words = command_words(command)
    folders = command_folders(words, cwd)
    paths = set()
    # Whether the words are an mv's (git mv's too), or a mkdir's, until the command ends.
    is_moving = is_making = False
    for before, word in zip([''] + words, words):
        if word in ('&&', '||', ';', '|', '&'):
            is_moving = is_making = False
            continue
        if word == 'mv':
            is_moving = True
            continue
        if word == 'mkdir':
            is_making = True
            continue
        is_last = word.endswith(';')
        word = word.rstrip(';')
        # Where a command runs (cd's, git -C's) is no place it changes.
        if word and not word.startswith('-') and before not in ('cd', '-C'):
            for folder in folders:
                path = os.path.normpath(os.path.join(folder, os.path.expanduser(word)))
                for place in [path, *(glob.glob(path) if glob_marks.search(word) else ())]:
                    if os.path.isdir(place) and not os.path.islink(place):
                        paths.add(place)
                    elif os.path.lexists(place):
                        paths.add(os.path.dirname(place))
                    elif is_making or ('/' in word or is_moving) and os.path.isdir(os.path.dirname(place)):
                        paths.add(place)
        if is_last:
            is_moving = is_making = False
    return sorted(paths)


def tree_of(path):
    """The top of the git work tree a path is in, the innermost (a submodule's); None outside one."""
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    while folder != '/' and not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    top = git(folder, 'rev-parse', '--show-toplevel')
    return os.fsdecode(top).rstrip('\n') if top else None


def named_files(command, cwd):
    """The files, not links nor folders, a shell command names, read from the command's folder and
    from each folder a cd in it goes to."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    folders = command_folders(words, cwd)
    paths = {os.path.normpath(os.path.join(folder, os.path.expanduser(word)))
             for word in words if not word.startswith(('-', '+')) for folder in folders}
    return sorted(path for path in paths if os.path.isfile(path) and not os.path.islink(path))


def changed(top, paths=()):
    """The files git says are deleted ('gone'), made ('made') and otherwise changed ('changed') in the
    work tree at top, by their paths; of the paths named alone, if any; ignored ones left out."""
    out = git(top, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--', *paths)
    found = {}
    for item in (out or b'').split(b'\0'):
        if len(item) < 4:
            continue
        x, y, path = chr(item[0]), chr(item[1]), os.path.join(top, os.fsdecode(item[3:]))
        if 'D' in (x, y) and x != 'A':
            found[path] = 'gone'
        elif x + y == '??' or x == 'A' and y != 'D':
            found[path] = 'made'
        elif {'M', 'T'} & {x, y}:
            found[path] = 'changed'
    return found


def git(folder, *args):
    """What a git command prints, run in the folder without writing to its repository; None when it
    fails."""
    try:
        ran = subprocess.run(['git', '-C', str(folder), *args], capture_output=True,
                             env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except OSError:
        return None
    return None if ran.returncode else ran.stdout


def last_activity(folder):
    """When anything was last done in a record: an edit recorded, or an action, a comment, an answer or
    an overview on its page, each of which writes the record's folder or its review/ folder."""
    marks = [folder, *folder.iterdir()]
    if (folder / 'review').is_dir():
        marks += list((folder / 'review').iterdir())
    return max(os.lstat(mark).st_mtime for mark in marks)


def prune(days=idle_days, is_dry=False, kept=()):
    """Deletes the records, sessions' and git reviews', nothing was done in for days, but those named in
    kept; with is_dry, only says which. Returns [(name, bytes)]."""
    gone = []
    for folder in sorted(store.iterdir()) if store.is_dir() else []:
        is_record = (folder / 'files').is_dir() or (folder / 'session.json').exists() or (folder / 'git.json').exists()
        if not folder.is_dir() or folder.is_symlink() or not is_record or folder.name in kept:
            continue
        try:
            if time.time() - last_activity(folder) < days * 86400:
                continue
            size = sum(f.lstat().st_size for f in folder.rglob('*') if f.is_file())
        except OSError:
            continue
        if not is_dry:
            shutil.rmtree(folder, ignore_errors=True)
        gone.append((folder.name, size))
    return gone


def prune_daily(session):
    """Prunes the store once a day, the session's own record aside."""
    try:
        if time.time() - pruned_stamp.stat().st_mtime < 86400:
            return
    except OSError:
        pass
    # The stamp first: the other sessions' hooks meanwhile leave it to this one.
    write_atomic(pruned_stamp, b'')
    prune(kept={session})


def touch(session, transcript, host='Claude', title=None):
    """Rewrites session.json with the session's current title and the time now; host, the agent whose
    session it is (host_of()), and title, the one it gave with the call, as OpenCode's plugin does."""
    info = store / session / 'session.json'
    previous = read_json(info, {})
    if host == 'Claude':
        title = desktop_title(transcript) or previous.get('title') or first_prompt(transcript)
    elif host == 'Codex':
        title = codex_title(session) or previous.get('title')
    write_atomic(info, json.dumps({
        'session': session,
        'title': title or previous.get('title') or f'{host} session',
        'updated': now(),
        # Who the review's pages name as the one comments go to and answers come from.
        'agent': host,
    }, indent=1).encode())


def host_of(data):
    """The agent whose hook input it is: OpenCode's plugin names it, and Codex's alone has a turn_id."""
    return 'OpenCode' if data.get('host') == 'OpenCode' else 'Codex' if 'turn_id' in data else 'Claude'


def desktop_title(transcript):
    """The title the desktop app shows for the session: its latest custom-title entry, which the app
    repeats every few entries, so the transcript's last megabyte holds it."""
    try:
        with open(transcript, 'rb') as f:
            f.seek(max(0, os.path.getsize(transcript) - (1 << 20)))
            tail = f.read().split(b'\n')
    except OSError:
        return None
    for line in reversed(tail):
        if b'"custom-title"' in line:
            try:
                return json.loads(line).get('customTitle')
            except ValueError:
                continue
    return None


def codex_title(session):
    """The name Codex shows for the thread: its last entry in Codex's session index, which a rename
    appends to."""
    index = pathlib.Path(os.environ.get('CODEX_HOME') or home / '.codex') / 'session_index.jsonl'
    try:
        lines = index.read_bytes().split(b'\n')
    except OSError:
        return None
    for line in reversed(lines):
        if session.encode() in line:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get('id') == session and entry.get('thread_name'):
                return entry['thread_name']
    return None


def first_prompt(transcript):
    try:
        with open(transcript) as f:
            for line in f:
                entry = json.loads(line)
                if entry.get('type') != 'user' or entry.get('isMeta'):
                    continue
                content = entry.get('message', {}).get('content')
                texts = [content] if isinstance(content, str) else [
                    block.get('text', '') for block in content or [] if block.get('type') == 'text']
                for text in texts:
                    if text and not text.startswith('<'):
                        return shorten(text)
    except (OSError, ValueError):
        pass
    return None


def shorten(text):
    text = ' '.join(text.split())
    return text if len(text) <= 80 else text[:79] + '…'


def main():
    if sys.argv[1] == 'prune':
        days = next((int(arg) for arg in sys.argv[2:] if arg.isdigit()), idle_days)
        is_dry = '--dry-run' in sys.argv
        gone = prune(days, is_dry)
        for name, size in gone:
            print(f'{name}  {size / 1e6:.1f} MB')
        print(f"{'Would delete' if is_dry else 'Deleted'} {len(gone)} records nothing was done in for {days} days, "
              f'{sum(size for _, size in gone) / 1e6:.1f} MB.')
        return
    data = json.load(sys.stdin)
    session = data.get('session_id', '')
    if not re.fullmatch(r'[\w-]+', session):
        return
    tool_input = data.get('tool_input') or {}
    # A subagent's call (the hook says which, agent_id) is recorded in the session's record, by its type.
    agent = (data.get('agent_type') or 'subagent') if data.get('agent_id') else None
    if sys.argv[1] == 'post':
        prune_daily(session)
    if data.get('tool_name') == 'Bash':
        # What pre kept, by the call it was kept for.
        name = f"shell-{key(data.get('tool_use_id') or tool_input.get('command') or '')}.json"
        if sys.argv[1] == 'pre':
            stage_shell(session, data, name)
        elif commit_shell(session, name, agent):
            touch(session, data.get('transcript_path') or '', host_of(data), data.get('session_title'))
        if sys.argv[1] == 'post' and committing.search(tool_input.get('command') or ''):
            checkpoint_soon(session)
        return
    paths = edited_paths(data.get('tool_name'), tool_input, data.get('cwd') or '/')
    if sys.argv[1] == 'pre':
        for path in paths:
            note_outside(session, path)
            stage(session, path)
        return
    is_recorded = False
    for path in paths:
        commit(session, path)
        if (store / session / 'files' / f'{key(path)}.json').exists():
            keep_after(session, path)
            if agent:
                note_agent(session, path, agent)
            is_recorded = True
    if is_recorded:
        touch(session, data.get('transcript_path') or '', host_of(data), data.get('session_title'))


def edited_paths(tool, tool_input, cwd):
    """The files an edit call writes, absolute: an Edit's or a Write's one, or each one a Codex patch
    (apply_patch) adds, updates, deletes or moves to, a moved file's old path among them."""
    if tool == 'apply_patch':
        names = re.findall(r'^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$', tool_input.get('command') or '', re.M)
    else:
        names = [tool_input.get('file_path') or tool_input.get('notebook_path')]
    return list(dict.fromkeys(os.path.normpath(os.path.join(cwd, name.strip())) for name in names if name))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print(f'redpen recorder: {e!r}', file=sys.stderr)
