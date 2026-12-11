// Comments being written and not sent: what was typed in a comment box, kept in the browser as it is typed
// (localStorage, one record per review page), so that a box the page closed (another file opened, the page
// loaded again, a tab of the same browser) opens again in its place with it. The server never has it, and so
// no session does, until it is sent: Send takes it off, as Cancel, ✕, Escape and a field emptied do.
//
// An entry is a box's place, as the box that keeps it says it (threadBox()'s on.unsent), with its text and when
// it was last typed in: {id, kind, where, text, time, ...}. id names the place, one box each: 'lines:…' a new
// comment on lines of the code view (file, target, the lines it is on as sent), 'rendered:…' one under the
// rendered doc (file, target), 'reply:<thread>' a reply in a thread, 'edit:<comment>' a draft reworded
// (comment), 'item:<title>' an overview item's box, 'folder:<path>' a folder's. where says the place in words,
// for the lists. sending: when Send went, while the server has not taken it.

const storeName = () => `redpenUnsent${location.pathname}`;

// Entries older than this are let go as the page loads.
const keptFor = 30 * 24 * 3600 * 1000;

// A Send is this long in the server's hands before its entry counts as unsent again (a page closed meanwhile).
const sendingFor = 60 * 1000;

// Every entry of the review, by id.
export function unsentEntries() {
  try {
    const all = JSON.parse(localStorage.getItem(storeName()));
    return all && typeof all === 'object' ? all : {};
  } catch {
    return {};
  }
}

function write(all) {
  try {
    Object.keys(all).length ? localStorage.setItem(storeName(), JSON.stringify(all)) : localStorage.removeItem(storeName());
  } catch {
    // Storage full or refused: the box keeps its text while it is open, as before.
  }
}

// The entries a page lists and opens again, the last typed in first: none on its way to the server.
export function unsentList(only = () => true) {
  const now = Date.now();
  return Object.values(unsentEntries())
    .filter(entry => !(now - entry.sending < sendingFor) && only(entry))
    .sort((a, b) => b.time - a.time);
}

// The entry of a place, unless it is on its way to the server.
export const unsentOf = id => unsentList(entry => entry.id === id)[0] || null;

// Keeps what is typed in the box of place ({id, kind, where, ...}); a text with nothing in it takes it off.
export function keepUnsent(place, text) {
  const all = unsentEntries();
  if (text.trim()) {
    all[place.id] = { ...place, text, time: Date.now() };
  } else {
    delete all[place.id];
  }
  write(all);
}

export function dropUnsent(id) {
  const all = unsentEntries();
  if (id && all[id]) {
    delete all[id];
    write(all);
  }
}

// Takes off every entry only(entry) says is gone: its thread, its draft, …; and those kept too long.
export function pruneUnsent(only) {
  const all = unsentEntries();
  const now = Date.now();
  const left = Object.fromEntries(Object.entries(all).filter(([, entry]) => !(now - entry.time > keptFor) && !only(entry)));
  if (Object.keys(left).length !== Object.keys(all).length) {
    write(left);
  }
}

// Makes an entry the last typed in, the one its view opens again first.
export function raiseUnsent(id) {
  const all = unsentEntries();
  if (all[id]) {
    all[id] = { ...all[id], time: Date.now() };
    delete all[id].sending;
    write(all);
  }
}

// The place whose box is sending now: Send marks it (armSending()), and the request it makes, in the same
// turn, takes it (takeSending()), to take the entry off once the server took the comment (dropUnsent()), or
// let it be unsent again where it refused (sendFailed()).
let sendingId = null;

export function armSending(id) {
  const all = unsentEntries();
  if (all[id]) {
    all[id] = { ...all[id], sending: Date.now() };
    write(all);
  }
  sendingId = id;
  // Nothing took it in this turn (the box sent nothing): it is let go.
  setTimeout(() => sendingId === id && sendFailed(id));
}

export function takeSending() {
  const id = sendingId;
  sendingId = null;
  return id;
}

export function sendFailed(id) {
  if (sendingId === id) {
    sendingId = null;
  }
  const all = unsentEntries();
  if (all[id]?.sending) {
    delete all[id].sending;
    write(all);
  }
}

// A name for a new comment's place: one per box opened.
export const newUnsentId = kind => `${kind}:${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
