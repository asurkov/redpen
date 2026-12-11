// The small pieces every part of the review page builds with: the page and its views alike.

export const byId = id => document.getElementById(id);

// Opens a page of the web apart from the review page. In the Claude app's Browser pane, in the default
// browser, where the user is signed in to the forge, asked of the server (POST open {url}), and in the pane
// only where the server cannot; elsewhere, in a tab of the browser the page is in. isElsewhere: whether it
// goes to another browser, which takes the focus, so the clipboard is written before it opens.
const isInPane = / Claude\//.test(navigator.userAgent);
const reviewName = location.pathname.match(/\/s\/([^/]+)\//)?.[1];
export const outside = {
  isElsewhere: isInPane && Boolean(reviewName),
  open(url) {
    if (!this.isElsewhere || !/^https?:\/\//i.test(url)) {
      return void window.open(url, '_blank', 'noopener');
    }
    fetch(`../../api/${reviewName}/open`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) })
      .then(answer => (answer.ok ? answer.json() : Promise.reject()))
      .then(said => said.opened || Promise.reject())
      .catch(() => window.open(url, '_blank', 'noopener'));
  },
};

// Wires a button to act(event) as it is clicked. An act that goes on after the click (it returns a promise: a
// request to the server, a file shown) holds the button till it is done (heldButton()), so that a second
// click, or a double click, does not do it again; one done at once leaves it as it was.
export function actOnClick(made, act) {
  made.addEventListener('click', event => {
    if (made.classList.contains('acting')) {
      return;
    }
    const done = act(event);
    if (typeof done?.then === 'function') {
      heldButton(made, true);
      const release = () => heldButton(made, false);
      done.then(release, release);
    }
  });
  return made;
}

// Holds a button while what it does is under way, or lets it go: held, it is faded and takes no click
// (.acting, actions.css), and says it is disabled. Not by its disabled, which the page sets as it draws, by
// what there is to do: letting it go would undo that.
export function heldButton(made, isHeld) {
  made.classList.toggle('acting', isHeld);
  if (isHeld) {
    made.setAttribute('aria-disabled', 'true');
  } else {
    made.removeAttribute('aria-disabled');
  }
}

export function span(kind, text) {
  const made = document.createElement('span');
  made.className = kind;
  made.textContent = text;
  return made;
}

// Puts text on the clipboard, with html its formatted form beside it for where a paste keeps formatting;
// says whether it did. Asked of the browser's clipboard, else by the old command, where the page has not
// the focus the first asks for (a click in a frame of its own).
export async function copied(text, html) {
  try {
    await (html
      ? navigator.clipboard.write([new ClipboardItem({ 'text/plain': new Blob([text], { type: 'text/plain' }), 'text/html': new Blob([html], { type: 'text/html' }) })])
      : navigator.clipboard.writeText(text));
    return true;
  } catch {
    const field = document.body.appendChild(Object.assign(document.createElement('textarea'), { value: text }));
    field.style.cssText = 'position:fixed;left:-999px;top:0';
    field.select();
    const both = event => {
      event.clipboardData.setData('text/plain', text);
      event.clipboardData.setData('text/html', html);
      event.preventDefault();
    };
    if (html) {
      document.addEventListener('copy', both);
    }
    let isDone = false;
    try {
      isDone = document.execCommand('copy');
    } catch {
      // No clipboard at all.
    }
    document.removeEventListener('copy', both);
    field.remove();
    return isDone;
  }
}

// A menu under a button: its items, each {label, note, title, isChosen, act}, or null for a line between
// two groups. One is open at a time; a choice, a click elsewhere, Esc or the button again closes it.
let openedMenu = null;

export function closeMenu() {
  openedMenu?.close();
}

export function toggleMenu(owner, items) {
  const wasOwner = openedMenu?.owner === owner;
  closeMenu();
  if (wasOwner) {
    return;
  }
  const menu = document.body.appendChild(Object.assign(document.createElement('div'), { className: 'menu' }));
  menu.setAttribute('role', 'menu');
  for (const item of items) {
    if (!item) {
      menu.appendChild(document.createElement('hr'));
      continue;
    }
    const made = menu.appendChild(Object.assign(document.createElement('button'), { className: item.isChosen ? 'chosen' : '' }));
    made.setAttribute('role', 'menuitem');
    made.append(span('label', item.label), ...(item.note ? [span('note', item.note)] : []));
    made.title = item.title || '';
    made.disabled = Boolean(item.isOff);
    made.addEventListener('click', () => {
      closeMenu();
      item.act();
    });
  }
  // Under the button, kept within the page: from its left edge, or its right one where that has no room.
  const anchor = owner.getBoundingClientRect();
  menu.style.top = `${Math.min(anchor.bottom + 4, innerHeight - menu.offsetHeight - 8)}px`;
  menu.style.left = `${Math.max(8, Math.min(anchor.left, innerWidth - menu.offsetWidth - 8))}px`;
  const onPointer = event => !menu.contains(event.target) && !owner.contains(event.target) && closeMenu();
  const onKey = event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeMenu();
      owner.focus();
    }
  };
  document.addEventListener('pointerdown', onPointer, true);
  document.addEventListener('keydown', onKey, true);
  window.addEventListener('blur', closeMenu);
  owner.setAttribute('aria-expanded', 'true');
  openedMenu = {
    owner,
    close() {
      document.removeEventListener('pointerdown', onPointer, true);
      document.removeEventListener('keydown', onKey, true);
      window.removeEventListener('blur', closeMenu);
      owner.setAttribute('aria-expanded', 'false');
      menu.remove();
      openedMenu = null;
    },
  };
  menu.querySelector('button:not(:disabled)')?.focus();
}
