// Where a thread stands in its text as the text reads now: what every view of the page finds threads by
// (the code view in its editor, the rendered view in its doc), and what a comment keeps to be found again.

// A quote's first line that is not blank, trimmed: what a thread's lines are found by again.
const firstQuoted = quote => (quote || '').split('\n').find(line => line.trim())?.trim();

// Which copy of a quote's first line in its text a comment is on, so that its thread is found again there
// once the text moved: which of the lines that read it the line start is, counted from 0 (nth), and the
// text's nearest lines that are not blank above start and below end, trimmed (before, after), which tell
// that copy from one added since. lineAt(n) is the text's line n, from 1, of count; {} for a quote with no
// such line.
function copyOf(quote, start, end, lineAt, count) {
  const quoted = firstQuoted(quote);
  if (!quoted) {
    return {};
  }
  let nth = 0;
  for (let line = 1; line < start; line++) {
    nth += lineAt(line).includes(quoted);
  }
  return { nth, before: nearestRead(start - 1, -1, lineAt, count), after: nearestRead(end + 1, 1, lineAt, count) };
}

// What a comment is on, as it is sent: lines start to end of a text (side, which of the file's texts), what
// it quotes of them, and which copy of the quote that is (copyOf(), by the text's lineAt(n) and count). The
// same from the source, where the quote is the text selected or the lines whole, and from a rendered doc,
// by the lines its blocks come from.
export function linesTarget(side, start, end, quote, lineAt, count) {
  return { side, start, end, quote, ...copyOf(quote, start, end, lineAt, count) };
}

// The lines of a text among start..end (lineAt(n), its line n) that hold words selected in its render
// (selected): from the line of the first of them to that of the last, found by the source's words with its
// tags left out. A few words at either end that the render adds of its own (a note's title, say) are
// passed over. [start, end] where they are not found, or where the first of them could be in several places.
export function wordsLines(lineAt, start, end, selected) {
  const wordsOf = text => text.match(/[\p{L}\p{N}_]+/gu) || [];
  const wanted = wordsOf(selected || '');
  const had = [];
  for (let line = start; line <= end; line++) {
    had.push(...wordsOf(lineAt(line).replace(/<[^>]*>/g, ' ')).map(word => [word, line]));
  }
  const find = (run, from) => {
    for (let at = from; at + run.length <= had.length; at++) {
      if (run.every((word, k) => had[at + k][0] === word)) {
        return at;
      }
    }
    return -1;
  };
  const size = Math.min(3, wanted.length);
  for (let skip = 0; size && skip <= 5 && skip + size <= wanted.length; skip++) {
    const run = wanted.slice(skip, skip + size);
    // Words the lines read more than once could be any of them.
    const found = find(run, 0);
    const first = found >= 0 && find(run, found + 1) < 0 ? found : -1;
    for (let back = 0; first >= 0 && back <= 5 && wanted.length - back - size >= skip; back++) {
      const last = find(wanted.slice(wanted.length - back - size, wanted.length - back), first);
      if (last >= 0) {
        return [had[first][1], had[last + size - 1][1]];
      }
    }
  }
  return [start, end];
}

// The first line not blank from line on, going by step (-1 up, 1 down), trimmed; '' past the text's ends.
function nearestRead(line, step, lineAt, count) {
  for (; line >= 1 && line <= count; line += step) {
    const text = lineAt(line).trim();
    if (text) {
      return text;
    }
  }
  return '';
}

// A thread's lines in its text as it reads now, of count lines ({start, end}): at the copy of its quote it
// was made on. Of the copies, those whose lines around still read as they did then (before, after: see
// copyOf()) are the likeliest, the more of them the likelier; among those, the one it was made on (nth),
// its own lines, else the nearest, the one above where two are as near. With no copy, its own lines. So
// too for one the server placed (isPlaced), whose lines are gone: what reads as its quote is another line.
export function placed(thread, lineAt, count) {
  if (thread.isPlaced) {
    return { start: thread.start, end: thread.end };
  }
  const quoted = firstQuoted(thread.quote);
  const reads = [];
  for (let line = 1; quoted && line <= count; line++) {
    if (lineAt(line).includes(quoted)) {
      reads.push(line);
    }
  }
  const span = thread.end - thread.start;
  const around = line => (thread.before != null && nearestRead(line - 1, -1, lineAt, count) === thread.before)
    + (thread.after != null && nearestRead(line + span + 1, 1, lineAt, count) === thread.after);
  const best = Math.max(...reads.map(around));
  const likeliest = reads.filter(line => around(line) === best);
  const nearest = likeliest.reduce((near, line) => (Math.abs(line - thread.start) < Math.abs(near - thread.start) ? line : near), likeliest[0]);
  const line = !reads.length ? thread.start
    : likeliest.length === 1 ? likeliest[0]
      : likeliest.includes(reads[thread.nth]) ? reads[thread.nth]
        : likeliest.includes(thread.start) ? thread.start : nearest;
  return { start: line, end: thread.end + line - thread.start };
}

// The words of a Markdown heading as GitHub makes an id of them: its marks taken off (a link's address,
// emphasis, code's ticks, tags), in small letters, no punctuation but - and _, its spaces hyphens.
const headingId = words => words
  .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
  .replace(/<[^>]*>|[*`]/g, '')
  .trim()
  .toLowerCase()
  .replace(/[^\p{L}\p{N}\p{M} _-]/gu, '')
  .replace(/ /g, '-');

// The line, from 1, of a text of Markdown or HTML that the id of a place in it names, as a link's #id does:
// a heading whose words make the id (headingId(); the second heading of the same words has -1 after them,
// and so on), or a line that gives the id itself (id="…", name="…", {#…}). The lines of a fenced block
// are passed over. Undefined where no line does.
export function headingLine(text, id) {
  const lines = text.split('\n');
  const counts = new Map();
  let fence = null;
  for (const [index, line] of lines.entries()) {
    const mark = /^\s{0,3}(```|~~~)/.exec(line)?.[1];
    if (mark && (!fence || mark === fence)) {
      fence = fence ? null : mark;
    }
    if (fence || mark) {
      continue;
    }
    if ([`id="${id}"`, `name="${id}"`, `{#${id}}`].some(given => line.includes(given))) {
      return index + 1;
    }
    const isUnderlined = line.trim() && /^\s{0,3}(=+|-+)\s*$/.test(lines[index + 1] || '');
    const words = /^\s{0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$/.exec(line)?.[1] ?? (isUnderlined ? line : null);
    if (words === null) {
      continue;
    }
    const made = headingId(words);
    const count = counts.get(made) || 0;
    counts.set(made, count + 1);
    if ((count ? `${made}-${count}` : made) === id) {
      return index + 1;
    }
  }
  return undefined;
}
