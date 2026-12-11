#!/usr/bin/env python3
"""Find Claude desktop sessions by alias or title and print their session ids, for `/redpen @title`;
keep the aliases, for `/alias` and `/aliases`.

Usage: find_session.py <alias, title, part of it, local_… id or session id>
       find_session.py --alias NAME [--force]   this session (CLAUDE_CODE_HOST_SESSION_ID) is NAME
       find_session.py --unalias NAME
       find_session.py --aliases                every alias, with its session's title

The desktop app knows a session as local_<uuid> and by its title; the record of its edits,
`~/.redpen/code/<session>/`, is kept under the id Claude Code gives it, which changes at every /clear.
An alias names the local_<uuid>, so it holds across a /clear; the aliases are kept in
~/.claude/session-aliases.json, {alias: local_<uuid>}. A query that is an alias finds its session
alone. Otherwise up to five matches: an exact title before a partial one, open sessions before
archived ones, the newest first. Under each, its session ids, the current one first, marked "redpen"
when the recorder kept edits under it.

The titles are read from the app's own files, an undocumented format (verified on Claude 18.35363):
if nothing matches a title the sidebar shows, look there first.
"""
import argparse
import glob
import json
import os
import re
import sys
import time

sessions_glob = os.path.expanduser(
    '~/Library/Application Support/Claude/claude-code-sessions/*/*/local_*.json')
record_store = os.path.expanduser('~/.redpen/code')
aliases_path = os.path.expanduser('~/.claude/session-aliases.json')
alias_pattern = re.compile(r'[a-z0-9][a-z0-9._-]*')
shown_matches = 5


def main():
    parser = argparse.ArgumentParser(description='Find Claude desktop sessions; keep their aliases.')
    parser.add_argument('query', nargs='*')
    parser.add_argument('--alias', metavar='NAME')
    parser.add_argument('--force', action='store_true', help='with --alias: take NAME from another session')
    parser.add_argument('--unalias', metavar='NAME')
    parser.add_argument('--aliases', action='store_true')
    args = parser.parse_args()

    if args.alias:
        set_alias(_alias_name(args.alias), args.force)
    elif args.unalias:
        remove_alias(_alias_name(args.unalias))
    elif args.aliases:
        list_aliases()
    else:
        find(' '.join(args.query).strip().lstrip('@').strip('"').lower())


def find(query):
    if not query:
        sys.exit('usage: find_session.py <alias | title | local_… id | session id>')
    sessions = _sessions()
    aliased_id = _aliases().get(query)
    if aliased_id in sessions:
        _print_session(sessions[aliased_id])
        return

    matched_sessions = []
    for session in sessions.values():
        rank = _match_rank(session, query)
        if rank is not None:
            matched_sessions.append((rank, session))
    if not matched_sessions:
        sys.exit(f'no session matches {query!r}')
    matched_sessions.sort(
        key=lambda m: (m[0], bool(m[1].get('isArchived')), -m[1].get('lastActivityAt', 0)))
    for _, session in matched_sessions[:shown_matches]:
        _print_session(session)
    hidden_count = len(matched_sessions) - shown_matches
    if hidden_count > 0:
        print(f'… and {hidden_count} more: give more of the title')


def set_alias(name, is_forced):
    session_id = os.environ.get('CLAUDE_CODE_HOST_SESSION_ID', '')
    if not session_id.startswith('local_'):
        sys.exit('no desktop session here: CLAUDE_CODE_HOST_SESSION_ID is not set')
    aliases = _aliases()
    holder_id = aliases.get(name)
    if holder_id and holder_id != session_id and not is_forced:
        holder = _sessions().get(holder_id, {})
        sys.exit(f"'{name}' is {holder.get('title')!r} {holder_id}: --force to take it")
    aliases[name] = session_id
    _save_aliases(aliases)
    print(f"'{name}' is {_sessions().get(session_id, {}).get('title')!r} {session_id}")


def remove_alias(name):
    aliases = _aliases()
    if aliases.pop(name, None) is None:
        sys.exit(f'no alias {name!r}')
    _save_aliases(aliases)
    print(f"'{name}' removed")


def list_aliases():
    """One line an alias, by name: its session's title, its last activity, and whether it is archived or gone."""
    sessions = _sessions()
    for name, session_id in sorted(_aliases().items()):
        session = sessions.get(session_id)
        if session is None:
            print(f'{name}  {session_id}  gone')
            continue
        archived = '  archived' if session.get('isArchived') else ''
        print(f"{name}  {session.get('title')!r}  last {_last_active(session)}{archived}")


def _print_session(session):
    archived = ' archived' if session.get('isArchived') else ''
    names = [name for name, each in _aliases().items() if each == session['sessionId']]
    aliased = f" alias {','.join(sorted(names))}" if names else ''
    print(f"{session.get('title')!r} {session['sessionId']} last {_last_active(session)}{archived}{aliased}")
    for session_id in _session_ids(session):
        has_edits = os.path.exists(os.path.join(record_store, session_id, 'edited'))
        print(f"  {session_id}{' redpen' if has_edits else ''}")


def _sessions():
    """The app's sessions by their local_… id."""
    sessions = {}
    for path in glob.glob(sessions_glob):
        try:
            with open(path) as f:
                session = json.load(f)
        except (OSError, ValueError):
            continue
        if session.get('sessionId'):
            sessions[session['sessionId']] = session
    return sessions


def _aliases():
    try:
        with open(aliases_path) as f:
            aliases = json.load(f)
    except (OSError, ValueError):
        return {}
    return aliases if isinstance(aliases, dict) else {}


def _save_aliases(aliases):
    os.makedirs(os.path.dirname(aliases_path), exist_ok=True)
    written_path = f'{aliases_path}.{os.getpid()}'
    with open(written_path, 'w') as f:
        json.dump(dict(sorted(aliases.items())), f, indent=1)
        f.write('\n')
    os.replace(written_path, aliases_path)


def _alias_name(text):
    name = text.strip().lstrip('@').lower()
    if not alias_pattern.fullmatch(name):
        sys.exit(f'{text!r}: an alias is letters, digits, ".", "_" and "-", starting with a letter or digit')
    return name


def _last_active(session):
    return time.strftime('%m-%d %H:%M', time.localtime(session.get('lastActivityAt', 0) / 1000))


def _match_rank(session, query):
    """0 for an id or the whole title, 1 for a part of the title, else None."""
    title = (session.get('title') or '').lower()
    if query in (session.get('sessionId', '').lower(), title) or query in _session_ids(session):
        return 0
    return 1 if query in title else None


def _session_ids(session):
    """The ids Claude Code gave the session: the current one, then those before each /clear, newest first."""
    current = session.get('cliSessionId')
    prior = [each for each in reversed(session.get('priorCliSessionIds') or []) if each != current]
    return ([current] if current else []) + prior


if __name__ == '__main__':
    main()
