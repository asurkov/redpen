// The views a file shows in, as plug-ins of the page (see each in this folder). A view says how it applies
// to the file as shown (rank, 0 where it does not); the page shows the one that ranks highest, or one the
// file bar's switch offers (isChoice) where the user chose it and it applies. A view drawn over another
// (over: the rendered one over the code view) leaves that one the file.
//
// What the page asks of a view: rank(ctx), show(ctx, place), hide(); go(direction), current,
// goTo(index) for n and p and after an action (afterAct); takeKey(key, event) for a, Space, r and d;
// find() and takeFindKey(event), of a view with a Find of its own (the rendered one's; the code view's is the
// editor's): its box opened by the file bar's Find, and Cmd+F and the keys its box has, true for one it took;
// reviseFile() for the file bar's Revise; focusThread(thread), in place, where it can; redraw(), as a
// poll finds new threads; topLine(), where the page loaded again goes back to; lineInSight(), of a view
// drawn over another, the file's line Edit begins at in that one; isThreadBehind(thread),
// whether a thread of the file is above what is in sight (undefined where it cannot place the thread),
// for a step from there; modes(ctx, place), its
// own toggles in the file bar (the rendered view's Diff, Old, New; the code view's Diff in All);
// showMode(name), to one of them; shownSide(sides), the text it shows, where not the newer one alone
// (the rendered view's Old). A
// view's changes reach the page as source spans, its comments as lines of a side with their quote: it
// calls the page's act() and comment endpoints with them (shell).
//
// A choice is kept per view and per kind of page: the doc page, a review of docs alone, keeps its own, on
// until turned off there where the view says so (isDefaultIn).

export function pickView(views, ctx, chosen) {
  const applying = views.filter(view => view.rank(ctx) > 0);
  const offered = applying.filter(view => view.isChoice);
  const shown = offered.find(view => chosen.has(view.name))
    || applying.filter(view => !view.isChoice).sort((a, b) => b.rank(ctx) - a.rank(ctx))[0] || null;
  return { shown, offered };
}

// The views chosen, by name, as kept for this kind of page (isDocs: the doc page).
export function keptChoices(views, isDocs) {
  return new Set(views.filter(view => view.isChoice && keptChoice(view, isDocs)).map(view => view.name));
}

export function keepChoice(view, isOn, isDocs) {
  try {
    localStorage.setItem(view.kept[isDocs ? 'docs' : 'review'], isOn ? 'yes' : '');
  } catch {
    // A browser that keeps nothing: the choice lasts until the page is loaded again.
  }
}

function keptChoice(view, isDocs) {
  const isDefault = Boolean(view.isDefaultIn?.[isDocs ? 'docs' : 'review']);
  try {
    const kept = localStorage.getItem(view.kept[isDocs ? 'docs' : 'review']);
    return kept === null ? isDefault : kept === 'yes';
  } catch {
    return isDefault;
  }
}
