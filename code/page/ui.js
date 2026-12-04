// The small pieces every part of the review page builds with: the page and its views alike.

export const byId = id => document.getElementById(id);

export function span(kind, text) {
  const made = document.createElement('span');
  made.className = kind;
  made.textContent = text;
  return made;
}
