import { atom, read, update } from 'claude-code'
import type { EngineInterface, McpToolResult, Register } from 'claude-code'

import type { EditedFile, Overview } from '../types'

// The files this session edited, from the record redpen's recorder keeps in
// ~/.redpen/code/<session>/ (files/<key>.json and base/<key>), each counted against its baseline: its
// text before the session's first edit to it, or as last accepted on the review page. The review
// itself (Accept and Reject, history, comments) is redpen's page, which Open review brings up.
// What went wrong is a line in the transcript, dim, never the model's, to select and copy: a toast leaves
// at a click, its text never selectable. A toast says what went right.

const paneId = 'redpen'
const files = atom({ plugin: 'redpen', key: 'files' } as const, [], { shape: 'files-3' })
const areOthersOpen = atom({ plugin: 'redpen', key: 'areOthersOpen' } as const, false)
const redpenTab = atom({ plugin: 'redpen', key: 'redpenTab' } as const, { id: '', url: '' })
// The record's edit marks (after/<key>, rewritten at each of the session's own edits to the file), by key,
// with when each was written: as last read, and as they were when you last looked (closed the row above
// the prompt, or opened the review from it or the pane); and whether you closed the row.
const marks = atom({ plugin: 'redpen', key: 'marks' } as const, {})
const lookedMarks = atom({ plugin: 'redpen', key: 'lookedMarks' } as const, null)
const isRowClosed = atom({ plugin: 'redpen', key: 'isRowClosed' } as const, false)
// The overview Claude wrote of the review, by purpose, as the row names what is new: when it was written,
// and each item's title with the files its blocks are in, by their keys.
const overview = atom({ plugin: 'redpen', key: 'overview' } as const, null)
// The git review the session made that shows its work now, as a turn's end found it, and whether you
// closed its row.
const made = atom({ plugin: 'redpen', key: 'made' } as const, null)
const isMadeClosed = atom({ plugin: 'redpen', key: 'isMadeClosed' } as const, false)

type Places = { record: string; cwd: string; home: string }

async function places($: EngineInterface): Promise<Places> {
  const home = (await $.env.get('HOME')) ?? ''
  return { record: `${home}/.redpen/code/${await $.session.id()}`, cwd: await $.session.cwd(), home }
}

async function signatureOf($: EngineInterface, path: string) {
  const stat = await $.fs.stat(path).catch(() => undefined)
  return stat ? `${stat.mtimeMs}:${stat.size}` : '-'
}

// Counts the file's lines added and removed against its baseline and says what the list shows for it.
// movedTop: the file's work tree, where its HEAD moved since the review last looked.
async function counted($: EngineInterface, record: string, entry: Pick<EditedFile, 'path' | 'key' | 'isNew' | 'signature' | 'isGenerated'>, movedTop = ''): Promise<EditedFile> {
  const base = `${record}/base/${entry.key}`
  const hasBase = await $.fs.exists(base)
  const exists = await $.fs.exists(entry.path)
  const plain = { ...entry, added: 0, removed: 0 }
  if (!hasBase && !entry.isNew) return { ...plain, kind: 'unknown', note: 'old text missing' }
  if (!hasBase && !exists) return { ...plain, kind: 'same', note: '' }
  const ran = await $.process.run(['git', 'diff', '--no-index', '--numstat', '--no-ext-diff', '--',
    hasBase ? base : '/dev/null', exists ? entry.path : '/dev/null'])
  if (ran.exitCode === 0) return { ...plain, kind: 'same', note: '' }
  if (ran.exitCode !== 1) return { ...plain, kind: 'unknown', note: ran.stderr.trim().split('\n')[0] || 'diff failed' }
  if (hasBase && exists && await isChangedElsewhereOnly($, record, entry.key, base, entry.path)) return { ...plain, kind: 'same', note: '' }
  if (movedTop && await isCommittedAsItReads($, movedTop, entry.path)) return { ...plain, kind: 'same', note: '' }
  const note = !exists ? 'deleted' : !hasBase ? 'new' : ''
  const [added = '', removed = ''] = ran.stdout.split('\t')
  if (added === '-') return { ...plain, kind: 'changed', note: note || 'binary' }
  return { ...plain, kind: 'changed', note, added: Number(added) || 0, removed: Number(removed) || 0 }
}

// Whether a file differs from its baseline by someone else's changes alone: the text the session's last
// edit left (after/<key>, its hash) is its baseline, all of the session's changes accepted, or the one the
// review page took others' changes at (review/taken/<key>), and the file differs from that now. review.py
// takes the text now as the baseline once the page lists the files.
async function isChangedElsewhereOnly($: EngineInterface, record: string, key: string, base: string, path: string) {
  const after = (await $.fs.read(`${record}/after/${key}`).catch(() => '')).trim()
  if (!after) return false
  const taken = (await $.fs.read(`${record}/review/taken/${key}`).catch(() => '')).trim()
  const ran = await $.process.run(['shasum', '-a', '256', base, path]).catch(() => undefined)
  if (ran?.exitCode !== 0) return false
  const [baseHash, nowHash] = ran.stdout.trim().split('\n').map(line => line.split(' ')[0])
  return (baseHash === after || taken === after) && nowHash !== after
}

// Whether the file reads as its work tree's HEAD has it (deleted, where HEAD has it no more): nothing staged,
// changed, made or ignored there.
async function isCommittedAsItReads($: EngineInterface, top: string, path: string) {
  const ran = await $.process.run(['git', '-C', top, 'status', '--porcelain', '--ignored', '--', path]).catch(() => undefined)
  return ran?.exitCode === 0 && !ran.stdout.trim()
}

// The work trees of the folders the record's files are in, as git spells their tops ('' for none): asked once
// each.
const folderTops = new Map<string, string>()

// Of the record's files' work trees, those whose HEAD moved since the review last looked (review/heads.json
// keeps the HEAD it saw of each), or that it never looked at: {top: HEAD}. A commit there that took a file as it
// reads leaves it no change once the review looks again (review.py's checkpoint(), as its page lists the
// files): the row does not count it meanwhile, though its baseline is older.
async function movedHeads($: EngineInterface, record: string, paths: string[]) {
  for (const folder of new Set(paths.map(path => path.slice(0, path.lastIndexOf('/'))))) {
    if (folderTops.has(folder)) continue
    const ran = await $.process.run(['git', '-C', folder, 'rev-parse', '--show-toplevel']).catch(() => undefined)
    folderTops.set(folder, ran?.exitCode === 0 ? ran.stdout.trim() : '')
  }
  const seen: Record<string, string> = JSON.parse(await $.fs.read(`${record}/review/heads.json`).catch(() => '') || '{}')
  const moved = new Map<string, string>()
  for (const top of new Set(folderTops.values())) {
    if (!top) continue
    const head = await headOf($, top)
    if (head && head !== seen[top]) moved.set(top, head)
  }
  return moved
}

// A work tree's HEAD commit: read from .git as the scan's every 1.5 seconds can afford, else (a linked work
// tree, a ref packed) asked of git.
async function headOf($: EngineInterface, top: string) {
  const said = (await $.fs.read(`${top}/.git/HEAD`).catch(() => '')).trim()
  const ref = said.startsWith('ref: ') ? said.slice('ref: '.length) : ''
  const read = ref ? (await $.fs.read(`${top}/.git/${ref}`).catch(() => '')).trim() : said
  if (/^[0-9a-f]{40,64}$/.test(read)) return read
  const ran = await $.process.run(['git', '-C', top, 'rev-parse', 'HEAD']).catch(() => undefined)
  return ran?.exitCode === 0 ? ran.stdout.trim() : ''
}

const topOf = (path: string) => folderTops.get(path.slice(0, path.lastIndexOf('/'))) ?? ''

// The record's entries as last read, by name, with their mtime then.
const savedEntries = new Map<string, { mtimeMs: number; saved: { path: string; new: boolean } }>()

// Whether a file is one its project generates, as redpen's review.py says (its .gitattributes'
// linguist-generated, lockfiles, a generator's banner), by path, with when it said so: asked again
// after a minute, so an edited .gitattributes shows.
const generatedVerdicts = new Map<string, { isGenerated: boolean; at: number }>()
const verdictMs = 60_000

async function markGenerated($: EngineInterface, paths: string[]) {
  const now = Date.now()
  const asked = paths.filter(path => (generatedVerdicts.get(path)?.at ?? 0) < now - verdictMs)
  if (!asked.length) return
  const { home } = await places($)
  const ran = await $.process.run(['python3', `${home}/.claude/skills/redpen/code/review.py`, '--generated', ...asked])
    .catch(() => undefined)
  // Unsaid, a file counts as the work's.
  const said = new Set(ran?.exitCode === 0 ? ran.stdout.split('\n').filter(Boolean) : [])
  for (const path of asked) generatedVerdicts.set(path, { isGenerated: said.has(path), at: now })
}

// Reads the record and counts each file whose text or baseline changed since it was last counted.
async function scanOnce($: EngineInterface, force: boolean) {
  const { record } = await places($)
  const entries = await $.fs.list(`${record}/files`).catch(() => [])
  const known = new Map((await read($, files)).map(file => [file.key, file]))
  const next: EditedFile[] = []
  const saved: { key: string; path: string; isNew: boolean }[] = []
  for (const { name, mtimeMs } of entries) {
    // The hooks write each file whole under a dot name, then rename it.
    if (name.startsWith('.') || !name.endsWith('.json')) continue
    const key = name.slice(0, -'.json'.length)
    let entry = savedEntries.get(name)
    if (!entry || entry.mtimeMs !== mtimeMs) {
      entry = { mtimeMs, saved: JSON.parse(await $.fs.read(`${record}/files/${name}`)) }
      savedEntries.set(name, entry)
    }
    saved.push({ key, path: entry.saved.path, isNew: entry.saved.new })
  }
  await markGenerated($, saved.map(entry => entry.path)).catch(() => undefined)
  await markAgentRepos($, saved.map(entry => entry.path)).catch(() => undefined)
  const moved = await movedHeads($, record, saved.map(entry => entry.path)).catch(() => new Map<string, string>())
  for (const { key, path, isNew } of saved) {
    const movedTop = moved.has(topOf(path)) ? topOf(path) : ''
    // A commit counts it again: HEAD moved, or the review looked.
    const signature = `${await signatureOf($, path)} ${await signatureOf($, `${record}/base/${key}`)} ${moved.get(movedTop) ?? ''}`
    const isGenerated = generatedVerdicts.get(path)?.isGenerated ?? false
    const old = known.get(key)
    next.push(!force && old && old.signature === signature && old.isNew === isNew && old.isGenerated === isGenerated ? old :
      await counted($, record, { path, key, isNew, signature, isGenerated }, movedTop))
  }
  next.sort((a, b) => a.path.localeCompare(b.path))
  const before = JSON.stringify(await read($, files))
  if (JSON.stringify(next) !== before) await update($, files, () => next)
  const marked = Object.fromEntries(await editMarks($))
  if (JSON.stringify(marked) !== JSON.stringify(await read($, marks))) await update($, marks, () => marked)
  const written = await readOverview($, record)
  if (written !== undefined && JSON.stringify(written) !== JSON.stringify(await read($, overview))) await update($, overview, () => written)
  if (await isDescribeWaiting($, record)) void askOverview($)
  if (await isCommitAsked($, record)) void draftCommit($)
  for (const review of await gitCommitAsks($, record)) void draftCommit($, review)
}

// The page's ask for commit messages (review/commit-ask.json), by its signature as last seen.
let commitAskSignature = ''

// Whether the page's Commit asked for commit messages since the last look.
async function isCommitAsked($: EngineInterface, record: string) {
  const place = `${record}/review/commit-ask.json`
  if (!await $.fs.exists(place)) return false
  const signature = await signatureOf($, place)
  if (signature === commitAskSignature) return false
  commitAskSignature = signature
  return true
}

// The git reviews this session ran whose page's Commit asked for commit messages, as review.py names them
// in the record (review/git-commit-asks.json, {review: when asked}): each one asked since the last look.
let gitAsksSignature = ''
const gitAsksSeen = new Map<string, string>()

async function gitCommitAsks($: EngineInterface, record: string): Promise<string[]> {
  const place = `${record}/review/git-commit-asks.json`
  if (!await $.fs.exists(place)) return []
  const signature = await signatureOf($, place)
  if (signature === gitAsksSignature) return []
  gitAsksSignature = signature
  const asked: Record<string, string> = JSON.parse(await $.fs.read(place).catch(() => '{}') || '{}')
  return Object.entries(asked).filter(([review, time]) => gitAsksSeen.get(review) !== time).map(([review, time]) => {
    gitAsksSeen.set(review, time)
    return review
  })
}

// The page's Commit asked for commit messages: a fork of the session drafts them, by the question review.py
// prints while the ask waits (--ask-commit), and review.py keeps them for the page (--commit-message);
// nothing in the chat. With none (the fork failed, or its answer was refused), review.py hears why
// (--commit-message-failed), so the page stops waiting and says so: the user writes the message there.
// review: a git review this session ran, whose ask it drafts so, by that review's name; else its own.
async function draftCommit($: EngineInterface, review?: string) {
  const { home } = await places($)
  const script = `${home}/.claude/skills/redpen/code/review.py`
  const session = review ?? await $.session.id()
  const ran = await $.process.run(['python3', script, '--ask-commit', '--session', session]).catch(() => undefined)
  const question = ran?.exitCode === 0 ? ran.stdout.trim() : ''
  if (!question) return
  await trace($, 'drafting the commit message')
  const reply = await $.model.fork({ prompt: question }).catch(error => String(error))
  if (typeof reply === 'string' || !reply.isAnswered) {
    const why = typeof reply === 'string' ? reply : reply.reason
    await trace($, `no commit message: ${why}`)
    await $.process.run(['python3', script, '--commit-message-failed', why, '--session', session]).catch(() => undefined)
    $.ui.log(`redpen could not draft the commit message (${why}): write it on the page.`)
    return
  }
  const answer = reply.text.slice(reply.text.indexOf('{'), reply.text.lastIndexOf('}') + 1)
  const kept = await $.process.run(['python3', script, '--commit-message', '--session', session], { stdin: answer })
    .catch(error => ({ exitCode: -1, stdout: '', stderr: String(error) }))
  if (kept.exitCode === 0) return trace($, 'commit message drafted')
  const refusal = kept.stderr.trim() || 'review.py --commit-message failed'
  await trace($, `commit message refused: ${refusal}`)
  await $.process.run(['python3', script, '--commit-message-failed', `its draft was refused: ${refusal}`, '--session', session])
    .catch(() => undefined)
}

// Whether the page's Describe waits among its comments, read again when their file changed: it would go to
// Claude with the next message, and the question Review asks answers it now instead.
let commentsSignature = ''
async function isDescribeWaiting($: EngineInterface, record: string) {
  const place = `${record}/review/comments.json`
  const signature = await signatureOf($, place)
  if (signature === commentsSignature) return false
  commentsSignature = signature
  try {
    const comments: unknown = JSON.parse(await $.fs.read(place))
    return Array.isArray(comments) && comments.some(comment => comment?.describe === true)
  } catch {
    return false
  }
}

// The record's overview (review/outline.json) as the row uses it, read again when its file changed;
// undefined while it has not.
let overviewSignature = ''
async function readOverview($: EngineInterface, record: string): Promise<Overview | null | undefined> {
  const place = `${record}/review/outline.json`
  const signature = await signatureOf($, place)
  if (signature === overviewSignature) return undefined
  overviewSignature = signature
  if (signature === '-') return null
  try {
    const written = JSON.parse(await $.fs.read(place))
    return {
      time: String(written.time ?? ''),
      items: (written.items ?? []).map((item: { title?: string; blocks?: { key?: string }[] }) =>
        ({ title: item.title ?? '', keys: [...new Set((item.blocks ?? []).map(block => block.key ?? ''))] })),
    }
  } catch {
    return null
  }
}

let scanning: Promise<void> | undefined
let isAskedAgain = false

// A scan asked for while one runs runs again after it.
function scan($: EngineInterface, force = false): Promise<void> {
  if (scanning) {
    isAskedAgain = true
    return scanning
  }
  scanning = (async () => {
    try {
      do {
        isAskedAgain = false
        await scanOnce($, force)
      } while (isAskedAgain)
    } finally {
      scanning = undefined
    }
  })()
  return scanning
}

// Comments made on the review page while no command of Claude's waits for them (review.py --wait) reach
// the session without a message of yours: review.py marks the last one in the record's
// review/unwatched-comment, and while the session is idle, or a beat after its turn ends, the mod submits a
// prompt that says how many; review.py's prompt hook hands them over with it, as with a message you type.
// Each beat, review/mod-watcher says the mod runs and whether a turn does: the page says where a comment
// goes by it. Whether the main loop runs a turn, or the mod is sending; the mark as last sent on.
let isBusy = false
let isSending = false
let sentMark = ''

async function beat($: EngineInterface) {
  const { record, home } = await places($)
  if (!(await $.fs.exists(record))) return
  await $.fs.write(`${record}/review/mod-watcher`, isBusy || isSending ? 'busy' : 'idle')
  const mark = await signatureOf($, `${record}/review/unwatched-comment`)
  if (isBusy || isSending || mark === sentMark) return
  sentMark = mark
  isSending = true
  try {
    const ran = await $.process.run(['python3', `${home}/.claude/skills/redpen/code/review.py`, '--count-comments',
      '--session', await $.session.id()]).catch(() => undefined)
    // None, when a message typed meanwhile took them.
    const count = Number(ran?.stdout.trim()) || 0
    if (!count) return
    const sent = await $.prompt.submit({ text: `${count} new comment${count === 1 ? '' : 's'} on the review page.` })
    if (sent.drop !== undefined) $.ui.toast(`redpen: the comments go with your next message (${sent.drop})`)
  } finally {
    isSending = false
  }
}

// The desktop's Browser pane and the view of its side panes, as /mcp lists them.
const browserServer = 'Claude Browser'
const viewServer = 'ccd_view'

// The JSON object an MCP result's text opens with; the Browser pane's tools follow it with a sentence.
function openingJson(result: McpToolResult | undefined): Record<string, unknown> | undefined {
  const text = result?.content.map(block => block.text ?? '').join('') ?? ''
  try {
    return JSON.parse(text.slice(0, text.lastIndexOf('}') + 1))
  } catch {
    return undefined
  }
}

// Opens the review that shows this session's work (current()), the whole review (Accept and Reject,
// history, comments on any line), in the desktop's Browser pane: in the tab it opened there before while
// that tab is open, whichever of the session's reviews it held, else in a new one. From the terminal, or with no Browser pane to reach, in the default
// browser. Given a file, at that file: the page opens what a link into it names, #<path>. of: the files
// the review is to show, which say which review it is.
// isAsking: false where the page opens by itself, at a turn's end: Claude is asked for an overview only
// when you open the review, not after every turn that edits.
async function openRedpen($: EngineInterface, surface: string, path?: string, isAsking = true, of?: string[]) {
  await showRedpen($, surface, path, of).catch(error => trace($, `the page did not open: ${error}`))
  if (isAsking) void askOverview($)
}

// The files of the work with changes pending in the session's own review, by their paths: the ones a review
// opened from the row or the pane is to show.
async function changedPaths($: EngineInterface) {
  return sortedFiles(await read($, files), (await places($)).home).changed.map(file => file.path)
}

type Current = { url: string; isOwn: boolean; title: string }

// The review that shows the session's work now, as review.py --current says: the git review the session
// made last (review.py --git) if it holds the files given, in its work tree and its scope (with none
// given: if it was made after the session's last edit), else the session's own. The script starts the
// server too. None, said in the transcript, where it did not run.
async function current($: EngineInterface, of: string[]): Promise<Current | undefined> {
  const { home } = await places($)
  // Why the script did not run, where it did not: the engine's word for it (it stops one that runs long).
  let why = ''
  const ran = await $.process.run(['python3', `${home}/.claude/skills/redpen/code/review.py`,
    '--session', await $.session.id(), '--current', ...of]).catch(error => {
    why = String(error)
    return undefined
  })
  const lines = (ran?.stdout ?? '').trim().split('\n')
  const url = lines.pop() ?? ''
  if (!url.startsWith('http://')) {
    $.ui.log(`redpen did not start: ${ran?.stderr.trim() || why || 'its script did not run'}`)
    return undefined
  }
  let said: { isOwn?: boolean; title?: string } = {}
  try {
    said = JSON.parse(lines.pop() || '{}')
  } catch {
    // A script of before --current says the URL alone: the session's own review.
  }
  return { url, isOwn: said.isOwn !== false, title: said.title ?? '' }
}



// What the last asks for an overview and openings of the page did, a line for each step, in the record's
// review/ask.log: a failure there says why, never silently. Lines are written one after another, so an ask
// and an opening that run at once lose none.
let tracing: Promise<void> = Promise.resolve()

function trace($: EngineInterface, line: string) {
  const stamped = `${new Date().toISOString()} ${line}`
  tracing = tracing.then(async () => {
    const place = `${(await places($)).record}/review/ask.log`
    const was = await $.fs.read(place).catch(() => '')
    const lines = [...String(was).split('\n').filter(Boolean), stamped].slice(-40)
    await $.fs.write(place, `${lines.join('\n')}\n`).catch(() => undefined)
  }).catch(() => undefined)
  return tracing
}

// Calls a tool of the desktop's Browser pane or view server, and traces what it answered: a page that opened
// out of sight says in ask.log which step did not take.
// What the row above the prompt last was, by surface: traced as it changes (shown, and of what, or hidden,
// and why), so a row that did not show can be told from one the surface did not draw.
const rowSaid = new Map<string, string>()

function traceRow($: EngineInterface, surface: string, said: string) {
  if (rowSaid.get(surface) === said) return
  rowSaid.set(surface, said)
  void trace($, `the row on ${surface}: ${said}`)
}

async function tracedCall($: EngineInterface, server: string, tool: string, args: Record<string, unknown>) {
  const result = await $.mcp.call(server, tool, args).catch(async error => {
    await trace($, `${tool} threw: ${error}`)
    return undefined
  })
  if (result) {
    const said = result.content.map(block => block.text ?? '').join('').replace(/\s+/g, ' ').slice(0, 160)
    await trace($, `${tool} ${result.isError ? 'failed' : 'answered'}: ${said}`)
  }
  return result
}

// The review opened with changes no overview covers: Claude is asked for one by a question over the
// session's own conversation (a fork with no tools), so nothing shows in the chat and no turn starts.
// review.py says whether one is needed (none while an ask waits for its answer), logs the ask as handed
// over, so the page shows that Claude writes it, and prints the question, the changes numbered in it. The
// answer goes to review.py --outline; one it refuses is asked again once, with the refusal.
async function askOverview($: EngineInterface) {
  const { home } = await places($)
  const script = `${home}/.claude/skills/redpen/code/review.py`
  const session = await $.session.id()
  await trace($, 'asking review.py --ask-overview')
  const ran = await $.process.run(['python3', script, '--ask-overview', '--session', session]).catch(async error => {
    await trace($, `review.py did not run: ${error}`)
    $.ui.log(`redpen could not ask for the overview: ${error}`)
    return undefined
  })
  if (!ran) return
  const said = ran.stderr.trim().split('\n').pop()
  await trace($, `review.py exited ${ran.exitCode}: ${ran.stdout.trim() ? 'an ask' : 'none needed'}${said ? ` (${said})` : ''}`)
  const question = ran.exitCode === 0 ? ran.stdout.trim() : ''
  if (!question) return
  let prompt = question
  for (const isLast of [false, true]) {
    const reply = await $.model.fork({ prompt }).catch(error => String(error))
    if (typeof reply === 'string' || !reply.isAnswered) return failedOverview($, script, session, typeof reply === 'string' ? reply : reply.reason)
    // The JSON, whatever words or fence came around it.
    const answer = reply.text.slice(reply.text.indexOf('{'), reply.text.lastIndexOf('}') + 1)
    const kept = await $.process.run(['python3', script, '--outline', session], { stdin: answer })
      .catch(error => ({ exitCode: -1, stdout: '', stderr: String(error) }))
    if (kept.exitCode === 0) {
      await trace($, 'overview written')
      $.ui.toast('redpen: the overview is written.')
      return
    }
    const refusal = kept.stderr.trim() || 'review.py --outline failed'
    if (isLast) return failedOverview($, script, session, refusal)
    await trace($, `overview refused, asked again: ${refusal}`)
    prompt = `${question}\n\nYour answer was refused: ${refusal}\nIt was:\n${answer}\nAnswer again, with the JSON alone.`
  }
}

// The question brought no overview: the ask waits no more, so Review or Describe can ask again.
async function failedOverview($: EngineInterface, script: string, session: string, why: string) {
  await trace($, `no overview: ${why}`)
  await $.process.run(['python3', script, '--drop-ask', '--session', session]).catch(() => undefined)
  $.ui.log(`redpen could not get the overview: ${why}`)
}

async function showRedpen($: EngineInterface, surface: string, path?: string, of?: string[], found?: Current) {
  const review = found ?? await current($, of ?? (path ? [path] : await changedPaths($)))
  if (!review) return
  const { url } = review
  // Asked of all that is pending, from the row: which review that is, is the row's to know (its Accept all).
  if (!found && !of && !path) await update($, made, () => review.isOwn ? null : { url, title: review.title })
  if (!review.isOwn) await trace($, `the review that shows it is the git review the session made: ${review.title}`)
  const linked = path ? `${url}#${path.split('/').map(encodeURIComponent).join('/')}` : url
  await trace($, `opening the page on the ${surface}`)
  const browser = surface === 'desktop' ? await $.mcp.connect(browserServer).catch(() => undefined) : undefined
  if (!browser?.isConnected) {
    if (surface === 'desktop') await trace($, 'no Browser pane to reach: opened in the default browser')
    await $.process.run(['/usr/bin/open', linked])
    return
  }
  const call = (tool: string, args: Record<string, unknown>) => tracedCall($, browser.server, tool, args)
  const tab = await read($, redpenTab)
  const tabs = (openingJson(await call('tabs_context', {}))?.tabs ?? []) as { tabId: string; origin?: string }[]
  // The tab it opened before, while that is open: with this review in it, or another of the session's (its
  // own, a git review it made), which gives its tab to this one: one tab of redpen's, not one a review.
  // A tab taken to another site since (the session's own navigate, say, to a page it was checking) is
  // redpen's no more: fronting it would show that site, and going back would take it from its new use.
  const isKept = tabs.some(open => open.tabId === tab.id && (!open.origin || open.origin === new URL(url).origin))
  const isOpen = isKept && tab.url === url
  let shown = isOpen ? await call('tabs_select', { tabId: tab.id })
    : isKept ? await call('navigate', { url: linked, tabId: tab.id }) : undefined
  const isMoved = isKept && !isOpen && Boolean(shown) && !shown?.isError
  if (isMoved) await call('tabs_select', { tabId: tab.id })
  if (!isOpen && !isMoved) shown = await call('preview_start', { url: linked })
  // In the tab open already, a new link is the same page's: it opens the file where the page stands.
  if (isOpen && path && shown && !shown.isError) await call('navigate', { url: linked, tabId: tab.id })
  if (!shown || shown.isError) {
    await $.process.run(['/usr/bin/open', linked])
    $.ui.toast('The Browser pane did not open it; it is open in your browser.')
    return
  }
  if (!isOpen) await update($, redpenTab, () => ({ id: isMoved ? tab.id : String(openingJson(shown)?.tabId ?? ''), url }))
  // The page opens behind whatever the side shows.
  await showPane($)
}

// Brings the desktop's Browser pane to the front, by the app's own view server: what a tool opens there
// opens behind whatever the side shows, or with the side shut.
async function showPane($: EngineInterface) {
  const view = await $.mcp.connect(viewServer).catch(() => undefined)
  if (view?.isConnected) await tracedCall($, view.server, 'show_pane', { pane: 'preview' })
  else await trace($, 'no view server to reach: the pane was not brought to the front')
}

// The agents' own files (Claude's, Codex's and OpenCode's settings, skills, mods and memory, the desktop app's
// side-session notes) and temporary ones stand apart from the work's: the pane folds them until asked for,
// and the row above the prompt leaves them out. One in an agent's folder in a git work tree of its own, a
// skill kept in its repository say, is the work's, as review.py's is_other() has it.
const isOther = (file: EditedFile, home: string) =>
  isInAgentHome(file.path, home) ? !agentRepos.get(file.path.slice(0, file.path.lastIndexOf('/'))) :
    file.path.startsWith(`${home}/Library/Application Support/Claude/`) || /^\/(private\/)?(tmp|var\/folders)\//.test(file.path)

// Whether a path is in an agent's own folder, Claude Code's, Codex's or OpenCode's, as review.py's agent_homes has it.
const isInAgentHome = (path: string, home: string) =>
  ['.claude', '.codex', '.config/opencode'].some(folder => path.startsWith(`${home}/${folder}/`))

// Of the folders in the agents' own the record's files are in, whether each is in a git work tree: asked
// once each.
const agentRepos = new Map<string, boolean>()

async function markAgentRepos($: EngineInterface, paths: string[]) {
  const { home } = await places($)
  for (const path of paths) {
    const folder = path.slice(0, path.lastIndexOf('/'))
    if (!isInAgentHome(path, home) || agentRepos.has(folder)) continue
    const ran = await $.process.run(['git', '-C', folder, 'rev-parse', '--show-toplevel']).catch(() => undefined)
    agentRepos.set(folder, ran?.exitCode === 0)
  }
}

// The work's files and those of them changed, as the pane's head and the row above the prompt count
// them: not Claude's own, nor those the project generates.
const sortedFiles = (list: EditedFile[], home: string) => {
  const work = list.filter(file => !isOther(file, home) && !file.isGenerated)
  return { work, changed: work.filter(file => file.kind === 'changed') }
}

// The record's marks of the session's own edits, by key, with when each was written: the recorder
// rewrites after/<key> at each edit of the session's to the file, its shell commands' too.
async function editMarks($: EngineInterface) {
  const { record } = await places($)
  const listed = await $.fs.list(`${record}/after`).catch(() => [])
  return new Map(listed.filter(({ name }) => !name.startsWith('.')).map(({ name, mtimeMs }) => [name, mtimeMs]))
}

// What the row says is new since you looked: the overview's item that covers the newest edit, where it was
// written after that file's latest edit, else that file's name; and how many of the new files it leaves
// out. Nothing new: the count of the files changed.
function newest(fresh: EditedFile[], changed: EditedFile[], now: Record<string, number>, written: Overview | null) {
  const nameOf = (file: EditedFile) => file.path.split('/').pop() ?? file.path
  if (!fresh.length) return { title: `${changed.length} file${changed.length === 1 ? '' : 's'} changed`, rest: 0 }
  const latest = [...fresh].sort((a, b) => (now[b.key] ?? 0) - (now[a.key] ?? 0))[0]!
  const writtenMs = written ? Date.parse(written.time) || 0 : 0
  const describes = (file: EditedFile, keys: string[]) => keys.includes(file.key) && (now[file.key] ?? Infinity) <= writtenMs
  const item = written?.items.find(candidate => describes(latest, candidate.keys))
  if (!item) return { title: nameOf(latest), rest: fresh.length - 1 }
  return { title: item.title, rest: fresh.filter(file => !describes(file, item.keys)).length }
}

// The row's rubber stamp: everything pending accepted at once, by review.py, through the server, as one
// History line; its Undo is on the page.
async function acceptAll($: EngineInterface) {
  const { home } = await places($)
  const ran = await $.process.run(['python3', `${home}/.claude/skills/redpen/code/review.py`, '--accept-all',
    '--session', await $.session.id()]).catch(() => undefined)
  const said = (ran?.exitCode === 0 ? ran.stdout : ran?.stderr ?? '').trim().split('\n').pop() || 'review.py did not run'
  if (ran?.exitCode === 0) $.ui.toast(`redpen: ${said} Undo is in the page's History.`)
  else $.ui.log(`redpen: not accepted: ${said}`)
  await scan($, true)
}

// You looked: what the session edited so far is no longer new, and the row is closed or open.
async function look($: EngineInterface, isClosing: boolean) {
  const now = await read($, marks)
  await update($, lookedMarks, () => now)
  await update($, isRowClosed, () => isClosing)
}

// The marks as the main loop's turn found them, whether the turn used the Browser pane itself, and whether
// it made a git review (ran review.py --git).
let marksAtStart: Map<string, number> | undefined
let isBrowserUsed = false
let isReviewMade = false
// A shell command that makes or refreshes a git review of the session's.
// The band's row: "redpen" as a small, muted header over the title, whose first letter it lines up with,
// and the title, wrapping rather than cut, with the count of the other files changed
// and the buttons beside it.
function headed(ui: ReturnType<EngineInterface['ui']['resolve']>, title: string, rest: number, buttons: unknown[]) {
  const { Box, Text } = ui
  return (
    <Box flexDirection="column" width="100%">
      <Box key="head">
        <Text size="caption" weight="medium" dimColor>redpen</Text>
      </Box>
      <Box key="row" flexDirection="row" gap={1} alignItems="center" width="100%">
        <Box key="what" flexDirection="row" gap={1} flexGrow={1} flexShrink={1} minWidth={0}>
          <Box key="title" flexShrink={1} minWidth={0}>
            <Text wrap="wrap">{title}</Text>
          </Box>
          {rest > 0 && <Box key="more"><Text dimColor>{`+${rest}`}</Text></Box>}
        </Box>
        {buttons}
      </Box>
    </Box>
  )
}

const makesReview = /\breview\.py\b[^|;&\n]*\s--git\b/
// A turn's end would have opened the review, but no window of the desktop app showed the session (a side
// session another one started, say): it opens when one first does. And one that used the Browser pane itself
// would have brought the pane forward: it comes forward then.
let isOpenOwed = false
let isPaneOwed = false
// What the owed review is to show, as the turn's end had it: the files the turn edited, none where the
// turn made a git review and edited nothing. The review that shows them is asked for anew as it opens.
let owedFiles: string[] = []

// The turn edited a file of the work that still differs from its baseline: Claude is asked for the
// overview, by the question Review asks (nothing in the chat), and the review opens in the desktop app:
// the one that shows what the turn edited, the git review the session made if that holds those files,
// else its own (current()). A turn that made a git review and edited nothing the recorder saw opens that
// review. A turn that used the Browser pane itself keeps what it showed there (a git review it made,
// say): the pane comes forward with that, as what a tool opens there may open out of sight. With no
// window of the app on the session, either waits till one is.
async function endedEditing($: EngineInterface, before: Map<string, number>, isPaneUsed: boolean, hasMadeReview: boolean) {
  const edited = new Set([...await editMarks($)].filter(([key, mtimeMs]) => before.get(key) !== mtimeMs).map(([key]) => key))
  if (!edited.size && !hasMadeReview) return
  if (edited.size) await scan($)
  const { changed } = sortedFiles(await read($, files), (await places($)).home)
  const mine = changed.filter(file => edited.has(file.key)).map(file => file.path)
  if (!mine.length && !hasMadeReview) return
  if (mine.length) void askOverview($)
  // The git review the session made, where it is the one to look in: the row's, while the session's own
  // review has nothing pending.
  const found = await current($, mine)
  await update($, made, () => found && !found.isOwn ? { url: found.url, title: found.title } : null)
  await update($, isMadeClosed, () => false)
  if (!mine.length && found?.isOwn !== false) return
  const surfaces = await $.session.surfaces()
  const drawn = `the session draws on: ${surfaces.join(', ') || 'nothing'}`
  const turn = `a turn that ${mine.length ? 'edited the work' : 'made a git review'} ended`
  if (isPaneUsed) {
    await trace($, `${turn}; it used the Browser pane, which comes forward as it is; ${drawn}`)
    isOpenOwed = false
    if (surfaces.includes('desktop')) await showPane($)
    else isPaneOwed = true
    return
  }
  await trace($, `${turn}; ${drawn}`)
  isPaneOwed = false
  if (surfaces.includes('desktop')) await showRedpen($, 'desktop', undefined, mine, found).catch(error => trace($, `the page did not open: ${error}`))
  else {
    isOpenOwed = true
    owedFiles = mine
  }
}

// The mod's own code as this session loaded it, by its file's signature: a session keeps the code it
// loaded till it loads the plugins again, however the file changes, so one open for days runs an old mod
// and misses what the mod does since. Said once, in the transcript, as a turn of the session ends.
let loadedCode: string | undefined
let isOldCodeSaid = false

async function codeSignature($: EngineInterface) {
  return signatureOf($, `${(await places($)).home}/.claude/skills/redpen/code/mod/hooks/register.tsx`)
}

async function sayIfCodeIsOld($: EngineInterface) {
  if (isOldCodeSaid || !loadedCode || loadedCode === '-' || await codeSignature($) === loadedCode) return
  isOldCodeSaid = true
  $.ui.log("redpen's mod changed since this session loaded it: /reload-plugins loads the new one.")
}

// A window of the desktop app came to the session after a turn's end owed it the review: it opens, the one
// that shows what that turn edited, while the work has changes you have not looked at since (the row's
// Review or × elsewhere, say, saw them); the git review a turn made and edited nothing beside, as it is.
async function openOwed($: EngineInterface) {
  isOpenOwed = false
  const of = owedFiles
  owedFiles = []
  if (!of.length) return openRedpen($, 'desktop', undefined, false, [])
  await scan($)
  const { changed } = sortedFiles(await read($, files), (await places($)).home)
  const now: Record<string, number> = await read($, marks)
  const looked: Record<string, number> = (await read($, lookedMarks)) ?? now
  if (changed.some(file => now[file.key] !== undefined && now[file.key] !== looked[file.key])) {
    await openRedpen($, 'desktop', undefined, false, of)
  }
}

// A review the session made before this start (a resume, a reload; a PR's review, made while the mod
// counted git reviews alone): its row, as the end of the turn that made it would have set. Asked only of a
// session with a record, while the row has no review.
async function madeBefore($: EngineInterface) {
  if ((await read($, made)) || !(await $.fs.exists((await places($)).record))) return
  const found = await current($, [])
  if (found && !found.isOwn) await update($, made, () => ({ url: found.url, title: found.title }))
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({ name: 'edits', description: 'Show the files this session edited, and open their review in redpen' })
    loadedCode = await codeSignature($)
    isOldCodeSaid = false
    await scan($, true)
    // What the session edited before this start (a resume, a reload) is not new.
    if ((await read($, lookedMarks)) === null) {
      const now = await read($, marks)
      await update($, lookedMarks, () => now)
    }
    void madeBefore($).catch(() => undefined)
    $.clock.every(1500, () => void scan($))
    // Comments left waiting before this start go with the next message, as they would have.
    sentMark = await signatureOf($, `${(await places($)).record}/review/unwatched-comment`)
    $.clock.every(1500, () => void beat($).catch(() => undefined))
    return started
  })

  on('command.run', { command: 'edits' }, async $ => {
    await $.ui.open({ id: paneId, title: 'redpen' })
    void scan($)
    return { text: 'redpen pane opened.' }
  })

  // A turn of the session's own that edited the work's files opens the review as it ends, as Open
  // review does; one that showed something in the Browser pane itself brings the pane forward with that
  // instead; an interrupted one, or one that failed, leaves it to the row above the prompt. While the main loop's turn runs, comments
  // made on the page wait for its end (beat()).
  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      isBusy = true
      marksAtStart = await editMarks($)
      isBrowserUsed = false
      isReviewMade = false
    }
    return next(e)
  })

  on('tool.call', { tool: /^mcp__Claude_Browser__/ }, ($, e, next) => {
    isBrowserUsed = true
    return next(e)
  })

  on('tool.call', { tool: 'Bash' }, ($, e, next) => {
    if (e.agentId === undefined && makesReview.test(String((e as { command?: unknown }).command ?? ''))) isReviewMade = true
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const ended = await next(e)
    if (e.agentId === undefined) isBusy = false
    if (e.agentId === undefined) void sayIfCodeIsOld($).catch(() => undefined)
    const before = e.agentId === undefined ? marksAtStart : undefined
    if (!before) return ended
    marksAtStart = undefined
    if (e.reason === 'answer') void endedEditing($, before, isBrowserUsed, isReviewMade).catch(() => undefined)
    return ended
  })

  on('session.attach', { surface: 'desktop' }, async ($, e, next) => {
    const attached = await next(e)
    if (isOpenOwed) void openOwed($).catch(() => undefined)
    else if (isPaneOwed) {
      isPaneOwed = false
      void showPane($).catch(() => undefined)
    }
    return attached
  })

  // A row above the prompt while the session's work has changes, under a quiet redpen header: what is new
  // since you last looked (or the count of the files changed), the way to the review, which leaves the side
  // of the window to the page, and ×. What it says takes the room the band has left (the row is as wide as
  // the band), so the buttons stand at the band's trailing end whatever the title's length: a short title
  // leaves them there, a long one wraps before them onto a second line. Review leads, as the surface marks
  // its main button. Closed, it stays away until the session edits a file of the work again. A phone has
  // no page to open.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.surface === 'mobile') return next(e)
    if (e.props.hasSurvey) {
      traceRow($, e.surface, 'hidden: a survey has the band')
      return next(e)
    }
    const { changed } = sortedFiles(await read($, files), (await places($)).home)
    if (!changed.length) {
      // Nothing pending in the session's own review, and a git review it made shows its work: that one's row.
      const shown: { url: string; title: string } | null = await read($, made)
      if (!shown || await read($, isMadeClosed)) {
        traceRow($, e.surface, shown ? 'hidden: the git review\'s row was closed with ×' : 'hidden: no file of the work has a change to review (committed, or none)')
        return next(e)
      }
      traceRow($, e.surface, `shown: the git review ${shown.title || ''}`.trim())
      const { Button } = $.ui.resolve(e)
      const opened = (surface: string) => showRedpen($, surface, undefined, [], { ...shown, isOwn: false })
        .catch(error => trace($, `the page did not open: ${error}`))
      return headed($.ui.resolve(e), shown.title || 'git review', 0, [
        <Button key="redpen" label="Review" variant="primary" onPress={press => void opened(press.surface)} />,
        <Button key="close" label="×" plain role="dismiss" onPress={() => void update($, isMadeClosed, () => true)} />,
      ])
    }
    const now: Record<string, number> = await read($, marks)
    const looked: Record<string, number> = (await read($, lookedMarks)) ?? now
    const fresh = changed.filter(file => now[file.key] !== undefined && now[file.key] !== looked[file.key])
    if ((await read($, isRowClosed)) && !fresh.length) {
      traceRow($, e.surface, `hidden: closed with ×, nothing edited since (${changed.length} changed)`)
      return next(e)
    }
    const { title, rest } = newest(fresh, changed, now, await read($, overview))
    traceRow($, e.surface, `shown: ${title}`)
    const { Button } = $.ui.resolve(e)
    return headed($.ui.resolve(e), title, rest, [
      <Button key="redpen" label="Review" variant="primary" onPress={press => void look($, false).then(() => openRedpen($, press.surface))} />,
      // Accept all accepts in the session's own review: not offered while Review leads to a git review it made.
      !(await read($, made)) && <Button key="acceptAll" label="Accept all" dimColor onPress={() => void acceptAll($)} />,
      <Button key="close" label="×" plain role="dismiss" onPress={() => void look($, true)} />,
    ])
  })

  on('ui.render', { component: 'Pane', requestId: paneId }, async ($, e) => {
    if (e.surface === 'mobile') {
      const { Text } = $.ui.resolve(e)
      return <Text dimColor>redpen shows on the desktop and in the terminal.</Text>
    }
    const { Box, Text, Button } = $.ui.resolve(e)
    const { cwd, home } = await places($)
    const list = await read($, files)
    const showsOthers = await read($, areOthersOpen)
    const isListed = (file: EditedFile) => file.kind !== 'same'
    const { work, changed } = sortedFiles(list, home)
    // Generated files are listed after the work's, said so, and not counted.
    const generated = list.filter(file => !isOther(file, home) && file.isGenerated && isListed(file))
    const others = list.filter(file => isOther(file, home) && isListed(file))
    const shown = (path: string) => path.startsWith(`${cwd}/`) ? path.slice(cwd.length + 1) :
      path.startsWith(`${home}/`) ? `~${path.slice(home.length)}` : path

    const fileRow = (file: EditedFile) => {
      if (file.kind === 'unknown') return <Text key={`file:${file.path}`} dimColor>{`${shown(file.path)}: ${file.note}`}</Text>
      const name = file.path.split('/').pop() ?? file.path
      const dir = shown(file.path).slice(0, -name.length).replace(/\/$/, '')
      return (
        <Box flexDirection="row" gap={1} flexWrap="wrap" alignItems="center" key={`file:${file.path}`}>
          <Button key={`open:${file.path}`} plain label={name} onPress={press => void look($, false).then(() => openRedpen($, press.surface, file.path))} />
          <Text color="diffAdded">{`+${file.added}`}</Text>
          <Text color="diffRemoved">{`−${file.removed}`}</Text>
          {file.note ? <Text dimColor>{file.note}</Text> : undefined}
          {file.isGenerated ? <Text dimColor>generated</Text> : undefined}
          {dir ? <Text dimColor>{dir}</Text> : undefined}
        </Box>
      )
    }

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="row" gap={1} alignItems="center">
          <Text dimColor>
            {work.length ? `${changed.length} of ${work.length} files changed` : 'No edits in this session yet.'}
          </Text>
          {list.length > 0 &&
            <Button key="redpen" label="Open review" onPress={press => void look($, false).then(() => openRedpen($, press.surface))} />}
        </Box>
        <Box flexDirection="column">
          {work.filter(isListed).map(fileRow)}
          {generated.map(fileRow)}
        </Box>
        {others.length > 0 &&
          <Button key="others" plain onPress={() => update($, areOthersOpen, now => !now)}
            label={`${showsOthers ? '▾' : '▸'} ${others.length} other file${others.length > 1 ? 's' : ''}: Claude's own and temporary`} />}
        {showsOthers && <Box flexDirection="column">{others.map(fileRow)}</Box>}
      </Box>
    )
  })
}
