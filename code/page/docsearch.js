// Find (Cmd+F) in a doc shown rendered: a box of the page's own over the doc, as neither the browser's nor
// the desktop app's Find does here. The app's searches its chat unless its Browser pane has the keys, and
// either reads the text as it is drawn, where a phrase of the doc as it is now is broken by the struck-out
// words standing in it. This one searches the doc's two texts: as it reads now, whatever is struck out in
// between, and as it read before, for what is struck out. Its matches are marked by the CSS Custom Highlight
// API, on ranges of the doc's text, so the doc's DOM, which its threads, changes and selections stand in,
// stays as it was; a browser without that counts them and goes to them all the same. The source has the
// editor's own Find (search.js).

// Characters a query finds typed another way: a curled quote by a straight one, a hyphen no line breaks at
// by any.
const plainCharacters = new Map([['‘', '\''], ['’', '\''], ['“', '"'], ['”', '"'], ['‑', '-']]);
// Those no reader sees, and no query need have: a soft hyphen, a zero-width space, a word joiner, a BOM.
const unseenCharacters = '\u00ad\u200b\u2060\ufeff';

// A character as the search compares it, blind to case; one whose small letter is two characters stays as it
// is, for each to keep its place.
function folded(character) {
  const small = character.toLowerCase();
  return plainCharacters.get(character) ?? (small.length === character.length ? small : character);
}

// One text of the doc as the search reads it: the text of those of its pieces that are in it, folded, each run
// of blanks one blank, wherever its lines wrap or its tags fall, and a blank where a block ends (a piece's
// isBroken: a block's edge stands before it). owners and offsets say where each character stands: the piece,
// by its place among them, -1 for a blank that is a block's edge alone, and the place in it.
function textOf(pieces, isIn = () => true) {
  const characters = [];
  const owners = [];
  const offsets = [];
  let isAfterBlank = false;
  let isBroken = false;
  const add = (character, owner, offset) => {
    const isBlank = character === ' ';
    if (!isBlank || !isAfterBlank) {
      characters.push(character);
      owners.push(owner);
      offsets.push(offset);
    }
    isAfterBlank = isBlank;
  };
  pieces.forEach((piece, owner) => {
    // The edge before a piece not in this text stands before the next one that is.
    isBroken ||= Boolean(piece.isBroken);
    if (!isIn(piece)) {
      return;
    }
    if (isBroken) {
      add(' ', -1, 0);
      isBroken = false;
    }
    for (let offset = 0; offset < piece.text.length; offset++) {
      const character = piece.text[offset];
      if (!unseenCharacters.includes(character)) {
        add(/\s/.test(character) ? ' ' : folded(character), owner, offset);
      }
    }
  });
  return { text: characters.join(''), owners, offsets };
}

// A doc read for the search, from its pieces in order, each {text, isBroken, isRemoved, isAdded}: its text as
// it reads now, and, where it shows words struck out, as it read before.
export function readDoc(pieces) {
  return {
    pieces,
    now: textOf(pieces, piece => !piece.isRemoved),
    before: pieces.some(piece => piece.isRemoved) ? textOf(pieces, piece => !piece.isAdded) : null,
  };
}

// Where a doc (readDoc()) has the query, in the doc's order: each match its parts, {piece, from, to}, a run of
// characters of one piece each, what stands between them (the struck-out words a phrase goes over) left out.
// The text before counts where struck-out words are in the match: the rest of it is in the text now, or in
// neither as the doc shows it.
export function foundMatches({ pieces, now, before }, query) {
  const words = textOf([{ text: query }]).text.trim();
  if (!words) {
    return [];
  }
  const removed = before ? matchesIn(before, words).filter(match => match.some(part => pieces[part.piece].isRemoved)) : [];
  return [...matchesIn(now, words), ...removed].sort(([one], [other]) => one.piece - other.piece || one.from - other.from);
}

function matchesIn({ text, owners, offsets }, words) {
  const matches = [];
  for (let start = text.indexOf(words); start >= 0; start = text.indexOf(words, start + words.length)) {
    const parts = [];
    for (let at = start; at < start + words.length; at++) {
      if (parts.at(-1)?.piece === owners[at]) {
        parts.at(-1).to = offsets[at] + 1;
      } else if (owners[at] >= 0) {
        parts.push({ piece: owners[at], from: offsets[at], to: offsets[at] + 1 });
      }
    }
    matches.push(parts);
  }
  return matches;
}

// What stands in the doc and is not its text: the page's own icons, buttons and threads, the line that says
// what a fold of removed blocks holds, and what a picture says to no reader's eye.
const notOfDoc = '.talk, .chip, .threads, .blk > .was > summary, script, style, svg title, svg desc';
// How near the view's edge a match may stand before the doc is scrolled to it.
const viewMargin = 12;

export class DocSearch {
  // view: the RenderedView the doc is shown in; box: the Find box, its field, count and buttons (page.html).
  constructor(view, box) {
    this.view = view;
    this.box = box;
    this.input = box.querySelector('input');
    this.count = box.querySelector('.count');
    // The doc read (readDoc(), each piece with its node), till the doc changes; its matches, and the place
    // among them of the current one, -1 with none.
    this.doc = null;
    this.matches = [];
    this.current = -1;
    // Where a search typed starts, as the reader goes on typing: how far down the doc was when the box
    // opened, or a range at the match stepped to since. And a range at the current match, which the browser
    // moves along as the doc changes around it.
    this.start = 0;
    this.place = null;
    this.watched = null;
    this.changes = new MutationObserver(() => this.later());
    this.input.addEventListener('input', () => this.search());
    this.wire('.previous', () => this.step(-1));
    this.wire('.next', () => this.step(1));
    this.wire('.close', () => this.close());
  }

  // A button of the box: pressed, it leaves the keys where they are, in the field most often, for Enter to go on.
  wire(which, act) {
    const made = this.box.querySelector(which);
    made.addEventListener('mousedown', event => event.preventDefault());
    made.addEventListener('click', act);
  }

  get isOpen() {
    return !this.box.hidden;
  }

  get window() {
    return this.view.frame.contentWindow;
  }

  // Opens the box, or takes the keys back to it: with the words selected in the doc in it, where the doc has
  // them, else with what it held, all of it selected, to type over. The search starts at that selection, else
  // at the top of the view.
  open() {
    if (!this.isOpen) {
      const focused = document.activeElement;
      // A field left for the box has the keys again after; from anywhere else they go to the doc.
      this.leftField = focused?.matches('input, textarea') ? focused : null;
      this.show(true);
    }
    this.doc = null;
    this.start = this.window?.scrollY || 0;
    const selection = this.view.selection();
    const words = selection?.toString() || '';
    if (words.trim() && !/\n/.test(words.trim()) && foundMatches(this.read(), words).length) {
      this.input.value = words.trim();
      this.start = selection.getRangeAt(0).cloneRange();
      this.start.collapse(true);
    }
    this.input.focus({ preventScroll: true });
    this.input.select();
    this.search();
  }

  close() {
    const hadKeys = this.box.contains(document.activeElement);
    this.show(false);
    this.matches = [];
    this.current = -1;
    this.place = null;
    this.mark();
    if (!hadKeys) {
      return;
    }
    if (this.leftField?.isConnected) {
      this.leftField.focus({ preventScroll: true });
    } else {
      this.window?.focus();
    }
  }

  // Shows the box, a row over the doc, or puts it away, the doc's text staying where it was on the screen.
  show(isShown) {
    const top = this.view.frame.getBoundingClientRect().top;
    this.box.hidden = !isShown;
    this.window?.scrollBy(0, this.view.frame.getBoundingClientRect().top - top);
  }

  // Takes a key of the page's or of the doc's frame, and says whether it was one of Find's: Cmd+F (Ctrl+F
  // where there is no Cmd) from anywhere; while the box is open, Enter and Shift+Enter in it, Cmd+G and
  // Shift+Cmd+G, F3 and Shift+F3, to the next and the previous match, and Esc, which closes it, but in
  // another field or a menu, whose own it is.
  takeKey(event) {
    if (event.isComposing || event.defaultPrevented) {
      return false;
    }
    const hasCommand = (/^Mac/.test(navigator.platform) ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey) && !event.altKey;
    // By the key's place where the keyboard's letters are not Latin.
    const isLetter = letter => event.key.toLowerCase() === letter || !/^[a-z]$/i.test(event.key) && event.code === `Key${letter.toUpperCase()}`;
    if (hasCommand && !event.shiftKey && isLetter('f')) {
      if (!event.repeat) {
        this.open();
      }
      return true;
    }
    if (!this.isOpen) {
      return false;
    }
    const isPlain = !event.metaKey && !event.ctrlKey && !event.altKey;
    if (hasCommand && isLetter('g') || isPlain && (event.key === 'F3' || event.key === 'Enter' && event.target === this.input)) {
      this.step(event.shiftKey ? -1 : 1);
      return true;
    }
    const field = event.target.closest?.('input, textarea, .menu');
    if (isPlain && event.key === 'Escape' && (!field || field === this.input)) {
      this.close();
      return true;
    }
    return false;
  }

  // Follows the doc the view shows now, so that its matches are those of the doc as it stands: drawn anew (an
  // accept, another of its modes, a change on disk), or changed where it is (a change shown again or settled,
  // a thread's icon put into its text, which splits it).
  watch() {
    const doc = this.view.frame.contentDocument;
    if (doc !== this.watched) {
      this.watched = doc;
      this.changes.disconnect();
      this.changes.observe(doc.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class', 'open', 'hidden'] });
    }
    this.later();
  }

  // Once, after what changes now has settled.
  later() {
    if (this.isOpen && !this.timer) {
      this.timer = setTimeout(() => {
        this.timer = 0;
        if (this.isOpen) {
          this.refresh();
        }
      }, 50);
    }
  }

  // Finds the matches anew in a doc that changed, and leaves the doc where the reader has it: the current match
  // stays the one it was, by its place in the text, or in a doc drawn anew by its place among as many matches;
  // with more or fewer there, the first in view is.
  refresh() {
    const { place, current, matches: { length } } = this;
    this.doc = null;
    this.matches = foundMatches(this.read(), this.input.value);
    const isSameDoc = Boolean(place) && Boolean(this.view.main?.contains(place.startContainer));
    if (!isSameDoc) {
      this.start = this.window?.scrollY || 0;
    }
    this.setCurrent(isSameDoc ? this.firstFrom(place) : current >= 0 && length === this.matches.length ? current : this.firstFrom(this.start));
  }

  // Finds what the box holds, as it is typed: the current match is the first from where the search started.
  search() {
    this.matches = foundMatches(this.read(), this.input.value);
    this.setCurrent(this.firstFrom(this.start));
    this.reveal();
  }

  // To the next match (direction 1) or the previous one (-1), round the ends.
  step(direction) {
    const count = this.matches.length;
    if (!count) {
      return;
    }
    this.setCurrent((this.current + direction + count) % count);
    this.start = this.place;
    this.reveal();
  }

  setCurrent(index) {
    this.current = index;
    const match = this.matches[index];
    this.place = match ? this.rangeOf(match) : null;
    this.place?.collapse(true);
    this.count.textContent = match ? `${index + 1} of ${this.matches.length}` : this.input.value.trim() ? 'No results' : '';
    this.box.classList.toggle('none', !match && Boolean(this.input.value.trim()));
    this.box.querySelectorAll('.previous, .next').forEach(made => (made.disabled = !match));
    this.mark();
  }

  // The place among the matches of the first from a place in the doc on: a range's, or how far down it is;
  // round to the first where none is, -1 with no match at all.
  firstFrom(place) {
    const { pieces } = this.read();
    const isFrom = typeof place === 'number' ? match => this.boxOf(match).bottom + this.window.scrollY > place
      : ([{ piece, from }]) => place.comparePoint(pieces[piece].node, from) >= 0;
    return this.matches.length ? Math.max(0, this.matches.findIndex(isFrom)) : -1;
  }

  // The doc's text, by its text nodes in order (readDoc()): each with whether a block's edge, or a line
  // break, stands before it, and whether it is struck out or marked as added. What is not drawn (an accepted
  // change's old words) is not there to find; what a closed fold holds is, and reveal() opens it.
  read() {
    if (this.doc) {
      return this.doc;
    }
    const pieces = [];
    let isBroken = false;
    const take = (parent, isRemoved, isAdded) => {
      for (const node of parent.childNodes) {
        if (node.nodeType === 3 && node.data) {
          pieces.push({ node, text: node.data, isBroken, isRemoved, isAdded });
          isBroken = false;
        }
        const display = node.nodeType === 1 && !node.matches(notOfDoc) ? this.window.getComputedStyle(node).display : 'none';
        if (display !== 'none') {
          const isBlock = node.tagName === 'BR' || !/^(inline|contents|ruby)/.test(display);
          isBroken ||= isBlock;
          take(node, isRemoved || node.matches('del.chg, .blk > .was'), isAdded || node.matches('ins.chg, .blk > .now'));
          isBroken ||= isBlock;
        }
      }
    };
    if (this.view.main) {
      take(this.view.main, false, false);
    }
    this.doc = readDoc(pieces);
    return this.doc;
  }

  // A match as one range of the doc, from its first character to its last.
  rangeOf(match) {
    const { pieces } = this.read();
    const range = this.view.frame.contentDocument.createRange();
    range.setStart(pieces[match[0].piece].node, match[0].from);
    range.setEnd(pieces[match.at(-1).piece].node, match.at(-1).to);
    return range;
  }

  // Where a match is on the screen; in a closed fold, where the fold is.
  boxOf(match) {
    const range = this.rangeOf(match);
    return (closedFolds(range.startContainer).at(-1) || range).getBoundingClientRect();
  }

  // Marks the matches in the doc, the current one apart, over what else is marked there; with none, takes the
  // marks away.
  mark() {
    const win = this.window;
    if (!win?.CSS?.highlights) {
      return;
    }
    const marks = { foundMatch: new win.Highlight(), currentMatch: new win.Highlight() };
    this.matches.forEach((match, index) => {
      for (const { piece, from, to } of match) {
        const { node } = this.read().pieces[piece];
        marks[index === this.current ? 'currentMatch' : 'foundMatch']
          .add(new win.StaticRange({ startContainer: node, startOffset: from, endContainer: node, endOffset: to }));
      }
    });
    marks.foundMatch.priority = 1;
    marks.currentMatch.priority = 2;
    for (const [name, highlight] of Object.entries(marks)) {
      if (highlight.size) {
        win.CSS.highlights.set(name, highlight);
      } else {
        win.CSS.highlights.delete(name);
      }
    }
  }

  // Brings the current match into view, unless it is in view already: the folds it is in opened, the doc
  // scrolled to have it in the middle, and what scrolls sideways around it (a table, code) to its words.
  reveal() {
    const match = this.matches[this.current];
    if (!match) {
      return;
    }
    const range = this.rangeOf(match);
    closedFolds(range.startContainer).forEach(fold => (fold.open = true));
    const { top, bottom, height } = range.getBoundingClientRect();
    if (top < viewMargin || bottom > this.window.innerHeight - viewMargin) {
      this.window.scrollBy(0, top - (this.window.innerHeight - height) / 2);
    }
    for (let around = range.startContainer.parentElement; around && around !== this.view.main; around = around.parentElement) {
      const [box, words] = [around.getBoundingClientRect(), range.getBoundingClientRect()];
      if (around.scrollWidth > around.clientWidth && (words.left < box.left || words.right > box.right)) {
        around.scrollLeft += words.left - box.left - (around.clientWidth - Math.min(words.width, around.clientWidth)) / 2;
      }
    }
  }
}

// The closed folds that hide a node of the doc, from the innermost out. A fold's own summary line is in sight
// with it closed. Told by the tags, as the browser gives the text in a closed fold a place on the screen too.
function closedFolds(node) {
  const folds = [];
  for (let element = node.parentElement; element; element = element.parentElement) {
    const isSummary = element.tagName === 'SUMMARY' && element === element.parentElement.querySelector(':scope > summary');
    if (isSummary && element.parentElement.tagName === 'DETAILS') {
      element = element.parentElement;
    } else if (element.matches('details:not([open])')) {
      folds.push(element);
    }
  }
  return folds;
}
