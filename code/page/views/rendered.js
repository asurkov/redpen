// The rendered view: a Markdown file, or a ReSpec spec's, rendered and diffed block by block
// (RenderedView, ../rendered.js), drawn over the code view, which keeps the file. The doc has two ends,
// whatever the page's tab: the file before the review, and as it is now. Diff marks what changed between
// them, each change as far as its review is (the server's states): one to review in its colours, one
// accepted settled, read as the doc does now; Before and After show either end as it reads, nothing
// marked. A change's actions take the lines of the source it comes from, as the server placed them
// (accept, unaccept), and stand under it in the doc; a comment from the doc goes on lines of a side, with
// their quote; its threads stand at their changes or at the blocks shown unchanged their lines are in,
// under the doc with its Revise box. A change of a spec's other file opens there by its key ({change});
// a thread on that file's lines stands in the doc all the same, whichever of the spec's files it is open by.
import { RenderedView, renderedSpecs } from '../rendered.js';
import { actionPair, button, commentButton, commentWords, draftEdit, githubButton, isNestedReply, lastSaid } from '../editor.js';
import { forgeOf } from '../forges.js';
import { linesTarget, placed, wordsLines } from '../places.js';
import { byId, span } from '../ui.js';
import { newUnsentId, unsentList } from '../unsent.js';

// What the page gives the view (see createRenderedView()): its state, and what it does for the view.
let shell, state, renderedView;
let asked, queued, posted, toast, show, act, refresh, threadBox, threadLines, shortened, workRoot;
// What the doc shows: its changes marked (diff), or one of its two ends as it reads, nothing marked
// (before, after); kept from file to file till the page loads again. A place named (a line, a thread, an
// overview's place, a change) is the diff's: going there shows the changes again. And since: what changed
// since the text accepted, marked, which a change edited after its accept asks for; it lasts while the
// file has such changes and stays open.
let mode = 'diff';
const modeNames = { before: 'Before', diff: 'Diff', after: 'After' };
// The two texts each mode asks the server for, and the one whose blocks the doc then shows.
const modeSides = { before: ['orig', 'orig'], diff: ['orig', 'disk'], after: ['disk', 'disk'], since: ['base', 'disk'] };
const modeTitles = {
  before: 'Before: the doc as it was before the review, nothing marked (b)',
  diff: 'Diff: the doc with its changes marked, those to review in colour, those accepted a bar in the margin (d)',
  after: 'After: the doc as it is now, nothing marked, to read it whole (d)',
  since: 'Since: what changed in the doc since the text you accepted, marked; Diff shows the whole changes again (d)',
};
// The lines of the file (first, last) of the change that asked for what changed since its accept: the
// change of those lines is the current one there.
let sinceLines = null;
// On the doc page, which has no tabs: whether the accepted changes show their diffs too, and n and p stop
// at them.
let areAcceptedOpen = false;
// The blocks the last diff showed unchanged, by their first lines in the two texts ({key, byDisk, byOrig}):
// how a place in one end is found in the other.
let pairs = null;
// The change that was current as the diff gave way to an end, by its key: current again once back.
let leftChange = null;
// A spec's other files the doc's changes are of, each as its own render places them (its /rendered) and with
// its texts (its /file): {path: {key, path, signature, opened, lines}}; homesOf() reads them. What is done to
// such a change is done in its file, from the doc it shows in, whichever of the spec's files that is by.
// What was current when the panel of threads under the doc was closed (currentAt()): closed till something
// else is current, a thread is stepped to, or a comment's icon is clicked; null while it is open.
let shutAt = null;
// The accepted change, by its key, that reads plain though it is the current one: the one just accepted
// from the doc, or one whose diff its toolbar's Hide diff put away. Null where the current one shows its diff,
// as one picked by a click does; another change made current is so no more.
let plainKey = null;
// Where the doc stood as it gave way to the source ({key, top}: its file, and how far down it was), till a
// doc is drawn again: a doc shown again at a thread it cannot place stands there.
let leftAt = null;
let homes = {};
let homesLoading = null;

export const renderedFileView = {
  name: 'rendered',
  label: 'Rendered',
  icon: 'rendered',
  title: 'Rendered: show the file rendered, its changes marked on the text; off, its source, line by line (v)',
  // Offered in the file bar's switch, over the code view; kept per kind of page, and on on the doc page
  // until turned off there.
  isChoice: true,
  over: 'code',
  kept: { review: 'redpenRendered', docs: 'redpenRenderedDocs' },
  isDefaultIn: { docs: true },
  isFor: file => isRenderableFile(file),
  rank: ctx => (ctx.isShown && isRenderableFile(ctx.file) ? 2 : 0),
  show: (ctx, place) => drawRendered(ctx.key, place),
  hide: () => showRendered(false),
  go: direction => renderedView.go(direction),
  get current() {
    return renderedView.current;
  },
  goTo: index => renderedView.goTo(index),
  takeKey(key, event) {
    if (event.repeat) {
      return;
    }
    if (key === 'a' || key === ' ') {
      // On the lines of the source the current rendered change comes from.
      actRendered(key === ' ');
    } else if (key === 'r') {
      openRenderedBox();
    } else if (key === 'd') {
      // The diff shown, or the doc clean.
      showMode(mode === 'diff' ? 'after' : 'diff');
    } else if (key === 'b') {
      showMode(mode === 'before' ? 'diff' : 'before');
    }
  },
  reviseFile: target => openRenderedBox(target),
  focusThread: thread => (focusThread(thread), true),
  // Before, Diff, After: the doc as it was, with its changes marked, or as it is now; and Since, while the
  // doc shows what changed since the accepted text.
  modes: (ctx, place) => Object.entries({ ...modeNames, ...(modeFor(place, ctx.key) === 'since' ? { since: 'Since' } : {}) }).map(([name, label]) => ({
    label,
    isOn: mode === name,
    title: modeTitles[name],
    toggle: () => showMode(name),
  })),
  showMode: name => showMode(name),
  // On the doc page, for its ⋯: the accepted changes shown with their diffs, or settled again.
  more: () => {
    const accepted = mode === 'diff' && state.rendered?.lines ? counted().accepted : 0;
    return !accepted ? [] : [{
      label: areAcceptedOpen ? 'Settle the accepted changes' : 'Show the accepted changes',
      note: `${accepted}`,
      title: areAcceptedOpen ? 'The accepted changes show their diffs, and n and p stop at them: settle them again'
        : 'The accepted changes read as the doc does now, a bar in the margin: show their diffs, and step through them too',
      act: () => {
        areAcceptedOpen = !areAcceptedOpen;
        drawRenderedBar();
      },
    }];
  },
  redraw: () => drawRenderedBar(),
  shownSide: () => shownSide(),
  // How many of the doc's changes wait and how many are accepted; none known in an end, or before the doc
  // is drawn.
  get counts() {
    return mode === 'diff' && state.rendered?.lines ? counted() : null;
  },
  // A file shown rendered opens rendered again, at its first change: a line would show its source.
  topLine: () => null,
  // The file's line at the place the reader is in the doc, where Edit begins (startEdit() in page.js): the text
  // selected, else the current change if it is in sight, else the first block in sight. None in Before, whose
  // lines are not the file's, or where the server placed no blocks.
  lineInSight() {
    const placedBlocks = state.rendered?.blocks;
    const blocks = placedBlocks && shownSide() === 'disk' ? renderedView.shownBlocks() : [];
    if (!blocks.length || blocks.length !== placedBlocks.length) {
      return undefined;
    }
    const height = renderedView.frame.contentWindow.innerHeight;
    const lines = placedBlocks.filter((at, index) => {
      const { top, bottom } = blocks[index].getBoundingClientRect();
      return at && bottom > 0 && top < height;
    });
    const change = renderedChange()?.placed;
    const current = change?.elsewhere ? null : change?.right;
    const isInSight = current && lines.some(([first, last]) => first <= current[1] && current[0] <= last);
    return selectedLines()?.[0] ?? (isInSight ? current[0] : lines[0]?.[0]);
  },
  // Whether a thread is above what is in sight of the doc: all it is marked on ends over the frame's top.
  // Not said (undefined) of one the doc does not mark, or marks on what is folded away alone.
  isThreadBehind(thread) {
    const mark = threadMarks().find(other => other.id === thread.id);
    const drawn = (mark?.elements || []).filter(element => element.getClientRects().length);
    return drawn.length ? drawn.every(element => element.getBoundingClientRect().bottom <= 0) : undefined;
  },
  async afterAct() {
    // The change acted on stays where it was, in its new state: on to the next one n stops at.
    if (!renderedView.go('next') && state.files.length > 1) {
      await shell.stepNow('next');
    }
  },
  get frame() {
    return renderedView.frame;
  },
};

// The view, given the page's shell: {state, api, asked, queued, posted, toast, holdToast, show, act, refresh,
// threadBox, threadLines, shortened, workRoot, takeKey, stepNow, keepChoice, toggleView, drawDocCounts,
// drawProgress, open, openPlain}.
export function createRenderedView(given) {
  shell = given;
  ({ state, asked, queued, posted, toast, show, act, refresh, threadBox, threadLines, shortened, workRoot } = shell);
  renderedView = new RenderedView(byId('renderedDoc'), {
    takeKey: shell.takeKey,
    picked: drawRenderedBar,
    selected: drawRenderedBar,
    reviewOf,
    // A comment's icon clicked in the doc, a toggle: its thread is the one shown, washed in the doc, the
    // panel under the doc open; clicked again while it shows, the panel is put away and the wash with it, and
    // a block that was current for its thread alone is so no more.
    // A link followed in the doc, to a place in it: the browser's history gets the place it was clicked
    // from and the one it led to, so Back returns the reader, and Forward takes them there again.
    jumped: (from, to) => {
      history.replaceState({ ...history.state, docPlace: { key: state.key, top: from } }, '');
      history.pushState({ docPlace: { key: state.key, top: to } }, '');
    },
    linked: followFile,
    talked: id => {
      const isShown = state.thread === id && shutAt === null && areThreadsShown();
      state.thread = isShown ? null : id;
      state.isThreadLeft = false;
      shutAt = isShown ? currentAt() : null;
      // Its place among the threads, beside their count.
      shell.drawProgress();
      if (isShown && renderedView.block) {
        renderedView.pick(-1);
      } else {
        drawRenderedBar();
      }
    },
  });
  window.addEventListener('popstate', event => returnTo(event.state?.docPlace));
  return renderedFileView;
}

// Where a link of the open doc to a file leads: {path, id}, the file's path and the id of the place in it
// the link names, if any. A path from the top (/docs/x.md) is from the review's top, as GitHub reads it; any
// other is from the doc's folder. Null for a link that is no file's (mailto:, say).
function linkedPlace(href) {
  const from = href.startsWith('/') ? state.top : state.files.find(file => file.key === state.key)?.path;
  if (!from || /^[a-z][a-z0-9+.-]*:/i.test(href)) {
    return null;
  }
  try {
    const url = new URL(href.replace(/^\/+/, ''), `file://${from.split('/').map(encodeURIComponent).join('/')}`);
    return { path: decodeURIComponent(url.pathname), id: decodeURIComponent(url.hash.slice(1)) };
  } catch {
    return null;
  }
}

// Follows a link of the open doc to a file: one of the review opens, rendered where it shows so, at the
// place the link names or at its top; one of the tree the review has no change in opens as it is, in its
// source, at the line of the place the link names where the text has one. The history gets the place the link was clicked from and the one it led to, as for a link within
// the doc (jumped above); its entry is made in the click, as a browser going back passes over one made
// later, and says where the link led once that shows.
async function followFile(href) {
  const place = linkedPlace(href);
  if (!place) {
    return;
  }
  const frame = renderedView.frame;
  const file = state.files.find(candidate => candidate.path === place.path);
  if (!file && !(state.top && place.path.startsWith(state.top))) {
    return toast(`The review has no file ${href.replace(/#.*$/, '')}.`);
  }
  const from = { key: state.key, top: frame.contentWindow.scrollY };
  history.replaceState({ ...history.state, docPlace: from }, '');
  history.pushState({ docPlace: from }, '');
  if (!file) {
    await queued(() => shell.openPlain(place.path, { id: place.id }));
    // A file that did not open (the tree has none such, the page says) leaves no entry.
    return state.plain === place.path ? history.replaceState({ docPlace: { plain: place.path, id: place.id } }, '') : history.back();
  }
  if (file.key !== state.key) {
    await shell.open({ key: file.key });
  }
  if (state.key !== file.key) {
    return history.back();
  }
  if (frame.offsetParent) {
    const target = place.id && frame.contentDocument.getElementById(place.id);
    if (target) {
      target.scrollIntoView();
    } else {
      frame.contentWindow.scrollTo(0, 0);
    }
  }
  history.replaceState({ docPlace: { key: file.key, top: frame.contentWindow.scrollY } }, '');
}

// Goes back to a place the history kept (see jumped and followFile() above): of a doc ({key, top}), whose
// file is shown again where another is by now, and the doc stands as far down as it did; or a file the review
// has no change in ({plain, id}, its path and the place a link named in it), shown again. A file the review has no more, or one that shows its
// source by now, is left as it is.
async function returnTo(place) {
  if (place?.plain) {
    return state.plain === place.plain ? undefined : queued(() => shell.openPlain(place.plain, { id: place.id }));
  }
  if (!place || !state.files.some(file => file.key === place.key)) {
    return;
  }
  if (place.key !== state.key) {
    await shell.open({ key: place.key });
  }
  if (state.key === place.key && renderedView.frame.offsetParent) {
    renderedView.frame.contentWindow.scrollTo(0, place.top);
  }
}

// Whether a file can show rendered, its text being shown: Markdown, or a file of a ReSpec spec, not a link.
function isRenderableFile(file) {
  return !file.isLink && (/\.md$/i.test(file.path) || file.isSpec);
}

// The renders of specs under way, by the sides they are of (the server's pending ids): a file of the
// spec shown again meanwhile, or another of its files, waits for the same one.
const specRenders = new Map();
// How long a spec's render holds the page's actions up: one ReSpec has loaded for already is drawn at
// once, as a Markdown file is; a longer one goes on while the page shows the source.
const heldRenderTime = 1500;
const renderingWords = 'Rendering the spec with ReSpec…';

// Shows the open Markdown file rendered, in the editor's place: in Diff, the file before the review and as
// it is now diffed block by block, each change with its state; in Before and After, one of them alone. The
// editor keeps the file. A file of a ReSpec spec shows the whole spec, which the page renders first where
// the server has no render of a side, and opens at its own first change, or at a change named ({change},
// its key); a render that takes longer than heldRenderTime goes on while the source shows, and the doc is
// drawn once it ends, where the file still shows so. Where the server cannot render (no pandoc, say), or
// ReSpec does not, the files show their source, and the page says why.
async function drawRendered(key, place) {
  const signal = shell.fileSignal();
  let diff;
  try {
    modeFor(place, key);
    const [left, right] = modeSides[mode];
    const asking = `/rendered/${key}?left=${left}&right=${right}`;
    diff = await asked(asking, undefined, signal);
    if (diff.pending) {
      const rendering = renderedSpec(diff.pending);
      // This only times the wait: a render that fails after it is the handler's below.
      const isRendered = rendering.then(() => true);
      isRendered.catch(() => {});
      const isDone = await Promise.race([isRendered, new Promise(resolve => setTimeout(resolve, heldRenderTime, false))]);
      if (!isDone) {
        // Said only now, so that a render as quick as most keeps the toast there was, an accept's Undo; up
        // till the render ends, as a first one takes seconds.
        toast(renderingWords);
        shell.holdToast();
        // The doc shown before (the file's, before an accept) is no longer what the source says.
        showRendered(false);
        const shownView = state.view;
        const isStillShown = () => state.key === key && state.view === shownView && state.chosen.has('rendered');
        rendering.then(() => queued(() => (isStillShown() ? show(key, place) : undefined)), error => queued(() => {
          if (isStillShown()) {
            shell.keepChoice(renderedFileView, false);
            toast(`Not shown rendered: ${error.message}`);
            return show(key, place);
          }
        }));
        return;
      }
      diff = await asked(asking, undefined, signal);
      if (diff.pending) {
        throw new Error('its renders were not kept');
      }
    }
  } catch (error) {
    // Another file was chosen meanwhile.
    if (signal.aborted) {
      return;
    }
    shell.keepChoice(renderedFileView, false);
    toast(`Not shown rendered: ${error.message}`);
    return show(key, place);
  }
  // Nothing changed since the accepted text, all of it accepted now: the diff again.
  if (mode === 'since' && !diff.changes) {
    mode = 'diff';
    return show(key, place);
  }
  if (state.rendered?.key !== key) {
    state.renderedReply = null;
    leftChange = null;
  }
  // The doc opened, not drawn anew by a poll ('kept'): its comment left unsent opens again as its threads are drawn.
  if (place !== 'kept') {
    state.isRenderedLeftDue = true;
  }
  homes = await homesOf(diff.lines);
  state.rendered = { key, mode, lines: diff.lines, unrendered: diff.unrendered, unrenderedCount: diff.unrenderedCount, blocks: diff.blocks,
    otherBlocks: diff.otherBlocks, acceptedLines: diff.acceptedLines };
  state.renderedDrawn = '';
  // The doc is drawn anew, and with it what stands in it: the current change's buttons.
  byId('renderedBar').dataset.drawn = '';
  if (mode === 'diff' && diff.blocks) {
    const still = diff.blocks.filter(block => block?.[3] && block[4]);
    pairs = { key, byDisk: new Map(still.map(block => [block[0], block[4]])), byOrig: new Map(still.map(block => [block[4], block[0]])) };
  }
  const left = leftAt;
  leftAt = null;
  showRendered(true);
  const isLine = typeof place === 'number';
  const isPlaceKept = place === 'kept' || Boolean(place?.reading);
  await renderedView.show(diff.html, isPlaceKept ? 'kept' : isLine || place && typeof place === 'object' ? undefined : place);
  if (place?.reading) {
    // Another of the doc's modes, where the reader was: back in the diff, at the change that was current.
    restoreReading(place.reading);
    const index = mode === 'diff' && leftChange ? renderedView.changes.findIndex(change => change.key === leftChange)
      : mode === 'since' ? sinceChange() : -1;
    if (index >= 0) {
      renderedView.pick(index);
    }
  } else if (isLine) {
    focusLine(place);
  } else if (place?.thread) {
    focusThread(place.thread);
    // One the doc cannot place has the doc where the reader left it for the source: v, and v again.
    if (left?.key === key && lostThread()?.id === place.thread.id) {
      renderedView.frame.contentWindow.scrollTo(0, left.top);
    }
  } else if (place?.outlined) {
    const found = renderedIn(place.outlined);
    if (found.length) {
      renderedView.goTo(found[0]);
    } else if (place.outlined.start != null) {
      toast('Its lines read the same rendered: v shows them in the source.');
    }
    drawRenderedBar();
  } else if (place?.change || place === undefined && state.files.find(file => file.key === key)?.isSpec) {
    // A spec's change named, else the file's own first one n stops at: its other files' come before it, say.
    // A place said in a word ('first', 'last': n and p come into the doc from another file, or go round it)
    // is the doc's own.
    const lines = state.rendered.lines;
    const found = renderedView.changes.findIndex((change, index) => (place?.change ? change.key === place.change
      : lines?.[change.key] && !lines[change.key].elsewhere && renderedView.isStepped(index)));
    if (found >= 0) {
      renderedView.goTo(found);
    }
  }
}

// Renders the sides of a spec the server has no render of (pending, see renderedSpecs() in rendered.js)
// and posts them, one at a time as a render runs to megabytes; once for every file of the spec shown
// meanwhile. Resolves once the server has them; then takes away the toast that said it renders.
function renderedSpec(pending) {
  const id = pending.map(side => side.id).join(' ');
  if (!specRenders.has(id)) {
    specRenders.set(id, (async () => {
      for (const render of await renderedSpecs(pending, shell.api)) {
        await asked('/renders', { renders: [render] });
      }
    })().finally(() => {
      specRenders.delete(id);
      if (byId('toast').textContent === renderingWords) {
        byId('toast').hidden = true;
      }
    }));
  }
  return specRenders.get(id);
}

// How a change's review is, for the doc to draw it and n and p to stop at it or pass it: the tab says which
// (Pending: those to review, the accepted settled; Accepted: the accepted, their diffs shown; All: all of
// them); on the doc page, which has none, those to review, or all of them once the accepted are shown.
function reviewOf(key) {
  const isAccepted = placedOf({ key, placed: state.rendered?.lines?.[key] })?.state === 'accepted';
  const stepped = state.isDocPage ? (areAcceptedOpen ? 'all' : 'pending') : state.view;
  return { isAccepted, isPlain: key === plainKey, isOpen: stepped !== 'pending', isStepped: stepped === 'all' || !state.rendered?.lines || (stepped === 'accepted') === isAccepted };
}

// How many of the doc's changes wait for their review, and how many are accepted.
function counted() {
  const accepted = renderedView.changes.filter(change => placedOf({ key: change.key, placed: state.rendered.lines[change.key] })?.state === 'accepted').length;
  return { toReview: renderedView.changes.length - accepted, accepted };
}

// The rendered changes in an overview's place ({side, start, end}): those whose lines meet its lines,
// in the end that has its side; by their places among the changes.
function renderedIn(outlined) {
  const lines = outlined.side === 'disk' ? 'right' : outlined.side === 'orig' ? 'left' : null;
  if (!lines || outlined.start == null || !state.rendered?.lines) {
    return [];
  }
  const [start, end] = [outlined.start, outlined.end ?? outlined.start];
  // A change of removed blocks alone has no new lines: where they were taken away, between two lines of
  // the place, or right where a place of lines taken away says (after its start's line before).
  const [after, before] = outlined.isRemoval ? [start - 1, start - 1] : [start, end - 1];
  return renderedView.changes.flatMap((change, index) => {
    const placed = state.rendered.lines[change.key];
    const at = placed?.[lines];
    const meets = at ? at[0] <= end && start <= at[1]
      : lines === 'right' && placed?.spans.some(span => after <= span.rightStart && span.rightStart <= before);
    return meets ? [index] : [];
  });
}

function showRendered(isOn) {
  if (state.isRenderedShown && !isOn && state.rendered) {
    leftAt = { key: state.rendered.key, top: renderedView.frame.contentWindow?.scrollY || 0 };
  }
  state.isRenderedShown = isOn;
  byId('rendered').hidden = !isOn;
  byId('work').classList.toggle('rendered', isOn);
  if (!isOn) {
    shell.drawDocCounts(null);
  }
}

// The current rendered change, and where the server placed it in the source ({left, right, spans, state,
// accept, unaccept}); none where none is current.
function renderedChange() {
  const change = renderedView.changes[renderedView.current];
  return change ? { ...change, placed: state.rendered?.lines?.[change.key] } : null;
}

// What the rendered view says over the doc and stands in it: how far the doc's review is, with the source's
// changes pending that the doc does not show and what can be done to them all; the current change's
// buttons, under its block; its threads, under the doc. The count goes to the page's bar where the page
// has one for it (the doc page), and the line over the doc is then there only while it has more to say.
function drawRenderedBar() {
  if (!state.rendered) {
    return;
  }
  // An accept or an Undo in another file of the spec, or an edit of it: its placement is read anew.
  if (Object.values(homes).some(home => state.files.find(file => file.key === home.key)?.signature !== home.signature)) {
    reloadHomes();
  }
  if (plainKey !== null && renderedChange()?.key !== plainKey) {
    plainKey = null;
  }
  const bar = byId('renderedBar');
  const { changes, current } = renderedView;
  // A poll that found nothing new leaves the buttons alone: one drawn anew under a click loses it.
  const block = renderedView.block ? renderedView.stills().findIndex(still => still.block === renderedView.block) : -1;
  const drawing = JSON.stringify([state.view, state.isDocPage, mode, areAcceptedOpen, plainKey, state.rendered, homesStamp(), current, block, changes.length, state.agent, state.delivery, selectedLines(),
    renderedView.selectedItems().length > 0]);
  if (drawing !== bar.dataset.drawn) {
    bar.dataset.drawn = drawing;
    renderedView.settle();
    const notes = renderedNotes();
    const where = whereWords();
    bar.replaceChildren(...(state.isDocPage ? [] : [span('where', where.text)]), ...notes);
    bar.hidden = state.isDocPage && !notes.length;
    shell.drawDocCounts(state.isDocPage ? [Object.assign(span('where', where.short), { title: where.text })] : null);
    renderedView.placeChip(fillChip);
  }
  const threaded = changes.filter(other => renderedThreads({ ...other, placed: state.rendered.lines?.[other.key] }).length);
  renderedView.markThreaded(new Set(threaded.map(other => other.key)));
  renderedView.markThreadedBlocks([...threadSpots().keys(), ...threadedParts()]);
  renderedView.markThreads(threadMarks());
  const isOutlinedHere = state.outlined?.key === state.key && !byId('overview').hidden;
  renderedView.markOutlined(isOutlinedHere ? renderedIn(state.outlined) : []);
  drawRenderedThreads();
}

// Where the review of the doc is, in words (text): in the diff, how many changes wait, the current one's
// place among those of its state, and how many are accepted. And in few (short), for the doc page's bar,
// between its ↑ and ↓: the current change's place among those n and p stop at, else how many wait.
function whereWords() {
  if (mode === 'since') {
    const count = renderedView.changes.length;
    const place = renderedView.current + 1;
    const short = `${place ? `${place} of ` : ''}${count} since`;
    return { text: `Since you accepted: ${place ? `${place} of ` : ''}${count} change${count === 1 ? '' : 's'} to review`, short };
  }
  if (mode !== 'diff') {
    return { text: `${modeNames[mode]}: the doc ${mode === 'before' ? 'as it was' : 'as it is now'}, nothing marked`, short: '' };
  }
  if (!state.rendered.lines) {
    const count = renderedView.changes.length;
    const text = count ? `${count} change${count === 1 ? '' : 's'}` : 'No change shows rendered';
    return { text, short: count ? text : 'No changes' };
  }
  const { toReview, accepted } = counted();
  const change = renderedChange();
  const isAccepted = placedOf(change)?.state === 'accepted';
  const alike = renderedView.changes.filter(other => (placedOf({ key: other.key, placed: state.rendered.lines[other.key] })?.state === 'accepted') === isAccepted);
  const place = change ? alike.findIndex(other => other.key === change.key) + 1 : 0;
  const waiting = !toReview ? (accepted ? 'Nothing to review' : 'No change shows rendered')
    : `${place && !isAccepted ? `${place} of ` : ''}${toReview} ${state.isReadOnly ? `change${toReview === 1 ? '' : 's'}` : 'to review'}`;
  const acceptedWords = `${place && isAccepted ? `${place} of ` : ''}${accepted} accepted`;
  const short = place ? `${place} of ${alike.length}${isAccepted ? ' accepted' : ''}`
    : toReview ? `${toReview} ${state.isReadOnly ? `change${toReview === 1 ? '' : 's'}` : 'to review'}` : accepted ? 'All accepted' : 'No changes';
  return { text: accepted ? `${waiting} · ${acceptedWords}` : waiting, short };
}

// What the line over the doc notes: that the doc could not be placed in the source, and the source's
// changes still pending that the doc does not show, with what can be done to them all.
function renderedNotes() {
  const notes = [];
  if (!isMarked()) {
    return notes;
  }
  if (!state.rendered.lines) {
    notes.push(span('note', 'Its blocks could not be placed in the source: v shows the source, to accept and revise there'));
  }
  const unrendered = state.rendered.unrendered || [];
  const count = unrendered.length || state.rendered.unrenderedCount || 0;
  if (count) {
    notes.push(span('note', `${count} source change${count === 1 ? '' : 's'} to accept that the doc does not show`));
    const holder = document.createElement('span');
    if (unrendered.length) {
      button(holder, `Accept ${count === 1 ? 'it' : 'them'}`, () => act('accept', Object.assign([...unrendered], { what: 'what the doc does not show' })), 'quiet')
        .title = 'What changed in the source and reads the same in the doc: a paragraph wrapped anew, a comment, a link\'s target or reference; or an accepted change the file no longer has';
    }
    // A spec's are not offered: whether taking them leaves it rendering as it does would take another render.
    button(holder, 'Show source', () => shell.toggleView(renderedFileView), 'quiet').title = 'Show the source, where these changes are (v)';
    notes.push(...holder.children);
  }
  return notes;
}

// Puts the current change's buttons, or the current block's, into the chip under its block; says whether
// there are any. A block shown unchanged has them for the text selected in it alone, to revise and to copy:
// a click on such a block is a reader's, and brings none. In a PR's review, whose comments are drafts for
// GitHub, Revise is Comment.
function fillChip(chip) {
  const change = renderedChange();
  const words = commentWords(state.agent, state.delivery, state.canAsk);
  // One button leads, filled: what the chip is there for. Accept, on a change to review; with nothing to
  // accept, what is said of the text (isLead), or the way to where the change is accepted.
  const revise = (title, isOff, isLead = false) => {
    commentButton(chip, words, title, () => openRenderedBox(), isLead ? 'main' : '').disabled = isOff;
  };
  // In a PR's review: the way to these lines among the PR's files on GitHub, where its other comments are;
  // the lines Revise takes, those of the text selected or of the block or the change.
  // Lines no hunk of the PR's diff has, unchanged and far from a change, GitHub does not go to: the
  // tooltip says the link opens the file's diff. So it does for text whose lines in the source are not
  // known (what a spec's render adds of its own, say), and the tooltip says that.
  const github = () => {
    if (shell.githubUrl(null)) {
      const target = renderedTarget();
      const forge = forgeOf(state.delivery);
      const files = `among the ${forge.change}'s files on ${forge.name}`;
      githubButton(chip, () => shell.githubUrl(renderedTarget()), forge,
        !target ? `Open this doc ${files}, at its top: where this text is in the source is not known`
          : shell.isOffGitHubDiff(target)
            ? `Open this doc's diff ${files}, at its top: these lines are unchanged and outside the diff ${forge.name} shows`
            : `Open the lines of the source this comes from ${files}`);
    }
  };
  if (renderedView.block) {
    if (!renderedView.selectedItems().length) {
      return false;
    }
    revise(`${words.title('selection')} (r)`, !renderedTarget(), true);
    github();
    return true;
  }
  if (!change) {
    return false;
  }
  if (!state.rendered.lines) {
    return false;
  }
  // A change of the spec's other file is accepted and commented on here all the same, in that file
  // (homeOf()); where its file's placement could not be read, Open shows it there.
  const home = homeOf(change);
  const placed = home ? home.placed : change.placed;
  if (change.placed?.elsewhere && !home) {
    const other = state.files.find(file => file.path === change.placed.elsewhere);
    const name = shortened(other || { path: change.placed.elsewhere }, workRoot());
    if (other) {
      chip.append(span('said', `In ${name}`));
      button(chip, 'Open', () => queued(() => show(other.key, { change: change.key })), 'main').title = `Show ${name} rendered at this change, to accept or revise it there`;
    } else {
      chip.append(span('said', `In ${name}, which the review has unchanged: an edit of another file renders there`));
    }
    return true;
  }
  // A closed round's change is to read: commented on, not accepted.
  if (state.isReadOnly) {
    revise(`Ask ${state.agent} about this change, or say what to change (r)`, !placed, true);
    return true;
  }
  const isAccepted = placed?.state === 'accepted';
  const [action, label] = isAccepted ? ['unaccept', 'Unaccept'] : ['accept', 'Accept'];
  // With text selected in part of it, Accept takes the selected blocks' lines alone, and so does Unaccept:
  // in the open file's changes.
  const selected = home ? null : selectedSpans(action);
  const spans = selected || actedSpans(placed, action);
  // One to review again, something of it accepted before, says why it is back.
  const earlier = { edited: 'Edited since you accepted', part: 'Accepted in part' }[!isAccepted && placed?.earlier];
  if (isAccepted || earlier || mode === 'since') {
    chip.append(span(isAccepted ? 'said accepted' : 'said', isAccepted ? 'Accepted' : earlier || 'Since you accepted'));
  }
  // At a selection the button is Accept as anywhere, as in the source: it stands at what it takes, and its
  // tooltip says how much that is, whole blocks however little of them is selected.
  const count = takenBlocks(action, selected);
  const [made, goingOn] = actionPair(chip, label, 'a', actRendered, {
    title: selected ? `${label} the ${count > 1 ? `${count} blocks` : 'block'} the selection is in, whole, by the lines of the source they come from; the rest of the change is left to review (a)`
      : `${label} the lines of the source this change comes from (a)`,
    named: label,
    kind: isAccepted ? '' : 'main',
  });
  made.disabled = goingOn.disabled = !spans.length;
  revise(`${words.title('change')} (r)`, !placed);
  // An accepted change reads plain once accepted, and shows its diff when picked by a click: the way from
  // one to the other, while the accepted ones are settled at all.
  if (isAccepted && !reviewOf(change.key).isOpen) {
    const isPlain = plainKey === change.key;
    button(chip, isPlain ? 'Show diff' : 'Hide diff', () => {
      plainKey = isPlain ? null : change.key;
      drawRenderedBar();
    }).title = isPlain ? 'Show what this accepted change changed, marked on the text' : 'Read the text as it is now, the change unmarked';
  }
  // What changed since the accepted text is shown of the open file alone.
  if (earlier && !home) {
    button(chip, 'Show since', () => showSince(change)).title = 'Show what changed since the text you accepted, marked on the doc, to accept that alone';
  } else if (mode === 'since') {
    button(chip, 'Whole change', () => showMode('diff')).title = 'Show the doc\'s changes whole again, from the doc before the review (d)';
  }
  github();
  if (home) {
    // Which of the spec's files it is of: where what is done to it is done, where a comment on it goes.
    chip.append(Object.assign(span('said', `in ${shortened(home.file, workRoot())}`), {
      title: `This change is in ${home.path}: Accept and a comment act there`,
    }));
    return true;
  }
  // Changes in one block of the source go together: accepting one accepts its lines, theirs too.
  const meets = (a, b) => a.leftStart < b.leftEnd && b.leftStart < a.leftEnd || a.rightStart < b.rightEnd && b.rightStart < a.rightEnd;
  // Said of the change, not of a selection, whose button counts what it takes.
  const along = selected ? 0 : renderedView.changes.filter(other => other.key !== change.key
    && actedSpans(state.rendered.lines[other.key], action).some(a => spans.some(b => meets(a, b)))).length;
  if (along) {
    chip.append(span('said', `with ${along} more: the same lines of the source`));
  }
  return true;
}

// The spans an action takes of a rendered change (placed): those the server gave it for the action; and in
// what changed since the accepted text, where each change is one to accept, its own.
function actedSpans(placed, action) {
  return (mode === 'since' ? !placed?.elsewhere && placed?.spans : placed?.[action]) || [];
}

// The lines of the text shown that the blocks of the text selected come from, [first, last], as the server
// placed each block; isAccepted: their lines in the accepted text instead. Null with nothing selected, or
// where the doc's blocks are not the server's.
function selectedLines(isAccepted = false) {
  const blocks = state.rendered?.blocks;
  const shown = blocks ? renderedView.shownBlocks() : [];
  const placed = isAccepted ? state.rendered?.acceptedLines : blocks;
  if (!blocks || !placed || blocks.length !== shown.length) {
    return null;
  }
  const lines = renderedView.selectedBlocks().map(at => placed[at]).filter(Boolean);
  return lines.length ? [Math.min(...lines.map(([first]) => first)), Math.max(...lines.map(([, last]) => last))] : null;
}

// What Accept takes of the changes to review with text selected in the doc: the parts of their spans in the
// lines the selected blocks come from, each with the blank lines beside them that the span has, so none
// of them stands against its neighbour in the accepted text. A changed line goes with the old line at its
// place in the span, as in the source (spansWithin() in editor.js), and lines removed alone when the
// lines on both sides are selected. And what Unaccept takes back of the accepted changes, in the diff: so
// in the accepted text's lines, with the blank lines after the blocks alone, or else those before them,
// so the blocks that stay on both sides keep a blank line between them. Null with nothing selected, and
// where that is all the current change takes anyway.
function selectedSpans(action) {
  const isBack = action === 'unaccept';
  const lines = (isBack ? mode === 'diff' : isMarked()) ? selectedLines(isBack) : null;
  const text = state.opened?.texts?.[isBack ? 'base' : 'disk']?.text;
  if (!lines || typeof text !== 'string') {
    return null;
  }
  const file = text.split('\n');
  const isBlank = line => !(file[line] ?? '').trim();
  const [start, end] = lines;
  const within = span => {
    if (span.rightStart === span.rightEnd) {
      return start <= span.rightStart && span.rightStart < end ? span : null;
    }
    let [first, last] = [Math.max(start - 1, span.rightStart), Math.min(end, span.rightEnd)];
    if (first >= last) {
      return null;
    }
    const blocksEnd = last;
    while (last < span.rightEnd && isBlank(last)) {
      last += 1;
    }
    while (first > span.rightStart && isBlank(first - 1) && !(isBack && last > blocksEnd)) {
      first -= 1;
    }
    const leftAt = line => Math.min(span.leftStart + line - span.rightStart, span.leftEnd);
    return { leftStart: leftAt(first), leftEnd: last === span.rightEnd ? span.leftEnd : leftAt(last), rightStart: first, rightEnd: last };
  };
  const whole = new Map(renderedView.changes.flatMap(change => actedSpans(state.rendered.lines?.[change.key], action))
    .map(span => [JSON.stringify(span), span]));
  const taken = [...whole.values()].map(within).filter(Boolean);
  const current = actedSpans(renderedChange()?.placed, action).map(span => JSON.stringify(span));
  const isAll = taken.length === current.length && taken.every(span => current.includes(JSON.stringify(span)));
  return taken.length && !isAll ? taken : null;
}

// How many of the selected blocks the spans an action takes of a selection (selectedSpans()) meet: those
// it accepts, or takes back, each whole. Their lines are in the file as it is now, or for Unaccept in the
// accepted text, as the spans' are.
function takenBlocks(action, spans) {
  const placed = action === 'unaccept' ? state.rendered?.acceptedLines : state.rendered?.blocks;
  if (!spans || !placed) {
    return 0;
  }
  return renderedView.selectedBlocks().map(at => placed[at]).filter(Boolean)
    .filter(([first, last]) => spans.some(span => span.rightStart < last && first - 1 < Math.max(span.rightEnd, span.rightStart + 1))).length;
}

// Whether the doc shows changes marked: in the diff, and in what changed since the accepted text.
function isMarked() {
  return mode === 'diff' || mode === 'since';
}

// Shows what changed since the accepted text, at the change of a change's lines.
function showSince(change) {
  sinceLines = change.placed?.right || null;
  return showMode('since');
}

// Among what changed since the accepted text, the change in the lines of the one that asked for it; else
// the first one.
function sinceChange() {
  const [first, last] = sinceLines || [0, 0];
  const index = renderedView.changes.findIndex(change => {
    const lines = state.rendered.lines?.[change.key]?.right;
    return lines && lines[0] <= last && first <= lines[1];
  });
  return index >= 0 ? index : renderedView.changes.length ? 0 : -1;
}

// Accepts the current rendered change, or unaccepts it where it is accepted: on the lines of the source it
// comes from; isGoingOn, then on to the next change.
function actRendered(isGoingOn = false) {
  const change = renderedChange();
  if (!change || state.isReadOnly) {
    return;
  }
  const home = homeOf(change);
  if (change.placed?.elsewhere && !home) {
    return toast('This change is in another file of the spec: Open shows it there.');
  }
  const placed = home ? home.placed : change.placed;
  const action = placed?.state === 'accepted' ? 'unaccept' : 'accept';
  const selected = home ? null : selectedSpans(action);
  if (selected) {
    return act(action, selected, isGoingOn);
  }
  // Accepted, it reads plain at once, though it stays the current one: its diff is what was reviewed.
  plainKey = action === 'accept' ? change.key : null;
  const spans = actedSpans(placed, action);
  if (!spans.length) {
    return toast('This change could not be placed in the source: v shows the source.');
  }
  if (home) {
    // In the spec's other file; the doc stays the open file's, its change in its new state, then on.
    return act(action, Object.assign([...spans], { what: 'a change' }), false, home).then(async () => {
      await reloadHomes();
      if (isGoingOn && !renderedView.go('next') && state.files.length > 1) {
        await shell.stepNow('next');
      }
    });
  }
  return act(action, Object.assign([...spans], { what: 'a change' }), isGoingOn);
}

// Where a rendered change ({key, placed}) of the spec's other file lies in that file, as its own render
// places it ({...home, file, placed}, its file's key and texts with it); none for the open file's change, or
// where that file's placement is not read.
function homeOf(change) {
  const path = change?.placed?.elsewhere;
  const home = path ? homes[path] : null;
  const placed = home?.lines?.[change.key];
  const file = home && state.files.find(candidate => candidate.key === home.key);
  return placed && !placed.elsewhere && file ? { ...home, file, placed } : null;
}

// How a rendered change ({key, placed}) is placed where it is reviewed: in its own file, the open one or the
// spec's other one it is of.
function placedOf(change) {
  return homeOf(change)?.placed || change?.placed;
}

// What the spec's other files' placements were read from: the doc's bar is drawn anew once they are read anew.
function homesStamp() {
  return Object.values(homes).map(home => `${home.key} ${home.signature}`).join(',');
}

// Reads the spec's other files that the doc's changes are of, each as homes holds it, in the doc's mode;
// none where its placement cannot be read (its render not kept, say), whose changes Open then shows there.
async function homesOf(lines) {
  const [left, right] = modeSides[mode];
  const paths = [...new Set(Object.values(lines || {}).map(placed => placed.elsewhere).filter(Boolean))];
  const found = await Promise.all(paths.map(async path => {
    const file = state.files.find(candidate => candidate.path === path);
    if (!file) {
      return null;
    }
    try {
      const [opened, diff] = await Promise.all([asked(`/file/${file.key}`), asked(`/rendered/${file.key}?left=${left}&right=${right}`)]);
      return diff.lines && !diff.pending ? [path, { key: file.key, path, signature: file.signature, opened, lines: diff.lines }] : null;
    } catch {
      return null;
    }
  }));
  return Object.fromEntries(found.filter(Boolean));
}

// Reads the spec's other files anew and draws the doc's bar with them, once at a time.
function reloadHomes() {
  homesLoading ||= homesOf(state.rendered?.lines).then(found => {
    homes = found;
    homesLoading = null;
    drawRenderedBar();
  }, () => {
    homesLoading = null;
  });
  return homesLoading;
}

// The threads of a rendered change ({key, placed}): those on its lines in either end; of none, the threads
// on the whole file, a spec's other files' among them, as the doc is theirs too. One on the accepted text, which the doc does not show (made in the source, on lines an
// accept kept), stands at the change that holds the line of the file it was made beside. A spec's doc is
// of several files: a thread on the lines of another of them than the open one stands at its change too,
// by the change's lines in that file (threadPlaced()).
function renderedThreads(change) {
  const meets = (lines, start, end) => Boolean(lines) && start <= lines[1] && lines[0] <= end;
  return placedThreads().filter(thread => {
    if (!change) {
      return Boolean(thread.isFile) && isOfDoc(thread);
    }
    const placed = threadPlaced(thread, change.placed);
    if (thread.isFile || !placed) {
      return false;
    }
    if (thread.side === 'disk' || thread.side === 'orig') {
      return meets(placed[thread.side === 'disk' ? 'right' : 'left'], ...threadLines(thread));
    }
    return thread.anchorSide === 'disk' && (placed.right ? meets(placed.right, thread.anchor, thread.anchor)
      : Boolean(placed.spans?.some(part => Math.max(1, part.rightStart) === thread.anchor)));
  });
}

// The threads that stand at their own place: not a draft of a reply, which stands in its thread's box.
function placedThreads() {
  return state.threads.filter(thread => !isNestedReply(thread, state.threads));
}

// The path of the file a thread is on, where that is another file than the open one; none for the open
// file's thread, or one of a file the page does not list.
function otherPath(thread) {
  return thread.key === state.key ? null : state.files.find(file => file.key === thread.key)?.path || null;
}

// Where a change lies (placed, the server's) in the file a thread is on: in the open file; of a spec's
// change, in the spec's other file the thread is on ({left, right}, one of its there). None in any other
// file.
function threadPlaced(thread, placed) {
  if (thread.key === state.key) {
    return placed || null;
  }
  const path = otherPath(thread);
  return path && placed?.there?.find(there => there.path === path) || null;
}

// Whether a thread is on a file the doc shows: the open one, or another file of the spec the open one is of.
function isOfDoc(thread) {
  const specOf = key => state.files.find(file => file.key === key)?.spec || null;
  return thread.key === state.key || Boolean(specOf(state.key)) && specOf(thread.key) === specOf(state.key);
}

// The doc's blocks as the server placed them in the file a thread is on, each [first line, last, words,
// shown unchanged] or null for a block of another file, in the order of shownBlocks(): the open file's
// (state.rendered.blocks), or those of the spec's other file the thread is on (among otherBlocks).
function threadBlocks(thread) {
  const { blocks, otherBlocks } = state.rendered || {};
  if (thread.key === state.key || !blocks) {
    return blocks || null;
  }
  const path = otherPath(thread);
  return blocks.map((block, at) => (path && otherBlocks?.[at]?.[4] === path ? otherBlocks[at] : null));
}

// Every block of the doc as the server has it, a spec's blocks of its other files and of none among the
// open file's: what a block is found by in the doc, its words and whether it shows unchanged.
function docBlocks() {
  const { blocks, otherBlocks } = state.rendered || {};
  return (blocks || []).map((block, at) => block || otherBlocks?.[at] || null);
}

// Where the threads on lines that show unchanged stand in the doc: at the block of the text shown their
// lines are in, found in the frame by its words, the nth of those shown unchanged that read alike (the
// server gives each block's lines and words); {block: threads}. Of a thread on a change, its change's.
function threadSpots() {
  const spots = new Map();
  if (!state.rendered?.blocks) {
    return spots;
  }
  const onChanges = new Set(renderedView.changes.flatMap(change => renderedThreads({ ...change, placed: state.rendered.lines?.[change.key] })));
  for (const thread of placedThreads()) {
    if (thread.isFile || thread.side !== shownSide() || onChanges.has(thread)) {
      continue;
    }
    const [start, end] = threadLines(thread);
    // Of the blocks of its file: the open one's, or the spec's other file's.
    const at = threadBlocks(thread).findIndex(block => block?.[3] && block[0] <= end && start <= block[1]);
    if (at < 0) {
      continue;
    }
    const block = stillBlock(at);
    if (block) {
      spots.set(block, [...(spots.get(block) || []), thread]);
    }
  }
  return spots;
}

// The element of the server's block at (among docBlocks()), one shown unchanged: found in the doc by
// its words, the nth of those shown unchanged that read alike, whatever file each is of.
function stillBlock(at) {
  const blocks = docBlocks();
  const nth = blocks.slice(0, at).filter(block => block?.[3] && block[2] === blocks[at][2]).length;
  return renderedView.reading(blocks[at][2], nth);
}

// Brings a line of the file into view in the rendered doc: the change or the block shown unchanged
// whose lines hold it, else the first of them below it (a blank line's), else the last.
function focusLine(line) {
  const spots = [
    ...renderedView.changes.map((change, index) => ({ lines: state.rendered?.lines?.[change.key]?.right, go: () => renderedView.goTo(index) })),
    ...(state.rendered?.blocks || []).map((block, at) => block?.[3] && { lines: block, at }).filter(Boolean)
      .map(({ lines, at }) => ({ lines, go: () => stillBlock(at) && renderedView.pickBlock(stillBlock(at)) })),
  ].filter(spot => spot.lines).sort((a, b) => a.lines[0] - b.lines[0]);
  const spot = spots.find(candidate => candidate.lines[0] <= line && line <= candidate.lines[1])
    || spots.find(candidate => candidate.lines[0] >= line) || spots.at(-1);
  return spot ? spot.go() : toast(`Line ${line} is not found in the rendered doc: v shows it in the source.`);
}

// The block of the text shown that a thread's lines start in, among the blocks the server placed in its
// file (threadBlocks(), in the order of shownBlocks()): where the thread is in a change of several
// blocks. None for a thread on the whole file or on the other text, or where the doc's blocks are not the
// server's.
function threadBlock(thread) {
  const blocks = state.rendered?.blocks;
  const shown = blocks ? renderedView.shownBlocks() : [];
  if (!blocks || blocks.length !== shown.length || thread.isFile || thread.side !== shownSide()) {
    return null;
  }
  const [start, end] = threadLines(thread);
  return shown[threadBlocks(thread).findIndex(block => block && block[0] <= end && start <= block[1])] || null;
}

// What the doc marks of each of its threads (RenderedView.markThreads()): the block its lines start in, or
// its change's marks where they are in none, with the words that were selected when it was made (shown),
// which are underlined alone where the doc still has them there; the thread stepped to, and one answered.
function threadMarks() {
  const lines = state.rendered?.lines;
  const marks = [];
  for (const change of renderedView.changes) {
    for (const thread of renderedThreads({ ...change, placed: lines?.[change.key] })) {
      const block = threadBlock(thread);
      marks.push({ thread, elements: block ? [block] : change.marks });
    }
  }
  for (const [block, threads] of threadSpots()) {
    threads.forEach(thread => marks.push({ thread, elements: [block] }));
  }
  return marks.map(({ thread, elements }) => ({
    id: thread.id,
    shown: thread.shown,
    elements,
    isCurrent: thread.id === state.thread,
    isAnswered: lastSaid(thread).by === 'claude',
  }));
}

// The blocks inside the changes that threads are on, each marked as a block shown unchanged with a thread
// is: a change of several blocks shows which of them was commented.
function threadedParts() {
  return renderedView.changes.flatMap(change => renderedThreads({ ...change, placed: state.rendered.lines?.[change.key] })
    .map(threadBlock).filter(block => block && !change.marks.includes(block)));
}

// The thread stepped to, where the doc cannot show where it stands: one of the doc's files, on lines that
// are in none of its changes and in no block it shows unchanged. It shows under the doc
// (drawRenderedThreads()), with nothing current in it.
function lostThread() {
  const thread = state.rendered && state.threads.find(candidate => candidate.id === state.thread);
  return thread && !thread.isFile && isOfDoc(thread) && !threadMarks().some(mark => mark.id === thread.id) ? thread : null;
}

// Brings a thread into view in the rendered doc: its change, or the block shown unchanged its lines are
// in; one on the whole file, or on lines the doc does not show, shows under the doc with none current.
function focusThread(thread) {
  shutAt = null;
  if (thread.isFile) {
    return renderedView.pick(-1);
  }
  const index = renderedView.changes.findIndex(change => renderedThreads({ ...change, placed: state.rendered?.lines?.[change.key] })
    .some(other => other.id === thread.id));
  if (index >= 0) {
    renderedView.goTo(index);
    // In a change of several blocks, the one the thread is on: a step from a thread to the next one of
    // the same change moves to its block, and its box under the doc comes into sight.
    renderedView.reveal(threadBlock(thread));
    return (renderedView.threadsBox || byId('renderedThreads')).querySelector('.thread.current')?.scrollIntoView({ block: 'nearest' });
  }
  const block = [...threadSpots()].find(([, threads]) => threads.some(other => other.id === thread.id))?.[0];
  if (block) {
    return renderedView.pickBlock(block);
  }
  // On lines the doc does not show: under the doc, which stays where it is (lostThread()).
  renderedView.pick(-1);
  return byId('renderedThreads').querySelector('.thread.current')?.scrollIntoView({ block: 'nearest' });
}

// What a comment from the rendered doc is on, or a copy of its source takes, as lines of the source,
// quoted: the text selected there (the lines of the blocks it is in), else the current block shown
// unchanged, else the current change (the lines it comes from in the file as it is now, or for removed
// blocks alone, in the file before, at the line they followed).
function renderedTarget() {
  // Lines of one of the file's texts, quoted whole, as a comment made in the source says them
  // (linesTarget() in places.js).
  const on = (name, [start, end], opened = state.opened) => {
    const text = (opened.texts[name].text || '').split('\n');
    return linesTarget(name, start, end, text.slice(start - 1, end).join('\n'), line => text[line - 1] ?? '', text.length);
  };
  const shown = shownSide();
  const onShown = lines => lines && on(shown, lines);
  // The lines of the selected blocks' file that hold the words selected: in the open file, or in the
  // spec's other file they are of (its key named, for the comment to go to).
  const place = selectedPlace();
  if (place) {
    const words = renderedView.selection()?.toString().trim().slice(0, 600);
    const opened = place.home?.opened || state.opened;
    const text = (opened.texts[shown].text || '').split('\n');
    const target = on(shown, wordsLines(line => text[line - 1] ?? '', ...place.lines, words), opened);
    return { ...target, ...(place.home ? { key: place.home.key } : {}), ...(words ? { shown: words } : {}) };
  }
  // Else those of the changes and blocks they are in.
  const lines = selectedLines();
  const selected = lines ? [lines] : renderedView.selectedItems().map(itemLines).filter(Boolean);
  if (selected.length) {
    // With the words selected, which the lines hold more than: the doc underlines them alone (shown).
    const shown = renderedView.selection()?.toString().trim().slice(0, 600);
    const target = onShown([Math.min(...selected.map(([start]) => start)), Math.max(...selected.map(([, end]) => end))]);
    return target && shown ? { ...target, shown } : target;
  }
  if (renderedView.block) {
    return onShown(blockLines(renderedView.block));
  }
  // A change of the spec's other file: its lines there, its file named (key) for the comment to go to.
  const home = homeOf(renderedChange());
  const placed = home ? home.placed : renderedChange()?.placed;
  if (!placed || placed.elsewhere) {
    return null;
  }
  const mine = target => target && (home ? { ...target, key: home.key } : target);
  if (placed.right) {
    return mine(on(shown, placed.right, home?.opened));
  }
  if (!placed.left) {
    return null;
  }
  const anchor = Math.max(1, placed.spans[0]?.rightStart ?? 1);
  return mine({ ...on('orig', placed.left, home?.opened), anchor, anchorSide: 'disk' });
}

// Where the selected blocks come from, all of one file: their lines there, where the server placed each,
// [first, last], and that file, the open one (home none) or the spec's other one whose placement the doc
// has read (homes). Blocks of no file (what ReSpec adds) are passed over. None with nothing selected, or
// with blocks of two files.
function selectedPlace() {
  const { blocks, otherBlocks } = state.rendered || {};
  if (!blocks || blocks.length !== renderedView.shownBlocks().length) {
    return null;
  }
  const placed = renderedView.selectedBlocks()
    .map(at => (blocks[at] ? { lines: blocks[at], path: null } : otherBlocks?.[at]?.[4] ? { lines: otherBlocks[at], path: otherBlocks[at][4] } : null))
    .filter(Boolean);
  const paths = new Set(placed.map(({ path }) => path));
  const home = paths.size === 1 && [...paths][0] ? homes[[...paths][0]] : null;
  if (paths.size !== 1 || ([...paths][0] && !home)) {
    return null;
  }
  return { lines: [Math.min(...placed.map(({ lines }) => lines[0])), Math.max(...placed.map(({ lines }) => lines[1]))], home };
}

// A block of the doc's lines in the text shown: of one shown unchanged, as the server placed it
// (state.rendered.blocks), the nth of those that read alike, as threadSpots() finds a block for a thread;
// of one a change is in, that change's new lines. None where they are not known.
function itemLines(item) {
  const mark = item.matches('[data-g]') ? item : item.querySelector('[data-g]');
  if (!mark) {
    return blockLines(item);
  }
  const change = renderedView.changes.find(candidate => candidate.marks.includes(mark));
  return state.rendered?.lines?.[change?.key]?.right || null;
}

// What the server said of a block shown unchanged ([first line, last, words, shown unchanged, its first
// line before]): the nth of those that read alike is the nth of the doc's, whatever file each is of. None
// for a block that is not the open file's (a spec's other file's, or what ReSpec adds).
function blockPlaced(block) {
  const stills = renderedView.stills();
  const text = stills.find(still => still.block === block)?.text;
  const nth = stills.filter(still => still.text === text).findIndex(still => still.block === block);
  const found = text == null ? null : docBlocks().filter(placed => placed?.[3] && placed[2] === text)[nth];
  return found && state.rendered.blocks.includes(found) ? found : null;
}

function blockLines(block) {
  const found = blockPlaced(block);
  return found ? [found[0], found[1]] : null;
}

// Where the reader is in the doc: the blocks shown unchanged from the top of the frame down, a few of
// them, each by its first line in the texts it is of and how far from the top it stands. The doc in
// another mode is brought to the first of them it has (restoreReading()).
function readingPlace() {
  if (!state.rendered?.blocks) {
    return null;
  }
  const found = [];
  for (const { block } of renderedView.stills()) {
    const box = block.getBoundingClientRect();
    const placed = box.bottom > 0 && blockPlaced(block);
    if (placed) {
      found.push({ [shownSide()]: placed[0], ...(mode === 'diff' ? { orig: placed[4] } : {}), top: box.top });
    }
    if (found.length >= 12) {
      break;
    }
  }
  return found;
}

// Scrolls the doc so that the first block of a reading place it shows unchanged stands where it stood. A
// place of the other end is found by the last diff's blocks, which have their lines in both.
function restoreReading(places) {
  const blocks = state.rendered?.blocks;
  const side = shownSide();
  for (const place of blocks ? places || [] : []) {
    const line = place[side] ?? (pairs?.key !== state.key ? null : side === 'orig' ? pairs.byDisk.get(place.disk) : pairs.byOrig.get(place.orig));
    const at = line == null ? -1 : blocks.findIndex(block => block?.[3] && block[0] === line);
    const block = at < 0 ? null : stillBlock(at);
    if (block) {
      renderedView.frame.contentWindow.scrollBy(0, block.getBoundingClientRect().top - place.top);
      return;
    }
  }
}

// Whether threads show now: in the doc under what is current, or under the doc.
function areThreadsShown() {
  return Boolean(renderedView.threadsBox?.isConnected) || !byId('renderedThreads').hidden;
}

// What is current in the doc, by a name: the block shown unchanged, by its place among those, or the change,
// by its key; one name for none.
function currentAt() {
  return renderedView.block ? `block ${renderedView.stills().findIndex(still => still.block === renderedView.block)}`
    : `change ${renderedChange()?.key ?? ''}`;
}

// Opens the box under the rendered doc to revise what renderedTarget() names, or target (the whole file).
function openRenderedBox(target = renderedTarget()) {
  if (!target) {
    return toast('Select text, or click a change, then press r; or press v for the source.');
  }
  // What was typed on the same lines and not sent (unsent.js) is in it again.
  const left = unsentList(entry => entry.kind === 'lines' && entry.file === state.key && !entry.target?.isRemoved
    && ['side', 'start', 'end'].every(name => entry.target?.[name] === target[name]) && Boolean(entry.target?.isFile) === Boolean(target.isFile))[0];
  state.renderedReply = { target, text: left?.text || '', unsentId: left?.id || newUnsentId('lines'), isOpening: true };
  drawRenderedThreads(true);
}

// The open doc's comment left unsent (unsent.js), the last typed in, opened again with what was typed as the
// doc is shown with no box open under it: one on lines of its texts (made here or in the source, not on removed
// lines), at those lines as they read now; or a reply in one of its threads.
function leftReply() {
  const ids = new Set(state.threads.filter(thread => thread.key === state.key).map(thread => thread.id));
  const texts = state.opened?.texts || {};
  const left = unsentList(entry => (entry.kind === 'reply' && ids.has(entry.thread))
    || (entry.kind === 'lines' && entry.file === state.key && !entry.target?.isRemoved && typeof texts[entry.target?.side]?.text === 'string'))[0];
  if (!left) {
    return null;
  }
  if (left.kind === 'reply') {
    return { thread: left.thread, text: left.text, isQuiet: true };
  }
  const { anchor, ...target } = left.target;
  if (!target.isFile) {
    const lines = texts[target.side].text.split('\n');
    Object.assign(target, placed(left.lines || target, line => lines[line - 1] ?? '', lines.length));
  }
  return { target, text: left.text, unsentId: left.id, isQuiet: true };
}

// Under the rendered doc: the current change's threads, or with none current the file's, and the box
// being written there. A poll that found nothing new leaves them alone, and what is typed with them.
function drawRenderedThreads(isForced = false) {
  const change = renderedChange();
  // Once as the doc is shown (isRenderedLeftDue), not at each drawing: a box closed is not followed by another.
  if (state.isRenderedLeftDue && state.opened?.texts) {
    state.isRenderedLeftDue = false;
    state.renderedReply ||= leftReply();
  }
  const writing = state.renderedReply;
  if (shutAt !== currentAt()) {
    shutAt = null;
  }
  const isShut = shutAt !== null && !writing;
  // With nothing current, the file's; and over them the thread stepped to that the doc cannot place.
  const lost = !change && !renderedView.block ? lostThread() : null;
  const all = isShut ? [] : renderedView.block ? threadSpots().get(renderedView.block) || []
    : [...(lost ? [lost] : []), ...renderedThreads(change)];
  // In a change of several blocks, the thread stepped to shows with those of its own block alone, under
  // that block: one of another block is another place's, and its icon there shows it.
  const stepped = !renderedView.block && all.find(thread => thread.id === state.thread);
  const threads = stepped ? all.filter(thread => threadBlock(thread) === threadBlock(stepped)) : all;
  // A thread's draft of a reply is drawn in its box, and drawn anew with it.
  const drawing = JSON.stringify([threads.map(thread => [thread, state.threads.find(other => other.id === thread.replied)]), writing?.thread, writing?.target, state.delivery, state.agent, state.thread, draftEdit.id, isShut, currentAt(), state.threads.length]);
  if (!isForced && drawing === state.renderedDrawn) {
    return;
  }
  state.renderedDrawn = drawing;
  const cancel = () => {
    state.renderedReply = null;
    drawRenderedThreads(true);
  };
  // A thread's box, with its draft of a reply in it.
  const boxOf = thread => {
    const replyDraft = thread.replied && state.threads.find(other => other.id === thread.replied);
    return threadBox(thread, writing?.thread === thread.id ? writing : null, {
      unsent: { id: `reply:${thread.id}`, kind: 'reply', thread: thread.id, file: thread.key },
      replyDraft,
      replyBox: replyDraft && (() => boxOf(replyDraft)),
      send: (text, asked) => {
        // An answer goes to the thread's file: a spec's doc shows those of its other files too.
        const { key, side, start, end, quote, anchor, anchorSide } = thread;
        return commentRendered({ key, side, start, end, quote, anchor, anchorSide, text, thread: thread.id, ...asked });
      },
      cancel,
      reply: () => {
        state.renderedReply = { thread: thread.id, text: unsentList(entry => entry.id === `reply:${thread.id}`)[0]?.text || '', isOpening: true };
        drawRenderedThreads(true);
      },
    });
  };
  const boxes = threads.map(thread => {
    const box = boxOf(thread);
    // One on the whole of a spec's other file says which: the open file's are said by the file bar.
    const other = thread.isFile && state.files.find(file => file.path === otherPath(thread));
    if (other) {
      const head = box.insertBefore(Object.assign(document.createElement('div'), { className: 'head' }), box.firstChild);
      head.append(span('place', `On ${shortened(other, workRoot())}, the whole file`));
    } else if (!thread.isFile) {
      // What it is on, the words underlined in the doc, and the way to put the panel away.
      const [first, last] = thread.key === state.key ? threadLines(thread) : [thread.start, thread.end];
      const words = thread.shown && (thread.shown.length > 80 ? `${thread.shown.slice(0, 80).trimEnd()}…` : thread.shown);
      const head = Object.assign(document.createElement('div'), { className: 'head' });
      const on = words ? `On “${words}”` : `On ${first === last ? `line ${first}` : `lines ${first}–${last}`}`;
      head.append(span('place', thread === lost ? `${on}, which the doc does not show: v shows it in the source` : on), span('spring', ''));
      // One Close for them all, on the first: it puts every one of them away. Beside it ‹ and ›, from the
      // thread stepped to, else this one.
      if (thread === threads.find(other => !other.isFile)) {
        head.append(shell.threadSteps(stepped || thread));
        button(head, 'Close', () => {
          shutAt = currentAt();
          drawRenderedThreads(true);
        }, 'quiet').title = 'Put the comments away; a comment stays, and its icon in the doc shows it again';
      }
      box.prepend(head);
    }
    return box;
  });
  if (writing?.target) {
    boxes.push(threadBox(null, writing, {
      // On a change, it may come before accepting it; on text shown unchanged, there is nothing to accept.
      placeholder: commentWords(state.agent, state.delivery).placeholder(writing.target.isFile ? 'file' : renderedChange() ? 'change' : 'text'),
      send: (text, asked) => commentRendered({ ...writing.target, text, ...asked }),
      cancel,
      // Kept as typed till sent (unsent.js), as a comment on lines of the source is: the source opens it too.
      unsent: writing.unsentId ? { id: writing.unsentId, kind: 'lines', file: state.key, target: writing.target, where: shell.unsentWhere?.({ ...writing.target, key: writing.target.key || state.key }) } : undefined,
      // A PR's comment on lines no hunk of its diff has, or on the whole file, goes into the review's text:
      // the box says so.
      inText: shell.inTextWhy(writing.target),
      // On GitHub, a suggested change, of the source's lines as they read: GitHub takes one on the newer
      // text's lines alone, in a comment on them.
      suggested: forgeOf(state.delivery) && writing.target.side === 'disk' && !writing.target.isFile
        && !shell.inTextWhy(writing.target) ? writing.target.quote : undefined,
    }));
  }
  // In the doc, under what is current, as a thread in the source stands under its lines; under the doc
  // with nothing current there (the whole file's threads), and for a comment on the whole file.
  // Under the block of the thread stepped to, where it is one of a change's: its icon clicked shows it there.
  renderedView.threadsAt = stepped ? threadBlock(stepped) : null;
  const isInDoc = renderedView.placeThreads(writing?.target?.isFile ? [] : boxes) && !writing?.target?.isFile;
  byId('renderedThreads').replaceChildren(...(isInDoc ? [] : boxes));
  byId('renderedThreads').hidden = isInDoc || !boxes.length;
}

function commentRendered(body) {
  return posted('/comment', { key: state.key, ...body }, { taken: () => (state.renderedReply = null), drawn: drawRenderedBar });
}

// The text whose blocks the doc shows: the file before the review in Before, else the file as it is now.
function shownSide() {
  return modeSides[mode][1];
}

// Shows the open file in a mode (before, diff, after), where the reader was in it.
function showMode(name) {
  return queued(() => {
    if (name === mode || !state.isRenderedShown) {
      return;
    }
    const reading = readingPlace();
    if (mode === 'diff') {
      leftChange = renderedView.changes[renderedView.current]?.key ?? null;
    }
    mode = name;
    return show(state.key, { reading });
  });
}

// The mode for a file (key) shown at place: a place named (a line, a thread, an overview's place, a change;
// not 'kept', 'last' nor where the reader was) is the diff's; so is another file's than the one that shows
// what changed since its accept, one file's question.
function modeFor(place, key) {
  if (place != null && typeof place !== 'string' && !place.reading || mode === 'since' && state.rendered?.key !== key) {
    mode = 'diff';
  }
  return mode;
}
