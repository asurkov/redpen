// The Rendered view of a Markdown file, or of a file of a ReSpec spec, the whole spec: its two texts
// rendered and diffed block by block as docdiff diffs a doc (the server's /rendered; a spec rendered by
// renderedSpecs() first), in a frame that runs none of the doc's own scripts or handlers,
// its changes stepped through as the editor's are. What is done to a change is done to the lines of
// the source it comes from: the page's bar over the frame has its buttons.
export class RenderedView {
  // frame: the sandboxed frame the doc is shown in. handlers: takeKey, the page's keys, which the
  // frame takes once clicked in; picked(), when another change, or a block shown unchanged, becomes
  // the current one.
  constructor(frame, handlers) {
    this.frame = frame;
    this.handlers = handlers;
    // Each change: its key and its marks (the elements of one data-g, as docdiff groups them), in the
    // doc's order.
    this.changes = [];
    this.current = -1;
    // The doc's blocks shown unchanged that have a thread, and the one of them current, if any: a
    // change and such a block are never current both.
    this.threadedBlocks = [];
    this.block = null;
    // The doc's blocks shown unchanged, each with its words (see reading()), once read.
    this.stillBlocks = null;
  }

  // Shows the server's diff, a page's HTML: at the first change, at the last one ('last'), or where it
  // was ('kept': the current change kept by its key; one edited since, by its place among the
  // changes; one gone from the end, none).
  async show(html, place) {
    const was = place === 'kept'
      ? { top: this.frame.contentWindow?.scrollY || 0, key: this.changes[this.current]?.key, index: this.current }
      : null;
    // Its links resolve against the page's address, as page.html's do.
    await new Promise(resolve => {
      this.frame.addEventListener('load', resolve, { once: true });
      this.frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8">'
        + '<link rel="stylesheet" href="../../page/tokens.css"><link rel="stylesheet" href="../../page/rendered.css">'
        + `</head><body><main>${html}</main></body></html>`;
    });
    const doc = this.frame.contentDocument;
    doc.addEventListener('keydown', this.handlers.takeKey, true);
    doc.addEventListener('click', event => this.follow(event));
    const groups = new Map();
    for (const mark of doc.querySelectorAll('[data-g]')) {
      groups.set(mark.dataset.g, [...(groups.get(mark.dataset.g) || []), mark]);
    }
    this.changes = [...groups.values()].map(marks => ({ key: marks[0].dataset.k, marks }));
    this.current = -1;
    this.threadedBlocks = [];
    this.block = null;
    this.stillBlocks = null;
    if (was) {
      this.frame.contentWindow.scrollTo(0, was.top);
      const kept = this.changes.findIndex(change => change.key === was.key);
      this.pick(kept >= 0 ? kept : was.index < this.changes.length ? was.index : -1);
    } else {
      this.goTo(place === 'last' ? this.changes.length - 1 : 0);
    }
  }

  // Steps to the next or previous change: from the current one, or with none from the top of the view.
  // Says whether there was one that way.
  go(direction) {
    let index;
    if (this.current >= 0) {
      index = this.current + (direction === 'next' ? 1 : -1);
    } else if (direction === 'next') {
      index = this.changes.findIndex(change => change.marks.at(-1).getBoundingClientRect().bottom > 0);
    } else {
      index = this.changes.findLastIndex(change => change.marks[0].getBoundingClientRect().top < 0);
    }
    if (!this.changes[index]) {
      return false;
    }
    this.goTo(index);
    return true;
  }

  // Makes the change at index the current one and brings it into view, unless it is in view already.
  goTo(index) {
    const change = this.changes[index];
    const box = change?.marks[0].getBoundingClientRect();
    if (box && (box.top < 0 || box.bottom > this.frame.contentWindow.innerHeight)) {
      change.marks[0].scrollIntoView({ block: 'center' });
    }
    this.pick(change ? index : -1);
  }

  pick(index) {
    this.changes[this.current]?.marks.forEach(mark => mark.classList.remove('current'));
    this.block?.classList.remove('current');
    this.block = null;
    this.current = index;
    this.changes[index]?.marks.forEach(mark => mark.classList.add('current'));
    this.handlers.picked();
  }

  // Makes a block shown unchanged the current one, for its threads and to revise it, and brings it into
  // view unless it is in view already; one clicked (isClicked) is where the reader looks, and stays.
  pickBlock(block, isClicked = false) {
    this.pick(-1);
    this.block = block;
    block.classList.add('current');
    const box = block.getBoundingClientRect();
    if (!isClicked && (box.top < 0 || box.bottom > this.frame.contentWindow.innerHeight)) {
      block.scrollIntoView({ block: 'center' });
    }
    this.handlers.picked();
  }

  // The doc's blocks as the diff lays them out: its top-level blocks, a list's items each one, and a
  // definition list's terms and definitions.
  items() {
    const main = this.frame.contentDocument?.querySelector('main');
    return [...main?.children || []].flatMap(child => (/^(UL|OL|DL)$/.test(child.tagName) ? [...child.children] : [child]));
  }

  // The doc's blocks shown unchanged, none in a change, each with its words, in the doc's order.
  stills() {
    this.stillBlocks ||= this.items().filter(item => !item.matches('[data-g]') && !item.querySelector('[data-g]'))
      .map(block => ({ block, text: words(block) }));
    return this.stillBlocks;
  }

  // The nth of the doc's blocks shown unchanged whose words are these.
  reading(text, nth) {
    return this.stills().filter(still => still.text === text)[nth]?.block || null;
  }

  // The doc's blocks the text selected in it is in, in order; none with nothing selected.
  selectedItems() {
    const selection = this.frame.contentWindow?.getSelection();
    return selection && !selection.isCollapsed ? this.items().filter(item => selection.containsNode(item, true)) : [];
  }

  // Marks the blocks shown unchanged that have a thread.
  markThreadedBlocks(blocks) {
    this.threadedBlocks.forEach(block => block.classList.remove('threaded'));
    this.threadedBlocks = blocks;
    blocks.forEach(block => block.classList.add('threaded'));
  }

  // Marks the changes that have a thread, by their keys.
  markThreaded(keys) {
    for (const change of this.changes) {
      change.marks.forEach(mark => mark.classList.toggle('threaded', keys.has(change.key)));
    }
  }

  // Marks, in the margin, the doc's blocks that the changes at indices are in: an overview block's.
  markOutlined(indices) {
    this.frame.contentDocument?.querySelectorAll('.outlined').forEach(node => node.classList.remove('outlined'));
    for (const index of indices) {
      for (const mark of this.changes[index]?.marks || []) {
        // A table's row by its first cell: one bar to a row.
        const cell = mark.closest('td, th');
        const block = cell ? cell.parentElement.firstElementChild
          : mark.closest('.blk, li, p, h1, h2, h3, h4, h5, h6, pre, blockquote, dd, dt') || mark;
        block.classList.add('outlined');
      }
    }
  }

  // A click on a change picks it, and so does one elsewhere in a block it changes; one on a block shown
  // unchanged picks that. A link in the doc to a place in it scrolls there; one to the web opens apart from
  // the page; any other (a file beside it, say) goes nowhere, as the frame shows no other doc.
  follow(event) {
    const item = this.items().find(candidate => candidate.contains(event.target));
    const mark = event.target.closest('[data-g]') || item?.querySelector('[data-g]');
    if (mark) {
      this.pick(this.changes.findIndex(change => change.marks.includes(mark)));
    } else if (item && item !== this.block) {
      this.pickBlock(item, true);
    }
    const link = event.target.closest('a[href]');
    if (!link) {
      return;
    }
    event.preventDefault();
    const href = link.getAttribute('href');
    if (href.startsWith('#')) {
      this.frame.contentDocument.getElementById(decodeURIComponent(href.slice(1)))?.scrollIntoView();
    } else if (/^https?:/i.test(href)) {
      window.open(href, '_blank', 'noopener');
    }
  }
}

// Renders a ReSpec spec's sides the server has no render of yet (its pending, each {id, src}, src from the
// review's API, api): each in a frame of its own on localhost, another origin than the page's
// 127.0.0.1, so the spec's own scripts reach neither this page nor the review. The script the server
// puts after the spec posts the render up, which comes in cleaned of anything that runs. Resolves to the
// renders, [{id, html}]; rejects with why not.
export function renderedSpecs(pending, api) {
  return Promise.all(pending.map(({ id, src }) => new Promise((resolve, reject) => {
    const frame = document.createElement('iframe');
    const done = (error, html) => {
      clearTimeout(late);
      removeEventListener('message', heard);
      frame.remove();
      return error ? reject(new Error(error)) : resolve({ id, html: inert(html) });
    };
    const late = setTimeout(() => done('ReSpec took too long'), 120000);
    const heard = event => {
      if (event.source === frame.contentWindow) {
        done(typeof event.data?.html === 'string' ? null : event.data?.error || 'ReSpec gave no render', event.data?.html);
      }
    };
    addEventListener('message', heard);
    frame.setAttribute('sandbox', 'allow-scripts allow-same-origin');
    // Laid out, as ReSpec needs, but not seen.
    frame.style.cssText = 'position:fixed;right:0;bottom:0;width:800px;height:600px;border:0;opacity:0;pointer-events:none';
    const address = new URL(`${api}/${src}`, location.href);
    address.hostname = 'localhost';
    frame.src = address.href;
    document.body.append(frame);
  })));
}

// A render as the page takes it in, as docdiff's page does (prose/page/respec.js): with nothing in it that
// runs or loads.
function inert(markup) {
  const doc = new DOMParser().parseFromString(markup, 'text/html');
  doc.querySelectorAll('script,iframe,frame,object,embed,base,meta,link,style,form').forEach(node => node.remove());
  for (const node of doc.body.querySelectorAll('*')) {
    for (const attribute of [...node.attributes]) {
      if (/^on/i.test(attribute.name) || /^\s*javascript:/i.test(attribute.value)) {
        node.removeAttribute(attribute.name);
      }
    }
  }
  return doc.body.innerHTML;
}

// An element's words as the server reads them from its HTML (block_words() in review.py): letters,
// digits and _, in runs.
function words(element) {
  return (element.textContent.match(/[\p{L}\p{N}_]+/gu) || []).join(' ');
}
