// The code view: the file's two texts in the diff editor (DiffView, editor.js), its changes coloured,
// each with its bar of actions, its threads in the editor. A view drawn over it (the rendered one) leaves
// it the file, where what is done to its changes is done too.
import { DiffView } from '../editor.js';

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
        // A place in the rendered doc ({outlined} or {thread}) has its line in the source with it, if any.
        place: place && typeof place === 'object' ? place.line : place,
        isDiffHidden: state.sourceView === 'all' && !state.isAllDiffShown,
      });
    },
    hide() {},
    go: direction => diffView.go(direction),
    get current() {
      return diffView.current;
    },
    goTo: index => diffView.goTo(index),
    // Its own mode: in All, the diff shown or the file as it is, its changes marked in the margin (d).
    modes: ctx => (ctx.sides === shell.sides.all ? [{
      label: 'Diff',
      isOn: state.isAllDiffShown,
      title: 'The removed lines and the changes in colour, as in Pending; off, the file as it is, its changes marked in the margin (d)',
      toggle: shell.toggleAllDiff,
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
      const { right } = shell.sides[state.view];
      const line = !thread.isFile && thread.side !== right && thread.anchorSide === right ? thread.anchor : thread.start;
      return line < (diffView.topLine() ?? 0);
    },
    // After Space: on from where the change was, once the editor has the file anew (never waited for long).
    async afterAct() {
      await Promise.race([diffView.settled(), new Promise(resolve => setTimeout(resolve, 3000))]);
      if (diffView.current >= 0) {
        diffView.goTo(diffView.current);
      } else {
        await shell.stepNow('next');
      }
    },
  };
}
