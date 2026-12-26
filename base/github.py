"""GitHub's API, for redpen's parts: a PR's review comments, comments and reviews read page by page with their
ETags, the PR's own title and state, its review threads with their resolved state (GraphQL, with a token), a
PR's addresses on GitHub (pr_url(), files_url(), line_url()), and what a part writes there: your comments as
your pending review (push()), which submit() submits on your word, a thread resolved or reopened (settle()), anything else by
ask(). A token only from GITHUB_TOKEN, never kept. REDPEN_GITHUB_API sends every call to a stand-in for
GitHub's API instead, a test's."""
import hashlib, json, os, re, time, urllib.error, urllib.parse, urllib.request

API = os.environ.get('REDPEN_GITHUB_API') or 'https://api.github.com'
AGENT = 'redpen (github.com/asurkov/redpen)'
# A page load asks GitHub for the PR's comments again once they are older than this, in seconds.
FRESH = 300


class Refused(Exception):
    """GitHub said no, in its own words, or was not reached."""


def fetch(slug, n, cache):
    """Asks GitHub for the PR's review comments, comments and reviews, page by page, and for the PR itself
    (data's pr, its facts()), each with its last ETag; offline or rate limited, keeps what it had and says
    why. Once for each head of the PR, also what was pushed to its branch (data's pushes, pushes()). With a
    token, also its review threads (threads()), whose resolved state the REST API does not give, and once
    whose token it is (me); without one, none."""
    token, pages, data, now = os.environ.get('GITHUB_TOKEN'), dict(cache.get('pages', {})), {}, time.time()

    def page(url):
        was = pages.get(url)
        ask = {'User-Agent': AGENT, 'Accept': 'application/vnd.github+json',
               **({'If-None-Match': was['etag']} if was and was.get('etag') else {}),
               **({'Authorization': f'Bearer {token}'} if token else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=ask), timeout=10) as r:
                pages[url] = {'etag': r.headers.get('ETag'), 'items': json.load(r),
                              'next': next(iter(re.findall(r'<([^>]+)>;\s*rel="next"', r.headers.get('Link') or '')), None)}
        except urllib.error.HTTPError as e:
            if e.code != 304 or not was:
                raise
        return pages[url]
    try:
        for kind, path in (('review', f'pulls/{n}/comments'), ('issue', f'issues/{n}/comments'), ('reviews', f'pulls/{n}/reviews')):
            url, data[kind] = f'{API}/repos/{slug}/{path}?per_page=100', []
            while url:
                got = page(url)
                data[kind] += got['items']
                url = got['next']
        # The PR itself, for what the page says of it: of all GitHub tells, its facts() alone are kept.
        url = f'{API}/repos/{slug}/pulls/{n}'
        if 'branch' not in ((pages.get(url) or {}).get('items') or {'branch': None}):
            # Kept before its base, or its branch, was one of the facts: asked for anew, whatever its ETag.
            del pages[url]
        data['pr'] = pages[url]['items'] = facts(page(url)['items'])
    except urllib.error.HTTPError as e:
        reset = e.headers.get('X-RateLimit-Reset')
        why = (f'rate limited until {time.strftime("%H:%M", time.localtime(int(reset)))}' if e.headers.get('X-RateLimit-Remaining') == '0'
               and reset else f'GitHub answered {e.code}')
        return {**cache, 'checked': now, 'error': why}
    except (urllib.error.URLError, OSError, ValueError):
        return {**cache, 'checked': now, 'error': 'GitHub not reached (offline?)'}
    told, pr = cache.get('data') or {}, data['pr']
    data.update({name: told[name] for name in ('pushes', 'pushedTo') if name in told})
    if pr.get('repo') and pr.get('branch') and data.get('pushedTo') != pr.get('head'):
        # Only the menu of the PR's older versions wants these: with no answer, it has those it knew. An answer
        # that nothing changed counts as a call too with no token, so they are asked for once a push.
        try:
            url = f"{API}/repos/{pr['repo']}/activity?ref=refs/heads/{urllib.parse.quote(pr['branch'])}&per_page=100"
            data.update(pushes=pushes(page(url)['items']), pushedTo=pr.get('head'))
        except (OSError, ValueError) as e:
            if getattr(e, 'code', None) == 404:
                data['pushedTo'] = pr.get('head')
        pages.pop(url, None)
    ts, why, me = None, None, cache.get('me')
    if token:
        try:
            ts = threads(slug, n)
            me = me or ask('GET', '/user').get('login')
        except Refused as e:
            ts, why = ts or cache.get('threads'), None if ts else f'resolved threads not read: {e}'
    return {**cache, 'pages': pages, 'data': data, 'threads': ts, **({'me': me} if me else {}), 'fetched': now, 'checked': now, 'error': why}


# The PR's review threads, page by page, and resolving or reopening one: GraphQL alone has threads.
THREADS = ('query($o:String!,$r:String!,$n:Int!,$c:String){repository(owner:$o,name:$r){pullRequest(number:$n){'
           'reviewThreads(first:100,after:$c){pageInfo{hasNextPage endCursor}nodes{id isResolved resolvedBy{login}'
           'comments(first:1){nodes{fullDatabaseId}}}}}}}')


def threads(slug, n):
    """The PR's review threads, [{id, root, resolved, by}]: root the id of its first comment, as the REST
    API gives it, and by who resolved it."""
    o, r = slug.split('/')
    out, after = [], None
    while True:
        got = ask('POST', '/graphql', {'query': THREADS, 'variables': {'o': o, 'r': r, 'n': int(n), 'c': after}})
        page = got['data']['repository']['pullRequest']['reviewThreads']
        out += [{'id': t['id'], 'root': int(t['comments']['nodes'][0]['fullDatabaseId']), 'resolved': t['isResolved'],
                 'by': (t.get('resolvedBy') or {}).get('login')} for t in page['nodes'] if t['comments']['nodes']]
        if not page['pageInfo']['hasNextPage']:
            return out
        after = page['pageInfo']['endCursor']


def ask(method, path, data=None):
    """GitHub's API with GITHUB_TOKEN: what it answers, as JSON; Refused, in GitHub's words, when it says no."""
    return call(method, API + path, data)[0]


def pages(path):
    """Every item of a list GitHub gives page by page."""
    items, url = [], f'{API}{path}?per_page=100'
    while url:
        got, url = call('GET', url)
        items += got
    return items


def call(method, url, data=None):
    """What GitHub answers, as JSON, and the link to its next page, if any."""
    r = urllib.request.Request(url, method=method, data=None if data is None else json.dumps(data).encode(),
                               headers={'User-Agent': AGENT, 'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json',
                                        'Authorization': f'Bearer {os.environ["GITHUB_TOKEN"]}'})
    try:
        with urllib.request.urlopen(r, timeout=20) as r:
            got, more = json.load(r), next(iter(re.findall(r'<([^>]+)>;\s*rel="next"', r.headers.get('Link') or '')), None)
    except urllib.error.HTTPError as e:
        try:
            m = json.load(e)
            why = '; '.join(filter(None, [m.get('message')] + [x if isinstance(x, str) else x.get('message') or json.dumps(x)
                                                                for x in m.get('errors') or []]))
        except ValueError:
            why = ''
        raise Refused(f'GitHub answered {e.code}' + (f': {why}' if why else ''))
    except (urllib.error.URLError, OSError, ValueError):
        raise Refused('GitHub not reached (offline?)')
    # GraphQL answers 200, with what went wrong in errors.
    if isinstance(got, dict) and got.get('errors'):
        raise Refused('GitHub answered: ' + '; '.join(x.get('message') or json.dumps(x) for x in got['errors']))
    return got, more


def facts(pr):
    """What the page says of a PR, of what GitHub tells of it (or of these facts, kept): {title, state,
    author, head, base, branch, repo, opened}, state one of open, draft, merged and closed, head its last
    commit, base the branch it is for, branch its own one and repo where that is (a fork's), opened when."""
    if not isinstance(pr, dict) or 'author' in pr:
        return pr
    state = 'merged' if pr.get('merged') else 'draft' if pr.get('draft') and pr.get('state') == 'open' else pr.get('state')
    head = pr.get('head') or {}
    return {'title': pr.get('title'), 'state': state, 'author': (pr.get('user') or {}).get('login'),
            'head': head.get('sha'), 'base': (pr.get('base') or {}).get('ref'), 'branch': head.get('ref'),
            'repo': (head.get('repo') or {}).get('full_name'), 'opened': pr.get('created_at')}


def pushes(activity):
    """What was pushed to a branch, of what GitHub tells of its activity: [{commit, time}], the commit it was
    at after each push, the newest first."""
    return [{'commit': each['after'], 'time': each.get('timestamp')} for each in activity
            if each.get('activity_type') in ('push', 'force_push', 'branch_creation') and (each.get('after') or '').strip('0')]


def pr_url(slug, n):
    """Where the PR is on GitHub."""
    return f'https://github.com/{slug}/pull/{n}'


def files_url(slug, n, head=None):
    """Where the PR's files are on GitHub, and a pending review is submitted; with head, its files as that
    commit of it has them, whose lines stay where they are once the PR has more commits."""
    return f'{pr_url(slug, n)}/files' + (f'/{head}' if head else '')


def file_anchor(name):
    """A file's place on the page of a PR's files, by its path in the repository."""
    return f'diff-{hashlib.sha256(name.encode()).hexdigest()}'


def line_url(slug, n, head, name, side=None, start=None, end=None):
    """Where lines start..end of a file are among the PR's files as its commit head has them: side R,
    the head's lines; L, the base's. GitHub goes to a line a hunk of its diff has, one taken away by its L
    and any other by its R (an unchanged line's L finds nothing), and for a line outside every hunk opens
    the file's diff, though signed out its older page shows that line too. With no lines, the file there."""
    lines = '' if not start else f'{side}{start}' + (f'-{side}{end}' if end and end != start else '')
    return f'{files_url(slug, n, head)}#{file_anchor(name)}{lines}'


def short(q):
    """A quote of at most 300 characters, cut at a word."""
    q = ' '.join((q or '').split())
    return q[:300].rsplit(' ', 1)[0] + '…' if len(q) > 300 else q


# Adds a thread to a pending review, which GitHub's REST API cannot do: it only makes a review with its comments.
# Its line is the last of several, their first one the start's; one line's names no start (f and fs not given).
THREAD = ('mutation($r:ID!,$p:String!,$f:Int,$fs:DiffSide,$l:Int!,$s:DiffSide!,$b:String!){addPullRequestReviewThread(input:'
          '{pullRequestReviewId:$r,path:$p,startLine:$f,startSide:$fs,line:$l,side:$s,body:$b})'
          '{thread{comments(first:1){nodes{fullDatabaseId}}}}}')


# Adds a reply in a thread of the PR's to a pending review.
REPLY = ('mutation($r:ID!,$t:ID!,$b:String!){addPullRequestReviewThreadReply(input:'
         '{pullRequestReviewId:$r,pullRequestReviewThreadId:$t,body:$b}){comment{fullDatabaseId}}}')


def push(slug, n, head, cs, last, dry=False, body=''):
    """Your comments cs as your pending review on the PR slug#n, whose head the page shows is head, never
    submitted: you submit it on GitHub. With dry, only what it would do, after reading your pending review.
    cs [{id, body, path, line, end, side, where, quote, pushed, why}]: where it is in the PR's files (side L or R),
    from line to end where it spans several,
    or for one without a line where it is in the docs and its quote, and pushed what an earlier push made
    of it, {review, id, body}; why, said of one that cannot go (the caller's to tell), which is left unless
    your pending review has it; last what an earlier push made the review, {review, body}. One that answers a thread of
    the PR's has replyTo, GitHub's id of that thread, and goes into it, whatever its lines; with none
    (GitHub was last asked with no token, and named no thread), it is left until the page asked again.

    The review's own text is body, what you wrote for it, then each comment without a line. Your pending review is your review in state
    PENDING, which GitHub shows its author alone, one per PR. Without one, a push starts it (POST .../reviews
    with no event) with every comment; with one, a comment new to it is added to it, one already in it and
    edited here since is updated, and the review's text rewritten, unless edited on GitHub since. One in a
    review you submitted is left out. Returns {plan: [{id, act, why}], pushed: {comment id: pushed}, review:
    {review, body} once there is one, text: {act, why}, what became of the review's text (text, same or
    leave), url: where to submit it, error}, act one of add, update, text (in the
    review's text), same (there already, as it reads here) and leave (why says why)."""
    norm, side = lambda t: ' '.join((t or '').split()), {'L': 'LEFT', 'R': 'RIGHT'}
    out = {'plan': [], 'pushed': {}, 'review': None, 'url': files_url(slug, n), 'error': None}
    if not os.environ.get('GITHUB_TOKEN'):
        return {**out, 'error': 'the server has no GITHUB_TOKEN, which a push needs'}
    try:
        reviews = pages(f'/repos/{slug}/pulls/{n}/reviews')
        states, pending = {r['id']: r['state'] for r in reviews}, next((r for r in reviews if r['state'] == 'PENDING'), None)
        there = {c['id']: c.get('body') or '' for c in pages(f'/repos/{slug}/pulls/{n}/reviews/{pending["id"]}/comments')} if pending else {}
    except Refused as e:
        return {**out, 'error': str(e)}
    last = last if pending and (last or {}).get('review') == pending['id'] else {}
    adds, edits, texts = [], [], []
    for c in cs:
        p = c.get('pushed') or {}
        act, why = 'add', None
        is_reply = 'replyTo' in c
        is_there = bool(pending) and p.get('review') == pending['id']
        if states.get(p.get('review'), 'PENDING') != 'PENDING':
            act, why = 'leave', 'in a review you submitted on GitHub: edit it there'
        elif is_reply and not c['replyTo']:
            act, why = 'leave', 'GitHub has not named its thread yet: reload the page, then push again'
        elif is_there and p.get('id') in there:
            # On the line it was put on, wherever its lines are here since: not in the review's text beside that.
            act, why = (('same', None) if c['body'] == p['body'] else ('update', None) if norm(there[p['id']]) == norm(p['body'])
                        else ('leave', 'edited on GitHub since it was pushed: left as it reads there'))
        elif c.get('why') and not (is_there and 'id' not in p):
            # One the review's text has already (it was given no id) stays there, by its place.
            act, why = 'leave', c['why']
        elif not is_reply and (not c.get('path') or not c.get('line')):
            texts.append(c)
            continue
        elif pending and pending.get('commit_id') != head and not is_reply:
            act, why = 'leave', (f'your pending review is on {pending["commit_id"][:7]}, this page on {head[:7]}: '
                                 'submit or discard it on GitHub, then push again')
        (adds if act == 'add' else edits if act == 'update' else []).append(c)
        out['plan'].append({'id': c['id'], 'act': act, 'why': why})
    # The review's text: what you wrote for it, then the comments without a line, each its place in the docs,
    # the quoted text and the comment. It is rewritten while it reads as the last push left it.
    text = '\n\n---\n\n'.join([body.strip()] * bool(body.strip()) + [
        f"**{c['where']}**\n\n" + (f"> {q}\n\n" if (q := short(c.get('quote'))) else '') + c['body'] for c in texts])
    now = norm((pending or {}).get('body'))
    act, why = (('same', None) if pending and now == norm(text) else ('text', None) if not now or now == norm(last.get('body'))
                else ('leave', "the review's text was edited on GitHub: left as it reads there"))
    out['plan'] += [{'id': c['id'], 'act': act, 'why': why} for c in texts]
    out['text'] = {'act': act, 'why': why}
    writing = bool(text) and act == 'text'
    if pending:
        out['review'] = {'review': pending['id'], 'body': last.get('body')}
    if dry or not adds and not edits and not writing:
        return out
    try:
        # A reply goes into a review there is: one made with the comments on lines, which the replies follow.
        replies, adds = [c for c in adds if 'replyTo' in c], [c for c in adds if 'replyTo' not in c]

        def reply(c):
            t = ask('POST', '/graphql', {'query': REPLY, 'variables': {'r': pending['node_id'], 't': c['replyTo'], 'b': c['body']}})
            out['pushed'][c['id']] = {'review': pending['id'], 'body': c['body'],
                                      'id': int(t['data']['addPullRequestReviewThreadReply']['comment']['fullDatabaseId'])}
        if not pending:
            pending = ask('POST', f'/repos/{slug}/pulls/{n}/reviews', {'commit_id': head, **({'body': text} if writing else {}),
                          'comments': [{'path': c['path'], 'line': c.get('end') or c['line'], 'side': side[c['side']], 'body': c['body'],
                                        **({'start_line': c['line'], 'start_side': side[c['side']]} if c.get('end') else {})}
                                       for c in adds]})
            out['review'] = {'review': pending['id'], 'body': text if writing else None}
            got = pages(f'/repos/{slug}/pulls/{n}/reviews/{pending["id"]}/comments')
            for c in replies:
                reply(c)
            for c in adds:
                g = next((g for g in got if g.get('path') == c['path'] and norm(g.get('body')) == norm(c['body'])), None)
                got.remove(g) if g else None
                out['pushed'][c['id']] = {'review': pending['id'], 'id': g and g['id'], 'body': c['body']}
        else:
            for c in edits:
                ask('PATCH', f'/repos/{slug}/pulls/comments/{c["pushed"]["id"]}', {'body': c['body']})
                out['pushed'][c['id']] = {**c['pushed'], 'body': c['body']}
            for c in adds:
                t = ask('POST', '/graphql', {'query': THREAD, 'variables': {
                    'r': pending['node_id'], 'p': c['path'], 'l': c.get('end') or c['line'], 's': side[c['side']], 'b': c['body'],
                    **({'f': c['line'], 'fs': side[c['side']]} if c.get('end') else {})}})
                out['pushed'][c['id']] = {'review': pending['id'], 'body': c['body'], 'id': int(
                    t['data']['addPullRequestReviewThread']['thread']['comments']['nodes'][0]['fullDatabaseId'])}
            for c in replies:
                reply(c)
            if writing:
                ask('PUT', f'/repos/{slug}/pulls/{n}/reviews/{pending["id"]}', {'body': text})
                out['review']['body'] = text
        if act in ('text', 'same'):
            out['pushed'].update({c['id']: {'review': pending['id'], 'body': c['body']} for c in texts})
    except Refused as e:
        out['error'] = str(e)
    return out


EVENTS = ('COMMENT', 'APPROVE', 'REQUEST_CHANGES')


def submit(slug, n, head, review, event):
    """Submits your pending review of the PR slug#n (review, its id, as push() left it) as event, one of
    EVENTS: what Submit review does on GitHub, which shows it to everyone from then on. With no pending
    review, a review of that event alone, on the commit head (an approval with no word). Returns {state,
    url} as GitHub answers; Refused, in its words, when it says no (your own PR takes a comment alone)."""
    if not os.environ.get('GITHUB_TOKEN'):
        raise Refused('the server has no GITHUB_TOKEN, which submitting needs')
    got = (ask('POST', f'/repos/{slug}/pulls/{n}/reviews/{review}/events', {'event': event}) if review else
           ask('POST', f'/repos/{slug}/pulls/{n}/reviews', {'commit_id': head, 'event': event}))
    return {'review': got.get('id'), 'state': got.get('state'), 'url': got.get('html_url')}


SETTLE ='mutation($t:ID!){%s(input:{threadId:$t}){thread{isResolved resolvedBy{login}}}}'


def settle(thread, resolved):
    """Resolves the review thread (its GraphQL id) on GitHub, as its Resolve conversation does, or with
    resolved false reopens it; {resolved, by} as GitHub answers. Refused when it says no."""
    if not os.environ.get('GITHUB_TOKEN'):
        raise Refused('the server has no GITHUB_TOKEN, which resolving needs')
    verb = 'resolveReviewThread' if resolved else 'unresolveReviewThread'
    t = ask('POST', '/graphql', {'query': SETTLE % verb, 'variables': {'t': thread}})['data'][verb]['thread']
    return {'resolved': t['isResolved'], 'by': (t.get('resolvedBy') or {}).get('login')}
