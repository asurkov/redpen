# redpen

Review of what a coding agent changed, change by change: accept, reject, revise, comment, with the
comments handed back to the agent. Written for Claude Code and packaged as its skill (`SKILL.md`), kept in
`~/.claude/skills/redpen`; [what ties it to Claude Code](#what-is-tied-to-claude-code) is below. `code/`
runs in Codex too, with its own skill and hooks in `codex/` ([code/ in Codex](#code-in-codex)), and in
OpenCode, with its own skill and plugin in `opencode/` ([code/ in OpenCode](#code-in-opencode)).

| Part | What it reviews | Where |
|---|---|---|
| `code/` | the file edits of an agent's session | a local page, shown in the Claude desktop app's Browser pane, Codex's in-app browser or, from OpenCode, your browser; Cursor |
| `prose/` | `/docdiff`, a skill of its own: a repo's doc changes, a PR's or the Google Docs', opened on `code/`'s page | the review page |

`base/` is what the page stands on: the server (127.0.0.1:7878), with an index of every review, the
channel that hands a page's comments to the agent, the diff of rendered Markdown, which the review page
shows a `.md` file with, ReSpec's render, GitHub's client, and the colours all the pages have.

## What is tied to Claude Code

The review is not. `code/` reviews a record of plain files (for each edited file, its path and its text
before the session's first edit). The ends are:

- **What records the changes:** `recorder.py`, a Claude Code or Codex hook on its edit tools (Codex's
  `apply_patch`), and on its shell commands for what they change in a git work tree; in OpenCode its
  plugin runs it around the same tools.
- **How a comment reaches the agent:** `review.py --wait`, a command the skill has Claude keep waiting: a
  comment is handed over as it is made; else `review.py --prompt-hook`, a Claude Code or Codex hook, with
  the user's next message, or in Claude Code with the mod's own prompt, and in OpenCode with the plugin's,
  sent while the session is idle or as its turn ends.
- **Where the state is kept:** `~/.redpen/code/<session>/`, under Claude Code's or OpenCode's session id or
  Codex's thread id.

`review.py --git` needs neither end to show a page: it reviews a git work tree against a commit, whoever
changed the files (`~/.redpen/code/git-<…>/`).

Codex's ends are written ([code/ in Codex](#code-in-codex)), and OpenCode's
([code/ in OpenCode](#code-in-opencode)). For another agent they have to be: a hook
that saves a file's text before the agent's first edit to it, and a way to hand the agent a comment:
`review.py --wait` prints them for any agent that can keep a command running.

## code/

| File | What |
|---|---|
| `recorder.py` | the hook that records a session's edits, and what its shell commands change in a git work tree: each file's baseline, in `~/.redpen/code/<session>/`; it deletes the records idle for 30 days (`prune`) |
| `review.py` | answers the review page's requests (`/code/…` on the server), hands the page's comments to Claude (`--wait`, the command Claude keeps waiting, and `--prompt-hook`, the hook), puts Claude's answer under a comment (`--answer`, with `--change` a link to the change made in answer), keeps the overview Claude writes when asked (`--outline`), and says which files their projects generate (`--generated`) |
| `plugins/` | the kinds of review, each a plugin the server loads with `review.py` (`load_kinds()`): `session.py`, a session's edits as the recorder keeps them; `round.py`, a round of them a commit closed, to read; `git.py`, a git work tree's every change against a commit (`--git`). Each has a `Source` that decides what differs between kinds: whose the changes are, who comments reach, what a scope means, what follows a commit, where the newer text is |
| `page/` | the review page: `page.js` the page itself (the header, the list, the file bar, History, Commit, the overview, the keys), laid out as a patch's or as a doc's (`layPage()`: the doc page, a review of docs alone); `drawers.js` the drawer those three open in, one at a time: Overview's and History's docked at the right while the code keeps 760px beside them, else floating over the code's right side, Commit's a popover under its button; `views/` the views a file shows in, each a plug-in the page picks by how it applies to the file (`views/index.js` says what the page asks of one): the code view (the diff editor, `editor.js`), the rendered one over it (`rendered.js`'s doc, its buttons under the current change and its threads), the images, the note; `places.js` where a thread stands in its text, for every view; `unsent.js` the comments written and not sent, kept in the browser as typed; `search.js` the editor's Find widget (Cmd+F) taken over the removed lines, which it would not search; `docsearch.js` the Find of a doc shown rendered, the page's own; `strip.js` the strip beside the code, and beside a doc shown rendered, the changes' marks and the part on screen; `forges.js` the places a review's threads come from and its drafts go to (GitHub, Gerrit, Google Docs), each a plug-in of the one thread box: its name, how its authors are called and, of a forge, what it calls a change, whether drafts are pushed to it and what Resolve does there, so that no other file asks for one by name; `ui.js` the small pieces they share (a menu under a button, the clipboard) |
| `find_session.py` | finds a Claude desktop session by an alias (kept in `~/.claude/session-aliases.json` by `--alias`, the `/alias` command's) or by the title its sidebar shows and prints its ids, the current one and those before each `/clear`, with which of them hold recorded edits: what `/redpen @title` opens another session's review by. It reads the app's own session files (`~/Library/Application Support/Claude/claude-code-sessions/`), an undocumented format |
| `cursor.py` | writes the record into Cursor as its inline diffs |
| `extension/` | redpen in Cursor: a status-bar item, "redpen · N to review", that opens the review |
| `mod/` | redpen in Claude Code itself: a row above the prompt with Open review, and the edited files in a pane (`/edits`), a plugin read from this folder |
| `vendor/fetch_monaco.py` | fetches the page's editor, Monaco, into `vendor/monaco/` (not kept in the repository) |
| `tests/` | `review.py` on git reviews of scratch repositories and `recorder.py` through its hooks, in a scratch home: `python3 -m unittest discover -s code/tests` (a few seconds) |

## The review page

The page shows what the session's Edit and Write calls changed, and what its shell commands changed
in a git work tree (a `sed -i`, a script, an `rm` or `mv`), but not outside one: of a shell command,
only the files it names, by name anywhere in it (in a script on its input too, whatever other paths its
words name), by a glob, or, for an `rm` or `mv`, by a folder of theirs; and a new file with the name of a file it
names and took away, which is that file moved (a script given `t-*.js` that moves each into a folder its
words do not name), shown as a move, with the new files beside it in a folder the command made (the
script's own `test.js` there). A command that makes more than a thousand new files made a tree, not
edits (a `node_modules` set aside under a name git does not ignore, an archive unpacked): none of them is
recorded. A hook cannot tell who wrote a file, so a change the command does
not name (a formatter's on `.`, a background job's, another session's, an editor's) is left out rather
than guessed; a [git review](#a-git-review) shows a work tree's every change.

- **Pending** is what is not accepted yet (accepted text → the file). **Accept** records a change as
  accepted and leaves the file alone. A change's bar has **Accept**, its **↓**, and **Revise**: what the
  review of a change comes to is accepting it, or telling Claude what to change or what to ask first (History
  never once held a change rejected, so its bar has no Reject). Nor has the file bar a Reject file: in
  198 reviews' History it was used once against 2,600 Accepts, and it was the page's one action that
  wrote into the work. What is not wanted is said to Claude with Revise, which takes it back. The
  server still knows the action (`reject` in `review.py`), and History undoes one made before.
- **Reviewed**, in the header, is the one choice of what shows, in place of the Pending, Accepted and All
  tabs there were: off, Pending, what is still to review; on, All (below), everything, the reviewed files
  listed faded and each accepted change with **Unaccept**, which makes it pending again, the file not
  touched. It counts the files reviewed ("Reviewed · 3"); the browser keeps the choice. A file with
  nothing pending shows in All either way, and one accepted whole while shown in Pending stays there,
  drawn in place. The text as accepted is no view's any longer: a thread made on it (in the Accepted tab
  there was) stands on the file as it is now, found by its quote, a reply to it still sent as made.
- **Accept all · N**, in the header while anything is pending, is a rubber stamp: everything pending,
  accepted at once as one History line ("Accepted all · N files"), which one Undo or Cmd+Z takes back. The
  row above the prompt has it too (`review.py --accept-all`, through the server, under its lock); the
  files are never touched.
- **A patch.** `review.py --scope <paths>` scopes a session's review to a patch of its work, the files
  Claude names for it (relative paths from the folder it runs in), its overview and Commit too; the header
  then says "Patch · N files · show all". A click shows the whole review again.
  For an edit the recorder missed, the review starts at HEAD when the file is named.
  Files already recorded retain their review decisions. The filter expires when all
  scoped changes land. A partial commit keeps the filter. A named file shows its whole diff.
- **Commit**, in the header of a session's review or a git review, opens a drawer as Overview and
  History do, but as a popover under its button, its caret at it, over the review, taking none of the
  code's room (one drawer at a time; its button again, its ✕, Esc or a click outside it closes it, but
  not while it commits; the ticks and the message typed stay for its next opening): by git work tree, its name, its branch and the upstream a push goes to; the session's files to
  commit, ticked, a row each with its name, folder and lines added and removed, as the list has them
  (nothing of them pending, their text not HEAD's; a moved file with its old place); those left out, by
  why, each why said once over its files: **still to review** (accept or reject what is pending, and it
  goes in) or **edited elsewhere** (changed outside the session too, by another session, you or a tool,
  so it holds changes that are not the session's: ticked, its box unticked at first, it is committed
  whole, those changes with it), a file still to review opening in the review beside it at a click, and
  what is accepted while it is open moving into the files to commit; and the message, in the style of the
  tree's last 10 subjects, a subject line alone, no attribution. The agent drafts it with the overview,
  as a turn that edited ends (the
  answer's `"commit": {"<work tree>": "<message>"}`, of the files a commit takes once they are
  reviewed, as they read then): it is there at once while those are the files to commit and read so.
  Else the drawer asks, and the Claude Code mod drafts it by a fork of the session (`review.py
  --ask-commit`, `--commit-message`); the line over the message says "Claude is drafting the message…"
  while the ask waits, three minutes at most, or till the mod says its fork brought none
  (`--commit-message-failed`): then "No draft came from Claude (why)", or, after a Redraft, "No new
  draft came" over the draft there was. Else "Drafted by Claude". The message shows as text, with two
  tiny icons at the line's end: **Redraft** (two arrows) and **Edit** (a pencil), which puts it in a
  box in its place, as tall; the box shows by itself where there is no draft and none is coming. Words
  you typed there stay, a draft never replaces them, and **Use draft** shows the draft again. With no
  mod running (Codex, a session closed), nothing is promised: the draft comes with the overview, or
  you write it. **Commit and push**, the main
  button, commits the ticked files alone, as they read (`git add -A -- <paths>`, `git commit -m … --
  <paths>`), whatever else is staged, then pushes the branch (60 seconds at most); **Commit only**
  leaves the push out. A commit made says its hash and subject under its work tree, which stays, a commit
  that took all of it too, till the drawer opens again. A commit git refuses (a hook, say) leaves
  staged only what was, and says why. While git commits and pushes, its hooks taking as long as they
  do, this page and every other review's go on following their files: the server holds its lock for
  the records alone, and takes the pages' commits one at a time;
  your click is the go-ahead, nothing commits without it. A git review's Commit offers the work tree's
  files whose changes are all accepted, whoever made them, in its scope (`--scope`, `--docs`), those with
  something pending left out; its message is drafted by the session that ran `--git` last, by a fork
  of it as its own is, while that session's mod runs (review.py names the ask in that session's record,
  `review/git-commit-asks.json`, where its mod looks), else the user writes it.
- A session's review is of a **round**: the session's changes no commit took yet. A commit closes the
  round: what it took of the session's changes leaves the review, as one History line, "Committed in
  <sha> · N files", with Undo, which opens the round again, and a toast says so on the open page. So
  after a commit Pending and All hold only what the commit left: a file committed as it reads
  shows no more, and one committed in part keeps the rest, measured from the commit.
  The review keeps each work tree's HEAD it saw last (`review/heads.json`, first noted when the record
  gets a file there); where HEAD moved, commit by commit (as one past 20 commits, or after a reset or
  an amend), each file of the record a commit touched (one it moved, at both its places) gets the committed text as its baseline and as its
  text before the session (`checkpoint()` in `plugins/session.py`). Any commit counts, whoever made
  it; the recorder asks the server to look right after a git command of the session's that moves HEAD,
  and the page looks as it reads its list. The round is the commit's entry in the journal, which holds
  the texts before. With a round go the agents' own files and temporary ones all accepted, which no
  commit takes. A file committed as it reads is no more **edited elsewhere**: whatever changed it is in
  the commit, and the session's next edit of it is the session's alone. A file committed as it is
  before the review kept HEAD (its text HEAD's, its baseline not) is taken so too, once, at the first
  look (`review/settled` marks it done); and a review of before rounds drops the files committed as
  they read once (`review/rounded`), each into the round of the commit that changed it last (a file
  deleted with its folder too, which an earlier look missed: the mark says which look it was, and an
  older one is looked at anew, once), which then become the rounds its commits would have
  closed, once (`review/split`, `split_rounds()`): each "Committed in <sha>" line History had of before
  is a round, of what that commit took, and the one round keeps what no such line tells of. A commit of
  someone else's change to a file the session has no change in (its last edit left the text the round
  began with, or one a commit took since, `review/taken/`) closes no round of it: the file follows
  the commit, with nothing in History. A file whose text is HEAD's while a change of it
  still shows (a move, say) says **committed** in the list and the file bar, in place of new or gone,
  and **Commit** shows only while a file of a work tree has a change not committed as it reads
  (`hasToCommit`): a session committed from a terminal offers nothing.
- **Rounds**, a button by the title once a commit closed one (on the doc page, in the doc's bar): the current
  round, what no commit took yet, and under it the closed ones, the newest first, each by its commit,
  its subject and how many files it took; the ten newest, the rest behind "N older rounds…".
  `review.py --round` lists them, and `review.py --round COMMIT` prints the URL of that round's page. A closed round opens as a page of its own, read only
  (`plugins/round.py`): the files the commit took, each with its whole change, from its text before to
  the committed one, in the code view and the rendered one; no tabs, no Accept or Commit, and
  the server refuses them. Revise and comments work there and reach the session, whose answer is an edit
  in its current round. Its record is made of the commit's entries in the session's journal as its page
  is first asked for (`~/.redpen/code/round-<session>-<id>/`, of a revisions review's shape with
  `round.json`); the index does not list it. A round undone in History is listed no more.
  What belongs to a round goes with it. **History** is of the round shown: the current round's has
  what was accepted and rejected of the files no commit took since, and a line for each round a commit
  closed, with **Open**, to its page, and **Undo**, which opens the round again; a closed round's has
  its commit's line and what was done of its files before, with nothing to undo. A **thread** begun on
  a file before a commit took it shows on that round's page, not the current one's; the Rounds menu
  says how many a round has open; a reply in it there, and its resolving, go to the session's review
  as ever. The **overview**, as it read when the commit closed the round, is the round's, cut to its
  files' blocks, and the session's own keeps no block of a file committed as it reads.
  Where HEAD moves off a round's commit, the round follows: a commit amended or rebased (found again by
  its author, date and subject, or as HEAD on the same parent) keeps its round, which takes what an
  amend changed; after a reset the round is one no more, its line in History says the commit is gone,
  and the files show again, measured from the new HEAD ("HEAD moved to <sha>").
- A file a subagent of the session edited (the Agent tool) says so in the list: "by Explore", its type.
  The record holds the session's own edits and its subagents', never another session's.
- A file deleted is "gone", its name struck through in the removed lines' colour, in the list and
  the file bar, and so is a folder gone with it; one made is "new", its name in the added lines'
  colour. A file moved or renamed
  (gone from one place, and a new file at least half of whose lines are its old ones, as git finds
  renames: the same text first, then the same name, then any; in a refactor of thousands, only files
  of one extension are compared) is one row at its new place, `old → new` when renamed in its
  folder, else its name and, quietly, `←` its old folder (its old path when its name changed too),
  its diff against its old text; the file bar says it so too, after the folder
  (`roadmap/archive/2026/12/a.md ← roadmap/active/`), the whole paths in its tooltip. Its changes
  are accepted and rejected one by one as any file's, at its new place; the move itself goes whole,
  with the file's: **Accept file** keeps the move; History has one line for it, and one Undo. A file renamed by its
  case alone (`git mv Foo.js foo.js`), which macOS's file system finds under either name, is such a
  rename, `Foo.js → foo.js`. A
  case rename git does not see (a plain `mv`) is not shown.
- The file bar's path, where the bar is short, gives up its folder first, cut from its start, then
  where a moved file was, and its name last, cut in its middle (`security-dep…2026-11.md`). A bar too
  narrow to give it 28 characters beside the buttons puts it on a row of its own, over the counts
  (left) and the buttons (right), for every file alike; short of room for the buttons, they go on as
  many rows as they need, none past the bar's edge. A wider bar whose buttons leave the path less
  than its first 28 characters (a rendered doc's, with Before, Diff and After among them) puts the
  buttons under it, right, the path whole.
- A symbolic link made, retargeted or deleted (in a git review, or by a session's shell command), or
  a file a link took the place of or gave its place to, is a "link" row: its text is
  `symbolic link → target`, accepted whole. A file edited through a link is that file.
- A file made executable, or no longer (the bit git keeps), says `+x` or `−x`, in the list and the
  file bar; one that changed no more than that is listed `+0 −0`. The whole file's Accept and
  Unaccept take the bit along, and Undo puts it back.
  A git review reads the bit from git, a session from the file at its first edit and from a `chmod`
  that names the file.
- A file that is not text (not UTF-8, or past 16 MB) is "binary" and accepted or rejected whole. An
  image (PNG, JPEG, GIF, WebP, AVIF, BMP, ICO) shows its two versions side by side, each with its
  size in pixels and bytes; SVG is text, and diffed as text.
- A Markdown file (`.md`) has **Rendered** in the file bar, an icon of a page with an eye (its name in
  its tooltip and for screen readers), or `v`: the file before the review and as it is now, rendered by
  pandoc and diffed block by block (`base/rendered_diff.py`), words added and removed in a block (an
  image changed in one shows as it was, faded, and as it is, each edged), blocks added, removed or
  rewritten whole, the old text folded above the new; its relative images are each
  text's own, an image the review has as that text has it, any other the work tree's (a spec's too).
  The doc is in a frame that runs none of its own scripts or handlers. A doc has those two ends
  either way: a patch is judged change by change, each on one side of Accept or the other, but a
  doc is read as the text that results, so its changes' states show on that text, in place. **Before**,
  **Diff** and **After**, one control in the bar, show the doc as it was, with its changes marked, or as
  it is now, nothing marked, to read it whole (`d`: Diff or After; `b`: Before or Diff); each end is that
  text's own render, and a switch keeps the reader's place (the first block shown unchanged at the top
  stays where it stood) and comes back to Diff at the change that was current; the choice holds from
  file to file till the page loads again, and going to a place (a line, a thread, an overview block)
  shows the diff. In Diff a change says how far its review is (the server lays the accepted text
  between the two ends, `reviewed_parts()`): one to review shows in its colours; one accepted is
  *settled*, read as the doc does now, what it removed out of sight and what it added unmarked, with a
  pair of faint corner marks in the margin beside its block, at its top and its foot (blocks removed alone: a tick there). It reads so from the moment it is accepted, though it stays the current one; a click on its block makes it current with its diff shown again, and its toolbar's **Hide diff** and **Show diff** go from one to the other. Reviewed picks which changes show
  open and which `n` and `p` stop at: off, those to review, the accepted settled; on, every one, the accepted
  ones' marks muted. An edit made after an accept shows to review again, where
  it is, and its change says why under it: "Edited since you accepted" where lines accepted were changed
  or removed since (`earlier_accept()`), "Accepted in part" where what waits is lines beside or among them. **Show since** there
  shows the doc's changes since the accepted text alone, marked on the doc (a fourth mode, **Since accept**, in
  the bar while it lasts), where Accept takes only that newer edit, and the line over the doc says, as in Diff, how many source
  changes wait that the doc does not show; **Whole change**, **Diff** or `d`
  goes back, and so does the doc once nothing has changed since, or another file. The bar over the doc says how many wait and how many are accepted ("2 of 6 to review · 4
  accepted"). What is current has one card round it, a hairline and a soft shadow on the page's own ground, round all the blocks the change is in, so its text reads as text does anywhere and the accent is the Accept button's alone; the card glides from one change to the next; where it is words in a block they are
  in a deeper wash of their own colour, so that a sentence in pieces (code, a link among its words)
  reads as one. A change's actions take the lines of the source it comes from, which pandoc's `sourcepos`
  places, and stand in the doc as a small toolbar on the card's lower edge (Accept and its ↓ one button in two parts, the rest quiet), at the foot of the view while that place is
  further down (a tall block's, with text selected near its top; a selection drawn across blocks makes
  current what it ends in): **Accept** (**Unaccept** on an accepted one),
  its **↓** and **Revise**, with `a`, Space and `r` as in the source (the source's own lines are copied in the source, `v`); `n` and `p` step
  through the changes, on into the files around it. With text selected, the buttons come to the selection,
  just under where it ends (over where it starts, drawn upwards), as they do in the source, and leave
  the block they stood under till the selection goes (a click elsewhere, Esc); one drawn with the keys
  brings them too. With text selected in part of what waits,
  **Accept** there takes the lines of the source that text comes from alone, and says which beside the
  button ("line 44 of the source"): lines whole, the least the accepted text can hold a change by, so in a
  paragraph kept on one line, all of it. The rest of its block stays to review, "Accepted in part", the words
  that wait in the change's colours and those accepted read plain. Where a paragraph was edited, its lines go
  in as many together as it takes for no word to be lost, or to stand twice, that went from one line to
  another (`cleanCuts()` in `places.js`); old text shown by itself, a paragraph removed or replaced, goes only where
  it is selected too, but for a rewritten block's, which goes with all of its new text. What is taken has a blank line between
  it and the blocks beside it. At a selection with nothing left to accept in it the button is **Unaccept**, which takes the
  same lines back; with nothing changed on its lines it is off, and says so. A change of a spec's other
  file is taken in part the same way. **Revise** at a selection is on its lines too, removed words on their old ones. Changes in one block of the source go together,
  and their buttons say so ("with 1 more"); a removed block takes its old lines alone, with the blank
  line after it. A block added or
  removed takes the blank lines beside it, and none of the block next to it: where the source's diff
  could start an added paragraph with the closing `</p>` of the one before, it starts it after; one
  added beside a paragraph wrapped anew, in one change of the source with it, takes none of that one's
  old lines. A change takes its own lines where the source's diff pairs them otherwise: an item edited
  under one added takes its own old line's place, not the added one's beside it, and a paragraph edited
  under a list added goes back (Unaccept) where it reads, after the list; blocks added or removed
  alone go in where they stand among their neighbours, a blank line between. So the accepted text,
  which Publish sends and Commit takes, reads right after any one Accept. A
  change on lines of the source that did not change (a paragraph split by a blank line, or two joined) takes the change
  in the blank lines beside them, so each change such a split makes accepts it. Accepted, a change
  is a History line with Undo like any other. **Revise** keeps a comment on those lines, as one made in
  the source (on removed blocks, their old lines), and its thread shows in the doc, under its passage and its buttons as a thread in the source stands under its lines (`thread.css` is the look of both), while its change
  is the current one, and in the source at its lines; a thread's words are underlined in the doc, in the colour of whose turn it is (`threadTurn()`, below), with a comment's icon
  after them (a full bubble where it waits on you), a click on either showing the thread there, where it says what it is on (those words, or its lines) and has **Hide**, which puts the panel away, the comment kept as it is, till the icon is clicked or another change is current; in a change of several blocks the panel holds the threads of that block alone, each other block's behind its own icon, and several threads in one panel have the one **Hide** (the icon is a toggle: a second click on it puts the panel and the wash away too): the words selected when the comment was made, as the text its lines are of reads them, without the other text's words the diff has among them (kept with it, `shown`; an older comment's, which has them run together, is read by its lines, `unmixedWords()` in `places.js`), cut at a word in its head; a comment with none, an older one or one whose words were since rewritten, has its icon alone at the end of its
  block or its change, washed while it is the thread stepped to (a browser without highlights of its own outlines the block in dashes). Where the lines a comment quotes read otherwise now, after the agent's answer changed them, say, its thread has **Changed since your comment**, in the source too: those lines word by word, what went struck out and then what came, found between the lines that stood over and under them when the comment was made. It is said once in the thread's box, not again over a draft of a reply in it, which is on the same lines. **Before**, **Diff** and **After** on its line, as in the file bar of a doc, show the lines as they were or as they are instead, nothing marked, which is how to read them where another text took their place; Diff is what it starts with, and a thread keeps the one chosen till the page is loaded again (`editor.js` `sinceFold()`). Lines that were deleted with nothing put in their place have none after: After says they are gone, not what moved up to their number, Diff has them struck out alone, and in a rendered doc the thread's head reads **On lines now gone** in place of their numbers. Such a thread stands under the line they stood under (in a rendered doc, under the block that line is in, or the one over it), which is not washed, as nothing was said of it, and not at other lines that begin as they did (`places.js` `standingPlace()`). That is told by the lines that stood over and under them, which meet now, and for a thread on GitHub, which keeps no such lines, by the file at the commit it was made on (`revisions.py` `deleted_under()`); where neither tells, the lines around being too common or the clone not having that commit, the thread stands where its quote's first line reads now, and After has what is there. One whose lines were rewritten, so that the first of them reads nowhere, stands on what is now between the lines that stood over and under them: where such a pair is there more than once, between the pair whose text has the most words in common with the quote (`rewrittenPlace()`). Where that tells nothing, those lines being rewritten too, or the text between them having few of its words and the pair being no telling one, it stands at its number, and in a rendered doc its head reads **On lines rewritten since** in place of it. What has that number then is shown as its own only where it has half of the quote's words, as lines rewritten where they stood do (`isAstray` says it has not): else it is not washed, After says that nothing tells where the lines are now, and Diff has them struck out alone. In a rendered doc the three are rendered as the doc is, a spec's by ReSpec (`review.py` `quoted()`, at `/quoted/<key>`): the quote is put back in the file's text and the blocks its lines are in are shown, or, where what was quoted is gone and nothing there reads like it, the quote as a block of its own. Till they are rendered, and where the lines render as nothing or alike, the fold has the source's lines. One on removed lines whose removal was accepted has none (`page.js` `sinceOf()`): the text they were removed from no longer holds them, as the change had it, and what stands in their place is no rewrite of them. A thread on
  lines that show unchanged (one made in the source) stands at the block they are in, marked so too,
  found in the doc by its words (the nth of the unchanged blocks that read alike). A block shown
  unchanged is text to read: a click on it brings no buttons, and leaves the current change as it is;
  on one with a thread, the click makes it the current one, its threads under it. Text selected
  there brings the buttons, at the selection: **Revise** (`r`) starts a thread on
  the lines of the source the blocks the selection is in come from, a changed block's being its
  change's new lines; a click elsewhere takes it away. In a
  PR's review, whose comments are drafts for GitHub, the button and its box say **Comment**. The
  buttons stand on a ground of their own, in the tone of the current change's bar in the source, the
  one that leads filled: Accept on a change to review, Revise on text selected, Open on a change of
  another file. A
  click elsewhere in a changed block picks its change. `t` and `Shift+t` step
  through the threads there, on changes and blocks alike. What is pending in the source and no change
  of the doc takes (a paragraph wrapped anew, a list renumbered, a comment, a link's
  target; an accepted change the file no longer has) is "N source changes to accept that the doc does
  not show", in a line over the doc (where the doc has no change marked, "The doc reads the same: only its
  source changed, N changes to accept"), with **Accept them**, offered while taking them
  leaves the doc rendering as it does (half of a rewrap can share a change of the source with a
  rendered change: it is offered once that one is accepted), and whatever they render once every
  change the doc shows is accepted: they are then all that is left. **Accept file** and the
  file's **Revise** act as ever. Where the blocks cannot be placed in the source, the line says so and
  the actions wait for the source. An overview block, or a change it leaves out, opens there at the
  first rendered change in its lines, and while the drawer is open the doc's blocks those changes are
  in have a bar in the margin (a table's row, by its first cell); a block whose lines read the same
  rendered says so ("v shows them in the source"). The choice holds for every Markdown file, the
  browser keeping it, until `v` again. In Before and After text
  selected and **Revise** start a thread on the lines of the text shown. Going to a line of it (a link into the page, the change an
  answer links to) goes to the change or the block shown unchanged that holds the line, or, for a blank
  line, the next one below; a line of a file that is not Markdown opens in its source, the choice kept.
  A link in the doc to a place in it (a heading, a spec's definition) scrolls there and leaves an entry
  in the browser's history: Back returns to the place it was clicked from, opening its doc again if
  another shows by then, and Forward goes to the link's place again. A link to another file (`other.md#its-heading`,
  from the doc's folder, or `/docs/other.md` from the review's top) opens it the same way: a file of the
  review rendered, at the heading named or at its top; a file the review has no change in as it is, in
  its source, at the line of the heading named (found by the id GitHub makes of a heading's words, or
  an `id` the text gives), else at its top. A link to the web opens apart from the page.
  The place a link led to is edged for a moment (`.landed`), and one the doc has not is told of in the toast.
  Such a link's address is a link into the page (`addressLinks()`), so the browser's own **Open Link in New Tab**
  opens redpen there too. A link among the words a change removed is one still, struck, and a place only the
  old text names (a heading reworded since) is found by its old id (`data-old-ids`, which `rendered_diff.py` puts on the
  block it became).
- **The doc page.** A review of docs alone is laid out as a doc to read, not as a patch: one scoped to
  its docs (`--docs`: a work tree's, a PR's, the Google Docs'), or any whose work files are all Markdown
  or a spec's. It has one bar over the doc, the file's, and no header, tabs or list; the docs show
  rendered until `v` there. The bar is one row: the open doc's name, its title (a Markdown
  doc's first heading) or else its file's (with several docs, its place among them, "Operations · 2 of 3
  docs", and a click on it lists them, each with its path and what waits of it), **Rendered** (an icon, pressed while the doc shows rendered; off, its source, as `v`), **Before**,
  **Diff** and **After**, ↑ and ↓ with the current change's place between them ("2 of
  6": among those to review; the tooltip has the count of the accepted too), **Copy**, the review's own
  buttons (the threads, Commit, Publish, a PR's Review) and **⋯**: the whole doc's Revise,
  Show the accepted changes (their diffs, `n` and `p` stopping at them too), Accept all of this doc,
  Unaccept, Accept all the docs, the list of docs, Overview, History, and the way out of the
  scope. Where the bar is short the name gives way, its folder first and then its end, and short of
  room for that the buttons go on a row under it, Review and ⋯ staying at the first one's end (`fitFileBar()`); where
  they take more than that row, Copy goes into ⋯, then Find. The bar has no words about the keys: the buttons'
  tooltips name them.
  The list under the name has, after the review's docs, what else its session has: on a PR's page, or a
  work tree's, **Written in the same session**, the Markdown docs that session changed and has not
  committed, the last written first (an issue drafted for the PR, say); on a session's own page, **Reviewed
  in this session**, the reviews it made, the five newest. Each opens on its own page, so that a comment on
  the draft reaches the agent and is no draft for GitHub. Last stand the agent's own files and temporary
  ones, each saying what it is ("Claude's memory", "Claude's notes for other sessions"): the bar's count
  leaves them out, and Accept all the docs, which takes them too, counts them apart.
  A doc stays open when all of it is accepted, its changes settled. Its source (`v`) compares what is
  pending of it, where Accept is, else all of it.
- **Copy**, in a doc's file bar (a Markdown file's or a spec's; code has no such button), copies the
  open doc to share it, from a menu: its **Path** on this machine; a Markdown doc's text as **Markdown** (its relative links to the repository's other files
  pointing where readers elsewhere find those: the file on the remote, or else its Google Doc; a link
  to a file that is nowhere else stays relative, and so does an image) or as **Formatted text** (the
  same rendered: HTML, its images embedded, with the Markdown as its plain text, for mail, chat or a
  Google Doc), of the text shown, the file before the review in Before, else as it is now; **Link on
  GitHub** (GitLab, Bitbucket), where the remote has the file, read off the clone with no network, at
  the branch's upstream or else the remote's default branch, saying when the file there differs from
  this copy; **Link in the PR**, in a PR's review; **Link to its Google Doc**, where gdocsync keeps one
  (`~/.gdocsync/<repository>/map.json`). Each item has a line under its name saying what it is, the
  path apart from the doc's text and its links; ↑ and ↓ move among them, Enter or a click copies and
  closes the menu, Esc closes it, as in every menu of the page. Copy then says **Copied** a moment, and
  the toast what went ("Copied Markdown · 22 links → GitHub · 1 left relative").
- An `.html` file of a ReSpec spec (under an `index.html` that holds a `respecConfig`) has **Rendered**
  too, and shows the whole spec, at the file's first change. The page renders the view's two texts of
  the spec's sources with ReSpec, each in a hidden frame on `localhost`, another origin
  than the page's, where the spec's scripts read nothing but the review's sources; the server keeps the
  renders by their sources and the day, as ReSpec dates a spec with the day it renders. ReSpec comes
  from w3.org: a first render needs the network and a few seconds, the next a fraction of one. A
  render that takes longer than a second and a half goes on while the page shows the source, its
  actions free, and the doc comes up when it ends, if the file is still shown so. Where ReSpec does
  not load (no network), the page says so within seconds and shows the source; a request that hangs
  is given up after a minute. Before ReSpec runs, each start tag of the sources is marked
  with its element's lines (`base/respec.py`), which places the spec's blocks in the source as
  `sourcepos` places Markdown's, and the marks come out before the diff. The spec is one doc: a change of
  another of its files has the buttons the open file's have (Accept, Comment or Revise,
  GitHub ↗), which act in that file, and says which ("in section/terms.html"); the page reads that file's
  own placement of the doc's changes and its texts for them, again after an accept there or an edit. Where
  that file's placement cannot be read, the change says which file it is in, with **Open**, which shows
  that file rendered at the change. Selecting part of such a change, and Since accept, are the open file's alone.
  A thread on that file's lines stands in the doc all the same,
  whichever of the spec's files the doc is shown by: its change, or its block shown unchanged, is
  outlined, and its box is under it while that one is current; a change that is of two of them
  (a paragraph added at the end of one, another at the start of the next) has the threads of both. A
  comment on the whole of another of its files is under the doc with the open file's, while no change
  is current, and says which file it is on. A thread stepped to that the doc cannot place, on lines in
  none of its changes and in no block it shows unchanged, is under the doc too, over those, and says so;
  the doc stays where it is. `v` keeps the thread in sight, where it is on the open file: the
  source opens at its line, and the doc shown again at the thread, or, for one it cannot place, where
  it stood, the thread under it; with none, the source where it was.
  A definition list's terms and definitions are blocks of their
  own, as a list's items are, so an edit of one term is accepted apart from an edit of the next.
  Source changes that do not render are counted, with **Show source**, not **Accept them**: whether
  taking them leaves the spec rendering as it does would take another render. ReSpec's own blocks (its
  header, the references) have no lines, nor does a spec or an include in Markdown.
- The diff compares lines, not how they end. A change of the line endings alone says so ("Only the
  line endings changed: LF → CRLF"), accepted or rejected whole; one beside other changes is named
  in the file bar. A line ending the page's editor and the server split differently (a lone CR)
  leaves the file's changes to be accepted or rejected whole. A git review takes a file's old text as
  checking it out writes it: the repository's line endings and filters (Git LFS's say) applied.
- A text with more than 20,000 lines changed (added and removed, a lockfile or a bundle say), or one
  the editor gave up comparing (after 5 seconds, it calls the whole file one change), is counted, not
  compared: accepted or rejected whole. **Show the diff anyway** compares it all the same, which may
  stall the page for seconds. With Reviewed on, a file accepted and then edited a little, too changed since
  before the review to compare but not since the accepted text, shows what changed since alone, as Pending
  does, its review being there; **Since accept** in its file bar says so, and turned off compares the whole change
  all the same.
- **All** is everything the session changed, pending or accepted, in colour as in Pending: added lines
  green, removed ones red. Those of a change accepted already are muted, their colours faint and the text in
  full ink, their marks in the strip faded, and with Diff off those in the margin faded and thin; one to
  review again keeps its colours, and while the file is edited all do. Each change's bar says how far
  its review is and has what that comes to:
  **Accept** for one to review, "✓ Accepted" with **Unaccept**, "To review again" with **Accept** and
  **Show since** for one edited after it was accepted, or with lines put beside ones accepted. Show since
  shows what changed since alone, as Pending does, Reviewed left on, with **Since accept** in the file bar while it
  lasts, which goes back to the whole change; another file ends it. A file whose accepted change was undone
  since, the file as before the review again, has nothing in All: with Reviewed on it is listed all the same
  and shows the undoing, to accept, as Pending does (`viewIn()`). `a` and Space act on the current change
  as its bar does, and Space goes on to the next, the change staying in All. Selected lines take, at
  the selection, **Accept** for what of them is pending and **Unaccept** for what is accepted, lines edited
  after an accept both (`reviewSteps()`'s `selected`, which finds the accepted text's lines under them past
  the pending steps); `a` takes Accept where there is one. The file bar has **Accept file** and **Unaccept file** as the file has something pending
  and something accepted. For a file accepted in part the server sends the steps from the text before to
  the accepted one and from that to the file (`opened()`'s `steps`), and the page takes those that meet a
  change's lines in either text (`reviewSteps()` in `page/views/code.js`), as the server and the editor may put
  lines added between two alike a line apart. **Diff** in the file bar, or `d`, switches to the file as it is, its changes marked
  in the margin (green added, blue changed, a red notch where lines were removed) and in the strip beside it,
  the current change's lines tinted; again, back to the colours. The strip beside the
  code (`page/strip.js`) has the comments' marks, the lines removed and those added, and the gray box, the
  part on screen, by one scale, so a mark is in the box just when its change is on screen. The scale is not even
  in a long file, where the screen would be as low as one change's mark: the box magnifies what is on screen to
  32px at least, a mark being 3px at least, and changes near each other get room taken from the stretches
  between, so their marks stand apart while the strip has room. Out of the box the marks stand still in a scroll.
  The box drags, and a press beside it brings what is there, a mark's change say, to the middle of the screen. A doc shown
  rendered has the same strip, in place of its frame's scrollbar: what a change removed and added, faded once it is
  accepted, and the comments' icons, where they stand in the doc (`RenderedView.markStrip()`); in Before and After, which mark no change, the
  box and the comments alone. On its text the rendered view keeps its own marks. The file bar's ↑ and ↓, at its right end in every view, step through the changes as `p` and
  `n` do.
- **Edit**, in the file bar of a changed text file, makes the source diff's text one to type in
  (`startEdit()` in `page.js`, `DiffView.startEdit()`), where the newer text is the file itself: a session's review
  and a git review. A file shown rendered goes to its source for it, at the line of what is selected in the doc, of
  the current change or of the first block in sight (`lineInSight()` in `views/rendered.js`), and shows rendered
  again, where it was, after Save or Cancel. Its bar is Save and Cancel alone meanwhile, no change has its bar, every key but Cmd+S is the
  editor's, and nothing draws the file anew nor opens another over what is typed. **Save** posts the whole text
  with the hash of the one it began from (`/edit`, `Review.edit()`): a file changed since is not written over, the
  text typed stays, and a bar at the bottom says so with **Copy my text**. **Cancel** asks once where something
  was typed. An edit is pending beside what is pending of the file; with nothing pending the accepted text moves
  with it, so the user's own words are not theirs to review, and one Undo takes both back. It is never "edited
  elsewhere". An overview made before it is of before it. The session is told of it once, as a diff, by the prompt
  hook or after the comments its waiting command prints (`take_edits()`, `review/told-edits.json`), and that an
  edit it was told of was taken back; no Save starts a turn. Not edited: a link, a deleted or binary file, a text
  with mixed line endings or a byte order mark (the editor would change them), and an unchanged file. An edit not
  saved is not kept over a reload; the browser asks first, where it does.
- **History** lists every accept, reject, unaccept and edit with Undo/Redo. An entry whose text changed
  since is greyed out. `Cmd+Z` (`Ctrl+Z`) undoes the newest entry not undone, again and again down
  the list; `Cmd+Shift+Z` redoes, in turn, what it undid, until the next accept or reject. In a
  comment box both are the box's own.
- A comment (select text → Revise, Revise under a change, or Revise in the file bar for the
  whole file, whose thread stands above its first line) stays under its lines as a thread,
  which says whether it is sent and whether Claude has it, and shows Claude's answer under it. One on a
  line within a change stands under the change's last line and its bar (`editor.js` `zoneLineOf()`), so a
  commented line rewritten as several keeps them together, with Accept right under them; in a new file,
  which is one change from end to end, it stands under its own line (`barredChanges()`). Where
  the text moved since, the thread goes with it: to the copy of its quote's first line it was made on.
  A comment keeps which (`nth`) and the nearest lines not blank above and below it (`before`, `after`):
  the copy whose lines around still read so is it, even with a new copy added above or between, and
  among copies alike there, the one it was made on; where that copy is gone, its own lines if they still
  read the quote, else the nearest that do; in the source and the Rendered view alike. The
  page names the session's agent, Claude or Codex (session.json's `agent`; a git review, that of the
  session its comments reach), in these words and over its answers; buttons are verbs alone. The
  page's own words around a comment (its box's heading and the note on where it goes), and a change's
  buttons, cannot be selected, and the page's text is not dragged anywhere but in a field: a stray drag
  once carried a box's note and a code line into the chat as the user's message.
  **Reply** adds to the thread, **Resolve** takes it off the page. A comment the agent has not yet has
  **Edit**, which opens its text to reword where it stands (Enter or **Save**; Esc leaves it as it
  was), and **✕**, which deletes it; one not sent yet has no Reply or Resolve. An answer that came with a
  change links to that change, wherever its thread stands: in the source, under a rendered doc, under an
  overview item or a folder. The header has one control for the open threads (a PR review's are its
  comments), **‹ 5 to do | 12 comments ›**: two counts, each a list, and **‹** and **›**, which step to the
  previous and the next thread of the one chosen, as `Shift+t` and `t` do. **To do** is what is yours to do
  (`todoThreads()`: a draft to accept or to redo, a thread to resolve, a draft to post), in the colour of
  what waits on you, and reads what it is where all are one thing ("5 to post"); on hover it has them apart
  ("3 to accept, 2 to post"). It is the one chosen while there is any, and is not there with none; the count of
  all, pressed, is chosen in its stead till it is pressed itself or the page is loaded again. A count pressed opens its list, the
  threads it counts alone, and pressed again puts it away: a PR review's Comments drawer; in a review with no
  forge, where nothing is to do so, the strip at the bottom. A thread done with, accepted or posted say, leaves the
  to-dos, and **›** goes on from its place. The count chosen reads the place of the thread in sight ("3 of 12") from the first step until a
  step to a change leaves it, the count again then. It is as wide as the wider of its
  two words, so nothing moves as they swap. The file bar's ↑ and ↓, and `n` and `p`,
  are the changes' alone. A thread open under a rendered passage has its own **‹** and **›** beside its
  Hide, its place between them ("2 of 3"; none on one not in the list chosen): they step from that thread as the bar's do, round the ends, and open
  the next one there, the bar's place kept in step; in the source, which has no Hide, the thread
  stepped to has them over it, at its right. Threads are stepped
  through in the order a reader meets them: the files in the tree's order, a spec's in the order the
  spec includes them (each file's `readingOrder`), a file's by their lines. With none stepped to yet,
  a step starts from the reader's place: **›** goes to the first thread at or after what is in sight of
  the open file, **‹** to the last before it (a view's `isThreadBehind()`). In a rendered change of
  several blocks a step lands on the block the thread is on, which is outlined as a commented block is.
  The strip at the bottom lists the threads of every file in that order, a row a way to its thread, the
  one last stepped to marked; a PR's review has no strip, its comments are listed in its Comments drawer.
  Both name, link and order a thread by the lines it stands at now, not those it was made on: the page has
  the open file's text alone, so the listing says it of every file's (`standing`, `review.py`
  `Review.standing()`, by the rules of `places.js` `standingPlace()`: the two change together, which
  `test_places.py` holds them to), and a draft's **GitHub ↗** and a push go there too (`Source.stood()`).
  While Claude's
  waiting command runs (SKILL.md, "Waiting for comments"), a comment goes to Claude as it is made, and its thread says so
  until the answer comes. Otherwise it goes to Claude when the command next starts, or with the user's
  next message in that session, through the `UserPromptSubmit` hook
  `python3 ~/.claude/skills/redpen/code/review.py --prompt-hook` in `~/.claude/settings.json`; without
  that hook they stay unsent. In a session with the Claude Code mod no message is needed: the mod sends
  one of its own, at once while the session is idle, else as its turn ends ([code/ in Claude
  Code](#code-in-claude-code)). The comment box and the thread say which: "Goes to Claude at once",
  "when its turn ends", or "with your next message in the chat".
- A comment written and not sent is kept as it is typed, from its first key (`code/page/unsent.js`): in
  the browser's own storage (`localStorage`, one record per review page), never on the server, so it
  reaches no session, by the waiting command, the prompt hook or the mod, until it is sent. Every box
  keeps its text so: a new comment on lines (in the source or under a rendered doc, one record for both,
  its lines found again as a thread's are), a reply in a thread, **Ask Claude**, a draft's **Edit** (only
  while it reads otherwise than the draft), and an overview item's or a folder's box. Another file opened,
  the page loaded again, or the page in another tab of the same browser, the box is open again in its
  place, with what was typed, without taking the keys: in a file, the last one typed in or opened, as
  the file is opened, not as another box closes. The
  source marks the file's others where they stand, the edge of their lines dashed and after the last
  a chip, **✎ not sent** (their words on hover), which opens the box; an open box covers the lines
  under it, a chip there too. The Comments drawer, else the strip at the bottom, lists them over the threads, each **Unsent**
  (**Unsent reply**, **Unsent edit**), grey, its border dashed; **N not sent**, after a PR review's counts, opens the last one, and is in
  the strip's words elsewhere: a click opens
  its box, **✕** lets it go and closes it. Send takes it off once the server has the comment; a send the
  server refused leaves it. Cancel, the box's ✕, Esc and a field emptied let it go, as does its thread
  gone or its draft no longer one; one untouched for 30 days goes as a page loads. Another browser, the
  Browser pane against Chrome say, has its own.
- **Generated files** fold into "N generated" at the end of the list, with **Accept generated** for
  those with something pending, as one History line: the files the project's `.gitattributes` marks
  `linguist-generated` (as GitHub reads it), and where it says nothing, lockfiles (`package-lock.json`,
  `yarn.lock`, `Cargo.lock`, `go.sum`, …) and files whose first five lines carry a generator's banner:
  `@generated`, "generated" with "do not edit" (Go's `Code generated … DO NOT EDIT.`, protoc's,
  Prisma's), or "this file is autogenerated" (pip-compile's), not "DO NOT EDIT" alone;
  `-linguist-generated` (or `=false`) keeps a file out. They open and reject as any file,
  but the view counts and the progress leave them out, `n` and `p` step past them, the overview does
  not describe them, and the row above the prompt, the pane and the Cursor status-bar item do not count them
  (`review.py --generated PATH...` says which are).
- **Overview** (header) opens a drawer, at the right beside the code (over the code's right side where
  the code would keep less than 760px), with the changes by purpose, as Claude described them: items,
  each a title, a sentence or two, and its blocks, `file:lines` and a short note, each a way to its
  lines; ↑ and ↓ step through the blocks in the overview's order. An item says how many of its blocks
  are pending, and its **Accept** accepts what is pending in them, as one History line with one Undo (a
  block on a whole file, or on a deleted one, takes the file whole; a moved file and a link are left
  to their own file bar). A block follows its lines when lines above them move, and is struck through
  as changed since when they are gone. **Not in the overview** lists the changes no block covers, so
  nothing hides behind it. An overview of a session's review asked for before the session's latest
  edits is not shown, as its items would pass for theirs: the drawer says when it was written, and the
  end of the turn asks for one anew (a commit leaves it shown). A git review's
  goes so once any change, anyone's, makes a work file's text other than the one it saw (`seen`;
  the page's own Undo follows it), and Describe asks for one anew. **Describe** asks Claude for the overview, or for a new one, the way a
  comment goes: at once while the waiting command runs, else with the next message; but in a session
  with the Claude Code mod, the mod sees it waiting within two seconds and asks it of a fork of the
  session at once, as Review's own ask, nothing in the chat. **Revise** on an
  item ("why this approach?") goes to Claude the same way, quoting the item; its thread stands under
  the item, with Claude's answer, **Reply** and **Resolve**, and the strip at the bottom lists it as
  "Overview: <title>", a click opening the drawer at it.
- Keys: `n` and `p` (or `j` and `k`) step to the next and the previous change, past a file's last or
  first one into the neighbouring file. The current change is the one the cursor is in, with the
  tinted bar: `a` does its bar's action, Accept or, in All, Unaccept, `r` opens a comment on the
  selected text, or else on it. `a` and a change's Accept and Unaccept leave the view where it
  is, for a careful review; **Space**, or the **↓** beside Accept (or Unaccept), does the same
  and then goes on to the next change as `n` does, for a quick one: each press chooses, no mode and no
  key held. Shift means nothing here: Shift+click extends a selection, as in any
  editor. A button or folder reached by Tab takes Space as its own press; one clicked leaves Space
  to accept. The keys need the page to have the focus, which the app leaves in the chat when it opens
  the page; till then the current bar says "Click the page to use the keys" in the keys' place (a key shows after its button's word, a faint letter), where its row has the room for the words. In a narrow window the buttons keep to the code in sight, on as many rows as they need, and at a phone's width without the letters. A change's buttons look the same in the source and in a rendered doc (`actions.css`): one size, quiet words but for Accept, the default, its words a shade heavier on a grey ground (no colour, not filled), with its ↓ one button in two parts; in the source on the current change's bar alone, the other bars' faint till the pointer is on them. With lines selected, `a`, Space and the Accept and ↓
  buttons at the selection, beside Revise, take only the selected lines of the
  changes, whole lines; removed lines go with the lines on both sides of them. Text selected in a
  change's removed lines, which the inline diff draws in a zone of its own where the browser selects
  them and the editor's selection knows nothing of it (`editor.js` `removedSelection()`), offers the
  same, in the place of the change's bar: Accept, or in All Unaccept, takes what the new lines they go
  with would (a changed line goes with the old line at its place, the change's last with the old lines
  left over), and the whole change for lines removed alone; Revise and `r` start a comment on those
  removed lines, the words selected quoted, standing where Revise on the change would. A selection
  drawn out of the removed lines of one change offers nothing: the browser runs it through the page's
  nodes in their order, not the lines'. While those buttons,
  or a comment box, are open, the bars of the changes they stand over are hidden, their room kept.
  `t` and `Shift+t` step to the next and the previous thread, through every file's, as the **›** and
  **‹** round the count of threads do; the thread's place among them ("3 of 12") then stands between the two.
- Cmd+F, in the source, is the editor's own Find widget, and it finds the removed lines' text too
  (`search.js`). The inline diff draws those in view zones, from the old text, and the widget searches only
  the text shown, so alone it never found a word that only removed lines hold. Their matches count in its
  "n of m", in their place among the others, Enter and Shift+Enter (F3, its arrows) step to them, the change
  they are in becoming the current one, and they are marked in their zones in the editor's find colours, the
  one stepped to as its current match. In a selection (Find in Selection), those drawn between two of its
  lines count, as its own lines do.
- Cmd+F in a doc shown rendered, with the keys in the page or in the doc, or the bar's magnifier, opens a Find
  of the page's own, a row over the doc (`docsearch.js`): the browser's reads the text as it is drawn, where
  struck-out words break a phrase of the doc as it is now, and the desktop app's searches its chat unless its
  Browser pane has the keys, which is what the magnifier is for. It finds a phrase in the doc as it reads now,
  over what is struck out in it, and, in Diff, as it read before where struck-out words are in it; in any case
  of letters, across links, code and wrapped lines. The matches are counted ("1 of 6"), and all marked, the
  current one apart: the first from the top of the view on, then by Enter and Shift+Enter, Cmd+G and
  Shift+Cmd+G, F3 or the arrows, round the ends, a fold it is in opened. Words selected in the doc are
  searched for at once. Before, Diff and After, an accept or a change on disk find the matches anew, the box
  still open; Esc closes it and takes the marks away. The marks are CSS custom highlights, so the doc's markup
  stays as it was.
- Where the room is short the buttons show icons for their words: the header's Files, Unchanged,
  Reviewed, Overview and History once its row has no room for the words and the title, its whole words
  up to 480px (a CL's or a PR's title is worth reading); if it still has not, the header is two rows, the
  title's, with the list's buttons and the threads' count, and the review's, from Accept all on. And a
  folder's Revise in a list 320px wide or less. Accept
  keeps its word. Some show their icons always: the file bar's Rendered, Commit's Redraft and Edit.
  Such a button says what it is in a tip of the page's own, under it, as the pointer rests on it: the
  desktop app's Browser pane shows no tooltip of the browser's.
- How far the review is the list says, and Reviewed's count. A file reviewed (nothing of it pending) has ✓
  in the list, and one accepted in part ◐. Reviewed off leaves such files out, but the one open (from a
  thread or a link), faded; on, a reviewed file stays
  where it was, dimmed, with ✓ and its lines added and removed faded, and a click opens it with its
  changes accepted, each with Unaccept.
  Unchanged files are lighter still, with no counts.
- The list nests the files in their folders, a folder holding only one folder joined with it
  (`tests/www/unit`). A folder has ✓ when nothing in it is pending and ◐ when part of it is accepted,
  and, folded, its lines added and removed. Stepping into a file opens the folders it is in. A
  folder's row, under the pointer, has the whole-file actions for every file in it they act on (Accept
  for those with something pending, and with Reviewed on, Unaccept for those with something accepted): one line in History,
  one Undo. On a folder gone with its files, Accept takes their deletion.
  **Revise** there ("these belong under `lib/`") goes to Claude as a line's does, naming the folder
  and listing its changed files as they were; its thread stands under the folder's row, and the strip
  at the bottom lists it as "Folder: <path>", a click unfolding the folder at it.
- **Files**, in the header, is pressed while the list shows; a click hides the list, the file taking
  its room, and another shows it again. The doc page, which has no header, starts with the list hidden;
  its ⋯ shows or hides it.
- **Flat**, in the header, lists the changed files one under another instead, in the tree's order (the
  one `n` and `p` step in), each with its folder after its name, the full tree's unchanged files left
  out; a step to a folder's thread shows the tree again. The browser keeps the choice for a review, and
  apart for the doc page's list, which starts flat.
- The tree starts at the top of the repository (a git review's work tree; for a session, the
  repository its files are in, else the folder they all are in). Each folder shows its changed files
  and ends in "N more" for the rest, what git ignores left out; a folder name's tooltip says how much
  it leaves out. A click on a folder's name, also within a joined
  row (`www` in `tests/www/unit`), or on "N more" widens it to everything in it, its folders folded; a
  click on the name of a widened one narrows it again; the arrow and the rest of the row fold it.
  **Unchanged**, in the header, starts each folder holding a changed file widened; the browser keeps
  the choice. An unchanged file is greyed and opens as it is, with nothing to accept; it has **Revise** in its
  bar and at a selection (`r`), as a changed file has, and the comment reaches the session with its
  path and lines, said to be of a file the review has no change in. Its thread stands at its lines
  there, `t` steps to it, and it stays with the file once the file has a change. A PR's review, whose
  comments go to GitHub, has none on such a file;
  `n` and `p` still step through the changed files. The open folders follow the disk within two
  seconds.
- Files under `~/.claude` and temporary folders are listed apart, under "other", but for those in a
  git repository of their own under `~/.claude`, such as a skill's: they are the work, in its tree.
- The page follows the files: an edit by Claude or the user shows up within two seconds. An action
  on a text that changed since the page showed it is refused, and the page shows it anew. It reads
  the review one read at a time: while one waits for the server's answer, the next looks ask for
  none, so a slow server gets no pile of them. A look waits for that answer beside the page's queue of
  actions and clicks, and takes its turn there only to draw it (`look()`), so a slow one holds up no
  click; one asked for before an action began or ended is dropped, as it may lack what the action did.
- A file clicked is marked in the list at once, and the one clicked last is shown: a file still loading
  when another is chosen is dropped, its request stopped (`choose()`). One not drawn within a fifth of a
  second is named over the file shown before, under a spinner ("Loading a.cc…", with its path); one that
  comes sooner shows none of it. Till it is drawn the page is the old file's, so nothing done meanwhile
  lands in the wrong one, and one that cannot be read leaves the old one shown, a toast saying why. The page
  as it opens says "Loading the review…" there, and lists the files as soon as the server names them, before
  the first one's text is here.
- Nothing is drawn anew under a comment being written (`isWriting()`: a comment box or a reply over the
  code whose field has the keys, the offer of one on a selection, a field of the page or of its frame that
  has the keys or holds text no record keeps (a box left alone loses nothing: its text is kept as typed,
  above), text selected; not the editor's own fields, its Find box with a search in it among them):
  the open file changed or gone is held back, and a bar at the bottom says so ("This file changed. It is
  drawn anew once your comment is sent or closed."). **Show now** draws it
  at once, the comment box opened again on its lines with what was typed and the caret where it was, a
  reply in its thread the same; else the first look after the box closes draws it. What the user does on
  the page (an accept, an undo) is never held back: it is drawn at once, as Show now draws. A file that left
  the view (accepted whole under the comment, say) is drawn there as it is, and held no more till it changes
  again; once the box closes, the next file opens.
- The same file drawn again (Show now, an accept, a change of it on disk with no comment being written) is
  edited in place (`DiffView.edit()`): each of its texts that changed is changed where it changed, in the
  editor's own models, so the threads, a comment box, a reply, the selection and the place in the text stay
  as they were.
- A change to the comments alone (an answer, `review.py --answer`; a draft, `--draft`; a comment sent from
  another tab) draws nothing but the threads it changed (`mark()`: a thread's zone is made again only where
  its own drawing changed): no bar, no dim, the file not drawn again, and a reply being written in another
  thread keeps its text, its selection and the keys. The Comments drawer and the counts follow.
- A view that may be behind the review says so: as the page comes forward (its tab chosen
  again) after missing a look, or goes on without an answer (the browser held its looks back, the read is long in
  coming: over five seconds, or twice as long as the last answer took, so a server that is slow alike at
  every read does not dim the page at each), it dims under "Updating…" until the server answers, and reads at once, not at its next
  look; an answer within a quarter of a second shows none of it. A page hidden for a blink reads at once and
  does not dim: the desktop app's Browser pane hides and shows the tab it fronts though it is in front already,
  which the Claude Code mod has it do as a turn that edited files ends (an agent's answer to a comment made
  with an edit, say). A read that failed says why and how
  old the view is ("The redpen server does not answer. The review is shown as it was 3 min ago."),
  until one succeeds. A page that was away (came forward, or had its looks held back) tells the server,
  which then does what it does as the page loads (a git review's files are found anew); a read that was
  only slow does not.
- The page follows its own code too: the server stamps the page with its code's version as it sends it,
  and once that code changes and holds still for two looks (about four seconds; an edit of several of
  its files is not caught halfway), an open page loads itself again, but not while a comment is being
  written (`isWriting()`, above): the bar says so, and the page loads again at the first look after. A
  page that did not start (its code broken, or not loaded) keeps watching, and loads again once the code
  changes, so it heals when the code is fixed.
- A session's diff is against the file before the session's first edit to it, so a change made
  since by someone or something else (another session, the user, a formatter, a shell command the
  recorder does not follow) shows as the session's. Such a file says **edited elsewhere**, in the
  list and the file bar, from the moment it differs from how the session's last edit left it, for
  good once the session edits it again. In Pending, a file with nothing pending does not say it (a formatter or a commit
  hook touched it since its review was done); All, whose diffs show those changes, does. But once all of the session's changes to a file are accepted (or committed: the
  text its last edit left is HEAD's), a change since holds none of the session's, each time until the
  session edits it again: the page takes the file's text as its baseline (it shows under Unchanged,
  edited elsewhere, the text it took at marked in the record's `review/taken/`), the row above the
  prompt does not count it, and the session's next edit of it is all of its diff, not edited elsewhere.
  Nothing is taken so while a shell command of the session's runs: what it writes is the session's, and
  the recorder says so only as the command ends.
- A link into the page, `<page URL>#<path>:<line>`, opens it at that file and line, and `#<path>:#<id>` at the
  heading or definition of that id (see SKILL.md).

### A git review

The same page for a git work tree: every file that differs from a commit, whoever changed it and how
(any session, a shell command, the user), untracked files included and ignored ones not, and in each
submodule that differs, its files that differ from the commit the base keeps for it (a submodule
moved to another commit shows the files that commit changed; one added or taken away, or whose base
commit it does not have, is not followed). Use it for a
whole change, such as a CL made over several sessions. `REPO` is a folder in the work tree (default: the
current one). The base is the commit the work tree and `REV` both come from: `--base origin/main` for a
branch with its commits, `--base HEAD` for uncommitted work alone. With no `--base`, `REV` is the
branch's upstream, else `HEAD`. The script prints the page's URL,
`http://127.0.0.1:7878/code/s/git-<folder>-<path hash>-<commit>/`, which Claude opens in the Browser pane.

- `--scope PATH…` shows the changes in those files and folders alone; `--docs`, its Markdown files and
  ReSpec specs' files alone (among the paths, if any), on the doc page, which shows them rendered: it
  keeps Rendered on, or off once turned off there, apart from the choice the other reviews share. The
  scope stays with the review, through the next `--git`, till `--scope` with no paths, or "Show all the
  files" behind the doc page's ⋯ (the header's "Docs · N files · show all"), shows all of it again. git
  looks in the scope's paths alone, and in a submodule a path of it lies in: in a work tree of half a million
  files (Chromium's) a search for changed files takes a tenth of a second, not seconds, or a minute while a
  build runs.

- Pending, Accept, Reviewed, Unaccept, History, comments and keys work as for a session, with
  the base commit's text in place of the text before the session. Nothing is written into the work
  tree, nor into git's index and commits.
- The review of a branch against another commit than `HEAD` follows its base. After a rebase, the
  page, loaded again, or the command, run again, carries the record over to the new base commit, under
  the same URL (the `<commit>` in it is the one the review started from): a file upstream did not
  change stays as it is; in one it changed, what was accepted is put into the new text again where
  it fits, and where it does not, nothing of the file is accepted and the list marks it `rebased`;
  a file that is the base's again leaves the review. The page says so once, and History has a line.
  A review is found by its repository, `REV` and branch.
- Against `HEAD` on a branch, the review follows `HEAD`: after a commit made on top (from the page or
  anywhere else), an amend or a rebase, it is carried over to the commit `HEAD` is at, as above and
  under the same URL, at once after the page's own Commit, within seconds while its page is open (its
  poll sees `HEAD` move), else as the page loads again or the command runs again. What a commit took
  leaves the review; what was accepted of the rest stays accepted; the page says so once
  ("Committed", or after an amend or a rebase "rebased"), and History has a line.
  With everything committed it has nothing pending. With no branch checked out, what was accepted
  stays accepted while the base commit is the same; another base commit is another review.
- The page shows the files the record has at once and looks for others behind it (the header says
  so while it does). A file that changes after the page was opened appears within seconds: the
  page's poll looks for the work tree's changed files again every six seconds, saying nothing of it,
  and at once as the page comes forward. A commit made while the server's code was loaded anew, which
  forgets where `HEAD` was, is followed all the same: the next poll looks.
- Comments reach the session that ran the command last: at once while its `review.py --wait` runs
  (the one command waits on the git reviews too), else by the mod's prompt there, or with the user's
  next message there.

### A review of two revisions (a PR)

`review.py --git REPO --base REV --head REV [--pr PR]` reviews every file that differs between two
commits, a GitHub PR's say, with no work tree's (`code/plugins/revisions.py`): the repository may be a
clone with no files checked out (`SKILL.md` says how to make one), and is never written. The head's texts
are kept in the record (`head/<key>`), where the page reads a file's newer text, and a file the review
has no change in (a spec's include, an image a doc shows) is read from the revision of the text shown.

- Accept marks a change reviewed: the review's baseline, as ever, with Unaccept, History and Undo.
  There is nothing to commit: the page offers no Commit, nor the full tree's unchanged files.
- With `--pr`, the review is the PR's, named by it and the clone (`pr-<owner>_<repo>-<N>-<hash>`):
  run again with the PR's new head, the head's texts are read anew and what was accepted stays, so a
  change still in the head stays reviewed; with a new base (a rebase), what was accepted is put into
  the new base's text where it fits. Without `--pr` the review is of those two revisions.
- With `--pr`, the page names the PR and links it on GitHub: the header's title is the link
  (**owner/repo#N ↗**, **PR #N ↗** where the header is short), with the PR's own title after it, which
  gives way first; the doc page, which has no header, has it in
  its bar after the doc's name (**PR #N ↗** where the bar is short), and in **⋯** as **Open the PR on
  GitHub ↗** and **This doc in the PR ↗**. The PR's title, its author and its state (said when it is a
  draft, merged or closed) are GitHub's, asked with its comments; offline, the link stands without
  them. Each change, and in a rendered doc each block, has **GitHub ↗**: its lines among the PR's files
  as the review's head has them (`…/pull/N/files/<head>#diff-<sha256 of the path>R<first>-R<last>`, the
  head's lines; `L`, the base's, for lines taken away), which stay those lines once the PR has more
  commits. GitHub goes to the lines where a hunk of its diff has them, a line taken away by `L` and any
  other by `R`, so the base's lines that read the same in the head are linked by the head's, and of
  those taken away in part the first run taken away; for lines outside every hunk (a block shown
  unchanged may be) it opens the file's diff at its top, as the button's tooltip then says, though
  signed out its older page shows such a line too. A PR that has commits the review
  has not is marked **behind** after its link, once GitHub, asked since the review was made, names
  another head. **behind ↻** is a button: it fetches into the clone the PR's head and the branch the PR
  is for, as GitHub has them now, and makes the review again of their merge base and that head, as
  running the command again with them does, so what was accepted stays (`catch_up()`; a CL's likewise, at
  its latest patch set). The toast then offers **Show what changed**: the view since the head the review
  was of till then (`left` in `revisions.json`), but where the pushes only rebased it, which it says.
- With `--pr`, the PR's review comments on GitHub show as threads of their own: each on the
  lines of the head (GitHub's right side) or the base (its left) it is on, the base's shown on the
  head's where they read the same there, found again by the lines it quotes where the text moved (an
  outdated one says so), with its comments, each its author's, and
  **Open on GitHub ↗**; a pending review's comments, and a thread resolved there, are left out. The page
  loading asks GitHub for them again once they are older than five minutes, behind the page
  (`base/github.py`; a token only from `GITHUB_TOKEN`, never kept; without one,
  resolved threads are not known). With a token, **Resolve** resolves a thread on GitHub, and the toast's
  **Reopen** reopens it. **Reply** drafts a reply in the thread, as on a CL's thread (the thread's
  `canReply`; a draft with `replyTo`): a push adds it to the thread in your pending review
  (`addPullRequestReviewThreadReply`, by the thread's id, which GitHub tells with a token), and copied
  out it is linked to the thread.
- With `--pr`, Revise is **Comment**, on a change, a selection and the whole file, in the source as in
  the rendered doc, and on a folder and an item of the overview. Where a session made the review (the
  listing's `canAsk`), its box sends it with **Ask Claude**, first and Enter's: no draft, but a
  conversation with the agent, which reaches the session as a git review's comment does (`ask` in the
  POST, "Ask:" in what `--wait` prints) and is answered under it, and stays on the page; its foot's
  **Draft for GitHub** turns it into a draft (`Source.draft_thread()`, the page's POST `/draft-thread`),
  on its place and under its id, so the conversation stands under the draft as its discussion: its text
  the agent's last answer, the agent's draft to Accept or Edit, or, with no answer yet, the comment, the
  user's; **Draft this** on an answer takes that one, and the agent puts one of its own over the
  conversation the same way (`review.py --draft` with its `"thread"`, below). Answered, the conversation
  folds to one line, "**Answered** Discussion with Claude · 6 said · the last answer's first words", with
  **Reply** and **Resolve** on it, in the source, in a rendered doc and on a CL's page alike (`talkFold` in
  `threadBox()`, `editor.js`); a click opens all of it, the buttons then at its foot. It is open while
  Claude is waited for and while a reply is written, and stays so for the answer that comes then: it is
  the line the next time the page is opened. **Draft for GitHub** in the box, and every comment
  of a review no session made, drafts a comment for GitHub, which reaches no session
  (`review/github-drafts.json`); **Suggest** in its box adds a ```` ```suggestion ```` block of the
  lines as they read, to edit: in the source, and in the rendered doc's box, where they are the
  source's lines of the text selected or of the change. A draft stands in its thread as a block of its
  own, headed with whose draft it is and that it is for GitHub: under its text, its own foot says what
  becomes of it (a draft until a push sends it; once pushed, that it waits in your pending review), as
  its state and not as an answer, and has **Accept**, first and filled, on one the agent made (below), and once
  you accepted it **Unaccept** in that place,
  **Edit**, which rewords it in place, **Ask Claude**, and **Copy & open on GitHub ↗**,
  which copies its text as written and opens its lines among the PR's files, or the thread it answers, to paste it there. It
  names GitHub, as it is a draft's one way there. On one the agent made
  it reads **Accept, copy & open on GitHub ↗** and accepts it too: who posts it takes it as theirs; a copy that
  fails accepts nothing. **Open on GitHub ↗** is on one pending on GitHub alone, which has
  nothing to copy. The button is the same one (`copyButton()` in `editor.js`, `copyDraft()` in `page.js`) wherever a
  draft shows: its box, the line it folds to, its row in the Comments drawer.
  **Ask Claude** opens a reply under the draft that is no draft itself: it asks the agent about the
  draft (to elaborate on it, to shorten or reword it) and goes to the session that made the review, as
  another review's comment does (`askDelivery` in the listing says when); the agent answers under it
  (`review.py --answer`) and rewords the draft where asked (`review.py --draft`, `{"id", "text"}`),
  which is its draft from then on. What was asked and answered stays under the draft (the thread's
  `asked`), set in under "Discussion with Claude · stays here, not sent to GitHub", each message with
  its own **Reply**, which opens the one reply box at the discussion's end; it is never pushed, and is a
  thread of its own once the draft is deleted. A draft of a reply has its box in its thread's
  (`replyBox()`), where that box opens too. Pressed with nothing written, **Ask Claude** and the buttons
  beside it send nothing, and the note beside them says **Not sent: nothing is written yet**; under a thread
  of the forge's it asks for the reply all the same. A review no session made has no **Ask Claude** and no
  Reply. **Push N to GitHub** sends the drafts as your
  pending review, never
  submitted: each on its lines where they are in a hunk of the diff, the others (and a whole file's, an
  overview item's, a folder's) in the review's text by their place. A comment on lines no hunk of the
  diff has says so before it is made and after: its box ("…in the review's text: no hunk of the PR's diff
  has these lines"), which then has no Suggest, and its draft; so does one on a whole file, a folder or
  an item of the overview ("…it is on no lines of the PR's diff"). Its lines are those its text stands at
  now, where the PR moved or rewrote them since it was made; one whose lines are gone, or were rewritten so
  that nothing tells where they are (`isUntold`), is held back rather than put on
  others, and with it a Submit: its box stays open and says so before a push does ("Not pushed: its lines
  are gone from the PR since…"), till it is deleted or its lines are back. One on several lines goes on all
  of them, also into a pending review you have already (`base/github.py`'s `THREAD`). One on lines a change takes
  away goes on those lines of the PR's base, whatever you accepted since (`Source.stood_on_base()`); where the PR
  itself had added them, the base has none, and they are gone. One your pending review has
  already stays where it is there. A draft has **Edit** as a comment not sent has, also once pushed: reworded, it is a draft again, which the next push updates in your
  pending review. A draft edited on GitHub since, or
  under a review you submitted, is left, and the toast says why. Submit the review on GitHub, or from the Review drawer (below); its
  comments then show as GitHub's threads. A ```` ```suggestion ```` block, a draft's or GitHub's, shows
  as **Suggested change**: the lines it replaces over its own.
- With `--pr`, the bar's count of comments opens their own drawer, **Comments** (`renderComments()`),
  apart from Review: your drafts, Claude's drafts, the discussions with Claude and the PR's threads on
  GitHub, in the order they are stepped through, the one last stepped to marked and scrolled to. A row is
  compact, one text of two lines at most, cut at the end of the second (`.rowText`, `-webkit-line-clamp`):
  its place, a link to its lines on the page (`#<path>:<start>-<end>`, as any link
  into the page; a click shows the comment there, Cmd-click opens the page apart), then its chip, whose turn it is
  and the next step, what it is in words (Claude's draft for GitHub, Discussion with Claude, @ann on GitHub; of a
  reply, whose row is under the one it answers, Your reply · resolves it, the whole under the pointer) and its last word, its lines run together; at the end of the
  second line **GitHub ↗** to its lines among the PR's files (at the review's head: `R` the head's lines,
  `L` the base's; for a line no hunk of the diff has, GitHub opens the file's diff), or on a draft not there yet its own
  **Copy & open ↗** (**Accept, copy & open ↗** on the agent's), which goes there too, and **✕** (`.rowEnds`, a float the words flow round).
  A draft of a reply is the row under its thread's, set in, and has the chip for both. A row goes to its comment wherever it is clicked; an
  overview item's comment, which has no lines, opens under its row there, as under the item in Review.
  A comment's colour says whose turn it is, and its chip the next step (`threadTurn()` in `editor.js`), the same in its
  box, its row in the drawer, its lines' margin and overview ruler, its icon in a doc and the header's **to do**:
  - *It waits on you*: warm (`--needs`, `--needs-wash` in `base/tokens.css`), a filled chip, on a ground of its own,
    never folded: **To accept**, Claude's draft or reply; **To resolve**, a thread still open on its forge; **To redo**, a
    draft of yours no push takes, which says why.
  - *Nothing is left to do with it here, but it is not over*: slate (`--waits`), an outlined chip: **To post**, a draft of yours
    or a thread your reply answers, folded to one line; **Pending on GitHub**, pushed; **Waits for Claude**, asked and not
    answered; **On GitHub**, a thread there whose state the page cannot tell (GitHub names it with a token alone).
  - *It is over*: grey, plain words, folded: **Answered**, by Claude; **Resolved**.

  So neither a draft nor a thread of the forge's has a colour of its own, which would say nothing of what to do with it,
  nor one a change has (green, red, blue). In a review with no forge the edge and the margin go by the same
  three, with no chip: the answer awaited says so in the thread.
  A draft is posted by hand with its own **Copy & open on GitHub ↗**, in its place. **Copy all as one text**, last in the
  Review drawer, copies the drafts your pending review has not as they read, for one comment on the PR, a chat or a mail, and
  says that a reply then misses its thread: Markdown in the order they are stepped through, each its place linked to its lines,
  the text it quotes and the comment as written (`Source.drafts_text()` in `plugins/revisions.py`, the
  page's GET `/drafts`). The review's text, where it has one, heads them, as it heads a push's review
  (the listing's `reviewTextStamp`).
- With `--pr`, the drawer is **Review** (the header's button; on the doc page it stands in the bar,
  last before **⋯**, which then has no Overview). Over the PR's changes by purpose, which are folded
  while there is a text to read and have their own **Describe**, it has the **Review text**, which
  GitHub shows over a review's comments, and **To GitHub**, the steps left: **N to accept** first, **N to post**, each
  count a way to the first of its drafts (`goingLink()`), from which the bar's **‹** and **›** step on (the head has no ↑ and
  ↓ in a PR's review), and how many are pending there. **Write** asks Claude for the text the way Describe asks for the overview (an ask
  `{describe, what: "text"}` among the comments, for the session that made the review): Claude is told
  the drafts in that order, each with its place and the lines it quotes, and the text there is
  (`Source.review_text_asked()` in `plugins/revisions.py`), and hands the new one in by
  `review.py --outline <review>` with `{"body": "<Markdown>"}`, alone or beside an overview's items.
  **Edit** changes it in place (Save or Cmd+Enter; Esc leaves it as it was), and the text is then
  yours: Claude's replaces it only once **Write again** asks. Under the text the drawer says who left it
  as it reads and when, and how many comments were made, edited or deleted since. It is kept with the
  drafts (`text` in `review/github-drafts.json`: `{body, time, by, seen}`), and **Copy & open on GitHub ↗** beside Edit
  copies it as written and opens the PR's files, where a review is written. A push sends it with the drafts: it heads the pending review's text, over the
  drafts GitHub takes on no line, and is put there again once edited here, unless that text was edited
  on GitHub since, which the toast says. Under To GitHub the drawer has how the review leaves for
  GitHub (with `GITHUB_TOKEN` in the server's environment): what it is submitted as, **Comment**,
  **Approve** or **Request changes**; **Submit…**, which asks once more, as a submitted review is not
  taken back, then pushes the drafts and the text and submits the review (`Source.submit()`, the page's
  POST `/forge-submit`; `submit()` in `base/github.py`: your pending review's `…/events`, or with
  nothing pending a review of the event alone); and **Push as pending**, which leaves it for you to
  submit there. Nothing is submitted where the push failed or left a draft or the text out, and
  GitHub's refusal (your own PR takes a comment alone) shows in its words. Submitted, the drafts are
  GitHub's own threads, the text is gone with them, and GitHub is asked for the PR's comments anew.
  Without a token the drawer says so there, with **Open the PR ↗**: the drafts and the text are posted by hand, each
  with its own **Copy & open on GitHub ↗**, and the review is submitted there. On the doc page a drawer
  floating over the doc (a narrow window) starts under the bar, whose buttons stay in reach.
- With `--pr`, `review.py --draft <review>` keeps comments the agent drafted for you, JSON on stdin
  (`{"comments": [{"path", "start", "end", "side", "text"}]}`: a path absolute or from the repository's
  top, lines of the file as the head has it, or with `"side": "orig"` as it was at the base commit, none
  for the whole file), as drafts among your own: listed, pushed and submitted with them, each saying
  **Claude's draft** in its thread, not You, and in its row of the drawer's Comments, before its first
  line (`Source.add_drafts()` in `plugins/revisions.py`), until you take it as it reads with **Accept**,
  at its foot (`Source.accept_draft()`, the page's POST `/accept-draft`), or reword it with **Edit**: it is
  yours then. **Unaccept**, first at an accepted one's foot, takes that back (`Source.unaccept_draft()`, POST `/unaccept-draft`): it is Claude's
  again, **To accept**, in no copy, push or submit, its text as it reads, your edits too. It is not on one you
  wrote, which was never accepted, nor on one pending on GitHub. Accepted either way, what was said of it with the agent till then folds under it into one line that
  opens it ("Discussion with Claude · 4 messages · stays here, not sent to GitHub"); a reply being
  written, or a word said since, shows it open again. And the draft itself, yours now (accepted, or your
  own), ready to post or pending on the forge, with no word said of it since, folds to one line: nothing is
  left to do with it here, where it leaves with the review's others ("**To post** Your draft for GitHub ·
  8 with Claude · its first words", **Copy & open on GitHub ↗** on the line, in ink where the line's words are dim; `isDoneHere()` in `editor.js`). So does a thread of
  the forge's whose reply it is, whole ("**To post** Your reply to @ann · its first words"): opened, the reply stands
  first, as it is what is still to post, and the thread it answers under it, **Earlier thread**, one line that opens it with its lines since and
  its words. What stays
  open is what waits on you: Claude's draft to accept, a thread to resolve, an answer that came while the page was
  open, a draft no push takes, which says why. Stepped to, it stays folded, as a resolved thread does: ‹ › land on its line, a click opens it, and opened or closed by hand
  it stays so; a word said of it since, a reply being written or **Edit** opens it too. One not accepted stays here as the others
  leave: a push, a submit and a copy of them all take the user's alone (`Source.accepted_drafts()`; the listing's `toPush` counts those).
  Its own copy accepts it. The header has them among what is to do, the Review drawer's To GitHub says how many are **to accept** first,
  and **Submit…**'s second question says how many stay, and how many are in your pending review already, pushed
  before you accepted them (`unacceptedDrafts()` in `page.js`). A comment with an `"id"`, `{"id", "text"}`, rewords the draft of that id where it
  stands, the agent's draft from then on, to accept anew. One with a `"thread"`, `{"thread", "text"}`, the id of
  any of your comments in a conversation with the agent on the page, is what that conversation came to: it
  stands in its place, the conversation under it, one box for both (`Source.conversation_draft()`), where one with a path
  and lines would stand apart from it; a conversation with a draft already takes no second. It keeps
  none where one names a file the PR does not change or lines its file does not have, and says which
  go in the review's text, their lines being in no hunk of the diff.
- Without `--pr`, its comments reach the session that ran the command last, as a git review's.

### A review of a Gerrit CL

`review.py --git REPO --cl CL [--head REV] [--base REV]` reviews a CL's commit against its parent as a
review of two revisions, with Gerrit as its forge where a PR's has GitHub. What is said above of a PR's
review holds of a CL's, in Gerrit's words, but for what follows.

A forge is a plug-in with three parts, and the comments, their drafts and what is sent go through it, whichever
it is; by name are only how a review is opened (`--pr`, `--cl`) and what a CL alone has, its work tree's view.
The parts: a client (`base/github.py`, `base/gerrit.py`), a `Forge` on the server (`class GitHub`, `class Gerrit` in
`code/plugins/revisions.py`) and a member of `forges` on the page (`code/page/forges.js`). `Forge` says what a
review asks of one (its abstract methods), holds what they have alike (a thread's form, `shown_thread()`;
which drafts are posted or overtaken there, `said()` and `settled()`, by `told_threads()`), and refuses what
one alone does (`submit()`). The page's has the words, the lines' addresses (`lineUrl()`) and
what settles a thread (`settling()`). Another forge is one more of each, listed in `forges` at both ends;
`code/tests/test_forges.py` holds the two ends to one another.

- `CL` is the change's number, its URL on a Gerrit host or `crrev.com/c/N` (`named()`); a number alone is
  on the host depot_tools keeps for its branch (`branch.<name>.gerritserver`), else on
  `chromium-review.googlesource.com`. The head is `--head`, else the CL's branch in the checkout
  (`branch.<name>.gerritissue`), else `HEAD`; the base `--base`, else the head's parent. The review is
  named by the CL and the checkout (`cl-<host>-<N>-<hash>`), so an amended head keeps what was accepted.
- `--tree` makes a review of its own beside it (`cl-<host>-<N>-<hash>-tree`), whose newer texts are the
  work tree's, untracked files among them where they lie in or under the folder of a file the CL changes
  (the repository's top for its own files alone; elsewhere a new file counts once `git add -N` names it),
  so what a gclient sync for another branch's DEPS left untracked is not the CL's, and never a tool's own
  in a hidden folder (`.claude/`, `.wptcache/`) (`tree_texts()`): the CL's commit with the edits not amended into
  it yet, so the threads stand at their lines in the code being reworked, and one whose lines were edited
  away is outdated. A page load, and the open page's poll, read the work tree again (`reread()`), at most
  every 30 s, git outside the records' lock (`gathered()` before `read()`): in Chromium's work tree that
  takes seconds. While it runs, or a build does, any other git process takes a second or so too, so what a
  listing asks of git (generated files, a spec's index, `HEAD`'s texts, the threads' renamed files) is
  asked before the lock and kept (`Review.ask_git()`), and the listing under it finds it there. A reread writes only the record's files whose bytes changed (`write_changed()`): a
  file's signature moves with every write, and its open page draws a file whose signature moved anew.
  It first takes the commits the review is of now (`moved_commits()`): the CL's branch, its parent the
  base, as the command takes them (`cl_head()`), so a rebase of the branch moves the base with it, else
  the work tree compared with the old base differs in every file main brought in, which `gathered()`
  refuses. A refused reread is said in the server's log, once until what is refused changes.
- Beside a PR's or a CL's review, whichever the page, its view since an older version of the change
  (`since_review()`, the review's name with `-since`): one record, of one version at a time (`since` in its
  `revisions.json`), which the page's menu chooses (`views()`, `choose_version()`) and the address names
  (`?v=<id>`, `keepVersion()` in `page.js`), so Back and a link ask for theirs again. The versions are the
  forge's to tell (`versions()`). A PR's: the commit of the last review submitted on GitHub, the user's where
  they made one (by the token's user, else git's `github.user`), and the pushes to its branch since it was
  opened, from GitHub's activity of the branch, asked once for each new head; where that tells none, the head
  the review was of before this one. A CL's: the last patch set the user, else another reviewer, commented
  on, and every patch set before the review's own; a work tree's starts since the latest. One with nothing to
  show since is off and says why: by Gerrit's kinds of the patch sets after it, and for a PR where the
  version replayed onto the base reads as the head does (`is_only_rebased()`).
  Its older texts are the version's (its commit, fetched on the choice where the clone has it
  not, a patch set from `refs/changes/` by the git host's address) rebased onto the review's base, `git
  merge-file` of base, the version's parent (a PR's, where its branch left the one it is for) and the version
  (`replayed()`), each conflict resolved as the newer text comes closest to (`resolved()`: the base's side,
  the version's, both in either order, or both with the lines after the conflict between them), so a
  rebase onto a newer main adds nothing to it, where diffing the version itself would show all main
  changed in those files, and a conflict shows what its resolution changed, not main's lines taken away.
  It has every file of the whole change's review, those with no change since too (`lists_unchanged`), so a
  thread stands at its lines in both, and each file the version alone changed; the unchanged are marked
  (`isUnchanged`), with nothing in All, so the page neither
  lists one, but while a thread or a click has it open, nor counts it as reviewed. A thread on the base's
  lines is found in the base's text from git. A mode the version gave a file is its older one there. It is
  made anew with the whole's: a work tree's at each reread, another's as either page catches up.
- The forge knows no line of the older text but those the base has too, so each place on it is told in the
  base's lines: `review/base-runs.json` has the runs of lines each file's two texts have alike
  (`alike_runs()`, `on_base()`; the listing's `baseRuns`, `onBase()` in `page.js`). A draft made on lines
  taken away is kept on the base's lines, or, where only the older version had them, on that
  version's (`version`): it shows in both views, and no push takes it. A draft on a file the change
  alters no more goes to the head's lines as another (`commented_text()`). What the forge said and the drafts
  are the whole change's record's, for both views (`Source.whole`); comments to the agent are the view's
  they were made in.
- What is accepted in one of the two views is accepted in the other (`share_accepts()`, round each action
  of the page that moves accepts: `shares_accepts` in `review.py`). Each keeps an accepted text of its own,
  as each measures the same newer text from another older one; what goes over is each line the action
  accepted, or no longer (`carried_accept()`): a line added where both views show it added, one taken away
  where both older texts have it. So accepting what changed since the older version leaves that version's own
  lines to review in the whole change, and a rename it made too. A line of the version gone since, which the
  whole cannot show, goes with the whole's change it is in or beside, once all of that is accepted;
  where it is in none, it is that view's own until the whole file is accepted. An accepted text stays as
  the work tree is edited, so an edit made after an accept is to review again in both. The other view's
  journal gets the entry with the same `id` (or `group`), and `flip()` flips both; where the other's text
  moved meanwhile, only what the flip did here goes over. Accepts made before the views shared them are
  joined at the next poll, each view given the other's and none taken back (`join_accepts()`), once
  (`review/accepts-joined` in the since view's record), and again when a rebase, a new head or the choice of
  another version moves an
  older text, which may drop an accept in one view alone. A copy of one view without the other shares with none.
  Its page is not a review a session made (`made_reviews()`, `tree_review()` leave it out); the menu of the
  versions is the button the rounds of a session's review have (`drawVersions()`), hidden where there is only
  one to choose. Its comments, and a copy's, reach the
  session the whole change's review reaches (`tied_views()`, `viewed()`): its `reached-by` is that
  review's, named from the change and the clone.
- Gerrit is read with no credential, as a public change is, by its REST API: the change
  (`/changes/N/detail`), its comments (`/changes/N/comments`), and, once for each thread, the text of the
  file in the thread's patch set, from which the thread's lines are kept (`placed()`: the lines, the first
  one's number, the nearest lines over and under them) in `review/gerrit.json`. A page load asks again
  once that is older than five minutes, behind the page. A review and its view since an older version share
  the one answer, and a new patch set told of is read into a work tree's view at the page's next poll. Nothing is written to Gerrit: a push of your drafts is parked (below).
- The CL's description is a file of the review, `COMMIT_MSG` at the repository's top, as Gerrit's
  `/COMMIT_MSG` reads, its header lines counted, so a comment's line there is Gerrit's.
- Every thread on Gerrit is a thread on the page (`Gerrit.threads()`),
  each comment its author's (an AI reviewer's said so: `(AI)` after the name for the agent, `isAi` for the page,
  which shows an **AI** chip after the name and after the thread's chip in the Comments drawer), with **Open on Gerrit ↗**, the thread's state
  (unresolved, resolved) and its patch set where that is not the latest. It stands on the lines of the
  review's text that read as its lines did in its patch set (`found()`: their only copy, or
  of several the one with a line around it as then, the nearest of those); where none is so now, **outdated**, with the lines as they were, where
  they stood: between the lines that stood around them then (`outdated()`), under the line over them where
  they were taken away, else on the line it was at, and the page leaves it there (`isPlaced`), not at
  another line that reads as its quote. One on the base's text (Gerrit's PARENT side) is on the base's lines. One on the
  patch set as a whole (`/PATCHSET_LEVEL`), or on a file the review has not (one an older patch set
  changed), is on `COMMIT_MSG`, whole, its note saying what it is on. Of a work tree's review, one on a
  file of the CL's commit that the work tree renamed is on the renamed file (`Gerrit.renamed_to()`: a file
  of the review the commit has not, of the same kind, whose text is most like the commit's, half alike at
  least), its note saying the name it was made on.
- Where a PR's thread has **Resolve**, an open CL's thread has Gerrit's quick replies, **Ack** and
  **Done** (`elsewhereFoot()` in `editor.js`, by the forge's `settling()` in `forges.js`), each a draft
  of the reply that resolves it (POST `/forge-resolve` `{id, resolved, text}`, `Source.settled_draft()`:
  `settles`), one for a thread, which the user posts on Gerrit. A thread with a draft of a reply
  (`replied`, `Source.threads()`) has neither, nor **Reply**: one reply at a time.
- A thread whose last draft of a reply is the agent's (`draftedBy`, which Accept and Edit take off, and Unaccept and a rewording by
  `--draft` put back) has `hasUnacceptedReply` (`Source.threads()`), a PR's as a CL's: the draft resolves nothing yet,
  whatever its `settles`. The thread is neither `isResolvedHere` nor folded or dim, even where the forge has it resolved:
  it is **To accept** (`threadTurn()`), the chip on the reply, in its box and in its row of the drawer. Its draft's foot has **Accept & resolve**, or **Accept**, and **Leave open** (`set_resolves()`,
  which accepts nothing when it unticks, and accepts when it ticks: **Resolve**).
- A draft of a reply resolves its thread or not (`resolves` in `drafted_threads()`: its `settles`, else the
  thread's state now); one of the user's that resolves an open thread marks it `isResolvedHere` (`Source.threads()`),
  which folds as any thread your reply answers does, **To post**, and its card (`draftCard()`) reads "Your reply to … that resolves
  the thread", with **Reopen** alone (reopened, one of Claude's you accepted has **Unaccept**),
  an open one's **Resolve** beside Edit (POST `/resolves` `{id, resolved}`, `Source.set_resolves()`, which
  keeps `settles` only where it changes the thread; Reopen of Ack or Done deletes the draft); `review.py --draft` takes `resolved` beside a
  thread's or a draft's `text`. **Copy & open**'s toast says to tick or untick Resolved on Gerrit.
- A thread on its forge still to resolve there (it can be resolved, is not, and has no draft of a reply) is **To
  resolve** (`threadTurn()`), and is among the header's to-dos.
- A thread resolved on its forge, a CL's on Gerrit as a PR's on GitHub, is hidden (`shownThreads()` in
  `page.js`): from the code, the count, ‹ › and the Comments drawer, till **Show** at the end of the drawer's
  list of all, "3 resolved on GitHub" (`resolvedRow()`; the header's count opens it with no thread
  shown too), shows them, for every review (kept in `localStorage`), or while a draft of yours replies to
  it. A draft of a reply the forge's thread was said in after, and is resolved, is overtaken
  (`Source.is_overtaken()`, by the forge's `settled()`: each resolved thread's last comment's time): it
  leaves the drafts as a posted one does, so it keeps no resolved thread on the page; what was asked under
  it, or under a posted one, is the thread's `asked` (`Source.gone_replies()`, `Review.listed_threads()`),
  not a thread of its own "under a draft you removed". One drafted to a thread resolved before stays. Shown,
  it is one line, "Resolved on Gerrit · who · N said · its first words", which opens it (`settledFold`
  in `threadBox()`): folded with it is what was said with Claude under it; stepped to, it stays folded; a reply written in
  it opens it; the drawer lists it dimmed. One your draft of a reply answers folds by that reply instead, **To post**,
  and its draft's row in the drawer opens it. A PR's, with a token, has
  **Reopen** where an open one has **Resolve**.
- A thread takes a reply from here: **Reply** at its foot opens the box, **Save draft** keeps what is
  written as a draft that says which thread it answers (`replyTo`; `Source.keep_comment()`), shown in
  the thread's box, first where it is yours, at its end while it is Claude's to accept ("Your reply to …"; `replyBox()`, `isNestedReply()`):
  one place, one step of ‹ › and one in their count, `mark()` and the rendered doc drawing no box of its own; **Ask Claude** asks the session to draft it, with
  what is written or, empty, "Draft the reply to this thread", and the ask says how
  (`Source.reply_drafting()`: `--draft` with the thread's id, or its draft's to reword); **Draft this** on
  an answer still makes that the reply's draft. A comment on any line or file is a draft too: Gerrit takes one anywhere in the CL's
  files, so none goes into a review's text for want of a hunk.
- A push to Gerrit is parked, as a PR's to GitHub is with no `GITHUB_TOKEN`: each draft is copied
  with its own **Copy & open**, and only a server started with `REDPEN_GERRIT_PUSH` in its environment
  (`base/gerrit.py`'s `is_helper_asked()`) has what follows. **Push N to Gerrit** stands in the Review drawer, where a PR's Push does (POST `/forge-push`, `Source.push()`, which asks
  the review's forge: `Gerrit.push()`, `base/gerrit.py`'s `push()`): each draft still one here
  (`Source.waiting_drafts()`: not posted nor overtaken on the forge, a PR's as a CL's) that is the user's (`accepted_drafts()`) goes as a draft of yours
  on the change (`PUT /a/changes/N/revisions/<patch set>/drafts`: `path`, `line` and `range`,
  `in_reply_to`, `message`, `unresolved`), still yours to send there; nothing is sent from here, and
  POST `/forge-submit` is refused. A reply is put under its thread's last comment, on the thread's
  patch set and line, and leaves the thread resolved or not as it was unless it settles it
  (`Gerrit.pushed_input()`); another draft is on the lines its text stands at in the latest patch set,
  which the review's head must be (the change's `revision`). What a push made of a draft is kept with it
  (`pushed`: the draft's id on Gerrit, its text, its patch set): reworded here, it is rewritten there, on
  the lines Gerrit has it on, unless edited there since; once it is one of the CL's comments (`Gerrit.review_states()`), it is Gerrit's thread
  and no draft here. Left, each saying why: a draft made on a work tree's lines (`onTree`), one on no
  file, one whose lines are gone or were rewritten so that nothing tells where they are, and the review's text. The credential is depot_tools' (`git-credential-luci get`, found on the
  server's PATH or your own shell's), asked at each push and never kept, and asked only for a
  `*.googlesource.com` host, so its token goes to no other; `REDPEN_GERRIT_TOKEN` in the server's
  environment stands in for it. The review's `canPush` says whether there is one: where not, each draft's
  own **Copy & open** takes its text and, in the same click, opens the thread it answers
  (`…/+/N/comment/<id>/`) or its lines in the latest patch set (`…/+/N/<patch set>/<path>#<line>`,
  `#b<line>` on the base) in a new tab (`copyDraft()`). In the Claude app's Browser pane that tab, as
  every link of the web on the page, opens in the default browser, where the user is signed in (`outside`
  in `ui.js`, POST `/open` `{url}`, `open_outside()`), the text copied first, as that browser takes the focus. Nothing on the page marks a draft posted: the forge
  tells. `Source.drafted()` leaves out a draft whose words a comment on the forge has, but for spaces, said
  after the draft was made (`is_posted()`, by the forge's `said()`, each comment's time, from the record's
  copy of it: a reply's in the thread it answers, another's as the first comment of a thread on its file;
  a `posted` a draft was marked with by hand, as the page once did, still counts), and a reply its thread
  was answered in and resolved since (`is_overtaken()`): it is off the page,
  `toPush` and GET `/drafts`, the thread having it as its own comment. A draft's card has one state,
  the chip at its head (`draftCard()`, `threadTurn()`): **To accept**, the agent's, with **Accept**; **To post**, once it is the user's, accepted, reworded
  or their own (what posts it shows on hover, `forges.js`'s `readyTitle`); **Pending on GitHub**, pushed. What the page
  says of either forge's push is in `forges.js` (`heldIn`, `holding`, `pushTitle`, `pushNeeds`, `byHand`, `pushed`, `thenWay`).
- `review.py --threads <review>` prints the threads for the agent, each with its id, state, place and
  what was said, and under each the drafts on the page that answer it, then the page's other drafts,
  each with its id and whose it is; `review.py --draft` takes `{"thread": "<id>", "text"}` for a reply in one
  (`Source.add_drafts()`), the agent's draft till you accept or reword it. Both serve a PR's review too,
  and both ask the forge again first where the record's copy is older than five minutes, as a page load
  does (`Source.fresh_forge()`): each review of a CL, the work tree's and the commit's, has its own copy,
  and one whose page is not open is read by nothing else.
- A work tree's review (`--tree`) keeps its drafts where the CL's own review does, in that review's
  record (`Source.drafts_place()`), so a draft made on either page is on both; a reply stands under
  its thread where that thread is in the page's own texts (`drafted_threads()`), and another draft is
  found by the lines it quotes, as any thread is.
- Edits that answer a thread are made in the checkout and reviewed as any edits are, in the session's own
  review; amended into the CL's commit and the command run again, they are in the CL's review, beside
  the thread, what was accepted before still accepted. A change proposed without making it goes in the
  reply as a suggested change (**Suggest**).

### A review of Google Docs against their Markdown

`review.py --gdocs EXPORT [--publish CMD] [--refresh CMD]` reviews what a push would change in each
Google Doc (`code/plugins/gdocs.py`). EXPORT is gdocsync's export (`~/.gdocsync/<repo>/<repo>-google/`):
its tag `google` holds each Google Doc's text, the older, and its work tree the Markdown's, the newer,
kept in the record as a PR review keeps its head's; the export is only read.

- Accept marks a change to publish; there is nothing to reject into nor to commit.
  **Publish N to Google Docs** runs `--publish` for each doc with accepted changes, behind the page:
  `{file}` its name, `{target}` a file holding the Google Doc's text with them taken in (gdocsync's
  `push {file} --target {target} && export {file}`). The review then reads the export again: the new
  Google Doc text is the base, what was accepted of the rest carried into it, and the toast says how it
  went. **↻ Google Docs** runs `--refresh` (gdocsync's `export`) the same way; a page load reads the
  export again when it changed.
- The docs' open comments (the export's `comments.json`) show as threads, read only: each on the lines
  it quotes in the Google Doc's text, on the Markdown's where they read the same there, with its replies,
  **Open in Google Docs ↗** and what a push does to its text; one whose quote reads nowhere now, on the
  whole doc. A doc with no change shows none.
- Accept once, along gdocsync's chain: Commit on the page, of docs gdocsync keeps Google Docs of (its
  `map.json`) whose every change was accepted, hands each change on by its text as the export writes it
  (gdocsync's `exported()`), in `~/.redpen/code/.handed/<repo>.json`. The review of the Google Docs then
  runs `--refresh` by itself, on its page's next look, and takes each pending change whose text was
  handed on as accepted, as the commit's History entry, which Undo takes back. A commit made elsewhere
  hands nothing on: its changes come to review. `gdocsync.py browse` opens both reviews.
- Its comments reach the session that ran the command last, as a git review's.

The page's editor is Monaco, in `code/vendor/monaco/`; `code/vendor/fetch_monaco.py` fetches it where it
is missing.

## code/ in Cursor

For each file this session edited, the script writes the file's baseline (its text before the session's
first edit to it, or as last accepted on the review page) into Cursor's state database
(`~/Library/Application Support/Cursor/User/globalStorage/state.vscdb`, table `cursorDiskKV`) as an
`inlineDiff:<workspaceId>:claude-<uuid>` record. When a window opens, Cursor diffs that old text against
the file on disk and shows the result like an agent edit. The baselines come from the record; a file
edited before the hooks were installed is added to it from Claude Code's file history
(`~/.claude/file-history/<session>/<sha256(path)[:16]>@v1`). A file the session created shows all green.

After running it, tell the user to reload the Cursor window that holds the files (Command Palette →
"Developer: Reload Window"); Cursor reads these records only when a window loads. Pass on what the script
printed: which workspace got how many files, and any skips.

What to tell the user when it matters:
- **Keep** keeps the file as it is on disk. **Undo** puts the old text back into the editor; the file
  on disk changes when it is saved. Undo on a file the session created empties it.
- The diff is the old text against the disk now, so it also shows changes made after the session's
  first edit by anyone else (the user, another session).
- Each file goes to the Cursor workspace whose folders hold it, the one used last when several do
  (a folder opened alone and a multi-root `.code-workspace` holding it are different workspaces).
  `--workspace <id>` picks one; the ids are the folder names under
  `~/Library/Application Support/Cursor/User/workspaceStorage/`.
- Skipped: files equal to their old text, deleted files, files outside every Cursor workspace, and files
  Cursor already has a pending diff of its own for (so Cursor's own agent review is not overwritten).
- Rerunning replaces this script's earlier diff for a file. `--clear` removes every diff the script
  wrote, writes nothing, and takes effect on the next reload.
- `--session <id>` shows another Claude Code session's edits (default: `$CLAUDE_CODE_SESSION_ID`).

The record format is Cursor's internal one, verified on Cursor 3.29.9; if a reload shows nothing, check
the window's dev tools console for `[inlineDiff]` lines. `REDPEN_CURSOR_USER_DIR` points the script at
another Cursor user data directory, such as a test profile started with `--user-data-dir`.

### The status-bar item

The redpen extension in `code/extension/` is one item in Cursor's status bar, "redpen · N to review":
the files in the window's folders that sessions of the last 12 hours changed and that differ from
their baselines, generated ones aside. It updates as each edit lands, without a reload, and hides with
nothing to review. A click opens the session's review page in Cursor's Simple Browser, beside the
code, starting redpen's server unless it runs; with several sessions, it asks which (its tooltip lists
them). Accept and comments are the page's; the item only reads the record. The command
palette has it as "redpen: Open Review".

Install or update the extension with `python3 ~/.claude/skills/redpen/code/extension/install.py`, which
installs it into every Cursor profile (each has its own extensions; `--profile <name>` picks one) and
takes out the Claude Edits extension it replaces (`local.claude-edits`), then reload the window.
Cursor's Agents Window runs only Cursor's built-in extensions, so the item shows only in editor windows.
`install.py --uninstall` removes it.

## code/ in Claude Code

The mod in `code/mod/` (the plugin `redpen`) is the review page's way in from Claude Code, in the
terminal and in the desktop app. While the session's work has changes, a row above the prompt says, under a
small muted `redpen` header, `<what is new> +N  Review ×`, the title wrapping rather than cut, leaving the side of the window to the page. What is new is
what the session edited since you last looked (you look by closing the row or opening the review from it
or the pane): the overview's item that covers the newest edit, where the overview was written after it,
else that file's name, and +N the new files it leaves out; with nothing new, the count of the files
changed. The row is as wide as the band and its buttons stand at its trailing end, **Review** leading,
whatever the title's length: a short title leaves them there, and only the title gives way, wrapping
onto more lines before them. The agents' own and temporary files (under
`~/.claude` and Codex's `~/.codex` (or `$CODEX_HOME`), unless in a git work tree of their own, as a
skill kept in its repository; the desktop app's side-session notes; `/tmp`), and generated ones, are
not counted; the page folds them apart, as "Claude's own" or "Codex's own" by the session's agent. **×** closes the row until the session edits a file of the work again: its recorder's
`after/` mark of the file rewritten. What the session edited before it started (a resume) is not new.

Opening the review yourself (from the row or the pane), and the end of a turn that edited the work (below), asks
Claude for an overview when the review has none yet, or has one the session's edits made old since it
was asked for (the recorder's `edited`, when they last changed the work, is not the one kept with it);
the changes its writer left out stay under **Not in the overview** and ask for nothing (an overview
kept before `edited` was, and a git review's, are asked for anew while they leave changes out): `review.py
--ask-overview` says whether one is needed, none while an ask waits (an ask Claude took 20 minutes ago
with no overview written waits no more: its turn was cut short), and prints the question, logged as
handed over: how to write it, the items written before, and the changes, each line numbered. Once an
overview saw the files (`seen` in `outline.json`: each work file's text as it read, kept among the
blobs), the ask that comes by itself is an update: the items numbered, with their blocks where their
lines are now, and only the changes since; the answer keeps items by their numbers
(`{"keep": [...], "items": [...]}`, an item with `replaces` in the place of the one it rewrites), so a
large overview is not written whole again for a turn's few edits. The user's Describe asks for the
whole anew. The mod
asks it of a fork of the session (`$.model.fork`): one question over the session's own conversation, so
Claude knows why it made the changes, with no tools, served mostly from the prompt cache, and nothing in
the chat, no turn. The answer, its JSON, goes to `review.py --outline`; one refused is asked again once,
with the refusal; no answer drops the ask (`review.py --drop-ask`), so it can be asked again. Each
step leaves a line in the record's `review/ask.log`, a failure a dim line in the transcript (to select
and copy, as a toast, gone at a click, is not; the model never sees it), and the overview written a toast. So the overview and the row's titles keep up without Describe. `/edits` opens a pane that lists the files this session
edited with their lines added and removed, each a way to its review (a link into the page). The mod
only reads the record: the review itself is the page. Open review opens
this session's review page in the desktop app's Browser pane through its MCP server (`Claude Browser`),
in the tab it opened before while that tab stays open, and brings the pane to the front (`ccd_view`'s
`show_pane`); from the terminal, in the default browser.

The review that opens is the one that shows the session's work (`review.py --current`): the git review
the session made last (`review.py --git`) if it holds the files in question, in its work tree and its
scope; else a CL's work tree review (`--cl --tree`) that holds them, whoever made it, the one made
last, so a session reworking a CL is led to the CL's threads beside its edits; else the session's own.
A review made by another session that opens so (the work tree review) is tied to this one, in its
`review/reached-by`: its comments, a thread's Ask Claude among them, reach this session (`heard()`), by
the mod's prompt or the next message, not the one that made it, till that one makes it again. A session
that runs `--threads` or `--draft` on it is tied so too, for a tab moved to the page by hand; and the page
names the session an ask reaches (`askSession`, `goesWords()`'s `to`), where that is not the review's own.
The files in question are the ones the turn edited, at a turn's end; from
the row or the pane, the ones with changes pending. So a session that reviews through a scoped git review
is led to that one, and to its own for what the scope leaves out. A git review nothing was done in for
twelve hours is not one. While the session's own review has nothing pending and a git review it made is
the one, the row above the prompt is that review's: its title, Review and ×. The mod keeps one tab in
the Browser pane: the tab it opened goes to whichever review is to show, not a second tab beside it; a tab taken to another site since (a page the session was checking) is left there, and the review opens in a new one. And while Review leads to a
git review, the row offers no Accept all, which accepts in the session's own review. A turn that made a git
review and edited nothing the recorder saw opens it as it ends.

In the desktop app the review also opens by itself, the same way, as a turn ends that edited the work:
a file of the work, not Claude's own, temporary or generated, that the session edited in the turn (its
recorder's `after/` mark rewritten, a subagent's edit included) and that still differs from its
baseline. A turn that used the Browser pane itself leaves it as the turn left it (a git review it made
there, say) and brings the pane forward with that, as what a tool opens there may open out of sight; with
no window of the app on the session, when one comes, as the review does. An interrupted or
failed turn, or one in the terminal, leaves it to the row. Such a turn's end, but an interrupted or failed
one's, also asks for the overview, in the terminal too and whether the page opens or not, so it is there
when you look: one fork of the session per such turn, mostly read from the prompt cache.

A comment made on the page while no `review.py --wait` of Claude's waits reaches the session without a
message of yours. The server marks it in the record of the session it reaches
(`review/unwatched-comment`, a git review's in its owner's); every 1.5 s the mod looks at the mark, and
while the main loop runs no turn it has `review.py --count-comments` count the comments waiting (of the
session's page and its git reviews', not an ask for an overview, which goes to the fork) and submits a
prompt of its own (`$.prompt.submit`), "2 new comments on the review page.", which the redpen plugin's
frame names in the chat. The prompt hook hands the comments over with it, as with a message you type.
While a turn runs, they wait for its end and go a beat after it, unless a message you queued meanwhile
took them first. The mod also rewrites `review/mod-watcher` every beat, `idle` or `busy`, and the page
says by it where a comment goes; a word older than 5 seconds is nobody's (the session closed). Comments
left waiting before the session started or reloaded its plugins go with the next message, as before.
A prompt the engine refuses leaves them for that message too, with a toast.

The folder is its own marketplace, `redpen`, and the plugin is read from it as it is on disk, so an edit
there reaches a session with `/reload-plugins`. A session keeps the mod it loaded till then: once
`hooks/register.tsx` changed on disk since, it says so, one line in the transcript as a turn of its ends. It loads in every session once the user has installed it
(the commands change `~/.claude/settings.json`, so they are the user's to run, from a terminal):

```bash
claude plugin marketplace add ~/.claude/skills/redpen/code/mod
claude plugin install redpen@redpen --scope user
```

`claude plugin uninstall redpen@redpen` removes it. Its tests: `claude plugin test
~/.claude/skills/redpen/code/mod`.

## code/ in Codex

`codex/` is redpen's skill for Codex (`codex/SKILL.md`) and its hooks (`codex/hooks.json`), for Codex
0.167 on, in the CLI and the desktop app. Codex hands its hooks Claude Code's hook input, so the same
`recorder.py` and `review.py --prompt-hook` are its hooks. What differs:

- Codex edits files with one tool, `apply_patch`. The recorder reads the files a patch adds, updates,
  deletes and moves to from its `*** Add File:`, `*** Update File:`, `*** Delete File:` and
  `*** Move to:` lines, paths from the call's folder, and records each as an Edit's. Its shell commands
  come as `Bash`, as Claude Code's do. A call is Codex's by the `turn_id` only its hook input has.
- The session is the Codex thread. `review.py` and `cursor.py` take its id from `$CODEX_THREAD_ID` when
  `$CLAUDE_CODE_SESSION_ID` is not set (it is, in a Codex started from a Claude Code session: pass
  `--session` there). The record's title is the thread's name in `~/.codex/session_index.jsonl`, else
  "Codex session".
- A comment reaches Codex with the user's next message, by the prompt hook, or while a turn waits on
  `review.py --wait`. A command left running does not wake Codex when it ends, so the hook does not tell
  Codex to start one. `codex queue --thread <id> --message …` keeps a message for a thread but sends it
  only once the thread is resumed (`--resume` needs a local daemon), so redpen does not push comments
  with it.
- Codex's workspace-write sandbox stops `review.py`: it writes `~/.redpen` and reaches 127.0.0.1:7878.
  The skill has Codex run it outside the sandbox, which Codex asks you to approve each time, unless a rule
  allows it (below).
- Nothing stands for the mod: no row above the prompt, no review opened as a turn ends, no overview
  written unasked (Describe asks Codex through the comments).

Setup, from a terminal (it changes Codex's config, so it is yours to run). The hooks, or, with hooks of
your own in that file, their three entries merged into it:

```bash
cp ~/.claude/skills/redpen/codex/hooks.json ~/.codex/hooks.json
```

The skill, where Codex finds a user's skills:

```bash
mkdir -p ~/.agents/skills && ln -s ~/.claude/skills/redpen/codex ~/.agents/skills/redpen
```

The rules that let `review.py` and `cursor.py` run outside the sandbox without asking, as the skill
writes them and as Codex may spell them:

```bash
cat >> ~/.codex/rules/default.rules <<EOF
prefix_rule(pattern=["python3", "~/.claude/skills/redpen/code/review.py"], decision="allow")
prefix_rule(pattern=["python3", "$HOME/.claude/skills/redpen/code/review.py"], decision="allow")
prefix_rule(pattern=["python3", "~/.claude/skills/redpen/code/cursor.py"], decision="allow")
prefix_rule(pattern=["python3", "$HOME/.claude/skills/redpen/code/cursor.py"], decision="allow")
EOF
```

Then trust the hooks once: Settings → Hooks in the desktop app, `/hooks` in the CLI; a change to the file
asks again. `codex execpolicy check --rules ~/.codex/rules/default.rules -- python3
~/.claude/skills/redpen/code/review.py` says whether a command matches the rules.

## code/ in OpenCode

`opencode/` is redpen's skill for OpenCode (`opencode/SKILL.md`) and its plugin (`opencode/plugin/`), for
OpenCode 2 (written on 2.6.7; the plugins of OpenCode 1 have another interface). OpenCode runs no command
hooks, so the plugin stands for both redpen's hooks and the mod. What differs:

- The plugin runs `recorder.py` around `edit`, `write`, `patch` (the tool GPT models edit with) and
  `shell`, with the JSON a Claude Code hook gets and `host: OpenCode` in it. A subagent, a session of its
  own in OpenCode, is recorded in the session that started it, by its agent's name.
- `review.py` and `cursor.py` take the session's id from `$OPENCODE_SESSION_ID`, after Claude Code's and
  Codex's: the plugin unsets those two in OpenCode's shells, as its service keeps the environment of the
  shell that first started it. The record's title is the session's in OpenCode.
- A comment reaches OpenCode at once while the session is idle, else as its turn ends: the plugin sends "2
  new comments on the review page.", and hands the comments over as that turn starts. It runs with
  OpenCode's service (with `--standalone`, while that OpenCode is open), for each session something ran in
  since it started; in one opened again after that, comments come with your next message, and Commit drafts
  nothing before it. No `--wait` command is kept.
- Describe and Commit's message are asked over the session's conversation, outside the chat
  (`session.generate`), as the mod asks a fork of Claude's.
- Nothing stands for the rest of the mod: no row above the prompt, no review opened as a turn ends, no
  overview written unasked. The page opens in your browser.
- The comments are handed over in the hook OpenCode calls `experimental.step`: a version that renames it
  leaves them waiting on the page, the record untouched.

Setup, from a terminal (it changes OpenCode's config, so it is yours to run). The plugin:

```bash
mkdir -p ~/.config/opencode/plugins && ln -s ~/.claude/skills/redpen/opencode/plugin ~/.config/opencode/plugins/redpen
```

The skill. OpenCode reads `~/.claude/skills` and `~/.agents/skills` too, and takes this one before the
Claude Code and Codex ones there:

```bash
mkdir -p ~/.config/opencode/skills && ln -s ~/.claude/skills/redpen/opencode ~/.config/opencode/skills/redpen
```

Where your `opencode.json` has OpenCode ask before shell commands, these entries of its `permissions`, after
the one that asks (the last that matches wins), let `review.py` run without asking: as the skill writes the
command, and as the comments handed over do, with your home folder's path for `/Users/you`. With the first
alone, a session waits at OpenCode's prompt to answer each comment:

```json
{ "action": "shell", "resource": "python3 ~/.claude/skills/redpen/code/review.py *", "effect": "allow" },
{ "action": "shell", "resource": "python3 /Users/you/.claude/skills/redpen/code/review.py *", "effect": "allow" }
```

Its tests: `node --test ~/.claude/skills/redpen/opencode/tests/plugin.test.js`.

## The server

`base/server.py` is redpen's server, on `127.0.0.1:7878`: the review pages under `/code/`, and at
http://127.0.0.1:7878/ an index of every review, the last active first. It runs a part's code as it is on disk, loading a changed script, plugin or other module of
`base/` again at the next request, so only a change to `base/server.py` itself needs a restart:

```bash
python3 -I ~/.claude/skills/redpen/base/server.py --restart
```

`--stop` stops it, and `--port N` works with another server on port N, a test's say. Its log is
`~/.redpen/server.log`. `--install-agent` prints a LaunchAgent that keeps it running, and how to install
it. The addresses docdiff's own page had, `/<name>/`, answer nothing since it was removed (2026-12-04);
what its reviews kept stays in `~/.docdiff/<name>/`.

## The record

`code/recorder.py` runs as a PreToolUse and PostToolUse hook on Edit|Write|MultiEdit|NotebookEdit|Bash (set in
`~/.claude/settings.json`), in Codex on apply_patch|Bash (`~/.codex/hooks.json`), and in OpenCode from its plugin, and records every session's edits as they happen in
`~/.redpen/code/<session>/`: `session.json` (title, time of the last edit), `files/<key>.json` (the
path, whether the session created the file, whether it is a link, and whether it was executable
before the session and as accepted) and `base/<key>` (the file's baseline: its text before
the session's first edit to it, or as last kept or accepted; a file the session created has none until
then). The title is the one the desktop app shows, else the session's first prompt. Of a shell
command, what it did in a git work tree the session works in (the command's folder's, its recorded
files', and those the paths it names are in, a submodule's included) is recorded: a tracked file it
changed or deleted, with its last committed text as its baseline, and a file it made, as new; git's
status before and after the command tells them, of the places the command names (the whole tree when
it names none; an `mv`'s destination too, not there yet, so a folder moved is its files gone and made,
which the page pairs as moves; of a glob, the folders of the files it matches, as of a file named), each
changed file by its signature. A new file with the name of a file the command names and took away is that
file moved, and recorded, though the command's words do not name where it went (a script it runs moved
it; again too, over the new file an earlier move left), and so is a new file beside it in a folder the command made (one with no file in it before that git
told of or tracks); a new file the script makes in a folder that was there, which the words do not name
either, is not. A command made of reading ones
alone (`ls`, `cat`, `grep`, `git log`, `sed` without `-i`, …) writing no output into a file is not
watched; one is about 35 ms in all, 65 with git asked in a tree like camperaid's. A file changed
already before the command (its last committed text then is no exact baseline), or one a command
running over 30 seconds changed (someone else may have), or one the command's text does not mention
by its name (your editor's save while it ran, say), is marked as edited elsewhere; a file another
session's own edit left as it is during the command is that session's, not recorded, and so is a file
that changed while a shell command of another session was running in the tree, begun before the change,
when this command names no path there: that command's post hook records it. A command of another
session begun over an hour ago is not running (cut short, its post hook never came): its snapshot goes. A command that edits a file
of the record and commits it, naming it, leaves it clean, which git's status cannot tell: its text, now
the committed one, is kept as the session's own edit. A change by something no
session records (your editor, a terminal) during a command still lands in the session's record, marked
as edited elsewhere when the command ran long. A tree whose
status took git over 1.5 seconds is asked, for a day, only of the files a command's text names, in a script
on its input too, and of those a glob among its words matches, and whole only around an `rm`, `mv`, `unlink`, `trash` or `find -delete`
(`~/.redpen/code/slow-trees.json`); where such a command took a named file away, the file's folder (but the
tree's top) is asked of after it, for the file moved there by a script and what it made beside it, by their
change times since the command began. The review page keeps its own state beside them, in the record's `review/`
folder; of the comments: `comments.json`, those waiting to be sent, `sent.jsonl`, the batches sent,
`handed.jsonl`, which of the batches Claude was handed and how (`base/channel.py` keeps it),
`answers.jsonl`, Claude's answers and the threads the user resolved, and `outline.json`, the overview
(an ask for one goes among the comments as `{describe: true}`); of the session's Claude Code mod:
`unwatched-comment`, when the last comment no command waited for was made, and `mod-watcher`, `idle` or
`busy` (code/ in Claude Code).

A git review's record, `~/.redpen/code/git-<…>/`, has the same files, made by `review.py --git` from a
commit, and `git.json` (repository, base commit, branch, title, the session its comments reach, the
last rebase it was carried over) in place of
`session.json`, so the Cursor status-bar item and the redpen pane do not count it.

Records are kept until nothing was done in one for 30 days: no edit recorded, no action, comment or
overview on its page. Then the recorder's post hook, which looks once a day (`~/.redpen/code/.pruned`
says when), deletes it, pending changes or not: by then the files' history is the review, and the files
themselves are never touched. A session's own record is never deleted by its own hook.
`python3 ~/.claude/skills/redpen/code/recorder.py prune [DAYS] [--dry-run]` deletes those idle for
`DAYS` (30) now, or says which it would and their size.

## prose/

`SKILL.md` alone: `/docdiff`, a skill of its own through the link `~/.claude/skills/docdiff`, which opens
a repo's doc changes on the review page: a git review scoped to its docs (`review.py --git --docs`), a
PR's review, or gdocsync's `browse`. docdiff, merged in here with its history, had a page of its own,
removed on 2026-12-04; the review page lays a review of docs out as its own did, as a doc to read (the
doc page). `~/.docdiff/<name>/` keeps what its reviews kept, and `~/.docdiff/clones/` the PR clones.

## base/

| File | What |
|---|---|
| `server.py` | the server (127.0.0.1:7878): the index of every review, `/code/…` handed to `code/review.py`, run as it is on disk; `--restart`, `--stop`, and `--install-agent` for a LaunchAgent that keeps it running |
| `channel.py` | the channel from a page to the agent: the asks a page sends, kept in a log (`code/`'s `sent.jsonl`), each handed over once, with `handed.jsonl` beside it saying by what |
| `rendered_diff.py` | the diff of rendered Markdown: a doc rendered by pandoc, split into its blocks and diffed block by block, a lightly edited block word by word; texts in, HTML out, no repository read. The review page's Rendered view shows a `.md` file with it |
| `gerrit.py` | Gerrit's REST API, read with no credential, and your drafts written there on your click with depot_tools' sign-in (`push()`): a CL named, what the page says of it, its comments as threads, each with the lines it was made on, and its addresses there. `github.py` is GitHub's, for a PR |
| `respec.py` | what a ReSpec spec's render needs on the review page: `RENDER`, the script its frame runs after the spec, `undated()`, and the marks that place the review page's rendered blocks in the source |
| `tokens.css` | the colours of every page, light and dark, warm greys on Monaco's own grounds (white, `#1e1e1e`): the index reads it at each request, and the review page and its Rendered view's frame link it as their `page/tokens.css` |

## Setup

```bash
python3 ~/.claude/skills/redpen/code/vendor/fetch_monaco.py
```

The hooks, in `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash",
        "hooks": [{ "type": "command", "command": "python3 ~/.claude/skills/redpen/code/recorder.py pre" }]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash",
        "hooks": [{ "type": "command", "command": "python3 ~/.claude/skills/redpen/code/recorder.py post" }]
      }
    ],
    "UserPromptSubmit": [
      {
        "hooks": [
          { "type": "command", "command": "python3 ~/.claude/skills/redpen/code/review.py --prompt-hook", "timeout": 5 }
        ]
      }
    ]
  }
}
```

The redpen status-bar item, for Cursor:

```bash
python3 ~/.claude/skills/redpen/code/extension/install.py
```

The redpen pane, for Claude Code:

```bash
claude plugin marketplace add ~/.claude/skills/redpen/code/mod
claude plugin install redpen@redpen --scope user
```

`/docdiff`: a link that makes `prose/` a skill folder of its own.

```bash
ln -s redpen/prose ~/.claude/skills/docdiff
```
