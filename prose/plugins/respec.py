"""ReSpec specs: a changed .html file under an index.html that holds a respecConfig stands for that
spec, which shows as one doc. The page renders it: each side loads in a hidden frame, and SCRIPT posts
the renders to the server, which keeps them in <out>/rendered/<sources id>.html, so an unchanged side
never renders twice. The frame gets the spec's sources at a commit, /src/<commit>/<path>, or in the working
tree, /src/new/<path> (/src/old/ is the base); with ?render=1 the entry file also gets RENDER, which posts
the rendered spec up. A commit other than the base and the head is a version a review round names; a
tree (/src/<tree>/) is the version last reviewed with the base's later changes in it (docdiff's replayed()).
A comment's suggestion renders so too, from the head's sources with the file it is in patched,
/src/p-<id>/<path>, and comes up in place, /suggested (see suggested()).
"""
# docdiff, the running docdiff.py, is set by its load_plugins().
import hashlib, html, json, mimetypes, os, pathlib, re

PATHS = ['*.html']
# Renders of suggestions come in with no rebuild (see suggested()).
IN_PLACE = ['/suggested']

# This plugin's style and script for the page are page/respec.css and page/respec.js (see page_code() in
# docdiff.py).

# Runs in a spec's render frame, after the spec: once ReSpec is done, posts the page the rendered spec
# cut down to what is worth diffing. Navigation, the index, ReSpec's copy buttons with their icons and
# status, which a newer ReSpec adds, and section numbers go (numbers would mark
# every heading after an added section); sections and heading wrappers are unwrapped, so headings,
# paragraphs and list items are the blocks the diff pairs. A framed ReSpec reports progress to its parent
# through parent.location, which a frame of another origin cannot read, and stops; so the frame
# keeps its parent for the result and tells ReSpec it has none.
RENDER = '''(async()=>{const up=parent,t=Date.now(),say=m=>up.postMessage(m,'*');window.parent=window;
while(!document.respec){if(Date.now()-t>60000)return say({error:'ReSpec did not load'});await new Promise(r=>setTimeout(r,200));}
try{await document.respec.ready;}catch(e){return say({error:'ReSpec failed: '+e});}
const b=document.body.cloneNode(true);
b.querySelectorAll('script,style,link,meta,iframe,#toc,#toc-nav,#index,#respec-ui,.dfn-panel,.self-link,.secno,.respec-button-copy-paste,.respec-copy-sprite,#respec-copy-status').forEach(e=>e.remove());
b.querySelectorAll('section,.header-wrapper').forEach(e=>e.replaceWith(...e.childNodes));
b.querySelectorAll('[id^="ref-for-"]').forEach(e=>e.removeAttribute('id'));
say({html:b.innerHTML});})();'''


def doc(repo, revs, path, memo):
    return spec_index(repo, revs, path, memo.setdefault('respec', {})) if path.endswith('.html') else None


def spec_index(repo, revs, path, memo):
    """The ReSpec spec a source file belongs to: the nearest index.html at or above it that holds a
    respecConfig on either side; None if there is none."""
    d = os.path.dirname(path)
    if d not in memo:
        index = os.path.join(d, 'index.html')
        if any(b'respecConfig' in (docdiff.read(repo, rev, index) or b'') for rev in revs):
            memo[d] = index
        else:
            memo[d] = spec_index(repo, revs, d, memo) if d else None
    return memo[d]


def spec_id(repo, rev, index):
    """Names a spec's sources as they are at rev (None: the working tree): the hash of its directory."""
    d = os.path.dirname(index)
    if rev is not None:
        return docdiff.git(repo, 'rev-parse', f'{rev}:{d}').stdout.decode().strip()
    h = hashlib.sha1()
    for f in sorted(docdiff.git(repo, 'ls-files', '-co', '--exclude-standard', '--', d or '.').stdout.decode().splitlines()):
        h.update(f.encode() + b'\0' + (docdiff.read(repo, None, f) or b'') + b'\0')
    return h.hexdigest()


def htmls(repo, base, head, old, new, out):
    """A spec at base and at head, as rendered; until both sides are, the frames that render them."""
    if not (new or old).endswith('.html'):
        return None
    sides = [(s, rev, p, spec_id(repo, rev, p)) for s, rev, p in (('old', base, old), ('new', head, new)) if p]
    got = {s: out / 'rendered' / f'{i}.html' for s, _, _, i in sides}
    pending = [x for x in sides if not got[x[0]].exists()]
    text = lambda s: undated(got[s].read_text()) if s in got and got[s].exists() else ''
    # A side's commit by its full id; a full id as it comes, which a tree's is (docdiff's replayed()).
    full_id = lambda rev: rev if re.fullmatch(r'[0-9a-f]{40}', rev) else docdiff.commit(repo, rev)
    frames = ''.join(f'<iframe class="render" sandbox="allow-scripts allow-same-origin" data-id="{i}" '
                     f'data-src="src/{full_id(rev) if rev else "new"}/{html.escape(p)}?render=1"></iframe>'
                     for s, rev, p, i in pending)
    return text('old'), text('new'), ('rendering with ReSpec…', frames) if pending else None


# A reference's date in the bibliography, " 22 June 2026.": ReSpec looks it up (specref) when it renders,
# so two renders on different days differ there with no edit to the spec.
LOOKED_UP_DATE = re.compile(r' \d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}\.')
# ReSpec's hidden icon sprites, such as its dfn panel's copy icon: a newer ReSpec adds them where an older
# one did not, so a version rendered weeks before the head differs from it there with no edit to the spec.
ICON_SPRITE = re.compile(r'<svg class="respec-[\w-]+" aria-hidden="true">.*?</svg>', re.S)


def undated(page):
    """A render with what the day it was made on put in it taken out, its references' dates (see
    LOOKED_UP_DATE) and ReSpec's icon sprites (ICON_SPRITE), as the diff and the versions a review round
    keeps see it; the renders kept stay as ReSpec made them."""
    page = ICON_SPRITE.sub('', page)
    return re.sub(r'<dl class="bibliography">.*?</dl>', lambda m: LOOKED_UP_DATE.sub('', m.group(0)), page, flags=re.S)


# A version a review round kept from a build before reads as this code renders it now (see docdiff's
# version()).
kept = undated


def suggested(run, doc, path, text):
    """The spec doc at the head with its source file path reading text (a comment's suggestion in it), for
    review.py's suggestion(): {old, new}, the head's render and this one; or, until both are rendered,
    {pending, src}, src the frame that renders this one, served the head's sources with that file patched
    (/src/p-<id>/), None while it is rendered and the head's render is awaited. None for a doc not a spec."""
    if not doc.endswith('.html'):
        return None
    repo, out = pathlib.Path(run['repo']), pathlib.Path(run['out'])
    k = (run['repo'], run['head'], doc)
    head = specs[k] = specs.get(k) or spec_id(repo, run['head'], doc)
    i = hashlib.sha1(f'{head}\0{path}\0{text}'.encode()).hexdigest()
    got = [out / 'rendered' / f'{x}.html' for x in (head, i)]
    if all(f.exists() for f in got):
        return {'old': undated(got[0].read_text()), 'new': undated(got[1].read_text())}
    patch = out / 'patched' / f'{i}.json'
    if not patch.exists():
        patch.parent.mkdir(exist_ok=True)
        patch.write_text(json.dumps({'path': path, 'text': text}))
    return {'pending': i, 'src': None if got[1].exists() else f'src/p-{i}/{doc}?render=1'}


# The ids of specs at a commit (see spec_id()), as they do not change.
specs = {}


def get(run, path, query):
    """A spec's sources at a commit of its repo, or on either side, for its render frame; or at the head with
    a suggestion in a file (p-<id>, see suggested())."""
    m = re.fullmatch(r'/src/(old|new|[0-9a-f]{40}|p-[0-9a-f]{40})/(.+)', path)
    if not m:
        return None
    path = os.path.normpath(m.group(2))
    which = m.group(1)
    rev = run['base'] if which == 'old' else run.get('head') if which == 'new' or which.startswith('p-') else which
    patch = pathlib.Path(run['out']) / 'patched' / f'{which[2:]}.json'
    patch = json.loads(patch.read_text()) if which.startswith('p-') and patch.exists() else {}
    data = (None if os.path.isabs(path) or path.startswith('..') else patch['text'].encode() if path == patch.get('path')
            else docdiff.read(pathlib.Path(run['repo']), rev, path))
    if data is not None and query == 'render=1':
        data += f'<script>{RENDER}</script>'.encode()
    return data, mimetypes.guess_type(path)[0] or 'application/octet-stream'


def post(out, path, req):
    """Keeps the renders the page posts: of the sides, which the page is rebuilt with, or of suggestions
    (/suggested), which it shows in place."""
    if path not in ('/rendered', '/suggested'):
        return None
    (out / 'rendered').mkdir(exist_ok=True)
    for r in req['renders']:
        if re.fullmatch(r'[0-9a-f]{40,64}', r['id']):
            (out / 'rendered' / f'{r["id"]}.html').write_text(r['html'])
    return {}
