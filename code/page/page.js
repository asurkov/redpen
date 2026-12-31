// The review page: the session's files, the one open in the diff editor, and what is done to them.
import { DiffView, button, commentWords, copyButton, draftEdit, draftTitle, isNestedReply, loaded, marked, modeButtons, openFolded, threadBox, threadTurn, turnChip, whoSaid } from './editor.js';
import { addDrawer, closeDrawer, showDrawer, startDrawers } from './drawers.js';
import { forgeOf } from './forges.js';
import { between, headingLine, isRewrite, standingPlace } from './places.js';
import { actOnClick, byId, copied, outside, span, toggleMenu } from './ui.js';
import { keepChoice, keptChoices, pickView } from './views/index.js';
import { createCodeView } from './views/code.js';
import { createRenderedView } from './views/rendered.js';
import { imagesView } from './views/images.js';
import { createNoteView } from './views/note.js';
import { dropUnsent, pruneUnsent, raiseUnsent, sendFailed, takeSending, unsentList, unsentOf } from './unsent.js';

const session = location.pathname.split('/').at(-2);
const api = `../../api/${session}`;

// Each view shows the changes between two of a file's three texts, and what can be done to them:
// [action, label, key] for a change, the key where the page's key does it to the current change. Reviewed
// picks the one a file shows in (state.view): off, Pending, what is still to review; on, All, everything,
// each change with what its review comes to (reviewSteps() in views/code.js). A file with nothing pending
// shows in All either way.
const views = {
  pending: {
    left: 'base',
    right: 'disk',
    // A change is accepted, or revised (Revise, in its bar): what is not wanted is said to the agent, which
    // takes it back, or put right by hand (Edit, in the file bar). The page has no Reject.
    changeActions: [['accept', 'Accept', 'a']],
    fileActions: [['accept', 'Accept file', 'main']],
    none: 'Nothing is pending: every change is accepted.',
  },
  all: {
    left: 'orig',
    right: 'disk',
    changeActions: [],
    fileActions: [],
    none: 'The session changed no file.',
  },
};
// What is done to all that is accepted of a file, in All beside what is pending of it.
const acceptedFileActions = [['unaccept', 'Unaccept file']];
// What History says of each action: Rejected for one of before, when the page had Reject.
const doneWords = { accept: 'Accepted', reject: 'Rejected', unaccept: 'Unaccepted', edit: 'Edited' };
// How many closed rounds the Rounds menu lists before "N older rounds…".
const shownRounds = 10;
// The two texts each action reads, whatever view it is asked from (review.py's actions): a rendered doc
// accepts and unaccepts from one view, its ends not the tab's.
const actionSides = { accept: ['base', 'disk'], unaccept: ['orig', 'base'] };
// The icons buttons show in place of their words where the room is short, and the Rendered toggle's, Find's and the
// commit message's Redraft and Edit at all times: Icons8's iOS line icons (https://icons8.com), each a path on a 50 by 50 grid.
const iconPaths = {
  find: 'M 21 3 C 11.621094 3 4 10.621094 4 20 C 4 29.378906 11.621094 37 21 37 C 24.710938 37 28.140625 35.804688 30.9375 33.78125 L 44.09375 46.90625 L 46.90625 44.09375 L 33.90625 31.0625 C 36.460938 28.085938 38 24.222656 38 20 C 38 10.621094 30.378906 3 21 3 Z M 21 5 C 29.296875 5 36 11.703125 36 20 C 36 28.296875 29.296875 35 21 35 C 12.703125 35 6 28.296875 6 20 C 6 11.703125 12.703125 5 21 5 Z',
  files: 'M 2 6 A 1.0001 1.0001 0 0 0 1 7 L 1 43 A 1.0001 1.0001 0 0 0 2 44 L 48 44 A 1.0001 1.0001 0 0 0 49 43 L 49 7 A 1.0001 1.0001 0 0 0 48 6 L 2 6 z M 3 8 L 47 8 L 47 42 L 3 42 L 3 8 z M 6 10 A 1.0001 1.0001 0 0 0 5 11 L 5 39 A 1.0001 1.0001 0 0 0 6 40 L 10 40 A 1.0001 1.0001 0 0 0 11 39 L 11 11 A 1.0001 1.0001 0 0 0 10 10 L 6 10 z M 7 12 L 9 12 L 9 38 L 7 38 L 7 12 z',
  unchanged: 'M 35 6 C 33.355469 6 32 7.355469 32 9 L 32 12.5 L 18 23 L 18 21 C 18 19.355469 16.644531 18 15 18 L 3 18 C 1.355469 18 0 19.355469 0 21 L 0 29 C 0 30.644531 1.355469 32 3 32 L 15 32 C 16.644531 32 18 30.644531 18 29 L 18 27 L 32 37.5 L 32 41 C 32 42.644531 33.355469 44 35 44 L 47 44 C 48.644531 44 50 42.644531 50 41 L 50 33 C 50 31.355469 48.644531 30 47 30 L 35 30 C 33.355469 30 32 31.355469 32 33 L 32 35 L 18.6875 25 L 32 15 L 32 17 C 32 18.644531 33.355469 20 35 20 L 47 20 C 48.644531 20 50 18.644531 50 17 L 50 9 C 50 7.355469 48.644531 6 47 6 Z M 35 8 L 47 8 C 47.554688 8 48 8.445313 48 9 L 48 17 C 48 17.554688 47.554688 18 47 18 L 35 18 C 34.445313 18 34 17.554688 34 17 L 34 9 C 34 8.445313 34.445313 8 35 8 Z M 3 20 L 15 20 C 15.554688 20 16 20.445313 16 21 L 16 29 C 16 29.554688 15.554688 30 15 30 L 3 30 C 2.445313 30 2 29.554688 2 29 L 2 21 C 2 20.445313 2.445313 20 3 20 Z M 35 32 L 47 32 C 47.554688 32 48 32.445313 48 33 L 48 41 C 48 41.554688 47.554688 42 47 42 L 35 42 C 34.445313 42 34 41.554688 34 41 L 34 33 C 34 32.445313 34.445313 32 35 32 Z',
  reviewed: 'M 37.90625 8.96875 C 37.863281 8.976563 37.820313 8.988281 37.78125 9 C 37.554688 9.054688 37.355469 9.1875 37.21875 9.375 L 12.9375 38.5 L 1.71875 27.28125 C 1.320313 26.882813 0.679688 26.882813 0.28125 27.28125 C -0.117188 27.679688 -0.117188 28.320313 0.28125 28.71875 L 12.28125 40.71875 C 12.484375 40.921875 12.765625 41.03125 13.050781 41.011719 C 13.339844 40.992188 13.605469 40.851563 13.78125 40.625 L 38.78125 10.625 C 39.058594 10.3125 39.113281 9.863281 38.917969 9.492188 C 38.722656 9.125 38.320313 8.914063 37.90625 8.96875 Z M 48.90625 8.96875 C 48.863281 8.976563 48.820313 8.988281 48.78125 9 C 48.554688 9.054688 48.355469 9.1875 48.21875 9.375 L 23.9375 38.5 L 21.375 35.96875 C 21.132813 35.671875 20.746094 35.535156 20.371094 35.621094 C 20 35.707031 19.707031 36 19.621094 36.371094 C 19.535156 36.746094 19.671875 37.132813 19.96875 37.375 L 23.28125 40.71875 C 23.484375 40.921875 23.765625 41.03125 24.050781 41.011719 C 24.339844 40.992188 24.605469 40.851563 24.78125 40.625 L 49.78125 10.625 C 50.058594 10.3125 50.113281 9.863281 49.917969 9.492188 C 49.722656 9.125 49.320313 8.914063 48.90625 8.96875 Z',
  overview: 'M 7 2 L 7 48 L 43 48 L 43 2 Z M 9 4 L 41 4 L 41 46 L 9 46 Z M 29.984375 8.984375 C 29.433594 8.996094 28.992188 9.449219 29 10 L 29 39 C 28.996094 39.359375 29.183594 39.695313 29.496094 39.878906 C 29.808594 40.058594 30.191406 40.058594 30.503906 39.878906 C 30.816406 39.695313 31.003906 39.359375 31 39 L 31 10 C 31.003906 9.730469 30.898438 9.46875 30.707031 9.277344 C 30.515625 9.085938 30.253906 8.980469 29.984375 8.984375 Z M 14 11 C 13.640625 10.996094 13.304688 11.183594 13.121094 11.496094 C 12.941406 11.808594 12.941406 12.191406 13.121094 12.503906 C 13.304688 12.816406 13.640625 13.003906 14 13 L 25 13 C 25.359375 13.003906 25.695313 12.816406 25.878906 12.503906 C 26.058594 12.191406 26.058594 11.808594 25.878906 11.496094 C 25.695313 11.183594 25.359375 10.996094 25 11 Z M 35 11 C 34.640625 10.996094 34.304688 11.183594 34.121094 11.496094 C 33.941406 11.808594 33.941406 12.191406 34.121094 12.503906 C 34.304688 12.816406 34.640625 13.003906 35 13 L 36 13 C 36.359375 13.003906 36.695313 12.816406 36.878906 12.503906 C 37.058594 12.191406 37.058594 11.808594 36.878906 11.496094 C 36.695313 11.183594 36.359375 10.996094 36 11 Z M 14 19 C 13.640625 18.996094 13.304688 19.183594 13.121094 19.496094 C 12.941406 19.808594 12.941406 20.191406 13.121094 20.503906 C 13.304688 20.816406 13.640625 21.003906 14 21 L 25 21 C 25.359375 21.003906 25.695313 20.816406 25.878906 20.503906 C 26.058594 20.191406 26.058594 19.808594 25.878906 19.496094 C 25.695313 19.183594 25.359375 18.996094 25 19 Z M 35 19 C 34.640625 18.996094 34.304688 19.183594 34.121094 19.496094 C 33.941406 19.808594 33.941406 20.191406 34.121094 20.503906 C 34.304688 20.816406 34.640625 21.003906 35 21 L 36 21 C 36.359375 21.003906 36.695313 20.816406 36.878906 20.503906 C 37.058594 20.191406 37.058594 19.808594 36.878906 19.496094 C 36.695313 19.183594 36.359375 18.996094 36 19 Z M 14 27 C 13.640625 26.996094 13.304688 27.183594 13.121094 27.496094 C 12.941406 27.808594 12.941406 28.191406 13.121094 28.503906 C 13.304688 28.816406 13.640625 29.003906 14 29 L 25 29 C 25.359375 29.003906 25.695313 28.816406 25.878906 28.503906 C 26.058594 28.191406 26.058594 27.808594 25.878906 27.496094 C 25.695313 27.183594 25.359375 26.996094 25 27 Z M 35 27 C 34.640625 26.996094 34.304688 27.183594 34.121094 27.496094 C 33.941406 27.808594 33.941406 28.191406 34.121094 28.503906 C 34.304688 28.816406 34.640625 29.003906 35 29 L 36 29 C 36.359375 29.003906 36.695313 28.816406 36.878906 28.503906 C 37.058594 28.191406 37.058594 27.808594 36.878906 27.496094 C 36.695313 27.183594 36.359375 26.996094 36 27 Z M 14 35 C 13.640625 34.996094 13.304688 35.183594 13.121094 35.496094 C 12.941406 35.808594 12.941406 36.191406 13.121094 36.503906 C 13.304688 36.816406 13.640625 37.003906 14 37 L 25 37 C 25.359375 37.003906 25.695313 36.816406 25.878906 36.503906 C 26.058594 36.191406 26.058594 35.808594 25.878906 35.496094 C 25.695313 35.183594 25.359375 34.996094 25 35 Z M 35 35 C 34.640625 34.996094 34.304688 35.183594 34.121094 35.496094 C 33.941406 35.808594 33.941406 36.191406 34.121094 36.503906 C 34.304688 36.816406 34.640625 37.003906 35 37 L 36 37 C 36.359375 37.003906 36.695313 36.816406 36.878906 36.503906 C 37.058594 36.191406 37.058594 35.808594 36.878906 35.496094 C 36.695313 35.183594 36.359375 34.996094 36 35 Z',
  history: 'M 7.90625 0.96875 C 7.863281 0.976563 7.820313 0.988281 7.78125 1 C 7.316406 1.105469 6.988281 1.523438 7 2 L 7 12 L 17 12 C 17.359375 12.003906 17.695313 11.816406 17.878906 11.503906 C 18.058594 11.191406 18.058594 10.808594 17.878906 10.496094 C 17.695313 10.183594 17.359375 9.996094 17 10 L 10.34375 10 C 14.105469 6.304688 19.269531 4 25 4 C 36.664063 4 46 13.335938 46 25 C 46 36.664063 36.664063 46 25 46 C 13.335938 46 4 36.664063 4 25 C 4 21.566406 4.847656 18.207031 6.28125 15.34375 L 4.5 14.4375 C 2.933594 17.574219 2 21.234375 2 25 C 2 37.734375 12.265625 48 25 48 C 37.734375 48 48 37.734375 48 25 C 48 12.265625 37.734375 2 25 2 C 18.777344 2 13.117188 4.496094 9 8.5 L 9 2 C 9.011719 1.710938 8.894531 1.433594 8.6875 1.238281 C 8.476563 1.039063 8.191406 0.941406 7.90625 0.96875 Z M 24 9 L 24 23.28125 C 23.402344 23.628906 23 24.261719 23 25 C 23 25.171875 23.019531 25.339844 23.0625 25.5 L 16.28125 32.28125 L 17.71875 33.71875 L 24.5 26.9375 C 24.660156 26.980469 24.828125 27 25 27 C 26.105469 27 27 26.105469 27 25 C 27 24.261719 26.597656 23.628906 26 23.28125 L 26 9 Z',
  comment: 'M 25 3.0703125 C 12.415167 3.0703125 2.0703125 11.925365 2.0703125 23 C 2.0703125 29.427318 5.6219606 35.086611 11 38.712891 C 10.9916 38.928457 11.008101 39.280691 10.726562 40.324219 C 10.377821 41.617047 9.6731852 43.431687 8.2402344 45.464844 A 0.92959293 0.92959293 0 0 0 8.9960938 46.929688 C 15.173361 46.956575 18.748849 42.904801 19.304688 42.251953 C 21.133469 42.659115 23.028437 42.929687 25 42.929688 C 37.583869 42.929688 47.929688 34.074694 47.929688 23 C 47.929688 11.925306 37.583869 3.0703125 25 3.0703125 z M 25 4.9296875 C 36.716131 4.9296875 46.070312 13.088694 46.070312 23 C 46.070312 32.911306 36.716131 41.070312 25 41.070312 C 22.998026 41.070312 21.063469 40.831229 19.230469 40.384766 A 0.92959293 0.92959293 0 0 0 18.285156 40.705078 C 18.285156 40.705078 15.394898 43.984833 10.787109 44.759766 C 11.62014 43.264901 12.235187 41.869931 12.521484 40.808594 C 12.920492 39.329422 12.925781 38.326172 12.925781 38.326172 A 0.92959293 0.92959293 0 0 0 12.494141 37.541016 C 7.2672049 34.227589 3.9296875 28.943265 3.9296875 23 C 3.9296875 13.088635 13.282833 4.9296875 25 4.9296875 z M 14 16 A 1.0001 1.0001 0 1 0 14 18 L 36 18 A 1.0001 1.0001 0 1 0 36 16 L 14 16 z M 10 22 A 1.0001 1.0001 0 1 0 10 24 L 27 24 A 1.0001 1.0001 0 1 0 27 22 L 10 22 z M 33 22 A 1.0001 1.0001 0 1 0 33 24 L 40 24 A 1.0001 1.0001 0 1 0 40 22 L 33 22 z M 14 28 A 1.0001 1.0001 0 1 0 14 30 L 36 30 A 1.0001 1.0001 0 1 0 36 28 L 14 28 z',
  rendered: 'M32.41,3H7v44h17.29c-0.81-0.71-1.5-1.4-2.06-2H9V5h22v10h10v16.09c0.7,0.27,1.36,0.6,2,0.96V13.59L32.41,3z M33,13V6.42 L39.59,13H33z M36,50c-7.6,0-13.6-8.1-13.8-8.4L21.8,41l0.4-0.6C22.4,40.1,28.4,32,36,32s13.6,8.1,13.8,8.4l0.4,0.6l-0.4,0.6 C49.6,41.9,43.6,50,36,50z M24.3,41c1.5,1.8,6.2,7,11.7,7s10.3-5.2,11.7-7c-1.4-1.8-6.2-7-11.7-7S25.7,39.2,24.3,41z M36,47 c-3.3,0-6-2.7-6-6s2.7-6,6-6s6,2.7,6,6S39.3,47,36,47z M36,37c-2.2,0-4,1.8-4,4s1.8,4,4,4s4-1.8,4-4S38.2,37,36,37z M34,41 c0,1.1,0.9,2,2,2s2-0.9,2-2s-0.9-2-2-2S34,39.9,34,41z',
  edit: 'M 43.125 2 C 41.878906 2 40.636719 2.488281 39.6875 3.4375 L 38.875 4.25 L 45.75 11.125 C 45.746094 11.128906 46.5625 10.3125 46.5625 10.3125 C 48.464844 8.410156 48.460938 5.335938 46.5625 3.4375 C 45.609375 2.488281 44.371094 2 43.125 2 Z M 37.34375 6.03125 C 37.117188 6.0625 36.90625 6.175781 36.75 6.34375 L 4.3125 38.8125 C 4.183594 38.929688 4.085938 39.082031 4.03125 39.25 L 2.03125 46.75 C 1.941406 47.09375 2.042969 47.457031 2.292969 47.707031 C 2.542969 47.957031 2.90625 48.058594 3.25 47.96875 L 10.75 45.96875 C 10.917969 45.914063 11.070313 45.816406 11.1875 45.6875 L 43.65625 13.25 C 44.054688 12.863281 44.058594 12.226563 43.671875 11.828125 C 43.285156 11.429688 42.648438 11.425781 42.25 11.8125 L 9.96875 44.09375 L 5.90625 40.03125 L 38.1875 7.75 C 38.488281 7.460938 38.578125 7.011719 38.410156 6.628906 C 38.242188 6.246094 37.855469 6.007813 37.4375 6.03125 C 37.40625 6.03125 37.375 6.03125 37.34375 6.03125 Z',
  redraft: 'M 20 4 C 15.054688 4 11 8.054688 11 13 L 11 35.5625 L 5.71875 30.28125 L 4.28125 31.71875 L 11.28125 38.71875 L 12 39.40625 L 12.71875 38.71875 L 19.71875 31.71875 L 18.28125 30.28125 L 13 35.5625 L 13 13 C 13 9.144531 16.144531 6 20 6 L 31 6 L 31 4 Z M 38 10.59375 L 37.28125 11.28125 L 30.28125 18.28125 L 31.71875 19.71875 L 37 14.4375 L 37 37 C 37 40.855469 33.855469 44 30 44 L 19 44 L 19 46 L 30 46 C 34.945313 46 39 41.945313 39 37 L 39 14.4375 L 44.28125 19.71875 L 45.71875 18.28125 L 38.71875 11.28125 Z',
  flat: 'M 2.8125 7 C 2.335938 7.089844 1.992188 7.511719 2 8 L 2 12 C 2 12.550781 2.449219 13 3 13 L 7 13 C 7.550781 13 8 12.550781 8 12 L 8 8 C 8 7.449219 7.550781 7 7 7 L 3 7 C 2.96875 7 2.9375 7 2.90625 7 C 2.875 7 2.84375 7 2.8125 7 Z M 4 9 L 6 9 L 6 11 L 4 11 Z M 10.71875 9 C 10.167969 9.078125 9.78125 9.589844 9.859375 10.140625 C 9.9375 10.691406 10.449219 11.078125 11 11 L 47 11 C 47.359375 11.003906 47.695313 10.816406 47.878906 10.503906 C 48.058594 10.191406 48.058594 9.808594 47.878906 9.496094 C 47.695313 9.183594 47.359375 8.996094 47 9 L 11 9 C 10.96875 9 10.9375 9 10.90625 9 C 10.875 9 10.84375 9 10.8125 9 C 10.78125 9 10.75 9 10.71875 9 Z M 2.8125 17 C 2.335938 17.089844 1.992188 17.511719 2 18 L 2 22 C 2 22.550781 2.449219 23 3 23 L 7 23 C 7.550781 23 8 22.550781 8 22 L 8 18 C 8 17.449219 7.550781 17 7 17 L 3 17 C 2.96875 17 2.9375 17 2.90625 17 C 2.875 17 2.84375 17 2.8125 17 Z M 4 19 L 6 19 L 6 21 L 4 21 Z M 10.71875 19 C 10.167969 19.078125 9.78125 19.589844 9.859375 20.140625 C 9.9375 20.691406 10.449219 21.078125 11 21 L 47 21 C 47.359375 21.003906 47.695313 20.816406 47.878906 20.503906 C 48.058594 20.191406 48.058594 19.808594 47.878906 19.496094 C 47.695313 19.183594 47.359375 18.996094 47 19 L 11 19 C 10.96875 19 10.9375 19 10.90625 19 C 10.875 19 10.84375 19 10.8125 19 C 10.78125 19 10.75 19 10.71875 19 Z M 2.8125 27 C 2.335938 27.089844 1.992188 27.511719 2 28 L 2 32 C 2 32.550781 2.449219 33 3 33 L 7 33 C 7.550781 33 8 32.550781 8 32 L 8 28 C 8 27.449219 7.550781 27 7 27 L 3 27 C 2.96875 27 2.9375 27 2.90625 27 C 2.875 27 2.84375 27 2.8125 27 Z M 4 29 L 6 29 L 6 31 L 4 31 Z M 10.71875 29 C 10.167969 29.078125 9.78125 29.589844 9.859375 30.140625 C 9.9375 30.691406 10.449219 31.078125 11 31 L 47 31 C 47.359375 31.003906 47.695313 30.816406 47.878906 30.503906 C 48.058594 30.191406 48.058594 29.808594 47.878906 29.496094 C 47.695313 29.183594 47.359375 28.996094 47 29 L 11 29 C 10.96875 29 10.9375 29 10.90625 29 C 10.875 29 10.84375 29 10.8125 29 C 10.78125 29 10.75 29 10.71875 29 Z M 2.8125 37 C 2.335938 37.089844 1.992188 37.511719 2 38 L 2 42 C 2 42.550781 2.449219 43 3 43 L 7 43 C 7.550781 43 8 42.550781 8 42 L 8 38 C 8 37.449219 7.550781 37 7 37 L 3 37 C 2.96875 37 2.9375 37 2.90625 37 C 2.875 37 2.84375 37 2.8125 37 Z M 4 39 L 6 39 L 6 41 L 4 41 Z M 10.71875 39 C 10.167969 39.078125 9.78125 39.589844 9.859375 40.140625 C 9.9375 40.691406 10.449219 41.078125 11 41 L 47 41 C 47.359375 41.003906 47.695313 40.816406 47.878906 40.503906 C 48.058594 40.191406 48.058594 39.808594 47.878906 39.496094 C 47.695313 39.183594 47.359375 38.996094 47 39 L 11 39 C 10.96875 39 10.9375 39 10.90625 39 C 10.875 39 10.84375 39 10.8125 39 C 10.78125 39 10.75 39 10.71875 39 Z',
};
// The most lines changed, added and removed, the editor is given to compare: a file of 19,000 took
// it 2.5 seconds, and it gives up at 5.
const comparedLines = 20000;
// Where the page keeps the last rebase of the review it told of.
const toldRebase = `redpenRebase:${session}`;
const steps = { n: 'next', j: 'next', 'Alt+ArrowDown': 'next', p: 'previous', k: 'previous', 'Alt+ArrowUp': 'previous' };

// Whether the threads resolved on a PR's or a CL's forge show, for every review.
const keptResolvedShown = 'redpen.resolvedShown';
const state = {
  view: 'pending',
  files: [],
  comments: [],
  // The comments with what followed them, Claude's answers too: what the editor and the strip show.
  threads: [],
  // All the review's threads, those resolved on the forge too; threads is those the page shows (shownThreads()).
  allThreads: [],
  showResolved: localStorage.getItem(keptResolvedShown) === 'yes',
  // When a comment made now reaches Claude: 'now', 'turn' or 'message' (goesWords()).
  delivery: 'message',
  // The one the review's comments go to and its answers come from, by name: Claude or Codex.
  agent: 'Claude',
  // The thread last stepped to, by its id.
  thread: null,
  // Whether the reader stepped on from that thread to a change: its place among the threads shows no more
  // (threadPlace()), and ‹ and › still go on from it.
  isThreadLeft: false,
  // Whether the user pressed the count of all the threads, to list and step through them all though some are
  // to do (isSteppingAll()): kept till the page is loaded again.
  isAllChosen: false,
  // A PR review's drafts for GitHub that a push would send.
  toPush: 0,
  // The open file: its key, what the server sent for it, its signature then, and whether the editor
  // shows its two texts.
  key: null,
  opened: null,
  signature: null,
  isText: false,
  // Whether All shows its diff, as Pending and Accepted do: added lines green, removed ones red; else (d)
  // the file as it is, its changes marked in the margin.
  isAllDiffShown: true,
  // Whether the review is a git review, its changes anyone's.
  isGit: false,
  // What its kind offers: the full tree, a work tree to list.
  hasTree: true,
  // A closed round, what a commit took of the session's changes: to read, nothing to do to it. The rounds
  // the session's commits closed, the newest first, and the one this page is of (none: the current one).
  isReadOnly: false,
  // Whether the newer text is the file itself, which Edit writes; and the edit under way (startEdit()): the
  // file's key, its text and that text's hash as it began, the file's signature as last looked at, and
  // whether the file changed on disk since.
  canEdit: false,
  edit: null,
  rounds: [],
  round: null,
  // A PR's or a CL's views, a page each, which the versions' button switches between (viewItems()): [{name,
  // label, note, title, isChosen, id, item, isOld, hint, isOff}] (views() in plugins/revisions.py).
  changeViews: [],
  // The views the user chose in the file bar's switch, by name (rendered: a Markdown file shows rendered),
  // as kept for every review's page and apart for the doc page; whether the page is the doc page, a
  // review of docs alone laid out as a doc to read (layPage()); the views the switch offers for the open
  // file, and the one it shows in (views/); whether the rendered view shows (its own, views/rendered.js).
  chosen: new Set(),
  isDocPage: false,
  // The view whose two texts the open file's source compares: the tab's; on the doc page, which has no
  // tabs, what is pending of the file, else all of it.
  sourceView: 'pending',
  // Whether the list shows the changed files flat, one under another with their folders, not in their tree:
  // kept per kind of page, flat on the doc page until turned off there.
  isFlat: false,
  offered: [],
  shown: null,
  isRenderedShown: false,
  // The open file rendered, as the server placed it in the source: its key, where each rendered change's
  // lines are and what accepting it takes ({key: {left, right, spans}}), the source's changes that do
  // not render, and where the right text's blocks are (see threadSpots()); null where none is shown.
  rendered: null,
  // The comment or reply being written under the rendered doc: its target (the lines of a change, or
  // the file) or the thread it replies in, and the text so far; and what the threads under it were
  // drawn of.
  renderedReply: null,
  renderedDrawn: '',
  // The overview's place opened last, a block or a change it leaves out ({key, side, start, end}): the
  // rendered doc marks its blocks while the drawer is open.
  outlined: null,
  // The files whose diff the editor gave up on, by key, view and signature; and those whose diff was
  // asked for all the same, by key.
  givenUpFiles: new Set(),
  forcedDiffs: new Set(),
  areOthersOpen: false,
  // What the doc page's list has beside the review's own files, by the session at work (related(), review.py).
  related: { session: null, sessionTitle: null, docs: [], reviews: [], older: 0 },
  // Whether the fold of the generated files is open.
  areGeneratedOpen: false,
  // The list's folders folded by hand, by their paths with the closing slash; and of those with no
  // changed file in them, the ones opened by hand.
  closedFolders: new Set(),
  openedFolders: new Set(),
  // The tree: the folder it starts from, as the server said it (none: the changed files' own folder,
  // and nothing else of the folders); what the folders read hold, by their paths ({folders, files,
  // more}); and how many reads found them changed. A folder shows its changed files alone, the rest
  // behind "N more", unless widened or narrowed by hand; with the unchanged files shown, a folder
  // holding a changed file starts widened.
  areUnchangedShown: false,
  // Show since: the file, by its key, shown in Pending though Reviewed is on, what changed in it since the
  // text accepted alone.
  sinceKey: null,
  // Whether the open file shows in Pending though Reviewed is on, its whole change too big to compare.
  isSinceForSize: false,
  // The folders gone with the files deleted from them, by their paths with the closing slash.
  goneFolders: new Set(),
  top: null,
  folders: new Map(),
  foldersRead: 0,
  widenedFolders: new Set(),
  narrowedFolders: new Set(),
  // The unchanged file open, by its path, instead of a changed one, and the hash of its text shown.
  plain: null,
  plainSha: null,
  // When the review was last carried over to another base commit, as the server said it.
  rebase: null,
  // The overview Claude wrote, as last read; what it was read for (the overview's and the files'
  // signatures), read again when that changes while the drawer is open; and the block stepped to, by
  // its place among all the blocks.
  outline: null,
  // The comment or reply being written under an overview item: its title and the text so far.
  itemReply: null,
  // A PR's review: whether the review is one, its drawer then the Review (layReviewButton()); its text
  // being edited there, the text so far; and whether the changes by purpose show under it, once the user
  // folded or unfolded them.
  isPrReview: false,
  textEdit: null,
  isPurposeOpen: null,
  // What the review is submitted as, by GitHub's name for it, and whether Submit waits for its second click.
  reviewEvent: 'COMMENT',
  isSubmitAsked: false,
  // The comment or reply being written under a folder of the list: its path and the text so far.
  folderReply: null,
  // What Cmd+Z undid, by History's ids, the last undone last: what Cmd+Shift+Z redoes, until the next
  // action.
  redoable: [],
  outlineRead: '',
  outlineStamp: '',
  block: -1,
};
// Where the browser keeps whether the list shows the unchanged files, for every review's page.
const keptUnchangedShown = 'redpenUnchangedShown';
// And whether Reviewed is on: the reviewed files listed and the accepted changes shown, in All.
const keptReviewedShown = 'redpenReviewedShown';
// And whether the list is flat, in a review and in one scoped to docs.
const keptFlat = { review: 'redpenListFlat', docs: 'redpenListFlatDocs' };
// The views a file shows in (views/), each the page's plug-in: the code view, the rendered one over it, the
// images, the note; and the code view's own, the diff editor, and the rendered view.
let fileViews;
let diffView;
let codeView;
let renderedView;
// One request after another: a poll never reads between an action and its redraw.
let chain = Promise.resolve();
const queued = work => (chain = chain.then(work, work));
// The poll's reading of the folders while it runs.
let folderReading = null;
// How many times an action of the page's began or ended: a listing asked for before the last of them may lack
// what it did (lookNow()).
let actionTurns = 0;
// What a POST only asks of the server, changing nothing of the review.
const readingPosts = ['/folders', '/renders', '/quoted/'];

// signal: stops a request whose answer is no more wanted, a file's when another was chosen meanwhile.
async function asked(path, body, signal) {
  if (body && !readingPosts.some(reading => path.startsWith(reading))) {
    actionTurns++;
    try {
      return await answerOf(path, body);
    } finally {
      actionTurns++;
    }
  }
  return answerOf(path, body, signal);
}

async function answerOf(path, body, signal) {
  const response = await fetch(api + path, { signal, ...(body && {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }) });
  const answer = await response.json().catch(() => ({}));
  signal?.throwIfAborted();
  if (!response.ok) {
    throw new Error(answer.error || `The server answered ${response.status}.`);
  }
  // An action done leaves nothing for Cmd+Shift+Z to redo.
  if (['/apply', '/apply-files', '/apply-item', '/accept-all'].includes(path)) {
    state.redoable = [];
  }
  return answer;
}

// The view a file has its change in: the one chosen, but for a file whose accepted change was undone since, the
// file as before the review again: All has nothing of it, and what is still to review, the undoing, is Pending's.
const viewIn = file => (state.view === 'all' && !file.all && file.pending ? 'pending' : state.view);
const changeIn = file => file[viewIn(file)];
// The view's files, the generated ones too, and the open one where it has no change here (isUnchanged: a file
// of the CL's in its view since a patch set, opened by a thread on it); and those the keys step through and
// the list opens one after another, without the generated ones.
const inView = () => state.files.filter(file => changeIn(file) || file.key === state.key && file.isUnchanged);
const listed = () => inView().filter(file => !file.isGenerated);
// A file reviewed in full: changed, and nothing of it pending.
const isReviewed = file => !file.pending && Boolean(file.all);
// What the list shows: the view's files, with Reviewed on the reviewed ones too, faded; and the open one
// though it has nothing in the view (opened by a thread or a link with Reviewed off), faded too.
const shownInList = () => state.files.filter(file => changeIn(file) || file.key === state.key && (file.all || file.isUnchanged));
const nameOf = path => path.slice(path.lastIndexOf('/') + 1);
// A file moved within its folder: renamed, said as its old name, then its new one.
const isRenamedInFolder = file => Boolean(file.movedFrom) && file.movedFrom.slice(0, file.movedFrom.lastIndexOf('/')) === file.path.slice(0, file.path.lastIndexOf('/'));

// The folder all the work's files are under, with its closing slash.
function workRoot() {
  const paths = state.files.filter(file => !file.isOther).map(file => file.path);
  if (!paths.length) {
    return '';
  }
  let root = paths[0].slice(0, paths[0].lastIndexOf('/') + 1);
  while (root && !paths.every(path => path.startsWith(root))) {
    root = root.slice(0, root.lastIndexOf('/', root.length - 2) + 1);
  }
  return root;
}

// A folder's path from the tree's top or the work's folder, with its closing slash; the whole path
// outside them.
function folderShown(path) {
  const root = state.top || workRoot();
  return root && path.startsWith(root) && path !== root ? path.slice(root.length) : path;
}

const shortened = (file, root) => (!file.isOther && root && file.path.startsWith(root) ? file.path.slice(root.length) : file.path);

// The list's order, the tree's: in each folder its folders, then its files, each by name; Claude's own
// and temporary files after the work's.
function treeOrder(a, b) {
  if (a.isOther !== b.isOther) {
    return a.isOther - b.isOther;
  }
  const left = a.path.split('/');
  const right = b.path.split('/');
  // The first place where they part, or where one of them reaches its file's name.
  let at = 0;
  while (left[at] === right[at] && at < left.length - 1 && at < right.length - 1) {
    at++;
  }
  return (at === left.length - 1) - (at === right.length - 1) || left[at].localeCompare(right[at]);
}

// The files as a tree of their folders under root, in the tree's order. A folder holding one folder
// and no file is one row with it, "tests/www/unit", its segments each the name, path and hidden count
// of a folder.
// With what folders were read to hold (the full tree), a folder that isWide(path) shows the rest of
// what it holds too, its files as {path, isPlain}, and is a row of its own; another one says how many
// it leaves out (hidden). A folder with no changed file in it shows all it holds.
function treeOf(files, root, listings, isWide = () => false) {
  const folderAt = (path, name) => ({ path, name, folders: new Map(), files: [], more: 0, hidden: 0, isChanged: false, isWide: false });
  const top = folderAt(root, '');
  // The folder holding a path under root, made with those it is in where there are none yet; all of
  // them marked as holding a changed file, for a changed file's path.
  const folderOf = (path, isChanged = false) => {
    let folder = top;
    folder.isChanged ||= isChanged;
    for (const name of path.slice(root.length).split('/').slice(0, -1)) {
      if (!folder.folders.has(name)) {
        folder.folders.set(name, folderAt(`${folder.path}${name}/`, name));
      }
      folder = folder.folders.get(name);
      folder.isChanged ||= isChanged;
    }
    return folder;
  };
  for (const file of files) {
    folderOf(file.path, true).files.push(file);
  }
  const changed = new Set(files.map(file => file.path));
  // The folders read, a folder before those in it: what a folder shows decides which of those in it
  // are in the tree at all.
  const read = [...listings || []].filter(([path]) => path.startsWith(root)).sort(([a], [b]) => a.length - b.length);
  for (const [path, listing] of read) {
    const folder = path === root ? top : path.slice(root.length, -1).split('/').reduce((up, name) => up?.folders.get(name), top);
    if (!folder) {
      continue;
    }
    const plainFiles = listing.files.filter(name => !changed.has(path + name));
    folder.isWide = !folder.isChanged || isWide(path);
    if (folder.isWide) {
      listing.folders.forEach(name => folderOf(`${path}${name}/`));
      folder.files.push(...plainFiles.map(name => ({ path: path + name, isPlain: true })));
      folder.more = listing.more;
    } else {
      folder.hidden = listing.folders.filter(name => !folder.folders.has(name)).length + plainFiles.length + listing.more;
    }
  }
  const byName = (a, b) => a.name.localeCompare(b.name);
  // A folder with what it holds in order, its folders joined with those they hold alone.
  const ordered = folder => ({
    ...folder,
    files: folder.files.map(file => ({ file, name: nameOf(file.path) })).sort(byName).map(({ file }) => file),
    folders: [...folder.folders.values()].sort(byName).map(joined),
  });
  const joined = folder => {
    let row = { ...folder, segments: [{ name: folder.name, path: folder.path, hidden: folder.hidden }] };
    while (!row.isWide && !row.files.length && row.folders.size === 1) {
      const [only] = row.folders.values();
      row = { ...only, name: `${row.name}/${only.name}`, segments: [...row.segments, { name: only.name, path: only.path, hidden: only.hidden }] };
    }
    return ordered(row);
  };
  return ordered(top);
}

const filesUnder = folder => [...folder.files, ...folder.folders.flatMap(filesUnder)];

// What the page takes up again after loading itself: the view, the file and the line at the top.
const resumed = 'redpenResumed';

// The fields a comment is written in: Monaco's own are not, its hidden input (.inputarea, .ime-text-area) and
// its Find box (a textarea), whose search a drawing anew keeps and which would else hold the file back.
const writtenFields = 'textarea:not(.inputarea, .ime-text-area, .find-widget textarea)';

// Whether the user is writing, which a drawing of the open file anew or a load of the page would take away: a
// comment box open over the code, or a reply in a thread there (DiffView.isWriting()); a field of the page or
// of a frame of it (a rendered doc's comment box is in its frame) that has the keys or holds text, the
// editor's own fields aside (writtenFields); or text selected there.
function isWriting() {
  const docs = [document, ...[...document.querySelectorAll('iframe')].map(frame => {
    try {
      return frame.contentDocument;
    } catch {
      return null;
    }
  }).filter(Boolean)];
  // A field whose text unsent.js keeps (data-unsent) loses nothing to a drawing anew: only its keys count.
  return Boolean(state.edit) || diffView.isWriting() || docs.some(doc => [...doc.querySelectorAll(writtenFields)].some(input => (input.value.trim() && !input.dataset.unsent) || doc.activeElement === input)
    || !(doc.defaultView?.getSelection()?.isCollapsed ?? true));
}

// Says what a poll held back while the user writes (isWriting()), or with nothing says nothing: 'file', the
// open file changed, Show draws it now, the comment being written kept; 'page', the page's code changed,
// which loads it again. Either is done at the first look once the box is closed. 'edited': the file being
// edited (startEdit()) changed on disk, which Save would write over and so refuses.
function drawHeld(held) {
  const note = byId('held');
  note.hidden = !held;
  if (!held || note.dataset.held === held) {
    return;
  }
  note.dataset.held = held;
  note.replaceChildren({
    file: 'This file changed. It is drawn anew once your comment is sent or closed.',
    page: `redpen's page was updated. It loads again once your ${state.edit ? 'edit is saved or cancelled' : 'comment is sent or closed'}.`,
    edited: 'This file changed on disk while you edited it, so Save would lose that change. Copy your text, then Cancel to see the file as it is.',
  }[held]);
  if (held === 'edited') {
    button(note, 'Copy my text', async () => toast(await copied(diffView.editedText()) ? 'Copied the file as you edited it' : 'Copying failed: the page could not reach the clipboard'), 'quiet');
  }
  if (held === 'file') {
    button(note, 'Show now', () => queued(async () => {
      drawHeld(null);
      state.isRedrawHeld = false;
      await show(state.key, 'kept');
      // Drawn so where it left the view (accepted whole, say), it stays while the comment is written.
      state.keptKey = state.key;
    }), 'quiet').title = 'Draw the file as it is now; the comment you are writing stays, on its lines';
  }
}

// Loads the page again, as its code changed, unless the user is writing (isWriting()); says whether. Not
// loaded, it is tried again at the next look.
function loadAgain() {
  if (isWriting()) {
    if (!state.edit?.isChanged) {
      drawHeld('page');
    }
    return false;
  }
  try {
    // Where the view shown is: a file shown rendered opens rendered again, at its first change (none).
    const line = (state.shown?.topLine ? state.shown : codeView).topLine();
    sessionStorage.setItem(resumed, JSON.stringify({ at: location.pathname, key: state.key, line }));
  } catch {
    // Without the storage the page opens as it does the first time.
  }
  location.reload();
  return true;
}

// Takes up what loadAgain() left, once; says whether it did.
async function resume() {
  let left = null;
  try {
    left = JSON.parse(sessionStorage.getItem(resumed));
    sessionStorage.removeItem(resumed);
  } catch {
    return false;
  }
  if (left?.at !== location.pathname || !state.files.some(file => file.key === left.key)) {
    return false;
  }
  await show(left.key, left.line || undefined);
  return true;
}

// Takes the link off the address once it is opened, or passed over: the same link again is then a
// change of the address, and opens it again.
function takeLink() {
  if (location.hash) {
    history.replaceState(null, '', location.pathname + location.search);
  }
}

// Opens what a link into the page names, #<path>[:<line>], the path absolute or from the review's top
// (a range, :<line>-<line>, opens at its first line), or #<path>:#<id>, a place of a doc by its id (a heading,
// a spec's definition: linkedHref()): a file of the review at the line or the place, in a view that
// has it; a file of the tree it has no change in, as it is.
function openLinked() {
  let target;
  try {
    target = decodeURIComponent(location.hash.slice(1));
  } catch {
    return;
  }
  const [, where, line, id] = /^(.*?)(?::(?:(\d+)(?:-\d+)?|#(.+)))?$/.exec(target) || [];
  if (!where) {
    return;
  }
  takeLink();
  const root = state.top || workRoot() || '/';
  const path = where.startsWith('/') ? where : `${root}${where.replace(/^\.\//, '')}`;
  const place = id ? { id } : line ? Number(line) : undefined;
  const file = state.files.find(candidate => candidate.path === path) || state.files.find(candidate => candidate.path.endsWith(`/${where}`));
  if (file) {
    return open({ key: file.key, line: place });
  }
  if (state.top && path.startsWith(state.top)) {
    return queued(() => openPlain(path, place));
  }
  toast(`The review has no file ${where}.`);
}

// The link into the page (openLinked()) to a file, by its path from the review's top, and to a place in it by its id,
// if one is named.
function linkedHref(path, id) {
  const root = state.top || workRoot() || '';
  return `#${encodeURI(root && path.startsWith(root) ? path.slice(root.length) : path)}${id ? `:#${encodeURIComponent(id)}` : ''}`;
}

// How the view stands to the review: when the server last answered the page's read of it, when the read
// under way was asked (0: none is), when the page last looked, and how long the last answer took; whether
// the view may be behind the review (the page loads, came forward, had its looks held back, or its read is
// long in coming or failed), which the page says until the next answer; whether the page was away (came
// forward, or had its looks held back), which has the server look for what changed meanwhile; and what the
// last read failed with.
const reading = { at: 0, asked: 0, looked: Date.now(), took: 0, isBehind: true, isAway: false, failure: '' };
// The page looks at the review every two seconds while it shows.
const lookGap = 2000;

// Says that the view may be behind the review, or no more: the page dims, under "Updating…", or under
// why the server gave no answer and how old the view is. A moment late, so an answer that comes at once
// shows nothing of it; a read that failed says so at once. The review's first read is said where the file is
// to show (drawLoading()).
let behindTimer = null;
function drawBehind() {
  drawLoading();
  byId('behind').textContent = !reading.failure ? 'Updating…'
    : reading.at ? `${reading.failure} The review is shown as it was ${aged(Date.now() - reading.at)} ago.` : reading.failure;
  const isShown = reading.isBehind && Boolean(reading.at || reading.failure);
  if (isShown && !reading.failure && byId('behind').hidden) {
    behindTimer ||= setTimeout(showBehind, 250, true);
    return;
  }
  showBehind(isShown);
}

function showBehind(isShown) {
  clearTimeout(behindTimer);
  behindTimer = null;
  document.body.classList.toggle('behind', isShown);
  byId('behind').hidden = !isShown;
}

// The file on its way to being shown, {path, isOpen}: the one clicked last, or the one a step or the poll
// opens; null once it is drawn. isOpen: it is the open one, shown again, with nothing to say of loading. It is the list's chosen row from the click on, and what was to be shown before it is
// passed over (drawChosen()).
let choice = null;
// The request for the file being shown, stopped once another is chosen.
let fileRead = null;

// Chooses a file to show, draw() showing it at its turn: said at once, ahead of what the page has under way.
// The last one chosen is shown, those before it that were not drawn yet are not. The same one clicked again
// while it loads is not asked for again.
function choose(path, draw, isPlaced = false) {
  if (choice?.path === path && choice.done && !isPlaced) {
    return choice.done;
  }
  const made = { path, isOpen: path === openPath() };
  choice = made;
  fileRead?.abort();
  unfold(path);
  drawChoice();
  made.done = queued(async () => {
    try {
      if (choice === made) {
        await draw();
      }
    } finally {
      dropChoice(made);
    }
  });
  return made.done;
}

// Lets a choice go, drawn or failed, unless another was made since.
function dropChoice(made) {
  if (choice === made) {
    choice = null;
    drawChoice();
  }
}

function drawChoice() {
  drawList();
  drawLoading();
}

const openPath = () => state.plain || state.files.find(file => file.key === state.key)?.path;
// The file the list marks: the one chosen, though it is still loading, else the open one.
const markedPath = () => choice?.path || openPath();

// Shows a file by draw(signal), unless another was chosen meanwhile. A file other than the open one is the
// choice while it loads, whoever opens it; where it cannot be read, the open one stays, and the page says why.
async function drawChosen(path, draw) {
  if (choice && choice.path !== path) {
    return;
  }
  // The file being edited is not drawn over what is typed, nor left with it unsaved.
  if (state.edit) {
    if (path === openPath()) {
      return;
    }
    if (diffView.editedText() !== state.edit.text) {
      return toast(`Save your edit of ${nameOf(openPath())} first, or cancel it.`);
    }
    endEdit();
  }
  const isOpen = !path || path === openPath();
  const made = isOpen || choice ? null : { path, isOpen };
  if (made) {
    choice = made;
    drawChoice();
  }
  const { signal } = fileRead = new AbortController();
  try {
    await draw(signal);
  } catch (error) {
    if (!signal.aborted) {
      if (isOpen) {
        throw error;
      }
      toast(`${nameOf(path)} was not loaded: ${error instanceof TypeError ? 'the redpen server does not answer.' : error.message}`);
    }
  } finally {
    // Stopped halfway, it is drawn anew at the next look, should it stay the open one.
    if (signal.aborted) {
      state.signature = null;
    }
    dropChoice(made);
  }
}

// Says in the open file's place what is loading: the file chosen, or the review itself as the page opens. A
// moment late, so that a file that comes at once shows nothing of it; one chosen after another that is still
// said takes its place at once.
let loadingTimer = null;
function drawLoading() {
  const isFile = Boolean(choice) && !choice.isOpen;
  const isReview = !state.isListed && !reading.failure;
  if (!isFile && !isReview) {
    showLoading(false);
    return;
  }
  const name = isFile ? nameOf(choice.path) : 'the review';
  const path = isFile ? shortened(choice, workRoot()) : '';
  byId('loadingName').textContent = name;
  byId('loadingPath').textContent = path === name ? '' : path;
  if (byId('loading').hidden) {
    loadingTimer ||= setTimeout(showLoading, 200, true);
  }
}

function showLoading(isShown) {
  clearTimeout(loadingTimer);
  loadingTimer = null;
  byId('loading').hidden = !isShown;
  byId('work').classList.toggle('loading', isShown);
}

// A time gone by, in words: 40 s, 12 min, 3 h.
function aged(time) {
  const seconds = Math.round(time / 1000);
  return seconds < 60 ? `${seconds} s` : seconds < 3600 ? `${Math.round(seconds / 60)} min` : `${Math.round(seconds / 3600)} h`;
}

// The page came forward: it reads at once. Away long enough to have missed a look (away, how long it was
// hidden; none, from the browser's cache), its view is behind until the server answers. Hidden for a blink, it
// missed nothing: the desktop app's Browser pane hides and shows the tab it fronts though it is in front
// already, as an agent's turn that edited files ends, and the page dimmed under "Updating…" at every such end.
function catchUp(away = Infinity) {
  reading.isAway ||= away > 2.5 * lookGap;
  reading.isBehind ||= reading.isAway;
  drawBehind();
  look();
}

// When the page was last hidden.
let hiddenAt = 0;

// The page's looks at the review, one after another. A look waits for the server's answer beside the queue, and
// takes its turn there only to draw it: a server slow to answer holds up no click.
let looks = Promise.resolve();
const look = () => (looks = looks.then(lookNow));

async function lookNow() {
  const turns = actionTurns;
  try {
    const listing = await readListing();
    // An action since then: this listing may be of before it. The action's own reading has what it did, or
    // the next look.
    await queued(() => (turns === actionTurns ? takeListing(listing) : undefined));
  } catch {
    // Said by drawBehind(), and read again at the next look.
  }
}

// Reads the file list again and redraws what changed.
async function refresh() {
  await takeListing(await readListing());
}

async function readListing() {
  // A page that was away says so: the server looks at once for what changed meanwhile (a git review's
  // files), as it does when the page loads. A read that was only slow does not: that look costs a large
  // repository seconds, and asked at each slow read it would keep the server slow.
  const askedAt = Date.now();
  const isAway = reading.isAway;
  reading.asked = askedAt;
  const listing = await asked(isAway && reading.at ? '/files?away=1' : '/files').catch(error => {
    Object.assign(reading, { asked: 0, isBehind: true, failure: error instanceof TypeError ? 'The redpen server does not answer.' : error.message });
    drawBehind();
    throw error;
  });
  // A page away since this was asked stays behind till the look that says so is answered.
  const isStillAway = reading.isAway && !isAway;
  Object.assign(reading, { at: Date.now(), took: Date.now() - askedAt, asked: 0, isBehind: isStillAway, isAway: isStillAway, failure: '' });
  drawBehind();
  return listing;
}

// Draws what a listing says changed; opens another file when the open one left the view, the next one in the
// list.
async function takeListing(read) {
  const listing = await keepVersion(read);
  const order = listed().map(file => file.key);
  state.isListed = true;
  state.files = listing.files.sort(treeOrder);
  const wasPrReview = state.isPrReview;
  state.isPrReview = Boolean(listing.pr);
  // A review of docs alone, or no longer: the page laid out for it, the Rendered choice and the list's
  // kept for such a page, or for the others, and the open file shown so.
  if (isDocReview(listing) !== state.isDocPage) {
    state.isDocPage = !state.isDocPage;
    state.view = state.isDocPage ? 'all' : keptView();
    state.chosen = keptChoices(fileViews, state.isDocPage);
    state.isFlat = keptFlatChoice();
    layPage();
    drawFlatButton();
    if (state.key) {
      await show(state.key);
    }
  }
  // A PR's review, or no longer: the drawer's button says so, where such a review has it.
  if (state.isPrReview !== wasPrReview) {
    layReviewButton();
  }
  // A commit took some of the session's changes since the page last read: it closed the round, and they left
  // the review. The page says so once, not for one there before it loaded.
  if ((listing.committed?.id ?? null) !== state.committedId) {
    const entry = listing.committed;
    if (entry && state.committedId !== undefined) {
      toast(`Committed in ${entry.commit}: ${entry.files} file${entry.files === 1 ? '' : 's'} left the review`, 'Undo', () => flip(entry.id));
    }
    state.committedId = entry?.id ?? null;
  }
  state.comments = listing.comments;
  state.allThreads = listing.threads;
  state.threads = shownThreads();
  pruneLeft();
  state.goneFolders = new Set((listing.goneFolders || []).map(path => `${path}/`));
  state.delivery = listing.delivery;
  diffView.delivery = listing.delivery;
  // When what is asked of the agent under a draft for GitHub reaches it.
  state.askDelivery = listing.askDelivery;
  diffView.askDelivery = listing.askDelivery;
  // And the session it reaches, where that is not the review's own (goesWords()'s to).
  state.askSession = listing.askSession;
  diffView.askSession = listing.askSession;
  // A session taking the review over (or leaving it) changes what a comment does: the buttons and tooltips
  // that say so are drawn again (isAskChanged), the open file's and the overview's.
  const isAskChanged = state.canAsk !== undefined && state.canAsk !== listing.canAsk;
  state.canAsk = listing.canAsk;
  diffView.canAsk = listing.canAsk;
  // The doc page's ⋯ says what it holds: a PR review's whole doc takes a comment for GitHub.
  byId('moreButton').title = `More: the source, the whole doc's ${commentWords(listing.agent, listing.delivery).verb} and actions, the overview, History`;
  state.agent = listing.agent || 'Claude';
  // Commit, with changes of the work: a session's own, or a git review's, whoever made them.
  state.isGit = Boolean(listing.isGit);
  // What the review's kind offers: Commit, a work tree to list in full; a review of two revisions has
  // neither.
  state.hasTree = listing.hasTree !== false;
  state.isReadOnly = Boolean(listing.isReadOnly);
  // Where the review could reject into the file, it can write an edit of it.
  state.canEdit = Boolean(listing.canReject);
  state.rounds = listing.rounds || [];
  state.round = listing.round || null;
  state.changeViews = listing.views || [];
  drawVersions();
  // Not while every change it could take is committed already (from a terminal, say).
  byId('commitButton').hidden = listing.canCommit === false || !listing.hasToCommit;
  // A PR review's drafts for GitHub not pushed as they read: Push sends them.
  state.toPush = listing.toPush || 0;
  state.reviewTextStamp = listing.reviewTextStamp || '';
  drawGoogleDocs(listing.gdocs);
  // Scoped to a patch (review.py --scope): the header says so, and shows all of the work on a click.
  byId('scopeButton').hidden = !listing.scope;
  const scopeName = !listing.isGit ? 'Patch' : listing.docs ? 'Docs' : 'Paths';
  byId('scopeButton').textContent = listing.scope ? `${scopeName} · ${listing.scope} file${listing.scope === 1 ? '' : 's'} · show all` : '';
  diffView.agent = state.agent;
  byId('describeButton').title = state.isPrReview ? `Ask ${state.agent} to write the review's text, from your comments on the ${forge().change}`
    : `Ask ${state.agent} to describe the changes`;
  byId('overviewButton').title = state.isPrReview
    ? `Review: the text of your review of the ${forge().change}, as ${state.agent} writes it and you edit it, what goes to ${forge().name} with it and how, and the ${forge().change}'s changes by purpose`
    : `Overview: the changes by purpose, as ${state.agent} describes them, each part a way to its code`;
  byId('scopeButton').title = !listing.isGit ? `The review shows a patch of the session's work: the files ${state.agent} named for it. Click to show all of it`
    : `The review shows the work tree's changes ${listing.docs ? 'to its docs, Markdown and specs' : 'in the paths named'} alone (review.py --git ${listing.docs ? '--docs' : '--scope'}). Click to show all of them`;
  byId('commitButton').title = state.isGit ? `Commit the files whose changes you accepted, whoever made them, with the message ${state.agent} drafts`
    : `Commit what you accepted of the session's changes, with the message ${state.agent} drafts with the overview`;
  state.isScanning = listing.isScanning;
  state.outlineStamp = JSON.stringify([listing.outline, listing.canAsk, listing.files.map(file => file.signature),
    listing.threads.filter(thread => thread.item != null).map(thread => [thread.id, thread.entries.length, thread.entries.at(-1).state])]);
  if (!byId('overview').hidden && state.outlineStamp !== state.outlineRead) {
    await drawOverview();
  }
  // The page's code changed, and held still for two looks, so no edit of more than one of its files is
  // under way: the page loads itself again. What it is made of, the server said as it sent it.
  const isCodeStill = listing.page === state.pageSeen;
  state.pageSeen = listing.page;
  state.page = state.page || document.querySelector('meta[name="redpen-code"]')?.content || listing.page;
  if (listing.page && listing.page !== state.page && isCodeStill && loadAgain()) {
    return;
  }
  tellRebase(listing.rebased);
  // A closed round's page is headed by its session's title: the round's button beside it names the commit.
  drawPr(listing);
  document.title = `${listing.title} · redpen`;
  drawViews();
  drawProgress();
  drawWaiting();
  drawComments();
  state.top = listing.top;
  state.related = listing.related || state.related;
  drawFlatButton();
  fitHeader();
  // What the folders hold is read beside the list's drawing and the actions, one read at a time, as
  // it takes a while in a large repository: the list shows the changed files at once, "N more" once
  // read.
  folderReading ||= readFolders().finally(() => {
    folderReading = null;
    queued(drawList);
  });
  if (state.edit) {
    drawList();
    diffView.mark(state.threads.filter(thread => thread.key === state.key));
    return lookAtEdited();
  }
  if (state.plain) {
    return openPlain(state.plain, 'kept');
  }
  const files = listed();
  const open = inView().find(file => file.key === state.key);
  if (state.isDocPage && open && namesStamp() !== drawnNames) {
    drawFileName(open);
  }
  // The open file, changed or gone, is drawn anew, or another opened, only while no comment is being written
  // over it: else the page says so, and does it at the first look after (drawHeld()). One out of the view
  // that Show now drew as it is (state.keptKey) is held no more till it changes again. What the user did here
  // (an accept, an undo: refreshAll()) is drawn at once, in place, the comment kept (show()'s 'kept'); a file
  // it takes out of the view (accepted whole), now or at a look after, stays shown as it is while the comment
  // is written, as Show now has it.
  const isOwnWritten = Boolean(state.isOwnChange) && isWriting();
  const kept = !open && (state.keptKey === state.key || isOwnWritten) ? state.files.find(file => file.key === state.key) : null;
  const isRedrawn = (!open && !kept) || (open || kept).signature !== state.signature || isAskChanged || state.isRedrawHeld;
  const isKeptWritten = Boolean(kept) && (!isRedrawn || isOwnWritten) && isWriting();
  state.isRedrawHeld = isRedrawn && Boolean(state.key) && !isOwnWritten && isWriting();
  if (state.isRedrawHeld) {
    drawList();
    drawHeld('file');
    return;
  }
  if (byId('held').dataset.held === 'file') {
    drawHeld(null);
  }
  if (open || isKeptWritten) {
    drawList();
    if (isRedrawn) {
      await show((open || kept).key, 'kept');
    } else {
      diffView.mark(state.threads.filter(thread => thread.key === state.key));
      state.shown?.redraw?.();
    }
    // Kept after show(), which lets the last one go.
    if (isOwnWritten) {
      state.keptKey = state.key;
    }
    return;
  }
  const index = order.indexOf(state.key);
  const next = order.slice(index + 1).concat(order.slice(0, Math.max(index, 0))).find(key => files.some(file => file.key === key));
  // With no file open before, the page's first: at the first change of what shows, which for a spec, one
  // doc of all its files, may be in another of them than the list's first.
  await show(next || files[0]?.key || null, state.key ? undefined : 'first');
}

// Reads what the full tree's folders hold, at each poll those the list shows open: the top, those on
// the way from it to each changed file down to one folded by hand (to say how many files the narrow
// ones leave out), and those opened or widened by hand. Or, named, just those, and says when they
// cannot be read.
async function readFolders(named) {
  const top = state.top;
  let folders = named;
  if (!top) {
    return;
  }
  if (!folders) {
    folders = new Set([top, ...[...state.openedFolders, ...state.widenedFolders].filter(path => path.startsWith(top))]);
    for (const file of state.files.filter(file => !file.isOther && file.path.startsWith(top))) {
      for (let at = file.path.indexOf('/', top.length); at >= 0; at = file.path.indexOf('/', at + 1)) {
        const folder = file.path.slice(0, at + 1);
        if (state.closedFolders.has(folder)) {
          break;
        }
        folders.add(folder);
      }
    }
  }
  try {
    const read = await asked('/folders', { folders: [...folders] });
    let isChanged = false;
    for (const [path, listing] of Object.entries(read)) {
      isChanged ||= JSON.stringify(listing) !== JSON.stringify(state.folders.get(path));
      state.folders.set(path, listing);
    }
    // The list is drawn again only for what changed: a poll leaves the pointer's place alone.
    state.foldersRead += isChanged ? 1 : 0;
  } catch (error) {
    if (named) {
      toast(error.message);
    }
  }
}

// Widens a folder of the full tree, to show all it holds, opened; or narrows it to its changed files.
async function widen(path, isWide) {
  const wasFocused = byId('list').contains(document.activeElement);
  if (isWide && !state.folders.has(path)) {
    await readFolders([path]);
  }
  return queued(() => {
    state.widenedFolders.delete(path);
    state.narrowedFolders.delete(path);
    (isWide ? state.widenedFolders : state.narrowedFolders).add(path);
    if (isWide) {
      state.closedFolders.delete(path);
    }
    drawList();
    // The keys stay on the folder: its name, drawn anew.
    if (wasFocused) {
      [...byId('list').querySelectorAll('.segment')].find(made => made.dataset.path === path)?.focus();
    }
  });
}

// Shows the unchanged files of the folders holding changed ones, or leaves them behind "N more", and
// keeps the choice.
function showUnchanged(isOn) {
  return queued(async () => {
    state.areUnchangedShown = isOn;
    byId('unchangedButton').classList.toggle('chosen', isOn);
    try {
      localStorage.setItem(keptUnchangedShown, isOn ? 'yes' : '');
    } catch {
      // A browser that keeps nothing: the choice lasts until the page is loaded again.
    }
    drawList();
  });
}

// Shows a file the review has no change in, as it is on disk: nothing to accept or comment on there.
// A file of the review's with no change in the view open opens in one where it has some.
function showPlain(path) {
  return choose(path, () => openPlain(path));
}

// Shows what changed in a file since the text accepted of it, Pending's diff, at a line of the file (null:
// back to All, where the view is); another file, or Reviewed, leaves it.
function showSince(key, line) {
  return queued(async () => {
    state.sinceKey = line === null ? null : key;
    await show(key, line === null ? 'kept' : line);
  });
}

// Lists the changed files flat, or in their tree, and keeps the choice for this kind of review.
function showFlat(isOn) {
  return queued(async () => {
    state.isFlat = isOn;
    drawFlatButton();
    try {
      localStorage.setItem(keptFlat[state.isDocPage ? 'docs' : 'review'], isOn ? 'yes' : '');
    } catch {
      // A browser that keeps nothing: the choice lasts until the page is loaded again.
    }
    drawList();
  });
}

// Whether the list is flat, as kept for this kind of page: the doc page's is, until turned off there.
function keptFlatChoice() {
  try {
    const kept = localStorage.getItem(keptFlat[state.isDocPage ? 'docs' : 'review']);
    return kept === null ? state.isDocPage : kept === 'yes';
  } catch {
    return state.isDocPage;
  }
}

// The Flat toggle pressed while the list is flat; Unchanged, the full tree's, not offered then.
function drawFlatButton() {
  byId('flatButton').classList.toggle('chosen', state.isFlat);
  byId('unchangedButton').hidden = !state.top || state.isFlat || !state.hasTree;
}

// Reviewed: on, All, the reviewed files listed, faded, and the accepted changes shown with what was done to
// them; off, Pending, what is still to review alone. The choice is kept for every review's page.
function showReviewed(isOn) {
  try {
    localStorage.setItem(keptReviewedShown, isOn ? 'yes' : '');
  } catch {
    // A browser that keeps nothing: the choice lasts until the page is loaded again.
  }
  return showView(isOn ? 'all' : 'pending');
}

// The view Reviewed was left in, Pending till it is turned on.
function keptView() {
  try {
    return localStorage.getItem(keptReviewedShown) === 'yes' ? 'all' : 'pending';
  } catch {
    return 'pending';
  }
}

// Opens a file the review has no change in, at a line of it (place, its number) or at the line a place
// in it has, named by its id as a link names one ({id}, see headingLine()), where the text has such a line;
// with place 'kept', the one open again, at the poll, only as its text changed, and the first changed file
// instead once it is gone.
async function openPlain(path, place) {
  const recorded = state.files.find(file => file.path === path);
  if (recorded) {
    return show(recorded.key);
  }
  return drawChosen(path, signal => drawPlain(path, place, signal));
}

async function drawPlain(path, place, signal) {
  let opened;
  try {
    opened = await asked(`/plain?path=${encodeURIComponent(path)}`, undefined, signal);
  } catch (error) {
    if (signal.aborted) {
      return;
    }
    return place === 'kept' ? show(listed()[0]?.key || null) : toast(error.message);
  }
  if (place === 'kept' && opened.sha === state.plainSha) {
    diffView.mark(plainThreads(path));
    return drawList();
  }
  state.key = null;
  state.opened = null;
  state.signature = null;
  state.plain = path;
  state.plainSha = opened.sha;
  state.isText = opened.text !== null;
  drawList();
  byId('fileBar').hidden = false;
  drawPath(pathParts(path.startsWith(state.top) ? path.slice(state.top.length) : path));
  byId('filePath').title = path;
  byId('filePath').className = '';
  byId('fileCounts').replaceChildren(span('state', 'unchanged'));
  byId('fileActions').replaceChildren();
  byId('copyButton').hidden = true;
  // Nothing of it to accept; it can be asked about and revised, as a changed file can, where the review's
  // comments reach the agent (a PR's go to GitHub, a CL's to Gerrit, on its changed files alone).
  const canComment = opened.text !== null && !forgeOf(state.delivery);
  if (canComment) {
    button(byId('fileActions'), 'Revise', () => diffView.openBox(diffView.fileTarget()))
      .title = `Revise the whole file with ${state.agent}: what to change in it, or what to ask about it`;
  }
  byId('work').classList.toggle('bare', !state.isText);
  // Its text in the code view alone, which offers no other.
  hideViewsBut(state.isText ? codeView : null);
  state.offered = [];
  byId('note').textContent = state.isText ? '' : 'Not a text the page can show: too large, or not UTF-8.';
  if (state.isText) {
    diffView.show({
      path,
      left: opened.text,
      right: opened.text,
      changeActions: [],
      canSplice: false,
      // Its one text is the file's on disk, whatever the tab.
      sides: { left: 'disk', right: 'disk' },
      threads: plainThreads(path),
      place: place?.id ? headingLine(opened.text, place.id) : place,
      canComment,
    });
  }
}

// The threads on a file the review has no change in, shown as it is: those on its path.
function plainThreads(path) {
  return state.threads.filter(thread => thread.path === path && thread.item == null && thread.folder == null);
}

// Says once that the review was carried over to another base commit, to a page open then or
// opened since.
function tellRebase(rebased) {
  if (!rebased || rebased.time === state.rebase) {
    return;
  }
  state.rebase = rebased.time;
  try {
    if (localStorage.getItem(toldRebase) === rebased.time) {
      return;
    }
    localStorage.setItem(toldRebase, rebased.time);
  } catch {
    // Without the storage the page says it each time it loads.
  }
  toast(rebased.isAhead ? `Committed: the review now compares with ${rebased.to.slice(0, 10)}, what the commit took no longer in it`
    : `The branch was rebased: the review now compares with ${rebased.to.slice(0, 10)}`);
}

// Shows a file of the review's at a place in it, or with none says that nothing is left to show.
function show(key, place) {
  const file = state.files.find(candidate => candidate.key === key);
  return drawChosen(file?.path, signal => drawFile(file, key, place, signal));
}

// Till the file's texts are here, the page is the open file's: what is done or written meanwhile is to that one.
async function drawFile(file, key, place, signal) {
  // The doc page lists every changed doc, and has no tab to say which of a file's texts its source
  // compares: what is pending of it, where it can be accepted, else all of it.
  if (state.isDocPage) {
    state.view = 'all';
  }
  // Pending where it is the view, or has the file's only change (viewIn()), or the file is shown since what was
  // accepted of it; else All, a file with
  // nothing pending too: its accepted changes, each to unaccept. The file shown in Pending and accepted whole
  // stays there, drawn in place, the text it shows the same.
  const isPendingShown = state.isDocPage || (file ? viewIn(file) : state.view) === 'pending' || key === state.sinceKey;
  const isKeptInPending = !state.isDocPage && key === state.key && state.sourceView === 'pending' && isPendingShown;
  let viewName = isPendingShown && (file?.pending || isKeptInPending) ? 'pending' : 'all';
  // Past so many changed lines the editor stalls the page comparing the texts, or gives up and calls
  // all of them one change: such a file is counted, not compared, and its texts are not even sent,
  // unless its diff was asked for. One with too many changed since before the review and few since the
  // accepted text (a big file accepted, then edited a little) shows what changed since alone, as Pending
  // does: its review is there, and the Since accept its file bar has for it says so.
  const changedIn = name => (file?.[name] && !file[name].isBinary ? file[name].added + file[name].removed : 0);
  const isTooChangedIn = name => changedIn(name) > comparedLines || state.givenUpFiles.has(`${key} ${name} ${file?.signature}`);
  const isSinceForSize = viewName === 'all' && Boolean(file?.pending) && !state.forcedDiffs.has(key) && isTooChangedIn('all') && !isTooChangedIn('pending');
  if (isSinceForSize) {
    viewName = 'pending';
  }
  const view = views[viewName];
  const changedLines = changedIn(viewName);
  const hasGivenUp = state.givenUpFiles.has(`${key} ${viewName} ${file?.signature}`);
  const isTooChanged = Boolean(file) && !state.forcedDiffs.has(key) && (changedLines > comparedLines || hasGivenUp);
  const opened = file ? await asked(`/file/${key}${isTooChanged ? '?texts=none' : ''}`, undefined, signal) : null;
  // A file stepped to opens the folders it is in.
  if (file && key !== state.key) {
    unfold(file.path);
  }
  if (key !== state.sinceKey) {
    state.sinceKey = null;
  }
  Object.assign(state, { keptKey: null, isSinceForSize, sourceView: viewName, plain: null, key: file ? key : null, opened });
  state.signature = file?.signature;
  drawList();
  byId('fileBar').hidden = !file;
  byId('work').classList.toggle('bare', !file);
  if (!file) {
    hideViewsBut(null);
    state.offered = [];
    byId('note').textContent = view.none;
    return;
  }
  const left = state.opened.texts[view.left];
  const right = state.opened.texts[view.right];
  const isText = !isTooChanged && left.text !== null && right.text !== null;
  // The editor compares lines, not how they end: a change of the line endings alone is said, not
  // compared, and one beside other changes is named in the file bar.
  const endings = isText ? [endingsOf(left.text), endingsOf(right.text)] : ['', ''];
  const isEndingsOnly = isText && left.text !== right.text && left.text.replace(/\r\n?/g, '\n') === right.text.replace(/\r\n?/g, '\n');
  const isShown = isText && !isEndingsOnly;
  state.isText = isShown;
  // An image, or none on one side: the two side by side.
  const areImages = !isTooChanged && !isText && [left, right].some(side => side.image) && [left, right].every(side => side.image || !side.exists);
  // The view the file shows in (views/): a text in the code view, or in one the switch offers over it where
  // chosen (rendered, a Markdown file or a spec's: a line gone to there, a link's, an answer's change, is
  // found in the rendered doc); an image side by side; else the note. One shown again (rendered, after an
  // accept, say) keeps what it drew in view till it draws anew.
  const ctx = { key, file, sides: state.isReadOnly ? { ...view, changeActions: [] } : view, left, right, isShown, areImages, isTooChanged, changedLines, hasGivenUp, isEndingsOnly, endings };
  const { shown, offered } = pickView(fileViews, ctx, state.chosen);
  state.offered = offered;
  hideViewsBut(shown);
  drawFileName(file);
  const endingsChange = endings.every(Boolean) && endings[0] !== endings[1] && !isEndingsOnly
    ? [Object.assign(span('state mode', `${endings[0]} → ${endings[1]}`), { title: 'The line endings changed too: the diff compares lines, not how they end' })]
    : [];
  // A doc shown rendered on the doc page counts its changes, not the source's lines (the rendered view's).
  const lineCounts = state.isDocPage && shown?.name === 'rendered' ? [] : counts(file[viewName]);
  byId('fileCounts').replaceChildren(...endingsChange, ...modeChange(file, viewName), ...editedElsewhere(file, viewName), ...committed(file), ...lineCounts);
  byId('fileActions').replaceChildren();
  // Copy is a doc's: its text to share, as Markdown or formatted, and where it is published. Code has
  // none of that to copy.
  byId('copyButton').hidden = !renderedView.isFor(file);
  // The switch: each view offered, pressed where the file shows in it; then the shown view's own modes, those
  // of one choice among several as one control. The doc page keeps its one bar to those: the whole file's
  // Revise and its actions are behind its ⋯ (docMenu()).
  for (const offer of offered) {
    const made = iconed(button(byId('fileActions'), offer.label, () => toggleView(offer), `quiet iconOnly${shown === offer ? ' chosen' : ''}`), offer.icon);
    made.setAttribute('aria-pressed', shown === offer);
    made.title = offer.title;
  }
  const modes = shown?.modes?.(ctx, place) || [];
  const modeHome = modes.length > 1 ? byId('fileActions').appendChild(span('modes', '')) : byId('fileActions');
  modeButtons(modeHome, modes);
  // A view's own Find, in reach of a click: Cmd+F does not reach the page while the app's chat has the keys.
  if (shown?.find) {
    iconed(button(byId('fileActions'), 'Find', () => shown.find(), 'quiet iconOnly finds'), 'find').title = 'Find: look for words in the doc (Cmd+F)';
  }
  if (isShown && !state.isDocPage) {
    const revise = () => state.shown.reviseFile(diffView.fileTarget());
    button(byId('fileActions'), pageWords().verb, revise).title = pageWords().title('file');
  }
  if (isShown && state.canEdit && right.exists && !opened.isLink) {
    button(byId('fileActions'), 'Edit', startEdit).title = 'Edit the file here: Save writes it, History has Undo';
  }
  // All has no actions of its own: the file's are those of what is pending of it and what is accepted.
  const fileActions =viewName === 'all' ? [...(file.pending ? fileActionsOf(views.pending) : []), ...(file.accepted ? fileActionsOf({ fileActions: acceptedFileActions }) : [])]
    : fileActionsOf(view);
  for (const [action, label, kind] of state.isDocPage ? [] : fileActions) {
    const made = button(byId('fileActions'), label, () => act(action, null), kind);
    if (file.movedFrom) {
      made.title = { accept: 'Keep the move', unaccept: 'Make the move pending again' }[action];
    }
  }
  byId('work').classList.toggle('bare', !isShown);
  // A view drawn over another has that one take the file first.
  fileViews.find(other => other.name === shown?.over)?.show(ctx, place);
  await shown?.show(ctx, place);
  // After the view, which may show another of its texts (the rendered view's diff, at a place named).
}

// Whether the review is of docs alone, which the page lays out as a doc to read (the doc page): scoped to
// its docs, or every file of the work it has is one the rendered view shows.
function isDocReview(listing) {
  const work = listing.files.filter(file => !file.isOther && !file.isGenerated);
  return work.length > 0 && (Boolean(listing.docs) || work.every(file => renderedView.isFor(file)));
}

// Lays the page out as its review needs. A patch's: the header with its tabs, the list, and under them the
// file's bar. A doc's (the doc page): one bar over the doc, the file's, with the review's own buttons moved
// into it from the header, which goes with its tabs (a doc has two ends, and its changes' states show on
// them); the list folded away till its ⋯ asks for it.
function layPage() {
  const isDoc = state.isDocPage;
  document.body.classList.toggle('docPage', isDoc);
  showList(!isDoc);
  // The drawer's button in the header, where the others go before it, before layReviewButton() places it.
  byId('historyButton').before(byId('overviewButton'));
  if (isDoc) {
    // The versions beside what they are of, the PR, after the doc's own name.
    byId('prLink').after(byId('versionButton'));
    byId('fileButtons').append(byId('threadSteps'), byId('commitButton'), byId('publishButton'), byId('refreshButton'));
  } else {
    byId('title').after(byId('versionButton'));
    byId('acceptAllButton').before(byId('threadSteps'));
    byId('overviewButton').before(byId('commitButton'), byId('publishButton'), byId('refreshButton'));
  }
  layReviewButton();
}

// Shows the list or hides it, Files pressed while it shows, as the header's other toggles are.
function showList(isShown) {
  document.body.classList.toggle('listHidden', !isShown);
  byId('listButton').classList.toggle('chosen', isShown);
  byId('listButton').setAttribute('aria-pressed', String(isShown));
}

// The drawer's button and its name: Overview, the changes by purpose; in a PR's review, Review, the review's
// text and comments over them (reviewParts()), a click away on the doc page too: in its one bar, last
// before ⋯, where another review's doc page has it behind ⋯.
function layReviewButton() {
  const made = byId('overviewButton');
  const name = state.isPrReview ? 'Review' : 'Overview';
  made.querySelector('.label').textContent = name;
  byId('overviewTitle').textContent = name;
  (state.isDocPage && state.isPrReview ? byId('moreButton') : byId('historyButton')).before(made);
}

// Opens what Copy offers of the open doc (the server's /copy): its path on this machine, a doc's text as
// Markdown or formatted, its links elsewhere, each kind a group of its own, and what each is (the
// server's note) a line under its name. A doc's text is the one shown, the file before the review where
// the doc shows that. A text the server makes is asked for as the menu opens, so that the copy on its
// click need not wait. A choice closes the menu; once it is on the clipboard Copy says so a moment
// (sayCopied()), and the toast what it was.
async function openCopy(owner = byId('copyButton')) {
  const key = state.key;
  let options = [];
  try {
    ({ options } = key ? await asked(`/copy/${key}`) : { options });
  } catch (error) {
    return toast(error.message);
  }
  if (!options.length) {
    return toast('There is nothing of this file to copy.');
  }
  const side = state.shown?.shownSide?.() === 'orig' ? 'orig' : 'disk';
  const kindOf = option => (option.id === 'path' ? 'path' : option.get ? 'text' : 'link');
  toggleMenu(owner, options.flatMap((option, at) => {
    const got = option.get ? asked(`/copy/${key}?as=${option.get}&side=${side}`)
      : Promise.resolve({ text: option.text, said: option.label[0].toLowerCase() + option.label.slice(1) });
    got.catch(() => {});
    const item = {
      label: option.label,
      hint: option.note,
      act: async () => {
        try {
          const { text, html, said } = await got;
          const was = option.get && side === 'orig' ? ', as the doc was before' : '';
          const isCopied = await copied(text, html);
          toast(isCopied ? `Copied ${said}${was}` : 'Copying failed: the page could not reach the clipboard');
          if (isCopied) {
            sayCopied(byId('copyButton'));
          }
        } catch (error) {
          toast(error.message);
        }
      },
    };
    return at && kindOf(option) !== kindOf(options[at - 1]) ? [null, item] : [item];
  }));
}

// Copy, a moment after its copy is on the clipboard, says Copied; it is as wide either way (page.css), so
// the bar does not shift. Where the bar shed it (fitFileBar()), the toast alone says so.
let copiedTimer;
function sayCopied(made) {
  clearTimeout(copiedTimer);
  made.classList.add('copied');
  made.textContent = 'Copied';
  copiedTimer = setTimeout(() => {
    made.classList.remove('copied');
    made.textContent = 'Copy';
  }, 1600);
}

// The open file's name in its bar: its path, and on the doc page a doc's title, where it has one, as a reader
// knows it by that. There it is the way to the other docs too (docSwitch()), and says its place among the
// work's, which stays whole where the name is cut; the agent's own files have no place among them.
function drawFileName(file) {
  const made = byId('filePath');
  const isTitled = state.isDocPage && Boolean(file.title) && !file.movedFrom;
  if (isTitled) {
    const named = span('named titled', '');
    named.append(span('name', file.title));
    drawPath([named]);
  } else {
    drawPath(pathParts(state.isDocPage && file.isOther ? nameOf(file.path) : shortened(file, workRoot()), file));
  }
  made.title = file.movedFrom ? `Moved from ${file.movedFrom}\nto ${file.path}` : file.path;
  made.className = file.isGone ? 'gone' : file.isNew ? 'new' : '';
  drawnNames = namesStamp();
  if (!state.isDocPage || !isChoice(docSwitch())) {
    return;
  }
  const path = span('path', '');
  path.append(...made.childNodes);
  const docs = workDocs();
  const place = docs.indexOf(file) + 1;
  const others = span('others', '');
  if (!place) {
    others.append(` · ${otherWords(file)}`);
  } else if (docs.length > 1) {
    others.append(` · ${place} of ${docs.length}`, span('unit', ' docs'));
  }
  others.append(' ▾');
  made.append(path, others);
  made.classList.add('switch');
  made.title += '\nClick for the other docs';
}

// What the doc page's bar says of the docs, as last drawn: a poll that finds another draws the name again
// (takeListing()), the open doc itself unchanged.
let drawnNames = '';
const namesStamp = () => JSON.stringify([listed().map(file => [file.key, file.title]), state.related]);
// The docs of the work, which the page counts; the agent's own files and temporary ones it does not.
const workDocs = () => listed().filter(file => !file.isOther);
// What a file not the work's is, for a reader who did not ask for it (otherKind, from the server).
const otherWords = file => ({
  memory: `${state.agent}'s memory`,
  notes: `${state.agent}'s notes for other sessions`,
  handoff: `${state.agent}'s handoff note`,
  temporary: 'temporary file',
}[file.otherKind] || `${state.agent}'s own file`);
// A doc's path from its repository's folder, that folder named: docs/issues/823-follow-ups.md.
function placeShown(path, top) {
  const root = top?.replace(/\/$/, '');
  return root && path.startsWith(`${root}/`) ? `${nameOf(root)}${path.slice(root.length)}` : path;
}
const waitingOf = pending => (!pending ? 'reviewed' : pending.isBinary ? 'to review' : `+${pending.added} −${pending.removed} to review`);

// What the doc page's bar switches among, in groups, each headed where there are several: the review's docs,
// each with what waits of it; those its session wrote beside it, an issue drafted for the PR say, each on that
// session's page; or, on a session's own page, the reviews it made; and last the agent's own files and
// temporary ones, each saying what it is.
function docSwitch() {
  const root = workRoot();
  const { docs, reviews, older, sessionTitle, session } = state.related;
  const opening = file => ({ title: file.path, isChosen: file.key === state.key, act: () => choose(file.path, () => show(file.key)) });
  const groups = [
    [state.pr ? `In ${state.pr.name}` : state.isGit ? 'In this review' : 'Written in this session', workDocs().map(file => ({
      ...opening(file),
      label: file.title || shortened(file, root),
      hint: file.title && placeShown(file.path, state.top),
      note: waitingOf(file.pending),
    }))],
    ['Written in the same session', docs.map(doc => ({
      label: doc.title || nameOf(doc.path),
      hint: placeShown(doc.path, doc.top),
      note: waitingOf(doc.pending),
      title: `${doc.path}\nOpens on the page of its session, “${sessionTitle}”: a comment there goes to ${state.agent}`,
      act: () => location.assign(`../${session}/#${doc.path.split('/').map(encodeURIComponent).join('/')}`),
    }))],
    ['Reviewed in this session', [
      ...reviews.map(review => ({
        label: review.title,
        note: `${review.files} ${review.isDocs ? 'doc' : 'file'}${review.files === 1 ? '' : 's'}`,
        title: 'Opens the page of that review',
        act: () => location.assign(`../${review.name}/`),
      })),
      ...(older ? [{ label: `${older} older`, note: 'in the list of all reviews', act: () => location.assign('../../') }] : []),
    ]],
    [`${state.agent}'s own and temporary, not counted`, listed().filter(file => file.isOther).map(file => ({
      ...opening(file),
      label: file.title || nameOf(file.path),
      hint: `${otherWords(file)}${file.isEditedElsewhere ? ' · edited elsewhere too' : ''}`,
      // Nothing the reader is asked to review: how much changed alone.
      note: waitingOf(file.pending).replace(' to review', ''),
    }))],
  ].filter(([, items]) => items.length);
  return groups.flatMap(([heading, items], index) => [...(index ? [null] : []), ...(groups.length > 1 ? [{ heading }] : []), ...items]);
}

// What the doc page's ⋯ offers: what a patch's page has in its file bar and its header, and the doc page
// keeps out of its one bar. The whole doc's Revise, what the view shown adds (more(): a rendered doc's
// accepted changes shown) and the doc's actions; all the docs' Accept; the list of docs, the overview and
// History; and the way out of a scope.
function docMenu() {
  const file = state.files.find(candidate => candidate.key === state.key);
  const items = [];
  if (file && state.isText) {
    items.push({
      label: forgeOf(state.delivery) ? 'Comment on the whole doc' : 'Revise the whole doc',
      title: pageWords().title('file'),
      act: () => state.shown.reviseFile(diffView.fileTarget()),
    });
  }
  items.push(...(state.shown?.more?.() || []));
  // Copy, where the bar, short of room, shed it (fitFileBar()): its menu, from ⋯.
  if (byId('fileBar').classList.contains('shedCopy') && !byId('copyButton').hidden) {
    items.push({ label: 'Copy…', title: byId('copyButton').title, act: () => setTimeout(() => openCopy(byId('moreButton'))) });
  }
  // And Find, shed after it.
  if (byId('fileBar').classList.contains('shedFind') && state.shown?.find) {
    items.push({ label: 'Find…', note: 'Cmd+F', title: 'Look for words in the doc', act: () => setTimeout(() => state.shown.find()) });
  }
  const words = { accept: 'Accept all of this doc', unaccept: 'Unaccept all of this doc' };
  const actions = file ? [...(file.pending ? fileActionsOf(views.pending) : []), ...(file.accepted ? fileActionsOf({ fileActions: acceptedFileActions }) : [])] : [];
  const waiting = state.isReadOnly ? [] : state.files.filter(other => other.pending);
  const pending = waiting.length;
  // The agent's own files are accepted with the docs, though not counted among them: said apart.
  const own = waiting.filter(other => other.isOther).length;
  const counted = [...(pending > own ? [`${pending - own}`] : []), ...(own ? [`${own} of ${state.agent}'s own`] : [])].join(' and ');
  items.push(...(actions.length || pending > 1 ? [null] : []),
    ...Object.keys(words).filter(action => actions.some(([offered]) => offered === action)).map(action => ({ label: words[action], act: () => act(action, null) })),
    ...(pending > 1 ? [{ label: `Accept all the docs · ${counted}`, title: byId('acceptAllButton').title, act: acceptAll }] : []),
    null,
    ...(listed().length > 1 ? [{ label: document.body.classList.contains('listHidden') ? 'Show the list of docs' : 'Hide the list of docs', act: () => byId('listButton').click() }] : []),
    // A PR's review has it in the bar, as Review.
    ...(state.isPrReview ? [] : [{ label: 'Overview', title: byId('overviewButton').title, act: () => byId('overviewButton').click() }]),
    { label: 'History', title: byId('historyButton').title, act: () => byId('historyButton').click() });
  // A PR's review: the PR on GitHub, and the open doc among its files there.
  if (state.pr) {
    items.push(null, { label: `Open the ${forge().change} on ${forge().name} ↗`, note: state.pr.name, title: prWords(), act: () => openApart(state.pr.url) });
    if (forgeUrl(null)) {
      items.push({ label: `This doc in the ${forge().change} ↗`, title: `This doc's changes among the ${forge().change}'s files on ${forge().name}`, act: () => openApart(forgeUrl(null)) });
    }
  }
  if (!byId('scopeButton').hidden) {
    items.push(null, { label: 'Show all the files', note: byId('scopeButton').textContent.replace(' · show all', ''), title: byId('scopeButton').title, act: () => byId('scopeButton').click() });
  }
  return items;
}

// Hides the views but the one shown, and the one it is drawn over, which keep what they drew till they
// draw anew.
function hideViewsBut(shown) {
  for (const view of fileViews) {
    if (view !== shown && view.name !== shown?.over) {
      view.hide();
    }
  }
  state.shown = shown;
}

// The view's whole-file actions: none where the review is to read, a closed round's.
function fileActionsOf(view) {
  return state.isReadOnly ? [] : view.fileActions;
}

// Whether a bar's menu, by its items, has more than one to choose from: the docs', the versions'. With one
// alone the bar has no button for it.
const isChoice = items => items.filter(item => item?.act && (item.isChosen || !item.isOff)).length > 1;

// The way among the review's versions, a button in its bar (layPage()) that names the one shown: a PR's or a
// CL's whole change and what it changed since each older version; or a session's rounds. A page of its own each.
function drawVersions() {
  const made = byId('versionButton');
  const items = versionItems();
  const chosen = items.findIndex(item => item?.isChosen);
  made.hidden = !isChoice(items);
  made.textContent = `${items[chosen]?.shown} ▾`;
  made.title = `${items[chosen]?.title}. Click for the others`;
  made.classList.toggle('chosen', chosen > 0);
}

// The versions' menu, each item with its name in the bar beside (shown).
const versionItems = () => (state.changeViews.length ? viewItems() : roundItems());

// Of a PR or a CL (views() in ../plugins/revisions.py): the whole change, what it changed since your last
// review there, and under their heading the older versions; one with nothing new since is off, and says why.
function viewItems() {
  const itemOf = view => ({
    // An older one's note, a commit's subject say, is part of its name, cut where that is long.
    ...(view.isOld ? { label: [view.item, view.note].filter(Boolean).join(' · ') } : { label: view.item || view.label, note: view.note }),
    shown: view.label, hint: view.hint, title: view.title,
    isChosen: view.isChosen, isOff: view.isOff && !view.isChosen, act: () => !view.isChosen && openVersion(view.id),
  });
  const [older, first] = [true, false].map(isOld => state.changeViews.filter(view => Boolean(view.isOld) === isOld).map(itemOf));
  return [...first, ...(older.length ? [null, { heading: `Since an older ${forge().version}` }, ...older] : [])];
}

// Opens the page of a version of the change, at the open file: the whole change, or what it changed since the
// version named by its id, one page for them all, which the server makes of the one asked for
// (choose_version() in ../plugins/revisions.py). The address names it (?v=): a link to it, and Back, ask for it
// again (keepVersion()).
function openVersion(id) {
  return queued(async () => {
    try {
      const { name } = id ? await asked('/forge-version', { id }) : state.changeViews[0];
      const file = state.files.find(candidate => candidate.key === state.key);
      location.assign(`../${name}/${id ? `?v=${encodeURIComponent(id)}` : ''}${file ? linkedHref(file.path) : ''}`);
    } catch (error) {
      toast(error.message);
    }
  });
}

// The page of what a change changed since an older version is of one version at a time, and its address says
// of which (?v=). As the page loads, the one the address names is asked for where the page is of another; from
// then on the address follows the page, which another tab may have turned to another version: said.
// Returns the listing to draw: read again where another version was asked for.
let versionShown = null;
async function keepVersion(listing) {
  const chosenOf = ({ views }) => views?.find(view => view.isChosen && view.id);
  const wanted = versionShown === null && new URLSearchParams(location.search).get('v');
  let taken = listing;
  if (wanted && chosenOf(listing) && chosenOf(listing).id !== wanted) {
    try {
      await asked('/forge-version', { id: wanted });
      taken = await readListing();
    } catch (error) {
      toast(error.message);
    }
  }
  const { id, label } = chosenOf(taken) || {};
  if (id && versionShown && versionShown !== id) {
    toast(`Another tab turned this page to: ${label}`);
  }
  versionShown = id || '';
  if (id && new URLSearchParams(location.search).get('v') !== id) {
    history.replaceState(history.state, '', `${location.pathname}?v=${encodeURIComponent(id)}${location.hash}`);
  }
  return taken;
}

// Of a session: the current round, what no commit took yet, and those each commit closed.
function roundItems(areAllShown = false) {
  const files = count => `${count} file${count === 1 ? '' : 's'}`;
  // The newest ones, and the one shown; the older ones wait behind a line of their own.
  const shown = areAllShown ? state.rounds : state.rounds.filter((round, index) => index < shownRounds || round.id === state.round?.id);
  const older = state.rounds.length - shown.length;
  return [
    {
      label: 'Current round',
      shown: 'Current round',
      note: 'what no commit took yet',
      title: 'The session\'s changes no commit took yet',
      isChosen: !state.round,
      act: () => state.round && location.assign(`../${state.round.session}/`),
    },
    ...(state.rounds.length ? [null] : []),
    ...shown.map(round => ({
      label: `${round.commit} ${round.subject}`.trim(),
      shown: `Round ${round.commit}`,
      note: `${files(round.files)}${round.threads ? ` · ${round.threads} thread${round.threads === 1 ? '' : 's'}` : ''}`,
      title: `What the commit ${round.commit} took of the session's changes, to read${round.threads ? ', with the threads open on its files' : ''}`,
      isChosen: state.round?.id === round.id,
      act: () => state.round?.id !== round.id && openRound(round.id),
    })),
    ...(older ? [{
      label: `${older} older round${older === 1 ? '' : 's'}…`,
      title: 'List every round a commit closed',
      act: () => setTimeout(() => toggleMenu(byId('versionButton'), roundItems(true))),
    }] : []),
  ];
}

// Opens a closed round's page, which the server makes as it is asked for.
function openRound(id) {
  return queued(async () => {
    try {
      const { name } = await asked('/round', { id });
      location.assign(`../${name}/`);
    } catch (error) {
      toast(error.message);
    }
  });
}

// Opens an overview's place, a block or a change it leaves out, in its file: in a view drawn over the
// source where the file shows so (rendered, at the first rendered change in its lines, its blocks marked);
// else at its line in the source.
function openOutlined(outlined) {
  state.outlined = outlined;
  const file = state.files.find(candidate => candidate.key === outlined.key);
  if (!file || !chosenOver(file)) {
    return open({ key: outlined.key, line: outlined.side === 'disk' && outlined.start ? outlined.start : undefined });
  }
  return choose(file.path, () => show(file.key, { outlined, line: outlined.side === 'disk' && outlined.start ? outlined.start : undefined }), true);
}

// Where a thread stands in its text as that text reads now, as the views find it (standingPlace() in places.js):
// where the text moved, the copy of its quote it was made on; where its lines were deleted, the line they stood
// under. Read once per file shown. A thread on another file than the open one (a spec's other file, in its doc)
// is where the server found it: the open text is not its text.
let threadsPlaced = { opened: null };
function placeOfThread(thread) {
  if (thread.key !== state.key) {
    return listedPlace(thread);
  }
  if (threadsPlaced.opened !== state.opened) {
    threadsPlaced = { opened: state.opened, texts: {}, places: new Map() };
  }
  if (!threadsPlaced.places.has(thread.id)) {
    const text = threadsPlaced.texts[thread.side] ??= (state.opened?.texts[thread.side]?.text ?? '').split('\n');
    threadsPlaced.places.set(thread.id, standingPlace(thread, line => text[line - 1] ?? '', text.length));
  }
  return threadsPlaced.places.get(thread.id);
}

// Where a thread of any file stands now, as the listing says it (standing, by the same rules: Review.standing()
// in ../review.py), where its lines moved or are gone since it was made: what the lists of threads name, link and
// order by, the open file's too, so that a row changes with the listing it is drawn from.
const listedPlace = thread => ({ start: thread.start, end: thread.end, isGone: Boolean(thread.isGone), ...thread.standing });

const threadLines = thread => {
  const { start, end } = placeOfThread(thread);
  return [start, end];
};

// Whether a thread's lines were deleted, nothing put in their place: the line it stands at is then the one over
// them, which nothing was said of.
const isThreadGone = thread => placeOfThread(thread).isGone;

// Whether they were rewritten so that nothing tells where they are: the lines of its number may be other text's. Not
// of lines a change took away, which the text no longer holds once that is accepted.
const isThreadUntold = thread => Boolean(placeOfThread(thread).isUntold) && !thread.anchorSide;

// Whether the lines of its number are other text's then (isAstray: standingPlace() in places.js), and nothing of
// the thread's to show. So on another file than the open one, whose text is not here to tell.
const isThreadAstray = thread => placeOfThread(thread).isAstray ?? isThreadUntold(thread);

// The view the file bar's switch offers that the user chose and the file is of the kind for (the rendered
// view for Markdown and specs): the file shows in it where its text shows. None for the source.
function chosenOver(file) {
  return fileViews.find(view => view.isChoice && state.chosen.has(view.name) && view.isFor(file)) || null;
}

// The thread in sight, where it is on the open file, with its line in the file's source ({thread, line}):
// the place the file's other view opens at. No line for a thread on the text the source does not show.
function steppedPlace() {
  const thread = state.isThreadLeft ? null : state.threads.find(candidate => candidate.id === state.thread && candidate.key === state.key);
  const right = views[state.sourceView]?.right;
  return thread && { thread, line: thread.isFile || thread.side === right ? placeOfThread(thread).start : thread.anchorSide === right ? thread.anchor : undefined };
}

// Shows the open file in the view (one the switch offers) or, chosen already, back in the source: at the
// thread in sight (steppedPlace()), which stays so; with none, the view at its first change, the source
// where it was. Keeps the choice for the next file of its kind.
function toggleView(view) {
  return queued(() => {
    const isOn = !state.chosen.has(view.name);
    keepView(view, isOn);
    const place = steppedPlace();
    return show(state.key, isOn ? place || undefined : place?.line ?? 'kept');
  });
}

function keepView(view, isOn) {
  state.chosen[isOn ? 'add' : 'delete'](view.name);
  keepChoice(view, isOn, state.isDocPage);
}

// The editor gave up comparing the open file's texts: the file is shown counted instead, unless its
// diff was asked for.
function gaveUp() {
  const file = state.files.find(candidate => candidate.key === state.key);
  if (!file || state.edit ||state.forcedDiffs.has(file.key)) {
    return;
  }
  state.givenUpFiles.add(`${file.key} ${state.sourceView} ${file.signature}`);
  queued(() => show(file.key));
}

// Shows All's diff, or hides it for the file as it is; the view stays where it is.
function toggleAllDiff() {
  return queued(() => {
    state.isAllDiffShown = !state.isAllDiffShown;
    return show(state.key, 'kept');
  });
}

// What an action was on: a change, the selected lines of some (a list), or the whole file.
function whatOf(change) {
  if (Array.isArray(change)) {
    return change.what || 'the selected lines';
  }
  return change ? 'a change' : 'the file';
}

// Carries out an action on a change of the open file, on the selected lines of its changes (a
// list), or on the whole file with no change named.
// isGoingOn (Space, or a change's ↓): then on to the next change, as n goes: the one that took this one's
// place, or the next one down, or into the next file. A file left with nothing more in the view opens the
// next anyway.
// home: another file than the open one to act in, {key, opened}, as a rendered spec's change of its other
// file is accepted from the doc the open file shows.
function act(action, change, isGoingOn = false, home = null) {
  if (state.isReadOnly) {
    return toast('A closed round is to read: its changes are committed.');
  }
  const [left, right] = actionSides[action];
  const { key, opened } = home || state;
  // The open file is on its way out, under the word of the one loading.
  if (!home && choice && !choice.isOpen) {
    return;
  }
  return queued(async () => {
    // Shown anew since it was asked for, after an earlier action say: the change's lines were read
    // from texts the file no longer has.
    if (!home && opened !== state.opened) {
      return;
    }
    const name = nameOf(opened.path);
    try {
      const expected = { left: opened.texts[left].sha, right: opened.texts[right].sha };
      const entry = await asked('/apply', { key, action, change, expected });
      toast(`${doneWords[action]} ${change ? `${whatOf(change)} in` : ''} ${name}`, 'Undo', () => flip(entry.id));
    } catch (error) {
      toast(error.message);
      // The file is not what was shown: show it as it is.
      state.signature = null;
      isGoingOn = false;
    }
    await refreshAll();
    // On from where the change was, as the view shown has the file anew: the change that took its place.
    if (isGoingOn && !home && state.key === key) {
      await state.shown?.afterAct?.();
    }
  });
}

// Edit, in the file bar: the open file's text is typed in where it stands, its bar Save and Cancel alone and
// the page's keys the editor's (takeKey()), till either. Meanwhile nothing draws the file anew (takeListing()) and
// no other file opens over what is typed (drawChosen()). A file shown rendered is edited in its source, at the
// line the doc stands at, and shows rendered again after: the choice kept for other files is not touched.
function startEdit() {
  return queued(async () => {
    if (state.edit || !state.opened?.texts.disk) {
      return;
    }
    const over = state.shown?.over ? state.shown : null;
    if (over) {
      state.chosen.delete(over.name);
      try {
        await show(state.key, over.lineInSight() ?? 'kept');
        // The view goes to the line once the texts are compared: before the first letter typed, not after it.
        await Promise.race([diffView.settled(), new Promise(resolve => setTimeout(resolve, 3000))]);
      } finally {
        state.chosen.add(over.name);
      }
    }
    // Another file chosen meanwhile is the one to show, not to edit.
    const disk = state.opened?.texts.disk;
    if (!disk || over && state.shown === over) {
      return;
    }
    if (!diffView.startEdit(disk.text)) {
      toast('Not edited here: its line endings are mixed, or it begins with a byte order mark, and saving would change them.');
      return over ? show(state.key, 'kept') : undefined;
    }
    state.edit = { key: state.key, text: disk.text, sha: disk.sha, signature: state.signature, isChanged: false };
    byId('work').classList.add('editing');
    const save = button(document.createElement('span'), 'Save', saveEdit, 'main');
    save.title = 'Write the file as it reads here (Cmd+S)';
    const cancel = button(document.createElement('span'), 'Cancel', cancelEdit);
    cancel.title = 'Leave the file as it is on disk';
    byId('fileActions').replaceChildren(save, cancel);
  });
}

// Writes the file if it is still the text the edit began from; else the edit stays, and the page says why. What
// was typed while it was being written stays too, to save next.
function saveEdit() {
  return queued(async () => {
    const { edit } = state;
    if (!edit) {
      return;
    }
    const text = diffView.editedText();
    if (text !== edit.text) {
      try {
        const entry = await asked('/edit', { key: edit.key, text, expected: edit.sha });
        toast(`Edited ${nameOf(entry.path)}`, 'Undo', () => flip(entry.id));
        Object.assign(edit, { text, sha: entry.after });
      } catch (error) {
        toast(`Not saved: ${error instanceof TypeError ? 'the redpen server does not answer.' : error.message}`);
        edit.signature = null;
        return lookAtEdited();
      }
    }
    if (diffView.editedText() === edit.text) {
      endEdit();
    }
    await refreshAll();
  });
}

// Cancel: at once with nothing typed; else its first click asks, and the second lets what was typed go.
function cancelEdit(event) {
  const isTyped = state.edit && diffView.editedText() !== state.edit.text;
  const cancel = event.currentTarget;
  if (isTyped && !cancel.dataset.asked) {
    cancel.dataset.asked = 'yes';
    cancel.textContent = 'Discard my edit';
    return;
  }
  return queued(async () => {
    if (state.edit) {
      endEdit();
      await show(state.key, 'kept');
    }
  });
}

function endEdit() {
  state.edit = null;
  // Drawn anew at the next look, whatever changed meanwhile, its bar with it.
  state.signature = null;
  byId('work').classList.remove('editing');
  drawHeld(null);
  // Its words said "edit": said anew, of a comment.
  delete byId('held').dataset.held;
  diffView.stopEdit();
}

// Says whether the file being edited changed on disk since the edit began; an accept of it made meanwhile changes
// its signature too, and is no such change.
async function lookAtEdited() {
  const { edit } = state;
  const signature = state.files.find(file => file.key === edit.key)?.signature;
  if (signature === edit.signature) {
    return;
  }
  try {
    const { texts } = await asked(`/file/${edit.key}?texts=none`);
    Object.assign(edit, { signature, isChanged: texts.disk.sha !== edit.sha });
    drawHeld(edit.isChanged ? 'edited' : null);
  } catch {
    // Asked again at the next look.
  }
}

// Carries out a whole-file action on each file under a folder that has something in the view, as
// one entry of History, undone with one Undo.
function actFolder(action, folder, files) {
  return queued(async () => {
    try {
      const entry = await asked('/apply-files', {
        keys: files.map(file => file.key),
        action,
        signatures: Object.fromEntries(files.map(file => [file.key, file.signature])),
        folder: folder.path,
      });
      toast(`${doneWords[action]} ${entry.files} file${entry.files === 1 ? '' : 's'} in ${placeName(entry)}`, 'Undo', () => flip(entry.id));
    } catch (error) {
      toast(error.message);
    }
    await refreshAll();
  });
}

// Accepts every generated file with something pending, as one History line with one Undo.
function actGenerated(files) {
  return queued(async () => {
    try {
      const entry = await asked('/apply-files', {
        keys: files.map(file => file.key),
        action: 'accept',
        signatures: Object.fromEntries(files.map(file => [file.key, file.signature])),
        generated: true,
      });
      toast(`Accepted ${entry.files} generated file${entry.files === 1 ? '' : 's'}`, 'Undo', () => flip(entry.id));
    } catch (error) {
      toast(error.message);
    }
    await refreshAll();
  });
}

// What a History entry was on, by name: a file, a folder its files were in, an overview item, or the
// generated files.
function placeName(entry) {
  if (entry.item) {
    return `“${entry.item}”`;
  }
  if (entry.commit) {
    return `commit ${entry.commit}`;
  }
  if (entry.all) {
    return 'all files';
  }
  if (entry.generated) {
    return 'generated files';
  }
  return entry.folder ? `${nameOf(entry.path.slice(0, -1))}/` : nameOf(entry.path);
}

function flip(id) {
  return queued(() => flipNow(id));
}

// Undoes a History entry, or redoes an undone one; says whether it did.
async function flipNow(id) {
  let isFlipped = false;
  try {
    const entry = await asked('/flip', { id });
    toast(`${entry.isUndone ? 'Undid' : 'Redid'}: ${doneWords[entry.action].toLowerCase()} in ${placeName(entry)}`);
    isFlipped = true;
  } catch (error) {
    toast(error.message);
  }
  await refreshAll();
  return isFlipped;
}

// Cmd+Z: undoes History's newest entry not undone, as its Undo does.
function undoLast() {
  return queued(async () => {
    const entry = (await asked('/journal')).find(candidate => candidate.action !== 'rebase' && !candidate.isUndone);
    if (!entry) {
      return toast('Nothing to undo.');
    }
    if (!entry.canFlip) {
      return toast(`Not undone: ${placeName(entry)} changed since it was ${doneWords[entry.action].toLowerCase()}.`);
    }
    if (await flipNow(entry.id)) {
      state.redoable.push(entry.id);
    }
  });
}

// Cmd+Shift+Z: redoes what Cmd+Z undid last, while History still has it undone.
function redoLast() {
  return queued(async () => {
    const id = state.redoable.pop();
    const entry = id && (await asked('/journal')).find(candidate => candidate.id === id);
    if (!entry?.isUndone) {
      state.redoable = [];
      return toast('Nothing to redo.');
    }
    if (!(await flipNow(id))) {
      state.redoable.push(id);
    }
  });
}

// Steps to the next or previous change; past the open file's last or first one, into the file
// after or before it in the list, round the list's ends, at its first change or its last. A spec's files
// shown rendered are one doc, the whole spec, whose changes are all stepped through in it: past its last
// or first one is the file after or before those; with none, the doc's own first change, or its last.
function step(direction) {
  return queued(() => stepNow(direction));
}

async function stepNow(direction) {
  // A step to a change leaves the thread last stepped to: its place among the threads shows no more.
  state.isThreadLeft = true;
  drawProgress();
  const files = listed();
  if (state.plain && files.length) {
    // From an unchanged file, to the changed one after or before it in the tree.
    const here = { path: state.plain, isOther: false };
    const next = direction === 'next'
      ? files.find(file => treeOrder(file, here) > 0) || files[0]
      : files.findLast(file => treeOrder(file, here) < 0) || files.at(-1);
    return show(next.key, direction === 'next' ? undefined : 'last');
  }
  if (!state.key || !files.length || (state.isText && state.shown?.go(direction))) {
    return;
  }
  const index = files.findIndex(file => file.key === state.key);
  const turn = direction === 'next' ? 1 : files.length - 1;
  // The files that way from the open one, round the list, the open one last.
  const round = files.map((file, steps) => files[(index + (steps + 1) * turn) % files.length]);
  const spec = state.shown === renderedView && files[index]?.spec;
  const neighbour = round.find(file => !spec || file.spec !== spec) || files[index];
  await show(neighbour.key, direction === 'next' ? 'first' : 'last');
}

// Opens the change Claude made in answer to a comment: its file at its line. Or a file at what a link into the
// page names in it (openLinked()), a line or a place by its id ({id}).
function open({ key, line }) {
  const listedFile = state.files.find(candidate => candidate.key === key);
  if (listedFile) {
    return choose(listedFile.path, () => show(key, line || undefined), true);
  }
  // One the page has not listed yet may be by its turn.
  return queued(async () => {
    const file = state.files.find(candidate => candidate.key === key);
    if (!file) {
      return toast('The page no longer lists that file.');
    }
    unfold(file.path);
    await show(key, line || undefined);
  });
}

// The threads in the order a reader meets them: the files as the server orders them for reading (a file's
// readingOrder: the tree's order, a spec's files in the order the spec includes them), a file's by their
// lines; those on no file of the list last. A draft of a reply is its thread's, stepped to and counted as
// that thread (isNestedReply()): left out, but where the list is of every comment (withReplies), right after it.
function orderedThreads(withReplies = false) {
  const rank = new Map(state.files.map((file, index) => [file.key, file.readingOrder ?? index]));
  const threads = state.threads.filter(thread => !isNestedReply(thread, state.threads))
    .sort((a, b) => (rank.get(a.key) ?? Infinity) - (rank.get(b.key) ?? Infinity) || listedPlace(a).start - listedPlace(b).start);
  return withReplies ? threads.flatMap(thread => [thread, ...state.threads.filter(other => other.replyTo === thread.id)]) : threads;
}

// Whose turn a thread is and its next step (threadTurn() in editor.js), its draft of a reply told with it.
const turnOf = thread => threadTurn(thread, replyDraftOf(thread), state.agent);
const replyDraftOf = thread => (thread.replied ? state.threads.find(other => other.id === thread.replied) : undefined);

// The forge of the review's change (forges.js): GitHub for a PR's review, Gerrit for a CL's, as the
// review's delivery says; none in a review of neither, which draws nothing of what follows. What is said
// below of a PR's review and of GitHub holds of a CL's and of Gerrit, in the forge's own words.
const forge = () => forgeOf(state.delivery);

// What the review's threads are called: a PR review's are comments, drafts for GitHub and GitHub's own.
function threadWord(count) {
  return `${forgeOf(state.delivery) ? 'comment' : 'thread'}${count === 1 ? '' : 's'}`;
}

// The threads the user has something to do with: a draft to accept or to redo, a thread to resolve, and a draft to
// post, which waits on nobody but is posted by the user. Not one that waits for the agent or is on the forge.
const todoThreads = () => orderedThreads().filter(thread => (({ level, count }) => level === 'needs' || count === 'to post')(turnOf(thread)));

// Whether the page lists and steps through all the threads, not those to do alone: as the user chose, and where
// none is to do.
const isSteppingAll = () => state.isAllChosen || !todoThreads().length;

// The threads the page lists and steps through, of those two; withReplies, each one's draft of a reply after it.
function steppedThreads(withReplies = false) {
  if (isSteppingAll()) {
    return orderedThreads(withReplies);
  }
  const ids = new Set(todoThreads().map(thread => thread.id));
  return orderedThreads(withReplies).filter(thread => ids.has(thread.id) || ids.has(thread.replyTo));
}

// How many threads are at each step, in the words of their chips, what waits on the user first: ['3 to accept',
// '2 to post'].
function countedTurns(threads) {
  const turns = threads.map(turnOf);
  const words = new Set(['needs', 'waits'].flatMap(level => turns.filter(turn => turn.level === level).map(turn => turn.count)));
  return [...words].map(word => `${turns.filter(turn => turn.count === word).length} ${word}`);
}

// What the threads' two counts read: those to do, by what they are where all are one thing, and all of them.
function threadCounts() {
  const todo = todoThreads();
  const told = countedTurns(todo);
  const count = orderedThreads().length;
  return { todo: told.length > 1 ? `${todo.length} to do` : told.join(), all: `${count} ${threadWord(count)}` };
}

// The place of the thread last stepped to among the threads, in the order they are stepped through
// ("2 of 3"); '' once it is gone, with none stepped to yet, or once the reader stepped on to a change.
function threadPlace() {
  const threads = steppedThreads();
  const index = state.isThreadLeft ? -1 : threads.findIndex(thread => thread.id === state.thread);
  return index < 0 ? '' : `${index + 1} of ${threads.length}`;
}

// A PR review's comments are listed in their own drawer, Comments; another review's threads in the strip at the
// bottom.
const isThreadsListShown = () => !byId(state.isPrReview ? 'comments' : 'waitingList').hidden;

// A count of threads pressed, of those to do or of all (isAll): its list shown, and ‹ and › step through it from
// then on; the one listed pressed again, the list put away.
function pressThreads(isAll) {
  if (!state.isPrReview) {
    return toggleWaitingList();
  }
  return queued(async () => {
    if (isAll === isSteppingAll() && isThreadsListShown()) {
      return closeDrawer('comments');
    }
    chooseThreads(isAll);
    await showDrawer('comments');
  });
}

// Lists and steps through all the threads, or those to do alone. All is no choice where none is to do: those that
// come are shown as they come.
function chooseThreads(isAll) {
  if (isAll !== isSteppingAll()) {
    state.isAllChosen = isAll;
    drawProgress();
    // The boxes' own ‹ and ›, with the place between them.
    drawThreads();
  }
}

// Shows a thread: its file at its lines, in a view that has the text it is on.
async function showThread(thread) {
  // A draft of a reply shows in its thread, which is stepped to, opened for it where folded.
  if (isNestedReply(thread, state.threads)) {
    openFolded(thread.replyTo);
    // Drawn anew, though nothing of the threads changed: the fold opens.
    diffView.threadsDrawn = null;
    state.renderedDrawn = null;
    thread = state.threads.find(other => other.id === thread.replyTo);
  }
  const file = state.files.find(candidate => candidate.key === thread.key);
  state.thread = thread.id;
  state.isThreadLeft = false;
  diffView.currentThread = thread.id;
  // Its place among the threads, beside their count and in their list, the strip's or the Comments drawer's.
  drawProgress();
  drawWaiting();
  markComment();
  // The Comments drawer, open, shows an overview item's thread under its row, and only the one stepped to.
  const isListed = state.isPrReview && !byId('comments').hidden;
  if (isListed && (thread.item != null || byId('commentList').querySelector('.thread'))) {
    renderComments();
  }
  if (isListed && thread.item != null) {
    return byId('commentList').querySelector('li.current')?.scrollIntoView({ block: 'nearest' });
  }
  // A thread on an overview item stands under it, in the drawer; in a PR's review, in the fold of the
  // changes by purpose, which opens for it.
  if (thread.item != null) {
    if (state.isPrReview) {
      state.isPurposeOpen = true;
    }
    await showDrawer('overview');
    const item = [...byId('outline').querySelectorAll('.item')].find(section => section.querySelector('.title')?.textContent === thread.item);
    return item?.scrollIntoView({ block: 'nearest' });
  }
  // A thread on a folder stands under its row, in a view that lists the folder: in the tree, which a flat
  // list goes back to for it, the choice kept as it was.
  if (thread.folder != null) {
    if (state.isFlat) {
      state.isFlat = false;
      drawFlatButton();
    }
    unfold(thread.folder);
    const row = () => [...byId('list').querySelectorAll('details.folder')].find(fold => fold.dataset.path === thread.folder);
    drawList();
    if (!row() && state.view !== 'all') {
      // Its files all reviewed: Reviewed turned on for it, the choice kept as it was.
      setView('all');
      drawList();
    }
    return row() ? row().scrollIntoView({ block: 'nearest' }) : toast('The list no longer shows the folder of that thread.');
  }
  if (!file) {
    // On a file the review has no change in: the file as it is, at the thread's lines.
    return thread.path ? openPlain(thread.path, thread.isFile ? undefined : listedPlace(thread).start)
      : toast('The page no longer lists the file of that thread.');
  }
  const shownView = state.view;
  // Every view shows the file as it is now: a thread on the accepted text is placed there (onShownText()).
  const right = 'disk';
  // Its file comes into sight even when it is the one open, in a folder folded since.
  unfold(file.path);
  const line = thread.isFile || thread.side === right ? listedPlace(thread).start : thread.anchorSide === right ? thread.anchor : undefined;
  const over = chosenOver(file);
  if (!over) {
    return show(thread.key, line);
  }
  // In the view drawn over the source (the rendered doc): in place, where it shows the file in this view
  // already.
  if (state.shown === over && state.key === thread.key && state.view === shownView) {
    return over.focusThread(thread);
  }
  await show(thread.key, { thread, line });
}

// Opens the folders the file at path is in that were folded by hand.
function unfold(path) {
  for (const folder of state.closedFolders) {
    if (path.startsWith(folder)) {
      state.closedFolders.delete(folder);
    }
  }
}

// The thread a step from the reader's place goes to, of the threads in the order they are stepped through:
// forwards the first at or after that place, backwards the last behind it, round the ends where there is
// none. Behind are the threads of the files before the open one, and of the open file (shown rendered, a
// spec's files, one doc) those its view says are above what is in sight (isThreadBehind()); one the view
// cannot place is neither, and is reached by the steps after. With no file of the review open, the first
// thread, or the last.
function threadFromPlace(threads, direction) {
  const open = state.files.find(file => file.key === state.key);
  const rank = file => file.readingOrder ?? state.files.indexOf(file);
  const spec = state.shown === renderedView && open?.spec;
  const isBehind = thread => {
    const file = state.files.find(candidate => candidate.key === thread.key);
    if (!open || !file) {
      return false;
    }
    if (file !== open && !(spec && file.spec === spec)) {
      return rank(file) < rank(open);
    }
    return state.shown?.isThreadBehind ? state.shown.isThreadBehind(thread) : false;
  };
  return direction === 'next' ? threads.find(thread => isBehind(thread) === false) || threads[0]
    : threads.findLast(thread => isBehind(thread) === true) || threads.at(-1);
}

// Steps to the next or previous of the threads stepped through (steppedThreads()), through every file's, round
// the ends: from the one last stepped to, or from the thread whose ‹ or › was pressed (from, its id), though it
// is not among them itself, as one just accepted; with none, from the reader's place, to the first thread at or
// after it, or the last before it.
function stepThread(direction, from = state.thread) {
  return queued(async () => {
    const threads = steppedThreads();
    if (!threads.length) {
      return toast('No thread is open.');
    }
    const all = orderedThreads();
    const at = all.findIndex(thread => thread.id === from);
    if (at < 0) {
      return showThread(threadFromPlace(threads, direction));
    }
    // From the one after it round to itself, or back so.
    const round = [...all.slice(at + 1), ...all.slice(0, at + 1)];
    const isStepped = thread => threads.some(({ id }) => id === thread.id);
    await showThread(direction === 'next' ? round.find(isStepped) : [...round.slice(0, -1).reverse(), all[at]].find(isStepped));
  });
}

// What a step goes to, in the words of ‹'s and ›'s tooltips.
const steppedWord = () => (isSteppingAll() ? threadWord(1) : 'to do');

// An open thread's ‹ and ›, beside its Close: to the previous and the next thread from this one, as the
// bar's ‹ and › step (stepThread()), its place among them between the two ("2 of 3"), where it is one of them.
// None while there is no other.
function threadStepsOf(thread) {
  const threads = steppedThreads();
  const index = threads.findIndex(other => other.id === thread.id);
  const steps = document.createElement('span');
  steps.className = 'threadSteps';
  if (threads.some(other => other.id !== thread.id)) {
    button(steps, '‹', () => stepThread('previous', thread.id), 'quiet').title = `Previous ${steppedWord()} (Shift+t)`;
    if (index >= 0) {
      steps.append(span('stepPlace', `${index + 1} of ${threads.length}`));
    }
    button(steps, '›', () => stepThread('next', thread.id), 'quiet').title = `Next ${steppedWord()} (t)`;
  }
  return steps;
}

// The page's keys: n or j and p or k step through the changes, as Alt+↓ and Alt+↑ do; a carries out
// the current change's own action and stays, Space that and on to the next change; r opens a comment on the selected text, or else on that change; t and Shift+t step through the
// threads; d shows or hides All's diff; Cmd+F (Ctrl+F) opens the Find of a view that has its own; Cmd+Z (Ctrl+Z)
// undoes the last Accept or Unaccept, Cmd+Shift+Z redoes it.
// Whether the focus came by Tab, not by a pointer: the keys show where it is.
let isFocusTabbed = false;

function takeKey(event) {
  const key = (event.altKey ? 'Alt+' : '') + event.key;
  if (event.key === 'Tab') {
    isFocusTabbed = true;
  }
  // While the file is edited every key is the editor's, Cmd+Z too, but Cmd+S.
  if (state.edit) {
    if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 's') {
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) {
        saveEdit();
      }
    }
    return;
  }
  // Cmd+F over a view with a Find of its own, from a field too, and the keys of its box while it is open: not
  // the browser's, nor the app's, whose Find would open beside it.
  if (state.shown?.takeFindKey?.(event)) {
    event.preventDefault();
    event.stopPropagation();
    return;
  }
  // A letter typed into a field is the field's; the editor's own text is no such field.
  const isTyped = !event.altKey && event.target.closest?.('input, textarea') && !diffView.hasTextFocus();
  const isOpen = state.key || state.plain;
  if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'z' && !isTyped && !event.isComposing) {
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) {
      event.shiftKey ? redoLast() : undoLast();
    }
    return;
  }
  if (event.metaKey || event.ctrlKey || event.isComposing || isTyped || (!isOpen && !state.threads.length)) {
    return;
  }
  if (key === 't' || key === 'T') {
    stepThread(key === 't' ? 'next' : 'previous');
  } else if (!isOpen) {
    return;
  } else if (steps[key]) {
    step(steps[key]);
  } else if (key === ' ' && isFocusTabbed && event.target.matches?.('button, summary, a[href], [role=button]')) {
    // A button or a folder reached by Tab takes Space as its own press; one clicked keeps the focus,
    // and Space still accepts.
    return;
  } else if (key === 'v') {
    // The file bar's switch: the view it offers, or back to the source.
    if (state.offered.length) {
      toggleView(state.offered[0]);
    }
  } else if (key === 'a' || key === ' ' || key === 'r' || key === 'd' || key === 'b') {
    // The view shown takes its keys: a and Space its current change's action, r a comment, d and b its modes.
    if (state.shown?.takeKey) {
      state.shown.takeKey(key, event);
    } else if (key === 'r') {
      toast(state.plain ? 'Its text is not shown: there is nothing to select.' : 'Select text, or step to a change, then press r.');
    }
  } else {
    return;
  }
  // The editor must not take the key for its own.
  event.preventDefault();
  event.stopPropagation();
}

async function refreshAll() {
  // What the user just did on the page, not a change from elsewhere: refresh() holds none of it back.
  state.isOwnChange = true;
  try {
    await refresh();
  } finally {
    state.isOwnChange = false;
  }
  if (!byId('history').hidden) {
    await drawJournal();
  }
  if (!byId('overview').hidden) {
    await drawOverview();
  }
  // Commit, open beside the review: what an Accept or an Undo changed of the files to commit.
  if (!byId('commit').hidden && commitState.plan) {
    commitState.plan = await asked('/commit').catch(() => commitState.plan);
    fillDrafts();
  }
}

// How a text ends its lines: CRLF, LF or CR, mixed with more than one, '' with no line break.
function endingsOf(text) {
  const kinds = [[/\r\n/, 'CRLF'], [/(?<!\r)\n/, 'LF'], [/\r(?!\n)/, 'CR']].filter(([found]) => found.test(text)).map(([, name]) => name);
  return kinds.length > 1 ? 'mixed' : kinds[0] || '';
}

// A session's file changed since its last edit by someone or something else: its diff shows those
// changes as the session's. Not in Pending where nothing of the file is pending: its review is done, and
// the tag would only stand on files a formatter or a commit hook touched since.
function editedElsewhere(file, view) {
  if (!file.isEditedElsewhere || view === 'pending' && !file.pending) {
    return [];
  }
  const made = span('state again', 'edited elsewhere');
  made.title = 'Changed since this session\'s last edit to it by someone or something else (another session, you, a formatter, a shell command): its diff shows those changes as the session\'s';
  return [made];
}

// A session's file whose text is HEAD's: its change is committed, from the page or elsewhere, and
// Commit has nothing of it to take. A git review's files are committed or its own.
function committed(file) {
  if (!file.isCommitted || state.isGit) {
    return [];
  }
  const made = span('state', 'committed');
  made.title = 'Committed: it reads as at HEAD, so Commit has nothing of it to take';
  return [made];
}

// The file made executable in the view, or no longer: +x or −x; else nothing.
function modeChange(file, view) {
  const [before, after] = [file.mode?.[views[view].left], file.mode?.[views[view].right]];
  if (before == null || after == null || before === after) {
    return [];
  }
  const made = span('state mode', after ? '+x' : '−x');
  made.title = after ? 'Made executable; Accept file takes it along' : 'No longer executable; Accept file takes it along';
  return [made];
}

// What each of a file's three texts is called beside its picture.
// Where a file moved to another folder was, as the list and the file bar say it: its old folder, or
// its old path where its name changed too or it was at the top; from the tree's top, or, for a file
// outside the work's tree, from the folder it is in now (../util.js).
function movedFromShown(file) {
  const root = file.isOther ? '' : state.top || workRoot();
  let from;
  if (root && file.movedFrom.startsWith(root)) {
    from = file.movedFrom.slice(root.length);
  } else {
    const here = file.path.split('/').slice(0, -1);
    const there = file.movedFrom.split('/');
    let shared = 0;
    while (shared < here.length && shared < there.length - 1 && here[shared] === there[shared]) {
      shared++;
    }
    from = [...Array(here.length - shared).fill('..'), ...there.slice(shared)].join('/');
  }
  const folder = from.slice(0, from.lastIndexOf('/') + 1);
  return folder && nameOf(file.movedFrom) === nameOf(file.path) ? folder : from;
}

// The file bar's path (path, as it shows it), in parts the bar cuts one after the other where it is
// short (page.css): the folder, from its start; then where a moved file was, so too; then the name, in
// its middle, its end (nameEnd) kept whole. A file moved within its folder says its old name, then its
// new one; one moved to another folder, its name, then ← where it was, as the list does. The marks
// keep a path's slashes in their places in a part cut from its start.
function pathParts(path, file) {
  const named = span('named', '');
  const name = nameOf(path);
  const end = nameEnd(name);
  const nameShown = named.appendChild(span('name', ''));
  nameShown.append(span('head', name.slice(0, name.length - end.length)), span('tail', end));
  if (file && isRenamedInFolder(file)) {
    named.prepend(span('from', `‎${nameOf(file.movedFrom)}‎`), span('arrow', ' → '));
  } else if (file?.movedFrom) {
    named.append(span('arrow', ' ← '), span('from', `‎${movedFromShown(file)}‎`));
  }
  named.classList.toggle('moved', Boolean(file?.movedFrom));
  const folder = path.slice(0, path.length - name.length);
  return folder ? [span('folder', `‎${folder}‎`), named] : [named];
}

// Draws the file bar's path from its parts, and says how many characters it has (--chars): the bar keeps
// it room for those, up to a length, its buttons going under it where they leave it less (page.css).
function drawPath(parts) {
  const path = byId('filePath');
  path.replaceChildren(...parts);
  path.style.setProperty('--chars', path.textContent.replace(/\u200e/g, '').length);
}

// The end of a file's name the file bar keeps whole when it cuts the name: its last 14 characters, from
// the first word that starts among them where that leaves 6 or more (2026-11.md, not s-2026-11.md).
function nameEnd(name) {
  const end = name.slice(-14);
  const word = end.search(/(?<=[-_. ])[^-_. ]/);
  return word > 0 && end.length - word >= 6 ? end.slice(word) : end;
}

function counts(count) {
  if (!count) {
    return [];
  }
  if (count.isBinary) {
    return [span('state', 'binary')];
  }
  return [span('plus', `+${count.added}`), ' ', span('minus', `−${count.removed}`)];
}

// Shows a view (pending, all): the same file in it, if it has changes there, else its first; Show since
// left.
function showView(name) {
  return queued(async () => {
    setView(name);
    await show(inView().some(file => file.key === state.key) ? state.key : listed()[0]?.key || null);
  });
}

function setView(name) {
  state.view = name;
  state.sinceKey = null;
  drawViews();
}

function drawViews() {
  // A closed round has one view, its files' whole change, and nothing to review.
  const reviewed = byId('reviewedButton');
  reviewed.hidden = state.isReadOnly;
  reviewed.classList.toggle('chosen', state.view === 'all');
  reviewed.setAttribute('aria-pressed', String(state.view === 'all'));
  const done = state.files.filter(file => isReviewed(file) && !file.isGenerated).length;
  reviewed.querySelector('.label').textContent = done ? `Reviewed · ${done}` : 'Reviewed';
  // A rubber stamp: everything pending, accepted at once.
  const pending = state.files.filter(file => file.pending).length;
  byId('acceptAllButton').hidden = !pending || state.isReadOnly;
  byId('acceptAllButton').textContent = `Accept all · ${pending}`;
}

// Accepts what is pending of every file, as one History line with one Undo.
function acceptAll() {
  return queued(async () => {
    try {
      const entry = await asked('/accept-all', {
        signatures: Object.fromEntries(state.files.filter(file => file.pending).map(file => [file.key, file.signature])),
      });
      toast(`Accepted all · ${entry.files} file${entry.files === 1 ? '' : 's'}`, 'Undo', () => flip(entry.id));
    } catch (error) {
      toast(error.message);
    }
    await refreshAll();
  });
}

// Whether the page still looks for changed files; and the threads, those to do and all of them. How far the
// review is the tabs say, Pending against All: a count
// of the reviewed files here as well said it twice, and read as a place for review comments.
function drawProgress() {
  byId('progress').textContent = state.isScanning ? 'looking for changed files…' : '';
  // Comments written and not sent, in a PR's review: its Comments drawer lists them (elsewhere the strip does).
  const unsent = state.isPrReview ? unsentList().length : 0;
  // Shown with no thread too where some are resolved on the forge, or not sent: the drawer it opens has them.
  byId('threadSteps').hidden = !state.threads.length && !unsent && !state.allThreads.some(thread => thread.isResolved);
  // One control, ‹ and › round two counts, "5 to do" and "12 comments", each a way to its list (pressThreads()).
  // The one stepped through is marked where there are both, and after a step reads the place of the one in sight
  // in its stead ("3 of 12"), so that a step shows even where the next thread is in the same change, and the count
  // again once a step to a change leaves it. Both words are in it, one hidden (page.css), so it is as wide as the
  // wider and nothing moves.
  const todo = todoThreads();
  const counts = threadCounts();
  const isAll = isSteppingAll();
  const isShown = isThreadsListShown();
  const place = threadPlace();
  for (const [id, words, isStepped] of [['todoButton', counts.todo, !isAll], ['threadsButton', counts.all, isAll]]) {
    const made = byId(id);
    made.querySelector('.threadCount').textContent = words;
    made.querySelector('.threadPlace').textContent = isStepped ? place : '';
    made.classList.toggle('placed', isStepped && !!place);
    made.classList.toggle('chosen', isStepped && (todo.length > 0 || state.isPrReview && isShown));
    // What it shows or hides: the Comments drawer, or the strip's list.
    made.setAttribute('aria-controls', state.isPrReview ? 'comments' : 'waitingList');
    made.setAttribute('aria-expanded', String(isStepped && isShown));
  }
  const inSight = place ? `The ${threadWord(1)} in sight, ${place}. ` : '';
  byId('todoButton').hidden = !todo.length;
  byId('todoButton').classList.toggle('needs', todo.some(thread => turnOf(thread).level === 'needs'));
  byId('todoButton').title = `${isAll ? '' : inSight}${countedTurns(todo).join(', ')}. Lists these alone, and ‹ › step through them`;
  byId('threadsButton').title = todo.length ? `${isAll ? inSight : ''}All the ${threadWord(2)}, the answered too. Lists them, and ‹ › step through them`
    : `${inSight}Shows or hides the ${threadWord(2)}' list, ${state.isPrReview ? 'in the Comments drawer' : 'at the bottom of the page'}`;
  byId('previousThread').title = `Previous ${steppedWord()} (Shift+t)`;
  byId('nextThread').title = `Next ${steppedWord()} (t)`;
  byId('unsentButton').hidden = !unsent;
  byId('unsentButton').textContent = `${unsent} not sent`;
  byId('unsentButton').title = `Written here and not sent: opens ${unsent > 1 ? 'the last one' : 'it'}`;
  // The drawer's title is the count it lists.
  byId('commentsTitle').textContent = isAll ? counts.all : counts.todo;
}

// What the list and the waiting comments were last drawn from: a poll that found nothing new
// leaves them alone, with the pointer's place and the open fold. And the file the list last brought
// into sight.
const drawn = { list: '', waiting: '', chosen: null };

function drawList() {
  const marked = markedPath();
  const drawing = JSON.stringify([state.view, state.key, state.plain, marked, state.isFlat,
    state.areUnchangedShown, state.top, state.foldersRead, ...state.widenedFolders, '', ...state.narrowedFolders, '', ...state.closedFolders, '', ...state.goneFolders,
    shownInList().map(file => [file.key, file.movedFrom, changeIn(file), file.all, file.isNew, file.isGone, file.isUncarried, file.isGenerated, file.isCommitted, !file.pending, !file.accepted, file.isUnchanged]),
    state.threads.filter(thread => thread.folder != null).map(thread => [thread.id, thread.folder, thread.id === state.thread,
      // Whose a draft is (draftedBy): Accept and Unaccept change that alone.
      ...thread.entries.map(entry => [entry.by, entry.draftedBy, entry.state, entry.text])]), state.folderReply?.path,
    // A folder's draft opened to reword, or closed (draftEdit).
    draftEdit.id]);
  if (drawing === drawn.list) {
    return;
  }
  drawn.list = drawing;
  const isFull = Boolean(state.top);
  // A file of the full tree with no change in the view: greyed, with its mark if the review has it.
  const plainRow = (file, depth) => {
    const made = document.createElement('button');
    const recorded = state.files.find(candidate => candidate.path === file.path && !candidate.isUnchanged);
    made.className = `file plain${file.path === marked ? ' chosen' : ''}`;
    made.style.setProperty('--depth', depth);
    made.title = file.path;
    made.append(span(`mark${recorded && !recorded.pending ? ' done' : ''}`, !recorded ? '' : !recorded.pending ? '✓' : recorded.accepted ? '◐' : ''));
    made.append(span('name', nameOf(file.path)));
    actOnClick(made, () => showPlain(file.path));
    return made;
  };
  const fileRow = (file, depth) => {
    if (file.isPlain || file.isUnchanged) {
      return plainRow(file, depth);
    }
    const made = document.createElement('button');
    // Reviewed, in Pending: faded, with the lines it changed, and opened where what was done shows.
    const isFaded = !file.pending;
    made.className = `file${isFaded ? ' reviewed' : ''}${file.path === marked ? ' chosen' : ''}`;
    made.style.setProperty('--depth', depth);
    made.title = isFaded ? `${file.path}\nReviewed: nothing pending.` : file.path;
    // ✓ with nothing of the file pending, ◐ with a part of it accepted.
    const mark = made.appendChild(span(`mark${file.pending ? '' : ' done'}`, !file.pending ? '✓' : file.accepted ? '◐' : ''));
    mark.title = !file.pending ? 'Nothing pending' : file.accepted ? 'Accepted in part' : '';
    // A file moved within its folder: its old name, then its new one; moved to another folder: its
    // name, then ← its old folder (its old path, when its name changed too or it was at the top), and
    // its whole old path in the tooltip.
    const isRenamed = isRenamedInFolder(file);
    // A file deleted is struck through, one made is in the added lines' colour.
    made.append(span(`name${file.isGone ? ' gone' : file.isNew ? ' new' : ''}`, isRenamed ? `${nameOf(file.movedFrom)} → ${nameOf(file.path)}` : nameOf(file.path)));
    if (file.movedFrom) {
      made.title = `${made.title}\nMoved from ${file.movedFrom}`;
      if (!isRenamed) {
        made.append(span('from', `← ${movedFromShown(file)}`));
      }
    }
    made.append(span('spring', ''));
    if (file.isLink) {
      made.appendChild(span('state', 'link')).title = 'A symbolic link: its change is where it points, accepted whole';
    }
    made.append(...modeChange(file, isFaded ? 'all' : viewIn(file)), ...editedElsewhere(file, state.view));
    // Committed says more than made or deleted, which the name's style still shows, and leaves the name room.
    const tagged = committed(file);
    if (!tagged.length && (file.isGone || file.isNew)) {
      tagged.push(span('state', file.isGone ? 'gone' : 'new'));
    }
    made.append(...tagged);
    if (file.agents?.length) {
      made.appendChild(span('state', `by ${file.agents.join(', ')}`)).title = `Edited by the session's subagent${file.agents.length > 1 ? 's' : ''}: ${file.agents.join(', ')}`;
    }
    if (file.isUncarried) {
      made.appendChild(span('state again', 'rebased')).title = 'The branch was rebased, and what was accepted in this file did not fit the new base: nothing of it is accepted now, look at it again';
    }
    made.append(...counts(isFaded ? file.all : changeIn(file)));
    actOnClick(made, () => choose(file.path, () => show(file.key)));
    return made;
  };
  // A folder's row folds what is in it. It says how far the changed files in it are, ✓ and ◐ as a
  // file's mark, and, folded, their lines added and removed. A folder of the full tree with none is
  // greyed and folded until opened, and read as it is.
  const folderRow = (folder, depth, canWiden) => {
    const under = filesUnder(folder).filter(file => !file.isPlain);
    const isChanged = under.length > 0;
    // Its thread, and the box to comment or reply in while it is open.
    const thread = state.threads.find(candidate => candidate.folder === folder.path);
    // One left unsent (unsent.js) is open again, with what was typed, while no other folder's box is.
    const left = !state.folderReply && unsentOf(`folder:${folder.path}`);
    if (left) {
      state.folderReply = { path: folder.path, text: left.text };
    }
    const writing = state.folderReply?.path === folder.path ? state.folderReply : null;
    const fold = document.createElement('details');
    fold.className = `folder${isChanged ? '' : ' plain'}`;
    fold.dataset.path = folder.path;
    fold.open = isChanged ? !state.closedFolders.has(folder.path) : state.openedFolders.has(folder.path);
    fold.addEventListener('toggle', () => {
      if (!fold.open) {
        state.closedFolders.add(folder.path);
        state.openedFolders.delete(folder.path);
        return;
      }
      state.closedFolders.delete(folder.path);
      state.openedFolders.add(folder.path);
      if (canWiden && !state.folders.has(folder.path)) {
        // Read beside the queue, as a large repository's takes a while; the read under way may have it.
        Promise.resolve(folderReading).then(() => state.folders.has(folder.path) || readFolders([folder.path])).then(() => queued(drawList));
      }
    });
    const head = fold.appendChild(document.createElement('summary'));
    head.style.setProperty('--depth', depth);
    head.title = folder.path;
    // A folder gone with its files is struck through, as they are, and says so.
    const isGone = state.goneFolders.has(folder.path);
    const name = head.appendChild(span(`name${isGone && !(canWiden && isChanged) ? ' gone' : ''}`, canWiden && isChanged ? '' : folder.name));
    if (canWiden && isChanged) {
      // In the full tree each folder of the row widens or narrows on a click, the fold the rest of it.
      // Its tooltip says how much a narrow one leaves out.
      folder.segments.forEach(({ name: segment, path, hidden }, at) => {
        const isWide = at === folder.segments.length - 1 && folder.isWide;
        const made = name.appendChild(span(`segment${isWide ? ' wide' : ''}${state.goneFolders.has(path) ? ' gone' : ''}`, segment));
        made.title = isWide ? `Show only the changed files of ${segment}` : `Show every file of ${segment}${hidden ? ` (${hidden} more)` : ''}`;
        // A button to the keys too: Tab reaches it, Enter or Space widens or narrows.
        made.tabIndex = 0;
        made.setAttribute('role', 'button');
        made.dataset.path = path;
        made.addEventListener('click', event => {
          event.preventDefault();
          widen(path, !isWide);
        });
        made.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            event.stopPropagation();
            widen(path, !isWide);
          }
        });
        if (at < folder.segments.length - 1) {
          name.append('/');
        }
      });
    }
    if (under.some(file => !file.isUnchanged)) {
      const isDone = under.every(file => !file.pending);
      // With the reviewed files listed, a folder with nothing pending is faded as its files are.
      fold.classList.toggle('reviewed', isDone && state.view === 'all');
      const isBegun = under.some(file => file.accepted || !file.pending && !file.isUnchanged);
      head.appendChild(span(`mark${isDone ? ' done' : ''}`, isDone ? '✓' : isBegun ? '◐' : '')).title =
        isDone ? 'Nothing pending in it' : isBegun ? 'Accepted in part' : '';
      head.append(span('spring', ''));
      // The whole-file actions on every file in it with something to take them: Accept on those with something
      // pending, and with the reviewed files listed, Unaccept on those with something accepted. Shown on hover.
      const actedBy = { accept: under.filter(file => file.pending), unaccept: state.view === 'all' ? under.filter(file => file.accepted) : [] };
      const labels = { accept: 'Accept', unaccept: 'Unaccept' };
      const tools = head.appendChild(span('folderActions', ''));
      if (!thread && !writing) {
        iconed(button(tools, pageWords().verb, event => {
          event.preventDefault();
          event.stopPropagation();
          openFolderBox(folder.path);
        }, 'quiet'), 'comment').title = pageWords().title('folder');
      }
      for (const [action] of state.isReadOnly ? [] : [...views.pending.fileActions, ...acceptedFileActions]) {
        const acted = actedBy[action];
        if (acted.length) {
          const made = button(tools, labels[action], event => {
            // The fold is not the button's.
            event.preventDefault();
            event.stopPropagation();
            return actFolder(action, folder, acted);
          }, 'quiet');
          const count = `${acted.length} file${acted.length === 1 ? '' : 's'}`;
          made.title = { accept: `Accept the ${count} in it`, unaccept: `Unaccept the ${count} in it` }[action];
        }
      }
      if (isGone) {
        head.appendChild(span('state', 'gone')).title = 'The folder is gone, with the files deleted from it';
      }
      const texts = under.map(changeIn).filter(count => count && !count.isBinary);
      const total = side => texts.reduce((sum, count) => sum + count[side], 0);
      head.append(...counts(texts.length ? { added: total('added'), removed: total('removed') } : null));
    }
    if (isChanged && (thread || writing)) {
      const box = fold.appendChild(pageThread(thread, writing, {
        placeholder: pageWords().placeholder('folder'),
        // A PR's goes into the review's text, a folder having no line.
        inText: forge()?.needsLines ? 'place' : null,
        send: (text, asked) => commentFolder(folder.path, text, thread?.id, asked),
        unsent: { id: `folder:${folder.path}`, kind: 'folder', path: folder.path, where: `Folder: ${folderShown(folder.path)}` },
        cancel: () => {
          state.folderReply = null;
          drawList();
        },
        reply: () => openFolderBox(folder.path),
      }));
      box.style.setProperty('--depth', depth + 1);
    }
    fold.append(...rowsOf(folder, depth + 1, canWiden));
    return fold;
  };
  // A file's row in the flat list: its folder after its name, from the tree's top or the work's folder.
  const flatRow = file => {
    const made = fileRow(file, 0);
    const folder = shortened(file, state.top || workRoot()).slice(0, -nameOf(file.path).length).replace(/\/$/, '');
    made.querySelector('.name').after(span('dir', folder));
    return made;
  };
  // A folder's rows: its folders', then its files', then how many it leaves out.
  const rowsOf = (folder, depth, canWiden = false) => {
    const rows = [...folder.folders.map(child => folderRow(child, depth, canWiden)), ...folder.files.map(file => fileRow(file, depth))];
    if (folder.hidden) {
      const more = document.createElement('button');
      more.className = 'more';
      more.textContent = `${folder.hidden} more`;
      more.title = `Show every file of ${folder.path}`;
      more.style.setProperty('--depth', depth);
      actOnClick(more, () => widen(folder.path, true));
      rows.push(more);
    }
    if (folder.more) {
      const more = span('none more', `${folder.more} more file${folder.more === 1 ? '' : 's'} not listed`);
      more.style.setProperty('--depth', depth);
      rows.push(more);
    }
    return rows;
  };
  const files = shownInList();
  const others = files.filter(file => file.isOther);
  const generated = files.filter(file => !file.isOther && file.isGenerated);
  const work = files.filter(file => !file.isOther && !file.isGenerated);
  const list = byId('list');
  // A folder shows all it holds once widened by hand, or, with the unchanged files shown, if it holds
  // a changed file, unless narrowed by hand.
  const holdsChanged = new Set(work.map(file => file.path.slice(0, file.path.lastIndexOf('/') + 1)));
  const isWide = path => !state.narrowedFolders.has(path) && (state.widenedFolders.has(path) || state.areUnchangedShown && holdsChanged.has(path));
  // With no changed file in the view, the list says so alone, not the rest of the repository.
  // Flat: the changed files one under another, in the tree's order, the full tree's unchanged ones left out.
  list.replaceChildren(...!work.length ? [] : state.isFlat ? work.map(flatRow)
    : rowsOf(isFull ? treeOf(work, state.top, state.folders, isWide) : treeOf(work, workRoot()), 0, isFull));
  if (!listed().length) {
    list.append(span('none', views[state.view].none));
  }
  if (generated.length) {
    const fold = list.appendChild(document.createElement('details'));
    fold.className = 'others generated';
    fold.open = state.areGeneratedOpen || generated.some(file => file.path === marked);
    fold.addEventListener('toggle', () => (state.areGeneratedOpen = fold.open));
    const head = fold.appendChild(document.createElement('summary'));
    head.append(span('name', `${generated.length} generated`));
    head.title = "Files the project generates: marked linguist-generated in its .gitattributes, lockfiles, or saying @generated or DO NOT EDIT in their first lines. Not counted, and the keys step past them";
    head.append(span('spring', ''));
    const pending = generated.filter(file => file.pending);
    if (pending.length && !state.isReadOnly) {
      button(head, 'Accept generated', event => {
        event.preventDefault();
        event.stopPropagation();
        return actGenerated(pending);
      }, 'quiet').title = `Accept the ${pending.length} generated file${pending.length === 1 ? '' : 's'} with something pending, as one History line`;
    }
    fold.append(...rowsOf(treeOf(generated, isFull ? state.top : workRoot()), 0));
  }
  if (others.length) {
    const fold = list.appendChild(document.createElement('details'));
    fold.className = 'others';
    fold.open = state.areOthersOpen || others.some(file => file.path === marked);
    fold.addEventListener('toggle', () => (state.areOthersOpen = fold.open));
    fold.appendChild(document.createElement('summary')).textContent = `${others.length} other: ${state.agent}'s own and temporary`;
    // Their folders from the top, as they are far from the work's.
    const fromTop = treeOf(others, '/');
    fold.append(...rowsOf({ ...fromTop, folders: fromTop.folders.map(folder => ({ ...folder, name: `/${folder.name}` })) }, 0));
  }
  // A file stepped to comes into sight; a redraw for anything else leaves the list where it was scrolled.
  if (marked !== drawn.chosen) {
    drawn.chosen = marked;
    list.querySelector('.file.chosen')?.scrollIntoView({ block: 'nearest' });
  }
}

async function drawJournal() {
  const entries = await asked('/journal');
  const rows = entries.map(entry => {
    const row = document.createElement('li');
    if (entry.action === 'rebase') {
      const what = row.appendChild(span('what', `${entry.isAhead ? 'Committed' : 'Rebased'}: compares with ${entry.to.slice(0, 10)}, not ${entry.from.slice(0, 10)}`));
      what.append(span('when', new Date(entry.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })));
      return row;
    }
    row.className = entry.isUndone ? 'undone' : '';
    const files = `${entry.files} file${entry.files === 1 ? '' : 's'}`;
    const done = entry.item ? placeName(entry) : entry.generated ? `${entry.files} generated file${entry.files === 1 ? '' : 's'}` : entry.folder ? `${files} in` : whatOf(entry.change);
    // A commit's: what it took of the session's changes, the round it closed; or HEAD moved back (a reset),
    // the files with it.
    const committed = entry.isMoved ? `HEAD moved to ${entry.commit}` : `Committed in ${entry.commit}${entry.isGone ? ', a commit gone since' : ''}`;
    const what = row.appendChild(span('what', entry.commit ? committed : entry.all ? 'Accepted all' : `${doneWords[entry.action]} ${done}`));
    const where = entry.item || entry.commit || entry.all ? files : entry.generated ? '' : entry.movedFrom ? `${nameOf(entry.movedFrom)} → ${nameOf(entry.path)}` : placeName(entry);
    what.append(span('where', where), span('when', new Date(entry.time).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })));
    // The round a commit closed has a page of its own.
    if (entry.round && !entry.isUndone) {
      button(row, 'Open', () => openRound(entry.round), 'quiet').title = `Open the round this commit closed: what it took of the session's changes, to read`;
    }
    // A closed round's History is to read: what is committed is git's to undo.
    if (state.isReadOnly) {
      return row;
    }
    const flipButton = button(row, entry.isUndone ? 'Redo' : 'Undo', () => flip(entry.id));
    flipButton.disabled = !entry.canFlip;
    flipButton.title = entry.canFlip ? entry.round ? 'Opens the round again: its files come back into the review' : '' : 'The file changed since';
    return row;
  });
  if (!rows.length) {
    rows.push(Object.assign(document.createElement('li'), { className: 'none', textContent: 'Nothing accepted yet.' }));
  }
  byId('journal').replaceChildren(...rows);
}

// Commit: a drawer (drawers.js), beside the review: what of the session's changes is accepted, by
// git work tree, the files to commit, ticked, those left out, by why, and the message. The session's agent
// drafts it with the overview, as a turn that edited ends, so it is there at once; where it is not of the files
// to commit as they read, it shows all the same while the drawer asks for one (review.py --ask-commit), from
// the patch, which the Claude Code mod drafts by a fork of the session, and says so while the server says
// the ask waits (three minutes at most, or till the mod says it brought none); Redraft asks anew. With no
// mod to draft it, nothing is promised. A git review's message is drafted so by the session that ran it, whose mod looks for its asks too.
// Commit and push, the main button, commits the ticked files alone, with the message as it reads, and pushes
// the branch; Commit only leaves the push out. The user's click is the commit's go-ahead: nothing commits
// without it.
// texts: what was typed in each work tree's box, which a draft never replaces; parts: each box and the line
// over it that says who drafts it, by work tree; waits: the round of waiting for drafts, one at a time;
// isRedrafted: Redraft asked since the drawer opened.
// editing: the work trees whose message shows in its box, by Edit, not as text.
const commitState = { plan: null, texts: {}, editing: new Set(), unticked: new Set(), results: {}, parts: {}, waits: 0, isRedrafted: false };
// Why a file is left out of the commit, by review.py's word for it: what that means and what to do, said
// of one file or of several.
const leftOutMeanings = {
  'still to review': isMany => `Not all reviewed: accept what is pending in ${isMany ? 'them' : 'it'}, and ${isMany ? 'they go' : 'it goes'} in.`,
  'edited elsewhere': isMany => `Changed outside this session too (by another session, by you, or by a tool), so ${isMany ? 'they hold' : 'it holds'} changes that are not this session's. Tick ${isMany ? 'one' : 'it'} to commit it whole, those changes with it.`,
};
// The files left out as edited elsewhere that the user ticked, to commit whole: kept while the page is
// open, so a stray click outside the popover, which closes it, loses no tick, nor the message typed.
const tickedElsewhere = new Set();

// The drawer opens: the plan asked anew, its drafts awaited out of the page's queue, which they would hold
// for minutes.
function openCommit() {
  commitState.results = {};
  commitState.editing.clear();
  commitState.isRedrafted = false;
  askCommit(false);
}

function closeCommit() {
  commitState.waits++;
}

// The plan, with a message asked for where none is drafted of the files to commit, or anew (isRedrafted);
// then the drafts as they come.
async function askCommit(isRedrafted) {
  try {
    commitState.plan = await asked('/commit-ask', isRedrafted ? { redraft: true } : {});
  } catch (error) {
    byId('commitBody').replaceChildren(Object.assign(document.createElement('p'), { className: 'none', textContent: error.message }));
    return;
  }
  renderCommit();
  const round = ++commitState.waits;
  while (!byId('commit').hidden && round === commitState.waits && commitState.plan.isDrafting) {
    await new Promise(resolve => setTimeout(resolve, 1500));
    if (byId('commit').hidden || round !== commitState.waits) {
      return;
    }
    try {
      commitState.plan = await asked('/commit');
    } catch {
      return;
    }
    fillDrafts();
  }
  if (round === commitState.waits) {
    fillDrafts();
  }
}

// Redraft: a new draft takes the message's place, whatever was typed there, and shows as text.
function redraft(tree) {
  delete commitState.texts[tree.top];
  commitState.editing.delete(tree.top);
  commitState.isRedrafted = true;
  return askCommit(true);
}

function renderCommit() {
  const { plan } = commitState;
  const parts = [];
  commitState.parts = {};
  // A work tree a commit took all of is no longer in the plan: it stays, with what the commit did, till the
  // drawer opens again.
  const committed = Object.values(commitState.results).filter(result => result.tree && !plan.trees.some(tree => tree.top === result.tree.top))
    .map(result => ({ ...result.tree, files: [], left: [] }));
  const trees = [...plan.trees, ...committed];
  if (!trees.length) {
    parts.push(Object.assign(document.createElement('p'), { className: 'none', textContent: state.isGit ? 'Nothing to commit: what you accepted is committed.'
      : "Nothing to commit: the session's accepted changes are committed, or in no git work tree." }));
  }
  for (const tree of trees) {
    const section = document.createElement('section');
    section.className = 'commitTree';
    // The work tree's name, its branch and where a push goes.
    const head = section.appendChild(document.createElement('div'));
    head.className = 'head';
    head.title = tree.top;
    head.append(span('repo', nameOf(tree.top)), span('dim', tree.upstream ? `${tree.branch} → ${tree.upstream}` : tree.branch));
    const shown = path => path.startsWith(`${tree.top}/`) ? path.slice(tree.top.length + 1) : path;
    // A file's row: its name, its folder, what became of it, its lines added and removed.
    const fileRow = (row, file) => {
      const folder = shown(file.path).slice(0, -nameOf(file.path).length).replace(/\/$/, '');
      row.append(span(`name${file.isGone ? ' gone' : file.isNew ? ' new' : ''}`, nameOf(file.path)), span('dir', folder));
      if (file.movedFrom) {
        row.append(span('dir', `← ${shown(file.movedFrom)}`));
      }
      row.append(span('spring', ''));
      if (file.isNew || file.isGone) {
        row.append(span('state', file.isGone ? 'deleted' : 'new'));
      }
      row.append(...counts(file.all));
      row.title = file.movedFrom ? `${file.path}\nMoved from ${file.movedFrom}` : file.path;
      return row;
    };
    if (tree.files.length) {
      const group = section.appendChild(document.createElement('div'));
      group.className = 'commitGroup';
      const label = group.appendChild(span('groupLabel', ''));
      const countTicked = () => {
        const ticked = tree.files.filter(file => !commitState.unticked.has(file.path)).length;
        label.textContent = `To commit · ${ticked === tree.files.length ? ticked : `${ticked} of ${tree.files.length}`}`;
      };
      countTicked();
      for (const file of tree.files) {
        const row = group.appendChild(document.createElement('label'));
        row.className = 'commitFile';
        const box = row.appendChild(Object.assign(document.createElement('input'), { type: 'checkbox', checked: !commitState.unticked.has(file.path) }));
        box.addEventListener('change', () => {
          if (box.checked) {
            commitState.unticked.delete(file.path);
          } else {
            commitState.unticked.add(file.path);
          }
          countTicked();
        });
        fileRow(row, file);
      }
    } else {
      section.append(Object.assign(document.createElement('p'), { className: 'none', textContent: 'Nothing accepted here differs from the last commit.' }));
    }
    // Those left out, by why, each why said once over its files: one still to review opens in the review at
    // a click; one edited elsewhere has a box, unticked, to commit it all the same.
    if (tree.left.length) {
      const group = section.appendChild(document.createElement('div'));
      group.className = 'commitGroup commitLeft';
      group.append(span('groupLabel', `Left out · ${tree.left.length}`));
      for (const why of [...new Set(tree.left.map(left => left.why))]) {
        const files = tree.left.filter(left => left.why === why);
        const reason = group.appendChild(document.createElement('div'));
        reason.className = 'leftReason';
        reason.append(span(`state${why === 'edited elsewhere' ? ' again' : ''}`, why), ' ', leftOutMeanings[why]?.(files.length > 1) ?? '');
        for (const left of files) {
          if (why === 'edited elsewhere') {
            const row = group.appendChild(document.createElement('label'));
            row.className = 'commitFile';
            const box = row.appendChild(Object.assign(document.createElement('input'), { type: 'checkbox', checked: tickedElsewhere.has(left.path) }));
            box.addEventListener('change', () => {
              if (box.checked) {
                tickedElsewhere.add(left.path);
              } else {
                tickedElsewhere.delete(left.path);
              }
            });
            fileRow(row, left);
            continue;
          }
          const row = fileRow(group.appendChild(document.createElement('button')), left);
          row.className = 'commitFile out';
          row.title = `${row.title}\nOpen it in the review`;
          actOnClick(row, () => {
            const file = state.files.find(candidate => candidate.path === left.path);
            return file && choose(file.path, () => show(file.key));
          });
        }
      }
    }
    if (tree.files.length || tree.left.some(left => left.why === 'edited elsewhere')) {
      // The message as text, or in its box (the box holds it either way, for Commit).
      const status = section.appendChild(document.createElement('div'));
      const text = section.appendChild(document.createElement('div'));
      text.className = 'commitMessage';
      const input = section.appendChild(document.createElement('textarea'));
      input.dataset.top = tree.top;
      input.value = commitState.texts[tree.top] ?? tree.draft ?? '';
      input.addEventListener('input', () => {
        commitState.texts[tree.top] = input.value;
        drawDraftStatus(tree.top);
      });
      commitState.parts[tree.top] = { input, text, status, files: tree.files.map(file => file.path).join('\n') };
      drawDraftStatus(tree.top);
      const foot = section.appendChild(document.createElement('div'));
      foot.className = 'commitFoot';
      const busy = commitState.results[tree.top]?.isBusy;
      const only = button(foot, 'Commit only', () => commitTree(tree, input, false), 'quiet');
      only.disabled = busy;
      only.title = 'Commit the ticked files, and push nothing';
      const pushed = button(foot, 'Commit and push', () => commitTree(tree, input, true), 'main');
      pushed.disabled = busy;
      pushed.title = `Commit the ticked files, then push ${tree.branch}${tree.upstream ? ` to ${tree.upstream}` : ' (it has no upstream branch: git push says where it would go)'}`;
    }
    const result = commitState.results[tree.top];
    if (result) {
      section.append(Object.assign(document.createElement('div'), { className: `commitResult${result.isDone ? ' ok' : ''}`, textContent: result.text }));
    }
    parts.push(section);
  }
  byId('commitBody').replaceChildren(...parts);
}

// The drafts that came: each into its box where nothing was typed, the box kept as it is (no redraw under
// the caret); the whole drawn anew if the files to commit changed.
function fillDrafts() {
  for (const tree of commitState.plan.trees.filter(tree => tree.files.length)) {
    const part = commitState.parts[tree.top];
    if (!part || part.files !== tree.files.map(file => file.path).join('\n')) {
      renderCommit();
      return;
    }
    if (commitState.texts[tree.top] === undefined && tree.draft && part.input.value !== tree.draft) {
      part.input.value = tree.draft;
    }
    drawDraftStatus(tree.top);
  }
}

// The line over a work tree's message: who drafts it and whether it is drafting, or drafted, with Redraft;
// with a draft and other words typed, Use draft; none came, and why. Nothing where nobody drafts it and
// there is no draft. And the message under it: as text, with Edit, which puts it in its box; in the box
// once typed in, or with nothing to show and no draft coming.
function drawDraftStatus(top) {
  const { plan } = commitState;
  const tree = plan.trees.find(tree => tree.top === top);
  const part = commitState.parts[top];
  if (!tree || !part) {
    return;
  }
  const { status, input, text } = part;
  const isWaiting = plan.isDrafting;
  const isEditing = commitState.editing.has(top) || commitState.texts[top] !== undefined || !isWaiting && !input.value.trim();
  input.hidden = !isEditing;
  text.hidden = isEditing || !input.value.trim();
  text.textContent = input.value;
  status.className = `draftStatus${isWaiting ? ' busy' : ''}`;
  // While it drafts, the empty box shows nothing that would pass for a message.
  input.placeholder = isWaiting ? '' : 'Write the commit message';
  const typed = commitState.texts[top] !== undefined && input.value.trim();
  const said = isWaiting ? (typed ? `${state.agent} is drafting a message; what you typed stays` :
    input.value.trim() ? `${state.agent} is redrafting the message…` : `${state.agent} is drafting the message…`) :
    // A Redraft that brought none leaves the draft there was, and says so.
    tree.draft ? (plan.failedDraft && (commitState.isRedrafted || tree.isDraftOld) ? `No new draft came from ${state.agent} (${plan.failedDraft})` :
      tree.isDraftOld ? `Drafted by ${state.agent} before the last changes` : `Drafted by ${state.agent}`) :
    plan.failedDraft ? `No draft came from ${state.agent} (${plan.failedDraft}): write the message` :
    plan.drafter ? 'No draft yet' : '';
  status.replaceChildren(said, span('spring', ''));
  if (!isWaiting && tree.draft && input.value !== tree.draft) {
    button(status, 'Use draft', () => {
      input.value = tree.draft;
      delete commitState.texts[top];
      commitState.editing.delete(top);
      drawDraftStatus(top);
    }, 'quiet').title = `Take ${state.agent}'s draft in the place of what is there`;
  }
  // Redraft and Edit: tiny, their icons alone, their words in their tooltips and for screen readers.
  if (!isWaiting && plan.drafter) {
    const word = tree.draft || plan.failedDraft ? 'Redraft' : 'Draft';
    iconed(button(status, word, () => redraft(tree), 'quiet iconOnly'), 'redraft').title =
      `${word}: ask ${state.agent} for a new draft of the message`;
  }
  if (!isEditing) {
    iconed(button(status, 'Edit', () => {
      // The box takes the room the text took, so the message stays put.
      const height = text.hidden ? 0 : text.offsetHeight;
      commitState.editing.add(top);
      drawDraftStatus(top);
      if (height) {
        input.style.height = `${height}px`;
      }
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }, 'quiet iconOnly'), 'edit').title = 'Edit: change the message in its box';
  }
  status.hidden = !said && !status.querySelector('button');
}

async function commitTree(tree, input, isPushed) {
  const paths = [...tree.files.filter(file => !commitState.unticked.has(file.path)), ...tree.left.filter(left => tickedElsewhere.has(left.path))]
    .map(file => file.path);
  const message = input.value.trim();
  if (!paths.length || !message) {
    toast(paths.length ? 'Write the commit message first.' : 'Tick a file to commit.');
    return;
  }
  // Kept through the redraws: in its box where it was typed, as text where it is the draft.
  if (input.value !== tree.draft) {
    commitState.texts[tree.top] = input.value;
  }
  commitState.results[tree.top] = { text: isPushed ? 'Committing and pushing…' : 'Committing…', isBusy: true };
  renderCommit();
  try {
    const done = await asked('/commit', { top: tree.top, paths, message, push: isPushed });
    const pushed = !isPushed ? '' : done.pushed ? '; pushed' : `; not pushed: ${done.push}`;
    commitState.results[tree.top] = { text: `Committed ${done.commit}: ${done.subject}${pushed}`, isDone: true, tree };
    delete commitState.texts[tree.top];
    commitState.editing.delete(tree.top);
    commitState.plan = await asked('/commit');
    await refreshAll();
  } catch (error) {
    commitState.results[tree.top] = { text: error.message };
  }
  renderCommit();
}

// What an ask for the overview waits on, as the drawer says it.
const askedWords = agent => ({
  draft: `Asked: ${agent} writes it with your next message in the chat.`,
  sent: `Asked: ${agent} takes it next.`,
  taken: `${agent} is writing it.`,
});
const blockStates = { pending: 'pending', accepted: 'accepted', unchanged: 'unchanged', stale: 'changed since' };

// Where a block or a change left out is, by its file's name and lines.
function blockPlace(block) {
  const lines = block.start == null ? '' : block.start === block.end ? `:${block.start}` : `:${block.start}–${block.end}`;
  return `${nameOf(block.path)}${lines}${block.side === 'orig' ? ' (before)' : ''}`;
}

// The overview's blocks in its order, each item's in turn.
const outlineBlocks = () => (state.outline?.items || []).flatMap(item => item.blocks);

// Reads the overview and draws the drawer: each item with what is left of it pending and its own
// Accept, its blocks each a way to its lines, then the changes no block covers.
async function drawOverview() {
  state.outlineRead = state.outlineStamp;
  try {
    state.outline = await asked('/outline');
  } catch (error) {
    byId('outline').replaceChildren(Object.assign(document.createElement('p'), { className: 'none', textContent: error.message }));
    return;
  }
  renderOverview();
}

// Draws the drawer from the overview as last read.
function renderOverview() {
  const { items, uncovered, asked: askedState, review } = state.outline;
  // A PR's review: the head's button asks for the review's text, and it has no ↑ and ↓, its comments being
  // stepped through by the ‹ and › beside their count; the changes by purpose, under them, have a Describe
  // of their own (purposeFold()).
  byId('describeButton').textContent = review ? (review.body ? 'Write again' : 'Write') : items.length ? 'Describe again' : 'Describe';
  byId('describeButton').disabled = Boolean(review ? review.asked : askedState);
  byId('previousBlock').hidden = Boolean(review);
  byId('nextBlock').hidden = Boolean(review);
  const parts = [];
  if (askedState) {
    parts.push(Object.assign(document.createElement('p'), { className: 'asked', textContent: askedWords(state.agent)[askedState] }));
  }
  // One written before the session's latest edits is not shown: it would pass for one of them.
  if (!items.length && !askedState) {
    const time = new Date(state.outline.time);
    const day = time.toDateString() === new Date().toDateString() ? {} : { month: 'short', day: 'numeric' };
    const written = state.outline.isOld && time.toLocaleString([], { ...day, hour: '2-digit', minute: '2-digit' });
    parts.push(Object.assign(document.createElement('p'), {
      className: 'none',
      textContent: written
        ? state.outline.isAskedAtTurnEnd
          ? `The overview written at ${written} came before the session's latest edits. The end of its turn asks ${state.agent} for one anew; Describe asks now.`
          : `The overview written at ${written} came before the latest changes to the files. Describe asks ${state.agent} for one anew.`
        : `No overview yet. Describe asks ${state.agent} for one: the changes by purpose, each part a way to its code.`,
    }));
  }
  let at = 0;
  items.forEach((item, index) => {
    const section = document.createElement('section');
    section.className = 'item';
    const head = section.appendChild(document.createElement('div'));
    head.className = 'itemHead';
    head.append(span('title', item.title));
    const stale = item.blocks.filter(block => block.state === 'stale').length;
    head.append(span(`progress${item.pending ? '' : ' done'}`, item.pending ? `${item.pending} pending` : stale ? `${stale} changed since` : 'reviewed'));
    if (item.pending) {
      button(head, 'Accept', () => acceptItem(index, item), 'quiet').title = 'Accept what is pending in these blocks, as one History line';
    }
    if (!state.threads.some(thread => thread.item === item.title) && state.itemReply?.title !== item.title) {
      button(head, pageWords().verb, () => openItemBox(item), 'quiet').title = pageWords().title('item');
    }
    if (item.text) {
      section.append(Object.assign(document.createElement('p'), { textContent: item.text }));
    }
    const list = section.appendChild(document.createElement('ol'));
    for (const block of item.blocks) {
      const place = at++;
      const row = list.appendChild(document.createElement('li'));
      row.className = `${block.state}${place === state.block ? ' current' : ''}`;
      const where = button(row, blockPlace(block), () => openBlock(place), 'where');
      where.title = `${block.path}\n${blockStates[block.state]}`;
      if (block.note) {
        row.append(span('note', block.note));
      }
    }
    section.append(...itemThread(item, index));
    parts.push(section);
  });
  if (items.length && uncovered.length) {
    const section = document.createElement('section');
    section.className = 'item uncovered';
    section.append(span('title', `Not in the overview: ${uncovered.length} change${uncovered.length === 1 ? '' : 's'}`));
    const list = section.appendChild(document.createElement('ol'));
    for (const change of uncovered) {
      const row = list.appendChild(document.createElement('li'));
      button(row, change.isRemoval ? `${nameOf(change.path)}: lines taken away after ${change.start - 1}` : blockPlace(change),
        () => openOutlined({ ...change, side: 'disk' }), 'where').title = change.path;
    }
    parts.push(section);
  }
  byId('outline').replaceChildren(...(review ? [...reviewParts(review), purposeFold(parts, items.length, askedState)] : parts));
}

// A PR review's own part of the drawer, over the changes by purpose: the review's text, which GitHub shows
// over the review's comments, as Claude wrote it when Write asked or as the user edited it here; and what
// goes to GitHub with it and how (reviewFoot()). The comments themselves are listed in their own drawer,
// Comments (renderComments()).
function reviewParts(review) {
  const text = document.createElement('section');
  text.className = 'item reviewText';
  const head = text.appendChild(document.createElement('div'));
  head.className = 'itemHead';
  head.append(span('title', 'Review text'));
  const editing = state.textEdit;
  if (!editing) {
    if (review.body) {
      button(head, `Copy & open on ${forge().name} ↗`, () => copyReviewText(review.body), 'quiet').title = `Copy the review's text as written and open the ${forge().change} on ${forge().name}, to paste it there`;
    }
    button(head, 'Edit', () => editReviewText(review.body), 'quiet').title = review.body ? 'Edit the review\'s text' : 'Write the review\'s text yourself';
  }
  if (review.asked) {
    text.append(Object.assign(document.createElement('p'), { className: 'asked', textContent: askedWords(state.agent)[review.asked] }));
  }
  if (editing) {
    const input = text.appendChild(document.createElement('textarea'));
    input.placeholder = `The text of your review, which ${forge().name} shows over its comments: Markdown`;
    input.value = editing.text;
    input.addEventListener('input', () => (editing.text = input.value));
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && !event.isComposing) {
        event.preventDefault();
        saveReviewText();
      } else if (event.key === 'Escape') {
        cancelReviewText();
      }
    });
    const foot = text.appendChild(document.createElement('div'));
    foot.className = 'foot';
    foot.append(span('spring', ''));
    button(foot, 'Cancel', cancelReviewText, 'quiet');
    button(foot, 'Save', saveReviewText, 'main').title = 'Keep the text as it reads here (Cmd+Enter)';
    // Focused as it opens, and again when drawn anew while it has the keys.
    if (editing.isOpening || document.activeElement === editing.input) {
      editing.isOpening = false;
      requestAnimationFrame(() => input.focus());
    }
    editing.input = input;
  } else if (review.body) {
    text.append(marked(review.body));
    const time = new Date(review.time);
    const day = time.toDateString() === new Date().toDateString() ? {} : { month: 'short', day: 'numeric' };
    const written = `${review.by === 'user' ? 'You edited it' : `${state.agent} wrote it`} at ${time.toLocaleString([], { ...day, hour: '2-digit', minute: '2-digit' })}`;
    const since = review.changed ? ` · ${review.changed} comment${review.changed === 1 ? '' : 's'} changed since: Write again asks for one that has them` : '';
    text.append(Object.assign(document.createElement('p'), { className: 'written', textContent: written + since }));
  } else if (!review.asked) {
    const from = review.drafts ? `from your ${review.drafts} comment${review.drafts === 1 ? '' : 's'} and the ${forge().change}'s changes` : `from the ${forge().change}'s changes`;
    text.append(Object.assign(document.createElement('p'), { className: 'none', textContent: `No review text yet. Write asks ${state.agent} for one, ${from}.` }));
  }
  return [text, reviewFoot(review, draftThreads().length)];
}

// What a review is submitted as: GitHub's name for it, the menu's word, and the words that say it.
const reviewEvents = {
  COMMENT: { label: 'Comment', as: 'as a comment', note: 'what you think, with no verdict' },
  APPROVE: { label: 'Approve', as: 'as an approval', note: 'the PR may be merged' },
  REQUEST_CHANGES: { label: 'Request changes', as: 'as a request for changes', note: 'to be addressed before it is merged' },
};

// Under a PR review's text, the steps left till the review is on GitHub, in the words of the comments' chips:
// how many drafts to accept and to post, each count a way to the first of them (goingLink()). Then how they
// leave. With a token: Submit, as a comment, an approval or a request for changes, which pushes them and
// submits the review, on a second click, as a submitted review is not taken back; and Push as pending,
// which leaves it for you to submit there. Without one, each by its own Copy & open, and the review
// submitted there. Last, with a token or without, all of them as one text (copyDrafts()).
let footDrawn = '';
// What that part is drawn from.
const stepsLeft = () => JSON.stringify([state.toPush, state.reviewTextStamp, draftThreads().map(thread => [Boolean(thread.replyTo), turnOf(thread).count]), unacceptedDrafts(true)]);
function reviewFoot(review, count) {
  footDrawn = stepsLeft();
  const foot = document.createElement('section');
  foot.className = 'item reviewFoot';
  const head = foot.appendChild(document.createElement('div'));
  head.className = 'itemHead';
  head.append(span('title', `To ${forge().name}`));
  const say = (...words) => foot.appendChild(Object.assign(document.createElement('p'), { className: 'going' })).append(...words);
  const unaccepted = unacceptedDrafts(true);
  const pending = count - state.toPush - unaccepted;
  if (!count) {
    say(`No draft for ${forge().name} yet: the text goes alone.`);
  }
  if (unaccepted) {
    say(goingLink(unaccepted, 'to accept'), ' first');
  }
  if (state.toPush) {
    say(goingLink(state.toPush, 'to post'), review.canPush ? '' : `, each with its own Copy & open on ${forge().name} ↗`);
  }
  if (pending > 0) {
    say(`${pending} pending on ${forge().name}`);
  }
  if (!review.canPush) {
    say(`Then ${forge().byHand}${review.body ? ', with the text above' : ''}`);
    foot.append(Object.assign(document.createElement('p'), { className: 'none', textContent: forge().pushNeeds }));
  }
  const row = foot.appendChild(document.createElement('div'));
  row.className = 'foot';
  if (state.toPush && !state.isSubmitAsked) {
    // Asked for as the drafts change, so that the copy on its click need not wait.
    draftsText();
    const all = foot.appendChild(document.createElement('div'));
    all.className = 'foot';
    button(all, 'Copy all as one text', copyDrafts, 'quiet').title = `Copy ${state.reviewTextStamp ? 'the review\'s text, then ' : ''}the ${state.toPush} to post, each with its place linked, its quote and its text, as one Markdown text: for one comment on the ${forge().change}, a chat or a mail`;
    if (draftThreads().some(thread => thread.replyTo && turnOf(thread).count === 'to post')) {
      all.append(span('going', 'a reply then misses its thread'));
    }
  }
  if (!review.canPush) {
    row.append(span('spring', ''));
    if (state.pr) {
      button(row, `Open the ${forge().change} ↗`, () => openApart(state.pr.filesUrl || state.pr.url), 'quiet').title = `The ${forge().change}'s files on ${forge().name}, where a review is written and ${forge().submitted}`;
    }
    return foot;
  }
  if (!forge().takesReview) {
    // A forge that takes the drafts each as a draft of its own, sent there by the user: Push alone, of those it
    // has not as they read.
    if (!state.toPush) {
      row.remove();
      return foot;
    }
    row.append(span('spring', ''));
    button(row, `Push ${state.toPush} to ${forge().name}`, push, 'main').title = forge().pushTitle;
    return foot;
  }
  const event = reviewEvents[state.reviewEvent];
  const going_ = count - unaccepted;
  const with_ = [review.body ? 'its text' : '', going_ ? `${going_} comment${going_ === 1 ? '' : 's'}` : ''].filter(Boolean).join(' and ');
  if (state.isSubmitAsked) {
    // One pushed before it was accepted is in the pending review already, and goes with it.
    const pushedUnaccepted = unacceptedDrafts(false) - unaccepted;
    const whose = (pushedUnaccepted ? ` ${pushedUnaccepted} of the comments ${pushedUnaccepted === 1 ? `is ${state.agent}'s draft` : `are ${state.agent}'s drafts`} you have not accepted.` : '')
      + (unaccepted ? ` ${unaccepted} of ${state.agent}'s drafts, not accepted, ${unaccepted === 1 ? 'stays' : 'stay'} here.` : '');
    foot.prepend(Object.assign(document.createElement('p'), {
      textContent: `Submit the review on ${forge().name} ${event.as}${with_ ? `, with ${with_}` : ', with no word'}?${whose} Everyone on the ${forge().change} sees it from then on, and it is not taken back from here.`,
    }));
    row.append(span('spring', ''));
    button(row, 'Cancel', () => askSubmit(false), 'quiet');
    button(row, `Submit ${event.as}`, submitReview, 'main');
    return foot;
  }
  const choosing = button(row, `${event.label} ▾`, () => toggleMenu(choosing, Object.entries(reviewEvents).map(([name, each]) => ({
    label: each.label,
    note: each.note,
    isChosen: name === state.reviewEvent,
    act: () => {
      state.reviewEvent = name;
      renderOverview();
    },
  }))), 'quiet');
  choosing.title = 'What the review is submitted as';
  choosing.setAttribute('aria-haspopup', 'menu');
  button(row, 'Submit…', () => askSubmit(true), 'main').title = `Push the text and the comments to your pending review, and submit it on ${forge().name} ${event.as}: asks once more`;
  row.append(span('spring', ''));
  button(row, 'Push as pending', push, 'quiet').title = forge().pushTitle;
  return foot;
}

// How many drafts are at a step (word, its chip's: 'to accept'), as a way to the first of them, those to do
// listed and stepped through from there on. The drawer goes where it stands over the doc.
function goingLink(count, word) {
  const made = Object.assign(document.createElement('a'), { href: '#', textContent: `${count} ${word}`, title: 'Goes to the first; › (t) to the next to do' });
  made.addEventListener('click', event => {
    event.preventDefault();
    queued(async () => {
      const first = orderedThreads().find(thread => turnOf(thread).count === word);
      if (!first) {
        return showDrawer('comments');
      }
      chooseThreads(false);
      if (byId('overview').classList.contains('floating')) {
        closeDrawer('overview');
      }
      await showThread(first);
    });
  });
  return made;
}

function askSubmit(isAsked) {
  state.isSubmitAsked = isAsked;
  renderOverview();
}

// Submit's second click: the server pushes the drafts and the text, then submits the review. The toast says
// what GitHub made of it, or why nothing was submitted.
function submitReview() {
  return queued(async () => {
    state.isSubmitAsked = false;
    try {
      const { submitted, pushed, left, error, textLeft, reviewUrl, url } = await asked('/forge-submit', { event: state.reviewEvent });
      if (submitted) {
        toast(`Submitted on ${forge().name} ${reviewEvents[state.reviewEvent].as}`, reviewUrl ? 'Open it ↗' : null, () => openApart(reviewUrl));
      } else {
        const said = [error || '', left.length ? `${left.length} comment${left.length === 1 ? '' : 's'} not pushed: ${left[0]}` : '', textLeft || ''];
        toast(`Not submitted: ${said.filter(Boolean).join('; ')}`, pushed ? 'Your pending review ↗' : null, () => openApart(url));
      }
    } catch (error) {
      toast(error.message);
    }
    await refresh();
    await drawOverview();
  });
}

// The review's text as written, to paste on GitHub where the server cannot push it, or to keep; and the PR there.
async function copyReviewText(body) {
  const isCopied = await copyAndOpen(body, state.pr && (state.pr.filesUrl || state.pr.url));
  toast(isCopied ? `Copied the review's text: paste it as the review's on ${forge().name}` : 'Copying failed: the page could not reach the clipboard');
}

// A PR review's drafts for GitHub, in the order the threads are stepped through.
const draftThreads = () => orderedThreads(true).filter(thread => thread.goesTo);

// How many of a PR review's drafts for GitHub the agent made and the user has not accepted (Accept or Edit
// at the draft's foot): of all of them, or of those your pending review has not as they read (isUnpushedOnly),
// which stay here as the others leave by Push, Submit or Copy all, until accepted.
const unacceptedDrafts = isUnpushedOnly => state.threads.filter(thread => thread.goesTo && thread.entries[0].draftedBy
  && (!isUnpushedOnly || thread.entries[0].state === 'draft')).length;

// Marks the comment last stepped to among the Comments drawer's.
function markComment() {
  for (const row of byId('commentList').querySelectorAll('li')) {
    row.classList.toggle('current', row.dataset.thread === state.thread);
  }
  if (!byId('comments').hidden) {
    byId('commentList').querySelector('li.current')?.scrollIntoView({ block: 'nearest' });
  }
}

// The review's text, to edit in the drawer: Save keeps it as the user's, Esc or Cancel leaves it as it was.
function editReviewText(body) {
  state.textEdit = { text: body, isOpening: true };
  renderOverview();
}

function cancelReviewText() {
  state.textEdit = null;
  renderOverview();
}

function saveReviewText() {
  return queued(async () => {
    try {
      state.outline = await asked('/review-text', { body: state.textEdit.text });
      state.textEdit = null;
    } catch (error) {
      toast(error.message);
    }
    renderOverview();
    await refresh();
  });
}

// A PR review's changes by purpose, under its text and comments: the overview's parts as any review's
// drawer has them, folded while there is a text to read, unless the user chose, with the Describe the
// drawer's head has elsewhere.
function purposeFold(parts, count, askedState) {
  const fold = document.createElement('details');
  fold.className = 'purpose';
  fold.open = state.isPurposeOpen ?? !state.outline.review.body;
  const head = fold.appendChild(document.createElement('summary'));
  // The fold's state as the click leaves it; Describe's click is its own.
  head.addEventListener('click', event => {
    if (event.target.closest('button')) {
      event.preventDefault();
    } else {
      state.isPurposeOpen = !fold.open;
    }
  });
  head.append(span('title', `The ${forge().change}'s changes by purpose${count ? ` · ${count}` : ''}`), span('spring', ''));
  const made = button(head, count ? 'Describe again' : 'Describe', () => describe(), 'quiet');
  made.disabled = Boolean(askedState);
  made.title = `Ask ${state.agent} to describe the ${forge().change}'s changes`;
  fold.append(...parts);
  return fold;
}

// What was said under an overview item, as a line's thread shows it, and the box to comment or reply
// in; nothing while neither is.
function itemThread(item, index) {
  const thread = state.threads.find(candidate => candidate.item === item.title);
  // One left unsent (unsent.js) is open again, with what was typed, while no other item's box is.
  const left = !state.itemReply && unsentOf(`item:${item.title}`);
  if (left) {
    state.itemReply = { title: item.title, text: left.text };
  }
  const writing = state.itemReply?.title === item.title ? state.itemReply : null;
  if (!thread && !writing) {
    return [];
  }
  return [pageThread(thread, writing, {
    placeholder: pageWords().placeholder('item'),
    // A PR's goes into the review's text, an item having no line.
    inText: forge()?.needsLines ? 'place' : null,
    send: (text, asked) => commentItem(index, item, text, thread?.id, asked),
    unsent: { id: `item:${item.title}`, kind: 'item', title: item.title, where: `Overview: ${item.title}` },
    cancel: () => {
      state.itemReply = null;
      renderOverview();
      if (!byId('comments').hidden) {
        renderComments();
      }
    },
    reply: () => openItemBox(item),
  })];
}

// A thread that stands apart from the editor, an overview item's, a folder's or one under the rendered doc,
// as a line's thread shows it there (threadBox() in editor.js, which says what on takes), and the box to
// comment or reply in while writing, the box's draft, is there: with the page's own agent and delivery, the
// thread stepped to, and what the page does for a thread. The field being written in keeps the keys while
// the box is drawn anew.
function pageThread(thread, writing, on) {
  // The field may stand in the rendered doc's frame, a document of its own.
  const isFocused = writing && (writing.isOpening || writing.hasKeys || (writing.input && writing.input.ownerDocument.activeElement === writing.input));
  const box = threadBox(thread, writing, {
    agent: state.agent,
    delivery: state.delivery,
    isCurrent: thread?.id === state.thread,
    uncomment,
    editComment,
    acceptDraft,
    unacceptDraft,
    draftThread,
    redraw: drawThreads,
    resolve,
    settle,
    open,
    openable: state.files.map(file => file.key),
    since: sinceOf(thread),
    askDelivery: state.askDelivery,
    askSession: state.askSession,
    canAsk: state.canAsk,
    copy: copyDraft,
    ...on,
  });
  if (isFocused) {
    writing.isOpening = false;
    requestAnimationFrame(() => writing.input.focus());
  }
  return box;
}

// What became of the lines a thread quotes: {was, now, lines, isInPlace, isGone, isAstray}, the quote and the lines
// that stand in its place in the open file now (lines, the first and the last; isInPlace, whether those around them
// say so), where they read otherwise; now is '' where they were deleted and nothing was put there (isGone,
// isThreadGone()), and where nothing tells what they were rewritten as (isAstray, isThreadAstray()): what stands at
// their number then is other text. Null where they read the same, broken into other lines maybe, and where it cannot
// be told (a thread on a whole file, a folder or an overview item, on another file than the open one, on the text
// before, which does not change); and of a draft of a reply, whose lines are its thread's, which says so in the
// same box. Its place is between the lines that stood over and under it when it was
// made (before, after), which hold when its own lines were rewritten; else its lines as placed.
function sinceOf(thread) {
  const text = thread && thread.key === state.key && !thread.isFile ? state.opened?.texts?.[thread.side]?.text : null;
  if (typeof text !== 'string' || typeof thread.quote !== 'string' || !thread.quote.trim() || !(thread.start >= 1)
    || isNestedReply(thread, state.threads)) {
    return null;
  }
  const plain = said => said.replace(/\s+/g, ' ').trim();
  // A thread on removed lines (anchorSide) whose text holds its quote nowhere had their removal accepted: the
  // accepted text no longer has them, as the change said, and what stands in their place now, or a line that
  // reads like their first elsewhere, is no rewrite of them.
  const isQuoteThere = plain(text).includes(plain(thread.quote));
  if (thread.anchorSide && !isQuoteThere) {
    return null;
  }
  let [first, last] = threadLines(thread);
  const [isGone, isAstray] = [isThreadGone(thread), isThreadAstray(thread)];
  if (isGone || isAstray) {
    return isAstray && isQuoteThere ? null : { was: thread.quote, now: '', lines: [first, last], isInPlace: false, isGone, isAstray };
  }
  const lines = text.split('\n');
  // Where nothing told its place, no lines around it do: its own number has lines that read like it.
  const found = isThreadUntold(thread) ? null : between(thread, first, lines.map(line => line.trim()));
  const isInPlace = Boolean(found) && isRewrite(thread, found);
  if (isInPlace) {
    [first, last] = [found.from, found.to];
  }
  const now = lines.slice(first - 1, last).join('\n');
  return plain(now).includes(plain(thread.quote)) ? null : { was: thread.quote, now, lines: [first, last], isInPlace, isGone: false, isAstray: false };
}

// What the page calls a comment, by the review's delivery (commentWords() in editor.js): Comment, a PR
// review's for GitHub, else Revise.
const pageWords = () => commentWords(state.agent, state.delivery, state.canAsk);

// Opens the box under an overview item, to comment on it or reply in its thread.
function openItemBox(item) {
  state.itemReply = { title: item.title, text: unsentOf(`item:${item.title}`)?.text || '', isOpening: true };
  renderOverview();
  if (!byId('comments').hidden) {
    renderComments();
  }
}

// Sends a comment on an overview item, or a reply in its thread, the way a line's comment goes.
function commentItem(index, item, text, thread, asked) {
  return posted('/comment', { item: index, title: item.title, text, thread, ...asked }, { taken: () => (state.itemReply = null), drawn: drawOverview });
}

// A button's icon and its word: the word alone, or, where the room is short, the icon alone, the word
// kept for screen readers.
function iconed(made, name) {
  const label = span('label', made.textContent);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 50 50');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  svg.appendChild(document.createElementNS('http://www.w3.org/2000/svg', 'path')).setAttribute('d', iconPaths[name]);
  made.replaceChildren(svg, label);
  return made;
}

// A button that shows its icon alone, its word out of sight (iconed(): always, as Commit's Redraft and Edit,
// or where the room is short), says what it does in a tip of the page's own, under it, once the pointer
// rests on it: the desktop app's Browser pane shows no tooltip of the browser's. While the tip shows, the
// button's title is kept aside (data-title), so a browser that has tooltips shows one, not two.
const tip = document.body.appendChild(Object.assign(document.createElement('div'), { id: 'tip', hidden: true }));
let tipOwner = null;
let tipTimer = 0;

document.addEventListener('pointerover', event => {
  const owner = event.target.closest?.('button');
  if (owner === tipOwner) {
    return;
  }
  hideTip();
  const label = owner?.querySelector(':scope > .label');
  if (!owner?.title || !label || label.getBoundingClientRect().width > 1) {
    return;
  }
  tipOwner = owner;
  owner.dataset.title = owner.title;
  owner.removeAttribute('title');
  tipTimer = setTimeout(() => showTip(owner), 400);
});
document.addEventListener('pointerout', event => tipOwner && !tipOwner.contains(event.relatedTarget) && hideTip());
document.addEventListener('pointerdown', hideTip, true);

function showTip(owner) {
  if (!owner.isConnected) {
    return hideTip();
  }
  tip.textContent = owner.dataset.title;
  tip.hidden = false;
  const anchor = owner.getBoundingClientRect();
  const left = Math.max(8, Math.min(anchor.left + anchor.width / 2 - tip.offsetWidth / 2, innerWidth - tip.offsetWidth - 8));
  const below = anchor.bottom + 6;
  tip.style.left = `${left}px`;
  tip.style.top = `${below + tip.offsetHeight > innerHeight - 8 ? anchor.top - tip.offsetHeight - 6 : below}px`;
}

function hideTip() {
  clearTimeout(tipTimer);
  tip.hidden = true;
  if (tipOwner?.dataset.title !== undefined) {
    tipOwner.title = tipOwner.dataset.title;
    delete tipOwner.dataset.title;
  }
  tipOwner = null;
}

// Names the review in the header, and in a PR's review makes the name its way to the PR on GitHub: the
// header's title a link to it, with the PR's own title after it and its state where it is not plainly
// open; on the doc page, which has no header, the same link in its bar, after the doc's name. The PR's
// title, state and author are what GitHub last said (the listing's prTitle, prState, prAuthor), there once
// it was asked. A closed round's page is headed by its session's title: the round's button beside it
// names the commit.
let prDrawn = null;
function drawPr(listing) {
  const title = listing.round?.of || listing.title;
  state.pr = listing.prUrl ? { name: listing.pr, url: listing.prUrl, filesUrl: listing.prFilesUrl, title: listing.prTitle,
    state: listing.prState, author: listing.prAuthor, isBehind: Boolean(listing.prBehind), elsewhere: listing.treeElsewhere || '' } : null;
  // Drawn anew only when it reads otherwise: a link made again under the pointer loses its hover.
  const drawing = JSON.stringify([title, state.pr]);
  if (drawing === prDrawn) {
    return;
  }
  prDrawn = drawing;
  const pr = state.pr;
  byId('prLink').hidden = !pr;
  byId('title').classList.toggle('ofPr', Boolean(pr));
  if (!pr) {
    byId('title').textContent = title;
    return;
  }
  const [repo, number] = pr.name.split('#');
  const linked = (...label) => {
    const link = Object.assign(document.createElement('a'), { href: pr.url, target: '_blank', rel: 'noopener', title: prWords() });
    link.append(...label);
    return link;
  };
  // After the link: the PR's state, and "behind" once the PR has commits the review has not, a button
  // that brings the review up to them (catchUpWithPr()). A work tree's CL review whose clone has another
  // branch checked out shows what it read last, and says so: "not checked out", why under the pointer.
  if (pr.elsewhere) {
    toast(pr.elsewhere);
  }
  const stateWord = () => {
    const words = pr.state && pr.state !== 'open' ? [span('state', pr.state)] : [];
    if (pr.elsewhere) {
      words.push(Object.assign(span('state again', 'not checked out'), { title: pr.elsewhere }));
    }
    if (pr.isBehind) {
      const behind = Object.assign(document.createElement('button'), { className: 'state again', textContent: 'behind ↻',
        title: `Behind: the ${forge().change} has commits this review has not. Click to read the ${forge().change} again as ${forge().name} has it now: what you accepted stays` });
      behind.addEventListener('click', catchUpWithPr);
      words.push(behind);
    }
    return words;
  };
  // The link names the PR's repository where it has the room, else the PR by its number alone.
  const link = () => linked(span('repo', repo), span('short', `${forge().change} `), `#${number} ↗`);
  byId('title').replaceChildren(link(), ...stateWord(), ...(pr.title ? [span('prTitle', pr.title)] : []));
  byId('prLink').replaceChildren(link(), ...stateWord());
}

// Brings a PR's review up to the PR as GitHub has it now, its "behind" pressed: the server fetches the PR's
// head and makes the review again of it (catch_up() in ../plugins/revisions.py), what was accepted staying;
// the page then reads the review anew, and offers what changed since the version it was of till then, where
// something did and it does not show that already.
function catchUpWithPr() {
  for (const behind of document.querySelectorAll('button.state.again')) {
    Object.assign(behind, { disabled: true, textContent: 'catching up…' });
  }
  return queued(async () => {
    try {
      const { at, isMoved, left } = await asked('/forge-catch-up', {});
      const isOffered = left && !left.hint && left.id !== state.changeViews.find(view => view.isChosen)?.id;
      toast(isMoved ? `Now at ${at}${left?.hint ? `, ${left.hint}` : ''}. What you accepted stays.` : `The review is of the ${forge().change} as ${forge().name} has it already`,
        isOffered ? 'Show what changed' : undefined, () => openVersion(left.id));
    } catch (error) {
      toast(error.message);
    }
    // Drawn anew whatever came of it: its button waits no longer.
    prDrawn = null;
    await refresh();
  });
}

// What a PR's link says of it under the pointer: its title, its state and who opened it, as far as GitHub
// was asked, that the review is behind it where it is, and where the link goes.
function prWords() {
  const { name, title, state: stateWord, author, isBehind } = state.pr;
  const facts = [stateWord, author && `by ${author}`].filter(Boolean).join(', ');
  const behind = isBehind && `Behind: the ${forge().change} has commits this review has not`;
  return [title, facts, behind, `Open ${name} on ${forge().name}`].filter(Boolean).join('\n');
}

// Where the open file, or the file target names (key: a rendered spec's other file), is among the PR's
// files on GitHub, as the review's head has them (the listing's prFilesUrl, then the file's prAnchor), at
// the lines of a place in it where it names some (target: {side, start, end}, as a comment is on them), the
// head's lines or the base's, addressed as the forge does (lineUrl() in forges.js); lines taken away from a text that is neither's, by the head's line they
// stood at (anchor, with anchorSide the head's). The base's lines that read the same in the head are
// linked by the head's, as GitHub finds an unchanged line by those alone: the lines no hunk of the file's
// diff takes away (the file's prHunks, each [first, count, first, count], the base's lines then the
// head's), moved by what the hunks before them added and took away, as on_head() in
// ../plugins/revisions.py does it. Of the base's lines the diff takes away in part, the first run taken
// away is linked, one hunk's, as GitHub finds a range of them by such lines alone (taken_away() there).
// Where the page shows what changed since an older version, lines of that are the base's by onBase(). The
// file alone with no such lines; none in a review of no PR.
function forgeUrl(target) {
  const file = state.files.find(candidate => candidate.key === (target?.key ?? state.key));
  return state.pr?.filesUrl && file?.prAnchor ? forge().lineUrl(state.pr.filesUrl, file.prAnchor, forgeLines(file, target) || undefined) : null;
}

// Lines of a file's older text, {start, end}, as its text at the change's base has them, which a forge knows
// them by. In the view of what changed since an older version the two differ: the file's baseRuns, [the older
// text's first line, the base's, how many], are the runs alike in both. Null where the base has them not, all
// in one run, as on_base() in ../plugins/revisions.py tells it.
function onBase(file, { start, end }) {
  if (!file?.baseRuns || !start) {
    return { start, end };
  }
  const run = file.baseRuns.find(([older, , count]) => older <= start && end < older + count);
  return run ? { start: start + run[1] - run[0], end: end + run[1] - run[0] } : null;
}

// The lines forgeUrl() names of a place in a file, [L or R, first, last]; none for a place with no lines.
function forgeLines(file, target) {
  let { side, start, end } = { ...target, ...(target?.side === 'orig' ? onBase(file, target) || { side: null } : {}) };
  // GitHub's alone, by the file's hunks: Gerrit goes to any line of the base's text.
  if (side === 'orig' && start && file.prHunks) {
    const hunks = file.prHunks;
    const gone = hunks.find(([first, count]) => count && first <= end && start <= first + count - 1);
    if (gone) {
      [start, end] = [Math.max(start, gone[0]), Math.min(end, gone[0] + gone[1] - 1)];
    } else {
      const moved = hunks.filter(([first, count]) => (count ? first + count - 1 : first) < start)
        .reduce((sum, [, count, , added]) => sum + added - count, 0);
      [side, start, end] = ['disk', start + moved, end + moved];
    }
  }
  const letter = { orig: 'L', disk: 'R' }[side];
  return letter && start ? [letter, start, end]
    : target?.anchorSide === 'disk' && target.anchor ? ['R', target.anchor, target.anchor] : null;
}

// Whether GitHub, given forgeUrl(target), opens the file's diff at its top and not the lines: the first
// of the lines it names is in no hunk of the file's diff as GitHub shows it (the file's prShownHunks, each
// with its context), and it goes to no other line. The link's tooltip says so.
function isOffForgeDiff(target) {
  const file = state.files.find(candidate => candidate.key === (target?.key ?? state.key));
  const [letter, start] = (file?.prShownHunks && forgeLines(file, target)) || [];
  const at = letter === 'L' ? 0 : 2;
  return Boolean(letter) && !file.prShownHunks.some(hunk => hunk[at] <= start && start <= hunk[at] + hunk[at + 1] - 1);
}

// Why a PR's comment on a place in the open file (target: {side, start, end, isFile}) would go into the
// review's text, for want of a line GitHub takes a comment on, as goesWords() says it: 'place', it is on
// the whole file; 'lines', its lines are in no one hunk of the file's diff as GitHub shows it (the file's
// prShownHunks, each [first, count, first, count] with its context, the base's lines then the head's),
// as is_in_hunk() in ../plugins/revisions.py tells a draft's; or, on Gerrit too, they are an older version's
// alone (onBase()). Null for one that goes on its lines, and in a review of no PR.
function inTextWhy(target) {
  const file = state.files.find(candidate => candidate.key === (target?.key ?? state.key));
  if (!forge() || !target) {
    return null;
  }
  if (target.isFile) {
    return forge().needsLines ? 'place' : null;
  }
  const [at, lines] = target.side === 'orig' ? [0, onBase(file, target)] : [2, target];
  const isInHunk = !file?.prShownHunks || !lines?.start || file.prShownHunks.some(hunk => hunk[at] <= lines.start && lines.end <= hunk[at] + hunk[at + 1] - 1);
  return lines && (isInHunk || !forge().needsLines) ? null : 'lines';
}

// Opens an address elsewhere apart from the page, which stays.
function openApart(url) {
  outside.open(url);
}

// The header with its buttons' words while its row has room for them and the title's (titleRoom), with
// their icons while it has not, and short of room still, on two rows split where the tabs start (splitTop,
// page.css), so that the title has a row's room: the room the words take is measured as they go, so they
// come back only when it is there. The split needs no such measure: the icons' room is the same on one
// row or two.
let wordsRoom = 0;
function fitHeader() {
  // The doc page has no header to fit.
  if (state.isDocPage) {
    return;
  }
  const top = byId('top');
  const style = getComputedStyle(top);
  // The title's room: its whole words, though no more than --titleRoom and no less than --titleLeastRoom,
  // so that a short title keeps the buttons' words where a long one would give them up.
  const titleWords = byId('title');
  const wordsRange = document.createRange();
  wordsRange.selectNodeContents(titleWords);
  const titleRoom = Math.max(parseFloat(style.getPropertyValue('--titleLeastRoom')),
    Math.min(parseFloat(style.getPropertyValue('--titleRoom')), Math.ceil(wordsRange.getBoundingClientRect().width)));
  const needed = () => [...top.children]
    .filter(child => child.id !== 'title' && !child.hidden)
    .reduce((sum, child) => sum + (child.id === 'progress' ? child.scrollWidth : child.offsetWidth) + parseFloat(style.columnGap), 0)
    + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight) + titleRoom;
  const isCompact = document.body.classList.contains('compactTop');
  if (!isCompact && needed() > top.clientWidth) {
    const worded = needed();
    document.body.classList.add('compactTop');
    wordsRoom = worded - needed();
  } else if (isCompact && needed() + wordsRoom <= top.clientWidth) {
    document.body.classList.remove('compactTop');
  }
  document.body.classList.toggle('splitTop', document.body.classList.contains('compactTop') && needed() > top.clientWidth);
}

// The doc page's bar: one row where it has the room, else two (twoRows, page.css), the doc and what it is of
// with Review and ⋯ at their end, and under them the buttons. While those take more than their row, they shed
// what is needed least, one after the other (fileBarSheds): Copy, then Find, both into ⋯ (docMenu()). Short of
// room still, they wrap. Measured from none shed at each change of the bar's size or its parts'.
const fileBarSheds = ['shedCopy', 'shedFind'];
function fitFileBar() {
  if (!state.isDocPage) {
    return;
  }
  const bar = byId('fileBar');
  const row = byId('moreButton').offsetHeight * 1.5;
  bar.classList.remove('twoRows', ...fileBarSheds);
  // In one row, the bar's end is beside the doc's name, not under it.
  const name = byId('filePath');
  if (byId('reviewButtons').offsetTop < name.offsetTop + name.offsetHeight && byId('fileButtons').offsetHeight < row) {
    return;
  }
  bar.classList.add('twoRows');
  for (const shed of fileBarSheds) {
    if (byId('fileButtons').offsetHeight < row) {
      return;
    }
    bar.classList.add(shed);
  }
}

// Opens the box under a folder of the list, to comment on it or reply in its thread; a folded folder
// opens.
function openFolderBox(path) {
  state.folderReply = { path, text: unsentOf(`folder:${path}`)?.text || '', isOpening: true };
  state.closedFolders.delete(path);
  drawList();
}

// Sends a comment on a folder, or a reply in its thread, the way a line's comment goes.
function commentFolder(path, text, thread, asked) {
  return posted('/comment', { folder: path, text, thread, ...asked }, { taken: () => (state.folderReply = null), drawn: drawList });
}

// Opens a block of the overview, by its place among all of them: its file at its lines.
function openBlock(place) {
  const block = outlineBlocks()[place];
  if (!block) {
    return;
  }
  state.block = place;
  for (const row of byId('outline').querySelectorAll('li.current')) {
    row.classList.remove('current');
  }
  byId('outline').querySelectorAll('.item:not(.uncovered) li')[place]?.classList.add('current');
  return openOutlined(block);
}

// Steps to the overview's next or previous block, round the ends.
function stepBlock(direction) {
  const count = outlineBlocks().length;
  if (!count) {
    return toast('The overview has no blocks.');
  }
  const place = state.block < 0 ? (direction === 'next' ? 0 : count - 1) : (state.block + (direction === 'next' ? 1 : count - 1)) % count;
  return openBlock(place);
}

// Accepts what is pending of an overview item, as one History line with one Undo.
function acceptItem(index, item) {
  return queued(async () => {
    try {
      const entry = await asked('/apply-item', {
        index,
        time: state.outline.time,
        signatures: Object.fromEntries(state.files.map(file => [file.key, file.signature])),
      });
      toast(`Accepted “${item.title}” in ${entry.files} file${entry.files === 1 ? '' : 's'}`, 'Undo', () => flip(entry.id));
    } catch (error) {
      toast(error.message);
    }
    await refreshAll();
  });
}

// Asks Claude to describe the changes.
function describe(what) {
  return queued(async () => {
    try {
      // With what, for what a PR's review has beside the overview: its text ('text').
      const { asked: askedState } = await asked('/describe', what ? { what } : {});
      toast(askedWords(state.agent)[askedState] || `Asked ${state.agent} for ${what ? 'the review\'s text' : 'an overview'}.`);
    } catch (error) {
      toast(error.message);
    }
    await drawOverview();
  });
}

// A thread's place in words: an overview item's title, a folder, or its file's name and the lines it stands at
// now (listedPlace()).
function threadWhere(thread) {
  const { start, end } = listedPlace(thread);
  const lines = start === end ? start : `${start}–${end}`;
  return thread.item != null ? `Overview: ${thread.item}` : thread.folder != null ? `Folder: ${folderShown(thread.folder)}`
    : thread.isFile ? nameOf(thread.path) : `${nameOf(thread.path)}:${lines}`;
}

// Where a thread of a review with no forge stands by its last word: Claude's answer, whose it is where it is from
// elsewhere, a comment for Claude sent or not.
function threadState(thread) {
  const last = thread.entries.at(-1);
  return last.by === 'claude' ? state.agent : thread.origin ? `${whoSaid(last, state.agent)} on ${thread.origin}`
    : { draft: 'not sent', sent: 'sent', taken: `${state.agent} answers` }[last.state];
}

// What a PR review's comment is, in its row of the Comments drawer, after its chip, which says what is to be done
// with it: whose draft it is and what a reply does to its thread, short, as whom it answers is in the row over it;
// a discussion with the agent; or a thread on the forge by who said the last of it, whether its lines were edited since (outdated), and whether its draft of a reply is the row under it.
function threadWhose(thread) {
  const reply = replyDraftOf(thread);
  const ends = { true: 'resolves', false: 'reopens' }[thread.settles];
  return thread.replyTo ? [draftTitle(thread)[0], ends && `${ends} ${isNestedReply(thread, state.threads) ? 'it' : 'its thread'}`].filter(Boolean).join(' · ')
    : thread.goesTo ? draftTitle(thread).join('')
    : !thread.origin ? `Discussion with ${state.agent}`
      : [`${whoSaid(thread.entries.at(-1), state.agent)} on ${thread.origin}`, thread.isOutdated && 'outdated',
        reply && `${reply.entries[0].draftedBy ? `${reply.entries[0].draftedBy}'s` : 'your'} reply below`].filter(Boolean).join(' · ');
}

// A comment's place as a link into the page (openLinked()): its file and lines, from the review's top.
function commentHref(thread) {
  if (!thread.path || thread.item != null || thread.folder != null) {
    return '#';
  }
  const { start, end } = listedPlace(thread);
  return `${linkedHref(thread.path)}${thread.isFile ? '' : `:${start}${end > start ? `-${end}` : ''}`}`;
}

// A PR review's comments in their own drawer, Comments, the list the strip at the bottom is for another
// review: the user's drafts for GitHub, the agent's, the discussions with the agent and the PR's threads
// on GitHub, in the order they are stepped through (orderedThreads()), the one last stepped to marked. A row
// is compact, two lines at most: its place, a link to its lines on the page, its chip, whose turn it is and the
// next step (threadTurn()), what it is (threadWhose()), and its last word; at the end of the second line the way
// to its lines among the PR's files (GitHub ↗) and on a draft its own Copy and ✕. A draft of a reply is under the
// thread it answers, set in, and has the chip for both, so that there is one for each thing to do.
// Comments being written and not sent (unsent.js), as the page lists them: in the Comments drawer, else in
// the strip at the bottom, the last typed in first, each a way back to its box, with ✕ to let it go.

// The open file's name among them: its key, or the plain file's path.
const openFileOf = () => (state.plain ? `plain:${state.plain}` : state.key);

// Where a box's comment would stand, in the words a thread's place has (threadWhere()).
function unsentWhere(on) {
  const path = on.path || (on.key?.startsWith('plain:') ? on.key.slice(6) : state.files.find(file => file.key === on.key)?.path) || '';
  return threadWhere({ ...on, path });
}

// The thread a reply or a draft's rewording left unsent is in.
function unsentThread(entry) {
  return entry.kind === 'reply' ? state.allThreads.find(thread => thread.id === entry.thread)
    : entry.kind === 'edit' ? state.allThreads.find(thread => [...thread.entries, ...(thread.asked || [])].some(said => said.id === entry.comment)) : null;
}

// What the lists say of one: its place, and what it is.
function unsentRowWords(entry) {
  const thread = unsentThread(entry);
  return {
    where: thread ? threadWhere(thread) : entry.where || '',
    kind: { reply: 'Unsent reply', edit: 'Unsent edit' }[entry.kind] || 'Unsent',
  };
}

// Lets go those whose thread is gone, or whose draft is no longer one to reword; and opens again a draft
// left being reworded, while none is (draftEdit). Not on a listing with no thread, which could be a glitch.
function pruneLeft() {
  if (!state.allThreads?.length) {
    return;
  }
  const ids = new Set(state.allThreads.map(thread => thread.id));
  const rewordable = new Set(state.allThreads.flatMap(thread => [...thread.entries, ...(thread.asked || [])])
    .filter(said => said.by === 'user' && (said.state === 'draft' || said.state === 'pushed')).map(said => said.id));
  pruneUnsent(entry => (entry.kind === 'reply' && !ids.has(entry.thread)) || (entry.kind === 'edit' && !rewordable.has(entry.comment)));
  const left = !draftEdit.id && unsentList(entry => entry.kind === 'edit')[0];
  if (left) {
    Object.assign(draftEdit, { id: left.comment, text: left.text });
  }
}

// Opens one where it was written, its box open with what was typed: the last typed in is the one a view
// opens again, which it is made.
async function openUnsent(entry) {
  raiseUnsent(entry.id);
  const thread = unsentThread(entry);
  if (entry.kind === 'item') {
    await showDrawer('overview');
    return openItemBox({ title: entry.title });
  }
  if (entry.kind === 'folder') {
    unfold(entry.path);
    return openFolderBox(entry.path);
  }
  if (entry.kind === 'edit' && thread) {
    Object.assign(draftEdit, { id: entry.comment, text: entry.text });
  }
  // Under a rendered doc, the box shown opens it (views/rendered.js), the doc open already or not.
  state.renderedReply = null;
  state.renderedDrawn = null;
  state.isRenderedLeftDue = true;
  if (thread) {
    await showThread(thread);
    if (entry.kind === 'reply') {
      diffView.replyIn(thread.id);
    }
    return drawThreads();
  }
  if (entry.kind === 'lines') {
    const line = entry.target?.isFile ? undefined : entry.target?.start;
    return entry.file?.startsWith('plain:') ? openPlain(entry.file.slice(6), line) : show(entry.file, line);
  }
}

// Its rows: as the Comments drawer's rows are (rowText), or as the strip's (isStrip).
function unsentRows(isStrip) {
  return unsentList().map(entry => {
    const { where, kind } = unsentRowWords(entry);
    const row = document.createElement('li');
    row.className = 'unsent';
    const go = () => queued(() => openUnsent(entry));
    const discard = parent => (button(parent, '✕', () => {
      dropUnsent(entry.id);
      closeUnsent(entry);
      drawUnsent();
    }, 'quiet').title = 'Discard what was written');
    const text = entry.text.trim().replace(/\s+/g, ' ');
    if (isStrip) {
      row.append(Object.assign(span('where', where), { title: where }), span('state unsent', kind.toLowerCase()));
      button(row, text, go).className = 'text';
      discard(row);
    } else {
      const flow = row.appendChild(document.createElement('div'));
      flow.className = 'rowText';
      const head = flow.appendChild(span('rowEnds', ''));
      discard(head);
      const going = flow.appendChild(Object.assign(document.createElement('a'), { className: 'where', href: '#', textContent: where }));
      going.addEventListener('click', event => {
        event.preventDefault();
        go();
      });
      flow.append(span('kind unsent', kind), span('state', 'not sent'));
      flow.appendChild(span('note', text)).title = entry.text.trim();
    }
    row.title = `${kind}: written here, not sent; it reaches no one till sent`;
    row.addEventListener('click', event => !event.target.closest('button, a') && go());
    return row;
  });
}

// Closes its box, where it is open on the page, as its ✕ in a list lets it go: what was typed goes with it.
function closeUnsent(entry) {
  diffView.closeUnsent(entry.id);
  if (entry.kind === 'folder' && state.folderReply?.path === entry.path) {
    state.folderReply = null;
    drawList();
  }
  if (entry.kind === 'item' && state.itemReply?.title === entry.title) {
    state.itemReply = null;
    if (!byId('overview').hidden) {
      renderOverview();
    }
  }
  if (entry.kind === 'edit' && draftEdit.id === entry.comment) {
    draftEdit.id = null;
  }
  const rendered = state.renderedReply;
  if (rendered && (rendered.unsentId === entry.id || (rendered.thread && `reply:${rendered.thread}` === entry.id))) {
    state.renderedReply = null;
    state.renderedDrawn = null;
  }
  drawThreads();
}

// The lists drawn anew, as one was typed, sent or let go here or in another tab.
function drawUnsent() {
  diffView.markUnsent();
  drawWaiting();
  if (!byId('comments').hidden) {
    renderComments();
  }
}

let commentsDrawn = '';
const resolvedCount = () => state.allThreads.filter(thread => thread.isResolved).length;
// What the list is drawn from: the comments the count pressed lists, those to do or all.
const listedComments = () => JSON.stringify([steppedThreads(true), state.agent, unsentList(), isSteppingAll(), resolvedCount(), state.showResolved]);
function renderComments() {
  const threads = steppedThreads(true);
  const unsent = unsentRows(false);
  commentsDrawn = listedComments();
  const resolved = isSteppingAll() && resolvedCount() ? [resolvedRow()] : [];
  if (!threads.length && !unsent.length && !resolved.length) {
    const none = document.createElement('li');
    none.className = 'none';
    none.textContent = `No comment on the ${forge().change} yet. A line's Comment makes one.`;
    return byId('commentList').replaceChildren(none);
  }
  byId('commentList').replaceChildren(...unsent, ...threads.map(thread => {
    const row = document.createElement('li');
    row.dataset.thread = thread.id;
    const turn = turnOf(thread);
    const isAnsweredBelow = Boolean(replyDraftOf(thread));
    row.dataset.turn = isAnsweredBelow ? 'done' : turn.level;
    row.className = `${thread.id === state.thread ? 'current' : ''}${isNestedReply(thread, state.threads) ? ' reply' : ''}`;
    const last = thread.entries.at(-1);
    const where = threadWhere(thread);
    // One flow of text, two lines at most (page.css): its place, its chip, what it is and its last word,
    // which fill both lines before it is cut; its links and buttons (rowEnds) at the end of the second line.
    const text = row.appendChild(document.createElement('div'));
    text.className = 'rowText';
    const head = text.appendChild(document.createElement('span'));
    head.className = 'rowEnds';
    const going = text.appendChild(Object.assign(document.createElement('a'), { className: 'where', href: commentHref(thread), textContent: where }));
    going.title = `${thread.path || where}${last.left ? `\nnot pushed: ${last.left}` : ''}`;
    going.addEventListener('click', event => {
      // A click opens it here; one that opens a link apart (Cmd, Shift, the middle button) opens the page there.
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.button) {
        return;
      }
      event.preventDefault();
      queued(() => showThread(thread));
    });
    if (thread.goesTo && last.state === 'draft') {
      copyButton(head, thread, copyDraft, true);
      button(head, '✕', () => uncomment(last.id), 'quiet').title = 'Delete the comment';
    } else if (thread.lineUrl) {
      // Not where Copy & open goes there already: the row's words need the room.
      head.append(Object.assign(document.createElement('a'), { className: 'there', href: thread.lineUrl, target: '_blank', rel: 'noopener',
        textContent: `${forge().name} ↗`, title: thread.replyTo ? `The thread it answers on ${forge().name}` : `${where} among the ${forge().change}'s files on ${forge().name}` }));
    }
    // After its place, its chip, what it is, with how many words were said where more than one, and its last word,
    // its lines run together.
    const said = thread.entries.length > 1 ? ` · ${thread.entries.length} said` : '';
    // A thread an AI reviewer said in, AI after its chip, in the colour it has in the thread (thread.css).
    const aiChips = thread.entries.some(entry => entry.isAi) ? [span('ai', 'AI')] : [];
    text.append(...(isAnsweredBelow ? [] : [turnChip(turn)]), ...aiChips,
      Object.assign(span('state', `${threadWhose(thread)}${said}`), { title: thread.goesTo ? draftTitle(thread).join('') : '' }));
    text.appendChild(span('note', last.text.trim().replace(/\s+/g, ' '))).title = last.text.trim();
    if (!head.childElementCount) {
      head.remove();
    }
    // The whole row goes to the comment, its first line too; its buttons and its links do their own.
    // An overview item's thread, stepped to, stands under its row as under the item in Review: the item's
    // index read with the overview, which the drawer reads as it opens.
    const itemIndex = thread.item != null && thread.id === state.thread ? (state.outline?.items || []).findIndex(item => item.title === thread.item) : -1;
    if (itemIndex >= 0) {
      row.append(...itemThread(state.outline.items[itemIndex], itemIndex));
    }
    row.addEventListener('click', event => !event.target.closest('button, a, .thread') && going.click());
    return row;
  }), ...resolved);
}

// The end of the list of all the comments: how many threads are resolved on the forge, which the page leaves
// out till Show brings them back.
function resolvedRow() {
  const row = Object.assign(document.createElement('li'), { className: 'none', textContent: `${resolvedCount()} resolved on ${forge().name} ` });
  const toggle = button(row, state.showResolved ? 'Hide' : 'Show', () => {
    state.showResolved = !state.showResolved;
    localStorage.setItem(keptResolvedShown, state.showResolved ? 'yes' : '');
    return queued(() => refresh().catch(() => {}));
  }, 'quiet');
  toggle.id = 'resolvedButton';
  toggle.title = `${state.showResolved ? 'Hide' : 'Show'} the threads resolved on ${forge().name}, here and at their lines`;
  return row;
}

// The threads the page shows, of all the review has (state.allThreads): one resolved on its forge, GitHub
// or Gerrit, only while the end of the Comments list shows them (state.showResolved, kept), or while a
// draft of yours answers it, one made after it was resolved there (a draft the forge's thread was answered
// in since left the drafts: Source.is_overtaken()). The count, ‹ › and the drawer's list go by these alone.
function shownThreads() {
  const answered = new Set(state.allThreads.map(thread => thread.replyTo).filter(Boolean));
  return state.allThreads.filter(thread => !thread.isResolved || state.showResolved || answered.has(thread.id)).map(onShownText);
}

// No view shows the accepted text whole any longer (the Accepted tab did): a thread made on it stands on the
// file as it is now, found there by its quote, and one on lines removed from it at the line they stood at.
// What it was made on goes with a reply to it (asMade).
function onShownText(thread) {
  if (thread.anchorSide === 'base') {
    return { ...thread, anchorSide: 'disk', asMade: { side: thread.side, anchorSide: thread.anchorSide } };
  }
  if (thread.side === 'base' && !thread.anchorSide && !thread.isFile && thread.key) {
    return { ...thread, side: 'disk', asMade: { side: thread.side } };
  }
  return thread;
}

// Draws the Comments drawer anew once its comments changed (one made, deleted or pushed, GitHub's read
// again), where it is open; and the Review drawer's To GitHub, what goes with the text, once that changed.
function drawComments() {
  if (!byId('comments').hidden && listedComments() !== commentsDrawn) {
    renderComments();
  }
  const foot = byId('outline').querySelector('.reviewFoot');
  const review = state.outline?.review;
  if (foot && review && !byId('overview').hidden && stepsLeft() !== footDrawn) {
    foot.replaceWith(reviewFoot(review, draftThreads().length));
  }
}

// The strip at the bottom: how many threads there are and how many of them wait for Claude; and,
// opened, the threads of every file in the order they are stepped through (orderedThreads()), each row a
// way to its place, the one last stepped to marked. Not in a PR's review, whose comments are listed in
// their own drawer, Comments (renderComments()).
function drawWaiting() {
  const { comments, delivery, agent } = state;
  const threads = state.isPrReview ? [] : orderedThreads();
  // Those not sent are listed there too, over the threads (unsentRows()); a PR's, in its Comments drawer.
  const unsent = state.isPrReview ? [] : unsentList();
  const drawing = JSON.stringify({ comments, threads, delivery, agent, current: state.thread, unsent });
  if (drawing === drawn.waiting) {
    return;
  }
  drawn.waiting = drawing;
  byId('waiting').hidden = !threads.length && !unsent.length;
  const awaited = threads.filter(thread => thread.entries.at(-1).by === 'user' && !thread.goesTo).length;
  byId('waitingButton').hidden = !threads.length && !unsent.length;
  byId('waitingButton').textContent = [threads.length ? `${threads.length} ${threadWord(threads.length)}` : '', unsent.length ? `${unsent.length} not sent` : '',
    awaited ? `${awaited} waiting for ${agent}` : '',
    comments.length && delivery !== 'now' ? `${agent} takes them ${delivery === 'turn' ? 'when its turn ends' : 'with your next message in the chat'}` : '']
    .filter(Boolean).join(' · ');
  const rows = threads.map(thread => {
    const row = document.createElement('li');
    row.className = thread.id === state.thread ? 'current' : '';
    const last = thread.entries.at(-1);
    const where = threadWhere(thread);
    // Its whole place on hover, where the row cuts it short.
    row.append(Object.assign(span('where', where), { title: where }));
    row.append(span(`state ${last.by}`, threadState(thread)));
    const text = button(row, last.text, () => queued(() => showThread(thread)));
    text.className = 'text';
    // The whole row goes to the thread, its place and its state too; its button does its own.
    row.addEventListener('click', event => !event.target.closest('button') && text.click());
    if (thread.entries.length === 1 && last.state === 'draft') {
      button(row, '✕', () => uncomment(last.id), 'quiet').title = 'Delete the comment';
    }
    return row;
  });
  byId('waitingList').replaceChildren(...(state.isPrReview ? [] : unsentRows(true)), ...rows);
}

// Shows or puts away the strip's list of threads: the strip's own press, and that of the count of threads.
function toggleWaitingList() {
  byId('waitingList').hidden = !byId('waitingList').hidden;
  byId('waitingButton').setAttribute('aria-expanded', !byId('waitingList').hidden);
  drawProgress();
}

// The review's text and the drafts GitHub has not, as text to post by hand (the server's /drafts: {text,
// count, left, unaccepted, hasText}); asked again only once a draft was made, edited, accepted, deleted or
// pushed, or the text changed.
let draftsAsked = { of: '', got: null };
function draftsText() {
  const of = JSON.stringify([state.reviewTextStamp, state.threads.filter(thread => thread.goesTo).map(thread => [thread.id, thread.entries.at(-1).text, thread.entries.at(-1).state, thread.entries.at(-1).draftedBy])]);
  if (draftsAsked.of !== of) {
    draftsAsked = { of, got: asked('/drafts') };
    draftsAsked.got.catch(() => {});
  }
  return draftsAsked.got;
}

// Copy all as one text: the toast says how many were copied, how many your pending review has already and were
// left out, and offers the PR's files, where they are pasted.
async function copyDrafts() {
  try {
    const { text, count, left, unaccepted, hasText } = await draftsText();
    const toAccept = unaccepted ? `left out ${unaccepted} of ${state.agent}'s to accept first` : '';
    if (!count && !hasText) {
      if (toAccept) {
        return toast(`Nothing to copy: ${toAccept}`);
      }
      return toast(`${forge().holding[0].toUpperCase()}${forge().holding.slice(1)} every draft as it reads: nothing to copy.`);
    }
    if (!await copied(text)) {
      return toast('Copying failed: the page could not reach the clipboard');
    }
    // A suggestion replaces the lines its comment is made on, and GitHub's + makes a comment on one line.
    const isRanged = state.threads.some(thread => thread.goesTo && thread.end > thread.start && thread.entries.at(-1).text.includes('```suggestion'));
    const drafts = count ? `${count} draft${count === 1 ? '' : 's'}, each with the link to its lines or its thread` : '';
    const said = [`Copied ${[hasText ? 'the review\'s text' : '', drafts].filter(Boolean).join(' and ')}`,
      left ? `left out ${left} ${forge().holding}` : '', toAccept,
      isRanged ? `for a suggestion on several lines, ${forge().ranged} on ${forge().name} before you comment` : ''];
    const filesUrl = state.pr?.filesUrl;
    toast(said.filter(Boolean).join(' · '), filesUrl ? `Open the ${forge().change} ↗` : null, () => outside.open(filesUrl));
  } catch (error) {
    toast(error.message);
  }
}

// Copies a text and opens the place on the forge it is to be pasted at (url, if any), apart (outside); whether
// it was copied. The clipboard is asked before the tab opens, while the page still has the focus: a tab of this
// browser opens in the click itself, which a browser lets open one; another browser, which takes the focus, once
// the text is copied.
async function copyAndOpen(text, url) {
  const copying = copied(text);
  if (url && !outside.isElsewhere) {
    outside.open(url);
  }
  const isCopied = await copying;
  if (url && outside.isElsewhere) {
    outside.open(url);
  }
  return isCopied;
}

// A draft's own Copy & open: its text as written, and its thread or its lines on the forge, to paste it there. The
// agent's is then accepted, as its button says (copyButton()).
async function copyDraft(thread) {
  const { id, text, draftedBy } = thread.entries[0];
  const isCopied = await copyAndOpen(text, thread.lineUrl);
  // A reply that resolves its thread, or reopens it, does so with Resolved ticked, or unticked, in Gerrit's box.
  const tick = { true: ', tick Resolved', false: ', untick Resolved' }[thread.settles] || '';
  toast(isCopied ? `${draftedBy ? 'Accepted and copied' : 'Copied'} the ${thread.replyTo ? `reply: paste it in its thread${tick}` : `comment: paste it at ${threadWhere(thread)}`}. Posted, it leaves the drafts once the page reads the ${forge().change} again`
    : 'Copying failed: the page could not reach the clipboard');
  if (isCopied && draftedBy) {
    await acceptDraft(id);
  }
}

// A draft of a reply's Resolved, ticked or not (draftCard()): whether its thread is resolved once it is posted.
function setResolves(id, resolved) {
  return posted('/resolves', { id, resolved });
}

// What the user does to a comment or a thread, asked of the server (path, body) in turn with the page's
// other asks: a refusal is said in a toast, and either way the page then reads the review anew. after:
// taken(), once the server took it; drawn(), once the page has read anew, for what the reading does not draw.
// A comment box's Send (threadBox()'s, entrySaid()'s) marks its place as sending (unsent.js): what was kept
// of it as typed goes once the server takes it, and stays, unsent, where the server refuses it. Resolves, once
// the page is drawn anew, to whether the server took it: the box's buttons come back where it did not.
function posted(path, body, { taken, drawn } = {}) {
  const sending = takeSending();
  return queued(async () => {
    let isTaken = false;
    try {
      await asked(path, body);
      isTaken = true;
      dropUnsent(sending);
      taken?.();
    } catch (error) {
      sendFailed(sending);
      toast(error.message);
    }
    await refresh();
    await drawn?.();
    return isTaken;
  });
}

function comment(target) {
  return posted('/comment', state.plain ? { plain: state.plain, ...target } : { key: state.key, ...target });
}

// Rewords a comment still a draft (entrySaid()'s Save): its box stays open, with what was typed, where the
// server refuses.
function editComment(id, text) {
  return posted('/edit-comment', { id, text }, { taken: () => (draftEdit.id = null), drawn: drawThreads });
}

// Makes a draft the agent made for GitHub the user's own, as it reads (draftCard()'s Accept).
function acceptDraft(id) {
  return posted('/accept-draft', { id });
}

// Takes that accept back: the agent's draft again, to accept (draftCard()'s Unaccept).
function unacceptDraft(id) {
  return posted('/unaccept-draft', { id });
}

// Turns a conversation with the agent on a PR's page into a draft for GitHub (threadBox()'s Draft for GitHub
// and Draft this): answer, the time of the agent's answer it takes, else its last, else the comment.
function draftThread(id, answer) {
  return posted('/draft-thread', { id, ...(answer ? { answer } : {}) });
}

// Draws the threads anew wherever they show, after what the page alone knows of one changed: a draft
// opened to reword, or closed.
function drawThreads() {
  drawList();
  diffView.mark(state.plain ? plainThreads(state.plain) : state.threads.filter(thread => thread.key === state.key));
  state.shown?.redraw?.();
  if (!byId('overview').hidden) {
    renderOverview();
  }
  if (!byId('comments').hidden) {
    renderComments();
  }
}

// Deletes a comment not sent yet.
function uncomment(id) {
  return posted('/uncomment', { id });
}

// Takes a thread off the page.
function resolve(id) {
  return posted('/resolve', { id });
}

// A review of Google Docs: Publish, while docs have accepted changes, and ↻ Google Docs, each while it has
// its command, both waiting while one runs behind the page; how the last one went, said once as it ends.
function drawGoogleDocs(gdocs) {
  const { toPublish = 0, canPublish, canRefresh, busy, said } = gdocs || {};
  const publishing = byId('publishButton');
  publishing.hidden = !canPublish || !toPublish && busy !== 'publish';
  publishing.disabled = Boolean(busy);
  publishing.textContent = busy === 'publish' ? 'Publishing…' : `Publish ${toPublish} to Google Docs`;
  const refreshing = byId('refreshButton');
  refreshing.hidden = !canRefresh;
  refreshing.disabled = Boolean(busy);
  refreshing.textContent = busy === 'refresh' ? 'Reading Google Docs…' : '↻ Google Docs';
  if (said && state.gdocsSaid !== undefined && said.time !== state.gdocsSaid) {
    const done = said.done.length ? `Published ${said.done.join(', ')}` : '';
    toast(said.error ? [done, `Failed: ${said.error}`].filter(Boolean).join('; ')
      : said.what === 'publish' ? done : 'Read the Google Docs again');
  }
  state.gdocsSaid = said?.time ?? null;
}

// Publish or ↻ Google Docs, run behind the page: the list says when it is done.
function runGoogleDocs(what) {
  return queued(async () => {
    try {
      await asked(`/gdocs-${what}`, {});
    } catch (error) {
      toast(error.message);
    }
    await refresh();
  });
}

// A review's drafts, sent to its forge: to GitHub as your pending review, which you submit there; to Gerrit
// as your drafts on the CL, which you send there.
function push() {
  return queued(async () => {
    try {
      // review: your pending review there, which may hold the review's text alone; textLeft: why its text
      // is not the one here.
      const { pushed, left, url, error, review, textLeft } = await asked('/forge-push', {});
      const said = [pushed ? `${pushed} comment${pushed === 1 ? '' : 's'} ${forge().heldIn}` : '',
        !pushed && review && !error ? `The review's text is ${forge().heldIn}` : '',
        left.length ? `${left.length} not pushed: ${left[0]}` : '', textLeft || '', error ? `${forge().name}: ${error}` : ''];
      toast(said.filter(Boolean).join('; ') || 'Nothing to push.', pushed || review ? forge().thenWay : null, () => outside.open(url));
    } catch (error) {
      toast(error.message);
    }
    await refresh();
  });
}

// Resolves a thread of the forge's, or reopens it, as the forge does it (forges.js's settling()): a PR's on
// GitHub at once, and the toast offers the way back; a CL's on Gerrit by a draft of the reply that does it,
// Gerrit's quick reply (word: Ack or Done), to post with the other drafts.
function settle(id, resolved, word) {
  return posted('/forge-resolve', { id, resolved, ...(word ? { text: word } : {}) }, {
    taken: () => {
      const { said, undo } = forge().settled(resolved, word);
      toast(said, undo, () => settle(id, false));
    },
  });
}

let toastTimer;
function toast(text, label, act) {
  const node = byId('toast');
  node.replaceChildren(text.replace(/\s+/g, ' '));
  if (label) {
    button(node, label, () => {
      node.hidden = true;
      act();
    });
  }
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, 7000);
}

// The toast goes 7 seconds after it came, but not while the pointer is over it or its text is selected,
// to be copied: then a second after neither is so.
function hideToast() {
  const node = byId('toast');
  if (node.matches(':hover') || node.contains(getSelection()?.anchorNode ?? null)) {
    toastTimer = setTimeout(hideToast, 1000);
    return;
  }
  node.hidden = true;
}

// The splitter sizes the list: its width beside the editor, or its height over the editor in a
// narrow pane. The browser keeps the two sizes, for every session's page.
function sizeListBySplitter() {
  const splitter = byId('splitter');
  const frame = splitter.parentElement;
  const sizeName = () => (getComputedStyle(frame).flexDirection === 'column' ? '--listHeight' : '--listWidth');
  const keep = (name, size) => {
    try {
      size ? localStorage.setItem(`redpen${name}`, size) : localStorage.removeItem(`redpen${name}`);
    } catch {
      // A browser that keeps nothing: the size lasts until the page is loaded again.
    }
  };
  for (const name of ['--listWidth', '--listHeight']) {
    try {
      frame.style.setProperty(name, localStorage.getItem(`redpen${name}`) || '');
    } catch {
      // The same: the list has its own size.
    }
  }
  splitter.addEventListener('pointerdown', event => {
    event.preventDefault();
    splitter.setPointerCapture(event.pointerId);
    splitter.classList.add('dragged');
  });
  splitter.addEventListener('pointermove', event => {
    if (!splitter.hasPointerCapture(event.pointerId)) {
      return;
    }
    const box = frame.getBoundingClientRect();
    const [at, whole, least] = sizeName() === '--listHeight'
      ? [event.clientY - box.top, box.height, 60] : [event.clientX - box.left, box.width, 140];
    frame.style.setProperty(sizeName(), `${Math.round(Math.max(least, Math.min(at, whole * 0.7)))}px`);
  });
  splitter.addEventListener('lostpointercapture', () => {
    splitter.classList.remove('dragged');
    keep(sizeName(), frame.style.getPropertyValue(sizeName()));
  });
  splitter.addEventListener('dblclick', () => {
    frame.style.removeProperty(sizeName());
    keep(sizeName(), '');
  });
}

async function main() {
  drawBehind();
  // Read while the editor loads, not after it.
  const firstListing = readListing();
  firstListing.catch(() => {});
  await loaded();
  diffView = new DiffView(byId('editor'), { act, comment, uncomment, editComment, acceptDraft, unacceptDraft, draftThread, resolve, settle, open, gaveUp, forgeUrl, inTextWhy, sinceOf, copyDraft, setResolves, threadSteps: threadStepsOf, fileOf: openFileOf, whereOf: unsentWhere });
  diffView.openable = () => state.files.map(file => file.key);
  // What the views call back: the page's state, its sides (views), its API, and what it does for them.
  const shell = {
    state, sides: views, api, asked, fileSignal: () => fileRead.signal, queued, posted, toast, show, act, refresh, threadBox: pageThread, threadSteps: threadStepsOf, threadLines, isThreadGone, isThreadUntold, isThreadAstray, sinceOf, shortened, workRoot,
    takeKey, stepNow, toggleView, toggleAllDiff, keepChoice: keepView, forgeUrl, isOffForgeDiff, inTextWhy, unsentWhere,
    // How far the open doc's review is, in the doc page's bar: the rendered view's words, or none.
    drawDocCounts: nodes => byId('docCounts').replaceChildren(...(nodes || [])),
    drawProgress,
    open,
    openPlain,
    linkedHref,
    showSince,
    holdToast: () => clearTimeout(toastTimer),
    forceDiff: key => queued(() => {
      state.forcedDiffs.add(key);
      return show(key);
    }),
  };
  codeView = createCodeView(diffView, shell);
  renderedView = createRenderedView(shell);
  fileViews = [codeView, renderedView, imagesView, createNoteView(shell)];
  state.chosen = keptChoices(fileViews, state.isDocPage);
  state.isFlat = keptFlatChoice();
  actOnClick(byId('flatButton'), () => showFlat(!state.isFlat));
  byId('moreButton').addEventListener('click', () => toggleMenu(byId('moreButton'), docMenu()));
  byId('versionButton').addEventListener('click', () => toggleMenu(byId('versionButton'), versionItems()));
  // Not openCopy itself, which would take the click for the button its menu goes under.
  byId('copyButton').addEventListener('click', () => openCopy());
  byId('filePath').addEventListener('click', () => {
    if (byId('filePath').classList.contains('switch')) {
      toggleMenu(byId('filePath'), docSwitch());
    }
  });
  // The counts of threads, or the place of the one in sight, are ways to their lists; ‹ and › round them step
  // through the one listed, as Shift+t and t do.
  byId('todoButton').addEventListener('click', () => pressThreads(false));
  byId('threadsButton').addEventListener('click', () => pressThreads(true));
  actOnClick(byId('unsentButton'), () => queued(() => openUnsent(unsentList()[0])));
  actOnClick(byId('previousThread'), () => stepThread('previous'));
  actOnClick(byId('nextThread'), () => stepThread('next'));
  for (const made of document.querySelectorAll('#top [data-icon]')) {
    iconed(made, made.dataset.icon);
  }
  new ResizeObserver(fitHeader).observe(byId('top'));
  const fileBarSizes = new ResizeObserver(fitFileBar);
  for (const part of ['fileBar', 'fileButtons', 'filePath', 'versionButton', 'threadSteps']) {
    fileBarSizes.observe(byId(part));
  }
  byId('listButton').addEventListener('click', () => showList(document.body.classList.contains('listHidden')));
  actOnClick(byId('acceptAllButton'), acceptAll);
  actOnClick(byId('publishButton'), () => runGoogleDocs('publish'));
  actOnClick(byId('refreshButton'), () => runGoogleDocs('refresh'));
  try {
    state.areUnchangedShown = localStorage.getItem(keptUnchangedShown) === 'yes';
  } catch {
    // A browser that keeps nothing: the unchanged files wait behind "N more".
  }
  byId('unchangedButton').classList.toggle('chosen', state.areUnchangedShown);
  actOnClick(byId('unchangedButton'), () => showUnchanged(!state.areUnchangedShown));
  state.view = keptView();
  actOnClick(byId('reviewedButton'), () => showReviewed(state.view !== 'all'));
  sizeListBySplitter();
  actOnClick(byId('previousChange'), () => step('previous'));
  actOnClick(byId('nextChange'), () => step('next'));
  // Esc in a field is the field's: a comment box drops its comment, say. The editor's text, read-only, is
  // no such field.
  startDrawers({ queue: queued, isTyping: event => Boolean(event.target.closest?.('textarea, input:not([type=checkbox])')) && !diffView.hasTextFocus() });
  addDrawer('commit', { onOpen: openCommit, onClose: closeCommit, isBusy: () => Object.values(commitState.results).some(result => result.isBusy) });
  addDrawer('history', { onOpen: drawJournal });
  // A PR's comments, opened by their counts, whose click opens another review's strip (pressThreads()).
  addDrawer('comments', {
    onOpen: async () => {
      drawProgress();
      // An overview item's thread is drawn under its row with the item's place in the overview.
      if (!state.outline && state.threads.some(thread => thread.item != null)) {
        state.outline = await asked('/outline').catch(() => null);
      }
      renderComments();
    },
    opener: byId('threadsButton'),
    // Its count is marked while it is open, or while it is the one stepped through.
    onClose: drawProgress,
  });
  actOnClick(byId('scopeButton'), () => queued(async () => {
    await asked('/unscope', {});
    await refreshAll();
  }));
  // The rendered doc marks the overview's place opened last while the drawer is open.
  const markOutlined = () => state.shown?.redraw?.();
  addDrawer('overview', {
    onOpen: async () => {
      await drawOverview();
      markOutlined();
    },
    onClose: markOutlined,
  });
  // In a PR's review the drawer's head is its text's: Write, and no ↑ and ↓ (renderOverview()).
  actOnClick(byId('describeButton'), () => describe(state.outline?.review ? 'text' : undefined));
  actOnClick(byId('previousBlock'), () => stepBlock('previous'));
  actOnClick(byId('nextBlock'), () => stepBlock('next'));
  byId('waitingButton').addEventListener('click', toggleWaitingList);
  document.addEventListener('keydown', takeKey, true);
  // The browser asks before it leaves an edit not saved.
  addEventListener('beforeunload', event => {
    if (state.edit && diffView.editedText() !== state.edit.text) {
      event.preventDefault();
    }
  });
  // A link to a page of the web opens apart (outside): in the Claude app, in the default browser. A click
  // that opens a link otherwise (Cmd, Shift, the middle button) is the browser's.
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[target="_blank"]');
    if (link && /^https?:\/\//i.test(link.href) && outside.isElsewhere
      && !(event.metaKey || event.ctrlKey || event.shiftKey || event.button)) {
      event.preventDefault();
      outside.open(link.href);
    }
  });
  document.addEventListener('pointerdown', () => (isFocusTabbed = false), true);
  // Text dragged off the page lands where it is dropped, in the chat beside it say, as words of a message:
  // the page's text is copied, never dragged, but in a field (a comment box's own).
  document.addEventListener('dragstart', event => {
    if (!event.target.closest?.('input, textarea')) {
      event.preventDefault();
    }
  }, true);
  // Keys reach the page only while it has the focus, and the app leaves the focus in the chat when
  // it opens the page; nor can the page take it. The current bar says so in the keys' place.
  window.addEventListener('focus', () => document.body.classList.remove('unfocused'));
  // A click into the Rendered view's frame leaves the keys with the page: the frame hands them on.
  window.addEventListener('blur', () => document.body.classList.toggle('unfocused', document.activeElement !== renderedView.frame));
  document.body.classList.toggle('unfocused', !document.hasFocus());
  await queued(async () => takeListing(await firstListing));
  // A page loaded again goes back where it was, its link taken already; else a link into it opens
  // what it names.
  if (await queued(resume)) {
    takeLink();
  } else {
    openLinked();
  }
  window.addEventListener('hashchange', openLinked);
  // A page that comes forward, as its tab is chosen or the browser shows it again as it left it, reads at
  // once. One whose looks were held back (a browser does so to a page it does not show), or whose read is
  // long in coming, is behind too; one hidden for a blink is not (catchUp()).
  document.addEventListener('visibilitychange', () => (document.hidden ? (hiddenAt = Date.now()) : catchUp(Date.now() - hiddenAt)));
  // A comment written, sent or let go in another tab of the review is listed or left out here too.
  window.addEventListener('storage', event => event.key === `redpenUnsent${location.pathname}` && drawUnsent());
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      // Back to it: of the version its address names again (keepVersion()).
      versionShown = null;
      catchUp();
    }
  });
  let isLookWaiting = false;
  setInterval(() => {
    if (document.hidden) {
      return;
    }
    const now = Date.now();
    const isLate = (since, gap = 2.5 * lookGap) => now - since > gap;
    // Looks held back are a page away; a read is late by what the server's answers take, so a server that
    // is slow alike at each read (a large repository while it builds) does not dim the page at every one.
    reading.isAway ||= isLate(reading.looked);
    reading.isBehind ||= reading.isAway || Boolean(reading.asked) && isLate(reading.asked, Math.max(2.5 * lookGap, 2 * reading.took));
    reading.looked = now;
    // Drawn at each look: how old the view is goes on counting.
    drawBehind();
    // One read at a time: while the last look's waits, for its turn or for the server's answer, the next
    // look asks for none, so reads of a slow server do not pile up to run one after another.
    if (!isLookWaiting) {
      isLookWaiting = true;
      look().finally(() => (isLookWaiting = false));
    }
  }, lookGap);
}

// Started, the page's own looks follow its code; until then the watchdog in page.html does.
main().then(() => (window.redpenStarted = true), error => (byId('note').textContent = `The page did not start: ${error.message}`));
