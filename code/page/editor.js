// The diff editor: one file's two texts inline, a bar of buttons under each change, the comment
// button and box, and under a commented line its thread: the comments and Claude's answers.
import { forgeOf, forges, placeOf } from './forges.js';
import { linesTarget, placed, standingPlace } from './places.js';
import { RemovedSearch } from './search.js';
import { CodeStrip, markTokens } from './strip.js';
import { actOnClick, heldButton, outside } from './ui.js';
import { armSending, dropUnsent, keepUnsent, newUnsentId, raiseUnsent, unsentList, unsentOf } from './unsent.js';

const languageByEnding = {
  cc: 'cpp',
  gn: 'python',
  gni: 'python',
  h: 'cpp',
  json5: 'json',
  mm: 'objective-c',
  mojom: 'cpp',
};
const languageByName = { DEPS: 'python' };
const barHeight = 24;
// What stands in a thread for the agent's answer until it comes, by what became of the user's comment;
// agent: the one the review's comments go to, Claude or Codex; delivery, inText and to, as goesWords() takes
// them.
export const awaitedWords = (agent, delivery, inText, to) => ({
  draft: goesWords(agent, delivery, inText, to),
  pushed: forgeOf(delivery)?.pushed(inText),
  sent: `Waiting for ${agent} to take it…`,
  taken: `${agent} is answering…`,
});

// Where a comment being written goes, by the review's delivery (review.py's Review.delivery()): 'now',
// to the agent at once, by its waiting command or by the Claude Code mod of its idle session; 'turn', by
// that mod once the session's turn ends; a forge's (forges.js): 'github', a PR review's, to GitHub once Push
// sends it; 'gerrit', a CL review's, to Gerrit once you post it there yourself; else with
// the user's next message in the chat. inText: why a PR's comment has no line GitHub takes one on, so that
// the push puts it in the review's text, by its place: 'lines', it is on lines no hunk of the diff has;
// 'place', on none, a whole file, a folder or an item of the overview. to: the title of the session it
// reaches where that is not the review's own (a CL's review, made or opened from a session): named, so an
// ask tied to another session than the one in use says so.
export const goesWords = (agent, delivery, inText, to) => {
  const forge = forgeOf(delivery);
  const who = to ? `${agent} in “${to}”` : agent;
  return forge ? forge.goes(inText)
    : delivery === 'now' ? `Goes to ${who} at once` : delivery === 'turn' ? `Goes to ${who} when its turn ends`
      : `Goes to ${who} with your next message ${to ? 'there' : 'in the chat'}`;
};

// What the page calls a comment on a part of the review, by the review's delivery: a PR's or a CL's review's
// is a comment for its forge, which revises nothing here, Comment; any other is for the agent to revise by, Revise.
// verb, its button's word; title(of), what the button says it does, and placeholder(of), what its box asks
// for, of: 'change', 'selection' (the text selected in a rendered doc), 'text' (text no change is in),
// 'file', 'folder' or 'item' (of the overview); head(place), what a box at its lines says it is on. canAsk:
// a session made the PR's review, so its box asks the agent by default, and drafts for GitHub beside that.
export function commentWords(agent, delivery, canAsk) {
  const forge = forgeOf(delivery);
  const hasForge = Boolean(forge);
  const untilSent = `a draft until you ${forge?.send} it`;
  const titles = {
    change: [`on this change in the ${forge?.change}`, `this change with ${agent}: what to change, or what to ask before you accept`],
    selection: [`on the text selected, in the ${forge?.change}`, `the text selected with ${agent}: what to change in it, or what to ask`],
    file: [`on the whole file in the ${forge?.change}`, `the whole file with ${agent}: what to change, or what to ask before you accept`],
    folder: [`on this folder in the ${forge?.change}`, `this folder with ${agent}`],
    item: [`on this item in the ${forge?.change}`, `this item with ${agent}`],
  };
  const asks = {
    change: 'What to change, or what to ask before you accept',
    text: `What to change in this text, or what to ask ${agent}`,
    file: `What to change in the whole file, or what to ask ${agent}`,
    folder: `What to change in this folder, or what to ask ${agent}`,
    item: `What to change in this item, or what to ask ${agent}`,
  };
  return {
    verb: hasForge ? 'Comment' : 'Revise',
    title: of => (hasForge ? `Comment ${titles[of][0]}: ${canAsk ? `ask ${agent} about it, or draft a comment for ${forge.name}` : untilSent}`
      : `Revise ${titles[of][1]}`),
    placeholder: of => (hasForge ? `Your comment on the ${forge.change}, ${untilSent}` : asks[of]),
    head: place => (hasForge ? `Comment on ${place} in the ${forge.change}` : `Revise ${place} with ${agent}`),
  };
}

// A mark's colour in the overview ruler, by its kind (markTokens in strip.js; a comment's is its turn's,
// threadTurn()): the theme's, so it turns with light and dark.
const rulerColor = kind => ({ id: `redpen.${kind}` });

export function loaded() {
  return new Promise(resolve => {
    window.require.config({ paths: { vs: new URL('../../vs', location.href).pathname } });
    window.require(['vs/editor/editor.main'], () => {
      const dark = matchMedia('(prefers-color-scheme: dark)');
      // Monaco's own theme, light or dark, with the page's colours for the marks in its overview ruler
      // (rulerColor()), read from the tokens as they are in that scheme.
      const themed = () => {
        const tokens = getComputedStyle(document.documentElement);
        const name = dark.matches ? 'redpen-dark' : 'redpen-light';
        monaco.editor.defineTheme(name, {
          base: dark.matches ? 'vs-dark' : 'vs',
          inherit: true,
          rules: [],
          colors: Object.fromEntries(Object.entries(markTokens).map(([kind, token]) =>
            [`redpen.${kind}`, tokens.getPropertyValue(token).trim()])),
        });
        monaco.editor.setTheme(name);
      };
      dark.addEventListener('change', themed);
      themed();
      resolve();
    });
  });
}

// A change's line ranges in the two texts, counted from 0, the end line not included: what the
// server splices by.
export function spans(change) {
  const span = (start, end) => (end > 0 ? [start - 1, end] : [start, start]);
  const [leftStart, leftEnd] = span(change.originalStartLineNumber, change.originalEndLineNumber);
  const [rightStart, rightEnd] = span(change.modifiedStartLineNumber, change.modifiedEndLineNumber);
  return { leftStart, leftEnd, rightStart, rightEnd };
}

// The part of a change that lies in the lines start to end of the text shown, as line ranges like
// spans(); nothing when none of it does. A changed line goes with the old line at the same place in
// the change, and the change's last line with the old lines left over. Removed lines alone are
// taken when the lines on both sides of them are.
export function spansWithin(change, start, end) {
  const whole = spans(change);
  if (change.modifiedEndLineNumber === 0) {
    return start <= change.modifiedStartLineNumber && change.modifiedStartLineNumber < end ? whole : null;
  }
  const [first, last] = [Math.max(start, change.modifiedStartLineNumber), Math.min(end, change.modifiedEndLineNumber)];
  if (first > last) {
    return null;
  }
  const leftAt = line => Math.min(whole.leftStart + line - change.modifiedStartLineNumber, whole.leftEnd);
  return {
    leftStart: leftAt(first),
    leftEnd: last === change.modifiedEndLineNumber ? whole.leftEnd : leftAt(last + 1),
    rightStart: first - 1,
    rightEnd: last,
  };
}

export class DiffView {
  // handlers: act(action, spans) for a change's button, or with a list of spans for the selected
  // lines, comment({side, start, end, quote, text}),
  // uncomment(id) for a comment not sent yet, editComment(id, text) to reword one, resolve(id) for a thread, gaveUp() when the editor gave
  // up comparing the texts.
  constructor(element, handlers) {
    this.handlers = handlers;
    this.editor = monaco.editor.createDiffEditor(element, {
      automaticLayout: true,
      contextmenu: false,
      domReadOnly: true,
      folding: false,
      fontSize: 12,
      glyphMargin: false,
      hideUnchangedRegions: { enabled: false },
      ignoreTrimWhitespace: false,
      minimap: { enabled: false },
      originalEditable: false,
      readOnly: true,
      renderGutterMenu: false,
      renderIndicators: false,
      renderMarginRevertIcon: false,
      renderSideBySide: false,
      scrollBeyondLastLine: false,
      stickyScroll: { enabled: false },
      unusualLineTerminators: 'off',
    });
    this.shown = this.editor.getModifiedEditor();
    // Cmd+F finds the removed lines' text too, which the editor's Find widget alone would not.
    this.removedSearch = new RemovedSearch(this.editor);
    this.marks = this.shown.createDecorationsCollection();
    this.currentEdge = this.shown.createDecorationsCollection();
    // The file's comments on lines written and not sent, but the one open in the box: their lines' edge and,
    // after their last line, a chip that opens the box (markUnsent()); unsentPlaces, where each stands.
    this.unsentMarks = this.shown.createDecorationsCollection();
    this.unsentPlaces = [];
    // Taken before the editor's own handling: its mouse events do not tell a decoration's chip from its line.
    element.addEventListener('mousedown', event => this.openUnsentAt(event), true);
    // With the diff hidden, the editor shows the right text alone, and an unseen diff editor compares
    // the two texts: its changes are marked in the margin and stepped through.
    const unseen = document.body.appendChild(document.createElement('div'));
    unseen.hidden = true;
    this.comparer = monaco.editor.createDiffEditor(unseen, { ignoreTrimWhitespace: false, renderSideBySide: false, readOnly: true });
    // What each of the two diff editors compares now (compare()).
    this.comparisons = new Map();
    this.marginMarks = this.shown.createDecorationsCollection();
    // The lines of the changes accepted already, muted (page.css); the removed ones, which the editor draws in
    // zones of its own, are muted in those, anew each time it draws them.
    this.acceptedLines = this.shown.createDecorationsCollection();
    this.acceptedChanges = new Set();
    this.shown.onDidChangeViewZones(() => this.muteRemoved());
    // The zones of the changes' bars, what follows the bars' heights (sizeBars()), and the height a bar of the same
    // words was last seen with: what its zone starts from when drawn again.
    this.barZones = [];
    this.barSizes = new ResizeObserver(entries => this.sizeBars(entries));
    this.barHeights = new Map();
    // The threads' zones, what they were drawn from, and what follows their boxes' heights.
    this.threadZones = [];
    this.threadsDrawn = '';
    this.threadSizes = new ResizeObserver(entries => this.sizeThreads(entries));
    // The height each thread's box was last seen with: what its zone starts from when drawn again.
    this.threadHeights = new Map();
    // The threads shown, and the reply being written in one of them: {thread, text}.
    this.threads = [];
    this.reply = null;
    // When a comment made now reaches the agent (goesWords()): a comment's words say so.
    this.delivery = 'message';
    // The one the comments go to and the answers come from, by name: Claude or Codex.
    this.agent = 'Claude';
    this.bars = [];
    this.changes = [];
    // The current change, the one the keys act on: its place in changes, -1 with none.
    this.current = -1;
    // The strip beside the code, the changes' marks and the part on screen (strip.js), in place of the editor's.
    const root = element.querySelector('.monaco-diff-editor');
    this.strip = new CodeStrip(this.shown, root, id => getComputedStyle(root).getPropertyValue(`--vscode-${id.replaceAll('.', '-')}`).trim());
    // Once the editor has taken the other theme.
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => setTimeout(() => this.strip.recolor()));
    this.editor.onDidUpdateDiff(() => this.drawBars(this.editor));
    this.comparer.onDidUpdateDiff(() => this.drawBars(this.comparer));
    // The change the cursor is put into becomes the current one.
    this.shown.onDidChangeCursorPosition(() => {
      if (!this.afterDiff) {
        this.pickAtCursor();
      }
    });
    this.shown.onDidChangeCursorSelection(() => {
      clearTimeout(this.offerTimer);
      this.dropWidget('offer');
      this.offerTimer = setTimeout(() => this.offerComment(), 250);
    });
    // Removed lines are selected by the browser, not the editor (removedSelection()): text selected there, or
    // no longer, offers or takes away the same as in the text shown.
    document.addEventListener('selectionchange', () => {
      if (this.isRemovedOffered || this.removedSelection()) {
        clearTimeout(this.offerTimer);
        this.dropWidget('offer');
        this.isRemovedOffered = false;
        this.offerTimer = setTimeout(() => this.offerComment(), 250);
      }
    });
    // The browser scrolls the editor's own layers to show what a widget focuses (a thread drawn in
    // place of a comment box, say); the editor puts the vertical scroll back alone, and the text would
    // stay shifted sideways. Nothing of the editor's scrolls natively: it goes back.
    element.addEventListener('scroll', event => {
      if (event.target.scrollLeft && event.target.matches?.('.editor-scrollable, .overflow-guard, .lines-content')) {
        event.target.scrollLeft = 0;
      }
    }, true);
  }

  // Shows the two texts of the file at path. changeActions: [action, label, key] for each change's
  // bar, the key where a key carries the action out on the current change; sides: the names of the
  // two texts, {left, right}; place: 'kept' to stay where the view is, 'last' for the last change, a
  // line's number for that line, else the first change comes into view; canComment: false for a text
  // nothing can be said on; isDiffHidden: the right text alone, its changes marked in the margin.
  // reviewOf(change), where each change has actions of its own instead of changeActions (All's, of a file
  // accepted in part): {state, said, actions: [[action, label, key, spans]], more: [{label, title, act}]}.
  show({ path, left, right, changeActions, canSplice, sides, threads, place, canComment = true, isDiffHidden = false, reviewOf = null }) {
    const was = { top: this.viewTop(), position: this.shown.getPosition(), hadCurrent: this.current >= 0 };
    const language = languageOf(path);
    const old = this.editor.getModel();
    const shown = JSON.stringify([path, sides, canComment, isDiffHidden]);
    if (place === 'kept' && old && shown === this.shownOf) {
      return this.edit({ left, right, changeActions, canSplice, threads, was, reviewOf });
    }
    this.shownOf = shown;
    // The same file drawn anew ('kept': its text changed on disk, say) keeps the comment being written, its
    // box opened again on its lines with what was typed, the caret where it was; and the reply being written.
    const keptBox = place === 'kept' && this.widgets?.box ? this.box : null;
    const keptReply = place === 'kept' ? this.reply : null;
    this.dropWidget('offer');
    this.dropWidget('box');
    this.canComment = canComment;
    this.changeActions = canSplice ? changeActions : [];
    this.reviewOf = canSplice ? reviewOf : null;
    this.sides = sides;
    // No change is current, nor known, until the editor has compared the two texts.
    this.current = -1;
    this.changes = [];
    this.afterDiff = () => this.settle(place, was);
    this.isDiffHidden = isDiffHidden;
    this.compare(this.editor, isDiffHidden ? right : left, right, language);
    if (isDiffHidden) {
      this.compare(this.comparer, left, right, 'plaintext');
    }
    if (place === 'kept') {
      this.scrollTo(was.top);
    }
    // The editor dropped the threads' zones with the texts it showed.
    this.threadsDrawn = '';
    if (!threads?.some(thread => thread.id === keptReply?.thread)) {
      this.reply = null;
    }
    // A reply left unsent in one of the file's threads (unsent.js) is open in it again, with what was typed.
    const ids = new Set((threads || []).map(thread => thread.id));
    const leftReply = !this.reply && canComment && unsentList(entry => entry.kind === 'reply' && ids.has(entry.thread))[0];
    if (leftReply) {
      this.reply = { thread: leftReply.thread, text: leftReply.text, isQuiet: true };
    }
    this.mark(threads);
    const lineCount = this.shown.getModel().getLineCount();
    if (keptBox && keptBox.target.anchor <= lineCount && keptBox.target.end <= lineCount) {
      this.openBox(keptBox.target, keptBox.writing);
    } else if (canComment) {
      this.openLeftBox();
    }
    this.markUnsent();
  }

  // Has a diff editor compare two texts, in place of those it had, which are let go. Their comparison goes first:
  // the editor leaves it going, one an edit asked for still to start, and it fails ("no diff result available")
  // on texts let go.
  compare(by, left, right, language) {
    const was = this.comparisons.get(by);
    const comparison = by.createViewModel({
      original: monaco.editor.createModel(left, language),
      modified: monaco.editor.createModel(right, language),
    });
    by.setModel(comparison);
    this.comparisons.set(by, comparison);
    if (was) {
      was.dispose();
      was.model.original.dispose();
      was.model.modified.dispose();
    }
  }

  // The same file shown again as it is now ('kept'), its text changed (an accept moved the base, say): each text
  // that changed is edited in the model that shows it, where it changed, and the editor compares them again; all
  // that stands on them stays as it is, the threads and the zones they stand in, the comment box being written
  // and the reply, the selection and the place. Nothing is drawn anew of what did not change.
  edit({ left, right, changeActions, canSplice, threads, was, reviewOf = null }) {
    const { original, modified } = this.editor.getModel();
    const compared = this.isDiffHidden ? this.comparer.getModel() : null;
    const texts = [[original, this.isDiffHidden ? right : left], [modified, right],
      ...(compared ? [[compared.original, left], [compared.modified, right]] : [])];
    this.changeActions = canSplice ? changeActions : [];
    this.reviewOf = canSplice ? reviewOf : null;
    const edited = texts.filter(([model, text]) => model.getValue() !== text);
    if (edited.length) {
      this.current = -1;
      this.afterDiff = () => this.settle('kept', was);
      edited.forEach(([model, text]) => spliced(model, text));
    } else {
      this.drawBars(compared ? this.comparer : this.editor);
    }
    this.mark(threads);
    this.markUnsent();
  }

  // Marks the file's comments on lines written and not sent (unsent.js) that no box shows: the edge of their
  // lines dashed, and after the last a chip, ✎ not sent, with their words on hover, which opens the box
  // (openUnsentAt()).
  markUnsent() {
    const file = this.handlers.fileOf?.();
    const sides = [this.sides?.left, this.sides?.right];
    const open = this.widgets?.box ? this.box?.writing.unsentId : null;
    const left = !this.canComment || !this.shown.getModel() ? []
      : unsentList(entry => entry.kind === 'lines' && entry.file === file && entry.id !== open && sides.includes(entry.target?.side) && !entry.target?.key);
    const model = this.shown.getModel();
    this.unsentPlaces = left.map(entry => ({ entry, target: this.placedTarget(entry) })).filter(({ target }) => target);
    this.unsentMarks.set(this.unsentPlaces.flatMap(({ entry, target }) => {
      // Removed lines and a whole file stand at the line the box would: their anchor, the first line.
      const [start, end] = target.isRemoved || target.isFile ? [target.anchor, target.anchor] : [target.start, target.end];
      const words = entry.text.trim().replace(/\s+/g, ' ');
      const column = model.getLineMaxColumn(end);
      return [{
        range: new monaco.Range(start, 1, end, 1),
        options: { isWholeLine: true, linesDecorationsClassName: 'unsentEdge' },
      }, {
        range: new monaco.Range(end, column, end, column),
        // The chip's word is the stylesheet's (page.css): the inline diff editor draws no text a decoration adds.
        options: {
          afterContentClassName: 'unsentChip',
          hoverMessage: { value: `Not sent: ${words.length > 200 ? `${words.slice(0, 200)}…` : words}. Click ✎ to open its box.` },
        },
      }];
    }));
  }

  // A click on an unsent comment's chip (markUnsent()) opens its box, with what was typed.
  openUnsentAt(event) {
    const line = !this.isEditing && event.target.closest?.('.unsentChip') && this.shown.getTargetAtClientPoint(event.clientX, event.clientY)?.position?.lineNumber;
    if (!line) {
      return;
    }
    const place = this.unsentPlaces.find(({ target }) => line === (target.isRemoved || target.isFile ? target.anchor : target.end));
    if (place) {
      event.preventDefault();
      event.stopPropagation();
      // The last opened, the one the file opens again.
      raiseUnsent(place.entry.id);
      this.openBox(place.target, { text: place.entry.text, unsentId: place.entry.id });
    }
  }

  // The file's comment on lines left unsent (unsent.js), the last typed in, opened again at its lines as they
  // read now, with what was typed: on the text it was made on, where the view shows that text.
  openLeftBox() {
    const file = this.handlers.fileOf?.();
    const sides = [this.sides.left, this.sides.right];
    const left = unsentList(entry => entry.kind === 'lines' && entry.file === file && sides.includes(entry.target?.side))[0];
    const target = left && this.placedTarget(left);
    if (target) {
      this.openBox(target, { text: left.text, unsentId: left.id, isQuiet: true });
    }
  }

  // Where a comment left unsent (its target and the lines it was on, left.lines, as linesTarget() says them)
  // stands in the text shown now: its lines found again as a thread's are; nothing where they are past the text.
  placedTarget(left) {
    const { target } = left;
    const model = target.isRemoved ? this.editor.getOriginalEditor().getModel() : this.shown.getModel();
    const count = model.getLineCount();
    const shownCount = this.shown.getModel().getLineCount();
    if (target.isFile) {
      return { ...target, start: 1, end: shownCount, anchor: 1 };
    }
    const { start, end } = left.lines ? placed(left.lines, line => model.getLineContent(line), count) : target;
    const moved = target.isRemoved ? 0 : start - target.start;
    const anchor = Math.max(1, Math.min(target.anchor + moved, shownCount));
    return start >= 1 && end <= count ? { ...target, start, end, anchor } : null;
  }

  // Closes the box or the reply whose text unsent.js keeps as id, where one is open: let go from a list.
  closeUnsent(id) {
    if (this.widgets?.box && this.box?.writing.unsentId === id) {
      this.dropWidget('box');
    }
    if (this.reply && `reply:${this.reply.thread}` === id) {
      this.replyIn(null);
    }
    this.markUnsent();
  }

  // Lets the text shown be typed in (the page's Edit); says whether: not one the editor would give back otherwise
  // than it is, its line endings mixed or a byte order mark before it. The changes keep their colours as they
  // are typed; their bars go, whose lines the server would not know, and so does the offer of a comment.
  startEdit(text) {
    if (this.shown.getModel()?.getValue() !== text) {
      return false;
    }
    this.isEditing = true;
    clearTimeout(this.offerTimer);
    this.dropWidget('offer');
    this.dropWidget('box');
    this.markUnsent();
    // No word offered as one types: Enter is a line's end.
    this.editor.updateOptions({ readOnly: false, domReadOnly: false, quickSuggestions: false, suggestOnTriggerCharacters: false, wordBasedSuggestions: 'off' });
    this.drawBars(this.isDiffHidden ? this.comparer : this.editor);
    this.shown.focus();
    return true;
  }

  editedText() {
    return this.shown.getModel().getValue();
  }

  // The text is to read again. The next show() draws the file in models of its own: these keep what was typed for
  // Cmd+Z, which over a text changed since would put it back in the wrong places.
  stopEdit() {
    this.isEditing = false;
    this.editor.updateOptions({ readOnly: true, domReadOnly: true });
    this.shownOf = null;
  }

  // Whether a comment is being written over the text, which a drawing of the file anew would disturb: the
  // offer of one on the text selected; a box or a reply whose field has the keys, or whose text is kept
  // nowhere else. A box or a reply left alone is drawn again with its text (unsent.js keeps it as typed).
  isWriting() {
    const isTyping = writing => writing && (writing.hasKeys || (writing.text.trim() && !writing.unsent));
    return Boolean(this.widgets?.offer || isTyping(this.widgets?.box && this.box?.writing) || isTyping(this.reply));
  }

  // The view's place in the text: its first line and where that line's top is against the view's.
  // Unlike the scroll offset it holds while the bars and the removed lines above it come and go.
  viewTop() {
    const line = this.shown.getVisibleRanges()[0]?.startLineNumber || 1;
    return { line, offset: this.shown.getTopForLineNumber(line) - this.shown.getScrollTop() };
  }

  scrollTo({ line, offset }) {
    this.shown.setScrollTop(this.shown.getTopForLineNumber(line) - offset);
  }

  // Puts the view in its place once the changes are known; the change there becomes the current one.
  settle(place, was) {
    // Out of sight till now (a rendered doc was over it), it has not taken its size yet, by which a line is centred.
    this.editor.layout();
    if (place === 'kept') {
      if (was.position) {
        this.shown.setPosition(was.position);
      }
      this.scrollTo(was.top);
      // The current change is gone, accepted say: the next one takes its place if it is in view,
      // or with none further the one before.
      const line = this.shown.getPosition().lineNumber;
      const next = this.changes.findIndex(change => lastLineOf(change) >= line);
      const near = this.changes[next >= 0 ? next : this.changes.length - 1];
      if (was.hadCurrent && near && !holds(near, line) && this.isInView(near)) {
        this.shown.setPosition({ lineNumber: firstLineOf(near), column: 1 });
      }
      this.pickAtCursor();
    } else if (place === 'last') {
      this.goTo(this.changes.length - 1);
    } else if (typeof place === 'number') {
      this.shown.setPosition({ lineNumber: place, column: 1 });
      this.shown.revealLineInCenter(place);
      this.pickAtCursor();
    } else {
      this.goTo(0);
    }
  }

  // Whether the page's line count of the text matches the editor's, so a change's ranges mean the
  // same lines to the server.
  static splits(text) {
    const model = monaco.editor.createModel(text, 'plaintext');
    const isSame = model.getLineCount() === text.split('\n').length;
    model.dispose();
    return isSame;
  }

  // Steps to the next or previous change: from the current one, or with none from the cursor. Says
  // whether there was one that way; while the editor compares the texts, that there was.
  go(direction) {
    if (this.afterDiff) {
      return true;
    }
    const line = this.shown.getPosition().lineNumber;
    let index;
    if (this.current >= 0) {
      index = this.current + (direction === 'next' ? 1 : -1);
    } else if (direction === 'next') {
      index = this.changes.findIndex(change => lastLineOf(change) >= line);
    } else {
      index = this.changes.findLastIndex(change => firstLineOf(change) < line);
    }
    if (!this.changes[index]) {
      return false;
    }
    this.goTo(index);
    return true;
  }

  // Makes the change at index the current one and brings it into view, the cursor on its first line.
  goTo(index) {
    const change = this.changes[index];
    if (change) {
      const first = firstLineOf(change);
      this.shown.setPosition({ lineNumber: first, column: 1 });
      // In view already with its bar and the lines next to it, it stays where it is; else it comes
      // near the top.
      this.shown.revealRangeNearTopIfOutsideViewport(new monaco.Range(Math.max(1, first - 1), 1, lastLineOf(change) + 1, 1));
    }
    this.pick(change ? index : -1);
  }

  // Draws the change at index as the current one, or none with -1; the cursor stays where it is.
  pick(index) {
    const change = this.changes[index];
    this.current = index;
    this.bars.forEach((bar, place) => bar.classList.toggle('current', place === index));
    const marks = change?.modifiedEndLineNumber > 0 ? [{
      range: new monaco.Range(change.modifiedStartLineNumber, 1, change.modifiedEndLineNumber, 1),
      options: { isWholeLine: true, linesDecorationsClassName: 'currentEdge' },
    }] : [];
    // With the diff hidden there is no bar to tint: the change's own lines are tinted, or, for lines
    // removed alone, the line their mark stands at.
    if (change && this.isDiffHidden) {
      const [start, end] = change.modifiedEndLineNumber > 0 ? [change.modifiedStartLineNumber, change.modifiedEndLineNumber]
        : [Math.max(1, change.modifiedStartLineNumber), Math.max(1, change.modifiedStartLineNumber)];
      marks.push({ range: new monaco.Range(start, 1, end, 1), options: { isWholeLine: true, className: 'currentChange' } });
    }
    this.currentEdge.set(marks);
  }

  pickAtCursor() {
    const line = this.shown.getPosition().lineNumber;
    this.pick(this.changes.findIndex(change => holds(change, line)));
  }

  isInView(change) {
    const line = firstLineOf(change);
    return this.shown.getVisibleRanges().some(range => range.startLineNumber <= line && line <= range.endLineNumber);
  }

  // Carries out the action that has the key, if there is such a one: on the selected lines of the
  // changes, or else on the current change; isGoingOn, then on to the next change.
  actByKey(key, isGoingOn = false) {
    const change = this.changes[this.current];
    // A change with actions of its own takes the one that has the key; the selected lines, those their
    // review gives them (reviewSelected()).
    if (this.reviewOf) {
      const selected = this.reviewSelected();
      const [action, , , acted] = (selected.length ? selected : change ? this.reviewOf(change).actions : []).find(([, , actionKey]) => actionKey === key) || [];
      if (action) {
        this.handlers.act(action, acted, isGoingOn);
      }
      return;
    }
    const [action] = this.changeActions.find(([, , actionKey]) => actionKey === key) || [];
    const selected = this.selectedSpans();
    if (action && selected.length) {
      this.handlers.act(action, selected, isGoingOn);
    } else if (change && action) {
      this.handlers.act(action, spans(change), isGoingOn);
    }
  }

  // Resolves once the editor has compared the texts last shown and put the view in its place.
  settled() {
    return this.afterDiff ? new Promise(resolve => (this.whenSettled = resolve)) : Promise.resolve();
  }

  // Where each change has actions of its own (reviewOf), what the selected lines take: [action, label, key,
  // spans], Accept on what of them is pending, Unaccept on what is accepted; none with no text selected.
  reviewSelected() {
    if (!this.reviewOf?.selected) {
      return [];
    }
    // Removed lines take what the new lines they go with take; lines removed alone, what their change's review does.
    const removed = this.removedSelection();
    if (removed) {
      const { start, end } = this.removedLines(removed);
      return removed.change.modifiedEndLineNumber > 0 ? this.reviewOf.selected(start, end, this.changes) : this.reviewOf(removed.change).actions;
    }
    const target = this.selectionTarget();
    return target ? this.reviewOf.selected(target.start, target.end, this.changes) : [];
  }

  // The parts of the changes that lie in the selected lines; none with no text selected. Removed lines selected
  // take their change's part that the new lines they go with would (removedLines()).
  selectedSpans() {
    const removed = this.removedSelection();
    const target = removed ? this.removedLines(removed) : this.selectionTarget();
    // The lines of changes with actions of their own are not the texts the actions take: none.
    if (!target || this.reviewOf) {
      return [];
    }
    const changes = removed ? [removed.change] : this.changes;
    return changes.map(change => spansWithin(change, target.start, target.end)).filter(Boolean);
  }

  // Opens the comment box on the selected text, or else on the current change; says whether there
  // was either. A box that is open comes back into view and takes the keys again.
  startComment() {
    const box = this.widgets?.box;
    if (box) {
      this.shown.revealLineInCenterIfOutsideViewport(box.getPosition().position.lineNumber);
      focusLaidOut(box.getDomNode().querySelector('textarea'));
      return true;
    }
    const change = this.changes[this.current];
    const target = this.selectionTarget() || (change && this.changeTarget(change));
    if (target) {
      this.openBox(target);
    }
    return Boolean(target);
  }

  // Whether the keys go to the text shown, not to a field over it.
  hasTextFocus() {
    return this.shown.hasTextFocus();
  }

  // Shows the file's threads, those with a place in the text shown: their lines marked, and under
  // them what was said, in a zone. A poll that found nothing new leaves them alone; one that found a thread
  // answered, drafted or new draws that one's box alone (zoneDrawing()): the others stay as they are, a reply
  // being written in one with its text, its caret and the keys, and the text where the user has it.
  mark(threads) {
    const model = this.shown.getModel();
    // A draft of a reply stands in its thread's box, not under the lines of its own.
    const all = threads;
    threads = all.filter(thread => !isNestedReply(thread, all));
    const barred = this.barredChanges();
    const drawing = JSON.stringify([all, this.delivery, this.agent, this.reply?.thread, this.currentThread, this.openable?.(), draftEdit.id,
      this.currentThread && this.handlers.threadSteps?.({ id: this.currentThread }).textContent, barred]);
    if (!model || drawing === this.threadsDrawn) {
      return;
    }
    // What every box is drawn by: changed, they are all drawn anew, as they are once the editor dropped them
    // with its texts (show(): threadsDrawn emptied).
    const shared = JSON.stringify([this.delivery, this.agent, this.askDelivery, this.askSession, this.canAsk, this.openable?.(), draftEdit.id]);
    const isAnew = !this.threadsDrawn || shared !== this.sharedDrawn;
    this.threadsDrawn = drawing;
    this.sharedDrawn = shared;
    this.threads = all;
    const placed = threads.map(thread => ({ thread, lines: this.placeOf(thread, model) })).filter(({ lines }) => lines);
    this.marks.set(placed.filter(({ lines }) => !lines.isRemoved && !lines.isFile).map(({ thread, lines }) => {
      const { level } = threadTurn(thread, all.find(other => other.id === thread.replied), this.agent);
      return {
        range: new monaco.Range(lines.start, 1, lines.end, 1),
        options: {
          isWholeLine: true,
          // The line over deleted ones has the thread under it, and nothing said of its own text; nor was anything
          // of the text at the number of lines that nothing tells the place of.
          className: lines.isGone || lines.isAstray ? undefined : `commentedLine ${level}`,
          linesDecorationsClassName: `commentedEdge ${level}`,
          overviewRuler: { color: rulerColor(level), position: monaco.editor.OverviewRulerLane.Center },
        },
      };
    }));
    // The zones whose boxes would be drawn as they are stay; the others are made again: the text must stay
    // where the user has it.
    const left = new Map(isAnew ? [] : this.threadZones.map(zone => [zone.drawing, zone]));
    const gone = new Set(this.threadZones);
    const made = [];
    const top = this.shown.getScrollTop();
    this.shown.changeViewZones(accessor => {
      this.threadZones = placed.map(({ thread, lines }) => {
        const afterLineNumber = lines.isFile ? 0 : zoneLineOf(lines.end, barred);
        const drawing = this.zoneDrawing(thread, all, afterLineNumber);
        const kept = left.get(drawing);
        if (kept) {
          gone.delete(kept);
          return kept;
        }
        const zone = {
          thread: thread.id,
          drawing,
          afterLineNumber,
          // Under the change's bar, when both stand after one line.
          ordinal: 10002,
          heightInPx: this.threadHeights.get(thread.id) ?? 34 + 36 * thread.entries.length,
          domNode: this.threadNode(thread),
          suppressMouseDown: true,
        };
        zone.id = accessor.addZone(zone);
        made.push(zone);
        return zone;
      });
      gone.forEach(zone => accessor.removeZone(zone.id));
    });
    gone.forEach(zone => this.threadSizes.unobserve(zone.domNode.firstChild));
    made.forEach(zone => this.threadSizes.observe(zone.domNode.firstChild));
    // The thread stepped to, kept, has its place among them told anew: one more, say.
    const current = this.threadZones.find(zone => zone.thread === this.currentThread && !made.includes(zone));
    const steps = current && current.domNode.querySelector(':scope > * > .head > .threadSteps');
    if (steps) {
      steps.replaceWith(this.handlers.threadSteps({ id: current.thread }));
    }
    this.shown.setScrollTop(top);
    // A reply opened takes the keys; one opened again unsent (show()) waits for a click; one kept, drawn
    // before, keeps them where they are.
    const input = made.map(zone => zone.domNode.querySelector('textarea')).find(Boolean);
    if (input && !this.reply?.isQuiet) {
      focusLaidOut(input, () => this.bringUp(input));
    }
  }

  // The changes with a bar under their lines that a thread within stands under (zoneLineOf()), by the lines of
  // the text shown they span: none with the diff hidden, whose changes are marked in the margin, and none of a
  // new file, all one change: its threads would all stand at its end, far from their lines.
  barredChanges() {
    const isNewFile = !this.editor.getModel()?.original.getValueLength();
    return this.isDiffHidden || isNewFile ? [] : this.changes.filter(change => change.modifiedEndLineNumber > 0)
      .map(change => [firstLineOf(change), lastLineOf(change)]);
  }

  // What a thread's box is drawn of, beside what every box is (mark()): the thread, its draft of a reply,
  // which of the two a reply is written in (a draft's Ask Claude opens it in the draft, whose box stands in
  // the thread's and is drawn with it), and whether it is the one stepped to, with ‹ and › (whose place, "2
  // of 5", is told anew in the kept box), and the line it stands after.
  zoneDrawing(thread, all, afterLineNumber) {
    const replyDraft = thread.replied && all.find(other => other.id === thread.replied);
    const isCurrent = thread.id === this.currentThread;
    const hasSteps = isCurrent && Boolean(this.handlers.threadSteps?.(thread).childNodes.length);
    const writtenIn = this.reply && [thread.id, replyDraft?.id].includes(this.reply.thread) ? this.reply.thread : null;
    return JSON.stringify([thread, replyDraft, writtenIn, isCurrent, hasSteps, afterLineNumber]);
  }

  // The keys of the files the page can open: set by the page.
  openable() {
    return [];
  }

  // Opens the reply of a thread, with what was typed there and not sent (unsent.js), or with nothing closes the
  // one open; what was typed is kept while the threads are drawn again around it.
  replyIn(thread) {
    this.reply = thread ? { thread, text: unsentOf(`reply:${thread}`)?.text || '' } : null;
    this.mark(this.threads);
  }

  // The first line of the text shown that is in view.
  topLine() {
    return this.shown.getVisibleRanges()[0]?.startLineNumber;
  }

  // Scrolls the text up as far as an input under the editor's lower edge needs to be seen whole.
  bringUp(input) {
    const hidden = input.getBoundingClientRect().bottom + 40 - this.shown.getDomNode().getBoundingClientRect().bottom;
    if (hidden > 0) {
      this.shown.setScrollTop(this.shown.getScrollTop() + hidden);
    }
  }

  // Gives each thread's zone the height its box has now.
  sizeThreads(entries) {
    this.shown.changeViewZones(accessor => {
      for (const { target } of entries) {
        const zone = this.threadZones.find(candidate => candidate.domNode.firstChild === target);
        const height = target.offsetHeight + 8;
        if (zone && height > 8 && zone.heightInPx !== height) {
          this.threadHeights.set(zone.thread, height);
          zone.heightInPx = height;
          accessor.layoutZone(zone.id);
        }
      }
    });
  }

  // Where a thread stands in the text shown: its lines there, moved with the first line it quotes
  // when the text changed above them; for removed lines, and for lines deleted since (isGone), the line they
  // stood after; for lines rewritten so that nothing tells where they are (isAstray), those at their number.
  // Nothing for a thread on another text.
  placeOf(thread, model) {
    const count = model.getLineCount();
    const within = line => Math.max(1, Math.min(line, count));
    // A thread on the whole file stands above its first line, whichever text is shown.
    if (thread.isFile) {
      return { start: 1, end: 1, isFile: true };
    }
    if (thread.side !== this.sides.right) {
      const isHere = thread.anchorSide === this.sides.right && thread.anchor >= 1;
      return isHere ? { start: within(thread.anchor), end: within(thread.anchor), isRemoved: true } : null;
    }
    if (!(thread.start >= 1)) {
      return null;
    }
    const { start, end, isGone, isAstray } = standingPlace(thread, line => model.getLineContent(line), count);
    return { start: within(start), end: within(end), isGone, isAstray };
  }

  // A thread's zone: its box (threadBoxOf()).
  threadNode(thread) {
    // As a change's bar: the box is a child of the zone's node, lifted over the text layer.
    const zone = document.createElement('div');
    zone.style.zIndex = '10';
    const box = zone.appendChild(this.threadBoxOf(thread));
    // The thread stepped to: ‹ and › to the previous and the next thread, its place between them, over it at
    // its right, as a thread open under a rendered passage has them beside its Close (the page's threadStepsOf()).
    const steps = thread.id === this.currentThread && this.handlers.threadSteps?.(thread);
    if (steps && steps.childNodes.length) {
      const head = box.insertBefore(document.createElement('div'), box.firstChild);
      head.className = 'head';
      head.append(spring(), steps);
    }
    // The editor must not take the thread's keys and clicks for its own.
    for (const name of ['keydown', 'keyup', 'keypress', 'mousedown', 'pointerdown']) {
      box.addEventListener(name, event => event.stopPropagation());
    }
    return zone;
  }

  // A thread's box (threadBox()), with the reply being written in it, and its draft of a reply in it, whose own
  // box is nested (isNested).
  threadBoxOf(thread, isNested = false) {
    const replyDraft = thread.replied && this.threads.find(other => other.id === thread.replied);
    return threadBox(thread, this.reply?.thread === thread.id ? this.reply : null, {
      agent: this.agent,
      delivery: this.delivery,
      isCurrent: thread.id === this.currentThread,
      unsent: { id: `reply:${thread.id}`, kind: 'reply', thread: thread.id, file: this.handlers.fileOf?.(), where: this.handlers.whereOf?.(thread) },
        send: (text, asked) => {
        // On the text it was made on, where it stands on another (onShownText() in page.js).
        const { side, start, end, quote, anchor, anchorSide } = { ...thread, ...thread.asMade };
        this.handlers.comment({ side, start, end, quote, anchor, anchorSide, text, thread: thread.id, ...asked });
        this.replyIn(null);
      },
      cancel: () => this.replyIn(null),
      reply: () => this.replyIn(thread.id),
      uncomment: this.handlers.uncomment,
      editComment: this.handlers.editComment,
      acceptDraft: this.handlers.acceptDraft,
      unacceptDraft: this.handlers.unacceptDraft,
      draftThread: this.handlers.draftThread,
      redraw: () => this.mark(this.threads),
      resolve: this.handlers.resolve,
      settle: this.handlers.settle,
      open: this.handlers.open,
      openable: this.openable(),
      since: this.handlers.sinceOf?.(thread),
      askDelivery: this.askDelivery,
      askSession: this.askSession,
      canAsk: this.canAsk,
      copy: this.handlers.copyDraft,
      isNested,
      replyDraft,
      isReplyWritten: Boolean(replyDraft && this.reply?.thread === replyDraft.id),
      replyBox: replyDraft && (() => this.threadBoxOf(replyDraft, true)),
      setResolves: this.handlers.setResolves,
    });
  }

  // Draws the changes the diff editor by has found, once it has compared its texts, or says there
  // are none yet; by is the editor or, with the diff hidden, the comparer.
  drawBars(by) {
    const changes = by.getLineChanges();
    // With the diff hidden, the editor compares the right text with itself: its finding is none.
    if (by !== (this.isDiffHidden ? this.comparer : this.editor)) {
      return;
    }
    this.changes = changes || [];
    // The editor draws the removed lines anew with the changes, the browser's selection in them going with the
    // lines drawn before, and no word of it: the buttons offered at it go too.
    if (this.isRemovedOffered) {
      this.dropWidget('offer');
      this.isRemovedOffered = false;
    }
    // How far the review of each is, where they have it (reviewOf); not known of a text being typed in.
    const reviews = this.changes.map(change => (this.isEditing ? null : this.reviewOf?.(change)));
    this.acceptedChanges = new Set(this.changes.filter((change, index) => reviews[index]?.state === 'accepted'));
    const isAccepted = change => this.acceptedChanges.has(change);
    this.marginMarks.set(this.isDiffHidden ? this.changes.map(change => marginMark(change, isAccepted(change))) : []);
    this.acceptedLines.set(this.isDiffHidden ? [] : this.changes.filter(change => isAccepted(change) && change.modifiedEndLineNumber > 0).map(change => ({
      range: new monaco.Range(change.modifiedStartLineNumber, 1, change.modifiedEndLineNumber, 1),
      options: { isWholeLine: true, className: 'acceptedLine' },
    })));
    this.muteRemoved();
    const zones = this.isDiffHidden || this.isEditing ? [] : this.changes.map((change, index) => this.bar(change, reviews[index]));
    this.bars = zones.map(zone => zone.firstChild);
    this.drawYielded();
    this.shown.changeViewZones(accessor => {
      this.barZones.forEach(({ id }) => accessor.removeZone(id));
      this.barZones = zones.map((domNode, index) => {
        const zone = {
          afterLineNumber: this.changes[index].modifiedEndLineNumber || this.changes[index].modifiedStartLineNumber,
          // Under the editor's own zone, the removed lines, when both stand after one line.
          ordinal: 10001,
          heightInPx: this.barHeights.get(domNode.textContent) ?? barHeight,
          domNode,
          suppressMouseDown: true,
        };
        zone.id = accessor.addZone(zone);
        return zone;
      });
    });
    this.barSizes.disconnect();
    this.bars.forEach(bar => this.barSizes.observe(bar));
    // With the diff hidden the changes' marks are the margin's (marginMark()), told to the strip for their room alone.
    this.strip.show(this.changes.map(change => stripPart(change, this.isDiffHidden, isAccepted(change))), this.isDiffHidden);
    if (!changes) {
      // The editor has not compared the texts yet: it says so again once it has.
      return;
    }
    // A thread on lines within a change stands under the change's bar, which the changes found now may move.
    if (this.threads) {
      this.mark(this.threads);
    }
    // Out of time, the editor calls all of the texts one change; the page says so instead.
    if (by.getDiffComputationResult()?.quitEarly) {
      this.handlers.gaveUp?.();
    }
    if (this.afterDiff) {
      this.afterDiff();
      this.afterDiff = null;
      this.whenSettled?.();
      this.whenSettled = null;
    } else {
      this.pick(Math.min(this.current, this.changes.length - 1));
    }
  }

  // Mutes the removed lines of the changes accepted already: the editor's zones of removed lines stand in the
  // order of their changes. While those drawn are not these changes', none is, and it is told once they are.
  muteRemoved() {
    const zones = [...(this.shown.getDomNode()?.querySelectorAll('.view-zones > .line-delete') || [])];
    const changes = this.changes.filter(change => change.originalEndLineNumber > 0);
    zones.forEach((zone, index) => zone.classList.toggle('accepted', zones.length === changes.length && this.acceptedChanges.has(changes[index])));
  }

  // A bar's zone is as high as the bar, whose buttons go on as many rows as a narrow window needs. One out of
  // sight has no height: its zone stays as it is.
  sizeBars(entries) {
    this.shown.changeViewZones(accessor => {
      for (const { target } of entries) {
        const zone = this.barZones.find(({ domNode }) => domNode.firstChild === target);
        const height = target.offsetHeight;
        if (zone && height && zone.heightInPx !== height) {
          this.barHeights.set(target.textContent, height);
          zone.heightInPx = height;
          accessor.layoutZone(zone.id);
        }
      }
    });
  }

  // review: how far the change's review is, where each has its own (reviewOf).
  bar(change, review) {
    // The editor sets the zone node's own display, so the row of buttons is a child of it; the
    // z-index lifts it over the text layer, which else takes its clicks.
    const zone = document.createElement('div');
    zone.style.zIndex = '10';
    const bar = zone.appendChild(document.createElement('div'));
    bar.className = 'changeBar';
    bar.style.minHeight = `${barHeight}px`;
    for (const name of ['mousedown', 'pointerdown']) {
      bar.addEventListener(name, event => event.stopPropagation());
    }
    // Where each change has its own actions: how far its review is, said first, then those actions, and its
    // own ways on (Show since).
    if (review) {
      bar.classList.add(review.state);
      if (review.said) {
        const said = bar.appendChild(document.createElement('span'));
        said.className = 'said';
        said.textContent = review.said;
      }
    }
    this.actionButtons(bar, spans(change), true, review?.actions);
    for (const way of review?.more || []) {
      button(bar, way.label, way.act).title = way.title;
    }
    // Revise: what to change, or what to ask before accepting, for the agent; with Accept, what a change's
    // review comes to. In a PR's review, whose comments are drafts for GitHub, it is Comment.
    const words = commentWords(this.agent, this.delivery, this.canAsk);
    commentButton(bar, words, `${words.title('change')} (r)`, () => this.openBox(this.changeTarget(change)));
    // In a PR's review: the way to the change's lines among the PR's files on GitHub (the page's
    // forgeUrl()); lines taken away, by the line of the text shown they stood at.
    const url = this.handlers.forgeUrl?.({ ...this.changeTarget(change), anchorSide: this.sides.right });
    if (url) {
      forgeButton(bar, () => url, forgeOf(this.delivery));
    }
    // Where the bar says that the keys do nothing (page.css).
    bar.appendChild(document.createElement('span')).className = 'keysNote';
    return zone;
  }

  // A button for each action on the spans; beside the one a key carries out, ↓: the same, then on
  // to the next change, as Space does. isKeyShown: the current bar shows the keys after the words.
  // actions: a change's own, each with the spans it takes, instead of changeActions.
  actionButtons(parent, spansActed, isKeyShown, actions = null) {
    for (const [action, label, key, acted = spansActed] of actions || this.changeActions) {
      const act = isGoingOn => this.handlers.act(action, acted, isGoingOn);
      if (key) {
        // Accept leads, as it does in a rendered doc: filled on the current change's bar and at a selection.
        actionPair(parent, label, key, act, { isKeyShown, kind: action === 'accept' ? 'main' : '' });
      } else {
        button(parent, label, () => act(false));
      }
    }
  }

  // What a comment on the whole change is on: its lines in the text shown, or, for removed lines
  // alone, in the other text.
  changeTarget(change) {
    if (change.modifiedEndLineNumber > 0) {
      const [start, end] = [change.modifiedStartLineNumber, change.modifiedEndLineNumber];
      return { side: this.sides.right, start, end, quote: linesOf(this.shown.getModel(), start, end), anchor: end };
    }
    const [start, end] = [change.originalStartLineNumber, change.originalEndLineNumber];
    const quote = linesOf(this.editor.getOriginalEditor().getModel(), start, end);
    return { side: this.sides.left, start, end, quote, anchor: Math.max(1, change.modifiedStartLineNumber), isRemoved: true };
  }

  // What a comment on the whole file is on: the text shown, all of it, with nothing quoted.
  fileTarget() {
    return { side: this.sides.right, start: 1, end: this.shown.getModel().getLineCount(), quote: '', anchor: 1, isFile: true };
  }

  // What a comment on the selected text is on; nothing with no text selected. Text selected in removed lines
  // (removedSelection()) is on those lines, in the text they were removed from, as Revise on a change of
  // removed lines alone is.
  selectionTarget() {
    const removed = this.removedSelection();
    if (removed) {
      const { change, start, end, quote } = removed;
      return { side: this.sides.left, start, end, quote, anchor: Math.max(1, change.modifiedStartLineNumber), isRemoved: true };
    }
    const selection = this.shown.getSelection();
    if (!selection || selection.isEmpty()) {
      return null;
    }
    // A selection that ends at a line's start does not take that line.
    const end = selection.endColumn === 1 && selection.endLineNumber > selection.startLineNumber
      ? selection.endLineNumber - 1 : selection.endLineNumber;
    return {
      side: this.sides.right,
      start: selection.startLineNumber,
      end,
      quote: this.shown.getModel().getValueInRange(selection),
      anchor: selection.getPosition().lineNumber,
    };
  }

  // The text selected in a change's removed lines: {change, zone, start, end, quote}, the lines in the text they were
  // removed from and the words selected there. The inline diff draws removed lines in a zone of its own, out of
  // the text shown, where the browser selects them and the editor's selection knows nothing of it. Nothing for a
  // selection that is not in one zone alone: one drawn out of a zone runs through the page's nodes in their
  // order, not the lines', taking others' removed lines.
  removedSelection() {
    const selection = document.getSelection();
    if (!selection?.rangeCount || selection.isCollapsed || this.isDiffHidden) {
      return null;
    }
    const range = selection.getRangeAt(0);
    // A point of the selection as a line of the zone (its node) and the characters drawn before it there.
    const pointAt = (node, offset) => {
      const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
      const zone = element?.closest('.line-delete');
      if (!zone || !this.shown.getDomNode()?.contains(zone)) {
        return null;
      }
      const lines = [...zone.querySelectorAll(':scope > .view-line')];
      // A point on the zone itself stands before its offset-th line, or past the last.
      const line = element === zone ? lines[Math.min(offset, lines.length - 1)] : element.closest('.view-line');
      const drawn = document.createRange();
      drawn.setStart(line, 0);
      if (element === zone && offset >= lines.length) {
        drawn.setEnd(line, line.childNodes.length);
      } else if (element === zone) {
        drawn.setEnd(line, 0);
      } else {
        drawn.setEnd(node, offset);
      }
      return { zone, index: lines.indexOf(line), drawn: drawn.toString().length };
    };
    const [first, last] = [pointAt(range.startContainer, range.startOffset), pointAt(range.endContainer, range.endOffset)];
    if (!first || !last || first.zone !== last.zone) {
      return null;
    }
    const change = this.changeOfZone(first.zone);
    if (!change) {
      return null;
    }
    const model = this.editor.getOriginalEditor().getModel();
    const tabSize = model.getOptions().tabSize;
    // The column of the character drawn after so many: a tab is drawn as far as the next tab stop.
    const columnOf = (line, drawn) => {
      const text = model.getLineContent(line);
      let width = 0;
      for (let at = 0; at < text.length; at += 1) {
        if (width >= drawn) {
          return at + 1;
        }
        width += text[at] === '\t' ? tabSize - (width % tabSize) : 1;
      }
      return text.length + 1;
    };
    const start = change.originalStartLineNumber + first.index;
    let end = change.originalStartLineNumber + last.index;
    const quote = model.getValueInRange(new monaco.Range(start, columnOf(start, first.drawn), end, columnOf(end, last.drawn)));
    // A selection that ends at a line's start does not take that line.
    if (last.drawn === 0 && end > start) {
      end -= 1;
    }
    return { change, zone: first.zone, start, end, quote };
  }

  // The change whose removed lines a zone of the editor's draws: the one they stood after, the zone standing
  // between that line and the next.
  changeOfZone(zone) {
    const top = parseFloat(zone.style.top);
    const lineCount = this.shown.getModel().getLineCount();
    const count = zone.querySelectorAll(':scope > .view-line').length;
    return this.changes.find(change => {
      if (!(change.originalEndLineNumber > 0) || change.originalEndLineNumber - change.originalStartLineNumber + 1 !== count) {
        return false;
      }
      const after = change.modifiedEndLineNumber > 0 ? change.modifiedStartLineNumber - 1 : change.modifiedStartLineNumber;
      const [from, to] = [after >= 1 ? this.shown.getBottomForLineNumber(after) : 0, after < lineCount ? this.shown.getTopForLineNumber(after + 1) : Infinity];
      return from - 1 <= top && top < to;
    }) || null;
  }

  // The lines of the text shown a selection in a change's removed lines takes, as spansWithin() pairs them: a
  // changed change's new line at the same place, its last one for the old lines left over; for lines removed
  // alone, the line they stood after and the next, which take the whole change.
  removedLines({ change, start, end }) {
    if (!(change.modifiedEndLineNumber > 0)) {
      return { start: change.modifiedStartLineNumber, end: change.modifiedStartLineNumber + 1 };
    }
    const last = change.modifiedEndLineNumber - change.modifiedStartLineNumber;
    const at = line => change.modifiedStartLineNumber + Math.min(line - change.originalStartLineNumber, last);
    return { start: at(start), end: at(end) };
  }

  offerComment() {
    const target = this.widgets?.box || !this.canComment || this.isEditing ? null : this.selectionTarget();
    this.isRemovedOffered = Boolean(target?.isRemoved);
    if (!target) {
      return;
    }
    const node = document.createElement('div');
    node.className = 'commentWidget';
    // One row of choices: the widget itself is as narrow as the editor lets it be.
    const row = node.appendChild(document.createElement('div'));
    row.className = 'offerRow';
    const selected = this.selectedSpans();
    const reviewed = this.reviewSelected();
    if (reviewed.length) {
      this.actionButtons(row, null, false, reviewed);
    } else if (selected.length) {
      this.actionButtons(row, selected, false);
    }
    button(row, commentWords(this.agent, this.delivery).verb, () => this.openBox(target));
    if (target.isRemoved) {
      // The browser's selection in removed lines is lost to a press on the page: the buttons keep it.
      node.addEventListener('mousedown', event => event.preventDefault());
      const { change, zone } = this.removedSelection();
      const { BELOW } = monaco.editor.ContentWidgetPositionPreference;
      // In the change's bar's place: under its last line, or for lines removed alone, under the editor's zone of
      // them, where the widget under the line they stood after is moved down to.
      const lineNumber = Math.max(1, change.modifiedEndLineNumber || change.modifiedStartLineNumber);
      if (!(change.modifiedEndLineNumber > 0)) {
        const under = this.shown.getTopForLineNumber(lineNumber) + this.shown.getOption(monaco.editor.EditorOption.lineHeight);
        node.style.marginTop = `${parseFloat(zone.style.top) + parseFloat(zone.style.height) - under}px`;
      }
      this.addWidget('offer', node, { lineNumber, column: 1 }, true, [this.changes.indexOf(change)], [BELOW]);
      return;
    }
    const { lineNumber, column } = this.shown.getSelection().getPosition();
    this.addWidget('offer', node, { lineNumber, column }, true, this.barsUnder(lineNumber, target));
  }

  // Opens the box of a comment on target at its lines: threadBox()'s, under the words that say what it is on.
  // writing: what was typed in it before it was drawn anew (show()), the caret where it was; else what was
  // typed in a box on the same lines and not sent (unsent.js). writing.unsentId names its place there;
  // writing.isQuiet, a box opened again by the page, not by the user, leaves the keys where they are.
  openBox(target, writing) {
    this.dropWidget('offer');
    this.dropWidget('box');
    const file = this.handlers.fileOf?.();
    if (!writing) {
      const same = ['side', 'start', 'end', 'isFile', 'isRemoved'];
      const left = unsentList(entry => entry.kind === 'lines' && entry.file === file
        && same.every(name => Boolean(entry.target?.[name]) === Boolean(target[name]) && (typeof target[name] !== 'number' || entry.target[name] === target[name])))[0];
      writing = left ? { text: left.text, unsentId: left.id } : { text: '', unsentId: newUnsentId('lines') };
    }
    this.box = { target, writing };
    const node = document.createElement('div');
    node.className = 'commentWidget';
    const lines = target.start === target.end ? `line ${target.start}` : `lines ${target.start}–${target.end}`;
    const words = commentWords(this.agent, this.delivery, this.canAsk);
    // A PR's comment on lines no hunk of its diff has, or on the whole file, goes into the review's text
    // (the page's inTextWhy()): its box says so.
    const inText = this.handlers.inTextWhy?.(target);
    // On GitHub and on Gerrit, a suggested change: the lines as they read, to be edited into what they should
    // read. Each takes one on the newer text's lines alone, in a comment on them.
    const shown = this.shown.getModel();
    const canSuggest = Boolean(forgeOf(this.delivery)) && target.side === this.sides.right && !target.isFile && !target.isRemoved && !inText;
    const box = node.appendChild(threadBox(null, writing, {
      agent: this.agent,
      delivery: this.delivery,
      askDelivery: this.askDelivery,
      askSession: this.askSession,
      canAsk: this.canAsk,
      head: words.head(target.isFile ? 'the whole file' : `${target.isRemoved ? 'the removed ' : ''}${lines}`),
      placeholder: words.placeholder(target.isFile ? 'file' : 'change'),
      inText,
      suggested: canSuggest ? Array.from({ length: target.end - target.start + 1 }, (_, at) => shown.getLineContent(target.start + at)).join('\n') : undefined,
      // Kept as typed till sent: what it is on, and its lines as found again (placedTarget()).
      unsent: writing.unsentId && file ? {
        id: writing.unsentId,
        kind: 'lines',
        file,
        target: { side: target.side, start: target.start, end: target.end, anchor: target.anchor, quote: target.quote,
          ...(target.isFile ? { isFile: true } : {}), ...(target.isRemoved ? { isRemoved: true } : {}) },
        lines: target.isFile ? null : linesTarget(target.side, target.start, target.end, target.quote,
          line => (target.isRemoved ? this.editor.getOriginalEditor().getModel() : shown).getLineContent(line),
          (target.isRemoved ? this.editor.getOriginalEditor().getModel() : shown).getLineCount()),
        where: this.handlers.whereOf?.({ ...target, key: file }),
      } : undefined,
      // asked: {ask: true} where it is asked of the agent, not drafted for GitHub.
      send: (text, asked) => {
        // Removed lines are counted in the text they were removed from.
        const model = target.isRemoved ? this.editor.getOriginalEditor().getModel() : this.shown.getModel();
        this.handlers.comment({
          ...linesTarget(target.side, target.start, target.end, target.quote, line => model.getLineContent(line), model.getLineCount()),
          text,
          // Removed lines are not in the text shown: the comment stands at the line they followed.
          ...(target.isRemoved ? { anchor: target.anchor, anchorSide: this.sides.right } : {}),
          ...(target.isFile ? { isFile: true } : {}),
          ...asked,
        });
        this.dropWidget('box');
      },
      cancel: () => this.dropWidget('box'),
    }));
    // The editor must not take the box's keys and clicks for its own.
    for (const name of ['keydown', 'keyup', 'keypress', 'mousedown', 'pointerdown', 'wheel']) {
      box.addEventListener(name, event => event.stopPropagation());
    }
    // A comment on the whole file stands at its top, maybe far from where the view is.
    this.shown.revealLineInCenterIfOutsideViewport(target.anchor);
    const shownLines = target.side === this.sides.right && !target.isFile ? target : null;
    this.addWidget('box', node, { lineNumber: target.anchor, column: 1 }, false, this.barsUnder(target.anchor, shownLines));
    this.markUnsent();
    if (!writing.isQuiet) {
      focusLaidOut(box.querySelector('textarea'));
    }
  }

  // yields: the change bars the widget stands over, by their changes' places, hidden while it is open.
  addWidget(name, node, position, suppressMouseDown, yields = [], preference = null) {
    const { ABOVE, BELOW } = monaco.editor.ContentWidgetPositionPreference;
    const widget = {
      suppressMouseDown,
      yields,
      getId: () => `redpen.${name}`,
      getDomNode: () => node,
      getPosition: () => ({ position, preference: preference || [BELOW, ABOVE] }),
    };
    this.widgets = { ...this.widgets, [name]: widget };
    this.shown.addContentWidget(widget);
    this.drawYielded();
  }

  dropWidget(name) {
    const widget = this.widgets?.[name];
    if (widget) {
      this.shown.removeContentWidget(widget);
      this.widgets[name] = null;
      this.drawYielded();
      // The box's comment, closed and still unsent, is marked at its lines.
      if (name === 'box') {
        this.markUnsent();
      }
    }
  }

  // The change bars a widget at the line stands over: the one right under the line, and, given lines
  // ({start, end}) of the text shown, those of the changes in them, whose buttons the widget's take
  // the place of.
  barsUnder(line, lines) {
    return this.changes.flatMap((change, index) =>
      (change.modifiedEndLineNumber || change.modifiedStartLineNumber) === line || lines && spansWithin(change, lines.start, lines.end) ? [index] : []);
  }

  // Hides the change bars the open widgets stand over, keeping their room so the text stays put.
  drawYielded() {
    const yielded = new Set(Object.values(this.widgets || {}).flatMap(widget => widget?.yields || []));
    (this.bars || []).forEach((bar, index) => bar.classList.toggle('yielded', yielded.has(index)));
  }
}

// Suggest, in the box of a comment for GitHub: adds a suggested change to the comment being written
// (input), the lines it is on as they read (text), to be edited into what they should read.
export const suggestTitle = 'A suggested change: the lines as they read, to edit into what they should read';
export function addSuggestion(input, text) {
  input.value += `${input.value && !input.value.endsWith('\n') ? '\n' : ''}\`\`\`suggestion\n${text}\n\`\`\`\n`;
  input.focus();
}

// A button for act, held while an act that goes on after the click is under way (actOnClick()).
export function button(parent, label, act, kind) {
  const made = parent.appendChild(document.createElement('button'));
  made.textContent = label;
  made.className = kind || '';
  return actOnClick(made, act);
}

// What Before, Diff and After are called wherever a text is shown so: a rendered doc, by the file bar, and the
// lines a thread quotes, in its fold.
export const modeNames = { before: 'Before', diff: 'Diff', after: 'After' };

// A button for each of modes ({label, isOn, title, toggle}), pressed while its mode is on (pressMode()): modes of
// one choice among several stand in a .modes (actions.css), which makes them one control.
export function modeButtons(parent, modes) {
  return modes.map(({ label, isOn, title, toggle }) => {
    const made = button(parent, label, toggle, 'quiet');
    made.title = title;
    pressMode(made, isOn);
    return made;
  });
}

export function pressMode(made, isOn) {
  made.classList.toggle('chosen', isOn);
  made.setAttribute('aria-pressed', isOn);
}

// A change's button for an action and, close beside it, ↓: the same, then on to the next change, as Space
// does; under its lines in the source and under its block in a rendered doc alike (actions.css). act(isGoingOn)
// carries it out. key: the key that does, shown after the word with isKeyShown; title, what the button says
// it does, where more than its word; named, the action's word in ↓'s title, where the label says more; kind,
// the button's. Returns the two.
export function actionPair(parent, label, key, act, { title, named = label, isKeyShown = true, kind } = {}) {
  const made = button(parent, label, () => act(false), kind);
  made.title = title || `${label} (${key})`;
  const goingOn = button(parent, '↓', () => act(true), 'goOn');
  goingOn.title = `${named}, then on to the next change (Space)`;
  if (isKeyShown) {
    made.dataset.key = key;
    goingOn.dataset.key = 'Space';
  }
  return [made, goingOn];
}

// The button that opens the box of a comment on a change or on text, r its key: Revise, or a PR review's
// Comment (words: commentWords()).
export function commentButton(parent, words, title, open, kind) {
  const made = button(parent, words.verb, open, kind);
  made.dataset.key = 'r';
  made.title = title;
  return made;
}

// In a PR's or a CL's review, the way to lines among the change's files on its forge (forges.js): url(),
// where they are there, asked as the button is pressed.
export function forgeButton(parent, url, forge, title = `Open these lines among the ${forge.change}'s files on ${forge.name}`) {
  const made = button(parent, `${forge.name} ↗`, () => outside.open(url()));
  made.title = title;
  return made;
}

// The editor lays a widget out a frame or two after it is added, and until then its input cannot
// take the focus. The browser must not scroll the editor's own layers to the input: the editor
// scrolls itself. Calls focused() a frame after the input has the focus.
// Puts text in the model in one edit, of the stretch between what the two texts share at their start and at
// their end: the lines around it keep what stands on them.
function spliced(model, text) {
  const was = model.getValue();
  let start = 0;
  while (start < was.length && start < text.length && was[start] === text[start]) {
    start += 1;
  }
  let end = 0;
  while (end < was.length - start && end < text.length - start && was[was.length - 1 - end] === text[text.length - 1 - end]) {
    end += 1;
  }
  const range = monaco.Range.fromPositions(model.getPositionAt(start), model.getPositionAt(was.length - end));
  model.applyEdits([{ range, text: text.slice(start, text.length - end) }]);
}

function focusLaidOut(input, focused, triesLeft = 30) {
  input.focus({ preventScroll: true });
  if (document.activeElement === input) {
    requestAnimationFrame(() => focused?.());
  } else if (triesLeft > 0) {
    requestAnimationFrame(() => focusLaidOut(input, focused, triesLeft - 1));
  }
}

// A thread as its box: what was said, the oldest first (entrySaid(): a draft with its Edit and ✕), an answer
// with the way to the change the agent made in it, and what the user's last word waits for; then the reply being written, or
// Reply and Resolve, or for a thread from elsewhere its way there. A draft for elsewhere stands apart in it, a
// block of its own with what is done to it (draftCard()), and under it, set in, what was said of it with the
// agent, each word with its own Reply. With no thread, the box of a comment being
// written. writing: {text}, kept as typed while the box is drawn again; its field is left in writing.input,
// for the caller to focus. on: agent and delivery; isCurrent, the thread stepped to; send(text, asked), cancel() and
// reply(); uncomment(id), editComment(id, text) and redraw(), which draws the thread anew, for entrySaid();
// acceptDraft(id) and unacceptDraft(id), for draftCard(); on a PR review's page, canAsk, whether a session made it, and so can be
// asked: a new comment is then asked of the agent, a conversation with it that stays here (Ask, sent with
// asked {ask: true}), or drafted for GitHub (Draft for GitHub), and a conversation is turned into a draft
// by draftThread(id, answer), its text the agent's answer of that time, else its last, else the comment;
// resolve(id) and settle(id, resolved); open(change) and openable, the keys of the
// files the page can open; since, what became of the lines the thread quotes ({was, now, lines}, the page's
// sinceOf()), where they changed, and in a rendered doc quotedRender(thread, since), those lines as the doc shows
// them, for sinceFold(); replyDraft, the thread's draft of a reply, replyBox(), its box, drawn in
// this one, and isReplyWritten, whether something is being written in that; isNested, whether this is such a box. For a comment being written: its placeholder; inText, why a PR's would go into
// the review's text (the page's inTextWhy()), which the box then says; suggested, where the box offers
// Suggest, the lines it is on as they read; and head, the words over a box that stands apart, at its lines,
// which its ✕ closes, with no Cancel. unsent: the box's place ({id, kind, where, …}), where what is typed in it
// is kept till it is sent (unsent.js): Cancel, ✕ and Escape let it go, and Send once the server took it.
export function threadBox(thread, writing, on) {
  if (on.unsent && writing) {
    const { cancel } = on;
    on = { ...on, cancel: () => {
      dropUnsent(on.unsent.id);
      cancel();
    } };
    writing.unsent = on.unsent.id;
  }
  const box = document.createElement('div');
  box.className = on.head ? 'commentBox' : `thread${thread && on.isCurrent ? ' current' : ''}`;
  const forge = forgeOf(on.delivery);
  // Whose turn it is, by its edge and its ground (thread.css), and in a PR's or a CL's review by its chip too,
  // which says the next step: on its line where it is folded, on a draft's card, else on its first word.
  const { replyDraft } = on;
  const turn = thread && threadTurn(thread, replyDraft, on.agent);
  if (turn) {
    box.dataset.turn = turn.level;
  }
  if (on.head) {
    const head = box.appendChild(document.createElement('div'));
    head.className = 'head';
    head.append(Object.assign(document.createElement('span'), { className: 'place', textContent: on.head }), spring());
    button(head, '✕', on.cancel, 'quiet').title = 'Close';
  }
  // A conversation with the agent on a PR's or a CL's page: neither a draft for the forge nor the forge's own.
  const isConversation = Boolean(forge && thread && !thread.goesTo && !thread.origin);
  const conversationWhere = thread?.underRemovedDraft ? 'under a draft you removed' : `stays here, not sent to ${forge?.name}`;
  // What needs nothing here is one line until opened, stepped to or not: ‹ › land on the line, which says what
  // it is, and a click opens it, kept open through the redraws. What stays open is what waits on the user here:
  // the agent's draft to accept, a thread to resolve, an answer that came while the page was open, a draft no push
  // takes, which says why (leftWhy()).
  let body = box;
  let draftInto = box;
  const saidOf = (said, entry = said.entries[0]) => `${said.entries.length > 1 ? ` · ${said.entries.length} said` : ''}${said.asked?.length ? ` · ${said.asked.length} with ${on.agent}` : ''}`
    + ` · ${(entry.text || '').trim().split('\n')[0]}`;
  // A draft of the user's done with here (isDoneHere()), alone or as the reply of a thread: its chip, whose it
  // is, its first words, and Copy & open, which posts it from the line. It is sent with the review's others
  // (the bar's Copy text, Review, Push).
  const foldDraft = draftThread => {
    const fold = keptFold(box, 'readyFold', shownReady, thread.id);
    fold.line.append(turnChip(turn), ` ${draftTitle(draftThread).join('')}${saidOf(draftThread)}`);
    copyButton(fold.summary, draftThread, on.copy);
    return fold.folded;
  };
  const yourReply = replyDraft && !replyDraft.entries[0].draftedBy ? replyDraft : null;
  const isSettled = Boolean(thread?.isResolved && turn.level === 'done');
  if (yourReply) {
    // Answered by the user's own reply, still to post: the reply is the news, so it stands first, and the thread
    // it answers under it, one line that opens it.
    if (!writing && !on.isReplyWritten && isDoneHere(yourReply, thread.asked)) {
      body = foldDraft(yourReply);
    }
    body.appendChild(on.replyBox());
    if (writing) {
      shownEarlier.add(thread.id);
    }
    const earlier = keptFold(body, 'earlierFold', shownEarlier, thread.id);
    earlier.line.textContent = `Earlier thread${thread.isResolved ? `, resolved on ${thread.origin}` : ''} · ${whoSaid(thread.entries[0], on.agent)}${saidOf(thread)}`;
    body = earlier.folded;
  } else if (isSettled) {
    // Resolved there: who began it, how many words it has and its first. A reply written in it opens it, and it
    // stays open once the reply is sent, for the answer to come.
    if (writing) {
      shownSettled.add(thread.id);
    } else {
      const fold = keptFold(box, 'settledFold', shownSettled, thread.id);
      fold.line.append(turnChip(turn), ` on ${thread.origin} · ${whoSaid(thread.entries[0], on.agent)}${saidOf(thread)}`);
      body = fold.folded;
    }
  } else if (isConversation) {
    // Answered: how many words it has, the first of the last answer, and what is left to do with it, Reply and
    // Resolve. Open while the agent is waited for or a reply is written, and so it stays for the answer that comes
    // then: that one is read where it was asked. Opened, the line is its caption, and its foot has the buttons.
    if (writing || turn.level !== 'done') {
      shownTalks.add(thread.id);
    } else {
      // The click that opens the line shows all that was said, with no second fold in it (drawAll()).
      if (!shownTalks.has(thread.id)) {
        shownLong.add(thread.id);
      }
      const fold = keptFold(box, 'talkFold', shownTalks, thread.id);
      const words = (className, textContent) => Object.assign(document.createElement('span'), { className, textContent });
      fold.line.classList.add('caption');
      fold.line.append(turnChip(turn), ' ', words('talkWord', `Discussion with ${on.agent}`),
        words('gist', saidOf(thread, lastSaid(thread))), words('staysWhere', ` · ${conversationWhere}`));
      // On the line they do not open it as well.
      const onLine = (label, title, act) => {
        button(fold.summary, label, event => {
          event.preventDefault();
          return act();
        }, 'quiet').title = title;
      };
      onLine('Reply', `Reply to ${on.agent}`, on.reply);
      onLine('Resolve', resolveTitle, () => on.resolve(thread.id));
      body = fold.folded;
    }
  } else if (forge && thread?.goesTo && !writing && !on.isNested && isDoneHere(thread)) {
    draftInto = foldDraft(thread);
  }
  // What became of the lines it quotes, where they read otherwise now (on.since).
  if (thread && on.since) {
    body.appendChild(sinceFold(thread, on.since, on.quotedRender?.(thread, on.since)));
  }
  // A draft for elsewhere is its thread's one entry; what was asked of the agent about it, and its answers
  // (asked), are the discussion under it, which alone stays here: a part of the box of its own, said to be so.
  const draft = thread?.goesTo ? thread.entries[0] : null;
  const canReply = Boolean(draft && thread.canAsk && on.reply && !writing);
  // A PR's page: what is not a draft for GitHub nor GitHub's own is said with the agent, and goes its way
  // (on.askDelivery); a new comment is asked of it by default where it can be asked (on.canAsk).
  const isAsking = Boolean(forge) && !thread && on.canAsk;
  // A thread on the forge that takes a reply from here (a CL's on Gerrit): the reply is a draft for it, or,
  // asked of the agent, a discussion under the thread, which stays here.
  const isTheirs = Boolean(thread?.origin && thread.canReply);
  const talked = isConversation || isAsking ? on.askDelivery : on.delivery;
  let discussion = body;
  if (draft) {
    draftInto.appendChild(draftCard(thread, draft, { ...on, reply: canReply && on.reply }));
    if (thread.asked?.length || writing) {
      discussion = draftInto.appendChild(document.createElement('div'));
      discussion.className = 'discussion';
      const caption = `stays here, not sent to ${thread.goesTo}`;
      // The agent's draft accepted, as it reads or reworded (draft.accepted, when), what was said of it till then is folded under it,
      // a line that opens it; a reply being written, or a word said since, shows it open again.
      if (draft.accepted && !draft.draftedBy && !writing && thread.asked.every(entry => !(entry.time > draft.accepted))) {
        const fold = discussion.appendChild(document.createElement('details'));
        fold.open = shownDiscussions.has(thread.id);
        fold.addEventListener('toggle', () => shownDiscussions[fold.open ? 'add' : 'delete'](thread.id));
        const count = thread.asked.length;
        fold.appendChild(discussionCaption('summary', on.agent, `${count} message${count === 1 ? '' : 's'} · ${caption}`));
        discussion = fold.appendChild(document.createElement('div'));
        discussion.className = 'folded';
      } else {
        discussion.appendChild(discussionCaption('div', on.agent, caption));
      }
    }
  }
  // A conversation with the agent on a PR's page, said to be one, as the discussion under a draft is: one
  // asked under a draft deleted since, said to be so.
  // Folded, its line says so.
  if (isConversation && body === box) {
    box.appendChild(discussionCaption('div', on.agent, conversationWhere)).prepend(turnChip(turn), ' ');
  }
  const drawEntry = (entry, into = discussion) => {
    const row = into.appendChild(document.createElement('div'));
    row.className = `entry ${entry.by} ${entry.state || ''}`;
    const head = row.appendChild(document.createElement('div'));
    head.className = 'head';
    // A forge's thread with no draft of a reply says its own turn, on its first word; one with a draft, on that.
    if (forge && thread.origin && !replyDraft && body === box && entry === thread.entries[0]) {
      head.append(turnChip(turn));
    }
    // Who and when in one span: copied, one line.
    const said = head.appendChild(document.createElement('span'));
    const name = said.appendChild(document.createElement('b'));
    name.textContent = whoSaid(entry, on.agent);
    // An AI reviewer's comment (a CL's on Gerrit) says so by a chip after the name, which then drops its "(AI)".
    if (entry.isAi) {
      name.textContent = name.textContent.replace(/ \(AI\)$/, '');
      said.append(' ', Object.assign(document.createElement('span'), { className: 'aiChip', textContent: 'AI', title: 'An AI reviewer\'s comment' }));
    }
    said.append(` ${new Date(entry.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`);
    head.append(spring());
    entrySaid(row, head, entry, thread.quote, { uncomment: on.uncomment, save: on.editComment, redraw: on.redraw });
    leftWhy(row, entry);
    // The change the agent made in answer: a way to it, while the page lists its file.
    if (entry.change) {
      const { key, path, line } = entry.change;
      const name = `${path.slice(path.lastIndexOf('/') + 1)}${line ? `:${line}` : ''}`;
      const way = row.appendChild(document.createElement('div'));
      way.className = 'change';
      if (on.openable?.includes(key)) {
        button(way, `Changed ${name} →`, () => on.open(entry.change), 'quiet').title = path;
      } else {
        way.textContent = `Changed ${name}`;
      }
    }
    // An answer in a conversation on a PR's page is a draft for GitHub at a click, the conversation under it;
    // one under a thread on Gerrit, a draft of a reply in that thread. Under the answer, where its reading
    // ends, not in its head.
    if ((isConversation || isTheirs) && entry.by === 'claude' && on.draftThread) {
      const entryFoot = row.appendChild(document.createElement('div'));
      entryFoot.className = 'foot';
      entryFoot.append(spring());
      button(entryFoot, 'Draft this', () => on.draftThread(thread.id, entry.time), 'quiet')
        .title = isTheirs ? `Make this answer a draft of a reply in the thread on ${thread.origin}, ${on.agent}'s to accept or edit`
          : `Make this answer a draft for ${forge.name}, ${on.agent}'s to accept or edit; the conversation stays under it`;
    }
  };
  // A long thread shows its first word and its last two, the ones between folded to a line that names who
  // said them and opens them (shownLong); all of it while it is stepped to, or a reply is written in it.
  const drawAll = list => {
    const isFolded = list.length > 3 && !writing && !on.isCurrent && !shownLong.has(thread.id);
    if (!isFolded) {
      return list.forEach(entry => drawEntry(entry));
    }
    drawEntry(list[0]);
    const between = list.slice(1, -2);
    const who = [...new Set(between.map(entry => whoSaid(entry, on.agent)))].join(', ');
    const more = discussion.appendChild(document.createElement('button'));
    more.className = 'quiet moreSaid';
    more.textContent = `${between.length} more · ${who}`;
    more.title = 'Show every word of the thread';
    // Opened in place: the page's redraws draw nothing anew while the threads are as they were.
    more.addEventListener('click', () => {
      shownLong.add(thread.id);
      const opened = document.createDocumentFragment();
      between.forEach(entry => drawEntry(entry, opened));
      more.replaceWith(opened);
    });
    list.slice(-2).forEach(entry => drawEntry(entry));
  };
  drawAll(draft ? [] : thread?.entries || []);
  // What was said with the agent under a thread from elsewhere, apart from the thread's own words.
  if (thread?.origin && thread.asked?.length) {
    discussion = body.appendChild(document.createElement('div'));
    discussion.className = 'discussion';
    discussion.appendChild(discussionCaption('div', on.agent, `stays here, not sent to ${thread.origin}`));
  }
  drawAll(thread?.asked || []);
  const last = lastSaid(thread);
  // What is asked of the agent under a draft for elsewhere, or under a thread there, goes its own way (on.askDelivery).
  const isAsked = Boolean((draft || thread?.origin) && thread.asked?.length);
  const awaited = draft && !isAsked ? null
    : awaitedWords(on.agent, isAsked ? on.askDelivery : talked, isAsked || isConversation ? null : thread?.inText,
      isAsked || talked === on.askDelivery ? on.askSession : null)[last?.state];
  // An answer waited for stands where it will come; a draft for elsewhere awaits none, and says in its own
  // block what becomes of it (draftCard()).
  if (last?.by === 'user' && awaited) {
    const row = discussion.appendChild(document.createElement('div'));
    row.className = `entry claude awaited ${last.state}`;
    row.appendChild(document.createElement('div')).className = 'head';
    row.lastChild.appendChild(document.createElement('b')).textContent = on.agent;
    row.appendChild(Object.assign(document.createElement('div'), { className: 'said', textContent: awaited }));
  }
  const foot = document.createElement('div');
  foot.className = 'foot';
  if (writing) {
    const input = discussion.appendChild(document.createElement('textarea'));
    input.placeholder = isTheirs ? `Your reply in the thread on ${thread.origin}, a draft until you ${placeOf(thread).send} it${on.canAsk ? `; or what ${on.agent} should say in it, empty for ${on.agent} to draft it` : ''}`
      : isAsked ? `Reply to ${on.agent} about the draft`
        : draft ? `Ask ${on.agent} about the draft: to elaborate on it, to shorten or reword it`
          : thread ? `Reply to ${on.agent}` : isAsking ? `Ask ${on.agent} about it, or draft a comment for ${forge.name}` : on.placeholder;
    input.value = writing.text;
    // Drawn anew, the field has the caret, or the text selected, where the one it replaces had it.
    if (writing.input && writing.input.value === writing.text) {
      input.setSelectionRange(writing.input.selectionStart, writing.input.selectionEnd, writing.input.selectionDirection);
    }
    // Kept as typed, the first key on (unsent.js); the field says so, for the page's isWriting().
    const keep = () => on.unsent && keepUnsent(on.unsent, input.value);
    if (on.unsent) {
      input.dataset.unsent = on.unsent.id;
    }
    input.addEventListener('input', () => {
      writing.text = input.value;
      keep();
    });
    // Whether the field has the keys, for the box drawn anew: so while it does, and when it went with the
    // box (a rendered doc shown anew takes it away); not once the keys went elsewhere on the page.
    input.addEventListener('focus', () => {
      writing.hasKeys = true;
      writing.isQuiet = false;
    });
    input.addEventListener('blur', () => setTimeout(() => {
      if (input.isConnected && input.ownerDocument.activeElement !== input) {
        writing.hasKeys = false;
      }
    }));
    // In a thread on the forge the reply is a draft, Enter's, or asked of the agent to draft (Ask), with
    // what it should say, or nothing: then it drafts the reply as it sees fit.
    const askedDraft = `Draft the reply to this thread${thread?.origin ? ` on ${thread.origin}` : ''}.`;
    // Sent, what was kept of it goes once the server takes it (the page's posted()). Sent once: from the
    // first click, or Enter, till the server has answered, the box's buttons that send are held and send
    // nothing more, in the box drawn anew meanwhile too (writing.isSending); they come back where the
    // server refused it (on.send() resolves to whether it took it), for the user to send it again.
    // With nothing written there is nothing to send, but a reply asked of the agent: the note beside the
    // buttons says so till something is typed, and the field takes the keys.
    const goes = goesWords(on.agent, draft ? on.askDelivery : talked, isConversation || isAsking ? null : on.inText,
      draft || talked === on.askDelivery ? on.askSession : null);
    const goesNote = Object.assign(document.createElement('span'), { className: 'goesNote', textContent: goes });
    input.addEventListener('input', () => (goesNote.textContent = goes));
    const send = (asked = isAsking ? { ask: true } : {}) => {
      if (writing.isSending) {
        return;
      }
      if (!(input.value.trim() || (isTheirs && asked.ask))) {
        goesNote.textContent = 'Not sent: nothing is written yet';
        input.focus();
        return;
      }
      on.unsent && armSending(on.unsent.id);
      sendingIn(writing, true);
      Promise.resolve(on.send(input.value.trim() || askedDraft, asked))
        .then(isTaken => isTaken || sendingIn(writing, false), () => sendingIn(writing, false));
    };
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        send();
      } else if (event.key === 'Escape') {
        on.cancel();
      }
    });
    // Where the comment goes, a note of its own (.goesNote): where the row has no room for it beside the
    // buttons, it takes a line of its own over them, not a narrow column between.
    foot.append(goesNote, spring());
    if (typeof on.suggested === 'string') {
      button(foot, 'Suggest', () => {
        addSuggestion(input, on.suggested);
        writing.text = input.value;
        keep();
      }, 'quiet').title = suggestTitle;
    }
    if (!on.head) {
      button(foot, 'Cancel', on.cancel, 'quiet');
    }
    const sendButtons = [];
    // Beside Ask, the comment drafted for GitHub, as a PR's page with no one to ask makes every one.
    if (isAsking) {
      const drafting = button(foot, `Draft for ${forge.name}`, () => send({}), 'quiet');
      drafting.title = goesWords(on.agent, on.delivery, on.inText);
      sendButtons.push(drafting);
    }
    // In a thread on the forge: the agent asked to draft the reply, beside the draft Enter saves.
    if (isTheirs && on.canAsk) {
      const asking = button(foot, `Ask ${on.agent}`, () => send({ ask: true }), 'quiet');
      asking.title = `Ask ${on.agent} to draft the reply, as what you wrote says, or as it sees fit with nothing written: the draft is yours to accept, edit or post`;
      sendButtons.push(asking);
    }
    sendButtons.push(button(foot, isTheirs ? 'Save draft'
      : isAsked ? 'Add reply' : draft ? `Ask ${on.agent}` : thread ? 'Add reply' : isAsking ? `Ask ${on.agent}`
        : commentWords(on.agent, on.delivery).verb, () => send(), 'main'));
    writing.sendButtons = sendButtons;
    sendingIn(writing, Boolean(writing.isSending));
    writing.input = input;
  } else if (thread.origin) {
    elsewhereFoot(foot, thread, on.settle);
    // A thread that takes a reply from here: a draft for the forge, which shows after the thread, written or
    // drafted by the agent from the same box; one at a time, so none while the thread has one (replied).
    if (isTheirs && on.reply && !thread.replied) {
      button(foot, 'Reply', on.reply, 'quiet').title = `Write a reply, a draft to ${placeOf(thread).send} on ${thread.origin}${on.canAsk ? `, or ask ${on.agent} to draft it` : ''}`;
    }
  } else {
    // A conversation on a PR's page, turned into a draft for GitHub: the agent's last answer, else the comment.
    if (isConversation && on.draftThread) {
      const hasAnswer = thread.entries.some(entry => entry.by === 'claude');
      button(foot, `Draft for ${forge.name}`, () => on.draftThread(thread.id), 'quiet').title = hasAnswer
        ? `Make ${on.agent}'s last answer a draft for ${forge.name}, to accept or edit; the conversation stays under it`
        : `Make your comment a draft for ${forge.name}; the conversation stays under it`;
    }
    // The discussion under a draft takes a reply at its end, under its last word, where the reading ends
    // and the box will stand: not in each word's head, a scroll back from the end of a long answer.
    if (canReply && thread.asked?.length) {
      button(foot, 'Reply', on.reply, 'quiet').title = `Reply to ${on.agent} about the draft`;
    }
    if (!draft && thread.entries.some(entry => entry.state !== 'draft')) {
      button(foot, 'Reply', on.reply, 'quiet');
      button(foot, 'Resolve', () => on.resolve(thread.id), 'quiet').title = resolveTitle;
    }
  }
  if (foot.childNodes.length) {
    discussion.appendChild(foot);
  }
  // The agent's draft of a reply, a box of its own in it, at its end: read after what it answers.
  if (on.replyBox && !yourReply) {
    body.appendChild(on.replyBox());
  }
  return box;
}

// Whether a box being written (threadBox()'s writing) is sending what it says: its buttons that send, as the
// box is drawn now, held while it is (heldButton()).
function sendingIn(writing, isSending) {
  writing.isSending = isSending;
  writing.sendButtons?.forEach(made => heldButton(made, isSending));
}

// Whose turn a comment is and its next step, by which it is drawn wherever it shows: its box, its line and edge in
// the margin, its icon in a doc, its row in the Comments drawer and the header's tally. replyDraft: its draft of a
// reply, whose turn is the thread's. {level, label, title, count}: level, by which it is coloured (thread.css):
// 'needs', it waits on the user here; 'waits', nothing is left to do with it here, but it is not over: the user's to
// send, or the agent's to answer; 'done', over. label, its chip's words (turnChip()), title, the longer ones, and
// count, its words in the tally, none where it is not counted. What a comment is (a draft, a thread of the forge's, a
// discussion) is said in words alone: a colour of its own said nothing of what to do with it.
export function threadTurn(thread, replyDraft, agent) {
  const draftThread = thread.goesTo ? thread : replyDraft;
  const draft = draftThread?.entries[0];
  // Asked, and not answered yet: a question about a draft counts since the draft was made or accepted, as the
  // ask it was made for is answered by it.
  const since = draft ? draft.accepted || draft.time : '';
  const isAwaited = [thread, replyDraft].some(said => said && (said.asked?.length || !(said.goesTo || said.origin))
    && lastSaid(said).by === 'user' && !(lastSaid(said).time <= since));
  if (isAwaited) {
    return { level: 'waits', label: `Waits for ${agent}`, title: `Asked of ${agent}, which has not answered yet`, count: 'waiting' };
  }
  if (draft?.draftedBy) {
    return { level: 'needs', label: 'To accept', count: 'to accept',
      title: `${draft.draftedBy}'s until you accept it: ${draftThread.replyTo ? 'it settles no thread here, and ' : ''}it does not go to ${draftThread.goesTo} with your others` };
  }
  if (draft?.left) {
    return { level: 'needs', label: 'To redo', title: `Not pushed: ${draft.left}`, count: 'to redo' };
  }
  if (draft) {
    const place = placeOf(draftThread);
    return draft.state === 'pushed' ? { level: 'waits', label: `Pending on ${draftThread.goesTo}`, title: place?.pushed?.(draftThread.inText) || '', count: 'pending' }
      : { level: 'waits', label: 'To post', title: place?.readyTitle || '', count: 'to post' };
  }
  if (thread.origin) {
    return thread.isResolved ? { level: 'done', label: 'Resolved', title: `Resolved on ${thread.origin}` }
      : thread.canSettle ? { level: 'needs', label: 'To resolve', title: `Still open on ${thread.origin}`, count: 'to resolve' }
        : { level: 'waits', label: `On ${thread.origin}`, title: `Whether it is resolved on ${thread.origin} is not known here` };
  }
  return { level: 'done', label: 'Answered', title: `${agent} answered last`, count: 'answered' };
}

// A turn's words as a chip: filled where it waits on the user, outlined where it is on its way, plain where it is
// over (thread.css), so that it is told without its colour too.
export function turnChip({ level, label, title }) {
  return Object.assign(document.createElement('span'), { className: `turn ${level}`, textContent: label, title });
}

// Whether a draft of the user's for a forge (its thread) is done with here: to send there or pending on it, not
// being reworded, and with nothing said of it with the agent since it became theirs, in its own thread or in the
// one it answers (asked).
function isDoneHere(thread, asked = []) {
  const draft = thread.entries[0];
  return ['draft', 'pushed'].includes(draft.state) && !draft.draftedBy && !draft.left && draftEdit.id !== draft.id
    && [...(thread.asked || []), ...asked].every(entry => !(entry.time > (draft.accepted || draft.time)));
}

// A draft for a forge in words, [whose, the rest]: whom it answers and what that does to the thread, else where it goes.
export function draftTitle(thread) {
  const { draftedBy } = thread.entries[0];
  const whose = draftedBy ? `${draftedBy}'s` : 'Your';
  return thread.replyTo ? [`${whose} reply`, `${thread.replyToAuthor ? ` to ${placeOf(thread)?.who(thread.replyToAuthor) || thread.replyToAuthor}` : ''}${settlesWords(thread)}`]
    : [`${whose} draft`, ` for ${thread.goesTo}`];
}

// A fold of a thread's box, in into: {summary, line, folded}, its line, the words on it, and what it holds, both to
// fill. Open where shown has the thread's id, which it keeps as it is opened and closed, through the redraws.
function keptFold(into, name, shown, id) {
  const fold = into.appendChild(document.createElement('details'));
  fold.className = name;
  fold.open = shown.has(id);
  fold.addEventListener('toggle', () => shown[fold.open ? 'add' : 'delete'](id));
  const summary = fold.appendChild(document.createElement('summary'));
  const line = summary.appendChild(document.createElement('span'));
  const folded = fold.appendChild(document.createElement('div'));
  folded.className = 'folded';
  return { summary, line, folded };
}

// A draft's (its thread's) own Copy, the one button of it wherever the draft shows: its card, the line it folds to,
// its row in the Comments drawer (isShort: its tooltip alone says what it opens). It copies the draft and opens where
// it is pasted on the forge (copy(thread), the page's copyDraft()). The agent's, still to accept, is accepted by it, as
// its label says: who posts it takes it as theirs. Returns the button; none for a draft on the forge already.
export function copyButton(into, thread, copy, isShort = false) {
  const { state, draftedBy } = thread.entries[0];
  if (state !== 'draft') {
    return null;
  }
  const opens = thread.lineUrl ? ` & open${isShort ? '' : ` on ${thread.goesTo}`} ↗` : '';
  const copying = button(into, `${draftedBy ? `Accept${opens ? ',' : ' &'} copy` : 'Copy'}${opens}`, event => {
    event.preventDefault();
    return copy(thread);
  }, 'quiet');
  copying.title = `${draftedBy ? `${acceptWords(thread)}, copy it` : 'Copy the comment as written'}${opens ? `, and open ${thread.replyTo ? 'the thread it answers' : 'its lines'}` : ''}, to paste on ${thread.goesTo}`;
  return copying;
}

// What accepting the agent's draft (its thread) does.
function acceptWords(thread) {
  return `Make it yours, as it reads${thread.settles === true ? ', and the thread resolved here with it' : ''}`;
}

// A discussion with the agent's caption: its words in the discussion's colour, then the rest, what becomes of
// it; tag, div or a fold's summary.
function discussionCaption(tag, agent, rest) {
  const caption = document.createElement(tag);
  caption.className = 'caption';
  caption.append(Object.assign(document.createElement('span'), { className: 'talkWord', textContent: `Discussion with ${agent}` }), ` · ${rest}`);
  return caption;
}

// What Resolve does, at a thread's foot and on the line a conversation folds to.
const resolveTitle = 'Take the thread off the page';

// The drafts for elsewhere whose folded discussion the user opened, by their threads' ids: open through the
// redraws.
const shownDiscussions = new Set();
// And the threads resolved elsewhere that the user opened.
const shownSettled = new Set();
// And your drafts folded as done with here (isDoneHere()) that the user opened, each by its own id, or by that of
// the thread it answers, which is folded with it.
const shownReady = new Set();
// And the answered conversations with the agent that the user opened, or that the page drew as they waited for it.
const shownTalks = new Set();
// And the threads the user opened under their own reply.
const shownEarlier = new Set();
// And the long threads, and the long words, the user opened whole: by thread id, by entry id.
const shownLong = new Set();
const shownWhole = new Set();
// And how the lines each thread quotes are shown where they changed (sinceFold()), where the user chose
// another way than Diff: thread id to before, diff or after.
const sinceModes = new Map();

// Whether a thread is a draft of a reply to another of threads, and so stands in that thread's box
// (threadBox()'s on.replyBox), not apart: stepped to, counted and placed as that thread.
export function isNestedReply(thread, threads) {
  return Boolean(thread.replyTo && threads.some(other => other.id === thread.replyTo));
}

// Opens a thread's fold, its draft of a reply to be seen (id, the thread's).
export function openFolded(id) {
  shownReady.add(id);
}

// A draft for elsewhere (a PR review's comment for GitHub) as a block of its own in its thread: whose draft
// it is and where it goes, its ✕, and its text, or the box it is reworded in (entrySaid()); then its own
// foot, what is done to it. Its head starts with its turn (threadTurn()): To accept, while it is the agent's, to
// accept or reword; To post, once it is the user's, accepted or their own;
// Pending, pushed to the forge and waiting there. Posted, which the forge's own comments tell, it is no draft:
// the thread has it as its own. What is done: Accept, on the agent's, which makes it the user's as it reads
// (on.acceptDraft(id)), and only then resolves its thread here, where it says it does; Unaccept, on one accepted so,
// which makes it the agent's again (on.unacceptDraft(id)); Edit, which rewords it; Ask, which opens a reply under it that asks the
// agent about it (on.reply, where the agent can be asked and no reply is being written); Copy, its text to
// paste there (copyButton()), while it is not there; and the way to it there, or to its lines there. on:
// threadBox()'s.
function draftCard(thread, draft, on) {
  const card = document.createElement('div');
  card.className = `draftCard ${draft.state}`;
  const head = card.appendChild(document.createElement('div'));
  head.className = 'head';
  // Whose turn it is first: the longer words, what becomes of it, show on hover.
  head.append(turnChip(threadTurn(thread, null, on.agent)));
  // One the agent made for the user (review.py --draft) is theirs to post, and says whose it is.
  // Whose, whom it answers and when in one span: copied, one line.
  const said = head.appendChild(document.createElement('span'));
  const time = new Date(draft.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  // One of the agent's not accepted yet resolves nothing: it is a draft that would.
  const isUnaccepted = Boolean(draft.draftedBy);
  const isResolving = thread.resolves === true && !isUnaccepted;
  const [whose, what] = draftTitle(thread);
  said.appendChild(document.createElement('b')).textContent = whose;
  said.append(`${what} · ${time}`);
  head.append(spring());
  entrySaid(card, head, draft, thread.quote, { uncomment: on.uncomment, save: on.editComment, redraw: on.redraw, isEditApart: true });
  leftWhy(card, draft);
  // While it is reworded, its box has Save and Cancel, and nothing else is done to it.
  if (draftEdit.id === draft.id) {
    return card;
  }
  const foot = card.appendChild(document.createElement('div'));
  foot.className = 'foot';
  foot.append(spring());
  if (isUnaccepted && on.acceptDraft) {
    button(foot, thread.settles === true ? 'Accept & resolve' : 'Accept', () => on.acceptDraft(draft.id), 'main').title
      = `${acceptWords(thread)}: then it is yours to post`;
  }
  // Accepted, Accept's place has the way back, while it is a draft here alone; a reply that resolves has Reopen (below).
  if (draft.accepted && draft.state === 'draft' && !isResolving && on.unacceptDraft) {
    button(foot, 'Unaccept', () => {
      // It was opened to be put back: accepted again, it folds as any does.
      [thread.id, thread.replyTo].forEach(id => shownReady.delete(id));
      return on.unacceptDraft(draft.id);
    }, 'quiet').title = `Take the accept back: ${on.agent}'s again, to accept, and left out of what you copy or push to ${thread.goesTo}. Its text stays as it reads, your edits too`;
  }
  // A reply where a reply resolves its thread (a CL's on Gerrit) resolves it or not, as Gerrit's Resolved
  // says: an open one has Resolve; a resolving one is done with, so it has no Edit nor Ask, only Reopen,
  // which takes a quick reply (Ack, Done) away and leaves a written one open (on.setResolves(id, resolved)).
  // The agent's to accept that would resolve it can be left to answer alone, still to accept.
  if (isResolving) {
    const isQuick = placeOf(thread)?.quickReplies.includes(draft.text?.trim());
    button(foot, 'Reopen', () => (isQuick ? on.uncomment(draft.id) : on.setResolves?.(draft.id, false)), 'quiet').title = isQuick
      ? `Take "${draft.text.trim()}" away: the thread is open again` : 'Leave the thread open: the reply stays, a draft to edit';
  } else {
    if (thread.resolves === true) {
      button(foot, thread.settles === true ? 'Leave open' : 'Reopen', () => on.setResolves?.(draft.id, false), 'quiet')
        .title = 'Have the reply leave the thread open: it stays a draft to accept';
    } else if (thread.resolves === false) {
      button(foot, 'Resolve', () => on.setResolves?.(draft.id, true), 'quiet')
        .title = `${isUnaccepted ? 'Accept the reply as it reads, and resolve' : 'Resolve'} the thread with it: post it on ${thread.goesTo} with Resolved ticked`;
    }
    button(foot, 'Edit', () => startEdit(draft, on.redraw), 'quiet').title = 'Reword the comment';
  }
  if (on.reply && !isResolving) {
    button(foot, `Ask ${on.agent}`, on.reply, 'quiet').title = `Ask ${on.agent} about the draft, under it: to elaborate on it, to shorten or reword it`;
  }
  // Posted by hand, one at a time: Copy & open copies it and opens where it is pasted on the forge. redpen
  // posts nothing itself, and nothing here marks it posted: the forge's comments say so, read again.
  const copying = copyButton(foot, thread, on.copy);
  // The way there, but where Copy & open goes there already and does no more than copy: the agent's, which it
  // accepts too, has its own, to look there first.
  if (thread.url || (thread.lineUrl && (!copying || isUnaccepted))) {
    const way = foot.appendChild(remoteWay({ ...thread, url: thread.url || thread.lineUrl }));
    if (!thread.url) {
      way.querySelector('a').title = thread.replyTo ? `The thread it answers on ${thread.goesTo}`
        : `Its lines among the ${forgeOf(on.delivery)?.change}'s files on ${thread.goesTo}`;
    }
  }
  return card;
}

const sinceTitles = {
  before: 'Before: the lines as they were when the comment was made',
  diff: 'Diff: what changed in the lines, what went and then what came, each marked',
  after: 'After: the lines as they are now',
};

// What became of the lines a thread quotes (was, now: the page's sinceOf()), in a fold that is open: the two
// word by word (Diff), or either as it reads, nothing marked (Before, After), which is how to read them where
// they share too little to stand in one text, as when what was commented on is gone and other lines stand in its place.
// The switch, the file bar's of a rendered doc, is on the fold's line; a click on it changes the text alone, so
// the button pressed keeps the focus. In a rendered doc the lines stand as the doc shows them, not as its source:
// render, {views, made}, views having an element for each way of showing them ({before, diff, after}), null till
// the server has rendered them, which made waits for. Till then, and where a way has none (the lines render as
// nothing, or it cannot be told what as), the source's lines stand. Where nothing tells what they were rewritten
// as (isAstray), Diff has them struck out alone, as deleted ones, and After says so.
function sinceFold(thread, { was, now, isAstray }, render) {
  const fold = document.createElement('details');
  fold.className = 'since';
  fold.open = true;
  const summary = fold.appendChild(document.createElement('summary'));
  summary.appendChild(document.createElement('span')).textContent = thread.origin ? 'Changed since the comment' : 'Changed since your comment';
  const names = Object.keys(modeNames);
  const chosen = () => sinceModes.get(thread.id) || 'diff';
  const drawn = () => render?.views?.[chosen()]?.cloneNode(true)
    || (chosen() === 'diff' ? wordsDiff(was, now) : plainLines(chosen() === 'before' ? was : now, isAstray));
  const modes = summary.appendChild(document.createElement('span'));
  modes.className = 'modes';
  const buttons = modeButtons(modes, names.map(name => ({
    label: modeNames[name],
    isOn: name === chosen(),
    title: sinceTitles[name],
    toggle: event => {
      // The fold's line opens and closes it at a click; its switch does not.
      event.preventDefault();
      sinceModes.set(thread.id, name);
      buttons.forEach((made, index) => pressMode(made, names[index] === name));
      fold.lastChild.replaceWith(drawn());
    },
  })));
  fold.appendChild(drawn());
  if (render && !render.views) {
    render.made.then(() => render.views && fold.lastChild.replaceWith(drawn()));
  }
  return fold;
}

// Lines of the source as they read; where there are none or they were left blank, that they are gone, or that
// nothing tells where they are (isAstray).
function plainLines(text, isAstray) {
  const shown = document.createElement('div');
  shown.className = 'text';
  shown.classList.toggle('none', !text.trim());
  shown.textContent = text.trim() ? text
    : isAstray ? 'The lines were rewritten, and nothing tells where they are now' : 'The lines are gone, with nothing in their place';
  return shown;
}

// Two texts word by word, as one: the words as the second has them, with its spaces and line ends; where
// they differ, the first's words struck out and then the second's marked, a phrase replaced reading as one
// and not word against word. Texts too long to compare so stand one under the other.
function wordsDiff(was, now) {
  const shown = document.createElement('div');
  shown.className = 'text';
  // Each word with the space after it; they are compared by the words alone.
  const [a, b] = [was, now].map(text => text.split(/(?<=\s)(?=\S)/).filter(Boolean));
  const piece = (tag, text) => text && shown.appendChild(Object.assign(document.createElement(tag), { textContent: text }));
  if (a.length * b.length > 2_000_000) {
    piece('del', was);
    shown.append('\n');
    piece('ins', now);
    return shown;
  }
  const [x, y] = [a, b].map(words => words.map(word => word.trim()));
  // The longest run of words the two share, by its lengths from each place on.
  const shared = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) {
    for (let j = y.length - 1; j >= 0; j--) {
      shared[i][j] = x[i] === y[j] ? shared[i + 1][j + 1] + 1 : Math.max(shared[i + 1][j], shared[i][j + 1]);
    }
  }
  let [i, j] = [0, 0];
  let [gone, come] = [[], []];
  // What went, on one line, then what came, as it reads; the space after them is the second text's.
  const settle = () => {
    if (!gone.length && !come.length) {
      return;
    }
    piece('del', gone.join(' '));
    if (gone.length && come.length) {
      shown.append(' ');
    }
    const end = come.length ? come.at(-1).match(/\s*$/)[0] : gone.length ? ' ' : '';
    piece('ins', come.join('').slice(0, come.join('').length - (come.length ? end.length : 0)));
    shown.append(end);
    [gone, come] = [[], []];
  };
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) {
      settle();
      shown.append(b[j]);
      [i, j] = [i + 1, j + 1];
    } else if (j < y.length && (i === x.length || shared[i][j + 1] >= shared[i + 1][j])) {
      come.push(b[j++]);
    } else {
      gone.push(x[i++]);
    }
  }
  settle();
  return shown;
}

// Who said an entry of a thread: the agent, a GitHub user by their login, a Gerrit or a Google Docs user by
// their name, or the user.
export function whoSaid(entry, agent) {
  // A draft the agent made for the user (review.py --draft) is theirs to post, and says whose it is.
  return entry.by === 'claude' ? agent : forges[entry.by] ? forges[entry.by].who(entry.author)
    : entry.draftedBy ? `${entry.draftedBy}'s draft` : 'You';
}

// A way from a thread from elsewhere to where it is (a PR's on GitHub, a Google Doc's), or from a draft for
// it to where it waits there: its link, opened in a new tab, and whether it is outdated there, and what
// else is said of it (note: what a push does to its text; a CL's thread on Gerrit, whether it is resolved,
// and the patch set or the file it is on where the review shows neither).
export function remoteWay(thread) {
  const way = document.createElement('span');
  way.className = 'remote';
  const tag = [thread.isOutdated && 'outdated', thread.note].filter(Boolean).join(' · ');
  if (tag) {
    way.append(Object.assign(document.createElement('span'), { className: 'state', textContent: tag }), ' ');
  }
  const link = way.appendChild(document.createElement('a'));
  link.textContent = `Open ${placeOf(thread)?.at || 'on'} ${thread.origin || thread.goesTo} ↗`;
  link.href = /^https:\/\//.test(thread.url || '') ? thread.url : '#';
  link.target = '_blank';
  link.rel = 'noopener';
  return way;
}

// A long word (said, its drawing in row) shows its first eight lines or so, a fade over where it is cut,
// and Show all under it, which opens it whole (shownWhole, by its id, through the redraws). Long, as it
// is laid out: one that fits shows neither the fade nor Show all, measured again as its width changes.
function capped(row, said, id) {
  if (shownWhole.has(id)) {
    return;
  }
  said.classList.add('capped');
  const more = row.appendChild(document.createElement('button'));
  more.className = 'quiet showAll';
  more.textContent = 'Show all';
  const fit = new ResizeObserver(() => {
    const isCut = said.scrollHeight > said.clientHeight + 1;
    said.classList.toggle('fits', !isCut);
    more.hidden = !isCut;
  });
  fit.observe(said);
  more.addEventListener('click', () => {
    shownWhole.add(id);
    fit.disconnect();
    said.classList.remove('capped', 'fits');
    more.remove();
  });
}

// What a draft of a reply does to the thread it answers, where it resolves or reopens it (thread.settles).
const settlesWords = thread => ({ true: ' that resolves the thread', false: ' that reopens the thread' }[thread.settles] || '');

// A thread's foot where it is from elsewhere (a PR's on GitHub, a CL's on Gerrit, a Google Doc's): a way to
// the thread there, where it has one; and, where it can be resolved from here (canSettle), what does it, as its
// place says (settling() in forges.js), each asked for by settle(id, resolved, word): on GitHub Resolve, done at
// the click; on Gerrit, where a reply resolves its thread, its quick replies, Ack and Done, each drafted.
export function elsewhereFoot(foot, thread, settle) {
  if (thread.url || thread.lineUrl) {
    foot.appendChild(remoteWay({ ...thread, url: thread.url || thread.lineUrl }));
  }
  for (const { label, title, resolved, word } of thread.canSettle ? placeOf(thread).settling(thread) : []) {
    button(foot, label, () => settle(thread.id, resolved, word), 'quiet').title = title;
  }
}

// What was said last in a thread: its last entry, or under a draft for elsewhere the last of what was asked
// of the agent about it and answered, if anything was.
const lastSaid = thread => (thread?.asked?.length ? thread.asked : thread?.entries)?.at(-1);

// Opens a draft for rewording (draftEdit), every drawing of its thread drawn anew (redraw()): opening for as
// long as the redraw takes, so that every drawing sees it (the source's, under a rendered doc, and the doc's
// own), and the one in sight takes the keys.
function startEdit(entry, redraw) {
  Object.assign(draftEdit, { id: entry.id, text: unsentOf(`edit:${entry.id}`)?.text ?? entry.text, isOpening: true });
  redraw();
  draftEdit.isOpening = false;
}

// The draft being reworded on the page, one at a time: its id and its text as typed so far, kept through
// the redraws; none, with no id.
export const draftEdit = { id: null, text: '' };

// What an entry of a thread says, in its row, and a draft's own buttons in the row's head: Edit, for one
// of the user's the agent has not yet, or a PR's, which a push after it updates on GitHub; ✕, for one not
// sent or pushed. While it is reworded (draftEdit) its text is in a box, with Save and Cancel. quote: the
// lines its thread is on; on: uncomment(id), save(id, text), redraw(), which draws the thread anew, and
// isEditApart, its Edit standing elsewhere (a draft for GitHub's, at its own block's foot: draftCard()).
export function entrySaid(row, head, entry, quote, on) {
  const canEdit = entry.by === 'user' && (entry.state === 'draft' || entry.state === 'pushed');
  if (!canEdit || draftEdit.id !== entry.id) {
    if (canEdit && !on.isEditApart) {
      button(head, 'Edit', () => startEdit(entry, on.redraw), 'quiet').title = 'Reword the comment';
    }
    if (entry.state === 'draft') {
      button(head, '✕', () => on.uncomment(entry.id), 'quiet').title = 'Delete the comment';
    }
    capped(row, row.appendChild(marked(entry.text, quote)), entry.id);
    return;
  }
  const input = row.appendChild(document.createElement('textarea'));
  input.value = draftEdit.text;
  // Kept as reworded till saved (unsent.js), unless it reads as the draft does.
  const unsent = { id: `edit:${entry.id}`, kind: 'edit', comment: entry.id };
  input.dataset.unsent = unsent.id;
  input.addEventListener('input', () => {
    draftEdit.text = input.value;
    keepUnsent(unsent, input.value === entry.text ? '' : input.value);
  });
  const save = () => input.value.trim() && (armSending(unsent.id), on.save(entry.id, input.value));
  const cancel = () => {
    dropUnsent(unsent.id);
    draftEdit.id = null;
    on.redraw();
  };
  const foot = row.appendChild(document.createElement('div'));
  foot.className = 'foot';
  foot.append(spring());
  button(foot, 'Cancel', cancel, 'quiet');
  const saveButton = button(foot, 'Save', save, 'main');
  // Enter is Save's click: held while the server has the text (actOnClick()), it saves it once.
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      saveButton.click();
    } else if (event.key === 'Escape') {
      cancel();
    }
  });
  // The box takes the keys as it opens, and again when drawn anew while it had them; only where it is in
  // sight: a thread of the file's is drawn in the source too, which a rendered doc covers.
  const wasTyping = document.activeElement?.dataset?.draft === entry.id;
  input.dataset.draft = entry.id;
  if (draftEdit.isOpening || wasTyping) {
    requestAnimationFrame(() => {
      const box = input.getBoundingClientRect();
      if (box.width && document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2) === input) {
        input.focus();
      }
    });
  }
}

// Why a push left a draft out, under it.
export function leftWhy(row, entry) {
  if (entry.left) {
    row.appendChild(Object.assign(document.createElement('div'), { className: 'left', textContent: `Not pushed: ${entry.left}` }));
  }
}

// What was said, drawn from the little Markdown it may hold: fenced code, lists, `code`, **bold**
// and links to the web; a ```suggestion block as GitHub shows a suggested change, the lines it replaces
// (quote, the lines its comment is on) and its own. Everything else stays as typed.
export function marked(text, quote) {
  const said = document.createElement('div');
  said.className = 'said';
  const lines = text.split('\n');
  const listed = /^\s*(?:[-*]|\d+[.)])\s+/;
  let paragraph = [];
  const close = () => {
    if (paragraph.length) {
      said.appendChild(document.createElement('p')).append(...inlined(paragraph.join('\n')));
      paragraph = [];
    }
  };
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (line.trimStart().startsWith('```')) {
      close();
      const end = lines.findIndex((other, at) => at > index && other.trimStart().startsWith('```'));
      const last = end < 0 ? lines.length : end;
      const block = lines.slice(index + 1, last).join('\n');
      if (line.trim() === '```suggestion') {
        said.appendChild(suggested(quote, block));
      } else {
        said.appendChild(document.createElement('pre')).textContent = block;
      }
      index = last;
    } else if (listed.test(line)) {
      close();
      const isNumbered = text => /^\s*\d/.test(text);
      const list = said.appendChild(document.createElement(isNumbered(line) ? 'ol' : 'ul'));
      for (; index < lines.length; index++) {
        const isItem = listed.test(lines[index]);
        if (isItem ? isNumbered(lines[index]) !== isNumbered(line) : !/^\s+\S/.test(lines[index])) {
          break;
        }
        if (isItem) {
          list.appendChild(document.createElement('li')).append(...inlined(lines[index].replace(listed, '')));
        } else {
          list.lastChild.append('\n', ...inlined(lines[index].trim()));
        }
      }
      index--;
    } else if (!line.trim()) {
      close();
    } else {
      paragraph.push(line);
    }
  }
  close();
  return said;
}

// A suggested change: its caption, the lines it replaces where they are known, and its own.
function suggested(quote, block) {
  const node = document.createElement('div');
  node.className = 'suggested';
  node.appendChild(Object.assign(document.createElement('div'), { className: 'caption', textContent: 'Suggested change' }));
  if (quote) {
    node.appendChild(Object.assign(document.createElement('pre'), { className: 'removed', textContent: quote.replace(/\n$/, '') }));
  }
  node.appendChild(Object.assign(document.createElement('pre'), { className: 'added', textContent: block }));
  return node;
}

// A line's `code`, **bold** and [links](https://…) as nodes, the rest as text.
function inlined(text) {
  const nodes = [];
  const marks = /`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g;
  let from = 0;
  for (const found of text.matchAll(marks)) {
    nodes.push(text.slice(from, found.index));
    const [, code, bold, label, address] = found;
    const node = document.createElement(code ? 'code' : bold ? 'b' : 'a');
    node.textContent = code || bold || label;
    if (address) {
      node.href = address;
      node.target = '_blank';
      node.rel = 'noopener';
    }
    nodes.push(node);
    from = found.index + found[0].length;
  }
  nodes.push(text.slice(from));
  return nodes.filter(Boolean);
}

function spring() {
  const made = document.createElement('span');
  made.className = 'spring';
  return made;
}

// A change's first and last line in the text shown; removed lines alone count as the line they
// stand after.
function firstLineOf(change) {
  return Math.max(1, change.modifiedStartLineNumber);
}

function lastLineOf(change) {
  return Math.max(firstLineOf(change), change.modifiedEndLineNumber);
}

// The line a thread's zone stands after, the thread's last line at: within a change with a bar (spans, [first,
// last] each), the change's last, so the change's lines stay together with its bar, Accept, right under them, and
// the thread under the bar; one on the first line of a change rewritten longer would else part its lines, and
// push the bar out of view.
function zoneLineOf(line, spans) {
  const span = spans.find(([first, last]) => first <= line && line <= last);
  return span ? span[1] : line;
}

function holds(change, line) {
  return firstLineOf(change) <= line && line <= lastLineOf(change);
}

// A change as the strip takes it (CodeStrip's show()): its lines shown and, but with the diff hidden, those removed,
// which the editor shows after the line before them; hidden, lines removed alone stand at that line. isAccepted: its marks are faded.
function stripPart(change, isDiffHidden, isAccepted) {
  const isAnyLeft = change.modifiedEndLineNumber > 0;
  const isAnyRemoved = change.originalEndLineNumber > 0 && !isDiffHidden;
  const hasLines = isAnyLeft || isDiffHidden;
  return {
    isAccepted,
    start: hasLines ? firstLineOf(change) : 0,
    end: hasLines ? lastLineOf(change) : 0,
    removedAfter: isAnyLeft ? change.modifiedStartLineNumber - 1 : change.modifiedStartLineNumber,
    removedCount: isAnyRemoved ? change.originalEndLineNumber - change.originalStartLineNumber + 1 : 0,
  };
}

// A change's mark in the margin, with the diff hidden: a bar beside its lines, green for added ones
// and blue for changed ones, or, for lines removed alone, a red notch where they were; faded and thinner for one
// accepted already.
function marginMark(change, isAccepted) {
  const { Left } = monaco.editor.OverviewRulerLane;
  const accepted = isAccepted ? ' acceptedMark' : '';
  if (!(change.modifiedEndLineNumber > 0)) {
    const isAtTop = change.modifiedStartLineNumber < 1;
    const line = Math.max(1, change.modifiedStartLineNumber);
    return {
      range: new monaco.Range(line, 1, line, 1),
      options: { linesDecorationsClassName: `removedMark${isAtTop ? ' atTop' : ''}${accepted}`, overviewRuler: { color: rulerColor('removed'), position: Left } },
    };
  }
  const isAdded = !(change.originalEndLineNumber > 0);
  return {
    range: new monaco.Range(change.modifiedStartLineNumber, 1, change.modifiedEndLineNumber, 1),
    options: {
      isWholeLine: true,
      linesDecorationsClassName: `${isAdded ? 'addedMark' : 'changedMark'}${accepted}`,
      overviewRuler: { color: rulerColor(isAdded ? 'added' : 'changed'), position: Left },
    },
  };
}

function linesOf(model, start, end) {
  return model.getValueInRange(new monaco.Range(start, 1, end, model.getLineMaxColumn(end)));
}

function languageOf(path) {
  const name = path.slice(path.lastIndexOf('/') + 1);
  const ending = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
  const known = monaco.languages.getLanguages().find(language => language.extensions?.includes(`.${ending}`));
  return languageByName[name] || languageByEnding[ending] || known?.id || 'plaintext';
}
