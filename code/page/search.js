// The editor's Find widget (Cmd+F) over the removed lines too. Monaco's widget searches the model of the
// editor it stands in, the text shown; the inline diff draws the removed lines in view zones, from the other
// text's tokens, and no line of the text shown holds them, so a word only they hold was never found. Here the
// widget's own search is taken as it is, and the removed lines' matches are added to it: counted in its
// "n of m", stepped through in their place among its own by its Enter, Shift+Enter, F3 and arrows, the one
// stepped to brought into view, and marked in the zones (the CSS Custom Highlight API: a range on the zone's
// text, its colors the editor's own find colors, page.css). The widget, its fields and its options stay
// Monaco's. A search in a selection (Find in Selection) takes the removed lines drawn between two of its lines;
// one past the widget's limit stays the widget's alone.

const matchesLimit = 19999;

export class RemovedSearch {
  constructor(diffEditor) {
    this.diffEditor = diffEditor;
    this.shown = diffEditor.getModifiedEditor();
    this.controller = this.shown.getContribution('editor.contrib.findController');
    // The removed lines' matches: {range in the other text, after: the line of the text shown their zone
    // stands after, anchor: the line their change stands at, as a comment on them does}; the one stepped to, its place among them, -1 while the widget's own match is current.
    this.matches = [];
    this.current = -1;
    // What the widget's own search last said: its match's place among its matches, 1 on, 0 for none.
    this.ownPosition = 0;
    this.isWriting = false;
    this.isMoving = false;
    if (!this.controller || typeof CSS === 'undefined' || !CSS.highlights) {
      return;
    }
    this.state = this.controller.getState();
    const [next, previous] = [this.controller.moveToNextMatch, this.controller.moveToPrevMatch];
    this.controller.moveToNextMatch = () => this.step(1) || next.call(this.controller);
    this.controller.moveToPrevMatch = () => this.step(-1) || previous.call(this.controller);
    this.state.onFindReplaceStateChange(change => {
      if (this.isWriting) {
        return;
      }
      if (change.matchesPosition || change.matchesCount) {
        this.ownPosition = this.state.matchesPosition;
      }
      if (change.searchString || change.isRegex || change.matchCase || change.wholeWord || change.searchScope || change.isRevealed) {
        this.current = -1;
        // Typed: the widget goes to its first match from where the search started; one in the removed lines
        // before it is the first (update()).
        this.isTyped = change.moveCursor;
      }
      this.later();
    });
    // A click or a key elsewhere in the text leaves the removed match stepped to.
    this.shown.onDidChangeCursorPosition(() => {
      if (!this.isMoving && this.current >= 0) {
        // Nowhere among the matches now, as the widget says after a move of its own: "? of m".
        this.current = -1;
        this.ownPosition = 0;
        this.later();
      }
    });
    this.shown.onDidChangeModel(() => this.later());
    this.shown.onDidChangeModelContent(() => this.later());
    this.diffEditor.onDidUpdateDiff(() => this.later());
    // The diff editor makes its zones anew whenever it compares the texts again; the marks go with the old ones.
    this.zonesSeen = new MutationObserver(() => this.later());
    const zones = this.shown.getDomNode()?.querySelector('.view-zones');
    if (zones) {
      this.zonesSeen.observe(zones, { childList: true });
    }
  }

  // Once, after what changed now has settled: the widget's own search answers its state's change after this
  // listener heard it.
  later() {
    if (!this.isLater) {
      this.isLater = true;
      queueMicrotask(() => {
        this.isLater = false;
        this.update();
      });
    }
  }

  isSearching() {
    return this.state.isRevealed && this.state.searchString !== '';
  }

  // The selection searched in, as the widget takes it (its research()): ranges of the text shown, those over
  // more than one line made whole lines, a last line the selection only reaches the start of left out; null for
  // the whole text. Its own record of them follows edits; the state's is where they were chosen.
  scopes() {
    const chosen = this.controller._model?._decorations?.getFindScopes?.() ?? this.state.searchScope;
    const model = this.shown.getModel();
    if (!chosen || !model) {
      return null;
    }
    return (Array.isArray(chosen) ? chosen : [chosen]).map(range => {
      if (range.startLineNumber === range.endLineNumber) {
        return monaco.Range.lift(range);
      }
      const end = range.endColumn === 1 ? range.endLineNumber - 1 : range.endLineNumber;
      return new monaco.Range(range.startLineNumber, 1, end, model.getLineMaxColumn(end));
    });
  }

  // The widget's own matches in the text shown, as it finds them.
  ownMatches() {
    const model = this.shown.getModel();
    return model ? model.findMatches(this.state.searchString, this.scopes() || false, this.state.isRegex, this.state.matchCase,
      this.state.wholeWord ? this.shown.getOption(monaco.editor.EditorOption.wordSeparators) : null, false, matchesLimit) : [];
  }

  // The removed lines' matches, each within its change's removed lines: a match across them and a line
  // kept would be no text the page shows in one piece. In a selection, those of the removed lines drawn
  // between two of its lines alone.
  removedMatches() {
    const model = this.diffEditor.getOriginalEditor().getModel();
    if (!model || !this.isSearching()) {
      return [];
    }
    const separators = this.state.wholeWord ? this.shown.getOption(monaco.editor.EditorOption.wordSeparators) : null;
    const scopes = this.scopes();
    const isInScope = after => !scopes || scopes.some(range => range.startLineNumber <= after && after + 1 <= range.endLineNumber);
    return (this.diffEditor.getLineChanges() || []).filter(change => change.originalEndLineNumber > 0).flatMap(change => {
      const { originalStartLineNumber: start, originalEndLineNumber: end } = change;
      const scope = new monaco.Range(start, 1, end, model.getLineMaxColumn(end));
      const after = change.modifiedEndLineNumber > 0 ? change.modifiedStartLineNumber - 1 : change.modifiedStartLineNumber;
      if (!isInScope(after)) {
        return [];
      }
      const anchor = Math.max(1, change.modifiedStartLineNumber);
      return model.findMatches(this.state.searchString, scope, this.state.isRegex, this.state.matchCase, separators, false, matchesLimit)
        .map(({ range }) => ({ range, after, anchor }));
    });
  }

  // Where a match stands in the view, to order them: a line of the text shown, then the removed lines
  // drawn under it.
  static ownKey(range) {
    return [range.startLineNumber, 0, range.startColumn];
  }

  static removedKey({ range, after }) {
    return [after + 0.5, range.startLineNumber, range.startColumn];
  }

  static isBefore(one, other) {
    for (let index = 0; index < one.length; index++) {
      if (one[index] !== other[index]) {
        return one[index] < other[index];
      }
    }
    return false;
  }

  update() {
    this.matches = this.removedMatches();
    if (this.current >= this.matches.length) {
      this.current = -1;
    }
    const start = this.isTyped && this.controller._model?._decorations?.getStartPosition();
    this.isTyped = false;
    if (start && this.isSearching()) {
      const first = this.ordered().find(match => !RemovedSearch.isBefore(match.key, [start.lineNumber, 0, start.column]));
      if (first?.index !== undefined) {
        return this.go(first);
      }
    }
    this.mark();
    if (!this.isSearching() || !this.matches.length) {
      return;
    }
    const own = this.ownMatches();
    if (own.length >= matchesLimit) {
      return;
    }
    let position = 0;
    if (this.current >= 0) {
      const key = RemovedSearch.removedKey(this.matches[this.current]);
      position = 1 + this.current
        + own.filter(match => RemovedSearch.isBefore(RemovedSearch.ownKey(match.range), key)).length;
    } else if (this.ownPosition > 0 && own[this.ownPosition - 1]) {
      const key = RemovedSearch.ownKey(own[this.ownPosition - 1].range);
      position = this.ownPosition + this.matches.filter(match => RemovedSearch.isBefore(RemovedSearch.removedKey(match), key)).length;
    }
    this.write(position, own.length + this.matches.length, this.current >= 0 ? null : this.state.currentMatch);
  }

  write(position, count, match) {
    this.isWriting = true;
    try {
      this.state.changeMatchInfo(position, count, match);
    } finally {
      this.isWriting = false;
    }
  }

  // The widget's step to the next match (direction 1) or the one before (-1), taken here where the removed
  // lines hold a match on the way; false leaves it to the widget as it was.
  step(direction) {
    // The widget's step counts as done only where the selection moved, and else steps again at once; from one
    // removed match to another at the same line it did not move: that second step is no step.
    if (this.isStepped) {
      return true;
    }
    this.matches = this.removedMatches();
    if (!this.isSearching() || !this.matches.length) {
      return false;
    }
    const all = this.ordered();
    if (!all.length) {
      return false;
    }
    const selection = this.shown.getSelection();
    // From the removed match stepped to, else from the selection: after its end, or before its start.
    const from = this.current >= 0 ? RemovedSearch.removedKey(this.matches[this.current])
      : direction > 0 ? [selection.endLineNumber, 0, selection.endColumn] : [selection.startLineNumber, 0, selection.startColumn];
    const isSame = key => !RemovedSearch.isBefore(key, from) && !RemovedSearch.isBefore(from, key);
    const target = direction > 0
      ? all.find(match => RemovedSearch.isBefore(from, match.key) || (this.current < 0 && isSame(match.key))) || all[0]
      : all.findLast(match => RemovedSearch.isBefore(match.key, from)) || all[all.length - 1];
    if (target.index === undefined) {
      // The widget's own: it steps there itself, from just before it (or just after, stepping back).
      this.current = -1;
      const at = direction > 0 ? target.range.getStartPosition() : target.range.getEndPosition();
      this.move(() => this.shown.setPosition(at));
      return false;
    }
    this.go(target);
    this.isStepped = true;
    setTimeout(() => {
      this.isStepped = false;
    });
    return true;
  }

  // All the matches in the order the page shows them, the removed ones with their place among themselves
  // (index); none past the widget's limit, where its search is its own alone.
  ordered() {
    const own = this.ownMatches();
    if (own.length >= matchesLimit) {
      return [];
    }
    return [...own.map(({ range }) => ({ range, key: RemovedSearch.ownKey(range) })),
      ...this.matches.map((match, index) => ({ ...match, index, key: RemovedSearch.removedKey(match) }))]
      .sort((one, other) => (RemovedSearch.isBefore(one.key, other.key) ? -1 : RemovedSearch.isBefore(other.key, one.key) ? 1 : 0));
  }

  // The removed match target made the current one.
  go(target) {
    this.current = target.index;
    // Its own match is no longer the current one; the caret goes to the line the removed lines stand at,
    // which makes their change the current one, as a step to it would.
    this.controller._model?._decorations?.setCurrentFindMatch(null);
    this.move(() => this.shown.setPosition({ lineNumber: target.anchor, column: 1 }));
    this.update();
    this.reveal(target);
  }

  move(moving) {
    this.isMoving = true;
    try {
      moving();
    } finally {
      this.isMoving = false;
    }
  }

  // The removed lines drawn, in the order of their changes: the lines of the zones the diff editor drew;
  // nothing while those drawn are not all the changes' removed lines.
  drawnLines() {
    const changes = (this.diffEditor.getLineChanges() || []).filter(change => change.originalEndLineNumber > 0);
    const numbers = changes.flatMap(change => Array.from(
      { length: change.originalEndLineNumber - change.originalStartLineNumber + 1 }, (_, index) => change.originalStartLineNumber + index));
    const drawn = [...(this.shown.getDomNode()?.querySelectorAll('.view-zones > .line-delete') || [])]
      .flatMap(zone => [...zone.querySelectorAll('.view-line')]);
    return drawn.length === numbers.length ? new Map(numbers.map((number, index) => [number, drawn[index]])) : new Map();
  }

  // The removed matches marked in their zones, the one stepped to as the widget marks its current one.
  mark() {
    const lines = this.isSearching() && this.matches.length ? this.drawnLines() : new Map();
    const model = this.diffEditor.getOriginalEditor().getModel();
    const all = [];
    const current = [];
    this.matches.forEach((match, index) => {
      for (let line = match.range.startLineNumber; line <= match.range.endLineNumber; line++) {
        const start = line === match.range.startLineNumber ? match.range.startColumn : 1;
        const end = line === match.range.endLineNumber ? match.range.endColumn : model.getLineMaxColumn(line);
        const range = lines.has(line) && textRange(lines.get(line), model.getLineContent(line), start, end, model.getOptions().tabSize);
        if (range) {
          (index === this.current ? current : all).push(range);
        }
      }
    });
    CSS.highlights.set('removedMatch', new Highlight(...all));
    CSS.highlights.set('removedMatchCurrent', new Highlight(...current));
  }

  // The removed match stepped to brought into view, at the middle where it was out of it: the editor first
  // scrolled to the line its zone stands after, for the zone to be drawn, then to the match's own line.
  reveal(match, isDrawn = false) {
    const line = this.drawnLines().get(match.range.startLineNumber);
    const editorBox = this.shown.getDomNode().getBoundingClientRect();
    const box = line?.getBoundingClientRect();
    if (!box?.height) {
      if (!isDrawn) {
        this.shown.revealLineInCenter(match.anchor);
        requestAnimationFrame(() => requestAnimationFrame(() => this.reveal(match, true)));
      }
      return;
    }
    const range = this.textRangeOf(match, line);
    const where = range?.getBoundingClientRect() || box;
    if (where.top < editorBox.top || where.bottom > editorBox.bottom) {
      this.shown.setScrollTop(this.shown.getScrollTop() + where.top - editorBox.top - (editorBox.height - where.height) / 2);
    }
    const { contentLeft } = this.shown.getLayoutInfo();
    if (where.left < editorBox.left + contentLeft || where.right > editorBox.right) {
      this.shown.setScrollLeft(Math.max(0, this.shown.getScrollLeft() + where.left - editorBox.left - contentLeft - 20));
    }
    this.mark();
  }

  textRangeOf(match, line) {
    const model = this.diffEditor.getOriginalEditor().getModel();
    const number = match.range.startLineNumber;
    const end = match.range.endLineNumber === number ? match.range.endColumn : model.getLineMaxColumn(number);
    return textRange(line, model.getLineContent(number), match.range.startColumn, end, model.getOptions().tabSize);
  }
}

// The DOM range over the columns start to end (end not taken) of a line drawn in a zone, its text the
// model's line, a tab drawn as the spaces to the next tab stop; nothing where the drawing differs (a line
// cut short, a character drawn as another).
function textRange(element, text, start, end, tabSize) {
  const offsets = [];
  let drawn = '';
  for (const character of text) {
    for (let unit = 0; unit < character.length; unit++) {
      offsets.push(drawn.length);
    }
    drawn += character === '\t' ? ' '.repeat(tabSize - (drawn.length % tabSize)) : character;
  }
  offsets.push(drawn.length);
  if (element.textContent.replace(/ /g, ' ') !== drawn) {
    return null;
  }
  const [from, to] = [offsets[start - 1], offsets[end - 1]];
  const range = document.createRange();
  let passed = 0;
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const length = node.textContent.length;
    if (from >= passed && from <= passed + length) {
      range.setStart(node, from - passed);
    }
    if (to >= passed && to <= passed + length) {
      range.setEnd(node, to - passed);
      return range;
    }
    passed += length;
  }
  return null;
}
