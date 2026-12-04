"""GitHub's API, for redpen's parts: a PR's review comments, comments and reviews read page by page with their
ETags, its review threads with their resolved state (GraphQL, with a token), and what a part writes there
(ask()). A token only from GITHUB_TOKEN, never kept. REDPEN_GITHUB_API (or docdiff's DOCDIFF_GITHUB_API)
sends every call to a stand-in for GitHub's API instead, a test's."""
import json, os, re, subprocess, time, urllib.error, urllib.request

API = os.environ.get('REDPEN_GITHUB_API') or os.environ.get('DOCDIFF_GITHUB_API') or 'https://api.github.com'
AGENT = 'redpen (github.com/asurkov/redpen)'
# A page load asks GitHub for the PR's comments again once they are older than this, in seconds.
FRESH = 300


class Refused(Exception):
    """GitHub said no, in its own words, or was not reached."""


def pr_of(repo, pr):
    """The PR's owner/repo and number."""
    m = re.fullmatch(r'(?:https://github\.com/)?(?:([\w.-]+/[\w.-]+)(?:/pull/|#))?#?(\d+)(?:/.*)?', pr.strip())
    if not m:
        raise ValueError(f'--pr {pr}: not a PR URL, owner/repo#N or N')
    slug = m.group(1)
    if not slug:
        origin = subprocess.run(['git', '-C', str(repo), 'remote', 'get-url', 'origin'], capture_output=True, text=True).stdout.strip()
        o = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', origin)
        if not o:
            raise ValueError(f'--pr {pr}: the origin remote is not on GitHub ({origin or "none"}); use owner/repo#N')
        slug = o.group(1)
    return slug, m.group(2)


def whoami():
    """GITHUB_TOKEN's user (GET /user), or None when GitHub does not say; kept by remarks(), the token never."""
    ask = {'User-Agent': AGENT, 'Accept': 'application/vnd.github+json', 'Authorization': f'Bearer {os.environ["GITHUB_TOKEN"]}'}
    try:
        with urllib.request.urlopen(urllib.request.Request(f'{API}/user', headers=ask), timeout=10) as r:
            return json.load(r).get('login')
    except (urllib.error.URLError, OSError, ValueError):
        return None


def fetch(slug, n, cache):
    """Asks GitHub for the PR's review comments, comments and reviews, page by page, each with its last
    ETag; offline or rate limited, keeps what it had and says why. With a token, also its review threads
    (threads()), whose resolved state the REST API does not give; without one, none."""
    token, pages, data, now = os.environ.get('GITHUB_TOKEN'), dict(cache.get('pages', {})), {}, time.time()
    try:
        for kind, path in (('review', f'pulls/{n}/comments'), ('issue', f'issues/{n}/comments'), ('reviews', f'pulls/{n}/reviews')):
            url, data[kind] = f'{API}/repos/{slug}/{path}?per_page=100', []
            while url:
                was = pages.get(url)
                ask = {'User-Agent': AGENT, 'Accept': 'application/vnd.github+json',
                       **({'If-None-Match': was['etag']} if was and was.get('etag') else {}),
                       **({'Authorization': f'Bearer {token}'} if token else {})}
                try:
                    with urllib.request.urlopen(urllib.request.Request(url, headers=ask), timeout=10) as r:
                        got = pages[url] = {'etag': r.headers.get('ETag'), 'items': json.load(r),
                                            'next': next(iter(re.findall(r'<([^>]+)>;\s*rel="next"', r.headers.get('Link') or '')), None)}
                except urllib.error.HTTPError as e:
                    if e.code != 304 or not was:
                        raise
                    got = was
                data[kind] += got['items']
                url = got['next']
    except urllib.error.HTTPError as e:
        reset = e.headers.get('X-RateLimit-Reset')
        why = (f'rate limited until {time.strftime("%H:%M", time.localtime(int(reset)))}' if e.headers.get('X-RateLimit-Remaining') == '0'
               and reset else f'GitHub answered {e.code}')
        return {**cache, 'checked': now, 'error': why}
    except (urllib.error.URLError, OSError, ValueError):
        return {**cache, 'checked': now, 'error': 'GitHub not reached (offline?)'}
    ts, why = None, None
    if token:
        try:
            ts = threads(slug, n)
        except Refused as e:
            ts, why = cache.get('threads'), f'resolved threads not read: {e}'
    return {**cache, 'pages': pages, 'data': data, 'threads': ts, 'fetched': now, 'checked': now, 'error': why}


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
