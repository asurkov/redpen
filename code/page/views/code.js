// The code view: the file's two texts in the diff editor (DiffView, editor.js), its changes coloured,
// each with its bar of actions, its threads in the editor. A view drawn over it (the rendered one) leaves
// it the file, where what is done to its changes is done too.
import { DiffView, spans, spansWithin } from '../editor.js';
import { headingLine } from '../places.js';

// Whether a step's lines, start to end in one text (counted from 0, the end left out), meet a change's, from
// to to there: lines in common, or where either has none, the place it stands at within the other's, its
// ends included.
const meets = (start, end, from, to) => (start === end || from === to ? from <= end && start <= to : start < to && from < end);

// Whether they have lines in common.
const overlaps = (start, end, from, to) => Math.max(start, from) < Math.min(end, to);

// Where lines of the accepted text, start to end, stand in the text that steps lead to or from: moved by what
// the steps above them added and removed, those of a step within them or around them taken with it. from and to
// name the accepted text's side of the steps and the other's.
function carriedLines(start, end, steps, from, to) {
  const carried = [start, end];
  for (const step of steps) {
    const [stepStart, stepEnd, otherStart, otherEnd] = [step[`${from}Start`], step[`${from}End`], step[`${to}Start`], step[`${to}End`]];
    if (stepEnd <= start) {
      carried[0] = start + otherEnd - stepEnd;
    } else if (stepStart < start) {
      carried[0] = otherStart;
    }
    if (stepEnd <= start || stepStart < end) {
      carried[1] = stepEnd <= end ? end + otherEnd - stepEnd : otherEnd;
    }
  }
  return carried;
}

// In All, where the file before the review is compared with the file now: how far the review of each change
// is, and what can be done to it, from what of its lines was accepted and what is pending (reviewOf() of
// DiffView.show()). Accept takes the steps from the accepted text to the file that meet the change's lines in
// the file, Unaccept those from the text before to the accepted one that meet its lines there; a file
// accepted in part has them from the server (opened.steps), one with nothing accepted, or nothing pending,
// has the change itself as its one step. A change with both is to review again: an edit made after an
// accept, or one beside lines accepted, which Show since shows alone, in Pending. The server and the editor
// each compare the texts their own way, and may put lines added or removed between two alike (blank ones, say)
// a line or more apart: in the text that has none of them the place alone then misses, so a step is also found
// by its lines in the other one, where it has them.
function reviewSteps(opened, showSince) {
  const { orig, base, disk } = opened.texts;
  const isAcceptedNone = orig.sha === base.sha;
  const isPendingNone = base.sha === disk.sha;
  // What the toast says a list of spans was, a change's own, not the selected lines (whatOf() in page.js).
  const asChange = taken => Object.assign(taken, { what: 'a change' });
  const steps = opened.steps || { pending: [], accepted: [] };
  const reviewOf = change => {
    const own = spans(change);
    const accept = isPendingNone ? [] : isAcceptedNone ? [own]
      : steps.pending.filter(step => meets(step.rightStart, step.rightEnd, own.rightStart, own.rightEnd)
        || overlaps(...carriedLines(step.leftStart, step.leftEnd, steps.accepted, 'right', 'left'), own.leftStart, own.leftEnd));
    const unaccept = isAcceptedNone ? [] : isPendingNone ? [own]
      : steps.accepted.filter(step => meets(step.leftStart, step.leftEnd, own.leftStart, own.leftEnd)
        || overlaps(...carriedLines(step.rightStart, step.rightEnd, steps.pending, 'left', 'right'), own.rightStart, own.rightEnd));
    if (accept.length) {
      const isAgain = unaccept.length > 0;
      return {
        state: isAgain ? 'again' : 'pending',
        said: isAgain ? 'To review again' : '',
        actions: [['accept', 'Accept', 'a', asChange(accept)]],
        more: isAgain ? [{
          label: 'Show since',
          title: 'Show what changed since the text you accepted, alone, to accept that',
          act: () => showSince(Math.max(1, change.modifiedStartLineNumber)),
        }] : [],
      };
    }
    return unaccept.length ? { state: 'accepted', said: 'Accepted', actions: [['unaccept', 'Unaccept', 'a', asChange(unaccept)]], more: [] }
      : { state: 'none', said: '', actions: [], more: [] };
  };
  // The selected lines, start to end of the file as it is now, of the changes shown: Accept takes what of the
  // pending steps lies in them, Unaccept what of the accepted steps lies in the lines of the accepted text
  // they stand for, as spansWithin() takes a change's part. Accept first, and on a: lines edited after an
  // accept have both. A file with nothing accepted, or nothing pending, has the changes shown as its steps.
  reviewOf.selected = (start, end, changes) => {
    const pending = isPendingNone ? [] : isAcceptedNone ? changes : steps.pending.map(asLines);
    const accepted = isAcceptedNone ? [] : isPendingNone ? changes : steps.accepted.map(asLines);
    const accept = pending.map(change => spansWithin(change, start, end)).filter(Boolean);
    // The accepted text's lines under the selection: a line the pending steps leave alone is where it was,
    // moved by what they added and removed above it; one within a step stands for the step's old lines.
    const onBase = line => {
      let shift = 0;
      for (const step of steps.pending) {
        if (line < step.rightStart || line === step.rightStart && step.rightStart === step.rightEnd) {
          break;
        }
        if (line < step.rightEnd) {
          return null;
        }
        shift += step.rightEnd - step.rightStart - (step.leftEnd - step.leftStart);
      }
      return line - shift;
    };
    const stepAt = line => steps.pending.find(step => step.rightStart <= line && line < step.rightEnd);
    const baseStart = onBase(start - 1) ?? stepAt(start - 1).leftStart;
    const baseEnd = onBase(end - 1) ?? stepAt(end - 1).leftEnd - 1;
    const unaccept = baseEnd < baseStart ? [] : accepted.map(change => spansWithin(change, baseStart + 1, baseEnd + 1)).filter(Boolean);
    return [...accept.length ? [['accept', 'Accept', 'a', accept]] : [], ...unaccept.length ? [['unaccept', 'Unaccept', accept.length ? '' : 'a', unaccept]] : []];
  };
  return reviewOf;
}

// A step's spans as the editor gives a change, its lines counted from 1 and an empty side 0 at its end, so
// spansWithin() takes its part in lines.
function asLines({ leftStart, leftEnd, rightStart, rightEnd }) {
  return {
    originalStartLineNumber: leftStart === leftEnd ? leftStart : leftStart + 1,
    originalEndLineNumber: leftStart === leftEnd ? 0 : leftEnd,
    modifiedStartLineNumber: rightStart === rightEnd ? rightStart : rightStart + 1,
    modifiedEndLineNumber: rightStart === rightEnd ? 0 : rightEnd,
  };
}

export function createCodeView(diffView, shell) {
  const { state, toast } = shell;
  return {
    name: 'code',
    // A text shown line by line; the rendered view, where it applies, ranks above it.
    rank: ctx => (ctx.isShown ? 1 : 0),
    show(ctx, place) {
      diffView.show({
        path: ctx.file.path,
        left: ctx.left.text,
        right: ctx.right.text,
        // A link is accepted whole; a moved file's changes one by one too, its move whole.
        changeActions: ctx.file.isLink ? [] : ctx.sides.changeActions,
        canSplice: DiffView.splits(ctx.left.text) && DiffView.splits(ctx.right.text),
        sides: { left: ctx.sides.left, right: ctx.sides.right },
        threads: state.threads.filter(thread => thread.key === ctx.key),
        // A place in the rendered doc ({outlined} or {thread}) has its line in the source with it, if any; one a link
        // names by its id ({id}) is at the line that gives it.
        place: place?.id ? headingLine(ctx.right.text, place.id) : place && typeof place === 'object' ? place.line : place,
        isDiffHidden: state.sourceView === 'all' && !state.isAllDiffShown,
        // All has no actions of its own: each change has those its review comes to.
        reviewOf: state.sourceView === 'all' && !state.isReadOnly && !ctx.file.isLink && state.opened
          ? reviewSteps(state.opened, line => shell.showSince(ctx.key, line)) : null,
      });
    },
    hide() {},
    go: direction => diffView.go(direction),
    get current() {
      return diffView.current;
    },
    goTo: index => diffView.goTo(index),
    // Its own modes: in All, the diff shown or the file as it is, its changes marked in the margin (d); after
    // Show since, Since accept, what changed since the text accepted, which goes back to the whole change.
    modes: ctx => (ctx.sides === shell.sides.all ? [{
      label: 'Diff',
      isOn: state.isAllDiffShown,
      title: 'The removed lines and the changes in colour; off, the file as it is, its changes marked in the margin (d)',
      toggle: shell.toggleAllDiff,
    }] : state.sinceKey === ctx.key ? [{
      label: 'Since accept',
      isOn: true,
      title: 'What changed since the text you accepted, alone; off, the whole change, from the file before the review',
      toggle: () => shell.showSince(ctx.key, null),
    }] : state.isSinceForSize ? [{
      label: 'Since accept',
      isOn: true,
      title: `What changed since the text you accepted, alone: too many lines changed since before the review to compare at once. Off, the whole change all the same, which may stall the page for seconds`,
      toggle: () => shell.forceDiff(ctx.key),
    }] : []),
    takeKey(key, event) {
      if (key === 'a' || key === ' ') {
        // One press, one change: a key held down does not go on accepting. Space then goes on to the next.
        if (state.isText && !event.repeat) {
          diffView.actByKey('a', key === ' ');
        }
      } else if (key === 'd') {
        if (state.sourceView === 'all' && state.key && state.isText) {
          shell.toggleAllDiff();
        }
      } else if (key === 'r') {
        if (!state.isText || !diffView.startComment()) {
          toast(state.plain ? 'Select text, then press r.' : 'Select text, or step to a change, then press r.');
        }
      }
    },
    reviseFile: () => diffView.openBox(diffView.fileTarget()),
    focusThread: () => false,
    topLine: () => diffView.topLine(),
    // Whether a thread is above the text in view: its line, or for one on lines taken away the line they
    // stood at, over the first line shown.
    isThreadBehind(thread) {
      const { right } = shell.sides[state.sourceView];
      const line = !thread.isFile && thread.side !== right && thread.anchorSide === right ? thread.anchor : shell.threadLines(thread)[0];
      return line < (diffView.topLine() ?? 0);
    },
    // After Space: on from where the change was, once the editor has the file anew (never waited for long).
    async afterAct() {
      await Promise.race([diffView.settled(), new Promise(resolve => setTimeout(resolve, 3000))]);
      // In All the change stays, accepted now: on to the one after it.
      if (state.sourceView === 'all') {
        if (!diffView.go('next')) {
          await shell.stepNow('next');
        }
      } else if (diffView.current >= 0) {
        diffView.goTo(diffView.current);
      } else {
        await shell.stepNow('next');
      }
    },
  };
}
