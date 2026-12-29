// The strip beside the code, and beside a doc shown rendered: the whole file from top to bottom, the marks of its
// changes and comments, and the gray box, the part on screen.
//
// To scale, the screen in a file of thousands of lines is as low as one change's mark, and a box made taller by
// itself has the marks of changes out of sight in it. So the file is not to scale here: the box is a magnifying
// glass over it. The part on screen takes the box's height, at least boxHeightLeast; what is above it and what is
// below share the rest. Both the box and the marks are placed by that one mapping, so a mark is in the box just
// when its change is on screen. Of the marks only those in the box move with a scroll, from its one end to the
// other: one above or below it stands still. A file short enough for the box to be that tall to scale is to scale.
//
// Drawn here, over the editor's own strips, or the frame's scrollbar, and in their place (page.css and rendered.css
// hide those): the comments' marks and what else the editor marks on its scrollbar at the left, then what was
// removed, then what was added.
const boxHeightLeast = 32;
const markHeightLeast = 3;
const markGapLeast = 2;
// How much of its colour the mark of a change accepted already keeps.
const acceptedShare = 0.35;

// The tokens (base/tokens.css) a mark takes its colour from, by its kind, 'redpen.added' say: a change's, or a
// comment's, whose turn it is (threadTurn() in editor.js).
export const markTokens = { added: '--added', removed: '--removed', changed: '--changed', needs: '--needs', waits: '--waits', done: '--dim' };

const scrollbarWidth = 14;
const laneWidth = 15;
const stripWidth = scrollbarWidth + 2 * laneWidth;
// What of the strip's width a mark takes, [left, width]: on the scrollbar's, by the editor's lane for it
// (OverviewRulerLane; a comment's is the center one, 2) or all of it, and beside that.
const scrollbarLanes = { 1: [1, 4], 2: [5, 5], 4: [10, 4] };
const scrollbarLane = [1, scrollbarWidth - 1];
const removedLane = [scrollbarWidth, laneWidth];
const addedLane = [scrollbarWidth + laneWidth, laneWidth];
const changeLane = [scrollbarWidth, 2 * laneWidth];

// The strip itself, one beside either. What it is beside says how far it is scrolled (scrollTop()), scrolls
// (scrollTo(top), and turn(event) as the wheel does), and has its marks besides the changes' (marks(), each {top,
// bottom, color, lane, isAccepted}, its place in the content).
class Strip {
  // root: the node it stands in, at the right edge.
  constructor(root) {
    this.colors = new Map();
    this.scale = stripScale(0, 0, []);
    this.node = root.appendChild(document.createElement('div'));
    this.node.className = 'changeStrip';
    this.node.style.width = `${stripWidth}px`;
    this.box = this.node.appendChild(document.createElement('div'));
    this.box.className = 'screenBox';
    this.canvas = this.node.appendChild(document.createElement('canvas'));
    this.node.addEventListener('pointerdown', event => this.grab(event));
    this.node.addEventListener('wheel', event => this.turn(event), { passive: false });
  }

  // Places the changes, in order, in a content contentHeight tall with viewHeight of it on screen: {removed, added},
  // where what each removed and added stands, {top, bottom} or null, and {top, bottom} of both; isAccepted:
  // accepted already, its marks faded.
  place(contentHeight, viewHeight, parts) {
    this.parts = parts;
    this.scale = stripScale(contentHeight, viewHeight, parts);
    this.draw();
  }

  changeMarks() {
    return this.parts.flatMap(({ removed, added, isAccepted }) => [
      removed && { ...removed, color: 'redpen.removed', lane: removedLane, isAccepted },
      added && { ...added, color: 'redpen.added', lane: addedLane, isAccepted },
    ].filter(Boolean));
  }

  // The theme changed: its colours are read anew.
  recolor() {
    this.colors.clear();
    this.draw();
  }

  draw() {
    const height = this.scale.viewHeight;
    if (!this.parts || !height) {
      return;
    }
    // Two edges at one place are drawn at one place: all are rounded to the screen's pixels alike.
    const ratio = window.devicePixelRatio;
    const rounded = value => Math.round(value * ratio) / ratio;
    const scrollTop = Math.min(this.scrollTop(), this.scale.scrollHeight);
    const boxTop = rounded(boxTopAt(this.scale, scrollTop));
    this.node.style.height = `${height}px`;
    this.box.style.top = `${boxTop}px`;
    this.box.style.height = `${rounded(boxTopAt(this.scale, scrollTop) + this.scale.boxHeight) - boxTop}px`;
    const [canvasWidth, canvasHeight] = [Math.round(stripWidth * ratio), Math.round(height * ratio)];
    if (this.canvas.width !== canvasWidth || this.canvas.height !== canvasHeight) {
      Object.assign(this.canvas, { width: canvasWidth, height: canvasHeight });
      Object.assign(this.canvas.style, { width: `${stripWidth}px`, height: `${height}px` });
    }
    const context = this.canvas.getContext('2d');
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, stripWidth, height);
    for (const { top, bottom, color, lane: [left, across], isAccepted } of [...this.marks(), ...this.changeMarks()]) {
      const mark = markInStrip(this.scale, scrollTop, { top, bottom });
      const markTop = rounded(mark.top);
      context.globalAlpha = isAccepted ? acceptedShare : 1;
      context.fillStyle = this.colorAt(color);
      context.fillRect(left, markTop, across, rounded(mark.bottom) - markTop);
    }
  }

  // A mark's colour, {id} of the theme or a colour itself, as the canvas takes it.
  colorAt(color) {
    const id = color.id || color;
    if (!this.colors.has(id)) {
      const token = markTokens[id.replace(/^redpen\./, '')];
      this.colors.set(id, (token ? getComputedStyle(this.node).getPropertyValue(token).trim() : this.colorOf?.(id)) || id);
    }
    return this.colors.get(id);
  }

  // The box pressed is dragged from where it was taken. A press beside it brings what is there to the middle of the
  // screen first, a mark's own lines where it is on a mark, and the box, now under the pointer, is dragged on.
  grab(event) {
    if (event.button !== 0) {
      return;
    }
    event.preventDefault();
    const pointed = ({ clientY }) => clientY - this.node.getBoundingClientRect().top;
    const at = pointed(event);
    const boxTop = () => boxTopAt(this.scale, this.scrollTop());
    if (at < boxTop() || at > boxTop() + this.scale.boxHeight) {
      this.scrollTo(this.pointedPlace(at) - this.scale.viewHeight / 2);
    }
    const held = at - boxTop();
    const drag = moved => this.scrollTo(scrollTopAt(this.scale, pointed(moved) - held));
    const drop = () => {
      this.node.classList.remove('isDragged');
      this.node.removeEventListener('pointermove', drag);
    };
    this.node.setPointerCapture(event.pointerId);
    this.node.classList.add('isDragged');
    this.node.addEventListener('pointermove', drag);
    this.node.addEventListener('lostpointercapture', drop, { once: true });
  }

  // The place in the content pointed at in the strip: in the change whose mark is there, drawn taller than it is.
  pointedPlace(at) {
    const scrollTop = this.scrollTop();
    const place = placeInContent(this.scale, scrollTop, at);
    const marked = this.parts.filter(part => {
      const { top, bottom } = markInStrip(this.scale, scrollTop, part);
      return top - 1 <= at && at <= bottom + 1;
    });
    const nearest = marked.map(({ top, bottom }) => Math.max(top, Math.min(place, bottom)))
      .sort((one, other) => Math.abs(one - place) - Math.abs(other - place))[0];
    return nearest ?? place;
  }
}

// Beside a doc shown rendered (rendered.js), in its frame, whose page says where the changes and the comments stand.
export class DocStrip extends Strip {
  constructor(frame) {
    super(frame.parentElement);
    this.frame = frame;
    this.comments = [];
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.recolor());
  }

  // changes: as place() takes them; comments: {top, bottom, level} each, whose turn it is.
  show(changes, comments) {
    this.comments = comments;
    const { innerHeight, document: { documentElement } } = this.frame.contentWindow;
    this.place(documentElement.scrollHeight, innerHeight, changes);
  }

  marks() {
    return this.comments.map(({ top, bottom, level }) => ({ top, bottom, color: `redpen.${level}`, lane: scrollbarLanes[2] }));
  }

  scrollTop() {
    return this.frame.contentWindow.scrollY;
  }

  scrollTo(top) {
    this.frame.contentWindow.scrollTo(0, top);
  }

  turn(event) {
    event.preventDefault();
    this.frame.contentWindow.scrollBy(0, event.deltaY);
  }
}

// Beside the code, in its editor.
export class CodeStrip extends Strip {
  // editor: the editor whose file the strip is of; root: the node its strips stand in, at the right edge;
  // colorOf(id): a theme colour's value.
  constructor(editor, root, colorOf) {
    super(root);
    this.editor = editor;
    this.colorOf = colorOf;
    this.changes = [];
    this.acceptedStarts = new Set();
    this.decorations = [];
    editor.onDidScrollChange(event => (event.scrollHeightChanged ? this.measure() : this.draw()));
    editor.onDidLayoutChange(() => this.measure());
    editor.onDidChangeViewZones(() => this.measure());
    editor.onDidChangeModel(() => this.show([]));
    editor.onDidChangeModelDecorations(() => this.readDecorations());
    editor.onDidChangeCursorPosition(() => this.draw());
  }

  // The file's changes, in order: {start, end}, the lines shown it has, none for lines removed alone;
  // {removedAfter, removedCount}, the line its removed lines are shown after, 0 for the top, and how many are.
  // isAccepted: accepted already, its marks faded.
  // isMarkedElsewhere: the editor's decorations mark them, and the strip is told of them for their room alone.
  show(changes, isMarkedElsewhere = false) {
    this.changes = changes;
    this.acceptedStarts = new Set(changes.filter(({ isAccepted }) => isAccepted).map(({ start }) => start));
    this.isMarkedElsewhere = isMarkedElsewhere;
    this.measure();
    this.readDecorations();
  }

  readDecorations() {
    const found = this.editor.getModel()?.getOverviewRulerDecorations() || [];
    this.decorations = found.filter(({ options }) => options.overviewRuler?.color && options.overviewRuler.position);
    this.draw();
  }

  // Where the changes stand in the content and the scale that follows from it: anew when either moves, a zone added
  // or the pane resized, say. A scroll changes neither.
  measure() {
    if (!this.editor.getModel()) {
      return;
    }
    const lineHeight = this.editor.getOption(monaco.editor.EditorOption.lineHeight);
    const lineCount = this.editor.getModel().getLineCount();
    // A change found in the text before may be past the end of the one shown now, until it is compared.
    const topOf = line => this.editor.getTopForLineNumber(Math.min(line, lineCount));
    const parts = this.changes.map(({ start, end, removedAfter, removedCount, isAccepted }) => {
      const added = start ? { top: topOf(start), bottom: topOf(end) + lineHeight } : null;
      const removedTop = removedAfter ? topOf(removedAfter) + lineHeight : 0;
      const removed = removedCount ? { top: removedTop, bottom: removedTop + removedCount * lineHeight } : null;
      return { isAccepted, added, removed, top: (removed || added).top, bottom: (added || removed).bottom };
    });
    this.place(this.editor.getScrollHeight(), this.editor.getLayoutInfo().height, parts);
  }

  draw() {
    if (this.editor.getModel()) {
      super.draw();
    }
  }

  changeMarks() {
    return this.isMarkedElsewhere ? [] : super.changeMarks();
  }

  // The cursor's line, and what the editor's decorations mark.
  marks() {
    const lineHeight = this.editor.getOption(monaco.editor.EditorOption.lineHeight);
    const lines = (start, end) => ({ top: this.editor.getTopForLineNumber(start), bottom: this.editor.getTopForLineNumber(end) + lineHeight });
    const cursor = this.editor.getPosition();
    const marks = cursor ? [{ ...lines(cursor.lineNumber, cursor.lineNumber), color: 'redpen.done', lane: scrollbarLane }] : [];
    for (const { range, options: { overviewRuler: { color, position } } } of this.decorations) {
      // Gone since they were read, as while the file is typed in: the cursor moves before they are read anew.
      if (!range) {
        continue;
      }
      // The changes' own, with the diff hidden, take the width the lines removed and added have else.
      const isChange = this.isMarkedElsewhere && position === monaco.editor.OverviewRulerLane.Left;
      marks.push({
        ...lines(range.startLineNumber, range.endLineNumber),
        color,
        lane: isChange ? changeLane : scrollbarLanes[position] || scrollbarLane,
        isAccepted: isChange && this.acceptedStarts.has(range.startLineNumber),
      });
    }
    return marks;
  }

  scrollTop() {
    return this.editor.getScrollTop();
  }

  scrollTo(top) {
    this.editor.setScrollTop(top);
  }

  turn(event) {
    this.editor.delegateScrollFromMouseWheelEvent(event);
  }
}

// The scale of the strip for a file contentHeight tall with viewHeight of it on screen, the strip as tall as the
// view: boxHeight, and points, [scroll top, the box's top] each, the box's place by the scroll, straight between
// them. Changes ({top, bottom} in the content, in order) nearer than their marks need get more of the strip, as
// far as half of it goes, taken from the stretches between; but never more than the box magnifies by, so that a
// screen scrolled moves the box by its own height at most, but for the file's first lines and its last.
export function stripScale(contentHeight, viewHeight, changes) {
  const scrollHeight = Math.max(0, contentHeight - viewHeight);
  if (!scrollHeight || viewHeight <= 0) {
    return { boxHeight: viewHeight, viewHeight, scrollHeight: 0, points: [[0, 0]] };
  }
  const boxHeight = Math.max(viewHeight * viewHeight / contentHeight, Math.min(boxHeightLeast, viewHeight / 3));
  const room = viewHeight - boxHeight;
  const even = room / scrollHeight;
  const steepest = boxHeight / viewHeight;
  // What a stretch between two changes needs, as strip per content: below the box the marks start at their
  // changes' tops, above it they end at their bottoms.
  const above = [];
  const below = [];
  for (let index = 1; index < changes.length; index += 1) {
    const [change, next] = [changes[index - 1], changes[index]];
    above.push(stretch(change.bottom, isTall(next, even) ? next.top : next.bottom, isTall(next, even)));
    below.push(stretch(isTall(change, even) ? change.bottom - viewHeight : change.top - viewHeight, next.top - viewHeight, isTall(change, even)));
  }
  const needs = [above, below].map(stretches => stretches.filter(({ start, end, need }) => end > start && need > even));
  // Above a box that has just left the first change, and below one that has not reached the last, there is a mark's
  // room, however near to the file's end the change is.
  const [first, last] = [changes[0], changes[changes.length - 1]];
  const endRoom = Math.min(markHeightLeast, room / 4);
  const [firstEnd, lastStart] = changes.length ? [first.bottom, last.top - viewHeight] : [0, scrollHeight];
  const cuts = [...new Set([0, scrollHeight, ...needs.flat().flatMap(({ start, end }) => [start, end]), firstEnd, lastStart])]
    .filter(at => at >= 0 && at <= scrollHeight).sort((one, other) => one - other);
  const nexts = [0, 0];
  const parts = cuts.slice(1).map((end, index) => {
    const start = cuts[index];
    const need = Math.max(0, ...needs.map((stretches, side) => {
      while (stretches[nexts[side]]?.end <= start) {
        nexts[side] += 1;
      }
      const at = stretches[nexts[side]];
      return at && at.start <= start ? Math.min(at.need, steepest) : 0;
    }));
    const endNeed = Math.max(end <= firstEnd ? endRoom / firstEnd : 0, start >= lastStart ? endRoom / (scrollHeight - lastStart) : 0);
    return { length: end - start, need, endNeed };
  });
  // The rest of the file gives way down to half its even share; short of that, the needs do.
  const taken = (rest, share) => parts.reduce((sum, { length, need, endNeed }) => sum + length * Math.max(rest, need * share, endNeed), 0);
  const isRoomy = taken(even / 2, 1) <= room;
  const found = isRoomy ? solved(rest => taken(rest, 1), even / 2, even, room) : solved(share => taken(even / 2, share), 0, 1, room);
  const [rest, share] = isRoomy ? [found, 1] : [even / 2, found];
  let boxTop = 0;
  const points = [[0, 0], ...parts.map(({ length, need, endNeed }, index) => {
    boxTop += length * Math.max(rest, need * share, endNeed);
    return [cuts[index + 1], boxTop];
  })];
  points[points.length - 1][1] = room;
  return { boxHeight, viewHeight, scrollHeight, points };
}

// The box's top with the view scrolled to scrollTop, and the scroll top that puts it at boxTop.
export const boxTopAt = (scale, scrollTop) => between(scale.points, 0, 1, scrollTop);
export const scrollTopAt = (scale, boxTop) => between(scale.points, 1, 0, boxTop);

// Where a place in the content stands in the strip, with the view scrolled to scrollTop.
export function placeInStrip(scale, scrollTop, at) {
  const { boxHeight, viewHeight } = scale;
  if (at <= scrollTop) {
    return boxTopAt(scale, at);
  }
  return at >= scrollTop + viewHeight ? boxTopAt(scale, at - viewHeight) + boxHeight
    : boxTopAt(scale, scrollTop) + (at - scrollTop) / viewHeight * boxHeight;
}

// The place in the content that stands at a place in the strip.
export function placeInContent(scale, scrollTop, at) {
  const { boxHeight, viewHeight } = scale;
  const boxTop = boxTopAt(scale, scrollTop);
  if (at < boxTop) {
    return scrollTopAt(scale, at);
  }
  return at > boxTop + boxHeight ? scrollTopAt(scale, at - boxHeight) + viewHeight
    : scrollTop + (at - boxTop) / boxHeight * viewHeight;
}

// The mark, {top, bottom} in the strip, of the part {top, bottom} of the content. One lower than markHeightLeast is
// made so on the side that keeps it out of the box while the part is out of sight and in it while it is in sight:
// up from its place above the box, down from it below, and from the one to the other on the way through.
export function markInStrip(scale, scrollTop, { top, bottom }) {
  const [start, end] = [placeInStrip(scale, scrollTop, top), placeInStrip(scale, scrollTop, bottom)];
  const missing = markHeightLeast - (end - start);
  if (missing <= 0) {
    return { top: start, bottom: end };
  }
  const height = Math.max(1, bottom - top);
  const viewBottom = scrollTop + scale.viewHeight;
  const within = value => Math.max(0, Math.min(value, 1));
  const passedTop = within((scrollTop - top) / height);
  const passedBottom = within((bottom - viewBottom) / height);
  const upward = passedTop || (passedBottom ? 1 - passedBottom : within((top - scrollTop) / Math.max(1, scale.viewHeight - height)));
  const marked = Math.max(0, Math.min(start - missing * upward, scale.viewHeight - markHeightLeast));
  return { top: marked, bottom: marked + markHeightLeast };
}

// Whether a change's mark is taller than the least, on the file's even scale.
function isTall({ top, bottom }, even) {
  return (bottom - top) * even >= markHeightLeast;
}

// A stretch of the content and what it needs of the strip, per content: a gap, and the mark beside it where that is
// not drawn tall by itself.
function stretch(start, end, isGapAlone) {
  return { start, end, need: (markGapLeast + (isGapAlone ? 0 : markHeightLeast)) / (end - start) };
}

// Where rising(), which rises from low to high, reaches wanted.
function solved(rising, low, high, wanted) {
  for (let step = 0; step < 40; step += 1) {
    const middle = (low + high) / 2;
    [low, high] = rising(middle) < wanted ? [middle, high] : [low, middle];
  }
  return low;
}

// The points' coordinate to at the coordinate from, straight between two of them, held at the ends.
function between(points, from, to, at) {
  let [low, high] = [0, points.length - 1];
  if (at <= points[low][from]) {
    return points[low][to];
  }
  if (at >= points[high][from]) {
    return points[high][to];
  }
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    [low, high] = points[middle][from] <= at ? [middle, high] : [low, middle];
  }
  const [start, end] = [points[low], points[high]];
  return start[to] + (at - start[from]) / (end[from] - start[from]) * (end[to] - start[to]);
}
