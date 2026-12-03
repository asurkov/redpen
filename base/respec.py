"""What a ReSpec spec's render needs on both of redpen's pages, docdiff's (prose/plugins/respec.py) and
the code page's Rendered view (code/review.py). A spec renders in a browser frame, which runs RENDER after
it and posts the render up; undated() takes out what the day of a render put in it.

The code page also traces each rendered block back to the lines of the source it comes from, as pandoc's
sourcepos does for Markdown: the sources a frame gets are marked() first, each start tag with the lines
of its element, and ReSpec keeps the marks on the elements it keeps. places() reads them in a block of the
render, and unmarked() takes them out again, which leaves the render as it is without them.

  marked(text, name)  a source with its tags marked, name being the file's
  places(block)       where a rendered block's marks say it comes from
  unmarked(page)      the render without the marks
"""
import bisect, html, html.parser, re

# Runs in a spec's render frame, after the spec: once ReSpec is done, posts the page the rendered spec
# cut down to what is worth diffing. Navigation, the index, ReSpec's copy buttons with their icons and
# status, which a newer ReSpec adds, and section numbers go (numbers would mark
# every heading after an added section); sections and heading wrappers are unwrapped, so headings,
# paragraphs and list items are the blocks the diff pairs. A framed ReSpec reports progress to its parent
# through parent.location, which a frame of another origin cannot read, and stops; so the frame
# keeps its parent for the result and tells ReSpec it has none. ReSpec starts by the time the page's
# scripts have run, before it is loaded: one not there 3 s after that did not load (no network, say),
# and the frame says so then, not after the minute it waits at most.
RENDER = '''(async()=>{const up=parent,t=Date.now(),say=m=>up.postMessage(m,'*');window.parent=window;let loaded=0;
while(!document.respec){if(document.readyState==='complete')loaded||=Date.now();
if(Date.now()-t>60000||loaded&&Date.now()-loaded>3000)return say({error:'ReSpec did not load'});await new Promise(r=>setTimeout(r,200));}
try{await document.respec.ready;}catch(e){return say({error:'ReSpec failed: '+e});}
const b=document.body.cloneNode(true);
b.querySelectorAll('script,style,link,meta,iframe,#toc,#toc-nav,#index,#respec-ui,.dfn-panel,.self-link,.secno,.respec-button-copy-paste,.respec-copy-sprite,#respec-copy-status').forEach(e=>e.remove());
b.querySelectorAll('section,.header-wrapper').forEach(e=>e.replaceWith(...e.childNodes));
b.querySelectorAll('[id^="ref-for-"]').forEach(e=>e.removeAttribute('id'));
say({html:b.innerHTML});})();'''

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


# An element's lines in its source, as marked() puts them on its start tag and a browser writes the
# attribute back: the file, its first line and its last, from 1.
MARK = re.compile(r' data-rp="([^"]*):(\d+)-(\d+)"')
# A respecConfig that reads the spec's body as Markdown, whose blocks come from no tag.
MARKDOWN_BODY = re.compile(r'''\bformat\s*:\s*["']markdown["']''')
# An include's address in its start tag; not data-include-format's or data-include-replace's.
INCLUDE = re.compile(r'''(\sdata-include\s*=\s*)(["']?)([^"'\s>]*)''')
# Elements with no end tag.
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
# HTML's ends that go unwritten: an element of the key's name open on top ends where one of these starts.
ENDED_BY = {
    'p': {'address', 'article', 'aside', 'blockquote', 'dd', 'details', 'div', 'dl', 'dt', 'fieldset', 'figcaption',
          'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'li', 'main', 'nav', 'ol', 'p',
          'pre', 'section', 'table', 'ul'},
    'li': {'li'},
    'dt': {'dt', 'dd'},
    'dd': {'dt', 'dd'},
    'tr': {'tr'},
    'td': {'td', 'th', 'tr'},
    'th': {'td', 'th', 'tr'},
    'option': {'option'},
}


def marked(text, name):
    """A spec's HTML source, its entry file or an include, with each start tag marked (MARK) with the lines
    of the element it starts, name being the file's; an include in HTML asks for its file marked too
    (?rp=1), one of text or Markdown for its file as it is. What is in a script or a style stays as it is,
    and so does a source whose respecConfig reads its body as Markdown."""
    if MARKDOWN_BODY.search(text):
        return text
    found = Elements(text)
    out, last = [], 0
    for at, tag, first, end, attrs in found.elements:
        if text[at:at + len(tag)] != tag:
            continue
        closing = len(tag) - (2 if tag.endswith('/>') else 1)
        attrs = dict(attrs)
        if 'data-include' in attrs and (attrs.get('data-include-format') or 'html').lower() not in ('text', 'markdown'):
            tag = INCLUDE.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + ('&' if '?' in m.group(3) else '?') + 'rp=1', tag, 1)
            closing = len(tag) - (2 if tag.endswith('/>') else 1)
        out += [text[last:at], tag[:closing], f' data-rp="{html.escape(name)}:{first}-{end}"', tag[closing:]]
        last = at + len(found.tags[at])
    out.append(text[last:])
    return ''.join(out)


def places(block):
    """Where a rendered block comes from by its marks (MARK): {file: (first line, last line, how many of
    its marks are that file's)}."""
    found = {}
    for name, first, last in MARK.findall(block):
        name = html.unescape(name)
        low, high, count = found.get(name, (int(first), int(last), 0))
        found[name] = (min(low, int(first)), max(high, int(last)), count + 1)
    return found


def unmarked(page):
    return MARK.sub('', page)


class Elements(html.parser.HTMLParser):
    """A source's elements as marked() marks them: [(where its start tag is, the tag, its first line, its
    last line, its attributes)], in the source's order. An element whose end goes unwritten ends at the
    last line before what ends it (ENDED_BY), and one still open at the end, at the source's last line."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.starts = [0] + [m.end() for m in re.finditer('\n', text)]
        self.elements, self.open, self.tags = [], [], {}
        self.feed(text)
        self.close()
        while self.open:
            self.ended(len(text))

    def handle_starttag(self, tag, attrs):
        at = self.tag_start()
        while self.open and tag in ENDED_BY.get(self.open[-1][0], ()):
            self.ended(at)
        self.add(tag, attrs, at, is_void=tag in VOID)

    def handle_startendtag(self, tag, attrs):
        self.add(tag, attrs, self.tag_start(), is_void=True)

    def handle_endtag(self, tag):
        if not any(name == tag for name, _ in self.open):
            return
        # The elements in it whose ends go unwritten end before its end tag.
        while self.open[-1][0] != tag:
            self.ended(self.tag_start())
        _, element = self.open.pop()
        element[3] = max(element[2], self.getpos()[0])

    def add(self, tag, attrs, at, is_void):
        raw = self.get_starttag_text()
        self.tags[at] = raw
        element = [at, raw, self.getpos()[0], self.getpos()[0], attrs]
        self.elements.append(element)
        if not is_void:
            self.open.append((tag, element))

    def ended(self, at):
        """Ends the element open on top before the offset at: at the last line with anything on it before."""
        _, element = self.open.pop()
        while at > 0 and self.text[at - 1].isspace():
            at -= 1
        element[3] = max(element[2], bisect.bisect_right(self.starts, at - 1))

    def tag_start(self):
        line, column = self.getpos()
        return self.starts[line - 1] + column
