#!/usr/bin/env python3
"""Find Claude desktop sessions by title and print their session ids, for `/redpen @title`.

Usage: find_session.py <title, part of it, local_… id or session id>

The desktop app knows a session as local_<uuid> and by its title; the record of its edits,
`~/.redpen/code/<session>/`, is kept under the id Claude Code gives it, which changes at every /clear.
Prints up to five matches: an exact title before a partial one, open sessions before archived ones,
the newest first. Under each, its session ids, the current one first, marked "redpen" when the
recorder kept edits under it.

The titles are read from the app's own files, an undocumented format (verified on Claude 18.35363):
if nothing matches a title the sidebar shows, look there first.
"""
import glob
import json
import os
import sys
import time

sessions_glob = os.path.expanduser(
    '~/Library/Application Support/Claude/claude-code-sessions/*/*/local_*.json')
record_store = os.path.expanduser('~/.redpen/code')
shown_matches = 5


def main():
    query = ' '.join(sys.argv[1:]).strip().lstrip('@').strip('"').lower()
    if not query:
        sys.exit('usage: find_session.py <title | local_… id | session id>')

    matched_sessions = []
    for path in glob.glob(sessions_glob):
        try:
            with open(path) as f:
                session = json.load(f)
        except (OSError, ValueError):
            continue
        rank = _match_rank(session, query)
        if rank is not None:
            matched_sessions.append((rank, session))

    if not matched_sessions:
        sys.exit(f'no session matches {query!r}')
    matched_sessions.sort(
        key=lambda m: (m[0], bool(m[1].get('isArchived')), -m[1].get('lastActivityAt', 0)))
    for _, session in matched_sessions[:shown_matches]:
        last_active = time.strftime(
            '%m-%d %H:%M', time.localtime(session.get('lastActivityAt', 0) / 1000))
        archived = ' archived' if session.get('isArchived') else ''
        print(f"{session.get('title')!r} {session['sessionId']} last {last_active}{archived}")
        for session_id in _session_ids(session):
            has_edits = os.path.exists(os.path.join(record_store, session_id, 'edited'))
            print(f"  {session_id}{' redpen' if has_edits else ''}")
    hidden_count = len(matched_sessions) - shown_matches
    if hidden_count > 0:
        print(f'… and {hidden_count} more: give more of the title')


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
