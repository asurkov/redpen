#!/usr/bin/env python3
"""redpen's channel from a review page to Claude: the asks a page sends, each handed to Claude once.

Usage: channel.py --wait LOG [LOG ...]   print the logs' asks nobody was handed, or else wait for the
                                         next ones; Claude keeps it running in the background

A part keeps the asks of one review in a log, a .jsonl file with an ask per line: prose/'s
revisit.jsonl, code/'s sent.jsonl. An ask is what the part made it, with a time and an id from here.
Beside a log, in its folder, the channel keeps:

  handed.jsonl    one line per ask handed over: {"ask": its id, "time", "by"}
  watcher         the time, written every second by the command waiting on the log
  watcher-<id>    the same, by session <id>'s own waiting command (code/review.py --wait) on a store every
                  page showing a thread from elsewhere shares, where it takes the asks naming <id> alone
  .channel.lock   locked while an ask is added or handed over

An ask is handed over once, and whoever does it marks it in handed.jsonl, by:

  wait        the waiting command printed it
  prompt      a part's hook sent it along with the user's next message
  shell       a command of the kind this one replaced was watching: it reads the lines added to the log
              and only touches the watcher (see watching())
  clipboard   nobody was watching, and the page copied it for the user to paste

A line with no id is from before the channel, and nobody's to hand over.

An ask reaches the session it is for (a page's owner: the session that made the review) without a
waiting command too. In the session's record, ~/.redpen/code/<session>/review/ (code/recorder.py's),
its Claude Code mod says every beat that it runs and whether a turn does (mod-watcher), and an ask made
while no command waited is marked for it (unwatched-comment): the mod sends a prompt of its own, and
code/review.py's prompt hook hands the asks over with it, or with the user's next message. A docdiff
review with no owner (run outside a session, or before reviews kept one), or whose owner is closed, gets
the session whose --wait waits on it first (claim()).
"""
import argparse, contextlib, datetime, fcntl, json, os, pathlib, re, sys, time

# A watcher older than this many seconds is nobody's: the command that wrote it has stopped.
fresh_seconds = 5
# A session whose mod has not beaten for this many seconds is closed (see is_closed()): a beat late, or a
# Mac waking from sleep, is not.
closed_seconds = 60


def stamp():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def records(place):
    """A .jsonl file's records; a line that does not parse is skipped, and a missing file has none."""
    try:
        lines = place.read_bytes().splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


def add_line(place, record):
    """Adds a record to a .jsonl file as one whole line in one write, so a reader of the lines (a
    shell's wc and tail too) never has half of one."""
    line = (json.dumps(record, ensure_ascii=False) + '\n').encode('utf-8', 'replace')
    fd = os.open(place, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


@contextlib.contextmanager
def locked(log):
    """Holds the lock of a log's folder, across processes: asks are added, marked and handed over under
    it. Taking it twice in one process waits forever, so waiting(), mark() and append() leave it to
    their caller."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log.with_name('.channel.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def waiting(log):
    """The log's asks nobody was handed, the oldest first."""
    handed = {line.get('ask') for line in records(log.with_name('handed.jsonl'))}
    return [ask for ask in records(log) if isinstance(ask.get('id'), str) and ask['id'] not in handed]


def mark(log, asks, by):
    """Records that the asks were handed over, and by what: they wait no more."""
    for ask in asks:
        add_line(log.with_name('handed.jsonl'), {'ask': ask['id'], 'time': stamp(), 'by': by})


def append(log, record):
    """Adds an ask to the log: the record with the time, unless it has one, and an id."""
    ask = {'time': stamp(), **record, 'id': f'{time.time_ns():x}'}
    add_line(log, ask)
    return ask


def watching(log, owner=None):
    """What watches the log now: 'wait', this file's command, which takes the asks nobody was handed;
    'shell', a command of the kind it replaced, which touches the watcher and writes nothing in it;
    None, nobody. With owner, what watches it for an ask naming that session as its owner (in a store
    every page showing a thread from elsewhere shares): 'wait' too where the owner's own waiting command
    (code/review.py --wait) does, which takes only the asks naming it there and says so in a watcher of
    its own (see beat())."""
    found = watcher_state(log.with_name('watcher'))
    if not found and session_record(owner):
        return 'wait' if watcher_state(log.with_name(f'watcher-{owner}')) == 'wait' else None
    return found


def watcher_state(watcher):
    """What a watcher says: 'wait' for a time a waiting command wrote within the last few seconds,
    'shell' for one touched as lately, else None."""
    try:
        if time.time() - watcher.stat().st_mtime >= fresh_seconds:
            return None
        written = float(watcher.read_text())
    except OSError:
        return None
    except ValueError:
        return 'shell'
    return 'wait' if time.time() - written < fresh_seconds else 'shell'


def beat(log, session=None):
    """Says that this command watches the log now: the time, put in the watcher by a rename, as a
    watcher read empty is taken for a touched one. With session, it watches for the asks naming that
    session alone, in watcher-<session>: a store's asks for other sessions are not its to take."""
    fresh = log.with_name(f'.watcher-{os.getpid()}')
    fresh.write_text(repr(time.time()))
    os.replace(fresh, log.with_name(f'watcher-{session}' if session else 'watcher'))


def session_record(session):
    """The session's record folder, where its mod and marks are; None for what is no session's id."""
    if not re.fullmatch(r'[\w-]+', session or ''):
        return None
    return pathlib.Path.home() / '.redpen/code' / session


def mod_state(session):
    """What the session's Claude Code mod says of it while the mod runs (review/mod-watcher, rewritten
    every 1.5 s): 'idle', an ask made now reaches the session at once, by a prompt of the mod's; 'busy',
    once its turn ends. None where no mod runs: a closed session, Codex, no mod."""
    record = session_record(session)
    try:
        watcher = record / 'review' / 'mod-watcher'
        if time.time() - watcher.stat().st_mtime >= fresh_seconds:
            return None
        state = watcher.read_text().strip()
    except (OSError, TypeError):
        return None
    return state if state in ('idle', 'busy') else None


def is_closed(session):
    """Whether the session is closed, as far as can be told: its Claude Code mod beat for it once and has
    stopped for a minute (its app quit, or the session was closed), so an ask left for it would wait unread
    until it is resumed. Where no mod ever ran (Codex, no mod) it cannot be told, and is taken as open."""
    record = session_record(session)
    try:
        return time.time() - (record / 'review' / 'mod-watcher').stat().st_mtime >= closed_seconds
    except (OSError, TypeError):
        return False


def mark_unwatched(session):
    """Marks that an ask for the session was made while no command waited: its mod sends it on. The
    mark is made where the session has no record yet too (it ran a review and edited nothing), and its
    mod then beats there."""
    record = session_record(session)
    if record:
        (record / 'review').mkdir(parents=True, exist_ok=True)
        # The time, to the millisecond, as code/'s records keep times: each mark another.
        (record / 'review' / 'unwatched-comment').write_text(
            datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'))


def note_log(session, log):
    """Notes a log that is not one of the session's own pages' but has asks for it, each naming it as its
    owner (a store every page showing a thread from elsewhere shares): the session's prompt hook and
    waiting command look there too (noted_logs())."""
    record = session_record(session)
    if record and pathlib.Path(log) not in noted_logs(session):
        (record / 'review').mkdir(parents=True, exist_ok=True)
        with open(record / 'review' / 'logs', 'a') as logs:
            logs.write(f'{log}\n')


def noted_logs(session):
    """The logs note_log() noted for the session, by their paths."""
    record = session_record(session)
    try:
        return [pathlib.Path(line) for line in (record / 'review' / 'logs').read_text().splitlines() if line]
    except (OSError, TypeError):
        return []


def claim(log, session):
    """Makes the session the owner of the review whose log this is, where the review has none, or its
    owner is closed (is_closed()); returns whether it did. A docdiff review keeps its owner in .run.json
    beside its log: the session that ran it last. One run outside a session, or before reviews kept their
    owner, gets the session whose waiting command waits on it first, and so does one whose owner closed,
    so its asks reach that session once no command waits, not the clipboard. An open owner stays, though
    another session waits on the review; a store every page shares, and code/'s logs, have no .run.json
    and are nobody's."""
    run = log.with_name('.run.json')
    if not session_record(session) or not run.is_file():
        return False
    with locked(log):
        try:
            record = json.loads(run.read_text())
        except (OSError, ValueError):
            return False
        if not isinstance(record, dict) or (record.get('owner') and not is_closed(record['owner'])):
            return False
        # By a rename, as the server reads the file at any time.
        fresh = run.with_name(f'.run.json-{os.getpid()}')
        fresh.write_text(json.dumps({**record, 'owner': session}))
        os.replace(fresh, run)
    return True


def delivery(log, session):
    """When an ask made now on the log reaches the session it is for: 'now', taken by a command waiting
    on the log, or sent on by the session's mod while it is idle; 'turn', by that mod as the session's
    turn ends; 'message', with the user's next message there, by the prompt hook."""
    if watching(log, session) == 'wait':
        return 'now'
    return {'idle': 'now', 'busy': 'turn'}.get(mod_state(session), 'message')


def asked(log, record, unwatched=None):
    """Adds an ask to the log, for a page; returns it and what watches the log (see watching()). A
    waiting command takes it from there. With a shell's command watching, it is marked as that one's;
    with nobody, as handed over by `unwatched` when the page has such a way (the clipboard), and else
    it waits for whoever hands over next. An ask naming its owner is watched by the owner's own waiting
    command too."""
    with locked(log):
        watcher = watching(log, record.get('owner'))
        ask = append(log, record)
        if watcher != 'wait' and (watcher or unwatched):
            mark(log, [ask], watcher or unwatched)
    return ask, watcher


def hand_over(log, by, tell):
    """Tells each ask nobody was handed, then marks them; returns how many. An ask told and not
    marked, as when the telling fails, is told again the next time."""
    if not log.is_file():
        return 0
    with locked(log):
        asks = waiting(log)
        for ask in asks:
            tell(ask)
        sys.stdout.flush()
        mark(log, asks, by)
    return len(asks)


def wait(logs, tell):
    """Hands over the logs' asks nobody was handed, or else waits for the next ones, and returns: what
    a command does that Claude keeps in the background and starts again each time it ends. While it
    waits, the logs' watchers say so."""
    sizes = {}
    while True:
        handed = 0
        for log in logs:
            beat(log)
            size = log.stat().st_size if log.is_file() else 0
            if sizes.get(log) != size:
                sizes[log] = size
                handed += hand_over(log, 'wait', tell)
        if handed:
            return
        time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description="Wait for the asks of review pages, and print them.")
    parser.add_argument('--wait', nargs='+', type=pathlib.Path, required=True, metavar='LOG')
    logs = [log.expanduser() for log in parser.parse_args().wait]
    for log in logs:
        if not log.parent.is_dir():
            sys.exit(f'No such folder: {log.parent}')
    session = os.environ.get('CLAUDE_CODE_SESSION_ID') or os.environ.get('CODEX_THREAD_ID')
    for log in logs:
        claim(log, session)
    wait(logs, lambda ask: print(json.dumps(ask, ensure_ascii=False)))


if __name__ == '__main__':
    main()
