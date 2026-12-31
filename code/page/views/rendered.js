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
import { DocSearch } from '../docsearch.js';
import { inertBody, RenderedView, renderedSpecs } from '../rendered.js';
import { actionPair, button, commentButton, commentWords, draftEdit, forgeButton, isNestedReply, modeNames, threadTurn } from '../editor.js';
import { forgeOf } from '../forges.js';
import { cutWords, linesAcross, linesOfWords, linesTarget, orderedSpans, placed, selectedPart, selectedWordLines, unmixedWords } from '../places.js';
import { byId, span } from '../ui.js';
import { newUnsentId, unsentList } from '../unsent.js';

// What the page gives the view (see createRenderedView()): its state, and what it does for the view.
let shell, state, renderedView, docSearch;
let asked, queued, posted, toast, show, act, refresh, threadBox, threadLines, shortened, workRoot;
// What the doc shows: its changes marked (diff), or one of its two ends as it reads, nothing marked
// (before, after); kept from file to file till the page loads again. A place named (a line, a thread, an
// overview's place, a change) is the diff's: going there shows the changes again. And since: what changed
// since the text accepted, marked, which a change edited after its accept asks for; it lasts while the
// file has such changes and stays open.
let mode = 'diff';
// The two texts each mode asks the server for, and the one whose blocks the doc then shows.
const modeSides = { before: ['orig', 'orig'], diff: ['orig', 'disk'], after: ['disk', 'disk'], since: ['base', 'disk'] };
const modeTitles = {
  before: 'Before: the doc as it was before the review, nothing marked (b)',
  diff: 'Diff: the doc with its changes marked, those to review in colour, those accepted a bar in the margin (d)',
  after: 'After: the doc as it is now, nothing marked, to read it whole (d)',
  since: 'Since accept: what changed in the doc since the text you accepted, marked; Diff shows the whole changes again (d)',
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
// its texts (its /file): {path: {key, path, signature, opened, lines, blocks}}; homesOf() reads them. What is done to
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
  // Find in the doc: its box opened, and its keys.
  find: () => docSearch.open(),
  takeFindKey: event => docSearch.takeKey(event),
  reviseFile: target => openRenderedBox(target),
  focusThread: thread => (focusThread(thread), true),
  // Before, Diff, After: the doc as it was, with its changes marked, or as it is now; and Since accept, while
  // the doc shows what changed since the accepted text.
  modes: (ctx, place) => Object.entries({ ...modeNames, ...(modeFor(place, ctx.key) === 'since' ? { since: 'Since accept' } : {}) }).map(([name, label]) => ({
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
// threadBox, threadLines, isThreadGone, isThreadUntold, isThreadAstray, sinceOf, shortened, workRoot, takeKey,
// stepNow, keepChoice, toggleView, drawDocCounts, drawProgress, open, openPlain, linkedHref}.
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
    missed: tellMissed,
    linked: followFile,
    drawn: main => addressLinks(main),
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
  docSearch = new DocSearch(renderedView, byId('renderedFind'));
  window.addEventListener('popstate', event => returnTo(event.state?.docPlace));
  return renderedFileView;
}

// Says why a link to a place of the doc shown (its id) leads nowhere.
function tellMissed(id) {
  toast(`The doc shown has no place #${id}.`);
}

// Gives the links of a doc's text (root, an element of it; the doc, by its key) that lead into the review, to a place
// in the doc or to a file, their addresses as links into the page, for what opens a link by its address (the
// browser's menu, the middle button). Their own, #heading or other.md, are read against the page's address: there the
// one names no file, and the other is no page. A click takes what the doc gives, kept beside (RenderedView.follow()).
function addressLinks(root, key = state.key) {
  for (const link of root.querySelectorAll('a[href]')) {
    const href = link.getAttribute('href');
    const place = linkedPlace(href, key);
    if (place) {
      link.dataset.docHref = href;
      link.setAttribute('href', shell.linkedHref(place.path, place.id));
    }
  }
}

// Where a link of a doc (the open one, or by its key) to a file leads: {path, id}, the file's path and the id of
// the place in it the link names, if any. A path from the top (/docs/x.md) is from the review's top, as GitHub reads
// it; any other is from the doc's folder. Null for a link that is no file's (mailto:, say).
function linkedPlace(href, key = state.key) {
  const from = href.startsWith('/') ? state.top : state.files.find(file => file.key === key)?.path;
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
  if (frame.offsetParent && !renderedView.goToNamed(place.id)) {
    frame.contentWindow.scrollTo(0, 0);
    tellMissed(place.id);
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
    otherBlocks: diff.otherBlocks };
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
  docSearch.watch();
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
  } else if (place?.id) {
    if (!renderedView.goToNamed(place.id)) {
      tellMissed(place.id);
    }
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

// The lines threads quote, where they changed, as the doc shows them, each by what was asked of the server for
// it: a thread's box drawn anew has them at once.
const quotedRenders = new Map();

// The lines a thread quotes, as they were and as they are (since, the page's sinceOf()), as the doc shows them,
// for the thread's fold (sinceFold() in editor.js): {views, made}, views null till they are rendered, or for good
// where it cannot be told what they render as. One that failed is asked for again as its thread is next drawn.
// Rewritten so that nothing tells as what (isAstray), they are to the server as gone: there is no text after.
function quotedRender({ key, side }, { was, lines: [first, last], isInPlace, isGone, isAstray }) {
  const asking = { side, sha: state.opened.texts[side].sha, first, last, was, isInPlace, isGone: isGone || isAstray };
  const name = JSON.stringify([key, asking]);
  if (!quotedRenders.has(name)) {
    const render = { views: null };
    quotedRenders.set(name, render);
    render.made = quotedViews(key, asking).then(views => {
      render.views = views;
    }, () => {
      quotedRenders.delete(name);
    });
  }
  return quotedRenders.get(name);
}

// Those lines in each mode, an element each, as the server answers (its /quoted); a spec is rendered first with
// the quote in it, as the doc itself is, where the server has no such render.
async function quotedViews(key, asking) {
  let made = await asked(`/quoted/${key}`, asking);
  if (made.pending) {
    await renderedSpec(made.pending);
    made = await asked(`/quoted/${key}`, asking);
  }
  return made.diff === undefined ? null : Object.fromEntries(Object.keys(modeNames).map(name => [name, quotedBlocks(made[name], key)]));
}

// Blocks of the doc (html; the doc, by its key) to stand in a thread: none of the doc's own, whose changes and places
// are found in it by data-g and by id, and what was removed open to read, as it is what the thread is about. Null for
// no blocks.
function quotedBlocks(html, key) {
  const blocks = document.createElement('div');
  blocks.className = 'doc';
  blocks.append(...inertBody(html).childNodes);
  addressLinks(blocks, key);
  for (const node of blocks.querySelectorAll('[id], [data-old-ids], [data-g], details.was')) {
    node.removeAttribute('id');
    node.removeAttribute('data-old-ids');
    node.removeAttribute('data-g');
    node.removeAttribute('data-k');
    if (node.matches('details.was')) {
      node.open = true;
    }
  }
  return blocks.childElementCount ? blocks : null;
}

// How a change's review is, for the doc to draw it and n and p to stop at it or pass it: the tab says which
// (Pending: those to review, the accepted settled; Accepted: the accepted, their diffs shown; All: all of
// them); on the doc page, which has none, those to review, or all of them once the accepted are shown.
function reviewOf(key) {
  const isAccepted = placedOf({ key, placed: state.rendered?.lines?.[key] })?.state === 'accepted';
  const stepped = state.isDocPage ? (areAcceptedOpen ? 'all' : 'pending') : state.view;
  return { isAccepted, isPlain: key === plainKey, isOpen: stepped !== 'pending', isStepped: stepped === 'all' || !state.rendered?.lines || (stepped === 'accepted') === isAccepted,
    waiting: waitingRuns(shownChange(key)) };
}

// A change of the doc by its key, with where the server placed it.
function shownChange(key) {
  const change = renderedView.changes.find(candidate => candidate.key === key);
  return change ? { ...change, placed: state.rendered?.lines?.[key] } : null;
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
  const drawing = JSON.stringify([state.view, state.isDocPage, mode, areAcceptedOpen, plainKey, state.rendered, homesStamp(), current, block, changes.length, state.agent, state.delivery, takenAtSelection(), renderedTarget(),
    renderedView.selectedItems().length > 0]);
  if (drawing !== bar.dataset.drawn) {
    bar.dataset.drawn = drawing;
    renderedView.settle();
    const notes = renderedNotes();
    const where = whereWords();
    bar.replaceChildren(...(state.isDocPage || isSourceAlone() ? [] : [span('where', where.text)]), ...notes);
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

// How many of the source's changes still pending the doc does not show.
function unrenderedCount() {
  return state.rendered.unrendered?.length || state.rendered.unrenderedCount || 0;
}

// Whether the diff has nothing to mark while the source has changes pending: the note says both then.
function isSourceAlone() {
  return mode === 'diff' && !renderedView.changes.length && unrenderedCount() > 0;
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
  const count = unrenderedCount();
  if (count) {
    const changes = `change${count === 1 ? '' : 's'} to accept`;
    notes.push(span('note', isSourceAlone() ? `The doc reads the same: only its source changed, ${count} ${changes}` : `${count} source ${changes} that the doc does not show`));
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
  const forgeWay = () => {
    if (shell.forgeUrl(null)) {
      const target = renderedTarget();
      const forge = forgeOf(state.delivery);
      const files = `among the ${forge.change}'s files on ${forge.name}`;
      forgeButton(chip, () => shell.forgeUrl(renderedTarget()), forge,
        !target ? `Open this doc ${files}, at its top: where this text is in the source is not known`
          : shell.isOffForgeDiff(target)
            ? `Open this doc's diff ${files}, at its top: these lines are unchanged and outside the diff ${forge.name} shows`
            : `Open the lines of the source this comes from ${files}`);
    }
  };
  if (renderedView.block) {
    if (!renderedView.selectedItems().length) {
      return false;
    }
    revise(`${words.title('selection')} (r)`, !renderedTarget(), true);
    forgeWay();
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
  // With text selected in part of it, the buttons take the lines of the source that text comes from alone.
  const taken = takenAtSelection();
  const action = taken?.action || (isAccepted ? 'unaccept' : 'accept');
  const label = action === 'accept' ? 'Accept' : 'Unaccept';
  const spans = taken?.spans || actedSpans(placed, action);
  // One to review again, something of it accepted before, says why it is back.
  const earlier = { edited: 'Edited since you accepted', part: 'Accepted in part' }[!isAccepted && placed?.earlier];
  if (isAccepted || earlier || mode === 'since') {
    chip.append(span(isAccepted ? 'said accepted' : 'said', isAccepted ? 'Accepted' : earlier || 'Since you accepted'));
  }
  // At a selection the button is Accept as anywhere, as in the source, and beside it is what it takes: the
  // lines, whole, which can hold more than the words selected.
  const takenLines = taken?.spans.length ? takenWords(taken, (home || state).opened) : '';
  const [made, goingOn] = actionPair(chip, label, 'a', actRendered, {
    title: taken && !takenLines ? taken.why
      : taken ? `${label} ${takenLines}, where the selected text is; the rest of the change ${action === 'accept' ? 'is left to review' : 'stays accepted'} (a)`
        : `${label} the lines of the source this change comes from (a)`,
    named: label,
    kind: action === 'accept' ? 'main' : '',
  });
  if (takenLines) {
    chip.append(span('said', takenLines));
  }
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
  forgeWay();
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
  const along = taken ? 0 : renderedView.changes.filter(other => other.key !== change.key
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
// placed each block. Null with nothing selected, or where the doc's blocks are not the server's.
function selectedLines() {
  const blocks = state.rendered?.blocks;
  const shown = blocks ? renderedView.shownBlocks() : [];
  if (!blocks || blocks.length !== shown.length) {
    return null;
  }
  const lines = renderedView.selectedBlocks().map(at => blocks[at]).filter(Boolean);
  return lines.length ? [Math.min(...lines.map(([first]) => first)), Math.max(...lines.map(([, last]) => last))] : null;
}

// One of a file's texts (opened, as the page has the file) as its lines.
const linesOf = (opened, name) => (opened.texts[name]?.text || '').split('\n');

// The lines of a text the words selected in the doc come from, [first, last], of the blocks that stand in it
// (blocks: each of shownBlocks()'s lines there, or null): in each, those of its words selected alone, or all
// of a block of pictures. Null with none of its words selected.
function selectedWordsIn(blocks, text) {
  const shown = renderedView.shownBlocks();
  const picked = renderedView.selectedBlocks().filter(at => blocks[at]).map(at => {
    const words = renderedView.textWords(shown[at]);
    return words.length ? selectedWordLines(words, line => text[line - 1] ?? '', blocks[at][0], blocks[at][1]) : blocks[at];
  }).filter(Boolean);
  return picked.length ? [Math.min(...picked.map(([first]) => first)), Math.max(...picked.map(([, last]) => last))] : null;
}

// Whether a change is of whole blocks, added, removed or rewritten, and not of words in one.
const isOfBlocks = change => change.marks[0].matches('.blk');

// The block of the text shown that a change of words is in, by its place among shownBlocks().
const blockAt = change => renderedView.shownBlocks().findIndex(block => block.contains(change.marks[0]));

// The words the doc shows of a change's old text, in order: its removed blocks', or its block's as it was,
// where those removed alone count as selected.
function oldWords(change) {
  if (isOfBlocks(change)) {
    return change.marks.flatMap(mark => renderedView.textWords(mark, true));
  }
  const block = renderedView.shownBlocks()[blockAt(change)];
  return block ? renderedView.textWords(block, true).map(word => ({ ...word, isSelected: word.isSelected && word.isRemoved })) : [];
}

// What the buttons take with text selected in the doc: {action, spans}. The lines of the source that text
// comes from, and no more of its blocks (selectedPart() in places.js): Accept, what waits there, and
// where nothing does, Unaccept, what is accepted there; the other way round on an accepted change. In the
// file the current change is in, of all its changes the selection is in. No spans where neither has any, and
// then why.
// Null with nothing selected, and where that is all the current change takes anyway.
function takenAtSelection() {
  const change = renderedChange();
  const home = homeOf(change);
  if (!isMarked() || !renderedView.selection() || !change?.placed || (change.placed.elsewhere && !home)) {
    return null;
  }
  const file = home || { opened: state.opened, ...state.rendered };
  const placed = placedOf(change);
  const own = placed.state === 'accepted' ? 'unaccept' : 'accept';
  // Where the text's lines are not known nothing is taken, rather than more than is selected.
  if (file.blocks?.length !== renderedView.shownBlocks().length) {
    return { action: own, spans: [], why: 'The lines of the source the selected text is on are not known: v shows the source' };
  }
  const other = own === 'accept' ? 'unaccept' : 'accept';
  for (const action of mode === 'diff' ? [own, other] : [own]) {
    const spans = selectedSpans(action, file);
    if (spans.length) {
      const isAll = action === own && JSON.stringify(spans) === JSON.stringify(orderedSpans(actedSpans(placed, own)));
      return isAll ? null : { action, spans };
    }
  }
  return { action: own, spans: [], why: 'Nothing changed on the lines of the source the selected text is on' };
}

// The spans an action takes of a file's changes at the text selected (takenAtSelection()).
function selectedSpans(action, file) {
  const isBack = action === 'unaccept';
  const { blocks } = file;
  const [orig, base, disk] = ['orig', 'base', 'disk'].map(name => linesOf(file.opened, name));
  const texts = isBack ? [orig, base] : [base, disk];
  const allSpans = name => orderedSpans(Object.values(file.lines || {}).flatMap(placed => (placed.elsewhere ? [] : placed[name] || [])));
  // Lines of the doc's texts, [first, last] from 1, in the action's two texts, [from, to] from 0, to left out:
  // of the text shown (disk) or of the old one, in the accepted text where that is the one the action has.
  // Null where it has none of them.
  const across = (text, map) => lines => {
    const found = lines ? Array.from({ length: lines[1] - lines[0] + 1 }, (_, at) => lines[0] - 1 + at)
      .filter(at => text[at]?.trim()).map(at => map[at]).filter(at => at !== null) : [];
    return found.length ? [Math.min(...found), Math.max(...found) + 1] : null;
  };
  const counted = lines => lines && [lines[0] - 1, lines[1]];
  const newLines = isBack ? across(disk, linesAcross(disk, base, allSpans('accept'), 'right', 'left')) : counted;
  const oldLines = !isBack && mode === 'diff' ? across(orig, linesAcross(orig, base, allSpans('unaccept'), 'left', 'right')) : counted;
  const oldText = mode === 'since' ? base : orig;
  const news = newLines(selectedWordsIn(blocks, disk));
  const selection = renderedView.selection();
  const shown = renderedView.shownBlocks();
  return orderedSpans(renderedView.changes.flatMap(change => {
    const placed = file.lines?.[change.key];
    const spans = placed?.elsewhere ? [] : actedSpans(placed, action);
    const isWhole = isOfBlocks(change);
    const at = isWhole ? -1 : blockAt(change);
    const parts = isWhole ? change.marks : [shown[at]].filter(Boolean);
    if (!spans.length || !parts.some(part => selection.containsNode(part, true))) {
      return [];
    }
    // All of it selected, it is taken whole; so is a rewritten block with all it reads now selected, its old
    // text folded away over it.
    const isAllOf = words => words.length > 0 && words.every(word => word.isSelected);
    const isRead = part => part.dataset.kind === 'rw' && isAllOf(renderedView.textWords(part));
    const words = parts.flatMap(part => [...(isRead(part) ? [] : renderedView.textWords(part, true)), ...renderedView.textWords(part)]);
    if (isAllOf(words)) {
      return spans;
    }
    const olds = placed.left ? oldLines(selectedWordLines(oldWords(change), line => oldText[line - 1] ?? '', ...placed.left)) : null;
    // Lines accepted and edited since are the new text's own, which the doc shows no old text of.
    const isEdited = span => !isBack && mode === 'diff' && (placed.unaccept || []).some(done =>
      texts[0].slice(Math.max(done.rightStart, span.leftStart), Math.min(done.rightEnd, span.leftEnd)).some(line => line.trim()));
    const taken = (someOlds, someNews) => spans.flatMap(span => selectedPart(span, texts, { olds: someOlds, news: someNews }, isWhole && !isEdited(span), isBack));
    // One on none of its own lines, a paragraph parted in two by a blank line, has nothing to take in part.
    const mine = isWhole ? shown.flatMap((block, index) => (change.marks.some(mark => mark.contains(block)) ? [blocks[index]] : [])) : [blocks[at]];
    const own = mine.filter(Boolean);
    const all = own.length ? [Math.min(...own.map(([first]) => first)), Math.max(...own.map(([, last]) => last))] : null;
    return taken(oldLines(placed.left), newLines(all)).length ? taken(olds, news) : spans;
  }));
}

// The lines the buttons take at a selection, in words: the source's, or the accepted text's for Unaccept; of
// lines removed alone, how many.
function takenWords({ action, spans }, opened) {
  const isBack = action === 'unaccept';
  const [left, right] = (isBack ? ['orig', 'base'] : ['base', 'disk']).map(name => linesOf(opened, name));
  const read = (text, start, end) => spans.flatMap(span => Array.from({ length: span[end] - span[start] }, (_, at) => span[start] + at + 1))
    .filter(line => text[line - 1]?.trim());
  const lines = read(right, 'rightStart', 'rightEnd');
  if (lines.length) {
    const [first, last] = [lines[0], lines.at(-1)];
    return `${first === last ? `line ${first}` : `lines ${first}–${last}`} of the ${isBack ? 'accepted text' : 'source'}`;
  }
  const count = read(left, 'leftStart', 'leftEnd').length;
  return `${count} removed line${count === 1 ? '' : 's'} of the source`;
}

// Which of a change's own words still wait for their review where some of its block is accepted: each as
// textWords() has it, with isWaiting. Null where none of the block is accepted, or none of it waits.
// Kept by the change's mark till the doc, or where its file is placed, is read anew.
const partsRead = new WeakMap();
function partlyAccepted(change) {
  const placed = homeOf(change)?.placed || change.placed;
  if (mode !== 'diff' || !change.marks || !placed?.accept?.length || !placed.unaccept?.length) {
    return null;
  }
  const kept = partsRead.get(change.marks[0]);
  if (kept?.placed === placed) {
    return kept.words;
  }
  const file = homeOf(change) || { opened: state.opened, ...state.rendered };
  const isOwn = word => change.marks.some(mark => mark.contains(word.from[0]));
  const isIn = (spans, line, start, end) => spans.some(span => span[start] < line && line <= span[end]);
  // A word the source has not is taken to be on the line of the one before it, or else of the next.
  const on = (words, name, lines, isWaiting) => {
    const text = linesOf(file.opened, name);
    const found = linesOfWords(words.map(word => word.text), line => text[line - 1] ?? '', ...lines);
    return words.map((word, at) => ({ ...word, block: words, at,
      isWaiting: isWaiting(found[at] ?? found.slice(0, at).findLast(Boolean) ?? found.slice(at).find(Boolean) ?? lines[0]) }));
  };
  const news = renderedView.shownBlocks().flatMap((block, at) => (
    file.blocks?.[at] && change.marks.some(mark => mark.contains(block) || block.contains(mark))
      ? on(renderedView.textWords(block), 'disk', file.blocks[at].slice(0, 2), line => isIn(placed.accept, line, 'rightStart', 'rightEnd')) : []));
  const olds = placed.left ? on(oldWords(change), 'orig', placed.left, line => !isIn(placed.unaccept, line, 'leftStart', 'leftEnd')) : [];
  const words = [...olds, ...news].filter(isOwn);
  partsRead.set(change.marks[0], { placed, words });
  return words;
}

// The words of a change accepted in part that wait, for the doc to mark them alone: its runs of them,
// {from, to, isRemoved}. None where all of its own wait, or where it is not accepted in part.
function waitingRuns(change) {
  const words = change && partlyAccepted(change);
  if (!words?.length || words.every(word => word.isWaiting)) {
    return null;
  }
  const runs = [];
  let last = null;
  for (const word of words.filter(candidate => candidate.isWaiting)) {
    if (last?.block === word.block && last.at + 1 === word.at) {
      runs.at(-1).to = word.to;
    } else {
      runs.push({ from: word.from, to: word.to, isRemoved: word.isRemoved });
    }
    last = word;
  }
  return runs;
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
// comes from, or with text selected, on that text's (takenAtSelection()); isGoingOn, then on to the next change.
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
  const taken = takenAtSelection();
  const action = taken?.action || (placed?.state === 'accepted' ? 'unaccept' : 'accept');
  const spans = taken?.spans || actedSpans(placed, action);
  if (!spans.length) {
    return toast(taken ? `${taken.why}.` : 'This change could not be placed in the source: v shows the source.');
  }
  // Accepted, it reads plain at once, though it stays the current one: its diff is what was reviewed.
  plainKey = action === 'accept' ? change.key : null;
  const taking = Object.assign([...spans], { what: taken ? takenWords(taken, (home || state).opened) : 'a change' });
  if (home) {
    // In the spec's other file; the doc stays the open file's, its change in its new state, then on.
    return act(action, taking, false, home).then(async () => {
      await reloadHomes();
      if (isGoingOn && !renderedView.go('next') && state.files.length > 1) {
        await shell.stepNow('next');
      }
    });
  }
  return act(action, taking, isGoingOn);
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
// spec's other one it is of. A change of words in a block accepted in part is accepted, or to review, as the
// lines its own words are on: the server's state is of all the lines it goes with, other changes' too.
function placedOf(change) {
  const placed = homeOf(change)?.placed || change?.placed;
  const drawn = placed?.earlier === 'part' && shownChange(change.key);
  const words = drawn && !isOfBlocks(drawn) ? partlyAccepted(drawn) : null;
  if (!words?.length) {
    return placed;
  }
  if (words.every(word => word.isWaiting)) {
    return { ...placed, earlier: null };
  }
  const isHeld = !words.some(word => word.isWaiting) && placed.accept.every(span => renderedView.changes.some(other => other.key !== change.key
    && partlyAccepted(shownChange(other.key))?.some(word => word.isWaiting)
    && (homeOf(shownChange(other.key))?.placed || shownChange(other.key).placed).accept.some(theirs => JSON.stringify(theirs) === JSON.stringify(span))));
  return isHeld ? { ...placed, state: 'accepted', earlier: null } : placed;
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
      return diff.lines && !diff.pending ? [path, { key: file.key, path, signature: file.signature, opened, lines: diff.lines, blocks: diff.blocks }] : null;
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
      return meets(placed[thread.side === 'disk' ? 'right' : 'left'], ...shownLines(thread));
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

// The lines a thread stands at in the doc: its own (threadLines()), or, of deleted ones, where the line they
// stood under is one the doc shows nothing of (a closing `</ol>`), the last line of the block over it; with
// none over it, the first of the doc's.
function shownLines(thread) {
  const [start, end] = threadLines(thread);
  const blocks = shell.isThreadGone(thread) && thread.side === shownSide() ? (threadBlocks(thread) || []).filter(Boolean) : [];
  if (!blocks.length || blocks.some(block => block[0] <= end && start <= block[1])) {
    return [start, end];
  }
  const over = blocks.map(block => block[1]).filter(last => last < start);
  const line = over.length ? Math.max(...over) : Math.min(...blocks.map(block => block[0]));
  return [line, line];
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
    const [start, end] = shownLines(thread);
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
  const [start, end] = shownLines(thread);
  return shown[threadBlocks(thread).findIndex(block => block && block[0] <= end && start <= block[1])] || null;
}

// What the doc marks of each of its threads (RenderedView.markThreads()): the block its lines start in, or
// its change's marks where they are in none, with the words that were selected when it was made (shown),
// which are underlined alone where the doc still has them there; whether that text is none of its own (isGone:
// its lines were deleted, or nothing tells where they are); the thread stepped to; and whose turn it is
// (threadTurn() in editor.js).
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
    shown: thread.shown && unmixedWords(thread.shown, thread.quote),
    isOld: thread.side === 'orig',
    elements,
    isGone: shell.isThreadGone(thread) || shell.isThreadAstray(thread),
    isCurrent: thread.id === state.thread,
    turn: threadTurn(thread, state.threads.find(other => other.id === thread.replied), state.agent),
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
  // A target with the words selected, as the text it is on reads them, which its lines hold more than: the doc
  // underlines them alone (shown).
  const worded = target => {
    const words = target && renderedView.selectedText(target.side === 'orig').slice(0, 600);
    return words ? { ...target, shown: words } : target;
  };
  // The lines of the selected blocks' file that hold the words selected: in the open file, or in the
  // spec's other file they are of (its key named, for the comment to go to).
  const place = selectedPlace();
  if (place) {
    const opened = place.home?.opened || state.opened;
    const lines = selectedWordsIn(place.blocks, linesOf(opened, shown));
    // Words the text shown has none of, removed ones alone: their lines in the text before.
    const target = lines ? on(shown, lines, opened) : removedTarget(on) || on(shown, place.lines, opened);
    return worded({ ...target, ...(place.home ? { key: place.home.key } : {}) });
  }
  const removed = removedTarget(on);
  if (removed) {
    return worded(removed);
  }
  // Else those of the changes and blocks they are in.
  const lines = selectedLines();
  const selected = lines ? [lines] : renderedView.selectedItems().map(itemLines).filter(Boolean);
  if (selected.length) {
    return worded(onShown([Math.min(...selected.map(([start]) => start)), Math.max(...selected.map(([, end]) => end))]));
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

// What a comment on removed words selected in the doc is on (renderedTarget()'s, on(name, lines, opened)
// making it): their lines in the file before, at the line of the file as it is now they were before. Null
// where none are selected, or the doc shows one end of the review alone.
function removedTarget(on) {
  for (const change of mode === 'diff' && renderedView.selection() ? renderedView.changes : []) {
    const home = homeOf({ ...change, placed: state.rendered.lines?.[change.key] });
    const placed = home ? home.placed : state.rendered.lines?.[change.key];
    if (!placed?.left || placed.elsewhere) {
      continue;
    }
    const opened = home?.opened || state.opened;
    const text = linesOf(opened, 'orig');
    const lines = selectedWordLines(oldWords(change), line => text[line - 1] ?? '', ...placed.left);
    if (lines) {
      const anchor = Math.max(1, placed.spans[0]?.rightStart ?? 1);
      return { ...on('orig', lines, opened), anchor, anchorSide: 'disk', ...(home ? { key: home.key } : {}) };
    }
  }
  return null;
}

// Where the selected blocks come from, all of one file: their lines there, where the server placed each,
// [first, last], those of every block of that file (blocks, null for another's), and that file, the open one
// (home none) or the spec's other one whose placement the doc has read (homes). Blocks of no file (what
// ReSpec adds) are passed over. None with nothing selected, or with blocks of two files.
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
  return {
    lines: [Math.min(...placed.map(({ lines }) => lines[0])), Math.max(...placed.map(({ lines }) => lines[1]))],
    blocks: home ? otherBlocks.map(block => (block?.[4] === home.path ? block : null)) : blocks,
    home,
  };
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
  // A thread's draft of a reply is drawn in its box, and drawn anew with it; and its place among the threads
  // stepped through, as those change.
  const drawing = JSON.stringify([threads.map(thread => [thread, state.threads.find(other => other.id === thread.replied)]), writing?.thread, writing?.target, state.delivery, state.agent, state.thread, draftEdit.id, isShut, currentAt(), threads.map(thread => shell.threadSteps(thread).outerHTML)]);
  if (!isForced && drawing === state.renderedDrawn) {
    return;
  }
  state.renderedDrawn = drawing;
  const cancel = () => {
    state.renderedReply = null;
    drawRenderedThreads(true);
  };
  // A thread's box, with its draft of a reply in it.
  const boxOf = (thread, isNested = false) => {
    const replyDraft = thread.replied && state.threads.find(other => other.id === thread.replied);
    return threadBox(thread, writing?.thread === thread.id ? writing : null, {
      unsent: { id: `reply:${thread.id}`, kind: 'reply', thread: thread.id, file: thread.key },
      isNested,
      replyDraft,
      isReplyWritten: Boolean(replyDraft && writing?.thread === replyDraft.id),
      replyBox: replyDraft && (() => boxOf(replyDraft, true)),
      // In the doc alone: under it, with nothing current, the page has none of the doc's look.
      quotedRender: renderedView.anchor() && !writing?.target?.isFile ? quotedRender : undefined,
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
      const [first, last] = threadLines(thread);
      const words = thread.shown && cutWords(unmixedWords(thread.shown, thread.quote), 80);
      const head = Object.assign(document.createElement('div'), { className: 'head' });
      // Lines that are gone, as After in its fold says too (sinceFold() in editor.js), have no number now, nor have
      // those rewritten so that nothing tells where they are: the one it is placed at is another text's. A thread
      // on a spec's other file has no fold.
      const since = shell.sinceOf(thread);
      const isGone = since ? !since.now.trim() && !since.isAstray : shell.isThreadGone(thread);
      const became = isGone ? 'now gone' : shell.isThreadUntold(thread) ? 'rewritten since' : '';
      const on = words ? `On “${words}”${became && `, ${became}`}`
        : became ? `On ${thread.quote?.trim().includes('\n') ? 'lines' : 'a line'} ${became}`
          : `On ${first === last ? `line ${first}` : `lines ${first}–${last}`}`;
      head.append(span('place', thread === lost && !became ? `${on}, which the doc does not show: v shows it in the source` : on), span('spring', ''));
      // One Hide for them all, on the first: it puts every one of them away, and does nothing to them. Beside it ‹ and ›, from the
      // thread stepped to, else this one.
      if (thread === threads.find(other => !other.isFile)) {
        head.append(shell.threadSteps(stepped || thread));
        button(head, 'Hide', () => {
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
