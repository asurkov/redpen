// The note: a file no other view shows, said in words. Too many lines changed to compare without
// stalling the page (its diff shown on asking), only its line endings changed, or not a text the page can
// show. Its changes are the file's whole: the file bar's actions take it.
import { button } from '../editor.js';
import { byId } from '../ui.js';

export function createNoteView(shell) {
  return {
    name: 'note',
    // The view of the last resort: a file with neither text nor images shown.
    rank: ctx => (ctx.isShown || ctx.areImages ? 0 : 0.5),
    show(ctx) {
      const note = byId('note');
      if (ctx.isTooChanged) {
        const lines = `${ctx.changedLines.toLocaleString('en')} lines changed`;
        note.replaceChildren(`${ctx.hasGivenUp ? `The editor gave up comparing the texts (${lines})` : `${lines}: too many to compare line by line without stalling the page`}. The file as a whole can still be accepted or rejected. `);
        button(note, 'Show the diff anyway', () => shell.forceDiff(ctx.key), 'quiet').title = 'It may stall the page for seconds, and show the file as one change';
      } else if (ctx.isEndingsOnly) {
        note.textContent = `Only the line endings changed: ${ctx.endings[0] || 'none'} → ${ctx.endings[1] || 'none'}. The file as a whole can be accepted or rejected.`;
      } else {
        note.textContent = 'Not a text the page can show: too large, or not UTF-8. The file as a whole can still be accepted or rejected.';
      }
    },
    hide() {
      byId('note').textContent = '';
    },
  };
}
