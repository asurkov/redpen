// The drawers: Commit, the overview and History, all one kind. Each is opened by its header button, and
// one is open at a time: another one's button closes it. Its button again, its ✕ or Esc closes it. Each
// drawer keeps its own content and what it does as it opens and closes; the page's keys go on working
// beside it.
// The overview and History are read beside the code: docked at the page's right, the code narrower
// beside them, while the code keeps codeRoom beside them; with less room they float over the code's right
// side. Commit, done and gone, takes no room of the code: a popover under its button, whatever the width.
import { byId } from './ui.js';

const drawers = new Map();
const drawerWidth = 360;
const codeRoom = 760;
// What the page lends: its queue, which a button's click runs in; and whether a key is a field's own
// (Esc in a comment box drops the comment, not the drawer).
let page = { queue: work => work(), isTyping: () => false };

export function startDrawers(lent) {
  page = lent;
  document.addEventListener('keydown', event => {
    const open = shownDrawer();
    if (event.key === 'Escape' && open && !event.isComposing && !page.isTyping(event)) {
      event.preventDefault();
      event.stopPropagation();
      closeDrawer(open);
    }
  }, true);
  new ResizeObserver(fit).observe(byId('work'));
  window.addEventListener('resize', fit);
}

// A drawer, by its element's id: its button is `<id>Button`, its ✕ the .drawerClose in its head. onOpen
// draws it, each time it opens or is shown again; onClose lets go of what it held.
export function addDrawer(name, { onOpen = () => {}, onClose = () => {} } = {}) {
  const drawer = { element: byId(name), button: byId(`${name}Button`), onOpen, onClose };
  drawers.set(name, drawer);
  drawer.button.setAttribute('aria-controls', name);
  drawer.button.setAttribute('aria-expanded', 'false');
  drawer.button.addEventListener('click', () => page.queue(() => (drawer.element.hidden ? showDrawer(name) : closeDrawer(name))));
  drawer.element.querySelector('.drawerClose').addEventListener('click', () => closeDrawer(name));
}

// The open drawer's name, or null.
export function shownDrawer() {
  return [...drawers].find(([, drawer]) => !drawer.element.hidden)?.[0] ?? null;
}

// Opens a drawer, the one open before closed; or, open already, draws it again.
export async function showDrawer(name) {
  const open = shownDrawer();
  if (open && open !== name) {
    closeDrawer(open);
  }
  const drawer = drawers.get(name);
  drawer.element.hidden = false;
  fit();
  mark(drawer, true);
  await drawer.onOpen();
}

export function closeDrawer(name) {
  const drawer = drawers.get(name);
  if (drawer.element.hidden) {
    return;
  }
  // The keys stay on the page: on the button, if they were in the drawer.
  const hadFocus = drawer.element.contains(document.activeElement);
  drawer.element.hidden = true;
  mark(drawer, false);
  if (hadFocus) {
    drawer.button.focus({ preventScroll: true });
  }
  drawer.onClose();
}

function mark(drawer, isOpen) {
  drawer.button.classList.toggle('chosen', isOpen);
  drawer.button.setAttribute('aria-expanded', String(isOpen));
}

// The open drawer, docked or floating by the code's room; a popover, under its button, within the window.
function fit() {
  const open = shownDrawer();
  if (!open) {
    return;
  }
  const { element, button } = drawers.get(open);
  if (element.classList.contains('popover')) {
    const under = button.getBoundingClientRect();
    element.style.setProperty('--popTop', `${Math.round(under.bottom + 6)}px`);
    // Its right edge at the button's, as far left as the window lets it, its width min(380px, 100vw - 16px).
    const width = Math.min(380, innerWidth - 16);
    element.style.setProperty('--popRight', `${Math.max(8, Math.round(Math.min(innerWidth - under.right, innerWidth - width - 8)))}px`);
    return;
  }
  // The code's width with the drawer floating, which docking narrows by the drawer.
  const room = byId('work').getBoundingClientRect().width + (element.classList.contains('floating') ? 0 : element.offsetWidth);
  element.classList.toggle('floating', room - drawerWidth < codeRoom);
}
