// The images view: an image's two versions side by side, each on a checkerboard with its size, where
// a file is an image on one side or both (none on the other). Its changes are the file's whole: the
// file bar's actions take it.
import { byId, span } from '../ui.js';

const sideNames = { orig: 'Before', base: 'Accepted', disk: 'Now' };

export const imagesView = {
  name: 'images',
  // An image, or none on one side: never a choice beside another view.
  rank: ctx => (ctx.areImages ? 1 : 0),
  show(ctx) {
    drawImages([[ctx.sides.left, ctx.left], [ctx.sides.right, ctx.right]]);
  },
  hide() {
    drawImages(null);
  },
};

// Shows the sides, [[text's name, {image, size}], …]; or, with none, hides them.
function drawImages(sides) {
  const panel = byId('images');
  panel.hidden = !sides;
  panel.replaceChildren(...(sides || []).map(([name, side]) => {
    const pane = document.createElement('figure');
    pane.className = 'imagePane';
    const caption = pane.appendChild(document.createElement('figcaption'));
    caption.append(span('side', sideNames[name]));
    const frame = pane.appendChild(document.createElement('div'));
    frame.className = 'imageFrame';
    if (!side.image) {
      frame.append(span('none', 'No file'));
      return pane;
    }
    const image = frame.appendChild(document.createElement('img'));
    image.alt = sideNames[name];
    image.addEventListener('load', () => caption.append(span('size', `${image.naturalWidth} × ${image.naturalHeight} · ${bytesShown(side.size)}`)));
    image.src = side.image;
    return pane;
  }));
}

function bytesShown(size) {
  return size < 1024 ? `${size} B` : size < 1 << 20 ? `${(size / 1024).toFixed(1)} KB` : `${(size / (1 << 20)).toFixed(1)} MB`;
}
