// The Rendered view of a Markdown file, or of a file of a ReSpec spec, the whole spec: its two texts
// rendered and diffed block by block (the server's /rendered, base/rendered_diff.py; a spec rendered by
// renderedSpecs() first), in a frame that runs none of the doc's own scripts or handlers,
// its changes stepped through as the editor's are. What is done to a change is done to the lines of
// the source it comes from: what is current has a card round it (placeFrame()), its buttons a toolbar on the
// card's lower edge (the chip), or, while text is selected in the doc, at the selection, for what is selected. A change accepted reads as the doc does
// now, a bar in the margin where it is, till it is the current one.
import { DocStrip } from './strip.js';
import { outside } from './ui.js';

export class RenderedView {
  // frame: the sandboxed frame the doc is shown in. handlers: takeKey, the page's keys, which the
  // frame takes once clicked in; picked(), when another change, or a block shown unchanged, becomes
  // the current one; reviewOf(key), how a change's review is: {isAccepted, isOpen: shown with its diff
  // though accepted, isPlain: read plain though it is the current one, isStepped: one n and p stop at,
  // waiting: its words still to review, where it is accepted in part (settle())}.
  constructor(frame, handlers) {
    this.frame = frame;
    this.handlers = handlers;
    // The element of the frame's page that holds the doc, once the page is loaded.
    this.main = null;
    // Each change: its key and its marks (the elements of one data-g, as base/rendered_diff.py groups them), in the
    // doc's order.
    this.changes = [];
    this.current = -1;
    // The doc's blocks shown unchanged that have a thread, and the one of them current, if any: a
    // change and such a block are never current both.
    this.threadedBlocks = [];
    this.block = null;
    // The doc's blocks shown unchanged, each with its words (see reading()), once read.
    this.stillBlocks = null;
    // The current change's, or block's, buttons, in the doc under its block, or at the text selected.
    this.chip = null;
    // While a button of the pointer is down in the doc: a selection being drawn has no buttons at it yet.
    this.isPointerDown = false;
    // The card round what is current, over the doc.
    this.card = null;
    // The threads of what is current, in the doc under it (placeThreads()).
    this.threadsBox = null;
    // Beside the frame, the changes' and the comments' marks and the part on screen, as beside the code.
    this.strip = new DocStrip(frame);
    // The doc laid out anew (its width, a picture loaded, a fold opened) has the card where it is then.
    this.sizes = new ResizeObserver(() => this.placeFrame());
  }

  // Shows the server's diff, a page's HTML: at the first change, at the last one ('last'), or where it
  // was ('kept': the current change kept by its key; one edited since, by its place among the
  // changes; one gone from the end, none).
  async show(html, place) {
    const was = place === 'kept'
      ? { top: this.frame.contentWindow?.scrollY || 0, key: this.changes[this.current]?.key, index: this.current }
      : null;
    // The frame loads its page once, with the first doc: a later one takes that doc's place in it, which
    // stays in view till then. A frame loaded anew for each would stand blank between the two.
    if (this.main && this.frame.contentDocument?.contains(this.main)) {
      const next = this.main.cloneNode(false);
      next.innerHTML = html;
      // Its pictures are waited for, as a page loading waits: the blocks under one stand where they will.
      await Promise.all([...next.querySelectorAll('img')].map(image => image.decode().catch(() => {})));
      this.main.replaceWith(next);
      this.main = next;
      this.frame.contentWindow.scrollTo(0, 0);
    } else {
      await this.load(html);
    }
    this.handlers.drawn?.(this.main);
    const doc = this.frame.contentDocument;
    const groups = new Map();
    for (const mark of doc.querySelectorAll('[data-g]')) {
      groups.set(mark.dataset.g, [...(groups.get(mark.dataset.g) || []), mark]);
    }
    this.changes = [...groups.values()].map(marks => ({ key: marks[0].dataset.k, marks }));
    this.current = -1;
    this.threadedBlocks = [];
    this.block = null;
    this.stillBlocks = null;
    // Its threads are marked anew in it, and those shown in it went with the doc before.
    this.threadsDrawn = '';
    this.threadsBox = null;
    // Buttons at a selection, and the card, stand outside the doc, which went with the one shown before.
    this.chip?.remove();
    this.chip = null;
    this.card?.remove();
    this.card = null;
    this.sizes.disconnect();
    this.sizes.observe(this.main);
    if (was) {
      this.frame.contentWindow.scrollTo(0, was.top);
      const kept = this.changes.findIndex(change => change.key === was.key);
      this.pick(kept >= 0 ? kept : was.index < this.changes.length ? was.index : -1);
    } else {
      // At the first change n stops at, or the last: one accepted is passed while others wait.
      const stepped = this.changes.map((change, index) => index).filter(index => this.isStepped(index));
      this.goTo((place === 'last' ? stepped.at(-1) : stepped[0]) ?? -1);
    }
  }

  // Loads the frame's page, a doc's HTML in it, and has the page hear the doc's keys, clicks and
  // selection.
  async load(html) {
    // Its links resolve against the page's address, as page.html's do.
    await new Promise(resolve => {
      this.frame.addEventListener('load', resolve, { once: true });
      this.frame.srcdoc = '<!doctype html><html><head><meta charset="utf-8">'
        + '<link rel="stylesheet" href="../../page/tokens.css"><link rel="stylesheet" href="../../page/thread.css"><link rel="stylesheet" href="../../page/rendered.css"><link rel="stylesheet" href="../../page/actions.css">'
        + `</head><body><main>${html}</main></body></html>`;
    });
    const doc = this.frame.contentDocument;
    this.main = doc.querySelector('main');
    // Esc lets go of the text selected, and with it the buttons at it; the page has the key too.
    doc.addEventListener('keydown', event => {
      if (event.key === 'Escape' && this.selection()) {
        this.frame.contentWindow.getSelection().removeAllRanges();
      }
    }, true);
    doc.addEventListener('keydown', this.handlers.takeKey, true);
    doc.addEventListener('click', event => this.follow(event));
    // What the buttons take follows the text selected: said once the selection rests. A block shown
    // unchanged that was current for the text selected in it is so no more once nothing is. One drawn by
    // keys is picked where it ends, as one drawn by the pointer is when the pointer lets go.
    doc.addEventListener('selectionchange', () => {
      clearTimeout(this.selectionTimer);
      this.selectionTimer = setTimeout(() => {
        // A field of a thread in the doc has the keys: what is written there is no selection of the doc's.
        if (this.threadsBox?.contains(doc.activeElement)) {
          return;
        }
        // A block with a thread or a comment's box shown under it stays current, whatever is selected.
        if (this.block && !this.selection() && !this.threadedBlocks.includes(this.block) && !this.threadsBox) {
          this.pick(-1);
          return;
        }
        if (!this.isPointerDown && this.selectionEnd()) {
          this.pickAt(this.selectionEnd());
        }
        this.handlers.selected?.();
        this.placeFloating();
      }, 200);
    });
    this.frame.contentWindow.addEventListener('resize', () => this.placeFrame());
    this.frame.contentWindow.addEventListener('scroll', () => this.strip.draw());
    doc.addEventListener('mousedown', event => {
      if (!this.chip?.contains(event.target)) {
        this.isPointerDown = true;
      }
    });
    // A selection drawn from one block into another ends in no click on either: picked where it ends, and
    // its buttons come to it.
    doc.addEventListener('mouseup', event => {
      this.isPointerDown = false;
      if (!this.chip?.contains(event.target) && this.selectionEnd()) {
        this.pickAt(this.selectionEnd());
      }
      this.placeFloating();
    });
  }

  isStepped(index) {
    return Boolean(this.changes[index]) && this.handlers.reviewOf(this.changes[index].key).isStepped;
  }

  // Steps to the next or previous change n and p stop at (reviewOf()): from the current one, or with
  // none from the top of the view. Says whether there was one that way.
  go(direction) {
    const turn = direction === 'next' ? 1 : -1;
    let index;
    if (this.current >= 0) {
      index = this.current + turn;
    } else if (direction === 'next') {
      index = this.changes.findIndex(change => change.marks.at(-1).getBoundingClientRect().bottom > 0);
    } else {
      index = this.changes.findLastIndex(change => change.marks[0].getBoundingClientRect().top < 0);
    }
    while (this.changes[index] && !this.isStepped(index)) {
      index += turn;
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
    this.reveal(change?.marks[0]);
    this.pick(change ? index : -1);
  }

  // Brings an element of the doc into view, unless it is in view already.
  reveal(element) {
    const box = element?.getBoundingClientRect();
    if (box && (box.top < 0 || box.bottom > this.frame.contentWindow.innerHeight)) {
      element.scrollIntoView({ block: 'center' });
    }
  }

  pick(index) {
    this.changes[this.current]?.marks.forEach(mark => mark.classList.remove('current'));
    this.block?.classList.remove('current');
    this.block = null;
    this.current = index;
    this.changes[index]?.marks.forEach(mark => mark.classList.add('current'));
    this.settle();
    this.handlers.picked();
  }

  // Draws each change as its review has it: one accepted reads as the doc does now (settled: what it
  // removed out of sight, what it added unmarked), its block barred in the margin, unless it is the
  // current one or shown open; one that removed blocks alone is a tick there.
  // One accepted in part (reviewOf()'s waiting: its runs of words still to review, each {from, to, isRemoved}) has
  // those words alone in its colours, by the browser's own highlights; without them it is marked whole.
  settle() {
    const doc = this.frame.contentDocument;
    const win = this.frame.contentWindow;
    const highlights = win?.CSS?.highlights;
    const ranges = { waitingAdded: [], waitingRemoved: [] };
    doc?.querySelectorAll('.reviewed').forEach(block => block.classList.remove('reviewed'));
    for (const [index, change] of this.changes.entries()) {
      const { isAccepted, isOpen, isPlain, waiting } = this.handlers.reviewOf(change.key);
      const isPart = Boolean(highlights && waiting && !isAccepted);
      for (const mark of change.marks) {
        mark.classList.toggle('accepted', isAccepted);
        mark.classList.toggle('settled', isAccepted && !isOpen && (index !== this.current || isPlain));
        mark.classList.toggle('part', isPart);
        if (isAccepted) {
          blockOf(mark).classList.add('reviewed');
        }
      }
      for (const { from, to, isRemoved } of isPart ? waiting : []) {
        const range = doc.createRange();
        range.setStart(...from);
        range.setEnd(...to);
        ranges[isRemoved ? 'waitingRemoved' : 'waitingAdded'].push(range);
      }
    }
    for (const [name, found] of highlights ? Object.entries(ranges) : []) {
      if (found.length) {
        highlights.set(name, new win.Highlight(...found));
      } else {
        highlights.delete(name);
      }
    }
  }

  // Stands the current change's buttons, or the current block's, in the doc under the block it is in, or
  // with text selected at the selection (placeFloating()), never both: fill(chip) puts them there and says
  // whether there are any. The block stays where it was on the screen, whatever the buttons taken away
  // above it gave back.
  placeChip(fill) {
    const doc = this.frame.contentDocument;
    const anchor = this.anchor();
    const top = anchor?.getBoundingClientRect().top;
    this.chip?.remove();
    this.chip = null;
    if (!doc || !anchor) {
      this.threadsBox?.remove();
      this.threadsBox = null;
      this.placeFrame();
      return;
    }
    const chip = doc.createElement('div');
    chip.className = 'chip';
    // A press on its buttons keeps the text selected, which they act on.
    chip.addEventListener('mousedown', event => event.preventDefault());
    if (fill(chip)) {
      this.chip = chip;
      if (this.selection()) {
        chip.classList.add('floating');
        doc.body.append(chip);
        this.placeFloating();
      } else {
        anchor.after(chip);
      }
    }
    this.seatThreads(anchor);
    this.frame.contentWindow.scrollBy(0, anchor.getBoundingClientRect().top - top);
    this.placeFrame();
  }

  // The block the buttons and the threads of what is current stand under: the last one of the current
  // change, or the current block; none with nothing current.
  anchor() {
    const marks = this.changes[this.current]?.marks;
    return marks ? this.items().find(item => item.contains(marks.at(-1))) || marks.at(-1) : this.block;
  }

  // Stands the threads of what is current (nodes, the page's boxes) in the doc, under its block and its
  // buttons, as a thread in the source stands under its lines. Says whether there is such a place: with
  // nothing current there is none, and the page shows them under the doc.
  placeThreads(nodes) {
    const anchor = this.anchor();
    this.threadsBox?.remove();
    this.threadsBox = null;
    if (!anchor) {
      return false;
    }
    if (nodes.length) {
      this.threadsBox = this.frame.contentDocument.createElement('div');
      this.threadsBox.className = 'threads';
      this.threadsBox.append(...nodes);
      this.seatThreads(anchor);
    }
    this.markStrip();
    return true;
  }

  // The threads' place: after the buttons, where they stand under the block, else after the block; in a
  // change of several blocks, after the one the thread stepped to is on (threadsAt), which may be far above
  // its last. A field moved loses the keys: it stays where it stands already, and one moved has them back,
  // its caret kept.
  seatThreads(anchor) {
    const at = this.threadsAt?.isConnected && !this.threadsAt.contains(anchor) ? this.threadsAt : null;
    const over = at || (this.chip?.isConnected && !this.chip.classList.contains('floating') ? this.chip : anchor);
    if (!this.threadsBox || over.nextSibling === this.threadsBox) {
      return;
    }
    const typed = this.threadsBox.contains(this.frame.contentDocument.activeElement) && this.frame.contentDocument.activeElement;
    const caret = typed && [typed.selectionStart, typed.selectionEnd];
    over.after(this.threadsBox);
    if (typed) {
      typed.focus({ preventScroll: true });
      typed.setSelectionRange?.(...caret);
    }
  }

  // Draws the card round what is current: all the blocks the current change is in, as one, or the current
  // block; as wide as the doc's column, whatever the blocks' own widths, and down to the middle of the
  // toolbar that stands under them, which so sits on its edge. It stands clear of the text over and under
  // it: closer to its own where a neighbour is close, a list's item above, say. None with nothing current.
  // What moves the card moves the marks in the strip too.
  placeFrame() {
    this.markStrip();
    const doc = this.frame.contentDocument;
    const win = this.frame.contentWindow;
    const marks = this.changes[this.current]?.marks;
    const items = this.items();
    const blocks = marks ? [...new Set(marks.map(mark => items.find(item => item.contains(mark)) || mark))] : this.block ? [this.block] : [];
    const rects = blocks.map(block => block.getBoundingClientRect()).filter(rect => rect.width || rect.height);
    if (!doc?.body || !this.main?.isConnected || !rects.length) {
      this.card?.remove();
      this.card = null;
      return;
    }
    if (!this.card?.isConnected) {
      this.card = doc.createElement('div');
      this.card.className = 'card';
      doc.body.append(this.card);
    }
    const column = this.main.getBoundingClientRect();
    const padding = win.getComputedStyle(this.main);
    const left = Math.max(4, column.left + parseFloat(padding.paddingLeft) - 18);
    const right = Math.min(doc.documentElement.clientWidth - 4, column.right - parseFloat(padding.paddingRight) + 18);
    const [first, last] = [Math.min(...rects.map(rect => rect.top)), Math.max(...rects.map(rect => rect.bottom))];
    // The room to the nearest of the doc's other blocks over and under it.
    const others = items.filter(item => !blocks.includes(item)).map(item => item.getBoundingClientRect()).filter(rect => rect.height);
    const over = Math.min(...others.filter(rect => rect.bottom <= first + 1).map(rect => first - rect.bottom), 100);
    const below = Math.min(...others.filter(rect => rect.top >= last - 1).map(rect => rect.top - last), 100);
    const top = first - Math.max(3, Math.min(10, 3 + over));
    const isUnder = this.chip && !this.chip.classList.contains('floating');
    // Through the middle of the toolbar's first row, where it has wrapped to more.
    const under = isUnder ? parseFloat(win.getComputedStyle(this.chip).marginTop) + Math.min(this.chip.offsetHeight, 30) / 2 : Math.max(3, Math.min(10, 3 + below));
    const bottom = last + under;
    Object.assign(this.card.style, {
      left: `${left + win.scrollX}px`,
      top: `${top + win.scrollY}px`,
      width: `${right - left}px`,
      height: `${bottom - top}px`,
    });
  }

  // Tells the strip where the changes and the comments stand in the doc, once all that is being drawn in it stands:
  // anew whenever something in it moves, as the buttons do from one change to another with the doc as tall as before.
  // What of a change is out of sight, as what an accepted one removed is, stands where the rest of the change does, or
  // with none of it shown where the nearest around it that is.
  markStrip() {
    cancelAnimationFrame(this.stripTimer);
    this.stripTimer = requestAnimationFrame(() => {
      const win = this.frame.contentWindow;
      // While the source shows, nothing of the doc has a place: it has one again as the doc is shown (its sizes).
      if (!this.main || !this.frame.contentDocument?.contains(this.main) || !isShown(this.main)) {
        return;
      }
      const standing = elements => {
        const rects = elements.filter(isShown).map(element => element.getBoundingClientRect());
        return rects.length ? { top: Math.min(...rects.map(({ top }) => top)) + win.scrollY, bottom: Math.max(...rects.map(({ bottom }) => bottom)) + win.scrollY } : null;
      };
      const around = element => {
        let shown = element;
        while (!isShown(shown) && shown !== this.main) {
          shown = shown.parentElement;
        }
        return standing([shown]);
      };
      const changes = this.changes.map(({ marks }) => {
        const [removedOnes, addedOnes] = ['del, .was', 'ins, .now'].map(kind => marks.flatMap(mark => [mark, ...mark.children]).filter(node => node.matches(kind)));
        const [removed, added] = [removedOnes, addedOnes].map(standing);
        const rest = removed || added || around(marks[0]);
        return {
          isAccepted: marks[0].matches('.accepted'),
          removed: removedOnes.length ? removed || rest : null,
          added: addedOnes.length ? added || rest : null,
          top: Math.min((removed || rest).top, (added || rest).top),
          bottom: Math.max((removed || rest).bottom, (added || rest).bottom),
        };
      });
      const comments = [...this.main.querySelectorAll('.talk')].map(icon => ({ ...around(icon), level: icon.classList[1] }));
      // From the top down: of two in a table's row the later may stand higher.
      this.strip.show(changes.sort((one, other) => one.top - other.top), comments);
    });
  }

  // Stands the buttons for the text selected by the selection, at the end the reader let go of and clear of
  // the text selected: under its last line, or over its first where it was drawn upwards, else where the
  // view has room; within the view's width. Hidden while the selection is still being drawn, and while
  // nothing is selected.
  placeFloating() {
    const chip = this.chip;
    if (!chip?.classList.contains('floating')) {
      return;
    }
    const selection = this.selection();
    const win = this.frame.contentWindow;
    if (!selection || this.isPointerDown) {
      chip.style.visibility = 'hidden';
      return;
    }
    const range = selection.getRangeAt(0);
    const rects = [...range.getClientRects()].filter(rect => rect.width || rect.height);
    const isBackward = selection.focusNode === range.startContainer && selection.focusOffset === range.startOffset;
    const whole = range.getBoundingClientRect();
    const at = (isBackward ? rects[0] : rects.at(-1)) || whole;
    const [width, height] = [chip.offsetWidth, chip.offsetHeight];
    const left = Math.max(8, Math.min((isBackward ? at.left : at.right) - width / 2, win.innerWidth - width - 8));
    const [below, above] = [whole.bottom + 6, whole.top - height - 6];
    const fitsBelow = below + height <= win.innerHeight;
    const top = isBackward ? (above >= 0 || !fitsBelow ? above : below) : (fitsBelow || above < 0 ? below : above);
    chip.style.left = `${left + win.scrollX}px`;
    chip.style.top = `${top + win.scrollY}px`;
    chip.style.visibility = '';
  }

  // Makes a block shown unchanged the current one, for its threads and for the text selected in it, and
  // brings it into view unless it is in view already; one clicked (isClicked) is where the reader looks,
  // and stays.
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
    return [...main?.children || []].flatMap(child => (/^(UL|OL|DL)$/.test(child.tagName) ? [...child.children] : [child]))
      .filter(item => item !== this.chip && item !== this.threadsBox);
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

  // The blocks of the text the doc shows, in that text's order, as the server lists them with their lines:
  // those shown unchanged, a block changed in its words, and each block a change added or rewrote, in its
  // box (.now). Blocks removed are the other text's.
  shownBlocks() {
    const split = block => (/^(UL|OL|DL)$/.test(block.tagName) ? [...block.children] : [block]);
    return this.items().flatMap(item => {
      if (!item.matches('.blk')) {
        return [item];
      }
      const now = item.querySelector(':scope > .now');
      // A list's item added or rewritten is its box itself.
      return !now ? [] : item.tagName === 'DIV' ? [...now.children].flatMap(split) : [item];
    }).filter(block => block !== this.chip && block !== this.threadsBox);
  }

  // What is selected in the doc, where it has words or a picture: blank space alone, which a double click
  // beside the text selects and nothing shows, is none.
  selection() {
    const selection = this.frame.contentWindow?.getSelection();
    // Text selected in a thread shown in the doc is the thread's, to copy: none of the doc's.
    const isSome = selection && !selection.isCollapsed && !this.threadsBox?.contains(selection.anchorNode)
      && (selection.toString().trim() || selection.getRangeAt(0).cloneContents().querySelector('img, svg'));
    return isSome ? selection : null;
  }

  // Which of those blocks the text selected is in, by their places among them; none with nothing selected.
  selectedBlocks() {
    const selection = this.selection();
    return selection ? this.shownBlocks().flatMap((block, at) => (selection.containsNode(block, true) ? [at] : [])) : [];
  }

  // The text selected in the doc as one of its two texts reads, the new one or the one before (isOld), its blocks
  // run together; '' where the selection has none of that text. In the diff the browser's own (toString()) has the
  // words a change removed run into those it added.
  selectedText(isOld = false) {
    return this.selectedItems().map(item => {
      const { text, places, isSelected } = this.textPlaces(item, isOld);
      return [...places.keys()].filter(at => isSelected(places[at])).map(at => text[at]).join('');
    }).join(' ').replace(/\s+/g, ' ').trim();
  }

  // The text an element of the doc shows of one of its two, the new one or the one before (isOld): {text, places,
  // isSelected}, where each of its characters stands ([a text node, a place in it]), and whether one there is
  // selected.
  textPlaces(element, isOld) {
    const range = this.selection()?.getRangeAt(0);
    const others = `${isOld ? 'ins, .now, summary' : 'del, .was'}, .talk, .chip, .threads`;
    const walker = element.ownerDocument.createTreeWalker(element, 5, node => (node.nodeType === 3 ? 1 : node.matches(others) ? 2 : 3));
    const places = [];
    let text = '';
    let box = null;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const around = node.parentElement.closest('p, li, td, th, dt, dd, pre, div, h1, h2, h3, h4, h5, h6');
      // Two cells, or two items, are two words though no space is between them.
      if (box && around !== box) {
        text += ' ';
        places.push([node, 0]);
      }
      box = around;
      for (let at = 0; at < node.data.length; at++) {
        places.push([node, at]);
      }
      text += node.data;
    }
    const isSelected = ([node, at]) => Boolean(range?.intersectsNode(node))
      && (node !== range.startContainer || at >= range.startOffset) && (node !== range.endContainer || at < range.endOffset);
    return { text, places, isSelected };
  }

  // The words an element of the doc shows of one of its two texts (textPlaces()), in order: each its text, whether
  // any of it is selected, whether it is marked as removed, and where it stands (from, to: a text node and a place
  // in it).
  textWords(element, isOld = false) {
    const { text, places, isSelected } = this.textPlaces(element, isOld);
    return [...text.matchAll(/[\p{L}\p{N}_]+/gu)].map(({ 0: word, index }) => {
      const [node, at] = places[index + word.length - 1];
      return {
        text: word,
        isSelected: places.slice(index, index + word.length).some(isSelected),
        isRemoved: Boolean(node.parentElement.closest('del, .was')),
        from: places[index],
        to: [node, at + 1],
      };
    });
  }

  // The doc's blocks the text selected in it is in, in order; none with nothing selected.
  selectedItems() {
    const selection = this.selection();
    return selection ? this.items().filter(item => selection.containsNode(item, true)) : [];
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

  // Marks the doc's threads (marks, each {id, elements, shown, isGone, isCurrent, turn}): the commented words
  // underlined, a comment's icon after them. The words are those selected when the comment was made
  // (shown), where one of its elements still reads them. A thread with none, an older one or one whose
  // words were since rewritten, has its icon alone, after its elements' text, which no line is drawn under:
  // a paragraph underlined whole is hard to read. The thread stepped to is washed, its words or all of its
  // elements' text. One whose words were deleted, or rewritten so that nothing tells where they are (isGone), has
  // its icon alone too, after the text they stood under or that has their number now, which is never washed:
  // nothing was said of it. A click on either is a click in the block, which
  // shows the thread. A poll that found nothing new leaves them alone.
  markThreads(marks) {
    const doc = this.frame.contentDocument;
    const win = this.frame.contentWindow;
    const drawing = JSON.stringify(marks.map(mark => [mark.id, mark.shown, mark.isGone, mark.isCurrent, mark.turn, mark.elements.length]));
    if (!doc?.body || drawing === this.threadsDrawn) {
      return;
    }
    this.threadsDrawn = drawing;
    for (const icon of doc.querySelectorAll('.talk')) {
      const parent = icon.parentNode;
      icon.remove();
      parent.normalize();
    }
    // Without the browser's own highlights the blocks keep their dashes.
    const highlights = win.CSS?.highlights;
    doc.documentElement.classList.toggle('plainThreads', !highlights);
    const ranges = { needs: [], waits: [], done: [], commentedCurrent: [], commentedWhole: [] };
    for (const mark of marks) {
      const found = mark.shown && !mark.isGone ? wordsRange(mark.elements, mark.shown, mark.isOld) : null;
      const spans = found ? [found] : mark.elements.map(element => {
        const range = doc.createRange();
        range.selectNodeContents(element);
        return range;
      });
      if (found) {
        ranges[mark.turn.level].push(found);
        if (mark.isCurrent) {
          ranges.commentedCurrent.push(found);
        }
      } else if (mark.isCurrent && !mark.isGone) {
        ranges.commentedWhole.push(...spans);
      }
      const icon = doc.createElement('span');
      icon.className = `talk ${mark.turn.level}`;
      icon.title = `A comment · ${mark.turn.label}: a click shows it under the doc, another puts it away`;
      icon.dataset.thread = mark.id;
      // After the words; after the last of the text, where they are a whole block's.
      const end = spans.at(-1).cloneRange();
      const last = found ? null : lastText(mark.elements.at(-1));
      if (last) {
        end.setEndAfter(last);
      }
      end.collapse(false);
      end.insertNode(icon);
    }
    this.markStrip();
    for (const [name, found] of highlights ? Object.entries(ranges) : []) {
      if (found.length) {
        highlights.set(name, new win.Highlight(...found));
      } else {
        highlights.delete(name);
      }
    }
  }

  // Marks, in the margin, the doc's blocks that the changes at indices are in: an overview block's.
  markOutlined(indices) {
    this.frame.contentDocument?.querySelectorAll('.outlined').forEach(node => node.classList.remove('outlined'));
    for (const index of indices) {
      for (const mark of this.changes[index]?.marks || []) {
        blockOf(mark).classList.add('outlined');
      }
    }
  }

  // The element the text selected in the doc ends in, where the reader let go; none with nothing selected.
  selectionEnd() {
    const node = this.selection()?.focusNode;
    return node && (node.nodeType === 1 ? node : node.parentElement);
  }

  // Makes current what is at an element of the doc: the change it is in, or else the first one of its
  // block; with none there, the block, shown unchanged, where text is selected or it has a thread. A
  // block that is neither is text to read: nothing becomes current there, and what was is so no more, its
  // buttons gone and an accepted change settled again; a change stays while text is selected, or while a
  // comment is being written under it.
  pickAt(element) {
    const item = this.items().find(candidate => candidate.contains(element));
    const mark = element.closest('[data-g]') || item?.querySelector('[data-g]');
    if (mark) {
      const index = this.changes.findIndex(change => change.marks.includes(mark));
      if (index !== this.current) {
        this.pick(index);
      }
    } else if (item && (this.selectionEnd() || this.threadedBlocks.includes(item))) {
      if (item !== this.block) {
        this.pickBlock(item, true);
      }
    } else if (this.block || (this.current >= 0 && !this.selectionEnd() && !this.threadsBox?.querySelector('textarea, input'))) {
      this.pick(-1);
    }
  }

  // Brings the place of the doc an id names into view and edges it for a moment: a heading, a definition, or the
  // block that had the id before a change took it (data-old-ids, base/rendered_diff.py). Of several (a block in its
  // old text and in its new) the one shown; one out of sight has what hides it opened, a fold or the accepted
  // change it was removed by. No id, or a "top" nothing is named, is the doc's top. Says whether there is such a place.
  goToNamed(id) {
    const name = CSS.escape(id);
    const places = id ? [...this.main.querySelectorAll(`[id="${name}"], a[name="${name}"]`), ...this.main.querySelectorAll(`[data-old-ids~="${name}"]`)] : [];
    const place = places.find(isShown) || places[0];
    if (!place) {
      const isTop = !id || id === 'top';
      if (isTop) {
        this.frame.contentWindow.scrollTo(0, 0);
      }
      return isTop;
    }
    for (let fold = place.closest('details:not([open])'); fold; fold = fold.parentElement.closest('details:not([open])')) {
      fold.open = true;
    }
    if (!isShown(place)) {
      this.pick(this.changes.findIndex(change => change.marks.some(mark => mark.contains(place))));
    }
    place.scrollIntoView();
    const landed = place.textContent.trim() ? place : blockOf(place);
    landed.classList.remove('landed');
    // Laid out without it, so that the same place followed to again is edged again.
    landed.getBoundingClientRect();
    landed.classList.add('landed');
    return true;
  }

  // A click on a change picks it, and so does one elsewhere in a block it changes; one on a block shown
  // unchanged picks it for its thread, if it has one; with text selected, what the selection ends in is
  // picked. A link in the doc to a place in it scrolls there (goToNamed()), which the page hears of
  // (handlers.jumped(from, to), how far down the doc was and is), as it does of one to a place the doc has not
  // (handlers.missed(id)); one to the web opens apart from the page; any other (a file beside it, say) is the
  // page's to follow (handlers.linked(href)).
  follow(event) {
    if (this.chip?.contains(event.target)) {
      return;
    }
    // A click in a thread shown in the doc is the thread's: it picks nothing, its links open as the doc's.
    // So is one on what the click's own action took out of the doc before the click got here: a thread's
    // ‹ or › steps to the next thread and draws the threads anew, in a box of their own, the one clicked
    // gone with the old box; made to pick, it would find nothing there and put away what the step made current.
    if (event.target.isConnected && !this.threadsBox?.contains(event.target)) {
      // A comment's icon: its block is picked, then its thread is the one to show (handlers.talked(id)),
      // which draws the icons anew: the one clicked is gone from the doc by then.
      const talked = event.target.closest?.('.talk')?.dataset.thread;
      this.pickAt(this.selectionEnd() || event.target);
      if (talked) {
        this.handlers.talked?.(talked);
      }
    }
    const link = event.target.closest('a[href]');
    if (!link) {
      return;
    }
    event.preventDefault();
    // As the doc gives it: its address is one of the page's by now, where it leads into the review (handlers.drawn()).
    const href = link.dataset.docHref ?? link.getAttribute('href');
    if (href.startsWith('#')) {
      const id = decodeURIComponent(href.slice(1));
      const from = this.frame.contentWindow.scrollY;
      if (this.goToNamed(id)) {
        this.handlers.jumped?.(from, this.frame.contentWindow.scrollY);
      } else {
        this.handlers.missed?.(id);
      }
    } else if (/^https?:/i.test(href)) {
      outside.open(href);
    } else {
      this.handlers.linked?.(href);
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

// A render as the page takes it in: with nothing in it that runs or loads.
const inert = markup => inertBody(markup).innerHTML;

// The same as the element it is in, for a part of a doc the page builds itself, out of the doc's frame, which
// would run nothing of it either.
export function inertBody(markup) {
  const doc = new DOMParser().parseFromString(markup, 'text/html');
  doc.querySelectorAll('script,iframe,frame,object,embed,base,meta,link,style,form').forEach(node => node.remove());
  for (const node of doc.body.querySelectorAll('*')) {
    for (const attribute of [...node.attributes]) {
      if (/^on/i.test(attribute.name) || /^\s*javascript:/i.test(attribute.value)) {
        node.removeAttribute(attribute.name);
      }
    }
  }
  return doc.body;
}

// Whether an element of the doc is there to be seen: not in a closed fold, nor in what an accepted change removed.
const isShown = element => element.checkVisibility();

// The block a mark of a change is in, which a bar in the margin stands beside: a table's row by its
// first cell, one bar to a row.
function blockOf(mark) {
  const cell = mark.closest('td, th');
  return cell ? cell.parentElement.firstElementChild
    : mark.closest('.blk, li, p, h1, h2, h3, h4, h5, h6, pre, blockquote, dd, dt') || mark;
}

// Where the doc reads these words, as text selected in it reads, from one of the elements on: the range of
// them there, into the blocks after it where they go on, space not counted, as between two blocks there may
// be none; none where they start in no element. The words are one text's, the new one's or the one's before
// (isOld), so those of the other that a diff has among them are passed over.
function wordsRange(elements, shown, isOld) {
  const needle = shown.replace(/\s+/g, '');
  for (const element of needle ? elements : []) {
    const doc = element.ownerDocument;
    const walker = doc.createTreeWalker(doc.querySelector('main') || element, 4,
      node => (node.parentElement.closest(`.chip, .threads, summary, ${isOld ? 'ins, .now' : 'del, .was'}`) ? 2 : 1));
    walker.currentNode = element;
    const places = [];
    let text = '';
    // How much of the text is the element's own: where the words are to start.
    let own = 0;
    for (let node = walker.nextNode(); node && (element.contains(node) || text.length < own + needle.length); node = walker.nextNode()) {
      for (let at = 0; at < node.data.length; at++) {
        if (!/\s/.test(node.data[at])) {
          text += node.data[at];
          places.push([node, at]);
        }
      }
      own = element.contains(node) ? text.length : own;
    }
    const from = text.indexOf(needle);
    if (from >= 0 && from < own) {
      const range = doc.createRange();
      const [node, at] = places[from + needle.length - 1];
      range.setStart(...places[from]);
      range.setEnd(node, at + 1);
      return range;
    }
  }
  return null;
}

// The last of an element's text that is not blank; none in an element with no words.
function lastText(element) {
  const walker = element.ownerDocument.createTreeWalker(element, 4);
  let last = null;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    last = node.data.trim() ? node : last;
  }
  return last;
}

// An element's words as the server reads them from its HTML (block_words() in review.py): letters,
// digits and _, in runs.
function words(element) {
  return (element.textContent.match(/[\p{L}\p{N}_]+/gu) || []).join(' ');
}
