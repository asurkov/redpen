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

// A text's words: letters, digits and _, in runs.
const wordsOf = text => text.match(/[\p{L}\p{N}_]+/gu) || [];

// The words a text's lines start..end read once rendered, their tags left out, each with its line: [word, line].
function readWords(lineAt, start, end) {
  const words = [];
  for (let line = start; line <= end; line++) {
    words.push(...wordsOf(lineAt(line).replace(/<[^>]*>/g, ' ')).map(word => [word, line]));
  }
  return words;
}

// The words two runs of them share, in the order both have them, as many as can be: the places of each,
// [in a, in b]. Of two that differ over thousands of words, those shared at their starts and ends alone.
function sharedWords(a, b) {
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) {
    head += 1;
  }
  let tail = 0;
  while (tail < Math.min(a.length, b.length) - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) {
    tail += 1;
  }
  const pairs = Array.from({ length: head }, (_, at) => [at, at]);
  const [rows, columns] = [a.length - head - tail, b.length - head - tail];
  if (rows * columns <= 4e6) {
    // How many words the two share from each pair of places on.
    const width = columns + 1;
    const counts = new Uint16Array((rows + 1) * width);
    for (let i = rows - 1; i >= 0; i--) {
      for (let j = columns - 1; j >= 0; j--) {
        counts[i * width + j] = a[head + i] === b[head + j] ? counts[(i + 1) * width + j + 1] + 1
          : Math.max(counts[(i + 1) * width + j], counts[i * width + j + 1]);
      }
    }
    for (let i = 0, j = 0; i < rows && j < columns;) {
      if (a[head + i] === b[head + j]) {
        pairs.push([head + i++, head + j++]);
      } else if (counts[(i + 1) * width + j] >= counts[i * width + j + 1]) {
        i += 1;
      } else {
        j += 1;
      }
    }
  }
  for (let at = tail; at > 0; at--) {
    pairs.push([a.length - at, b.length - at]);
  }
  return pairs;
}

// The words selected in a rendered doc for a comment (shown), as the comment's own text reads them, by the lines it
// quotes (quote). A comment made before the page told a diff's two texts apart kept the words a change removed
// run into those it added ("return failurethe result"): the letters its lines have not are left out, where two
// words ran together so and the rest reads as the lines do. Else the words are as they were kept: a render may have
// words its lines have not, a link's that is empty in them.
export function unmixedWords(shown, quote) {
  const letters = [...shown.matchAll(/[\p{L}\p{N}_]/gu)];
  const said = letters.map(([letter]) => letter);
  const had = wordsOf((quote || '').replace(/<[^>]*>/g, ' ')).join('');
  const own = had.includes(said.join('')) ? null : new Set(sharedWords(said, [...had]).map(([at]) => at));
  const isRunInto = ({ 0: letter, index }, at) => !own.has(at) && own.has(at + 1) && letters[at + 1].index === index + letter.length;
  if (!own || !letters.some(isRunInto) || !had.includes(said.filter((_, at) => own.has(at)).join(''))) {
    return shown;
  }
  let words = '';
  let from = 0;
  for (const { 0: letter, index } of letters.filter((_, at) => !own.has(at))) {
    words += shown.slice(from, index);
    from = index + letter.length;
  }
  return (words + shown.slice(from)).replace(/\s+/g, ' ').trim();
}

// Words cut to at most this many characters, at the end of a word, "…" after them; whole where they fit.
export function cutWords(words, most) {
  return words.length <= most ? words : `${words.slice(0, most + 1).replace(/\s+\S*$/, '').slice(0, most).replace(/[,;:]$/, '')}…`;
}

// The line of its source each word of a render comes from (words, in order; start..end, the lines rendered):
// null for a word the lines do not read, one the render adds of its own.
export function linesOfWords(words, lineAt, start, end) {
  const had = readWords(lineAt, start, end);
  const lines = words.map(() => null);
  for (const [at, place] of sharedWords(words, had.map(([word]) => word))) {
    lines[at] = had[place][1];
  }
  return lines;
}

// The lines of its source, [first, last] of start..end, that the words selected of a render come from (words,
// in order: {text, isSelected}): from its first line where its first word is selected, and to its last
// where its last one is, so what the render has no word of, a tag on a line of its own, goes with them.
// Null with none selected.
export function selectedWordLines(words, lineAt, start, end) {
  const first = words.findIndex(word => word.isSelected);
  if (first < 0) {
    return null;
  }
  const last = words.findLastIndex(word => word.isSelected);
  const lines = linesOfWords(words.map(word => word.text), lineAt, start, end);
  const isKnown = line => line !== null;
  const among = lines.slice(first, last + 1).filter(isKnown);
  return [
    first === 0 ? start : among[0] ?? lines.slice(0, first).findLast(isKnown) ?? start,
    last === words.length - 1 ? end : among.at(-1) ?? lines.slice(last + 1).find(isKnown) ?? end,
  ];
}

// Where each line of a text stands in another (from, to: their lines), given what changed between the two (spans,
// whose sides in them are fromSide and toSide, left or right): its place there, from 0, or null for a line
// the other has not. By the changes rather than by how the lines read, as two can read alike.
export function linesAcross(from, to, spans, fromSide, toSide) {
  const kept = (lines, side) => {
    const changed = new Set(spans.flatMap(span => Array.from({ length: span[`${side}End`] - span[`${side}Start`] }, (_, at) => span[`${side}Start`] + at)));
    return lines.map((_, at) => at).filter(at => !changed.has(at));
  };
  const [stays, there] = [kept(from, fromSide), kept(to, toSide)];
  const across = from.map(() => null);
  for (const [a, b] of sharedWords(stays.map(at => from[at]), there.map(at => to[at]))) {
    across[stays[a]] = there[b];
  }
  return across;
}

// The part of a change of the source (span, its lines in two texts, left and right, as spans() in editor.js
// has them) that an action takes with only some of its lines selected: olds of the left text, news of the right
// one, each [from, to] counted from 0, to left out, or null. [] where none of the change's lines are. Accept
// puts the right text's lines in the left one, for the lines there; Unaccept (isBack) the left's in the right.
//
// isApart: the doc shows the old text and the new one each by itself, a paragraph removed and one added, so
// each line is taken alone, the old ones out and the new ones in after them. Else the lines are one block's,
// edited: a new line goes with the old ones it was made of, and as many lines go together as it takes for no
// word to be lost, or to stand there twice, where it went from one line to another (cleanCuts()).
//
// What the action leaves reads right: lines put in have a blank line between them and another block, and
// lines taken out leave one there.
export function selectedPart(span, [left, right], { olds, news }, isApart, isBack) {
  const { leftStart, leftEnd, rightStart, rightEnd } = span;
  const within = (lines, start, end) => {
    const [from, to] = [Math.max(lines?.[0] ?? 0, start), Math.min(lines?.[1] ?? 0, end)];
    return from < to ? [from, to] : null;
  };
  const made = (lefts, rights) => ({ leftStart: lefts[0], leftEnd: lefts[1], rightStart: rights[0], rightEnd: rights[1] });
  // Lines taken away between two of those selected.
  if (rightStart === rightEnd && news && news[0] < rightStart && rightStart < news[1]) {
    return [span];
  }
  const [oldLines, newLines] = [within(olds, leftStart, leftEnd), within(news, rightStart, rightEnd)];
  if (!oldLines && !newLines) {
    return [];
  }
  // The text whose lines are put in, and the one whose lines they are put in for.
  const from = isBack ? { text: left, lines: oldLines, start: leftStart, end: leftEnd } : { text: right, lines: newLines, start: rightStart, end: rightEnd };
  const into = isBack ? { text: right, lines: newLines, start: rightStart, end: rightEnd } : { text: left, lines: oldLines, start: leftStart, end: leftEnd };
  const runs = from.lines ? withBlanksBeside(from.text, from.lines, from.start, from.end) : [];
  const gone = into.lines && withBlanksLeft(into.text, into.lines, into.start, into.end);
  if (!isApart && leftStart < leftEnd && rightStart < rightEnd) {
    const own = runs.find(([start, end]) => start <= from.lines[0] && from.lines[1] <= end) || null;
    const [lefts, rights] = isBack ? [own, gone] : [gone, own];
    const cuts = cleanCuts(left.slice(leftStart, leftEnd), right.slice(rightStart, rightEnd));
    const isOver = (cut, at) => cut !== null && (!rights || rightStart + at <= rights[0]) && (!lefts || leftStart + cut <= lefts[0]);
    const isUnder = (cut, at) => cut !== null && (!rights || rightStart + at >= rights[1]) && (!lefts || leftStart + cut >= lefts[1]);
    const [first, last] = [cuts.findLastIndex(isOver), cuts.findIndex(isUnder)];
    return [made([leftStart + cuts[first], leftStart + cuts[last]], [rightStart + first, rightStart + last])];
  }
  const isWhole = lines => lines?.[0] === into.start && lines[1] === into.end;
  if (into.start < into.end && isWhole(gone) && runs.length === 1 && runs[0][0] === from.start && runs[0][1] === from.end) {
    return [span];
  }
  // What stays of the other text beside the lines put in, which go after the old lines, or before the new ones:
  // where neither has a blank line there, the one beside the change goes between them.
  if (runs.length) {
    const isRead = (text, at) => Boolean(text[at]?.trim());
    const stays = isBack ? (gone?.[0] === into.start ? gone[1] : into.start) : (gone?.[1] === into.end ? gone[0] : into.end) - 1;
    const beside = isBack ? from.end : from.start - 1;
    const isAgainst = into.start <= stays && stays < into.end && isRead(into.text, stays)
      && isRead(from.text, isBack ? runs.at(-1)[1] - 1 : runs[0][0]);
    if (isAgainst && beside >= 0 && beside < from.text.length && !isRead(from.text, beside)) {
      runs[isBack ? 'push' : 'unshift']([beside, beside + 1]);
    }
  }
  if (isBack) {
    const after = Math.max(leftEnd, runs.at(-1)?.[1] ?? 0);
    return [...runs.map(lines => made(lines, [rightStart, rightStart])), ...(gone ? [made([after, after], gone)] : [])];
  }
  const before = runs[0]?.[0] ?? rightStart;
  return [...(gone ? [made(gone, [before, before])] : []), ...runs.map(lines => made([leftEnd, leftEnd], lines))];
}

// Lines to put in (from..to of a text's lines, within start..end), with the nearest blank lines over and under
// them, which part them from other blocks: beside them, or past the lines of their block that are not taken.
// As runs of lines, [[from, to], …].
function withBlanksBeside(lines, [from, to], start, end) {
  const isBlank = at => !lines[at].trim();
  let [low, high] = [from, to];
  while (low > start && !isBlank(low - 1)) {
    low -= 1;
  }
  while (high < end && !isBlank(high)) {
    high += 1;
  }
  let [over, under] = [low, high];
  while (over > start && isBlank(over - 1)) {
    over -= 1;
  }
  while (under < end && isBlank(under)) {
    under += 1;
  }
  const runs = [];
  for (const run of [[over, low], [from, to], [high, under]].filter(([first, last]) => first < last)) {
    if (runs.at(-1)?.[1] === run[0]) {
      runs.at(-1)[1] = run[1];
    } else {
      runs.push(run);
    }
  }
  return runs;
}

// Lines to take out (from..to of a text's lines, within start..end), with the blank lines after them, or else
// those before them, where a blank line is left there all the same between what stays.
function withBlanksLeft(lines, [from, to], start, end) {
  const isBlank = at => !lines[at]?.trim();
  let [first, last] = [from, to];
  while (isBlank(from - 1) && last < end && isBlank(last)) {
    last += 1;
  }
  while (last === to && isBlank(to) && first > start && isBlank(first - 1)) {
    first -= 1;
  }
  return [first, last];
}

// Where an edited block's lines can be parted, some taken and some not: for each place between two of its new
// lines (0, before the first), how many of its old lines go with those above it, or null where a word both
// have would be parted from itself, on this side of the place in one text and on the other in the other. Of
// several, the nearest to as many as there are new ones; at the end, all of them.
function cleanCuts(olds, news) {
  const placedWords = lines => lines.flatMap((line, at) => wordsOf(line).map(word => [word, at]));
  const [oldWords, newWords] = [placedWords(olds), placedWords(news)];
  const shared = sharedWords(oldWords.map(([word]) => word), newWords.map(([word]) => word))
    .map(([a, b]) => ({ old: oldWords[a][1], now: newWords[b][1] }));
  return Array.from({ length: news.length + 1 }, (_, place) => {
    const above = shared.findLast(word => word.now < place);
    const under = shared.find(word => word.now >= place);
    const [low, high] = [above ? above.old + 1 : 0, under ? under.old : olds.length];
    return place === news.length ? olds.length : low <= high ? Math.max(low, Math.min(high, place)) : null;
  });
}

// Spans of several changes, or several parts of them, as one list the server takes (spliced() in review.py): in
// the texts' order, each once, and none over another's lines, which are the first one's.
export function orderedSpans(spans) {
  const names = ['leftStart', 'leftEnd', 'rightStart', 'rightEnd'];
  const kept = [];
  for (const span of [...spans].sort((a, b) => names.map(name => a[name] - b[name]).find(Boolean) || 0)) {
    const last = kept.at(-1);
    const isSame = last && names.every(name => last[name] === span[name]);
    if (!isSame && (!last || (last.leftEnd <= span.leftStart && last.rightEnd <= span.rightStart))) {
      kept.push(span);
    }
  }
  return kept;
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

// How much of the line over a thread's own and of the one under them it keeps, at most: Review.comment() in ../review.py.
const keptOfLine = 400;

// Whether a line, trimmed, is the one kept so (before or after: see copyOf()): a paragraph on one long line is
// kept cut, and is told by its beginning.
const isKeptLine = (line, kept) => line === kept || (kept.length >= keptOfLine && line.startsWith(kept));

// A thread's lines in its text as it reads now, of count lines ({start, end}): at the copy of its quote it
// was made on. Of the copies, those whose lines around still read as they did then (before, after: see
// copyOf()) are the likeliest, the more of them the likelier; among those, the one it was made on (nth),
// its own lines, else the nearest, the one above where two are as near. With no copy, the lines it was
// rewritten as (rewrittenPlace()), or its own where that cannot be told (isUntold), which other text may have
// now. Its own too for one the server placed (isPlaced), whose lines are gone: what reads as its quote is another line.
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
  if (!reads.length) {
    return rewrittenPlace(thread, lineAt, count) || { start: thread.start, end: thread.end, isUntold: Boolean(quoted) };
  }
  const span = thread.end - thread.start;
  const around = line => (thread.before != null && isKeptLine(nearestRead(line - 1, -1, lineAt, count), thread.before))
    + (thread.after != null && isKeptLine(nearestRead(line + span + 1, 1, lineAt, count), thread.after));
  const best = Math.max(...reads.map(around));
  const likeliest = reads.filter(line => around(line) === best);
  const nearest = likeliest.reduce((near, line) => (Math.abs(line - thread.start) < Math.abs(near - thread.start) ? line : near), likeliest[0]);
  const line = likeliest.length === 1 ? likeliest[0]
    : likeliest.includes(reads[thread.nth]) ? reads[thread.nth]
      : likeliest.includes(thread.start) ? thread.start : nearest;
  return { start: line, end: thread.end + line - thread.start };
}

// Of these line numbers, the nearest to one, the first of two as near; null of none.
const nearestLine = (lines, to) => lines.reduce((near, line) => (near === null || Math.abs(line - to) < Math.abs(near - to) ? line : near), null);

// The lines of a text, each trimmed, that are the one a thread keeps as over or under its own (kept), from 1: past,
// the text's end on that side, where it keeps none, its own having been the text's first or last.
const keptLines = (kept, past, trimmed) => (kept === '' ? [past] : trimmed.flatMap((line, at) => (isKeptLine(line, kept) ? [at + 1] : [])));

// What stands now between the lines that stood over and under a thread's own when it was made (before, after), in a
// text of these lines, each trimmed: {over, from, to}, the line over it and its first and last, less the blank ones
// at its ends, from past to where the two meet. Of several copies of the line over it, the one nearest to over the
// line first; null where either is not there.
export function between(thread, first, trimmed) {
  if (typeof thread.before !== 'string' || typeof thread.after !== 'string') {
    return null;
  }
  // One the server placed on that line itself, its own being gone, has it there, not at a nearer `}`.
  const over = thread.isPlaced && thread.before !== '' && isKeptLine(trimmed[first - 1] ?? '', thread.before) ? first
    : nearestLine(keptLines(thread.before, 0, trimmed), first - 1);
  return over === null ? null : stretchUnder(thread, over, trimmed);
}

// What stands now from under a line that reads as the one over a thread's own (over) to the one that stood under
// them, as between() says it; null where none does.
function stretchUnder(thread, over, trimmed) {
  // The line under it nearest to where the quote ends, not the first such after over: a line as common as
  // `</p>` stands inside a long quote too, and would cut it short.
  const under = nearestLine(keptLines(thread.after, trimmed.length + 1, trimmed).filter(line => line > over), over + thread.end - thread.start + 2);
  if (under === null) {
    return null;
  }
  let [from, to] = [over + 1, under - 1];
  while (from <= to && !trimmed[from - 1]) {
    from += 1;
  }
  while (to >= from && !trimmed[to - 1]) {
    to -= 1;
  }
  return { over, from, to };
}

// Whether what stands between those lines now (between()) may be what a thread's own were made into: something is
// there, and not a stretch far longer than they were.
export const isRewrite = (thread, { from, to }) => from <= to && to - from < 3 * (thread.end - thread.start + 1) + 10;

// How much of their words two texts have in common, each word counted once: from 0, none, to 1, all. From half on,
// the one may be the other rewritten.
function alikeness(...texts) {
  const [quoted, words] = texts.map(text => new Set(wordsOf(text)));
  return 2 * [...words].filter(word => quoted.has(word)).length / Math.max(1, words.size + quoted.size);
}
const rewriteAlikeness = 0.5;

// The lines a thread's own were rewritten as, {start, end}, its quote's first line read nowhere: what stands between
// the lines that stood over and under them. Of several such stretches, the one that has the most of its words in
// common with the quote, then the nearest. Null where that cannot be told: it has not half of them in common, and
// the lines around it are not the only ones to read so, as `<p>` and `</p>` stand around any paragraph.
function rewrittenPlace(thread, lineAt, count) {
  // On removed lines: what stands in their place is no rewrite of them (sinceOf() in page.js).
  if (thread.anchorSide || !thread.quote?.trim() || typeof thread.before !== 'string' || typeof thread.after !== 'string') {
    return null;
  }
  const trimmed = Array.from({ length: count }, (_, at) => lineAt(at + 1).trim());
  const overs = keptLines(thread.before, 0, trimmed);
  const [best] = overs.map(over => stretchUnder(thread, over, trimmed))
    .filter(found => found && isRewrite(thread, found))
    .map(found => ({ ...found, alike: alikeness(thread.quote, trimmed.slice(found.from - 1, found.to).join('\n')), away: Math.abs(found.from - thread.start) }))
    .sort((a, b) => b.alike - a.alike || a.away - b.away || a.from - b.from);
  const isOnly = overs.length === 1 && keptLines(thread.after, count + 1, trimmed).length === 1;
  return best && (isOnly || best.alike >= rewriteAlikeness) ? { start: best.from, end: best.to } : null;
}

// Whether a thread is astray at its place (placed()): nothing tells where its lines are, and what its number has
// now is not them, but other text, a blank line, or nothing, the text being shorter. Lines that read like them are
// likely them, rewritten where they stood with those around them: too little to post a draft on, enough to show.
function isStrayed(thread, { start, end, isUntold }, lineAt, count) {
  if (!isUntold || thread.anchorSide) {
    return false;
  }
  const lines = Array.from({ length: Math.max(0, Math.min(end, count) - start + 1) }, (_, at) => lineAt(start + at));
  return alikeness(thread.quote, lines.join('\n')) < rewriteAlikeness;
}

// The line a thread's lines were deleted under, nothing put in their place: where the lines that stood over and
// under them meet now, and nowhere else (of lines as common as `</li>` and `<li>`, another such pair may), its
// quote nowhere in the text, or it was moved. Null where they were not, and where it cannot be told.
function deletedUnder(thread, lineAt, count) {
  // On removed lines whose removal was accepted: gone as the change had it (sinceOf() in page.js).
  if (thread.anchorSide || !thread.quote?.trim() || typeof thread.before !== 'string') {
    return null;
  }
  const trimmed = Array.from({ length: count }, (_, at) => lineAt(at + 1).trim());
  const found = between(thread, thread.start, trimmed);
  if (!found || found.from <= found.to) {
    return null;
  }
  const read = ['', ...trimmed.filter(Boolean), ''];
  const isOnly = read.filter((line, at) => at + 1 < read.length && isKeptLine(line, thread.before) && isKeptLine(read[at + 1], thread.after)).length === 1;
  const plain = text => text.replace(/\s+/g, ' ').trim();
  return isOnly && !plain(trimmed.join(' ')).includes(plain(thread.quote)) ? found.over : null;
}

// Where a thread stands in its text as it reads now, of count lines: {start, end, isGone}, its lines there
// (placed(), with isUntold where nothing tells them, and isAstray where its number has other text than them:
// isStrayed()), or, where they were deleted (isGone), the line they stood under, not at another that reads as its
// quote's first: the server says so of a thread on GitHub (its isGone), whose lines around it does not have.
export function standingPlace(thread, lineAt, count) {
  if (thread.isGone) {
    return { start: thread.start, end: thread.end, isGone: true };
  }
  const over = deletedUnder(thread, lineAt, count);
  if (over !== null) {
    return { start: Math.max(1, over), end: Math.max(1, over), isGone: true };
  }
  const place = placed(thread, lineAt, count);
  return { ...place, isGone: false, isAstray: isStrayed(thread, place, lineAt, count) };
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
