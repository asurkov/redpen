// The rendered view: a Markdown file, or a ReSpec spec's, rendered and diffed block by block
// (RenderedView, ../rendered.js), drawn over the code view, which keeps the file. A rendered change's
// actions take the lines of the source it comes from, as the server placed them (spans); a comment from
// the doc goes on lines of a side, with their quote; its threads stand at their changes or at the blocks
// shown unchanged their lines are in, under the doc with its Revise box. A change of a spec's other file
// opens there by its key ({change}).
import { RenderedView, renderedSpecs } from '../rendered.js';
import { button } from '../editor.js';
import { copyOf } from '../places.js';
import { byId, span } from '../ui.js';

// What the page gives the view (see createRenderedView()): its state, its sides (the page's views), and
// what it does for the view.
let shell, state, views, renderedView;
let asked, queued, toast, show, act, refresh, threadBox, threadLines, shortened, workRoot;
// What the doc shows: the changes marked in it (diff), or one of its two texts as it reads, nothing marked
// (old, new); kept from file to file till the page loads again. A place named (a line, a thread, an
// overview's place, a change) is the diff's: going there shows the changes again.
let mode = 'diff';
const modeNames = { diff: 'Diff', old: 'Old', new: 'New' };
const sideWords = { orig: 'as it was', base: 'as accepted', disk: 'as it is now' };

export const renderedFileView = {
  name: 'rendered',
  label: 'Rendered',
  icon: 'rendered',
  title: "Rendered: show the file rendered, its changes marked on the text; off, its source, where its changes are accepted and revised (v)",
  // Offered in the file bar's switch, over the code view; kept per kind of review, and on in one scoped to
  // docs until turned off there.
  isChoice: true,
  over: 'code',
  kept: { review: 'redpenRendered', docs: 'redpenRenderedDocs' },
  isDefaultIn: { docs: true },
  isFor: file => isRenderableFile(file),
  rank: ctx => (ctx.isShown && isRenderableFile(ctx.file) ? 2 : 0),
  show: (ctx, place) => drawRendered(ctx.key, ctx.sides, place),
  hide: () => showRendered(false),
  go: direction => renderedView.go(direction),
  get current() {
    return renderedView.current;
  },
  goTo: index => renderedView.goTo(index),
  takeKey(key, event) {
    if (key === 'a' || key === ' ') {
      // On the lines of the source the current rendered change comes from.
      if (!event.repeat) {
        actRendered('a', key === ' ');
      }
    } else if (key === 'r') {
      openRenderedBox();
    }
    // d: All's diff is the source's.
  },
  reviseFile: target => openRenderedBox(target),
  focusThread: thread => (focusThread(thread), true),
  // Diff, Old, New: the doc with its changes marked, or as one of its two texts reads.
  modes: (ctx, place) => Object.entries(modeNames).map(([name, label]) => ({
    label,
    isOn: modeFor(place) === name,
    title: name === 'diff' ? 'Diff: the doc with its changes marked'
      : `${label}: the doc ${sideWords[name === 'old' ? ctx.sides.left : ctx.sides.right]}, nothing marked, to read it whole`,
    toggle: () => queued(() => {
      mode = name;
      return show(state.key, 'kept');
    }),
  })),
  redraw: () => drawRenderedBar(),
  // A file shown rendered opens rendered again, at its first change: a line would show its source.
  topLine: () => null,
  async afterAct() {
    // Drawn anew where it was: the change that took this one's place is the current one.
    if (renderedView.current >= 0) {
      renderedView.goTo(renderedView.current);
    } else {
      await shell.stepNow('next');
    }
  },
  get frame() {
    return renderedView.frame;
  },
};

// The view, given the page's shell: {state, sides, api, asked, queued, toast, holdToast, show, act,
// refresh, threadBox, threadLines, shortened, workRoot, takeKey, stepNow, keepChoice, toggleView}.
export function createRenderedView(given) {
  shell = given;
  ({ state, sides: views, asked, queued, toast, show, act, refresh, threadBox, threadLines, shortened, workRoot } = shell);
  renderedView = new RenderedView(byId('renderedDoc'), { takeKey: shell.takeKey, picked: drawRenderedBar });
  return renderedFileView;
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

// Shows the open Markdown file rendered, the view's two texts diffed block by block, in the
// editor's place; the editor keeps the file, and what is done to its changes is done there. A file of a
// ReSpec spec shows the whole spec, which the page renders first where the server has no render of a
// side, and opens at its own first change, or at a change named ({change}, its key); a render that
// takes longer than heldRenderTime goes on while the source shows, and the doc is drawn once it ends,
// where the file still shows so. Where the server cannot render (no pandoc, say), or ReSpec does not,
// the files show their source, and the page says why.
async function drawRendered(key, view, place) {
  let diff;
  try {
    modeFor(place);
    const [left, right] = mode === 'old' ? [view.left, view.left] : mode === 'new' ? [view.right, view.right] : [view.left, view.right];
    const asking = `/rendered/${key}?left=${left}&right=${right}`;
    diff = await asked(asking);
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
      diff = await asked(asking);
      if (diff.pending) {
        throw new Error('its renders were not kept');
      }
    }
  } catch (error) {
    shell.keepChoice(renderedFileView, false);
    toast(`Not shown rendered: ${error.message}`);
    return show(key, place);
  }
  if (state.rendered?.key !== key) {
    state.renderedReply = null;
  }
  state.rendered = { key, lines: diff.lines, unrendered: diff.unrendered, unrenderedCount: diff.unrenderedCount, blocks: diff.blocks };
  state.renderedDrawn = '';
  showRendered(true);
  const isLine = typeof place === 'number';
  await renderedView.show(diff.html, isLine || place && typeof place === 'object' ? undefined : place);
  if (isLine) {
    focusLine(place);
  } else if (place?.thread) {
    focusThread(place.thread);
  } else if (place?.outlined) {
    const found = renderedIn(place.outlined);
    if (found.length) {
      renderedView.goTo(found[0]);
    } else if (place.outlined.start != null) {
      toast('Its lines read the same rendered: v shows them in the source.');
    }
    drawRenderedBar();
  } else if (place?.change || place === undefined && state.files.find(file => file.key === key)?.isSpec) {
    // A spec's change named, else the file's own first one: its other files' come before it, say.
    const lines = state.rendered.lines;
    const found = renderedView.changes.findIndex(change => (place?.change ? change.key === place.change
      : lines?.[change.key] && !lines[change.key].elsewhere));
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

// The rendered changes in an overview's place ({side, start, end}): those whose lines meet its lines,
// in the text of the view that has its side; by their places among the changes. The file as it was
// (orig) is the left text in Pending too while nothing of it is accepted.
function renderedIn(outlined) {
  const view = views[state.view];
  const file = state.files.find(candidate => candidate.key === state.key);
  const isLeft = outlined.side === view.left || outlined.side === 'orig' && view.left === 'base' && !file?.accepted;
  const lines = outlined.side === view.right ? 'right' : isLeft ? 'left' : null;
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
  state.isRenderedShown = isOn;
  byId('rendered').hidden = !isOn;
  byId('work').classList.toggle('rendered', isOn);
}

// The current rendered change, and where the server placed it in the source ({left, right, spans});
// none where none is current.
function renderedChange() {
  const change = renderedView.changes[renderedView.current];
  return change ? { ...change, placed: state.rendered?.lines?.[change.key] } : null;
}

// The rendered view's bar, over the doc: the current change and what can be done to it, as a change's
// bar in the source has it (its actions take the lines of the source it comes from); and the source's
// changes that do not render, with what can be done to them all.
function drawRenderedBar() {
  if (!state.rendered) {
    return;
  }
  const view = views[state.view];
  const bar = byId('renderedBar');
  const { changes, current } = renderedView;
  const change = renderedChange();
  // A poll that found nothing new leaves the buttons alone: one drawn anew under a click loses it.
  const block = renderedView.block ? renderedView.stills().findIndex(still => still.block === renderedView.block) : -1;
  const drawing = JSON.stringify([state.view, mode, state.rendered, current, block, changes.length, state.agent]);
  if (drawing !== bar.dataset.drawn) {
    bar.dataset.drawn = drawing;
    drawRenderedButtons(view, bar, changes, current, change);
  }
  drawOmittedChanges(view);
  const threaded = changes.filter(other => renderedThreads({ ...other, placed: state.rendered.lines?.[other.key] }).length);
  renderedView.markThreaded(new Set(threaded.map(other => other.key)));
  renderedView.markThreadedBlocks([...threadSpots().keys()]);
  const isOutlinedHere = state.outlined?.key === state.key && !byId('overview').hidden;
  renderedView.markOutlined(isOutlinedHere ? renderedIn(state.outlined) : []);
  drawRenderedThreads();
}

// Under the bar, where the doc shows the accepted text (Accepted's Diff and New) and the file has changes
// still pending: that they are not shown, and a way to them. Without it, New there reads as the file,
// and an edit made after an accept, one a comment asked for, seems not made.
function drawOmittedChanges(view) {
  const omitted = byId('omittedChanges');
  const file = state.files.find(candidate => candidate.key === state.key);
  const pending = view.right === 'base' && mode !== 'old' ? file?.pending : null;
  // A poll that found nothing new leaves the button alone, as the bar's.
  const drawing = JSON.stringify([state.key, pending]);
  if (drawing === omitted.dataset.drawn) {
    return;
  }
  omitted.dataset.drawn = drawing;
  omitted.hidden = !pending;
  if (!pending) {
    return omitted.replaceChildren();
  }
  const lines = pending.isBinary || !(pending.added + pending.removed) ? '' : ` (+${pending.added} −${pending.removed})`;
  omitted.replaceChildren(span('what', `Changes pending${lines} are not shown: this is the doc as accepted, not the file as it is now`));
  button(omitted, 'Show pending', () => shell.showView('pending')).title = 'Show this file in Pending: its Diff marks the changes pending, its New reads the file as it is now';
}

function drawRenderedButtons(view, bar, changes, current, change) {
  bar.replaceChildren(span('where', renderedView.block ? 'Text shown unchanged'
    : mode !== 'diff' ? `${modeNames[mode]}: the doc ${sideWords[shownSide(view)]}, nothing marked`
    : !changes.length ? 'No change shows rendered'
    : change ? `Change ${current + 1} of ${changes.length}` : `${changes.length} change${changes.length === 1 ? '' : 's'}`));
  if (!state.rendered.lines) {
    bar.append(span('note', 'Its blocks could not be placed in the source: v shows the source, to accept and revise there'));
  } else if (renderedView.block) {
    const revise = button(bar, 'Revise', () => openRenderedBox());
    revise.dataset.key = 'r';
    revise.title = `Revise this text with ${state.agent}: what to change in it, or what to ask (r)`;
    revise.disabled = !blockLines(renderedView.block);
  } else if (change?.placed?.elsewhere) {
    // A change of the spec's other file is accepted and revised there.
    const other = state.files.find(file => file.path === change.placed.elsewhere);
    const name = shortened(other || { path: change.placed.elsewhere }, workRoot());
    if (other) {
      bar.append(span('note', `In ${name}`));
      button(bar, 'Open', () => queued(() => show(other.key, { change: change.key }))).title = `Show ${name} rendered at this change, to accept or revise it there`;
    } else {
      bar.append(span('note', `In ${name}, which the review has unchanged: an edit of another file renders there`));
    }
  } else if (change) {
    for (const [action, label, key] of view.changeActions) {
      const made = button(bar, label, () => actRendered(key));
      made.dataset.key = key;
      made.title = `${label} the lines of the source this change comes from (${key})`;
      const goingOn = button(bar, '↓', () => actRendered(key, true), 'goOn');
      goingOn.dataset.key = '␣';
      goingOn.title = `${label}, then on to the next change (Space)`;
      made.disabled = goingOn.disabled = !change.placed?.spans.length;
    }
    const revise = button(bar, 'Revise', () => openRenderedBox());
    revise.dataset.key = 'r';
    revise.title = `Revise this change with ${state.agent}: what to change, or what to ask before you accept (r)`;
    revise.disabled = !change.placed;
    // Changes in one block of the source go together: accepting one accepts its lines, theirs too.
    const meets = (a, b) => a.leftStart < b.leftEnd && b.leftStart < a.leftEnd || a.rightStart < b.rightEnd && b.rightStart < a.rightEnd;
    const along = view.changeActions.length && change.placed ? changes.filter(other => other.key !== change.key
      && state.rendered.lines[other.key]?.spans.some(a => change.placed.spans.some(b => meets(a, b)))).length : 0;
    if (along) {
      bar.append(span('note', `with ${along} more: the same lines of the source`));
    }
  }
  const unrendered = state.rendered.unrendered || [];
  if (unrendered.length) {
    bar.append(span('spring', ''), span('note', `${unrendered.length} source change${unrendered.length === 1 ? '' : 's'} that do${unrendered.length === 1 ? 'es' : ''} not render`));
    for (const [action, label] of view.changeActions) {
      button(bar, `${label} ${unrendered.length === 1 ? 'it' : 'them'}`, () => act(action, Object.assign([...unrendered], { what: 'what does not render' })), 'quiet')
        .title = 'What changed in the source and reads the same rendered: a paragraph wrapped anew, a comment, a link\'s target or reference';
    }
    button(bar, 'Show source', () => shell.toggleView(renderedFileView), 'quiet').title = 'Show the source, where these changes are (v)';
  } else if (state.rendered.unrenderedCount) {
    // A spec's: whether taking them leaves it rendering as it does would take another render.
    const count = state.rendered.unrenderedCount;
    bar.append(span('spring', ''), span('note', `${count} source change${count === 1 ? '' : 's'} that do${count === 1 ? 'es' : ''} not render`));
    button(bar, 'Show source', () => shell.toggleView(renderedFileView), 'quiet').title = 'Show the source, where these changes are accepted (v)';
  }
}

// Carries out the view's action that has the key on the current rendered change: on the lines of the
// source it comes from; isGoingOn, then on to the next change.
function actRendered(key, isGoingOn = false) {
  const [action] = views[state.view].changeActions.find(([, , actionKey]) => actionKey === key) || [];
  const change = renderedChange();
  if (!action || !change) {
    return;
  }
  if (change.placed?.elsewhere) {
    return toast('This change is in another file of the spec: Open shows it there.');
  }
  if (!change.placed?.spans.length) {
    return toast('This change could not be placed in the source: v shows the source.');
  }
  return act(action, Object.assign([...change.placed.spans], { what: 'a change' }), isGoingOn);
}

// The threads of a rendered change ({key, placed}): those on its lines in either text the view
// compares; of none, the threads on the whole file.
function renderedThreads(change) {
  const view = views[state.view];
  const meets = (lines, thread) => Boolean(lines) && threadLines(thread)[0] <= lines[1] && lines[0] <= threadLines(thread)[1];
  return state.threads.filter(thread => thread.key === state.key && (change
    ? !thread.isFile && (thread.side === view.right && meets(change.placed?.right, thread)
      || thread.side === view.left && meets(change.placed?.left, thread))
    : thread.isFile));
}

// Where the threads on lines that show unchanged stand in the doc: at the block of the right text their
// lines are in, found in the frame by its words, the nth of those shown unchanged that read alike (the
// server gives each block's lines and words); {block: threads}. Of a thread on a change, its change's.
function threadSpots() {
  const view = views[state.view];
  const blocks = state.rendered?.blocks;
  const spots = new Map();
  if (!blocks) {
    return spots;
  }
  const onChanges = new Set(renderedView.changes.flatMap(change => renderedThreads({ ...change, placed: state.rendered.lines?.[change.key] })));
  for (const thread of state.threads) {
    if (thread.key !== state.key || thread.isFile || thread.side !== shownSide(view) || onChanges.has(thread)) {
      continue;
    }
    const [start, end] = threadLines(thread);
    const at = blocks.findIndex(block => block?.[3] && block[0] <= end && start <= block[1]);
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

// The element of the server's block at (state.rendered.blocks), one shown unchanged: found in the doc by
// its words, the nth of those shown unchanged that read alike.
function stillBlock(at) {
  const blocks = state.rendered.blocks;
  const nth = blocks.slice(0, at).filter(block => block?.[3] && block[2] === blocks[at][2]).length;
  return renderedView.reading(blocks[at][2], nth);
}

// Brings a line of the right text into view in the rendered doc: the change or the block shown unchanged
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

// Brings a thread into view in the rendered doc: its change, or the block shown unchanged its lines are
// in; one on the whole file shows with none current.
function focusThread(thread) {
  if (thread.isFile) {
    return renderedView.pick(-1);
  }
  const index = renderedView.changes.findIndex(change => renderedThreads({ ...change, placed: state.rendered?.lines?.[change.key] })
    .some(other => other.id === thread.id));
  if (index >= 0) {
    return renderedView.goTo(index);
  }
  const block = [...threadSpots()].find(([, threads]) => threads.some(other => other.id === thread.id))?.[0];
  return block ? renderedView.pickBlock(block) : toast('Its lines are not found in the rendered doc: v shows it in the source.');
}

// What a comment from the rendered doc is on, as lines of the source, quoted: the text selected there (the
// lines of the blocks it is in), else the current block shown unchanged, else the current change (the lines
// it comes from in the text shown on the right, or for removed blocks alone, in the left one, at the line
// they followed).
function renderedTarget() {
  const view = views[state.view];
  const quote = (name, [start, end]) => (state.opened.texts[name].text || '').split('\n').slice(start - 1, end).join('\n');
  // Which copy of its quote it is on (copyOf() in editor.js), as a comment made in the source says.
  const copy = (name, lines) => {
    const text = (state.opened.texts[name].text || '').split('\n');
    return copyOf(quote(name, lines), lines[0], lines[1], line => text[line - 1] ?? '', text.length);
  };
  const shown = shownSide(view);
  const onRight = lines => lines && { side: shown, start: lines[0], end: lines[1], quote: quote(shown, lines), ...copy(shown, lines) };
  const selected = renderedView.selectedItems().map(itemLines).filter(Boolean);
  if (selected.length) {
    return onRight([Math.min(...selected.map(([start]) => start)), Math.max(...selected.map(([, end]) => end))]);
  }
  if (renderedView.block) {
    return onRight(blockLines(renderedView.block));
  }
  const placed = renderedChange()?.placed;
  if (!placed || placed.elsewhere) {
    return null;
  }
  if (placed.right) {
    return onRight(placed.right);
  }
  const anchor = Math.max(1, placed.spans[0]?.rightStart ?? 1);
  return { side: view.left, start: placed.left[0], end: placed.left[1], quote: quote(view.left, placed.left),
    ...copy(view.left, placed.left), anchor, anchorSide: view.right };
}

// A block of the doc's lines in the right text: of one shown unchanged, as the server placed it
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

function blockLines(block) {
  const stills = renderedView.stills();
  const text = stills.find(still => still.block === block)?.text;
  const nth = stills.filter(still => still.text === text).findIndex(still => still.block === block);
  const found = text == null ? null : (state.rendered?.blocks || []).filter(placed => placed?.[3] && placed[2] === text)[nth];
  return found ? [found[0], found[1]] : null;
}

// Opens the box under the rendered doc to revise what renderedTarget() names, or target (the whole file).
function openRenderedBox(target = renderedTarget()) {
  if (!target) {
    return toast('Click a block or a change, or select text, then press r; or press v to revise the source.');
  }
  state.renderedReply = { target, text: '', isOpening: true };
  drawRenderedThreads(true);
}

// Under the rendered doc: the current change's threads, or with none current the file's, and the box
// being written there. A poll that found nothing new leaves them alone, and what is typed with them.
function drawRenderedThreads(isForced = false) {
  const change = renderedChange();
  const threads = renderedView.block ? threadSpots().get(renderedView.block) || [] : renderedThreads(change);
  const writing = state.renderedReply;
  const drawing = JSON.stringify([threads, writing?.thread, writing?.target, state.delivery, state.agent, state.thread]);
  if (!isForced && drawing === state.renderedDrawn) {
    return;
  }
  state.renderedDrawn = drawing;
  const cancel = () => {
    state.renderedReply = null;
    drawRenderedThreads(true);
  };
  const boxes = threads.map(thread => threadBox(thread, writing?.thread === thread.id ? writing : null, {
    send: text => {
      const { side, start, end, quote, anchor, anchorSide } = thread;
      return commentRendered({ side, start, end, quote, anchor, anchorSide, text, thread: thread.id });
    },
    cancel,
    reply: () => {
      state.renderedReply = { thread: thread.id, text: '', isOpening: true };
      drawRenderedThreads(true);
    },
  }));
  if (writing?.target) {
    boxes.push(threadBox(null, writing, {
      // On a change, it may come before accepting it; on text shown unchanged, there is nothing to accept.
      placeholder: writing.target.isFile ? `What to change in the whole file, or what to ask ${state.agent}`
        : renderedChange() ? 'What to change, or what to ask before you accept' : `What to change in this text, or what to ask ${state.agent}`,
      send: text => commentRendered({ ...writing.target, text }),
      cancel,
    }));
  }
  byId('renderedThreads').replaceChildren(...boxes);
  byId('renderedThreads').hidden = !boxes.length;
}

function commentRendered(body) {
  return queued(async () => {
    try {
      await asked('/comment', { key: state.key, ...body });
      state.renderedReply = null;
    } catch (error) {
      toast(error.message);
    }
    await refresh();
    drawRenderedBar();
  });
}

// The text whose blocks the doc shows: the left one in Old, else the right one.
function shownSide(view) {
  return mode === 'old' ? view.left : view.right;
}

// The mode for a file shown at place: a place named (not 'kept' nor 'last') is the diff's.
function modeFor(place) {
  if (place != null && typeof place !== 'string') {
    mode = 'diff';
  }
  return mode;
}
